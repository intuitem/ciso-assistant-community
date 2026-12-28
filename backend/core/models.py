import math
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
import json
import os
import re
import uuid
import hashlib
import operator
from datetime import date, datetime, timedelta
from dateutil.relativedelta import relativedelta
from functools import reduce
from itertools import chain, islice

from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from pathlib import Path
from typing import (
    ClassVar,
    Self,
    Union,
    List,
    Optional,
    Literal,
    Tuple,
    Final,
    Iterable,
)
import statistics

from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.prefetch import GenericPrefetch
from django.utils import timezone
from icecream import ic
from auditlog.registry import auditlog

from django.utils.functional import cached_property
import yaml
from django.apps import apps
from django.core import serializers
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    RegexValidator,
    MinValueValidator,
)
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import UploadedFile
from django.db import models, transaction
from django.db.models import F, Q, Exists, OuterRef, Subquery, Prefetch, Count, Value
from django.db.models.functions import Coalesce
from django.db.models.query import QuerySet
from django.forms.models import model_to_dict
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from structlog import get_logger
from django.utils.timezone import now

from iam.models import Folder, FolderMixin, User, UserGroup
from custom_fields.host import CustomFieldsMixin

from library.helpers import (
    get_referential_translation,
    update_translations,
    update_translations_as_string,
    update_translations_in_object,
)

from core.utils import UserGroupCodename, duration_day_unit
from core.utils import format_currency as _fmt_currency
from core.utils import get_global_currency
from core.quick_form_scoring import (
    normalize_form_aggregation,
    normalize_page_aggregation,
    score_bounds,
)
from core.staircase import expand_scope
from global_settings.models import GlobalSettings
from integrations.sync_mixin import IntegrationSyncableMixin

from .base_models import (
    AutoRefIdMixin,
    AbstractBaseModel,
    ActorSyncManager,
    ActorSyncMixin,
    ETADueDateMixin,
    NameDescriptionMixin,
)
from .utils import (
    aggregate_compute_results,
    aggregate_tiered_results,
    camel_case,
    project_weighted_sum,
    question_score_bounds,
    resolve_compute_result,
    resolve_result_tier,
    sha256,
    update_selected_implementation_groups,
    yaml_safe_load,
    _is_question_visible,
    _build_answer_context,
)
from .validators import (
    sanitize_file_name,
    validate_file_name,
    validate_html_template_file_name,
    validate_report_template_file_name,
    validate_file_size,
    JSONSchemaInstanceValidator,
)
from . import dora
from .framework_exports import available_for as available_framework_exports
from collections import defaultdict, deque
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


class StoredLibrary(LibraryMixin):
    filtering_labels = models.ManyToManyField(
        LibraryFilteringLabel,
        blank=True,
        verbose_name=_("Labels"),
        related_name="stored_libraries",
    )
    is_loaded = models.BooleanField(default=False)
    hash_checksum = models.CharField(max_length=64)
    content = models.JSONField()
    autoload = models.BooleanField(
        default=False,
        help_text="If set to true, the library will be automatically loaded on migrate.",
    )

    REQUIRED_FIELDS = {"urn", "name", "version", "objects"}
    FIELDS_VERIFIERS = {}
    # For now a library isn't updated if its SHA256 checksum has already been registered in the database.
    HASH_CHECKSUM_SET = set()

    @classmethod
    def __init_class__(cls):
        cls.HASH_CHECKSUM_SET = set(
            value["hash_checksum"] for value in cls.objects.values("hash_checksum")
        )

    @staticmethod
    def framework_of(content: dict) -> Optional[dict]:
        """First framework of a library content, singular or plural field."""
        content = content or {}
        framework = content.get("framework") or content.get("frameworks")
        if isinstance(framework, list):
            framework = framework[0] if framework else None
        return framework or None

    @classmethod
    def framework_libraries(cls, urns) -> QuerySet:
        """Framework (non-mapping) stored libraries whose framework URN is in urns."""
        urns = list(urns)
        return cls.objects.filter(
            Q(content__framework__urn__in=urns)
            | Q(content__frameworks__0__urn__in=urns),
            content__requirement_mapping_set__isnull=True,
            content__requirement_mapping_sets__isnull=True,
        )

    @classmethod
    def store_library_content(
        cls, library_content: bytes, builtin: bool = False, dry_run: bool = False
    ) -> Tuple[Optional[Union["StoredLibrary", dict]], Optional[str]]:
        hash_checksum = sha256(library_content)
        if not dry_run and hash_checksum in StoredLibrary.HASH_CHECKSUM_SET:
            # We do not store the library if its hash checksum is in the database.
            return None, "libraryAlreadyLoadedError"
        try:
            library_data = yaml_safe_load(library_content)
            if not isinstance(library_data, dict):
                raise yaml.YAMLError(
                    f"The YAML content must be a dictionary but it's been interpreted as a {type(library_data).__name__} !"
                )
        except yaml.YAMLError as e:
            logger.error("Error while loading library content", error=e)
            raise e
        missing_fields = StoredLibrary.REQUIRED_FIELDS - set(library_data.keys())

        if missing_fields:
            err = "The following fields are missing : {}".format(
                ", ".join(repr(field) for field in missing_fields)
            )
            logger.error("Error while loading library content", error=err)
            raise ValueError(err)

        urn = library_data["urn"].lower()
        if not match_urn(urn):
            logger.error("Library URN is badly formatted", urn=urn)
            raise ValueError("Library URN is badly formatted")
        locale = library_data.get("locale", "en")
        version = int(library_data["version"])
        is_loaded = LoadedLibrary.objects.filter(  # We consider the library as loaded even if the loaded version is different
            urn=urn, locale=locale
        ).exists()

        if dry_run:
            objects_meta = {
                key: (1 if key in ("framework", "preset") else len(value))
                for key, value in library_data["objects"].items()
            }
            return (
                {
                    "name": library_data["name"],
                    "urn": urn,
                    "locale": locale,
                    "version": version,
                    "ref_id": library_data.get("ref_id"),
                    "description": library_data.get("description"),
                    "provider": library_data.get("provider"),
                    "packager": library_data.get("packager"),
                    "publication_date": library_data.get("publication_date"),
                    "objects_meta": objects_meta,
                    "is_loaded": is_loaded,
                    "builtin": builtin,
                    "copyright": library_data.get("copyright"),
                },
                None,
            )

        same_version_lib = StoredLibrary.objects.filter(
            urn=urn, locale=locale, version=version
        ).first()
        if same_version_lib:
            # update hash following cosmetic change (e.g. when we added publication date)
            logger.info("update hash", urn=urn)
            same_version_lib.hash_checksum = hash_checksum
            same_version_lib.save()
            return None, "libraryAlreadyLoadedError"

        if StoredLibrary.objects.filter(urn=urn, locale=locale, version__gte=version):
            return (
                None,
                "libraryOutdatedError",
            )  # We do not accept to store outdated libraries

        with transaction.atomic():
            # This code allows adding outdated libraries in the library store but they will be erased if a greater version of this library is stored.
            for outdated_library in StoredLibrary.objects.filter(
                urn=urn, locale=locale, version__lt=version
            ):
                outdated_library.delete()

            objects_meta = {
                key: (1 if key in ("framework", "preset") else len(value))
                for key, value in library_data["objects"].items()
            }

            dependencies = library_data.get(
                "dependencies", []
            )  # I don't want whitespaces in URN anymore nontheless

            library_objects = library_data["objects"]
            label_names = library_data.get("labels", [])
            filtering_labels = [
                LibraryFilteringLabel.objects.get_or_create(label=label_name)[0]
                for label_name in label_names
            ]
            new_library = StoredLibrary.objects.create(
                name=library_data["name"],
                urn=urn,
                locale=locale,
                version=version,
                ref_id=library_data["ref_id"],
                default_locale=False,  # We don't care about this value yet.
                description=library_data.get("description"),
                annotation=library_data.get("annotation"),
                copyright=library_data.get("copyright"),
                provider=library_data.get("provider"),
                packager=library_data.get("packager"),
                publication_date=library_data.get("publication_date"),
                translations=library_data.get("translations", {}),
                objects_meta=objects_meta,
                dependencies=dependencies,
                is_loaded=is_loaded,
                # We have to add a "builtin: true" line to every builtin library file.
                builtin=builtin,
                hash_checksum=hash_checksum,
                content=library_objects,
                # autoload libraries with requirement mapping sets, or that ask for it
                autoload=bool(
                    library_data.get("autoload")
                    or library_objects.get(
                        "requirement_mapping_set",
                        library_objects.get("requirement_mapping_sets"),
                    )
                ),
            )
            new_library.filtering_labels.set(filtering_labels)
            return new_library, None

    @classmethod
    def store_library_file(
        cls, fname: Path, builtin: bool = False
    ) -> Tuple[Optional["StoredLibrary"], Optional[str]]:
        with open(fname, "rb") as f:
            library_content = f.read()

        return StoredLibrary.store_library_content(library_content, builtin=builtin)

    def get_loaded_library(self) -> Optional["LoadedLibrary"]:
        if not self.is_loaded:
            return
        # Read up to three times per row when listing (id, is_update, reference count).
        if "_loaded_library" not in self.__dict__:
            self._loaded_library = LoadedLibrary.objects.filter(urn=self.urn).first()
        return self._loaded_library

    @property
    def is_update(self) -> bool:
        loaded_library = self.get_loaded_library()
        return loaded_library is not None and loaded_library.has_update

    @property
    def reference_count(self) -> int:
        loaded_library = self.get_loaded_library()
        return loaded_library.reference_count if loaded_library is not None else 0

    def load(self) -> Union[str, None]:
        from library.utils import LibraryImporter

        if LoadedLibrary.objects.filter(urn=self.urn, locale=self.locale).exists():
            return "This library has already been loaded."

        library_importer = LibraryImporter(self)
        error_msg = library_importer.import_library()
        if error_msg is None:
            self.is_loaded = True
            self.save()
        return error_msg

    @property
    def is_preset(self) -> bool:
        return bool(self.content and "preset" in self.content)

    def delete(self, *args, **kwargs):
        library_filtering_labels = list(self.filtering_labels.all())
        super().delete(*args, **kwargs)

        for library_label in library_filtering_labels:
            library_label.garbage_collect()


def backfill_framework_ref_ids(objects):
    """Derive missing framework ref_ids from the URN leaf (drafts migrated
    from the pre-LibraryDraft editor lack them). Used by to_library_dict and
    librarydraft_fingerprint alike so emission and hash never disagree."""
    frameworks = (objects or {}).get("frameworks") or []
    if not any(
        isinstance(f, dict) and f.get("urn") and not f.get("ref_id") for f in frameworks
    ):
        return objects
    return {
        **objects,
        "frameworks": [
            {**f, "ref_id": str(f["urn"]).rsplit(":", 1)[-1]}
            if isinstance(f, dict) and f.get("urn") and not f.get("ref_id")
            else f
            for f in frameworks
        ],
    }


def librarydraft_fingerprint(draft) -> str:
    """Stable hash of everything a LibraryDraft publishes (metadata + objects).

    Deterministic — unlike to_library_dict(), it reads the *stored*
    publication_date instead of defaulting to today's date, so the hash does
    not drift over time. Module-level and attribute-based so the data
    migration can apply it to historical model instances too.
    """
    payload = {
        "urn": draft.urn or f"urn:{draft.packager}:risk:library:{draft.ref_id}",
        "locale": draft.locale,
        "ref_id": draft.ref_id,
        "name": draft.name,
        "description": draft.description,
        "copyright": draft.copyright,
        "version": draft.version,
        "publication_date": draft.publication_date.isoformat()
        if draft.publication_date
        else None,
        "provider": draft.provider,
        "packager": draft.packager,
        "annotation": draft.annotation,
        "translations": draft.translations,
        "dependencies": draft.dependencies,
        "labels": draft.labels,
        "content": backfill_framework_ref_ids(draft.content),
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


class LibraryDraft(NameDescriptionMixin, FolderMixin):
    """
    Work-in-progress library authored in the builder.

    A draft is a document: it serializes to the same library YAML the tools/
    Excel converter produces, and publishing means feeding that YAML to the
    existing StoredLibrary/loader path. The builder never writes live
    referential objects (Framework/ReferenceControl/Threat/...) itself.

    Identity is (packager, ref_id): both are URN-safe slugs from which the
    draft's whole URN family is derived. They are freely editable while the
    draft has never been published; once published (or adopted from an
    existing library), the identity is frozen because external artifacts may
    reference it by URN.
    """

    # Segments used to mint URNs, hence stricter than the display-oriented
    # packager/ref_id columns of LibraryMixin (legacy libraries hold values
    # like "Paul Flatt" there).
    IDENTITY_REGEX = r"^[a-z0-9_-]+$"
    # The packager is the URN namespace (an RFC 8141 NID is at most 32
    # characters). Checked when set or changed; the column stays wider so
    # drafts predating the cap keep theirs.
    PACKAGER_MAX_LENGTH = 32

    packager = models.CharField(
        max_length=100,
        validators=[
            RegexValidator(regex=IDENTITY_REGEX, message="invalidLibraryIdentity")
        ],
        verbose_name=_("Packager"),
    )
    ref_id = models.CharField(
        max_length=100,
        validators=[
            RegexValidator(regex=IDENTITY_REGEX, message="invalidLibraryIdentity")
        ],
        verbose_name=_("Reference ID"),
    )
    # Set when the draft adopts an existing library whose URN predates the
    # minted urn:{packager}:risk:library:{ref_id} convention; null otherwise.
    # unique: at most one draft may own a published identity (NULLs — fresh
    # drafts — are exempt, as SQL uniqueness ignores them).
    urn = models.CharField(
        max_length=255, null=True, blank=True, unique=True, verbose_name=_("URN")
    )
    locale = models.CharField(max_length=100, default="en", verbose_name=_("Locale"))
    version = models.IntegerField(
        default=1, validators=[MinValueValidator(1)], verbose_name=_("Version")
    )
    provider = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Provider")
    )
    copyright = models.CharField(
        max_length=4096, blank=True, null=True, verbose_name=_("Copyright")
    )
    publication_date = models.DateField(null=True, blank=True)
    annotation = models.TextField(null=True, blank=True, verbose_name=_("Annotation"))
    translations = models.JSONField(default=dict, blank=True)
    dependencies = models.JSONField(default=list, blank=True)
    labels = models.JSONField(default=list, blank=True)
    # The library "objects" document (framework, threats, reference_controls,
    # risk_matrices, requirement_mapping_sets, metric_definitions, preset).
    content = models.JSONField(default=dict, blank=True)

    first_published_at = models.DateTimeField(null=True, blank=True)
    last_published_at = models.DateTimeField(null=True, blank=True)
    # Snapshot of what was last loaded, so the builder can tell a published
    # draft that is unchanged from one that has pending edits (see
    # has_unpublished_changes). Set together with last_published_at.
    last_published_version = models.IntegerField(null=True, blank=True)
    last_published_hash = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        verbose_name = _("Library draft")
        verbose_name_plural = _("Library drafts")

    @property
    def effective_urn(self) -> str:
        return self.urn or f"urn:{self.packager}:risk:library:{self.ref_id}"

    @property
    def identity_locked(self) -> bool:
        return self.first_published_at is not None

    def publish_fingerprint(self) -> str:
        return librarydraft_fingerprint(self)

    def mark_published(self):
        """Record the just-published snapshot. Caller saves the row."""
        self.last_published_version = self.version
        self.last_published_hash = self.publish_fingerprint()

    @property
    def has_unpublished_changes(self) -> bool:
        """True for a published (identity-committed) draft edited since its
        last publication snapshot."""
        return (
            self.identity_locked
            and self.last_published_hash is not None
            and self.publish_fingerprint() != self.last_published_hash
        )

    def to_library_dict(self) -> dict:
        """Assemble the full library document (the YAML shape) from the draft."""
        library = {
            "urn": self.effective_urn,
            "locale": self.locale,
            "ref_id": self.ref_id,
            "name": self.name,
            "description": self.description,
            "copyright": self.copyright,
            "version": self.version,
            "publication_date": self.publication_date or now().date(),
            "provider": self.provider,
            "packager": self.packager,
            "annotation": self.annotation,
        }
        library = {key: value for key, value in library.items() if value is not None}
        if self.translations:
            library["translations"] = self.translations
        if self.dependencies:
            library["dependencies"] = self.dependencies
        if self.labels:
            library["labels"] = self.labels
        library["objects"] = backfill_framework_ref_ids(self.content or {})
        return library


class LibraryUpdater:
    class ScoreChangeDetected(Exception):
        """Exception raised when score boundaries change, requiring user decision"""

        def __init__(
            self, framework_urn, prev_scores, new_scores, affected_assessments
        ):
            self.framework_urn = framework_urn
            self.prev_scores = prev_scores
            self.new_scores = new_scores
            self.affected_assessments = affected_assessments
            self.strategies = [
                {"name": "clamp", "description": "clampDescription", "action": "clamp"},
                {"name": "reset", "description": "resetDescription", "action": "reset"},
                {
                    "name": "ruleOfThree",
                    "description": "ruleOfThreeDescription",
                    "action": "rule_of_three",
                },
            ]
            super().__init__("Score boundaries changed, user decision required")

    def __init__(
        self,
        old_library: "LoadedLibrary",
        new_library: StoredLibrary,
        strategy: Optional[str] = None,
    ):
        self.old_library = old_library
        self.new_library = new_library
        self.strategy = strategy
        new_library_content = self.new_library.content
        self.dependencies: List[str] = self.new_library.dependencies or []
        self.i18n_object_dict = {
            "locale": self.old_library.locale,
            "default_locale": self.old_library.default_locale,
        }
        self.referential_object_dict = {
            "provider": self.new_library.provider,
        }

        # The "framework" field will be ignored if the "frameworks" field is defined.
        self.new_frameworks = new_library_content.get(
            "frameworks"
        ) or new_library_content.get("framework")
        if isinstance(self.new_frameworks, dict):
            self.new_frameworks = [self.new_frameworks]

        # The "risk_matrix" field will be ignored if the "risk_matrices" field is defined.
        self.new_matrices = new_library_content.get(
            "risk_matrices"
        ) or new_library_content.get("risk_matrix")
        if isinstance(self.new_matrices, dict):
            self.new_matrices = [self.new_matrices]

        # The "requirement_mapping_sets" field will be ignored if the "requirement_mapping_set" field is defined.
        self.new_requirement_mapping_sets = new_library_content.get(
            "requirement_mapping_sets"
        ) or new_library_content.get("requirement_mapping_set")
        if isinstance(self.new_requirement_mapping_sets, dict):
            self.new_requirement_mapping_sets = [self.new_requirement_mapping_sets]

        self.ttp_catalogs = new_library_content.get("ttp_catalogs", [])
        self.tactics = new_library_content.get("tactics", [])
        self.techniques = new_library_content.get("techniques", [])
        self.threats = new_library_content.get("threats", [])
        self.reference_controls = new_library_content.get("reference_controls", [])
        self.metric_definitions = new_library_content.get("metric_definitions", [])
        self.audit_guides = new_library_content.get("audit_guides", [])

        self.new_quick_forms = new_library_content.get("quick_forms")
        if isinstance(self.new_quick_forms, dict):
            self.new_quick_forms = [self.new_quick_forms]

    def update_dependencies(self) -> Union[str, None]:
        for dependency_urn in self.dependencies:
            possible_dependencies = [*LoadedLibrary.objects.filter(urn=dependency_urn)]
            if (
                not possible_dependencies
            ):  # This part of the code hasn't been tested yet
                stored_dependencies = [
                    *StoredLibrary.objects.filter(urn=dependency_urn)
                ]
                if not stored_dependencies:
                    return "dependencyNotFound"
                dependency = stored_dependencies[0]
                for i in range(1, len(stored_dependencies)):
                    stored_dependency = stored_dependencies[i]
                    if stored_dependency.locale == self.old_library.locale:
                        dependency = stored_dependency
                if error_msg := dependency.load():
                    return error_msg
                continue

            dependency = possible_dependencies[0]
            for i in range(1, len(possible_dependencies)):
                possible_dependency = possible_dependencies[i]
                if possible_dependency.locale == self.old_library.locale:
                    dependency = possible_dependency

            if (error_msg := dependency.update(self.strategy)) not in [
                None,
                "libraryHasNoUpdate",
            ]:
                return error_msg

    def _resolve_ref(self, model, urn, field, referrer):
        # absent clears the link; unresolvable is a data bug
        if not urn:
            return None
        obj = model.objects.filter(urn=urn.lower()).first()
        if obj is None:
            raise ValueError(f"Unknown {field} '{urn}' referenced in '{referrer}'.")
        return obj

    def update_ttp_catalogs(self):
        from sec_intel.models import TTPCatalog

        for catalog in self.ttp_catalogs:
            TTPCatalog.objects.update_or_create(
                urn=catalog["urn"].lower(),
                defaults=catalog,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **catalog,
                    "library": self.old_library,
                },
            )

    def update_tactics(self):
        from sec_intel.models import TTPCatalog, Tactic

        for index, tactic in enumerate(self.tactics):
            fields = {k: v for k, v in tactic.items() if k != "catalog_urn"}
            fields.setdefault("order_id", index)
            fields["catalog"] = self._resolve_ref(
                TTPCatalog, tactic.get("catalog_urn"), "TTP catalog", tactic["urn"]
            )
            Tactic.objects.update_or_create(
                urn=tactic["urn"].lower(),
                defaults=fields,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **fields,
                    "library": self.old_library,
                },
            )

    def update_techniques(self):
        from sec_intel.models import TTPCatalog, Tactic, Technique

        # not concrete fields, so they cannot go through update_or_create()
        deferred_keys = ("catalog_urn", "parent_urn", "tactics", "reference_controls")
        pending = {}

        for index, technique in enumerate(self.techniques):
            deferred = {key: technique.get(key) for key in deferred_keys}
            fields = {k: v for k, v in technique.items() if k not in deferred_keys}
            fields.setdefault("order_id", index)
            # omitted fields must reset, not stay stale
            fields.setdefault("is_deprecated", False)
            for clearable in ("description", "annotation", "groups"):
                fields.setdefault(clearable, None)
            fields["catalog"] = self._resolve_ref(
                TTPCatalog, deferred["catalog_urn"], "TTP catalog", technique["urn"]
            )
            obj, _ = Technique.objects.update_or_create(
                urn=technique["urn"].lower(),
                defaults=fields,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **fields,
                    "library": self.old_library,
                },
            )
            pending[obj] = deferred

        for obj, deferred in pending.items():
            obj.parent = self._resolve_ref(
                Technique, deferred["parent_urn"], "parent technique", obj.urn
            )
            obj.save(update_fields=["parent"])
            for field, model in (
                ("tactics", Tactic),
                ("reference_controls", ReferenceControl),
            ):
                targets = model.objects.filter(
                    urn__in=[u.lower() for u in deferred[field] or []]
                )
                if targets.exists() or getattr(obj, field).exists():
                    getattr(obj, field).set(targets)

        # flagged rather than deleted: user data may point at these
        incoming = {t["urn"].lower() for t in self.techniques}
        if incoming:
            Technique.objects.filter(library=self.old_library).exclude(
                urn__in=incoming
            ).update(is_deprecated=True)

    def update_threats(self):
        for threat in self.threats:
            normalized_urn = threat["urn"].lower()
            Threat.objects.update_or_create(
                urn=normalized_urn,
                defaults=threat,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **threat,
                    "library": self.old_library,
                },
            )

    def update_reference_controls(self):
        for reference_control in self.reference_controls:
            normalized_urn = reference_control["urn"].lower()
            ReferenceControl.objects.update_or_create(
                urn=normalized_urn,
                defaults=reference_control,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **reference_control,
                    "library": self.old_library,
                },
            )

    def audit_guides_error(self) -> str | None:
        """Refuse, before anything changes, guides that would break the pre-read
        or take over a guide another library owns."""
        from library.utils import AuditGuideImporter

        guides = self.audit_guides
        if not isinstance(guides, list) or any(
            AuditGuideImporter(g).is_valid() for g in guides
        ):
            return "invalidLibraryUpdate"
        urns = [g["urn"].lower() for g in guides]
        if (
            len(set(urns)) != len(urns)
            or AuditGuide.objects.filter(urn__in=urns)
            .exclude(library=self.old_library)
            .exists()
        ):
            return "invalidLibraryUpdate"
        return None

    def update_audit_guides(self):
        # Guides the new version no longer ships go, so none lingers to compete.
        AuditGuide.objects.filter(library=self.old_library).exclude(
            urn__in=[g["urn"].lower() for g in self.audit_guides]
        ).delete()
        for guide in self.audit_guides:
            fields = AuditGuide.fields_from(guide)
            AuditGuide.objects.update_or_create(
                urn=guide["urn"].lower(),
                defaults=fields,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **fields,
                    "library": self.old_library,
                },
            )

    def update_metric_definitions(self):
        from metrology.models import MetricDefinition

        for metric_definition in self.metric_definitions:
            normalized_urn = metric_definition["urn"].lower()
            # Handle unit lookup by name
            unit = None
            if unit_name := metric_definition.get("unit"):
                unit = Terminology.objects.filter(
                    name=unit_name,
                    field_path=Terminology.FieldPath.METRIC_UNIT,
                ).first()
                metric_definition = {**metric_definition, "unit": unit}
            else:
                metric_definition = {**metric_definition}
                metric_definition.pop("unit", None)

            MetricDefinition.objects.update_or_create(
                urn=normalized_urn,
                defaults=metric_definition,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **metric_definition,
                    "library": self.old_library,
                },
            )

    @staticmethod
    def prune_stale_implementation_groups(framework, compliance_assessments):
        """Drop selected IG ref_ids that the updated framework no longer defines.

        A renamed ref_id is indistinguishable from a removed one, so both are dropped;
        the selection has to be made again by the user.
        """
        from automation.models import PostureAssessment

        valid_implementation_groups = {
            group.get("ref_id")
            for group in framework.implementation_groups_definition or []
            if isinstance(group, dict) and group.get("ref_id")
        }

        for model, objects in (
            (ComplianceAssessment, compliance_assessments),
            (PostureAssessment, PostureAssessment.objects.filter(framework=framework)),
        ):
            stale_objects = []
            for obj in objects:
                selected_groups = obj.selected_implementation_groups or []
                cleaned_groups = [
                    group
                    for group in selected_groups
                    if group in valid_implementation_groups
                ]
                if cleaned_groups != selected_groups:
                    obj.selected_implementation_groups = cleaned_groups
                    stale_objects.append(obj)

            if stale_objects:
                model.objects.bulk_update(
                    stale_objects,
                    ["selected_implementation_groups"],
                    batch_size=100,
                )

        # Campaign entries are {"value": <ref_id>, "framework": <framework id>} and
        # span several frameworks, so only this framework's entries are pruned.
        framework_id = str(framework.id)
        stale_campaigns = []
        for campaign in Campaign.objects.filter(frameworks=framework):
            selected_groups = campaign.selected_implementation_groups or []
            cleaned_groups = [
                group
                for group in selected_groups
                if not (
                    isinstance(group, dict) and group.get("framework") == framework_id
                )
                or group.get("value") in valid_implementation_groups
            ]
            if cleaned_groups != selected_groups:
                campaign.selected_implementation_groups = cleaned_groups
                stale_campaigns.append(campaign)

        if stale_campaigns:
            Campaign.objects.bulk_update(
                stale_campaigns,
                ["selected_implementation_groups"],
                batch_size=100,
            )

    def update_frameworks(self):
        """
        Update frameworks with score change handling.

         Behavior (score-boundary updates only)
            self.strategy: One of:
                - None: Check for changes and raise exception if detected
                - 'clamp': Clamp existing scores to new boundaries (default behavior)
                - 'reset': Reset all scores to None
                - 'rule_of_three': Apply proportional scaling from old to new range
        """
        for new_framework in self.new_frameworks:
            with transaction.atomic():
                requirement_nodes = new_framework["requirement_nodes"]
                framework_dict = {**new_framework}
                del framework_dict["requirement_nodes"]
                framework_dict["urn"] = framework_dict["urn"].lower()
                if "outcomes_definition" not in framework_dict:
                    framework_dict["outcomes_definition"] = []
                # An omitted IG definition means that the framework no longer defines implementation groups.
                framework_dict.setdefault("implementation_groups_definition", None)
                # Same for the result rule: dropping the key reverts to the default.
                framework_dict.setdefault(
                    "result_aggregation", Framework.ResultAggregation.PER_ANSWER
                )
                Framework.validate_result_aggregation(
                    framework_dict["result_aggregation"]
                )
                # Same for the scoring properties: omitted means back to the defaults.
                framework_dict.setdefault("score_scale_locked", False)
                framework_dict.setdefault("score_calculation_method", "average")
                framework_dict.setdefault("anchor_na_to_target", False)
                framework_dict.setdefault("target_score", None)
                Framework.validate_score_calculation_method(
                    framework_dict["score_calculation_method"]
                )
                Framework.validate_scoring_defaults(
                    min_score=framework_dict.get("min_score", 0),
                    max_score=framework_dict.get("max_score", 100),
                    anchor_na_to_target=framework_dict["anchor_na_to_target"],
                    target_score=framework_dict["target_score"],
                    implementation_groups_definition=framework_dict[
                        "implementation_groups_definition"
                    ],
                )
                prev_fw = Framework.objects.filter(urn=framework_dict["urn"]).first()
                prev_min = getattr(prev_fw, "min_score", None)
                prev_max = getattr(prev_fw, "max_score", None)
                prev_def = getattr(prev_fw, "scores_definition", None)
                had_outcomes = bool(getattr(prev_fw, "outcomes_definition", None))
                prev_aggregation = getattr(prev_fw, "result_aggregation", None)

                new_framework, _ = Framework.objects.update_or_create(
                    urn=framework_dict["urn"],
                    defaults=framework_dict,
                    create_defaults={
                        **self.referential_object_dict,
                        **self.i18n_object_dict,
                        **framework_dict,
                        "library": self.old_library,
                    },
                )

                aggregation_changed = (
                    prev_fw is not None
                    and prev_aggregation != new_framework.result_aggregation
                )

                # update requirement_nodes
                requirement_node_urns = set(
                    rc.urn.lower()
                    for rc in RequirementNode.objects.filter(framework=new_framework)
                )
                new_requirement_node_urns = set(
                    rc["urn"].lower() for rc in requirement_nodes
                )
                deleted_requirement_node_urns = (
                    requirement_node_urns - new_requirement_node_urns
                )

                for requirement_node_urn in deleted_requirement_node_urns:
                    requirement_node = RequirementNode.objects.filter(
                        urn=requirement_node_urn
                    ).first()
                    if requirement_node is not None:
                        requirement_node.delete()

                involved_library_urns = [*self.dependencies, self.old_library.urn]
                involved_libraries = LoadedLibrary.objects.filter(
                    urn__in=involved_library_urns
                )
                objects_tracked = {}

                for threat in Threat.objects.filter(library__in=involved_libraries):
                    objects_tracked[threat.urn.lower()] = threat

                for rc in ReferenceControl.objects.filter(
                    library__in=involved_libraries
                ):
                    objects_tracked[rc.urn.lower()] = rc

                compliance_assessments = [
                    *ComplianceAssessment.objects.filter(
                        framework=new_framework
                    ).select_related("folder", "perimeter")
                ]

                self.prune_stale_implementation_groups(
                    new_framework, compliance_assessments
                )

                if had_outcomes or new_framework.outcomes_definition:
                    for ca in compliance_assessments:
                        defer_outcome_evaluation(ca.pk)

                existing_requirement_node_objects = {
                    rn.urn.lower(): rn
                    for rn in RequirementNode.objects.filter(framework=new_framework)
                }
                question_urns_by_node_id = defaultdict(set)
                for node_id, question_urn in Question.objects.filter(
                    requirement_node__framework=new_framework
                ).values_list("requirement_node_id", "urn"):
                    question_urns_by_node_id[node_id].add(question_urn)
                existing_requirement_assessment_objects = defaultdict(list)
                for ra in RequirementAssessment.objects.filter(
                    requirement__framework=new_framework
                ).select_related("compliance_assessment", "requirement__framework"):
                    existing_requirement_assessment_objects[
                        ra.requirement.urn.lower()
                    ].append(ra)

                requirement_assessment_objects_to_create = []
                requirement_assessment_objects_to_update = []
                # Parallel set for O(1) dedup; `ra not in <list>` is O(N) via Django __eq__.
                ra_pks_to_update = set()
                answers_changed_ca_ids = set()
                requirement_node_objects_to_update = []
                order_id = 0
                all_fields_to_update = set()
                # Omitting one of these nullable fields in a new version must clear its previous value.
                # min_score/max_score are kept: existing scores were recorded on that scale.
                clearable_requirement_node_fields = (
                    "ref_id",
                    "name",
                    "description",
                    "annotation",
                    "typical_evidence",
                    "visibility_expression",
                    "implementation_groups",
                    "scores_definition_ref",
                    "target_score",
                )
                requirement_node_defaults = {
                    "weight": 1,
                    "importance": RequirementNode.Importance.UNDEFINED,
                    "display_mode": RequirementNode.DisplayMode.DEFAULT,
                    "evidence_required": False,
                }

                # Check if score boundaries changed (triggers warning + strategy prompt)
                score_boundaries_changed = (
                    prev_min != new_framework.min_score
                    or prev_max != new_framework.max_score
                )
                scores_definition_changed = prev_def != new_framework.scores_definition

                # If scores changed and no strategy provided, raise exception for frontend to handle
                if (
                    score_boundaries_changed
                    and self.strategy is None
                    and compliance_assessments
                ):
                    # Check which assessments would be affected
                    affected_cas = [
                        ca
                        for ca in compliance_assessments
                        if (ca.min_score == prev_min and ca.max_score == prev_max)
                    ]

                    if affected_cas:
                        raise self.ScoreChangeDetected(
                            framework_urn=new_framework.urn,
                            prev_scores={
                                "min_score": prev_min,
                                "max_score": prev_max,
                                "scores_definition": prev_def,
                            },
                            new_scores={
                                "min_score": new_framework.min_score,
                                "max_score": new_framework.max_score,
                                "scores_definition": new_framework.scores_definition,
                            },
                            affected_assessments=[ca.id for ca in affected_cas],
                        )

                # Update compliance assessments score boundaries
                compliance_assessments_to_update = []
                ca_with_scale_change = []
                ca_bounds = {}
                for ca in compliance_assessments:
                    # preserve user overrides: update only if CA still equals previous framework defaults
                    scale_on_prev_defaults = (
                        ca.min_score == prev_min and ca.max_score == prev_max
                    )
                    # An empty definition means "no labels" whether stored as [] or None.
                    definition_on_prev_defaults = (ca.scores_definition or None) == (
                        prev_def or None
                    )
                    preset_dropped = False

                    needs_update = False
                    if scale_on_prev_defaults and score_boundaries_changed:
                        ca.min_score = new_framework.min_score
                        ca.max_score = new_framework.max_score
                        needs_update = True
                        ca_with_scale_change.append(ca)
                        # The audit follows the framework now; a preset's catalog
                        # labels (and wording overrides) no longer apply.
                        if ca.score_scale_preset:
                            ca.score_scale_preset = None
                            preset_dropped = True
                    # Labels only follow the framework together with its range:
                    # an audit on its own range keeps its own (possibly empty)
                    # labels, even when that range matches the new framework's.
                    range_follows = scale_on_prev_defaults
                    if (
                        (
                            definition_on_prev_defaults
                            and range_follows
                            and not ca.score_scale_preset
                        )
                        or preset_dropped
                    ) and (scores_definition_changed or preset_dropped):
                        ca.scores_definition = new_framework.scores_definition
                        needs_update = True
                    if needs_update:
                        compliance_assessments_to_update.append(ca)

                if compliance_assessments_to_update:
                    ComplianceAssessment.objects.bulk_update(
                        compliance_assessments_to_update,
                        [
                            "min_score",
                            "max_score",
                            "scores_definition",
                            "score_scale_preset",
                        ],
                        batch_size=100,
                    )
                    ca_bounds = {
                        ca.id: (
                            (
                                ca.min_score
                                if ca.min_score is not None
                                else (
                                    new_framework.min_score
                                    if new_framework.min_score is not None
                                    else 0
                                )
                            ),
                            (
                                ca.max_score
                                if ca.max_score is not None
                                else (
                                    new_framework.max_score
                                    if new_framework.max_score is not None
                                    else 100
                                )
                            ),
                        )
                        for ca in ca_with_scale_change
                    }

                # main loop by requirement_node
                for requirement_node in requirement_nodes:
                    urn = requirement_node["urn"].lower()
                    questions = requirement_node.get("questions")

                    requirement_node_dict = {
                        k: v
                        for k, v in requirement_node.items()
                        if k
                        not in [
                            "urn",
                            "depth",
                            "reference_controls",
                            "threats",
                            "questions",
                        ]
                    }
                    if requirement_node_dict.get("parent_urn"):
                        requirement_node_dict["parent_urn"] = requirement_node_dict[
                            "parent_urn"
                        ].lower()
                    requirement_node_dict["order_id"] = order_id
                    order_id += 1
                    # Omitted or explicit null falls back to the default.
                    for field, default in requirement_node_defaults.items():
                        if requirement_node_dict.get(field) is None:
                            requirement_node_dict[field] = default
                    # Same strict parse as the importer.
                    requirement_node_dict["evidence_required"] = (
                        requirement_node_dict["evidence_required"] is True
                    )

                    if urn in existing_requirement_node_objects:
                        requirement_node_object = existing_requirement_node_objects[urn]
                        # Consider omissions before applying imported values.
                        for field in clearable_requirement_node_fields:
                            requirement_node_dict.setdefault(field, None)
                        for key, value in requirement_node_dict.items():
                            setattr(requirement_node_object, key, value)
                        requirement_node_object.clean()
                        all_fields_to_update.update(requirement_node_dict.keys())
                        requirement_node_objects_to_update.append(
                            requirement_node_object
                        )
                    else:
                        requirement_node_object = RequirementNode.objects.create(
                            urn=urn,
                            framework=new_framework,
                            **self.referential_object_dict,
                            **self.i18n_object_dict,
                            **requirement_node_dict,
                        )
                        requirement_node_object.clean()
                        for ca in compliance_assessments:
                            requirement_assessment_objects_to_create.append(
                                RequirementAssessment(
                                    compliance_assessment=ca,
                                    requirement=requirement_node_object,
                                    folder=(
                                        ca.folder
                                        or (
                                            ca.perimeter.folder
                                            if ca.perimeter
                                            else Folder.get_root_folder()
                                        )
                                    ),
                                )
                            )

                    # A node that lost all its questions omits the key.
                    if (
                        questions is None
                        and requirement_node_object.pk in question_urns_by_node_id
                    ):
                        questions = {}

                    previous_question_urns = question_urns_by_node_id.get(
                        requirement_node_object.pk, set()
                    )

                    # Sync questions for both new and existing nodes
                    if questions is not None:
                        _sync_questions_from_data(requirement_node_object, questions)

                    # Pre-fetch questions for this node once (used by all RAs below)
                    _cached_new_questions = (
                        list(
                            Question.objects.filter(
                                requirement_node=requirement_node_object
                            ).prefetch_related("choices")
                        )
                        if questions is not None
                        else []
                    )
                    # Pruned questions cascade-delete their answers before the RA loop.
                    questions_removed = bool(
                        previous_question_urns - {q.urn for q in _cached_new_questions}
                    )

                    # update answers or score for each ra for the current requirement_node, when relevant
                    for ra in existing_requirement_assessment_objects.get(urn, []):
                        # Runs regardless of is_scored/score: a pin on a null
                        # score would otherwise survive the reset and freeze
                        # the RA against future recomputes.
                        if (
                            self.strategy == "reset"
                            and ra.is_score_overridden
                            and ra.compliance_assessment in ca_with_scale_change
                        ):
                            ra.is_score_overridden = False
                            if ra.pk not in ra_pks_to_update:
                                ra_pks_to_update.add(ra.pk)
                                requirement_assessment_objects_to_update.append(ra)

                        # Every stored value moves to the new range, ticked or not,
                        # so none is left outside it.
                        if (
                            ra.compliance_assessment in ca_with_scale_change
                            and requirement_node_object.min_score is None
                            and requirement_node_object.max_score is None
                            and (
                                ra.score is not None
                                or ra.documentation_score is not None
                            )
                        ):
                            default_min = (
                                0
                                if new_framework.min_score is None
                                else new_framework.min_score
                            )
                            default_max = (
                                100
                                if new_framework.max_score is None
                                else new_framework.max_score
                            )
                            ca_min, ca_max = ca_bounds.get(
                                ra.compliance_assessment_id, (default_min, default_max)
                            )

                            def transform_value(value):
                                """
                                Apply the same transformation logic as for 'score'
                                to any numerical value (including documentation_score).
                                Returns the transformed value or the original one.
                                """
                                if value is None:
                                    return None

                                if self.strategy == "reset":
                                    return None

                                elif self.strategy == "rule_of_three":
                                    if (
                                        prev_min is not None
                                        and prev_max is not None
                                        and prev_min != prev_max
                                    ):
                                        return rescale_score(
                                            value,
                                            (prev_min, prev_max),
                                            (ca_min, ca_max),
                                        )
                                    else:
                                        # Old range invalid → clamp
                                        return min(max(value, ca_min), ca_max)

                                else:  # clamp
                                    return min(max(value, ca_min), ca_max)

                            # -------- Strategy application for main score --------
                            old_score = ra.score
                            new_score = transform_value(old_score)

                            if new_score != old_score:
                                ra.score = new_score
                                # An unticked (stale) score must not become scored.
                                if ra.is_scored:
                                    ra.is_scored = (
                                        new_score is not None
                                        and self.strategy != "reset"
                                    )
                                if ra.pk not in ra_pks_to_update:
                                    ra_pks_to_update.add(ra.pk)
                                    requirement_assessment_objects_to_update.append(ra)

                            # -------- Strategy application for documentation_score --------
                            if hasattr(ra, "documentation_score"):
                                old_doc_score = ra.documentation_score
                                new_doc_score = transform_value(old_doc_score)

                                if new_doc_score != old_doc_score:
                                    ra.documentation_score = new_doc_score
                                    if ra.pk not in ra_pks_to_update:
                                        ra_pks_to_update.add(ra.pk)
                                        requirement_assessment_objects_to_update.append(
                                            ra
                                        )

                        if questions is None:
                            if ra.pk not in ra_pks_to_update:
                                ra_pks_to_update.add(ra.pk)
                                requirement_assessment_objects_to_update.append(ra)
                            continue

                        # Sync Answer objects for existing requirement assessments
                        # when the question set changes during a library update
                        existing_answers = {
                            a.question.urn: a
                            for a in Answer.objects.filter(
                                requirement_assessment=ra
                            ).select_related("question")
                        }
                        new_questions = _cached_new_questions

                        ra_changed = questions_removed or aggregation_changed
                        if questions_removed:
                            answers_changed_ca_ids.add(ra.compliance_assessment_id)
                        for q in new_questions:
                            if q.urn not in existing_answers:
                                # New question: create empty answer
                                Answer.objects.create(
                                    requirement_assessment=ra,
                                    question=q,
                                    folder=ra.folder,
                                )
                                answers_changed_ca_ids.add(ra.compliance_assessment_id)
                                ra_changed = True
                            else:
                                # Existing question: validate answer against new choices
                                answer = existing_answers[q.urn]
                                valid_pks = set(q.choices.values_list("id", flat=True))
                                changed = False
                                if q.type in (
                                    Question.Type.UNIQUE_CHOICE,
                                    Question.Type.MULTIPLE_CHOICE,
                                ):
                                    current_pks = set(
                                        answer.selected_choices.values_list(
                                            "id", flat=True
                                        )
                                    )
                                    invalid_pks = current_pks - valid_pks
                                    if invalid_pks:
                                        answer.selected_choices.remove(
                                            *QuestionChoice.objects.filter(
                                                id__in=invalid_pks
                                            )
                                        )
                                        changed = True
                                if changed:
                                    answers_changed_ca_ids.add(
                                        ra.compliance_assessment_id
                                    )
                                    ra_changed = True

                        # Remove answers for questions that no longer exist
                        new_question_urns = {q.urn for q in new_questions}
                        for urn, answer in existing_answers.items():
                            if urn not in new_question_urns:
                                answer.delete()
                                answers_changed_ca_ids.add(ra.compliance_assessment_id)
                                ra_changed = True

                        if ra_changed:
                            ra.recompute_assessment()
                            if ra.pk not in ra_pks_to_update:
                                ra_pks_to_update.add(ra.pk)
                                requirement_assessment_objects_to_update.append(ra)

                    # Sync threats linked to the requirement_node. Use .set()
                    # (not add-only): a link removed in the new version must be
                    # removed from the live node too.
                    new_threats = []
                    for threat_urn in requirement_node.get("threats") or []:
                        normalized_threat_urn = threat_urn.lower()
                        threat_object = (
                            objects_tracked.get(normalized_threat_urn)
                            or Threat.objects.filter(urn=normalized_threat_urn).first()
                        )
                        if threat_object:
                            new_threats.append(threat_object)
                    if new_threats or requirement_node_object.threats.exists():
                        requirement_node_object.threats.set(new_threats)

                    # Sync reference_controls linked to the requirement_node.
                    new_reference_controls = []
                    for rc_urn in requirement_node.get("reference_controls") or []:
                        normalized_rc_urn = rc_urn.lower()
                        rc_object = (
                            objects_tracked.get(normalized_rc_urn)
                            or ReferenceControl.objects.filter(
                                urn=normalized_rc_urn
                            ).first()
                        )
                        if rc_object:
                            new_reference_controls.append(rc_object)
                    if (
                        new_reference_controls
                        or requirement_node_object.reference_controls.exists()
                    ):
                        requirement_node_object.reference_controls.set(
                            new_reference_controls
                        )

                # Fix for the dual bulk_update issue - consolidate into one update
                if requirement_node_objects_to_update:
                    fields_to_update = sorted(all_fields_to_update)
                    RequirementNode.objects.bulk_update(
                        requirement_node_objects_to_update,
                        fields_to_update,
                        batch_size=200,
                    )

                if requirement_assessment_objects_to_update:
                    RequirementAssessment.objects.bulk_update(
                        requirement_assessment_objects_to_update,
                        [
                            "score",
                            "is_scored",
                            "is_score_overridden",
                            "documentation_score",
                            "result",
                        ],
                        batch_size=100,
                    )
                    # bulk_update skips RequirementAssessment.save(), which
                    # re-evaluates outcomes when a score changes.
                    for ca in ca_with_scale_change:
                        defer_outcome_evaluation(ca.pk)

                # Keep selected_implementation_groups consistent for dynamic frameworks
                # This must run even if no RA scalar fields changed, because answer
                # M2M changes (selected_choices) can affect implementation groups.
                if answers_changed_ca_ids and new_framework.is_dynamic():
                    for ca in ComplianceAssessment.objects.filter(
                        id__in=answers_changed_ca_ids
                    ):
                        update_selected_implementation_groups(ca)

                if requirement_assessment_objects_to_create:
                    created_ras = RequirementAssessment.objects.bulk_create(
                        requirement_assessment_objects_to_create, batch_size=100
                    )

                    # Seed answers for newly created assessments
                    answers_to_create = []
                    # Mapping to find assessments by requirement_id
                    ra_by_req = defaultdict(list)
                    for ra in created_ras:
                        ra_by_req[ra.requirement_id].append(ra)

                    new_req_ids = list(ra_by_req.keys())
                    if new_req_ids:
                        # Prefetch all questions for these new requirements
                        questions = Question.objects.filter(
                            requirement_node_id__in=new_req_ids
                        )
                        for question in questions:
                            ras = ra_by_req.get(question.requirement_node_id, [])
                            for ra in ras:
                                answers_to_create.append(
                                    Answer(
                                        requirement_assessment=ra,
                                        question=question,
                                        folder=ra.folder,
                                    )
                                )

                    if answers_to_create:
                        Answer.objects.bulk_create(answers_to_create, batch_size=500)

    def update_quick_forms(self):
        """Upsert quick forms, pages and questions by URN, prune what the new
        version dropped, then reconcile every live response: seed answers for
        new questions, drop selections that no longer exist, re-evaluate."""
        from core.quick_form_ratings import expand_scales

        for new_quick_form in self.new_quick_forms:
            with transaction.atomic():
                new_quick_form = expand_scales(new_quick_form)
                pages = new_quick_form.get("pages") or []
                urn = new_quick_form["urn"].lower()
                form_fields = {
                    "urn": urn,
                    "ref_id": new_quick_form.get("ref_id"),
                    "name": new_quick_form.get("name"),
                    "description": new_quick_form.get("description"),
                    "annotation": new_quick_form.get("annotation"),
                    "translations": new_quick_form.get("translations", {}),
                    "outcomes_definition": new_quick_form.get("outcomes_definition")
                    or [],
                    "scores_definition": new_quick_form.get("scores_definition"),
                    "scales_definition": new_quick_form.get("scales_definition") or [],
                    "ref_id_prefix": new_quick_form.get("ref_id_prefix") or "",
                    "title_question_urn": (
                        new_quick_form.get("title_question_urn") or ""
                    ).lower(),
                    "subject_question_urn": (
                        new_quick_form.get("subject_question_urn") or ""
                    ).lower(),
                    "on_accept": new_quick_form.get("on_accept") or [],
                    "urn_namespace": urn.split(":")[1]
                    if urn.startswith("urn:")
                    else "custom",
                }
                quick_form, _ = QuickForm.objects.update_or_create(
                    urn=urn,
                    defaults=form_fields,
                    create_defaults={
                        **self.referential_object_dict,
                        **self.i18n_object_dict,
                        **form_fields,
                        "library": self.old_library,
                        "always_review": bool(new_quick_form.get("always_review")),
                    },
                )

                # Question URNs a submitted or closed response has answered.
                # Computed before any sync, and protected from every prune below.
                decided_question_urns = set(
                    Answer.objects.filter(
                        response__quick_form=quick_form,
                        question__page__quick_form=quick_form,
                    )
                    .exclude(response__status=QuickFormResponse.Status.DRAFT)
                    .values_list("question__urn", flat=True)
                )
                # Choices any response selected, drafts included: a renamed level
                # must not empty a draft's answers.
                decided_choice_urns = set(
                    QuestionChoice.objects.filter(
                        choice_answers__response__quick_form=quick_form
                    ).values_list("urn", flat=True)
                )
                # A draft is no record, but it can be weeks of writing (a DPIA):
                # questions it answered are kept too, with their pages.
                decided_question_urns |= {
                    answer.question.urn
                    for answer in Answer.objects.filter(
                        response__quick_form=quick_form,
                        question__page__quick_form=quick_form,
                        response__status=QuickFormResponse.Status.DRAFT,
                    )
                    .select_related("question")
                    .prefetch_related("selected_choices", "attachments")
                    if answer.value not in (None, "", [])
                    or answer.selected_choices.all()
                    or answer.attachments.all()
                }

                incoming_page_urns = set()
                for order, page in enumerate(pages):
                    page_urn = page["urn"].lower()
                    incoming_page_urns.add(page_urn)
                    page_fields = {
                        "ref_id": page.get("ref_id"),
                        "name": page.get("name"),
                        "description": page.get("description"),
                        "annotation": page.get("annotation"),
                        "translations": page.get("translations", {}),
                        "order": order,
                        "visibility_expression": page.get("visibility_expression"),
                        "aggregation": normalize_page_aggregation(
                            page.get("aggregation")
                        ),
                        "facts": page.get("facts") or [],
                        "is_removed": False,
                    }
                    page_object, _ = QuickFormPage.objects.update_or_create(
                        quick_form=quick_form,
                        urn=page_urn,
                        defaults=page_fields,
                        create_defaults={
                            **self.referential_object_dict,
                            **self.i18n_object_dict,
                            **page_fields,
                            "folder": Folder.get_root_folder(),
                        },
                    )
                    questions = page.get("questions")
                    _sync_questions_from_data(
                        page_object,
                        questions if isinstance(questions, dict) else {},
                        protected_urns=decided_question_urns,
                        protected_choice_urns=decided_choice_urns,
                    )
                # Dropped pages cascade to their questions and their answers, so a
                # page a decided response answered is kept and flagged removed
                # instead of pruned: its record is what the decision was made on.
                prunable = quick_form.pages.exclude(urn__in=incoming_page_urns)
                for stale_page in prunable:
                    if decided_question_urns & {
                        q.urn for q in stale_page.questions.all()
                    }:
                        logger.warning(
                            "quick_form_page_kept_for_decided_responses",
                            quick_form=quick_form.urn,
                            page=stale_page.urn,
                        )
                        _sync_questions_from_data(
                            stale_page,
                            {},
                            protected_urns=decided_question_urns,
                            protected_choice_urns=decided_choice_urns,
                        )
                        stale_page.is_removed = True
                        stale_page.save(update_fields=["is_removed"])
                        continue
                    stale_page.delete()

                # A blank row would otherwise keep a removed question in a draft,
                # and in the record it becomes once submitted.
                removed_draft_rows = Answer.objects.filter(
                    response__quick_form=quick_form,
                    response__status=QuickFormResponse.Status.DRAFT,
                    question__is_removed=True,
                )
                removed_draft_rows.exclude(
                    id__in=removed_draft_rows.filter(Answer.answered_q()).values("id")
                ).delete()
                questions = list(
                    Question.objects.filter(
                        page__quick_form=quick_form
                    ).prefetch_related("choices")
                )
                # Only responses still being filled are reconciled. A submitted or
                # closed response is the record a decision was made on: seeding new
                # answers, dropping selections or recomputing its score and outcome
                # would rewrite history a library upgrade has no business touching.
                for response in QuickFormResponse.objects.filter(
                    quick_form=quick_form,
                    status=QuickFormResponse.Status.DRAFT,
                ):
                    existing_answers = {
                        a.question_id: a
                        for a in response.answers.prefetch_related("selected_choices")
                    }
                    for question in questions:
                        answer = existing_answers.get(question.id)
                        if answer is None:
                            if question.is_removed:
                                continue
                            Answer.objects.create(
                                response=response,
                                question=question,
                                folder=response.folder,
                            )
                            continue
                        if question.type in (
                            Question.Type.UNIQUE_CHOICE,
                            Question.Type.MULTIPLE_CHOICE,
                        ):
                            valid_pks = {c.id for c in question.choices.all()}
                            invalid = [
                                c
                                for c in answer.selected_choices.all()
                                if c.id not in valid_pks
                            ]
                            if invalid:
                                answer.selected_choices.remove(*invalid)
                    response.recompute()

    def update_risk_matrices(self):
        for matrix in self.new_matrices:
            json_definition_keys = {
                "grid",
                "probability",
                "impact",
                "risk",
                "strength_of_knowledge",
                "ebios_rm",
            }  # Store this as a constant somewhere (as a static attribute of the class)
            other_keys = set(matrix.keys()) - json_definition_keys
            matrix_dict = {key: matrix[key] for key in other_keys}
            matrix_dict["json_definition"] = {}
            for key in json_definition_keys:
                if key in matrix:  # If all keys are mandatory this condition is useless
                    matrix_dict["json_definition"][key] = matrix[key]

            risk_matrix, _ = RiskMatrix.objects.update_or_create(
                urn=matrix["urn"].lower(),
                defaults=matrix_dict,
                create_defaults={
                    **self.referential_object_dict,
                    **self.i18n_object_dict,
                    **matrix_dict,
                    "library": self.old_library,
                },
            )
            for study in risk_matrix.ebios_rm_studies.all():
                study.refresh_ratings()

    def update_requirement_mapping_sets(self):
        for requirement_mapping_set in self.new_requirement_mapping_sets:
            requirement_mapping_set_dict = {
                key: value
                for key, value in requirement_mapping_set.items()
                if key
                not in [
                    "requirement_mappings",
                    "source_framework_urn",
                    "target_framework_urn",
                ]
            }

            normalized_urn = requirement_mapping_set["urn"].lower()
            queryset = RequirementMappingSet.objects.filter(urn=normalized_urn)
            if not queryset.exists():
                # We don't support the creation of new RequirementMappingSet during updates for the moment.
                continue

            requirement_mapping_set_obj = RequirementMappingSet.objects.get(
                urn=normalized_urn
            )
            source_framework_urn = requirement_mapping_set[
                "source_framework_urn"
            ].lower()
            target_framework_urn = requirement_mapping_set[
                "target_framework_urn"
            ].lower()
            if (
                requirement_mapping_set_obj.source_framework.urn != source_framework_urn
                or requirement_mapping_set_obj.target_framework.urn
                != target_framework_urn
            ):
                # We don't allow an update to modify the "source_framework" and "target_framework" of a RequirementMappingSet.
                return "invalidLibraryUpdate"

            queryset.update(
                **self.referential_object_dict, **requirement_mapping_set_dict
            )

            # Delete existing RequirementMapping objects for the given mapping_set
            RequirementMapping.objects.filter(
                mapping_set=requirement_mapping_set_obj
            ).delete()

            for requirement_mapping in requirement_mapping_set.get(
                "requirement_mappings", []
            ):
                requirement_mapping_dict = {
                    key: value
                    for key, value in requirement_mapping.items()
                    if key
                    not in [
                        "source_requirement_urn",
                        "target_requirement_urn",
                        "strength_of_relationship",
                    ]
                }
                requirement_mapping_dict["strength_of_relationship"] = (
                    requirement_mapping.get("strength_of_relationship")
                )  # # Fix the typo caused by the convert_library.py code.
                source_requirement = RequirementNode.objects.get(
                    urn=requirement_mapping["source_requirement_urn"]
                )
                target_requirement = RequirementNode.objects.get(
                    urn=requirement_mapping["target_requirement_urn"]
                )

                # Re-create the RequirementMapping object
                RequirementMapping.objects.create(
                    mapping_set=requirement_mapping_set_obj,
                    source_requirement=source_requirement,
                    target_requirement=target_requirement,
                    **requirement_mapping_dict,
                )

    def quick_forms_error(self) -> str | None:
        """Why a new quick form's scales, ratings or page facts cannot work, before
        anything is written: expanding malformed scales would raise mid-update."""
        from core.quick_form_facts import facts_error
        from core.quick_form_ratings import scales_error

        for quick_form in self.new_quick_forms or []:
            if not isinstance(quick_form, dict):
                return "[QUICK_FORM_ERROR] a quick form must be an object"
            if error := scales_error(quick_form) or facts_error(
                quick_form.get("pages")
            ):
                return f"[QUICK_FORM_ERROR] {error}"
        return None

    def framework_rules_error(self) -> str | None:
        """The checks library import runs on outcome rules and visibility
        expressions, so an update cannot bring in what a load refuses."""
        from core.cel_service import validate_framework_expressions
        from library.utils import outcome_rule_id_error

        for framework in self.new_frameworks or []:
            if error := outcome_rule_id_error(framework):
                return error
            if errors := validate_framework_expressions(framework):
                first = errors[0]
                return (
                    f"[FRAMEWORK_ERROR] {first['where']} {first['ref_id']}: "
                    f"{first['error']}"
                )
        return None

    # We should create a LibraryVerifier class in the future that check if the library is valid and use it for a better error handling.
    def update_library(self) -> Union[str, None]:
        if (error_msg := self.framework_rules_error()) is not None:
            return error_msg
        if (error_msg := self.quick_forms_error()) is not None:
            return error_msg
        if (error_msg := self.audit_guides_error()) is not None:
            return error_msg
        if (error_msg := self.update_dependencies()) is not None:
            return error_msg

        old_dependencies_urn = {
            dependency.urn for dependency in self.old_library.dependencies.all()
        }
        dependencies_urn = set(self.dependencies)
        new_dependencies_urn = dependencies_urn - old_dependencies_urn

        if not dependencies_urn.issuperset(old_dependencies_urn):
            return "invalidLibraryUpdate"

        new_dependencies = []
        for new_dependency_urn in new_dependencies_urn:
            try:
                new_dependency = LoadedLibrary.objects.filter(
                    urn=new_dependency_urn
                ).first()  # The locale is not handled by this code
            except ValueError:
                return "dependencyNotFound"
            new_dependencies.append(new_dependency)
        for key, value in [
            ("name", self.new_library.name),
            ("version", self.new_library.version),
            ("provider", self.new_library.provider),
            (
                "packager",
                self.new_library.packager,
            ),  # A user can fake a builtin library in this case because he can update a builtin library by adding its own library with the same URN as a builtin library.
            ("publication_date", self.new_library.publication_date),
            # Should we even update the ref_id ?
            ("ref_id", self.new_library.ref_id),
            ("description", self.new_library.description),
            ("annotation", self.new_library.annotation),
            ("translations", self.new_library.translations),
            ("copyright", self.new_library.copyright),
            ("objects_meta", self.new_library.objects_meta),
        ]:
            setattr(self.old_library, key, value)
        self.old_library.save()

        for new_dependency in new_dependencies:
            self.old_library.dependencies.add(new_dependency)

        self.update_ttp_catalogs()
        self.update_tactics()
        self.update_threats()
        self.update_reference_controls()
        self.update_audit_guides()
        self.update_techniques()
        self.update_metric_definitions()

        if self.new_frameworks is not None:
            self.update_frameworks()

        if self.new_matrices is not None:
            self.update_risk_matrices()

        if self.new_quick_forms is not None:
            self.update_quick_forms()

        if self.new_requirement_mapping_sets is not None:
            self.update_requirement_mapping_sets()

        if self.new_library.is_preset:
            from library.utils import upsert_preset_from_stored_library

            upsert_preset_from_stored_library(self.new_library)


class LoadedLibrary(LibraryMixin):
    dependencies = models.ManyToManyField(
        "self", blank=True, verbose_name=_("Dependencies"), symmetrical=False
    )

    @transaction.atomic
    def update(self, strategy=None) -> Union[str, None]:
        new_libraries = [
            *StoredLibrary.objects.filter(
                urn=self.urn, locale=self.locale, version__gt=self.version
            )
        ]

        if not new_libraries:
            return "libraryHasNoUpdate"

        new_library = max(new_libraries, key=lambda lib: lib.version)
        library_updater = LibraryUpdater(self, new_library, strategy)
        return library_updater.update_library()

    @property
    def _objects(self):
        res = {}
        if self.frameworks.exists():
            res["framework"] = update_translations_in_object(
                model_to_dict(self.frameworks.first())
            )
            res["framework"].update(self.frameworks.first().library_entry)
        if self.threats.exists():
            res["threats"] = [
                update_translations_in_object(model_to_dict(threat))
                for threat in self.threats.all()
            ]
        if self.reference_controls.exists():
            res["reference_controls"] = [
                update_translations_in_object(model_to_dict(reference_control))
                for reference_control in self.reference_controls.all()
            ]
        if self.risk_matrices.exists():
            matrix = self.risk_matrices.first()
            res["risk_matrix"] = update_translations_in_object(model_to_dict(matrix))
            res["risk_matrix"]["probability"] = update_translations(matrix.probability)
            res["risk_matrix"]["impact"] = update_translations(matrix.impact)
            res["risk_matrix"]["risk"] = update_translations(matrix.risk)
            res["risk_matrix"]["grid"] = matrix.grid
            if "ebios_rm" in matrix.json_definition:
                res["risk_matrix"]["ebios_rm"] = matrix.json_definition["ebios_rm"]
            res["strength_of_knowledge"] = matrix.strength_of_knowledge
            res["risk_matrix"] = [res["risk_matrix"]]
        return res

    @property
    def reference_count(self) -> int:
        """
        Returns the number of distinct dependent libraries and risk and compliance assessments that reference objects from this library
        """
        from resilience.models import BusinessImpactAnalysis

        return (
            RiskAssessment.objects.filter(
                Q(risk_scenarios__threats__library=self)
                | Q(risk_matrix__library=self)
                | Q(risk_scenarios__applied_controls__reference_control__library=self)
            )
            .distinct()
            .count()
            + ComplianceAssessment.objects.filter(
                Q(framework__library=self)
                | Q(
                    requirement_assessments__applied_controls__reference_control__library=self
                )
            )
            .distinct()
            .count()
            + LoadedLibrary.objects.filter(
                objects_meta__requirement_mapping_sets__isnull=True,
                objects_meta__requirement_mapping_set__isnull=True,
                dependencies=self,
            )
            .distinct()
            .count()
            + BusinessImpactAnalysis.objects.filter(risk_matrix__library=self)
            .distinct()
            .count()
            + QuickFormResponse.objects.filter(quick_form__library=self)
            .distinct()
            .count()
        )

    @property
    def has_update(self) -> bool:
        max_version = (
            StoredLibrary.objects.filter(urn=self.urn)
            .values_list("version", flat=True)
            .order_by("-version")
            .first()
        )
        return max_version > self.version if max_version is not None else False

    @classmethod
    def updatable_libraries(cls):
        # Create a subquery to get the highest version in StoredLibrary for the same urn.
        latest_version_qs = (
            StoredLibrary.objects.filter(urn=OuterRef("urn"))
            .order_by("-version")
            .values("version")[:1]
        )

        # Annotate each LoadedLibrary with the latest stored version and filter.
        return cls.objects.annotate(
            latest_stored_version=Subquery(latest_version_qs)
        ).filter(latest_stored_version__gt=F("version"))

    def delete(self, *args, **kwargs):
        if self.reference_count > 0:
            raise ValueError(
                "This library is still referenced by some risk or compliance assessments"
            )
        dependent_libraries = LoadedLibrary.objects.filter(dependencies=self)
        if dependent_libraries:
            raise ValueError(
                f"This library is a dependency of {dependent_libraries.count()} other libraries"
            )
        super(LoadedLibrary, self).delete(*args, **kwargs)
        StoredLibrary.objects.filter(urn=self.urn, locale=self.locale).update(
            is_loaded=False, autoload=False
        )


class ObjectClassification(NameDescriptionMixin, FolderMixin):
    DEFAULT_TLP_LEVELS = [
        {
            "abbreviation": "CLEAR",
            "name": "clear",
            "rank": 0,
            "hexcolor": "#FFFFFF",
            "translations": {"fr": {"name": "clair"}},
        },
        {
            "abbreviation": "GREEN",
            "name": "green",
            "rank": 1,
            "hexcolor": "#33FF00",
            "translations": {"fr": {"name": "vert"}},
        },
        {
            "abbreviation": "AMBER",
            "name": "amber",
            "rank": 2,
            "hexcolor": "#FFC000",
            "translations": {"fr": {"name": "orange"}},
        },
        {
            "abbreviation": "AMBER+STRICT",
            "name": "amber_strict",
            "rank": 3,
            "hexcolor": "#FFC000",
            "translations": {"fr": {"name": "orange+strict"}},
        },
        {
            "abbreviation": "RED",
            "name": "red",
            "rank": 4,
            "hexcolor": "#FF2B2B",
            "translations": {"fr": {"name": "rouge"}},
        },
    ]

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    builtin = models.BooleanField(default=False, verbose_name=_("Built-in"))
    is_visible = models.BooleanField(default=True, verbose_name=_("Is Visible"))
    translations = models.JSONField(
        default=dict, blank=True, null=True, verbose_name=_("Translations")
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Object classification")
        verbose_name_plural = _("Object classifications")

    @classmethod
    def create_default_classifications(cls):
        # is_visible is user-controlled: set on insert only, never on re-seed.
        tlp, _ = cls.objects.update_or_create(
            ref_id="TLP",
            defaults={
                "name": "TLP",
                "description": "Traffic Light Protocol",
                "builtin": True,
                "translations": {
                    "fr": {
                        "name": "TLP",
                        "description": "Protocole des feux de circulation",
                    }
                },
            },
            create_defaults={
                "name": "TLP",
                "description": "Traffic Light Protocol",
                "builtin": True,
                "is_visible": True,
                "translations": {
                    "fr": {
                        "name": "TLP",
                        "description": "Protocole des feux de circulation",
                    }
                },
            },
        )
        for level in cls.DEFAULT_TLP_LEVELS:
            ClassificationLevel.objects.update_or_create(
                object_classification=tlp,
                abbreviation=level["abbreviation"],
                defaults={**level, "builtin": True},
            )


class ClassificationLevel(NameDescriptionMixin, FolderMixin):
    object_classification = models.ForeignKey(
        ObjectClassification,
        on_delete=models.CASCADE,
        related_name="levels",
        verbose_name=_("Object classification"),
    )
    rank = models.PositiveIntegerField(default=0, verbose_name=_("Rank"))
    hexcolor = models.CharField(
        max_length=9, blank=True, default="", verbose_name=_("Color")
    )
    abbreviation = models.CharField(
        max_length=50, blank=True, default="", verbose_name=_("Abbreviation")
    )
    builtin = models.BooleanField(default=False, verbose_name=_("Built-in"))
    is_visible = models.BooleanField(default=True, verbose_name=_("Is Visible"))
    translations = models.JSONField(
        default=dict, blank=True, null=True, verbose_name=_("Translations")
    )

    fields_to_check = ["abbreviation", "object_classification"]

    class Meta:
        ordering = ["object_classification", "rank"]
        verbose_name = _("Classification level")
        verbose_name_plural = _("Classification levels")

    folder_from = "object_classification"

    def save(self, *args, **kwargs):
        if self.object_classification_id:
            self.folder = self.object_classification.folder
        super().save(*args, **kwargs)

    def __str__(self):
        return self.abbreviation or self.name

    @property
    def label(self):
        t = (self.translations or {}).get(get_language(), {})
        return t.get("name") or self.abbreviation or self.name


class Terminology(NameDescriptionMixin, FolderMixin):
    """
    Model to store custom terminology for the application
    """

    class FieldPath(models.TextChoices):
        ROTO_RISK_ORIGIN = "ro_to.risk_origin", "ro_to/risk_origin"
        ROTO_TARGET_OBJECTIVE_CATEGORY = (
            "ro_to.target_objective_category",
            "ro_to/target_objective_category",
        )
        QUALIFICATIONS = "qualifications", "qualifications"
        ACCREDITATION_STATUS = "accreditation.status", "accreditationStatus"
        ACCREDITATION_CATEGORY = "accreditation.category", "accreditationCategory"
        ENTITY_RELATIONSHIP = "entity.relationship", "entityRelationship"
        METRIC_UNIT = "metric_definition.unit", "metricUnit"
        PROJECT_STATUS = "project.status", "projectStatus"
        PROJECT_HEALTH = "project.health", "projectHealth"
        PROCESSING_NATURE = "processing.nature", "processingNature"
        PERSONAL_DATA_CATEGORY = "personal_data.category", "personalDataCategory"
        ENTITY_SCORE_PROVIDER = "entity_score.provider", "entityScoreProvider"
        ASSET_LIFECYCLE_STAGE = "asset.lifecycle_stage", "assetLifecycleStage"
        ASSET_SECURITY_TIER = "asset.security_tier", "assetSecurityTier"

    DEFAULT_ROTO_RISK_ORIGINS = [
        {
            "name": "state",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "organized_crime",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "terrorist",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "activist",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "competitor",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "amateur",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "avenger",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "pathological",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        {
            "name": "other",
            "builtin": True,
            "field_path": FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
    ]

    # Categories of target objectives from EBIOS RM fiche méthode 4.
    DEFAULT_ROTO_TARGET_OBJECTIVE_CATEGORIES = [
        {
            "name": "espionage",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "strategic_prepositioning",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "influence",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "operational_disruption",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "lucrative",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "challenge_and_amusement",
            "builtin": True,
            "field_path": FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            "is_visible": True,
        },
    ]

    DEFAULT_QUALIFICATIONS = [
        {
            "name": "confidentiality",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "integrity",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "availability",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "proof",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "authenticity",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "privacy",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "safety",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "reputation",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "operational",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "legal",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "financial",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "governance",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "missions_and_organizational_services",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "human",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "material",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "environmental",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "image",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        {
            "name": "trust",
            "builtin": True,
            "field_path": FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
    ]

    DEFAULT_ACCREDITATION_STATUS = [
        {
            "name": "draft",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "in_progress",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "accredited",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "not_accredited",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
        {
            "name": "obsolete",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_STATUS,
            "is_visible": True,
        },
    ]

    DEFAULT_ACCREDITATION_CATEGORY = [
        {
            "name": "accreditation_simplified",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_elaborated",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_advanced",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_sensitive",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "accreditation_restricted",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
        {
            "name": "other",
            "builtin": True,
            "field_path": FieldPath.ACCREDITATION_CATEGORY,
            "is_visible": True,
        },
    ]

    DEFAULT_PROJECT_STATUSES = [
        {
            "name": "draft",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "initiated",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "planning",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "in_progress",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "on_hold",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "closing",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "closed",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
        {
            "name": "cancelled",
            "builtin": True,
            "field_path": FieldPath.PROJECT_STATUS,
            "is_visible": True,
        },
    ]

    DEFAULT_PROJECT_HEALTH = [
        {
            "name": "green",
            "builtin": True,
            "field_path": FieldPath.PROJECT_HEALTH,
            "is_visible": True,
        },
        {
            "name": "amber",
            "builtin": True,
            "field_path": FieldPath.PROJECT_HEALTH,
            "is_visible": True,
        },
        {
            "name": "red",
            "builtin": True,
            "field_path": FieldPath.PROJECT_HEALTH,
            "is_visible": True,
        },
    ]

    DEFAULT_ENTITY_RELATIONSHIPS = [
        {
            "name": "regulatory_authority",
            "translations": {"fr": "autorité de régulation"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "partner",
            "translations": {"fr": "partenaire"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "accreditation_authority",
            "translations": {"fr": "autorité d’homologation"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "client",
            "translations": {"fr": "client"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "supplier",
            "translations": {"fr": "fournisseur"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "contractor",
            "translations": {"fr": "prestataire"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
        {
            "name": "other",
            "translations": {"fr": "autre"},
            "builtin": True,
            "field_path": FieldPath.ENTITY_RELATIONSHIP,
            "is_visible": True,
        },
    ]

    DEFAULT_ASSET_LIFECYCLE_STAGES = [
        {
            "name": "planned",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "implementing",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "active",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "phasing_out",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "retired",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
        {
            "name": "archived",
            "builtin": True,
            "field_path": FieldPath.ASSET_LIFECYCLE_STAGE,
            "is_visible": True,
        },
    ]

    # Most critical first: `order` ranks the tiers.
    DEFAULT_ASSET_SECURITY_TIERS = [
        {
            "name": "critical",
            "builtin": True,
            "field_path": FieldPath.ASSET_SECURITY_TIER,
            "is_visible": True,
        },
        {
            "name": "important",
            "builtin": True,
            "field_path": FieldPath.ASSET_SECURITY_TIER,
            "is_visible": True,
        },
        {
            "name": "standard",
            "builtin": True,
            "field_path": FieldPath.ASSET_SECURITY_TIER,
            "is_visible": True,
        },
    ]

    DEFAULT_ENTITY_SCORE_PROVIDERS = [
        {
            "name": "SecurityScorecard",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
        {
            "name": "CyberVadis",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
        {
            "name": "Bitsight",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
        {
            "name": "EcoVadis",
            "builtin": True,
            "field_path": FieldPath.ENTITY_SCORE_PROVIDER,
            "is_visible": True,
        },
    ]

    DEFAULT_METRIC_UNITS = [
        {
            "name": "count",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "nombre"},
                "hu": {"name": "darabszám"},
            },
        },
        {
            "name": "users",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "utilisateurs"},
                "hu": {"name": "felhasználó"},
            },
        },
        {
            "name": "bytes",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "octets"},
                "hu": {"name": "bájt"},
            },
        },
        {
            "name": "percentage",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "pourcentage"},
                "hu": {"name": "százalék"},
            },
        },
        {
            "name": "score",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "score"},
                "hu": {"name": "pontszám"},
            },
        },
        {
            "name": "days",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "jours"},
                "hu": {"name": "nap"},
            },
        },
        {
            "name": "hours",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "heures"},
                "hu": {"name": "óra"},
            },
        },
        {
            "name": "events per second",
            "builtin": True,
            "field_path": FieldPath.METRIC_UNIT,
            "is_visible": True,
            "translations": {
                "fr": {"name": "événements par seconde"},
                "hu": {"name": "esemény másodpercenként"},
            },
        },
    ]
    field_path = models.CharField(
        max_length=100,
        verbose_name=_("Field path"),
        choices=FieldPath.choices,
    )
    builtin = models.BooleanField(
        default=False,
        verbose_name=_("Built-in"),
        help_text=_("Indicates if the terminology is built-in and cannot be modified"),
    )
    is_visible = models.BooleanField(
        default=True,
        verbose_name=_("Is Visible"),
        help_text=_("Indicates if the terminology is visible in the UI"),
    )
    translations = models.JSONField(
        default=dict,
        blank=True,
        null=True,
        verbose_name=_("Translations"),
        help_text=_("JSON field to store translations for different languages"),
    )
    # Vocabularies that are only listed get one neutral tint.
    NEUTRAL_HEXCOLOR = "#e5e7eb"
    hexcolor = models.CharField(
        max_length=7,
        blank=True,
        default=NEUTRAL_HEXCOLOR,
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")],
        verbose_name=_("Color"),
    )
    order = models.PositiveIntegerField(default=0, verbose_name=_("Order"))

    fields_to_check = ["name", "field_path"]

    # Mirrored in migration 0212: update both together.
    DEFAULT_HEXCOLORS = {
        FieldPath.PROJECT_STATUS: {
            "draft": "#e5e7eb",
            "initiated": "#bfdbfe",
            "planning": "#a5b4fc",
            "in_progress": "#93c5fd",
            "on_hold": "#fcd34d",
            "closing": "#d8b4fe",
            "closed": "#86efac",
            "cancelled": "#fca5a5",
        },
        FieldPath.PROJECT_HEALTH: {
            "green": "#86efac",
            "amber": "#fcd34d",
            "red": "#fca5a5",
        },
        FieldPath.ACCREDITATION_STATUS: {
            "draft": "#e5e7eb",
            "in_progress": "#93c5fd",
            "accredited": "#86efac",
            "not_accredited": "#fca5a5",
            "obsolete": "#fdba74",
        },
        FieldPath.ACCREDITATION_CATEGORY: {
            "accreditation_simplified": "#7dd3fc",
            "accreditation_elaborated": "#93c5fd",
            "accreditation_advanced": "#a5b4fc",
            "accreditation_sensitive": "#fcd34d",
            "accreditation_restricted": "#fca5a5",
            "other": "#e5e7eb",
        },
        FieldPath.ASSET_SECURITY_TIER: {
            "critical": "#fca5a5",
            "important": "#fcd34d",
            "standard": "#86efac",
        },
    }
    # Owned by the organisation once seeded: set on insert, never on update.
    USER_OWNED_FIELDS = {"is_visible", "hexcolor", "order"}

    class Meta:
        ordering = ["field_path", "order", "name"]

    @classmethod
    def default_hexcolor(cls, field_path: str, name: str) -> str:
        colors = cls.DEFAULT_HEXCOLORS.get(field_path)
        if colors is not None:
            return colors.get(name, cls.NEUTRAL_HEXCOLOR)
        return cls.NEUTRAL_HEXCOLOR

    @classmethod
    def next_order(cls, field_path: str) -> int:
        top = cls.objects.filter(field_path=field_path).aggregate(
            top=models.Max("order")
        )["top"]
        return (top or 0) + 1

    @classmethod
    def _seed_defaults(cls, items):
        for item in items:
            seeded = {
                "order": cls.next_order(item["field_path"]),
                "hexcolor": cls.default_hexcolor(item["field_path"], item["name"]),
                **item,
            }
            cls.objects.update_or_create(
                name=item["name"],
                field_path=item["field_path"],
                defaults={
                    k: v for k, v in item.items() if k not in cls.USER_OWNED_FIELDS
                },
                create_defaults=seeded,
            )

    @classmethod
    def create_default_roto_risk_origins(cls):
        cls._seed_defaults(cls.DEFAULT_ROTO_RISK_ORIGINS)

    @classmethod
    def create_default_roto_target_objective_categories(cls):
        cls._seed_defaults(cls.DEFAULT_ROTO_TARGET_OBJECTIVE_CATEGORIES)

    @classmethod
    def create_default_qualifications(cls):
        # Same labels as frontend/messages, minus those two terms share in a language.
        translations = json.loads(
            (Path(__file__).parent / "qualification_translations.json").read_text(
                encoding="utf-8"
            )
        )
        cls._seed_defaults(
            {**item, "translations": translations[item["name"]]}
            for item in cls.DEFAULT_QUALIFICATIONS
        )

    @classmethod
    def create_default_accreditations_status(cls):
        cls._seed_defaults(cls.DEFAULT_ACCREDITATION_STATUS)

    @classmethod
    def create_default_accreditations_category(cls):
        cls._seed_defaults(cls.DEFAULT_ACCREDITATION_CATEGORY)

    @classmethod
    def create_default_project_statuses(cls):
        cls._seed_defaults(cls.DEFAULT_PROJECT_STATUSES)

    @classmethod
    def create_default_project_health(cls):
        cls._seed_defaults(cls.DEFAULT_PROJECT_HEALTH)

    @classmethod
    def create_default_entity_relationships(cls):
        cls._seed_defaults(cls.DEFAULT_ENTITY_RELATIONSHIPS)

    @classmethod
    def create_default_entity_score_providers(cls):
        cls._seed_defaults(cls.DEFAULT_ENTITY_SCORE_PROVIDERS)

    @classmethod
    def create_default_asset_lifecycle_stages(cls):
        cls._seed_defaults(cls.DEFAULT_ASSET_LIFECYCLE_STAGES)

    @classmethod
    def create_default_asset_security_tiers(cls):
        cls._seed_defaults(cls.DEFAULT_ASSET_SECURITY_TIERS)

    @classmethod
    def create_default_metric_units(cls):
        cls._seed_defaults(cls.DEFAULT_METRIC_UNITS)

    @staticmethod
    def _display(value: str) -> str:
        """Capitalize lowercase terms; leave names carrying their own casing alone."""
        return value if any(c.isupper() for c in value) else value.capitalize()

    @property
    def get_name_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translation = translations.get(get_language(), {})
        if isinstance(locale_translation, dict):
            locale_translation = locale_translation.get("name", "")
        return self._display(locale_translation or self.name)

    def __str__(self) -> str:
        return self._display(self.get_name_translated or self.name)

    def save(self, *args, **kwargs):
        # New values without an explicit rank go last in their field.
        if self._state.adding and not self.order:
            self.order = self.next_order(self.field_path)
        super().save(*args, **kwargs)


class Threat(
    ReferentialObjectMixin,
    I18nObjectMixin,
    FilteringLabelMixin,
):
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="threats",
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Threat")
        verbose_name_plural = _("Threats")

    def is_deletable(self) -> bool:
        """
        Returns True if the framework can be deleted
        """
        if self.requirements.exists():
            return False
        return True

    @property
    def frameworks(self):
        return Framework.objects.filter(requirement__threats=self).distinct()

    def __str__(self):
        return self.name


class ReferenceControl(ReferentialObjectMixin, I18nObjectMixin, FilteringLabelMixin):
    CATEGORY = [
        ("policy", _("Policy")),
        ("process", _("Process")),
        ("technical", _("Technical")),
        ("physical", _("Physical")),
        ("procedure", _("Procedure")),
    ]

    CSF_FUNCTION = [
        ("govern", _("Govern")),
        ("identify", _("Identify")),
        ("protect", _("Protect")),
        ("detect", _("Detect")),
        ("respond", _("Respond")),
        ("recover", _("Recover")),
    ]

    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reference_controls",
    )
    category = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        choices=CATEGORY,
        verbose_name=_("Category"),
    )
    csf_function = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        choices=CSF_FUNCTION,
        verbose_name=_("CSF Function"),
    )
    typical_evidence = models.JSONField(
        verbose_name=_("Typical evidence"), null=True, blank=True
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Reference control")
        verbose_name_plural = _("Reference controls")

    def is_deletable(self) -> bool:
        """
        Returns True if the framework can be deleted
        """
        if self.requirements.exists() or self.appliedcontrol_set.exists():
            return False
        return True

    @property
    def frameworks(self):
        return Framework.objects.filter(requirement__reference_controls=self).distinct()

    def get_unsynced_applied_controls_queryset(self) -> QuerySet[AppliedControl]:
        """Return a `QuerySet` selecting all `AppliedControl` objects linked to this `ReferenceControl` which are not currently synced to it."""

        unsynced_applied_controls_query = self.appliedcontrol_set.exclude(
            csf_function=self.csf_function,
            category=self.category,
        )
        return unsynced_applied_controls_query


class RiskMatrix(ReferentialObjectMixin, I18nObjectMixin):
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="risk_matrices",
    )

    json_definition = models.JSONField(
        verbose_name=_("JSON definition"),
        help_text=_(
            "JSON definition of the risk matrix. \
        See the documentation for more information."
        ),
        default=dict,
    )
    is_enabled = models.BooleanField(
        _("enabled"),
        default=True,
        help_text=_(
            "If the risk matrix is set as disabled, it will not be available for selection for new risk assessments."
        ),
    )

    class Meta(ReferentialObjectMixin.Meta, I18nObjectMixin.Meta):
        # Explicit MRO for the parents' (abstract-only) Meta classes; no
        # options of its own.
        pass

    @property
    def is_used(self) -> bool:
        return RiskAssessment.objects.filter(risk_matrix=self).exists()

    @property
    def risk_assessments(self) -> list:
        return RiskAssessment.objects.filter(risk_matrix=self)

    @property
    def perimeters(self) -> list:
        return Perimeter.objects.filter(riskassessment__risk_matrix=self).distinct()

    def parse_json(self) -> dict:
        return self.json_definition

    def parse_json_translated(self) -> dict:
        return update_translations_in_object(self.json_definition)

    @property
    def grid(self) -> list[list]:
        risk_matrix = self.parse_json()
        grid = []
        for row in risk_matrix["grid"]:
            grid.append([item for item in row])
        return grid

    @property
    def probability(self) -> list:
        risk_matrix = self.parse_json()
        return risk_matrix["probability"]

    @property
    def impact(self) -> list:
        risk_matrix = self.parse_json()
        return risk_matrix["impact"]

    @property
    def risk(self) -> list:
        risk_matrix = self.parse_json()
        return risk_matrix["risk"]

    @property
    def strength_of_knowledge(self):
        risk_matrix = self.parse_json()
        return risk_matrix.get("strength_of_knowledge")

    def render_grid_as_colors(self):
        risk_matrix = self.parse_json()
        raw_grid = risk_matrix["grid"]
        populated_grid = [[risk_matrix["risk"][i] for i in row] for row in raw_grid]
        return populated_grid

    def render_transposed_grid_as_colors(self):
        """Return the transposed version of the grid given by the render_grid_as_colors method."""
        grid = self.render_grid_as_colors()
        transposed_grid = [list(x) for x in zip(*grid)]
        return transposed_grid

    @property
    def get_json_translated(self):
        # Why "fr" ?
        return update_translations_as_string(self.json_definition, "fr")

    def __str__(self) -> str:
        return self.get_name_translated


class Framework(ReferentialObjectMixin, I18nObjectMixin):
    # JSON fields holding per-language text, mapped to their translated
    # accessor: FieldsRelatedField serves the accessor's output instead of the
    # raw value, so a payload nesting the framework follows the request language.
    translated_fields = {
        "implementation_groups_definition": "get_implementation_groups_definition_translated",
    }

    class ResultAggregation(models.TextChoices):
        PER_ANSWER = "per_answer", _("Per answer")
        TIERED_ALL = "tiered_all", _("Tiered, all statements of a tier must hold")

    min_score = models.IntegerField(default=0, verbose_name=_("Minimum score"))
    max_score = models.IntegerField(default=100, verbose_name=_("Maximum score"))
    result_aggregation = models.CharField(
        max_length=20,
        choices=ResultAggregation.choices,
        default=ResultAggregation.PER_ANSWER,
        verbose_name=_("Result aggregation"),
        help_text=_(
            "How questionnaire answers combine into a requirement result. "
            "'per_answer' lets each answer stand on its own, so answers that "
            "disagree land on partially compliant; 'tiered_all' groups the "
            "statements into tiers and awards a tier only when all of it holds."
        ),
    )
    scores_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Score definition")
    )
    implementation_groups_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Implementation groups definition")
    )
    outcomes_definition = models.JSONField(
        default=list, blank=True, verbose_name=_("Outcomes definition")
    )
    field_visibility = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Field visibility"),
        help_text=_(
            "Per-field visibility template seeded into new CAs: "
            "{field_name: {role: 'edit' | 'read' | 'hidden'}}."
        ),
    )
    score_scale_locked = models.BooleanField(
        default=False,
        verbose_name=_("Score scale locked"),
        help_text=_("The standard defines the score scale: audits cannot change it."),
    )
    score_calculation_method = models.CharField(
        max_length=30,
        default="average",
        verbose_name=_("Score calculation method"),
        help_text=_("Calculation method proposed for new audits."),
    )
    anchor_na_to_target = models.BooleanField(
        default=False,
        verbose_name=_("Anchor N/A to target score"),
        help_text=_(
            "New audits count not applicable requirements as the target score."
        ),
    )
    target_score = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_("Target score"),
        help_text=_(
            "Target score proposed for new audits, on the framework scale. "
            "Implementation groups can override it."
        ),
    )
    urn_namespace = models.CharField(
        max_length=50,
        default="custom",
        verbose_name=_("URN namespace"),
        help_text=_("Organization identifier used in the URN prefix."),
    )
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="frameworks",
    )

    class Meta:
        verbose_name = _("Framework")
        verbose_name_plural = _("Frameworks")

    def get_implementation_groups_definition_translated(self):
        import copy

        return update_translations_in_object(
            copy.deepcopy(self.implementation_groups_definition or [])
        )

    def is_deletable(self) -> bool:
        """
        Returns True if the framework can be deleted
        """
        if self.compliance_assessment_set.exists():
            return False
        return True

    @property
    def library_entry(self):
        res = {}
        requirement_nodes = self.get_requirement_nodes()
        if requirement_nodes:
            res["requirement_nodes"] = requirement_nodes

        return res

    @property
    def reference_controls(self):
        _reference_controls = ReferenceControl.objects.filter(
            requirements__framework=self
        ).distinct()
        reference_controls = []
        for control in _reference_controls:
            reference_controls.append(
                {"str": control.display_long, "urn": control.urn, "id": control.id}
            )
        return reference_controls

    @property
    def has_update(self) -> bool:
        if self.library is None:
            return False
        return self.library.has_update

    def get_requirement_nodes(self):
        # Prefetch related objects if they exist to reduce database queries.
        # Adjust prefetch_related paths according to your model relationships.
        nodes_queryset = self.requirement_nodes.prefetch_related(
            "threats", "reference_controls"
        )
        if nodes_queryset.exists():
            return [self.process_node(node) for node in nodes_queryset]
        return []

    def process_node(self, node):
        # Convert the node to dict and process threats and security functions.
        node_dict = model_to_dict(node)
        if node.threats.exists():
            node_dict["threats"] = [
                model_to_dict(threat) for threat in node.threats.all()
            ]
        if node.reference_controls.exists():
            node_dict["reference_controls"] = [
                model_to_dict(reference_control)
                for reference_control in node.reference_controls.all()
            ]
        return node_dict

    def is_dynamic(self) -> bool:
        if not hasattr(self, "_is_dynamic_cache"):
            self._is_dynamic_cache = (
                QuestionChoice.objects.filter(
                    question__requirement_node__framework=self,
                    select_implementation_groups__isnull=False,
                )
                .exclude(select_implementation_groups=[])
                .exists()
            )
        return self._is_dynamic_cache

    @staticmethod
    def scale_bound_querysets(framework):
        return (
            QuestionChoice.objects.filter(
                question__requirement_node__framework=framework,
                add_score__isnull=False,
            ),
            RequirementNode.objects.filter(framework=framework).filter(
                Q(min_score__isnull=False)
                | Q(max_score__isnull=False)
                | Q(scores_definition_ref__gt="")
            ),
        )

    @classmethod
    def scale_bound_q(cls, framework):
        """Boolean expression for annotating framework querysets (framework may
        be an OuterRef)."""
        choices, nodes = cls.scale_bound_querysets(framework)
        return Q(score_scale_locked=True) | Exists(choices) | Exists(nodes)

    @property
    def is_scale_bound(self) -> bool:
        return self.score_scale_locked or any(
            qs.exists() for qs in self.scale_bound_querysets(self)
        )

    @staticmethod
    def validate_result_aggregation(value):
        if value not in Framework.ResultAggregation.values:
            raise ValueError(
                f"invalid result_aggregation {value!r}: expected one of "
                f"{', '.join(Framework.ResultAggregation.values)}"
            )

    @staticmethod
    def validate_score_calculation_method(method):
        """A library may only declare a calculation method audits support."""
        if method not in ComplianceAssessment.CalculationMethod.values:
            raise ValueError(
                f"invalid score_calculation_method {method!r}: expected one of "
                f"{', '.join(ComplianceAssessment.CalculationMethod.values)}"
            )

    @staticmethod
    def scoring_defaults_problem(
        *,
        min_score,
        max_score,
        anchor_na_to_target,
        target_score,
        implementation_groups_definition,
    ) -> tuple[str, str] | None:
        """(error key, detail) when audits would refuse what the framework
        proposes: N/A anchoring needs a target, implementation group targets fall
        back on the framework's, and every target lies on the framework scale."""
        group_targets = [
            (f"implementation group {group.get('ref_id')!r} target_score", target)
            for group in implementation_groups_definition or []
            if isinstance(group, dict)
            and (target := group.get("target_score")) is not None
        ]
        if target_score is None and (anchor_na_to_target or group_targets):
            return (
                "targetScoreRequired",
                "target_score is required with anchor_na_to_target or "
                "implementation group target scores",
            )
        for label, target in [("target_score", target_score), *group_targets]:
            if target is not None and not min_score <= target <= max_score:
                return (
                    "targetScoreOutOfRange",
                    f"{label} {target} is outside the framework scale "
                    f"{min_score}-{max_score}",
                )
        return None

    @staticmethod
    def validate_scoring_defaults(**scoring) -> None:
        """Library loading: fail loudly, with details for the library author."""
        if problem := Framework.scoring_defaults_problem(**scoring):
            raise ValueError(problem[1])

    @property
    def default_scoring(self) -> dict:
        """Scoring settings proposed when creating an audit on this framework.

        `target_score` is expressed on the framework's scale. Implementation
        groups can set their own `target_score`: with groups selected, the
        highest of their targets applies (a group without one counts as the
        framework's).
        """
        scoring = {"score_calculation_method": self.score_calculation_method}
        if self.anchor_na_to_target:
            scoring["anchor_na_to_target"] = True
        if self.target_score is not None:
            scoring["target_score"] = self.target_score
            by_group = {
                group["ref_id"]: group["target_score"]
                for group in self.implementation_groups_definition or []
                if group.get("target_score") is not None
            }
            if by_group:
                scoring["target_score_by_group"] = by_group
        return scoring

    def default_scoring_for(self, selected_implementation_groups) -> dict:
        """default_scoring resolved for an audit's implementation groups."""
        scoring = self.default_scoring
        by_group = scoring.pop("target_score_by_group", {})
        if selected_implementation_groups and "target_score" in scoring:
            scoring["target_score"] = max(
                by_group.get(group, scoring["target_score"])
                for group in selected_implementation_groups
            )
        return scoring

    def __str__(self) -> str:
        name = self.get_name_translated
        return f"{self.provider} - {name}" if self.provider else name


class RequirementNode(ReferentialObjectMixin, I18nObjectMixin):
    class Importance(models.TextChoices):
        MANDATORY = "mandatory", _("Mandatory")
        RECOMMENDED = "recommended", _("Recommended")
        NICE_TO_HAVE = "nice_to_have", _("Nice to have")
        UNDEFINED = "undefined", _("Undefined")

    class DisplayMode(models.TextChoices):
        DEFAULT = "default", _("Default")
        SPLASH = "splash", _("Splash screen")

    threats = models.ManyToManyField(
        "Threat",
        blank=True,
        verbose_name=_("Threats"),
        related_name="requirements",
    )
    reference_controls = models.ManyToManyField(
        "ReferenceControl",
        blank=True,
        verbose_name=_("Reference controls"),
        related_name="requirements",
    )
    framework = models.ForeignKey(
        Framework,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name=_("Framework"),
        related_name="requirement_nodes",
    )
    parent_urn = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("Parent URN")
    )
    order_id = models.IntegerField(null=True, verbose_name=_("Order ID"))
    implementation_groups = models.JSONField(
        null=True, verbose_name=_("Implementation groups")
    )
    assessable = models.BooleanField(null=False, verbose_name=_("Assessable"))
    typical_evidence = models.TextField(
        null=True, blank=True, verbose_name=_("Typical evidence")
    )
    evidence_required = models.BooleanField(
        default=False,
        verbose_name=_("Evidence required"),
        help_text=_(
            "When set, the requirement cannot be submitted without at least "
            "one evidence attached."
        ),
    )
    weight = models.IntegerField(default=1, verbose_name=_("Weight"))
    importance = models.CharField(
        max_length=20,
        choices=Importance.choices,
        default=Importance.UNDEFINED,
        verbose_name=_("Importance"),
    )
    display_mode = models.CharField(
        max_length=20,
        choices=DisplayMode.choices,
        default=DisplayMode.DEFAULT,
        verbose_name=_("Display mode"),
    )
    visibility_expression = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Visibility expression"),
        help_text=_(
            "CEL expression that must evaluate to true for this requirement "
            "to be visible in an assessment."
        ),
    )

    # Optional scale override from the ComplianceAssessment scale
    # which itself defaults to the Framework
    min_score = models.IntegerField(
        null=True, blank=True, verbose_name=_("Minimum score")
    )
    max_score = models.IntegerField(
        null=True, blank=True, verbose_name=_("Maximum score")
    )
    # Reference into the framework's scores_definition.alternatives registry
    # (resolved through the CA's copy at read time). Custom labels for a
    # requirement go through the registry — there's no inline override.
    scores_definition_ref = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        verbose_name=_("Scores definition reference"),
    )
    target_score = models.FloatField(
        null=True, blank=True, verbose_name=_("Target score")
    )

    @property
    def associated_reference_controls(self):
        _reference_controls = self.reference_controls.all()
        reference_controls = []
        for control in _reference_controls:
            reference_controls.append(
                {
                    "str": control.display_long,
                    "display_short": control.display_short,
                    "urn": control.urn,
                    "id": str(control.id),
                }
            )
        return reference_controls

    @property
    def associated_threats(self):
        _threats = self.threats.all()
        threats = []
        for control in _threats:
            threats.append(
                {"str": control.display_long, "urn": control.urn, "id": str(control.id)}
            )
        return threats

    @property
    def parent_requirement(self):
        parent = getattr(self, "_parent_requirement_obj", None)
        if parent is None and self.parent_urn:
            parent = RequirementNode.objects.filter(urn=self.parent_urn).first()
        if not parent:
            return None
        return {
            "str": parent.display_long,
            "urn": parent.urn,
            "id": parent.id,
            "ref_id": parent.ref_id,
            "name": parent.name,
            "description": parent.description,
        }

    @property
    def safe_display_str(self):
        if self.display_short:
            return self.display_short
        description = self.get_description_translated
        description = description.strip() if isinstance(description, str) else ""
        if description:
            return description if len(description) <= 80 else f"{description[:79]}…"
        return ":".join(self.urn.split(":")[5:])

    @property
    def get_typical_evidence_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("typical_evidence", self.typical_evidence)

    @property
    def get_questions_translated(self) -> dict | None:
        return _translate_questions(self)

    def clean(self):
        """Validate the optional per-requirement scale override.

        Bounds are checked against the resolved scale (Node's own value when
        set, Framework value otherwise). scores_definition_ref must point at
        an existing entry in the framework's scores_definition.alternatives.
        """
        from django.core.exceptions import ValidationError

        super().clean()

        if self.framework is not None:
            fallback_min = self.framework.min_score
            fallback_max = self.framework.max_score
        else:
            fallback_min = fallback_max = None
        resolved_min = self.min_score if self.min_score is not None else fallback_min
        resolved_max = self.max_score if self.max_score is not None else fallback_max

        if (
            resolved_min is not None
            and resolved_max is not None
            and resolved_min >= resolved_max
        ):
            raise ValidationError(
                {"max_score": _("max_score must be strictly greater than min_score.")}
            )

        if self.scores_definition_ref:
            fw_sd = (
                self.framework.scores_definition
                if self.framework is not None
                and isinstance(self.framework.scores_definition, dict)
                else {}
            )
            alternatives = fw_sd.get("alternatives") or {}
            if self.scores_definition_ref not in alternatives:
                raise ValidationError(
                    {
                        "scores_definition_ref": _(
                            "scores_definition_ref '%(ref)s' does not exist "
                            "in the framework's alternatives."
                        )
                        % {"ref": self.scores_definition_ref}
                    }
                )
            # The referenced alternative must cover every integer in the
            # resolved range; otherwise the labels would be displayed against
            # scores outside the alternative's domain.
            if resolved_min is not None and resolved_max is not None:
                entries = alternatives[self.scores_definition_ref]
                covered = {
                    entry.get("score")
                    for entry in entries
                    if isinstance(entry, dict) and entry.get("score") is not None
                }
                required = set(range(resolved_min, resolved_max + 1))
                if not required.issubset(covered):
                    raise ValidationError(
                        {
                            "scores_definition_ref": _(
                                "Alternative '%(ref)s' does not cover the "
                                "requirement's effective range [%(min)s, %(max)s]."
                            )
                            % {
                                "ref": self.scores_definition_ref,
                                "min": resolved_min,
                                "max": resolved_max,
                            }
                        }
                    )

    class Meta:
        verbose_name = _("RequirementNode")
        verbose_name_plural = _("RequirementNodes")


class RequirementNodeAttachment(AbstractBaseModel, FolderMixin):
    """Image or file attached to a requirement node, for embedding in markdown splash screens."""

    requirement_node = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        related_name="attachments",
        verbose_name=_("Requirement node"),
        null=True,
        blank=True,
    )
    file = models.FileField(
        validators=[validate_file_size, validate_file_name],
        verbose_name=_("File"),
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requirement_node_attachments",
        verbose_name=_("Uploaded by"),
    )
    fields_to_check = []

    class Meta:
        verbose_name = _("Requirement node attachment")
        verbose_name_plural = _("Requirement node attachments")

    framework = models.ForeignKey(
        "Framework",
        on_delete=models.CASCADE,
        related_name="image_attachments",
        verbose_name=_("Framework"),
        null=True,
        blank=True,
    )

    def save(self, *args, **kwargs):
        if not self.folder_id and self.requirement_node_id:
            self.folder = self.requirement_node.folder
        if not self.folder_id and self.framework_id:
            self.folder = self.framework.folder
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Attachment for {self.requirement_node}"


class QuickForm(ReferentialObjectMixin, I18nObjectMixin):
    """A standalone form: ordered pages of questions, no requirements, no
    audit. Library-backed like Framework (authored in the library builder,
    published through the library importer)."""

    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="quick_forms",
        verbose_name=_("Library"),
    )
    urn_namespace = models.CharField(
        max_length=50,
        default="custom",
        verbose_name=_("URN namespace"),
    )
    outcomes_definition = models.JSONField(
        default=list, blank=True, verbose_name=_("Outcomes definition")
    )
    scores_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Scores definition")
    )
    # Ordered levels questions share (`config.scale`), see core.quick_form_ratings.
    scales_definition = models.JSONField(
        default=list, blank=True, verbose_name=_("Scales definition")
    )
    title_question_urn = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name=_("Title question"),
        help_text=_(
            "URN of the question whose answer names each response. Without it "
            "every response from the same entry point carries the same name."
        ),
    )
    subject_question_urn = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name=_("Subject question"),
        help_text=_(
            "URN of a single-object reference question naming what each response "
            "is about, e.g. the vendor being assessed."
        ),
    )
    # What an accepted response writes, and where: [{"target": key, "config": {}}],
    # keys from core.quick_form_targets. Part of the form's method, so it travels
    # with the library; configs name objects by stable keys (e.g. tier keys),
    # never by instance ids.
    on_accept = models.JSONField(
        default=list, blank=True, verbose_name=_("Apply on accept")
    )
    # Off: a submitter who could make every on-accept change by hand gets it applied
    # on submit. The library sets it on first load only: an update keeps the choice.
    always_review = models.BooleanField(
        default=False,
        verbose_name=_("Always require review"),
        help_text=_(
            "Even when the person submitting could make the change themselves, "
            "an accepted review is needed before anything is written."
        ),
    )
    # Instance-owned: disabling a form removes it from the assessment menus
    # without unloading the library that carries it.
    enabled = models.BooleanField(
        default=True,
        verbose_name=_("Enabled"),
        help_text=_("Offer this form when assessing an object or publishing it."),
    )
    ref_id_prefix = models.CharField(
        max_length=8,
        blank=True,
        default="",
        verbose_name=_("Reference ID prefix"),
        help_text=_(
            "Prefix for the human reference of each response (e.g. DER gives "
            "DER.000042). Derived from the form's reference ID when left empty."
        ),
    )

    fields_to_check = ["urn"]

    class Meta:
        verbose_name = _("Quick form")
        verbose_name_plural = _("Quick forms")

    def is_deletable(self) -> bool:
        return not self.responses.exists()

    @property
    def resolved_ref_id_prefix(self) -> str:
        """Author-set prefix, else the first alphanumeric run of the form's
        ref_id upper-cased, else QF."""
        if self.ref_id_prefix:
            return self.ref_id_prefix.upper()
        token = re.split(r"[^A-Za-z0-9]+", self.ref_id or "")[0] if self.ref_id else ""
        return (token[:4].upper() or "QF") if token else "QF"

    @property
    def score_bounds(self) -> tuple[int, int]:
        return score_bounds(self.scores_definition)

    @property
    def score_aggregation(self) -> str:
        return normalize_form_aggregation(
            (self.scores_definition or {}).get("aggregation")
        )

    def __str__(self) -> str:
        name = self.get_name_translated
        return f"{self.provider} - {name}" if self.provider else name


class QuickFormPage(ReferentialObjectMixin, I18nObjectMixin):
    """A flat, ordered grouping of questions inside a QuickForm. The
    definition-side mirror of RequirementNode, without a tree and without
    per-page state on the response side."""

    quick_form = models.ForeignKey(
        QuickForm,
        on_delete=models.CASCADE,
        related_name="pages",
        verbose_name=_("Quick form"),
    )
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    is_removed = models.BooleanField(
        default=False,
        verbose_name=_("Is removed"),
        help_text=_(
            "Dropped from the library but kept for the responses that answered it."
        ),
    )
    visibility_expression = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("Visibility expression"),
        help_text=_("CEL expression; the page is hidden when it evaluates to false"),
    )

    class Aggregation(models.TextChoices):
        SUM = "sum", _("Sum")
        MAX = "max", _("Maximum")
        MEAN = "mean", _("Mean")

    aggregation = models.CharField(
        max_length=10,
        choices=Aggregation.choices,
        default=Aggregation.SUM,
        verbose_name=_("Aggregation"),
        help_text=_("How the page's question scores combine into the page score"),
    )
    facts = models.JSONField(
        default=list,
        blank=True,
        verbose_name=_("Facts"),
        help_text=_("The subject's records the page shows (see core.quick_form_facts)"),
    )

    fields_to_check = ["urn"]

    class Meta:
        ordering = ["order"]
        verbose_name = _("Quick form page")
        verbose_name_plural = _("Quick form pages")

    def get_questions_translated(self) -> dict | None:
        return _translate_questions(self)

    def __str__(self) -> str:
        return f"{self.quick_form}: {self.get_name_translated}"


class QuickFormPublication(NameDescriptionMixin, FolderMixin):
    """A quick form made available to an audience: the deployment tier between the
    library-backed form and a response.

    It exists because none of this can live on `QuickForm` — that row is upserted by
    URN on every library update and would be clobbered — and none of it belongs on a
    response either, since it is per-(form, audience) policy rather than per-instance
    state. Crucially it is also the *authorisation*: membership of `audience_groups`
    is what lets a requester file a request, in place of folder-level
    `add_quickformresponse` they will not have.
    """

    quick_form = models.ForeignKey(
        "QuickForm",
        on_delete=models.PROTECT,
        related_name="publications",
        verbose_name=_("Quick form"),
    )
    enabled = models.BooleanField(default=True, verbose_name=_("Enabled"))
    audience_groups = models.ManyToManyField(
        "iam.UserGroup",
        blank=True,
        related_name="quick_form_publications",
        verbose_name=_("Audience groups"),
        help_text=_("Groups that may file this request. Empty means every user."),
    )
    submission_folder = models.ForeignKey(
        "iam.Folder",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quick_form_submissions",
        verbose_name=_("Submission domain"),
        help_text=_(
            "Where responses land. The publication's own domain when left empty."
        ),
    )
    default_reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        related_name="quick_form_publications_as_reviewer",
        verbose_name=_("Default reviewers"),
    )
    allow_multiple_drafts = models.BooleanField(
        default=False,
        verbose_name=_("Allow multiple drafts"),
        help_text=_(
            "Off: a requester with an unfinished draft is handed it back instead of "
            "starting a new one. Submitted requests are never limited."
        ),
    )
    icon = models.CharField(
        max_length=64, blank=True, default="", verbose_name=_("Icon")
    )
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    # Off by default: a form sent to the vendor itself must not show the vendor
    # how it is about to be rated.
    show_projection = models.BooleanField(
        default=False,
        verbose_name=_("Show the projected result to respondents"),
        help_text=_(
            "While filling the form, respondents see what accepting it would "
            "write, e.g. the vendor's tier."
        ),
    )
    # Off: a submitter who could make every on-accept change by hand gets it
    # applied on submit instead of waiting for a second person.
    always_review = models.BooleanField(
        default=False,
        verbose_name=_("Always require review"),
        help_text=_(
            "Even when the person submitting could make the change themselves, "
            "an accepted review is needed before anything is written."
        ),
    )

    fields_to_check = ["name"]

    class Meta:
        ordering = ["order", "name"]
        verbose_name = _("Quick form publication")
        verbose_name_plural = _("Quick form publications")

    @property
    def target_folder(self):
        return self.submission_folder or self.folder

    def __str__(self) -> str:
        return self.name


class Question(AbstractBaseModel, FolderMixin):
    class Type(models.TextChoices):
        TEXT = "text", _("Text")
        NUMBER = "number", _("Number")
        BOOLEAN = "boolean", _("Boolean")
        UNIQUE_CHOICE = "unique_choice", _("Unique choice")
        MULTIPLE_CHOICE = "multiple_choice", _("Multiple choice")
        DATE = "date", _("Date")
        FILE = "file", _("File")
        OBJECT_REFERENCE = "object_reference", _("Object reference")

    # Exactly one parent: a requirement node (compliance questionnaire) or a
    # quick form page (quick form). Enforced by the CheckConstraint below.
    requirement_node = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        related_name="questions",
        verbose_name=_("Requirement node"),
        null=True,
        blank=True,
    )
    page = models.ForeignKey(
        QuickFormPage,
        on_delete=models.CASCADE,
        related_name="questions",
        verbose_name=_("Quick form page"),
        null=True,
        blank=True,
    )
    required = models.BooleanField(default=True, verbose_name=_("Required"))
    urn = models.CharField(max_length=255, unique=True, verbose_name=_("URN"))
    ref_id = models.CharField(
        max_length=100, blank=True, null=True, verbose_name=_("Reference ID")
    )
    text = models.TextField(blank=True, null=True, verbose_name=_("Text"))
    annotation = models.TextField(blank=True, null=True, verbose_name=_("Annotation"))
    type = models.CharField(
        max_length=20,
        choices=Type.choices,
        default=Type.TEXT,
        verbose_name=_("Type"),
    )
    config = models.JSONField(blank=True, null=True, verbose_name=_("Config"))
    depends_on = models.JSONField(blank=True, null=True, verbose_name=_("Depends on"))
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    weight = models.IntegerField(default=1, verbose_name=_("Weight"))
    translations = models.JSONField(
        blank=True, null=True, verbose_name=_("Translations")
    )
    is_removed = models.BooleanField(
        default=False,
        verbose_name=_("Is removed"),
        help_text=_(
            "Dropped from the library but kept for the responses that answered it."
        ),
    )

    class Meta:
        ordering = ["order"]
        verbose_name = _("Question")
        verbose_name_plural = _("Questions")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(requirement_node__isnull=False, page__isnull=True)
                    | Q(requirement_node__isnull=True, page__isnull=False)
                ),
                name="question_exactly_one_parent",
            ),
        ]

    @property
    def node_id(self) -> str | None:
        from core.utils import extract_node_id

        return extract_node_id(self.urn)

    @property
    def owner(self):
        """The RequirementNode or QuickFormPage carrying this question."""
        return self.page if self.page_id else self.requirement_node

    def __str__(self) -> str:
        return f"{self.ref_id or self.urn}: {self.text or ''}"


class QuestionChoice(AbstractBaseModel, FolderMixin):
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="choices",
        verbose_name=_("Question"),
    )
    urn = models.CharField(max_length=255, blank=True, null=True, verbose_name=_("URN"))
    ref_id = models.CharField(
        max_length=100, blank=True, null=True, verbose_name=_("Reference ID")
    )
    value = models.TextField(blank=True, null=True, verbose_name=_("Value"))
    annotation = models.TextField(blank=True, null=True, verbose_name=_("Annotation"))
    add_score = models.IntegerField(blank=True, null=True, verbose_name=_("Add score"))
    compute_result = models.CharField(
        max_length=100, blank=True, null=True, verbose_name=_("Compute result")
    )
    order = models.IntegerField(default=0, verbose_name=_("Order"))
    description = models.TextField(blank=True, null=True, verbose_name=_("Description"))
    color = models.CharField(
        max_length=50, blank=True, null=True, verbose_name=_("Color")
    )
    select_implementation_groups = models.JSONField(
        blank=True, null=True, verbose_name=_("Select implementation groups")
    )
    translations = models.JSONField(
        blank=True, null=True, verbose_name=_("Translations")
    )

    class Meta:
        ordering = ["order"]
        unique_together = [("question", "urn")]
        verbose_name = _("Question choice")
        verbose_name_plural = _("Question choices")

    @property
    def node_id(self) -> str | None:
        from core.utils import extract_node_id

        return extract_node_id(self.urn)

    def __str__(self) -> str:
        return f"{self.ref_id or ''}: {self.value or ''}"


class RequirementMappingSet(ReferentialObjectMixin):
    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="requirement_mapping_sets",
    )

    source_framework = models.ForeignKey(
        Framework,
        on_delete=models.CASCADE,
        verbose_name=_("Source framework"),
        related_name="source_framework",
    )
    target_framework = models.ForeignKey(
        Framework,
        on_delete=models.CASCADE,
        verbose_name=_("Target framework"),
        related_name="target_framework",
    )

    def save(self, *args, **kwargs) -> None:
        if self.source_framework == self.target_framework:
            raise ValidationError(_("Source and related frameworks must be different"))
        return super().save(*args, **kwargs)


class RequirementMapping(models.Model):
    class Coverage(models.TextChoices):
        FULL = "full", _("Full")
        PARTIAL = "partial", _("Partial")
        NOT_RELATED = "not_related", _("Not related")

    class Relationship(models.TextChoices):
        SUBSET = "subset", _("Subset")
        INTERSECT = "intersect", _("Intersect")
        EQUAL = "equal", _("Equal")
        SUPERSET = "superset", _("Superset")
        NOT_RELATED = "not_related", _("Not related")

    class Rationale(models.TextChoices):
        SYNTACTIC = "syntactic", _("Syntactic")
        SEMANTIC = "semantic", _("Semantic")
        FUNCTIONAL = "functional", _("Functional")

    FULL_COVERAGE_RELATIONSHIPS = [
        Relationship.EQUAL,
        Relationship.SUPERSET,
    ]

    PARTIAL_COVERAGE_RELATIONSHIPS = [
        Relationship.INTERSECT,
        Relationship.SUBSET,
    ]

    mapping_set = models.ForeignKey(
        RequirementMappingSet,
        on_delete=models.CASCADE,
        verbose_name=_("Mapping set"),
        related_name="mappings",
    )
    target_requirement = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        verbose_name=_("Target requirement"),
        related_name="target_requirement",
    )
    relationship = models.CharField(
        max_length=20,
        choices=Relationship.choices,
        default=Relationship.NOT_RELATED,
        verbose_name=_("Relationship"),
    )
    rationale = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        choices=Rationale.choices,
        verbose_name=_("Rationale"),
    )
    source_requirement = models.ForeignKey(
        RequirementNode,
        on_delete=models.CASCADE,
        verbose_name=_("Source requirement"),
        related_name="source_requirement",
    )
    strength_of_relationship = models.PositiveSmallIntegerField(
        null=True,
        verbose_name=_("Strength of relationship"),
        validators=[MaxValueValidator(10)],
    )
    annotation = models.TextField(null=True, blank=True, verbose_name=_("Annotation"))

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    @property
    def coverage(self) -> str:
        if self.relationship == RequirementMapping.Relationship.NOT_RELATED:
            return RequirementMapping.Coverage.NOT_RELATED
        if self.relationship in self.FULL_COVERAGE_RELATIONSHIPS:
            return RequirementMapping.Coverage.FULL
        return RequirementMapping.Coverage.PARTIAL


########################### Domain objects #########################


class Perimeter(AutoRefIdMixin, NameDescriptionMixin, FolderMixin):
    PRJ_LC_STATUS = [
        ("undefined", _("Undefined")),
        ("in_design", _("Design")),
        ("in_dev", _("Development")),
        ("in_prod", _("Production")),
        ("eol", _("EndOfLife")),
        ("dropped", _("Dropped")),
    ]

    auto_ref_id_prefix = "PER"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    lc_status = models.CharField(
        max_length=20,
        default="in_design",
        choices=PRJ_LC_STATUS,
        verbose_name=_("Status"),
    )
    default_assignee = models.ManyToManyField(
        "core.actor",
        related_name="perimeter_default_assignee",
        verbose_name="Default assignee",
        blank=True,
    )
    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Perimeter")
        verbose_name_plural = _("Perimeters")

    def overall_compliance(self):
        compliance_assessments_list = [
            compliance_assessment
            for compliance_assessment in self.compliance_assessment_set.all()
        ]
        count = (
            RequirementAssessment.objects.filter(status="compliant")
            .filter(compliance_assessment__in=compliance_assessments_list)
            .count()
        )
        total = RequirementAssessment.objects.filter(
            compliance_assessment__in=compliance_assessments_list
        ).count()
        if total == 0:
            return 0
        return round(count * 100 / total)

    def __str__(self):
        return self.folder.name + "/" + self.name


class SecurityException(
    AutoRefIdMixin, NameDescriptionMixin, FolderMixin, CustomFieldsMixin
):
    class Status(models.TextChoices):
        DRAFT = "draft", "draft"
        IN_REVIEW = "in_review", "in review"
        APPROVED = "approved", "approved"
        REJECTED = "rejected", "rejected"
        RESOLVED = "resolved", "resolved"
        EXPIRED = "expired", "expired"
        DEPRECATED = "deprecated", "deprecated"

    auto_ref_id_prefix = "EXC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("Reference ID")
    )
    severity = models.SmallIntegerField(
        verbose_name="Severity", choices=Severity.choices, default=Severity.UNDEFINED
    )
    status = models.CharField(
        verbose_name="Status",
        choices=Status.choices,
        null=False,
        default=Status.DRAFT,
        max_length=20,
    )
    expiration_date = models.DateField(
        help_text="Specify when the security exception will no longer apply",
        null=True,
        verbose_name="Expiration date",
    )
    owners = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name="Owner",
        related_name="security_exceptions",
    )
    approver = models.ForeignKey(
        User,
        max_length=200,
        verbose_name=_("Approver"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    evidences = models.ManyToManyField(
        "Evidence",
        blank=True,
        verbose_name=_("Evidences"),
        related_name="security_exceptions",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    link = models.URLField(
        null=True, blank=True, max_length=2048, verbose_name=_("Link")
    )

    fields_to_check = ["ref_id", "name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()


class AssetCapability(ReferentialObjectMixin, I18nObjectMixin):
    DEFAULT_ASSET_CAPABILITIES = [
        "confidentiality",
        "integrity",
        "availability",
        "proof",
        "authenticity",
        "privacy",
        "safety",
        "rto",
        "rpo",
        "mtd",
    ]

    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name

    @classmethod
    def create_default_values(cls):
        for value in cls.DEFAULT_ASSET_CAPABILITIES:
            AssetCapability.objects.update_or_create(
                name=value,
            )

    class Meta:
        ordering = ["name"]
        verbose_name = "Asset Capability"
        verbose_name_plural = "Asset Capabilities"


class Asset(
    AutoRefIdMixin,
    IntegrationSyncableMixin,
    NameDescriptionMixin,
    FolderMixin,
    FilteringLabelMixin,
    CustomFieldsMixin,
):
    INTEGRATION_MODEL_KEY = "asset"
    INTEGRATION_SYNCABLE_FIELDS: Final[set[str]] = {
        "name",
        "description",
        "ref_id",
        "type",
        "reference_link",
        "observation",
    }

    class Type(models.TextChoices):
        """
        The type of the asset.

        An asset can either be a primary or a support asset.
        A support asset can be linked to another "parent" asset of type primary or support.
        Cycles are not allowed
        """

        PRIMARY = "PR", _("Primary")
        SUPPORT = "SP", _("Support")

    DEFAULT_SECURITY_OBJECTIVES = (
        "confidentiality",
        "integrity",
        "availability",
        "proof",
        "authenticity",
        "privacy",
        "safety",
    )

    SECURITY_OBJECTIVES_JSONSCHEMA = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://ciso-assistant.com/schemas/assets/security_objectives.schema.json",
        "title": "Security objectives",
        "description": "The security objectives of the asset",
        "type": "object",
        "properties": {
            "objectives": {
                "type": "object",
                "patternProperties": {
                    "^[a-z_]+$": {
                        "type": "object",
                        "properties": {
                            "value": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": 4,
                            },
                            "is_enabled": {
                                "type": "boolean",
                            },
                        },
                    },
                },
            }
        },
    }

    DEFAULT_DISASTER_RECOVERY_OBJECTIVES = ("rto", "rpo", "mtd")

    DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://ciso-assistant.com/schemas/assets/security_objectives.schema.json",
        "title": "Security objectives",
        "description": "The security objectives of the asset",
        "type": "object",
        "properties": {
            "objectives": {
                "type": "object",
                "patternProperties": {
                    "^[a-z_]+$": {
                        "type": "object",
                        "properties": {
                            "value": {
                                "type": "integer",
                                "minimum": 0,
                            },
                        },
                    },
                },
            }
        },
    }

    SECURITY_OBJECTIVES_SCALES = {
        "1-3": [1, 2, 3, 3, 3],
        "1-4": [1, 2, 3, 4, 4],
        "1-5": [1, 2, 3, 4, 5],
        "0-3": [0, 1, 2, 3, 3],
        "0-4": [0, 1, 2, 3, 4],
        "FIPS-199": ["low", "moderate", "moderate", "high", "high"],
    }

    business_value = models.CharField(
        max_length=200, blank=True, verbose_name=_("business value")
    )
    type = models.CharField(
        max_length=2, choices=Type.choices, default=Type.SUPPORT, verbose_name=_("type")
    )
    parent_assets = models.ManyToManyField(
        "self",
        blank=True,
        verbose_name=_("parent assets"),
        symmetrical=False,
        related_name="child_assets",
    )
    reference_link = models.URLField(
        null=True,
        blank=True,
        max_length=2048,
        help_text=_("External url for action follow-up (eg. Jira ticket)"),
        verbose_name=_("Link"),
    )
    security_objectives = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Security objectives"),
        help_text=_("The security objectives of the asset"),
        validators=[JSONSchemaInstanceValidator(SECURITY_OBJECTIVES_JSONSCHEMA)],
    )
    disaster_recovery_objectives = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Disaster recovery objectives"),
        help_text=_("The disaster recovery objectives of the asset"),
        validators=[
            JSONSchemaInstanceValidator(DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA)
        ],
    )

    security_capabilities = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Security capabilities"),
        help_text=_("Actual security capabilities"),
        validators=[JSONSchemaInstanceValidator(SECURITY_OBJECTIVES_JSONSCHEMA)],
    )

    recovery_capabilities = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Recovery objectives"),
        help_text=_("Actual recovery objectives"),
        validators=[
            JSONSchemaInstanceValidator(DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA)
        ],
    )
    overridden_children_capabilities = models.ManyToManyField(
        AssetCapability, blank=True, verbose_name=_("Overridden children capabilities")
    )
    auto_ref_id_prefix = "AST"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="assets",
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="assets",
    )
    asset_class = models.ForeignKey(
        "AssetClass",
        related_name="assets",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    lifecycle_stage = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assets_lifecycle_stage",
        limit_choices_to={"field_path": Terminology.FieldPath.ASSET_LIFECYCLE_STAGE},
        verbose_name=_("Lifecycle stage"),
    )
    # Written only by core.asset_tiers.set_asset_tier, which keeps the history.
    security_tier = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assets_security_tier",
        limit_choices_to={"field_path": Terminology.FieldPath.ASSET_SECURITY_TIER},
        verbose_name=_("Security tier"),
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    is_business_function = models.BooleanField("is_business_function", default=False)
    is_internet_facing = models.BooleanField(_("Internet-facing"), default=False)
    is_crown_jewel = models.BooleanField(_("Crown jewel"), default=False)
    dora_licenced_activity = models.CharField(
        max_length=50,
        choices=dora.DORA_LICENSED_ACTIVITY_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("DORA Licensed Activity"),
    )
    dora_criticality_assessment = models.CharField(
        max_length=50,
        choices=dora.DORA_YES_NO_ASSESSMENT_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("DORA Criticality Assessment"),
    )
    dora_criticality_justification = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("DORA Criticality Justification"),
    )
    dora_discontinuing_impact = models.CharField(
        max_length=50,
        choices=dora.DORA_DISCONTINUING_IMPACT_CHOICES,
        blank=True,
        null=True,
        verbose_name=_("DORA Discontinuing Impact"),
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name_plural = _("Assets")
        verbose_name = _("Asset")

    def __str__(self) -> str:
        return str(self.name)

    @property
    def is_primary(self) -> bool:
        """
        Returns True if the asset is a primary asset.
        """
        return self.type == Asset.Type.PRIMARY

    @property
    def is_support(self) -> bool:
        """
        Returns True if the asset is a support asset.
        """
        return self.type == Asset.Type.SUPPORT

    def ancestors_plus_self(self) -> set[Self]:
        """
        Returns a set containing the asset itself and all its ancestors using a
        constant number of queries (2).
        """
        all_links = self.__class__.parent_assets.through.objects.values_list(
            "from_asset_id", "to_asset_id"
        )
        child_to_parents_map = {}
        for child_id, parent_id in all_links:
            if child_id not in child_to_parents_map:
                child_to_parents_map[child_id] = set()
            child_to_parents_map[child_id].add(parent_id)
        ancestor_ids = {self.pk}
        queue = deque([self.pk])  # NOTE: using deque rather than list for O(1) pops
        while queue:
            current_id = queue.popleft()
            parent_ids = child_to_parents_map.get(current_id, set())
            for parent_id in parent_ids:
                if parent_id not in ancestor_ids:
                    ancestor_ids.add(parent_id)
                    queue.append(parent_id)
        return set(self.__class__.objects.filter(pk__in=ancestor_ids))

    def get_children(self):
        return self.child_assets.all()

    def get_descendants(self) -> set[Self]:
        """
        Returns a set of all descendant assets using a constant number of
        queries (2).
        """
        all_links = self.__class__.parent_assets.through.objects.values_list(
            "from_asset_id", "to_asset_id"
        )
        parent_to_children_map = {}
        for child_id, parent_id in all_links:
            if parent_id not in parent_to_children_map:
                parent_to_children_map[parent_id] = set()
            parent_to_children_map[parent_id].add(child_id)
        descendant_ids = set()
        visited_ids = {
            self.pk
        }  # NOTE: keeping track of visited ids as a guardrail in the unlikely event of cycles in the assets graph
        queue = deque([self.pk])  # NOTE: using deque rather than list for O(1) pops
        while queue:
            current_id = queue.popleft()
            child_ids = parent_to_children_map.get(current_id, set())
            for child_id in child_ids:
                if child_id not in visited_ids:
                    visited_ids.add(child_id)
                    descendant_ids.add(child_id)
                    queue.append(child_id)
        return set(self.__class__.objects.filter(pk__in=descendant_ids))

    @property
    def children_assets(self):
        descendants = self.get_descendants()
        descendant_ids = [d.id for d in descendants]
        return Asset.objects.filter(id__in=descendant_ids).exclude(id=self.id)

    @classmethod
    def _prefetch_graph_data(cls, initial_assets: list) -> dict:
        """
        Finds all ancestors and descendants of the initial assets using a constant
        number of database queries (2), ideal for deep or complex hierarchies.

        This method pre-fetches all parent-child links into memory to build a
        complete graph, then traverses it without any further database calls to
        identify the relevant subgraph.
        """
        if not initial_assets:
            return {"child_to_parents": {}, "parent_to_children": {}}

        # First query: fetch all parent-child relationships in the entire table
        all_links = list(
            cls.parent_assets.through.objects.values_list(
                "from_asset_id", "to_asset_id"
            )
        )

        # Build in-memory maps of the entire graph
        child_to_parents_map = {}
        parent_to_children_map = {}
        for child_id, parent_id in all_links:
            child_to_parents_map.setdefault(child_id, set()).add(parent_id)
            parent_to_children_map.setdefault(parent_id, set()).add(child_id)

        # find all relevant IDs (ancestors and descendants).
        initial_ids = {asset.id for asset in initial_assets}
        all_relevant_ids = set(initial_ids)

        # find all ancestors
        queue = deque(initial_ids)
        visited_ancestors = set(initial_ids)
        while queue:
            current_id = queue.popleft()
            parent_ids = child_to_parents_map.get(current_id, set())
            for parent_id in parent_ids:
                if parent_id not in visited_ancestors:
                    visited_ancestors.add(parent_id)
                    all_relevant_ids.add(parent_id)
                    queue.append(parent_id)

        # find all descendants
        queue = deque(initial_ids)
        visited_descendants = set(initial_ids)
        while queue:
            current_id = queue.popleft()
            child_ids = parent_to_children_map.get(current_id, set())
            for child_id in child_ids:
                if child_id not in visited_descendants:
                    visited_descendants.add(child_id)
                    all_relevant_ids.add(child_id)
                    queue.append(child_id)

        # Second query: fetch all the actual assets
        asset_map = {a.id: a for a in cls.objects.filter(id__in=all_relevant_ids)}

        # Keep only the links inside the relevant subgraph, from the links already in
        # memory: re-querying with two IN lists took 11 s on SQLite at 10k assets.
        relevant_links = [
            (child_id, parent_id)
            for child_id, parent_id in all_links
            if child_id in all_relevant_ids and parent_id in all_relevant_ids
        ]

        # Build the final object maps for in-memory traversal by the caller
        obj_child_to_parents = {}
        obj_parent_to_children = {}
        for child_id, parent_id in relevant_links:
            child_obj = asset_map.get(child_id)
            parent_obj = asset_map.get(parent_id)
            if child_obj and parent_obj:
                obj_child_to_parents.setdefault(child_obj, set()).add(parent_obj)
                obj_parent_to_children.setdefault(parent_obj, set()).add(child_obj)

        return {
            "child_to_parents": obj_child_to_parents,
            "parent_to_children": obj_parent_to_children,
        }

    @classmethod
    def _get_all_descendants(cls, start_asset, parent_to_children: dict) -> set:
        """Performs an in-memory BFS to find all descendants."""
        descendants = set()
        queue = deque([start_asset])
        visited = {start_asset}
        while queue:
            current = queue.popleft()
            for child in parent_to_children.get(current, set()):
                if child not in visited:
                    visited.add(child)
                    descendants.add(child)
                    queue.append(child)
        return descendants

    @classmethod
    def _get_all_ancestors(cls, start_asset, child_to_parents: dict) -> set:
        """Performs an in-memory BFS to find all ancestors."""
        ancestors = set()
        queue = deque([start_asset])
        visited = {start_asset}
        while queue:
            current = queue.popleft()
            for parent in child_to_parents.get(current, set()):
                if parent not in visited:
                    visited.add(parent)
                    ancestors.add(parent)
                    queue.append(parent)
        return ancestors

    @classmethod
    def _aggregate_security_objectives(cls, primary_ancestors: set) -> dict:
        """Aggregates security objectives from primary ancestors (highest value wins)."""
        agg_obj = {}
        for asset in primary_ancestors:
            objectives = asset.security_objectives.get("objectives", {})
            for key, content in objectives.items():
                if not content.get("is_enabled", False):
                    continue

                value = content.get("value", 0)
                if key not in agg_obj or value > agg_obj[key].get("value", 0):
                    agg_obj[key] = content.copy()
        return agg_obj

    @classmethod
    def _aggregate_dro_objectives(cls, primary_ancestors: set) -> dict:
        """Aggregates DRO objectives from primary ancestors (lowest non-zero value wins)."""
        agg_obj = {}
        for asset in primary_ancestors:
            objectives = asset.disaster_recovery_objectives.get("objectives", {})
            for key, content in objectives.items():
                value = content.get("value")
                # Skip None or 0 values (treat as "not set")
                if not value:
                    continue

                current_value = agg_obj.get(key, {}).get("value")
                if current_value is None or value < current_value:
                    agg_obj[key] = content.copy()
        return agg_obj

    @classmethod
    def _aggregate_security_capabilities(
        cls, supporting_descendants: set, parent_asset=None, parent_to_children=None
    ) -> dict:
        """
        Aggregates security capabilities from supporting descendants (lowest value wins - worst case).
        Supporting assets can override capabilities - when overridden, the overriding asset's value is used directly,
        and its descendants are excluded for that capability only (not globally).

        If `parent_to_children` is provided, it is reused instead of re-running
        `_prefetch_graph_data` — this avoids an extra full-graph prefetch per invocation
        when the caller already built the graph for a batch of assets.
        """
        # Build descendant map with constant DB queries using prefetched graph data
        descendants_map = {}
        if parent_to_children is None and parent_asset is not None:
            parent_to_children = cls._prefetch_graph_data([parent_asset])[
                "parent_to_children"
            ]
        if parent_to_children is not None:
            for asset in supporting_descendants:
                descendants_map[asset.id] = cls._get_all_descendants(
                    asset, parent_to_children
                )
        else:
            # Fallback for when neither parent_asset nor parent_to_children is provided
            for asset in supporting_descendants:
                descendants_map[asset.id] = asset.get_descendants()

        # Track which capabilities are overridden by which assets.
        # Uses `.all()` (not `.values_list`) so the prefetch cache is honored.
        overrides = {}  # {cap_name: [list of assets that override it]}
        for asset in supporting_descendants:
            for cap in asset.overridden_children_capabilities.all():
                overrides.setdefault(cap.name, []).append(asset)

        agg_cap = {}
        for asset in supporting_descendants:
            capabilities = asset.security_capabilities.get("objectives", {})
            for key, content in capabilities.items():
                if not content.get("is_enabled", False):
                    continue

                value = content.get("value")
                if value is None:
                    continue

                # Check if this asset should be skipped due to an ancestor's override
                skip = False
                if key in overrides:
                    for overriding_asset in overrides[key]:
                        # Skip if this asset is a descendant of an overriding asset
                        if asset != overriding_asset and asset in descendants_map.get(
                            overriding_asset.id, set()
                        ):
                            skip = True
                            break

                if skip:
                    continue

                if key not in agg_cap or value < agg_cap.get(key, {}).get(
                    "value", float("inf")
                ):
                    agg_cap[key] = content.copy()

        return agg_cap

    @classmethod
    def _aggregate_recovery_capabilities(
        cls, supporting_descendants: set, parent_asset=None, parent_to_children=None
    ) -> dict:
        """
        Aggregates recovery capabilities from supporting descendants (highest value wins - worst case).
        Supporting assets can override capabilities - when overridden, the overriding asset's value is used directly,
        and its descendants are excluded for that capability only (not globally).

        If `parent_to_children` is provided, it is reused instead of re-running
        `_prefetch_graph_data`.
        """
        # Build descendant map with constant DB queries using prefetched graph data
        descendants_map = {}
        if parent_to_children is None and parent_asset is not None:
            parent_to_children = cls._prefetch_graph_data([parent_asset])[
                "parent_to_children"
            ]
        if parent_to_children is not None:
            for asset in supporting_descendants:
                descendants_map[asset.id] = cls._get_all_descendants(
                    asset, parent_to_children
                )
        else:
            # Fallback for when neither parent_asset nor parent_to_children is provided
            for asset in supporting_descendants:
                descendants_map[asset.id] = asset.get_descendants()

        # Track which capabilities are overridden by which assets.
        # Uses `.all()` (not `.values_list`) so the prefetch cache is honored.
        overrides = {}  # {cap_name: [list of assets that override it]}
        for asset in supporting_descendants:
            for cap in asset.overridden_children_capabilities.all():
                overrides.setdefault(cap.name, []).append(asset)

        agg_cap = {}
        for asset in supporting_descendants:
            capabilities = asset.recovery_capabilities.get("objectives", {})
            for key, content in capabilities.items():
                value = content.get("value")
                if value is None:
                    continue

                # Check if this asset should be skipped due to an ancestor's override
                skip = False
                if key in overrides:
                    for overriding_asset in overrides[key]:
                        # Skip if this asset is a descendant of an overriding asset
                        if asset != overriding_asset and asset in descendants_map.get(
                            overriding_asset.id, set()
                        ):
                            skip = True
                            break

                if skip:
                    continue

                current_value = agg_cap.get(key, {}).get("value")
                if current_value is None or value > current_value:
                    agg_cap[key] = content.copy()

        return agg_cap

    @classmethod
    def _get_security_objective_scale(cls) -> str:
        """Fetches the global setting for the security objective scale."""
        settings = GlobalSettings.objects.filter(name="general").first()
        if settings:
            return settings.value.get("security_objective_scale", "1-4")
        return "1-4"

    def get_security_objectives(self) -> dict[str, dict[str, dict[str, int | bool]]]:
        """
        Gets the security objectives of a given asset.
        If the asset is a primary asset, the security objectives are directly stored in the asset.
        If the asset is a supporting asset, the security objectives are the union of the security objectives of all the primary assets it supports.
        If multiple ancestors share the same security objective, its value in the result is its highest value among the ancestors.
        """
        if self.security_objectives.get("objectives"):
            self.security_objectives["objectives"] = {
                key: self.security_objectives["objectives"][key]
                for key in Asset.DEFAULT_SECURITY_OBJECTIVES
                if key in self.security_objectives["objectives"]
            }

        if self.is_primary:
            return self.security_objectives

        ancestors = self.ancestors_plus_self()
        primary_assets = {asset for asset in ancestors if asset.is_primary}
        if not primary_assets:
            return {}

        security_objectives = {}
        for asset in primary_assets:
            for key, content in asset.security_objectives.get("objectives", {}).items():
                if not content.get("is_enabled", False):
                    continue
                if key not in security_objectives:
                    security_objectives[key] = content
                else:
                    security_objectives[key]["value"] = max(
                        security_objectives[key].get("value", 0),
                        content.get("value", 0),
                    )
        return {"objectives": security_objectives}

    def get_disaster_recovery_objectives(self) -> dict[str, dict[str, dict[str, int]]]:
        """
        Gets the disaster recovery objectives of a given asset.
        If the asset is a primary asset, the disaster recovery objectives are directly stored in the asset.
        If the asset is a supporting asset, the disaster recovery objectives are the union of the disaster recovery objectives of all the primary assets it supports.
        If multiple ancestors share the same disaster recovery objective, its value in the result is its lowest value among the ancestors.
        """
        if self.is_primary:
            return self.disaster_recovery_objectives

        ancestors = self.ancestors_plus_self()
        primary_assets = {asset for asset in ancestors if asset.is_primary}
        if not primary_assets:
            return {}

        disaster_recovery_objectives = {}
        for asset in primary_assets:
            for key, content in asset.disaster_recovery_objectives.get(
                "objectives", {}
            ).items():
                value = content.get("value")
                # Skip None or 0 values (treat as "not set")
                if not value:
                    continue
                if key not in disaster_recovery_objectives:
                    disaster_recovery_objectives[key] = content.copy()
                else:
                    current_value = disaster_recovery_objectives[key].get("value")
                    if current_value is None or value < current_value:
                        disaster_recovery_objectives[key]["value"] = value

        return {"objectives": disaster_recovery_objectives}

    def get_security_capabilities(self) -> dict[str, dict[str, dict[str, int | bool]]]:
        """
        Gets the security capabilities of a given asset.
        If the asset is a supporting asset, the security capabilities are directly stored in the asset.
        If the asset is a primary asset, the security capabilities are the union of the security capabilities of all the supporting assets it depends on.
        If multiple descendants share the same security capability, its value in the result is its lowest value among the descendants (worst case scenario).
        Supporting assets can override capabilities propagation using overridden_children_capabilities - in this case, the overriding asset's value is used directly.
        """
        if self.security_capabilities.get("objectives"):
            self.security_capabilities["objectives"] = {
                key: self.security_capabilities["objectives"][key]
                for key in Asset.DEFAULT_SECURITY_OBJECTIVES
                if key in self.security_capabilities["objectives"]
            }

        if not self.is_primary:
            return self.security_capabilities

        # For primary assets, delegate to class method for aggregation
        # Use prefetch pattern to avoid N+1 queries even in detail views
        graph = self._prefetch_graph_data([self])
        descendants = self._get_all_descendants(self, graph["parent_to_children"])
        supporting_assets = {asset for asset in descendants if not asset.is_primary}
        if not supporting_assets:
            return {}

        aggregated = self._aggregate_security_capabilities(supporting_assets, self)
        return {"objectives": aggregated}

    def get_recovery_capabilities(self) -> dict[str, dict[str, dict[str, int]]]:
        """
        Gets the recovery capabilities of a given asset.
        If the asset is a supporting asset, the recovery capabilities are directly stored in the asset.
        If the asset is a primary asset, the recovery capabilities are the union of the recovery capabilities of all the supporting assets it depends on.
        If multiple descendants share the same recovery capability, its value in the result is its highest value among the descendants (worst case scenario).
        Supporting assets can override capabilities propagation using overridden_children_capabilities - in this case, the overriding asset's value is used directly.
        """
        if not self.is_primary:
            return self.recovery_capabilities

        # For primary assets, delegate to class method for aggregation
        # Use prefetch pattern to avoid N+1 queries even in detail views
        graph = self._prefetch_graph_data([self])
        descendants = self._get_all_descendants(self, graph["parent_to_children"])
        supporting_assets = {asset for asset in descendants if not asset.is_primary}
        if not supporting_assets:
            return {}

        aggregated = self._aggregate_recovery_capabilities(supporting_assets, self)
        return {"objectives": aggregated}

    def get_security_objectives_display(self) -> list[dict[str, int]]:
        """
        Gets the security objectives values of a given asset.
        """
        security_objectives = self.get_security_objectives()
        if len(security_objectives) == 0:
            return []
        general_settings = GlobalSettings.objects.filter(name="general").first()
        scale = (
            general_settings.value.get("security_objective_scale", "1-4")
            if general_settings
            else "1-4"
        )
        return [
            {key: self.SECURITY_OBJECTIVES_SCALES[scale][content.get("value", 0)]}
            for key, content in sorted(
                security_objectives.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_SECURITY_OBJECTIVES.index(x[0]),
            )
            if content.get("is_enabled", False)
            and content.get("value", -1) in range(0, 5)
        ]

    def get_disaster_recovery_objectives_display(self) -> list[dict[str, str]]:
        def format_seconds(seconds: int) -> str:
            days, remainder = divmod(seconds, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, secs = divmod(remainder, 60)

            parts = []
            if days > 0:
                parts.append(f"{days}{duration_day_unit()}")
            if hours > 0:
                parts.append(f"{hours}h")
            if minutes > 0:
                parts.append(f"{minutes:02d}m" if parts else f"{minutes}m")
            if secs > 0 or (
                not parts
            ):  # Always show seconds if no other parts, or if > 0
                parts.append(f"{secs:02d}s" if parts else f"{secs}s")

            return "".join(parts)

        """
        Gets the disaster recovery objectives of a given asset as strings.
        """
        disaster_recovery_objectives = self.get_disaster_recovery_objectives()
        return [
            {"str": f"{key}: {format_seconds(content.get('value', 0))}"}
            for key, content in sorted(
                disaster_recovery_objectives.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_DISASTER_RECOVERY_OBJECTIVES.index(x[0]),
            )
            if content.get("value", 0)
        ]

    def get_security_capabilities_display(self) -> list[dict[str, int]]:
        """
        Gets the security capabilities values of a given asset.
        """
        security_capabilities = self.get_security_capabilities()
        if len(security_capabilities) == 0:
            return []
        general_settings = GlobalSettings.objects.filter(name="general").first()
        scale = (
            general_settings.value.get("security_objective_scale", "1-4")
            if general_settings
            else "1-4"
        )
        return [
            {key: self.SECURITY_OBJECTIVES_SCALES[scale][content.get("value", 0)]}
            for key, content in sorted(
                security_capabilities.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_SECURITY_OBJECTIVES.index(x[0]),
            )
            if content.get("is_enabled", False)
            and content.get("value", -1) in range(0, 5)
        ]

    def get_recovery_capabilities_display(self) -> list[dict[str, str]]:
        def format_seconds(seconds: int) -> str:
            days, remainder = divmod(seconds, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, secs = divmod(remainder, 60)

            parts = []
            if days > 0:
                parts.append(f"{days}{duration_day_unit()}")
            if hours > 0:
                parts.append(f"{hours}h")
            if minutes > 0:
                parts.append(f"{minutes:02d}m" if parts else f"{minutes}m")
            if secs > 0 or (
                not parts
            ):  # Always show seconds if no other parts, or if > 0
                parts.append(f"{secs:02d}s" if parts else f"{secs}s")

            return "".join(parts)

        """
        Gets the recovery capabilities of a given asset as strings.
        """
        recovery_capabilities = self.get_recovery_capabilities()
        return [
            {"str": f"{key}: {format_seconds(content.get('value', 0))}"}
            for key, content in sorted(
                recovery_capabilities.get("objectives", {}).items(),
                key=lambda x: self.DEFAULT_DISASTER_RECOVERY_OBJECTIVES.index(x[0]),
            )
            if content.get("value", 0)
        ]

    def save(self, *args, **kwargs) -> None:
        # Capture changed syncable fields before writing, for outbound sync.
        changed_fields = self._capture_sync_changed_fields()
        # _state.adding, not `pk is None`: the UUID pk is defaulted at
        # instantiation, so pk is never None even for unsaved rows.
        is_new = self._state.adding
        # ``skip_sync`` lets the inbound pull path write without re-triggering a
        # push (set by the orchestrator's _update_local_object).
        skip_sync = kwargs.pop("skip_sync", False)
        self.full_clean()
        super().save(*args, **kwargs)
        if not skip_sync:
            self._trigger_sync(is_new=is_new, changed_fields=changed_fields)

    def get_security_objectives_comparison(
        self, security_objectives=None, security_capabilities=None
    ) -> list[dict]:
        """
        Compare security objectives (expectation) vs capabilities (reality) using RAW values.
        Returns a list of dicts with: objective, expectation, reality, verdict.
        Verdict is True if objective is met, False if not met, None if cannot be determined.

        Callers may pass security_objectives/capabilities (as {"objectives": {...}})
        to skip the per-asset graph traversal.
        """
        # Read raw JSON structures (no display/scales)
        so = (
            security_objectives
            if security_objectives is not None
            else self.get_security_objectives()
        )
        sc = (
            security_capabilities
            if security_capabilities is not None
            else self.get_security_capabilities()
        )

        so_obj = (so or {}).get("objectives", {}) or {}
        sc_obj = (sc or {}).get("objectives", {}) or {}

        # Build ordered list of objective keys: defaults first (if present), then any extras
        default_order = list(getattr(self, "DEFAULT_SECURITY_OBJECTIVES", []))
        extra_keys = sorted(k for k in so_obj.keys() if k not in default_order)
        ordered_keys = default_order + extra_keys

        result = []
        for key in ordered_keys:
            objective = so_obj.get(key) or {}
            capacity = sc_obj.get(key) or {}
            # Only compare enabled and valid (0..4) expectations

            has_objective = objective.get("is_enabled", False)
            exp_value = None
            if has_objective:
                exp_value = objective.get("value", None)

            has_capacity = capacity.get("is_enabled", False)
            real_value = None
            if has_capacity:
                real_value = capacity.get("value", None)

            verdict = None
            if isinstance(real_value, int) and isinstance(exp_value, int):
                verdict = real_value >= exp_value

            result.append(
                {
                    "objective": key,
                    "expectation": exp_value,
                    "reality": real_value,
                    "verdict": verdict,
                }
            )

        return result

    def get_recovery_objectives_comparison(
        self,
        disaster_recovery_objectives=None,
        recovery_capabilities=None,
        display_objectives_list=None,
        display_capabilities_list=None,
    ) -> list[dict]:
        """
        Compare recovery objectives (expectation) vs capabilities (reality).
        Returns list with objective, expectation, reality, and verdict.
        Compares raw seconds numerically, outputs formatted display strings.
        Verdict is True if objective is met, False if not met, None if cannot be determined.

        Callers may pass the raw ({"objectives": {...}}) and display ([{"str": ...}])
        inputs to skip the per-asset graph traversal.
        """

        dr_src = (
            disaster_recovery_objectives
            if disaster_recovery_objectives is not None
            else self.get_disaster_recovery_objectives()
        )
        rc_src = (
            recovery_capabilities
            if recovery_capabilities is not None
            else self.get_recovery_capabilities()
        )

        def _normalize_seconds(source: dict) -> dict[str, int]:
            if not isinstance(source, dict):
                return {}
            inner = source.get("objectives")
            data = inner if isinstance(inner, dict) else source
            out: dict[str, int] = {}
            for k, v in data.items():
                if isinstance(v, dict):
                    val = v.get("value")
                    if isinstance(val, (int, float)) and val >= 0:
                        out[k] = int(val)
            return out

        objectives = _normalize_seconds(dr_src)
        capabilities = _normalize_seconds(rc_src)

        default_order = list(getattr(self, "DEFAULT_DISASTER_RECOVERY_OBJECTIVES", []))
        extras = sorted(k for k in objectives.keys() if k not in default_order)
        ordered_keys = default_order + extras

        result: list[dict] = []
        for key in ordered_keys:
            exp_value = objectives.get(key)
            real_value = capabilities.get(key)

            verdict = None
            if (
                isinstance(exp_value, int)
                and isinstance(real_value, int)
                and exp_value > 0
                and real_value > 0
            ):
                verdict = real_value <= exp_value

            result.append(
                {
                    "objective": key,
                    "verdict": verdict,
                }
            )

        # inject display strings for rendering
        def _parse_display(data):
            parsed = {}
            for item in data:
                s = item.get("str", "")
                if ":" in s:
                    k, v = s.split(":", 1)
                    parsed[k.strip().lower()] = v.strip()
            return parsed

        display_objectives = _parse_display(
            display_objectives_list
            if display_objectives_list is not None
            else self.get_disaster_recovery_objectives_display()
        )
        display_capabilities = _parse_display(
            display_capabilities_list
            if display_capabilities_list is not None
            else self.get_recovery_capabilities_display()
        )

        for item in result:
            key = item["objective"].lower()
            item["expectation"] = display_objectives.get(key)
            item["reality"] = display_capabilities.get(key)

        return result


class AssetTierChange(AbstractBaseModel):
    """One change of an asset's security tier. Append-only."""

    class Source(models.TextChoices):
        ASSESSMENT = "assessment", "assessment"
        OVERRIDE = "override", "override"
        MANUAL = "manual", "manual"

    IAM_SCOPE_FIELD = "asset"

    asset = models.ForeignKey(
        Asset,
        on_delete=models.CASCADE,
        related_name="tier_changes",
        verbose_name=_("Asset"),
    )
    tier = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        related_name="+",
        limit_choices_to={"field_path": Terminology.FieldPath.ASSET_SECURITY_TIER},
        verbose_name=_("Security tier"),
    )
    previous_tier = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Previous tier"),
    )
    source = models.CharField(
        max_length=20, choices=Source.choices, verbose_name=_("Source")
    )
    value = models.FloatField(null=True, blank=True, verbose_name=_("Value"))
    response = models.ForeignKey(
        "core.QuickFormResponse",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Assessment"),
    )
    changed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="asset_tier_changes",
        verbose_name=_("Changed by"),
    )
    note = models.TextField(blank=True, default="", verbose_name=_("Note"))

    class Meta:
        verbose_name = _("Asset tier change")
        verbose_name_plural = _("Asset tier changes")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.asset}: {self.previous_tier} → {self.tier}"


class AssetClass(NameDescriptionMixin, FolderMixin):
    parent = models.ForeignKey(
        "AssetClass", on_delete=models.CASCADE, blank=True, null=True
    )
    builtin = models.BooleanField(default=False, verbose_name=_("Built-in"))
    is_visible = models.BooleanField(default=True, verbose_name=_("Is Visible"))
    translations = models.JSONField(
        default=dict, blank=True, null=True, verbose_name=_("Translations")
    )

    @property
    def get_name_translated(self) -> str:
        # Built-in names are i18n keys resolved by the frontend, so they carry
        # no translations and fall through to `name`.
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("name") or self.name

    @property
    def get_description_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale_translations = translations.get(get_language(), {})
        return locale_translations.get("description") or self.description

    @cached_property
    def full_path(self):
        if self.parent is None:
            return self.name
        else:
            return f"{self.parent.full_path}/{self.name}"

    def ancestors_plus_self(self) -> set[Self]:
        """Returns a set containing the class itself and all its ancestors."""
        chain = {self}
        node = self.parent
        while node is not None and node not in chain:
            chain.add(node)
            node = node.parent
        return chain

    @classmethod
    def path_index(cls) -> dict[str, "AssetClass"]:
        """Lowercased canonical full paths -> instance, in a single query."""
        nodes = {node.id: node for node in cls.objects.all()}

        def canonical_path(node):
            parts = [node.name]
            seen = {node.id}
            current = node.parent_id
            while current is not None and current not in seen:
                seen.add(current)
                parent = nodes.get(current)
                if parent is None:
                    break
                parts.append(parent.name)
                current = parent.parent_id
            return "/".join(reversed(parts))

        return {canonical_path(node).lower(): node for node in nodes.values()}

    @staticmethod
    def _prune_hidden(nodes):
        """Drop hidden nodes, keeping those that still lead to a visible one."""
        kept = []
        for node in nodes:
            children = AssetClass._prune_hidden(node["children"])
            if node["is_visible"] or children:
                kept.append({**node, "children": children})
        return kept

    @classmethod
    def build_tree(cls, visible_only: bool = False):
        all_nodes = list(cls.objects.all())
        nodes_by_id = {
            node.id: {
                "id": str(node.id),
                "name": node.name,
                "translated_name": node.get_name_translated,
                "builtin": node.builtin,
                "is_visible": node.is_visible,
                "children": [],
            }
            for node in all_nodes
        }

        tree = []

        for node in all_nodes:
            node_dict = nodes_by_id[node.id]

            if node.parent_id is None:
                tree.append(node_dict)
            else:
                parent_dict = nodes_by_id.get(node.parent_id)
                if parent_dict:  # Check if parent exists
                    parent_dict["children"].append(node_dict)

        if visible_only:
            tree = cls._prune_hidden(tree)

        return tree

    @classmethod
    def create_hierarchy(cls, hierarchy_data, parent=None):
        created_nodes = []

        for item in hierarchy_data:
            asset_class, created = cls.objects.get_or_create(
                name=item["name"],
                parent=parent,
                defaults={
                    "description": item.get("description", ""),
                    "builtin": True,
                },
            )

            created_nodes.append(asset_class)

            if "children" in item and item["children"]:
                cls.create_hierarchy(item["children"], parent=asset_class)

        return created_nodes

    @classmethod
    def create_default_values(cls):
        cis_hierarchy = [
            {
                "name": "assetClassDevices",
                "description": "Assets that may exist in physical spaces, virtual infrastructure, or cloud-based environments",
                "children": [
                    {
                        "name": "assetClassEnterpriseAssets",
                        "description": "Assets with the potential to store or process data",
                        "children": [
                            {
                                "name": "assetClassEndUserDevices",
                                "description": "IT assets used among members of an enterprise",
                                "children": [
                                    {
                                        "name": "assetClassPortable",
                                        "description": "Transportable, end-user devices with wireless connectivity capability",
                                        "children": [
                                            {
                                                "name": "assetClassMobile",
                                                "description": "Small, enterprise-issued end-user devices with intrinsic wireless capability",
                                            }
                                        ],
                                    }
                                ],
                            },
                            {
                                "name": "assetClassServers",
                                "description": "Devices or systems that provide resources, data, services, or programs to other devices",
                            },
                            {
                                "name": "assetClassCloudInfrastructure",
                                "description": "Cloud Infrastructure and resources",
                            },
                            {
                                "name": "assetClassIotAndNonComputingDevices",
                                "description": "Devices embedded with sensors, software, and other technologies for connecting and exchanging data",
                            },
                            {
                                "name": "assetClassNetworkDevices",
                                "description": "Electronic devices required for communication and interaction between devices on a network",
                            },
                        ],
                    },
                    {
                        "name": "assetClassRemovableMedia",
                        "description": "Storage devices that can be removed from a computer while the system is running",
                    },
                ],
            },
            {
                "name": "assetClassSoftware",
                "description": "Sets of data and instructions used to direct a computer to complete a specific task",
                "children": [
                    {
                        "name": "assetClassApplications",
                        "description": "Programs running on top of an operating system",
                        "children": [
                            {
                                "name": "assetClassServices",
                                "description": "Specialized programs that perform well-defined critical tasks",
                            },
                            {
                                "name": "assetClassLibraries",
                                "description": "Shareable pre-compiled codebase used to develop software programs and applications",
                            },
                            {
                                "name": "assetClassAPIs",
                                "description": "Set of rules and interfaces for software components to interact with each other",
                            },
                            {
                                "name": "assetClassSaas",
                                "description": "Software as a Service",
                            },
                        ],
                    },
                    {
                        "name": "assetClassOperatingSystems",
                        "description": "Software that manages computer hardware and software resources",
                        "children": [
                            {
                                "name": "assetClassServices",
                                "description": "Specialized programs that perform well-defined critical tasks",
                            },
                            {
                                "name": "assetClassLibraries",
                                "description": "Shareable pre-compiled codebase used to develop software programs and applications",
                            },
                            {
                                "name": "assetClassAPIs",
                                "description": "Set of rules and interfaces for software components to interact with each other",
                            },
                        ],
                    },
                    {
                        "name": "assetClassFirmware",
                        "description": "Software stored within a device's non-volatile memory",
                    },
                ],
            },
            {
                "name": "assetClassData",
                "description": "Collection of facts that can be examined, considered, and used for decision-making",
                "children": [
                    {
                        "name": "assetClassSensitiveData",
                        "description": "Data that must be kept private, accurate, reliable, and available",
                    },
                    {
                        "name": "assetClassLogData",
                        "description": "Computer-generated data file that records events occurring within the enterprise",
                    },
                    {
                        "name": "assetClassPhysicalData",
                        "description": "Data stored in physical documents or on physical types of removable devices",
                    },
                ],
            },
            {
                "name": "assetClassUsers",
                "description": "Authorized individuals who access enterprise assets",
                "children": [
                    {
                        "name": "assetClassWorkforce",
                        "description": "Individuals employed or engaged by an organization with access to its information systems",
                    },
                    {
                        "name": "assetClassServiceProviders",
                        "description": "Entities that offer platforms, software, and services to other enterprises",
                    },
                    {
                        "name": "assetClassUserAccounts",
                        "description": "Identity with a set of credentials that defines a user on a computing system",
                    },
                    {
                        "name": "assetClassAdministratorAccounts",
                        "description": "Accounts for users requiring escalated privileges",
                    },
                    {
                        "name": "assetClassServiceAccounts",
                        "description": "Accounts created specifically to run applications, services, and automated tasks",
                    },
                ],
            },
            {
                "name": "assetClassNetwork",
                "description": "Group of interconnected devices that exchange data",
                "children": [
                    {
                        "name": "assetClassNetworkInfrastructure",
                        "description": "Collection of network resources that provide connectivity, management, and communication",
                    },
                    {
                        "name": "assetClassNetworkArchitecture",
                        "description": "How a network is designed, both physically and logically",
                    },
                ],
            },
            {
                "name": "assetClassDocumentation",
                "description": "Policies, processes, procedures, plans, and other written material",
                "children": [
                    {
                        "name": "assetClassPlans",
                        "description": "Implements policies and may include groups of policies, processes, and procedures",
                    },
                    {
                        "name": "assetClassPolicies",
                        "description": "Official governance statements that outline specific objectives of an information security program",
                    },
                    {
                        "name": "assetClassProcesses",
                        "description": "Set of general tasks and activities to achieve a series of security-related goals",
                    },
                    {
                        "name": "assetClassProcedures",
                        "description": "Ordered set of steps that must be followed to accomplish a specific task",
                    },
                ],
            },
        ]
        extra = [
            {
                "name": "assetClassBusinessProcess",
                "description": "Organized set of activities and related procedures by which an organization operates",
                "children": [
                    {
                        "name": "assetClassCoreOperations",
                        "description": "Primary processes that directly deliver value to customers",
                        "children": [
                            {
                                "name": "assetClassProductOrServiceDevelopment",
                                "description": "Processes for designing, creating, and improving products and services",
                            },
                            {
                                "name": "assetClassProductOrServiceDelivery",
                                "description": "Processes for manufacturing products or delivering services to customers",
                            },
                            {
                                "name": "assetClassSalesAndMarketing",
                                "description": "Processes for attracting customers and selling products/services",
                            },
                            {
                                "name": "assetClassCustomerService",
                                "description": "Processes for supporting customers after sales",
                            },
                            {
                                "name": "assetClassSupplyChainManagement",
                                "description": "Processes for managing the flow of goods, services, and information",
                            },
                        ],
                    },
                    {
                        "name": "assetClassManagementAndGovernance",
                        "description": "Processes that provide oversight, direction, and accountability",
                        "children": [
                            {
                                "name": "assetClassStrategicPlanning",
                                "description": "Processes for defining long-term objectives and allocation of resources",
                            },
                            {
                                "name": "assetClassFinancialManagement",
                                "description": "Processes for budgeting, accounting, and financial reporting",
                            },
                            {
                                "name": "assetClassRiskManagement",
                                "description": "Processes for identifying, assessing, and mitigating risks",
                            },
                            {
                                "name": "assetClassComplianceManagement",
                                "description": "Processes for ensuring adherence to laws, regulations, and policies",
                            },
                            {
                                "name": "assetClassPerformanceManagement",
                                "description": "Processes for monitoring and improving organizational performance",
                            },
                        ],
                    },
                    {
                        "name": "assetClassSupportFunctions",
                        "description": "Processes that enable and facilitate the core business operations",
                        "children": [
                            {
                                "name": "assetClassHumanResources",
                                "description": "Processes for recruiting, developing, and retaining personnel",
                            },
                            {
                                "name": "assetClassInformationTechnology",
                                "description": "Processes for managing IT infrastructure, applications, and services",
                            },
                            {
                                "name": "assetClassFacilitiesManagement",
                                "description": "Processes for maintaining physical infrastructure and workspaces",
                            },
                            {
                                "name": "assetClassProcurement",
                                "description": "Processes for acquiring goods and services from external suppliers",
                            },
                            {
                                "name": "assetClassLegalServices",
                                "description": "Processes for managing legal affairs and intellectual property",
                            },
                            {
                                "name": "assetClassAdministrativeServices",
                                "description": "Processes for general administrative support functions",
                            },
                        ],
                    },
                    {
                        "name": "assetClassExternalRelationships",
                        "description": "Processes for managing relationships outside the organization",
                        "children": [
                            {
                                "name": "assetClassVendorManagement",
                                "description": "Processes for managing relationships with suppliers and vendors",
                            },
                            {
                                "name": "assetClassPartnerManagement",
                                "description": "Processes for establishing and maintaining strategic partnerships",
                            },
                            {
                                "name": "assetClassGovernmentRelations",
                                "description": "Processes for interacting with government entities",
                            },
                            {
                                "name": "assetClassCommunityRelations",
                                "description": "Processes for engaging with local communities and society",
                            },
                            {
                                "name": "assetClassInvestorRelations",
                                "description": "Processes for managing relationships with investors and shareholders",
                            },
                        ],
                    },
                ],
            },
            {
                "name": "assetClassFacilities",
                "description": "Facilities",
                "children": [
                    {
                        "name": "assetClassPhysicalAccessPoint",
                    },
                    {
                        "name": "assetClassArchivesRoom",
                    },
                    {
                        "name": "assetClassPrimaryBuilding",
                    },
                    {
                        "name": "assetClassPhysicalSecuritySystem",
                    },
                    {"name": "assetClassSafetySystem"},
                    {"name": "assetClassExternalFacilities"},
                ],
            },
        ]

        AssetClass.create_hierarchy(cis_hierarchy)
        AssetClass.create_hierarchy(extra)

    def __str__(self):
        return self.get_name_translated

    class Meta:
        unique_together = ["name", "parent"]
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(parent__isnull=True),
                name="unique_name_for_root_items",
            )
        ]


class Evidence(AutoRefIdMixin, NameDescriptionMixin, FolderMixin, FilteringLabelMixin):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        MISSING = "missing", "Missing"
        IN_REVIEW = "in_review", "In review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    auto_ref_id_prefix = "EVD"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("Reference ID")
    )
    owner = models.ManyToManyField(
        "core.Actor",
        verbose_name="Owner",
        related_name="evidences",
        blank=True,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    expiry_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Expiry date"),
    )
    # Set on the builtin evidence of a document: created with the document and
    # written by the system only (see DocumentContainer.ensure_evidence).
    document = models.OneToOneField(
        "doc_management.DocumentContainer",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        editable=False,
        related_name="evidence",
        verbose_name=_("Document"),
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Evidence")
        verbose_name_plural = _("Evidences")

    @property
    def builtin(self) -> bool:
        """A document's evidence is builtin, so the protection of builtin objects
        applies: read-only apart from its links, and not deletable by hand."""
        return self.document_id is not None

    class Type(models.TextChoices):
        DOCUMENT = "document", "Document"
        COLLECTED = "collected", "Collected"

    @property
    def type(self) -> str:
        """Tells a document's evidence from a collected one. It does not depend
        on the reader's right to see the document, as the `document` link does."""
        return self.Type.DOCUMENT if self.builtin else self.Type.COLLECTED

    def get_scope(self):
        # A document's evidence carries the document's name, not one of its own:
        # it takes no part in the uniqueness of evidence names.
        return super().get_scope().filter(document__isnull=True)

    def clean(self) -> None:
        if self.document_id is not None:
            return
        super().clean()

    @property
    def last_revision(self):
        revs = self.revisions.all()
        return max(revs, key=lambda r: r.version) if revs else None

    def filename(self) -> str | None:
        return self.last_revision.filename() if self.last_revision else None

    def get_size(self):
        rev = self.last_revision
        if (
            not rev
            or not rev.attachment
            or not rev.attachment.storage.exists(rev.attachment.name)
        ):
            return None
        size = rev.attachment.size
        if size < 1024:
            return f"{size} B"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        else:
            return f"{size / 1024 / 1024:.1f} MB"

    @property
    def attachment_hash(self):
        rev = self.last_revision
        if not rev or not rev.attachment:
            return None
        return hashlib.sha256(rev.attachment.read()).hexdigest()


class EvidenceRevision(AbstractBaseModel, FolderMixin):
    evidence = models.ForeignKey(
        Evidence, on_delete=models.CASCADE, related_name="revisions"
    )
    task_node = models.ForeignKey(
        "TaskNode",
        on_delete=models.SET_NULL,
        related_name="evidence_revisions",
        blank=True,
        null=True,
        verbose_name=_("Task Node"),
    )
    version = models.IntegerField(
        default=1,
        verbose_name=_("version number"),
    )
    attachment = models.FileField(
        blank=True,
        null=True,
        max_length=500,
        verbose_name=_("Attachment"),
        validators=[validate_file_size, validate_file_name],
    )
    attachment_hash = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        db_index=True,
        verbose_name=_("Attachment SHA256 Hash"),
        help_text=_("SHA256 hash of the attachment file for integrity verification"),
    )
    original_filename = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Original file name"),
        help_text=_("The name the file was uploaded with"),
    )
    link = models.URLField(
        blank=True,
        null=True,
        max_length=2048,
        verbose_name=_("Link"),
    )
    observation = models.TextField(verbose_name="Observation", blank=True, null=True)
    # On a document's evidence: the published document revision this revision
    # stands for. Deleted with it, so the newest revision of a document's
    # evidence always stands for a revision that is published.
    document_revision = models.ForeignKey(
        "doc_management.DocumentRevision",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        editable=False,
        related_name="evidence_revisions",
        verbose_name=_("Document revision"),
    )

    class ReviewStatus(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")

    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_evidence_revisions",
        verbose_name=_("Uploaded by"),
    )
    review_status = models.CharField(
        max_length=20,
        choices=ReviewStatus.choices,
        default=ReviewStatus.PENDING,
        db_index=True,
        verbose_name=_("Review status"),
    )
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_evidence_revisions",
        verbose_name=_("Reviewed by"),
    )
    reviewed_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Reviewed at")
    )
    review_comment = models.TextField(blank=True, verbose_name=_("Review comment"))

    fields_to_check = ["evidence", "version"]

    # A revision without a file, a link or a published document revision carries
    # no evidence. A document revision is only ever pointed to once published.
    HAS_CONTENT = (
        (models.Q(attachment__isnull=False) & ~models.Q(attachment=""))
        | (models.Q(link__isnull=False) & ~models.Q(link=""))
        | models.Q(document_revision__isnull=False)
    )

    @property
    def has_content(self) -> bool:
        """HAS_CONTENT for a loaded revision."""
        return bool(self.attachment or self.link or self.document_revision_id)

    @property
    def builtin(self) -> bool:
        """The revisions of a document's evidence are builtin with it."""
        return self.evidence.document_id is not None

    @classmethod
    def current_with_content(cls):
        """Newest revision of each evidence, kept only if it has a file or link."""
        newest = (
            cls.objects.filter(evidence=OuterRef("evidence"))
            .order_by("-version")
            .values("pk")[:1]
        )
        return cls.objects.filter(pk=Subquery(newest)).filter(cls.HAS_CONTENT)

    @classmethod
    def evidence_ids_with_content(cls, evidence_ids) -> set:
        """Of `evidence_ids`, the evidence whose newest revision holds something.
        An evidence that holds nothing proves nothing, wherever proof is read."""
        return set(
            cls.current_with_content()
            .filter(evidence_id__in=evidence_ids)
            .values_list("evidence_id", flat=True)
        )

    class Meta:
        verbose_name = _("Evidence Revision")
        verbose_name_plural = _("Evidence Revisions")

    def __str__(self):
        return f"{self.evidence.name} v{self.version}"

    folder_from = "evidence"

    def record_review(self, user, decision: str, comment: str = "") -> None:
        """Record a reviewer's decision on this revision and mirror it on the evidence."""
        if decision not in (self.ReviewStatus.APPROVED, self.ReviewStatus.REJECTED):
            raise ValidationError({"decision": "invalid_decision"})
        if (
            self.uploaded_by_id
            and self.uploaded_by_id == user.id
            and GlobalSettings.objects.filter(
                name="general", value__evidence_four_eyes=True
            ).exists()
        ):
            raise ValidationError({"decision": "four_eyes_uploader_cannot_review"})
        self.review_status = decision
        self.reviewed_by = user
        self.reviewed_at = now()
        self.review_comment = comment.strip()
        self.save(
            update_fields=[
                "review_status",
                "reviewed_by",
                "reviewed_at",
                "review_comment",
                "updated_at",
            ]
        )
        if self.evidence.last_revision == self:
            self.evidence.status = decision
            self.evidence.save(update_fields=["status", "updated_at"])

    def undo_review(self, user) -> None:
        """Put a decision back in the queue; only the reviewer who made it can."""
        if (
            self.review_status == self.ReviewStatus.PENDING
            or self.reviewed_by_id != user.id
        ):
            raise ValidationError({"decision": "cannot_undo"})
        self.clear_review()
        if self.evidence.last_revision == self:
            self.evidence.status = Evidence.Status.IN_REVIEW
            self.evidence.save(update_fields=["status", "updated_at"])

    def clear_review(self) -> None:
        """Back to pending, without touching the evidence status."""
        self.review_status = self.ReviewStatus.PENDING
        self.reviewed_by = None
        self.reviewed_at = None
        self.review_comment = ""
        self.save(
            update_fields=[
                "review_status",
                "reviewed_by",
                "reviewed_at",
                "review_comment",
                "updated_at",
            ]
        )

    def reopen_evidence_review(self) -> None:
        """New, unreviewed content on the latest revision sends a decided evidence back to review.
        Called from upload paths only: imports and seeds create revisions without new content."""
        evidence = self.evidence
        if (
            evidence.status in (Evidence.Status.APPROVED, Evidence.Status.REJECTED)
            and evidence.last_revision == self
        ):
            evidence.status = Evidence.Status.IN_REVIEW
            evidence.save(update_fields=["status", "updated_at"])

    def save(self, *args, **kwargs):
        # A document's evidence is written by the publication only: one revision
        # per published document revision, never a file, a link or an edit.
        if self.evidence.document_id is not None and not (
            self._state.adding
            and self.document_revision_id
            and not self.attachment
            and not self.link
        ):
            raise ValidationError({"evidence": "documentEvidenceIsReadOnly"})

        # Set folder to match the evidence's folder
        if hasattr(self.evidence, "folder") and self.evidence.folder:
            self.folder = self.evidence.folder

        # A review covers the content it saw: new content on a reviewed revision voids it.
        content_changed = False
        if not self._state.adding:
            old = (
                EvidenceRevision.objects.filter(pk=self.pk)
                .values("attachment", "link")
                .first()
            )
            new_file = bool(self.attachment) and not self.attachment._committed
            content_changed = bool(old) and (
                new_file
                or (old["attachment"] or None) != (self.attachment.name or None)
                or (old["link"] or None) != (self.link or None)
            )
        review_voided = (
            content_changed and self.review_status != self.ReviewStatus.PENDING
        )
        if review_voided:
            self.review_status = self.ReviewStatus.PENDING
            self.reviewed_by = None
            self.reviewed_at = None
            self.review_comment = ""
            kwargs.pop("update_fields", None)

        # Compute attachment hash if attachment exists and has changed
        if self.attachment:
            # Uncommitted: not yet in storage, so `.name` is still the client's.
            if not self.attachment._committed and not self.original_filename:
                self.original_filename = os.path.basename(self.attachment.name or "")

            # Every write, not just capture: promotion sets it from external input.
            self.original_filename = sanitize_file_name(self.original_filename)

            # Check if this is a new attachment or if it has changed
            should_compute_hash = False

            # Uncommitted: a pending replacement, whatever it is named.
            if not self.attachment._committed:
                should_compute_hash = True
            elif self.pk:  # Existing record
                try:
                    old_instance = EvidenceRevision.objects.get(pk=self.pk)
                    # Check if attachment changed
                    if old_instance.attachment != self.attachment:
                        should_compute_hash = True
                except EvidenceRevision.DoesNotExist:
                    should_compute_hash = True
            else:  # New record
                should_compute_hash = True

            if should_compute_hash:
                try:
                    hash_obj = hashlib.sha256()
                    if not self.attachment._committed and hasattr(
                        self.attachment, "chunks"
                    ):
                        for chunk in self.attachment.chunks(chunk_size=1024 * 1024):
                            hash_obj.update(chunk)
                        self.attachment_hash = hash_obj.hexdigest()
                        if hasattr(self.attachment, "seek"):
                            self.attachment.seek(0)

                    elif default_storage.exists(self.attachment.name):
                        with default_storage.open(self.attachment.name, "rb") as f:
                            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                                hash_obj.update(chunk)
                        self.attachment_hash = hash_obj.hexdigest()
                except Exception as e:
                    logger.warning(
                        "Failed to compute attachment hash",
                        revision_id=self.pk,
                        error=e,
                    )
                    self.attachment_hash = None
        else:
            # No attachment, clear the hash
            self.attachment_hash = None

        super().save(*args, **kwargs)

        if review_voided:
            self.reopen_evidence_review()

    def filename(self) -> str | None:
        if not self.attachment:
            return None
        return self.original_filename or os.path.basename(self.attachment.name)

    def set_new_attachment(
        self, uploaded_file: UploadedFile | ContentFile
    ) -> str | None:
        """Set `self.attachment` to a new `uploaded_file` (and update `self.original_filename`
        accordingly), returning the superseded file's name for the caller to delete once
        saved: the old `FieldFile` is bound to this instance and nulls it on delete."""
        superseded_name = self.attachment.name
        self.attachment = uploaded_file
        original_filename = uploaded_file.name
        if original_filename:
            self.original_filename = original_filename
        return superseded_name

    def get_size(self):
        if not self.attachment or not self.attachment.storage.exists(
            self.attachment.name
        ):
            return None
        # get the attachment size with the correct unit
        size = self.attachment.size
        if size < 1024:
            return f"{size} B"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        else:
            return f"{size / 1024 / 1024:.1f} MB"


class Incident(AutoRefIdMixin, NameDescriptionMixin, FolderMixin, FilteringLabelMixin):
    class Status(models.TextChoices):
        NEW = "new", "New"
        ONGOING = "ongoing", "Ongoing"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
        DISMISSED = "dismissed", "Dismissed"

    class Severity(models.IntegerChoices):
        SEV1 = 1, "Critical"
        SEV2 = 2, "Major"
        SEV3 = 3, "Moderate"
        SEV4 = 4, "Minor"
        SEV5 = 5, "Low"
        UNDEFINED = 6, "unknown"

    class Detection(models.TextChoices):
        INTERNAL = "internally_detected", "Internal"
        EXTERNAL = "externally_detected", "External"

    class Answer(models.TextChoices):
        YES = "yes", "Yes"
        NO = "no", "No"
        UNCERTAIN = "uncertain", "Uncertain"

    auto_ref_id_prefix = "INC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
    )
    severity = models.PositiveSmallIntegerField(
        choices=Severity.choices,
        default=Severity.SEV3,
    )
    threats = models.ManyToManyField(
        Threat,
        related_name="incidents",
        verbose_name="Threats",
        blank=True,
    )
    owners = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name="Owner",
        related_name="incidents",
    )
    assets = models.ManyToManyField(
        Asset,
        related_name="incidents",
        verbose_name="Assets",
        blank=True,
    )
    vulnerabilities = models.ManyToManyField(
        "core.Vulnerability",
        related_name="incidents",
        verbose_name="Vulnerabilities",
        blank=True,
    )
    qualifications = models.ManyToManyField(
        Terminology,
        verbose_name="Qualifications",
        related_name="incidents_qualifications",
        limit_choices_to={
            "field_path": Terminology.FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        blank=True,
    )

    reported_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Reported at", default=now
    )
    detection = models.CharField(
        max_length=30,
        null=True,
        blank=True,
        choices=Detection.choices,
        default=Detection.INTERNAL,
    )

    link = models.CharField(
        null=True,
        blank=True,
        max_length=2048,
        verbose_name=_("Link"),
    )
    # note: made this syntax to avoid circular dependencies
    entities = models.ManyToManyField(
        "tprm.Entity",
        related_name="incidents",
        verbose_name="Entities",
        blank=True,
    )

    occurred_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Occurred at")
    )
    resolved_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Resolved at")
    )
    resolution = models.TextField(null=True, blank=True, verbose_name=_("Resolution"))
    is_bcp_activated = models.BooleanField(
        null=True, blank=True, verbose_name=_("BCP activated")
    )
    applied_controls = models.ManyToManyField(
        "core.AppliedControl",
        blank=True,
        verbose_name=_("Applied controls"),
        related_name="incidents",
    )
    task_templates = models.ManyToManyField(
        "core.TaskTemplate",
        blank=True,
        verbose_name=_("Task templates"),
        related_name="incidents",
    )
    root_cause = models.TextField(null=True, blank=True, verbose_name=_("Root cause"))
    # NIS2 art. 23: significant incidents go to the CSIRT/competent authority
    nis2_significant = models.BooleanField(
        null=True, blank=True, verbose_name=_("Significant incident (NIS2)")
    )
    nis2_early_warning_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("NIS2 early warning sent at")
    )
    nis2_notification_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("NIS2 incident notification sent at")
    )
    nis2_final_report_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("NIS2 final report sent at")
    )
    nis2_reference = models.CharField(
        max_length=255, blank=True, verbose_name=_("NIS2 notification reference")
    )
    # asked from the 24h early warning on (CCB form: Malicious_Intent, Cross_Border_Impact)
    nis2_malicious_intent = models.CharField(
        max_length=20,
        choices=Answer.choices,
        null=True,
        blank=True,
        verbose_name=_("Suspected malicious intent"),
    )
    nis2_cross_border_impact = models.CharField(
        max_length=20,
        choices=Answer.choices,
        null=True,
        blank=True,
        verbose_name=_("Cross-border impact"),
    )

    fields_to_check = ["ref_id"]

    class Meta:
        verbose_name = "Incident"
        verbose_name_plural = "Incidents"

    def nis2_deadlines(self) -> list[dict]:
        """NIS2 art. 23(4) stages, clocked from awareness (reported_at)."""
        aware = self.reported_at or self.created_at
        if not self.nis2_significant or not aware:
            return []
        notification_due = aware + timedelta(hours=72)
        stages = [
            ("early_warning", aware + timedelta(hours=24), self.nis2_early_warning_at),
            ("incident_notification", notification_due, self.nis2_notification_at),
            (
                "final_report",
                (self.nis2_notification_at or notification_due)
                + relativedelta(months=1),
                self.nis2_final_report_at,
            ),
        ]
        current = now()
        return [
            {
                "stage": stage,
                "due": due,
                "done_at": done,
                "overdue": done is None and current > due,
            }
            for stage, due, done in stages
        ]

    def nis2_next_stage(self) -> dict | None:
        """The stage to act on: an overdue 72h notification first (a missed early
        warning must not hide it, nor the upcoming final report), else the next
        stage ahead, else the last one still open."""
        pending = [s for s in self.nis2_deadlines() if s["done_at"] is None]
        for s in pending:
            if s["stage"] == "incident_notification" and s["overdue"]:
                return s
        upcoming = [s for s in pending if not s["overdue"]]
        if upcoming:
            return upcoming[0]
        return pending[-1] if pending else None

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Update folder metrics
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self.folder)


class TimelineEntry(AbstractBaseModel, FolderMixin):
    """
    Timeline entry objects describe the evolution of an incident
    """

    class EntryType(models.TextChoices):
        DETECTION = "detection", "Detection"
        MITIGATION = "mitigation", "Mitigation"
        OBSERVATION = "observation", "Observation"
        SEVERITY_CHANGED = "severity_changed", "Severity changed"
        STATUS_CHANGED = "status_changed", "Status changed"

        @classmethod
        def get_manual_entry_types(cls):
            return filter(
                lambda x: x[0] in ["detection", "mitigation", "observation"],
                cls.choices,
            )

    incident = models.ForeignKey(
        Incident,
        on_delete=models.CASCADE,
        related_name="timeline_entries",
        verbose_name=_("Incident"),
    )
    entry = models.CharField(max_length=200, verbose_name="Entry", unique=False)
    entry_type = models.CharField(
        max_length=20,
        choices=EntryType.choices,
        default=EntryType.OBSERVATION,
        verbose_name="Entry type",
    )
    timestamp = models.DateTimeField(
        verbose_name="Timestamp", unique=False, default=now
    )
    author = models.ForeignKey(
        "core.Actor",
        on_delete=models.SET_NULL,
        related_name="timeline_entries",
        verbose_name="Author",
        null=True,
        blank=True,
    )
    observation = models.TextField(verbose_name="Observation", blank=True, null=True)
    evidences = models.ManyToManyField(
        Evidence,
        related_name="timeline_entries",
        verbose_name="Evidence",
        blank=True,
    )

    def __str__(self):
        return f"{self.entry}"

    folder_from = "incident"

    def save(self, *args, **kwargs):
        if self.timestamp > now():
            raise ValidationError("Timestamp cannot be in the future.")
        self.folder = self.incident.folder
        super().save(*args, **kwargs)
        self.touch_incident()

    def delete(self, *args, **kwargs):
        incident = self.incident
        super().delete(*args, **kwargs)
        self.touch_incident(incident)

    def touch_incident(self, incident=None):
        incident = incident or self.incident
        Incident.objects.filter(pk=incident.pk).update(updated_at=now())


# Adding a parent is a one-line change here; the XOR constraint below is generated
# from it rather than hand-enumerated, which grows with the square of this list.
COMMENT_PARENT_FIELDS = (
    "requirement_assessment",
    "risk_scenario",
    "applied_control",
    "finding",
    "task_template",
)


class Comment(AbstractBaseModel, FolderMixin):
    PARENT_FIELDS = COMMENT_PARENT_FIELDS

    body = models.TextField(verbose_name=_("Body"))
    is_tainted = models.BooleanField(default=False, verbose_name=_("Edited"))
    is_active = models.BooleanField(default=True, verbose_name=_("Active"))

    author = models.ForeignKey(
        "iam.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="comments",
    )

    requirement_assessment = models.ForeignKey(
        "RequirementAssessment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    risk_scenario = models.ForeignKey(
        "RiskScenario",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    applied_control = models.ForeignKey(
        "AppliedControl",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    finding = models.ForeignKey(
        "Finding",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    task_template = models.ForeignKey(
        "TaskTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=reduce(
                    operator.or_,
                    (
                        Q(
                            **{
                                f"{field}__isnull": field != parent
                                for field in COMMENT_PARENT_FIELDS
                            }
                        )
                        for parent in COMMENT_PARENT_FIELDS
                    ),
                ),
                name="comment_exactly_one_parent",
            )
        ]

    @property
    def parent_object(self):
        for field in self.PARENT_FIELDS:
            parent = getattr(self, field, None)
            if parent is not None:
                return parent
        return None

    def save(self, *args, **kwargs):
        content_object = self.parent_object
        if content_object is None:
            raise ValidationError(
                _("Comment must be attached to exactly one parent object.")
            )

        if not self._state.adding and self.pk:
            try:
                old = Comment.objects.get(pk=self.pk)
                for field_name in self.PARENT_FIELDS:
                    if getattr(old, f"{field_name}_id") != getattr(
                        self, f"{field_name}_id"
                    ):
                        raise ValidationError(_("Comment parent cannot be changed."))
                if old.body != self.body:
                    self.is_tainted = True
            except Comment.DoesNotExist:
                pass
        self.folder = content_object.folder
        super().save(*args, **kwargs)

    def __str__(self):
        # No author: readers who cannot view them still get this string.
        return f"Comment on {self.created_at}"


class Commitment(AbstractBaseModel, FolderMixin):
    """One negotiation cycle over a promise to deliver by a date.

    Reopening closes the current row (`is_current`) and opens a new one, so promised
    dates are not overwritten.
    """

    class State(models.TextChoices):
        UNDEFINED = "--", _("Undefined")
        IN_NEGOTIATION = "in_negotiation", _("In negotiation")
        COMMITTED = "committed", _("Committed")
        DECLINED = "declined", _("Declined")
        FULFILLED = "fulfilled", _("Fulfilled")

    # A cycle is over once it reaches one of these: reopening starts a new row.
    CLOSING_STATES = (State.COMMITTED, State.DECLINED, State.FULFILLED)

    content_type = models.ForeignKey(
        "contenttypes.ContentType", on_delete=models.CASCADE
    )
    object_id = models.UUIDField()
    target = GenericForeignKey("content_type", "object_id")

    state = models.CharField(
        max_length=32,
        choices=State.choices,
        default=State.IN_NEGOTIATION,
        verbose_name=_("Commitment state"),
    )
    committed_eta = models.DateField(
        null=True,
        blank=True,
        help_text=_("The date promised, frozen when the commitment is made"),
        verbose_name=_("Committed date"),
    )
    committed_by = models.ForeignKey(
        "core.Actor",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="commitments",
        verbose_name=_("Committed by"),
    )
    committed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_("When the promise was made — not the date promised"),
        verbose_name=_("Committed at"),
    )
    notes = models.TextField(null=True, blank=True, verbose_name=_("Commitment notes"))
    is_current = models.BooleanField(default=True, verbose_name=_("Is current"))

    fields_to_check = []

    class Meta:
        permissions = [
            (
                "transition_commitment",
                "Can take a commitment step",
            )
        ]
        verbose_name = _("Commitment")
        verbose_name_plural = _("Commitments")
        ordering = ["created_at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id"],
                condition=models.Q(is_current=True),
                name="unique_current_commitment_per_object",
            )
        ]

    def __str__(self) -> str:
        return f"{self.get_state_display()} commitment on {self.target}"

    def save(self, *args, **kwargs):
        # Denormalized for IAM scoping: a commitment is only ever as visible as the
        # object it is about.
        if self.target is not None and self.folder_id != self.target.folder_id:
            self.folder_id = self.target.folder_id
            if "update_fields" in kwargs and kwargs["update_fields"] is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"folder"}
        super().save(*args, **kwargs)

    @property
    def is_breached(self) -> bool:
        """The promised date passed without delivery. Derived, never stored."""
        return bool(
            self.committed_eta
            and self.state != self.State.FULFILLED
            and self.committed_eta < date.today()
        )


class CommitmentMixin(models.Model):
    """Lets a model carry commitments; adds no columns, they live in `Commitment`."""

    # Subclasses point these at their own date / accountable-actor fields.
    COMMITMENT_DATE_FIELD = "eta"
    COMMITMENT_ACTOR_FIELD = "owner"

    commitments = GenericRelation(
        Commitment,
        content_type_field="content_type",
        object_id_field="object_id",
    )

    class Meta:
        abstract = True

    def refresh_from_db(self, *args, **kwargs):
        # `refresh_from_db` leaves cached_property values in __dict__, so without this
        # a reloaded object would still answer from the promises it saw before.
        super().refresh_from_db(*args, **kwargs)
        self.__dict__.pop("commitment_entries", None)

    @cached_property
    def commitment_entries(self) -> list:
        """Every cycle, cached: `commitments.all()` would be a query per access unprefetched."""
        return list(self.commitments.all())

    @property
    def commitment(self):
        """The live negotiation cycle, if any."""
        for entry in self.commitment_entries:
            if entry.is_current:
                return entry
        return None

    @property
    def commitment_history(self):
        """Closed cycles, oldest first — the sequence of promises made and reopened."""
        return [entry for entry in self.commitment_entries if not entry.is_current]

    @property
    def commitment_state(self) -> str:
        current = self.commitment
        return current.state if current else Commitment.State.UNDEFINED

    @property
    def committed_eta(self):
        current = self.commitment
        return current.committed_eta if current else None

    @property
    def committed_by(self):
        current = self.commitment
        return current.committed_by if current else None

    @property
    def commitment_notes(self):
        current = self.commitment
        return current.notes if current else None

    @property
    def commitment_reopen_count(self) -> int:
        """A cycle per row, so the count of closed ones is the number of reopenings."""
        return len(self.commitment_history)

    @property
    def commitment_date(self):
        return getattr(self, self.COMMITMENT_DATE_FIELD, None)

    @property
    def commitment_has_slipped(self) -> bool:
        """The current date is later than the one promised."""
        promised = self.committed_eta
        current = self.commitment_date
        return bool(promised and current and current > promised)

    @property
    def commitment_is_breached(self) -> bool:
        current = self.commitment
        return bool(current and current.is_breached)


def _get_default_applied_control_cost():
    return {
        "amortization_period": 1,
        "build": {"fixed_cost": 0, "people_days": 0},
        "run": {"fixed_cost": 0, "people_days": 0},
    }


class AppliedControl(
    AutoRefIdMixin,
    IntegrationSyncableMixin,
    NameDescriptionMixin,
    FolderMixin,
    FilteringLabelMixin,
    CustomFieldsMixin,
    CommitmentMixin,
):
    INTEGRATION_MODEL_KEY = "applied_control"
    # Remote objects are created only for the provider selected on creation
    # (see AppliedControlViewSet.perform_create).
    INTEGRATION_SYNC_ON_CREATE = False

    class Status(models.TextChoices):
        TO_DO = "to_do", _("To do")
        IN_PROGRESS = "in_progress", _("In progress")
        ON_HOLD = "on_hold", _("On hold")
        ACTIVE = "active", _("Active")
        DEGRADED = "degraded", _("Degraded")
        DEPRECATED = "deprecated", _("Deprecated")
        UNDEFINED = "--", _("Undefined")

    PRIORITY = [
        (1, _("P1")),
        (2, _("P2")),
        (3, _("P3")),
        (4, _("P4")),
    ]

    priority = models.PositiveSmallIntegerField(
        choices=PRIORITY,
        null=True,
        blank=True,
        verbose_name=_("Priority"),
    )

    CATEGORY = ReferenceControl.CATEGORY
    CSF_FUNCTION = ReferenceControl.CSF_FUNCTION

    EFFORT = [
        ("XS", "Extra Small"),
        ("S", "Small"),
        ("M", "Medium"),
        ("L", "Large"),
        ("XL", "Extra Large"),
    ]

    IMPACT = [(1, "Very Low"), (2, "Low"), (3, "Medium"), (4, "High"), (5, "Very High")]
    MAP_EFFORT = {None: -1, "XS": 1, "S": 2, "M": 3, "L": 4, "XL": 5}
    QUADRANT_PRIORITY = {
        "quick_win": 1,
        "major_project": 2,
        "fill_in": 3,
        "questionable": 4,
    }
    DONE_STATUSES = (Status.ACTIVE, Status.DEPRECATED)

    @classmethod
    def get_quadrant(cls, impact: int | None, effort: str | None) -> str | None:
        """Impact x effort quadrant; None when either estimate is missing."""
        effort_value = cls.MAP_EFFORT.get(effort, -1)
        if not impact or effort_value < 1:
            return None
        if impact >= 3:
            return "quick_win" if effort_value <= 2 else "major_project"
        return "questionable" if effort_value >= 4 else "fill_in"

    INTEGRATION_SYNCABLE_FIELDS: Final[set[str]] = {
        "name",
        "description",
        "status",
        "priority",
        "eta",
        "start_date",
        "effort",
        "observation",
    }

    reference_control = models.ForeignKey(
        ReferenceControl,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name=_("Reference Control"),
    )
    auto_ref_id_prefix = "AC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        verbose_name=_("Evidences"),
        related_name="applied_controls",
    )
    # The document that is the text of this policy: one per policy, and one
    # document can be the text of several policies. Written with
    # `follow_document`, so that the text counts as the policy's evidence.
    document = models.ForeignKey(
        "doc_management.DocumentContainer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="text_of",
        verbose_name=_("Document"),
    )
    metric_instances = models.ManyToManyField(
        "metrology.MetricInstance",
        blank=True,
        verbose_name=_("Metric instances"),
        related_name="applied_controls",
    )

    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name=_("Assets"),
        related_name="applied_controls",
    )

    category = models.CharField(
        max_length=20,
        choices=CATEGORY,
        null=True,
        blank=True,
        verbose_name=_("Category"),
    )
    csf_function = models.CharField(
        max_length=20,
        choices=CSF_FUNCTION,
        null=True,
        blank=True,
        verbose_name=_("CSF Function"),
    )
    status = models.CharField(  # Should this field be nullable since there is a default value ?
        max_length=20,
        choices=Status.choices,
        default=Status.UNDEFINED,
        blank=True,
        verbose_name=_("Status"),
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="applied_controls",
    )
    start_date = models.DateField(
        blank=True,
        null=True,
        help_text=_("Start date (useful for timeline)"),
        verbose_name=_("Start date"),
    )
    eta = models.DateField(
        blank=True,
        null=True,
        help_text=_("Estimated Time of Arrival"),
        verbose_name=_("ETA"),
    )
    expiry_date = models.DateField(
        blank=True,
        null=True,
        help_text=_("Date after which the applied control is no longer valid"),
        verbose_name=_("Expiry date"),
    )
    link = models.CharField(
        null=True,
        blank=True,
        max_length=2048,
        help_text=_("External url for action follow-up (eg. Jira ticket)"),
        verbose_name=_("Link"),
    )
    effort = models.CharField(
        null=True,
        blank=True,
        max_length=2,
        choices=EFFORT,
        help_text=_("Relative effort of the measure (using T-Shirt sizing)"),
        verbose_name=_("Effort"),
    )

    control_impact = models.SmallIntegerField(
        verbose_name="Impact", choices=IMPACT, null=True, blank=True
    )

    cost = models.JSONField(
        null=True,
        blank=True,
        default=_get_default_applied_control_cost,
        help_text=_("Detailed cost structure including build and run costs"),
        verbose_name=_("Cost"),
        validators=[
            JSONSchemaInstanceValidator(
                {
                    "type": "object",
                    "properties": {
                        "currency": {"type": "string"},
                        "amortization_period": {
                            "type": "number",
                            "minimum": 1,
                            "maximum": 50,
                            "default": 1,
                        },
                        "build": {
                            "type": "object",
                            "properties": {
                                "fixed_cost": {"type": "number", "minimum": 0},
                                "people_days": {"type": "number", "minimum": 0},
                            },
                            "additionalProperties": False,
                        },
                        "run": {
                            "type": "object",
                            "properties": {
                                "fixed_cost": {"type": "number", "minimum": 0},
                                "people_days": {"type": "number", "minimum": 0},
                            },
                            "additionalProperties": False,
                        },
                    },
                    "additionalProperties": False,
                }
            )
        ],
    )
    progress_field = models.IntegerField(
        default=0,
        verbose_name=_("Progress Field"),
        validators=[
            MinValueValidator(0, message="Progress cannot be less than 0"),
            MaxValueValidator(100, message="Progress cannot be more than 100"),
        ],
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="applied_controls",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    objectives = models.ManyToManyField(
        "OrganisationObjective",
        blank=True,
        verbose_name=_("Objectives"),
        related_name="applied_controls",
    )

    fields_to_check = ["ref_id", "name"]

    class Meta:
        verbose_name = _("Applied control")
        verbose_name_plural = _("Applied controls")

    def save(self, *args, **kwargs):
        # Track what changed (vs the persisted row) for outbound sync.
        changed_fields = self._capture_sync_changed_fields()

        if self.reference_control and self.category is None:
            self.category = self.reference_control.category
        if self.reference_control and self.csf_function is None:
            self.csf_function = self.reference_control.csf_function
        if self.status == "active":
            self.progress_field = 100
        if isinstance(self.cost, dict) and not self.cost.get("currency"):
            self.cost["currency"] = get_global_currency()

        # Save first. _state.adding, not `pk is None`: the UUID pk is defaulted
        # at instantiation, so pk is never None even for unsaved rows.
        is_new = self._state.adding
        skip_sync = kwargs.pop("skip_sync", False)
        super(AppliedControl, self).save(*args, **kwargs)

        # Then trigger sync (async, non-blocking)
        if not skip_sync:
            logger.info(
                "Triggering sync for AppliedControl", applied_control_id=self.pk
            )
            self._trigger_sync(is_new=is_new, changed_fields=changed_fields)

        # Update folder metrics
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self.folder)

    @property
    def risk_scenarios(self):
        return self.risk_scenarios.all()

    @property
    def risk_assessments(self):
        return {scenario.risk_assessment for scenario in self.risk_scenarios}

    @property
    def perimeters(self):
        return {risk_assessment.perimeter for risk_assessment in self.risk_assessments}

    def __str__(self):
        return self.name

    @property
    def is_assigned(self):
        return self.owner.exists()

    @property
    def mid(self):
        return f"M.{self.scoped_id(scope=AppliedControl.objects.filter(folder=self.folder))}"

    @property
    def csv_value(self):
        return f"[{self.status}] {self.name}" if self.status else self.name

    @property
    def annual_cost(self):
        """Returns the annualized cost as a numeric value"""
        return self.compute_annual_cost()

    def compute_annual_cost(self, daily_rate=None):
        """Annualized cost. Pass daily_rate to skip the per-control GlobalSettings lookup."""
        # Legacy rows can hold a non-dict cost (a string from an old import).
        if not isinstance(self.cost, dict):
            return 0

        build_cost = self.cost.get("build", {})
        run_cost = self.cost.get("run", {})
        amortization_period = self.cost.get("amortization_period", 1)

        # Get daily rate from global settings unless provided by the caller
        if daily_rate is None:
            daily_rate = GlobalSettings.get_daily_rate()

        # Calculate annual cost
        annual_cost = 0

        # Amortized build costs
        build_fixed = build_cost.get("fixed_cost", 0)
        build_people = build_cost.get("people_days", 0)
        if build_fixed > 0:
            annual_cost += build_fixed / amortization_period
        if build_people > 0:
            annual_cost += (build_people * daily_rate) / amortization_period

        # Annual run costs
        run_fixed = run_cost.get("fixed_cost", 0)
        run_people = run_cost.get("people_days", 0)
        if run_fixed > 0:
            annual_cost += run_fixed
        if run_people > 0:
            annual_cost += run_people * daily_rate

        return annual_cost

    @staticmethod
    def _stringify_cost(cost, currency: str) -> str:
        return _fmt_currency(cost, currency)

    @property
    def display_cost(self) -> str:
        """Returns a human-readable cost display string"""
        # A row imported before the field became a JSON object holds a string.
        if not isinstance(self.cost, dict):
            return ""

        currency = self.cost.get("currency", "")
        string_parts: list[str] = []

        for cost_type in ["build", "run"]:
            if not isinstance(cost_data := self.cost.get(cost_type), dict):
                continue

            fixed_cost = cost_data.get("fixed_cost", 0)
            people_days = cost_data.get("people_days", 0)
            if not fixed_cost and not people_days:
                continue

            cost_parts: list[str] = []
            if fixed_cost:
                cost_parts.append(self._stringify_cost(fixed_cost, currency))
            if people_days:
                cost_parts.append(f"{people_days} people days")

            cost_string = ", ".join(cost_parts)
            string_parts.append(f"{cost_type.capitalize()}: {cost_string}")

        return " | ".join(string_parts)

    def get_ranking_score(self):
        value = 0
        for risk_scenario in self.risk_scenarios.all():
            current = risk_scenario.current_level
            residual = risk_scenario.residual_level
            if current >= 0 and residual >= 0:
                value += (1 + current - residual) * (current + 1)
        return abs(round(value / self.MAP_EFFORT[self.effort], 4)) if self.effort else 0

    @property
    def get_html_url(self):
        url = reverse("appliedcontrol-detail", args=(self.id,))
        return format_html(
            '<a class="" href="{}"> <b>[MT-eta]</b> {}: {} </a>',
            url,
            self.folder.name,
            self.name,
        )

    def get_linked_requirements_count(self):
        return RequirementNode.objects.filter(
            requirementassessment__applied_controls=self
        ).count()

    @property
    def links_count(self):
        reqs = 0  # compliance requirements
        scenarios = 0  # risk scenarios
        sh_actions = 0  # stakeholder tprm actions
        reqs = RequirementNode.objects.filter(
            requirementassessment__applied_controls=self
        ).count()
        scenarios = RiskScenario.objects.filter(applied_controls=self).count()

        return reqs + scenarios + sh_actions

    def has_evidences(self):
        return self.evidences.exists()

    @property
    def control_documents(self):
        """The documents attached to this control: a view of its evidence, kept
        for the API field that carried the former link."""
        return apps.get_model("doc_management", "DocumentContainer").objects.filter(
            evidence__applied_controls=self
        )

    def follow_document(self, former_document_id) -> None:
        """Called once `document` is written, with the value it replaces. The
        text of a policy counts as its evidence: the evidence of the new text is
        attached, that of the former one detached."""
        if former_document_id == self.document_id:
            return
        if former_document_id:
            self.evidences.remove(
                *Evidence.objects.filter(document_id=former_document_id)
            )
        if self.document_id:
            self.document.attach_to([self])

    def eta_missed(self):
        return (
            self.eta < date.today() and self.status != "active" if self.eta else False
        )

    @classmethod
    def eta_missed_q(cls):
        """Q filter for queryset-level ETA missed logic."""
        return Q(eta__lt=date.today()) & ~Q(status="active")

    @property
    def days_until_eta(self):
        if not self.eta:
            return None
        days_remaining = (self.eta - date.today()).days

        return max(-1, days_remaining)


class OrganisationIssue(
    AutoRefIdMixin,
    NameDescriptionMixin,
    FolderMixin,
):
    class Category(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        POLITICAL = "political", "Political"
        ECONOMIC = "economic", "Economic"
        SOCIAL = "social", "Social"
        TECHNOLOGY = "technology", "Technology"
        LEGAL = (
            "legal",
            "Legal",
        )
        ENVIRONMENTAL = "environmental", "Environmental"
        ORGANISATION_STRUCTURE = "organisationStructure", "Organisation Structure"
        HUMAN_RESOURCES = "humanResources", "Human resources"
        INTERNAL_PROCESSES = "internalProcesses", "Internal processes"
        FINANCIAL_CAPACITY = "financialCapacity", "Financial capacity"
        COMPANY_CULTURE = "companyCulture", "Company culture / communication"

    class Origin(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        INTERNAL = "internal", "Internal"
        EXTERNAL = "external", "External"

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        ACTIVE = "active", _("Active")
        INACTIVE = "inactive", _("Inactive")

    auto_ref_id_prefix = "ISS"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    category = models.CharField(
        verbose_name=_("Category"),
        choices=Category.choices,
        max_length=32,
        default=Category.UNDEFINED,
        blank=True,
    )
    origin = models.CharField(
        verbose_name=_("Origin"),
        choices=Origin.choices,
        max_length=32,
        default=Origin.UNDEFINED,
        blank=True,
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name="asset",
    )
    start_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Start date"),
    )
    expiration_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Expiration date"),
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Issue")
        verbose_name_plural = _("Issues")


class OrganisationObjective(
    AutoRefIdMixin,
    NameDescriptionMixin,
    FolderMixin,
):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_PROGRESS = "in_progress", "In progress"
        ACHIEVED = "achieved", "Achieved"
        DEGRADED = "degraded", "Degraded"
        DEPRECATED = "deprecated", "Deprecated"

    class Health(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        ON_TRACK = "on_track", "On track"
        AT_RISK = "at_risk", "At risk"
        OFF_TRACK = "off_track", "Off track"

    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    issues = models.ManyToManyField(
        OrganisationIssue,
        blank=True,
        verbose_name="issues",
        related_name="objectives",
    )
    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name="asset",
        related_name="organisation_objectives",
    )
    tasks = models.ManyToManyField(
        "TaskTemplate",
        blank=True,
        verbose_name="Issue",
        related_name="objectives",
    )

    assigned_to = models.ManyToManyField(
        "core.Actor",
        verbose_name="Assigned to",
        related_name="assigned_organisation_objectives",
        blank=True,
    )
    auto_ref_id_prefix = "OBJ"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )
    health = models.CharField(
        max_length=100,
        choices=Health.choices,
        default=Health.UNDEFINED,
        verbose_name=_("Health"),
    )
    is_active = models.BooleanField(default=True, verbose_name=_("Is active"))
    start_date = models.DateField(blank=True, null=True, verbose_name=_("Start date"))
    eta = models.DateField(blank=True, null=True, verbose_name=_("ETA"))
    due_date = models.DateField(null=True, blank=True, verbose_name=_("Due date"))
    closing_date = models.DateField(
        blank=True, null=True, verbose_name=_("Closing date")
    )
    metrics = models.ManyToManyField(
        "metrology.MetricInstance",
        verbose_name="Tracking metrics",
        blank=True,
        related_name="organisation_objectives",
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Objective")
        verbose_name_plural = _("Objectives")


class PolicyManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(category="policy")

    def create(self, *args, **kwargs):
        kwargs["category"] = "policy"  # Ensure category is always "policy"
        return super().create(*args, **kwargs)


class Policy(AppliedControl):
    class Meta:
        proxy = True
        verbose_name = _("Policy")
        verbose_name_plural = _("Policies")

    objects = PolicyManager()  # Use the custom manager

    def save(self, *args, **kwargs):
        self.category = "policy"
        super(Policy, self).save(*args, **kwargs)


class Vulnerability(
    AutoRefIdMixin,
    NameDescriptionMixin,
    ETADueDateMixin,
    FolderMixin,
    FilteringLabelMixin,
):
    class Status(models.TextChoices):
        UNDEFINED = "--", _("Undefined")
        POTENTIAL = "potential", _("Potential")
        EXPLOITABLE = "exploitable", _("Exploitable")
        MITIGATED = "mitigated", _("Mitigated")
        FIXED = "fixed", _("Fixed")
        NOTEXPLOITABLE = "not_exploitable", _("Not exploitable")
        UNAFFECTED = "unaffected", _("Unaffected")

    # Statuses that close a vulnerability: no SLA clock, and reaching one fills in
    # an empty remediation date.
    RESOLVED_STATUSES = frozenset(
        {Status.MITIGATED, Status.FIXED, Status.NOTEXPLOITABLE, Status.UNAFFECTED}
    )

    auto_ref_id_prefix = "VUL"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.UNDEFINED,
        verbose_name=_("Status"),
    )
    severity = models.SmallIntegerField(
        verbose_name="Severity", choices=Severity.choices, default=Severity.UNDEFINED
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="vulnerabilities",
    )
    applied_controls = models.ManyToManyField(
        AppliedControl,
        blank=True,
        verbose_name=_("Applied controls"),
        related_name="vulnerabilities",
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        verbose_name=_("Evidences"),
        related_name="vulnerabilities",
    )
    assets = models.ManyToManyField(
        Asset,
        blank=True,
        verbose_name=_("Assets"),
        related_name="vulnerabilities",
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="vulnerabilities",
    )
    security_advisories = models.ManyToManyField(
        "sec_intel.SecurityAdvisory",
        blank=True,
        verbose_name=_("Security advisories"),
        related_name="vulnerabilities",
    )
    cwes = models.ManyToManyField(
        "sec_intel.CWE",
        blank=True,
        verbose_name=_("CWEs"),
        related_name="vulnerabilities",
    )
    detected_at = models.DateField(
        null=True, blank=True, verbose_name=_("Detection date")
    )
    published_date = models.DateField(
        null=True, blank=True, verbose_name=_("Publication date")
    )
    remediated_at = models.DateField(
        null=True, blank=True, verbose_name=_("Remediation date")
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    fields_to_check = ["ref_id", "name"]

    def save(self, *args, **kwargs):
        from datetime import date

        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)

        is_new = self._state.adding
        severity_changed = False
        was_resolved = False
        if not is_new:
            old = (
                Vulnerability.objects.filter(pk=self.pk)
                .values("severity", "status")
                .first()
            )
            if old and old["severity"] != self.severity:
                severity_changed = True
            was_resolved = bool(old) and old["status"] in self.RESOLVED_STATUSES
        # The remediation date is the user's: when the status becomes resolved
        # without one, it is today; it is never cleared, reopening included.
        if (
            self.status in self.RESOLVED_STATUSES
            and not was_resolved
            and not self.remediated_at
        ):
            self.remediated_at = date.today()
            if update_fields is not None:
                update_fields.add("remediated_at")
        sla_policy = (
            self.get_active_sla_policy() if is_new or severity_changed else None
        )
        # Default detected_at to today on creation, when an SLA applies
        if is_new and not self.detected_at and sla_policy is not None:
            self.detected_at = date.today()
            if update_fields is not None:
                update_fields.add("detected_at")
        # Auto-apply SLA only when due_date is empty. Explicit user values
        # (from the wizard or manual input) are preserved; the bulk
        # refresh-due-dates action is the sole path that overrides them.
        if (is_new or severity_changed) and not self.due_date:
            self._apply_sla_policy(sla_policy)
            if update_fields is not None:
                update_fields.add("due_date")
        if update_fields is not None:
            kwargs["update_fields"] = list(update_fields)
        super().save(*args, **kwargs)

    @staticmethod
    def get_active_sla_policy():
        """The vulnerability SLA policy, or None when no SLA applies: the
        vulnerability_sla feature flag is off, or no policy is configured."""
        from global_settings.models import GlobalSettings
        from global_settings.utils import ff_is_enabled

        if not ff_is_enabled("vulnerability_sla"):
            return None
        sla_settings = GlobalSettings.objects.filter(name="vulnerability-sla").first()
        sla_policy = sla_settings.value if sla_settings is not None else None
        if not isinstance(sla_policy, dict) or not sla_policy:
            return None
        return sla_policy

    def _apply_sla_policy(self, sla_policy):
        from datetime import date, timedelta

        if sla_policy is None:
            return
        sla_anchor = sla_policy.get("sla_anchor", "detected_at")
        severity_label = self.get_severity_display()
        days = sla_policy.get(severity_label)
        if days is not None:
            if sla_anchor == "published_date" and self.published_date:
                anchor = self.published_date
            else:
                anchor = self.detected_at or date.today()
            self.due_date = anchor + timedelta(days=int(days))

    # SLA states, most urgent first; the order ranks the SLA column.
    SLA_STATES = ("overdue", "today", "caution", "on track", "excepted", "resolved")
    SLA_STATE_COLORS = {
        "overdue": "#f87171",
        "today": "#f97316",
        "caution": "#fbbf24",
        "on track": "#93c5fd",
        "excepted": "#c4b5fd",
        "resolved": "#86efac",
    }

    @classmethod
    def sla_state_annotations(cls, today=None) -> dict:
        """The SLA state as query expressions, so lists show, filter and sort it from
        one definition: sla_state (a name of SLA_STATES, or None without a due date),
        sla_rank (its position in SLA_STATES) and sla_until (when the exception that
        makes it "excepted" ends; None when open-ended)."""
        from datetime import timedelta

        today = today or date.today()
        # An approved exception that hasn't expired takes it off the clock.
        active_exceptions = SecurityException.objects.filter(
            vulnerabilities=OuterRef("pk"),
            status=SecurityException.Status.APPROVED,
        ).filter(Q(expiration_date__isnull=True) | Q(expiration_date__gte=today))

        # Caution: less than half of the severity's SLA window left. In whole days,
        # remaining < days / 2 means a due date before today + ceil(days / 2).
        caution = None
        sla_policy = cls.get_active_sla_policy() or {}
        for severity, label in Severity.choices:
            try:
                days = int(sla_policy.get(label, 0)) or None
            except TypeError, ValueError:
                days = None
            if days:
                late = Q(
                    severity=severity,
                    due_date__lt=today + timedelta(days=math.ceil(days / 2)),
                )
                caution = late if caution is None else caution | late

        conditions = [
            (Q(status__in=cls.RESOLVED_STATUSES), "resolved"),
            (Exists(active_exceptions), "excepted"),
            (Q(due_date__isnull=True), None),
            (Q(due_date__lt=today), "overdue"),
            (Q(due_date=today), "today"),
        ]
        if caution is not None:
            conditions.append((caution, "caution"))

        def case(value_of, default, output_field):
            return models.Case(
                *(
                    models.When(condition, then=Value(value_of(state)))
                    for condition, state in conditions
                ),
                default=Value(default),
                output_field=output_field,
            )

        return {
            "sla_state": case(lambda s: s, "on track", models.CharField()),
            "sla_rank": case(
                lambda s: None if s is None else cls.SLA_STATES.index(s),
                cls.SLA_STATES.index("on track"),
                models.IntegerField(),
            ),
            "sla_until": models.Case(
                models.When(
                    Exists(active_exceptions.filter(expiration_date__isnull=True)),
                    then=Value(None),
                ),
                default=Subquery(
                    active_exceptions.order_by("-expiration_date").values(
                        "expiration_date"
                    )[:1]
                ),
                output_field=models.DateField(),
            ),
        }

    @classmethod
    def overdue_q(cls):
        """Q filter for the "overdue" SLA state on querysets without the
        annotations: due date passed, neither resolved nor excepted."""
        return Q(
            pk__in=cls.objects.alias(**cls.sla_state_annotations())
            .filter(sla_state="overdue")
            .values("pk")
        )


# historical data
class HistoricalMetric(models.Model):
    date = models.DateField(verbose_name=_("Date"), db_index=True)
    data = models.JSONField(verbose_name=_("Historical Data"))
    model = models.TextField(verbose_name=_("Model"), db_index=True)
    object_id = models.UUIDField(verbose_name=_("Object ID"), db_index=True)
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("Updated at"))

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    class Meta:
        unique_together = ("model", "object_id", "date")
        indexes = [
            models.Index(fields=["model", "object_id", "date"]),
            models.Index(fields=["date", "model"]),
        ]

    @classmethod
    def update_daily_metric(cls, model, object_id, data):
        """
        Upsert method to update or create a daily metric. Should be generic enough for other metrics.
        """
        return cls.objects.update_or_create(
            model=model,
            object_id=object_id,
            date=now().date(),
            defaults={"data": data},
        )


########################### Secondary objects #########################


class Assessment(NameDescriptionMixin, ETADueDateMixin, FolderMixin):
    class Status(models.TextChoices):
        PLANNED = "planned", _("Planned")
        IN_PROGRESS = "in_progress", _("In progress")
        IN_REVIEW = "in_review", _("In review")
        DONE = "done", _("Done")
        DEPRECATED = "deprecated", _("Deprecated")

    perimeter = models.ForeignKey(
        Perimeter,
        on_delete=models.SET_NULL,
        verbose_name=_("Perimeter"),
        null=True,
        blank=True,
    )
    version = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text=_("Version of the compliance assessment (eg. 1.0, 2.0, etc.)"),
        verbose_name=_("Version"),
        default="1.0",
    )
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.PLANNED,
        verbose_name=_("Status"),
        blank=True,
        null=True,
    )
    reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Reviewers"),
        related_name="%(class)s_reviewers",
    )
    authors = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Authors"),
        related_name="%(class)s_authors",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))

    is_locked = models.BooleanField(
        default=False,
        null=True,
        verbose_name=_("Is locked"),
    )
    fields_to_check = ["name", "version"]

    class Meta:
        abstract = True

    def resolve_auto_ref_id_parent(self) -> None:
        """An assessment left on the root folder lands in its perimeter's domain."""
        if self.perimeter and (
            not self.folder or self.folder == Folder.get_root_folder()
        ):
            self.folder = self.perimeter.folder

    def save(self, *args, **kwargs) -> None:
        self.resolve_auto_ref_id_parent()
        return super().save(*args, **kwargs)


class RiskAssessment(AutoRefIdMixin, Assessment, FilteringLabelMixin):
    risk_matrix = models.ForeignKey(
        RiskMatrix,
        on_delete=models.PROTECT,
        help_text=_("WARNING! After choosing it, you will not be able to change it"),
        verbose_name=_("Risk matrix"),
    )
    risk_tolerance = models.SmallIntegerField(
        default=-1, verbose_name=_("Risk tolerance")
    )
    auto_ref_id_prefix = "RA"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    ebios_rm_study = models.ForeignKey(
        "ebios_rm.EbiosRMStudy",
        verbose_name=_("EBIOS RM study"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="risk_assessments",
    )
    auto_sync = models.BooleanField(
        default=False,
        verbose_name=_("Automatic sync to actions"),
    )

    class Meta:
        verbose_name = _("Risk assessment")
        verbose_name_plural = _("Risk assessments")

    def upsert_daily_metrics(self):
        per_treatment = self.get_per_treatment()

        total = RiskScenario.objects.filter(risk_assessment=self).count()
        data = {
            "scenarios": {
                "total": total,
                "per_treatment": per_treatment,
            },
        }

        HistoricalMetric.update_daily_metric(
            model=self.__class__.__name__, object_id=self.id, data=data
        )

        # Also update BuiltinMetricSample
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self)

    def __str__(self) -> str:
        return f"{self.name} - {self.version}"

    def get_per_treatment(self) -> dict:
        output = dict()
        for treatment in RiskScenario.TREATMENT_OPTIONS:
            output[treatment[0]] = (
                RiskScenario.objects.filter(risk_assessment=self)
                .filter(treatment=treatment[0])
                .count()
            )
        return output

    def sync_to_applied_controls(self, reset_residual=False, dry_run: bool = False):
        scenarios: list[RiskScenario] = list(self.risk_scenarios.all())
        changed_scenarios = list()
        for scenario in scenarios:
            cur = scenario.sync_to_applied_controls(
                reset_residual=reset_residual, dry_run=dry_run
            )
            if len(cur) > 0:
                changed_scenarios.append(scenario)
        return changed_scenarios

    def save(self, *args, **kwargs) -> None:
        old_matrix_id = None
        if self.pk:
            old_matrix_id = (
                RiskAssessment.objects.filter(pk=self.pk)
                .values_list("risk_matrix_id", flat=True)
                .first()
            )

            matrix_changed = (
                old_matrix_id is not None and old_matrix_id != self.risk_matrix_id
            )

            with transaction.atomic():
                super().save(*args, **kwargs)

                if matrix_changed:
                    probabilities = list(range(len(self.risk_matrix.probability or [])))
                    impacts = list(range(len(self.risk_matrix.impact or [])))

                    min_prob, max_prob = min(probabilities), max(probabilities)
                    min_impact, max_impact = min(impacts), max(impacts)

                    fields = [
                        ("current_proba", min_prob, max_prob),
                        ("current_impact", min_impact, max_impact),
                        ("residual_proba", min_prob, max_prob),
                        ("residual_impact", min_impact, max_impact),
                        ("inherent_proba", min_prob, max_prob),
                        ("inherent_impact", min_impact, max_impact),
                    ]

                    for scenario in self.risk_scenarios.all():
                        for field_name, min_val, max_val in fields:
                            value = getattr(scenario, field_name)
                            if value < 0:  # keep “not rated”
                                continue
                            setattr(
                                scenario, field_name, max(min_val, min(value, max_val))
                            )
                        scenario.save()

        self.upsert_daily_metrics()

    @property
    def path_display(self) -> str:
        if self.perimeter:
            return (
                f"{self.perimeter.folder}/{self.perimeter}/{self.name} - {self.version}"
            )
        else:
            return f"{self.folder}/{self.name} - {self.version}"

    def get_scenario_count(self) -> int:
        count = RiskScenario.objects.filter(risk_assessment=self.id).count()
        scenario_count = count
        return scenario_count

    @classmethod
    def get_status_choices(cls) -> list[tuple[str, str]]:
        """Returns the status choices with an additional empty choice at the end for null status"""
        choices = list(RiskAssessment.Status.choices)
        choices.append(("--", "--"))
        return choices

    def quality_check(self) -> dict:
        errors_lst = list()
        warnings_lst = list()
        info_lst = list()
        # --- check on the risk risk_assessment:
        _object = _issue_object(self, "status")
        if self.status == Assessment.Status.IN_PROGRESS:
            info_lst.append(
                {
                    "msg": _("{}: Risk assessment is still in progress").format(
                        str(self)
                    ),
                    "msgid": "riskAssessmentInProgress",
                    "obj_type": "risk_assessment",
                    "object": _object,
                }
            )
        if not self.authors.all():
            info_lst.append(
                {
                    "msg": _("{}: No author assigned to this risk assessment").format(
                        str(self)
                    ),
                    "msgid": "riskAssessmentNoAuthor",
                    "obj_type": "risk_assessment",
                    "object": _object,
                }
            )
        if not self.risk_scenarios.all():
            warnings_lst.append(
                {
                    "msg": _(
                        "{}: RiskAssessment is empty. No risk scenario declared yet"
                    ).format(self),
                    "msgid": "riskAssessmentEmpty",
                    "obj_type": "risk_assessment",
                    "object": _object,
                }
            )
        # ---

        # --- checks on the risk scenarios
        # TODO: Refactor this
        scenarios = _serialize_for_quality_check(
            self.risk_scenarios.all().order_by("created_at")
        )
        for ri in scenarios:
            ri_object = _issue_object(ri, "ref_id", "treatment")
            if ri["current_level"] < 0:
                warnings_lst.append(
                    {
                        "msg": _("{} current risk level has not been assessed").format(
                            ri["name"]
                        ),
                        "msgid": "riskScenarioNoCurrentLevel",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_level"] < 0 and ri["current_level"] >= 0:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk level has not been assessed. If no additional measures are applied, it should be at the same level as the current risk"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioNoResidualLevel",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_level"] > ri["current_level"]:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk level is higher than the current one"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioResidualHigherThanCurrent",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_proba"] > ri["current_proba"]:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk probability is higher than the current one"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioResidualProbaHigherThanCurrent",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )
            if ri["residual_impact"] > ri["current_impact"]:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} residual risk impact is higher than the current one"
                        ).format(ri["name"]),
                        "msgid": "riskScenarioResidualImpactHigherThanCurrent",
                        "link": f"risk-scenarios/{ri['id']}",
                        "obj_type": "riskscenario",
                        "object": ri_object,
                    }
                )

            if (
                ri["residual_level"] < ri["current_level"]
                or ri["residual_proba"] < ri["current_proba"]
                or ri["residual_impact"] < ri["current_impact"]
            ):
                if (
                    len(ri.get("applied_controls", {})) == 0
                    and ri["residual_level"] >= 0
                ):
                    errors_lst.append(
                        {
                            "msg": _(
                                "{}: residual risk level has been lowered without any specific measure"
                            ).format(ri["name"]),
                            "msgid": "riskScenarioResidualLoweredWithoutMeasures",
                            "link": f"risk-scenarios/{ri['id']}",
                            "obj_type": "riskscenario",
                            "object": ri_object,
                        }
                    )

            if ri["treatment"] == "accepted":
                if not ri.get("riskacceptance_set", {}).get("exists", lambda: False)():
                    warnings_lst.append(
                        {
                            "msg": _(
                                "{} risk accepted but no risk acceptance attached"
                            ).format(ri),
                            "msgid": "riskScenarioAcceptedNoAcceptance",
                            "link": f"risk-scenarios/{ri['id']}",
                            "obj_type": "riskscenario",
                            "object": ri_object,
                        }
                    )

        # --- checks on existing_applied_controls (controls marked as existing but not active)
        # Create a mapping of scenario ID to scenario object with prefetched controls
        scenario_objects = {
            str(s.id): s
            for s in self.risk_scenarios.prefetch_related(
                "existing_applied_controls", "applied_controls"
            ).all()
        }

        for ri in scenarios:
            scenario_obj = scenario_objects.get(ri["id"])
            if not scenario_obj:
                continue
            existing_controls_set = set(scenario_obj.existing_applied_controls.all())
            applied_controls_set = set(scenario_obj.applied_controls.all())

            # Check for controls appearing in both lists
            duplicate_controls = existing_controls_set & applied_controls_set
            for duplicate_control in duplicate_controls:
                errors_lst.append(
                    {
                        "msg": _(
                            "{} appears in both existing and additional controls"
                        ).format(duplicate_control.name),
                        "msgid": "controlInBothLists",
                        "link": f"applied-controls/{duplicate_control.id}",
                        "obj_type": "appliedcontrol",
                        "object": _issue_object(
                            duplicate_control, "status", "eta", "priority"
                        ),
                    }
                )

            # Check for existing controls that are not active
            for existing_control in scenario_obj.existing_applied_controls.all():
                if existing_control.status != "active":
                    errors_lst.append(
                        {
                            "msg": _(
                                "{} is marked as an existing control but its status is not active"
                            ).format(existing_control.name),
                            "msgid": "existingControlNotActive",
                            "link": f"applied-controls/{existing_control.id}",
                            "obj_type": "appliedcontrol",
                            "object": _issue_object(
                                existing_control, "status", "eta", "priority"
                            ),
                        }
                    )

        # --- checks on the applied controls
        measures = _serialize_for_quality_check(
            AppliedControl.objects.filter(
                models.Q(risk_scenarios__risk_assessment=self)
                | models.Q(risk_scenarios_e__risk_assessment=self)
            )
            .distinct()
            .order_by("created_at")
        )
        planned_ids = {
            str(pk)
            for pk in AppliedControl.objects.filter(
                risk_scenarios__risk_assessment=self
            ).values_list("id", flat=True)
        }

        for mtg in measures:
            mtg_object = _issue_object(mtg, "status", "eta", "priority")
            if mtg["status"] == "active" and not mtg["evidences"]:
                warnings_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control is active but has no evidence attached"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlActiveNoEvidence",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

            if mtg["id"] not in planned_ids:
                continue

            if not mtg["eta"] and not mtg["status"] == "active":
                warnings_lst.append(
                    {
                        "msg": _("{} does not have an ETA").format(mtg["name"]),
                        "msgid": "appliedControlNoETA",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )
            elif mtg["eta"] and not mtg["status"] == "active":
                if date.today() > datetime.strptime(mtg["eta"], "%Y-%m-%d").date():
                    errors_lst.append(
                        {
                            "msg": _(
                                "{} ETA is in the past now. Consider updating its status or the date"
                            ).format(mtg["name"]),
                            "msgid": "appliedControlETAInPast",
                            "link": f"applied-controls/{mtg['id']}",
                            "obj_type": "appliedcontrol",
                            "object": mtg_object,
                        }
                    )

            if not mtg["effort"]:
                warnings_lst.append(
                    {
                        "msg": _(
                            "{} does not have an estimated effort. This will help you for prioritization"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlNoEffort",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

            if not mtg["cost"]:
                warnings_lst.append(
                    {
                        "msg": _(
                            "{} does not have an estimated cost. This will help you for prioritization"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlNoCost",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

            if not mtg["link"]:
                info_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control does not have an external link attached. This will help you for follow-up"
                        ).format(mtg["name"]),
                        "msgid": "appliedControlNoLink",
                        "link": f"applied-controls/{mtg['id']}",
                        "obj_type": "appliedcontrol",
                        "object": mtg_object,
                    }
                )

        # --- checks on the risk acceptances
        acceptances = _serialize_for_quality_check(
            RiskAcceptance.objects.filter(risk_scenarios__risk_assessment=self)
            .distinct()
            .order_by("created_at")
        )
        for ra in acceptances:
            ra_object = _issue_object(ra, "state", "expiry_date")
            if not ra["expiry_date"]:
                warnings_lst.append(
                    {
                        "msg": _("{}: Acceptance has no expiry date").format(
                            ra["name"]
                        ),
                        "msgid": "riskAcceptanceNoExpiryDate",
                        "link": f"risk-acceptances/{ra['id']}",
                        "obj_type": "riskacceptance",
                        "object": ra_object,
                    }
                )
                continue
            if date.today() > datetime.strptime(ra["expiry_date"], "%Y-%m-%d").date():
                errors_lst.append(
                    {
                        "msg": _(
                            "{}: Acceptance has expired. Consider updating the status or the date"
                        ).format(ra["name"]),
                        "msgid": "riskAcceptanceExpired",
                        "link": f"risk-acceptances/{ra['id']}",
                        "obj_type": "riskacceptance",
                        "object": ra_object,
                    }
                )

        findings = {
            "errors": errors_lst,
            "warnings": warnings_lst,
            "info": info_lst,
            "count": sum([len(errors_lst), len(warnings_lst), len(info_lst)]),
        }
        return findings

    # NOTE: if your save() method throws an exception, you might want to override the clean() method to prevent
    # 500 errors when the form submitted. See https://docs.djangoproject.com/en/dev/ref/models/instances/#django.db.models.Model.clean


def risk_scoring(probability, impact, risk_matrix: RiskMatrix) -> int:
    fields = risk_matrix.json_definition
    risk_index = fields["grid"][probability][impact]
    return risk_index


class RiskScenario(
    AutoRefIdMixin, NameDescriptionMixin, FilteringLabelMixin, FolderMixin
):
    TREATMENT_OPTIONS = [
        ("open", _("Open")),
        ("mitigate", _("Mitigate")),
        ("accept", _("Accept")),
        ("avoid", _("Avoid")),
        ("transfer", _("Transfer")),
        ("cancelled", _("Cancelled")),
    ]

    DEFAULT_SOK_OPTIONS = {
        -1: {
            "name": _("--"),
            "description": _(
                "The strength of the knowledge supporting the assessment is undefined"
            ),
        },
        0: {
            "name": _("Low"),
            "description": _(
                "The strength of the knowledge supporting the assessment is low"
            ),
            "symbol": "◇",
        },
        1: {
            "name": _("Medium"),
            "description": _(
                "The strength of the knowledge supporting the assessment is medium"
            ),
            "symbol": "⬙",
        },
        2: {
            "name": _("High"),
            "description": _(
                "The strength of the knowledge supporting the assessment is high"
            ),
            "symbol": "◆",
        },
    }

    risk_assessment = models.ForeignKey(
        RiskAssessment,
        on_delete=models.CASCADE,
        verbose_name=_("RiskAssessment"),
        related_name="risk_scenarios",
    )
    operational_scenario = models.ForeignKey(
        "ebios_rm.OperationalScenario",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Operational scenario"),
        related_name="risk_scenarios",
        help_text=_("EBIOS RM operational scenario that generated this risk scenario"),
    )
    assets = models.ManyToManyField(
        Asset,
        verbose_name=_("Assets"),
        blank=True,
        help_text=_("Assets impacted by the risk scenario"),
        related_name="risk_scenarios",
    )
    vulnerabilities = models.ManyToManyField(
        Vulnerability,
        verbose_name=_("Vulnerabilities"),
        blank=True,
        help_text=_("Vulnerabities exploited by the risk scenario"),
        related_name="risk_scenarios",
    )
    incidents = models.ManyToManyField(
        Incident,
        verbose_name=_("Incidents"),
        blank=True,
        help_text=_("Incidents that materialized this risk scenario"),
        related_name="risk_scenarios",
    )
    applied_controls = models.ManyToManyField(
        AppliedControl,
        verbose_name=_("Applied controls"),
        blank=True,
        related_name="risk_scenarios",
    )
    threats = models.ManyToManyField(
        Threat,
        verbose_name=_("Threats"),
        blank=True,
        related_name="risk_scenarios",
    )
    # DEPRECATED field existing_controls - remove when dummy data are cleaned up and we're resilient to dropping the field on all import capabilities
    existing_controls = models.TextField(
        max_length=2000,
        help_text=_(
            "The existing controls to manage this risk. Edit the risk scenario to add extra applied controls."
        ),
        blank=True,
        verbose_name=_("Existing controls"),
    )
    risk_origin = models.ForeignKey(
        Terminology,
        on_delete=models.PROTECT,
        verbose_name=_("Risk origin"),
        related_name="risk_scenario_risk_origins",
        limit_choices_to={
            "field_path": Terminology.FieldPath.ROTO_RISK_ORIGIN,
            "is_visible": True,
        },
        null=True,
        blank=True,
    )
    antecedent_scenarios = models.ManyToManyField(
        "self",
        symmetrical=False,
        verbose_name=_("Antecedent scenarios"),
        blank=True,
        help_text=_("Risk scenarios that precede this scenario"),
        related_name="consequent_scenarios",
    )
    existing_applied_controls = models.ManyToManyField(
        AppliedControl,
        verbose_name=_("Existing Applied controls"),
        blank=True,
        related_name="risk_scenarios_e",
    )

    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="risk_scenarios",
    )
    # inherent
    inherent_proba = models.SmallIntegerField(
        default=-1, verbose_name=_("inherent probability")
    )
    inherent_impact = models.SmallIntegerField(
        default=-1, verbose_name=_("inherent impact")
    )
    inherent_level = models.SmallIntegerField(
        default=-1,
        verbose_name=_("inherent level"),
        help_text=_(
            "The risk level if no measures are applied. Automatically updated on Save, based on the chosen risk matrix"
        ),
    )

    # current
    current_proba = models.SmallIntegerField(
        default=-1, verbose_name=_("Current probability")
    )
    current_impact = models.SmallIntegerField(
        default=-1, verbose_name=_("Current impact")
    )
    current_level = models.SmallIntegerField(
        default=-1,
        verbose_name=_("Current level"),
        help_text=_(
            "The risk level given the current measures. Automatically updated on Save, based on the chosen risk matrix"
        ),
    )

    # residual
    residual_proba = models.SmallIntegerField(
        default=-1, verbose_name=_("Residual probability")
    )
    residual_impact = models.SmallIntegerField(
        default=-1, verbose_name=_("Residual impact")
    )
    residual_level = models.SmallIntegerField(
        default=-1,
        verbose_name=_("Residual level"),
        help_text=_(
            "The risk level when all the extra measures are done. Automatically updated on Save, based on the chosen risk matrix"
        ),
    )

    target_treatment_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Target treatment date"),
    )
    treatment = models.CharField(
        max_length=20,
        choices=TREATMENT_OPTIONS,
        default="open",
        verbose_name=_("Treatment status"),
    )

    auto_ref_id_prefix = "R"
    auto_ref_id_parent = "risk_assessment"

    def next_ref_id(self, prefix: str) -> str:
        return self.get_default_ref_id(self.risk_assessment, prefix)

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )

    qualifications = models.ManyToManyField(
        Terminology,
        verbose_name="Qualifications",
        related_name="risk_scenarios_qualifications",
        limit_choices_to={
            "field_path": Terminology.FieldPath.QUALIFICATIONS,
            "is_visible": True,
        },
        blank=True,
    )

    strength_of_knowledge = models.IntegerField(
        default=-1,
        verbose_name=_("Strength of Knowledge"),
        help_text=_("The strength of the knowledge supporting the assessment"),
    )
    justification = models.CharField(
        max_length=2000, blank=True, null=True, verbose_name=_("Justification")
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="risk_scenarios",
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Risk scenario")
        verbose_name_plural = _("Risk scenarios")

    # def get_rating_options(self, field: str) -> list[tuple]:
    #     risk_matrix = self.risk_assessment.risk_matrix.parse_json()
    #     return [(k, v) for k, v in risk_matrix.fields[field].items()]

    def get_folder_full_path(self, *, include_root: bool = False) -> list[Folder]:
        return self.risk_assessment.get_folder_full_path(include_root=include_root)

    @property
    def is_locked(self) -> bool:
        return self.risk_assessment.is_locked

    @classmethod
    def get_default_ref_id(
        cls, risk_assessment: RiskAssessment, prefix: str | None = None
    ):
        """return associated risk assessment id"""
        prefix = prefix or cls.current_auto_ref_id_prefix()
        scenarios_ref_ids = list(
            cls.objects.filter(risk_assessment=risk_assessment).values_list(
                "ref_id", flat=True
            )
        )
        nb_scenarios = len(scenarios_ref_ids) + 1
        candidates = [f"{prefix}.{i:02d}" for i in range(1, nb_scenarios + 1)]
        return next(
            x
            for x in candidates
            if x.lower() not in {r.lower() for r in scenarios_ref_ids if r}
        )

    def parent_perimeter(self):
        return self.risk_assessment.perimeter

    parent_perimeter.short_description = _("Perimeter")

    def get_matrix(self):
        return self.risk_assessment.risk_matrix.parse_json_translated()

    @property
    def within_tolerance(self) -> Literal["YES", "NO", "--"]:
        tolerance = self.risk_assessment.risk_tolerance
        if tolerance >= 0:
            if self.current_level <= tolerance:
                return "YES"
            else:
                return "NO"
        return "--"

    def _get_risk_data(self, value: int, data_key: str):
        """
        A generic helper method to retrieve and format risk-related data.

        Args:
            value (int): The risk level, impact, or probability value.
            data_key (str): The key to access in the risk matrix ('risk', 'impact', or 'probability').
        """
        # Handle the "not rated" case
        if value < 0:
            not_rated_response = {
                "abbreviation": "--",
                "name": "--",
                "description": "not rated",
                "value": -1,
            }
            # Add hexcolor only for the main risk level
            if data_key == "risk":
                not_rated_response["hexcolor"] = "#A9A9A9"
            return not_rated_response

        # Handle the rated case
        risk_matrix = self.get_matrix()
        data = {
            **risk_matrix[data_key][value],
            "value": value,
        }

        # Apply translations only for the main risk level
        if data_key == "risk":
            update_translations_in_object(data)

        return data

    # --- Inherent Methods ---
    def get_inherent_risk(self):
        return self._get_risk_data(self.inherent_level, "risk")

    def get_inherent_impact(self):
        return self._get_risk_data(self.inherent_impact, "impact")

    def get_inherent_proba(self):
        return self._get_risk_data(self.inherent_proba, "probability")

    # --- Current Methods ---
    def get_current_risk(self):
        return self._get_risk_data(self.current_level, "risk")

    def get_current_impact(self):
        return self._get_risk_data(self.current_impact, "impact")

    def get_current_proba(self):
        return self._get_risk_data(self.current_proba, "probability")

    # --- Residual Methods ---
    def get_residual_risk(self):
        return self._get_risk_data(self.residual_level, "risk")

    def get_residual_impact(self):
        return self._get_risk_data(self.residual_impact, "impact")

    def get_residual_proba(self):
        return self._get_risk_data(self.residual_proba, "probability")

    def get_strength_of_knowledge(self):
        if self.strength_of_knowledge < 0:
            return self.DEFAULT_SOK_OPTIONS[-1]
        return self.DEFAULT_SOK_OPTIONS[self.strength_of_knowledge]

    def ancestors_plus_self(self):
        """
        Returns a set containing the scenario itself and all its ancestors (antecedents, transitively).
        """
        from collections import deque

        all_links = self.__class__.antecedent_scenarios.through.objects.values_list(
            "from_riskscenario_id", "to_riskscenario_id"
        )
        child_to_parents_map = {}
        for child_id, parent_id in all_links:
            if child_id not in child_to_parents_map:
                child_to_parents_map[child_id] = set()
            child_to_parents_map[child_id].add(parent_id)

        ancestor_ids = {self.pk}
        queue = deque([self.pk])
        while queue:
            current_id = queue.popleft()
            parent_ids = child_to_parents_map.get(current_id, set())
            for parent_id in parent_ids:
                if parent_id not in ancestor_ids:
                    ancestor_ids.add(parent_id)
                    queue.append(parent_id)

        return self.__class__.objects.filter(id__in=ancestor_ids)

    def sync_to_applied_controls(self, reset_residual=False, dry_run=True):
        """
        If all extra controls are active, move them to existing controls and reset the residual assessment.

        Params:
            dry_run (bool): if True, do not actually perform the operation, just return the list of controls that would be moved.
        """
        extra_controls = list(self.applied_controls.all())
        if not extra_controls:
            return []
        if not all(
            [ac.status == AppliedControl.Status.ACTIVE for ac in extra_controls]
        ):
            return []
        if not dry_run:
            with transaction.atomic():
                self.current_impact = self.residual_impact
                self.current_proba = self.residual_proba
                self.existing_applied_controls.add(*extra_controls)
                self.applied_controls.clear()
                if reset_residual:
                    self.residual_impact = -1
                    self.residual_proba = -1
                self.save()
        return extra_controls

    def __str__(self):
        return f"{self.folder}/{self.risk_assessment}/{self.name}"

    def delete(self, *args, **kwargs):
        risk_assessment_id = self.risk_assessment.id
        result = super(RiskScenario, self).delete(*args, **kwargs)
        # Update parent risk assessment's updated_at timestamp (bypass save to avoid recursion)
        RiskAssessment.objects.filter(id=risk_assessment_id).update(
            updated_at=timezone.now()
        )
        return result

    folder_from = "risk_assessment"

    def save(self, *args, **kwargs):
        self.folder = self.risk_assessment.folder

        if self.inherent_proba >= 0 and self.inherent_impact >= 0:
            self.inherent_level = risk_scoring(
                self.inherent_proba,
                self.inherent_impact,
                self.risk_assessment.risk_matrix,
            )
        else:
            self.inherent_level = -1
        if self.current_proba >= 0 and self.current_impact >= 0:
            self.current_level = risk_scoring(
                self.current_proba,
                self.current_impact,
                self.risk_assessment.risk_matrix,
            )
        else:
            self.current_level = -1
        if self.residual_proba >= 0 and self.residual_impact >= 0:
            self.residual_level = risk_scoring(
                self.residual_proba,
                self.residual_impact,
                self.risk_assessment.risk_matrix,
            )
        else:
            self.residual_level = -1
        super(RiskScenario, self).save(*args, **kwargs)
        # Update parent risk assessment's updated_at timestamp (bypass save to avoid recursion)
        RiskAssessment.objects.filter(id=self.risk_assessment.id).update(
            updated_at=timezone.now()
        )
        self.risk_assessment.upsert_daily_metrics()


class Campaign(NameDescriptionMixin, ETADueDateMixin, FolderMixin):
    # name description and due date are inherited
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        IN_PROGRESS = "in_progress", _("In progress")
        IN_REVIEW = "in_review", _("In review")
        DONE = "done", _("Done")
        DEPRECATED = "deprecated", _("Deprecated")

    class Kind(models.TextChoices):
        INTERNAL = "internal", _("Internal")
        THIRD_PARTY = "third_party", _("Third-party")

    kind = models.CharField(
        max_length=20,
        choices=Kind.choices,
        default=Kind.INTERNAL,
        verbose_name=_("Kind"),
    )
    frameworks = models.ManyToManyField(Framework, related_name="campaigns")
    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
        blank=True,
        null=True,
    )
    selected_implementation_groups = models.JSONField(
        blank=True, null=True, verbose_name=_("Selected implementation groups")
    )
    start_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Start date"),
    )
    perimeters = models.ManyToManyField(Perimeter, related_name="campaigns", blank=True)
    entities = models.ManyToManyField(
        "tprm.Entity",
        related_name="campaigns",
        blank=True,
        verbose_name=_("Third parties"),
    )

    class Meta:
        verbose_name = "Campaign"
        verbose_name_plural = "Campaigns"

    def metrics(self):
        if not ComplianceAssessment.objects.filter(campaign=self).exists():
            return {"avg_progress": 0, "days_remaining": "--"}
        avg_progress = statistics.mean(
            [ca.progress for ca in ComplianceAssessment.objects.filter(campaign=self)]
        )
        days_remaining = "--"
        if self.due_date:
            today = date.today()
            days_remaining = (self.due_date - today).days
        data = {"avg_progress": avg_progress, "days_remaining": days_remaining}
        return data


# Range is frozen per id: rewording lives in the frontend catalog, a new range needs a new id.
SCORE_SCALE_PRESETS = {
    "0-100": (0, 100),
    "0-5": (0, 5),
    "1-5": (1, 5),
    "1-4": (1, 4),
    "0-3": (0, 3),
}
MAX_LABELLED_LEVELS = 11


def normalize_score_scale(preset, min_score, max_score, levels, default_range=None):
    """Validate a score scale and return (preset, min_score, max_score).

    A preset forces its range; min/max of None means "use the default".
    """
    if preset:
        if preset not in SCORE_SCALE_PRESETS:
            raise ValidationError(
                {"score_scale_preset": "scoreScaleErrorUnknownPreset"}
            )
        for field, given, value in zip(
            ("min_score", "max_score"),
            (min_score, max_score),
            SCORE_SCALE_PRESETS[preset],
        ):
            if given is not None and given != value:
                raise ValidationError({field: "scoreScaleErrorPresetRange"})
        min_score, max_score = SCORE_SCALE_PRESETS[preset]
    if (min_score is None) != (max_score is None):
        raise ValidationError({"max_score": "scoreScaleErrorMinMaxTogether"})
    if min_score is not None:
        if not all(
            isinstance(v, int) and not isinstance(v, bool)
            for v in (min_score, max_score)
        ):
            raise ValidationError({"max_score": "scoreScaleErrorIntegers"})
        if min_score >= max_score:
            raise ValidationError({"max_score": "scoreScaleRangeError"})
    score_range = (min_score, max_score) if min_score is not None else default_range
    if isinstance(levels, dict):
        levels = levels.get("scale")
    if levels is not None and not isinstance(levels, list):
        raise ValidationError({"scores_definition": "scoreScaleErrorInvalid"})
    if levels and score_range:
        for level in levels:
            score = level.get("score") if isinstance(level, dict) else None
            if (
                not isinstance(score, int)
                or isinstance(score, bool)
                or not score_range[0] <= score <= score_range[1]
            ):
                raise ValidationError(
                    {"scores_definition": "scoreScaleErrorLevelOutOfRange"}
                )
    return preset or None, min_score, max_score


def rescale_score(value, old_range, new_range, integer=True):
    """Map a score proportionally from one range to another, clamped to the new one.

    Exact arithmetic, halves rounded up: round() is half-to-even, which would
    send 10/30/50/70/90 on 0-100 to 0/2/2/4/4 on 0-5 instead of 1/2/3/4/5.
    """
    (old_min, old_max), (new_min, new_max) = old_range, new_range
    if old_max == old_min:
        result = min(max(Fraction(value), Fraction(new_min)), Fraction(new_max))
    else:
        ratio = (Fraction(value) - old_min) / (old_max - old_min)
        ratio = min(max(ratio, Fraction(0)), Fraction(1))
        result = new_min + ratio * (new_max - new_min)
    if integer:
        return math.floor(result + Fraction(1, 2))
    exact = Decimal(result.numerator) / Decimal(result.denominator)
    return float(exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class ComplianceAssessment(AutoRefIdMixin, Assessment, FilteringLabelMixin):
    class CalculationMethod(models.TextChoices):
        AVG = "average", "Average"
        SUM = "sum", "Sum"
        AVG_OF_AVG = "average_of_averages", "Average of averages"

    framework = models.ForeignKey(
        Framework, on_delete=models.CASCADE, verbose_name=_("Framework")
    )
    selected_implementation_groups = models.JSONField(
        blank=True, null=True, verbose_name=_("Selected implementation groups")
    )
    auto_ref_id_prefix = "AUD"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )
    # score system is suggested by the framework, but can be changed at the start of the assessment
    min_score = models.IntegerField(null=True, verbose_name=_("Minimum score"))
    max_score = models.IntegerField(null=True, verbose_name=_("Maximum score"))
    scores_definition = models.JSONField(
        blank=True, null=True, verbose_name=_("Score definition")
    )
    # One of SCORE_SCALE_PRESETS (validated in normalize_score_scale), or null.
    score_scale_preset = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        verbose_name=_("Score scale preset"),
    )
    computed_outcome = models.JSONField(null=True, blank=True)
    computed_values = models.JSONField(
        blank=True, null=True, verbose_name=_("Computed values")
    )
    # ref_ids of outcome rules whose last evaluation failed.
    outcome_errors = models.JSONField(
        blank=True, null=True, verbose_name=_("Outcome errors")
    )

    assets = models.ManyToManyField(
        Asset,
        verbose_name=_("Related assets"),
        blank=True,
        help_text=_("Assets related to the compliance assessment"),
        related_name="compliance_assessments",
    )

    campaign = models.ForeignKey(
        Campaign,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="compliance_assessments",
    )

    evidences = models.ManyToManyField(
        Evidence,
        verbose_name=_("Evidences"),
        blank=True,
        help_text=_("Evidences related to the compliance assessment"),
        related_name="compliance_assessments",
    )

    field_visibility = models.JSONField(
        default=dict,
        blank=True,
        verbose_name=_("Field visibility"),
        help_text=_(
            "Per-field visibility map: "
            "{field_name: {role: 'edit' | 'read' | 'hidden'}}. "
            "Missing keys cascade through core.utils.DEFAULT_VISIBILITY "
            "(e.g. score/documentation_score default to hidden, "
            "status/extended_result to auditor-only) and finally to 'edit' "
            "for every role for unknown fields."
        ),
    )

    score_calculation_method = models.CharField(
        max_length=100,
        choices=CalculationMethod.choices,
        default=CalculationMethod.AVG,
        verbose_name=_("Score Calculation Method"),
    )
    target_score = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_("Target score"),
    )
    anchor_na_to_target = models.BooleanField(
        default=False,
        verbose_name=_("Anchor N/A to target score"),
    )
    auto_sync = models.BooleanField(
        default=False,
        verbose_name=_("Automatic sync to actions"),
    )

    fields_to_check = ["name", "version"]

    class Meta:
        verbose_name = _("Compliance assessment")
        verbose_name_plural = _("Compliance assessments")
        permissions = [
            (
                "view_compliance_assessment_full",
                "Can view the full auditor view of a compliance assessment (all rows and fields)",
            ),
        ]

    # --- Visibility-derived booleans ---
    # These mirror legacy boolean fields. Storage is `field_visibility` keyed by
    # per-role pairs ({role: 'edit'|'read'|'hidden'}); the legacy booleans read
    # the auditor axis (the field exists at all if auditor isn't 'hidden').

    def _auditor_visible(self, field):
        from core.utils import resolve_field_visibility

        pair = resolve_field_visibility(self, field)
        return pair.get("auditor", "edit") != "hidden"

    @staticmethod
    def progress_mode_from_visibility(
        field_visibility, framework_field_visibility=None
    ) -> tuple[bool, bool]:
        """Resolve the progress mode from a raw `field_visibility` dict.

        Returns (status_driven, result_visible). Single resolver shared by the
        model counts, the list-path bucketing and the auditee dashboard, so
        the mode can never diverge between surfaces. `result_visible` is
        always False in status mode (irrelevant there).

        Legacy audits can carry an EMPTY stored map; the UI then resolves
        against the framework template (see the read serializer's
        `get_field_visibility`), so the mode must use the same fallback or
        the visible fields and the progress mode would diverge.
        """
        from core.utils import resolve_visibility_from_overrides

        overrides = field_visibility or framework_field_visibility
        status_pair = resolve_visibility_from_overrides(overrides, "status")
        if status_pair.get("auditor", "edit") != "hidden":
            return True, False
        result_pair = resolve_visibility_from_overrides(overrides, "result")
        return False, result_pair.get("auditor", "edit") != "hidden"

    def _set_field_hidden(self, field, hidden):
        # When un-hiding via the legacy boolean setters (scoring_enabled,
        # show_documentation_score, extended_result_enabled, progress_status_enabled),
        # restore AUDITOR_ONLY rather than EVERYONE_EDIT — the historical "True"
        # value of those booleans only meant "auditor sees it", and the migration
        # backfills existing CAs to AUDITOR_ONLY for the same reason. Writing
        # EVERYONE_EDIT here would silently widen access to respondents.
        from core.utils import AUDITOR_ONLY, HIDDEN

        fv = dict(self.field_visibility or {})
        fv[field] = dict(HIDDEN) if hidden else dict(AUDITOR_ONLY)
        self.field_visibility = fv

    @property
    def scoring_enabled(self):
        return self._auditor_visible("score")

    @scoring_enabled.setter
    def scoring_enabled(self, value):
        self._set_field_hidden("score", not value)
        self._set_field_hidden("is_scored", not value)

    @property
    def show_documentation_score(self):
        return self._auditor_visible("documentation_score")

    @show_documentation_score.setter
    def show_documentation_score(self, value):
        self._set_field_hidden("documentation_score", not value)

    @property
    def extended_result_enabled(self):
        return self._auditor_visible("extended_result")

    @extended_result_enabled.setter
    def extended_result_enabled(self, value):
        self._set_field_hidden("extended_result", not value)

    @property
    def progress_status_enabled(self):
        return self._auditor_visible("status")

    @progress_status_enabled.setter
    def progress_status_enabled(self, value):
        self._set_field_hidden("status", not value)

    def upsert_daily_metrics(self):
        per_status = {item[1]: item[0] for item in self.get_requirements_status_count()}
        per_result = {item[1]: item[0] for item in self.get_requirements_result_count()}
        total = RequirementAssessment.objects.filter(compliance_assessment=self).count()
        score = self.get_global_score()
        progress = self.progress

        data = {
            "reqs": {
                "total": total,
                "per_status": per_status,
                "per_result": per_result,
                "progress_perc": progress,
                "score": score["maturity_score"],
            },
        }

        HistoricalMetric.update_daily_metric(
            model=self.__class__.__name__, object_id=self.id, data=data
        )

        # Pass pre-computed metrics to BuiltinMetricSample to avoid double computation
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(
            self,
            precomputed_metrics={
                "progress": progress,
                "score": score["maturity_score"],
                "total_requirements": total,
                "status_breakdown": per_status,
                "result_breakdown": per_result,
            },
        )

    def get_scale_levels(self) -> list | None:
        """Bare list of level labels; a preset is expanded to every score in its
        range, tagged with the preset id so clients can resolve the wording."""
        sd = self.scores_definition
        scale = sd.get("scale") if isinstance(sd, dict) else sd
        preset = self.score_scale_preset
        if not preset or self.max_score - self.min_score + 1 > MAX_LABELLED_LEVELS:
            return scale
        own = {
            level["score"]: level
            for level in scale or []
            if isinstance(level, dict) and "score" in level
        }
        return [
            {**own.get(score, {}), "score": score, "preset": preset}
            for score in range(self.min_score, self.max_score + 1)
        ]

    def _rescalable_requirements(self):
        # Requirements with their own scale keep it.
        return self.requirement_assessments.filter(
            requirement__min_score__isnull=True, requirement__max_score__isnull=True
        )

    def rescale_impact(self) -> dict:
        own_range = self._rescalable_requirements()
        scores = own_range.filter(score__isnull=False)
        return {
            # Same rule as the scoring engine for what counts as scored.
            "scored": scores.filter(is_scored=True).count(),
            "scores": scores.filter(is_scored=False).count(),
            "documentation_scores": own_range.filter(
                documentation_score__isnull=False
            ).count(),
        }

    def rescale_requirement_scores(self, old_range, new_range) -> None:
        """Carry stored scores over to a new range."""
        own_range = self._rescalable_requirements()
        for field in ("score", "documentation_score"):
            rows = list(own_range.filter(**{f"{field}__isnull": False}))
            for ra in rows:
                setattr(
                    ra, field, rescale_score(getattr(ra, field), old_range, new_range)
                )
            RequirementAssessment.objects.bulk_update(rows, [field])

        # bulk_update skips RequirementAssessment.save(), which normally
        # re-evaluates outcomes when a score changes.
        defer_outcome_evaluation(self.pk)

    # What outcome rules read besides the requirements: scope and scoring.
    _CEL_RELEVANT_FIELDS = frozenset(
        {
            "selected_implementation_groups",
            "field_visibility",
            "score_calculation_method",
            "anchor_na_to_target",
            "target_score",
            "min_score",
            "max_score",
        }
    )

    def _cel_snapshot(self, fields) -> dict:
        # References, not copies: field_visibility's setters assign a new dict.
        return {f: getattr(self, f) for f in self._CEL_RELEVANT_FIELDS if f in fields}

    @classmethod
    def from_db(cls, db, field_names, values, *, fetch_mode=None):
        instance = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        instance._loaded_cel_values = instance._cel_snapshot(field_names)
        return instance

    def save(self, *args, **kwargs) -> None:
        # No scale chosen: the framework's (the organisation scale is only
        # ever proposed by the form, so API/import behaviour never changes).
        if self.min_score is None:
            self.min_score = self.framework.min_score
            self.max_score = self.framework.max_score
            self.scores_definition = self.framework.scores_definition
            self.score_scale_preset = None
        creating = self._state.adding
        if creating and self.selected_implementation_groups:
            # A target level brings the levels below it, whatever creates the
            # audit (campaigns, third parties, automation, imports).
            self.selected_implementation_groups = expand_scope(
                self.framework.outcomes_definition, self.selected_implementation_groups
            )
        loaded = getattr(self, "_loaded_cel_values", {})
        update_fields = kwargs.get("update_fields")
        saved = self._CEL_RELEVANT_FIELDS & set(
            update_fields if update_fields is not None else self._CEL_RELEVANT_FIELDS
        )
        cel_changed = not creating and any(
            f not in loaded or getattr(self, f) != loaded[f] for f in saved
        )
        super().save(*args, **kwargs)
        self.upsert_daily_metrics()
        self._loaded_cel_values = {**loaded, **self._cel_snapshot(saved)}
        if cel_changed or (creating and self.framework.outcomes_definition):
            defer_outcome_evaluation(self.pk)

    def create_requirement_assessments(
        self, baseline: Self | None = None, reset_status: bool = False, user=None
    ) -> list["RequirementAssessment"]:
        """When `user` is given, the baseline's evidences and controls they cannot
        view are left out."""
        # Fetch all requirements in a single query
        requirements = RequirementNode.objects.filter(
            framework=self.framework
        ).select_related("folder")

        # If there's a baseline, prefetch all related baseline assessments and answers in one query
        baseline_assessments = {}
        baseline_answers = {}
        if baseline and baseline.framework == self.framework:
            baseline_assessments = {
                ra.requirement_id: ra
                for ra in RequirementAssessment.objects.filter(
                    compliance_assessment=baseline, requirement__in=requirements
                ).prefetch_related("evidences", "applied_controls")
            }

            if baseline_assessments:
                answers_qs = Answer.objects.filter(
                    requirement_assessment__in=baseline_assessments.values()
                ).prefetch_related("selected_choices")
                for ans in answers_qs:
                    baseline_answers[
                        (ans.requirement_assessment.requirement_id, ans.question_id)
                    ] = ans

        # Create all RequirementAssessment objects in bulk.
        requirement_assessments = [
            RequirementAssessment(
                compliance_assessment=self,
                requirement=requirement,
                folder_id=self.folder.id,
            )
            for requirement in requirements
        ]

        # Bulk create all assessments
        created_assessments = RequirementAssessment.objects.bulk_create(
            requirement_assessments
        )

        # Bulk create empty Answer rows for each question
        answers_to_create = []
        # Build a mapping from requirement_id to created assessment
        ra_by_req = {ra.requirement_id: ra for ra in created_assessments}
        # Prefetch all questions for requirements in this framework
        questions = Question.objects.filter(
            requirement_node__framework=self.framework
        ).select_related("requirement_node")
        for question in questions:
            ra = ra_by_req.get(question.requirement_node_id)
            if ra:
                baseline_ans = baseline_answers.get((ra.requirement_id, question.id))
                answers_to_create.append(
                    Answer(
                        requirement_assessment=ra,
                        question=question,
                        folder_id=self.folder.id,
                        value=baseline_ans.value if baseline_ans else None,
                    )
                )
        if answers_to_create:
            created_answers = Answer.objects.bulk_create(
                answers_to_create, batch_size=1000
            )

            # Replicate selected_choices M2M from baseline
            if baseline_answers:
                through_objects = []
                for ans in created_answers:
                    baseline_ans = baseline_answers.get(
                        (ans.requirement_assessment.requirement_id, ans.question_id)
                    )
                    if baseline_ans:
                        for choice in baseline_ans.selected_choices.all():
                            through_objects.append(
                                Answer.selected_choices.through(
                                    answer_id=ans.id, questionchoice_id=choice.id
                                )
                            )
                if through_objects:
                    Answer.selected_choices.through.objects.bulk_create(
                        through_objects, batch_size=1000
                    )

        # If there's a baseline, update the created assessments with baseline data
        if baseline_assessments:
            updates = []
            m2m_operations = []
            baseline_range = (baseline.min_score, baseline.max_score)
            own_range = (self.min_score, self.max_score)
            convert = baseline_range != own_range and None not in (
                *baseline_range,
                *own_range,
            )

            def carried(value, requirement):
                # A requirement with its own scale has it in both audits.
                if (
                    value is None
                    or not convert
                    or requirement.min_score is not None
                    or requirement.max_score is not None
                ):
                    return value
                return rescale_score(value, baseline_range, own_range)

            for assessment in created_assessments:
                baseline_assessment = baseline_assessments.get(
                    assessment.requirement_id
                )
                if baseline_assessment:
                    # Update scalar fields
                    assessment.result = baseline_assessment.result
                    if not reset_status:
                        assessment.status = baseline_assessment.status
                    assessment.score = carried(
                        baseline_assessment.score, assessment.requirement
                    )
                    assessment.documentation_score = carried(
                        baseline_assessment.documentation_score, assessment.requirement
                    )
                    assessment.is_scored = baseline_assessment.is_scored
                    assessment.is_score_overridden = (
                        baseline_assessment.is_score_overridden
                    )
                    assessment.observation = baseline_assessment.observation
                    # What the respondent answered, which the result was drawn from.
                    assessment.respondent_alignment = (
                        baseline_assessment.respondent_alignment
                    )
                    updates.append(assessment)

                    # Store M2M operations for later
                    m2m_operations.append(
                        (
                            assessment,
                            baseline_assessment.evidences.all(),
                            baseline_assessment.applied_controls.all(),
                        )
                    )

            # Bulk update scalar fields
            if updates:
                RequirementAssessment.objects.bulk_update(
                    updates,
                    [
                        "result",
                        "status",
                        "score",
                        "documentation_score",
                        "is_scored",
                        "is_score_overridden",
                        "observation",
                        "respondent_alignment",
                    ],
                    batch_size=1000,
                )

            # Handle M2M relationships
            if user:
                from iam.models import RoleAssignment

                viewable_evidences, viewable_controls = (
                    set(RoleAssignment.get_viewable_object_ids(user, model))
                    for model in (Evidence, AppliedControl)
                )
                m2m_operations = [
                    (
                        assessment,
                        [e for e in evidences if e.id in viewable_evidences],
                        [c for c in controls if c.id in viewable_controls],
                    )
                    for assessment, evidences, controls in m2m_operations
                ]
            for assessment, evidences, controls in m2m_operations:
                assessment.evidences.set(evidences)
                assessment.applied_controls.set(controls)

        return created_assessments

    def sync_to_applied_controls(self, dry_run=True):
        """
        the logic is to get the requirement assessments that have applied controls attached
        then for each:
        if one applied control attached:
            if the AC status is active, toggle requirement assessment to compliant
            if the AC status is in any other status, toggle the requirement assessment to non_compliant
        if two or more applied controls are attached:
            if all AC are active, toggle to compliant
            if at least one AC is active, toggle to partially compliant
            else toggle to non_compliant
        """

        def infer_result(applied_controls):
            if not applied_controls:
                return RequirementAssessment.Result.NOT_ASSESSED
            statuses = [ac.status for ac in applied_controls]
            if all(status == AppliedControl.Status.ACTIVE for status in statuses):
                return RequirementAssessment.Result.COMPLIANT
            elif AppliedControl.Status.ACTIVE in statuses:
                return RequirementAssessment.Result.PARTIALLY_COMPLIANT
            else:
                return RequirementAssessment.Result.NON_COMPLIANT

        changes: dict[str, dict[str, RequirementAssessment.Result]] = {}
        requirement_assessments_with_ac = (
            RequirementAssessment.objects.filter(
                compliance_assessment=self, applied_controls__isnull=False
            )
            .select_related("requirement")
            .prefetch_related("applied_controls")
            .distinct()
        )

        nonconformity_values: Final[tuple[RequirementAssessment.ExtendedResult]] = [
            RequirementAssessment.ExtendedResult.MAJOR_NONCONFORMITY,
            RequirementAssessment.ExtendedResult.MINOR_NONCONFORMITY,
        ]
        applicable_results_for_nonconformity: Final[
            tuple[RequirementAssessment.Result]
        ] = [
            RequirementAssessment.Result.NON_COMPLIANT,
            RequirementAssessment.Result.PARTIALLY_COMPLIANT,
        ]

        to_update: set[RequirementAssessment] = set()

        for ra in requirement_assessments_with_ac:
            applied_controls = list(ra.applied_controls.all())
            new_result = infer_result(applied_controls)
            if ra.result != new_result:
                ra_changes = {
                    "str": str(ra.requirement.safe_display_str),
                    "changes": [{"current": ra.result, "new": new_result}],
                }
                if not dry_run:
                    ra.result = new_result
                    to_update.add(ra)

                if self.extended_result_enabled:
                    if (
                        ra.extended_result in nonconformity_values
                        and new_result not in applicable_results_for_nonconformity
                    ):
                        ra_changes["changes"].append(
                            {"current": ra.extended_result, "new": "undefined"}
                        )
                        if not dry_run:
                            ra.extended_result = None
                            to_update.add(ra)

                changes[str(ra.id)] = ra_changes

        if dry_run or not to_update:
            return changes

        with transaction.atomic():
            RequirementAssessment.objects.bulk_update(
                to_update, ["result", "extended_result"]
            )
            ComplianceAssessment.objects.filter(pk=self.pk).update(
                updated_at=timezone.now()
            )
            # Ensure metrics are refreshed once after the bulk update.
            self.refresh_from_db(fields=["updated_at"])
            self.upsert_daily_metrics()
            # bulk_update skips RequirementAssessment.save(), which normally
            # re-evaluates outcomes when a result changes.
            defer_outcome_evaluation(self.pk)

        return changes

    def na_anchor_score(self, ra_min, ra_max):
        """Score an N/A requirement counts for when anchor_na_to_target is on.

        The CA-wide target is projected onto the requirement's own scale, so
        mixed scales stay coherent; without a target it counts as its max.
        """
        ca_min, ca_max = self.min_score, self.max_score
        if (
            self.target_score is not None
            and ca_min is not None
            and ca_max is not None
            and ca_max > ca_min
            and ra_max > ra_min
        ):
            ca_target_clamped = max(ca_min, min(self.target_score, ca_max))
            ca_ratio = (ca_target_clamped - ca_min) / (ca_max - ca_min)
            return ra_min + ca_ratio * (ra_max - ra_min)
        return ra_max

    def _compute_raw_score_for_field(
        self, requirement_assessments, ig, score_field, anchor_na_to_target=False
    ):
        """
        Compute a single score value using the current score_calculation_method
        (AVG, SUM, or AVG_OF_AVG).

        AVG and AVG_OF_AVG normalize each RA against its resolved scale (Node
        override or CA) before aggregation, then denormalize to the CA scale —
        this keeps mixed-scale CAs coherent. For uniform-scale CAs the result
        is identical to the legacy raw-score formula.

        SUM is intentionally kept simple: a raw weighted sum of scores on
        whatever scale the RA carries. Only `requirement.weight` modulates the
        contribution; no scale normalization.

        When anchor_na_to_target is True, N/A RAs contribute their resolved
        target (or resolved max if no target is set). With every method, a
        missing documentation score counts as the RA's resolved minimum.

        Returns the unrounded score, or -1 if no scored requirements exist.
        """
        ca_min = self.min_score
        ca_max = self.max_score
        if ca_min is None or ca_max is None or ca_max <= ca_min:
            return -1
        ca_range = ca_max - ca_min

        # SUM: raw weighted sum, no normalization. Kept distinct from the
        # ratio path because summing arbitrary scales has no coherent
        # denormalized value.
        if self.score_calculation_method == self.CalculationMethod.SUM:
            total = 0
            total_weight = 0
            for ras in requirement_assessments:
                if ig and not (ig & set(ras.requirement.implementation_groups or [])):
                    continue
                weight = ras.requirement.weight or 1
                is_na = ras.result == RequirementAssessment.Result.NOT_APPLICABLE
                if is_na and anchor_na_to_target:
                    resolved = ras.get_resolved_scoring()
                    ra_min = resolved["min_score"]
                    ra_max = resolved["max_score"]
                    if ra_min is None or ra_max is None:
                        score = ra_max or 0
                    else:
                        score = self.na_anchor_score(ra_min, ra_max)
                else:
                    raw = getattr(ras, score_field)
                    if raw is None:
                        if score_field == "score":
                            continue
                        # A missing documentation score is the bottom of the
                        # scale, as for the averages.
                        raw = ras.get_resolved_scoring()["min_score"] or 0
                    score = raw
                total += score * weight
                total_weight += weight
            if total_weight == 0:
                return -1
            return total

        def _ra_ratio_weight(ras):
            if ig and not (ig & set(ras.requirement.implementation_groups or [])):
                return None

            resolved = ras.get_resolved_scoring()
            ra_min = resolved["min_score"]
            ra_max = resolved["max_score"]
            if ra_min is None or ra_max is None or ra_max <= ra_min:
                return None
            ra_range = ra_max - ra_min

            is_na = ras.result == RequirementAssessment.Result.NOT_APPLICABLE
            if is_na and anchor_na_to_target:
                raw = self.na_anchor_score(ra_min, ra_max)
            else:
                raw = getattr(ras, score_field)
                if raw is None:
                    if score_field == "score":
                        return None
                    # A missing documentation score is the bottom of the scale
                    # (0 on 0-based scales), never below it.
                    raw = ra_min

            ratio = (raw - ra_min) / ra_range
            return ratio, (ras.requirement.weight or 1)

        if self.score_calculation_method == self.CalculationMethod.AVG_OF_AVG:
            leaf_ratios = {}
            for ras in requirement_assessments:
                r = _ra_ratio_weight(ras)
                if r is None:
                    continue
                ratio, weight = r
                leaf_ratios[ras.requirement.urn] = {"ratio": ratio, "weight": weight}

            if not leaf_ratios:
                return -1

            children_map, node_weights, roots = self.framework_node_tree

            computed_ratios = {}
            visiting = set()

            def compute(urn):
                if urn in computed_ratios:
                    return computed_ratios[urn]
                if urn in visiting:
                    return None
                visiting.add(urn)

                # An assessable node with its own scored RA is authoritative
                # at this point in the tree: descendants are not traversed
                # even when they exist. If a framework needs both the parent
                # score and a children rollup, that's a separate feature.
                if urn in leaf_ratios:
                    computed_ratios[urn] = leaf_ratios[urn]["ratio"]
                    return computed_ratios[urn]

                children = children_map.get(urn, [])
                if not children:
                    return None

                child_results = []
                for child_urn in children:
                    child_ratio = compute(child_urn)
                    if child_ratio is not None:
                        child_results.append(
                            (child_ratio, node_weights.get(child_urn, 1))
                        )

                if not child_results:
                    return None

                total_weighted = sum(r * w for r, w in child_results)
                total_weight = sum(w for _, w in child_results)
                computed_ratios[urn] = total_weighted / total_weight
                return computed_ratios[urn]

            for root in roots:
                compute(root)

            # Pick the grouping level: a root with scored leaves is itself the
            # category; a purely structural root descends one level so its
            # categories carry equal weight in the final flat average.
            category_ratios = []
            for root in roots:
                children = children_map.get(root, [])
                has_leaf_children = any(c in leaf_ratios for c in children)
                if has_leaf_children or not children:
                    if root in computed_ratios:
                        category_ratios.append(computed_ratios[root])
                else:
                    for child_urn in children:
                        if child_urn in computed_ratios:
                            category_ratios.append(computed_ratios[child_urn])

            if not category_ratios:
                return -1

            global_ratio = sum(category_ratios) / len(category_ratios)
            return ca_min + global_ratio * ca_range

        total_ratio_weighted = 0
        total_weight = 0
        for ras in requirement_assessments:
            r = _ra_ratio_weight(ras)
            if r is None:
                continue
            ratio, weight = r
            total_ratio_weighted += ratio * weight
            total_weight += weight

        if total_weight == 0:
            return -1

        # AVG: average of weighted ratios, denormalized onto the CA scale.
        avg_ratio = total_ratio_weighted / total_weight
        return ca_min + avg_ratio * ca_range

    @staticmethod
    def _node_tree(all_nodes):
        children_map = defaultdict(list)
        node_weights = {}
        roots = []
        parent_links = {}
        for urn, parent_urn, weight in all_nodes:
            node_weights[urn] = weight or 1
            parent_links[urn] = parent_urn
        for urn, parent_urn in parent_links.items():
            if parent_urn and parent_urn in parent_links:
                children_map[parent_urn].append(urn)
            else:
                # Orphan or root: keep reachable as a tree root.
                roots.append(urn)
        return children_map, node_weights, roots

    @cached_property
    def framework_node_tree(self):
        """(children, weights, roots) of the framework's nodes by URN, built
        once per instance: the radar scores each section separately."""
        return self._node_tree(
            RequirementNode.objects.filter(framework=self.framework).values_list(
                "urn", "parent_urn", "weight"
            )
        )

    @classmethod
    def framework_node_trees(cls, framework_ids) -> dict:
        """`framework_node_tree` for several frameworks in one query, keyed by
        framework id, so a page of audits primes it instead of querying per row."""
        rows_by_framework = defaultdict(list)
        for framework_id, urn, parent_urn, weight in RequirementNode.objects.filter(
            framework_id__in=framework_ids
        ).values_list("framework_id", "urn", "parent_urn", "weight"):
            rows_by_framework[framework_id].append((urn, parent_urn, weight))
        return {
            framework_id: cls._node_tree(rows)
            for framework_id, rows in rows_by_framework.items()
        }

    def _scored_requirement_assessments(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ) -> list[RequirementAssessment]:
        if prefetched_requirements is not None:
            # Caller supplied an in-memory list (e.g. the /recap action) — filter in Python.
            if self.anchor_na_to_target:
                return [
                    requirement
                    for requirement in prefetched_requirements
                    if requirement.result == RequirementAssessment.Result.NOT_APPLICABLE
                    or (requirement.is_scored and requirement.score is not None)
                ]
            else:
                return [
                    requirement
                    for requirement in prefetched_requirements
                    if requirement.is_scored
                    and requirement.score is not None
                    and requirement.result
                    != RequirementAssessment.Result.NOT_APPLICABLE
                ]
        else:
            qs = (
                RequirementAssessment.objects.filter(compliance_assessment=self)
                .select_related("requirement", "compliance_assessment")
                .exclude(requirement__assessable=False)
            )
            if self.anchor_na_to_target:
                # Keep N/A items (they'll be anchored to target), but still
                # exclude non-N/A items that aren't actually scored.
                qs = qs.filter(
                    Q(result=RequirementAssessment.Result.NOT_APPLICABLE)
                    | (Q(is_scored=True) & Q(score__isnull=False))
                )
            else:
                qs = qs.filter(is_scored=True, score__isnull=False).exclude(
                    result=RequirementAssessment.Result.NOT_APPLICABLE
                )
            return list(qs)

    def get_global_score(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ) -> dict:
        """
        Calculate scores as three independent layers:
        - implementation_score: computed from the 'score' field
        - documentation_score: computed from the 'documentation_score' field
          (only when show_documentation_score is enabled)
        - maturity_score: average of the enabled layers

        Each layer uses the same score_calculation_method (AVG, SUM, AVG_OF_AVG)
        and is computed independently over the SAME row set: an RA must have an
        actual implementation score to participate. `is_scored=True` with
        `score is None` is a data inconsistency (the answer-driven path never
        produces it) and is treated as fully unscored, so it is dropped from
        both layers, not just the implementation one. A standalone
        documentation_score on such a row is therefore not aggregated.

        When anchor_na_to_target is True, N/A requirements are included with
        their scores replaced by the effective target (target_score or max_score).
        Returns a dict with all three values.

        **WARNING:** If provided `prefetched_requirements` **MUST** be a list of `RequirementAssessment` `req` WHERE `req.compliance_assessment == self` AND `req.requirement.assessable is True`.
        """
        requirement_assessments_scored = self._scored_requirement_assessments(
            prefetched_requirements
        )

        ig = (
            set(self.selected_implementation_groups)
            if self.selected_implementation_groups
            else None
        )

        impl_score = self._compute_raw_score_for_field(
            requirement_assessments_scored, ig, "score", self.anchor_na_to_target
        )

        doc_score = None
        if self.show_documentation_score:
            doc_score = self._compute_raw_score_for_field(
                requirement_assessments_scored,
                ig,
                "documentation_score",
                self.anchor_na_to_target,
            )

        # Maturity is the average of the enabled layers (ignore -1 / None).
        enabled = [s for s in [impl_score, doc_score] if s is not None and s != -1]
        if enabled:
            maturity_score = clean_score(sum(enabled) / len(enabled))
        else:
            maturity_score = impl_score  # -1 if nothing scored

        def _clean(score):
            return score if score is None or score == -1 else clean_score(score)

        return {
            "implementation_score": _clean(impl_score),
            "documentation_score": _clean(doc_score),
            "maturity_score": maturity_score,
        }

    def get_scores_for(self, requirement_assessments) -> dict:
        """Scores of a subset of RAs (a section, an implementation group),
        filtered and aggregated like get_global_score so they stay consistent
        with the tree and the global score. Layers with nothing scored are None.
        """
        na = RequirementAssessment.Result.NOT_APPLICABLE
        scored = [
            ra
            for ra in requirement_assessments
            if (self.anchor_na_to_target and ra.result == na)
            or (ra.is_scored and ra.score is not None and ra.result != na)
        ]
        impl_score = doc_score = None
        if scored:
            impl_score = self._compute_raw_score_for_field(
                scored, None, "score", self.anchor_na_to_target
            )
            if self.show_documentation_score:
                doc_score = self._compute_raw_score_for_field(
                    scored, None, "documentation_score", self.anchor_na_to_target
                )
        impl_score = None if impl_score == -1 else impl_score
        doc_score = None if doc_score == -1 else doc_score
        enabled = [s for s in [impl_score, doc_score] if s is not None]
        return {
            "implementation_score": clean_score(impl_score)
            if impl_score is not None
            else None,
            "documentation_score": clean_score(doc_score)
            if doc_score is not None
            else None,
            "maturity_score": clean_score(sum(enabled) / len(enabled))
            if enabled
            else None,
            "scored_count": len(scored),
            "total_weight": sum(ra.requirement.weight or 1 for ra in scored),
        }

    def requirement_layer_scores(
        self, *, result, is_scored, score, documentation_score, min_score, max_score
    ) -> dict:
        """One requirement's implementation, documentation and maturity scores
        on its own scale, counted as get_scores_for counts it: N/A at the target
        when the audit anchors N/A, a missing documentation score at the bottom
        of the scale, maturity the average of the two (the implementation score
        when the audit has no documentation score). Layers that do not count
        are None. min_score / max_score are the requirement's own bounds; None
        falls back to the audit's."""
        low = self.min_score if min_score is None else min_score
        high = self.max_score if max_score is None else max_score
        if result == RequirementAssessment.Result.NOT_APPLICABLE:
            if not self.anchor_na_to_target or low is None or high is None:
                implementation = None
            else:
                implementation = documentation = self.na_anchor_score(low, high)
        elif is_scored and score is not None:
            implementation = score
            documentation = (
                documentation_score if documentation_score is not None else low or 0
            )
        else:
            implementation = None
        if implementation is None:
            return {
                "implementation_score": None,
                "documentation_score": None,
                "maturity_score": None,
            }
        if not self.show_documentation_score:
            return {
                "implementation_score": implementation,
                "documentation_score": None,
                "maturity_score": implementation,
            }
        return {
            "implementation_score": implementation,
            "documentation_score": documentation,
            "maturity_score": (implementation + documentation) / 2,
        }

    def get_total_max_score(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ):
        """
        Calculate the theoretical total maximum score based on the score_calculation_method.

        For AVG: Returns the framework's max_score (e.g., 100) since the average is bounded by it
        For AVG_OF_AVG: Returns max_score since the average of averages is also bounded by it
        For SUM: Returns Σ(resolved_max × weight) so per-requirement scale
        overrides contribute their own ceiling — a binary requirement adds 1,
        not the CA's max — keeping 100% achievable when every RA is at its max.

        **WARNING:** If provided `prefetched_requirements` **MUST** be a list of `RequirementAssessment` `req` WHERE `req.compliance_assessment == self` AND `req.requirement.assessable is True`.
        """
        if self.score_calculation_method == self.CalculationMethod.SUM:
            # Keep this set aligned with get_global_score's numerator: rows the
            # numerator skips (is_scored=False, or is_scored=True with a null
            # score) must not inflate the denominator. When anchor_na_to_target
            # is on, N/A items contribute on the numerator side (anchored to
            # target), so they stay in the max too, otherwise the displayed
            # ratio can exceed 100%.
            requirement_assessments_scored = self._scored_requirement_assessments(
                prefetched_requirements
            )
            ig = (
                set(self.selected_implementation_groups)
                if self.selected_implementation_groups
                else None
            )
            ca_max = self.max_score if self.max_score is not None else 100
            total_max = 0
            any_match = False
            for ras in requirement_assessments_scored:
                if not (ig) or (ig & set(ras.requirement.implementation_groups or [])):
                    weight = ras.requirement.weight if ras.requirement.weight else 1
                    ra_max = (
                        ras.requirement.max_score
                        if ras.requirement.max_score is not None
                        else ca_max
                    )
                    total_max += ra_max * weight
                    any_match = True

            # maturity_score is the average of impl_score and doc_score, so the
            # display ceiling is the per-layer max, not the doubled combined max.
            return total_max if any_match else self.max_score
        else:
            # For AVG and AVG_OF_AVG, the score is bounded by max_score
            return self.max_score

    @property
    def framework_exports(self) -> list[dict]:
        """Exports specific to the audit's framework (core.framework_exports),
        such as a publisher's official self-assessment template."""
        return [
            {
                "ref_id": export.ref_id,
                "title": export.title,
                "description": export.description,
                "format": export.format,
            }
            for export in available_framework_exports(self)
        ]

    @property
    def outcome_rules(self) -> list[dict]:
        """The framework's outcome rules that apply to the audit's scope."""
        from core.cel_service import applicable_rules

        return applicable_rules(self.framework, self.selected_implementation_groups)

    def get_selected_implementation_groups(self):
        framework = self.framework
        if (
            not framework.implementation_groups_definition
            or not self.selected_implementation_groups
        ):
            return []

        return [
            group.get("name")
            for group in framework.get_implementation_groups_definition_translated()
            if group.get("ref_id") in self.selected_implementation_groups
        ]

    def requirement_matches_selected_groups(
        self, requirement: RequirementNode | None
    ) -> bool:
        """
        Return True when the requirement is within the selected implementation groups.
        """
        if requirement is None:
            return True

        if not self.selected_implementation_groups:
            return True

        selected_groups = set(self.selected_implementation_groups)
        if not selected_groups:
            return True

        requirement_groups = set(requirement.implementation_groups or [])
        if not requirement_groups:
            return False

        return bool(selected_groups & requirement_groups)

    def get_requirement_assessments(
        self,
        include_non_assessable: bool,
        lightweight: bool = False,
        skip_ig_filter: bool = False,
        assignment: "RequirementAssignment | None" = None,
    ):
        """
        Returns sorted assessable requirement assessments based on the selected implementation groups.
        If include_non_assessable is True, it returns all requirements regardless of their assessable status.
        If lightweight is True, only prefetch answers/questions (for tree view), skip controls/evidences.
        If assignment is given, only its requirement assessments are returned.
        """
        base_queryset = RequirementAssessment.objects.filter(
            compliance_assessment=self
        ).select_related("requirement", "requirement__framework")
        if assignment is not None:
            base_queryset = base_queryset.filter(assignments=assignment)

        if not lightweight:
            base_queryset = base_queryset.select_related(
                "folder",
                "compliance_assessment",
                "compliance_assessment__framework",
                "compliance_assessment__perimeter",
                "compliance_assessment__perimeter__folder",
            ).prefetch_related(
                Prefetch("applied_controls"),
                Prefetch("security_exceptions"),
                Prefetch("evidences"),
                Prefetch("task_templates"),
                Prefetch("findings"),
                Prefetch("requirement__reference_controls"),
                Prefetch("requirement__threats"),
            )

        base_queryset = base_queryset.prefetch_related(
            "requirement__questions",
            "requirement__questions__choices",
            "answers",
            "answers__question",
            "answers__selected_choices",
        )

        if not include_non_assessable:
            base_queryset = base_queryset.filter(requirement__assessable=True)

        requirements = base_queryset.order_by("requirement__order_id")

        if skip_ig_filter or not self.selected_implementation_groups:
            return requirements

        selected_implementation_groups_set = set(self.selected_implementation_groups)

        requirement_assessments_list = [
            requirement
            for requirement in requirements
            if selected_implementation_groups_set
            & set(
                requirement.requirement.implementation_groups
                if requirement.requirement.implementation_groups
                else []
            )
        ]

        return requirement_assessments_list

    def get_threats_metrics(self):
        # Check if the framework has any threats mappings
        has_threats = RequirementNode.objects.filter(
            framework=self.framework, threats__isnull=False
        ).exists()

        if not has_threats:
            return {
                "threats": [],
                "total_unique_threats": 0,
                "total_non_compliant": 0,
                "total_partially_compliant": 0,
            }

        problematic_assessments = [
            assessment
            for assessment in self.get_requirement_assessments(
                include_non_assessable=False
            )
            if assessment.result
            in [
                RequirementAssessment.Result.PARTIALLY_COMPLIANT,
                RequirementAssessment.Result.NON_COMPLIANT,
            ]
        ]

        threat_metrics = {}

        # Process each problematic requirement assessment
        for assessment in problematic_assessments:
            threats = assessment.requirement.threats.all()

            for threat in threats:
                if threat.id not in threat_metrics:
                    threat_metrics[threat.id] = {
                        "id": threat.id,
                        "name": threat.name,
                        "display_long": threat.display_long,
                        "urn": threat.urn,
                        "non_compliant_count": 0,
                        "partially_compliant_count": 0,
                        "total_issues": 0,
                        "requirement_assessments": [],
                    }

                if assessment.result == RequirementAssessment.Result.NON_COMPLIANT:
                    threat_metrics[threat.id]["non_compliant_count"] += 1
                elif (
                    assessment.result
                    == RequirementAssessment.Result.PARTIALLY_COMPLIANT
                ):
                    threat_metrics[threat.id]["partially_compliant_count"] += 1

                threat_metrics[threat.id]["total_issues"] += 1

                if assessment.id not in [
                    ra.get("id")
                    for ra in threat_metrics[threat.id]["requirement_assessments"]
                ]:
                    threat_metrics[threat.id]["requirement_assessments"].append(
                        {
                            "id": assessment.id,
                            "requirement_id": assessment.requirement.id,
                            "requirement_name": assessment.requirement.display_short,
                            "result": assessment.result,
                        }
                    )

        return {
            "threats": list(threat_metrics.values()),
            "total_unique_threats": len(threat_metrics),
            "total_non_compliant": sum(
                t["non_compliant_count"] for t in threat_metrics.values()
            ),
            "total_partially_compliant": sum(
                t["partially_compliant_count"] for t in threat_metrics.values()
            ),
        }

    def get_requirements_status_count(
        self,
    ) -> list[tuple[int, RequirementAssessment.Status]]:
        queryset = (
            RequirementAssessment.objects.filter(compliance_assessment=self)
            .values("status")
            .annotate(count=Count("status"))
        )

        count_by_status = {row["status"]: row["count"] for row in queryset}

        requirements_status_count = [
            (count_by_status.get(st, 0), st) for st in RequirementAssessment.Status
        ]
        return requirements_status_count

    def get_requirements_result_count(
        self,
    ) -> list[tuple[int, RequirementAssessment.Result]]:
        requirements = RequirementAssessment.objects.filter(
            compliance_assessment=self, requirement__assessable=True
        )
        ig = (
            set(self.selected_implementation_groups)
            if self.selected_implementation_groups
            else None
        )

        if ig is not None:
            # Python-side set intersection for DB portability (no icontains on JSON)
            matching_node_ids = [
                ra.requirement_id
                for ra in requirements.select_related("requirement")
                if ra.requirement.implementation_groups
                and ig & set(ra.requirement.implementation_groups)
            ]
            requirements = requirements.filter(requirement_id__in=matching_node_ids)

        count_by_result = {
            row["result"]: row["count"]
            for row in requirements.values("result").annotate(count=Count("result"))
        }
        return [(count_by_result.get(rs, 0), rs) for rs in RequirementAssessment.Result]

    def get_measures_status_count(self):
        measures_status_count = []
        measures_list = []
        for requirement_assessment in self.requirement_assessments.all():
            measures_list += requirement_assessment.applied_controls.all().values_list(
                "id", flat=True
            )
        for st in "AppliedControl".Status.choices:
            measures_status_count.append(
                (
                    "AppliedControl".objects.filter(status=st[0])
                    .filter(id__in=measures_list)
                    .count(),
                    st,
                )
            )
        return measures_status_count

    def get_donut_data(
        self, prefetched_requirements: Optional[list[RequirementAssessment]] = None
    ) -> dict:
        """
        Return donut data used by the frontend `<DonutChart/>` component.

        **WARNING:** If provided `prefetched_requirements` **MUST** be a list of `RequirementAssessment` `req` WHERE `req.compliance_assessment == self` AND `req.requirement.assessable is True`.
        """

        color_map = {
            RequirementAssessment.Result.NOT_ASSESSED: "#d1d5db",
            RequirementAssessment.Result.NON_COMPLIANT: "#f87171",
            RequirementAssessment.Result.PARTIALLY_COMPLIANT: "#fde047",
            RequirementAssessment.Result.COMPLIANT: "#86efac",
            RequirementAssessment.Result.NOT_APPLICABLE: "#475569",
            RequirementAssessment.Status.TODO: "#9ca3af",
            RequirementAssessment.Status.IN_PROGRESS: "#f59e0b",
            RequirementAssessment.Status.IN_REVIEW: "#3b82f6",
            RequirementAssessment.Status.DONE: "#86efac",
            RequirementAssessment.ExtendedResult.MAJOR_NONCONFORMITY: "#dc2626",
            RequirementAssessment.ExtendedResult.MINOR_NONCONFORMITY: "#f97316",
            RequirementAssessment.ExtendedResult.OBSERVATION: "#eab308",
            RequirementAssessment.ExtendedResult.OPPORTUNITY_FOR_IMPROVEMENT: "#3b82f6",
            RequirementAssessment.ExtendedResult.GOOD_PRACTICE: "#22c55e",
        }

        base_requirements: Iterable[RequirementAssessment] = []

        if prefetched_requirements is None:
            base_requirements = RequirementAssessment.objects.filter(
                compliance_assessment=self,
                requirement__assessable=True,
            ).select_related("requirement")
        else:
            base_requirements = prefetched_requirements

        if self.selected_implementation_groups:
            requirements = [
                requirement
                for requirement in base_requirements
                if any(
                    group in (requirement.requirement.implementation_groups or [])
                    for group in self.selected_implementation_groups
                )
            ]
        else:
            requirements = list(base_requirements)

        result_to_count: dict[RequirementAssessment.Result, int] = {}
        status_to_count: dict[RequirementAssessment.Status, int] = {}
        extended_result_to_count: dict[RequirementAssessment.ExtendedResult, int] = {}

        for requirement in requirements:
            result = requirement.result
            result_count = result_to_count.get(result, 0)
            result_to_count[result] = result_count + 1

            status = requirement.status
            status_count = status_to_count.get(status, 0)
            status_to_count[status] = status_count + 1

            extended_result = requirement.extended_result
            if not extended_result:
                continue  # We ignore ""/None extended_result values.
            extended_result_count = extended_result_to_count.get(extended_result, 0)
            extended_result_to_count[extended_result] = extended_result_count + 1

        # Iterate enum values (not dict insertion order) so the emitted slices
        # have a stable order across audits — needed for the side-by-side
        # compare view, where ECharts renders pie slices in array order.
        compliance_assessment_results = {"values": [], "labels": []}
        for result in RequirementAssessment.Result.values:
            count = result_to_count.get(result, 0)
            value_entry = {
                "name": result,
                "localName": camel_case(result),
                "value": count,
                "itemStyle": {"color": color_map[result]},
            }

            compliance_assessment_results["values"].append(value_entry)
            compliance_assessment_results["labels"].append(result)

        compliance_assessment_statuses = {"values": [], "labels": []}
        for status in RequirementAssessment.Status.values:
            count = status_to_count.get(status, 0)
            value_entry = {
                "name": status,
                "localName": camel_case(status),
                "value": count,
                "itemStyle": {"color": color_map[status]},
            }

            compliance_assessment_statuses["values"].append(value_entry)
            compliance_assessment_statuses["labels"].append(status)

        compliance_assessment_extended_results = {"values": [], "labels": []}
        if self.extended_result_enabled:
            unset_extended_result_count = sum(
                not requirement.extended_result  # Count extended_result in [None, ""]
                for requirement in requirements
            )

            compliance_assessment_extended_results["values"].append(
                {
                    "name": "not_set",
                    "localName": "notSet",
                    "value": unset_extended_result_count,
                    "itemStyle": {"color": "#d1d5db"},
                }
            )
            compliance_assessment_extended_results["labels"].append("not_set")

            for extended_result in RequirementAssessment.ExtendedResult.values:
                count = extended_result_to_count.get(extended_result, 0)
                value_entry = {
                    "name": extended_result,
                    "localName": camel_case(extended_result),
                    "value": count,
                    "itemStyle": {"color": color_map[extended_result]},
                }

                compliance_assessment_extended_results["values"].append(value_entry)
                compliance_assessment_extended_results["labels"].append(extended_result)

        return {
            "result": compliance_assessment_results,
            "status": compliance_assessment_statuses,
            "extended_result": compliance_assessment_extended_results,
        }

    def quality_check(self) -> dict:
        AppliedControl = apps.get_model("core", "AppliedControl")

        errors_lst = list()
        warnings_lst = list()
        info_lst = list()
        # --- check on the assessment:
        _object = _issue_object(self, "status")
        if self.status == Assessment.Status.IN_PROGRESS:
            info_lst.append(
                {
                    "msg": _("{}: Compliance assessment is still in progress").format(
                        str(self)
                    ),
                    "msgid": "complianceAssessmentInProgress",
                    "obj_type": "complianceassessment",
                    "object": _object,
                }
            )

        if not self.authors.all():
            info_lst.append(
                {
                    "msg": _(
                        "{}: No author assigned to this compliance assessment"
                    ).format(str(self)),
                    "msgid": "complianceAssessmentNoAuthor",
                    "obj_type": "complianceassessment",
                    "object": _object,
                }
            )
        # ---

        # --- check on requirement assessments:
        # RequirementAssessment owns the rules; the audit only decides which of
        # them are in scope and resolves their inputs once. Requirements outside
        # the selected implementation groups, and non-assessable nodes, are not
        # the auditor's to answer, so they are not judged.
        quality_context = _build_requirement_assessment_quality_context(self)
        for ra in self.requirement_assessments.select_related("requirement").order_by(
            "created_at"
        ):
            # Same predicate as RequirementAssessment.quality_check(), called on
            # `self` rather than through `ra.compliance_assessment` so the loop
            # does not fetch the audit back once per requirement.
            if (
                not ra.requirement.assessable
                or not self.requirement_matches_selected_groups(ra.requirement)
            ):
                continue

            # Only the fields the rules and the X-rays page read: fully
            # serializing every requirement assessment dominated both the runtime
            # and the payload of this check on large audits.
            ra_dict = {
                "id": ra.id,
                "name": str(ra),
                "result": ra.result,
                "status": ra.status,
                "applied_controls": list(quality_context.controls.get(ra.id, {})),
            }

            ra_errors, ra_warnings, ra_info = _requirement_assessment_quality_findings(
                ra, ra_dict, quality_context
            )
            errors_lst.extend(ra_errors)
            warnings_lst.extend(ra_warnings)
            info_lst.extend(ra_info)
        # ---

        # --- check on applied controls:
        applied_controls = _serialize_for_quality_check(
            AppliedControl.objects.filter(
                requirement_assessments__compliance_assessment=self
            )
            .distinct()
            .order_by("created_at")
        )
        for applied_control in applied_controls:
            ac_object = _issue_object(applied_control, "status", "eta", "priority")
            if (
                applied_control["status"] == "active"
                and not applied_control["evidences"]
            ):
                warnings_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control is active but has no evidence attached"
                        ).format(applied_control["name"]),
                        "msgid": "appliedControlActiveNoEvidence",
                        "link": f"applied-controls/{applied_control['id']}",
                        "obj_type": "appliedcontrol",
                        "object": ac_object,
                    }
                )
            if not applied_control["reference_control"]:
                info_lst.append(
                    {
                        "msg": _(
                            "{}: Applied control has no reference control selected"
                        ).format(applied_control["name"]),
                        "msgid": "appliedControlNoReferenceControl",
                        "link": f"applied-controls/{applied_control['id']}",
                        "obj_type": "appliedcontrol",
                        "object": ac_object,
                    }
                )
        # ---

        # --- check on evidence:
        # Evidence of this audit, on the two paths RequirementAssessment.has_evidence()
        # follows: attached to a requirement assessment directly, or through one
        # of its applied controls.
        evidences = Evidence.objects.filter(
            models.Q(
                applied_controls__requirement_assessments__compliance_assessment=self
            )
            | models.Q(requirement_assessments__compliance_assessment=self)
        )
        # Evidences whose newest revision has a file or a link, in one query.
        evidence_ids_with_content = set(
            EvidenceRevision.current_with_content()
            .filter(evidence__in=evidences)
            .values_list("evidence_id", flat=True)
        )

        # Only the evidences actually reported are serialized, so the m2m
        # prefetching the helper does is paid for the broken ones alone.
        for evidence in _serialize_for_quality_check(
            evidences.exclude(id__in=evidence_ids_with_content)
            .distinct()
            .order_by("created_at")
        ):
            warnings_lst.append(
                {
                    "msg": _("{}: Evidence has no file or link uploaded").format(
                        evidence["name"]
                    ),
                    "msgid": "evidenceNoFile",
                    "link": f"evidences/{evidence['id']}",
                    "obj_type": "evidence",
                    "object": _issue_object(evidence),
                }
            )

        findings = {
            "errors": errors_lst,
            "warnings": warnings_lst,
            "info": info_lst,
            "count": sum([len(errors_lst), len(warnings_lst), len(info_lst)]),
        }
        return findings

    def _get_progress_counts(self) -> tuple[int, int]:
        """
        Return (total, assessed) counts for assessable requirements.

        "Assessed" follows the progress cascade documented on
        RequirementAssessment.progress_assessed_q.
        """

        requirements = RequirementAssessment.objects.filter(
            compliance_assessment=self, requirement__assessable=True
        )
        status_driven, result_visible = self.progress_mode_from_visibility(
            self.field_visibility,
            getattr(self.framework, "field_visibility", None)
            if self.framework_id
            else None,
        )
        min_score_fallback = 0
        if not status_driven and not result_visible:
            if self.min_score is not None:
                min_score_fallback = self.min_score
            elif self.framework_id is not None:
                min_score_fallback = self.framework.min_score
        framework_has_questions = not status_driven and self.has_questions
        if framework_has_questions:
            requirements = requirements.annotate(
                _has_questions=RequirementAssessment.has_questions_subquery(),
                _has_answers=Exists(
                    Answer.objects.filter(requirement_assessment=OuterRef("pk"))
                ),
                _has_unanswered=Exists(
                    RequirementAssessment._unanswered_answers_subquery()
                ),
            )
        assessed_filter = RequirementAssessment.progress_assessed_q(
            status_driven=status_driven,
            result_visible=result_visible,
            has_questions_annotation=framework_has_questions,
        )

        if not self.selected_implementation_groups:
            counts = requirements.aggregate(
                total=Count("id"),
                assessed=Count("id", filter=assessed_filter),
            )
            return counts["total"], counts["assessed"]

        selected_groups = set(self.selected_implementation_groups)
        total = 0
        assessed = 0
        lightweight_requirements = (
            requirements.select_related("requirement")
            .only(
                "status",
                "result",
                "score",
                "requirement_id",
                "requirement__implementation_groups",
                "requirement__min_score",
            )
            .iterator()
        )

        for requirement_assessment in lightweight_requirements:
            requirement_groups = set(
                requirement_assessment.requirement.implementation_groups or []
            )
            if selected_groups.isdisjoint(requirement_groups):
                continue

            total += 1
            if requirement_assessment.is_assessed_for_progress(
                status_driven=status_driven,
                has_questions=(
                    requirement_assessment._has_questions
                    if framework_has_questions
                    else False
                ),
                result_visible=result_visible,
                min_score_fallback=min_score_fallback,
                questionnaire_fully_answered=(
                    requirement_assessment._has_answers
                    and not requirement_assessment._has_unanswered
                    if framework_has_questions
                    else False
                ),
            ):
                assessed += 1

        return total, assessed

    @property
    def progress(self) -> int:
        total_cnt, assessed_cnt = self._get_progress_counts()
        return int((assessed_cnt / total_cnt) * 100) if total_cnt > 0 else 0

    @property
    def answers_progress(self) -> int:
        requirement_assessments = self.get_requirement_assessments(
            include_non_assessable=False
        )

        total_questions_count = 0
        answered_questions_count = 0

        for ra in requirement_assessments:
            total, answered = ra.get_visible_questions_counts()
            total_questions_count += total
            answered_questions_count += answered

        if total_questions_count > 0:
            return int((answered_questions_count / total_questions_count) * 100)
        else:
            return 0

    @property
    def has_questions(self) -> bool:
        # Use annotation if available (avoids N+1 on list views)
        annotated = getattr(self, "_has_questions", None)
        if annotated is not None:
            return annotated
        return Question.objects.filter(
            requirement_node__framework=self.framework
        ).exists()


class RequirementAssessment(AbstractBaseModel, FolderMixin, ETADueDateMixin):
    class Status(models.TextChoices):
        TODO = "to_do", _("To do")
        IN_PROGRESS = "in_progress", _("In progress")
        IN_REVIEW = "in_review", _("In review")
        DONE = "done", _("Done")

    class Result(models.TextChoices):
        NOT_ASSESSED = "not_assessed", _("Not assessed")
        PARTIALLY_COMPLIANT = "partially_compliant", _("Partially compliant")
        NON_COMPLIANT = "non_compliant", _("Non-compliant")
        COMPLIANT = "compliant", _("Compliant")
        NOT_APPLICABLE = "not_applicable", _("Not applicable")

    class ExtendedResult(models.TextChoices):
        MAJOR_NONCONFORMITY = "major_nonconformity", "Major nonconformity"
        MINOR_NONCONFORMITY = "minor_nonconformity", "Minor nonconformity"
        OBSERVATION = "observation_sensitive_point", "Observation / sensitive point"
        OPPORTUNITY_FOR_IMPROVEMENT = (
            "opportunity_for_improvement",
            "Opportunity for improvement",
        )
        GOOD_PRACTICE = "good_practice", "Good practice"

    class RespondentAlignment(models.TextChoices):
        YES = "yes", _("Yes")
        NO = "no", _("No")
        IN_PROGRESS = "in_progress", _("In progress")
        NOT_APPLICABLE = "not_applicable", _("Not applicable")

    class ReviewState(models.TextChoices):
        """Per-requirement outcome of a reviewer's pass. RESUBMITTED is what a flag
        becomes once the respondent has answered it."""

        NONE = "", _("None")
        CHANGES_REQUESTED = "changes_requested", _("Changes requested")
        RESUBMITTED = "resubmitted", _("Resubmitted")
        ACCEPTED = "accepted", _("Accepted")

    status = models.CharField(
        max_length=100,
        choices=Status.choices,
        default=Status.TODO,
        verbose_name=_("Status"),
    )
    result = models.CharField(
        max_length=64,
        choices=Result.choices,
        verbose_name=_("Result"),
        default=Result.NOT_ASSESSED,
    )
    extended_result = models.CharField(
        max_length=64,
        choices=ExtendedResult.choices,
        verbose_name="Extended Result",
        blank=True,
        null=True,
    )
    is_scored = models.BooleanField(
        default=False,
        verbose_name=_("Is scored"),
    )
    is_score_overridden = models.BooleanField(
        default=False,
        verbose_name=_("Is score overridden"),
        help_text=_(
            "When set, the score is manually pinned and no longer recomputed "
            "from the questionnaire answers."
        ),
    )
    score = models.IntegerField(
        blank=True,
        null=True,
        verbose_name=_("Score"),
    )
    documentation_score = models.IntegerField(
        blank=True, null=True, verbose_name=_("Documentation Score")
    )
    target_score = models.FloatField(
        blank=True, null=True, verbose_name=_("Target score")
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        verbose_name=_("Evidences"),
        related_name="requirement_assessments",
    )
    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    respondent_alignment = models.CharField(
        max_length=32,
        choices=RespondentAlignment.choices,
        blank=True,
        null=True,
        verbose_name=_("Respondent alignment"),
    )
    review_state = models.CharField(
        max_length=32,
        choices=ReviewState.choices,
        default=ReviewState.NONE,
        blank=True,
        verbose_name=_("Review state"),
    )
    compliance_assessment = models.ForeignKey(
        ComplianceAssessment,
        on_delete=models.CASCADE,
        verbose_name=_("Compliance assessment"),
        related_name="requirement_assessments",
    )
    requirement = models.ForeignKey(
        RequirementNode, on_delete=models.CASCADE, verbose_name=_("Requirement")
    )
    applied_controls = models.ManyToManyField(
        "AppliedControl",
        blank=True,
        verbose_name=_("Applied controls"),
        related_name="requirement_assessments",
    )
    selected = models.BooleanField(
        default=True,
        verbose_name=_("Selected"),
    )
    mapping_inference = models.JSONField(
        default=dict,
        verbose_name=_("Mapping inference"),
    )
    security_exceptions = models.ManyToManyField(
        SecurityException,
        blank=True,
        verbose_name="Security exceptions",
        related_name="requirement_assessments",
    )

    def __str__(self) -> str:
        return self.requirement.display_short

    def get_requirement_description(self) -> str:
        return get_referential_translation(
            {
                "description": self.requirement.description,
                "translations": self.requirement.translations,
            },
            "description",
        )

    def get_resolved_scoring(self) -> dict:
        """Resolve the effective score scale via the cascade Node -> CA.

        Scale bounds (min_score/max_score) cascade independently. The labels
        come from either the Node's scores_definition_ref (resolved through
        the CA's copy of scores_definition.alternatives) or the CA's default
        scale. scores_definition is returned as a bare list or None.
        """
        req = self.requirement
        ca = self.compliance_assessment

        min_score = req.min_score if req.min_score is not None else ca.min_score
        max_score = req.max_score if req.max_score is not None else ca.max_score

        # Defensive normalization: legacy data may have a bare list at the CA
        # level instead of the wrapped {"scale": [...]} form.
        if isinstance(ca.scores_definition, dict):
            ca_sd = ca.scores_definition
        elif isinstance(ca.scores_definition, list):
            ca_sd = {"scale": ca.scores_definition}
        else:
            ca_sd = {}

        if req.scores_definition_ref:
            scores_definition = ca_sd.get("alternatives", {}).get(
                req.scores_definition_ref
            )
        else:
            scores_definition = ca.get_scale_levels()
            # Inherited default may extend beyond the Node's overridden bounds.
            # Keep only entries that fall inside the resolved range (preserves
            # sparse scales like 0/25/50/75/100); drop the labels entirely if
            # nothing remains.
            if (
                isinstance(scores_definition, list)
                and min_score is not None
                and max_score is not None
            ):
                filtered = [
                    entry
                    for entry in scores_definition
                    if isinstance(entry, dict)
                    and entry.get("score") is not None
                    and min_score <= entry["score"] <= max_score
                ]
                scores_definition = filtered or None

        return {
            "min_score": min_score,
            "max_score": max_score,
            "scores_definition": scores_definition,
        }

    @property
    def is_locked(self) -> bool:
        return self.compliance_assessment.is_locked

    def infer_result(
        self, mapping: RequirementMapping, source_requirement_assessment: Self
    ) -> dict | None:
        if mapping.coverage == RequirementMapping.Coverage.FULL:
            if (
                source_requirement_assessment.compliance_assessment.min_score
                == self.compliance_assessment.min_score
                and source_requirement_assessment.compliance_assessment.max_score
                == self.compliance_assessment.max_score
            ):
                return {
                    "result": source_requirement_assessment.result,
                    "status": source_requirement_assessment.status,
                    "score": source_requirement_assessment.score,
                    "is_scored": source_requirement_assessment.is_scored,
                    "observation": source_requirement_assessment.observation,
                }
            else:
                return {
                    "result": source_requirement_assessment.result,
                    "status": source_requirement_assessment.status,
                    "observation": source_requirement_assessment.observation,
                }
        if mapping.coverage == RequirementMapping.Coverage.PARTIAL:
            if source_requirement_assessment.result in (
                RequirementAssessment.Result.COMPLIANT,
                RequirementAssessment.Result.PARTIALLY_COMPLIANT,
            ):
                return {"result": RequirementAssessment.Result.PARTIALLY_COMPLIANT}
            if (
                source_requirement_assessment.result
                == RequirementAssessment.Result.NON_COMPLIANT
            ):
                return {"result": RequirementAssessment.Result.NON_COMPLIANT}
        return {}

    def preview_suggested_applied_controls(
        self,
        *,
        selected_reference_control_ids: list | None = None,
    ) -> list[dict]:
        """Return a list of {'applied_control': AppliedControl, 'status': str}
        where status is one of 'create' (no matching AppliedControl exists yet),
        'reuse' (an AppliedControl with same folder/ref/category exists and will
        be linked), or 'linked' (already linked to this RequirementAssessment).
        AppliedControl instances may be unsaved when status == 'create'."""
        results: list[dict] = []
        if not self.compliance_assessment.requirement_matches_selected_groups(
            self.requirement
        ):
            return results
        reference_controls = list(self.requirement.reference_controls.all())
        if selected_reference_control_ids is not None:
            ids_set = {str(v) for v in selected_reference_control_ids}
            reference_controls = [
                rc for rc in reference_controls if str(rc.id) in ids_set
            ]
        if not reference_controls:
            return results
        # Single query covering every (folder, reference_control, category) combo
        # we may need, plus the RAs each candidate is linked to. Avoids 2R queries.
        ref_ids = [rc.id for rc in reference_controls]
        ac_qs = AppliedControl.objects.filter(
            folder=self.folder,
            reference_control_id__in=ref_ids,
        ).prefetch_related("requirement_assessments")
        ac_by_key: dict = {}
        linked_by_key: dict = {}
        for ac in ac_qs:
            key = (ac.reference_control_id, ac.category)
            ac_by_key.setdefault(key, ac)
            if any(ra.id == self.id for ra in ac.requirement_assessments.all()):
                # Track the actually-linked instance, not just any AC with the key.
                linked_by_key[key] = ac
        for reference_control in reference_controls:
            key = (reference_control.id, reference_control.category)
            if key in linked_by_key:
                results.append(
                    {"applied_control": linked_by_key[key], "status": "linked"}
                )
                continue
            if key in ac_by_key:
                results.append({"applied_control": ac_by_key[key], "status": "reuse"})
                continue
            results.append(
                {
                    "applied_control": AppliedControl(
                        folder=self.folder,
                        reference_control=reference_control,
                        category=reference_control.category,
                        name=reference_control.get_name_translated
                        or reference_control.ref_id,
                        ref_id=reference_control.ref_id,
                        description=reference_control.get_description_translated,
                    ),
                    "status": "create",
                }
            )
        return results

    def create_applied_controls_from_suggestions(
        self,
        *,
        dry_run: bool = False,
        selected_reference_control_ids: list | None = None,
    ) -> list[AppliedControl]:
        applied_controls: list[AppliedControl] = []
        if not self.compliance_assessment.requirement_matches_selected_groups(
            self.requirement
        ):
            return applied_controls
        reference_controls = self.requirement.reference_controls.all()
        if selected_reference_control_ids is not None:
            reference_controls = reference_controls.filter(
                id__in=selected_reference_control_ids
            )
        for reference_control in reference_controls:
            try:
                applied_control = AppliedControl.objects.filter(
                    folder=self.folder,
                    reference_control=reference_control,
                    category=reference_control.category,
                    requirement_assessments=self,
                ).first()

                if applied_control:
                    # Already linked to this requirement assessment, skip entirely so
                    # dry-run mirrors the actual creation.
                    continue

                existing_control = AppliedControl.objects.filter(
                    folder=self.folder,
                    reference_control=reference_control,
                    category=reference_control.category,
                ).first()

                if existing_control:
                    applied_control = existing_control
                else:
                    applied_control = AppliedControl(
                        folder=self.folder,
                        reference_control=reference_control,
                        category=reference_control.category,
                        name=reference_control.get_name_translated
                        or reference_control.ref_id,
                        ref_id=reference_control.ref_id,
                        description=reference_control.get_description_translated,
                    )
                    if not dry_run:
                        applied_control.save()
                        logger.info(
                            "Successfully created applied control from reference_control",
                            applied_control=applied_control,
                            reference_control=reference_control,
                        )

                applied_controls.append(applied_control)
            except Exception as e:
                logger.error(
                    "An error occurred while creating applied control from reference control",
                    reference_control=reference_control,
                    exc_info=e,
                )
                continue

        if not dry_run and applied_controls:
            saved_controls = [ac for ac in applied_controls if ac.pk]
            if saved_controls:
                self.applied_controls.add(*saved_controls)

        return applied_controls

    class Meta:
        verbose_name = _("Requirement assessment")
        verbose_name_plural = _("Requirement assessments")

    def has_evidence(self) -> bool:
        """
        Check if this requirement assessment has evidence attached,
        either directly or through its applied controls.
        """
        # Check for direct evidences or evidences through applied controls in a single query
        return Evidence.objects.filter(
            Q(requirement_assessments=self)
            | Q(applied_controls__requirement_assessments=self)
        ).exists()

    def quality_check(self) -> dict:
        """Quality findings for this requirement assessment alone.

        Same envelope as the assessment-level checks, so the API, the X-rays page
        and the workflow engine all read one shape. The audit-level check resolves
        the shared context once and calls the same rules, so a finding can never
        differ between the two surfaces.
        """
        # Same predicate the audit applies when it decides what is in scope: a
        # requirement the auditor was never asked to answer must not be judged
        # here either, or this surface would report findings the X-rays page
        # does not show.
        if not self.requirement.assessable or not (
            self.compliance_assessment.requirement_matches_selected_groups(
                self.requirement
            )
        ):
            return {"errors": [], "warnings": [], "info": [], "count": 0}

        context = _build_requirement_assessment_quality_context(
            self.compliance_assessment, requirement_assessment_ids=[self.id]
        )
        payload = {
            "id": self.id,
            "name": str(self),
            "result": self.result,
            "status": self.status,
            "applied_controls": list(context.controls.get(self.id, {})),
        }
        errors, warnings, info = _requirement_assessment_quality_findings(
            self, payload, context
        )
        return {
            "errors": errors,
            "warnings": warnings,
            "info": info,
            "count": len(errors) + len(warnings) + len(info),
        }

    def trigger_compliance_assessment_update_hooks(self):
        ComplianceAssessment.objects.filter(pk=self.compliance_assessment_id).update(
            updated_at=timezone.now()
        )

        # Defer metrics to on_commit, deduplicated per CA per transaction
        ca = self.compliance_assessment
        _defer_once("_pending_metrics_updates", ca.pk, ca.upsert_daily_metrics)

    # Audit progress — whether an assessable RA counts as assessed:
    #
    # STATUS MODE — the status field is visible on the audit (its visibility
    # IS the mode switch): only `status == done` counts, content is ignored.
    # Every assessable RA stays in the denominator.
    #
    # CONTENT MODE — status hidden; first matching branch decides:
    #   1. requirement has questions: every question answered, whether or not
    #      it computes anything. Two complementary signals: the carriers
    #      (result set by the result-driven path, or score committed by the
    #      complete-questionnaire discipline in recompute_assessment — both
    #      resolve conditional visibility at write time) OR every seeded
    #      Answer row non-empty (covers informational questionnaires that
    #      compute neither result nor score, e.g. a profiling section).
    #      KNOWN GAP: the "all rows non-empty" signal is visibility-blind
    #      (SQL cannot evaluate depends_on), so a questionnaire that is BOTH
    #      informational AND conditional keeps empty hidden rows and never
    #      fires this signal; with no carrier either, such an RA stays
    #      uncounted until a result/status is set. Shipped libraries don't
    #      hit this (their conditional questions compute). Closing it fully
    #      needs a persisted completion flag (rejected) or write-time answer
    #      cleanup (out of scope).
    #   2. result visible on the audit: result set
    #   3. score-only audit: not applicable (the applicability toggle sets it
    #      and no score follows), or score strictly above the resolved minimum
    #      (requirement override, then audit, then framework). The scoring
    #      toggle pre-fills scores at that minimum, so a score left at min is
    #      indistinguishable from an untouched one and must not count.
    # `progress_assessed_q` and `is_assessed_for_progress` are the SQL and
    # Python forms of the same rules and MUST stay in sync. Both operate on
    # scalar fields only: answer/visibility resolution happens at write time.

    @classmethod
    def has_questions_subquery(cls) -> Exists:
        """Per-RA `Exists` for annotating `_has_questions` on RA querysets."""
        return Exists(
            Question.objects.filter(requirement_node_id=OuterRef("requirement_id"))
        )

    @classmethod
    def progress_assessed_q(
        cls,
        *,
        status_driven: bool,
        result_visible: bool,
        has_questions_annotation: bool,
    ) -> Q:
        """Filter for RAs counting as assessed in audit progress.

        `status_driven` is the audit-level mode switch (status field visible
        to the auditor); when True the other parameters are irrelevant.
        In content mode, when `has_questions_annotation` is True the queryset
        must be annotated with `_has_questions` (see `has_questions_subquery`)
        plus `_has_answers` and `_has_unanswered` (see
        `_unanswered_answers_subquery`); pass False when the audit's framework
        has no questions to skip that branch entirely. The score branch
        resolves the minimum per row, so the filter works across audits in a
        single GROUP BY.
        """
        if status_driven:
            return Q(status=cls.Status.DONE)
        result_assessed = ~Q(result=cls.Result.NOT_ASSESSED)
        score_assessed = Q(score__isnull=False)
        score_progressed = Q(
            score__gt=Coalesce(
                F("requirement__min_score"),
                F("compliance_assessment__min_score"),
                F("compliance_assessment__framework__min_score"),
                Value(0),
            )
        )
        content = (
            result_assessed
            if result_visible
            else Q(result=cls.Result.NOT_APPLICABLE) | score_progressed
        )
        if has_questions_annotation:
            # A question counts whether or not it computes anything: fully
            # answered seeded rows complete the carriers for informational
            # questionnaires. The _has_answers guard keeps unseeded legacy
            # RAs out. Annotations (not inline Exists) because correlated
            # OuterRefs cannot resolve inside grouped aggregates.
            fully_answered = Q(_has_answers=True) & Q(_has_unanswered=False)
            content = (
                Q(_has_questions=True)
                & (result_assessed | score_assessed | fully_answered)
            ) | (Q(_has_questions=False) & content)
        return content

    @staticmethod
    def _unanswered_answers_subquery():
        """Empty seeded Answer rows of an RA (no choice, no non-empty value) —
        same emptiness semantics as `_build_answer_context`."""
        return Answer.objects.filter(
            requirement_assessment=OuterRef("pk"),
            selected_choices__isnull=True,
        ).filter(Answer.empty_value_q())

    @staticmethod
    def progress_assessed_scalar(
        status,
        result,
        score,
        requirement_min_score,
        *,
        status_driven: bool,
        has_questions: bool,
        result_visible: bool,
        min_score_fallback: int = 0,
        questionnaire_fully_answered: bool = False,
    ) -> bool:
        """In-memory form of `progress_assessed_q`, on raw scalar values so
        `.values()` rows work too.

        `min_score_fallback` is the audit-level resolved minimum (audit
        min_score, else framework's); `requirement_min_score` takes
        precedence when set. `questionnaire_fully_answered` is the
        answers-based signal of the questions branch (every seeded Answer row
        non-empty), which callers on question frameworks must compute (see
        `_unanswered_answers_subquery`).
        """
        if status_driven:
            return status == RequirementAssessment.Status.DONE
        result_assessed = result != RequirementAssessment.Result.NOT_ASSESSED
        score_assessed = score is not None
        if has_questions:
            return result_assessed or score_assessed or questionnaire_fully_answered
        if result_visible:
            return result_assessed
        if result == RequirementAssessment.Result.NOT_APPLICABLE:
            return True
        resolved_min = (
            requirement_min_score
            if requirement_min_score is not None
            else min_score_fallback
        )
        return score is not None and score > resolved_min

    def is_assessed_for_progress(
        self,
        *,
        status_driven: bool,
        has_questions: bool,
        result_visible: bool,
        min_score_fallback: int = 0,
        questionnaire_fully_answered: bool = False,
    ) -> bool:
        """Instance form of `progress_assessed_scalar` (requirement must be
        loaded)."""
        return self.progress_assessed_scalar(
            self.status,
            self.result,
            self.score,
            self.requirement.min_score,
            status_driven=status_driven,
            has_questions=has_questions,
            result_visible=result_visible,
            min_score_fallback=min_score_fallback,
            questionnaire_fully_answered=questionnaire_fully_answered,
        )

    def get_visible_questions_counts(self) -> tuple[int, int]:
        """Return (visible_questions_count, answered_visible_questions_count) for this assessment."""
        # Use prefetched objects if available
        questions_qs = self.requirement.questions.all()
        answers_qs = self.answers.all()

        # Build lookup for answered questions and their values
        _, answers_by_urn, questions_by_urn, has_answer_by_qid = _build_answer_context(
            questions_qs, answers_qs
        )

        visible_questions = 0
        answered_visible_questions = 0

        for question in questions_qs:
            if not _is_question_visible(question, answers_by_urn, questions_by_urn):
                continue

            visible_questions += 1
            if has_answer_by_qid.get(question.id):
                answered_visible_questions += 1

        return visible_questions, answered_visible_questions

    def recompute_assessment(self):
        """
        Recalculates score, result and is_scored from current Answer objects.
        Does NOT save the model.
        """
        questions_qs = self.requirement.questions.prefetch_related("choices").all()
        if not questions_qs.exists():
            return

        answers_qs = (
            self.answers.select_related("question")
            .prefetch_related("selected_choices")
            .all()
        )

        # Build lookup: question_id → set of selected choice PKs
        (
            selected_choice_pks_by_qid,
            answers_by_urn,
            questions_by_urn,
            has_answer_by_qid,
        ) = _build_answer_context(questions_qs, answers_qs)

        total_score = 0
        total_weight = 0
        # Reachable range of the visible scored questions, weighted and not: the
        # weighted SUM is projected from the former onto the latter.
        weighted_lo = weighted_hi = 0
        unweighted_lo = unweighted_hi = 0
        scoring = self.get_resolved_scoring()
        min_score = scoring["min_score"] if scoring["min_score"] is not None else 0
        max_score = scoring["max_score"] if scoring["max_score"] is not None else 100
        results = []
        question_results = []
        visible_questions = 0
        answered_visible_questions = 0
        is_score_computed = False
        # Tracks whether the requirement is configured to drive `result` from
        # questionnaire answers (i.e. at least one choice carries a resolvable
        # `compute_result`). Set inline during the question pass below.
        is_result_driven = False

        # Determine aggregation method
        scores_def = self.compliance_assessment.scores_definition
        aggregation = None
        if isinstance(scores_def, dict):
            candidate = scores_def.get("aggregation")
            if candidate in ("sum", "mean"):
                aggregation = candidate
        if not aggregation:
            if (
                self.compliance_assessment.score_calculation_method
                == ComplianceAssessment.CalculationMethod.SUM
            ):
                aggregation = "sum"
            else:
                aggregation = "mean"

        for question in questions_qs:
            choices = list(question.choices.all())
            # Detect result-driven capability across ALL choices (selection /
            # visibility agnostic). Short-circuits across questions once set.
            if not is_result_driven:
                for choice in choices:
                    if choice.compute_result is None:
                        continue
                    if resolve_compute_result(choice.compute_result) is not None:
                        is_result_driven = True
                        break

            if not _is_question_visible(question, answers_by_urn, questions_by_urn):
                continue

            # Free-text questions are informational: they have no choices and can be anything,
            # so it does not make very much sense to take them into account. Skip them out.
            # (They still count as unanswered in progress see get_visible_questions_counts.)
            if question.type == Question.Type.TEXT:
                continue

            visible_questions += 1

            # A negative weight has no defined meaning; treat it as 0.
            weight = max(question.weight, 0)
            scores = [c.add_score for c in choices if c.add_score is not None]
            if scores:
                lo, hi = question_score_bounds(
                    [c.add_score or 0 for c in choices],
                    question.type == Question.Type.MULTIPLE_CHOICE,
                )
                unweighted_lo += lo
                unweighted_hi += hi
                weighted_lo += lo * weight
                weighted_hi += hi * weight

            if not has_answer_by_qid.get(question.id):
                continue

            answered_visible_questions += 1

            selected_pks = selected_choice_pks_by_qid.get(question.id, set())
            selected_results = []
            choice_results = []
            for choice in choices:
                choice_results.append(choice.compute_result)
                if choice.id in selected_pks:
                    if choice.add_score is not None:
                        is_score_computed = True
                        total_score += choice.add_score * weight
                        total_weight += weight

                    if choice.compute_result is not None:
                        resolved_cr = resolve_compute_result(choice.compute_result)
                        if resolved_cr is not None:
                            results.append(resolved_cr)
                            selected_results.append(resolved_cr)

            # Tiered aggregation needs to know which tier the question states,
            # not just what was answered, so it can tell "every Achieved
            # statement holds" from "some of them do".
            question_results.append(
                (resolve_result_tier(choice_results), selected_results)
            )

        # A score is only committed once every visible question has an answer:
        # a committed score marks the RA as assessed in the progress cascade,
        # so a partially answered questionnaire must not produce one.
        questionnaire_complete = (
            visible_questions > 0 and answered_visible_questions == visible_questions
        )
        if is_score_computed and questionnaire_complete:
            if aggregation == "mean" and total_weight > 0:
                computed_score = total_score / total_weight
            elif aggregation == "sum":
                computed_score = project_weighted_sum(
                    total_score, weighted_lo, weighted_hi, unweighted_lo, unweighted_hi
                )
            else:
                computed_score = total_score
            new_score = max(min(int(computed_score), max_score), min_score)
        else:
            new_score = None
        new_is_scored = is_score_computed and questionnaire_complete

        # `is_result_driven` was set inline during the question pass: True iff
        # at least one choice carries a resolvable `compute_result`. For
        # score-only questionnaires (or only-unresolvable values), we must NOT
        # touch self.result, otherwise a manually-set result would be silently
        # reset to NOT_ASSESSED on every recompute.
        new_result = self.result
        if is_result_driven:
            tiered = (
                self.requirement.framework.result_aggregation
                == Framework.ResultAggregation.TIERED_ALL
            )
            if visible_questions == 0:
                new_result = self.Result.NOT_APPLICABLE
            elif answered_visible_questions < visible_questions:
                new_result = self.Result.NOT_ASSESSED
            elif not results and not tiered:
                new_result = self.Result.NOT_ASSESSED
            else:
                if tiered:
                    aggregated = aggregate_tiered_results(question_results)
                else:
                    aggregated = aggregate_compute_results(results)
                result_map = {
                    "compliant": self.Result.COMPLIANT,
                    "partially_compliant": self.Result.PARTIALLY_COMPLIANT,
                    "non_compliant": self.Result.NON_COMPLIANT,
                    "not_applicable": self.Result.NOT_APPLICABLE,
                }
                new_result = result_map.get(aggregated, self.Result.NOT_ASSESSED)

        # Override pins score and is_scored; result still follows answers.
        if not self.is_score_overridden:
            self.score = new_score
            self.is_scored = new_is_scored
        self.result = new_result

    def compute_score_and_result(self):
        self.recompute_assessment()
        # Atomic update and save
        self.save(update_fields=["score", "result", "is_scored"])

    _CEL_RELEVANT_FIELDS = frozenset(
        {"score", "documentation_score", "is_scored", "result", "status"}
    )

    @classmethod
    def from_db(cls, db, field_names, values, *, fetch_mode=None):
        instance = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        instance._loaded_cel_values = {
            f: getattr(instance, f)
            for f in cls._CEL_RELEVANT_FIELDS
            if f in field_names
        }
        return instance

    def _get_cel_relevant_changed_fields(self) -> set[str]:
        old = getattr(self, "_loaded_cel_values", None)
        if old is None:
            return set()
        return {f for f in self._CEL_RELEVANT_FIELDS if getattr(self, f) != old.get(f)}

    def _defer_cel_evaluation(self):
        defer_outcome_evaluation(self.compliance_assessment_id)

    def save(self, *args, **kwargs) -> None:
        update_fields = kwargs.get("update_fields")
        cel_fields_touched = True
        if update_fields is not None:
            cel_fields_touched = bool(self._CEL_RELEVANT_FIELDS & set(update_fields))

        cel_changed = (
            self._get_cel_relevant_changed_fields() if cel_fields_touched else set()
        )

        super().save(*args, **kwargs)
        self.trigger_compliance_assessment_update_hooks()

        if cel_changed:
            self._defer_cel_evaluation()


class RequirementAssignment(AbstractBaseModel, FolderMixin):
    """
    Represents an assignment of a group of requirement assessments to one or multiple actors.
    Used to delegate audit work within a compliance assessment to specific users or teams.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        IN_PROGRESS = "in_progress", _("In Progress")
        SUBMITTED = "submitted", _("Submitted")
        CLOSED = "closed", _("Closed")
        CHANGES_REQUESTED = "changes_requested", _("Changes Requested")

    # Not the declaration order: "changes requested" is back with the respondent.
    # Shared so the reported status and the sort order cannot drift.
    WORKFLOW_ORDER = [
        Status.DRAFT,
        Status.IN_PROGRESS,
        Status.CHANGES_REQUESTED,
        Status.SUBMITTED,
        Status.CLOSED,
    ]

    compliance_assessment = models.ForeignKey(
        ComplianceAssessment,
        on_delete=models.CASCADE,
        related_name="requirement_assignments",
        verbose_name=_("Compliance Assessment"),
    )
    actor = models.ManyToManyField(
        "Actor",
        related_name="requirement_assignments",
        verbose_name=_("Assigned To"),
    )
    requirement_assessments = models.ManyToManyField(
        RequirementAssessment,
        related_name="assignments",
        verbose_name=_("Requirement Assessments"),
        blank=True,
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )
    last_sent_at = models.DateTimeField(
        null=True, blank=True, editable=False, verbose_name=_("Last sent at")
    )

    class Meta:
        permissions = [
            (
                "transition_requirementassignment",
                "Can transition requirement assignment status",
            )
        ]
        verbose_name = _("Requirement Assignment")
        verbose_name_plural = _("Requirement Assignments")
        ordering = ["created_at"]

    def __str__(self) -> str:
        actors = ", ".join(str(a) for a in self.actor.all())
        return f"{self.compliance_assessment} - v{self.compliance_assessment.version}:{actors}"

    @property
    def last_submission(self):
        """The respondent's latest hand-back, if any. Reopening a closed round also
        records a "submitted" event, but that one is the reviewer's."""
        events = list(self.events.all())
        for event, previous in zip(events, [*events[1:], None]):
            reopened = previous and previous.event_type == self.Status.CLOSED
            if event.event_type == self.Status.SUBMITTED and not reopened:
                return event
        return None

    def get_visible_requirement_assessments(self, hidden_urns=None, lightweight=False):
        """Assigned requirement assessments in the audit scope and not hidden."""
        if hidden_urns is None:
            from core.cel_service import build_cel_context

            _ctx, hidden_urns = build_cel_context(self.compliance_assessment)
        return [
            ra
            for ra in self.compliance_assessment.get_requirement_assessments(
                include_non_assessable=True, lightweight=lightweight, assignment=self
            )
            if ra.requirement.urn not in hidden_urns
        ]


class RequirementAssignmentEvent(AbstractBaseModel, FolderMixin):
    assignment = models.ForeignKey(
        RequirementAssignment,
        on_delete=models.CASCADE,
        related_name="events",
    )
    event_type = models.CharField(
        max_length=50,
        choices=RequirementAssignment.Status.choices,
        verbose_name=_("Event type"),
    )
    event_actor = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        verbose_name=_("Event actor"),
    )
    event_notes = models.TextField(
        max_length=2000,
        null=True,
        blank=True,
        verbose_name=_("Event notes"),
    )

    class Meta:
        verbose_name = _("Requirement assignment event")
        verbose_name_plural = _("Requirement assignment events")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.assignment} - {self.event_type} - {self.created_at.strftime('%Y-%m-%d %H:%M')}"


class ProducedObjectLink(AbstractBaseModel):
    """Which thing caused which other thing to exist.

    A table rather than a JSON list on the source: `JSONField.contains` is unsupported on
    SQLite, so the reverse lookup would have been a scan.
    """

    # Both ends are generic, so there is no FK to scope on. Reachable only through the
    # objects it links, which carry their own folder.
    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    source_content_type = models.ForeignKey(
        "contenttypes.ContentType",
        on_delete=models.CASCADE,
        related_name="produced_links_as_source",
    )
    source_object_id = models.UUIDField()
    content_type = models.ForeignKey(
        "contenttypes.ContentType",
        on_delete=models.CASCADE,
        related_name="produced_links_as_target",
    )
    object_id = models.UUIDField()
    source = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("What performed the creation, e.g. the workflow that ran."),
    )

    source_object = GenericForeignKey("source_content_type", "source_object_id")
    target_object = GenericForeignKey("content_type", "object_id")

    class Meta:
        verbose_name = _("Produced object link")
        verbose_name_plural = _("Produced object links")
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "source_content_type",
                    "source_object_id",
                    "content_type",
                    "object_id",
                ],
                name="unique_produced_object_link",
            )
        ]
        indexes = [
            models.Index(fields=["source_content_type", "source_object_id"]),
            models.Index(fields=["content_type", "object_id"]),
        ]

    def __str__(self):
        return f"{self.source_object} -> {self.target_object}"

    @classmethod
    def record(cls, source, target, source_label: str = "") -> bool:
        """Idempotent on the pair; True when the link was new."""
        from django.contrib.contenttypes.models import ContentType

        _link, created = cls.objects.get_or_create(
            source_content_type=ContentType.objects.get_for_model(source),
            source_object_id=source.pk,
            content_type=ContentType.objects.get_for_model(target),
            object_id=target.pk,
            defaults={"source": source_label},
        )
        return created

    @classmethod
    def produced_by(cls, target):
        """What caused `target` to exist."""
        from django.contrib.contenttypes.models import ContentType

        return cls.objects.filter(
            content_type=ContentType.objects.get_for_model(target),
            object_id=target.pk,
        ).select_related("source_content_type")

    @classmethod
    def produced_from(cls, source):
        from django.contrib.contenttypes.models import ContentType

        return cls.objects.filter(
            source_content_type=ContentType.objects.get_for_model(source),
            source_object_id=source.pk,
        ).select_related("content_type")

    def describe(self, obj) -> dict:
        """A row the UI can render and link."""
        if obj is None:
            return {}
        ref_id = getattr(obj, "ref_id", "") or ""
        name = str(getattr(obj, "name", "") or obj)
        return {
            "model": obj._meta.model_name,
            "id": str(obj.pk),
            "ref_id": ref_id,
            "name": name,
            # `str` is what every generic renderer in the frontend already looks for.
            "str": f"{ref_id} - {name}" if ref_id else name,
            "at": self.created_at.isoformat() if self.created_at else None,
            "source": self.source,
        }


def _uuid_or_text(value) -> str:
    """A UUID in its canonical (lowercase) form, anything else as text: the same
    id sent in another case is the same id."""
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return str(value)


class QuickFormResponse(
    NameDescriptionMixin, ETADueDateMixin, FolderMixin, AbstractBaseModel
):
    """One filled instance of a QuickForm. Owns its Answer rows directly
    (there is no per-page state). Regular RBAC applies: respondents are an
    informational list plus the notification audience, never a grant."""

    class Status(models.TextChoices):
        # `draft` rather than `in_progress`: the reviewer has an in-progress phase
        # too (`in_review`), and one word cannot mean both in a state machine.
        DRAFT = "draft", _("Draft")
        SUBMITTED = "submitted", _("Submitted")
        IN_REVIEW = "in_review", _("In review")
        CLOSED = "closed", _("Closed")

    class Resolution(models.TextChoices):
        """How a closed request ended. Status says where it is; this says how it
        finished, so the three terminal outcomes do not become three statuses that
        behave identically — and so the queue is reportable."""

        ACCEPTED = "accepted", _("Accepted")
        REJECTED = "rejected", _("Rejected")
        DROPPED = "dropped", _("Dropped")
        AUTO = "auto", _("Closed automatically")

    quick_form = models.ForeignKey(
        QuickForm,
        on_delete=models.PROTECT,
        related_name="responses",
        verbose_name=_("Quick form"),
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name=_("Status"),
    )
    resolution = models.CharField(
        max_length=20,
        choices=Resolution.choices,
        blank=True,
        default="",
        verbose_name=_("Resolution"),
    )
    assignee = models.ForeignKey(
        "core.Actor",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="quick_form_responses_as_assignee",
        verbose_name=_("Assignee"),
        help_text=_(
            "The reviewer who picked this up. `reviewers` is the pool and may be a "
            "team; this is the one person working it."
        ),
    )
    cloned_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clones",
        verbose_name=_("Cloned from"),
    )
    # GFKs do not cascade; this cleans up the source half on delete.
    produced_links = GenericRelation(
        "core.ProducedObjectLink",
        content_type_field="source_content_type",
        object_id_field="source_object_id",
    )
    decided_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="quick_form_responses_decided",
        verbose_name=_("Decided by"),
        help_text=_(
            "Who closed this request. `assignee` is who picked it up and is optional; "
            "this is who actually rendered the verdict, which is what a produced record "
            "needs as its approver."
        ),
    )
    respondents = models.ManyToManyField(
        "core.Actor",
        blank=True,
        related_name="quick_form_responses_as_respondent",
        verbose_name=_("Respondents"),
    )
    reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        related_name="quick_form_responses_as_reviewer",
        verbose_name=_("Reviewers"),
    )
    computed_outcome = models.JSONField(
        blank=True, null=True, verbose_name=_("Computed outcome")
    )
    # Results of the `kind: number` rules, {ref_id: number}. Kept apart from
    # `computed_outcome`, whose every key reads as a classification that fired.
    computed_values = models.JSONField(
        blank=True, null=True, verbose_name=_("Computed values")
    )
    # The facts the pages showed, frozen on submit; null while live.
    facts_snapshot = models.JSONField(
        blank=True, null=True, verbose_name=_("Facts snapshot")
    )
    # What the response is about, read from the form's subject question. Generic
    # because entity is the first subject type, not the only one.
    subject_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Subject type"),
    )
    subject_object_id = models.UUIDField(
        null=True, blank=True, verbose_name=_("Subject")
    )
    subject = GenericForeignKey("subject_content_type", "subject_object_id")
    # Started from the object itself ("Assess tier"): the subject answer is
    # fixed, so the assessment cannot drift to another object mid-way.
    subject_locked = models.BooleanField(
        default=False, verbose_name=_("Subject locked")
    )
    # Denormalized mirror of the fired outcome ref_ids, comma-joined and sorted.
    # `computed_outcome` is a JSON blob: the API cannot filter it and the workflow
    # engine only filters concrete columns, so routing and reporting need this.
    outcome_refs = models.TextField(
        blank=True, default="", verbose_name=_("Outcome refs")
    )
    score = models.FloatField(blank=True, null=True, verbose_name=_("Score"))
    started_at = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Started at")
    )
    submitted_at = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Submitted at")
    )
    observation = models.TextField(blank=True, null=True, verbose_name=_("Observation"))
    ref_id = models.CharField(
        max_length=32,
        null=True,
        blank=True,
        unique=True,
        verbose_name=_("Reference ID"),
    )
    # Who pressed submit, as opposed to who created the row. Load-bearing for
    # traceability and for keeping a submitter out of their own reviewer set.
    publication = models.ForeignKey(
        "QuickFormPublication",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="responses",
        verbose_name=_("Publication"),
        help_text=_("Set when the response was filed through a published entry point."),
    )
    submitted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_quick_form_responses",
        verbose_name=_("Submitted by"),
    )

    # Intake records repeat by nature: many people file "Request a derogation"
    # against the same form. Uniqueness belongs on the generated reference, as on
    # Incident — never on (name, quick_form).
    fields_to_check = ["ref_id"]

    def is_deletable(self, user=None) -> bool:
        """A draft can be deleted by whoever holds it. A submitted or in-review
        request cannot: it is abandoned by dropping it, which leaves a record.

        An administrator may delete any request, e.g. to clean up test answers;
        nobody else may erase a submitted, in-review or closed one. Without a user
        this returns the conservative answer, which is what the UI shows when it
        does not know who is asking.
        """
        if self.status == self.Status.DRAFT:
            return True
        return user is not None and user.is_admin()

    class Meta:
        verbose_name = _("Quick form response")
        verbose_name_plural = _("Quick form responses")
        indexes = [
            models.Index(
                fields=["subject_content_type", "subject_object_id"],
                name="qf_response_subject_idx",
            )
        ]
        permissions = [
            (
                "approve_quickformresponse",
                "Can decide on a request (close, send back, take in review)",
            )
        ]

    def record_produced_object(self, obj, source: str = "") -> bool:
        """Idempotent on the pair, so a retry cannot double-count. True when new."""
        return ProducedObjectLink.record(self, obj, source_label=source)

    @property
    def produced_objects(self) -> list[dict]:
        """What this request caused to exist, newest last."""
        return [
            link.describe(link.target_object)
            for link in ProducedObjectLink.produced_from(self).order_by("created_at")
            if link.target_object is not None
        ]

    @property
    def awaiting_conversion(self) -> bool:
        """Accepted but produced nothing — an engine that is down is absent, not loud."""
        return (
            self.status == self.Status.CLOSED
            and self.resolution == self.Resolution.ACCEPTED
            and not ProducedObjectLink.produced_from(self).exists()
        )

    def is_requester(self, user) -> bool:
        """Whoever is on the asking side.

        `submitted_by` not `created_by`: clone and reassign move authorship. A draft with
        neither submitter nor respondent is unclaimed and belongs to whoever can reach it.
        """
        if self.submitted_by_id == user.id:
            return True
        # Same actor set as `_own_response`: whoever may fill it is on the asking side.
        if self.respondents.filter(
            pk__in=[a.pk for a in Actor.get_all_for_user(user)]
        ).exists():
            return True
        return self.submitted_by_id is None and not self.respondents.exists()

    def get_default_ref_id(self) -> str:
        """Next free reference for this form's prefix (DER.000001, DER.000002...)."""
        prefix = self.quick_form.resolved_ref_id_prefix
        last = (
            QuickFormResponse.objects.filter(ref_id__startswith=f"{prefix}.")
            .order_by("-ref_id")
            .values_list("ref_id", flat=True)
            .first()
        )
        suffix = 0
        if last:
            try:
                suffix = int(last.split(".")[1])
            except IndexError, ValueError:
                suffix = 0
        return f"{prefix}.{suffix + 1:06d}"

    def save(self, *args, **kwargs):
        # Mint the reference on creation only: later saves pass update_fields and
        # would not persist it anyway. Retry on the unique collision two
        # concurrent submissions can produce. Mirrors ValidationFlow.save.
        from django.db import IntegrityError

        if self._state.adding and not self.ref_id:
            for attempt in range(3):
                self.ref_id = self.get_default_ref_id()
                try:
                    with transaction.atomic():
                        super().save(*args, **kwargs)
                        return
                except IntegrityError:
                    if attempt == 2:
                        raise
                    self.ref_id = None
        super().save(*args, **kwargs)

    def refresh_title_from_answers(self) -> None:
        """Name the response after the answer to the form's title question.

        Applied while the response is still being filled, so the title tracks the
        answer; a submitted response keeps the name it was submitted with. Does
        nothing when the form nominates no title question.
        """
        urn = self.quick_form.title_question_urn
        if not urn or self.status != self.Status.DRAFT:
            return
        answer = (
            Answer.objects.filter(response=self, question__urn=urn)
            .values_list("value", flat=True)
            .first()
        )
        title = str(answer).strip() if isinstance(answer, str) else ""
        if title and title != self.name:
            # `.update()` skips validation, so the width has to come from the column.
            limit = self._meta.get_field("name").max_length
            QuickFormResponse.objects.filter(pk=self.pk).update(name=title[:limit])
            self.name = title[:limit]

    def subject_question(self):
        """The form's subject question when it is a single-object reference to a
        referenceable model, else None."""
        from core.object_references import REFERENCEABLE

        urn = self.quick_form.subject_question_urn
        if not urn:
            return None
        question = Question.objects.filter(
            page__quick_form_id=self.quick_form_id, urn__iexact=urn
        ).first()
        if question is None or question.type != Question.Type.OBJECT_REFERENCE:
            return None
        config = question.config if isinstance(question.config, dict) else {}
        if config.get("multiple") or config.get("model") not in REFERENCEABLE:
            return None
        return question

    def subject_summary(self, user=None, labels: dict | None = None) -> dict | None:
        """What the response is about, as {id, model, str}. The label is filled in
        only for a caller who may view that object, like answer labels. A list
        passes `labels` from `subject_labels`, so a row costs no query."""
        from django.contrib.contenttypes.models import ContentType

        from core.object_references import REFERENCEABLE

        if not self.subject_content_type_id or not self.subject_object_id:
            return None
        model_class = ContentType.objects.get_for_id(
            self.subject_content_type_id
        ).model_class()
        label = model_class._meta.label if model_class else ""
        if labels is None:
            labels = QuickFormResponse.subject_labels([self], user)
        return {
            "id": str(self.subject_object_id),
            "model": next(
                (k for k, v in REFERENCEABLE.items() if v["model"] == label), None
            ),
            "str": labels.get((self.subject_content_type_id, self.subject_object_id)),
        }

    @staticmethod
    def subject_labels(responses, user) -> dict:
        """{(content type id, object id): label} for the subjects of `responses`
        that `user` may view: one permission lookup and one query per model."""
        from collections import defaultdict

        from django.contrib.contenttypes.models import ContentType

        from iam.models import RoleAssignment

        if user is None or not user.is_authenticated:
            return {}
        ids_by_type = defaultdict(set)
        for response in responses:
            if response.subject_content_type_id and response.subject_object_id:
                ids_by_type[response.subject_content_type_id].add(
                    response.subject_object_id
                )
        labels = {}
        for type_id, ids in ids_by_type.items():
            model_class = ContentType.objects.get_for_id(type_id).model_class()
            if model_class is None:
                continue
            viewable = RoleAssignment.get_viewable_object_ids(user, model_class)
            for target in model_class.objects.filter(pk__in=ids).filter(
                pk__in=viewable
            ):
                labels[(type_id, target.pk)] = str(target)
        return labels

    def changes_locked_subject(self, answers: dict) -> bool:
        """Whether `answers` would point a locked response at another object.
        Re-sending the current subject is not a change."""
        if not self.subject_locked or not isinstance(answers, dict):
            return False
        urn = (self.quick_form.subject_question_urn or "").lower()
        for key, value in answers.items():
            if str(key).lower() != urn:
                continue
            ids = value if isinstance(value, list) else [value]
            if {_uuid_or_text(v) for v in ids if v} != {str(self.subject_object_id)}:
                return True
        return False

    def refresh_subject_from_answers(self) -> None:
        """Point the response at the object its subject question names.

        Locked once closed, or when started about an object: a response keeps
        the subject it was decided, or started, about. The id was checked as
        reachable when the answer was written.
        """
        from core.object_references import REFERENCEABLE

        if self.status == self.Status.CLOSED or (
            self.subject_locked and self.subject_object_id
        ):
            return
        question = self.subject_question()
        if question is None:
            return
        value = (
            Answer.objects.filter(response=self, question=question)
            .values_list("value", flat=True)
            .first()
        )
        ids = value if isinstance(value, list) else []
        subject_id = str(ids[0]) if len(ids) == 1 else None
        content_type = (
            ContentType.objects.get_for_model(
                apps.get_model(REFERENCEABLE[question.config["model"]]["model"])
            )
            if subject_id
            else None
        )
        current = (
            self.subject_content_type_id,
            str(self.subject_object_id) if self.subject_object_id else None,
        )
        wanted = (content_type.id if content_type else None, subject_id)
        if current == wanted:
            return
        QuickFormResponse.objects.filter(pk=self.pk).update(
            subject_content_type=content_type, subject_object_id=subject_id
        )
        self.subject_content_type = content_type
        self.subject_object_id = subject_id

    def get_questions(self):
        """Return the questions this response is made of: those still in the
        form, and the removed ones it already holds an answer row for.

        A question removed from the library stays in the records that hold it
        and never reaches the others, whatever their status.
        """
        # Subquery, not a join on `given_answers`, to avoid the distinct() it forces.
        return Question.objects.filter(page__quick_form_id=self.quick_form_id).filter(
            Q(is_removed=False)
            | Q(pk__in=Answer.objects.filter(response=self).values("question_id"))
        )

    def get_pages(self):
        """Return the pages this response is made of: those still in the form,
        and the removed ones holding one of its questions."""
        return (
            QuickFormPage.objects.filter(quick_form_id=self.quick_form_id)
            .filter(Q(is_removed=False) | Q(questions__in=self.get_questions()))
            .distinct()
        )

    def list_progress(self) -> dict[str, int]:
        """Return the answered and total question counts of a list row.

        Cheap: page visibility and `depends_on` are ignored, the content endpoint
        carries the exact figures.
        """
        return {
            "answered_count": self.answers.filter(Answer.answered_q())
            .distinct()
            .count(),
            "total_count": self.get_questions().count(),
        }

    def seed_answers(self) -> None:
        """One empty Answer per question still in the form, like audits do at
        creation, so progress counting and the renderer see every question.

        Every way of starting a response ends here, inside its transaction, and a
        domain import does not: the one place that refuses a disabled form."""
        from rest_framework.exceptions import ValidationError as APIValidationError

        if not self.quick_form.enabled:
            raise APIValidationError({"error": "quickFormDisabled"})
        existing = set(self.answers.values_list("question_id", flat=True))
        answers = [
            Answer(response=self, question=question, folder_id=self.folder_id)
            for question in Question.objects.filter(
                page__quick_form=self.quick_form, is_removed=False
            )
            if question.id not in existing
        ]
        if answers:
            Answer.objects.bulk_create(answers, batch_size=1000)

    def recompute(self) -> None:
        """Re-evaluate page visibility, completion, score and outcomes from the
        current answers. Called after every answer write (deferred once per
        transaction) and after a library update touched the form."""
        from core.cel_service import evaluate_quick_form

        evaluate_quick_form(self)

    def __str__(self) -> str:
        return self.name


class AnswerAttachment(AbstractBaseModel, FolderMixin):
    """A file someone attached while answering a question.

    Hangs off `Answer`, which already carries the XOR parent, so this serves both a
    quick form request and an audit questionnaire without knowing the difference.

    Deliberately not an `Evidence`. Evidence is folder-scoped and governed, and the
    people who answer questions — a requester, an auditee — usually hold no
    permission on the folder the answer lives in. Uploading is cheap and reversible;
    promoting to Evidence is a reviewer's act, recorded in `promoted_to`.
    """

    answer = models.ForeignKey(
        "Answer",
        on_delete=models.CASCADE,
        related_name="attachments",
        verbose_name=_("Answer"),
    )
    file = models.FileField(upload_to="answer_attachments", verbose_name=_("File"))
    filename = models.CharField(max_length=255, verbose_name=_("File name"))
    size = models.PositiveIntegerField(default=0, verbose_name=_("Size"))
    mime_type = models.CharField(max_length=127, blank=True, default="")
    #: sha256 of the bytes. Stored from the start so the evidence de-duplication
    #: work has something to match on when batch promotion arrives.
    file_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="answer_attachments",
        verbose_name=_("Uploaded by"),
    )
    promoted_to = models.ForeignKey(
        "Evidence",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="promoted_from_answers",
        verbose_name=_("Promoted to evidence"),
    )

    class Meta:
        ordering = ["created_at"]
        verbose_name = _("Answer attachment")
        verbose_name_plural = _("Answer attachments")

    def __str__(self) -> str:
        return self.filename


class QuickFormApplication(AbstractBaseModel, FolderMixin):
    """One write an accepted response made through an `on_accept` target: what
    it changed, where, from what to what, and who accepted it."""

    response = models.ForeignKey(
        "QuickFormResponse",
        on_delete=models.CASCADE,
        related_name="applications",
        verbose_name=_("Quick form response"),
    )
    target = models.CharField(max_length=100, verbose_name=_("Target"))
    subject_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("Subject type"),
    )
    subject_object_id = models.UUIDField(verbose_name=_("Subject"))
    subject = GenericForeignKey("subject_content_type", "subject_object_id")
    previous_value = models.JSONField(
        null=True, blank=True, verbose_name=_("Previous value")
    )
    previous_display = models.CharField(
        max_length=255, blank=True, default="", verbose_name=_("Previous")
    )
    new_value = models.JSONField(null=True, blank=True, verbose_name=_("New value"))
    new_display = models.CharField(
        max_length=255, blank=True, default="", verbose_name=_("New")
    )
    overridden = models.BooleanField(default=False, verbose_name=_("Overridden"))
    note = models.TextField(blank=True, default="", verbose_name=_("Note"))
    applied_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="quick_form_applications",
        verbose_name=_("Applied by"),
    )

    class Meta:
        verbose_name = _("Quick form application")
        verbose_name_plural = _("Quick form applications")
        ordering = ["-created_at"]

    folder_from = "response"

    def save(self, *args, **kwargs):
        # As visible as the response that made it.
        if self.response_id:
            self.folder_id = self.response.folder_id
        super().save(*args, **kwargs)


class QuickFormOutcome(AbstractBaseModel, FolderMixin):
    """One outcome rule that currently fires on a response.

    `QuickFormResponse.computed_outcome` is the live evaluation cache; these rows
    are the queryable, countable projection of it — filterable through the API,
    joinable for reporting, and carrying `fired_at` so a classification that drove
    a decision keeps the moment it was reached. Reconciled (not rebuilt) on every
    evaluation so `fired_at` survives a recompute that leaves the outcome standing.
    """

    response = models.ForeignKey(
        QuickFormResponse,
        on_delete=models.CASCADE,
        related_name="outcomes",
        verbose_name=_("Quick form response"),
    )
    ref_id = models.CharField(max_length=100, verbose_name=_("Reference ID"))
    label = models.CharField(max_length=255, blank=True, verbose_name=_("Label"))
    color = models.CharField(max_length=50, blank=True, verbose_name=_("Color"))
    fired_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Fired at"))

    class Meta:
        ordering = ["ref_id"]
        unique_together = [("response", "ref_id")]
        verbose_name = _("Quick form outcome")
        verbose_name_plural = _("Quick form outcomes")

    def __str__(self) -> str:
        return f"{self.ref_id} on {self.response_id}"


class Answer(AbstractBaseModel, FolderMixin):
    # Exactly one parent: a requirement assessment (compliance questionnaire)
    # or a quick form response (quick form). Enforced by the CheckConstraint.
    requirement_assessment = models.ForeignKey(
        RequirementAssessment,
        on_delete=models.CASCADE,
        related_name="answers",
        verbose_name=_("Requirement assessment"),
        null=True,
        blank=True,
    )
    response = models.ForeignKey(
        QuickFormResponse,
        on_delete=models.CASCADE,
        related_name="answers",
        verbose_name=_("Quick form response"),
        null=True,
        blank=True,
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="given_answers",
        verbose_name=_("Question"),
    )
    value = models.JSONField(blank=True, null=True, verbose_name=_("Value"))
    selected_choices = models.ManyToManyField(
        "QuestionChoice",
        blank=True,
        related_name="choice_answers",
        verbose_name=_("Selected choices"),
    )

    class Meta:
        # unique_together is NULL-blind, so the response side gets its own
        # constraint below.
        unique_together = [("requirement_assessment", "question")]
        verbose_name = _("Answer")
        verbose_name_plural = _("Answers")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(requirement_assessment__isnull=False, response__isnull=True)
                    | Q(requirement_assessment__isnull=True, response__isnull=False)
                ),
                name="answer_exactly_one_parent",
            ),
            models.UniqueConstraint(
                fields=["response", "question"],
                name="answer_unique_per_response_question",
            ),
        ]

    @staticmethod
    def empty_value_q() -> Q:
        """Empty `value` in every storage form: SQL NULL (seeded rows), JSON
        null (client writes), empty string and empty container ([]/{}, e.g. a
        choice answer cleared without a `selected_choices` row) — the SQL
        counterpart of the Python-side emptiness in `_build_answer_context`.
        Single definition for every consumer (progress, dashboards).
        """
        return (
            Q(value__isnull=True)
            | Q(value=None)
            | Q(value="")
            | Q(value=[])
            | Q(value={})
        )

    @staticmethod
    def answered_q() -> Q:
        """Answered in any form: a value, a selected choice or an attachment.
        Use with `.distinct()`, the last two join to many rows."""
        return (
            ~Answer.empty_value_q()
            | Q(selected_choices__isnull=False)
            | Q(attachments__isnull=False)
        )

    def __str__(self) -> str:
        return f"Answer to {self.question} for {self.owner}"

    @property
    def owner(self):
        """The RequirementAssessment or QuickFormResponse owning this answer."""
        return self.response if self.response_id else self.requirement_assessment

    def get_choice_urns(self):
        """Return list of selected choice URNs for choice-type questions."""
        if self.question.type in (
            Question.Type.UNIQUE_CHOICE,
            Question.Type.MULTIPLE_CHOICE,
        ):
            return [c.urn for c in self.selected_choices.all()]
        return []

    def _defer_cel_evaluation(self):
        defer_outcome_evaluation(self.requirement_assessment.compliance_assessment_id)

    def _defer_response_recompute(self):
        response = self.response

        def _run():
            response.recompute()

        _defer_once("_pending_quick_form_recomputes", response.pk, _run)

    def save(self, *args, **kwargs) -> None:
        super().save(*args, **kwargs)

        if self.response_id:
            # Quick form branch: no audit, no implementation groups.
            QuickFormResponse.objects.filter(pk=self.response_id).update(
                updated_at=timezone.now()
            )
            self._defer_response_recompute()
            return

        # Update parent compliance assessment timestamp
        ComplianceAssessment.objects.filter(
            pk=self.requirement_assessment.compliance_assessment_id
        ).update(updated_at=timezone.now())

        # If framework is dynamic, trigger IG update (deduplicated per transaction)
        if self.requirement_assessment.compliance_assessment.framework.is_dynamic():
            ca = self.requirement_assessment.compliance_assessment
            _defer_once(
                "_pending_ig_updates",
                ca.pk,
                lambda ca_ref=ca: update_selected_implementation_groups(ca_ref),
            )

        # Trigger CEL outcome evaluation (deduplicated per transaction)
        self._defer_cel_evaluation()


class FindingsAssessment(AutoRefIdMixin, Assessment, FilteringLabelMixin):
    class Meta(Assessment.Meta, FilteringLabelMixin.Meta):
        pass

    class Category(models.TextChoices):
        UNDEFINED = "--", "Undefined"
        PENTEST = "pentest", "Pentest"
        THREAT_HUNTING = "threat_hunting", "Threat hunting"
        RED_TEAMING = "red_teaming", "Red teaming"
        AUDIT = "audit", "Audit"
        SELF_IDENTIFIED = "self_identified", "Self-identified"
        POSTURE = "posture", "Posture follow-up"
        RESPONSIBLE_DISCLOSURE = "responsible_disclosure", "Responsible disclosure"

    category = models.CharField(
        verbose_name=_("Category"),
        choices=Category.choices,
        max_length=32,
        default=Category.UNDEFINED,
    )

    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        help_text="Evidences related to the follow-up",
        related_name="findings_assessments",
        verbose_name=_("Evidences"),
    )

    auto_ref_id_prefix = "FA"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )

    reported_at = models.DateField(null=True, blank=True, verbose_name=_("Reported at"))

    compliance_assessment = models.ForeignKey(
        "ComplianceAssessment",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="findings_assessments",
        help_text=_("The audit whose findings this binder captures"),
        verbose_name=_("Audit"),
    )

    start_date = models.DateField(null=True, blank=True, verbose_name=_("Start date"))

    objectives = models.TextField(null=True, blank=True, verbose_name=_("Objectives"))

    budget = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        verbose_name=_("Budget"),
    )

    expenses = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text=_("Budget consumed so far"),
        verbose_name=_("Expenses"),
    )

    reference_link = models.URLField(
        null=True,
        blank=True,
        max_length=2048,
        help_text=_("External url for follow-up (eg. report, Jira ticket)"),
        verbose_name=_("Reference link"),
    )

    @classmethod
    def binder_of(cls, audit):
        """The findings binder of an audit, or None: where findings raised on its
        requirements live. An audit can carry more than one findings assessment,
        so get_or_create would raise MultipleObjectsReturned. Oldest wins, for a
        stable choice."""
        return (
            cls.objects.filter(compliance_assessment=audit)
            .order_by("created_at")
            .first()
        )

    @classmethod
    def create_binder(cls, audit):
        """A new findings binder for `audit`. Callers authorize it and look for
        an existing one first (binder_of)."""
        return cls.objects.create(
            compliance_assessment=audit,
            # Distinguishable at a glance from the audit it belongs to.
            name=str(_("%(audit)s (findings)")) % {"audit": audit.name},
            folder=audit.folder,
            perimeter=audit.perimeter,
            category=cls.Category.AUDIT,
            description=str(_("Findings raised from %(audit)s"))
            % {"audit": audit.name},
        )

    def get_findings_metrics(self):
        findings = self.findings.all()
        total_count = findings.count()

        # Skip calculations if there are no findings
        if total_count == 0:
            return {
                "total_count": 0,
                "status_distribution": {},
                "severity_distribution": {},
                "unresolved_important_count": 0,
            }

        status_counts = {}
        for status_code, _ in Finding.Status.choices:
            status_counts[status_code] = findings.filter(status=status_code).count()

        # Severity distribution using the defined severity levels - we need a better way for this
        severity_values = {
            -1: "undefined",
            0: "info",
            1: "low",
            2: "medium",
            3: "high",
            4: "critical",
        }

        severity_distribution = {}
        for value, label in severity_values.items():
            severity_distribution[label] = findings.filter(severity=value).count()

        # Count of unresolved important findings (severity is HIGH or CRITICAL)
        # Excludes findings that are mitigated, resolved, dismissed, or closed
        unresolved_important = (
            findings.filter(
                severity__gte=3  # HIGH or CRITICAL (>=3)
            )
            .exclude(
                status__in=[
                    Finding.Status.MITIGATED,
                    Finding.Status.RESOLVED,
                    Finding.Status.DISMISSED,
                    Finding.Status.CLOSED,
                ]
            )
            .count()
        )

        return {
            "total_count": total_count,
            "status_distribution": status_counts,
            "severity_distribution": severity_distribution,
            "unresolved_important_count": unresolved_important,
        }

    def upsert_daily_metrics(self):
        """Update daily metrics for this findings assessment."""
        from metrology.models import BuiltinMetricSample

        BuiltinMetricSample.update_or_create_snapshot(self)

    def save(self, *args, **kwargs) -> None:
        super().save(*args, **kwargs)
        self.upsert_daily_metrics()


class Finding(
    AutoRefIdMixin,
    NameDescriptionMixin,
    FolderMixin,
    FilteringLabelMixin,
    ETADueDateMixin,
):
    class Status(models.TextChoices):
        UNDEFINED = "--", _("Undefined")
        IDENTIFIED = "identified", _("Identified")
        CONFIRMED = "confirmed", _("Confirmed")
        DISMISSED = "dismissed", _("Dismissed")
        ASSIGNED = "assigned", _("Assigned")
        IN_PROGRESS = "in_progress", _("In Progress")
        MITIGATED = "mitigated", _("Mitigated")
        RESOLVED = "resolved", _("Resolved")
        CLOSED = "closed", _("Closed")
        DEPRECATED = "deprecated", _("Deprecated")

    PRIORITY = [
        (1, _("P1")),
        (2, _("P2")),
        (3, _("P3")),
        (4, _("P4")),
    ]

    findings_assessment = models.ForeignKey(
        FindingsAssessment,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="findings",
        verbose_name=_("Findings assessment"),
    )
    threats = models.ManyToManyField(
        Threat,
        verbose_name=_("Threats"),
        related_name="findings",
        blank=True,
    )
    vulnerabilities = models.ManyToManyField(
        Vulnerability,
        verbose_name=_("Vulnerabilities"),
        related_name="findings",
        blank=True,
    )
    reference_controls = models.ManyToManyField(
        ReferenceControl,
        verbose_name=_("Reference controls"),
        related_name="findings",
        blank=True,
    )
    applied_controls = models.ManyToManyField(
        AppliedControl,
        verbose_name=_("Applied controls"),
        related_name="findings",
        blank=True,
    )
    owner = models.ManyToManyField(
        "core.Actor",
        blank=True,
        verbose_name=_("Owner"),
        related_name="findings",
    )

    auto_ref_id_prefix = "F"
    auto_ref_id_parent = "findings_assessment"

    ref_id = models.CharField(
        max_length=100, blank=True, verbose_name=_("Reference ID")
    )
    priority = models.PositiveSmallIntegerField(
        choices=PRIORITY,
        null=True,
        blank=True,
        verbose_name=_("Priority"),
    )
    severity = models.SmallIntegerField(
        verbose_name="Severity", choices=Severity.choices, default=Severity.UNDEFINED
    )
    status = models.CharField(
        verbose_name="Status",
        choices=Status.choices,
        null=False,
        default=Status.UNDEFINED,
        max_length=32,
    )

    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        help_text="Evidences related to the follow-up",
        related_name="findings",
        verbose_name=_("Evidences"),
    )

    requirement_node = models.ForeignKey(
        RequirementNode,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="findings",
        verbose_name=_("Requirement"),
    )
    # The catalog node above is shared by every audit on that framework, so it cannot
    # say which assessment raised the finding. This can, and it is the way back.
    requirement_assessment = models.ForeignKey(
        "RequirementAssessment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="findings",
        verbose_name=_("Requirement assessment"),
    )
    asset = models.ForeignKey(
        Asset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="findings",
        verbose_name=_("Asset"),
    )

    observation = models.TextField(null=True, blank=True, verbose_name=_("Observation"))
    recommendation = models.TextField(
        null=True, blank=True, verbose_name=_("Recommendation")
    )

    class Meta:
        verbose_name = _("Finding")
        verbose_name_plural = _("Findings")

    @property
    def is_locked(self) -> bool:
        return self.findings_assessment.is_locked if self.findings_assessment else False

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.findings_assessment_id:
            return
        # Update parent findings assessment's updated_at timestamp
        FindingsAssessment.objects.filter(id=self.findings_assessment_id).update(
            updated_at=timezone.now()
        )
        self.findings_assessment.upsert_daily_metrics()


########################### RiskAcesptance is a domain object relying on secondary objects #########################


class RiskAcceptance(AutoRefIdMixin, NameDescriptionMixin, FolderMixin):
    ACCEPTANCE_STATE = [
        ("created", "Created"),
        ("submitted", "Submitted"),
        ("accepted", "Accepted"),
        ("rejected", "Rejected"),
        ("revoked", "Revoked"),
    ]
    DECIDED_STATES = ("accepted", "rejected", "revoked")

    auto_ref_id_prefix = "RAC"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("Reference ID")
    )
    risk_scenarios = models.ManyToManyField(
        RiskScenario,
        verbose_name=_("Risk scenarios"),
        help_text=_(
            "Select the risk scenarios to be accepted, attention they must be part of the chosen domain"
        ),
    )
    approver = models.ForeignKey(
        User,
        max_length=200,
        help_text=_("Risk owner and approver identity"),
        verbose_name=_("Approver"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    state = models.CharField(
        max_length=20,
        choices=ACCEPTANCE_STATE,
        default="created",
        verbose_name=_("State"),
    )
    expiry_date = models.DateField(
        help_text=_("Specify when the risk acceptance will no longer apply"),
        null=True,
        verbose_name=_("Expiry date"),
    )
    accepted_at = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Acceptance date")
    )
    rejected_at = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Rejection date")
    )
    revoked_at = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Revocation date")
    )
    justification = models.CharField(
        max_length=500, blank=True, null=True, verbose_name=_("Justification")
    )

    fields_to_check = ["name"]

    class Meta:
        permissions = [
            ("approve_riskacceptance", "Can validate/rejected risk acceptances")
        ]
        verbose_name = _("Risk acceptance")
        verbose_name_plural = _("Risk acceptances")

    def __str__(self):
        if self.name:
            return self.name
        scenario_names: str = ", ".join(
            [str(scenario) for scenario in self.risk_scenarios.all()]
        )
        return f"{scenario_names}"

    @property
    def get_html_url(self):
        url = reverse("riskacceptance-detail", args=(self.id,))
        return format_html(
            '<a class="" href="{}"> <b>[RA-exp]</b> {}: {} </a>',
            url,
            self.folder.name,
            self.name,
        )

    def _lock_risk_scenarios(self):
        """Lock the scenarios, always in the same order: acceptances that share one
        must decide on its treatment in turn, each seeing the state the other saved."""
        return (
            RiskScenario.objects.select_for_update()
            .filter(pk__in=self.risk_scenarios.values("pk"))
            .order_by("pk")
        )

    def set_state(self, state):
        # Scenario treatments and the acceptance state must move together, so all
        # writes are wrapped in a single transaction.
        with transaction.atomic():
            self.state = state
            if state == "accepted":
                self.accepted_at = timezone.now()
                # iterate over the risk scenarios to set their treatment to accepted
                for scenario in self._lock_risk_scenarios():
                    scenario.treatment = "accept"
                    scenario.save()
            if state == "rejected":
                self.rejected_at = timezone.now()
            elif state == "revoked":
                self.revoked_at = timezone.now()
                # revert the treatment set on acceptance, leaving scenarios that have
                # since moved to another treatment, or are still covered by another
                # accepted acceptance, untouched
                for scenario in self._lock_risk_scenarios():
                    if scenario.treatment != "accept":
                        continue
                    still_accepted = (
                        scenario.riskacceptance_set.filter(state="accepted")
                        .exclude(pk=self.pk)
                        .exists()
                    )
                    if not still_accepted:
                        scenario.treatment = "open"
                        scenario.save()
            self.save()


# tasks management
class TaskTemplateManager(models.Manager):
    def create_task_template(self, **kwargs):
        return super().create(**kwargs)


class TaskTemplate(
    AutoRefIdMixin,
    NameDescriptionMixin,
    FolderMixin,
    FilteringLabelMixin,
    CommitmentMixin,
):
    # A recurrent template is a definition, not a single promise: commitment lives
    # on one-time tasks only (hidden entirely otherwise).
    COMMITMENT_DATE_FIELD = "task_date"
    COMMITMENT_ACTOR_FIELD = "assigned_to"

    objects = TaskTemplateManager()

    SCHEDULE_JSONSCHEMA = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Schedule Definition",
        "type": "object",
        "properties": {
            "interval": {
                "type": "integer",
                "minimum": 1,
                "description": "Number of periods to wait before repeating (e.g., every 2 days, 3 weeks).",
            },
            "frequency": {
                "type": "string",
                "enum": ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"],
            },
            "days_of_week": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1, "maximum": 7},
                "description": "Optional. Days of the week (Monday=1, Sunday=7)",
            },
            "weeks_of_month": {
                "type": "array",
                "items": {
                    "type": "integer",
                    "minimum": -1,
                    "maximum": 4,
                },
                "description": "Optional. for a given weekday, which one in the month (1 for first, -1 for last)",
            },
            "months_of_year": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1, "maximum": 12},
                "description": "Optional. Months of the year (1=January, 12=December)",
            },
            "end_date": {
                "type": ["string", "null"],
                "format": "date",
                "description": "Optional. Date when recurrence ends.",
            },
            "occurrences": {
                "type": ["integer", "null"],
                "minimum": 1,
                "description": "Optional. Number of occurrences before recurrence stops.",
            },
            "overdue_behavior": {
                "type": "string",
                "enum": ["DELAY_NEXT", "NO_IMPACT"],
                "default": "NO_IMPACT",
                "description": "Optional. Behavior when tasks become overdue.",
            },
            "exceptions": {
                "type": ["object", "null"],
                "description": "Optional. JSON object for future exceptions handling.",
            },
        },
        "required": ["interval", "frequency"],
        "additionalProperties": False,
    }

    task_date = models.DateField(null=True, blank=True, verbose_name="Date")

    is_recurrent = models.BooleanField(default=False)

    auto_ref_id_prefix = "TSK"
    auto_ref_id_parent = "folder"

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name="reference id"
    )

    schedule = models.JSONField(
        verbose_name="Schedule definition",
        blank=True,
        null=True,
        validators=[JSONSchemaInstanceValidator(SCHEDULE_JSONSCHEMA)],
    )
    enabled = models.BooleanField(default=True)

    assigned_to = models.ManyToManyField(
        "core.Actor",
        verbose_name="Assigned to",
        blank=True,
        related_name="assigned_task_templates",
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        help_text="Evidences related to the task",
        related_name="task_templates",
    )
    assets = models.ManyToManyField(
        Asset,
        verbose_name="Related assets",
        blank=True,
        help_text="Assets related to the task",
        related_name="task_templates",
    )
    applied_controls = models.ManyToManyField(
        AppliedControl,
        verbose_name="Applied controls",
        blank=True,
        help_text="Applied controls related to the task",
        related_name="task_templates",
    )
    compliance_assessments = models.ManyToManyField(
        ComplianceAssessment,
        verbose_name="Compliance assessments",
        blank=True,
        help_text="Compliance assessments related to the task",
        related_name="task_templates",
    )
    requirement_assessments = models.ManyToManyField(
        RequirementAssessment,
        verbose_name="Requirement assessments",
        blank=True,
        help_text="Requirement assessments related to the task",
        related_name="task_templates",
    )
    risk_assessments = models.ManyToManyField(
        RiskAssessment,
        verbose_name="Risk assessments",
        blank=True,
        help_text="Risk assessments related to the task",
        related_name="task_templates",
    )

    findings_assessment = models.ManyToManyField(
        FindingsAssessment,
        verbose_name="Finding assessments",
        blank=True,
        help_text="Finding assessments related to the task",
        related_name="task_templates",
    )

    findings = models.ManyToManyField(
        Finding,
        verbose_name="Findings",
        blank=True,
        help_text="Findings related to the task",
        related_name="task_templates",
    )
    vulnerabilities = models.ManyToManyField(
        Vulnerability,
        verbose_name="Vulnerabilities",
        blank=True,
        help_text="Vulnerabilities related to the task",
        related_name="task_templates",
    )

    link = models.URLField(
        blank=True,
        null=True,
        max_length=2048,
        help_text=_("Link to the evidence (eg. Jira ticket, etc.)"),
        verbose_name=_("Link"),
    )

    # A resolved annotation is legitimately None when there is no such occurrence, so
    # `None` cannot double as "not annotated" — that reading sent every template
    # without a future node back to a per-row query.
    _NOT_ANNOTATED = object()

    def _get_task_node_value(self, field, date_filter=None, order_by=None):
        queryset = TaskNode.objects.filter(task_template=self)
        if date_filter:
            queryset = queryset.filter(**date_filter)
        if order_by:
            queryset = queryset.order_by(order_by)
        return queryset.values_list(field, flat=True).first()

    def get_next_occurrence(self):
        annotated = getattr(self, "next_occurrence", self._NOT_ANNOTATED)
        if annotated is not self._NOT_ANNOTATED:
            return annotated
        if not self.is_recurrent:
            return self._get_task_node_value("due_date")
        today = timezone.localdate()
        return self._get_task_node_value(
            "due_date", date_filter={"due_date__gte": today}, order_by="due_date"
        )

    def get_last_occurrence_status(self):
        if not self.is_recurrent:
            return None
        annotated = getattr(self, "last_occurrence_status", self._NOT_ANNOTATED)
        if annotated is not self._NOT_ANNOTATED:
            return annotated
        today = timezone.localdate()
        return self._get_task_node_value(
            "status", date_filter={"due_date__lt": today}, order_by="-due_date"
        )

    def get_next_occurrence_status(self):
        annotated = getattr(self, "next_occurrence_status", self._NOT_ANNOTATED)
        if annotated is not self._NOT_ANNOTATED:
            return annotated
        if not self.is_recurrent:
            return self._get_task_node_value("status")
        today = timezone.localdate()
        return self._get_task_node_value(
            "status", date_filter={"due_date__gte": today}, order_by="due_date"
        )

    @property
    def status(self):
        """Status of the single occurrence of a one-time task; None when recurrent."""
        if self.is_recurrent:
            return None
        return self._get_task_node_value("status", order_by="due_date")

    class Meta:
        verbose_name = "Task template"
        verbose_name_plural = "Task templates"

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        schedule_persisted = update_fields is None or "schedule" in set(update_fields)

        if self.schedule and "days_of_week" in self.schedule:
            # Only modify values that are not already in range 0-6
            self.schedule["days_of_week"] = [
                day % 7 if day > 6 else day for day in self.schedule["days_of_week"]
            ]

        with transaction.atomic():
            super().save(*args, **kwargs)
            # Prune untouched pending TaskNodes beyond the end date
            if schedule_persisted and self.schedule and self.schedule.get("end_date"):
                end_date = self.schedule["end_date"]
                end_date = datetime.strptime(end_date, "%Y-%m-%d").date()
                TaskNode.objects.filter(
                    task_template=self,
                    scheduled_date__gt=end_date,
                    status="pending",
                    due_date=F("scheduled_date"),
                ).filter(
                    Q(observation__isnull=True) | Q(observation=""),
                ).exclude(
                    evidences__isnull=False,
                ).exclude(
                    evidence_revisions__isnull=False,
                ).delete()


class TaskNode(AbstractBaseModel, FolderMixin):
    TASK_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("in_progress", "In progress"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
    ]
    OPEN_STATUSES = ("pending", "in_progress")

    due_date = models.DateField(null=True, blank=True, verbose_name="Due date")
    scheduled_date = models.DateField(
        null=True,
        blank=True,
        verbose_name="Scheduled date",
        help_text="Original date from the recurrence rule. Not user-editable.",
    )

    status = models.CharField(
        max_length=50, default="pending", choices=TASK_STATUS_CHOICES
    )

    observation = models.TextField(verbose_name="Observation", blank=True, null=True)

    task_template = models.ForeignKey(
        "TaskTemplate",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    evidences = models.ManyToManyField(
        Evidence,
        blank=True,
        help_text="Evidences related to the task",
        related_name="task_nodes",
    )

    to_delete = models.BooleanField(default=False)

    fields_to_check = ["task_template", "due_date"]

    def __str__(self):
        return f"{self.task_template.name} ({self.due_date})"

    @property
    def assigned_to(self):
        return self.task_template.assigned_to

    @property
    def expected_evidence(self):
        return self.task_template.evidences.all()

    @property
    def assets(self):
        return self.task_template.assets.all()

    @property
    def applied_controls(self):
        return self.task_template.applied_controls.all()

    @property
    def compliance_assessments(self):
        return self.task_template.compliance_assessments.all()

    @property
    def risk_assessments(self):
        return self.task_template.risk_assessments.all()

    @property
    def findings_assessment(self):
        return self.task_template.findings_assessment.all()

    class Meta:
        verbose_name = "Task node"
        verbose_name_plural = "Task nodes"
        constraints = [
            models.UniqueConstraint(
                fields=["task_template", "due_date"],
                condition=models.Q(due_date__isnull=False),
                name="unique_tasknode_template_due_date",
            ),
        ]


class ValidationFlow(AbstractBaseModel, FolderMixin, FilteringLabelMixin):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        REVOKED = "revoked", "Revoked"
        EXPIRED = "expired", "Expired"
        DROPPED = "dropped", "Dropped"
        CHANGE_REQUESTED = "change_requested", "Change requested"

    class Origin(models.TextChoices):
        MANUAL = "manual", "Manual"
        WORKFLOW = "workflow", "Workflow"

    # What a flow can ask approval for: API name -> model.
    ITEM_TYPES = {
        "compliance_assessments": "core.ComplianceAssessment",
        "risk_assessments": "core.RiskAssessment",
        "business_impact_analysis": "resilience.BusinessImpactAnalysis",
        "crq_studies": "crq.QuantitativeRiskStudy",
        "ebios_studies": "ebios_rm.EbiosRMStudy",
        "entity_assessments": "tprm.EntityAssessment",
        "findings_assessments": "core.FindingsAssessment",
        "evidences": "core.Evidence",
        "security_exceptions": "core.SecurityException",
        "policies": "core.Policy",
        "processings": "privacy.Processing",
        "accreditations": "pmbok.Accreditation",
        "contracts": "tprm.Contract",
        "requirement_assessments": "core.RequirementAssessment",
        "risk_scenarios": "core.RiskScenario",
        "applied_controls": "core.AppliedControl",
        "assets": "core.Asset",
        "findings": "core.Finding",
        "vulnerabilities": "core.Vulnerability",
    }
    # Types locked when the flow is accepted.
    LOCKED_ON_ACCEPT = (
        "compliance_assessments",
        "risk_assessments",
        "business_impact_analysis",
        "findings_assessments",
    )

    request_notes = models.TextField(null=True, blank=True)
    requester = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="validation_requests",
        verbose_name=_("Requester"),
    )
    approver = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )

    ref_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        unique=True,
        verbose_name=_("Reference ID"),
    )
    status = models.CharField(
        choices=Status.choices,
        default=Status.SUBMITTED,
        max_length=20,
    )
    validation_deadline = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Validation deadline"),
    )
    # Off for flows that were already overdue when expiry was introduced.
    expires_at_deadline = models.BooleanField(default=True, editable=False)
    # Set by the workflow engine only: closing the flow resumes `workflow_token`.
    origin = models.CharField(
        choices=Origin.choices, default=Origin.MANUAL, max_length=20, editable=False
    )
    workflow_token = models.ForeignKey(
        "automation.WorkflowToken",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="validation_flows",
    )
    lock_on_accept = models.BooleanField(default=True, editable=False)

    class Meta:
        verbose_name = "Validation flow"
        verbose_name_plural = "Validation flows"

    def save(self, *args, **kwargs):
        """Every flow has at least one stage, made from `approver` by default."""
        adding = self._state.adding
        with transaction.atomic():
            self._save_with_ref_id(*args, **kwargs)
            if adding:
                self.set_stages([{"approvers": [{"user": self.approver}]}])

    def _save_with_ref_id(self, *args, **kwargs):
        from django.db import IntegrityError, transaction

        if not self.ref_id:
            max_retries = 3
            for attempt in range(max_retries):
                self.ref_id = self.get_default_ref_id()
                try:
                    with transaction.atomic():
                        super().save(*args, **kwargs)
                        return  # Success
                except IntegrityError:
                    if attempt == max_retries - 1:
                        raise  # Final attempt failed, propagate error
                    self.ref_id = None
        else:
            super().save(*args, **kwargs)

    @classmethod
    def get_default_ref_id(cls) -> str:
        """Return globally unique ref_id for validation flow (VAL.NNNNNN format)"""
        last = cls.objects.filter(ref_id__startswith="VAL.").order_by("-ref_id").first()
        if not last or not last.ref_id:
            return "VAL.000001"
        try:
            suffix = int(last.ref_id.split(".")[1])
        except IndexError, ValueError:
            # Fallback if existing data is malformed
            suffix = 0
        return f"VAL.{suffix + 1:06d}"

    @classmethod
    def item_model(cls, name):
        return apps.get_model(cls.ITEM_TYPES[name])

    @classmethod
    def item_queryset(cls, name):
        queryset = cls.item_model(name).objects.all()
        # Policies are applied controls too, and have a type of their own.
        if name == "applied_controls":
            queryset = queryset.exclude(category="policy")
        return queryset

    @classmethod
    def items_prefetch(cls):
        """The linked objects in one query per type present, for `linked_objects`."""
        querysets = {}
        for name in cls.ITEM_TYPES:
            model = cls.item_model(name)._meta.concrete_model
            relations = [
                relation
                for relation, field in (
                    ("perimeter__folder", "perimeter"),
                    ("folder", "folder"),
                    ("requirement", "requirement"),
                )
                if field in {f.name for f in model._meta.fields}
            ]
            querysets[model] = model.objects.select_related(*relations)
        return models.Prefetch(
            "items",
            queryset=ValidationFlowItem.objects.prefetch_related(
                GenericPrefetch("item", list(querysets.values()))
            ),
        )

    @property
    def linked_objects(self) -> dict[str, list]:
        """Linked objects by type, every type present. Reads the prefetch cache."""
        names = {
            self.item_model(name)._meta.label: name
            for name in self.ITEM_TYPES
            if name != "policies"
        }
        linked = {name: [] for name in self.ITEM_TYPES}
        for link in self.items.all():
            if (obj := link.item) is None:
                continue
            name = names[obj._meta.concrete_model._meta.label]
            if name == "applied_controls" and obj.category == "policy":
                name = "policies"
            linked[name].append(obj)
        return linked

    @property
    def linked_models(self) -> list[str]:
        """Return list of model types that have linked objects"""
        return [name for name, objects in self.linked_objects.items() if objects]

    def get_items(self, name):
        queryset = self.item_queryset(name)
        return queryset.filter(
            pk__in=self.items.filter(
                content_type=ContentType.objects.get_for_model(queryset.model)
            ).values("object_id")
        )

    def set_items(self, name, objects):
        content_type = ContentType.objects.get_for_model(self.item_model(name))
        new = {obj.pk for obj in objects}
        current = set(self.get_items(name).values_list("pk", flat=True))
        for link in self.items.filter(
            content_type=content_type, object_id__in=current - new
        ):
            link.delete()
        for pk in new - current:
            ValidationFlowItem.objects.get_or_create(
                validation_flow=self, content_type=content_type, object_id=pk
            )

    @classmethod
    def containing(cls, obj):
        return cls.objects.filter(
            items__content_type=ContentType.objects.get_for_model(obj),
            items__object_id=obj.pk,
        )

    @property
    def last_event(self):
        """Most recent flow event. Reuses the prefetch cache when available."""
        # FlowEvent is ordered by -created_at, so the first item is the latest.
        events = list(self.events.all())
        return events[0] if events else None

    @property
    def last_event_notes(self) -> str | None:
        event = self.last_event
        return event.event_notes if event else None

    def __str__(self) -> str:
        # ref_id is nullable and only auto-assigned in save(); bulk-created
        # rows may not have one.
        return self.ref_id or ""

    # Stages

    @property
    def current_stage(self):
        return self.stages.filter(status=ValidationStage.Status.ACTIVE).first()

    @property
    def latest_stage(self):
        """The active stage, or the one that closed the flow. Later ones never opened."""
        return self.stages.exclude(status=ValidationStage.Status.PENDING).last()

    def set_stages(self, stages: list[dict]) -> None:
        """Replace the stages: `[{"name", "mode", "approvers": [{"user"} | {"team"}]}]`."""
        self.stages.all().delete()
        for order, spec in enumerate(stages, start=1):
            stage = ValidationStage.objects.create(
                validation_flow=self,
                order=order,
                name=spec.get("name") or "",
                mode=spec.get("mode") or ValidationStage.Mode.ANY,
            )
            for approver in spec["approvers"]:
                if approver.get("user") or approver.get("team"):
                    StageApprover.objects.create(
                        stage=stage,
                        user=approver.get("user"),
                        team=approver.get("team"),
                    )
        self.restart_stages()

    def restart_stages(self) -> None:
        """Back to the first stage, with nothing decided. The events keep the history."""
        StageApprover.objects.filter(stage__validation_flow=self).update(
            decision=StageApprover.Decision.PENDING, decided_by=None, decided_at=None
        )
        self.stages.update(status=ValidationStage.Status.PENDING)
        self._activate(self.stages.first())

    def start_new_round(self) -> None:
        """Restart a revised request on new stage rows, so that an answer given to the
        previous version no longer matches. The events follow their stage."""
        for old in list(self.stages.all()):
            seats = list(old.approvers.all())
            events = list(
                FlowEvent.objects.filter(stage=old).values_list("pk", flat=True)
            )
            old.delete()
            stage = ValidationStage.objects.create(
                validation_flow=self, order=old.order, name=old.name, mode=old.mode
            )
            for seat in seats:
                StageApprover.objects.create(
                    stage=stage, user=seat.user, team=seat.team
                )
            FlowEvent.objects.filter(pk__in=events).update(stage=stage)
        self.restart_stages()

    def _activate(self, stage) -> None:
        stage.status = ValidationStage.Status.ACTIVE
        stage.save(update_fields=["status", "updated_at"])
        # `approver` mirrors the active stage when one user decides it.
        approvers = list(stage.approvers.all())
        self.approver = approvers[0].user if len(approvers) == 1 else None
        type(self).objects.filter(pk=self.pk).update(approver=self.approver)

    def record_decision(self, stage, rows, user, decision) -> str:
        """Record `user`'s answer on `stage`. Returns the resulting flow status."""
        if (
            stage.mode == ValidationStage.Mode.ALL
            and decision == StageApprover.Decision.APPROVED
        ):
            rows = rows.filter(pk=stage.seat_for(user, rows).pk)
        rows.update(decision=decision, decided_by=user, decided_at=timezone.now())
        if decision == StageApprover.Decision.APPROVED:
            if (
                stage.mode == ValidationStage.Mode.ALL
                and stage.approvers.exclude(decision=decision).exists()
            ):
                return self.Status.SUBMITTED
            self.close_stage(ValidationStage.Status.ACCEPTED)
            if following := self.stages.filter(order__gt=stage.order).first():
                self._activate(following)
                return self.Status.SUBMITTED
            return self.Status.ACCEPTED
        self.close_stage(decision)
        return self.Status(decision)

    def close_stage(self, status) -> None:
        self.stages.filter(status=ValidationStage.Status.ACTIVE).update(status=status)

    @classmethod
    def open_filter(cls) -> Q:
        """Flows someone can still act on. A run that gets `change_requested` moves
        on, so nobody can resubmit that flow."""
        return Q(status=cls.Status.SUBMITTED) | Q(
            status=cls.Status.CHANGE_REQUESTED, origin=cls.Origin.MANUAL
        )

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.SUBMITTED or (
            self.status == self.Status.CHANGE_REQUESTED
            and self.origin == self.Origin.MANUAL
        )

    @property
    def is_overdue(self) -> bool:
        """Past its deadline, even if the nightly expiry has not closed it yet."""
        return bool(
            self.expires_at_deadline
            and self.validation_deadline
            and self.validation_deadline < date.today()
        )

    def close_unanswered(self, status) -> None:
        """Close an open flow nobody decided: expired, or withdrawn by its run."""
        from notifications.models import Notification

        asked = self.awaiting_emails()
        stage = self.current_stage
        self.close_stage(ValidationStage.Status.SKIPPED)
        self.status = status
        self.save(update_fields=["status", "updated_at"])
        FlowEvent.objects.create(
            validation_flow=self, event_type=status, stage=stage, folder=self.folder
        )
        Notification.objects.filter(
            recipient__email__in=asked,
            type="validation_flow_created",
            object_id=self.id,
        ).delete()

    def decider_emails(self) -> list[str]:
        """Approvers of the stage that closed the flow: who it still concerns."""
        stage = self.latest_stage
        rows = stage.approvers.select_related("user", "team") if stage else []
        return list(dict.fromkeys(email for row in rows for email in row.get_emails()))

    @classmethod
    def hidden_item_ids(cls, flows, viewable_ids) -> set:
        """Objects linked to `flows` that are out of the user's sight.
        `viewable_ids` gives the ids they can view for a model."""
        linked = {}
        for flow in flows:
            for name, objects in flow.linked_objects.items():
                linked.setdefault(name, set()).update(obj.pk for obj in objects)
        hidden = set()
        for name, pks in linked.items():
            if pks:
                model = cls.item_model(name)
                hidden |= pks - set(
                    model.objects.filter(pk__in=viewable_ids(model))
                    .filter(pk__in=pks)
                    .values_list("pk", flat=True)
                )
        return hidden

    def approval_blocked_reason(self, user, stage, hidden_ids: set) -> str | None:
        """Why `user`, an approver of `stage`, cannot approve. Rejecting and asking for
        changes stay possible."""
        if self.is_overdue:
            return "validationDeadlinePassed"
        if reason := self._barred_reason(user, stage, hidden_ids):
            return reason
        if self._needed_later(user, stage):
            return "validationNeededAtLaterStage"
        return None

    def _needed_later(self, user, stage) -> bool:
        """Would `user` approving `stage` leave a later stage without anyone?"""
        from global_settings.utils import general_setting_is_enabled

        # From the prefetch cache first: lists ask this for every row.
        later = [
            row
            for each in self.stages.all()
            if each.order > stage.order
            for row in each.approvers.all()
        ]
        mine = StageApprover.objects.filter(StageApprover.seats_of(user))
        if (
            not any(row.user_id == user.pk for row in later)
            and not (
                any(row.team_id for row in later)
                and mine.filter(pk__in=[row.pk for row in later]).exists()
            )
        ) or general_setting_is_enabled("allow_same_validation_approver"):
            return False
        left = self.signatures_left(stage)
        signing = (
            mine.filter(
                stage=stage, decision=StageApprover.Decision.PENDING
            ).values_list("pk", flat=True)
            if stage.mode == ValidationStage.Mode.ALL
            else [stage.pk]
        )
        # When nobody could complete the request anyway, there is nothing to protect.
        return enough_people(list(left.values())) and not any(
            enough_people_after(left, key, user) for key in signing
        )

    def signatures_left(self, stage) -> dict:
        """Who can still sign: one group of user ids per signature missing from
        `stage` and, unless one person may sign several, from the next stages."""
        from global_settings.utils import general_setting_is_enabled

        stages = [stage]
        if not general_setting_is_enabled("allow_same_validation_approver"):
            stages += self.stages.filter(order__gt=stage.order)
        missing = {}
        for each in stages:
            rows = list(
                each.approvers.filter(
                    decision=StageApprover.Decision.PENDING
                ).select_related("user", "team")
            )
            if each.mode == ValidationStage.Mode.ALL:
                missing |= {row.pk: [row] for row in rows}
            else:
                missing[each.pk] = rows
        answered = set(
            stage.approvers.filter(decided_by__isnull=False).values_list(
                "decided_by", flat=True
            )
        )
        verdicts = {}

        def able(person) -> bool:
            if person.pk not in verdicts:
                verdicts[person.pk] = person.pk not in answered and self.can_approve(
                    person, stage
                )
            return verdicts[person.pk]

        # As many people as there are signatures always leaves one free: no need to
        # check every member of a large team.
        return {
            key: {
                person.pk
                for person in islice(
                    filter(
                        able,
                        dict.fromkeys(
                            chain.from_iterable(row.get_users() for row in rows)
                        ),
                    ),
                    len(missing),
                )
            }
            for key, rows in missing.items()
        }

    def _barred_reason(self, user, stage, hidden_ids: set) -> str | None:
        from global_settings.utils import general_setting_is_enabled

        if any(
            obj.pk in hidden_ids
            for objs in self.linked_objects.values()
            for obj in objs
        ):
            return "validationApproverCannotViewObjects"

        if self.requester_id == user.pk and not general_setting_is_enabled(
            "allow_self_validation"
        ):
            return "validationSelfApprovalNotAllowed"

        if any(
            row.decided_by_id == user.pk
            for earlier in self.stages.all()
            if earlier.order < stage.order
            for row in earlier.approvers.all()
        ) and not general_setting_is_enabled("allow_same_validation_approver"):
            return "validationAlreadyApprovedEarlierStage"
        return None

    def can_approve(self, user, stage) -> bool:
        """Would `user`'s approval of `stage` be accepted?"""
        from django.contrib.auth.models import Permission

        from iam.models import RoleAssignment

        if not user.is_active or not all(
            RoleAssignment.is_access_allowed(user=user, perm=perm, folder=self.folder)
            for perm in Permission.objects.filter(
                codename__in=("view_validationflow", "change_validationflow")
            )
        ):
            return False
        hidden = self.hidden_item_ids(
            [self], lambda model: RoleAssignment.get_viewable_object_ids(user, model)
        )
        return self._barred_reason(user, stage, hidden) is None

    @property
    def current_approvers(self) -> list[str]:
        """Who decides the active stage, or decided last. Reads the prefetch cache."""
        reached = [
            s for s in self.stages.all() if s.status != ValidationStage.Status.PENDING
        ]
        return [str(row) for stage in reached[-1:] for row in stage.approvers.all()]

    def awaiting_emails(self) -> list[str]:
        """Who is asked to decide now."""
        if self.status != self.Status.SUBMITTED or not (stage := self.current_stage):
            return []
        rows = stage.approvers.filter(decision=StageApprover.Decision.PENDING)
        # One person never answers twice, even when a team of theirs is still pending.
        answered = set(
            stage.approvers.filter(decided_by__isnull=False).values_list(
                "decided_by__email", flat=True
            )
        )
        return list(
            dict.fromkeys(
                email
                for row in rows.select_related("user", "team")
                for email in row.get_emails()
                if email not in answered
            )
        )


class ValidationFlowItem(AbstractBaseModel):
    validation_flow = models.ForeignKey(
        ValidationFlow, on_delete=models.CASCADE, related_name="items"
    )
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()
    item = GenericForeignKey("content_type", "object_id")

    IAM_SCOPE_FIELD = "validation_flow"

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["validation_flow", "content_type", "object_id"],
                name="unique_validation_flow_item",
            )
        ]
        indexes = [models.Index(fields=["content_type", "object_id"])]


def delete_validation_flow_items(sender, instance, **kwargs):
    ValidationFlowItem.objects.filter(
        content_type=ContentType.objects.get_for_model(sender),
        object_id=instance.pk,
    ).delete()


def enough_people_after(groups: dict, key, user) -> bool:
    """Is there still someone for each other group once `user` has signed `key`?"""
    return enough_people(
        [people - {user.pk} for other, people in groups.items() if other != key]
    )


def enough_people(groups) -> bool:
    """Can each group of user ids be given a person of its own?"""
    holder = {}

    def place(index, tried) -> bool:
        for person in groups[index] - tried:
            tried.add(person)
            if person not in holder or place(holder[person], tried):
                holder[person] = index
                return True
        return False

    return all(place(index, set()) for index in range(len(groups)))


class ValidationStage(AbstractBaseModel):
    """One step of a validation flow. Stages are decided in order."""

    IAM_SCOPE_FIELD = "validation_flow"

    class Mode(models.TextChoices):
        ANY = "any", "Any approver"
        ALL = "all", "All approvers"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        CHANGE_REQUESTED = "change_requested", "Change requested"
        SKIPPED = "skipped", "Skipped"

    validation_flow = models.ForeignKey(
        ValidationFlow, on_delete=models.CASCADE, related_name="stages"
    )
    order = models.PositiveSmallIntegerField(default=1)
    name = models.CharField(max_length=200, blank=True, default="")
    mode = models.CharField(choices=Mode.choices, default=Mode.ANY, max_length=10)
    status = models.CharField(
        choices=Status.choices, default=Status.PENDING, max_length=20
    )

    class Meta:
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(
                fields=["validation_flow", "order"],
                name="unique_validation_stage_order",
            )
        ]

    def __str__(self) -> str:
        return self.name or str(self.order)

    def seat_for(self, user, rows):
        """The one row `user` approves when everyone must: their own, else a team that
        leaves the others enough people who can approve."""
        seats = sorted(rows, key=lambda row: row.user_id != user.pk)
        if len(seats) == 1 or seats[0].user_id == user.pk:
            return seats[0]
        left = self.validation_flow.signatures_left(self)
        own = set(self.approvers.values_list("pk", flat=True))
        this_stage = {key: people for key, people in left.items() if key in own}
        # This stage alone, when the next ones cannot be completed anyway.
        return next(
            (
                seat
                for groups in (left, this_stage)
                for seat in seats
                if enough_people_after(groups, seat.pk, user)
            ),
            seats[0],
        )


class StageApprover(AbstractBaseModel):
    """A user or a team asked to decide a stage. Any member answers for a team."""

    IAM_SCOPE_FIELD = "stage"

    class Decision(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CHANGE_REQUESTED = "change_requested", "Change requested"

    stage = models.ForeignKey(
        ValidationStage, on_delete=models.CASCADE, related_name="approvers"
    )
    user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    team = models.ForeignKey(
        "core.Team", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decision = models.CharField(
        choices=Decision.choices, default=Decision.PENDING, max_length=20
    )
    decided_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            # Both are empty once the user or team is deleted.
            models.CheckConstraint(
                condition=Q(user__isnull=True) | Q(team__isnull=True),
                name="stage_approver_user_or_team",
            )
        ]

    def __str__(self) -> str:
        return str(self.user or self.team or "--")

    @staticmethod
    def seats_of(user) -> Q:
        """Rows `user` can answer: their own, and those of their teams."""
        teams = Team.objects.filter(
            Q(leader=user) | Q(deputies=user) | Q(members=user)
        ).values("pk")
        return Q(user=user) | Q(team__in=teams)

    def get_users(self):
        if self.team:
            return self.team.get_users()
        return [self.user] if self.user else []

    def get_emails(self) -> list[str]:
        if self.team:
            return self.team.get_emails()
        return [self.user.email] if self.user and self.user.email else []


class FlowEvent(AbstractBaseModel, FolderMixin):
    validation_flow = models.ForeignKey(
        ValidationFlow,
        on_delete=models.CASCADE,
        related_name="events",
        verbose_name=_("Validation flow"),
    )
    stage = models.ForeignKey(
        ValidationStage, on_delete=models.SET_NULL, null=True, blank=True
    )
    event_type = models.CharField(
        max_length=50,
        verbose_name=_("Event type"),
    )
    event_actor = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        verbose_name=_("Event actor"),
    )
    event_notes = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Event notes"),
    )
    is_tainted = models.BooleanField(
        default=False,
        verbose_name=_("Is tainted"),
    )
    # created_at is already covered on the abstract model

    class Meta:
        verbose_name = _("Flow event")
        verbose_name_plural = _("Flow events")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.validation_flow.ref_id} - {self.event_type} - {self.created_at.strftime('%Y-%m-%d %H:%M')}"


class Team(ActorSyncMixin, NameDescriptionMixin, FolderMixin):
    objects = ActorSyncManager()

    leader = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="led_teams",
        verbose_name="Team Leader",
        help_text="The leader of the team",
    )
    deputies = models.ManyToManyField(
        User,
        related_name="deputy_teams",
        blank=True,
        verbose_name="Team Deputies",
        help_text="The deputies of the team",
    )
    members = models.ManyToManyField(
        User,
        related_name="teams",
        blank=True,
        verbose_name="Team Members",
        help_text="The members of the team",
    )
    team_email = models.EmailField(verbose_name="Team Email", blank=True, null=True)
    user_groups = models.ManyToManyField(
        UserGroup,
        related_name="teams",
        blank=True,
        verbose_name="User groups",
        help_text="The leader, deputies and members of the team get the permissions "
        "of these user groups.",
    )

    # Cannot be assigned to a team: administration stays an explicit, direct
    # membership, which every admin-only check and last-admin guard reads.
    UNASSIGNABLE_USER_GROUP: ClassVar[Final[str]] = (
        UserGroupCodename.ADMINISTRATOR.value
    )

    @classmethod
    def for_user(cls, user: User) -> QuerySet[Team]:
        """The teams `user` leads, deputises or belongs to."""
        return cls.objects.filter(
            Q(leader=user)
            | Q(id__in=cls.deputies.through.objects.filter(user=user).values("team"))
            | Q(id__in=cls.members.through.objects.filter(user=user).values("team"))
        )

    @classmethod
    def inherited_user_groups(cls, user: User) -> QuerySet[UserGroup]:
        """The user groups `user` inherits from the teams they are in. A third
        party inherits none, whatever the team: its rights come from respondent
        groups only."""
        if user.is_third_party:
            return UserGroup.objects.none()
        return UserGroup.objects.filter(cls.inheritable(), teams__in=cls.for_user(user))

    @classmethod
    def inheritable(cls, path: str = "") -> Q:
        """Keeps the user groups a team passes on: all but the administrator
        group. `path` is the lookup leading to the user group, when the
        queryset is not on user groups itself."""
        prefix = f"{path}__" if path else ""
        return ~Q(
            **{
                f"{prefix}builtin": True,
                f"{prefix}name": cls.UNASSIGNABLE_USER_GROUP,
            }
        )

    @classmethod
    def inherited_user_group_ids(
        cls, user_ids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, set[uuid.UUID]]:
        user_ids = list(user_ids)
        assigned = cls.user_groups.through.objects.filter(cls.inheritable("usergroup"))
        group_ids: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        for person in ("leader", "deputies", "members"):
            rows = assigned.filter(
                **{
                    f"team__{person}__in": user_ids,
                    f"team__{person}__is_third_party": False,
                }
            ).values_list(f"team__{person}", "usergroup_id")
            for user_id, group_id in rows:
                group_ids[user_id].add(group_id)
        return dict(group_ids)

    def get_users(self):
        return User.objects.filter(
            Q(led_teams=self) | Q(deputy_teams=self) | Q(teams=self)
        ).distinct()

    def get_emails(self) -> list[str]:
        emails = []
        if self.team_email:
            emails.append(self.team_email)
        if self.leader:
            leader_email = self.leader.email
            if leader_email:
                emails.append(leader_email)
        deputy_emails = self.deputies.exclude(email="").values_list("email", flat=True)
        emails.extend(deputy_emails)
        member_emails = self.members.exclude(email="").values_list("email", flat=True)
        emails.extend(member_emails)
        return list(dict.fromkeys(emails))

    class Meta:
        ordering = ["name"]


class Actor(AbstractBaseModel):
    user = models.OneToOneField(
        User, on_delete=models.CASCADE, null=True, blank=True, related_name="actor"
    )
    team = models.OneToOneField(
        Team, on_delete=models.CASCADE, null=True, blank=True, related_name="actor"
    )
    entity = models.OneToOneField(
        "tprm.Entity",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="actor",
    )

    # The "normal" IAM isn't implemented for the `Actor` model, but this model can still be passed to the IAM (the IAM has specific internal routines to handle this model).
    IAM_SCOPE_FIELD = Folder.IAM_SPECIAL_CASE

    class Meta:
        constraints = [
            # Ensure exactly one field is set (XOR logic)
            models.CheckConstraint(
                condition=(
                    Q(user__isnull=False, team__isnull=True, entity__isnull=True)
                    | Q(user__isnull=True, team__isnull=False, entity__isnull=True)
                    | Q(user__isnull=True, team__isnull=True, entity__isnull=False)
                ),
                name="actor_exactly_one_link",
            )
        ]

    @property
    def type(self) -> Literal["user", "team", "entity"]:
        """Helper to return the type of underlying instance."""
        if self.user:
            return "user"
        if self.team:
            return "team"
        if self.entity:
            return "entity"

        raise ValueError("Invalid Actor.")

    @property
    def specific(self):
        """Helper to return the actual underlying instance."""
        if self.user:
            return self.user
        if self.team:
            return self.team
        if self.entity:
            return self.entity
        raise ValueError("Actor has no underlying instance")

    def get_emails(self) -> list[str]:
        return self.specific.get_emails()

    @classmethod
    def get_all_for_user(cls, user) -> list["Actor"]:
        """
        Get all actors related to a user.
        Includes:
        - The user's own actor
        - Actors of teams where the user is leader, deputy, or member
        - Actors of entities the user represents

        Entities act through their representatives: naming an entity as owner or
        assignee is naming the people who speak for it, so anything addressed to
        the entity has to reach them. Without this an entity-assigned object has
        an accountable actor that resolves to nobody, which is worse than leaving
        it unassigned.
        """
        actors = []
        if hasattr(user, "actor") and user.actor:
            actors.append(user.actor)

        group_actors = cls.objects.filter(
            Q(team__in=Team.for_user(user)) | Q(entity__representatives__user=user)
        ).distinct()

        return actors + list(group_actors)

    def __str__(self):
        return str(self.specific)


class Preset(NameDescriptionMixin, FolderMixin):
    """Template definition. Library-backed (urn set) or user-authored (urn null)."""

    urn = models.CharField(max_length=255, null=True, blank=True, unique=True)
    ref_id = models.CharField(max_length=255, null=True, blank=True)
    version = models.IntegerField(default=1)
    provider = models.CharField(max_length=255, null=True, blank=True)
    translations = models.JSONField(default=dict, blank=True)
    profile = models.JSONField(default=dict, blank=True)
    feature_flags = models.JSONField(default=dict, blank=True)
    scaffolded_objects = models.JSONField(default=list, blank=True)
    steps = models.JSONField(default=list, blank=True)
    dependencies = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PresetJourney(NameDescriptionMixin, FolderMixin):
    """Instance created when a user applies a preset definition."""

    preset = models.ForeignKey(
        Preset,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="journeys",
    )
    applied_version = models.IntegerField(default=1)
    sequence = models.PositiveIntegerField(default=1)
    project = models.ForeignKey(
        "pmbok.Project",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="journeys",
        verbose_name=_("Project"),
    )
    object_refs = models.JSONField(default=dict)
    applied_at = models.DateTimeField(auto_now_add=True)
    applied_by = models.ForeignKey(
        User, null=True, on_delete=models.SET_NULL, related_name="preset_journeys"
    )

    class Meta:
        ordering = ["-applied_at"]

    def __str__(self):
        return self.name


class PresetJourneyStep(AbstractBaseModel):
    """A step in a preset journey with explicit completion tracking."""

    class Status(models.TextChoices):
        NOT_STARTED = "not_started", _("Not Started")
        IN_PROGRESS = "in_progress", _("In Progress")
        DONE = "done", _("Done")
        SKIPPED = "skipped", _("Skipped")
        NOT_APPLICABLE = "not_applicable", _("Not applicable")

    class Kind(models.TextChoices):
        ACTIVITY = "activity", _("Activity")
        GATE = "gate", _("Gate")

    journey = models.ForeignKey(
        PresetJourney, related_name="steps", on_delete=models.CASCADE
    )
    key = models.CharField(max_length=100)
    order = models.IntegerField()
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    translations = models.JSONField(null=True, blank=True)
    target_model = models.CharField(max_length=100, blank=True, null=True)
    target_ref = models.CharField(max_length=100, blank=True, null=True)
    target_url = models.CharField(max_length=255, blank=True, null=True)
    target_params = models.JSONField(null=True, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.ACTIVITY)
    phase = models.CharField(max_length=50, blank=True, default="")
    tiers = models.JSONField(
        default=list,
        blank=True,
        help_text=_("Security tiers that need this step; empty means all"),
    )
    # GFKs do not cascade; this cleans up the step's links on delete.
    produced_links = GenericRelation(
        ProducedObjectLink,
        content_type_field="source_content_type",
        object_id_field="source_object_id",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.NOT_STARTED
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL
    )
    notes = models.TextField(blank=True)

    IAM_SCOPE_FIELD = "journey"

    class Meta:
        ordering = ["order"]
        unique_together = [["journey", "key"]]

    @property
    def get_title_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale = get_language() or "en"
        locale = locale.split("-")[0]
        locale_translations = translations.get(locale, {})
        return locale_translations.get("title", self.title)

    @property
    def get_description_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale = get_language() or "en"
        locale = locale.split("-")[0]
        locale_translations = translations.get(locale, {})
        return locale_translations.get("description", self.description)

    @property
    def get_phase_translated(self) -> str:
        translations = self.translations if self.translations else {}
        locale = get_language() or "en"
        locale = locale.split("-")[0]
        locale_translations = translations.get(locale, {})
        return locale_translations.get("phase", self.phase)

    def __str__(self):
        return f"{self.journey.name} - {self.title}"


common_exclude = ["created_at", "updated_at"]

auditlog.register(
    ReferenceControl,
    exclude_fields=common_exclude,
)
auditlog.register(
    AppliedControl,
    m2m_fields={"owner", "evidences"},
    exclude_fields=common_exclude,
)
auditlog.register(
    Threat,
    exclude_fields=common_exclude,
)
auditlog.register(
    ComplianceAssessment,
    m2m_fields={"authors"},
    exclude_fields=common_exclude,
)
auditlog.register(
    RequirementAssessment,
    m2m_fields={"applied_controls", "evidences"},
    exclude_fields=common_exclude,
)
auditlog.register(
    Answer,
    m2m_fields={"selected_choices"},
    exclude_fields=common_exclude,
)
auditlog.register(
    RiskAssessment,
    m2m_fields={"authors"},
    exclude_fields=common_exclude,
)
auditlog.register(
    RiskScenario,
    m2m_fields={"owner", "applied_controls", "existing_applied_controls", "incidents"},
    exclude_fields=common_exclude,
)
auditlog.register(
    FindingsAssessment,
    m2m_fields={"authors"},
    exclude_fields=common_exclude,
)
auditlog.register(
    Finding,
    m2m_fields={"applied_controls", "owner"},
    exclude_fields=common_exclude,
)
auditlog.register(
    Framework,
    exclude_fields=common_exclude,
)
auditlog.register(
    RiskAcceptance,
    m2m_fields={"risk_scenarios"},
    exclude_fields=common_exclude,
)
auditlog.register(
    Perimeter,
    exclude_fields=common_exclude,
)
auditlog.register(
    Evidence,
    exclude_fields=common_exclude,
)
auditlog.register(
    Asset,
    exclude_fields=common_exclude,
    m2m_fields={"parent_assets"},
)
auditlog.register(
    SecurityException,
    exclude_fields=common_exclude,
)
auditlog.register(
    Vulnerability,
    m2m_fields={"owner", "evidences"},
    exclude_fields=common_exclude,
)
auditlog.register(
    Incident,
    m2m_fields={"applied_controls", "task_templates", "vulnerabilities"},
    exclude_fields=common_exclude,
)
auditlog.register(
    TimelineEntry,
    exclude_fields=common_exclude,
)
auditlog.register(
    Comment,
    exclude_fields=common_exclude,
)
auditlog.register(
    Terminology,
    exclude_fields=common_exclude,
)
auditlog.register(
    EvidenceRevision,
    exclude_fields=common_exclude,
)
auditlog.register(
    OrganisationIssue,
    exclude_fields=common_exclude,
)
auditlog.register(
    OrganisationObjective,
    exclude_fields=common_exclude,
)
auditlog.register(
    Campaign,
    exclude_fields=common_exclude,
)
auditlog.register(
    TaskNode,
    exclude_fields=common_exclude,
)
auditlog.register(
    TaskTemplate,
    exclude_fields=common_exclude,
)
auditlog.register(
    RequirementAssignment,
    exclude_fields=common_exclude,
    m2m_fields={"actor", "requirement_assessments"},
)
auditlog.register(
    QuickFormResponse,
    exclude_fields=common_exclude,
    m2m_fields={"respondents", "reviewers"},
)
auditlog.register(
    Preset,
    exclude_fields=common_exclude,
)
auditlog.register(
    PresetJourney,
    exclude_fields=common_exclude,
)
auditlog.register(
    PresetJourneyStep,
    exclude_fields=common_exclude,
)
auditlog.register(
    LibraryDraft,
    # The document blob changes on every autosave; the auditable event is the
    # publication, captured on the stored/loaded library side.
    exclude_fields=common_exclude + ["content"],
)


class CustomEmailTemplate(AbstractBaseModel, FolderMixin):
    """
    Allows admins to override built-in email notification templates.
    Each record overrides one template for one language.
    The model lives in core so migrations are straightforward.
    Access is gated by the enterprise viewset and UI.
    """

    template_key = models.CharField(
        max_length=100,
        help_text=_("Template identifier, e.g. 'expired_controls'"),
    )
    language = models.CharField(
        max_length=10,
        help_text=_("Language code, e.g. 'en', 'fr'"),
    )
    subject = models.CharField(
        max_length=500,
        help_text=_("Email subject line, supports ${variable} substitution"),
    )
    body = models.TextField(
        help_text=_("Email body, supports ${variable} substitution"),
    )
    is_active = models.BooleanField(default=True)

    fields_to_check = ["template_key", "language"]

    def __str__(self):
        return f"{self.template_key} ({self.language})"


class CustomWordTemplate(AbstractBaseModel, FolderMixin):
    """
    Allows admins to override built-in Word report templates (.docx).
    Each record overrides one template for one language.
    Access is gated by the enterprise viewset and UI.
    """

    template_key = models.CharField(
        max_length=100,
        help_text=_("Template identifier, e.g. 'audit_report'"),
    )
    language = models.CharField(
        max_length=10,
        help_text=_("Language code, e.g. 'en', 'fr'"),
    )
    file = models.FileField(
        upload_to="custom_word_templates/",
        validators=[
            FileExtensionValidator(["docx", "typ"]),
            validate_file_size,
            validate_report_template_file_name,
        ],
        help_text=_("Custom .docx or .typ template file"),
    )
    is_active = models.BooleanField(default=True)

    fields_to_check = ["template_key", "language"]

    def __str__(self):
        return f"{self.template_key} ({self.language})"


class CustomDocHtmlTemplate(AbstractBaseModel, FolderMixin):
    """
    Allows admins to override built-in HTML render templates (WeasyPrint PDF
    layouts, etc.). Each record overrides one template for one language.
    Access is gated by the enterprise viewset and UI.
    """

    template_key = models.CharField(
        max_length=100,
        help_text=_("Template identifier, e.g. 'document_pdf'"),
    )
    language = models.CharField(
        max_length=10,
        help_text=_("Language code, e.g. 'en', 'fr'"),
    )
    file = models.FileField(
        upload_to="custom_html_templates/",
        validators=[
            FileExtensionValidator(["html"]),
            validate_file_size,
            validate_html_template_file_name,
        ],
        help_text=_("Custom .html template file (Django template syntax)"),
    )
    is_active = models.BooleanField(default=True)

    fields_to_check = ["template_key", "language"]

    def __str__(self):
        return f"{self.template_key} ({self.language})"


class DemoManifest(models.Model):
    """What the demo seeder created in a domain, so it can be told apart from
    user data. Deleted with its domain."""

    domain = models.OneToOneField(
        Folder, on_delete=models.CASCADE, related_name="demo_manifest"
    )
    version = models.PositiveIntegerField()
    anchor = models.DateField()
    contents = models.JSONField(default=list, help_text="[model label, pk] pairs")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Internal bookkeeping with no API: never resolved through IAM.
    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    def __str__(self):
        return f"demo v{self.version} in {self.domain}"


# actions - 0: create, 1: update, 2: delete

auditlog.register(
    Team,
    m2m_fields={"members", "deputies", "user_groups"},
    exclude_fields=common_exclude,
)
auditlog.register(ValidationFlow, exclude_fields=common_exclude)
auditlog.register(ValidationFlowItem, exclude_fields=common_exclude)
auditlog.register(ValidationStage, exclude_fields=common_exclude)
auditlog.register(StageApprover, exclude_fields=common_exclude)
auditlog.register(StoredLibrary, exclude_fields=common_exclude)
auditlog.register(LoadedLibrary, exclude_fields=common_exclude)
auditlog.register(RiskMatrix, exclude_fields=common_exclude)
auditlog.register(CustomEmailTemplate, exclude_fields=common_exclude)
auditlog.register(CustomWordTemplate, exclude_fields=common_exclude)


class EvidenceRequestLink(AbstractBaseModel):
    """Experimental: an evidence marked by hand as answering one request of an
    audit guide. Keyed by the guide and the domain of the audit where it was
    made, not the audit: it holds at every audit of that domain."""

    IAM_SCOPE_FIELD = "evidence"

    evidence = models.ForeignKey(
        Evidence, on_delete=models.CASCADE, related_name="guide_request_links"
    )
    # Framework URN the guide is written for, entry (requirement number) and
    # request id inside it; ids are never reused, so the link stays stable.
    guide = models.CharField(max_length=255)
    entry = models.CharField(max_length=64)
    request = models.CharField(max_length=16)
    # The audited domain, not the evidence's: it stays if the audit moves.
    domain = models.ForeignKey(Folder, on_delete=models.CASCADE, related_name="+")
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["evidence", "guide", "entry", "request", "domain"],
                name="unique_evidence_request_link",
            )
        ]


class AuditPreparation(AbstractBaseModel):
    """Experimental: what an organisation decides while preparing one audit
    with the auditor pre-read. Created on the first stored decision."""

    # Scoped by its audit's domain, so it follows the audit if it moves.
    IAM_SCOPE_FIELD = "compliance_assessment"

    class Stage(models.TextChoices):
        STAGE_1 = "stage_1", _("Stage 1")
        STAGE_2 = "stage_2", _("Stage 2")
        SURVEILLANCE = "surveillance", _("Surveillance")
        RECERTIFICATION = "recertification", _("Recertification")

    compliance_assessment = models.OneToOneField(
        ComplianceAssessment, on_delete=models.CASCADE, related_name="preparation"
    )
    # Guide forced for a framework the numbering only partly matches; blank
    # means the one resolved automatically.
    guide = models.CharField(max_length=255, blank=True)
    stage = models.CharField(max_length=20, choices=Stage.choices, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    certification_body = models.ForeignKey(
        "tprm.Entity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    auditors = models.CharField(max_length=255, blank=True)
    # Last person who changed the preparation: who to send a missing document to.
    updated_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # Hook for later: the real audit's result, to set against the forecast.
    findings_assessment = models.ForeignKey(
        FindingsAssessment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    def clean(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValidationError(
                {"end_date": _("The audit cannot end before it starts")}
            )


class AuditPreparationSetAside(AbstractBaseModel):
    """A request of the guide that does not apply to this audit, and why."""

    IAM_SCOPE_FIELD = "preparation"

    preparation = models.ForeignKey(
        AuditPreparation, on_delete=models.CASCADE, related_name="set_asides"
    )
    # Request ids belong to a guide: another guide's "r1" is another document.
    guide = models.CharField(max_length=255)
    entry = models.CharField(max_length=64)
    request = models.CharField(max_length=16)
    reason = models.TextField()
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["preparation", "guide", "entry", "request"],
                name="unique_preparation_set_aside",
            )
        ]


class AuditRehearsal(AbstractBaseModel):
    """One practice run of a guide question, with a coach or a mock auditor.
    Kept apart from readiness: it records how answering went, not what is on file."""

    IAM_SCOPE_FIELD = "preparation"

    class Persona(models.TextChoices):
        COACH = "coach", _("Coach")
        AUDITOR = "auditor", _("Auditor")

    class Verdict(models.TextChoices):
        SOLID = "solid", _("Solid")
        SHAKY = "shaky", _("Shaky")
        NONCONFORMITY_RISK = "nc_risk", _("Would draw a nonconformity")

    preparation = models.ForeignKey(
        AuditPreparation, on_delete=models.CASCADE, related_name="rehearsals"
    )
    guide = models.CharField(max_length=255)
    entry = models.CharField(max_length=64)
    # blank: a coach run on the whole requirement
    question = models.CharField(max_length=16, blank=True)
    persona = models.CharField(max_length=16, choices=Persona.choices)
    verdict = models.CharField(max_length=16, choices=Verdict.choices, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]


class AuditPreparationRole(AbstractBaseModel):
    """Who answers for one interview role of the guide (ciso, hr, dpo...)."""

    IAM_SCOPE_FIELD = "preparation"

    preparation = models.ForeignKey(
        AuditPreparation, on_delete=models.CASCADE, related_name="roles"
    )
    role = models.CharField(max_length=32)
    actors = models.ManyToManyField(Actor, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["preparation", "role"], name="unique_preparation_role"
            )
        ]


class AuditPreparationSession(AbstractBaseModel):
    """When and where one session of the guide takes place, and who attends."""

    IAM_SCOPE_FIELD = "preparation"

    preparation = models.ForeignKey(
        AuditPreparation, on_delete=models.CASCADE, related_name="sessions"
    )
    session = models.CharField(max_length=32)
    date = models.DateField(null=True, blank=True)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    location = models.CharField(max_length=255, blank=True)
    attendees = models.ManyToManyField(Actor, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["preparation", "session"], name="unique_preparation_session"
            )
        ]

    def clean(self):
        if self.start_time and self.end_time and self.start_time > self.end_time:
            raise ValidationError(
                {"end_time": _("The session cannot end before it starts")}
            )


class AuditGuide(ReferentialObjectMixin, I18nObjectMixin):
    """Experimental: what a certification auditor will ask per requirement of a
    framework (questions, records, sampling, pitfalls) and the sessions they run.
    Ships in libraries, so anyone can load their own wording and content.

    `entries` is keyed by the requirement number the guide is written for (the
    URN suffix, e.g. "a.5.18"); every item has an id, stable across versions,
    that translations, pairings and set-asides key on. `translations` holds, per
    locale, `name`/`description` and the item texts keyed the same way.
    """

    library = models.ForeignKey(
        LoadedLibrary,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="audit_guides",
    )
    framework_urn = models.CharField(max_length=255)
    entries = models.JSONField(default=dict)
    sessions = models.JSONField(default=list)

    @staticmethod
    def fields_from(data: dict) -> dict:
        """Model fields from a guide as written in a library, its requirement
        numbers normalized the way requirements are matched ("A.05.18" -> "a.5.18")."""
        from core.auditor_preread import normalize_key

        def keyed(entries):
            return {normalize_key(k): v for k, v in (entries or {}).items()}

        translations = {
            locale: {**t, "entries": keyed(t.get("entries"))} if "entries" in t else t
            for locale, t in (data.get("translations") or {}).items()
        }
        return {
            "ref_id": data["ref_id"],
            "name": data.get("name"),
            "description": data.get("description"),
            "framework_urn": data["framework"].lower(),
            "entries": keyed(data.get("entries")),
            "sessions": [
                {**s, "members": [normalize_key(m) for m in s.get("members") or []]}
                for s in data.get("sessions") or []
            ],
            "translations": translations,
        }

    class Meta:
        verbose_name = _("Audit guide")
        verbose_name_plural = _("Audit guides")
