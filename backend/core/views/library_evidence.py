from openpyxl import Workbook
from openpyxl.styles import Font
import hashlib
import json
import mimetypes
import os
import uuid
import zipfile
import tempfile
from datetime import date, timedelta, timezone
from typing import Dict, Any, List, Optional
from django.db.models import (
    F,
    Count,
    Q,
    ExpressionWrapper,
    FloatField,
    OuterRef,
    Exists,
    Prefetch,
)
from django.contrib.contenttypes.models import ContentType

from collections import defaultdict
from uuid import UUID
import django_filters as df

import math
import shutil


import pandas as pd
import io


from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django.core.files.uploadedfile import UploadedFile

from core.base_models import auto_ref_id_enabled

from django.contrib.auth.models import Permission
from django.conf import settings
from django.core.files.storage import default_storage

from django.db import models, transaction
from django.forms import ValidationError
from django.http import FileResponse, HttpResponse, HttpRequest
from django.shortcuts import get_object_or_404
from iam.models import Folder, Permission, RoleAssignment, User
from rest_framework import permissions, serializers, status
from django.utils.translation import gettext_lazy as _
from rest_framework.decorators import (
    action,
)
from rest_framework.parsers import (
    FileUploadParser,
    FormParser,
    JSONParser,
    MultiPartParser,
)
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    ValidationError as DRFValidationError,
)


from core.helpers import *
from core.validators import sanitize_file_name
from core.answer_attachments import (
    safe_filename_header,
)
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    RequirementMappingSet,
    RiskScenario,
    StoredLibrary,
)
from core.utils import (
    escape_excel_formula,
    sanitize_xlsx_value,
    get_respondent_scoped_folder_ids,
    is_applicability_readable,
    is_field_visible_to,
    restrict_to_respondent_assignments,
)


from ..models import *
from ..serializers import *


DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000


from core import mailer


from .base import (
    BaseModelViewSet,
    ExportMixin,
    GenericFilterSet,
    LONG_CACHE_TTL,
    NullableModelChoiceFilter,
    _serve_attachment,
    actor_prefetch,
    build_evidence_archive_names,
    check_folder_add_permission,
    logger,
)


# Compliance Assessment


class FrameworkFilter(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    # Library-less customs (retired standalone editor): adoption candidates
    # for the library builder.
    library__isnull = df.BooleanFilter(field_name="library", lookup_expr="isnull")

    baseline = df.ModelChoiceFilter(
        queryset=ComplianceAssessment.objects.all(),
        method="filter_framework",
        label="Baseline",
    )

    in_domain_tree = df.BooleanFilter(
        method="filter_in_domain_tree",
        label="Has audits the domain tree can show",
    )

    def filter_in_domain_tree(self, queryset, name, value):
        from core.domain_tree import tree_audits

        used = tree_audits(self.request.user).values("framework_id")
        return queryset.filter(id__in=used) if value else queryset.exclude(id__in=used)

    def filter_framework(self, queryset, name, value):
        if not value:
            return queryset
        source_framework = value.framework
        target_framework_ids = list(
            RequirementMappingSet.objects.filter(
                source_framework=source_framework
            ).values_list("target_framework__id", flat=True)
        )
        target_framework_ids.append(source_framework.id)
        return queryset.filter(id__in=target_framework_ids)

    class Meta:
        model = Framework
        fields = ["provider"]


class ReorganisationConflict(Exception):
    """The tree moved under a reorganisation, or a staged delete is no longer empty."""

    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__("Folders staged for deletion are not empty")


class DraftValidationError(Exception):
    """Raised when a framework draft fails controlled validation checks."""

    def __init__(self, message: str):
        self.user_message = message
        super().__init__(message)


def _draft_record_label(record) -> str:
    """Human-readable label for a draft node/question/choice, used in
    DraftValidationError messages so users can locate the offending item."""
    for key in ("ref_id", "name", "text", "value"):
        v = record.get(key)
        if isinstance(v, str) and v.strip():
            return v[:50]
    return record.get("urn") or "unknown"


class FrameworkViewSet(BaseModelViewSet):
    """
    API endpoint that allows frameworks to be viewed or edited.
    """

    model = Framework
    filterset_class = FrameworkFilter
    search_fields = ["name", "description"]

    def _options_only(self) -> bool:
        request = getattr(self, "request", None)
        return (
            self.action == "list"
            and request is not None
            and request.query_params.get("options") == "true"
        )

    def get_serializer_class(self, **kwargs):
        if self._options_only():
            from core.serializers import FrameworkOptionsSerializer

            return FrameworkOptionsSerializer
        return super().get_serializer_class(**kwargs)

    def get_queryset(self):
        qs = super().get_queryset().select_related("folder", "library")

        if self._options_only():
            return qs

        # Annotate if the framework is dynamic (any question choice uses implementation groups)
        qs = qs.annotate(
            is_dynamic=Exists(
                QuestionChoice.objects.filter(
                    question__requirement_node__framework=OuterRef("pk"),
                    select_implementation_groups__isnull=False,
                ).exclude(select_implementation_groups=[])
            ),
            has_compliance_assessments_flag=Exists(
                ComplianceAssessment.objects.filter(framework=OuterRef("pk"))
            ),
            has_required_evidence=Exists(
                RequirementNode.objects.filter(
                    framework=OuterRef("pk"),
                    assessable=True,
                    evidence_required=True,
                )
            ),
            scale_bound_flag=ExpressionWrapper(
                Framework.scale_bound_q(OuterRef("pk")),
                output_field=models.BooleanField(),
            ),
        )

        return qs

    @action(detail=False, methods=["get"])
    def names(self, request):
        uuid_list = request.query_params.getlist("id[]", [])
        queryset = Framework.objects.filter(id__in=uuid_list).filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Framework)
        )

        return Response(
            {str(framework.id): framework.get_name_translated for framework in queryset}
        )

    @action(detail=True, methods=["get"])
    def tree(self, request, pk):
        _framework = self.get_object()
        return Response(
            get_sorted_requirement_nodes(
                RequirementNode.objects.filter(framework=_framework)
                .prefetch_related("questions", "questions__choices")
                .all(),
                None,
                _framework.max_score,
                _framework.min_score,
            )
        )

    @action(detail=True, methods=["get"], url_path="domain_tree")
    def domain_tree(self, request, pk):
        """This framework's audits summed up per domain, for the domain tree view.

        Query params:
          - campaign (uuid): narrow to one campaign's audits.
        """
        from core.domain_tree import build_domain_tree

        framework = self.get_object()  # checks read permission
        campaign_id = request.query_params.get("campaign") or None
        if campaign_id:
            try:
                UUID(campaign_id)
            except ValueError:
                return Response(
                    {"error": "invalid campaign"}, status=status.HTTP_400_BAD_REQUEST
                )
        return Response(build_domain_tree(request.user, framework, campaign_id))

    @action(detail=True, methods=["get"])
    def report(self, request, pk):
        """Cross-assessment report for one framework.

        Returns a flat list of RequirementAssessment rows across every
        ComplianceAssessment using this framework that the user can read,
        plus framework scoring metadata. Redacted fields (per CA's
        field_visibility for the viewer's role) come back as null so the
        row still contributes to domain/section counts.

        Every CA but deprecated ones participates by default; deprecated CAs
        are superseded by a newer audit on the same folder and would otherwise
        double-count requirements. Planned CAs count but carry no verdicts.

        Query params:
          - implementation_group (str): narrow to a single IG.
            Default honors each CA's selected_implementation_groups.
          - campaign (uuid): narrow to one campaign's audits. A campaign is
            already an explicit scope, so planned audits are kept — they are the
            normal state right after a launch and cannot double-count here.
          - statuses ("live"): count only live audits (LIVE_STATUSES below).
            Default counts every status but deprecated.
        """
        from .compliance import ComplianceAssessmentViewSet

        framework = self.get_object()  # checks read permission

        ig_filter = request.query_params.get("implementation_group") or None
        campaign_id = request.query_params.get("campaign") or None
        live_only = request.query_params.get("statuses") == "live"

        viewable_ca_ids = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )

        # Statuses considered "live" when `statuses=live`: planned and
        # deprecated CAs are then excluded from the rollups.
        LIVE_STATUSES = ("in_progress", "in_review", "done")
        if campaign_id:
            LIVE_STATUSES = LIVE_STATUSES + ("planned",)

        visible_cas_qs = (
            ComplianceAssessment.objects.filter(
                framework=framework,
                id__in=viewable_ca_ids,
            )
            .select_related("folder")
            .prefetch_related(
                "filtering_labels",
                "authors__user",
                "authors__team",
                "authors__entity",
            )
        )
        campaign_scope = None
        if campaign_id:
            visible_cas_qs = visible_cas_qs.filter(campaign_id=campaign_id)
            campaign = Campaign.objects.filter(
                id=campaign_id,
                id__in=RoleAssignment.get_viewable_object_ids(request.user, Campaign),
            ).first()
            if campaign:
                campaign_scope = {"id": str(campaign.id), "name": campaign.name}

        all_visible_cas = list(visible_cas_qs)

        # Full status breakdown across all visible CAs (before live-status filter)
        ca_status_counts: Dict[str, int] = {}
        for ca in all_visible_cas:
            key = ca.status or "unknown"
            ca_status_counts[key] = ca_status_counts.get(key, 0) + 1

        def is_counted(ca) -> bool:
            if live_only:
                return ca.status in LIVE_STATUSES
            return ca.status != "deprecated"

        cas = [ca for ca in all_visible_cas if is_counted(ca)]

        # Per-CA viewer role: respondent unless the user holds the full auditor
        # view (view_compliance_assessment_full) on the CA's folder. Computed once per CA.
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ca_viewer_roles = {
            ca.id: (
                "respondent"
                if (respondent_folders and ca.folder_id in respondent_folders)
                else "auditor"
            )
            for ca in cas
        }

        # Domain-tree inheritance overlay. Computed per live CA (column) against
        # its ancestor audits when the org-wide strategy is enabled; gated so the
        # default (none) adds no query cost.
        from core.audit_inheritance import (
            build_overlay_map,
            get_strategy,
            make_overlay_redactor,
            redact_overlay,
        )

        # The overlay carries values from other audits; they follow the same
        # per-CA field visibility as the row's own fields. Hidden verdicts are
        # kept out of the chain before the winner is picked, and the remaining
        # hidden values are redacted from the result. Ancestors are viewable
        # live audits on this framework, so they are in all_visible_cas unless
        # a campaign filter narrowed it; the redactor fetches those lazily.
        hidden_for_ca = make_overlay_redactor(
            all_visible_cas, respondent_folders, viewable_ca_ids=viewable_ca_ids
        )

        aggregation_strategy = get_strategy()
        overlays_by_ca: Dict[Any, Dict[str, Any]] = {}
        if aggregation_strategy != "none":
            for ca in cas:
                overlays_by_ca[ca.id] = build_overlay_map(
                    ca,
                    viewable_ca_ids=viewable_ca_ids,
                    strategy=aggregation_strategy,
                    hidden_for_ca=hidden_for_ca,
                )["overlay"]

        ras = (
            RequirementAssessment.objects.filter(
                compliance_assessment__in=cas,
                requirement__assessable=True,
            )
            .select_related(
                "requirement",
                "compliance_assessment",
                "compliance_assessment__folder",
            )
            .annotate(
                applied_controls_count=Count("applied_controls", distinct=True),
            )
            .prefetch_related(
                "evidences",
                "applied_controls__evidences",
            )
        )

        # Cache folder paths so we don't walk ancestry twice for the same folder.
        folder_path_cache: Dict[Any, List[Any]] = {}

        def folder_chain_for(folder) -> List[Any]:
            if folder is None:
                return []
            if folder.id not in folder_path_cache:
                folder_path_cache[folder.id] = list(folder.get_folder_full_path())
            return folder_path_cache[folder.id]

        def folder_path_for(folder) -> List[str]:
            return [f.name for f in folder_chain_for(folder)]

        # Non-assessable nodes that act as sections (the immediate parents of
        # assessable requirements). The frontend uses this to render the
        # section-then-requirement hierarchy without a second roundtrip.
        sections = [
            {
                "urn": node.urn,
                "ref_id": node.ref_id,
                "name": node.get_name_translated,
                "description": node.get_description_translated,
                "parent_urn": node.parent_urn,
            }
            for node in RequirementNode.objects.filter(
                framework=framework, assessable=False
            ).order_by(F("order_id").asc(nulls_last=True))
        ]
        section_urns = {section["urn"] for section in sections}

        # Each audit's scores, computed as on its own page (calculation method,
        # N/A anchoring, weights) over its in-scope requirements.
        from core.framework_report import (
            TOP_SECTION,
            audit_scores,
            inherited_requirement,
            requirement_scores,
            visible_layers,
        )

        def section_of(ra) -> str:
            """The report section of a requirement assessment, as the page groups them."""
            parent_urn = ra.requirement.parent_urn
            return parent_urn if parent_urn in section_urns else TOP_SECTION

        if any(
            ca.score_calculation_method
            == ComplianceAssessment.CalculationMethod.AVG_OF_AVG
            for ca in cas
        ):
            # Build the framework tree AVG_OF_AVG walks once, not once per audit.
            tree = ComplianceAssessment.framework_node_trees([framework.id]).get(
                framework.id
            )
            if tree is not None:
                for ca in cas:
                    ca.__dict__["framework_node_tree"] = tree
        audits_by_id = {ca.id: ca for ca in cas}
        visible_layers_by_ca = {
            ca.id: visible_layers(ca, ca_viewer_roles[ca.id]) for ca in cas
        }
        applicability_readable_by_ca = {
            ca.id: is_applicability_readable(ca, ca_viewer_roles[ca.id]) for ca in cas
        }
        in_scope_by_ca: Dict[Any, list] = defaultdict(list)
        # Requirement assessments as the combined view reads them, by CA then RA id.
        inherited_by_ca: Dict[Any, Dict[Any, Any]] = defaultdict(dict)

        rows: List[Dict[str, Any]] = []
        for ra in ras:
            ca = ra.compliance_assessment
            req = ra.requirement
            ig_list = req.implementation_groups or []
            selected = ca.selected_implementation_groups or []

            # honor each CA's selected IGs (empty selection means "all")
            if selected and not (set(ig_list) & set(selected)):
                continue
            # apply explicit IG filter on top
            if ig_filter and ig_filter not in ig_list:
                continue

            viewer_role = ca_viewer_roles[ca.id]

            def field(name, value):
                return value if is_field_visible_to(ca, name, viewer_role) else None

            folder_path = folder_path_for(ca.folder)

            # Distinct evidences reachable from this RA: directly attached
            # plus those attached through any of the linked applied controls.
            direct_evidence_ids = {e.id for e in ra.evidences.all()}
            indirect_evidence_ids: set = set()
            for ac in ra.applied_controls.all():
                for e in ac.evidences.all():
                    indirect_evidence_ids.add(e.id)
            total_evidence_ids = direct_evidence_ids | indirect_evidence_ids

            # Inheritance overlay for this (audit, requirement); None when
            # no ancestor audit covers it or the feature is off.
            overlay = redact_overlay(
                overlays_by_ca.get(ca.id, {}).get(str(req.id)),
                str(ca.id),
                hidden_for_ca,
            )
            audit = audits_by_id[ca.id]
            visible = visible_layers_by_ca[ca.id]
            in_scope_by_ca[ca.id].append(ra)
            inherited_ra = inherited_requirement(audit, ra, overlay)
            if inherited_ra is not None:
                inherited_by_ca[ca.id][ra.id] = inherited_ra

            rows.append(
                {
                    "requirement_assessment_id": str(ra.id),
                    "requirement_urn": req.urn,
                    "requirement_parent_urn": req.parent_urn,
                    "requirement_ref_id": req.ref_id,
                    "requirement_name": req.get_name_translated,
                    "requirement_description": req.get_description_translated,
                    "assessable": req.assessable,
                    "implementation_groups": ig_list,
                    "result": field("result", ra.result),
                    "extended_result": field("extended_result", ra.extended_result),
                    "status": field("status", ra.status),
                    "score": field("score", ra.score),
                    "documentation_score": field(
                        "documentation_score", ra.documentation_score
                    ),
                    "is_scored": field("is_scored", ra.is_scored),
                    # Implementation, documentation and maturity scores as the
                    # audit counts this requirement (N/A at the target when it
                    # anchors N/A); combined_scores is the combined view's
                    # reading, None when the row inherits nothing.
                    "scores": requirement_scores(audit, ra, visible, inherited=False),
                    "combined_scores": requirement_scores(
                        audit, inherited_ra, visible, inherited=True
                    )
                    if inherited_ra is not None
                    else None,
                    # Part of what the scores mean, so readable with them where
                    # compliance is readable or hidden from everyone (score-only
                    # audits); elsewhere it would disclose a hidden verdict.
                    "not_applicable": ra.result
                    == RequirementAssessment.Result.NOT_APPLICABLE
                    if applicability_readable_by_ca[ca.id]
                    else None,
                    "compliance_assessment_id": str(ca.id),
                    "compliance_assessment_name": ca.name,
                    "folder_id": str(ca.folder_id) if ca.folder_id else None,
                    "folder_path": folder_path,
                    "folder_path_str": " / ".join(folder_path),
                    "applied_controls_count": ra.applied_controls_count,
                    "evidences_count": len(total_evidence_ids),
                    "direct_evidences_count": len(direct_evidence_ids),
                    "indirect_evidences_count": len(
                        indirect_evidence_ids - direct_evidence_ids
                    ),
                    "inheritance": overlay,
                }
            )

        def scores_of(ca) -> Dict[str, Any]:
            """A counted audit's scores (total and per section) and their
            combined-view reading, None when it inherits nothing."""
            visible = visible_layers_by_ca[ca.id]
            in_scope = in_scope_by_ca[ca.id]
            inherited = inherited_by_ca[ca.id]
            return {
                # What the scores are on: the page only averages audits that
                # share a scale, and never combines several audits' sums.
                "score_scale": {
                    "min": ca.min_score,
                    "max": ca.max_score,
                    "calculation_method": ca.score_calculation_method,
                },
                # Score-only audits hide compliance: the page then leaves out
                # the compliance distribution and percentage.
                "result_visible": is_field_visible_to(
                    ca, "result", ca_viewer_roles[ca.id]
                ),
                "documentation_score_visible": ca.show_documentation_score
                and "documentation_score" in visible,
                "scores": audit_scores(
                    ca,
                    in_scope,
                    section_of=section_of,
                    visible=visible,
                    inherited_ids=frozenset(),
                ),
                "combined_scores": audit_scores(
                    ca,
                    [inherited.get(ra.id, ra) for ra in in_scope],
                    section_of=section_of,
                    visible=visible,
                    inherited_ids=inherited.keys(),
                )
                if inherited
                else None,
            }

        from core.cel_service import applicable_rules, is_numeric_rule

        def outcomes_of(ca) -> List[Dict[str, Any]] | None:
            """The audit's outcome verdicts and numbers the viewer may read."""
            role = ca_viewer_roles[ca.id]
            score_visible = is_field_visible_to(ca, "score", role)
            score_only = not is_field_visible_to(ca, "result", "auditor")
            verdict_visible = is_field_visible_to(ca, "result", role) or (
                score_only and score_visible
            )
            fired = ca.computed_outcome or {}
            values = ca.computed_values or {}
            failed = set(ca.outcome_errors or [])
            out = []
            for rule in applicable_rules(framework, ca.selected_implementation_groups):
                if rule.get("kind") in ("staircase", "weakest_link"):
                    continue
                ref_id = rule.get("ref_id")
                visible = score_visible if is_numeric_rule(rule) else verdict_visible
                if not visible:
                    continue
                if ref_id in failed:
                    out.append({"ref_id": ref_id, "error": True})
                elif is_numeric_rule(rule):
                    if values.get(ref_id) is not None:
                        out.append({"ref_id": ref_id, "value": values[ref_id]})
                else:
                    out.append({"ref_id": ref_id, "met": ref_id in fired})
            return out or None

        viewable_label_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, FilteringLabel)
        )
        viewable_actor_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, Actor)
        )

        # Audit-wide progress is withheld from respondents, who only see their assignments.
        progress_cas = [ca for ca in cas if ca_viewer_roles[ca.id] != "respondent"]
        total_map, assessed_map = (
            ComplianceAssessmentViewSet.get_requirement_counts(
                [ca.id for ca in progress_cas]
            )
            if progress_cas
            else ({}, {})
        )

        def progress_of(ca) -> int | None:
            total = total_map.get(ca.id)
            if total is None:
                return None
            return int(assessed_map[ca.id] / total * 100) if total else 0

        # Per-CA summary used by the frontend "detected assessments" drawer.
        # Includes every visible CA, counted or not, so users can see what
        # the live-status filter excluded. Only counted CAs carry scores.
        compliance_assessments = [
            {
                "id": str(ca.id),
                "name": ca.name,
                "status": ca.status,
                "folder_id": str(ca.folder_id) if ca.folder_id else None,
                "folder_path": folder_path_for(ca.folder),
                "folder_path_str": " / ".join(folder_path_for(ca.folder)),
                "folder_path_ids": [str(f.id) for f in folder_chain_for(ca.folder)],
                "eta": ca.eta,
                "due_date": ca.due_date,
                "progress": progress_of(ca),
                "labels": [
                    {"id": str(label.id), "name": label.label}
                    for label in ca.filtering_labels.all()
                    if label.id in viewable_label_ids
                ],
                "authors": [
                    {"id": str(actor.id), "name": str(actor)}
                    for actor in ca.authors.all()
                    if actor.id in viewable_actor_ids
                ],
                # A planned audit has not started: its verdicts would all read as not met.
                "outcomes": outcomes_of(ca)
                if ca.id in audits_by_id and ca.status != "planned"
                else None,
                "is_counted": is_counted(ca),
                **(
                    scores_of(audits_by_id[ca.id])
                    if ca.id in audits_by_id
                    else {
                        "score_scale": None,
                        "result_visible": False,
                        "documentation_score_visible": False,
                        "scores": None,
                        "combined_scores": None,
                    }
                ),
            }
            for ca in sorted(all_visible_cas, key=lambda c: (c.name or "").lower())
        ]

        return Response(
            {
                "framework": {
                    "id": str(framework.id),
                    "name": framework.get_name_translated or framework.name,
                    "min_score": framework.min_score,
                    "max_score": framework.max_score,
                    "scores_definition": framework.scores_definition,
                    "implementation_groups_definition": framework.get_implementation_groups_definition_translated(),
                    "outcomes_definition": [
                        {
                            key: rule.get(key)
                            for key in (
                                "ref_id",
                                "kind",
                                "annotation",
                                "label",
                                "implementation_groups",
                            )
                        }
                        | {
                            "translations": {
                                lang: {
                                    k: v
                                    for k, v in (t or {}).items()
                                    if k in ("annotation", "label")
                                }
                                for lang, t in (rule.get("translations") or {}).items()
                            }
                        }
                        for rule in framework.outcomes_definition or []
                        if rule.get("kind") not in ("staircase", "weakest_link")
                    ],
                    "sections": sections,
                },
                "rows": rows,
                "compliance_assessments": compliance_assessments,
                "ca_status_counts": ca_status_counts,
                "live_statuses": list(LIVE_STATUSES),
                "live_only": live_only,
                "aggregation_strategy": aggregation_strategy,
                "campaign": campaign_scope,
                "generated_at": timezone.now().isoformat(),
            }
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="requirement_evidences",
        permission_classes=[permissions.IsAuthenticated],
    )
    def requirement_evidences(self, request, pk):
        """Zip of the evidences of picked requirement assessments of this framework.

        JSON body:
          - requirement_assessments (uuids, required): the selection to export.
          - implementation_group (str): keep requirements of this group only.
        Each picked assessment is also checked against what the caller may see.
        """
        framework = self.get_object()
        if not RoleAssignment.is_object_readable(request.user, Framework, framework.id):
            raise NotFound()

        raw_ids = request.data.get("requirement_assessments")
        if not isinstance(raw_ids, list) or not raw_ids:
            return Response(
                {"error": "requirement_assessments is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            picked = {UUID(str(i)) for i in raw_ids}
        except ValueError:
            return Response(
                {"error": "invalid requirement assessment id"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ig_filter = request.data.get("implementation_group") or None

        audits = ComplianceAssessment.objects.filter(
            framework=framework,
            id__in=RoleAssignment.get_viewable_object_ids(
                request.user, ComplianceAssessment
            ),
            requirement_assessments__id__in=picked,
        ).distinct()
        viewable_evidences = set(
            RoleAssignment.get_viewable_object_ids(request.user, Evidence)
        )
        viewable_controls = set(
            RoleAssignment.get_viewable_object_ids(request.user, AppliedControl)
        )
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        audit_roles = {}
        allowed_ra_ids: set = set()
        for audit in audits.select_related("folder"):
            audit_roles[audit.id] = (
                "respondent"
                if respondent_folders and audit.folder_id in respondent_folders
                else "auditor"
            )
            scoped, _hidden = scoped_requirement_assessments(
                audit, request.user, include_non_assessable=False
            )
            allowed_ra_ids.update(
                ra.id
                for ra in scoped
                if ra.id in picked
                and (
                    not ig_filter
                    or ig_filter in (ra.requirement.implementation_groups or [])
                )
            )
        ras = (
            RequirementAssessment.objects.filter(id__in=allowed_ra_ids)
            .select_related("compliance_assessment__folder", "requirement")
            .prefetch_related(
                "evidences__revisions",
                "applied_controls__evidences__revisions",
            )
            .order_by(
                "compliance_assessment__folder__name",
                "compliance_assessment__name",
                "requirement__urn",
            )
        )
        requirements = {ra.requirement for ra in ras}

        def sanitize(name: str) -> str:
            return (
                sanitize_file_name((name or "").replace("/", "-").replace("\\", "-"))
                or "_"
            )

        from django.utils.translation import gettext

        index_wb = Workbook()
        index_ws = index_wb.active
        index_ws.title = gettext("Evidence")
        index_ws.append(
            [
                gettext("Domain"),
                gettext("Audit"),
                gettext("Requirement"),
                gettext("Evidence"),
                gettext("Applied control"),
                gettext("Link"),
            ]
        )
        domain_paths: dict = {}
        # (ra, evidence, carrying controls) per index row; files per audit.
        rows: list = []
        audit_evidences: dict = {}
        for ra in ras:
            ca = ra.compliance_assessment
            if ca.folder_id not in domain_paths:
                domain_paths[ca.folder_id] = (
                    " / ".join(f.name for f in ca.folder.get_folder_full_path())
                    if ca.folder
                    else ""
                )
            role = audit_roles[ca.id]
            evidences_visible = is_field_visible_to(ca, "evidences", role)
            direct = {e.id: e for e in ra.evidences.all()} if evidences_visible else {}
            controls = (
                [ac for ac in ra.applied_controls.all() if ac.id in viewable_controls]
                if evidences_visible
                and is_field_visible_to(ca, "applied_controls", role)
                else []
            )
            carriers: dict = {}
            for ac in controls:
                for e in ac.evidences.all():
                    carriers.setdefault(e.id, []).append(ac.name)
            indirect = {
                e.id: e
                for ac in controls
                for e in ac.evidences.all()
                if e.id not in direct
            }
            for evidence_id, evidence in {**direct, **indirect}.items():
                if evidence_id not in viewable_evidences:
                    continue
                audit_evidences.setdefault(ca.id, (ca, {}))[1][evidence_id] = evidence
                rows.append(
                    (
                        ra,
                        evidence,
                        ""
                        if evidence_id in direct
                        else ", ".join(carriers.get(evidence_id, [])),
                    )
                )

        # Each file once per audit; the index rows of every requirement point to it.
        to_write: list = []
        taken_dirs: set = set()
        for ca, evidences in audit_evidences.values():
            base_dir = (
                f"{sanitize(ca.folder.name if ca.folder else '')}/{sanitize(ca.name)}"
            )
            directory, counter = base_dir, 1
            while directory.lower() in taken_dirs:
                counter += 1
                directory = f"{base_dir} ({counter})"
            taken_dirs.add(directory.lower())
            names = build_evidence_archive_names(list(evidences.values()))
            for evidence in evidences.values():
                entry = names.get(evidence.id)
                revision = evidence.last_revision
                if not entry or not revision or not revision.attachment:
                    continue
                try:
                    size = revision.attachment.size
                except Exception:
                    logger.warning(
                        "evidence file unreadable, omitted from archive",
                        evidence_id=evidence.id,
                    )
                    continue
                to_write.append((ca, evidence, revision, f"{directory}/{entry}", size))

        max_mb = settings.EVIDENCE_EXPORT_MAX_SIZE_MB
        total = sum(item[4] for item in to_write)
        if max_mb and total > max_mb * 1_000_000:
            return Response(
                {
                    "error": "evidence_export_too_large",
                    "size_mb": math.ceil(total / 1_000_000),
                    "max_size_mb": max_mb,
                },
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        temp_file = tempfile.NamedTemporaryFile(delete=True, suffix=".zip")
        try:
            with zipfile.ZipFile(temp_file, "w") as zipf:
                written_paths: dict = {}
                for ca, evidence, revision, path, size in to_write:
                    try:
                        with default_storage.open(revision.attachment.name) as source:
                            with zipf.open(
                                path, "w", force_zip64=size > 2**31
                            ) as entry_file:
                                shutil.copyfileobj(source, entry_file, 1024 * 1024)
                        written_paths[(ca.id, evidence.id)] = path
                    except Exception:
                        logger.warning(
                            "evidence file unreadable, omitted from archive",
                            evidence_id=evidence.id,
                        )

                for ra, evidence, carried_by in rows:
                    ca = ra.compliance_assessment
                    written = written_paths.get((ca.id, evidence.id), "")
                    revision = evidence.last_revision
                    target = written or (revision.link if revision else "") or ""
                    index_ws.append(
                        [
                            escape_excel_formula(sanitize_xlsx_value(value))
                            for value in (
                                domain_paths[ca.folder_id],
                                ca.name,
                                ra.requirement.ref_id or ra.requirement.urn,
                                evidence.name,
                                carried_by,
                                target,
                            )
                        ]
                    )
                    if written or target.startswith(("http://", "https://")):
                        index_ws.cell(row=index_ws.max_row, column=6).hyperlink = target
                index_ws.freeze_panes = "A2"
                for cell in index_ws[1]:
                    cell.font = Font(bold=True)
                for column, width in zip("ABCDEF", (30, 30, 14, 40, 30, 60)):
                    index_ws.column_dimensions[column].width = width
                index_buffer = io.BytesIO()
                index_wb.save(index_buffer)
                zipf.writestr("index.xlsx", index_buffer.getvalue())
            if index_ws.max_row == 1:  # header only: nothing to export
                temp_file.close()
                return Response(status=status.HTTP_204_NO_CONTENT)
            temp_file.seek(0)
            if len(requirements) == 1:
                label = next(iter(requirements)).ref_id or "requirement"
                filename = f"{sanitize(framework.name)}-{sanitize(label)}-evidences.zip"
            else:
                filename = f"{sanitize(framework.name)}-evidences.zip"
            return FileResponse(temp_file, as_attachment=True, filename=filename)
        except Exception:
            temp_file.close()
            raise

    @action(detail=False, name="Get used frameworks")
    def used(self, request):
        viewable_framework = RoleAssignment.get_viewable_object_ids(
            request.user, Framework
        )
        viewable_assessments = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        _used_frameworks = (
            Framework.objects.filter(complianceassessment__isnull=False)
            .filter(id__in=viewable_framework)
            .filter(complianceassessment__id__in=viewable_assessments)
            .distinct()
        )
        used_frameworks = _used_frameworks.values("id", "name")
        for i in range(len(used_frameworks)):
            used_frameworks[i]["compliance_assessments_count"] = (
                ComplianceAssessment.objects.filter(framework=_used_frameworks[i].id)
                .filter(id__in=viewable_assessments)
                .count()
            )
        return Response({"results": used_frameworks})

    @action(
        detail=True, methods=["get"], name="Get framework coverage data from mappings"
    )
    def mapping_stats(self, request, pk):
        from core.mappings.engine import MappingEngine

        engine = MappingEngine()

        res = engine.paths_and_coverages(self.get_object().urn)
        return Response({"response": res})

    @action(detail=True, methods=["get"], name="Get target frameworks from mappings")
    def mappings(self, request, pk):
        framework = self.get_object()
        available_target_frameworks_objects = [framework]
        mappings = RequirementMappingSet.objects.filter(source_framework=framework)
        for mapping in mappings:
            available_target_frameworks_objects.append(mapping.target_framework)
        available_target_frameworks = FrameworkReadSerializer(
            available_target_frameworks_objects, many=True
        ).data
        return Response({"results": available_target_frameworks})

    @action(detail=False, name="Get provider choices")
    def provider(self, request):
        providers = set(
            Framework.objects.filter(
                provider__isnull=False,
                id__in=RoleAssignment.get_viewable_object_ids(request.user, Framework),
            ).values_list("provider", flat=True)
        )
        return Response({p: p for p in providers})

    @action(detail=True, methods=["get"], name="Framework as an Excel template")
    def excel_template(self, request, pk):
        fwk = self.get_object()
        req_nodes = list(
            RequirementNode.objects.filter(framework=fwk)
            .prefetch_related("questions__choices")
            .order_by("urn")
        )
        questions_by_node = {rn.id: rn.get_questions_translated for rn in req_nodes}
        has_questions = any(questions_by_node.values())
        entries = []

        for rn in req_nodes:
            entry = {
                "urn": rn.urn,
                "assessable": rn.assessable,
                "ref_id": rn.ref_id,
                "name": rn.get_name_translated,
                "description": rn.get_description_translated,
                "typical_evidence": rn.get_typical_evidence_translated,
                "annotation": rn.get_annotation_translated,
                "compliance_result": "",
                "requirement_progress": "",
                "score": "",
                "observations": "",
            }

            if has_questions:
                q_dict = questions_by_node.get(rn.id)
                if q_dict:
                    lines = []
                    for q_urn, question in q_dict.items():
                        q_text = question.get("text", "")
                        if not q_text:
                            continue
                        q_type = question.get("type")
                        if q_type == "multiple_choice":
                            choice_values = [
                                c.get("value", "") for c in question.get("choices", [])
                            ]
                            lines.append(
                                f"{q_text} (multiple) >> [{' / '.join(choice_values)}]"
                            )
                        elif q_type in ("text", "date"):
                            lines.append(f"{q_text} >> [free text]")
                        else:
                            choice_values = [
                                c.get("value", "") for c in question.get("choices", [])
                            ]
                            lines.append(f"{q_text} >> [{' / '.join(choice_values)}]")
                    entry["answers"] = "\n\n".join(lines)
                else:
                    entry["answers"] = ""

            entries.append(entry)

        # Create DataFrame from entries
        df = pd.DataFrame(entries)

        # Create BytesIO object
        buffer = io.BytesIO()

        # Create ExcelWriter with openpyxl engine
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False)

            # Get the worksheet
            worksheet = writer.sheets["Sheet1"]

            wrap_columns = [
                "name",
                "description",
                "typical_evidence",
                "annotation",
                "observations",
                "answers",
            ]

            wrap_indices = [
                df.columns.get_loc(col) + 1 for col in wrap_columns if col in df.columns
            ]

            from openpyxl.styles import Alignment

            for col_idx in wrap_indices:
                for row_idx in range(2, len(df) + 2):
                    cell = worksheet.cell(row=row_idx, column=col_idx)
                    cell.alignment = Alignment(wrap_text=True)

            for idx, col in enumerate(df.columns):
                column_width = 40
                if col in wrap_columns:
                    column_width = 60
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=idx + 1).column_letter
                ].width = column_width

        # Get the value of the buffer and return as response
        buffer.seek(0)

        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="{fwk.name}_template.xlsx"'
        )

        return response

    # --- Framework Builder Draft actions ---

    @action(
        detail=True,
        methods=["get"],
        url_path=r"serve-image/(?P<attachment_id>[0-9a-f-]+)",
    )
    def serve_image(self, request, pk=None, attachment_id=None):
        """Serve an image attachment belonging to this framework."""
        framework = self.get_object()
        # Match attachments on the framework directly or on its requirement nodes
        from core.models import RequirementNodeAttachment

        try:
            attachment = RequirementNodeAttachment.objects.get(
                Q(framework=framework) | Q(requirement_node__framework=framework),
                pk=attachment_id,
            )
        except RequirementNodeAttachment.DoesNotExist:
            return Response(
                {"error": "Attachment not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        content_type = (
            mimetypes.guess_type(attachment.file.name)[0] or "application/octet-stream"
        )
        response = HttpResponse(attachment.file.read(), content_type=content_type)
        safe_name = os.path.basename(attachment.file.name)
        response["Content-Disposition"] = f'inline; filename="{safe_name}"'
        return response


class RequirementNodeViewSet(BaseModelViewSet):
    """
    API endpoint that allows requirement groups to be viewed or edited.
    """

    model = RequirementNode
    filterset_fields = ["framework", "urn"]
    search_fields = ["name", "description"]

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)


class RequirementViewSet(BaseModelViewSet):
    """
    API endpoint that allows requirements to be viewed or edited.
    """

    model = RequirementNode
    filterset_fields = ["framework", "urn"]
    search_fields = ["name"]

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(
        detail=True,
        methods=["get"],
        url_path=r"serve-image/(?P<attachment_id>[0-9a-f-]+)",
    )
    def serve_image(self, request, pk=None, attachment_id=None):
        """Serve an image attachment belonging to this requirement node."""
        requirement_node = self.get_object()
        return _serve_attachment(
            {"pk": attachment_id, "requirement_node": requirement_node}
        )

    @action(detail=True, methods=["get"], name="Inspect specific requirements")
    def inspect_requirement(self, request, pk):
        requirement = RequirementNode.objects.get(id=pk)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, RequirementAssessment
        )
        requirement_assessments = (
            restrict_to_respondent_assignments(
                request.user,
                RequirementAssessment.objects.filter(
                    requirement=requirement, id__in=viewable_objects
                ),
                "assignments__actor__in",
            )
            .select_related(
                "requirement",
                "compliance_assessment",
                "compliance_assessment__framework",
                "compliance_assessment__perimeter",
                "compliance_assessment__perimeter__folder",
            )
            .prefetch_related(
                "folder",
                "answers",
                "answers__question",
                "answers__selected_choices",
                "requirement__questions",
                "requirement__questions__choices",
                "evidences",
                "applied_controls",
                "security_exceptions",
                "findings",
            )
        )
        # Masked like the requirement assessment list: an assessment may link
        # objects the user cannot view.
        serialized_requirement_assessments = self._mask_related_objects(
            RequirementAssessmentReadSerializer(
                requirement_assessments,
                many=True,
                context={"request": request},
            ),
            model=RequirementAssessment,
        )

        # Group by Domain and Perimeter
        grouped_data = (
            requirement_assessments.exclude(
                compliance_assessment__folder_id__in=get_respondent_scoped_folder_ids(
                    request.user
                )
            )
            .values("folder__name", "compliance_assessment__perimeter__name")
            .annotate(
                compliant_count=Count(
                    "id", filter=Q(result=RequirementAssessment.Result.COMPLIANT)
                ),
                total_count=Count("id"),
                assessed_count=Count(
                    "id", filter=~Q(status=RequirementAssessment.Status.TODO)
                ),
                assessment_completion_rate=ExpressionWrapper(
                    Count("id", filter=~Q(status=RequirementAssessment.Status.TODO))
                    * 100.0
                    / Count("id"),
                    output_field=FloatField(),
                ),
            )
        )

        # Collect all data by domain for calculations
        domain_data_collector = defaultdict(
            lambda: {
                "compliant_count": 0,
                "total_count": 0,
                "assessed_count": 0,
                "perimeter_data": [],
            }
        )

        for item in grouped_data:
            domain_name = item["folder__name"]
            domain_data_collector[domain_name]["compliant_count"] += item[
                "compliant_count"
            ]
            domain_data_collector[domain_name]["total_count"] += item["total_count"]
            domain_data_collector[domain_name]["assessed_count"] += item[
                "assessed_count"
            ]
            domain_data_collector[domain_name]["perimeter_data"].append(item)

        # Organize data by domain and perimeter using the collected data
        domain_dict = defaultdict(
            lambda: {
                "name": "",
                "compliance_result": {
                    "compliant_count": 0,
                    "total_count": 0,
                    "compliance_percentage": 0,
                },
                "assessment_progress": {
                    "assessed_count": 0,
                    "total_count": 0,
                    "assessment_completion_rate": 0,
                },
                "perimeters": [],
            }
        )

        # Structure the final response
        for domain_name, collector_data in domain_data_collector.items():
            domain_dict[domain_name]["name"] = domain_name

            # Calculate domain-level metrics
            domain_total_count = collector_data["total_count"]
            domain_compliant_count = collector_data["compliant_count"]
            domain_assessed_count = collector_data["assessed_count"]

            # Avoid division by zero
            domain_compliance_percentage = 0
            if domain_total_count > 0:
                domain_compliance_percentage = int(
                    (domain_compliant_count / domain_total_count) * 100
                )

            domain_assessment_completion_rate = 0
            if domain_total_count > 0:
                domain_assessment_completion_rate = int(
                    (domain_assessed_count / domain_total_count) * 100
                )

            # Set domain metrics
            domain_dict[domain_name]["compliance_result"] = {
                "compliant_count": domain_compliant_count,
                "total_count": domain_total_count,
                "compliance_percentage": domain_compliance_percentage,
            }

            domain_dict[domain_name]["assessment_progress"] = {
                "assessed_count": domain_assessed_count,
                "total_count": domain_total_count,
                "assessment_completion_rate": domain_assessment_completion_rate,
            }

            # Process perimeter data
            for item in collector_data["perimeter_data"]:
                perimeter_name = item["compliance_assessment__perimeter__name"]

                perimeter_entry = {
                    "name": perimeter_name,
                    "compliance_assessments": [],
                }

                # Add compliance assessments to the perimeter entry
                compliance_assessments = (
                    requirement_assessments.filter(
                        folder__name=domain_name,
                        compliance_assessment__perimeter__name=perimeter_name,
                    )
                    .select_related("compliance_assessment")
                    .values(
                        "compliance_assessment__id",
                        "compliance_assessment__name",
                        "compliance_assessment__version",
                        "compliance_assessment__field_visibility",
                        "compliance_assessment__max_score",
                    )
                    .distinct()
                )

                from core.utils import resolve_visibility_from_overrides

                for ca in compliance_assessments:
                    fv = ca["compliance_assessment__field_visibility"]
                    doc_pair = resolve_visibility_from_overrides(
                        fv, "documentation_score"
                    )
                    show_doc = doc_pair.get("auditor", "edit") != "hidden"
                    perimeter_entry["compliance_assessments"].append(
                        {
                            "id": ca["compliance_assessment__id"],
                            "name": ca["compliance_assessment__name"],
                            "version": ca["compliance_assessment__version"],
                            "show_documentation_score": show_doc,
                            "max_score": ca["compliance_assessment__max_score"],
                        }
                    )

                domain_dict[domain_name]["perimeters"].append(perimeter_entry)

        # Convert defaultdict to list for the response
        data_by_domain = [
            domain_data for domain_data in domain_dict.values() if domain_data["name"]
        ]

        return Response(
            {
                "requirement_assessments": serialized_requirement_assessments,
                "metrics": data_by_domain,
            }
        )


class EvidenceFilterSet(GenericFilterSet):
    owner = NullableModelChoiceFilter(queryset=Actor.objects.all())
    review_status = df.MultipleChoiceFilter(
        choices=EvidenceRevision.ReviewStatus.choices, method="filter_review_status"
    )

    def filter_review_status(self, queryset, name, value):
        """Review state of the newest revision that holds a file or link."""
        if not value:
            return queryset
        return queryset.filter(
            revisions__in=EvidenceRevision.current_with_content().filter(
                review_status__in=value
            )
        )

    # The summary's "expired evidences": also those the nightly job has not marked yet.
    expired = df.BooleanFilter(method="filter_expired")

    def filter_expired(self, queryset, name, value):
        if value is None:
            return queryset
        expired = expired_evidences(queryset)
        return expired if value else queryset.exclude(pk__in=expired.values("pk"))

    compliance_assessment = df.UUIDFilter(method="filter_compliance_assessment")

    def filter_compliance_assessment(self, queryset, name, value):
        """Same scope as the audit's evidences list: direct, via requirement
        assessments, and via applied controls / task templates the caller can view."""
        user = self.request.user
        if not RoleAssignment.is_object_readable(user, ComplianceAssessment, value):
            return queryset.none()
        controls = AppliedControl.objects.filter(
            requirement_assessments__compliance_assessment=value,
            id__in=RoleAssignment.get_viewable_object_ids(user, AppliedControl),
        )
        tasks = TaskTemplate.objects.filter(
            Q(compliance_assessments=value)
            | Q(requirement_assessments__compliance_assessment=value),
            id__in=RoleAssignment.get_viewable_object_ids(user, TaskTemplate),
        )
        return queryset.filter(
            pk__in=Evidence.objects.filter(
                Q(compliance_assessments=value)
                | Q(requirement_assessments__compliance_assessment=value)
                | Q(applied_controls__in=controls)
                | Q(task_templates__in=tasks)
            ).values("pk")
        )

    class Meta:
        model = Evidence
        fields = [
            "folder",
            "applied_controls",
            "requirement_assessments",
            "name",
            "timeline_entries",
            "filtering_labels",
            "findings",
            "findings_assessments",
            "task_templates",
            "expiry_date",
            "contracts",
            "status",
            "processings",
            "data_breaches",
            "security_exceptions",
            "vulnerabilities",
        ]


class EvidenceViewSet(BaseModelViewSet):
    """
    API endpoint that allows evidences to be viewed or edited.
    """

    # upload_url is a POST that changes an existing evidence: RBAC would
    # otherwise check add_evidence.
    permission_overrides = {"upload_url": "change_evidence"}

    search_fields = ["name", "description", "ref_id"]

    model = Evidence
    usage_relations = (
        ("core.EvidenceRevision", "evidence"),
        ("core.AppliedControl", "evidences"),
        ("core.FindingsAssessment", "evidences"),
        ("core.Finding", "evidences"),
        ("core.TaskTemplate", "evidences"),
        ("privacy.DataBreach", "evidences"),
        ("core.SecurityException", "evidences"),
        ("core.Vulnerability", "evidences"),
    )
    filterset_class = EvidenceFilterSet

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder")
            .prefetch_related(
                "revisions__uploaded_by",
                "applied_controls",
                "requirement_assessments",
                "security_exceptions",
                "contracts",
                "task_templates",
                "filtering_labels",
                actor_prefetch("owner"),
            )
        )

    @action(detail=False, name="Get all evidences owners")
    def owner(self, request):
        return Response(self._viewable_actors(evidences__isnull=False))

    @action(methods=["get"], detail=True)
    def attachment(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(request.user, Evidence)
        response = Response(status=status.HTTP_403_FORBIDDEN)
        if UUID(pk) in object_ids_view:
            evidence = self.get_object()
            revision = evidence.last_revision
            if (
                revision is None
                or not revision.attachment
                or not revision.attachment.storage.exists(revision.attachment.name)
            ):
                return Response(status=status.HTTP_404_NOT_FOUND)
            if request.method == "GET":
                filename = revision.filename()
                response = HttpResponse(
                    revision.attachment,
                    content_type=mimetypes.guess_type(filename)[0],
                    headers={
                        "Content-Disposition": safe_filename_header(
                            "attachment", filename
                        )
                    },
                    status=status.HTTP_200_OK,
                )
        return response

    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Evidence.Status.choices))

    @action(methods=["post"], detail=True, url_path="upload-url")
    def upload_url(self, request, pk=None):
        """Issue a single-use upload URL (15 min) for this evidence, bound to the
        caller and to `filename`: POST the raw file bytes to it, no credential.
        With `new_revision`, the file is added as a new revision instead of
        replacing the one on the latest revision."""
        evidence = self.get_object()
        if not RoleAssignment.is_object_accessible(
            request.user, "change", Evidence, evidence.id
        ):
            return Response(
                {"detail": "You do not have permission to change this evidence."},
                status=status.HTTP_403_FORBIDDEN,
            )
        from core.validators import ALLOWED_UPLOAD_EXTENSIONS

        data = request.data if isinstance(request.data, dict) else {}
        filename = clean_upload_filename(data.get("filename"))
        if filename is None:
            return Response(
                {"filename": "A valid file name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Refuse an unsupported type now rather than after the upload.
        extension = os.path.splitext(filename)[1].lstrip(".").lower()
        if extension not in ALLOWED_UPLOAD_EXTENSIONS:
            return Response(
                {
                    "filename": f"Unsupported file extension '.{extension}'. "
                    f"Allowed extensions: {', '.join(ALLOWED_UPLOAD_EXTENSIONS)}"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        # A value that is not a boolean is refused, not read as "replace".
        try:
            new_revision = serializers.BooleanField().to_internal_value(
                data.get("new_revision", False)
            )
        except serializers.ValidationError:
            return Response(
                {"new_revision": "Must be a boolean."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # A revision always exists once a token is issued (see evidence_upload_state).
        # Locked, so parallel requests do not each create a first revision and
        # invalidate each other's URL.
        with transaction.atomic():
            evidence = Evidence.objects.select_for_update().get(id=evidence.id)
            revision = latest_or_new_revision(evidence)
            if (
                new_revision
                and revision_in_use(revision)
                and not RoleAssignment.is_access_allowed(
                    user=request.user,
                    perm=Permission.objects.get(codename="add_evidencerevision"),
                    folder=evidence.folder,
                )
            ):
                return Response(
                    {"detail": "You do not have permission to add a revision."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            issued = issue_evidence_upload_url(
                request.user, evidence, filename, new_revision
            )
        return Response(issued)

    # --- Bulk / directory upload (experimental) -----------------------------

    class BatchConflictStrategy(models.TextChoices):
        SKIP = "skip", "Skip"
        ADD_REVISION = "add_revision", "Add revision"
        REPLACE = "replace", "Replace"
        RENAME = "rename", "Rename"

    @action(
        detail=False,
        methods=["post"],
        url_path="batch-upload",
        parser_classes=[MultiPartParser, FormParser],
    )
    def batch_upload(self, request: HttpRequest):
        """
        Bulk-upload evidences from a multipart payload.

        Form fields:
            folder (UUID, required): target folder.
            conflict_strategy (str, default 'skip'): one of skip / add_revision / replace / rename.
            manifest (JSON string, required): list of {"field": "file_0", "name": "...", "rel_path": "..."}.
            file_0 ... file_N: the actual file blobs, keyed by the manifest's "field" entries.

        Returns:
            { "summary": {...counts...}, "results": [...per-file outcomes...] }
        """
        valid_strategies = {c.value for c in self.BatchConflictStrategy}
        strategy = request.data.get(
            "conflict_strategy", self.BatchConflictStrategy.SKIP
        )
        if strategy not in valid_strategies:
            return Response(
                {
                    "error": f"Invalid conflict_strategy '{strategy}'. Must be one of {sorted(valid_strategies)}."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        folder_id = request.data.get("folder")
        if not folder_id:
            return Response(
                {"error": "folder is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            folder = Folder.objects.get(id=uuid.UUID(str(folder_id)))
        except ValueError, TypeError, Folder.DoesNotExist:
            return Response(
                {"error": "Folder not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            manifest = json.loads(request.data.get("manifest") or "[]")
            if not isinstance(manifest, list):
                raise ValueError("manifest must be a list")
        except ValueError, json.JSONDecodeError:
            logger.exception("Invalid manifest JSON received in batch upload")
            return Response(
                {"error": "Invalid manifest JSON"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Gate the whole request before any folder lookup so dedup/name
        # queries can't leak folder contents to unauthorized callers.
        try:
            add_perm = Permission.objects.get(codename="add_evidence")
            change_perm = Permission.objects.get(codename="change_evidence")
        except Permission.DoesNotExist:
            return Response(
                {"error": "Evidence permissions are not configured"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user, perm=add_perm, folder=folder
        ):
            return Response(
                {"error": "You do not have permission to add evidence in this folder"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if strategy in (
            self.BatchConflictStrategy.ADD_REVISION,
            self.BatchConflictStrategy.REPLACE,
        ) and not RoleAssignment.is_access_allowed(
            user=request.user, perm=change_perm, folder=folder
        ):
            return Response(
                {
                    "error": "You do not have permission to change evidence in this folder"
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        summary = {
            "total": len(manifest),
            "created": 0,
            "revision_added": 0,
            "replaced": 0,
            "renamed": 0,
            "skipped": 0,
            "duplicate": 0,
            "errors": 0,
        }
        results = []
        # An evidence the user cannot see is neither named nor written to.
        viewable_ids = RoleAssignment.get_viewable_object_ids(request.user, Evidence)

        for entry in manifest:
            field = entry.get("field")
            name = (entry.get("name") or field or "").strip()
            rel_path = entry.get("rel_path") or None
            if not isinstance(rel_path, str):
                rel_path = None

            result = {"field": field, "name": name, "rel_path": rel_path}

            upload = request.FILES.get(field) if field else None
            if upload is None:
                result["outcome"] = "error"
                result["error"] = "File missing in multipart payload"
                summary["errors"] += 1
                results.append(result)
                continue
            if not name:
                result["outcome"] = "error"
                result["error"] = "Evidence name is empty"
                summary["errors"] += 1
                results.append(result)
                continue

            # Hash dedup — same blob already in this folder?
            try:
                hash_obj = hashlib.sha256()
                for chunk in upload.chunks(chunk_size=1024 * 1024):
                    hash_obj.update(chunk)
                file_hash = hash_obj.hexdigest()
                upload.seek(0)
            except Exception:
                logger.exception(
                    "Failed to hash uploaded file in batch upload",
                    field=field,
                    name=name,
                )
                result["outcome"] = "error"
                result["error"] = "Failed to hash file"
                summary["errors"] += 1
                results.append(result)
                continue

            existing_dup = (
                EvidenceRevision.objects.filter(
                    evidence__folder=folder,
                    evidence__in=viewable_ids,
                    attachment_hash=file_hash,
                )
                .select_related("evidence")
                .first()
            )
            if existing_dup:
                result["outcome"] = "duplicate"
                result["evidence_id"] = str(existing_dup.evidence_id)
                result["evidence_name"] = existing_dup.evidence.name
                result["revision_id"] = str(existing_dup.id)
                summary["duplicate"] += 1
                results.append(result)
                continue

            # Name-based conflict
            existing = Evidence.objects.filter(folder=folder, name=name).first()
            if (
                existing is not None
                and strategy != self.BatchConflictStrategy.RENAME
                and not viewable_ids.filter(id=existing.id).exists()
            ):
                result["outcome"] = "error"
                result["error"] = "This name is already used in this folder"
                summary["errors"] += 1
                results.append(result)
                continue

            if existing is None:
                self._batch_create_evidence(
                    result, summary, name, folder, upload, rel_path, request
                )
                results.append(result)
                continue

            if strategy == self.BatchConflictStrategy.SKIP:
                result["outcome"] = "skipped"
                result["evidence_id"] = str(existing.id)
                summary["skipped"] += 1
            elif strategy == self.BatchConflictStrategy.ADD_REVISION:
                self._batch_add_revision(
                    result, summary, existing, upload, rel_path, request
                )
            elif strategy == self.BatchConflictStrategy.REPLACE:
                self._batch_replace_revision(
                    result, summary, existing, upload, rel_path, request
                )
            elif strategy == self.BatchConflictStrategy.RENAME:
                new_name = self._batch_find_unique_name(name, folder)
                self._batch_create_evidence(
                    result,
                    summary,
                    new_name,
                    folder,
                    upload,
                    rel_path,
                    request,
                    renamed_from=name,
                )
            results.append(result)

        return Response(
            {"summary": summary, "results": results}, status=status.HTTP_200_OK
        )

    # --- batch_upload helpers ---

    def _batch_create_evidence(
        self,
        result,
        summary,
        name,
        folder,
        upload,
        rel_path,
        request,
        renamed_from=None,
    ):
        """Create a new Evidence + v1 revision via the existing serializer (so IAM/validation reuse)."""
        serializer = EvidenceWriteSerializer(
            data={"name": name, "folder": str(folder.id), "attachment": upload},
            context={"request": request},
        )
        if not serializer.is_valid():
            result["outcome"] = "error"
            result["error"] = serializer.errors
            summary["errors"] += 1
            return
        try:
            evidence = serializer.save()
        except PermissionDenied:
            result["outcome"] = "error"
            result["error"] = "You do not have permission to add this evidence"
            summary["errors"] += 1
            return
        revision = evidence.revisions.first()
        if revision and rel_path:
            revision.observation = f"path: {rel_path}"
            revision.save(update_fields=["observation"])
        if renamed_from:
            result["outcome"] = "renamed"
            result["renamed_from"] = renamed_from
            result["renamed_to"] = name
            summary["renamed"] += 1
        else:
            result["outcome"] = "created"
            summary["created"] += 1
        result["evidence_id"] = str(evidence.id)
        result["revision_id"] = str(revision.id) if revision else None
        result["version"] = revision.version if revision else 1

    def _batch_add_revision(
        self,
        result: dict,
        summary: dict,
        evidence: Evidence,
        upload: UploadedFile,
        rel_path: Optional[str],
        request: HttpRequest,
    ):
        """Create a new EvidenceRevision against an existing Evidence (auto-bumps version)."""
        rev_serializer = EvidenceRevisionWriteSerializer(
            data={
                "evidence": str(evidence.id),
                "attachment": upload,
                "observation": f"path: {rel_path}" if rel_path else "",
            },
            context={"request": request},
        )
        if not rev_serializer.is_valid():
            result["outcome"] = "error"
            result["error"] = rev_serializer.errors
            summary["errors"] += 1
            return
        try:
            revision = rev_serializer.save()
        except PermissionDenied:
            result["outcome"] = "error"
            result["error"] = "You do not have permission to add a revision"
            summary["errors"] += 1
            return
        result["outcome"] = "revision_added"
        result["evidence_id"] = str(evidence.id)
        result["revision_id"] = str(revision.id)
        result["version"] = revision.version
        summary["revision_added"] += 1

    def _batch_replace_revision(
        self,
        result: dict,
        summary: dict,
        evidence: Evidence,
        upload: UploadedFile,
        rel_path: Optional[str],
        request: HttpRequest,
    ):
        """Overwrite the last revision's attachment in place — preserves Evidence id and M2M links."""
        revision = evidence.last_revision
        if revision is None:
            revision = EvidenceRevision(evidence=evidence)
        superseded_name = revision.set_new_attachment(upload)
        revision.uploaded_by = request.user

        if rel_path:
            revision.observation = f"path: {rel_path}"
        try:
            revision.full_clean(exclude=["folder", "attachment_hash"])
        except ValidationError as e:
            logger.warning("Batch upload refused a replacement file", error=e)
            result["outcome"] = "error"
            result["error"] = "The file was refused: check its name and size"
            summary["errors"] += 1
            return

        revision.save()
        revision.reopen_evidence_review()
        if superseded_name and superseded_name != revision.attachment.name:
            revision.attachment.storage.delete(superseded_name)
        result["outcome"] = "replaced"
        result["evidence_id"] = str(evidence.id)
        result["revision_id"] = str(revision.id)
        result["version"] = revision.version
        summary["replaced"] += 1

    @staticmethod
    def _batch_find_unique_name(name: str, folder: Folder) -> str:
        """Append ' (1)', ' (2)' ... before the extension until the name is free in folder."""
        if "." in name:
            base, _, ext = name.rpartition(".")
            ext = "." + ext
        else:
            base, ext = name, ""
        i = 1
        candidate = name
        while Evidence.objects.filter(folder=folder, name=candidate).exists():
            candidate = f"{base} ({i}){ext}"
            i += 1
        return candidate


class EvidenceRevisionViewSet(BaseModelViewSet):
    """
    API endpoint that allows evidence revisions to be viewed or edited.
    """

    model = EvidenceRevision
    filterset_fields = ["evidence", "review_status"]
    search_fields = ["observation", "original_filename", "evidence__name"]
    ordering = ["-version"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "evidence",
                "evidence__folder",
                "folder",
                "task_node",
                "uploaded_by",
                "reviewed_by",
            )
        )

    @action(methods=["post"], detail=True)
    def review(self, request, pk):
        """Approve or reject this revision: {"decision": "approved"|"rejected", "comment": str}.
        "pending" undoes the caller's own decision.
        "seen": {"attachment_hash", "link"} is the content the reviewer had on screen: the
        decision is refused if the file or link was swapped in place since."""
        from core.utils import get_respondent_scoped_folder_ids

        revision = self.get_object()
        if not RoleAssignment.is_object_accessible(
            request.user, "change", Evidence, revision.evidence_id
        ) or revision.folder_id in get_respondent_scoped_folder_ids(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        decision = request.data.get("decision")
        comment = str(request.data.get("comment") or "")
        if decision == EvidenceRevision.ReviewStatus.REJECTED and not comment.strip():
            return Response(
                {"comment": "comment_required_on_reject"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            with transaction.atomic():
                if decision == EvidenceRevision.ReviewStatus.PENDING:
                    revision.undo_review(request.user)
                else:
                    # Same lock as revision creation: a decision can't land on a superseded file.
                    evidence = Evidence.objects.select_for_update().get(
                        pk=revision.evidence_id
                    )
                    if evidence.last_revision != revision:
                        return Response(
                            {"decision": "stale_revision"},
                            status=status.HTTP_409_CONFLICT,
                        )
                    # In-place uploads keep the revision id: lock the row and compare content.
                    current = (
                        EvidenceRevision.objects.select_for_update()
                        .filter(pk=revision.pk)
                        .values("attachment_hash", "link")
                        .get()
                    )
                    seen = request.data.get("seen")
                    if seen is not None and (
                        not isinstance(seen, dict)
                        or (seen.get("attachment_hash") or None)
                        != (current["attachment_hash"] or None)
                        or (seen.get("link") or None) != (current["link"] or None)
                    ):
                        return Response(
                            {"decision": "stale_revision"},
                            status=status.HTTP_409_CONFLICT,
                        )
                    revision.record_review(request.user, decision, comment)
        except ValidationError as e:
            return Response(e.message_dict, status=status.HTTP_400_BAD_REQUEST)
        if decision == EvidenceRevision.ReviewStatus.PENDING:
            return Response(
                EvidenceRevisionReadSerializer(
                    revision, context={"request": request}
                ).data
            )
        evidence = revision.evidence
        evidence.refresh_from_db(fields=["status"])
        EvidenceWriteSerializer(context={"request": request})._send_review_notification(
            evidence
        )
        return Response(
            EvidenceRevisionReadSerializer(revision, context={"request": request}).data
        )

    @action(methods=["get"], detail=True)
    def attachment(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, EvidenceRevision
        )

        response = Response(status=status.HTTP_403_FORBIDDEN)
        if UUID(pk) in object_ids_view:
            evidence = self.get_object()
            if not evidence.attachment or not evidence.attachment.storage.exists(
                evidence.attachment.name
            ):
                return Response(status=status.HTTP_404_NOT_FOUND)
            if request.method == "GET":
                content_type = mimetypes.guess_type(evidence.filename())[0]
                response = HttpResponse(
                    evidence.attachment,
                    content_type=content_type,
                    headers={
                        "Content-Disposition": safe_filename_header(
                            "attachment", evidence.filename()
                        )
                    },
                    status=status.HTTP_200_OK,
                )
        return response

    @action(methods=["post"], detail=True)
    def delete_attachment(self, request, pk):
        object_ids_delete = RoleAssignment.get_deletable_object_ids(
            request.user, EvidenceRevision
        )
        response = Response(status=status.HTTP_403_FORBIDDEN)
        if UUID(pk) in object_ids_delete:
            evidence = self.get_object()
            if evidence.attachment:
                evidence.attachment.delete()
                response = Response(status=status.HTTP_200_OK)
        return response


def attach_file_to_revision(revision, attachment, user):
    """Store `attachment` on `revision` as uploaded by `user`, with the model
    validators, the review reopening and the superseded file's removal shared by
    every upload path. Returns a 400 `Response` if the file is refused, else None."""
    old_attachment = revision.attachment
    old_original_filename = revision.original_filename
    superseded_name = revision.set_new_attachment(attachment)
    revision.uploaded_by = user

    try:
        revision.full_clean()
    except ValidationError as e:
        revision.attachment = old_attachment
        revision.original_filename = old_original_filename
        messages = []
        if hasattr(e, "message_dict"):
            for field_messages in e.message_dict.values():
                messages.extend(field_messages)
        elif hasattr(e, "messages"):
            messages = e.messages
        else:
            messages = [str(e.message)]
        return Response(
            {"detail": " ".join(messages)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    revision.save()
    revision.reopen_evidence_review()
    if superseded_name and superseded_name != revision.attachment.name:
        from core.signals import _delete_field_file

        # After commit, and kept while another row still references it.
        _delete_field_file(revision, old_attachment, revision._state.db)
    return None


def latest_or_new_revision(evidence):
    return evidence.revisions.order_by(
        "-version"
    ).first() or EvidenceRevision.objects.create(evidence=evidence)


def revision_in_use(revision) -> bool:
    return bool(
        revision.attachment
        or revision.link
        or revision.review_status != EvidenceRevision.ReviewStatus.PENDING
    )


class UploadAttachmentView(APIView):
    parser_classes = (FileUploadParser,)
    serializer_class = AttachmentUploadSerializer

    def post(self, request, *args, **kwargs):
        pk = kwargs["pk"]
        revision = None
        evidence = None

        try:
            if not RoleAssignment.is_object_accessible(
                request.user, "change", EvidenceRevision, pk
            ):
                raise EvidenceRevision.DoesNotExist

            revision = EvidenceRevision.objects.get(pk=pk)
            evidence = revision.evidence
        except EvidenceRevision.DoesNotExist:
            try:
                if not RoleAssignment.is_object_accessible(
                    request.user, "change", Evidence, pk
                ):
                    raise Evidence.DoesNotExist

                evidence = Evidence.objects.get(pk=pk)
            except Evidence.DoesNotExist:
                return Response(
                    {"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND
                )

        if revision is None:
            revision = latest_or_new_revision(evidence)

        attachment = request.FILES.get("file")
        if attachment and attachment.name != "undefined":
            refused = attach_file_to_revision(revision, attachment, request.user)
            if refused is not None:
                return refused

        return Response(status=status.HTTP_200_OK)


# --- Single-use upload URL (remote MCP: curl from the claude.ai sandbox) ------

EVIDENCE_UPLOAD_SALT = "evidence-upload"
EVIDENCE_UPLOAD_MAX_AGE = 15 * 60


def evidence_upload_state(evidence) -> str:
    """Fingerprint of the evidence's revisions, carried by the upload token, which
    is accepted only while the fingerprint still matches. Built from the
    evidence's `updated_at` and every revision's id and `updated_at`.

    Single use: an upload either saves an existing revision (the issuer makes
    sure one exists), moving its `updated_at` forward, or adds a revision, which
    saves the evidence and moves its `updated_at` forward. Nothing brings either
    back to its earlier value, and deleting a revision removes its id, so a used
    token never matches again. Editing the evidence also voids an unused token.
    A revision created then deleted before any upload can bring the fingerprint
    back, which only lets the still-unused token be used once, as issued."""
    rows = evidence.revisions.order_by("id").values_list("id", "updated_at")
    raw = evidence.updated_at.isoformat() + "|"
    raw += ";".join(f"{rev_id}@{updated.isoformat()}" for rev_id, updated in rows)
    return hashlib.sha256(raw.encode()).hexdigest()


def clean_upload_filename(filename) -> str | None:
    name = os.path.basename(str(filename or "").replace("\\", "/")).strip()
    if not name or name in (".", "..") or len(name) > 255:
        return None
    # The name is stored as original_filename and sent back in headers.
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        return None
    return name


def issue_evidence_upload_url(user, evidence, filename, new_revision=False) -> dict:
    from django.core import signing

    token = signing.dumps(
        {
            "u": str(user.id),
            "e": str(evidence.id),
            "f": filename,
            "h": evidence_upload_state(evidence),
            "n": new_revision,
        },
        salt=EVIDENCE_UPLOAD_SALT,
    )
    base = str(settings.CISO_ASSISTANT_URL).rstrip("/")
    expires_at = timezone.now() + timedelta(seconds=EVIDENCE_UPLOAD_MAX_AGE)
    return {
        "url": f"{base}/api/evidences/upload/{token}/",
        "expires_at": expires_at.isoformat(),
    }


class EvidenceUploadThrottle(SimpleRateThrottle):
    """Per sender IP, resolved like the login rate limits (trailing
    X-Forwarded-For entry, appended by the frontend passthrough or the proxy)."""

    scope = "evidence_upload_token"

    def get_rate(self):
        return getattr(settings, "EVIDENCE_UPLOAD_THROTTLE_RATE", "60/min")

    def get_cache_key(self, request, view):
        from core.custom_middleware import resolve_client_ip

        ident = resolve_client_ip(request)
        return self.cache_format % {"scope": self.scope, "ident": ident or "anon"}


class EvidenceTokenUploadView(APIView):
    """POST /api/evidences/upload/<token>/: the raw request body becomes the
    evidence's file. Unauthenticated: the signed, short-lived, single-use token
    issued by `EvidenceViewSet.upload_url` is the credential, and its user must
    still hold `change` on the evidence. The token is a credential: never log
    it (the log processors redact it from request paths)."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [EvidenceUploadThrottle]
    parser_classes = []

    def post(self, request, token):
        from django.core import signing
        from django.core.files.uploadedfile import TemporaryUploadedFile

        gone = Response(
            {"detail": "This upload URL has expired or was already used."},
            status=status.HTTP_410_GONE,
        )
        not_found = Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            claims = signing.loads(
                token, salt=EVIDENCE_UPLOAD_SALT, max_age=EVIDENCE_UPLOAD_MAX_AGE
            )
        except signing.SignatureExpired:
            return gone
        except signing.BadSignature:
            return not_found
        if not isinstance(claims, dict) or not {"u", "e", "f", "h"} <= claims.keys():
            return not_found

        user = User.objects.filter(id=claims["u"], is_active=True).first()
        evidence = Evidence.objects.filter(id=claims["e"]).first()
        if user is None or evidence is None:
            return not_found
        if not RoleAssignment.is_object_accessible(
            user, "change", Evidence, claims["e"]
        ):
            return Response(
                {"detail": "You do not have permission to change this evidence."},
                status=status.HTTP_403_FORBIDDEN,
            )
        # Cheap early refusal of a used token; rechecked under the lock below.
        if evidence_upload_state(evidence) != claims["h"]:
            return gone

        limit = int(settings.ATTACHMENT_MAX_SIZE_MB) * 1000000
        too_large = Response(
            {
                "detail": "The maximum file size that can be uploaded is "
                f"{settings.ATTACHMENT_MAX_SIZE_MB} MB"
            },
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
        # WSGI bounds the body by Content-Length: a chunked upload without it
        # would read as empty, so say what is missing instead.
        try:
            declared = int(request.META.get("CONTENT_LENGTH") or "")
        except ValueError:
            return Response(
                {"detail": "Content-Length is required: send the file in one body."},
                status=status.HTTP_411_LENGTH_REQUIRED,
            )
        if declared > limit:
            return too_large

        # Read the raw stream (no parser, and not request.body, which
        # DATA_UPLOAD_MAX_MEMORY_SIZE caps). The in-loop check guards servers
        # that do not bound the stream by the declared length.
        # Spooled to disk like any large Django upload, not held in memory.
        upload = TemporaryUploadedFile(
            claims["f"], "application/octet-stream", declared, None
        )
        total = 0
        while True:
            chunk = request._request.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                upload.close()
                return too_large
            upload.write(chunk)
        upload.size = total
        upload.seek(0)
        if not total:
            upload.close()
            return Response(
                {"detail": "The request body is empty: send the file bytes."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # No authenticated request user here: the audit log middleware reads
        # request.user lazily, so this credits the token's user. (A nested
        # auditlog set_actor would leave the middleware's receiver connected.)
        try:
            with transaction.atomic():
                # Reloaded: the account may have been deactivated while the
                # body was streaming.
                user = User.objects.filter(id=claims["u"], is_active=True).first()
                if user is None:
                    return not_found
                request.user = user
                # The row lock serializes concurrent replays of the same token.
                evidence = (
                    Evidence.objects.select_for_update().filter(id=claims["e"]).first()
                )
                if evidence is None:
                    return not_found
                # Again under the lock: access may have been revoked while the
                # body was streaming.
                if not RoleAssignment.is_object_accessible(
                    user, "change", Evidence, claims["e"]
                ):
                    return Response(
                        {
                            "detail": "You do not have permission to change this evidence."
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
                # Single use: the first upload changed the state the token saw.
                if evidence_upload_state(evidence) != claims["h"]:
                    return gone
                revision = latest_or_new_revision(evidence)
                if claims.get("n") and revision_in_use(revision):
                    serializer = EvidenceRevisionWriteSerializer(
                        data={
                            "evidence": str(evidence.id),
                            "attachment": upload,
                            "original_filename": claims["f"],
                        },
                        context={"request": request},
                    )
                    serializer.is_valid(raise_exception=True)
                    # Saves the evidence too, which keeps the token used even
                    # if the new revision is deleted.
                    serializer.save()
                else:
                    refused = attach_file_to_revision(revision, upload, user)
                    if refused is not None:
                        transaction.set_rollback(True)
                        return refused
        finally:
            # Deletes the temporary file; storage holds its own copy by now.
            upload.close()

        return Response(
            {"evidence": str(evidence.id), "filename": claims["f"], "size": total},
            status=status.HTTP_200_OK,
        )


class QuickStartView(APIView):
    serializer_class = QuickStartSerializer

    def post(self, request):
        serializer = self.serializer_class(
            data=request.data, context={"request": request}
        )
        if not serializer.is_valid():
            raise ValidationError(serializer.errors)
        try:
            objects = serializer.save()
        except Exception as e:
            logger.error(f"Error in QuickStartView: {e}")
            raise
        else:
            return Response(objects, status=status.HTTP_201_CREATED)


class PresetViewSet(BaseModelViewSet):
    model = Preset
    filterset_fields = ["folder", "provider"]
    search_fields = ["name", "description", "ref_id", "urn"]

    @action(detail=False, methods=["get"], url_path="flags-preview")
    def flags_preview(self, request):
        """The modules this user would see after each preset, and after the demo data."""
        from core import demo
        from global_settings.utils import get_feature_flags, resolve_feature_flags
        from library.preset_executor import flags_after_preset

        keep_enabled = request.query_params.get("keep_enabled_modules") == "true"
        current = get_feature_flags() or {}
        return Response(
            {
                "presets": {
                    str(preset.id): resolve_feature_flags(
                        request.user,
                        flags_after_preset(current, preset.feature_flags, keep_enabled),
                    )
                    for preset in self.get_queryset()
                },
                "demo": resolve_feature_flags(
                    request.user,
                    current | dict.fromkeys(demo.feature_flags_enabled(), True),
                ),
            }
        )

    def _reject_if_library_backed(self):
        """Library-backed Presets (urn != None) are read-only by contract.
        Standard CRUD endpoints (update/partial_update/destroy) inherit from
        BaseModelViewSet and bypass our @action-level guard, so we re-enforce
        the rule at the dispatch layer too."""
        instance = self.get_object()
        if instance.urn is not None:
            return Response(
                {"detail": "Library-backed presets are read-only. Duplicate first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    def update(self, request, *args, **kwargs):
        denied = self._reject_if_library_backed()
        if denied is not None:
            return denied
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        denied = self._reject_if_library_backed()
        if denied is not None:
            return denied
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._reject_if_library_backed()
        if denied is not None:
            return denied
        return super().destroy(request, *args, **kwargs)

    def _editable_or_403(self, request):
        preset = self.get_object()
        if preset.urn is not None:
            return preset, Response(
                {"detail": "Library-backed presets are read-only. Duplicate first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_preset"),
            folder=preset.folder,
        ):
            return preset, Response(status=status.HTTP_403_FORBIDDEN)
        return preset, None

    @action(detail=True, methods=["get", "put"], url_path="default-approvers")
    def default_approvers(self, request, pk=None):
        """Who approves each gate of the journeys started from this preset. PUT sets
        them for one gate, exceptions per domain included."""
        preset = self.get_object()
        if not request.user.is_admin():
            raise PermissionDenied()
        context = self.get_serializer_context()
        if request.method == "GET":
            return Response(DefaultApproversSerializer(preset, context=context).data)
        serializer = DefaultApproversSerializer(
            preset, data=request.data, context=context
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @action(
        detail=True,
        methods=["post"],
        url_path="apply",
        parser_classes=[JSONParser],
    )
    def apply(self, request, pk=None):
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_loadedlibrary"),
            folder=Folder.get_root_folder(),
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        # Use get_object() so the queryset filters by view_preset RBAC —
        # prevents UUID-guessing applies of presets the user can't view.
        preset = self.get_object()

        if preset.for_projects:
            # Without a project it has no tier: no step would ever fit.
            return Response(
                {"error": "Start it from the Security tab of a project."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from library.preset_executor import PresetExecutor

        folder_name = request.data.get("folder_name")
        folder_id = request.data.get("folder_id")
        options = {}
        for option in ("create_objects", "apply_feature_flags", "keep_enabled_modules"):
            try:
                options[option] = serializers.BooleanField().run_validation(
                    request.data.get(option, False)
                )
            except DRFValidationError:
                return Response(
                    {"error": f"{option} must be a boolean."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        apply_feature_flags = options["apply_feature_flags"]

        if apply_feature_flags:
            can_change_settings = RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="change_globalsettings"),
                folder=Folder.get_root_folder(),
            )
            if not can_change_settings:
                apply_feature_flags = False

        try:
            executor = PresetExecutor(preset, request.user, request)
            journey = executor.apply(
                folder_name=folder_name,
                folder_id=folder_id,
                create_objects=options["create_objects"],
                apply_feature_flags=apply_feature_flags,
                keep_enabled_modules=options["keep_enabled_modules"],
            )
            return Response(
                {"journey_id": str(journey.id)},
                status=status.HTTP_201_CREATED,
            )
        except (ValidationError, DRFValidationError) as e:
            logger.error("Failed to apply preset", error=e)
            if hasattr(e, "detail"):
                detail = e.detail
            elif hasattr(e, "message_dict"):
                detail = e.message_dict
            else:
                detail = "Validation failed."
            return Response(
                {"error": detail},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except Exception:
            # Unexpected server-side failure — keep the response body generic
            # so we don't leak internals, but record the traceback and return a
            # 5xx so callers don't treat this as bad input.
            logger.exception("Failed to apply preset")
            return Response(
                {"error": "Failed to apply preset."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class JourneyViewSet(BaseModelViewSet):
    model = PresetJourney
    filterset_fields = ["folder", "preset", "project"]
    search_fields = ["name", "description"]
    PAGE_PERMISSIONS = (
        "add_validationflow",
        "change_presetjourneystep",
        "change_folder",
        "delete_presetjourney",
    )

    def perform_destroy(self, instance):
        from core import gates

        with transaction.atomic():
            gates.release(instance.steps.all(), instance.folder, self.request.user)
            super().perform_destroy(instance)

    @action(detail=True, methods=["get"])
    def dashboard(self, request, pk=None):
        journey = self.get_object()
        from core.serializers import (
            PresetJourneyReadSerializer,
            PresetJourneyStepReadSerializer,
        )

        steps = PresetJourneyStepReadSerializer(
            journey.steps.select_related("validation_flow__requester").prefetch_related(
                "produced_links__content_type"
            ),
            many=True,
            context={"request": request},
        ).data
        stats = self._compute_stats(journey)
        journey_data = self._mask_related_objects(
            PresetJourneyReadSerializer(journey, context={"request": request})
        )
        return Response(
            {
                "journey": journey_data,
                "steps": steps,
                "stats": stats,
                # Told here: the page may not know the journey's folder, when it was
                # just created or is out of the reader's sight.
                "permissions": [
                    codename
                    for codename in self.PAGE_PERMISSIONS
                    if RoleAssignment.is_access_allowed(
                        user=request.user,
                        perm=Permission.objects.get(codename=codename),
                        folder=journey.folder,
                    )
                ],
            }
        )

    @action(detail=True, methods=["post"])
    def rename(self, request, pk=None):
        journey = self.get_object()
        name = request.data.get("name", "").strip()
        if not name:
            return Response(
                {"detail": "Name is required."}, status=status.HTTP_400_BAD_REQUEST
            )
        journey.name = name
        journey.save(update_fields=["name"])
        from core.serializers import PresetJourneyReadSerializer

        return Response(
            self._mask_related_objects(
                PresetJourneyReadSerializer(journey, context={"request": request})
            )
        )

    @action(detail=True, methods=["post"])
    def upgrade(self, request, pk=None):
        journey = self.get_object()
        if not journey.preset:
            return Response({"detail": "Already up to date."})
        if journey.preset.urn:
            stored_lib = (
                StoredLibrary.objects.filter(urn=journey.preset.urn)
                .order_by("-version")
                .first()
            )
            if stored_lib and stored_lib.version > journey.preset.version:
                # The upsert mutates the global library-backed Preset row, so
                # gate it behind the same library-write permission `apply()`
                # uses. Without this, any caller with `change_journey` could
                # trigger global library state changes via upgrade.
                if not RoleAssignment.is_access_allowed(
                    user=request.user,
                    perm=Permission.objects.get(codename="add_loadedlibrary"),
                    folder=Folder.get_root_folder(),
                ):
                    return Response(
                        {
                            "detail": "Library upgrade requires permission to load libraries."
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
                from library.utils import upsert_preset_from_stored_library

                upsert_preset_from_stored_library(stored_lib)
                journey.preset.refresh_from_db()
        if journey.preset.version <= journey.applied_version:
            return Response({"detail": "Already up to date."})
        from library.preset_executor import PresetExecutor

        apply_feature_flags = RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_globalsettings"),
            folder=Folder.get_root_folder(),
        )

        executor = PresetExecutor(journey.preset, request.user, request)
        executor.upgrade_journey(journey, apply_feature_flags=apply_feature_flags)
        from core.serializers import PresetJourneyReadSerializer

        return Response(
            self._mask_related_objects(
                PresetJourneyReadSerializer(journey, context={"request": request})
            )
        )

    def _compute_stats(self, journey):
        folder = journey.folder
        steps = journey.steps.exclude(status=PresetJourneyStep.Status.NOT_APPLICABLE)
        total_steps = steps.count()
        completed_steps = steps.filter(
            status__in=[PresetJourneyStep.Status.DONE, PresetJourneyStep.Status.SKIPPED]
        ).count()

        stats = {
            "total_steps": total_steps,
            "completed_steps": completed_steps,
            "progress_percent": (
                round(completed_steps / total_steps * 100) if total_steps > 0 else 0
            ),
            "assets": Asset.objects.filter(folder=folder).count(),
            "risk_scenarios": RiskScenario.objects.filter(
                risk_assessment__folder=folder
            ).count(),
            "applied_controls": AppliedControl.objects.filter(folder=folder).count(),
        }

        # Compliance progress per compliance assessment in object_refs
        compliance_stats = {}
        readable_ca_qs = ComplianceAssessment.objects.all()
        for ref_name, obj_id in (journey.object_refs or {}).items():
            try:
                ca = readable_ca_qs.get(id=obj_id, folder=folder)
                total_ra, assessed_ra = ca._get_progress_counts()
                compliance_stats[ref_name] = {
                    "name": ca.name,
                    "total": total_ra,
                    "assessed": assessed_ra,
                    "percent": (
                        int(assessed_ra / total_ra * 100) if total_ra > 0 else 0
                    ),
                }
            except ComplianceAssessment.DoesNotExist, ValueError:
                continue
        stats["compliance"] = compliance_stats
        return stats


class JourneyStepViewSet(BaseModelViewSet):
    model = PresetJourneyStep
    filterset_fields = ["journey", "status"]
    search_fields = ["title", "description"]
    # Asking for an approval does not change the journey: seeing the step and being
    # allowed to add a validation request, checked by its serializer, are enough.
    permission_overrides = {"request_approval": "view_presetjourneystep"}

    def perform_destroy(self, instance):
        from core import gates

        with transaction.atomic():
            gates.release(
                PresetJourneyStep.objects.filter(pk=instance.pk),
                instance.journey.folder,
                self.request.user,
            )
            super().perform_destroy(instance)

    @action(detail=True, methods=["get", "put"], url_path="request-approval")
    def request_approval(self, request, pk=None):
        """GET: what to show before asking. PUT: ask, with the fields of a validation
        request: `approver` or `stages`, `request_notes`, `validation_deadline` and
        the linked objects. Without any, all the linked work the caller may view."""
        from core import gates

        step = self.get_object()
        context = self.get_serializer_context()
        serializer = ValidationFlowWriteSerializer(context=context)
        work, hidden = gates.split_visible(
            gates.linked_work(step.journey), serializer._viewable_ids
        )
        fixed = gates.default_approvers(step, request.user)
        if request.method == "GET":
            return Response(
                {
                    "default_approvers": gates.name_approvers(fixed),
                    "suggested_approver": None
                    if fixed
                    else gates.suggested_approver(step, request.user),
                    "open_steps": gates.open_earlier_steps(step),
                    "linked_work": gates.describe(work),
                    "hidden_work": hidden,
                    **gates.not_covered(step.journey, request.user),
                }
            )

        if not isinstance(request.data, dict):
            raise DRFValidationError({"error": "invalidRequest"})
        fields = ("approver", "stages", "request_notes", "validation_deadline")
        data = {
            name: request.data[name]
            for name in (*fields, *ValidationFlow.ITEM_TYPES)
            if name in request.data
        }
        if fixed:
            if data.get("approver") or data.get("stages"):
                raise DRFValidationError({"stages": "journeyGateApproversFixed"})
            data.pop("approver", None)
            data["stages"] = fixed
            context["approvers_fixed"] = True
        elif not data.get("approver") and not data.get("stages"):
            raise DRFValidationError({"stages": "validationStageRequired"})
        if not data.keys() & ValidationFlow.ITEM_TYPES.keys():
            data |= {name: [obj.pk for obj in objs] for name, objs in work.items()}
        with transaction.atomic():
            # Two people may ask at once.
            step = get_object_or_404(
                PresetJourneyStep.objects.select_for_update(), pk=step.pk
            )
            if (
                step.kind != PresetJourneyStep.Kind.GATE
                or step.status not in gates.OPEN_STATUSES
                or (step.validation_flow and step.validation_flow.is_open)
            ):
                raise DRFValidationError({"error": "journeyGateCannotRequestApproval"})
            serializer = ValidationFlowWriteSerializer(
                data=data | {"folder": step.journey.folder_id}, context=context
            )
            if fixed and not serializer.is_valid() and "stages" in serializer.errors:
                # The requester can do nothing about them.
                raise DRFValidationError(
                    {"error": "journeyGateDefaultApproversUnavailable"}
                )
            serializer.is_valid(raise_exception=True)
            step.validation_flow = serializer.save(lock_on_accept=False)
            step.approvers_fixed = bool(fixed)
            step.status = PresetJourneyStep.Status.IN_PROGRESS
            step.save(
                update_fields=[
                    "validation_flow",
                    "approvers_fixed",
                    "status",
                    "updated_at",
                ]
            )
            step.journey.save(update_fields=["updated_at"])
        return Response(PresetJourneyStepReadSerializer(step, context=context).data)

    # PUT/PATCH/DELETE map to the step's change permission, POST would ask for `add`.
    @action(detail=True, methods=["put"], name="Link or unlink a deliverable")
    def deliverables(self, request, pk=None):
        """`{model: <url model>, id, linked: bool}`"""
        from core.urls import router

        step = self.get_object()
        model = next(
            (
                getattr(viewset, "model", None)
                for prefix, viewset, _ in router.registry
                if prefix == request.data.get("model")
            ),
            None,
        )
        try:
            readable = model is not None and RoleAssignment.is_object_readable(
                request.user, model, uuid.UUID(str(request.data.get("id")))
            )
        except ValueError, NotImplementedError:
            readable = False
        if not readable:
            return Response(status=status.HTTP_404_NOT_FOUND)
        target = model.objects.get(pk=request.data["id"])
        if request.data.get("linked", True):
            ProducedObjectLink.record(step, target)
            if step.status == PresetJourneyStep.Status.NOT_STARTED:
                step.status = PresetJourneyStep.Status.IN_PROGRESS
                step.save(update_fields=["status", "updated_at"])
        else:
            ProducedObjectLink.produced_from(step).filter(
                content_type=ContentType.objects.get_for_model(target),
                object_id=target.pk,
            ).delete()
        return Response(
            PresetJourneyStepReadSerializer(step, context={"request": request}).data
        )


class OrganisationObjectiveViewSet(ExportMixin, BaseModelViewSet):
    model = OrganisationObjective
    usage_relations = (
        ("core.AppliedControl", "objectives"),
        ("core.TaskTemplate", "objectives"),
        ("core.Asset", "organisation_objectives"),
        ("metrology.MetricInstance", "organisation_objectives"),
    )
    export_config = {
        "filename": "objectives_export",
        "fields": {
            "ref_id": {"source": "ref_id", "label": "ref_id"},
            "name": {"source": "name", "label": "name"},
            "description": {"source": "description", "label": "description"},
            "domain": {"source": "folder.name", "label": "domain"},
            "status": {"source": "get_status_display", "label": "status"},
            "health": {"source": "get_health_display", "label": "health"},
            "is_active": {"source": "is_active", "label": "is_active"},
            "start_date": {"source": "start_date", "label": "start_date"},
            "eta": {"source": "eta", "label": "eta"},
            "due_date": {"source": "due_date", "label": "due_date"},
            "closing_date": {"source": "closing_date", "label": "closing_date"},
            "assigned_to": {
                "source": "assigned_to",
                "label": "assigned_to",
                "format": lambda qs: ",".join(str(a) for a in qs.all()),
            },
            "applied_controls": {
                "source": "applied_controls",
                "label": "applied_controls",
                "format": lambda qs: "\n".join(str(c) for c in qs.all()),
            },
            "metrics": {
                "source": "metrics",
                "label": "metrics",
                "format": lambda qs: "\n".join(str(m) for m in qs.all()),
            },
            "observation": {"source": "observation", "label": "observation"},
        },
        "select_related": ["folder"],
        "prefetch_related": ["assigned_to", "applied_controls", "metrics"],
        "wrap_columns": ["name", "description", "applied_controls", "observation"],
    }

    filterset_fields = [
        "folder",
        "status",
        "health",
        "issues",
        "assigned_to",
        "is_active",
        "start_date",
        "eta",
        "due_date",
        "closing_date",
    ]
    search_fields = ["name", "description"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(OrganisationObjective.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get health choices")
    def health(self, request):
        return Response(dict(OrganisationObjective.Health.choices))

    @action(detail=False, name="Get is_active choices")
    def is_active(self, request):
        return Response({"true": str(_("Yes")), "false": str(_("No"))})

    @action(
        detail=True,
        name="Duplicate organisation objective",
        methods=["post"],
        serializer_class=OrganisationObjectiveDuplicateSerializer,
    )
    def duplicate(self, request, pk):
        serializer = OrganisationObjectiveDuplicateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if not RoleAssignment.is_object_accessible(
            request.user, "view", OrganisationObjective, UUID(pk)
        ):
            return Response(
                {"results": "organisation objective not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        new_folder = data["folder"]
        check_folder_add_permission(request.user, new_folder, OrganisationObjective)
        objective = self.get_object()
        duplicate_objective = OrganisationObjective.objects.create(
            name=data["name"],
            description=data["description"],
            folder=new_folder,
            ref_id=None if auto_ref_id_enabled() else objective.ref_id,
            observation=objective.observation,
            status=objective.status,
            health=objective.health,
            is_active=objective.is_active,
            start_date=objective.start_date,
            eta=objective.eta,
            due_date=objective.due_date,
            closing_date=objective.closing_date,
        )
        duplicate_objective.issues.set(objective.issues.all())
        duplicate_objective.assets.set(objective.assets.all())
        duplicate_objective.tasks.set(objective.tasks.all())
        duplicate_objective.assigned_to.set(objective.assigned_to.all())
        duplicate_objective.metrics.set(objective.metrics.all())

        return Response(
            {
                "results": self._mask_related_objects(
                    OrganisationObjectiveReadSerializer(duplicate_objective)
                )
            }
        )


class OrganisationIssueViewSet(BaseModelViewSet):
    model = OrganisationIssue

    filterset_fields = [
        "folder",
        "category",
        "origin",
        "status",
        "start_date",
        "expiration_date",
    ]
    search_fields = ["name", "description"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get category choices")
    def category(self, request):
        return Response(dict(OrganisationIssue.Category.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get origin choices")
    def origin(self, request):
        return Response(dict(OrganisationIssue.Origin.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(OrganisationIssue.Status.choices))


class CampaignViewSet(BaseModelViewSet):
    model = Campaign

    filterset_fields = [
        "folder",
        "frameworks",
        "perimeters",
        "entities",
        "status",
        "kind",
    ]
    search_fields = ["name", "description"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder")
            .prefetch_related(
                "frameworks",
                "entities",
                "compliance_assessments",
                # Perimeter.__str__ reads folder.name.
                Prefetch(
                    "perimeters", queryset=Perimeter.objects.select_related("folder")
                ),
            )
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Campaign.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get kind choices")
    def kind(self, request):
        return Response(dict(Campaign.Kind.choices))

    @action(detail=True, methods=["post"], name="Start the campaign")
    def start(self, request, pk):
        """Move a campaign from wiring to under way.

        Re-running only picks up what is still in draft. The mail goes to a background task.
        """
        if not RoleAssignment.is_object_accessible(
            request.user, "change", Campaign, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        campaign = self.get_object()
        audits = list(ComplianceAssessment.objects.filter(campaign=campaign))
        if not audits:
            return Response(
                {"error": "campaignHasNoAudits"}, status=status.HTTP_400_BAD_REQUEST
            )

        from core.utils import ensure_audit_assignment

        started = 0
        unassigned = []
        with transaction.atomic():
            for audit in audits:
                # Re-check the source first: an assignee added after launch is
                # otherwise unreachable, as nothing else wires an existing audit.
                ensure_audit_assignment(audit)
                drafts = audit.requirement_assignments.filter(
                    status=RequirementAssignment.Status.DRAFT
                )
                if not audit.requirement_assignments.filter(
                    actor__isnull=False
                ).exists():
                    # Still nobody to answer: no perimeter default assignee, a third
                    # party with no representative, or an assignment everybody was
                    # taken off. Reported, never silently skipped.
                    unassigned.append(audit.name)
                for assignment in drafts:
                    assignment.status = RequirementAssignment.Status.IN_PROGRESS
                    assignment.save(update_fields=["status"])
                    RequirementAssignmentEvent.objects.create(
                        assignment=assignment,
                        event_type=RequirementAssignment.Status.IN_PROGRESS,
                        event_actor=request.user,
                        folder=assignment.folder,
                    )
                    started += 1
                # Otherwise the audit stays "planned", which the cross-audit report
                # filters out — a started campaign would read as empty.
                if audit.status == ComplianceAssessment.Status.PLANNED:
                    audit.status = ComplianceAssessment.Status.IN_PROGRESS
                    audit.save(update_fields=["status"])

            # For a third party the assessment is the object on screen — the campaign
            # lists those, not the questionnaires behind them — so it has to move too.
            from tprm.models import EntityAssessment

            EntityAssessment.objects.filter(
                compliance_assessment__in=audits,
                status=ComplianceAssessment.Status.PLANNED,
            ).update(status=ComplianceAssessment.Status.IN_PROGRESS)

            # `None`, not just DRAFT: the column is nullable and campaigns created
            # before it had a default carry no status at all.
            if campaign.status in (None, "", Campaign.Status.DRAFT):
                campaign.status = Campaign.Status.IN_PROGRESS
                campaign.save(update_fields=["status"])

        if mailer.mailing_enabled():
            from core.tasks import notify_campaign_assignees

            transaction.on_commit(lambda: notify_campaign_assignees(str(campaign.id)))
            warning = []
        else:
            warning = ["noMailerConfigured"]

        return Response(
            {
                "audits": len(audits),
                "started": started,
                "unassigned": unassigned,
                "warning": warning,
            }
        )

    @action(detail=True, name="Get campaign dashboard")
    def dashboard(self, request, pk):
        """Series and counts the campaign widgets need, in one round trip."""
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Campaign, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        campaign = self.get_object()
        audit_ids = list(
            ComplianceAssessment.objects.filter(campaign=campaign).values_list(
                "id", flat=True
            )
        )
        return Response(
            {
                "trend": self._campaign_trend(audit_ids),
                "assignments": self._campaign_assignments(audit_ids),
            }
        )

    @staticmethod
    def _campaign_trend(audit_ids):
        """Daily campaign completion, weighted by requirement count.

        HistoricalMetric only holds a row for the days an audit changed, so the last
        sample is carried forward.
        """
        if not audit_ids:
            return []
        rows = (
            HistoricalMetric.objects.filter(
                model="ComplianceAssessment", object_id__in=audit_ids
            )
            .order_by("date")
            .values_list("date", "object_id", "data")
        )
        by_date = {}
        for day, object_id, data in rows:
            reqs = (data or {}).get("reqs") or {}
            total = reqs.get("total") or 0
            progress = reqs.get("progress_perc") or 0
            by_date.setdefault(day, {})[object_id] = (total, progress)
        if not by_date:
            return []

        series = []
        last_seen = {}
        day = min(by_date)
        today = date.today()
        while day <= today:
            last_seen.update(by_date.get(day, {}))
            total = sum(t for t, _ in last_seen.values())
            assessed = sum(t * p / 100 for t, p in last_seen.values())
            series.append(
                {
                    "date": day.isoformat(),
                    # round, not int: the reconstruction lands on values like
                    # 57.99999999999999, which truncation would report as 57.
                    "progress": round(assessed / total * 100) if total else 0,
                }
            )
            day += timedelta(days=1)
        return series

    @staticmethod
    def _campaign_assignments(audit_ids):
        if not audit_ids:
            return {"per_status": {}, "flagged": 0, "unassigned": 0}
        per_status = {
            row["status"]: row["count"]
            for row in RequirementAssignment.objects.filter(
                compliance_assessment_id__in=audit_ids
            )
            .values("status")
            .annotate(count=Count("id"))
        }
        flagged = RequirementAssessment.objects.filter(
            compliance_assessment_id__in=audit_ids,
            review_state=RequirementAssessment.ReviewState.CHANGES_REQUESTED,
        ).count()
        # Audits nobody holds: no assignment, or none with anybody on it. Surfaced
        # so the page can keep offering "start" as the way to wire them once the
        # missing representative or assignee is added.
        unassigned = (
            ComplianceAssessment.objects.filter(id__in=audit_ids)
            .exclude(requirement_assignments__actor__isnull=False)
            .count()
        )
        return {"per_status": per_status, "flagged": flagged, "unassigned": unassigned}

    @action(detail=True, name="Get campaign metrics")
    def metrics(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Campaign, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        campaign = self.get_object()
        return Response(campaign.metrics())

    @staticmethod
    def _campaign_implementation_groups(campaign, framework):
        if not campaign.selected_implementation_groups:
            return None
        groups = [
            group["value"]
            for group in campaign.selected_implementation_groups
            if group["framework"] == str(framework.id)
        ]
        return groups or None

    def perform_create(self, serializer):
        # One transaction: a campaign that fails halfway through launching would
        # otherwise be left committed with only some of its audits.
        with transaction.atomic():
            super().perform_create(serializer)
            campaign = serializer.instance
            frameworks = campaign.frameworks.all()
            if campaign.kind == Campaign.Kind.THIRD_PARTY:
                self._launch_third_party(campaign, frameworks)
            else:
                self._launch_internal(campaign, frameworks)

    def _launch_internal(self, campaign, frameworks):
        from core.utils import assign_audit_to, build_initial_field_visibility

        for perimeter in campaign.perimeters.all():
            # The perimeter says who answers for it; the campaign just hands them the
            # work. Assignments are created in DRAFT — starting the campaign sends.
            assignees = list(perimeter.default_assignee.all())
            for framework in frameworks:
                compliance_assessment = ComplianceAssessment.objects.create(
                    name=f"{campaign.name} - {perimeter.name} - {framework.name}",
                    campaign=campaign,
                    perimeter=perimeter,
                    framework=framework,
                    folder=perimeter.folder,
                    due_date=campaign.due_date,
                    selected_implementation_groups=self._campaign_implementation_groups(
                        campaign, framework
                    ),
                    field_visibility=build_initial_field_visibility(framework),
                )
                compliance_assessment.create_requirement_assessments()
                if assignees:
                    compliance_assessment.authors.set(assignees)
                    assign_audit_to(compliance_assessment, assignees)

    def _launch_third_party(self, campaign, frameworks):
        from tprm.models import EntityAssessment
        from tprm.services import create_enclave_audit, grant_respondent_access

        for entity in campaign.entities.all():
            for framework in frameworks:
                assessment = EntityAssessment.objects.create(
                    name=f"{campaign.name} - {entity.name} - {framework.name}",
                    folder=campaign.folder,
                    entity=entity,
                    due_date=campaign.due_date,
                )
                audit = create_enclave_audit(
                    assessment,
                    framework,
                    self._campaign_implementation_groups(campaign, framework),
                )
                # The campaign FK lives on the audit, not the assessment.
                audit.campaign = campaign
                audit.save(update_fields=["campaign"])
                # Built by hand rather than through the serializer, so the access the
                # serializer grants has to be granted here too: without it the
                # questionnaire is invisible to the representatives it is addressed to.
                assessment.refresh_from_db()
                grant_respondent_access(assessment)
