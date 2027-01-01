import uuid
from datetime import date, datetime
from itertools import chain, islice

from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from typing import (
    ClassVar,
    Literal,
    Final,
    Iterable,
)

from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.prefetch import GenericPrefetch
from django.utils import timezone
from auditlog.registry import auditlog

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MinValueValidator,
)
from django.db import models, transaction
from django.db.models import F, Q
from django.db.models.query import QuerySet
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from iam.models import Folder, FolderMixin, User, UserGroup


from core.utils import UserGroupCodename

from ..base_models import (
    AutoRefIdMixin,
    AbstractBaseModel,
    ActorSyncManager,
    ActorSyncMixin,
    ETADueDateMixin,
    NameDescriptionMixin,
)
from ..utils import (
    update_selected_implementation_groups,
)
from ..validators import (
    validate_html_template_file_name,
    validate_report_template_file_name,
    validate_file_size,
    JSONSchemaInstanceValidator,
)
from collections import defaultdict
from .assessments import (
    Assessment,
    Campaign,
    ComplianceAssessment,
    ProducedObjectLink,
    RequirementAssessment,
    RequirementAssignment,
    RiskAssessment,
    RiskScenario,
)
from .base import (
    FilteringLabelMixin,
    I18nObjectMixin,
    ReferentialObjectMixin,
    Severity,
    _defer_once,
    defer_outcome_evaluation,
)
from .domain import (
    AppliedControl,
    Asset,
    Comment,
    CommitmentMixin,
    Evidence,
    EvidenceRevision,
    Incident,
    OrganisationIssue,
    OrganisationObjective,
    Perimeter,
    SecurityException,
    TimelineEntry,
    Vulnerability,
)
from .library import LibraryDraft, LoadedLibrary, StoredLibrary
from .referential import (
    Framework,
    Question,
    QuickForm,
    QuickFormPage,
    ReferenceControl,
    RequirementNode,
    RiskMatrix,
    Terminology,
    Threat,
)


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

    @staticmethod
    def approver_can_decide(approver, folder, scenarios) -> bool:
        """Whether `approver` holds approve_riskacceptance on `folder` and on the
        folders of the risk assessments behind `scenarios`."""
        from django.contrib.auth.models import Permission
        from iam.models import RoleAssignment

        folders = {folder} | set(
            Folder.objects.filter(
                id__in=RiskScenario.objects.filter(
                    id__in=[s.id for s in scenarios]
                ).values("risk_assessment__folder")
            )
        )
        perm = Permission.objects.get(codename="approve_riskacceptance")
        return all(RoleAssignment.is_access_allowed(approver, perm, f) for f in folders)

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
    # Who approves each gate, by step key: {"stages": [...], "domains": {folder id:
    # stages}}. Not part of the library, so its updates leave it alone.
    default_approvers = models.JSONField(default=dict, blank=True, editable=False)

    class Meta:
        ordering = ["name"]

    @property
    def gates(self) -> list[dict]:
        return [
            step
            for step in self.steps or []
            if step.get("kind") == PresetJourneyStep.Kind.GATE
        ]

    @property
    def for_projects(self) -> bool:
        """Its steps depend on a security tier, which only a project gives them.
        Projects start library presets only."""
        return self.urn is not None and any(
            step.get("tiers") for step in self.steps or []
        )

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
    # The last approval asked for a gate; `core.gates` keeps the step in line with it.
    validation_flow = models.ForeignKey(
        ValidationFlow,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="journey_steps",
    )
    # Its approvers come from the preset: the requester cannot change them.
    approvers_fixed = models.BooleanField(default=False, editable=False)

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
    # Binary: the audit diff str()s every field.
    exclude_fields=[*common_exclude, "timestamp_token"],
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
    Allows admins to override built-in report templates: Word documents (.docx),
    PDF layouts (.typ) and PowerPoint decks (.pptx).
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
            FileExtensionValidator(["docx", "typ", "pptx"]),
            validate_file_size,
            validate_report_template_file_name,
        ],
        help_text=_("Custom .docx, .typ or .pptx template file"),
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
