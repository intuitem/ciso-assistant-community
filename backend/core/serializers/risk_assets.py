from typing import Any

from django.db import models, transaction

from django.db.models import F, Q

from core.asset_tiers import set_asset_tier
from core.models import *
from doc_management.models import DocumentContainer
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    PathField,
    ValidationFlowsField,
)
from core.constants import LEGACY_TTP_LIBRARIES
from core.utils import (
    get_global_currency,
    time_state,
)
from ebios_rm.models import EbiosRMStudy, Stakeholder
from tprm.models import Solution
from threat_modeling.models import ThreatModel
from doc_management.models import DocumentContainer

from core.commitment import COMMITMENT_LIST_FIELDS, CommitmentSerializerMixin
from core.scenario_selection import LINK_ALL, linked_scenarios_q
from iam.models import *
from django.contrib.auth.models import Permission

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from integrations.models import IntegrationConfiguration, SyncMapping
from .base import (
    AssignmentNotificationMixin,
    BaseModelSerializer,
    CollectionMembershipMixin,
    ReferentialSerializer,
    logger,
)
from custom_fields.serializers import CustomFieldsSerializerMixin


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
            from ..tasks import send_vulnerability_assignment_notification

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
            from ..tasks import send_risk_scenario_assignment_notification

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

    def _viewable_ids(self, model):
        """A document read as published-only can be chosen as the text of a
        policy: the baseline role gives every member that reading of the
        documents of Global, where a text shared by several policies lives."""
        cache = self.context.setdefault("viewable_ids", {})
        if model is DocumentContainer and model not in cache:
            from doc_management.access import published_only_ids

            user = self.context["request"].user
            cache[model] = DocumentContainer.objects.filter(
                Q(id__in=RoleAssignment.get_viewable_object_ids(user, model))
                | Q(id__in=published_only_ids(user, model))
            ).values_list("id", flat=True)
        return super()._viewable_ids(model)

    @staticmethod
    def _apply_control_documents(applied_control, documents, shown: set) -> None:
        """`control_documents` is a view of the control's evidence: a document is
        attached to a control through its evidence. The list is read as a change
        against what it showed before the edit, so sending it back unchanged
        leaves the `evidences` field in charge."""
        for document in documents:
            if document.pk not in shown:
                document.attach_to([applied_control])
        removed = shown - {document.pk for document in documents}
        if removed:
            applied_control.evidences.remove(
                *Evidence.objects.filter(document_id__in=removed)
            )

    def create(self, validated_data: Any):
        commitment_data = dict(validated_data)
        self.pop_commitment(validated_data)
        validated_data.pop("remote_object_id", None)
        validated_data.pop("integration_config", None)

        owner_data = validated_data.get("owner", [])
        findings = validated_data.pop("findings", [])
        task_templates = validated_data.pop("task_templates", [])
        incidents = validated_data.pop("incidents", [])
        control_documents = validated_data.pop("control_documents", [])
        applied_control = super().create(validated_data)
        if findings:
            applied_control.findings.set(findings)
        if task_templates:
            applied_control.task_templates.set(task_templates)
        if incidents:
            applied_control.incidents.set(incidents)
        applied_control.follow_document(None)
        self._apply_control_documents(applied_control, control_documents, set())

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
        control_documents = validated_data.pop("control_documents", None)
        shown_documents = (
            set(instance.control_documents.values_list("pk", flat=True))
            if control_documents is not None
            else set()
        )

        # The host and its promise move together: a failed commitment write must not
        # leave the date changed with nothing promised against it. Notifications stay
        # outside — they are not part of the record.
        with transaction.atomic():
            former_document_id = instance.document_id
            if "document" in validated_data:
                # Read under a lock: of two editors changing the text at once,
                # the second must detach the text the first one put in place.
                former_document_id = (
                    AppliedControl.objects.select_for_update()
                    .values_list("document_id", flat=True)
                    .get(pk=instance.pk)
                )
            updated_instance = super().update(instance, validated_data)

            if findings is not None:
                updated_instance.findings.set(findings)
            if task_templates is not None:
                updated_instance.task_templates.set(task_templates)
            if incidents is not None:
                updated_instance.incidents.set(incidents)
            updated_instance.follow_document(former_document_id)
            if control_documents is not None:
                self._apply_control_documents(
                    updated_instance, control_documents, shown_documents
                )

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
            from ..tasks import send_applied_control_assignment_notification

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
    # The text of a policy. Masked for a reader who cannot see the document.
    document = FieldsRelatedField()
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
        from .iam_library import UserWriteSerializer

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
