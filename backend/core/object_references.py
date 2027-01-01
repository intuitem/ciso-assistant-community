"""Questions that point at an object already in the platform."""

import uuid

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Q

#: Widening this widens what a requester may enumerate.
REFERENCEABLE = {
    "applied_control": {"model": "core.AppliedControl", "label": "name"},
    "asset": {"model": "core.Asset", "label": "name"},
    "risk_scenario": {"model": "core.RiskScenario", "label": "name"},
    "vulnerability": {"model": "core.Vulnerability", "label": "name"},
    "perimeter": {"model": "core.Perimeter", "label": "name"},
    "entity": {"model": "tprm.Entity", "label": "name"},
    "solution": {
        "model": "tprm.Solution",
        "label": "name",
        "folder": "provider_entity__folder",
    },
    "project": {"model": "pmbok.Project", "label": "name"},
    "processing": {"model": "privacy.Processing", "label": "name"},
}

FILTER_KEYS = {"asset_type", "filtering_labels", "folder"}


class ReferenceError_(Exception):
    """`code` goes in the response, `detail` in the log — never exception text."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def config_for(question):
    config = question.config if isinstance(question.config, dict) else {}
    key = config.get("model")
    entry = REFERENCEABLE.get(key)
    if entry is None:
        raise ReferenceError_(
            "unknownReferenceModel", f"unknown reference model '{key}'"
        )
    return key, entry, bool(config.get("multiple"))


def _label_names(labels):
    """Label ids to names; a name, or an id no label has, is left as it is."""
    from core.models import FilteringLabel

    values = labels if isinstance(labels, list) else [labels]
    ids = set()
    for value in values:
        try:
            ids.add(str(uuid.UUID(str(value).strip())))
        except ValueError:
            continue
    if not ids:
        return labels
    names = {
        str(pk): label
        for pk, label in FilteringLabel.objects.filter(id__in=ids).values_list(
            "id", "label"
        )
    }
    return [names.get(str(value).strip().lower(), value) for value in values]


def exportable_question_config(config):
    """The question config as exported: a local folder id does not travel, and
    a label id leaves as the label's name."""
    if not isinstance(config, dict):
        return config
    filters = config.get("filters")
    if not isinstance(filters, dict):
        return config
    kept = {key: value for key, value in filters.items() if key != "folder"}
    if kept.get("filtering_labels"):
        kept["filtering_labels"] = _label_names(kept["filtering_labels"])
    if kept:
        return {**config, "filters": kept}
    return {key: value for key, value in config.items() if key != "filters"}


def strip_export_folder_filters(objects):
    """Remove `filters.folder` from every question of a library object dict."""
    if not isinstance(objects, dict):
        return

    def strip_owner(owner):
        if not isinstance(owner, dict):
            return
        questions = owner.get("questions")
        if not isinstance(questions, dict):
            return
        for question in questions.values():
            if isinstance(question, dict) and "config" in question:
                question["config"] = exportable_question_config(question.get("config"))

    for field, owners_key in (
        ("frameworks", "requirement_nodes"),
        ("quick_forms", "pages"),
    ):
        entries = objects.get(field) or []
        if isinstance(entries, dict):
            entries = [entries]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            owners = entry.get(owners_key) or []
            if isinstance(owners, dict):
                owners = [owners]
            for owner in owners:
                strip_owner(owner)


def _apply_filters(qs, model, path, config):
    """Narrow the candidates with the question's explicit filters: asset type,
    filtering labels and domain. Filters only ever narrow the scoped queryset."""
    from core.models import FilteringLabel
    from iam.models import Folder

    filters = config.get("filters")
    if filters is None:
        return qs
    if not isinstance(filters, dict):
        raise ReferenceError_("invalidReferenceFilter", "filters must be an object")
    unknown_keys = [key for key in filters if key not in FILTER_KEYS]
    if unknown_keys:
        raise ReferenceError_(
            "invalidReferenceFilter", f"unknown filter '{unknown_keys[0]}'"
        )
    if not filters:
        return qs
    asset_type = filters.get("asset_type")
    if asset_type not in (None, ""):
        try:
            field = model._meta.get_field("type")
        except FieldDoesNotExist:
            raise ReferenceError_(
                "invalidReferenceFilter", "filter 'asset_type' needs a type field"
            ) from None
        allowed = {str(choice[0]) for choice in field.choices}
        if str(asset_type) not in allowed:
            raise ReferenceError_(
                "invalidReferenceFilter", f"unknown asset type '{asset_type}'"
            )
        qs = qs.filter(type=str(asset_type))
    labels = filters.get("filtering_labels")
    if labels not in (None, []):
        if not isinstance(labels, list):
            labels = [labels]
        try:
            model._meta.get_field("filtering_labels")
        except FieldDoesNotExist:
            raise ReferenceError_(
                "invalidReferenceFilter",
                "filter 'filtering_labels' needs a filtering_labels field",
            ) from None
        label_ids = set()
        for value in labels:
            text = str(value).strip() if value is not None else ""
            if not text:
                raise ReferenceError_("invalidReferenceFilter", "blank filtering label")
            try:
                uuid.UUID(text)
            except ValueError, AttributeError, TypeError:
                matches = FilteringLabel.objects.filter(label=text)
            else:
                matches = FilteringLabel.objects.filter(Q(id=text) | Q(label=text))
            found = list(matches.values_list("id", flat=True))
            if not found:
                raise ReferenceError_(
                    "invalidReferenceFilter", f"unknown filtering label '{text}'"
                )
            label_ids.update(str(found_id) for found_id in found)
        qs = qs.filter(filtering_labels__id__in=label_ids).distinct()
    folder_ref = filters.get("folder")
    if folder_ref not in (None, ""):
        text = str(folder_ref).strip()
        try:
            uuid.UUID(text)
        except ValueError, AttributeError, TypeError:
            raise ReferenceError_(
                "invalidReferenceFilter", "folder filter expects a folder id"
            ) from None
        folder = Folder.objects.filter(id=text).first()
        if folder is None:
            raise ReferenceError_("invalidReferenceFilter", f"unknown folder '{text}'")
        subtree = folder.get_sub_folders(include_self=True)
        qs = qs.filter(**{f"{path}__in": subtree})
    return qs


def _scoped_queryset(question, entry, folder, user=None, subject=None):
    """What the caller may view, wherever it lives, plus `folder`'s own objects.
    `folder` and its parents only without a caller; the subject's own when the
    picks join it (`config.subject_field`)."""
    from iam.models import RoleAssignment

    config = (
        question.config if isinstance(getattr(question, "config", None), dict) else {}
    )
    model = apps.get_model(entry["model"])
    path = entry.get("folder", "folder")
    qs = model.objects.all()
    joins_subject = config.get("subject_field")
    if user is None or joins_subject:
        base = (joins_subject and getattr(subject, "folder", None)) or folder
        ancestors = [base] + list(base.get_parent_folders())
        qs = qs.filter(**{f"{path}__in": ancestors})
    if path != "folder":
        qs = qs.select_related(path)
    if user is not None:
        viewable = RoleAssignment.get_viewable_object_ids(user, model)
        qs = qs.filter(Q(id__in=viewable) | Q(**{path: folder}))
    return qs, model, path, config


def _queryset(question, entry, folder, user=None, subject=None):
    qs, model, path, config = _scoped_queryset(question, entry, folder, user, subject)
    return _apply_filters(qs, model, path, config)


def options_for(question, folder, search="", limit=50, user=None, subject=None):
    """`config.subject_field` names the subject's relation holding objects of this
    model (a processing's `associated_controls`): those come first, flagged."""
    key, entry, _multiple = config_for(question)
    qs = _queryset(question, entry, folder, user, subject)
    label_field = entry["label"]
    if search:
        qs = qs.filter(**{f"{label_field}__icontains": search})
    config = question.config if isinstance(question.config, dict) else {}
    related = getattr(subject, config.get("subject_field") or "", None)
    # Only a relation to this very model: the name comes from the library.
    ours = (
        qs.filter(pk__in=related.all())
        if getattr(related, "model", None) is qs.model
        else qs.none()
    )
    first = list(ours.order_by(label_field)[:limit])
    rest = qs.exclude(pk__in=[o.pk for o in first]).order_by(label_field)
    results = [{**_row(o, entry), "on_subject": True} for o in first]
    results += [_row(o, entry) for o in rest[: limit - len(first)]]
    return {"model": key, "results": results}


def _row(obj, entry):
    ref_id = getattr(obj, "ref_id", None)
    label = getattr(obj, entry["label"], "") or str(obj)
    folder = obj
    for part in entry.get("folder", "folder").split("__"):
        folder = getattr(folder, part, None)
    return {
        "id": str(obj.id),
        "label": f"{ref_id} - {label}" if ref_id else label,
        "folder": folder.name if folder else None,
    }


def validate_ids(question, folder, ids, user=None, subject=None, existing_ids=None):
    """Reject ids the caller could not have been offered. Filters only limit new
    picks; ids already stored in the answer stay valid while still in scope."""
    _key, entry, multiple = config_for(question)
    if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
        raise ReferenceError_(
            "referenceMustBeListOfIds", "object references must be a list of ids"
        )
    # Parsed before the query: a malformed value reaching a UUID `id__in` lookup raises
    # Django's ValidationError, which callers of this function do not catch.
    for i in ids:
        try:
            uuid.UUID(i)
        except ValueError, AttributeError, TypeError:
            raise ReferenceError_(
                "referenceMustBeListOfIds", f"not a uuid: {i}"
            ) from None
    if not multiple and len(ids) > 1:
        raise ReferenceError_(
            "onlyOneObjectAllowed", "this question accepts a single object"
        )
    if not ids:
        return []
    scope_qs, model, path, config = _scoped_queryset(
        question, entry, folder, user, subject
    )
    found = {str(pk) for pk in scope_qs.filter(id__in=ids).values_list("id", flat=True)}
    unknown = [i for i in ids if i not in found]
    if unknown:
        raise ReferenceError_(
            "unreachableObjectReference", f"unreachable object reference: {unknown[0]}"
        )
    existing = (
        {str(i) for i in existing_ids} if isinstance(existing_ids, list) else set()
    )
    new_ids = [i for i in ids if i not in existing]
    if new_ids:
        offered = {
            str(pk)
            for pk in _apply_filters(scope_qs, model, path, config)
            .filter(id__in=new_ids)
            .values_list("id", flat=True)
        }
        rejected = [i for i in new_ids if i not in offered]
        if rejected:
            raise ReferenceError_(
                "unreachableObjectReference",
                f"unreachable object reference: {rejected[0]}",
            )
    return ids


def labels_for(question, folder, ids, user=None, subject=None):
    """Ids back to labels, scoped like the options: an out-of-reach id stops
    resolving. Filters only limit picking, never how stored answers display."""
    if not ids:
        return []
    _key, entry, _multiple = config_for(question)
    scope_qs, _model, _path, _config = _scoped_queryset(
        question, entry, folder, user, subject
    )
    by_id = {str(o.id): o for o in scope_qs.filter(id__in=ids)}
    return [
        _row(by_id[i], entry) if i in by_id else {"id": i, "label": i, "folder": None}
        for i in ids
    ]


def subject_question_error(quick_form: dict) -> str | None:
    """Why a form document's `subject_question_urn` cannot name a subject, or
    None. It must point at a single-object reference question of the form."""
    urn = str(quick_form.get("subject_question_urn") or "").lower()
    if not urn:
        return None
    for page in quick_form.get("pages") or []:
        for q_urn, question in (page.get("questions") or {}).items():
            if str(q_urn).lower() != urn:
                continue
            question = question or {}
            config = question.get("config") or {}
            if question.get("type") != "object_reference":
                return "subject_question_urn must point at an object reference question"
            if config.get("multiple"):
                return "subject_question_urn must point at a single-object question"
            if config.get("model") not in REFERENCEABLE:
                return "subject_question_urn points at an unknown reference model"
            return None
    return "subject_question_urn does not match any question of the form"
