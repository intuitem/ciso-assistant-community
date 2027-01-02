import re

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from auditlog.registry import auditlog

from core.base_models import AbstractBaseModel
from core.models import (
    AppliedControl,
    Evidence,
    EvidenceRevision,
    FilteringLabelMixin,
    I18nObjectMixin,
    Policy,
)
from core.validators import validate_file_name, validate_file_size
from iam.models import FolderMixin, Folder, User


class DocumentContainer(AbstractBaseModel, FolderMixin, FilteringLabelMixin):
    """Language-independent identity of a managed document.

    Groups its per-locale ``ManagedDocument`` realizations and owns the
    language-independent facts (type, folder, name) plus the typed object
    links (Stream E.1). Links are purely associative — they never drive the
    document's folder or publication state.
    """

    class DocumentType(models.TextChoices):
        POLICY = "policy", _("Policy")
        PROCEDURE = "procedure", _("Procedure")
        CHARTER = "charter", _("Charter")
        RECORD = "record", _("Record")
        MEETING_MINUTES = "meeting_minutes", _("Meeting minutes")
        STANDARD = "standard", _("Standard")
        PLAN = "plan", _("Plan")
        MANUAL = "manual_document", _("Manual")
        OTHER = "other", _("Other")

    document_type = models.CharField(
        max_length=20,
        choices=DocumentType.choices,
        default=DocumentType.POLICY,
        verbose_name=_("Document type"),
    )
    ref_id = models.CharField(
        max_length=100, blank=True, default="", verbose_name=_("Reference ID")
    )
    name = models.CharField(max_length=200, blank=True, verbose_name=_("Name"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    classification = models.ForeignKey(
        "core.ClassificationLevel",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Classification"),
    )

    # Typed object links (Stream E.1). Applied controls and policies are not among
    # them: a document is attached to those through its evidence, and
    # `applied_controls` / `policies` below are views of that.
    task_templates = models.ManyToManyField(
        "core.TaskTemplate", blank=True, related_name="documents"
    )
    processings = models.ManyToManyField(
        "privacy.Processing", blank=True, related_name="documents"
    )
    assets = models.ManyToManyField("core.Asset", blank=True, related_name="documents")
    # When set, only these actors may approve or request changes on a revision, and
    # they are the ones asked when one is submitted for review.
    reviewers = models.ManyToManyField(
        "core.Actor",
        blank=True,
        related_name="reviewed_document_containers",
        verbose_name=_("Reviewers"),
    )

    fields_to_check = ["name"]

    class Meta:
        verbose_name = _("Document container")
        verbose_name_plural = _("Document containers")
        # Read access limited to the revision in force: no drafts, history or diffs.
        permissions = [
            (
                "view_published_documentcontainer",
                "Can view published document containers",
            )
        ]

    def save(self, *args, **kwargs):
        old = None
        if self.pk:
            old = (
                DocumentContainer.objects.filter(pk=self.pk)
                .values("folder_id", "name", "ref_id")
                .first()
            )
        propagate = bool(old) and old["folder_id"] != self.folder_id
        renamed = bool(old) and (old["name"], old["ref_id"]) != (
            self.name,
            self.ref_id,
        )
        with transaction.atomic():
            super().save(*args, **kwargs)
            if old is None:
                # Every document has its evidence, as every user has its actor.
                self.ensure_evidence()
            # Children denormalize folder from the container, so a
            # container move/publish must reach the already-saved rows too.
            if propagate:
                fields = {"folder_id": self.folder_id}
                self.documents.update(**fields)
                DocumentRevision.objects.filter(document__container=self).update(
                    **fields
                )
                DocumentAttachment.objects.filter(document__container=self).update(
                    **fields
                )
                DocumentEdit.objects.filter(revision__document__container=self).update(
                    **fields
                )
                Evidence.objects.filter(document=self).update(**fields)
                EvidenceRevision.objects.filter(evidence__document=self).update(
                    **fields
                )
            if renamed:
                Evidence.objects.filter(document=self).update(name=self.evidence_name)

    @property
    def evidence_name(self) -> str:
        """What the document's evidence is called: it has no name of its own."""
        return self.name or self.ref_id or str(self.id)

    def ensure_evidence(self) -> Evidence:
        """The builtin evidence of this document, created with it. Empty until the
        first publication files a revision on it."""
        evidence, _created = Evidence.objects.get_or_create(
            document=self,
            defaults={"name": self.evidence_name, "folder": self.folder},
        )
        return evidence

    # A document is attached to an applied control or a policy through its
    # evidence. These two are views of that list, policies apart, kept for the
    # API fields and the filters that carried the former links. Which document
    # is the text of a policy is a separate fact: `AppliedControl.document`,
    # read from here as `text_of`.
    @property
    def applied_controls(self):
        return AppliedControl.objects.filter(evidences__document=self).exclude(
            category="policy"
        )

    @property
    def policies(self):
        return Policy.objects.filter(evidences__document=self)

    def attach_to(self, controls) -> None:
        """Attach this document to applied controls or policies: its evidence
        becomes theirs."""
        self.ensure_evidence().applied_controls.add(*controls)

    def detach_from(self, controls) -> None:
        self.ensure_evidence().applied_controls.remove(*controls)

    def __str__(self):
        return self.name or str(self.id)

    def may_review(self, user) -> bool:
        """With no reviewers set, review is open to anyone the permissions allow."""
        if not self.reviewers.exists():
            return True
        from core.models import Actor

        return self.reviewers.filter(
            id__in=[a.id for a in Actor.get_all_for_user(user)]
        ).exists()


class ManagedDocument(AbstractBaseModel, FolderMixin, I18nObjectMixin):
    """A single-locale realization of a DocumentContainer, owning the versioned
    content (its DocumentRevision chain) and per-locale lifecycle."""

    container = models.ForeignKey(
        DocumentContainer,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="documents",
    )
    name = models.CharField(max_length=200, blank=True, verbose_name=_("Name"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    current_revision = models.ForeignKey(
        "DocumentRevision",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    template_used = models.CharField(max_length=200, null=True, blank=True)

    fields_to_check = ["container", "locale"]

    class Meta:
        verbose_name = _("Managed document")
        verbose_name_plural = _("Managed documents")

    folder_from = "container"

    def save(self, *args, **kwargs):
        if self.container_id:
            self.folder = self.container.folder

        super().save(*args, **kwargs)

    @property
    def display_name(self):
        if self.name:
            return self.name
        if self.container_id and self.container.name:
            return self.container.name
        return str(self.id)

    def __str__(self):
        return self.display_name


class DocumentRevision(AbstractBaseModel, FolderMixin):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        IN_REVIEW = "in_review", _("In review")
        CHANGE_REQUESTED = "change_requested", _("Change requested")
        VALIDATED = "validated", _("Validated")
        PUBLISHED = "published", _("Published")
        DEPRECATED = "deprecated", _("Deprecated")

    # `reviewer` is also written by mark_change_requested(), so it only means
    # "approver" once the revision reached one of these.
    APPROVED_STATUSES = frozenset(
        {Status.VALIDATED, Status.PUBLISHED, Status.DEPRECATED}
    )

    ACTIVE_STATUSES = frozenset(
        {Status.DRAFT, Status.CHANGE_REQUESTED, Status.IN_REVIEW, Status.VALIDATED}
    )

    document = models.ForeignKey(
        ManagedDocument, on_delete=models.CASCADE, related_name="revisions"
    )
    version_number = models.PositiveIntegerField(default=1)
    content = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DRAFT
    )
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authored_doc_revisions",
    )
    reviewer = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_doc_revisions",
    )
    reviewer_comments = models.TextField(null=True, blank=True)
    change_summary = models.CharField(max_length=500, blank=True)
    pdf_snapshot = models.FileField(
        null=True,
        blank=True,
        validators=[validate_file_size, validate_file_name],
    )

    class Source(models.TextChoices):
        AUTHORED = "authored", _("Authored")
        UPLOADED = "uploaded", _("Uploaded")
        LINK = "link", _("Linked")

    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.AUTHORED
    )
    # Source-of-truth file for uploaded revisions (authored revisions render
    # markdown from `content` instead).
    file = models.FileField(
        null=True,
        blank=True,
        validators=[validate_file_size, validate_file_name],
    )
    # Source-of-truth URL for linked revisions (the document lives externally).
    url = models.URLField(blank=True, max_length=2048)
    published_at = models.DateTimeField(null=True, blank=True)
    editing_user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    editing_since = models.DateTimeField(null=True, blank=True)

    fields_to_check = ["document", "version_number"]

    class Meta:
        ordering = ["-version_number"]
        verbose_name = _("Document revision")
        verbose_name_plural = _("Document revisions")

    @classmethod
    def from_db(cls, db, field_names, values, *, fetch_mode=None):
        instance = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        if "content" in field_names:
            instance._loaded_content = instance.content
        return instance

    folder_from = "document"

    def save(self, *args, **kwargs):
        self.folder = self.document.folder

        if self.source == self.Source.UPLOADED and not self.file:
            raise ValidationError("Uploaded revisions require a file.")
        if self.status == self.Status.DRAFT:
            existing = self.document.revisions.filter(status=self.Status.DRAFT).exclude(
                pk=self.pk
            )
            if existing.exists():
                raise ValidationError("Only one draft revision allowed per document.")
            # CHANGE_REQUESTED is let through: replacing a returned file or link
            # opens a new version, which keeps the reviewed one in the history.
            if (
                self._state.adding
                and self.document.revisions.filter(
                    status__in=(self.Status.IN_REVIEW, self.Status.VALIDATED)
                ).exists()
            ):
                raise ValidationError(
                    "This document has a revision in review or awaiting publication."
                )
        content_changed = getattr(self, "_loaded_content", None) != self.content
        super().save(*args, **kwargs)
        self._loaded_content = self.content
        # References are derived from content only — skip the recompute (and its
        # per-document scan) on status-only transitions and other no-content saves.
        if content_changed and self.document.container_id:
            recompute_references(self.document.container)

    def validate(self, reviewer=None):
        """Validate this revision: mark as approved, pending publication."""
        self.status = self.Status.VALIDATED
        if reviewer:
            self.reviewer = reviewer
        self.save()

    @property
    def is_approved(self):
        # Publishing a newer revision also deprecates unapproved ones.
        if self.status == self.Status.DEPRECATED:
            return self.published_at is not None
        return self.status in self.APPROVED_STATUSES

    def publish(self):
        """Publish this revision: set PUBLISHED, deprecate old, set as current."""
        with transaction.atomic():
            self.status = self.Status.PUBLISHED
            self.published_at = timezone.now()
            self.save()

            # Older revisions still in progress are retired too: publishing one
            # later would put its older text back in force.
            self.document.revisions.filter(
                version_number__lt=self.version_number,
                status__in=[*self.ACTIVE_STATUSES, self.Status.PUBLISHED],
            ).update(status=self.Status.DEPRECATED)

            # Set as current revision
            self.document.current_revision = self
            self.document.save()

            self._file_evidence_revision()

    def _file_evidence_revision(self):
        """A publication files one revision on the document's evidence, which
        makes it hold something and count wherever evidence is read."""
        container = self.document.container
        if container is None:
            return
        # Locked so two publications, in two languages, number their revisions
        # one after the other.
        evidence = Evidence.objects.select_for_update().get(
            pk=container.ensure_evidence().pk
        )
        if evidence.revisions.filter(document_revision=self).exists():
            return
        latest = evidence.revisions.aggregate(models.Max("version"))["version__max"]
        EvidenceRevision.objects.create(
            evidence=evidence,
            document_revision=self,
            version=(latest or 0) + 1,
            uploaded_by=self.author,
            # The document was approved to be published: nothing left to review.
            review_status=EvidenceRevision.ReviewStatus.APPROVED,
            reviewed_by=self.reviewer,
            reviewed_at=self.published_at,
        )
        if evidence.status != Evidence.Status.APPROVED:
            Evidence.objects.filter(pk=evidence.pk).update(
                status=Evidence.Status.APPROVED
            )

    def mark_change_requested(self, reviewer=None, comments=""):
        """Mark this revision as needing changes."""
        self.status = self.Status.CHANGE_REQUESTED
        if reviewer:
            self.reviewer = reviewer
        self.reviewer_comments = comments
        self.save()

    def delete(self, *args, **kwargs):
        container = (
            self.document.container
            if self.document_id and self.document.container_id
            else None
        )
        super().delete(*args, **kwargs)
        # Files go through the shared pre_delete handler, which waits for commit
        # and keeps a name another row still uses.
        if container:
            recompute_references(container)

    def __str__(self):
        return f"{self.document.display_name} v{self.version_number}"


class DocumentAttachment(AbstractBaseModel, FolderMixin):
    """Image or file attached to a managed document, for embedding in markdown."""

    document = models.ForeignKey(
        ManagedDocument,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    file = models.FileField(
        validators=[validate_file_size, validate_file_name],
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="document_attachments",
    )

    fields_to_check = []

    class Meta:
        verbose_name = _("Document attachment")
        verbose_name_plural = _("Document attachments")

    folder_from = "document"

    def save(self, *args, **kwargs):
        self.folder = self.document.folder
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Attachment for {self.document.display_name}"


class DocumentEdit(AbstractBaseModel, FolderMixin):
    """Tracks each save of a draft revision for edit history."""

    revision = models.ForeignKey(
        DocumentRevision,
        on_delete=models.CASCADE,
        related_name="edits",
    )
    editor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="document_edits",
    )
    summary = models.CharField(max_length=500, blank=True)
    content_snapshot = models.TextField(blank=True)

    fields_to_check = []

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Document edit")
        verbose_name_plural = _("Document edits")

    folder_from = "revision"

    def save(self, *args, **kwargs):
        self.folder = self.revision.folder
        super().save(*args, **kwargs)

    def __str__(self):
        editor_str = self.editor.email if self.editor else "unknown"
        return f"Edit by {editor_str} on {self.created_at}"


MAX_EDITS_PER_REVISION = 20


def record_document_edit(revision, editor, previous_content):
    """Snapshot a draft's content change, keeping the most recent entries. One
    place, so the editor's PATCH and a workflow leave the same history."""
    if (
        revision.status != DocumentRevision.Status.DRAFT
        or revision.content == previous_content
    ):
        return
    DocumentEdit.objects.create(
        revision=revision,
        editor=editor,
        summary=revision.change_summary or "",
        content_snapshot=revision.content,
    )
    keep = revision.edits.order_by("-created_at").values_list("pk", flat=True)[
        :MAX_EDITS_PER_REVISION
    ]
    revision.edits.exclude(pk__in=list(keep)).delete()


class DocumentTemplate(AbstractBaseModel, FolderMixin, I18nObjectMixin):
    """A reusable content skeleton for seeding a document's markdown.

    Built-ins are synced from ``backend/library/policy_templates/`` by the
    ``sync_document_templates`` management command; customers can add their own.
    Locale variants of one logical template share a ``ref_id``.
    """

    document_type = models.CharField(
        max_length=20,
        choices=DocumentContainer.DocumentType.choices,
        default=DocumentContainer.DocumentType.POLICY,
        verbose_name=_("Document type"),
    )
    ref_id = models.CharField(max_length=100, verbose_name=_("Reference"))
    name = models.CharField(max_length=200, verbose_name=_("Name"))
    description = models.TextField(blank=True, verbose_name=_("Description"))
    provider = models.CharField(
        max_length=200, blank=True, default="", verbose_name=_("Provider")
    )
    content = models.TextField(blank=True)
    builtin = models.BooleanField(default=False)
    fields_to_check = ["ref_id", "locale"]

    class Meta:
        verbose_name = _("Document template")
        verbose_name_plural = _("Document templates")
        constraints = [
            models.UniqueConstraint(
                fields=["ref_id", "locale"], name="unique_template_ref_locale"
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.locale})"


# --- Document-to-document references (computed from content hyperlinks) --------

# Canonical internal link scheme authored in markdown: [Label](document:<uuid>)
DOCUMENT_LINK_RE = re.compile(
    r"document:([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


def parse_document_links(content: str) -> set[str]:
    """Extract referenced container ids from markdown content."""
    return set(DOCUMENT_LINK_RE.findall(content or ""))


class DocumentReference(AbstractBaseModel):
    """A directed edge between two DocumentContainers, derived from the content's
    `document:<id>` hyperlinks. System-maintained (never user-edited)."""

    source_container = models.ForeignKey(
        "DocumentContainer",
        on_delete=models.CASCADE,
        related_name="outgoing_references",
    )
    target_container = models.ForeignKey(
        "DocumentContainer",
        on_delete=models.CASCADE,
        related_name="incoming_references",
    )
    fields_to_check = []

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_container", "target_container"],
                name="unique_document_reference",
            )
        ]
        verbose_name = _("Document reference")
        verbose_name_plural = _("Document references")

    def __str__(self):
        return f"{self.source_container_id} -> {self.target_container_id}"


def recompute_references(container) -> None:
    """Rebuild `container`'s outgoing references from the current content of its
    per-locale documents. Drops self-links and dangling ids. Idempotent."""
    target_ids: set[str] = set()
    for doc in container.documents.all():
        rev = doc.revisions.first()  # latest by version_number (Meta ordering)
        if rev and rev.content:
            target_ids |= parse_document_links(rev.content)
    target_ids.discard(str(container.id))
    valid = set(
        str(i)
        for i in DocumentContainer.objects.filter(id__in=target_ids).values_list(
            "id", flat=True
        )
    )
    with transaction.atomic():
        DocumentReference.objects.filter(source_container=container).exclude(
            target_container_id__in=valid
        ).delete()
        existing = set(
            str(t)
            for t in DocumentReference.objects.filter(
                source_container=container
            ).values_list("target_container_id", flat=True)
        )
        DocumentReference.objects.bulk_create(
            [
                DocumentReference(source_container=container, target_container_id=t)
                for t in (valid - existing)
            ],
            ignore_conflicts=True,
        )


common_exclude = ["created_at", "updated_at"]

# Registered so document work leaves an audit trail — and, through it, fires the
# engine's internal-event triggers, which derive their model list from this
# registry.
auditlog.register(
    DocumentContainer,
    m2m_fields={"task_templates", "assets"},
    exclude_fields=common_exclude,
)
auditlog.register(ManagedDocument, exclude_fields=common_exclude)
auditlog.register(
    DocumentRevision,
    # `content` is excluded, so a content-only save writes no log row: DocumentEdit
    # already snapshots every save of a draft, and mirroring whole markdown diffs
    # here would make these the largest rows in the log by far. The editing lock
    # goes too: the editor renews it every few minutes, and each renewal would
    # otherwise be a log row and a `documentrevision.updated` event evaluated
    # against every enabled trigger. What remains — the revision appearing, and
    # its status moving through review to published — is the lifecycle a reader
    # (or a trigger) is after.
    exclude_fields=common_exclude
    + ["content", "file", "pdf_snapshot", "editing_user", "editing_since"],
)
