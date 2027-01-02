from decimal import ROUND_HALF_UP, Decimal
import json
import re
from datetime import date


from django.apps import apps
from django.core import serializers
from django.core.validators import (
    RegexValidator,
)
from django.db import models, transaction
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from structlog import get_logger

from iam.models import FolderMixin


from ..base_models import (
    AbstractBaseModel,
)
from ..utils import (
    resolve_compute_result,
)
from collections import defaultdict
from dataclasses import dataclass


logger = get_logger(__name__)


def clean_score(value: float) -> float:
    """An aggregated score without the float noise of ratio-based aggregation
    (2.69499999999 is 2.695), as spreadsheets keep 15 significant digits.
    Scores are computed and compared unrounded, like in the CCB CyFun tools;
    rounding is for display (round_score)."""
    return round(value, 9)


def round_score(value: float) -> float:
    """A score as displayed: two decimals, half up, like the CCB CyFun tools'
    0.00 format (2.695 shows as 2.70)."""
    return float(
        Decimal(repr(clean_score(value))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )


def _defer_once(conn_attr: str, key, callback):
    """Schedule *callback* via on_commit, once per *key* while the first one is
    still pending.

    Django replaces its on_commit list on every commit, rollback and savepoint
    rollback, so a schedule is pending only while the list it went into is still
    the connection's: a rolled-back schedule never blocks a later one.
    """
    conn = transaction.get_connection()
    pending = getattr(conn, conn_attr, None)
    if pending is None:
        pending = {}
        setattr(conn, conn_attr, pending)
    scheduled = pending.get(key)
    if (
        scheduled is not None
        and scheduled[0] is conn.run_on_commit
        and not scheduled[1]._done
    ):
        return

    def _on_commit(cb=callback):
        # Marked so a callback run early (tests capturing on_commit) no
        # longer counts as pending.
        _on_commit._done = True
        pending.pop(key, None)
        cb()

    _on_commit._done = False
    transaction.on_commit(_on_commit)
    if conn.in_atomic_block:
        pending[key] = (conn.run_on_commit, _on_commit)


def defer_outcome_evaluation(compliance_assessment_pk) -> None:
    """Evaluate an audit's outcome rules once the transaction commits, on the
    audit as committed: callers often hold an instance that later updates in
    the same transaction leave stale."""
    from .assessments import ComplianceAssessment

    def _evaluate():
        from core.cel_service import evaluate_outcomes

        try:
            ca = ComplianceAssessment.objects.filter(
                pk=compliance_assessment_pk
            ).first()
            if ca is not None:
                evaluate_outcomes(ca)
        except Exception:
            # This runs from a transaction.on_commit hook, so the transaction
            # has already committed: letting an error escape would fail the
            # request (or crash the worker) after the write has landed, with
            # nothing to roll back — and when the trigger is a library publish,
            # the published snapshot is already saved, so the caller cannot even
            # retry. Outcome evaluation is best-effort and idempotent (the next
            # audit change recomputes it), so a failure here is logged and
            # swallowed rather than propagated.
            logger.warning(
                "deferred_outcome_evaluation_failed",
                compliance_assessment_id=str(compliance_assessment_pk),
                exc_info=True,
            )

    _defer_once("_pending_cel_evaluations", compliance_assessment_pk, _evaluate)


URN_REGEX = r"^urn:([a-zA-Z0-9_-]+):([a-zA-Z0-9_-]+):([a-zA-Z0-9_-]+)(?::([a-zA-Z0-9_-]+))?:([0-9A-Za-z\[\]\(\)\-\._:]+)$"


def match_urn(urn_string):
    match = re.match(URN_REGEX, urn_string)
    if match:
        return match.groups()  # Returns all captured groups from the regex match
    else:
        return None


def _serialize_for_quality_check(queryset) -> list[dict]:
    """Serialize a queryset to plain dicts, with the object id folded in.

    m2m fields are prefetched: serializers.serialize() fetches them one object at
    a time.
    """
    m2m_fields = [f.name for f in queryset.model._meta.many_to_many]
    payload = serializers.serialize("json", queryset.prefetch_related(*m2m_fields))
    return [{**item["fields"], "id": item["pk"]} for item in json.loads(payload)]


def _issue_object(obj, *fields) -> dict:
    """Identity plus the few fields the X-rays table shows as columns."""
    get = obj.get if isinstance(obj, dict) else lambda name: getattr(obj, name)
    return {"id": get("id"), "name": get("name"), **{f: get(f) for f in fields}}


@dataclass(frozen=True)
class RequirementAssessmentQualityContext:
    """Everything the per-requirement quality rules read, resolved in bulk.

    The rules issue no queries of their own: an audit resolves its controls and
    its evidences once, whatever its size, and every requirement assessment is
    then evaluated from these maps. Keep it that way — the checks run on audits
    holding thousands of requirements.

    A rule may only fire on a field the auditor can see. An audit that hides
    `status` or `result` would otherwise be flooded with findings about fields
    nobody is expected to fill in.
    """

    today: date
    result_visible: bool
    status_visible: bool
    observation_visible: bool
    controls_visible: bool
    evidences_visible: bool
    # ra_id -> {control_id: (status, eta, expiry_date)}
    controls: dict
    # ra_id -> {evidence_id: (status, expiry_date)}, both attachment paths merged
    evidences: dict
    # evidence_id -> (newest revision has a file or link, latest updated_at)
    evidence_revisions: dict


def _evidence_stale_after_days() -> int:
    """A year by default: shorter turns every annual control into a finding."""
    from django.conf import settings

    return int(getattr(settings, "XRAYS_EVIDENCE_STALE_AFTER_DAYS", 365))


def _build_requirement_assessment_quality_context(
    compliance_assessment, requirement_assessment_ids=None
) -> RequirementAssessmentQualityContext:
    """Resolve the quality-check inputs for a whole audit in four queries.

    Filtering on the audit rather than on a list of ids keeps the SQL constant
    when the caller wants every requirement: one audit-scoped join beats an IN
    clause holding thousands of UUIDs. `requirement_assessment_ids` narrows it
    for the single-requirement path.
    """
    from core.utils import resolve_visibility_from_overrides

    RequirementAssessment = apps.get_model("core", "RequirementAssessment")

    overrides = compliance_assessment.field_visibility or getattr(
        compliance_assessment.framework, "field_visibility", None
    )

    def _visible(field):
        return (
            resolve_visibility_from_overrides(overrides, field).get("auditor", "edit")
            != "hidden"
        )

    if requirement_assessment_ids is None:
        scope = {"requirementassessment__compliance_assessment": compliance_assessment}
    else:
        scope = {"requirementassessment_id__in": list(requirement_assessment_ids)}

    controls = defaultdict(dict)
    control_through = RequirementAssessment.applied_controls.through.objects.filter(
        **scope
    )
    for ra_id, control_id, status, eta, expiry in control_through.values_list(
        "requirementassessment_id",
        "appliedcontrol_id",
        "appliedcontrol__status",
        "appliedcontrol__eta",
        "appliedcontrol__expiry_date",
    ):
        controls[ra_id][control_id] = (status, eta, expiry)

    # The two paths RequirementAssessment.has_evidence() follows, merged on
    # evidence id so an evidence reachable both directly and through a control
    # counts once.
    evidences = defaultdict(dict)
    for (
        ra_id,
        evidence_id,
        status,
        expiry,
    ) in RequirementAssessment.evidences.through.objects.filter(**scope).values_list(
        "requirementassessment_id",
        "evidence_id",
        "evidence__status",
        "evidence__expiry_date",
    ):
        evidences[ra_id][evidence_id] = (status, expiry)

    for ra_id, evidence_id, status, expiry in control_through.filter(
        appliedcontrol__evidences__isnull=False
    ).values_list(
        "requirementassessment_id",
        "appliedcontrol__evidences__id",
        "appliedcontrol__evidences__status",
        "appliedcontrol__evidences__expiry_date",
    ):
        evidences[ra_id][evidence_id] = (status, expiry)

    # One pass over the revisions of every evidence in scope; annotating the
    # two paths above would double the work.
    evidence_revisions = {}
    evidence_ids = {eid for per_ra in evidences.values() for eid in per_ra}
    if evidence_ids:
        EvidenceRevision = apps.get_model("core", "EvidenceRevision")
        # Ascending versions: the newest revision decides what is attached.
        for evidence_id, attachment, link, document_revision_id, updated_at in (
            EvidenceRevision.objects.filter(evidence_id__in=evidence_ids)
            .order_by("version")
            .values_list(
                "evidence_id",
                "attachment",
                "link",
                "document_revision_id",
                "updated_at",
            )
        ):
            _attached, latest = evidence_revisions.get(evidence_id, (False, None))
            evidence_revisions[evidence_id] = (
                # EvidenceRevision.HAS_CONTENT, on the values already loaded.
                bool(attachment) or bool(link) or document_revision_id is not None,
                updated_at if latest is None else max(latest, updated_at),
            )

    return RequirementAssessmentQualityContext(
        today=date.today(),
        result_visible=_visible("result"),
        status_visible=_visible("status"),
        observation_visible=_visible("observation"),
        controls_visible=_visible("applied_controls"),
        evidences_visible=_visible("evidences"),
        controls=controls,
        evidences=evidences,
        evidence_revisions=evidence_revisions,
    )


def _requirement_assessment_quality_findings(
    requirement_assessment, payload, context
) -> tuple[list, list, list]:
    """Quality findings for one requirement assessment. Pure — issues no query.

    Returns (errors, warnings, info). `payload` is the dict the X-rays page
    renders; it reads only `name`, so nothing more is exposed. Every rule is
    gated on the visibility of the fields it reads, and expiry is judged on the
    date rather than the status: `mark_expired_evidences` runs daily under Huey,
    so a status can lag its date by a day or trail it indefinitely when no worker
    is running, and applied controls are never marked expired at all (CA-1869).
    """
    RequirementAssessment = apps.get_model("core", "RequirementAssessment")
    AppliedControl = apps.get_model("core", "AppliedControl")
    Evidence = apps.get_model("core", "Evidence")

    Result = RequirementAssessment.Result
    Progress = RequirementAssessment.Status
    ControlStatus = AppliedControl.Status
    EvidenceStatus = Evidence.Status

    errors, warnings, info = [], [], []
    # `result` and `status` are the columns ISSUE_COLUMNS.requirementassessment
    # renders in the X-rays issue table; the rest of the payload stays internal.
    issue_object = _issue_object(payload, "result", "status")

    def report(bucket, message, msgid):
        bucket.append(
            {
                "msg": message,
                "msgid": msgid,
                "link": f"requirement-assessments/{payload['id']}",
                "obj_type": "requirementassessment",
                "object": issue_object,
            }
        )

    name = payload["name"]
    result = requirement_assessment.result
    claims_compliance = result in (Result.COMPLIANT, Result.PARTIALLY_COMPLIANT)
    controls = context.controls.get(requirement_assessment.id, {})
    evidences = context.evidences.get(requirement_assessment.id, {})

    # --- is the verdict backed by controls, and do they run?
    if context.result_visible and context.controls_visible:
        control_statuses = {status for status, _eta, _expiry in controls.values()}

        if claims_compliance and not controls:
            report(
                warnings,
                _(
                    "{}: Requirement assessment result is compliant or partially compliant with no applied control applied"
                ).format(name),
                "requirementAssessmentNoAppliedControl",
            )
        if (
            result == Result.COMPLIANT
            and controls
            and ControlStatus.ACTIVE not in control_statuses
        ):
            report(
                warnings,
                _(
                    "{}: Requirement assessment is compliant but none of its applied controls is active"
                ).format(name),
                "requirementAssessmentCompliantNoActiveControl",
            )
        if claims_compliance and control_statuses & {
            ControlStatus.DEPRECATED,
            ControlStatus.DEGRADED,
        }:
            report(
                warnings,
                _(
                    "{}: Requirement assessment relies on a deprecated or degraded applied control"
                ).format(name),
                "requirementAssessmentControlDeprecatedOrDegraded",
            )
        if (
            result == Result.PARTIALLY_COMPLIANT
            and controls
            and control_statuses <= {ControlStatus.TO_DO, ControlStatus.UNDEFINED}
        ):
            report(
                warnings,
                _(
                    "{}: Requirement assessment is partially compliant but none of its applied controls has started"
                ).format(name),
                "requirementAssessmentPartialNoStartedControl",
            )
        # ControlEtaMissed catches a date that passed, never the absence of one.
        # Gated on `controls` so a partial with nothing attached is reported once,
        # by requirementAssessmentNoAppliedControl.
        if (
            result == Result.PARTIALLY_COMPLIANT
            and controls
            and not requirement_assessment.eta
            and not requirement_assessment.due_date
            and not any(eta for _status, eta, _expiry in controls.values())
        ):
            report(
                warnings,
                _(
                    "{}: Requirement assessment is partially compliant with no target date for closing the gap"
                ).format(name),
                "requirementAssessmentPartialNoPlan",
            )
        if (
            result == Result.NON_COMPLIANT
            and controls
            and control_statuses == {ControlStatus.ACTIVE}
        ):
            report(
                info,
                _(
                    "{}: Requirement assessment is non-compliant while all its applied controls are active"
                ).format(name),
                "requirementAssessmentNonCompliantActiveControls",
            )
        if claims_compliance and any(
            expiry and expiry < context.today for _s, _eta, expiry in controls.values()
        ):
            report(
                errors,
                _(
                    "{}: Requirement assessment relies on an applied control past its expiry date"
                ).format(name),
                "requirementAssessmentControlExpired",
            )

    # A missed ETA is about the control's own plan, so it does not depend on the
    # result being visible.
    if context.controls_visible and any(
        eta and eta < context.today and status != ControlStatus.ACTIVE
        for status, eta, _expiry in controls.values()
    ):
        report(
            warnings,
            _(
                "{}: Requirement assessment depends on an applied control whose ETA has passed"
            ).format(name),
            "requirementAssessmentControlEtaMissed",
        )

    # --- is the verdict backed by evidence that is still worth anything?
    if context.result_visible and context.evidences_visible:
        if result == Result.COMPLIANT and not evidences:
            report(
                warnings,
                _(
                    "{}: Requirement assessment is compliant but has no evidence attached"
                ).format(name),
                "requirementAssessmentCompliantNoEvidence",
            )
        # Its own msgid rather than widening the one above, which would change
        # what every existing filter and translation means.
        if result == Result.PARTIALLY_COMPLIANT and not evidences:
            report(
                warnings,
                _(
                    "{}: Requirement assessment is partially compliant but has no evidence attached"
                ).format(name),
                "requirementAssessmentPartialNoEvidence",
            )
        all_expired = bool(
            claims_compliance
            and evidences
            and all(
                status == EvidenceStatus.EXPIRED or (expiry and expiry < context.today)
                for status, expiry in evidences.values()
            )
        )
        if all_expired:
            report(
                warnings,
                _(
                    "{}: Every evidence supporting this requirement assessment has expired"
                ).format(name),
                "requirementAssessmentEvidenceExpired",
            )
        if claims_compliance and any(
            status == EvidenceStatus.REJECTED for status, _expiry in evidences.values()
        ):
            report(
                warnings,
                _(
                    "{}: Requirement assessment relies on an evidence that was rejected"
                ).format(name),
                "requirementAssessmentEvidenceRejected",
            )
        all_draft = bool(
            result == Result.COMPLIANT
            and evidences
            and all(
                status == EvidenceStatus.DRAFT for status, _expiry in evidences.values()
            )
        )
        if all_draft:
            report(
                warnings,
                _(
                    "{}: Requirement assessment is compliant but none of its evidence has left draft"
                ).format(name),
                "requirementAssessmentEvidenceAllDraft",
            )

        # `usable` is what a status cannot give: something is attached, and it
        # has not lapsed. The two rules above catch only the pure cases, so one
        # expired evidence plus one empty one passes both in silence.
        if claims_compliance and evidences:
            usable = [
                evidence_id
                for evidence_id, (status, expiry) in evidences.items()
                if context.evidence_revisions.get(evidence_id, (False, None))[0]
                and not (
                    status == EvidenceStatus.EXPIRED
                    or (expiry and expiry < context.today)
                )
            ]
            if not usable:
                # Suppressed when a narrower rule already said it.
                if not (all_expired or all_draft):
                    report(
                        warnings,
                        _(
                            "{}: No evidence supporting this requirement assessment is both "
                            "attached and current"
                        ).format(name),
                        "requirementAssessmentNoUsableEvidence",
                    )
            else:
                # Most evidence carries no expiry date, so the newest revision is
                # the only thing that speaks to currency.
                latest = max(
                    context.evidence_revisions[evidence_id][1]
                    for evidence_id in usable
                    if context.evidence_revisions[evidence_id][1] is not None
                )
                stale_after = _evidence_stale_after_days()
                if (context.today - latest.date()).days > stale_after:
                    report(
                        warnings,
                        _(
                            "{}: The most recent evidence supporting this requirement assessment "
                            "has not been updated in over {} days"
                        ).format(name, stale_after),
                        "requirementAssessmentEvidenceStale",
                    )

    # --- did the auditor say why?
    if (
        context.result_visible
        and context.observation_visible
        and not (requirement_assessment.observation or "").strip()
    ):
        if result == Result.NOT_APPLICABLE:
            report(
                warnings,
                _(
                    "{}: Requirement assessment is not applicable with no justification"
                ).format(name),
                "requirementAssessmentNotApplicableNoJustification",
            )
        elif result == Result.NON_COMPLIANT:
            report(
                info,
                _(
                    "{}: Requirement assessment is non-compliant with no observation"
                ).format(name),
                "requirementAssessmentNonCompliantNoObservation",
            )
        elif result == Result.PARTIALLY_COMPLIANT:
            # A warning like its sibling above: both are declared deviations and
            # the observation is the whole description. Non-compliance describes
            # itself, so it stays info.
            report(
                warnings,
                _(
                    "{}: Requirement assessment is partially compliant with no observation"
                ).format(name),
                "requirementAssessmentPartialNoObservation",
            )

    # --- does the progress status agree with the verdict?
    if context.status_visible and context.result_visible:
        if (
            result != Result.NOT_ASSESSED
            and requirement_assessment.status == Progress.TODO
        ):
            report(
                info,
                _(
                    "{}: Requirement assessment has a result while still marked to do"
                ).format(name),
                "requirementAssessmentResultWithoutProgress",
            )
        if (
            requirement_assessment.status == Progress.DONE
            and result == Result.NOT_ASSESSED
        ):
            report(
                warnings,
                _("{}: Requirement assessment is marked done but has no result").format(
                    name
                ),
                "requirementAssessmentDoneNotAssessed",
            )

    return errors, warnings, info


def _translate_questions(owner) -> dict | None:
    """Questions of a RequirementNode or QuickFormPage as the {urn: definition}
    dict the frontend renderer consumes, translated to the active language."""
    # Reuse the caller's prefetch when it covers choices too: calling
    # prefetch_related() on the related manager discards
    # _prefetched_objects_cache and re-queries once per owner.
    prefetched = (getattr(owner, "_prefetched_objects_cache", None) or {}).get(
        "questions"
    )
    if prefetched is not None and all(
        "choices" in (getattr(q, "_prefetched_objects_cache", None) or {})
        for q in prefetched
    ):
        questions_qs = prefetched
    else:
        questions_qs = owner.questions.prefetch_related("choices").all()
    if not questions_qs:
        return None

    current_lang = get_language()

    def _translate_choice(choice):
        tr = (choice.translations or {}).get(current_lang, {})
        choice_data = {
            "urn": choice.urn,
            "value": tr.get("value", choice.value or ""),
        }
        description = tr.get("description", choice.description)
        if description:
            choice_data["description"] = description
        if choice.add_score is not None:
            choice_data["add_score"] = choice.add_score
        if choice.compute_result is not None:
            resolved = resolve_compute_result(choice.compute_result)
            if resolved is not None:
                choice_data["compute_result"] = resolved
        if choice.color:
            choice_data["color"] = choice.color
        if choice.select_implementation_groups:
            choice_data["select_implementation_groups"] = (
                choice.select_implementation_groups
            )
        annotation = tr.get("annotation", choice.annotation)
        if annotation:
            choice_data["annotation"] = annotation
        return choice_data

    result = {}
    for question in questions_qs:
        q_tr = (question.translations or {}).get(current_lang, {})
        q_data = {
            "type": question.type,
            "text": q_tr.get("text", question.text or ""),
            "weight": question.weight,
        }
        if not question.required:
            q_data["required"] = False
        annotation = q_tr.get("annotation")
        # sync copies the text into an empty annotation; that copy is no help text
        if not annotation and question.annotation != question.text:
            annotation = question.annotation
        if annotation:
            q_data["annotation"] = annotation
        if question.config is not None:
            q_data["config"] = question.config
        choices = [_translate_choice(c) for c in question.choices.all()]
        if choices:
            q_data["choices"] = choices
        if question.depends_on:
            q_data["depends_on"] = question.depends_on
        result[question.urn] = q_data

    return result if result else None


def _sync_questions_from_data(
    owner, questions_data, protected_urns=None, protected_choice_urns=None
):
    """Sync Question and QuestionChoice objects for a question owner.

    The owner is either a RequirementNode (compliance questionnaire) or a
    QuickFormPage (quick form): both expose a `questions` reverse relation
    and a folder, and Question carries exactly one of the two parent FKs.

    For new owners this behaves like a pure create. For existing owners it
    upserts questions by URN and choices by ref_id, then prunes stale rows.
    URNs in `protected_urns` (questions) and `protected_choice_urns` (choices)
    are never pruned: deleting either cascades into answers that a decided
    record depends on — a dropped choice silently empties the selection it was
    part of. A protected question that left the library is flagged `is_removed`
    instead, so only the responses that answered it still show it.
    """
    from .referential import Question, QuestionChoice, QuickFormPage

    # Question, QuestionChoice and QuickFormPage are module globals here: this
    # helper only runs after the module has finished loading.
    owner_field = "page" if isinstance(owner, QuickFormPage) else "requirement_node"
    requirement_node = owner

    existing_questions = {
        q.urn: q for q in owner.questions.prefetch_related("choices").all()
    }
    incoming_urns = set()

    for order, (q_urn, q_data) in enumerate(questions_data.items()):
        incoming_urns.add(q_urn)
        raw_type = q_data.get("type", "text")
        q_type = "unique_choice" if raw_type == "single_choice" else raw_type
        parts = q_urn.split(":")
        q_ref_id = parts[-1] if parts else q_urn

        question_text = q_data.get("text", "")
        question_fields = {
            "ref_id": q_ref_id,
            "text": question_text,
            "annotation": q_data.get("annotation", question_text),
            "type": q_type,
            "config": q_data.get("config"),
            "depends_on": q_data.get("depends_on"),
            "order": order,
            "weight": q_data.get("weight", 1),
            "required": q_data.get("required", True) is not False,
            "translations": q_data.get("translations"),
            "is_removed": False,
        }

        if q_urn in existing_questions:
            question = existing_questions[q_urn]
            for attr, value in question_fields.items():
                setattr(question, attr, value)
            question.save()
        else:
            question = Question.objects.create(
                urn=q_urn,
                folder=requirement_node.folder,
                **{owner_field: owner},
                **question_fields,
            )

        # --- sync choices ---
        existing_choices_by_urn = {}
        existing_null_choices = []
        for c in question.choices.all():
            if c.urn is not None:
                existing_choices_by_urn[c.urn] = c
            else:
                existing_null_choices.append(c)

        incoming_urns_choices = set()
        incoming_null_count = 0
        incoming_choices = q_data.get("choices", [])

        # 1. Collect incoming URNs
        for choice in incoming_choices:
            c_urn = choice.get("urn") or None
            if c_urn:
                incoming_urns_choices.add(c_urn)

        # 2. Delete choices with URNs no longer in incoming data
        stale_urns_choices = (
            set(existing_choices_by_urn.keys())
            - incoming_urns_choices
            - (protected_choice_urns or set())
        )
        if stale_urns_choices:
            question.choices.filter(urn__in=stale_urns_choices).delete()

        # 3. Replace null-ref_id choices: delete old ones BEFORE creating new ones
        if existing_null_choices:
            question.choices.filter(
                pk__in=[c.pk for c in existing_null_choices]
            ).delete()

        # 4. Create/Update choices
        for c_order, choice in enumerate(incoming_choices):
            c_urn = choice.get("urn") or None
            c_parts = c_urn.split(":") if c_urn else []
            c_ref_id = c_parts[-1] if c_parts else None

            compute_result = choice.get("compute_result")
            if compute_result is not None:
                compute_result = str(compute_result).lower()

            choice_value = choice.get("value", "")
            choice_fields = {
                "value": choice_value,
                "annotation": choice.get("annotation", choice_value),
                "add_score": choice.get("add_score"),
                "compute_result": compute_result,
                "order": c_order,
                "description": choice.get("description"),
                "color": choice.get("color"),
                "select_implementation_groups": choice.get(
                    "select_implementation_groups"
                ),
                "translations": choice.get("translations"),
                "ref_id": c_ref_id,
            }

            if c_urn is not None:
                if c_urn in existing_choices_by_urn:
                    existing_choice = existing_choices_by_urn[c_urn]
                    for attr, value in choice_fields.items():
                        setattr(existing_choice, attr, value)
                    existing_choice.save()
                else:
                    QuestionChoice.objects.create(
                        question=question,
                        urn=c_urn,
                        folder=requirement_node.folder,
                        **choice_fields,
                    )
            else:
                incoming_null_count += 1
                QuestionChoice.objects.create(
                    question=question,
                    urn=None,
                    folder=requirement_node.folder,
                    **choice_fields,
                )

    stale_urns = set(existing_questions.keys()) - incoming_urns
    kept_urns = stale_urns & (protected_urns or set())
    if stale_urns - kept_urns:
        Question.objects.filter(
            **{owner_field: owner}, urn__in=stale_urns - kept_urns
        ).delete()
    if kept_urns:
        Question.objects.filter(**{owner_field: owner}, urn__in=kept_urns).update(
            is_removed=True
        )


########################### Referential objects #########################


class ReferentialObjectMixin(AbstractBaseModel, FolderMixin):
    """
    Mixin for referential objects.
    """

    urn = models.CharField(
        max_length=255, null=True, blank=True, unique=True, verbose_name=_("URN")
    )
    ref_id = models.CharField(  # Should this field be nullable ?
        max_length=100, blank=True, null=True, verbose_name=_("Reference ID")
    )
    provider = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Provider")
    )
    name = models.CharField(
        null=True, max_length=200, verbose_name=_("Name"), unique=False
    )
    description = models.TextField(null=True, blank=True, verbose_name=_("Description"))
    annotation = models.TextField(null=True, blank=True, verbose_name=_("Annotation"))
    translations = models.JSONField(
        null=True, blank=True, verbose_name=_("Translations")
    )

    class Meta:
        abstract = True

    @property
    def node_id(self) -> str | None:
        from core.utils import extract_node_id

        return extract_node_id(self.urn)

    @property
    def get_name_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("name", self.name)

    @property
    def get_description_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("description", self.description)

    @property
    def get_annotation_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("annotation", self.annotation)

    @property
    def display_short(self) -> str:
        _name = (
            self.ref_id
            if not self.get_name_translated
            else self.get_name_translated
            if not self.ref_id
            else f"{self.ref_id} - {self.get_name_translated}"
        )
        _name = "" if not _name else _name
        return _name

    @property
    def display_long(self) -> str:
        _name = self.display_short
        _display = (
            _name
            if not self.get_description_translated
            else self.get_description_translated
            if _name == ""
            else f"{_name}: {self.get_description_translated}"
        )
        return _display

    def __str__(self) -> str:
        return self.display_short


class I18nObjectMixin(models.Model):
    locale = models.CharField(
        max_length=100, null=False, blank=False, default="en", verbose_name=_("Locale")
    )
    default_locale = models.BooleanField(default=True, verbose_name=_("Default locale"))

    class Meta:
        abstract = True


class FilteringLabel(FolderMixin, AbstractBaseModel):
    label = models.CharField(
        max_length=100,
        verbose_name=_("Label"),
        validators=[
            RegexValidator(
                regex=r"^[\w-]{1,36}$",
                message="invalidLabel",
                code="invalid_label",
            )
        ],
    )

    def __str__(self) -> str:
        return self.label

    fields_to_check = ["label"]


class FilteringLabelMixin(models.Model):
    filtering_labels = models.ManyToManyField(
        FilteringLabel, blank=True, verbose_name=_("Labels")
    )

    class Meta:
        abstract = True


class LibraryFilteringLabel(FolderMixin, AbstractBaseModel):
    @property
    def reference_count(self) -> int:
        return self.stored_libraries.count()

    def garbage_collect(self) -> bool:
        """Delete the object if it's not being used (self.reference_count == 0).
        Return True if the object was deleted, otherwise return false."""
        if self.reference_count > 0:
            return False
        self.delete()
        return True

    label = models.CharField(
        max_length=100,
        verbose_name=_("Label"),
        validators=[
            RegexValidator(
                regex=r"^[\w-]{1,36}$",
                message="invalidLabel",
                code="invalid_label",
            )
        ],
    )

    def __str__(self) -> str:
        return self.label

    fields_to_check = ["label"]


class LibraryMixin(ReferentialObjectMixin, I18nObjectMixin):
    class Meta:
        abstract = True
        unique_together = [["urn", "locale", "version"]]

    urn = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("URN"))
    copyright = models.CharField(
        max_length=4096, null=True, blank=True, verbose_name=_("Copyright")
    )
    version = models.IntegerField(null=False, verbose_name=_("Version"))
    packager = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text=_("Packager of the library"),
        verbose_name=_("Packager"),
    )
    publication_date = models.DateField(null=True)
    builtin = models.BooleanField(default=False)
    objects_meta = models.JSONField(default=dict)
    dependencies = models.JSONField(
        null=True
    )  # models.CharField(blank=False,null=True,max_length=16384)

    @property
    def get_locales(self):
        return (
            [self.locale] + list(self.translations.keys())
            if self.translations
            else [self.locale]
        )


class Severity(models.IntegerChoices):
    UNDEFINED = -1, "undefined"
    INFO = 0, "info"
    LOW = 1, "low"
    MEDIUM = 2, "medium"
    HIGH = 3, "high"
    CRITICAL = 4, "critical"
