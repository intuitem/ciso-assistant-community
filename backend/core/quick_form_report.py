"""Word report for a QuickFormResponse (e.g. a derogation request).

Mirrors the fill view's content builder (``quick_form_response_content``) so the
exported fiche resolves answers the same way: response-scoped pages and
questions, pages hidden by visibility excluded, choice / object-reference / file
answers shown as labels, numeric zero preserved. An accepted request thus
exports to a Word fiche consistent with audit reports.

Build the context inside ``translation.override(lang)`` so the translated
labels (Yes / No, display names) come out in the report's language.
"""

from __future__ import annotations

from datetime import datetime, timezone as _tz

from django.db.models import Prefetch
from django.utils.translation import gettext as _

from core.utils import build_answers_dict, visible_questions

_MISSING = "-"


def _resolve(question: dict, value):
    """Display string for a non-file, non-reference answer, in the active language."""
    qtype = question.get("type")
    if qtype == "boolean":
        if value is None:
            return _MISSING
        return _("Yes") if value in (True, "true", "True", 1) else _("No")
    # Explicit None/"" test, never truthiness: a numeric 0 is a real answer.
    if value is None or value == "":
        return _MISSING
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
        return ", ".join(labels) if labels else _MISSING
    return value  # text, number (including 0), date


def quick_form_response_context(response, user=None) -> dict:
    """Build the docxtpl context for one QuickFormResponse.

    Reuses the same scoping and resolution as ``quick_form_response_content`` so
    the report and the fill view cannot drift.
    """
    from core.cel_service import evaluate_quick_form
    from core.models import AnswerAttachment, Question
    from core.object_references import ReferenceError_, labels_for
    from iam.models import RoleAssignment, User

    evaluation = evaluate_quick_form(response, persist=False)
    hidden = set(evaluation["hidden_pages"])

    answers = build_answers_dict(
        response.answers.select_related("question").prefetch_related("selected_choices")
    )

    # File answers keep an empty value; their filenames live on attachments.
    file_names: dict[str, list[str]] = {}
    for att in AnswerAttachment.objects.filter(
        answer__in=response.answers.all()
    ).select_related("answer__question"):
        file_names.setdefault(att.answer.question.urn, []).append(att.filename)

    # Object-reference answers are id lists; resolve to labels with access checks.
    references: dict[str, list] = {}
    for ans in response.answers.select_related("question").all():
        if ans.question.type != Question.Type.OBJECT_REFERENCE:
            continue
        try:
            references[ans.question.urn] = labels_for(
                ans.question,
                response.folder,
                ans.value or [],
                user=user,
                subject=response.subject,
            )
        except ReferenceError_:
            references[ans.question.urn] = []

    own_questions = response.get_questions()
    pages_qs = (
        response.get_pages()
        .prefetch_related(
            Prefetch("questions", queryset=own_questions.prefetch_related("choices"))
        )
        .order_by("order")
    )
    # Resolve visibility across the whole response, not page by page: a child whose
    # depends_on points at a question on another page must see that parent's answer
    # (and its own visibility), exactly as evaluation does.
    page_urns = []  # [(page, [question urns in order])]
    all_questions = {}
    for page in pages_qs:
        translated = page.get_questions_translated() or {}
        all_questions.update(translated)
        if page.urn not in hidden:
            page_urns.append((page, list(translated.keys())))
    visible = visible_questions(all_questions, answers)

    pages = []
    for page, urns in page_urns:
        rows = []
        for urn in urns:
            question = visible.get(urn)
            if question is None:
                continue
            qtype = question.get("type")
            if qtype == Question.Type.FILE:
                display = ", ".join(file_names.get(urn, [])) or _MISSING
            elif qtype == Question.Type.OBJECT_REFERENCE:
                labels = [
                    r.get("label") or r.get("id") for r in references.get(urn, [])
                ]
                display = ", ".join(str(x) for x in labels if x) or _MISSING
            else:
                display = _resolve(question, answers.get(urn))
            rows.append({"question": question.get("text", _MISSING), "answer": display})
        if rows:
            pages.append({"name": str(page.get_name_translated), "rows": rows})

    created = getattr(response, "created_at", None)
    now = datetime.now(_tz.utc)

    # Public evaluated score: None until complete and rounded, not the raw context
    # score (which ignores the completion gate and rounding). The context maximum is
    # the sum of question maxima, so it only matches the score under sum aggregation;
    # for any other aggregation show the score alone rather than a mismatched scale.
    score = evaluation["score"]
    if score is None:
        score_str = _MISSING
    elif response.quick_form.score_aggregation == "sum":
        score_max = evaluation["context"]["response"].get("score_max")
        score_str = f"{score}/{score_max}" if score_max else str(score)
    else:
        score_str = str(score)

    # The approver's email is another object: only show it to a reader who may view
    # that user (a custom role can grant view on the response but not on users).
    decided_by = response.decided_by
    decided_by_label = _MISSING
    if (
        decided_by is not None
        and user is not None
        and decided_by.pk in RoleAssignment.get_viewable_object_ids(user, User)
    ):
        decided_by_label = decided_by.email

    return {
        "ref_id": response.ref_id or "",
        "title": response.name or "",
        "form": str(response.quick_form.get_name_translated),
        "folder": response.folder.name if response.folder else "",
        "status": response.get_status_display(),
        "resolution": (
            (
                response.quick_form.get_decision_label_translated(response.resolution)
                if response.resolution
                in (
                    response.Resolution.ACCEPTED,
                    response.Resolution.REJECTED,
                )
                else None
            )
            or response.get_resolution_display()
        )
        if response.resolution
        else _MISSING,
        "decided_by": decided_by_label,
        "assignee": str(response.assignee) if response.assignee else _MISSING,
        "observation": response.observation or _MISSING,
        "score": score_str,
        "created": created.strftime("%d/%m/%Y") if created else _MISSING,
        "generated_at": now.strftime("%d/%m/%Y %H:%M UTC"),
        "pages": pages,
    }
