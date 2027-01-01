from django.conf import settings
from django.db import transaction
from global_settings.models import GlobalSettings
from rest_framework import serializers
from core.serializers import (
    BaseModelSerializer,
    FolderWriteSerializer as CommunityFolderWriteSerializer,
    TeamWriteSerializer as CommunityTeamWriteSerializer,
    UserWriteSerializer as CommunityUserWriteSerializer,
)
from core.serializer_fields import FieldsRelatedField
from portals.models import DocumentAccessRequest
from iam.models import RoleAssignment, ServiceAccount, User, Role, Folder
from iam.serializers import (
    ServiceAccountWriteSerializer as CommunityServiceAccountWriteSerializer,
)
from django.core.exceptions import ValidationError

from global_settings.models import GlobalSettings
from global_settings.serializers import (
    FeatureFlagsSerializer as CommunityFeatureFlagSerializer,
)

from core.models import CustomEmailTemplate, CustomWordTemplate, CustomDocHtmlTemplate
from .license import get_editors, seat_limit_reachable, seat_permissions
from .models import ClientSettings, LogEntryAction
from auditlog.models import LogEntry
from global_settings.serializers import (
    FeatureFlagsSerializer as CommunityFeatureFlagSerializer,
)
import structlog

logger = structlog.get_logger(__name__)


class FolderWriteSerializer(CommunityFolderWriteSerializer):
    BUILTIN_EDITABLE_FIELDS = {"name", "default_role"}

    class Meta(CommunityFolderWriteSerializer.Meta):
        # The default role is configurable here only; the community serializer
        # excludes it (fixed baseline on the root). The eligibility and enclave
        # validators are inherited from the community class and bind here.
        exclude = [
            field
            for field in CommunityFolderWriteSerializer.Meta.exclude
            if field != "default_role"
        ]

    def validate_parent_folder(self, parent_folder):
        """Nesting is allowed here, so this replaces the community policy outright
        (hence `_resolve_parent_folder`, not `super()`); only cycles remain to reject.
        """
        parent_folder = self._resolve_parent_folder(parent_folder)
        if not self.instance:
            return parent_folder
        if parent_folder:
            if (
                parent_folder == self.instance
                or parent_folder in self.instance.get_sub_folders()
            ):
                raise serializers.ValidationError(
                    "errorFolderGraphMustNotContainCycles"
                )
        return parent_folder


def within_seats(write, field: str, refusal: str):
    seats = settings.LICENSE_SEATS
    if not seat_limit_reachable(seats):
        return write()
    with transaction.atomic():
        editors_before = get_editors().count()
        written = write()
        editors_after = get_editors().count()
        if editors_after > editors_before and editors_after > seats:
            logger.error(refusal, written=written, seats=seats)
            raise serializers.ValidationError({field: "errorLicenseSeatsExceeded"})
    return written


class EditorPermissionMixin:
    @staticmethod
    def check_editor_permissions(instance, groups):
        """Refuse groups that would make `instance` an editor when no seat is
        left: one check for all the groups of a request."""
        if instance is not None and instance.is_third_party:
            return
        seats = settings.LICENSE_SEATS
        # While the limit is out of reach no check can fail, and get_editors()
        # scans every user: test the cheap bound first.
        if not seat_limit_reachable(seats):
            return
        seat_codenames = set(seat_permissions().values_list("codename", flat=True))
        if all(
            seat_codenames.isdisjoint(RoleAssignment.get_permissions(group))
            for group in groups
        ):
            return
        logger.info("Adding editor permissions to user", user=instance)
        editors = get_editors()
        if instance is not None and editors.filter(pk=instance.pk).exists():
            return
        if editors.count() >= seats:
            logger.error(
                "License seats exceeded, cannot add editor user groups to user",
                user=instance,
                seats=seats,
            )
            raise serializers.ValidationError(
                {"user_groups": "errorLicenseSeatsExceeded"}
            )


class UserWriteSerializer(CommunityUserWriteSerializer, EditorPermissionMixin):
    def _update_user_groups(self, instance, validated_data):
        if validated_data.get("user_groups"):
            logger.info(
                "Updating user groups",
                user=instance,
                groups=validated_data["user_groups"],
            )
            self.check_editor_permissions(instance, validated_data["user_groups"])

    def create(self, validated_data):
        self._update_user_groups(None, validated_data)
        return super().create(validated_data)

    def update(self, instance: User, validated_data):
        self._update_user_groups(instance, validated_data)
        update = super().update
        if validated_data.get("is_active") and not instance.is_active:
            return within_seats(
                lambda: update(instance, validated_data),
                "is_active",
                "License seats exceeded, cannot reactivate a user holding editor rights",
            )
        return update(instance, validated_data)

    def partial_update(self, instance, validated_data):
        self._update_user_groups(instance, validated_data)
        return super().partial_update(instance, validated_data)


class TeamWriteSerializer(CommunityTeamWriteSerializer):
    def create(self, validated_data):
        create = super().create
        return self._within_seats(lambda: create(validated_data))

    def update(self, instance, validated_data):
        update = super().update
        return self._within_seats(lambda: update(instance, validated_data))

    def assign_user_group(self, group):
        assign = super().assign_user_group
        return self._within_seats(lambda: assign(group))

    @staticmethod
    def _within_seats(write):
        return within_seats(
            write,
            "user_groups",
            "License seats exceeded, cannot give editor rights through a team's user groups",
        )


class ClientSettingsWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ClientSettings
        exclude = ["folder"]


class ClientSettingsReadSerializer(BaseModelSerializer):
    logo_hash = serializers.CharField()
    favicon_hash = serializers.CharField()
    logo = serializers.SerializerMethodField()
    favicon = serializers.SerializerMethodField()
    logo_mime_type = serializers.CharField()
    favicon_mime_type = serializers.CharField()

    def get_logo(self, obj):
        if obj.logo:
            return obj.logo.name.split("/")[-1]
        return None

    def get_favicon(self, obj):
        if obj.favicon:
            return obj.favicon.name.split("/")[-1]
        return None

    class Meta:
        model = ClientSettings
        exclude = ["folder"]


class LogEntrySerializer(serializers.ModelSerializer):
    """
    Serializer for the LogEntry model.
    """

    actor = serializers.SerializerMethodField(method_name="get_actor")
    action = serializers.SerializerMethodField(method_name="get_action_display")
    content_type = serializers.SerializerMethodField(method_name="get_content_type")
    folder = serializers.SerializerMethodField(method_name="get_folder")

    def get_action_display(self, obj):
        return LogEntryAction(obj.action).to_string()

    def get_actor(self, obj):
        # actor/actor_email are native LogEntry columns populated by the auditlog
        # middleware. They replaced the additional_data["user_email"] blob that the
        # old post_save enrichment used to fill (removed in the audit-trail refactor).
        return obj.actor_email or (obj.actor.email if obj.actor_id else None)

    def get_folder(self, obj):
        # additional_data now carries folder_id (the old enrichment stored a "folder"
        # path string). Resolve it to the full path via the in-memory folders cache.

        folder_id = (obj.additional_data or {}).get("folder_id")
        if not folder_id:
            return None

        try:
            folder = Folder.objects.filter(id=folder_id).first()
            if folder is None:
                return
        except ValidationError:
            return

        return folder.get_folder_full_path_string()

    def get_content_type(self, obj):
        return obj.content_type.name

    def to_representation(self, instance):
        log_data = super().to_representation(instance)
        content_type = log_data.get("content_type")
        change_dict = log_data.get("changes", {})

        if (
            isinstance(change_dict, dict)
            and content_type == "user"
            and "password" in change_dict
        ):
            # We want to mask the password in the audit logs.
            change_dict["password"] = ["[old password]", "[new password]"]

        log_data["changes"] = change_dict
        return log_data

    class Meta:
        model = LogEntry
        fields = "__all__"
        read_only_fields = ["id", "timestamp", "actor", "action", "changes_text"]


class CustomEmailTemplateReadSerializer(BaseModelSerializer):
    class Meta:
        model = CustomEmailTemplate
        fields = [
            "id",
            "folder",
            "template_key",
            "language",
            "subject",
            "body",
            "is_active",
            "created_at",
            "updated_at",
        ]


class CustomEmailTemplateWriteSerializer(BaseModelSerializer):
    class Meta:
        model = CustomEmailTemplate
        fields = [
            "id",
            "template_key",
            "language",
            "subject",
            "body",
            "is_active",
        ]
        read_only_fields = ["id"]


class CustomWordTemplateReadSerializer(BaseModelSerializer):
    file = serializers.SerializerMethodField()

    def get_file(self, obj):
        if obj.file:
            return obj.file.name.split("/")[-1]
        return None

    class Meta:
        model = CustomWordTemplate
        fields = [
            "id",
            "folder",
            "template_key",
            "language",
            "file",
            "is_active",
            "created_at",
            "updated_at",
        ]


class CustomWordTemplateWriteSerializer(BaseModelSerializer):
    class Meta:
        model = CustomWordTemplate
        fields = ["id", "template_key", "language", "is_active"]
        read_only_fields = ["id"]


class CustomDocHtmlTemplateReadSerializer(BaseModelSerializer):
    file = serializers.SerializerMethodField()

    def get_file(self, obj):
        if obj.file:
            return obj.file.name.split("/")[-1]
        return None

    class Meta:
        model = CustomDocHtmlTemplate
        fields = [
            "id",
            "folder",
            "template_key",
            "language",
            "file",
            "is_active",
            "created_at",
            "updated_at",
        ]


class CustomDocHtmlTemplateWriteSerializer(BaseModelSerializer):
    class Meta:
        model = CustomDocHtmlTemplate
        fields = ["id", "template_key", "language", "is_active"]
        read_only_fields = ["id"]


class FeatureFlagsSerializer(CommunityFeatureFlagSerializer):
    """
    Serializer for managing Feature Flags stored within the 'value' JSON field
    of a GlobalSettings instance. Each flag is represented as an explicit
    BooleanField, mapping directly to keys within the 'value' dictionary.
    """

    campaigns = serializers.BooleanField(
        source="value.campaigns", required=False, default=True
    )

    focus_mode = serializers.BooleanField(
        source="value.focus_mode", required=False, default=False
    )

    audit_log_forwarding = serializers.BooleanField(
        source="value.audit_log_forwarding", required=False, default=False
    )

    custom_fields = serializers.BooleanField(
        source="value.custom_fields", required=False, default=False
    )

    object_audit_trail = serializers.BooleanField(
        source="value.object_audit_trail", required=False, default=True
    )
    idp_groups = serializers.BooleanField(
        source="value.idp_groups", required=False, default=False
    )
    service_accounts = serializers.BooleanField(
        source="value.service_accounts", required=False, default=False
    )

    # The only enterprise flag that merely hides a navigation area; the rest
    # change what the data means or are configuration.
    USER_HIDEABLE_FLAGS = CommunityFeatureFlagSerializer.USER_HIDEABLE_FLAGS | {
        "campaigns"
    }


class ServiceAccountWriteSerializer(CommunityServiceAccountWriteSerializer):
    """License cap: at most one *active* service account per licensed seat.

    Resolved by name through MODULE_PATHS["serializers"] from the community
    ServiceAccountViewSet, the same seam UserWriteSerializer uses for the
    editor seat check. Creation is always active; on update only the
    inactive -> active transition is gated, so deactivation always works.
    """

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instance = self.context.get("instance")
        if instance is None:
            becoming_active = True
        else:
            becoming_active = attrs.get("is_active") is True and not instance.is_active
        if becoming_active:
            active_accounts = ServiceAccount.objects.filter(is_active=True)
            if instance is not None:
                active_accounts = active_accounts.exclude(pk=instance.pk)
            if active_accounts.count() >= settings.LICENSE_SEATS:
                logger.error(
                    "License seats exceeded, cannot activate service account",
                    seats=settings.LICENSE_SEATS,
                )
                raise serializers.ValidationError(
                    {"error": "errorServiceAccountSeatsExceeded"}
                )
        return attrs


class DocumentAccessRequestReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    decided_by = FieldsRelatedField()

    class Meta:
        model = DocumentAccessRequest
        exclude = ["token_hash"]


class DocumentAccessRequestWriteSerializer(BaseModelSerializer):
    """Requests only change through the approve, reject and revoke actions."""

    class Meta:
        model = DocumentAccessRequest
        fields = ["id"]


class AccessSubmissionSerializer(serializers.Serializer):
    """What an anonymous visitor sends to ask for documents."""

    name = serializers.CharField(max_length=200)
    company = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254)
    documents = serializers.ListField(
        child=serializers.CharField(max_length=64), min_length=1, max_length=100
    )
    terms_version = serializers.CharField(max_length=64)
    language = serializers.CharField(max_length=10, default="en")

    def validate_email(self, value):
        return value.lower()
