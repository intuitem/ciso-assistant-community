"""
Typed UI widgets for chat answers.

A widget is built by the platform from a tool result and streamed to the
frontend as a `widget` SSE event, the same way `pending_action` cards are. The
LLM never authors one: it picks the tool, the platform picks the rendering.

Payloads keep ordered data in lists (columns, rows, cells, series), never in
dict keys: they are stored in a JSONField and PostgreSQL jsonb reorders keys.
"""

from .memory import strip_framing_markers

WIDGET_SOURCE = "widget"
# context_refs marker: the widgets are the whole answer and the message content
# is only a transcript of them, kept for the model's history
PLATFORM_ANSWER_SOURCE = "platform_answer"
# context_refs marker of a user message sent by a click on a widget: the query
# that click ran, for a reopened session to run it again
WIDGET_QUERY_SOURCE = "widget_query"

# Keys of a serialized object that are part of the row itself, not a column
_ROW_KEYS = {"id", "name", "ref_id", "description"}

# A chat bubble is narrow: the most telling columns first, the rest dropped
MAX_COLUMNS = 4
# Names in the transcript of a platform answer are cut: it is read on every turn
TRANSCRIPT_NAME_LENGTH = 80
_COLUMN_PRIORITY = (
    "status",
    "result",
    "treatment",
    "priority",
    "severity",
    "current_risk_level",
    "residual_risk_level",
    "inherent_risk_level",
    "eta",
    "expiry_date",
)


def _header(result: dict) -> dict:
    """What every widget of a query shows: what was counted, and how many."""
    url_slug = result.get("url_slug", "")
    return {
        "title": result.get("display_name", ""),
        "list_url": f"/{url_slug}" if url_slug else "",
        "filters": list(result.get("filters_applied", [])),
        "total_count": result.get("total_count", 0),
        # the call's arguments, for the UI to run it again narrowed or paged
        "query": result.get("query") or {},
    }


def stat(result: dict) -> dict | None:
    """The headline number of a count query, or None for any other query."""
    if result.get("query_type") != "count" or not result.get("total_count"):
        return None
    return {"kind": "stat", **_header(result)}


def breakdown(result: dict) -> dict | None:
    """Counts per value of the model's key fields, or None without any."""
    series = [
        {
            "field": entry["field"],
            "items": [_breakdown_item(*item) for item in entry["items"]],
        }
        for entry in result.get("breakdowns") or []
        if entry.get("items")
    ]
    if not series:
        return None
    return {"kind": "breakdown", **_header(result), "series": series}


def _breakdown_item(label, count, drill=None) -> dict:
    item = {"label": str(label), "count": count}
    if drill:
        # arguments that narrow the query to this bar
        item["filter"] = drill
    return item


def risk_matrix(result: dict) -> list[dict]:
    """The scenarios of a query on their risk matrix, one widget per matrix."""
    url_slug = result.get("url_slug", "")
    widgets = []
    for matrix in result.get("risk_matrices") or []:
        scopes = [
            {
                **scope,
                "cells": [
                    {
                        **cell,
                        "items": [
                            {**item, "url": f"/{url_slug}/{item['id']}"}
                            for item in cell["items"]
                        ],
                    }
                    for cell in scope["cells"]
                ],
            }
            for scope in matrix["scopes"]
        ]
        widgets.append(
            {
                "kind": "risk_matrix",
                **_header(result),
                **{k: v for k, v in matrix.items() if k != "scopes"},
                "scopes": scopes,
            }
        )
    return widgets


def audit_card(result: dict) -> dict | None:
    """Progress, result split and score of the audits of a short answer."""
    audits = result.get("audits") or []
    if not audits:
        return None
    header = _header(result)
    if result.get("model_name") != "ComplianceAssessment":
        # the audit of the page, shown above a query on its requirements
        header = {**header, "title": "", "list_url": "", "filters": [], "query": {}}
    return {
        "kind": "audit_card",
        **header,
        "audits": [
            {**audit, "url": f"/compliance-assessments/{audit['id']}"}
            for audit in audits
        ],
    }


def timeline(result: dict) -> dict | None:
    """Late and upcoming due dates of a date-filtered query, on one axis."""
    data = result.get("timeline")
    if not data:
        return None
    url_slug = result.get("url_slug", "")

    def group(key: str) -> dict:
        return {
            "count": data[key]["count"],
            "items": [
                {**item, "url": f"/{url_slug}/{item['id']}"}
                for item in data[key]["items"]
            ],
        }

    return {
        "kind": "timeline",
        **_header(result),
        "date_field": data["date_field"],
        "today": data["today"],
        "end": data["end"],
        "overdue_drill": bool(data.get("overdue_drill")),
        "overdue": group("overdue"),
        "upcoming": group("upcoming"),
    }


def framework_coverage(result: dict) -> dict | None:
    """How many requirements of two frameworks map to each other."""
    coverage = result.get("coverage")
    if not coverage:
        return None
    return {
        "kind": "framework_coverage",
        "frameworks": [
            {key: side[key] for key in ("name", "ref_id", "total", "mapped")}
            for side in coverage["frameworks"]
        ],
    }


def _pick_columns(objects: list[dict]) -> list[str]:
    """Columns with a value in at least one row, most telling first."""
    present: list[str] = []
    for obj in objects:
        for key, value in obj.items():
            if key in _ROW_KEYS or key in present or value in (None, "", []):
                continue
            present.append(key)
    ranked = [key for key in _COLUMN_PRIORITY if key in present]
    ranked += [key for key in present if key not in ranked]
    return ranked[:MAX_COLUMNS]


def object_table(result: dict) -> dict | None:
    """A table of the objects of one query result, or None when it lists none."""
    objects = result.get("objects") or []
    url_slug = result.get("url_slug", "")
    if not objects:
        return None

    columns = _pick_columns(objects)
    rows = []
    for obj in objects:
        object_id = obj.get("id", "")
        rows.append(
            {
                "id": object_id,
                "name": obj.get("name", ""),
                "ref_id": obj.get("ref_id", ""),
                # built here, never by the model: a relative in-app path
                "url": f"/{url_slug}/{object_id}" if url_slug and object_id else "",
                "cells": [_cell(obj.get(column)) for column in columns],
            }
        )

    return {
        "kind": "object_table",
        **_header(result),
        "columns": columns,
        "rows": rows,
        "page": result.get("page", 1),
        "total_pages": result.get("total_pages", 1),
    }


def _cell(value) -> str:
    return "" if value in (None, [], "") else str(value)


# display order: the headline, the pictures, then the rows
_BUILDERS = (stat, risk_matrix, audit_card, timeline, breakdown, object_table)


def widgets_from_query_result(result: dict | None) -> list[dict]:
    """Widgets for a tool result: per query, its number, breakdown and table."""
    if not result:
        return []
    if result.get("type") == "multi_query":
        subs = result.get("results", [])
    elif result.get("type") == "search_library":
        coverage = framework_coverage(result)
        return [coverage] if coverage else []
    elif result.get("type"):
        # proposals have their own rendering
        return []
    else:
        subs = [result]
    widgets: list[dict] = []
    for sub in subs:
        for build in _BUILDERS:
            built = build(sub)
            if isinstance(built, list):
                widgets.extend(built)
            elif built:
                widgets.append(built)
    return widgets


def empty_widget(result: dict) -> dict:
    """Answer of a widget's own query that no longer matches anything."""
    return {"kind": "empty", **_header(result)}


def widget_refs(widgets: list[dict]) -> list[dict]:
    """The widgets as context_refs entries, so a reloaded session shows them."""
    return [{"source": WIDGET_SOURCE, **widget} for widget in widgets]


def platform_transcript(result: dict) -> str:
    """What the widgets of a query showed, in words, for the model's history.

    Never displayed: the UI renders the widgets, in the user's language.
    """
    filters = result.get("filters_applied", [])
    filter_desc = f" (filters: {', '.join(filters)})" if filters else ""
    # The rows by name, in the order displayed: tool routing reads this text
    # alone, and "the second one" has to name something it can search for.
    names = [
        str(obj.get("name") or obj.get("ref_id") or "unnamed")[:TRANSCRIPT_NAME_LENGTH]
        for obj in result.get("objects") or []
    ]
    listed = (
        f" {len(names)} listed, page {result.get('page', 1)} of "
        f"{result.get('total_pages', 1)}, in this order: "
        + "; ".join(f"{rank}. {name}" for rank, name in enumerate(names, 1))
        + "."
        if names
        else ""
    )
    # A plain sentence, not a marker: small models copy the shape of earlier
    # answers, and a copied label would show up in a later text answer.
    # Names come from the database and this text is replayed to the model as
    # its own turn: a name must not open or close a role block there.
    return strip_framing_markers(
        f"Here are the {result.get('display_name', '')}{filter_desc}: "
        f"{result.get('total_count', 0)} in total.{listed}"
    )
