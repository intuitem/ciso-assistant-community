from django.db.utils import IntegrityError
from openpyxl import Workbook
from openpyxl.styles import Alignment
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from types import MappingProxyType
from django.db.models import (
    F,
    Q,
    Value,
    Min,
    Subquery,
    OuterRef,
    When,
    Case,
    Exists,
    Prefetch,
)

from collections import defaultdict
import django_filters as df


import io


from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page


from django.contrib.auth.models import Permission

from django.db import models, transaction
from django.http import HttpResponse
from django_filters.rest_framework import DjangoFilterBackend
from iam.models import Folder, Permission, RoleAssignment
from rest_framework import filters, generics, serializers, status
from rest_framework.decorators import (
    action,
)
from rest_framework.response import Response
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    ValidationError as DRFValidationError,
)


from core.helpers import *
from core.models import (
    ComplianceAssessment,
    Terminology,
)
from core.utils import (
    escape_excel_formula,
    bulk_update_with_log,
    get_respondent_scoped_folder_ids,
    _generate_occurrences,
    _create_task_dict,
)
from dateutil import relativedelta as rd


from ..models import *
from ..serializers import *


DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from global_settings.utils import (
    ff_is_enabled,
)


from .base import (
    BaseModelViewSet,
    ExportMixin,
    GenericFilterSet,
    LONG_CACHE_TTL,
    MAX_CALENDAR_RANGE_DAYS,
    READ_HEAVY_ACTIONS,
    SmartOrderingFilter,
    actor_bucket_identity,
    actor_prefetch,
    logger,
    requirement_assessments_payload,
    task_node_read_queryset,
    viewable_actor_ids,
)
from .controls import CommitmentActionsMixin, MaskedListMixin, scoped_findings_prefetch


def _next_occurrence_status(today):
    """Status the next-occurrence column shows: a one-time task's only node whatever
    its date, a recurring task's first node from today on."""
    return Case(
        When(
            is_recurrent=False,
            then=Subquery(
                TaskNode.objects.filter(task_template=OuterRef("pk"))
                .order_by("due_date")
                .values("status")[:1]
            ),
        ),
        When(
            is_recurrent=True,
            then=Subquery(
                TaskNode.objects.filter(
                    task_template=OuterRef("pk"), due_date__gte=today
                )
                .order_by("due_date")
                .values("status")[:1]
            ),
        ),
        default=Value(None),
        output_field=models.CharField(),
    )


def _last_occurrence_status(today):
    return Subquery(
        TaskNode.objects.filter(task_template=OuterRef("pk"), due_date__lt=today)
        .order_by("-due_date")
        .values("status")[:1]
    )


class TaskTemplateFilter(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())

    # A task can hang off the binder itself or off one of its findings; the action plan
    # wants both, the way the applied-control filter walks findings back to the binder.
    findings_assessments = df.ModelMultipleChoiceFilter(
        method="filter_findings_assessments",
        queryset=FindingsAssessment.objects.all(),
        label="Findings assessments",
    )

    def filter_findings_assessments(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(
            Q(findings_assessment__in=value)
            | Q(findings__findings_assessment__in=value)
        ).distinct()

    # A task reaches an audit three ways — on the audit, on a requirement assessment,
    # or on a finding raised from one — and the action plan must walk all three.
    compliance_assessments = df.ModelMultipleChoiceFilter(
        method="filter_compliance_assessments",
        queryset=ComplianceAssessment.objects.all(),
        label="Compliance assessments",
    )

    def filter_compliance_assessments(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(
            Q(compliance_assessments__in=value)
            | Q(requirement_assessments__compliance_assessment__in=value)
            | Q(findings__requirement_assessment__compliance_assessment__in=value)
        ).distinct()

    next_occurrence_status = df.MultipleChoiceFilter(
        choices=TaskNode.TASK_STATUS_CHOICES, method="filter_next_occurrence_status"
    )
    last_occurrence_status = df.MultipleChoiceFilter(
        choices=TaskNode.TASK_STATUS_CHOICES, method="filter_last_occurrence_status"
    )
    # An occurrence of an enabled task past its due date that nobody closed. The start
    # date says nothing about this: a recurring series always started in the past.
    overdue = df.BooleanFilter(method="filter_overdue", label="Overdue")

    class Meta:
        model = TaskTemplate
        fields = [
            "name",
            "assigned_to",
            "is_recurrent",
            "enabled",
            "applied_controls",
            "last_occurrence_status",
            "next_occurrence_status",
            "evidences",
            "objectives",
            "incidents",
            "findings",
            "vulnerabilities",
            "requirement_assessments",
            "filtering_labels",
            "task_date",
        ]

    def filter_last_occurrence_status(self, queryset, name, values):
        # The column leaves one-time tasks blank, so the filter must not match them.
        return (
            queryset.filter(is_recurrent=True)
            .alias(_last_status=_last_occurrence_status(timezone.localdate()))
            .filter(_last_status__in=values)
        )

    def filter_next_occurrence_status(self, queryset, name, values):
        return queryset.alias(
            _next_status=_next_occurrence_status(timezone.localdate())
        ).filter(_next_status__in=values)

    def filter_overdue(self, queryset, name, value):
        if value is None:
            return queryset
        # A disabled task is never late, as the overdue email skips it too.
        late = Q(enabled=True) & Exists(
            TaskNode.objects.filter(
                task_template=OuterRef("pk"),
                due_date__lt=timezone.localdate(),
                status__in=TaskNode.OPEN_STATUSES,
            )
        )
        return queryset.filter(late if value else ~late)


def _bucket_by_date(due, today):
    """Same buckets as the applied-control analytics, so the two pages read alike."""
    if due is None:
        return "no_eta"
    if due < today:
        return "overdue"
    if due <= today + timedelta(days=30):
        return "due_30d"
    if due <= today + timedelta(days=90):
        return "due_90d"
    return "later"


def _due_bucket(task, node, overdue, today):
    """A date alone does not make a task late: a finished one-time task is closed,
    and a past date with nothing open behind it (a series with no upcoming
    occurrence, say) has no due date left to report. A disabled task is closed
    whatever its occurrences say: the deadline emails skip it too."""
    if not task.enabled:
        return "closed"
    if overdue:
        return "overdue"
    if not task.is_recurrent and node and node.status not in TaskNode.OPEN_STATUSES:
        return "closed"
    due = node.due_date if node else task.task_date
    if due is not None and due < today:
        return "no_eta"
    return _bucket_by_date(due, today)


class TaskTemplateViewSet(CommitmentActionsMixin, ExportMixin, BaseModelViewSet):
    model = TaskTemplate
    usage_relations = (
        ("core.Evidence", "task_templates"),
        ("core.Incident", "task_templates"),
        ("core.Finding", "task_templates"),
        ("core.Vulnerability", "task_templates"),
    )

    filterset_fields = [
        "assigned_to",
        "is_recurrent",
        "enabled",
        "folder",
        "applied_controls",
        "evidences",
        "filtering_labels",
    ]
    search_fields = ["ref_id", "name"]
    filterset_class = TaskTemplateFilter

    @action(detail=False, methods=["get"], name="Get task analytics")
    def analytics(self, request):
        """Aggregates over the filtered task queryset."""
        queryset = self.filter_queryset(self.get_queryset())
        # `str(actor)` resolves a OneToOne hop, so the actor prefetch has to join the
        # target in; `commitments` is already prefetched by get_queryset.
        tasks = list(
            queryset.select_related("folder").prefetch_related(
                actor_prefetch("assigned_to")
            )
        )
        today = timezone.localdate()

        # One query for every occurrence, grouped in python: the serializer's
        # per-template lookup would be a query per row. Same rule as
        # `get_next_occurrence_status`, so the chart and the column agree.
        recurrent_ids = {t.id for t in tasks if t.is_recurrent}
        next_node_by_template: dict = {}
        # Same rule as the list's `overdue` filter: an open occurrence past due.
        overdue_ids: set = set()
        for node in (
            TaskNode.objects.filter(task_template__in=[t.id for t in tasks])
            .order_by("due_date")
            .only("task_template_id", "status", "due_date")
        ):
            if (
                node.due_date is not None
                and node.due_date < today
                and node.status in TaskNode.OPEN_STATUSES
            ):
                overdue_ids.add(node.task_template_id)
            if node.task_template_id in recurrent_ids and (
                node.due_date is None or node.due_date < today
            ):
                continue
            next_node_by_template.setdefault(node.task_template_id, node)

        by_status: dict = {}
        due_buckets = {
            key: {"key": key, "count": 0}
            for key in ("overdue", "due_30d", "due_90d", "later", "no_eta", "closed")
        }
        assignee_counts: dict = {}
        folder_counts: dict = {}
        recurrence = {"one_time": 0, "recurrent": 0}
        commitment_states: dict = {}
        slipped = breached = 0
        commitment_enabled = ff_is_enabled("commitment_management")
        allowed_actor_ids = viewable_actor_ids(request.user)

        for task in tasks:
            node = next_node_by_template.get(task.id)

            status = (node.status if node else None) or "_unset"
            entry = by_status.setdefault(status, {"key": status, "count": 0})
            entry["count"] += 1

            bucket_key = _due_bucket(task, node, task.id in overdue_ids, today)
            due_buckets[bucket_key]["count"] += 1

            recurrence["recurrent" if task.is_recurrent else "one_time"] += 1

            # Key by folder_id so two domains sharing a name stay separate.
            folder_key = str(task.folder_id)
            bucket = folder_counts.setdefault(
                folder_key,
                {
                    "key": folder_key,
                    "label": task.folder.name,
                    "count": 0,
                    "status_breakdown": {},
                },
            )
            bucket["count"] += 1
            segment = bucket["status_breakdown"].setdefault(
                status, {"key": status, "count": 0}
            )
            segment["count"] += 1

            for actor in task.assigned_to.all():
                actor_key, label = actor_bucket_identity(actor, allowed_actor_ids)
                bucket = assignee_counts.setdefault(
                    actor_key,
                    {
                        "key": actor_key,
                        "label": label,
                        "count": 0,
                        "status_breakdown": {},
                    },
                )
                bucket["count"] += 1
                segment = bucket["status_breakdown"].setdefault(
                    status, {"key": status, "count": 0}
                )
                segment["count"] += 1

            if commitment_enabled and not task.is_recurrent:
                state = task.commitment_state or "--"
                bucket = commitment_states.setdefault(state, {"key": state, "count": 0})
                bucket["count"] += 1
                if task.commitment_has_slipped:
                    slipped += 1
                if task.commitment_is_breached:
                    breached += 1

        def top_buckets(counts: dict, limit: int = 10) -> list:
            """Top buckets by count, each with its status_breakdown flattened.

            The order is fixed server-side so the charts stay stable across
            reloads, as top_owners does for applied controls.
            """
            buckets = sorted(counts.values(), key=lambda b: -b["count"])[:limit]
            for bucket in buckets:
                bucket["status_breakdown"] = sorted(
                    bucket["status_breakdown"].values(), key=lambda b: -b["count"]
                )
            return buckets

        by_assignee = top_buckets(assignee_counts)

        payload = {
            "count": len(tasks),
            "by_status": sorted(by_status.values(), key=lambda b: -b["count"]),
            "due_buckets": list(due_buckets.values()),
            "by_assignee": by_assignee,
            "by_folder": top_buckets(folder_counts),
            "unassigned": sum(1 for t in tasks if not t.assigned_to.all()),
            "recurrence": recurrence,
        }
        if commitment_enabled:
            payload["commitment"] = {
                "by_state": sorted(
                    commitment_states.values(), key=lambda b: -b["count"]
                ),
                "slipped": slipped,
                "breached": breached,
            }
        return Response(payload)

    export_config = {
        "filename": "task_templates",
        "select_related": ["folder"],
        "prefetch_related": [
            "assigned_to",
            "evidences",
            "applied_controls",
            "compliance_assessments",
            "risk_assessments",
            "assets",
            "findings_assessment",
            "filtering_labels",
        ],
        "fields": {
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "folder": {"source": "folder.name", "label": "folder", "escape": True},
            "is_recurrent": {
                "source": "is_recurrent",
                "label": "is_recurrent",
                "format": lambda x: "Yes" if x else "No",
            },
            "task_date": {
                "source": "task_date",
                "label": "task_date",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "schedule_frequency": {
                "source": "schedule",
                "label": "schedule_frequency",
                "format": lambda s: s.get("frequency", "") if s else "",
            },
            "schedule_interval": {
                "source": "schedule",
                "label": "schedule_interval",
                "format": lambda s: str(s.get("interval", "")) if s else "",
            },
            "schedule_days_of_week": {
                "source": "schedule",
                "label": "schedule_days_of_week",
                "format": lambda s: (
                    ",".join(str(d) for d in s.get("days_of_week", [])) if s else ""
                ),
            },
            "schedule_weeks_of_month": {
                "source": "schedule",
                "label": "schedule_weeks_of_month",
                "format": lambda s: (
                    ",".join(str(d) for d in s.get("weeks_of_month", [])) if s else ""
                ),
            },
            "schedule_months_of_year": {
                "source": "schedule",
                "label": "schedule_months_of_year",
                "format": lambda s: (
                    ",".join(str(d) for d in s.get("months_of_year", [])) if s else ""
                ),
            },
            "schedule_end_date": {
                "source": "schedule",
                "label": "schedule_end_date",
                "format": lambda s: s.get("end_date", "") if s else "",
            },
            "schedule_occurrences": {
                "source": "schedule",
                "label": "schedule_occurrences",
                "format": lambda s: str(s.get("occurrences", "")) if s else "",
            },
            "schedule_overdue_behavior": {
                "source": "schedule",
                "label": "schedule_overdue_behavior",
                "format": lambda s: s.get("overdue_behavior", "") if s else "",
            },
            "next_occurrence": {
                "source": "get_next_occurrence",
                "label": "next_occurrence",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "next_occurrence_status": {
                "source": "get_next_occurrence_status",
                "label": "next_occurrence_status",
            },
            "enabled": {
                "source": "enabled",
                "label": "enabled",
                "format": lambda x: "Yes" if x else "No",
            },
            "assigned_to": {
                "source": "assigned_to.all",
                "label": "assigned_to",
                "format": lambda actors: (
                    ", ".join([str(a) for a in actors]) if actors else ""
                ),
            },
            "assets": {
                "source": "assets.all",
                "label": "assets",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "applied_controls": {
                "source": "applied_controls.all",
                "label": "applied_controls",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "evidences": {
                "source": "evidences.all",
                "label": "evidences",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(item.name) for item in items)
                    if items
                    else ""
                ),
            },
            "compliance_assessments": {
                "source": "compliance_assessments.all",
                "label": "compliance_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "risk_assessments": {
                "source": "risk_assessments.all",
                "label": "risk_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "findings_assessment": {
                "source": "findings_assessment.all",
                "label": "findings_assessment",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "link": {"source": "link", "label": "link", "escape": True},
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(
                    escape_excel_formula(o.label) for o in qs.all()
                ),
            },
        },
        "wrap_columns": ["name", "description"],
        "task_node_fields": {
            "due_date": {
                "source": "due_date",
                "label": "due_date",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "scheduled_date": {
                "source": "scheduled_date",
                "label": "scheduled_date",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "status": {"source": "status", "label": "status"},
            "observation": {
                "source": "observation",
                "label": "observation",
                "escape": True,
            },
            "assigned_to": {
                "source": "task_template.assigned_to.all",
                "label": "assigned_to",
                "format": lambda actors: (
                    ", ".join([str(a) for a in actors]) if actors else ""
                ),
            },
            "expected_evidence": {
                "source": "task_template.evidences.all",
                "label": "expected_evidence",
                # Note: Formatting with done/pending status is handled specially in export_tasks_xlsx
                "format": lambda items: (
                    ", ".join([item.name for item in items]) if items else ""
                ),
            },
            # "evidences": {
            #     "source": "evidences.all",
            #     "label": "evidences",
            #     "format": lambda items: ", ".join([item.name for item in items])
            #     if items
            #     else "",
            # },
            "assets": {
                "source": "task_template.assets.all",
                "label": "assets",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "applied_controls": {
                "source": "task_template.applied_controls.all",
                "label": "applied_controls",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "compliance_assessments": {
                "source": "task_template.compliance_assessments.all",
                "label": "compliance_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "risk_assessments": {
                "source": "task_template.risk_assessments.all",
                "label": "risk_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "findings_assessment": {
                "source": "task_template.findings_assessment.all",
                "label": "findings_assessment",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "labels": {
                "source": "task_template.filtering_labels",
                "label": "labels",
                "format": lambda qs: (
                    ",".join(escape_excel_formula(o.label) for o in qs.all())
                    if qs
                    else ""
                ),
            },
        },
    }

    def get_queryset(self):
        qs = super().get_queryset().select_related("folder")
        if self.action in READ_HEAVY_ACTIONS:
            # Opt-in columns: one query each, not one per row.
            qs = qs.prefetch_related(
                "filtering_labels__folder",
                "incidents",
                "evidences",
                "assets",
                "applied_controls",
                "compliance_assessments",
                Prefetch(
                    "requirement_assessments",
                    queryset=RequirementAssessment.objects.select_related(
                        "requirement"
                    ),
                ),
                "risk_assessments",
                actor_prefetch("assigned_to"),
                "findings_assessment",
                "vulnerabilities",
                "commitments__committed_by",
                # Stands in for a plain "findings": same lookup, binder-scoped.
                scoped_findings_prefetch(self.request),
            )
        ordering = self.request.query_params.get("ordering", "")

        # The serializer reads these three columns on every row, and each falls back
        # to its own TaskNode query when the annotation is missing — ~114 queries on
        # a page of 50. Sorting is not the only reason to resolve them here.
        if self.action in READ_HEAVY_ACTIONS or any(
            f in ordering
            for f in (
                "next_occurrence",
                "last_occurrence_status",
                "next_occurrence_status",
            )
        ):
            today = timezone.localdate()
            qs = qs.annotate(
                next_occurrence=Case(
                    When(is_recurrent=False, then=Min("tasknode__due_date")),
                    When(
                        is_recurrent=True,
                        then=Min(
                            "tasknode__due_date",
                            filter=Q(tasknode__due_date__gte=today),
                        ),
                    ),
                    default=Value(None),
                    output_field=models.DateField(),
                ),
                last_occurrence_status=_last_occurrence_status(today),
                next_occurrence_status=_next_occurrence_status(today),
                # The serializer exposes the single occurrence's status and
                # observation directly; without these it fetches that node per row.
                one_time_status=Subquery(
                    TaskNode.objects.filter(task_template=OuterRef("pk"))
                    .order_by("due_date")
                    .values("status")[:1]
                ),
                one_time_observation=Subquery(
                    TaskNode.objects.filter(task_template=OuterRef("pk"))
                    .order_by("due_date")
                    .values("observation")[:1]
                ),
            )

        return qs

    def task_calendar(self, task_templates, start=None, end=None):
        """Generate calendar of tasks for the given templates."""
        today = timezone.localdate()
        task_templates = list(task_templates)
        task_templates_by_id = {
            str(template.id): template for template in task_templates
        }
        tasks_list = []

        # Serializing a node one at a time costs ~7 queries each, because nothing is
        # prefetched on a lone instance. Stand in for each with a placeholder here
        # and serialize the whole set once at the end, off a joined queryset.
        deferred_nodes: dict[str, TaskNode] = {}

        def rescue(node):
            """Clear the GC flag, but only when it is actually set.

            The calendar rescues nodes on every view; an unconditional save still
            runs clean() and an UPDATE for a row that already holds the value.
            """
            if node.to_delete:
                node.to_delete = False
                node.save(update_fields=["to_delete"])

        def defer(node):
            deferred_nodes[str(node.id)] = node
            # Carries what the code below reads off a real entry: an id, a due date,
            # and the absence of "virtual".
            return {"id": str(node.id), "due_date": node.due_date, "_deferred": True}

        for template in task_templates:
            if not template.is_recurrent:
                if not template.task_date:
                    continue
                tasks_list.append(_create_task_dict(template, template.task_date))
                continue

            start_date_param = start or template.task_date or today
            end_date_param = end or template.schedule.get("end_date")

            if not end_date_param:
                start_date = datetime.strptime(str(start_date_param), "%Y-%m-%d").date()
                end_date_param = (start_date + rd.relativedelta(months=1)).strftime(
                    "%Y-%m-%d"
                )

            try:
                start_date = datetime.strptime(str(start_date_param), "%Y-%m-%d").date()
                end_date = datetime.strptime(str(end_date_param), "%Y-%m-%d").date()
            except ValueError:
                return {"error": "Invalid date format. Use YYYY-MM-DD"}

            tasks = _generate_occurrences(template, start_date, end_date)
            tasks_list.extend(tasks)

            # Preserve TaskNodes manually rescheduled by the user
            # (due_date != scheduled_date)
            # Unmodified nodes (due_date == scheduled_date)
            # can be safely garbage-collected on schedule changes.
            existing_nodes = TaskNode.objects.filter(
                task_template=template,
            ).filter(
                Q(
                    scheduled_date__gte=start_date,
                    scheduled_date__lte=end_date,
                )
                | (
                    Q(due_date__gte=start_date, due_date__lte=end_date)
                    & (
                        Q(scheduled_date__isnull=True)
                        | ~Q(due_date=F("scheduled_date"))
                    )
                )
            )
            generated_scheduled_dates = {t["due_date"] for t in tasks}
            for node in existing_nodes:
                if node.due_date != node.scheduled_date:
                    # Always preserve user-rescheduled nodes
                    rescue(node)
                    if node.due_date and start_date <= node.due_date <= end_date:
                        tasks_list.append(defer(node))
                elif node.scheduled_date not in generated_scheduled_dates:
                    effective_date = node.due_date or node.scheduled_date
                    if effective_date and effective_date < today:
                        # Preserve past nodes whose slot was removed
                        rescue(node)
                        tasks_list.append(defer(node))

        def _parse_due_date(val):
            """Normalize due_date to a date object"""
            if isinstance(val, str):
                return datetime.strptime(val, "%Y-%m-%d").date()
            return val

        # Sort tasks by due date, skip entries without a due_date
        sorted_tasks = sorted(
            [t for t in tasks_list if t.get("due_date")],
            key=lambda x: _parse_due_date(x["due_date"]),
        )

        # Build a set of (template_id, date) identifiers for virtual tasks to materialize.
        # Every virtual task in the calendar range gets a DB record so it is
        # clickable/editable in the UI.
        # NOTE: All virtual tasks in the range are materialized. Currently the
        # calendar UI fetches one month at a time; if that changes, consider
        # adding an upper bound here.
        tasks_to_process_ids = set()
        for task in sorted_tasks:
            if not task.get("virtual"):
                continue
            template_id = task.get("task_template")
            task_date = task.get("due_date")
            if template_id and task_date:
                tasks_to_process_ids.add((template_id, task_date))

        processed_tasks_identifiers = set()
        materialized_node_ids = {
            str(task["id"])
            for task in tasks_list
            if task and not task.get("virtual") and task.get("id")
        }

        for i in range(len(tasks_list)):
            task = tasks_list[i]
            task_date = task.get("due_date")
            if not task_date:
                continue

            # Already-serialized TaskNodes from the DB don't need processing
            if not task.get("virtual"):
                continue

            task_template_id = task["task_template"]
            task_identifier = (task_template_id, task_date)

            if task_identifier in processed_tasks_identifiers:
                continue

            if task_identifier in tasks_to_process_ids:
                processed_tasks_identifiers.add(task_identifier)

                task_template = task_templates_by_id[str(task_template_id)]

                # Check if a node already exists for this recurrence slot
                rescheduled_node = TaskNode.objects.filter(
                    task_template=task_template,
                    scheduled_date=task_date,
                ).first()
                if rescheduled_node:
                    if rescheduled_node.due_date != task_date:
                        # Node was rescheduled — already preserved in
                        # the existing_nodes loop, drop the virtual entry.
                        tasks_list[i] = None
                        continue
                    task_node = rescheduled_node
                else:
                    try:
                        task_node, created = TaskNode.objects.get_or_create(
                            task_template=task_template,
                            due_date=task_date,
                            defaults={
                                "scheduled_date": task_date,
                                "status": "pending",
                                "folder": task_template.folder,
                            },
                        )
                    except IntegrityError:
                        existing_node = TaskNode.objects.filter(
                            task_template=task_template,
                            due_date=task_date,
                        ).first()
                        if not existing_node:
                            tasks_list[i] = None
                            continue
                        task_node = existing_node
                if str(task_node.id) in materialized_node_ids:
                    tasks_list[i] = None
                    continue
                materialized_node_ids.add(str(task_node.id))
                rescue(task_node)
                tasks_list[i] = defer(task_node)

        if deferred_nodes:
            nodes = task_node_read_queryset(
                TaskNode.objects.filter(id__in=deferred_nodes)
            )
            # Deliberately serialized without an "optimized_data" context: it and
            # PathField's own fallback disagree on objects sitting directly in the
            # root folder, and the calendar has always used the fallback.
            serialized = {
                str(row["id"]): row
                for row in TaskNodeReadSerializer(nodes, many=True).data
            }
            for i, task in enumerate(tasks_list):
                if task is not None and task.get("_deferred"):
                    tasks_list[i] = serialized.get(task["id"])

        return [task for task in tasks_list if task is not None]

    # Every occurrence in the horizon becomes a DB row, so the horizon is what
    # bounds the TaskNode table. Two things pull against each other: planning views
    # (yearly_review) read nodes without generating them, so a year has to be
    # covered to be plannable; but a daily task would be 365 rows. So: at least a
    # few periods ahead, extended to a year when that costs a sane number of rows,
    # and never more than that many occurrences.
    SYNC_AHEAD_OCCURRENCES = 3
    SYNC_MAX_OCCURRENCES = 53
    SYNC_MIN_HORIZON = rd.relativedelta(years=1)
    SYNC_HORIZON_CAP = rd.relativedelta(years=2)
    _SCHEDULE_UNIT = MappingProxyType(
        {
            "DAILY": rd.relativedelta(days=1),
            "WEEKLY": rd.relativedelta(weeks=1),
            "MONTHLY": rd.relativedelta(months=1),
            "YEARLY": rd.relativedelta(years=1),
        }
    )

    @classmethod
    def _sync_end_date(cls, schedule: dict | None, today):
        """Last date `_sync_task_nodes` materializes occurrences up to."""
        schedule = schedule or {}
        try:
            interval = max(int(schedule.get("interval") or 1), 1)
        except TypeError, ValueError:
            interval = 1
        unit = cls._SCHEDULE_UNIT.get(
            schedule.get("frequency"), rd.relativedelta(months=1)
        )
        end_date = today + unit * (interval * cls.SYNC_AHEAD_OCCURRENCES)
        min_end = today + cls.SYNC_MIN_HORIZON
        if end_date < min_end:
            # Reach for a full year, but stop at the occurrence budget so a short
            # period does not turn a year into hundreds of rows.
            end_date = min(
                min_end, today + unit * (interval * cls.SYNC_MAX_OCCURRENCES)
            )
        end_date = min(end_date, today + cls.SYNC_HORIZON_CAP)
        end_recurrence = schedule.get("end_date")
        if end_recurrence:
            # Never materialize past the date the recurrence itself stops.
            end_date = min(
                end_date, datetime.strptime(end_recurrence, "%Y-%m-%d").date()
            )
        return end_date

    def _sync_task_nodes(self, task_template: TaskTemplate):
        if task_template.is_recurrent:
            with transaction.atomic():
                today = timezone.localdate()
                # Soft-delete future TaskNode instances for re-evaluation.
                TaskNode.objects.filter(task_template=task_template).filter(
                    Q(scheduled_date__gte=today)
                    | Q(scheduled_date__isnull=True, due_date__gte=today)
                ).update(to_delete=True)
                # A disabled template generates nothing: the soft-delete above
                # plus the garbage collection below retire its pending future
                # occurrences without touching completed or annotated ones.
                if task_template.enabled:
                    self.task_calendar(
                        task_templates=self.get_queryset().filter(id=task_template.id),
                        start=task_template.task_date,
                        end=self._sync_end_date(task_template.schedule, today),
                    )

                # garbage-collect — only delete untouched nodes
                TaskNode.objects.filter(
                    to_delete=True,
                    task_template=task_template,
                    status="pending",
                    due_date=F("scheduled_date"),
                ).filter(
                    Q(observation__isnull=True) | Q(observation=""),
                ).exclude(
                    evidences__isnull=False,
                ).exclude(
                    evidence_revisions__isnull=False,
                ).delete()
                # Clear to_delete on surviving nodes
                TaskNode.objects.filter(
                    to_delete=True, task_template=task_template
                ).update(to_delete=False)

    @action(
        detail=False,
        name="Get tasks for the calendar",
        url_path="calendar/(?P<start>.+)/(?P<end>.+)",
    )
    def calendar(
        self,
        request,
        start=None,
        end=None,
    ):
        if start is None:
            start = timezone.now().date()
        if end is None:
            end = timezone.now().date() + relativedelta.relativedelta(months=1)
        try:
            span = datetime.strptime(str(end), "%Y-%m-%d") - datetime.strptime(
                str(start), "%Y-%m-%d"
            )
        except ValueError:
            return Response(
                {"error": "Invalid date format. Use YYYY-MM-DD"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not 0 <= span.days <= MAX_CALENDAR_RANGE_DAYS:
            return Response(
                {"error": "calendarRangeTooLarge"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        tasks = self.task_calendar(
            task_templates=self.get_queryset().filter(enabled=True),
            start=start,
            end=end,
        )
        # Each task is the read data of a task node: mask it as its `list` does.
        field_models = self._get_fieldsrelated_map(
            TaskNodeReadSerializer(), model=TaskNode
        )
        allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
        return Response(self._filter_related_fields(tasks, field_models, allowed_ids))

    def perform_update(self, serializer):
        task_template = serializer.save()
        self._sync_task_nodes(task_template)

    @action(detail=False, name="Export Tasks with Nodes as Multi-Sheet XLSX")
    def export_xlsx(self, request):
        """
        Export task templates with a summary sheet and individual sheets for each template's task nodes.
        """
        if not self.export_config:
            return HttpResponse(
                status=501, content="Export not configured for this model"
            )

        queryset = self._get_export_queryset()

        wb = Workbook()
        wb.remove(wb.active)

        summary_ws = wb.create_sheet(title="Summary")
        main_fields = self.export_config["fields"]
        main_headers = [f.get("label", name) for name, f in main_fields.items()]
        summary_ws.append(main_headers)

        wrap_alignment = Alignment(wrap_text=True, vertical="top")
        wrap_columns = self.export_config.get("wrap_columns", ["name", "description"])

        used_sheet_names = {"Summary"}
        task_node_fields = self.export_config.get("task_node_fields", {})

        template_counter = 0
        for obj in queryset:
            row = [
                self._resolve_field_value(obj, field_config)
                for field_config in main_fields.values()
            ]
            summary_ws.append(row)

            # Only include past task nodes due_date <= today
            today = timezone.localdate()

            task_nodes = (
                TaskNode.objects.filter(task_template=obj, due_date__lte=today)
                .select_related("task_template", "task_template__folder")
                .prefetch_related(
                    "evidences",
                    "task_template__assigned_to",
                    "task_template__evidences__revisions",  # Prefetch revisions for expected evidences
                    "task_template__assets",
                    "task_template__applied_controls",
                    "task_template__compliance_assessments",
                    "task_template__risk_assessments",
                    "task_template__findings_assessment",
                    "task_template__filtering_labels",
                )
                .order_by("due_date")
            )

            template_counter += 1

            if not task_nodes.exists():
                continue
            task_name = obj.name or f"Template_{obj.pk}"
            # Format: "1-task_name", "2-task_name", etc.
            base_name = f"{template_counter}-{task_name}"

            INVALID_CHARS = r"[\\\/\?\*\[\]:]"
            base_name = re.sub(INVALID_CHARS, "", base_name)

            # Excel sheet names have a 31 character limit
            sheet_name = base_name[:31]
            counter = 1
            while sheet_name in used_sheet_names:
                suffix = f" ({counter})"
                sheet_name = base_name[: 31 - len(suffix)] + suffix
                counter += 1
            used_sheet_names.add(sheet_name)

            detail_ws = wb.create_sheet(title=sheet_name)
            detail_headers = [
                f.get("label", name) for name, f in task_node_fields.items()
            ]
            detail_ws.append(detail_headers)

            for task_node in task_nodes:
                detail_row = []
                for field_name, field_config in task_node_fields.items():
                    if field_name == "expected_evidence":
                        # Special handling for expected evidence with done/pending status
                        evidences = self._viewable(
                            task_node.task_template.evidences.all()
                        )
                        evidence_statuses = []
                        for evidence in evidences:
                            last_revision = evidence.last_revision
                            if last_revision and last_revision.task_node == task_node:
                                status = "done"
                            else:
                                status = "pending"
                            evidence_statuses.append(f"{evidence.name} ({status})")
                        value = (
                            ", ".join(evidence_statuses) if evidence_statuses else ""
                        )
                    else:
                        value = self._resolve_field_value(task_node, field_config)
                    detail_row.append(value)
                detail_ws.append(detail_row)

            for col_idx, header in enumerate(detail_headers, 1):
                if header.lower() in wrap_columns:
                    for row_idx in range(1, detail_ws.max_row + 1):
                        detail_ws.cell(
                            row=row_idx, column=col_idx
                        ).alignment = wrap_alignment

        for col_idx, header in enumerate(main_headers, 1):
            if header.lower() in wrap_columns:
                for row_idx in range(1, summary_ws.max_row + 1):
                    summary_ws.cell(
                        row=row_idx, column=col_idx
                    ).alignment = wrap_alignment

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        filename = f"{self.export_config.get('filename', 'export')}_multi_sheet.xlsx"
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._sync_task_nodes(serializer.instance)

    @action(detail=True, name="Get write data")
    def object(self, request, pk):
        serializer_class = self.get_serializer_class(action="update")
        self._sync_task_nodes(
            self.get_object()
        )  # Synchronize task nodes when fetching a task template
        return Response(serializer_class(super().get_object()).data)

    @action(detail=False, name="Get all task template assigned_to actors")
    def assigned_to(self, request):
        return Response(self._viewable_actors(assigned_task_templates__isnull=False))

    REVIEW_GRANULARITIES = ("monthly", "weekly", "quarterly", "semiannual")
    # Width in months of the month-aligned review buckets.
    _BUCKET_MONTH_SPAN = MappingProxyType(
        {"monthly": 1, "quarterly": 3, "semiannual": 6}
    )

    @staticmethod
    def _generate_buckets(start_date, end_date, granularity):
        """Generate time buckets for the given date range and granularity.

        Returns a list of dicts with key, label, start, end for each bucket.
        """
        buckets = []
        if granularity == "weekly":
            # Start from Monday of the week containing start_date
            current = start_date - timedelta(days=start_date.weekday())
            spans_multiple_years = start_date.year != end_date.year
            while current <= end_date:
                week_end = current + timedelta(days=6)
                iso_year, iso_week, _ = current.isocalendar()
                key = f"{iso_year}-W{iso_week:02d}"
                label = (
                    f"W{iso_week:02d} '{iso_year % 100}"
                    if spans_multiple_years
                    else f"W{iso_week:02d}"
                )
                # Clamp bucket boundaries to the requested date range
                bucket_start = max(current, start_date)
                bucket_end = min(week_end, end_date)
                buckets.append(
                    {
                        "key": key,
                        "label": label,
                        "start": bucket_start.isoformat(),
                        "end": bucket_end.isoformat(),
                    }
                )
                current += timedelta(weeks=1)
        else:
            # Month-aligned buckets: one, three or six months wide.
            span = TaskTemplateViewSet._BUCKET_MONTH_SPAN[granularity]
            first_month = start_date.month - (start_date.month - 1) % span
            current = date(start_date.year, first_month, 1)
            while current <= end_date:
                following = current + rd.relativedelta(months=span)
                key = TaskTemplateViewSet._assign_node_to_bucket_key(
                    current, granularity
                )
                buckets.append(
                    {
                        "key": key,
                        "label": key,
                        "start": current.isoformat(),
                        "end": min(following - timedelta(days=1), end_date).isoformat(),
                    }
                )
                current = following
        return buckets

    @staticmethod
    def _aggregate_status(nodes):
        """Aggregate status from a list of task nodes.

        Returns (status_string, list_of_node_ids).
        Cancelled nodes are handled: if all cancelled -> "cancelled",
        otherwise cancelled nodes are excluded from aggregation.
        """
        if not nodes:
            return None, []

        node_ids = [str(n.id) for n in nodes]
        statuses = [n.status for n in nodes]

        # If all cancelled
        if all(s == "cancelled" for s in statuses):
            return "cancelled", node_ids

        # Filter out cancelled for aggregation
        active_statuses = [s for s in statuses if s != "cancelled"]
        if not active_statuses:
            return "cancelled", node_ids

        if all(s == "completed" for s in active_statuses):
            return "completed", node_ids
        elif "in_progress" in active_statuses or "completed" in active_statuses:
            return "in_progress", node_ids
        elif "pending" in active_statuses:
            return "pending", node_ids
        else:
            return active_statuses[0], node_ids

    @staticmethod
    def _assign_node_to_bucket_key(node_date, granularity):
        """Return the bucket key for a given date."""
        if granularity == "weekly":
            iso_year, iso_week, _ = node_date.isocalendar()
            return f"{iso_year}-W{iso_week:02d}"
        if granularity == "quarterly":
            return f"{node_date.year}-Q{(node_date.month - 1) // 3 + 1}"
        if granularity == "semiannual":
            return f"{node_date.year}-H{(node_date.month - 1) // 6 + 1}"
        return f"{node_date.year}-{node_date.month:02d}"

    @action(detail=False, name="Yearly tasks review")
    def yearly_review(self, request):
        """Get recurrent task templates grouped by folder for yearly review."""
        current_year = timezone.now().year

        try:
            start_month = int(request.query_params.get("start_month", 1))
            start_year = int(request.query_params.get("start_year", current_year))
            end_month = int(request.query_params.get("end_month", 12))
            end_year = int(request.query_params.get("end_year", current_year))
        except ValueError:
            start_month, start_year = 1, current_year
            end_month, end_year = 12, current_year

        granularity = request.query_params.get("granularity", "monthly")
        if granularity not in self.REVIEW_GRANULARITIES:
            granularity = "monthly"

        # Validate month values
        start_month = max(1, min(12, start_month))
        end_month = max(1, min(12, end_month))

        year_start = date(start_year, start_month, 1)
        if end_month == 12:
            year_end = date(end_year, 12, 31)
        else:
            year_end = date(end_year, end_month + 1, 1) - timedelta(days=1)

        # Quarters and semesters are shown whole, so widen the range to their bounds.
        span = self._BUCKET_MONTH_SPAN.get(granularity, 1)
        if span > 1:
            year_start = date(
                year_start.year, year_start.month - (year_start.month - 1) % span, 1
            )
            last_month = year_end.month + (-year_end.month) % span
            year_end = date(year_end.year, last_month, 1) + rd.relativedelta(
                months=1, days=-1
            )

        # Cap weekly view to 1 year
        if granularity == "weekly":
            max_end = year_start + timedelta(days=365)
            if year_end > max_end:
                year_end = max_end

        # Generate bucket metadata
        buckets = self._generate_buckets(year_start, year_end, granularity)
        bucket_keys = [b["key"] for b in buckets]

        # Build queryset with filters
        folder_filter = request.query_params.get("folder")
        assigned_to_filter = request.query_params.get("assigned_to")
        applied_controls_filter = request.query_params.get("applied_controls")
        # Several statuses may be asked for: a task is kept when any of its
        # buckets matches any of them.
        status_filters = {
            value for value in request.query_params.getlist("status") if value
        }
        include_subfolders = (
            request.query_params.get("include_subfolders", "").lower() == "true"
        )

        queryset = self.get_queryset().filter(
            is_recurrent=True,
            enabled=True,
        )

        if folder_filter and include_subfolders:
            # Opt-in: the folder and everything below it.
            folder = Folder.objects.filter(id=folder_filter).first()
            queryset = (
                queryset.filter(folder__in=folder.get_sub_folders(include_self=True))
                if folder
                else queryset.none()
            )
        elif folder_filter:
            queryset = queryset.filter(folder_id=folder_filter)
        if assigned_to_filter:
            queryset = queryset.filter(assigned_to__id=assigned_to_filter)
        if applied_controls_filter:
            queryset = queryset.filter(
                applied_controls__id=applied_controls_filter
            ).distinct()

        # Prefetch task nodes for the date range (fixes N+1)
        filtered_nodes_qs = TaskNode.objects.filter(
            due_date__gte=year_start, due_date__lte=year_end
        ).order_by("due_date")

        today = timezone.localdate()

        # Open occurrences late today but outside the displayed range, before or
        # after it: still late, whatever the range shows.
        late_outside_period = TaskNode.objects.filter(
            Q(due_date__lt=year_start) | Q(due_date__gt=year_end),
            task_template=OuterRef("pk"),
            status__in=TaskNode.OPEN_STATUSES,
            due_date__lt=today,
        )

        # get_queryset already joins folder and the serializer's related columns.
        task_templates = list(
            queryset.annotate(
                late_outside_period=Exists(late_outside_period)
            ).prefetch_related(
                Prefetch(
                    "tasknode_set",
                    queryset=filtered_nodes_qs,
                    to_attr="filtered_nodes",
                ),
            )
        )
        templates_data = self._mask_related_objects(
            TaskTemplateReadSerializer(task_templates, many=True)
        )

        # Group by folder
        folders_dict = {}
        for template, template_data in zip(task_templates, templates_data):
            tpl_folder_id = str(template.folder.id)
            tpl_folder_name = str(template.folder)

            template_data["schedule"] = template.schedule

            # Group prefetched nodes by bucket
            nodes_by_bucket = defaultdict(list)
            for node in template.filtered_nodes:
                if node.due_date:
                    key = self._assign_node_to_bucket_key(node.due_date, granularity)
                    nodes_by_bucket[key].append(node)

            # Build bucket_status for each bucket
            bucket_status = {}
            has_any_matching_status = (
                template.late_outside_period and "overdue" in status_filters
            )
            for key in bucket_keys:
                bucket_nodes = nodes_by_bucket.get(key, [])
                status, node_ids = self._aggregate_status(bucket_nodes)
                # An open occurrence past its due date makes the whole bucket late.
                # The oldest one is named, so the cell can lead to it rather than
                # to an earlier occurrence of the bucket that is already closed.
                overdue_node_id = next(
                    (
                        str(node.id)
                        for node in bucket_nodes
                        if node.status in TaskNode.OPEN_STATUSES
                        and node.due_date < today
                    ),
                    None,
                )
                overdue = overdue_node_id is not None
                bucket_status[key] = {
                    "status": status,
                    "node_ids": node_ids,
                    "overdue": overdue,
                    "overdue_node_id": overdue_node_id,
                }
                matches = (overdue and "overdue" in status_filters) or (
                    bool(status) and (not status_filters or status in status_filters)
                )
                if matches:
                    has_any_matching_status = True

            # Post-aggregation status filter: skip templates with no matching buckets
            if status_filters and not has_any_matching_status:
                continue

            template_data["bucket_status"] = bucket_status
            template_data["late_outside_period"] = template.late_outside_period

            if tpl_folder_id not in folders_dict:
                folders_dict[tpl_folder_id] = {
                    "folder_id": tpl_folder_id,
                    "folder_name": tpl_folder_name,
                    "tasks": [],
                }
            folders_dict[tpl_folder_id]["tasks"].append(template_data)

        result = list(folders_dict.values())
        result.sort(key=lambda x: x["folder_name"])

        return Response(
            {
                "folders": result,
                "granularity": granularity,
                "buckets": buckets,
                "start_month": start_month,
                "start_year": start_year,
                "end_month": end_month,
                "end_year": end_year,
                # The day the overdue flags were worked out for.
                "today": today.isoformat(),
            }
        )

    @action(detail=False, name="Task templates per status")
    def per_status(self, request):
        data = task_template_per_status(request.user)
        return Response({"results": data})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Task Node status choices")
    def status(srlf, request):
        return Response(dict(TaskNode.TASK_STATUS_CHOICES))


class TaskNodeFilterSet(GenericFilterSet):
    past = df.BooleanFilter(method="filter_past")

    def filter_past(self, queryset, name, value):
        if value is True:
            return queryset.filter(due_date__lt=date.today()).order_by("due_date")
        elif value is False:
            # Undated (a one-time task without a date) is not past: listed here.
            return queryset.filter(
                Q(due_date__gte=date.today()) | Q(due_date__isnull=True)
            ).order_by("due_date")
        return queryset

    class Meta:
        model = TaskNode
        fields = {
            "folder": ["exact"],
            "status": ["exact"],
            "task_template": ["exact"],
            "due_date": ["exact", "lte", "gte", "lt", "gt", "month", "year"],
        }


class TaskNodeViewSet(BaseModelViewSet):
    model = TaskNode
    filterset_class = TaskNodeFilterSet
    search_fields = ["observation"]
    ordering = ["due_date"]
    # POST maps to add_tasknode, which no builtin role holds; this edits the node
    permission_overrides = {"remove_evidence": "change_tasknode"}

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action not in ("list", "retrieve"):
            return qs.select_related("folder", "task_template")
        return task_node_read_queryset(qs)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Task Node status choices")
    def status(srlf, request):
        return Response(dict(TaskNode.TASK_STATUS_CHOICES))

    @action(
        detail=True, name="Remove/Move evidence to expected evidence", methods=["post"]
    )
    def remove_evidence(self, request, pk):
        """Unlink an evidence from this node: like any link, that needs nothing on
        the evidence. Moving it to the task template links it there, which needs
        change on the template and view on the evidence."""
        task_node = self.get_object()
        try:
            # "false" sent as text must not read as a request to move
            to_move = serializers.BooleanField().to_internal_value(
                request.data.get("move") or False
            )
        except DRFValidationError as e:
            raise DRFValidationError({"move": e.detail})
        try:
            evidence_id = uuid.UUID(str(request.data.get("evidence_id")))
        except ValueError:
            raise DRFValidationError({"evidence_id": "Invalid evidence id."})
        evidence = task_node.evidences.filter(id=evidence_id).first()
        if evidence is None:
            raise NotFound("This evidence is not linked to the task.")
        template = task_node.task_template
        if to_move and template is None:
            raise DRFValidationError({"move": "This task has no template."})
        if to_move and not (
            RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="change_tasktemplate"),
                folder=template.folder,
            )
            and RoleAssignment.is_object_readable(request.user, Evidence, evidence.id)
        ):
            raise PermissionDenied(
                "You do not have permission to link this evidence to the task template."
            )
        with transaction.atomic():
            task_node.evidences.remove(evidence)
            if to_move:
                template.evidences.add(evidence)
        return Response(status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        instance: TaskNode = serializer.save()
        instance.save()
        return super().perform_create(serializer)


class TaskNodeEvidenceList(MaskedListMixin, generics.ListAPIView):
    serializer_class = EvidenceReadSerializer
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
        context.update({"pk": self.kwargs["pk"]})
        return context

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        task_node_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            TaskNode,
            task_node_id,
        ):
            raise PermissionDenied()

        task_node = TaskNode.objects.get(id=task_node_id)

        # Get task node's template
        task_template = task_node.task_template

        # Get visible evidences to filter result
        viewable_evidences = RoleAssignment.get_viewable_object_ids(
            self.request.user, Evidence
        )

        return Evidence.objects.filter(
            id__in=task_template.evidences.filter(
                id__in=viewable_evidences
            ).values_list("id", flat=True)
        )


class TerminologyViewSet(BaseModelViewSet):
    model = Terminology
    filterset_fields = ["field_path", "folder", "is_visible", "builtin"]
    search_fields = ["name", "description"]
    ordering = ["field_path", "order", "name"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get class name choices")
    def field_path(self, request):
        return Response(dict(Terminology.FieldPath.choices))

    @action(detail=False, name="Terminologies per field path")
    def summary(self, request):
        """Every field path with its value count and colours, in rank order."""
        rows = {value: [] for value in Terminology.FieldPath.values}
        for field_path, hexcolor, is_visible in (
            self.get_queryset()
            .order_by("field_path", "order", "name")
            .values_list("field_path", "hexcolor", "is_visible")
        ):
            rows.setdefault(field_path, []).append((hexcolor, is_visible))
        labels = dict(Terminology.FieldPath.choices)
        return Response(
            [
                {
                    "field_path": field_path,
                    "label": labels.get(field_path, field_path),
                    "count": len(values),
                    "visible_count": sum(1 for _, visible in values if visible),
                    "colors": [color for color, visible in values if visible],
                }
                for field_path, values in rows.items()
            ]
        )

    @action(detail=False, methods=["post"], name="Reorder terminologies")
    def reorder(self, request):
        """Takes every id of one field path, first first, and renumbers their
        order. Partial lists are refused."""
        perm = Permission.objects.get(codename="change_terminology")
        if not RoleAssignment.is_access_allowed(
            user=request.user, perm=perm, folder=Folder.get_root_folder()
        ):
            raise PermissionDenied()
        field_path = request.data.get("field_path")
        raw_ids = request.data.get("ids")
        if field_path not in Terminology.FieldPath.values or not isinstance(
            raw_ids, list
        ):
            return Response(
                {"error": "idsMustListEveryTerminology"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ids = [str(i) for i in raw_ids]
        with transaction.atomic():
            terminologies = {
                str(t.id): t
                for t in Terminology.objects.select_for_update().filter(
                    field_path=field_path
                )
            }
            if len(ids) != len(set(ids)) or set(ids) != set(terminologies):
                return Response(
                    {"error": "idsMustListEveryTerminology"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            folder_ids = {t.folder_id for t in terminologies.values()}
            for folder in Folder.objects.filter(id__in=folder_ids):
                if not RoleAssignment.is_access_allowed(
                    user=request.user, perm=perm, folder=folder
                ):
                    raise PermissionDenied()
            for position, terminology_id in enumerate(ids, start=1):
                terminologies[terminology_id].order = position
            bulk_update_with_log(Terminology, terminologies.values(), ["order"])
        return Response(
            TerminologyReadSerializer(
                self.get_queryset().filter(field_path=field_path),
                many=True,
                context=self.get_serializer_context(),
            ).data
        )


class ObjectClassificationViewSet(BaseModelViewSet):
    model = ObjectClassification
    filterset_fields = ["folder", "is_visible", "builtin"]
    search_fields = ["name", "description", "ref_id"]
    ordering = ["name"]


class ClassificationLevelViewSet(BaseModelViewSet):
    model = ClassificationLevel
    filterset_fields = [
        "object_classification",
        "object_classification__is_visible",
        "folder",
        "is_visible",
        "builtin",
    ]
    search_fields = ["name", "description", "abbreviation"]
    ordering = ["object_classification", "rank"]


def _ra_ids_with_usable_evidence(ra_ids) -> set[str]:
    return {
        str(ra_id)
        for ra_id in EvidenceRevision.current_with_content()
        .filter(evidence__requirement_assessments__in=ra_ids)
        .values_list("evidence__requirement_assessments", flat=True)
    }


class RequirementAssignmentViewSet(BaseModelViewSet):
    """
    API endpoint that allows requirement assignments to be viewed or edited.
    Requirement assignments delegate groups of requirement assessments to specific actors.
    """

    permission_overrides = {
        "set_status": "transition_requirementassignment",
        "requirements_list": "view_requirementassignment",
    }

    model = RequirementAssignment
    filterset_fields = [
        "folder",
        "compliance_assessment",
        "actor",
        "status",
    ]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "compliance_assessment",
            )
            .prefetch_related(
                "actor",
                "requirement_assessments",
                Prefetch(
                    "events",
                    queryset=RequirementAssignmentEvent.objects.select_related(
                        "event_actor"
                    ),
                ),
            )
        )
        respondent_folders = get_respondent_scoped_folder_ids(self.request.user)
        if respondent_folders:
            user_actors = Actor.get_all_for_user(self.request.user)
            qs = qs.filter(
                ~Q(folder_id__in=respondent_folders) | Q(actor__in=user_actors)
            ).distinct()
        return qs

    EDITABLE_STATUSES = ("draft",)  # Keep the tuple type

    def update(self, request, *args, **kwargs):
        assignment = self.get_object()
        if assignment.status not in self.EDITABLE_STATUSES:
            return Response(
                {"error": f"Cannot edit assignment in '{assignment.status}' status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        assignment = self.get_object()
        if assignment.status not in self.EDITABLE_STATUSES:
            return Response(
                {"error": f"Cannot edit assignment in '{assignment.status}' status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        assignment = self.get_object()
        if assignment.status not in self.EDITABLE_STATUSES:
            return Response(
                {"error": f"Cannot delete assignment in '{assignment.status}' status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().destroy(request, *args, **kwargs)

    def perform_update(self, serializer):
        # Override batch_action, which calls perform_update directly
        # rather than going through update()/partial_update() above.
        if serializer.instance.status not in self.EDITABLE_STATUSES:
            raise PermissionDenied(
                f"Cannot edit assignment in '{serializer.instance.status}' status."
            )
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        # Override batch_action, which calls perform_destroy directly
        # rather than going through destroy() above.
        if instance.status not in self.EDITABLE_STATUSES:
            raise PermissionDenied(
                f"Cannot delete assignment in '{instance.status}' status."
            )
        super().perform_destroy(instance)

    # Valid transitions: (from_status, to_status) → config
    # reviewer_only: respondents are forbidden
    # actor_only: only assigned actors can perform this transition
    # check_evidence: every visible requirement flagged `evidence_required` must
    #                 carry an evidence holding a file or a link
    # observation: "clear" removes it, "optional" keeps if provided, "required" must be provided
    TRANSITIONS = {
        ("draft", "in_progress"): {"reviewer_only": True},
        ("in_progress", "submitted"): {
            "actor_only": True,
            "observation": "clear",
            "check_evidence": True,
        },
        ("changes_requested", "submitted"): {
            "actor_only": True,
            "observation": "clear",
            "check_evidence": True,
        },
        ("submitted", "closed"): {
            "reviewer_only": True,
            "observation": "optional",
        },
        ("submitted", "changes_requested"): {
            "reviewer_only": True,
            "observation": "required",
        },
        ("closed", "submitted"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("submitted", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("changes_requested", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("closed", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("in_progress", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
    }

    @action(detail=True, methods=["post"], url_path="set_status")
    def set_status(self, request, pk=None):
        """Transition assignment to a new status.

        Accepts {"status": "<target_status>", "reviewer_observation": "..."}.
        Valid transitions and their constraints are defined in TRANSITIONS.
        """
        assignment = self.get_object()
        target = request.data.get("status")
        if not target:
            return Response(
                {"error": "Missing 'status' field."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        key = (assignment.status, target)
        config = self.TRANSITIONS.get(key)
        if config is None:
            return Response(
                {
                    "error": f"Invalid transition from '{assignment.status}' to '{target}'."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Reviewer-only check: respondents are forbidden
        if config.get("reviewer_only"):
            respondent_folders = get_respondent_scoped_folder_ids(request.user)
            if (
                respondent_folders
                and assignment.compliance_assessment.folder_id in respondent_folders
            ):
                return Response(
                    {"error": "Auditee users cannot perform this action."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Actor-only check: user must be an assigned actor
        if config.get("actor_only"):
            user_actors = Actor.get_all_for_user(request.user)
            if not assignment.actor.filter(id__in=[a.id for a in user_actors]).exists():
                return Response(
                    {"error": "You are not assigned to this assignment."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if config.get("check_evidence"):
            missing_evidence = self._requirements_missing_evidence(assignment)
            if missing_evidence:
                return Response(
                    {
                        "error": "evidenceRequired",
                        "missing_evidence": missing_evidence,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Handle reviewer_observation (stored as event_notes)
        obs_rule = config.get("observation")
        observation = request.data.get("reviewer_observation")
        if obs_rule == "required" and not observation:
            return Response(
                {"error": "Reviewer observation is required for this transition."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            assignment.status = target
            assignment.save(update_fields=["status"])
            self._advance_review_states(assignment, key)
            RequirementAssignmentEvent.objects.create(
                assignment=assignment,
                event_type=target,
                event_actor=request.user,
                event_notes=observation
                if obs_rule in ("required", "optional")
                else None,
                folder=assignment.folder,
            )

        # Send notification
        try:
            self._send_transition_notification(assignment, key, observation or "")
        except Exception:
            logger.error(
                "Failed to send assignment notification",
                assignment_id=str(assignment.id),
                transition=f"{key[0]} -> {key[1]}",
                exc_info=True,
            )

        return Response({"status": target})

    @staticmethod
    def _requirements_missing_evidence(assignment):
        """Visible assigned requirements that ask for an evidence and hold none.

        An evidence with no file and no link is an empty shell, so it does not
        satisfy the obligation.
        """
        flagged = [
            ra
            for ra in assignment.get_visible_requirement_assessments(lightweight=True)
            if ra.requirement.assessable and ra.requirement.evidence_required
        ]
        if not flagged:
            return []
        with_evidence = _ra_ids_with_usable_evidence([ra.id for ra in flagged])
        return [
            {
                "id": str(ra.id),
                "urn": ra.requirement.urn,
                "ref_id": ra.requirement.ref_id,
                "name": ra.requirement.safe_display_str,
            }
            for ra in flagged
            if str(ra.id) not in with_evidence
        ]

    @action(detail=True, methods=["get"])
    def requirements_list(self, request, pk=None):
        """Returns the scoped requirements list for this assignment.

        Authorization is enforced by get_queryset() which filters
        auditee-only users to their own assignments.
        """
        assignment = self.get_object()
        compliance_assessment = assignment.compliance_assessment

        # Determine viewer role: respondent if user is an assigned actor, auditor otherwise
        user_actors = Actor.get_all_for_user(request.user)
        is_assigned_actor = assignment.actor.filter(
            id__in=[a.id for a in user_actors]
        ).exists()
        viewer_role = "respondent" if is_assigned_actor else "auditor"

        from core.cel_service import build_cel_context

        _ctx, hidden_urns = build_cel_context(compliance_assessment)
        requirement_assessments_objects = (
            assignment.get_visible_requirement_assessments(hidden_urns=hidden_urns)
        )

        requirements_objects = list(
            RequirementNode.objects.filter(framework=compliance_assessment.framework)
            .select_related("framework")
            .prefetch_related(
                "reference_controls", "threats", "questions", "questions__choices"
            )
            .order_by(F("order_id").asc(nulls_last=True))
        )

        # Also filter the requirements tree to exclude hidden nodes
        if hidden_urns:
            requirements_objects = [
                n for n in requirements_objects if n.urn not in hidden_urns
            ]

        nodes_by_urn = {node.urn: node for node in requirements_objects}
        for node in requirements_objects:
            parent = nodes_by_urn.get(node.parent_urn)
            if parent:
                node._parent_requirement_obj = parent
        for ra in requirement_assessments_objects:
            req = getattr(ra, "requirement", None)
            if req:
                parent = nodes_by_urn.get(req.parent_urn)
                if parent:
                    req._parent_requirement_obj = parent

        requirement_assessments = requirement_assessments_payload(
            self, requirement_assessments_objects, viewer_role
        )
        requirements = redact_requirements(
            RequirementNodeReadSerializer(requirements_objects, many=True).data,
            compliance_assessment,
            viewer_role,
        )

        # Compute per-RA question counts for question-based progress
        question_counts = {}
        total_visible_questions = 0
        total_answered_questions = 0
        for ra in requirement_assessments_objects:
            visible, answered = ra.get_visible_questions_counts()
            question_counts[str(ra.id)] = {
                "visible_questions": visible,
                "answered_questions": answered,
            }
            total_visible_questions += visible
            total_answered_questions += answered

        # Same verdict the submission check applies, so the respondent cannot be
        # shown a satisfied requirement that submission then refuses.
        ra_ids_with_usable_evidence = _ra_ids_with_usable_evidence(
            [ra.id for ra in requirement_assessments_objects]
        )

        for ra_data in requirement_assessments:
            ra_id = str(ra_data["id"])
            if ra_id in question_counts:
                ra_data["visible_questions"] = question_counts[ra_id][
                    "visible_questions"
                ]
                ra_data["answered_questions"] = question_counts[ra_id][
                    "answered_questions"
                ]
            ra_data["has_usable_evidence"] = ra_id in ra_ids_with_usable_evidence

        return Response(
            {
                "requirements": requirements,
                "requirement_assessments": requirement_assessments,
                "total_visible_questions": total_visible_questions,
                "total_answered_questions": total_answered_questions,
                "viewer_role": viewer_role,
            },
            status=status.HTTP_200_OK,
        )

    @staticmethod
    def _advance_review_states(assignment, transition_key):
        """Carry the review flags across a transition.

        Answering a rework request makes them RESUBMITTED, closing accepts what was
        awaiting a look, and every other transition — reopening included — leaves the
        flags as they are: an accepted item records a verdict that was given.
        """
        from core.models import RequirementAssessment

        ReviewState = RequirementAssessment.ReviewState
        moves = {
            ("changes_requested", "submitted"): (
                ReviewState.CHANGES_REQUESTED,
                ReviewState.RESUBMITTED,
            ),
            ("submitted", "closed"): (ReviewState.RESUBMITTED, ReviewState.ACCEPTED),
        }
        move = moves.get(transition_key)
        if move is None:
            return
        source, target_state = move
        assignment.requirement_assessments.filter(review_state=source).update(
            review_state=target_state
        )

    @staticmethod
    def _send_transition_notification(assignment, transition_key, observation=""):
        from_status, to_status = transition_key
        if to_status == "in_progress":
            from core.tasks import send_assignment_activated_notification

            send_assignment_activated_notification(assignment.id)
        elif to_status == "submitted" and from_status in (
            "in_progress",
            "changes_requested",
        ):
            from core.tasks import send_assignment_submitted_notification

            send_assignment_submitted_notification(assignment.id)
        elif to_status in ("closed", "changes_requested") or (
            to_status == "submitted" and from_status == "closed"
        ):
            from core.tasks import send_assignment_reviewed_notification

            decision = "reopened" if from_status == "closed" else to_status
            send_assignment_reviewed_notification(assignment.id, decision, observation)
        elif to_status == "draft" and from_status in (
            "in_progress",
            "changes_requested",
        ):
            from core.tasks import send_assignment_reopened_notification

            send_assignment_reopened_notification(assignment.id, observation)
