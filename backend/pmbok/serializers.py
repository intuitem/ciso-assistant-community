from dateutil.relativedelta import relativedelta
from django.db import transaction
from rest_framework import serializers

from core.asset_tiers import replan
from core.models import (
    PresetJourney,
    PresetJourneyStep,
    Terminology,
    ValidationFlow,
)
from core.serializers import BaseModelSerializer
from core.serializer_fields import FieldsRelatedField, PathField, ValidationFlowsField
from custom_fields.serializers import CustomFieldsSerializerMixin
from doc_management.access import readable_ids
from doc_management.models import DocumentContainer
from pmbok.models import (
    GenericCollection,
    Accreditation,
    Project,
    ResponsibilityRole,
    ResponsibilityMatrix,
    ResponsibilityMatrixActivity,
    ResponsibilityMatrixActor,
    ResponsibilityAssignment,
)
from pmbok.security_status import sign_off


class CollectionItemsVisibilityMixin:
    def _viewable_ids(self, model):
        request = self.context.get("request")
        if model is not DocumentContainer or request is None:
            return super()._viewable_ids(model)
        cache = self.context.setdefault("readable_ids", {})
        if model not in cache:
            cache[model] = readable_ids(request.user, model)
        return cache[model]


class GenericCollectionReadSerializer(
    CollectionItemsVisibilityMixin, BaseModelSerializer
):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    dependencies = FieldsRelatedField(many=True)
    projects = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)

    class Meta:
        model = GenericCollection
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if isinstance(self.parent, serializers.ListSerializer):
            return data
        related = FieldsRelatedField(["id", "status"], many=True)
        for name, queryset in GenericCollection.ITEM_TYPES.items():
            data[name] = related.to_representation(
                instance.get_items(name).filter(
                    pk__in=self._viewable_ids(queryset.model)
                )
            )
        return data


class GenericCollectionWriteSerializer(
    CollectionItemsVisibilityMixin, BaseModelSerializer
):
    class Meta:
        model = GenericCollection
        fields = "__all__"

    def get_fields(self):
        fields = super().get_fields()
        for name, queryset in GenericCollection.ITEM_TYPES.items():
            fields[name] = serializers.PrimaryKeyRelatedField(
                many=True, required=False, write_only=True, queryset=queryset.all()
            )
        return fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for name, queryset in GenericCollection.ITEM_TYPES.items():
            data[name] = [
                str(pk)
                for pk in instance.get_items(name)
                .filter(pk__in=self._viewable_ids(queryset.model))
                .values_list("pk", flat=True)
            ]
        return data

    def _pop_items(self, validated_data):
        return {
            name: validated_data.pop(name)
            for name in GenericCollection.ITEM_TYPES
            if name in validated_data
        }

    def _set_items(self, instance, items):
        for name, objects in items.items():
            hidden = instance.get_items(name).exclude(
                pk__in=self._viewable_ids(GenericCollection.ITEM_TYPES[name].model)
            )
            instance.set_items(name, [*objects, *hidden])

    def create(self, validated_data):
        items = self._pop_items(validated_data)
        with transaction.atomic():
            instance = super().create(validated_data)
            self._set_items(instance, items)
        return instance

    def update(self, instance, validated_data):
        items = self._pop_items(validated_data)
        with transaction.atomic():
            instance = super().update(instance, validated_data)
            self._set_items(instance, items)
        return instance


class AccreditationReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    asset = FieldsRelatedField()
    author = FieldsRelatedField()
    authority = FieldsRelatedField()
    linked_collection = FieldsRelatedField()
    collection_data = serializers.SerializerMethodField()
    checklist = FieldsRelatedField()
    decision_evidence = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    status = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    status_hexcolor = serializers.CharField(source="status.hexcolor", default="")
    category_hexcolor = serializers.CharField(source="category.hexcolor", default="")
    checklist_progress = serializers.SerializerMethodField()
    validation_flows = ValidationFlowsField()

    def get_status(self, obj):
        return obj.status.get_name_translated

    def get_category(self, obj):
        return obj.category.get_name_translated

    def get_collection_data(self, obj):
        if obj.linked_collection:
            return GenericCollectionReadSerializer(
                obj.linked_collection, context=self.context
            ).data
        return None

    def get_checklist_progress(self, obj):
        if obj.checklist:
            return obj.checklist.progress
        return None

    class Meta:
        model = Accreditation
        fields = "__all__"


class AccreditationWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Accreditation
        fields = "__all__"

    def validate(self, data):
        commission_date = data.get(
            "commission_date",
            getattr(getattr(self, "instance", None), "commission_date", None),
        )
        duration_months = data.get(
            "duration_months",
            getattr(getattr(self, "instance", None), "duration_months", None),
        )

        if commission_date and duration_months and not data.get("expiry_date"):
            data["expiry_date"] = commission_date + relativedelta(
                months=duration_months
            )

        return super().validate(data)


class ProjectReadSerializer(CustomFieldsSerializerMixin, BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    owner = FieldsRelatedField()
    sponsor = FieldsRelatedField()
    parent_project = FieldsRelatedField()
    sub_projects = FieldsRelatedField(many=True)
    linked_collection = FieldsRelatedField()
    responsibility_matrices = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    status = FieldsRelatedField(["id", "name", "hexcolor"])
    health = FieldsRelatedField(["id", "name", "hexcolor"])
    main_asset = FieldsRelatedField(
        ["id", {"security_tier": ["id", "name", "hexcolor"]}]
    )
    # The same asset, for the list's columns: `main_asset` shows its tier there.
    main_asset_name = FieldsRelatedField(["id"], source="main_asset")
    # With its id: a field without one is not masked when the asset is hidden.
    main_asset_lifecycle = FieldsRelatedField(
        ["id", {"lifecycle_stage": ["id", "name"]}], source="main_asset"
    )
    security_path = serializers.SerializerMethodField()
    sign_off = serializers.SerializerMethodField()

    def _viewable_journeys(self) -> set:
        if "viewable_journeys" not in self.context:
            self.context["viewable_journeys"] = set(self._viewable_ids(PresetJourney))
        return self.context["viewable_journeys"]

    def get_security_path(self, obj) -> dict | None:
        """Progress of the project's current journey."""
        journeys = obj.journeys.all()
        if not journeys or journeys[0].pk not in self._viewable_journeys():
            return None
        Status = PresetJourneyStep.Status
        statuses = [s.status for s in journeys[0].steps.all()]
        total = len(statuses) - statuses.count(Status.NOT_APPLICABLE)
        done = statuses.count(Status.DONE) + statuses.count(Status.SKIPPED)
        return {"id": str(journeys[0].id), "done": done, "total": total}

    def get_sign_off(self, obj) -> dict | None:
        journeys = obj.journeys.all()
        if not journeys or journeys[0].pk not in self._viewable_journeys():
            return None
        if "viewable_flows" not in self.context:
            self.context["viewable_flows"] = set(self._viewable_ids(ValidationFlow))
        return sign_off(journeys[0].steps.all(), self.context["viewable_flows"])

    class Meta:
        model = Project
        fields = "__all__"


class ProjectWriteSerializer(CustomFieldsSerializerMixin, BaseModelSerializer):
    status = serializers.PrimaryKeyRelatedField(
        queryset=Terminology.objects.filter(
            field_path=Terminology.FieldPath.PROJECT_STATUS, is_visible=True
        ),
        required=False,
        allow_null=True,
    )
    responsibility_matrices = serializers.PrimaryKeyRelatedField(
        queryset=ResponsibilityMatrix.objects.all(),
        many=True,
        required=False,
    )
    create_collection = serializers.BooleanField(
        write_only=True, required=False, default=True
    )

    class Meta:
        model = Project
        fields = "__all__"

    def create(self, validated_data):
        create_collection = validated_data.pop("create_collection", True)
        # Only the collection auto-created by Project.save() is subject to opt-out;
        # an explicitly provided collection is never touched.
        explicit_collection = validated_data.get("linked_collection")
        instance = super().create(validated_data)
        # linked_collection is on_delete=SET_NULL, so the FK clears automatically.
        if (
            not create_collection
            and not explicit_collection
            and instance.linked_collection_id
        ):
            instance.linked_collection.delete()
            instance.linked_collection = None
        return instance

    def update(self, instance, validated_data):
        validated_data.pop("create_collection", None)
        asset_id = instance.main_asset_id
        project = super().update(instance, validated_data)
        if project.main_asset and project.main_asset_id != asset_id:
            replan(project.main_asset)
        return project

    def validate(self, data):
        instance = getattr(self, "instance", None)

        def current(field):
            return data.get(field, getattr(instance, field, None) if instance else None)

        start = current("start_date")
        end = current("end_date")
        eta = current("eta")
        if start and end and end < start:
            raise serializers.ValidationError(
                {"end_date": "End date cannot be earlier than start date."}
            )
        if start and eta and eta < start:
            raise serializers.ValidationError(
                {"eta": "ETA cannot be earlier than start date."}
            )
        return super().validate(data)

    def validate_main_asset(self, value):
        if (
            self.instance
            and self.instance.main_asset_id != getattr(value, "pk", None)
            and self.instance.security_work_started()
        ):
            raise serializers.ValidationError("mainAssetLocked")
        return value

    def validate_parent_project(self, value):
        if value is None:
            return value
        instance = getattr(self, "instance", None)
        if instance is None:
            return value
        if value.pk == instance.pk:
            raise serializers.ValidationError("A project cannot be its own parent.")
        descendants = set()
        queue = list(
            Project.objects.filter(parent_project=instance.pk).values_list(
                "pk", flat=True
            )
        )
        while queue:
            current = queue.pop()
            if current in descendants:
                continue
            descendants.add(current)
            queue.extend(
                Project.objects.filter(parent_project=current).values_list(
                    "pk", flat=True
                )
            )
        if value.pk in descendants:
            raise serializers.ValidationError(
                "Setting this project as parent would create a cycle."
            )
        return value


class ResponsibilityRoleReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()

    class Meta:
        model = ResponsibilityRole
        fields = "__all__"


class ResponsibilityRoleWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ResponsibilityRole
        fields = "__all__"


class ResponsibilityMatrixReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    roles = FieldsRelatedField(
        ["id", "code", "name", "color", "order", "taxonomy"], many=True
    )
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    activities_count = serializers.SerializerMethodField()

    def get_activities_count(self, obj):
        return obj.activities.count()

    class Meta:
        model = ResponsibilityMatrix
        fields = "__all__"


class ResponsibilityMatrixWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ResponsibilityMatrix
        fields = "__all__"

    def create(self, validated_data):
        roles = validated_data.pop("roles", None)
        instance = super().create(validated_data)
        preset = instance.preset
        if not roles and preset != ResponsibilityMatrix.Preset.CUSTOM:
            instance.roles.set(
                ResponsibilityRole.objects.filter(
                    taxonomy=preset, builtin=True, is_visible=True
                )
            )
        elif roles:
            instance.roles.set(roles)
        return instance


class ResponsibilityMatrixActivityReadSerializer(BaseModelSerializer):
    matrix = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    task_templates = FieldsRelatedField(many=True)
    risk_assessments = FieldsRelatedField(many=True)
    compliance_assessments = FieldsRelatedField(many=True)
    findings_assessments = FieldsRelatedField(many=True)
    business_impact_analyses = FieldsRelatedField(many=True)
    assignments_count = serializers.SerializerMethodField()

    def get_assignments_count(self, obj):
        return obj.assignments.count()

    class Meta:
        model = ResponsibilityMatrixActivity
        fields = "__all__"


class ResponsibilityMatrixActivityWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ResponsibilityMatrixActivity
        fields = "__all__"

    def validate_matrix(self, value):
        self._ensure_immutable("matrix", value)
        return value


class ResponsibilityMatrixActorReadSerializer(BaseModelSerializer):
    matrix = FieldsRelatedField()
    actor = FieldsRelatedField()

    class Meta:
        model = ResponsibilityMatrixActor
        fields = "__all__"


class ResponsibilityMatrixActorWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ResponsibilityMatrixActor
        fields = "__all__"

    def validate_matrix(self, value):
        self._ensure_immutable("matrix", value)
        return value


class ResponsibilityAssignmentReadSerializer(BaseModelSerializer):
    activity = FieldsRelatedField()
    actor = FieldsRelatedField()
    role = FieldsRelatedField(["id", "code", "name", "color"])

    class Meta:
        model = ResponsibilityAssignment
        fields = "__all__"


class ResponsibilityAssignmentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = ResponsibilityAssignment
        fields = "__all__"

    def validate(self, data):
        activity = data.get(
            "activity", getattr(getattr(self, "instance", None), "activity", None)
        )
        role = data.get("role", getattr(getattr(self, "instance", None), "role", None))
        actor = data.get(
            "actor", getattr(getattr(self, "instance", None), "actor", None)
        )
        if activity and role and role not in activity.matrix.roles.all():
            raise serializers.ValidationError(
                {
                    "role": "Role is not part of this matrix's taxonomy. "
                    "Add it to the matrix first or pick a role already attached."
                }
            )
        # Mirrors cycle_cell: blocks POST/PATCH from creating rows for off-matrix actors.
        if (
            activity
            and actor
            and not activity.matrix.matrix_actors.filter(actor=actor).exists()
        ):
            raise serializers.ValidationError(
                {"actor": "Actor is not a member of this matrix."}
            )
        return super().validate(data)
