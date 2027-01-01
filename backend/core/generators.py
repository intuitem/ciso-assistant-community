import base64
import io
import json
from collections import Counter
from collections.abc import Callable, Iterable
import multiprocessing
import resource
import traceback
from collections import OrderedDict, defaultdict
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from math import ceil
from multiprocessing.connection import Connection
from pathlib import Path
from typing import ClassVar
from uuid import UUID

import jinja2.filters
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from django.db.models import Prefetch, prefetch_related_objects
from django.utils import translation
from django.utils.safestring import SafeString
from django.utils.timezone import now
from docx.shared import Cm
from docxtpl import DocxTemplate, InlineImage
from jinja2.exceptions import TemplateError
from jinja2.runtime import (
    BlockReference,
    LoopContext,
    Macro,
    TemplateReference,
)
from jinja2.sandbox import ImmutableSandboxedEnvironment
from jinja2.utils import Cycler, Joiner, Namespace
from global_settings.models import GlobalSettings
from library.helpers import get_referential_translation
from markupsafe import Markup

from .framework_report import visible_layers
from .utils import format_report_timestamp, is_field_visible_to

from .models import (
    Actor,
    AppliedControl,
    Commitment,
    ComplianceAssessment,
    RequirementAssessment,
    RequirementAssignment,
    RequirementNode,
    TaskTemplate,
    round_score,
)

matplotlib.use("Agg")


def plot_horizontal_bar(data, colors=None, title=None):
    """
    Create a horizontal bar chart from the input data

    Args:
        data (list): List of dictionaries with 'category' and 'value' keys
        colors (list, optional): Custom color palette
        title (str, optional): Chart title

    Returns:
        io.BytesIO: Buffer containing the horizontal bar chart image
    """
    plt.close("all")

    categories = [item["category"] for item in data]
    values = [item["value"] for item in data]

    default_colors = [
        "#2196F3",  # Blue
        "#4CAF50",  # Green
        "#FFC107",  # Amber
        "#F44336",  # Red
        "#9C27B0",  # Purple
    ]

    plt.figure(figsize=(10, 6))
    plot_colors = colors if colors is not None else default_colors[: len(categories)]
    plt.barh(categories, values, color=plot_colors)
    for i, v in enumerate(values):
        plt.text(v, i, f" {v}", va="center")

    if title:
        plt.title(title)

    plt.tight_layout()

    chart_buffer = io.BytesIO()
    plt.savefig(chart_buffer, format="png", dpi=300)
    chart_buffer.seek(0)
    plt.close()

    return chart_buffer


def plot_donut(data, colors=None):
    """
    Create a donut chart from the input data

    Args:
        data (list): List of dictionaries with 'category' and 'value' keys

    Returns:
        io.BytesIO: Buffer containing the donut chart image
    """
    plt.close("all")

    plt.figure(figsize=(10, 6))

    values = [item["value"] for item in data]
    labels = [item["category"] for item in data]

    default_colors = [
        "#4CAF50",  # Green for Compliant
        "#FFC107",  # Amber for Partially Compliant
        "#F44336",  # Red for Non-Compliant
        "#9C27B0",  # Purple for Not Applicable
        "#2196F3",  # Blue for Not Assessed
    ]

    if sum(values) == 0:
        values = [1]
        labels = ["Not assessed"]
        plot_colors = ["#2196F3"]
    else:
        plot_colors = colors if colors is not None else default_colors[: len(values)]
    plt.pie(
        values,
        labels=labels,
        colors=plot_colors,
        autopct="%1.f%%",  # Show percentage
        startangle=90,
        pctdistance=0.85,  # Distance of percentage from the center
        wedgeprops={"edgecolor": "white", "linewidth": 1},
    )

    center_circle = plt.Circle((0, 0), 0.60, fc="white", ec="white")
    fig = plt.gcf()
    fig.gca().add_artist(center_circle)

    plt.axis("equal")  # Equal aspect ratio ensures that pie is drawn as a circle
    plt.tight_layout()

    chart_buffer = io.BytesIO()
    plt.savefig(chart_buffer, format="png", dpi=300)
    chart_buffer.seek(0)
    plt.close()

    return chart_buffer


def plot_completion_bar(data, colors=None, title=None):
    """
    Create a vertical bar chart showing completion percentage per category

    Args:
        data (list): List of dictionaries with 'category' and 'value' keys
        colors (list, optional): Custom color palette
        title (str, optional): Chart title

    Returns:
        io.BytesIO: Buffer containing the bar chart image
    """
    plt.close("all")

    categories = [item["category"] for item in data]
    values = [item["value"] for item in data]

    default_colors = [
        "#2196F3",  # Blue
        "#4CAF50",  # Green
        "#FFC107",  # Amber
        "#F44336",  # Red
        "#9C27B0",  # Purple
    ]

    plt.figure(figsize=(12, 6))
    ax = plt.gca()

    plot_colors = colors if colors is not None else default_colors[: len(categories)]
    bars = plt.bar(categories, values, color=plot_colors)

    # Add value labels on top of each bar
    for bar in bars:
        height = bar.get_height()
        plt.text(
            bar.get_x() + bar.get_width() / 2,
            height,
            f"{int(height)}%",
            ha="center",
            va="bottom",
        )

    # Customize the chart
    plt.ylim(0, 100)  # Set y-axis from 0 to 100 for percentages
    plt.ylabel("Completion (%)")

    # Rotate x-axis labels for better readability if needed
    plt.xticks(rotation=45, ha="right")

    if title:
        plt.title(title)

    plt.tight_layout()

    # Save to buffer
    chart_buffer = io.BytesIO()
    plt.savefig(chart_buffer, format="png", dpi=300, bbox_inches="tight")
    chart_buffer.seek(0)
    plt.close()

    return chart_buffer


def plot_category_radar(category_scores, max_score=100, colors=None, title=None):
    """
    Create a radar/spider chart showing scores per category

    Args:
        category_scores (dict): Dictionary containing category scores from aggregate_category_scores()
        max_score (float): Maximum possible score value (default: 100)
        colors (list, optional): Custom color palette
        title (str, optional): Chart title

    Returns:
        io.BytesIO: Buffer containing the radar chart image
    """
    plt.close("all")

    # Extract data
    categories = [data["name"] for data in category_scores.values()]
    scores = [data["average_score"] for data in category_scores.values()]

    # Number of categories
    N = len(categories)

    default_colors = [
        "#2196F3",  # Blue
        "#4CAF50",  # Green
        "#FFC107",  # Amber
        "#F44336",  # Red
        "#9C27B0",  # Purple
    ]

    # Compute angle for each axis
    angles = [n / float(N) * 2 * np.pi for n in range(N)]

    # Close the plot by appending the first value and angle
    values = scores + scores[:1]
    angles = angles + [angles[0]]

    # Create the plot
    plt.figure(figsize=(12, 12))
    ax = plt.subplot(111, polar=True)

    plot_colors = colors if colors is not None else default_colors[: len(categories)]

    # Plot the scores
    ax.plot(angles, values, "o-", linewidth=2, color=plot_colors[0])
    ax.fill(angles, values, alpha=0.25, color=plot_colors[0])

    # Fix axis to go in the right order and start at 12 o'clock
    ax.set_theta_offset(np.pi / 2)
    ax.set_theta_direction(-1)

    # Draw axis lines for each angle and label
    plt.xticks(angles[:-1], categories)

    # Set y-axis limits based on provided max_score with 10% padding
    ax.set_ylim(0, max_score * 1.1)

    if title:
        plt.title(title)

    plt.tight_layout()

    # Save to buffer
    chart_buffer = io.BytesIO()
    plt.savefig(chart_buffer, format="png", dpi=300, bbox_inches="tight")
    chart_buffer.seek(0)
    plt.close()

    return chart_buffer


def plot_spider_chart(data, colors=None, title=None):
    """
    Create a spider/radar chart from the input data

    Args:
        data (list): List of dictionaries with 'category' and 'value' keys
        colors (list, optional): Custom color palette
        title (str, optional): Chart title

    Returns:
        io.BytesIO: Buffer containing the spider chart image
    """
    plt.close("all")

    categories = [item["category"] for item in data]
    values = [item["value"] for item in data]

    N = len(categories)

    default_colors = [
        "#2196F3",  # Blue
        "#4CAF50",  # Green
        "#FFC107",  # Amber
        "#F44336",  # Red
        "#9C27B0",  # Purple
    ]

    # Compute angle for each axis
    angles = [n / float(N) * 2 * np.pi for n in range(N)]

    # Close the plot by appending the first value and angle
    values += values[:1]
    angles += angles[:1]

    # Create the plot
    plt.figure(figsize=(12, 12))
    ax = plt.subplot(111, polar=True)

    plot_colors = colors if colors is not None else default_colors[: len(categories)]

    ax.plot(angles, values, "o-", linewidth=2, color=plot_colors[0])
    ax.fill(angles, values, alpha=0.25, color=plot_colors[0])

    # Fix axis to go in the right order and start at 12 o'clock
    ax.set_theta_offset(np.pi / 2)
    ax.set_theta_direction(-1)

    # Draw axis lines for each angle and label
    plt.xticks(angles[:-1], categories)

    # Set y-axis limits (optional, adjust as needed)
    ax.set_ylim(0, max(values) * 1.1)

    plt.tight_layout()
    chart_buffer = io.BytesIO()
    plt.savefig(chart_buffer, format="png", dpi=300, bbox_inches="tight")
    chart_buffer.seek(0)
    plt.close()

    return chart_buffer


def calculate_depths(framework):
    depth_map = dict()
    req_nodes = RequirementNode.objects.filter(framework=framework)
    # pass 1 for top levels
    for rn in req_nodes:
        depth_map[rn.urn] = 1 if rn.parent_urn is None else None
    # pass 2+ for children levels
    changed = True
    while changed:
        changed = False
        for rn in req_nodes:
            if (
                depth_map[rn.urn] is None
                and rn.parent_urn in depth_map
                and depth_map[rn.parent_urn] is not None
            ):
                depth_map[rn.urn] = depth_map[rn.parent_urn] + 1
                changed = True
    return depth_map


def answer_rows(ra, missing="-"):
    """Questions and the respondent's answers, resolved the way the zip index does.
    An unanswered question gets `missing`.

    A choice renders as its label, and a file question as the names of its files:
    prefetch `answers__attachments` when calling this on several assessments.
    """
    from core.models import Question
    from core.utils import build_answers_dict, visible_questions

    given = ra.answers.all()
    answers = build_answers_dict(given)
    # Apart from `answers`: visibility is decided on the stored values, as in the
    # first sheet of the Excel export.
    filenames = {
        answer.question.urn: [
            attachment.filename for attachment in answer.attachments.all()
        ]
        for answer in given
        if answer.question.type == Question.Type.FILE
    }
    # `visible_questions` drops questions hidden by an unsatisfied `depends_on`,
    # so a conditional question that does not apply is not listed as unanswered.
    questions = visible_questions(ra.requirement.get_questions_translated, answers)
    if not questions:
        return []

    def resolve(question, value):
        if value is None or value == "":
            return None
        if isinstance(value, list):
            resolved = [resolve(question, item) for item in value]
            return ", ".join(item for item in resolved if item) or None
        # Only a choice question refers to its choices: elsewhere, a text that
        # starts with "urn:" is the answer itself.
        if question.get("type") not in (
            Question.Type.UNIQUE_CHOICE,
            Question.Type.MULTIPLE_CHOICE,
        ) or not str(value).startswith("urn:"):
            return str(value)
        for choice in question.get("choices", []):
            if choice["urn"] == value:
                return choice["value"]
        return None

    rows = []
    for urn, question in questions.items():
        rows.append(
            {
                "type": question.get("type"),
                "question": question.get("text", "-"),
                "answer": resolve(question, filenames.get(urn, answers.get(urn)))
                or missing,
            }
        )
    return rows


# Status ordering and fills for the action plan, keyed on the raw enum so the
# colour never depends on a localised label (house style, §9b).
_ACTION_PLAN_STATUS_FILLS = {
    "to_do": "#fff8f0",
    "in_progress": "#e8e4f0",
    "on_hold": "#fdf3d3",
    "active": "#e3f4f2",
    "degraded": "#fde8e8",
    "deprecated": "#ffe8d6",
    "--": "#f1f5f9",
}


def _all_readable(obj) -> bool:
    return True


def questionnaire_submissions(
    audit: ComplianceAssessment,
    assessments: Iterable[RequirementAssessment],
    tz: tzinfo,
) -> list[dict[str, str]]:
    """Return the assignments of `audit` covering any of `assessments`, each with its
    respondents, its status and, while submitted or closed, the time of its last
    submission in `tz` (`-` otherwise).

    Scoped by `assessments` so a respondent's export lists their own assignment only.
    """
    in_scope = {ra.id for ra in assessments}
    submissions = []
    for assignment in audit.requirement_assignments.prefetch_related(
        Prefetch(
            "actor", queryset=Actor.objects.select_related("user", "team", "entity")
        ),
        "requirement_assessments",
        "events",
    ):
        if in_scope.isdisjoint(
            ra.id for ra in assignment.requirement_assessments.all()
        ):
            continue
        submitted_at = None
        if assignment.status in (
            RequirementAssignment.Status.SUBMITTED,
            RequirementAssignment.Status.CLOSED,
        ):
            submitted_at = max(
                (
                    event.created_at
                    for event in assignment.events.all()
                    if event.event_type == RequirementAssignment.Status.SUBMITTED
                ),
                default=None,
            )
        submissions.append(
            {
                "respondents": ", ".join(
                    str(actor) for actor in assignment.actor.all()
                ),
                "status_key": assignment.status,
                "submitted_at": format_report_timestamp(submitted_at, tz),
            }
        )
    return submissions


def _report_time_context(tz: tzinfo) -> dict[str, str]:
    """Return the report's `date`, `generated_at` and `timezone`, in `tz`."""
    moment = now()
    return {
        "date": moment.astimezone(tz).strftime("%d/%m/%Y"),
        "generated_at": format_report_timestamp(moment, tz),
        "timezone": str(tz),
    }


def action_plan_context(
    assessment,
    controls,
    lang="en",
    linked=None,
    tz: tzinfo = timezone.utc,
    readable=_all_readable,
):
    """Payload for the action plan, grouped by status and sorted by ETA.

    `assessment` is whatever the controls hang off — a compliance assessment or a
    risk assessment; the template renders whichever subject it is given, so one
    document serves both. `linked` maps a control id to the requirement or
    scenario labels shown in the last column.

    Deliberately narrow: an A4 page cannot carry nine columns legibly, so this
    keeps what an action plan is actually read for — what, who, by when, against
    which item — and drops CSF function, effort, cost and expiry date.
    """
    linked = linked or {}
    seen = lambda objs: [o for o in objs if readable(o)]  # noqa: E731
    buckets = {key: [] for key in _ACTION_PLAN_STATUS_FILLS}

    for control in seen(controls):
        buckets.setdefault(control.status or "--", []).append(
            {
                "name": control.name or "-",
                "description": control.description or "-",
                "category_key": control.category or "",
                "owner": ", ".join(str(actor) for actor in seen(control.owner.all()))
                or "-",
                "eta": _date_str(control.eta),
                "linked": linked.get(control.id, []),
            }
        )

    groups = [
        {
            "status_key": key,
            "fill": _ACTION_PLAN_STATUS_FILLS.get(key, "#f1f5f9"),
            "controls": rows,
        }
        for key, rows in buckets.items()
        if rows
    ]

    perimeter = getattr(assessment, "perimeter", None)
    perimeter = perimeter if perimeter and readable(perimeter) else None
    framework = getattr(assessment, "framework", None)
    return {
        "subject": {
            "domain": str(assessment.folder) if assessment.folder else "-",
            "perimeter": str(perimeter.name) if perimeter else "-",
            "name": assessment.name or "-",
            "version": str(assessment.version or "-"),
            "framework": str(framework) if framework else "",
        },
        "id": str(assessment.id),
        **_report_time_context(tz),
        "groups": groups,
        "total": sum(len(g["controls"]) for g in groups),
    }


# Severity is an IntegerChoices whose labels are lowercase keys ("critical"),
# so the locale template maps them; the raw key also drives the badge colour.
_SEVERITY_ORDER = [4, 3, 2, 1, 0, -1]
_SEVERITY_KEYS = {
    4: "critical",
    3: "high",
    2: "medium",
    1: "low",
    0: "info",
    -1: "undefined",
}

_CLOSED_FINDING_STATUSES = (
    "dismissed",
    "mitigated",
    "resolved",
    "closed",
    "deprecated",
)


def findings_assessment_context(
    assessment, findings, lang="en", tz: tzinfo = timezone.utc, readable=_all_readable
):
    """Payload for the findings report.

    Findings are grouped by severity, worst first: a reader triages by severity,
    and one block per page (what the HTML template did) turns fifty findings into
    fifty pages.
    """
    seen = lambda objs: [o for o in objs if readable(o)]  # noqa: E731
    findings = seen(findings)
    # counted from the listed findings, so the summary never covers hidden ones
    severity_counts = Counter(
        _SEVERITY_KEYS.get(f.severity, "undefined") for f in findings
    )
    status_counts = Counter(f.status for f in findings)
    unresolved_important = sum(
        1
        for f in findings
        if f.severity is not None
        and f.severity >= 3
        and f.status not in ("mitigated", "resolved", "dismissed", "closed")
    )

    rows = []
    for finding in findings:
        rows.append(
            {
                "ref_id": finding.ref_id or "-",
                "name": finding.name or "-",
                "severity_key": _SEVERITY_KEYS.get(finding.severity, "undefined"),
                "status_key": finding.status or "--",
                "description": finding.description or "",
                "observation": getattr(finding, "observation", "") or "",
                "recommendation": finding.recommendation or "",
                "priority": str(finding.get_priority_display())
                if finding.priority
                else "-",
                "owners": ", ".join(str(a) for a in seen(finding.owner.all())) or "-",
                "eta": _date_str(finding.eta),
                "due_date": _date_str(finding.due_date),
                "controls": [c.name for c in seen(finding.applied_controls.all())],
                "evidences": [e.name for e in seen(finding.evidences.all())],
                "labels": [
                    str(label) for label in seen(finding.filtering_labels.all())
                ],
            }
        )

    groups = [
        {
            "severity_key": _SEVERITY_KEYS[value],
            "findings": [
                row for row in rows if row["severity_key"] == _SEVERITY_KEYS[value]
            ],
        }
        for value in _SEVERITY_ORDER
    ]
    groups = [group for group in groups if group["findings"]]

    closed = sum(
        count
        for status, count in status_counts.items()
        if status in _CLOSED_FINDING_STATUSES
    )
    total = len(findings)

    return {
        "assessment": {
            "name": assessment.name or "-",
            "ref_id": assessment.ref_id or "-",
            "description": assessment.description or "",
            "category_key": assessment.category or "--",
            "status_key": assessment.status or "",
            "folder": str(assessment.folder) if assessment.folder else "-",
            "observation": getattr(assessment, "observation", "") or "",
            "authors": ", ".join(str(a) for a in seen(assessment.authors.all())) or "-",
            "reviewers": ", ".join(str(r) for r in seen(assessment.reviewers.all()))
            or "-",
        },
        "id": str(assessment.id),
        **_report_time_context(tz),
        "metrics": {
            "total": total,
            "closed": closed,
            "open": total - closed,
            "unresolved_important": unresolved_important,
        },
        "severity_rows": [
            {
                "key": _SEVERITY_KEYS[value],
                "count": severity_counts.get(_SEVERITY_KEYS[value], 0),
            }
            for value in _SEVERITY_ORDER
        ],
        "groups": groups,
    }


def incident_context(
    incident,
    timeline_entries,
    lang="en",
    tz: tzinfo = timezone.utc,
    readable=_all_readable,
):
    """Payload for the incident report.

    The timeline is the substance: entries in chronological order, each keyed by
    its raw `entry_type` so the locale template supplies the label and the accent
    colour without depending on a translated string.
    """
    seen = lambda objs: [o for o in objs if readable(o)]  # noqa: E731
    entries = []
    for entry in seen(timeline_entries):
        entries.append(
            {
                "entry": entry.entry or "-",
                "type_key": entry.entry_type or "observation",
                "timestamp": format_report_timestamp(entry.timestamp, tz),
                "author": str(entry.author)
                if entry.author and readable(entry.author)
                else "",
                "observation": entry.observation or "",
                "evidences": [e.name for e in seen(entry.evidences.all())],
            }
        )

    counts = {}
    for entry in entries:
        counts[entry["type_key"]] = counts.get(entry["type_key"], 0) + 1

    return {
        "incident": {
            "ref_id": incident.ref_id or "",
            "name": incident.name or "-",
            "severity_key": str(incident.severity or ""),
            "status_key": incident.status or "",
            "detection_key": incident.detection or "",
            "folder": str(incident.folder) if incident.folder else "-",
            "description": incident.description or "",
            "resolution": getattr(incident, "resolution", "") or "",
            "is_bcp_activated": bool(incident.is_bcp_activated),
            "owners": ", ".join(str(o) for o in seen(incident.owners.all())) or "-",
            "qualifications": [q.name for q in seen(incident.qualifications.all())],
            "entities": [e.name for e in seen(incident.entities.all())],
            "assets": [a.name for a in seen(incident.assets.all())],
            "threats": [t.name for t in seen(incident.threats.all())],
            "reported_at": format_report_timestamp(incident.reported_at, tz),
            "occurred_at": format_report_timestamp(incident.occurred_at, tz),
            "resolved_at": format_report_timestamp(incident.resolved_at, tz),
        },
        "id": str(incident.id),
        **_report_time_context(tz),
        "counts": {
            "total": len(entries),
            "detection": counts.get("detection", 0),
            "mitigation": counts.get("mitigation", 0),
        },
        "timeline": entries,
    }


def nis2_notification_context(
    incident, breaches, lang="en", tz: tzinfo = timezone.utc, readable=_all_readable
):
    """Payload for the NIS2 notification worksheet, laid out like the CCB form.

    Empty strings are the fields the user still has to supply on the authority's
    form: the template flags them instead of hiding them. `readable(obj)` keeps
    linked objects the requester cannot view out of the PDF.
    """
    stamp = lambda v: format_report_timestamp(v, tz, empty="")  # noqa: E731
    seen = lambda objs: [o for o in objs if readable(o)]
    controls = seen(incident.applied_controls.all())
    next_stage = incident.nis2_next_stage()
    return {
        "lang": lang,
        "id": str(incident.id),
        **_report_time_context(tz),
        "incident": {
            "ref_id": incident.ref_id or "",
            "name": incident.name or "",
            "folder": str(incident.folder) if incident.folder else "",
            "owners": ", ".join(str(o) for o in seen(incident.owners.all())),
            "description": incident.description or "",
            "severity_key": str(incident.severity or ""),
            "status_key": incident.status or "",
            "malicious_intent": incident.nis2_malicious_intent or "",
            "cross_border_impact": incident.nis2_cross_border_impact or "",
            "incident_types": [q.name for q in seen(incident.qualifications.all())]
            + [t.name for t in seen(incident.threats.all())],
            "assets": [a.name for a in seen(incident.assets.all())],
            "entities": [e.name for e in seen(incident.entities.all())],
            "root_cause": incident.root_cause or "",
            "resolution": incident.resolution or "",
            "is_bcp_activated": incident.is_bcp_activated,
            "resolved": incident.status in ("resolved", "closed"),
            "occurred_at": stamp(incident.occurred_at),
            "reported_at": stamp(incident.reported_at),
            "reference": incident.nis2_reference or "",
            "significant": incident.nis2_significant,
            "detection_key": incident.detection or "",
        },
        # the CCB form asks for the chronology of all actions taken
        "timeline": [
            {"timestamp": stamp(e.timestamp), "entry": e.entry or ""}
            for e in seen(incident.timeline_entries.order_by("timestamp"))
        ],
        "actions": [{"name": c.name, "status_key": c.status or ""} for c in controls],
        "stages": [
            {
                "stage": s["stage"],
                "due": stamp(s["due"]),
                "done_at": stamp(s["done_at"]),
                "overdue": s["overdue"],
            }
            for s in incident.nis2_deadlines()
        ],
        "next_stage": next_stage["stage"] if next_stage else "",
        "breaches": [
            {
                "name": b.name,
                "discovered_on": stamp(b.discovered_on),
                "notified_on": stamp(b.authority_notified_on),
                "due": stamp(b.authority_notification_due),
            }
            for b in breaches
        ],
    }


def breach_notification_context(
    breach, lang="en", tz: tzinfo = timezone.utc, readable=_all_readable
):
    """Payload for the GDPR art. 33 worksheet, laid out like the APD/GBA form (part 1).
    `readable(obj)` keeps linked objects the requester cannot view out of the PDF."""
    stamp = lambda v: format_report_timestamp(v, tz, empty="")  # noqa: E731
    seen = lambda objs: [o for o in objs if readable(o)]
    incident = (
        breach.incident if breach.incident and readable(breach.incident) else None
    )
    processings = seen(breach.affected_processings.all())
    late = breach.authority_notification_overdue or (
        breach.authority_notified_on is not None
        and breach.authority_notification_due is not None
        and breach.authority_notified_on > breach.authority_notification_due
    )
    personal_data = seen(breach.affected_personal_data.select_related("category"))
    return {
        "lang": lang,
        "id": str(breach.id),
        **_report_time_context(tz),
        "breach": {
            "ref_id": breach.ref_id or "",
            "name": breach.name or "",
            "folder": str(breach.folder) if breach.folder else "",
            "assigned_to": ", ".join(str(a) for a in seen(breach.assigned_to.all())),
            "description": breach.description or "",
            "breach_type": breach.breach_type or "",
            "risk_level": breach.risk_level or "",
            "status": breach.status or "",
            "occurred_at": stamp(incident.occurred_at) if incident else "",
            "discovered_on": stamp(breach.discovered_on),
            "due": stamp(breach.authority_notification_due),
            "notified_on": stamp(breach.authority_notified_on),
            "notification_ref": breach.authority_notification_ref or "",
            "late": late,
            "authorities": [a.name for a in seen(breach.authorities.all())],
            "subjects_count": breach.affected_subjects_count,
            "subjects_notified_on": stamp(breach.subjects_notified_on),
            "processings": [p.name for p in processings],
            # name is optional: str() falls back to the legal basis
            "purposes": sorted(
                {str(pu) for p in processings for pu in seen(p.purposes.all())}
            ),
            "personal_data": [
                {
                    "name": str(pd),
                    "category": str(pd.category) if pd.category else "",
                    "sensitive": pd.is_sensitive,
                }
                for pd in personal_data
            ],
            "personal_data_count": breach.affected_personal_data_count,
            "consequences": breach.potential_consequences or "",
            "measures": [
                {"name": c.name, "status_key": c.status or ""}
                for c in seen(breach.remediation_measures.all())
            ],
            "observation": breach.observation or "",
            "incident": incident.name if incident else "",
            "resolved": breach.status == "privacy_closed",
            "processors": sorted(
                {
                    str(c.entity or c)
                    for p in processings
                    for c in seen(
                        p.contractors_involved.filter(
                            relationship_type__in=(
                                "privacy_data_processor",
                                "privacy_sub_processor",
                            )
                        ).select_related("entity")
                    )
                    if c.entity is None or readable(c.entity)
                }
            ),
        },
    }


def risk_assessment_context(
    assessment,
    scenarios,
    clusters,
    swap_axes=False,
    flip_vertical=False,
    lang="en",
    label_standard="ISO",
    use_risk_category_label=False,
    tz: tzinfo = timezone.utc,
    readable=_all_readable,
):
    """Payload for the risk assessment report.

    The matrix is emitted once, already oriented: the four HTML variants existed
    only to encode `swap_axes` x `flip_vertical`, which is a transform on the grid
    rather than four layouts.
    """
    seen = lambda objs: [o for o in objs if readable(o)]  # noqa: E731
    visible = seen(scenarios)
    hidden_refs = {s.ref_id for s in scenarios} - {s.ref_id for s in visible}
    scenarios = visible
    matrix = assessment.risk_matrix
    definition = matrix.parse_json_translated()
    grid = matrix.render_grid_as_colors()

    rows = [
        [
            {
                "name": str(cell.get("name", "")),
                "hexcolor": cell.get("hexcolor", "#ffffff"),
            }
            for cell in row
        ]
        for row in grid
    ]
    y_axis = [
        {"name": str(p.get("name", "")), "description": str(p.get("description", ""))}
        for p in definition.get("probability", [])
    ]
    x_axis = [
        {"name": str(i.get("name", "")), "description": str(i.get("description", ""))}
        for i in definition.get("impact", [])
    ]

    y_type, x_type = "probability", "impact"
    if swap_axes:
        y_type, x_type = x_type, y_type

    def orient(cells, y_labels, x_labels):
        if swap_axes:
            cells = [list(column) for column in zip(*cells)]
            y_labels, x_labels = x_labels, y_labels
        if not flip_vertical:
            # Rows arrive lowest-first; a matrix reads with the worst row on top.
            cells = list(reversed(cells))
            y_labels = list(reversed(y_labels))
        return cells, y_labels, x_labels

    # The inherent-risk flag reaches here as the presence of its cluster: gate the
    # matrix views and the per-scenario level on the same signal.
    include_inherent = "inherent" in clusters

    views = []
    for key in ("inherent", "current", "residual"):
        cluster = clusters.get(key)
        if cluster is None:
            continue
        cells = [
            [
                {**rows[r][c], "refs": sorted(cluster[r][c] - hidden_refs)}
                for c in range(len(rows[r]))
            ]
            for r in range(len(rows))
        ]
        oriented, y_labels, x_labels = orient(cells, y_axis, x_axis)
        views.append(
            {
                "key": key,
                "cells": oriented,
                "y_axis": y_labels,
                "x_axis": x_labels,
                "y_type": y_type,
                "x_type": x_type,
            }
        )

    def with_status(control):
        with translation.override(lang):
            return f"{control.name} ({control.get_status_display()})"

    scenario_rows = []
    for scenario in scenarios:
        row = {
            "ref_id": scenario.ref_id or "-",
            "name": scenario.name or "-",
            "description": getattr(scenario, "description", "") or "",
            "qualifications": [
                str(q) for q in seen(getattr(scenario, "qualifications", _EMPTY).all())
            ],
            "assets": [a.name for a in seen(scenario.assets.all())],
            "threats": [t.get_name_translated for t in seen(scenario.threats.all())],
            "owners": [str(o) for o in seen(scenario.owner.all())],
            "existing_controls": [
                with_status(c) for c in seen(scenario.existing_applied_controls.all())
            ],
            "controls": [with_status(c) for c in seen(scenario.applied_controls.all())],
            "treatment_key": scenario.treatment or "",
            "justification": scenario.justification or "",
            "strength_of_knowledge": str(scenario.strength_of_knowledge or "-"),
            "current": _risk_level(scenario.get_current_risk()),
            "residual": _risk_level(scenario.get_residual_risk()),
        }
        if include_inherent:
            row["inherent"] = _risk_level(scenario.get_inherent_risk())
        scenario_rows.append(row)

    return {
        "assessment": {
            "name": assessment.name or "-",
            "version": str(assessment.version or "-"),
            "perimeter": str(assessment.perimeter) if assessment.perimeter else "-",
            "folder": str(assessment.folder) if assessment.folder else "-",
            "matrix": str(matrix),
            "status_key": assessment.status or "",
            "description": assessment.description or "",
            "authors": ", ".join(str(a) for a in seen(assessment.authors.all())) or "-",
            "reviewers": ", ".join(str(r) for r in seen(assessment.reviewers.all()))
            or "-",
            "eta": _date_str(assessment.eta),
            "due_date": _date_str(assessment.due_date),
        },
        "id": str(assessment.id),
        **_report_time_context(tz),
        "include_inherent": include_inherent,
        # `risk_matrix_labels`: ISO says "Impact", EBIOS says "Severity".
        "label_standard": label_standard
        if label_standard in ("ISO", "EBIOS")
        else "ISO",
        # `use_risk_category_label` renames qualifications to risk categories.
        "use_risk_category_label": bool(use_risk_category_label),
        "scenarios": scenario_rows,
        "matrix_views": views,
        "risk_levels": [
            {
                "name": str(level.get("name", "-")),
                "hexcolor": level.get("hexcolor", "#f1f5f9"),
            }
            for level in definition.get("risk", [])
        ],
    }


class _EmptyRelation:
    @staticmethod
    def all():
        return []


_EMPTY = _EmptyRelation()


def _risk_level(level):
    if not level:
        return {"name": "-", "hexcolor": "#f1f5f9", "value": -1}
    return {
        "name": str(level.get("name", "-")),
        "value": level.get("value", -1),
        "hexcolor": level.get("hexcolor", "#f1f5f9"),
    }


def documentation_score_first():
    """The general setting that shows documentation before implementation in
    score pairs, as the CCB CyFun tools do."""
    general = GlobalSettings.objects.filter(name="general").first()
    return bool(general and general.value.get("documentation_score_first"))


def report_score_layers(audit, visible):
    """The score layers a report shows, in display order: the implementation
    score alone, or with the documentation and maturity scores when the audit
    has a documentation score and `visible` (the reader's layers) includes it.
    The pair follows `documentation_score_first`, as in the app; the maturity
    score, their average, comes last."""
    if not (audit.show_documentation_score and "documentation_score" in visible):
        return ["implementation_score"]
    pair = ["implementation_score", "documentation_score"]
    if documentation_score_first():
        pair.reverse()
    return [*pair, "maturity_score"]


def gen_audit_context(
    id,
    tree,
    lang,
    assessments=None,
    charts=True,
    tz: tzinfo = timezone.utc,
    readable=_all_readable,
    *,
    score_layers=None,
):
    """Report context of an audit.

    `score_layers` are the score layers the reader may see
    (`framework_report.visible_layers`); the auditor's when omitted. They
    decide the headline score of the category view and its radar: the maturity
    score when the documentation score is shown, the implementation score
    otherwise.
    """
    seen = lambda objs: [o for o in objs if readable(o)]  # noqa: E731

    def count_category_results(data):
        def recursive_result_count(node_data):
            # Initialize result counts for this node
            result_counts = {}

            # Check if the current node is assessable
            if node_data.get("assessable", False):
                result = node_data.get("result", "unknown")
                result_counts[result] = 1

            # Recursively process children
            for child_id, child_data in node_data.get("children", {}).items():
                child_results = recursive_result_count(child_data)

                # Merge child results into current results
                for result, count in child_results.items():
                    result_counts[result] = result_counts.get(result, 0) + count

            return result_counts

        # Dictionary to store result counts for top-level nodes
        category_result_counts = {}

        # Process only top-level nodes
        for node_id, node_data in data.items():
            if node_data.get("parent_urn") is None:
                category_result_counts[node_data["urn"]] = recursive_result_count(
                    node_data
                )

        return category_result_counts

    def aggregate_category_scores(data, audit, shown_layers, assessments):
        """
        Aggregate scores per top-level category with audit.get_scores_for, so
        each category is scored like the audit's global score, and once more
        over every category for the audit as a whole.

        Each entry carries the `shown_layers` (implementation, documentation,
        maturity score); `average_score` is its headline, the maturity score
        when shown and the implementation score otherwise.

        Only `assessments` count when given, so a respondent's totals never
        include requirements assigned to someone else.

        Returns:
            tuple: the entries keyed by category URN, and the audit-wide entry
        """
        na = RequirementAssessment.Result.NOT_APPLICABLE
        ig = set(audit.selected_implementation_groups or [])
        ca_min = audit.min_score if audit.min_score is not None else 0
        ca_max = audit.max_score if audit.max_score is not None else 100
        is_sum = (
            audit.score_calculation_method == ComplianceAssessment.CalculationMethod.SUM
        )
        headline = (
            "maturity_score"
            if "maturity_score" in shown_layers
            else "implementation_score"
        )
        pool = (
            RequirementAssessment.objects.filter(
                compliance_assessment=audit, requirement__assessable=True
            ).select_related("requirement", "compliance_assessment")
            if assessments is None
            else [ra for ra in assessments if ra.requirement.assessable]
        )
        ras_by_urn = {
            ra.requirement.urn: ra
            for ra in pool
            if not ig or ig & set(ra.requirement.implementation_groups or [])
        }

        def collect(node_data, group):
            ra = ras_by_urn.get(node_data.get("urn"))
            if ra is not None:
                group.append(ra)
            for child_data in (node_data.get("children") or {}).values():
                collect(child_data, group)
            return group

        def on_audit_scale(score, counted):
            """SUM yields a weighted total: project it onto the audit's scale
            from the span its requirements can reach (Σ min × weight to
            Σ max × weight), as the averages project their ratios."""
            if score is None or not is_sum:
                return score
            low = high = 0
            for ra in counted:
                requirement = ra.requirement
                weight = requirement.weight or 1
                low += (
                    requirement.min_score
                    if requirement.min_score is not None
                    else ca_min
                ) * weight
                high += (
                    requirement.max_score
                    if requirement.max_score is not None
                    else ca_max
                ) * weight
            if high <= low:
                return None
            return ca_min + (score - low) / (high - low) * (ca_max - ca_min)

        def scores_of(group):
            counted = []
            for ra in group:
                layers = audit.requirement_layer_scores(
                    result=ra.result,
                    is_scored=ra.is_scored,
                    score=ra.score,
                    documentation_score=ra.documentation_score,
                    min_score=ra.requirement.min_score,
                    max_score=ra.requirement.max_score,
                )
                if layers["implementation_score"] is not None:
                    counted.append((ra, layers["implementation_score"]))

            computed = audit.get_scores_for(group)
            values = {
                layer: on_audit_scale(computed[layer], [ra for ra, _ in counted])
                for layer in shown_layers
            }
            values = {
                layer: None if value is None else round_score(value)
                for layer, value in values.items()
            }
            return {
                "total_score": sum(value for _, value in counted),
                "item_count": sum(
                    1
                    for ra in group
                    if (ra.is_scored and ra.result != na)
                    or (audit.anchor_na_to_target and ra.result == na)
                ),
                "scored_count": len(counted),
                **values,
                "average_score": values[headline] or 0,
                "nothing_applicable": all(ra.result == na for ra in group),
            }

        category_scores = {}
        everything = []
        for node_data in data.values():
            # Top-level nodes only.
            group = collect(node_data, [])
            everything += group
            category_scores[node_data["urn"]] = {
                "name": node_data["node_content"].split(":")[0],
                **scores_of(group),
            }

        return category_scores, scores_of(everything)

    def _build_safe_audit_context(audit):
        return {
            "id": str(audit.id),
            "name": audit.name or "-",
            "description": audit.description or "-",
            "ref_id": audit.ref_id or "-",
            "observation": audit.observation or "",
            "version": audit.version or "",
            # Default templates still say "project"; it is the perimeter now.
            "project": audit.perimeter.name if audit.perimeter else "",
            "framework": {
                "name": audit.framework.name or "-",
                "description": audit.framework.description or "-",
                "ref_id": audit.framework.ref_id or "-",
                "min_score": audit.min_score
                if audit.min_score is not None
                else audit.framework.min_score,
                "max_score": audit.max_score
                if audit.max_score is not None
                else audit.framework.max_score,
            },
            "selected_implementation_groups": [
                str(x) for x in audit.get_selected_implementation_groups()
            ],
        }

    audit = ComplianceAssessment.objects.get(id=id)

    context = dict()

    authors = ", ".join(
        dict.fromkeys(
            email for a in seen(audit.authors.all()) for email in a.get_emails()
        )
    )
    reviewers = ", ".join(
        dict.fromkeys(
            email for r in seen(audit.reviewers.all()) for email in r.get_emails()
        )
    )

    spider_data = list()
    result_counts = count_category_results(tree)
    category_results = [
        {
            "name": content["node_content"].split(":")[0],
            "counts": result_counts[content["urn"]],
        }
        for content in tree.values()
    ]

    agg_drifts = list()

    shown_layers = report_score_layers(
        audit,
        visible_layers(audit, "auditor") if score_layers is None else score_layers,
    )
    category_scores, overall_scores = aggregate_category_scores(
        tree, audit, shown_layers, assessments
    )

    max_score = next(
        (s for s in (audit.max_score, audit.framework.max_score) if s is not None),
        100,
    )

    for key, content in tree.items():
        total = sum(result_counts[content["urn"]].values())
        ok_items = result_counts[content["urn"]].get("compliant", 0) + result_counts[
            content["urn"]
        ].get("not_applicable", 0)
        ok_perc = ceil(ok_items / total * 100) if total > 0 else 0
        not_ok_count = total - ok_items
        name = content["node_content"].split(":")[0]
        spider_data.append({"category": name, "value": ok_perc})
        agg_drifts.append({"name": name, "drift_count": not_ok_count})

    aggregated = {
        "compliant": 0,
        "non_compliant": 0,
        "not_applicable": 0,
        "not_assessed": 0,
        "partially_compliant": 0,
    }

    for node in result_counts.values():
        for status, count in node.items():
            if status in aggregated:
                aggregated[status] += count

    total = sum([v for v in aggregated.values()])
    if total == 0:
        print("Error:: No requirments found, something is wrong. aborting ..")
        # NOTICE: We aren't aborting here, lead to a division by zero in the plot_donut function
    aggregated["total"] = total

    # temporary hack since the gettext_lazy wasn't consistent
    i18n_dict = {
        "en": {
            "compliant": "Compliant",
            "partially_compliant": "Partially compliant",
            "non_compliant": "Non compliant",
            "not_applicable": "Not applicable",
            "not_assessed": "Not assessed",
            "to_do": "To do",
            "on_hold": "On hold",
            "in_progress": "In progress",
            "deprecated": "Deprecated",
            "active": "Active",
            "policy": "Policy",
            "process": "Process",
            "technical": "Technical",
            "physical": "Physical",
            "procedure": "Procedure",
            "in_review": "In review",
            "done": "Done",
            "major_nonconformity": "Major nonconformity",
            "minor_nonconformity": "Minor nonconformity",
            "observation_sensitive_point": "Observation / sensitive point",
            "opportunity_for_improvement": "Opportunity for improvement",
            "good_practice": "Good practice",
        },
        "fr": {
            "compliant": "Conformes",
            "partially_compliant": "Partiellement conformes",
            "non_compliant": "Non conformes",
            "not_applicable": "Non applicables",
            "not_assessed": "Non évalués",
            "to_do": "À faire",
            "on_hold": "En attente",
            "in_progress": "En cours",
            "deprecated": "Déprécié",
            "active": "Actif",
            "policy": "Politique",
            "process": "Processus",
            "technical": "Technique",
            "physical": "Physique",
            "procedure": "Procédure",
            "in_review": "En revue",
            "done": "Terminé",
            "major_nonconformity": "Non-conformité majeure",
            "minor_nonconformity": "Non-conformité mineure",
            "observation_sensitive_point": "Observation / point sensible",
            "opportunity_for_improvement": "Opportunité d'amélioration",
            "good_practice": "Bonne pratique",
        },
        "hu": {
            "compliant": "Megfelel",
            "partially_compliant": "Részben megfelel",
            "non_compliant": "Nem felel meg",
            "not_applicable": "Nem alkalmazható",
            "not_assessed": "Nem értékelt",
            "to_do": "Teendő",
            "on_hold": "Felfüggesztve",
            "in_progress": "Folyamatban",
            "deprecated": "Elavult",
            "active": "Aktív",
            "degraded": "Leromlott",
            "policy": "Szabályzat",
            "process": "Folyamat",
            "technical": "Technikai",
            "physical": "Fizikai",
            "procedure": "Eljárás",
            "in_review": "Felülvizsgálat alatt",
            "done": "Kész",
            "major_nonconformity": "Súlyos nemmegfelelőség",
            "minor_nonconformity": "Kisebb nemmegfelelőség",
            "observation_sensitive_point": "Észrevétel / érzékeny pont",
            "opportunity_for_improvement": "Fejlesztési lehetőség",
            "good_practice": "Jó gyakorlat",
        },
        "nl": {
            "compliant": "Compliant",
            "partially_compliant": "Gedeeltelijk compliant",
            "non_compliant": "Niet compliant",
            "not_applicable": "Niet van toepassing",
            "not_assessed": "Niet beoordeeld",
            "to_do": "Te doen",
            "on_hold": "In de wacht",
            "in_progress": "In uitvoering",
            "deprecated": "Verouderd",
            "active": "Actief",
            "policy": "Beleid",
            "process": "Proces",
            "technical": "Technisch",
            "physical": "Fysiek",
            "procedure": "Procedure",
            "in_review": "In beoordeling",
            "done": "Gedaan",
            "major_nonconformity": "Ernstige niet-naleving",
            "minor_nonconformity": "Kleine niet-naleving",
            "observation_sensitive_point": "Observatie / aandachtspunt",
            "opportunity_for_improvement": "Verbetermogelijkheid",
            "good_practice": "Goede praktijk",
        },
        "tr": {
            "compliant": "Uyumlu",
            "partially_compliant": "Kısmen uyumlu",
            "non_compliant": "Uyumsuz",
            "not_applicable": "Uygulanamaz",
            "not_assessed": "Değerlendirilmedi",
            "to_do": "Yapılacak",
            "on_hold": "Beklemede",
            "in_progress": "Devam ediyor",
            "deprecated": "Kullanımdan kaldırıldı",
            "active": "Aktif",
            "degraded": "Kötüleşti",
            "policy": "Politika",
            "process": "Süreç",
            "technical": "Teknik",
            "physical": "Fiziksel",
            "procedure": "Prosedür",
            "in_review": "İncelemede",
            "done": "Tamamlandı",
            "major_nonconformity": "Büyük uygunsuzluk",
            "minor_nonconformity": "Küçük uygunsuzluk",
            "observation_sensitive_point": "Gözlem / hassas nokta",
            "opportunity_for_improvement": "İyileştirme fırsatı",
            "good_practice": "İyi uygulama",
        },
    }

    def safe_translate(lang: str, key: str) -> str:
        if key is None or key == "--":
            return "-"
        return i18n_dict.get(lang, i18n_dict["en"]).get(key, key)

    donut_data = [
        {
            "category": safe_translate(lang, "compliant"),
            "value": aggregated["compliant"],
        },
        {
            "category": safe_translate(lang, "partially_compliant"),
            "value": aggregated["partially_compliant"],
        },
        {
            "category": safe_translate(lang, "non_compliant"),
            "value": aggregated["non_compliant"],
        },
        {
            "category": safe_translate(lang, "not_applicable"),
            "value": aggregated["not_applicable"],
        },
        {
            "category": safe_translate(lang, "not_assessed"),
            "value": aggregated["not_assessed"],
        },
    ]

    custom_colors = ["#2196F3"]
    # Charts are ~99% of this function's cost (matplotlib at dpi=300); a caller
    # that drops them — the countersigned export does — should not pay for them.
    spider_chart_buffer = (
        plot_spider_chart(spider_data, colors=custom_colors) if charts else None
    )
    radar_scores = {
        urn: score
        for urn, score in category_scores.items()
        if not score["nothing_applicable"]
    }
    category_radar_buffer = (
        plot_category_radar(radar_scores, max_score=max_score, colors=custom_colors)
        if charts and radar_scores
        else None
    )
    # `assessments` lets a caller pass a row-level-scoped set (see
    # `scoped_requirement_assessments`); without it every assessment is included.
    requirement_assessments_objects = (
        audit.get_requirement_assessments(include_non_assessable=True)
        if assessments is None
        else assessments
    )
    # `answer_rows` lists the files of the file questions.
    prefetch_related_objects(
        list(requirement_assessments_objects), "answers__attachments"
    )

    def row_layers(ra):
        """The requirement's score layers when the report shows more than the
        implementation score: the documentation score as recorded, like the
        CSV, the others as its audit counts them. A not applicable requirement
        has none: exports leave its scores empty."""
        if len(shown_layers) == 1:
            return {}
        if ra.result == RequirementAssessment.Result.NOT_APPLICABLE:
            return dict.fromkeys(shown_layers)
        layers = {
            **audit.requirement_layer_scores(
                result=ra.result,
                is_scored=ra.is_scored,
                score=ra.score,
                documentation_score=ra.documentation_score,
                min_score=ra.requirement.min_score,
                max_score=ra.requirement.max_score,
            ),
            "documentation_score": ra.documentation_score,
        }
        return {
            layer: None if layers[layer] is None else round_score(layers[layer])
            for layer in shown_layers
        }

    def row_max_score(ra):
        """The top of the scale the requirement's scores are on: its own
        maximum, else the audit's, else the framework's."""
        return next(
            (
                bound
                for bound in (
                    ra.requirement.max_score,
                    audit.max_score,
                    audit.framework.max_score,
                )
                if bound is not None
            ),
            None,
        )

    # Build flat list of requirement assessments for Word template
    requirement_assessments_list = []
    for ra in [
        ra for ra in requirement_assessments_objects if ra.requirement.assessable
    ]:
        requirement_assessments_list.append(
            {
                "ref_id": ra.requirement.ref_id or "-",
                "name": get_referential_translation(ra.requirement, "name", lang)
                or "-",
                "description": get_referential_translation(
                    ra.requirement, "description", lang
                )
                or "-",
                "status": safe_translate(lang, ra.status),
                "result": safe_translate(lang, ra.result),
                # The label is localised; the colour must key off the raw value.
                "result_key": ra.result or "",
                "extended_result": safe_translate(lang, ra.extended_result),
                "score": None if ra.result == "not_applicable" else ra.score,
                "max_score": row_max_score(ra)
                if ra.is_scored and ra.result != "not_applicable"
                else None,
                **row_layers(ra),
                "observation": ra.observation or "-",
                # These keys are what custom templates read.
                "answers": [
                    {"question": row["question"], "answer": row["answer"]}
                    for row in answer_rows(ra)
                ],
                "evidences": [e.name for e in seen(ra.evidences.all())],
                "task_templates": [t.name for t in seen(ra.task_templates.all())],
                "applied_controls": ", ".join(
                    ac.name for ac in seen(ra.applied_controls.all())
                )
                or "-",
            }
        )

    applied_controls = seen(
        AppliedControl.objects.filter(
            requirement_assessments__in=requirement_assessments_objects
        ).distinct()
    )
    ac_total = len(applied_controls)
    ac_chart_data = [
        {"category": safe_translate(lang, status), "value": count}
        for status, count in Counter(ac.status for ac in applied_controls).items()
    ]
    coverage = Counter(
        RequirementAssessment.applied_controls.through.objects.filter(
            requirementassessment_id__in=[
                ra.id for ra in requirement_assessments_objects
            ]
        ).values_list("appliedcontrol_id", flat=True)
    )
    p1_controls = list()
    full_controls = list()
    for ac in [ac for ac in applied_controls if ac.priority == 1]:
        requirements_count = coverage[ac.id]
        print(f"[{ac.name}] {ac.category}: {type(ac.category)}")
        p1_controls.append(
            {
                "name": ac.name,
                "description": safe_translate(lang, ac.description),  # None -> "-"
                "status": safe_translate(lang, ac.status),
                "category": safe_translate(lang, ac.category),
                "coverage": requirements_count,
            }
        )

    for ac in applied_controls:
        requirements_count = coverage[ac.id]
        full_controls.append(
            {
                "name": ac.name,
                "description": safe_translate(lang, ac.description),  # None -> "-"
                "prio": f"P{ac.priority}" if ac.priority else "-",
                "status": safe_translate(lang, ac.status),
                "eta": safe_translate(lang, ac.eta),  # None -> "-"
                "category": safe_translate(lang, ac.category),
                "coverage": requirements_count,
            }
        )

    custom_colors = [
        "#CCC",
        "#46D39A",
        "#E55759",
        "#392F5A",
        "#F4D06F",
        "#BFDBFE",
    ]
    hbar_buffer = (
        plot_horizontal_bar(ac_chart_data, colors=custom_colors) if charts else None
    )
    completion_bar_buffer = (
        plot_completion_bar(spider_data, colors=custom_colors) if charts else None
    )
    donut_buffer = plot_donut(donut_data) if charts else None
    IGs = ", ".join([str(x) for x in audit.get_selected_implementation_groups()])
    context = {
        "audit": _build_safe_audit_context(audit),
        # Traceability on the cover: which render, of which audit.
        **_report_time_context(tz),
        "contributors": "\n".join(names for names in (authors, reviewers) if names),
        "req": aggregated,
        "compliance_donut": donut_buffer,
        "completion_bar": completion_bar_buffer,
        "compliance_radar": spider_chart_buffer,
        "drifts_per_domain": agg_drifts,
        "category_results": category_results,
        "chart_controls": hbar_buffer,
        "p1_controls": p1_controls,
        "full_controls": full_controls,
        "ac_count": ac_total,
        "igs": IGs,
        "category_scores": category_scores,
        "overall_scores": overall_scores,
        "score_layers": shown_layers,
        "category_radar": category_radar_buffer,
        "requirement_assessments": requirement_assessments_list,
        "ra_count": len(requirement_assessments_list),
    }

    return context


AUDIT_CHART_KEYS = (
    "compliance_donut",
    "completion_bar",
    "compliance_radar",
    "chart_controls",
    "category_radar",
)


def inline_charts_for_docx(context, doc, width=Cm(15)):
    """Wrap the chart buffers of `gen_audit_context` for docxtpl.

    The context stays engine-agnostic so other renderers consume the same
    buffers; the rewind lets one assembly feed several renders.
    """
    wrapped = dict(context)
    for key in AUDIT_CHART_KEYS:
        buffer = wrapped.get(key)
        if buffer is None:
            wrapped[key] = ""
            continue
        buffer.seek(0)
        wrapped[key] = InlineImage(doc, buffer, width=width)
    return wrapped


class DocxReportSandbox(ImmutableSandboxedEnvironment):
    """Sandbox for user-supplied Word templates.

    Only plain data and Jinja's own helpers expose attributes. Anything else in
    the context is opaque: `InlineImage.tpl` alone leads to a `DocxTemplate`,
    whose public methods render without a sandbox and read or write arbitrary
    files. Data is matched on its exact type, since a subclass brings its own
    methods (`numpy.float64.tofile` writes a file).
    """

    data_types: ClassVar[frozenset[type]] = frozenset(
        {
            str,
            Markup,
            SafeString,
            int,
            bool,
            float,
            Decimal,
            UUID,
            date,
            datetime,
            timedelta,
            list,
            tuple,
            getattr(jinja2.filters, "_GroupTuple", tuple),
            dict,
            OrderedDict,
            defaultdict,
            range,
        }
    )
    jinja_helper_types: ClassVar[tuple[type, ...]] = (
        LoopContext,
        Namespace,
        Cycler,
        Joiner,
        Macro,
        TemplateReference,
        BlockReference,
    )

    def is_safe_attribute(self, obj: object, attr: str, value: object) -> bool:
        readable = type(obj) in self.data_types or isinstance(
            obj, self.jinja_helper_types
        )
        return readable and super().is_safe_attribute(obj, attr, value)


def render_docx_report(doc: DocxTemplate, context: dict) -> None:
    """Render `doc` in place with `context`, charts included."""
    doc.render(
        inline_charts_for_docx(context, doc),
        jinja_env=DocxReportSandbox(),
        autoescape=True,
    )


DOCX_RENDER_TIMEOUT = 60
DOCX_RENDER_MEMORY = 1 << 30


class DocxRenderError(Exception):
    """A custom Word template failed to render; the message says why."""


class DocxTemplateProblem(str):
    """Jinja's message for a wrong template, meant for its author. Returned, not
    raised: the text of a caught exception never goes into a response."""


class DocxRenderTimeout(DocxRenderError):
    """A custom Word template ran longer than `DOCX_RENDER_TIMEOUT` seconds."""


class DocxRenderCrash(DocxRenderError):
    """The process rendering a custom Word template died, likely out of memory."""


def send_render(conn: Connection, render: Callable[[], bytes]) -> None:
    """In a `run_bounded` child: cap the memory, render, send the outcome."""
    try:
        with open("/proc/self/statm") as statm:
            used = int(statm.read().split()[0]) * resource.getpagesize()
        resource.setrlimit(resource.RLIMIT_AS, (used + DOCX_RENDER_MEMORY,) * 2)
    except OSError, ValueError:
        pass
    try:
        report = render()
    except TemplateError as e:
        conn.send(("template_error", str(e) or type(e).__name__))
    except MemoryError:
        # Closing the pipe unsent makes the parent report it as a crash.
        return
    except Exception:
        conn.send(("error", traceback.format_exc()))
    else:
        conn.send(("report", report))


def _render_docx_in_child(doc: DocxTemplate, context: dict, conn: Connection) -> None:
    def render() -> bytes:
        render_docx_report(doc, context)
        out = io.BytesIO()
        doc.save(out)
        return out.getvalue()

    send_render(conn, render)


def render_docx_report_bounded(
    doc: DocxTemplate, context: dict
) -> bytes | DocxTemplateProblem:
    """Render `doc` with `context` in a child process, see `run_bounded`."""
    return run_bounded(_render_docx_in_child, doc, context)


def run_bounded(target: Callable[..., None], *args) -> bytes | DocxTemplateProblem:
    """Run `target(*args, conn)` in a forked child bounded in time and memory,
    since a custom template can loop or allocate without limit.

    Returns the rendered file, or a `DocxTemplateProblem` when Jinja rejects the
    template; raises `DocxRenderTimeout` past `DOCX_RENDER_TIMEOUT` seconds,
    `DocxRenderCrash` when the child dies, and `DocxRenderError` carrying the
    child's traceback for any other failure.
    """
    recv, send = multiprocessing.Pipe(duplex=False)
    child = multiprocessing.get_context("fork").Process(
        target=target, args=(*args, send)
    )
    child.start()
    send.close()
    try:
        if not recv.poll(DOCX_RENDER_TIMEOUT):
            raise DocxRenderTimeout
        try:
            outcome, payload = recv.recv()
        except EOFError, OSError:
            raise DocxRenderCrash from None
        if outcome == "template_error":
            return DocxTemplateProblem(payload)
        if outcome == "error":
            raise DocxRenderError(payload)
        return payload
    finally:
        recv.close()
        child.kill()
        child.join()


# Requirement-assessment fields governed by the audit's `field_visibility`;
# `max_score` is not itself governed but is meaningless once `score` is dropped.
_REDACTABLE_RA_FIELDS = (
    "answers",
    "evidences",
    "task_templates",
    "status",
    "result",
    "extended_result",
    "score",
    "documentation_score",
    "observation",
    "applied_controls",
)

# Row keys computed from a governed field, dropped with it. The maturity score
# averages both scores, so it goes with either.
_RA_DERIVED_KEYS = {
    "score": ("max_score", "implementation_score", "maturity_score"),
    "documentation_score": ("maturity_score",),
    "result": ("result_key",),
}

# Data derived from a governed field. Redacting the field does not redact an
# aggregate or an image computed from it, so they have to be dropped together —
# otherwise the PDF discloses as a total or a picture what the rows withheld.
_FIELD_DERIVED_CHARTS = {
    "score": ("category_radar",),
    "result": ("compliance_donut", "compliance_radar", "completion_bar"),
}
_FIELD_DERIVED_KEYS = {
    "score": ("category_scores", "overall_scores"),
    "result": ("req", "drifts_per_domain", "category_results"),
    "applied_controls": ("p1_controls", "full_controls", "ac_count"),
}

# Report profiles. `sections` drives layout; `drops` drives the payload. Both are
# needed: a template flag alone would leave excluded values in the JSON, and the
# template is overridable, so anything a reader must not see is removed here.
REPORT_PROFILES = {
    "full": {
        # Each profile has its own self-contained template per locale, so
        # customising one cannot affect the others.
        "template": "audit_report",
        # `CustomWordTemplate.template_key` of the PRO override.
        "override_key": "audit_posture",
        # The reader's own role still applies on top; this is the ceiling.
        "role": "auditor",
        "sections": (
            "summary",
            "charts",
            "scope",
            "drifts",
            "categories",
            "controls",
            "requirements",
            "answers",
            "commitments",
            "tasks",
        ),
    },
    "attestation": {
        "template": "attestation",
        "override_key": "audit_attestation",
        "role": "respondent",
        # Shown only when an auditor issues it: a respondent's own download keeps
        # the audit's respondent visibility.
        "discloses": ("result",),
        # A record of what was recorded, not an analysis: no aggregate counts,
        # percentages, drift tallies or charts — the same content selection as the
        # zip's `audit_report.html`, which walks the requirements and prints what
        # is on them.
        "sections": (
            "scope",
            "submissions",
            "requirements",
            "answers",
            "commitments",
            "tasks",
            "signatures",
        ),
    },
}

# One payload per (profile, reader role), regenerated by test_audit_typst_pdf.py.
TYPST_SAMPLE_DIR = Path(__file__).resolve().parent / "typst" / "samples"
TYPST_SAMPLE_READERS = (
    ("full", "auditor"),
    ("full", "respondent"),
    ("attestation", "auditor"),
    ("attestation", "respondent"),
)
_BLANK_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def check_typst_override(override_key, source):
    """Compile a custom template against the sample payloads of every report it
    overrides; raises the compile error so an upload can be refused."""
    from core.typst_render import render_pdf

    for profile, role in TYPST_SAMPLE_READERS:
        if REPORT_PROFILES[profile]["override_key"] != override_key:
            continue
        sample = json.loads((TYPST_SAMPLE_DIR / f"{profile}_{role}.json").read_text())
        base_images = dict.fromkeys(sample["images"], _BLANK_PNG)
        # Compile with and without a logo: the samples carry logo="", so a custom
        # template's `image(d.logo)` branch is only exercised when one is set.
        for logo in ("", "logo.png"):
            images = {**base_images, logo: _BLANK_PNG} if logo else dict(base_images)
            render_pdf(
                "", {**sample["payload"], "logo": logo}, images=images, source=source
            )


# Template chrome, keyed the way `frontend/messages/*.json` keys it so this can be
# swapped for the shared catalog without touching the template. English literals
# stand in until then — see docs/backend_i18n_catalog_shaping.md.


# Commitment states are row data, so they are localised here rather than in the
# per-locale template. Same category as `i18n_dict` above, retired by the same
# catalog work; a new locale template needs an entry here too.
_STATE_LABELS = {
    "en": {
        Commitment.State.UNDEFINED: "Undefined",
        Commitment.State.IN_NEGOTIATION: "In negotiation",
        Commitment.State.COMMITTED: "Committed",
        Commitment.State.DECLINED: "Declined",
        Commitment.State.FULFILLED: "Fulfilled",
    },
    "fr": {
        Commitment.State.UNDEFINED: "Non défini",
        Commitment.State.IN_NEGOTIATION: "En négociation",
        Commitment.State.COMMITTED: "Engagé",
        Commitment.State.DECLINED: "Refusé",
        Commitment.State.FULFILLED: "Réalisé",
    },
    "hu": {
        Commitment.State.UNDEFINED: "Nincs meghatározva",
        Commitment.State.IN_NEGOTIATION: "Egyeztetés alatt",
        Commitment.State.COMMITTED: "Vállalva",
        Commitment.State.DECLINED: "Elutasítva",
        Commitment.State.FULFILLED: "Teljesítve",
    },
    "tr": {
        Commitment.State.UNDEFINED: "Tanımsız",
        Commitment.State.IN_NEGOTIATION: "Müzakerede",
        Commitment.State.COMMITTED: "Taahhüt edildi",
        Commitment.State.DECLINED: "Reddedildi",
        Commitment.State.FULFILLED: "Yerine getirildi",
    },
}

_REOPENED_ON_IMPORT = {
    "en": "Reopened on import: the accountable actor was not found.",
    "fr": "Rouvert à l'import : le responsable n'a pas été trouvé.",
}


def _date_str(value):
    return value.isoformat() if value else "-"


def _note_text(notes, lang):
    if notes == Commitment.REOPENED_ON_IMPORT:
        return _REOPENED_ON_IMPORT.get(lang, _REOPENED_ON_IMPORT["en"])
    return notes or ""


def _commitment_row(obj, lang, kind):
    state = obj.commitment_state
    states = _STATE_LABELS.get(lang, _STATE_LABELS["en"])
    return {
        "kind": kind,
        "name": obj.name or "-",
        "state": states.get(state, state),
        "committed_eta": _date_str(obj.committed_eta),
        "current_date": _date_str(obj.commitment_date),
        "has_slipped": obj.commitment_has_slipped,
        "notes": _note_text(obj.commitment_notes, lang),
    }


def audit_undertakings(
    audit, lang="en", assessments=None, hidden=(), readable=_all_readable
):
    """Applied controls and tasks attached to the audit, with commitment state.

    Returns ``(commitments, tasks)``: the first is everything carrying a live
    commitment — the promises a counterparty would countersign — the second is the
    task list regardless of commitment.

    `assessments` must be the row-level-scoped set, or a respondent sees
    undertakings hanging off requirements they were never assigned. `hidden`
    drops whole categories the reader may not see.
    """
    ras = (
        audit.get_requirement_assessments(include_non_assessable=False)
        if assessments is None
        else [ra for ra in assessments if ra.requirement.assessable]
    )
    controls = (
        AppliedControl.objects.filter(requirement_assessments__in=ras)
        .distinct()
        .prefetch_related("commitments")
        .order_by("eta")
    )
    task_templates = (
        TaskTemplate.objects.filter(requirement_assessments__in=ras)
        .distinct()
        .prefetch_related("commitments")
        .order_by("name")
    )

    controls = [c for c in controls if readable(c)]
    task_templates = [t for t in task_templates if readable(t)]
    if "applied_controls" in hidden:
        controls = []
    if "task_templates" in hidden:
        task_templates = []

    tasks = [_commitment_row(t, lang, "task") for t in task_templates]
    commitments = [
        _commitment_row(obj, lang, kind)
        for obj, kind in (
            [(c, "control") for c in controls] + [(t, "task") for t in task_templates]
        )
        if obj.commitment_state != Commitment.State.UNDEFINED
    ]
    return commitments, tasks


def counterparty_context(audit, readable=_all_readable):
    """The assessed entity behind this audit, when it is a third-party questionnaire.

    An audit reached through an entity assessment identifies a counterparty; a plain
    internal audit does not, and the cover simply omits the block.
    """
    entity_assessment = audit.entityassessment_set.select_related("entity").first()
    if (
        entity_assessment is None
        or entity_assessment.entity is None
        or not readable(entity_assessment.entity)
    ):
        return None
    entity = entity_assessment.entity
    identifiers = entity.legal_identifiers_dict
    return {
        "entity": entity.name,
        "ref_id": entity.ref_id or "",
        "address": entity.address or "",
        "legal_identifiers": [
            {"label": key, "value": value}
            for key, value in identifiers.items()
            if value
        ],
        "expiry_date": _date_str(entity_assessment.expiry_date),
        "assessment": entity_assessment.name,
    }


def report_reader_role(role, profile):
    """The role a report is written for. Least privilege of the reader's own and
    the profile's: an auditor exporting the external document gets the
    respondent's field set, and a respondent never escalates by asking for the
    internal one."""
    spec = REPORT_PROFILES.get(profile, REPORT_PROFILES["full"])
    return "respondent" if "respondent" in (role, spec["role"]) else "auditor"


def redact_docx_context(context, audit, role, lang, assessments, readable):
    """`gen_audit_context` output with what `role` may not read emptied, as
    `audit_context_for_typst` drops it. Emptied rather than dropped: the Word
    template reads `req.total` and the like unguarded."""
    payload, images = audit_context_for_typst(
        context, audit, role, lang, assessments=assessments, readable=readable
    )
    redacted = {}
    for key, value in context.items():
        if key in AUDIT_CHART_KEYS:
            redacted[key] = value if f"{key}.png" in images else None
        elif key in payload:
            redacted[key] = payload[key]
        else:
            redacted[key] = type(value)() if isinstance(value, (dict, list)) else ""
    return redacted


def _implementation_only(entry):
    """A score entry without the documentation and maturity scores, headlined
    by the implementation score."""
    kept = {
        key: value
        for key, value in entry.items()
        if key not in ("documentation_score", "maturity_score")
    }
    kept["average_score"] = entry.get("implementation_score") or 0
    return kept


# A cover logo needs only a few hundred pixels; cap it so Typst never rasterises a
# huge bitmap (a 4K logo can cost gigabytes of RAM).
_LOGO_MAX_PX = 1024
# Downscaling decodes the whole source, so drop a logo past this pixel cap first.
_LOGO_MAX_SOURCE_PIXELS = 4_000_000


def _header_dimensions(data: bytes) -> tuple[int, int] | None:
    """``(width, height)`` without decoding pixels, or ``None``. WebP is sized from its
    header (Pillow allocates its canvas on open); the rest via a lazy ``Image.open``."""
    from io import BytesIO

    from PIL import Image

    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        from PIL.WebPImagePlugin import _get_size

        return _get_size(data[:30])
    try:
        with Image.open(BytesIO(data)) as img:
            return img.size
    except Exception:
        return None


def _oversized(dims: tuple[int, int] | None) -> bool:
    return dims is not None and dims[0] * dims[1] > _LOGO_MAX_SOURCE_PIXELS


def _fit_svg_for_typst(data: bytes) -> tuple[bytes, str] | None:
    """Pass an SVG through, unless it embeds a raster past the cap that Typst would
    draw at full size."""
    import base64
    import re

    for match in re.finditer(rb"data:image/[\w.+-]+;base64,([A-Za-z0-9+/=]+)", data):
        try:
            raw = base64.b64decode(match.group(1), validate=False)
        except Exception:
            continue
        if _oversized(_header_dimensions(raw)):
            return None
    return data, "svg"


def _fit_logo_for_typst(data: bytes, ext: str) -> tuple[bytes, str] | None:
    """Downscale an oversized raster logo (to PNG) so Typst renders a bounded
    bitmap; SVG and small images pass through, and ``None`` drops an unusable one."""
    if ext == "svg":
        return _fit_svg_for_typst(data)
    # Over the cap, dropped from the header so a WebP never allocates its canvas.
    if _oversized(_header_dimensions(data)):
        return None
    from io import BytesIO

    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as img:
            width, height = img.size
            if max(width, height) <= _LOGO_MAX_PX:
                return data, ext
            img = img.convert("RGBA")
            img.thumbnail((_LOGO_MAX_PX, _LOGO_MAX_PX))
            buffer = BytesIO()
            img.save(buffer, format="PNG")
            return buffer.getvalue(), "png"
    except Exception:
        return None


def _branding_logo() -> tuple[str, bytes] | None:
    """The Branding logo as ``(filename, bytes)`` for Typst's image inputs, or
    ``None`` when no logo is configured or the branding app is absent (community
    edition). The filename carries the extension of the sniffed content type so
    Typst picks the right decoder even when the upload name disagrees with the bytes.
    """
    try:
        from enterprise_core.models import ClientSettings
    except Exception:
        return None
    cs = ClientSettings.objects.first()
    if cs is None or not cs.logo:
        return None
    try:
        with cs.logo.open("rb") as fh:
            data = fh.read()
    except Exception:
        return None
    if not data:
        return None
    # Typst infers the image format from the extension, and the Branding upload
    # accepts a file whose name disagrees with its bytes (e.g. a PNG named .webp),
    # so derive the extension from the sniffed content type, not the file name.
    mime_ext = {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/gif": "gif",
        "image/webp": "webp",
        "image/svg+xml": "svg",
    }.get(cs.logo_mime_type or "")
    name = cs.logo.name
    ext = mime_ext or (name.rsplit(".", 1)[-1].lower() if "." in name else "png")
    fitted = _fit_logo_for_typst(data, ext)
    if fitted is None:
        return None
    data, ext = fitted
    return f"logo.{ext}", data


def audit_context_for_typst(
    context,
    audit,
    role="auditor",
    lang="en",
    profile="full",
    assessments=None,
    readable=_all_readable,
    tz: tzinfo = timezone.utc,
):
    """Split `gen_audit_context` output into a JSON payload and chart images.

    Fields hidden from `role` are dropped here rather than in the template:
    templates are overridable, so a guard living in one could be removed by an
    override and leak auditor-only values to a respondent.
    """
    payload = {
        key: value for key, value in context.items() if key not in AUDIT_CHART_KEYS
    }

    spec = REPORT_PROFILES.get(profile, REPORT_PROFILES["full"])
    effective_role = report_reader_role(role, profile)
    hidden = {
        field
        for field in _REDACTABLE_RA_FIELDS
        if not is_field_visible_to(audit, field, effective_role)
    }
    if role == "auditor":
        hidden -= {
            field
            for field in spec.get("discloses", ())
            if is_field_visible_to(audit, field, "auditor")
        }
    if hidden:
        dropped = hidden | {
            key for field in hidden for key in _RA_DERIVED_KEYS.get(field, ())
        }
        payload["requirement_assessments"] = [
            {key: value for key, value in ra.items() if key not in dropped}
            for ra in payload.get("requirement_assessments", [])
        ]
    payload["hidden_fields"] = sorted(hidden)
    if effective_role == "respondent":
        # Author and reviewer emails are internal.
        payload["contributors"] = ""
    if "audit" in payload and not is_field_visible_to(
        audit, "audit_observation", effective_role
    ):
        payload["audit"] = {**payload["audit"], "observation": ""}

    # The context's headline is the maturity score when it was built for a
    # reader who sees the documentation score (gen_audit_context's
    # `score_layers`). For this reader, that maturity — in a figure or in the
    # radar drawn from it — would give the documentation score away.
    maturity_withheld = "documentation_score" in hidden and "maturity_score" in (
        payload.get("score_layers") or ()
    )
    if maturity_withheld:
        payload["score_layers"] = ["implementation_score"]
        if "category_scores" in payload:
            payload["category_scores"] = {
                urn: _implementation_only(entry)
                for urn, entry in payload["category_scores"].items()
            }
        if payload.get("overall_scores") is not None:
            payload["overall_scores"] = _implementation_only(payload["overall_scores"])

    images = {}
    for key in AUDIT_CHART_KEYS:
        buffer = context.get(key)
        if buffer is None:
            continue
        buffer.seek(0)
        images[f"{key}.png"] = buffer.read()
    if "categories" not in spec["sections"]:
        payload.pop("category_scores", None)
        payload.pop("overall_scores", None)

    for field in hidden:
        for key in _FIELD_DERIVED_KEYS.get(field, ()):
            payload.pop(key, None)
        for name in _FIELD_DERIVED_CHARTS.get(field, ()):
            images.pop(f"{name}.png", None)
    if maturity_withheld:
        # Drawn from the maturity score; cannot be redrawn from here.
        images.pop("category_radar.png", None)

    if {"commitments", "tasks"} & set(spec["sections"]):
        commitments, tasks = audit_undertakings(
            audit, lang, assessments, hidden, readable
        )
        payload["commitments"] = commitments
        payload["tasks"] = tasks

    if "submissions" in spec["sections"]:
        payload["submissions"] = questionnaire_submissions(
            audit,
            audit.get_requirement_assessments(include_non_assessable=True)
            if assessments is None
            else assessments,
            tz,
        )

    if "charts" not in spec["sections"]:
        images = {}

    payload["counterparty"] = counterparty_context(audit, readable)
    payload["profile"] = profile
    payload["sections"] = list(spec["sections"])
    payload["charts"] = sorted(images)
    # Reuse the Branding logo (see Settings > Branding) so report templates can
    # draw it without re-uploading it; empty string when none is configured.
    logo = _branding_logo()
    if logo is not None:
        filename, logo_bytes = logo
        images[filename] = logo_bytes
        payload["logo"] = filename
    else:
        payload["logo"] = ""
    return payload, images
