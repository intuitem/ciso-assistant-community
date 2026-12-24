import json

import jsonschema
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import gettext_lazy as _
import structlog
from rest_framework import serializers

from core.models import AppliedControl, OrganisationObjective
from core.serializers import (
    AssignmentNotificationMixin,
    BaseModelSerializer,
    ReferentialSerializer,
)
from core.serializer_fields import FieldsRelatedField, PathField
from metrology.models import (
    MetricDefinition,
    MetricInstance,
    CustomMetricSample,
    BuiltinMetricSample,
    Dashboard,
    DashboardWidget,
    normalize_frequency,
    whole_second,
)
from metrology.builtin_metrics import get_available_metrics_for_model

logger = structlog.getLogger(__name__)

QUALITATIVE_VALUE_SCHEMA = {
    "type": "object",
    "properties": {
        "choice_index": {
            "type": "integer",
            "minimum": 1,
        },
    },
    "required": ["choice_index"],
    "additionalProperties": False,
}

QUANTITATIVE_VALUE_SCHEMA = {
    "type": "object",
    "properties": {
        "result": {
            "type": "number",
        },
    },
    "required": ["result"],
    "additionalProperties": False,
}

VALUE_SCHEMA_BY_CATEGORY = {
    MetricDefinition.Category.QUALITATIVE: QUALITATIVE_VALUE_SCHEMA,
    MetricDefinition.Category.QUANTITATIVE: QUANTITATIVE_VALUE_SCHEMA,
}


def coerce_sample_value(value):
    """Clients before 3.21.5 sent (and stored) the value as a JSON string."""
    if not isinstance(value, str):
        return value
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError, TypeError:
        return value
    # Only a dict is a legacy encoding; anything else stays a string so the
    # value schema rejects it instead of slipping past the field's allow_null.
    return decoded if isinstance(decoded, dict) else value


# MetricDefinition serializers
class MetricDefinitionWriteSerializer(BaseModelSerializer):
    def validate_decimals(self, value):
        from metrology.models import MAX_DECIMALS

        if value is not None and value > MAX_DECIMALS:
            raise serializers.ValidationError(
                _("At most %(max)d decimals") % {"max": MAX_DECIMALS}
            )
        return value

    def validate_choices_definition(self, value):
        if value is None:
            return value

        if isinstance(value, list):
            for choice in value:
                if not isinstance(choice, dict):
                    raise serializers.ValidationError(
                        _("Each choice definition must include a non-empty REF_ID.")
                    )

                ref_id = choice.get("ref_id")
                if not isinstance(ref_id, str) or not ref_id.strip():
                    raise serializers.ValidationError(
                        _("Each choice definition must include a non-empty REF_ID.")
                    )

        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from metrology.derived import validate_formula

        datasets = attrs.get(
            "datasets",
            getattr(self.instance, "datasets", None) if self.instance else None,
        )
        expression = attrs.get(
            "expression",
            getattr(self.instance, "expression", "") if self.instance else "",
        )
        inputs = attrs.get(
            "inputs",
            getattr(self.instance, "inputs", None) if self.instance else None,
        )
        errors = validate_formula(datasets, expression, inputs, self.instance)
        if errors:
            # One list under `expression`: the form shows the formula as one
            # block, and the codes travel in the messages for the editor.
            raise serializers.ValidationError(
                {"expression": [message for _code, message in errors]}
            )
        if (
            self.instance is not None
            and "category" in attrs
            and attrs["category"] != self.instance.category
            and self.instance.category == MetricDefinition.Category.QUANTITATIVE
        ):
            # Formulas reading this metric read numbers: a level result would
            # skip every one of their periods and drop their history. The
            # same refusal the compose drawer makes.
            from metrology.series import dependents_of

            if dependents_of(self.instance):
                raise serializers.ValidationError(
                    {
                        "category": [
                            _(
                                "Other formulas read this metric as a number: its "
                                "result type cannot change while they do"
                            )
                        ]
                    }
                )
        return attrs

    class Meta:
        model = MetricDefinition
        exclude = ["translations"]


class InlineMetricDefinitionSerializer(MetricDefinitionWriteSerializer):
    """The definition written with a metric made in one step: its own
    columns only. The domain and, unless given, the name come from the
    metric; a library, formula or labels are never set from the form."""

    class Meta:
        model = MetricDefinition
        extra_kwargs = {"name": {"required": False, "allow_blank": True}}
        fields = [
            "name",
            "description",
            "ref_id",
            "category",
            "unit",
            "choices_definition",
            "higher_is_better",
            "decimals",
            "default_target",
            "default_collection_frequency",
        ]


class MetricDefinitionReadSerializer(ReferentialSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id"])
    unit = FieldsRelatedField(["name", "id"])
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    is_derived = serializers.BooleanField(read_only=True)
    # Where the definition's metrics stand for the period being collected.
    collection = serializers.SerializerMethodField()

    class Meta:
        model = MetricDefinition
        exclude = ["translations"]

    def get_collection(self, obj):
        # Computed once for the whole page, not per row.
        root = self.root
        cache = getattr(root, "_collection_summaries", None)
        if cache is None:
            from metrology.collection import summaries

            request = self.context.get("request")
            if request is None:
                return None
            page = root.instance if isinstance(root.instance, (list, tuple)) else None
            if page is None:
                try:
                    page = list(root.instance)
                except TypeError:
                    page = [obj]
            cache = root._collection_summaries = summaries(page, request.user)
        return cache.get(obj.id)


# MetricInstance serializers
class MetricInstanceWriteSerializer(AssignmentNotificationMixin, BaseModelSerializer):
    assignment_notifications = {"owner": "object_assignment"}

    # A metric made in one step: the definition's fields, written with the
    # metric instead of a `metric_definition` picked beforehand. The
    # definition is created in the metric's domain, named after the metric.
    # Null when a definition is picked instead: the form always sends both.
    definition = InlineMetricDefinitionSerializer(
        write_only=True, required=False, allow_null=True
    )

    organisation_objectives = serializers.PrimaryKeyRelatedField(
        queryset=OrganisationObjective.objects.all(),
        many=True,
        required=False,
    )
    applied_controls = serializers.PrimaryKeyRelatedField(
        queryset=AppliedControl.objects.all(),
        many=True,
        required=False,
    )

    def to_internal_value(self, data):
        # A deprecated frequency name stands for the value it was renamed to.
        frequency = data.get("collection_frequency")
        current = normalize_frequency(frequency)
        if current != frequency:
            data = data.copy()
            data["collection_frequency"] = current
        return super().to_internal_value(data)

    def create(self, validated_data):
        from rest_framework.exceptions import PermissionDenied

        from metrology.definitions import create_metric

        inline = validated_data.pop("definition", None)
        if inline is None:
            return self._create_with_defaults(validated_data)
        fields = dict(inline)
        name = fields.pop("name", None) or validated_data["name"]

        def new_instance(definition):
            return self._create_with_defaults(
                {**validated_data, "metric_definition": definition}
            )

        try:
            _definition, instance = create_metric(
                self.context["request"].user,
                validated_data["folder"],
                name,
                fields,
                new_instance,
            )
        except PermissionError:
            raise PermissionDenied(
                {"folder": "You do not have permission to add objects in this folder"}
            )
        return instance

    def _create_with_defaults(self, validated_data):
        definition = validated_data["metric_definition"]
        # A metric from a definition starts with the definition's defaults
        # unless the form says otherwise.
        if validated_data.get("collection_frequency") is None:
            validated_data["collection_frequency"] = (
                definition.default_collection_frequency
            )
        if (
            "target_value" not in validated_data
            and definition.default_target is not None
        ):
            validated_data["target_value"] = definition.default_target
        return super().create(validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("definition", None)
        # Check if folder is being changed
        new_folder = validated_data.get("folder")
        if new_folder and new_folder != instance.folder:
            # Cascade folder change to all child CustomMetricSamples
            instance.samples.update(folder=new_folder)

        return super().update(instance, validated_data)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from metrology.compose import unreadable_picks
        from metrology.series import validate_input_choices

        def current(name):
            return attrs.get(name, getattr(self.instance, name, None))

        inline = attrs.get("definition")
        if self.instance is None and not attrs.get("metric_definition") and not inline:
            raise serializers.ValidationError(
                {"metric_definition": [_("This field is required.")]}
            )
        if (
            self.instance is not None
            and "metric_definition" in attrs
            and attrs["metric_definition"] is None
        ):
            raise serializers.ValidationError(
                {"metric_definition": [_("This field may not be null.")]}
            )
        if inline and attrs.get("metric_definition") and self.instance is None:
            raise serializers.ValidationError(
                {"definition": [_("Pick a definition or define one, not both")]}
            )

        # A pick names an instance whose values the formula will show: one
        # the author may not read must not be theirs to pick.
        request = self.context.get("request")
        if "input_choices" in attrs and request is not None:
            if unreadable_picks(
                request.user,
                attrs["input_choices"],
                getattr(self.instance, "input_choices", None),
            ):
                raise serializers.ValidationError(
                    {"input_choices": [_("A picked metric instance does not exist")]}
                )

        if (
            "input_choices" in attrs
            or "folder" in attrs
            or "metric_definition" in attrs
        ):
            errors = validate_input_choices(
                current("metric_definition"),
                current("folder"),
                current("input_choices"),
            )
            if errors:
                raise serializers.ValidationError({"input_choices": errors})
        return attrs

    class Meta:
        model = MetricInstance
        fields = "__all__"
        # The sampler's own bookkeeping: a client stamping last_computed_at
        # in the future would stop the instance from ever being computed.
        # The collection task is generated for the metric, never picked.
        read_only_fields = [
            "last_computed_at",
            "last_computation_error",
            "recompute_from",
            "collection_task",
        ]
        # Absent or null while an inline definition is written with the metric.
        extra_kwargs = {"metric_definition": {"required": False, "allow_null": True}}


class MetricInstanceReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    is_derived = serializers.BooleanField(read_only=True)
    folder = FieldsRelatedField()
    metric_definition = FieldsRelatedField(
        [
            "name",
            "ref_id",
            "id",
            "category",
            {"unit": ["name", "id"]},
            "choices_definition",
            "higher_is_better",
            "decimals",
            "default_target",
            "default_collection_frequency",
        ]
    )
    collection_task = FieldsRelatedField(["id", "name"])
    owner = FieldsRelatedField(many=True)
    organisation_objectives = FieldsRelatedField(many=True)
    applied_controls = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    evidences = FieldsRelatedField(["name", "id"])
    status = serializers.CharField(source="get_status_display", read_only=True)
    status_code = serializers.CharField(source="status", read_only=True)
    collection_frequency = serializers.CharField(
        source="get_collection_frequency_display", read_only=True
    )
    # The label above is for reading; the value names the period a typed
    # value answers for.
    collection_frequency_value = serializers.CharField(
        source="collection_frequency", read_only=True
    )
    current_value = serializers.SerializerMethodField()
    raw_value = serializers.SerializerMethodField()
    unit = serializers.SerializerMethodField()
    last_refresh = serializers.DateTimeField(read_only=True)
    # Where the metric stands for the period being collected: recorded,
    # recorded late, due or late. Null when nobody types its values.
    collection = serializers.SerializerMethodField()

    class Meta:
        model = MetricInstance
        fields = "__all__"

    def get_collection(self, obj):
        from metrology.collection import collecting_now

        # The list prefetches samples: read from that cache, no query per row.
        return collecting_now(obj, obj.samples.all())

    def get_current_value(self, obj):
        """Get the current value (formatted with unit) from the latest sample"""
        return obj.current_value()

    def get_raw_value(self, obj):
        """Get the raw numeric/index value from the latest sample (without unit)"""
        return obj.raw_value()

    def get_unit(self, obj):
        """Get the unit from the metric definition"""
        if obj.unit:
            return {
                "id": str(obj.unit.id),
                "name": obj.unit.name,
            }
        return None


# CustomMetricSample serializers
# Shared by the write serializer and the viewset's destroy: the samples of a
# derived metric are the formula's, in every direction.
DERIVED_SAMPLE_READ_ONLY = (
    "This metric is computed from its formula; its samples cannot be written "
    "or deleted by hand"
)


class CustomMetricSampleWriteSerializer(BaseModelSerializer):
    def create(self, validated_data):
        """One sample per instance and second (CustomMetricSample.record): a
        sample for a second that already holds one replaces it, which takes
        the right to change samples as well as to add them."""
        metric_instance = validated_data.pop("metric_instance")
        timestamp = whole_second(validated_data.pop("timestamp"))
        folder = metric_instance.folder
        self._check_object_perm(validated_data, "add", folder=folder)
        # A period write replaces the period's value, a plain write the
        # second's: either takes the right to change. A period write landing
        # on a taken second replaces nothing (record() makes room for it).
        period = validated_data.get("period_start")
        replaces = (
            self._period_taken(metric_instance, period)
            if period is not None
            else self._taken(metric_instance, timestamp)
        )
        if replaces:
            self._check_object_perm(validated_data, "change", folder=folder)
        sample, _created = CustomMetricSample.record(
            metric_instance, timestamp, **validated_data
        )
        return sample

    @staticmethod
    def _taken(metric_instance, timestamp, other_than=None):
        return (
            CustomMetricSample.objects.exclude(source=CustomMetricSample.Source.DERIVED)
            .exclude(pk=other_than)
            .filter(metric_instance=metric_instance, timestamp=timestamp)
            .exists()
        )

    @staticmethod
    def _period_taken(metric_instance, period_start, other_than=None):
        return (
            CustomMetricSample.objects.exclude(pk=other_than)
            .filter(metric_instance=metric_instance, period_start=period_start)
            .exists()
        )

    def validate_value(self, value):
        return coerce_sample_value(value)

    def validate_timestamp(self, value):
        """Prevent creating samples with future timestamps"""
        from django.utils import timezone

        if value > timezone.now():
            raise serializers.ValidationError(
                "Cannot create metric samples with future timestamps."
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)

        target = attrs.get("metric_instance") or getattr(
            self.instance, "metric_instance", None
        )
        if target is not None and target.is_derived:
            # A derived series is its formula's: a typed-in point would
            # become the next computation's `previous`.
            raise serializers.ValidationError(
                {"metric_instance": DERIVED_SAMPLE_READ_ONLY}
            )
        if (
            self.instance is not None
            and ("timestamp" in attrs or "metric_instance" in attrs)
            and self._taken(
                target,
                whole_second(attrs.get("timestamp", self.instance.timestamp)),
                other_than=self.instance.pk,
            )
        ):
            # Creating replaces the sample of a taken second; moving one
            # there would silently drop the other, so it is refused.
            raise serializers.ValidationError(
                {"timestamp": _("Another sample of this metric holds this second")}
            )

        if attrs.get("period_start") is not None and target is not None:
            # The period a value answers for is a calendar period of the
            # metric's frequency: any moment inside it names it.
            from django.utils import timezone

            from metrology.series import period_start

            period = period_start(attrs["period_start"], target.collection_frequency)
            if period > timezone.now():
                raise serializers.ValidationError(
                    {"period_start": [_("The period has not started yet")]}
                )
            attrs["period_start"] = period
            if self.instance is not None and self._period_taken(
                target, period, other_than=self.instance.pk
            ):
                raise serializers.ValidationError(
                    {
                        "period_start": [
                            _("Another value of this metric answers for this period")
                        ]
                    }
                )

        if "value" in attrs:
            value = attrs["value"]
        elif self.instance is not None:
            value = coerce_sample_value(self.instance.value)
        else:
            value = CustomMetricSample._meta.get_field("value").get_default()
        if value is None:
            return attrs

        metric_instance = attrs.get("metric_instance") or getattr(
            self.instance, "metric_instance", None
        )
        if metric_instance is None:
            return attrs

        category = metric_instance.metric_definition.category
        schema = VALUE_SCHEMA_BY_CATEGORY.get(category)
        if schema is None:
            return attrs

        try:
            jsonschema.validate(value, schema)
        except jsonschema.exceptions.ValidationError as e:
            raise serializers.ValidationError({"value": e.message})

        if category == MetricDefinition.Category.QUALITATIVE:
            choice_index = value.get("choice_index")
            if not isinstance(choice_index, int):
                raise serializers.ValidationError(
                    {"value": "choice_index must be an integer, not a float."}
                )

        return attrs

    class Meta:
        model = CustomMetricSample
        exclude = ["folder"]
        # What wrote the sample is a fact the server records: through this
        # serializer, always a person. The period is the person's to say.
        read_only_fields = ["source"]
        # The (instance, second) constraint is record()'s to apply: a sample
        # for a taken second replaces it instead of being refused.
        validators = []


class CustomMetricSampleReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    metric_instance = FieldsRelatedField(
        ["name", "ref_id", "id", {"evidences": ["id", "name"]}]
    )
    evidence_revision = FieldsRelatedField(["id", "name", "version"])
    display_value = serializers.SerializerMethodField()
    raw_value = serializers.SerializerMethodField()

    class Meta:
        model = CustomMetricSample
        fields = "__all__"

    def get_display_value(self, obj):
        """Get the human-readable display value (with unit)"""
        return obj.display_value()

    def get_raw_value(self, obj):
        """Get the raw numeric/index value (without unit)"""
        return obj.raw_value()


# Dashboard serializers
class DashboardWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Dashboard
        fields = "__all__"


class DashboardReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    widget_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Dashboard
        fields = "__all__"


# DashboardWidget serializers
class DashboardWidgetWriteSerializer(BaseModelSerializer):
    # Accept model name and convert to ContentType
    target_model = serializers.CharField(
        write_only=True, required=False, allow_blank=True, allow_null=True
    )
    # Read-only field for edit form to display current model
    target_content_type_display = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = DashboardWidget
        fields = "__all__"
        extra_kwargs = {
            "target_content_type": {"required": False},
            "target_object_id": {"required": False},
            "metric_key": {"required": False},
            "metric_instance": {"required": False},
            "text_content": {"required": False},
        }

    def get_target_content_type_display(self, obj):
        """Get the content type model name for builtin metrics"""
        if obj.target_content_type:
            # Return the actual model class name (PascalCase) to match BUILTIN_METRICS keys
            model_class = obj.target_content_type.model_class()
            if model_class:
                return model_class.__name__
        return None

    def get_fields(self):
        fields = super().get_fields()
        # Ensure target_model is included
        fields["target_model"] = serializers.CharField(
            write_only=True, required=False, allow_blank=True, allow_null=True
        )
        return fields

    def validate(self, data):
        """Validate widget grid positioning and convert target_model to target_content_type"""
        data = super().validate(data)
        position_x = data.get("position_x", 0)
        width = data.get("width", 6)
        height = data.get("height", 2)

        if position_x < 0 or position_x > 11:
            raise serializers.ValidationError(
                {"position_x": "Position X must be between 0 and 11"}
            )
        if width < 1 or width > 12:
            raise serializers.ValidationError(
                {"width": "Width must be between 1 and 12"}
            )
        if position_x + width > 12:
            raise serializers.ValidationError(
                {"width": "Widget exceeds grid boundary (position_x + width > 12)"}
            )
        if height < 1:
            raise serializers.ValidationError({"height": "Height must be at least 1"})

        # Convert target_model to target_content_type
        target_model = data.pop("target_model", None)
        if target_model:  # Only process if not empty/null
            from django.contrib.contenttypes.models import ContentType

            try:
                content_type = ContentType.objects.get(model=target_model.lower())
                data["target_content_type"] = content_type
            except ContentType.DoesNotExist:
                raise serializers.ValidationError(
                    {"target_model": f"Unknown model: {target_model}"}
                )

        # Clean up empty builtin fields to avoid validation issues
        # If metric_key is empty string, set to None
        if data.get("metric_key") == "":
            data["metric_key"] = None
        # If target_object_id is empty string, set to None
        if data.get("target_object_id") == "":
            data["target_object_id"] = None
        # If text_content is empty string, set to None
        if data.get("text_content") == "":
            data["text_content"] = None

        # For partial updates (PATCH), check existing instance values if not in data
        instance = getattr(self, "instance", None)

        # Determine chart_type (from data or existing instance)
        if "chart_type" in data:
            chart_type = data.get("chart_type")
        elif instance:
            chart_type = instance.chart_type
        else:
            chart_type = DashboardWidget.ChartType.KPI_CARD

        # Text widgets don't need metric configuration
        is_text_widget = (
            chart_type == "text"
            or chart_type == DashboardWidget.ChartType.TEXT
            or data.get("text_content")
        )

        if is_text_widget:
            # Ensure chart_type is set to 'text'
            data["chart_type"] = "text"
            # Text widgets should not have metric fields - clear them if present
            if data.get("metric_instance") is not None:
                raise serializers.ValidationError(
                    {
                        "metric_instance": "Text widgets should not have a metric instance."
                    }
                )
            if data.get("target_content_type") is not None:
                raise serializers.ValidationError(
                    {
                        "target_content_type": "Text widgets should not have builtin metric fields."
                    }
                )
            return data

        # For non-text widgets: validate metric configuration
        # Must have either custom or builtin metric

        # Determine metric_instance value (from data or existing instance)
        if "metric_instance" in data:
            has_custom = data.get("metric_instance") is not None
        elif instance:
            has_custom = instance.metric_instance is not None
        else:
            has_custom = False

        # Determine target_content_type value (from data or existing instance)
        if "target_content_type" in data:
            has_builtin = data.get("target_content_type") is not None
        elif instance:
            has_builtin = instance.target_content_type is not None
        else:
            has_builtin = False

        if has_custom and has_builtin:
            raise serializers.ValidationError(
                {
                    "metric_instance": "A widget cannot have both a custom metric instance and builtin metric fields."
                }
            )

        if not has_custom and not has_builtin:
            raise serializers.ValidationError(
                {
                    "non_field_errors": "Please select either a custom metric instance or a builtin metric (object type, target object, and metric)."
                }
            )

        # If builtin metric, ensure all required fields are present
        if has_builtin:
            # Check target_object_id (from data or existing instance)
            if "target_object_id" in data:
                has_target_object = bool(data.get("target_object_id"))
            elif instance:
                has_target_object = bool(instance.target_object_id)
            else:
                has_target_object = False

            if not has_target_object:
                raise serializers.ValidationError(
                    {
                        "target_object_id": "Target object is required for builtin metrics."
                    }
                )

            # Check metric_key (from data or existing instance)
            if "metric_key" in data:
                has_metric_key = bool(data.get("metric_key"))
            elif instance:
                has_metric_key = bool(instance.metric_key)
            else:
                has_metric_key = False

            if not has_metric_key:
                raise serializers.ValidationError(
                    {"metric_key": "Metric key is required for builtin metrics."}
                )

        return data


class DashboardWidgetReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    dashboard = FieldsRelatedField(["name", "id"])
    metric_instance = FieldsRelatedField(
        [
            "name",
            "ref_id",
            "id",
            "target_value",
            {
                "metric_definition": [
                    "name",
                    "id",
                    "category",
                    {"unit": ["name", "id"]},
                    "choices_definition",
                    "higher_is_better",
                    "decimals",
                ]
            },
        ]
    )
    display_title = serializers.CharField(read_only=True)
    chart_type_display = serializers.CharField(
        source="get_chart_type_display", read_only=True
    )
    time_range_display = serializers.CharField(
        source="get_time_range_display", read_only=True
    )
    aggregation_display = serializers.CharField(
        source="get_aggregation_display", read_only=True
    )
    is_builtin_metric = serializers.BooleanField(read_only=True)
    is_custom_metric = serializers.BooleanField(read_only=True)
    is_text_widget = serializers.BooleanField(read_only=True)
    target_content_type_display = serializers.SerializerMethodField()
    target_object_name = serializers.SerializerMethodField()

    class Meta:
        model = DashboardWidget
        fields = "__all__"

    def get_target_content_type_display(self, obj):
        """Get the content type model name for builtin metrics"""
        if not obj.target_content_type_id:
            return None
        # get_for_id is process-cached, so this never hits the database twice.
        model_class = ContentType.objects.get_for_id(
            obj.target_content_type_id
        ).model_class()
        return model_class.__name__ if model_class else None

    def _target_name_map(self):
        """Resolve every widget's generic target in one query per content type.

        The target is a GenericForeignKey, so it cannot be select_related. Fetching
        it per widget is one query each; on a dashboard where most widgets point at
        Folders that is the bulk of the request. The whole page is resolved once and
        cached on the serializer instead.
        """
        if not hasattr(self, "_cached_target_names"):
            widgets = self.instance if self.parent is None else self.parent.instance
            if widgets is None:
                widgets = []
            elif isinstance(widgets, DashboardWidget):
                widgets = [widgets]

            by_type: dict = {}
            for widget in widgets:
                if widget.target_content_type_id and widget.target_object_id:
                    by_type.setdefault(widget.target_content_type_id, set()).add(
                        widget.target_object_id
                    )

            names: dict = {}
            for content_type_id, object_ids in by_type.items():
                content_type = ContentType.objects.get_for_id(content_type_id)
                model_class = content_type.model_class()
                if model_class is None:
                    continue
                for target in model_class.objects.filter(id__in=object_ids):
                    names[(content_type_id, target.id)] = str(target)
            self._cached_target_names = names
        return self._cached_target_names

    def get_target_object_name(self, obj):
        """Get the name of the target object for builtin metrics"""
        if not (obj.target_content_type_id and obj.target_object_id):
            return None
        return self._target_name_map().get(
            (obj.target_content_type_id, obj.target_object_id)
        )


# BuiltinMetricSample serializers
class BuiltinMetricSampleWriteSerializer(BaseModelSerializer):
    """
    Write serializer for BuiltinMetricSample.
    Generally not used directly as samples are system-generated.
    """

    class Meta:
        model = BuiltinMetricSample
        fields = "__all__"


class BuiltinMetricSampleReadSerializer(BaseModelSerializer):
    """Read serializer for BuiltinMetricSample with enriched data."""

    content_type_display = serializers.SerializerMethodField()
    object_name = serializers.SerializerMethodField()
    available_metrics = serializers.SerializerMethodField()

    class Meta:
        model = BuiltinMetricSample
        fields = [
            "id",
            "content_type",
            "content_type_display",
            "object_id",
            "object_name",
            "date",
            "metrics",
            "available_metrics",
            "created_at",
            "updated_at",
        ]

    def _resolved(self):
        """Per-serializer memo for values shared by many samples.

        A sample carries a content type and a GenericForeignKey target, and
        neither can be select_related. Resolving them per row costs two queries
        each, while a history is by definition many samples of the *same* object:
        for_object returns one object's whole series, so every row resolves the
        identical pair. The memo is on the serializer, which DRF reuses as
        `self.child` for every row of a many=True render.
        """
        if not hasattr(self, "_resolved_cache"):
            self._resolved_cache = {}
        return self._resolved_cache

    def get_content_type_display(self, obj):
        """Get the human-readable content type name"""
        # get_for_id is process-cached, so this does not hit the database.
        return ContentType.objects.get_for_id(obj.content_type_id).model.title()

    def get_object_name(self, obj):
        """Get the name of the target object"""
        cache = self._resolved()
        key = ("name", obj.content_type_id, obj.object_id)
        if key not in cache:
            name = None
            try:
                model_class = ContentType.objects.get_for_id(
                    obj.content_type_id
                ).model_class()
                if model_class is not None:
                    target = model_class.objects.filter(id=obj.object_id).first()
                    name = str(target) if target is not None else None
            except Exception:
                logger.warning(
                    "Could not resolve builtin metric sample target",
                    sample_id=str(obj.pk),
                    exc_info=True,
                )
            cache[key] = name
        return cache[key]

    def get_available_metrics(self, obj):
        """Get the list of available metrics for this object type"""
        cache = self._resolved()
        key = ("metrics", obj.content_type_id)
        if key not in cache:
            model_class = ContentType.objects.get_for_id(
                obj.content_type_id
            ).model_class()
            metrics = (
                get_available_metrics_for_model(model_class.__name__)
                if model_class is not None
                else {}
            )
            cache[key] = {
                key_name: {
                    "label": str(meta["label"]),
                    "type": meta["type"],
                    "description": str(meta["description"]),
                }
                for key_name, meta in metrics.items()
            }
        return cache[key]
