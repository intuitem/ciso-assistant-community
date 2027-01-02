from openpyxl.styles import Alignment
import contextlib
import csv
from django.db.models import (
    F,
    Count,
    Q,
    IntegerField,
    Value,
    When,
    Case,
)

from collections import Counter
from uuid import UUID
import django_filters as df

import shutil
from pathlib import Path
import humanize


import pandas as pd
import io


from webhooks.service import dispatch_webhook_event
from ..generators import (
    findings_assessment_context,
    incident_context,
    nis2_notification_context,
)
from ..pptx_decks import (
    deck_language,
    findings_deck_context,
)
from ..typst_render import localized_template, render_pdf

from django.utils import translation
from django.utils.text import slugify
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page


from django.contrib.auth.models import Permission
from django.conf import settings

from django.db import models
from django.forms import ValidationError
from django.http import HttpResponse
from django.middleware import csrf
from django.shortcuts import get_object_or_404
from iam.models import Folder, Permission, RoleAssignment
from iam.utils import ViewableFilter
from rest_framework import permissions, status
from custom_fields.filters import CustomFieldFilterBackend, CustomFieldSearchFilter
from core.search_filters import LabelSearchFilter
from rest_framework.decorators import (
    action,
    api_view,
    permission_classes,
    renderer_classes,
)
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
)


from core.helpers import *
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    StoredLibrary,
)
from core.utils import (
    DEFAULT_VISIBILITY,
    THIRD_PARTY_VISIBILITY,
    escape_excel_formula,
    sanitize_xlsx_value,
    format_report_timestamp,
    get_report_timezone,
    get_respondent_scoped_folder_ids,
    is_field_visible_to,
)


from privacy.models import DataBreach

from ..models import *
from ..serializers import *

from ..models import Severity

DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from global_settings.utils import (
    ff_is_enabled,
)


from .base import (
    GroupByMixin,
    BaseModelViewSet,
    ExportMixin,
    GenericFilterSet,
    LONG_CACHE_TTL,
    NullableModelChoiceFilter,
    RespondentActionGuardMixin,
    _serialize_suggestion_preview,
    actor_prefetch,
    annotate_actor_ordering,
    audit_reader_role,
    deck_response,
    escape_csv_row,
    get_mapping_max_depth,
    inactive_assessment_filter,
    logger,
)


class RequirementAssessmentFilterSet(GenericFilterSet):
    inactive_assessment = inactive_assessment_filter("compliance_assessment")

    class Meta(GenericFilterSet.Meta):
        model = RequirementAssessment
        fields = {
            "folder": ["exact"],
            "folder__name": ["exact"],
            "evidences": ["exact"],
            "compliance_assessment": ["exact"],
            "applied_controls": ["exact"],
            "security_exceptions": ["exact"],
            "requirement__urn": ["exact"],
            "requirement__ref_id": ["exact"],
            "result": ["exact"],
            "extended_result": ["exact"],
            "compliance_assessment__ref_id": ["exact"],
            "compliance_assessment__perimeter": ["exact"],
            "compliance_assessment__perimeter__name": ["exact"],
            "compliance_assessment__assets__ref_id": ["exact"],
            "requirement__assessable": ["exact"],
            "created_at": ["gte", "lt"],
            "updated_at": ["gte", "lt"],
        }


class RequirementAssessmentViewSet(RespondentActionGuardMixin, BaseModelViewSet):
    """
    API endpoint that allows requirement assessments to be viewed or edited.
    """

    model = RequirementAssessment
    audit_lookup = "requirement_assessments__pk"
    # Raising a finding is an edit of the requirement assessment, not an "add" of one:
    # nobody has add_requirementassessment, they are created with the audit.
    permission_overrides = {"findings_binder": "change_requirementassessment"}

    @action(detail=True, methods=["get"], url_path="quality_check")
    def quality_check_detail(self, request, pk):
        """Quality findings for a single requirement assessment.

        The audit-level check at /compliance-assessments/{id}/quality_check runs
        the very same rules over every requirement in scope.
        """
        requirement_assessment = self.get_object()
        return Response(requirement_assessment.quality_check())

    @action(detail=True, methods=["post"], url_path="findings-binder")
    def findings_binder(self, request, pk=None):
        """Return the audit's findings binder, creating it on first use."""
        if not ff_is_enabled("findings_from_requirements"):
            return Response(
                {"error": "This feature is not enabled."},
                status=status.HTTP_403_FORBIDDEN,
            )

        requirement_assessment = self.get_object()
        audit = requirement_assessment.compliance_assessment
        if audit.is_locked:
            return Response(
                {"error": "Cannot raise a finding on a locked audit"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # `add_findingsassessment` on the audit's folder is what authorizes creating it.
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_findingsassessment"),
            folder=audit.folder,
        ):
            raise PermissionDenied(
                {"folder": "You do not have permission to add a findings binder here"}
            )

        binder = FindingsAssessment.binder_of(audit)
        created = binder is None
        if created:
            binder = FindingsAssessment.create_binder(audit)
        return Response(
            {"id": str(binder.id), "name": binder.name, "created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    filterset_class = RequirementAssessmentFilterSet
    search_fields = [
        "requirement__name",
        "requirement__description",
        "requirement__urn",
    ]

    def get_queryset(self):
        """Optimize queries for table view and serializer - high-impact due to many nested relationships"""
        qs = (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "folder__parent_folder",  # For get_folder_full_path() optimization
                "compliance_assessment",  # Displayed in table and serialized
                "compliance_assessment__framework",  # Needed by to_representation field visibility
                "compliance_assessment__perimeter",  # perimeter field uses compliance_assessment.perimeter
                "compliance_assessment__perimeter__folder",  # Nested FieldsRelatedField optimization
                "requirement",  # Used for name (__str__), description, assessable in table
            )
            .prefetch_related(
                "evidences",  # ManyToManyField serialized as FieldsRelatedField
                "applied_controls",  # ManyToManyField to AppliedControl
                "security_exceptions",  # ManyToManyField serialized as FieldsRelatedField
                "findings",  # Reverse FK from Finding serialized as FieldsRelatedField
                "answers",  # Reverse FK from Answer, used by get_answers() in read serializer
                "answers__question",  # Needed by build_answers_dict() to get question.urn and question.type
                "answers__selected_choices",  # Needed by build_answers_dict() to get choice ref_ids
                "requirement__questions",  # Needed by FilteredNodeSerializer.questions
                "requirement__questions__choices",  # Needed by get_questions_translated
                "requirement__reference_controls",  # Needed by associated_reference_controls property
                "requirement__threats",  # Needed by associated_threats property
            )
        )
        # Respondents' rows are scoped by the IAM (respondent_hidden_rows).
        return qs

    def filter_queryset(self, queryset):
        # A filter or sort on a field hidden from the respondent would reveal it.
        folders = get_respondent_scoped_folder_ids(self.request.user)
        audits = ComplianceAssessment.objects.filter(folder_id__in=folders)
        if audit_ids := self.request.query_params.getlist("compliance_assessment"):
            # Scoped to these audits: only their visibility matters.
            valid_ids = []
            for audit_id in audit_ids:
                with contextlib.suppress(ValueError):
                    valid_ids.append(UUID(audit_id))
            audits = audits.filter(id__in=valid_ids)
        if folders and audits.exists():
            hidden = {
                field
                for field in {
                    *DEFAULT_VISIBILITY,
                    *THIRD_PARTY_VISIBILITY,
                    "is_score_overridden",
                }
                for audit in audits.only("id", "field_visibility")
                if not is_field_visible_to(audit, field, "respondent")
            } | {"mapping_inference"}
            params = self.request._request.GET.copy()
            for key in list(params):
                if key.split("__")[0] in hidden:
                    del params[key]
            if "ordering" in params:
                params["ordering"] = ",".join(
                    term
                    for term in map(str.strip, params["ordering"].split(","))
                    if term.lstrip("-").split("__")[0] not in hidden
                )
            self.request._request.GET = params
        return super().filter_queryset(queryset)

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        self._preset_parent_requirements(page if page is not None else queryset)
        return page

    @staticmethod
    def _preset_parent_requirements(requirement_assessments):
        """Batch-resolve RequirementNode.parent_requirement for the page: the
        property falls back to one query per row when _parent_requirement_obj
        is not preset (urn is globally unique, so one urn__in fetch is
        equivalent)."""
        requirements = [
            ra.requirement
            for ra in requirement_assessments
            if getattr(ra, "requirement", None)
        ]
        parent_urns = {req.parent_urn for req in requirements if req.parent_urn}
        if not parent_urns:
            return
        parents_by_urn = {
            node.urn: node
            for node in RequirementNode.objects.filter(urn__in=parent_urns)
        }
        for req in requirements:
            parent = parents_by_urn.get(req.parent_urn)
            if parent:
                req._parent_requirement_obj = parent

    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=False, name="Get updatable measures")
    def updatables(self, request):
        object_ids_change = RoleAssignment.get_changeable_object_ids(
            request.user, AppliedControl
        )
        return Response({"results": list(object_ids_change)})

    @action(
        detail=False, name="Something"
    )  # Write a good name for the "name" keyword argument
    def per_status(self, request):
        data = applied_control_per_status(request.user)
        return Response({"results": data})

    @action(detail=False, name="Get the ordered todo applied controls")
    def todo(self, request):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        measures = sorted(
            AppliedControl.objects.filter(id__in=object_ids_view)
            .exclude(status="done")
            .order_by("eta"),
            key=lambda mtg: mtg.get_ranking_score(),
            reverse=True,
        )

        """measures = [{
            key: getattr(mtg,key)
            for key in [
                "id","folder","reference_control","type","status","effort","cost","name","description","eta","link","created_at","updated_at"
            ]
        } for mtg in measures]
        for i in range(len(measures)) :
            measures[i]["id"] = str(measures[i]["id"])
            measures[i]["folder"] = str(measures[i]["folder"].name)
            for key in ["created_at","updated_at","eta"] :
                measures[i][key] = str(measures[i][key])"""

        ranking_scores = {str(mtg.id): mtg.get_ranking_score() for mtg in measures}

        measures = self._mask_related_objects(
            AppliedControlReadSerializer(measures, many=True), model=AppliedControl
        )

        for i in range(len(measures)):
            measures[i]["ranking_score"] = ranking_scores[measures[i]["id"]]

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": measures})

    @action(detail=False, name="Get the secuity measures to review")
    def to_review(self, request):
        measures = self._mask_related_objects(
            AppliedControlReadSerializer(measures_to_review(request.user), many=True),
            model=AppliedControl,
        )

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": measures})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(RequirementAssessment.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get result choices")
    def result(self, request):
        return Response(dict(RequirementAssessment.Result.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get extended result choices")
    def extended_result(self, request):
        return Response(dict(RequirementAssessment.ExtendedResult.choices))

    @staticmethod
    @api_view(["GET", "POST"])
    @renderer_classes([JSONRenderer])
    def create_suggested_applied_controls(request, pk):
        requirement_assessment = get_object_or_404(
            RequirementAssessment,
            id=pk,
            id__in=RoleAssignment.get_viewable_object_ids(
                request.user, RequirementAssessment
            ),
        )
        dry_run = str(request.query_params.get("dry_run", "false")).lower() in {
            "true",
            "1",
            "yes",
        }
        if request.method == "GET":
            dry_run = True
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_appliedcontrol"),
            folder=requirement_assessment.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        if (
            not dry_run
            and audit_reader_role(
                request.user, requirement_assessment.compliance_assessment
            )
            == "respondent"
            and requirement_assessment.assignments.filter(
                status__in=["submitted", "closed"]
            ).exists()
        ):
            raise PermissionDenied(
                "Cannot modify: this requirement's assignment has been submitted or closed."
            )
        selected_reference_control_ids = None
        if request.method == "POST" and request.data:
            raw = request.data.get("selected_reference_control_ids")
            if raw is not None:
                if not isinstance(raw, list) or not all(
                    isinstance(i, str) for i in raw
                ):
                    return Response(
                        {
                            "selected_reference_control_ids": "Must be a list of strings."
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                selected_reference_control_ids = raw
        if dry_run:
            preview = requirement_assessment.preview_suggested_applied_controls(
                selected_reference_control_ids=selected_reference_control_ids,
            )
            return Response(
                _serialize_suggestion_preview(preview),
                status=status.HTTP_200_OK,
            )
        if requirement_assessment.is_locked:
            return Response({"error": "auditLocked"}, status=status.HTTP_403_FORBIDDEN)
        controls = requirement_assessment.create_applied_controls_from_suggestions(
            dry_run=dry_run,
            selected_reference_control_ids=selected_reference_control_ids,
        )
        return Response(
            BaseModelViewSet(request=request)._mask_related_objects(
                AppliedControlReadSerializer(controls, many=True), model=AppliedControl
            ),
            status=status.HTTP_200_OK,
        )


class RequirementMappingSetViewSet(BaseModelViewSet):
    model = StoredLibrary

    filterset_fields = [
        "provider",
    ]

    search_fields = ["name", "provider"]

    def get_serializer_class(self, **kwargs):
        return RequirementMappingSetReadSerializer

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(
                Q(content__requirement_mapping_set__isnull=False)
                | Q(content__requirement_mapping_sets__isnull=False)
            )
        )

    def _get_optimized_object_data(self, queryset):
        """Batch-resolve source/target framework names for the page.

        Names are read from each framework's library content so they resolve
        whether or not the framework has been imported, in a single query.
        """
        optimized_data = super()._get_optimized_object_data(queryset)

        framework_urns = set()
        for obj in queryset:
            rms_list = obj.content.get(
                "requirement_mapping_sets",
                [obj.content.get("requirement_mapping_set", {})],
            )
            mapping_set = rms_list[0] if rms_list else {}
            for key in ("source_framework_urn", "target_framework_urn"):
                urn = mapping_set.get(key)
                if urn:
                    framework_urns.add(urn)

        framework_map = {}
        if framework_urns:
            # Extract only the urn/name pair in the DB so the (potentially large)
            # framework content blob is never loaded into Python.
            rows = StoredLibrary.framework_libraries(framework_urns).values_list(
                "content__framework__urn",
                "content__framework__name",
                "content__frameworks__0__urn",
                "content__frameworks__0__name",
            )
            for urn, name, plural_urn, plural_name in rows:
                urn, name = (urn, name) if urn else (plural_urn, plural_name)
                if urn:
                    framework_map[urn] = name or urn

        optimized_data["framework_map"] = framework_map
        return optimized_data

    @action(detail=False, name="Get provider choices")
    def provider(self, request):
        providers = set(
            StoredLibrary.objects.filter(
                Q(objects_meta__requirement_mapping_sets__isnull=False)
                | Q(objects_meta__requirement_mapping_set__isnull=False),
                provider__isnull=False,
            ).values_list("provider", flat=True)
        )
        return Response({p: p for p in providers})

    @action(detail=False, methods=["get"], url_path="graph-data")
    def graph_data_list(self, request):
        from core.mappings.engine import MappingEngine

        engine = MappingEngine()

        max_depth = get_mapping_max_depth()

        all_paths = engine.get_mapping_graph(max_depth=max_depth)

        all_framework_urns = set()
        for path in all_paths:
            all_framework_urns.update(path)

        framework_details = {}

        framework_libs_qs = StoredLibrary.framework_libraries(all_framework_urns)

        for lib in framework_libs_qs:
            try:
                fw_content = StoredLibrary.framework_of(lib.content) or {}
                urn = fw_content.get("urn")

                if not urn:
                    continue

                display_name = fw_content.get("name", urn)

                display_value = fw_content.get("description", display_name)

                framework_details[urn] = {
                    "name": display_name,
                    "value": display_value,
                    "pk": lib.pk,
                }
            except KeyError, TypeError:
                # Skip this library if content is malformed
                continue

        nodes = []
        urn_to_index = {}  # Map URNs to their index in the `nodes` list

        # Sort for a consistent node order
        sorted_urns = sorted(list(all_framework_urns))

        for i, urn in enumerate(sorted_urns):
            urn_to_index[urn] = i

            details = framework_details.get(urn, {"name": urn, "value": urn})

            nodes.append(
                {
                    "name": details["name"],  # Display name for the node
                    "category": 0
                    if urn in engine.frameworks.keys()
                    else 1,  # All nodes are in the "Frameworks" category
                    "value": details["value"],  # Tooltip content
                    "urn": urn,  # Pass URN as extra data
                    "pk": details.get("pk"),
                    # `symbolSize` will be added below after degrees are calculated
                }
            )

        links = []
        link_set = set()  # Use a set to prevent duplicate links

        node_degrees = [0] * len(nodes)

        for path in all_paths:
            # A path [A, B, C] creates links (A, B) and (B, C)
            for i in range(len(path) - 1):
                source_urn = path[i]
                target_urn = path[i + 1]
                link_tuple = (source_urn, target_urn)

                if link_tuple not in link_set:
                    link_set.add(link_tuple)

                    # Get the integer index for source and target
                    source_index = urn_to_index.get(source_urn)
                    target_index = urn_to_index.get(target_urn)

                    if source_index is not None and target_index is not None:
                        links.append(
                            {
                                "source": source_index,
                                "target": target_index,
                                "value": "maps to",
                            }
                        )

                        node_degrees[source_index] += 1
                        node_degrees[target_index] += 1

        min_size = 10
        max_size = 30

        non_zero_degrees = [d for d in node_degrees if d > 0]

        if not non_zero_degrees:
            min_degree = 0
            max_degree = 0
        else:
            min_degree = min(non_zero_degrees)
            max_degree = max(node_degrees)

        degree_range = max_degree - min_degree
        size_range = max_size - min_size

        for i, node in enumerate(nodes):
            degree = node_degrees[i]

            if degree == 0:
                # Assign min size for nodes with no connections (if any)
                node["symbolSize"] = min_size
            elif degree_range == 0:
                # All nodes have the same degree, assign min_size
                node["symbolSize"] = min_size
            else:
                # Scale the size proportionally
                normalized_degree = (degree - min_degree) / degree_range
                scaled_size = min_size + (normalized_degree * size_range)
                node["symbolSize"] = int(round(scaled_size))

        categories = [{"name": "importedFrameworks"}, {"name": "notImportedFrameworks"}]

        return Response({"nodes": nodes, "links": links, "categories": categories})

    @staticmethod
    def _framework_content(urn, label):
        lib = StoredLibrary.framework_libraries([urn]).first()
        if not lib:
            raise NotFound(f"{label} framework library not found")
        return StoredLibrary.framework_of(lib.content)

    def _mapping_context(self):
        """Resolve the mapping set and both framework contents.

        get_object() keeps the folder-scoped queryset in play.
        """
        obj = self.get_object()

        mapping_set = obj.content.get(
            "requirement_mapping_sets",
            [obj.content.get("requirement_mapping_set", {})],
        )[0]

        source_framework = self._framework_content(
            mapping_set["source_framework_urn"], "Source"
        )
        target_framework = self._framework_content(
            mapping_set["target_framework_urn"], "Target"
        )
        return mapping_set, source_framework, target_framework

    @staticmethod
    def _coverage_meta(
        source_framework,
        target_framework,
        req_mappings,
        source_urns,
        target_urns,
    ):
        linked_source_urns = {
            mapping.get("source_requirement_urn")
            for mapping in req_mappings
            if mapping.get("source_requirement_urn") in source_urns
        }
        linked_target_urns = {
            mapping.get("target_requirement_urn")
            for mapping in req_mappings
            if mapping.get("target_requirement_urn") in target_urns
        }

        return {
            "display_name": f"{source_framework['name']} ➜ {target_framework['name']}",
            "source_framework": source_framework["name"],
            "target_framework": target_framework["name"],
            "source_coverage": round(len(linked_source_urns) / len(source_urns) * 100)
            if source_urns
            else 0,
            "target_coverage": round(len(linked_target_urns) / len(target_urns) * 100)
            if target_urns
            else 0,
            "source_total": len(source_urns),
            "source_linked": len(linked_source_urns),
            "target_total": len(target_urns),
            "target_linked": len(linked_target_urns),
        }

    @action(detail=True, methods=["get"], url_path="graph_data")
    def graph_data(self, request, pk=None):
        mapping_set, source_framework, target_framework = self._mapping_context()

        source_nodes_dict = {
            n.get("urn"): n for n in source_framework["requirement_nodes"]
        }
        target_nodes_dict = {
            n.get("urn"): n for n in target_framework["requirement_nodes"]
        }

        nodes = []
        links = []
        snodes_idx = dict()
        tnodes_idx = dict()
        categories = [
            {
                "name": source_framework["name"],
            },
            {
                "name": target_framework["name"],
            },
        ]
        N = 0
        for req in source_framework["requirement_nodes"]:
            if not req.get("assessable", False):
                continue
            nodes.append(
                {
                    "name": req.get("ref_id"),
                    "category": 0,
                    "value": req.get("name", req.get("description")),
                }
            )
            snodes_idx[req.get("urn")] = N
            N += 1

        for req in target_framework["requirement_nodes"]:
            if not req.get("assessable", False):
                continue
            nodes.append(
                {
                    "name": req.get("ref_id"),
                    "category": 1,
                    "value": req.get("name", req.get("description")),
                }
            )
            tnodes_idx[req.get("urn")] = N
            N += 1
        req_mappings = mapping_set.get("requirement_mappings", [])
        for mapping in req_mappings:
            source_urn = mapping.get("source_requirement_urn")
            target_urn = mapping.get("target_requirement_urn")
            source_node = source_nodes_dict.get(source_urn)
            target_node = target_nodes_dict.get(target_urn)

            if (
                mapping.get("source_requirement_urn") not in snodes_idx
                or mapping.get("target_requirement_urn") not in tnodes_idx
                or not source_node
                or not target_node
            ):
                continue

            links.append(
                {
                    "source": snodes_idx[source_node.get("urn")],
                    "target": tnodes_idx[target_node.get("urn")],
                    "value": mapping.get("relationship"),
                }
            )

        meta = self._coverage_meta(
            source_framework,
            target_framework,
            req_mappings,
            snodes_idx.keys(),
            tnodes_idx.keys(),
        )

        return Response(
            {"nodes": nodes, "links": links, "categories": categories, "meta": meta}
        )

    @action(detail=True, methods=["get"], url_path="table_data")
    def table_data(self, request, pk=None):
        """Flat mapping rows plus both requirement inventories.

        Unmapped requirements ship too: they are the gaps the aggregate views show.
        """
        mapping_set, source_framework, target_framework = self._mapping_context()

        def inventory(framework):
            return {
                req["urn"]: {
                    "urn": req["urn"],
                    "ref_id": req.get("ref_id"),
                    "name": req.get("name"),
                    "description": req.get("description"),
                }
                for req in framework["requirement_nodes"]
                if req.get("assessable", False) and req.get("urn")
            }

        source_requirements = inventory(source_framework)
        target_requirements = inventory(target_framework)

        rows = []
        # Libraries repeat links and carry no mapping id; the index is the only row identity.
        for index, mapping in enumerate(mapping_set.get("requirement_mappings", [])):
            source = source_requirements.get(mapping.get("source_requirement_urn"))
            target = target_requirements.get(mapping.get("target_requirement_urn"))
            if not source or not target:
                continue
            rows.append(
                {
                    "index": index,
                    "source_urn": source["urn"],
                    "source_ref_id": source["ref_id"],
                    "source_name": source["name"],
                    "target_urn": target["urn"],
                    "target_ref_id": target["ref_id"],
                    "target_name": target["name"],
                    "relationship": mapping.get("relationship"),
                    "rationale": mapping.get("rationale"),
                    "strength_of_relationship": mapping.get("strength_of_relationship"),
                    "annotation": mapping.get("annotation"),
                }
            )

        meta = self._coverage_meta(
            source_framework,
            target_framework,
            mapping_set.get("requirement_mappings", []),
            source_requirements.keys(),
            target_requirements.keys(),
        )

        return Response(
            {
                "rows": rows,
                "source_requirements": list(source_requirements.values()),
                "target_requirements": list(target_requirements.values()),
                "meta": meta,
            }
        )


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def get_csrf_token(request):
    """
    API endpoint that returns the CSRF token.
    """
    return Response({"csrfToken": csrf.get_token(request)})


def get_disk_usage():
    try:
        path = Path(settings.BASE_DIR) / "db"
        usage = shutil.disk_usage(path)
        return usage
    except PermissionError:
        logger.error(
            "Permission issue: cannot access the path to retrieve the disk_usage info"
        )
        return None
    except FileNotFoundError:
        logger.error(
            "Path issue: cannot access the path to retrieve the disk_usage info"
        )
        return None


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def healthcheck(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def get_build(request):
    """
    API endpoint that returns the build version of the application.
    """
    BUILD = settings.BUILD
    VERSION = settings.VERSION
    default_db_engine = settings.DATABASES["default"]["ENGINE"]
    if "postgresql" in default_db_engine:
        database_type = "P-FS"
    elif "sqlite" in default_db_engine:
        database_type = "S-FS"
    else:
        database_type = "Unknown"

    disk_info = get_disk_usage()

    if disk_info:
        total, used, free = disk_info
        disk_response = {
            "diskSpace": f"{humanize.naturalsize(total)}",
            "diskUsed": f"{humanize.naturalsize(used)} ({int((used / total) * 100)} %)",
        }
    else:
        disk_response = {
            "diskSpace": "Unable to retrieve disk usage",
        }

    return Response(
        {
            "version": VERSION,
            "build": BUILD,
            "infrastructure": database_type,
            **disk_response,
        }
    )


def export_mp_csv(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="MP.csv"'
    response.write("\ufeff")

    writer = csv.writer(response, delimiter=";")
    columns = [
        "measure_id",
        "measure_name",
        "measure_desc",
        "category",
        "csf_function",
        "reference_control",
        "eta",
        "priority",
        "effort",
        "control_impact",
        "annual_cost",
        "link",
        "status",
    ]
    writer.writerow(columns)
    object_ids_view = RoleAssignment.get_viewable_object_ids(
        request.user, AppliedControl
    )

    for mtg in AppliedControl.objects.filter(id__in=object_ids_view):
        row = [
            mtg.id,
            mtg.name,
            mtg.description,
            mtg.category,
            mtg.csf_function,
            mtg.reference_control,
            mtg.eta,
            mtg.priority,
            mtg.effort,
            mtg.control_impact,
            mtg.annual_cost,
            mtg.link,
            mtg.status,
        ]
        writer.writerow(escape_csv_row(row))

    return response


class SecurityExceptionViewSet(ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows security exceptions to be viewed or edited.
    """

    model = SecurityException
    usage_relations = (
        ("core.Evidence", "security_exceptions"),
        ("core.AppliedControl", "security_exceptions"),
        ("core.Asset", "security_exceptions"),
        ("core.Vulnerability", "security_exceptions"),
        ("core.RiskScenario", "security_exceptions"),
    )
    filterset_fields = {
        "name": ["exact"],
        "requirement_assessments": ["exact"],
        "risk_scenarios": ["exact"],
        "vulnerabilities": ["exact"],
        "evidences": ["exact"],
        "owners": ["exact"],
        "approver": ["exact"],
        "folder": ["exact"],
        "severity": ["exact"],
        "status": ["exact"],
        "expiration_date": ["exact"],
        "created_at": ["gte", "lt"],
        "updated_at": ["gte", "lt"],
    }
    search_fields = ["name", "description", "ref_id"]
    filter_backends = [
        CustomFieldSearchFilter if b is LabelSearchFilter else b
        for b in BaseModelViewSet.filter_backends
    ] + [CustomFieldFilterBackend]

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "severity": {"source": "get_severity_display", "label": "severity"},
            "status": {"source": "get_status_display", "label": "status"},
            "expiration_date": {
                "source": "expiration_date",
                "label": "expiration_date",
            },
            "owners": {
                "source": "owners",
                "label": "owners",
                "format": lambda qs: ",".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "approver": {
                "source": "approver.email",
                "label": "approver",
                "escape": True,
            },
            "folder": {
                "source": "folder.name",
                "label": "folder",
                "escape": True,
            },
        },
        "filename": "security_exceptions_export",
        "select_related": ["folder", "approver"],
        "prefetch_related": ["owners"],
    }

    @action(detail=False, name="Get severity choices")
    def severity(self, request):
        return Response(dict(Severity.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(SecurityException.Status.choices))

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder")
            .prefetch_related(
                "assets",
                "applied_controls",
                "vulnerabilities",
                "risk_scenarios",
                "requirement_assessments",
                "evidences",
                "owners",
                "custom_field_values__definition",
            )
        )

    @action(detail=False, name="Get security exception Sankey data")
    def sankey_data(self, request):
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, SecurityException
        )

        queryset = SecurityException.objects.filter(id__in=viewable_objects)

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        # Get severity and status combinations
        from django.db.models import Count

        combinations = (
            queryset.values("severity", "status")
            .annotate(count=Count("id"))
            .filter(count__gt=0, status__isnull=False)
            .exclude(status="")
        )

        # Build Sankey data structure
        nodes = []
        links = []
        node_names = set()

        # Create maps for severity and status labels
        severity_choice_map = {choice[0]: choice[1] for choice in Severity.choices}
        status_choice_map = {
            choice[0]: choice[1] for choice in SecurityException.Status.choices
        }

        # Create severity and status nodes only for data that exists
        severity_map = {}
        status_map = {}

        for combo in combinations:
            # Create severity node if not already created
            if combo["severity"] not in severity_map:
                severity_label = f"Severity: {severity_choice_map.get(combo['severity'], 'Unknown').title()}"
                severity_map[combo["severity"]] = severity_label
                node_names.add(severity_label)

            # Create status node if not already created
            if combo["status"] not in status_map:
                status_label = f"Status: {status_choice_map.get(combo['status'], 'Unknown').title()}"
                status_map[combo["status"]] = status_label
                node_names.add(status_label)

        # Convert node names to indexed list
        nodes = [{"name": name} for name in sorted(node_names)]
        node_index = {name: i for i, name in enumerate(sorted(node_names))}

        # Create links
        for combo in combinations:
            severity_name = severity_map[combo["severity"]]
            status_name = status_map[combo["status"]]

            links.append(
                {
                    "source": node_index[severity_name],
                    "target": node_index[status_name],
                    "value": combo["count"],
                }
            )

        return Response({"results": {"nodes": nodes, "links": links}})


class FindingsAssessmentViewSet(GroupByMixin, BaseModelViewSet):
    model = FindingsAssessment
    group_by_fields = {
        "folder": "folder",
        "perimeter": "perimeter",
        "category": "category",
        "status": "status",
        "authors": "authors",
        "is_locked": "is_locked",
    }
    filterset_fields = [
        "name",
        "ref_id",
        "category",
        "perimeter",
        "folder",
        "authors",
        "status",
        "evidences",
        "compliance_assessment",
        "filtering_labels",
        "reported_at",
    ]
    search_fields = ["name", "description", "ref_id"]
    ordering_remap = {"authors": "authors_label"}
    ordering_nulls_last = ("authors_label",)

    def get_queryset(self):
        dealt_with_statuses = [
            Finding.Status.MITIGATED,
            Finding.Status.RESOLVED,
            Finding.Status.DISMISSED,
            Finding.Status.CLOSED,
        ]
        queryset = (
            super()
            .get_queryset()
            .select_related("folder", "perimeter")
            .prefetch_related(
                "evidences",
                actor_prefetch("authors"),
                "filtering_labels__folder",
            )
            .annotate(
                _total_findings=Count("findings"),
                _dealt_findings=Count(
                    "findings",
                    filter=Q(findings__status__in=dealt_with_statuses),
                    distinct=True,
                ),
                treatment_progress=Case(
                    When(_total_findings=0, then=Value(0)),
                    default=100 * F("_dealt_findings") / F("_total_findings"),
                    output_field=IntegerField(),
                ),
            )
        )
        return annotate_actor_ordering(queryset, self)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(FindingsAssessment.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get category choices")
    def category(self, request):
        return Response(dict(FindingsAssessment.Category.choices))

    @action(detail=True, name="Get Follow up metrics")
    def metrics(self, request, pk=None):
        assessment = self.get_object()
        raw_metrics = assessment.get_findings_metrics()

        def format_severity_data(metrics):
            severity_colors = {
                "info": "#3B82F6",
                "low": "#59BBB2",
                "medium": "#F5C481",
                "high": "#E6686D",
                "critical": "#C71E1D",
                "undefined": "#CCCCCC",
            }

            severity_chart_data = []
            for severity, count in metrics["severity_distribution"].items():
                severity_chart_data.append(
                    {
                        "name": severity.capitalize(),
                        "value": count,
                        "color": severity_colors.get(severity, "#CCCCCC"),
                    }
                )

            return severity_chart_data

        def format_status_data(metrics):
            status_mapping = {
                "identified": {"localName": "identified", "color": "#DDCC77"},
                "confirmed": {"localName": "confirmed", "color": "#CC6677"},
                "assigned": {"localName": "assigned", "color": "#88CCEE"},
                "in_progress": {"localName": "inProgress", "color": "#44AA99"},
                "mitigated": {"localName": "mitigated", "color": "#117733"},
                "resolved": {"localName": "resolved", "color": "#AA4499"},
                "closed": {"localName": "closed", "color": "#882255"},
                "dismissed": {"localName": "dismissed", "color": "#999933"},
                "deprecated": {"localName": "deprecated", "color": "#332288"},
                "--": {"localName": "undefined", "color": "#CCCCCC"},
            }

            status_values = []

            for status, count in metrics["status_distribution"].items():
                mapping_info = status_mapping.get(
                    status, {"localName": status, "color": "#CCCCCC"}
                )
                status_values.append(
                    {
                        "value": count,
                        "localName": mapping_info["localName"],
                        "itemStyle": {"color": mapping_info["color"]},
                    }
                )

            return {"values": status_values}

        formatted_metrics = {
            "raw_metrics": raw_metrics,
            "severity_chart_data": format_severity_data(raw_metrics),
            "status_chart_data": format_status_data(raw_metrics),
        }

        return Response(formatted_metrics)

    @action(detail=True, methods=["get"], name="Findings Assessment as Excel")
    def xlsx(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", FindingsAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        findings_assessment = FindingsAssessment.objects.get(id=pk)
        findings = (
            Finding.objects.filter(findings_assessment=pk)
            .select_related("folder", "asset")
            .prefetch_related(
                "applied_controls",
                "evidences",
                "threats",
                "vulnerabilities",
                "filtering_labels",
            )
            .order_by("ref_id")
        )

        # Prepare data for Excel export
        tz = get_report_timezone()
        entries = []
        viewable = ViewableFilter(request.user)
        for finding in viewable(findings):
            entry = {
                "ref_id": finding.ref_id,
                "name": finding.name,
                "description": finding.description,
                "status": finding.status,
                "threats": ",".join(
                    [
                        threat.get_name_translated or threat.ref_id or ""
                        for threat in viewable(finding.threats.all())
                    ]
                ),
                "asset": finding.asset.name
                if finding.asset and viewable.allows(finding.asset)
                else "",
                "severity": finding.get_severity_display(),
                "priority": str(finding.get_priority_display())
                if finding.priority
                else "",
                "folder": finding.folder.name if finding.folder else "",
                "filtering_labels": "|".join(
                    [
                        escape_excel_formula(label.label)
                        for label in viewable(finding.filtering_labels.all())
                    ]
                ),
                "applied_controls": "\n".join(
                    [
                        f"{ac.name} [{ac.get_status_display().lower()}]"
                        for ac in viewable(finding.applied_controls.all())
                    ]
                ),
                "evidences": "\n".join(
                    [ev.name for ev in viewable(finding.evidences.all())]
                ),
                "vulnerabilities": "|".join(
                    [
                        escape_excel_formula(v.name)
                        for v in viewable(finding.vulnerabilities.all())
                    ]
                ),
                "observation": escape_excel_formula(finding.observation),
                "recommendation": escape_excel_formula(finding.recommendation),
                "created_at": format_report_timestamp(finding.created_at, tz, ""),
                "eta": finding.eta.strftime("%Y-%m-%d") if finding.eta else "",
                "due_date": finding.due_date.strftime("%Y-%m-%d")
                if finding.due_date
                else "",
            }
            entries.append(
                {
                    k: escape_excel_formula(sanitize_xlsx_value(v))
                    if isinstance(v, str) and k != "status"
                    else v
                    for k, v in entry.items()
                }
            )

        df = pd.DataFrame(entries)
        buffer = io.BytesIO()

        # Create ExcelWriter with openpyxl engine
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Findings")

            # Get the worksheet
            worksheet = writer.sheets["Findings"]

            # Apply text wrapping to columns with line breaks
            wrap_columns = [
                "name",
                "description",
                "applied_controls",
                "evidences",
                "observation",
                "recommendation",
            ]
            wrap_indices = [
                df.columns.get_loc(col) + 1 for col in wrap_columns if col in df.columns
            ]

            for col_idx in wrap_indices:
                for row_idx in range(2, len(df) + 2):
                    cell = worksheet.cell(row=row_idx, column=col_idx)
                    cell.alignment = Alignment(wrap_text=True)

            # Adjust column widths
            for idx, col in enumerate(df.columns):
                column_width = 40 if col in wrap_columns else 20
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=idx + 1).column_letter
                ].width = column_width

        buffer.seek(0)
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="{findings_assessment.name}_findings.xlsx"'
        )
        return response

    @action(detail=True, methods=["get"], name="Findings Assessment as Markdown")
    def md(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", FindingsAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        findings_assessment = (
            FindingsAssessment.objects.select_related("folder")
            .prefetch_related(actor_prefetch("authors"), actor_prefetch("reviewers"))
            .get(id=pk)
        )
        findings = (
            Finding.objects.filter(findings_assessment_id=pk)
            .select_related("folder", "asset")
            .prefetch_related(
                "applied_controls",
                "evidences",
                "threats",
                actor_prefetch("owner"),
                "filtering_labels",
            )
            .order_by("ref_id")
        )
        viewable = ViewableFilter(request.user)
        findings = viewable(findings)

        # Calculate closed and open findings counts
        closed_statuses = [
            Finding.Status.DISMISSED,
            Finding.Status.MITIGATED,
            Finding.Status.RESOLVED,
            Finding.Status.CLOSED,
            Finding.Status.DEPRECATED,
        ]
        open_statuses = [
            Finding.Status.UNDEFINED,
            Finding.Status.IDENTIFIED,
            Finding.Status.CONFIRMED,
            Finding.Status.ASSIGNED,
            Finding.Status.IN_PROGRESS,
        ]

        closed_findings_count = sum(f.status in closed_statuses for f in findings)
        open_findings_count = sum(f.status in open_statuses for f in findings)

        tz = get_report_timezone()

        # Generate Markdown content
        md_content = f"# {findings_assessment.name}\n\n"

        # Assessment metadata
        md_content += f"- **Time Zone**: {tz} - each time shows its UTC offset\n\n"
        md_content += "## Assessment Information\n\n"
        md_content += f"- **Name**: {findings_assessment.name}\n"
        md_content += f"- **Reference ID**: {findings_assessment.ref_id or 'N/A'}\n"
        md_content += f"- **Description**: {findings_assessment.description or 'N/A'}\n"
        md_content += f"- **Category**: {findings_assessment.get_category_display()}\n"
        md_content += f"- **Status**: {findings_assessment.get_status_display()}\n"
        md_content += f"- **Folder**: {findings_assessment.folder.name if findings_assessment.folder else 'N/A'}\n"
        if findings_assessment.authors.exists():
            md_content += f"- **Authors**: {', '.join([str(actor) for actor in findings_assessment.authors.all()])}\n"
        if findings_assessment.reviewers.exists():
            md_content += f"- **Reviewers**: {', '.join([str(actor) for actor in findings_assessment.reviewers.all()])}\n"
        md_content += f"- **Created**: {format_report_timestamp(findings_assessment.created_at, tz, 'N/A')}\n\n"

        # Metrics summary
        severity_counts = Counter(f.severity for f in findings)
        status_counts = Counter(f.status for f in findings)
        md_content += "## Summary\n\n"
        md_content += "| Metric | Count |\n"
        md_content += "|--------|-------|\n"
        md_content += f"| Total Findings | {len(findings)} |\n"
        md_content += f"| Closed Findings | {closed_findings_count} |\n"
        md_content += f"| Open Findings | {open_findings_count} |\n\n"

        # Severity distribution
        if findings:
            md_content += "### Severity Distribution\n\n"
            md_content += "| Severity | Count |\n"
            md_content += "|----------|-------|\n"
            for severity, label in Severity.choices:
                count = severity_counts[severity]
                if count > 0:
                    md_content += f"| {label.capitalize()} | {count} |\n"
            md_content += "\n"

        # Status distribution
        if findings:
            md_content += "### Status Distribution\n\n"
            md_content += "| Status | Count |\n"
            md_content += "|--------|-------|\n"
            for status, status_display in Finding.Status.choices:
                count = status_counts[status]
                if count > 0:
                    md_content += f"| {status_display} | {count} |\n"
            md_content += "\n"

        # Findings details
        md_content += "## Findings\n\n"
        for finding in findings:
            md_content += f"### {finding.ref_id or 'N/A'} - {finding.name}\n\n"
            md_content += f"- **Status**: {finding.get_status_display()}\n"
            threats = viewable(finding.threats.all())
            if threats:
                threat_names = [
                    threat.get_name_translated or threat.ref_id or ""
                    for threat in threats
                ]
                md_content += f"- **Threats**: {', '.join(threat_names)}\n"
            if finding.asset and viewable.allows(finding.asset):
                md_content += f"- **Asset**: {finding.asset.name}\n"
            md_content += f"- **Severity**: {finding.get_severity_display()}\n"
            md_content += f"- **Priority**: {finding.get_priority_display() if finding.priority else 'N/A'}\n"
            md_content += f"- **Description**: {finding.description or 'N/A'}\n"
            md_content += f"- **Observation**: {finding.observation or 'N/A'}\n"
            md_content += f"- **Recommendation**: {finding.recommendation or 'N/A'}\n"
            applied_controls = viewable(finding.applied_controls.all())
            if applied_controls:
                md_content += "- **Applied Controls**:\n"
                for ac in applied_controls:
                    md_content += f"  - {ac.name} [{ac.get_status_display().lower()}]\n"
            evidences = viewable(finding.evidences.all())
            if evidences:
                md_content += (
                    f"- **Evidences**: {', '.join([ev.name for ev in evidences])}\n"
                )
            if finding.eta:
                md_content += f"- **ETA**: {finding.eta.strftime('%Y-%m-%d')}\n"
            if finding.due_date:
                md_content += (
                    f"- **Due Date**: {finding.due_date.strftime('%Y-%m-%d')}\n"
                )
            md_content += "\n"

        response = HttpResponse(md_content, content_type="text/markdown")
        safe_name = slugify(findings_assessment.name) or "findings_assessment"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_findings.md"'
        )
        return response

    def _findings_report_payload(self, request, pk, lang):
        """What the PDF report and the PowerPoint deck are both built from."""
        findings_assessment = (
            FindingsAssessment.objects.select_related("folder")
            .prefetch_related(actor_prefetch("authors"), actor_prefetch("reviewers"))
            .get(id=pk)
        )
        findings = (
            Finding.objects.filter(findings_assessment_id=pk)
            .select_related("folder")
            .prefetch_related("applied_controls", "evidences", actor_prefetch("owner"))
            .order_by("ref_id")
        )
        return findings_assessment, findings_assessment_context(
            findings_assessment,
            findings,
            lang,
            tz=get_report_timezone(),
            readable=ViewableFilter(request.user).allows,
        )

    @action(detail=True, methods=["get"], name="Findings Assessment as PDF")
    def pdf(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", FindingsAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        lang = request.user.preferences.get("lang") or "en"
        findings_assessment, payload = self._findings_report_payload(request, pk, lang)
        response = HttpResponse(
            render_pdf(localized_template("findings_report", lang), payload),
            content_type="application/pdf",
        )
        safe_name = slugify(findings_assessment.name) or "findings_assessment"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_findings.pdf"'
        )
        return response

    @action(detail=True, methods=["get"], name="Findings Assessment as PowerPoint")
    def pptx(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", FindingsAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        lang = deck_language(request.user.preferences.get("lang"))
        with translation.override(lang):
            findings_assessment, payload = self._findings_report_payload(
                request, pk, lang
            )
        return deck_response(
            request,
            "findings",
            lang,
            findings_deck_context(payload, lang),
            findings_assessment,
        )

    @action(detail=False, methods=["get"], name="Get sunburst data")
    def sunburst_data(self, request):
        """
        Returns FindingsAssessment data structured for sunburst visualization:
        Categories (pentest, audit, self-identified) -> Status
        """
        folder_id = request.query_params.get("folder", None)

        # Get viewable findings assessments
        scoped_folder = (
            Folder.objects.get(id=folder_id) if folder_id else Folder.get_root_folder()
        )
        object_ids = RoleAssignment.get_viewable_object_ids(
            request.user, FindingsAssessment, scoped_folder
        )

        findings_assessments = FindingsAssessment.objects.filter(id__in=object_ids)

        # Color mapping for statuses
        status_colors = {
            "planned": "#BFDBFE",
            "in_progress": "#5470c6",
            "in_review": "#BBF7D0",
            "done": "#46D39A",
            "deprecated": "#E55759",
        }

        # Build hierarchical structure: category -> status
        category_data = {}

        for fa in findings_assessments:
            category = fa.category if fa.category else "--"
            status = fa.status if fa.status else "planned"

            if category not in category_data:
                category_data[category] = {}

            if status not in category_data[category]:
                category_data[category][status] = 0

            category_data[category][status] += 1

        # Convert to sunburst format
        sunburst_data = []
        for category, statuses in category_data.items():
            children = []
            for status, count in statuses.items():
                if count > 0:
                    children.append(
                        {
                            "name": status,
                            "value": count,
                            "itemStyle": {"color": status_colors.get(status, "#CCC")},
                        }
                    )

            if children:
                sunburst_data.append({"name": category, "children": children})

        return Response(sunburst_data)


class FindingFilterSet(GenericFilterSet):
    # "--" selects the findings with no binder, alongside any picked binders.
    findings_assessment = NullableModelChoiceFilter(
        queryset=FindingsAssessment.objects.all()
    )
    # Same convention: the requirement assessment picker asks for the unbound
    # findings alongside its own.
    requirement_assessment = NullableModelChoiceFilter(
        queryset=RequirementAssessment.objects.all()
    )
    inactive_assessment = inactive_assessment_filter("findings_assessment")

    class Meta:
        model = Finding
        fields = {
            "name": ["exact"],
            "owner": ["exact"],
            "folder": ["exact"],
            "status": ["exact"],
            "severity": ["exact"],
            "priority": ["exact"],
            "asset": ["exact"],
            "requirement_node": ["exact"],
            "filtering_labels": ["exact"],
            "applied_controls": ["exact"],
            "evidences": ["exact"],
            "vulnerabilities": ["exact"],
            "task_templates": ["exact"],
            "due_date": ["exact"],
            "created_at": ["gte", "lt"],
            "updated_at": ["gte", "lt"],
            "eta": ["exact"],
        }


class FindingViewSet(GroupByMixin, ExportMixin, BaseModelViewSet):
    model = Finding
    group_by_fields = {
        "findings_assessment": "findings_assessment",
        "folder": "folder",
        "severity": "severity",
        "status": "status",
        "priority": "priority",
        "owner": "owner",
    }
    usage_relations = (
        ("core.Vulnerability", "findings"),
        ("core.AppliedControl", "findings"),
        ("core.Evidence", "findings"),
        ("core.ReferenceControl", "findings"),
        ("core.TaskTemplate", "findings"),
    )
    filterset_class = FindingFilterSet
    ordering = ["ref_id"]
    search_fields = [
        "ref_id",
        "name",
        "description",
        "observation",
        "recommendation",
    ]

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "findings_assessment": {
                "source": "findings_assessment.name",
                "label": "findings_assessment",
                "escape": True,
            },
            "status": {"source": "get_status_display", "label": "status"},
            "severity": {"source": "get_severity_display", "label": "severity"},
            "priority": {"source": "get_priority_display", "label": "priority"},
            "requirement": {
                "source": "requirement_node.display_short",
                "label": "requirement",
                "escape": True,
            },
            "asset": {"source": "asset.name", "label": "asset", "escape": True},
            "owner": {
                "source": "owner",
                "label": "owner",
                "format": lambda qs: ",".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "applied_controls": {
                "source": "applied_controls",
                "label": "applied_controls",
                "format": lambda qs: ",".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "observation": {
                "source": "observation",
                "label": "observation",
                "escape": True,
            },
            "recommendation": {
                "source": "recommendation",
                "label": "recommendation",
                "escape": True,
            },
            "eta": {"source": "eta", "label": "eta"},
            "due_date": {"source": "due_date", "label": "due_date"},
            "folder": {"source": "folder.name", "label": "folder", "escape": True},
        },
        "filename": "findings_export",
        "wrap_columns": ["name", "description", "observation", "recommendation"],
        "select_related": [
            "folder",
            "findings_assessment",
            "requirement_node",
            "asset",
        ],
        "prefetch_related": ["owner", "applied_controls"],
    }

    def get_queryset(self) -> models.query.QuerySet:
        return (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "findings_assessment",
                "findings_assessment__perimeter",
                "findings_assessment__perimeter__folder",
                "requirement_node",
                "asset",
            )
            .prefetch_related(
                "filtering_labels",
                "applied_controls",
                "task_templates",
                "evidences",
                actor_prefetch("owner"),
                "threats",
                "vulnerabilities",
                "reference_controls",
            )
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Finding.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get severity choices")
    def severity(self, request):
        return Response(dict(Severity.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get priority choices")
    def priority(self, request):
        return Response(dict(Finding.PRIORITY))

    @action(detail=False, name="Get all findings owners")
    def owner(self, request):
        return Response(self._viewable_actors(findings__isnull=False))

    @action(detail=False, name="Get findings sankey data")
    def sankey_data(self, request):
        """
        Returns findings data structured for Sankey diagram:
        Category -> Severity -> Status
        """
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(request.user, Finding)

        queryset = Finding.objects.filter(id__in=viewable_objects).select_related(
            "findings_assessment"
        )

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        # Build Sankey data structure

        # Get category -> severity -> status combinations
        nodes = []
        links = []
        node_names = set()

        # Create maps for choices
        category_choice_map = {
            choice[0]: choice[1] for choice in FindingsAssessment.Category.choices
        }
        severity_choice_map = {choice[0]: choice[1] for choice in Severity.choices}
        status_choice_map = {choice[0]: choice[1] for choice in Finding.Status.choices}

        # Track category -> severity links
        category_severity_counts = {}
        # Track severity -> status links
        severity_status_counts = {}

        for finding in queryset:
            # Get category from parent findings assessment
            category_value = (
                finding.findings_assessment.category
                if finding.findings_assessment
                else "--"
            )
            category_label = f"Category: {category_choice_map.get(category_value, 'Unknown').title()}"

            # Get severity
            severity_value = finding.severity if finding.severity else "--"
            severity_label = f"Severity: {severity_choice_map.get(severity_value, 'Unknown').title()}"

            # Get status
            status_value = finding.status if finding.status else "--"
            status_label = (
                f"Status: {status_choice_map.get(status_value, 'Unknown').title()}"
            )

            # Add to node sets
            node_names.add(category_label)
            node_names.add(severity_label)
            node_names.add(status_label)

            # Track links
            cat_sev_key = f"{category_label}||{severity_label}"
            category_severity_counts[cat_sev_key] = (
                category_severity_counts.get(cat_sev_key, 0) + 1
            )

            sev_stat_key = f"{severity_label}||{status_label}"
            severity_status_counts[sev_stat_key] = (
                severity_status_counts.get(sev_stat_key, 0) + 1
            )

        # Convert node names to indexed list
        nodes = [{"name": name} for name in sorted(node_names)]
        node_index = {name: i for i, name in enumerate(sorted(node_names))}

        # Create links for category -> severity
        for key, value in category_severity_counts.items():
            category, severity = key.split("||")
            links.append(
                {
                    "source": node_index[category],
                    "target": node_index[severity],
                    "value": value,
                }
            )

        # Create links for severity -> status
        for key, value in severity_status_counts.items():
            severity, status = key.split("||")
            links.append(
                {
                    "source": node_index[severity],
                    "target": node_index[status],
                    "value": value,
                }
            )

        return Response({"results": {"nodes": nodes, "links": links}})


class IncidentFilterSet(GenericFilterSet):
    nis2_overdue = df.BooleanFilter(method="filter_nis2_overdue", label="NIS2 overdue")

    def filter_nis2_overdue(self, queryset, name, value):
        late = nis2_overdue_incidents(queryset)
        return late if value else queryset.exclude(pk__in=late.values("pk"))

    class Meta(GenericFilterSet.Meta):
        model = Incident
        fields = {
            "folder": ["exact"],
            "status": ["exact"],
            "severity": ["exact"],
            "qualifications": ["exact"],
            "detection": ["exact"],
            "owners": ["exact"],
            "entities": ["exact"],
            "assets": ["exact"],
            "vulnerabilities": ["exact"],
            "applied_controls": ["exact"],
            "task_templates": ["exact"],
            "risk_scenarios": ["exact"],
            "filtering_labels": ["exact"],
            "created_at": ["gte", "lt"],
            "updated_at": ["gte", "lt"],
            "reported_at": ["exact"],
            "nis2_significant": ["exact"],
        }


class IncidentViewSet(ExportMixin, BaseModelViewSet):
    model = Incident
    usage_relations = (
        ("core.TimelineEntry", "incident"),
        ("privacy.DataBreach", "incident"),
        ("core.AppliedControl", "incidents"),
        ("core.TaskTemplate", "incidents"),
        ("core.RiskScenario", "incidents"),
        ("core.Vulnerability", "incidents"),
    )
    search_fields = ["name", "description", "ref_id"]
    filterset_class = IncidentFilterSet

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder")
            .prefetch_related(
                "threats",
                actor_prefetch("owners"),
                "assets",
                "vulnerabilities",
                "qualifications",
                "entities",
                "applied_controls",
                "task_templates",
                "risk_scenarios",
            )
        )

    export_config = {
        "fields": {
            "internal_id": {"source": "id", "label": "internal_id"},
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "status": {"source": "get_status_display", "label": "status"},
            "severity": {"source": "get_severity_display", "label": "severity"},
            "detection": {"source": "get_detection_display", "label": "detection"},
            "reported_at": {
                "source": "reported_at",
                "label": "reported_at",
                "format": lambda dt: (
                    dt.replace(tzinfo=None)
                    if dt and hasattr(dt, "tzinfo") and dt.tzinfo
                    else dt
                ),
            },
            "owners": {
                "source": "owners",
                "label": "owners",
                "format": lambda qs: ",".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "folder": {"source": "folder.name", "label": "folder", "escape": True},
            "qualifications": {
                "source": "qualifications",
                "label": "qualifications",
                "format": lambda qs: ",".join(
                    escape_excel_formula(q.name) for q in qs.all()
                ),
            },
            "threats": {
                "source": "threats",
                "label": "threats",
                "format": lambda qs: ",".join(
                    escape_excel_formula(t.name) for t in qs.all()
                ),
            },
            "assets": {
                "source": "assets",
                "label": "assets",
                "format": lambda qs: ",".join(
                    escape_excel_formula(a.name) for a in qs.all()
                ),
            },
            "entities": {
                "source": "entities",
                "label": "entities",
                "format": lambda qs: ",".join(
                    escape_excel_formula(e.name) for e in qs.all()
                ),
            },
            "link": {"source": "link", "label": "link", "escape": True},
            "occurred_at": {
                "source": "occurred_at",
                "label": "occurred_at",
                "format": lambda dt: (
                    dt.replace(tzinfo=None)
                    if dt and hasattr(dt, "tzinfo") and dt.tzinfo
                    else dt
                ),
            },
            "resolved_at": {
                "source": "resolved_at",
                "label": "resolved_at",
                "format": lambda dt: (
                    dt.replace(tzinfo=None)
                    if dt and hasattr(dt, "tzinfo") and dt.tzinfo
                    else dt
                ),
            },
            "resolution": {
                "source": "resolution",
                "label": "resolution",
                "escape": True,
            },
            "is_bcp_activated": {
                "source": "is_bcp_activated",
                "label": "is_bcp_activated",
            },
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(
                    escape_excel_formula(o.label) for o in qs.all()
                ),
            },
        },
        "filename": "incidents_export",
        "select_related": ["folder"],
        "prefetch_related": [
            "owners",
            "qualifications",
            "threats",
            "assets",
            "entities",
        ],
    }

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Incident.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get severity choices")
    def severity(self, request):
        return Response(dict(Incident.Severity.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get detection channel choices")
    def detection(self, request):
        return Response(dict(Incident.Detection.choices))

    @action(detail=False, name="Get malicious intent choices")
    def nis2_malicious_intent(self, request):
        return Response(dict(Incident.Answer.choices))

    @action(detail=False, name="Get cross-border impact choices")
    def nis2_cross_border_impact(self, request):
        return Response(dict(Incident.Answer.choices))

    def perform_update(self, serializer):
        # snapshot before save() mutates the instance; no get_object(): batch-action has no pk kwarg
        old = serializer.instance
        previous_status, previous_status_display = old.status, old.get_status_display()
        previous_severity, previous_severity_display = (
            old.severity,
            old.get_severity_display(),
        )

        instance = serializer.save()

        if previous_status != instance.status and previous_status is not None:
            TimelineEntry.objects.create(
                incident=instance,
                entry=f"{previous_status_display}->{instance.get_status_display()}",
                entry_type=TimelineEntry.EntryType.STATUS_CHANGED,
                author=self.request.user.actor,
                timestamp=now(),
            )

        if previous_severity != instance.severity and previous_severity is not None:
            TimelineEntry.objects.create(
                incident=instance,
                entry=f"{previous_severity_display}->{instance.get_severity_display()}",
                entry_type=TimelineEntry.EntryType.SEVERITY_CHANGED,
                author=self.request.user.actor,
                timestamp=now(),
            )

        return super().perform_update(serializer)

    @action(detail=True, methods=["get"], name="Incident as PDF")
    def pdf(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Incident, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        incident = (
            Incident.objects.select_related("folder")
            .prefetch_related(
                actor_prefetch("owners"),
                "entities",
                "assets",
                "threats",
                "qualifications",
            )
            .get(id=pk)
        )

        timeline_entries = (
            TimelineEntry.objects.filter(incident_id=pk)
            .select_related("author")
            .prefetch_related("evidences")
            .order_by("timestamp")
        )

        lang = request.user.preferences.get("lang") or "en"
        payload = incident_context(
            incident,
            timeline_entries,
            lang,
            tz=get_report_timezone(),
            readable=ViewableFilter(request.user).allows,
        )
        response = HttpResponse(
            render_pdf(localized_template("incident_report", lang), payload),
            content_type="application/pdf",
        )
        safe_name = slugify(incident.name) or "incident"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_report.pdf"'
        )
        return response

    @action(detail=True, methods=["get"], name="NIS2 notification worksheet")
    def nis2_notification(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Incident, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        incident = (
            Incident.objects.select_related("folder")
            .prefetch_related(
                actor_prefetch("owners"),
                "entities",
                "assets",
                "threats",
                "qualifications",
                "applied_controls",
            )
            .get(id=pk)
        )
        breaches = [
            b
            for b in incident.data_breaches.all()
            if RoleAssignment.is_object_readable(request.user, DataBreach, b.id)
        ]
        lang = request.user.preferences.get("lang") or "en"
        payload = nis2_notification_context(
            incident,
            breaches,
            lang,
            tz=get_report_timezone(),
            readable=ViewableFilter(request.user).allows,
        )
        response = HttpResponse(
            render_pdf("nis2_notification.typ", payload),
            content_type="application/pdf",
        )
        safe_name = slugify(incident.name) or "incident"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_nis2_notification.pdf"'
        )
        return response

    @action(detail=True, methods=["get"], name="Incident as Markdown")
    def md(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Incident, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        incident = (
            Incident.objects.select_related("folder")
            .prefetch_related("owners", "entities", "assets", "threats")
            .get(id=pk)
        )

        timeline_entries = (
            TimelineEntry.objects.filter(incident_id=pk)
            .select_related("author")
            .prefetch_related("evidences")
            .order_by("timestamp")
        )

        viewable = ViewableFilter(request.user)
        owners = viewable(incident.owners.all())
        entities = viewable(incident.entities.all())
        assets = viewable(incident.assets.all())
        threats = viewable(incident.threats.all())
        timeline_entries = viewable(timeline_entries)

        tz = get_report_timezone()

        # Generate Markdown content
        md_content = f"# {incident.name}\n\n"

        # Incident metadata
        md_content += f"- **Time Zone**: {tz} - each time shows its UTC offset\n\n"
        md_content += "## Incident Information\n\n"
        md_content += f"- **Name**: {incident.name}\n"
        md_content += f"- **Reference ID**: {incident.ref_id or 'N/A'}\n"
        md_content += f"- **Description**: {incident.description or 'N/A'}\n"
        md_content += f"- **Status**: {incident.get_status_display()}\n"
        md_content += f"- **Severity**: {incident.get_severity_display()}\n"
        md_content += f"- **Detection**: {incident.get_detection_display() or 'N/A'}\n"
        md_content += (
            f"- **Domain**: {incident.folder.name if incident.folder else 'N/A'}\n"
        )

        if owners:
            md_content += (
                f"- **Owners**: {', '.join([str(actor) for actor in owners])}\n"
            )

        if entities:
            md_content += f"- **Related Entities**: {', '.join([entity.name for entity in entities])}\n"

        md_content += f"- **Reported At**: {format_report_timestamp(incident.reported_at, tz, 'N/A')}\n"
        md_content += f"- **Occurred At**: {format_report_timestamp(incident.occurred_at, tz, 'N/A')}\n"
        md_content += f"- **Resolved At**: {format_report_timestamp(incident.resolved_at, tz, 'N/A')}\n"
        if incident.is_bcp_activated is not None:
            md_content += (
                f"- **BCP Activated**: {'Yes' if incident.is_bcp_activated else 'No'}\n"
            )
        md_content += f"- **Created**: {format_report_timestamp(incident.created_at, tz, 'N/A')}\n"
        md_content += f"- **Last Updated**: {format_report_timestamp(incident.updated_at, tz, 'N/A')}\n"
        if incident.resolution:
            md_content += f"\n### Resolution\n\n{incident.resolution}\n"
        md_content += "\n"

        # Affected Assets
        if assets:
            md_content += "## Affected Assets\n\n"
            md_content += "| Name | Type |\n"
            md_content += "|------|------|\n"
            for asset in assets:
                md_content += f"| {asset.name} | {asset.get_type_display()} |\n"
            md_content += "\n"

        # Related Threats
        if threats:
            md_content += "## Related Threats\n\n"
            md_content += "| Name | Reference ID |\n"
            md_content += "|------|------|\n"
            for threat in threats:
                md_content += f"| {threat.name} | {threat.ref_id or 'N/A'} |\n"
            md_content += "\n"

        # Timeline
        if timeline_entries:
            md_content += "## Timeline\n\n"
            md_content += "*Events are listed in chronological order*\n\n"

            for entry in timeline_entries:
                md_content += f"### {format_report_timestamp(entry.timestamp, tz)} - {entry.entry}\n\n"
                md_content += f"**Type**: {entry.get_entry_type_display()}\n\n"

                if entry.author and viewable.allows(entry.author):
                    md_content += f"**Author**: {str(entry.author)}\n\n"

                if entry.observation:
                    md_content += f"**Observation**: {entry.observation}\n\n"

                evidences = viewable(entry.evidences.all())
                if evidences:
                    md_content += "**Associated Evidence**:\n"
                    for evidence in evidences:
                        md_content += f"- {evidence.name}\n"
                    md_content += "\n"

                md_content += "---\n\n"
        else:
            md_content += "## Timeline\n\n"
            md_content += "*No timeline events found for this incident.*\n\n"

        response = HttpResponse(md_content, content_type="text/markdown")
        safe_name = slugify(incident.name) or "incident"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_report.md"'
        )
        return response

    @action(detail=False, name="Get incident detection breakdown")
    def detection_breakdown(self, request):
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Incident
        )
        queryset = Incident.objects.filter(id__in=viewable_objects)

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        detection_stats = []
        for detection_choice in Incident.Detection.choices:
            count = queryset.filter(detection=detection_choice[0]).count()
            detection_stats.append(
                {
                    "name": detection_choice[1],
                    "value": count,
                    "itemStyle": {
                        "color": "#3B82F6"
                        if detection_choice[0] == "internally_detected"
                        else "#EF4444"
                    },
                }
            )

        return Response({"results": detection_stats})

    @action(detail=False, name="Get monthly incident metrics")
    def monthly_metrics(self, request):
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Incident
        )
        queryset = Incident.objects.filter(id__in=viewable_objects)

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        # Get incidents with reported_at dates
        incidents_with_dates = queryset.filter(reported_at__isnull=False).order_by(
            "reported_at"
        )

        if not incidents_with_dates.exists():
            return Response(
                {
                    "results": {
                        "months": [],
                        "monthly_counts": [],
                        "cumulative_counts": [],
                    }
                }
            )

        # Group by month
        from collections import defaultdict
        from datetime import datetime

        monthly_counts = defaultdict(int)

        for incident in incidents_with_dates:
            month_key = incident.reported_at.strftime("%Y-%m")
            monthly_counts[month_key] += 1

        # Sort months and calculate cumulative
        sorted_months = sorted(monthly_counts.keys())
        cumulative_count = 0
        cumulative_counts = []

        for month in sorted_months:
            cumulative_count += monthly_counts[month]
            cumulative_counts.append(cumulative_count)

        # Format months for display
        formatted_months = []
        for month in sorted_months:
            date_obj = datetime.strptime(month, "%Y-%m")
            formatted_months.append(date_obj.strftime("%b %Y"))

        return Response(
            {
                "results": {
                    "months": formatted_months,
                    "monthly_counts": [
                        monthly_counts[month] for month in sorted_months
                    ],
                    "cumulative_counts": cumulative_counts,
                }
            }
        )

    @action(detail=False, name="Get incident summary statistics")
    def summary_stats(self, request):
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Incident
        )
        queryset = Incident.objects.filter(id__in=viewable_objects)

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        # Total incidents
        total_incidents = queryset.count()

        # Incidents this month
        from datetime import date
        import calendar

        today = date.today()
        first_day = today.replace(day=1)
        last_day = today.replace(day=calendar.monthrange(today.year, today.month)[1])

        incidents_this_month = queryset.filter(
            reported_at__date__gte=first_day, reported_at__date__lte=last_day
        ).count()

        # Currently open incidents (not closed or dismissed)
        open_incidents = queryset.exclude(
            status__in=[Incident.Status.CLOSED, Incident.Status.DISMISSED]
        ).count()

        return Response(
            {
                "results": {
                    "total_incidents": total_incidents,
                    "incidents_this_month": incidents_this_month,
                    "open_incidents": open_incidents,
                }
            }
        )

    @action(detail=False, name="Get incident severity breakdown")
    def severity_breakdown(self, request):
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Incident
        )
        queryset = Incident.objects.filter(id__in=viewable_objects)

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        # Define severity colors
        severity_colors = {
            1: "#DC2626",  # Critical - Red
            2: "#EA580C",  # Major - Orange
            3: "#D97706",  # Moderate - Amber
            4: "#65A30D",  # Minor - Lime
            5: "#16A34A",  # Low - Green
            6: "#6B7280",  # Unknown - Gray
        }

        severity_stats = []
        for severity_choice in Incident.Severity.choices:
            count = queryset.filter(severity=severity_choice[0]).count()
            severity_stats.append(
                {
                    "name": severity_choice[1],
                    "value": count,
                    "itemStyle": {
                        "color": severity_colors.get(severity_choice[0], "#6B7280")
                    },
                }
            )

        return Response({"results": severity_stats})

    @action(detail=False, name="Get incident qualifications breakdown")
    def qualifications_breakdown(self, request):
        folder_id = request.query_params.get("folder", None)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, Incident
        )
        queryset = Incident.objects.filter(id__in=viewable_objects)

        if folder_id:
            folder = Folder.objects.get(id=folder_id)
            queryset = queryset.filter(folder=folder)

        # Get all unique qualifications used in incidents
        from django.db.models import Count

        qualifications_stats = []

        # Get qualification counts
        qualification_counts = (
            queryset.values("qualifications__name")
            .annotate(count=Count("id", distinct=True))
            .filter(qualifications__name__isnull=False)
            .order_by("-count")
        )

        # Format for radar chart
        labels = []
        values = []
        for item in qualification_counts:
            if item["qualifications__name"]:
                values.append(item["count"])

        # Create labels with proper format for radar chart
        max_offset = max(values, default=0)
        for item in qualification_counts:
            if item["qualifications__name"]:
                labels.append({"name": item["qualifications__name"], "max": max_offset})

        return Response({"results": {"labels": labels, "values": values}})


class TimelineEntryViewSet(BaseModelViewSet):
    model = TimelineEntry
    filterset_fields = ["incident"]
    search_fields = ["entry", "entry_type"]
    ordering = ["-timestamp"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "incident", "author")
            .prefetch_related("evidences")
        )

    @action(detail=False, name="Get entry type choices")
    def entry_type(self, request):
        return Response(dict(TimelineEntry.EntryType.get_manual_entry_types()))

    def perform_create(self, serializer):
        instance = serializer.save(author=self.request.user.actor)
        dispatch_webhook_event(instance, "created", serializer)
        return instance

    def perform_destroy(self, instance):
        if instance.entry_type in [
            TimelineEntry.EntryType.SEVERITY_CHANGED,
            TimelineEntry.EntryType.STATUS_CHANGED,
        ]:
            raise ValidationError({"error": "cannotDeleteAutoTimelineEntry"})
        return super().perform_destroy(instance)


class CommentViewSet(BaseModelViewSet):
    model = Comment
    filterset_fields = [*Comment.PARENT_FIELDS, "is_active", "author"]
    search_fields = ["body"]
    ordering = ["created_at"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "author", *Comment.PARENT_FIELDS)
        )

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.author_id != self.request.user.id:
            raise PermissionDenied({"error": "You can only edit your own comments."})
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if instance.author_id != self.request.user.id:
            if not self.request.user.is_admin():
                raise PermissionDenied(
                    {"error": "You can only delete your own comments."}
                )
        return super().perform_destroy(instance)
