"""
ORM query execution layer for chat tool calling.
Receives structured parameters from LLM tool calls and executes safe,
permission-filtered Django ORM queries.

No regex, no intent detection, no i18n concerns — the LLM handles
natural language understanding in any language.
"""

import structlog
from datetime import timedelta
from typing import Any, NamedTuple

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist, FieldError
from django.db.models import Q, Count
from django.utils import timezone

from .risk_levels import (
    LEVEL_FIELDS,
    known_level_names,
    level_label,
    matrices_for_scenarios,
    resolve_labels_by_matrix,
    resolve_levels_by_matrix,
)

logger = structlog.get_logger(__name__)

# Page size for paginated list results
LIST_PAGE_SIZE = 20
# Threshold to auto-switch list queries to summary + first page
SUMMARY_THRESHOLD = 30


class _Query(NamedTuple):
    """The filtered, permission-scoped queryset of a tool call, before paging."""

    qs: Any
    model_class: Any
    model_name: str
    display_name: str
    url_slug: str
    filters_applied: list[str]
    # choice filters as applied: (argument they came under, field they filter,
    # stored values, the argument's values that resolved to them)
    choices: tuple = ()


def _filtered_query(arguments: dict, scope, parsed_context=None):
    """Resolve the arguments' filters: a _Query, or the result dict that
    explains why a filter matched nothing, or None for an unknown model."""
    from .tools import MODEL_MAP, PARENT_CHILD_MAP

    model_key = arguments.get("model")
    action = arguments.get("action", "list")

    if model_key not in MODEL_MAP:
        return None

    app_label, model_name, display_name, url_slug = MODEL_MAP[model_key]

    try:
        model_class = apps.get_model(app_label, model_name)
    except LookupError:
        return None

    qs = scope.queryset(model_class)
    if model_name == "RiskScenario":
        qs = qs.select_related("risk_assessment__risk_matrix")
    if model_name == "RequirementAssessment":
        # Non-assessable nodes are headings. Progress, the donut and flash mode
        # all ignore them, so counting them here would disagree with the page.
        qs = qs.filter(requirement__assessable=True)

    filters_applied = []
    choices: list[tuple] = []

    # Auto-scope to parent object when page context is available
    if parsed_context and parsed_context.object_id:
        for child_key, fk_field in PARENT_CHILD_MAP.get(parsed_context.model_key, []):
            if child_key == model_key and fk_field:
                qs = qs.filter(**{fk_field: parsed_context.object_id})
                filters_applied.append(f"scoped to current {parsed_context.model_key}")
                break

    # Domain/folder filter
    domain = arguments.get("domain")
    if domain:
        folder_ids = _resolve_domain(domain, scope.folder_ids)
        if folder_ids:
            if model_name == "Folder":
                qs = qs.filter(id__in=folder_ids)
            elif hasattr(model_class, "folder_id"):
                qs = qs.filter(folder_id__in=folder_ids)
            elif hasattr(model_class, "compliance_assessment"):
                qs = qs.filter(compliance_assessment__folder_id__in=folder_ids)
            else:
                # No folder to filter on — say so rather than silently widening
                folder_ids = []
        if folder_ids:
            filters_applied.append(f"domain = {domain}")
        else:
            # Domain not found — return empty result rather than unfiltered
            return {
                "model_name": model_name,
                "display_name": display_name,
                "url_slug": url_slug,
                "query_type": action,
                "filters_applied": [f"domain = {domain} (not found)"],
                "total_count": 0,
                "objects": [],
            }

    # Choice-field filters. All accept several values so a question like
    # "non-compliant or partially compliant" is one authoritative count rather
    # than two counts the model has to add up itself.
    # Severity is resolved per model: Incident's 1..6 is not core.Severity's -1..4.
    for field in (
        "status",
        "treatment",
        "result",
        "priority",
        "category",
        "effort",
        "severity",
    ):
        raw = arguments.get(field)
        if raw is None or raw == "":
            continue
        # a value the named field does not know may be one of another choice
        # field's ("category: primary" is an asset's type); never drop a filter
        # silently, which would answer with the unfiltered set
        matched: dict[str, list] = {}
        given: dict[str, list] = {}
        for candidate in _as_list(raw):
            resolved = (
                (field, _resolve_choice_value(model_class, field, candidate))
                if _has_field(model_class, field)
                else (field, None)
            )
            if resolved[1] is None:
                resolved = _resolve_on_other_choice_field(
                    model_class, field, candidate, scope
                )
            if resolved and resolved[1] is not None:
                values = matched.setdefault(resolved[0], [])
                if resolved[1] not in values:
                    values.append(resolved[1])
                    given.setdefault(resolved[0], []).append(candidate)
        if not matched:
            return _unresolved_filter_result(
                model_class,
                field,
                raw,
                model_name,
                display_name,
                url_slug,
                action,
                filters_applied,
                scope,
            )
        for name, values in matched.items():
            qs = qs.filter(**{f"{name}__in": values})
            labels = [_choice_label(model_class, name, v) for v in values]
            filters_applied.append(f"{name} = {' or '.join(labels)}")
            choices.append((field, name, values, given[name]))

    # Negation: "not active" excludes rather than listing every other status
    excluded = arguments.get("exclude_status")
    if excluded and _has_field(model_class, "status"):
        values = [
            v
            for v in (
                _resolve_choice_value(model_class, "status", c)
                for c in _as_list(excluded)
            )
            if v is not None
        ]
        if not values:
            return _unresolved_filter_result(
                model_class,
                "status",
                excluded,
                model_name,
                display_name,
                url_slug,
                action,
                filters_applied,
                scope,
            )
        qs = qs.exclude(status__in=values)
        labels = [_choice_label(model_class, "status", v) for v in values]
        filters_applied.append(f"status is not {' or '.join(labels)}")

    # Objects related to a named one, through any relation of the model
    linked_to = arguments.get("linked_to")
    if linked_to:
        link_q = _linked_to_q(model_class, str(linked_to).strip(), scope)
        if link_q is None:
            return {
                "model_name": model_name,
                "display_name": display_name,
                "url_slug": url_slug,
                "query_type": action,
                "filters_applied": filters_applied
                + [f"linked to '{linked_to}' (unknown)"],
                "total_count": 0,
                "objects": [],
                "note": f"No object named '{linked_to}' is related to {display_name}. "
                "Valid values: the exact name or ref_id of a related object.",
            }
        qs = qs.filter(link_q).distinct()
        filters_applied.append(f"linked to '{linked_to}'")

    # Risk level — resolved against the risk matrix wording
    risk_level = arguments.get("risk_level")
    if risk_level and model_name == "RiskScenario":
        level_scope = arguments.get("risk_level_scope") or "current"
        level_field = LEVEL_FIELDS.get(level_scope, "current_level")
        terms = _as_list(risk_level)
        matrices = matrices_for_scenarios(qs)
        # a bar of a breakdown names a label as displayed: it selects that
        # label alone, where a term of the user is matched loosely
        resolve = (
            resolve_labels_by_matrix
            if arguments.get("risk_level_exact") is True
            else resolve_levels_by_matrix
        )
        per_matrix: dict[str, set[int]] = {}
        for term in terms:
            for matrix_id, levels in resolve(term, matrices).items():
                per_matrix.setdefault(matrix_id, set()).update(levels)
        wanted = " or ".join(str(t) for t in terms)
        if per_matrix:
            level_q = Q()
            for matrix_id, levels in per_matrix.items():
                level_q |= Q(
                    risk_assessment__risk_matrix_id=matrix_id,
                    **{f"{level_field}__in": sorted(levels)},
                )
            qs = qs.filter(level_q)
            filters_applied.append(f"{level_scope} risk level = {wanted}")
        else:
            known = known_level_names(matrices)
            return {
                "model_name": model_name,
                "display_name": display_name,
                "url_slug": url_slug,
                "query_type": action,
                "filters_applied": filters_applied
                + [f"{level_scope} risk level = {wanted} (unknown)"],
                "total_count": 0,
                "objects": [],
                "note": (
                    f"'{wanted}' is not a level of the risk matrix in use. "
                    f"Levels available: {', '.join(known)}."
                    if known
                    else f"'{wanted}' is not a level of the risk matrix in use."
                ),
            }

    # Date filter
    date_filter = arguments.get("date_filter")
    if date_filter:
        date_q = _build_date_filter(date_filter, model_class)
        if date_q:
            qs = qs.filter(date_q["q"])
            filters_applied.append(date_q["label"])

    # Generic relationship filters — derived from model metadata. Small models
    # also put an object's name here ("production_line_control"): that is a
    # link to it. Anything else is reported, never silently dropped.
    for key, negate in (("has_related", False), ("has_no_related", True)):
        for rel_name in arguments.get(key, []):
            if _is_valid_relation(model_class, rel_name):
                qs = qs.filter(**{f"{rel_name}__isnull": negate})
                if not negate:
                    qs = qs.distinct()
                filters_applied.append(f"{'no' if negate else 'has'} {rel_name}")
                continue
            name = str(rel_name).replace("_", " ").strip()
            link_q = _linked_to_q(model_class, name, scope)
            if link_q is None:
                relations = sorted(
                    f.name
                    for f in model_class._meta.get_fields()
                    if f.is_relation and not f.auto_created
                )
                return {
                    "model_name": model_name,
                    "display_name": display_name,
                    "url_slug": url_slug,
                    "query_type": action,
                    "filters_applied": filters_applied
                    + [f"{key} {rel_name} (unknown)"],
                    "total_count": 0,
                    "objects": [],
                    "note": f"'{rel_name}' is neither a relation of {display_name} "
                    f"nor the name of a related object. Valid values: {', '.join(relations)}.",
                }
            qs = (qs.exclude(link_q) if negate else qs.filter(link_q)).distinct()
            filters_applied.append(f"{'not ' if negate else ''}linked to '{name}'")

    # Compound relation filter — filter on properties of related objects
    related_filter = arguments.get("related_filter")
    if related_filter and isinstance(related_filter, dict):
        rf_q = _build_related_filter(related_filter, model_class)
        if rf_q:
            try:
                qs = qs.filter(rf_q["q"]).distinct()
            except FieldError:
                relation = related_filter["relation"]
                target = model_class._meta.get_field(relation).related_model
                fields = [f.name for f in target._meta.concrete_fields if f.choices]
                return {
                    "model_name": model_name,
                    "display_name": display_name,
                    "url_slug": url_slug,
                    "query_type": action,
                    "filters_applied": filters_applied + [f"{rf_q['label']} (unknown)"],
                    "total_count": 0,
                    "objects": [],
                    "note": f"'{related_filter['condition']}' does not apply to {relation}. "
                    f"Their fields with values: {', '.join(fields) or 'none'}.",
                }
            filters_applied.append(rf_q["label"])

    # Text search — also searches through related object names (e.g., framework name)
    search = arguments.get("search")
    if search:
        search_q = Q()
        if hasattr(model_class, "name"):
            search_q |= Q(name__icontains=search)
        if hasattr(model_class, "description"):
            search_q |= Q(description__icontains=search)
        if hasattr(model_class, "ref_id"):
            search_q |= Q(ref_id__icontains=search)
        # Search through FK names for richer matching
        if hasattr(model_class, "framework"):
            search_q |= Q(framework__name__icontains=search)
        # and the curated relations shown with each object ("critical" is a tier)
        for field_name, _ in SERIALIZED_RELATIONS.get(model_name, ()):
            target = model_class._meta.get_field(field_name).related_model
            if _has_field(target, "name"):
                search_q |= Q(
                    **{
                        f"{field_name}__in": scope.queryset(target).filter(
                            name__icontains=search
                        )
                    }
                )
        # nameless objects are named by what they point to ("A.7.6" is a requirement)
        if not _has_field(model_class, "name"):
            for rel in model_class._meta.concrete_fields:
                if not rel.many_to_one or rel.related_model._meta.label == "iam.Folder":
                    continue
                for field in ("name", "ref_id"):
                    if _has_field(rel.related_model, field):
                        search_q |= Q(**{f"{rel.name}__{field}__icontains": search})
        if search_q:
            matched = qs.filter(search_q).distinct()
            # nothing carries the text: it may name a related object ("assessments of Acme")
            link_q = (
                None if matched.exists() else _linked_to_q(model_class, search, scope)
            )
            if link_q is not None:
                qs = qs.filter(link_q).distinct()
                filters_applied.append(f"linked to '{search}'")
            else:
                qs = matched
                filters_applied.append(f"search = '{search}'")

    return _Query(
        qs,
        model_class,
        model_name,
        display_name,
        url_slug,
        filters_applied,
        tuple(choices),
    )


def execute_tool_query(arguments: dict, scope, parsed_context=None) -> dict | None:
    """
    Execute a structured query from tool call arguments.

    arguments keys:
        model (required): e.g. "applied_control", "asset", "risk_scenario"
        action (required): "list", "count", "summary"
        domain: folder/domain name filter
        status, treatment, result: status-like filters
        priority, category, effort, severity: categorization filters
        risk_level, risk_level_scope: risk scenario rating filters
        date_filter: "overdue", "due_this_month", "expiring_this_month", "created_recently"
        search: text search in name/description/ref_id
        page: page number (default 1)

    scope: ReadScope — every row returned is one the user could read via the API.

    parsed_context: optional ParsedContext from page_context.py — when provided,
        queries are auto-scoped to the parent object (e.g., risk scenarios for
        a specific risk assessment).
    """
    query = _filtered_query(arguments, scope, parsed_context)
    if not isinstance(query, _Query):
        return query
    result = _paged_result(query, arguments, scope)
    from .widget_data import TIMELINE_FILTERS, widget_data

    # An empty answer has no card, but for a due date: nothing due this month
    # must not hide what is already late.
    if result["total_count"] or arguments.get("date_filter") in TIMELINE_FILTERS:
        result.update(widget_data(query, arguments, scope, parsed_context))
    return result


def _paged_result(query: _Query, arguments: dict, scope) -> dict:
    """Count, summarise or list a filtered query, one page at a time."""
    qs, model_class, model_name, display_name, url_slug, filters_applied, _ = query
    action = arguments.get("action", "list")

    total_count = qs.count()
    try:
        page = int(arguments.get("page", 1) or 1)
    except TypeError, ValueError:
        page = 1

    # Pagination — always applied
    total_pages = max(1, (total_count + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * LIST_PAGE_SIZE

    pagination = {
        "page": page,
        "page_size": LIST_PAGE_SIZE,
        "total_pages": total_pages,
        "has_more": offset + LIST_PAGE_SIZE < total_count,
    }

    # Pages are cut from a fixed order: without one the database may return
    # the same row on two pages. Only for the rows: an ordering would join the
    # GROUP BY of the breakdowns.
    listed = qs.order_by(*_listing_order(qs, model_class))

    # A small count or summary also carries its items: models pick "count" or
    # "summary" for "which X are Y?" and the answer then has no names to give.
    if action in ("count", "summary") and 0 < total_count <= LIST_PAGE_SIZE:
        result = _build_summary(
            qs,
            model_class,
            model_name,
            display_name,
            url_slug,
            filters_applied,
            total_count,
        )
        result["objects"] = _serialize_objects(listed, model_class, model_name, scope)
        result["query_type"] = "summary_with_list"
        result.update(pagination)
        return result

    # Execute based on action
    if action == "summary":
        result = _build_summary(
            qs,
            model_class,
            model_name,
            display_name,
            url_slug,
            filters_applied,
            total_count,
        )
        result.update(pagination)
        return result

    if action == "count":
        result = {
            "model_name": model_name,
            "display_name": display_name,
            "url_slug": url_slug,
            "query_type": "count",
            "filters_applied": filters_applied,
            "total_count": total_count,
            "objects": [],
        }
        result.update(pagination)
        if total_count > 0:
            summary = _build_summary(
                qs,
                model_class,
                model_name,
                display_name,
                url_slug,
                filters_applied,
                total_count,
            )
            result["summary"] = summary.get("summary", {})
            result["breakdowns"] = summary.get("breakdowns", [])
        return result

    # List query — always paginated, include summary on first page of large sets
    objects = _serialize_objects(
        listed[offset : offset + LIST_PAGE_SIZE], model_class, model_name, scope
    )

    if total_count > SUMMARY_THRESHOLD and page == 1:
        result = _build_summary(
            qs,
            model_class,
            model_name,
            display_name,
            url_slug,
            filters_applied,
            total_count,
        )
        result["objects"] = objects
        result["query_type"] = "summary_with_list"
        result.update(pagination)
        return result

    result = {
        "model_name": model_name,
        "display_name": display_name,
        "url_slug": url_slug,
        "query_type": "list",
        "filters_applied": filters_applied,
        "total_count": total_count,
        "objects": objects,
    }
    result.update(pagination)
    return result


def _stable_order(model_class) -> tuple[str, ...]:
    """Creation order, as lists read today, with the id to settle equal dates."""
    return ("created_at", "id") if _has_field(model_class, "created_at") else ("id",)


def _listing_order(qs, model_class) -> tuple:
    """The order the rows are already read in, or creation order, ending on the
    id: a model's default ordering alone (a date, a rank) leaves ties."""
    current = tuple(qs.query.order_by) or (
        tuple(model_class._meta.ordering) if qs.query.default_ordering else ()
    )
    order = current or _stable_order(model_class)
    return order if "id" in order or "pk" in order else (*order, "id")


def format_query_result(result: dict) -> str:
    """Format a query result dict into a context string for the LLM."""
    if not result:
        return ""

    parts = []
    display = result["display_name"]
    total = result["total_count"]
    filters = result.get("filters_applied", [])

    filter_desc = f" (filters: {', '.join(filters)})" if filters else ""

    if result["query_type"] == "count":
        parts.append(f"[Query Result] Count of {display}{filter_desc}: {total}")
        if result.get("summary"):
            for key, value in result["summary"].items():
                parts.append(f"  {key}: {value}")

    elif result["query_type"] == "summary":
        parts.append(f"[Query Result] Summary of {display}{filter_desc}")
        parts.append(f"Total: {total}")
        if result.get("summary"):
            for key, value in result["summary"].items():
                parts.append(f"  {key}: {value}")

    elif result["query_type"] == "summary_with_list":
        parts.append(f"[Query Result] {display}{filter_desc}: {total} total")
        if result.get("summary"):
            parts.append("Breakdown:")
            for key, value in result["summary"].items():
                parts.append(f"  {key}: {value}")
        if result.get("objects"):
            page = result.get("page", 1)
            total_pages = result.get("total_pages", 1)
            parts.append(
                f"\nShowing page {page} of {total_pages} ({len(result['objects'])} items):"
            )
            parts.extend(
                _format_object_lines(result["objects"], result.get("url_slug", ""))
            )
        if result.get("has_more"):
            parts.append(
                '\n(User can ask for "next page" or "page N" to see more, or narrow down with filters)'
            )

    elif result["query_type"] == "list":
        page = result.get("page", 1)
        total_pages = result.get("total_pages", 1)
        has_more = result.get("has_more", False)
        if total_pages > 1:
            parts.append(
                f"[Query Result] {display}{filter_desc}: {total} total "
                f"(page {page}/{total_pages})"
            )
        else:
            parts.append(f"[Query Result] {display}{filter_desc}: {total} total")
        parts.extend(
            _format_object_lines(result["objects"], result.get("url_slug", ""))
        )
        if has_more:
            parts.append('\n(User can ask for "next page" or "page N" to see more)')

    if result.get("note"):
        parts.append(result["note"])

    return "\n".join(parts)


# --- Internal helpers ---


def _unresolved_filter_result(
    model_class,
    field_name: str,
    value,
    model_name: str,
    display_name: str,
    url_slug: str,
    action: str,
    filters_applied: list[str],
    scope,
) -> dict:
    """Empty result for an unrecognised filter value — never the unfiltered set."""
    if _has_field(model_class, field_name):
        labels = [
            str(label)
            for _, label in (model_class._meta.get_field(field_name).flatchoices or [])
        ]
        note = f"'{value}' is not a valid {field_name} for {display_name}."
        if labels:
            note += f" Valid values: {', '.join(labels)}."
    else:
        fields = "; ".join(
            [
                f"{f.name}: {', '.join(str(label) for _, label in f.flatchoices)}"
                for f in model_class._meta.concrete_fields
                # a vocabulary, not a catalogue (countries, currencies)
                if f.choices and len(f.flatchoices) <= 20
            ]
            + [
                f"{lookup.removesuffix('__name')}: {', '.join(names)}"
                for lookup, names in _named_values(model_class, scope).items()
            ]
        )
        note = f"{display_name} have no {field_name}, and '{value}' is no value of their other fields."
        if fields:
            note += f" Valid values: {fields}."
    return {
        "model_name": model_name,
        "display_name": display_name,
        "url_slug": url_slug,
        "query_type": action,
        "filters_applied": filters_applied + [f"{field_name} = {value} (unknown)"],
        "total_count": 0,
        "objects": [],
        "note": note,
    }


def _as_list(value) -> list:
    """Accept a scalar, a list, or a comma-separated string from the model."""
    if isinstance(value, (list, tuple, set)):
        return [v for v in value if v not in (None, "")]
    if isinstance(value, str) and "," in value:
        return [v.strip() for v in value.split(",") if v.strip()]
    return [value]


def _choice_label(model_class, field_name: str, value) -> str:
    try:
        labels = dict(model_class._meta.get_field(field_name).choices or [])
    except Exception:
        labels = {}
    return str(labels.get(value, value))


def _resolve_choice_value(model_class, field_name: str, value):
    """Match a stored value (3, "3") or its label ("high"); None if neither."""
    try:
        field = model_class._meta.get_field(field_name)
    except Exception:
        return None

    choices = list(field.choices or [])
    if not choices:
        try:
            return int(value)
        except TypeError, ValueError:
            return None

    for stored, label in choices:
        if value == stored or str(value).strip() == str(stored):
            return stored
        if str(value).strip().casefold() == str(label).strip().casefold():
            return stored

    logger.info(
        "Dropping unresolvable %s value for %s: %r",
        field_name,
        model_class.__name__,
        value,
    )
    return None


def _linked_to_q(model_class, name: str, scope):
    """Q matching objects related to a readable object named or ref'd `name`,
    through any relation of the model; None when no such object exists."""
    Folder = apps.get_model("iam", "Folder")
    q, found = Q(), False
    for rel in model_class._meta.get_fields():
        target = getattr(rel, "related_model", None)
        if not rel.is_relation or target is None or target is Folder:
            continue
        match = Q()
        for field in ("name", "ref_id"):
            if _has_field(target, field):
                match |= Q(**{f"{field}__iexact": name})
        if not match:
            continue
        # only objects the user can read may select results
        targets = scope.queryset(target).filter(match)
        if targets.exists():
            q |= Q(**{f"{rel.name}__in": targets})
            found = True
    return q if found else None


def _has_field(model_class, field_name: str) -> bool:
    try:
        model_class._meta.get_field(field_name)
        return True
    except FieldDoesNotExist:
        return False


def _named_values(model_class, scope) -> dict[str, list[str]]:
    """Names the curated relations can take ("tier": critical, important...),
    readable ones only, when there are few enough to be a vocabulary."""
    out = {}
    for field_name, _ in SERIALIZED_RELATIONS.get(model_class.__name__, ()):
        field = model_class._meta.get_field(field_name)
        if not field.many_to_one or not _has_field(field.related_model, "name"):
            continue
        names = list(
            scope.queryset(field.related_model).values_list("name", flat=True)[:21]
        )
        if 0 < len(names) <= 20:
            out[f"{field_name}__name"] = names
    return out


def _resolve_on_other_choice_field(model_class, skip: str, value, scope):
    """(field, stored value) when exactly one other choice field, or one curated
    relation's name, has this value or label."""
    wanted = str(value).strip().casefold()
    hits = [
        (lookup, name)
        for lookup, names in _named_values(model_class, scope).items()
        for name in names
        if wanted == name.casefold()
    ] + [
        (f.name, stored)
        for f in model_class._meta.concrete_fields
        if f.choices and f.name != skip
        for stored, label in f.flatchoices
        # a bare number is ambiguous across scales (priority 1 is not severity 1)
        if wanted == str(label).strip().casefold()
        or (isinstance(stored, str) and wanted == stored.casefold())
    ]
    return hits[0] if len({name for name, _ in hits}) == 1 else None


def _is_valid_relation(model_class, field_name: str) -> bool:
    """Check if field_name is a valid M2M or FK relation on the model."""
    try:
        field = model_class._meta.get_field(field_name)
        return field.is_relation
    except Exception:
        logger.info(
            "Ignoring invalid relation '%s' on %s", field_name, model_class.__name__
        )
        return False


def _build_related_filter(related_filter: dict, model_class) -> dict | None:
    """
    Build a Q object for compound relation filters.

    related_filter keys:
        relation: field name of the relation (e.g., "evidences", "applied_controls")
        condition: one of "status_is", "status_not", "overdue", "no_attachment",
                   "result_is", "treatment_is"
        value: value for status_is/status_not/result_is/treatment_is
    """
    relation = related_filter.get("relation")
    condition = related_filter.get("condition")
    value = related_filter.get("value")

    if not relation or not condition:
        return None

    if not _is_valid_relation(model_class, relation):
        return None

    if condition == "status_is" and value:
        return {
            "q": Q(**{f"{relation}__status": value}),
            "label": f"{relation} with status={value}",
        }

    if condition == "status_not" and value:
        return {
            "q": ~Q(**{f"{relation}__status": value}),
            "label": f"{relation} with status!={value}",
        }

    if condition == "overdue":
        from django.utils import timezone

        related_model = model_class._meta.get_field(relation).related_model
        if hasattr(related_model, "overdue_q"):
            return {
                "q": Q(
                    **{
                        f"{relation}__in": related_model.objects.filter(
                            related_model.overdue_q()
                        )
                    }
                ),
                "label": f"{relation} overdue",
            }

        today = timezone.now().date()
        # Try eta first, then expiry_date
        return {
            "q": Q(**{f"{relation}__eta__lt": today})
            | Q(**{f"{relation}__expiry_date__lt": today}),
            "label": f"{relation} overdue",
        }

    if condition == "no_attachment":
        # Specific to evidences → EvidenceRevision.attachment
        return {
            "q": Q(**{f"{relation}__isnull": False})
            & ~Q(**{f"{relation}__revisions__attachment__isnull": False}),
            "label": f"{relation} without attachments",
        }

    if condition == "result_is" and value:
        return {
            "q": Q(**{f"{relation}__result": value}),
            "label": f"{relation} with result={value}",
        }

    if condition == "treatment_is" and value:
        return {
            "q": Q(**{f"{relation}__treatment": value}),
            "label": f"{relation} with treatment={value}",
        }

    return None


def _resolve_domain(domain_name: str, accessible_folder_ids: list[str]) -> list[str]:
    """Resolve a domain/folder name to folder IDs, restricted to accessible folders."""
    from iam.models import Folder

    matching = Folder.objects.filter(
        id__in=accessible_folder_ids,
        name__icontains=domain_name,
    )
    return [str(f.id) for f in matching]


def month_date_field(date_filter: str, model_class) -> str | None:
    """The date a filter reads: what expires is read on its expiry date, what is
    due on its ETA, and a model with only one of the two on the one it has."""
    fields = ("eta", "expiry_date")
    if date_filter == "expiring_this_month":
        fields = fields[::-1]
    return next((field for field in fields if hasattr(model_class, field)), None)


def _build_date_filter(date_filter: str, model_class) -> dict | None:
    """Build a Q object for date-based filtering."""
    now = timezone.now()

    if date_filter == "overdue":
        if hasattr(model_class, "overdue_q"):
            # Model defines its own "overdue" from a due date (e.g. the SLA)
            return {"q": model_class.overdue_q(), "label": "overdue (due date passed)"}
        if hasattr(model_class, "eta_missed_q"):
            # Model defines its own "overdue" logic
            return {
                "q": model_class.eta_missed_q(),
                "label": "overdue (ETA missed)",
                "field": "eta",
            }
        # "field": the date the filter reads, for the timeline to tell whether
        # it lists what is late on its axis
        for field, label in (
            ("eta", "overdue (ETA passed)"),
            ("expiry_date", "expired"),
            ("end_date", "past end date"),
        ):
            if hasattr(model_class, field):
                return {
                    "q": Q(**{f"{field}__lt": now.date()}),
                    "label": label,
                    "field": field,
                }

    elif date_filter in ("due_this_month", "expiring_this_month"):
        end_of_month = (now.replace(day=28) + timedelta(days=4)).replace(
            day=1
        ) - timedelta(days=1)
        field = month_date_field(date_filter, model_class)
        if field:
            return {
                "q": Q(
                    **{
                        f"{field}__gte": now.date(),
                        f"{field}__lte": end_of_month.date(),
                    }
                ),
                "label": "due this month" if field == "eta" else "expiring this month",
            }

    elif date_filter == "created_recently":
        week_ago = now - timedelta(days=7)
        return {"q": Q(created_at__gte=week_ago), "label": "created in the last 7 days"}

    return None


_LINE_SKIP = {"id", "name", "ref_id", "description"}
_FIELD_LABELS = {
    "folder": "domain",
    "inherent_risk_level": "inherent_risk",
    "current_risk_level": "current_risk",
    "residual_risk_level": "residual_risk",
}

# Relations shown with each object, where typical questions need them
# ("supporting assets of X", "critical vendors"). model name -> (field, label).
SERIALIZED_RELATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "Asset": (("parent_assets", "supports"), ("child_assets", "supported_by")),
    "Entity": (("tier", "tier"),),
    "EntityAssessment": (("entity", "entity"),),
}


def _format_object_lines(objects: list[dict], url_slug: str = "") -> list[str]:
    """Format a list of serialized objects into display lines with markdown links."""
    from django.conf import settings

    base_url = getattr(settings, "CISO_ASSISTANT_URL", "").rstrip("/")

    lines = []
    for obj in objects:
        name = obj.get("name", "Unnamed")
        ref_id = obj.get("ref_id", "")

        # Build a markdown link for the object name (full URL so sanitize-html allows it)
        if url_slug and obj.get("id") and base_url:
            display = f"[{ref_id}] {name}" if ref_id else name
            name_part = f"[{display}]({base_url}/{url_slug}/{obj['id']})"
        else:
            name_part = f"[{ref_id}] {name}" if ref_id else name

        # every field the serializer chose, so a new one needs no change here
        extras = [
            f"{_FIELD_LABELS.get(key, key)}={value}"
            for key, value in obj.items()
            if key not in _LINE_SKIP and value not in (None, "", [])
        ]

        line = f"  - {name_part}"
        if extras:
            line += f" ({', '.join(extras)})"
        if obj.get("description"):
            line += f"\n    {obj['description']}"
        lines.append(line)
    return lines


def _serialize_objects(queryset, model_class, model_name: str, scope) -> list[dict]:
    """Serialize queryset objects into dicts for the LLM context."""
    choice_fields = [
        f
        for f in model_class._meta.concrete_fields
        if f.choices and f.name != "priority"
    ]
    objects = []
    for obj in queryset:
        data = {
            "id": str(obj.id),
            "name": str(obj),
        }

        if hasattr(obj, "ref_id") and obj.ref_id:
            data["ref_id"] = obj.ref_id

        if hasattr(obj, "description") and obj.description:
            desc = obj.description
            data["description"] = desc[:200] + "..." if len(desc) > 200 else desc

        # every choice field, from the model's own metadata (status, result,
        # type, conclusion...), with its display label
        for field in choice_fields:
            value = getattr(obj, field.attname)
            if value not in (None, ""):
                data[field.name] = str(dict(field.flatchoices).get(value, value))
        if hasattr(obj, "priority") and obj.priority:
            data["priority"] = f"P{obj.priority}"

        # Dates
        if hasattr(obj, "eta") and obj.eta:
            data["eta"] = str(obj.eta)
        if hasattr(obj, "expiry_date") and obj.expiry_date:
            data["expiry_date"] = str(obj.expiry_date)

        # Risk levels, labelled with the matrix wording rather than the index
        if model_name == "RiskScenario":
            matrix = getattr(getattr(obj, "risk_assessment", None), "risk_matrix", None)
            for level_scope, level_field in LEVEL_FIELDS.items():
                level = getattr(obj, level_field, None)
                if level is not None and level >= 0:
                    data[f"{level_scope}_risk_level"] = level_label(matrix, level)

        for field_name, label in SERIALIZED_RELATIONS.get(model_name, ()):
            related = _readable_related(obj, field_name, scope)
            if related:
                data[label] = related

        # Folder
        if hasattr(obj, "folder") and obj.folder:
            data["folder"] = str(obj.folder)

        objects.append(data)

    return objects


def _readable_related(obj, field_name: str, scope) -> str:
    """Names of the related objects the user can read; others are not named."""
    value = getattr(obj, field_name, None)
    if value is None:
        return ""
    if hasattr(value, "all"):  # many-to-many or reverse relation
        rows = scope.queryset(value.model).filter(
            pk__in=value.values_list("pk", flat=True)
        )
    else:
        rows = scope.queryset(type(value)).filter(pk=value.pk)
    return ", ".join(sorted(str(r) for r in rows))


def _choice_breakdown(qs, model_class, field: str, order_by: str) -> dict:
    """Count per value of a choice field, keyed by the human label."""
    try:
        labels = dict(model_class._meta.get_field(field).choices or [])
    except Exception:
        labels = {}
    # the value settles equal counts: the bars keep their order on any database
    ordering = (order_by,) if order_by.lstrip("-") == field else (order_by, field)
    counts = qs.values(field).annotate(count=Count("id")).order_by(*ordering)
    breakdown = {}
    for item in counts:
        if not item["count"]:
            continue
        value = item[field]
        label = labels.get(value) or value or "--"
        breakdown[str(label)] = breakdown.get(str(label), 0) + item["count"]
    return breakdown


def _risk_level_breakdowns(qs) -> dict:
    """Count risk scenarios per level label, highest level first, per scope."""
    matrices = {str(m.id): m for m in matrices_for_scenarios(qs)}
    if not matrices:
        return {}

    breakdowns = {}
    for scope, level_field in LEVEL_FIELDS.items():
        counts = qs.values("risk_assessment__risk_matrix_id", level_field).annotate(
            count=Count("id")
        )
        buckets: dict[str, list] = {}
        for item in counts:
            level = item[level_field]
            matrix = matrices.get(str(item["risk_assessment__risk_matrix_id"]))
            label = level_label(matrix, level)
            bucket = buckets.setdefault(label, [level if level is not None else -1, 0])
            bucket[0] = max(bucket[0], level if level is not None else -1)
            bucket[1] += item["count"]

        if not buckets or set(buckets) == {"--"}:
            continue
        breakdowns[f"{scope.capitalize()} risk level breakdown"] = {
            label: count
            for label, (_, count) in sorted(
                buckets.items(), key=lambda kv: kv[1][0], reverse=True
            )
        }
    return breakdowns


def _drill_filter(model_class, field: str, label: str) -> dict | None:
    """Query arguments selecting one bar of a breakdown; None when no filter can."""
    if label == "--" or field == "folder":
        # a domain filter matches by name fragment: it could select more than the bar
        return None
    if field.endswith("_risk_level"):
        return {
            "risk_level": [label],
            "risk_level_scope": field.removesuffix("_risk_level"),
            # the label as displayed, not a term to match across matrices
            "risk_level_exact": True,
        }
    if field == "type":
        # an asset's type is reached through the category filter
        return {"category": [label]}
    try:
        choices = model_class._meta.get_field(field).flatchoices or []
    except FieldDoesNotExist:
        choices = []
    # the stored value, so the filter survives a change of language
    stored = next((value for value, text in choices if str(text) == label), label)
    return {field: [stored]}


def _build_summary(
    qs, model_class, model_name, display_name, url_slug, filters_applied, total_count
) -> dict:
    """Build a summary/breakdown of the queryset."""
    # A filter through a relation joins one row per related object, and
    # distinct() does not reach a GROUP BY count: count each object once.
    qs = model_class.objects.filter(pk__in=qs.order_by().values("pk"))
    summary = {}
    # (summary title, field it breaks down), in display order
    fields: list[tuple[str, str]] = []

    for field, title, order_by in (
        ("status", "Status breakdown", "-count"),
        ("treatment", "Treatment breakdown", "-count"),
        ("result", "Result breakdown", "-count"),
        ("priority", "Priority breakdown", "priority"),
        ("severity", "Severity breakdown", "-severity"),
    ):
        if not hasattr(model_class, field):
            continue
        breakdown = _choice_breakdown(qs, model_class, field, order_by)
        if breakdown:
            summary[title] = breakdown
            fields.append((title, field))

    if hasattr(model_class, "category"):
        cat_counts = (
            qs.values("category")
            .annotate(count=Count("id"))
            .order_by("-count", "category")
        )
        if cat_counts:
            summary["Category breakdown"] = {
                (item["category"] or "--"): item["count"] for item in cat_counts
            }
            fields.append(("Category breakdown", "category"))

    if hasattr(model_class, "type") and model_name == "Asset":
        type_counts = (
            qs.values("type").annotate(count=Count("id")).order_by("-count", "type")
        )
        if type_counts:
            summary["Type breakdown"] = {
                (item["type"] or "--"): item["count"] for item in type_counts
            }
            fields.append(("Type breakdown", "type"))

    if model_name == "RiskScenario":
        risk_levels = _risk_level_breakdowns(qs)
        summary.update(risk_levels)
        # "Current risk level breakdown" -> current_risk_level
        fields.extend(
            (title, f"{title.split()[0].lower()}_risk_level") for title in risk_levels
        )

    if hasattr(model_class, "folder"):
        folder_counts = (
            qs.values("folder__name")
            .annotate(count=Count("id"))
            .order_by("-count", "folder__name")[:10]
        )
        if folder_counts:
            summary["By domain (top 10)"] = {
                (item["folder__name"] or "--"): item["count"] for item in folder_counts
            }
            fields.append(("By domain (top 10)", "folder"))

    return {
        "model_name": model_name,
        "display_name": display_name,
        "url_slug": url_slug,
        "query_type": "summary",
        "filters_applied": filters_applied,
        "total_count": total_count,
        "objects": [],
        "summary": summary,
        # the same counts as lists, for the UI: JSON object keys carry no order
        "breakdowns": [
            {
                "field": field,
                "items": [
                    [str(label), count, _drill_filter(model_class, field, str(label))]
                    for label, count in summary[title].items()
                ],
            }
            for title, field in fields
        ],
    }
