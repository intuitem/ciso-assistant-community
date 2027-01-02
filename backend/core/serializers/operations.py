from collections import defaultdict
from functools import cached_property

from django.db import transaction

from django.db.models import Q
from django.utils import timezone

from core.models import *
from global_settings.utils import general_setting_is_enabled
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    PathField,
    ValidationFlowsField,
)
from global_settings.utils import (
    general_setting_is_enabled,
)

from core.commitment import CommitmentSerializerMixin
from iam.models import *
from django.contrib.auth.models import Permission

from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied

from .base import (
    AssignmentNotificationMixin,
    BaseModelSerializer,
    CollectionMembershipMixin,
    ReferentialSerializer,
    logger,
)
from .compliance import (
    ComplianceAssessmentReadSerializer,
    ComplianceAssessmentWriteSerializer,
    RequirementMappingSetReadSerializer,
)
from .iam_library import FolderReadSerializer, FolderWriteSerializer
from .risk_assets import (
    AssessmentReadSerializer,
    PerimeterReadSerializer,
    PerimeterWriteSerializer,
    RiskAssessmentReadSerializer,
    RiskAssessmentWriteSerializer,
    _replaces_lost_approver,
)
from custom_fields.serializers import CustomFieldsSerializerMixin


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
            from ..tasks import send_security_exception_assignment_notification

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
            from ..tasks import send_security_exception_status_notification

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
    labels = serializers.SerializerMethodField()
    steps_count = serializers.SerializerMethodField()
    creates_controls = serializers.SerializerMethodField()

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
            "labels",
            "steps_count",
            "creates_controls",
            "has_gates",
            "for_projects",
            "created_at",
            "updated_at",
        ]

    def get_is_user_authored(self, obj) -> bool:
        return obj.urn is None

    def get_has_gates(self, obj) -> bool:
        return bool(obj.gates)

    def get_steps_count(self, obj) -> int:
        return len(obj.steps or [])

    def get_creates_controls(self, obj) -> bool:
        return any(
            item.get("create_suggested_controls")
            for item in obj.scaffolded_objects or []
        )

    @cached_property
    def _labels_by_urn(self) -> dict[str, set[str]]:
        """Labels of every preset library, read once for the whole list."""
        labels = defaultdict(set)
        for urn, label in StoredLibrary.objects.filter(
            objects_meta__preset__isnull=False, filtering_labels__isnull=False
        ).values_list("urn", "filtering_labels__label"):
            labels[urn.replace(":library:", ":preset:", 1)].add(label)
        return labels

    def get_labels(self, obj) -> list[str]:
        return sorted(self._labels_by_urn.get(obj.urn, ()))

    def get_scaffolded_objects(self, obj):
        items = obj.scaffolded_objects or []
        if not items:
            return []
        from collections import Counter

        counts = Counter(item.get("type") for item in items if item.get("type"))
        return [{"type": t, "count": c} for t, c in counts.items()]


class PresetWriteSerializer(BaseModelSerializer):
    def validate_feature_flags(self, value):
        if not isinstance(value, dict) or not all(
            isinstance(names, list) and all(isinstance(name, str) for name in names)
            for names in (value.get("enable", []), value.get("disable", []))
        ):
            raise serializers.ValidationError(
                "Must be an object whose enable and disable are lists of flag names."
            )
        return value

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
            from ..tasks import send_incident_assignment_notification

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
            from ..tasks import send_task_template_assignment_notification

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
