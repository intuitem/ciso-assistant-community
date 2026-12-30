from django.db import models
from django.utils.translation import gettext_lazy as _

from core.base_models import AbstractBaseModel, NameDescriptionMixin
from iam.models import FolderMixin, User, UserGroup


class PortalPreset(NameDescriptionMixin, FolderMixin):
    """A portal definition / catalog entry. Library-backed (urn set) or user-authored.
    Cloned into a live Portal; never referenced live (no sync). Exports to YAML.
    `content` holds the whole design: {"sections": [{"title", "items": [...]}]}."""

    urn = models.CharField(max_length=255, null=True, blank=True, unique=True)
    ref_id = models.CharField(max_length=255, null=True, blank=True)
    version = models.IntegerField(default=1)
    provider = models.CharField(max_length=255, null=True, blank=True)
    translations = models.JSONField(default=dict, blank=True)
    content = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Portal(NameDescriptionMixin, FolderMixin):
    """A live portal: owns its own design (`content`), cloned from a preset or built
    from scratch, then tuned locally. Carries audience, branding and publication state."""

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        PUBLISHED = "published", _("Published")

    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DRAFT
    )
    enabled = models.BooleanField(default=True)
    is_public = models.BooleanField(default=False)
    audience_groups = models.ManyToManyField(
        UserGroup, related_name="portals", blank=True
    )
    is_default = models.BooleanField(default=False)
    order = models.IntegerField(default=0)
    branding = models.JSONField(default=dict, blank=True)
    content = models.JSONField(default=dict, blank=True)
    source_ref = models.CharField(max_length=255, null=True, blank=True)
    # Public (trust center): non-enumerable token minted when first made public.
    public_token = models.CharField(
        max_length=64, null=True, blank=True, unique=True, editable=False
    )
    is_primary = models.BooleanField(default=False)
    # Documents on request: what visitors accept, and how long their links work.
    access_terms = models.TextField(blank=True, default="")
    access_link_days = models.PositiveSmallIntegerField(
        choices=[(7, "7"), (14, "14"), (30, "30")], default=7
    )

    class Meta:
        ordering = ["order", "name"]

    def save(self, *args, **kwargs):
        if self.is_public and not self.public_token:
            import secrets

            self.public_token = secrets.token_urlsafe(32)
        super().save(*args, **kwargs)
        # Only one portal may be the primary trust center.
        if self.is_primary:
            Portal.objects.exclude(pk=self.pk).filter(is_primary=True).update(
                is_primary=False
            )

    def __str__(self):
        return self.name


def _public_document_token():
    import secrets

    return secrets.token_urlsafe(32)


class FrameworkSnapshot(NameDescriptionMixin, FolderMixin):
    """A frozen, audit-derived projection of a framework's compliance posture, mirrored
    from a ComplianceAssessment scoped to chosen implementation groups. Powers the trust
    center donut / drill-down / export. Never a live window: everything (result breakdown,
    score, per-requirement rows, the controls touched) is CAPTURED at sync time and only
    changes on a manual re-sync."""

    class DisplayMode(models.TextChoices):
        BOTH = "both", _("Score and result")
        SCORE = "score", _("Score only")
        RESULT = "result", _("Result only")

    source_audit = models.ForeignKey(
        "core.ComplianceAssessment",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="framework_snapshots",
    )
    implementation_groups = models.JSONField(default=list, blank=True)
    display_mode = models.CharField(
        max_length=10, choices=DisplayMode.choices, default=DisplayMode.BOTH
    )
    # Off: visitors get the tile's totals, never the requirement list nor its export.
    show_requirements = models.BooleanField(default=False)
    framework_name = models.CharField(max_length=255, blank=True)
    framework_ref_id = models.CharField(max_length=255, blank=True)
    framework_version = models.CharField(max_length=255, blank=True)
    synced_at = models.DateTimeField(null=True, blank=True)
    summary = models.JSONField(default=dict, blank=True)
    content = models.JSONField(default=list, blank=True)
    # Captured set of applied controls touched by the in-scope requirements. Server-side
    # only (never emitted publicly) — feeds the deduped portal-level "# controls".
    control_ids = models.JSONField(default=list, blank=True)
    public_token = models.CharField(
        max_length=64, null=True, blank=True, unique=True, editable=False
    )

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.public_token:
            import secrets

            self.public_token = secrets.token_urlsafe(32)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class PublicDocument(NameDescriptionMixin, FolderMixin):
    """A file published to a trust center. Deliberately isolated from internal Evidence:
    its own storage path + its own token-served AllowAny endpoint, holding a frozen copy of
    the bytes — so a vuln in the public path can never reach internal attachments."""

    class AccessMode(models.TextChoices):
        PUBLIC = "public", _("Public")
        REQUEST = "request", _("On request")
        APPROVAL = "approval", _("On request, with approval")

    token = models.CharField(
        max_length=64, unique=True, default=_public_document_token, editable=False
    )
    access_mode = models.CharField(
        max_length=10, choices=AccessMode.choices, default=AccessMode.PUBLIC
    )
    file = models.FileField(upload_to="public_documents/%Y/%m/")
    filename = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=120, blank=True)
    size = models.BigIntegerField(default=0)
    # Copied from a managed document, one version at a time and only on request.
    source_document = models.ForeignKey(
        "doc_management.ManagedDocument",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="public_copies",
    )
    source_version = models.PositiveIntegerField(null=True, blank=True)
    source_published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DocumentAccessRequest(AbstractBaseModel, FolderMixin):
    """A visitor's request for one gated document. Keeps its own copy of the names and of
    the accepted terms: the portal, the document and the terms can all change later."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")
        REVOKED = "revoked", _("Revoked")

    portal = models.ForeignKey(
        Portal, null=True, on_delete=models.SET_NULL, related_name="access_requests"
    )
    portal_name = models.CharField(max_length=200)
    document = models.ForeignKey(
        PublicDocument,
        null=True,
        on_delete=models.SET_NULL,
        related_name="access_requests",
    )
    document_name = models.CharField(max_length=200)
    name = models.CharField(max_length=200)
    company = models.CharField(max_length=200)
    email = models.EmailField()
    language = models.CharField(max_length=10, default="en")
    accepted_terms = models.TextField(blank=True)
    # Shared by every document of one submission, so it also counts submissions.
    accepted_at = models.DateTimeField(db_index=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING
    )
    decided_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    # Only the hash: the link itself exists nowhere but in the visitor's email.
    token_hash = models.CharField(
        max_length=64, null=True, blank=True, unique=True, editable=False
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    download_count = models.PositiveIntegerField(default=0)
    last_downloaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        # No visitor details: this text shows in lists of related objects.
        return self.document_name
