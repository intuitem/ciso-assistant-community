import base64
import binascii
import mimetypes
import re
import uuid
from datetime import date

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied

from core.serializer_fields import FieldsRelatedField
from core.serializers import BaseModelSerializer
from core.utils import AUDIT_ACCESS_PERM, AUDITOR_VIEW_PERM
from core.validators import validate_file_name, validate_file_size
from iam.models import Folder, RoleAssignment

from .models import (
    DocumentAccessRequest,
    FrameworkSnapshot,
    Portal,
    PortalPreset,
    PublicDocument,
)

# accent_color goes verbatim into an inline style on the public trust page; constrain it.
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$|^rgba?\([\d.,\s/%]+\)$", re.IGNORECASE)
# Rendered through <img> only, where an SVG cannot run scripts.
_LOGO_DATA_RE = re.compile(
    r"data:image/(?:png|jpeg|webp|svg\+xml);base64,([A-Za-z0-9+/]+={0,2})"
)
LOGO_MAX_BYTES = 100_000
SECTION_LAYOUTS = ("", "grid", "list")
# Trust center blocks typed by the author: the target fields each one holds, and the
# longest text accepted. Nothing else in their target reaches the public page.
TEXT_BLOCKS = {
    "subprocessor": {"purpose": 500, "location": 200, "url": 2048},
    "question": {},
    "update": {"date": 10},
    "control": {"theme": 100},
}
TITLE_MAX = 300
TEXT_MAX = 10_000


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
            "access_terms",
            "access_link_days",
        ]
        extra_kwargs = {"access_terms": {"max_length": 5000}}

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
        description = value.get("description")
        if description is not None and len(str(description)) > 1000:
            raise serializers.ValidationError(
                {"description": "must be at most 1000 characters"}
            )
        email = value.get("contact_email")
        if email not in (None, ""):
            try:
                validate_email(email)
            except DjangoValidationError:
                raise serializers.ValidationError(
                    {"contact_email": "must be a valid email address"}
                )
        if value.get("indexable") not in (None, True, False):
            raise serializers.ValidationError({"indexable": "must be true or false"})
        logo_data = value.get("logo_data")
        if logo_data not in (None, ""):
            self._validate_logo_data(logo_data)
        return value

    @staticmethod
    def _validate_logo_data(logo_data):
        match = _LOGO_DATA_RE.fullmatch(str(logo_data))
        try:
            size = len(base64.b64decode(match[1], validate=True)) if match else 0
        except binascii.Error:
            size = 0
        if not size:
            raise serializers.ValidationError(
                {"logo_data": "The logo must be a PNG, JPEG, WebP or SVG image."}
            )
        if size > LOGO_MAX_BYTES:
            raise serializers.ValidationError(
                {"logo_data": "The logo must be 100 KB or smaller."}
            )

    def validate_content(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("must be an object")
        sections = value.get("sections", [])
        if not isinstance(sections, list):
            raise serializers.ValidationError("sections must be a list")
        for section in sections:
            if not isinstance(section, dict):
                raise serializers.ValidationError("each section must be an object")
            if (section.get("layout") or "") not in SECTION_LAYOUTS:
                raise serializers.ValidationError(
                    "section layout must be 'grid' or 'list'"
                )
            items = section.get("items", [])
            if not isinstance(items, list) or any(
                not isinstance(i, dict) for i in items
            ):
                raise serializers.ValidationError("section items must be objects")
            for item in items:
                if not isinstance(item.get("target") or {}, dict):
                    raise serializers.ValidationError("item target must be an object")
                if item.get("kind") in TEXT_BLOCKS:
                    _validate_text_block(item)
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
            self._check_instance_wide_flags(validated_data, portal)
            self._check_complete(validated_data, portal)
            folder_id = portal.folder_id
            portal = super().update(portal, validated_data)
            if portal.folder_id != folder_id:
                # Whoever runs the portal answers its requests.
                portal.access_requests.update(folder=portal.folder)
            return portal

    def validate(self, data):
        if self.instance is None:
            self._check_tile_targets(data)
            self._check_instance_wide_flags(data)
            self._check_complete(data)
        return super().validate(data)

    @staticmethod
    def _check_complete(data, portal=None):
        """A draft can be saved unfinished. Once published, every item must work."""
        before = portal.status if portal is not None else Portal.Status.DRAFT
        if data.get("status", before) != Portal.Status.PUBLISHED:
            return
        if "content" in data:
            content = data["content"]
        elif portal is not None and before != Portal.Status.PUBLISHED:
            content = portal.content
        else:
            return
        for section in (content or {}).get("sections") or []:
            for item in section.get("items") or []:
                missing = _tile_missing_target(item)
                if missing:
                    title = item.get("title") or item.get("kind") or "item"
                    raise serializers.ValidationError(
                        {"content": f"'{title}' has no {missing}."}
                    )

    def _check_instance_wide_flags(self, data, portal=None):
        """The /trust address and the landing page of every user take settings-level
        rights, not just folder-scoped change_portal. A flag already set is exempt: the
        editor sends both back with every other setting."""
        claimed = [
            flag
            for flag in ("is_primary", "is_default")
            if data.get(flag) and not getattr(portal, flag, False)
        ]
        if not claimed:
            return
        request = self.context.get("request")
        if request is None or not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_globalsettings"),
            folder=Folder.get_root_folder(),
        ):
            raise serializers.ValidationError(
                {
                    flag: f"Only an administrator can set the {flag[3:]} portal."
                    for flag in claimed
                }
            )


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
            # A tile turned into a link keeps its former file, which is then withdrawn.
            if (
                item.get("kind") == "certificationDocument"
                and target.get("dest") == "document"
                and target.get("token")
            ):
                tokens.add(str(target["token"]))
    return snapshots, tokens


def _validate_text_block(item):
    title = item.get("title") or ""
    description = item.get("description") or ""
    target = item.get("target") or {}
    if not isinstance(title, str) or len(title) > TITLE_MAX:
        raise serializers.ValidationError(
            f"The title of an entry must be at most {TITLE_MAX} characters."
        )
    if not isinstance(description, str) or len(description) > TEXT_MAX:
        raise serializers.ValidationError(
            f"The text of an entry must be at most {TEXT_MAX} characters."
        )
    for field, longest in TEXT_BLOCKS[item["kind"]].items():
        value = target.get(field) or ""
        if not isinstance(value, str) or len(value) > longest:
            raise serializers.ValidationError(
                f"'{field}' must be a text of at most {longest} characters."
            )
    if target.get("url") and not target["url"].startswith(("http://", "https://")):
        raise serializers.ValidationError("'url' must be an http(s) URL.")
    if item["kind"] == "control" and target.get("control"):
        # The applied control it was picked from. The editor follows its status;
        # visitors never get it.
        try:
            uuid.UUID(target["control"])
        except AttributeError, TypeError, ValueError:
            raise serializers.ValidationError("'control' must be an id.")
    if item["kind"] == "update" and target.get("date"):
        try:
            date.fromisoformat(target["date"])
        except ValueError:
            raise serializers.ValidationError("Each update needs a valid date.")


# What an item needs before it can be published. Mirrored by tile-validation.ts in the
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
    if kind in TEXT_BLOCKS:
        if not (item.get("title") or "").strip():
            return "title"
        if kind == "question" and not (item.get("description") or "").strip():
            return "answer"
        if kind == "update" and not target.get("date"):
            return "date"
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
            "show_requirements",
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


def can_snapshot_audit(user, audit):
    """A snapshot holds every result of the audit: a respondent, who only sees the
    requirements assigned to them, cannot take one."""
    return all(
        RoleAssignment.is_access_allowed(
            user=user,
            perm=Permission.objects.get(codename=codename),
            folder=audit.folder,
        )
        for codename in (AUDIT_ACCESS_PERM, AUDITOR_VIEW_PERM)
    )


class FrameworkSnapshotWriteSerializer(BaseModelSerializer):
    def validate_source_audit(self, audit):
        # A snapshot copies the audit's requirement results/scores into itself, so
        # referencing an audit requires the right to read it — checked here so both
        # create and a later change of source_audit are covered. The sync action
        # bypasses this serializer and guards itself.
        if audit is not None:
            request = self.context.get("request")
            if request is not None and not can_snapshot_audit(request.user, audit):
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
            "show_requirements",
        ]


class PublicDocumentReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    source = serializers.SerializerMethodField()

    def get_source(self, obj) -> dict | None:
        from .publication import ManagedDocument, readable_ids, source_state

        if obj.source_version is None:
            return None
        request = self.context.get("request")
        if "readable_documents" not in self.context:
            self.context["readable_documents"] = (
                readable_ids(request.user, ManagedDocument) if request else set()
            )
        return source_state(obj, self.context["readable_documents"])

    class Meta:
        model = PublicDocument
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "token",
            "access_mode",
            "filename",
            "mime_type",
            "size",
            "source",
            "created_at",
            "updated_at",
        ]


class PublicDocumentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = PublicDocument
        # id + token are read-only (pk / editable=False) — surfaced so the create
        # response can hand back the token for inline linking.
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "file",
            "token",
            "access_mode",
        ]
        # Readers can fetch the write data, where S3 storage would sign a link to the file.
        extra_kwargs = {
            "file": {
                "write_only": True,
                "validators": [validate_file_size, validate_file_name],
            }
        }

    def validate_access_mode(self, value):
        from .access import can_email_links

        current = self.instance.access_mode if self.instance else None
        if (
            value not in (PublicDocument.AccessMode.PUBLIC, current)
            and not can_email_links()
        ):
            raise serializers.ValidationError(
                "Visitors receive their link by email, and this instance cannot send emails."
            )
        return value

    def _apply_file_meta(self, validated_data):
        f = validated_data.get("file")
        if f is not None:
            validated_data["size"] = getattr(f, "size", 0) or 0
            # From the checked name, not the type the uploader claims.
            validated_data["mime_type"] = (
                mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            )
            validated_data["filename"] = f.name
            # No longer the copy of a managed document.
            validated_data["source_document"] = None
            validated_data["source_version"] = None
            validated_data["source_published_at"] = None

    def create(self, validated_data):
        self._apply_file_meta(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._apply_file_meta(validated_data)
        return super().update(instance, validated_data)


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


class PublishDocumentSerializer(serializers.Serializer):
    """Which managed document to copy, and where the public copy goes."""

    document = serializers.UUIDField()
    version = serializers.IntegerField()
    folder = serializers.PrimaryKeyRelatedField(queryset=Folder.objects.all())
    name = serializers.CharField(max_length=200, allow_blank=True, default="")
