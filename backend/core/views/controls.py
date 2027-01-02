from openpyxl import load_workbook
from django_filters.widgets import QueryArrayWidget
from datetime import date, datetime, timedelta
from typing import Final
import time
from django.db.models import (
    F,
    Count,
    Q,
    OuterRef,
    Exists,
    Prefetch,
)
from django.contrib.contenttypes.models import ContentType

from collections import defaultdict
import pytz
from uuid import UUID
from itertools import chain, cycle
import django_filters as df

from pathlib import Path


import io

import random

from integrations.models import SyncMapping
from integrations.tasks import sync_object_to_integrations

from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page

from core.base_models import auto_ref_id_enabled
from core.permissions import FeatureFlagRequired

from django.contrib.auth.models import Permission

from django.db import models, transaction
from django.forms import IntegerField as FormIntegerField
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from iam.models import Folder, Permission, RoleAssignment, User
from iam.utils import ViewableFilter
from rest_framework import filters, generics, permissions, status
from custom_fields.filters import CustomFieldFilterBackend, CustomFieldSearchFilter
from core.search_filters import LabelSearchFilter
from rest_framework.decorators import (
    action,
)
from rest_framework.response import Response
from rest_framework.exceptions import (
    PermissionDenied,
)


from core.helpers import *
from core.models import (
    Commitment,
    AppliedControl,
    ComplianceAssessment,
    RiskAssessment,
    RiskScenario,
)
from core.utils import (
    escape_excel_formula,
    is_field_visible_to,
)

from ebios_rm.models import (
    Stakeholder,
)

from doc_management.access import PublishedRelatedMixin
from privacy.models import Processing, DataBreach
from resilience.models import (
    AssetAssessment,
    BusinessImpactAnalysis,
)

from ..models import *
from ..serializers import *

from core.scenario_selection import (
    LINK_ADDITIONAL,
    LINK_ALL,
    LINK_TYPE_PARAM,
    action_plan_controls,
    link_q,
    resolve_link_type,
    resolve_selection,
)

DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from global_settings.models import GlobalSettings
from global_settings.utils import (
    ff_is_enabled,
)

from core import commitment


from .base import (
    GroupByMixin,
    BATCH_SIZE_LIMIT,
    BaseModelViewSet,
    CommitmentStateFilter,
    ExportMixin,
    GenericFilterSet,
    LONG_CACHE_TTL,
    NullableChoiceFilter,
    SmartOrderingFilter,
    actor_bucket_identity,
    actor_prefetch,
    audit_reader_role,
    check_folder_add_permission,
    inactive_assessment_filter,
    logger,
    request_viewable_choices,
    request_viewable_folders,
    viewable_actor_ids,
)


def convert_date_to_timestamp(date):
    """
    Converts a date object (datetime.date) to a Linux timestamp.
    It creates a datetime object for the date at midnight and makes it timezone-aware.
    """
    if date:
        date_as_datetime = datetime.combine(date, datetime.min.time())
        aware_datetime = pytz.UTC.localize(date_as_datetime)
        return int(time.mktime(aware_datetime.timetuple())) * 1000
    return None


APPLIED_CONTROL_LINKED_FIELDS = [
    ("requirement_assessments", "Requirement Assessments"),
    ("risk_scenarios", "Risk Scenarios"),
    ("risk_scenarios_e", "Risk Scenarios (existing)"),
    ("findings", "Findings"),
    ("evidences", "Evidences"),
    ("vulnerabilities", "Vulnerabilities"),
    ("stakeholders", "Stakeholders"),
    ("processings", "Processings"),
    ("data_breaches_remediated", "Data Breaches"),
    ("quantitative_risk_hypotheses_existing", "CRQ Hypotheses (existing)"),
    ("quantitative_risk_hypotheses_added", "CRQ Hypotheses (added)"),
    ("quantitative_risk_hypotheses_removed", "CRQ Hypotheses (removed)"),
    ("assetassessment", "Asset Assessments"),
    ("task_templates", "Task Templates"),
    ("incidents", "Incidents"),
    ("comments", "Comments"),
]

APPLIED_CONTROL_LINKED_FIELD_NAMES = [f[0] for f in APPLIED_CONTROL_LINKED_FIELDS]


class AppliedControlFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    reference_control = df.ModelMultipleChoiceFilter(
        queryset=ReferenceControl.objects.all()
    )

    todo = df.BooleanFilter(method="filter_todo")
    to_review = df.BooleanFilter(method="filter_to_review")
    compliance_assessments = df.ModelMultipleChoiceFilter(
        method="filter_compliance_assessments",
        queryset=ComplianceAssessment.objects.all(),
    )
    risk_assessments = df.ModelMultipleChoiceFilter(
        method="filter_risk_assessments",
        queryset=RiskAssessment.objects.all(),
    )
    findings_assessments = df.ModelMultipleChoiceFilter(
        method="filter_findings_assessments",
        queryset=FindingsAssessment.objects.all(),
    )
    risk_scenarios = df.ModelMultipleChoiceFilter(queryset=RiskScenario.objects.all())
    risk_scenarios_e = df.ModelMultipleChoiceFilter(queryset=RiskScenario.objects.all())
    # A control linked to a scenario as an existing or an additional measure.
    linked_risk_scenarios = df.ModelMultipleChoiceFilter(
        method="filter_linked_risk_scenarios",
        queryset=RiskScenario.objects.all(),
        label="Linked risk scenarios",
    )
    linked_risk_assessments = df.ModelMultipleChoiceFilter(
        method="filter_linked_risk_assessments",
        queryset=RiskAssessment.objects.all(),
        label="Linked risk assessments",
    )
    asset_assessments = df.ModelMultipleChoiceFilter(
        field_name="assetassessment",
        queryset=AssetAssessment.objects.all(),
        label="Asset assessments",
    )
    business_impact_analyses = df.ModelMultipleChoiceFilter(
        method="filter_business_impact_analyses",
        queryset=BusinessImpactAnalysis.objects.all(),
        label="Business impact analyses",
    )
    # These filters only take objects the requester can view. Working that out
    # costs queries, so only the filters present in the request are scoped.
    VIEWABLE_CHOICES = {
        "compliance_assessments": ComplianceAssessment,
        "risk_assessments": RiskAssessment,
        "findings_assessments": FindingsAssessment,
        "risk_scenarios": RiskScenario,
        "risk_scenarios_e": RiskScenario,
        "linked_risk_scenarios": RiskScenario,
        "linked_risk_assessments": RiskAssessment,
        "asset_assessments": AssetAssessment,
        "business_impact_analyses": BusinessImpactAnalysis,
    }
    status = df.MultipleChoiceFilter(
        choices=AppliedControl.Status.choices, lookup_expr="icontains"
    )
    # The promises live in their own table, so this reaches through the live cycle.
    commitment_state = CommitmentStateFilter(
        choices=Commitment.State.choices, label="Commitment state"
    )
    is_assigned = df.BooleanFilter(method="filter_is_assigned")
    misses_target_treatment_date = df.BooleanFilter(
        method="filter_misses_target_treatment_date"
    )
    # Controls covered by the control plan of a domain: linked to an enabled
    # recurrent task living in that domain, wherever the control itself lives.
    # With include_subfolders=true, tasks below the domain count too.
    include_subfolders = df.BooleanFilter(method="filter_noop")
    # Only viewable domains are valid choices, so a hidden domain's id gets the
    # same 400 as a made-up one.
    recurrent_task_folder = df.ModelChoiceFilter(
        queryset=request_viewable_folders,
        method="filter_recurrent_task_folder",
    )
    linked_models = df.MultipleChoiceFilter(
        choices=[("--", "--")] + APPLIED_CONTROL_LINKED_FIELDS,
        method="filter_linked_models",
        label="Linked models",
    )
    # Nullable choice filters that support filtering for unset values using "--"
    category = NullableChoiceFilter(choices=AppliedControl.CATEGORY)
    exclude_category = df.MultipleChoiceFilter(
        field_name="category", choices=AppliedControl.CATEGORY, exclude=True
    )
    csf_function = NullableChoiceFilter(choices=AppliedControl.CSF_FUNCTION)
    priority = NullableChoiceFilter(choices=AppliedControl.PRIORITY)
    effort = NullableChoiceFilter(choices=AppliedControl.EFFORT)
    control_impact = NullableChoiceFilter(choices=AppliedControl.IMPACT)

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data, *args, **kwargs)
        if data is None:
            return
        for name, model in self.VIEWABLE_CHOICES.items():
            if name in data:
                self.filters[name].queryset = request_viewable_choices(model)

    def filter_findings_assessments(self, queryset, name, value):
        if value:
            findings_assessments = FindingsAssessment.objects.filter(
                id__in=[x.id for x in value]
            )
            if len(findings_assessments) == 0:
                return queryset
            findings = chain.from_iterable(
                [fa.findings.all() for fa in findings_assessments]
            )
            return queryset.filter(findings__in=findings).distinct()
        return queryset

    def filter_linked_risk_scenarios(self, queryset, name, value):
        if not value:
            return queryset
        additional = RiskScenario.applied_controls.through.objects.filter(
            riskscenario__in=value
        ).values("appliedcontrol_id")
        existing = RiskScenario.existing_applied_controls.through.objects.filter(
            riskscenario__in=value
        ).values("appliedcontrol_id")
        return queryset.filter(Q(id__in=additional) | Q(id__in=existing))

    def filter_linked_risk_assessments(self, queryset, name, value):
        if not value:
            return queryset
        # A scenario has the folder of its assessment, already checked as viewable.
        scenarios = RiskScenario.objects.filter(risk_assessment__in=value)
        if not scenarios.exists():
            return queryset.none()
        return self.filter_linked_risk_scenarios(queryset, name, scenarios)

    def filter_business_impact_analyses(self, queryset, name, value):
        if not value:
            return queryset
        # An assessment has a folder of its own: it can be hidden in a visible analysis.
        assessments = request_viewable_choices(AssetAssessment)(self.request)
        return queryset.filter(
            assetassessment__in=assessments.filter(bia__in=value)
        ).distinct()

    def filter_risk_assessments(self, queryset, name, value):
        if value:
            risk_assessments = RiskAssessment.objects.filter(
                id__in=[x.id for x in value]
            )
            if len(risk_assessments) == 0:
                return queryset
            if len(risk_assessments) == 1 and self.request is not None:
                # Flash mode opened from a risk assessment's action plan carries
                # its scenario selection and link type.
                # Without a link type this filter keeps its historical meaning:
                # additional measures only.
                selection = resolve_selection(self.request, risk_assessments[0])
                has_link_type = LINK_TYPE_PARAM in self.request.GET
                if selection.active or has_link_type:
                    link_type = (
                        resolve_link_type(self.request)
                        if has_link_type
                        else LINK_ADDITIONAL
                    )
                    return queryset.filter(
                        link_q(selection.scenarios, link_type)
                    ).distinct()
            risk_scenarios = chain.from_iterable(
                [ra.risk_scenarios.all() for ra in risk_assessments]
            )
            return queryset.filter(risk_scenarios__in=risk_scenarios).distinct()
        return queryset

    def filter_compliance_assessments(self, queryset, name, value):
        if not value:
            return queryset

        # Fetch compliance assessments with related requirements to prevent N+1 queries.
        # We need the requirement's implementation_groups for the filtering logic.
        compliance_assessments = ComplianceAssessment.objects.filter(
            id__in=[x.id for x in value]
        ).prefetch_related("requirement_assessments__requirement")

        if not compliance_assessments.exists():
            return queryset

        valid_ra_ids = set()

        for ca in compliance_assessments:
            selected_groups = ca.selected_implementation_groups
            current_ras = ca.requirement_assessments.all()

            # If no groups are selected in the audit, current behavior applies (show all)
            if not selected_groups:
                valid_ra_ids.update(ra.id for ra in current_ras)
                continue

            # Convert selected groups to a set for O(1) lookup
            selected_set = set(selected_groups)

            for ra in current_ras:
                req_groups = ra.requirement.implementation_groups or []

                # Check for intersection: Keep if ANY requirement group matches ANY selected group
                if not selected_set.isdisjoint(req_groups):
                    valid_ra_ids.add(ra.id)

        return queryset.filter(requirement_assessments__in=valid_ra_ids).distinct()

    def filter_todo(self, queryset, name, value):
        if value:
            return (
                queryset.filter(eta__lte=date.today() + timedelta(days=30))
                .exclude(status="active")
                .order_by("eta")
            )

        return queryset

    def filter_to_review(self, queryset, name, value):
        if value:
            return queryset.filter(
                expiry_date__lte=date.today() + timedelta(days=30)
            ).order_by("expiry_date")
        return queryset

    def filter_is_assigned(self, queryset, name, value):
        if value:
            return queryset.filter(owner__isnull=False).distinct()
        else:
            return queryset.filter(owner__isnull=True)

    def filter_misses_target_treatment_date(self, queryset, name, value):
        late = Q(
            status__in=["to_do", "in_progress", "on_hold", "--"],
            eta__gt=F("risk_scenarios__target_treatment_date"),
        )
        scenarios = self.form.cleaned_data.get("risk_scenarios")
        if scenarios:
            late &= Q(risk_scenarios__in=scenarios)
        late_ids = queryset.filter(late).values("pk")
        if value:
            return queryset.filter(pk__in=late_ids)
        return queryset.exclude(pk__in=late_ids)

    def filter_noop(self, queryset, name, value):
        # Read by filter_recurrent_task_folder; filters nothing by itself.
        return queryset

    def filter_recurrent_task_folder(self, queryset, name, value):
        if not value:
            return queryset
        include_subfolders = self.form.cleaned_data.get("include_subfolders")
        folders = (
            value.get_sub_folders(include_self=True) if include_subfolders else [value]
        )
        # Only tasks the requester can see count, so the filter reveals nothing
        # about tasks hidden from them.
        viewable_task_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, TaskTemplate
        )
        tasks = TaskTemplate.objects.filter(
            id__in=viewable_task_ids,
            folder__in=folders,
            is_recurrent=True,
            enabled=True,
        )
        return queryset.filter(task_templates__in=tasks).distinct()

    def filter_linked_models(self, queryset, name, value):
        """
        Filter applied controls by linked model types (OR logic).
        Use "--" to include orphan controls (no links to any model).
        """
        if not value:
            return queryset

        has_orphan = "--" in value
        real_types = [v for v in value if v != "--"]

        q = Q()
        for model_type in real_types:
            q |= Q(**{f"{model_type}__isnull": False})
        if has_orphan:
            has_any = Q()
            for field in APPLIED_CONTROL_LINKED_FIELD_NAMES:
                has_any |= Q(**{f"{field}__isnull": False})
            q |= ~has_any
        return queryset.filter(q).distinct()

    class Meta:
        model = AppliedControl
        fields = {
            "name": ["exact"],
            "category": ["exact"],
            "csf_function": ["exact"],
            "priority": ["exact"],
            "effort": ["exact"],
            "control_impact": ["exact"],
            # category, csf_function, priority, effort, control_impact use NullableChoiceFilter (defined above)
            "filtering_labels": ["exact"],
            "requirement_assessments": ["exact"],
            "evidences": ["exact"],
            "objectives": ["exact"],
            "assets": ["exact"],
            "stakeholders": ["exact"],
            "progress_field": ["exact"],
            "security_exceptions": ["exact"],
            "owner": ["exact"],
            "findings": ["exact"],
            "incidents": ["exact"],
            "vulnerabilities": ["exact"],
            "eta": ["exact", "lte", "gte", "lt", "gt", "month", "year"],
            "start_date": ["exact"],
            "expiry_date": ["exact"],
            "ref_id": ["exact"],
            "processings": ["exact"],
        }


def scoped_findings_prefetch(request, lookup="findings"):
    """Prefetch only the findings of the binders being filtered on, when there are any."""
    binder_ids = request.query_params.getlist("findings_assessments") if request else []
    if not binder_ids:
        return lookup
    return Prefetch(
        lookup,
        queryset=Finding.objects.filter(findings_assessment__in=binder_ids),
    )


class CommitmentRegisterViewSet(BaseModelViewSet):
    """Read-only register of every promise, across the models that carry them.

    Transitions stay on the host's own endpoint: the step depends on who is accountable there.
    """

    model = Commitment
    http_method_names = ["get", "head", "options"]
    feature_flag = "commitment_management"
    permission_classes = BaseModelViewSet.permission_classes + [FeatureFlagRequired]
    ordering = ["-created_at"]
    search_fields = ["notes"]
    filterset_fields = {
        "state": ["exact"],
        "folder": ["exact"],
        "committed_by": ["exact"],
        "is_current": ["exact"],
        "committed_eta": ["exact", "lte", "gte"],
    }

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "committed_by", "content_type")
            .prefetch_related("target")
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get state choices")
    def state(self, request):
        return Response(dict(Commitment.State.choices))


class CommitmentActionsMixin:
    """Serves the legal next commitment states; the write serializer is what enforces them."""

    # Taking a step is its own right, like transitioning an assignment: a counterparty
    # promises a date without holding change rights over the whole object. Reading the
    # legal steps is not — that is part of reading the object, and a reader who was
    # asked for the transition right would be shown a blank panel instead of the state.
    @property
    def permission_overrides(self):
        method = getattr(getattr(self, "request", None), "method", None)
        if method in permissions.SAFE_METHODS:
            return {}
        return {"commitment_transitions": "transition_commitment"}

    @action(detail=True, methods=["get", "post"], name="Commitment transitions")
    def commitment_transitions(self, request, pk=None):
        """GET the legal next steps; POST one to take it, through the write serializer."""
        if not ff_is_enabled("commitment_management"):
            return Response(
                {"error": "This feature is not enabled."},
                status=status.HTTP_403_FORBIDDEN,
            )
        obj = self.get_object()

        if request.method == "POST":
            return self._perform_commitment_transition(request, obj)

        return Response(self._commitment_payload(request, obj))

    def _commitment_payload(self, request, obj):
        if getattr(obj, "is_recurrent", False):
            return {"state": obj.commitment_state, "transitions": []}

        may_transition = RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="transition_commitment"),
            folder=Folder.get_folder(obj),
        )
        transitions = []
        for target, config in commitment.allowed_targets(obj.commitment_state).items():
            transitions.append(
                {
                    "value": target,
                    "label": str(Commitment.State(target).label),
                    "side": config["side"],
                    "requires_note": bool(config.get("requires_note")),
                    "requires_date": bool(config.get("requires_date")),
                    # Through `user_may_take`, not `side_allows`: the UI must not offer
                    # a step the write serializer will refuse.
                    "allowed": may_transition
                    and commitment.user_may_take(obj, request.user, config["side"]),
                }
            )
        current = obj.commitment
        return {
            "state": obj.commitment_state,
            # The promised date is a normal field of the object, named differently per
            # model: the client needs to know which one it is editing.
            "date_field": obj.COMMITMENT_DATE_FIELD,
            "date": obj.commitment_date,
            "committed_eta": obj.committed_eta,
            "committed_by": str(current.committed_by)
            if current and current.committed_by
            else None,
            "committed_at": current.committed_at if current else None,
            "notes": current.notes if current else None,
            "reopen_count": obj.commitment_reopen_count,
            "history": [
                commitment.serialize_commitment(entry)
                for entry in obj.commitment_history
            ],
            "transitions": transitions,
        }

    def _perform_commitment_transition(self, request, obj):
        data = {"commitment_state": request.data.get("commitment_state")}
        notes = request.data.get("commitment_notes")
        if notes:
            data["commitment_notes"] = notes
        promised_date = request.data.get("commitment_date")
        if promised_date:
            # Both: the promise is frozen on the commitment, and the object's own date
            # moves with it so the two do not disagree the moment it is made.
            data["commitment_date"] = promised_date
            data[obj.COMMITMENT_DATE_FIELD] = promised_date

        # Flags the write as a commitment step: the serializer then checks that right
        # rather than change rights over the whole task.
        context = {**self.get_serializer_context(), "commitment_transition": True}
        serializer = self.get_serializer_class(action="partial_update")(
            obj, data=data, partial=True, context=context
        )
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(self._commitment_payload(request, self.get_object()))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get commitment state choices")
    def commitment_state(self, request):
        return Response(dict(Commitment.State.choices))


class AppliedControlViewSet(
    PublishedRelatedMixin,
    GroupByMixin,
    CommitmentActionsMixin,
    ExportMixin,
    BaseModelViewSet,
):
    """
    API endpoint that allows applied controls to be viewed or edited.
    """

    model = AppliedControl
    group_by_fields = {
        "folder": "folder",
        "status": "status",
        "category": "category",
        "priority": "priority",
        "csf_function": "csf_function",
        "owner": "owner",
    }
    usage_relations = (
        ("core.Evidence", "applied_controls"),
        ("core.TaskTemplate", "applied_controls"),
        ("metrology.MetricInstance", "applied_controls"),
        ("core.Finding", "applied_controls"),
        ("core.Asset", "applied_controls"),
        ("core.Vulnerability", "applied_controls"),
        ("core.Incident", "applied_controls"),
    )
    filterset_class = AppliedControlFilterSet
    filter_backends = [
        CustomFieldSearchFilter if b is LabelSearchFilter else b
        for b in BaseModelViewSet.filter_backends
    ] + [CustomFieldFilterBackend]
    search_fields = ["name", "description", "ref_id"]

    @staticmethod
    def _extract_cost_field(cost, *path):
        """A nested value of a cost object, or "" for a legacy non-dict cost.

        Some rows imported before the field became a JSON object still carry the
        cost as a string, and `.get()` on one raises AttributeError.
        """
        for key in path:
            if not isinstance(cost, dict):
                return ""
            cost = cost.get(key)
        return "" if cost is None else cost

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "observation": {
                "source": "observation",
                "label": "observation",
                "escape": True,
            },
            "reference_control_name": {
                "source": "reference_control.name",
                "label": "reference_control_name",
                "escape": True,
            },
            "reference_control_ref_id": {
                "source": "reference_control.ref_id",
                "label": "reference_control_ref_id",
                "escape": True,
            },
            "category": {"source": "category", "label": "category"},
            "csf_function": {"source": "csf_function", "label": "csf_function"},
            "folder": {"source": "folder.name", "label": "folder"},
            "status": {
                "source": "status",
                "label": "status",
                "format": lambda v: "" if v == "--" else (v or ""),
            },
            "progress": {"source": "progress_field", "label": "progress"},
            "start_date": {"source": "start_date", "label": "start_date"},
            "eta": {"source": "eta", "label": "eta"},
            "expiry_date": {"source": "expiry_date", "label": "expiry_date"},
            "priority": {"source": "priority", "label": "priority"},
            "effort": {"source": "get_effort_display", "label": "effort"},
            "impact": {"source": "get_control_impact_display", "label": "impact"},
            "cost_currency": {
                "source": "cost",
                "label": "cost_currency",
                "format": lambda cost: AppliedControlViewSet._extract_cost_field(
                    cost, "currency"
                ),
            },
            "cost_build_fixed": {
                "source": "cost",
                "label": "cost_build_fixed",
                "format": lambda cost: AppliedControlViewSet._extract_cost_field(
                    cost, "build", "fixed_cost"
                ),
            },
            "cost_build_people_days": {
                "source": "cost",
                "label": "cost_build_people_days",
                "format": lambda cost: AppliedControlViewSet._extract_cost_field(
                    cost, "build", "people_days"
                ),
            },
            "cost_run_fixed": {
                "source": "cost",
                "label": "cost_run_fixed",
                "format": lambda cost: AppliedControlViewSet._extract_cost_field(
                    cost, "run", "fixed_cost"
                ),
            },
            "cost_run_people_days": {
                "source": "cost",
                "label": "cost_run_people_days",
                "format": lambda cost: AppliedControlViewSet._extract_cost_field(
                    cost, "run", "people_days"
                ),
            },
            "cost_amortization_period": {
                "source": "cost",
                "label": "cost_amortization_period",
                "format": lambda cost: AppliedControlViewSet._extract_cost_field(
                    cost, "amortization_period"
                ),
            },
            "owner": {
                "source": "owner",
                "label": "owner",
                "format": lambda qs: (
                    ",".join(str(o) for o in qs.all()) if qs.exists() else ""
                ),
            },
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(lbl.label for lbl in qs.all()),
            },
            "evidences": {
                "source": "evidences",
                "label": "evidences",
                "format": lambda qs: "\n".join(str(e) for e in qs.all()),
            },
            "evidence_attachments": {
                "source": "evidences",
                "label": "evidence_attachments",
                "format": lambda qs: "\n".join(
                    e.filename() for e in qs.all() if e.filename()
                ),
            },
        },
        "filename": "audit_export",
        "select_related": ["reference_control", "folder"],
        "prefetch_related": ["owner", "filtering_labels", "evidences__revisions"],
    }

    def get_queryset(self):
        """Optimize queries by prefetching related objects used in the table view and serializer"""
        from crq.models import QuantitativeRiskHypothesis

        qs = (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "folder__parent_folder",  # For get_folder_full_path() optimization
            )
        )
        if self.action == "autocomplete":
            return qs

        # Annotate with Exists() for each reverse relation to power linked_models
        m2m_through_fields = {
            "has_requirement_assessments": RequirementAssessment.applied_controls.through,
            "has_risk_scenarios": RiskScenario.applied_controls.through,
            "has_risk_scenarios_e": RiskScenario.existing_applied_controls.through,
            "has_findings": Finding.applied_controls.through,
            "has_evidences": AppliedControl.evidences.through,
            "has_vulnerabilities": Vulnerability.applied_controls.through,
            "has_stakeholders": Stakeholder.applied_controls.through,
            "has_processings": Processing.associated_controls.through,
            "has_data_breaches_remediated": DataBreach.remediation_measures.through,
            "has_quantitative_risk_hypotheses_existing": QuantitativeRiskHypothesis.existing_applied_controls.through,
            "has_quantitative_risk_hypotheses_added": QuantitativeRiskHypothesis.added_applied_controls.through,
            "has_quantitative_risk_hypotheses_removed": QuantitativeRiskHypothesis.removed_applied_controls.through,
            "has_assetassessment": AssetAssessment.associated_controls.through,
            "has_task_templates": TaskTemplate.applied_controls.through,
            "has_incidents": Incident.applied_controls.through,
        }
        annotations = {
            alias: Exists(through.objects.filter(appliedcontrol_id=OuterRef("pk")))
            for alias, through in m2m_through_fields.items()
        }
        # Comment uses a ForeignKey, not M2M
        annotations["has_comments"] = Exists(
            Comment.objects.filter(applied_control_id=OuterRef("pk"))
        )

        qs = qs.select_related("reference_control").annotate(**annotations)

        # The list serializer doesn't render findings/evidences/objectives/
        # security_exceptions, so skip those prefetches on the list path.
        if self.action == "list":
            return qs.prefetch_related(
                "owner",
                "filtering_labels__folder",
                "assets",
                "custom_field_values__definition",
                # The commitment state is an opt-in column: one query, not one per row.
                "commitments__committed_by",
                scoped_findings_prefetch(self.request),
            )

        return qs.select_related("document").prefetch_related(
            "commitments__committed_by",
            "owner",
            "filtering_labels__folder",
            "findings",  # Used for findings_count
            "evidences",  # Serialized as FieldsRelatedField
            "objectives",  # ManyToManyField to OrganisationObjective
            "assets",  # ManyToManyField used in table
            "security_exceptions",  # Serialized as FieldsRelatedField
            "incidents",  # Serialized as FieldsRelatedField
        )

    def get_serializer_class(self, **kwargs):
        action = kwargs.get("action", self.action)
        if action == "list":
            from core.serializers import AppliedControlListSerializer

            return AppliedControlListSerializer
        return super().get_serializer_class(**kwargs)

    @action(detail=False, name="Lightweight autocomplete search")
    def autocomplete(self, request):
        """Minimal endpoint for autocomplete selects."""
        from core.serializers import AppliedControlAutocompleteSerializer

        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs
        serializer = AppliedControlAutocompleteSerializer(objects, many=True)
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @action(detail=False, methods=["get"], url_path="full")
    def full(self, request):
        """Full-detail read of all applied controls in one paginated request
        (AppliedControlReadSerializer), avoiding N+1 per-id detail fetches."""
        from core.serializers import AppliedControlBulkReadSerializer

        qs = self.filter_queryset(self.get_queryset()).prefetch_related(
            "risk_scenarios"
        )
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs

        context = self.get_serializer_context()
        context["daily_rate"] = GlobalSettings.get_daily_rate()

        serializer = self.apply_sparse_fields(
            AppliedControlBulkReadSerializer(objects, many=True, context=context)
        )
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @action(detail=False, methods=["post"], url_path="merge")
    def merge(self, request):
        """Merge N source applied controls into 1 target. See
        applied_controls_helper.merge_applied_controls for payload + semantics."""
        from core.applied_controls_helper import merge_applied_controls
        from core.serializers import AppliedControlMergeRequestSerializer

        serializer = AppliedControlMergeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data["target"]

        # Force category='policy' on /policies/merge/ so the created row stays
        # classified as a policy even if the caller supplied a different value.
        if self.model is Policy and target["type"] == "new":
            fields = dict(target.get("fields") or {})
            fields["category"] = "policy"
            target = {**target, "fields": fields}

        result = merge_applied_controls(
            source_ids=serializer.validated_data["source_ids"],
            target=target,
            user=request.user,
            request=request,
            lookup_queryset=self.get_queryset(),
            dry_run=serializer.validated_data.get("dry_run", False),
        )
        return Response(result)

    def perform_create(self, serializer):
        integration_config = serializer.validated_data.pop("integration_config", None)
        remote_object_id = serializer.validated_data.pop("remote_object_id", None)

        # Create the local object first
        super().perform_create(serializer)
        instance = serializer.instance

        if not integration_config:
            return
        # save() pushes nothing on creation (INTEGRATION_SYNC_ON_CREATE), so
        # only the selected provider is touched: link the given remote object,
        # or create a new one there.
        if remote_object_id:
            self._link_remote_object(instance, integration_config, remote_object_id)
        else:
            try:
                logger.info(
                    "Creating remote object for Applied Control",
                    applied_control_id=instance.id,
                    integration_config_id=integration_config.id,
                )
                sync_object_to_integrations.schedule(
                    args=(
                        ContentType.objects.get_for_model(self.model),
                        serializer.instance.id,
                        [integration_config.id],
                        ["name", "description", "status", "priority"],
                    ),
                    delay=1,  # Small delay to ensure transaction is committed
                )

            except Exception:
                logger.error(
                    "Error creating remote object for Applied Control",
                    applied_control_id=instance.id,
                    exc_info=True,
                )

    def perform_update(self, serializer):
        integration_config = serializer.validated_data.pop("integration_config", None)
        remote_object_id = serializer.validated_data.pop("remote_object_id", None)

        super().perform_update(serializer)
        if integration_config and remote_object_id:
            self._link_remote_object(
                serializer.instance, integration_config, remote_object_id
            )

    def _link_remote_object(self, instance, integration_config, remote_object_id):
        try:
            logger.info(
                "Attaching applied control to external object",
                applied_control_id=instance.id,
                remote_id=remote_object_id,
            )
            # Upsert: SyncMapping is unique on (configuration, content_type,
            # local_object_id); relinking must reuse the row instead of
            # raising IntegrityError (swallowed below → silent relink loss).
            sync_mapping, _ = SyncMapping.objects.update_or_create(
                configuration=integration_config,
                content_type=ContentType.objects.get_for_model(self.model),
                local_object_id=instance.id,
                defaults={
                    "remote_id": remote_object_id,
                    "sync_status": SyncMapping.SyncStatus.PENDING,
                },
            )
            sync_object_to_integrations.schedule(
                args=(
                    sync_mapping.content_type,
                    instance.id,
                    [integration_config.id],
                    ["status"],
                ),
                delay=1,  # Small delay to ensure transaction is committed
            )

        except Exception:
            logger.error("Error creating SyncMapping", exc_info=True)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get linked models choices")
    def linked_models(self, request):
        """Return available model types that can be linked to applied controls"""
        choices = [{"value": "--", "label": "--"}]
        choices += [
            {"value": key, "label": label}
            for key, label in APPLIED_CONTROL_LINKED_FIELDS
        ]
        return Response(choices)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(AppliedControl.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get category choices")
    def category(self, request):
        return Response(dict(AppliedControl.CATEGORY))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get csf_function choices")
    def csf_function(self, request):
        return Response(dict(AppliedControl.CSF_FUNCTION))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get priority choices")
    def priority(self, request):
        return Response(dict(AppliedControl.PRIORITY))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get effort choices")
    def effort(self, request):
        return Response(dict(AppliedControl.EFFORT))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get impact choices")
    def control_impact(self, request):
        return Response(dict(AppliedControl.IMPACT))

    @action(detail=False, name="Get all applied controls owners")
    def owner(self, request):
        return Response(self._viewable_actors(applied_controls__isnull=False))

    @action(detail=False, name="Get updatable measures")
    def updatables(self, request):
        object_ids_change = RoleAssignment.get_changeable_object_ids(
            request.user, AppliedControl
        )

        return Response({"results": list(object_ids_change)})

    @action(detail=False, methods=["get"], name="Get applied controls analytics")
    def analytics(self, request):
        """Aggregated analytics over the filtered applied-controls queryset.

        Respects the same filterset as the list endpoint, so the analytics page
        can carry the table's current filters through verbatim.
        """
        qs = self.filter_queryset(self.get_queryset())
        return Response(
            ActionPlanBudgetOverview.compute_budget_overview(qs, request.user)
        )

    @action(detail=False, methods=["get"], name="Get experimental control reliance")
    def reliance(self, request):
        from core.control_reliance import build

        return Response(build(super().get_queryset(), request.user))

    @action(
        detail=False, name="Something"
    )  # Write a good name for the "name" keyword argument
    def per_status(self, request):
        data = applied_control_per_status(request.user)
        return Response({"results": data})

    @action(detail=False, name="Counts per folder and status for the kanban board")
    def counts_per_folder(self, request):
        """Per-swimlane totals for the kanban board.

        The board shows one card per control, so loading every row just to
        count them does not scale. This returns the same numbers from one
        aggregate query, honouring the caller's filters and visibility, which
        lets the board render truthful headers while fetching cards only for
        the swimlanes the user actually opens.
        """
        queryset = self.filter_queryset(self.get_queryset())
        # order_by() clears the model's default ordering: left in place, `name`
        # joins the GROUP BY and every control comes back as its own group.
        rows = (
            queryset.values("folder_id", "status")
            .annotate(count=Count("id"))
            .order_by()
        )

        per_folder: dict = defaultdict(dict)
        total = 0
        for row in rows:
            status = row["status"] or AppliedControl.Status.UNDEFINED
            per_folder[row["folder_id"]][status] = row["count"]
            total += row["count"]

        results = [
            {
                "folder": {"id": str(folder.id), "str": str(folder)},
                "per_status": per_folder[folder.id],
                "count": sum(per_folder[folder.id].values()),
            }
            for folder in Folder.objects.filter(id__in=list(per_folder.keys()))
        ]
        results.sort(key=lambda entry: entry["folder"]["str"].lower())

        return Response({"results": results, "total": total})

    @action(detail=False, name="Get the ordered todo applied controls")
    def todo(self, request):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        measures = sorted(
            AppliedControl.objects.filter(id__in=object_ids_view)
            .filter(eta__lte=date.today() + timedelta(days=30))
            .exclude(status="active")
            .order_by("eta"),
            key=lambda mtg: mtg.get_ranking_score(),
            reverse=True,
        )

        ranking_scores = {str(mtg.id): mtg.get_ranking_score() for mtg in measures}

        measures = self._mask_related_objects(
            AppliedControlReadSerializer(measures, many=True)
        )

        # How to add ranking_score directly in the serializer ?

        for i in range(len(measures)):
            measures[i]["ranking_score"] = ranking_scores[measures[i]["id"]]

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": measures})

    @action(detail=False, name="Get the secuity measures to review")
    def to_review(self, request):
        measures = self._mask_related_objects(
            AppliedControlReadSerializer(measures_to_review(request.user), many=True)
        )

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": measures})

    @action(detail=False, methods=["get"])
    def get_controls_info(self, request):
        folder_id = request.query_params.get("folder", None)
        scoped_folder = (
            Folder.objects.get(id=folder_id) if folder_id else Folder.get_root_folder()
        )

        view_ac_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl, scoped_folder
        )
        view_ca_ids = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment, scoped_folder
        )
        view_ra_ids = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment, scoped_folder
        )

        ac_qs = AppliedControl.objects.filter(id__in=view_ac_ids).only("id", "name")
        ca_qs = ComplianceAssessment.objects.filter(id__in=view_ca_ids).only(
            "id", "name"
        )
        ra_qs = RiskAssessment.objects.filter(id__in=view_ra_ids).only("id", "name")

        ac_ids = list(ac_qs.values_list("id", flat=True))
        ca_ids = set(ca_qs.values_list("id", flat=True))
        ra_ids = set(ra_qs.values_list("id", flat=True))

        audit_rows = (
            RequirementAssessment.objects.filter(
                compliance_assessment_id__in=ca_ids, applied_controls__id__in=ac_ids
            )
            .values("compliance_assessment_id", "applied_controls")
            .annotate(coverage=Count("id"))
        )

        risk_rows = (
            RiskScenario.objects.filter(
                risk_assessment_id__in=ra_ids, applied_controls__id__in=ac_ids
            )
            .values("risk_assessment_id", "applied_controls")
            .annotate(coverage=Count("id"))
        )

        links = []
        used_audit_ids = set()
        used_ra_ids = set()

        ac_counter = {ac_id: 0 for ac_id in ac_ids}

        for row in audit_rows:
            ca_id = row["compliance_assessment_id"]
            ac_id = row["applied_controls"]
            cov = row["coverage"]
            links.append({"source": ca_id, "target": ac_id, "coverage": cov})
            used_audit_ids.add(ca_id)
            ac_counter[ac_id] = ac_counter.get(ac_id, 0) + cov

        for row in risk_rows:
            ra_id = row["risk_assessment_id"]
            ac_id = row["applied_controls"]
            cov = row["coverage"]
            links.append({"source": ra_id, "target": ac_id, "coverage": cov})
            used_ra_ids.add(ra_id)
            ac_counter[ac_id] = ac_counter.get(ac_id, 0) + cov

        nodes = []

        for ac in ac_qs:
            nodes.append(
                {
                    "id": ac.id,
                    "label": ac.name,
                    "shape": "hexagon",
                    "counter": ac_counter.get(ac.id, 0),
                    "color": "#47e845",
                }
            )

        for audit in ca_qs.filter(id__in=used_audit_ids):
            nodes.append(
                {
                    "id": audit.id,
                    "label": audit.name,
                    "shape": "circle",
                    "color": "#5D4595",
                }
            )

        for ra in ra_qs.filter(id__in=used_ra_ids):
            nodes.append(
                {"id": ra.id, "label": ra.name, "shape": "square", "color": "#E6499F"}
            )

        return Response({"nodes": nodes, "links": links})

    @action(detail=False, name="Get priority chart data")
    def priority_chart_data(self, request):
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, self.model
        )
        qs = self.model.objects.filter(id__in=viewable_controls_ids).exclude(
            status="active"
        )

        data = {
            "--": [],
            "to_do": [],
            "in_progress": [],
            "on_hold": [],
            "deprecated": [],
        }
        angle_offsets = {"4": 0, "3": 90, "1": 180, "2": 270}
        status_offset = {
            "--": 4,
            "to_do": 12,
            "in_progress": 20,
            "on_hold": 28,
            "deprecated": 36,
        }

        not_displayed_cnt = 0

        p_dict = qs.aggregate(
            p1=Count("priority", filter=Q(priority=1)),
            p2=Count("priority", filter=Q(priority=2)),
            p3=Count("priority", filter=Q(priority=3)),
            p4=Count("priority", filter=Q(priority=4)),
        )
        for ac in qs:
            if ac.priority:
                if ac.eta:
                    days_countdown = min(100, ac.days_until_eta)
                    # how many days until the ETA
                else:
                    days_countdown = 100
                impact_factor = 5 + ac.links_count

                # angle = angle_offsets[str(ac.priority)]+ (next(offsets) % 80) + random.randint(1,4)
                angle = (
                    angle_offsets[str(ac.priority)]
                    + status_offset[ac.status]
                    + random.randint(1, 40)
                )
                # angle = angle_offsets[str(ac.priority)] + next(offsets)

                vector = [
                    days_countdown,
                    angle,
                    impact_factor,
                    f"[{ac.priority}] {str(ac)}",
                    ac.status,
                    ac.id,
                ]
                if ac.status:
                    data[ac.status].append(vector)
                else:
                    data["unclassified"].append(vector)
            else:
                print("priority unset - add it to triage lot")
                not_displayed_cnt += 1

        data["not_displayed"] = not_displayed_cnt
        data["priority_cnt"] = p_dict

        return Response(data)

    @action(detail=False, methods=["get"])
    def get_gantt_data(self, request):
        def format_date(input):
            return datetime.strftime(input, "%Y-%m-%d")

        entries = []
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        applied_controls = AppliedControl.objects.filter(
            id__in=viewable_controls_ids
        ).select_related("folder")

        for ac in applied_controls:
            if ac.eta:
                endDate = format_date(ac.eta)
                startDate = format_date(ac.start_date) if ac.start_date else endDate
                if ac.start_date:
                    startDate = format_date(ac.start_date)
                else:
                    startDate = format_date(ac.eta - timedelta(days=1))
                entries.append(
                    {
                        "id": ac.id,
                        "start": startDate,
                        "end": endDate,
                        "name": ac.name,
                        "progress": ac.progress_field,
                        "description": ac.description
                        if ac.description
                        else "(no description)",
                        "domain": ac.folder.name,
                    }
                )
        return Response(entries)

    @action(detail=False, methods=["get"])
    def impact_effort(self, request):
        """Viewable controls with their impact x effort quadrant and suggested priority.

        ?folder=<uuid> restricts to a domain and its subfolders; ?include_done=true keeps
        active/deprecated controls."""
        folder = None
        if folder_id := request.query_params.get("folder"):
            try:
                folder = Folder.objects.filter(id=UUID(folder_id)).first()
            except ValueError:
                return Response(
                    {"error": "invalidFolder"}, status=status.HTTP_400_BAD_REQUEST
                )
            if folder is None:
                # same answer as a folder the user cannot see: no existence oracle
                return Response([])
        controls = AppliedControl.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(
                request.user, AppliedControl, folder
            )
        ).annotate(
            editable=Exists(
                RoleAssignment.get_changeable_object_ids(
                    request.user, AppliedControl, folder
                ).filter(id=OuterRef("id"))
            )
        )
        if folder is not None:
            # focus mode adds Global back to the IAM scope; the filter must not
            controls = controls.filter(
                folder__in=folder.get_sub_folders(include_self=True)
            )
        if request.query_params.get("include_done") != "true":
            controls = controls.exclude(status__in=AppliedControl.DONE_STATUSES)

        rows = []
        for row in controls.values(
            "id",
            "ref_id",
            "name",
            "status",
            "priority",
            "control_impact",
            "effort",
            "eta",
            "folder_id",
            "folder__name",
            "editable",
        ).order_by("ref_id", "name"):
            quadrant = AppliedControl.get_quadrant(row["control_impact"], row["effort"])
            rows.append(
                {
                    "id": row["id"],
                    "ref_id": row["ref_id"],
                    "name": row["name"],
                    "status": row["status"],
                    "priority": row["priority"],
                    "impact": row["control_impact"],
                    "effort": row["effort"],
                    "eta": row["eta"],
                    "folder": {"id": row["folder_id"], "str": row["folder__name"]},
                    "quadrant": quadrant,
                    "suggested_priority": AppliedControl.QUADRANT_PRIORITY.get(
                        quadrant
                    ),
                    "editable": row["editable"],
                }
            )
        # same masking of unviewable folders as list/retrieve
        rows = self._filter_related_fields(
            rows, {"folder": Folder}, self._get_accessible_ids_map({Folder})
        )
        return Response(rows)

    @action(detail=False, methods=["post"])
    def apply_priority_suggestions(self, request):
        """Set priority to the quadrant suggestion for the given controls.

        Body: {"items": [{"id", "expected_priority", "suggested_priority"}]}: what the
        user saw. A control is only updated if, under a row lock, its priority still
        equals expected_priority and its quadrant still suggests suggested_priority,
        so a concurrent edit or ITSM sync is never overwritten. Each update goes
        through the write serializer and perform_update, as batch_action does."""
        items = request.data.get("items") if isinstance(request.data, dict) else None
        if not isinstance(items, list) or not 0 < len(items) <= BATCH_SIZE_LIMIT:
            return Response(
                {"error": "invalidItems", "max": BATCH_SIZE_LIMIT},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            seen = {
                UUID(str(item["id"])): (
                    item["expected_priority"],
                    item["suggested_priority"],
                )
                for item in items
            }
        except KeyError, TypeError, ValueError:
            return Response(
                {"error": "invalidItems"}, status=status.HTTP_400_BAD_REQUEST
            )

        ids = (
            AppliedControl.objects.filter(
                id__in=RoleAssignment.get_viewable_object_ids(
                    request.user, AppliedControl
                )
            )
            .filter(
                id__in=RoleAssignment.get_changeable_object_ids(
                    request.user, AppliedControl
                )
            )
            .filter(id__in=seen.keys())
            .values_list("id", flat=True)
        )
        from metrology.models import BuiltinMetricSample

        serializer_class = self.get_serializer_class(action="partial_update")
        updated = 0
        with BuiltinMetricSample.deferred_snapshots():
            for pk in list(ids):
                # per-row transaction: a failing hook rolls its row back, the rest go on
                try:
                    updated += self._apply_suggestion(pk, *seen[pk], serializer_class)
                except Exception:
                    logger.error(
                        "priority suggestion failed",
                        applied_control_id=pk,
                        exc_info=True,
                    )
        return Response({"updated": updated, "skipped": len(seen) - updated})

    def _apply_suggestion(self, pk, expected, shown, serializer_class) -> int:
        with transaction.atomic():
            control = AppliedControl.objects.select_for_update().filter(id=pk).first()
            if control is None:
                return 0
            suggestion = AppliedControl.QUADRANT_PRIORITY.get(
                AppliedControl.get_quadrant(control.control_impact, control.effort)
            )
            if (
                suggestion is None
                or suggestion != shown
                or control.priority != expected
                or control.priority == suggestion
            ):
                return 0
            serializer = serializer_class(
                control,
                data={"priority": suggestion},
                partial=True,
                context=self.get_serializer_context(),
            )
            if not serializer.is_valid():
                logger.warning(
                    "priority suggestion rejected by serializer",
                    applied_control_id=control.id,
                    errors=serializer.errors,
                )
                return 0
            self.perform_update(serializer)
            return 1

    @action(detail=False, methods=["get"])
    def get_timeline_info(self, request):
        entries = []
        COLORS_PALETTE = [
            "#F72585",
            "#7209B7",
            "#3A0CA3",
            "#4361EE",
            "#4CC9F0",
            "#A698DC",
        ]
        colorMap = {}
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        applied_controls = AppliedControl.objects.filter(
            id__in=viewable_controls_ids
        ).select_related("folder")

        for ac in applied_controls:
            if ac.eta:
                endDate = convert_date_to_timestamp(ac.eta)
                startDate = (
                    convert_date_to_timestamp(ac.start_date)
                    if ac.start_date
                    else endDate
                )
                entries.append(
                    {
                        "startDate": startDate,
                        "endDate": endDate,
                        "name": ac.name,
                        "description": ac.description
                        if ac.description
                        else "(no description)",
                        "domain": ac.folder.name,
                    }
                )
        color_cycle = cycle(COLORS_PALETTE)
        # Only the domains of the controls shown.
        for domain in sorted({entry["domain"] for entry in entries}):
            colorMap[domain] = next(color_cycle)
        return Response({"entries": entries, "colorMap": colorMap})

    @action(
        detail=True,
        name="Duplicate applied control",
        methods=["post"],
        serializer_class=AppliedControlDuplicateSerializer,
    )
    def duplicate(self, request, pk):
        serializer = AppliedControlDuplicateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if not RoleAssignment.is_object_accessible(
            request.user, "view", AppliedControl, UUID(pk)
        ):
            return Response(
                {"results": "applied control not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        applied_control = self.get_object()
        new_folder = data["folder"]
        target_models = [AppliedControl]
        if data["duplicate_evidences"]:
            target_models.append(Evidence)
        check_folder_add_permission(request.user, new_folder, *target_models)
        duplicate_applied_control = AppliedControl.objects.create(
            reference_control=applied_control.reference_control,
            name=data["name"],
            description=data["description"],
            folder=new_folder,
            # A copy gets its own number when they are automatic.
            ref_id=None if auto_ref_id_enabled() else applied_control.ref_id,
            category=applied_control.category,
            csf_function=applied_control.csf_function,
            priority=applied_control.priority,
            status=applied_control.status,
            start_date=applied_control.start_date,
            eta=applied_control.eta,
            expiry_date=applied_control.expiry_date,
            link=applied_control.link,
            effort=applied_control.effort,
            cost=applied_control.cost,
            progress_field=applied_control.progress_field,
        )
        duplicate_applied_control.owner.set(applied_control.owner.all())
        duplicate_applied_control.filtering_labels.set(
            applied_control.filtering_labels.all()
        )
        if data["duplicate_evidences"]:
            duplicate_related_objects(
                applied_control,
                duplicate_applied_control,
                new_folder,
                "evidences",
                request.user,
            )
            duplicate_applied_control.save()

        return Response(
            {
                "results": self._mask_related_objects(
                    AppliedControlReadSerializer(duplicate_applied_control)
                )
            }
        )

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        for item in AppliedControl.objects.filter(id__in=viewable_items):
            if my_map.get(item.folder.name) is None:
                my_map[item.folder.name] = {}
            my_map[item.folder.name].update({item.name: item.id})

        return Response(my_map)

    @action(detail=False, name="Generate data for applied controls impact graph")
    def impact_graph(self, request):
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        viewable = ViewableFilter(request.user)
        csf_functions_map = dict()
        categories = [{"name": "--"}]
        for i, option in enumerate(ReferenceControl.CSF_FUNCTION, 1):
            csf_functions_map[option[0]] = i
            categories.append({"name": option[1]})
        categories.append({"name": "requirements"})  # 7
        categories.append({"name": "scenarios"})  # 9
        categories.append({"name": "audits"})  # 8
        categories.append({"name": "risk assessments"})

        nodes = list()
        links = list()
        indexes = dict()
        idx_cnt = 0
        for ac in AppliedControl.objects.filter(id__in=viewable_controls_ids):
            ac_key = f"ac-{ac.id}"
            nodes.append(
                {
                    "name": ac.name,
                    "value": ac.name,
                    "category": csf_functions_map.get(ac.csf_function, 0),
                }
            )
            indexes[ac_key] = idx_cnt
            idx_cnt += 1
            # attached requirement_assessments
            for req in viewable(
                RequirementAssessment.objects.filter(applied_controls__id=ac.id)
            ):
                if not viewable.allows(req.compliance_assessment):
                    continue
                req_key = f"req-{req.id}"
                if req_key not in indexes:
                    # Add RequirementAssessment node only if it doesn't exist
                    nodes.append(
                        {
                            "name": req.requirement.ref_id
                            or req.requirement.safe_display_str,
                            "value": req.requirement.description
                            or req.requirement.safe_display_str,
                            "category": 7,
                            "symbol": "triangle",
                        }
                    )
                    indexes[req_key] = idx_cnt
                    idx_cnt += 1

                audit = req.compliance_assessment
                audit_key = f"audit-{audit.id}"
                if audit_key not in indexes:
                    nodes.append(
                        {
                            "name": audit.name,
                            "value": audit.framework.name,
                            "category": 9,
                            "symbol": "rect",
                        }
                    )
                    indexes[audit_key] = idx_cnt
                    idx_cnt += 1
                links.append({"source": indexes[audit_key], "target": indexes[req_key]})
                links.append({"source": indexes[ac_key], "target": indexes[req_key]})

            for sc in viewable(RiskScenario.objects.filter(applied_controls__id=ac.id)):
                if not viewable.allows(sc.risk_assessment):
                    continue
                sc_key = f"sc-{sc.id}"
                if sc_key not in indexes:
                    nodes.append(
                        {
                            "name": sc.ref_id,
                            "value": sc.name,
                            "category": 8,
                            "symbol": "diamond",
                        }
                    )
                    indexes[sc_key] = idx_cnt
                    idx_cnt += 1

                ra = sc.risk_assessment
                ra_key = f"ra-{ra.id}"
                if ra_key not in indexes:
                    nodes.append(
                        {
                            "name": ra.name,
                            "value": ra.name,
                            "category": 10,
                            "symbol": "rect",
                        }
                    )
                    indexes[ra_key] = idx_cnt
                    idx_cnt += 1
                links.append({"source": indexes[ra_key], "target": indexes[sc_key]})
                links.append({"source": indexes[ac_key], "target": indexes[sc_key]})

        return Response({"nodes": nodes, "categories": categories, "links": links})

    @action(detail=False, name="Get applied controls sunburst data")
    def sunburst_data(self, request):
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        queryset = AppliedControl.objects.filter(id__in=viewable_objects)

        # Build hierarchical structure: csf_function -> category -> priority -> status
        hierarchy = {}

        for control in queryset.select_related("folder"):
            # Level 1: CSF Function
            csf_function = (
                dict(AppliedControl.CSF_FUNCTION).get(
                    control.csf_function, "No CSF Function"
                )
                if control.csf_function
                else "No CSF Function"
            )
            if csf_function not in hierarchy:
                hierarchy[csf_function] = {}

            # Level 2: Category
            category = (
                dict(AppliedControl.CATEGORY).get(control.category, "No Category")
                if control.category
                else "No Category"
            )
            if category not in hierarchy[csf_function]:
                hierarchy[csf_function][category] = {}

            # Level 3: Priority
            priority = (
                dict(AppliedControl.PRIORITY).get(control.priority, "No Priority")
                if control.priority
                else "No Priority"
            )
            if priority not in hierarchy[csf_function][category]:
                hierarchy[csf_function][category][priority] = {}

            # Level 4: Status
            status = (
                dict(AppliedControl.Status.choices).get(control.status, "No Status")
                if control.status
                else "No Status"
            )
            if status not in hierarchy[csf_function][category][priority]:
                hierarchy[csf_function][category][priority][status] = 0
            hierarchy[csf_function][category][priority][status] += 1

        # CSF Function color mapping (matching NightingaleChart palette)
        csf_color_map = {
            "(undefined)": "#505372",
            "Govern": "#FAE482",
            "Identify": "#85C4EA",
            "Protect": "#B29BBA",
            "Detect": "#FAB647",
            "Respond": "#E47677",
            "Recover": "#8ACB93",
            "No CSF Function": "#505372",
        }

        # Convert to sunburst format
        def build_sunburst_data(data_dict, name="Root", level=0, parent_color=None):
            if isinstance(data_dict, int):
                result = {"name": name, "value": data_dict}
                if parent_color:
                    result["itemStyle"] = {"color": parent_color}
                return result

            children = []
            total_value = 0

            # Determine color for this level
            current_color = parent_color
            if level == 1 and name in csf_color_map:
                current_color = csf_color_map[name]

            for key, value in data_dict.items():
                child = build_sunburst_data(value, key, level + 1, current_color)
                children.append(child)
                total_value += child.get("value", 0)

            result = {"name": name, "value": total_value}
            if children:
                result["children"] = children

            # Apply color at all levels if we have a color
            if current_color and level >= 1:
                result["itemStyle"] = {"color": current_color}

            return result

        sunburst_data = []
        for csf_function, function_data in hierarchy.items():
            function_node = build_sunburst_data(function_data, csf_function, level=1)
            sunburst_data.append(function_node)

        return Response({"results": sunburst_data})

    @action(detail=True, methods=["post"], url_path="sync-to-reference-control")
    def sync_applied_controls(self, request, pk):
        dry_run = request.query_params.get("dry_run", True)
        if dry_run == "false":
            dry_run = False

        applied_control = self.get_object()
        reference_control = applied_control.reference_control
        changes: list[tuple[str, str]] = []  # List of (old_value, new_value) tuples.

        FIELDS_TO_SYNC: Final[list[str]] = [
            "category",
            "csf_function",
        ]

        for field_to_sync in FIELDS_TO_SYNC:
            reference_control_value = getattr(reference_control, field_to_sync)

            applied_control_value = getattr(applied_control, field_to_sync)
            if reference_control_value != applied_control_value:
                changes.append((reference_control_value, applied_control_value))

            setattr(applied_control, field_to_sync, reference_control_value)

        if dry_run:
            return Response(changes)

        skip_sync = all(
            field_to_sync not in AppliedControl.INTEGRATION_SYNCABLE_FIELDS
            for field_to_sync in FIELDS_TO_SYNC
        )
        applied_control.save(update_fields=FIELDS_TO_SYNC, skip_sync=skip_sync)

        return Response(changes)

    @action(detail=False, methods=["get"], name="MSS Excel Export")
    def mss_xlsx(self, request):
        """Export filtered applied controls in ANSSI MonServiceSécurisé format
        (Intitulé / Description / Catégorie). Maps csf_function to the 4 MSS
        categories: Gouvernance / Protection / Défense / Résilience.
        """
        queryset = self._get_export_queryset()

        template_path = (
            Path(__file__).resolve().parent.parent
            / "templates"
            / "core"
            / "Template_mesures_mss.xlsx"
        )
        wb = load_workbook(template_path)
        ws = wb["Template mesures"]

        MSS_CATEGORY_MAP = {
            "govern": "Gouvernance",
            "identify": "Gouvernance",
            "protect": "Protection",
            "detect": "Défense",
            "respond": "Défense",
            "recover": "Résilience",
        }
        # Coarse fallback when csf_function is null. Can only reach
        # Gouvernance / Protection — Défense and Résilience require csf_function.
        MSS_CATEGORY_FROM_AC_CATEGORY = {
            "policy": "Gouvernance",
            "process": "Gouvernance",
            "procedure": "Gouvernance",
            "technical": "Protection",
            "physical": "Protection",
        }

        def mss_category_for(control):
            return (
                MSS_CATEGORY_MAP.get(control.csf_function or "")
                or MSS_CATEGORY_FROM_AC_CATEGORY.get(control.category or "")
                or ""
            )

        # Clear the demo row R4 ("Mesure EXEMPLE") so it doesn't get imported.
        # ws.cell(..., value=None) is a no-op in openpyxl; assign via .value.
        for col in range(1, 4):
            ws.cell(row=4, column=col).value = ""

        # Data starts at R7 per the template (R6 is the data header).
        # Iterating the queryset directly — .iterator() would need chunk_size
        # because _get_export_queryset() applies prefetch_related.
        row = 7
        for control in queryset:
            ws.cell(row=row, column=1, value=escape_excel_formula(control.name or ""))
            ws.cell(
                row=row,
                column=2,
                value=escape_excel_formula(control.description or ""),
            )
            ws.cell(row=row, column=3, value=mss_category_for(control))
            row += 1

        # Extend the Catégorie dropdown if we wrote past the pre-validated range.
        last_data_row = row - 1
        if last_data_row > 106:
            for dv in ws.data_validations.dataValidation:
                if dv.type == "list" and dv.formula1 and "Gouvernance" in dv.formula1:
                    dv.sqref = f"C4 C7:C{last_data_row}"
                    break

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            'attachment; filename="applied-controls-mss.xlsx"'
        )
        return response


class MaskedListMixin:
    """`list` for the list views that are not a `BaseModelViewSet`: it masks, as
    that one does, the related objects the user cannot view."""

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(queryset if page is None else page, many=True)
        data = BaseModelViewSet(request=request)._mask_related_objects(
            serializer, model=queryset.model
        )
        if page is None:
            return Response(data)
        return self.get_paginated_response(data)


class ActionPlanList(MaskedListMixin, generics.ListAPIView):
    search_fields = ["name", "description", "ref_id"]
    filterset_class = AppliedControlFilterSet

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]
    ordering_fields = "__all__"
    ordering = ["eta"]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context.update({"pk": self.kwargs["pk"]})
        return context


class ActionPlanBudgetOverview:
    """Mixin that computes budget aggregation over an applied controls queryset."""

    @staticmethod
    def _safe_float(value, default=0):
        """Coerce a JSON-sourced value to float, returning default on failure."""
        try:
            return float(value)
        except TypeError, ValueError:
            return default

    @staticmethod
    def _compute_annual_cost(ctrl, daily_rate):
        """Compute annual cost without per-control GlobalSettings lookup."""
        if not isinstance(ctrl.cost, dict):
            return 0
        _f = ActionPlanBudgetOverview._safe_float
        build_cost = ctrl.cost.get("build", {})
        run_cost = ctrl.cost.get("run", {})
        amortization_period = _f(ctrl.cost.get("amortization_period", 1), 1) or 1
        annual_cost = 0
        build_fixed = _f(build_cost.get("fixed_cost", 0))
        build_people = _f(build_cost.get("people_days", 0))
        if build_fixed > 0:
            annual_cost += build_fixed / amortization_period
        if build_people > 0:
            annual_cost += (build_people * daily_rate) / amortization_period
        run_fixed = _f(run_cost.get("fixed_cost", 0))
        run_people = _f(run_cost.get("people_days", 0))
        if run_fixed > 0:
            annual_cost += run_fixed
        if run_people > 0:
            annual_cost += run_people * daily_rate
        return annual_cost

    @staticmethod
    def compute_budget_overview(queryset, user):
        from core.utils import get_global_currency, format_currency
        from global_settings.models import GlobalSettings
        from django.utils import timezone

        # Single DB hit for daily_rate instead of N hits via ctrl.annual_cost
        _f = ActionPlanBudgetOverview._safe_float
        daily_rate = _f(GlobalSettings.get_daily_rate(), 500)

        currency = get_global_currency()
        fmt = lambda v: format_currency(v, currency)
        today = timezone.localdate()

        # Defensive prefetch: top-owner/top-folder iteration touches M2M + FK
        if hasattr(queryset, "prefetch_related"):
            queryset = queryset.prefetch_related("owner").select_related("folder")

        controls = list(queryset)
        count = len(controls)
        by_status: dict = {}
        by_priority: dict = {}
        by_category: dict = {}
        by_csf_function: dict = {}
        eta_buckets = {
            "overdue": {"key": "overdue", "count": 0, "total": 0.0},
            "due_30d": {"key": "due_30d", "count": 0, "total": 0.0},
            "due_90d": {"key": "due_90d", "count": 0, "total": 0.0},
            "later": {"key": "later", "count": 0, "total": 0.0},
            "no_eta": {"key": "no_eta", "count": 0, "total": 0.0},
        }
        owner_counts: dict = {}
        folder_counts: dict = {}
        total_annual_cost = 0.0
        count_with_cost = 0
        progress_total = 0
        # Raw sums per build/run (cost vs man-days), not amortized/rate-converted
        build_fixed_total = 0.0
        build_days_total = 0.0
        run_fixed_total = 0.0
        run_days_total = 0.0
        allowed_actor_ids = viewable_actor_ids(user)

        for ctrl in controls:
            cost = ActionPlanBudgetOverview._compute_annual_cost(ctrl, daily_rate)
            if cost > 0:
                count_with_cost += 1
            total_annual_cost += cost
            progress_total += ctrl.progress_field or 0

            if isinstance(ctrl.cost, dict):
                build_cost = ctrl.cost.get("build", {})
                run_cost = ctrl.cost.get("run", {})
                build_fixed_total += _f(build_cost.get("fixed_cost", 0))
                build_days_total += _f(build_cost.get("people_days", 0))
                run_fixed_total += _f(run_cost.get("fixed_cost", 0))
                run_days_total += _f(run_cost.get("people_days", 0))

            # by status — keep `status` for backwards-compat; add raw `key` for i18n
            s = ctrl.status or "_unset"
            status_label = ctrl.get_status_display() if ctrl.status else "not_set"
            bucket = by_status.setdefault(
                s,
                {"key": s, "status": status_label, "count": 0, "total": 0.0},
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # by priority
            p = ctrl.priority if ctrl.priority is not None else "_unset"
            priority_label = (
                ctrl.get_priority_display() if ctrl.priority is not None else "not_set"
            )
            bucket = by_priority.setdefault(
                p,
                {
                    "key": str(p),
                    "priority": priority_label,
                    "count": 0,
                    "total": 0.0,
                },
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # by category
            c = ctrl.category or "_unset"
            category_label = ctrl.get_category_display() if ctrl.category else "not_set"
            bucket = by_category.setdefault(
                c,
                {"key": c, "category": category_label, "count": 0, "total": 0.0},
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # by csf_function
            f = ctrl.csf_function or "_unset"
            csf_label = (
                ctrl.get_csf_function_display() if ctrl.csf_function else "not_set"
            )
            bucket = by_csf_function.setdefault(
                f,
                {
                    "key": f,
                    "csf_function": csf_label,
                    "count": 0,
                    "total": 0.0,
                },
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # eta buckets
            if ctrl.eta is None:
                eta_buckets["no_eta"]["count"] += 1
                eta_buckets["no_eta"]["total"] += cost
            else:
                delta_days = (ctrl.eta - today).days
                if delta_days < 0:
                    key = "overdue"
                elif delta_days <= 30:
                    key = "due_30d"
                elif delta_days <= 90:
                    key = "due_90d"
                else:
                    key = "later"
                eta_buckets[key]["count"] += 1
                eta_buckets[key]["total"] += cost

            # top owners (M2M)
            for owner in ctrl.owner.all():
                owner_key, label = actor_bucket_identity(owner, allowed_actor_ids)
                bucket = owner_counts.setdefault(
                    owner_key,
                    {
                        "key": owner_key,
                        "label": label,
                        "count": 0,
                        "total": 0.0,
                        "status_breakdown": {},
                        "priority_breakdown": {},
                    },
                )
                bucket["count"] += 1
                bucket["total"] += cost
                sb = bucket["status_breakdown"]
                sb_key = ctrl.status or "_unset"
                sb_entry = sb.setdefault(
                    sb_key,
                    {"key": sb_key, "status": status_label, "count": 0},
                )
                sb_entry["count"] += 1
                pb_entry = bucket["priority_breakdown"].setdefault(
                    str(p),
                    {"key": str(p), "priority": priority_label, "count": 0},
                )
                pb_entry["count"] += 1

            # top folders — same: key by folder_id so two folders sharing a name don't merge
            folder_key = str(ctrl.folder_id) if ctrl.folder_id else "_unset"
            folder_label = ctrl.folder.name if ctrl.folder_id else "not_set"
            bucket = folder_counts.setdefault(
                folder_key,
                {"key": folder_key, "label": folder_label, "count": 0, "total": 0.0},
            )
            bucket["count"] += 1
            bucket["total"] += cost

        # Pre-format totals with proper currency position
        for bucket in by_status.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in by_priority.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in by_category.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in by_csf_function.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in eta_buckets.values():
            bucket["total_display"] = fmt(bucket["total"])
        # Query params that select each ETA bucket, in the table's date filter format.
        d30 = (today + timedelta(days=30)).isoformat()
        d90 = (today + timedelta(days=90)).isoformat()
        eta_buckets["overdue"]["filter"] = {"eta__lt": today.isoformat()}
        eta_buckets["due_30d"]["filter"] = {
            "eta__gte": today.isoformat(),
            "eta__lte": d30,
        }
        eta_buckets["due_90d"]["filter"] = {
            "eta__gte": (today + timedelta(days=31)).isoformat(),
            "eta__lte": d90,
        }
        eta_buckets["later"]["filter"] = {"eta__gt": d90}
        eta_buckets["no_eta"]["filter"] = {"eta__isnull": "true"}

        top_owners = sorted(
            owner_counts.values(), key=lambda x: x["count"], reverse=True
        )[:10]
        for bucket in top_owners:
            bucket["total_display"] = fmt(bucket["total"])
            # Flatten status_breakdown dict → list sorted by count desc for stable rendering
            bucket["status_breakdown"] = sorted(
                bucket["status_breakdown"].values(),
                key=lambda x: x["count"],
                reverse=True,
            )
            bucket["priority_breakdown"] = sorted(
                bucket["priority_breakdown"].values(),
                key=lambda x: x["key"],
            )

        top_folders = sorted(
            folder_counts.values(), key=lambda x: x["count"], reverse=True
        )[:10]
        for bucket in top_folders:
            bucket["total_display"] = fmt(bucket["total"])

        return {
            "count": count,
            "count_with_cost": count_with_cost,
            # Plain mean of the controls' progress; null when the plan is empty.
            "average_progress": round(progress_total / count, 1) if count else None,
            "total_annual_cost": round(total_annual_cost, 2),
            "total_annual_cost_display": fmt(round(total_annual_cost, 2)),
            "currency": currency,
            "by_status": [v for v in by_status.values() if v["count"] > 0],
            "by_priority": [v for v in by_priority.values() if v["count"] > 0],
            "by_category": [v for v in by_category.values() if v["count"] > 0],
            "by_csf_function": [v for v in by_csf_function.values() if v["count"] > 0],
            "eta_buckets": list(eta_buckets.values()),
            "top_owners": top_owners,
            "top_folders": top_folders,
            "cost_breakdown": {
                "build": {
                    "fixed_cost": round(build_fixed_total, 2),
                    "fixed_cost_display": fmt(round(build_fixed_total, 2)),
                    "people_days": round(build_days_total, 2),
                },
                "run": {
                    "fixed_cost": round(run_fixed_total, 2),
                    "fixed_cost_display": fmt(round(run_fixed_total, 2)),
                    "people_days": round(run_days_total, 2),
                },
            },
        }


class UserRolesOnFolderList(generics.ListAPIView):
    filterset_fields = {}
    search_fields = ["email"]
    serializer_class = UserRolesOnFolderSerializer

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]
    # The serialized fields only: sorting on a full-view field (`is_superuser`,
    # `keep_local_login`...) would give its values away.
    ordering_fields = ["email", "first_name", "last_name", "is_active"]
    ordering = ["email"]

    _user_roles_map = None  # cached variable

    def get_queryset(self):
        folder = get_object_or_404(Folder, id=self.kwargs["pk"])

        # authorize
        viewable_ids = RoleAssignment.get_viewable_object_ids(self.request.user, Folder)

        if folder.id not in viewable_ids:
            raise PermissionDenied()

        # visibility - get user IDs the current user can see via IAM filtering
        visible_user_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, User
        )
        visible_ids = set(visible_user_ids) | {
            self.request.user.id
        }  # always include self

        # roles per user (no role filtering)
        raw_map = folder.get_user_roles()  # {user_id: [Role, ...]}

        # keep users that are visible AND have at least one role in raw_map
        self._user_roles_map = {
            uid: roles
            for uid, roles in raw_map.items()
            if uid in visible_ids and roles  # roles non-empty in raw_map
        }

        # Service account users are managed via /api/iam/service-accounts/.
        return User.objects.filter(id__in=self._user_roles_map.keys()).exclude(
            service_account__isnull=False
        )

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx.update(
            {
                "pk": self.kwargs["pk"],
                "user_roles_map": self._user_roles_map or {},
            }
        )
        return ctx

    def list(self, request, *args, **kwargs):
        if not RoleAssignment.is_access_allowed(
            user=self.request.user,
            perm=Permission.objects.get(codename="change_folder"),
            folder=get_object_or_404(Folder, id=self.kwargs["pk"]),
        ):
            raise PermissionDenied()

        return super().list(request, *args, **kwargs)


class ComplianceAssessmentActionPlanList(ActionPlanList):
    serializer_class = ComplianceAssessmentActionPlanSerializer

    def get_serializer_context(self):
        # `evidence_attachments` names evidences: only the ones the user can view
        context = super().get_serializer_context()
        context["viewable_evidences"] = RoleAssignment.get_viewable_object_ids(
            self.request.user, Evidence
        )
        return context

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        compliance_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            ComplianceAssessment,
            compliance_id,
        ):
            raise PermissionDenied()

        assessment = ComplianceAssessment.objects.get(id=compliance_id)
        requirement_assessments = assessment.get_requirement_assessments(
            include_non_assessable=True
        )

        qs = AppliedControl.objects.filter(
            requirement_assessments__in=requirement_assessments
        ).distinct()

        viewable_controls = RoleAssignment.get_viewable_object_ids(
            self.request.user, AppliedControl
        )
        return qs.filter(id__in=viewable_controls)


class ComplianceAssessmentEvidenceList(MaskedListMixin, generics.ListAPIView):
    serializer_class = ComplianceAssessmentEvidenceSerializer
    filterset_fields = {
        "folder": ["exact"],
        "status": ["exact"],
        "owner": ["exact"],
        "name": ["icontains"],
        "expiry_date": ["exact", "lte", "gte"],
        "created_at": ["exact", "lte", "gte"],
        "updated_at": ["exact", "lte", "gte"],
    }
    search_fields = ["name", "description"]
    ordering_fields = ["name", "status", "updated_at", "expiry_date"]
    ordering = ["name"]

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context.update(
            {
                "pk": self.kwargs["pk"],
                "indirect_evidence_links": self._get_indirect_evidence_links(),
            }
        )
        return context

    def _get_indirect_evidence_links(self):
        """Map (requirement_assessment_id, evidence_id) -> [names] of the applied
        controls and task templates linking that evidence to that requirement assessment.
        Computed once per request to avoid per-evidence queries.
        TaskNode.evidences is deprecated (evidences live on the task template)."""
        pk = self.kwargs["pk"]
        links = defaultdict(list)

        # Only expose applied controls and task templates the caller is allowed to view
        applied_controls = AppliedControl.objects.filter(
            requirement_assessments__compliance_assessment_id=pk,
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, AppliedControl
            ),
        ).distinct()
        task_templates = TaskTemplate.objects.filter(
            requirement_assessments__compliance_assessment_id=pk,
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, TaskTemplate
            ),
        ).distinct()

        for queryset in (applied_controls, task_templates):
            queryset = queryset.prefetch_related(
                "evidences",
                Prefetch(
                    "requirement_assessments",
                    queryset=RequirementAssessment.objects.filter(
                        compliance_assessment_id=pk,
                        id__in=RoleAssignment.get_viewable_object_ids(
                            self.request.user, RequirementAssessment
                        ),
                    ),
                ),
            )
            for via in queryset:
                evidence_ids = {e.id for e in via.evidences.all()}
                for req_assessment in via.requirement_assessments.all():
                    for evidence_id in evidence_ids:
                        links[(req_assessment.id, evidence_id)].append(via.name)
        return links

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        compliance_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            ComplianceAssessment,
            compliance_id,
        ):
            raise PermissionDenied()

        compliance_assessment = ComplianceAssessment.objects.get(id=compliance_id)
        if not is_field_visible_to(
            compliance_assessment,
            "evidences",
            audit_reader_role(self.request.user, compliance_assessment),
        ):
            return Evidence.objects.none()

        # Get visible evidences to filter result
        viewable_evidences = RoleAssignment.get_viewable_object_ids(
            self.request.user, Evidence
        )

        # Get all requirement assessments for this compliance assessment,
        # only walking through applied controls the caller is allowed to view
        viewable_applied_controls = AppliedControl.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, AppliedControl
            )
        ).prefetch_related("evidences")
        requirement_assessments = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, RequirementAssessment
            ),
        ).prefetch_related(
            "evidences",
            Prefetch("applied_controls", queryset=viewable_applied_controls),
        )

        # Collect evidence IDs from global, direct and indirect relationships
        evidence_ids = set()
        for evidence in compliance_assessment.evidences.all():
            if evidence.id in viewable_evidences:
                evidence_ids.add(evidence.id)
        for req_assessment in requirement_assessments:
            for evidence in req_assessment.evidences.all():
                if evidence.id in viewable_evidences:
                    evidence_ids.add(evidence.id)
            for applied_control in req_assessment.applied_controls.all():
                for evidence in applied_control.evidences.all():
                    if evidence.id in viewable_evidences:
                        evidence_ids.add(evidence.id)

        # Evidences linked through viewable task templates attached to the
        # compliance assessment or its requirement assessments
        task_templates = TaskTemplate.objects.filter(
            Q(compliance_assessments=compliance_assessment)
            | Q(requirement_assessments__in=requirement_assessments),
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, TaskTemplate
            ),
        ).distinct()
        task_evidence_ids = set(
            Evidence.objects.filter(task_templates__in=task_templates).values_list(
                "id", flat=True
            )
        )
        evidence_ids.update(task_evidence_ids & set(viewable_evidences))

        return Evidence.objects.filter(id__in=evidence_ids).distinct()


class RiskAssessmentActionPlanList(ActionPlanList):
    serializer_class = RiskAssessmentActionPlanSerializer

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        risk_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            RiskAssessment,
            risk_id,
        ):
            raise PermissionDenied()

        assessment = RiskAssessment.objects.get(id=risk_id)
        self.selection = resolve_selection(self.request, assessment)
        self.link_type = resolve_link_type(self.request)
        return action_plan_controls(
            self.request.user, self.selection.scenarios, self.link_type
        ).prefetch_related("assets")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        # Set by get_queryset; absent when the schema generator builds a serializer.
        selection = getattr(self, "selection", None)
        context["link_type"] = getattr(self, "link_type", None) or LINK_ALL
        if selection is not None and selection.active:
            context["selected_scenario_ids"] = {
                str(pk) for pk in selection.scenarios.values_list("id", flat=True)
            }
        return context


class ComplianceAssessmentActionPlanBudgetOverview(
    ActionPlanBudgetOverview, ComplianceAssessmentActionPlanList
):
    def get(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        return Response(self.compute_budget_overview(qs, request.user))


class FindingsAssessmentActionPlanBudgetOverview(
    ActionPlanBudgetOverview, ActionPlanList
):
    """Overview of a findings assessment's action plan: the controls linked to its findings.

    Mirrors the `findings_assessments` filter of the applied controls list, which
    feeds the action plan table of that page.
    """

    serializer_class = ActionPlanSerializer

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        findings_assessment_id = self.kwargs["pk"]
        if not RoleAssignment.is_object_readable(
            self.request.user, FindingsAssessment, findings_assessment_id
        ):
            raise PermissionDenied()
        viewable = RoleAssignment.get_viewable_object_ids(
            self.request.user, AppliedControl
        )
        return (
            AppliedControl.objects.filter(
                findings__findings_assessment=findings_assessment_id
            )
            .distinct()
            .filter(id__in=viewable)
        )

    def get(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        return Response(self.compute_budget_overview(qs, request.user))


class RiskAssessmentActionPlanBudgetOverview(
    ActionPlanBudgetOverview, RiskAssessmentActionPlanList
):
    def get(self, request, *args, **kwargs):
        # The unpaginated budget overview does not need the table's assets.
        qs = self.filter_queryset(self.get_queryset().prefetch_related(None))
        return Response(self.compute_budget_overview(qs, request.user))


class PolicyViewSet(AppliedControlViewSet):
    model = Policy
    usage_relations = (
        ("core.Evidence", "applied_controls"),
        ("core.Finding", "applied_controls"),
    )
    filterset_fields = [
        "folder",
        "csf_function",
        "status",
        "reference_control",
        "effort",
        "risk_scenarios",
        "requirement_assessments",
        "evidences",
    ]
    search_fields = ["name", "description", "ref_id"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get csf_function choices")
    def csf_function(self, request):
        return Response(dict(AppliedControl.CSF_FUNCTION))


class IntegerInFilter(df.BaseInFilter, df.NumberFilter):
    """Integer ``__in`` filter accepting repeated query params (``?foo=1&foo=2``).

    ``QueryArrayWidget`` collects the repeated values into a list and each one is
    cleaned through ``IntegerField`` (so non-integer input such as ``1.9`` is
    rejected with a 400 rather than silently truncated), then ``BaseInFilter``
    builds a single ``field IN (...)`` predicate. A form ``IntegerField`` is used
    instead of ``NumberFilter``'s default ``DecimalField`` because the target
    columns are ``SmallIntegerField``s.
    """

    field_class = FormIntegerField


class RiskScenarioFilter(GenericFilterSet):
    risk_assessment = df.ModelMultipleChoiceFilter(
        queryset=RiskAssessment.objects.all()
    )
    inactive_assessment = inactive_assessment_filter("risk_assessment")
    # Multi-value level filters: the matrix levels are dynamic (no fixed choices),
    # so we validate that values are integers without constraining them to a choice set.
    current_level = IntegerInFilter(field_name="current_level", widget=QueryArrayWidget)
    residual_level = IntegerInFilter(
        field_name="residual_level", widget=QueryArrayWidget
    )
    # Aliased filters for user-friendly query params
    folder = GenericFilterSet.UUIDInFilter(
        field_name="risk_assessment__folder",
        lookup_expr="in",
        widget=QueryArrayWidget,
        label="Folder ID",
    )
    perimeter = GenericFilterSet.UUIDInFilter(
        field_name="risk_assessment__perimeter",
        lookup_expr="in",
        widget=QueryArrayWidget,
        label="Perimeter ID",
    )
    within_tolerance = df.ChoiceFilter(
        choices=[("YES", "YES"), ("NO", "NO"), ("--", "--")],
        method="filter_within_tolerance",
    )
    applied_controls = df.ModelMultipleChoiceFilter(
        method="filter_applied_controls",
        queryset=AppliedControl.objects.all(),
    )
    exclude = df.UUIDFilter(
        method="filter_exclude",
        label="Exclude scenario",
    )
    # Same per-matrix rule as the analytics summary's high risks count.
    top_level = df.ChoiceFilter(
        choices=[
            ("inherent", "inherent"),
            ("current", "current"),
            ("residual", "residual"),
        ],
        method="filter_top_level",
    )

    def filter_top_level(self, queryset, name, value):
        return filter_top_risk_levels(queryset, f"{value}_level")

    def filter_within_tolerance(self, queryset, name, value):
        if value == "YES":
            return queryset.filter(
                risk_assessment__risk_tolerance__gte=0,
                current_level__lte=models.F("risk_assessment__risk_tolerance"),
            )
        elif value == "NO":
            return queryset.filter(
                risk_assessment__risk_tolerance__gte=0,
                current_level__gt=models.F("risk_assessment__risk_tolerance"),
            )
        elif value == "--":
            return queryset.filter(risk_assessment__risk_tolerance__lt=0)
        return queryset

    def filter_applied_controls(self, queryset, name, value):
        """Filter by both extra controls (applied_controls) and existing controls (existing_applied_controls)"""
        if value:
            return queryset.filter(
                Q(applied_controls__in=value) | Q(existing_applied_controls__in=value)
            ).distinct()
        return queryset

    def filter_exclude(self, queryset, name, value):
        """Exclude a specific scenario from the queryset"""
        if value:
            return queryset.exclude(id=value)
        return queryset

    class Meta:
        model = RiskScenario
        # Only include actual model fields here
        fields = {
            "name": ["exact"],
            "ref_id": ["exact"],
            "target_treatment_date": ["exact", "lte", "gte"],
            "current_impact": ["exact"],
            "current_proba": ["exact"],
            "current_level": ["exact"],
            "residual_impact": ["exact"],
            "residual_proba": ["exact"],
            "residual_level": ["exact"],
            "treatment": ["exact"],
            "threats": ["exact"],
            "assets": ["exact"],
            "existing_applied_controls": ["exact"],
            "security_exceptions": ["exact"],
            "owner": ["exact"],
            "vulnerabilities": ["exact"],
            "qualifications": ["exact"],
            "filtering_labels": ["exact"],
            "incidents": ["exact"],
        }


class RiskScenarioViewSet(GroupByMixin, ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows risk scenarios to be viewed or edited.
    """

    model = RiskScenario
    filterset_class = RiskScenarioFilter
    group_by_fields = {
        "folder": "risk_assessment__folder",
        "perimeter": "risk_assessment__perimeter",
        "risk_assessment": "risk_assessment",
        "treatment": "treatment",
        "owner": "owner",
    }
    ordering = ["ref_id"]
    search_fields = ["name", "description", "ref_id"]
    autocomplete_serializer_class = RiskScenarioAutocompleteSerializer

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "risk_assessment": {
                "source": "risk_assessment.name",
                "label": "risk_assessment",
                "escape": True,
            },
            "target_treatment_date": {
                "source": "target_treatment_date",
                "label": "target_treatment_date",
            },
            "treatment": {"source": "treatment", "label": "treatment"},
            "justification": {
                "source": "justification",
                "label": "justification",
                "escape": True,
            },
            "inherent_proba": {
                "source": "get_inherent_proba",
                "label": "inherent_proba",
                "format": lambda v: v.get("name", "--"),
            },
            "inherent_impact": {
                "source": "get_inherent_impact",
                "label": "inherent_impact",
                "format": lambda v: v.get("name", "--"),
            },
            "inherent_level": {
                "source": "get_inherent_risk",
                "label": "inherent_level",
                "format": lambda v: v.get("name", "--"),
            },
            "current_proba": {
                "source": "get_current_proba",
                "label": "current_proba",
                "format": lambda v: v.get("name", "--"),
            },
            "current_impact": {
                "source": "get_current_impact",
                "label": "current_impact",
                "format": lambda v: v.get("name", "--"),
            },
            "current_level": {
                "source": "get_current_risk",
                "label": "current_level",
                "format": lambda v: v.get("name", "--"),
            },
            "residual_proba": {
                "source": "get_residual_proba",
                "label": "residual_proba",
                "format": lambda v: v.get("name", "--"),
            },
            "residual_impact": {
                "source": "get_residual_impact",
                "label": "residual_impact",
                "format": lambda v: v.get("name", "--"),
            },
            "residual_level": {
                "source": "get_residual_risk",
                "label": "residual_level",
                "format": lambda v: v.get("name", "--"),
            },
            "owners": {
                "source": "owner",
                "label": "owners",
                "format": lambda qs: "|".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "threats": {
                "source": "threats",
                "label": "threats",
                "format": lambda qs: "|".join(
                    escape_excel_formula(t.name) for t in qs.all()
                ),
            },
            "assets": {
                "source": "assets",
                "label": "assets",
                "format": lambda qs: "|".join(
                    escape_excel_formula(a.name) for a in qs.all()
                ),
            },
            "vulnerabilities": {
                "source": "vulnerabilities",
                "label": "vulnerabilities",
                "format": lambda qs: "|".join(
                    escape_excel_formula(v.name) for v in qs.all()
                ),
            },
            "applied_controls": {
                "source": "applied_controls",
                "label": "applied_controls",
                "format": lambda qs: "|".join(
                    escape_excel_formula(c.name) for c in qs.all()
                ),
            },
            "existing_applied_controls": {
                "source": "existing_applied_controls",
                "label": "existing_applied_controls",
                "format": lambda qs: "|".join(
                    escape_excel_formula(c.name) for c in qs.all()
                ),
            },
            "qualifications": {
                "source": "qualifications",
                "label": "qualifications",
                "format": lambda qs: "|".join(
                    escape_excel_formula(q.name) for q in qs.all()
                ),
            },
            "filtering_labels": {
                "source": "filtering_labels",
                "label": "filtering_labels",
                "format": lambda qs: "|".join(
                    escape_excel_formula(label.label) for label in qs.all()
                ),
            },
        },
        "filename": "risk_scenarios_export",
        "select_related": ["risk_assessment"],
        "prefetch_related": [
            "owner",
            "threats",
            "assets",
            "vulnerabilities",
            "applied_controls",
            "existing_applied_controls",
            "qualifications",
            "filtering_labels",
        ],
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "autocomplete":
            return queryset.select_related("risk_assessment")
        return queryset.select_related(
            "risk_assessment",
            "risk_assessment__risk_matrix",
            "risk_assessment__perimeter",
            "risk_assessment__perimeter__folder",
            "risk_origin",
            "operational_scenario__ebios_rm_study",
        ).prefetch_related(
            "threats",
            "assets",
            "applied_controls",
            "existing_applied_controls",
            actor_prefetch("owner"),
            "security_exceptions",
            "threat_models",
            "vulnerabilities",
            "incidents",
            "qualifications",
            # str(antecedent) renders folder and risk_assessment: join them in the
            # prefetch query instead of two lookups per rendered scenario.
            Prefetch(
                "antecedent_scenarios",
                queryset=RiskScenario.objects.select_related(
                    "folder", "risk_assessment"
                ),
            ),
        )

    def _perform_write(self, serializer):
        if not serializer.validated_data.get(
            "ref_id"
        ) and serializer.validated_data.get("risk_assessment"):
            risk_assessment = serializer.validated_data["risk_assessment"]
            ref_id = RiskScenario.get_default_ref_id(risk_assessment)
            serializer.validated_data["ref_id"] = ref_id
        serializer.save()

    def perform_create(self, serializer):
        return self._perform_write(serializer)

    def perform_update(self, serializer):
        return self._perform_write(serializer)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get treatment choices")
    def treatment(self, request):
        return Response(dict(RiskScenario.TREATMENT_OPTIONS))

    @action(detail=False, name="Get qualifications count")
    def qualifications_count(self, request):
        folder_id = request.query_params.get("folder", None)
        return Response(
            {"results": qualifications_count_per_name(request.user, folder_id)}
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get probability choices")
    def probability(self, request, pk):
        undefined = {-1: "--"}
        _choices = {
            i: name
            for i, name in enumerate(
                x["name"] for x in self.get_object().get_matrix()["probability"]
            )
        }
        choices = undefined | _choices
        return Response(choices)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get impact choices")
    def impact(self, request, pk):
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in self.get_object().get_matrix()["impact"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get strength of knowledge choices")
    def strength_of_knowledge(self, request, pk):
        undefined = {-1: RiskScenario.DEFAULT_SOK_OPTIONS[-1]}
        _sok_choices = self.get_object().get_matrix().get("strength_of_knowledge")
        if _sok_choices is not None:
            sok_choices = dict(
                enumerate(
                    {
                        "name": x["name"],
                        "description": x.get("description"),
                        "symbol": x.get("symbol"),
                    }
                    for x in _sok_choices
                )
            )
        else:
            sok_choices = RiskScenario.DEFAULT_SOK_OPTIONS
        choices = undefined | sok_choices
        return Response(choices)

    @action(detail=False, name="Get risk count per level")
    def count_per_level(self, request):
        folder_id = request.query_params.get("folder", None)
        return Response(
            {
                "results": risks_count_per_level(
                    request.user,
                    None,
                    folder_id,
                    include_inherent=ff_is_enabled("inherent_risk"),
                )
            }
        )

    @action(detail=False, name="Get risk scenarios count per status")
    def per_status(self, request):
        return Response({"results": risk_per_status(request.user)})

    @action(
        detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated]
    )
    def default_ref_id(self, request):
        risk_assessment_id = request.query_params.get("risk_assessment")
        if not risk_assessment_id:
            return Response(
                {"error": "Missing 'risk_assessment' parameter."}, status=400
            )
        try:
            if not RoleAssignment.is_object_readable(
                request.user, RiskAssessment, risk_assessment_id
            ):
                return Response({"error": "Not found."}, status=404)
            risk_assessment = RiskAssessment.objects.get(pk=risk_assessment_id)

            # Use the class method to compute the default ref_id
            default_ref_id = RiskScenario.get_default_ref_id(risk_assessment)
            return Response({"results": default_ref_id})
        except Exception as e:
            logger.error("Error in default_ref_id", error=e)
            return Response(
                {"error": "Error in default_ref_id has occurred."}, status=400
            )

    @action(
        detail=True,
        methods=["post"],
        url_path="sync-to-actions",
    )
    def sync_to_applied_controls(self, request, pk):
        dry_run = request.query_params.get("dry_run", True)
        if dry_run == "false":
            dry_run = False
        reset_residual = request.data.get("reset_residual", False)
        risk_scenario = RiskScenario.objects.get(id=pk)

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_riskscenario"),
            folder=Folder.get_folder(risk_scenario),
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        if not dry_run and risk_scenario.is_locked:
            return Response(
                {"error": "riskAssessmentLocked"}, status=status.HTTP_403_FORBIDDEN
            )

        changes = risk_scenario.sync_to_applied_controls(
            reset_residual=reset_residual, dry_run=dry_run
        )
        # The controls are the scenario's links: like any link, one the user
        # cannot view is returned as {}.
        viewable = set(
            RoleAssignment.get_viewable_object_ids(request.user, AppliedControl).filter(
                id__in=[control.id for control in changes]
            )
        )
        controls = self._mask_related_objects(
            AppliedControlReadSerializer(
                [control for control in changes if control.id in viewable], many=True
            ),
            model=AppliedControl,
        )
        return Response(
            {"changes": [*controls, *[{}] * (len(changes) - len(controls))]}
        )


class RiskAcceptanceFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    approver = df.ModelMultipleChoiceFilter(queryset=User.objects.all())

    to_review = df.BooleanFilter(method="filter_to_review")

    def filter_to_review(self, queryset, name, value):
        if value:
            return (
                queryset.filter(expiry_date__lte=date.today() + timedelta(days=30))
                .filter(state__in=["submitted", "accepted"])
                .order_by("expiry_date")
            )

        return queryset

    class Meta:
        model = RiskAcceptance
        fields = {
            "state": ["exact"],
            "risk_scenarios": ["exact"],
            "expiry_date": ["exact", "lte", "gte", "lt", "gt", "month", "year"],
        }


class RiskAcceptanceViewSet(BaseModelViewSet):
    """
    API endpoint that allows risk acceptance to be viewed or edited.
    """

    permission_overrides = {
        "accept": "approve_riskacceptance",
        "reject": "approve_riskacceptance",
        "revoke": "approve_riskacceptance",
    }

    model = RiskAcceptance
    serializer_class = RiskAcceptanceWriteSerializer
    filterset_class = RiskAcceptanceFilterSet
    search_fields = ["name", "description", "justification", "ref_id"]

    def perform_create(self, serializer):
        instance = super().perform_create(serializer)
        if instance.state == "submitted":
            self._notify_state(self.request, instance, "submitted")
        return instance

    def perform_update(self, serializer):
        old_approver_id = serializer.instance.approver_id
        instance = super().perform_update(serializer)
        if instance.state == "submitted" and instance.approver_id != old_approver_id:
            from notifications.models import Notification

            Notification.objects.filter(
                recipient_id=old_approver_id,
                type="risk_acceptance_submitted",
                object_id=instance.id,
            ).delete()
            self._notify_state(self.request, instance, "submitted")
        return instance

    def _get_justification(self, request):
        raw_justification = request.data.get("justification", "")
        if not isinstance(raw_justification, str):
            return None, Response(
                {"error": "The justification field must be a string"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        justification = raw_justification.strip()
        max_len = RiskAcceptance._meta.get_field("justification").max_length
        if max_len and len(justification) > max_len:
            return None, Response(
                {"error": f"Justification must be at most {max_len} characters"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return justification, None

    @action(detail=False, name="Get acceptances to review")
    def to_review(self, request):
        acceptances = self._mask_related_objects(
            RiskAcceptanceReadSerializer(acceptances_to_review(request.user), many=True)
        )

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": acceptances})

    @staticmethod
    def _notify_state(request, risk_acceptance, state):
        from ..tasks import (
            send_risk_acceptance_decided_notification,
            send_risk_acceptance_submitted_notification,
        )

        user = request.user
        actor_name = f"{user.first_name} {user.last_name}".strip() or user.email
        acceptance_id = risk_acceptance.id
        try:
            if state == "submitted":
                transaction.on_commit(
                    lambda: send_risk_acceptance_submitted_notification(
                        acceptance_id, actor_name
                    ),
                    robust=True,
                )
            else:
                transaction.on_commit(
                    lambda: send_risk_acceptance_decided_notification(
                        acceptance_id, state, actor_name
                    ),
                    robust=True,
                )
        except Exception as e:
            logger.error(
                "Failed to queue risk acceptance notification",
                risk_acceptance_id=acceptance_id,
                error=e,
            )

    @staticmethod
    def _lock_in_state(risk_acceptance, *allowed_states, approver=None):
        """Re-read under lock: concurrent requests must not both validate the same
        starting state. Call it in the transaction that changes the state."""
        locked = RiskAcceptance.objects.select_for_update().get(pk=risk_acceptance.pk)
        if approver is not None and locked.approver_id != approver.pk:
            raise PermissionDenied(
                {"error": "Only the approver can decide on the risk acceptance"}
            )
        if locked.state not in allowed_states:
            raise PermissionDenied({"error": "riskAcceptanceStateDoesntAllowEdit"})
        return locked

    @action(detail=True, methods=["post"], name="Submit risk acceptance")
    def submit(self, request, pk):
        risk_acceptance = self.get_object()
        with transaction.atomic():
            risk_acceptance = self._lock_in_state(
                risk_acceptance, "created", "submitted"
            )
            if not risk_acceptance.approver:
                return Response(
                    {"error": "Missing 'approver' field"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            risk_acceptance.set_state("submitted")
        self._notify_state(request, risk_acceptance, "submitted")
        return Response({"results": "state updated to submitted"})

    # This set back risk acceptance to "Created"
    @action(detail=True, methods=["post"], name="Draft risk acceptance")
    def draft(self, request, pk):
        risk_acceptance = self.get_object()
        with transaction.atomic():
            self._lock_in_state(risk_acceptance, "created", "submitted").set_state(
                "created"
            )
        return Response({"results": "state updated back to created"})

    @action(detail=True, methods=["post"], name="Accept risk acceptance")
    def accept(self, request, pk):
        if request.user != self.get_object().approver:
            logger.error(
                "Only the approver can accept the risk acceptance",
                user=request.user,
                approver=self.get_object().approver,
            )
            raise PermissionDenied(
                {"error": "Only the approver can accept the risk acceptance"}
            )

        justification, res = self._get_justification(request)
        if justification is None:
            return res
        risk_acceptance = self.get_object()
        with transaction.atomic():
            risk_acceptance = self._lock_in_state(
                risk_acceptance, "submitted", approver=request.user
            )
            risk_acceptance.justification = justification
            risk_acceptance.set_state("accepted")
        self._notify_state(request, risk_acceptance, "accepted")
        return Response({"results": "state updated to accepted"})

    @action(detail=True, methods=["post"], name="Reject risk acceptance")
    def reject(self, request, pk):
        if request.user != self.get_object().approver:
            logger.error(
                "Only the approver can reject the risk acceptance",
                user=request.user,
                approver=self.get_object().approver,
            )
            raise PermissionDenied(
                {"error": "Only the approver can reject the risk acceptance"}
            )

        justification, res = self._get_justification(request)
        if justification is None:
            return res
        risk_acceptance = self.get_object()
        with transaction.atomic():
            risk_acceptance = self._lock_in_state(
                risk_acceptance, "submitted", approver=request.user
            )
            risk_acceptance.justification = justification
            risk_acceptance.set_state("rejected")
        self._notify_state(request, risk_acceptance, "rejected")
        return Response({"results": "state updated to rejected"})

    @action(detail=True, methods=["post"], name="Revoke risk acceptance")
    def revoke(self, request, pk):
        if request.user != self.get_object().approver:
            logger.error(
                "Only the approver can revoke the risk acceptance",
                user=request.user,
                approver=self.get_object().approver,
            )
            raise PermissionDenied(
                {"error": "Only the approver can revoke the risk acceptance"}
            )
        justification, res = self._get_justification(request)
        if justification is None:
            return res
        risk_acceptance = self.get_object()
        with transaction.atomic():
            risk_acceptance = self._lock_in_state(
                risk_acceptance, "accepted", approver=request.user
            )
            risk_acceptance.justification = justification
            risk_acceptance.set_state("revoked")
        self._notify_state(request, risk_acceptance, "revoked")
        return Response({"results": "state updated to revoked"})

    @action(detail=False, methods=["get"], name="Get waiting risk acceptances")
    def waiting(self, request):
        acceptance_count = RiskAcceptance.objects.filter(
            approver=request.user, state="submitted"
        ).count()
        return Response({"count": acceptance_count})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get state choices")
    def state(self, request):
        return Response(dict(RiskAcceptance.ACCEPTANCE_STATE))
