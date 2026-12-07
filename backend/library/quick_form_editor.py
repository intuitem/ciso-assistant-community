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

from library.builder import BuilderError
from library.framework_editor import (
    editor_doc_to_framework_object,
    framework_to_editor_doc,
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
    doc["framework_meta"]["on_accept"] = quick_form.get("on_accept") or []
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
    if "on_accept" in meta:
        if meta.get("on_accept"):
            result["on_accept"] = meta["on_accept"]
        else:
            result.pop("on_accept", None)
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
    "subject_question_urn",
    "on_accept",
    "scales_definition",
    "outcomes_definition",
    "ref_id_prefix",
}

QUICK_FORM_ONLY_PAGE_KEYS = {"facts", "aggregation"}


def quick_form_to_framework_object(quick_form: dict, *, framework_urn: str) -> dict:
    """Convert a quick form into a framework: each page becomes a requirement."""
    framework = editor_doc_to_framework_object(
        quick_form_to_editor_doc(quick_form), existing={"urn": framework_urn}
    )
    for key in QUICK_FORM_ONLY_META_KEYS:
        framework.pop(key, None)
    framework["requirement_nodes"] = [
        {
            key: value
            for key, value in node.items()
            if key not in QUICK_FORM_ONLY_PAGE_KEYS
        }
        for node in framework.get("requirement_nodes") or []
    ]
    return framework


def framework_to_quick_form_object(framework: dict, *, quick_form_urn: str) -> dict:
    """Convert a framework into a quick form: each assessable requirement becomes a page."""
    doc = framework_to_editor_doc(framework)
    nodes = [node for node in doc.get("nodes") or [] if node.get("assessable")]
    if not nodes:
        raise BuilderError(
            "The framework has no assessable requirement to turn into a page"
        )
    kept = {str(node.get("id")) for node in nodes}
    doc["nodes"] = [
        {**node, "parent_urn": None, "name": node.get("name") or node.get("ref_id")}
        for node in nodes
    ]
    doc["questions"] = [
        q
        for q in doc.get("questions") or []
        if str(q.get("requirement_node_id")) in kept
    ]
    question_ids = {str(q.get("id")) for q in doc["questions"]}
    doc["choices"] = [
        c for c in doc.get("choices") or [] if str(c.get("question_id")) in question_ids
    ]
    quick_form = editor_doc_to_quick_form_object(doc, existing={"urn": quick_form_urn})
    for key in ("min_score", "max_score", "scores_definition", "outcomes_definition"):
        quick_form.pop(key, None)
    return quick_form
