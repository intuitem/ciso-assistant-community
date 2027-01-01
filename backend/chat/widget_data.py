"""
Data behind the chat widgets that a page of objects cannot carry: the risk
matrix, audit progress, the due-date timeline (shaped for the UI in widgets.py).

Everything is read from the tool call's own filtered, permission-scoped
queryset, so a widget never shows a row the answer could not list.
"""

import json
from datetime import timedelta
from uuid import UUID

from django.utils import timezone

from .risk_levels import LEVEL_FIELDS, _translated

# Arguments a widget may send back to run the query it came from again
# (one bar of a breakdown, another page). The page's parent travels with them.
QUERY_KEYS = (
    "model",
    "domain",
    "status",
    "exclude_status",
    "treatment",
    "result",
    "priority",
    "category",
    "effort",
    "severity",
    "linked_to",
    "risk_level",
    "risk_level_scope",
    "risk_level_exact",
    "date_filter",
    "has_related",
    "has_no_related",
    "related_filter",
    "search",
)
PARENT_KEY = "_parent"
PAGE_KEY = "page"

# What each argument may hold. A widget query comes back from the browser:
# it is checked like any other input before it reaches the ORM.
_TEXT_KEYS = ("domain", "linked_to", "search")
_CHOICE_KEYS = (
    "status",
    "exclude_status",
    "treatment",
    "result",
    "priority",
    "category",
    "effort",
    "severity",
    "risk_level",
)
# The choice filters the query resolves: a value may belong to another of them
# than the one it came under ("category: active" is a status).
_RESOLVED_KEYS = (
    "status",
    "treatment",
    "result",
    "priority",
    "category",
    "effort",
    "severity",
)
_RELATION_KEYS = ("has_related", "has_no_related")
_DATE_FILTERS = ("overdue", "due_this_month", "expiring_this_month", "created_recently")
MAX_QUERY_SIZE = 2000

MAX_MATRICES = 2
MATRIX_CELL_ITEMS = 8
MAX_AUDIT_CARDS = 8
TIMELINE_ITEMS = 40
TIMELINE_FILTERS = ("overdue", "due_this_month", "expiring_this_month")
TIMELINE_HORIZON_DAYS = 30


def widget_data(query, arguments: dict, scope, parsed_context=None) -> dict:
    """Extra result keys for a non-empty query; each one feeds a widget."""
    data: dict = {"query": replayable_query(query, arguments, parsed_context)}
    action = arguments.get("action", "list")
    try:
        page = int(arguments.get(PAGE_KEY) or 1)
    except TypeError, ValueError:
        page = 1
    if page > 1:
        # the cards describe the whole answer: another page of its rows does
        # not show them again
        return data

    if query.model_name == "RiskScenario" and action != "count":
        matrices = risk_matrices(query.qs)
        if matrices:
            data["risk_matrices"] = matrices

    if query.model_name == "ComplianceAssessment":
        audits = audit_cards(query.qs, scope)
        if audits:
            data["audits"] = audits
    elif query.model_name == "RequirementAssessment":
        audit = _only_scoped_to_audit(query, parsed_context, scope)
        if audit is not None:
            data["audits"] = [_audit_card(audit, scope)]

    if arguments.get("date_filter") in TIMELINE_FILTERS:
        timeline = due_timeline(query, arguments, scope, parsed_context)
        if timeline:
            data["timeline"] = timeline

    return data


def replayable_query(query, arguments: dict, parsed_context=None) -> dict:
    """The call's arguments, for the UI to run it again narrowed or paged.

    Choice filters are given as they were applied, under the field they filter:
    a bar replaces the argument of its own field, and a status filter left
    under "category" would be lost on a click on a category bar.
    """
    from .orm_query import _has_field

    replay = {
        key: arguments[key]
        for key in QUERY_KEYS
        if key not in _RESOLVED_KEYS and arguments.get(key) not in (None, "", [], {})
    }
    for argument, field, values, given in query.choices:
        if field in _RESOLVED_KEYS:
            if field in replay:
                # two arguments on one field were both applied: what passes both
                values = [value for value in replay[field] if value in values]
                if not values:
                    return {}
            replay[field] = list(values)
        elif argument in replay or _has_field(query.model_class, argument):
            # A field no argument is named after (a control's CSF function, an
            # entity's tier) can only travel under the argument it came in, and
            # a bar of that argument's own field would replace it: no query.
            return {}
        else:
            replay[argument] = list(given)
    if parsed_context and any(
        f.startswith("scoped to current") for f in query.filters_applied
    ):
        replay[PARENT_KEY] = [parsed_context.model_key, parsed_context.object_id]
    # a model may pass a shape the query tolerated: the widget then carries no
    # query, rather than one the endpoint would refuse on a click
    return {} if widget_query_error(replay) else replay


def _is_scalar(value) -> bool:
    return isinstance(value, (str, int)) and not isinstance(value, bool)


def _is_uuid(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def widget_query_error(value: dict) -> str | None:
    """Why a query is not one a widget carries; None when it is."""
    from .tools import MODEL_MAP

    unknown = sorted(set(value) - {*QUERY_KEYS, PARENT_KEY, PAGE_KEY})
    if unknown:
        return f"Unknown keys: {', '.join(map(str, unknown))}"
    model = value.get("model")
    if not isinstance(model, str) or model not in MODEL_MAP:
        return "Unknown model."

    def invalid(key: str, valid) -> bool:
        return key in value and not valid(value[key])

    def scalars(item) -> bool:
        return _is_scalar(item) or (
            isinstance(item, list) and all(_is_scalar(entry) for entry in item)
        )

    def names(item) -> bool:
        return isinstance(item, list) and all(isinstance(e, str) for e in item)

    def related_filter(item) -> bool:
        return (
            isinstance(item, dict)
            and set(item) <= {"relation", "condition", "value"}
            and isinstance(item.get("relation"), str)
            and isinstance(item.get("condition"), str)
            and (item.get("value") is None or _is_scalar(item["value"]))
        )

    def parent(item) -> bool:
        return (
            isinstance(item, list)
            and len(item) == 2
            and isinstance(item[0], str)
            and item[0] in MODEL_MAP
            and _is_uuid(item[1])
        )

    checks = (
        *((key, lambda item: isinstance(item, str)) for key in _TEXT_KEYS),
        *((key, scalars) for key in _CHOICE_KEYS),
        *((key, names) for key in _RELATION_KEYS),
        ("risk_level_scope", lambda item: item in tuple(LEVEL_FIELDS)),
        ("risk_level_exact", lambda item: isinstance(item, bool)),
        ("date_filter", lambda item: item in _DATE_FILTERS),
        ("related_filter", related_filter),
        (PARENT_KEY, parent),
        (PAGE_KEY, lambda item: type(item) is int and item >= 1),
    )
    for key, valid in checks:
        if invalid(key, valid):
            return f"Invalid value for {key}."
    if len(json.dumps(value)) > MAX_QUERY_SIZE:
        return "Query too large."
    return None


# --- Risk matrix ---


def risk_matrices(qs) -> list[dict]:
    """Scenarios placed on their matrix, per rating scope, largest matrix first."""
    from django.apps import apps

    rows = list(
        qs.order_by("name", "id").values(
            "id",
            "name",
            "ref_id",
            "risk_assessment__risk_matrix_id",
            *(
                f"{scope}_{axis}"
                for scope in LEVEL_FIELDS
                for axis in ("proba", "impact")
            ),
        )
    )
    by_matrix: dict = {}
    for row in rows:
        matrix_id = row["risk_assessment__risk_matrix_id"]
        if matrix_id:
            by_matrix.setdefault(matrix_id, []).append(row)
    if not by_matrix:
        return []

    RiskMatrix = apps.get_model("core", "RiskMatrix")
    matrices = {m.id: m for m in RiskMatrix.objects.filter(id__in=by_matrix)}
    ranked = sorted(by_matrix, key=lambda mid: (-len(by_matrix[mid]), str(mid)))

    out = []
    for matrix_id in ranked[:MAX_MATRICES]:
        matrix = matrices.get(matrix_id)
        shaped = _shape_matrix(matrix, by_matrix[matrix_id]) if matrix else None
        if shaped:
            out.append(shaped)
    return out


def _shape_matrix(matrix, rows: list[dict]) -> dict | None:
    from django.utils.translation import get_language

    definition = matrix.json_definition or {}
    grid = definition.get("grid") or []
    if not grid or not grid[0]:
        return None
    locale = get_language()

    def names(key: str) -> list[str]:
        return [
            _translated(entry, "name", locale) or str(index)
            for index, entry in enumerate(definition.get(key) or [])
        ]

    scopes = []
    for scope in ("inherent", "current", "residual"):
        cells: dict[tuple[int, int], list] = {}
        for row in rows:
            proba, impact = row[f"{scope}_proba"], row[f"{scope}_impact"]
            if (
                proba is None
                or impact is None
                or not 0 <= proba < len(grid)
                or not 0 <= impact < len(grid[proba])
            ):
                continue
            cells.setdefault((proba, impact), []).append(row)
        rated = sum(len(items) for items in cells.values())
        if not rated:
            continue
        scopes.append(
            {
                "scope": scope,
                "rated": rated,
                "unrated": len(rows) - rated,
                "cells": [
                    {
                        "probability": proba,
                        "impact": impact,
                        "count": len(items),
                        "items": [
                            {
                                "id": str(item["id"]),
                                "name": item["name"],
                                "ref_id": item["ref_id"] or "",
                            }
                            for item in items[:MATRIX_CELL_ITEMS]
                        ],
                    }
                    for (proba, impact), items in sorted(cells.items())
                ],
            }
        )
    if not scopes:
        return None

    return {
        "name": matrix.get_name_translated,
        "probability": names("probability"),
        "impact": names("impact"),
        "levels": [
            {
                "name": _translated(entry, "name", locale) or str(index),
                "hexcolor": entry.get("hexcolor") or "",
            }
            for index, entry in enumerate(definition.get("risk") or [])
        ],
        "grid": grid,
        "scenario_count": len(rows),
        "scopes": scopes,
    }


# --- Audit cards ---


def audit_cards(qs, scope) -> list[dict]:
    """Progress of each audit of a short answer; a long one stays a table."""
    audits = list(
        qs.select_related("framework").order_by("name", "id")[: MAX_AUDIT_CARDS + 1]
    )
    if len(audits) > MAX_AUDIT_CARDS:
        return []
    return [_audit_card(audit, scope) for audit in audits]


def _audit_card(audit, scope) -> dict:
    from .orm_query import _readable_related

    scores = audit.get_global_score()
    score = scores.get("implementation_score")
    max_score = audit.max_score
    if max_score is None and audit.framework_id:
        max_score = audit.framework.max_score
    return {
        "id": str(audit.id),
        "name": audit.name,
        "framework": _readable_related(audit, "framework", scope),
        "progress": audit.progress,
        # every result, in the model's own order: the UI keeps one colour each
        "results": [
            {"result": str(result.value), "count": count}
            for count, result in audit.get_requirements_result_count()
        ],
        "score": score if score is not None and score >= 0 else None,
        "max_score": max_score,
    }


def _only_scoped_to_audit(query, parsed_context, scope):
    """The audit of the page, when the query is all of its requirements."""
    if (
        not parsed_context
        or parsed_context.model_key != "compliance_assessment"
        or not parsed_context.object_id
        or len(query.filters_applied) != 1
        or not query.filters_applied[0].startswith("scoped to current")
    ):
        return None
    from django.apps import apps

    ComplianceAssessment = apps.get_model("core", "ComplianceAssessment")
    return (
        scope.queryset(ComplianceAssessment)
        .select_related("framework")
        .filter(pk=parsed_context.object_id)
        .first()
    )


# --- Due timeline ---


def due_timeline(query, arguments: dict, scope, parsed_context=None) -> dict | None:
    """
    What is late and what comes next, on one axis.

    Read from the query without its date filter: asked what is due this month,
    the answer should not hide what is already late.
    """
    from .orm_query import (
        _Query,
        _build_date_filter,
        _filtered_query,
        _has_field,
        month_date_field,
    )

    model_class = query.model_class
    # the axis is the date the filter reads: expiry dates for what expires
    date_field = month_date_field(arguments["date_filter"], model_class)
    if (
        not date_field
        or not _has_field(model_class, date_field)
        or not _has_field(model_class, "name")
    ):
        return None
    # "overdue" reads the ETA of a model that has one. On the expiry axis of
    # such a model the late ones are the expired, which that filter does not
    # select: they are counted here, and the figure is not a link to them.
    by_overdue_filter = date_field == "eta" or not _has_field(model_class, "eta")
    overdue = _build_date_filter("overdue", model_class) if by_overdue_filter else None
    if by_overdue_filter and not overdue:
        return None
    # A vulnerability is overdue on its SLA due date, whatever its ETA: late
    # and upcoming read on the ETA would contradict the rows of the answer.
    if overdue and overdue.get("field") != date_field:
        return None

    undated = _filtered_query(
        {k: v for k, v in arguments.items() if k != "date_filter"},
        scope,
        parsed_context,
    )
    if not isinstance(undated, _Query):
        return None

    today = timezone.now().date()
    if arguments["date_filter"] == "overdue":
        end = today + timedelta(days=TIMELINE_HORIZON_DAYS)
    else:
        end = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(
            days=1
        )

    late_qs = undated.qs.filter(**{f"{date_field}__lt": today})
    if overdue:
        late_qs = late_qs.filter(overdue["q"])
    next_qs = undated.qs.filter(
        **{f"{date_field}__gte": today, f"{date_field}__lte": end}
    )

    def items(qs, ordering: str) -> list[dict]:
        rows = qs.order_by(ordering, "id").values("id", "name", date_field)
        return [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "date": row[date_field].isoformat(),
            }
            for row in rows[:TIMELINE_ITEMS]
        ]

    late_count, next_count = late_qs.count(), next_qs.count()
    if not late_count and not next_count:
        return None
    return {
        "date_field": date_field,
        "today": today.isoformat(),
        "end": end.isoformat(),
        # whether the query's "overdue" filter lists exactly the late ones
        "overdue_drill": bool(overdue),
        # the most recently missed dates, oldest first
        "overdue": {
            "count": late_count,
            "items": items(late_qs, f"-{date_field}")[::-1],
        },
        "upcoming": {"count": next_count, "items": items(next_qs, date_field)},
    }
