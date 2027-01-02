from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment
import csv
import uuid
from typing import Final
from django.db.models import (
    F,
    Count,
    ExpressionWrapper,
    IntegerField,
    Value,
    Subquery,
    OuterRef,
    Exists,
    Prefetch,
)
from django.db.models.functions import Coalesce

from collections import defaultdict
from uuid import UUID
import django_filters as df


import pandas as pd
import io


from integrations.models import SyncMapping
from integrations.tasks import sync_object_to_integrations
from ..generators import (
    action_plan_context,
)
from ..pptx_decks import (
    deck_language,
    risk_deck_context,
    with_mitigated_risks,
)
from ..typst_render import localized_template, render_pdf

from django.utils import translation
from django.utils.text import slugify
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page

from core.constants import LEGACY_TTP_LIBRARIES

from django.apps import apps
from django.contrib.auth.models import AnonymousUser, Permission
from django.contrib.auth.base_user import AbstractBaseUser

from django.db import models, transaction
from django.http import HttpResponse
from iam.models import Folder, Permission, RoleAssignment
from iam.utils import ViewableFilter
from core.domain_quality_checks import (
    linked_findings_filter,
    object_xrays,
)
from rest_framework import permissions, status
from custom_fields.filters import CustomFieldFilterBackend, CustomFieldSearchFilter
from core.search_filters import LabelSearchFilter
from django.utils.translation import gettext_lazy as _, get_language
from rest_framework.decorators import (
    action,
)
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import (
    PermissionDenied,
)


from core.helpers import *
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    AssetClass,
    Terminology,
)
from core.serializers import (
    ComplianceAssessmentReadSerializer,
)
from core.utils import (
    duration_day_unit,
    escape_excel_formula,
    sanitize_xlsx_value,
    get_report_timezone,
    get_respondent_scoped_folder_ids,
)

from ebios_rm.models import (
    EbiosRMStudy,
)


from ..models import *
from ..serializers import *

from ..models import Severity
from .. import dora
from core.asset_graph import walk_asset_graph
from core.scenario_selection import (
    LINK_ADDITIONAL,
    LINK_EXISTING,
    RelatedOptionsPagination,
    action_plan_controls,
    append_selection_sheet,
    related_filter_options,
    resolve_link_type,
    resolve_selection,
    selection_facets,
    selection_related_filters,
    selection_report_context,
    viewable_scenarios,
)

DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from global_settings.models import GlobalSettings
from global_settings.utils import (
    ff_is_enabled,
)


from .base import (
    GroupByMixin,
    BaseModelViewSet,
    ExportMixin,
    GenericFilterSet,
    LONG_CACHE_TTL,
    MED_CACHE_TTL,
    READ_HEAVY_ACTIONS,
    actor_prefetch,
    annotate_actor_ordering,
    check_folder_add_permission,
    check_folder_view_permission,
    deck_response,
    escape_csv_row,
    logger,
    risk_report_payload,
)


# Content types


class ContentTypeListView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @method_decorator(cache_page(60 * MED_CACHE_TTL))
    def get(self, request, format=None):
        content_types = []
        for model in apps.get_models():
            content_types.append(
                {"label": model.__name__, "value": model._meta.model_name}
            )
        content_types.sort(key=lambda x: x["label"].lower())
        return Response(content_types)


class PerimeterFilter(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(
        queryset=Folder.objects.all(),
    )
    lc_status = df.MultipleChoiceFilter(
        choices=Perimeter.PRJ_LC_STATUS, lookup_expr="icontains"
    )

    class Meta:
        model = Perimeter
        fields = ["name", "folder", "lc_status", "campaigns"]


class PerimeterViewSet(BaseModelViewSet):
    """
    API endpoint that allows perimeters to be viewed or edited.
    """

    model = Perimeter
    usage_relations = (
        ("core.RiskAssessment", "perimeter"),
        ("core.FindingsAssessment", "perimeter"),
        ("resilience.BusinessImpactAnalysis", "perimeter"),
        ("tprm.EntityAssessment", "perimeter"),
        ("core.Campaign", "perimeters"),
        ("privacy.Processing", "perimeters"),
    )
    filterset_class = PerimeterFilter
    search_fields = ["name", "ref_id", "description"]
    filterset_fields = ["name", "folder", "campaigns"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def lc_status(self, request):
        return Response(dict(Perimeter.PRJ_LC_STATUS))

    @action(detail=False, methods=["get"])
    def names(self, request):
        uuid_list = request.query_params.getlist("id[]", [])
        queryset = Perimeter.objects.filter(id__in=uuid_list)

        return Response({str(perimeter.id): perimeter.name for perimeter in queryset})

    def _quality_checks(self, perimeters) -> dict:
        """Per perimeter id: the perimeter and, with their quality check, its audits
        and risk assessments the user can view. Related objects are masked as in
        `list`."""
        perimeters = list(perimeters)
        keep = linked_findings_filter(self.request.user)
        res = {
            str(perimeter.id): {
                "perimeter": data,
                "compliance_assessments": {"objects": {}},
                "risk_assessments": {"objects": {}},
            }
            for perimeter, data in zip(
                perimeters,
                self._mask_related_objects(
                    PerimeterReadSerializer(perimeters, many=True)
                ),
            )
        }
        for group, model, serializer_class in (
            (
                "compliance_assessments",
                ComplianceAssessment,
                ComplianceAssessmentReadSerializer,
            ),
            ("risk_assessments", RiskAssessment, RiskAssessmentReadSerializer),
        ):
            assessments = list(
                model.objects.filter(
                    perimeter__in=perimeters,
                    id__in=RoleAssignment.get_viewable_object_ids(
                        self.request.user, model
                    ),
                )
            )
            for assessment, data in zip(
                assessments,
                self._mask_related_objects(
                    serializer_class(
                        assessments, many=True, context={"request": self.request}
                    ),
                    model=model,
                ),
            ):
                res[str(assessment.perimeter_id)][group]["objects"][
                    str(assessment.id)
                ] = {"object": data, "quality_check": keep(assessment.quality_check())}
        return res

    @action(detail=False, methods=["get"])
    def quality_check(self, request):
        """
        Returns the quality check of the perimeters
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Perimeter
        )
        return Response(
            {
                "results": self._quality_checks(
                    Perimeter.objects.filter(id__in=viewable_objects)
                )
            }
        )

    @action(detail=True, methods=["get"], url_path="quality_check")
    def quality_check_detail(self, request, pk):
        """
        Returns the quality check of the perimeter
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Perimeter
        )
        if UUID(pk) in viewable_objects:
            perimeter = self.get_object()
            return Response(self._quality_checks([perimeter])[str(perimeter.id)])
        else:
            return Response(status=status.HTTP_403_FORBIDDEN)

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(request.user, Perimeter)
        for item in Perimeter.objects.filter(id__in=viewable_items):
            if my_map.get(item.folder.name) is None:
                my_map[item.folder.name] = {}
            my_map[item.folder.name].update({item.name: item.id})

        return Response(my_map)


class ThreatViewSet(BaseModelViewSet):
    """
    API endpoint that allows threats to be viewed or edited.
    """

    model = Threat
    filterset_fields = [
        "folder",
        "provider",
        "library",
        "risk_scenarios",
        "findings",
        "filtering_labels",
        "urn",
    ]
    search_fields = [
        "ref_id",
        "name",
        "provider",
        "description",
    ]

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "folder__parent_folder",  # For get_folder_full_path() optimization
                "library",  # FieldsRelatedField includes library
            )
            .prefetch_related(
                "filtering_labels__folder",  # FieldsRelatedField includes folder
            )
        )
        # opt-in: the list page keeps them so existing links stay auditable
        if self.request.query_params.get("exclude_legacy_ttp") == "true":
            queryset = queryset.exclude(library__urn__in=LEGACY_TTP_LIBRARIES)
        return queryset

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(detail=False, name="Get provider choices")
    def provider(self, request):
        providers = set(
            Threat.objects.filter(provider__isnull=False).values_list(
                "provider", flat=True
            )
        )
        return Response({p: p for p in providers})

    @action(detail=False, name="Get threats count")
    def threats_count(self, request):
        folder_id = request.query_params.get("folder", None)
        return Response({"results": threats_count_per_name(request.user, folder_id)})

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(request.user, Threat)

        for item in Threat.objects.filter(id__in=viewable_items):
            if my_map.get(item.folder.name) is None:
                my_map[item.folder.name] = {}
            my_map[item.folder.name].update({item.name: item.id})
        return Response(my_map)


class AssetFilter(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    asset_class = df.ModelMultipleChoiceFilter(queryset=AssetClass.objects.all())
    asset_class__isnull = df.BooleanFilter(
        field_name="asset_class", lookup_expr="isnull"
    )
    lifecycle_stage = df.ModelMultipleChoiceFilter(
        queryset=Terminology.objects.filter(
            field_path=Terminology.FieldPath.ASSET_LIFECYCLE_STAGE
        )
    )
    security_tier = df.ModelMultipleChoiceFilter(
        queryset=Terminology.objects.filter(
            field_path=Terminology.FieldPath.ASSET_SECURITY_TIER
        )
    )
    # BIA report: only assets assessed in the given BIA.
    bia = df.UUIDFilter(method="filter_bia")
    # Add-only pickers: drop assets already assessed in the given BIA.
    exclude_bia = df.UUIDFilter(method="filter_exclude_bia")

    def _can_read_bia(self, value) -> bool:
        # Both BIA filters are only honoured for a BIA the caller can actually
        # read, so this endpoint can't be used to infer the scope of BIAs they
        # can't see.
        from resilience.models import BusinessImpactAnalysis

        return bool(
            value
            and self.request
            and RoleAssignment.is_object_readable(
                self.request.user, BusinessImpactAnalysis, value
            )
        )

    def filter_bia(self, queryset, name, value):
        if not self._can_read_bia(value):
            # Same result as a nonexistent BIA, so the two can't be told apart.
            return queryset.none()
        return queryset.filter(assetassessment__bia=value).distinct()

    def filter_exclude_bia(self, queryset, name, value):
        if not self._can_read_bia(value):
            return queryset
        return queryset.exclude(assetassessment__bia=value)

    exclude_children = df.ModelChoiceFilter(
        queryset=Asset.objects.all(),
        method="filter_exclude_children",
        label="Exclude children",
    )
    exclude_parents = df.ModelChoiceFilter(
        queryset=Asset.objects.all(),
        method="filter_exclude_parents",
        label="Exclude parents",
    )

    def filter_exclude_children(self, queryset, name, value):
        descendants = value.get_descendants()
        return queryset.exclude(id__in=[descendant.id for descendant in descendants])

    def filter_exclude_parents(self, queryset, name, value):
        ancestors = value.ancestors_plus_self()
        return queryset.exclude(id__in=[ancestor.id for ancestor in ancestors])

    class Meta:
        model = Asset
        fields = [
            "name",
            "type",
            "parent_assets",
            "exclude_children",
            "exclude_parents",
            "ebios_rm_studies",
            "risk_scenarios",
            "security_exceptions",
            "applied_controls",
            "vulnerabilities",
            "filtering_labels",
            "personal_data",
            "is_business_function",
            "is_internet_facing",
            "is_crown_jewel",
            "dora_licenced_activity",
            "dora_criticality_assessment",
            "dora_discontinuing_impact",
            "organisation_objectives",
            "lifecycle_stage",
            "security_tier",
        ]


class AssetTierChangeViewSet(BaseModelViewSet):
    """History of an asset's security tier. Adding a row overrides the tier."""

    model = AssetTierChange
    http_method_names = ["get", "post", "head", "options"]
    filterset_fields = ["asset", "tier", "source", "changed_by"]
    ordering = ["-created_at"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "asset__folder", "tier", "previous_tier", "changed_by", "response"
            )
        )

    @action(detail=False, name="Get source choices")
    def source(self, request):
        return Response(dict(AssetTierChange.Source.choices))


class AssetCapabilityViewSet(BaseModelViewSet):
    model = AssetCapability
    http_method_names = ["get", "head", "options"]
    search_fields = ["name"]


class IntegrationLinkViewSetMixin:
    """Viewset hooks to link a local object to a remote ITSM record.

    Reads the write-only integration_config/remote_object_id fields and, after
    the local object is saved, either creates a remote object (on create, when
    an integration_config is selected) or links to an existing one
    (remote_object_id, on update). The
    push field list is derived from the model's syncable spec. Requires the
    model to define INTEGRATION_MODEL_KEY.
    """

    def _integration_initial_fields(self) -> list[str]:
        from integrations.syncable import mappable_field_keys

        key = getattr(self.model, "INTEGRATION_MODEL_KEY", None)
        return list(mappable_field_keys(key)) if key else []

    def perform_create(self, serializer):
        integration_config = serializer.validated_data.pop("integration_config", None)
        remote_object_id = serializer.validated_data.pop("remote_object_id", None)

        super().perform_create(serializer)

        if integration_config and remote_object_id:
            self._link_remote_object(
                serializer.instance, integration_config, remote_object_id
            )
        # Skip configs already pushed to by the model's save(), which would
        # otherwise create a duplicate remote object.
        elif (
            integration_config
            and integration_config.id not in self.model.auto_sync_config_ids()
        ):
            from django.contrib.contenttypes.models import ContentType

            try:
                sync_object_to_integrations.schedule(
                    args=(
                        ContentType.objects.get_for_model(self.model),
                        serializer.instance.id,
                        [integration_config.id],
                        self._integration_initial_fields(),
                    ),
                    delay=1,
                )
            except Exception:
                logger.error(
                    "Error creating remote object",
                    object_id=serializer.instance.id,
                    exc_info=True,
                )

    def perform_update(self, serializer):
        integration_config = serializer.validated_data.pop("integration_config", None)
        remote_object_id = serializer.validated_data.pop("remote_object_id", None)

        super().perform_update(serializer)

        if integration_config and remote_object_id:
            self._link_remote_object(
                serializer.instance, integration_config, remote_object_id
            )

    def _link_remote_object(self, instance, integration_config, remote_object_id):
        from django.contrib.contenttypes.models import ContentType

        try:
            # SyncMapping is unique on (configuration, content_type,
            # local_object_id); relinking must reuse the row, not INSERT a
            # duplicate (which would raise IntegrityError).
            sync_mapping, _ = SyncMapping.objects.update_or_create(
                configuration=integration_config,
                content_type=ContentType.objects.get_for_model(self.model),
                local_object_id=instance.id,
                defaults={
                    "remote_id": remote_object_id,
                    "sync_status": SyncMapping.SyncStatus.PENDING,
                },
            )
            # Empty changed_fields: establish the mapping and refresh the cached
            # remote_data without overwriting the linked remote record.
            sync_object_to_integrations.schedule(
                args=(
                    sync_mapping.content_type,
                    instance.id,
                    [integration_config.id],
                    [],
                ),
                delay=1,
            )
        except Exception:
            logger.error("Error creating SyncMapping", exc_info=True)


class AssetViewSet(
    GroupByMixin, IntegrationLinkViewSetMixin, ExportMixin, BaseModelViewSet
):
    """
    API endpoint that allows assets to be viewed or edited.
    """

    model = Asset
    group_by_fields = {
        "folder": "folder",
        "type": "type",
        "asset_class": "asset_class",
        "lifecycle_stage": "lifecycle_stage",
        "security_tier": "security_tier",
        "is_crown_jewel": "is_crown_jewel",
    }
    usage_relations = (
        ("core.Finding", "asset"),
        ("resilience.AssetAssessment", "asset"),
        ("core.Vulnerability", "assets"),
        ("ebios_rm.EbiosRMStudy", "assets"),
        ("core.RiskScenario", "assets"),
        ("crq.QuantitativeRiskScenario", "assets"),
        ("tprm.Solution", "assets"),
        ("privacy.PersonalData", "assets"),
        ("core.Incident", "assets"),
        ("core.AppliedControl", "assets"),
    )
    filterset_class = AssetFilter
    filter_backends = [
        CustomFieldSearchFilter if b is LabelSearchFilter else b
        for b in BaseModelViewSet.filter_backends
    ] + [CustomFieldFilterBackend]
    search_fields = [
        "name",
        "description",
        "ref_id",
        "folder__name",
    ]
    ordering = ["folder__name", "name"]
    autocomplete_fields = ["type"]

    @action(detail=True, methods=["get"], url_path="sign-offs")
    def sign_offs(self, request, pk=None):
        """The project gates whose approval request covers this asset."""
        flows = ValidationFlow.containing(self.get_object()).filter(
            pk__in=RoleAssignment.get_viewable_object_ids(request.user, ValidationFlow)
        )
        steps = PresetJourneyStep.objects.filter(
            validation_flow__in=flows,
            pk__in=RoleAssignment.get_viewable_object_ids(
                request.user, PresetJourneyStep
            ),
        )
        return Response(
            self._mask_related_objects(
                GateSignOffReadSerializer(
                    steps.select_related(
                        "journey__project__folder", "validation_flow__requester"
                    ).order_by("-journey__applied_at", "order"),
                    many=True,
                    context=self.get_serializer_context(),
                ),
                model=PresetJourneyStep,
            )
        )

    def get_queryset(self) -> models.query.QuerySet:
        qs = (
            super()
            .get_queryset()
            .select_related("asset_class", "folder", "lifecycle_stage", "security_tier")
        )
        if self.action == "autocomplete":
            return qs
        # The list view only renders objectives + a handful of lightweight M2Ms,
        # so skip the heavier prefetches used by the detail serializer.
        if self.action == "list":
            return qs.prefetch_related(
                "owner",
                "filtering_labels",
                "parent_assets",
                "custom_field_values__definition",
            )
        return qs.prefetch_related(
            "parent_assets",
            "child_assets",
            "owner",
            "security_exceptions",
            "filtering_labels",
            "personal_data",
            "overridden_children_capabilities",
        )

    def get_serializer_class(self, **kwargs):
        action = kwargs.get("action", self.action)
        if action == "list":
            from core.serializers import AssetListSerializer

            return AssetListSerializer
        return super().get_serializer_class(**kwargs)

    def _get_fieldsrelated_map(self, serializer, *, model=None):
        """`children_assets` names every asset below this one, including ones the
        user cannot see: it is masked like the direct links."""
        return {
            **super()._get_fieldsrelated_map(serializer, model=model),
            "children_assets": Asset,
        }

    def retrieve(self, request, *args, **kwargs):
        """Populate `optimized_data` for the single retrieved asset so the
        serializer's objectives/capabilities fields reuse the graph prefetch
        path instead of falling back to per-asset model methods."""
        instance = self.get_object()
        optimized_data = self._get_optimized_object_data(
            self.model.objects.filter(pk=instance.pk)
        )
        context = self.get_serializer_context()
        context["optimized_data"] = optimized_data
        serializer = self.get_serializer(instance, context=context)
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
            data = self._filter_related_fields(data, field_models, allowed_ids)
        return Response(data)

    def _get_optimized_object_data(self, queryset):
        """
        Extends the base optimization to add asset-specific data for objectives
        and descendants, ensuring maximum query efficiency.
        """
        optimized_data = super()._get_optimized_object_data(queryset)
        initial_assets = list(queryset)
        if not initial_assets:
            return optimized_data

        graph_data = Asset._prefetch_graph_data(initial_assets)
        child_to_parents = graph_data["child_to_parents"]
        parent_to_children = graph_data["parent_to_children"]

        # The list view only renders objectives (not capabilities), so skip the
        # capability aggregation there to halve the per-asset work.
        compute_capabilities = self.action != "list"

        scale = Asset._get_security_objective_scale()
        sec_obj_results = {}
        dro_obj_results = {}
        sec_cap_results = {}
        rec_cap_results = {}
        sec_obj_cmp_results = {}
        rec_obj_cmp_results = {}
        descendant_results = {}

        for asset in initial_assets:
            # Calculate and store descendants.
            descendants = Asset._get_all_descendants(asset, parent_to_children)
            descendant_results[asset.id] = [
                {"id": str(d.id), "str": str(d)} for d in descendants
            ]

            # Calculate and store objectives.
            sec_cap = {}
            rec_cap = {}
            if asset.is_primary:
                sec_obj = asset.security_objectives.get("objectives", {})
                dro_obj = asset.disaster_recovery_objectives.get("objectives", {})

                if compute_capabilities:
                    # For primary assets, aggregate capabilities from supporting descendants.
                    # Reuse the already-built parent_to_children to avoid a fresh prefetch per asset.
                    supporting_descendants = {
                        d for d in descendants if not d.is_primary
                    }
                    sec_cap = Asset._aggregate_security_capabilities(
                        supporting_descendants,
                        asset,
                        parent_to_children=parent_to_children,
                    )
                    rec_cap = Asset._aggregate_recovery_capabilities(
                        supporting_descendants,
                        asset,
                        parent_to_children=parent_to_children,
                    )
            else:
                ancestors = Asset._get_all_ancestors(asset, child_to_parents)
                primary_ancestors = {anc for anc in ancestors if anc.is_primary}
                sec_obj = Asset._aggregate_security_objectives(primary_ancestors)
                dro_obj = Asset._aggregate_dro_objectives(primary_ancestors)

                if compute_capabilities:
                    # For supporting assets, use stored capabilities
                    sec_cap = asset.security_capabilities.get("objectives", {})
                    rec_cap = asset.recovery_capabilities.get("objectives", {})

            sec_obj_results[asset.id] = self._format_security_objectives(sec_obj, scale)
            dro_obj_results[asset.id] = self._format_disaster_recovery_objectives(
                dro_obj
            )
            if compute_capabilities:
                sec_cap_results[asset.id] = self._format_security_objectives(
                    sec_cap, scale
                )
                rec_cap_results[asset.id] = self._format_disaster_recovery_objectives(
                    rec_cap
                )
                # feed the model methods the values already computed here so they
                # skip their per-asset graph traversal
                sec_obj_cmp_results[asset.id] = (
                    asset.get_security_objectives_comparison(
                        security_objectives={"objectives": sec_obj},
                        security_capabilities={"objectives": sec_cap},
                    )
                )
                rec_obj_cmp_results[asset.id] = (
                    asset.get_recovery_objectives_comparison(
                        disaster_recovery_objectives={"objectives": dro_obj},
                        recovery_capabilities={"objectives": rec_cap},
                        display_objectives_list=dro_obj_results[asset.id],
                        display_capabilities_list=rec_cap_results[asset.id],
                    )
                )

        optimized_data.update(
            {
                "security_objectives": sec_obj_results,
                "disaster_recovery_objectives": dro_obj_results,
                "security_capabilities": sec_cap_results,
                "recovery_capabilities": rec_cap_results,
                "security_objectives_comparison": sec_obj_cmp_results,
                "recovery_objectives_comparison": rec_obj_cmp_results,
                "descendants": descendant_results,
            }
        )
        return optimized_data

    def _format_security_objectives(self, objectives, scale):
        if not objectives:
            return []
        return [
            {key: Asset.SECURITY_OBJECTIVES_SCALES[scale][content.get("value", 0)]}
            for key, content in sorted(
                objectives.items(),
                key=lambda x: (
                    Asset.DEFAULT_SECURITY_OBJECTIVES.index(x[0])
                    if x[0] in Asset.DEFAULT_SECURITY_OBJECTIVES
                    else -1
                ),
            )
            if content.get("is_enabled", False)
            and content.get("value", -1) in range(0, 5)
        ]

    def _format_disaster_recovery_objectives(self, objectives):
        if not objectives:
            return []

        def format_seconds(s: int) -> str:
            if not isinstance(s, int) or s < 0:
                return "0s"
            d, r = divmod(s, 86400)
            h, r = divmod(r, 3600)
            m, s_rem = divmod(r, 60)
            parts = []
            if d > 0:
                parts.append(f"{d}{duration_day_unit()}")
            if h > 0:
                parts.append(f"{h}h")
            if m > 0:
                parts.append(f"{m:02d}m" if parts else f"{m}m")
            if s_rem > 0 or not parts:
                parts.append(f"{s_rem:02d}s" if parts else f"{s_rem}s")
            return "".join(parts)

        return [
            {"str": f"{key.upper()}: {format_seconds(content.get('value', 0))}"}
            for key, content in sorted(
                objectives.items(),
                key=lambda x: (
                    Asset.DEFAULT_DISASTER_RECOVERY_OBJECTIVES.index(x[0])
                    if x[0] in Asset.DEFAULT_DISASTER_RECOVERY_OBJECTIVES
                    else -1
                ),
            )
            if content.get("value") is not None and content.get("value") > 0
        ]

    @action(detail=False, name="Lightweight autocomplete search")
    def autocomplete(self, request):
        """Minimal endpoint for autocomplete selects — skips graph traversal."""
        from core.serializers import AssetAutocompleteSerializer

        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs
        serializer = AssetAutocompleteSerializer(objects, many=True)
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @action(detail=False, methods=["get"], url_path="full")
    def full(self, request):
        """Full-detail read of all assets in one paginated request
        (AssetReadSerializer), avoiding N+1 per-id detail fetches. Graph work is
        computed once for the page via _get_optimized_object_data."""
        from core.serializers import AssetReadSerializer

        qs = self.filter_queryset(self.get_queryset()).prefetch_related(
            "solutions", "applied_controls"
        )
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs

        optimized_data = self._get_optimized_object_data(objects)
        context = self.get_serializer_context()
        context["optimized_data"] = optimized_data

        serializer = self.apply_sparse_fields(
            AssetReadSerializer(objects, many=True, context=context)
        )
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get type choices")
    def type(self, request):
        return Response(dict(Asset.Type.choices))

    @action(detail=False, name="Get asset class choices")
    def asset_class(self, request):
        # This endpoint is exclusively for filters.
        return Response(
            [
                {"id": ac.id, "name": ac.full_path}
                for ac in AssetClass.objects.filter(assets__isnull=False).distinct()
            ]
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get DORA licensed activity choices")
    def dora_licenced_activity(self, request):
        return Response(dict(dora.DORA_LICENSED_ACTIVITY_CHOICES))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get DORA criticality assessment choices")
    def dora_criticality_assessment(self, request):
        return Response(dict(dora.DORA_YES_NO_ASSESSMENT_CHOICES))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get DORA discontinuing impact choices")
    def dora_discontinuing_impact(self, request):
        return Response(dict(dora.DORA_DISCONTINUING_IMPACT_CHOICES))

    @action(detail=True, name="Get asset write data")
    def object(self, request, pk):
        serializer_class = self.get_serializer_class(action="update")
        asset_data = serializer_class(super().get_object()).data

        general_settings = GlobalSettings.objects.filter(name="general").first()
        scale_key = (
            general_settings.value.get("security_objective_scale", "1-4")
            if general_settings
            else "1-4"
        )
        objective_scale = Asset.SECURITY_OBJECTIVES_SCALES[scale_key]

        objectives = asset_data["security_objectives"].get("objectives", {})
        security_capabilities = asset_data["security_capabilities"].get(
            "objectives", {}
        )
        reduced_objective_scale: dict[str, int] = {
            value: index
            for index, value in enumerate(objective_scale)
            if value not in objective_scale[:index]
        }

        for objective_dict in [objectives, security_capabilities]:
            for objective_data in objective_dict.values():
                if (objective_value := objective_data.get("value")) is None:
                    continue
                objective_label = objective_scale[objective_value]
                reduced_value = reduced_objective_scale[objective_label]
                objective_data["value"] = reduced_value

        return Response(asset_data)

    @action(detail=False, url_path="class-tree", name="Get assets by class tree")
    def class_tree(self, request):
        """Asset class tree annotated with accessible asset counts.

        Cost is O(number of classes), not O(number of assets): the counts come
        from a single GROUP BY, and the assets themselves are fetched per class
        by the paginated list endpoint.
        """
        # order_by() is cleared first: a queryset's ordering fields are added to
        # the GROUP BY, which would silently make this one row per asset.
        scoped = self.filter_queryset(self.get_queryset()).order_by()

        direct_counts = {
            row["asset_class"]: row["total"]
            for row in scoped.values("asset_class").annotate(total=Count("id"))
        }

        def annotate(nodes):
            annotated = []
            for node in nodes:
                children = annotate(node["children"])
                direct = direct_counts.get(UUID(node["id"]), 0)
                annotated.append(
                    {
                        **node,
                        "children": children,
                        "direct_count": direct,
                        "total_count": direct
                        + sum(child["total_count"] for child in children),
                    }
                )
            return annotated

        return Response(
            {
                "tree": annotate(AssetClass.build_tree()),
                "unclassified_count": direct_counts.get(None, 0),
                "total_count": sum(direct_counts.values()),
            }
        )

    @action(detail=True, methods=["get"], url_path="dependency-graph")
    def dependency_graph(self, request, pk=None):
        focus = self.get_object()
        mode = request.query_params.get("mode", "chain")
        if mode not in ("chain", "connected"):
            return Response(
                {"error": "mode must be chain or connected"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            max_hops = (
                int(request.query_params["max_hops"])
                if request.query_params.get("max_hops")
                else None
            )
            limit = min(
                int(request.query_params.get("limit", DEPENDENCY_GRAPH_LIMIT)),
                DEPENDENCY_GRAPH_MAX_LIMIT,
            )
            expand = [uuid.UUID(v) for v in request.query_params.getlist("expand")]
            reveal = [uuid.UUID(v) for v in request.query_params.getlist("reveal")]
        except ValueError:
            return Response(
                {"error": "invalid max_hops, limit, expand or reveal"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if (max_hops is not None and max_hops < 1) or limit < 1:
            return Response(
                {"error": "max_hops and limit must be positive"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        walk = walk_asset_graph(
            focus.id,
            Asset.parent_assets.through.objects.values_list(
                "from_asset_id", "to_asset_id"
            ),
            mode=mode,
            max_hops=max_hops,
            limit=limit,
            expand=expand,
            reveal=reveal,
        )

        viewable = set(
            RoleAssignment.get_viewable_object_ids(request.user, Asset).filter(
                id__in=walk.order
            )
        )
        assets = {
            a.id: a
            for a in Asset.objects.filter(id__in=viewable).select_related("folder")
        }
        placeholder = {}
        for asset_id in walk.order:
            if asset_id not in assets:
                placeholder[asset_id] = f"hidden-{len(placeholder) + 1}"

        def key(asset_id):
            return placeholder.get(asset_id, str(asset_id))

        folder_paths = {}
        nodes = []
        for asset_id in walk.order:
            node = {
                "id": key(asset_id),
                "hops": walk.hops[asset_id],
                "side": walk.side[asset_id],
                "omitted": walk.omitted.get(asset_id, 0),
                "elsewhere": walk.elsewhere.get(asset_id, 0),
            }
            asset = assets.get(asset_id)
            if asset is None:
                node["hidden"] = True
            else:
                folder = asset.folder
                if folder.id not in folder_paths:
                    folder_paths[folder.id] = folder.get_folder_full_path_string()
                node.update(
                    hidden=False,
                    name=asset.name,
                    ref_id=asset.ref_id,
                    type=asset.type,
                    folder={
                        "id": str(folder.id),
                        "str": folder.name,
                        "path": folder_paths[folder.id],
                    },
                )
            nodes.append(node)

        return Response(
            {
                "focus": str(focus.id),
                "mode": mode,
                "truncated": walk.truncated,
                "nodes": nodes,
                "edges": [
                    {"source": key(parent), "target": key(child)}
                    for parent, child in walk.edges
                ],
            }
        )

    @action(detail=False, name="Get assets graph")
    def graph(self, request):
        nodes = []
        links = []
        nodes_idx = dict()
        categories = []
        N = 0
        hide_domains = (
            request.query_params.get("hide_domains", "false").lower() == "true"
        )

        viewable_folders = RoleAssignment.get_viewable_object_ids(request.user, Folder)
        viewable_assets = RoleAssignment.get_viewable_object_ids(request.user, Asset)

        def get_domain_key(domain: Folder) -> str:
            return "/".join(d.name for d in reversed(domain.get_folder_full_path()))

        sorted_domains = sorted(
            Folder.objects.filter(id__in=viewable_folders), key=get_domain_key
        )
        categories = [
            {"name": domain.get_folder_full_path_string()} for domain in sorted_domains
        ]
        # Build category index mapping first (key by UUID to avoid name collisions)
        domain_to_category = {
            domain.id: index for index, domain in enumerate(sorted_domains)
        }

        for domain in sorted_domains:
            if not hide_domains:
                nodes_idx[domain.id] = N
                nodes.append(
                    {
                        "name": domain.get_folder_full_path_string(),
                        "category": domain_to_category[domain.id],
                        "symbol": "roundRect",
                        "symbolSize": 30,
                        "value": "Domain",
                        "pk": str(domain.id),
                    }
                )
                N += 1
        for asset in Asset.objects.filter(id__in=viewable_assets):
            # Only include assets whose folders are also viewable to avoid KeyError
            if asset.folder.id not in viewable_folders:
                continue

            symbol = "circle"
            if asset.type == "PR":
                symbol = "diamond"
            # Use domain.name/asset.name as unique key to handle duplicate asset names across domains
            asset_key = f"{asset.folder.name}/{asset.name}"
            nodes.append(
                {
                    "name": asset.name,
                    "symbol": symbol,
                    "symbolSize": 25,
                    "category": domain_to_category[asset.folder.id],
                    "value": "Primary" if asset.type == "PR" else "Support",
                    "pk": str(asset.id),
                }
            )
            nodes_idx[asset_key] = N
            N += 1

        # Add links between domains (folders) based on parent-child relationships
        if not hide_domains:
            for domain in Folder.objects.filter(id__in=viewable_folders):
                if domain.parent_folder and domain.parent_folder.id in viewable_folders:
                    links.append(
                        {
                            "source": nodes_idx[domain.parent_folder.id],
                            "target": nodes_idx[domain.id],
                            "value": "contains",
                        }
                    )

        # Add links between assets and their domains
        if not hide_domains:
            for asset in Asset.objects.filter(id__in=viewable_assets):
                # Only include assets whose folders are also viewable to avoid KeyError
                if asset.folder.id not in viewable_folders:
                    continue

                asset_key = f"{asset.folder.name}/{asset.name}"
                links.append(
                    {
                        "source": nodes_idx[asset.folder.id],
                        "target": nodes_idx[asset_key],
                        "value": "contains",
                    }
                )

        # Add links between assets (existing relationships)
        for asset in Asset.objects.filter(id__in=viewable_assets):
            # Only include assets whose folders are also viewable to avoid KeyError
            if asset.folder.id not in viewable_folders:
                continue

            asset_key = f"{asset.folder.name}/{asset.name}"
            for relationship in asset.parent_assets.all():
                # Only include relationship if both assets and their folders are viewable
                if (
                    relationship.id not in viewable_assets
                    or relationship.folder.id not in viewable_folders
                ):
                    continue

                relationship_key = f"{relationship.folder.name}/{relationship.name}"
                links.append(
                    {
                        "source": nodes_idx[relationship_key],
                        "target": nodes_idx[asset_key],
                        "value": "depends on",
                    }
                )
        meta = {"display_name": "Assets Explorer"}
        return Response(
            {"nodes": nodes, "links": links, "categories": categories, "meta": meta}
        )

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(request.user, Asset)
        for item in Asset.objects.filter(id__in=viewable_items):
            if my_map.get(item.folder.name) is None:
                my_map[item.folder.name] = {}
            my_map[item.folder.name].update({item.name: item.id})
        return Response(my_map)

    @action(detail=False, name="Get security objectives")
    def security_objectives(self, request):
        return Response({"results": Asset.DEFAULT_SECURITY_OBJECTIVES})

    @action(detail=False, name="Get disaster recovery objectives")
    def disaster_recovery_objectives(self, request):
        return Response({"results": Asset.DEFAULT_DISASTER_RECOVERY_OBJECTIVES})

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "type": {"source": "type", "label": "type"},
            "asset_class": {
                "source": "asset_class",
                "label": "asset_class",
                # Canonical path: a translated one could not be re-imported.
                "format": lambda ac: ac.full_path if ac else "",
                "escape": True,
            },
            "folder": {"source": "folder.name", "label": "folder", "escape": True},
            "lifecycle_stage": {
                "source": "lifecycle_stage",
                "label": "lifecycle_stage",
                "format": lambda t: t.name if t else "",
            },
            "security_tier": {
                "source": "security_tier",
                "label": "security_tier",
                "format": lambda t: t.name if t else "",
            },
            "security_objectives": {
                "source": "get_security_objectives_display",
                "label": "security_objectives",
                "format": lambda objs: ",".join(
                    f"{k}: {v}" for obj in objs for k, v in obj.items()
                ),
                "escape": True,
            },
            "disaster_recovery_objectives": {
                "source": "get_disaster_recovery_objectives_display",
                "label": "disaster_recovery_objectives",
                "format": lambda objs: ",".join(i["str"] for i in objs),
                "escape": True,
            },
            "security_capabilities": {
                "source": "get_security_capabilities_display",
                "label": "security_capabilities",
                "format": lambda objs: ",".join(
                    f"{k}: {v}" for obj in objs for k, v in obj.items()
                ),
                "escape": True,
            },
            "recovery_capabilities": {
                "source": "get_recovery_capabilities_display",
                "label": "recovery_capabilities",
                "format": lambda objs: ",".join(i["str"] for i in objs),
                "escape": True,
            },
            "link": {"source": "reference_link", "label": "link", "escape": True},
            "owners": {
                "source": "owner",
                "label": "owners",
                "format": lambda qs: ",".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "parent_assets": {
                "source": "parent_assets",
                "label": "parent_assets",
                "format": lambda qs: ",".join(
                    escape_excel_formula(o.name) for o in qs.all()
                ),
            },
            "child_assets": {
                "source": "child_assets",
                "label": "child_assets",
                "format": lambda qs: ",".join(
                    escape_excel_formula(o.name) for o in qs.all()
                ),
            },
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(
                    escape_excel_formula(o.label) for o in qs.all()
                ),
            },
            "observation": {
                "source": "observation",
                "label": "observation",
                "escape": True,
            },
            "is_business_function": {
                "source": "is_business_function",
                "label": "Is a business function ?",
            },
            "is_internet_facing": {
                "source": "is_internet_facing",
                "label": "is_internet_facing",
            },
            "is_crown_jewel": {
                "source": "is_crown_jewel",
                "label": "is_crown_jewel",
            },
        },
        "wrap_columns": ["name", "description", "observation"],
        "filename": "assets_export",
        "select_related": [
            "folder",
            "asset_class",
            "lifecycle_stage",
            "security_tier",
        ],
        "prefetch_related": [
            "owner",
            "parent_assets",
            "child_assets",
            "overridden_children_capabilities",
            "filtering_labels",
        ],
    }

    @action(detail=False, methods=["post"], url_path="batch-create")
    def batch_create(self, request):
        """
        Batch create multiple assets from a text list with parent-child relationships.
        Expected format:
        {
            "assets_text": "PR:Parent Asset\\n  SP:Child Asset 1\\n  SP:Child Asset 2",
            "folder": "folder-uuid"
        }
        Lines with leading spaces (2+) are children of the previous non-indented line.
        """
        try:
            assets_text = request.data.get("assets_text", "")
            folder_id = request.data.get("folder")

            if not assets_text:
                return Response(
                    {"error": "assets_text is required"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not folder_id:
                return Response(
                    {"error": "folder is required"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                folder = Folder.objects.get(id=uuid.UUID(str(folder_id)))
            except ValueError, AttributeError, Folder.DoesNotExist:
                return Response(
                    {"error": "Folder not found"},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if not RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="add_asset"),
                folder=folder,
            ):
                return Response(
                    {"error": "You do not have permission to add assets here"},
                    status=status.HTTP_403_FORBIDDEN,
                )

            # Parse the assets text with indentation (2 spaces per level)
            lines = [line.rstrip() for line in assets_text.split("\n") if line.strip()]
            created_assets = []
            reused_assets = []
            errors = []
            depth_stack = []  # Stack of assets at each depth level

            try:
                with transaction.atomic():
                    for line in lines:
                        # Count leading spaces and calculate depth (2 spaces = 1 level)
                        leading_spaces = len(line) - len(line.lstrip())
                        depth = leading_spaces // 2
                        line_content = line.strip()

                        # Check for type prefix (SP: or PR:)
                        asset_type = Asset.Type.SUPPORT  # default
                        asset_name = line_content

                        if line_content.upper().startswith("SP:"):
                            asset_type = Asset.Type.SUPPORT
                            asset_name = line_content[3:].strip()
                        elif line_content.upper().startswith("PR:"):
                            asset_type = Asset.Type.PRIMARY
                            asset_name = line_content[3:].strip()

                        if not asset_name:
                            errors.append(
                                {"line": line_content, "error": "Empty asset name"}
                            )
                            continue

                        # Trim stack to current depth
                        depth_stack = depth_stack[:depth]

                        # Parent is the asset at the previous depth level (skip None entries from errors)
                        parent_asset = None
                        if depth_stack:
                            # Find the last non-None entry in the stack
                            for i in range(len(depth_stack) - 1, -1, -1):
                                if depth_stack[i] is not None:
                                    parent_asset = depth_stack[i]
                                    break

                        # Check if asset already exists in the folder
                        existing_asset = Asset.objects.filter(
                            name=asset_name, folder=folder
                        ).first()

                        if existing_asset:
                            # Reuse existing asset
                            asset = existing_asset

                            linked_parent = parent_asset
                            # Update parent relationship if needed and parent exists
                            if (
                                parent_asset
                                and parent_asset not in asset.parent_assets.all()
                            ):
                                link = AssetWriteSerializer(
                                    asset,
                                    data={
                                        "parent_assets": [
                                            *asset.parent_assets.values_list(
                                                "id", flat=True
                                            ),
                                            parent_asset.id,
                                        ]
                                    },
                                    partial=True,
                                    context={"request": request},
                                )
                                if link.is_valid():
                                    link.save()
                                else:
                                    linked_parent = None
                                    errors.append(
                                        {"line": line_content, "errors": link.errors}
                                    )

                            # Add to stack for potential children
                            depth_stack.append(asset)

                            reused_assets.append(
                                {
                                    "id": str(asset.id),
                                    "name": asset.name,
                                    "type": asset.get_type_display(),
                                    "parent": linked_parent.name
                                    if linked_parent
                                    else None,
                                    "depth": depth,
                                }
                            )
                        else:
                            # Create new asset using the serializer to respect IAM
                            asset_data = {
                                "name": asset_name,
                                "type": asset_type,
                                "folder": str(folder.id),
                            }

                            # Add parent relationship if exists
                            if parent_asset:
                                asset_data["parent_assets"] = [parent_asset.id]

                            serializer = AssetWriteSerializer(
                                data=asset_data, context={"request": request}
                            )

                            if serializer.is_valid():
                                asset = serializer.save()

                                # Add to stack for potential children
                                depth_stack.append(asset)

                                created_assets.append(
                                    {
                                        "id": str(asset.id),
                                        "name": asset.name,
                                        "type": asset.get_type_display(),
                                        "parent": parent_asset.name
                                        if parent_asset
                                        else None,
                                        "depth": depth,
                                    }
                                )
                            else:
                                # Error creating asset - add None to stack to maintain depth
                                depth_stack.append(None)
                                errors.append(
                                    {
                                        "line": line_content,
                                        "errors": serializer.errors,
                                    }
                                )
            except PermissionDenied as e:
                return Response(
                    {"error": e.detail},
                    status=status.HTTP_403_FORBIDDEN,
                )

            return Response(
                {
                    "created": len(created_assets),
                    "reused": len(reused_assets),
                    "assets": created_assets,
                    "reused_assets": reused_assets,
                    "errors": errors,
                },
                status=status.HTTP_201_CREATED
                if created_assets or reused_assets
                else status.HTTP_400_BAD_REQUEST,
            )

        except Exception as e:
            logger.error("Error in batch asset creation", error=e)
            return Response(
                {"error": "Batch asset creation failed"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class AssetClassViewSet(BaseModelViewSet):
    model = AssetClass
    filterset_fields = ["parent", "name", "builtin", "is_visible"]

    ordering = ["parent", "name"]
    search_fields = ["name", "description"]

    @action(detail=False, name="Get Asset Class Tree")
    def tree(self, request):
        visible_only = request.query_params.get("visible_only") == "true"
        return Response(AssetClass.build_tree(visible_only=visible_only))


class ReferenceControlViewSet(BaseModelViewSet):
    """
    API endpoint that allows reference controls to be viewed or edited.
    """

    model = ReferenceControl
    autocomplete_fields = ["category"]
    filterset_fields = [
        "folder",
        "category",
        "csf_function",
        "provider",
        "findings",
        "filtering_labels",
        "urn",
    ]
    search_fields = ["name", "description", "provider", "ref_id"]

    @action(detail=False, name="Get provider choices")
    def provider(self, request):
        providers = set(
            ReferenceControl.objects.filter(provider__isnull=False).values_list(
                "provider", flat=True
            )
        )
        return Response({p: p for p in providers})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get category choices")
    def category(self, request):
        return Response(dict(ReferenceControl.CATEGORY))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get function choices")
    def csf_function(self, request):
        return Response(dict(ReferenceControl.CSF_FUNCTION))

    @staticmethod
    def _get_syncable_applied_controls(
        reference_control: ReferenceControl, user: AbstractBaseUser | AnonymousUser
    ) -> list[AppliedControl]:
        """Return the list of syncable `AppliedControl` objects (meaning they are currently unsynced) the `User` can synchronize (based on his permissions)."""

        changeable_applied_controls = RoleAssignment.get_changeable_object_ids(
            user, AppliedControl
        )

        syncable_applied_controls = (
            reference_control.get_unsynced_applied_controls_queryset().filter(
                id__in=changeable_applied_controls,
            )
        )
        return list(syncable_applied_controls)

    @action(detail=True, methods=["get"], url_path="syncable-applied-controls")
    def syncable_applied_controls(self, request, pk):
        reference_control = self.get_object()
        syncable_applied_controls = self._get_syncable_applied_controls(
            reference_control, request.user
        )

        return Response(
            [
                {"id": applied_control.id, "name": applied_control.name}
                for applied_control in syncable_applied_controls
            ]
        )

    @action(detail=True, methods=["post"], url_path="sync-applied-controls")
    def sync_applied_controls(self, request, pk):
        reference_control = self.get_object()
        syncable_applied_controls = self._get_syncable_applied_controls(
            reference_control, request.user
        )

        FIELDS_TO_SYNC: Final[list[str]] = [
            "category",
            "csf_function",
        ]

        for syncable_applied_control in syncable_applied_controls:
            for field_to_sync in FIELDS_TO_SYNC:
                reference_control_value = getattr(reference_control, field_to_sync)

                setattr(
                    syncable_applied_control, field_to_sync, reference_control_value
                )

        AppliedControl.objects.bulk_update(
            syncable_applied_controls, FIELDS_TO_SYNC, batch_size=100
        )

        skip_sync = all(
            field_to_sync not in AppliedControl.INTEGRATION_SYNCABLE_FIELDS
            for field_to_sync in FIELDS_TO_SYNC
        )
        for applied_control in syncable_applied_controls:
            applied_control.save(skip_sync=skip_sync)

        return Response(
            [
                {"id": applied_control.id, "name": applied_control.name}
                for applied_control in syncable_applied_controls
            ]
        )


class RiskMatrixViewSet(BaseModelViewSet):
    """
    API endpoint that allows risk matrices to be viewed or edited.
    """

    model = RiskMatrix
    filterset_fields = ["folder", "is_enabled", "provider"]

    @action(detail=False)  # Set a name there
    def colors(self, request):
        return Response({"results": get_risk_color_ordered_list(request.user)})

    @action(detail=False, name="Get provider choices")
    def provider(self, request):
        providers = set(
            RiskMatrix.objects.filter(provider__isnull=False).values_list(
                "provider", flat=True
            )
        )
        return Response({p: p for p in providers})

    @action(detail=False, name="Get risk level choices")
    def risk(self, request):
        current_language = get_language()
        viewable_matrices = RoleAssignment.get_viewable_object_ids(
            request.user, RiskMatrix
        )
        matrices = RiskMatrix.objects.filter(id__in=viewable_matrices).order_by("name")

        risk_assessment_id = request.query_params.get("risk_assessment")
        if risk_assessment_id:
            matrices = matrices.filter(riskassessment__id=risk_assessment_id)

        options = {-1: ["--"]}
        for matrix in matrices:
            for i, risk in enumerate(matrix.json_definition.get("risk", [])):
                translations = risk.get("translations")
                if not isinstance(translations, dict):
                    translations = {}
                translated = translations.get(current_language, {})

                # Use the translated name if available, otherwise fall back to the default name
                name = translated.get("name") or risk.get("name", "")
                labels = options.setdefault(i, [])
                if name and name not in labels:
                    labels.append(name)

        res = [{"value": k, "label": " | ".join(v)} for k, v in options.items() if v]
        return Response(res)

    @action(detail=False, name="Get impact choices")
    def impact(self, request):
        viewable_matrices = RoleAssignment.get_viewable_object_ids(
            request.user, RiskMatrix
        )
        undefined = {-1: "--"}
        options = []
        for matrix in RiskMatrix.objects.filter(id__in=viewable_matrices):
            _choices = {
                i: name
                for i, name in enumerate(
                    x["name"] for x in matrix.json_definition["impact"]
                )
            }
            choices = undefined | _choices
            options = options | choices.items()
        return Response(
            [{k: v for k, v in zip(("value", "label"), o)} for o in options]
        )

    @action(detail=False, name="Get probability choices")
    def probability(self, request):
        viewable_matrices = RoleAssignment.get_viewable_object_ids(
            request.user, RiskMatrix
        )
        undefined = {-1: "--"}
        options = []
        for matrix in RiskMatrix.objects.filter(id__in=viewable_matrices):
            _choices = {
                i: name
                for i, name in enumerate(
                    x["name"] for x in matrix.json_definition["probability"]
                )
            }
            choices = undefined | _choices
            options = options | choices.items()
        return Response(
            [{k: v for k, v in zip(("value", "label"), o)} for o in options]
        )

    @action(detail=False, name="Get used risk matrices")
    def used(self, request):
        viewable_matrices = RoleAssignment.get_viewable_object_ids(
            request.user, RiskMatrix
        )
        viewable_assessments = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )
        _used_matrices = (
            RiskMatrix.objects.filter(riskassessment__isnull=False)
            .filter(id__in=viewable_matrices)
            .filter(riskassessment__id__in=viewable_assessments)
            .distinct()
        )
        used_matrices = _used_matrices.values("id", "name")
        for i in range(len(used_matrices)):
            used_matrices[i]["risk_assessments_count"] = (
                RiskAssessment.objects.filter(risk_matrix=_used_matrices[i].id)
                .filter(id__in=viewable_assessments)
                .count()
            )
        return Response({"results": used_matrices})

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(
            request.user, RiskMatrix
        )
        for item in RiskMatrix.objects.filter(id__in=viewable_items):
            if my_map.get(item.folder.name) is None:
                my_map[item.folder.name] = {}
            my_map[item.folder.name].update({item.name: item.id})

        return Response(my_map)

    @staticmethod
    def _validate_json_definition(json_def) -> list[str]:
        """Validate the matrix JSON definition before publishing.

        Defensive against malformed payloads — returns errors instead of raising.
        """
        errors = []

        if not isinstance(json_def, dict):
            return ["Matrix definition must be a JSON object."]

        probability = json_def.get("probability")
        impact = json_def.get("impact")
        risk = json_def.get("risk")
        grid = json_def.get("grid")

        if not isinstance(probability, list):
            return ["'probability' must be a list."]
        if not isinstance(impact, list):
            return ["'impact' must be a list."]
        if not isinstance(risk, list):
            return ["'risk' must be a list."]
        if not isinstance(grid, list):
            return ["'grid' must be a list."]

        if len(probability) < 2:
            errors.append("At least 2 probability levels are required.")
        if len(impact) < 2:
            errors.append("At least 2 impact levels are required.")
        if len(risk) < 2:
            errors.append("At least 2 risk levels are required.")

        if len(grid) != len(probability):
            errors.append(
                f"Grid has {len(grid)} rows but there are {len(probability)} probability levels."
            )

        for i, row in enumerate(grid):
            if not isinstance(row, list):
                errors.append(f"Grid row {i} is not a list.")
                continue
            if len(row) != len(impact):
                errors.append(
                    f"Grid row {i} has {len(row)} columns but there are {len(impact)} impact levels."
                )
            for j, val in enumerate(row):
                if not isinstance(val, int) or val < 0 or val >= len(risk):
                    errors.append(f"Grid cell [{i}][{j}] has invalid risk index {val}.")

        from ebios_rm.rating_kit import validate as validate_ebios_rm

        errors.extend(validate_ebios_rm(json_def.get("ebios_rm"), len(probability)))

        for category_name, levels in [
            ("probability", probability),
            ("impact", impact),
            ("risk", risk),
        ]:
            for k, level in enumerate(levels):
                if not isinstance(level, dict):
                    errors.append(f"{category_name}[{k}] is not a valid object.")
                    continue
                if not level.get("name"):
                    errors.append(f"{category_name}[{k}] is missing a name.")
                if not level.get("hexcolor"):
                    errors.append(
                        f"{category_name}[{k}] is missing a color (hexcolor)."
                    )

        return errors


class VulnerabilityFilterSet(GenericFilterSet):
    # The SLA state is computed, not stored: filter on the same expression the
    # serializer shows (Vulnerability.sla_state_annotations).
    state = df.MultipleChoiceFilter(
        choices=[(state, state) for state in Vulnerability.SLA_STATES],
        method="filter_state",
        label="SLA",
    )

    def filter_state(self, queryset, name, values):
        if "sla_state" not in queryset.query.annotations:
            queryset = queryset.annotate(**Vulnerability.sla_state_annotations())
        return queryset.filter(sla_state__in=values)

    class Meta:
        model = Vulnerability
        fields = {
            "folder": ["exact"],
            "owner": ["exact"],
            "assets": ["exact"],
            "status": ["exact"],
            "severity": ["exact"],
            "risk_scenarios": ["exact"],
            "applied_controls": ["exact"],
            "security_exceptions": ["exact"],
            "evidences": ["exact"],
            "incidents": ["exact"],
            "task_templates": ["exact"],
            "filtering_labels": ["exact"],
            "findings": ["exact"],
            "security_advisories": ["exact"],
            "cwes": ["exact"],
            "created_at": ["gte", "lt"],
            "updated_at": ["gte", "lt"],
            "due_date": ["exact"],
        }


class VulnerabilityViewSet(BaseModelViewSet):
    """
    API endpoint that allows vulnerabilities to be viewed or edited.
    """

    model = Vulnerability
    usage_relations = (
        ("core.Asset", "vulnerabilities"),
        ("core.AppliedControl", "vulnerabilities"),
        ("core.SecurityException", "vulnerabilities"),
        ("core.Evidence", "vulnerabilities"),
        ("core.TaskTemplate", "vulnerabilities"),
        ("core.Incident", "vulnerabilities"),
        ("core.RiskScenario", "vulnerabilities"),
        ("crq.QuantitativeRiskScenario", "vulnerabilities"),
        ("core.Finding", "vulnerabilities"),
    )
    filterset_class = VulnerabilityFilterSet
    search_fields = ["name", "description", "ref_id"]
    # The SLA column sorts by urgency: the state's rank, then the due date (most
    # days late, or fewest left, first); vulnerabilities without either last.
    # The date goes through its own alias so that nulls-last rule stays off the
    # Due date column, which keeps the database's order.
    ordering_remap = {"state": ["sla_rank", "sla_due_date"]}
    ordering_nulls_last = ("sla_rank", "sla_due_date")

    autocomplete_serializer_class = VulnerabilityAutocompleteSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        # Any action sorting by SLA needs the annotations, autocomplete included.
        if (
            self.action in READ_HEAVY_ACTIONS
            or "state" in self.request.query_params.get("ordering", "")
        ):
            qs = qs.annotate(
                **Vulnerability.sla_state_annotations(), sla_due_date=F("due_date")
            )
        if self.action == "autocomplete":
            return qs
        return qs.prefetch_related(
            actor_prefetch("owner"),
            "applied_controls",
            "evidences",
            "assets",
            "security_exceptions",
            "security_advisories",
            "cwes",
            "filtering_labels__folder",
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Vulnerability.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get severity choices")
    def severity(self, request):
        return Response(dict(Severity.choices))

    @action(detail=False, methods=["post"], url_path="refresh-due-dates")
    def refresh_due_dates(self, request):
        """Recalculate due_date for all vulnerabilities based on current SLA policy."""
        from datetime import timedelta

        from django.db.models import F
        from django.db.models.functions import Cast

        sla_policy = Vulnerability.get_active_sla_policy()
        if sla_policy is None:
            return Response({"error": "vulnerabilitySlaDisabledHint"}, status=400)

        sla_anchor = sla_policy.get("sla_anchor", "detected_at")

        accessible = Vulnerability.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Vulnerability)
        ).filter(
            id__in=RoleAssignment.get_changeable_object_ids(request.user, Vulnerability)
        )

        # Backfill missing detected_at from created_at
        accessible.filter(detected_at__isnull=True).update(
            detected_at=Cast(F("created_at"), models.DateField())
        )

        # Pick the anchor field based on policy
        anchor_field = (
            "published_date" if sla_anchor == "published_date" else "detected_at"
        )

        # Bulk update per severity level
        updated = 0
        for severity_int, severity_label in Severity.choices:
            days = sla_policy.get(severity_label)
            if days is None:
                continue
            try:
                delta = timedelta(days=int(days))
            except ValueError, TypeError:
                continue
            qs = accessible.filter(
                severity=severity_int,
                **{f"{anchor_field}__isnull": False},
            )
            count = qs.update(due_date=F(anchor_field) + delta)
            # Fallback: vulns without the primary anchor but with detected_at
            if anchor_field == "published_date":
                count += accessible.filter(
                    severity=severity_int,
                    published_date__isnull=True,
                    detected_at__isnull=False,
                ).update(due_date=F("detected_at") + delta)
            updated += count

        return Response(
            {
                "detail": f"Refreshed due dates for {updated} vulnerabilities",
                "updated": updated,
            }
        )

    @action(detail=False, methods=["get"], name="Get sankey data")
    def sankey_data(self, request):
        """
        Returns vulnerability data structured for Sankey diagram:
        Folders -> Severity -> Status (as links)
        """
        folder_id = request.query_params.get("folder", None)

        # Get viewable vulnerabilities
        scoped_folder = (
            Folder.objects.get(id=folder_id) if folder_id else Folder.get_root_folder()
        )
        object_ids = RoleAssignment.get_viewable_object_ids(
            request.user, Vulnerability, scoped_folder
        )

        vulnerabilities = Vulnerability.objects.filter(
            id__in=object_ids
        ).select_related("folder")

        # Build link structure for Sankey: folder -> severity -> status
        links = []
        folder_severity_counts = {}
        severity_status_counts = {}

        for vuln in vulnerabilities:
            # Get folder name
            if vuln.folder:
                folder_name = vuln.folder.name
            else:
                folder_name = "No Folder"

            # Get severity label
            severity_value = vuln.severity
            severity_label = dict(Severity.choices).get(severity_value, "undefined")

            # Get status label
            status_value = vuln.status
            status_label = status_value if status_value else "--"

            # Count folder -> severity links
            folder_severity_key = f"{folder_name}||{severity_label}"
            folder_severity_counts[folder_severity_key] = (
                folder_severity_counts.get(folder_severity_key, 0) + 1
            )

            # Count severity -> status links
            severity_status_key = f"{severity_label}||{status_label}"
            severity_status_counts[severity_status_key] = (
                severity_status_counts.get(severity_status_key, 0) + 1
            )

        # Convert to Sankey link format
        for key, value in folder_severity_counts.items():
            folder, severity = key.split("||")
            links.append({"source": folder, "target": severity, "value": value})

        for key, value in severity_status_counts.items():
            severity, status_label = key.split("||")
            links.append({"source": severity, "target": status_label, "value": value})

        return Response(links)

    @action(detail=False, methods=["get"], name="Get treemap data")
    def treemap_data(self, request):
        """
        Returns vulnerability data structured for treemap visualization:
        Folders -> Severity -> Status
        """
        folder_id = request.query_params.get("folder", None)

        # Get viewable vulnerabilities
        scoped_folder = (
            Folder.objects.get(id=folder_id) if folder_id else Folder.get_root_folder()
        )
        object_ids = RoleAssignment.get_viewable_object_ids(
            request.user, Vulnerability, scoped_folder
        )

        vulnerabilities = Vulnerability.objects.filter(
            id__in=object_ids
        ).select_related("folder")

        # Build hierarchical structure: folder -> severity -> status
        folder_data = {}

        for vuln in vulnerabilities:
            # Get folder name
            if vuln.folder:
                folder_name = vuln.folder.name
                folder_id = str(vuln.folder.id)
            else:
                folder_name = "No Folder"
                folder_id = "no-folder"

            # Get severity label (lowercase for frontend translation)
            severity_value = vuln.severity
            severity_label = dict(Severity.choices).get(severity_value, "undefined")

            # Get status label (from the choice value, not display)
            status_value = vuln.status
            status_label = status_value if status_value else "--"

            # Initialize folder structure if needed
            if folder_name not in folder_data:
                folder_data[folder_name] = {"folder_id": folder_id, "severities": {}}

            # Initialize severity structure if needed
            if severity_label not in folder_data[folder_name]["severities"]:
                folder_data[folder_name]["severities"][severity_label] = {}

            # Count status occurrences
            if (
                status_label
                not in folder_data[folder_name]["severities"][severity_label]
            ):
                folder_data[folder_name]["severities"][severity_label][status_label] = 0

            folder_data[folder_name]["severities"][severity_label][status_label] += 1

        # Convert to treemap structure
        treemap_data = []
        for folder_name, folder_info in folder_data.items():
            folder_node = {
                "name": folder_name,
                "id": folder_info["folder_id"],
                "children": [],
            }

            for severity_name, statuses in folder_info["severities"].items():
                severity_node = {
                    "name": severity_name,
                    "id": f"{folder_info['folder_id']}-{severity_name.lower()}",
                    "children": [],
                }

                for status_name, count in statuses.items():
                    status_node = {
                        "name": status_name,
                        "id": f"{folder_info['folder_id']}-{severity_name.lower()}-{status_name.lower().replace(' ', '-')}",
                        "value": count,
                    }
                    severity_node["children"].append(status_node)

                folder_node["children"].append(severity_node)

            treemap_data.append(folder_node)

        return Response(treemap_data, status=status.HTTP_200_OK)


def _filtering_label_relations():
    for rel in FilteringLabel._meta.related_objects:
        if rel.many_to_many:
            yield (
                rel.through,
                rel.field.m2m_reverse_field_name(),
                rel.field.m2m_field_name(),
            )


def _visible_label_links(request):
    if not hasattr(request, "_label_links"):
        request._label_links = [
            (
                label_col,
                through.objects.filter(
                    **{
                        label_col: OuterRef("pk"),
                        f"{obj_col}_id__in": RoleAssignment.get_viewable_object_ids(
                            request.user,
                            through._meta.get_field(obj_col).related_model,
                        ),
                    }
                ),
            )
            for through, label_col, obj_col in _filtering_label_relations()
        ]
    return request._label_links


def _label_usage_count(request):
    total = Value(0)
    for label_col, links in _visible_label_links(request):
        total = total + Coalesce(
            Subquery(
                links.order_by().values(label_col).annotate(c=Count("*")).values("c"),
                output_field=IntegerField(),
            ),
            0,
        )
    return ExpressionWrapper(total, output_field=IntegerField())


class FilteringLabelFilterSet(GenericFilterSet):
    usage = df.ChoiceFilter(
        choices=[("unused", "unused"), ("rare", "rare"), ("lookalike", "lookalike")],
        method="filter_usage",
    )

    class Meta:
        model = FilteringLabel
        fields = ["folder"]

    def filter_usage(self, queryset, name, value):
        if value == "unused":
            for _, links in _visible_label_links(self.request):
                queryset = queryset.exclude(Exists(links))
            return queryset
        if value == "rare":
            return queryset.filter(usage_count__in=[1, 2])
        groups = defaultdict(list)
        for pk, label in queryset.values_list("pk", "label"):
            groups[label.lower().replace("-", "").replace("_", "")].append(pk)
        return queryset.filter(
            pk__in=[pk for pks in groups.values() if len(pks) > 1 for pk in pks]
        )


class FilteringLabelViewSet(ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows labels to be viewed or edited.
    """

    model = FilteringLabel
    filterset_class = FilteringLabelFilterSet
    search_fields = ["label"]
    autocomplete_fields = ["label"]
    ordering = ["label"]

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "label": {"source": "label", "label": "label", "escape": True},
            "folder": {"source": "folder.name", "label": "folder", "escape": True},
        },
        "filename": "filtering_labels_export",
        "select_related": ["folder"],
    }

    def get_queryset(self):
        queryset = super().get_queryset().select_related("folder")
        params = self.request.query_params

        if self.action in ("list", "export_csv", "export_xlsx") and (
            "usage_count" in params
            or params.get("usage") == "rare"
            or "usage_count" in params.get("ordering", "")
        ):
            return queryset.annotate(usage_count=_label_usage_count(self.request))
        return queryset.annotate(usage_count=Value(None, output_field=IntegerField()))

    @action(detail=True, methods=["get"], url_path="usage")
    def usage(self, request, pk=None):
        label = self.get_object()
        counts = {}
        for through, label_col, obj_col in _filtering_label_relations():
            model = through._meta.get_field(obj_col).related_model
            viewable = RoleAssignment.get_viewable_object_ids(request.user, model)
            counts[model._meta.model_name] = through.objects.filter(
                **{label_col: label, f"{obj_col}_id__in": viewable}
            ).count()
        return Response(counts)

    @action(detail=False, methods=["post"], url_path="merge")
    def merge(self, request):
        target_id = request.data.get("target")
        raw_sources = request.data.get("sources") or []
        if not isinstance(raw_sources, list):
            return Response(
                {"error": "invalidMergeSelection"}, status=status.HTTP_400_BAD_REQUEST
            )
        source_ids = {str(i) for i in raw_sources} - {str(target_id)}
        queryset = self.get_queryset()
        target = queryset.filter(id=target_id).first() if target_id else None
        sources = list(queryset.filter(id__in=source_ids)) if source_ids else []
        if target is None or not sources or len(sources) != len(source_ids):
            return Response(
                {"error": "invalidMergeSelection"}, status=status.HTTP_400_BAD_REQUEST
            )

        change_perm = Permission.objects.get(codename="change_filteringlabel")
        delete_perm = Permission.objects.get(codename="delete_filteringlabel")
        if not RoleAssignment.is_access_allowed(
            user=request.user, perm=change_perm, folder=Folder.get_folder(target)
        ) or not all(
            RoleAssignment.is_access_allowed(
                user=request.user, perm=delete_perm, folder=Folder.get_folder(s)
            )
            for s in sources
        ):
            return Response(
                {"error": "permissionDenied"}, status=status.HTTP_403_FORBIDDEN
            )

        relabelled = 0
        with transaction.atomic():
            locked = list(
                FilteringLabel.objects.select_for_update()
                .filter(id__in=[target.id, *(s.id for s in sources)])
                .order_by("id")
                .values_list("id", flat=True)
            )
            if len(locked) != len(sources) + 1:
                return Response(
                    {"error": "invalidMergeSelection"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            for through, label_col, obj_col in _filtering_label_relations():
                obj_ids = set(
                    through.objects.filter(**{f"{label_col}__in": sources}).values_list(
                        f"{obj_col}_id", flat=True
                    )
                )
                if not obj_ids:
                    continue
                already = set(
                    through.objects.filter(
                        **{label_col: target, f"{obj_col}_id__in": obj_ids}
                    ).values_list(f"{obj_col}_id", flat=True)
                )
                missing = obj_ids - already
                through.objects.bulk_create(
                    through(**{f"{obj_col}_id": oid, f"{label_col}_id": target.id})
                    for oid in missing
                )
                relabelled += len(missing)
            FilteringLabel.objects.filter(id__in=[s.id for s in sources]).delete()

        return Response(
            {"target": str(target.id), "merged": len(sources), "relabelled": relabelled}
        )


class LibraryFilteringLabelViewSet(BaseModelViewSet):
    """
    API endpoint that allows library labels to be viewed or edited.
    """

    model = LibraryFilteringLabel
    filterset_fields = ["folder"]
    search_fields = ["label"]
    ordering = ["label"]

    def get_queryset(self):
        return super().get_queryset().select_related("folder")


class RiskAssessmentFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    perimeter = df.ModelMultipleChoiceFilter(queryset=Perimeter.objects.all())
    risk_matrix = df.ModelMultipleChoiceFilter(queryset=RiskMatrix.objects.all())
    ebios_rm_study = df.ModelMultipleChoiceFilter(queryset=EbiosRMStudy.objects.all())

    status = df.MultipleChoiceFilter(
        choices=RiskAssessment.get_status_choices(), method="filter_status"
    )

    class Meta:
        model = RiskAssessment
        fields = {
            "name": ["exact"],
            "ref_id": ["exact"],
            "authors": ["exact"],
            "reviewers": ["exact"],
            "due_date": ["exact", "year", "month"],
            "eta": ["exact"],
            "filtering_labels": ["exact"],
        }

    def filter_status(self, queryset, name, value):
        ra_undefined_status = queryset.filter(status__isnull=True)
        if "--" in value:
            return queryset.filter(status__in=value) | ra_undefined_status
        return queryset.filter(status__in=value)


class XRaysMixin:
    @action(detail=True, methods=["get"], url_path="x-rays")
    def x_rays(self, request, pk):
        obj = self.get_object()
        if isinstance(
            obj, ComplianceAssessment
        ) and obj.folder_id in get_respondent_scoped_folder_ids(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        return Response(object_xrays(obj, request.user))


class RiskAssessmentViewSet(GroupByMixin, XRaysMixin, BaseModelViewSet):
    """
    API endpoint that allows risk assessments to be viewed or edited.
    """

    model = RiskAssessment
    group_by_fields = {
        "folder": "folder",
        "perimeter": "perimeter",
        "status": "status",
        "authors": "authors",
        "is_locked": "is_locked",
    }
    filterset_class = RiskAssessmentFilterSet
    ordering_remap = {"authors": "authors_label"}
    ordering_nulls_last = ("authors_label",)

    def get_queryset(self):
        queryset = super().get_queryset()
        queryset = queryset.select_related(
            "folder",
            "perimeter",
            "perimeter__folder",
            "risk_matrix",
            "ebios_rm_study",
        ).prefetch_related(
            actor_prefetch("authors"),
            actor_prefetch("reviewers"),
            "risk_scenarios",
        )
        return annotate_actor_ordering(queryset, self)

    def perform_create(self, serializer):
        instance: RiskAssessment = serializer.save()
        if instance.ebios_rm_study:
            # Unlink all previous risk assessments from this EBIOS RM study
            RiskAssessment.objects.filter(
                ebios_rm_study=instance.ebios_rm_study,
                id__in=RoleAssignment.get_changeable_object_ids(
                    self.request.user, RiskAssessment
                ),
            ).exclude(id=instance.id).update(ebios_rm_study=None)

            instance.risk_matrix = instance.ebios_rm_study.risk_matrix
            from ebios_rm.helpers import OPERATIONAL_SCENARIO_ORDER

            ebios_rm_study = EbiosRMStudy.objects.get(id=instance.ebios_rm_study.id)
            for operational_scenario in [
                operational_scenario
                for operational_scenario in ebios_rm_study.operational_scenarios.order_by(
                    *OPERATIONAL_SCENARIO_ORDER
                )
                if operational_scenario.is_selected
            ]:
                # Build comprehensive description from EBIOS RM components
                description_parts = []

                # Feared events
                ro_to = operational_scenario.ro_to
                feared_events = ro_to.feared_events.filter(is_selected=True)
                if feared_events.exists():
                    feared_events_list = []
                    for fe in feared_events:
                        gravity_display = fe.get_gravity_display()
                        gravity_text = (
                            f" [{_('Gravity').capitalize()}: {gravity_display['name']}]"
                            if gravity_display["value"] >= 0
                            else ""
                        )
                        fe_text = f"- {fe.name}{gravity_text}"
                        if fe.description:
                            fe_text += f": {fe.description}"
                        feared_events_list.append(fe_text)
                    feared_events_text = (
                        f"**{_('Feared events').capitalize()}:**\n"
                        + "\n".join(feared_events_list)
                    )
                    description_parts.append(feared_events_text)

                # Risk origin and target objective
                risk_origin_name = (
                    ro_to.risk_origin.get_name_translated
                    if hasattr(ro_to.risk_origin, "get_name_translated")
                    else str(ro_to.risk_origin)
                )
                ro_to_text = f"**{_('Risk origin').capitalize()}:** {risk_origin_name}\n**{_('Target objective').capitalize()}:** {ro_to.target_objective}"
                description_parts.append(ro_to_text)

                # Strategic scenario
                strategic_scenario = operational_scenario.attack_path.strategic_scenario
                if strategic_scenario.description:
                    description_parts.append(
                        f"**{_('Strategic Scenario').capitalize()}:** {strategic_scenario.name}\n{strategic_scenario.description}"
                    )
                elif strategic_scenario.name:
                    description_parts.append(
                        f"**{_('Strategic Scenario').capitalize()}:** {strategic_scenario.name}"
                    )

                # Attack path
                attack_path = operational_scenario.attack_path
                if attack_path.description:
                    description_parts.append(
                        f"**{_('Attack path').capitalize()}:** {attack_path.name}\n{attack_path.description}"
                    )
                elif attack_path.name:
                    description_parts.append(
                        f"**{_('Attack path').capitalize()}:** {attack_path.name}"
                    )

                # Operating modes
                operating_modes = operational_scenario.operating_modes.all()
                if operating_modes.exists():
                    operating_modes_list = []
                    for om in operating_modes:
                        likelihood_display = om.get_likelihood_display()
                        likelihood_text = (
                            f" [{_('Likelihood').capitalize()}: {likelihood_display['name']}]"
                            if likelihood_display["value"] >= 0
                            else ""
                        )
                        om_text = f"- {om.name}{likelihood_text}"
                        if om.description:
                            om_text += f": {om.description}"
                        operating_modes_list.append(om_text)
                    operating_modes_text = (
                        f"**{_('operating modes').capitalize()}:**\n"
                        + "\n".join(operating_modes_list)
                    )
                    description_parts.append(operating_modes_text)
                elif operational_scenario.operating_modes_description:
                    description_parts.append(
                        f"**{_('operating modes').capitalize()}:**\n{operational_scenario.operating_modes_description}"
                    )

                risk_scenario = RiskScenario(
                    risk_assessment=instance,
                    operational_scenario=operational_scenario,
                    name=operational_scenario.name,
                    # EBIOS ref_ids are only unique per parent (AP.01 under every strategic scenario)
                    ref_id=RiskScenario.get_default_ref_id(instance),
                    description="\n\n".join(description_parts),
                )
                if ff_is_enabled("inherent_risk"):
                    risk_scenario.inherent_proba = operational_scenario.likelihood
                    risk_scenario.inherent_impact = operational_scenario.gravity
                else:
                    risk_scenario.current_proba = operational_scenario.likelihood
                    risk_scenario.current_impact = operational_scenario.gravity
                risk_scenario.save()

                risk_scenario.assets.set(operational_scenario.get_assets())
                risk_scenario.threats.set(operational_scenario.threats.all())
                risk_scenario.existing_applied_controls.set(
                    operational_scenario.get_applied_controls()
                )
        instance.save()
        return super().perform_create(serializer)

    @action(
        detail=True,
        methods=["get"],
        name="Preview EBIOS RM sync",
        url_path="sync_preview",
    )
    def sync_preview(self, request, pk=None):
        """
        Preview what a sync from EBIOS RM would produce.
        Auto-detects sync sources and returns them with impact/likelihood info.
        """
        from ebios_rm.helpers import build_sync_preview, detect_sync_sources

        risk_assessment = self.get_object()

        if not risk_assessment.ebios_rm_study:
            return Response(
                {"error": "Risk assessment is not linked to an EBIOS RM study"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ebios_rm_study = risk_assessment.ebios_rm_study
        sources = detect_sync_sources(ebios_rm_study)

        if sources is None:
            return Response(
                {
                    "error": _(
                        "No selected objects found in the EBIOS RM study. "
                        "Please select feared events, attack paths, or operational scenarios first."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(build_sync_preview(ebios_rm_study, sources))

    @action(detail=True, methods=["post"], name="Sync with EBIOS RM")
    def sync_from_ebios_rm(self, request, pk=None):
        """
        Synchronize an existing risk assessment with its linked EBIOS RM study.
        Handles hybrid cases where different objects are at different workshop levels.
        """
        from ebios_rm.helpers import detect_sync_sources, sync_risk_assessment

        risk_assessment = self.get_object()

        if risk_assessment.is_locked:
            return Response(
                {"error": "riskAssessmentLocked"}, status=status.HTTP_403_FORBIDDEN
            )

        if not risk_assessment.ebios_rm_study:
            return Response(
                {"error": "Risk assessment is not linked to an EBIOS RM study"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ebios_rm_study = risk_assessment.ebios_rm_study
        sources = detect_sync_sources(ebios_rm_study)

        if sources is None:
            return Response(
                {"error": "No selected objects found in the EBIOS RM study"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = sync_risk_assessment(risk_assessment, sources)
        return Response(result)

    @action(detail=False, name="Risk assessments per status")
    def per_status(self, request):
        data = assessment_per_status(request.user, RiskAssessment)
        return Response({"results": data})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(RiskAssessment.Status.choices))

    @action(detail=False, name="Get quality check")
    def quality_check(self, request):
        """
        Returns the quality check of the risk assessments
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )
        risk_assessments = RiskAssessment.objects.filter(id__in=viewable_objects)
        keep = linked_findings_filter(request.user)
        res = [
            {"id": a.id, "name": a.name, "quality_check": keep(a.quality_check())}
            for a in risk_assessments
        ]
        return Response({"results": res})

    @action(detail=True, methods=["get"], url_path="quality_check")
    def quality_check_detail(self, request, pk):
        """
        Returns the quality check of the risk_assessment
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )
        if UUID(pk) in viewable_objects:
            risk_assessment = self.get_object()
            return Response(
                linked_findings_filter(request.user)(risk_assessment.quality_check())
            )
        else:
            return Response(status=status.HTTP_403_FORBIDDEN)

    @action(detail=True, name="Get action plan Excel")
    def action_plan_excel(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", RiskAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        risk_assessment = RiskAssessment.objects.get(id=pk)
        viewable = ViewableFilter(request.user)
        selection = resolve_selection(request, risk_assessment)
        link_type = resolve_link_type(request)
        queryset = action_plan_controls(request.user, selection.scenarios, link_type)

        context = {"pk": pk, "link_type": link_type}
        if selection.active:
            context["selected_scenario_ids"] = {
                str(pk) for pk in selection.scenarios.values_list("id", flat=True)
            }
        serializer = RiskAssessmentActionPlanSerializer(
            queryset, many=True, context=context
        )
        # The workbook omits assets, so avoid fetching them for each control.
        serializer.child.fields.pop("assets", None)

        wb = Workbook()
        ws = wb.active
        ws.title = "Action Plan"
        report_selection = selection_report_context(
            selection, risk_assessment.risk_scenarios.count(), request.user
        )
        if report_selection:
            append_selection_sheet(wb, report_selection)

        headers = [
            "Name",
            "Description",
            "Domain",
            "Category",
            "CSF Function",
            "Priority",
            "Status",
            "Progress (%)",
            "ETA",
            "Expiry date",
            "Effort",
            "Impact",
            "Cost",
            "Assigned to",
            "Covered scenarios",
        ]
        ws.append(headers)

        for item in serializer.data:
            row = [
                item.get("name"),
                item.get("description"),
                item.get("folder").get("str"),
                item.get("category"),
                item.get("csf_function"),
                item.get("priority"),
                item.get("status"),
                item.get("progress_field"),
                item.get("eta"),
                item.get("expiry_date"),
                item.get("effort"),
                item.get("control_impact"),
                item.get("annual_cost"),
                "\n".join(
                    ra.get("str")
                    for ra in viewable.serialized(Actor, item.get("owner"))
                ),
                "\n".join(
                    ra.get("str")
                    for ra in viewable.serialized(
                        RiskScenario, item.get("risk_scenarios")
                    )
                ),
            ]
            ws.append([sanitize_xlsx_value(value) for value in row])

        for row_idx, row in enumerate(ws.iter_rows(min_row=2), 2):  # Skip header row
            max_lines = 1
            for cell in row:
                if cell.value and isinstance(cell.value, str):
                    line_count = cell.value.count("\n") + 1
                    max_lines = max(max_lines, line_count)
            ws.row_dimensions[row_idx].height = max(15, max_lines * 15)

        for col in ws.columns:
            max_length = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                try:
                    if cell.value:
                        max_length = max(max_length, len(str(cell.value)))
                except Exception as e:
                    logger.error(f"Error processing cell value: {e}")
                    pass
            ws.column_dimensions[col_letter].width = max_length + 2

        last_col_letter = get_column_letter(len(headers))
        for cell in ws[last_col_letter]:
            cell.alignment = Alignment(wrap_text=True)

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = (
            f'attachment; filename="action_plan_{pk}.xlsx"'
        )
        wb.save(response)

        return response

    @action(detail=True, name="Get risk assessment CSV")
    def risk_assessment_csv(self, request, pk):
        viewable = ViewableFilter(request.user)
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )
        if UUID(pk) in object_ids_view:
            risk_assessment = self.get_object()
            selection = resolve_selection(request, risk_assessment)

            response = HttpResponse(content_type="text/csv; charset=utf-8")
            response.write("\ufeff")

            writer = csv.writer(response, delimiter=";")
            columns = [
                "ref_id",
                "assets",
                "threats",
                "qualifications",
                "name",
                "description",
                "existing_applied_controls",
                "current_impact",
                "current_proba",
                "current_risk",
                "additional_controls",
                "residual_impact",
                "residual_proba",
                "residual_risk",
                "treatment",
                "strength_of_knowledge",
            ]
            if ff_is_enabled("inherent_risk"):
                # insert inherent_risk just before existing_applied_controls
                columns.insert(
                    columns.index("existing_applied_controls"), "inherent_impact"
                )
                columns.insert(
                    columns.index("existing_applied_controls"), "inherent_proba"
                )
                columns.insert(
                    columns.index("existing_applied_controls"), "inherent_level"
                )
            writer.writerow(columns)

            for scenario in viewable(selection.scenarios.order_by("ref_id")):
                additional_controls = ",".join(
                    [m.name for m in viewable(scenario.applied_controls.all())]
                )
                existing_controls = ",".join(
                    [m.name for m in viewable(scenario.existing_applied_controls.all())]
                )

                # ref_id first: names may hold the import's separators
                threats = ",".join(
                    [t.ref_id or t.name for t in viewable(scenario.threats.all())]
                )
                assets = ",".join([t.name for t in viewable(scenario.assets.all())])
                qualifications = ",".join(
                    [str(q) for q in viewable(scenario.qualifications.all())]
                )

                row = [
                    scenario.ref_id,
                    assets,
                    threats,
                    qualifications,
                    scenario.name,
                    scenario.description,
                    existing_controls,
                    scenario.get_current_impact()["name"],
                    scenario.get_current_proba()["name"],
                    scenario.get_current_risk()["name"],
                    additional_controls,
                    scenario.get_residual_impact()["name"],
                    scenario.get_residual_proba()["name"],
                    scenario.get_residual_risk()["name"],
                    scenario.treatment,
                    RiskScenario.DEFAULT_SOK_OPTIONS[scenario.strength_of_knowledge][
                        "name"
                    ],
                ]
                if ff_is_enabled("inherent_risk"):
                    row.insert(
                        columns.index("inherent_impact"),
                        scenario.get_inherent_impact()["name"],
                    )
                    row.insert(
                        columns.index("inherent_proba"),
                        scenario.get_inherent_proba()["name"],
                    )
                    row.insert(
                        columns.index("inherent_level"),
                        scenario.get_inherent_risk()["name"],
                    )
                writer.writerow(escape_csv_row(row))

            return response
        else:
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

    @action(detail=True, name="Get risk assessment XLSX")
    def risk_assessment_xlsx(self, request, pk):
        viewable = ViewableFilter(request.user)
        if not RoleAssignment.is_object_accessible(
            request.user, "view", RiskAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        risk_assessment = self.get_object()
        selection = resolve_selection(request, risk_assessment)
        entries = []

        columns = [
            "ref_id",
            "assets",
            "threats",
            "qualifications",
            "name",
            "description",
            "existing_applied_controls",
            "current_impact",
            "current_proba",
            "current_risk",
            "additional_controls",
            "residual_impact",
            "residual_proba",
            "residual_risk",
            "treatment",
            "strength_of_knowledge",
        ]

        if ff_is_enabled("inherent_risk"):
            # insert inherent_risk columns just before existing_applied_controls
            columns.insert(
                columns.index("existing_applied_controls"), "inherent_impact"
            )
            columns.insert(columns.index("existing_applied_controls"), "inherent_proba")
            columns.insert(columns.index("existing_applied_controls"), "inherent_level")

        scenarios = selection.scenarios.prefetch_related(
            "applied_controls",
            "existing_applied_controls",
            "threats",
            "assets",
            "qualifications",
        ).order_by("ref_id")

        for scenario in viewable(scenarios):
            additional_controls = ", ".join(
                escape_excel_formula(m.name)
                for m in viewable(scenario.applied_controls.all())
            )
            existing_controls = ", ".join(
                escape_excel_formula(m.name)
                for m in viewable(scenario.existing_applied_controls.all())
            )
            # ref_id first: names may hold the import's separators
            threats = ", ".join(
                t.ref_id or t.name for t in viewable(scenario.threats.all())
            )
            assets = ", ".join(
                escape_excel_formula(t.name) for t in viewable(scenario.assets.all())
            )
            qualifications = ", ".join(
                escape_excel_formula(str(q))
                for q in viewable(scenario.qualifications.all())
            )

            entry = {
                "ref_id": escape_excel_formula(scenario.ref_id),
                "assets": assets,
                "threats": threats,
                "qualifications": qualifications,
                "name": escape_excel_formula(scenario.name),
                "description": escape_excel_formula(scenario.description),
                "existing_applied_controls": existing_controls,
                "current_impact": scenario.get_current_impact()["name"],
                "current_proba": scenario.get_current_proba()["name"],
                "current_risk": scenario.get_current_risk()["name"],
                "additional_controls": additional_controls,
                "residual_impact": scenario.get_residual_impact()["name"],
                "residual_proba": scenario.get_residual_proba()["name"],
                "residual_risk": scenario.get_residual_risk()["name"],
                "treatment": scenario.treatment,
                "strength_of_knowledge": RiskScenario.DEFAULT_SOK_OPTIONS[
                    scenario.strength_of_knowledge
                ]["name"],
            }

            if ff_is_enabled("inherent_risk"):
                entry["inherent_impact"] = scenario.get_inherent_impact()["name"]
                entry["inherent_proba"] = scenario.get_inherent_proba()["name"]
                entry["inherent_level"] = scenario.get_inherent_risk()["name"]

            entries.append(entry)

        df = pd.DataFrame(entries, columns=columns)

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Risk Assessment")
            worksheet = writer.sheets["Risk Assessment"]

            threat_col_idx = df.columns.get_loc("threats") + 1
            for row_idx in range(2, len(df) + 2):
                worksheet.cell(row=row_idx, column=threat_col_idx).data_type = "s"

            from openpyxl.styles import Alignment

            # Apply text wrapping to description and control columns
            wrap_columns = [
                "name",
                "description",
                "existing_applied_controls",
                "additional_controls",
            ]
            wrap_indices = [
                df.columns.get_loc(col) + 1 for col in wrap_columns if col in df.columns
            ]

            for col_idx in wrap_indices:
                for row_idx in range(2, len(df) + 2):
                    cell = worksheet.cell(row=row_idx, column=col_idx)
                    cell.alignment = Alignment(wrap_text=True)

            # Adjust column widths
            for idx, col in enumerate(df.columns, 1):
                column_letter = worksheet.cell(row=1, column=idx).column_letter
                if col in wrap_columns:
                    worksheet.column_dimensions[column_letter].width = 40
                else:
                    worksheet.column_dimensions[column_letter].width = 20

            report_selection = selection_report_context(
                selection, risk_assessment.risk_scenarios.count(), request.user
            )
            if report_selection:
                append_selection_sheet(writer.book, report_selection)

        buffer.seek(0)
        response = HttpResponse(
            buffer.read(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="risk_assessment_{pk}.xlsx"'
        )

        return response

    @action(detail=True, name="Get risk assessment PDF")
    def risk_assessment_pdf(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )
        if UUID(pk) in object_ids_view:
            risk_assessment = self.get_object()
            selection = resolve_selection(request, risk_assessment)
            lang = request.user.preferences.get("lang") or "en"
            payload = risk_report_payload(request, risk_assessment, selection, lang)
            response = HttpResponse(
                render_pdf(localized_template("risk_report", lang), payload),
                content_type="application/pdf",
            )
            safe_name = slugify(risk_assessment.name) or "risk-assessment"
            response["Content-Disposition"] = (
                f'attachment; filename="{safe_name}_risk_report.pdf"'
            )
            return response
        else:
            return Response({"error": "Permission denied"})

    @action(detail=True, name="Get risk assessment deck")
    def risk_assessment_pptx(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", RiskAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        risk_assessment = self.get_object()
        selection = resolve_selection(
            request,
            risk_assessment,
            viewable_scenarios(request.user, risk_assessment),
        )
        viewable = ViewableFilter(request.user)
        # The whole deck in one language: level names follow the active one.
        lang = deck_language(request.user.preferences.get("lang"))
        with translation.override(lang):
            context = risk_deck_context(
                risk_report_payload(request, risk_assessment, selection, lang),
                with_mitigated_risks(
                    action_plan_controls(
                        request.user, selection.scenarios, LINK_ADDITIONAL
                    ).prefetch_related(actor_prefetch("owner")),
                    selection.scenarios,
                ),
                lang,
                readable=viewable.allows,
            )
        return deck_response(request, "risk", lang, context, risk_assessment)

    @action(detail=True, name="Get action plan PDF")
    def action_plan_pdf(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )
        if UUID(pk) in object_ids_view:
            risk_assessment: RiskAssessment = self.get_object()
            selection = resolve_selection(request, risk_assessment)
            link_type = resolve_link_type(request)
            scenarios = selection.scenarios
            applied_controls = list(
                action_plan_controls(request.user, scenarios, link_type)
                .prefetch_related(
                    "risk_scenarios", "risk_scenarios_e", actor_prefetch("owner")
                )
                .order_by("eta")
            )
            viewable = ViewableFilter(request.user)
            scenario_ids = {scenario.id for scenario in scenarios}
            linked = {}
            for control in applied_controls:
                related = []
                if link_type != LINK_EXISTING:
                    related += control.risk_scenarios.all()
                if link_type != LINK_ADDITIONAL:
                    related += control.risk_scenarios_e.all()
                linked[control.id] = sorted(
                    {str(s) for s in related if s.id in scenario_ids}
                )
            lang = request.user.preferences.get("lang") or "en"
            payload = action_plan_context(
                risk_assessment,
                applied_controls,
                lang,
                linked,
                tz=get_report_timezone(),
                readable=viewable.allows,
            )
            payload["selection"] = selection_report_context(
                selection, risk_assessment.risk_scenarios.count(), request.user
            )
            response = HttpResponse(
                render_pdf(localized_template("action_plan", lang), payload),
                content_type="application/pdf",
            )
            safe_name = slugify(risk_assessment.name) or "risk-assessment"
            response["Content-Disposition"] = (
                f'attachment; filename="{safe_name}_action_plan.pdf"'
            )
            return response
        else:
            return Response({"error": "Permission denied"})

    @action(detail=True, methods=["get"], url_path="scenario-selection")
    def scenario_selection(self, request, pk):
        """Resolve the `scenario__*` params into the selected scenarios.

        Only the scenarios the user can view are selected and counted, as in
        the scenario list. Returns the selected ids and counts and the values
        dropped because their object no longer exists. `facets` holds the filters with a fixed set of
        values (tolerance, treatment, levels): how many scenarios each value
        would keep given the other active filters. `related_filters` holds the
        filters on related objects (owner, threats, assets, qualifications,
        labels): whether the assessment has any to pick, and the labels of the
        values applied. Their options are paged, see `scenario-selection/options/`.
        """
        risk_assessment = self.get_object()
        selection = resolve_selection(
            request,
            risk_assessment,
            viewable_scenarios(request.user, risk_assessment),
        )
        return Response(
            {
                "count": selection.scenarios.count(),
                "total": selection.base.count(),
                "ids": [
                    str(pk) for pk in selection.scenarios.values_list("id", flat=True)
                ],
                "filters": selection.filters,
                "ignored": selection.ignored,
                "risk_tolerance": risk_assessment.risk_tolerance,
                # Level names, translated, indexed by level value.
                "levels": [
                    str(level.get("name", ""))
                    for level in risk_assessment.risk_matrix.parse_json_translated().get(
                        "risk", []
                    )
                ],
                "facets": selection_facets(selection, request),
                "related_filters": selection_related_filters(selection, request),
            }
        )

    @action(detail=True, methods=["get"], url_path="scenario-selection/options")
    def scenario_selection_options(self, request, pk):
        """One page of the values a related selection filter offers.

        `filter` names the filter: owner, threats, assets, qualifications or
        filtering_labels. Only objects viewable by the user and linked to a
        scenario of this assessment they can view are listed. Each comes with
        the number of such scenarios it would keep given the other
        `scenario__*` params. Applied
        values come first, then the values keeping the most scenarios.

        `q` narrows the options by label (`search` already searches the risk
        assessments themselves). `limit` (25 by default, 100 at most) and
        `offset` page through them.
        """
        risk_assessment = self.get_object()
        selection = resolve_selection(
            request,
            risk_assessment,
            viewable_scenarios(request.user, risk_assessment),
        )
        options = related_filter_options(
            selection,
            request.query_params.get("filter", ""),
            request,
            search=request.query_params.get("q", ""),
        )
        paginator = RelatedOptionsPagination()
        page = paginator.paginate_queryset(options, request, view=self)
        return paginator.get_paginated_response(
            [
                {"value": str(obj.pk), "label": str(obj), "count": obj.scenario_count}
                for obj in page
            ]
        )

    @action(
        detail=True,
        name="Duplicate risk assessment",
        methods=["post"],
        serializer_class=RiskAssessmentDuplicateSerializer,
    )
    def duplicate(self, request, pk):
        serializer = RiskAssessmentDuplicateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment
        )

        if UUID(pk) in object_ids_view:
            risk_assessment = self.get_object()

            perimeter = data.get("perimeter")
            # folder always follows the perimeter, as on update
            folder = perimeter.folder if perimeter else data.get("folder")
            target_models = [RiskAssessment]
            if risk_assessment.risk_scenarios.exists():
                target_models.append(RiskScenario)
                check_folder_view_permission(
                    request.user, risk_assessment.folder, RiskScenario
                )
            check_folder_add_permission(request.user, folder, *target_models)

            duplicate_risk_assessment = RiskAssessment.objects.create(
                name=data.get("name"),
                description=data.get("description"),
                perimeter=perimeter,
                folder=folder,
                version=data.get("version"),
                risk_matrix=risk_assessment.risk_matrix,
                ref_id=data.get("ref_id"),
                eta=risk_assessment.eta,
                due_date=risk_assessment.due_date,
                status=risk_assessment.status,
            )

            duplicate_risk_assessment.authors.set(risk_assessment.authors.all())
            duplicate_risk_assessment.reviewers.set(risk_assessment.reviewers.all())

            for scenario in risk_assessment.risk_scenarios.all():
                duplicate_scenario = RiskScenario.objects.create(
                    risk_assessment=duplicate_risk_assessment,
                    name=scenario.name,
                    description=scenario.description,
                    treatment=scenario.treatment,
                    target_treatment_date=scenario.target_treatment_date,
                    inherent_proba=scenario.inherent_proba,
                    inherent_impact=scenario.inherent_impact,
                    current_proba=scenario.current_proba,
                    current_impact=scenario.current_impact,
                    residual_proba=scenario.residual_proba,
                    residual_impact=scenario.residual_impact,
                    strength_of_knowledge=scenario.strength_of_knowledge,
                    justification=scenario.justification,
                    ref_id=scenario.ref_id,
                )

                duplicate_scenario.qualifications.set(scenario.qualifications.all())

                for field in [
                    "applied_controls",
                    "threats",
                    "assets",
                    "existing_applied_controls",
                ]:
                    duplicate_related_objects(
                        scenario,
                        duplicate_scenario,
                        duplicate_risk_assessment.folder,
                        field,
                        request.user,
                    )

                if duplicate_risk_assessment.folder in [risk_assessment.folder] + [
                    folder for folder in risk_assessment.folder.get_sub_folders()
                ]:
                    duplicate_scenario.owner.set(scenario.owner.all())

                duplicate_scenario.save()

            duplicate_risk_assessment.save()
            return Response(
                {
                    "results": self._mask_related_objects(
                        RiskAssessmentReadSerializer(duplicate_risk_assessment)
                    )
                }
            )

    @action(
        detail=True,
        methods=["post"],
        url_path="sync-to-actions",
    )
    def sync_to_applied_controls(self, request, pk):
        dry_run = request.query_params.get("dry_run", True)
        if dry_run == "false":
            dry_run = False
        reset_residual = request.data.get("reset_residual", False)
        risk_assessment = RiskAssessment.objects.get(id=pk)

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_riskassessment"),
            folder=Folder.get_folder(risk_assessment),
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        if not dry_run and risk_assessment.is_locked:
            return Response(
                {"error": "riskAssessmentLocked"}, status=status.HTTP_403_FORBIDDEN
            )

        changes = risk_assessment.sync_to_applied_controls(
            reset_residual=reset_residual, dry_run=dry_run
        )
        return Response(
            {
                "changes": self._mask_related_objects(
                    RiskScenarioReadSerializer(changes, many=True),
                    model=RiskScenario,
                )
            }
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="convert_to_quantitative",
    )
    def convert_to_quantitative(self, request, pk):
        """
        Convert a qualitative risk assessment to a quantitative risk study.

        Expected payload:
        {
            "probability_anchors": [{"index": 0, "value": 0.05}, ...],
            "impact_anchors": [{"index": 0, "central_value": 25000}, ...],
            "loss_threshold": 100000
        }
        """
        from crq.models import (
            QuantitativeRiskStudy,
            QuantitativeRiskScenario,
            QuantitativeRiskHypothesis,
        )

        risk_assessment: RiskAssessment = self.get_object()

        # Check permissions
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_quantitativeriskstudy"),
            folder=risk_assessment.folder,
        ):
            return Response(
                {
                    "detail": "You do not have permission to create quantitative risk studies in this domain."
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # Validate payload
        probability_anchors = request.data.get("probability_anchors", [])
        impact_anchors = request.data.get("impact_anchors", [])
        loss_threshold = request.data.get("loss_threshold")

        if not probability_anchors or not impact_anchors or loss_threshold is None:
            return Response(
                {
                    "detail": "Missing required fields: probability_anchors, impact_anchors, and loss_threshold"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate loss_threshold is a positive number
        try:
            loss_threshold = float(loss_threshold)
            if loss_threshold <= 0:
                return Response(
                    {"detail": "loss_threshold must be greater than 0"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except TypeError, ValueError:
            return Response(
                {"detail": "loss_threshold must be a valid number"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate and build probability mapping
        probability_map = {}
        try:
            for item in probability_anchors:
                idx = item["index"]
                value = float(item["value"])
                if not (0 <= value <= 1):
                    return Response(
                        {
                            "detail": f"Probability value must be between 0 and 1, got {value} for index {idx}"
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                probability_map[idx] = value
        except (KeyError, TypeError, ValueError) as e:
            logger.warning(f"Invalid probability anchor format: {e}")
            return Response(
                {
                    "detail": "Invalid probability anchor format. Each anchor must have 'index' and 'value' fields, with value between 0 and 1."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate and build impact mapping
        # Using a narrow fixed ratio: roughly ±30% around central value
        # LB = central_value * 0.7, UB = central_value * 1.43
        # This gives a spread factor of ~2x which minimizes overlap between adjacent levels
        impact_map = {}
        try:
            for item in impact_anchors:
                idx = item["index"]
                central_value = float(item["central_value"])
                if central_value <= 0:
                    return Response(
                        {
                            "detail": f"Impact central value must be positive, got {central_value} for index {idx}"
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                impact_map[idx] = {
                    "lb": central_value * 0.7,
                    "ub": central_value * 1.43,
                }
        except (KeyError, TypeError, ValueError) as e:
            logger.warning(f"Invalid impact anchor format: {e}")
            return Response(
                {
                    "detail": "Invalid impact anchor format. Each anchor must have 'index' and 'central_value' fields, with central_value greater than 0."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Generate ref_id for the quantitative study
        # If source has ref_id, append _QUANT, otherwise leave blank
        quant_ref_id = (
            f"{risk_assessment.ref_id}_QUANT" if risk_assessment.ref_id else ""
        )

        # Create the quantitative risk study with [QUANT] prefix
        quantitative_study = QuantitativeRiskStudy.objects.create(
            name=f"[QUANT] {risk_assessment.name}",
            description=f"Converted from qualitative risk assessment: {risk_assessment.name}\n\n{risk_assessment.description or ''}",
            folder=risk_assessment.folder,
            ref_id=quant_ref_id,
            status=risk_assessment.status if risk_assessment.status else "planned",
            loss_threshold=loss_threshold,
            distribution_model="lognormal_ci90",
        )

        # Copy authors and reviewers
        quantitative_study.authors.set(risk_assessment.authors.all())
        quantitative_study.reviewers.set(risk_assessment.reviewers.all())

        scenarios_converted = 0
        scenarios_skipped = 0

        # Convert each risk scenario to a quantitative risk scenario
        for scenario in risk_assessment.risk_scenarios.all():
            # Skip scenarios without threats or assets
            if not scenario.threats.exists() and not scenario.assets.exists():
                logger.info(
                    f"Skipping scenario '{scenario.name}' - no threats or assets associated"
                )
                scenarios_skipped += 1
                continue

            # Check if we have current probability and impact
            current_proba = scenario.current_proba
            current_impact = scenario.current_impact
            has_current = (
                current_proba is not None
                and current_impact is not None
                and current_proba in probability_map
                and current_impact in impact_map
            )

            # Check if we have residual probability and impact
            residual_proba = scenario.residual_proba
            residual_impact = scenario.residual_impact
            has_residual = (
                residual_proba is not None
                and residual_impact is not None
                and residual_proba in probability_map
                and residual_impact in impact_map
            )

            # Skip if we don't have at least current values
            if not has_current and not has_residual:
                logger.info(
                    f"Skipping scenario '{scenario.name}' - no valid probability/impact values"
                )
                scenarios_skipped += 1
                continue

            # Create quantitative risk scenario with same name and ref_id
            quant_scenario = QuantitativeRiskScenario.objects.create(
                quantitative_risk_study=quantitative_study,
                name=scenario.name,
                description=scenario.description or "",
                ref_id=scenario.ref_id or "",
                folder=risk_assessment.folder,
            )

            # Copy threats, assets, and owners
            quant_scenario.threats.set(scenario.threats.all())
            quant_scenario.assets.set(scenario.assets.all())
            quant_scenario.vulnerabilities.set(scenario.vulnerabilities.all())
            quant_scenario.owner.set(scenario.owner.all())

            # Delete the auto-created "baseline" current hypothesis
            # (we'll create our own if needed)
            QuantitativeRiskHypothesis.objects.filter(
                quantitative_risk_scenario=quant_scenario, risk_stage="current"
            ).delete()

            # Create current hypothesis if current values are set
            if has_current:
                probability_value = probability_map[current_proba]
                impact_value = impact_map[current_impact]

                current_hypothesis = QuantitativeRiskHypothesis.objects.create(
                    quantitative_risk_scenario=quant_scenario,
                    name="current",
                    risk_stage="current",
                    ref_id=scenario.ref_id or "",
                    folder=risk_assessment.folder,
                    parameters={
                        "probability": probability_value,
                        "impact": {
                            "distribution": "LOGNORMAL-CI90",
                            "lb": impact_value["lb"],
                            "ub": impact_value["ub"],
                        },
                    },
                )

                # Link to existing applied controls
                if scenario.existing_applied_controls.exists():
                    current_hypothesis.existing_applied_controls.set(
                        scenario.existing_applied_controls.all()
                    )
                current_hypothesis.save()

                # Run simulation for the current hypothesis
                try:
                    current_hypothesis.run_simulation()
                    logger.info(
                        f"Simulation completed for current hypothesis: {scenario.name}"
                    )
                except Exception as e:
                    logger.error(
                        "Failed to run simulation for scenario",
                        scenario=scenario.name,
                        error=e,
                    )

            # Create residual hypothesis if residual values are set
            if has_residual:
                residual_probability_value = probability_map[residual_proba]
                residual_impact_value = impact_map[residual_impact]

                residual_hypothesis = QuantitativeRiskHypothesis.objects.create(
                    quantitative_risk_scenario=quant_scenario,
                    name="residual",
                    risk_stage="residual",
                    is_selected=True,
                    ref_id=f"{scenario.ref_id}_RES" if scenario.ref_id else "",
                    folder=risk_assessment.folder,
                    parameters={
                        "probability": residual_probability_value,
                        "impact": {
                            "distribution": "LOGNORMAL-CI90",
                            "lb": residual_impact_value["lb"],
                            "ub": residual_impact_value["ub"],
                        },
                    },
                )

                # Link to existing controls and added controls
                if scenario.existing_applied_controls.exists():
                    residual_hypothesis.existing_applied_controls.set(
                        scenario.existing_applied_controls.all()
                    )
                if scenario.applied_controls.exists():
                    residual_hypothesis.added_applied_controls.set(
                        scenario.applied_controls.all()
                    )
                residual_hypothesis.save()

                # Run simulation for the residual hypothesis
                try:
                    residual_hypothesis.run_simulation()
                    logger.info(
                        f"Simulation completed for residual hypothesis: {scenario.name}"
                    )
                except Exception as e:
                    logger.error(
                        "Failed to run simulation for residual scenario",
                        scenario=scenario.name,
                        error=e,
                    )

            scenarios_converted += 1

        logger.info(
            f"Conversion completed: {scenarios_converted} scenarios converted, {scenarios_skipped} skipped"
        )

        return Response(
            {
                "message": "Conversion successful",
                "quantitative_risk_study_id": str(quantitative_study.id),
                "scenarios_converted": scenarios_converted,
                "scenarios_skipped": scenarios_skipped,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"], url_path="risk_analytics")
    def risk_analytics(self, request, pk=None):
        """Analytics data for a single risk assessment."""
        from collections import defaultdict

        risk_assessment = self.get_object()

        scenarios = RiskScenario.objects.filter(
            risk_assessment=risk_assessment
        ).prefetch_related(
            Prefetch(
                "threats",
                queryset=Threat.objects.filter(
                    id__in=RoleAssignment.get_viewable_object_ids(request.user, Threat)
                ),
            ),
            Prefetch(
                "assets",
                queryset=Asset.objects.filter(
                    id__in=RoleAssignment.get_viewable_object_ids(request.user, Asset)
                ),
            ),
            "applied_controls",
        )

        # 1. Threats breakdown: count scenarios per visible threat
        threat_counts: dict[str, int] = defaultdict(int)
        for scenario in scenarios:
            for threat in scenario.threats.all():
                threat_counts[threat.name] += 1

        sorted_threats = sorted(threat_counts.items(), key=lambda x: x[1], reverse=True)
        max_threat = max(threat_counts.values(), default=0)
        threats_data = {
            "labels": [{"name": name, "max": max_threat} for name, _ in sorted_threats],
            "values": [count for _, count in sorted_threats],
        }

        # 2. Treatment distribution (skip empty treatments)
        treatment_counts: dict[str, int] = defaultdict(int)
        for scenario in scenarios:
            if scenario.treatment:
                treatment_counts[scenario.treatment] += 1
        sorted_treatments = sorted(
            treatment_counts.items(), key=lambda x: x[1], reverse=True
        )
        treatment_data = {
            "labels": [t for t, _ in sorted_treatments],
            "values": [c for _, c in sorted_treatments],
        }

        # 3. Strength of knowledge distribution (exclude undefined/--)
        sok_label_map = {0: "low", 1: "medium", 2: "high"}
        sok_counts: dict[int, int] = defaultdict(int)
        for scenario in scenarios:
            if scenario.strength_of_knowledge >= 0:
                sok_counts[scenario.strength_of_knowledge] += 1
        sorted_sok = sorted(sok_counts.items(), key=lambda x: x[0])
        sok_data = {
            "labels": [sok_label_map.get(k, str(k)) for k, _ in sorted_sok],
            "values": [c for _, c in sorted_sok],
        }

        # 4. Assets at risk: count scenarios per visible asset, sorted
        asset_counts: dict[str, int] = defaultdict(int)
        for scenario in scenarios:
            for asset in scenario.assets.all():
                asset_counts[asset.name] += 1
        sorted_assets = sorted(asset_counts.items(), key=lambda x: x[1], reverse=True)
        assets_data = {
            "labels": [name for name, _ in sorted_assets],
            "values": [count for _, count in sorted_assets],
        }

        return Response(
            {
                "threats": threats_data,
                "treatment": treatment_data,
                "strength_of_knowledge": sok_data,
                "assets": assets_data,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["get"], url_path="risk_timeline")
    def risk_timeline(self, request, pk=None):
        """Returns risk metrics over time from BuiltinMetricSample snapshots."""
        from django.contrib.contenttypes.models import ContentType
        from metrology.models import BuiltinMetricSample

        risk_assessment = self.get_object()
        content_type = ContentType.objects.get_for_model(risk_assessment)

        # Extract risk level colors from the matrix
        risk_level_colors = {}
        if risk_assessment.risk_matrix:
            try:
                risk_levels = risk_assessment.risk_matrix.risk or []
                for level in risk_levels:
                    risk_level_colors[level.get("name", "")] = level.get(
                        "hexcolor", "#6b7280"
                    )
            except KeyError, TypeError, AttributeError:
                pass

        samples = (
            BuiltinMetricSample.objects.filter(
                content_type=content_type,
                object_id=risk_assessment.id,
            )
            .order_by("date")
            .values("date", "metrics")
        )

        timeline = []
        for sample in samples:
            metrics = sample["metrics"]
            timeline.append(
                {
                    "date": sample["date"].isoformat(),
                    "total_scenarios": metrics.get("total_scenarios", 0),
                    "current_level_breakdown": metrics.get(
                        "current_level_breakdown", {}
                    ),
                    "residual_level_breakdown": metrics.get(
                        "residual_level_breakdown", {}
                    ),
                    "treatment_breakdown": metrics.get("treatment_breakdown", {}),
                }
            )

        return Response(
            {"timeline": timeline, "risk_level_colors": risk_level_colors},
            status=status.HTTP_200_OK,
        )
