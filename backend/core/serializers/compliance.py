import copy
from typing import Any

from django.db import transaction
from datetime import datetime


from core.models import *
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    PathField,
    ValidationFlowsField,
)
from ebios_rm.models import EbiosRMStudy

from iam.models import *

from rest_framework import serializers
from rest_framework.exceptions import APIException
from django.core.exceptions import ValidationError as DjangoValidationError

from .base import BaseModelSerializer, CollectionMembershipMixin, logger
from .iam_library import RequirementNodeReadSerializer
from .risk_assets import AssessmentReadSerializer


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
            from ..tasks import (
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
            from ..tasks import send_compliance_assessment_assignment_notification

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
