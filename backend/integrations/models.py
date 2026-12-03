from auditlog.registry import auditlog
from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.fields import GenericForeignKey
from django.db import models

from core.base_models import AbstractBaseModel
from iam.models import FolderMixin, Folder


class IntegrationProvider(AbstractBaseModel, FolderMixin):
    """Registry of available integration types"""

    class ProviderType(models.TextChoices):
        ITSM = "itsm"
        GRC = "grc"

    name = models.CharField(max_length=100)  # 'jira', 'servicenow', etc.
    provider_type = models.CharField(max_length=20, choices=ProviderType.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ["name", "folder"]


class IntegrationConfiguration(AbstractBaseModel, FolderMixin):
    """Instance of an integration for a specific folder"""

    provider = models.ForeignKey(
        IntegrationProvider, related_name="configurations", on_delete=models.CASCADE
    )

    credentials = models.JSONField(default=dict)

    # Provider-specific settings
    settings = models.JSONField(default=dict)

    # Webhook configuration
    webhook_secret = models.CharField(max_length=255)
    webhook_url = models.URLField(
        blank=True, max_length=2048
    )  # For registering with remote system

    is_active = models.BooleanField(default=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ["provider", "folder"]


class IntegrationSchemaCache(AbstractBaseModel):
    """Cached remote schema (tables, columns, choices) for an integration.

    Populated lazily on RPC cache misses, warmed on backend startup, and
    refreshed on demand via the 'refresh_schema' action. DB-backed so it is
    shared across web workers and the Huey consumer and survives restarts.
    """

    configuration = models.OneToOneField(
        IntegrationConfiguration,
        related_name="schema_cache",
        on_delete=models.CASCADE,
    )

    tables = models.JSONField(default=list)  # [{name, label}, ...]
    columns = models.JSONField(default=dict)  # {table_name: [{name, label, ...}], ...}
    choices = models.JSONField(default=dict)  # {"table:field": [{value, label}], ...}

    fetched_at = models.DateTimeField(null=True, blank=True)

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED


class SyncMapping(AbstractBaseModel, FolderMixin):
    """Maps local objects to remote objects"""

    class SyncStatus(models.TextChoices):
        SYNCED = "synced"
        PENDING = "pending"
        FAILED = "failed"
        CONFLICT = "conflict"

    class SyncDirection(models.TextChoices):
        PUSH = "push"
        PULL = "pull"

    configuration = models.ForeignKey(
        IntegrationConfiguration, related_name="sync_mappings", on_delete=models.CASCADE
    )

    # Local object reference
    content_type = models.ForeignKey(
        ContentType, related_name="sync_mappings", on_delete=models.CASCADE
    )  # e.g. core.AppliedControl
    local_object_id = models.UUIDField()
    local_object = GenericForeignKey("content_type", "local_object_id")

    # Remote object reference
    remote_id = models.CharField(max_length=255)  # Jira issue key, etc.
    remote_data = models.JSONField(default=dict)  # Cache of remote state

    # Sync metadata
    sync_status = models.CharField(
        max_length=20, choices=SyncStatus.choices, default=SyncStatus.SYNCED
    )
    last_synced_at = models.DateTimeField(auto_now=True)
    last_sync_direction = models.CharField(
        max_length=10, choices=SyncDirection.choices, blank=True
    )  # 'push', 'pull'
    version = models.IntegerField(default=1)  # For optimistic locking
    error_message = models.TextField(blank=True)

    class Meta:
        unique_together = ["configuration", "content_type", "local_object_id"]
        indexes = [
            models.Index(fields=["configuration", "remote_id"]),
        ]


class SyncEvent(models.Model):
    """Audit trail of sync operations"""

    class TriggeredBy(models.TextChoices):
        USER = "user"
        WEBHOOK = "webhook"
        SCHEDULED = "scheduled"

    mapping = models.ForeignKey(
        SyncMapping, related_name="sync_events", on_delete=models.CASCADE
    )
    direction = models.CharField(
        max_length=10, choices=SyncMapping.SyncDirection.choices
    )

    changes = models.JSONField()  # What changed
    triggered_by = models.CharField(
        max_length=50, choices=TriggeredBy.choices
    )  # 'user', 'webhook', 'scheduled'

    success = models.BooleanField(default=True)
    error_details = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED


# Sync state (SyncMapping/SyncEvent) is high-volume and intentionally untracked.
auditlog.register(
    IntegrationProvider,
    exclude_fields=["created_at", "updated_at"],
)
auditlog.register(
    IntegrationConfiguration,
    exclude_fields=["created_at", "updated_at", "last_sync_at"],
    mask_fields=["credentials", "webhook_secret"],
    mask_callable="global_settings.utils.redact_secret_value",
)
