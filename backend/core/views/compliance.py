from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment
import csv
import hashlib
import re
import regex
import subprocess
import zipfile
import tempfile
from datetime import datetime, timezone
from typing import Any
from django.db.models import (
    F,
    Count,
    Q,
    OuterRef,
    Exists,
    QuerySet,
    Prefetch,
    prefetch_related_objects,
)

from collections import defaultdict
from uuid import UUID
from itertools import chain
import django_filters as df

import shutil
from pathlib import Path

from wsgiref.util import FileWrapper

import pandas as pd
import io

from django.db.models.functions import Lower

from docxtpl import DocxTemplate
from ..generators import (
    REPORT_PROFILES,
    action_plan_context,
    answer_rows,
    audit_context_for_typst,
    gen_audit_context,
    redact_docx_context,
    report_reader_role,
    render_docx_report,
    render_docx_report_bounded,
    DocxRenderCrash,
    DocxRenderError,
    DocxRenderTimeout,
    DocxTemplateProblem,
)
from ..framework_report import visible_layers
from ..pptx_decks import (
    audit_deck_context,
    deck_language,
)
from ..typst_render import localized_template, render_pdf

from django.utils import timezone, translation
from django.utils.text import slugify
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page


from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.files.storage import default_storage

from django.db import transaction
from django.forms import ValidationError
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from iam.models import Permission, RoleAssignment
from iam.utils import ViewableFilter
from core.domain_quality_checks import (
    linked_findings_filter,
)
from rest_framework import status
from rest_framework.decorators import (
    action,
    api_view,
    renderer_classes,
)
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.exceptions import (
    PermissionDenied,
)


from core.helpers import *
from core.archive_seal import seal_archive
from core.answer_attachments import (
    safe_filename_header,
)
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    RiskAssessment,
    RiskScenario,
    rescale_score,
)
from core.serializers import (
    attestation_ready,
)
from core.utils import (
    build_answers_dict,
    escape_excel_formula,
    sanitize_xlsx_value,
    bulk_update_with_log,
    get_report_timezone,
    get_respondent_scoped_folder_ids,
    is_field_visible_to,
    render_answers_cell,
    respondent_progress_counts,
)


from ..models import *
from ..serializers import *

from .. import framework_exports

DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000
from core.mappings.merge import compute_map_from_merge


from core import mailer


from .assets_risk import XRaysMixin
from .base import (
    GroupByMixin,
    AUDIT_QUESTIONS_SHEET,
    BaseModelViewSet,
    GenericFilterSet,
    LONG_CACHE_TTL,
    RespondentActionGuardMixin,
    _preview_suggestions_for_compliance_assessment,
    _render_report_pdf_with_logo_fallback,
    _serialize_suggestion_preview,
    actor_prefetch,
    annotate_actor_ordering,
    audit_reader_role,
    build_evidence_archive_names,
    create_xlsx_response,
    deck_response,
    escape_csv_row,
    export_documentation_and_maturity,
    export_shows_documentation_score,
    field_reader,
    generate_html,
    get_mapping_max_depth,
    logger,
    render_soa_pdf,
    requirement_assessments_payload,
    respondent_forbidden,
    viewable_library_ids,
)


class ComplianceAssessmentFilterSet(GenericFilterSet):
    is_tprm = df.BooleanFilter(method="filter_is_tprm", label="Third-party audit")
    is_editable = df.BooleanFilter(method="filter_is_editable", label="Editable")

    class Meta:
        model = ComplianceAssessment
        fields = [
            "name",
            "ref_id",
            "folder",
            "framework",
            "perimeter",
            "campaign",
            "status",
            "ebios_rm_studies",
            "assets",
            "evidences",
            "authors",
            "reviewers",
            "filtering_labels",
            "due_date",
            "eta",
        ]

    def filter_is_tprm(self, queryset, name, value):
        if value is None:
            return queryset
        if value:
            return queryset.filter(entityassessment__isnull=False).distinct()
        return queryset.exclude(entityassessment__isnull=False)

    def filter_is_editable(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(
            id__in=RoleAssignment.get_changeable_object_ids(
                self.request.user, ComplianceAssessment
            )
        )


class ComplianceAssessmentViewSet(
    RespondentActionGuardMixin, GroupByMixin, XRaysMixin, BaseModelViewSet
):
    """
    API endpoint that allows compliance assessments to be viewed or edited.
    """

    model = ComplianceAssessment
    RESPONDENT_ACTIONS = frozenset(
        {
            "compliance_assessment_csv",
            "donut_data",
            "framework_export",
            "global_score",
            "is_auditee",
            "object",
            "posture_pdf",
            "requirements_list",
            "submission_archive",
            "threats_metrics",
            "tree",
            "word_report",
            "xlsx",
        }
    )

    group_by_fields = {
        "folder": "folder",
        "perimeter": "perimeter",
        "framework": "framework",
        "status": "status",
        "authors": "authors",
        "is_locked": "is_locked",
    }
    filterset_class = ComplianceAssessmentFilterSet
    filterset_fields = ComplianceAssessmentFilterSet.Meta.fields
    search_fields = ["name", "description", "ref_id", "framework__name"]
    ordering_remap = {"authors": "authors_label"}
    ordering_nulls_last = ("authors_label",)
    # Preparing an audit is its own right: without this, a POST on an audit
    # would also ask for add_complianceassessment.
    permission_overrides = {
        "auditor_preread_pair": "change_auditpreparation",
        "auditor_preread_preparation": "change_auditpreparation",
    }

    def get_serializer_class(self, **kwargs):
        action = kwargs.get("action", self.action)
        if action == "list":
            from core.serializers import ComplianceAssessmentListSerializer

            return ComplianceAssessmentListSerializer
        return super().get_serializer_class(**kwargs)

    def get_queryset_minimalistic(self) -> QuerySet[ComplianceAssessment]:
        """Get the minimalistic base viewset `QuerySet` (with no extra JOIN or secondary query)."""

        qs = super().get_queryset()

        respondent_folders = get_respondent_scoped_folder_ids(self.request.user)
        if respondent_folders:
            user_actors = Actor.get_all_for_user(self.request.user)
            qs = qs.filter(
                ~Q(folder_id__in=respondent_folders)
                | Q(requirement_assignments__actor__in=user_actors)
            ).distinct()

        # Filter to audits whose framework has a mapping path to a target audit.
        has_mapping_path_to = self.request.query_params.get("has_mapping_path_to")
        if has_mapping_path_to:
            try:
                target_audit = ComplianceAssessment.objects.select_related(
                    "framework"
                ).get(id=has_mapping_path_to)
            except ComplianceAssessment.DoesNotExist, ValueError:
                return qs.none()
            from core.mappings.engine import MappingEngine

            engine = MappingEngine()

            max_depth = get_mapping_max_depth()
            source_urns = engine.get_source_framework_urns(
                target_audit.framework.urn, max_depth
            )
            source_fw_ids = [
                engine.frameworks[urn]["id"]
                for urn in source_urns
                if urn in engine.frameworks
            ]
            qs = qs.filter(framework_id__in=source_fw_ids).exclude(
                id=has_mapping_path_to
            )

        return qs

    def _get_optimized_object_data(self, queryset):
        """Compute per-page requirement counts for EVERY audit of the page,
        replacing the Count(distinct=True) annotations dropped from the
        list queryset. Bounded by `len(queryset)` (≤ page size), so the
        cost is independent of the total RA table size.
        """
        optimized_data = super()._get_optimized_object_data(queryset)
        audit_ids = [a.id for a in queryset]
        if not audit_ids:
            return optimized_data

        total_map, assessed_map = self.get_requirement_counts(audit_ids)
        optimized_data["total_requirements"] = total_map
        optimized_data["assessed_requirements"] = assessed_map
        return optimized_data

    @staticmethod
    def get_requirement_counts(audit_ids) -> tuple[dict, dict]:
        """(total, assessed) assessable requirement counts per audit id.

        Audits without implementation groups go through per-mode GROUP BY
        buckets; audits with implementation groups share one scalar
        `.values()` scan for the whole page (their IG filtering intersects
        two JSON lists, which SQL can't do).
        """
        from core.models import Question

        # The progress mode (status visible = status-driven) and the content
        # branches are audit-level facts known before querying, so audits are
        # bucketed by (status_driven, result_visible, framework_has_questions)
        # and each bucket runs the cheapest GROUP BY variant — status-driven
        # and result-visible buckets are purely scalar (no Exists, no extra
        # joins), i.e. the same cost profile as before the cascade.
        audit_meta = ComplianceAssessment.objects.filter(id__in=audit_ids).values_list(
            "id",
            "field_visibility",
            "framework_id",
            "selected_implementation_groups",
            "min_score",
            "framework__min_score",
            "framework__field_visibility",
        )
        frameworks_with_questions = set(
            Question.objects.filter(
                requirement_node__framework_id__in={m[2] for m in audit_meta}
            )
            .values_list("requirement_node__framework_id", flat=True)
            .distinct()
        )
        # Audits with no RA rows must still resolve to 0%, so seed the maps.
        total_map: dict = {ca_id: 0 for ca_id in audit_ids}
        assessed_map: dict = {ca_id: 0 for ca_id in audit_ids}
        buckets: dict = {}
        ig_meta: dict = {}
        for (
            ca_id,
            field_visibility,
            framework_id,
            igs,
            ca_min,
            fw_min,
            fw_fv,
        ) in audit_meta:
            status_driven, result_visible = (
                ComplianceAssessment.progress_mode_from_visibility(
                    field_visibility, fw_fv
                )
            )
            has_questions = (
                not status_driven and framework_id in frameworks_with_questions
            )
            if igs:
                min_score_fallback = ca_min if ca_min is not None else (fw_min or 0)
                ig_meta[ca_id] = (
                    set(igs),
                    status_driven,
                    result_visible,
                    has_questions,
                    min_score_fallback,
                )
                continue
            buckets.setdefault(
                (status_driven, result_visible, has_questions), []
            ).append(ca_id)

        for (
            status_driven,
            result_visible,
            has_questions,
        ), bucket_ids in buckets.items():
            ras = RequirementAssessment.objects.filter(
                compliance_assessment_id__in=bucket_ids,
                requirement__assessable=True,
            )
            if has_questions:
                from django.db.models import Exists, OuterRef

                from core.models import Answer

                ras = ras.annotate(
                    _has_questions=RequirementAssessment.has_questions_subquery(),
                    _has_answers=Exists(
                        Answer.objects.filter(requirement_assessment=OuterRef("pk"))
                    ),
                    _has_unanswered=Exists(
                        RequirementAssessment._unanswered_answers_subquery()
                    ),
                )
            rows = ras.values("compliance_assessment_id").annotate(
                total=Count("id"),
                assessed=Count(
                    "id",
                    filter=RequirementAssessment.progress_assessed_q(
                        status_driven=status_driven,
                        result_visible=result_visible,
                        has_questions_annotation=has_questions,
                    ),
                ),
            )
            for r in rows:
                total_map[r["compliance_assessment_id"]] = r["total"]
                assessed_map[r["compliance_assessment_id"]] = r["assessed"]

        if ig_meta:
            # One scalar scan for all IG audits of the page (no ORM
            # instantiation, no per-audit query); IG membership and the
            # cascade are evaluated in Python via progress_assessed_scalar.
            ig_rows = RequirementAssessment.objects.filter(
                compliance_assessment_id__in=ig_meta.keys(),
                requirement__assessable=True,
            )
            row_fields = [
                "compliance_assessment_id",
                "status",
                "result",
                "score",
                "requirement__implementation_groups",
                "requirement__min_score",
            ]
            if any(meta[3] for meta in ig_meta.values()):
                from core.models import Answer
                from django.db.models import Exists, OuterRef

                ig_rows = ig_rows.annotate(
                    _has_questions=RequirementAssessment.has_questions_subquery(),
                    _has_answers=Exists(
                        Answer.objects.filter(requirement_assessment=OuterRef("pk"))
                    ),
                    _has_unanswered=Exists(
                        RequirementAssessment._unanswered_answers_subquery()
                    ),
                )
                row_fields += ["_has_questions", "_has_answers", "_has_unanswered"]
            for row in ig_rows.values(*row_fields).iterator():
                ca_id = row["compliance_assessment_id"]
                selected, status_driven, result_visible, has_questions, min_fb = (
                    ig_meta[ca_id]
                )
                groups = set(row["requirement__implementation_groups"] or [])
                if selected.isdisjoint(groups):
                    continue
                total_map[ca_id] += 1
                if RequirementAssessment.progress_assessed_scalar(
                    row["status"],
                    row["result"],
                    row["score"],
                    row["requirement__min_score"],
                    status_driven=status_driven,
                    has_questions=(
                        row.get("_has_questions", False) if has_questions else False
                    ),
                    result_visible=result_visible,
                    min_score_fallback=min_fb,
                    questionnaire_fully_answered=(
                        row.get("_has_answers", False)
                        and not row.get("_has_unanswered", True)
                        if has_questions
                        else False
                    ),
                ):
                    assessed_map[ca_id] += 1

        return total_map, assessed_map

    def get_queryset(self):
        """Optimize queries for table view and serializer, with conditional annotations for sorting"""
        from core.models import Question

        qs = self.get_queryset_minimalistic()

        qs = qs.select_related(
            "folder",
            "folder__parent_folder",  # For get_folder_full_path() optimization
            "framework",  # Displayed in table
            "perimeter",  # Displayed in table
        ).annotate(
            _has_questions=Exists(
                Question.objects.filter(
                    requirement_node__framework=OuterRef("framework")
                )
            )
        )

        if self.action == "list":
            qs = qs.prefetch_related(
                actor_prefetch("authors"),  # Optional table column
                "entityassessment_set",
            )

        # Outside the list branch: `ordering_remap` rewrites `authors` on every
        # action, so any action handed the list query string (the CSV export, the
        # autocomplete endpoint) needs the column it is rewritten to. The helper
        # is already a no-op unless the request orders by it.
        qs = annotate_actor_ordering(qs, self)

        # No requirement_assessments prefetch on the list action: progress is
        # served by `_get_optimized_object_data` (no-IG audits) or the model's
        # scalar-only counts (IG audits); nothing else in the list serializer
        # reads RAs, and the prefetch used to hydrate ~page x framework-size
        # ORM objects per request for nothing.
        if self.action == "retrieve":
            # Detail view only: full prefetches for the read serializer
            qs = qs.select_related(
                "framework__library",  # For framework.has_update property
                "perimeter__folder",  # FieldsRelatedField(["id", "folder"]) optimization
                "campaign",  # Serialized as FieldsRelatedField
            ).prefetch_related(
                "assets",  # ManyToManyField serialized as FieldsRelatedField
                "evidences",  # ManyToManyField serialized as FieldsRelatedField
                actor_prefetch("authors"),  # ManyToManyField from Assessment parent
                actor_prefetch("reviewers"),  # ManyToManyField from Assessment parent
                Prefetch(
                    "requirement_assessments",
                    queryset=RequirementAssessment.objects.select_related(
                        "requirement"
                    ),
                ),
                "entityassessment_set",
                "requirement_assignments",
            )
        # Custom detail actions (tree, global_score, donut_data, etc.)
        # use lightweight querysets — they don't need full prefetches.

        # Progress is computed through the model's cascade counts
        # (`ComplianceAssessment._get_progress_counts`): one GROUP BY bounded
        # by the page on the list path (`_get_optimized_object_data`), one
        # scalar aggregate per object on detail paths. The former
        # total/assessed `Count(distinct=True)` annotations were catastrophic
        # on SQLite (temp B-tree over the full RA LEFT JOIN per row, ~2.7s on
        # /compliance-assessments/) and must not come back.

        return qs

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(ComplianceAssessment.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get score calculation method choices")
    def score_calculation_method(self, request):
        return Response(dict(ComplianceAssessment.CalculationMethod.choices))

    @action(
        detail=True,
        name="Get target frameworks mapping options with compliance distribution",
    )
    def frameworks(self, request, pk):
        audit = self.get_object()
        from core.mappings.engine import MappingEngine

        engine = MappingEngine()

        audit_from_results = engine.load_audit_fields(audit)
        max_depth = get_mapping_max_depth()
        readable_libraries = viewable_library_ids(request.user)
        data = []
        for dest_urn in sorted(
            {
                p[-1]
                for p in engine.all_paths_from(
                    source_urn=audit.framework.urn, max_depth=max_depth
                )
            }
        ):
            framework = Framework.objects.filter(urn=dest_urn).first()
            if framework is None:
                continue
            assessable_urns = engine.assessable_urns(framework)
            best_results, best_path = engine.best_mapping_inferences(
                audit_from_results,
                audit.framework.urn,
                dest_urn,
                max_depth=max_depth,
                target_urns=assessable_urns,
            )
            if best_results:
                data.append(
                    {
                        "id": framework.id,
                        "str": str(framework),
                        "results": engine.summary_results(
                            best_results, filter_urns=assessable_urns
                        ),
                        "assessable_requirements_count": len(assessable_urns),
                        "used_mapping_sets": [
                            mapping_set
                            for mapping_set in engine.used_mapping_sets(best_path)
                            if mapping_set["id"] in readable_libraries
                        ],
                    }
                )
        return Response(data, status=status.HTTP_200_OK)

    @action(detail=True, name="Get compliance assessment (audit) CSV")
    def compliance_assessment_csv(self, request, pk):
        viewable = ViewableFilter(request.user)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="audit_export.csv"'
        response.write("\ufeff")

        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )

        if UUID(pk) in viewable_objects:
            writer = csv.writer(response, delimiter=";")
            columns = [
                "urn",
                "ref_id",
                "name",
                "description",
                "typical_evidence",
                "annotation",
                "compliance_result",
                "extended_result",
                "requirement_progress",
                "score",
                "observations",
                "applied_controls",
                "answers",
            ]
            compliance_assessment = ComplianceAssessment.objects.get(id=pk)
            # Appended, so the existing columns keep their place; `score` stays
            # the implementation score.
            show_documentation_score = export_shows_documentation_score(
                request.user, compliance_assessment
            )
            if show_documentation_score:
                columns += ["documentation_score", "maturity_score"]
            writer.writerow(columns)

            reqs, _hidden = scoped_requirement_assessments(
                compliance_assessment, request.user
            )
            shown = field_reader(compliance_assessment, request.user)
            for req in reqs:
                # get_requirement_assessments() select_relates the node and
                # prefetches its questions and this assessment's answers.
                req_node = req.requirement
                row = [
                    req_node.urn,
                    req_node.ref_id,
                    req_node.get_name_translated,
                    req_node.get_description_translated,
                    req_node.get_typical_evidence_translated,
                    shown("annotation", req_node.get_annotation_translated),
                ]
                if req_node.assessable:
                    row += [
                        shown("result", req.result),
                        shown("extended_result", req.extended_result),
                        shown("status", req.status),
                        shown(
                            "score",
                            None
                            if req.result == RequirementAssessment.Result.NOT_APPLICABLE
                            else req.score,
                        ),
                        shown("observation", req.observation),
                        shown(
                            "applied_controls",
                            ",".join(
                                c.name for c in viewable(req.applied_controls.all())
                            ),
                        ),
                    ]
                else:
                    row += ["", "", "", "", "", ""]
                row.append(
                    shown(
                        "answers",
                        render_answers_cell(
                            req_node.get_questions_translated,
                            build_answers_dict(req.answers.all()),
                        ),
                    )
                )
                if show_documentation_score:
                    row += export_documentation_and_maturity(compliance_assessment, req)
                writer.writerow(escape_csv_row(row))

            return response
        else:
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

    @action(detail=True, methods=["get"], name="Audit as an Excel")
    def xlsx(self, request, pk):
        viewable = ViewableFilter(request.user)
        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        audit = ComplianceAssessment.objects.get(id=pk)
        entries = []
        question_entries = []
        show_documentation_score = export_shows_documentation_score(request.user, audit)
        requirement_assessments, _hidden = scoped_requirement_assessments(
            audit, request.user
        )
        # `answer_rows` lists the files of the file questions.
        prefetch_related_objects(requirement_assessments, "answers__attachments")
        shown = field_reader(audit, request.user)
        req_node_ids = [req.requirement.id for req in requirement_assessments]
        req_nodes = {
            node.id: node
            for node in RequirementNode.objects.filter(
                id__in=req_node_ids
            ).prefetch_related("questions__choices")
        }
        questions_by_node = {
            node_id: node.get_questions_translated
            for node_id, node in req_nodes.items()
        }
        has_questions = any(questions_by_node.values())

        # Pre-build answers dicts for all requirement assessments
        answers_by_req = {}
        for req in requirement_assessments:
            answers_by_req[req.id] = build_answers_dict(req.answers.all())

        for req in requirement_assessments:
            req_node = req_nodes.get(req.requirement.id)
            if not req_node:
                continue

            entry = {
                "urn": escape_excel_formula(req_node.urn),
                "assessable": req_node.assessable,
                "ref_id": escape_excel_formula(req_node.ref_id),
                "name": escape_excel_formula(req_node.get_name_translated),
                "description": escape_excel_formula(
                    req_node.get_description_translated
                ),
                "typical_evidence": escape_excel_formula(
                    req_node.get_typical_evidence_translated
                ),
                "annotation": shown(
                    "annotation",
                    escape_excel_formula(req_node.get_annotation_translated),
                ),
                "compliance_result": shown("result", req.result),
                "extended_result": shown("extended_result", req.extended_result),
                "requirement_progress": shown("status", req.status),
                "observations": shown(
                    "observation", escape_excel_formula(req.observation)
                ),
                "applied_controls": shown(
                    "applied_controls",
                    ", ".join(
                        escape_excel_formula(c.name)
                        for c in viewable(req.applied_controls.all())
                    ),
                ),
            }
            is_na = req.result == RequirementAssessment.Result.NOT_APPLICABLE
            score = shown("score", None if is_na else req.score)
            if show_documentation_score:
                entry["implementation_score"] = score
                entry["documentation_score"] = (
                    None if is_na else req.documentation_score
                )
            else:
                entry["score"] = score

            if has_questions:
                # Round-tripped so re-import keeps the override state.
                entry["is_score_overridden"] = shown(
                    "is_score_overridden", req.is_score_overridden
                )
                # No escape_excel_formula here: every line starts with the
                # question's "[urn:...]", so there is nothing for Excel to read
                # as a formula, and escaping would corrupt the re-import key.
                entry["answers"] = shown(
                    "answers",
                    render_answers_cell(
                        questions_by_node.get(req_node.id),
                        answers_by_req.get(req.id, {}),
                    ),
                )
                if shown("answers", True):
                    for row in answer_rows(req, missing=""):
                        answer = row["answer"]
                        # A negative number is no formula. Checked on the value too:
                        # the API accepts any text for a number question.
                        if row["type"] != "number" or not re.fullmatch(
                            r"-[0-9.]+(e[+-]?[0-9]+)?", answer
                        ):
                            answer = escape_excel_formula(answer)
                        question_entries.append(
                            {
                                "urn": entry["urn"],
                                "ref_id": entry["ref_id"],
                                "name": entry["name"],
                                "description": entry["description"],
                                "question": escape_excel_formula(row["question"]),
                                "answer": answer,
                                "compliance_result": entry["compliance_result"],
                            }
                        )

            if show_documentation_score:
                # Last, and read by no import: it is computed from the two
                # scores, which are the ones to edit.
                entry["maturity_score"] = export_documentation_and_maturity(audit, req)[
                    1
                ]

            entries.append(entry)

        # The import wizard leaves the questions sheet out: it is for reading, answers
        # are edited in the "answers" column.
        sheets = {"Sheet1": entries}
        if question_entries:
            sheets[AUDIT_QUESTIONS_SHEET] = question_entries

        wrap_columns = [
            "name",
            "description",
            "typical_evidence",
            "annotation",
            "observations",
            "answers",
            "question",
            "answer",
        ]
        buffer = io.BytesIO()

        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            for sheet_name, sheet_entries in sheets.items():
                df = pd.DataFrame(
                    [
                        {k: sanitize_xlsx_value(v) for k, v in row.items()}
                        for row in sheet_entries
                    ]
                )
                df.to_excel(writer, index=False, sheet_name=sheet_name)
                worksheet = writer.sheets[sheet_name]

                for idx, col in enumerate(df.columns, start=1):
                    wrapped = col in wrap_columns
                    worksheet.column_dimensions[get_column_letter(idx)].width = (
                        60 if wrapped else 40
                    )
                    if wrapped:
                        for row_idx in range(2, len(df) + 2):
                            worksheet.cell(
                                row=row_idx, column=idx
                            ).alignment = Alignment(wrap_text=True)

        buffer.seek(0)
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{audit.name}.xlsx"'

        return response

    @action(
        detail=True,
        methods=["get"],
        url_path=r"framework-exports/(?P<export_id>[\w-]+)",
        name="Framework export",
    )
    def framework_export(self, request, pk, export_id):
        """An export specific to the audit's framework (core.framework_exports)."""
        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        export = framework_exports.get(export_id)
        if export is None:
            return Response(
                {"error": "Unknown export"}, status=status.HTTP_404_NOT_FOUND
            )
        audit = ComplianceAssessment.objects.get(id=pk)
        # An export holds the whole audit: only users with the full view of it,
        # not respondents scoped to their part.
        if not RoleAssignment.is_access_allowed(
            request.user,
            Permission.objects.get(codename="view_compliance_assessment_full"),
            audit.folder,
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        if not export.supports(audit):
            return Response(
                {"error": "This export is not available for this audit"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        file = export.build(audit)
        response = HttpResponse(file.content, content_type=file.content_type)
        # The filename carries the audit's name, which may hold control characters.
        response["Content-Disposition"] = safe_filename_header(
            "attachment", file.filename
        )
        return response

    @action(detail=True, methods=["get"])
    def word_report(self, request, pk):
        """
        Word report generation (Exec)
        """
        user_lang = request.user.preferences.get("lang") or "en"

        audit_obj = self.get_object()
        assessments, tree = scoped_requirement_tree(audit_obj, request.user)
        reader_role = audit_reader_role(request.user, audit_obj)
        context = gen_audit_context(
            pk,
            tree,
            user_lang,
            assessments=assessments,
            tz=get_report_timezone(),
            readable=ViewableFilter(request.user).allows,
            score_layers=visible_layers(audit_obj, reader_role),
        )
        if not is_field_visible_to(audit_obj, "score", reader_role):
            # No score table where the reader has no scores, as in the PDF; an
            # audit that does not use scores would otherwise print zeros.
            context["category_scores"] = {}
            context["overall_scores"] = None
        if reader_role == "respondent":
            context = redact_docx_context(
                context,
                audit_obj,
                reader_role,
                user_lang,
                assessments,
                ViewableFilter(request.user).allows,
            )

        # Custom overrides support any language; auto-generated strings only en/fr.
        # An override in another language beats the default, as in the PDF: it may
        # withhold what the default prints, so failing to load it is an error.
        customs = CustomWordTemplate.objects.filter(
            template_key="audit_report", is_active=True
        ).exclude(file="")
        custom = (
            customs.filter(language=user_lang).first()
            or customs.filter(language="en").first()
            or customs.order_by("language").first()
        )
        custom_template = None
        if custom:
            try:
                with custom.file.open("rb") as f:
                    custom_template = DocxTemplate(io.BytesIO(f.read()))
            except Exception as e:
                logger.warning("Failed to load custom Word template", error=e)
                return Response(
                    {"error": "customWordTemplateFailed"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if custom_template is not None:
            try:
                report = render_docx_report_bounded(custom_template, context)
            except DocxRenderError as e:
                logger.warning("Failed to render custom Word template", exc_info=e)
                if isinstance(e, DocxRenderTimeout):
                    failure = {"error": "customWordTemplateTimedOut"}
                elif isinstance(e, DocxRenderCrash):
                    failure = {"error": "customWordTemplateCrashed"}
                else:
                    failure = {"error": "customWordTemplateFailed"}
                return Response(failure, status=status.HTTP_400_BAD_REQUEST)
            if isinstance(report, DocxTemplateProblem):
                return Response(
                    {"error": "invalidCustomWordTemplate", "detail": report},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            core_templates = (
                Path(__file__).resolve().parent.parent / "templates" / "core"
            )
            template_path = core_templates / f"audit_report_template_{user_lang}.docx"
            if not template_path.exists():
                template_path = core_templates / "audit_report_template_en.docx"
            doc = DocxTemplate(template_path)
            render_docx_report(doc, context)
            buffer_doc = io.BytesIO()
            doc.save(buffer_doc)
            report = buffer_doc.getvalue()

        response = StreamingHttpResponse(
            FileWrapper(io.BytesIO(report)),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = "attachment; filename=exec_report.docx"

        return response

    @action(detail=True, name="Get audit posture PDF", url_path="posture-pdf")
    def posture_pdf(self, request, pk):
        """Audit posture as a PDF, redacted for the caller's viewer role."""
        return self._posture_pdf(
            request, pk, request.query_params.get("profile", "full")
        )

    def _posture_pdf(self, request, pk, profile):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        if UUID(pk) not in object_ids_view:
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        audit = self.get_object()
        role = audit_reader_role(request.user, audit)

        assessments, tree = scoped_requirement_tree(audit, request.user)

        if profile not in REPORT_PROFILES:
            return Response(
                {"error": "unknownProfile"}, status=status.HTTP_400_BAD_REQUEST
            )
        if (
            profile == "attestation"
            and role == "respondent"
            and not attestation_ready(request.user, audit)
        ):
            return Response(
                {"error": "attestationRequiresSubmission"},
                status=status.HTTP_403_FORBIDDEN,
            )

        lang = request.user.preferences.get("lang") or "en"
        tz = get_report_timezone()
        wants_charts = "charts" in REPORT_PROFILES[profile]["sections"]
        viewable = ViewableFilter(request.user)
        context = gen_audit_context(
            pk,
            tree,
            lang,
            assessments=assessments,
            charts=wants_charts,
            tz=tz,
            readable=viewable.allows,
            # Scores this reader may see, so the radar is drawn for them.
            score_layers=visible_layers(audit, report_reader_role(role, profile)),
        )
        payload, images = audit_context_for_typst(
            context,
            audit,
            role,
            lang,
            profile,
            assessments=assessments,
            readable=viewable.allows,
            tz=tz,
        )

        template = localized_template(REPORT_PROFILES[profile]["template"], lang)
        # An override in another language beats the default: it may withhold
        # what the default prints.
        customs = CustomWordTemplate.objects.filter(
            template_key=REPORT_PROFILES[profile]["override_key"], is_active=True
        ).exclude(file="")
        custom = (
            customs.filter(language=lang).first()
            or customs.filter(language="en").first()
            or customs.order_by("language").first()
        )
        if custom:
            try:
                with custom.file.open("rb") as f:
                    source = f.read()
                pdf = _render_report_pdf_with_logo_fallback(
                    template, payload, images, source=source
                )
            except Exception as e:
                logger.warning(
                    "Custom Typst template failed",
                    template_key=custom.template_key,
                    language=custom.language,
                    template_id=str(custom.id),
                    error=e,
                )
                failure = (
                    "customWordTemplateTimedOut"
                    if isinstance(e, subprocess.TimeoutExpired)
                    else "customWordTemplateFailed"
                )
                return Response({"error": failure}, status=status.HTTP_400_BAD_REQUEST)
        else:
            pdf = _render_report_pdf_with_logo_fallback(template, payload, images)

        response = HttpResponse(pdf, content_type="application/pdf")
        today = timezone.now().astimezone(tz).date().isoformat()
        response["Content-Disposition"] = safe_filename_header(
            "attachment", f"{audit.name}-{profile}-{today}.pdf"
        )
        return response

    @action(detail=True, name="Get audit deck", url_path="pptx")
    def audit_pptx(self, request, pk):
        """The audit as slides, for internal readers: `RespondentActionGuardMixin`
        refuses respondents."""
        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        audit = self.get_object()
        role = audit_reader_role(request.user, audit)
        readable = ViewableFilter(request.user).allows
        assessments, tree = scoped_requirement_tree(audit, request.user)
        # The whole deck in one language: framework texts follow the active one.
        lang = deck_language(request.user.preferences.get("lang"))
        with translation.override(lang):
            payload, _images = audit_context_for_typst(
                gen_audit_context(
                    pk,
                    tree,
                    lang,
                    assessments=assessments,
                    charts=False,
                    tz=get_report_timezone(),
                    readable=readable,
                    score_layers=visible_layers(audit, role),
                ),
                audit,
                role,
                lang,
                assessments=assessments,
                readable=readable,
                tz=get_report_timezone(),
            )
            controls = (
                AppliedControl.objects.filter(requirement_assessments__in=assessments)
                .distinct()
                .prefetch_related(actor_prefetch("owner"))
            )
            context = audit_deck_context(
                payload,
                [control for control in controls if readable(control)],
                audit.progress,
                lang,
                readable=readable,
            )
        return deck_response(request, "audit", lang, context, audit)

    @action(detail=True, url_path="submission-archive")
    def submission_archive(self, request, pk):
        """The attestation PDF and the evidence it lists, as a ZIP."""
        pdf = self._posture_pdf(request, pk, "attestation")
        if pdf.status_code != status.HTTP_200_OK:
            return pdf

        audit = self.get_object()
        evidences = []
        role = report_reader_role(audit_reader_role(request.user, audit), "attestation")
        if is_field_visible_to(audit, "evidences", role):
            assessments, _ = scoped_requirement_assessments(audit, request.user)
            Status = RequirementAssignment.Status
            linked = "requirement_assessments"
            assignments = audit.requirement_assignments
            if audit_reader_role(request.user, audit) == "respondent":
                assignments = assignments.filter(
                    actor__in=Actor.get_all_for_user(request.user)
                )
            unsent = set(
                assignments.filter(status=Status.DRAFT).values_list(linked, flat=True)
            ) - set(
                assignments.filter(
                    status__in=[Status.SUBMITTED, Status.CLOSED]
                ).values_list(linked, flat=True)
            )
            evidences = ViewableFilter(request.user)(
                Evidence.objects.filter(
                    requirement_assessments__in=[
                        ra for ra in assessments if ra.id not in unsent
                    ]
                )
                .distinct()
                .prefetch_related("revisions")
                .order_by("name")
            )
        names = build_evidence_archive_names(evidences)
        index = []
        for evidence in evidences:
            link = evidence.last_revision and evidence.last_revision.link
            sources = [source for source in (names.get(evidence.id), link) if source]
            index.append(f"{evidence.name}: {', '.join(sources) or '-'}")

        temp_file = tempfile.NamedTemporaryFile(suffix=".zip")
        try:
            with zipfile.ZipFile(temp_file, "w") as zipf:
                zipf.writestr("attestation.pdf", pdf.content)
                if index:
                    zipf.writestr("evidences.txt", "\n".join(index))
                for evidence in evidences:
                    if evidence.id not in names:
                        continue
                    with (
                        default_storage.open(
                            evidence.last_revision.attachment.name
                        ) as attachment,
                        zipf.open(
                            f"evidences/{names[evidence.id]}", "w", force_zip64=True
                        ) as target,
                    ):
                        shutil.copyfileobj(attachment, target)
        except Exception as e:
            # The archive serves as proof: an incomplete one is worse than none.
            temp_file.close()
            logger.error("Submission archive failed", audit_id=str(audit.id), error=e)
            return Response(
                {"error": "submissionArchiveFailed"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        temp_file.seek(0)
        return FileResponse(
            temp_file,
            as_attachment=True,
            filename=f"{slugify(audit.name) or 'audit'}_submission.zip",
        )

    @action(detail=True, name="Get action plan CSV")
    def action_plan_csv(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        compliance_assessment = ComplianceAssessment.objects.get(id=pk)
        viewable = ViewableFilter(request.user)
        requirement_assessments = viewable(
            scoped_requirement_assessments(
                compliance_assessment, request.user, include_non_assessable=False
            )[0]
        )
        scoped_ids = {str(ra.id) for ra in requirement_assessments}
        queryset = (
            AppliedControl.objects.filter(
                requirement_assessments__in=requirement_assessments
            )
            .prefetch_related(
                "evidences__revisions",
                "task_templates",
                "requirement_assessments__task_templates",
            )
            .distinct()
        )
        queryset = viewable(queryset)

        # Use the same serializer to maintain consistency - to review
        serializer = ComplianceAssessmentActionPlanSerializer(
            queryset,
            many=True,
            context={"pk": pk, "with_tasks": True, "scoped_ra_ids": scoped_ids},
        )

        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="action_plan_{pk}.csv"'
        response.write("\ufeff")

        writer = csv.writer(response)

        writer.writerow(
            [
                "Name",
                "Description",
                "Observation",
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
                "Covered requirements",
                "Tasks",
                "Associated evidences",
                "Evidence attachments",
            ]
        )

        for item in serializer.data:
            writer.writerow(
                escape_csv_row(
                    [
                        item.get("name"),
                        item.get("description"),
                        item.get("observation"),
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
                            escape_excel_formula(ra.get("str"))
                            for ra in item.get("requirement_assessments") or []
                            if ra.get("id") in scoped_ids
                        ),
                        "\n".join(
                            escape_excel_formula(task.get("str"))
                            for task in viewable.serialized(
                                TaskTemplate, item.get("task_templates")
                            )
                        ),
                        "\n".join(
                            escape_excel_formula(evidence.get("str"))
                            for evidence in viewable.serialized(
                                Evidence, item.get("evidences")
                            )
                            if evidence.get("str")
                        ),
                        "\n".join(
                            escape_excel_formula(evidence.get("filename"))
                            for evidence in viewable.serialized(
                                Evidence, item.get("evidence_attachments")
                            )
                            if evidence.get("filename")
                        ),
                    ]
                )
            )

        return response

    @action(detail=True, name="Get action plan XLSX")
    def action_plan_xlsx(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

        compliance_assessment = ComplianceAssessment.objects.get(id=pk)
        viewable = ViewableFilter(request.user)
        requirement_assessments = viewable(
            scoped_requirement_assessments(
                compliance_assessment, request.user, include_non_assessable=False
            )[0]
        )
        scoped_ids = {str(ra.id) for ra in requirement_assessments}
        queryset = (
            AppliedControl.objects.filter(
                requirement_assessments__in=requirement_assessments
            )
            .prefetch_related(
                "evidences__revisions",
                "task_templates",
                "requirement_assessments__task_templates",
            )
            .distinct()
        )
        queryset = viewable(queryset)

        serializer = ComplianceAssessmentActionPlanSerializer(
            queryset,
            many=True,
            context={"pk": pk, "with_tasks": True, "scoped_ra_ids": scoped_ids},
        )

        entries = []
        for item in serializer.data:
            entry = {
                "name": item.get("name"),
                "description": item.get("description"),
                "observation": item.get("observation"),
                "category": item.get("category"),
                "csf_function": item.get("csf_function"),
                "priority": item.get("priority"),
                "status": item.get("status"),
                "progress": item.get("progress_field"),
                "eta": item.get("eta"),
                "expiry_date": item.get("expiry_date"),
                "effort": item.get("effort"),
                "impact": item.get("control_impact"),
                "cost": item.get("annual_cost"),
                "covered_requirements": "\n".join(
                    escape_excel_formula(ra.get("str"))
                    for ra in item.get("requirement_assessments") or []
                    if ra.get("id") in scoped_ids
                ),
                "tasks": "\n".join(
                    escape_excel_formula(task.get("str"))
                    for task in viewable.serialized(
                        TaskTemplate, item.get("task_templates")
                    )
                ),
                "associated_evidences": "\n".join(
                    escape_excel_formula(evidence.get("str"))
                    for evidence in viewable.serialized(Evidence, item.get("evidences"))
                    if evidence.get("str")
                ),
                "evidence_attachments": "\n".join(
                    escape_excel_formula(evidence.get("filename"))
                    for evidence in viewable.serialized(
                        Evidence, item.get("evidence_attachments")
                    )
                    if evidence.get("filename")
                ),
            }
            entries.append({k: sanitize_xlsx_value(v) for k, v in entry.items()})

        df = pd.DataFrame(entries)
        buffer = io.BytesIO()

        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False)
            worksheet = writer.sheets["Sheet1"]

            wrap_columns = [
                "name",
                "description",
                "observation",
                "covered_requirements",
                "tasks",
                "associated_evidences",
                "evidence_attachments",
            ]
            wrap_indices = [
                df.columns.get_loc(col) + 1 for col in wrap_columns if col in df.columns
            ]

            for col_idx in wrap_indices:
                for row_idx in range(2, len(df) + 2):
                    cell = worksheet.cell(row=row_idx, column=col_idx)
                    cell.alignment = Alignment(wrap_text=True)

            for idx, col in enumerate(df.columns):
                column_width = 20
                if col in wrap_columns:
                    column_width = 40
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=idx + 1).column_letter
                ].width = column_width

        buffer.seek(0)
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="action_plan_{pk}.xlsx"'
        )
        return response

    @action(detail=True, name="Get action plan PDF")
    def action_plan_pdf(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        if UUID(pk) in object_ids_view:
            context = {
                "to_do": list(),
                "in_progress": list(),
                "on_hold": list(),
                "active": list(),
                "deprecated": list(),
                "--": list(),
            }
            color_map = {
                "to_do": "#FFF8F0",
                "in_progress": "#392F5A",
                "on_hold": "#F4D06F",
                "active": "#9DD9D2",
                "deprecated": "#ff8811",
                "--": "#e5e7eb",
            }
            audit: ComplianceAssessment = self.get_object()
            assessments, _hidden = scoped_requirement_assessments(audit, request.user)
            viewable = ViewableFilter(request.user)
            scoped_ids = {ra.id for ra in viewable(assessments)}
            applied_controls = list(
                AppliedControl.objects.filter(requirement_assessments__in=scoped_ids)
                .distinct()
                .prefetch_related(
                    "requirement_assessments__requirement", actor_prefetch("owner")
                )
                .order_by("eta")
            )
            linked = {
                control.id: [
                    str(ra.requirement.display_short)
                    for ra in control.requirement_assessments.all()
                    if ra.id in scoped_ids
                ]
                for control in applied_controls
            }
            lang = request.user.preferences.get("lang") or "en"
            payload = action_plan_context(
                audit,
                applied_controls,
                lang,
                linked,
                tz=get_report_timezone(),
                readable=viewable.allows,
            )
            response = HttpResponse(
                render_pdf(localized_template("action_plan", lang), payload),
                content_type="application/pdf",
            )
            safe_name = slugify(audit.name) or "audit"
            response["Content-Disposition"] = (
                f'attachment; filename="{safe_name}_action_plan.pdf"'
            )
            return response
        else:
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

    @action(
        detail=True,
        methods=["post"],
        name="Send compliance assessment by mail to authors",
    )
    def mailing(self, request, pk):
        """Start the assignments, then notify.

        Delivery failures are reported, never a reason to withhold the work.
        """
        from core.utils import ensure_audit_assignment

        instance = self.get_object()
        # Representatives added after creation are otherwise unreachable: nothing else
        # wires an existing audit. The helper only ever fills a gap.
        ensure_audit_assignment(instance)

        if not instance.requirement_assignments.filter(actor__isnull=False).exists():
            return Response(
                {"started": 0, "warning": ["noAssigneeToNotify"]},
                status=status.HTTP_200_OK,
            )

        started = 0
        for assignment in instance.requirement_assignments.filter(
            status=RequirementAssignment.Status.DRAFT
        ):
            assignment.status = RequirementAssignment.Status.IN_PROGRESS
            assignment.save(update_fields=["status"])
            RequirementAssignmentEvent.objects.create(
                assignment=assignment,
                event_type=RequirementAssignment.Status.IN_PROGRESS,
                event_actor=request.user,
                folder=assignment.folder,
            )
            started += 1

        if not mailer.mailing_enabled():
            return Response({"started": started, "warning": ["noMailerConfigured"]})

        from core.tasks import notify_audit_assignees

        failed = notify_audit_assignees(instance)

        if failed:
            return Response(
                {
                    "started": started,
                    "failed": failed,
                    "warning": ["mailPartiallyFailed"],
                }
            )
        return Response({"results": "mail sent", "started": started})

    @action(detail=True, methods=["post"])
    def update_requirement(self, request, pk):
        compliance_assessment = get_object_or_404(self.get_queryset(), pk=pk)

        changeable_objects = RoleAssignment.get_changeable_object_ids(
            request.user, ComplianceAssessment
        )
        if compliance_assessment.id not in changeable_objects:
            return Response(status=status.HTTP_403_FORBIDDEN)
        if compliance_assessment.is_locked:
            return Response({"error": "auditLocked"}, status=status.HTTP_403_FORBIDDEN)
        try:
            urn = request.data.get("urn")
            result = request.data.get("result")
            observation = request.data.get("observation")
            score = request.data.get("score")
            status_value = request.data.get("status")

            if not all([urn, result]):
                return Response(
                    {"error": "urn and result are required fields"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # validate if result value is valid choice
            valid_results = [
                choice[0] for choice in RequirementAssessment.Result.choices
            ]
            if result not in valid_results:
                return Response(
                    {"error": f"invalid result value. Must be one of: {valid_results}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # validate if status value is valid choice
            if status_value is not None:
                valid_statuses = [
                    choice[0] for choice in RequirementAssessment.Status.choices
                ]
                if status_value not in valid_statuses:
                    return Response(
                        {
                            "error": f"invalid status value. Must be one of: {valid_statuses}"
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            # Find the requirement assessment first so we can validate score
            # against the per-RA resolved scale (Node override > CA bounds).
            requirement_assessment = (
                RequirementAssessment.objects.filter(
                    compliance_assessment=compliance_assessment, requirement__urn=urn
                )
                # The requirement is read below, and its framework carries the
                # result aggregation rule a recompute needs.
                .select_related("requirement__framework")
                .first()
            )

            if not requirement_assessment:
                return Response(
                    {"error": f"Requirement with urn {urn} not found"},
                    status=status.HTTP_404_NOT_FOUND,
                )

            # Effective override state for this write.
            override_raw = request.data.get("is_score_overridden")
            override_value = None
            if override_raw is not None and str(override_raw).strip() != "":
                token = str(override_raw).strip().lower()
                if isinstance(override_raw, bool):
                    override_value = override_raw
                elif token in ("true", "1", "yes", "on"):
                    override_value = True
                elif token in ("false", "0", "no", "off"):
                    override_value = False
                else:
                    return Response(
                        {"error": "is_score_overridden must be a boolean"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            score_overridden = (
                override_value
                if override_value is not None
                else requirement_assessment.is_score_overridden
            )
            was_overridden = requirement_assessment.is_score_overridden

            # Question-driven score is recompute-owned: ignore direct writes unless overridden.
            # Runs before validation so a round-tripped empty value doesn't trip int parse.
            score_ignored = (
                "score" in request.data
                and requirement_assessment.requirement.questions.exists()
                and not score_overridden
            )
            if score_ignored:
                score = None

            # validate if score value is within the resolved scale
            if score is not None:
                try:
                    score = int(score)
                except ValueError, TypeError:
                    return Response(
                        {"error": "Score must be a valid integer"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                resolved = requirement_assessment.get_resolved_scoring()
                resolved_min = resolved["min_score"]
                resolved_max = resolved["max_score"]
                if resolved_min is None or resolved_max is None:
                    return Response(
                        {
                            "error": "Cannot set score: scoring is not configured for this audit."
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if score < resolved_min or score > resolved_max:
                    return Response(
                        {
                            "error": (
                                f"Score must be between {resolved_min} and "
                                f"{resolved_max}"
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            # Update the requirement assessment
            requirement_assessment.result = result
            requirement_assessment.observation = observation

            # Update status if provided
            if status_value is not None:
                requirement_assessment.status = status_value

            # Persist the override flag when the request carries it.
            if override_value is not None:
                requirement_assessment.is_score_overridden = score_overridden

            # Update score and toggle is_scored accordingly
            if score is not None:
                requirement_assessment.score = score
                requirement_assessment.is_scored = True
            elif score is None and "score" in request.data and not score_ignored:
                # Explicitly setting score to null/empty
                requirement_assessment.score = None
                requirement_assessment.is_scored = False
            elif (
                score_overridden
                and requirement_assessment.requirement.questions.exists()
            ):
                # Override on, no score in request: keep is_scored in sync.
                requirement_assessment.is_scored = (
                    requirement_assessment.score is not None
                )

            # Save and (on unpin) recompute must commit or roll back together.
            with transaction.atomic():
                requirement_assessment.save()
                if (
                    was_overridden
                    and not score_overridden
                    and requirement_assessment.requirement.questions.exists()
                ):
                    requirement_assessment.compute_score_and_result()

            response_data = {
                "message": "Requirement updated successfully",
                "urn": urn,
                "result": requirement_assessment.result,
            }
            if score_ignored:
                response_data["score_ignored"] = (
                    "This requirement is question-driven: its score is computed "
                    "from the questionnaire answers, the provided value was ignored."
                )

            # Include status in response if it was updated
            if status_value is not None:
                response_data["status"] = status_value

            # Include score and is_scored in response if score was updated
            if score is not None:
                response_data["score"] = score
                response_data["is_scored"] = True
            elif score is None and "score" in request.data and not score_ignored:
                response_data["score"] = None
                response_data["is_scored"] = False

            if override_value is not None:
                response_data["is_score_overridden"] = score_overridden

            return Response(response_data, status=status.HTTP_200_OK)

        except RequirementAssessment.DoesNotExist:
            return Response(
                {"error": f"Requirement with urn {urn} not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except ValidationError:
            return Response(
                {"error": "invalid input provided"}, status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            logger.error("Unexpected error in update_requirement", error=e)
            return Response(
                {"error": "An unexpected error occurred"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def perform_create(self, serializer):
        """
        Create RequirementAssessment objects for the newly created ComplianceAssessment
        with optimized database operations for different scenarios.
        """
        baseline = serializer.validated_data.pop("baseline", None)
        if baseline and audit_reader_role(self.request.user, baseline) == "respondent":
            raise PermissionDenied
        create_applied_controls = serializer.validated_data.pop(
            "create_applied_controls_from_suggestions", False
        )
        reset_status = serializer.validated_data.pop("reset_status", False)

        with transaction.atomic():
            instance: ComplianceAssessment = serializer.save()
            instance.create_requirement_assessments(
                baseline, reset_status=reset_status, user=self.request.user
            )

            if baseline and baseline.framework != instance.framework:
                # Built here rather than above: it reads the whole mapping
                # graph, and most audits are created without a baseline.
                from core.mappings.engine import MappingEngine

                engine = MappingEngine()

                source_urn = baseline.framework.urn
                audit_from_results = engine.load_audit_fields(
                    baseline, self.request.user
                )
                dest_urn = serializer.validated_data["framework"].urn
                max_depth = get_mapping_max_depth()

                best_results, _ = engine.best_mapping_inferences(
                    audit_from_results,
                    source_urn,
                    dest_urn,
                    max_depth,
                    target_range=(instance.min_score, instance.max_score),
                    target_urns=engine.assessable_urns(instance.framework),
                )
                # Empty when no mapping path exists between the two
                # frameworks, which is a legitimate outcome: the audit is
                # created, just not pre-filled.
                inferences = best_results.get("requirement_assessments", {})
                if not inferences:
                    logger.warning(
                        "No mapping path between the baseline and the target framework",
                        source=source_urn,
                        dest=dest_urn,
                    )

                requirement_assessments_to_update: list[RequirementAssessment] = []

                target_requirement_assessments = RequirementAssessment.objects.filter(
                    compliance_assessment=instance,
                    requirement__urn__in=inferences,
                )

                for req in target_requirement_assessments:
                    source = inferences[req.requirement.urn]
                    for field in [
                        "result",
                        "status",
                        "observation",
                        "score",
                        "is_scored",
                        "documentation_score",
                        "mapping_inference",
                    ]:
                        if reset_status and field == "status":
                            continue
                        value = source.get(field)
                        if value is not None:
                            setattr(req, field, value)
                    requirement_assessments_to_update.append(req)

                # Bare bulk_update on purpose: these rows were just
                # bulk_created here, so an "updated" event per requirement
                # would fire runs for rows that never announced their creation.
                RequirementAssessment.objects.bulk_update(
                    requirement_assessments_to_update,
                    [
                        "result",
                        "status",
                        "observation",
                        "score",
                        "is_scored",
                        "documentation_score",
                        "mapping_inference",
                    ],
                    batch_size=500,
                )

                for ra in requirement_assessments_to_update:
                    if inferences[ra.requirement.urn].get("applied_controls"):
                        ra.applied_controls.add(
                            *[
                                control
                                for control in inferences[ra.requirement.urn][
                                    "applied_controls"
                                ]
                            ]
                        )
                    if inferences[ra.requirement.urn].get("evidences"):
                        ra.evidences.add(
                            *[
                                evidence
                                for evidence in inferences[ra.requirement.urn][
                                    "evidences"
                                ]
                            ]
                        )
                    if inferences[ra.requirement.urn].get("security_exceptions"):
                        ra.security_exceptions.add(
                            *[
                                exception
                                for exception in inferences[ra.requirement.urn][
                                    "security_exceptions"
                                ]
                            ]
                        )

            # Align is_scored on requirement assessments with the audit's scoring_enabled.
            # Runs after baseline copy and mapping-inference bulk_update, both of which can
            # overwrite is_scored with values from the source audit.
            assessable_ras = RequirementAssessment.objects.filter(
                compliance_assessment=instance,
                requirement__assessable=True,
            ).exclude(
                result=RequirementAssessment.Result.NOT_APPLICABLE,
            )
            if instance.scoring_enabled:
                # Question RAs are scored only where the recompute committed a
                # score (a baseline copy), as when scoring is turned on.
                manual_ras = assessable_ras.exclude(
                    requirement__questions__isnull=False
                )
                question_ras = assessable_ras.filter(
                    requirement__questions__isnull=False
                )
                manual_ras.update(is_scored=True)
                question_ras.filter(score__isnull=False).update(is_scored=True)
                question_ras.filter(score__isnull=True).update(is_scored=False)
                # Seed missing scores at the RA's resolved min (Node override
                # if present, CA min otherwise) so overridden ranges like
                # 2..5 don't start below their valid floor.
                ras_to_init = list(
                    manual_ras.filter(score__isnull=True).select_related("requirement")
                )
                ca_min = instance.min_score if instance.min_score is not None else 0
                for ra in ras_to_init:
                    ra.score = (
                        ra.requirement.min_score
                        if ra.requirement.min_score is not None
                        else ca_min
                    )
                if ras_to_init:
                    RequirementAssessment.objects.bulk_update(ras_to_init, ["score"])
            else:
                assessable_ras.update(is_scored=False)

            # Handle applied controls creation
            if create_applied_controls:
                # Prefetch all requirement assessments with their suggestions
                assessments = instance.requirement_assessments.all().prefetch_related(
                    "requirement__reference_controls"
                )

                # Create applied controls in bulk for each assessment
                for requirement_assessment in assessments:
                    requirement_assessment.create_applied_controls_from_suggestions()

            # For dynamic frameworks, reconcile manual IGs with the answer-driven
            # calc once RAs (and any baseline-copied answers) exist. Baseline copy
            # uses bulk_create which bypasses Answer.save(), so the deferred IG
            # hook never fires — run it explicitly here.
            if instance.framework and instance.framework.is_dynamic():
                from core.utils import update_selected_implementation_groups

                update_selected_implementation_groups(instance)

    def perform_update(self, serializer):
        compliance_assessment = serializer.save()
        if compliance_assessment.show_documentation_score:
            ras_to_init = list(
                RequirementAssessment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    is_scored=True,
                    documentation_score__isnull=True,
                ).select_related("requirement")
            )
            ca_min = (
                compliance_assessment.min_score
                if compliance_assessment.min_score is not None
                else 0
            )
            for ra in ras_to_init:
                ra.documentation_score = (
                    ra.requirement.min_score
                    if ra.requirement.min_score is not None
                    else ca_min
                )
            if ras_to_init:
                bulk_update_with_log(
                    RequirementAssessment, ras_to_init, ["documentation_score"]
                )

    @action(detail=False, name="Compliance assessments per status")
    def per_status(self, request):
        data = assessment_per_status(request.user, ComplianceAssessment)
        return Response({"results": data})

    @action(detail=False, methods=["get"])
    def quality_check(self, request):
        """
        Returns the quality check of every compliance assessment
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        compliance_assessments = ComplianceAssessment.objects.filter(
            id__in=viewable_objects
        ).exclude(folder_id__in=get_respondent_scoped_folder_ids(request.user))
        keep = linked_findings_filter(request.user)
        res = [
            {"id": a.id, "name": a.name, "quality_check": keep(a.quality_check())}
            for a in compliance_assessments
        ]
        return Response({"results": res})

    @action(detail=True, methods=["get"])
    def global_score(self, request, pk):
        """Returns the global score of the compliance assessment"""
        compliance_assessment = self.get_object()
        if audit_reader_role(request.user, compliance_assessment) == "respondent":
            ras, _hidden = scoped_requirement_assessments(
                compliance_assessment, request.user, include_non_assessable=False
            )
            scores = compliance_assessment.get_global_score(ras)
            total_max_score = compliance_assessment.get_total_max_score(ras)
            show_score = bool(visible_layers(compliance_assessment, "respondent"))
            if not is_field_visible_to(
                compliance_assessment, "documentation_score", "respondent"
            ):
                scores["documentation_score"] = None
                scores["maturity_score"] = scores["implementation_score"]
            if not show_score:
                scores["implementation_score"] = scores["maturity_score"] = -1
        else:
            scores = compliance_assessment.get_global_score()
            total_max_score = compliance_assessment.get_total_max_score()
        # The audit's own copy is the only source of labels (the framework's are
        # copied once, at creation); an empty list means no labels.
        scores_definition = compliance_assessment.get_scale_levels() or []
        return Response(
            {
                **scores,
                "max_score": compliance_assessment.max_score,
                "min_score": compliance_assessment.min_score,
                "total_max_score": total_max_score,
                "scores_definition": scores_definition,
                "score_scale_preset": compliance_assessment.score_scale_preset,
                "framework": str(compliance_assessment.framework_id),
                "scoring_enabled": compliance_assessment.scoring_enabled,
                "show_documentation_score": compliance_assessment.show_documentation_score,
                "score_calculation_method": compliance_assessment.score_calculation_method,
                "target_score": compliance_assessment.target_score,
                "anchor_na_to_target": compliance_assessment.anchor_na_to_target,
            }
        )

    @action(detail=True, methods=["get"], url_path="quality_check")
    def quality_check_detail(self, request, pk):
        """
        Returns the quality check of a specific assessment
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        if UUID(pk) in viewable_objects:
            compliance_assessment = self.get_object()
            return Response(
                linked_findings_filter(request.user)(
                    compliance_assessment.quality_check()
                )
            )
        else:
            return Response(status=status.HTTP_403_FORBIDDEN)

    @action(detail=True, methods=["get"], url_path="auditor_preread")
    def auditor_preread(self, request, pk):
        """Experimental: what a certification auditor will ask per requirement."""
        from core.auditor_preread import auditor_preread

        audit = self.get_object()
        # Preparation work: respondents who only answer the audit do not see it.
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="view_auditpreparation"),
            folder=audit.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        return Response(
            auditor_preread(audit, request.user, request.query_params.get("guide"))
        )

    @action(detail=True, methods=["post"], url_path="auditor_preread/pair")
    def auditor_preread_pair(self, request, pk):
        """Experimental: mark an evidence as answering one auditor request."""
        from core.auditor_preread import pair_request

        audit = self.get_object()
        # Pairing is preparation work; attaching the evidence to the
        # requirement on the way also edits the requirement.
        needed = ["change_auditpreparation"]
        if request.data.get("attach") and not request.data.get("remove"):
            if audit.is_locked:
                return Response(
                    {"error": "auditLocked"}, status=status.HTTP_403_FORBIDDEN
                )
            needed.append("change_requirementassessment")
        if not all(
            RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename=codename),
                folder=audit.folder,
            )
            for codename in needed
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        from django.core.exceptions import ValidationError as DjangoValidationError

        try:
            error = pair_request(
                audit, request.user, request.data, request.data.get("guide")
            )
        except DjangoValidationError, ValueError:  # an id that is not a UUID
            error = "invalidField"
        if error:
            return Response({"error": error}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="auditor_preread/preparation")
    def auditor_preread_preparation(self, request, pk):
        """Experimental: store one decision of this audit's preparation."""
        from core.auditor_preread import update_preparation

        audit = self.get_object()
        exists = hasattr(audit, "preparation")
        needed = ["change_auditpreparation"] + (
            [] if exists else ["add_auditpreparation"]
        )
        if not all(
            RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename=codename),
                folder=audit.folder,
            )
            for codename in needed
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        error = update_preparation(audit, request.user, request.data)
        if error:
            return Response({"error": error}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"], url_path="auditor_preread_audits")
    def auditor_preread_audits(self, request):
        """Experimental: audits an audit guide applies to, or is offered for, by framework."""
        from core.auditor_preread import SUGGEST_COVERAGE, resolve_guide

        # Only audits whose pre-read the user may open (analyst and up).
        perm = Permission.objects.get(codename="view_auditpreparation")
        allowed = {}
        audits = [
            a
            for a in self.get_queryset().select_related(
                "framework", "folder", "perimeter"
            )
            if allowed.setdefault(
                a.folder_id,
                RoleAssignment.is_access_allowed(
                    user=request.user, perm=perm, folder=a.folder
                ),
            )
        ]
        # A guide saved on the preparation ("apply anyway") wins over the
        # framework's own match; each pair is resolved once.
        saved = dict(
            AuditPreparation.objects.filter(
                compliance_assessment__in=[a.id for a in audits]
            )
            .exclude(guide="")
            .values_list("compliance_assessment_id", "guide")
        )
        fits = {}
        for a in audits:
            if a.framework and (key := (a.framework_id, saved.get(a.id))) not in fits:
                fits[key] = resolve_guide(a.framework, key[1])
        rows = [
            {
                "id": a.id,
                "name": a.name,
                "status": a.status,
                "framework": a.framework.name,
                "folder": {"str": str(a.folder)} if a.folder else None,
                "perimeter": {"id": str(a.perimeter_id), "str": str(a.perimeter)}
                if a.perimeter
                else None,
                "exact": fit["exact"],
                "coverage": round(fit["coverage"], 3),
                "applies": fit["applies"],
            }
            for a in audits
            if (fit := fits.get((a.framework_id, saved.get(a.id))))
            and (fit["applies"] or fit["coverage"] >= SUGGEST_COVERAGE)
        ]
        # Masked like the audit list: no label for a perimeter the user cannot view.
        fields = {"perimeter": Perimeter}
        return Response(
            self._filter_related_fields(
                rows, fields, self._get_accessible_ids_map(set(fields.values()))
            )
        )

    @action(detail=True, methods=["get"])
    def tree(self, request, pk):
        compliance_assessment = self.get_object()
        _framework = compliance_assessment.framework
        requirement_assessments = list(
            compliance_assessment.get_requirement_assessments(
                include_non_assessable=True,
                lightweight=True,
                skip_ig_filter=True,
            )
        )
        # Auditee filtering: scope to assigned requirements only
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )
            requirement_assessments = [
                ra for ra in requirement_assessments if ra.id in ra_ids
            ]

        requirement_nodes = list(
            RequirementNode.objects.filter(framework=_framework)
            .select_related("framework")
            .prefetch_related(
                "reference_controls", "threats", "questions", "questions__choices"
            )
            .all(),
        )
        nodes_by_urn = {node.urn: node for node in requirement_nodes}
        for node in requirement_nodes:
            parent = nodes_by_urn.get(node.parent_urn)
            if parent:
                node._parent_requirement_obj = parent
        for ra in requirement_assessments:
            req = getattr(ra, "requirement", None)
            if req:
                parent = nodes_by_urn.get(req.parent_urn)
                if parent:
                    req._parent_requirement_obj = parent

        tree = get_sorted_requirement_nodes(
            requirement_nodes,
            requirement_assessments,
            compliance_assessment.max_score
            if compliance_assessment.max_score is not None
            else _framework.max_score,
            compliance_assessment.min_score
            if compliance_assessment.min_score is not None
            else _framework.min_score,
        )
        implementation_groups = compliance_assessment.selected_implementation_groups
        if (
            compliance_assessment.framework.is_dynamic()
            and not compliance_assessment.selected_implementation_groups
        ):
            implementation_groups = None
        tree = filter_graph_by_implementation_groups(tree, implementation_groups)
        annotate_tree_with_aggregated_scores(tree, compliance_assessment)
        annotate_tree_with_coverage(tree, compliance_assessment)
        redact_requirement_tree(
            tree,
            compliance_assessment,
            audit_reader_role(request.user, compliance_assessment),
        )
        return Response(tree)

    @action(detail=True, methods=["get"])
    def combined_tree(self, request, pk):
        """Requirement tree with domain-tree inheritance applied as an overlay.

        Same shape as ``tree`` but each node also carries an ``inheritance``
        key when an ancestor audit (same framework, up the Folder tree) covers
        that requirement. The overlay holds the effective result/score, the
        winning source audit, and the full inheritance path. The combination
        strategy is the org-wide ``audit_tree_aggregation_strategy`` setting;
        when it is ``none`` the overlay map is empty and this behaves like
        ``tree``.
        """
        from core.audit_inheritance import (
            build_overlay_map,
            make_overlay_redactor,
            redact_overlay,
        )

        compliance_assessment = self.get_object()
        _framework = compliance_assessment.framework
        requirement_assessments = list(
            compliance_assessment.get_requirement_assessments(
                include_non_assessable=True,
                lightweight=True,
                skip_ig_filter=True,
            )
        )
        requirement_nodes = list(
            RequirementNode.objects.filter(framework=_framework)
            .select_related("framework")
            .prefetch_related(
                "reference_controls", "threats", "questions", "questions__choices"
            )
            .all(),
        )
        nodes_by_urn = {node.urn: node for node in requirement_nodes}
        for node in requirement_nodes:
            parent = nodes_by_urn.get(node.parent_urn)
            if parent:
                node._parent_requirement_obj = parent
        for ra in requirement_assessments:
            req = getattr(ra, "requirement", None)
            if req:
                parent = nodes_by_urn.get(req.parent_urn)
                if parent:
                    req._parent_requirement_obj = parent

        tree = get_sorted_requirement_nodes(
            requirement_nodes,
            requirement_assessments,
            compliance_assessment.max_score
            if compliance_assessment.max_score is not None
            else _framework.max_score,
            compliance_assessment.min_score
            if compliance_assessment.min_score is not None
            else _framework.min_score,
        )
        implementation_groups = compliance_assessment.selected_implementation_groups
        if (
            compliance_assessment.framework.is_dynamic()
            and not compliance_assessment.selected_implementation_groups
        ):
            implementation_groups = None
        tree = filter_graph_by_implementation_groups(tree, implementation_groups)
        annotate_tree_with_aggregated_scores(tree, compliance_assessment)
        annotate_tree_with_coverage(tree, compliance_assessment)

        viewable_ca_ids = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        # Same per-CA field visibility as the report: hidden verdicts never
        # take part in the selection, hidden values are redacted from the
        # result, each for the viewer's role on the audit it came from.
        hidden_for_ca = make_overlay_redactor(
            [compliance_assessment],
            get_respondent_scoped_folder_ids(request.user),
            viewable_ca_ids=viewable_ca_ids,
        )
        result = build_overlay_map(
            compliance_assessment,
            viewable_ca_ids=viewable_ca_ids,
            hidden_for_ca=hidden_for_ca,
        )
        overlay = result["overlay"]
        target_ca_id = str(compliance_assessment.id)

        def attach(nodes: dict):
            for req_id, node in nodes.items():
                ov = overlay.get(str(req_id))
                if ov is not None:
                    node["inheritance"] = redact_overlay(
                        ov, target_ca_id, hidden_for_ca
                    )
                children = node.get("children")
                if children:
                    attach(children)

        attach(tree)

        return Response(
            {
                "tree": tree,
                "strategy": result["strategy"],
                "ancestors": result["ancestors"],
                "canonical_scale": result["canonical_scale"],
            }
        )

    @action(detail=True, methods=["get"])
    def soa(self, request, pk):
        """Returns the requirement tree enriched with applied controls and
        optionally linked risk scenarios, for Statement of Applicability generation."""
        compliance_assessment = self.get_object()
        _framework = compliance_assessment.framework

        # Build the base tree (same as tree() endpoint)
        requirement_assessments = list(
            compliance_assessment.get_requirement_assessments(
                include_non_assessable=True
            )
        )
        # Auditee filtering: scope to assigned requirements only
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )
            requirement_assessments = [
                ra for ra in requirement_assessments if ra.id in ra_ids
            ]

        requirement_nodes = list(
            RequirementNode.objects.filter(framework=_framework)
            .select_related("framework")
            .prefetch_related("reference_controls", "threats", "questions__choices")
            .all(),
        )
        tree = get_sorted_requirement_nodes(
            requirement_nodes,
            requirement_assessments,
            compliance_assessment.max_score
            if compliance_assessment.max_score is not None
            else _framework.max_score,
            compliance_assessment.min_score
            if compliance_assessment.min_score is not None
            else _framework.min_score,
        )
        # Filter by implementation groups from the report selection page (if provided),
        # otherwise fall back to the compliance assessment's own selected groups.
        requested_groups_param = request.query_params.get("implementation_groups", "")
        requested_groups = {
            g.strip() for g in requested_groups_param.split(",") if g.strip()
        }
        if requested_groups:
            effective_groups = requested_groups
        else:
            effective_groups = compliance_assessment.selected_implementation_groups
        tree = filter_graph_by_implementation_groups(tree, effective_groups)
        annotate_tree_with_aggregated_scores(tree, compliance_assessment)

        # Build ra_id → RequirementAssessment lookup with prefetched applied_controls
        viewable = ViewableFilter(request.user)
        ras = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment
        ).prefetch_related(
            Prefetch(
                "applied_controls",
                queryset=AppliedControl.objects.filter(
                    id__in=RoleAssignment.get_viewable_object_ids(
                        request.user, AppliedControl
                    )
                ),
            )
        )
        ra_lookup = {str(ra.id): ra for ra in ras}

        # Collect all applied control IDs
        ac_ids = set()
        for ra in ras:
            for ac in ra.applied_controls.all():
                ac_ids.add(ac.id)

        # Optionally fetch risk scenarios linked through applied controls
        ac_to_risk_scenarios = None
        risk_assessment_ids_param = request.query_params.get("risk_assessment_ids", "")
        risk_assessment_ids = [
            uid.strip() for uid in risk_assessment_ids_param.split(",") if uid.strip()
        ]

        # Filter risk assessment IDs by IAM boundaries before any use
        if risk_assessment_ids:
            viewable_ra_ids = RoleAssignment.get_viewable_object_ids(
                request.user, RiskAssessment
            )
            risk_assessment_ids = [
                uid
                for uid in risk_assessment_ids
                if uid in {str(i) for i in viewable_ra_ids}
            ]

        risk_assessment_names = list(
            RiskAssessment.objects.filter(id__in=risk_assessment_ids).values_list(
                "name", flat=True
            )
        )
        if risk_assessment_ids and ac_ids:
            risk_scenarios = (
                RiskScenario.objects.filter(
                    Q(applied_controls__id__in=ac_ids)
                    | Q(existing_applied_controls__id__in=ac_ids),
                    risk_assessment__id__in=risk_assessment_ids,
                )
                .select_related("risk_assessment")
                .prefetch_related(
                    "threats", "assets", "applied_controls", "existing_applied_controls"
                )
                .distinct()
            )

            ac_to_risk_scenarios = defaultdict(list)
            for rs in risk_scenarios:
                rs_data = {
                    "id": str(rs.id),
                    "name": rs.name,
                    "ref_id": rs.ref_id or "",
                    "treatment": rs.treatment,
                    "residual_level": rs.residual_level,
                    "threats": [
                        {"id": str(t.id), "name": t.name}
                        for t in viewable(rs.threats.all())
                    ],
                    "assets": [
                        {"id": str(a.id), "name": a.name}
                        for a in viewable(rs.assets.all())
                    ],
                }
                for ac in rs.applied_controls.all():
                    if ac.id in ac_ids:
                        ac_to_risk_scenarios[str(ac.id)].append(rs_data)
                for ac in rs.existing_applied_controls.all():
                    if ac.id in ac_ids:
                        ac_to_risk_scenarios[str(ac.id)].append(rs_data)

        tree = enrich_tree_for_soa(tree, ra_lookup, ac_to_risk_scenarios)

        # Build additional controls section: controls from risk scenarios,
        # grouped by control with linked risk scenario details.
        additional_controls = []
        if risk_assessment_ids:
            all_risk_scenarios = (
                RiskScenario.objects.filter(
                    risk_assessment__id__in=risk_assessment_ids,
                )
                .select_related("risk_assessment", "risk_assessment__risk_matrix")
                .prefetch_related(
                    "threats",
                    "applied_controls",
                    "applied_controls__reference_control",
                    "existing_applied_controls",
                    "existing_applied_controls__reference_control",
                )
                .distinct()
            )

            controls_map = {}
            for rs in all_risk_scenarios:
                rs_data = {
                    "id": str(rs.id),
                    "name": rs.name,
                    "ref_id": rs.ref_id or "",
                    "treatment": rs.treatment,
                    "current_risk": rs.get_current_risk(),
                    "residual_risk": rs.get_residual_risk(),
                }
                for ac in viewable(
                    list(rs.applied_controls.all())
                    + list(rs.existing_applied_controls.all())
                ):
                    ac_key = str(ac.id)
                    if ac_key not in controls_map:
                        rc = ac.reference_control
                        controls_map[ac_key] = {
                            "id": ac_key,
                            "name": ac.name,
                            "description": ac.description or "",
                            "ref_id": ac.ref_id or "",
                            "status": ac.status,
                            "category": ac.category or "",
                            "observation": ac.observation or "",
                            "reference_control": {
                                "ref_id": rc.ref_id or "",
                                "name": get_referential_translation(rc, "name") or "",
                                "description": get_referential_translation(
                                    rc, "description"
                                )
                                or "",
                            }
                            if rc
                            else None,
                            "risk_scenarios": {},
                        }
                    controls_map[ac_key]["risk_scenarios"][rs_data["id"]] = rs_data

            for ac_data in controls_map.values():
                ac_data["risk_scenarios"] = list(ac_data["risk_scenarios"].values())

            def _sort_key(ac):
                ref_id = (
                    (ac.get("reference_control") or {}).get("ref_id")
                    or ac.get("ref_id")
                    or ""
                )
                if not ref_id:
                    return (1, [])
                return (
                    0,
                    [
                        (0, int(p)) if p.isdigit() else (1, p.lower())
                        for p in re.split(r"(\d+)", ref_id)
                        if p
                    ],
                )

            additional_controls = sorted(controls_map.values(), key=_sort_key)

        client_settings = None
        if apps.is_installed("enterprise_core"):
            client_settings = apps.get_model(
                "enterprise_core", "ClientSettings"
            ).objects.first()
        organization = client_settings.name if client_settings else ""

        export_format = request.query_params.get("export")
        lang = request.user.preferences.get("lang") or "en"
        include_controls = request.query_params.get("include_controls") != "false"
        include_metadata = request.query_params.get("include_metadata") != "false"
        extract = request.query_params.get("extract") == "true"
        if export_format and (
            request.query_params.get("include_descriptions") == "false"
        ):
            drop_soa_descriptions(tree, additional_controls)
        # The audit's name is metadata too: without it, keep it out of the filename.
        filename = "soa"
        if extract:
            filename = "soa_public_extract"
        elif include_metadata:
            filename = f"soa_{slugify(compliance_assessment.name) or 'audit'}"
        if extract and export_format not in ("pdf", "xlsx"):
            return Response(
                {"error": "The public extract is exported as PDF or XLSX."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if export_format == "pdf" or (extract and export_format == "xlsx"):
            standard = get_referential_translation(_framework, "name", lang)
            if extract:
                # Published as is: only what the user typed, no audit metadata.
                typed = {
                    k: request.query_params.get(k, "").strip()[:500]
                    for k in (
                        "organization",
                        "standard",
                        "scope",
                        "version",
                        "certificate",
                        "contact",
                    )
                }
                # A cleared field stays out of the header; the intro still names the standard.
                standard = typed["standard"] or standard
                details = typed
                # The logo is the configured client's: keep it only on that client's extract.
                if typed["organization"] != organization:
                    client_settings = None
                organization = typed["organization"]
            else:
                details = {"organization": organization, "standard": standard}
                if include_metadata:
                    details |= {
                        "audit": compliance_assessment.name,
                        "perimeter": str(compliance_assessment.perimeter or ""),
                        "version": compliance_assessment.version,
                        "groups": ", ".join(sorted(effective_groups or [])),
                        "risk_assessments": ", ".join(risk_assessment_names),
                        "date": timezone.now()
                        .astimezone(get_report_timezone())
                        .strftime("%Y-%m-%d"),
                    }
            document = soa_document(
                tree,
                standard,
                lang,
                extract=extract,
                include_controls=include_controls,
                details=details,
                additional_controls=additional_controls,
            )
            if export_format == "xlsx":
                response = HttpResponse(
                    soa_extract_xlsx(document),
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            else:
                response = HttpResponse(
                    render_soa_pdf(document, organization, client_settings),
                    content_type="application/pdf",
                )
            response["Content-Disposition"] = (
                f'attachment; filename="{filename}.{export_format}"'
            )
            return response

        if export_format in ("xlsx", "csv", "md"):
            rows = soa_rows(tree, lang, include_controls)
            # Same second table as the page. CSV holds one table, so it has rows only.
            sections = {}
            if include_controls and additional_controls:
                sections[soa_labels(lang)["additional"]] = soa_additional_rows(
                    additional_controls, lang
                )
            if export_format == "md":
                title = "Statement of Applicability"
                metadata = {"Framework": _framework.name}
                if include_metadata:
                    title += f": {compliance_assessment.name}"
                    metadata |= {
                        "Implementation groups": ", ".join(
                            sorted(effective_groups or [])
                        ),
                        "Risk assessments": ", ".join(risk_assessment_names),
                    }
                response = HttpResponse(
                    soa_markdown(rows, title, metadata, sections),
                    content_type="text/markdown; charset=utf-8",
                )
                response["Content-Disposition"] = (
                    f'attachment; filename="{filename}.md"'
                )
                return response

            # user-editable text: a leading = + - @ must not become a formula
            def escaped(table):
                return [
                    {k: escape_excel_formula(v) for k, v in r.items()} for r in table
                ]

            rows = escaped(rows)
            if export_format == "csv":
                response = HttpResponse(content_type="text/csv; charset=utf-8")
                response["Content-Disposition"] = (
                    f'attachment; filename="{filename}.csv"'
                )
                response.write("\ufeff")  # BOM: Excel needs it to detect UTF-8
                writer = csv.DictWriter(
                    response, fieldnames=soa_columns(lang, include_controls)
                )
                writer.writeheader()
                writer.writerows(rows)
                return response
            return create_xlsx_response(
                rows,
                f"{filename}.xlsx",
                wrap_columns=list(rows[0])[1:] if rows else [],
                extra_sheets={k: escaped(v) for k, v in sections.items()},
            )

        return Response(
            {
                "tree": tree,
                "additional_controls": additional_controls,
                "metadata": {
                    "organization": organization,
                    "compliance_assessment": {
                        "id": str(compliance_assessment.id),
                        "name": compliance_assessment.name,
                        "version": compliance_assessment.version,
                        "status": compliance_assessment.status,
                        "perimeter": str(compliance_assessment.perimeter)
                        if compliance_assessment.perimeter
                        else None,
                    },
                    "framework": {
                        "id": str(_framework.id),
                        "name": _framework.name,
                        "ref_id": _framework.ref_id or "",
                        "implementation_groups_definition": _framework.get_implementation_groups_definition_translated(),
                    },
                    "risk_assessments": risk_assessment_names,
                    "selected_implementation_groups": list(effective_groups)
                    if effective_groups
                    else None,
                },
            }
        )

    @action(detail=True, methods=["get"])
    def requirements_list(self, request, pk):
        """Returns the list of requirement assessments for the different audit modes"""
        assessable = str(
            self.request.query_params.get("assessable", "false")
        ).lower() in {"true", "1", "yes"}
        compliance_assessment = self.get_object()
        requirement_assessments_objects = list(
            compliance_assessment.get_requirement_assessments(
                include_non_assessable=not assessable
            )
        )
        # Auditee filtering: scope to assigned requirements only
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )
            requirement_assessments_objects = [
                ra for ra in requirement_assessments_objects if ra.id in ra_ids
            ]

        # CEL visibility filtering: exclude requirements hidden by visibility_expression
        from core.cel_service import build_cel_context

        _ctx, hidden_urns = build_cel_context(compliance_assessment)
        if hidden_urns:
            requirement_assessments_objects = [
                ra
                for ra in requirement_assessments_objects
                if ra.requirement.urn not in hidden_urns
            ]

        requirements_objects = list(
            RequirementNode.objects.filter(framework=compliance_assessment.framework)
            .select_related("framework")
            .prefetch_related(
                "reference_controls", "threats", "questions", "questions__choices"
            )
            .order_by(F("order_id").asc(nulls_last=True))
        )

        # Also filter the requirements tree to exclude hidden nodes
        if hidden_urns:
            requirements_objects = [
                n for n in requirements_objects if n.urn not in hidden_urns
            ]

        nodes_by_urn = {node.urn: node for node in requirements_objects}
        for node in requirements_objects:
            parent = nodes_by_urn.get(node.parent_urn)
            if parent:
                node._parent_requirement_obj = parent
        for ra in requirement_assessments_objects:
            req = getattr(ra, "requirement", None)
            if req:
                parent = nodes_by_urn.get(req.parent_urn)
                if parent:
                    req._parent_requirement_obj = parent
        # Viewer role: respondent unless the user holds the full auditor view
        # (view_compliance_assessment_full) on the CA's folder.
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        is_respondent = bool(
            respondent_folders and compliance_assessment.folder_id in respondent_folders
        )
        viewer_role = "respondent" if is_respondent else "auditor"
        # Respondents can no longer change these.
        submitted_ids = (
            list(
                compliance_assessment.requirement_assessments.filter(
                    id__in=[ra.id for ra in requirement_assessments_objects],
                    assignments__status__in=["submitted", "closed"],
                )
                .values_list("id", flat=True)
                .distinct()
            )
            if is_respondent
            else []
        )

        requirement_assessments = requirement_assessments_payload(
            self, requirement_assessments_objects, viewer_role
        )
        requirements = redact_requirements(
            RequirementNodeReadSerializer(requirements_objects, many=True).data,
            compliance_assessment,
            viewer_role,
        )
        requirements_list = {
            "requirements": requirements,
            "requirement_assessments": requirement_assessments,
            "viewer_role": viewer_role,
            "submitted_ids": submitted_ids,
        }
        return Response(requirements_list, status=status.HTTP_200_OK)

    @action(detail=True)
    def export(self, request, pk):
        def sanitize_filename(name):
            return regex.sub(r"[^\p{L}\p{N}\p{M}\-_.]+", "_", name)

        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        if UUID(pk) in object_ids_view:
            compliance_assessment = self.get_object()
            if not RoleAssignment.is_access_allowed(
                request.user,
                Permission.objects.get(codename="view_compliance_assessment_full"),
                compliance_assessment.folder,
            ):
                return Response(
                    {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
                )
            (index_content, evidences, archive_names) = generate_html(
                compliance_assessment, request.user
            )
            zip_name = f"{sanitize_filename(compliance_assessment.name)}-{sanitize_filename(compliance_assessment.framework.name)}-{datetime.now():%Y-%m-%d-%H-%M}.zip"

            # Create temporary file that will be automatically deleted
            temp_file = tempfile.NamedTemporaryFile(delete=True, suffix=".zip")

            digests = {}
            issues = []
            try:
                with zipfile.ZipFile(temp_file, "w") as zipf:
                    for evidence in evidences:
                        # last_revision re-queries; omit one file rather than abort.
                        entry_name = archive_names.get(evidence.id)
                        revision = evidence.last_revision
                        if not revision or not revision.attachment:
                            continue
                        label = " ".join(evidence.name.split())
                        if not entry_name:
                            issues.append(f"File missing from storage: {label}")
                            continue
                        try:
                            with default_storage.open(
                                revision.attachment.name
                            ) as attachment_file:
                                content = attachment_file.read()
                        except Exception:
                            logger.warning(
                                "evidence file unreadable, omitted from archive",
                                evidence_id=evidence.id,
                            )
                            issues.append(f"File unreadable: {label}")
                            continue
                        name = f"evidences/{entry_name}"
                        zipf.writestr(name, content)
                        digests[name] = hashlib.sha256(content).hexdigest()
                        if revision.attachment_hash not in (None, "", digests[name]):
                            issues.append(
                                f"File changed since its upload: {name} "
                                f"(SHA-256 at upload: {revision.attachment_hash})"
                            )
                    zipf.writestr("index.html", index_content)
                    digests["index.html"] = hashlib.sha256(
                        index_content.encode()
                    ).hexdigest()
                    seal = seal_archive(zipf, digests, issues)

                # Seek to beginning for reading
                temp_file.seek(0)

                # Create response - FileResponse will handle closing the temp_file
                response = FileResponse(
                    temp_file, as_attachment=True, filename=zip_name
                )
                # Picked up by the export audit log.
                response.archive_sha256 = seal
                return response

            except Exception:
                # Clean up on error
                temp_file.close()
                raise

        else:
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )

    @action(detail=False, methods=["get"])
    def recap(self, request):
        # list[{"donut_data": {...}, "global_score": {...}, **compliance_assessment_data}]
        recap_data: list[dict[str, Any]] = []

        compliance_assessments = (
            self.get_queryset_minimalistic()
            .exclude(folder_id__in=get_respondent_scoped_folder_ids(request.user))
            .select_related("folder", "framework")
            .prefetch_related(
                Prefetch(
                    "requirement_assessments",
                    queryset=RequirementAssessment.objects.filter(
                        requirement__assessable=True
                    ).select_related("requirement"),
                )
            )
            .order_by(Lower("folder__name"), Lower("name"))
        )

        for compliance_assessment in compliance_assessments:
            requirement_assessments = list(
                compliance_assessment.requirement_assessments.all()
            )

            donut_data = compliance_assessment.get_donut_data(requirement_assessments)
            global_score = compliance_assessment.get_global_score(
                requirement_assessments
            )

            compliance_assessment_data = {
                "id": str(compliance_assessment.id),
                "name": compliance_assessment.name,
                "folder": {
                    "id": str(compliance_assessment.folder.pk),
                    "name": compliance_assessment.folder.name,
                },
                "framework": {"str": str(compliance_assessment.framework)},
                "donut": donut_data,
                "global_score": {
                    **global_score,
                    "min_score": compliance_assessment.min_score,
                    "max_score": compliance_assessment.max_score,
                },
            }
            recap_data.append(compliance_assessment_data)

        return Response(recap_data)

    @action(detail=True, methods=["get"])
    def donut_data(self, request, pk):
        compliance_assessment = self.get_object()
        if audit_reader_role(request.user, compliance_assessment) != "respondent":
            return Response(compliance_assessment.get_donut_data())
        ras, _hidden = scoped_requirement_assessments(
            compliance_assessment, request.user, include_non_assessable=False
        )
        data = compliance_assessment.get_donut_data(ras)
        for key, field in (
            ("result", "result"),
            ("status", "status"),
            ("extended_result", "extended_result"),
        ):
            if not is_field_visible_to(compliance_assessment, field, "respondent"):
                data[key] = {"values": [], "labels": []}
        return Response(data)

    @action(detail=True, methods=["get"], url_path="is-auditee")
    def is_auditee(self, request, pk):
        """Returns whether the current user is an auditee for this compliance assessment."""
        compliance_assessment = self.get_object()
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        is_auditee = bool(
            respondent_folders and compliance_assessment.folder_id in respondent_folders
        )
        return Response({"is_auditee": is_auditee})

    @action(detail=False, methods=["get"], url_path="auditee-dashboard")
    def auditee_dashboard(self, request):
        """Returns per-assignment progress data for the auditee's dashboard."""
        user_actors = Actor.get_all_for_user(request.user)
        # Prefetch each assignment's assessable requirement assessments with
        # everything get_visible_questions_counts() needs, so the per-assignment
        # loop below reads from cache (no per-assignment queries).
        assessable_ras = (
            RequirementAssessment.objects.filter(requirement__assessable=True)
            .select_related("requirement")
            .prefetch_related(
                "requirement__questions",
                "answers",
                "answers__question",
                "answers__selected_choices",
            )
        )
        assignments = (
            RequirementAssignment.objects.filter(actor__in=user_actors)
            .select_related(
                "compliance_assessment",
                "compliance_assessment__framework",
                "compliance_assessment__folder",
            )
            .prefetch_related(
                Prefetch("requirement_assessments", queryset=assessable_ras),
                "actor",
                "events",
            )
            .distinct()
        )

        # Only include compliance assessments the user can view
        viewable_ca_ids = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        # ... and assignments the user can actually open: the assessment page
        # fetches the assignment through the scoped viewset, so a card for an
        # assignment the user cannot view would lead straight to a 404.
        viewable_assignment_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, RequirementAssignment)
        )

        dashboard_data = []
        for assignment in assignments:
            if assignment.compliance_assessment_id not in viewable_ca_ids:
                continue
            if assignment.id not in viewable_assignment_ids:
                continue

            ca = assignment.compliance_assessment
            # Prefetched above (filtered to assessable), so this hits the cache.
            ras = list(assignment.requirement_assessments.all())
            # Respect the audit's implementation-groups scope: out-of-scope
            # requirements are hidden from the audit and must not weigh on
            # the respondent's progress either.
            if ca.selected_implementation_groups:
                selected_groups = set(ca.selected_implementation_groups)
                ras = [
                    ra
                    for ra in ras
                    if selected_groups & set(ra.requirement.implementation_groups or [])
                ]
            total = len(ras)

            # The respondent's own work, not the audit-level progress mode. Shared with
            # the list and the metrics endpoint so the numbers cannot diverge.
            total_q, answered_q, done = respondent_progress_counts(ca, ras)
            progress_percent = int(answered_q / total_q * 100) if total_q else 0

            has_questions = any(ra.requirement.questions.all() for ra in ras)

            actor_names = ", ".join(str(a) for a in assignment.actor.all())
            last_submission = assignment.last_submission

            dashboard_data.append(
                {
                    "id": str(ca.id),
                    "assignment_id": str(assignment.id),
                    "name": ca.name,
                    "folder": ca.folder.name if ca.folder else None,
                    "framework": ca.framework.name if ca.framework else None,
                    "status": ca.status,
                    "assignment_status": assignment.status,
                    "actor": actor_names,
                    "total_requirements": total,
                    "assessed_requirements": done,
                    "total_questions": total_q if has_questions else None,
                    "answered_questions": answered_q if has_questions else None,
                    "progress_percent": progress_percent,
                    "due_date": ca.due_date,
                    "submitted_at": last_submission and last_submission.created_at,
                }
            )

        return Response(dashboard_data)

    @action(detail=True, methods=["get"])
    def comparable_audits(self, request, pk):
        """
        Get list of compliance assessments that can be compared with this one
        (same framework, user has view permission, excludes current audit)
        """
        try:
            base_audit = self.get_object()
        except ComplianceAssessment.DoesNotExist:
            return Response(
                {"error": "Base audit not found"}, status=status.HTTP_404_NOT_FOUND
            )

        # Get viewable objects for permission checking
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )

        # Filter audits: same framework, viewable, exclude current
        comparable_audits = (
            ComplianceAssessment.objects.filter(
                framework=base_audit.framework, id__in=viewable_objects
            )
            .exclude(id=UUID(pk))
            .select_related("folder", "framework", "perimeter")
            .order_by("-created_at")
        )

        # Build response with prioritization for same perimeter
        results = []
        for audit in comparable_audits:
            result = {
                "id": str(audit.id),
                "name": audit.name,
                "ref_id": audit.ref_id,
                "version": audit.version,
                "status": audit.status,
                "perimeter": {
                    "id": str(audit.perimeter.id),
                    "str": audit.perimeter.name,
                }
                if audit.perimeter
                else None,
                "folder": {"id": str(audit.folder.id), "str": audit.folder.name},
                "created_at": audit.created_at,
                # Flag for prioritization in frontend
                "same_perimeter": (
                    base_audit.perimeter
                    and audit.perimeter
                    and audit.perimeter.id == base_audit.perimeter.id
                ),
            }
            results.append(result)

        # Sort: same perimeter first, then by creation date
        results.sort(
            key=lambda x: (not x["same_perimeter"], x["created_at"]), reverse=True
        )

        return Response({"results": results})

    @action(detail=True, methods=["get"])
    def compare(self, request, pk):
        """
        Compare two compliance assessments that use the same framework
        """
        compare_id = request.query_params.get("compare_id")

        if not compare_id:
            return Response(
                {"error": "compare_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied for base audit"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not RoleAssignment.is_object_accessible(
            request.user, "view", ComplianceAssessment, UUID(compare_id)
        ):
            return Response(
                {"error": "Permission denied for comparison audit"},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            base_audit = ComplianceAssessment.objects.get(id=pk)
            compare_audit = ComplianceAssessment.objects.get(id=compare_id)
        except ComplianceAssessment.DoesNotExist:
            return Response(
                {"error": "One or both audits not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        for audit in (base_audit, compare_audit):
            if denied := respondent_forbidden(request.user, audit):
                return denied

        # Validate same framework
        if base_audit.framework.id != compare_audit.framework.id:
            return Response(
                {"error": "Audits must use the same framework for comparison"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Helper function to aggregate data by top-level requirements
        def aggregate_by_top_level(audit):
            from core.helpers import get_referential_translation

            requirement_nodes = list(
                RequirementNode.objects.filter(framework=audit.framework).all()
            )
            requirement_assessments = list(
                audit.requirement_assessments.select_related("requirement").all()
            )

            # Build mapping of requirement_id to assessment, limited to the
            # audit's selected implementation groups like its global score.
            selected_groups = set(audit.selected_implementation_groups or [])
            req_assessment_map = {
                str(ra.requirement_id): ra
                for ra in requirement_assessments
                if not selected_groups
                or selected_groups & set(ra.requirement.implementation_groups or [])
            }

            # Build children dictionary for quick lookup
            children_dict = {}
            for rn in requirement_nodes:
                parent = rn.parent_urn or "root"
                if parent not in children_dict:
                    children_dict[parent] = []
                children_dict[parent].append(rn)

            # Get top-level nodes (no parent)
            top_level_nodes = children_dict.get("root", [])

            # Sort by order_id if available
            for node in top_level_nodes:
                if node.order_id is None:
                    node.order_id = node.created_at.timestamp()
            top_level_nodes.sort(key=lambda x: x.order_id)

            radar_data = {
                "labels": [],
                "compliance_percentages": [],
                "maturity_scores": [],
            }

            # Collect all assessable descendants recursively
            def collect_assessable_descendants(node_urn):
                assessable = []
                node_children = children_dict.get(node_urn, [])

                for child in node_children:
                    # If this child is assessable, add its assessment
                    if child.assessable:
                        ra = req_assessment_map.get(str(child.id))
                        if ra:
                            assessable.append(ra)

                    # Recursively collect from this child's descendants
                    assessable.extend(collect_assessable_descendants(child.urn))

                return assessable

            for node in top_level_nodes:
                # Try multiple ways to get a meaningful name
                node_name = (
                    get_referential_translation(node, "name")
                    or node.name
                    or node.ref_id
                    or f"Node {node.id}"
                )
                radar_data["labels"].append(node_name)

                # Check if the node itself is assessable
                assessable_list = []
                if node.assessable:
                    ra = req_assessment_map.get(str(node.id))
                    if ra:
                        assessable_list.append(ra)

                # Add all assessable descendants
                assessable_list.extend(collect_assessable_descendants(node.urn))

                # Calculate compliance percentage (compliant or partially_compliant assessments)
                if assessable_list:
                    compliant = sum(
                        1
                        for ra in assessable_list
                        if ra.result in ["compliant", "partially_compliant"]
                    )
                    compliance_percentage = (compliant / len(assessable_list)) * 100
                else:
                    compliance_percentage = 0

                # Maturity score for the radar slice: the section's
                # implementation score, filtered and aggregated like the global
                # score (per-RA scales normalised, N/A anchored when enabled).
                maturity_score = audit.get_scores_for(assessable_list)[
                    "implementation_score"
                ]

                radar_data["compliance_percentages"].append(
                    round(compliance_percentage, 1)
                )
                radar_data["maturity_scores"].append(maturity_score or 0)

            return radar_data

        # Build comparison data
        comparison_data = {
            "framework": {
                "id": str(base_audit.framework.id),
                "str": base_audit.framework.name,
            },
            "base": {
                "id": str(base_audit.id),
                "name": base_audit.name,
                "version": base_audit.version,
                "status": base_audit.status,
                "perimeter": {
                    "id": str(base_audit.perimeter.id),
                    "str": base_audit.perimeter.name,
                }
                if base_audit.perimeter
                else None,
                "selected_implementation_groups": base_audit.get_selected_implementation_groups(),
                "created_at": base_audit.created_at,
                "updated_at": base_audit.updated_at,
                "observation": base_audit.observation,
                "global_score": base_audit.get_global_score()["maturity_score"],
                "min_score": base_audit.min_score,
                "max_score": base_audit.max_score,
                "total_max_score": base_audit.get_total_max_score(),
                "score_calculation_method": base_audit.score_calculation_method,
                "donut_data": base_audit.get_donut_data(),
                "radar_data": aggregate_by_top_level(base_audit),
            },
            "compare": {
                "id": str(compare_audit.id),
                "name": compare_audit.name,
                "version": compare_audit.version,
                "status": compare_audit.status,
                "perimeter": {
                    "id": str(compare_audit.perimeter.id),
                    "str": compare_audit.perimeter.name,
                }
                if compare_audit.perimeter
                else None,
                "selected_implementation_groups": compare_audit.get_selected_implementation_groups(),
                "created_at": compare_audit.created_at,
                "updated_at": compare_audit.updated_at,
                "observation": compare_audit.observation,
                "global_score": compare_audit.get_global_score()["maturity_score"],
                "min_score": compare_audit.min_score,
                "max_score": compare_audit.max_score,
                "total_max_score": compare_audit.get_total_max_score(),
                "score_calculation_method": compare_audit.score_calculation_method,
                "donut_data": compare_audit.get_donut_data(),
                "radar_data": aggregate_by_top_level(compare_audit),
            },
        }

        # Build differences list
        differences = []

        # Get all requirement assessments from both audits
        base_ras = base_audit.requirement_assessments.select_related(
            "requirement"
        ).all()
        compare_ras_dict = {
            ra.requirement_id: ra
            for ra in compare_audit.requirement_assessments.select_related(
                "requirement"
            ).all()
        }

        for base_ra in base_ras:
            compare_ra = compare_ras_dict.get(base_ra.requirement_id)

            # Skip if no matching requirement in compare audit
            if not compare_ra:
                continue

            # Check if result or score is different
            result_different = base_ra.result != compare_ra.result
            score_different = base_ra.score != compare_ra.score

            if result_different or score_different:
                # Use safe_display_str for smart fallback: name → ref_id → description → URN
                req_name = base_ra.requirement.safe_display_str

                differences.append(
                    {
                        "requirement": {
                            "id": str(base_ra.requirement.id),
                            "ref_id": base_ra.requirement.ref_id,
                            "name": req_name,
                            "description": base_ra.requirement.description,
                        },
                        "base": {
                            "id": str(base_ra.id),
                            "result": base_ra.result,
                            "status": base_ra.status,
                            "score": base_ra.score,
                        },
                        "compare": {
                            "id": str(compare_ra.id),
                            "result": compare_ra.result,
                            "status": compare_ra.status,
                            "score": compare_ra.score,
                        },
                    }
                )

        comparison_data["differences"] = differences

        return Response(comparison_data)

    def _resolve_map_from(self, request, source_audit_id, *, require_change):
        """Validate a "map from an audit" request. Returns ((target, source), None)
        on success or (None, error_response). Shared by preview and apply."""
        if not source_audit_id:
            return None, Response(
                {"error": "source_audit_id is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_audit = self.get_object()
        if target_audit.is_locked:
            return None, Response(
                {"error": "Cannot map into a locked audit"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if require_change and not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_requirementassessment"),
            folder=target_audit.folder,
        ):
            return None, Response(status=status.HTTP_403_FORBIDDEN)

        try:
            source_uuid = UUID(source_audit_id)
        except ValueError:
            return None, Response(
                {"error": "Invalid UUID for source_audit_id"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )

        if source_uuid not in viewable_objects:
            return None, Response(
                {"error": "Permission denied for source audit"},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            source_audit = ComplianceAssessment.objects.get(id=source_audit_id)
        except ComplianceAssessment.DoesNotExist:
            return None, Response(
                {"error": "Source audit not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        if denied := respondent_forbidden(request.user, source_audit):
            return None, denied

        return (target_audit, source_audit), None

    @action(detail=True, methods=["get"], url_path="map_from_preview")
    def map_from_preview(self, request, pk):
        """Preview the effect of mapping data from a source audit into this one."""
        resolved, error = self._resolve_map_from(
            request,
            request.query_params.get("source_audit_id"),
            require_change=False,
        )
        if error:
            return error
        target_audit, source_audit = resolved

        (
            mapped_results,
            merged_target,
            merge_details,
            target_data,
            used_mapping_sets,
        ) = compute_map_from_merge(target_audit, source_audit, request.user)

        if mapped_results is None:
            return Response(
                {"error": "No mapping path found between these frameworks"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from core.mappings.engine import MappingEngine

        engine = MappingEngine()

        target_ras = target_data["requirement_assessments"]
        current_results = engine.summary_results(target_data)

        # Project scalar merges onto shallow copies so target_data (used for the
        # current distribution and denominator) is not mutated.
        projected_ras = {urn: {**ra} for urn, ra in target_ras.items()}
        for urn, fields in merged_target.items():
            if urn in projected_ras:
                projected_ras[urn].update(fields)
        projected_results = engine.summary_results(
            {"requirement_assessments": projected_ras}
        )

        # IG-correct denominator: the assessable RAs that actually exist in this
        # audit (load_audit_fields already filters by selected implementation
        # groups), so the distribution bars sum to 100%.
        assessable_count = len(target_ras)

        # Resolve real ref_id / display name per requirement (mirrors the
        # compare endpoint's safe_display_str + ref_id convention). Source
        # requirements may live in a different framework, so look up every urn
        # that appears as a target or a source by urn alone.
        all_urns = {d["urn"] for d in merge_details}
        for d in merge_details:
            all_urns.update(s["urn"] for s in d["sources"] if s.get("urn"))
        nodes_by_urn = {
            rn.urn: rn for rn in RequirementNode.objects.filter(urn__in=all_urns)
        }

        def describe(urn, fallback=""):
            node = nodes_by_urn.get(urn)
            return {
                "ref_id": node.ref_id if node else None,
                "name": node.safe_display_str if node else fallback,
            }

        differences = []
        for detail in merge_details:
            if not detail["meaningful"]:
                continue
            resolved_sources = []
            for s in detail["sources"]:
                node = nodes_by_urn.get(s.get("urn"))
                # Prefer the source requirement's own display name (recorded by
                # the engine); fall back to the node's safe_display_str / urn.
                name = s.get("str") or (node.safe_display_str if node else "")
                resolved_sources.append(
                    {
                        "ref_id": node.ref_id if node else None,
                        "name": name,
                        "coverage": s.get("coverage"),
                        "framework": s.get("framework"),
                    }
                )
            diff_entry = {
                "requirement": describe(detail["urn"], fallback=detail["name"]),
                "coverage": detail["coverage"],
                "base": {},
                "compare": {},
                "m2m_added": detail["m2m_added"],
                "sources": resolved_sources,
            }
            for field, change in detail["field_changes"].items():
                diff_entry["base"][field] = change["current"]
                diff_entry["compare"][field] = change["new"]
            differences.append(diff_entry)

        updated_count = sum(1 for d in merge_details if d["meaningful"])
        readable_libraries = viewable_library_ids(request.user)

        return Response(
            {
                "source_audit": {
                    "id": str(source_audit.id),
                    "name": source_audit.name,
                    "framework": str(source_audit.framework),
                },
                "target_audit": {
                    "id": str(target_audit.id),
                    "name": target_audit.name,
                    "framework": str(target_audit.framework),
                },
                "used_mapping_sets": [
                    mapping_set
                    for mapping_set in used_mapping_sets
                    if mapping_set["id"] in readable_libraries
                ],
                "updated_count": updated_count,
                "current_results": current_results,
                "projected_results": projected_results,
                "assessable_requirements_count": assessable_count,
                "differences": differences,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="map_from")
    def map_from(self, request, pk):
        """Map data from a source audit into this one."""
        resolved, error = self._resolve_map_from(
            request,
            request.data.get("source_audit_id"),
            require_change=True,
        )
        if error:
            return error
        target_audit, source_audit = resolved

        (
            mapped_results,
            merged_target,
            merge_details,
            _target_data,
            _used_mapping_sets,
        ) = compute_map_from_merge(target_audit, source_audit, request.user)

        if mapped_results is None:
            return Response(
                {"error": "No mapping path found between these frameworks"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        same_framework = source_audit.framework_id == target_audit.framework_id

        with transaction.atomic():
            target_ras = RequirementAssessment.objects.select_related(
                "requirement"
            ).filter(
                compliance_assessment=target_audit,
                requirement__urn__in=merged_target.keys(),
            )

            ras_to_update = []
            update_fields = set()
            ras_by_urn = {}

            for ra in target_ras:
                urn = ra.requirement.urn
                if urn not in merged_target:
                    continue
                ras_by_urn[urn] = ra

                fields = merged_target[urn]
                if not fields:
                    continue

                for field, value in fields.items():
                    if field == "mapping_inference":
                        # Merge provenance instead of clobbering: keep the
                        # target's existing source_requirement_assessments and
                        # add the new ones, refreshing the top-level metadata.
                        existing = ra.mapping_inference or {}
                        merged_mi = {**existing, **value}
                        merged_mi["source_requirement_assessments"] = {
                            **existing.get("source_requirement_assessments", {}),
                            **value.get("source_requirement_assessments", {}),
                        }
                        ra.mapping_inference = merged_mi
                        update_fields.add(field)
                    elif field in (
                        "result",
                        "status",
                        "score",
                        "is_scored",
                        "documentation_score",
                        "observation",
                    ):
                        setattr(ra, field, value)
                        update_fields.add(field)

                ras_to_update.append(ra)

            if ras_to_update and update_fields:
                # Results rewritten on an audit that already existed: the
                # audit trail and the event stream both need to see it.
                bulk_update_with_log(
                    RequirementAssessment,
                    ras_to_update,
                    list(update_fields),
                    batch_size=500,
                )
                if update_fields & RequirementAssessment._CEL_RELEVANT_FIELDS:
                    ras_to_update[0]._defer_cel_evaluation()

            mapped_ra_data = mapped_results.get("requirement_assessments", {})
            details_by_urn = {d["urn"]: d for d in merge_details}
            for ra in ras_by_urn.values():
                urn = ra.requirement.urn
                source_ra = mapped_ra_data.get(urn, {})
                detail = details_by_urn.get(urn)
                is_full = detail and detail["coverage"] == "full"

                ac_ids = source_ra.get("applied_controls", [])
                if ac_ids:
                    ra.applied_controls.add(*ac_ids)

                if is_full or same_framework:
                    ev_ids = source_ra.get("evidences", [])
                    if ev_ids:
                        ra.evidences.add(*ev_ids)
                    se_ids = source_ra.get("security_exceptions", [])
                    if se_ids:
                        ra.security_exceptions.add(*se_ids)

            if ras_by_urn:
                next(
                    iter(ras_by_urn.values())
                ).trigger_compliance_assessment_update_hooks()

        updated_count = sum(1 for d in merge_details if d["meaningful"])

        return Response(
            {
                "updated_count": updated_count,
                "source_audit": str(source_audit),
                "source_framework": str(source_audit.framework),
            },
            status=status.HTTP_200_OK,
        )

    @staticmethod
    @api_view(["GET", "POST"])
    @renderer_classes([JSONRenderer])
    def create_suggested_applied_controls(request, pk):
        compliance_assessment = get_object_or_404(
            ComplianceAssessment,
            id=pk,
            id__in=RoleAssignment.get_viewable_object_ids(
                request.user, ComplianceAssessment
            ),
        )
        if denied := respondent_forbidden(request.user, compliance_assessment):
            return denied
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
            folder=compliance_assessment.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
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
            preview = _preview_suggestions_for_compliance_assessment(
                compliance_assessment,
                selected_reference_control_ids=selected_reference_control_ids,
            )
            return Response(
                _serialize_suggestion_preview(preview),
                status=status.HTTP_200_OK,
            )
        if compliance_assessment.is_locked:
            return Response({"error": "auditLocked"}, status=status.HTTP_403_FORBIDDEN)
        requirement_assessments = compliance_assessment.requirement_assessments.all()
        controls = []
        for requirement_assessment in requirement_assessments:
            controls.append(
                requirement_assessment.create_applied_controls_from_suggestions(
                    dry_run=dry_run,
                    selected_reference_control_ids=selected_reference_control_ids,
                )
            )
        return Response(
            BaseModelViewSet(request=request)._mask_related_objects(
                AppliedControlReadSerializer(chain.from_iterable(controls), many=True),
                model=AppliedControl,
            ),
            status=status.HTTP_200_OK,
        )

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="syncToActions",
    )
    def sync_to_applied_controls(self, request, pk):
        dry_run = request.query_params.get("dry_run", True)
        if dry_run == "false":
            dry_run = False
        compliance_assessment = ComplianceAssessment.objects.get(id=pk)

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_requirementassessment"),
            folder=compliance_assessment.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        if not dry_run and compliance_assessment.is_locked:
            return Response({"error": "auditLocked"}, status=status.HTTP_403_FORBIDDEN)

        changes = compliance_assessment.sync_to_applied_controls(dry_run=dry_run)
        return Response({"changes": changes})

    @action(detail=True, methods=["get"], url_path="progress_ts")
    def progress_ts(self, request, pk):
        compliance_assessment = self.get_object()
        raw = (
            HistoricalMetric.objects.filter(
                model="ComplianceAssessment", object_id=compliance_assessment.id
            )
            .annotate(progress=F("data__reqs__progress_perc"))
            .values("date", "progress")
            .order_by("date")
        )

        # Transform the data into the required format
        formatted_data = [
            [entry["date"].isoformat(), entry["progress"]] for entry in raw
        ]

        return Response({"data": formatted_data})

    @action(detail=True, methods=["get"])
    def threats_metrics(self, request, pk=None):
        compliance_assessment = self.get_object()
        self.check_object_permissions(request, compliance_assessment)
        if audit_reader_role(request.user, compliance_assessment) == "respondent":
            return Response(
                {
                    "threats": [],
                    "total_unique_threats": 0,
                    "total_non_compliant": 0,
                    "total_partially_compliant": 0,
                }
            )

        threat_metrics = compliance_assessment.get_threats_metrics()
        if threat_metrics.get("total_unique_threats") == 0:
            return Response(threat_metrics, status=status.HTTP_200_OK)
        children = []
        for th in threat_metrics["threats"]:
            children.append(
                {
                    "name": th["name"],
                    "children": [
                        ra["requirement_name"] for ra in th["requirement_assessments"]
                    ],
                    "value": len(th["requirement_assessments"]),
                }
            )
        tree = {"name": "Threats", "children": children}
        nodes = []
        for th in threat_metrics["threats"]:
            nodes.append(
                {
                    "name": th["name"],
                    "value": len(th["requirement_assessments"]),
                    "items": [
                        {
                            "name": ra["requirement_name"],
                            "result": ra["result"],
                        }
                        for ra in th["requirement_assessments"]
                    ],
                }
            )
        threat_metrics.update({"tree": tree, "graph": {"nodes": nodes}})

        return Response(threat_metrics, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"], url_path="section_compliance")
    def section_compliance(self, request, pk):
        """Aggregates compliance results and scores per top-level requirement group."""
        compliance_assessment = self.get_object()
        framework = compliance_assessment.framework
        ig = (
            set(compliance_assessment.selected_implementation_groups)
            if compliance_assessment.selected_implementation_groups
            else None
        )

        requirement_nodes = list(
            RequirementNode.objects.filter(framework=framework).all()
        )
        # Build children dict
        children_dict = defaultdict(list)
        for rn in requirement_nodes:
            parent = rn.parent_urn or "root"
            children_dict[parent].append(rn)

        top_level_nodes = children_dict.get("root", [])
        for node in top_level_nodes:
            if node.order_id is None:
                node.order_id = 0
        top_level_nodes.sort(key=lambda x: x.order_id)

        # Build RA map
        ras = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            requirement__assessable=True,
        ).select_related("requirement", "compliance_assessment")

        # Auditee filtering
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ra_ids = None
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )

        ra_by_req_id = {}
        for ra in ras:
            if ra_ids is not None and ra.id not in ra_ids:
                continue
            ra_by_req_id[str(ra.requirement_id)] = ra

        def collect_assessable_descendants(node_urn):
            result = []
            for child in children_dict.get(node_urn, []):
                if child.assessable:
                    ra = ra_by_req_id.get(str(child.id))
                    if ra:
                        if not ig or (ig & set(child.implementation_groups or [])):
                            result.append(ra)
                result.extend(collect_assessable_descendants(child.urn))
            return result

        sections = []
        for node in top_level_nodes:
            assessable_list = []
            if node.assessable:
                ra = ra_by_req_id.get(str(node.id))
                if ra and (not ig or (ig & set(node.implementation_groups or []))):
                    assessable_list.append(ra)
            assessable_list.extend(collect_assessable_descendants(node.urn))

            if not assessable_list:
                continue

            results = defaultdict(int)
            for ra in assessable_list:
                results[ra.result] += 1
            scores = compliance_assessment.get_scores_for(assessable_list)

            node_name = (
                get_referential_translation(node, "name")
                or node.name
                or node.ref_id
                or str(node.id)
            )
            sections.append(
                {
                    "ref_id": node.ref_id,
                    "name": node_name,
                    "total_assessable": len(assessable_list),
                    "results": dict(results),
                    **scores,
                }
            )

        return Response(
            {
                "sections": sections,
                "score_calculation_method": compliance_assessment.score_calculation_method,
                "max_score": compliance_assessment.max_score,
                "min_score": compliance_assessment.min_score,
            }
        )

    @action(detail=True, methods=["get"], url_path="controls_coverage")
    def controls_coverage(self, request, pk):
        """Controls coverage analysis for this compliance assessment."""
        compliance_assessment = self.get_object()
        ig = (
            set(compliance_assessment.selected_implementation_groups)
            if compliance_assessment.selected_implementation_groups
            else None
        )

        ras = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            requirement__assessable=True,
        ).select_related("requirement")

        # Auditee filtering
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ra_ids = None
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )

        # Filter by implementation groups and respondent scope
        filtered_ras = []
        for ra in ras:
            if ra_ids is not None and ra.id not in ra_ids:
                continue
            if ig and not (ig & set(ra.requirement.implementation_groups or [])):
                continue
            filtered_ras.append(ra)

        # Annotate with control counts
        ra_control_counts = (
            RequirementAssessment.objects.filter(id__in=[ra.id for ra in filtered_ras])
            .annotate(control_count=Count("applied_controls"))
            .values("id", "control_count")
        )
        count_map = {str(r["id"]): r["control_count"] for r in ra_control_counts}

        with_controls = 0
        without_controls = 0
        requirements_by_control_count = defaultdict(int)
        all_control_ids = set()

        for ra in filtered_ras:
            cc = count_map.get(str(ra.id), 0)
            if cc > 0:
                with_controls += 1
            else:
                without_controls += 1
            bucket = str(cc) if cc <= 2 else "3+"
            requirements_by_control_count[bucket] += 1

        # Get all controls linked to filtered RAs
        # Note: no IAM filtering here — coverage metrics must be comprehensive
        # to avoid misleadingly low percentages. Only aggregates are exposed.
        ra_ids_list = [ra.id for ra in filtered_ras]
        control_ids = set(
            RequirementAssessment.applied_controls.through.objects.filter(
                requirementassessment_id__in=ra_ids_list
            ).values_list("appliedcontrol_id", flat=True)
        )

        control_status_distribution = defaultdict(int)
        if control_ids:
            controls = AppliedControl.objects.filter(id__in=control_ids)
            for c in controls:
                control_status_distribution[c.status] += 1

        total = len(filtered_ras)
        return Response(
            {
                "total_assessable": total,
                "with_controls": with_controls,
                "without_controls": without_controls,
                "coverage_percent": round(with_controls / total * 100, 1)
                if total > 0
                else 0,
                "control_status_distribution": dict(control_status_distribution),
                "requirements_by_control_count": dict(requirements_by_control_count),
            }
        )

    @action(detail=True, methods=["get"], url_path="evidence_coverage")
    def evidence_coverage(self, request, pk):
        """Evidence coverage analysis — direct (on RA) and indirect (via applied controls)."""
        compliance_assessment = self.get_object()
        ig = (
            set(compliance_assessment.selected_implementation_groups)
            if compliance_assessment.selected_implementation_groups
            else None
        )

        ras = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            requirement__assessable=True,
        ).select_related("requirement")

        # Auditee filtering
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ra_ids = None
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )

        filtered_ras = []
        for ra in ras:
            if ra_ids is not None and ra.id not in ra_ids:
                continue
            if ig and not (ig & set(ra.requirement.implementation_groups or [])):
                continue
            filtered_ras.append(ra)

        ra_ids_list = [ra.id for ra in filtered_ras]

        # Note: no IAM filtering on evidence/controls — coverage metrics must be
        # comprehensive to avoid misleadingly low percentages. Only aggregates are exposed.

        # Direct evidence: RA.evidences M2M
        ra_with_direct = set(
            RequirementAssessment.evidences.through.objects.filter(
                requirementassessment_id__in=ra_ids_list
            ).values_list("requirementassessment_id", flat=True)
        )

        # Indirect evidence: RA → applied_controls → evidences
        ra_control_pairs = list(
            RequirementAssessment.applied_controls.through.objects.filter(
                requirementassessment_id__in=ra_ids_list
            ).values_list("requirementassessment_id", "appliedcontrol_id")
        )
        control_ids = set(pair[1] for pair in ra_control_pairs)
        controls_with_evidence = (
            set(
                AppliedControl.evidences.through.objects.filter(
                    appliedcontrol_id__in=control_ids
                ).values_list("appliedcontrol_id", flat=True)
            )
            if control_ids
            else set()
        )
        ra_with_indirect = set()
        for ra_id, ctrl_id in ra_control_pairs:
            if ctrl_id in controls_with_evidence:
                ra_with_indirect.add(ra_id)

        # Combine
        ra_with_any_evidence = ra_with_direct | ra_with_indirect
        with_evidence = len(ra_with_any_evidence)
        without_evidence = len(filtered_ras) - with_evidence
        direct_only = len(ra_with_direct - ra_with_indirect)
        indirect_only = len(ra_with_indirect - ra_with_direct)
        both = len(ra_with_direct & ra_with_indirect)

        # Evidence status distribution
        all_evidence_ids = set(
            RequirementAssessment.evidences.through.objects.filter(
                requirementassessment_id__in=ra_ids_list
            ).values_list("evidence_id", flat=True)
        )
        if control_ids:
            all_evidence_ids |= set(
                AppliedControl.evidences.through.objects.filter(
                    appliedcontrol_id__in=control_ids
                ).values_list("evidence_id", flat=True)
            )
        evidence_status_distribution = defaultdict(int)
        if all_evidence_ids:
            for status_val in Evidence.objects.filter(
                id__in=all_evidence_ids
            ).values_list("status", flat=True):
                evidence_status_distribution[status_val] += 1

        total = len(filtered_ras)
        return Response(
            {
                "total_assessable": total,
                "with_evidence": with_evidence,
                "without_evidence": without_evidence,
                "coverage_percent": round(with_evidence / total * 100, 1)
                if total > 0
                else 0,
                "direct_only": direct_only,
                "indirect_only": indirect_only,
                "both": both,
                "evidence_status_distribution": dict(evidence_status_distribution),
            }
        )

    @action(detail=True, methods=["get"], url_path="exceptions_summary")
    def exceptions_summary(self, request, pk):
        """Security exceptions summary for this compliance assessment."""
        compliance_assessment = self.get_object()
        ig = (
            set(compliance_assessment.selected_implementation_groups)
            if compliance_assessment.selected_implementation_groups
            else None
        )

        ras = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            requirement__assessable=True,
        ).select_related("requirement")

        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ra_ids = None
        if respondent_folders and compliance_assessment.folder_id in respondent_folders:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )

        filtered_ras = []
        for ra in ras:
            if ra_ids is not None and ra.id not in ra_ids:
                continue
            if ig and not (ig & set(ra.requirement.implementation_groups or [])):
                continue
            filtered_ras.append(ra)

        ra_ids_list = [ra.id for ra in filtered_ras]
        exception_ids = set(
            RequirementAssessment.security_exceptions.through.objects.filter(
                requirementassessment_id__in=ra_ids_list
            ).values_list("securityexception_id", flat=True)
        )
        # IAM: intersect with user-visible exceptions
        viewable_exception_ids = RoleAssignment.get_viewable_object_ids(
            request.user, SecurityException
        )
        exception_ids &= set(viewable_exception_ids)

        if not exception_ids:
            return Response(
                {
                    "total": 0,
                    "status_distribution": {},
                    "severity_distribution": {},
                    "exceptions": [],
                }
            )

        exceptions = SecurityException.objects.filter(id__in=exception_ids)
        status_distribution = defaultdict(int)
        severity_distribution = defaultdict(int)
        exception_list = []
        for exc in exceptions:
            status_distribution[exc.status] += 1
            severity_distribution[exc.get_severity_display()] += 1
            exception_list.append(
                {
                    "id": str(exc.id),
                    "name": exc.name,
                    "status": exc.status,
                    "severity": exc.get_severity_display(),
                    "expiration_date": str(exc.expiration_date)
                    if exc.expiration_date
                    else None,
                }
            )

        return Response(
            {
                "total": len(exception_ids),
                "status_distribution": dict(status_distribution),
                "severity_distribution": dict(severity_distribution),
                "exceptions": exception_list,
            }
        )

    @action(detail=True, methods=["get"], url_path="compliance_timeline")
    def compliance_timeline(self, request, pk):
        """Returns compliance metrics over time from HistoricalMetric snapshots."""
        compliance_assessment = self.get_object()

        # Get historical data for this assessment
        metrics = HistoricalMetric.objects.filter(
            model="ComplianceAssessment", object_id=pk
        ).order_by("date")

        timeline = []
        for m in metrics:
            data = m.data.get("reqs", {})
            timeline.append(
                {
                    "date": m.date.isoformat(),
                    "progress_perc": data.get("progress_perc", 0),
                    "score": data.get("score", 0),
                    "per_result": data.get("per_result", {}),
                    "per_status": data.get("per_status", {}),
                }
            )

        return Response({"timeline": timeline})

    @action(
        detail=True,
        methods=["get"],
        url_path="implementation_groups_breakdown",
    )
    def implementation_groups_breakdown(self, request, pk):
        """Breakdown of compliance results by implementation group."""
        compliance_assessment = self.get_object()
        framework = compliance_assessment.framework

        ig_definition = framework.get_implementation_groups_definition_translated()
        if not ig_definition:
            return Response({"groups": []})

        ras = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            requirement__assessable=True,
        ).select_related("requirement", "compliance_assessment")

        # Auditee filtering
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ra_ids = None
        is_respondent = bool(
            respondent_folders and compliance_assessment.folder_id in respondent_folders
        )
        if is_respondent:
            user_actors = Actor.get_all_for_user(request.user)
            ra_ids = set(
                RequirementAssignment.objects.filter(
                    compliance_assessment=compliance_assessment,
                    actor__in=user_actors,
                ).values_list("requirement_assessments__id", flat=True)
            )

        # Build filtered RA list
        filtered_ras = []
        for ra in ras:
            if ra_ids is not None and ra.id not in ra_ids:
                continue
            filtered_ras.append(ra)

        selected = set(compliance_assessment.selected_implementation_groups or [])
        rows = {}
        viewer_role = "respondent" if is_respondent else "auditor"
        # row key -> field governed by the audit's field visibility map
        row_fields = {
            "result": "result",
            "implementation_score": "score",
            "maturity_score": "score",
            "documentation_score": "documentation_score",
        }
        hidden = [
            key
            for key, field in row_fields.items()
            if not is_field_visible_to(compliance_assessment, field, viewer_role)
        ]
        if "documentation_score" in hidden and "maturity_score" not in hidden:
            hidden.append("maturity_score")
        framework_range = (framework.min_score, framework.max_score)
        audit_range = (compliance_assessment.min_score, compliance_assessment.max_score)

        def group_target(group_def):
            # group targets are on the framework scale, the audit's own on its scale
            target = group_def.get("target_score")
            if target is None:
                return compliance_assessment.target_score
            if (
                None in (*framework_range, *audit_range)
                or audit_range == framework_range
            ):
                return target
            return rescale_score(target, framework_range, audit_range, integer=False)

        def requirement_row(ra):
            # nested groups (B within I within E) share requirements: build each once
            if ra.id not in rows:
                rows[ra.id] = {
                    "id": str(ra.id),
                    "name": ra.requirement.display_short,
                    "description": get_referential_translation(
                        ra.requirement, "description"
                    )
                    or "",
                    "result": ra.result,
                    **compliance_assessment.get_scores_for([ra]),
                }
                rows[ra.id].update(dict.fromkeys(hidden))
                del rows[ra.id]["scored_count"], rows[ra.id]["total_weight"]
            return rows[ra.id]

        groups = []
        for group_def in ig_definition:
            group_ref_id = group_def.get("ref_id")
            group_name = group_def.get("name", group_ref_id)

            matching_ras = [
                ra
                for ra in filtered_ras
                if group_ref_id in (ra.requirement.implementation_groups or [])
            ]

            if not matching_ras:
                groups.append(
                    {
                        "ref_id": group_ref_id,
                        "name": group_name,
                        "total_assessable": 0,
                        "results": {},
                        "progress_percent": 0,
                        "implementation_score": None,
                        "documentation_score": None,
                        "maturity_score": None,
                        "scored_count": 0,
                        "min_maturity_score": None,
                        "target_score": None,
                        "selected": group_ref_id in selected,
                        "requirements": [],
                    }
                )
                continue

            results = defaultdict(int)
            assessed = 0
            for ra in matching_ras:
                results[ra.result] += 1
                if ra.result != "not_assessed":
                    assessed += 1
            total = len(matching_ras)
            scores = compliance_assessment.get_scores_for(matching_ras)
            requirements = [
                requirement_row(ra)
                for ra in sorted(
                    matching_ras, key=lambda ra: ra.requirement.order_id or 0
                )
            ]
            maturities = [
                r["maturity_score"]
                for r in requirements
                if r["maturity_score"] is not None
            ]
            if selected and group_ref_id not in selected:
                requirements = []  # the page lists the audit's groups only

            groups.append(
                {
                    "ref_id": group_ref_id,
                    "name": group_name,
                    "total_assessable": total,
                    "results": dict(results),
                    "progress_percent": round(assessed / total * 100)
                    if total > 0
                    else 0,
                    "implementation_score": scores["implementation_score"],
                    "documentation_score": scores["documentation_score"],
                    "maturity_score": scores["maturity_score"],
                    "scored_count": scores["scored_count"],
                    "min_maturity_score": min(maturities, default=None),
                    "target_score": group_target(group_def),
                    "selected": group_ref_id in selected,
                    "requirements": requirements,
                }
            )

        return Response(
            {
                "groups": groups,
                "score_calculation_method": compliance_assessment.score_calculation_method,
                "max_score": compliance_assessment.max_score,
                "min_score": compliance_assessment.min_score,
            }
        )

    @action(detail=False, methods=["get"], name="Get compliance analytics")
    def analytics(self, request):
        """
        Returns compliance analytics data grouped by framework and domain
        """
        folder_id = request.query_params.get("folder", None)
        analytics_data = get_compliance_analytics(request.user, folder_id)
        return Response(analytics_data, status=status.HTTP_200_OK)
