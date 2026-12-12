import re
import uuid

from django.contrib.auth.models import Permission
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied

from core.serializer_fields import FieldsRelatedField
from core.serializers import BaseModelSerializer
from iam.models import Folder, RoleAssignment

from .models import FrameworkSnapshot, Portal, PortalPreset, PublicDocument

# accent_color goes verbatim into an inline style on the public trust page; constrain it.
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$|^rgba?\([\d.,\s/%]+\)$", re.IGNORECASE)


class PortalPresetReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    is_user_authored = serializers.SerializerMethodField()

    class Meta:
        model = PortalPreset
        fields = [
            "id",
            "name",
            "description",
            "urn",
            "ref_id",
            "version",
            "provider",
            "translations",
            "content",
            "folder",
            "is_user_authored",
            "created_at",
            "updated_at",
        ]

    def get_is_user_authored(self, obj) -> bool:
        return obj.urn is None


class PortalPresetWriteSerializer(BaseModelSerializer):
    class Meta:
        model = PortalPreset
        fields = ["name", "description", "folder", "translations", "content"]


class PortalReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    audience_groups = FieldsRelatedField(many=True)

    class Meta:
        model = Portal
        fields = "__all__"


class PortalWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Portal
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "status",
            "enabled",
            "is_public",
            "audience_groups",
            "is_default",
            "is_primary",
            "order",
            "branding",
            "content",
            "source_ref",
        ]

    def validate_branding(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("must be an object")
        accent = value.get("accent_color")
        if accent not in (None, "") and not _COLOR_RE.match(str(accent)):
            raise serializers.ValidationError(
                {"accent_color": "must be a hex or rgb()/rgba() color"}
            )
        logo = value.get("logo_url")
        if logo not in (None, "") and not str(logo).startswith(("http://", "https://")):
            raise serializers.ValidationError({"logo_url": "must be an http(s) URL"})
        tagline = value.get("tagline")
        if tagline is not None and len(str(tagline)) > 280:
            raise serializers.ValidationError(
                {"tagline": "must be at most 280 characters"}
            )
        return value

    def validate_content(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("must be an object")
        sections = value.get("sections", [])
        if not isinstance(sections, list):
            raise serializers.ValidationError("sections must be a list")
        for section in sections:
            if not isinstance(section, dict):
                raise serializers.ValidationError("each section must be an object")
            items = section.get("items", [])
            if not isinstance(items, list) or any(
                not isinstance(i, dict) for i in items
            ):
                raise serializers.ValidationError("section items must be objects")
            for item in items:
                missing = _tile_missing_target(item)
                if missing:
                    title = item.get("title") or item.get("kind") or "tile"
                    raise serializers.ValidationError(
                        f"'{title}' has no {missing}; it would fail when clicked."
                    )
        return value

    def _hidden_targets(self, model, field, refs, stored):
        """Whether `refs` name a `model` row the caller cannot read. Targets taken from
        `stored` content may have been deleted since: those serve nothing, so they are
        not held against the caller. A target the caller adds must exist and be readable."""
        referenced = model.objects.filter(**{f"{field}__in": refs})
        viewable = self._viewable_ids(model)
        if stored:
            return referenced.exclude(id__in=viewable).exists()
        return referenced.filter(id__in=viewable).count() != len(refs)

    def _require_viewable_targets(self, snapshots, tokens, stored=False):
        snapshot_ids = set()
        for snapshot in snapshots:
            try:
                snapshot_id = uuid.UUID(snapshot)
            except ValueError:
                snapshot_id = None
            # The public views match a tile to its snapshot on the id as Django prints
            # it, so any other spelling names no snapshot.
            if snapshot_id is not None and str(snapshot_id) == snapshot:
                snapshot_ids.add(snapshot_id)
            elif not stored:
                raise PermissionDenied({"content": "framework snapshot not accessible"})
        if snapshot_ids and self._hidden_targets(
            FrameworkSnapshot, "id", snapshot_ids, stored
        ):
            raise PermissionDenied({"content": "framework snapshot not accessible"})
        if tokens and self._hidden_targets(PublicDocument, "token", tokens, stored):
            raise PermissionDenied({"content": "document not accessible"})

    @staticmethod
    def _is_public(portal, data=None):
        """Whether `portal` is served anonymously, as it is or once `data` is applied."""

        def value(field):
            if data is not None and field in data:
                return data[field]
            if portal is not None:
                return getattr(portal, field)
            return Portal._meta.get_field(field).default

        return bool(
            value("is_public")
            and value("enabled")
            and value("status") == Portal.Status.PUBLISHED
        )

    def _check_tile_targets(self, data, portal=None):
        """The caller must be able to read every target they add. Targets already stored
        are exempt, so an editor can keep working on a portal that holds some they cannot
        see, until the write makes the portal public: that serves every one of them
        anonymously, so all of them are checked."""
        if self.context.get("request") is None:
            return
        kept_snapshots, kept_tokens = _tile_refs(
            portal.content if portal is not None else self.context.get("source_content")
        )
        if "content" in data:
            snapshots, tokens = _tile_refs(data["content"])
            self._require_viewable_targets(
                snapshots - kept_snapshots, tokens - kept_tokens
            )
            kept_snapshots &= snapshots
            kept_tokens &= tokens
        if self._is_public(portal, data) and not (
            portal is not None and self._is_public(portal)
        ):
            self._require_viewable_targets(kept_snapshots, kept_tokens, stored=True)

    def update(self, instance, validated_data):
        # `instance` was loaded before validation and is saved whole. Judged on that copy,
        # a portal unpublished in the meantime still looks public: the write would be let
        # through as an edit and put the public flags back. Lock the row and work on it.
        with transaction.atomic():
            portal = Portal.objects.select_for_update().filter(pk=instance.pk).first()
            if portal is None:
                raise NotFound()
            self._check_object_perm(portal, "change")
            self._check_tile_targets(validated_data, portal)
            return super().update(portal, validated_data)

    def validate(self, data):
        if self.instance is None:
            self._check_tile_targets(data)
        # Claiming the single global primary trust-center URL is an instance-wide effect,
        # so it takes settings-level rights — not just folder-scoped change_portal.
        if data.get("is_primary"):
            request = self.context.get("request")
            allowed = request is not None and RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="change_globalsettings"),
                folder=Folder.get_root_folder(),
            )
            if not allowed:
                raise serializers.ValidationError(
                    {"is_primary": "Only an administrator can set the primary portal."}
                )
        return super().validate(data)


def _tile_refs(content):
    snapshots, tokens = set(), set()
    if not isinstance(content, dict):
        return snapshots, tokens
    for section in content.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for item in section.get("items") or []:
            target = item.get("target") if isinstance(item, dict) else None
            if not isinstance(target, dict):
                continue
            if item.get("kind") == "framework" and target.get("snapshot"):
                snapshots.add(str(target["snapshot"]))
            if item.get("kind") == "certificationDocument" and target.get("token"):
                tokens.add(str(target["token"]))
    return snapshots, tokens


# What a tile needs before anyone can click it. Mirrored by tile-validation.ts in the
# editor, which warns the author before they get here.
def _tile_missing_target(item):
    kind = item.get("kind")
    target = item.get("target") or {}
    if not isinstance(target, dict):
        return "target"
    if kind in ("create", "navigate"):
        return None if target.get("model") else "model"
    if kind == "assessment":
        return None if target.get("framework") else "framework"
    if kind == "quickForm":
        # Either wiring will do: a publication carries its own form.
        if target.get("publication") or target.get("quick_form"):
            return None
        return "quick form"
    if kind == "framework":
        return None if target.get("snapshot") else "framework snapshot"
    if kind == "certificationDocument":
        key = "token" if target.get("dest") == "document" else "url"
        return None if target.get(key) else key
    if kind in ("external", "link"):
        return None if target.get("url") else "url"
    return None


class FrameworkSnapshotReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    source_audit = FieldsRelatedField()
    control_count = serializers.SerializerMethodField()

    class Meta:
        model = FrameworkSnapshot
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "source_audit",
            "implementation_groups",
            "display_mode",
            "framework_name",
            "framework_ref_id",
            "framework_version",
            "synced_at",
            "summary",
            "content",
            "control_count",
            "public_token",
            "created_at",
            "updated_at",
        ]

    def get_control_count(self, obj) -> int:
        return len(obj.control_ids or [])


class FrameworkSnapshotWriteSerializer(BaseModelSerializer):
    def validate_source_audit(self, audit):
        # A snapshot copies the audit's requirement results/scores into itself, so
        # referencing an audit requires the right to read it — checked here so both
        # create and a later change of source_audit are covered. The sync action
        # bypasses this serializer and guards itself.
        if audit is not None:
            request = self.context.get("request")
            if request is not None and not RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="view_complianceassessment"),
                folder=audit.folder,
            ):
                raise PermissionDenied(
                    "You do not have permission to read the source audit."
                )
        return audit

    class Meta:
        model = FrameworkSnapshot
        fields = [
            "name",
            "description",
            "folder",
            "source_audit",
            "implementation_groups",
            "display_mode",
        ]


class PublicDocumentReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()

    class Meta:
        model = PublicDocument
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "token",
            "filename",
            "mime_type",
            "size",
            "created_at",
            "updated_at",
        ]


class PublicDocumentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = PublicDocument
        # id + token are read-only (pk / editable=False) — surfaced so the create
        # response can hand back the token for inline linking.
        fields = ["id", "name", "description", "folder", "file", "token"]

    def _apply_file_meta(self, validated_data):
        f = validated_data.get("file")
        if f is not None:
            validated_data["size"] = getattr(f, "size", 0) or 0
            validated_data["mime_type"] = getattr(f, "content_type", "") or ""
            # Basename only: the client-supplied name may carry a path on some browsers.
            original = (
                (getattr(f, "name", "") or "").replace("\\", "/").rsplit("/", 1)[-1]
            )
            validated_data["filename"] = original

    def create(self, validated_data):
        self._apply_file_meta(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._apply_file_meta(validated_data)
        return super().update(instance, validated_data)
