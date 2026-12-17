"""Word/PDF report for a QuickFormResponse (e.g. a derogation request).

Mirrors `generators.questionnaire_submissions` but for the standalone quick form
object, which the native report engine does not wire yet. Builds a docxtpl
context from the response's pages, visible questions and resolved answers, plus
the review decision, so an accepted request exports to a Word fiche consistent
with audit reports.
"""

from __future__ import annotations

from datetime import datetime, timezone as _tz

from core.utils import build_answers_dict, visible_questions


def _resolve(question: dict, value):
    """Turn a stored answer into its display string: choice URNs become their
    translated label, booleans become Oui/Non, everything else is raw text."""
    qtype = question.get("type")
    if value in (None, ""):
        return "-"
    if qtype == "boolean":
        if value in (True, "true", "True", 1):
            return "Oui"
        if value in (False, "false", "False", 0):
            return "Non"
        return str(value)
    if qtype in ("unique_choice", "multiple_choice"):
        wanted = value if isinstance(value, list) else [value]
        labels = []
        for urn in wanted:
            label = urn
            for choice in question.get("choices", []):
                if choice.get("urn") == urn:
                    label = choice.get("value", urn)
                    break
            labels.append(label)
        return ", ".join(labels) if labels else "-"
    return value


def quick_form_response_context(response, user=None) -> dict:
    """The docxtpl context for one QuickFormResponse."""
    answers = build_answers_dict(response.answers.all())

    pages = []
    for page in response.quick_form.pages.all().order_by("order"):
        questions = visible_questions(page.get_questions_translated(), answers)
        if not questions:
            continue
        items = []
        for urn, question in questions.items():
            items.append(
                {
                    "question": question.get("text", "-"),
                    "answer": _resolve(question, answers.get(urn)) or "-",
                    "required": bool(question.get("required", True)),
                }
            )
        pages.append({"name": str(page.get_name_translated), "rows": items})

    created = getattr(response, "created_at", None)
    now = datetime.now(_tz.utc)

    score_str = ""
    try:
        from core.cel_service import evaluate_quick_form

        ev = evaluate_quick_form(response, persist=False)
        ctx = ev["context"]["response"]
        score_str = f'{ctx.get("score")}/{ctx.get("score_max")}'
    except Exception:
        pass

    return {
        "ref_id": response.ref_id or "",
        "title": response.name or "",
        "form": str(response.quick_form.get_name_translated),
        "folder": response.folder.name if response.folder else "",
        "status": response.get_status_display(),
        "resolution": response.get_resolution_display() if response.resolution else "-",
        "decided_by": response.decided_by.email if response.decided_by else "-",
        "assignee": str(response.assignee) if response.assignee else "-",
        "observation": response.observation or "-",
        "score": score_str or "-",
        "created": created.strftime("%d/%m/%Y") if created else "-",
        "generated_at": now.strftime("%d/%m/%Y %H:%M UTC"),
        "pages": pages,
    }
