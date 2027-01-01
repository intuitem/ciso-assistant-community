import uuid

import structlog
from django.conf import settings
from core import mailer
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from core.models import (
    ComplianceAssessment,
    QuickFormResponse,
    Framework,
    RequirementAssignment,
    Terminology,
)
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    ValidationFlowsField,
)
from core.serializers import (
    CollectionMembershipMixin,
    AssignmentNotificationMixin,
    BaseModelSerializer,
)
from custom_fields.serializers import CustomFieldsSerializerMixin
from core.utils import RoleCodename, UserGroupCodename
from iam.models import Folder, Role, RoleAssignment, UserGroup
from tprm.models import (
    Contract,
    Entity,
    EntityAssessment,
    EntityScore,
    EntityEbiosCriteriaChange,
    EntityTierChange,
    Representative,
    Solution,
    SolutionSubcontractor,
    SolutionTierChange,
    Tier,
    TierSource,
)
from tprm.ebios_criteria import UNRATED, criteria_of, record_change
from tprm.tiers import (
    Propagation,
    below_floor,
    propagation_mode,
    raise_to_floor,
    set_entity_tier,
    set_solution_tier,
)

logger = structlog.get_logger(__name__)


# Sentinel used to distinguish "client omitted this field" from "client sent an
# empty array" in nested chain writes. Must be a unique object — not None, [],
# or any value a client could legitimately send.
_CHAIN_UNSET = object()

User = get_user_model()


class EntityReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    owned_folders = FieldsRelatedField(many=True)
    parent_entity = FieldsRelatedField()
    branches = FieldsRelatedField(many=True)
    relationship = FieldsRelatedField(many=True)
    contracts = FieldsRelatedField(many=True)
    legal_identifiers = serializers.SerializerMethodField()
    default_criticality = serializers.ReadOnlyField()
    last_assessment_status = serializers.ReadOnlyField()
    last_assessment_date = serializers.ReadOnlyField()
    filtering_labels = FieldsRelatedField(many=True)
    subcontracts_count = serializers.SerializerMethodField()
    subcontracts_usage = serializers.SerializerMethodField()
    tier = FieldsRelatedField(["id", "name", "rank", "hexcolor"])
    tier_response = FieldsRelatedField(["id", "ref_id"])
    tier_floor = serializers.SerializerMethodField()
    ebios_criteria_last_change = serializers.SerializerMethodField()

    def get_ebios_criteria_last_change(self, obj):
        """The last recorded change of the EBIOS RM criteria; None if never rated."""
        if self.context.get("action") == "list":
            return None
        change = obj.ebios_criteria_changes.select_related("response").first()
        if change is None:
            return None
        if change.criteria != criteria_of(obj):
            # Changed since by a path that keeps no history: origin unknown.
            return {"set_at": None, "source": None, "response": None}
        return {
            "set_at": change.created_at,
            "source": change.source,
            "response": self._viewable_response(change),
        }

    def _viewable_response(self, change):
        if change.response_id is None:
            return None
        user = getattr(self.context.get("request"), "user", None)
        if user is None:
            return None
        viewable = RoleAssignment.get_viewable_object_ids(user, QuickFormResponse)
        if change.response_id not in set(viewable):
            return None
        return {"id": str(change.response_id), "ref_id": change.response.ref_id}

    def get_tier_floor(self, obj):
        """The tier the entity's solutions call for, when above its own."""
        if self.context.get("action") == "list":
            return None
        mode = propagation_mode()
        request = self.context.get("request")
        user = getattr(request, "user", None)
        solution = below_floor(obj, user) if mode != Propagation.OFF else None
        if solution is None:
            return None
        tier = solution.tier
        return {
            "mode": mode,
            "tier": {
                "id": str(tier.id),
                "name": tier.name,
                "rank": tier.rank,
                "hexcolor": tier.hexcolor,
            },
            "solution": {"id": str(solution.id), "str": solution.name},
        }

    def get_legal_identifiers(self, obj):
        """Format legal identifiers as a readable string for display"""
        if not obj.legal_identifiers:
            return ""
        # legacy rows may hold a non-dict value written before validation existed
        if not isinstance(obj.legal_identifiers, dict):
            return str(obj.legal_identifiers)
        return "\n".join(
            [f"{key}: {value}" for key, value in obj.legal_identifiers.items()]
        )

    def get_subcontracts_count(self, obj):
        """Number of solutions where this entity is declared as a subcontractor.

        Powers the Entity detail view's "Used as subcontractor in N solutions"
        panel and the disabled-delete-button tooltip. Skipped on the list
        endpoint to avoid one COUNT per row (N+1); computed everywhere else
        (detail, direct serializer use, exports, tests).
        """
        if self.context.get("action") == "list":
            return 0
        return obj.subcontracts.count()

    def get_subcontracts_usage(self, obj):
        """Up to 50 solutions blocking deletion, with parent contract.

        Skipped on the list endpoint to avoid a per-row N+1; computed
        everywhere else.
        """
        if self.context.get("action") == "list":
            return []
        rows = obj.subcontracts.select_related("solution").order_by("solution__name")[
            :50
        ]
        return [
            {
                "id": str(row.id),
                "solution_id": str(row.solution_id),
                "solution_name": row.solution.name,
            }
            for row in rows
        ]

    class Meta:
        model = Entity
        exclude = []


class EntityWriteSerializer(BaseModelSerializer):
    # The default "Main" entity is created built-in (so it can't be deleted) but
    # is user-owned and fully editable — e.g. renamed to the org's name.
    BUILTIN_EDITABLE_FIELDS = "__all__"

    # Not a model field: the reason given for a tier change, kept on its
    # history row.
    tier_note = serializers.CharField(
        write_only=True, required=False, allow_blank=True, default=""
    )
    # Raises the tier to the solution floor shown on the tier card.
    apply_tier_floor = serializers.BooleanField(write_only=True, required=False)

    class Meta:
        model = Entity
        exclude = ["owned_folders"]
        read_only_fields = [
            "tier_source",
            "tier_set_at",
            "tier_value",
            "tier_response",
        ]

    def validate_tier(self, value):
        if value is not None and not value.is_visible:
            current = self.instance.tier_id if self.instance else None
            if value.id != current:
                raise serializers.ValidationError(_("This tier is hidden"))
        return value

    @transaction.atomic
    def create(self, validated_data):
        tier = validated_data.pop("tier", None)
        note = validated_data.pop("tier_note", "")
        validated_data.pop("apply_tier_floor", None)
        instance = super().create(validated_data)
        if tier is not None:
            set_entity_tier(instance, tier, user=self._user(), note=note)
        if criteria_of(instance) != UNRATED:
            record_change(instance, None, user=self._user())
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        note = validated_data.pop("tier_note", "")
        apply_floor = validated_data.pop("apply_tier_floor", False)
        has_tier = "tier" in validated_data
        tier = validated_data.pop("tier", None)
        previous = criteria_of(Entity.objects.select_for_update().get(pk=instance.pk))
        instance = super().update(instance, validated_data)
        record_change(instance, previous, user=self._user())
        if has_tier:
            set_entity_tier(instance, tier, user=self._user(), note=note)
        if (
            apply_floor
            and propagation_mode() != Propagation.OFF
            and (solution := below_floor(instance, self._user()))
        ):
            set_entity_tier(
                instance,
                solution.tier,
                source=TierSource.ROLLUP,
                user=self._user(),
                note=solution.name,
            )
        return instance

    def _user(self):
        request = self.context.get("request")
        return getattr(request, "user", None)

    def to_internal_value(self, data):
        """Convert None to empty string for CharField DORA fields before validation"""
        dora_char_fields = [
            "country",
            "currency",
            "dora_entity_type",
            "dora_entity_hierarchy",
            "dora_provider_person_type",
        ]
        for field in dora_char_fields:
            if field in data and data[field] is None:
                data[field] = ""
        return super().to_internal_value(data)

    def validate_legal_identifiers(self, value):
        """
        Validate legal identifiers, ensuring LEI is exactly 20 characters if provided.
        """
        if not isinstance(value, dict):
            raise serializers.ValidationError(_("Legal identifiers must be an object"))
        if value:
            lei = value.get("LEI", "")
            # Strip whitespace and check if LEI exists
            if lei:
                lei_stripped = lei.strip()
                if lei_stripped and len(lei_stripped) != 20:
                    raise serializers.ValidationError(_("leiLengthError"))
        return value

    def validate_parent_entity(self, value):
        """
        Validate that an entity cannot be set as its own parent.
        """
        if value and self.instance and value.id == self.instance.id:
            raise serializers.ValidationError(
                _("An entity cannot be set as its own parent")
            )
        return value


class EntityImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    owned_folders = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)
    parent_entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    relationship = serializers.SlugRelatedField(
        slug_field="name", read_only=True, many=True
    )
    # By key: names are free to change, keys never do.
    tier = serializers.SlugRelatedField(slug_field="key", read_only=True)

    class Meta:
        model = Entity
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "is_active",
            "mission",
            "reference_link",
            "owned_folders",
            "parent_entity",
            "default_dependency",
            "default_penetration",
            "default_maturity",
            "default_trust",
            "legal_identifiers",
            "address",
            "country",
            "currency",
            "dora_entity_type",
            "dora_entity_hierarchy",
            "dora_assets_value",
            "dora_competent_authority",
            "dora_provider_person_type",
            "created_at",
            "updated_at",
            "relationship",
            "tier",
        ]


class EntityAssessmentImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    perimeter = HashSlugRelatedField(slug_field="pk", read_only=True)
    entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    compliance_assessment = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidence = HashSlugRelatedField(slug_field="pk", read_only=True)
    solutions = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)

    class Meta:
        model = EntityAssessment
        # authors / reviewers / representatives are User/Actor relations that
        # are not part of a domain export, so they are intentionally omitted.
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "perimeter",
            "version",
            "status",
            "is_locked",
            "observation",
            "eta",
            "due_date",
            "criticality",
            "penetration",
            "dependency",
            "maturity",
            "trust",
            "conclusion",
            "expiry_date",
            "reference_link",
            "entity",
            "compliance_assessment",
            "evidence",
            "solutions",
            "created_at",
            "updated_at",
        ]


class RepresentativeImportExportSerializer(BaseModelSerializer):
    entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    email = serializers.EmailField(validators=[], required=False, allow_blank=True)

    class Meta:
        model = Representative
        # user (FK to iam.User) is intentionally omitted: users are not exported.
        fields = [
            "ref_id",
            "entity",
            "email",
            "first_name",
            "last_name",
            "phone",
            "role",
            "description",
            "is_preferred",
            "created_at",
            "updated_at",
        ]


class SolutionImportExportSerializer(BaseModelSerializer):
    provider_entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    recipient_entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    assets = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)
    tier = serializers.SlugRelatedField(slug_field="key", read_only=True)

    class Meta:
        model = Solution
        # owner (M2M to core.Actor) is intentionally omitted.
        fields = [
            "ref_id",
            "name",
            "description",
            "provider_entity",
            "recipient_entity",
            "is_active",
            "reference_link",
            "criticality",
            "tier",
            "assets",
            "dora_ict_service_type",
            "storage_of_data",
            "data_location_storage",
            "data_location_processing",
            "dora_data_sensitiveness",
            "dora_reliance_level",
            "dora_substitutability",
            "dora_non_substitutability_reason",
            "dora_has_exit_plan",
            "dora_reintegration_possibility",
            "dora_discontinuing_impact",
            "dora_alternative_providers_identified",
            "dora_alternative_providers",
            "created_at",
            "updated_at",
        ]


class SolutionSubcontractorImportExportSerializer(BaseModelSerializer):
    solution = HashSlugRelatedField(slug_field="pk", read_only=True)
    subcontractor = HashSlugRelatedField(slug_field="pk", read_only=True)
    recipient = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = SolutionSubcontractor
        fields = [
            "solution",
            "subcontractor",
            "recipient",
            "created_at",
            "updated_at",
        ]


class ContractImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    provider_entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    beneficiary_entity = HashSlugRelatedField(slug_field="pk", read_only=True)
    overarching_contract = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidences = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)
    solutions = HashSlugRelatedField(slug_field="pk", many=True, read_only=True)

    class Meta:
        model = Contract
        # owner (M2M to core.Actor) is intentionally omitted.
        fields = [
            "ref_id",
            "name",
            "description",
            "folder",
            "provider_entity",
            "beneficiary_entity",
            "overarching_contract",
            "evidences",
            "solutions",
            "status",
            "start_date",
            "end_date",
            "dora_contractual_arrangement",
            "currency",
            "annual_expense",
            "termination_reason",
            "is_intragroup",
            "dora_exclude",
            "governing_law_country",
            "notice_period_entity",
            "notice_period_provider",
            "created_at",
            "updated_at",
        ]


class EntityAssessmentReadSerializer(CustomFieldsSerializerMixin, BaseModelSerializer):
    # Bare, so the value carries `str` and the table can render it as a link to the
    # audit. Only `.id` is read elsewhere.
    compliance_assessment = FieldsRelatedField()
    completion = serializers.SerializerMethodField()
    review_progress = serializers.SerializerMethodField()
    assignment_status = serializers.SerializerMethodField()
    questionnaire_sent_at = serializers.SerializerMethodField()
    compliance_overview = serializers.SerializerMethodField()
    evidence = FieldsRelatedField()
    perimeter = FieldsRelatedField()
    entity = FieldsRelatedField()
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    solutions = FieldsRelatedField(many=True)
    representatives = FieldsRelatedField(many=True)
    authors = FieldsRelatedField(many=True)
    reviewers = FieldsRelatedField(many=True)
    validation_flows = ValidationFlowsField()

    def get_completion(self, obj):
        """How far the third party has got: the respondent's number, not `review_progress`."""
        audit_id = obj.compliance_assessment_id
        if not audit_id:
            return None
        cached = (self.context.get("optimized_data") or {}).get("completion")
        if cached is not None and audit_id in cached:
            return cached[audit_id]
        from core.utils import compute_respondent_progress

        audit = obj.compliance_assessment
        return compute_respondent_progress(
            audit, audit.get_requirement_assessments(include_non_assessable=False)
        )

    def get_review_progress(self, obj):
        """How much of the audit the auditor has assessed."""
        audit_id = obj.compliance_assessment_id
        if not audit_id:
            return None
        cached = (self.context.get("optimized_data") or {}).get("review_progress")
        if cached is not None and audit_id in cached:
            return cached[audit_id]
        return obj.compliance_assessment.progress

    def get_compliance_overview(self, obj):
        """The questionnaire's compliance split and global score, so the third-party
        record shows what the audit page shows. None when there is no questionnaire,
        or when the questionnaire's own folder is out of the reader's reach."""
        audit_id = obj.compliance_assessment_id
        if not audit_id:
            return None
        from core.models import ComplianceAssessment
        from core.utils import compliance_overview
        from iam.models import RoleAssignment

        optimized = self.context.get("optimized_data") or {}
        viewable = optimized.get("viewable_audits")
        if viewable is None:
            request = self.context.get("request")
            if not RoleAssignment.is_object_accessible(
                getattr(request, "user", None), "view", ComplianceAssessment, audit_id
            ):
                return None
        elif audit_id not in viewable:
            return None
        cached = optimized.get("compliance_overview")
        if cached is not None:
            return cached.get(audit_id)
        return compliance_overview(obj.compliance_assessment)

    def get_assignment_status(self, obj):
        """Where the questionnaire stands with its respondent: the least advanced assignment."""
        audit_id = obj.compliance_assessment_id
        if not audit_id:
            return None
        cached = (self.context.get("optimized_data") or {}).get("assignment_statuses")
        if cached is not None:
            statuses = cached.get(audit_id, [])
        else:
            statuses = list(
                obj.compliance_assessment.requirement_assignments.values_list(
                    "status", flat=True
                )
            )
        if not statuses:
            return None
        order = [s.value for s in RequirementAssignment.WORKFLOW_ORDER]
        return min(statuses, key=lambda s: order.index(s) if s in order else len(order))

    def get_questionnaire_sent_at(self, obj):
        audit_id = obj.compliance_assessment_id
        if not audit_id:
            return None
        cached = (self.context.get("optimized_data") or {}).get("sent_at")
        if cached is not None:
            return cached.get(audit_id)
        return obj.compliance_assessment.requirement_assignments.aggregate(
            last=Max("last_sent_at")
        )["last"]

    class Meta:
        model = EntityAssessment
        exclude = ["penetration", "dependency", "maturity", "trust"]


class EntityAssessmentWriteSerializer(
    CollectionMembershipMixin,
    CustomFieldsSerializerMixin,
    AssignmentNotificationMixin,
    BaseModelSerializer,
):
    assignment_notifications = {
        "authors": "object_assignment",
        "reviewers": "object_review_assignment",
    }

    create_audit = serializers.BooleanField(default=False)
    framework = serializers.PrimaryKeyRelatedField(
        queryset=Framework.objects.all(), required=False
    )
    selected_implementation_groups = serializers.ListField(
        child=serializers.CharField(), required=False
    )
    link_audit = serializers.PrimaryKeyRelatedField(
        queryset=ComplianceAssessment.objects.all(), required=False, allow_null=True
    )
    # Set on the audit the assessment creates, so the analyst configures respondent
    # visibility here instead of opening the audit afterwards.
    field_visibility = serializers.JSONField(required=False)

    def validate_field_visibility(self, value):
        from core.utils import validate_field_visibility

        return validate_field_visibility(value)

    def validate(self, attrs):
        # Before super(): custom fields are scoped against attrs["folder"].
        instance = self.instance
        perimeter = attrs.get("perimeter", getattr(instance, "perimeter", None))
        folder = attrs.get("folder", getattr(instance, "folder", None))
        new_perimeter = (
            instance is not None
            and "perimeter" in attrs
            and perimeter != instance.perimeter
        )
        # Global or no folder follows the perimeter, as in Assessment.save().
        if (
            perimeter
            and perimeter.folder
            and (new_perimeter or folder in (None, Folder.get_root_folder()))
        ):
            # Permission is checked only for a move the request asked for.
            requested = "folder" in attrs or "perimeter" in attrs
            attrs["folder"] = (
                self.validate_folder(perimeter.folder)
                if requested
                else perimeter.folder
            )
        entity = attrs.get("entity", getattr(instance, "entity", None))
        entity_changed = instance is None or entity != instance.entity
        if (
            instance is not None
            and entity_changed
            and instance.compliance_assessment_id is not None
        ):
            # The audit sits in the workspace of the entity it was sent to, with
            # that entity's other rounds: another entity's contacts would be let
            # into it.
            raise serializers.ValidationError(
                {"entity": ["entityAssessmentEntityLockedByAudit"]}
            )
        representatives = attrs.get("representatives")
        if representatives is None and entity_changed and instance is not None:
            representatives = list(instance.representatives.all())
        if representatives and not entity_changed:
            # Only users being added: a representative deleted earlier must not block edits.
            kept = set(instance.representatives.values_list("id", flat=True))
            representatives = [user for user in representatives if user.id not in kept]
        if entity and representatives:
            linked = set(
                Representative.objects.filter(
                    entity=entity, user__in=representatives
                ).values_list("user_id", flat=True)
            )
            if any(user.id not in linked for user in representatives):
                raise serializers.ValidationError(
                    {
                        "representatives": [
                            _("Every representative must represent the entity")
                        ]
                    }
                )
        return super().validate(attrs)

    def _extract_audit_data(self, validated_data):
        audit_data = {
            "create_audit": validated_data.pop("create_audit", False),
            "framework": validated_data.pop("framework", None),
            "selected_implementation_groups": validated_data.pop(
                "selected_implementation_groups", None
            ),
            "link_audit": validated_data.pop("link_audit", None),
            "field_visibility": validated_data.pop("field_visibility", None),
        }
        return audit_data

    def _lock_instance_without_audit(self, instance, field_name):
        locked = EntityAssessment.objects.select_for_update().get(pk=instance.pk)
        if getattr(locked, "compliance_assessment_id", None):
            raise serializers.ValidationError(
                {field_name: [_("An audit already exists for this assessment")]}
            )
        return locked

    def _make_enclave_folder(self, instance):
        from tprm.services import enclave_folder

        return enclave_folder(instance)

    def _finalize_linked_audit(self, instance, audit):
        """Shared tail for create/link."""
        from tprm.services import finalize_linked_audit

        finalize_linked_audit(instance, audit)

    def _create_audit(self, instance, audit_data):
        if not audit_data.get("framework"):
            raise serializers.ValidationError({"framework": [_("Framework required")]})

        from tprm.services import create_enclave_audit

        with transaction.atomic():
            locked = self._lock_instance_without_audit(instance, "create_audit")
            audit = create_enclave_audit(
                locked,
                audit_data["framework"],
                audit_data["selected_implementation_groups"],
                field_visibility=audit_data.get("field_visibility"),
            )
            # The service writes to the locked row; the serializer keeps working
            # with its own instance, and what follows (respondent assignment)
            # reads instance.compliance_assessment.
            instance.compliance_assessment = audit

    def _link_existing_audit(self, instance, audit_data):
        from tprm.services import move_audit_into_workspace

        with transaction.atomic():
            self._lock_instance_without_audit(instance, "link_audit")
            source_audit = ComplianceAssessment.objects.select_for_update().get(
                pk=audit_data["link_audit"].pk
            )
            # Linking relocates the audit itself, so the user needs
            # change_complianceassessment in the audit's current folder —
            # not this serializer's own change_entityassessment.
            self._check_object_perm(source_audit, "change", model=ComplianceAssessment)
            # Leaving its domain cuts the audit off from that domain's users.
            if (
                not instance.folder.get_sub_folders(include_self=True)
                .filter(pk=source_audit.folder_id)
                .exists()
            ):
                try:
                    self._check_object_perm(
                        source_audit, "delete", model=ComplianceAssessment
                    )
                except PermissionDenied:
                    raise serializers.ValidationError(
                        {"link_audit": ["linkAuditOtherDomainForbidden"]}
                    )
            if (
                EntityAssessment.objects.filter(compliance_assessment=source_audit)
                .exclude(pk=instance.pk)
                .exists()
            ):
                # i18n key resolved by the frontend (safeTranslate / messages/*.json)
                raise serializers.ValidationError(
                    {"link_audit": ["auditAlreadyLinkedToEntityAssessment"]}
                )

            audit = source_audit
            move_audit_into_workspace(audit, self._make_enclave_folder(instance))

            self._finalize_linked_audit(instance, audit)

    def _create_or_update_audit(self, instance, audit_data):
        if audit_data["create_audit"]:
            self._create_audit(instance, audit_data)
        elif audit_data.get("link_audit"):
            self._link_existing_audit(instance, audit_data)
        else:
            if instance.compliance_assessment:
                from tprm.services import sync_audit_schedule

                audit = instance.compliance_assessment
                # Editing the assessment's deadline has to reach the questionnaire.
                sync_audit_schedule(instance, audit)
                audit.reviewers.set(instance.reviewers.all())
                representatives = instance.representatives.all()
                audit.authors.set(
                    [rep.actor for rep in representatives if hasattr(rep, "actor")]
                )
                self._sync_requirement_assignment(audit, representatives)
            instance.save()

    def _sync_requirement_assignment(self, audit, representatives):
        from tprm.services import sync_requirement_assignment

        sync_requirement_assignment(audit, representatives)

    def _create_requirement_assignment(self, audit, representatives):
        self._sync_requirement_assignment(audit, representatives)

    def _assign_third_party_respondents(
        self,
        instance: EntityAssessment,
        third_party_users: set[User],
        old_third_party_users: set[User] = set(),
    ):
        from tprm.services import grant_respondent_access

        if instance.compliance_assessment:
            enclave = instance.compliance_assessment.folder
            respondents = grant_respondent_access(instance, third_party_users)
            if respondents is None:
                return
            # Never revoke someone the defaults just put back.
            for user in old_third_party_users - third_party_users:
                if not user.is_third_party:
                    logger.warning("User is not a third-party", user=user)
                # The workspace is shared by every round of the entity: dropping a
                # representative here must not cut them off from the others.
                if (
                    EntityAssessment.objects.filter(
                        compliance_assessment__folder=enclave, representatives=user
                    )
                    .exclude(pk=instance.pk)
                    .exists()
                ):
                    continue
                user.user_groups.remove(respondents)

    def create(self, validated_data):
        audit_data = self._extract_audit_data(validated_data)
        with transaction.atomic():
            instance = super().create(validated_data)
            self._create_or_update_audit(instance, audit_data)
            self._assign_third_party_respondents(
                instance, set(instance.representatives.all())
            )
        return instance

    def update(self, instance: EntityAssessment, validated_data):
        audit_data = self._extract_audit_data(validated_data)
        representatives = set(validated_data.get("representatives", []))
        old_representatives = set(instance.representatives.all()) - set(
            validated_data.get("representatives", [])
        )

        with transaction.atomic():
            instance = super().update(instance, validated_data)
            self._create_or_update_audit(instance, audit_data)
            newly_audited = bool(
                audit_data["create_audit"] or audit_data.get("link_audit")
            )
            if newly_audited:
                # Read back from the instance: the submitted list may have been empty
                # and filled from the entity when the audit was built.
                self._assign_third_party_respondents(
                    instance, set(instance.representatives.all()), old_representatives
                )
            elif "representatives" in validated_data:
                self._assign_third_party_respondents(
                    instance, representatives, old_representatives
                )
        return instance

    class Meta:
        model = EntityAssessment
        exclude = []
        read_only_fields = ["compliance_assessment"]


class EntityScoreReadSerializer(BaseModelSerializer):
    entity = FieldsRelatedField()
    provider = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()
    normalized_score = serializers.ReadOnlyField()

    class Meta:
        model = EntityScore
        exclude = []


class EntityScoreWriteSerializer(BaseModelSerializer):
    class Meta:
        model = EntityScore
        exclude = ["folder"]
        # Else the unique constraint becomes a validator that rejects a replay
        # before `create` can turn it into an update.
        validators = []

    def to_internal_value(self, data):
        """Accept the provider by name as well as by id: a feed knows "Bitsight",
        not a UUID."""
        provider = data.get("provider") if hasattr(data, "get") else None
        if isinstance(provider, str) and provider.strip():
            try:
                uuid.UUID(provider)
            except ValueError:
                providers = Terminology.objects.filter(
                    field_path=Terminology.FieldPath.ENTITY_SCORE_PROVIDER,
                    is_visible=True,
                )
                match = providers.filter(name__iexact=provider.strip()).first()
                if match is None:
                    known = ", ".join(sorted(providers.values_list("name", flat=True)))
                    raise serializers.ValidationError(
                        {
                            "provider": [
                                f"Unknown rating provider '{provider}'."
                                + (f" Known providers: {known}." if known else "")
                            ]
                        }
                    )
                data = data.copy()
                data["provider"] = str(match.id)
        return super().to_internal_value(data)

    @staticmethod
    def _existing_reading(validated_data):
        return EntityScore.objects.filter(
            entity=validated_data.get("entity"),
            provider=validated_data.get("provider"),
            as_of=validated_data.get("as_of"),
        ).first()

    def create(self, validated_data):
        """A feed re-run for the same reading corrects it instead of colliding. The
        retry covers a concurrent insert between the lookup and the write."""
        existing = self._existing_reading(validated_data)
        if existing is not None:
            return self.update(existing, validated_data)
        try:
            with transaction.atomic():
                return super().create(validated_data)
        except IntegrityError:
            existing = self._existing_reading(validated_data)
            if existing is None:
                raise
            return self.update(existing, validated_data)


class TierReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    entities_count = serializers.SerializerMethodField()
    solutions_count = serializers.SerializerMethodField()
    in_history = serializers.SerializerMethodField()

    def get_entities_count(self, obj):
        annotated = getattr(obj, "entities_count", None)
        return annotated if annotated is not None else obj.entities.count()

    def get_solutions_count(self, obj):
        annotated = getattr(obj, "solutions_count", None)
        return annotated if annotated is not None else obj.solutions.count()

    def get_in_history(self, obj) -> bool:
        annotated = getattr(obj, "in_history", None)
        if annotated is not None:
            return annotated
        return (
            EntityTierChange.objects.filter(Q(tier=obj) | Q(previous_tier=obj)).exists()
            or SolutionTierChange.objects.filter(
                Q(tier=obj) | Q(previous_tier=obj)
            ).exists()
        )

    class Meta:
        model = Tier
        exclude = []


class TierWriteSerializer(BaseModelSerializer):
    # The default scale is seeded as built-in so it cannot be deleted, but it is
    # the organisation's own: rename, recolour, reorder and hide all apply.
    BUILTIN_EDITABLE_FIELDS = "__all__"

    rank = serializers.IntegerField(min_value=1, required=False)

    class Meta:
        model = Tier
        exclude = ["folder", "builtin", "key"]

    def validate_rank(self, value):
        clash = Tier.objects.filter(rank=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError(_("Another tier already has this rank"))
        return value

    # A concurrent write can still take the rank (or key) between the check and
    # the insert: answer 400, not 500. Caught outside the atomic block, once it
    # has rolled back.
    def create(self, validated_data):
        try:
            with transaction.atomic():
                # New tiers go to the bottom: a scale is entered most critical
                # first, so each addition lands below the previous one.
                if "rank" not in validated_data:
                    validated_data["rank"] = Tier.make_room_at_the_bottom()
                return super().create(validated_data)
        except IntegrityError:
            raise serializers.ValidationError(
                _("Another tier changed meanwhile, try again")
            )

    def update(self, instance, validated_data):
        try:
            with transaction.atomic():
                return super().update(instance, validated_data)
        except IntegrityError:
            raise serializers.ValidationError(
                _("Another tier changed meanwhile, try again")
            )


class EntityTierChangeReadSerializer(BaseModelSerializer):
    entity = FieldsRelatedField()
    tier = FieldsRelatedField(["id", "name", "rank", "hexcolor"])
    previous_tier = FieldsRelatedField(["id", "name", "rank", "hexcolor"])
    changed_by = FieldsRelatedField(["id", "email"])
    folder = FieldsRelatedField(source="entity.folder")
    response = FieldsRelatedField(["id", "ref_id"])

    class Meta:
        model = EntityTierChange
        exclude = []


class EntityEbiosCriteriaChangeReadSerializer(BaseModelSerializer):
    entity = FieldsRelatedField()
    changed_by = FieldsRelatedField(["id", "email"])
    folder = FieldsRelatedField(source="entity.folder")
    response = FieldsRelatedField(["id", "ref_id"])
    calculation = serializers.SerializerMethodField()
    previous_calculation = serializers.SerializerMethodField()

    class Meta:
        model = EntityEbiosCriteriaChange
        exclude = []

    @staticmethod
    def _calculation(criteria):
        if not criteria:
            return ""
        c = criteria
        return f"({c['dependency']} × {c['penetration']}) ÷ ({c['maturity']} × {c['trust']})"

    def get_calculation(self, obj):
        return self._calculation(obj.criteria)

    def get_previous_calculation(self, obj):
        return self._calculation(obj.previous_criteria)


class SolutionTierChangeReadSerializer(BaseModelSerializer):
    solution = FieldsRelatedField()
    tier = FieldsRelatedField(["id", "name", "rank", "hexcolor"])
    previous_tier = FieldsRelatedField(["id", "name", "rank", "hexcolor"])
    changed_by = FieldsRelatedField(["id", "email"])
    folder = FieldsRelatedField(source="solution.provider_entity.folder")
    response = FieldsRelatedField(["id", "ref_id"])

    class Meta:
        model = SolutionTierChange
        exclude = []


class RepresentativeReadSerializer(BaseModelSerializer):
    entity = FieldsRelatedField()
    user = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    # Governing folder, derived the same way as backend enforcement
    # (Folder.get_folder path: entity.folder) so the frontend can scope checks.
    folder = FieldsRelatedField(source="entity.folder")
    # The language belongs to the account, so it reads the same here as on the user.
    language = serializers.SerializerMethodField()

    def get_language(self, obj):
        if not obj.user:
            return None
        code = obj.user.language_code()
        return dict(settings.LANGUAGES).get(code, code)

    class Meta:
        model = Representative
        exclude = []


class RepresentativeWriteSerializer(BaseModelSerializer):
    create_user = serializers.BooleanField(default=False)
    # Seeds the linked user's language: the questionnaire invitation is the first
    # thing a vendor contact ever sees of the product.
    language = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate_language(self, language):
        from iam.models import is_supported_language

        if language and not is_supported_language(language):
            raise serializers.ValidationError("unsupportedLanguage")
        return language

    def validate_entity(self, value):
        self._ensure_immutable("entity", value)
        return value

    def validate_create_user(self, value):
        from iam.delegation import is_delegated

        # creates a user account and emails an invitation: control plane
        if value and is_delegated():
            raise serializers.ValidationError("AI apps cannot create user accounts.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["language"] = (
            instance.user.get_preferences().get("lang") if instance.user else None
        )
        return data

    @staticmethod
    def _apply_language(user, language):
        if not user or not language:
            return
        preferences = user.get_preferences()
        preferences["lang"] = language
        user.preferences = preferences
        user.save(update_fields=["preferences"])

    def _create_or_update_user(self, instance, create_user, language=None):
        if not create_user:
            # The flag only says whether to mint an account; the language applies to
            # the linked one too.
            # Email match stays on third-party users: never an internal user's.
            self._apply_language(
                instance.user
                or User.objects.filter(
                    email=instance.email, is_third_party=True
                ).first(),
                language,
            )
            return
        user = User.objects.filter(
            email=instance.email,
        ).first()
        if not user:
            send_mail = mailer.mailing_enabled()
            try:
                user = User.objects.create_user(
                    email=instance.email,
                    first_name=instance.first_name,
                    last_name=instance.last_name,
                    is_third_party=True,
                    keep_local_login=True,
                    language=language,
                )
            except Exception as e:
                logger.error(e)
                user = User.objects.filter(email=instance.email).first()
                if user and send_mail:
                    if not user.is_third_party:
                        raise serializers.ValidationError(
                            {"email": "errorUserAlreadyExistsAsInternal"}
                        )
                    user.keep_local_login = True
                    user.save()
                    instance.user = user
                    instance.save()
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
        if not user.is_third_party:
            raise serializers.ValidationError(
                {"email": "errorUserAlreadyExistsAsInternal"}
            )
        # Only past the guard: the write commits, so applying it earlier would leave an
        # internal user's preference changed by a request that was refused.
        self._apply_language(user, language)
        user.keep_local_login = True
        user.save()
        instance.user = user
        instance.save()

    def create(self, validated_data):
        user = validated_data.pop("create_user", False)
        language = validated_data.pop("language", None)
        instance = super().create(validated_data)
        self._create_or_update_user(instance, user, language)
        return instance

    def update(self, instance, validated_data):
        user = validated_data.pop("create_user", False)
        language = validated_data.pop("language", None)
        instance = super().update(instance, validated_data)
        self._create_or_update_user(instance, user, language)
        return instance

    class Meta:
        model = Representative
        exclude = []
        # Linked only through create_user and the email: never to an arbitrary account.
        read_only_fields = ["user"]


class SolutionSubcontractorReadSerializer(BaseModelSerializer):
    """Nested rows inside SolutionReadSerializer.subcontracting_chain."""

    subcontractor = FieldsRelatedField()
    recipient = FieldsRelatedField()

    class Meta:
        model = SolutionSubcontractor
        fields = ["id", "subcontractor", "recipient"]


class SolutionSubcontractorWriteSerializer(serializers.Serializer):
    """
    Write shape for nested chain rows. Deliberately NOT a ModelSerializer —
    `solution` is set by the parent SolutionWriteSerializer from URL context,
    not accepted from the client. `id` is also ignored; the chain is fully
    replaced on each PATCH.

    `recipient` is optional — null means "direct provider" (the common case
    for fan-out entries directly under the provider).
    """

    subcontractor = serializers.PrimaryKeyRelatedField(queryset=Entity.objects.all())
    recipient = serializers.PrimaryKeyRelatedField(
        queryset=Entity.objects.all(), required=False, allow_null=True, default=None
    )


class SolutionAutocompleteSerializer(BaseModelSerializer):
    folder = FieldsRelatedField(source="provider_entity.folder")

    class Meta:
        model = Solution
        fields = ["id", "name", "ref_id", "folder"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["str"] = str(instance)
        return data


class SolutionReadSerializer(BaseModelSerializer):
    provider_entity = FieldsRelatedField()
    recipient_entity = FieldsRelatedField()
    # Governing folder, derived the same way as backend enforcement
    # (Folder.get_folder path: provider_entity.folder) so the frontend can scope checks.
    folder = FieldsRelatedField(source="provider_entity.folder")
    assets = FieldsRelatedField(many=True)
    contracts = FieldsRelatedField(many=True)
    owner = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(many=True)
    tier = FieldsRelatedField(["id", "key", "name", "rank", "hexcolor"])
    tier_response = FieldsRelatedField(["id", "ref_id"])
    subcontracting_chain = SolutionSubcontractorReadSerializer(
        many=True, read_only=True
    )
    # Raw EBA code (e.g. "eba_TA:S02"), not the display label.
    # So the frontend can map to translation via safeTranslate.
    dora_ict_service_type = serializers.CharField(default="")
    data_location_storage = serializers.CharField(
        source="get_data_location_storage_display", default=""
    )
    data_location_processing = serializers.CharField(
        source="get_data_location_processing_display", default=""
    )
    dora_data_sensitiveness = serializers.CharField(
        source="get_dora_data_sensitiveness_display", default=""
    )
    dora_reliance_level = serializers.CharField(
        source="get_dora_reliance_level_display", default=""
    )
    dora_substitutability = serializers.CharField(
        source="get_dora_substitutability_display", default=""
    )
    dora_non_substitutability_reason = serializers.CharField(
        source="get_dora_non_substitutability_reason_display", default=""
    )
    dora_has_exit_plan = serializers.CharField(
        source="get_dora_has_exit_plan_display", default=""
    )
    dora_reintegration_possibility = serializers.CharField(
        source="get_dora_reintegration_possibility_display", default=""
    )
    dora_discontinuing_impact = serializers.CharField(
        source="get_dora_discontinuing_impact_display", default=""
    )
    dora_alternative_providers_identified = serializers.CharField(
        source="get_dora_alternative_providers_identified_display", default=""
    )

    class Meta:
        model = Solution
        exclude = []


class SolutionWriteSerializer(AssignmentNotificationMixin, BaseModelSerializer):
    assignment_notifications = {"owner": "object_assignment"}

    # The chain is handled manually in create()/update() below. Declared here
    # so that `initial_data.get("subcontracting_chain")` is the surface we
    # inspect.
    subcontracting_chain = SolutionSubcontractorWriteSerializer(
        many=True, required=False
    )
    tier_note = serializers.CharField(
        write_only=True, required=False, allow_blank=True, default=""
    )

    def validate_provider_entity(self, value):
        self._ensure_immutable("provider_entity", value)
        return value

    def validate_tier(self, value):
        # A hidden tier stays on the solution that has it, never picked anew.
        if value is not None and not value.is_visible:
            current = self.instance.tier_id if self.instance else None
            if value.id != current:
                raise serializers.ValidationError(_("This tier is hidden"))
        return value

    def validate_subcontracting_chain(self, value):
        """
        Ensure client-side invariants before hitting the DB:
          - No duplicate subcontractor within a single write.
          - Subcontractor != recipient (self-loop).
          - Every recipient must be one of the submitted subcontractors.
          - No cycles in the recipient graph.
          - Subcontractor != direct provider (checked in update/create since
            only then do we have the bound Solution).
        """
        subs = [entry["subcontractor"] for entry in value]
        current = (
            set(
                self.instance.subcontracting_chain.values_list(
                    "subcontractor_id", flat=True
                )
            )
            if self.instance is not None
            else set()
        )
        self._check_m2m_visibility(
            {"subcontracting_chain": [s for s in subs if s.id not in current]}
        )
        sub_ids = {s.id for s in subs}
        if len(subs) != len(sub_ids):
            raise serializers.ValidationError(
                _("A subcontractor cannot appear twice in the same chain.")
            )

        # Build directed graph: subcontractor_id → recipient_id
        graph = {}
        for entry in value:
            recipient = entry.get("recipient")
            sub_id = entry["subcontractor"].id
            if recipient:
                if sub_id == recipient.id:
                    raise serializers.ValidationError(
                        _("A subcontractor cannot be its own recipient.")
                    )
                if recipient.id not in sub_ids:
                    raise serializers.ValidationError(
                        _(
                            "Recipient must be one of the submitted "
                            "subcontractors in the chain."
                        )
                    )
                graph[sub_id] = recipient.id

        # Cycle detection via DFS on the recipient graph.
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {sid: WHITE for sid in sub_ids}
        for start in sub_ids:
            if color[start] != WHITE:
                continue
            stack = [start]
            while stack:
                node = stack[-1]
                if color[node] == WHITE:
                    color[node] = GRAY
                    nxt = graph.get(node)
                    if nxt is not None:
                        if color[nxt] == GRAY:
                            raise serializers.ValidationError(
                                _("The subcontracting chain contains a cycle.")
                            )
                        if color[nxt] == WHITE:
                            stack.append(nxt)
                            continue
                color[node] = BLACK
                stack.pop()

        return value

    def _resolve_direct_provider(self, validated_data, instance):
        """Pull the direct provider id from the write data, falling back to instance."""
        provider = validated_data.get("provider_entity")
        if provider is not None:
            return provider.id if hasattr(provider, "id") else provider
        if instance is not None and instance.provider_entity_id is not None:
            return instance.provider_entity_id
        return None

    def _replace_chain(self, solution, chain_data, direct_provider_id):
        """
        Delete all existing SolutionSubcontractor rows for this solution and
        bulk-create the new set inside a single atomic transaction.

        Enforces the self-loop rule here (subcontractor != direct provider)
        because we need the bound solution to resolve it.
        """
        for entry in chain_data:
            if (
                direct_provider_id is not None
                and entry["subcontractor"].id == direct_provider_id
            ):
                raise serializers.ValidationError(
                    {
                        "subcontracting_chain": [
                            _(
                                "A subcontractor cannot be the solution's "
                                "direct provider (rank 1 is implicit)."
                            )
                        ]
                    }
                )

        with transaction.atomic():
            SolutionSubcontractor.objects.filter(solution=solution).delete()
            if chain_data:
                try:
                    SolutionSubcontractor.objects.bulk_create(
                        [
                            SolutionSubcontractor(
                                solution=solution,
                                subcontractor=entry["subcontractor"],
                                recipient=entry.get("recipient"),
                            )
                            for entry in chain_data
                        ]
                    )
                except IntegrityError as exc:
                    raise serializers.ValidationError(
                        {
                            "subcontracting_chain": [
                                _("Chain modified by another user. Refresh and retry.")
                            ],
                        }
                    ) from exc

    def to_internal_value(self, data):
        """Convert None to empty string for CharField DORA fields before validation"""
        dora_char_fields = [
            "dora_ict_service_type",
            "data_location_storage",
            "data_location_processing",
            "dora_data_sensitiveness",
            "dora_reliance_level",
            "dora_substitutability",
            "dora_non_substitutability_reason",
            "dora_has_exit_plan",
            "dora_reintegration_possibility",
            "dora_discontinuing_impact",
            "dora_alternative_providers_identified",
        ]
        for field in dora_char_fields:
            if field in data and data[field] is None:
                data[field] = ""
        return super().to_internal_value(data)

    def create(self, validated_data):
        chain_data = validated_data.pop("subcontracting_chain", _CHAIN_UNSET)
        tier = validated_data.pop("tier", None)
        note = validated_data.pop("tier_note", "")
        with transaction.atomic():
            solution = super().create(validated_data)
            if tier is not None:
                set_solution_tier(solution, tier, user=self._user(), note=note)
            if chain_data is not _CHAIN_UNSET:
                self._replace_chain(solution, chain_data, solution.provider_entity_id)
        self._log_chain_event(solution, chain_data, is_create=True)
        return solution

    def update(self, instance, validated_data):
        # Distinguish "omit the field" (leave chain untouched) from "send []"
        # (explicitly clear). `initial_data` preserves the raw presence signal
        # even after validated_data.pop() mutations.
        chain_sent = "subcontracting_chain" in self.initial_data
        chain_data = validated_data.pop("subcontracting_chain", _CHAIN_UNSET)
        note = validated_data.pop("tier_note", "")
        has_tier = "tier" in validated_data
        tier = validated_data.pop("tier", None)
        was_active = instance.is_active

        with transaction.atomic():
            solution = super().update(instance, validated_data)
            if has_tier:
                set_solution_tier(solution, tier, user=self._user(), note=note)
            if solution.is_active and not was_active:
                raise_to_floor(solution.provider_entity)
            if chain_sent:
                direct_provider_id = self._resolve_direct_provider(
                    validated_data, solution
                )
                self._replace_chain(
                    solution,
                    chain_data if chain_data is not _CHAIN_UNSET else [],
                    direct_provider_id,
                )
        if chain_sent:
            self._log_chain_event(
                solution,
                chain_data if chain_data is not _CHAIN_UNSET else [],
            )
        return solution

    def _user(self):
        request = self.context.get("request")
        return getattr(request, "user", None)

    def _log_chain_event(self, solution, chain_data, is_create=False):
        """Emit structured audit log for chain mutations (post-commit)."""
        if chain_data is _CHAIN_UNSET or chain_data is None:
            return
        request = self.context.get("request")
        user_id = getattr(getattr(request, "user", None), "id", None)
        logger.info(
            "solution.subcontracting_chain.updated",
            solution_id=str(solution.id),
            user_id=str(user_id) if user_id else None,
            chain_length=len(chain_data),
            is_create=is_create,
            subcontractor_ids=[str(entry["subcontractor"].id) for entry in chain_data],
        )

    class Meta:
        model = Solution
        exclude = ["recipient_entity"]
        read_only_fields = [
            "tier_source",
            "tier_set_at",
            "tier_value",
            "tier_response",
        ]


class ContractReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    owner = FieldsRelatedField(many=True)
    provider_entity = FieldsRelatedField()
    beneficiary_entity = FieldsRelatedField()
    evidences = FieldsRelatedField(many=True)
    solutions = FieldsRelatedField(many=True)
    overarching_contract = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    validation_flows = ValidationFlowsField()

    class Meta:
        model = Contract
        exclude = []


class ContractWriteSerializer(AssignmentNotificationMixin, BaseModelSerializer):
    assignment_notifications = {"owner": "object_assignment"}

    class Meta:
        model = Contract
        exclude = []

    def validate_overarching_contract(self, value):
        """
        Validate that a contract cannot be set as its own overarching contract.
        """
        if value and self.instance and value.id == self.instance.id:
            raise serializers.ValidationError(
                _("A contract cannot be set as its own overarching contract")
            )
        return value
