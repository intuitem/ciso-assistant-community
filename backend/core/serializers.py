import copy
import importlib
from typing import Any

import structlog
from django.db import models, transaction
from datetime import datetime

from django.db.models import F, Q
from django.utils import timezone

from django.conf import settings
from core import mailer
from core.asset_tiers import set_asset_tier
from core.models import *
from global_settings.utils import general_setting_is_enabled
from doc_management.models import DocumentContainer
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    PathField,
    ValidationFlowsField,
)
from core.constants import LEGACY_TTP_LIBRARIES
from core.helpers import hide_folders_beyond_enclaves
from core.utils import (
    get_global_currency,
    is_third_party_respondent_group,
    time_state,
)
from ebios_rm.models import EbiosRMStudy, Stakeholder
from tprm.models import Contract, Solution
from threat_modeling.models import ThreatModel
from pmbok.models import GenericCollection
from doc_management.models import DocumentContainer
from global_settings.utils import (
    default_can_use_pat,
    ff_is_enabled,
    general_setting_is_enabled,
)

from core.commitment import COMMITMENT_LIST_FIELDS, CommitmentSerializerMixin
from core.scenario_selection import LINK_ALL, linked_scenarios_q
from iam.models import *
from django.contrib.auth.models import Permission

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound, PermissionDenied
from django.core.exceptions import FieldDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError

from integrations.models import IntegrationConfiguration, SyncMapping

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


# Imported after BaseModelSerializer to avoid a circular import:
# custom_fields.serializers imports BaseModelSerializer from this module.
from custom_fields.serializers import CustomFieldsSerializerMixin  # noqa: E402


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
            from .tasks import send_object_assignment_notification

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


class AssessmentReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    perimeter = FieldsRelatedField(["id", "folder"])
    authors = FieldsRelatedField(many=True)
    reviewers = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()


# Risk Assessment


class RiskMatrixReadSerializer(ReferentialSerializer):
    folder = FieldsRelatedField()
    json_definition = serializers.JSONField(source="get_json_translated")
    library = FieldsRelatedField(["name", "id"])
    editing_languages = serializers.SerializerMethodField()

    def get_editing_languages(self, obj):
        """Return list of language codes available in the published translations."""
        langs = set()
        if obj.locale:
            langs.add(obj.locale)
        if obj.translations and isinstance(obj.translations, dict):
            langs.update(obj.translations.keys())
        return sorted(langs) if langs else [obj.locale or "en"]

    class Meta:
        model = RiskMatrix
        exclude = ["translations"]


class RiskMatrixWriteSerializer(RiskMatrixReadSerializer):
    pass


class RiskMatrixImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    class Meta:
        model = RiskMatrix
        fields = [
            "created_at",
            "updated_at",
            "urn",
            "name",
            "description",
            "ref_id",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "library",
            "is_enabled",
            "provider",
            "json_definition",
        ]


def _attach_sla_states(vulnerabilities) -> None:
    """Give vulnerabilities the viewset didn't annotate their SLA state, all in one
    query, so the column, its filter and its sort share one definition."""
    missing = [v for v in vulnerabilities if not hasattr(v, "sla_state")]
    if not missing:
        return
    rows = (
        Vulnerability.objects.filter(pk__in=[v.pk for v in missing])
        .annotate(**Vulnerability.sla_state_annotations())
        .values("pk", "sla_state", "sla_until")
    )
    by_pk = {row["pk"]: row for row in rows}
    for vulnerability in missing:
        row = by_pk.get(vulnerability.pk, {})
        vulnerability.sla_state = row.get("sla_state")
        vulnerability.sla_until = row.get("sla_until")


class VulnerabilityListSerializer(serializers.ListSerializer):
    def to_representation(self, data):
        items = list(
            data.all() if isinstance(data, models.manager.BaseManager) else data
        )
        _attach_sla_states(items)
        return super().to_representation(items)


class VulnerabilityReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    owner = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    security_exceptions = FieldsRelatedField(many=True)
    security_advisories = FieldsRelatedField(many=True)
    cwes = FieldsRelatedField(many=True)
    severity = serializers.CharField(source="get_severity_display")
    state = serializers.SerializerMethodField()

    def get_state(self, obj):
        _attach_sla_states([obj])
        if obj.sla_state is None:
            return None
        state = {
            "name": obj.sla_state,
            "hexcolor": Vulnerability.SLA_STATE_COLORS[obj.sla_state],
        }
        if obj.sla_state == "excepted":
            state["until"] = obj.sla_until.isoformat() if obj.sla_until else None
        return state

    class Meta:
        model = Vulnerability
        fields = "__all__"
        list_serializer_class = VulnerabilityListSerializer


class VulnerabilityWriteSerializer(BaseModelSerializer):
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )
    # Reverse M2M (declared on Incident and TaskTemplate): DRF does not pick them up from Meta.
    incidents = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Incident.objects.all()
    )
    task_templates = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=TaskTemplate.objects.all()
    )

    def create(self, validated_data):
        owner_data = validated_data.get("owner", [])
        vulnerability = super().create(validated_data)
        if owner_data:
            self._send_assignment_notifications(
                vulnerability, [actor.id for actor in owner_data]
            )
        return vulnerability

    def update(self, instance, validated_data):
        old_owner_ids = set(instance.owner.values_list("id", flat=True))
        vulnerability = super().update(instance, validated_data)
        # Notify only newly assigned owners
        newly_assigned_ids = (
            set(vulnerability.owner.values_list("id", flat=True)) - old_owner_ids
        )
        if newly_assigned_ids:
            self._send_assignment_notifications(vulnerability, list(newly_assigned_ids))
        return vulnerability

    def _send_assignment_notifications(self, vulnerability, owner_ids):
        """Send assignment notifications to the specified owners"""
        try:
            from core.models import Actor
            from .tasks import send_vulnerability_assignment_notification

            assigned_emails = []
            for actor in Actor.objects.filter(id__in=owner_ids):
                assigned_emails.extend(actor.get_emails())

            # Dedupe (several actors can resolve to the same email) and defer until
            # the transaction commits, so a rollback doesn't send spurious emails.
            unique_emails = list(dict.fromkeys(filter(None, assigned_emails)))
            if unique_emails:
                vulnerability_id = vulnerability.id
                transaction.on_commit(
                    lambda: send_vulnerability_assignment_notification(
                        vulnerability_id, unique_emails
                    )
                )
        except Exception as e:
            logger.error(
                f"Failed to send Vulnerability assignment notification: {str(e)}"
            )

    class Meta:
        model = Vulnerability
        exclude = ["created_at", "updated_at"]


class VulnerabilityImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    # Catalog entries don't travel with a domain: the import matches the target
    # instance's own by ref_id.
    security_advisories = serializers.SlugRelatedField(
        slug_field="ref_id", read_only=True, many=True
    )
    cwes = serializers.SlugRelatedField(slug_field="ref_id", read_only=True, many=True)

    class Meta:
        model = Vulnerability
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "status",
            "severity",
            "detected_at",
            "published_date",
            "eta",
            "due_date",
            "remediated_at",
            "applied_controls",
            "assets",
            "evidences",
            "security_advisories",
            "cwes",
            "observation",
            "created_at",
            "updated_at",
        ]


def _replaces_lost_approver(instance, fields, revoke_codename) -> bool:
    """Only the approver can revoke an accepted record: once they no longer can
    (account deleted or deactivated, permission lost), another one may be named, and
    nothing else changed."""
    if set(fields) != {"approver"}:
        return False
    approver = instance.approver
    return (
        approver is None
        or not approver.is_active
        or not RoleAssignment.is_access_allowed(
            approver, Permission.objects.get(codename=revoke_codename), instance.folder
        )
    )


class RiskAcceptanceWriteSerializer(BaseModelSerializer):
    # Write-only flag so a new acceptance can be submitted for approval directly
    # from the creation form, instead of creating a draft then submitting it.
    submit = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = RiskAcceptance
        exclude = ["accepted_at", "rejected_at", "revoked_at", "state"]

    def _check_editable(self, instance, data):
        error = None
        if instance.state in RiskAcceptance.DECIDED_STATES and not (
            instance.state == "accepted"
            and _replaces_lost_approver(instance, data, "approve_riskacceptance")
        ):
            error = "riskAcceptanceStateDoesntAllowEdit"
        elif (
            "justification" in data
            and (data["justification"] or "") != (instance.justification or "")
            and self.context["request"].user != instance.approver
        ):
            error = "The justification can only be edited by the approver"
        if error:
            raise serializers.ValidationError({"non_field_errors": [error]})

    def validate(self, data):
        if self.instance:
            self._check_editable(self.instance, data)
        # `submit` is only honoured on create; don't reject updates that carry it.
        if not self.instance and data.get("submit") and not data.get("approver"):
            raise serializers.ValidationError(
                {"approver": "An approver is required to submit for approval."}
            )
        if self.instance and not {"approver", "folder", "risk_scenarios"} & set(data):
            return super().validate(data)
        approver = (
            data["approver"]
            if "approver" in data
            else getattr(self.instance, "approver", None)
        )
        if not approver:
            return super().validate(data)
        folder = data.get("folder") or (
            self.instance.folder if self.instance else Folder.get_root_folder()
        )
        scenarios = data.get("risk_scenarios")
        if scenarios is None:
            scenarios = self.instance.risk_scenarios.all() if self.instance else []
        if not RiskAcceptance.approver_can_decide(approver, folder, scenarios):
            raise serializers.ValidationError(
                {
                    "approver": "The approver is not allowed to approve risk acceptances in this domain."
                }
            )
        return super().validate(data)

    def create(self, validated_data):
        submit = validated_data.pop("submit", False)
        instance = super().create(validated_data)
        if submit:
            instance.set_state("submitted")
        return instance

    def update(self, instance, validated_data):
        validated_data.pop("submit", False)
        with transaction.atomic():
            # Re-read under lock: saving a copy read before a decision would undo it.
            instance = RiskAcceptance.objects.select_for_update().get(pk=instance.pk)
            self._check_editable(instance, validated_data)
            return super().update(instance, validated_data)


class RiskAcceptanceReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    risk_scenarios = FieldsRelatedField(many=True)
    approver = FieldsRelatedField(["id", "first_name", "last_name"])
    state = serializers.CharField(source="get_state_display")

    class Meta:
        model = RiskAcceptance
        fields = "__all__"


class PerimeterWriteSerializer(BaseModelSerializer):
    def validate_name(self, value):
        """
        Check that the folder perimeter name does not contain the character "/"
        """
        if "/" in value:
            raise serializers.ValidationError(
                "The name cannot contain '/' for a Perimeter."
            )
        return value

    def update(self, instance, validated_data):
        new_folder = validated_data.get("folder", None)
        if new_folder is not None:
            new_folder_id = (
                new_folder.id if isinstance(new_folder, models.Model) else new_folder
            )
            if new_folder_id and str(new_folder_id) != str(instance.folder_id):
                raise PermissionDenied({"folder": "Perimeter domain cannot be changed"})
        return super().update(instance, validated_data)

    class Meta:
        model = Perimeter
        exclude = ["created_at"]


class PerimeterReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    lc_status = serializers.CharField(source="get_lc_status_display")
    default_assignee = FieldsRelatedField(many=True)

    class Meta:
        model = Perimeter
        fields = "__all__"


class PerimeterImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Perimeter
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "lc_status",
            "reference_link",
            "created_at",
            "updated_at",
        ]


class RiskAssessmentWriteSerializer(
    CollectionMembershipMixin, AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {
        "authors": "object_assignment",
        "reviewers": "object_review_assignment",
    }

    def validate(self, attrs):
        if hasattr(self, "instance") and self.instance and self.instance.is_locked:
            # If we're unlocking (setting is_locked to False), allow the operation
            if "is_locked" in attrs and attrs["is_locked"] is False:
                return super().validate(attrs)

            # Otherwise, only allow modifying the is_locked field
            locked_fields = [field for field in attrs.keys() if field != "is_locked"]
            if locked_fields:
                raise serializers.ValidationError(
                    f"⚠️ Cannot modify the risk assessment attributes when it is locked. Only the 'Locked' field can be modified."
                )
        attrs = super().validate(attrs)
        study = attrs.get("ebios_rm_study")
        request = self.context.get("request")
        if study and self.instance is None and request:
            # creating unlinks the study's other risk assessments
            linked = {
                str(pk)
                for pk in RiskAssessment.objects.filter(
                    ebios_rm_study=study
                ).values_list("pk", flat=True)
            }
            changeable = {
                str(pk)
                for pk in RoleAssignment.get_changeable_object_ids(
                    request.user, RiskAssessment
                )
            }
            if linked - changeable:
                raise PermissionDenied(
                    {
                        "ebios_rm_study": "You do not have permission to change this riskassessment"
                    }
                )
        return attrs

    def update(self, instance, validated_data):
        # Track old folder before update
        old_folder_id = instance.folder_id
        # Check if status is changing to deprecated
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # Auto-lock when status changes to deprecated
        if old_status != "deprecated" and new_status == "deprecated":
            validated_data["is_locked"] = True

        # If perimeter is being changed, update folder to match the new perimeter's folder
        if "perimeter" in validated_data:
            new_perimeter = validated_data["perimeter"]
            if new_perimeter and new_perimeter.folder:
                validated_data["folder"] = new_perimeter.folder

        # Cascade only after the folder move has passed the permission checks
        with transaction.atomic():
            updated_instance = super().update(instance, validated_data)

            # Cascade folder change (direct or via perimeter) to risk scenarios
            if old_folder_id != updated_instance.folder_id:
                updated_instance.risk_scenarios.update(folder=updated_instance.folder)

        return updated_instance

    class Meta:
        model = RiskAssessment
        exclude = ["created_at", "updated_at"]
        link_requires_change = ("ebios_rm_study",)


class RiskAssessmentDuplicateSerializer(BaseModelSerializer):
    class Meta:
        model = RiskAssessment
        fields = ["name", "ref_id", "version", "perimeter", "description", "folder"]


class RiskAssessmentReadSerializer(AssessmentReadSerializer):
    path = PathField(read_only=True)
    str = serializers.CharField(source="__str__")
    perimeter = FieldsRelatedField(["id", "folder"])
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    risk_scenarios = FieldsRelatedField(many=True, fields=["id", "name", "ref_id"])
    risk_scenarios_count = serializers.IntegerField(source="risk_scenarios.count")
    risk_matrix = FieldsRelatedField()
    ebios_rm_study = FieldsRelatedField(["id", "name"])
    validation_flows = ValidationFlowsField()

    class Meta:
        model = RiskAssessment
        exclude = []


class RiskAssessmentImportExportSerializer(BaseModelSerializer):
    risk_matrix = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    perimeter = HashSlugRelatedField(slug_field="pk", read_only=True)
    ebios_rm_study = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = RiskAssessment
        fields = [
            "ref_id",
            "name",
            "version",
            "description",
            "folder",
            "perimeter",
            "eta",
            "due_date",
            "status",
            "observation",
            "risk_matrix",
            "risk_tolerance",
            "is_locked",
            "ebios_rm_study",
            "created_at",
            "updated_at",
        ]


class AssetCapabilityReadSerializer(ReferentialSerializer):
    class Meta:
        model = AssetCapability
        exclude = ["translations"]


class AssetCapabilityWriteSerializer(AssetCapabilityReadSerializer):
    pass


class IntegrationLinkSerializerMixin(serializers.Serializer):
    """Adds remote-object linking to a model serializer.

    Declares the write-only ``integration_config`` / ``remote_object_id``
    fields (stripped before the model is written) and
    exposes existing ``sync_mappings`` on read, scoped by content type. The
    actual SyncMapping creation / sync scheduling is done by
    ``IntegrationLinkViewSetMixin`` on the viewset.
    """

    integration_config = serializers.PrimaryKeyRelatedField(
        required=False,
        allow_null=True,
        queryset=IntegrationConfiguration.objects.all(),
        write_only=True,
    )
    remote_object_id = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )

    _INTEGRATION_LINK_FIELDS = (
        "integration_config",
        "remote_object_id",
    )

    def _strip_integration_link_fields(self, validated_data):
        for field in self._INTEGRATION_LINK_FIELDS:
            validated_data.pop(field, None)

    def create(self, validated_data):
        self._strip_integration_link_fields(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._strip_integration_link_fields(validated_data)
        return super().update(instance, validated_data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        # Only run the sync-mapping lookup on detail reads. Skipping it for
        # list/create/update avoids a per-object SELECT that almost always
        # returns nothing (mirrors AppliedControlReadSerializer).
        if self.context.get("action") != "retrieve":
            return ret
        from django.contrib.contenttypes.models import ContentType

        content_type = ContentType.objects.get_for_model(instance.__class__)
        sync_mappings = [
            {
                "id": mapping.id,
                "remote_id": mapping.remote_id,
                "sync_status": mapping.sync_status,
                "last_synced_at": mapping.last_synced_at,
                "last_sync_direction": mapping.last_sync_direction,
                "error_message": mapping.error_message,
                "provider": mapping.configuration.provider.name,
            }
            for mapping in SyncMapping.objects.filter(
                content_type=content_type, local_object_id=instance.id
            )
            .select_related("configuration__provider")
            .only(
                "id",
                "remote_id",
                "sync_status",
                "last_synced_at",
                "last_sync_direction",
                "error_message",
                "configuration__provider__name",
            )
        ]
        if sync_mappings:
            ret["sync_mappings"] = sync_mappings
        return ret


class AssetWriteSerializer(
    AssignmentNotificationMixin,
    IntegrationLinkSerializerMixin,
    CustomFieldsSerializerMixin,
    BaseModelSerializer,
):
    assignment_notifications = {"owner": "object_assignment"}

    ebios_rm_studies = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=EbiosRMStudy.objects.all(),
        required=False,
        allow_null=True,
        write_only=True,
    )
    lifecycle_stage = serializers.PrimaryKeyRelatedField(
        queryset=Terminology.objects.filter(
            field_path=Terminology.FieldPath.ASSET_LIFECYCLE_STAGE
        ),
        required=False,
        allow_null=True,
    )
    parent_assets = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Asset.objects.all(),
        required=False,
    )
    support_assets = serializers.PrimaryKeyRelatedField(
        source="child_assets",
        many=True,
        queryset=Asset.objects.all(),
        required=False,
    )
    solutions = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Solution.objects.all(),
        required=False,
    )
    security_exceptions = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=SecurityException.objects.all(),
        required=False,
    )
    documents = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=DocumentContainer.objects.all(),
        required=False,
    )
    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=AppliedControl.objects.all(),
        required=False,
    )
    vulnerabilities = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Vulnerability.objects.all(),
        required=False,
    )
    incidents = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Incident.objects.all(),
        required=False,
    )
    organisation_objectives = serializers.PrimaryKeyRelatedField(
        queryset=OrganisationObjective.objects.all(),
        many=True,
        required=False,
    )

    class Meta:
        model = Asset
        exclude = ["business_value"]
        # Set through `core.asset_tiers.set_asset_tier` only.
        read_only_fields = ["security_tier"]

    def get_fields(self):
        fields = super().get_fields()
        # Document the stored dict shape: reads return a display list that can't be written back (#4526)
        for name, jsonschema, example in (
            (
                "security_objectives",
                Asset.SECURITY_OBJECTIVES_JSONSCHEMA,
                {"confidentiality": {"value": 2, "is_enabled": True}},
            ),
            (
                "security_capabilities",
                Asset.SECURITY_OBJECTIVES_JSONSCHEMA,
                {"confidentiality": {"value": 2, "is_enabled": True}},
            ),
            (
                "disaster_recovery_objectives",
                Asset.DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA,
                {"rto": {"value": 3600}},
            ),
            (
                "recovery_capabilities",
                Asset.DISASTER_RECOVERY_OBJECTIVES_JSONSCHEMA,
                {"rto": {"value": 3600}},
            ),
        ):
            (item,) = jsonschema["properties"]["objectives"][
                "patternProperties"
            ].values()
            # OpenAPI 3.0 has no patternProperties
            schema = {
                "type": "object",
                "properties": {
                    "objectives": {"type": "object", "additionalProperties": item}
                },
                "example": {"objectives": example},
            }
            extend_schema_field(schema)(fields[name])
        return fields

    def validate_lifecycle_stage(self, stage):
        # A hidden stage stays valid on assets that already carry it.
        current = getattr(self.instance, "lifecycle_stage_id", None)
        if stage and not stage.is_visible and stage.id != current:
            raise serializers.ValidationError("This lifecycle stage is hidden.")
        return stage

    def validate(self, data):
        # Link checks first: the cycle walk below follows hidden assets, and its
        # answer must not tell where a hidden asset sits in the graph.
        data = super().validate(data)
        parent_assets = data.get("parent_assets")
        support_assets = data.get("child_assets", [])
        if parent_assets is None:
            # A request that only sets the supports keeps the asset's parents.
            parent_assets = (
                self.instance.parent_assets.all()
                if self.instance and support_assets
                else []
            )
        # The graph has a cycle when the asset, or one it is put above, is also
        # above it.
        below = set(support_assets)
        if self.instance:
            if self.instance in below:
                raise serializers.ValidationError("errorAssetGraphMustNotContainCycles")
            below.add(self.instance)
        for asset in parent_assets:
            if below & asset.ancestors_plus_self():
                raise serializers.ValidationError("errorAssetGraphMustNotContainCycles")
        return data

    def create(self, validated_data):
        parent_assets = validated_data.pop("parent_assets", None)
        child_assets = validated_data.pop("child_assets", None)
        applied_controls = validated_data.pop("applied_controls", None)
        vulnerabilities = validated_data.pop("vulnerabilities", None)
        incidents = validated_data.pop("incidents", None)
        asset = super().create(validated_data)

        if parent_assets is not None:
            asset.parent_assets.set(parent_assets)
        if child_assets is not None:
            asset.child_assets.set(child_assets)
        if applied_controls is not None:
            asset.applied_controls.set(applied_controls)
        if vulnerabilities is not None:
            asset.vulnerabilities.set(vulnerabilities)
        if incidents is not None:
            asset.incidents.set(incidents)

        return asset

    def update(self, instance, validated_data):
        parent_assets = validated_data.pop("parent_assets", None)
        child_assets = validated_data.pop("child_assets", None)
        applied_controls = validated_data.pop("applied_controls", None)
        vulnerabilities = validated_data.pop("vulnerabilities", None)
        incidents = validated_data.pop("incidents", None)

        instance = super().update(instance, validated_data)

        # Set parent_assets and support_assets (child_assets) if provided
        if parent_assets is not None:
            instance.parent_assets.set(parent_assets)
        if child_assets is not None:
            instance.child_assets.set(child_assets)
        if applied_controls is not None:
            instance.applied_controls.set(applied_controls)
        if vulnerabilities is not None:
            instance.vulnerabilities.set(vulnerabilities)
        if incidents is not None:
            instance.incidents.set(incidents)

        return instance


class AssetTierChangeReadSerializer(BaseModelSerializer):
    asset = FieldsRelatedField()
    tier = FieldsRelatedField(["id", "name", "hexcolor"])
    previous_tier = FieldsRelatedField(["id", "name", "hexcolor"])
    changed_by = FieldsRelatedField(["id", "email"])
    folder = FieldsRelatedField(source="asset.folder")
    response = FieldsRelatedField(["id", "ref_id"])

    class Meta:
        model = AssetTierChange
        exclude = []


class AssetTierChangeWriteSerializer(BaseModelSerializer):
    """A tier set by hand, skipping the questions: the reason is required."""

    tier = serializers.PrimaryKeyRelatedField(
        queryset=Terminology.objects.filter(
            field_path=Terminology.FieldPath.ASSET_SECURITY_TIER, is_visible=True
        )
    )
    note = serializers.CharField()

    class Meta:
        model = AssetTierChange
        fields = ["id", "asset", "tier", "note"]

    def create(self, validated_data):
        self._check_object_perm(validated_data, "add")
        return set_asset_tier(
            source=AssetTierChange.Source.MANUAL,
            user=self.context["request"].user,
            **validated_data,
        )


class AssetReadSerializer(AssetWriteSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    parent_assets = FieldsRelatedField(many=True)
    support_assets = FieldsRelatedField(source="child_assets", many=True)
    owner = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    type = serializers.CharField(source="get_type_display")
    security_exceptions = FieldsRelatedField(many=True)
    personal_data = FieldsRelatedField(many=True)
    asset_class = FieldsRelatedField(["id", "name"])
    lifecycle_stage = FieldsRelatedField(["id", "name"])
    security_tier = FieldsRelatedField(["id", "name", "hexcolor"])
    overridden_children_capabilities = FieldsRelatedField(["id", "name"], many=True)
    solutions = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    documents = FieldsRelatedField(many=True)

    children_assets = serializers.SerializerMethodField()
    security_objectives = serializers.SerializerMethodField()
    disaster_recovery_objectives = serializers.SerializerMethodField()
    security_capabilities = serializers.SerializerMethodField()
    recovery_capabilities = serializers.SerializerMethodField()
    security_objectives_comparison = serializers.SerializerMethodField()
    recovery_objectives_comparison = serializers.SerializerMethodField()

    def get_children_assets(self, obj):
        """
        Gets pre-calculated descendant IDs for list views, with a fallback for detail views.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            # Use pre-calculated data if available
            return optimized_data.get("descendants", {}).get(obj.id, [])

        # Fallback for single object serialization
        return list(obj.children_assets.annotate(str=F("name")).values("id", "str"))

    def get_security_objectives(self, obj):
        """
        Gets pre-calculated security objectives for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("security_objectives", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.get_security_objectives_display()

    def get_disaster_recovery_objectives(self, obj):
        """
        Gets pre-calculated disaster recovery objectives for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("disaster_recovery_objectives", {}).get(
                obj.id, []
            )

        # Fallback for single object serialization
        return obj.get_disaster_recovery_objectives_display()

    def get_security_capabilities(self, obj):
        """
        Gets pre-calculated security capabilities for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("security_capabilities", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.get_security_capabilities_display()

    def get_recovery_capabilities(self, obj):
        """
        Gets pre-calculated recovery capabilities for list views, with a fallback.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("recovery_capabilities", {}).get(obj.id, [])

        # Fallback for single object serialization
        return obj.get_recovery_capabilities_display()

    def get_security_objectives_comparison(self, obj):
        """
        Gets comparison of security objectives vs capabilities with verdict.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data and "security_objectives_comparison" in optimized_data:
            return optimized_data["security_objectives_comparison"].get(obj.id, [])
        return obj.get_security_objectives_comparison()

    def get_recovery_objectives_comparison(self, obj):
        """
        Gets comparison of recovery objectives vs capabilities with verdict.
        """
        optimized_data = self.context.get("optimized_data")
        if optimized_data and "recovery_objectives_comparison" in optimized_data:
            return optimized_data["recovery_objectives_comparison"].get(obj.id, [])
        return obj.get_recovery_objectives_comparison()


class AssetListSerializer(CustomFieldsSerializerMixin, BaseModelSerializer):
    """
    Lightweight serializer for the assets list view.

    Only includes fields rendered in the assets table (see frontend `table.ts`),
    plus the aggregated objectives that the list also displays. Capability
    aggregates and the `*_comparison` fields are skipped here to avoid the
    per-row graph traversals they trigger — those remain on `AssetReadSerializer`
    for the detail view.
    """

    folder = FieldsRelatedField()
    asset_class = FieldsRelatedField(["id", "name"])
    lifecycle_stage = FieldsRelatedField(["id", "name"])
    security_tier = FieldsRelatedField(["id", "name", "hexcolor"])
    owner = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    parent_assets = FieldsRelatedField(many=True)
    type = serializers.CharField(source="get_type_display")
    security_objectives = serializers.SerializerMethodField()
    disaster_recovery_objectives = serializers.SerializerMethodField()

    class Meta:
        model = Asset
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "type",
            "is_primary",
            "is_business_function",
            "is_internet_facing",
            "is_crown_jewel",
            "folder",
            "asset_class",
            "lifecycle_stage",
            "security_tier",
            "owner",
            "filtering_labels",
            "parent_assets",
            "security_objectives",
            "disaster_recovery_objectives",
            "custom_fields",
            "created_at",
            "updated_at",
        ]

    def get_security_objectives(self, obj):
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("security_objectives", {}).get(obj.id, [])
        return obj.get_security_objectives_display()

    def get_disaster_recovery_objectives(self, obj):
        optimized_data = self.context.get("optimized_data")
        if optimized_data:
            return optimized_data.get("disaster_recovery_objectives", {}).get(
                obj.id, []
            )
        return obj.get_disaster_recovery_objectives_display()


class AssetAutocompleteSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    type = serializers.CharField(source="get_type_display")

    class Meta:
        model = Asset
        fields = ["id", "name", "ref_id", "type", "folder"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["str"] = str(instance)
        return data


class AppliedControlAutocompleteSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    category = serializers.CharField(source="get_category_display")

    class Meta:
        model = AppliedControl
        fields = ["id", "name", "ref_id", "folder", "category"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["str"] = str(instance)
        return data


class VulnerabilityAutocompleteSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()

    class Meta:
        model = Vulnerability
        fields = ["id", "name", "ref_id", "folder"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["str"] = str(instance)
        return data


class RiskScenarioAutocompleteSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    risk_assessment = FieldsRelatedField()

    class Meta:
        model = RiskScenario
        fields = ["id", "name", "ref_id", "folder", "risk_assessment"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["str"] = str(instance)
        return data


class AssetImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    parent_assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    # Canonical path, not a pk: asset classes are root-folder referentials and
    # never travel in the dump, so a pk would dangle on the target instance.
    asset_class = serializers.SerializerMethodField()

    def get_asset_class(self, obj) -> str | None:
        return obj.asset_class.full_path if obj.asset_class else None

    lifecycle_stage = serializers.SlugRelatedField(slug_field="name", read_only=True)
    security_tier = serializers.SlugRelatedField(slug_field="name", read_only=True)

    class Meta:
        model = Asset
        fields = [
            "type",
            "name",
            "description",
            "reference_link",
            "security_objectives",
            "disaster_recovery_objectives",
            "security_capabilities",
            "recovery_capabilities",
            "business_value",
            "is_business_function",
            "is_internet_facing",
            "is_crown_jewel",
            "observation",
            "ref_id",
            "dora_licenced_activity",
            "dora_criticality_assessment",
            "dora_criticality_justification",
            "dora_discontinuing_impact",
            "parent_assets",
            "asset_class",
            "lifecycle_stage",
            "security_tier",
            "folder",
            "created_at",
            "updated_at",
        ]


class AssetClassReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    parent = FieldsRelatedField()
    # Needed by the frontend to resolve the folder governing this object.
    folder = FieldsRelatedField()
    full_path = serializers.CharField()
    # `name`/`description` stay canonical: the edit form round-trips them.
    translated_name = serializers.CharField(source="get_name_translated")
    translated_description = serializers.CharField(
        source="get_description_translated", allow_blank=True, allow_null=True
    )

    class Meta:
        model = AssetClass
        exclude = ["created_at", "updated_at"]


class AssetClassWriteSerializer(BaseModelSerializer):
    # Built-ins are re-seeded at every startup: they are hidable, not editable.
    BUILTIN_EDITABLE_FIELDS = {"is_visible"}

    class Meta:
        model = AssetClass
        exclude = ["created_at", "updated_at", "folder"]

    def validate_name(self, value):
        if "/" in value:
            raise serializers.ValidationError(
                "The name cannot contain '/' for an Asset class."
            )
        return value

    def validate_parent(self, parent):
        """Check that the asset class tree will not contain cycles."""
        if parent is not None and self.instance in parent.ancestors_plus_self():
            raise serializers.ValidationError(
                "errorAssetClassGraphMustNotContainCycles"
            )
        return parent


class ReferenceControlWriteSerializer(BaseModelSerializer):
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )

    class Meta:
        model = ReferenceControl
        exclude = ["translations"]


class ReferenceControlReadSerializer(ReferentialSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id"])
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)

    class Meta:
        model = ReferenceControl
        exclude = ["translations"]


class ReferenceControlImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = ReferenceControl
        fields = [
            "ref_id",
            "name",
            "description",
            "urn",
            "provider",
            "category",
            "csf_function",
            "typical_evidence",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "folder",
            "library",
            "created_at",
            "updated_at",
        ]


"""class LibraryReadSerializer(BaseModelSerializer):
    class Meta:
        model = LoadedLibrary
        fields = "__all__"


class LibraryWriteSerializer(BaseModelSerializer):
    class Meta:
        model = LoadedLibrary
        fields = "__all__"
"""


class ThreatWriteSerializer(BaseModelSerializer):
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )

    class Meta:
        model = Threat
        exclude = ["translations"]


class ThreatReadSerializer(ReferentialSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id"])
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    is_legacy_ttp = serializers.SerializerMethodField()

    def get_is_legacy_ttp(self, obj) -> bool:
        return bool(obj.library and obj.library.urn in LEGACY_TTP_LIBRARIES)

    class Meta:
        model = Threat
        exclude = ["translations"]


class ThreatImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Threat
        fields = [
            "created_at",
            "updated_at",
            "folder",
            "urn",
            "ref_id",
            "provider",
            "name",
            "description",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "library",
        ]


REFERENTIAL_IMPORT_EXPORT_FIELDS = [
    "created_at",
    "updated_at",
    "folder",
    "urn",
    "ref_id",
    "provider",
    "name",
    "description",
    "annotation",
    "translations",
    "locale",
    "default_locale",
    "library",
]


class RiskScenarioWriteSerializer(BaseModelSerializer):
    # Note: Inherent risk fields are always accepted for writing,
    # but only displayed when inherent_risk feature flag is enabled
    FLAGGED_FIELDS = {"threat_models": "threat_modeling"}

    risk_matrix = serializers.PrimaryKeyRelatedField(
        read_only=True, source="risk_assessment.risk_matrix"
    )
    threat_models = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=ThreatModel.objects.all()
    )

    def validate_risk_assessment(self, value):
        self._ensure_immutable("risk_assessment", value)
        return value

    def validate(self, attrs):
        if (
            hasattr(self, "instance")
            and self.instance
            and self.instance.risk_assessment.is_locked
        ):
            raise serializers.ValidationError(
                "⚠️ Cannot modify the risk scenario when the risk assessment is locked."
            )

        antecedent_scenarios = attrs.get("antecedent_scenarios", [])
        consequent_scenarios = attrs.get("consequent_scenarios", [])

        # Check that the scenario graph will not contain cycles
        myset = set()
        if self.instance:
            myset = set([self.instance])

        if antecedent_scenarios:
            # Add all consequent scenarios to the set
            if self.instance:
                myset = myset | set(self.instance.consequent_scenarios.all())

            for scenario in antecedent_scenarios:
                if myset & set(scenario.ancestors_plus_self()):
                    raise serializers.ValidationError(
                        {
                            "antecedent_scenarios": "errorRiskScenarioGraphMustNotContainCycles"
                        }
                    )

        return super().validate(attrs)

    def create(self, validated_data):
        # Set folder from risk_assessment before the permission check in parent class
        if "risk_assessment" in validated_data and validated_data["risk_assessment"]:
            validated_data["folder"] = validated_data["risk_assessment"].folder

        owner_data = validated_data.get("owner", [])
        risk_scenario = super().create(validated_data)

        # Send notification to newly assigned owners
        if owner_data:
            self._send_assignment_notifications(
                risk_scenario, [actor.id for actor in owner_data]
            )

        return risk_scenario

    def update(self, instance, validated_data):
        # Track old owners before update
        old_owner_ids = set(instance.owner.values_list("id", flat=True))

        updated_instance = super().update(instance, validated_data)

        # Get new owners after update
        new_owner_ids = set(updated_instance.owner.values_list("id", flat=True))

        # Send notifications only to newly assigned owners
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        return updated_instance

    def _send_assignment_notifications(self, risk_scenario, owner_ids):
        """Send assignment notifications to the specified owners"""
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_risk_scenario_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                # Queue the task for async execution
                send_risk_scenario_assignment_notification(
                    risk_scenario.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send RiskScenario assignment notification: {str(e)}"
            )

    class Meta:
        model = RiskScenario
        exclude = ["folder"]


class RiskScenarioReadSerializer(RiskScenarioWriteSerializer):
    str = serializers.CharField(source="__str__", read_only=True)
    risk_assessment = FieldsRelatedField(["id", "name", "is_locked"])
    risk_matrix = FieldsRelatedField(source="risk_assessment.risk_matrix")
    folder = FieldsRelatedField()
    version = serializers.StringRelatedField(source="risk_assessment.version")
    operational_scenario = FieldsRelatedField(["id", "name", "ebios_rm_study"])
    threats = FieldsRelatedField(many=True)
    threat_models = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    qualifications = FieldsRelatedField(many=True)
    risk_origin = FieldsRelatedField(["id", "name", "description"])
    antecedent_scenarios = FieldsRelatedField(
        many=True, fields=["id", "ref_id", "name"]
    )

    treatment = serializers.CharField()

    inherent_proba = serializers.JSONField(source="get_inherent_proba")
    inherent_impact = serializers.JSONField(source="get_inherent_impact")
    inherent_level = serializers.JSONField(source="get_inherent_risk")
    current_proba = serializers.JSONField(source="get_current_proba")
    current_impact = serializers.JSONField(source="get_current_impact")
    current_level = serializers.JSONField(source="get_current_risk")
    residual_proba = serializers.JSONField(source="get_residual_proba")
    residual_impact = serializers.JSONField(source="get_residual_impact")
    residual_level = serializers.JSONField(source="get_residual_risk")

    strength_of_knowledge = serializers.JSONField(source="get_strength_of_knowledge")

    applied_controls = FieldsRelatedField(["id", "eta", "status"], many=True)
    existing_applied_controls = FieldsRelatedField(["id", "eta", "status"], many=True)
    incidents = FieldsRelatedField(many=True)

    owner = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(many=True)

    within_tolerance = serializers.CharField()

    class Meta:
        model = RiskScenario
        fields = "__all__"


class RiskScenarioImportExportSerializer(BaseModelSerializer):
    threats = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)
    risk_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    vulnerabilities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    existing_applied_controls = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    qualifications = serializers.SlugRelatedField(
        slug_field="name", read_only=True, many=True
    )
    risk_origin = serializers.SlugRelatedField(
        slug_field="name", read_only=True, many=False
    )
    antecedent_scenarios = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )

    class Meta:
        model = RiskScenario
        fields = [
            "ref_id",
            "name",
            "description",
            "risk_assessment",
            "target_treatment_date",
            "treatment",
            "threats",
            "vulnerabilities",
            "assets",
            "existing_applied_controls",
            "applied_controls",
            "antecedent_scenarios",
            "existing_controls",
            "inherent_proba",
            "inherent_impact",
            "current_proba",
            "current_impact",
            "residual_proba",
            "residual_impact",
            "strength_of_knowledge",
            "justification",
            "created_at",
            "updated_at",
            "qualifications",
            "risk_origin",
        ]


class AppliedControlWriteSerializer(
    CollectionMembershipMixin,
    CommitmentSerializerMixin,
    CustomFieldsSerializerMixin,
    BaseModelSerializer,
):
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    stakeholders = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Stakeholder.objects.all()
    )
    task_templates = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=TaskTemplate.objects.all()
    )
    incidents = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Incident.objects.all()
    )
    vulnerabilities = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Vulnerability.objects.all()
    )
    control_documents = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=DocumentContainer.objects.all()
    )
    cost = serializers.JSONField(required=False, allow_null=True)
    integration_config = serializers.PrimaryKeyRelatedField(
        required=False,
        allow_null=True,
        queryset=IntegrationConfiguration.objects.all(),
        write_only=True,
    )
    remote_object_id = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )

    def validate_cost(self, value):
        """Keep the stored currency when an update sends a cost without one.

        New controls are handled by ``AppliedControl.save()``, which fills a
        missing currency from the global setting.
        """
        existing = getattr(self.instance, "cost", None)
        if (
            isinstance(value, dict)
            and not value.get("currency")
            and isinstance(existing, dict)
            and existing.get("currency")
        ):
            value["currency"] = existing["currency"]
        return value

    def validate(self, attrs):
        return self.validate_commitment(super().validate(attrs))

    def create(self, validated_data: Any):
        commitment_data = dict(validated_data)
        self.pop_commitment(validated_data)
        validated_data.pop("remote_object_id", None)
        validated_data.pop("integration_config", None)

        owner_data = validated_data.get("owner", [])
        findings = validated_data.pop("findings", [])
        task_templates = validated_data.pop("task_templates", [])
        incidents = validated_data.pop("incidents", [])
        applied_control = super().create(validated_data)
        if findings:
            applied_control.findings.set(findings)
        if task_templates:
            applied_control.task_templates.set(task_templates)
        if incidents:
            applied_control.incidents.set(incidents)

        # Send notification to newly assigned owners
        if owner_data:
            self._send_assignment_notifications(
                applied_control, [user.id for user in owner_data]
            )

        # `validate_commitment` accepts an opening move on create, so honour it here
        # rather than returning 201 with the state silently dropped.
        self.apply_commitment(applied_control, commitment_data)

        return applied_control

    def update(self, instance, validated_data):
        # Track old owners before update
        old_owner_ids = set(instance.owner.values_list("id", flat=True))
        old_folder_id = instance.folder_id

        commitment_data = dict(validated_data)
        self.pop_commitment(validated_data)
        findings = validated_data.pop("findings", None)
        task_templates = validated_data.pop("task_templates", None)
        incidents = validated_data.pop("incidents", None)

        # The host and its promise move together: a failed commitment write must not
        # leave the date changed with nothing promised against it. Notifications stay
        # outside — they are not part of the record.
        with transaction.atomic():
            updated_instance = super().update(instance, validated_data)

            if findings is not None:
                updated_instance.findings.set(findings)
            if task_templates is not None:
                updated_instance.task_templates.set(task_templates)
            if incidents is not None:
                updated_instance.incidents.set(incidents)

            if old_folder_id != updated_instance.folder_id:
                # A commitment is only ever as visible as the object it is about.
                updated_instance.commitments.update(folder=updated_instance.folder)

            self.apply_commitment(updated_instance, commitment_data)

        # Get new owners after update
        new_owner_ids = set(updated_instance.owner.values_list("id", flat=True))

        # Send notifications only to newly assigned owners
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        return updated_instance

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        sync_mappings = [
            {
                "id": mapping.id,
                "remote_id": mapping.remote_id,
                "sync_status": mapping.sync_status,
                "last_synced_at": mapping.last_synced_at,
                "last_sync_direction": mapping.last_sync_direction,
                "error_message": mapping.error_message,
                "provider": mapping.configuration.provider.name,
            }
            for mapping in SyncMapping.objects.filter(local_object_id=instance.id).only(
                "id",
                "remote_id",
                "sync_status",
                "last_synced_at",
                "last_sync_direction",
                "error_message",
                "configuration__provider__name",
            )
        ]
        if sync_mappings:
            ret["sync_mappings"] = sync_mappings
        return ret

    def _send_assignment_notifications(self, applied_control, owner_ids):
        """Send assignment notifications to the specified owners"""
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_applied_control_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                # Queue the task for async execution
                send_applied_control_assignment_notification(
                    applied_control.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send AppliedControl assignment notification: {str(e)}"
            )

    class Meta:
        model = AppliedControl
        fields = "__all__"


class AppliedControlReadSerializer(AppliedControlWriteSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    incidents = FieldsRelatedField(many=True)
    reference_control = FieldsRelatedField()
    priority = serializers.CharField(source="get_priority_display")
    category = serializers.CharField(
        source="get_category_display"
    )  # type : get_type_display
    csf_function = serializers.CharField(
        source="get_csf_function_display"
    )  # type : get_type_display
    evidences = FieldsRelatedField(many=True)
    metric_instances = FieldsRelatedField(many=True)
    objectives = FieldsRelatedField(many=True)
    effort = serializers.CharField(source="get_effort_display")
    control_impact = serializers.CharField(source="get_control_impact_display")
    cost = serializers.JSONField()
    annual_cost = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )
    currency = serializers.SerializerMethodField()
    annual_cost_display = serializers.SerializerMethodField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    assets = FieldsRelatedField(many=True)

    ranking_score = serializers.IntegerField(source="get_ranking_score")
    owner = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    state = serializers.SerializerMethodField()
    findings_count = serializers.IntegerField(source="findings.count")
    is_assigned = serializers.BooleanField(read_only=True)
    linked_models = serializers.SerializerMethodField()

    def get_linked_models(self, obj):
        from core.views import APPLIED_CONTROL_LINKED_FIELD_NAMES

        return [
            name
            for name in APPLIED_CONTROL_LINKED_FIELD_NAMES
            if getattr(obj, f"has_{name}", False)
        ]

    def get_state(self, obj):
        if not obj.eta:
            return None
        return time_state(obj.eta.isoformat())

    def get_currency(self, obj):
        # Legacy rows can hold a non-dict cost (a string from an old import).
        cost = obj.cost if isinstance(obj.cost, dict) else {}
        return cost.get("currency") or get_global_currency()

    def get_annual_cost_display(self, obj):
        annual_cost = obj.annual_cost
        if annual_cost == 0:
            return ""
        currency = self.get_currency(obj)
        return AppliedControl._stringify_cost(f"{annual_cost:,.2f}", currency)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if self.context.get("action") == "retrieve":
            sync_mappings = [
                {
                    "id": mapping.id,
                    "remote_id": mapping.remote_id,
                    "sync_status": mapping.sync_status,
                    "last_synced_at": mapping.last_synced_at,
                    "last_sync_direction": mapping.last_sync_direction,
                    "error_message": mapping.error_message,
                    "provider": mapping.configuration.provider.name,
                }
                for mapping in SyncMapping.objects.filter(local_object_id=instance.id)
                .select_related("configuration__provider")
                .only(
                    "id",
                    "remote_id",
                    "sync_status",
                    "last_synced_at",
                    "last_sync_direction",
                    "error_message",
                    "configuration__provider__name",
                )
            ]
            if sync_mappings:
                ret["sync_mappings"] = sync_mappings
        return ret


class AppliedControlBulkReadSerializer(AppliedControlReadSerializer):
    """Like AppliedControlReadSerializer but reads daily_rate from context to
    avoid a per-row GlobalSettings query, and drops sync_mappings (internal
    integration state, irrelevant to a bulk pull) to avoid a per-row query."""

    annual_cost = serializers.SerializerMethodField()
    annual_cost_display = serializers.SerializerMethodField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # instance-level so the metaclass doesn't register it as a field
        self._annual_cost_repr = serializers.DecimalField(
            max_digits=12, decimal_places=2, read_only=True
        )

    def get_annual_cost(self, obj):
        value = obj.compute_annual_cost(self.context.get("daily_rate"))
        return self._annual_cost_repr.to_representation(value)

    def get_annual_cost_display(self, obj):
        annual_cost = obj.compute_annual_cost(self.context.get("daily_rate"))
        if annual_cost == 0:
            return ""
        currency = self.get_currency(obj)
        return AppliedControl._stringify_cost(f"{annual_cost:,.2f}", currency)

    def to_representation(self, instance):
        # skip Write/Read.to_representation, which query SyncMapping per row
        return BaseModelSerializer.to_representation(self, instance)


class AppliedControlListSerializer(
    CommitmentSerializerMixin, CustomFieldsSerializerMixin, BaseModelSerializer
):
    """
    Lightweight serializer for the applied controls list view.

    Drops the per-row DB-touching fields from `AppliedControlReadSerializer`
    that the list table does not render:
      - `findings_count` (source="findings.count" → COUNT per row); the related
        findings themselves are served instead, prefetched
      - `ranking_score` (iterates non-prefetched risk_scenarios → 1 query per row)
      - `annual_cost` / `annual_cost_display` / `currency`
        (property hits GlobalSettings per row, called twice)
      - `state`, `evidences`, `objectives`, `security_exceptions`, `path`
        (not displayed on the table)

    Inherits from `BaseModelSerializer` (not `AppliedControlWriteSerializer`)
    to skip the unconditional `SyncMapping` query in Write.to_representation
    that would otherwise also fire per row on the list.
    """

    # Only what the table renders: the full history would be dead weight per row.
    COMMITMENT_FIELD_NAMES = COMMITMENT_LIST_FIELDS

    folder = FieldsRelatedField()
    reference_control = FieldsRelatedField()
    priority = serializers.CharField(source="get_priority_display")
    category = serializers.CharField(source="get_category_display")
    csf_function = serializers.CharField(source="get_csf_function_display")
    effort = serializers.CharField(source="get_effort_display")
    control_impact = serializers.CharField(source="get_control_impact_display")
    cost = serializers.JSONField()
    owner = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    assets = FieldsRelatedField(many=True)
    # The action plan shows which findings a control answers, not how many.
    findings = FieldsRelatedField(many=True)
    is_assigned = serializers.SerializerMethodField()
    linked_models = serializers.SerializerMethodField()

    class Meta:
        model = AppliedControl
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "link",
            "status",
            "priority",
            "category",
            "csf_function",
            "control_impact",
            "effort",
            "eta",
            "start_date",
            "expiry_date",
            "progress_field",
            "cost",
            "observation",
            "folder",
            "reference_control",
            "owner",
            "filtering_labels",
            "assets",
            "findings",
            "is_assigned",
            "linked_models",
            "custom_fields",
            "created_at",
            "updated_at",
        ]

    def get_is_assigned(self, obj):
        # `owner` is prefetched on the list path; `.all()` hits the prefetch
        # cache, while `.exists()` (the model @property) bypasses it.
        return bool(obj.owner.all())

    def get_linked_models(self, obj):
        from core.views import APPLIED_CONTROL_LINKED_FIELD_NAMES

        return [
            name
            for name in APPLIED_CONTROL_LINKED_FIELD_NAMES
            if getattr(obj, f"has_{name}", False)
        ]


class ActionPlanSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    reference_control = FieldsRelatedField()
    priority = serializers.CharField(source="get_priority_display")
    category = serializers.CharField(
        source="get_category_display"
    )  # type : get_type_display
    csf_function = serializers.CharField(
        source="get_csf_function_display"
    )  # type : get_type_display
    evidences = FieldsRelatedField(many=True)
    effort = serializers.CharField(source="get_effort_display")
    control_impact = serializers.CharField(source="get_control_impact_display")
    status = serializers.CharField(source="get_status_display")
    status_code = serializers.CharField(source="status", read_only=True)
    cost = serializers.JSONField()
    annual_cost = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )

    ranking_score = serializers.IntegerField(source="get_ranking_score")
    owner = FieldsRelatedField(many=True)

    class Meta:
        model = AppliedControl
        fields = "__all__"


class ComplianceAssessmentActionPlanSerializer(ActionPlanSerializer):
    requirement_assessments = serializers.SerializerMethodField(
        method_name="get_requirement_assessments"
    )
    evidence_attachments = serializers.SerializerMethodField()
    task_templates = serializers.SerializerMethodField()

    def get_task_templates(self, obj):
        if not self.context.get("with_tasks"):
            return None
        scoped = self.context.get("scoped_ra_ids", set())
        tasks = {task.id: task for task in obj.task_templates.all()}
        for ra in obj.requirement_assessments.all():
            if str(ra.id) in scoped:
                tasks.update({task.id: task for task in ra.task_templates.all()})
        return [{"id": str(task.id), "str": str(task)} for task in tasks.values()]

    def get_requirement_assessments(self, obj):
        pk = self.context.get("pk")
        if pk is None:
            return None
        requirement_assessments = RequirementAssessment.objects.filter(
            compliance_assessment=pk, applied_controls=obj
        )
        return [
            {
                "str": str(req.requirement.safe_display_str),
                "id": str(req.id),
            }
            for req in requirement_assessments
        ]

    def get_evidence_attachments(self, obj):
        attachments = []
        evidences = obj.evidences.all()
        if "viewable_evidences" in self.context:
            evidences = evidences.filter(id__in=self.context["viewable_evidences"])
        for evidence in evidences:
            filename = evidence.filename()
            if filename:
                attachments.append(
                    {
                        "id": str(evidence.id),
                        "str": str(evidence),
                        "filename": filename,
                    }
                )
        return attachments

    class Meta:
        model = AppliedControl
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "folder",
            "status",
            "status_code",
            "progress_field",
            "eta",
            "expiry_date",
            "priority",
            "category",
            "csf_function",
            "effort",
            "control_impact",
            "cost",
            "annual_cost",
            "ranking_score",
            "requirement_assessments",
            "reference_control",
            "evidences",
            "evidence_attachments",
            "task_templates",
            "observation",
            "owner",
            "created_at",
            "updated_at",
        ]


class RiskAssessmentActionPlanSerializer(ActionPlanSerializer):
    assets = FieldsRelatedField(many=True)
    risk_scenarios = serializers.SerializerMethodField(method_name="get_risk_scenarios")

    def get_risk_scenarios(self, obj):
        pk = self.context.get("pk")
        if pk is None:
            return None
        link_type = self.context.get("link_type", LINK_ALL)
        risk_scenarios = (
            RiskScenario.objects.filter(risk_assessment=pk)
            .filter(linked_scenarios_q(obj, link_type))
            .distinct()
        )
        return [
            {
                "str": str(req.ref_id + " - " + req.name),
                "id": str(req.id),
            }
            for req in risk_scenarios
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        selected = self.context.get("selected_scenario_ids")
        if selected is None or data.get("risk_scenarios") is None:
            return data
        # With a selection, the column lists the selected scenarios and the rest
        # move aside, so a control covering other risks still says so.
        linked = data["risk_scenarios"]
        data["risk_scenarios"] = [s for s in linked if s["id"] in selected]
        data["risk_scenarios_outside_selection"] = [
            s for s in linked if s["id"] not in selected
        ]
        return data

    class Meta:
        model = AppliedControl
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "folder",
            "status",
            "status_code",
            "progress_field",
            "eta",
            "expiry_date",
            "priority",
            "category",
            "csf_function",
            "effort",
            "control_impact",
            "cost",
            "annual_cost",
            "ranking_score",
            "risk_scenarios",
            "assets",
            "reference_control",
            "evidences",
            "owner",
            "created_at",
            "updated_at",
        ]


class AppliedControlDuplicateSerializer(BaseModelSerializer):
    duplicate_evidences = serializers.BooleanField(default=False)

    class Meta:
        model = AppliedControl
        fields = ["name", "description", "folder", "duplicate_evidences"]


class AppliedControlMergeTargetSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=["new", "existing"])
    id = serializers.UUIDField(required=False)
    fields = serializers.DictField(required=False)

    def validate(self, attrs):
        if attrs["type"] == "existing" and not attrs.get("id"):
            raise serializers.ValidationError(
                {"id": "target.id is required when type='existing'"}
            )
        if attrs["type"] == "new" and not attrs.get("fields"):
            raise serializers.ValidationError(
                {"fields": "target.fields is required when type='new'"}
            )
        return attrs


class AppliedControlMergeRequestSerializer(serializers.Serializer):
    """Shape-only validation for POST /applied-controls/merge/. Dedupes
    source_ids, collapses target-in-sources to a survivor merge."""

    MAX_SOURCES = 20

    source_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        max_length=MAX_SOURCES,
    )
    target = AppliedControlMergeTargetSerializer()
    dry_run = serializers.BooleanField(default=False)

    def validate_source_ids(self, value):
        seen: set[str] = set()
        deduped = []
        for sid in value:
            key = str(sid)
            if key not in seen:
                seen.add(key)
                deduped.append(sid)
        return deduped

    def validate(self, attrs):
        target = attrs["target"]
        if target["type"] == "existing":
            target_id = str(target["id"])
            attrs["source_ids"] = [
                s for s in attrs["source_ids"] if str(s) != target_id
            ]
            if not attrs["source_ids"]:
                raise serializers.ValidationError(
                    "After excluding the target from source_ids, no sources remain."
                )
        return attrs


class AppliedControlImportExportSerializer(BaseModelSerializer):
    reference_control = HashSlugRelatedField(slug_field="pk", read_only=True)
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    objectives = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = AppliedControl
        fields = [
            "folder",
            "ref_id",
            "name",
            "description",
            "priority",
            "reference_control",
            "created_at",
            "updated_at",
            "category",
            "csf_function",
            "status",
            "start_date",
            "eta",
            "expiry_date",
            "link",
            "effort",
            "control_impact",
            "cost",
            "progress_field",
            "observation",
            "evidences",
            "objectives",
            "assets",
        ]


class PolicyWriteSerializer(AppliedControlWriteSerializer):
    class Meta:
        model = Policy
        fields = "__all__"


class PolicyReadSerializer(AppliedControlReadSerializer):
    path = PathField(read_only=True)
    validation_flows = ValidationFlowsField()

    class Meta:
        model = Policy
        fields = "__all__"


class ActorReadSerializer(BaseModelSerializer):
    specific = FieldsRelatedField()
    str = serializers.CharField(source="__str__")

    class Meta:
        model = Actor
        fields = ["id", "str", "type", "specific"]


def makes_domain_manager(actor: User, group: UserGroup) -> bool:
    """Whether `group` is what makes `actor` a domain manager: it grants Domain
    Manager (BI-RL-DMA) and the actor does not administer the domain from a
    higher level (a global admin, or a parent-domain manager)."""
    if not RoleAssignment.objects.filter(
        user_group=group, role__name="BI-RL-DMA"
    ).exists():
        return False
    # is_access_allowed walks up from the PARENT folder, so a match means the
    # actor holds group-management rights at a strictly higher level (global or
    # parent domain) — never via this group's own scope.
    parent = group.folder.parent_folder
    return parent is None or not RoleAssignment.is_access_allowed(
        actor, Permission.objects.get(codename="change_usergroup"), parent
    )


def holds_group_only_through(actor: User, group: UserGroup, team_ids) -> bool:
    """Whether `actor` holds `group` through these teams and nothing else: no
    direct membership, and no other team passing it on."""
    holding_teams = Team.for_user(actor).filter(user_groups=group)
    return (
        not group.user_set.filter(pk=actor.pk).exists()
        and holding_teams.exists()
        and not holding_teams.exclude(pk__in=team_ids).exists()
    )


class TeamWriteSerializer(BaseModelSerializer):
    PEOPLE_FIELDS = ("leader", "deputies", "members")
    _kept_unseen: frozenset = frozenset()

    class Meta:
        model = Team
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "team_email",
            "leader",
            "deputies",
            "members",
            "user_groups",
        ]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self.refuse_outsiders(attrs)
        self.enforce_group_rights(attrs)
        return attrs

    def refuse_outsiders(self, attrs) -> None:
        joining = self._joining(attrs)
        service_accounts = set(
            ServiceAccount.objects.filter(
                user__in=[user for users in joining.values() for user in users]
            ).values_list("user_id", flat=True)
        )
        errors = {}
        for field, users in joining.items():
            if any(user.is_third_party for user in users):
                errors[field] = ["thirdPartyCannotJoinTeam"]
            elif any(user.pk in service_accounts for user in users):
                errors[field] = ["serviceAccountCannotJoinTeam"]
        if errors:
            self._deny("team_outsider", errors)

    def _joining(self, attrs) -> dict[str, list[User]]:
        team = self.instance
        joining = {}
        leader = attrs.get("leader")
        if leader is not None and (team is None or leader.pk != team.leader_id):
            joining["leader"] = [leader]
        for field in ("deputies", "members"):
            if not attrs.get(field):
                continue
            current = (
                set(getattr(team, field).values_list("pk", flat=True))
                if team
                else set()
            )
            users = [user for user in attrs[field] if user.pk not in current]
            if users:
                joining[field] = users
        return joining

    def enforce_group_rights(self, attrs) -> None:
        request = self.context.get("request")
        if request is None:
            return

        current = (
            set(UserGroup.objects.filter(teams=self.instance).select_related("folder"))
            if self.instance
            else set()
        )
        assigned = current
        if "user_groups" in attrs:
            assigned = self._submitted_user_groups(attrs, current, request.user)
            if not self._may_manage(request.user, current ^ assigned):
                self._deny(
                    "team_group_assignment",
                    {"user_groups": ["missingPermissionToManageUserGroupMembership"]},
                )
        changed_people = self._changed_people(attrs)
        if assigned and changed_people and not self._may_manage(request.user, assigned):
            self._deny(
                "team_membership",
                {
                    field: ["teamHasUserGroupsYouCannotManage"]
                    for field in changed_people
                },
            )
        if self.instance is not None and current:
            leaves = not self._stays_in_team(request.user, attrs)
            self._refuse_self_lockout(
                request.user,
                self.instance,
                current if leaves else current - assigned,
                {
                    field: ["attemptToRemoveSelfFromDomainAdminGroup"]
                    for field in (changed_people if leaves else ["user_groups"])
                },
            )

    def _stays_in_team(self, user: User, attrs) -> bool:
        leader = attrs["leader"] if "leader" in attrs else self.instance.leader
        if leader is not None and leader.pk == user.pk:
            return True
        for field in ("deputies", "members"):
            if field in attrs:
                if any(person.pk == user.pk for person in attrs[field] or []):
                    return True
            elif getattr(self.instance, field).filter(pk=user.pk).exists():
                return True
        return False

    def _refuse_self_lockout(
        self, requester: User, team: Team, lost_groups, errors
    ) -> None:
        # The rule of UserGroupViewSet.remove_members, for the same loss
        # reached from the team: dropping the group, leaving, deleting.
        if not lost_groups or not Team.for_user(requester).filter(pk=team.pk).exists():
            return
        if any(
            holds_group_only_through(requester, group, [team.pk])
            and makes_domain_manager(requester, group)
            for group in lost_groups
        ):
            self._deny("team_self_lockout", errors)

    def assign_user_group(self, group: UserGroup) -> Team:
        # One link, for the group's add-members: writing the team's whole list
        # there would undo what another request changed on it in between.
        team = self.instance
        if self._unassignable(group):
            self._deny(
                "team_unassignable_group",
                {"user_groups": ["administratorGroupCannotBeAssignedToTeam"]},
            )
        request = self.context.get("request")
        if request is not None and not self._may_manage(request.user, {group}):
            self._deny(
                "team_group_assignment",
                {"user_groups": ["missingPermissionToManageUserGroupMembership"]},
            )
        self._check_object_perm(team, "change")
        team.user_groups.add(group)
        return team

    def delete(self, instance):
        request = self.context.get("request")
        assigned = set(
            UserGroup.objects.filter(teams=instance).select_related("folder")
        )
        if request is not None and not self._may_manage(request.user, assigned):
            self._deny("team_delete", {"error": "teamHasUserGroupsYouCannotManage"})
        if request is not None:
            self._refuse_self_lockout(
                request.user,
                instance,
                assigned,
                {"error": "attemptToRemoveSelfFromDomainAdminGroup"},
            )
        super().delete(instance)

    def to_representation(self, instance):
        # After a write the viewset's filtered prefetch is gone, so the answer
        # would otherwise list groups the requester cannot see.
        data = super().to_representation(instance)
        request = self.context.get("request")
        if request is not None and data.get("user_groups"):
            viewable_ids = {
                str(pk)
                for pk in RoleAssignment.get_viewable_object_ids(
                    request.user, UserGroup
                )
            }
            data["user_groups"] = [
                group_id
                for group_id in data["user_groups"]
                if str(group_id) in viewable_ids
            ]
        return data

    def _submitted_user_groups(self, attrs, current, requester) -> set[UserGroup]:
        # What an earlier pass kept is worked out again from the current groups.
        submitted = set(attrs["user_groups"] or []) - self._kept_unseen
        if any(
            group not in current and self._unassignable(group) for group in submitted
        ):
            self._deny(
                "team_unassignable_group",
                {"user_groups": ["administratorGroupCannotBeAssignedToTeam"]},
            )
        self._kept_unseen = frozenset()
        if current:
            # Groups the requester cannot see are absent from a full PUT echo;
            # keep them rather than reading the omission as a removal.
            viewable_ids = {
                str(pk)
                for pk in RoleAssignment.get_viewable_object_ids(requester, UserGroup)
            }
            self._kept_unseen = frozenset(
                g for g in current if str(g.id) not in viewable_ids
            )
        submitted |= self._kept_unseen
        attrs["user_groups"] = list(submitted)
        return submitted

    @staticmethod
    def _unassignable(group: UserGroup) -> bool:
        return group.builtin and group.name == Team.UNASSIGNABLE_USER_GROUP

    def _changed_people(self, attrs) -> list[str]:
        if self.instance is None:
            return [field for field in self.PEOPLE_FIELDS if attrs.get(field)]
        changed = []
        if "leader" in attrs:
            leader = attrs["leader"]
            if (leader.pk if leader else None) != self.instance.leader_id:
                changed.append("leader")
        for field in ("deputies", "members"):
            if field in attrs:
                submitted = {user.pk for user in attrs[field] or []}
                current = set(
                    getattr(self.instance, field).values_list("pk", flat=True)
                )
                if submitted != current:
                    changed.append(field)
        return changed

    @staticmethod
    def _may_manage(requester: User, groups: set[UserGroup]) -> bool:
        if not groups:
            return True
        perm = UserWriteSerializer._change_usergroup_perm()
        return all(
            RoleAssignment.is_access_allowed(user=requester, perm=perm, folder=g.folder)
            for g in groups
        )

    def _deny(self, guard: str, errors: dict) -> None:
        """Log the denied team operation as a security event, then raise it."""
        request = self.context.get("request")
        requester = getattr(request, "user", None) if request else None
        logger.warning(
            "denied privileged team operation",
            guard=guard,
            errors=errors,
            requester=getattr(requester, "email", None),
            target=str(self.instance) if self.instance else None,
        )
        raise PermissionDenied(errors)


class TeamReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    leader = FieldsRelatedField()
    deputies = FieldsRelatedField(many=True)
    members = FieldsRelatedField(many=True)
    user_groups = FieldsRelatedField(many=True)

    class Meta:
        model = Team
        fields = [
            "id",
            "name",
            "description",
            "folder",
            "team_email",
            "leader",
            "deputies",
            "members",
            "user_groups",
        ]


# A user's sign-in and administration details. Every domain member lists users
# through `view_user`, ambient on the root folder; these fields need the full view of
# the user: being them, or holding `view_user_full` or `change_user` on their folder
# (see the full-view-permissions ADR).
USER_FULL_VIEW_FIELDS = (
    "is_superuser",
    "has_mfa_enabled",
    "expiry_date",
    "keep_local_login",
    "can_connect_apps",
    "can_use_pat",
    "is_scim_managed",
    "is_jit_provisioned",
    "observation",
)


def full_user_view_folder_ids(request) -> models.QuerySet:
    """Folders where the requester has the full view of users, as a subquery looked
    up once per request."""
    folder_ids = getattr(request, "_full_user_view_folder_ids", None)
    if folder_ids is None:
        folder_ids = Folder.objects.filter(
            Q(
                id__in=RoleAssignment.get_allowed_folder_ids(
                    request.user, Permission.objects.get(codename="view_user_full")
                )
            )
            | Q(
                id__in=RoleAssignment.get_allowed_folder_ids(
                    request.user, ("change", User)
                )
            )
        ).values_list("id", flat=True)
        request._full_user_view_folder_ids = folder_ids
    return folder_ids


def has_full_user_view(request, user: User) -> bool:
    if user.pk == request.user.pk:
        return True
    # Asked once per serialized row, so tested in memory.
    folder_ids = getattr(request, "_full_user_view_folder_id_set", None)
    if folder_ids is None:
        folder_ids = set(full_user_view_folder_ids(request))
        request._full_user_view_folder_id_set = folder_ids
    return user.folder_id in folder_ids


def team_user_groups_by_user(request, users) -> dict:
    """For each of `users`, the user groups held through teams"""
    if request is None:
        return {}
    group_ids = Team.inherited_user_group_ids(user.pk for user in users)
    if not group_ids:
        return {}
    viewable = {
        group.pk: {"str": str(group), "builtin": group.builtin, "id": group.pk}
        for group in UserGroup.objects.filter(id__in=set().union(*group_ids.values()))
        .filter(id__in=RoleAssignment.get_viewable_object_ids(request.user, UserGroup))
        .select_related("folder")
        .only("id", "builtin", "name", "folder", "folder__name")
    }
    return {
        user_id: sorted(
            (viewable[pk] for pk in ids if pk in viewable),
            key=lambda group: group["str"].lower(),
        )
        for user_id, ids in group_ids.items()
    }


class UserFullViewMixin:
    full_view_fields = USER_FULL_VIEW_FIELDS

    def hide_full_view_fields(self, instance, data: dict) -> dict:
        """Drop the full-view fields unless the requester has the full view of the
        user. Without a request, nobody has."""
        request = self.context.get("request")
        if request is None or not has_full_user_view(request, instance):
            for field in self.full_view_fields:
                data.pop(field, None)
        return data


class UserReadSerializer(UserFullViewMixin, BaseModelSerializer):
    user_groups = FieldsRelatedField(fields=["builtin", "id"], many=True)
    team_user_groups = serializers.SerializerMethodField()
    idp_groups = FieldsRelatedField(many=True)
    has_mfa_enabled = serializers.BooleanField(read_only=True)
    folder = FieldsRelatedField()
    language = serializers.SerializerMethodField()

    def get_team_user_groups(self, obj) -> list[dict]:
        # A list works them out for its whole page (see UserViewSet); a single
        # user is looked up here.
        by_user = self.context.get("optimized_data", {}).get("team_user_groups")
        if by_user is None:
            by_user = team_user_groups_by_user(self.context.get("request"), [obj])
        return by_user.get(obj.pk, [])

    def get_language(self, obj):
        # The label, not the code: this feeds the detail view. The edit form reads the
        # code from the write serializer instead.
        code = obj.language_code()
        return dict(settings.LANGUAGES).get(code, code)

    def to_representation(self, instance):
        return self.hide_full_view_fields(instance, super().to_representation(instance))

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "user_groups",
            "idp_groups",
            "team_user_groups",
            "keep_local_login",
            "can_connect_apps",
            "can_use_pat",
            "is_third_party",
            "observation",
            "has_mfa_enabled",
            "expiry_date",
            "is_superuser",
            "is_scim_managed",
            "is_jit_provisioned",
            "folder",
            "language",
        ]


class UserRolesOnFolderSerializer(BaseModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "first_name", "last_name", "is_active", "roles"]

    def get_roles(self, obj):
        return [
            {"str": str(role)}
            for role in self.context["user_roles_map"].get(obj.id, [])
        ]


class UserWriteSerializer(UserFullViewMixin, BaseModelSerializer):
    # The edit form's state. `user_groups` is not the base-view field here: the
    # `object` action reads it through the viewset's visibility-filtered prefetch,
    # but a write drops that prefetch and returns the raw membership.
    full_view_fields = (*USER_FULL_VIEW_FIELDS, "is_local", "user_groups")

    is_local = serializers.BooleanField(required=False)
    has_mfa_enabled = serializers.BooleanField(read_only=True)
    # Deployment-owned bootstrap flag (CISO_ASSISTANT_SUPERUSER_EMAIL,
    # createsuperuser): the startup sync turns it into admin group membership,
    # so it must never be writable through the API, whoever the requester is.
    # validate() rejects attempted changes instead of letting DRF drop them.
    is_superuser = serializers.BooleanField(read_only=True)
    # Set once, when a representative's account is created (tprm): an account
    # never changes sides. Turning an internal user into a third party would
    # carry its internal groups along; the reverse would lift the limits a
    # third party is held to. Rejected in validate(), like is_superuser.
    is_third_party = serializers.BooleanField(read_only=True)
    # Lives in `preferences`, not a column, so it is declared rather than derived.
    language = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "language",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "user_groups",
            "keep_local_login",
            "can_connect_apps",
            "can_use_pat",
            "is_third_party",
            "is_local",
            "observation",
            "expiry_date",
            "is_superuser",
            "has_mfa_enabled",
        ]

    def validate_email(self, email):
        validate_email(email)
        unchanged = self.instance and self.instance.email.lower() == email.lower()
        if not unchanged and User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("user with this email already exists.")
        return email

    def validate_language(self, language):
        from iam.models import is_supported_language

        if language and not is_supported_language(language):
            raise serializers.ValidationError("unsupportedLanguage")
        return language

    @staticmethod
    def _change_usergroup_perm() -> Permission:
        return Permission.objects.get(
            codename="change_usergroup",
            content_type__app_label=UserGroup._meta.app_label,
            content_type__model=UserGroup._meta.model_name,
        )

    def _deny(self, guard: str, errors: dict) -> None:
        """Log the denied privileged user operation as a security event, then
        raise it. Error values are camelCase keys translated by the frontend."""
        request = self.context.get("request")
        requester = getattr(request, "user", None) if request else None
        logger.warning(
            "denied privileged user operation",
            guard=guard,
            errors=errors,
            requester=getattr(requester, "email", None),
            target=getattr(self.instance, "email", None),
        )
        raise PermissionDenied(errors)

    def _enforce_superuser_immutable(self) -> None:
        # The field is read-only, so DRF would silently ignore it; an attempted
        # change must fail loudly instead. Echoing the current value back (full
        # PUT of a previously fetched object) stays valid.
        if "is_superuser" not in self.initial_data:
            return
        requested = self.initial_data.get("is_superuser")
        if requested is None:
            return
        requested = serializers.BooleanField().run_validation(requested)
        current = bool(self.instance.is_superuser) if self.instance else False
        if requested != current:
            self._deny("superuser", {"is_superuser": ["cannotChangeSuperuserStatus"]})

    def _enforce_third_party_immutable(self) -> None:
        # Same reasoning as _enforce_superuser_immutable: fail loudly, and let
        # the current value be echoed back.
        requested = self.initial_data.get("is_third_party")
        if requested is None:
            return
        requested = serializers.BooleanField().run_validation(requested)
        current = bool(self.instance.is_third_party) if self.instance else False
        if requested != current:
            self._deny(
                "third_party", {"is_third_party": ["cannotChangeThirdPartyStatus"]}
            )

    def _enforce_group_membership_rights(self, attrs: dict) -> None:
        """Group membership grants the roles the group carries, so changing it
        requires change_usergroup on each affected group's folder — change_user
        alone must not let a user manager grant (or strip) the admin group.
        Only the delta is checked, so a full PUT echoing unchanged memberships
        still passes for a plain user manager."""
        if "user_groups" not in attrs:
            return
        request = self.context.get("request")
        if request is None:
            return
        # Not instance.user_groups.all(): the viewset prefetches that relation
        # filtered to the requester's viewable groups, which would hide the
        # memberships this guard exists to protect.
        current = (
            set(UserGroup.objects.filter(user=self.instance).select_related("folder"))
            if self.instance
            else set()
        )
        submitted = set(attrs["user_groups"] or [])
        if current:
            # Memberships in groups the requester cannot see are absent from a
            # full PUT echo; keep them rather than reading the omission as a
            # removal, which would strip them silently or 403 spuriously.
            viewable_ids = {
                str(pk)
                for pk in RoleAssignment.get_viewable_object_ids(
                    request.user, UserGroup
                )
            }
            submitted |= {g for g in current if str(g.id) not in viewable_ids}
            attrs["user_groups"] = list(submitted)
        delta = current.symmetric_difference(submitted)
        if not delta:
            return
        perm = self._change_usergroup_perm()
        for group in delta:
            if not RoleAssignment.is_access_allowed(
                user=request.user, perm=perm, folder=group.folder
            ):
                self._deny(
                    "group_membership",
                    {"user_groups": ["missingPermissionToManageUserGroupMembership"]},
                )

    def _enforce_third_party_rules(self, attrs: dict) -> None:
        """A third party holds rights only through the respondent groups of the
        workspaces it answers in. Hence, for everyone, admins included, it can
        be added to third-party respondent groups only (removals stay free, and
        so does re-adding one to repair a lost access).
        Runs after _enforce_group_membership_rights, which folds the memberships
        the requester cannot see back into attrs."""
        # is_third_party is read-only here, so a user created through this
        # serializer is never one
        if not (self.instance and self.instance.is_third_party):
            return
        if "user_groups" in attrs:
            current_ids = (
                set(
                    UserGroup.objects.filter(user=self.instance).values_list(
                        "pk", flat=True
                    )
                )
                if self.instance
                else set()
            )
            if any(
                group.pk not in current_ids
                and not is_third_party_respondent_group(group)
                for group in attrs["user_groups"] or []
            ):
                self._deny(
                    "third_party_groups",
                    {"user_groups": ["thirdPartyUserGroupsLimitedToRespondent"]},
                )

    def _enforce_last_admin_group(self, attrs: dict) -> None:
        """Stripping BI-UG-ADM from the last direct administrator would lock the
        deployment out of administration, so it is blocked for everyone —
        mirroring the delete and deactivation last-admin guards.

        Direct membership only: this edits the DIRECT group list, so the anchor
        it protects is the last *directly*-managed administrator, the one
        SCIM/IdP can never reach and that must always exist. Admins inherited
        via an IdP group are managed by the IdP, not here, so they neither gate
        this check nor count toward it.

        Runs after _enforce_group_membership_rights, which folds memberships
        invisible to the requester back into attrs — those must count as kept,
        not stripped.

        This is the fast fail, running before the lock: it reports a field-level
        error on the common case. It is NOT authoritative — the check is
        check-then-act, so UserViewSet.perform_update re-runs the predicate
        under the admin-group lock, in the same transaction as the write.
        """
        if "user_groups" not in attrs:
            return
        if self.strips_last_admin_group(self.instance, attrs["user_groups"]):
            # Top-level "error" key, not a field-keyed one: same response body
            # this returned from the view, and the same one UserGroupViewSet's
            # remove-members returns for the mirror-image operation.
            self._deny(
                "last_admin_group", {"error": "attemptToRemoveOnlyAdminUserGroup"}
            )

    @staticmethod
    def strips_last_admin_group(instance, submitted_groups) -> bool:
        """Would this membership write leave the deployment with no direct
        administrator? Pure predicate, no raising, so UserViewSet.perform_update
        can re-evaluate it under the BI-UG-ADM lock — the serializer reads it
        before any lock is held, which is only good enough to fail fast."""
        if instance is None:
            return False
        if not UserGroup.objects.filter(user=instance, name="BI-UG-ADM").exists():
            return False
        if User.objects.filter(user_groups__name="BI-UG-ADM").count() > 1:
            return False
        submitted = {str(group.pk) for group in submitted_groups or []}
        return not UserGroup.objects.filter(name="BI-UG-ADM", pk__in=submitted).exists()

    # Lifecycle/auth-surface fields: deactivation (directly, or deferred via
    # expiry_date and the nightly deactivate_expired_users task) and the
    # local-login fallback.
    LIFECYCLE_FIELDS = ("is_active", "keep_local_login", "expiry_date")

    def _enforce_scim_managed_fields(self, attrs: dict) -> None:
        """SCIM is the authoritative write channel for the identity fields of a
        SCIM-managed account: a manual edit is at best drift the next sync
        overwrites, at worst the SSO email re-binding attack. Immutable here for
        everyone, admins included — a legitimate rename arrives through the SCIM
        endpoint itself. `is_active` and `expiry_date` stay admin-only
        break-glass (emergency deactivation must not wait on IdP sync latency);
        `keep_local_login` can never be enabled (a SCIM identity stays SSO-only,
        admin or not) and only an admin can disable a legacy flag. Deleting the
        account (admin-only, see UserViewSet.destroy) remains the escape hatch
        for a decommissioned SCIM integration.
        Local-only fields SCIM has no concept of (user_groups, observation,
        expiry_date, ...) keep their own guards."""
        if self.instance is None or not self.instance.is_scim_managed:
            return
        request = self.context.get("request")
        if request is None:
            return
        if (
            "email" in attrs
            and (attrs["email"] or "").lower() != (self.instance.email or "").lower()
        ):
            self._deny("scim_identity", {"email": ["fieldManagedByScim"]})
        for field in ("first_name", "last_name"):
            if field in attrs and (attrs[field] or "") != (
                getattr(self.instance, field) or ""
            ):
                self._deny("scim_identity", {field: ["fieldManagedByScim"]})
        if attrs.get("keep_local_login") and not self.instance.keep_local_login:
            # A SCIM-owned identity stays SSO-only: no password fallback may be
            # opened on it, not even by an admin — deletion (admin-only, see
            # UserViewSet.destroy) is the decommission escape. Disabling a
            # legacy flag stays admin-only via the lifecycle loop below.
            self._deny(
                "scim_local_login",
                {"keep_local_login": ["scimAccountCannotEnableLocalLogin"]},
            )
        for field in self.LIFECYCLE_FIELDS:
            if (
                field in attrs
                and attrs[field] != getattr(self.instance, field)
                and not request.user.is_admin()
            ):
                self._deny("scim_lifecycle", {field: ["scimAccountFieldRequiresAdmin"]})

    def _require_group_rights_over_instance(
        self, request_user, field_name: str, error_key: str
    ) -> None:
        """Require change_usergroup on the folder of every group the target
        holds, directly, through a team or through an IdP group. DB queries,
        not the visibility-filtered prefetch: memberships the requester cannot
        see must still make the target privileged."""
        groups = {
            *UserGroup.objects.filter(user=self.instance).select_related("folder"),
            *Team.inherited_user_groups(self.instance).select_related("folder"),
            # Whether or not IdP groups give their roles today: turning that on
            # later must not hand them to an account re-bound in the meantime.
            *UserGroup.objects.filter(idp_groups__users=self.instance).select_related(
                "folder"
            ),
        }
        if not groups:
            return
        perm = self._change_usergroup_perm()
        for group in groups:
            if not RoleAssignment.is_access_allowed(
                user=request_user, perm=perm, folder=group.folder
            ):
                self._deny("group_rights_over_target", {field_name: [error_key]})

    def _enforce_last_active_admin(self, attrs: dict) -> None:
        """Deactivating — or scheduling expiry for — the last active
        directly-managed administrator would lock the deployment out of
        administration, so it is blocked for everyone, mirroring the
        delete/group-removal last-admin guards. Reactivating and clearing an
        expiry stay allowed. deactivate_expired_users carries the same backstop
        for expiries that predate this guard.

        Fast fail only, like _enforce_last_admin_group: the authoritative
        re-check runs under the admin-group lock in
        UserViewSet.perform_update."""
        offending = self.deactivates_last_active_admin(self.instance, attrs)
        if not offending:
            return
        self._deny(
            "last_active_admin",
            {
                field: ["attemptToDeactivateOnlyAdminAccountError"]
                for field in offending
            },
        )

    @staticmethod
    def deactivates_last_active_admin(instance, attrs: dict) -> set:
        """Fields in *attrs* whose write would leave no active direct
        administrator. Pure predicate, mirroring strips_last_admin_group, so the
        view can re-evaluate it under the lock."""
        if instance is None:
            return set()
        offending = set()
        if attrs.get("is_active") is False and instance.is_active:
            offending.add("is_active")
        if (
            "expiry_date" in attrs
            and attrs["expiry_date"] is not None
            and attrs["expiry_date"] != instance.expiry_date
        ):
            offending.add("expiry_date")
        if not offending:
            return set()
        if not UserGroup.objects.filter(user=instance, name="BI-UG-ADM").exists():
            return set()
        if (
            User.objects.filter(user_groups__name="BI-UG-ADM", is_active=True)
            .exclude(pk=instance.pk)
            .exists()
        ):
            return set()
        return offending

    def _enforce_lifecycle_field_rights(self, attrs: dict) -> None:
        """Deactivating an administrator — directly, or deferred via
        expiry_date and the nightly deactivate_expired_users task — or toggling
        their local-login fallback could lock the deployment out of
        administration, so on an admin account these fields require
        change_usergroup on the root folder: the same right that guards admin
        group membership. Non-admin accounts stay freely manageable by user
        managers (routine onboarding/offboarding), deliberately: deactivation
        is a recoverable denial of service, unlike the email re-binding, which
        is a takeover and therefore stays gated on all the target's groups."""
        if self.instance is None:
            return
        changed = {
            field
            for field in self.LIFECYCLE_FIELDS
            if field in attrs and attrs[field] != getattr(self.instance, field)
        }
        if not changed:
            return
        request = self.context.get("request")
        if request is None:
            return
        if not self.instance.is_admin():
            return
        if RoleAssignment.is_access_allowed(
            user=request.user,
            perm=self._change_usergroup_perm(),
            folder=Folder.get_root_folder(),
        ):
            return
        self._deny(
            "admin_lifecycle",
            {
                field: ["adminAccountLifecycleChangeRequiresAdminRights"]
                for field in changed
            },
        )

    @staticmethod
    def _is_sso_only(user) -> bool:
        """No local password path exists for this account, so the IdP assertion
        is the whole identity binding and its email is the only thing tying the
        two together.

        Deliberately not `not user.is_local`: that property also folds in
        `is_active`, so it reads False for a merely *deactivated* plain local
        account — which would make a routine offboarded user's email
        admin-only for no security reason.
        """
        if user.keep_local_login:
            return False
        from global_settings.models import GlobalSettings

        sso_settings = (
            GlobalSettings.objects.filter(name=GlobalSettings.Names.SSO)
            .values_list("value", flat=True)
            .first()
        ) or {}
        return bool(sso_settings.get("is_enabled")) and bool(
            sso_settings.get("force_sso")
        )

    def _enforce_email_change_rights(self, attrs: dict) -> None:
        """The SSO adapter maps logins to accounts by email, so rewriting a
        user's email re-binds their identity: with SSO it hands the account to
        whoever the IdP asserts the new address for, IdP MFA notwithstanding.
        Hence, beyond change_user:
        - a SCIM-managed account is fully immutable on email (see
          _enforce_scim_managed_fields, which runs first);
        - a JIT-provisioned or SSO-only account is admin-only: its authoritative
          email lives in the IdP, but no sync channel exists to repair drift, so
          an admin must be able to (e.g. an IdP-side rename would otherwise
          orphan the account and JIT-provision a duplicate);
        - a user already holding groups, directly, through a team or through
          an IdP group, requires the same change_usergroup rights as giving
          those groups would.
        """
        if self.instance is None or "email" not in attrs:
            return
        new_email = attrs["email"] or ""
        if new_email.lower() == (self.instance.email or "").lower():
            return
        request = self.context.get("request")
        if request is None:
            return
        idp_bound = (
            self.instance.is_scim_managed
            or self.instance.is_jit_provisioned
            or self._is_sso_only(self.instance)
        )
        if idp_bound and not request.user.is_admin():
            self._deny(
                "idp_bound_email",
                {"email": ["emailChangeOfIdpManagedUserRequiresAdmin"]},
            )
        self._require_group_rights_over_instance(
            request.user, "email", "emailChangeRequiresUserGroupManagementRights"
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._enforce_superuser_immutable()
        self._enforce_third_party_immutable()
        self._enforce_scim_managed_fields(attrs)
        self._enforce_group_membership_rights(attrs)
        self._enforce_third_party_rules(attrs)
        self._enforce_last_admin_group(attrs)
        self._enforce_last_active_admin(attrs)
        self._enforce_lifecycle_field_rights(attrs)
        self._enforce_email_change_rights(attrs)
        self._enforce_connect_apps_rights(attrs)
        self._enforce_pat_rights(attrs)
        return attrs

    def _enforce_pat_rights(self, attrs: dict) -> None:
        request = self.context.get("request")
        is_admin = request is None or request.user.is_admin()
        if "can_use_pat" not in attrs:
            # left out on create: UserManager applies the organisation default
            return
        # On create, the form starts from the organisation default: sending it
        # back is not a decision, departing from it is.
        current = self.instance.can_use_pat if self.instance else default_can_use_pat()
        if attrs["can_use_pat"] != current and not is_admin:
            self._deny("use_pat", {"can_use_pat": ["usePatRequiresAdmin"]})

    def _enforce_connect_apps_rights(self, attrs: dict) -> None:
        """Who may connect AI apps is an admin decision, like who keeps a local
        login when SSO is forced."""
        if "can_connect_apps" not in attrs:
            return
        current = self.instance.can_connect_apps if self.instance else False
        request = self.context.get("request")
        if (
            attrs["can_connect_apps"] != current
            and request is not None
            and not request.user.is_admin()
        ):
            self._deny(
                "connect_apps",
                {"can_connect_apps": ["connectAppsRequiresAdmin"]},
            )

    def to_representation(self, instance):
        # write_only so DRF never looks for a `language` attribute; the edit form
        # still reads its initial value from here.
        data = super().to_representation(instance)
        data["language"] = instance.get_preferences().get("lang")
        # Read-only provenance for the edit form: says which fields the SCIM
        # and admin-account guards will refuse before the user hits a 403.
        data["is_scim_managed"] = instance.is_scim_managed
        data["is_jit_provisioned"] = instance.is_jit_provisioned
        return self.hide_full_view_fields(instance, data)

    def create(self, validated_data):
        send_mail = mailer.mailing_enabled()
        if not RoleAssignment.is_access_allowed(
            user=self.context["request"].user,
            perm=Permission.objects.get(
                codename="add_user",
                content_type__app_label=User._meta.app_label,
                content_type__model=User._meta.model_name,
            ),
            folder=Folder.get_root_folder(),
        ):
            raise PermissionDenied(
                {"error": ["You do not have permission to create users"]}
            )
        try:
            user = User.objects.create_user(**validated_data)
        except Exception as e:
            logger.error(e)
            if (
                User.objects.filter(email=validated_data["email"]).exists()
                and send_mail
            ):
                logger.warning("mailing failed")
                raise serializers.ValidationError(
                    {
                        "warning": [
                            "User created successfully but an error occurred while sending the email"
                        ]
                    }
                )
            else:
                raise serializers.ValidationError(
                    {"error": ["An error occurred while creating the user"]}
                )
        return user

    def update(self, instance: User, validated_data: Any) -> User:
        language = validated_data.pop("language", None)

        user_groups_data = validated_data.get("user_groups")
        if user_groups_data is not None:
            # UserGroup.objects, not instance.user_groups.all(): the latter is the
            # viewset's visibility-filtered prefetch, which would under-report the
            # previous memberships in this audit line.
            initial_groups = set(UserGroup.objects.filter(user=instance))
            new_groups = set(group for group in user_groups_data)

            if initial_groups != new_groups:
                logger.info(
                    "user groups updated",
                    user=instance,
                    initial_user_groups=initial_groups,
                    new_user_groups=new_groups,
                )
                # instance.user_groups.set(user_groups_data)
        updated_instance = super().update(instance, validated_data)

        # After, not before: the change permission is enforced inside super().update(),
        # so writing preferences first would let an unauthorized request through.
        if language:
            preferences = updated_instance.get_preferences()
            preferences["lang"] = language
            updated_instance.preferences = preferences
            updated_instance.save(update_fields=["preferences"])

        return updated_instance


def build_autocomplete_serializer(model_cls, extra_fields=()):
    """Build a lightweight serializer for autocomplete/entity pickers: ``id`` plus
    the given fields, and always a display ``str``. Also carries the common
    label ingredients — ``ref_id``/``name`` (or ``description`` for models
    without a name) and a nested ``folder`` — when the model defines them, so
    lazily searched options render with the same composed labels as eagerly
    fetched ones. Enables server-side search so pickers scale to large
    datasets without loading every row client-side. Used by
    core.views.AutocompleteMixin."""

    def _has_field(name: str) -> bool:
        try:
            model_cls._meta.get_field(name)
            return True
        except FieldDoesNotExist:
            return False

    # urn: library objects are referenced by it where an id is not portable.
    label_fields = [
        f for f in ("ref_id", "name", "urn") if f not in extra_fields and _has_field(f)
    ]
    if (
        "name" not in label_fields
        and "description" not in extra_fields
        and _has_field("description")
    ):
        label_fields.append("description")
    has_folder = "folder" not in extra_fields and _has_field("folder")
    # Hierarchy breadcrumb used by pickers to disambiguate same-named rows.
    has_path = "path" not in extra_fields and hasattr(model_cls, "get_folder_full_path")

    class _AutocompleteSerializer(BaseModelSerializer):
        # Library objects label in the user's language, as their list serializers do.
        if "name" in label_fields and hasattr(model_cls, "get_name_translated"):
            name = serializers.CharField(source="get_name_translated", read_only=True)
        if has_folder:
            folder = FieldsRelatedField()
        if has_path:
            path = PathField(source="get_folder_full_path", read_only=True)

        class Meta:
            model = model_cls
            fields = [
                "id",
                *label_fields,
                *(["folder"] if has_folder else []),
                *(["path"] if has_path else []),
                *extra_fields,
            ]

        def to_representation(self, instance):
            data = super().to_representation(instance)
            data["str"] = str(instance)
            return data

    return _AutocompleteSerializer


class UserGroupReadSerializer(BaseModelSerializer):
    path = PathField(source="get_folder_full_path", read_only=True)
    name = serializers.CharField(source="__str__")
    folder = FieldsRelatedField()
    # Counted by UserGroupViewSet among what the requester may see. Null where
    # the group was not read through it.
    user_count = serializers.SerializerMethodField()
    team_count = serializers.SerializerMethodField()
    idp_group_count = serializers.SerializerMethodField()

    class Meta:
        model = UserGroup
        fields = "__all__"

    def get_user_count(self, obj) -> int | None:
        return getattr(obj, "user_count", None)

    def get_team_count(self, obj) -> int | None:
        return getattr(obj, "team_count", None)

    def get_idp_group_count(self, obj) -> int | None:
        return getattr(obj, "idp_group_count", None)


class UserGroupAutocompleteSerializer(build_autocomplete_serializer(UserGroup)):
    # Lazy pickers label options with `name`: serve the translated one, as the
    # list does, not the code a built-in group stores (BI-UG-ANA).
    name = serializers.CharField(source="__str__")


class UserGroupWriteSerializer(BaseModelSerializer):
    class Meta:
        model = UserGroup
        fields = "__all__"


class IdPGroupReadSerializer(BaseModelSerializer):
    user_groups = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()

    class Meta:
        model = IdPGroup
        fields = "__all__"


class IdPGroupWriteSerializer(BaseModelSerializer):
    class Meta:
        model = IdPGroup
        fields = "__all__"
        read_only_fields = ["source"]


class PermissionReadSerializer(BaseModelSerializer):
    content_type = FieldsRelatedField(fields=["id", "app_label", "model"])
    normalized_model = serializers.SerializerMethodField()
    normalized_codename = serializers.SerializerMethodField()
    action_label = serializers.SerializerMethodField()

    class Meta:
        model = Permission
        fields = "__all__"

    def get_normalized_model(self, obj):
        model_class = obj.content_type.model_class()
        return (
            model_class.__name__ if model_class else obj.content_type.model.capitalize()
        )

    def get_normalized_codename(self, obj):
        prefix, _, suffix = obj.codename.partition("_")
        if suffix == obj.content_type.model:
            return f"{prefix}{self.get_normalized_model(obj)}"
        # Custom permissions (e.g. view_compliance_assessment_full) keep their own key
        return prefix + "".join(part.capitalize() for part in suffix.split("_"))

    def get_action_label(self, obj):
        """i18n key naming the permission within its model group."""
        prefix, _, suffix = obj.codename.partition("_")
        if suffix == obj.content_type.model:
            return f"permission{prefix.capitalize()}"
        return self.get_normalized_codename(obj)


class PermissionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Permission
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.read_only = True


class RoleAssignmentReadSerializer(BaseModelSerializer):
    user = FieldsRelatedField()
    user_group = FieldsRelatedField()
    role = FieldsRelatedField()
    perimeter_folders = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()

    class Meta:
        model = RoleAssignment
        fields = "__all__"


class RoleAssignmentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = RoleAssignment
        fields = "__all__"


class FolderWriteSerializer(BaseModelSerializer):
    class Meta:
        read_only_fields = ["content_type"]
        model = Folder
        exclude = [
            "builtin",
            "descendants",
            # The default role is not configurable through this serializer: the
            # root folder carries the baseline reader role, pinned by startup(),
            # and no other folder gets one. A subclass may reopen the field
            # (and inherits the validator below).
            "default_role",
        ]

    def validate_default_role(self, default_role):
        if default_role is None:
            return default_role

        # The default role's audience is coarse (everyone working below), so only
        # read capability may ever be ambient — write capability reaches people
        # through explicit group placement, never through a default role.
        if default_role.permissions.exclude(codename__startswith="view_").exists():
            raise serializers.ValidationError(
                "defaultRoleMustContainOnlyViewPermissions"
            )

        # Enclaves are visitor spaces and receive explicit grants only; a member
        # audience there would contradict their purpose.
        if (
            self.instance is not None
            and self.instance.content_type == Folder.ContentType.ENCLAVE
        ):
            raise serializers.ValidationError("enclaveFolderCannotHaveDefaultRole")

        return default_role

    def update(self, instance, validated_data):
        if (
            instance.content_type == Folder.ContentType.ROOT
            and "create_iam_groups" in validated_data
            and validated_data["create_iam_groups"] != instance.create_iam_groups
        ):
            raise serializers.ValidationError(
                {"create_iam_groups": "globalFolderMustKeepIamGroupsEnabled"}
            )

        create_flag_changed = (
            instance.content_type == Folder.ContentType.DOMAIN
            and "create_iam_groups" in validated_data
            and validated_data["create_iam_groups"] != instance.create_iam_groups
        )
        if create_flag_changed:
            new_value = validated_data["create_iam_groups"]
            if new_value:
                with transaction.atomic():
                    updated_instance = super().update(instance, validated_data)
                    Folder.create_default_ug_and_ra(updated_instance)
                return updated_instance

            auto_groups = UserGroup.objects.filter(folder=instance, builtin=True)
            with transaction.atomic():
                # The tree first, as the cleanup and a domain deletion take it
                # (saving the domain below takes it too): one order rules out a
                # deadlock. Then the groups, locked before they are tested: see
                # UserGroup.lock_before_removal.
                Folder._lock_folder_tree()
                UserGroup.lock_before_removal(auto_groups)
                # In use: someone is in one, or a portal, a quick form or the SSO
                # settings are configured with one.
                if auto_groups.filter(UserGroup.uses()).exists():
                    raise serializers.ValidationError(
                        {"create_iam_groups": "cannotDisableIamGroupsAssignedUsers"}
                    )
                updated_instance = super().update(instance, validated_data)
                RoleAssignment.objects.filter(user_group__in=auto_groups).delete()
                auto_groups.delete()
            return updated_instance

        return super().update(instance, validated_data)

    def validate_name(self, value):
        """
        Check that the folder name does not contain the character "/"
        """
        if "/" in value:
            raise serializers.ValidationError(
                "The name cannot contain '/' for a Folder."
            )
        return value

    def _resolve_parent_folder(self, value):
        """Normalise and authorise a target parent, independent of edition policy.

        Kept out of `validate_parent_folder` so that editions which allow nesting can
        override the policy without losing these rules, and so permission is resolved
        before any policy — a 403 must beat "this needs PRO".
        """
        if not value:
            root = Folder.get_root_folder()
            # Detaching to the root is still an add there. Create is left to `create()`;
            # without this, `parent_folder: null` was the one target needing no rights.
            if self.instance is not None and str(self.instance.parent_folder_id) != str(
                root.id
            ):
                self._check_object_perm(self.instance, "add", folder=root)
            return root
        if self.instance is None:
            # The base class checks this only in `create()`, after field validation —
            # too late for a policy that rejects during `is_valid()`.
            self._check_object_perm(None, "add", folder=value)
        elif self.instance.parent_folder_id and str(value.id) != str(
            self.instance.parent_folder_id
        ):
            self._check_object_perm(self.instance, "add", folder=value)
        else:
            return value  # unchanged
        # Enclaves are third-party spaces: what sits below is shared with them.
        if value.content_type == Folder.ContentType.ENCLAVE:
            raise serializers.ValidationError("domainCannotBeInEnclave")
        return value

    def validate_parent_folder(self, value):
        """Community domains sit directly under the root; nesting is a PRO capability.

        Only *changing* the nesting is gated: an already-nested folder stays editable,
        so downgrading from PRO never strands existing data.
        """
        parent_folder = self._resolve_parent_folder(value)
        if parent_folder == Folder.get_root_folder():
            return parent_folder
        if self.instance is not None and parent_folder == self.instance.parent_folder:
            return parent_folder
        raise serializers.ValidationError("subDomainsRequirePro")


class FolderReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    parent_folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    default_role = FieldsRelatedField()

    content_type = serializers.CharField(source="get_content_type_display")

    class Meta:
        model = Folder
        exclude = ["descendants"]


class FolderImportExportSerializer(BaseModelSerializer):
    parent_folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Folder
        fields = [
            "parent_folder",
            "ref_id",
            "name",
            "description",
            "content_type",
            "create_iam_groups",
            "created_at",
            "updated_at",
        ]


class RoleReadSerializer(BaseModelSerializer):
    name = serializers.CharField(source="__str__")
    permissions = serializers.SerializerMethodField()
    folder = FieldsRelatedField()

    class Meta:
        model = Role
        fields = "__all__"

    def get_permissions(self, obj):
        return [{"str": perm.codename} for perm in obj.permissions.all()]


class RoleWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Role
        fields = "__all__"

    def validate_name(self, name):
        # "BI-" marks what is builtin. A role's group on a domain is named after
        # the role: named as a builtin group, it would be taken for that group
        # wherever one is looked up by name. A role that already carries such a
        # name can still be edited.
        if name.startswith("BI-") and (
            self.instance is None or self.instance.name != name
        ):
            raise serializers.ValidationError("roleNameReserved")
        return name

    def validate_permissions(self, permissions):
        # A role already in use as some folder's default role must stay view-only;
        # otherwise editing the role would silently hand write capability to every
        # member audience that references it.
        if (
            self.instance is not None
            and self.instance.default_role_folders.exists()
            and not all(
                permission.codename.startswith("view_") for permission in permissions
            )
        ):
            raise serializers.ValidationError("roleUsedAsDefaultRoleMustStayViewOnly")
        return permissions


# Compliance Assessment


class FrameworkOptionsSerializer(serializers.ModelSerializer):
    """Just enough to render a framework in a picker: the full read serializer
    carries the visibility maps, implementation groups and reference controls."""

    name = serializers.CharField(source="get_name_translated")

    class Meta:
        model = Framework
        fields = ["id", "ref_id", "name"]


class FrameworkReadSerializer(ReferentialSerializer):
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id", "urn"])
    reference_controls = FieldsRelatedField(many=True)
    is_dynamic = serializers.BooleanField(read_only=True)
    has_required_evidence = serializers.BooleanField(read_only=True)
    has_update = serializers.BooleanField(read_only=True)
    has_compliance_assessments = serializers.SerializerMethodField()
    is_scale_bound = serializers.SerializerMethodField()
    scores_definition = serializers.SerializerMethodField()
    # The complete per-role visibility map a new CA created from this framework
    # would inherit: DEFAULT_VISIBILITY ⊕ framework.field_visibility. The
    # CA-creation form's editor reads this so its pills always reflect what
    # the backend will actually save.
    effective_field_visibility = serializers.SerializerMethodField()
    # Same map for an audit addressed to a third party: the entity-assessment form
    # reads this so its pills match what that path will save.
    third_party_field_visibility = serializers.SerializerMethodField()

    implementation_groups_definition = serializers.SerializerMethodField()
    default_scoring = serializers.DictField(read_only=True)

    def get_implementation_groups_definition(self, obj):
        return obj.get_implementation_groups_definition_translated()

    def get_has_compliance_assessments(self, obj):
        flag = getattr(obj, "has_compliance_assessments_flag", None)
        if flag is not None:
            return flag
        return obj.complianceassessment_set.exists()

    def get_is_scale_bound(self, obj):
        flag = getattr(obj, "scale_bound_flag", None)
        if flag is not None:
            return flag
        return obj.is_scale_bound

    def get_scores_definition(self, obj):
        sd = obj.scores_definition
        if isinstance(sd, dict) and "scale" in sd:
            return sd["scale"]
        return sd

    def get_effective_field_visibility(self, obj):
        from core.utils import build_initial_field_visibility

        return build_initial_field_visibility(obj)

    def get_third_party_field_visibility(self, obj):
        from core.utils import build_third_party_field_visibility

        return build_third_party_field_visibility(obj)

    class Meta:
        model = Framework
        exclude = ["translations"]


class FrameworkWriteSerializer(FrameworkReadSerializer):
    # Override ReferentialSerializer's source-mapped fields so DRF writes
    # to the actual model columns instead of the read-only translation properties.
    name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    description = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    annotation = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    # reference_controls is a read-only property on Framework, not a writable DB field.
    reference_controls = serializers.ListField(required=False, read_only=True)
    implementation_groups_definition = serializers.JSONField(
        required=False, allow_null=True
    )
    score_calculation_method = serializers.ChoiceField(
        choices=ComplianceAssessment.CalculationMethod.choices, required=False
    )

    SCORING_DEFAULT_FIELDS = (
        "min_score",
        "max_score",
        "anchor_na_to_target",
        "target_score",
        "implementation_groups_definition",
    )

    def validate_field_visibility(self, value):
        from core.utils import validate_field_visibility

        return validate_field_visibility(value)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if any(field in attrs for field in self.SCORING_DEFAULT_FIELDS):
            current = {
                field: attrs.get(
                    field,
                    getattr(self.instance, field, None)
                    if self.instance
                    else Framework._meta.get_field(field).get_default(),
                )
                for field in self.SCORING_DEFAULT_FIELDS
            }
            if problem := Framework.scoring_defaults_problem(**current):
                error_key, _detail = problem
                raise serializers.ValidationError({"target_score": error_key})
        return attrs

    def create(self, validated_data):
        # Strip any non-model fields that leak through from the read serializer
        validated_data.pop("reference_controls", None)
        return super().create(validated_data)


class FrameworkImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    class Meta:
        model = Framework
        fields = [
            "urn",
            "ref_id",
            "name",
            "library",
            "min_score",
            "max_score",
            "implementation_groups_definition",
            "outcomes_definition",
            "provider",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "created_at",
            "updated_at",
        ]


class RequirementNodeReadSerializer(ReferentialSerializer):
    reference_controls = FieldsRelatedField(many=True)
    threats = FieldsRelatedField(many=True)
    display_short = serializers.CharField()
    display_long = serializers.CharField()
    questions = serializers.SerializerMethodField()
    typical_evidence = serializers.CharField(
        source="get_typical_evidence_translated", allow_blank=True, allow_null=True
    )

    def get_questions(self, obj):
        """Reconstruct the old JSON format from Question/QuestionChoice models
        for backward compatibility with the frontend."""
        return obj.get_questions_translated

    class Meta:
        model = RequirementNode
        exclude = ["translations"]


class RequirementNodeWriteSerializer(BaseModelSerializer):
    def update(self, instance, validated_data):
        # Skip the URN-based "imported objects" guard from BaseModelSerializer
        # because requirement nodes on draft frameworks should be editable.
        self._check_object_perm(instance, "change")
        try:
            with transaction.atomic():
                m2m_field_names = {f.name for f in instance._meta.many_to_many}
                m2m_values = {
                    attr: validated_data.pop(attr)
                    for attr in list(validated_data.keys())
                    if attr in m2m_field_names
                }
                for attr, value in validated_data.items():
                    setattr(instance, attr, value)
                # Only the cross-field override constraints: full_clean() would
                # also re-run clean_fields() over untouched nullable columns and
                # reject them as blank. DRF already validated what was sent.
                instance.clean()
                instance.save()
                for attr, value in m2m_values.items():
                    getattr(instance, attr).set(value)
                return instance
        except DjangoValidationError as e:
            raise serializers.ValidationError(getattr(e, "message_dict", e.messages))
        except Exception:
            logger.error("Failed to update RequirementNode", exc_info=True)
            raise

    class Meta:
        model = RequirementNode
        exclude = ["created_at", "updated_at"]


class EvidenceReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    attachment = serializers.SerializerMethodField()
    size = serializers.CharField(source="get_size")
    folder = FieldsRelatedField()
    applied_controls = FieldsRelatedField(many=True)
    requirement_assessments = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    contracts = FieldsRelatedField(many=True)
    task_templates = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    owner = FieldsRelatedField(many=True)
    status = serializers.CharField(source="get_status_display")
    status_code = serializers.CharField(source="status", read_only=True)
    link = serializers.SerializerMethodField()
    latest_revision = serializers.SerializerMethodField()

    def get_latest_revision(self, obj):
        rev = obj.last_revision
        if rev is None:
            return None
        return {
            "id": rev.id,
            "version": rev.version,
            "review_status": rev.review_status,
            "created_at": rev.created_at,
            "uploaded_by": str(rev.uploaded_by)
            if not self._is_third_party() and rev.uploaded_by
            else None,
        }

    def _is_third_party(self):
        request = self.context.get("request")
        return getattr(getattr(request, "user", None), "is_third_party", False)

    def get_attachment(self, obj):
        last_revision = obj.last_revision
        if last_revision and last_revision.attachment:
            return last_revision.filename()
        return None

    def get_link(self, obj):
        last_revision = obj.last_revision
        return last_revision.link if last_revision else None

    class Meta:
        model = Evidence
        fields = "__all__"


class EvidenceWriteSerializer(
    CollectionMembershipMixin, AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {"owner": "object_assignment"}

    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True, queryset=AppliedControl.objects.all(), required=False
    )
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )
    findings_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=FindingsAssessment.objects.all(), required=False
    )
    security_exceptions = serializers.PrimaryKeyRelatedField(
        many=True, queryset=SecurityException.objects.all(), required=False
    )
    timeline_entries = serializers.PrimaryKeyRelatedField(
        many=True, queryset=TimelineEntry.objects.all(), required=False
    )
    contracts = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Contract.objects.all(), required=False
    )
    # Reverse M2M (declared on TaskTemplate): DRF does not pick it up from Meta.
    task_templates = serializers.PrimaryKeyRelatedField(
        many=True, queryset=TaskTemplate.objects.all(), required=False
    )
    vulnerabilities = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Vulnerability.objects.all(), required=False
    )
    owner = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Actor.objects.all(), required=False
    )
    attachment = serializers.FileField(required=False)
    link = serializers.URLField(required=False)
    observation = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )

    # A respondent deposits evidence but must not adjudicate it: the status
    # (in_review / approved / rejected / …) is an auditor-side decision.
    RESPONDENT_PROTECTED_FIELDS = {"status"}

    class Meta:
        model = Evidence
        fields = "__all__"

    def create(self, validated_data):
        attachment = validated_data.pop("attachment", None)
        link = validated_data.pop("link", None)
        observation = validated_data.pop("observation", None)
        task_templates = validated_data.pop("task_templates", [])

        evidence = super().create(validated_data)

        if task_templates:
            evidence.task_templates.set(task_templates)

        # A revision stands for a deposited artifact. Opening an empty one just to
        # have a row makes an evidence that holds nothing look like it holds
        # something; a definition with no content stays revision-less until one
        # is filed against it.
        if attachment or link or observation:
            request = self.context.get("request")
            EvidenceRevision.objects.get_or_create(
                evidence=evidence,
                defaults={
                    "link": link,
                    "attachment": attachment,
                    "observation": observation,
                    "uploaded_by": getattr(request, "user", None),
                },
            )

        return evidence

    def update(self, instance, validated_data):
        # Track old folder before update
        old_folder_id = instance.folder_id
        old_status = instance.status
        task_templates = validated_data.pop("task_templates", None)

        # Handle properly owner field cleaning
        with transaction.atomic():
            instance = super().update(instance, validated_data)

            if task_templates is not None:
                instance.task_templates.set(task_templates)

            # Update all EvidenceRevisions' folder if the Evidence's folder changed
            if old_folder_id != instance.folder_id:
                EvidenceRevision.objects.filter(evidence=instance).update(
                    folder=instance.folder
                )

            if instance.status != old_status and instance.status in (
                Evidence.Status.APPROVED,
                Evidence.Status.REJECTED,
            ):
                # The status select is a review too: record it on the file it judged.
                revision = instance.last_revision
                request = self.context.get("request")
                if revision is not None and request is not None:
                    try:
                        revision.record_review(request.user, instance.status)
                    except DjangoValidationError as e:
                        raise serializers.ValidationError(e.message_dict)
                self._send_review_notification(instance)
            elif instance.status != old_status:
                # Leaving approved/rejected undoes the decision, so the file is queued again.
                revision = instance.last_revision
                if (
                    revision is not None
                    and revision.review_status != EvidenceRevision.ReviewStatus.PENDING
                ):
                    revision.clear_review()

        return instance

    def _send_review_notification(self, evidence):
        """Queue, after commit, the approved/rejected notice to the owners."""
        try:
            from .tasks import send_evidence_reviewed_notification

            user = getattr(self.context.get("request"), "user", None)
            actor_name = (
                (f"{user.first_name} {user.last_name}".strip() or user.email)
                if user and user.is_authenticated
                else "System"
            )
            evidence_id, decision = evidence.id, str(evidence.status)
            transaction.on_commit(
                lambda: send_evidence_reviewed_notification(
                    evidence_id, decision, actor_name
                ),
                robust=True,
            )
        except Exception as e:
            logger.error("Failed to queue evidence review notification", error=e)

    def to_representation(self, instance):
        """Include link and attachment from the latest revision in the response"""
        data = super().to_representation(instance)

        # Add revision fields to the response
        latest_revision = instance.last_revision
        if latest_revision:
            data["link"] = latest_revision.link
            data["attachment"] = (
                latest_revision.filename() if latest_revision.attachment else None
            )
        else:
            data["link"] = None
            data["attachment"] = None

        return data


class EvidenceImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Evidence
        fields = [
            "folder",
            "ref_id",
            "name",
            "description",
            "created_at",
            "updated_at",
            "status",
            "expiry_date",
        ]


class EvidenceRevisionReadSerializer(BaseModelSerializer):
    attachment = serializers.CharField(source="filename")
    size = serializers.CharField(source="get_size")
    evidence = FieldsRelatedField()
    folder = FieldsRelatedField()
    str = serializers.CharField(source="__str__")
    task_node = FieldsRelatedField()
    uploaded_by = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    reviewed_by = FieldsRelatedField(["id", "email", "first_name", "last_name"])

    class Meta:
        model = EvidenceRevision
        fields = "__all__"

    # Review deliberation is internal: third parties see the outcome, not who or why.
    THIRD_PARTY_HIDDEN = ("uploaded_by", "reviewed_by", "review_comment")

    def to_representation(self, instance):
        return hide_review_details(self, super().to_representation(instance))


def hide_review_details(serializer, data):
    request = serializer.context.get("request")
    if getattr(getattr(request, "user", None), "is_third_party", False):
        for field in EvidenceRevisionReadSerializer.THIRD_PARTY_HIDDEN:
            if field in data:
                data[field] = None
    return data


class EvidenceRevisionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = EvidenceRevision
        fields = "__all__"
        read_only_fields = [
            "version",
            "uploaded_by",
            "review_status",
            "reviewed_by",
            "reviewed_at",
            "review_comment",
        ]

    def to_representation(self, instance):
        return hide_review_details(self, super().to_representation(instance))

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # The submitted folder is decorative: EvidenceRevision.save() replaces it
        # with the evidence's own. Authorizing the submitted one therefore checks a
        # folder the row never lands in, letting a caller with rights in folder A
        # file a revision against evidence in folder B.
        evidence = attrs.get("evidence") or getattr(self.instance, "evidence", None)
        if evidence is not None:
            self._check_object_perm(attrs, "add", folder=evidence.folder)
            # create() flips the evidence to in_review, which is a write to the
            # parent row and not covered by add_evidencerevision.
            self._check_object_perm(
                attrs, "change", folder=evidence.folder, model=Evidence
            )
        return attrs

    def create(self, validated_data):
        with transaction.atomic():
            evidence = Evidence.objects.select_for_update().get(
                pk=validated_data["evidence"].pk
            )
            max_version = EvidenceRevision.objects.filter(evidence=evidence).aggregate(
                models.Max("version")
            )["version__max"]
            validated_data["version"] = (max_version or 0) + 1
            user = getattr(self.context.get("request"), "user", None)
            if user is not None and user.is_authenticated:
                validated_data["uploaded_by"] = user
            evidence.status = Evidence.Status.IN_REVIEW
            evidence.save()
            return super().create(validated_data)

    def update(self, instance, validated_data):
        # Four-eyes follows the content: whoever swaps the file or link is its uploader now.
        if "attachment" in validated_data or (
            "link" in validated_data and validated_data["link"] != instance.link
        ):
            user = getattr(self.context.get("request"), "user", None)
            if user is not None and user.is_authenticated:
                validated_data["uploaded_by"] = user
        return super().update(instance, validated_data)


class EvidenceRevisionImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidence = HashSlugRelatedField(slug_field="pk", read_only=True)
    attachment = serializers.CharField(allow_blank=True)
    size = serializers.CharField(source="get_size", read_only=True)
    attachment_hash = serializers.CharField(read_only=True)

    class Meta:
        model = EvidenceRevision
        fields = [
            "folder",
            "evidence",
            "observation",
            "version",
            "attachment",
            "original_filename",
            "link",
            "created_at",
            "updated_at",
            "size",
            "attachment_hash",
            "review_status",
            "reviewed_at",
            "review_comment",
        ]


class AttachmentUploadSerializer(serializers.Serializer):
    attachment = serializers.FileField(required=True)

    class Meta:
        model = Evidence
        fields = ["attachment"]


class OrganisationObjectiveReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    issues = FieldsRelatedField(many=True)
    tasks = FieldsRelatedField(many=True)
    metrics = FieldsRelatedField(many=True)
    status = serializers.CharField(source="get_status_display")
    status_code = serializers.CharField(source="status", read_only=True)
    health = serializers.CharField(source="get_health_display")
    assigned_to = FieldsRelatedField(many=True)

    class Meta:
        model = OrganisationObjective
        fields = "__all__"


class OrganisationObjectiveWriteSerializer(
    AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {"assigned_to": "object_assignment"}

    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=AppliedControl.objects.all(),
        required=False,
    )

    class Meta:
        model = OrganisationObjective
        fields = "__all__"

    def create(self, validated_data: Any):
        applied_controls = validated_data.pop("applied_controls", [])
        instance = super().create(validated_data)
        if applied_controls:
            instance.applied_controls.set(applied_controls)
        return instance

    def update(self, instance, validated_data):
        applied_controls = validated_data.pop("applied_controls", None)
        instance = super().update(instance, validated_data)
        if applied_controls is not None:
            instance.applied_controls.set(applied_controls)
        return instance


class OrganisationObjectiveDuplicateSerializer(BaseModelSerializer):
    class Meta:
        model = OrganisationObjective
        fields = ["name", "description", "folder"]


class OrganisationIssueReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    category = serializers.CharField(source="get_category_display")
    origin = serializers.CharField(source="get_origin_display")

    class Meta:
        model = OrganisationIssue
        fields = "__all__"


class OrganisationIssueWriteSerializer(BaseModelSerializer):
    objectives = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=OrganisationObjective.objects.all(),
        required=False,
    )

    class Meta:
        model = OrganisationIssue
        fields = "__all__"

    def validate(self, attrs):
        start_date = attrs.get(
            "start_date",
            getattr(getattr(self, "instance", None), "start_date", None),
        )
        expiration_date = attrs.get(
            "expiration_date",
            getattr(getattr(self, "instance", None), "expiration_date", None),
        )
        if start_date and expiration_date and start_date > expiration_date:
            raise serializers.ValidationError(
                {"expiration_date": "Expiration date must be on or after start date"}
            )
        return super().validate(attrs)

    def create(self, validated_data: Any):
        objectives = validated_data.pop("objectives", [])
        instance = super().create(validated_data)
        if objectives:
            instance.objectives.set(objectives)
        return instance

    def update(self, instance, validated_data):
        objectives = validated_data.pop("objectives", None)
        instance = super().update(instance, validated_data)
        if objectives is not None:
            instance.objectives.set(objectives)
        return instance


class CampaignReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    compliance_assessments = FieldsRelatedField(many=True)
    perimeters = FieldsRelatedField(many=True)
    entities = FieldsRelatedField(many=True)
    frameworks = FieldsRelatedField(many=True)

    class Meta:
        model = Campaign
        fields = "__all__"


class CampaignWriteSerializer(BaseModelSerializer):
    def validate_selected_implementation_groups(self, value):
        """Launch reads `framework` and `value` off each entry with bare subscripts,
        and the field is free-form JSON: a malformed entry would 500 there."""
        if not value:
            return value
        if not isinstance(value, list) or any(
            not isinstance(entry, dict)
            or "framework" not in entry
            or "value" not in entry
            for entry in value
        ):
            raise serializers.ValidationError(
                "Each entry must be an object carrying `framework` and `value`."
            )
        return value

    def validate_perimeters(self, value):
        """An internal campaign creates its audits in the folder of each perimeter,
        and an audit only gets into a third-party workspace through an entity
        assessment."""
        if any(
            perimeter.folder.content_type == Folder.ContentType.ENCLAVE
            for perimeter in value
        ):
            raise serializers.ValidationError("auditCannotEnterThirdPartyWorkspace")
        return value

    class Meta:
        model = Campaign
        fields = "__all__"

    def create(self, validated_data: Any):
        return super().create(validated_data)


def reader_role_from_context(context, audit):
    """Role of the request user on `audit`; "respondent" without a request."""
    from core.utils import get_respondent_scoped_folder_ids

    if "_respondent_folders" not in context:
        request = context.get("request")
        user = getattr(request, "user", None)
        context["_respondent_folders"] = (
            None if user is None else get_respondent_scoped_folder_ids(user)
        )
    folders = context["_respondent_folders"]
    if folders is None or audit.folder_id in folders:
        return "respondent"
    return "auditor"


AUDIT_OUTCOME_FIELDS = ("computed_outcome", "computed_values", "outcome_errors")


def attestation_ready(user, audit) -> bool:
    """A respondent's sent assignments on the audit are all submitted or closed."""
    statuses = set(
        RequirementAssignment.objects.filter(
            compliance_assessment=audit, actor__in=Actor.get_all_for_user(user)
        )
        .exclude(status=RequirementAssignment.Status.DRAFT)
        .values_list("status", flat=True)
    )
    return bool(statuses) and statuses <= {
        RequirementAssignment.Status.SUBMITTED,
        RequirementAssignment.Status.CLOSED,
    }


def redact_requirement_assessment(data, instance, context):
    """Strip the fields the reader may not read, through the visibility cascade
    (CA overrides → DEFAULT_VISIBILITY → EVERYONE_EDIT), so default-hidden keys
    like `score` go even when the CA's field_visibility map is empty."""
    from core.utils import (
        is_applicability_readable,
        is_field_visible_to,
        without_source_fields,
    )

    ca = getattr(instance, "compliance_assessment", None)
    if ca is None:
        return data
    role = context.get("viewer_role") or reader_role_from_context(context, ca)
    for field_name in list(data.keys()):
        if not is_field_visible_to(ca, field_name, role):
            data.pop(field_name, None)
    if not is_applicability_readable(ca, role):
        data.pop("not_applicable", None)
        data.pop("anchored_score", None)
    if isinstance(data.get("requirement"), dict):
        redact_requirements([data["requirement"]], ca, role)
    is_respondent = role == "respondent"
    if is_respondent and not is_field_visible_to(ca, "result", role):
        data.pop("mapping_inference", None)
    if "mapping_inference" in data:
        hidden = []
        if not is_field_visible_to(ca, "annotation", role):
            hidden.append("annotation")
        if is_respondent and not is_field_visible_to(ca, "score", role):
            hidden += ["score", "is_scored"]
        data["mapping_inference"] = without_source_fields(
            data["mapping_inference"], *hidden
        )
    return data


def redact_requirements(requirements, audit, role):
    from core.utils import is_field_visible_to

    if not is_field_visible_to(audit, "annotation", role):
        for requirement in requirements:
            requirement["annotation"] = None
            if requirement.get("questions"):
                requirement["questions"] = {
                    urn: {
                        **question,
                        "annotation": None,
                        "choices": [
                            {**choice, "annotation": None}
                            for choice in question.get("choices", [])
                        ],
                    }
                    for urn, question in requirement["questions"].items()
                }
    return requirements


def drop_outcome_for_respondent(data, context, audit):
    if reader_role_from_context(context, audit) == "respondent":
        for field in AUDIT_OUTCOME_FIELDS:
            data.pop(field, None)
        from core.utils import is_field_visible_to

        if not is_field_visible_to(audit, "audit_observation", "respondent"):
            data.pop("observation", None)
    return data


class ComplianceAssessmentReadSerializer(AssessmentReadSerializer):
    path = PathField(read_only=True)
    perimeter = FieldsRelatedField(["id", "folder"])
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    campaign = FieldsRelatedField()
    # The binder raised from this audit's requirements, so the page can link to it.
    findings_assessments = FieldsRelatedField(many=True)
    framework = FieldsRelatedField(
        [
            "id",
            "urn",
            "min_score",
            "max_score",
            "implementation_groups_definition",
            "outcomes_definition",
            "ref_id",
            "reference_controls",
            "has_update",
        ]
    )
    selected_implementation_groups = serializers.ReadOnlyField(
        source="get_selected_implementation_groups"
    )
    framework_exports = serializers.ReadOnlyField()
    outcome_rules = serializers.ReadOnlyField()
    progress = serializers.SerializerMethodField()
    answers_progress = serializers.SerializerMethodField()
    assets = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    validation_flows = ValidationFlowsField()
    entity_assessments = FieldsRelatedField(many=True, source="entityassessment_set")
    requirement_assignments = FieldsRelatedField(["id", "status"], many=True)

    def get_progress(self, obj):
        # Detail-oriented serializer: delegate to the model's cascade-based
        # counts (scalar aggregate, IG-aware). See
        # RequirementAssessment.progress_assessed_q for the cascade.
        return obj.progress

    def get_answers_progress(self, obj):
        if not obj.has_questions:
            return None
        return obj.answers_progress

    staircases = serializers.SerializerMethodField()

    def get_staircases(self, obj):
        from core.staircase import evaluate_staircases, staircase_rules
        from core.utils import get_respondent_scoped_folder_ids, is_field_visible_to

        view = self.context.get("view")
        request = self.context.get("request")
        if getattr(view, "action", None) != "retrieve" or request is None:
            return []
        # Before the permission lookup, which every other audit would pay for.
        rules = staircase_rules(obj.outcome_rules)
        if not rules:
            return []
        if obj.folder_id in get_respondent_scoped_folder_ids(request.user):
            return []
        if not is_field_visible_to(obj, "result", "auditor"):
            return []
        return evaluate_staircases(obj, rules)[1]

    weakest_links = serializers.SerializerMethodField()

    def get_weakest_links(self, obj):
        from core.utils import get_respondent_scoped_folder_ids, is_field_visible_to
        from core.weakest_link import evaluate_weakest_links, weakest_link_rules

        view = self.context.get("view")
        request = self.context.get("request")
        if getattr(view, "action", None) != "retrieve" or request is None:
            return []
        rules = weakest_link_rules(obj.outcome_rules)
        if not rules:
            return []
        if obj.folder_id in get_respondent_scoped_folder_ids(request.user):
            return []
        if not is_field_visible_to(obj, "result", "auditor"):
            return []
        return evaluate_weakest_links(obj, rules)[1]

    scores_definition = serializers.SerializerMethodField()

    def get_scores_definition(self, obj):
        sd = obj.scores_definition
        if isinstance(sd, dict) and "scale" in sd:
            return sd["scale"]
        return sd

    field_visibility = serializers.SerializerMethodField()

    def get_field_visibility(self, obj):
        """Return field_visibility with defaults applied.

        If the stored map is empty (e.g. audits created before the field was
        populated at creation time), fall back to the code defaults merged with
        the framework template — the same values a newly created CA would get —
        so the frontend always receives a complete map.
        """
        fv = obj.field_visibility
        if fv:
            return fv
        from core.utils import build_initial_field_visibility

        return build_initial_field_visibility(obj.framework)

    # Derived booleans, kept in the API for backwards compatibility. The actual
    # storage is `field_visibility`; clients that want to change these should
    # PATCH `field_visibility` directly.
    scoring_enabled = serializers.BooleanField(read_only=True)
    show_documentation_score = serializers.BooleanField(read_only=True)
    extended_result_enabled = serializers.BooleanField(read_only=True)
    progress_status_enabled = serializers.BooleanField(read_only=True)

    def to_representation(self, instance):
        data = drop_outcome_for_respondent(
            super().to_representation(instance), self.context, instance
        )
        request = self.context.get("request")
        if (
            request is not None
            and reader_role_from_context(self.context, instance) == "respondent"
        ):
            data["attestation_ready"] = attestation_ready(request.user, instance)
        return data

    class Meta:
        model = ComplianceAssessment
        fields = "__all__"


class ComplianceAssessmentListSerializer(BaseModelSerializer):
    """Optimized serializer for list views - only includes fields needed by the table."""

    path = PathField(read_only=True)
    authors = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    framework = FieldsRelatedField()
    perimeter = FieldsRelatedField()
    progress = serializers.SerializerMethodField()
    entity_assessments = FieldsRelatedField(many=True, source="entityassessment_set")

    def get_progress(self, obj):
        # Fast path: page-scoped counts from optimized_data, computed for
        # every audit of the page (per-mode GROUP BY buckets, plus one shared
        # scalar scan for implementation-groups audits) in
        # ComplianceAssessmentViewSet._get_optimized_object_data.
        optimized_data = self.context.get("optimized_data") or {}
        total_map = optimized_data.get("total_requirements")
        if total_map is not None and obj.id in total_map:
            total = total_map[obj.id]
            assessed = optimized_data.get("assessed_requirements", {}).get(obj.id, 0)
            return int((assessed / total) * 100) if total else 0
        # No optimized context (serializer used outside the list action):
        # fall back to the model's cascade counts.
        return obj.progress

    def to_representation(self, instance):
        return drop_outcome_for_respondent(
            super().to_representation(instance), self.context, instance
        )

    class Meta:
        model = ComplianceAssessment
        fields = [
            "id",
            "ref_id",
            "name",
            "description",
            "version",
            "framework",
            "computed_outcome",
            "computed_values",
            "outcome_errors",
            "folder",
            "perimeter",
            "progress",
            "status",
            "is_locked",
            "eta",
            "due_date",
            "created_at",
            "updated_at",
            "path",
            "authors",
            "entity_assessments",
            "filtering_labels",
        ]


class ScoreRescaleConfirmationRequired(APIException):
    status_code = 409
    default_code = "score_rescale_confirmation_required"

    def __init__(self, impact: dict):
        self.impact = impact
        super().__init__()
        # Set after init: APIException would turn every number into a string.
        self.detail = {
            "confirm_rescale": ["scoreScaleConfirmRequired"],
            "rescale_impact": impact,
        }


class ComplianceAssessmentWriteSerializer(
    CollectionMembershipMixin, BaseModelSerializer
):
    confirm_rescale = serializers.BooleanField(
        write_only=True, required=False, default=False
    )
    baseline = serializers.PrimaryKeyRelatedField(
        write_only=True,
        queryset=ComplianceAssessment.objects.all(),
        required=False,
        allow_null=True,
    )
    ebios_rm_studies = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=EbiosRMStudy.objects.all(),
        required=False,
        allow_null=True,
        write_only=True,
    )
    create_applied_controls_from_suggestions = serializers.BooleanField(
        write_only=True, required=False, default=False
    )
    # Copy from baseline but start every requirement back at "to do".
    reset_status = serializers.BooleanField(
        write_only=True, required=False, default=False
    )

    def validate_field_visibility(self, value):
        from core.utils import validate_field_visibility

        return validate_field_visibility(value)

    def _destination_folder(self, attrs) -> Folder | None:
        """The folder this request leaves the audit in. A submitted perimeter wins
        over the folder on update(); a folder left to the root gives way to the
        perimeter, submitted or kept (Assessment.resolve_auto_ref_id_parent)."""
        instance = self.instance
        # An omitted key keeps the stored value; an explicit null clears it.
        perimeter = attrs.get("perimeter", getattr(instance, "perimeter", None))
        folder = attrs.get("folder", getattr(instance, "folder", None))
        if (
            perimeter
            and perimeter.folder
            and (
                (instance is not None and "perimeter" in attrs)
                or folder in (None, Folder.get_root_folder())
            )
        ):
            return perimeter.folder
        return folder

    def validate(self, attrs):
        # In a third-party workspace, an audit is shared with its respondents:
        # it gets there through an entity assessment, which creates or links it.
        # Whatever the route: created there, moved there, or following a perimeter.
        destination = self._destination_folder(attrs)
        if (
            destination is not None
            and destination.content_type == Folder.ContentType.ENCLAVE
            and (self.instance is None or destination.id != self.instance.folder_id)
        ):
            raise serializers.ValidationError(
                {"folder": "auditCannotEnterThirdPartyWorkspace"}
            )
        # Nor does an audit leave it: it is what the third party answers, and
        # everything about it is sent and granted there. Linked or not: one whose
        # entity assessment is gone still has its answers, its assignments and
        # the third party's contacts in the workspace, and moving it would leave
        # them behind, in the third party's reach. Its answers are kept in a
        # domain by cloning it.
        if (
            self.instance is not None
            and destination is not None
            and destination.id != self.instance.folder_id
            and self.instance.folder.content_type == Folder.ContentType.ENCLAVE
        ):
            raise serializers.ValidationError(
                {"folder": "linkedAuditCannotLeaveThirdPartyWorkspace"}
            )

        # Drop implementation groups that don't exist in the framework.
        if "selected_implementation_groups" in attrs or (
            "framework" in attrs and self.instance
        ):
            framework = attrs.get("framework") or getattr(
                self.instance, "framework", None
            )
            defined = {
                ig.get("ref_id")
                for ig in (
                    getattr(framework, "implementation_groups_definition", None) or []
                )
            }
            selected = attrs.get(
                "selected_implementation_groups",
                getattr(self.instance, "selected_implementation_groups", None),
            )
            selected = selected if isinstance(selected, list) else []
            from core.staircase import expand_scope

            attrs["selected_implementation_groups"] = expand_scope(
                getattr(framework, "outcomes_definition", None),
                [g for g in selected if isinstance(g, str) and g in defined],
            )

        if hasattr(self, "instance") and self.instance and self.instance.is_locked:
            # Unlocking may come with other changes in the same save; they still
            # go through the checks below. Otherwise only is_locked may change.
            unlocking = "is_locked" in attrs and attrs["is_locked"] is False
            locked_fields = [field for field in attrs.keys() if field != "is_locked"]
            if not unlocking and locked_fields:
                raise serializers.ValidationError(
                    f"⚠️ Cannot modify the audit attributes when it is locked. Only the 'Locked' field can be modified."
                )

        self._validate_score_scale(attrs, confirm=attrs.pop("confirm_rescale", False))
        self._apply_default_scoring(attrs)

        target = attrs.get(
            "target_score",
            getattr(self.instance, "target_score", None) if self.instance else None,
        )
        anchor = attrs.get(
            "anchor_na_to_target",
            getattr(self.instance, "anchor_na_to_target", False)
            if self.instance
            else False,
        )
        if anchor and target is None:
            raise serializers.ValidationError(
                {
                    "target_score": "A target score is required when anchoring N/A to target is enabled."
                }
            )
        if target is not None:
            min_s, max_s = getattr(self, "_effective_score_range", None) or (
                attrs.get(
                    "min_score",
                    getattr(self.instance, "min_score", None)
                    if self.instance
                    else None,
                ),
                attrs.get(
                    "max_score",
                    getattr(self.instance, "max_score", None)
                    if self.instance
                    else None,
                ),
            )
            if min_s is not None and max_s is not None:
                if not (min_s <= target <= max_s):
                    raise serializers.ValidationError(
                        {"target_score": "targetScoreOutOfRange"}
                    )

        return super().validate(attrs)

    def _apply_default_scoring(self, attrs):
        """New audit: the framework's scoring settings fill the fields the caller
        left out, so the API, presets and imports match the form. A copy of an
        audit on the same framework keeps the caller's settings."""
        framework = attrs.get("framework")
        baseline = attrs.get("baseline")
        if (
            self.instance
            or not framework
            or (baseline and baseline.framework_id == framework.id)
        ):
            return
        defaults = framework.default_scoring_for(
            attrs.get("selected_implementation_groups")
        )
        # The framework's target is on the framework scale: carry it over to the
        # audit's (resolved by _validate_score_scale).
        framework_range = (framework.min_score, framework.max_score)
        audit_range = getattr(self, "_effective_score_range", None)
        if (
            defaults.get("target_score") is not None
            and audit_range
            and tuple(audit_range) != framework_range
        ):
            defaults["target_score"] = rescale_score(
                defaults["target_score"], framework_range, audit_range, integer=False
            )
        for field, value in defaults.items():
            attrs.setdefault(field, value)

    def _validate_score_scale(self, attrs, confirm=False):
        scale_fields = {
            "score_scale_preset",
            "min_score",
            "max_score",
            "scores_definition",
        }
        instance = self.instance
        # Creation always resolves the scale, so the target is checked against
        # the range the audit will actually get.
        if instance and not scale_fields & attrs.keys():
            return
        framework = attrs.get("framework") or getattr(instance, "framework", None)
        baseline = None if instance else attrs.get("baseline")
        if (
            baseline
            and framework
            and baseline.framework_id == framework.id
            and not scale_fields & attrs.keys()
        ):
            # A copy of an audit keeps its scale by default.
            default = {
                "source": "baseline",
                "score_scale_preset": baseline.score_scale_preset,
                "min_score": baseline.min_score,
                "max_score": baseline.max_score,
                "scores_definition": copy.deepcopy(baseline.scores_definition),
            }
        elif framework:
            # No scale sent: the framework's. The organisation scale is only
            # ever proposed by the form, so non-form clients behave as before.
            default = {
                "source": "framework",
                "score_scale_preset": None,
                "min_score": framework.min_score,
                "max_score": framework.max_score,
                "scores_definition": framework.scores_definition,
            }
        else:
            default = None
        default_range = (
            (default["min_score"], default["max_score"]) if default else None
        )

        preset = attrs.get("score_scale_preset")
        min_s = attrs.get(
            "min_score", None if preset else getattr(instance, "min_score", None)
        )
        max_s = attrs.get(
            "max_score", None if preset else getattr(instance, "max_score", None)
        )
        try:
            preset, min_s, max_s = normalize_score_scale(
                preset, min_s, max_s, attrs.get("scores_definition"), default_range
            )
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.message_dict)
        if preset:
            attrs["min_score"], attrs["max_score"] = min_s, max_s

        resolved = (min_s, max_s) if min_s is not None else default_range
        if min_s is None:
            if default and (
                attrs.get("scores_definition") or default["source"] == "baseline"
            ):
                attrs["min_score"], attrs["max_score"] = default_range
                attrs["score_scale_preset"] = default["score_scale_preset"]
                if not attrs.get("scores_definition"):
                    attrs["scores_definition"] = default["scores_definition"]
            else:
                attrs["score_scale_preset"] = None
                attrs["scores_definition"] = None
        elif (
            "score_scale_preset" not in attrs
            and instance
            and instance.score_scale_preset
        ):
            if SCORE_SCALE_PRESETS.get(instance.score_scale_preset) != resolved:
                attrs["score_scale_preset"] = None

        # The form sends bare levels: keep the alternatives stored next to them.
        stored = (
            instance.scores_definition
            if instance
            else (default or {}).get("scores_definition")
        )
        if (
            isinstance(attrs.get("scores_definition"), list)
            and isinstance(stored, dict)
            and stored.get("alternatives")
        ):
            attrs["scores_definition"] = {**stored, "scale": attrs["scores_definition"]}

        current = (
            (instance.min_score, instance.max_score) if instance else default_range
        )
        self._effective_score_range = resolved
        if resolved == current:
            return
        if (
            framework
            and framework.is_scale_bound
            and resolved != (framework.min_score, framework.max_score)
        ):
            raise serializers.ValidationError(
                {"score_scale_preset": "scoreScaleBoundToFramework"}
            )
        if instance and None not in (*current, *resolved):
            self._score_rescale = (current, resolved)
            impact = instance.rescale_impact()
            unchanged = attrs.get("target_score", instance.target_score) == (
                instance.target_score
            )
            if unchanged and instance.target_score is not None:
                attrs["target_score"] = rescale_score(
                    instance.target_score, current, resolved, integer=False
                )
                impact["target"] = [instance.target_score, attrs["target_score"]]
            if not confirm and any(impact.values()):
                raise ScoreRescaleConfirmationRequired(
                    {"from": list(current), "to": list(resolved), **impact}
                )

    def create(self, validated_data: Any):
        validated_data.pop("create_applied_controls_from_suggestions", None)
        validated_data.pop("reset_status", None)
        authors_data = validated_data.get("authors", [])
        reviewers_data = validated_data.get("reviewers", [])

        # Always merge the caller's partial field_visibility with code defaults
        # + framework template so the new CA is stored as a complete snapshot.
        from core.utils import build_initial_field_visibility

        defaults = build_initial_field_visibility(validated_data.get("framework"))
        provided = validated_data.get("field_visibility") or {}
        validated_data["field_visibility"] = {**defaults, **provided}

        assessment = super().create(validated_data)

        # Send notification to newly assigned authors
        if authors_data:
            self._send_assignment_notifications(
                assessment, [user.id for user in authors_data]
            )
        if reviewers_data:
            self._send_reviewer_notifications(
                assessment, [actor.id for actor in reviewers_data]
            )

        # Only apply default implementation groups if none were provided by the user
        if (
            assessment.framework.implementation_groups_definition
            and not assessment.selected_implementation_groups
        ):
            default_implementation_groups = []
            for ig in assessment.framework.implementation_groups_definition:
                if ig.get("default_selected", False):
                    default_implementation_groups += [ig["ref_id"]]
            from core.staircase import expand_scope

            assessment.selected_implementation_groups = expand_scope(
                assessment.framework.outcomes_definition, default_implementation_groups
            )
            assessment.save()

        return assessment

    def update(self, instance, validated_data):
        # Track old authors, folder, and perimeter before update
        old_author_ids = set(instance.authors.values_list("id", flat=True))
        old_reviewer_ids = set(instance.reviewers.values_list("id", flat=True))
        old_folder_id = instance.folder_id

        # Auto-lock when status changes to deprecated
        old_status = instance.status
        new_status = validated_data.get("status", old_status)
        if old_status != "deprecated" and new_status == "deprecated":
            validated_data["is_locked"] = True

        # If perimeter is being changed, update folder to match the new perimeter's folder
        if "perimeter" in validated_data:
            new_perimeter = validated_data["perimeter"]
            if new_perimeter and new_perimeter.folder:
                validated_data["folder"] = new_perimeter.folder

        # PATCH semantics for field_visibility: merge incoming partial map onto
        # the existing one so a request that only sets a few keys doesn't wipe
        # the rest of the snapshot.
        if "field_visibility" in validated_data:
            existing = instance.field_visibility or {}
            provided = validated_data["field_visibility"] or {}
            validated_data["field_visibility"] = {**existing, **provided}

        old_scoring_enabled = instance.scoring_enabled

        with transaction.atomic():
            # Stored scores move to the new scale first, so that save()
            # snapshots today's metrics after the move.
            if rescale := getattr(self, "_score_rescale", None):
                instance.rescale_requirement_scores(*rescale)

            # Perform the main update (fields + M2M)
            updated_instance = super().update(instance, validated_data)

            # For dynamic frameworks, recompute IGs from current answers so the
            # answer-driven calc always wins over any manual override submitted
            # here. Manual (non-dynamic) IGs are preserved inside the helper.
            if updated_instance.framework and updated_instance.framework.is_dynamic():
                from core.utils import update_selected_implementation_groups

                update_selected_implementation_groups(updated_instance)

            # Cascade folder change to requirement assessments
            if old_folder_id != updated_instance.folder_id:
                RequirementAssessment.objects.filter(
                    compliance_assessment=updated_instance
                ).update(folder=updated_instance.folder)

            # Toggle is_scored on all requirement assessments when scoring
            # visibility flips. `is_scored` follows the toggle on EVERY RA so
            # get_global_score goes quiet when scoring is disabled; scores are
            # never touched on question-bearing RAs (they belong to
            # recompute_assessment: a committed score means "questionnaire
            # complete" for the progress cascade) and only pre-filled at the
            # resolved minimum on the others.
            if updated_instance.scoring_enabled != old_scoring_enabled:
                assessable_ras = RequirementAssessment.objects.filter(
                    compliance_assessment=updated_instance,
                    requirement__assessable=True,
                ).exclude(
                    result=RequirementAssessment.Result.NOT_APPLICABLE,
                )
                manual_ras = assessable_ras.exclude(
                    requirement__questions__isnull=False
                )
                if updated_instance.scoring_enabled:
                    # Turn on: set is_scored=True, initialize score to the RA's
                    # resolved minimum (Node override falling back to CA) only
                    # for RAs that don't already have a score. A RN that
                    # overrides min_score above the CA min must not be
                    # initialised below its own range. Question RAs re-enter
                    # the global score only where the recompute committed a
                    # score (complete questionnaires survive an off/on
                    # round-trip).
                    manual_ras.update(is_scored=True)
                    assessable_ras.filter(
                        requirement__questions__isnull=False, score__isnull=False
                    ).update(is_scored=True)
                    ca_min = updated_instance.min_score
                    framework_min = (
                        updated_instance.framework.min_score
                        if updated_instance.framework is not None
                        else None
                    )
                    for ra in manual_ras.filter(score__isnull=True).select_related(
                        "requirement"
                    ):
                        req_min = ra.requirement.min_score
                        if req_min is not None:
                            ra.score = req_min
                        elif ca_min is not None:
                            ra.score = ca_min
                        elif framework_min is not None:
                            ra.score = framework_min
                        else:
                            ra.score = 0
                        ra.save(update_fields=["score"])
                else:
                    # Turn off: only flip is_scored, preserve existing scores
                    assessable_ras.update(is_scored=False)

                # QuerySet.update() bypasses the RA save hooks that normally
                # refresh the audit's daily metrics, so schedule one refresh
                # after the bulk is_scored flip.
                transaction.on_commit(updated_instance.upsert_daily_metrics)

            # Determine newly assigned authors
            new_author_ids = set(updated_instance.authors.values_list("id", flat=True))
            newly_assigned_ids = new_author_ids - old_author_ids

            # Schedule notifications to run **after transaction commits**
            if newly_assigned_ids:
                transaction.on_commit(
                    lambda: self._send_assignment_notifications(
                        updated_instance, list(newly_assigned_ids)
                    )
                )

            new_reviewer_ids = set(
                updated_instance.reviewers.values_list("id", flat=True)
            )
            self._send_reviewer_notifications(
                updated_instance, new_reviewer_ids - old_reviewer_ids
            )

        return updated_instance

    @staticmethod
    def _send_reviewer_notifications(assessment, reviewer_ids):
        """Queue, after commit, the notification to newly added reviewers."""
        if not reviewer_ids:
            return
        try:
            from .tasks import (
                send_compliance_assessment_reviewer_assignment_notification,
            )

            assessment_id = assessment.id
            reviewer_ids = [str(i) for i in reviewer_ids]
            transaction.on_commit(
                lambda: send_compliance_assessment_reviewer_assignment_notification(
                    assessment_id, reviewer_ids
                ),
                robust=True,
            )
        except Exception as e:
            logger.error(
                "Failed to queue ComplianceAssessment reviewer notification", error=e
            )

    def _send_assignment_notifications(self, assessment, author_ids):
        """Send assignment notifications to the specified authors"""
        if not author_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_compliance_assessment_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=author_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_compliance_assessment_assignment_notification(
                    assessment.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send ComplianceAssessment assignment notification: {str(e)}"
            )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Internal callers serialize without a request and read everything back.
        if self.context.get("request") is None:
            return data
        return drop_outcome_for_respondent(data, self.context, instance)

    class Meta:
        model = ComplianceAssessment
        fields = "__all__"
        read_only_fields = ["computed_outcome", "computed_values", "outcome_errors"]


class ComplianceAssessmentImportExportSerializer(BaseModelSerializer):
    framework = serializers.SlugRelatedField(slug_field="urn", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)
    assets = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    perimeter = HashSlugRelatedField(slug_field="pk", read_only=True)

    def validate_score_scale_preset(self, value):
        if value and value not in SCORE_SCALE_PRESETS:
            raise serializers.ValidationError("scoreScaleErrorUnknownPreset")
        return value

    class Meta:
        model = ComplianceAssessment
        fields = [
            "ref_id",
            "name",
            "version",
            "description",
            "folder",
            "perimeter",
            "eta",
            "due_date",
            "status",
            "observation",
            "framework",
            "selected_implementation_groups",
            "computed_outcome",
            "computed_values",
            "min_score",
            "max_score",
            "scores_definition",
            "score_scale_preset",
            "score_calculation_method",
            "target_score",
            "anchor_na_to_target",
            "field_visibility",
            "is_locked",
            "evidences",
            "assets",
            "created_at",
            "updated_at",
        ]


class RequirementAssessmentReadSerializer(BaseModelSerializer):
    class FilteredNodeSerializer(RequirementNodeReadSerializer):
        class Meta:
            model = RequirementNode
            fields = [
                "id",
                "urn",
                "parent_urn",
                "annotation",
                "name",
                "description",
                "typical_evidence",
                "evidence_required",
                "ref_id",
                "associated_reference_controls",
                "associated_threats",
                "parent_requirement",
                "questions",
                "implementation_groups",
                "display_mode",
                "min_score",
                "max_score",
                "scores_definition_ref",
                "weight",
            ]

    name = serializers.CharField(source="__str__")
    description = serializers.CharField(source="get_requirement_description")
    evidences = FieldsRelatedField(many=True)
    # The respondent view lists these as a table, so it needs the promised date and
    # where the commitment stands, not just a name.
    task_templates = FieldsRelatedField(
        ["id", "task_date", "status", "commitment_state", "committed_eta"], many=True
    )
    compliance_assessment = FieldsRelatedField(
        [
            "id",
            "name",
            "is_locked",
            "min_score",
            "max_score",
            "scores_definition",
            "score_calculation_method",
            "progress_status_enabled",
            "extended_result_enabled",
            "field_visibility",
            {
                "framework": [
                    "implementation_groups_definition",
                    "field_visibility",
                    # The edit page recomputes the result client-side, so it
                    # needs the rule the backend will apply on save.
                    "result_aggregation",
                ]
            },
        ]
    )
    # content_type tells the UI the requirement sits in a third-party enclave, so a
    # task raised from it can be filed there.
    folder = FieldsRelatedField(["id", "content_type"])
    perimeter = FieldsRelatedField(source="compliance_assessment.perimeter")
    assessable = serializers.BooleanField(source="requirement.assessable")
    requirement = FilteredNodeSerializer()
    security_exceptions = FieldsRelatedField(many=True)
    is_locked = serializers.BooleanField()
    applied_controls = FieldsRelatedField(many=True)
    # Reverse FK from Finding: DRF does not pick it up from Meta.
    findings = FieldsRelatedField(many=True)
    answers = serializers.SerializerMethodField()

    # Effective scale after the Node -> CA cascade. Null when the CA has
    # scoring disabled (no scale to expose).
    effective_min_score = serializers.SerializerMethodField()
    effective_max_score = serializers.SerializerMethodField()
    effective_scores_definition = serializers.SerializerMethodField()

    def _resolved(self, obj):
        if not obj.compliance_assessment.scoring_enabled:
            return None
        return obj.get_resolved_scoring()

    def get_effective_min_score(self, obj):
        r = self._resolved(obj)
        return r["min_score"] if r else None

    def get_effective_max_score(self, obj):
        r = self._resolved(obj)
        return r["max_score"] if r else None

    def get_effective_scores_definition(self, obj):
        r = self._resolved(obj)
        return r["scores_definition"] if r else None

    # Read with the scores where compliance is readable, or hidden from everyone
    # (score-only audits, where the applicability toggle sets N/A): whether the
    # requirement is N/A, and what an N/A answer counts for (shown greyed in
    # place of the scores), None unless the audit counts N/A at its target.
    not_applicable = serializers.SerializerMethodField()
    anchored_score = serializers.SerializerMethodField()

    def get_not_applicable(self, obj):
        return obj.result == RequirementAssessment.Result.NOT_APPLICABLE

    def get_anchored_score(self, obj):
        ca = obj.compliance_assessment
        if not ca.anchor_na_to_target:
            return None
        requirement = obj.requirement
        low = requirement.min_score
        low = ca.min_score if low is None else low
        high = requirement.max_score
        high = ca.max_score if high is None else high
        if low is None or high is None:
            return None
        return ca.na_anchor_score(low, high)

    def get_answers(self, obj):
        """Reconstruct old JSON format {question_urn: answer_value} from Answer model."""
        from core.utils import build_answers_dict

        return build_answers_dict(obj.answers.all())

    def to_representation(self, instance):
        return redact_requirement_assessment(
            super().to_representation(instance), instance, self.context
        )

    class Meta:
        model = RequirementAssessment
        fields = "__all__"


class RequirementAssessmentWriteSerializer(BaseModelSerializer):
    requirement = serializers.PrimaryKeyRelatedField(read_only=True)
    answers = serializers.JSONField(required=False, write_only=True)
    task_templates = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=TaskTemplate.objects.all()
    )
    # Reverse FK from Finding: binding an existing finding to this requirement
    # assessment is done from the assessment's side, like the other pickers.
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )

    def _writes_as_assignee(self, field):
        """Whether an auditor may write `field` as this requirement's assignee: the
        assignment page shows them the respondent view, so what the respondent may
        write must work there whatever other role they hold."""
        from core.utils import is_field_editable_by, is_open_assignee

        if not is_field_editable_by(
            self.instance.compliance_assessment, field, "respondent"
        ):
            return False
        if not hasattr(self, "_open_assignee"):
            self._open_assignee = is_open_assignee(
                self.context["request"].user, self.instance
            )
        return self._open_assignee

    def to_internal_value(self, data):
        # Strip fields the respondent isn't allowed to write before DRF validates
        # individual field choices — a placeholder value in a disabled select
        # would otherwise trip choice validation. Security enforcement is repeated
        # in validate() since to_internal_value runs before object-level checks.
        request = self.context.get("request")
        if request and self.instance:
            from core.utils import (
                get_respondent_scoped_folder_ids,
                is_applicability_write,
                is_field_editable_by,
                is_field_read_only_for,
            )

            ca = self.instance.compliance_assessment
            respondent_folders = get_respondent_scoped_folder_ids(request.user)
            if respondent_folders and ca.folder_id in respondent_folders:
                # Cascade through DEFAULT_VISIBILITY so default-hidden keys are
                # stripped from a respondent's payload even when the CA has an
                # empty field_visibility. Structural fields (id, requirement,
                # etc.) resolve to EVERYONE_EDIT and pass through unchanged.
                # The applicability toggle of score-only audits writes `result`.
                data = {
                    k: v
                    for k, v in data.items()
                    if k != "mapping_inference"
                    and (
                        is_field_editable_by(ca, k, "respondent")
                        or is_applicability_write(ca, k, v, "respondent")
                    )
                }
            else:
                # Only fields explicitly read-only for the auditor: the defaults hide
                # some fields from the auditor (e.g. score) and imports still write them.
                data = {
                    k: v
                    for k, v in data.items()
                    if not is_field_read_only_for(ca, k, "auditor")
                    or self._writes_as_assignee(k)
                }

        # A relation the submitting role cannot see must not be writable by it: the
        # form round-trips every field, so a hidden tab would post an empty list.
        if request and self.instance and "task_templates" in data:
            from core.utils import (
                get_respondent_scoped_folder_ids,
                is_field_editable_by,
            )

            ca = self.instance.compliance_assessment
            respondent_folders = get_respondent_scoped_folder_ids(request.user)
            role = (
                "respondent"
                if respondent_folders and ca.folder_id in respondent_folders
                else "auditor"
            )
            if not is_field_editable_by(ca, "task_templates", role) and not (
                role == "auditor" and self._writes_as_assignee("task_templates")
            ):
                data = {k: v for k, v in data.items() if k != "task_templates"}

        # The reviewer's, unconditionally: not routed through field_visibility so it
        # cannot be configured open.
        if request and self.instance and "review_state" in data:
            from core.utils import get_respondent_scoped_folder_ids

            ca = self.instance.compliance_assessment
            respondent_folders = get_respondent_scoped_folder_ids(request.user)
            if respondent_folders and ca.folder_id in respondent_folders:
                data = {k: v for k, v in data.items() if k != "review_state"}

        # On update, treat an empty required-choice value as "unchanged" instead
        # of failing validation. The respondent view (`requirements_list`) strips
        # auditor-only fields like `status` from the read, so the Select-evidence /
        # Select-applied-controls modals — which resubmit the *whole* RA form —
        # send those fields back as "".
        if self.instance is not None:
            data = {
                k: v
                for k, v in data.items()
                if not (
                    v == ""
                    and isinstance(self.fields.get(k), serializers.ChoiceField)
                    and not getattr(self.fields[k], "allow_blank", False)
                )
            }
        return super().to_internal_value(data)

    def validate_compliance_assessment(self, value):
        self._ensure_immutable("compliance_assessment", value)
        return value

    def validate_answers(self, value):
        if value is not None and not isinstance(value, dict):
            raise serializers.ValidationError(
                "Answers must be a JSON object mapping question URNs to values."
            )
        return value

    def validate(self, attrs):
        compliance_assessment = self.get_compliance_assessment()

        if compliance_assessment and compliance_assessment.is_locked:
            raise serializers.ValidationError(
                "⚠️ Cannot modify the requirement when the audit is locked."
            )

        if (
            compliance_assessment
            and compliance_assessment.status == Assessment.Status.IN_REVIEW
        ):
            raise serializers.ValidationError(
                "⚠️ Cannot modify the requirement when the audit is in review."
            )

        # Assignment-level and field-level guards for respondent users (auditee or third-party)
        request = self.context.get("request")
        if request and self.instance and compliance_assessment:
            from core.utils import get_respondent_scoped_folder_ids

            respondent_folders = get_respondent_scoped_folder_ids(request.user)
            if (
                respondent_folders
                and compliance_assessment.folder_id in respondent_folders
            ):
                locked_assignment = self.instance.assignments.filter(
                    status__in=["submitted", "closed"]
                ).first()
                if locked_assignment:
                    raise serializers.ValidationError(
                        "Cannot modify: this requirement's assignment has been submitted or closed."
                    )

                # Silently drop fields the respondent isn't allowed to write —
                # full PUT bodies always carry every field, so raising here would
                # turn unrelated edits into 400s. The fields stay unchanged.
                # Cascade through DEFAULT_VISIBILITY so a CA with an empty
                # field_visibility still gates the respondent.
                from core.utils import is_applicability_write, is_field_editable_by

                for name in list(attrs.keys()):
                    if not is_field_editable_by(
                        compliance_assessment, name, "respondent"
                    ) and not is_applicability_write(
                        compliance_assessment, name, attrs[name], "respondent"
                    ):
                        attrs.pop(name)

        # Validate extended_result against result
        if "extended_result" in attrs:
            extended_result = attrs["extended_result"]
        elif self.instance:
            extended_result = self.instance.extended_result
        else:
            extended_result = None

        result = attrs.get("result")
        if result is None and self.instance:
            result = self.instance.result

        if compliance_assessment.extended_result_enabled and extended_result:
            nonconformity_values = [
                RequirementAssessment.ExtendedResult.MAJOR_NONCONFORMITY,
                RequirementAssessment.ExtendedResult.MINOR_NONCONFORMITY,
            ]
            applicable_results_for_nonconformity = [
                RequirementAssessment.Result.NON_COMPLIANT,
                RequirementAssessment.Result.PARTIALLY_COMPLIANT,
            ]

            if extended_result in nonconformity_values:
                if result not in applicable_results_for_nonconformity:
                    raise serializers.ValidationError(
                        {
                            "extended_result": "Major and minor nonconformities are only applicable when result is non-compliant or partially compliant."
                        }
                    )

            if extended_result == RequirementAssessment.ExtendedResult.GOOD_PRACTICE:
                if result != RequirementAssessment.Result.COMPLIANT:
                    raise serializers.ValidationError(
                        {
                            "extended_result": "Good practice is only applicable when result is compliant."
                        }
                    )

        return super().validate(attrs)

    def _validate_against_resolved(self, value):
        """Reject scores that fall outside the RA's resolved scale.

        Rejection (rather than silent clamping) keeps client bugs visible and
        matches the update_requirement endpoint's behavior. Reject on missing
        instance or unresolved bounds so out-of-range values never reach the DB.
        """
        if value is None:
            return value
        if not self.instance:
            raise serializers.ValidationError(
                "Cannot validate score before the requirement assessment is created."
            )
        resolved = self.instance.get_resolved_scoring()
        lo, hi = resolved["min_score"], resolved["max_score"]
        if lo is None or hi is None:
            raise serializers.ValidationError(
                "Scoring is not configured for this audit."
            )
        if value < lo or value > hi:
            raise serializers.ValidationError(f"Score must be between {lo} and {hi}.")
        return value

    def validate_score(self, value):
        return self._validate_against_resolved(value)

    def validate_documentation_score(self, value):
        return self._validate_against_resolved(value)

    def get_compliance_assessment(self):
        if hasattr(self, "instance") and self.instance:
            return self.instance.compliance_assessment
        try:
            compliance_assessment_id = self.context.get("request", {}).data.get(
                "compliance_assessment", {}
            )
            compliance_assessment = ComplianceAssessment.objects.get(
                id=compliance_assessment_id
            )
            return compliance_assessment
        except ComplianceAssessment.DoesNotExist:
            raise serializers.ValidationError(
                "The specified Compliance Assessment does not exist."
            )

    def _check_findings_rebind(self, instance, findings):
        """Binding or unbinding a finding edits the finding, not just the assessment.

        Runs inside update()'s transaction: the current, changed and binder rows
        are read under row locks (on PostgreSQL; SQLite has a single writer), so
        a binder locked between validation and the write is still refused and
        a finding bound meanwhile is not silently dropped. `instance.findings`
        is not used here because get_object() prefetched it before the
        transaction.
        """
        current = set(
            Finding.objects.select_for_update().filter(requirement_assessment=instance)
        )
        changed_ids = [f.id for f in current.symmetric_difference(findings)]
        if not changed_ids:
            return
        changed = list(Finding.objects.select_for_update().filter(id__in=changed_ids))
        binder_ids = {
            f.findings_assessment_id for f in changed if f.findings_assessment_id
        }
        # Lock every binder involved, not only the locked ones: an unlocked
        # binder must not get locked between this check and the write.
        locked_binders = {
            binder.id
            for binder in FindingsAssessment.objects.select_for_update().filter(
                id__in=binder_ids
            )
            if binder.is_locked
        }
        for finding in changed:
            if finding.findings_assessment_id in locked_binders:
                raise serializers.ValidationError(
                    {
                        "findings": "⚠️ Cannot bind or unbind a finding whose findings assessment is locked."
                    }
                )
            # A finding belongs to one requirement assessment. Moving it is done
            # from the finding, never as a side effect of editing another assessment.
            if (
                finding.requirement_assessment_id
                and finding.requirement_assessment_id != instance.id
            ):
                raise serializers.ValidationError(
                    {
                        "findings": "⚠️ This finding is already bound to another requirement assessment."
                    }
                )
            self._check_object_perm(finding, "change", model=Finding)

    def update(self, instance, validated_data):
        with transaction.atomic():
            # Handle answers if provided in old JSON format
            answers_data = validated_data.pop("answers", None)

            findings = validated_data.pop("findings", None)
            if findings is not None:
                self._check_findings_rebind(instance, findings)

            # Question-driven score is recompute-owned: drop manual writes
            # unless is_score_overridden pins a value.
            requirement_has_questions = instance.requirement.questions.exists()
            override_after = validated_data.get(
                "is_score_overridden", instance.is_score_overridden
            )
            if (
                ("score" in validated_data or "is_scored" in validated_data)
                and requirement_has_questions
                and not override_after
            ):
                validated_data.pop("score", None)
                validated_data.pop("is_scored", None)

            was_overridden = instance.is_score_overridden
            previous_alignment = instance.respondent_alignment
            instance = super().update(instance, validated_data)

            if findings is not None:
                # bulk=False goes through Finding.save(): updated_at moves and the
                # binder's daily metrics are refreshed, as on any finding edit.
                instance.findings.set(findings, bulk=False)

            # Override turned off: resync score from answers below.
            override_turned_off = (
                requirement_has_questions and was_overridden and not override_after
            )
            score_recomputed = False

            # Override on: is_scored mirrors score presence.
            if override_after and requirement_has_questions:
                new_is_scored = instance.score is not None
                if instance.is_scored != new_is_scored:
                    instance.is_scored = new_is_scored
                    instance.save(update_fields=["is_scored"])

            if answers_data and isinstance(answers_data, dict):
                # Convert incoming answers dict to Answer model updates
                from core.models import Question

                questions_by_urn = {
                    q.urn: q
                    for q in Question.objects.filter(
                        requirement_node=instance.requirement
                    ).prefetch_related("choices")
                }
                from core.utils import apply_answers_dict

                apply_answers_dict(
                    "requirement_assessment", instance, questions_by_urn, answers_data
                )

                # Check if any choice has scoring or result logic. For
                # compute_result, mirror `resolve_compute_result`: empty strings,
                # whitespace and unknown values are not actually result-bearing
                # and should not trigger the compute path.
                from core.models import QuestionChoice
                from core.utils import resolve_compute_result

                choices = QuestionChoice.objects.filter(
                    question__requirement_node=instance.requirement,
                ).values_list("add_score", "compute_result")

                has_score_or_result = any(
                    add_score is not None or resolve_compute_result(cr) is not None
                    for add_score, cr in choices
                )

                if has_score_or_result:
                    instance.compute_score_and_result()
                    score_recomputed = True

            # Resync score when the override was turned off and nothing else recomputed.
            if override_turned_off and not score_recomputed:
                instance.compute_score_and_result()

            # Auto-map respondent_alignment to result.
            # Skipped when framework questions already drive the result, to avoid
            # the alignment silently overwriting an answer-computed value.
            ALIGNMENT_TO_RESULT = {
                "yes": RequirementAssessment.Result.COMPLIANT,
                "no": RequirementAssessment.Result.NON_COMPLIANT,
                "in_progress": RequirementAssessment.Result.PARTIALLY_COMPLIANT,
                "not_applicable": RequirementAssessment.Result.NOT_APPLICABLE,
            }
            # Only an actual change drives the result. SuperForm round-trips the
            # existing respondent_alignment on every submit, so re-applying it
            # would clobber an auditor-edited result (or zero it out when the
            # respondent never answered). Blank and null mean the same thing.
            if (
                "respondent_alignment" in validated_data
                and "result" not in validated_data
                and not requirement_has_questions
            ):
                new_alignment = validated_data.get("respondent_alignment") or None
                changed = new_alignment != (previous_alignment or None)
                if changed and new_alignment in ALIGNMENT_TO_RESULT:
                    instance.result = ALIGNMENT_TO_RESULT[new_alignment]
                    instance.save(update_fields=["result"])
                elif changed and not new_alignment:
                    # Deselection: reset result and scores so the RA is truly
                    # unassessed (progress() flags an RA as assessed when score
                    # is set, even if result is NOT_ASSESSED).
                    instance.result = RequirementAssessment.Result.NOT_ASSESSED
                    instance.score = None
                    instance.documentation_score = None
                    instance.save(
                        update_fields=["result", "score", "documentation_score"]
                    )

            return instance

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Internal callers serialize without a request and read everything back.
        if self.context.get("request") is None:
            return data
        return redact_requirement_assessment(data, instance, self.context)

    class Meta:
        model = RequirementAssessment
        exclude = ["created_at", "updated_at"]


class QuestionChoiceReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()

    class Meta:
        model = QuestionChoice
        fields = "__all__"


class QuestionChoiceWriteSerializer(BaseModelSerializer):
    def update(self, instance, validated_data):
        # Skip the URN-based "imported objects" guard from BaseModelSerializer
        # because choices on draft frameworks should be editable.
        self._check_object_perm(instance, "change")
        try:
            return super(BaseModelSerializer, self).update(instance, validated_data)
        except Exception as e:
            logger.error("Failed to update QuestionChoice", error=str(e), exc_info=True)
            raise serializers.ValidationError(
                "Failed to update choice. Please check the input data."
            )

    class Meta:
        model = QuestionChoice
        exclude = ["created_at", "updated_at"]


class QuestionReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    choices = QuestionChoiceReadSerializer(many=True, read_only=True)

    class Meta:
        model = Question
        fields = "__all__"


class QuestionWriteSerializer(BaseModelSerializer):
    def update(self, instance, validated_data):
        # Skip the URN-based "imported objects" guard from BaseModelSerializer
        # because questions on draft frameworks should be editable.
        self._check_object_perm(instance, "change")
        try:
            return super(BaseModelSerializer, self).update(instance, validated_data)
        except Exception as e:
            logger.error("Failed to update Question", error=str(e), exc_info=True)
            raise serializers.ValidationError(
                "Failed to update question. Please check the input data."
            )

    class Meta:
        model = Question
        exclude = ["created_at", "updated_at"]


class AnswerReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    selected_choices = FieldsRelatedField(many=True)

    class Meta:
        model = Answer
        fields = "__all__"


class AnswerWriteSerializer(BaseModelSerializer):
    # Accept selected_choices as list of PKs for M2M
    selected_choices = serializers.PrimaryKeyRelatedField(
        queryset=QuestionChoice.objects.all(), many=True, required=False
    )

    def validate_requirement_assessment(self, value):
        self._ensure_immutable("requirement_assessment", value)
        return value

    def validate(self, attrs):
        requirement_assessment = attrs.get("requirement_assessment") or (
            self.instance.requirement_assessment if self.instance else None
        )
        question = attrs.get("question") or (
            self.instance.question if self.instance else None
        )
        value = attrs.get("value")
        selected_choices_list = attrs.get("selected_choices")

        response = attrs.get("response") or (
            self.instance.response if self.instance else None
        )

        if not requirement_assessment and not response:
            raise serializers.ValidationError(
                {
                    "requirement_assessment": "Either requirement_assessment or response is required."
                }
            )
        if requirement_assessment and response:
            raise serializers.ValidationError(
                "An answer belongs to a requirement assessment or to a quick form response, not both."
            )

        if response:
            # Quick form branch: the question must be one the response shows
            # (see get_questions), and the response must still be in progress.
            if (
                question
                and not response.get_questions().filter(pk=question.pk).exists()
            ):
                raise serializers.ValidationError(
                    {
                        "question": f"Question '{question}' does not belong to quick form response '{response}'."
                    }
                )
            from core.models import QuickFormResponse

            if response.status != QuickFormResponse.Status.DRAFT:
                raise serializers.ValidationError(
                    "Answers can only be modified while the response is in progress."
                )
            if (
                question
                and "value" in attrs
                and response.changes_locked_subject({question.urn: attrs["value"]})
            ):
                raise serializers.ValidationError({"value": "subjectLocked"})
            # Same rule as the `answers` dict on the response itself: folder-level rights
            # on Answer are not rights over someone else's request.
            request = self.context.get("request")
            if request is not None and not response.is_requester(request.user):
                raise serializers.ValidationError(
                    "Only the requester can change the answers."
                )

        if requirement_assessment:
            # 1. Parent/child consistency check
            if (
                question
                and question.requirement_node_id
                != requirement_assessment.requirement_id
            ):
                raise serializers.ValidationError(
                    {
                        "question": f"Question '{question}' does not belong to requirement assessment '{requirement_assessment}'."
                    }
                )

            # 2. Assessment state/locked checks
            compliance_assessment = requirement_assessment.compliance_assessment
            if compliance_assessment.is_locked:
                raise serializers.ValidationError(
                    "⚠️ Cannot modify the answer when the audit is locked."
                )

            from core.models import ComplianceAssessment

            if compliance_assessment.status == ComplianceAssessment.Status.IN_REVIEW:
                raise serializers.ValidationError(
                    "⚠️ Cannot modify the answer when the audit is in review."
                )

            # 3. Assignment-level locking for respondent users
            request = self.context.get("request")
            if request:
                from core.utils import get_respondent_scoped_folder_ids

                respondent_folders = get_respondent_scoped_folder_ids(request.user)
                if (
                    respondent_folders
                    and requirement_assessment.folder_id in respondent_folders
                ):
                    locked_assignment = requirement_assessment.assignments.filter(
                        status__in=["submitted", "closed"]
                    ).first()
                    if locked_assignment:
                        raise serializers.ValidationError(
                            "Cannot modify: this requirement's assignment has been submitted or closed."
                        )

                # 4. Same field visibility guard as the `answers` key of the requirement
                # assessment: this route writes the same data.
                from core.utils import (
                    is_field_editable_by,
                    is_field_read_only_for,
                    is_open_assignee,
                )

                is_respondent = (
                    respondent_folders
                    and requirement_assessment.folder_id in respondent_folders
                )
                respondent_may_edit = is_field_editable_by(
                    compliance_assessment, "answers", "respondent"
                )
                if is_respondent:
                    blocked = not respondent_may_edit
                else:
                    # An auditor answering through an open assignment works from the
                    # respondent view: what the respondent may write works there too.
                    blocked = is_field_read_only_for(
                        compliance_assessment, "answers", "auditor"
                    ) and not (
                        respondent_may_edit
                        and is_open_assignee(request.user, requirement_assessment)
                    )
                if blocked:
                    raise serializers.ValidationError(
                        "Cannot modify: answers are not editable for your role on this audit."
                    )

        if question:
            q_type = question.type

            # Reject sending both value and selected_choices for choice questions
            if (
                q_type in (Question.Type.UNIQUE_CHOICE, Question.Type.MULTIPLE_CHOICE)
                and value is not None
                and selected_choices_list is not None
            ):
                raise serializers.ValidationError(
                    "Cannot send both 'value' and 'selected_choices' for choice questions. "
                    "Use 'selected_choices' (PKs) or 'value' (ref_ids), not both."
                )

            # Reject selected_choices for non-choice question types
            if (
                q_type
                not in (
                    Question.Type.UNIQUE_CHOICE,
                    Question.Type.MULTIPLE_CHOICE,
                )
                and selected_choices_list is not None
            ):
                raise serializers.ValidationError(
                    {
                        "selected_choices": "selected_choices is only valid for choice questions."
                    }
                )

            if q_type == Question.Type.TEXT:
                if value is not None and not isinstance(value, str):
                    raise serializers.ValidationError(
                        {"value": "Text answers must be a string."}
                    )

            elif q_type == Question.Type.NUMBER:
                if value is not None and not isinstance(value, (int, float)):
                    raise serializers.ValidationError(
                        {"value": "Number answers must be numeric."}
                    )

            elif q_type == Question.Type.UNIQUE_CHOICE:
                # Legacy: value is a URN string → resolve to M2M
                if value is not None:
                    if isinstance(value, list):
                        raise serializers.ValidationError(
                            {
                                "value": "Single choice answers must be a string, not a list."
                            }
                        )
                    if value:
                        choice = question.choices.filter(urn=value).first()

                        if not choice:
                            raise serializers.ValidationError(
                                {"value": f"Invalid choice '{value}'."}
                            )
                        attrs["_m2m_choices"] = [choice]
                    else:
                        attrs["_m2m_choices"] = []
                    attrs["value"] = None

                # Direct M2M PKs: validate all belong to question and at most 1
                if selected_choices_list is not None:
                    if len(selected_choices_list) > 1:
                        raise serializers.ValidationError(
                            {
                                "selected_choices": "Single choice questions accept at most one selection."
                            }
                        )
                    valid_pks = set(question.choices.values_list("id", flat=True))
                    for c in selected_choices_list:
                        if c.id not in valid_pks:
                            raise serializers.ValidationError(
                                {
                                    "selected_choices": f"Choice {c.id} does not belong to this question."
                                }
                            )
                    attrs["_m2m_choices"] = selected_choices_list
                    attrs["value"] = None

            elif q_type == Question.Type.MULTIPLE_CHOICE:
                # Legacy: value is a list of URN strings → resolve to M2M
                if value is not None:
                    if not isinstance(value, list):
                        raise serializers.ValidationError(
                            {"value": "Multiple choice answers must be a list."}
                        )
                    if value:
                        choices = question.choices.filter(urn__in=value)
                        found_identifiers = set(choices.values_list("urn", flat=True))
                        missing = [v for v in value if v not in found_identifiers]

                        if missing:
                            raise serializers.ValidationError(
                                {"value": f"Invalid choices: {missing}"}
                            )
                        attrs["_m2m_choices"] = list(choices)
                    else:
                        attrs["_m2m_choices"] = []
                    attrs["value"] = None

                # Direct M2M PKs: validate all belong to question
                if selected_choices_list is not None:
                    valid_pks = set(question.choices.values_list("id", flat=True))
                    for c in selected_choices_list:
                        if c.id not in valid_pks:
                            raise serializers.ValidationError(
                                {
                                    "selected_choices": f"Choice {c.id} does not belong to this question."
                                }
                            )
                    attrs["_m2m_choices"] = selected_choices_list
                    attrs["value"] = None

            elif q_type == Question.Type.OBJECT_REFERENCE:
                from core.object_references import ReferenceError_, validate_ids

                # The answer's owner, never the question's folder: library questions
                # live in the root folder, so falling back to it would admit every
                # object there — the scope check is the whole point of this branch.
                owner = (
                    self.instance.owner
                    if self.instance
                    else attrs.get("response") or attrs.get("requirement_assessment")
                )
                folder = getattr(owner, "folder", None)
                if folder is None:
                    raise serializers.ValidationError({"value": "unknownAnswerOwner"})
                request = self.context.get("request")
                try:
                    attrs["value"] = validate_ids(
                        question,
                        folder,
                        value or [],
                        user=getattr(request, "user", None),
                        subject=getattr(owner, "subject", None),
                        existing_ids=(
                            self.instance.value
                            if self.instance
                            and self.instance.question_id == question.id
                            else None
                        ),
                    )
                except ReferenceError_ as e:
                    # The code, not the exception text: the response is translatable and
                    # carries nothing the caller did not already send.
                    logger.warning("Rejected object reference", error=e)
                    raise serializers.ValidationError({"value": e.code})
            elif q_type == Question.Type.BOOLEAN:
                if value is not None and not isinstance(value, bool):
                    raise serializers.ValidationError(
                        {"value": "Boolean answers must be true or false."}
                    )
            elif q_type == Question.Type.DATE:
                if value is not None:
                    if not isinstance(value, str):
                        raise serializers.ValidationError(
                            {
                                "value": "Date answers must be a string in YYYY-MM-DD format."
                            }
                        )
                    try:
                        datetime.strptime(value, "%Y-%m-%d")
                    except ValueError:
                        raise serializers.ValidationError(
                            {"value": "Date answers must be in YYYY-MM-DD format."}
                        )

        return super().validate(attrs)

    def create(self, validated_data):
        m2m_choices = validated_data.pop("_m2m_choices", None)
        # Remove selected_choices from validated_data since M2M can't be set on create
        validated_data.pop("selected_choices", None)
        instance = super().create(validated_data)
        if m2m_choices is not None:
            instance.selected_choices.set(m2m_choices)
            # Re-save to trigger IG update for dynamic frameworks
            instance.save()
        return instance

    def update(self, instance, validated_data):
        m2m_choices = validated_data.pop("_m2m_choices", None)
        validated_data.pop("selected_choices", None)
        instance = super().update(instance, validated_data)
        if m2m_choices is not None:
            instance.selected_choices.set(m2m_choices)
            # Re-save to trigger IG update for dynamic frameworks
            instance.save()
        return instance

    class Meta:
        model = Answer
        exclude = ["created_at", "updated_at"]


class RequirementMappingSetReadSerializer(BaseModelSerializer):
    # library = FieldsRelatedField(["name", "id"])
    folder = FieldsRelatedField()
    source_framework = serializers.SerializerMethodField()
    target_framework = serializers.SerializerMethodField()
    urn = serializers.SerializerMethodField()
    frameworks_available = serializers.SerializerMethodField()

    class Meta:
        model = StoredLibrary
        fields = [
            "source_framework",
            "target_framework",
            "folder",
            "id",
            "name",
            "description",
            "ref_id",
            "urn",
            "provider",
            "builtin",
            "locale",
            "default_locale",
            "translations",
            "frameworks_available",
        ]

    @staticmethod
    def _resolve_framework_name(urn):
        """Look up a framework's display name from its library content.

        Fallback used on the retrieve path, where no pre-built map is in
        context. Resolves regardless of whether the framework is imported.
        """
        lib = StoredLibrary.framework_libraries([urn]).first()
        if lib is None:
            return None
        framework = StoredLibrary.framework_of(lib.content) or {}
        return framework.get("name", urn)

    def _framework_info(self, urn):
        if not urn:
            return {"str": urn, "urn": urn}
        # On list requests the viewset pre-populates `framework_map` (O(1) lookup).
        framework_map = (self.context.get("optimized_data") or {}).get("framework_map")
        if framework_map is not None:
            name = framework_map.get(urn)
        else:
            # Retrieve path: cache per-instance so the duplicate calls from
            # get_frameworks_available don't re-issue the DB lookup.
            cache = self.__dict__.setdefault("_framework_name_cache", {})
            if urn not in cache:
                cache[urn] = self._resolve_framework_name(urn)
            name = cache[urn]
        return {"str": name or urn, "urn": urn}

    def get_source_framework(self, obj):
        mapping_set = obj.content.get(
            "requirement_mapping_sets", [obj.content.get("requirement_mapping_set", {})]
        )[0]
        return self._framework_info(mapping_set.get("source_framework_urn", ""))

    def get_target_framework(self, obj):
        mapping_set = obj.content.get(
            "requirement_mapping_sets", [obj.content.get("requirement_mapping_set", {})]
        )[0]
        return self._framework_info(mapping_set.get("target_framework_urn", ""))

    def get_urn(self, obj):
        rms = obj.content.get(
            "requirement_mapping_sets", [obj.content.get("requirement_mapping_set", {})]
        )
        return rms[0].get("urn") if rms else None

    def get_frameworks_available(self, obj):
        source = self.get_source_framework(obj)
        target = self.get_target_framework(obj)
        # When framework is not found, str equals urn
        return source["str"] != source["urn"] and target["str"] != target["urn"]


class RequirementAssessmentImportExportSerializer(BaseModelSerializer):
    requirement = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    compliance_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = RequirementAssessment
        fields = [
            "created_at",
            "updated_at",
            "eta",
            "due_date",
            "folder",
            "status",
            "result",
            "extended_result",
            "score",
            "is_scored",
            "is_score_overridden",
            "documentation_score",
            "target_score",
            "respondent_alignment",
            "review_state",
            "observation",
            "compliance_assessment",
            "requirement",
            "selected",
            "mapping_inference",
            "evidences",
            "applied_controls",
        ]


class RequirementAssignmentEventSerializer(BaseModelSerializer):
    event_actor = FieldsRelatedField(["id", "email", "first_name", "last_name"])

    class Meta:
        model = RequirementAssignmentEvent
        fields = ["id", "event_type", "event_actor", "event_notes", "created_at"]


class RequirementAssignmentImportExportSerializer(BaseModelSerializer):
    """Who answers which rows, and where the round stands: without it, a respondent
    sees every row and can edit a submitted one. `actor` is added by the export."""

    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    compliance_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    requirement_assessments = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )

    class Meta:
        model = RequirementAssignment
        fields = [
            "folder",
            "compliance_assessment",
            "requirement_assessments",
            "status",
            "created_at",
            "updated_at",
        ]


class AnswerImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    requirement_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    response = HashSlugRelatedField(slug_field="pk", read_only=True)
    question = serializers.SlugRelatedField(slug_field="urn", read_only=True)
    selected_choices_urns = serializers.SerializerMethodField()

    def get_selected_choices_urns(self, obj):
        return list(obj.selected_choices.values_list("urn", flat=True))

    class Meta:
        model = Answer
        fields = [
            "created_at",
            "updated_at",
            "folder",
            "requirement_assessment",
            "response",
            "question",
            "value",
            "selected_choices_urns",
        ]


class QuickFormImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    class Meta:
        model = QuickForm
        fields = [
            "urn",
            "ref_id",
            "name",
            "library",
            "outcomes_definition",
            "scores_definition",
        ]


class QuickFormResponseImportExportSerializer(BaseModelSerializer):
    quick_form = serializers.SlugRelatedField(slug_field="urn", read_only=True)
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = QuickFormResponse
        fields = [
            "name",
            "description",
            "folder",
            "quick_form",
            "status",
            "eta",
            "due_date",
            "computed_outcome",
            "computed_values",
            "score",
            "started_at",
            "submitted_at",
            "observation",
            "created_at",
            "updated_at",
        ]


class FindingsAssessmentImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    perimeter = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    compliance_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = FindingsAssessment
        fields = [
            "ref_id",
            "name",
            "description",
            "version",
            "status",
            "eta",
            "due_date",
            "reported_at",
            "start_date",
            "objectives",
            "budget",
            "expenses",
            "reference_link",
            "observation",
            "category",
            "is_locked",
            "folder",
            "perimeter",
            "evidences",
            "compliance_assessment",
            "created_at",
            "updated_at",
        ]


class FindingImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    findings_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    asset = HashSlugRelatedField(slug_field="pk", read_only=True)
    requirement_node = serializers.SlugRelatedField(slug_field="urn", read_only=True)
    threats = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    vulnerabilities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    reference_controls = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = Finding
        fields = [
            "ref_id",
            "name",
            "description",
            "severity",
            "status",
            "priority",
            "observation",
            "recommendation",
            "eta",
            "due_date",
            "folder",
            "findings_assessment",
            "asset",
            "requirement_node",
            "threats",
            "vulnerabilities",
            "reference_controls",
            "applied_controls",
            "evidences",
            "created_at",
            "updated_at",
        ]


class RiskAcceptanceImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    risk_scenarios = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = RiskAcceptance
        fields = [
            "name",
            "description",
            "state",
            "expiry_date",
            "accepted_at",
            "rejected_at",
            "revoked_at",
            "justification",
            "folder",
            "risk_scenarios",
            "created_at",
            "updated_at",
        ]


class SecurityExceptionImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    vulnerabilities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    risk_scenarios = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    requirement_assessments = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = SecurityException
        fields = [
            "ref_id",
            "name",
            "description",
            "severity",
            "status",
            "expiration_date",
            "observation",
            "link",
            "folder",
            "assets",
            "applied_controls",
            "vulnerabilities",
            "risk_scenarios",
            "requirement_assessments",
            "evidences",
            "created_at",
            "updated_at",
        ]


class IncidentImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    threats = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    entities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    vulnerabilities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    qualifications = serializers.SlugRelatedField(
        slug_field="name", read_only=True, many=True
    )

    class Meta:
        model = Incident
        fields = [
            "ref_id",
            "name",
            "description",
            "status",
            "severity",
            "reported_at",
            "detection",
            "link",
            "occurred_at",
            "resolved_at",
            "resolution",
            "is_bcp_activated",
            "root_cause",
            "nis2_significant",
            "nis2_early_warning_at",
            "nis2_notification_at",
            "nis2_final_report_at",
            "nis2_reference",
            "nis2_malicious_intent",
            "nis2_cross_border_impact",
            "folder",
            "threats",
            "assets",
            "entities",
            "vulnerabilities",
            "applied_controls",
            "qualifications",
            "created_at",
            "updated_at",
        ]


class CampaignImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    frameworks = serializers.SlugRelatedField(
        slug_field="urn", read_only=True, many=True
    )
    perimeters = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    entities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = Campaign
        fields = [
            "name",
            "description",
            "kind",
            "status",
            "start_date",
            "eta",
            "due_date",
            "selected_implementation_groups",
            "folder",
            "frameworks",
            "perimeters",
            "entities",
            "created_at",
            "updated_at",
        ]


class TaskTemplateImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    assets = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    applied_controls = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    compliance_assessments = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    requirement_assessments = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    risk_assessments = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)
    findings_assessment = HashSlugRelatedField(
        slug_field="pk", read_only=True, many=True
    )
    vulnerabilities = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = TaskTemplate
        fields = [
            "ref_id",
            "name",
            "description",
            "task_date",
            "is_recurrent",
            "schedule",
            "enabled",
            "link",
            "folder",
            "evidences",
            "assets",
            "applied_controls",
            "compliance_assessments",
            "requirement_assessments",
            "risk_assessments",
            "findings_assessment",
            "vulnerabilities",
            "created_at",
            "updated_at",
        ]


class TaskNodeImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    task_template = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", read_only=True, many=True)

    class Meta:
        model = TaskNode
        fields = [
            "due_date",
            "scheduled_date",
            "status",
            "observation",
            "to_delete",
            "folder",
            "task_template",
            "evidences",
            "created_at",
            "updated_at",
        ]


class RequirementAssignmentReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    compliance_assessment = FieldsRelatedField()
    actor = FieldsRelatedField(many=True)
    requirement_assessments = FieldsRelatedField(["id", "review_state"], many=True)
    events = RequirementAssignmentEventSerializer(many=True, read_only=True)
    last_submission = RequirementAssignmentEventSerializer(read_only=True)

    class Meta:
        model = RequirementAssignment
        fields = "__all__"


class RequirementAssignmentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = RequirementAssignment
        fields = "__all__"
        read_only_fields = ["status", "last_sent_at"]

    def validate(self, attrs):
        """
        Validate that requirement assessments belong to the specified compliance assessment
        and are not already assigned to another assignment.
        """
        compliance_assessment = attrs.get(
            "compliance_assessment",
            getattr(self.instance, "compliance_assessment", None),
        )
        requirement_assessments = attrs.get("requirement_assessments", [])

        if compliance_assessment and requirement_assessments:
            # Check that all requirement assessments belong to the compliance assessment
            for ra in requirement_assessments:
                if ra.compliance_assessment_id != compliance_assessment.id:
                    raise serializers.ValidationError(
                        {
                            "requirement_assessments": f"Requirement assessment '{ra}' does not belong to the specified compliance assessment."
                        }
                    )

            # Check that requirement assessments are not already assigned to another assignment
            existing_assignment_ids = (
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    requirement_assessments__in=requirement_assessments,
                )
                .exclude(id=self.instance.id if self.instance else None)
                .values_list("id", flat=True)
                .distinct()
            )

            if existing_assignment_ids:
                raise serializers.ValidationError(
                    {
                        "requirement_assessments": "Some requirement assessments are already assigned to another assignment."
                    }
                )

        return super().validate(attrs)


class RequirementMappingSetWriteSerializer(RequirementMappingSetReadSerializer):
    pass


class ComputeMappingSerializer(serializers.Serializer):
    mapping_set = serializers.PrimaryKeyRelatedField(
        queryset=RequirementMappingSet.objects.all()
    )
    source_assessment = serializers.PrimaryKeyRelatedField(
        queryset=ComplianceAssessment.objects.all()
    )


class FilteringLabelReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    usage_count = serializers.SerializerMethodField()

    def get_usage_count(self, obj):
        return getattr(obj, "usage_count", None)

    class Meta:
        model = FilteringLabel
        fields = "__all__"


class FilteringLabelWriteSerializer(BaseModelSerializer):
    class Meta:
        model = FilteringLabel
        exclude = ["folder"]


class LibraryFilteringLabelReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()

    class Meta:
        model = LibraryFilteringLabel
        fields = "__all__"


class LibraryFilteringLabelWriteSerializer(BaseModelSerializer):
    class Meta:
        model = LibraryFilteringLabel
        exclude = ["folder"]


class SecurityExceptionWriteSerializer(
    CollectionMembershipMixin, CustomFieldsSerializerMixin, BaseModelSerializer
):
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True, queryset=AppliedControl.objects.all(), required=False
    )
    assets = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Asset.objects.all(), required=False
    )
    vulnerabilities = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Vulnerability.objects.all(), required=False
    )
    evidences = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Evidence.objects.all(), required=False
    )

    def create(self, validated_data):
        owner_data = validated_data.get("owners", [])
        security_exception = super().create(validated_data)

        # Notify newly assigned owners
        if owner_data:
            self._send_assignment_notifications(
                security_exception, [actor.id for actor in owner_data]
            )

        return security_exception

    def update(self, instance, validated_data):
        old_owner_ids = set(instance.owners.values_list("id", flat=True))
        old_status = instance.status

        updated_instance = super().update(instance, validated_data)

        new_owner_ids = set(updated_instance.owners.values_list("id", flat=True))

        # Notify only newly assigned owners
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        # Notify owners and approver on status change
        if updated_instance.status != old_status:
            self._send_status_notification(updated_instance)

        return updated_instance

    def _send_assignment_notifications(self, security_exception, owner_ids):
        """Send assignment notifications to the specified owners"""
        if not owner_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_security_exception_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=owner_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            # Dedupe (several actors can resolve to the same email) and defer until
            # the transaction commits, so a rollback doesn't send spurious emails.
            unique_emails = list(dict.fromkeys(filter(None, assigned_emails)))
            if unique_emails:
                exception_id = security_exception.id
                transaction.on_commit(
                    lambda: send_security_exception_assignment_notification(
                        exception_id, unique_emails
                    )
                )
        except Exception as e:
            logger.error(
                f"Failed to send SecurityException assignment notification: {str(e)}"
            )

    def _send_status_notification(self, security_exception):
        """Notify owners when the status changes"""
        try:
            from .tasks import send_security_exception_status_notification

            recipient_emails = []
            for owner in security_exception.owners.all():
                recipient_emails.extend(owner.get_emails())

            if not recipient_emails:
                return

            request = self.context.get("request")
            actor_name = "System"
            if request and getattr(request, "user", None):
                user = request.user
                actor_name = (
                    f"{user.first_name} {user.last_name}".strip()
                    if (user.first_name or user.last_name)
                    else user.email
                )

            exception_id = security_exception.id
            new_status = security_exception.get_status_display()
            transaction.on_commit(
                lambda: send_security_exception_status_notification(
                    exception_id, new_status, actor_name, recipient_emails
                )
            )
        except Exception as e:
            logger.error(
                f"Failed to send SecurityException status notification: {str(e)}"
            )

    class Meta:
        model = SecurityException
        fields = "__all__"
        # Deprecated: approval is handled through validation flows. The field is
        # kept read-only so existing values remain visible without new writes.
        read_only_fields = ["approver"]


class ProducedFromMixin(serializers.Serializer):
    """`produced_from` on any read serializer whose model can be created by automation.

    One indexed query against `ProducedObjectLink`, so adding it to another model costs
    a mixin and nothing else. Answers "where did this record come from?" — the half of
    provenance that a register needs and a forward-only link cannot give.
    """

    produced_from = serializers.SerializerMethodField()

    def get_produced_from(self, obj) -> list[dict]:
        from core.models import ProducedObjectLink

        return [
            link.describe(link.source_object)
            for link in ProducedObjectLink.produced_by(obj)
            # A journey step points at its deliverables, it did not create them.
            if link.source_object is not None
            and not isinstance(link.source_object, PresetJourneyStep)
        ]


class SecurityExceptionReadSerializer(
    ProducedFromMixin, CustomFieldsSerializerMixin, BaseModelSerializer
):
    # Two bases declare FLAGGED_FIELDS and the MRO picks a winner silently. Stating it
    # here means a future change to the base order cannot quietly drop custom-field
    # flagging on this serializer.
    FLAGGED_FIELDS = CustomFieldsSerializerMixin.FLAGGED_FIELDS

    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    owners = FieldsRelatedField(many=True)
    approver = FieldsRelatedField()
    severity = serializers.CharField(source="get_severity_display")
    associated_objects_count = serializers.SerializerMethodField()
    assets = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    validation_flows = ValidationFlowsField()

    def get_associated_objects_count(self, obj):
        """Prefer annotated or prefetched counts to avoid extra DB queries."""
        annotated = getattr(obj, "associated_objects_count", None)
        if annotated is not None:
            return annotated
        try:
            # Uses prefetch cache when available (no extra queries)
            return (
                len(obj.assets.all())
                + len(obj.applied_controls.all())
                + len(obj.vulnerabilities.all())
                + len(obj.risk_scenarios.all())
                + len(obj.requirement_assessments.all())
                + len(obj.evidences.all())
            )
        except Exception:
            # Fallback: perform DB counts
            return (
                obj.assets.count()
                + obj.applied_controls.count()
                + obj.vulnerabilities.count()
                + obj.risk_scenarios.count()
                + obj.requirement_assessments.count()
                + obj.evidences.count()
            )

    class Meta:
        model = SecurityException
        fields = "__all__"


class FindingsAssessmentWriteSerializer(
    CollectionMembershipMixin, AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {
        "authors": "object_assignment",
        "reviewers": "object_review_assignment",
    }

    def validate(self, attrs):
        if hasattr(self, "instance") and self.instance and self.instance.is_locked:
            # If we're unlocking (setting is_locked to False), allow the operation
            if "is_locked" in attrs and attrs["is_locked"] is False:
                return super().validate(attrs)

            # Otherwise, only allow modifying the is_locked field
            locked_fields = [field for field in attrs.keys() if field != "is_locked"]
            if locked_fields:
                raise serializers.ValidationError(
                    f"⚠️ Cannot modify the findings assessment attributes when it is locked. Only the 'Locked' field can be modified."
                )
        return super().validate(attrs)

    def update(self, instance, validated_data):
        # Track old folder before update
        old_folder_id = instance.folder_id
        # Check if status is changing to deprecated
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # Auto-lock when status changes to deprecated
        if old_status != "deprecated" and new_status == "deprecated":
            validated_data["is_locked"] = True

        # If perimeter is being changed, update folder to match the new perimeter's folder
        if "perimeter" in validated_data:
            new_perimeter = validated_data["perimeter"]
            if new_perimeter and new_perimeter.folder:
                validated_data["folder"] = new_perimeter.folder

        with transaction.atomic():
            updated_instance = super().update(instance, validated_data)

            # Cascade folder change to findings
            if old_folder_id != updated_instance.folder_id:
                Finding.objects.filter(findings_assessment=updated_instance).update(
                    folder=updated_instance.folder
                )

        return updated_instance

    class Meta:
        model = FindingsAssessment
        exclude = ["created_at", "updated_at"]


class FindingsAssessmentReadSerializer(AssessmentReadSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    # The audit this binder captures findings for — the way back.
    compliance_assessment = FieldsRelatedField()
    findings_count = serializers.IntegerField(source="findings.count")
    treatment_progress = serializers.IntegerField(read_only=True, default=0)
    evidences = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    validation_flows = ValidationFlowsField()

    class Meta:
        model = FindingsAssessment
        fields = "__all__"


class FindingWriteSerializer(AssignmentNotificationMixin, BaseModelSerializer):
    assignment_notifications = {"owner": "object_assignment"}

    # Reverse M2M (declared on TaskTemplate): DRF does not pick it up from Meta.
    task_templates = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=TaskTemplate.objects.all()
    )

    def validate(self, attrs):
        current_assessment = getattr(self.instance, "findings_assessment", None)
        if current_assessment and current_assessment.is_locked:
            raise serializers.ValidationError(
                "⚠️ Cannot modify the finding when the findings assessment is locked."
            )
        target_assessment = attrs.get("findings_assessment")
        if target_assessment and target_assessment.is_locked:
            raise serializers.ValidationError(
                {
                    "findings_assessment": "⚠️ Cannot attach the finding to a locked findings assessment."
                }
            )
        # Same rule as the findings-binder endpoint, for direct API writes.
        target_requirement_assessment = attrs.get("requirement_assessment")
        if (
            target_requirement_assessment
            and target_requirement_assessment.is_locked
            and target_requirement_assessment
            != getattr(self.instance, "requirement_assessment", None)
        ):
            raise serializers.ValidationError(
                {
                    "requirement_assessment": "⚠️ Cannot bind a finding to a requirement of a locked audit."
                }
            )
        return super().validate(attrs)

    class Meta:
        model = Finding
        exclude = ["created_at", "updated_at"]

    def create(self, validated_data):
        findings_assessment = validated_data.get("findings_assessment")
        if findings_assessment:
            validated_data["folder"] = findings_assessment.folder
        elif not validated_data.get("folder"):
            raise serializers.ValidationError(
                {
                    "folder": "A domain is required for a finding without a findings assessment."
                }
            )
        task_templates = validated_data.pop("task_templates", [])

        finding = super().create(validated_data)
        if task_templates:
            finding.task_templates.set(task_templates)

        return finding

    def update(self, instance, validated_data):
        task_templates = validated_data.pop("task_templates", None)
        reparented = "findings_assessment" in validated_data
        findings_assessment = (
            validated_data["findings_assessment"]
            if reparented
            else instance.findings_assessment
        )
        previous_assessment = instance.findings_assessment

        if findings_assessment:
            # A bound finding lives in its assessment's folder: moving it means
            # detaching it, or moving the assessment.
            if (
                not reparented
                and "folder" in validated_data
                and validated_data["folder"] != instance.folder
            ):
                raise serializers.ValidationError(
                    {
                        "folder": "Detach the finding from its findings assessment to move it to another domain."
                    }
                )
            if findings_assessment.folder != instance.folder:
                self._check_object_perm(
                    instance, "add", folder=findings_assessment.folder
                )
            validated_data["folder"] = findings_assessment.folder

        updated_instance = super().update(instance, validated_data)

        if task_templates is not None:
            updated_instance.task_templates.set(task_templates)

        if previous_assessment and previous_assessment != findings_assessment:
            previous_assessment.upsert_daily_metrics()

        return updated_instance


class FindingReadSerializer(FindingWriteSerializer):
    path = PathField(read_only=True)
    owner = FieldsRelatedField(many=True)
    findings_assessment = FieldsRelatedField(["id", "name", "is_locked"])
    # No standalone page exists for requirement nodes: omit "id" so the
    # generic detail view renders plain text instead of a dead link.
    requirement_node = FieldsRelatedField(["ref_id", "name"])
    # This one does have a page — it is the way back to what raised the finding.
    requirement_assessment = FieldsRelatedField()
    asset = FieldsRelatedField()
    threats = FieldsRelatedField(many=True)
    vulnerabilities = FieldsRelatedField(many=True)
    reference_controls = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(["id", "status", "ref_id"], many=True)
    filtering_labels = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    task_templates = FieldsRelatedField(many=True)
    perimeter = FieldsRelatedField(
        source="findings_assessment.perimeter",
        fields=["id", "name", "folder"],
        allow_null=True,
    )
    folder = FieldsRelatedField()
    severity = serializers.CharField(source="get_severity_display")
    priority = serializers.CharField(source="get_priority_display")

    class Meta:
        model = Finding
        fields = "__all__"


class CommitmentReadSerializer(BaseModelSerializer):
    """The cross-model register: every promise, whoever it is about."""

    folder = FieldsRelatedField()
    committed_by = FieldsRelatedField()
    target = serializers.SerializerMethodField()
    target_type = serializers.SerializerMethodField()
    is_breached = serializers.BooleanField(read_only=True)

    def get_target(self, obj):
        target = obj.target
        if target is None:
            return None
        return {"id": str(target.id), "str": str(target)}

    def get_target_type(self, obj):
        return obj.content_type.model

    class Meta:
        model = Commitment
        exclude = ["content_type", "object_id"]


class PresetReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    has_gates = serializers.SerializerMethodField()
    for_projects = serializers.BooleanField(read_only=True)
    is_user_authored = serializers.SerializerMethodField()
    scaffolded_objects = serializers.SerializerMethodField()

    class Meta:
        model = Preset
        fields = [
            "id",
            "name",
            "description",
            "urn",
            "ref_id",
            "version",
            "provider",
            "translations",
            "profile",
            "feature_flags",
            "dependencies",
            "folder",
            "is_user_authored",
            "scaffolded_objects",
            "has_gates",
            "for_projects",
            "created_at",
            "updated_at",
        ]

    def get_is_user_authored(self, obj) -> bool:
        return obj.urn is None

    def get_has_gates(self, obj) -> bool:
        return bool(obj.gates)

    def get_scaffolded_objects(self, obj):
        items = obj.scaffolded_objects or []
        if not items:
            return []
        from collections import Counter

        counts = Counter(item.get("type") for item in items if item.get("type"))
        return [{"type": t, "count": c} for t, c in counts.items()]


class PresetWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Preset
        fields = [
            "name",
            "description",
            "folder",
            "translations",
            "profile",
            "feature_flags",
            "dependencies",
            "scaffolded_objects",
            "steps",
        ]


class PresetJourneyStepReadSerializer(BaseModelSerializer):
    deliverables = serializers.SerializerMethodField()
    approval = serializers.SerializerMethodField()

    def get_approval(self, obj) -> dict | None:
        """The last approval asked for a gate. Its status only, for who may not view
        the request."""
        flow = obj.validation_flow
        if flow is None:
            return None
        if flow.pk not in self._viewable_ids(ValidationFlow):
            return {"status": flow.status}
        # Who brought it to this status: a revocation is not the approval's decision.
        event = None
        if flow.status != ValidationFlow.Status.SUBMITTED:
            event = flow.events.filter(event_type=flow.status).first()
        actor = event and event.event_actor
        return {
            "status": flow.status,
            "id": str(flow.pk),
            "ref_id": flow.ref_id,
            "requester": str(flow.requester) if flow.requester else None,
            "validation_deadline": flow.validation_deadline,
            "current_approvers": flow.current_approvers,
            "decided_by": str(actor) if actor else None,
            "decided_at": event.created_at if event else None,
        }

    def get_deliverables(self, obj) -> list[dict]:
        """Objects linked to the step, the ones the caller may view."""
        request = self.context.get("request")
        if request is None:
            return []
        links = [(link, link.target_object) for link in obj.produced_links.all()]
        return [
            link.describe(produced)
            for link, produced in links
            if produced is not None
            and RoleAssignment.is_object_readable(
                request.user, type(produced), produced.pk
            )
        ]

    title = serializers.CharField(source="get_title_translated")
    description = serializers.CharField(
        source="get_description_translated", allow_blank=True
    )
    phase = serializers.CharField(source="get_phase_translated", allow_blank=True)

    class Meta:
        model = PresetJourneyStep
        exclude = ["translations", "validation_flow", "approvers_fixed"]


class GateSignOffReadSerializer(PresetJourneyStepReadSerializer):
    """A gate as the page of an asset it signs off shows it."""

    project = FieldsRelatedField(source="journey.project")

    class Meta:
        model = PresetJourneyStep
        fields = [
            "id",
            "title",
            "phase",
            "status",
            "completed_at",
            "approval",
            "project",
        ]


class PresetJourneyStepWriteSerializer(BaseModelSerializer):
    class Meta:
        model = PresetJourneyStep
        fields = ["status", "notes", "target_ref"]

    def validate_status(self, value):
        # Only the asset's tier makes a step not applicable.
        if value == PresetJourneyStep.Status.NOT_APPLICABLE != self.instance.status:
            raise serializers.ValidationError("Set by the asset's security tier.")
        return value

    def _manages_domain(self, step) -> bool:
        """What sets domain managers apart from analysts, who can edit steps too."""
        return RoleAssignment.is_access_allowed(
            user=self.context["request"].user,
            perm=Permission.objects.get(codename="change_folder"),
            folder=step.journey.folder,
        )

    def _check_gate(self, step, flow, validated_data):
        """Only an approval completes a gate; only administrators skip it, and domain
        managers may undo that."""
        Status = PresetJourneyStep.Status
        if validated_data.get("status") == step.status:
            # Forms send it back: who completed the step, and when, must not change.
            del validated_data["status"]
        new_status = validated_data.get("status")
        is_admin = self.context["request"].user.is_admin()
        if step.status == Status.SKIPPED and not is_admin:
            if validated_data.get("notes", step.notes) != step.notes:
                raise PermissionDenied({"notes": "journeyGateSkipAdminOnly"})
            if new_status and not self._manages_domain(step):
                raise PermissionDenied({"status": "journeyGateUndoSkipNotAllowed"})
        if not new_status:
            return
        if (
            step.status == Status.DONE
            and flow
            and flow.status == ValidationFlow.Status.ACCEPTED
        ):
            raise serializers.ValidationError({"status": "journeyGateApproved"})
        if new_status == Status.DONE:
            raise serializers.ValidationError({"status": "journeyGateNeedsApproval"})
        if new_status == Status.SKIPPED:
            if not is_admin:
                raise PermissionDenied({"status": "journeyGateSkipAdminOnly"})
            if not validated_data.get("notes", "").strip():
                raise serializers.ValidationError(
                    {"notes": "journeyGateSkipReasonRequired"}
                )
        elif flow and flow.is_open:
            raise serializers.ValidationError({"status": "journeyGateAwaitingApproval"})

    def update(self, instance, validated_data):
        from core import gates

        if instance.kind != PresetJourneyStep.Kind.GATE:
            return self._update(instance, validated_data)
        with transaction.atomic():
            step = next(
                iter(gates.lock(PresetJourneyStep.objects.filter(pk=instance.pk))), None
            )
            if step is None:
                raise NotFound()
            flow = step.validation_flow
            self._check_gate(step, flow, validated_data)
            step = self._update(step, validated_data)
            if (
                step.status == PresetJourneyStep.Status.SKIPPED
                and flow
                and flow.is_open
            ):
                # Nobody has to answer any more.
                flow.close_unanswered(ValidationFlow.Status.DROPPED)
        return step

    def _update(self, instance, validated_data):
        if "status" in validated_data:
            new_status = validated_data["status"]
            if new_status in (
                PresetJourneyStep.Status.DONE,
                PresetJourneyStep.Status.SKIPPED,
            ):
                validated_data["completed_at"] = timezone.now()
                validated_data["completed_by"] = self.context["request"].user
            elif new_status == PresetJourneyStep.Status.NOT_STARTED:
                validated_data["completed_at"] = None
                validated_data["completed_by"] = None

        with transaction.atomic():
            journey = instance.journey
            update_fields = ["updated_at"]
            # Sync target_ref change to parent journey's object_refs
            if "target_ref" in validated_data:
                new_ref = validated_data["target_ref"]
                object_refs = dict(journey.object_refs or {})
                if new_ref:
                    object_refs[instance.key] = new_ref
                else:
                    object_refs.pop(instance.key, None)
                journey.object_refs = object_refs
                update_fields.append("object_refs")
            # Bump journey.updated_at on every step edit so the catalog's
            # "recently active" list surfaces it.
            journey.save(update_fields=update_fields)

            return super().update(instance, validated_data)


class PresetJourneyReadSerializer(BaseModelSerializer):
    steps = PresetJourneyStepReadSerializer(many=True, read_only=True)
    folder = FieldsRelatedField()
    preset = FieldsRelatedField(["id", "name", "urn", "version"])
    applied_by = FieldsRelatedField(["id", "email"])
    project = FieldsRelatedField()
    latest_version = serializers.SerializerMethodField()

    class Meta:
        model = PresetJourney
        fields = "__all__"

    def get_latest_version(self, obj):
        if not obj.preset:
            return obj.applied_version
        if obj.preset.urn:
            # The Preset row can lag behind a newer stored library; `upgrade`
            # upserts from it, so the badge must look at the same source.
            # Cached on the shared root context so a list costs one query per
            # distinct URN rather than one per journey.
            cache = self.context.setdefault("_stored_versions", {})
            if obj.preset.urn not in cache:
                cache[obj.preset.urn] = (
                    StoredLibrary.objects.filter(urn=obj.preset.urn)
                    .order_by("-version")
                    .values_list("version", flat=True)
                    .first()
                )
            stored_version = cache[obj.preset.urn]
            if stored_version:
                return max(stored_version, obj.preset.version)
        return obj.preset.version


class PresetJourneyWriteSerializer(BaseModelSerializer):
    class Meta:
        model = PresetJourney
        fields = ["name", "description"]


class QuickStartSerializer(serializers.Serializer):
    folder = serializers.UUIDField(required=False)
    audit_name = serializers.CharField()
    framework = serializers.CharField()
    create_risk_assessment = serializers.BooleanField()
    risk_assessment_name = serializers.CharField(required=False)
    risk_matrix = serializers.CharField(required=False)

    def save(self, **kwargs):
        return self.create(self.validated_data)

    def create(self, validated_data):
        folder = Folder.objects.filter(
            content_type=Folder.ContentType.DOMAIN,
            name="Starter",
        ).first()
        if not folder:
            folder_data = {
                "content_type": Folder.ContentType.DOMAIN,
                "name": "Starter",
                "create_iam_groups": True,
            }
            folder_serializer = FolderWriteSerializer(
                data=folder_data, context=self.context
            )
            if not folder_serializer.is_valid(raise_exception=True):
                return None
            folder = folder_serializer.save()
            Folder.create_default_ug_and_ra(folder)

        perimeter_data = {
            "folder": folder.id,
            "name": "Starter",
        }
        perimeter = Perimeter.objects.filter(**perimeter_data).first()
        if not perimeter:
            perimeter_serializer = PerimeterWriteSerializer(
                data=perimeter_data, context=self.context
            )
            if not perimeter_serializer.is_valid(raise_exception=True):
                return None
            perimeter = perimeter_serializer.save()

        framework_lib_urn = validated_data["framework"]
        if not LoadedLibrary.objects.filter(urn=framework_lib_urn).exists():
            framework_stored_lib = StoredLibrary.objects.get(urn=framework_lib_urn)
            try:
                framework_stored_lib.load()
            except Exception as e:
                logger.error(e)
                raise serializers.ValidationError(
                    {"error": "Could not load the selected framework library"}
                )
        framework_lib = LoadedLibrary.objects.get(urn=framework_lib_urn)
        framework = Framework.objects.get(library=framework_lib)
        compliance_assessment_data = {
            "folder": folder.id,
            "perimeter": perimeter.id,
            "framework": framework.id,
            "name": validated_data["audit_name"],
        }
        compliance_asssessment_serializer = ComplianceAssessmentWriteSerializer(
            data=compliance_assessment_data, context=self.context
        )
        if not compliance_asssessment_serializer.is_valid(raise_exception=True):
            return None
        audit = compliance_asssessment_serializer.save()
        audit.create_requirement_assessments()

        created_objects = {
            "folder": FolderReadSerializer(folder).data,
            "perimeter": PerimeterReadSerializer(perimeter).data,
            "complianceassessment": ComplianceAssessmentReadSerializer(
                audit, context=self.context
            ).data,
        }

        if not validated_data["create_risk_assessment"]:
            return created_objects

        matrix_lib_urn = validated_data["risk_matrix"]
        if not LoadedLibrary.objects.filter(urn=matrix_lib_urn).exists():
            matrix_stored_lib = StoredLibrary.objects.get(urn=matrix_lib_urn)
            try:
                matrix_stored_lib.load()
            except Exception as e:
                logger.error(e)
                raise serializers.ValidationError(
                    {"error": "Could not load the selected risk matrix library"}
                )
        matrix_lib = LoadedLibrary.objects.get(urn=matrix_lib_urn)
        matrix = RiskMatrix.objects.get(library=matrix_lib)

        risk_assessment_data = {
            "folder": folder.id,
            "perimeter": perimeter.id,
            "risk_matrix": matrix.id,
            "name": validated_data["risk_assessment_name"],
        }
        risk_asssessment_serializer = RiskAssessmentWriteSerializer(
            data=risk_assessment_data, context=self.context
        )
        if not risk_asssessment_serializer.is_valid(raise_exception=True):
            return created_objects
        risk_assessment = risk_asssessment_serializer.save()
        created_objects["riskassessment"] = RiskAssessmentReadSerializer(
            risk_assessment
        ).data

        return created_objects


class TimelineEntryWriteSerializer(BaseModelSerializer):
    class Meta:
        model = TimelineEntry
        exclude = ["created_at", "updated_at"]


class TimelineEntryReadSerializer(TimelineEntryWriteSerializer):
    path = PathField(read_only=True)
    str = serializers.CharField(source="__str__", read_only=True)
    author = FieldsRelatedField()
    folder = FieldsRelatedField()
    incident = FieldsRelatedField()
    evidences = FieldsRelatedField(many=True)

    class Meta:
        model = TimelineEntry
        exclude = []


class CommentWriteSerializer(BaseModelSerializer):
    PARENT_FIELDS = Comment.PARENT_FIELDS

    def validate(self, data):
        data = super().validate(data)
        if self.instance is None:
            parent_count = sum(1 for f in self.PARENT_FIELDS if data.get(f) is not None)
            if parent_count != 1:
                raise serializers.ValidationError(
                    f"Exactly one parent ({', '.join(self.PARENT_FIELDS)}) must be set."
                )
        else:
            for field_name in self.PARENT_FIELDS:
                if field_name in data:
                    self._ensure_immutable(field_name, data[field_name])
        return data

    def create(self, validated_data):
        # Resolve folder from the parent object so the RBAC check in
        # BaseModelSerializer.create() uses the correct folder instead
        # of falling back to root (which auditees cannot access).
        for field_name in self.PARENT_FIELDS:
            parent_obj = validated_data.get(field_name)
            if parent_obj is not None:
                validated_data["folder"] = parent_obj.folder
                break
        return super().create(validated_data)

    class Meta:
        model = Comment
        exclude = ["created_at", "updated_at", "is_tainted", "author", "folder"]


class CommentReadSerializer(CommentWriteSerializer):
    str = serializers.CharField(source="__str__")
    author = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    folder = FieldsRelatedField()
    requirement_assessment = FieldsRelatedField()
    risk_scenario = FieldsRelatedField()
    applied_control = FieldsRelatedField()
    finding = FieldsRelatedField()

    class Meta:
        model = Comment
        fields = "__all__"


class IncidentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Incident
        exclude = ["created_at", "updated_at"]

    def validate(self, attrs):
        # Merge with existing instance values for partial updates
        occurred_at = attrs.get(
            "occurred_at", getattr(self.instance, "occurred_at", None)
        )
        reported_at = attrs.get(
            "reported_at", getattr(self.instance, "reported_at", None)
        )
        resolved_at = attrs.get(
            "resolved_at", getattr(self.instance, "resolved_at", None)
        )

        if occurred_at and reported_at and reported_at < occurred_at:
            raise serializers.ValidationError(
                {"reported_at": "Reported date cannot be before occurrence date."}
            )
        if resolved_at and occurred_at and resolved_at < occurred_at:
            raise serializers.ValidationError(
                {"resolved_at": "Resolution date cannot be before occurrence date."}
            )

        # NIS2 deadlines are clocked from awareness (reported_at)
        aware = (
            reported_at
            if self.instance is not None or "reported_at" in attrs
            else timezone.now()
        )
        if (
            attrs.get(
                "nis2_significant", getattr(self.instance, "nis2_significant", None)
            )
            and not aware
        ):
            raise serializers.ValidationError(
                {"reported_at": "Reported date is required for a significant incident."}
            )
        # a sent date marks its stage done and silences its reminders
        for field in (
            "nis2_early_warning_at",
            "nis2_notification_at",
            "nis2_final_report_at",
        ):
            sent = attrs.get(field, getattr(self.instance, field, None))
            if not sent:
                continue
            if sent > timezone.now():
                raise serializers.ValidationError(
                    {field: "Sent date cannot be in the future."}
                )
            if aware and sent < aware:
                raise serializers.ValidationError(
                    {field: "Sent date cannot be before reported date."}
                )

        return super().validate(attrs)

    def create(self, validated_data):
        owner_data = validated_data.get("owners", [])
        incident = super().create(validated_data)

        # Notify newly assigned owners
        if owner_data:
            self._send_assignment_notifications(
                incident, [actor.id for actor in owner_data]
            )

        return incident

    def update(self, instance, validated_data):
        old_folder_id = instance.folder_id
        old_owner_ids = set(instance.owners.values_list("id", flat=True))
        with transaction.atomic():
            updated_instance = super().update(instance, validated_data)
            if old_folder_id != updated_instance.folder_id:
                TimelineEntry.objects.filter(incident=updated_instance).update(
                    folder=updated_instance.folder
                )

        # Notify only newly assigned owners
        new_owner_ids = set(updated_instance.owners.values_list("id", flat=True))
        newly_assigned_ids = new_owner_ids - old_owner_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(
                updated_instance, list(newly_assigned_ids)
            )

        return updated_instance

    def _send_assignment_notifications(self, incident, owner_ids):
        """Send assignment notifications to the specified owners"""
        if not owner_ids:
            return

        try:
            from .tasks import send_incident_assignment_notification

            # Pass IDs, not addresses: the task resolves recipients from the owners
            # the incident still has when it runs. Defer until the transaction
            # commits, so a rollback doesn't send spurious notifications.
            incident_id = incident.id
            owner_ids = [str(owner_id) for owner_id in owner_ids]
            transaction.on_commit(
                lambda: send_incident_assignment_notification(incident_id, owner_ids),
                robust=True,
            )
        except Exception as e:
            logger.error("Failed to send Incident assignment notification", error=e)


class IncidentReadSerializer(IncidentWriteSerializer):
    path = PathField(read_only=True)
    threats = FieldsRelatedField(many=True)
    owners = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    vulnerabilities = FieldsRelatedField(many=True)
    qualifications = FieldsRelatedField(many=True)
    entities = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    task_templates = FieldsRelatedField(many=True)
    risk_scenarios = FieldsRelatedField(many=True)
    severity = serializers.CharField(source="get_severity_display", read_only=True)
    status = serializers.CharField(source="get_status_display", read_only=True)
    status_code = serializers.CharField(source="status", read_only=True)
    detection = serializers.CharField(source="get_detection_display", read_only=True)
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    nis2_deadlines = serializers.ListField(read_only=True)

    class Meta:
        model = Incident
        fields = "__all__"

    def get_timeline_entries(self, obj):
        """Returns a serialized list of timeline entries related to the incident."""
        return TimelineEntryReadSerializer(obj.timeline_entries.all(), many=True).data


class TaskTemplateReadSerializer(CommitmentSerializerMixin, BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    incidents = FieldsRelatedField(many=True)
    evidences = FieldsRelatedField(many=True)
    assets = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    compliance_assessments = FieldsRelatedField(many=True)
    requirement_assessments = FieldsRelatedField(many=True)
    risk_assessments = FieldsRelatedField(many=True)
    assigned_to = FieldsRelatedField(many=True)
    findings_assessment = FieldsRelatedField(many=True)
    findings = FieldsRelatedField(many=True)
    vulnerabilities = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)

    next_occurrence = serializers.ReadOnlyField(source="get_next_occurrence")
    last_occurrence_status = serializers.ReadOnlyField(
        source="get_last_occurrence_status"
    )
    next_occurrence_status = serializers.ReadOnlyField(
        source="get_next_occurrence_status"
    )

    # Expose task_node fields directly
    status = serializers.SerializerMethodField()
    observation = serializers.SerializerMethodField()

    class Meta:
        model = TaskTemplate
        # The schedule is exposed so the UI can render the cadence in words; it is
        # not shown raw anywhere, detailViewFields decides what the table renders.
        fields = "__all__"

    def get_task_node(self, obj):
        """
        Helper to fetch the related TaskNode for non-recurrent templates.
        Cached on the instance since both get_status and get_observation call this.
        """
        if not hasattr(obj, "_cached_task_node"):
            obj._cached_task_node = (
                None
                if obj.is_recurrent
                else TaskNode.objects.filter(task_template=obj)
                .order_by("due_date")
                .first()
            )
        return obj._cached_task_node

    # Resolved in the list/retrieve queryset; None there is a real answer, so it
    # cannot double as "not annotated".
    _NOT_ANNOTATED = object()

    def get_status(self, obj):
        annotated = getattr(obj, "one_time_status", self._NOT_ANNOTATED)
        if annotated is not self._NOT_ANNOTATED:
            return None if obj.is_recurrent else annotated
        task_node = self.get_task_node(obj)
        return task_node.status if task_node else None

    def get_observation(self, obj):
        annotated = getattr(obj, "one_time_observation", self._NOT_ANNOTATED)
        if annotated is not self._NOT_ANNOTATED:
            # A null observation on an existing node is not the same answer as no
            # node at all. TaskNode.status is non-nullable, so its annotation being
            # None is what tells the two apart.
            no_occurrence = getattr(obj, "one_time_status", None) is None
            if obj.is_recurrent or no_occurrence:
                return ""
            return annotated
        task_node = self.get_task_node(obj)
        return task_node.observation if task_node else ""


class TaskTemplateWriteSerializer(CommitmentSerializerMixin, BaseModelSerializer):
    status = serializers.CharField(required=False)
    observation = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    objectives = serializers.PrimaryKeyRelatedField(
        queryset=OrganisationObjective.objects.all(),
        many=True,
        required=False,
    )
    incidents = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Incident.objects.all()
    )

    class Meta:
        model = TaskTemplate
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not instance.is_recurrent:
            task_node = (
                TaskNode.objects.filter(task_template=instance)
                .order_by("due_date")
                .first()
            )
            if task_node:
                data["status"] = task_node.status
                data["observation"] = task_node.observation
            else:
                data["status"] = None
                data["observation"] = ""
        return data

    def validate(self, attrs):
        return self.validate_commitment(super().validate(attrs))

    def create(self, validated_data):
        assigned_to_data = validated_data.get("assigned_to", [])
        user = self.context["request"].user
        if user.is_third_party and not assigned_to_data:
            validated_data["assigned_to"] = [user.actor]
        commitment_data = dict(validated_data)
        self.pop_commitment(validated_data)
        incidents = validated_data.pop("incidents", [])
        tasknode_data = self._extract_tasknode_fields(validated_data)
        with transaction.atomic():
            instance = super().create(validated_data)
            self._sync_task_node(instance, tasknode_data, False, instance.is_recurrent)
            if incidents:
                instance.incidents.set(incidents)

        # Send notification to newly assigned users
        if assigned_to_data:
            self._send_assignment_notifications(
                instance, [actor.id for actor in assigned_to_data]
            )

        # A recurrent template is a definition, not one promise; the mixin drops the
        # fields for it on update, but on create there is no instance to check yet.
        if not instance.is_recurrent:
            self.apply_commitment(instance, commitment_data)

        return instance

    def update(self, instance, validated_data):
        # Track old assigned users before update
        old_assigned_ids = set(instance.assigned_to.values_list("id", flat=True))
        commitment_data = dict(validated_data)
        self.pop_commitment(validated_data)

        # Track old folder before update
        old_folder_id = instance.folder_id

        was_recurrent = instance.is_recurrent  # Store the previous state
        tasknode_data = self._extract_tasknode_fields(validated_data)
        incidents = validated_data.pop("incidents", None)

        with transaction.atomic():
            instance = super().update(instance, validated_data)
            now_recurrent = instance.is_recurrent
            self._sync_task_node(instance, tasknode_data, was_recurrent, now_recurrent)
            if incidents is not None:
                instance.incidents.set(incidents)

            # Update all TaskNodes' folder if the TaskTemplate's folder changed
            if old_folder_id != instance.folder_id:
                TaskNode.objects.filter(task_template=instance).update(
                    folder=instance.folder
                )
                # A commitment is only ever as visible as the object it is about.
                instance.commitments.update(folder=instance.folder)

            # Inside the block: the template and its promise move together.
            self.apply_commitment(instance, commitment_data)

        # Get new assigned users after update
        new_assigned_ids = set(instance.assigned_to.values_list("id", flat=True))

        # Send notifications only to newly assigned users
        newly_assigned_ids = new_assigned_ids - old_assigned_ids
        if newly_assigned_ids:
            self._send_assignment_notifications(instance, list(newly_assigned_ids))

        return instance

    def _send_assignment_notifications(self, task_template, actor_ids):
        """Send assignment notifications to the specified actors"""
        if not actor_ids:
            return

        try:
            from core.models import Actor
            from .tasks import send_task_template_assignment_notification

            assigned_actors = Actor.objects.filter(id__in=actor_ids)
            assigned_emails = []
            for actor in assigned_actors:
                assigned_emails.extend(actor.get_emails())

            if assigned_emails:
                send_task_template_assignment_notification(
                    task_template.id, assigned_emails
                )
        except Exception as e:
            logger.error(
                f"Failed to send TaskTemplate assignment notification: {str(e)}"
            )

    def _extract_tasknode_fields(self, validated_data):
        """
        Separate the TaskNode-specific fields from validated_data.
        """
        return {
            "status": validated_data.pop("status", None),
            "observation": validated_data.pop("observation", None),
        }

    def _sync_task_node(
        self, task_template, tasknode_data, was_recurrent, now_recurrent
    ):
        """
        Synchronize or create the TaskNode linked to a non-recurrent TaskTemplate.
        """
        if now_recurrent:
            return  # Only sync for non-recurrent templates

        task_nodes = TaskNode.objects.filter(task_template=task_template)
        if was_recurrent:
            # Was recurrent, now non-recurrent: must clean
            task_nodes.delete()
            task_node = TaskNode.objects.create(
                task_template=task_template,
                due_date=task_template.task_date,
                scheduled_date=task_template.task_date,
                folder=task_template.folder,
            )
        else:
            # Was already non-recurrent: reuse if possible
            if task_nodes.count() == 1:
                task_node = task_nodes.first()
            else:
                task_nodes.delete()
                task_node = TaskNode.objects.create(
                    task_template=task_template,
                    due_date=task_template.task_date,
                    scheduled_date=task_template.task_date,
                    folder=task_template.folder,
                )

        task_node.to_delete = False
        task_node.due_date = task_template.task_date
        task_node.scheduled_date = task_template.task_date
        if tasknode_data.get("status") is not None:
            task_node.status = tasknode_data["status"]
        if tasknode_data.get("observation") is not None:
            task_node.observation = tasknode_data["observation"]
        task_node.save()


class TaskNodeReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    task_template = FieldsRelatedField(["folder", "id", "description"])
    folder = FieldsRelatedField()
    name = serializers.SerializerMethodField()
    # Named through the template, like the fields below: the masking of related
    # objects cannot resolve the node's `assigned_to` property to a model.
    assigned_to = FieldsRelatedField(many=True, source="task_template.assigned_to")
    evidences = FieldsRelatedField(["folder", "id"], many=True)
    is_recurrent = serializers.BooleanField(source="task_template.is_recurrent")
    # These read off the template. The model exposes them as properties returning
    # `.all()`, and DRF calls `.all()` again on whatever it gets — on a QuerySet that
    # clones and discards the prefetched rows, costing a query per node per field.
    # Naming the manager instead lets the second `.all()` hit the prefetch cache.
    expected_evidence = FieldsRelatedField(
        ["folder", "id"], many=True, source="task_template.evidences"
    )
    evidence_reviewed = serializers.SerializerMethodField()
    evidence_revisions_map = serializers.SerializerMethodField()
    applied_controls = FieldsRelatedField(
        ["folder", "id"], many=True, source="task_template.applied_controls"
    )
    compliance_assessments = FieldsRelatedField(
        ["folder", "id"], many=True, source="task_template.compliance_assessments"
    )
    assets = FieldsRelatedField(
        ["folder", "id"], many=True, source="task_template.assets"
    )
    risk_assessments = FieldsRelatedField(
        ["folder", "id"], many=True, source="task_template.risk_assessments"
    )
    findings_assessment = FieldsRelatedField(
        ["folder", "id"], many=True, source="task_template.findings_assessment"
    )

    def get_name(self, obj):
        return obj.task_template.name if obj.task_template else ""

    def get_evidence_reviewed(self, obj):
        """Which expected evidences this occurrence has a file for.

        Read from the occurrence's own revisions, the same source as
        get_evidence_revisions_map below. The evidence's *latest* revision is
        the wrong question: expected_evidence is the template's list, shared by
        every occurrence, so February filing v2 used to un-tick January, and a
        revision filed by anything other than an occurrence (a workflow
        collecting the file, say) used to un-tick whoever had answered.
        """
        expected = {evidence.id for evidence in obj.expected_evidence}
        reviewed = []
        # An occurrence may hold several revisions of one evidence; the tick is
        # per evidence, so report each at most once.
        for revision in obj.evidence_revisions.all():
            if (
                revision.evidence_id in expected
                and revision.evidence_id not in reviewed
            ):
                reviewed.append(revision.evidence_id)
        return reviewed

    def get_evidence_revisions_map(self, obj):
        """Returns a mapping of evidence ID to revision ID for this task node"""
        expected = {evidence.id for evidence in obj.expected_evidence}
        evidence_revisions = {}
        # Walking the node's own revisions costs one prefetched list; querying per
        # expected evidence cost a query each. setdefault keeps the first match, as
        # the per-evidence .first() did.
        for revision in obj.evidence_revisions.all():
            if revision.evidence_id in expected:
                evidence_revisions.setdefault(
                    str(revision.evidence_id), str(revision.id)
                )
        return evidence_revisions

    class Meta:
        model = TaskNode
        exclude = ["to_delete"]


class TaskNodeWriteSerializer(BaseModelSerializer):
    class Meta:
        model = TaskNode
        exclude = ["task_template", "evidences", "scheduled_date"]

    def validate_due_date(self, value):
        if self.instance and value:
            exists = (
                TaskNode.objects.filter(
                    task_template=self.instance.task_template,
                    due_date=value,
                )
                .exclude(pk=self.instance.pk)
                .exists()
            )
            if exists:
                raise serializers.ValidationError("taskNodeDuplicateDueDate")
        return value


class TerminologyReadSerializer(BaseModelSerializer):
    field_path = serializers.CharField(source="get_field_path_display", read_only=True)
    translated_name = serializers.CharField(source="get_name_translated")

    class Meta:
        model = Terminology
        exclude = ["folder"]


class TerminologyWriteSerializer(BaseModelSerializer):
    # Built-in terminologies are seeded at startup: not renamable, but restylable.
    BUILTIN_EDITABLE_FIELDS = {"is_visible", "hexcolor", "order"}
    builtin = serializers.BooleanField(read_only=True)

    def validate_field_path(self, value):
        # Objects keep pointing at the term; under another path they fail limit_choices_to on save.
        term = self.instance
        if (
            term
            and value != term.field_path
            and any(
                rel.related_model._base_manager.filter(
                    **{rel.field.name: term}
                ).exists()
                for rel in term._meta.related_objects
            )
        ):
            raise serializers.ValidationError(
                "This term is in use and cannot move to another field."
            )
        return value

    def update(self, instance, validated_data):
        new_path = validated_data.get("field_path")
        if new_path and new_path != instance.field_path:
            validated_data["order"] = Terminology.next_order(new_path)
        return super().update(instance, validated_data)

    class Meta:
        model = Terminology
        exclude = ["folder"]


class ClassificationLevelReadSerializer(BaseModelSerializer):
    object_classification = FieldsRelatedField()
    label = serializers.ReadOnlyField()

    class Meta:
        model = ClassificationLevel
        exclude = ["folder"]


class ClassificationLevelWriteSerializer(BaseModelSerializer):
    # Same as terminologies: built-in levels can only be shown/hidden.
    BUILTIN_EDITABLE_FIELDS = {"is_visible"}
    builtin = serializers.BooleanField(read_only=True)

    class Meta:
        model = ClassificationLevel
        exclude = ["folder"]


class ObjectClassificationReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    levels = ClassificationLevelReadSerializer(many=True, read_only=True)

    class Meta:
        model = ObjectClassification
        fields = "__all__"


class ObjectClassificationWriteSerializer(BaseModelSerializer):
    # Built-in classifications (e.g. TLP) can only be shown/hidden.
    BUILTIN_EDITABLE_FIELDS = {"is_visible"}
    builtin = serializers.BooleanField(read_only=True)

    class Meta:
        model = ObjectClassification
        exclude = ["folder"]


class StageApproverInputSerializer(serializers.Serializer):
    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )
    team = serializers.PrimaryKeyRelatedField(
        queryset=Team.objects.all(), required=False, allow_null=True
    )

    def validate(self, attrs):
        if bool(attrs.get("user")) == bool(attrs.get("team")):
            raise serializers.ValidationError("validationApproverUserOrTeam")
        return attrs


class StageInputSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    mode = serializers.ChoiceField(
        choices=ValidationStage.Mode.choices, default=ValidationStage.Mode.ANY
    )
    approvers = StageApproverInputSerializer(many=True, allow_empty=False)


class StageApproverReadSerializer(serializers.ModelSerializer):
    user = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    team = FieldsRelatedField()
    decided_by = FieldsRelatedField(["id", "email", "first_name", "last_name"])

    class Meta:
        model = StageApprover
        fields = ["id", "user", "team", "decision", "decided_by", "decided_at"]


class ValidationStageReadSerializer(serializers.ModelSerializer):
    approvers = StageApproverReadSerializer(many=True, read_only=True)

    class Meta:
        model = ValidationStage
        fields = ["id", "order", "name", "mode", "status", "approvers"]


class ValidationFlowWriteSerializer(BaseModelSerializer):
    ALLOWED_STATUS_TRANSITIONS = {
        ValidationFlow.Status.SUBMITTED: {
            ValidationFlow.Status.ACCEPTED,
            ValidationFlow.Status.REJECTED,
            ValidationFlow.Status.CHANGE_REQUESTED,
            ValidationFlow.Status.DROPPED,
        },
        ValidationFlow.Status.ACCEPTED: {ValidationFlow.Status.REVOKED},
        ValidationFlow.Status.CHANGE_REQUESTED: {
            ValidationFlow.Status.SUBMITTED,
            ValidationFlow.Status.DROPPED,
        },
    }

    ref_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    event_notes = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )

    stages = StageInputSerializer(many=True, required=False, write_only=True)
    # The stage a decision was made for: refused once the flow has moved on.
    stage = serializers.UUIDField(required=False, write_only=True)

    def get_fields(self):
        fields = super().get_fields()
        for name in ValidationFlow.ITEM_TYPES:
            fields[name] = serializers.PrimaryKeyRelatedField(
                many=True,
                required=False,
                write_only=True,
                queryset=ValidationFlow.item_queryset(name),
            )
        return fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for name in ValidationFlow.ITEM_TYPES:
            data[name] = [
                str(pk)
                for pk in instance.get_items(name)
                .filter(pk__in=self._viewable_ids(ValidationFlow.item_model(name)))
                .values_list("pk", flat=True)
            ]
        data["stages"] = [
            {
                "name": stage.name,
                "mode": stage.mode,
                "approvers": [
                    {
                        "user": str(row.user_id) if row.user_id else None,
                        "team": str(row.team_id) if row.team_id else None,
                    }
                    for row in stage.approvers.all()
                    if row.user_id or row.team_id
                ],
            }
            for stage in instance.stages.all()
        ]
        return data

    @staticmethod
    def _pop_items(validated_data):
        return {
            name: validated_data.pop(name)
            for name in ValidationFlow.ITEM_TYPES
            if name in validated_data
        }

    def _set_items(self, instance, items):
        """Links the user cannot see are kept: they could not have sent them back."""
        for name, objects in items.items():
            hidden = instance.get_items(name).exclude(
                pk__in=self._viewable_ids(ValidationFlow.item_model(name))
            )
            instance.set_items(name, [*objects, *hidden])

    def validate_stages(self, stages):
        if not stages:
            raise serializers.ValidationError("validationStageRequired")
        # Forms send them back untouched: an approver who left must not block the edit.
        if self.instance and self._same_stages(self.instance, stages):
            return stages
        reuse_allowed = general_setting_is_enabled("allow_same_validation_approver")
        seen = set()
        signatures = []
        for stage in stages:
            users = [a["user"] for a in stage["approvers"] if a.get("user")]
            teams = [a["team"] for a in stage["approvers"] if a.get("team")]
            if len(set(users)) < len(users) or len(set(teams)) < len(teams):
                raise serializers.ValidationError("validationDuplicateApprover")
            if not reuse_allowed and seen & set(users):
                raise serializers.ValidationError("validationApproverOnSeveralStages")
            seen |= set(users)
            self._refuse_requester(users)
            kept = self._current_approver_ids()
            for model, chosen in ((User, users), (Team, teams)):
                new = {obj.pk for obj in chosen} - kept - {self._user.pk}
                if (
                    new
                    and not self.context.get("approvers_fixed")
                    and new - set(self._viewable_ids(model))
                ):
                    raise PermissionDenied({"stages": "validationApproverNotVisible"})
            members = [
                {user.pk for user in team.get_users() if user.is_active}
                for team in teams
            ]
            if not all(members):
                raise serializers.ValidationError("validationEmptyTeam")
            groups = [{user.pk} if user.is_active else set() for user in users] + [
                people - self._barred_requester() for people in members
            ]
            if not any(groups):
                raise serializers.ValidationError("validationNobodyCanApprove")
            if stage.get("mode") == ValidationStage.Mode.ALL:
                if not enough_people(groups):
                    raise serializers.ValidationError("validationNotEnoughApprovers")
                signatures += groups
            else:
                signatures.append(set().union(*groups))
        if len(stages) > 1 and not reuse_allowed and not enough_people(signatures):
            raise serializers.ValidationError("validationNotEnoughPeopleForStages")
        return stages

    @property
    def _user(self):
        return self.context["request"].user

    def _current_approver_ids(self) -> set:
        if self.instance is None:
            return set()
        rows = StageApprover.objects.filter(stage__validation_flow=self.instance)
        return {pk for row in rows.values_list("user_id", "team_id") for pk in row}

    def validate_status(self, value):
        if self.instance is None and value != ValidationFlow.Status.SUBMITTED:
            raise serializers.ValidationError("validationMustStartAsSubmitted")
        return value

    def _barred_requester(self) -> set:
        """The requester's id, unless they may approve their own request."""
        requester = self.instance.requester if self.instance else self._user
        if requester and not general_setting_is_enabled("allow_self_validation"):
            return {requester.pk}
        return set()

    def _refuse_requester(self, users):
        if self._barred_requester() & {user.pk for user in users if user}:
            raise serializers.ValidationError("selfValidationNotAllowed")

    def validate_approver(self, value):
        self._refuse_requester([value])
        if (
            value
            and not value.is_active
            and value.pk not in self._current_approver_ids()
        ):
            raise serializers.ValidationError("validationNobodyCanApprove")
        return value

    @staticmethod
    def _check_edit_rights(flow, user, fields):
        """While open, the requester edits the flow; its single approver and
        administrators may only change who decides. Once decided, only its status can move, except to
        replace an approver who can no longer revoke."""
        if not fields:
            return
        if flow.status not in (
            ValidationFlow.Status.SUBMITTED,
            ValidationFlow.Status.CHANGE_REQUESTED,
        ) and not (
            flow.status == ValidationFlow.Status.ACCEPTED
            and _replaces_lost_approver(flow, fields, "change_validationflow")
        ):
            raise PermissionDenied({"error": "validationInTerminalState"})
        if user == flow.requester:
            return
        if fields == {"approver"} and user == flow.approver:
            return
        if fields in ({"approver"}, {"stages"}) and user.is_admin():
            return
        raise PermissionDenied({"error": "validationOnlyRequesterCanAct"})

    def create(self, validated_data: dict) -> ValidationFlow:
        """
        Override create to automatically set the requester to the current user
        and create initial submission event.
        """
        from core.models import FlowEvent

        request_user = self.context["request"].user
        validated_data["requester"] = request_user

        # Extract event_notes (if provided) or use request_notes for initial event
        event_notes = validated_data.pop("event_notes", None)
        if not event_notes:
            event_notes = validated_data.get("request_notes", None)

        items = self._pop_items(validated_data)
        stages = validated_data.pop("stages", None)
        validated_data.pop("stage", None)
        with transaction.atomic():
            instance = super().create(validated_data)
            if stages:
                instance.set_stages(stages)
            self._set_items(instance, items)
            # Create initial submission event
            FlowEvent.objects.create(
                validation_flow=instance,
                event_type=instance.status,
                event_actor=request_user,
                event_notes=event_notes,
                stage=instance.current_stage,
                folder=instance.folder,
            )

        # Send notification to approver (best-effort only, don't break creation)
        try:
            from core.tasks import send_validation_flow_created_notification

            # The task reloads the flow, so it must not run before the row is committed.
            transaction.on_commit(
                lambda: send_validation_flow_created_notification(instance), robust=True
            )
        except Exception as e:
            logger.error(
                "Failed to send validation flow creation notification",
                validation_flow_id=instance.id,
                ref_id=instance.ref_id,
            )

        return instance

    def _sync_security_exception_status(self, flow, current_status, new_status):
        """Carry the validation outcome onto the linked exceptions.

        A decision settles exceptions still under review; a revocation sends
        approved ones back to review. Resolved/expired/deprecated are left alone.
        """
        under_review = [
            SecurityException.Status.DRAFT,
            SecurityException.Status.IN_REVIEW,
        ]
        transition = {
            ValidationFlow.Status.ACCEPTED: (
                under_review,
                SecurityException.Status.APPROVED,
            ),
            ValidationFlow.Status.REJECTED: (
                under_review,
                SecurityException.Status.REJECTED,
            ),
            ValidationFlow.Status.REVOKED: (
                [SecurityException.Status.APPROVED],
                SecurityException.Status.IN_REVIEW,
            ),
        }.get(new_status)
        if transition is None or new_status == current_status:
            return
        if flow.journey_steps.exists():
            # A gate's decision is about the project; exceptions have their own.
            return
        from_statuses, to_status = transition
        exceptions = flow.get_items("security_exceptions").filter(
            status__in=from_statuses
        )
        if new_status == ValidationFlow.Status.REVOKED:
            exceptions = exceptions.exclude(
                pk__in=ValidationFlowItem.objects.filter(
                    content_type=ContentType.objects.get_for_model(SecurityException),
                    validation_flow__status=ValidationFlow.Status.ACCEPTED,
                ).values("object_id")
            )
        change_perm = Permission.objects.get(codename="change_securityexception")
        authorities = [flow.requester]
        if flow.origin == ValidationFlow.Origin.WORKFLOW:
            from automation.workflows.approvals import flow_identity

            # A run never changes, through an approval, what it could not change itself.
            authorities.append(flow_identity(flow))
        for exception in exceptions:
            if not all(
                user
                and RoleAssignment.is_access_allowed(
                    user, change_perm, exception.folder
                )
                for user in authorities
            ):
                continue
            exception.status = to_status
            exception.save(update_fields=["status", "updated_at"])
            SecurityExceptionWriteSerializer(
                context=self.context
            )._send_status_notification(exception)

    def update(self, instance: ValidationFlow, validated_data: dict) -> ValidationFlow:
        """
        Status changes are decisions on the active stage:
        - its approvers (or their teams) decide a 'submitted' flow
        - the requester answers a 'change_requested' one
        - an approver of the last stage can revoke an 'accepted' one
        Each one is recorded as a FlowEvent.
        """
        request_user = self._user
        answered_stage = validated_data.pop("stage", None)
        edited = set(validated_data) - {"status", "event_notes"}
        items = self._pop_items(validated_data)
        stages = validated_data.pop("stages", None)
        has_approver = "approver" in validated_data
        approver = validated_data.pop("approver", None)
        event_notes = validated_data.pop("event_notes", None)
        new_status = validated_data.pop("status", None)
        if new_status == instance.status:
            new_status = None

        with transaction.atomic():
            # Re-read under lock: concurrent requests must not decide the same stage twice.
            instance = ValidationFlow.objects.select_for_update().get(pk=instance.pk)
            self._check_edit_rights(instance, request_user, edited)
            old_status = instance.status
            old_folder_id = instance.folder_id
            asked_before = instance.awaiting_emails()

            if (
                validated_data.get("validation_deadline", instance.validation_deadline)
                != instance.validation_deadline
            ):
                instance.expires_at_deadline = True

            if (
                answered_stage
                and new_status
                in (
                    ValidationFlow.Status.ACCEPTED,
                    ValidationFlow.Status.REJECTED,
                    ValidationFlow.Status.CHANGE_REQUESTED,
                )
                and answered_stage != getattr(instance.latest_stage, "pk", None)
            ):
                raise serializers.ValidationError({"error": "validationStageMoved"})

            rows = None
            if new_status is not None:
                rows = self._check_transition(instance, new_status)

            if rows is not None and (stages is not None or has_approver):
                # Deciding and choosing who decides never go together.
                raise serializers.ValidationError({"stages": "validationStagesLocked"})
            if instance.origin == ValidationFlow.Origin.WORKFLOW and (
                items
                or stages is not None
                or has_approver
                or validated_data.keys() - {"filtering_labels"}
            ):
                raise serializers.ValidationError(
                    {"error": "validationWorkflowRequestLocked"}
                )
            if (items or "request_notes" in validated_data) and (
                rows is not None or self._is_settled(instance)
            ):
                raise serializers.ValidationError({"error": "validationContentLocked"})
            if stages is not None:
                self._change_stages(instance, stages)
            elif has_approver:
                self._change_approver(instance, approver)

            if new_status is not None:
                stage = instance.latest_stage
                validated_data["status"] = self._apply_transition(
                    instance, new_status, rows
                )
                if stage and new_status == ValidationFlow.Status.SUBMITTED:
                    stage = instance.stages.get(order=stage.order)

            updated_instance = super().update(instance, validated_data)
            self._set_items(updated_instance, items)

            if new_status is not None:
                reached = updated_instance.status
                if reached == ValidationFlow.Status.SUBMITTED and rows is not None:
                    event_type = StageApprover.Decision.APPROVED
                else:
                    event_type = reached
                FlowEvent.objects.create(
                    validation_flow=updated_instance,
                    event_type=event_type,
                    event_actor=request_user,
                    event_notes=event_notes,
                    stage=stage,
                    folder=updated_instance.folder,
                )
                self._manage_associated_objects_lock(
                    updated_instance, old_status, reached
                )
                self._sync_security_exception_status(
                    updated_instance, old_status, reached
                )

            if old_folder_id != updated_instance.folder_id:
                FlowEvent.objects.filter(validation_flow=updated_instance).update(
                    folder=updated_instance.folder
                )

            asked_now = updated_instance.awaiting_emails()

        resubmitted = (
            old_status == ValidationFlow.Status.CHANGE_REQUESTED
            and updated_instance.status == ValidationFlow.Status.SUBMITTED
        )
        if updated_instance.status != old_status:
            self._notify_status_change(
                updated_instance, asked_before, asked_now, event_notes
            )
        if not resubmitted:
            self._hand_over(updated_instance, asked_before, asked_now)
        return updated_instance

    def _check_transition(self, flow, new_status):
        """Who may move the flow from its current status. Returns the approver rows
        the user decides for, or None when the change is not a decision."""
        user = self._user
        current = flow.status
        seats = StageApprover.seats_of(user)

        if current == ValidationFlow.Status.SUBMITTED:
            stage = flow.current_stage
            rows = stage.approvers.filter(seats) if stage else None
            if new_status == ValidationFlow.Status.DROPPED:
                if flow.requester != user and not (rows and rows.exists()):
                    raise PermissionDenied(
                        {"error": "validationOnlyRequesterOrApproverCanDrop"}
                    )
                rows = None
            elif not (rows and rows.exists()):
                raise PermissionDenied({"error": "validationOnlyApproverCanModify"})
        elif current == ValidationFlow.Status.ACCEPTED:
            last = flow.stages.last()
            if not (last and last.approvers.filter(seats).exists()):
                raise PermissionDenied({"error": "validationOnlyApproverCanModify"})
            rows = None
        elif current == ValidationFlow.Status.CHANGE_REQUESTED and flow.is_open:
            if flow.requester != user:
                raise PermissionDenied({"error": "validationOnlyRequesterCanAct"})
            rows = None
        else:
            raise PermissionDenied({"error": "validationInTerminalState"})

        if (
            new_status != current
            and new_status not in self.ALLOWED_STATUS_TRANSITIONS.get(current, set())
        ):
            raise serializers.ValidationError(
                {
                    "status": "validationStatusTransitionNotAllowed",
                    # Context for API consumers and the frontend message
                    "from_status": current,
                    "to_status": new_status,
                }
            )
        if rows is not None:
            rows = rows.filter(decision=StageApprover.Decision.PENDING)
            if not rows.exists() or stage.approvers.filter(decided_by=user).exists():
                raise PermissionDenied({"error": "validationAlreadyDecided"})
            if flow.is_overdue:
                raise PermissionDenied({"error": "validationDeadlinePassed"})
            if new_status == ValidationFlow.Status.ACCEPTED and (
                reason := flow.approval_blocked_reason(
                    user, stage, flow.hidden_item_ids([flow], self._viewable_ids)
                )
            ):
                raise PermissionDenied({"error": reason})
        return rows

    def _apply_transition(self, flow, new_status, rows) -> str:
        if rows is not None:
            decision = (
                StageApprover.Decision.APPROVED
                if new_status == ValidationFlow.Status.ACCEPTED
                else StageApprover.Decision(new_status)
            )
            return flow.record_decision(flow.current_stage, rows, self._user, decision)
        if new_status == ValidationFlow.Status.SUBMITTED:
            flow.start_new_round()
        elif new_status == ValidationFlow.Status.DROPPED:
            flow.close_stage(ValidationStage.Status.SKIPPED)
        return new_status

    @staticmethod
    def _is_settled(flow) -> bool:
        """Someone already decided, and the requester was not asked for changes."""
        return not flow.is_open or (
            flow.status == ValidationFlow.Status.SUBMITTED
            and StageApprover.objects.filter(stage__validation_flow=flow)
            .exclude(decision=StageApprover.Decision.PENDING)
            .exists()
        )

    @staticmethod
    def _same_stages(flow, stages) -> bool:
        def signature(specs):
            return [
                (
                    spec.get("name") or "",
                    spec.get("mode") or ValidationStage.Mode.ANY,
                    {(a.get("user"), a.get("team")) for a in spec["approvers"]},
                )
                for spec in specs
            ]

        current = [
            {
                "name": stage.name,
                "mode": stage.mode,
                "approvers": [
                    {"user": row.user, "team": row.team}
                    for row in stage.approvers.select_related("user", "team")
                ],
            }
            for stage in flow.stages.all()
        ]
        return signature(current) == signature(stages)

    def _change_stages(self, flow, stages):
        """Approvers can change until one of them has decided."""
        if self._same_stages(flow, stages):
            return
        self._refuse_fixed_approvers(flow)
        if self._is_settled(flow):
            raise serializers.ValidationError({"stages": "validationStagesLocked"})
        flow.set_stages(stages)

    def _refuse_fixed_approvers(self, flow):
        """An administrator chose who approves this journey gate: neither the
        requester nor the approver can name someone else."""
        if (
            flow.journey_steps.filter(approvers_fixed=True).exists()
            and not self._user.is_admin()
        ):
            raise PermissionDenied({"stages": "journeyGateApproversFixed"})

    def _change_approver(self, flow, approver):
        """`approver` alone: a flow with one user approver, as before stages."""
        if approver == flow.approver:
            return
        self._refuse_fixed_approvers(flow)
        rows = StageApprover.objects.filter(stage__validation_flow=flow)
        if (
            flow.stages.count() > 1
            or rows.count() > 1
            or rows.filter(team__isnull=False).exists()
        ):
            raise serializers.ValidationError({"approver": "validationUseStages"})
        if approver is None:
            rows.delete()
        elif not rows.update(user=approver):
            StageApprover.objects.create(stage=flow.stages.first(), user=approver)
        flow.approver = approver

    def _notify_status_change(self, flow, asked_before, asked_now, event_notes):
        """Tell the other party: the requester, or whoever was or is asked to decide."""
        user = self._user
        requester_email = flow.requester.email if flow.requester else None
        if flow.requester != user:
            recipients = [requester_email] if requester_email else []
        else:
            recipients = [
                email
                for email in (asked_now or asked_before or flow.decider_emails())
                if email != user.email
            ]

        def send():
            try:
                from core.tasks import send_validation_flow_updated_notification

                actor_name = f"{user.first_name} {user.last_name}".strip() or user.email
                for email in recipients:
                    send_validation_flow_updated_notification(
                        flow.id,
                        email,
                        flow.get_status_display(),
                        actor_name,
                        event_notes,
                    )
            except Exception as e:
                logger.error(
                    "Failed to send validation flow update notification",
                    validation_flow_id=flow.id,
                    error=e,
                )

        transaction.on_commit(send)

    @staticmethod
    def _hand_over(flow, asked_before, asked_now):
        """Ask the newcomers, and drop the request rows of those no longer asked."""
        newcomers = [email for email in asked_now if email not in asked_before]
        released = [email for email in asked_before if email not in asked_now]
        if not newcomers and not released:
            return
        try:
            from core.tasks import send_validation_flow_created_notification
            from notifications.models import Notification

            def hand_over():
                if newcomers:
                    send_validation_flow_created_notification(flow, newcomers)
                Notification.objects.filter(
                    recipient__email__in=released,
                    type="validation_flow_created",
                    object_id=flow.id,
                ).delete()

            transaction.on_commit(hand_over, robust=True)
        except Exception as e:
            logger.error(
                "Failed to notify the new validation flow approver",
                validation_flow_id=flow.id,
                error=e,
            )

    def _manage_associated_objects_lock(
        self, validation_flow, old_status: str, new_status: str
    ):
        """
        Automatically lock/unlock associated objects based on validation status.
        - Lock when status becomes 'accepted'
        """
        # Only act on specific transitions
        should_lock = new_status == "accepted"
        # should_unlock = old_status == "accepted" and new_status == "revoked"
        #
        # if not (should_lock or should_unlock):
        #     return

        if not should_lock or not validation_flow.lock_on_accept:
            return
        lock_value = should_lock

        for field_name in ValidationFlow.LOCKED_ON_ACCEPT:
            locked = validation_flow.get_items(field_name).update(is_locked=lock_value)
            if locked:
                logger.info(
                    f"Locked {locked} {field_name} "
                    f"for validation flow {validation_flow.ref_id}"
                )

    class Meta:
        model = ValidationFlow
        fields = "__all__"
        read_only_fields = ["requester"]


class _DefaultStagesSerializer(ValidationFlowWriteSerializer):
    """The rules on stages, for an administrator who is not the requester."""

    def _barred_requester(self) -> set:
        return set()


class DomainApproversSerializer(serializers.Serializer):
    folder = serializers.PrimaryKeyRelatedField(
        queryset=Folder.objects.filter(content_type=Folder.ContentType.DOMAIN)
    )
    stages = StageInputSerializer(many=True)


class DefaultApproversSerializer(serializers.Serializer):
    """Who approves a preset's gate. Without stages, the requester chooses."""

    step = serializers.CharField()
    stages = StageInputSerializer(many=True)
    domains = DomainApproversSerializer(many=True, default=list)

    def _check(self, stages):
        return _DefaultStagesSerializer(context=self.context).validate_stages(stages)

    def validate_step(self, value):
        if value not in {step["key"] for step in self.instance.gates}:
            raise serializers.ValidationError("invalidRequest")
        return value

    def validate_stages(self, stages):
        return self._check(stages) if stages else stages

    def validate_domains(self, domains):
        if len({domain["folder"].pk for domain in domains}) < len(domains):
            raise serializers.ValidationError("defaultApproversDuplicateDomain")
        for domain in domains:
            self._check(domain["stages"])
        return domains

    @staticmethod
    def _plain(stages) -> list[dict]:
        return [
            {
                "name": stage.get("name") or "",
                "mode": stage["mode"],
                "approvers": [
                    {kind: str(approver[kind].pk)}
                    for approver in stage["approvers"]
                    for kind in ("user", "team")
                    if approver.get(kind)
                ],
            }
            for stage in stages
        ]

    def update(self, instance, validated_data):
        with transaction.atomic():
            preset = Preset.objects.select_for_update().get(pk=instance.pk)
            preset.default_approvers[validated_data["step"]] = {
                "stages": self._plain(validated_data["stages"]),
                "domains": {
                    str(domain["folder"].pk): self._plain(domain["stages"])
                    for domain in validated_data["domains"]
                },
            }
            preset.save(update_fields=["default_approvers", "updated_at"])
        return preset

    def to_representation(self, instance):
        from core import gates

        rules = instance.default_approvers
        every = [
            stage
            for rule in rules.values()
            for stages in (rule["stages"], *rule["domains"].values())
            for stage in stages
        ]
        ids = gates.approver_ids(every)
        # Deleted since: left out, for the administrator to replace.
        known = {
            str(pk)
            for model, kind in ((User, "user"), (Team, "team"))
            for pk in model.objects.filter(pk__in=ids[kind]).values_list(
                "pk", flat=True
            )
        }
        folders = {
            str(folder.pk): folder
            for folder in Folder.objects.filter(
                pk__in={pk for rule in rules.values() for pk in rule["domains"]}
            )
        }

        def editable(stages):
            return [
                stage
                | {
                    "approvers": [
                        {"user": None, "team": None} | approver
                        for approver in stage["approvers"]
                        if known & set(approver.values())
                    ]
                }
                for stage in stages
            ]

        steps = []
        for gate in instance.gates:
            rule = rules.get(gate["key"], {"stages": [], "domains": {}})
            step = PresetJourneyStep(
                title=gate.get("title", ""), translations=gate.get("translations")
            )
            steps.append(
                {
                    "key": gate["key"],
                    "title": step.get_title_translated,
                    "stages": editable(rule["stages"]),
                    "domains": [
                        {
                            "folder": {"id": pk, "str": str(folders[pk])},
                            "stages": editable(stages),
                        }
                        for pk, stages in rule["domains"].items()
                        if pk in folders
                    ],
                }
            )
        return {"steps": steps}


class FlowEventSerializer(BaseModelSerializer):
    event_actor = FieldsRelatedField(["id", "email", "first_name", "last_name"])

    class Meta:
        model = FlowEvent
        fields = ["id", "event_type", "event_actor", "event_notes", "created_at"]


class ValidationFlowReadSerializer(BaseModelSerializer):
    ASSESSMENT_FIELDS = [
        "id",
        "status",
        "updated_at",
        {"perimeter": ["id", {"folder": ["id"]}]},
    ]
    PERIMETER_ITEMS = (
        "compliance_assessments",
        "risk_assessments",
        "business_impact_analysis",
        "entity_assessments",
        "findings_assessments",
    )

    str = serializers.CharField(source="__str__", read_only=True)
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    requester = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    approver = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    linked_models = serializers.ListField(child=serializers.CharField(), read_only=True)
    events = FlowEventSerializer(many=True, read_only=True)
    stages = ValidationStageReadSerializer(many=True, read_only=True)
    current_approvers = serializers.ListField(
        child=serializers.CharField(), read_only=True
    )
    can_decide = serializers.SerializerMethodField()
    can_revoke = serializers.SerializerMethodField()
    approval_blocked_reason = serializers.SerializerMethodField()
    workflow_request = serializers.SerializerMethodField()
    journey_request = serializers.SerializerMethodField()

    def get_journey_request(self, flow) -> dict | None:
        """The gate this request is for, and while it is open what to know before
        deciding. Approvers get it even without access to the journey. Detail page
        only."""
        from core import gates

        if getattr(self.context.get("view"), "action", None) != "retrieve":
            return None
        step = flow.journey_steps.select_related(
            "journey__project__main_asset", "journey__project__folder"
        ).first()
        if step is None:
            return None
        journey, project = step.journey, step.journey.project

        def viewable(obj) -> bool:
            return obj is not None and obj.pk in self._viewable_ids(type(obj))

        asked = any(self._seats(stage) for stage in flow.stages.all())
        if not asked and not viewable(journey):
            return None

        def named(obj) -> dict | None:
            if obj is None or not (asked or viewable(obj)):
                return None
            return {"id": str(obj.pk) if viewable(obj) else None, "name": obj.name}

        data = {
            "step": step.get_title_translated,
            "journey": named(journey),
            "project": named(project),
        }
        if not flow.is_open:
            return data
        visible, hidden = gates.split_visible(
            gates.left_out(flow, journey), self._viewable_ids
        )
        asset = project and project.main_asset
        return data | {
            "open_steps": gates.open_earlier_steps(step),
            "tier_changes": gates.tier_changes(journey)
            if asked or viewable(asset)
            else [],
            "left_out": gates.describe(visible),
            "left_out_hidden": hidden,
            **gates.not_covered(journey, self.context["request"].user),
        }

    def get_workflow_request(self, flow) -> dict | None:
        """Which run asks, and what each answer leads to. Detail page only."""
        view = self.context.get("view")
        if getattr(view, "action", None) != "retrieve":
            return None
        if (token := flow.workflow_token) is None:
            return None
        workflow = token.instance.workflow
        outcomes = {}
        for edge in token.current_node.outgoing_edges.select_related("target_node"):
            outcomes.setdefault(edge.source_port, []).append(str(edge.target_node))
        return {
            # The approver was asked by it, so may know its name; the page is another matter.
            "name": workflow.name,
            "id": str(workflow.pk)
            if workflow.pk in self._viewable_ids(type(workflow))
            else None,
            "step": token.current_node.label,
            "outcomes": outcomes,
        }

    def _team_ids(self) -> set:
        if "team_ids" not in self.context:
            user = self.context["request"].user
            self.context["team_ids"] = set(
                Team.objects.filter(
                    Q(leader=user) | Q(deputies=user) | Q(members=user)
                ).values_list("pk", flat=True)
            )
        return self.context["team_ids"]

    def _seats(self, stage) -> list:
        request = self.context.get("request")
        if request is None or stage is None:
            return []
        return [
            row
            for row in stage.approvers.all()
            if row.user_id == request.user.pk or row.team_id in self._team_ids()
        ]

    def _stage(self, flow):
        return next((s for s in flow.stages.all() if s.status == "active"), None)

    def get_can_decide(self, flow) -> bool:
        stage = self._stage(flow)
        return (
            flow.status == ValidationFlow.Status.SUBMITTED
            and any(
                row.decision == StageApprover.Decision.PENDING
                for row in self._seats(stage)
            )
            and not any(
                row.decided_by_id == self.context["request"].user.pk
                for row in stage.approvers.all()
            )
        )

    def get_can_revoke(self, flow) -> bool:
        stages = list(flow.stages.all())
        return flow.status == ValidationFlow.Status.ACCEPTED and bool(
            stages and self._seats(stages[-1])
        )

    def get_approval_blocked_reason(self, flow) -> str | None:
        if not self.get_can_decide(flow):
            return None
        return flow.approval_blocked_reason(
            self.context["request"].user, self._stage(flow), self._hidden_ids(flow)
        )

    def _hidden_ids(self, flow) -> set:
        if "hidden_item_ids" not in self.context:
            page = getattr(self.parent, "instance", None)
            self.context["hidden_item_ids"] = ValidationFlow.hidden_item_ids(
                page if isinstance(page, list) else [flow], self._viewable_ids
            )
        return self.context["hidden_item_ids"]

    def get_fields(self):
        fields = super().get_fields()
        fields.pop("workflow_token", None)
        for name in ValidationFlow.ITEM_TYPES:
            nested = name in self.PERIMETER_ITEMS
            fields[name] = FieldsRelatedField(
                self.ASSESSMENT_FIELDS if nested else ["id"],
                many=True,
                source=f"linked_objects.{name}",
            )
        return fields

    class Meta:
        model = ValidationFlow
        fields = "__all__"


class ComplianceAssessmentEvidenceSerializer(BaseModelSerializer):
    """Serializer for evidences in the context of compliance assessments"""

    folder = FieldsRelatedField()
    status = serializers.CharField(source="get_status_display")
    status_code = serializers.CharField(source="status", read_only=True)
    owner = FieldsRelatedField(many=True)
    size = serializers.CharField(source="get_size")
    last_update = serializers.DateTimeField(source="updated_at")
    requirement_assessments = serializers.SerializerMethodField()

    def get_requirement_assessments(self, obj):
        pk = self.context.get("pk")
        if pk is None:
            return {"direct_links": [], "indirect_links": []}
        indirect_evidence_links = self.context.get("indirect_evidence_links") or {}

        # Get requirement assessments for this compliance assessment
        requirement_assessments = RequirementAssessment.objects.filter(
            compliance_assessment=pk,
            id__in=self._viewable_ids(RequirementAssessment),
        ).prefetch_related("evidences")

        direct_links = []
        indirect_links = []

        # Direct links - evidence is directly linked to requirement assessment
        for req_assessment in requirement_assessments:
            if obj in req_assessment.evidences.all():
                direct_links.append(
                    {
                        "requirement_assessment_id": str(req_assessment.id),
                        "requirement_assessment_name": str(
                            req_assessment.requirement.safe_display_str
                        ),
                    }
                )

        # Indirect links - evidence is linked through an applied control or a
        # task template attached to the requirement assessment (precomputed in the view)
        for req_assessment in requirement_assessments:
            via_names = indirect_evidence_links.get((req_assessment.id, obj.id), [])
            for via_name in via_names:
                indirect_links.append(
                    {
                        "requirement_assessment_id": str(req_assessment.id),
                        "requirement_assessment_name": str(
                            req_assessment.requirement.safe_display_str
                        ),
                        "via_name": via_name,
                    }
                )

        # Return a simplified format similar to action-plan
        all_links = []

        # Add direct links
        for link in direct_links:
            all_links.append(
                {
                    "str": link["requirement_assessment_name"],
                    "id": link["requirement_assessment_id"],
                }
            )

        # Add indirect links
        for link in indirect_links:
            all_links.append(
                {
                    "str": f"{link['requirement_assessment_name']} (via {link['via_name'][:15]}...)",
                    "id": link["requirement_assessment_id"],
                }
            )

        return all_links

    class Meta:
        model = Evidence
        fields = [
            "id",
            "name",
            "status",
            "status_code",
            "last_update",
            "expiry_date",
            "owner",
            "folder",
            "size",
            "requirement_assessments",
        ]


# ---------------------------------------------------------------------------
# Quick forms
# ---------------------------------------------------------------------------


class QuickFormReadSerializer(ReferentialSerializer):
    folder = FieldsRelatedField()
    use_when = serializers.CharField(source="get_use_when_translated")
    guide = serializers.SerializerMethodField()
    library = FieldsRelatedField(["id", "urn", "name"])
    pages_count = serializers.SerializerMethodField()
    responses_count = serializers.SerializerMethodField()
    is_deletable = serializers.SerializerMethodField()
    on_accept_health = serializers.SerializerMethodField()

    def get_guide(self, obj) -> dict:
        from core.quick_form_apply import form_guide

        # Similar forms are for the form's own page, not looked up per listed form.
        alone = self.context.get("action") == "retrieve"
        return form_guide(obj, self.context["request"].user if alone else None)

    def get_pages_count(self, obj):
        return obj.pages.count()

    def get_responses_count(self, obj):
        return obj.responses.count()

    def get_is_deletable(self, obj):
        return obj.is_deletable()

    def get_on_accept_health(self, obj) -> list[dict]:
        from core.quick_form_apply import on_accept_health

        # One tier scale per request, not per listed form.
        cache = self.context.setdefault("on_accept_health_cache", {})
        return on_accept_health(obj, cache) if obj.on_accept else []

    class Meta:
        model = QuickForm
        fields = "__all__"


class QuickFormWriteSerializer(BaseModelSerializer):
    class Meta:
        model = QuickForm
        exclude = ["created_at", "updated_at"]
        # Comes with the library, edited in the library builder.
        read_only_fields = ["on_accept"]


class QuickFormPageReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    quick_form = FieldsRelatedField()
    questions = serializers.SerializerMethodField()

    def get_questions(self, obj):
        return obj.get_questions_translated() or {}

    class Meta:
        model = QuickFormPage
        fields = "__all__"


class QuickFormPageWriteSerializer(BaseModelSerializer):
    class Meta:
        model = QuickFormPage
        exclude = ["created_at", "updated_at"]


def _reject_entity_actors(actors):
    """Third-party respondents are out of scope for quick forms: only user
    and team actors may be picked."""
    for actor in actors or []:
        if actor.entity_id is not None:
            raise serializers.ValidationError(
                f"Entity actor '{actor}' cannot be picked on a quick form response."
            )
    return actors


class QuickFormPublicationWriteSerializer(BaseModelSerializer):
    class Meta:
        model = QuickFormPublication
        exclude = ["created_at", "updated_at"]

    def validate_default_reviewers(self, value):
        return _reject_entity_actors(value)


class QuickFormPublicationReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    submission_folder = FieldsRelatedField()
    quick_form = FieldsRelatedField(["id", "name", "urn"])
    audience_groups = FieldsRelatedField(many=True)
    default_reviewers = FieldsRelatedField(many=True)
    responses_count = serializers.SerializerMethodField()

    def get_responses_count(self, obj) -> int:
        return obj.responses.count()

    class Meta:
        model = QuickFormPublication
        fields = "__all__"


class QuickFormResponseReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    quick_form = FieldsRelatedField(["id", "name", "urn"])
    respondents = FieldsRelatedField(many=True)
    reviewers = FieldsRelatedField(many=True)
    assignee = FieldsRelatedField()
    publication = FieldsRelatedField()
    cloned_from = FieldsRelatedField(["id", "ref_id"])
    progress = serializers.SerializerMethodField()
    is_deletable = serializers.SerializerMethodField()
    awaiting_conversion = serializers.BooleanField(read_only=True)
    subject = serializers.SerializerMethodField()

    def get_subject(self, obj):
        user = getattr(self.context.get("request"), "user", None)
        # Listed: every subject on the page is labelled at once.
        page = getattr(self.parent, "instance", None)
        if page is None or isinstance(page, QuickFormResponse):
            return obj.subject_summary(user)
        if "_subject_labels" not in self.context:
            self.context["_subject_labels"] = QuickFormResponse.subject_labels(
                page, user
            )
        return obj.subject_summary(user, self.context["_subject_labels"])

    def get_is_deletable(self, obj) -> bool:
        # Answered per caller: past a draft, only an administrator may delete. The
        # answer turns on the status and the caller alone, so a listed page asks once
        # per status, not once per row: the administrator check is a query.
        answers = self.context.setdefault("_is_deletable_by_status", {})
        if obj.status not in answers:
            request = self.context.get("request")
            answers[obj.status] = obj.is_deletable(getattr(request, "user", None))
        return answers[obj.status]

    def get_progress(self, obj):
        return obj.list_progress()

    class Meta:
        model = QuickFormResponse
        # The content endpoint shows facts, to who may view the subject only.
        exclude = ["facts_snapshot"]


class QuickFormResponseWriteSerializer(BaseModelSerializer):
    answers = serializers.JSONField(required=False, write_only=True)
    start_now = serializers.BooleanField(required=False, write_only=True, default=False)

    class Meta:
        model = QuickFormResponse
        exclude = ["created_at", "updated_at"]
        read_only_fields = [
            "status",
            "computed_outcome",
            "computed_values",
            "subject_content_type",
            "subject_object_id",
            "score",
            "started_at",
            "submitted_at",
            # Frozen on submit: the record of what was assessed.
            "facts_snapshot",
            "submitted_by",
            "decided_by",
            "resolution",
            "observation",
            "outcome_refs",
            "subject_locked",
        ]

    def validate_respondents(self, value):
        return _reject_entity_actors(value)

    def validate_reviewers(self, value):
        return _reject_entity_actors(value)

    def validate_answers(self, value):
        if value is not None and not isinstance(value, dict):
            raise serializers.ValidationError("answers must be an object keyed by URN")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if (
            self.instance
            and attrs.get("answers")
            and self.instance.status != QuickFormResponse.Status.DRAFT
        ):
            raise serializers.ValidationError(
                {
                    "answers": "Answers can only be modified while the response is in progress."
                }
            )
        # The content of a request belongs to whoever is asking. A reviewer with change
        # rights on the domain sends it back with a note; they do not answer it for you.
        if self.instance and attrs.get("answers") is not None:
            request = self.context.get("request")
            if request is not None and not self.instance.is_requester(request.user):
                raise serializers.ValidationError(
                    {"answers": "Only the requester can change the answers."}
                )
            if self.instance.changes_locked_subject(attrs["answers"]):
                raise serializers.ValidationError({"answers": "subjectLocked"})
        # Respondents cannot decide, so leaving the list would lift that restriction.
        if (
            self.instance
            and "respondents" in attrs
            and self.instance.status != QuickFormResponse.Status.DRAFT
            and set(attrs["respondents"]) != set(self.instance.respondents.all())
        ):
            raise serializers.ValidationError(
                {
                    "respondents": "Respondents can only be modified while the response is in progress."
                }
            )
        if self.instance and "quick_form" in attrs:
            if attrs["quick_form"] != self.instance.quick_form:
                raise serializers.ValidationError(
                    {
                        "quick_form": "The form of an existing response cannot be changed."
                    }
                )
        return attrs

    def _apply_answers(self, instance, answers_data):
        from core.utils import apply_answers_dict

        questions_by_urn = {
            q.urn: q for q in instance.get_questions().prefetch_related("choices")
        }
        apply_answers_dict(
            "response",
            instance,
            questions_by_urn,
            answers_data,
            user=getattr(self.context.get("request"), "user", None),
        )
        instance.refresh_title_from_answers()

    def create(self, validated_data):
        from core.tasks import send_quick_form_started_notification

        answers_data = validated_data.pop("answers", None)
        start_now = validated_data.pop("start_now", False)
        request = self.context.get("request")
        with transaction.atomic():
            if not validated_data.get("reviewers") and request is not None:
                # Someone has to hear about the submission: default the
                # reviewers to the creator when none were picked.
                creator_actor = Actor.objects.filter(user=request.user).first()
                if creator_actor is not None:
                    validated_data["reviewers"] = [creator_actor]
            instance = super().create(validated_data)
            instance.seed_answers()
            if answers_data:
                self._apply_answers(instance, answers_data)
            if start_now:
                instance.started_at = timezone.now()
                instance.save(update_fields=["started_at"])
                transaction.on_commit(
                    lambda pk=instance.pk: send_quick_form_started_notification(pk)
                )
        return instance

    def update(self, instance, validated_data):
        answers_data = validated_data.pop("answers", None)
        validated_data.pop("start_now", None)
        with transaction.atomic():
            instance = super().update(instance, validated_data)
            if answers_data:
                self._apply_answers(instance, answers_data)
        return instance
