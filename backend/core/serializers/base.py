import importlib
from typing import Any

import structlog
from django.db import models, transaction


from core.models import *
from core.helpers import hide_folders_beyond_enclaves
from pmbok.models import GenericCollection
from global_settings.utils import (
    ff_is_enabled,
)

from iam.models import *
from django.contrib.auth.models import Permission

from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied


logger = structlog.get_logger(__name__)


class SerializerFactory:
    """Factory to get a serializer class from a list of modules.

    Attributes:
    modules (list): List of module names to search for the serializer.
    """

    def __init__(self, *modules: str):
        # Reverse to prioritize later modules
        self.modules = list(reversed(modules))

    def get_serializer(self, base_name: str, action: str):
        if action in ["list", "retrieve"]:
            serializer_name = f"{base_name}ReadSerializer"
        elif action in [
            "create",
            "update",
            "partial_update",
            "destroy",
            # OPTIONS: DRF describes the shape a client may send, so the
            # write serializer is the one to answer with.
            "metadata",
        ]:
            serializer_name = f"{base_name}WriteSerializer"
        else:
            return None

        return self._get_serializer_class(serializer_name)

    def _get_serializer_class(self, serializer_name: str):
        for module_name in self.modules:
            try:
                serializer_module = importlib.import_module(module_name)
                serializer_class = getattr(serializer_module, serializer_name)
                return serializer_class
            except ModuleNotFoundError, AttributeError:
                continue

        raise ValueError(
            f"Serializer {serializer_name} not found in any provided modules"
        )


class BaseModelSerializer(serializers.ModelSerializer):
    FLAGGED_FIELDS: dict[str, str] = {}

    # Fields a third-party *respondent* must never write on this model. They are
    # stripped centrally (see `_strip_respondent_protected_fields`) for any user
    # whose access to the target object's folder is respondent-scoped.
    # The per-audit-configurable equivalent for RequirementAssessment
    # fields lives in the compliance assessment's `field_visibility`.
    RESPONDENT_PROTECTED_FIELDS: set[str] = set()

    # Built-in objects are immutable by default. A model may keep specific fields
    # editable on built-in rows by listing them here, or set "__all__" for
    # built-in rows that are user-owned and fully editable (e.g. the default org
    # entity). Deletion of built-in objects is blocked at the permission layer.
    BUILTIN_EDITABLE_FIELDS: "set[str] | str" = set()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for field_name, flag_name in self.FLAGGED_FIELDS.items():
            if not ff_is_enabled(flag_name):
                self.fields.pop(field_name)

        # `builtin` flag must never be writable through the API.
        if "builtin" in self.fields:
            self.fields["builtin"].read_only = True

        # Enforce built-in immutability field-by-field: on a built-in instance,
        # every field outside BUILTIN_EDITABLE_FIELDS becomes read-only.
        if self.BUILTIN_EDITABLE_FIELDS != "__all__" and getattr(
            self.instance, "builtin", False
        ):
            for field_name, field in self.fields.items():
                if field_name not in self.BUILTIN_EDITABLE_FIELDS:
                    field.read_only = True

    def _strip_respondent_protected_fields(self, attrs: dict) -> dict:
        """Drop `RESPONDENT_PROTECTED_FIELDS` from *attrs* when the requesting
        user is a respondent on the target object's folder.

        Stripping is silent: full PUT bodies carry every field, so raising would
        turn unrelated respondent edits into 400s. Resolves the folder from the
        existing instance on update, or the incoming payload on create.
        """
        if not self.RESPONDENT_PROTECTED_FIELDS:
            return attrs
        request = self.context.get("request")
        if request is None or not getattr(request.user, "is_authenticated", False):
            return attrs
        folder = (
            Folder.get_folder(self.instance)
            if self.instance is not None
            else attrs.get("folder")
        )
        if folder is None:
            return attrs
        from core.utils import get_respondent_scoped_folder_ids

        if folder.id not in get_respondent_scoped_folder_ids(request.user):
            return attrs
        for field_name in self.RESPONDENT_PROTECTED_FIELDS:
            attrs.pop(field_name, None)
        return attrs

    def _check_object_perm(
        self,
        instance_or_data,
        action: str,
        *,
        folder: Folder | None = None,
        model: type[models.Model] | None = None,
    ) -> None:
        """Check that the requesting user has *action* permission on the resolved folder.

        `model` overrides the permission codename's model when the checked
        object is not an instance of the serializer's own model.
        """
        if folder is None:
            folder = Folder.get_folder(instance_or_data)
        if folder is None:
            return
        request = self.context.get("request")
        if request is None:
            return
        model = model or self.Meta.model
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(
                codename=f"{action}_{model._meta.model_name}",
            ),
            folder=folder,
        ):
            raise PermissionDenied(
                {
                    "folder": f"You do not have permission to {action} objects in this folder"
                }
            )

    def _ensure_immutable(self, field_name: str, value) -> None:
        """Raise PermissionDenied if a field differs from the persisted value.

        This treats null transitions as changes: None -> value, value -> None,
        and value -> different value are all blocked on update.
        """
        if self.instance is None:
            return
        current_id = getattr(self.instance, f"{field_name}_id", None)
        new_id = getattr(value, "id", None)
        if str(new_id) != str(current_id):
            raise PermissionDenied({field_name: "This field is immutable"})

    def validate_folder(self, folder: Folder) -> Folder:
        """Enforce permission when an object is moved to a different folder."""
        if (
            self.instance is not None
            and hasattr(self.instance, "folder_id")
            and str(folder.id) != str(self.instance.folder_id)
        ):
            if getattr(self.instance, "builtin", False):
                raise PermissionDenied(
                    {"folder": "Builtin objects cannot change folder"}
                )
            self._check_object_perm(self.instance, "add", folder=folder)
        return folder

    def update(self, instance: models.Model, validated_data: Any) -> models.Model:
        if self.context.get("commitment_transition"):
            # Taking a commitment step is its own right; see CommitmentActionsMixin.
            self._check_object_perm(instance, "transition", model=Commitment)
        else:
            self._check_object_perm(instance, "change")
        if hasattr(instance, "urn") and getattr(instance, "urn"):
            raise PermissionDenied({"urn": "Imported objects cannot be modified"})
        folder_before = Folder.get_folder(instance)
        derived = self._derived_folder(validated_data)
        if derived is not None and derived != folder_before:
            self._check_object_perm(instance, "add", folder=derived)
        with transaction.atomic():
            try:
                object_updated = super().update(instance, validated_data)
            except Exception as e:
                logger.error(e)
                raise serializers.ValidationError(e.args[0])
            self._check_saved_folder(object_updated, folder_before)
        return object_updated

    def _derived_folder(self, validated_data: dict) -> Folder | None:
        parent = validated_data.get(getattr(self.Meta.model, "folder_from", None))
        return Folder.get_folder(parent) if parent is not None else None

    def _check_saved_folder(self, obj, checked_folder) -> None:
        saved_folder = Folder.get_folder(obj)
        if saved_folder is not None and saved_folder != checked_folder:
            self._check_object_perm(obj, "add", folder=saved_folder)

    def _check_m2m_visibility(self, validated_data: dict) -> None:
        """A new link needs view on its target, or change for fields in
        Meta.link_requires_change, whose save alters the target.

        For many-to-many links this is the whole rule, whichever model declares
        the field: change on the edited object (update/create), view on each
        object linked, nothing on an object unlinked."""
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return
        user = request.user
        requires_change = getattr(self.Meta, "link_requires_change", ())
        has_instance = self.instance is not None and not isinstance(self.instance, list)
        for field_name, value in validated_data.items():
            items = [value] if isinstance(value, models.Model) else value
            if not isinstance(items, list) or not items:
                continue
            if not all(isinstance(item, models.Model) for item in items):
                continue
            related_model = type(items[0])
            if related_model is Folder and field_name == "folder":
                continue
            current_ids: set = set()
            if has_instance and items is not value:
                current_ids = {str(getattr(self.instance, f"{field_name}_id", None))}
            elif has_instance:
                manager = getattr(self.instance, field_name, None)
                if manager is not None and hasattr(manager, "values_list"):
                    current_ids = {
                        str(pk) for pk in manager.values_list("pk", flat=True)
                    }
            new_ids = {str(item.pk) for item in items} - current_ids
            if not new_ids:
                continue
            try:
                viewable = self._viewable_ids(related_model)
                if isinstance(viewable, models.QuerySet):
                    viewable = viewable.filter(pk__in=new_ids)
                visible = {str(pk) for pk in viewable}
            except NotImplementedError, Permission.DoesNotExist:
                continue
            hidden = new_ids - visible
            if related_model is User:
                hidden.discard(str(user.pk))
            if hidden:
                raise PermissionDenied(
                    {
                        field_name: f"You do not have permission to link to this {related_model._meta.model_name}"
                    }
                )
            if field_name in requires_change:
                changeable = {
                    str(pk)
                    for pk in RoleAssignment.get_changeable_object_ids(
                        user, related_model
                    )
                }
                if new_ids - changeable:
                    raise PermissionDenied(
                        {
                            field_name: f"You do not have permission to change this {related_model._meta.model_name}"
                        }
                    )

    def _check_submitted_requirements(self, data: dict) -> None:
        """The submission lock of RequirementAssessmentWriteSerializer, for the
        objects that write the link from their own side."""
        request = self.context.get("request")
        if request is None or "requirement_assessments" not in data:
            return
        changed = {ra.pk for ra in data["requirement_assessments"]}
        if isinstance(self.instance, models.Model):
            linked = (
                self.instance.get_items("requirement_assessments")
                if isinstance(self.instance, ValidationFlow)
                else self.instance.requirement_assessments
            )
            changed ^= set(linked.values_list("pk", flat=True))
        if not changed:
            return
        from core.utils import get_respondent_scoped_folder_ids

        if RequirementAssessment.objects.filter(
            pk__in=changed,
            compliance_assessment__folder_id__in=get_respondent_scoped_folder_ids(
                request.user
            ),
            assignments__status__in=["submitted", "closed"],
        ).exists():
            raise serializers.ValidationError(
                "Cannot modify: this requirement's assignment has been submitted or closed."
            )

    def _viewable_ids(self, model: type[models.Model]) -> models.QuerySet:
        cache = self.context.setdefault("viewable_ids", {})
        if model not in cache:
            request = self.context.get("request")
            cache[model] = RoleAssignment.get_viewable_object_ids(
                request.user if request is not None else None, model
            )
        return cache[model]

    def validate(self, data):
        data = super().validate(data)
        self._check_m2m_visibility(data)
        self._check_submitted_requirements(data)
        data = self._strip_respondent_protected_fields(data)
        return data

    def delete(self, instance: models.Model) -> None:
        """Enforce delete permission before removing *instance*."""
        self._check_object_perm(instance, "delete")
        instance.delete()

    def create(self, validated_data: Any):
        logger.debug("validated data", **validated_data)
        folder = (
            self._derived_folder(validated_data)
            or Folder.get_folder(validated_data)
            or Folder.get_root_folder()
        )
        self._check_object_perm(validated_data, "add", folder=folder)
        try:
            with transaction.atomic():
                object_created = super().create(validated_data)
                self._check_saved_folder(object_created, folder)
            return object_created
        except ValidationError as e:
            logger.error(e)
            raise serializers.ValidationError(e.args[0])

    def get_path(self, obj):
        """
        Gets the pre-calculated folder path for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            # Use the pre-calculated path data if available
            path = optimized_data.get("paths", {}).get(obj.id, [])
            enclave_ids = optimized_data.get("enclave_ids", set())
        else:
            # Fallback for single object serialization (e.g., retrieve endpoint)
            # We manually serialize the folder objects to match the new optimized output
            folders = obj.get_folder_full_path()
            path = [{"id": f.id, "name": f.name} for f in folders]
            enclave_ids = {
                f.id for f in folders if f.content_type == Folder.ContentType.ENCLAVE
            }
        below_enclave = (
            isinstance(obj, Folder)
            and obj.content_type == Folder.ContentType.ENCLAVE
            and obj.id not in {entry["id"] for entry in path}
        )
        return hide_folders_beyond_enclaves(
            path,
            enclave_ids,
            lambda: set(self._viewable_ids(Folder)),
            below_enclave=below_enclave,
        )

    class Meta:
        model: models.Model


class ReferentialSerializer(BaseModelSerializer):
    name = serializers.CharField(source="get_name_translated")
    description = serializers.CharField(
        source="get_description_translated", allow_blank=True, allow_null=True
    )
    annotation = serializers.CharField(
        source="get_annotation_translated", allow_blank=True, allow_null=True
    )

    class Meta:
        model: ReferentialObjectMixin
        exclude = ["translations"]


class CollectionMembershipMixin(serializers.Serializer):
    genericcollection = serializers.PrimaryKeyRelatedField(
        write_only=True,
        many=True,
        required=False,
        queryset=GenericCollection.objects.all(),
    )

    def _resolve_collections(self, collections: list) -> list:
        request = self.context.get("request")
        if request is None:
            return collections
        current = (
            set(GenericCollection.containing(self.instance))
            if isinstance(self.instance, models.Model)
            else set()
        )
        viewable = set(self._viewable_ids(GenericCollection))
        final = set(collections) | {c for c in current if c.pk not in viewable}
        if final == current:
            return list(final)
        changeable = set(
            RoleAssignment.get_changeable_object_ids(request.user, GenericCollection)
        )
        if {c.pk for c in final ^ current} - changeable:
            raise PermissionDenied(
                {
                    "genericcollection": "You do not have permission to change this genericcollection"
                }
            )
        return list(final)

    def validate(self, data):
        data = super().validate(data)
        if "genericcollection" in data:
            data["genericcollection"] = self._resolve_collections(
                data["genericcollection"]
            )
        return data

    def create(self, validated_data):
        collections = validated_data.pop("genericcollection", None)
        with transaction.atomic():
            instance = super().create(validated_data)
            if collections is not None:
                GenericCollection.set_collections_of(instance, collections)
        return instance

    def update(self, instance, validated_data):
        collections = validated_data.pop("genericcollection", None)
        with transaction.atomic():
            instance = super().update(instance, validated_data)
            if collections is not None:
                GenericCollection.set_collections_of(instance, collections)
        return instance


class AssignmentNotificationMixin:
    """Notifies actors newly added to the fields of `assignment_notifications`
    ({m2m field: notification type}) once the save commits.

    Wraps save() rather than create()/update(), so it sees the final members even
    when a subclass sets the m2m itself."""

    assignment_notifications: dict[str, str] = {}

    def save(self, **kwargs):
        def members(instance, field):
            return set(getattr(instance, field).values_list("id", flat=True))

        before = (
            {f: members(self.instance, f) for f in self.assignment_notifications}
            if self.instance is not None
            else {}
        )
        instance = super().save(**kwargs)
        for field, notification_type in self.assignment_notifications.items():
            added = members(instance, field) - before.get(field, set())
            if added:
                self._queue_assignment_notification(
                    notification_type, instance, field, added
                )
        return instance

    @staticmethod
    def _queue_assignment_notification(notification_type, instance, field, added):
        try:
            from ..tasks import send_object_assignment_notification

            args = (
                notification_type,
                instance._meta.label_lower,
                str(instance.pk),
                field,
                [str(i) for i in added],
            )
            transaction.on_commit(
                lambda: send_object_assignment_notification(*args), robust=True
            )
        except Exception as e:
            logger.error(
                "Failed to queue assignment notification",
                notification_type=notification_type,
                error=e,
            )
