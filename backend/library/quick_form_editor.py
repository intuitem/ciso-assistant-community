"""
Bridge between the library-draft document and the visual editor for quick
forms.

A quick form is stored in the draft as the library-YAML object
({urn, ref_id, name, ..., outcomes_definition, scores_definition, pages}):
pages are a flat ordered list, each page holding `questions` keyed by URN
exactly like a requirement node. The visual editor is the FrameworkBuilder in
its quick-form mode, which speaks the framework editor doc
({framework_meta, nodes, questions, choices}) with pages as one-level nodes.

This module reuses framework_editor for the heavy lifting (URN stability and
minting, question/choice canonicalization) by presenting the quick form as a
pseudo-framework whose requirement_nodes are its pages, then strips the
framework-only vocabulary on the way back.
"""

import copy
from collections import Counter

from core.cel_service import (
    validate_framework_expressions,
    validate_quick_form_expressions,
)
from core.quick_form_ratings import expand_scales, scales_error
from library.builder import BuilderError, rebase_tree
from library.framework_editor import (
    editor_doc_to_framework_object,
    framework_to_editor_doc,
    node_base_urn,
)

# Node-level keys that only make sense on requirement nodes.
FRAMEWORK_ONLY_NODE_KEYS = {
    "assessable",
    "depth",
    "parent_urn",
    "implementation_groups",
    "typical_evidence",
    "importance",
    "display_mode",
    "threats",
    "reference_controls",
    "weight",
}

# Framework-level keys that only make sense on frameworks.
FRAMEWORK_ONLY_META_KEYS = {
    "min_score",
    "max_score",
    "implementation_groups_definition",
    "field_visibility",
    "score_calculation_method",
    "anchor_na_to_target",
    "target_score",
}


def page_base_urn(quick_form_urn: str) -> str:
    quick_form_urn = quick_form_urn.lower()
    if ":quick_form:" in quick_form_urn:
        return quick_form_urn.replace(":quick_form:", ":qf_page:", 1)
    return f"{quick_form_urn}:qf_page"


def quick_form_to_editor_doc(quick_form: dict, *, locale: str = "en") -> dict:
    """Convert a library-YAML quick form object into the editor doc shape."""
    pseudo = {key: value for key, value in quick_form.items() if key != "pages"}
    pseudo["requirement_nodes"] = [
        {**page, "assessable": True, "depth": 1}
        for page in quick_form.get("pages") or []
        if isinstance(page, dict)
    ]
    doc = framework_to_editor_doc(pseudo, locale=locale)
    doc["kind"] = "quick_form"
    doc["framework_meta"]["kind"] = "quick_form"
    doc["framework_meta"]["subject_question_urn"] = (
        quick_form.get("subject_question_urn") or None
    )
    doc["framework_meta"]["use_when"] = quick_form.get("use_when")
    doc["framework_meta"]["on_accept"] = quick_form.get("on_accept") or []
    doc["framework_meta"]["decision_labels"] = quick_form.get("decision_labels") or {}
    doc["framework_meta"]["scales_definition"] = (
        quick_form.get("scales_definition") or []
    )
    for key in FRAMEWORK_ONLY_META_KEYS:
        doc["framework_meta"].pop(key, None)
    return doc


def editor_doc_to_quick_form_object(
    editor_doc: dict, *, existing: dict, urn_map_out: dict | None = None
) -> dict:
    """Convert an editor doc back into the library-YAML quick form object.

    `existing` is the quick form object currently in the draft document; it
    pins the form URN and the set of known page/question/choice URNs.
    """
    form_urn = str(existing.get("urn", "")).lower()
    if not form_urn:
        raise BuilderError("The quick form in the draft has no URN")
    pseudo_existing = {key: value for key, value in existing.items() if key != "pages"}
    pseudo_existing["requirement_nodes"] = list(existing.get("pages") or [])
    for node in editor_doc.get("nodes") or []:
        if node.get("parent_urn"):
            raise BuilderError("Quick form pages cannot be nested")
    urn_map: dict = {}
    result = editor_doc_to_framework_object(
        editor_doc,
        existing=pseudo_existing,
        node_base=page_base_urn(form_urn),
        urn_map_out=urn_map,
    )
    if urn_map_out is not None:
        urn_map_out.update(urn_map)
    pages = []
    for node in result.pop("requirement_nodes", []):
        pages.append(
            {
                key: value
                for key, value in node.items()
                if key not in FRAMEWORK_ONLY_NODE_KEYS
            }
        )
    for key in FRAMEWORK_ONLY_META_KEYS:
        result.pop(key, None)
    meta = editor_doc.get("framework_meta") or {}
    # Absent from the payload means the editor does not model it: keep the
    # document's value (already carried over with the other unknown keys).
    if "subject_question_urn" in meta:
        subject = str(meta.get("subject_question_urn") or "").lower()
        # A question added in this session carries the editor's URN until saved.
        subject = urn_map.get(subject, subject)
        if subject:
            result["subject_question_urn"] = subject
        else:
            result.pop("subject_question_urn", None)
    if "use_when" in meta:
        if meta.get("use_when"):
            result["use_when"] = meta["use_when"]
        else:
            result.pop("use_when", None)
    if "on_accept" in meta:
        if meta.get("on_accept"):
            result["on_accept"] = meta["on_accept"]
        else:
            result.pop("on_accept", None)
    if "decision_labels" in meta:
        if meta.get("decision_labels"):
            result["decision_labels"] = meta["decision_labels"]
        else:
            result.pop("decision_labels", None)
    if "scales_definition" in meta:
        if meta.get("scales_definition"):
            result["scales_definition"] = meta["scales_definition"]
        else:
            result.pop("scales_definition", None)
    # Rules and conditions were rebased onto the saved ids by the framework
    # conversion (pages are its requirement nodes).
    result["pages"] = pages
    return result


QUICK_FORM_ONLY_META_KEYS = {
    "use_when",
    "subject_question_urn",
    "on_accept",
    "decision_labels",
    "scales_definition",
    "scores_definition",
    "outcomes_definition",
    "ref_id_prefix",
}

QUICK_FORM_ONLY_PAGE_KEYS = {"facts", "aggregation", "threats", "reference_controls"}


def _rebased_items(items: list, old_base: str, new_base: str) -> list:
    items = copy.deepcopy(items or [])
    taken = {str(item.get("urn", "")).lower() for item in items}
    index = 0
    for item in items:
        if not item.get("urn"):
            while f"{old_base}:node{index}" in taken:
                index += 1
            item["urn"] = f"{old_base}:node{index}"
            taken.add(item["urn"])
    return rebase_tree(items, {old_base: new_base})


def _under(items: list, base: str) -> list:
    return [
        item
        for item in items
        if str(item.get("urn", "")).lower().startswith(base + ":")
    ]


def _drop_invalid_visibility(obj: dict, items_key: str, validate, where: str) -> list:
    def label(item):
        return str(item.get("ref_id") or item.get("urn") or "")

    def invalid_labels(candidate):
        return {e["ref_id"] for e in validate(candidate) if e.get("where") == where}

    items = obj[items_key]
    invalid = invalid_labels(obj)
    counts = Counter(label(item) for item in items if item.get("visibility_expression"))
    dropped = []
    for item in items:
        name = label(item)
        if not item.get("visibility_expression") or name not in invalid:
            continue
        if counts[name] > 1:
            alone = [
                other
                if other is item
                else {k: v for k, v in other.items() if k != "visibility_expression"}
                for other in items
            ]
            if name not in invalid_labels({**obj, items_key: alone}):
                continue
        item.pop("visibility_expression")
        dropped.append(name)
    return dropped


def quick_form_to_framework_object(
    quick_form: dict, *, framework_urn: str
) -> tuple[dict, list]:
    """Convert a quick form into a framework: each page becomes a requirement.

    Returns the framework and the pages whose visibility condition did not fit
    a framework and was dropped."""
    source = copy.deepcopy(quick_form)
    if scales_error(source) is not None:
        raise BuilderError("The quick form's scales are invalid")
    expand_scales(source)
    old_base = page_base_urn(str(source.get("urn", "")))
    new_base = node_base_urn(framework_urn)
    source["pages"] = _rebased_items(source.get("pages"), old_base, new_base)
    framework = editor_doc_to_framework_object(
        quick_form_to_editor_doc(source),
        existing={
            "urn": framework_urn,
            "requirement_nodes": _under(source["pages"], new_base),
        },
    )
    for key in QUICK_FORM_ONLY_META_KEYS:
        framework.pop(key, None)
    for translation in (framework.get("translations") or {}).values():
        translation.pop("use_when", None)
        translation.pop("decision_labels", None)
    framework["requirement_nodes"] = [
        {
            key: value
            for key, value in node.items()
            if key not in QUICK_FORM_ONLY_PAGE_KEYS
        }
        for node in framework.get("requirement_nodes") or []
    ]
    dropped = _drop_invalid_visibility(
        framework,
        "requirement_nodes",
        validate_framework_expressions,
        "requirement_visibility",
    )
    return framework, dropped


def framework_to_quick_form_object(
    framework: dict, *, quick_form_urn: str
) -> tuple[dict, list]:
    """Convert a framework into a quick form: each assessable requirement that
    carries questions becomes a page, under its sections' visibility conditions.

    Returns the quick form and the pages whose visibility condition did not fit
    a quick form and was dropped."""
    framework = copy.deepcopy(framework)
    old_base = node_base_urn(str(framework.get("urn", "")))
    new_base = page_base_urn(quick_form_urn)
    nodes = _rebased_items(framework.get("requirement_nodes"), old_base, new_base)
    by_urn = {str(node["urn"]).lower(): node for node in nodes}
    pages = []
    for node in nodes:
        if not (node.get("assessable") and node.get("questions")):
            continue
        conditions = []
        seen = set()
        current = node
        while current is not None:
            if id(current) in seen:
                raise BuilderError("A requirement is its own ancestor")
            seen.add(id(current))
            if current.get("visibility_expression"):
                conditions.insert(0, str(current["visibility_expression"]))
            current = by_urn.get(str(current.get("parent_urn") or "").lower())
        page = {
            **node,
            "name": node.get("name") or node.get("ref_id"),
            "parent_urn": None,
            "depth": 1,
        }
        page.pop("visibility_expression", None)
        if conditions:
            page["visibility_expression"] = (
                conditions[0]
                if len(conditions) == 1
                else " && ".join(f"({c})" for c in conditions)
            )
        pages.append(page)
    if not pages:
        raise BuilderError("The framework has no assessable requirement with questions")
    pseudo = {**framework, "urn": quick_form_urn, "requirement_nodes": pages}
    quick_form = editor_doc_to_quick_form_object(
        framework_to_editor_doc(pseudo),
        existing={"urn": quick_form_urn, "pages": _under(pages, new_base)},
    )
    for key in ("min_score", "max_score", "scores_definition", "outcomes_definition"):
        quick_form.pop(key, None)
    dropped = _drop_invalid_visibility(
        quick_form, "pages", validate_quick_form_expressions, "page_visibility"
    )
    return quick_form, dropped
