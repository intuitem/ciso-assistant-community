from django.db.utils import IntegrityError, OperationalError, ProgrammingError
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Font
import contextlib
import csv
import functools
import hashlib
import json
import mimetypes
import re
from django_filters.filterset import filterset_factory
from django_filters.constants import EMPTY_VALUES
from django_filters.utils import try_dbfield
from django import forms
from django_filters.widgets import QueryArrayWidget
import regex
import subprocess
import os
import uuid
import zipfile
import tempfile
from datetime import date, datetime, timedelta, timezone
from types import MappingProxyType
from collections.abc import Iterable, Sequence
from typing import Dict, Any, List, Tuple, Final, Optional
import time
from django.db.models import (
    F,
    CharField,
    Count,
    Q,
    ExpressionWrapper,
    FloatField,
    IntegerField,
    Value,
    Min,
    Subquery,
    OuterRef,
    When,
    Case,
    Exists,
    ForeignKey,
    OneToOneField,
    ManyToManyField,
    ProtectedError,
    QuerySet,
    Prefetch,
)
from django.db.models.functions import Coalesce, Concat
from django.contrib.contenttypes.models import ContentType

from collections import Counter, defaultdict, deque
import pytz
from uuid import UUID
from itertools import chain, cycle
import django_filters as df

import magic
import math
import shutil
from pathlib import Path
import humanize

from wsgiref.util import FileWrapper

import pandas as pd
import io

import random
from django.db.models.functions import Lower

from docxtpl import DocxTemplate
from integrations.models import SyncMapping
from integrations.tasks import sync_object_to_integrations
from webhooks.service import dispatch_webhook_event
from .generators import (
    REPORT_PROFILES,
    action_plan_context,
    findings_assessment_context,
    incident_context,
    nis2_notification_context,
    risk_assessment_context,
    audit_context_for_typst,
    gen_audit_context,
    redact_docx_context,
    report_reader_role,
    render_docx_report,
    render_docx_report_bounded,
    DocxRenderCrash,
    DocxRenderError,
    DocxRenderTimeout,
    DocxTemplateError,
)
from .framework_report import visible_layers
from .typst_render import localized_template, render_pdf
from .serializer_fields import FieldsRelatedField, PathField

from django.utils import timezone, translation
from django.utils.text import slugify
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django.views.decorators.vary import vary_on_cookie
from django.core.cache import cache
from django.core.files.uploadedfile import UploadedFile

from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from core.base_models import auto_ref_id_enabled
from core.constants import LEGACY_TTP_LIBRARIES
from core.permissions import FeatureFlagRequired
from core.helpers import get_instance_metrics
from core.instance_metrics import (
    nb_users_gauge,
    nb_first_login_gauge,
    nb_libraries_gauge,
    nb_domains_gauge,
    nb_perimeters_gauge,
    nb_assets_gauge,
    nb_threats_gauge,
    nb_functions_gauge,
    nb_measures_gauge,
    nb_evidences_gauge,
    nb_compliance_assessments_gauge,
    nb_risk_assessments_gauge,
    nb_risk_scenarios_gauge,
    nb_risk_acceptances_gauge,
    created_at_gauge,
    last_login_gauge,
    instance_status_extensions,
)

from django.apps import apps
from django.contrib.auth.models import AnonymousUser, Permission
from django.conf import settings
from django.core.exceptions import FieldDoesNotExist
from django.core.files.storage import default_storage
from django.contrib.auth.base_user import AbstractBaseUser

from django.db import models, transaction
from django.forms import IntegerField as FormIntegerField
from django.forms import ValidationError
from django.http import FileResponse, HttpResponse, StreamingHttpResponse, HttpRequest
from django.middleware import csrf
from django.template.loader import render_to_string
from django.utils.functional import Promise
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from iam.models import Folder, IdPGroup, Permission, RoleAssignment, User, UserGroup
from iam.utils import ViewableFilter
from pmbok.models import CollectionItem, GenericCollection
from core.domain_quality_checks import (
    linked_findings_filter,
    BLOCKS as DOMAIN_QUALITY_BLOCKS,
    domain_quality_checks,
    object_xrays,
)
from rest_framework import filters, generics, permissions, serializers, status, viewsets
from custom_fields.filters import CustomFieldFilterBackend, CustomFieldSearchFilter
from django.utils.translation import gettext_lazy as _, get_language
from rest_framework.decorators import (
    action,
    api_view,
    permission_classes,
    renderer_classes,
)
from rest_framework.parsers import (
    FileUploadParser,
    FormParser,
    JSONParser,
    MultiPartParser,
)
from rest_framework.relations import ManyRelatedField
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.utils.serializer_helpers import ReturnDict
from rest_framework.views import APIView
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    ValidationError as DRFValidationError,
)


from core.helpers import *
from core.validators import sanitize_file_name
from core.markdown_utils import render_markdown_as_text
from core.answer_attachments import (
    answer_for_upload,
    AttachmentError,
    add_attachment,
    attachments_for,
    promote_to_evidence,
    safe_filename_header,
)
from core.answer_attachments import serialize as serialize_attachment
from core.answer_attachments import serve as serve_attachment
from core.models import (
    Commitment,
    DemoManifest,
    AppliedControl,
    ComplianceAssessment,
    RequirementMappingSet,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    AssetClass,
    Terminology,
    Team,
    rescale_score,
)
from core.pagination import CustomLimitOffsetPagination
from core.serializers import (
    USER_FULL_VIEW_FIELDS,
    ComplianceAssessmentReadSerializer,
    attestation_ready,
    full_user_view_folder_ids,
)
from core.utils import (
    DEFAULT_VISIBILITY,
    THIRD_PARTY_VISIBILITY,
    duration_day_unit,
    build_answers_dict,
    escape_excel_formula,
    sanitize_xlsx_value,
    bulk_update_with_log,
    compare_schema_versions,
    format_report_timestamp,
    get_report_timezone,
    get_respondent_scoped_folder_ids,
    is_applicability_readable,
    is_field_visible_to,
    render_answers_cell,
    respondent_progress_counts,
    restrict_to_respondent_assignments,
    visible_questions,
    _generate_occurrences,
    _create_task_dict,
    UserGroupCodename,
)
from dateutil import relativedelta as rd

from ebios_rm.models import (
    EbiosRMStudy,
    KillChain,
    RoTo,
    Stakeholder,
)

from tprm.models import Entity, Representative, SolutionSubcontractor
from privacy.models import Processing, DataBreach
from resilience.models import AssetAssessment, DoraIncidentReport

from .models import *
from .serializers import *

from .models import Severity
from . import dora, framework_exports
from core.asset_graph import walk_asset_graph
from core.scenario_selection import (
    LINK_ADDITIONAL,
    LINK_ALL,
    LINK_EXISTING,
    LINK_TYPE_PARAM,
    RelatedOptionsPagination,
    action_plan_controls,
    append_selection_sheet,
    link_q,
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
from core.mappings.merge import compute_map_from_merge

from serdes.utils import (
    get_domain_export_objects,
    import_export_serializer_class,
    topological_sort,
    build_dependency_graph,
    get_self_referencing_field,
    sort_objects_by_self_reference,
)
from serdes.serializers import ExportSerializer
from django.contrib.admin.utils import NestedObjects
from django.db import router
from global_settings.models import GlobalSettings
from global_settings.utils import (
    USER_FEATURE_FLAGS_PREFERENCE_KEY,
    ff_is_enabled,
    general_setting_is_enabled,
    get_user_hideable_feature_flags,
)

from core import commitment
from core import mailer

import structlog

from core.quick_form_apply import always_reviewed, project, targets_of
from core.quick_form_facts import facts_for, freeze_facts
from core.quick_form_targets import get_target

logger = structlog.get_logger(__name__)

MED_CACHE_TTL = 5  # mn
LONG_CACHE_TTL = 60  # mn

# Max ids accepted per batch request (batch-action, batch-create, member
# management). Keep >= the largest table/picker page size (100 — see
# RowsPerPage options and EntityPickerModal PAGE_SIZE_OPTIONS) so a full-page
# selection always fits in a single request.
BATCH_SIZE_LIMIT = 100
MAX_CALENDAR_RANGE_DAYS = 366


MAPPING_MAX_DEPTH = 3

SETTINGS_MODULE = __import__(os.environ.get("DJANGO_SETTINGS_MODULE"))
MODULE_PATHS = SETTINGS_MODULE.settings.MODULE_PATHS

ALLOWED_IMAGE_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
}


def _validate_and_upload_image(request, attachment_kwargs, *, include_url=False):
    """Shared image upload logic for Framework and RequirementNode viewsets.

    Returns a Response (success or error).
    """
    uploaded_file = request.FILES.get("file") or request.data.get("file")
    if not uploaded_file:
        return Response(
            {"error": "No file provided."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    content_type = (uploaded_file.content_type or "").lower()
    if content_type not in ALLOWED_IMAGE_TYPES:
        logger.warning(
            "Rejected image upload with disallowed content type",
            user=str(request.user),
            claimed_type=content_type,
            filename=getattr(uploaded_file, "name", None),
        )
        return Response(
            {"error": "Only PNG, JPEG, GIF, and WebP images are allowed."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    real_mime = magic.from_buffer(uploaded_file.read(2048), mime=True)
    uploaded_file.seek(0)
    if real_mime not in ALLOWED_IMAGE_TYPES:
        logger.warning(
            "Rejected image upload whose content does not match its claimed type",
            user=str(request.user),
            claimed_type=content_type,
            real_mime=real_mime,
            filename=getattr(uploaded_file, "name", None),
        )
        return Response(
            {"error": f"File content is {real_mime}, not an allowed image type."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    from core.models import RequirementNodeAttachment

    attachment = RequirementNodeAttachment(
        file=uploaded_file,
        uploaded_by=request.user,
        **attachment_kwargs,
    )
    try:
        attachment.full_clean()
    except ValidationError as e:
        messages = []
        if hasattr(e, "message_dict"):
            for field_messages in e.message_dict.values():
                messages.extend(field_messages)
        elif hasattr(e, "messages"):
            messages = e.messages
        else:
            messages = [str(e.message)]
        return Response(
            {"error": " ".join(messages)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    attachment.save()
    data = {"id": str(attachment.id)}
    if include_url:
        data["url"] = f"/requirement-node-attachments/{attachment.id}/file/"
    return Response(data, status=status.HTTP_201_CREATED)


def _serve_attachment(attachment_filter):
    """Shared image serve logic. Returns a Response."""
    from core.models import RequirementNodeAttachment

    try:
        attachment = RequirementNodeAttachment.objects.get(**attachment_filter)
    except RequirementNodeAttachment.DoesNotExist:
        return Response(
            {"error": "Attachment not found."},
            status=status.HTTP_404_NOT_FOUND,
        )
    content_type = (
        mimetypes.guess_type(attachment.file.name)[0] or "application/octet-stream"
    )
    response = HttpResponse(attachment.file.read(), content_type=content_type)
    safe_name = os.path.basename(attachment.file.name)
    response["Content-Disposition"] = f'inline; filename="{safe_name}"'
    return response


class NullableModelMultipleChoiceField(forms.ModelMultipleChoiceField):
    def clean(self, value):
        if value is None:
            return super().clean(value)

        if not isinstance(value, (list, tuple)):
            value = [value]

        return super().clean(v for v in value if v != "--")


class NullableChoiceFilter(df.MultipleChoiceFilter):
    """
    A filter that supports filtering for null values using '--' as a special value.
    When '--' is in the filter values, it matches records where the field is null.
    """

    def __init__(self, *args, **kwargs):
        # Add "--" to the choices
        if "choices" in kwargs:
            original_choices = kwargs["choices"]
            # Add ("--", "--") to the beginning of choices
            kwargs["choices"] = [("--", "--")] + list(original_choices)
        super().__init__(*args, **kwargs)

    def filter(self, qs, value):
        if not value:
            return qs

        # Convert single value to list if needed
        if not isinstance(value, list):
            value = [value]

        # Separate "--" (null) from other actual values
        has_null = "--" in value
        real_values = [v for v in value if v != "--"]

        if has_null and real_values:
            # Both null and specific values: OR condition
            return qs.filter(
                Q(**{f"{self.field_name}__isnull": True})
                | Q(**{f"{self.field_name}__in": real_values})
            )
        elif has_null:
            # Only null values
            return qs.filter(**{f"{self.field_name}__isnull": True})
        elif real_values:
            # Only real values - filter by those values
            return qs.filter(**{f"{self.field_name}__in": real_values})
        else:
            # No valid values, return empty queryset
            return qs.none()


class NullableModelChoiceFilter(df.ModelMultipleChoiceFilter):
    """
    A model multiple choice filter which supports filtering for null values using "--" to represent null.
    """

    field_class = NullableModelMultipleChoiceField

    def filter(self, qs, value):
        raw_values = []
        parent_request = getattr(self.parent, "request", None)

        if parent_request is not None:
            raw_values = self.parent.request.query_params.getlist(self.field_name)

        if not raw_values and hasattr(self.parent.data, "getlist"):
            raw_values = self.parent.data.getlist(self.field_name)

        if not raw_values:
            return qs

        has_null = "--" in raw_values
        has_real = any(v != "--" for v in raw_values)

        filters = Q()

        if has_null:
            filters |= Q(**{f"{self.field_name}__isnull": True})

        if has_real:
            filters |= Q(**{f"{self.field_name}__in": value})

        return qs.filter(filters).distinct()


class CommitmentStateFilter(df.MultipleChoiceFilter):
    """Filters hosts by the state of their live commitment.

    Both lookups in one `filter()` on purpose: they must constrain the same row.
    """

    def filter(self, qs, value):
        if not value:
            return qs
        undefined = Commitment.State.UNDEFINED in value
        states = [v for v in value if v != Commitment.State.UNDEFINED]
        query = Q()
        if states:
            query |= Q(commitments__is_current=True, commitments__state__in=states)
        if undefined:
            query |= Q(commitments__isnull=True) | ~Q(commitments__is_current=True)
        return qs.filter(query).distinct()


def get_mapping_max_depth():
    """Get mapping max depth from general settings at runtime; safe during migrations."""
    try:
        gs = GlobalSettings.objects.filter(name="general").only("value").first()
        if not gs or not isinstance(getattr(gs, "value", None), dict):
            return MAPPING_MAX_DEPTH
        raw = gs.value.get("mapping_max_depth", MAPPING_MAX_DEPTH)
        try:
            val = int(raw)
        except TypeError, ValueError:
            return MAPPING_MAX_DEPTH
        # Clamp to UI constraints
        return max(2, min(5, val))
    except OperationalError, ProgrammingError:
        # DB not ready (e.g., migrate, makemigrations)
        return MAPPING_MAX_DEPTH


def escape_csv_row(row):
    """Apply formula-injection escaping to every string cell of a CSV row."""
    return [
        escape_excel_formula(value) if isinstance(value, str) else value
        for value in row
    ]


def audit_reader_role(user, audit):
    """The viewer role a user reads the audit with."""
    respondent_folders = get_respondent_scoped_folder_ids(user)
    if respondent_folders and audit.folder_id in respondent_folders:
        return "respondent"
    return "auditor"


def respondent_forbidden(user, audit):
    """403 for respondents on audit-wide views; None for everyone else."""
    if audit_reader_role(user, audit) == "respondent":
        return Response(
            {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
        )
    return None


def field_reader(audit, user):
    """`(field, value) -> value`, or None where the field is hidden from `user`."""
    role = audit_reader_role(user, audit)
    return lambda field, value: (
        value if is_field_visible_to(audit, field, role) else None
    )


def export_shows_documentation_score(user, audit):
    """Whether an audit export may carry the documentation and maturity scores."""
    return audit.show_documentation_score and "documentation_score" in (
        visible_layers(audit, audit_reader_role(user, audit))
    )


def export_documentation_and_maturity(audit, ra):
    """The documentation score as recorded and the maturity score as the audit
    counts it (Framework Insights' requirement figures), for an audit export.
    Empty for a not applicable requirement, like its implementation score."""
    if ra.result == RequirementAssessment.Result.NOT_APPLICABLE:
        return [None, None]
    maturity = audit.requirement_layer_scores(
        result=ra.result,
        is_scored=ra.is_scored,
        score=ra.score,
        documentation_score=ra.documentation_score,
        min_score=ra.requirement.min_score,
        max_score=ra.requirement.max_score,
    )["maturity_score"]
    return [
        ra.documentation_score,
        None if maturity is None else round_score(maturity),
    ]


def create_xlsx_response(entries, filename, wrap_columns=None):
    """
    DRY helper to create XLSX response with consistent formatting.

    Args:
        entries: List of dictionaries with data
        filename: Output filename
        wrap_columns: List of column names to wrap text (default: ["name", "description"])

    Returns:
        HttpResponse with XLSX file
    """
    if wrap_columns is None:
        wrap_columns = ["name", "description"]

    entries = [
        {k: sanitize_xlsx_value(v) for k, v in entry.items()} for entry in entries
    ]
    df = pd.DataFrame(entries)
    buffer = io.BytesIO()

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
        worksheet = writer.sheets["Sheet1"]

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
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


class _ViewableObjects(list):
    """Related objects already narrowed to what the user may view, for formatters
    written against a manager."""

    def all(self):
        return self

    def exists(self):
        return bool(self)


class ExportMixin:
    """
    Generic export mixin for CSV/XLSX exports.
    ViewSets define export_config with fields, formatting, and query optimization hints.
    """

    export_config = None

    @functools.cached_property
    def _viewable(self):
        return ViewableFilter(self.request.user)

    def _get_export_queryset(self):
        """Get filtered queryset with permissions applied."""
        # Same queryset as the list view: the export is handed its query string, so
        # it needs the annotations. iterator() rejects prefetches, hence the reset.
        queryset = self.get_queryset().prefetch_related(None)

        if self.export_config:
            if self.export_config.get("select_related"):
                queryset = queryset.select_related(
                    *self.export_config["select_related"]
                )
            if self.export_config.get("prefetch_related"):
                queryset = queryset.prefetch_related(
                    *self.export_config["prefetch_related"]
                )

        # Apply the same filter/search behavior as the list view.
        queryset = self.filter_queryset(queryset)

        return queryset

    def _resolve_field_value(self, obj, field_config):
        """Resolve field value from object using dot notation or callable."""
        source = field_config.get("source")
        if not source:
            return ""

        parts = source.split(".")
        value = obj
        for part in parts:
            if value is None:
                return ""
            value = getattr(value, part, "")
            if isinstance(value, models.Model) and not self._viewable.allows(value):
                return ""

        # Call methods but keep managers for format functions
        if callable(value):
            # Check if it's a Django manager/queryset (has .all() method)
            is_manager = hasattr(value, "all")
            # Call methods, but pass managers as-is
            if not is_manager:
                try:
                    value = value()
                except TypeError:
                    pass
                if isinstance(value, models.QuerySet):
                    value = _ViewableObjects(self._viewable(value))
            else:
                value = _ViewableObjects(self._viewable(value.all()))
        elif isinstance(value, (list, tuple)) and any(
            isinstance(v, models.Model) for v in value
        ):
            value = self._viewable(value)

        # Always apply if formatter exists, let formatter handle empties
        format_func = field_config.get("format")
        if format_func:
            value = format_func(value)

        if isinstance(value, str):
            if field_config.get("escape", True):
                value = escape_excel_formula(value)

        return value if value is not None else ""

    @action(detail=False, name="Export as CSV")
    def export_csv(self, request):
        if not self.export_config:
            return HttpResponse(
                status=501, content="Export not configured for this model"
            )

        try:
            queryset = self._get_export_queryset()
            response = HttpResponse(content_type="text/csv; charset=utf-8")
            filename = f"{self.export_config.get('filename', 'export')}.csv"
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            response.write("\ufeff")

            writer = csv.writer(response, delimiter=";")
            fields = self.export_config["fields"]
            writer.writerow([f.get("label", name) for name, f in fields.items()])

            has_prefetch = bool(self.export_config.get("prefetch_related"))
            if has_prefetch:
                for obj in queryset:
                    row = [
                        self._resolve_field_value(obj, field_config)
                        for field_config in fields.values()
                    ]
                    writer.writerow(row)
            else:
                for obj in queryset.iterator():
                    row = [
                        self._resolve_field_value(obj, field_config)
                        for field_config in fields.values()
                    ]
                    writer.writerow(row)

            return response

        except Exception as e:
            logger.error("Error exporting to CSV", model=self.model.__name__, error=e)
            return HttpResponse(
                status=500, content="An error occurred while generating the CSV export."
            )

    @action(detail=False, name="Export as XLSX")
    def export_xlsx(self, request):
        if not self.export_config:
            return HttpResponse(
                status=501, content="Export not configured for this model"
            )

        queryset = self._get_export_queryset()
        entries = []
        fields = self.export_config["fields"]

        for obj in queryset:
            entry = {}
            for field_name, field_config in fields.items():
                entry[field_config.get("label", field_name)] = (
                    self._resolve_field_value(obj, field_config)
                )
            entries.append(entry)

        filename = f"{self.export_config.get('filename', 'export')}.xlsx"
        wrap_columns = self.export_config.get("wrap_columns", ["name", "description"])
        return create_xlsx_response(entries, filename, wrap_columns)

    def _create_multi_sheet_xlsx(self, queryset, main_fields, detail_config):
        """
        Create multi-sheet XLSX with main summary sheet and per-object detail sheets.

        Args:
            queryset: Main objects queryset
            main_fields: Fields config for summary sheet
            detail_config: Dict with 'fields', 'related_queryset_method', 'sheet_name_field'

        Returns:
            HttpResponse with XLSX file
        """
        wb = Workbook()
        wb.remove(wb.active)  # Remove default sheet

        # Create summary sheet
        summary_ws = wb.create_sheet(title="Summary")
        main_headers = [f.get("label", name) for name, f in main_fields.items()]
        summary_ws.append(main_headers)

        # Wrap text alignment for summary sheet
        wrap_alignment = Alignment(wrap_text=True, vertical="top")
        wrap_columns = self.export_config.get("wrap_columns", ["name", "description"])

        for col_idx, header in enumerate(main_headers, 1):
            if header.lower() in wrap_columns:
                for row_idx in range(1, summary_ws.max_row + 1):
                    summary_ws.cell(
                        row=row_idx, column=col_idx
                    ).alignment = wrap_alignment

        # Track sheet names to avoid duplicates
        used_sheet_names = {"Summary"}

        for obj in queryset:
            # Add row to summary sheet
            row = [
                self._resolve_field_value(obj, field_config)
                for field_config in main_fields.values()
            ]
            summary_ws.append(row)

            # Get related objects for detail sheet
            related_getter = detail_config.get("related_queryset_method")
            if related_getter:
                related_objects = self._viewable(getattr(obj, related_getter)())

                # Skip empty detail sheets if configured
                if not related_objects and detail_config.get("skip_empty", True):
                    continue

                # Create unique sheet name
                sheet_name_field = detail_config.get("sheet_name_field", "name")
                base_name = str(
                    self._resolve_field_value(obj, {"source": sheet_name_field})
                )
                if not base_name:
                    base_name = f"Object_{obj.pk}"

                # Truncate and ensure uniqueness
                sheet_name = base_name[:31]
                counter = 1
                while sheet_name in used_sheet_names:
                    suffix = f" ({counter})"
                    sheet_name = base_name[: 31 - len(suffix)] + suffix
                    counter += 1
                used_sheet_names.add(sheet_name)

                # Create detail sheet
                detail_ws = wb.create_sheet(title=sheet_name)
                detail_fields = detail_config.get("fields", {})
                detail_headers = [
                    f.get("label", name) for name, f in detail_fields.items()
                ]
                detail_ws.append(detail_headers)

                # Add related objects
                for related_obj in related_objects:
                    detail_row = [
                        self._resolve_field_value(related_obj, field_config)
                        for field_config in detail_fields.values()
                    ]
                    detail_ws.append(detail_row)

                # Apply wrap text to detail sheet
                for col_idx, header in enumerate(detail_headers, 1):
                    if header.lower() in wrap_columns:
                        for row_idx in range(1, detail_ws.max_row + 1):
                            detail_ws.cell(
                                row=row_idx, column=col_idx
                            ).alignment = wrap_alignment

        # Save to buffer
        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        filename = f"{self.export_config.get('filename', 'export')}_multi_sheet.xlsx"
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class GenericFilterSet(df.FilterSet):
    class UUIDInFilter(df.BaseInFilter, df.UUIDFilter):
        pass

    id = UUIDInFilter(field_name="id", lookup_expr="in")
    genericcollection = UUIDInFilter(method="filter_genericcollection")

    # Range lookups every date column gets, so listing a date in filterset_fields is
    # enough to make it filterable from the table UI. On a DateTimeField the `date`
    # transform is what the UI uses: a bare `lte` on a timestamp would drop its last day.
    DATE_LOOKUPS = ("exact", "gte", "lte", "gt", "lt", "isnull", "year", "month")
    # `lt`/`gt`: half-open bounds, so a BI partition boundary lands in one page.
    DATETIME_LOOKUPS = (
        "date",
        "date__gte",
        "date__lte",
        "date__gt",
        "date__lt",
        "gte",
        "lte",
        "gt",
        "lt",
        "isnull",
    )
    ALWAYS_FILTERABLE_DATES = ("created_at", "updated_at")

    @classmethod
    def get_fields(cls):
        fields = super().get_fields()
        model = cls._meta.model
        if model is None:
            return fields
        for name in [*fields, *cls.ALWAYS_FILTERABLE_DATES]:
            try:
                field = model._meta.get_field(name)
            except FieldDoesNotExist:
                continue
            if isinstance(field, models.DateTimeField):
                extra = cls.DATETIME_LOOKUPS
            elif isinstance(field, models.DateField):
                extra = cls.DATE_LOOKUPS
            else:
                continue
            fields[name] = list(dict.fromkeys([*fields.get(name, []), *extra]))
        return fields

    def filter_genericcollection(self, queryset, name, value):
        allowed = next(
            (
                item_queryset
                for item_queryset in GenericCollection.ITEM_TYPES.values()
                if item_queryset.model is queryset.model
            ),
            None,
        )
        if allowed is None:
            return queryset.none()
        items = CollectionItem.objects.filter(
            collection_id__in=value,
            content_type=ContentType.objects.get_for_model(queryset.model),
        ).filter(
            collection_id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, GenericCollection
            )
        )
        return queryset.filter(pk__in=items.values("object_id")).filter(
            pk__in=allowed.values("pk")
        )

    @classmethod
    def filter_for_lookup(cls, field, lookup_type):
        DEFAULTS = dict(cls.FILTER_DEFAULTS)
        if hasattr(cls, "_meta"):
            DEFAULTS.update(cls._meta.filter_overrides)

        data = try_dbfield(DEFAULTS.get, field.__class__) or {}
        filter_class = data.get("filter_class")
        params = data.get("extra", lambda field: {})(field)

        # if there is no filter class, exit early
        if not filter_class:
            return None, {}

        # perform lookup specific checks
        if lookup_type == "exact" and getattr(field, "choices", None):
            return df.MultipleChoiceFilter, {"choices": field.choices, **params}

        if lookup_type == "isnull":
            data = try_dbfield(DEFAULTS.get, models.BooleanField)

            filter_class = data.get("filter_class")
            params = data.get("extra", lambda field: {})(field)
            return filter_class, params

        if lookup_type == "in":

            class ConcreteInFilter(df.BaseInFilter, filter_class):
                pass

            ConcreteInFilter.__name__ = cls._csv_filter_class_name(
                filter_class, lookup_type
            )

            return ConcreteInFilter, params

        if lookup_type == "range":

            class ConcreteRangeFilter(df.BaseRangeFilter, filter_class):
                pass

            ConcreteRangeFilter.__name__ = cls._csv_filter_class_name(
                filter_class, lookup_type
            )

            return ConcreteRangeFilter, params

        return filter_class, params

    class Meta:
        model = None  # This will be set dynamically via filterset_factory.
        filter_overrides = {
            models.ForeignKey: {
                "filter_class": df.ModelMultipleChoiceFilter,
                "extra": lambda f: {
                    "queryset": f.remote_field.model.objects.all(),
                },
            },
            models.ManyToManyField: {
                "filter_class": df.ModelMultipleChoiceFilter,
                "extra": lambda f: {
                    "queryset": f.remote_field.model.objects.all(),
                },
            },
            # ISO 8601 (incl. timezone/Z) parsing for datetime filters,
            # required by BI clients filtering on created_at/updated_at
            models.DateTimeField: {
                "filter_class": df.IsoDateTimeFilter,
            },
        }


class SmartOrderingFilter(filters.OrderingFilter):
    # Suffixes of fields ordered case-insensitively. Postgres sorts uppercase
    # before lowercase while SQLite does not, so a raw name ordering is
    # inconsistent across backends; wrapping in Lower() makes it deterministic.
    case_insensitive_suffixes = ("name",)

    def get_valid_fields(self, queryset, view, context={}):
        # Without the mapping DRF drops an annotated column as an unknown field and
        # the header silently does nothing.
        valid = list(super().get_valid_fields(queryset, view, context))
        remap = getattr(view, "ordering_remap", None) or {}
        return valid + [(key, key) for key in remap]

    def get_ordering(self, request, queryset, view):
        ordering = super().get_ordering(request, queryset, view) or []
        # Only rewrite `folder` to the related name when the model really has
        # a folder relation — views that expose a string `folder` annotation
        # (e.g. the audit log) must order on the annotation itself.
        model = getattr(queryset, "model", None)
        map_folder = True
        if model is not None:
            try:
                folder_field = model._meta.get_field("folder")
                # concrete excludes reverse accessors that happen to be
                # named "folder" (e.g. on the Folder model itself).
                map_folder = folder_field.is_relation and folder_field.concrete
            except FieldDoesNotExist:
                map_folder = False
        remap = {
            **({"folder": "folder__name"} if map_folder else {}),
            **(getattr(view, "ordering_remap", None) or {}),
        }

        def resolved(term):
            descending = term.startswith("-")
            field = term[1:] if descending else term
            targets = remap.get(field, field)
            # A column can sort on several keys in turn (e.g. a rank, then a date).
            if isinstance(targets, str):
                targets = [targets]
            return [f"-{target}" if descending else target for target in targets]

        ordering = [target for term in ordering for target in resolved(term)]
        # Offset pagination is only lossless over a total order: without a
        # unique tiebreaker, rows tied on the sort key can swap between the
        # separate queries that back each page, silently skipping or
        # duplicating objects.
        if not any(f.lstrip("-") in ("pk", "id") for f in ordering):
            ordering = [*ordering, "pk"]
        return ordering

    def filter_queryset(self, request, queryset, view):
        ordering = self.get_ordering(request, queryset, view)
        if ordering:
            nulls_last = set(getattr(view, "ordering_nulls_last", None) or ())
            return queryset.order_by(*[self._as_term(f, nulls_last) for f in ordering])
        return queryset

    def _as_term(self, term, nulls_last=frozenset()):
        descending = term.startswith("-")
        field = term[1:] if descending else term
        if field.split("__")[-1] in self.case_insensitive_suffixes:
            expr = Lower(field)
            return expr.desc() if descending else expr.asc()
        # Postgres and SQLite disagree on where NULLs land, so pin it.
        if field in nulls_last:
            expr = F(field)
            return (
                expr.desc(nulls_last=True) if descending else expr.asc(nulls_last=True)
            )
        return term


PERSONAL_FOLDER_SENTINEL = "__personal__"


def get_or_create_personal_folder(user):
    """The user's just-in-time personal (sandbox) folder. Identity is tracked
    write-once in the user's preferences; access is granted via a direct analyst
    RoleAssignment scoped to the folder."""
    from core.utils import RoleCodename
    from iam.models import Role

    prefs = dict(user.preferences or {})
    fid = prefs.get("personal_folder")
    if fid:
        folder = Folder.objects.filter(
            id=fid, content_type=Folder.ContentType.PERSONAL
        ).first()
        if folder:
            return folder

    gs = GlobalSettings.objects.filter(name="general").only("value").first()
    parent_id = gs.value.get("personal_folders_parent") if gs and gs.value else None
    parent = Folder.objects.filter(id=parent_id).first() if parent_id else None
    if parent is None:
        # Parent not configured: don't create a stray folder. Caller must handle None.
        return None

    with transaction.atomic():
        folder = Folder.objects.create(
            name=f"[PS] {(user.get_full_name() or '').strip() or user.email}",
            content_type=Folder.ContentType.PERSONAL,
            parent_folder=parent,
        )
        ra = RoleAssignment.objects.create(
            user=user,
            role=Role.objects.get(name=RoleCodename.ANALYST.value),
            is_recursive=True,
            folder=folder,
        )
        ra.perimeter_folders.add(folder)
        prefs["personal_folder"] = str(folder.id)
        user.preferences = prefs
        user.save(update_fields=["preferences"])
    return folder


def actor_prefetch(field_name: str) -> Prefetch:
    """Prefetch an ``Actor`` M2M (``authors``, ``reviewers``, ...) with its target joined in.

    ``FieldsRelatedField`` always renders ``str(actor)``, and ``Actor.__str__`` resolves
    ``.specific`` — a forward OneToOne hop to whichever of user/team/entity is set.
    A bare ``prefetch_related("authors")`` therefore trades N queries for N+1: one for
    the actors, then one per rendered actor. Measured on a page of 20 risk assessments
    with 6 actors each, authors + reviewers: 123 queries before, 3 after.

    Returns a fresh instance per call: a ``Prefetch`` may only be registered once per
    queryset, and sharing one across querysets shares its inner queryset too.
    """
    return Prefetch(
        field_name,
        queryset=Actor.objects.select_related("user", "team", "entity"),
    )


# Mirrors ``Actor.__str__``: the underlying user's full name when it has one,
# else its email, else the team's or entity's name. Lowercased so the sort
# agrees between Postgres and SQLite.
ACTOR_ORDERING_LABEL = Lower(
    Coalesce(
        Case(
            When(
                Q(user__first_name__gt="", user__last_name__gt=""),
                then=Concat("user__first_name", Value(" "), "user__last_name"),
            ),
            default=F("user__email"),
            output_field=CharField(),
        ),
        "team__name",
        "entity__name",
        output_field=CharField(),
    )
)


def annotate_actor_ordering(queryset, view, field: str = "authors"):
    """Make an ``Actor`` M2M column sortable, keyed on its first member's label.

    DRF validates ``ordering`` against concrete fields only, so a header click on
    such a column used to be dropped in silence. The view pairs this with
    ``ordering_remap = {field: f"{field}_label"}``.

    Annotated only when the request actually orders by the column: the subquery
    would otherwise ride along on every list page, including the pagination count.
    """
    params = getattr(getattr(view, "request", None), "query_params", None)
    ordering = params.get("ordering", "") if params else ""
    if field not in {term.strip().lstrip("-") for term in ordering.split(",")}:
        return queryset
    related_query_name = f"{queryset.model._meta.model_name}_{field}"
    first_label = (
        Actor.objects.filter(**{related_query_name: OuterRef("pk")})
        .annotate(_label=ACTOR_ORDERING_LABEL)
        .order_by("_label")
        .values("_label")[:1]
    )
    return queryset.annotate(**{f"{field}_label": Subquery(first_label)})


RESTRICTED_BUCKET_KEY = "_restricted"


def viewable_actor_ids(user) -> set[str]:
    """Ids of the actors *user* may see, as strings, for analytics bucketing.

    ``Actor`` has no folder of its own: its visibility is derived from
    ``view_user``/``view_team``/``view_entity`` on the underlying object, which is a
    different permission on a different subtree from the one that grants sight of
    the objects an actor is assigned to. The two sets genuinely diverge.
    """
    return {str(pk) for pk in RoleAssignment.get_viewable_object_ids(user, Actor)}


def actor_bucket_identity(actor, allowed_ids: set[str]) -> tuple[str, str | None]:
    """Bucket key and label for *actor*, anonymised when it may not be seen.

    ``list``/``retrieve`` mask unviewable related objects in
    ``BaseModelViewSet._filter_related_fields``, but an analytics ``@action``
    builds its payload by hand and never passes through it. Folding every hidden
    actor into one keyless bucket keeps the totals reconcilable with ``count``
    without naming anyone; a bucket per hidden actor would still disclose how
    many there are and how the work splits between them.
    """
    actor_id = str(actor.pk)
    if actor_id in allowed_ids:
        # Key by pk so two actors sharing a display name stay separate.
        return actor_id, str(actor)
    return RESTRICTED_BUCKET_KEY, None


def task_node_read_queryset(queryset):
    """Join in everything ``TaskNodeReadSerializer`` walks.

    Half of what a node exposes is proxied off its template — ``expected_evidence``
    and friends are properties over ``self.task_template.<m2m>`` — so the prefetch
    has to reach through ``task_template`` for the cache to be hit. The related rows
    are rendered as ``{"folder": ..., "id": ...}``, hence the inner
    ``select_related("folder")`` on each.
    """

    def scoped(model):
        return model.objects.select_related("folder")

    return queryset.select_related(
        "folder", "task_template", "task_template__folder"
    ).prefetch_related(
        # assigned_to is one of the proxied properties, not a field on the node.
        actor_prefetch("task_template__assigned_to"),
        Prefetch("evidences", queryset=scoped(Evidence)),
        # Read by get_evidence_revisions_map instead of a query per evidence.
        "evidence_revisions",
        # last_revision walks revisions in python, so they come along.
        Prefetch(
            "task_template__evidences",
            queryset=scoped(Evidence).prefetch_related("revisions"),
        ),
        Prefetch("task_template__applied_controls", queryset=scoped(AppliedControl)),
        Prefetch(
            "task_template__compliance_assessments",
            queryset=scoped(ComplianceAssessment),
        ),
        Prefetch("task_template__assets", queryset=scoped(Asset)),
        Prefetch("task_template__risk_assessments", queryset=scoped(RiskAssessment)),
        Prefetch(
            "task_template__findings_assessment", queryset=scoped(FindingsAssessment)
        ),
    )


def check_folder_add_permission(user, folder, *models):
    """Raise PermissionDenied unless *user* may create each of *models* in *folder*.

    Mirror of the check ``BaseModelSerializer.create`` performs; use it from
    actions that create objects directly through the ORM.
    """
    for model in models:
        if not RoleAssignment.is_access_allowed(
            user=user,
            perm=Permission.objects.get(codename=f"add_{model._meta.model_name}"),
            folder=folder,
        ):
            raise PermissionDenied(
                {"folder": "You do not have permission to add objects in this folder"}
            )


def check_folder_view_permission(user, folder, *models):
    """Raise PermissionDenied unless *user* may view each of *models* in *folder*."""
    for model in models:
        if not RoleAssignment.is_access_allowed(
            user=user,
            perm=Permission.objects.get(codename=f"view_{model._meta.model_name}"),
            folder=folder,
        ):
            raise PermissionDenied(
                {"folder": "You do not have permission to view objects in this folder"}
            )


def get_optimized_object_data(queryset):
    """
    Calculate folder full paths for objects in the queryset in 1 DB request.
    """
    initial_objects = list(queryset)
    if not initial_objects:
        return {}

    path_results = {}
    # Only the objects' folders and their ancestors, from the closure table
    # get_folder_full_path also relies on, not the whole Folder table.
    folder_ids = {
        getattr(obj, "folder_id", None) or getattr(obj, "parent_folder_id", None)
        for obj in initial_objects
    } - {None}
    folders = {
        f.id: f
        for f in Folder.objects.filter(
            Q(id__in=folder_ids)
            | Q(id__in=Folder.objects.filter(descendants__in=folder_ids).values("id"))
        )
    }
    for obj in initial_objects:
        path = []
        if getattr(obj, "folder_id", None):
            queue = deque([obj.folder_id])
        elif getattr(obj, "parent_folder_id", None):
            queue = deque([obj.parent_folder_id])
        else:
            continue
        while queue:
            folder_id = queue.popleft()
            folder = folders[folder_id]
            if folder.parent_folder_id:
                path.append(
                    {
                        "str": str(folder),
                        "id": folder.id,
                        "parent_id": folder.parent_folder_id,
                    }
                )
                queue.append(folder.parent_folder_id)
        path_results[obj.id] = path[::-1]  # Reverse to get root to leaf order

    return {
        "paths": path_results,
    }


class AutocompleteMixin:
    """Adds a lightweight, server-paginated ``autocomplete`` action for entity
    pickers (search/ordering/filtering come from the viewset's existing filter
    backends). A model becomes pickable by mixing this in and either setting
    ``autocomplete_fields`` (extra fields beyond id/str) or overriding
    ``autocomplete_serializer_class``. The frontend proxies ``/{model}/autocomplete``
    generically (see [model]/autocomplete/+server.ts)."""

    autocomplete_serializer_class = None
    autocomplete_fields: list[str] = []

    def get_autocomplete_serializer_class(self):
        if self.autocomplete_serializer_class:
            return self.autocomplete_serializer_class
        from core.serializers import build_autocomplete_serializer

        return build_autocomplete_serializer(self.model, self.autocomplete_fields)

    @action(detail=False, name="Lightweight autocomplete search")
    def autocomplete(self, request):
        qs = self.get_queryset()
        # The autocomplete serializer nests the folder when the model has one.
        if any(f.name == "folder" and f.is_relation for f in self.model._meta.fields):
            qs = qs.select_related("folder")
        # Selected-item hydration passes ?id=a,b,c — honor it even when the
        # model's filterset does not declare an id filter. Applied before
        # filter_queryset: the in-memory filters (translated-name viewsets)
        # return plain lists, which no longer support .filter().
        ids = request.query_params.get("id")
        if ids:
            tokens = [t for t in ids.split(",") if t]
            try:
                parsed = [UUID(t) for t in tokens]
            except ValueError:
                # Some wrapped models (e.g. auth Permission) use integer pks.
                try:
                    parsed = [int(t) for t in tokens]
                except ValueError:
                    raise DRFValidationError(
                        {"id": "expected a comma-separated id list"}
                    )
            qs = qs.filter(id__in=parsed)
        qs = self.filter_queryset(qs)
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs
        serializer_class = self.get_autocomplete_serializer_class()
        # Folder paths precomputed in one query, as list() does: otherwise each
        # row's `path` walks its folder's ancestors on its own. That query reads
        # the whole Folder table, so only serializers showing a path run it, and
        # with the base data, not a viewset's heavier, list-only additions.
        context = {}
        if any(
            isinstance(field, PathField)
            for field in serializer_class._declared_fields.values()
        ):
            context["optimized_data"] = get_optimized_object_data(objects)
        serializer = serializer_class(objects, many=True, context=context)
        data = serializer.data
        # Apply the same related-field IAM masking as list()/retrieve(): the
        # nested folder must not leak where the user lacks view access.
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)


class SparseFieldsMixin:
    """``?fields=a,b,c`` trims a GET response to a subset of the columns.

    Subtractive only, and only the top-level serializer: nested ones share this
    request's context and would be cut by the same names. An unknown name is a
    400. Reduces serialization, not the queryset's prefetching.
    """

    sparse_fields_param = "fields"
    sparse_fields_always = frozenset({"id"})

    def get_serializer(self, *args, **kwargs):
        return self.apply_sparse_fields(super().get_serializer(*args, **kwargs))

    def apply_sparse_fields(self, serializer):
        """Trim a serializer to the requested fields.

        An action building its own serializer must call this, or ``fields`` is
        silently ignored there.
        """
        request = getattr(self, "request", None)
        if request is None or request.method != "GET":
            return serializer

        raw = request.query_params.get(self.sparse_fields_param)
        if not raw:
            return serializer
        requested = {name.strip() for name in raw.split(",") if name.strip()}
        if not requested:
            return serializer

        target = getattr(serializer, "child", serializer)
        available = set(getattr(target, "fields", {}))
        unknown = requested - available
        if unknown:
            raise DRFValidationError(
                {
                    self.sparse_fields_param: (
                        f"unknown field(s): {', '.join(sorted(unknown))}"
                    )
                }
            )

        for name in available - (requested | self.sparse_fields_always):
            target.fields.pop(name)
        return serializer


class BaseModelViewSet(SparseFieldsMixin, AutocompleteMixin, viewsets.ModelViewSet):
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]
    ordering = ["created_at"]
    ordering_fields = "__all__"
    search_fields = ["name", "description"]
    filterset_fields = []
    model: type[models.Model] | None = None

    serializers_module = "core.serializers"

    @property
    def filterset_class(self):
        # Built even with no filterset_fields: GenericFilterSet still contributes the
        # created_at/updated_at ranges and the id lookup.
        if not self.model:
            return None
        return filterset_factory(
            model=self.model,
            filterset=GenericFilterSet,
            fields=self.filterset_fields or [],
        )

    def get_object_unfiltered(self):
        """get_object() without the filter backends.

        For a detail action whose own query parameters share a name with a list
        filter (``search``, ``id``): get_object() would apply them to the lookup
        of the object itself. Scoping and object permissions are unchanged."""
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        obj = generics.get_object_or_404(
            self.get_queryset(), **{self.lookup_field: self.kwargs[lookup_url_kwarg]}
        )
        self.check_object_permissions(self.request, obj)
        return obj

    @action(detail=True, name="Get the object's relation neighbourhood")
    def neighborhood(self, request, pk=None):
        """One pass over the curated relations, for the graph drawer."""
        from core.neighborhood import build

        # The action hangs off the base viewset, so the flag is checked here rather
        # than with FeatureFlagRequired — that attribute would gate every model's
        # whole API, not this one action.
        if not ff_is_enabled("relations_graph"):
            raise PermissionDenied("This feature is not enabled.")

        return Response(build(self.get_object(), request.user))

    def get_queryset(self) -> models.query.QuerySet:
        if not self.model:
            return None

        object_ids_view = None
        if self.request.method == "GET":
            if q := re.match(
                r"/api/[\w-]+/([\w-]+/)?([0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(,[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})+)",
                self.request.path,
            ):
                """"get_queryset is called by Django even for an individual object via get_object
                https://stackoverflow.com/questions/74048193/why-does-a-retrieve-request-end-up-calling-get-queryset"""
                id = UUID(q.group(1))
                if RoleAssignment.is_object_readable(self.request.user, self.model, id):
                    return self.model.objects.filter(id=id)
                else:
                    return self.model.objects.none()

        object_ids_view = RoleAssignment.get_viewable_object_ids(
            self.request.user, self.model
        )
        queryset = self.model.objects.filter(id__in=object_ids_view)

        model_fields = {f.name: f for f in self.model._meta.get_fields()}

        # Folder itself carries a *reverse* relation named "folder"; select_related
        # only accepts forward FKs, so match on the descriptor, not on the name.
        joinable = [
            name
            for name in ("folder", "parent_folder")
            if (f := model_fields.get(name)) is not None
            and f.many_to_one
            and f.concrete
        ]
        if joinable:
            queryset = queryset.select_related(*joinable)

        if "filtering_labels" in model_fields:
            queryset = queryset.prefetch_related("filtering_labels__folder")

        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["action"] = self.action
        return context

    def get_serializer_class(self, **kwargs):
        serializer_factory = SerializerFactory(
            self.serializers_module, MODULE_PATHS.get("serializers", [])
        )
        serializer_class = serializer_factory.get_serializer(
            self.model.__name__, kwargs.get("action", self.action)
        )
        logger.debug(
            "Serializer class",
            serializer_class=serializer_class,
            action=kwargs.get("action", self.action),
            viewset=self,
            module_paths=MODULE_PATHS,
        )

        return serializer_class

    COMMA_SEPARATED_UUIDS_REGEX = r"^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(,[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})*$"

    def _process_request_data(self, request: Request) -> None:
        """
        Process the request data to split comma-separated UUIDs into a list
        and handle empty list scenarios.
        """
        for field in request.data:
            # NOTE: This is due to sveltekit-superforms not coercing the value into a list when
            # the form's dataType is "form", rather than "json".
            # Typically, dataType is "form" when the form contains a file input (e.g. for evidence attachments).
            # I am not ruling out the possibility that I am doing something wrong in the frontend. (Nassim)
            # TODO: Come back to this once superForms v2 is out of alpha. https://github.com/ciscoheat/sveltekit-superforms/releases
            if isinstance(request.data[field], list) and len(request.data[field]) == 1:
                if isinstance(request.data[field][0], str) and re.match(
                    self.COMMA_SEPARATED_UUIDS_REGEX, request.data[field][0]
                ):
                    request.data[field] = request.data[field][0].split(",")
                elif not request.data[field][0]:
                    request.data[field] = []

    def _process_labels(self, labels):
        """
        Creates a FilteringLabel and replaces the value with the ID of the newly created label.
        """
        new_labels = []
        for label in labels:
            try:
                uuid.UUID(label, version=4)
                new_labels.append(label)
            except ValueError:
                new_label = FilteringLabel(label=label)
                new_label.full_clean()
                new_label.save()
                new_labels.append(str(new_label.id))
        return new_labels

    def _process_evidences(self, evidences, folder):
        """Resolve an evidence list where entries may be names instead of ids.

        A name typed into the picker declares an expected evidence that does not
        exist yet; it is created in the parent object's own folder. Reusing a name
        already taken in that folder links the existing evidence rather than
        creating a homonym nobody can tell apart.

        Both branches are authorized here rather than by the caller's serializer:
        this writes through the ORM, so it runs before the parent object's own
        add/change check and would otherwise let `add_tasktemplate` alone create
        evidence. Reuse is scoped to what the user may see, so an invisible
        evidence is never silently attached.
        """
        new_evidences = []
        viewable_ids = None
        for value in evidences or []:
            try:
                uuid.UUID(str(value), version=4)
                new_evidences.append(str(value))
                continue
            except ValueError:
                pass
            if viewable_ids is None:
                viewable_ids = set(
                    RoleAssignment.get_viewable_object_ids(self.request.user, Evidence)
                )
            evidence = Evidence.objects.filter(
                name=value, folder=folder, id__in=viewable_ids
            ).first()
            if evidence is None:
                check_folder_add_permission(self.request.user, folder, Evidence)
                evidence = Evidence(name=value, folder=folder)
                evidence.full_clean()
                evidence.save()
            new_evidences.append(str(evidence.id))
        return new_evidences

    def _process_task_template_evidences(self, request: Request) -> None:
        """Turn typed evidence names on a TaskTemplate payload into evidence ids."""
        if not request.data.get("evidences") or self.model != TaskTemplate:
            return
        folder_id = request.data.get("folder")
        if not folder_id:
            # A partial write can carry evidences without a folder; fall back to the
            # object being updated, and leave the payload alone when there is none.
            instance = self.get_object() if self.kwargs.get("pk") else None
            if instance is None:
                return
            folder = instance.folder
        else:
            folder = Folder.objects.filter(id=folder_id).first()
            if folder is None:
                return
        if hasattr(request.data, "_mutable"):
            request.data._mutable = True
        request.data["evidences"] = self._process_evidences(
            request.data["evidences"], folder=folder
        )

    def _resolve_related_model(self, source: str, *, model=None):
        """Resolve a dotted source path (e.g. 'asset.folder') to its related model,
        from the viewset's model unless the serializer is for another one."""
        model = model or self.model
        for part in source.split("."):
            if not model:
                return None
            try:
                field = model._meta.get_field(part)
            except FieldDoesNotExist:
                return None
            model = getattr(field, "related_model", None)
        return model

    def _get_fieldsrelated_map(self, serializer, *, model=None):
        """Map FieldsRelatedField serializer fields to their related models. `model`
        is the serializer's model when it is not the viewset's."""
        if hasattr(serializer, "child"):
            serializer = serializer.child
        if not hasattr(serializer, "fields"):
            return {}
        field_models = {}
        for name, field in serializer.fields.items():
            is_fields_related = isinstance(field, FieldsRelatedField)
            if not is_fields_related and hasattr(field, "child_relation"):
                is_fields_related = isinstance(field.child_relation, FieldsRelatedField)
            if not is_fields_related:
                continue
            source = field.source if field.source not in (None, "*") else name
            related_model = self._resolve_related_model(source, model=model)
            if related_model:
                field_models[name] = related_model
        return field_models

    def _mask_related_objects(self, serializer, *, model=None):
        """The serializer's data, with the related objects the user cannot view
        masked as in `list` and `retrieve`. For actions that build their own
        response; `model` as in `_get_fieldsrelated_map`."""
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer, model=model)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
            data = self._filter_related_fields(data, field_models, allowed_ids)
        return data

    def _masked_reader(self, *serializer_classes):
        """`_mask_related_objects` for a response built from many serializers:
        a function giving the masked data of a serializer of one of
        `serializer_classes`, what the user may view being worked out once."""
        field_models = {
            serializer_class: self._get_fieldsrelated_map(
                serializer_class(), model=serializer_class.Meta.model
            )
            for serializer_class in serializer_classes
        }
        allowed_ids = self._get_accessible_ids_map(
            {related for fields in field_models.values() for related in fields.values()}
        )

        def read(serializer):
            serializer_class = type(getattr(serializer, "child", serializer))
            return self._filter_related_fields(
                serializer.data, field_models[serializer_class], allowed_ids
            )

        return read

    def _viewable_actors(self, **filters):
        """Read data of the actors matching `filters` that the user can view: the
        options of an owner or assignee filter."""
        actors = Actor.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(self.request.user, Actor),
            **filters,
        ).distinct()
        return ActorReadSerializer(actors, many=True).data

    def _user_can_view_all(self, model) -> bool:
        """Return `True` if the user has the `"view_{model.__name__.lower()}"` permission on the root `Folder`, or return `False` otherwise.`"""
        user = self.request.user
        if not getattr(user, "is_authenticated", False):
            return False

        name = model.__name__.lower()
        perm_codename = f"view_{name}"

        if name == "actor":
            return all(self._user_can_view_all(model) for model in (User, Team, Entity))

        role_assignments = RoleAssignment.get_role_assignments_from_user(user)
        root_folder = Folder.get_root_folder()

        view_all_role_assignments = role_assignments.filter(
            perimeter_folders=root_folder,
            role__permissions__codename=perm_codename,
            is_recursive=True,
        )
        can_user_view_all = view_all_role_assignments.exists()
        return can_user_view_all

    def _get_accessible_ids_map(self, related_models):
        """Return visible object IDs per related model for the current user.

        Returns `None` for models the user can fully view (post-filter
        skips them) or for models that aren't IAM-scoped at all.
        """
        allowed = {}
        for model in related_models:
            # Fast path: skip the IAM scan when the user can see every
            # instance of this model.
            if self._user_can_view_all(model):
                allowed[model] = None
                continue
            try:
                ids = RoleAssignment.get_viewable_object_ids(self.request.user, model)
            except NotImplementedError, Permission.DoesNotExist:
                # Model does not support IAM scoping; skip filtering
                allowed[model] = None
                continue
            allowed[model] = {str(item_id) for item_id in ids}
        return allowed

    def _extract_related_id(self, item):
        """Extract a related object ID from a field payload."""
        if isinstance(item, dict):
            value = item.get("id")
        else:
            value = item
        if value is None:
            return None
        return str(value)

    def _placeholder_for(self, item):
        """Create a placeholder for a hidden related object."""
        if isinstance(item, dict):
            return {}
        return ""

    def _filter_related_fields(self, data, field_models, allowed_ids):
        """Mask related fields the current user is not allowed to see."""
        # Fast path: nothing to mask if every related model is unrestricted
        # for this user — avoids the per-row Python walk on list responses.
        if not any(v is not None for v in allowed_ids.values()):
            return data
        if isinstance(data, list):
            return [
                self._filter_related_fields(item, field_models, allowed_ids)
                for item in data
            ]
        if not isinstance(data, dict):
            return data

        current_user_id = (
            str(self.request.user.id) if self.request.user.is_authenticated else None
        )

        for field_name, related_model in field_models.items():
            allowed = allowed_ids.get(related_model)
            if allowed is None:
                continue
            value = data.get(field_name)
            if isinstance(value, list):
                filtered = []
                for item in value:
                    item_id = self._extract_related_id(item)
                    # Always include current user
                    if (
                        not item_id
                        or item_id in allowed
                        or (
                            related_model.__name__ == "User"
                            and item_id == current_user_id
                        )
                    ):
                        filtered.append(item)
                    else:
                        filtered.append(self._placeholder_for(item))
                data[field_name] = filtered
            elif isinstance(value, dict):
                item_id = self._extract_related_id(value)
                # Always include current user
                if (
                    item_id
                    and item_id not in allowed
                    and not (
                        related_model.__name__ == "User" and item_id == current_user_id
                    )
                ):
                    data[field_name] = self._placeholder_for(value)
        return data

    def list(self, request, *args, **kwargs):
        """
        Override the list method to inject optimized data into the serializer context.
        """
        queryset: models.QuerySet = self.filter_queryset(self.get_queryset())

        page = self.paginate_queryset(queryset)

        objects = page if page is not None else queryset
        # 1. Perform the bulk calculation for the current page (or entire set if not paginated)
        optimized_data = self._get_optimized_object_data(objects)

        # 2. Pass the data to the serializer via context
        context = self.get_serializer_context()

        context["optimized_data"] = optimized_data
        if page is not None:
            serializer = self.get_serializer(page, many=True, context=context)
            data = serializer.data

            field_models = self._get_fieldsrelated_map(serializer)
            if field_models:
                allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
                data = self._filter_related_fields(data, field_models, allowed_ids)

            return self.get_paginated_response(data)

        serializer = self.get_serializer(queryset, many=True, context=context)
        data = serializer.data

        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
            data = self._filter_related_fields(data, field_models, allowed_ids)

        return Response(data)

    def retrieve(self, request, *args, **kwargs):
        """Return a single object with unauthorized related fields masked."""
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
            data = self._filter_related_fields(data, field_models, allowed_ids)
        return Response(data)

    def perform_create(self, serializer):
        instance = serializer.save()
        dispatch_webhook_event(instance, "created", serializer=serializer)
        return instance

    def perform_update(self, serializer):
        instance = serializer.save()
        dispatch_webhook_event(instance, "updated", serializer=serializer)
        return instance

    def cascade_preclear(self, instance):
        """Querysets to delete before `instance` cascades, for trees Django
        refuses to collect: a PROTECT reference between two children of one
        parent is a ProtectedError even though deleting the parent removes
        both. Listed here rather than in a perform_destroy override so the
        cascade_info preview excludes them too and cannot refuse a delete that
        would succeed."""
        return []

    def cascade_extra_deletions(self, instance):
        """Objects a `destroy` override removes on top of the ORM cascade, for
        links Django would only SET_NULL. Listed here so the cascade_info
        preview reports them as deleted instead of "kept, loses a link"."""
        return []

    def perform_destroy(self, instance):
        # resolve for "destroy" explicitly so batch_action can call this too
        serializer_class = self.get_serializer_class(action="destroy")
        serializer = serializer_class(instance, context=self.get_serializer_context())
        with transaction.atomic():
            for queryset in self.cascade_preclear(instance):
                queryset.delete()
            serializer.delete(instance)
        try:
            dispatch_webhook_event(instance, "deleted")
        except Exception:
            logger.error("Webhook dispatch failed on delete", exc_info=True)

    def create(self, request: Request, *args, **kwargs) -> Response:
        self._process_request_data(request)
        if request.data.get("folder") == PERSONAL_FOLDER_SENTINEL:
            if not general_setting_is_enabled("personal_folders"):
                return Response(
                    {"folder": ["Personal domains are not enabled."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            personal = get_or_create_personal_folder(request.user)
            if personal is None:
                return Response(
                    {
                        "folder": [
                            "Personal domains are not configured. "
                            "Ask an administrator to set the personal domains parent."
                        ]
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if hasattr(request.data, "_mutable"):
                request.data._mutable = True
            request.data["folder"] = str(personal.id)
        if request.data.get("filtering_labels"):
            request.data["filtering_labels"] = self._process_labels(
                request.data["filtering_labels"]
            )
        self._process_task_template_evidences(request)
        return super().create(request, *args, **kwargs)

    def update(self, request: Request, *args, **kwargs) -> Response:
        self._process_task_template_evidences(request)

        # NOTE: Handle filtering_labels field - SvelteKit SuperForms behavior inconsistency:
        # Forms with file inputs (like Evidence attachments) use dataType="form" and omit empty fields
        # Forms without file inputs use dataType="json" and send empty arrays []
        # When the field is missing, we need to explicitly clear the labels by passing empty list to serializer
        if hasattr(self.model, "_meta") and "filtering_labels" in [
            f.name for f in self.model._meta.get_fields()
        ]:
            if "filtering_labels" in request.data:
                labels = request.data.get("filtering_labels")
                if labels:
                    # Make request.data mutable if needed (e.g., for multipart/form-data)
                    if hasattr(request.data, "_mutable"):
                        request.data._mutable = True
                    request.data["filtering_labels"] = self._process_labels(labels)

        return super().update(request, *args, **kwargs)

    def partial_update(self, request: Request, *args, **kwargs) -> Response:
        self._process_request_data(request)
        self._process_task_template_evidences(request)
        return super().partial_update(request, *args, **kwargs)

    def get_protected_error_response_data(
        self, instance, error: ProtectedError
    ) -> dict:
        """
        Build the JSON body returned when a delete is blocked by an
        on_delete=PROTECT foreign key. Override in a subclass to describe the
        blockers more specifically (see EntityViewSet, ElementaryActionViewSet);
        the default here falls back to Django's own protected_objects so it
        stays accurate for whichever relation actually blocked the delete.

        Only blockers the caller may view are named: delete_<model> doesn't
        imply view_<other-model> (e.g. delete_folder without view_killchain),
        so an unfiltered protected_objects would leak the existence/name of
        objects the caller otherwise couldn't see.
        """
        # Django only raises ProtectedError with a non-empty protected_objects,
        # so `protected_objects` is never empty here.
        protected_objects = list(error.protected_objects)
        visible_objects = [
            obj for obj in protected_objects if self._is_visible_to_requester(obj)
        ]

        if not visible_objects:
            return {
                "detail": (
                    f"Cannot delete this {instance._meta.verbose_name} "
                    f"('{instance}'): it is still referenced by other objects. "
                    "Remove those references first."
                )
            }

        names = ", ".join(str(obj) for obj in visible_objects[:10])
        if len(visible_objects) > 10:
            names += ", ..."
        hidden_count = len(protected_objects) - len(visible_objects)
        if hidden_count:
            names += f", and {hidden_count} more you don't have access to"
        return {
            "detail": (
                f"Cannot delete this {instance._meta.verbose_name} "
                f"('{instance}'): it is still referenced by other objects "
                f"({names}). Remove those references first."
            )
        }

    def _is_visible_to_requester(self, obj) -> bool:
        folder = Folder.get_folder(obj)
        if folder is None:
            return False
        try:
            perm = Permission.objects.get(codename=f"view_{obj._meta.model_name}")
        except Permission.DoesNotExist:
            return False
        return RoleAssignment.is_access_allowed(
            user=self.request.user, perm=perm, folder=folder
        )

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        self._process_request_data(request)
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError as e:
            # Collector.collect() raises ProtectedError before any row is
            # deleted, so the instance is guaranteed to still exist here —
            # fetch it only on this (already slow) error path rather than on
            # every delete, to avoid an extra get_object() call/permission
            # check on the success path (and extra lock-hold time for
            # subclasses that wrap destroy() in a transaction, e.g. UserViewSet).
            instance = self.get_object()
            return Response(
                self.get_protected_error_response_data(instance, e),
                status=status.HTTP_409_CONFLICT,
            )

    @action(detail=False, methods=["post"], url_path="batch-action")
    def batch_action(self, request):
        """
        Perform a batch action on multiple objects.
        Uses the IAM-filtered queryset and serializers to respect permissions
        and validation, mirroring the standard partial_update / destroy flows.

        Payload: { "action": "delete"|"change_field"|"change_m2m"|"add_m2m"|"remove_m2m"|"change_folder",
                   "ids": [...], "field": "<field_name>", "value": ... }
        """
        action_type = request.data.get("action")
        ids = request.data.get("ids", [])
        value = request.data.get("value")
        field_name = request.data.get("field")

        valid_actions = (
            "delete",
            "change_field",
            "change_m2m",
            "add_m2m",
            "remove_m2m",
            "change_folder",
        )
        if action_type not in valid_actions:
            return Response(
                {"error": "Invalid action type"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not ids:
            return Response(
                {"error": "No ids provided"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(ids) > BATCH_SIZE_LIMIT:
            return Response(
                {"error": "too many ids", "max": BATCH_SIZE_LIMIT},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Use the IAM-filtered queryset (same as get_object() in update/destroy)
        queryset = self.get_queryset()
        objects_by_id = {str(o.id): o for o in queryset.filter(id__in=ids)}

        # Resolve the required permission for the action type
        perm_codename = (
            f"delete_{self.model._meta.model_name}"
            if action_type == "delete"
            else f"change_{self.model._meta.model_name}"
        )
        required_perm = Permission.objects.get(codename=perm_codename)

        # Resolve the write serializer once for all update operations
        if action_type != "delete":
            serializer_class = self.get_serializer_class(action="partial_update")
            target_field = "folder" if action_type == "change_folder" else field_name
            field = (
                serializer_class().fields.get(target_field) if target_field else None
            )
            if field is None or field.read_only:
                return Response(
                    {"error": f"field not editable: {target_field}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if action_type in ("add_m2m", "remove_m2m") and not isinstance(
                field, ManyRelatedField
            ):
                return Response(
                    {"error": f"not a many-to-many field: {target_field}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        succeeded = []
        failed = []

        for obj_id in ids:
            obj = objects_by_id.get(str(obj_id))
            if obj is None:
                failed.append(
                    {
                        "id": str(obj_id),
                        "error": "Object not found or access denied",
                    }
                )
                continue

            if not RoleAssignment.is_access_allowed(
                user=request.user,
                perm=required_perm,
                folder=Folder.get_folder(obj),
            ):
                failed.append(
                    {
                        "id": str(obj_id),
                        "name": str(obj),
                        "error": "Permission denied",
                    }
                )
                continue

            # Built-in / library objects are immutable through the API (mirrors the
            # object-permission guard); skip any mutating batch action on them.
            if getattr(obj, "builtin", False) or getattr(obj, "urn", None):
                failed.append(
                    {
                        "id": str(obj_id),
                        "name": str(obj),
                        "error": "Cannot modify builtin object",
                    }
                )
                continue

            try:
                if action_type == "delete":
                    self.perform_destroy(obj)

                else:
                    # Build data dict for the serializer
                    if action_type == "change_folder":
                        data = {"folder": value}
                    elif action_type in ("change_m2m", "add_m2m", "remove_m2m"):
                        # read-modify-write is racy vs concurrent writers, accepted: serializer validation (IAM/lock) outweighs cbe008798's atomic .add()/.remove()
                        target = {
                            str(i)
                            for i in (value if isinstance(value, list) else [value])
                        }
                        if action_type != "change_m2m":
                            current = {
                                str(pk)
                                for pk in getattr(obj, field_name).values_list(
                                    "pk", flat=True
                                )
                            }
                            target = (
                                current | target
                                if action_type == "add_m2m"
                                else current - target
                            )
                        data = {field_name: list(target)}
                    else:  # change_field
                        data = {field_name: value}

                    # Go through the serializer for validation + save,
                    # and perform_update for webhook dispatch
                    serializer = serializer_class(
                        obj,
                        data=data,
                        partial=True,
                        context=self.get_serializer_context(),
                    )
                    if not serializer.is_valid():
                        failed.append(
                            {
                                "id": str(obj_id),
                                "name": str(obj),
                                "error": serializer.errors,
                            }
                        )
                        continue
                    self.perform_update(serializer)

                succeeded.append({"id": str(obj_id), "name": str(obj)})

            except PermissionDenied as e:
                failed.append(
                    {
                        "id": str(obj_id),
                        "name": str(obj),
                        "error": e.detail
                        if hasattr(e, "detail")
                        else "Permission denied",
                    }
                )
            except DRFValidationError as e:
                failed.append({"id": str(obj_id), "name": str(obj), "error": e.detail})
            except Exception:
                logger.error("Batch action failed for %s", obj_id, exc_info=True)
                failed.append(
                    {
                        "id": str(obj_id),
                        "name": str(obj),
                        "error": "Unexpected error",
                    }
                )

        return Response({"succeeded": succeeded, "failed": failed})

    @action(detail=True, methods=["get"], url_path="cascade-info")
    def cascade_info(self, request, pk=None):
        """
        Cascade preview:
        - deleted: objects actually deleted by cascade
        - affected: objects not deleted but whose relationships will be removed (through rows, SET_NULL, local links)
        """
        instance = self.get_object()

        # This previews a deletion, so it must require the permission to delete —
        # get_object() only proves the caller may view the parent, and roles such
        # as respondent or auditee hold view_folder without view_user/view_asset.
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(
                codename=f"delete_{self.model._meta.model_name}"
            ),
            folder=Folder.get_folder(instance),
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        collector = NestedObjects(using=router.db_for_write(instance))
        collector.collect([instance])

        scope_folder = (
            instance if isinstance(instance, Folder) else Folder.get_folder(instance)
        )
        in_scope_folder_ids = set()
        if scope_folder is not None:
            in_scope_folder_ids = {str(scope_folder.id)} | {
                str(f.id) for f in scope_folder.get_sub_folders()
            }
        viewable_folder_ids = {
            str(fid)
            for fid in RoleAssignment.get_viewable_object_ids(request.user, Folder)
        }

        def is_visible(obj):
            folder = Folder.get_folder(obj)
            if folder is None:
                return True
            folder_id = str(folder.id)
            return folder_id in in_scope_folder_ids or folder_id in viewable_folder_ids

        skip_model_names = {
            "Token",
            "AuthToken",
            "EmailAddress",
            "Session",
            "RequirementAssessment",
            "LogEntry",
            "Folder",
            "Permission",
            "LibraryFilteringLabel",
        }
        skip_model_classes = set()

        def is_hidden_model(model):
            return (skip_model_classes and model in skip_model_classes) or (
                not skip_model_classes and model.__name__ in skip_model_names
            )

        # Build index of concrete objects that will be deleted
        # Excludes the previewed object only, not its whole model: a
        # self-referential cascade would otherwise hide every descendant.
        def is_the_subject(model, obj):
            return model is type(instance) and str(getattr(obj, "pk", "")) == str(
                instance.pk
            )

        # Roots a destroy override deletes explicitly cascade like the subject.
        extra_roots = list(self.cascade_extra_deletions(instance))
        if extra_roots:
            extra_collector = NestedObjects(using=router.db_for_write(instance))
            extra_collector.collect(extra_roots)
            for model, objs in extra_collector.model_objs.items():
                collector.model_objs.setdefault(model, set()).update(objs)
            # PROTECT/RESTRICT blockers on the extra roots stop the real
            # delete too, so they belong in the blocked bucket with the rest.
            collector.protected.update(extra_collector.protected)

        deleted_index = set()
        for model, objs in collector.model_objs.items():
            if getattr(model._meta, "auto_created", False):
                continue  # skip through rows here; we will bubble endpoints separately
            for o in objs:
                if is_the_subject(model, o):
                    continue
                deleted_index.add((model.__name__, str(getattr(o, "pk", ""))))

        def add_grouped(bucket, obj):
            model = obj.__class__
            if is_hidden_model(model):
                return
            if not is_visible(obj):
                return
            key = model.__name__
            pk = str(getattr(obj, "pk", "")) or ""
            if (key, pk) in bucket["_seen"]:
                return

            if key == "RoleAssignment":
                role_name = getattr(getattr(obj, "role", None), "name", "") or ""
                if getattr(obj, "user", None):
                    display = f"{role_name} → {getattr(obj.user, 'email', '')}"
                elif getattr(obj, "user_group", None):
                    display = f"{role_name} → {getattr(obj.user_group, 'name', '')}"
                else:
                    display = role_name
            else:
                display = (
                    getattr(obj, "name", None)
                    or getattr(obj, "email", None)
                    or str(obj)
                )

            group = bucket["by_model"].setdefault(
                key,
                {
                    "model": key,
                    "verbose_name": str(model._meta.verbose_name),
                    "objects": [],
                },
            )
            group["objects"].append({"id": pk, "name": display})
            bucket["_seen"].add((key, pk))

        def finalize(bucket):
            groups = list(bucket["by_model"].values())
            for g in groups:
                g["objects"].sort(key=lambda o: (o["name"] or "").lower())
            groups.sort(key=lambda g: (g.get("verbose_name") or g["model"]).lower())
            count = sum(len(g["objects"]) for g in groups)
            return groups, count

        deleted_bucket = {"by_model": {}, "_seen": set()}
        affected_bucket = {"by_model": {}, "_seen": set()}
        blocked_bucket = {"by_model": {}, "_seen": set()}

        # Cleared before the cascade (see cascade_preclear), so gone by the
        # time the PROTECT would be evaluated.
        precleared_index = set()
        for queryset in self.cascade_preclear(instance):
            pre_collector = NestedObjects(using=router.db_for_write(instance))
            pre_collector.collect(list(queryset))
            for model, objs in pre_collector.model_objs.items():
                for o in objs:
                    precleared_index.add((model.__name__, str(getattr(o, "pk", ""))))

        # 0) PROTECT/RESTRICT references: NestedObjects.collect() swallows the
        # ProtectedError and parks the blockers here.
        for obj in getattr(collector, "protected", ()):
            if is_hidden_model(type(obj)) or not is_visible(obj):
                continue
            if (type(obj).__name__, str(getattr(obj, "pk", ""))) in precleared_index:
                continue
            add_grouped(blocked_bucket, obj)

        # 1) Concrete deletions
        through_rows = []
        for model, instances in collector.model_objs.items():
            if getattr(model._meta, "auto_created", False):
                through_rows.append((model, list(instances)))
                continue
            if is_hidden_model(model):
                continue
            for obj in instances:
                if is_the_subject(model, obj):
                    continue
                add_grouped(deleted_bucket, obj)

        # 2) Bubble endpoints from through rows (M2M join tables)
        for through_model, t_instances in through_rows:
            # Join tables have ≥2 FKs; skip others
            fk_fields = [
                f
                for f in through_model._meta.fields
                if isinstance(f, ForeignKey) and getattr(f, "remote_field", None)
            ]
            if len(fk_fields) < 2:
                continue

            for t in t_instances:
                endpoints = []
                for fk in fk_fields:
                    try:
                        rel_obj = getattr(t, fk.name, None)
                    except Exception:
                        rel_obj = None
                    if not rel_obj:
                        continue
                    if isinstance(rel_obj, type(instance)):
                        continue
                    if getattr(rel_obj._meta, "auto_created", False):
                        continue
                    endpoints.append(rel_obj)

                for ep in endpoints:
                    key = ep.__class__.__name__
                    pk = str(getattr(ep, "pk", "")) or ""
                    if (key, pk) in deleted_index:
                        add_grouped(deleted_bucket, ep)
                    else:
                        add_grouped(affected_bucket, ep)

        # 2b) Incoming updates (SET_NULL/DEFAULT) from Django's plan
        updates = getattr(collector, "field_updates", {})

        def _iter_objs(maybe_iter):
            if maybe_iter is None:
                return
            if isinstance(maybe_iter, QuerySet):
                for x in maybe_iter.iterator():
                    yield x
            else:
                for x in maybe_iter:
                    yield x

        for key, ops in updates.items():
            # Shape A: (field, value) -> [objs, ...]
            if isinstance(key, tuple) and len(key) == 2:
                field, value = key
                for objs in ops or []:
                    for o in _iter_objs(objs):
                        model = field.model  # model whose rows will be updated
                        pair = (model.__name__, str(getattr(o, "pk", "")) or "")
                        if pair not in deleted_index:
                            # If you want only SET_NULL cases: if value is None: ...
                            add_grouped(affected_bucket, o)
            # Shape B: model -> [(field, value, objs) ...]
            elif isinstance(ops, (list, tuple)) and ops and isinstance(ops[0], tuple):
                for item in ops:
                    if len(item) == 3:
                        field, value, objs = item
                    elif len(item) == 2:
                        field, objs = item
                        value = None
                    else:
                        continue
                    for o in _iter_objs(objs):
                        model = field.model
                        pair = (model.__name__, str(getattr(o, "pk", "")) or "")
                        if pair not in deleted_index:
                            add_grouped(affected_bucket, o)
            else:
                # Unknown shape; ignore safely
                pass

        # 2c) Outgoing links from the instance (FK/O2O/M2M)
        for f in instance._meta.get_fields():
            if getattr(f, "auto_created", False):
                continue  # skip reverse relations

            # Local FK/O2O targets: will remain but lose the link to this instance.
            if isinstance(f, (ForeignKey, OneToOneField)):
                try:
                    rel_obj = getattr(instance, f.name, None)
                except Exception:
                    rel_obj = None
                if rel_obj:
                    key = rel_obj.__class__.__name__
                    pk = str(getattr(rel_obj, "pk", "")) or ""
                    if (key, pk) not in deleted_index:
                        add_grouped(affected_bucket, rel_obj)

            # Local M2M targets: will remain; join rows are removed.
            elif isinstance(f, ManyToManyField):
                try:
                    manager = getattr(instance, f.name)
                    for rel_obj in manager.all():
                        key = rel_obj.__class__.__name__
                        pk = str(getattr(rel_obj, "pk", "")) or ""
                        if (key, pk) not in deleted_index:
                            add_grouped(affected_bucket, rel_obj)
                except Exception:
                    pass

        # 3) Sort and respond
        deleted_groups, deleted_count = finalize(deleted_bucket)
        affected_groups, affected_count = finalize(affected_bucket)
        blocked_groups, blocked_count = finalize(blocked_bucket)

        def flatten(groups):
            return [
                {
                    "model": g["verbose_name"] or g["model"],
                    "name": o["name"],
                    "id": o["id"],
                }
                for g in groups
                for o in g["objects"]
            ]

        payload = {
            "deleted": {
                "count": deleted_count,
                "grouped_objects": deleted_groups,
                "related_objects": flatten(deleted_groups),
                "message": "The following objects will be permanently deleted.",
                "level": "warning",
            },
            "affected": {
                "count": affected_count,
                "grouped_objects": affected_groups,
                "related_objects": flatten(affected_groups),
                "message": "These objects will NOT be deleted but will lose one or more relationships.",
                "level": "info",
            },
            "blocked": {
                "count": blocked_count,
                "grouped_objects": blocked_groups,
                "related_objects": flatten(blocked_groups),
                "message": "Deletion is blocked while these objects still reference this one.",
                "level": "error",
            },
        }
        return Response(payload)

    def _get_optimized_object_data(self, queryset):
        """Serializer context for list(); viewsets extend it with their own data."""
        return get_optimized_object_data(queryset)

    class Meta:
        abstract = True

    @action(detail=True, name="Get write data")
    def object(self, request, pk):
        serializer_class = self.get_serializer_class(action="update")

        return Response(
            serializer_class(
                super().get_object(), context=self.get_serializer_context()
            ).data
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


# Risk Assessment


def inactive_assessment_filter(parent: str):
    """Yes/no on the parent assessment being a draft (no status) or deprecated,
    as the analytics summary leaves them out."""

    def method(queryset, name, value):
        inactive = inactive_parent(parent)
        return queryset.filter(inactive) if value else queryset.exclude(inactive)

    return df.BooleanFilter(method=method, label="Draft or deprecated assessment")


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
    search_fields = ["ref_id", "name", "provider", "description"]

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
            "dora_licenced_activity",
            "dora_criticality_assessment",
            "dora_discontinuing_impact",
            "organisation_objectives",
            "lifecycle_stage",
        ]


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


class AssetViewSet(IntegrationLinkViewSetMixin, ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows assets to be viewed or edited.
    """

    model = Asset
    filterset_class = AssetFilter
    filter_backends = [
        CustomFieldSearchFilter if b is filters.SearchFilter else b
        for b in BaseModelViewSet.filter_backends
    ] + [CustomFieldFilterBackend]
    search_fields = ["name", "description", "ref_id", "folder__name"]
    ordering = ["folder__name", "name"]
    autocomplete_fields = ["type"]

    def get_queryset(self) -> models.query.QuerySet:
        qs = (
            super()
            .get_queryset()
            .select_related("asset_class", "folder", "lifecycle_stage")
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

    def _get_fieldsrelated_map(self, serializer):
        """`children_assets` names every asset below this one, including ones the
        user cannot see: it is masked like the direct links."""
        return {**super()._get_fieldsrelated_map(serializer), "children_assets": Asset}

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
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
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
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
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
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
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
        },
        "wrap_columns": ["name", "description", "observation"],
        "filename": "assets_export",
        "select_related": ["folder", "asset_class", "lifecycle_stage"],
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


class FilteringLabelViewSet(BaseModelViewSet):
    """
    API endpoint that allows labels to be viewed or edited.
    """

    model = FilteringLabel
    filterset_class = FilteringLabelFilterSet
    search_fields = ["label"]
    ordering = ["label"]

    def get_queryset(self):
        queryset = super().get_queryset().select_related("folder")
        params = self.request.query_params
        if self.action == "list" and (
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


class RiskAssessmentViewSet(XRaysMixin, BaseModelViewSet):
    """
    API endpoint that allows risk assessments to be viewed or edited.
    """

    model = RiskAssessment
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

                row = [
                    scenario.ref_id,
                    assets,
                    threats,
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

            entry = {
                "ref_id": escape_excel_formula(scenario.ref_id),
                "assets": assets,
                "threats": threats,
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
            scenarios = selection.scenarios.prefetch_related(
                "threats",
                "assets",
                "applied_controls",
                "existing_applied_controls",
                actor_prefetch("owner"),
            ).order_by("ref_id")
            for scenario in scenarios:
                scenario.strength_of_knowledge = RiskScenario.DEFAULT_SOK_OPTIONS[
                    scenario.strength_of_knowledge
                ]["name"]

            general_settings = GlobalSettings.objects.filter(name="general").first()
            settings_value = general_settings.value if general_settings else {}
            ff_settings = GlobalSettings.objects.filter(
                name=GlobalSettings.Names.FEATURE_FLAGS
            ).first()
            feature_flags = ff_settings.value if ff_settings else {}

            lang = request.user.preferences.get("lang") or "en"
            payload = risk_assessment_context(
                risk_assessment,
                scenarios,
                build_scenario_clusters(
                    risk_assessment,
                    include_inherent=feature_flags.get("inherent_risk", False),
                    scenarios=selection.scenarios,
                ),
                swap_axes=settings_value.get("risk_matrix_swap_axes", False),
                flip_vertical=settings_value.get("risk_matrix_flip_vertical", False),
                lang=lang,
                label_standard=settings_value.get("risk_matrix_labels", "ISO"),
                use_risk_category_label=settings_value.get(
                    "use_risk_category_label", False
                ),
                tz=get_report_timezone(),
                readable=ViewableFilter(request.user).allows,
            )
            payload["selection"] = selection_report_context(
                selection, risk_assessment.risk_scenarios.count(), request.user
            )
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
                    )

                if duplicate_risk_assessment.folder in [risk_assessment.folder] + [
                    folder for folder in risk_assessment.folder.get_sub_folders()
                ]:
                    duplicate_scenario.owner.set(scenario.owner.all())

                duplicate_scenario.save()

            duplicate_risk_assessment.save()
            return Response(
                {
                    "results": RiskAssessmentReadSerializer(
                        duplicate_risk_assessment
                    ).data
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


def convert_date_to_timestamp(date):
    """
    Converts a date object (datetime.date) to a Linux timestamp.
    It creates a datetime object for the date at midnight and makes it timezone-aware.
    """
    if date:
        date_as_datetime = datetime.combine(date, datetime.min.time())
        aware_datetime = pytz.UTC.localize(date_as_datetime)
        return int(time.mktime(aware_datetime.timetuple())) * 1000
    return None


APPLIED_CONTROL_LINKED_FIELDS = [
    ("requirement_assessments", "Requirement Assessments"),
    ("risk_scenarios", "Risk Scenarios"),
    ("risk_scenarios_e", "Risk Scenarios (existing)"),
    ("findings", "Findings"),
    ("evidences", "Evidences"),
    ("vulnerabilities", "Vulnerabilities"),
    ("stakeholders", "Stakeholders"),
    ("processings", "Processings"),
    ("data_breaches_remediated", "Data Breaches"),
    ("quantitative_risk_hypotheses_existing", "CRQ Hypotheses (existing)"),
    ("quantitative_risk_hypotheses_added", "CRQ Hypotheses (added)"),
    ("quantitative_risk_hypotheses_removed", "CRQ Hypotheses (removed)"),
    ("assetassessment", "Asset Assessments"),
    ("task_templates", "Task Templates"),
    ("incidents", "Incidents"),
    ("comments", "Comments"),
]

APPLIED_CONTROL_LINKED_FIELD_NAMES = [f[0] for f in APPLIED_CONTROL_LINKED_FIELDS]


def request_viewable_folders(request):
    """
    The folders a filter may offer as choices: those the requester can view.
    django-filter passes no request when a filter is built outside a view;
    nobody is asking then, so nothing is a valid choice.
    """
    if request is None:
        return Folder.objects.none()
    return Folder.objects.filter(
        id__in=RoleAssignment.get_viewable_object_ids(request.user, Folder)
    )


class AppliedControlFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    reference_control = df.ModelMultipleChoiceFilter(
        queryset=ReferenceControl.objects.all()
    )

    todo = df.BooleanFilter(method="filter_todo")
    to_review = df.BooleanFilter(method="filter_to_review")
    compliance_assessments = df.ModelMultipleChoiceFilter(
        method="filter_compliance_assessments",
        queryset=ComplianceAssessment.objects.all(),
    )
    risk_assessments = df.ModelMultipleChoiceFilter(
        method="filter_risk_assessments",
        queryset=RiskAssessment.objects.all(),
    )
    findings_assessments = df.ModelMultipleChoiceFilter(
        method="filter_findings_assessments",
        queryset=FindingsAssessment.objects.all(),
    )
    status = df.MultipleChoiceFilter(
        choices=AppliedControl.Status.choices, lookup_expr="icontains"
    )
    # The promises live in their own table, so this reaches through the live cycle.
    commitment_state = CommitmentStateFilter(
        choices=Commitment.State.choices, label="Commitment state"
    )
    is_assigned = df.BooleanFilter(method="filter_is_assigned")
    misses_target_treatment_date = df.BooleanFilter(
        method="filter_misses_target_treatment_date"
    )
    # Controls covered by the control plan of a domain: linked to an enabled
    # recurrent task living in that domain, wherever the control itself lives.
    # With include_subfolders=true, tasks below the domain count too.
    include_subfolders = df.BooleanFilter(method="filter_noop")
    # Only viewable domains are valid choices, so a hidden domain's id gets the
    # same 400 as a made-up one.
    recurrent_task_folder = df.ModelChoiceFilter(
        queryset=request_viewable_folders,
        method="filter_recurrent_task_folder",
    )
    linked_models = df.MultipleChoiceFilter(
        choices=[("--", "--")] + APPLIED_CONTROL_LINKED_FIELDS,
        method="filter_linked_models",
        label="Linked models",
    )
    # Nullable choice filters that support filtering for unset values using "--"
    category = NullableChoiceFilter(choices=AppliedControl.CATEGORY)
    exclude_category = df.MultipleChoiceFilter(
        field_name="category", choices=AppliedControl.CATEGORY, exclude=True
    )
    csf_function = NullableChoiceFilter(choices=AppliedControl.CSF_FUNCTION)
    priority = NullableChoiceFilter(choices=AppliedControl.PRIORITY)
    effort = NullableChoiceFilter(choices=AppliedControl.EFFORT)
    control_impact = NullableChoiceFilter(choices=AppliedControl.IMPACT)

    def filter_findings_assessments(self, queryset, name, value):
        if value:
            findings_assessments = FindingsAssessment.objects.filter(
                id__in=[x.id for x in value]
            )
            if len(findings_assessments) == 0:
                return queryset
            findings = chain.from_iterable(
                [fa.findings.all() for fa in findings_assessments]
            )
            return queryset.filter(findings__in=findings).distinct()
        return queryset

    def filter_risk_assessments(self, queryset, name, value):
        if value:
            risk_assessments = RiskAssessment.objects.filter(
                id__in=[x.id for x in value]
            )
            if len(risk_assessments) == 0:
                return queryset
            if len(risk_assessments) == 1 and self.request is not None:
                # Flash mode opened from a risk assessment's action plan carries
                # its scenario selection and link type.
                # Without a link type this filter keeps its historical meaning:
                # additional measures only.
                selection = resolve_selection(self.request, risk_assessments[0])
                has_link_type = LINK_TYPE_PARAM in self.request.GET
                if selection.active or has_link_type:
                    link_type = (
                        resolve_link_type(self.request)
                        if has_link_type
                        else LINK_ADDITIONAL
                    )
                    return queryset.filter(
                        link_q(selection.scenarios, link_type)
                    ).distinct()
            risk_scenarios = chain.from_iterable(
                [ra.risk_scenarios.all() for ra in risk_assessments]
            )
            return queryset.filter(risk_scenarios__in=risk_scenarios).distinct()
        return queryset

    def filter_compliance_assessments(self, queryset, name, value):
        if not value:
            return queryset

        # Fetch compliance assessments with related requirements to prevent N+1 queries.
        # We need the requirement's implementation_groups for the filtering logic.
        compliance_assessments = ComplianceAssessment.objects.filter(
            id__in=[x.id for x in value]
        ).prefetch_related("requirement_assessments__requirement")

        if not compliance_assessments.exists():
            return queryset

        valid_ra_ids = set()

        for ca in compliance_assessments:
            selected_groups = ca.selected_implementation_groups
            current_ras = ca.requirement_assessments.all()

            # If no groups are selected in the audit, current behavior applies (show all)
            if not selected_groups:
                valid_ra_ids.update(ra.id for ra in current_ras)
                continue

            # Convert selected groups to a set for O(1) lookup
            selected_set = set(selected_groups)

            for ra in current_ras:
                req_groups = ra.requirement.implementation_groups or []

                # Check for intersection: Keep if ANY requirement group matches ANY selected group
                if not selected_set.isdisjoint(req_groups):
                    valid_ra_ids.add(ra.id)

        return queryset.filter(requirement_assessments__in=valid_ra_ids).distinct()

    def filter_todo(self, queryset, name, value):
        if value:
            return (
                queryset.filter(eta__lte=date.today() + timedelta(days=30))
                .exclude(status="active")
                .order_by("eta")
            )

        return queryset

    def filter_to_review(self, queryset, name, value):
        if value:
            return queryset.filter(
                expiry_date__lte=date.today() + timedelta(days=30)
            ).order_by("expiry_date")
        return queryset

    def filter_is_assigned(self, queryset, name, value):
        if value:
            return queryset.filter(owner__isnull=False).distinct()
        else:
            return queryset.filter(owner__isnull=True)

    def filter_misses_target_treatment_date(self, queryset, name, value):
        late = Q(
            status__in=["to_do", "in_progress", "on_hold", "--"],
            eta__gt=F("risk_scenarios__target_treatment_date"),
        )
        scenarios = self.form.cleaned_data.get("risk_scenarios")
        if scenarios:
            late &= Q(risk_scenarios__in=scenarios)
        late_ids = queryset.filter(late).values("pk")
        if value:
            return queryset.filter(pk__in=late_ids)
        return queryset.exclude(pk__in=late_ids)

    def filter_noop(self, queryset, name, value):
        # Read by filter_recurrent_task_folder; filters nothing by itself.
        return queryset

    def filter_recurrent_task_folder(self, queryset, name, value):
        if not value:
            return queryset
        include_subfolders = self.form.cleaned_data.get("include_subfolders")
        folders = (
            value.get_sub_folders(include_self=True) if include_subfolders else [value]
        )
        # Only tasks the requester can see count, so the filter reveals nothing
        # about tasks hidden from them.
        viewable_task_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, TaskTemplate
        )
        tasks = TaskTemplate.objects.filter(
            id__in=viewable_task_ids,
            folder__in=folders,
            is_recurrent=True,
            enabled=True,
        )
        return queryset.filter(task_templates__in=tasks).distinct()

    def filter_linked_models(self, queryset, name, value):
        """
        Filter applied controls by linked model types (OR logic).
        Use "--" to include orphan controls (no links to any model).
        """
        if not value:
            return queryset

        has_orphan = "--" in value
        real_types = [v for v in value if v != "--"]

        q = Q()
        for model_type in real_types:
            q |= Q(**{f"{model_type}__isnull": False})
        if has_orphan:
            has_any = Q()
            for field in APPLIED_CONTROL_LINKED_FIELD_NAMES:
                has_any |= Q(**{f"{field}__isnull": False})
            q |= ~has_any
        return queryset.filter(q).distinct()

    class Meta:
        model = AppliedControl
        fields = {
            "name": ["exact"],
            "category": ["exact"],
            "csf_function": ["exact"],
            "priority": ["exact"],
            "effort": ["exact"],
            "control_impact": ["exact"],
            # category, csf_function, priority, effort, control_impact use NullableChoiceFilter (defined above)
            "filtering_labels": ["exact"],
            "risk_scenarios": ["exact"],
            "risk_scenarios_e": ["exact"],
            "requirement_assessments": ["exact"],
            "evidences": ["exact"],
            "objectives": ["exact"],
            "assets": ["exact"],
            "stakeholders": ["exact"],
            "progress_field": ["exact"],
            "security_exceptions": ["exact"],
            "owner": ["exact"],
            "findings": ["exact"],
            "incidents": ["exact"],
            "vulnerabilities": ["exact"],
            "eta": ["exact", "lte", "gte", "lt", "gt", "month", "year"],
            "start_date": ["exact"],
            "expiry_date": ["exact"],
            "ref_id": ["exact"],
            "processings": ["exact"],
        }


def scoped_findings_prefetch(request, lookup="findings"):
    """Prefetch only the findings of the binders being filtered on, when there are any."""
    binder_ids = request.query_params.getlist("findings_assessments") if request else []
    if not binder_ids:
        return lookup
    return Prefetch(
        lookup,
        queryset=Finding.objects.filter(findings_assessment__in=binder_ids),
    )


class CommitmentRegisterViewSet(BaseModelViewSet):
    """Read-only register of every promise, across the models that carry them.

    Transitions stay on the host's own endpoint: the step depends on who is accountable there.
    """

    model = Commitment
    http_method_names = ["get", "head", "options"]
    feature_flag = "commitment_management"
    permission_classes = BaseModelViewSet.permission_classes + [FeatureFlagRequired]
    ordering = ["-created_at"]
    search_fields = ["notes"]
    filterset_fields = {
        "state": ["exact"],
        "folder": ["exact"],
        "committed_by": ["exact"],
        "is_current": ["exact"],
        "committed_eta": ["exact", "lte", "gte"],
    }

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "committed_by", "content_type")
            .prefetch_related("target")
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get state choices")
    def state(self, request):
        return Response(dict(Commitment.State.choices))


class CommitmentActionsMixin:
    """Serves the legal next commitment states; the write serializer is what enforces them."""

    # Taking a step is its own right, like transitioning an assignment: a counterparty
    # promises a date without holding change rights over the whole object. Reading the
    # legal steps is not — that is part of reading the object, and a reader who was
    # asked for the transition right would be shown a blank panel instead of the state.
    @property
    def permission_overrides(self):
        method = getattr(getattr(self, "request", None), "method", None)
        if method in permissions.SAFE_METHODS:
            return {}
        return {"commitment_transitions": "transition_commitment"}

    @action(detail=True, methods=["get", "post"], name="Commitment transitions")
    def commitment_transitions(self, request, pk=None):
        """GET the legal next steps; POST one to take it, through the write serializer."""
        if not ff_is_enabled("commitment_management"):
            return Response(
                {"error": "This feature is not enabled."},
                status=status.HTTP_403_FORBIDDEN,
            )
        obj = self.get_object()

        if request.method == "POST":
            return self._perform_commitment_transition(request, obj)

        return Response(self._commitment_payload(request, obj))

    def _commitment_payload(self, request, obj):
        if getattr(obj, "is_recurrent", False):
            return {"state": obj.commitment_state, "transitions": []}

        may_transition = RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="transition_commitment"),
            folder=Folder.get_folder(obj),
        )
        transitions = []
        for target, config in commitment.allowed_targets(obj.commitment_state).items():
            transitions.append(
                {
                    "value": target,
                    "label": str(Commitment.State(target).label),
                    "side": config["side"],
                    "requires_note": bool(config.get("requires_note")),
                    "requires_date": bool(config.get("requires_date")),
                    # Through `user_may_take`, not `side_allows`: the UI must not offer
                    # a step the write serializer will refuse.
                    "allowed": may_transition
                    and commitment.user_may_take(obj, request.user, config["side"]),
                }
            )
        current = obj.commitment
        return {
            "state": obj.commitment_state,
            # The promised date is a normal field of the object, named differently per
            # model: the client needs to know which one it is editing.
            "date_field": obj.COMMITMENT_DATE_FIELD,
            "date": obj.commitment_date,
            "committed_eta": obj.committed_eta,
            "committed_by": str(current.committed_by)
            if current and current.committed_by
            else None,
            "committed_at": current.committed_at if current else None,
            "notes": current.notes if current else None,
            "reopen_count": obj.commitment_reopen_count,
            "history": [
                commitment.serialize_commitment(entry)
                for entry in obj.commitment_history
            ],
            "transitions": transitions,
        }

    def _perform_commitment_transition(self, request, obj):
        data = {"commitment_state": request.data.get("commitment_state")}
        notes = request.data.get("commitment_notes")
        if notes:
            data["commitment_notes"] = notes
        promised_date = request.data.get("commitment_date")
        if promised_date:
            # Both: the promise is frozen on the commitment, and the object's own date
            # moves with it so the two do not disagree the moment it is made.
            data["commitment_date"] = promised_date
            data[obj.COMMITMENT_DATE_FIELD] = promised_date

        # Flags the write as a commitment step: the serializer then checks that right
        # rather than change rights over the whole task.
        context = {**self.get_serializer_context(), "commitment_transition": True}
        serializer = self.get_serializer_class(action="partial_update")(
            obj, data=data, partial=True, context=context
        )
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(self._commitment_payload(request, self.get_object()))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get commitment state choices")
    def commitment_state(self, request):
        return Response(dict(Commitment.State.choices))


class AppliedControlViewSet(CommitmentActionsMixin, ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows applied controls to be viewed or edited.
    """

    model = AppliedControl
    filterset_class = AppliedControlFilterSet
    filter_backends = [
        CustomFieldSearchFilter if b is filters.SearchFilter else b
        for b in BaseModelViewSet.filter_backends
    ] + [CustomFieldFilterBackend]
    search_fields = ["name", "description", "ref_id"]

    @staticmethod
    def _extract_cost_field(control, *path):
        """Helper to safely extract nested cost fields."""
        value = control.cost
        if not value:
            return ""
        for key in path:
            value = value.get(key, "")
            if not value:
                return ""
        return value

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
            "observation": {
                "source": "observation",
                "label": "observation",
                "escape": True,
            },
            "reference_control_name": {
                "source": "reference_control.name",
                "label": "reference_control_name",
                "escape": True,
            },
            "reference_control_ref_id": {
                "source": "reference_control.ref_id",
                "label": "reference_control_ref_id",
                "escape": True,
            },
            "category": {"source": "category", "label": "category"},
            "csf_function": {"source": "csf_function", "label": "csf_function"},
            "folder": {"source": "folder.name", "label": "folder"},
            "status": {
                "source": "status",
                "label": "status",
                "format": lambda v: "" if v == "--" else (v or ""),
            },
            "start_date": {"source": "start_date", "label": "start_date"},
            "eta": {"source": "eta", "label": "eta"},
            "expiry_date": {"source": "expiry_date", "label": "expiry_date"},
            "priority": {"source": "priority", "label": "priority"},
            "effort": {"source": "get_effort_display", "label": "effort"},
            "impact": {"source": "get_control_impact_display", "label": "impact"},
            "cost_currency": {
                "source": "cost",
                "label": "cost_currency",
                "format": lambda cost: cost.get("currency", "") if cost else "",
            },
            "cost_build_fixed": {
                "source": "cost",
                "label": "cost_build_fixed",
                "format": lambda cost: (
                    cost.get("build", {}).get("fixed_cost", "") if cost else ""
                ),
            },
            "cost_build_people_days": {
                "source": "cost",
                "label": "cost_build_people_days",
                "format": lambda cost: (
                    cost.get("build", {}).get("people_days", "") if cost else ""
                ),
            },
            "cost_run_fixed": {
                "source": "cost",
                "label": "cost_run_fixed",
                "format": lambda cost: (
                    cost.get("run", {}).get("fixed_cost", "") if cost else ""
                ),
            },
            "cost_run_people_days": {
                "source": "cost",
                "label": "cost_run_people_days",
                "format": lambda cost: (
                    cost.get("run", {}).get("people_days", "") if cost else ""
                ),
            },
            "cost_amortization_period": {
                "source": "cost",
                "label": "cost_amortization_period",
                "format": lambda cost: (
                    cost.get("amortization_period", "") if cost else ""
                ),
            },
            "owner": {
                "source": "owner",
                "label": "owner",
                "format": lambda qs: (
                    ",".join(str(o) for o in qs.all()) if qs.exists() else ""
                ),
            },
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(lbl.label for lbl in qs.all()),
            },
            "evidences": {
                "source": "evidences",
                "label": "evidences",
                "format": lambda qs: "\n".join(str(e) for e in qs.all()),
            },
            "evidence_attachments": {
                "source": "evidences",
                "label": "evidence_attachments",
                "format": lambda qs: "\n".join(
                    e.filename() for e in qs.all() if e.filename()
                ),
            },
        },
        "filename": "audit_export",
        "select_related": ["reference_control", "folder"],
        "prefetch_related": ["owner", "filtering_labels", "evidences__revisions"],
    }

    def get_queryset(self):
        """Optimize queries by prefetching related objects used in the table view and serializer"""
        from crq.models import QuantitativeRiskHypothesis

        qs = (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "folder__parent_folder",  # For get_folder_full_path() optimization
            )
        )
        if self.action == "autocomplete":
            return qs

        # Annotate with Exists() for each reverse relation to power linked_models
        m2m_through_fields = {
            "has_requirement_assessments": RequirementAssessment.applied_controls.through,
            "has_risk_scenarios": RiskScenario.applied_controls.through,
            "has_risk_scenarios_e": RiskScenario.existing_applied_controls.through,
            "has_findings": Finding.applied_controls.through,
            "has_evidences": AppliedControl.evidences.through,
            "has_vulnerabilities": Vulnerability.applied_controls.through,
            "has_stakeholders": Stakeholder.applied_controls.through,
            "has_processings": Processing.associated_controls.through,
            "has_data_breaches_remediated": DataBreach.remediation_measures.through,
            "has_quantitative_risk_hypotheses_existing": QuantitativeRiskHypothesis.existing_applied_controls.through,
            "has_quantitative_risk_hypotheses_added": QuantitativeRiskHypothesis.added_applied_controls.through,
            "has_quantitative_risk_hypotheses_removed": QuantitativeRiskHypothesis.removed_applied_controls.through,
            "has_assetassessment": AssetAssessment.associated_controls.through,
            "has_task_templates": TaskTemplate.applied_controls.through,
            "has_incidents": Incident.applied_controls.through,
        }
        annotations = {
            alias: Exists(through.objects.filter(appliedcontrol_id=OuterRef("pk")))
            for alias, through in m2m_through_fields.items()
        }
        # Comment uses a ForeignKey, not M2M
        annotations["has_comments"] = Exists(
            Comment.objects.filter(applied_control_id=OuterRef("pk"))
        )

        qs = qs.select_related("reference_control").annotate(**annotations)

        # The list serializer doesn't render findings/evidences/objectives/
        # security_exceptions, so skip those prefetches on the list path.
        if self.action == "list":
            return qs.prefetch_related(
                "owner",
                "filtering_labels__folder",
                "assets",
                "custom_field_values__definition",
                # The commitment state is an opt-in column: one query, not one per row.
                "commitments__committed_by",
                scoped_findings_prefetch(self.request),
            )

        return qs.prefetch_related(
            "commitments__committed_by",
            "owner",
            "filtering_labels__folder",
            "findings",  # Used for findings_count
            "evidences",  # Serialized as FieldsRelatedField
            "objectives",  # ManyToManyField to OrganisationObjective
            "assets",  # ManyToManyField used in table
            "security_exceptions",  # Serialized as FieldsRelatedField
            "incidents",  # Serialized as FieldsRelatedField
        )

    def get_serializer_class(self, **kwargs):
        action = kwargs.get("action", self.action)
        if action == "list":
            from core.serializers import AppliedControlListSerializer

            return AppliedControlListSerializer
        return super().get_serializer_class(**kwargs)

    @action(detail=False, name="Lightweight autocomplete search")
    def autocomplete(self, request):
        """Minimal endpoint for autocomplete selects."""
        from core.serializers import AppliedControlAutocompleteSerializer

        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs
        serializer = AppliedControlAutocompleteSerializer(objects, many=True)
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @action(detail=False, methods=["get"], url_path="full")
    def full(self, request):
        """Full-detail read of all applied controls in one paginated request
        (AppliedControlReadSerializer), avoiding N+1 per-id detail fetches."""
        from core.serializers import AppliedControlBulkReadSerializer

        qs = self.filter_queryset(self.get_queryset()).prefetch_related(
            "risk_scenarios"
        )
        page = self.paginate_queryset(qs)
        objects = page if page is not None else qs

        context = self.get_serializer_context()
        context["daily_rate"] = GlobalSettings.get_daily_rate()

        serializer = self.apply_sparse_fields(
            AppliedControlBulkReadSerializer(objects, many=True, context=context)
        )
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
            data = self._filter_related_fields(data, field_models, allowed_ids)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @action(detail=False, methods=["post"], url_path="merge")
    def merge(self, request):
        """Merge N source applied controls into 1 target. See
        applied_controls_helper.merge_applied_controls for payload + semantics."""
        from core.applied_controls_helper import merge_applied_controls
        from core.serializers import AppliedControlMergeRequestSerializer

        serializer = AppliedControlMergeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data["target"]

        # Force category='policy' on /policies/merge/ so the created row stays
        # classified as a policy even if the caller supplied a different value.
        if self.model is Policy and target["type"] == "new":
            fields = dict(target.get("fields") or {})
            fields["category"] = "policy"
            target = {**target, "fields": fields}

        result = merge_applied_controls(
            source_ids=serializer.validated_data["source_ids"],
            target=target,
            user=request.user,
            request=request,
            lookup_queryset=self.get_queryset(),
            dry_run=serializer.validated_data.get("dry_run", False),
        )
        return Response(result)

    def perform_create(self, serializer):
        integration_config = serializer.validated_data.pop("integration_config", None)
        remote_object_id = serializer.validated_data.pop("remote_object_id", None)

        # Create the local object first
        super().perform_create(serializer)
        instance = serializer.instance

        if not integration_config:
            return
        # save() pushes nothing on creation (INTEGRATION_SYNC_ON_CREATE), so
        # only the selected provider is touched: link the given remote object,
        # or create a new one there.
        if remote_object_id:
            self._link_remote_object(instance, integration_config, remote_object_id)
        else:
            try:
                logger.info(
                    "Creating remote object for Applied Control",
                    applied_control_id=instance.id,
                    integration_config_id=integration_config.id,
                )
                sync_object_to_integrations.schedule(
                    args=(
                        ContentType.objects.get_for_model(self.model),
                        serializer.instance.id,
                        [integration_config.id],
                        ["name", "description", "status", "priority"],
                    ),
                    delay=1,  # Small delay to ensure transaction is committed
                )

            except Exception:
                logger.error(
                    "Error creating remote object for Applied Control",
                    applied_control_id=instance.id,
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
        try:
            logger.info(
                "Attaching applied control to external object",
                applied_control_id=instance.id,
                remote_id=remote_object_id,
            )
            # Upsert: SyncMapping is unique on (configuration, content_type,
            # local_object_id); relinking must reuse the row instead of
            # raising IntegrityError (swallowed below → silent relink loss).
            sync_mapping, _ = SyncMapping.objects.update_or_create(
                configuration=integration_config,
                content_type=ContentType.objects.get_for_model(self.model),
                local_object_id=instance.id,
                defaults={
                    "remote_id": remote_object_id,
                    "sync_status": SyncMapping.SyncStatus.PENDING,
                },
            )
            sync_object_to_integrations.schedule(
                args=(
                    sync_mapping.content_type,
                    instance.id,
                    [integration_config.id],
                    ["status"],
                ),
                delay=1,  # Small delay to ensure transaction is committed
            )

        except Exception:
            logger.error("Error creating SyncMapping", exc_info=True)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get linked models choices")
    def linked_models(self, request):
        """Return available model types that can be linked to applied controls"""
        choices = [{"value": "--", "label": "--"}]
        choices += [
            {"value": key, "label": label}
            for key, label in APPLIED_CONTROL_LINKED_FIELDS
        ]
        return Response(choices)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(AppliedControl.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get category choices")
    def category(self, request):
        return Response(dict(AppliedControl.CATEGORY))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get csf_function choices")
    def csf_function(self, request):
        return Response(dict(AppliedControl.CSF_FUNCTION))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get priority choices")
    def priority(self, request):
        return Response(dict(AppliedControl.PRIORITY))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get effort choices")
    def effort(self, request):
        return Response(dict(AppliedControl.EFFORT))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get impact choices")
    def control_impact(self, request):
        return Response(dict(AppliedControl.IMPACT))

    @action(detail=False, name="Get all applied controls owners")
    def owner(self, request):
        return Response(self._viewable_actors(applied_controls__isnull=False))

    @action(detail=False, name="Get updatable measures")
    def updatables(self, request):
        object_ids_change = RoleAssignment.get_changeable_object_ids(
            request.user, AppliedControl
        )

        return Response({"results": list(object_ids_change)})

    @action(detail=False, methods=["get"], name="Get applied controls analytics")
    def analytics(self, request):
        """Aggregated analytics over the filtered applied-controls queryset.

        Respects the same filterset as the list endpoint, so the analytics page
        can carry the table's current filters through verbatim.
        """
        qs = self.filter_queryset(self.get_queryset())
        return Response(
            ActionPlanBudgetOverview.compute_budget_overview(qs, request.user)
        )

    @action(detail=False, methods=["get"], name="Get experimental control reliance")
    def reliance(self, request):
        from core.control_reliance import build

        return Response(build(super().get_queryset(), request.user))

    @action(
        detail=False, name="Something"
    )  # Write a good name for the "name" keyword argument
    def per_status(self, request):
        data = applied_control_per_status(request.user)
        return Response({"results": data})

    @action(detail=False, name="Counts per folder and status for the kanban board")
    def counts_per_folder(self, request):
        """Per-swimlane totals for the kanban board.

        The board shows one card per control, so loading every row just to
        count them does not scale. This returns the same numbers from one
        aggregate query, honouring the caller's filters and visibility, which
        lets the board render truthful headers while fetching cards only for
        the swimlanes the user actually opens.
        """
        queryset = self.filter_queryset(self.get_queryset())
        # order_by() clears the model's default ordering: left in place, `name`
        # joins the GROUP BY and every control comes back as its own group.
        rows = (
            queryset.values("folder_id", "status")
            .annotate(count=Count("id"))
            .order_by()
        )

        per_folder: dict = defaultdict(dict)
        total = 0
        for row in rows:
            status = row["status"] or AppliedControl.Status.UNDEFINED
            per_folder[row["folder_id"]][status] = row["count"]
            total += row["count"]

        results = [
            {
                "folder": {"id": str(folder.id), "str": str(folder)},
                "per_status": per_folder[folder.id],
                "count": sum(per_folder[folder.id].values()),
            }
            for folder in Folder.objects.filter(id__in=list(per_folder.keys()))
        ]
        results.sort(key=lambda entry: entry["folder"]["str"].lower())

        return Response({"results": results, "total": total})

    @action(detail=False, name="Get the ordered todo applied controls")
    def todo(self, request):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        measures = sorted(
            AppliedControl.objects.filter(id__in=object_ids_view)
            .filter(eta__lte=date.today() + timedelta(days=30))
            .exclude(status="active")
            .order_by("eta"),
            key=lambda mtg: mtg.get_ranking_score(),
            reverse=True,
        )

        ranking_scores = {str(mtg.id): mtg.get_ranking_score() for mtg in measures}

        measures = self._mask_related_objects(
            AppliedControlReadSerializer(measures, many=True)
        )

        # How to add ranking_score directly in the serializer ?

        for i in range(len(measures)):
            measures[i]["ranking_score"] = ranking_scores[measures[i]["id"]]

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": measures})

    @action(detail=False, name="Get the secuity measures to review")
    def to_review(self, request):
        measures = self._mask_related_objects(
            AppliedControlReadSerializer(measures_to_review(request.user), many=True)
        )

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": measures})

    @action(detail=False, methods=["get"])
    def get_controls_info(self, request):
        folder_id = request.query_params.get("folder", None)
        scoped_folder = (
            Folder.objects.get(id=folder_id) if folder_id else Folder.get_root_folder()
        )

        view_ac_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl, scoped_folder
        )
        view_ca_ids = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment, scoped_folder
        )
        view_ra_ids = RoleAssignment.get_viewable_object_ids(
            request.user, RiskAssessment, scoped_folder
        )

        ac_qs = AppliedControl.objects.filter(id__in=view_ac_ids).only("id", "name")
        ca_qs = ComplianceAssessment.objects.filter(id__in=view_ca_ids).only(
            "id", "name"
        )
        ra_qs = RiskAssessment.objects.filter(id__in=view_ra_ids).only("id", "name")

        ac_ids = list(ac_qs.values_list("id", flat=True))
        ca_ids = set(ca_qs.values_list("id", flat=True))
        ra_ids = set(ra_qs.values_list("id", flat=True))

        audit_rows = (
            RequirementAssessment.objects.filter(
                compliance_assessment_id__in=ca_ids, applied_controls__id__in=ac_ids
            )
            .values("compliance_assessment_id", "applied_controls")
            .annotate(coverage=Count("id"))
        )

        risk_rows = (
            RiskScenario.objects.filter(
                risk_assessment_id__in=ra_ids, applied_controls__id__in=ac_ids
            )
            .values("risk_assessment_id", "applied_controls")
            .annotate(coverage=Count("id"))
        )

        links = []
        used_audit_ids = set()
        used_ra_ids = set()

        ac_counter = {ac_id: 0 for ac_id in ac_ids}

        for row in audit_rows:
            ca_id = row["compliance_assessment_id"]
            ac_id = row["applied_controls"]
            cov = row["coverage"]
            links.append({"source": ca_id, "target": ac_id, "coverage": cov})
            used_audit_ids.add(ca_id)
            ac_counter[ac_id] = ac_counter.get(ac_id, 0) + cov

        for row in risk_rows:
            ra_id = row["risk_assessment_id"]
            ac_id = row["applied_controls"]
            cov = row["coverage"]
            links.append({"source": ra_id, "target": ac_id, "coverage": cov})
            used_ra_ids.add(ra_id)
            ac_counter[ac_id] = ac_counter.get(ac_id, 0) + cov

        nodes = []

        for ac in ac_qs:
            nodes.append(
                {
                    "id": ac.id,
                    "label": ac.name,
                    "shape": "hexagon",
                    "counter": ac_counter.get(ac.id, 0),
                    "color": "#47e845",
                }
            )

        for audit in ca_qs.filter(id__in=used_audit_ids):
            nodes.append(
                {
                    "id": audit.id,
                    "label": audit.name,
                    "shape": "circle",
                    "color": "#5D4595",
                }
            )

        for ra in ra_qs.filter(id__in=used_ra_ids):
            nodes.append(
                {"id": ra.id, "label": ra.name, "shape": "square", "color": "#E6499F"}
            )

        return Response({"nodes": nodes, "links": links})

    @action(detail=False, name="Get priority chart data")
    def priority_chart_data(self, request):
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, self.model
        )
        qs = self.model.objects.filter(id__in=viewable_controls_ids).exclude(
            status="active"
        )

        data = {
            "--": [],
            "to_do": [],
            "in_progress": [],
            "on_hold": [],
            "deprecated": [],
        }
        angle_offsets = {"4": 0, "3": 90, "1": 180, "2": 270}
        status_offset = {
            "--": 4,
            "to_do": 12,
            "in_progress": 20,
            "on_hold": 28,
            "deprecated": 36,
        }

        not_displayed_cnt = 0

        p_dict = qs.aggregate(
            p1=Count("priority", filter=Q(priority=1)),
            p2=Count("priority", filter=Q(priority=2)),
            p3=Count("priority", filter=Q(priority=3)),
            p4=Count("priority", filter=Q(priority=4)),
        )
        for ac in qs:
            if ac.priority:
                if ac.eta:
                    days_countdown = min(100, ac.days_until_eta)
                    # how many days until the ETA
                else:
                    days_countdown = 100
                impact_factor = 5 + ac.links_count

                # angle = angle_offsets[str(ac.priority)]+ (next(offsets) % 80) + random.randint(1,4)
                angle = (
                    angle_offsets[str(ac.priority)]
                    + status_offset[ac.status]
                    + random.randint(1, 40)
                )
                # angle = angle_offsets[str(ac.priority)] + next(offsets)

                vector = [
                    days_countdown,
                    angle,
                    impact_factor,
                    f"[{ac.priority}] {str(ac)}",
                    ac.status,
                    ac.id,
                ]
                if ac.status:
                    data[ac.status].append(vector)
                else:
                    data["unclassified"].append(vector)
            else:
                print("priority unset - add it to triage lot")
                not_displayed_cnt += 1

        data["not_displayed"] = not_displayed_cnt
        data["priority_cnt"] = p_dict

        return Response(data)

    @action(detail=False, methods=["get"])
    def get_gantt_data(self, request):
        def format_date(input):
            return datetime.strftime(input, "%Y-%m-%d")

        entries = []
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        applied_controls = AppliedControl.objects.filter(
            id__in=viewable_controls_ids
        ).select_related("folder")

        for ac in applied_controls:
            if ac.eta:
                endDate = format_date(ac.eta)
                startDate = format_date(ac.start_date) if ac.start_date else endDate
                if ac.start_date:
                    startDate = format_date(ac.start_date)
                else:
                    startDate = format_date(ac.eta - timedelta(days=1))
                entries.append(
                    {
                        "id": ac.id,
                        "start": startDate,
                        "end": endDate,
                        "name": ac.name,
                        "progress": ac.progress_field,
                        "description": ac.description
                        if ac.description
                        else "(no description)",
                        "domain": ac.folder.name,
                    }
                )
        return Response(entries)

    @action(detail=False, methods=["get"])
    def impact_effort(self, request):
        # TODO consider the case of passing the domain as a filter
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        viewable_controls_set = set(viewable_controls_ids)

        output = [
            [[], [], [], [], []],
            [[], [], [], [], []],
            [[], [], [], [], []],
            [[], [], [], [], []],
            [[], [], [], [], []],
        ]

        assessed_controls = AppliedControl.objects.filter(
            id__in=viewable_controls_set,
            control_impact__isnull=False,
            effort__isnull=False,
        ).values_list(
            "id",
            "name",
            "control_impact",
            "effort",
        )

        # MAP_EFFORT for converting effort strings to integers
        MAP_EFFORT = {None: -1, "XS": 1, "S": 2, "M": 3, "L": 4, "XL": 5}

        for control_id, name, impact, effort_str in assessed_controls:
            # Convert effort string to integer
            effort_int = MAP_EFFORT.get(effort_str, -1)

            # Convert to 0-based indices
            impact_idx = 5 - impact
            effort_idx = effort_int - 1

            # Add to matrix if both values are valid (1-5)
            if 0 <= impact_idx < 5 and 0 <= effort_idx < 5:
                output[impact_idx][effort_idx].append(
                    {
                        "id": control_id,
                        "impact": impact,
                        "effort": effort_int,
                        "name": name,
                    }
                )

        # Get viewable but not assessed controls
        all_assessed_ids = set(control_id for control_id, _, _, _ in assessed_controls)
        viewable_not_assessed = viewable_controls_set - all_assessed_ids

        print("Matrix populated with assessed controls")
        print(f"Viewable but not assessed: {len(viewable_not_assessed)} controls")
        return Response(output)

    @action(detail=False, methods=["get"])
    def get_timeline_info(self, request):
        entries = []
        COLORS_PALETTE = [
            "#F72585",
            "#7209B7",
            "#3A0CA3",
            "#4361EE",
            "#4CC9F0",
            "#A698DC",
        ]
        colorMap = {}
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )

        applied_controls = AppliedControl.objects.filter(
            id__in=viewable_controls_ids
        ).select_related("folder")

        for ac in applied_controls:
            if ac.eta:
                endDate = convert_date_to_timestamp(ac.eta)
                startDate = (
                    convert_date_to_timestamp(ac.start_date)
                    if ac.start_date
                    else endDate
                )
                entries.append(
                    {
                        "startDate": startDate,
                        "endDate": endDate,
                        "name": ac.name,
                        "description": ac.description
                        if ac.description
                        else "(no description)",
                        "domain": ac.folder.name,
                    }
                )
        color_cycle = cycle(COLORS_PALETTE)
        for domain in Folder.objects.all():
            colorMap[domain.name] = next(color_cycle)
        return Response({"entries": entries, "colorMap": colorMap})

    @action(
        detail=True,
        name="Duplicate applied control",
        methods=["post"],
        serializer_class=AppliedControlDuplicateSerializer,
    )
    def duplicate(self, request, pk):
        serializer = AppliedControlDuplicateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if not RoleAssignment.is_object_accessible(
            request.user, "view", AppliedControl, UUID(pk)
        ):
            return Response(
                {"results": "applied control not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        applied_control = self.get_object()
        new_folder = data["folder"]
        target_models = [AppliedControl]
        if data["duplicate_evidences"]:
            target_models.append(Evidence)
        check_folder_add_permission(request.user, new_folder, *target_models)
        duplicate_applied_control = AppliedControl.objects.create(
            reference_control=applied_control.reference_control,
            name=data["name"],
            description=data["description"],
            folder=new_folder,
            # A copy gets its own number when they are automatic.
            ref_id=None if auto_ref_id_enabled() else applied_control.ref_id,
            category=applied_control.category,
            csf_function=applied_control.csf_function,
            priority=applied_control.priority,
            status=applied_control.status,
            start_date=applied_control.start_date,
            eta=applied_control.eta,
            expiry_date=applied_control.expiry_date,
            link=applied_control.link,
            effort=applied_control.effort,
            cost=applied_control.cost,
            progress_field=applied_control.progress_field,
        )
        duplicate_applied_control.owner.set(applied_control.owner.all())
        duplicate_applied_control.filtering_labels.set(
            applied_control.filtering_labels.all()
        )
        if data["duplicate_evidences"]:
            duplicate_related_objects(
                applied_control, duplicate_applied_control, new_folder, "evidences"
            )
            duplicate_applied_control.save()

        return Response(
            {"results": AppliedControlReadSerializer(duplicate_applied_control).data}
        )

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        for item in AppliedControl.objects.filter(id__in=viewable_items):
            if my_map.get(item.folder.name) is None:
                my_map[item.folder.name] = {}
            my_map[item.folder.name].update({item.name: item.id})

        return Response(my_map)

    @action(detail=False, name="Generate data for applied controls impact graph")
    def impact_graph(self, request):
        viewable_controls_ids = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        csf_functions_map = dict()
        categories = [{"name": "--"}]
        for i, option in enumerate(ReferenceControl.CSF_FUNCTION, 1):
            csf_functions_map[option[0]] = i
            categories.append({"name": option[1]})
        categories.append({"name": "requirements"})  # 7
        categories.append({"name": "scenarios"})  # 9
        categories.append({"name": "audits"})  # 8
        categories.append({"name": "risk assessments"})

        nodes = list()
        links = list()
        indexes = dict()
        idx_cnt = 0
        for ac in AppliedControl.objects.filter(id__in=viewable_controls_ids):
            ac_key = f"ac-{ac.id}"
            nodes.append(
                {
                    "name": ac.name,
                    "value": ac.name,
                    "category": csf_functions_map.get(ac.csf_function, 0),
                }
            )
            indexes[ac_key] = idx_cnt
            idx_cnt += 1
            # attached requirement_assessments
            for req in RequirementAssessment.objects.filter(applied_controls__id=ac.id):
                req_key = f"req-{req.id}"
                if req_key not in indexes:
                    # Add RequirementAssessment node only if it doesn't exist
                    nodes.append(
                        {
                            "name": req.requirement.ref_id
                            or req.requirement.safe_display_str,
                            "value": req.requirement.description
                            or req.requirement.safe_display_str,
                            "category": 7,
                            "symbol": "triangle",
                        }
                    )
                    indexes[req_key] = idx_cnt
                    idx_cnt += 1

                audit = req.compliance_assessment
                audit_key = f"audit-{audit.id}"
                if audit_key not in indexes:
                    nodes.append(
                        {
                            "name": audit.name,
                            "value": audit.framework.name,
                            "category": 9,
                            "symbol": "rect",
                        }
                    )
                    indexes[audit_key] = idx_cnt
                    idx_cnt += 1
                links.append({"source": indexes[audit_key], "target": indexes[req_key]})
                links.append({"source": indexes[ac_key], "target": indexes[req_key]})

            for sc in RiskScenario.objects.filter(applied_controls__id=ac.id):
                sc_key = f"sc-{sc.id}"
                if sc_key not in indexes:
                    nodes.append(
                        {
                            "name": sc.ref_id,
                            "value": sc.name,
                            "category": 8,
                            "symbol": "diamond",
                        }
                    )
                    indexes[sc_key] = idx_cnt
                    idx_cnt += 1

                ra = sc.risk_assessment
                ra_key = f"ra-{ra.id}"
                if ra_key not in indexes:
                    nodes.append(
                        {
                            "name": ra.name,
                            "value": ra.name,
                            "category": 10,
                            "symbol": "rect",
                        }
                    )
                    indexes[ra_key] = idx_cnt
                    idx_cnt += 1
                links.append({"source": indexes[ra_key], "target": indexes[sc_key]})
                links.append({"source": indexes[ac_key], "target": indexes[sc_key]})

        return Response({"nodes": nodes, "categories": categories, "links": links})

    @action(detail=False, name="Get applied controls sunburst data")
    def sunburst_data(self, request):
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, AppliedControl
        )
        queryset = AppliedControl.objects.filter(id__in=viewable_objects)

        # Build hierarchical structure: csf_function -> category -> priority -> status
        hierarchy = {}

        for control in queryset.select_related("folder"):
            # Level 1: CSF Function
            csf_function = (
                dict(AppliedControl.CSF_FUNCTION).get(
                    control.csf_function, "No CSF Function"
                )
                if control.csf_function
                else "No CSF Function"
            )
            if csf_function not in hierarchy:
                hierarchy[csf_function] = {}

            # Level 2: Category
            category = (
                dict(AppliedControl.CATEGORY).get(control.category, "No Category")
                if control.category
                else "No Category"
            )
            if category not in hierarchy[csf_function]:
                hierarchy[csf_function][category] = {}

            # Level 3: Priority
            priority = (
                dict(AppliedControl.PRIORITY).get(control.priority, "No Priority")
                if control.priority
                else "No Priority"
            )
            if priority not in hierarchy[csf_function][category]:
                hierarchy[csf_function][category][priority] = {}

            # Level 4: Status
            status = (
                dict(AppliedControl.Status.choices).get(control.status, "No Status")
                if control.status
                else "No Status"
            )
            if status not in hierarchy[csf_function][category][priority]:
                hierarchy[csf_function][category][priority][status] = 0
            hierarchy[csf_function][category][priority][status] += 1

        # CSF Function color mapping (matching NightingaleChart palette)
        csf_color_map = {
            "(undefined)": "#505372",
            "Govern": "#FAE482",
            "Identify": "#85C4EA",
            "Protect": "#B29BBA",
            "Detect": "#FAB647",
            "Respond": "#E47677",
            "Recover": "#8ACB93",
            "No CSF Function": "#505372",
        }

        # Convert to sunburst format
        def build_sunburst_data(data_dict, name="Root", level=0, parent_color=None):
            if isinstance(data_dict, int):
                result = {"name": name, "value": data_dict}
                if parent_color:
                    result["itemStyle"] = {"color": parent_color}
                return result

            children = []
            total_value = 0

            # Determine color for this level
            current_color = parent_color
            if level == 1 and name in csf_color_map:
                current_color = csf_color_map[name]

            for key, value in data_dict.items():
                child = build_sunburst_data(value, key, level + 1, current_color)
                children.append(child)
                total_value += child.get("value", 0)

            result = {"name": name, "value": total_value}
            if children:
                result["children"] = children

            # Apply color at all levels if we have a color
            if current_color and level >= 1:
                result["itemStyle"] = {"color": current_color}

            return result

        sunburst_data = []
        for csf_function, function_data in hierarchy.items():
            function_node = build_sunburst_data(function_data, csf_function, level=1)
            sunburst_data.append(function_node)

        return Response({"results": sunburst_data})

    @action(detail=True, methods=["post"], url_path="sync-to-reference-control")
    def sync_applied_controls(self, request, pk):
        dry_run = request.query_params.get("dry_run", True)
        if dry_run == "false":
            dry_run = False

        applied_control = self.get_object()
        reference_control = applied_control.reference_control
        changes: list[tuple[str, str]] = []  # List of (old_value, new_value) tuples.

        FIELDS_TO_SYNC: Final[list[str]] = [
            "category",
            "csf_function",
        ]

        for field_to_sync in FIELDS_TO_SYNC:
            reference_control_value = getattr(reference_control, field_to_sync)

            applied_control_value = getattr(applied_control, field_to_sync)
            if reference_control_value != applied_control_value:
                changes.append((reference_control_value, applied_control_value))

            setattr(applied_control, field_to_sync, reference_control_value)

        if dry_run:
            return Response(changes)

        skip_sync = all(
            field_to_sync not in AppliedControl.INTEGRATION_SYNCABLE_FIELDS
            for field_to_sync in FIELDS_TO_SYNC
        )
        applied_control.save(update_fields=FIELDS_TO_SYNC, skip_sync=skip_sync)

        return Response(changes)

    @action(detail=False, methods=["get"], name="MSS Excel Export")
    def mss_xlsx(self, request):
        """Export filtered applied controls in ANSSI MonServiceSécurisé format
        (Intitulé / Description / Catégorie). Maps csf_function to the 4 MSS
        categories: Gouvernance / Protection / Défense / Résilience.
        """
        queryset = self._get_export_queryset()

        template_path = (
            Path(__file__).resolve().parent
            / "templates"
            / "core"
            / "Template_mesures_mss.xlsx"
        )
        wb = load_workbook(template_path)
        ws = wb["Template mesures"]

        MSS_CATEGORY_MAP = {
            "govern": "Gouvernance",
            "identify": "Gouvernance",
            "protect": "Protection",
            "detect": "Défense",
            "respond": "Défense",
            "recover": "Résilience",
        }
        # Coarse fallback when csf_function is null. Can only reach
        # Gouvernance / Protection — Défense and Résilience require csf_function.
        MSS_CATEGORY_FROM_AC_CATEGORY = {
            "policy": "Gouvernance",
            "process": "Gouvernance",
            "procedure": "Gouvernance",
            "technical": "Protection",
            "physical": "Protection",
        }

        def mss_category_for(control):
            return (
                MSS_CATEGORY_MAP.get(control.csf_function or "")
                or MSS_CATEGORY_FROM_AC_CATEGORY.get(control.category or "")
                or ""
            )

        # Clear the demo row R4 ("Mesure EXEMPLE") so it doesn't get imported.
        # ws.cell(..., value=None) is a no-op in openpyxl; assign via .value.
        for col in range(1, 4):
            ws.cell(row=4, column=col).value = ""

        # Data starts at R7 per the template (R6 is the data header).
        # Iterating the queryset directly — .iterator() would need chunk_size
        # because _get_export_queryset() applies prefetch_related.
        row = 7
        for control in queryset:
            ws.cell(row=row, column=1, value=escape_excel_formula(control.name or ""))
            ws.cell(
                row=row,
                column=2,
                value=escape_excel_formula(control.description or ""),
            )
            ws.cell(row=row, column=3, value=mss_category_for(control))
            row += 1

        # Extend the Catégorie dropdown if we wrote past the pre-validated range.
        last_data_row = row - 1
        if last_data_row > 106:
            for dv in ws.data_validations.dataValidation:
                if dv.type == "list" and dv.formula1 and "Gouvernance" in dv.formula1:
                    dv.sqref = f"C4 C7:C{last_data_row}"
                    break

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            'attachment; filename="applied-controls-mss.xlsx"'
        )
        return response


class MaskedListMixin:
    """`list` for the list views that are not a `BaseModelViewSet`: it masks, as
    that one does, the related objects the user cannot view."""

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(queryset if page is None else page, many=True)
        data = BaseModelViewSet(request=request)._mask_related_objects(
            serializer, model=queryset.model
        )
        if page is None:
            return Response(data)
        return self.get_paginated_response(data)


class ActionPlanList(MaskedListMixin, generics.ListAPIView):
    search_fields = ["name", "description", "ref_id"]
    filterset_class = AppliedControlFilterSet

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]
    ordering_fields = "__all__"
    ordering = ["eta"]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context.update({"pk": self.kwargs["pk"]})
        return context


class ActionPlanBudgetOverview:
    """Mixin that computes budget aggregation over an applied controls queryset."""

    @staticmethod
    def _safe_float(value, default=0):
        """Coerce a JSON-sourced value to float, returning default on failure."""
        try:
            return float(value)
        except TypeError, ValueError:
            return default

    @staticmethod
    def _compute_annual_cost(ctrl, daily_rate):
        """Compute annual cost without per-control GlobalSettings lookup."""
        if not ctrl.cost:
            return 0
        _f = ActionPlanBudgetOverview._safe_float
        build_cost = ctrl.cost.get("build", {})
        run_cost = ctrl.cost.get("run", {})
        amortization_period = _f(ctrl.cost.get("amortization_period", 1), 1) or 1
        annual_cost = 0
        build_fixed = _f(build_cost.get("fixed_cost", 0))
        build_people = _f(build_cost.get("people_days", 0))
        if build_fixed > 0:
            annual_cost += build_fixed / amortization_period
        if build_people > 0:
            annual_cost += (build_people * daily_rate) / amortization_period
        run_fixed = _f(run_cost.get("fixed_cost", 0))
        run_people = _f(run_cost.get("people_days", 0))
        if run_fixed > 0:
            annual_cost += run_fixed
        if run_people > 0:
            annual_cost += run_people * daily_rate
        return annual_cost

    @staticmethod
    def compute_budget_overview(queryset, user):
        from core.utils import get_global_currency, format_currency
        from global_settings.models import GlobalSettings
        from django.utils import timezone

        # Single DB hit for daily_rate instead of N hits via ctrl.annual_cost
        _f = ActionPlanBudgetOverview._safe_float
        daily_rate = _f(GlobalSettings.get_daily_rate(), 500)

        currency = get_global_currency()
        fmt = lambda v: format_currency(v, currency)
        today = timezone.localdate()

        # Defensive prefetch: top-owner/top-folder iteration touches M2M + FK
        if hasattr(queryset, "prefetch_related"):
            queryset = queryset.prefetch_related("owner").select_related("folder")

        controls = list(queryset)
        count = len(controls)
        by_status: dict = {}
        by_priority: dict = {}
        by_category: dict = {}
        by_csf_function: dict = {}
        eta_buckets = {
            "overdue": {"key": "overdue", "count": 0, "total": 0.0},
            "due_30d": {"key": "due_30d", "count": 0, "total": 0.0},
            "due_90d": {"key": "due_90d", "count": 0, "total": 0.0},
            "later": {"key": "later", "count": 0, "total": 0.0},
            "no_eta": {"key": "no_eta", "count": 0, "total": 0.0},
        }
        owner_counts: dict = {}
        folder_counts: dict = {}
        total_annual_cost = 0.0
        count_with_cost = 0
        # Raw sums per build/run (cost vs man-days), not amortized/rate-converted
        build_fixed_total = 0.0
        build_days_total = 0.0
        run_fixed_total = 0.0
        run_days_total = 0.0
        allowed_actor_ids = viewable_actor_ids(user)

        for ctrl in controls:
            cost = ActionPlanBudgetOverview._compute_annual_cost(ctrl, daily_rate)
            if cost > 0:
                count_with_cost += 1
            total_annual_cost += cost

            if ctrl.cost:
                build_cost = ctrl.cost.get("build", {})
                run_cost = ctrl.cost.get("run", {})
                build_fixed_total += _f(build_cost.get("fixed_cost", 0))
                build_days_total += _f(build_cost.get("people_days", 0))
                run_fixed_total += _f(run_cost.get("fixed_cost", 0))
                run_days_total += _f(run_cost.get("people_days", 0))

            # by status — keep `status` for backwards-compat; add raw `key` for i18n
            s = ctrl.status or "_unset"
            status_label = ctrl.get_status_display() if ctrl.status else "not_set"
            bucket = by_status.setdefault(
                s,
                {"key": s, "status": status_label, "count": 0, "total": 0.0},
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # by priority
            p = ctrl.priority if ctrl.priority is not None else "_unset"
            priority_label = (
                ctrl.get_priority_display() if ctrl.priority is not None else "not_set"
            )
            bucket = by_priority.setdefault(
                p,
                {
                    "key": str(p),
                    "priority": priority_label,
                    "count": 0,
                    "total": 0.0,
                },
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # by category
            c = ctrl.category or "_unset"
            category_label = ctrl.get_category_display() if ctrl.category else "not_set"
            bucket = by_category.setdefault(
                c,
                {"key": c, "category": category_label, "count": 0, "total": 0.0},
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # by csf_function
            f = ctrl.csf_function or "_unset"
            csf_label = (
                ctrl.get_csf_function_display() if ctrl.csf_function else "not_set"
            )
            bucket = by_csf_function.setdefault(
                f,
                {
                    "key": f,
                    "csf_function": csf_label,
                    "count": 0,
                    "total": 0.0,
                },
            )
            bucket["count"] += 1
            bucket["total"] += cost

            # eta buckets
            if ctrl.eta is None:
                eta_buckets["no_eta"]["count"] += 1
                eta_buckets["no_eta"]["total"] += cost
            else:
                delta_days = (ctrl.eta - today).days
                if delta_days < 0:
                    key = "overdue"
                elif delta_days <= 30:
                    key = "due_30d"
                elif delta_days <= 90:
                    key = "due_90d"
                else:
                    key = "later"
                eta_buckets[key]["count"] += 1
                eta_buckets[key]["total"] += cost

            # top owners (M2M)
            for owner in ctrl.owner.all():
                owner_key, label = actor_bucket_identity(owner, allowed_actor_ids)
                bucket = owner_counts.setdefault(
                    owner_key,
                    {
                        "key": owner_key,
                        "label": label,
                        "count": 0,
                        "total": 0.0,
                        "status_breakdown": {},
                    },
                )
                bucket["count"] += 1
                bucket["total"] += cost
                sb = bucket["status_breakdown"]
                sb_key = ctrl.status or "_unset"
                sb_entry = sb.setdefault(
                    sb_key,
                    {"key": sb_key, "status": status_label, "count": 0},
                )
                sb_entry["count"] += 1

            # top folders — same: key by folder_id so two folders sharing a name don't merge
            folder_key = str(ctrl.folder_id) if ctrl.folder_id else "_unset"
            folder_label = ctrl.folder.name if ctrl.folder_id else "not_set"
            bucket = folder_counts.setdefault(
                folder_key,
                {"key": folder_key, "label": folder_label, "count": 0, "total": 0.0},
            )
            bucket["count"] += 1
            bucket["total"] += cost

        # Pre-format totals with proper currency position
        for bucket in by_status.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in by_priority.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in by_category.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in by_csf_function.values():
            bucket["total_display"] = fmt(bucket["total"])
        for bucket in eta_buckets.values():
            bucket["total_display"] = fmt(bucket["total"])

        top_owners = sorted(
            owner_counts.values(), key=lambda x: x["count"], reverse=True
        )[:10]
        for bucket in top_owners:
            bucket["total_display"] = fmt(bucket["total"])
            # Flatten status_breakdown dict → list sorted by count desc for stable rendering
            bucket["status_breakdown"] = sorted(
                bucket["status_breakdown"].values(),
                key=lambda x: x["count"],
                reverse=True,
            )

        top_folders = sorted(
            folder_counts.values(), key=lambda x: x["count"], reverse=True
        )[:10]
        for bucket in top_folders:
            bucket["total_display"] = fmt(bucket["total"])

        return {
            "count": count,
            "count_with_cost": count_with_cost,
            "total_annual_cost": round(total_annual_cost, 2),
            "total_annual_cost_display": fmt(round(total_annual_cost, 2)),
            "currency": currency,
            "by_status": [v for v in by_status.values() if v["count"] > 0],
            "by_priority": [v for v in by_priority.values() if v["count"] > 0],
            "by_category": [v for v in by_category.values() if v["count"] > 0],
            "by_csf_function": [v for v in by_csf_function.values() if v["count"] > 0],
            "eta_buckets": list(eta_buckets.values()),
            "top_owners": top_owners,
            "top_folders": top_folders,
            "cost_breakdown": {
                "build": {
                    "fixed_cost": round(build_fixed_total, 2),
                    "fixed_cost_display": fmt(round(build_fixed_total, 2)),
                    "people_days": round(build_days_total, 2),
                },
                "run": {
                    "fixed_cost": round(run_fixed_total, 2),
                    "fixed_cost_display": fmt(round(run_fixed_total, 2)),
                    "people_days": round(run_days_total, 2),
                },
            },
        }


class UserRolesOnFolderList(generics.ListAPIView):
    filterset_fields = {}
    search_fields = ["email"]
    serializer_class = UserRolesOnFolderSerializer

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]
    # The serialized fields only: sorting on a full-view field (`is_superuser`,
    # `keep_local_login`...) would give its values away.
    ordering_fields = ["email", "first_name", "last_name", "is_active"]
    ordering = ["email"]

    _user_roles_map = None  # cached variable

    def get_queryset(self):
        folder = get_object_or_404(Folder, id=self.kwargs["pk"])

        # authorize
        viewable_ids = RoleAssignment.get_viewable_object_ids(self.request.user, Folder)

        if folder.id not in viewable_ids:
            raise PermissionDenied()

        # visibility - get user IDs the current user can see via IAM filtering
        visible_user_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, User
        )
        visible_ids = set(visible_user_ids) | {
            self.request.user.id
        }  # always include self

        # roles per user (no role filtering)
        raw_map = folder.get_user_roles()  # {user_id: [Role, ...]}

        # keep users that are visible AND have at least one role in raw_map
        self._user_roles_map = {
            uid: roles
            for uid, roles in raw_map.items()
            if uid in visible_ids and roles  # roles non-empty in raw_map
        }

        # Service account users are managed via /api/iam/service-accounts/.
        return User.objects.filter(id__in=self._user_roles_map.keys()).exclude(
            service_account__isnull=False
        )

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx.update(
            {
                "pk": self.kwargs["pk"],
                "user_roles_map": self._user_roles_map or {},
            }
        )
        return ctx

    def list(self, request, *args, **kwargs):
        if not RoleAssignment.is_access_allowed(
            user=self.request.user,
            perm=Permission.objects.get(codename="change_folder"),
            folder=get_object_or_404(Folder, id=self.kwargs["pk"]),
        ):
            raise PermissionDenied()

        return super().list(request, *args, **kwargs)


class ComplianceAssessmentActionPlanList(ActionPlanList):
    serializer_class = ComplianceAssessmentActionPlanSerializer

    def get_serializer_context(self):
        # `evidence_attachments` names evidences: only the ones the user can view
        context = super().get_serializer_context()
        context["viewable_evidences"] = RoleAssignment.get_viewable_object_ids(
            self.request.user, Evidence
        )
        return context

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        compliance_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            ComplianceAssessment,
            compliance_id,
        ):
            raise PermissionDenied()

        assessment = ComplianceAssessment.objects.get(id=compliance_id)
        requirement_assessments = assessment.get_requirement_assessments(
            include_non_assessable=True
        )

        qs = AppliedControl.objects.filter(
            requirement_assessments__in=requirement_assessments
        ).distinct()

        viewable_controls = RoleAssignment.get_viewable_object_ids(
            self.request.user, AppliedControl
        )
        return qs.filter(id__in=viewable_controls)


class ComplianceAssessmentEvidenceList(MaskedListMixin, generics.ListAPIView):
    serializer_class = ComplianceAssessmentEvidenceSerializer
    filterset_fields = {
        "folder": ["exact"],
        "status": ["exact"],
        "owner": ["exact"],
        "name": ["icontains"],
        "expiry_date": ["exact", "lte", "gte"],
        "created_at": ["exact", "lte", "gte"],
        "updated_at": ["exact", "lte", "gte"],
    }
    search_fields = ["name", "description"]
    ordering_fields = ["name", "status", "updated_at", "expiry_date"]
    ordering = ["name"]

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context.update(
            {
                "pk": self.kwargs["pk"],
                "indirect_evidence_links": self._get_indirect_evidence_links(),
            }
        )
        return context

    def _get_indirect_evidence_links(self):
        """Map (requirement_assessment_id, evidence_id) -> [names] of the applied
        controls and task templates linking that evidence to that requirement assessment.
        Computed once per request to avoid per-evidence queries.
        TaskNode.evidences is deprecated (evidences live on the task template)."""
        pk = self.kwargs["pk"]
        links = defaultdict(list)

        # Only expose applied controls and task templates the caller is allowed to view
        applied_controls = AppliedControl.objects.filter(
            requirement_assessments__compliance_assessment_id=pk,
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, AppliedControl
            ),
        ).distinct()
        task_templates = TaskTemplate.objects.filter(
            requirement_assessments__compliance_assessment_id=pk,
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, TaskTemplate
            ),
        ).distinct()

        for queryset in (applied_controls, task_templates):
            queryset = queryset.prefetch_related(
                "evidences",
                Prefetch(
                    "requirement_assessments",
                    queryset=RequirementAssessment.objects.filter(
                        compliance_assessment_id=pk,
                        id__in=RoleAssignment.get_viewable_object_ids(
                            self.request.user, RequirementAssessment
                        ),
                    ),
                ),
            )
            for via in queryset:
                evidence_ids = {e.id for e in via.evidences.all()}
                for req_assessment in via.requirement_assessments.all():
                    for evidence_id in evidence_ids:
                        links[(req_assessment.id, evidence_id)].append(via.name)
        return links

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        compliance_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            ComplianceAssessment,
            compliance_id,
        ):
            raise PermissionDenied()

        compliance_assessment = ComplianceAssessment.objects.get(id=compliance_id)
        if not is_field_visible_to(
            compliance_assessment,
            "evidences",
            audit_reader_role(self.request.user, compliance_assessment),
        ):
            return Evidence.objects.none()

        # Get visible evidences to filter result
        viewable_evidences = RoleAssignment.get_viewable_object_ids(
            self.request.user, Evidence
        )

        # Get all requirement assessments for this compliance assessment,
        # only walking through applied controls the caller is allowed to view
        viewable_applied_controls = AppliedControl.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, AppliedControl
            )
        ).prefetch_related("evidences")
        requirement_assessments = RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, RequirementAssessment
            ),
        ).prefetch_related(
            "evidences",
            Prefetch("applied_controls", queryset=viewable_applied_controls),
        )

        # Collect evidence IDs from global, direct and indirect relationships
        evidence_ids = set()
        for evidence in compliance_assessment.evidences.all():
            if evidence.id in viewable_evidences:
                evidence_ids.add(evidence.id)
        for req_assessment in requirement_assessments:
            for evidence in req_assessment.evidences.all():
                if evidence.id in viewable_evidences:
                    evidence_ids.add(evidence.id)
            for applied_control in req_assessment.applied_controls.all():
                for evidence in applied_control.evidences.all():
                    if evidence.id in viewable_evidences:
                        evidence_ids.add(evidence.id)

        # Evidences linked through viewable task templates attached to the
        # compliance assessment or its requirement assessments
        task_templates = TaskTemplate.objects.filter(
            Q(compliance_assessments=compliance_assessment)
            | Q(requirement_assessments__in=requirement_assessments),
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, TaskTemplate
            ),
        ).distinct()
        task_evidence_ids = set(
            Evidence.objects.filter(task_templates__in=task_templates).values_list(
                "id", flat=True
            )
        )
        evidence_ids.update(task_evidence_ids & set(viewable_evidences))

        return Evidence.objects.filter(id__in=evidence_ids).distinct()


class RiskAssessmentActionPlanList(ActionPlanList):
    serializer_class = RiskAssessmentActionPlanSerializer

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        risk_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            RiskAssessment,
            risk_id,
        ):
            raise PermissionDenied()

        assessment = RiskAssessment.objects.get(id=risk_id)
        self.selection = resolve_selection(self.request, assessment)
        self.link_type = resolve_link_type(self.request)
        return action_plan_controls(
            self.request.user, self.selection.scenarios, self.link_type
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        # Set by get_queryset; absent when the schema generator builds a serializer.
        selection = getattr(self, "selection", None)
        context["link_type"] = getattr(self, "link_type", None) or LINK_ALL
        if selection is not None and selection.active:
            context["selected_scenario_ids"] = {
                str(pk) for pk in selection.scenarios.values_list("id", flat=True)
            }
        return context


class ComplianceAssessmentActionPlanBudgetOverview(
    ActionPlanBudgetOverview, ComplianceAssessmentActionPlanList
):
    def get(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        return Response(self.compute_budget_overview(qs, request.user))


class RiskAssessmentActionPlanBudgetOverview(
    ActionPlanBudgetOverview, RiskAssessmentActionPlanList
):
    def get(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        return Response(self.compute_budget_overview(qs, request.user))


class PolicyViewSet(AppliedControlViewSet):
    model = Policy
    filterset_fields = [
        "folder",
        "csf_function",
        "status",
        "reference_control",
        "effort",
        "risk_scenarios",
        "requirement_assessments",
        "evidences",
    ]
    search_fields = ["name", "description", "ref_id"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get csf_function choices")
    def csf_function(self, request):
        return Response(dict(AppliedControl.CSF_FUNCTION))


class IntegerInFilter(df.BaseInFilter, df.NumberFilter):
    """Integer ``__in`` filter accepting repeated query params (``?foo=1&foo=2``).

    ``QueryArrayWidget`` collects the repeated values into a list and each one is
    cleaned through ``IntegerField`` (so non-integer input such as ``1.9`` is
    rejected with a 400 rather than silently truncated), then ``BaseInFilter``
    builds a single ``field IN (...)`` predicate. A form ``IntegerField`` is used
    instead of ``NumberFilter``'s default ``DecimalField`` because the target
    columns are ``SmallIntegerField``s.
    """

    field_class = FormIntegerField


class RiskScenarioFilter(GenericFilterSet):
    risk_assessment = df.ModelMultipleChoiceFilter(
        queryset=RiskAssessment.objects.all()
    )
    inactive_assessment = inactive_assessment_filter("risk_assessment")
    # Multi-value level filters: the matrix levels are dynamic (no fixed choices),
    # so we validate that values are integers without constraining them to a choice set.
    current_level = IntegerInFilter(field_name="current_level", widget=QueryArrayWidget)
    residual_level = IntegerInFilter(
        field_name="residual_level", widget=QueryArrayWidget
    )
    # Aliased filters for user-friendly query params
    folder = GenericFilterSet.UUIDInFilter(
        field_name="risk_assessment__folder",
        lookup_expr="in",
        widget=QueryArrayWidget,
        label="Folder ID",
    )
    perimeter = GenericFilterSet.UUIDInFilter(
        field_name="risk_assessment__perimeter",
        lookup_expr="in",
        widget=QueryArrayWidget,
        label="Perimeter ID",
    )
    within_tolerance = df.ChoiceFilter(
        choices=[("YES", "YES"), ("NO", "NO"), ("--", "--")],
        method="filter_within_tolerance",
    )
    applied_controls = df.ModelMultipleChoiceFilter(
        method="filter_applied_controls",
        queryset=AppliedControl.objects.all(),
    )
    exclude = df.UUIDFilter(
        method="filter_exclude",
        label="Exclude scenario",
    )
    # Same per-matrix rule as the analytics summary's high risks count.
    top_level = df.ChoiceFilter(
        choices=[
            ("inherent", "inherent"),
            ("current", "current"),
            ("residual", "residual"),
        ],
        method="filter_top_level",
    )

    def filter_top_level(self, queryset, name, value):
        return filter_top_risk_levels(queryset, f"{value}_level")

    def filter_within_tolerance(self, queryset, name, value):
        if value == "YES":
            return queryset.filter(
                risk_assessment__risk_tolerance__gte=0,
                current_level__lte=models.F("risk_assessment__risk_tolerance"),
            )
        elif value == "NO":
            return queryset.filter(
                risk_assessment__risk_tolerance__gte=0,
                current_level__gt=models.F("risk_assessment__risk_tolerance"),
            )
        elif value == "--":
            return queryset.filter(risk_assessment__risk_tolerance__lt=0)
        return queryset

    def filter_applied_controls(self, queryset, name, value):
        """Filter by both extra controls (applied_controls) and existing controls (existing_applied_controls)"""
        if value:
            return queryset.filter(
                Q(applied_controls__in=value) | Q(existing_applied_controls__in=value)
            ).distinct()
        return queryset

    def filter_exclude(self, queryset, name, value):
        """Exclude a specific scenario from the queryset"""
        if value:
            return queryset.exclude(id=value)
        return queryset

    class Meta:
        model = RiskScenario
        # Only include actual model fields here
        fields = {
            "name": ["exact"],
            "ref_id": ["exact"],
            "target_treatment_date": ["exact", "lte", "gte"],
            "current_impact": ["exact"],
            "current_proba": ["exact"],
            "current_level": ["exact"],
            "residual_impact": ["exact"],
            "residual_proba": ["exact"],
            "residual_level": ["exact"],
            "treatment": ["exact"],
            "threats": ["exact"],
            "assets": ["exact"],
            "existing_applied_controls": ["exact"],
            "security_exceptions": ["exact"],
            "owner": ["exact"],
            "vulnerabilities": ["exact"],
            "qualifications": ["exact"],
            "filtering_labels": ["exact"],
            "incidents": ["exact"],
        }


class RiskScenarioViewSet(ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows risk scenarios to be viewed or edited.
    """

    model = RiskScenario
    filterset_class = RiskScenarioFilter
    ordering = ["ref_id"]
    search_fields = ["name", "description", "ref_id"]
    autocomplete_serializer_class = RiskScenarioAutocompleteSerializer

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
            "risk_assessment": {
                "source": "risk_assessment.name",
                "label": "risk_assessment",
                "escape": True,
            },
            "target_treatment_date": {
                "source": "target_treatment_date",
                "label": "target_treatment_date",
            },
            "treatment": {"source": "treatment", "label": "treatment"},
            "justification": {
                "source": "justification",
                "label": "justification",
                "escape": True,
            },
            "inherent_proba": {
                "source": "get_inherent_proba",
                "label": "inherent_proba",
                "format": lambda v: v.get("name", "--"),
            },
            "inherent_impact": {
                "source": "get_inherent_impact",
                "label": "inherent_impact",
                "format": lambda v: v.get("name", "--"),
            },
            "inherent_level": {
                "source": "get_inherent_risk",
                "label": "inherent_level",
                "format": lambda v: v.get("name", "--"),
            },
            "current_proba": {
                "source": "get_current_proba",
                "label": "current_proba",
                "format": lambda v: v.get("name", "--"),
            },
            "current_impact": {
                "source": "get_current_impact",
                "label": "current_impact",
                "format": lambda v: v.get("name", "--"),
            },
            "current_level": {
                "source": "get_current_risk",
                "label": "current_level",
                "format": lambda v: v.get("name", "--"),
            },
            "residual_proba": {
                "source": "get_residual_proba",
                "label": "residual_proba",
                "format": lambda v: v.get("name", "--"),
            },
            "residual_impact": {
                "source": "get_residual_impact",
                "label": "residual_impact",
                "format": lambda v: v.get("name", "--"),
            },
            "residual_level": {
                "source": "get_residual_risk",
                "label": "residual_level",
                "format": lambda v: v.get("name", "--"),
            },
            "owners": {
                "source": "owner",
                "label": "owners",
                "format": lambda qs: "|".join(
                    escape_excel_formula(str(o)) for o in qs.all()
                ),
            },
            "threats": {
                "source": "threats",
                "label": "threats",
                "format": lambda qs: "|".join(
                    escape_excel_formula(t.name) for t in qs.all()
                ),
            },
            "assets": {
                "source": "assets",
                "label": "assets",
                "format": lambda qs: "|".join(
                    escape_excel_formula(a.name) for a in qs.all()
                ),
            },
            "vulnerabilities": {
                "source": "vulnerabilities",
                "label": "vulnerabilities",
                "format": lambda qs: "|".join(
                    escape_excel_formula(v.name) for v in qs.all()
                ),
            },
            "applied_controls": {
                "source": "applied_controls",
                "label": "applied_controls",
                "format": lambda qs: "|".join(
                    escape_excel_formula(c.name) for c in qs.all()
                ),
            },
            "existing_applied_controls": {
                "source": "existing_applied_controls",
                "label": "existing_applied_controls",
                "format": lambda qs: "|".join(
                    escape_excel_formula(c.name) for c in qs.all()
                ),
            },
            "qualifications": {
                "source": "qualifications",
                "label": "qualifications",
                "format": lambda qs: "|".join(
                    escape_excel_formula(q.name) for q in qs.all()
                ),
            },
            "filtering_labels": {
                "source": "filtering_labels",
                "label": "filtering_labels",
                "format": lambda qs: "|".join(
                    escape_excel_formula(label.label) for label in qs.all()
                ),
            },
        },
        "filename": "risk_scenarios_export",
        "select_related": ["risk_assessment"],
        "prefetch_related": [
            "owner",
            "threats",
            "assets",
            "vulnerabilities",
            "applied_controls",
            "existing_applied_controls",
            "qualifications",
            "filtering_labels",
        ],
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "autocomplete":
            return queryset.select_related("risk_assessment")
        return queryset.select_related(
            "risk_assessment",
            "risk_assessment__risk_matrix",
            "risk_assessment__perimeter",
            "risk_assessment__perimeter__folder",
            "risk_origin",
            "operational_scenario__ebios_rm_study",
        ).prefetch_related(
            "threats",
            "assets",
            "applied_controls",
            "existing_applied_controls",
            actor_prefetch("owner"),
            "security_exceptions",
            "threat_models",
            "vulnerabilities",
            "incidents",
            "qualifications",
            # str(antecedent) renders folder and risk_assessment: join them in the
            # prefetch query instead of two lookups per rendered scenario.
            Prefetch(
                "antecedent_scenarios",
                queryset=RiskScenario.objects.select_related(
                    "folder", "risk_assessment"
                ),
            ),
        )

    def _perform_write(self, serializer):
        if not serializer.validated_data.get(
            "ref_id"
        ) and serializer.validated_data.get("risk_assessment"):
            risk_assessment = serializer.validated_data["risk_assessment"]
            ref_id = RiskScenario.get_default_ref_id(risk_assessment)
            serializer.validated_data["ref_id"] = ref_id
        serializer.save()

    def perform_create(self, serializer):
        return self._perform_write(serializer)

    def perform_update(self, serializer):
        return self._perform_write(serializer)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get treatment choices")
    def treatment(self, request):
        return Response(dict(RiskScenario.TREATMENT_OPTIONS))

    @action(detail=False, name="Get qualifications count")
    def qualifications_count(self, request):
        folder_id = request.query_params.get("folder", None)
        return Response(
            {"results": qualifications_count_per_name(request.user, folder_id)}
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get probability choices")
    def probability(self, request, pk):
        undefined = {-1: "--"}
        _choices = {
            i: name
            for i, name in enumerate(
                x["name"] for x in self.get_object().get_matrix()["probability"]
            )
        }
        choices = undefined | _choices
        return Response(choices)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get impact choices")
    def impact(self, request, pk):
        undefined = dict([(-1, "--")])
        _choices = dict(
            zip(
                list(range(0, 64)),
                [x["name"] for x in self.get_object().get_matrix()["impact"]],
            )
        )
        choices = undefined | _choices
        return Response(choices)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=True, name="Get strength of knowledge choices")
    def strength_of_knowledge(self, request, pk):
        undefined = {-1: RiskScenario.DEFAULT_SOK_OPTIONS[-1]}
        _sok_choices = self.get_object().get_matrix().get("strength_of_knowledge")
        if _sok_choices is not None:
            sok_choices = dict(
                enumerate(
                    {
                        "name": x["name"],
                        "description": x.get("description"),
                        "symbol": x.get("symbol"),
                    }
                    for x in _sok_choices
                )
            )
        else:
            sok_choices = RiskScenario.DEFAULT_SOK_OPTIONS
        choices = undefined | sok_choices
        return Response(choices)

    @action(detail=False, name="Get risk count per level")
    def count_per_level(self, request):
        folder_id = request.query_params.get("folder", None)
        return Response(
            {
                "results": risks_count_per_level(
                    request.user,
                    None,
                    folder_id,
                    include_inherent=ff_is_enabled("inherent_risk"),
                )
            }
        )

    @action(detail=False, name="Get risk scenarios count per status")
    def per_status(self, request):
        return Response({"results": risk_per_status(request.user)})

    @action(
        detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated]
    )
    def default_ref_id(self, request):
        risk_assessment_id = request.query_params.get("risk_assessment")
        if not risk_assessment_id:
            return Response(
                {"error": "Missing 'risk_assessment' parameter."}, status=400
            )
        try:
            if not RoleAssignment.is_object_readable(
                request.user, RiskAssessment, risk_assessment_id
            ):
                return Response({"error": "Not found."}, status=404)
            risk_assessment = RiskAssessment.objects.get(pk=risk_assessment_id)

            # Use the class method to compute the default ref_id
            default_ref_id = RiskScenario.get_default_ref_id(risk_assessment)
            return Response({"results": default_ref_id})
        except Exception as e:
            logger.error("Error in default_ref_id", error=e)
            return Response(
                {"error": "Error in default_ref_id has occurred."}, status=400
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
        risk_scenario = RiskScenario.objects.get(id=pk)

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_riskscenario"),
            folder=Folder.get_folder(risk_scenario),
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        changes = risk_scenario.sync_to_applied_controls(
            reset_residual=reset_residual, dry_run=dry_run
        )
        # The controls are the scenario's links: like any link, one the user
        # cannot view is returned as {}.
        viewable = set(
            RoleAssignment.get_viewable_object_ids(request.user, AppliedControl).filter(
                id__in=[control.id for control in changes]
            )
        )
        controls = self._mask_related_objects(
            AppliedControlReadSerializer(
                [control for control in changes if control.id in viewable], many=True
            ),
            model=AppliedControl,
        )
        return Response(
            {"changes": [*controls, *[{}] * (len(changes) - len(controls))]}
        )


class RiskAcceptanceFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    approver = df.ModelMultipleChoiceFilter(queryset=User.objects.all())

    to_review = df.BooleanFilter(method="filter_to_review")

    def filter_to_review(self, queryset, name, value):
        if value:
            return (
                queryset.filter(expiry_date__lte=date.today() + timedelta(days=30))
                .filter(state__in=["submitted", "accepted"])
                .order_by("expiry_date")
            )

        return queryset

    class Meta:
        model = RiskAcceptance
        fields = {
            "state": ["exact"],
            "risk_scenarios": ["exact"],
            "expiry_date": ["exact", "lte", "gte", "lt", "gt", "month", "year"],
        }


class RiskAcceptanceViewSet(BaseModelViewSet):
    """
    API endpoint that allows risk acceptance to be viewed or edited.
    """

    permission_overrides = {
        "accept": "approve_riskacceptance",
        "reject": "approve_riskacceptance",
        "revoke": "approve_riskacceptance",
    }

    model = RiskAcceptance
    serializer_class = RiskAcceptanceWriteSerializer
    filterset_class = RiskAcceptanceFilterSet
    search_fields = ["name", "description", "justification", "ref_id"]

    def perform_create(self, serializer):
        instance = super().perform_create(serializer)
        if instance.state == "submitted":
            self._notify_state(self.request, instance, "submitted")
        return instance

    def perform_update(self, serializer):
        old_approver_id = serializer.instance.approver_id
        instance = super().perform_update(serializer)
        if instance.state == "submitted" and instance.approver_id != old_approver_id:
            from notifications.models import Notification

            Notification.objects.filter(
                recipient_id=old_approver_id,
                type="risk_acceptance_submitted",
                object_id=instance.id,
            ).delete()
            self._notify_state(self.request, instance, "submitted")
        return instance

    def _get_justification(self, request):
        raw_justification = request.data.get("justification", "")
        if not isinstance(raw_justification, str):
            return None, Response(
                {"error": "The justification field must be a string"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        justification = raw_justification.strip()
        max_len = RiskAcceptance._meta.get_field("justification").max_length
        if max_len and len(justification) > max_len:
            return None, Response(
                {"error": f"Justification must be at most {max_len} characters"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return justification, None

    def update(self, request, *args, **kwargs):
        initial_data = self.get_object()
        updated_data = request.data
        if (
            updated_data.get("justification") != initial_data.justification
            and request.user != initial_data.approver
        ):
            _data = {
                "non_field_errors": "The justification can only be edited by the approver"
            }
            return Response(data=_data, status=status.HTTP_400_BAD_REQUEST)
        else:
            return super().update(request, *args, **kwargs)

    @action(detail=False, name="Get acceptances to review")
    def to_review(self, request):
        acceptances = self._mask_related_objects(
            RiskAcceptanceReadSerializer(acceptances_to_review(request.user), many=True)
        )

        """
        The serializer of AppliedControl isn't applied automatically for this function
        """

        return Response({"results": acceptances})

    @staticmethod
    def _notify_state(request, risk_acceptance, state):
        from .tasks import (
            send_risk_acceptance_decided_notification,
            send_risk_acceptance_submitted_notification,
        )

        user = request.user
        actor_name = f"{user.first_name} {user.last_name}".strip() or user.email
        acceptance_id = risk_acceptance.id
        try:
            if state == "submitted":
                transaction.on_commit(
                    lambda: send_risk_acceptance_submitted_notification(
                        acceptance_id, actor_name
                    ),
                    robust=True,
                )
            else:
                transaction.on_commit(
                    lambda: send_risk_acceptance_decided_notification(
                        acceptance_id, state, actor_name
                    ),
                    robust=True,
                )
        except Exception as e:
            logger.error(
                "Failed to queue risk acceptance notification",
                risk_acceptance_id=acceptance_id,
                error=e,
            )

    @action(detail=True, methods=["post"], name="Submit risk acceptance")
    def submit(self, request, pk):
        if self.get_object().approver:
            risk_acceptance = self.get_object()
            risk_acceptance.set_state("submitted")
            self._notify_state(request, risk_acceptance, "submitted")
            return Response({"results": "state updated to submitted"})
        else:
            return Response(
                {"error": "Missing 'approver' field"}, status=status.HTTP_403_FORBIDDEN
            )

    # This set back risk acceptance to "Created"
    @action(detail=True, methods=["post"], name="Draft risk acceptance")
    def draft(self, request, pk):
        self.get_object().set_state("created")
        return Response({"results": "state updated back to created"})

    @action(detail=True, methods=["post"], name="Accept risk acceptance")
    def accept(self, request, pk):
        if request.user != self.get_object().approver:
            logger.error(
                "Only the approver can accept the risk acceptance",
                user=request.user,
                approver=self.get_object().approver,
            )
            raise PermissionDenied(
                {"error": "Only the approver can accept the risk acceptance"}
            )

        justification, res = self._get_justification(request)
        if justification is None:
            return res
        risk_acceptance = self.get_object()
        risk_acceptance.justification = justification
        risk_acceptance.set_state("accepted")
        self._notify_state(request, risk_acceptance, "accepted")
        return Response({"results": "state updated to accepted"})

    @action(detail=True, methods=["post"], name="Reject risk acceptance")
    def reject(self, request, pk):
        if request.user != self.get_object().approver:
            logger.error(
                "Only the approver can reject the risk acceptance",
                user=request.user,
                approver=self.get_object().approver,
            )
            raise PermissionDenied(
                {"error": "Only the approver can reject the risk acceptance"}
            )

        justification, res = self._get_justification(request)
        if justification is None:
            return res
        risk_acceptance = self.get_object()
        risk_acceptance.justification = justification
        risk_acceptance.set_state("rejected")
        self._notify_state(request, risk_acceptance, "rejected")
        return Response({"results": "state updated to rejected"})

    @action(detail=True, methods=["post"], name="Revoke risk acceptance")
    def revoke(self, request, pk):
        if request.user != self.get_object().approver:
            logger.error(
                "Only the approver can revoke the risk acceptance",
                user=request.user,
                approver=self.get_object().approver,
            )
            raise PermissionDenied(
                {"error": "Only the approver can revoke the risk acceptance"}
            )
        justification, res = self._get_justification(request)
        if justification is None:
            return res
        risk_acceptance = self.get_object()
        risk_acceptance.justification = justification
        risk_acceptance.set_state("revoked")
        self._notify_state(request, risk_acceptance, "revoked")
        return Response({"results": "state updated to revoked"})

    @action(detail=False, methods=["get"], name="Get waiting risk acceptances")
    def waiting(self, request):
        acceptance_count = RiskAcceptance.objects.filter(
            approver=request.user, state="submitted"
        ).count()
        return Response({"count": acceptance_count})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get state choices")
    def state(self, request):
        return Response(dict(RiskAcceptance.ACCEPTANCE_STATE))


class UserFilter(GenericFilterSet):
    is_approver = df.BooleanFilter(method="filter_approver", label="Approver")
    is_applied_control_owner = df.BooleanFilter(
        method="filter_applied_control_owner", label="Applied control owner"
    )
    exclude_current = df.BooleanFilter(
        method="filter_exclude_current", label="Exclude current user"
    )
    # Per-column partial-match search for pickers (the exact-match email/
    # first_name/last_name filters from Meta.fields are kept alongside these).
    email__icontains = df.CharFilter(field_name="email", lookup_expr="icontains")
    first_name__icontains = df.CharFilter(
        field_name="first_name", lookup_expr="icontains"
    )
    last_name__icontains = df.CharFilter(
        field_name="last_name", lookup_expr="icontains"
    )
    # Add-only member pickers: drop users already in the given group.
    exclude_user_groups = df.UUIDFilter(method="filter_exclude_user_groups")
    # Who belongs to a group is not for who can't read the group: such a group
    # matches no user.
    user_groups = df.ModelMultipleChoiceFilter(
        queryset=UserGroup.objects.all(), method="filter_readable_groups"
    )
    idp_groups = df.ModelMultipleChoiceFilter(
        queryset=IdPGroup.objects.all(), method="filter_readable_groups"
    )

    def filter_queryset(self, queryset):
        # Full-view fields are only serialized to who has the full view (see
        # USER_FULL_VIEW_FIELDS); matching on them for anyone else would give the
        # values away, so while any of their lookups is set, other rows never match.
        if any(
            self.form.cleaned_data.get(name) not in EMPTY_VALUES
            for name, f in self.filters.items()
            if f.field_name in USER_FULL_VIEW_FIELDS
        ):
            if self.request is None:
                return queryset.none()
            queryset = queryset.filter(
                Q(folder_id__in=full_user_view_folder_ids(self.request))
                | Q(pk=self.request.user.pk)
            )
        return super().filter_queryset(queryset)

    def filter_exclude_user_groups(self, queryset, name, value):
        # Only honour the exclusion for a group the caller can actually read, so
        # this endpoint can't be used to infer membership of groups they can't see.
        if (
            value
            and self.request
            and RoleAssignment.is_object_readable(self.request.user, UserGroup, value)
        ):
            return queryset.exclude(user_groups__id=value)
        return queryset

    def filter_readable_groups(self, queryset, name, value):
        if not value:
            return queryset
        readable = [
            group
            for group in value
            if self.request
            and RoleAssignment.is_object_readable(
                self.request.user, type(group), group.id
            )
        ]
        return queryset.filter(**{f"{name}__in": readable}).distinct()

    def filter_approver(self, queryset, name, value):
        """we don't know yet which folders will be used, so filter on any folder"""
        approvers_id = RoleAssignment.users_with_permission_anywhere(
            Permission.objects.filter(codename="approve_riskacceptance")
        ).values("id")
        if value:
            return queryset.filter(id__in=approvers_id)
        return queryset.exclude(id__in=approvers_id)

    def filter_applied_control_owner(self, queryset, name, value):
        return queryset.filter(applied_controls__isnull=not value)

    def filter_exclude_current(self, queryset, name, value):
        """Exclude the current user from the queryset"""
        if value and self.request and self.request.user:
            return queryset.exclude(id=self.request.user.id)
        return queryset

    class Meta:
        model = User
        fields = [
            "email",
            "first_name",
            "last_name",
            "is_active",
            "keep_local_login",
            "is_approver",
            "is_third_party",
            "expiry_date",
            "user_groups",
            "idp_groups",
            "exclude_current",
            "representative__entity",
        ]


VALIDATION_FLOW_OPEN_STATUSES = [
    ValidationFlow.Status.SUBMITTED,
    ValidationFlow.Status.CHANGE_REQUESTED,
]


class ValidationFlowFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    requester = df.ModelMultipleChoiceFilter(queryset=User.objects.all())
    approver = df.ModelMultipleChoiceFilter(queryset=User.objects.all())

    linked_models = df.CharFilter(method="filter_linked_models", label="Linked models")

    scope = df.ChoiceFilter(
        method="filter_scope",
        label="Scope",
        choices=[
            ("received", "Received"),
            ("sent", "Sent"),
            ("history", "History"),
        ],
    )

    def filter_scope(self, queryset, name, value):
        """Personal queues: what awaits me, what I sent, what is closed for me."""
        user = getattr(self.request, "user", None)
        if user is None or not user.is_authenticated:
            return queryset.none()
        if value == "received":
            return queryset.filter(
                approver=user, status=ValidationFlow.Status.SUBMITTED
            )
        if value == "sent":
            return queryset.filter(
                requester=user, status__in=VALIDATION_FLOW_OPEN_STATUSES
            )
        if value == "history":
            return queryset.filter(Q(requester=user) | Q(approver=user)).exclude(
                status__in=VALIDATION_FLOW_OPEN_STATUSES
            )
        return queryset

    def filter_linked_models(self, queryset, name, value):
        """
        Filter validation flows by linked model types.
        Usage: ?linked_models=risk_assessments,evidences
        """
        if not value:
            return queryset

        model_types = [m.strip() for m in value.split(",")]
        filtered_qs = queryset

        for model_type in model_types:
            # Use the field name with __isnull=False to check if objects are linked
            filter_kwargs = {f"{model_type}__isnull": False}
            filtered_qs = filtered_qs.filter(**filter_kwargs).distinct()

        return filtered_qs

    class Meta:
        model = ValidationFlow
        fields = [
            "status",
            "filtering_labels",
            "compliance_assessments",
            "risk_assessments",
            "crq_studies",
            "ebios_studies",
            "entity_assessments",
            "findings_assessments",
            "evidences",
            "security_exceptions",
            "policies",
            "requirement_assessments",
            "risk_scenarios",
            "validation_deadline",
        ]


class ValidationFlowViewSet(BaseModelViewSet):
    """
    API endpoint that allows validation flows to be viewed or edited.
    """

    model = ValidationFlow
    serializer_class = ValidationFlowWriteSerializer
    filterset_class = ValidationFlowFilterSet
    search_fields = ["ref_id", "request_notes"]

    def get_queryset(self):
        queryset = super().get_queryset()

        def related_model(field_name):
            return ValidationFlow._meta.get_field(field_name).remote_field.model

        events_qs = FlowEvent.objects.select_related("event_actor").order_by(
            "-created_at"
        )
        compliance_qs = ComplianceAssessment.objects.select_related("perimeter__folder")
        risk_qs = RiskAssessment.objects.select_related("perimeter__folder")
        bia_model = related_model("business_impact_analysis")
        bia_qs = bia_model.objects.select_related("perimeter__folder")
        crq_model = related_model("crq_studies")
        ebios_model = related_model("ebios_studies")
        entity_assessment_model = related_model("entity_assessments")
        entity_assessment_qs = entity_assessment_model.objects.select_related(
            "perimeter__folder"
        )
        findings_assessment_model = related_model("findings_assessments")
        findings_assessment_qs = findings_assessment_model.objects.select_related(
            "perimeter__folder"
        )
        evidence_model = related_model("evidences")
        security_exception_model = related_model("security_exceptions")
        policy_model = related_model("policies")
        processing_model = related_model("processings")
        accreditation_model = related_model("accreditations")
        contract_model = related_model("contracts")

        queryset = queryset.select_related("requester", "approver").prefetch_related(
            Prefetch("events", queryset=events_qs),
            Prefetch("compliance_assessments", queryset=compliance_qs),
            Prefetch("risk_assessments", queryset=risk_qs),
            Prefetch("business_impact_analysis", queryset=bia_qs),
            Prefetch("crq_studies", queryset=crq_model.objects.all()),
            Prefetch("ebios_studies", queryset=ebios_model.objects.all()),
            Prefetch("entity_assessments", queryset=entity_assessment_qs),
            Prefetch("findings_assessments", queryset=findings_assessment_qs),
            Prefetch(
                "evidences",
                queryset=evidence_model.objects.select_related("folder"),
            ),
            Prefetch(
                "security_exceptions",
                queryset=security_exception_model.objects.select_related("folder"),
            ),
            Prefetch(
                "policies",
                queryset=policy_model.objects.select_related("folder"),
            ),
            Prefetch(
                "processings",
                queryset=processing_model.objects.select_related("folder"),
            ),
            Prefetch(
                "accreditations",
                queryset=accreditation_model.objects.select_related("folder"),
            ),
            Prefetch(
                "contracts",
                queryset=contract_model.objects.select_related("folder"),
            ),
            Prefetch(
                "requirement_assessments",
                queryset=RequirementAssessment.objects.select_related(
                    "folder", "requirement"
                ),
            ),
            Prefetch(
                "risk_scenarios",
                queryset=RiskScenario.objects.select_related("folder"),
            ),
        )

        m2m_through_fields = {
            "has_compliance_assessments": ValidationFlow.compliance_assessments.through,
            "has_risk_assessments": ValidationFlow.risk_assessments.through,
            "has_business_impact_analysis": ValidationFlow.business_impact_analysis.through,
            "has_crq_studies": ValidationFlow.crq_studies.through,
            "has_ebios_studies": ValidationFlow.ebios_studies.through,
            "has_entity_assessments": ValidationFlow.entity_assessments.through,
            "has_findings_assessments": ValidationFlow.findings_assessments.through,
            "has_evidences": ValidationFlow.evidences.through,
            "has_security_exceptions": ValidationFlow.security_exceptions.through,
            "has_policies": ValidationFlow.policies.through,
            "has_processings": ValidationFlow.processings.through,
            "has_accreditations": ValidationFlow.accreditations.through,
            "has_contracts": ValidationFlow.contracts.through,
            "has_requirement_assessments": ValidationFlow.requirement_assessments.through,
            "has_risk_scenarios": ValidationFlow.risk_scenarios.through,
        }
        annotations = {
            alias: Exists(through.objects.filter(validationflow_id=OuterRef("pk")))
            for alias, through in m2m_through_fields.items()
        }

        return queryset.annotate(**annotations)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(ValidationFlow.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get linked models choices")
    def linked_models(self, request):
        """Return available model types that can be linked to validation flows"""
        model_types = {
            "compliance_assessments": "Compliance Assessments",
            "risk_assessments": "Risk Assessments",
            "business_impact_analysis": "Business Impact Analysis",
            "crq_studies": "Quantitative Risk Studies",
            "ebios_studies": "EBIOS RM Studies",
            "entity_assessments": "Entity Assessments",
            "findings_assessments": "Findings Assessments",
            "evidences": "Evidences",
            "security_exceptions": "Security Exceptions",
            "policies": "Policies",
            "processings": "Processings",
            "accreditations": "Accreditations",
            "contracts": "Contracts",
            "requirement_assessments": "Requirement Assessments",
            "risk_scenarios": "Risk Scenarios",
        }
        return Response(model_types)

    @action(detail=False, methods=["get"], name="Get inbox counts")
    def inbox_counts(self, request):
        """Tab badges for the personal queues, in a single query round-trip each."""
        user = request.user
        queryset = self.get_queryset()
        return Response(
            {
                "received": queryset.filter(
                    approver=user, status=ValidationFlow.Status.SUBMITTED
                ).count(),
                "sent": queryset.filter(
                    requester=user, status__in=VALIDATION_FLOW_OPEN_STATUSES
                ).count(),
                "history": queryset.filter(Q(requester=user) | Q(approver=user))
                .exclude(status__in=VALIDATION_FLOW_OPEN_STATUSES)
                .count(),
            }
        )

    @action(
        detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated]
    )
    def default_ref_id(self, request):
        try:
            # Use the class method to compute the default ref_id (globally unique)
            default_ref_id = ValidationFlow.get_default_ref_id()
            return Response({"results": default_ref_id})
        except Exception as e:
            logger.error("Error in default_ref_id", error=e)
            return Response(
                {"error": "Error in default_ref_id has occurred."}, status=400
            )


class ActorViewSet(BaseModelViewSet):
    """
    Users, teams and entities that can own or be assigned to objects.

    Lists hide third-party users and deactivated users by default; pass
    `include_third_parties=true` or `include_inactive=true` to include them.
    A deactivated user's actor can still be retrieved by id.
    """

    http_method_names = ["get", "head", "options"]

    model = Actor
    autocomplete_fields = ["type"]
    # An actor is searched through whichever of user/team/entity it wraps: with no
    # search fields the lazy pickers returned an unfiltered, page-capped list.
    search_fields = [
        "user__email",
        "user__first_name",
        "user__last_name",
        "team__name",
        "entity__name",
    ]
    ordering = [
        "type_rank",
        "display_name",
        "id",
    ]

    def get_queryset(self):
        queryset = super().get_queryset()
        queryset = queryset.select_related("user", "team", "entity")

        queryset = queryset.annotate(
            # Define the order: User (1), Team (2), Entity (3)
            type_rank=Case(
                When(user__isnull=False, then=Value(1)),
                When(team__isnull=False, then=Value(2)),
                When(entity__isnull=False, then=Value(3)),
                default=Value(4),  # Fallback
                output_field=IntegerField(),
            ),
            # Combine the different name fields into one column
            display_name=Coalesce(
                "user__email", "team__name", "entity__name", output_field=CharField()
            ),
        )

        allow_entities = (
            GlobalSettings.objects.filter(name=GlobalSettings.Names.GENERAL)
            .values_list("value__allow_assignments_to_entities", flat=True)
            .first()
        )
        if not allow_entities:
            queryset = queryset.filter(entity__isnull=True)

        try:
            workspace = UUID(self.request.query_params.get("respondents_of", ""))
        except ValueError:
            workspace = None
        # Only the respondents of that workspace: other vendors' stay hidden.
        respondents = (
            User.objects.filter(
                user_groups__folder_id=workspace,
                user_groups__name=UserGroupCodename.THIRD_PARTY_RESPONDENT.value,
            )
            if workspace
            else User.objects.none()
        )
        if self.request.query_params.get("respondents_only", "").lower() == "true":
            queryset = queryset.filter(user__in=respondents)
        if self.request.query_params.get("preferred_only", "").lower() == "true":
            # A user may represent several vendors: only the one audited here counts.
            preferred = (
                Representative.objects.filter(
                    user=OuterRef("user"),
                    is_preferred=True,
                    entity__entityassessment__compliance_assessment__folder_id=workspace,
                )
                if workspace
                else Representative.objects.none()
            )
            queryset = queryset.filter(Exists(preferred))

        include_third_parties = self.request.query_params.get(
            "include_third_parties", "false"
        )
        if include_third_parties.lower() != "true":
            third_parties = Actor.objects.filter(user__is_third_party=True).exclude(
                user__in=respondents
            )
            queryset = queryset.exclude(id__in=third_parties)

        # Deactivated users are hidden from browsing (list, autocomplete) so they
        # stop crowding pickers, but still resolve by id from the objects they
        # own. Filters and selected-value hydration pass include_inactive=true.
        include_inactive = self.request.query_params.get("include_inactive", "false")
        if (
            self.action in ("list", "autocomplete")
            and include_inactive.lower() != "true"
        ):
            queryset = queryset.filter(Q(user__isnull=True) | Q(user__is_active=True))

        # Service account users are managed via /api/iam/service-accounts/
        # and must never surface in owner/assignee pickers.
        queryset = queryset.exclude(user__service_account__isnull=False)

        return queryset.order_by("type_rank", "display_name")


class TeamViewSet(BaseModelViewSet):
    model = Team
    filterset_fields = ["name", "folder"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "leader")
            .prefetch_related("members", "deputies")
        )


class UserViewSet(BaseModelViewSet):
    """
    API endpoint that allows users to be viewed or edited
    """

    model = User
    filterset_class = UserFilter
    search_fields = ["email", "first_name", "last_name"]
    autocomplete_fields = ["first_name", "last_name", "email", "is_active"]

    # Sorting on a full-view field (or listing superusers first) gives its values
    # away, so it is only offered to whoever has the full view of every listed user.
    BASE_VIEW_ORDERING_FIELDS = [
        "id",
        "created_at",
        "updated_at",
        "folder",
        "email",
        "first_name",
        "last_name",
        "is_active",
        "is_third_party",
        "date_joined",
    ]

    def filter_queryset(self, queryset):
        # Checked against the rows about to be listed. Single-object actions don't
        # sort and pickers don't need superusers first, so both skip the query and
        # get the base-view ordering.
        if not self.detail and self.action != "autocomplete":
            self._full_view_of_every_row = self._has_full_view_of(queryset)
        return super().filter_queryset(queryset)

    def _has_full_view_of(self, queryset) -> bool:
        """Whether the requester has the full view of every user in `queryset`."""
        return (
            not queryset.exclude(folder_id__in=full_user_view_folder_ids(self.request))
            .exclude(pk=self.request.user.pk)
            .exists()
        )

    def _has_full_view_of_every_row(self) -> bool:
        if getattr(self, "request", None) is None:
            # Schema generation introspects the ordering without a request.
            return True
        return getattr(self, "_full_view_of_every_row", False)

    @property
    def ordering(self):
        if self._has_full_view_of_every_row():
            return ["-is_active", "-is_superuser", "email", "id"]
        return ["-is_active", "email", "id"]

    @property
    def ordering_fields(self):
        if self._has_full_view_of_every_row():
            return "__all__"
        return self.BASE_VIEW_ORDERING_FIELDS

    @action(detail=True, name="Get write data")
    def object(self, request, pk):
        # The base action builds the serializer without context; the full-view
        # fields need the request to decide what this requester may see.
        serializer_class = self.get_serializer_class(action="update")
        return Response(
            serializer_class(
                self.get_object(), context=self.get_serializer_context()
            ).data
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get language choices")
    def language(self, request):
        return Response(dict(settings.LANGUAGES))

    @action(detail=True, name="Teams the user belongs to")
    def teams(self, request, pk=None):
        """Membership is three separate relations, and which one matched is the useful
        part -- it is why the user is addressed when the team is.

        Its own action rather than a field on UserReadSerializer: that serializer feeds
        the users list, where three relation lookups per row would be an N+1.
        """
        user = self.get_object()
        led = set(Team.objects.filter(leader=user).values_list("id", flat=True))
        deputy = set(user.deputy_teams.values_list("id", flat=True))
        member = set(user.teams.values_list("id", flat=True))

        # `view_user` is not `view_team`: retrieving the user must not disclose teams
        # in domains the requester cannot browse. Same masking `retrieve` applies to
        # the `user_groups` beside this on the profile page.
        viewable = set(RoleAssignment.get_viewable_object_ids(request.user, Team))

        rows = []
        for team in Team.objects.filter(
            id__in=(led | deputy | member) & viewable
        ).select_related("folder"):
            rows.append(
                {
                    "id": str(team.id),
                    "str": str(team),
                    "role": "leader"
                    if team.id in led
                    else "deputy"
                    if team.id in deputy
                    else "member",
                    "folder": {"id": str(team.folder_id), "str": str(team.folder)}
                    if team.folder_id
                    else None,
                    "team_email": team.team_email or None,
                }
            )
        return Response(sorted(rows, key=lambda r: r["str"].lower()))

    def _third_party_visibility(self) -> Q:
        """Third-party users are created in Global, where the baseline role lets
        every member view users, but what makes one relevant is the entity it
        represents. So it shows only to those who can view one of its
        `Representative` rows, or who have the full view of users where it sits
        (`view_user_full` or `change_user`, see the full-view-permissions ADR), and
        to itself. Internal users are unaffected.

        This scopes the users endpoint only. Their names on objects the requester
        can read still render: `_filter_related_fields` checks User viewability
        on its own, not through this queryset."""
        user = self.request.user
        representative_user_ids = Representative.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(user, Representative),
            user__isnull=False,
        ).values("user_id")
        return (
            Q(is_third_party=False)
            | Q(pk=user.pk)
            | Q(pk__in=representative_user_ids)
            | Q(folder_id__in=full_user_view_folder_ids(self.request))
        )

    def get_queryset(self):
        # Use base IAM filtering
        # but ensure current user is always included
        # Service account users are managed via /api/iam/service-accounts/.
        queryset = (
            (super().get_queryset() | User.objects.filter(pk=self.request.user.pk))
            .exclude(service_account__isnull=False)
            .filter(self._third_party_visibility())
        )

        # The autocomplete path serializes only id/name/email — skip the
        # user_groups prefetch so it stays lightweight at scale.
        if self.action == "autocomplete":
            return queryset.distinct()

        # Add prefetch for user_groups visibility
        viewable_user_group_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, UserGroup
        )
        return (
            queryset.distinct()
            .select_related("folder")  # serialized by UserReadSerializer.folder
            .prefetch_related(
                Prefetch(
                    "user_groups",
                    queryset=UserGroup.objects.filter(id__in=viewable_user_group_ids)
                    .select_related("folder")
                    .only("id", "builtin", "name", "folder", "folder__name"),
                ),
                # UserReadSerializer.idp_groups and .has_mfa_enabled, per row.
                "idp_groups",
                "authenticator_set",
            )
        )

    # Fields whose change on a direct administrator could end in a zero-admin
    # lockout: group membership (stripping BI-UG-ADM) and the lifecycle fields
    # that deactivate, now or on expiry.
    LOCKOUT_SENSITIVE_FIELDS = ("user_groups", "is_active", "expiry_date")

    def perform_update(self, serializer):
        """Authoritative pass on the last-admin invariants, under the admin-group
        lock and in the same transaction as the write.

        UserWriteSerializer runs the same predicates during validation, but that
        read happens before any lock is taken, so on its own it is check-then-act:
        two concurrent requests stripping BI-UG-ADM from two *different* admins
        both see a second admin still standing and both proceed, leaving none.

        This lives in perform_update rather than update() because batch_action
        calls it directly. A lock only excludes writers that take it, so leaving
        the batch path outside would not merely leave batch writes unprotected —
        it would let them slip past the lock a concurrent update() is holding.
        NOTE: select_for_update is a no-op on SQLite, which has no
        SELECT ... FOR UPDATE; the checks still hold there, only the window stays
        open."""
        instance = serializer.instance
        attrs = serializer.validated_data
        if not (
            instance is not None
            and any(field in attrs for field in self.LOCKOUT_SENSITIVE_FIELDS)
            and UserGroup.objects.filter(user=instance, name="BI-UG-ADM").exists()
        ):
            return super().perform_update(serializer)

        with transaction.atomic():
            UserGroup.objects.select_for_update().filter(name="BI-UG-ADM").first()
            if "user_groups" in attrs and UserWriteSerializer.strips_last_admin_group(
                instance, attrs["user_groups"]
            ):
                self._deny_lockout(
                    "last_admin_group",
                    {"error": "attemptToRemoveOnlyAdminUserGroup"},
                    instance,
                )
            offending = UserWriteSerializer.deactivates_last_active_admin(
                instance, attrs
            )
            if offending:
                self._deny_lockout(
                    "last_active_admin",
                    {
                        field: ["attemptToDeactivateOnlyAdminAccountError"]
                        for field in offending
                    },
                    instance,
                )
            return super().perform_update(serializer)

    def _deny_lockout(self, guard: str, errors: dict, user) -> None:
        """Log the refused write as a security event, then raise it. Raising
        inside perform_update rolls the transaction back, and batch_action
        collects the PermissionDenied into its per-object `failed` list."""
        logger.warning(
            "denied privileged user operation",
            guard=guard,
            errors=errors,
            requester=self.request.user.email,
            target=user.email,
        )
        raise PermissionDenied(errors)

    def _deny_destroy(self, guard: str, error_key: str, user) -> None:
        """Log the denied deletion as a security event, then raise it. DRF
        renders the dict detail as the response body, so the payload stays
        `{"error": ...}` on both the single-object and batch paths."""
        errors = {"error": error_key}
        logger.warning(
            "denied privileged user operation",
            guard=guard,
            errors=errors,
            requester=self.request.user.email,
            target=user.email,
        )
        raise PermissionDenied(errors)

    def perform_destroy(self, instance):
        """Every deletion guard lives here, not in destroy(): batch_action calls
        perform_destroy() directly, so a guard placed in destroy() would leave
        POST /users/batch-action/ {"action": "delete"} as an unguarded path to
        the very deletions this protects against."""
        # SCIM owns this account's lifecycle: identity fields are immutable via
        # the API (see UserWriteSerializer) and deprovisioning normally arrives
        # through SCIM. Manual deletion is the admin-only escape hatch for a
        # decommissioned SCIM integration, not a user-manager operation.
        if instance.is_scim_managed and not self.request.user.is_admin():
            self._deny_destroy("scim_delete", "onlyAdminCanDeleteScimAccount", instance)
        # Deleting an administrator is a lifecycle operation on the admin
        # group's power: require the right that guards its membership, so the
        # deactivation guard (UserWriteSerializer) can't be bypassed by
        # reaching for the bigger hammer. Non-admin accounts stay deletable
        # with plain delete_user, consistent with their deactivation.
        if instance.is_admin() and not RoleAssignment.is_access_allowed(
            user=self.request.user,
            perm=UserWriteSerializer._change_usergroup_perm(),
            folder=Folder.get_root_folder(),
        ):
            self._deny_destroy(
                "admin_delete", "deletingAdminAccountRequiresAdminRights", instance
            )
        # Protect the last direct (locally-managed) administrator — see update().
        if UserGroup.objects.filter(user=instance, name="BI-UG-ADM").exists():
            with transaction.atomic():
                # Lock the admin group row so this check-then-act can't race a
                # concurrent admin removal into a zero-admin lockout.
                # NOTE: a no-op on SQLite, which has no SELECT ... FOR UPDATE;
                # the check itself still holds, only the race window remains.
                UserGroup.objects.select_for_update().filter(name="BI-UG-ADM").first()
                direct_admin_count = User.objects.filter(
                    user_groups__name="BI-UG-ADM"
                ).count()
                if direct_admin_count == 1:
                    self._deny_destroy(
                        "last_admin_delete",
                        "attemptToDeleteOnlyAdminAccountError",
                        instance,
                    )
                return super().perform_destroy(instance)

        return super().perform_destroy(instance)


class TranslatedNameOrderingFilter(SmartOrderingFilter):
    """
    In-memory ordering filter for models whose __str__() returns a
    locale-translated name (e.g. Role, UserGroup).

    Subclasses set ``translated_ordering_field`` and override ``sort_key(obj)``
    to control the sort.  Falls back to SQL ordering for other fields.
    DRF pagination works because it can slice the returned list.
    """

    translated_ordering_field = "name"  # default; override in subclass

    def sort_key(self, obj):
        return str(obj).casefold()

    def _stable_sort_key(self, obj):
        # In-memory sorts are re-run per page request, so tied sort keys need
        # the same pk tiebreak as SQL ordering to keep slices consistent.
        return (self.sort_key(obj), str(obj.pk))

    def _requested_ordering(self, request, queryset, view):
        """Ordering terms minus the pk tiebreaker SmartOrderingFilter appends."""
        ordering = self.get_ordering(request, queryset, view) or []
        return [f for f in ordering if f.lstrip("-") not in ("pk", "id")]

    def filter_queryset(self, request, queryset, view):
        # autocomplete serves the same rows to lazy pickers and must get the
        # same in-memory search and stable ordering as list.
        if getattr(view, "action", None) not in ("list", "autocomplete"):
            return queryset

        ordering = self._requested_ordering(request, queryset, view)
        field = self.translated_ordering_field
        if len(ordering) == 1 and ordering[0].lstrip("-") == field:
            desc = ordering[0].startswith("-")
            data = list(queryset)
            data.sort(key=self._stable_sort_key, reverse=desc)
            return data

        return super().filter_queryset(request, queryset, view)


class RoleFilter(TranslatedNameOrderingFilter):
    """
    Combined search + ordering filter for roles.
    Builtin role names are translated at runtime.
    """

    translated_ordering_field = "name"

    def filter_queryset(self, request, queryset, view):
        # autocomplete serves the same rows to lazy pickers and must get the
        # same in-memory search and stable ordering as list.
        if getattr(view, "action", None) not in ("list", "autocomplete"):
            return queryset

        data = list(queryset)

        # In-memory search: match against translated name and description
        search_term = request.query_params.get("search", "").strip()
        if search_term:
            term = search_term.casefold()
            data = [
                obj
                for obj in data
                if term in str(obj).casefold()
                or term in (obj.description or "").casefold()
            ]

        # In-memory ordering
        ordering = self._requested_ordering(request, queryset, view)
        if (
            len(ordering) == 1
            and ordering[0].lstrip("-") == self.translated_ordering_field
        ):
            desc = ordering[0].startswith("-")
            data.sort(key=self._stable_sort_key, reverse=desc)
        else:
            # Default: sort by translated name
            data.sort(key=self._stable_sort_key)

        return data


class UserGroupFilter(TranslatedNameOrderingFilter):
    """
    Combined search + ordering filter for user groups.
    Both need in-memory processing because builtin group names
    are translated at runtime and don't match their DB values.
    """

    translated_ordering_field = "name"

    def _full_display(self, obj):
        """Build the full searchable label from the complete folder path.
        Untruncated (unlike the frontend display) for broader matching."""
        path = obj.get_folder_full_path()
        ancestors = [f.name for f in path[:-1]]
        return " / ".join(ancestors + [str(obj)])

    def sort_key(self, obj):
        path = tuple(f.name.casefold() for f in obj.get_folder_full_path())
        return path + (str(obj).casefold(),)

    def filter_queryset(self, request, queryset, view):
        # autocomplete serves the same rows to lazy pickers and must get the
        # same in-memory search and stable ordering as list.
        if getattr(view, "action", None) not in ("list", "autocomplete"):
            return queryset

        data = list(queryset)

        # In-memory search: match against full rendered label
        search_term = request.query_params.get("search", "").strip()
        if search_term:
            term = search_term.casefold()
            data = [obj for obj in data if term in self._full_display(obj).casefold()]

        # In-memory ordering
        ordering = self._requested_ordering(request, queryset, view)
        if (
            len(ordering) == 1
            and ordering[0].lstrip("-") == self.translated_ordering_field
        ):
            desc = ordering[0].startswith("-")
            data.sort(key=self._stable_sort_key, reverse=desc)
        else:
            # Default: sort by translated name (naturally groups by folder)
            data.sort(key=self._stable_sort_key)

        return data


class UserGroupViewSet(BaseModelViewSet):
    """
    API endpoint that allows user groups to be viewed or edited
    """

    model = UserGroup
    ordering_fields = ["name"]
    filterset_fields = ["folder"]
    filter_backends = [
        DjangoFilterBackend,
        UserGroupFilter,
    ]
    autocomplete_serializer_class = UserGroupAutocompleteSerializer
    # Membership is a property of the *group* (folder = its domain), not of the
    # globally-scoped User. Authorizing add/remove members on change_usergroup —
    # checked against the group's folder by has_object_permission — lets a domain
    # manager manage the membership of groups in their domain (and subdomains, via
    # folder recursion) without holding change_user, which is Global-only.
    permission_overrides = {
        "add_members": "change_usergroup",
        "remove_members": "change_usergroup",
    }

    def get_queryset(self):
        queryset = super().get_queryset().select_related("folder")
        # UserGroupFilter sorts and searches every visible group by its folder
        # path (get_folder_full_path reads folder.ancestors) in list and
        # autocomplete: without the prefetch, one query per group on each page
        # request. Other actions read the path of one group at most.
        if self.action in ("list", "autocomplete"):
            queryset = queryset.prefetch_related("folder__ancestors")
        return queryset

    # Deletion of built-in groups is blocked generically by the permission layer.

    MEMBER_BATCH_LIMIT = BATCH_SIZE_LIMIT

    def _member_ids(self, request) -> list[str]:
        ids = request.data.get("users")
        if isinstance(ids, str):
            ids = [i for i in ids.split(",") if i]
        ids = [i for i in (ids or []) if i]
        if not ids:
            raise DRFValidationError({"users": ["This field is required."]})
        if len(ids) > self.MEMBER_BATCH_LIMIT:
            raise DRFValidationError(
                {"users": [f"Too many ids (max {self.MEMBER_BATCH_LIMIT})"]}
            )
        return ids

    @action(detail=True, methods=["post"], url_path="add-members")
    def add_members(self, request, pk=None):
        """Add users to this group. Only the M2M through-rows are written — no User
        attribute is touched — so membership management is granted without leaking
        change_user. Authorized on the group's folder (see permission_overrides)."""
        group = self.get_object()
        users = User.objects.filter(pk__in=self._member_ids(request))
        group.user_set.add(*users)
        logger.info(
            "users added to user group",
            user_group=group,
            users=list(users),
            actor=request.user,
        )
        return Response({"count": group.user_set.count()})

    def _blocks_domain_admin_self_removal(self, actor, group, ids) -> bool:
        """A user may not strip their own domain-admin entitlement by removing
        themselves from a group that grants Domain Manager (BI-RL-DMA) — that would
        be a self-lockout. Exempt when the actor still administers the domain from a
        higher level (a global admin, or a parent-domain manager); removal by anyone
        else is unaffected."""
        if str(actor.pk) not in {str(i) for i in ids}:
            return False  # not removing self
        grants_domain_admin = RoleAssignment.objects.filter(
            user_group=group, role__name="BI-RL-DMA"
        ).exists()
        if not grants_domain_admin:
            return False
        # is_access_allowed walks up from the PARENT folder, so a match means the
        # actor holds group-management rights at a strictly higher level (global or
        # parent domain) — never via this group's own scope.
        parent = group.folder.parent_folder
        if parent is not None and RoleAssignment.is_access_allowed(
            actor,
            Permission.objects.get(codename="change_usergroup"),
            parent,
        ):
            return False
        return True

    @action(detail=True, methods=["post"], url_path="remove-members")
    def remove_members(self, request, pk=None):
        """Remove users from this group (batch). Same authorization as add_members.
        Protects the last direct BI-UG-ADM administrator, mirroring UserViewSet, so
        membership management can never strip the lockout-proof admin anchor."""
        group = self.get_object()
        ids = self._member_ids(request)
        users = User.objects.filter(pk__in=ids)

        if group.name == "BI-UG-ADM":
            with transaction.atomic():
                # Lock the admin group row so concurrent removals serialize; without
                # it the last-admin check is a TOCTOU that can strip every admin.
                UserGroup.objects.select_for_update().get(pk=group.pk)
                direct_admin_count = User.objects.filter(
                    user_groups__name="BI-UG-ADM"
                ).count()
                removing = group.user_set.filter(pk__in=ids).count()
                if direct_admin_count - removing < 1:
                    return Response(
                        {"error": "attemptToRemoveOnlyAdminUserGroup"},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                group.user_set.remove(*users)
        elif self._blocks_domain_admin_self_removal(request.user, group, ids):
            return Response(
                {"error": "attemptToRemoveSelfFromDomainAdminGroup"},
                status=status.HTTP_403_FORBIDDEN,
            )
        else:
            group.user_set.remove(*users)

        logger.info(
            "users removed from user group",
            user_group=group,
            users=list(users),
            actor=request.user,
        )
        return Response({"count": group.user_set.count()})


class IdPGroupViewSet(BaseModelViewSet):
    """
    API endpoint that allows IdP groups to be viewed or edited
    """

    model = IdPGroup
    feature_flag = ("idp_groups", "jit_provisioning")
    ordering_fields = ["name"]
    search_fields = ["name"]

    def get_permissions(self):
        return super().get_permissions() + [FeatureFlagRequired()]


class RoleAssignmentViewSet(BaseModelViewSet):
    """
    API endpoint that allows role assignments to be viewed or edited.
    """

    model = RoleAssignment
    ordering = ["builtin", "folder"]
    filterset_fields = ["folder"]

    def get_queryset(self):
        return super().get_queryset().exclude(user__service_account__isnull=False)


class FolderFilter(GenericFilterSet):
    parent_folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    # ref_id is unique across folders: an exact lookup returns one folder at most.
    # Not stripped here: filter_by_ref_id trims exactly as the unique index does.
    ref_id = df.CharFilter(method="filter_ref_id", strip=False)

    owned = df.BooleanFilter(method="get_owned_folders", label="owned")
    content_type = df.MultipleChoiceFilter(
        choices=Folder.ContentType, lookup_expr="icontains"
    )

    def filter_ref_id(self, queryset, name, value):
        return Folder.filter_by_ref_id(queryset, value)

    def get_owned_folders(self, queryset, name, value):
        owned_folders_id = []
        for folder in Folder.objects.all():
            if folder.owner.all().first():
                owned_folders_id.append(folder.id)
        if value:
            return queryset.filter(id__in=owned_folders_id)
        return queryset.exclude(id__in=owned_folders_id)

    class Meta:
        model = Folder
        fields = [
            "name",
            "content_type",
            "owner",
            "owned",
            "filtering_labels",
        ]


class FolderViewSet(ExportMixin, BaseModelViewSet):
    """
    API endpoint that allows folders to be viewed or edited.
    """

    model = Folder
    filterset_class = FolderFilter
    search_fields = ["name", "ref_id"]

    # Columns mirror the domains import template, so an export can be re-imported.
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
            # Only the start of a cell can trigger a formula, and the default
            # escaping covers it; escaping each label would corrupt the list.
            # Annotated in _get_export_queryset.
            "domain": {"source": "export_parent_name", "label": "domain"},
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(o.label for o in qs.all()),
            },
            "create_iam_groups": {
                "source": "create_iam_groups",
                "label": "create_iam_groups",
            },
        },
        "filename": "domains_export",
        # Replaced by a visibility-scoped Prefetch in _get_export_queryset; kept so
        # the CSV export iterates the prefetched queryset rather than .iterator().
        "prefetch_related": ["filtering_labels"],
    }

    # Counts stop past this many rows, so a large subtree is never scanned in full:
    # a count over it is returned as the cap and flagged as capped.
    MOVE_PREVIEW_COUNT_CAP = 1000
    # The folder types and models the move preview counts on a line of their own,
    # mapped to the i18n key of that line. Every other type is summed under
    # "otherObjects": most are internal records a user would not recognise.
    MOVE_PREVIEW_FOLDER_LABELS = {
        Folder.ContentType.DOMAIN: "domains",
        Folder.ContentType.ENCLAVE: "enclaves",
    }
    MOVE_PREVIEW_MODEL_LABELS = {
        "core.Perimeter": "perimeters",
        "core.ComplianceAssessment": "complianceAssessments",
        "core.RiskAssessment": "riskAssessments",
        "ebios_rm.EbiosRMStudy": "ebiosRMStudies",
        "resilience.BusinessImpactAnalysis": "businessImpactAnalysis",
        "core.Asset": "assets",
        "core.AppliedControl": "appliedControls",
        "core.Evidence": "evidences",
        "core.Incident": "incidents",
        "core.Vulnerability": "vulnerabilities",
        "core.SecurityException": "securityExceptions",
        "core.RiskAcceptance": "riskAcceptances",
        "core.Threat": "threats",
        "core.ReferenceControl": "referenceControls",
        "core.FindingsAssessment": "findingsAssessments",
        "core.Finding": "findings",
        "tprm.Entity": "entities",
        "privacy.Processing": "processings",
        "core.TaskTemplate": "taskTemplates",
    }

    @action(detail=False, methods=["post"], url_path="move-preview")
    def move_preview(self, request: Request) -> Response:
        """What moving the listed domains together carries along.

        Covers the listed domains the caller may change; other folders are left out.
        `subjects` says for each one whether it sits below another listed domain:
        moved to a common target, it leaves that subtree. `carried` counts the
        folders and everything filed under the moved subtrees, whatever the caller
        may view, and names none of them: one group per type of
        `MOVE_PREVIEW_FOLDER_LABELS` and `MOVE_PREVIEW_MODEL_LABELS`, labelled by its
        i18n key, then an "otherObjects" group for the rest. Counts stop at
        `MOVE_PREVIEW_COUNT_CAP`, with `capped` (per group and overall) set when
        there are more. 400 if `ids` is empty or longer than `BATCH_SIZE_LIMIT`,
        403 if none is changeable.
        """
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not ids:
            return Response(
                {"error": "No ids provided"}, status=status.HTTP_400_BAD_REQUEST
            )
        if len(ids) > BATCH_SIZE_LIMIT:
            return Response(
                {"error": "too many ids", "max": BATCH_SIZE_LIMIT},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subjects = sorted(
            self.get_queryset()
            .filter(
                id__in=ids,
                builtin=False,
                content_type=Folder.ContentType.DOMAIN,
            )
            .filter(
                id__in=RoleAssignment.get_changeable_object_ids(request.user, Folder)
            ),
            key=lambda folder: folder.name.lower(),
        )
        if not subjects:
            return Response(status=status.HTTP_403_FORBIDDEN)

        subject_ids = {folder.id for folder in subjects}
        closure = Folder.descendants.through.objects
        below_selected = set(
            closure.filter(
                from_folder_id__in=subject_ids, to_folder_id__in=subject_ids
            ).values_list("to_folder_id", flat=True)
        )
        # The moved subtrees stay a subquery: spelled out, they could put thousands
        # of ids in every query below.
        descendant_ids = closure.filter(from_folder_id__in=subject_ids).values(
            "to_folder_id"
        )

        cap = self.MOVE_PREVIEW_COUNT_CAP
        groups: list[dict] = []

        def capped_count(queryset: models.QuerySet) -> int:
            return queryset.order_by()[: cap + 1].count()

        def add_group(label: str, count: int) -> None:
            if count:
                groups.append(
                    {"label": label, "count": min(count, cap), "capped": count > cap}
                )

        # Every folder below a moved domain moves with it, enclaves included.
        carried_folders = Folder.objects.filter(id__in=descendant_ids).exclude(
            id__in=subject_ids
        )
        for content_type, label in self.MOVE_PREVIEW_FOLDER_LABELS.items():
            add_group(
                label, capped_count(carried_folders.filter(content_type=content_type))
            )
        other_count = capped_count(
            carried_folders.exclude(
                content_type__in=list(self.MOVE_PREVIEW_FOLDER_LABELS)
            )
        )

        in_subtree = Q(folder_id__in=subject_ids) | Q(folder_id__in=descendant_ids)
        content_models = {
            model._meta.label: model
            for model in self._folder_content_models(exempt=frozenset())
        }
        for model_label, label in self.MOVE_PREVIEW_MODEL_LABELS.items():
            if model := content_models.pop(model_label, None):
                add_group(label, capped_count(model._base_manager.filter(in_subtree)))
        for model in content_models.values():
            # Once over the cap, the other types cannot change what is shown.
            if other_count > cap:
                break
            other_count += capped_count(model._base_manager.filter(in_subtree))
        add_group("otherObjects", other_count)

        return Response(
            {
                "subjects": [
                    {
                        "id": str(folder.id),
                        "name": folder.name,
                        "below_selected": folder.id in below_selected,
                    }
                    for folder in subjects
                ],
                "carried": {
                    "count": sum(g["count"] for g in groups),
                    "capped": any(g["capped"] for g in groups),
                    "groups": groups,
                },
            }
        )

    def cascade_preclear(self, instance):
        # Rows of the domain tree that PROTECT other rows of the same tree.
        # References from outside the tree are not cleared and still block.
        folders = instance.get_sub_folders(include_self=True)
        return [
            KillChain.objects.filter(folder__in=folders),
            DoraIncidentReport.objects.filter(folder__in=folders),
            ComplianceAssessment.objects.filter(
                folder__in=folders, campaign__isnull=False
            ),
            SolutionSubcontractor.objects.filter(
                solution__provider_entity__folder__in=folders
            ),
        ]

    def _get_export_queryset(self):
        # Only domains round-trip through the import: the root folder is implicit,
        # and enclaves or personal folders are not created there.
        # The list view masks the parents and labels the user may not view, and
        # the export must not reveal them either. A blank parent is placed at the
        # root on creation and left untouched on update.
        viewable_folders = RoleAssignment.get_viewable_object_ids(
            self.request.user, Folder
        )
        viewable_labels = RoleAssignment.get_viewable_object_ids(
            self.request.user, FilteringLabel
        )
        return (
            super()
            ._get_export_queryset()
            .filter(content_type=Folder.ContentType.DOMAIN)
            .annotate(
                export_parent_name=Case(
                    When(
                        parent_folder__content_type=Folder.ContentType.DOMAIN,
                        parent_folder_id__in=viewable_folders,
                        then=F("parent_folder__name"),
                    ),
                    default=Value(""),
                    output_field=CharField(),
                )
            )
            .prefetch_related(None)
            .prefetch_related(
                Prefetch(
                    "filtering_labels",
                    queryset=FilteringLabel.objects.filter(id__in=viewable_labels),
                )
            )
        )

    def perform_create(self, serializer):
        """
        Create the default user groups after domain creation
        """
        folder = serializer.save()
        Folder.create_default_ug_and_ra(folder)

    @action(detail=False, methods=["post"])
    def reorganize(self, request):
        """Apply a set of folder moves and deletions as one transaction.

        Payload: {"moves": [{"folder", "parent_folder", "from_parent"}],
                  "deletes": [{"folder"}]}
        """
        moves = request.data.get("moves") or []
        deletes = request.data.get("deletes") or []
        if not isinstance(moves, list) or not isinstance(deletes, list):
            return Response(
                {"moves": "moves and deletes must be lists"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Every entry is read with .get(), so a bare string would 500 rather than 400.
        if not all(isinstance(entry, dict) for entry in (*moves, *deletes)):
            return Response(
                {"moves": "each move and delete must be an object"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not moves and not deletes:
            return Response(
                {"moves": "At least one move or delete is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Each delete scans every model for a folder FK, so an unbounded batch is
        # folder count times model count in one request.
        if len(moves) + len(deletes) > BATCH_SIZE_LIMIT:
            return Response(
                {"error": "too many ids", "max": BATCH_SIZE_LIMIT},
                status=status.HTTP_400_BAD_REQUEST,
            )

        seen: set[str] = set()
        for move in moves:
            folder_id = str(move.get("folder", ""))
            if folder_id in seen:
                return Response(
                    {"moves": f"Folder {folder_id} appears more than once"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            seen.add(folder_id)
            # Required: guards against overwriting a concurrent change.
            if not move.get("from_parent"):
                return Response(
                    {
                        "moves": f"Move for folder {folder_id} is missing from_parent, "
                        "which is required so a concurrent change cannot be overwritten"
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # An unreadable folder reads as missing rather than as a target.
        visible = {str(f.id): f for f in self.get_queryset()}

        conflicts = []
        planned = []
        for move in moves:
            folder_id = str(move.get("folder", ""))
            target_id = str(move.get("parent_folder", ""))
            folder = visible.get(folder_id)
            target = visible.get(target_id)

            if folder is None:
                conflicts.append({"folder": folder_id, "reason": "folderGone"})
                continue
            if target is None:
                conflicts.append({"folder": folder_id, "reason": "targetGone"})
                continue

            expected = move.get("from_parent")
            current = str(folder.parent_folder_id) if folder.parent_folder_id else None
            if str(expected) != str(current):
                conflicts.append(
                    {
                        "folder": folder_id,
                        "reason": "movedElsewhere",
                        "name": folder.name,
                        "current_parent": current,
                    }
                )
                continue

            if current == target_id:
                continue  # already where the draft wants it

            planned.append((folder, target, current))

        planned_deletes = []
        seen_deletes: set[str] = set()
        for entry in deletes:
            folder_id = str(entry.get("folder", ""))
            if folder_id in seen_deletes:
                continue  # destroying it twice would double the reported count
            seen_deletes.add(folder_id)
            folder = visible.get(folder_id)
            if folder is None:
                conflicts.append({"folder": folder_id, "reason": "folderGone"})
                continue
            if folder.content_type == Folder.ContentType.ROOT:
                conflicts.append({"folder": folder_id, "reason": "cannotDeleteRoot"})
                continue
            if folder_id in seen:
                conflicts.append({"folder": folder_id, "reason": "movedAndDeleted"})
                continue
            planned_deletes.append(folder)

        if conflicts:
            return Response({"conflicts": conflicts}, status=status.HTTP_409_CONFLICT)

        try:
            self._apply_reorganisation(planned, planned_deletes)
        except ReorganisationConflict as exc:
            return Response(
                {"conflicts": exc.conflicts}, status=status.HTTP_409_CONFLICT
            )

        # No inverse is returned: replaying a stale one would overwrite concurrent
        # changes. Reverting means drafting the moves back.
        return Response(
            {
                "applied": len(planned),
                "deleted": len(planned_deletes),
                "skipped": len(moves) - len(planned),
            }
        )

    @staticmethod
    def _folder_content_models(
        exempt: frozenset[str] = frozenset({"iam.UserGroup", "iam.RoleAssignment"}),
    ) -> list:
        """Every model that could hold a folder's content, except the `exempt` labels.

        Exhaustive rather than curated: deletion cascades through every FK. By default
        the IAM objects every domain auto-provisions are exempt, or nothing would be
        deletable. Proxies are left out: their concrete model already covers their
        rows. Models whose table this edition never created are dropped up front:
        probing one raises, and on PostgreSQL that aborts the surrounding transaction,
        so the error cannot simply be caught and skipped.
        """
        from django.apps import apps
        from django.db import connection

        tables = set(connection.introspection.table_names())
        return [
            model
            for model in apps.get_models()
            if model is not Folder
            and not model._meta.proxy
            and model._meta.label not in exempt
            and model._meta.db_table in tables
            and any(
                f.name == "folder" and f.related_model is Folder
                for f in model._meta.fields
            )
        ]

    @staticmethod
    def _folder_emptiness_blocker(folder, content_models) -> "str | None":
        """Why this folder may not be deleted, or None."""
        if Folder.objects.filter(parent_folder=folder).exists():
            return "hasSubDomains"
        for model in content_models:
            if model.objects.filter(folder=folder).exists():
                return "notEmpty"
        return None

    def _apply_reorganisation(self, planned, planned_deletes):
        with transaction.atomic():
            # The plan was built outside this transaction, so re-read every row it
            # touches under lock: a concurrent move or delete may have invalidated it,
            # and the stale instances would write back their whole pre-read state.
            # Ordered, so two reorganisations cannot deadlock against each other.
            ids = (
                {folder.id for folder, _, _ in planned}
                | {target.id for _, target, _ in planned}
                | {folder.id for folder in planned_deletes}
            )
            fresh = {
                f.id: f
                for f in Folder.objects.select_for_update()
                .filter(id__in=ids)
                .order_by("id")
            }

            conflicts = []
            for folder, target, expected in planned:
                current = fresh.get(folder.id)
                if current is None:
                    conflicts.append({"folder": str(folder.id), "reason": "folderGone"})
                    continue
                if target.id not in fresh:
                    conflicts.append({"folder": str(folder.id), "reason": "targetGone"})
                    continue
                now = (
                    str(current.parent_folder_id) if current.parent_folder_id else None
                )
                if now != expected:
                    conflicts.append(
                        {
                            "folder": str(folder.id),
                            "reason": "movedElsewhere",
                            "name": current.name,
                            "current_parent": now,
                        }
                    )
            for folder in planned_deletes:
                if folder.id not in fresh:
                    conflicts.append({"folder": str(folder.id), "reason": "folderGone"})
            if conflicts:
                raise ReorganisationConflict(conflicts)

            planned = [(fresh[f.id], fresh[t.id], e) for f, t, e in planned]
            planned_deletes = [fresh[f.id] for f in planned_deletes]

            # Park every mover at the root first: a valid final arrangement can pass
            # through an intermediate cycle (swapping two subtrees). Bare save, since
            # going via the serializer would demand add permission on the root.
            root = Folder.get_root_folder()
            for folder, _, _ in planned:
                folder.parent_folder = root
                folder.save()

            for folder, target, _ in planned:
                serializer = self.get_serializer_class(action="partial_update")(
                    folder,
                    data={"parent_folder": str(target.id)},
                    partial=True,
                    context=self.get_serializer_context(),
                )
                serializer.is_valid(raise_exception=True)
                serializer.save()

            # Last, so a folder emptied by the moves above qualifies. The model scan
            # is resolved once for the whole batch, not per folder.
            blocked = []
            content_models = self._folder_content_models() if planned_deletes else []
            for folder in planned_deletes:
                reason = self._folder_emptiness_blocker(folder, content_models)
                if reason:
                    blocked.append(
                        {
                            "folder": str(folder.id),
                            "name": folder.name,
                            "reason": reason,
                        }
                    )
            if blocked:
                raise ReorganisationConflict(blocked)  # atomic: rolls the moves back

            for folder in planned_deletes:
                self.perform_destroy(folder)

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(detail=False, methods=["get"])
    def org_tree(self, request):
        """
        Return the tree of domains and perimeters.

        Optional query param `write_perm` (e.g. write_perm=add_asset).When provided, each node in the response carries a ``writable`` boolean
        that is ``True`` only for folders where the requesting user holds that permission.
        """
        include_perimeters = request.query_params.get(
            "include_perimeters", "True"
        ).lower() in ["true", "1", "yes"]
        include_enclaves = request.query_params.get(
            "include_enclaves", "False"
        ).lower() in ["true", "1", "yes"]

        # A set: the tree builders test membership once per folder, and `in` on a
        # QuerySet scans its cached list, which is quadratic in the folder count.
        viewable_objects = set(
            RoleAssignment.get_viewable_object_ids(request.user, Folder)
        )

        children_by_parent, parent_of, perimeters_by_folder = build_folder_indexes(
            include_perimeters=include_perimeters
        )

        # Opt-in: one grouped query per curated content model.
        with_counts = request.query_params.get("with_counts", "").lower() in [
            "true",
            "1",
            "yes",
        ]
        content_counts = folder_direct_content_counts() if with_counts else None

        # Ancestors, so viewable folders aren't orphaned. In memory: against the DB
        # this cost one query per folder per level.
        needed_folders = set(viewable_objects)
        for folder_id in viewable_objects:
            current = parent_of.get(folder_id)
            while current is not None and current not in needed_folders:
                needed_folders.add(current)
                current = parent_of.get(current)

        # Optional per-node writable annotation
        write_perm_codename = request.query_params.get("write_perm")
        writable_ids = None
        if write_perm_codename:
            perm = Permission.objects.filter(codename=write_perm_codename).first()
            if perm is not None:
                # In bulk: the per-folder is_access_allowed loop dominated the endpoint.
                writable_ids = set(
                    RoleAssignment.get_allowed_folder_ids(request.user, perm)
                )
            else:
                writable_ids = set()

        root_folder = Folder.get_root_folder()

        folders_list = []
        for folder in children_by_parent.get(root_folder.id, ()):
            if folder["content_type"] == "GL" or folder["id"] not in needed_folders:
                continue
            # Skip enclaves at top level if not included
            if (
                not include_enclaves
                and folder["content_type"] == Folder.ContentType.ENCLAVE
            ):
                continue
            entry = {
                "name": folder["name"],
                "uuid": folder["id"],
                "viewable": folder["id"] in viewable_objects,
                "writable": writable_ids is None or folder["id"] in writable_ids,
                "content_type": folder["content_type"],
            }
            if content_counts is not None and entry["viewable"]:
                entry["content_count"] = content_counts.get(folder["id"], 0)
            # Add enclave-specific styling
            if folder["content_type"] == Folder.ContentType.ENCLAVE:
                entry.update(
                    {
                        "symbol": "triangle",
                        "symbolSize": 12,
                        "itemStyle": {"color": "#6366f1"},
                    }
                )
            folder_content = get_folder_content(
                folder["id"],
                include_perimeters=include_perimeters,
                include_enclaves=include_enclaves,
                viewable_objects=viewable_objects,
                needed_folders=needed_folders,
                children_by_parent=children_by_parent,
                perimeters_by_folder=perimeters_by_folder,
                writable_ids=writable_ids,
                content_counts=content_counts,
            )
            if len(folder_content) > 0:
                entry.update({"children": folder_content})
            folders_list.append(entry)
        root_entry = {
            "name": root_folder.name,
            "uuid": str(root_folder.id),
            "content_type": root_folder.content_type,
            "writable": writable_ids is None or root_folder.id in writable_ids,
            "children": folders_list,
        }
        if content_counts is not None and root_folder.id in viewable_objects:
            root_entry["content_count"] = content_counts.get(root_folder.id, 0)
        return Response(root_entry)

    @action(detail=False, methods=["get"])
    def ids(self, request):
        my_map = dict()

        viewable_items = RoleAssignment.get_viewable_object_ids(request.user, Folder)
        for item in Folder.objects.filter(id__in=viewable_items):
            my_map[item.name] = item.id
        return Response(my_map)

    def _get_quality_checks_for_folders(self, folders, user):
        """
        Helper method to aggregate quality checks for a queryset of folders.
        Enforces RBAC for both folders and assessments.

        Objects are reduced to the reference the X-rays page links on: the full
        read serializers cost about twenty queries each for two fields.
        """
        # Get viewable assessment IDs for proper RBAC
        viewable_ca_ids = RoleAssignment.get_viewable_object_ids(
            user, ComplianceAssessment
        )
        viewable_ra_ids = RoleAssignment.get_viewable_object_ids(user, RiskAssessment)

        domain_checks = domain_quality_checks(folders, user)
        keep = linked_findings_filter(user)
        res = {
            str(f.id): {
                "folder": {"id": f.id, "name": f.name},
                "compliance_assessments": {"objects": {}},
                "risk_assessments": {"objects": {}},
                **domain_checks[str(f.id)],
            }
            for f in folders
        }
        for ca in ComplianceAssessment.objects.filter(
            folder__in=folders, id__in=viewable_ca_ids
        ).exclude(folder_id__in=get_respondent_scoped_folder_ids(user)):
            res[str(ca.folder_id)]["compliance_assessments"]["objects"][str(ca.id)] = {
                "object": {"id": ca.id, "name": ca.name},
                "quality_check": keep(ca.quality_check()),
            }
        for ra in RiskAssessment.objects.filter(
            folder__in=folders, id__in=viewable_ra_ids
        ):
            res[str(ra.folder_id)]["risk_assessments"]["objects"][str(ra.id)] = {
                "object": {"id": ra.id, "name": ra.name},
                "quality_check": keep(ra.quality_check()),
            }
        return res

    @staticmethod
    def _has_findings(folder_entry) -> bool:
        return any(
            folder_entry[block]["count"] for block in DOMAIN_QUALITY_BLOCKS
        ) or any(
            assessment["quality_check"]["count"]
            for group in ("compliance_assessments", "risk_assessments")
            for assessment in folder_entry[group]["objects"].values()
        )

    @action(detail=False, methods=["get"])
    def quality_check(self, request):
        """
        Returns the quality check of assessments grouped by folder.

        Folders without a single finding are left out: they render as empty
        cards and, on large instances, make up most of the response.
        """
        viewable_objects = RoleAssignment.get_viewable_object_ids(request.user, Folder)
        folders = Folder.objects.filter(id__in=viewable_objects).exclude(
            content_type=Folder.ContentType.ROOT
        )
        results = self._get_quality_checks_for_folders(folders, request.user)
        return Response(
            {
                "results": {
                    folder_id: entry
                    for folder_id, entry in results.items()
                    if self._has_findings(entry)
                }
            }
        )

    @action(detail=True, methods=["get"], url_path="quality_check")
    def quality_check_detail(self, request, pk):
        """
        Returns the quality check of assessments for a specific folder.
        """
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Folder, UUID(pk)
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        folder = self.get_object()
        result = self._get_quality_checks_for_folders(
            Folder.objects.filter(pk=folder.pk), request.user
        )
        return Response(result.get(str(folder.id), {}))

    @action(detail=False, methods=["get"])
    def my_assignments(self, request):
        include_teams = (
            request.query_params.get("include_teams", "false").lower() == "true"
        )

        if include_teams:
            actors = Actor.get_all_for_user(request.user)
        else:
            actors = [request.user.actor]

        def viewable(model):
            # Being assigned to an object does not give the right to read it.
            return model.objects.filter(
                id__in=RoleAssignment.get_viewable_object_ids(request.user, model)
            )

        risk_assessments = (
            viewable(RiskAssessment)
            .filter(Q(authors__in=actors) | Q(reviewers__in=actors))
            .distinct()
        )

        audits = (
            viewable(ComplianceAssessment)
            .filter(Q(authors__in=actors) | Q(reviewers__in=actors))
            .order_by(F("eta").asc(nulls_last=True))
            .distinct()
        )

        sum = 0
        avg_progress = 0
        audits_count = audits.count()
        if audits_count > 0:
            for audit in audits:
                sum += audit.progress
            avg_progress = int(sum / audits.count())

        controls = (
            viewable(AppliedControl)
            .filter(owner__in=actors)
            .order_by(F("eta").asc(nulls_last=True))
            .distinct()
        )
        non_active_controls = controls.exclude(status="active")
        risk_scenarios = viewable(RiskScenario).filter(owner__in=actors).distinct()
        controls_progress = 0
        evidences_progress = 0
        tot_ac = controls.count()
        if tot_ac > 0:
            alive_ac = controls.filter(status="active").count()
            controls_progress = int((alive_ac / tot_ac) * 100)

            with_evidences = 0
            for ctl in controls:
                with_evidences += 1 if ctl.has_evidences() else 0

            evidences_progress = int((with_evidences / tot_ac) * 100)

        def masked(serializer_class, objects):
            return self._mask_related_objects(
                serializer_class(objects, many=True, context={"request": request}),
                model=serializer_class.Meta.model,
            )

        # Return the actor IDs used for filtering so frontend can use them consistently
        actor_ids = [str(actor.id) for actor in actors]

        return Response(
            {
                "risk_assessments": masked(
                    RiskAssessmentReadSerializer, risk_assessments[:10]
                ),
                "audits": masked(ComplianceAssessmentReadSerializer, audits[:6]),
                "controls": masked(
                    AppliedControlReadSerializer, non_active_controls[:10]
                ),
                "risk_scenarios": masked(
                    RiskScenarioReadSerializer, risk_scenarios[:10]
                ),
                "metrics": {
                    "progress": {
                        "audits": avg_progress,
                        "controls": controls_progress,
                        "evidences": evidences_progress,
                    }
                },
                "actor_ids": actor_ids,
            }
        )

    @action(detail=True, methods=["get"])
    def export(self, request, pk):
        """Export the domain as a zip file containing a JSON dump of all objects and their relationships"""
        from serdes import domain_io

        return domain_io.export_domain(self.get_object(), request.user)

    @action(
        detail=False,
        methods=["post"],
        url_path="import",
        parser_classes=(FileUploadParser,),
    )
    def import_domain(self, request):
        """Handle file upload and initiate import process."""
        from serdes import domain_io

        load_missing_libraries = (
            request.query_params.get("load_missing_libraries", "false").lower()
            == "true"
        )
        create_missing_asset_classes = (
            request.query_params.get("create_missing_asset_classes", "false").lower()
            == "true"
        )
        try:
            if not RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="add_folder"),
                folder=Folder.get_root_folder(),
            ):
                raise PermissionDenied()
            domain_name = request.headers.get(
                "X-CISOAssistantDomainName", str(uuid.uuid4())
            )
            parsed_data = domain_io.process_uploaded_file(request.data["file"])
            result = domain_io.import_objects(
                parsed_data,
                domain_name,
                load_missing_libraries,
                user=request.user,
                create_missing_asset_classes=create_missing_asset_classes,
            )
            return Response(result, status=status.HTTP_200_OK)

        except PermissionDenied:
            logger.error(
                "User does not have permission to import domain",
                user=request.user,
                exc_info=True,
            )
            return Response(
                {"error": "userDoesNotHavePermissionToImportDomain"},
                status=status.HTTP_403_FORBIDDEN,
            )

        except KeyError:
            logger.error("No file provided in the request", exc_info=True)
            return Response(
                {"errors": ["No file provided"]}, status=status.HTTP_400_BAD_REQUEST
            )

        except json.JSONDecodeError:
            logger.error("Invalid JSON format in uploaded file", exc_info=True)
            return Response(
                {"errors": ["Invalid JSON format"]}, status=status.HTTP_400_BAD_REQUEST
            )

    @action(
        detail=False,
        methods=["post"],
        url_path="import-dummy",
    )
    def import_dummy_domain(self, request):
        """Load the demo dataset (``core.demo``) into its own domain."""
        from core import demo

        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_folder"),
            folder=Folder.get_root_folder(),
        ):
            return Response(
                {"error": "userDoesNotHavePermissionToImportDomain"},
                status=status.HTTP_403_FORBIDDEN,
            )
        existing = Folder.objects.filter(
            **demo.demo_domain_filter(demo.DEFAULT_DOMAIN)
        ).first()
        if existing is not None:
            # A same-named domain without a manifest is someone's own: never
            # seed into it.
            loaded = DemoManifest.objects.filter(domain=existing).exists()
            return Response(
                {"error": "demoDataAlreadyLoaded" if loaded else "demoDomainNameTaken"},
                status=status.HTTP_409_CONFLICT,
            )
        # Flags are instance-wide: only switch them on for settings managers.
        enable_flags = RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_globalsettings"),
            folder=Folder.get_root_folder(),
        )
        try:
            ctx = demo.seed(
                enable_flags=enable_flags, out=logger.debug, err=logger.warning
            )
        except Exception as e:
            logger.error("Error loading demo data", error=e, exc_info=True)
            return Response(
                {"error": "failedToImportDummyDomain"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        logger.info("Demo data loaded", domain=ctx.domain.name)
        return Response({"id": str(ctx.domain.pk)}, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"])
    def get_accessible_objects(self, request):
        """
        Return the list of folders, perimeters, frameworks and risk matrices
        the current user can access, based on their role assignments.
        """
        viewable_folders_ids = RoleAssignment.get_viewable_object_ids(
            request.user, Folder
        )
        viewable_perimeters_ids = RoleAssignment.get_viewable_object_ids(
            request.user, Perimeter
        )
        viewable_frameworks_ids = RoleAssignment.get_viewable_object_ids(
            request.user, Framework
        )
        viewable_risk_matrices_ids = RoleAssignment.get_viewable_object_ids(
            request.user, RiskMatrix
        )
        res = {
            "folders": [
                {"name": str(f), "id": f.id}
                for f in Folder.objects.filter(id__in=viewable_folders_ids).order_by(
                    Lower("name")
                )
            ],
            "perimeters": [
                {"name": str(p), "id": p.id}
                for p in Perimeter.objects.filter(
                    id__in=viewable_perimeters_ids
                ).order_by(Lower("name"))
            ],
            "frameworks": [
                {"name": f.name, "id": f.id}
                for f in Framework.objects.filter(
                    id__in=viewable_frameworks_ids
                ).order_by(Lower("name"))
            ],
            "risk_matrices": [
                {"name": rm.name, "id": rm.id}
                for rm in RiskMatrix.objects.filter(
                    id__in=viewable_risk_matrices_ids
                ).order_by(Lower("name"))
            ],
        }
        return Response(res)


class RoleViewSet(BaseModelViewSet):
    """
    Read-only roles endpoint: serves the folder default-role display and pickers.

    Role management (create/update/delete, with per-folder group provisioning)
    is not exposed here; a module may register its own RoleViewSet on the same
    route, which takes precedence over this one.
    """

    model = Role
    ordering_fields = ["name"]
    http_method_names = ["get", "head", "options"]
    filter_backends = [
        DjangoFilterBackend,
        RoleFilter,
    ]

    def get_queryset(self):
        # Hide only dedicated per-SA roles; a shared builtin role stays visible.
        return (
            super()
            .get_queryset()
            .exclude(service_accounts__isnull=False, builtin=False)
        )


class UserPreferencesView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request) -> Response:
        prefs = request.user.get_preferences()
        return Response(prefs, status=status.HTTP_200_OK)

    def patch(self, request) -> Response:
        # `preferences` is one JSON column, so concurrent patches would each save a
        # snapshot taken before the other's write. ATOMIC_REQUESTS is off, so the
        # transaction is explicit.
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            return self._patch_preferences(request, user)

    def _patch_preferences(self, request, user) -> Response:
        prefs = user.get_preferences()

        if "lang" in request.data:
            new_language = request.data.get("lang")
            if new_language not in (lang[0] for lang in settings.LANGUAGES):
                logger.error(
                    f"Error in UserPreferencesView: new_language={new_language} available languages={[lang[0] for lang in settings.LANGUAGES]}"
                )
                return Response(
                    {"error": "This language doesn't exist."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            prefs["lang"] = new_language

        if "date_format" in request.data:
            new_date_format = request.data.get("date_format")
            if (
                not isinstance(new_date_format, str)
                or new_date_format not in request.user.DATE_FORMATS
            ):
                logger.error(
                    f"Error in UserPreferencesView: date_format={new_date_format} available formats={request.user.DATE_FORMATS}"
                )
                return Response(
                    {"error": "This date format doesn't exist."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            prefs["date_format"] = new_date_format

        if "ui" in request.data:
            new_ui = request.data.get("ui")
            if not isinstance(new_ui, dict):
                return Response(
                    {"error": "UI preferences must be an object."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            ui_prefs = prefs.get("ui") if isinstance(prefs.get("ui"), dict) else {}
            if "theme" in new_ui:
                new_theme = new_ui.get("theme")
                if new_theme not in ("light", "dark", "system"):
                    logger.error(
                        f"Error in UserPreferencesView: theme={new_theme} available themes=['light', 'dark', 'system']"
                    )
                    return Response(
                        {"error": "This theme doesn't exist."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                ui_prefs["theme"] = new_theme
            if "landing" in new_ui:
                new_landing = new_ui.get("landing")
                if new_landing not in ("", "analytics", "respondent", "portal"):
                    return Response(
                        {"error": "This landing doesn't exist."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                ui_prefs["landing"] = new_landing
            if "onboarding_dismissed" in new_ui:
                new_dismissed = new_ui.get("onboarding_dismissed")
                if not isinstance(new_dismissed, bool):
                    return Response(
                        {"error": "onboarding_dismissed must be a boolean."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                ui_prefs["onboarding_dismissed"] = new_dismissed
            prefs["ui"] = ui_prefs

        if "feature_flags" in request.data:
            new_flags = request.data.get("feature_flags")
            if not isinstance(new_flags, dict):
                return Response(
                    {"error": "Feature flag preferences must be an object."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            hideable = get_user_hideable_feature_flags()
            unknown = sorted(set(new_flags) - hideable)
            if unknown:
                logger.error(
                    "Error in UserPreferencesView: flags are not user-hideable",
                    flags=unknown,
                )
                return Response(
                    {"error": "These feature flags cannot be set per user."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if any(not isinstance(value, bool) for value in new_flags.values()):
                return Response(
                    {"error": "Feature flag preferences must be booleans."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # Sparse and false-only: a flag set back to true is dropped, so it
            # follows the instance again and can never widen it.
            hidden = prefs.get(USER_FEATURE_FLAGS_PREFERENCE_KEY)
            hidden = dict(hidden) if isinstance(hidden, dict) else {}
            for name, visible in new_flags.items():
                if visible:
                    hidden.pop(name, None)
                else:
                    hidden[name] = False
            prefs[USER_FEATURE_FLAGS_PREFERENCE_KEY] = hidden

        user.preferences = prefs
        user.save(update_fields=["preferences"])
        # The request's own instance would otherwise keep the pre-patch snapshot.
        request.user.preferences = prefs
        return Response({}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_counters_view(request):
    """
    API endpoint that returns the counters
    """
    folder_id = request.query_params.get("folder", None)
    return Response({"results": get_counters(request.user, folder_id)})


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_metrics_view(request):
    """
    API endpoint that returns the counters
    """
    folder_id = request.query_params.get("folder", None)
    return Response({"results": get_metrics(request.user, folder_id)})


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_audits_metrics_view(request):
    """
    API endpoint that returns the expensive audit metrics (progress avg + audits stats).
    Split from get_metrics to allow independent streaming.
    """
    folder_id = request.query_params.get("folder", None)
    return Response({"results": get_audits_metrics(request.user, folder_id)})


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_combined_assessments_status_view(request):
    """
    API endpoint that returns combined assessment counts per status
    for RiskAssessment, ComplianceAssessment, and FindingsAssessment
    """
    folder_id = request.query_params.get("folder", None)
    return Response(
        {"results": combined_assessments_per_status(request.user, folder_id)}
    )


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_governance_calendar_data_view(request):
    """
    API endpoint that returns governance activity calendar data
    Aggregates TaskNode due dates, AppliedControl ETAs, and RiskAcceptance expiry dates
    """
    year = request.query_params.get("year", None)
    if year:
        year = int(year)
    folder_id = request.query_params.get("folder", None)
    return Response(
        {"results": get_governance_calendar_data(request.user, year, folder_id)}
    )


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_analytics_export_xlsx(request):
    """
    Export all analytics dashboard data as a multi-sheet XLSX file.
    Sheets: Summary, Risk Levels, Compliance, Controls, Incidents.
    """
    user = request.user

    def excel_dt(value):
        # openpyxl rejects tz-aware datetimes; DB values are UTC, drop tzinfo.
        if isinstance(value, datetime) and value.tzinfo is not None:
            return value.replace(tzinfo=None)
        return value

    # Choice → English label maps. translation.override pins the locale so
    # the export is portable across users regardless of their UI language.
    with translation.override("en"):
        control_status_map = {k: str(v) for k, v in AppliedControl.Status.choices}
        control_priority_map = {k: str(v) for k, v in AppliedControl.PRIORITY}
        assessment_status_map = {
            k: str(v) for k, v in ComplianceAssessment.Status.choices
        }
        incident_status_map = {k: str(v) for k, v in Incident.Status.choices}
        incident_severity_map = {k: str(v) for k, v in Incident.Severity.choices}
        incident_detection_map = {k: str(v) for k, v in Incident.Detection.choices}

    def label(mapping, value):
        if value is None or value == "":
            return ""
        return mapping.get(value, value)

    wb = Workbook()
    wb.remove(wb.active)

    header_font = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center")

    def style_header_row(ws):
        for cell in ws[1]:
            cell.font = header_font
            cell.alignment = center

    def auto_width(ws):
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(
                max_len + 4, 60
            )

    # --- Sheet 1: Summary KPIs ---
    metrics = get_metrics(user, folder_id=None)
    ws1 = wb.create_sheet(title="Summary")
    ws1.append(["Category", "Metric", "Value"])
    style_header_row(ws1)
    for category, values in metrics.items():
        if category == "trends":
            continue
        if isinstance(values, dict):
            for key, val in values.items():
                ws1.append([category, key, val])
        elif isinstance(values, list):
            for item in values:
                # csf_functions ships display labels ("Govern", "(undefined)");
                # normalize back to raw choice keys so the frontend can translate.
                name = item.get("name", "").strip("()").lower()
                ws1.append([category, name, item.get("value", "")])
    auto_width(ws1)

    # --- Sheet 2: Risk Levels ---
    risk_levels = risks_count_per_level(user)
    ws2 = wb.create_sheet(title="Risk Levels")
    ws2.append(["Type", "Level", "Count"])
    style_header_row(ws2)
    for entry in risk_levels.get("current", []):
        ws2.append(
            [
                "Current",
                escape_excel_formula(entry.get("name", "")),
                entry.get("value", 0),
            ]
        )
    for entry in risk_levels.get("residual", []):
        ws2.append(
            [
                "Residual",
                escape_excel_formula(entry.get("name", "")),
                entry.get("value", 0),
            ]
        )
    auto_width(ws2)

    # --- Sheet 3: Compliance by Framework ---
    compliance = get_compliance_analytics(user)
    ws3 = wb.create_sheet(title="Compliance")
    ws3.append(
        ["Framework", "Domain", "Assessment", "Perimeter", "Progress (%)", "Status"]
    )
    style_header_row(ws3)
    if isinstance(compliance, dict):
        for framework_name, fw_data in compliance.items():
            for domain in fw_data.get("domains", []):
                for assessment in domain.get("assessments", []):
                    ws3.append(
                        [
                            escape_excel_formula(framework_name),
                            escape_excel_formula(domain.get("domain", "")),
                            escape_excel_formula(assessment.get("assessment_name", "")),
                            escape_excel_formula(assessment.get("perimeter", "")),
                            assessment.get("progress", 0),
                            label(assessment_status_map, assessment.get("status")),
                        ]
                    )
    auto_width(ws3)

    # --- Sheet 4: Applied Controls ---
    viewable_controls = RoleAssignment.get_viewable_object_ids(user, AppliedControl)
    controls_qs = AppliedControl.objects.filter(id__in=viewable_controls).values(
        "name", "status", "priority", "eta", "folder__name"
    )
    ws4 = wb.create_sheet(title="Controls")
    ws4.append(["Name", "Status", "Priority", "ETA", "Domain"])
    style_header_row(ws4)
    for ctrl in controls_qs:
        ws4.append(
            [
                escape_excel_formula(ctrl.get("name", "")),
                label(control_status_map, ctrl.get("status")),
                label(control_priority_map, ctrl.get("priority")),
                excel_dt(ctrl.get("eta")),
                escape_excel_formula(ctrl.get("folder__name", "")),
            ]
        )
    auto_width(ws4)

    # --- Sheet 5: Incidents ---
    viewable_incidents = RoleAssignment.get_viewable_object_ids(user, Incident)
    incidents_qs = Incident.objects.filter(id__in=viewable_incidents)
    ws5 = wb.create_sheet(title="Incidents")
    ws5.append(
        [
            "Name",
            "Status",
            "Severity",
            "Detection",
            "Reported At",
            "Resolved At",
            "Domain",
        ]
    )
    style_header_row(ws5)
    for inc in incidents_qs.values(
        "name",
        "status",
        "severity",
        "detection",
        "reported_at",
        "resolved_at",
        "folder__name",
    ):
        ws5.append(
            [
                escape_excel_formula(inc.get("name", "")),
                label(incident_status_map, inc.get("status")),
                label(incident_severity_map, inc.get("severity")),
                label(incident_detection_map, inc.get("detection")),
                excel_dt(inc.get("reported_at")),
                excel_dt(inc.get("resolved_at")),
                escape_excel_formula(inc.get("folder__name", "")),
            ]
        )
    auto_width(ws5)

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    # Content-Disposition is set by the SvelteKit proxy.
    return HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# TODO: Add all the proper docstrings for the following list of functions


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_agg_data(request):
    viewable_risk_assessments = RoleAssignment.get_viewable_object_ids(
        request.user, RiskAssessment
    )
    data = risk_status(
        request.user, RiskAssessment.objects.filter(id__in=viewable_risk_assessments)
    )

    return Response({"results": data})


def serialize_nested(data: Any, *, read) -> dict:
    """`data` as plain values; `read` gives the masked data of the serializers of
    the risk assessments and risk scenarios in it."""
    if isinstance(data, (list, tuple)):
        return [serialize_nested(i, read=read) for i in data]
    elif isinstance(data, dict):
        return {key: serialize_nested(value, read=read) for key, value in data.items()}
    elif isinstance(data, set):
        return {serialize_nested(i, read=read) for i in data}
    elif isinstance(data, ReturnDict):
        return dict(data)
    elif isinstance(data, models.query.QuerySet):
        return serialize_nested(list(data), read=read)
    elif isinstance(data, RiskAssessment):
        return read(RiskAssessmentReadSerializer(data))
    elif isinstance(data, RiskScenario):
        return read(RiskScenarioReadSerializer(data))
    elif isinstance(data, uuid.UUID):
        return str(data)
    elif isinstance(data, Promise):
        str_attr = {attr for attr in dir(str) if not attr.startswith("_")}
        proxy_attr = {attr for attr in dir(data) if not attr.startswith("_")}
        if len(str_attr - proxy_attr) == 0:
            return str(data)
    return data


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_composer_data(request):
    risk_assessments = request.GET.get("risk_assessment")
    if risk_assessments is None:
        return Response(
            {"error": "This endpoint requires the 'risk_assessment' query parameter"},
            status=400,
        )

    risk_assessments = risk_assessments.split(",")
    if not all(
        re.fullmatch(
            # UUID REGEX
            r"([0-9a-f]{8}\-[0-9a-f]{4}\-[0-9a-f]{4}\-[0-9a-f]{4}\-[0-9a-f]{12})",
            risk_assessment,
        )
        for risk_assessment in risk_assessments
    ):
        return Response({"error": "Invalid UUID list"}, status=400)

    viewable_ids = RoleAssignment.get_viewable_object_ids(request.user, RiskAssessment)

    viewable_ids = {str(id) for id in viewable_ids}
    if not all(risk_assessment in viewable_ids for risk_assessment in risk_assessments):
        return Response({"error": "Permission denied"}, status=403)

    # The masking of `BaseModelViewSet`, which this view is not.
    read = BaseModelViewSet(request=request)._masked_reader(
        RiskAssessmentReadSerializer, RiskScenarioReadSerializer
    )
    keep = linked_findings_filter(request.user)
    data = compile_risk_assessment_for_composer(request.user, risk_assessments)
    for _data in data["risk_assessment_objects"]:
        quality_check = serialize_nested(
            keep(_data["risk_assessment"].quality_check()), read=read
        )
        _data["risk_assessment"] = read(
            RiskAssessmentReadSerializer(_data["risk_assessment"])
        )
        _data["risk_assessment"]["quality_check"] = quality_check

    data = serialize_nested(data, read=read)
    return Response({"result": data})


# Compliance Assessment


class FrameworkFilter(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    # Library-less customs (retired standalone editor): adoption candidates
    # for the library builder.
    library__isnull = df.BooleanFilter(field_name="library", lookup_expr="isnull")

    baseline = df.ModelChoiceFilter(
        queryset=ComplianceAssessment.objects.all(),
        method="filter_framework",
        label="Baseline",
    )

    in_domain_tree = df.BooleanFilter(
        method="filter_in_domain_tree",
        label="Has audits the domain tree can show",
    )

    def filter_in_domain_tree(self, queryset, name, value):
        from core.domain_tree import tree_audits

        used = tree_audits(self.request.user).values("framework_id")
        return queryset.filter(id__in=used) if value else queryset.exclude(id__in=used)

    def filter_framework(self, queryset, name, value):
        if not value:
            return queryset
        source_framework = value.framework
        target_framework_ids = list(
            RequirementMappingSet.objects.filter(
                source_framework=source_framework
            ).values_list("target_framework__id", flat=True)
        )
        target_framework_ids.append(source_framework.id)
        return queryset.filter(id__in=target_framework_ids)

    class Meta:
        model = Framework
        fields = ["provider"]


class ReorganisationConflict(Exception):
    """The tree moved under a reorganisation, or a staged delete is no longer empty."""

    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__("Folders staged for deletion are not empty")


class DraftValidationError(Exception):
    """Raised when a framework draft fails controlled validation checks."""

    def __init__(self, message: str):
        self.user_message = message
        super().__init__(message)


def _draft_record_label(record) -> str:
    """Human-readable label for a draft node/question/choice, used in
    DraftValidationError messages so users can locate the offending item."""
    for key in ("ref_id", "name", "text", "value"):
        v = record.get(key)
        if isinstance(v, str) and v.strip():
            return v[:50]
    return record.get("urn") or "unknown"


class FrameworkViewSet(BaseModelViewSet):
    """
    API endpoint that allows frameworks to be viewed or edited.
    """

    model = Framework
    filterset_class = FrameworkFilter
    search_fields = ["name", "description"]

    def _options_only(self) -> bool:
        request = getattr(self, "request", None)
        return (
            self.action == "list"
            and request is not None
            and request.query_params.get("options") == "true"
        )

    def get_serializer_class(self, **kwargs):
        if self._options_only():
            from core.serializers import FrameworkOptionsSerializer

            return FrameworkOptionsSerializer
        return super().get_serializer_class(**kwargs)

    def get_queryset(self):
        qs = super().get_queryset().select_related("folder", "library")

        if self._options_only():
            return qs

        # Annotate if the framework is dynamic (any question choice uses implementation groups)
        qs = qs.annotate(
            is_dynamic=Exists(
                QuestionChoice.objects.filter(
                    question__requirement_node__framework=OuterRef("pk"),
                    select_implementation_groups__isnull=False,
                ).exclude(select_implementation_groups=[])
            ),
            has_compliance_assessments_flag=Exists(
                ComplianceAssessment.objects.filter(framework=OuterRef("pk"))
            ),
            has_required_evidence=Exists(
                RequirementNode.objects.filter(
                    framework=OuterRef("pk"),
                    assessable=True,
                    evidence_required=True,
                )
            ),
            scale_bound_flag=ExpressionWrapper(
                Framework.scale_bound_q(OuterRef("pk")),
                output_field=models.BooleanField(),
            ),
        )

        return qs

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @method_decorator(vary_on_cookie)
    @action(detail=False, methods=["get"])
    def names(self, request):
        uuid_list = request.query_params.getlist("id[]", [])
        queryset = Framework.objects.filter(id__in=uuid_list)

        return Response(
            {
                str(framework.id): framework.get_name_translated()
                for framework in queryset
            }
        )

    @action(detail=True, methods=["get"])
    def tree(self, request, pk):
        _framework = Framework.objects.get(id=pk)
        return Response(
            get_sorted_requirement_nodes(
                RequirementNode.objects.filter(framework=_framework)
                .prefetch_related("questions", "questions__choices")
                .all(),
                None,
                _framework.max_score,
                _framework.min_score,
            )
        )

    @action(detail=True, methods=["get"], url_path="domain_tree")
    def domain_tree(self, request, pk):
        """This framework's audits summed up per domain, for the domain tree view.

        Query params:
          - campaign (uuid): narrow to one campaign's audits.
        """
        from core.domain_tree import build_domain_tree

        framework = self.get_object()  # checks read permission
        campaign_id = request.query_params.get("campaign") or None
        if campaign_id:
            try:
                UUID(campaign_id)
            except ValueError:
                return Response(
                    {"error": "invalid campaign"}, status=status.HTTP_400_BAD_REQUEST
                )
        return Response(build_domain_tree(request.user, framework, campaign_id))

    @action(detail=True, methods=["get"])
    def report(self, request, pk):
        """Cross-assessment report for one framework.

        Returns a flat list of RequirementAssessment rows across every
        ComplianceAssessment using this framework that the user can read,
        plus framework scoring metadata. Redacted fields (per CA's
        field_visibility for the viewer's role) come back as null so the
        row still contributes to domain/section counts.

        Every CA but deprecated ones participates by default; deprecated CAs
        are superseded by a newer audit on the same folder and would otherwise
        double-count requirements. Planned CAs count but carry no verdicts.

        Query params:
          - implementation_group (str): narrow to a single IG.
            Default honors each CA's selected_implementation_groups.
          - campaign (uuid): narrow to one campaign's audits. A campaign is
            already an explicit scope, so planned audits are kept — they are the
            normal state right after a launch and cannot double-count here.
          - statuses ("live"): count only live audits (LIVE_STATUSES below).
            Default counts every status but deprecated.
        """
        framework = self.get_object()  # checks read permission

        ig_filter = request.query_params.get("implementation_group") or None
        campaign_id = request.query_params.get("campaign") or None
        live_only = request.query_params.get("statuses") == "live"

        viewable_ca_ids = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )

        # Statuses considered "live" when `statuses=live`: planned and
        # deprecated CAs are then excluded from the rollups.
        LIVE_STATUSES = ("in_progress", "in_review", "done")
        if campaign_id:
            LIVE_STATUSES = LIVE_STATUSES + ("planned",)

        visible_cas_qs = (
            ComplianceAssessment.objects.filter(
                framework=framework,
                id__in=viewable_ca_ids,
            )
            .select_related("folder")
            .prefetch_related(
                "filtering_labels",
                "authors__user",
                "authors__team",
                "authors__entity",
            )
        )
        campaign_scope = None
        if campaign_id:
            visible_cas_qs = visible_cas_qs.filter(campaign_id=campaign_id)
            campaign = Campaign.objects.filter(
                id=campaign_id,
                id__in=RoleAssignment.get_viewable_object_ids(request.user, Campaign),
            ).first()
            if campaign:
                campaign_scope = {"id": str(campaign.id), "name": campaign.name}

        all_visible_cas = list(visible_cas_qs)

        # Full status breakdown across all visible CAs (before live-status filter)
        ca_status_counts: Dict[str, int] = {}
        for ca in all_visible_cas:
            key = ca.status or "unknown"
            ca_status_counts[key] = ca_status_counts.get(key, 0) + 1

        def is_counted(ca) -> bool:
            if live_only:
                return ca.status in LIVE_STATUSES
            return ca.status != "deprecated"

        cas = [ca for ca in all_visible_cas if is_counted(ca)]

        # Per-CA viewer role: respondent unless the user holds the full auditor
        # view (view_compliance_assessment_full) on the CA's folder. Computed once per CA.
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        ca_viewer_roles = {
            ca.id: (
                "respondent"
                if (respondent_folders and ca.folder_id in respondent_folders)
                else "auditor"
            )
            for ca in cas
        }

        # Domain-tree inheritance overlay. Computed per live CA (column) against
        # its ancestor audits when the org-wide strategy is enabled; gated so the
        # default (none) adds no query cost.
        from core.audit_inheritance import (
            build_overlay_map,
            get_strategy,
            make_overlay_redactor,
            redact_overlay,
        )

        # The overlay carries values from other audits; they follow the same
        # per-CA field visibility as the row's own fields. Hidden verdicts are
        # kept out of the chain before the winner is picked, and the remaining
        # hidden values are redacted from the result. Ancestors are viewable
        # live audits on this framework, so they are in all_visible_cas unless
        # a campaign filter narrowed it; the redactor fetches those lazily.
        hidden_for_ca = make_overlay_redactor(
            all_visible_cas, respondent_folders, viewable_ca_ids=viewable_ca_ids
        )

        aggregation_strategy = get_strategy()
        overlays_by_ca: Dict[Any, Dict[str, Any]] = {}
        if aggregation_strategy != "none":
            for ca in cas:
                overlays_by_ca[ca.id] = build_overlay_map(
                    ca,
                    viewable_ca_ids=viewable_ca_ids,
                    strategy=aggregation_strategy,
                    hidden_for_ca=hidden_for_ca,
                )["overlay"]

        ras = (
            RequirementAssessment.objects.filter(
                compliance_assessment__in=cas,
                requirement__assessable=True,
            )
            .select_related(
                "requirement",
                "compliance_assessment",
                "compliance_assessment__folder",
            )
            .annotate(
                applied_controls_count=Count("applied_controls", distinct=True),
            )
            .prefetch_related(
                "evidences",
                "applied_controls__evidences",
            )
        )

        # Cache folder paths so we don't walk ancestry twice for the same folder.
        folder_path_cache: Dict[Any, List[Any]] = {}

        def folder_chain_for(folder) -> List[Any]:
            if folder is None:
                return []
            if folder.id not in folder_path_cache:
                folder_path_cache[folder.id] = list(folder.get_folder_full_path())
            return folder_path_cache[folder.id]

        def folder_path_for(folder) -> List[str]:
            return [f.name for f in folder_chain_for(folder)]

        # Non-assessable nodes that act as sections (the immediate parents of
        # assessable requirements). The frontend uses this to render the
        # section-then-requirement hierarchy without a second roundtrip.
        sections = [
            {
                "urn": node.urn,
                "ref_id": node.ref_id,
                "name": node.name,
                "description": node.get_description_translated,
                "parent_urn": node.parent_urn,
            }
            for node in RequirementNode.objects.filter(
                framework=framework, assessable=False
            ).order_by(F("order_id").asc(nulls_last=True))
        ]
        section_urns = {section["urn"] for section in sections}

        # Each audit's scores, computed as on its own page (calculation method,
        # N/A anchoring, weights) over its in-scope requirements.
        from core.framework_report import (
            TOP_SECTION,
            audit_scores,
            inherited_requirement,
            requirement_scores,
            visible_layers,
        )

        def section_of(ra) -> str:
            """The report section of a requirement assessment, as the page groups them."""
            parent_urn = ra.requirement.parent_urn
            return parent_urn if parent_urn in section_urns else TOP_SECTION

        if any(
            ca.score_calculation_method
            == ComplianceAssessment.CalculationMethod.AVG_OF_AVG
            for ca in cas
        ):
            # Build the framework tree AVG_OF_AVG walks once, not once per audit.
            tree = ComplianceAssessment.framework_node_trees([framework.id]).get(
                framework.id
            )
            if tree is not None:
                for ca in cas:
                    ca.__dict__["framework_node_tree"] = tree
        audits_by_id = {ca.id: ca for ca in cas}
        visible_layers_by_ca = {
            ca.id: visible_layers(ca, ca_viewer_roles[ca.id]) for ca in cas
        }
        applicability_readable_by_ca = {
            ca.id: is_applicability_readable(ca, ca_viewer_roles[ca.id]) for ca in cas
        }
        in_scope_by_ca: Dict[Any, list] = defaultdict(list)
        # Requirement assessments as the combined view reads them, by CA then RA id.
        inherited_by_ca: Dict[Any, Dict[Any, Any]] = defaultdict(dict)

        rows: List[Dict[str, Any]] = []
        for ra in ras:
            ca = ra.compliance_assessment
            req = ra.requirement
            ig_list = req.implementation_groups or []
            selected = ca.selected_implementation_groups or []

            # honor each CA's selected IGs (empty selection means "all")
            if selected and not (set(ig_list) & set(selected)):
                continue
            # apply explicit IG filter on top
            if ig_filter and ig_filter not in ig_list:
                continue

            viewer_role = ca_viewer_roles[ca.id]

            def field(name, value):
                return value if is_field_visible_to(ca, name, viewer_role) else None

            folder_path = folder_path_for(ca.folder)

            # Distinct evidences reachable from this RA: directly attached
            # plus those attached through any of the linked applied controls.
            direct_evidence_ids = {e.id for e in ra.evidences.all()}
            indirect_evidence_ids: set = set()
            for ac in ra.applied_controls.all():
                for e in ac.evidences.all():
                    indirect_evidence_ids.add(e.id)
            total_evidence_ids = direct_evidence_ids | indirect_evidence_ids

            # Inheritance overlay for this (audit, requirement); None when
            # no ancestor audit covers it or the feature is off.
            overlay = redact_overlay(
                overlays_by_ca.get(ca.id, {}).get(str(req.id)),
                str(ca.id),
                hidden_for_ca,
            )
            audit = audits_by_id[ca.id]
            visible = visible_layers_by_ca[ca.id]
            in_scope_by_ca[ca.id].append(ra)
            inherited_ra = inherited_requirement(audit, ra, overlay)
            if inherited_ra is not None:
                inherited_by_ca[ca.id][ra.id] = inherited_ra

            rows.append(
                {
                    "requirement_assessment_id": str(ra.id),
                    "requirement_urn": req.urn,
                    "requirement_parent_urn": req.parent_urn,
                    "requirement_ref_id": req.ref_id,
                    "requirement_name": req.name,
                    "requirement_description": req.get_description_translated,
                    "assessable": req.assessable,
                    "implementation_groups": ig_list,
                    "result": field("result", ra.result),
                    "extended_result": field("extended_result", ra.extended_result),
                    "status": field("status", ra.status),
                    "score": field("score", ra.score),
                    "documentation_score": field(
                        "documentation_score", ra.documentation_score
                    ),
                    "is_scored": field("is_scored", ra.is_scored),
                    # Implementation, documentation and maturity scores as the
                    # audit counts this requirement (N/A at the target when it
                    # anchors N/A); combined_scores is the combined view's
                    # reading, None when the row inherits nothing.
                    "scores": requirement_scores(audit, ra, visible, inherited=False),
                    "combined_scores": requirement_scores(
                        audit, inherited_ra, visible, inherited=True
                    )
                    if inherited_ra is not None
                    else None,
                    # Part of what the scores mean, so readable with them where
                    # compliance is readable or hidden from everyone (score-only
                    # audits); elsewhere it would disclose a hidden verdict.
                    "not_applicable": ra.result
                    == RequirementAssessment.Result.NOT_APPLICABLE
                    if applicability_readable_by_ca[ca.id]
                    else None,
                    "compliance_assessment_id": str(ca.id),
                    "compliance_assessment_name": ca.name,
                    "folder_id": str(ca.folder_id) if ca.folder_id else None,
                    "folder_path": folder_path,
                    "folder_path_str": " / ".join(folder_path),
                    "applied_controls_count": ra.applied_controls_count,
                    "evidences_count": len(total_evidence_ids),
                    "direct_evidences_count": len(direct_evidence_ids),
                    "indirect_evidences_count": len(
                        indirect_evidence_ids - direct_evidence_ids
                    ),
                    "inheritance": overlay,
                }
            )

        def scores_of(ca) -> Dict[str, Any]:
            """A counted audit's scores (total and per section) and their
            combined-view reading, None when it inherits nothing."""
            visible = visible_layers_by_ca[ca.id]
            in_scope = in_scope_by_ca[ca.id]
            inherited = inherited_by_ca[ca.id]
            return {
                # What the scores are on: the page only averages audits that
                # share a scale, and never combines several audits' sums.
                "score_scale": {
                    "min": ca.min_score,
                    "max": ca.max_score,
                    "calculation_method": ca.score_calculation_method,
                },
                # Score-only audits hide compliance: the page then leaves out
                # the compliance distribution and percentage.
                "result_visible": is_field_visible_to(
                    ca, "result", ca_viewer_roles[ca.id]
                ),
                "documentation_score_visible": ca.show_documentation_score
                and "documentation_score" in visible,
                "scores": audit_scores(
                    ca,
                    in_scope,
                    section_of=section_of,
                    visible=visible,
                    inherited_ids=frozenset(),
                ),
                "combined_scores": audit_scores(
                    ca,
                    [inherited.get(ra.id, ra) for ra in in_scope],
                    section_of=section_of,
                    visible=visible,
                    inherited_ids=inherited.keys(),
                )
                if inherited
                else None,
            }

        from core.cel_service import applicable_rules, is_numeric_rule

        def outcomes_of(ca) -> List[Dict[str, Any]] | None:
            """The audit's outcome verdicts and numbers the viewer may read."""
            role = ca_viewer_roles[ca.id]
            score_visible = is_field_visible_to(ca, "score", role)
            score_only = not is_field_visible_to(ca, "result", "auditor")
            verdict_visible = is_field_visible_to(ca, "result", role) or (
                score_only and score_visible
            )
            fired = ca.computed_outcome or {}
            values = ca.computed_values or {}
            failed = set(ca.outcome_errors or [])
            out = []
            for rule in applicable_rules(framework, ca.selected_implementation_groups):
                if rule.get("kind") in ("staircase", "weakest_link"):
                    continue
                ref_id = rule.get("ref_id")
                visible = score_visible if is_numeric_rule(rule) else verdict_visible
                if not visible:
                    continue
                if ref_id in failed:
                    out.append({"ref_id": ref_id, "error": True})
                elif is_numeric_rule(rule):
                    if values.get(ref_id) is not None:
                        out.append({"ref_id": ref_id, "value": values[ref_id]})
                else:
                    out.append({"ref_id": ref_id, "met": ref_id in fired})
            return out or None

        viewable_label_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, FilteringLabel)
        )
        viewable_actor_ids = set(
            RoleAssignment.get_viewable_object_ids(request.user, Actor)
        )

        # Per-CA summary used by the frontend "detected assessments" drawer.
        # Includes every visible CA, counted or not, so users can see what
        # the live-status filter excluded. Only counted CAs carry scores.
        compliance_assessments = [
            {
                "id": str(ca.id),
                "name": ca.name,
                "status": ca.status,
                "folder_id": str(ca.folder_id) if ca.folder_id else None,
                "folder_path": folder_path_for(ca.folder),
                "folder_path_str": " / ".join(folder_path_for(ca.folder)),
                "folder_path_ids": [str(f.id) for f in folder_chain_for(ca.folder)],
                "eta": ca.eta,
                "due_date": ca.due_date,
                "labels": [
                    {"id": str(label.id), "name": label.label}
                    for label in ca.filtering_labels.all()
                    if label.id in viewable_label_ids
                ],
                "authors": [
                    {"id": str(actor.id), "name": str(actor)}
                    for actor in ca.authors.all()
                    if actor.id in viewable_actor_ids
                ],
                # A planned audit has not started: its verdicts would all read as not met.
                "outcomes": outcomes_of(ca)
                if ca.id in audits_by_id and ca.status != "planned"
                else None,
                "is_counted": is_counted(ca),
                **(
                    scores_of(audits_by_id[ca.id])
                    if ca.id in audits_by_id
                    else {
                        "score_scale": None,
                        "result_visible": False,
                        "documentation_score_visible": False,
                        "scores": None,
                        "combined_scores": None,
                    }
                ),
            }
            for ca in sorted(all_visible_cas, key=lambda c: (c.name or "").lower())
        ]

        return Response(
            {
                "framework": {
                    "id": str(framework.id),
                    "name": framework.get_name_translated or framework.name,
                    "min_score": framework.min_score,
                    "max_score": framework.max_score,
                    "scores_definition": framework.scores_definition,
                    "implementation_groups_definition": framework.get_implementation_groups_definition_translated(),
                    "outcomes_definition": [
                        {
                            key: rule.get(key)
                            for key in (
                                "ref_id",
                                "kind",
                                "annotation",
                                "label",
                                "implementation_groups",
                            )
                        }
                        | {
                            "translations": {
                                lang: {
                                    k: v
                                    for k, v in (t or {}).items()
                                    if k in ("annotation", "label")
                                }
                                for lang, t in (rule.get("translations") or {}).items()
                            }
                        }
                        for rule in framework.outcomes_definition or []
                        if rule.get("kind") not in ("staircase", "weakest_link")
                    ],
                    "sections": sections,
                },
                "rows": rows,
                "compliance_assessments": compliance_assessments,
                "ca_status_counts": ca_status_counts,
                "live_statuses": list(LIVE_STATUSES),
                "live_only": live_only,
                "aggregation_strategy": aggregation_strategy,
                "campaign": campaign_scope,
                "generated_at": timezone.now().isoformat(),
            }
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="requirement_evidences",
        permission_classes=[permissions.IsAuthenticated],
    )
    def requirement_evidences(self, request, pk):
        """Zip of the evidences of picked requirement assessments of this framework.

        JSON body:
          - requirement_assessments (uuids, required): the selection to export.
          - implementation_group (str): keep requirements of this group only.
        Each picked assessment is also checked against what the caller may see.
        """
        framework = self.get_object()
        if not RoleAssignment.is_object_readable(request.user, Framework, framework.id):
            raise NotFound()

        raw_ids = request.data.get("requirement_assessments")
        if not isinstance(raw_ids, list) or not raw_ids:
            return Response(
                {"error": "requirement_assessments is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            picked = {UUID(str(i)) for i in raw_ids}
        except ValueError:
            return Response(
                {"error": "invalid requirement assessment id"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ig_filter = request.data.get("implementation_group") or None

        audits = ComplianceAssessment.objects.filter(
            framework=framework,
            id__in=RoleAssignment.get_viewable_object_ids(
                request.user, ComplianceAssessment
            ),
            requirement_assessments__id__in=picked,
        ).distinct()
        viewable_evidences = set(
            RoleAssignment.get_viewable_object_ids(request.user, Evidence)
        )
        viewable_controls = set(
            RoleAssignment.get_viewable_object_ids(request.user, AppliedControl)
        )
        respondent_folders = get_respondent_scoped_folder_ids(request.user)
        audit_roles = {}
        allowed_ra_ids: set = set()
        for audit in audits.select_related("folder"):
            audit_roles[audit.id] = (
                "respondent"
                if respondent_folders and audit.folder_id in respondent_folders
                else "auditor"
            )
            scoped, _hidden = scoped_requirement_assessments(
                audit, request.user, include_non_assessable=False
            )
            allowed_ra_ids.update(
                ra.id
                for ra in scoped
                if ra.id in picked
                and (
                    not ig_filter
                    or ig_filter in (ra.requirement.implementation_groups or [])
                )
            )
        ras = (
            RequirementAssessment.objects.filter(id__in=allowed_ra_ids)
            .select_related("compliance_assessment__folder", "requirement")
            .prefetch_related(
                "evidences__revisions",
                "applied_controls__evidences__revisions",
            )
            .order_by(
                "compliance_assessment__folder__name",
                "compliance_assessment__name",
                "requirement__urn",
            )
        )
        requirements = {ra.requirement for ra in ras}

        def sanitize(name: str) -> str:
            return (
                sanitize_file_name((name or "").replace("/", "-").replace("\\", "-"))
                or "_"
            )

        from django.utils.translation import gettext

        index_wb = Workbook()
        index_ws = index_wb.active
        index_ws.title = gettext("Evidence")
        index_ws.append(
            [
                gettext("Domain"),
                gettext("Audit"),
                gettext("Requirement"),
                gettext("Evidence"),
                gettext("Applied control"),
                gettext("Link"),
            ]
        )
        domain_paths: dict = {}
        # (ra, evidence, carrying controls) per index row; files per audit.
        rows: list = []
        audit_evidences: dict = {}
        for ra in ras:
            ca = ra.compliance_assessment
            if ca.folder_id not in domain_paths:
                domain_paths[ca.folder_id] = (
                    " / ".join(f.name for f in ca.folder.get_folder_full_path())
                    if ca.folder
                    else ""
                )
            role = audit_roles[ca.id]
            evidences_visible = is_field_visible_to(ca, "evidences", role)
            direct = {e.id: e for e in ra.evidences.all()} if evidences_visible else {}
            controls = (
                [ac for ac in ra.applied_controls.all() if ac.id in viewable_controls]
                if evidences_visible
                and is_field_visible_to(ca, "applied_controls", role)
                else []
            )
            carriers: dict = {}
            for ac in controls:
                for e in ac.evidences.all():
                    carriers.setdefault(e.id, []).append(ac.name)
            indirect = {
                e.id: e
                for ac in controls
                for e in ac.evidences.all()
                if e.id not in direct
            }
            for evidence_id, evidence in {**direct, **indirect}.items():
                if evidence_id not in viewable_evidences:
                    continue
                audit_evidences.setdefault(ca.id, (ca, {}))[1][evidence_id] = evidence
                rows.append(
                    (
                        ra,
                        evidence,
                        ""
                        if evidence_id in direct
                        else ", ".join(carriers.get(evidence_id, [])),
                    )
                )

        # Each file once per audit; the index rows of every requirement point to it.
        to_write: list = []
        taken_dirs: set = set()
        for ca, evidences in audit_evidences.values():
            base_dir = (
                f"{sanitize(ca.folder.name if ca.folder else '')}/{sanitize(ca.name)}"
            )
            directory, counter = base_dir, 1
            while directory.lower() in taken_dirs:
                counter += 1
                directory = f"{base_dir} ({counter})"
            taken_dirs.add(directory.lower())
            names = build_evidence_archive_names(list(evidences.values()))
            for evidence in evidences.values():
                entry = names.get(evidence.id)
                revision = evidence.last_revision
                if not entry or not revision or not revision.attachment:
                    continue
                try:
                    size = revision.attachment.size
                except Exception:
                    logger.warning(
                        "evidence file unreadable, omitted from archive",
                        evidence_id=evidence.id,
                    )
                    continue
                to_write.append((ca, evidence, revision, f"{directory}/{entry}", size))

        max_mb = settings.EVIDENCE_EXPORT_MAX_SIZE_MB
        total = sum(item[4] for item in to_write)
        if max_mb and total > max_mb * 1_000_000:
            return Response(
                {
                    "error": "evidence_export_too_large",
                    "size_mb": math.ceil(total / 1_000_000),
                    "max_size_mb": max_mb,
                },
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        temp_file = tempfile.NamedTemporaryFile(delete=True, suffix=".zip")
        try:
            with zipfile.ZipFile(temp_file, "w") as zipf:
                written_paths: dict = {}
                for ca, evidence, revision, path, size in to_write:
                    try:
                        with default_storage.open(revision.attachment.name) as source:
                            with zipf.open(
                                path, "w", force_zip64=size > 2**31
                            ) as entry_file:
                                shutil.copyfileobj(source, entry_file, 1024 * 1024)
                        written_paths[(ca.id, evidence.id)] = path
                    except Exception:
                        logger.warning(
                            "evidence file unreadable, omitted from archive",
                            evidence_id=evidence.id,
                        )

                for ra, evidence, carried_by in rows:
                    ca = ra.compliance_assessment
                    written = written_paths.get((ca.id, evidence.id), "")
                    revision = evidence.last_revision
                    target = written or (revision.link if revision else "") or ""
                    index_ws.append(
                        [
                            escape_excel_formula(sanitize_xlsx_value(value))
                            for value in (
                                domain_paths[ca.folder_id],
                                ca.name,
                                ra.requirement.ref_id or ra.requirement.urn,
                                evidence.name,
                                carried_by,
                                target,
                            )
                        ]
                    )
                    if written or target.startswith(("http://", "https://")):
                        index_ws.cell(row=index_ws.max_row, column=6).hyperlink = target
                index_ws.freeze_panes = "A2"
                for cell in index_ws[1]:
                    cell.font = Font(bold=True)
                for column, width in zip("ABCDEF", (30, 30, 14, 40, 30, 60)):
                    index_ws.column_dimensions[column].width = width
                index_buffer = io.BytesIO()
                index_wb.save(index_buffer)
                zipf.writestr("index.xlsx", index_buffer.getvalue())
            if index_ws.max_row == 1:  # header only: nothing to export
                temp_file.close()
                return Response(status=status.HTTP_204_NO_CONTENT)
            temp_file.seek(0)
            if len(requirements) == 1:
                label = next(iter(requirements)).ref_id or "requirement"
                filename = f"{sanitize(framework.name)}-{sanitize(label)}-evidences.zip"
            else:
                filename = f"{sanitize(framework.name)}-evidences.zip"
            return FileResponse(temp_file, as_attachment=True, filename=filename)
        except Exception:
            temp_file.close()
            raise

    @action(detail=False, name="Get used frameworks")
    def used(self, request):
        viewable_framework = RoleAssignment.get_viewable_object_ids(
            request.user, Framework
        )
        viewable_assessments = RoleAssignment.get_viewable_object_ids(
            request.user, ComplianceAssessment
        )
        _used_frameworks = (
            Framework.objects.filter(complianceassessment__isnull=False)
            .filter(id__in=viewable_framework)
            .filter(complianceassessment__id__in=viewable_assessments)
            .distinct()
        )
        used_frameworks = _used_frameworks.values("id", "name")
        for i in range(len(used_frameworks)):
            used_frameworks[i]["compliance_assessments_count"] = (
                ComplianceAssessment.objects.filter(framework=_used_frameworks[i].id)
                .filter(id__in=viewable_assessments)
                .count()
            )
        return Response({"results": used_frameworks})

    @action(
        detail=True, methods=["get"], name="Get framework coverage data from mappings"
    )
    def mapping_stats(self, request, pk):
        from core.mappings.engine import MappingEngine

        engine = MappingEngine()

        framework_urn = Framework.objects.filter(id=pk).values_list("urn")[0][0]
        res = engine.paths_and_coverages(framework_urn)
        return Response({"response": res})

    @action(detail=True, methods=["get"], name="Get target frameworks from mappings")
    def mappings(self, request, pk):
        framework = self.get_object()
        available_target_frameworks_objects = [framework]
        mappings = RequirementMappingSet.objects.filter(source_framework=framework)
        for mapping in mappings:
            available_target_frameworks_objects.append(mapping.target_framework)
        available_target_frameworks = FrameworkReadSerializer(
            available_target_frameworks_objects, many=True
        ).data
        return Response({"results": available_target_frameworks})

    @action(detail=False, name="Get provider choices")
    def provider(self, request):
        providers = set(
            Framework.objects.filter(provider__isnull=False).values_list(
                "provider", flat=True
            )
        )
        return Response({p: p for p in providers})

    @action(detail=True, methods=["get"], name="Framework as an Excel template")
    def excel_template(self, request, pk):
        fwk = Framework.objects.get(id=pk)
        req_nodes = list(
            RequirementNode.objects.filter(framework=fwk)
            .prefetch_related("questions__choices")
            .order_by("urn")
        )
        questions_by_node = {rn.id: rn.get_questions_translated for rn in req_nodes}
        has_questions = any(questions_by_node.values())
        entries = []

        for rn in req_nodes:
            entry = {
                "urn": rn.urn,
                "assessable": rn.assessable,
                "ref_id": rn.ref_id,
                "name": rn.get_name_translated,
                "description": rn.get_description_translated,
                "typical_evidence": rn.get_typical_evidence_translated,
                "annotation": rn.get_annotation_translated,
                "compliance_result": "",
                "requirement_progress": "",
                "score": "",
                "observations": "",
            }

            if has_questions:
                q_dict = questions_by_node.get(rn.id)
                if q_dict:
                    lines = []
                    for q_urn, question in q_dict.items():
                        q_text = question.get("text", "")
                        if not q_text:
                            continue
                        q_type = question.get("type")
                        if q_type == "multiple_choice":
                            choice_values = [
                                c.get("value", "") for c in question.get("choices", [])
                            ]
                            lines.append(
                                f"{q_text} (multiple) >> [{' / '.join(choice_values)}]"
                            )
                        elif q_type in ("text", "date"):
                            lines.append(f"{q_text} >> [free text]")
                        else:
                            choice_values = [
                                c.get("value", "") for c in question.get("choices", [])
                            ]
                            lines.append(f"{q_text} >> [{' / '.join(choice_values)}]")
                    entry["answers"] = "\n\n".join(lines)
                else:
                    entry["answers"] = ""

            entries.append(entry)

        # Create DataFrame from entries
        df = pd.DataFrame(entries)

        # Create BytesIO object
        buffer = io.BytesIO()

        # Create ExcelWriter with openpyxl engine
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False)

            # Get the worksheet
            worksheet = writer.sheets["Sheet1"]

            wrap_columns = [
                "name",
                "description",
                "typical_evidence",
                "annotation",
                "observations",
                "answers",
            ]

            wrap_indices = [
                df.columns.get_loc(col) + 1 for col in wrap_columns if col in df.columns
            ]

            from openpyxl.styles import Alignment

            for col_idx in wrap_indices:
                for row_idx in range(2, len(df) + 2):
                    cell = worksheet.cell(row=row_idx, column=col_idx)
                    cell.alignment = Alignment(wrap_text=True)

            for idx, col in enumerate(df.columns):
                column_width = 40
                if col in wrap_columns:
                    column_width = 60
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=idx + 1).column_letter
                ].width = column_width

        # Get the value of the buffer and return as response
        buffer.seek(0)

        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="{fwk.name}_template.xlsx"'
        )

        return response

    # --- Framework Builder Draft actions ---

    @action(
        detail=True,
        methods=["get"],
        url_path=r"serve-image/(?P<attachment_id>[0-9a-f-]+)",
    )
    def serve_image(self, request, pk=None, attachment_id=None):
        """Serve an image attachment belonging to this framework."""
        framework = self.get_object()
        # Match attachments on the framework directly or on its requirement nodes
        from core.models import RequirementNodeAttachment

        try:
            attachment = RequirementNodeAttachment.objects.get(
                Q(framework=framework) | Q(requirement_node__framework=framework),
                pk=attachment_id,
            )
        except RequirementNodeAttachment.DoesNotExist:
            return Response(
                {"error": "Attachment not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        content_type = (
            mimetypes.guess_type(attachment.file.name)[0] or "application/octet-stream"
        )
        response = HttpResponse(attachment.file.read(), content_type=content_type)
        safe_name = os.path.basename(attachment.file.name)
        response["Content-Disposition"] = f'inline; filename="{safe_name}"'
        return response


class RequirementNodeViewSet(BaseModelViewSet):
    """
    API endpoint that allows requirement groups to be viewed or edited.
    """

    model = RequirementNode
    filterset_fields = ["framework", "urn"]
    search_fields = ["name", "description"]

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)


class RequirementViewSet(BaseModelViewSet):
    """
    API endpoint that allows requirements to be viewed or edited.
    """

    model = RequirementNode
    filterset_fields = ["framework", "urn"]
    search_fields = ["name"]

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(
        detail=True,
        methods=["get"],
        url_path=r"serve-image/(?P<attachment_id>[0-9a-f-]+)",
    )
    def serve_image(self, request, pk=None, attachment_id=None):
        """Serve an image attachment belonging to this requirement node."""
        requirement_node = self.get_object()
        return _serve_attachment(
            {"pk": attachment_id, "requirement_node": requirement_node}
        )

    @action(detail=True, methods=["get"], name="Inspect specific requirements")
    def inspect_requirement(self, request, pk):
        requirement = RequirementNode.objects.get(id=pk)
        viewable_objects = RoleAssignment.get_viewable_object_ids(
            request.user, RequirementAssessment
        )
        requirement_assessments = (
            restrict_to_respondent_assignments(
                request.user,
                RequirementAssessment.objects.filter(
                    requirement=requirement, id__in=viewable_objects
                ),
                "assignments__actor__in",
            )
            .select_related(
                "requirement",
                "compliance_assessment",
                "compliance_assessment__framework",
                "compliance_assessment__perimeter",
                "compliance_assessment__perimeter__folder",
            )
            .prefetch_related(
                "folder",
                "answers",
                "answers__question",
                "answers__selected_choices",
                "requirement__questions",
                "requirement__questions__choices",
                "evidences",
                "applied_controls",
                "security_exceptions",
                "findings",
            )
        )
        # Masked like the requirement assessment list: an assessment may link
        # objects the user cannot view.
        serialized_requirement_assessments = self._mask_related_objects(
            RequirementAssessmentReadSerializer(
                requirement_assessments,
                many=True,
                context={"request": request},
            ),
            model=RequirementAssessment,
        )

        # Group by Domain and Perimeter
        grouped_data = (
            requirement_assessments.exclude(
                compliance_assessment__folder_id__in=get_respondent_scoped_folder_ids(
                    request.user
                )
            )
            .values("folder__name", "compliance_assessment__perimeter__name")
            .annotate(
                compliant_count=Count(
                    "id", filter=Q(result=RequirementAssessment.Result.COMPLIANT)
                ),
                total_count=Count("id"),
                assessed_count=Count(
                    "id", filter=~Q(status=RequirementAssessment.Status.TODO)
                ),
                assessment_completion_rate=ExpressionWrapper(
                    Count("id", filter=~Q(status=RequirementAssessment.Status.TODO))
                    * 100.0
                    / Count("id"),
                    output_field=FloatField(),
                ),
            )
        )

        # Collect all data by domain for calculations
        domain_data_collector = defaultdict(
            lambda: {
                "compliant_count": 0,
                "total_count": 0,
                "assessed_count": 0,
                "perimeter_data": [],
            }
        )

        for item in grouped_data:
            domain_name = item["folder__name"]
            domain_data_collector[domain_name]["compliant_count"] += item[
                "compliant_count"
            ]
            domain_data_collector[domain_name]["total_count"] += item["total_count"]
            domain_data_collector[domain_name]["assessed_count"] += item[
                "assessed_count"
            ]
            domain_data_collector[domain_name]["perimeter_data"].append(item)

        # Organize data by domain and perimeter using the collected data
        domain_dict = defaultdict(
            lambda: {
                "name": "",
                "compliance_result": {
                    "compliant_count": 0,
                    "total_count": 0,
                    "compliance_percentage": 0,
                },
                "assessment_progress": {
                    "assessed_count": 0,
                    "total_count": 0,
                    "assessment_completion_rate": 0,
                },
                "perimeters": [],
            }
        )

        # Structure the final response
        for domain_name, collector_data in domain_data_collector.items():
            domain_dict[domain_name]["name"] = domain_name

            # Calculate domain-level metrics
            domain_total_count = collector_data["total_count"]
            domain_compliant_count = collector_data["compliant_count"]
            domain_assessed_count = collector_data["assessed_count"]

            # Avoid division by zero
            domain_compliance_percentage = 0
            if domain_total_count > 0:
                domain_compliance_percentage = int(
                    (domain_compliant_count / domain_total_count) * 100
                )

            domain_assessment_completion_rate = 0
            if domain_total_count > 0:
                domain_assessment_completion_rate = int(
                    (domain_assessed_count / domain_total_count) * 100
                )

            # Set domain metrics
            domain_dict[domain_name]["compliance_result"] = {
                "compliant_count": domain_compliant_count,
                "total_count": domain_total_count,
                "compliance_percentage": domain_compliance_percentage,
            }

            domain_dict[domain_name]["assessment_progress"] = {
                "assessed_count": domain_assessed_count,
                "total_count": domain_total_count,
                "assessment_completion_rate": domain_assessment_completion_rate,
            }

            # Process perimeter data
            for item in collector_data["perimeter_data"]:
                perimeter_name = item["compliance_assessment__perimeter__name"]

                perimeter_entry = {
                    "name": perimeter_name,
                    "compliance_assessments": [],
                }

                # Add compliance assessments to the perimeter entry
                compliance_assessments = (
                    requirement_assessments.filter(
                        folder__name=domain_name,
                        compliance_assessment__perimeter__name=perimeter_name,
                    )
                    .select_related("compliance_assessment")
                    .values(
                        "compliance_assessment__id",
                        "compliance_assessment__name",
                        "compliance_assessment__version",
                        "compliance_assessment__field_visibility",
                        "compliance_assessment__max_score",
                    )
                    .distinct()
                )

                from core.utils import resolve_visibility_from_overrides

                for ca in compliance_assessments:
                    fv = ca["compliance_assessment__field_visibility"]
                    doc_pair = resolve_visibility_from_overrides(
                        fv, "documentation_score"
                    )
                    show_doc = doc_pair.get("auditor", "edit") != "hidden"
                    perimeter_entry["compliance_assessments"].append(
                        {
                            "id": ca["compliance_assessment__id"],
                            "name": ca["compliance_assessment__name"],
                            "version": ca["compliance_assessment__version"],
                            "show_documentation_score": show_doc,
                            "max_score": ca["compliance_assessment__max_score"],
                        }
                    )

                domain_dict[domain_name]["perimeters"].append(perimeter_entry)

        # Convert defaultdict to list for the response
        data_by_domain = [
            domain_data for domain_data in domain_dict.values() if domain_data["name"]
        ]

        return Response(
            {
                "requirement_assessments": serialized_requirement_assessments,
                "metrics": data_by_domain,
            }
        )


class EvidenceFilterSet(GenericFilterSet):
    owner = NullableModelChoiceFilter(queryset=Actor.objects.all())
    review_status = df.MultipleChoiceFilter(
        choices=EvidenceRevision.ReviewStatus.choices, method="filter_review_status"
    )

    def filter_review_status(self, queryset, name, value):
        """Review state of the newest revision that holds a file or link."""
        if not value:
            return queryset
        return queryset.filter(
            revisions__in=EvidenceRevision.current_with_content().filter(
                review_status__in=value
            )
        )

    compliance_assessment = df.UUIDFilter(method="filter_compliance_assessment")

    def filter_compliance_assessment(self, queryset, name, value):
        """Same scope as the audit's evidences list: direct, via requirement
        assessments, and via applied controls / task templates the caller can view."""
        user = self.request.user
        if not RoleAssignment.is_object_readable(user, ComplianceAssessment, value):
            return queryset.none()
        controls = AppliedControl.objects.filter(
            requirement_assessments__compliance_assessment=value,
            id__in=RoleAssignment.get_viewable_object_ids(user, AppliedControl),
        )
        tasks = TaskTemplate.objects.filter(
            Q(compliance_assessments=value)
            | Q(requirement_assessments__compliance_assessment=value),
            id__in=RoleAssignment.get_viewable_object_ids(user, TaskTemplate),
        )
        return queryset.filter(
            pk__in=Evidence.objects.filter(
                Q(compliance_assessments=value)
                | Q(requirement_assessments__compliance_assessment=value)
                | Q(applied_controls__in=controls)
                | Q(task_templates__in=tasks)
            ).values("pk")
        )

    class Meta:
        model = Evidence
        fields = [
            "folder",
            "applied_controls",
            "requirement_assessments",
            "name",
            "timeline_entries",
            "filtering_labels",
            "findings",
            "findings_assessments",
            "task_templates",
            "expiry_date",
            "contracts",
            "status",
            "processings",
            "data_breaches",
            "security_exceptions",
            "vulnerabilities",
        ]


class EvidenceViewSet(BaseModelViewSet):
    """
    API endpoint that allows evidences to be viewed or edited.
    """

    search_fields = ["name", "description", "ref_id"]

    model = Evidence
    filterset_class = EvidenceFilterSet

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder")
            .prefetch_related(
                "revisions__uploaded_by",
                "applied_controls",
                "requirement_assessments",
                "security_exceptions",
                "contracts",
                "task_templates",
                "filtering_labels",
                actor_prefetch("owner"),
            )
        )

    @action(detail=False, name="Get all evidences owners")
    def owner(self, request):
        return Response(self._viewable_actors(evidences__isnull=False))

    @action(methods=["get"], detail=True)
    def attachment(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(request.user, Evidence)
        response = Response(status=status.HTTP_403_FORBIDDEN)
        if UUID(pk) in object_ids_view:
            evidence = self.get_object()
            revision = evidence.last_revision
            if (
                revision is None
                or not revision.attachment
                or not revision.attachment.storage.exists(revision.attachment.name)
            ):
                return Response(status=status.HTTP_404_NOT_FOUND)
            if request.method == "GET":
                filename = revision.filename()
                response = HttpResponse(
                    revision.attachment,
                    content_type=mimetypes.guess_type(filename)[0],
                    headers={
                        "Content-Disposition": safe_filename_header(
                            "attachment", filename
                        )
                    },
                    status=status.HTTP_200_OK,
                )
        return response

    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Evidence.Status.choices))

    # --- Bulk / directory upload (experimental) -----------------------------

    class BatchConflictStrategy(models.TextChoices):
        SKIP = "skip", "Skip"
        ADD_REVISION = "add_revision", "Add revision"
        REPLACE = "replace", "Replace"
        RENAME = "rename", "Rename"

    @action(
        detail=False,
        methods=["post"],
        url_path="batch-upload",
        parser_classes=[MultiPartParser, FormParser],
    )
    def batch_upload(self, request: HttpRequest):
        """
        Bulk-upload evidences from a multipart payload.

        Form fields:
            folder (UUID, required): target folder.
            conflict_strategy (str, default 'skip'): one of skip / add_revision / replace / rename.
            manifest (JSON string, required): list of {"field": "file_0", "name": "...", "rel_path": "..."}.
            file_0 ... file_N: the actual file blobs, keyed by the manifest's "field" entries.

        Returns:
            { "summary": {...counts...}, "results": [...per-file outcomes...] }
        """
        valid_strategies = {c.value for c in self.BatchConflictStrategy}
        strategy = request.data.get(
            "conflict_strategy", self.BatchConflictStrategy.SKIP
        )
        if strategy not in valid_strategies:
            return Response(
                {
                    "error": f"Invalid conflict_strategy '{strategy}'. Must be one of {sorted(valid_strategies)}."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        folder_id = request.data.get("folder")
        if not folder_id:
            return Response(
                {"error": "folder is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            folder = Folder.objects.get(id=uuid.UUID(str(folder_id)))
        except ValueError, TypeError, Folder.DoesNotExist:
            return Response(
                {"error": "Folder not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            manifest = json.loads(request.data.get("manifest") or "[]")
            if not isinstance(manifest, list):
                raise ValueError("manifest must be a list")
        except ValueError, json.JSONDecodeError:
            logger.exception("Invalid manifest JSON received in batch upload")
            return Response(
                {"error": "Invalid manifest JSON"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Gate the whole request before any folder lookup so dedup/name
        # queries can't leak folder contents to unauthorized callers.
        try:
            add_perm = Permission.objects.get(codename="add_evidence")
            change_perm = Permission.objects.get(codename="change_evidence")
        except Permission.DoesNotExist:
            return Response(
                {"error": "Evidence permissions are not configured"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user, perm=add_perm, folder=folder
        ):
            return Response(
                {"error": "You do not have permission to add evidence in this folder"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if strategy in (
            self.BatchConflictStrategy.ADD_REVISION,
            self.BatchConflictStrategy.REPLACE,
        ) and not RoleAssignment.is_access_allowed(
            user=request.user, perm=change_perm, folder=folder
        ):
            return Response(
                {
                    "error": "You do not have permission to change evidence in this folder"
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        summary = {
            "total": len(manifest),
            "created": 0,
            "revision_added": 0,
            "replaced": 0,
            "renamed": 0,
            "skipped": 0,
            "duplicate": 0,
            "errors": 0,
        }
        results = []

        for entry in manifest:
            field = entry.get("field")
            name = (entry.get("name") or field or "").strip()
            rel_path = entry.get("rel_path") or None
            if not isinstance(rel_path, str):
                rel_path = None

            result = {"field": field, "name": name, "rel_path": rel_path}

            upload = request.FILES.get(field) if field else None
            if upload is None:
                result["outcome"] = "error"
                result["error"] = "File missing in multipart payload"
                summary["errors"] += 1
                results.append(result)
                continue
            if not name:
                result["outcome"] = "error"
                result["error"] = "Evidence name is empty"
                summary["errors"] += 1
                results.append(result)
                continue

            # Hash dedup — same blob already in this folder?
            try:
                hash_obj = hashlib.sha256()
                for chunk in upload.chunks(chunk_size=1024 * 1024):
                    hash_obj.update(chunk)
                file_hash = hash_obj.hexdigest()
                upload.seek(0)
            except Exception:
                logger.exception(
                    "Failed to hash uploaded file in batch upload",
                    field=field,
                    name=name,
                )
                result["outcome"] = "error"
                result["error"] = "Failed to hash file"
                summary["errors"] += 1
                results.append(result)
                continue

            existing_dup = (
                EvidenceRevision.objects.filter(
                    evidence__folder=folder,
                    attachment_hash=file_hash,
                )
                .select_related("evidence")
                .first()
            )
            if existing_dup:
                result["outcome"] = "duplicate"
                result["evidence_id"] = str(existing_dup.evidence_id)
                result["evidence_name"] = existing_dup.evidence.name
                result["revision_id"] = str(existing_dup.id)
                summary["duplicate"] += 1
                results.append(result)
                continue

            # Name-based conflict
            existing = Evidence.objects.filter(folder=folder, name=name).first()

            if existing is None:
                self._batch_create_evidence(
                    result, summary, name, folder, upload, rel_path, request
                )
                results.append(result)
                continue

            if strategy == self.BatchConflictStrategy.SKIP:
                result["outcome"] = "skipped"
                result["evidence_id"] = str(existing.id)
                summary["skipped"] += 1
            elif strategy == self.BatchConflictStrategy.ADD_REVISION:
                self._batch_add_revision(
                    result, summary, existing, upload, rel_path, request
                )
            elif strategy == self.BatchConflictStrategy.REPLACE:
                self._batch_replace_revision(
                    result, summary, existing, upload, rel_path, request
                )
            elif strategy == self.BatchConflictStrategy.RENAME:
                new_name = self._batch_find_unique_name(name, folder)
                self._batch_create_evidence(
                    result,
                    summary,
                    new_name,
                    folder,
                    upload,
                    rel_path,
                    request,
                    renamed_from=name,
                )
            results.append(result)

        return Response(
            {"summary": summary, "results": results}, status=status.HTTP_200_OK
        )

    # --- batch_upload helpers ---

    def _batch_create_evidence(
        self,
        result,
        summary,
        name,
        folder,
        upload,
        rel_path,
        request,
        renamed_from=None,
    ):
        """Create a new Evidence + v1 revision via the existing serializer (so IAM/validation reuse)."""
        serializer = EvidenceWriteSerializer(
            data={"name": name, "folder": str(folder.id), "attachment": upload},
            context={"request": request},
        )
        if not serializer.is_valid():
            result["outcome"] = "error"
            result["error"] = serializer.errors
            summary["errors"] += 1
            return
        try:
            evidence = serializer.save()
        except PermissionDenied as e:
            result["outcome"] = "error"
            result["error"] = e.detail
            summary["errors"] += 1
            return
        revision = evidence.revisions.first()
        if revision and rel_path:
            revision.observation = f"path: {rel_path}"
            revision.save(update_fields=["observation"])
        if renamed_from:
            result["outcome"] = "renamed"
            result["renamed_from"] = renamed_from
            result["renamed_to"] = name
            summary["renamed"] += 1
        else:
            result["outcome"] = "created"
            summary["created"] += 1
        result["evidence_id"] = str(evidence.id)
        result["revision_id"] = str(revision.id) if revision else None
        result["version"] = revision.version if revision else 1

    def _batch_add_revision(
        self,
        result: dict,
        summary: dict,
        evidence: Evidence,
        upload: UploadedFile,
        rel_path: Optional[str],
        request: HttpRequest,
    ):
        """Create a new EvidenceRevision against an existing Evidence (auto-bumps version)."""
        rev_serializer = EvidenceRevisionWriteSerializer(
            data={
                "evidence": str(evidence.id),
                "attachment": upload,
                "observation": f"path: {rel_path}" if rel_path else "",
            },
            context={"request": request},
        )
        if not rev_serializer.is_valid():
            result["outcome"] = "error"
            result["error"] = rev_serializer.errors
            summary["errors"] += 1
            return
        try:
            revision = rev_serializer.save()
        except PermissionDenied as e:
            result["outcome"] = "error"
            result["error"] = e.detail
            summary["errors"] += 1
            return
        result["outcome"] = "revision_added"
        result["evidence_id"] = str(evidence.id)
        result["revision_id"] = str(revision.id)
        result["version"] = revision.version
        summary["revision_added"] += 1

    def _batch_replace_revision(
        self,
        result: dict,
        summary: dict,
        evidence: Evidence,
        upload: UploadedFile,
        rel_path: Optional[str],
        request: HttpRequest,
    ):
        """Overwrite the last revision's attachment in place — preserves Evidence id and M2M links."""
        revision = evidence.last_revision
        if revision is None:
            revision = EvidenceRevision(evidence=evidence)
        superseded_name = revision.set_new_attachment(upload)
        revision.uploaded_by = request.user

        if rel_path:
            revision.observation = f"path: {rel_path}"
        try:
            revision.full_clean(exclude=["folder", "attachment_hash"])
        except ValidationError as e:
            messages = []
            if hasattr(e, "message_dict"):
                for fld_messages in e.message_dict.values():
                    messages.extend(fld_messages)
            elif hasattr(e, "messages"):
                messages = e.messages
            else:
                messages = [str(e)]
            result["outcome"] = "error"
            result["error"] = " ".join(messages)
            summary["errors"] += 1
            return

        revision.save()
        revision.reopen_evidence_review()
        if superseded_name and superseded_name != revision.attachment.name:
            revision.attachment.storage.delete(superseded_name)
        result["outcome"] = "replaced"
        result["evidence_id"] = str(evidence.id)
        result["revision_id"] = str(revision.id)
        result["version"] = revision.version
        summary["replaced"] += 1

    @staticmethod
    def _batch_find_unique_name(name: str, folder: Folder) -> str:
        """Append ' (1)', ' (2)' ... before the extension until the name is free in folder."""
        if "." in name:
            base, _, ext = name.rpartition(".")
            ext = "." + ext
        else:
            base, ext = name, ""
        i = 1
        candidate = name
        while Evidence.objects.filter(folder=folder, name=candidate).exists():
            candidate = f"{base} ({i}){ext}"
            i += 1
        return candidate


class EvidenceRevisionViewSet(BaseModelViewSet):
    """
    API endpoint that allows evidence revisions to be viewed or edited.
    """

    model = EvidenceRevision
    filterset_fields = ["evidence", "review_status"]
    ordering = ["-version"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "evidence",
                "evidence__folder",
                "folder",
                "task_node",
                "uploaded_by",
                "reviewed_by",
            )
        )

    @action(methods=["post"], detail=True)
    def review(self, request, pk):
        """Approve or reject this revision: {"decision": "approved"|"rejected", "comment": str}.
        "pending" undoes the caller's own decision.
        "seen": {"attachment_hash", "link"} is the content the reviewer had on screen: the
        decision is refused if the file or link was swapped in place since."""
        from core.utils import get_respondent_scoped_folder_ids

        revision = self.get_object()
        if not RoleAssignment.is_object_accessible(
            request.user, "change", Evidence, revision.evidence_id
        ) or revision.folder_id in get_respondent_scoped_folder_ids(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        decision = request.data.get("decision")
        comment = str(request.data.get("comment") or "")
        if decision == EvidenceRevision.ReviewStatus.REJECTED and not comment.strip():
            return Response(
                {"comment": "comment_required_on_reject"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            with transaction.atomic():
                if decision == EvidenceRevision.ReviewStatus.PENDING:
                    revision.undo_review(request.user)
                else:
                    # Same lock as revision creation: a decision can't land on a superseded file.
                    evidence = Evidence.objects.select_for_update().get(
                        pk=revision.evidence_id
                    )
                    if evidence.last_revision != revision:
                        return Response(
                            {"decision": "stale_revision"},
                            status=status.HTTP_409_CONFLICT,
                        )
                    # In-place uploads keep the revision id: lock the row and compare content.
                    current = (
                        EvidenceRevision.objects.select_for_update()
                        .filter(pk=revision.pk)
                        .values("attachment_hash", "link")
                        .get()
                    )
                    seen = request.data.get("seen")
                    if seen is not None and (
                        not isinstance(seen, dict)
                        or (seen.get("attachment_hash") or None)
                        != (current["attachment_hash"] or None)
                        or (seen.get("link") or None) != (current["link"] or None)
                    ):
                        return Response(
                            {"decision": "stale_revision"},
                            status=status.HTTP_409_CONFLICT,
                        )
                    revision.record_review(request.user, decision, comment)
        except ValidationError as e:
            return Response(e.message_dict, status=status.HTTP_400_BAD_REQUEST)
        if decision == EvidenceRevision.ReviewStatus.PENDING:
            return Response(
                EvidenceRevisionReadSerializer(
                    revision, context={"request": request}
                ).data
            )
        evidence = revision.evidence
        evidence.refresh_from_db(fields=["status"])
        EvidenceWriteSerializer(context={"request": request})._send_review_notification(
            evidence
        )
        return Response(
            EvidenceRevisionReadSerializer(revision, context={"request": request}).data
        )

    @action(methods=["get"], detail=True)
    def attachment(self, request, pk):
        object_ids_view = RoleAssignment.get_viewable_object_ids(
            request.user, EvidenceRevision
        )

        response = Response(status=status.HTTP_403_FORBIDDEN)
        if UUID(pk) in object_ids_view:
            evidence = self.get_object()
            if not evidence.attachment or not evidence.attachment.storage.exists(
                evidence.attachment.name
            ):
                return Response(status=status.HTTP_404_NOT_FOUND)
            if request.method == "GET":
                content_type = mimetypes.guess_type(evidence.filename())[0]
                response = HttpResponse(
                    evidence.attachment,
                    content_type=content_type,
                    headers={
                        "Content-Disposition": safe_filename_header(
                            "attachment", evidence.filename()
                        )
                    },
                    status=status.HTTP_200_OK,
                )
        return response

    @action(methods=["post"], detail=True)
    def delete_attachment(self, request, pk):
        object_ids_delete = RoleAssignment.get_deletable_object_ids(
            request.user, EvidenceRevision
        )
        response = Response(status=status.HTTP_403_FORBIDDEN)
        if UUID(pk) in object_ids_delete:
            evidence = self.get_object()
            if evidence.attachment:
                evidence.attachment.delete()
                response = Response(status=status.HTTP_200_OK)
        return response


class UploadAttachmentView(APIView):
    parser_classes = (FileUploadParser,)
    serializer_class = AttachmentUploadSerializer

    def post(self, request, *args, **kwargs):
        pk = kwargs["pk"]
        revision = None
        evidence = None

        try:
            if not RoleAssignment.is_object_accessible(
                request.user, "change", EvidenceRevision, pk
            ):
                raise EvidenceRevision.DoesNotExist

            revision = EvidenceRevision.objects.get(pk=pk)
            evidence = revision.evidence
        except EvidenceRevision.DoesNotExist:
            try:
                if not RoleAssignment.is_object_accessible(
                    request.user, "change", Evidence, pk
                ):
                    raise Evidence.DoesNotExist

                evidence = Evidence.objects.get(pk=pk)
            except Evidence.DoesNotExist:
                return Response(
                    {"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND
                )

        if revision is None:
            revision = evidence.revisions.order_by(
                "-version"
            ).first() or EvidenceRevision.objects.create(evidence=evidence)

        attachment = request.FILES.get("file")
        if attachment and attachment.name != "undefined":
            old_attachment = revision.attachment
            old_original_filename = revision.original_filename
            superseded_name = revision.set_new_attachment(attachment)
            revision.uploaded_by = request.user

            try:
                revision.full_clean()
            except ValidationError as e:
                revision.attachment = old_attachment
                revision.original_filename = old_original_filename
                messages = []
                if hasattr(e, "message_dict"):
                    for field_messages in e.message_dict.values():
                        messages.extend(field_messages)
                elif hasattr(e, "messages"):
                    messages = e.messages
                else:
                    messages = [str(e.message)]
                return Response(
                    {"detail": " ".join(messages)},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            revision.save()
            revision.reopen_evidence_review()
            if superseded_name and superseded_name != revision.attachment.name:
                revision.attachment.storage.delete(superseded_name)

        return Response(status=status.HTTP_200_OK)


class QuickStartView(APIView):
    serializer_class = QuickStartSerializer

    def post(self, request):
        serializer = self.serializer_class(
            data=request.data, context={"request": request}
        )
        if not serializer.is_valid():
            raise ValidationError(serializer.errors)
        try:
            objects = serializer.save()
        except Exception as e:
            logger.error(f"Error in QuickStartView: {e}")
            raise
        else:
            return Response(objects, status=status.HTTP_201_CREATED)


class PresetViewSet(BaseModelViewSet):
    model = Preset
    filterset_fields = ["folder", "provider"]
    search_fields = ["name", "description", "ref_id", "urn"]

    def _reject_if_library_backed(self):
        """Library-backed Presets (urn != None) are read-only by contract.
        Standard CRUD endpoints (update/partial_update/destroy) inherit from
        BaseModelViewSet and bypass our @action-level guard, so we re-enforce
        the rule at the dispatch layer too."""
        instance = self.get_object()
        if instance.urn is not None:
            return Response(
                {"detail": "Library-backed presets are read-only. Duplicate first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    def update(self, request, *args, **kwargs):
        denied = self._reject_if_library_backed()
        if denied is not None:
            return denied
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        denied = self._reject_if_library_backed()
        if denied is not None:
            return denied
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._reject_if_library_backed()
        if denied is not None:
            return denied
        return super().destroy(request, *args, **kwargs)

    def _editable_or_403(self, request):
        preset = self.get_object()
        if preset.urn is not None:
            return preset, Response(
                {"detail": "Library-backed presets are read-only. Duplicate first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_preset"),
            folder=preset.folder,
        ):
            return preset, Response(status=status.HTTP_403_FORBIDDEN)
        return preset, None

    @action(
        detail=True,
        methods=["post"],
        url_path="apply",
        parser_classes=[JSONParser],
    )
    def apply(self, request, pk=None):
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_loadedlibrary"),
            folder=Folder.get_root_folder(),
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        # Use get_object() so the queryset filters by view_preset RBAC —
        # prevents UUID-guessing applies of presets the user can't view.
        preset = self.get_object()

        from library.preset_executor import PresetExecutor

        folder_name = request.data.get("folder_name")
        folder_id = request.data.get("folder_id")
        create_objects = request.data.get("create_objects", False)
        apply_feature_flags = request.data.get("apply_feature_flags", False)

        if apply_feature_flags:
            can_change_settings = RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="change_globalsettings"),
                folder=Folder.get_root_folder(),
            )
            if not can_change_settings:
                apply_feature_flags = False

        try:
            executor = PresetExecutor(preset, request.user, request)
            journey = executor.apply(
                folder_name=folder_name,
                folder_id=folder_id,
                create_objects=create_objects,
                apply_feature_flags=apply_feature_flags,
            )
            return Response(
                {"journey_id": str(journey.id)},
                status=status.HTTP_201_CREATED,
            )
        except (ValidationError, DRFValidationError) as e:
            logger.error("Failed to apply preset", error=e)
            if hasattr(e, "detail"):
                detail = e.detail
            elif hasattr(e, "message_dict"):
                detail = e.message_dict
            else:
                detail = "Validation failed."
            return Response(
                {"error": detail},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except Exception:
            # Unexpected server-side failure — keep the response body generic
            # so we don't leak internals, but record the traceback and return a
            # 5xx so callers don't treat this as bad input.
            logger.exception("Failed to apply preset")
            return Response(
                {"error": "Failed to apply preset."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class JourneyViewSet(BaseModelViewSet):
    model = PresetJourney
    filterset_fields = ["folder", "preset"]
    search_fields = ["name", "description"]

    @action(detail=True, methods=["get"])
    def dashboard(self, request, pk=None):
        journey = self.get_object()
        from core.serializers import (
            PresetJourneyReadSerializer,
            PresetJourneyStepReadSerializer,
        )

        steps = PresetJourneyStepReadSerializer(journey.steps.all(), many=True).data
        stats = self._compute_stats(journey)
        journey_data = PresetJourneyReadSerializer(journey).data
        return Response(
            {
                "journey": journey_data,
                "steps": steps,
                "stats": stats,
            }
        )

    @action(detail=True, methods=["post"])
    def rename(self, request, pk=None):
        journey = self.get_object()
        name = request.data.get("name", "").strip()
        if not name:
            return Response(
                {"detail": "Name is required."}, status=status.HTTP_400_BAD_REQUEST
            )
        journey.name = name
        journey.save(update_fields=["name"])
        from core.serializers import PresetJourneyReadSerializer

        return Response(PresetJourneyReadSerializer(journey).data)

    @action(detail=True, methods=["post"])
    def upgrade(self, request, pk=None):
        journey = self.get_object()
        if not journey.preset:
            return Response({"detail": "Already up to date."})
        if journey.preset.urn:
            stored_lib = (
                StoredLibrary.objects.filter(urn=journey.preset.urn)
                .order_by("-version")
                .first()
            )
            if stored_lib and stored_lib.version > journey.preset.version:
                # The upsert mutates the global library-backed Preset row, so
                # gate it behind the same library-write permission `apply()`
                # uses. Without this, any caller with `change_journey` could
                # trigger global library state changes via upgrade.
                if not RoleAssignment.is_access_allowed(
                    user=request.user,
                    perm=Permission.objects.get(codename="add_loadedlibrary"),
                    folder=Folder.get_root_folder(),
                ):
                    return Response(
                        {
                            "detail": "Library upgrade requires permission to load libraries."
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
                from library.utils import upsert_preset_from_stored_library

                upsert_preset_from_stored_library(stored_lib)
                journey.preset.refresh_from_db()
        if journey.preset.version <= journey.applied_version:
            return Response({"detail": "Already up to date."})
        from library.preset_executor import PresetExecutor

        apply_feature_flags = RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_globalsettings"),
            folder=Folder.get_root_folder(),
        )

        executor = PresetExecutor(journey.preset, request.user, request)
        executor.upgrade_journey(journey, apply_feature_flags=apply_feature_flags)
        from core.serializers import PresetJourneyReadSerializer

        return Response(PresetJourneyReadSerializer(journey).data)

    def _compute_stats(self, journey):
        folder = journey.folder
        steps = journey.steps.all()
        total_steps = steps.count()
        completed_steps = steps.filter(
            status__in=[PresetJourneyStep.Status.DONE, PresetJourneyStep.Status.SKIPPED]
        ).count()

        stats = {
            "total_steps": total_steps,
            "completed_steps": completed_steps,
            "progress_percent": (
                round(completed_steps / total_steps * 100) if total_steps > 0 else 0
            ),
            "assets": Asset.objects.filter(folder=folder).count(),
            "risk_scenarios": RiskScenario.objects.filter(
                risk_assessment__folder=folder
            ).count(),
            "applied_controls": AppliedControl.objects.filter(folder=folder).count(),
        }

        # Compliance progress per compliance assessment in object_refs
        compliance_stats = {}
        readable_ca_qs = ComplianceAssessment.objects.all()
        for ref_name, obj_id in (journey.object_refs or {}).items():
            try:
                ca = readable_ca_qs.get(id=obj_id, folder=folder)
                total_ra, assessed_ra = ca._get_progress_counts()
                compliance_stats[ref_name] = {
                    "name": ca.name,
                    "total": total_ra,
                    "assessed": assessed_ra,
                    "percent": (
                        int(assessed_ra / total_ra * 100) if total_ra > 0 else 0
                    ),
                }
            except ComplianceAssessment.DoesNotExist, ValueError:
                continue
        stats["compliance"] = compliance_stats
        return stats


class JourneyStepViewSet(BaseModelViewSet):
    model = PresetJourneyStep
    filterset_fields = ["journey", "status"]
    search_fields = ["title", "description"]


class OrganisationObjectiveViewSet(ExportMixin, BaseModelViewSet):
    model = OrganisationObjective
    export_config = {
        "filename": "objectives_export",
        "fields": {
            "ref_id": {"source": "ref_id", "label": "ref_id"},
            "name": {"source": "name", "label": "name"},
            "description": {"source": "description", "label": "description"},
            "domain": {"source": "folder.name", "label": "domain"},
            "status": {"source": "get_status_display", "label": "status"},
            "health": {"source": "get_health_display", "label": "health"},
            "is_active": {"source": "is_active", "label": "is_active"},
            "start_date": {"source": "start_date", "label": "start_date"},
            "eta": {"source": "eta", "label": "eta"},
            "due_date": {"source": "due_date", "label": "due_date"},
            "closing_date": {"source": "closing_date", "label": "closing_date"},
            "assigned_to": {
                "source": "assigned_to",
                "label": "assigned_to",
                "format": lambda qs: ",".join(str(a) for a in qs.all()),
            },
            "applied_controls": {
                "source": "applied_controls",
                "label": "applied_controls",
                "format": lambda qs: "\n".join(str(c) for c in qs.all()),
            },
            "metrics": {
                "source": "metrics",
                "label": "metrics",
                "format": lambda qs: "\n".join(str(m) for m in qs.all()),
            },
            "observation": {"source": "observation", "label": "observation"},
        },
        "select_related": ["folder"],
        "prefetch_related": ["assigned_to", "applied_controls", "metrics"],
        "wrap_columns": ["name", "description", "applied_controls", "observation"],
    }

    filterset_fields = [
        "folder",
        "status",
        "health",
        "issues",
        "assigned_to",
        "is_active",
        "start_date",
        "eta",
        "due_date",
        "closing_date",
    ]
    search_fields = ["name", "description"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(OrganisationObjective.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get health choices")
    def health(self, request):
        return Response(dict(OrganisationObjective.Health.choices))

    @action(detail=False, name="Get is_active choices")
    def is_active(self, request):
        return Response({"true": str(_("Yes")), "false": str(_("No"))})

    @action(
        detail=True,
        name="Duplicate organisation objective",
        methods=["post"],
        serializer_class=OrganisationObjectiveDuplicateSerializer,
    )
    def duplicate(self, request, pk):
        serializer = OrganisationObjectiveDuplicateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if not RoleAssignment.is_object_accessible(
            request.user, "view", OrganisationObjective, UUID(pk)
        ):
            return Response(
                {"results": "organisation objective not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        new_folder = data["folder"]
        check_folder_add_permission(request.user, new_folder, OrganisationObjective)
        objective = self.get_object()
        duplicate_objective = OrganisationObjective.objects.create(
            name=data["name"],
            description=data["description"],
            folder=new_folder,
            ref_id=None if auto_ref_id_enabled() else objective.ref_id,
            observation=objective.observation,
            status=objective.status,
            health=objective.health,
            is_active=objective.is_active,
            start_date=objective.start_date,
            eta=objective.eta,
            due_date=objective.due_date,
            closing_date=objective.closing_date,
        )
        duplicate_objective.issues.set(objective.issues.all())
        duplicate_objective.assets.set(objective.assets.all())
        duplicate_objective.tasks.set(objective.tasks.all())
        duplicate_objective.assigned_to.set(objective.assigned_to.all())
        duplicate_objective.metrics.set(objective.metrics.all())

        return Response(
            {"results": OrganisationObjectiveReadSerializer(duplicate_objective).data}
        )


class OrganisationIssueViewSet(BaseModelViewSet):
    model = OrganisationIssue

    filterset_fields = [
        "folder",
        "category",
        "origin",
        "status",
        "start_date",
        "expiration_date",
    ]
    search_fields = ["name", "description"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get category choices")
    def category(self, request):
        return Response(dict(OrganisationIssue.Category.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get origin choices")
    def origin(self, request):
        return Response(dict(OrganisationIssue.Origin.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(OrganisationIssue.Status.choices))


class CampaignViewSet(BaseModelViewSet):
    model = Campaign

    filterset_fields = [
        "folder",
        "frameworks",
        "perimeters",
        "entities",
        "status",
        "kind",
    ]
    search_fields = ["name", "description"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder")
            .prefetch_related(
                "frameworks",
                "entities",
                "compliance_assessments",
                # Perimeter.__str__ reads folder.name.
                Prefetch(
                    "perimeters", queryset=Perimeter.objects.select_related("folder")
                ),
            )
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(Campaign.Status.choices))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get kind choices")
    def kind(self, request):
        return Response(dict(Campaign.Kind.choices))

    @action(detail=True, methods=["post"], name="Start the campaign")
    def start(self, request, pk):
        """Move a campaign from wiring to under way.

        Re-running only picks up what is still in draft. The mail goes to a background task.
        """
        if not RoleAssignment.is_object_accessible(
            request.user, "change", Campaign, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        campaign = self.get_object()
        audits = list(ComplianceAssessment.objects.filter(campaign=campaign))
        if not audits:
            return Response(
                {"error": "campaignHasNoAudits"}, status=status.HTTP_400_BAD_REQUEST
            )

        from core.utils import ensure_audit_assignment

        started = 0
        unassigned = []
        with transaction.atomic():
            for audit in audits:
                # Re-check the source first: an assignee added after launch is
                # otherwise unreachable, as nothing else wires an existing audit.
                ensure_audit_assignment(audit)
                drafts = audit.requirement_assignments.filter(
                    status=RequirementAssignment.Status.DRAFT
                )
                if not audit.requirement_assignments.exists():
                    # Still nobody to answer: no perimeter default assignee, or a third
                    # party with no representative. Reported, never silently skipped.
                    unassigned.append(audit.name)
                for assignment in drafts:
                    assignment.status = RequirementAssignment.Status.IN_PROGRESS
                    assignment.save(update_fields=["status"])
                    RequirementAssignmentEvent.objects.create(
                        assignment=assignment,
                        event_type=RequirementAssignment.Status.IN_PROGRESS,
                        event_actor=request.user,
                        folder=assignment.folder,
                    )
                    started += 1
                # Otherwise the audit stays "planned", which the cross-audit report
                # filters out — a started campaign would read as empty.
                if audit.status == ComplianceAssessment.Status.PLANNED:
                    audit.status = ComplianceAssessment.Status.IN_PROGRESS
                    audit.save(update_fields=["status"])

            # For a third party the assessment is the object on screen — the campaign
            # lists those, not the questionnaires behind them — so it has to move too.
            from tprm.models import EntityAssessment

            EntityAssessment.objects.filter(
                compliance_assessment__in=audits,
                status=ComplianceAssessment.Status.PLANNED,
            ).update(status=ComplianceAssessment.Status.IN_PROGRESS)

            # `None`, not just DRAFT: the column is nullable and campaigns created
            # before it had a default carry no status at all.
            if campaign.status in (None, "", Campaign.Status.DRAFT):
                campaign.status = Campaign.Status.IN_PROGRESS
                campaign.save(update_fields=["status"])

        if mailer.mailing_enabled():
            from core.tasks import notify_campaign_assignees

            transaction.on_commit(lambda: notify_campaign_assignees(str(campaign.id)))
            warning = []
        else:
            warning = ["noMailerConfigured"]

        return Response(
            {
                "audits": len(audits),
                "started": started,
                "unassigned": unassigned,
                "warning": warning,
            }
        )

    @action(detail=True, name="Get campaign dashboard")
    def dashboard(self, request, pk):
        """Series and counts the campaign widgets need, in one round trip."""
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Campaign, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        campaign = self.get_object()
        audit_ids = list(
            ComplianceAssessment.objects.filter(campaign=campaign).values_list(
                "id", flat=True
            )
        )
        return Response(
            {
                "trend": self._campaign_trend(audit_ids),
                "assignments": self._campaign_assignments(audit_ids),
            }
        )

    @staticmethod
    def _campaign_trend(audit_ids):
        """Daily campaign completion, weighted by requirement count.

        HistoricalMetric only holds a row for the days an audit changed, so the last
        sample is carried forward.
        """
        if not audit_ids:
            return []
        rows = (
            HistoricalMetric.objects.filter(
                model="ComplianceAssessment", object_id__in=audit_ids
            )
            .order_by("date")
            .values_list("date", "object_id", "data")
        )
        by_date = {}
        for day, object_id, data in rows:
            reqs = (data or {}).get("reqs") or {}
            total = reqs.get("total") or 0
            progress = reqs.get("progress_perc") or 0
            by_date.setdefault(day, {})[object_id] = (total, progress)
        if not by_date:
            return []

        series = []
        last_seen = {}
        day = min(by_date)
        today = date.today()
        while day <= today:
            last_seen.update(by_date.get(day, {}))
            total = sum(t for t, _ in last_seen.values())
            assessed = sum(t * p / 100 for t, p in last_seen.values())
            series.append(
                {
                    "date": day.isoformat(),
                    # round, not int: the reconstruction lands on values like
                    # 57.99999999999999, which truncation would report as 57.
                    "progress": round(assessed / total * 100) if total else 0,
                }
            )
            day += timedelta(days=1)
        return series

    @staticmethod
    def _campaign_assignments(audit_ids):
        if not audit_ids:
            return {"per_status": {}, "flagged": 0, "unassigned": 0}
        per_status = {
            row["status"]: row["count"]
            for row in RequirementAssignment.objects.filter(
                compliance_assessment_id__in=audit_ids
            )
            .values("status")
            .annotate(count=Count("id"))
        }
        flagged = RequirementAssessment.objects.filter(
            compliance_assessment_id__in=audit_ids,
            review_state=RequirementAssessment.ReviewState.CHANGES_REQUESTED,
        ).count()
        # Audits nobody holds. Surfaced so the page can keep offering "start" as the
        # way to wire them once the missing representative or assignee is added.
        unassigned = (
            ComplianceAssessment.objects.filter(id__in=audit_ids)
            .filter(requirement_assignments__isnull=True)
            .count()
        )
        return {"per_status": per_status, "flagged": flagged, "unassigned": unassigned}

    @action(detail=True, name="Get campaign metrics")
    def metrics(self, request, pk):
        if not RoleAssignment.is_object_accessible(
            request.user, "view", Campaign, UUID(pk)
        ):
            return Response(
                {"error": "Permission denied"}, status=status.HTTP_403_FORBIDDEN
            )
        campaign = self.get_object()
        return Response(campaign.metrics())

    @staticmethod
    def _campaign_implementation_groups(campaign, framework):
        if not campaign.selected_implementation_groups:
            return None
        groups = [
            group["value"]
            for group in campaign.selected_implementation_groups
            if group["framework"] == str(framework.id)
        ]
        return groups or None

    def perform_create(self, serializer):
        # One transaction: a campaign that fails halfway through launching would
        # otherwise be left committed with only some of its audits.
        with transaction.atomic():
            super().perform_create(serializer)
            campaign = serializer.instance
            frameworks = campaign.frameworks.all()
            if campaign.kind == Campaign.Kind.THIRD_PARTY:
                self._launch_third_party(campaign, frameworks)
            else:
                self._launch_internal(campaign, frameworks)

    def _launch_internal(self, campaign, frameworks):
        from core.utils import assign_audit_to, build_initial_field_visibility

        for perimeter in campaign.perimeters.all():
            # The perimeter says who answers for it; the campaign just hands them the
            # work. Assignments are created in DRAFT — starting the campaign sends.
            assignees = list(perimeter.default_assignee.all())
            for framework in frameworks:
                compliance_assessment = ComplianceAssessment.objects.create(
                    name=f"{campaign.name} - {perimeter.name} - {framework.name}",
                    campaign=campaign,
                    perimeter=perimeter,
                    framework=framework,
                    folder=perimeter.folder,
                    due_date=campaign.due_date,
                    selected_implementation_groups=self._campaign_implementation_groups(
                        campaign, framework
                    ),
                    field_visibility=build_initial_field_visibility(framework),
                )
                compliance_assessment.create_requirement_assessments()
                if assignees:
                    compliance_assessment.authors.set(assignees)
                    assign_audit_to(compliance_assessment, assignees)

    def _launch_third_party(self, campaign, frameworks):
        from tprm.models import EntityAssessment
        from tprm.services import create_enclave_audit, grant_respondent_access

        for entity in campaign.entities.all():
            for framework in frameworks:
                assessment = EntityAssessment.objects.create(
                    name=f"{campaign.name} - {entity.name} - {framework.name}",
                    folder=campaign.folder,
                    entity=entity,
                    due_date=campaign.due_date,
                )
                audit = create_enclave_audit(
                    assessment,
                    framework,
                    self._campaign_implementation_groups(campaign, framework),
                )
                # The campaign FK lives on the audit, not the assessment.
                audit.campaign = campaign
                audit.save(update_fields=["campaign"])
                # Built by hand rather than through the serializer, so the access the
                # serializer grants has to be granted here too: without it the
                # questionnaire is invisible to the representatives it is addressed to.
                assessment.refresh_from_db()
                grant_respondent_access(assessment)


def _serialize_suggestion_preview(entries: list[dict]) -> list[dict]:
    """Lightweight serialization for the suggest-controls dry-run preview.
    Only emits fields consumed by the modal (id, name, ref_id, reference_control,
    suggestion_status) — avoids the heavy AppliedControlReadSerializer which would
    trigger many extra queries per row."""
    payload = []
    for entry in entries:
        ac = entry["applied_control"]
        ref = ac.reference_control
        payload.append(
            {
                "id": str(ac.id) if ac.pk else None,
                "name": ac.name,
                "ref_id": ac.ref_id,
                "reference_control": (
                    {"id": str(ref.id), "str": str(ref), "name": ref.name}
                    if ref is not None
                    else None
                ),
                "suggestion_status": entry["status"],
            }
        )
    return payload


def _preview_suggestions_for_compliance_assessment(
    compliance_assessment,
    selected_reference_control_ids: list | None = None,
) -> list[dict]:
    """Batched dry-run preview across all RAs of a compliance assessment.
    Avoids N+1 by:
      - prefetching requirement.reference_controls on the RA queryset,
      - issuing a single AppliedControl query covering all (folder, ref_ctrl) keys.
    Returns at most one entry per reference_control, with status priority
    create > reuse > linked."""
    ras = list(
        compliance_assessment.requirement_assessments.select_related(
            "requirement", "folder"
        ).prefetch_related("requirement__reference_controls")
    )

    selected_ids_set = (
        {str(v) for v in selected_reference_control_ids}
        if selected_reference_control_ids is not None
        else None
    )

    ref_ctrls_by_ra: dict = {}
    all_ref_ids: set = set()
    folder_ids: set = set()
    for ra in ras:
        if not compliance_assessment.requirement_matches_selected_groups(
            ra.requirement
        ):
            continue
        ref_ctrls = list(ra.requirement.reference_controls.all())
        if selected_ids_set is not None:
            ref_ctrls = [rc for rc in ref_ctrls if str(rc.id) in selected_ids_set]
        if not ref_ctrls:
            continue
        ref_ctrls_by_ra[ra.id] = (ra, ref_ctrls)
        all_ref_ids.update(rc.id for rc in ref_ctrls)
        folder_ids.add(ra.folder_id)

    ac_by_key: dict = {}
    linked_ac_by_ra_key: dict = {}
    if all_ref_ids and folder_ids:
        ac_qs = (
            AppliedControl.objects.filter(
                folder_id__in=folder_ids,
                reference_control_id__in=all_ref_ids,
            )
            .select_related("reference_control")
            .prefetch_related("requirement_assessments")
        )
        for ac in ac_qs:
            key = (ac.folder_id, ac.reference_control_id, ac.category)
            ac_by_key.setdefault(key, ac)
            for linked_ra in ac.requirement_assessments.all():
                # Track the actually-linked AC per (RA, key), not just first seen.
                linked_ac_by_ra_key[(linked_ra.id, *key)] = ac

    status_priority = {"create": 0, "reuse": 1, "linked": 2}
    best: dict = {}
    for ra_id, (ra, ref_ctrls) in ref_ctrls_by_ra.items():
        for rc in ref_ctrls:
            key = (ra.folder_id, rc.id, rc.category)
            linked_ac = linked_ac_by_ra_key.get((ra_id, *key))
            if linked_ac is not None:
                status_ = "linked"
                ac = linked_ac
            elif key in ac_by_key:
                status_ = "reuse"
                ac = ac_by_key[key]
            else:
                status_ = "create"
                ac = AppliedControl(
                    folder=ra.folder,
                    reference_control=rc,
                    category=rc.category,
                    name=rc.get_name_translated or rc.ref_id,
                    ref_id=rc.ref_id,
                    description=rc.get_description_translated,
                )
            dedupe_key = str(rc.id)
            current = best.get(dedupe_key)
            if (
                current is None
                or status_priority[status_] < status_priority[current["status"]]
            ):
                best[dedupe_key] = {"applied_control": ac, "status": status_}
    return list(best.values())


class ComplianceAssessmentFilterSet(GenericFilterSet):
    is_tprm = df.BooleanFilter(method="filter_is_tprm", label="Third-party audit")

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


def requirement_assessments_payload(view, requirement_assessments, viewer_role) -> list:
    """Requirement assessments as the `requirements_list` actions return them: the
    read data, with the related objects the user cannot view masked as in the list
    endpoint. `linked_ids` holds the ids of every linked object, hidden ones
    included, for the link fields this viewer reads: an editor sends them back to
    keep the links it cannot show."""
    serializer = RequirementAssessmentReadSerializer(
        requirement_assessments, many=True, context={"viewer_role": viewer_role}
    )
    data = serializer.data
    field_models = view._get_fieldsrelated_map(serializer, model=RequirementAssessment)
    for item in data:
        item["linked_ids"] = {
            name: [str(link["id"]) for link in item[name]]
            for name in field_models
            if isinstance(item.get(name), list)
        }
    allowed_ids = view._get_accessible_ids_map(set(field_models.values()))
    return view._filter_related_fields(data, field_models, allowed_ids)


class RespondentActionGuardMixin:
    """Detail actions scoped to a respondent's own rows and visible fields are
    listed in RESPONDENT_ACTIONS. Any other one, added later included, reads or
    writes the whole audit: respondents get 403."""

    RESPONDENT_ACTIONS = frozenset({"object"})
    # Path from ComplianceAssessment to this viewset's model.
    audit_lookup = "pk"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.action in self.RESPONDENT_ACTIONS or not any(
            a.detail and a.__name__ == self.action for a in self.get_extra_actions()
        ):
            return
        try:
            audit = ComplianceAssessment.objects.filter(
                **{self.audit_lookup: kwargs.get("pk")}
            ).first()
        except ValueError, ValidationError:
            return
        if audit and audit_reader_role(request.user, audit) == "respondent":
            raise PermissionDenied


class ComplianceAssessmentViewSet(
    RespondentActionGuardMixin, XRaysMixin, BaseModelViewSet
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
            "threats_metrics",
            "tree",
            "word_report",
            "xlsx",
        }
    )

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
                Prefetch(
                    "validationflow_set",
                    queryset=ValidationFlow.objects.select_related(
                        "approver"
                    ).prefetch_related("events"),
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
        data = []
        for dest_urn in sorted(
            [
                p[-1]
                for p in engine.all_paths_from(
                    source_urn=audit.framework.urn, max_depth=max_depth
                )
            ]
        ):
            best_results, _ = engine.best_mapping_inferences(
                audit_from_results,
                audit.framework.urn,
                dest_urn,
                max_depth=max_depth,
            )
            if best_results:
                framework = Framework.objects.filter(urn=dest_urn).first()
                if framework and str(framework) not in str(data):
                    assessable_urns = set(
                        framework.requirement_nodes.filter(assessable=True).values_list(
                            "urn", flat=True
                        )
                    )
                    data.append(
                        {
                            "id": framework.id,
                            "str": str(framework),
                            "results": engine.summary_results(
                                best_results, filter_urns=assessable_urns
                            ),
                            "assessable_requirements_count": len(assessable_urns),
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
                    req_node.get_annotation_translated,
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
        show_documentation_score = export_shows_documentation_score(request.user, audit)
        requirement_assessments, _hidden = scoped_requirement_assessments(
            audit, request.user
        )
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
                "annotation": escape_excel_formula(req_node.get_annotation_translated),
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

            if show_documentation_score:
                # Last, and read by no import: it is computed from the two
                # scores, which are the ones to edit.
                entry["maturity_score"] = export_documentation_and_maturity(audit, req)[
                    1
                ]

            entries.append(entry)

        df = pd.DataFrame(entries)
        buffer = io.BytesIO()

        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False)
            worksheet = writer.sheets["Sheet1"]

            wrap_columns = [
                "name",
                "description",
                "typical_evidence",
                "annotation",
                "observations",
                "answers",
            ]
            wrap_indices = [
                df.columns.get_loc(col) + 1 for col in wrap_columns if col in df.columns
            ]

            for col_idx in wrap_indices:
                for row_idx in range(2, len(df) + 2):
                    cell = worksheet.cell(row=row_idx, column=col_idx)
                    cell.alignment = Alignment(wrap_text=True)

            for idx, col in enumerate(df.columns):
                column_width = 40
                if col in wrap_columns:
                    column_width = 60
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=idx + 1).column_letter
                ].width = column_width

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
                elif isinstance(e, DocxTemplateError):
                    failure = {"error": "invalidCustomWordTemplate", "detail": str(e)}
                else:
                    failure = {"error": "customWordTemplateFailed"}
                return Response(failure, status=status.HTTP_400_BAD_REQUEST)
        else:
            core_templates = Path(__file__).resolve().parent / "templates" / "core"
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

        profile = request.query_params.get("profile", "full")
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
                    pdf = render_pdf(template, payload, images=images, source=f.read())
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
            pdf = render_pdf(template, payload, images=images)

        response = HttpResponse(pdf, content_type="application/pdf")
        safe_name = slugify(audit.name) or "audit"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_{profile}.pdf"'
        )
        return response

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

        if not instance.requirement_assignments.exists():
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
        create_applied_controls = serializer.validated_data.pop(
            "create_applied_controls_from_suggestions", False
        )
        reset_status = serializer.validated_data.pop("reset_status", False)

        with transaction.atomic():
            instance: ComplianceAssessment = serializer.save()
            instance.create_requirement_assessments(baseline, reset_status=reset_status)

            if baseline and baseline.framework != instance.framework:
                # Built here rather than above: it reads the whole mapping
                # graph, and most audits are created without a baseline.
                from core.mappings.engine import MappingEngine

                engine = MappingEngine()

                source_urn = baseline.framework.urn
                audit_from_results = engine.load_audit_fields(baseline)
                dest_urn = serializer.validated_data["framework"].urn
                max_depth = get_mapping_max_depth()

                best_results, _ = engine.best_mapping_inferences(
                    audit_from_results,
                    source_urn,
                    dest_urn,
                    max_depth,
                    target_range=(instance.min_score, instance.max_score),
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

        risk_assessment_names = []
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

            risk_assessment_names = list(
                RiskAssessment.objects.filter(id__in=risk_assessment_ids).values_list(
                    "name", flat=True
                )
            )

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

        if request.query_params.get("export") == "xlsx":
            lang = request.user.preferences.get("lang") or "en"
            rows = soa_rows(tree, lang)
            return create_xlsx_response(
                rows,
                f"soa_{slugify(compliance_assessment.name) or 'audit'}.xlsx",
                wrap_columns=list(rows[0])[1:] if rows else [],
            )

        return Response(
            {
                "tree": tree,
                "additional_controls": additional_controls,
                "metadata": {
                    "compliance_assessment": {
                        "id": str(compliance_assessment.id),
                        "name": compliance_assessment.name,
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

        requirement_assessments = requirement_assessments_payload(
            self, requirement_assessments_objects, viewer_role
        )
        requirements = RequirementNodeReadSerializer(
            requirements_objects, many=True
        ).data
        requirements_list = {
            "requirements": requirements,
            "requirement_assessments": requirement_assessments,
            "viewer_role": viewer_role,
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
                compliance_assessment
            )
            zip_name = f"{sanitize_filename(compliance_assessment.name)}-{sanitize_filename(compliance_assessment.framework.name)}-{datetime.now():%Y-%m-%d-%H-%M}.zip"

            # Create temporary file that will be automatically deleted
            temp_file = tempfile.NamedTemporaryFile(delete=True, suffix=".zip")

            try:
                with zipfile.ZipFile(temp_file, "w") as zipf:
                    for evidence in evidences:
                        # last_revision re-queries; omit one file rather than abort.
                        entry_name = archive_names.get(evidence.id)
                        revision = evidence.last_revision
                        if not entry_name or not revision or not revision.attachment:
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
                            continue
                        zipf.writestr(f"evidences/{entry_name}", content)
                    zipf.writestr("index.html", index_content)

                # Seek to beginning for reading
                temp_file.seek(0)

                # Create response - FileResponse will handle closing the temp_file
                response = FileResponse(
                    temp_file, as_attachment=True, filename=zip_name
                )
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

            actor_names = ", ".join(str(a) for a in assignment.actor.all())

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
                    "progress_percent": progress_percent,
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
        ) = compute_map_from_merge(target_audit, source_audit)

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
        ) = compute_map_from_merge(target_audit, source_audit)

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
        compliance_assessment = ComplianceAssessment.objects.get(id=pk)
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
            AppliedControlReadSerializer(chain.from_iterable(controls), many=True).data,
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
            }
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
        requirement_assessment = RequirementAssessment.objects.get(id=pk)
        dry_run = str(request.query_params.get("dry_run", "false")).lower() in {
            "true",
            "1",
            "yes",
        }
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_appliedcontrol"),
            folder=requirement_assessment.folder,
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
            preview = requirement_assessment.preview_suggested_applied_controls(
                selected_reference_control_ids=selected_reference_control_ids,
            )
            return Response(
                _serialize_suggestion_preview(preview),
                status=status.HTTP_200_OK,
            )
        controls = requirement_assessment.create_applied_controls_from_suggestions(
            dry_run=dry_run,
            selected_reference_control_ids=selected_reference_control_ids,
        )
        return Response(
            AppliedControlReadSerializer(controls, many=True).data,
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


# NOTE: Important functions/classes from old views.py, to be reviewed


def build_evidence_archive_names(evidences: Sequence[Evidence]) -> dict:
    """Zip entry name per evidence, unique within one archive.

    Computed once for both the template and the zip writer: a divergence is a dead link.
    """
    names = {}
    taken = set()
    for evidence in sorted(evidences, key=lambda e: str(e.id)):
        revision = evidence.last_revision
        if not revision or not revision.attachment:
            continue
        # Never trusted: an unsanitized row would be a traversal-capable zip entry.
        base = sanitize_file_name(revision.filename() or "") or "file"
        stem, extension = os.path.splitext(base)
        candidate, counter = base, 1
        # Case-insensitive: the archive is often extracted on Windows or macOS.
        while candidate.lower() in taken:
            counter += 1
            candidate = f"{stem} ({counter}){extension}"
        taken.add(candidate.lower())
        names[evidence.id] = candidate
    return names


def generate_html(
    compliance_assessment: ComplianceAssessment,
) -> Tuple[str, list[Evidence], dict]:
    selected_evidences = []

    requirement_nodes = (
        RequirementNode.objects.filter(framework=compliance_assessment.framework)
        .order_by("order_id")
        .prefetch_related("questions__choices")
    )

    assessments = (
        RequirementAssessment.objects.filter(
            compliance_assessment=compliance_assessment,
        )
        .select_related("requirement")
        .prefetch_related(
            "answers__question",
            "answers__selected_choices",
        )
    )

    implementation_groups = compliance_assessment.selected_implementation_groups
    graph = get_sorted_requirement_nodes(
        list(requirement_nodes),
        list(assessments),
        compliance_assessment.max_score
        if compliance_assessment.max_score is not None
        else compliance_assessment.framework.max_score,
        compliance_assessment.min_score
        if compliance_assessment.min_score is not None
        else compliance_assessment.framework.min_score,
    )
    graph = filter_graph_by_implementation_groups(graph, implementation_groups)
    annotate_tree_with_aggregated_scores(graph, compliance_assessment)
    flattened_graph = flatten_dict(graph)

    requirement_nodes = requirement_nodes.filter(urn__in=flattened_graph.values())
    assessments = assessments.filter(requirement__urn__in=flattened_graph.values())

    node_per_urn = {r.urn: r for r in requirement_nodes}
    ancestors = {}
    for a in assessments:
        ancestors[a] = set()
        req = a.requirement
        while req:
            ancestors[a].add(req)
            p = req.parent_urn
            req = None if not (p) else node_per_urn[p]

    # Pre-fetch all assessments, answers, and questions to avoid N+1 queries
    # in the recursive traversal.
    assessments_prefetched = assessments.select_related("requirement").prefetch_related(
        "answers__question",
        "answers__selected_choices",
        "evidences",
        "applied_controls__evidences",
    )
    assessment_by_urn = {a.requirement.urn: a for a in assessments_prefetched}

    # Pre-build answers and questions dicts keyed by requirement URN
    answers_dict_by_urn = {}
    for a in assessments_prefetched:
        answers_dict_by_urn[a.requirement.urn] = build_answers_dict(a.answers.all())

    questions_dict_by_urn = {}
    # requirement_nodes is already evaluated (node_per_urn) with questions__choices
    # prefetched; calling prefetch_related() again would clone and re-run it.
    for node in requirement_nodes:
        # A question hidden by an unsatisfied depends_on does not apply here, so
        # the report must not list it as unanswered.
        qd = visible_questions(
            node.get_questions_translated, answers_dict_by_urn.get(node.urn, {})
        )
        if qd:
            questions_dict_by_urn[node.urn] = qd

    def sorted_by_name[T: NameDescriptionMixin](objects: Iterable[T]) -> list[T]:
        """Return `objects` sorted by name, so two exports of the same audit match.

        Sorted in Python rather than with `order_by` to keep the prefetch.
        """
        return sorted(objects, key=lambda obj: obj.name.casefold())

    toc = []

    def generate_data_rec(requirement_node: RequirementNode, depth: int = 0):
        selected_evidences = []
        toc_entry = {
            "node": requirement_node,
            "label": requirement_node.display_short
            or render_markdown_as_text(requirement_node.get_description_translated),
            "depth": depth,
            "assessment": None,
            "controls_count": 0,
            "evidences_count": 0,
        }
        toc.append(toc_entry)
        children_nodes = [
            req for req in requirement_nodes if req.parent_urn == requirement_node.urn
        ]

        node_data = {
            "requirement_node": requirement_node,
            "children": [],
            "assessments": None,
            "bar_graph": None,
            "direct_evidences": [],
            "applied_controls": [],
            "result": "",
            "status": "",
            "heading_level": min(depth + 2, 4),
            "title": toc_entry["label"],
        }

        node_data["bar_graph"] = bool(children_nodes) and depth < 2

        if requirement_node.assessable:
            assessment = assessment_by_urn.get(requirement_node.urn)

            if assessment:
                toc_entry["assessment"] = assessment
                node_data["assessments"] = assessment
                node_data["answers_dict"] = answers_dict_by_urn.get(
                    requirement_node.urn, {}
                )
                node_data["questions_dict"] = questions_dict_by_urn.get(
                    requirement_node.urn, {}
                )
                node_data["result"] = assessment.get_result_display()
                node_data["status"] = assessment.get_status_display()
                direct_evidences = sorted_by_name(assessment.evidences.all())
                if direct_evidences:
                    selected_evidences += direct_evidences
                    node_data["direct_evidences"] = direct_evidences

                measures = sorted_by_name(assessment.applied_controls.all())
                if measures:
                    applied_controls = []
                    for measure in measures:
                        evidences = sorted_by_name(measure.evidences.all())
                        applied_controls.append(
                            {
                                "measure": measure,
                                "evidences": evidences,
                            }
                        )
                        selected_evidences += evidences
                    node_data["applied_controls"] = applied_controls

                toc_entry["controls_count"] = len(measures)
                toc_entry["evidences_count"] = len(
                    set(direct_evidences).union(
                        *(
                            control["evidences"]
                            for control in node_data["applied_controls"]
                        )
                    )
                )

        for child_node in children_nodes:
            child_data, child_evidences = generate_data_rec(child_node, depth + 1)
            node_data["children"].append(child_data)
            selected_evidences += child_evidences

        return node_data, selected_evidences

    top_level_nodes = [req for req in requirement_nodes if not req.parent_urn]
    update_translations_in_object(top_level_nodes)
    top_level_nodes_data = []
    for requirement_node in top_level_nodes:
        node_data, node_evidences = generate_data_rec(requirement_node)
        top_level_nodes_data.append(node_data)
        selected_evidences += node_evidences

    evidences = list(set(selected_evidences))
    archive_names = build_evidence_archive_names(evidences)
    for evidence in evidences:
        if evidence.id in archive_names and not default_storage.exists(
            evidence.last_revision.attachment.name
        ):
            del archive_names[evidence.id]

    data = {
        "compliance_assessment": compliance_assessment,
        "top_level_nodes": top_level_nodes_data,
        "toc": toc,
        "assessments": assessments,
        "ancestors": ancestors,
        "archive_names": archive_names,
    }

    return render_to_string("core/audit_report.html", data), evidences, archive_names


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
        CustomFieldSearchFilter if b is filters.SearchFilter else b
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
                Prefetch(
                    "validationflow_set",
                    queryset=ValidationFlow.objects.select_related(
                        "approver"
                    ).prefetch_related("events"),
                ),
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


class FindingsAssessmentViewSet(BaseModelViewSet):
    model = FindingsAssessment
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

    @action(detail=True, methods=["get"], name="Findings Assessment as PDF")
    def pdf(self, request, pk):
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
            .select_related("folder")
            .prefetch_related("applied_controls", "evidences", actor_prefetch("owner"))
            .order_by("ref_id")
        )
        lang = request.user.preferences.get("lang") or "en"
        payload = findings_assessment_context(
            findings_assessment,
            findings,
            lang,
            tz=get_report_timezone(),
            readable=ViewableFilter(request.user).allows,
        )
        response = HttpResponse(
            render_pdf(localized_template("findings_report", lang), payload),
            content_type="application/pdf",
        )
        safe_name = slugify(findings_assessment.name) or "findings_assessment"
        response["Content-Disposition"] = (
            f'attachment; filename="{safe_name}_findings.pdf"'
        )
        return response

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


class FindingViewSet(ExportMixin, BaseModelViewSet):
    model = Finding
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

        if incident.owners.exists():
            md_content += f"- **Owners**: {', '.join([str(actor) for actor in incident.owners.all()])}\n"

        if incident.entities.exists():
            md_content += f"- **Related Entities**: {', '.join([entity.name for entity in incident.entities.all()])}\n"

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
        if incident.assets.exists():
            md_content += "## Affected Assets\n\n"
            md_content += "| Name | Type |\n"
            md_content += "|------|------|\n"
            for asset in incident.assets.all():
                md_content += f"| {asset.name} | {asset.get_type_display()} |\n"
            md_content += "\n"

        # Related Threats
        if incident.threats.exists():
            md_content += "## Related Threats\n\n"
            md_content += "| Name | Reference ID |\n"
            md_content += "|------|------|\n"
            for threat in incident.threats.all():
                md_content += f"| {threat.name} | {threat.ref_id or 'N/A'} |\n"
            md_content += "\n"

        # Timeline
        if timeline_entries:
            md_content += "## Timeline\n\n"
            md_content += "*Events are listed in chronological order*\n\n"

            for entry in timeline_entries:
                md_content += f"### {format_report_timestamp(entry.timestamp, tz)} - {entry.entry}\n\n"
                md_content += f"**Type**: {entry.get_entry_type_display()}\n\n"

                if entry.author:
                    md_content += f"**Author**: {str(entry.author)}\n\n"

                if entry.observation:
                    md_content += f"**Observation**: {entry.observation}\n\n"

                if entry.evidences.exists():
                    md_content += "**Associated Evidence**:\n"
                    for evidence in entry.evidences.all():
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


def _next_occurrence_status(today):
    """Status the next-occurrence column shows: a one-time task's only node whatever
    its date, a recurring task's first node from today on."""
    return Case(
        When(
            is_recurrent=False,
            then=Subquery(
                TaskNode.objects.filter(task_template=OuterRef("pk"))
                .order_by("due_date")
                .values("status")[:1]
            ),
        ),
        When(
            is_recurrent=True,
            then=Subquery(
                TaskNode.objects.filter(
                    task_template=OuterRef("pk"), due_date__gte=today
                )
                .order_by("due_date")
                .values("status")[:1]
            ),
        ),
        default=Value(None),
        output_field=models.CharField(),
    )


def _last_occurrence_status(today):
    return Subquery(
        TaskNode.objects.filter(task_template=OuterRef("pk"), due_date__lt=today)
        .order_by("-due_date")
        .values("status")[:1]
    )


class TaskTemplateFilter(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())

    # A task can hang off the binder itself or off one of its findings; the action plan
    # wants both, the way the applied-control filter walks findings back to the binder.
    findings_assessments = df.ModelMultipleChoiceFilter(
        method="filter_findings_assessments",
        queryset=FindingsAssessment.objects.all(),
        label="Findings assessments",
    )

    def filter_findings_assessments(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(
            Q(findings_assessment__in=value)
            | Q(findings__findings_assessment__in=value)
        ).distinct()

    # A task reaches an audit three ways — on the audit, on a requirement assessment,
    # or on a finding raised from one — and the action plan must walk all three.
    compliance_assessments = df.ModelMultipleChoiceFilter(
        method="filter_compliance_assessments",
        queryset=ComplianceAssessment.objects.all(),
        label="Compliance assessments",
    )

    def filter_compliance_assessments(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(
            Q(compliance_assessments__in=value)
            | Q(requirement_assessments__compliance_assessment__in=value)
            | Q(findings__requirement_assessment__compliance_assessment__in=value)
        ).distinct()

    next_occurrence_status = df.MultipleChoiceFilter(
        choices=TaskNode.TASK_STATUS_CHOICES, method="filter_next_occurrence_status"
    )
    last_occurrence_status = df.MultipleChoiceFilter(
        choices=TaskNode.TASK_STATUS_CHOICES, method="filter_last_occurrence_status"
    )
    # An occurrence of an enabled task past its due date that nobody closed. The start
    # date says nothing about this: a recurring series always started in the past.
    overdue = df.BooleanFilter(method="filter_overdue", label="Overdue")

    class Meta:
        model = TaskTemplate
        fields = [
            "name",
            "assigned_to",
            "is_recurrent",
            "enabled",
            "applied_controls",
            "last_occurrence_status",
            "next_occurrence_status",
            "evidences",
            "objectives",
            "incidents",
            "findings",
            "vulnerabilities",
            "requirement_assessments",
            "filtering_labels",
            "task_date",
        ]

    def filter_last_occurrence_status(self, queryset, name, values):
        # The column leaves one-time tasks blank, so the filter must not match them.
        return (
            queryset.filter(is_recurrent=True)
            .alias(_last_status=_last_occurrence_status(timezone.localdate()))
            .filter(_last_status__in=values)
        )

    def filter_next_occurrence_status(self, queryset, name, values):
        return queryset.alias(
            _next_status=_next_occurrence_status(timezone.localdate())
        ).filter(_next_status__in=values)

    def filter_overdue(self, queryset, name, value):
        if value is None:
            return queryset
        # A disabled task is never late, as the overdue email skips it too.
        late = Q(enabled=True) & Exists(
            TaskNode.objects.filter(
                task_template=OuterRef("pk"),
                due_date__lt=timezone.localdate(),
                status__in=TaskNode.OPEN_STATUSES,
            )
        )
        return queryset.filter(late if value else ~late)


def _bucket_by_date(due, today):
    """Same buckets as the applied-control analytics, so the two pages read alike."""
    if due is None:
        return "no_eta"
    if due < today:
        return "overdue"
    if due <= today + timedelta(days=30):
        return "due_30d"
    if due <= today + timedelta(days=90):
        return "due_90d"
    return "later"


def _due_bucket(task, node, overdue, today):
    """A date alone does not make a task late: a finished one-time task is closed,
    and a past date with nothing open behind it (a series with no upcoming
    occurrence, say) has no due date left to report. A disabled task is closed
    whatever its occurrences say: the deadline emails skip it too."""
    if not task.enabled:
        return "closed"
    if overdue:
        return "overdue"
    if not task.is_recurrent and node and node.status not in TaskNode.OPEN_STATUSES:
        return "closed"
    due = node.due_date if node else task.task_date
    if due is not None and due < today:
        return "no_eta"
    return _bucket_by_date(due, today)


# Actions that serialize whole templates and so need the related columns resolved
# in the queryset rather than per row.
READ_HEAVY_ACTIONS = frozenset({"list", "retrieve", "yearly_review"})


class TaskTemplateViewSet(CommitmentActionsMixin, ExportMixin, BaseModelViewSet):
    model = TaskTemplate

    filterset_fields = [
        "assigned_to",
        "is_recurrent",
        "enabled",
        "folder",
        "applied_controls",
        "evidences",
        "filtering_labels",
    ]
    search_fields = ["ref_id", "name"]
    filterset_class = TaskTemplateFilter

    @action(detail=False, methods=["get"], name="Get task analytics")
    def analytics(self, request):
        """Aggregates over the filtered task queryset."""
        queryset = self.filter_queryset(self.get_queryset())
        # `str(actor)` resolves a OneToOne hop, so the actor prefetch has to join the
        # target in; `commitments` is already prefetched by get_queryset.
        tasks = list(
            queryset.select_related("folder").prefetch_related(
                actor_prefetch("assigned_to")
            )
        )
        today = timezone.localdate()

        # One query for every occurrence, grouped in python: the serializer's
        # per-template lookup would be a query per row. Same rule as
        # `get_next_occurrence_status`, so the chart and the column agree.
        recurrent_ids = {t.id for t in tasks if t.is_recurrent}
        next_node_by_template: dict = {}
        # Same rule as the list's `overdue` filter: an open occurrence past due.
        overdue_ids: set = set()
        for node in (
            TaskNode.objects.filter(task_template__in=[t.id for t in tasks])
            .order_by("due_date")
            .only("task_template_id", "status", "due_date")
        ):
            if (
                node.due_date is not None
                and node.due_date < today
                and node.status in TaskNode.OPEN_STATUSES
            ):
                overdue_ids.add(node.task_template_id)
            if node.task_template_id in recurrent_ids and (
                node.due_date is None or node.due_date < today
            ):
                continue
            next_node_by_template.setdefault(node.task_template_id, node)

        by_status: dict = {}
        due_buckets = {
            key: {"key": key, "count": 0}
            for key in ("overdue", "due_30d", "due_90d", "later", "no_eta", "closed")
        }
        assignee_counts: dict = {}
        folder_counts: dict = {}
        recurrence = {"one_time": 0, "recurrent": 0}
        commitment_states: dict = {}
        slipped = breached = 0
        commitment_enabled = ff_is_enabled("commitment_management")
        allowed_actor_ids = viewable_actor_ids(request.user)

        for task in tasks:
            node = next_node_by_template.get(task.id)

            status = (node.status if node else None) or "_unset"
            entry = by_status.setdefault(status, {"key": status, "count": 0})
            entry["count"] += 1

            bucket_key = _due_bucket(task, node, task.id in overdue_ids, today)
            due_buckets[bucket_key]["count"] += 1

            recurrence["recurrent" if task.is_recurrent else "one_time"] += 1

            # Key by folder_id so two domains sharing a name stay separate.
            folder_key = str(task.folder_id)
            bucket = folder_counts.setdefault(
                folder_key,
                {
                    "key": folder_key,
                    "label": task.folder.name,
                    "count": 0,
                    "status_breakdown": {},
                },
            )
            bucket["count"] += 1
            segment = bucket["status_breakdown"].setdefault(
                status, {"key": status, "count": 0}
            )
            segment["count"] += 1

            for actor in task.assigned_to.all():
                actor_key, label = actor_bucket_identity(actor, allowed_actor_ids)
                bucket = assignee_counts.setdefault(
                    actor_key,
                    {
                        "key": actor_key,
                        "label": label,
                        "count": 0,
                        "status_breakdown": {},
                    },
                )
                bucket["count"] += 1
                segment = bucket["status_breakdown"].setdefault(
                    status, {"key": status, "count": 0}
                )
                segment["count"] += 1

            if commitment_enabled and not task.is_recurrent:
                state = task.commitment_state or "--"
                bucket = commitment_states.setdefault(state, {"key": state, "count": 0})
                bucket["count"] += 1
                if task.commitment_has_slipped:
                    slipped += 1
                if task.commitment_is_breached:
                    breached += 1

        def top_buckets(counts: dict, limit: int = 10) -> list:
            """Top buckets by count, each with its status_breakdown flattened.

            The order is fixed server-side so the charts stay stable across
            reloads, as top_owners does for applied controls.
            """
            buckets = sorted(counts.values(), key=lambda b: -b["count"])[:limit]
            for bucket in buckets:
                bucket["status_breakdown"] = sorted(
                    bucket["status_breakdown"].values(), key=lambda b: -b["count"]
                )
            return buckets

        by_assignee = top_buckets(assignee_counts)

        payload = {
            "count": len(tasks),
            "by_status": sorted(by_status.values(), key=lambda b: -b["count"]),
            "due_buckets": list(due_buckets.values()),
            "by_assignee": by_assignee,
            "by_folder": top_buckets(folder_counts),
            "unassigned": sum(1 for t in tasks if not t.assigned_to.all()),
            "recurrence": recurrence,
        }
        if commitment_enabled:
            payload["commitment"] = {
                "by_state": sorted(
                    commitment_states.values(), key=lambda b: -b["count"]
                ),
                "slipped": slipped,
                "breached": breached,
            }
        return Response(payload)

    export_config = {
        "filename": "task_templates",
        "select_related": ["folder"],
        "prefetch_related": [
            "assigned_to",
            "evidences",
            "applied_controls",
            "compliance_assessments",
            "risk_assessments",
            "assets",
            "findings_assessment",
            "filtering_labels",
        ],
        "fields": {
            "ref_id": {"source": "ref_id", "label": "ref_id", "escape": True},
            "name": {"source": "name", "label": "name", "escape": True},
            "description": {
                "source": "description",
                "label": "description",
                "escape": True,
            },
            "folder": {"source": "folder.name", "label": "folder", "escape": True},
            "is_recurrent": {
                "source": "is_recurrent",
                "label": "is_recurrent",
                "format": lambda x: "Yes" if x else "No",
            },
            "task_date": {
                "source": "task_date",
                "label": "task_date",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "schedule_frequency": {
                "source": "schedule",
                "label": "schedule_frequency",
                "format": lambda s: s.get("frequency", "") if s else "",
            },
            "schedule_interval": {
                "source": "schedule",
                "label": "schedule_interval",
                "format": lambda s: str(s.get("interval", "")) if s else "",
            },
            "schedule_days_of_week": {
                "source": "schedule",
                "label": "schedule_days_of_week",
                "format": lambda s: (
                    ",".join(str(d) for d in s.get("days_of_week", [])) if s else ""
                ),
            },
            "schedule_weeks_of_month": {
                "source": "schedule",
                "label": "schedule_weeks_of_month",
                "format": lambda s: (
                    ",".join(str(d) for d in s.get("weeks_of_month", [])) if s else ""
                ),
            },
            "schedule_months_of_year": {
                "source": "schedule",
                "label": "schedule_months_of_year",
                "format": lambda s: (
                    ",".join(str(d) for d in s.get("months_of_year", [])) if s else ""
                ),
            },
            "schedule_end_date": {
                "source": "schedule",
                "label": "schedule_end_date",
                "format": lambda s: s.get("end_date", "") if s else "",
            },
            "schedule_occurrences": {
                "source": "schedule",
                "label": "schedule_occurrences",
                "format": lambda s: str(s.get("occurrences", "")) if s else "",
            },
            "schedule_overdue_behavior": {
                "source": "schedule",
                "label": "schedule_overdue_behavior",
                "format": lambda s: s.get("overdue_behavior", "") if s else "",
            },
            "next_occurrence": {
                "source": "get_next_occurrence",
                "label": "next_occurrence",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "next_occurrence_status": {
                "source": "get_next_occurrence_status",
                "label": "next_occurrence_status",
            },
            "enabled": {
                "source": "enabled",
                "label": "enabled",
                "format": lambda x: "Yes" if x else "No",
            },
            "assigned_to": {
                "source": "assigned_to.all",
                "label": "assigned_to",
                "format": lambda actors: (
                    ", ".join([str(a) for a in actors]) if actors else ""
                ),
            },
            "assets": {
                "source": "assets.all",
                "label": "assets",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "applied_controls": {
                "source": "applied_controls.all",
                "label": "applied_controls",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "evidences": {
                "source": "evidences.all",
                "label": "evidences",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(item.name) for item in items)
                    if items
                    else ""
                ),
            },
            "compliance_assessments": {
                "source": "compliance_assessments.all",
                "label": "compliance_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "risk_assessments": {
                "source": "risk_assessments.all",
                "label": "risk_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "findings_assessment": {
                "source": "findings_assessment.all",
                "label": "findings_assessment",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "link": {"source": "link", "label": "link", "escape": True},
            "labels": {
                "source": "filtering_labels",
                "label": "labels",
                "format": lambda qs: ",".join(
                    escape_excel_formula(o.label) for o in qs.all()
                ),
            },
        },
        "wrap_columns": ["name", "description"],
        "task_node_fields": {
            "due_date": {
                "source": "due_date",
                "label": "due_date",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "scheduled_date": {
                "source": "scheduled_date",
                "label": "scheduled_date",
                "format": lambda x: x.strftime("%Y-%m-%d") if x else "",
            },
            "status": {"source": "status", "label": "status"},
            "observation": {
                "source": "observation",
                "label": "observation",
                "escape": True,
            },
            "assigned_to": {
                "source": "task_template.assigned_to.all",
                "label": "assigned_to",
                "format": lambda actors: (
                    ", ".join([str(a) for a in actors]) if actors else ""
                ),
            },
            "expected_evidence": {
                "source": "task_template.evidences.all",
                "label": "expected_evidence",
                # Note: Formatting with done/pending status is handled specially in export_tasks_xlsx
                "format": lambda items: (
                    ", ".join([item.name for item in items]) if items else ""
                ),
            },
            # "evidences": {
            #     "source": "evidences.all",
            #     "label": "evidences",
            #     "format": lambda items: ", ".join([item.name for item in items])
            #     if items
            #     else "",
            # },
            "assets": {
                "source": "task_template.assets.all",
                "label": "assets",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "applied_controls": {
                "source": "task_template.applied_controls.all",
                "label": "applied_controls",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "compliance_assessments": {
                "source": "task_template.compliance_assessments.all",
                "label": "compliance_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "risk_assessments": {
                "source": "task_template.risk_assessments.all",
                "label": "risk_assessments",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "findings_assessment": {
                "source": "task_template.findings_assessment.all",
                "label": "findings_assessment",
                "format": lambda items: (
                    ", ".join(escape_excel_formula(str(item)) for item in items)
                    if items
                    else ""
                ),
            },
            "labels": {
                "source": "task_template.filtering_labels",
                "label": "labels",
                "format": lambda qs: (
                    ",".join(escape_excel_formula(o.label) for o in qs.all())
                    if qs
                    else ""
                ),
            },
        },
    }

    def get_queryset(self):
        qs = super().get_queryset().select_related("folder")
        if self.action in READ_HEAVY_ACTIONS:
            # Opt-in columns: one query each, not one per row.
            qs = qs.prefetch_related(
                "filtering_labels__folder",
                "incidents",
                "evidences",
                "assets",
                "applied_controls",
                "compliance_assessments",
                Prefetch(
                    "requirement_assessments",
                    queryset=RequirementAssessment.objects.select_related(
                        "requirement"
                    ),
                ),
                "risk_assessments",
                actor_prefetch("assigned_to"),
                "findings_assessment",
                "vulnerabilities",
                "commitments__committed_by",
                # Stands in for a plain "findings": same lookup, binder-scoped.
                scoped_findings_prefetch(self.request),
            )
        ordering = self.request.query_params.get("ordering", "")

        # The serializer reads these three columns on every row, and each falls back
        # to its own TaskNode query when the annotation is missing — ~114 queries on
        # a page of 50. Sorting is not the only reason to resolve them here.
        if self.action in READ_HEAVY_ACTIONS or any(
            f in ordering
            for f in (
                "next_occurrence",
                "last_occurrence_status",
                "next_occurrence_status",
            )
        ):
            today = timezone.localdate()
            qs = qs.annotate(
                next_occurrence=Case(
                    When(is_recurrent=False, then=Min("tasknode__due_date")),
                    When(
                        is_recurrent=True,
                        then=Min(
                            "tasknode__due_date",
                            filter=Q(tasknode__due_date__gte=today),
                        ),
                    ),
                    default=Value(None),
                    output_field=models.DateField(),
                ),
                last_occurrence_status=_last_occurrence_status(today),
                next_occurrence_status=_next_occurrence_status(today),
                # The serializer exposes the single occurrence's status and
                # observation directly; without these it fetches that node per row.
                one_time_status=Subquery(
                    TaskNode.objects.filter(task_template=OuterRef("pk"))
                    .order_by("due_date")
                    .values("status")[:1]
                ),
                one_time_observation=Subquery(
                    TaskNode.objects.filter(task_template=OuterRef("pk"))
                    .order_by("due_date")
                    .values("observation")[:1]
                ),
            )

        return qs

    def task_calendar(self, task_templates, start=None, end=None):
        """Generate calendar of tasks for the given templates."""
        today = timezone.localdate()
        task_templates = list(task_templates)
        task_templates_by_id = {
            str(template.id): template for template in task_templates
        }
        tasks_list = []

        # Serializing a node one at a time costs ~7 queries each, because nothing is
        # prefetched on a lone instance. Stand in for each with a placeholder here
        # and serialize the whole set once at the end, off a joined queryset.
        deferred_nodes: dict[str, TaskNode] = {}

        def rescue(node):
            """Clear the GC flag, but only when it is actually set.

            The calendar rescues nodes on every view; an unconditional save still
            runs clean() and an UPDATE for a row that already holds the value.
            """
            if node.to_delete:
                node.to_delete = False
                node.save(update_fields=["to_delete"])

        def defer(node):
            deferred_nodes[str(node.id)] = node
            # Carries what the code below reads off a real entry: an id, a due date,
            # and the absence of "virtual".
            return {"id": str(node.id), "due_date": node.due_date, "_deferred": True}

        for template in task_templates:
            if not template.is_recurrent:
                if not template.task_date:
                    continue
                tasks_list.append(_create_task_dict(template, template.task_date))
                continue

            start_date_param = start or template.task_date or today
            end_date_param = end or template.schedule.get("end_date")

            if not end_date_param:
                start_date = datetime.strptime(str(start_date_param), "%Y-%m-%d").date()
                end_date_param = (start_date + rd.relativedelta(months=1)).strftime(
                    "%Y-%m-%d"
                )

            try:
                start_date = datetime.strptime(str(start_date_param), "%Y-%m-%d").date()
                end_date = datetime.strptime(str(end_date_param), "%Y-%m-%d").date()
            except ValueError:
                return {"error": "Invalid date format. Use YYYY-MM-DD"}

            tasks = _generate_occurrences(template, start_date, end_date)
            tasks_list.extend(tasks)

            # Preserve TaskNodes manually rescheduled by the user
            # (due_date != scheduled_date)
            # Unmodified nodes (due_date == scheduled_date)
            # can be safely garbage-collected on schedule changes.
            existing_nodes = TaskNode.objects.filter(
                task_template=template,
            ).filter(
                Q(
                    scheduled_date__gte=start_date,
                    scheduled_date__lte=end_date,
                )
                | (
                    Q(due_date__gte=start_date, due_date__lte=end_date)
                    & (
                        Q(scheduled_date__isnull=True)
                        | ~Q(due_date=F("scheduled_date"))
                    )
                )
            )
            generated_scheduled_dates = {t["due_date"] for t in tasks}
            for node in existing_nodes:
                if node.due_date != node.scheduled_date:
                    # Always preserve user-rescheduled nodes
                    rescue(node)
                    if node.due_date and start_date <= node.due_date <= end_date:
                        tasks_list.append(defer(node))
                elif node.scheduled_date not in generated_scheduled_dates:
                    effective_date = node.due_date or node.scheduled_date
                    if effective_date and effective_date < today:
                        # Preserve past nodes whose slot was removed
                        rescue(node)
                        tasks_list.append(defer(node))

        def _parse_due_date(val):
            """Normalize due_date to a date object"""
            if isinstance(val, str):
                return datetime.strptime(val, "%Y-%m-%d").date()
            return val

        # Sort tasks by due date, skip entries without a due_date
        sorted_tasks = sorted(
            [t for t in tasks_list if t.get("due_date")],
            key=lambda x: _parse_due_date(x["due_date"]),
        )

        # Build a set of (template_id, date) identifiers for virtual tasks to materialize.
        # Every virtual task in the calendar range gets a DB record so it is
        # clickable/editable in the UI.
        # NOTE: All virtual tasks in the range are materialized. Currently the
        # calendar UI fetches one month at a time; if that changes, consider
        # adding an upper bound here.
        tasks_to_process_ids = set()
        for task in sorted_tasks:
            if not task.get("virtual"):
                continue
            template_id = task.get("task_template")
            task_date = task.get("due_date")
            if template_id and task_date:
                tasks_to_process_ids.add((template_id, task_date))

        processed_tasks_identifiers = set()
        materialized_node_ids = {
            str(task["id"])
            for task in tasks_list
            if task and not task.get("virtual") and task.get("id")
        }

        for i in range(len(tasks_list)):
            task = tasks_list[i]
            task_date = task.get("due_date")
            if not task_date:
                continue

            # Already-serialized TaskNodes from the DB don't need processing
            if not task.get("virtual"):
                continue

            task_template_id = task["task_template"]
            task_identifier = (task_template_id, task_date)

            if task_identifier in processed_tasks_identifiers:
                continue

            if task_identifier in tasks_to_process_ids:
                processed_tasks_identifiers.add(task_identifier)

                task_template = task_templates_by_id[str(task_template_id)]

                # Check if a node already exists for this recurrence slot
                rescheduled_node = TaskNode.objects.filter(
                    task_template=task_template,
                    scheduled_date=task_date,
                ).first()
                if rescheduled_node:
                    if rescheduled_node.due_date != task_date:
                        # Node was rescheduled — already preserved in
                        # the existing_nodes loop, drop the virtual entry.
                        tasks_list[i] = None
                        continue
                    task_node = rescheduled_node
                else:
                    try:
                        task_node, created = TaskNode.objects.get_or_create(
                            task_template=task_template,
                            due_date=task_date,
                            defaults={
                                "scheduled_date": task_date,
                                "status": "pending",
                                "folder": task_template.folder,
                            },
                        )
                    except IntegrityError:
                        existing_node = TaskNode.objects.filter(
                            task_template=task_template,
                            due_date=task_date,
                        ).first()
                        if not existing_node:
                            tasks_list[i] = None
                            continue
                        task_node = existing_node
                if str(task_node.id) in materialized_node_ids:
                    tasks_list[i] = None
                    continue
                materialized_node_ids.add(str(task_node.id))
                rescue(task_node)
                tasks_list[i] = defer(task_node)

        if deferred_nodes:
            nodes = task_node_read_queryset(
                TaskNode.objects.filter(id__in=deferred_nodes)
            )
            # Deliberately serialized without an "optimized_data" context: it and
            # PathField's own fallback disagree on objects sitting directly in the
            # root folder, and the calendar has always used the fallback.
            serialized = {
                str(row["id"]): row
                for row in TaskNodeReadSerializer(nodes, many=True).data
            }
            for i, task in enumerate(tasks_list):
                if task is not None and task.get("_deferred"):
                    tasks_list[i] = serialized.get(task["id"])

        return [task for task in tasks_list if task is not None]

    # Every occurrence in the horizon becomes a DB row, so the horizon is what
    # bounds the TaskNode table. Two things pull against each other: planning views
    # (yearly_review) read nodes without generating them, so a year has to be
    # covered to be plannable; but a daily task would be 365 rows. So: at least a
    # few periods ahead, extended to a year when that costs a sane number of rows,
    # and never more than that many occurrences.
    SYNC_AHEAD_OCCURRENCES = 3
    SYNC_MAX_OCCURRENCES = 53
    SYNC_MIN_HORIZON = rd.relativedelta(years=1)
    SYNC_HORIZON_CAP = rd.relativedelta(years=2)
    _SCHEDULE_UNIT = MappingProxyType(
        {
            "DAILY": rd.relativedelta(days=1),
            "WEEKLY": rd.relativedelta(weeks=1),
            "MONTHLY": rd.relativedelta(months=1),
            "YEARLY": rd.relativedelta(years=1),
        }
    )

    @classmethod
    def _sync_end_date(cls, schedule: dict | None, today):
        """Last date `_sync_task_nodes` materializes occurrences up to."""
        schedule = schedule or {}
        try:
            interval = max(int(schedule.get("interval") or 1), 1)
        except TypeError, ValueError:
            interval = 1
        unit = cls._SCHEDULE_UNIT.get(
            schedule.get("frequency"), rd.relativedelta(months=1)
        )
        end_date = today + unit * (interval * cls.SYNC_AHEAD_OCCURRENCES)
        min_end = today + cls.SYNC_MIN_HORIZON
        if end_date < min_end:
            # Reach for a full year, but stop at the occurrence budget so a short
            # period does not turn a year into hundreds of rows.
            end_date = min(
                min_end, today + unit * (interval * cls.SYNC_MAX_OCCURRENCES)
            )
        end_date = min(end_date, today + cls.SYNC_HORIZON_CAP)
        end_recurrence = schedule.get("end_date")
        if end_recurrence:
            # Never materialize past the date the recurrence itself stops.
            end_date = min(
                end_date, datetime.strptime(end_recurrence, "%Y-%m-%d").date()
            )
        return end_date

    def _sync_task_nodes(self, task_template: TaskTemplate):
        if task_template.is_recurrent:
            with transaction.atomic():
                today = timezone.localdate()
                # Soft-delete future TaskNode instances for re-evaluation.
                TaskNode.objects.filter(task_template=task_template).filter(
                    Q(scheduled_date__gte=today)
                    | Q(scheduled_date__isnull=True, due_date__gte=today)
                ).update(to_delete=True)
                # A disabled template generates nothing: the soft-delete above
                # plus the garbage collection below retire its pending future
                # occurrences without touching completed or annotated ones.
                if task_template.enabled:
                    self.task_calendar(
                        task_templates=self.get_queryset().filter(id=task_template.id),
                        start=task_template.task_date,
                        end=self._sync_end_date(task_template.schedule, today),
                    )

                # garbage-collect — only delete untouched nodes
                TaskNode.objects.filter(
                    to_delete=True,
                    task_template=task_template,
                    status="pending",
                    due_date=F("scheduled_date"),
                ).filter(
                    Q(observation__isnull=True) | Q(observation=""),
                ).exclude(
                    evidences__isnull=False,
                ).exclude(
                    evidence_revisions__isnull=False,
                ).delete()
                # Clear to_delete on surviving nodes
                TaskNode.objects.filter(
                    to_delete=True, task_template=task_template
                ).update(to_delete=False)

    @action(
        detail=False,
        name="Get tasks for the calendar",
        url_path="calendar/(?P<start>.+)/(?P<end>.+)",
    )
    def calendar(
        self,
        request,
        start=None,
        end=None,
    ):
        if start is None:
            start = timezone.now().date()
        if end is None:
            end = timezone.now().date() + relativedelta.relativedelta(months=1)
        try:
            span = datetime.strptime(str(end), "%Y-%m-%d") - datetime.strptime(
                str(start), "%Y-%m-%d"
            )
        except ValueError:
            return Response(
                {"error": "Invalid date format. Use YYYY-MM-DD"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not 0 <= span.days <= MAX_CALENDAR_RANGE_DAYS:
            return Response(
                {"error": "calendarRangeTooLarge"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        tasks = self.task_calendar(
            task_templates=self.get_queryset().filter(enabled=True),
            start=start,
            end=end,
        )
        # Each task is the read data of a task node: mask it as its `list` does.
        field_models = self._get_fieldsrelated_map(
            TaskNodeReadSerializer(), model=TaskNode
        )
        allowed_ids = self._get_accessible_ids_map(set(field_models.values()))
        return Response(self._filter_related_fields(tasks, field_models, allowed_ids))

    def perform_update(self, serializer):
        task_template = serializer.save()
        self._sync_task_nodes(task_template)

    @action(detail=False, name="Export Tasks with Nodes as Multi-Sheet XLSX")
    def export_xlsx(self, request):
        """
        Export task templates with a summary sheet and individual sheets for each template's task nodes.
        """
        if not self.export_config:
            return HttpResponse(
                status=501, content="Export not configured for this model"
            )

        queryset = self._get_export_queryset()

        wb = Workbook()
        wb.remove(wb.active)

        summary_ws = wb.create_sheet(title="Summary")
        main_fields = self.export_config["fields"]
        main_headers = [f.get("label", name) for name, f in main_fields.items()]
        summary_ws.append(main_headers)

        wrap_alignment = Alignment(wrap_text=True, vertical="top")
        wrap_columns = self.export_config.get("wrap_columns", ["name", "description"])

        used_sheet_names = {"Summary"}
        task_node_fields = self.export_config.get("task_node_fields", {})

        template_counter = 0
        for obj in queryset:
            row = [
                self._resolve_field_value(obj, field_config)
                for field_config in main_fields.values()
            ]
            summary_ws.append(row)

            # Only include past task nodes due_date <= today
            today = timezone.localdate()

            task_nodes = (
                TaskNode.objects.filter(task_template=obj, due_date__lte=today)
                .select_related("task_template", "task_template__folder")
                .prefetch_related(
                    "evidences",
                    "task_template__assigned_to",
                    "task_template__evidences__revisions",  # Prefetch revisions for expected evidences
                    "task_template__assets",
                    "task_template__applied_controls",
                    "task_template__compliance_assessments",
                    "task_template__risk_assessments",
                    "task_template__findings_assessment",
                    "task_template__filtering_labels",
                )
                .order_by("due_date")
            )

            template_counter += 1

            if not task_nodes.exists():
                continue
            task_name = obj.name or f"Template_{obj.pk}"
            # Format: "1-task_name", "2-task_name", etc.
            base_name = f"{template_counter}-{task_name}"

            INVALID_CHARS = r"[\\\/\?\*\[\]:]"
            base_name = re.sub(INVALID_CHARS, "", base_name)

            # Excel sheet names have a 31 character limit
            sheet_name = base_name[:31]
            counter = 1
            while sheet_name in used_sheet_names:
                suffix = f" ({counter})"
                sheet_name = base_name[: 31 - len(suffix)] + suffix
                counter += 1
            used_sheet_names.add(sheet_name)

            detail_ws = wb.create_sheet(title=sheet_name)
            detail_headers = [
                f.get("label", name) for name, f in task_node_fields.items()
            ]
            detail_ws.append(detail_headers)

            for task_node in task_nodes:
                detail_row = []
                for field_name, field_config in task_node_fields.items():
                    if field_name == "expected_evidence":
                        # Special handling for expected evidence with done/pending status
                        evidences = self._viewable(
                            task_node.task_template.evidences.all()
                        )
                        evidence_statuses = []
                        for evidence in evidences:
                            last_revision = evidence.last_revision
                            if last_revision and last_revision.task_node == task_node:
                                status = "done"
                            else:
                                status = "pending"
                            evidence_statuses.append(f"{evidence.name} ({status})")
                        value = (
                            ", ".join(evidence_statuses) if evidence_statuses else ""
                        )
                    else:
                        value = self._resolve_field_value(task_node, field_config)
                    detail_row.append(value)
                detail_ws.append(detail_row)

            for col_idx, header in enumerate(detail_headers, 1):
                if header.lower() in wrap_columns:
                    for row_idx in range(1, detail_ws.max_row + 1):
                        detail_ws.cell(
                            row=row_idx, column=col_idx
                        ).alignment = wrap_alignment

        for col_idx, header in enumerate(main_headers, 1):
            if header.lower() in wrap_columns:
                for row_idx in range(1, summary_ws.max_row + 1):
                    summary_ws.cell(
                        row=row_idx, column=col_idx
                    ).alignment = wrap_alignment

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        filename = f"{self.export_config.get('filename', 'export')}_multi_sheet.xlsx"
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._sync_task_nodes(serializer.instance)

    @action(detail=True, name="Get write data")
    def object(self, request, pk):
        serializer_class = self.get_serializer_class(action="update")
        self._sync_task_nodes(
            self.get_object()
        )  # Synchronize task nodes when fetching a task template
        return Response(serializer_class(super().get_object()).data)

    @action(detail=False, name="Get all task template assigned_to actors")
    def assigned_to(self, request):
        return Response(self._viewable_actors(assigned_task_templates__isnull=False))

    REVIEW_GRANULARITIES = ("monthly", "weekly", "quarterly", "semiannual")
    # Width in months of the month-aligned review buckets.
    _BUCKET_MONTH_SPAN = MappingProxyType(
        {"monthly": 1, "quarterly": 3, "semiannual": 6}
    )

    @staticmethod
    def _generate_buckets(start_date, end_date, granularity):
        """Generate time buckets for the given date range and granularity.

        Returns a list of dicts with key, label, start, end for each bucket.
        """
        buckets = []
        if granularity == "weekly":
            # Start from Monday of the week containing start_date
            current = start_date - timedelta(days=start_date.weekday())
            spans_multiple_years = start_date.year != end_date.year
            while current <= end_date:
                week_end = current + timedelta(days=6)
                iso_year, iso_week, _ = current.isocalendar()
                key = f"{iso_year}-W{iso_week:02d}"
                label = (
                    f"W{iso_week:02d} '{iso_year % 100}"
                    if spans_multiple_years
                    else f"W{iso_week:02d}"
                )
                # Clamp bucket boundaries to the requested date range
                bucket_start = max(current, start_date)
                bucket_end = min(week_end, end_date)
                buckets.append(
                    {
                        "key": key,
                        "label": label,
                        "start": bucket_start.isoformat(),
                        "end": bucket_end.isoformat(),
                    }
                )
                current += timedelta(weeks=1)
        else:
            # Month-aligned buckets: one, three or six months wide.
            span = TaskTemplateViewSet._BUCKET_MONTH_SPAN[granularity]
            first_month = start_date.month - (start_date.month - 1) % span
            current = date(start_date.year, first_month, 1)
            while current <= end_date:
                following = current + rd.relativedelta(months=span)
                key = TaskTemplateViewSet._assign_node_to_bucket_key(
                    current, granularity
                )
                buckets.append(
                    {
                        "key": key,
                        "label": key,
                        "start": current.isoformat(),
                        "end": min(following - timedelta(days=1), end_date).isoformat(),
                    }
                )
                current = following
        return buckets

    @staticmethod
    def _aggregate_status(nodes):
        """Aggregate status from a list of task nodes.

        Returns (status_string, list_of_node_ids).
        Cancelled nodes are handled: if all cancelled -> "cancelled",
        otherwise cancelled nodes are excluded from aggregation.
        """
        if not nodes:
            return None, []

        node_ids = [str(n.id) for n in nodes]
        statuses = [n.status for n in nodes]

        # If all cancelled
        if all(s == "cancelled" for s in statuses):
            return "cancelled", node_ids

        # Filter out cancelled for aggregation
        active_statuses = [s for s in statuses if s != "cancelled"]
        if not active_statuses:
            return "cancelled", node_ids

        if all(s == "completed" for s in active_statuses):
            return "completed", node_ids
        elif "in_progress" in active_statuses or "completed" in active_statuses:
            return "in_progress", node_ids
        elif "pending" in active_statuses:
            return "pending", node_ids
        else:
            return active_statuses[0], node_ids

    @staticmethod
    def _assign_node_to_bucket_key(node_date, granularity):
        """Return the bucket key for a given date."""
        if granularity == "weekly":
            iso_year, iso_week, _ = node_date.isocalendar()
            return f"{iso_year}-W{iso_week:02d}"
        if granularity == "quarterly":
            return f"{node_date.year}-Q{(node_date.month - 1) // 3 + 1}"
        if granularity == "semiannual":
            return f"{node_date.year}-H{(node_date.month - 1) // 6 + 1}"
        return f"{node_date.year}-{node_date.month:02d}"

    @action(detail=False, name="Yearly tasks review")
    def yearly_review(self, request):
        """Get recurrent task templates grouped by folder for yearly review."""
        current_year = timezone.now().year

        try:
            start_month = int(request.query_params.get("start_month", 1))
            start_year = int(request.query_params.get("start_year", current_year))
            end_month = int(request.query_params.get("end_month", 12))
            end_year = int(request.query_params.get("end_year", current_year))
        except ValueError:
            start_month, start_year = 1, current_year
            end_month, end_year = 12, current_year

        granularity = request.query_params.get("granularity", "monthly")
        if granularity not in self.REVIEW_GRANULARITIES:
            granularity = "monthly"

        # Validate month values
        start_month = max(1, min(12, start_month))
        end_month = max(1, min(12, end_month))

        year_start = date(start_year, start_month, 1)
        if end_month == 12:
            year_end = date(end_year, 12, 31)
        else:
            year_end = date(end_year, end_month + 1, 1) - timedelta(days=1)

        # Quarters and semesters are shown whole, so widen the range to their bounds.
        span = self._BUCKET_MONTH_SPAN.get(granularity, 1)
        if span > 1:
            year_start = date(
                year_start.year, year_start.month - (year_start.month - 1) % span, 1
            )
            last_month = year_end.month + (-year_end.month) % span
            year_end = date(year_end.year, last_month, 1) + rd.relativedelta(
                months=1, days=-1
            )

        # Cap weekly view to 1 year
        if granularity == "weekly":
            max_end = year_start + timedelta(days=365)
            if year_end > max_end:
                year_end = max_end

        # Generate bucket metadata
        buckets = self._generate_buckets(year_start, year_end, granularity)
        bucket_keys = [b["key"] for b in buckets]

        # Build queryset with filters
        folder_filter = request.query_params.get("folder")
        assigned_to_filter = request.query_params.get("assigned_to")
        applied_controls_filter = request.query_params.get("applied_controls")
        # Several statuses may be asked for: a task is kept when any of its
        # buckets matches any of them.
        status_filters = {
            value for value in request.query_params.getlist("status") if value
        }
        include_subfolders = (
            request.query_params.get("include_subfolders", "").lower() == "true"
        )

        queryset = self.get_queryset().filter(
            is_recurrent=True,
            enabled=True,
        )

        if folder_filter and include_subfolders:
            # Opt-in: the folder and everything below it.
            folder = Folder.objects.filter(id=folder_filter).first()
            queryset = (
                queryset.filter(folder__in=folder.get_sub_folders(include_self=True))
                if folder
                else queryset.none()
            )
        elif folder_filter:
            queryset = queryset.filter(folder_id=folder_filter)
        if assigned_to_filter:
            queryset = queryset.filter(assigned_to__id=assigned_to_filter)
        if applied_controls_filter:
            queryset = queryset.filter(
                applied_controls__id=applied_controls_filter
            ).distinct()

        # Prefetch task nodes for the date range (fixes N+1)
        filtered_nodes_qs = TaskNode.objects.filter(
            due_date__gte=year_start, due_date__lte=year_end
        ).order_by("due_date")

        today = timezone.localdate()

        # Open occurrences late today but outside the displayed range, before or
        # after it: still late, whatever the range shows.
        late_outside_period = TaskNode.objects.filter(
            Q(due_date__lt=year_start) | Q(due_date__gt=year_end),
            task_template=OuterRef("pk"),
            status__in=TaskNode.OPEN_STATUSES,
            due_date__lt=today,
        )

        # get_queryset already joins folder and the serializer's related columns.
        task_templates = list(
            queryset.annotate(
                late_outside_period=Exists(late_outside_period)
            ).prefetch_related(
                Prefetch(
                    "tasknode_set",
                    queryset=filtered_nodes_qs,
                    to_attr="filtered_nodes",
                ),
            )
        )
        templates_data = self._mask_related_objects(
            TaskTemplateReadSerializer(task_templates, many=True)
        )

        # Group by folder
        folders_dict = {}
        for template, template_data in zip(task_templates, templates_data):
            tpl_folder_id = str(template.folder.id)
            tpl_folder_name = str(template.folder)

            template_data["schedule"] = template.schedule

            # Group prefetched nodes by bucket
            nodes_by_bucket = defaultdict(list)
            for node in template.filtered_nodes:
                if node.due_date:
                    key = self._assign_node_to_bucket_key(node.due_date, granularity)
                    nodes_by_bucket[key].append(node)

            # Build bucket_status for each bucket
            bucket_status = {}
            has_any_matching_status = (
                template.late_outside_period and "overdue" in status_filters
            )
            for key in bucket_keys:
                bucket_nodes = nodes_by_bucket.get(key, [])
                status, node_ids = self._aggregate_status(bucket_nodes)
                # An open occurrence past its due date makes the whole bucket late.
                # The oldest one is named, so the cell can lead to it rather than
                # to an earlier occurrence of the bucket that is already closed.
                overdue_node_id = next(
                    (
                        str(node.id)
                        for node in bucket_nodes
                        if node.status in TaskNode.OPEN_STATUSES
                        and node.due_date < today
                    ),
                    None,
                )
                overdue = overdue_node_id is not None
                bucket_status[key] = {
                    "status": status,
                    "node_ids": node_ids,
                    "overdue": overdue,
                    "overdue_node_id": overdue_node_id,
                }
                matches = (overdue and "overdue" in status_filters) or (
                    bool(status) and (not status_filters or status in status_filters)
                )
                if matches:
                    has_any_matching_status = True

            # Post-aggregation status filter: skip templates with no matching buckets
            if status_filters and not has_any_matching_status:
                continue

            template_data["bucket_status"] = bucket_status
            template_data["late_outside_period"] = template.late_outside_period

            if tpl_folder_id not in folders_dict:
                folders_dict[tpl_folder_id] = {
                    "folder_id": tpl_folder_id,
                    "folder_name": tpl_folder_name,
                    "tasks": [],
                }
            folders_dict[tpl_folder_id]["tasks"].append(template_data)

        result = list(folders_dict.values())
        result.sort(key=lambda x: x["folder_name"])

        return Response(
            {
                "folders": result,
                "granularity": granularity,
                "buckets": buckets,
                "start_month": start_month,
                "start_year": start_year,
                "end_month": end_month,
                "end_year": end_year,
                # The day the overdue flags were worked out for.
                "today": today.isoformat(),
            }
        )

    @action(detail=False, name="Task templates per status")
    def per_status(self, request):
        data = task_template_per_status(request.user)
        return Response({"results": data})

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Task Node status choices")
    def status(srlf, request):
        return Response(dict(TaskNode.TASK_STATUS_CHOICES))


class TaskNodeFilterSet(GenericFilterSet):
    past = df.BooleanFilter(method="filter_past")

    def filter_past(self, queryset, name, value):
        if value is True:
            return queryset.filter(due_date__lt=date.today()).order_by("due_date")
        elif value is False:
            # Undated (a one-time task without a date) is not past: listed here.
            return queryset.filter(
                Q(due_date__gte=date.today()) | Q(due_date__isnull=True)
            ).order_by("due_date")
        return queryset

    class Meta:
        model = TaskNode
        fields = {
            "folder": ["exact"],
            "status": ["exact"],
            "task_template": ["exact"],
            "due_date": ["exact", "lte", "gte", "lt", "gt", "month", "year"],
        }


class TaskNodeViewSet(BaseModelViewSet):
    model = TaskNode
    filterset_class = TaskNodeFilterSet
    search_fields = ["observation"]
    ordering = ["due_date"]
    # POST maps to add_tasknode, which no builtin role holds; this edits the node
    permission_overrides = {"remove_evidence": "change_tasknode"}

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action not in ("list", "retrieve"):
            return qs.select_related("folder", "task_template")
        return task_node_read_queryset(qs)

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Task Node status choices")
    def status(srlf, request):
        return Response(dict(TaskNode.TASK_STATUS_CHOICES))

    @action(
        detail=True, name="Remove/Move evidence to expected evidence", methods=["post"]
    )
    def remove_evidence(self, request, pk):
        """Unlink an evidence from this node: like any link, that needs nothing on
        the evidence. Moving it to the task template links it there, which needs
        change on the template and view on the evidence."""
        task_node = self.get_object()
        try:
            # "false" sent as text must not read as a request to move
            to_move = serializers.BooleanField().to_internal_value(
                request.data.get("move") or False
            )
        except DRFValidationError as e:
            raise DRFValidationError({"move": e.detail})
        try:
            evidence_id = uuid.UUID(str(request.data.get("evidence_id")))
        except ValueError:
            raise DRFValidationError({"evidence_id": "Invalid evidence id."})
        evidence = task_node.evidences.filter(id=evidence_id).first()
        if evidence is None:
            raise NotFound("This evidence is not linked to the task.")
        template = task_node.task_template
        if to_move and template is None:
            raise DRFValidationError({"move": "This task has no template."})
        if to_move and not (
            RoleAssignment.is_access_allowed(
                user=request.user,
                perm=Permission.objects.get(codename="change_tasktemplate"),
                folder=template.folder,
            )
            and RoleAssignment.is_object_readable(request.user, Evidence, evidence.id)
        ):
            raise PermissionDenied(
                "You do not have permission to link this evidence to the task template."
            )
        with transaction.atomic():
            task_node.evidences.remove(evidence)
            if to_move:
                template.evidences.add(evidence)
        return Response(status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        instance: TaskNode = serializer.save()
        instance.save()
        return super().perform_create(serializer)


class TaskNodeEvidenceList(MaskedListMixin, generics.ListAPIView):
    serializer_class = EvidenceReadSerializer
    filterset_fields = {
        "folder": ["exact"],
        "status": ["exact"],
        "owner": ["exact"],
        "name": ["icontains"],
        "expiry_date": ["exact", "lte", "gte"],
        "created_at": ["exact", "lte", "gte"],
        "updated_at": ["exact", "lte", "gte"],
    }
    search_fields = ["name", "description"]
    ordering_fields = ["name", "status", "updated_at", "expiry_date"]
    ordering = ["name"]

    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        SmartOrderingFilter,
    ]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context.update({"pk": self.kwargs["pk"]})
        return context

    def get_queryset(self):
        """RBAC not automatic as we don't inherit from BaseModelViewSet -> enforce it explicitly"""
        task_node_id = self.kwargs["pk"]

        if not RoleAssignment.is_object_readable(
            self.request.user,
            TaskNode,
            task_node_id,
        ):
            raise PermissionDenied()

        task_node = TaskNode.objects.get(id=task_node_id)

        # Get task node's template
        task_template = task_node.task_template

        # Get visible evidences to filter result
        viewable_evidences = RoleAssignment.get_viewable_object_ids(
            self.request.user, Evidence
        )

        return Evidence.objects.filter(
            id__in=task_template.evidences.filter(
                id__in=viewable_evidences
            ).values_list("id", flat=True)
        )


class TerminologyViewSet(BaseModelViewSet):
    model = Terminology
    filterset_fields = ["field_path", "folder", "is_visible", "builtin"]
    search_fields = ["name", "description"]
    ordering = ["field_path", "name"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get class name choices")
    def field_path(self, request):
        return Response(dict(Terminology.FieldPath.choices))


class ObjectClassificationViewSet(BaseModelViewSet):
    model = ObjectClassification
    filterset_fields = ["folder", "is_visible", "builtin"]
    search_fields = ["name", "description", "ref_id"]
    ordering = ["name"]


class ClassificationLevelViewSet(BaseModelViewSet):
    model = ClassificationLevel
    filterset_fields = [
        "object_classification",
        "object_classification__is_visible",
        "folder",
        "is_visible",
        "builtin",
    ]
    search_fields = ["name", "description", "abbreviation"]
    ordering = ["object_classification", "rank"]


def _ra_ids_with_usable_evidence(ra_ids) -> set[str]:
    return {
        str(ra_id)
        for ra_id in EvidenceRevision.current_with_content()
        .filter(evidence__requirement_assessments__in=ra_ids)
        .values_list("evidence__requirement_assessments", flat=True)
    }


class RequirementAssignmentViewSet(BaseModelViewSet):
    """
    API endpoint that allows requirement assignments to be viewed or edited.
    Requirement assignments delegate groups of requirement assessments to specific actors.
    """

    permission_overrides = {
        "set_status": "transition_requirementassignment",
        "requirements_list": "view_requirementassignment",
    }

    model = RequirementAssignment
    filterset_fields = [
        "folder",
        "compliance_assessment",
        "actor",
        "status",
    ]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "folder",
                "compliance_assessment",
            )
            .prefetch_related(
                "actor",
                "requirement_assessments",
                Prefetch(
                    "events",
                    queryset=RequirementAssignmentEvent.objects.select_related(
                        "event_actor"
                    ),
                ),
            )
        )
        respondent_folders = get_respondent_scoped_folder_ids(self.request.user)
        if respondent_folders:
            user_actors = Actor.get_all_for_user(self.request.user)
            qs = qs.filter(
                ~Q(folder_id__in=respondent_folders) | Q(actor__in=user_actors)
            ).distinct()
        return qs

    EDITABLE_STATUSES = ("draft",)  # Keep the tuple type

    def update(self, request, *args, **kwargs):
        assignment = self.get_object()
        if assignment.status not in self.EDITABLE_STATUSES:
            return Response(
                {"error": f"Cannot edit assignment in '{assignment.status}' status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        assignment = self.get_object()
        if assignment.status not in self.EDITABLE_STATUSES:
            return Response(
                {"error": f"Cannot edit assignment in '{assignment.status}' status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        assignment = self.get_object()
        if assignment.status not in self.EDITABLE_STATUSES:
            return Response(
                {"error": f"Cannot delete assignment in '{assignment.status}' status."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().destroy(request, *args, **kwargs)

    def perform_update(self, serializer):
        # Override batch_action, which calls perform_update directly
        # rather than going through update()/partial_update() above.
        if serializer.instance.status not in self.EDITABLE_STATUSES:
            raise PermissionDenied(
                f"Cannot edit assignment in '{serializer.instance.status}' status."
            )
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        # Override batch_action, which calls perform_destroy directly
        # rather than going through destroy() above.
        if instance.status not in self.EDITABLE_STATUSES:
            raise PermissionDenied(
                f"Cannot delete assignment in '{instance.status}' status."
            )
        super().perform_destroy(instance)

    # Valid transitions: (from_status, to_status) → config
    # reviewer_only: respondents are forbidden
    # actor_only: only assigned actors can perform this transition
    # check_evidence: every visible requirement flagged `evidence_required` must
    #                 carry an evidence holding a file or a link
    # observation: "clear" removes it, "optional" keeps if provided, "required" must be provided
    TRANSITIONS = {
        ("draft", "in_progress"): {"reviewer_only": True},
        ("in_progress", "submitted"): {
            "actor_only": True,
            "observation": "clear",
            "check_evidence": True,
        },
        ("changes_requested", "submitted"): {
            "actor_only": True,
            "observation": "clear",
            "check_evidence": True,
        },
        ("submitted", "closed"): {
            "reviewer_only": True,
            "observation": "optional",
        },
        ("submitted", "changes_requested"): {
            "reviewer_only": True,
            "observation": "required",
        },
        ("closed", "submitted"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("submitted", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("changes_requested", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("closed", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
        ("in_progress", "draft"): {
            "reviewer_only": True,
            "observation": "clear",
        },
    }

    @action(detail=True, methods=["post"], url_path="set_status")
    def set_status(self, request, pk=None):
        """Transition assignment to a new status.

        Accepts {"status": "<target_status>", "reviewer_observation": "..."}.
        Valid transitions and their constraints are defined in TRANSITIONS.
        """
        assignment = self.get_object()
        target = request.data.get("status")
        if not target:
            return Response(
                {"error": "Missing 'status' field."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        key = (assignment.status, target)
        config = self.TRANSITIONS.get(key)
        if config is None:
            return Response(
                {
                    "error": f"Invalid transition from '{assignment.status}' to '{target}'."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Reviewer-only check: respondents are forbidden
        if config.get("reviewer_only"):
            respondent_folders = get_respondent_scoped_folder_ids(request.user)
            if (
                respondent_folders
                and assignment.compliance_assessment.folder_id in respondent_folders
            ):
                return Response(
                    {"error": "Auditee users cannot perform this action."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Actor-only check: user must be an assigned actor
        if config.get("actor_only"):
            user_actors = Actor.get_all_for_user(request.user)
            if not assignment.actor.filter(id__in=[a.id for a in user_actors]).exists():
                return Response(
                    {"error": "You are not assigned to this assignment."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if config.get("check_evidence"):
            missing_evidence = self._requirements_missing_evidence(assignment)
            if missing_evidence:
                return Response(
                    {
                        "error": "evidenceRequired",
                        "missing_evidence": missing_evidence,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Handle reviewer_observation (stored as event_notes)
        obs_rule = config.get("observation")
        observation = request.data.get("reviewer_observation")
        if obs_rule == "required" and not observation:
            return Response(
                {"error": "Reviewer observation is required for this transition."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Apply transition
        assignment.status = target
        assignment.save(update_fields=["status"])
        self._advance_review_states(assignment, key)

        # Create event for traceability
        RequirementAssignmentEvent.objects.create(
            assignment=assignment,
            event_type=target,
            event_actor=request.user,
            event_notes=observation if obs_rule in ("required", "optional") else None,
            folder=assignment.folder,
        )

        # Send notification
        try:
            self._send_transition_notification(assignment, key, observation or "")
        except Exception:
            logger.error(
                "Failed to send assignment notification",
                assignment_id=str(assignment.id),
                transition=f"{key[0]} -> {key[1]}",
                exc_info=True,
            )

        return Response({"status": target})

    @staticmethod
    def _requirements_missing_evidence(assignment):
        """Visible assigned requirements that ask for an evidence and hold none.

        An evidence with no file and no link is an empty shell, so it does not
        satisfy the obligation.
        """
        flagged = [
            ra
            for ra in assignment.get_visible_requirement_assessments(lightweight=True)
            if ra.requirement.assessable and ra.requirement.evidence_required
        ]
        if not flagged:
            return []
        with_evidence = _ra_ids_with_usable_evidence([ra.id for ra in flagged])
        return [
            {
                "id": str(ra.id),
                "urn": ra.requirement.urn,
                "ref_id": ra.requirement.ref_id,
                "name": ra.requirement.safe_display_str,
            }
            for ra in flagged
            if str(ra.id) not in with_evidence
        ]

    @action(detail=True, methods=["get"])
    def requirements_list(self, request, pk=None):
        """Returns the scoped requirements list for this assignment.

        Authorization is enforced by get_queryset() which filters
        auditee-only users to their own assignments.
        """
        assignment = self.get_object()
        compliance_assessment = assignment.compliance_assessment

        # Determine viewer role: respondent if user is an assigned actor, auditor otherwise
        user_actors = Actor.get_all_for_user(request.user)
        is_assigned_actor = assignment.actor.filter(
            id__in=[a.id for a in user_actors]
        ).exists()
        viewer_role = "respondent" if is_assigned_actor else "auditor"

        from core.cel_service import build_cel_context

        _ctx, hidden_urns = build_cel_context(compliance_assessment)
        requirement_assessments_objects = (
            assignment.get_visible_requirement_assessments(hidden_urns=hidden_urns)
        )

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

        requirement_assessments = requirement_assessments_payload(
            self, requirement_assessments_objects, viewer_role
        )
        requirements = RequirementNodeReadSerializer(
            requirements_objects, many=True
        ).data

        # Compute per-RA question counts for question-based progress
        question_counts = {}
        total_visible_questions = 0
        total_answered_questions = 0
        for ra in requirement_assessments_objects:
            visible, answered = ra.get_visible_questions_counts()
            question_counts[str(ra.id)] = {
                "visible_questions": visible,
                "answered_questions": answered,
            }
            total_visible_questions += visible
            total_answered_questions += answered

        # Same verdict the submission check applies, so the respondent cannot be
        # shown a satisfied requirement that submission then refuses.
        ra_ids_with_usable_evidence = _ra_ids_with_usable_evidence(
            [ra.id for ra in requirement_assessments_objects]
        )

        for ra_data in requirement_assessments:
            ra_id = str(ra_data["id"])
            if ra_id in question_counts:
                ra_data["visible_questions"] = question_counts[ra_id][
                    "visible_questions"
                ]
                ra_data["answered_questions"] = question_counts[ra_id][
                    "answered_questions"
                ]
            ra_data["has_usable_evidence"] = ra_id in ra_ids_with_usable_evidence

        return Response(
            {
                "requirements": requirements,
                "requirement_assessments": requirement_assessments,
                "total_visible_questions": total_visible_questions,
                "total_answered_questions": total_answered_questions,
                "viewer_role": viewer_role,
            },
            status=status.HTTP_200_OK,
        )

    @staticmethod
    def _advance_review_states(assignment, transition_key):
        """Carry the review flags across a transition.

        Answering a rework request makes them RESUBMITTED, closing accepts what was
        awaiting a look, and every other transition — reopening included — leaves the
        flags as they are: an accepted item records a verdict that was given.
        """
        from core.models import RequirementAssessment

        ReviewState = RequirementAssessment.ReviewState
        moves = {
            ("changes_requested", "submitted"): (
                ReviewState.CHANGES_REQUESTED,
                ReviewState.RESUBMITTED,
            ),
            ("submitted", "closed"): (ReviewState.RESUBMITTED, ReviewState.ACCEPTED),
        }
        move = moves.get(transition_key)
        if move is None:
            return
        source, target_state = move
        assignment.requirement_assessments.filter(review_state=source).update(
            review_state=target_state
        )

    @staticmethod
    def _send_transition_notification(assignment, transition_key, observation=""):
        from_status, to_status = transition_key
        if to_status == "in_progress":
            from core.tasks import send_assignment_activated_notification

            send_assignment_activated_notification(assignment.id)
        elif to_status == "submitted" and from_status in (
            "in_progress",
            "changes_requested",
        ):
            from core.tasks import send_assignment_submitted_notification

            send_assignment_submitted_notification(assignment.id)
        elif to_status in ("closed", "changes_requested") or (
            to_status == "submitted" and from_status == "closed"
        ):
            from core.tasks import send_assignment_reviewed_notification

            decision = "reopened" if from_status == "closed" else to_status
            send_assignment_reviewed_notification(assignment.id, decision, observation)
        elif to_status == "draft" and from_status in (
            "in_progress",
            "changes_requested",
        ):
            from core.tasks import send_assignment_reopened_notification

            send_assignment_reopened_notification(assignment.id, observation)


class QuestionViewSet(BaseModelViewSet):
    """API endpoint for Question CRUD."""

    model = Question
    search_fields = ["text", "annotation"]
    filterset_fields = [
        "requirement_node",
        "page",
        "type",
        "urn",
    ]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "requirement_node", "requirement_node__framework", "page", "folder"
            )
            .prefetch_related("choices")
        )
        # Allow filtering by framework
        framework_id = self.request.query_params.get("framework")
        if framework_id:
            qs = qs.filter(requirement_node__framework_id=framework_id)
        return qs

    def destroy(self, request, *args, **kwargs):
        # Deleting cascades into the quick form responses' answers.
        if _answered_in_responses(Answer.objects.filter(question=self.get_object())):
            return Response(
                {"error": "questionAnsweredInResponses"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


def _answered_in_responses(answers) -> bool:
    """Whether any quick form response holds an answer among `answers`."""
    return (
        answers.filter(response__isnull=False)
        .filter(
            Q(value__isnull=False)
            | Q(selected_choices__isnull=False)
            | Q(attachments__isnull=False)
        )
        .exists()
    )


class QuestionChoiceViewSet(BaseModelViewSet):
    """API endpoint for QuestionChoice CRUD."""

    model = QuestionChoice
    search_fields = ["value", "description"]
    filterset_fields = [
        "question",
        "urn",
    ]

    def get_queryset(self):
        return super().get_queryset().select_related("question", "folder")

    def destroy(self, request, *args, **kwargs):
        # Deleting silently empties the responses' selections.
        if _answered_in_responses(
            Answer.objects.filter(selected_choices=self.get_object())
        ):
            return Response(
                {"error": "choiceSelectedInResponses"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class AnswerViewSet(BaseModelViewSet):
    """API endpoint for Answer CRUD."""

    model = Answer
    search_fields = []
    filterset_fields = [
        "requirement_assessment",
        "response",
        "question",
    ]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "requirement_assessment",
                "requirement_assessment__compliance_assessment",
                "question",
                "folder",
            )
            .prefetch_related("selected_choices")
        )
        # Allow filtering by compliance assessment
        ca_id = self.request.query_params.get("compliance_assessment")
        if ca_id:
            qs = qs.filter(requirement_assessment__compliance_assessment_id=ca_id)
        return qs


def metrics_view(request):
    try:
        metrics = get_instance_metrics()
        nb_users_gauge.set(metrics.get("nb_users", 0))
        nb_first_login_gauge.set(metrics.get("nb_first_login", 0))
        nb_libraries_gauge.set(metrics.get("nb_libraries", 0))
        nb_domains_gauge.set(metrics.get("nb_domains", 0))
        nb_perimeters_gauge.set(metrics.get("nb_perimeters", 0))
        nb_assets_gauge.set(metrics.get("nb_assets", 0))
        nb_threats_gauge.set(metrics.get("nb_threats", 0))
        nb_functions_gauge.set(metrics.get("nb_functions", 0))
        nb_measures_gauge.set(metrics.get("nb_measures", 0))
        nb_evidences_gauge.set(metrics.get("nb_evidences", 0))
        nb_compliance_assessments_gauge.set(metrics.get("nb_compliance_assessments", 0))
        nb_risk_assessments_gauge.set(metrics.get("nb_risk_assessments", 0))
        nb_risk_scenarios_gauge.set(metrics.get("nb_risk_scenarios", 0))
        nb_risk_acceptances_gauge.set(metrics.get("nb_risk_acceptances", 0))
        created_at_gauge.set(metrics.get("created_at", 0))
        last_login_gauge.set(metrics.get("last_login", 0))
        for extension in instance_status_extensions():
            extension.update_metrics()
    except Exception as e:
        logger.warning(f"# Error collecting metrics: {e}\n", exc_info=True)
        return HttpResponse(
            "Error collecting metrics", status=500, content_type="text/plain"
        )

    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST)


# ---------------------------------------------------------------------------
# Quick forms
# ---------------------------------------------------------------------------


class QuickFormViewSet(BaseModelViewSet):
    """Read-only: quick forms are library content, authored in the library
    builder and published through the loader."""

    model = QuickForm
    # POST is allowed only so the `preview` action can take an answers body:
    # http_method_names is enforced before the action is dispatched, so leaving it out
    # 405s the preview. Creating a quick form stays closed, below.
    http_method_names = ["get", "head", "options", "post"]
    filterset_fields = ["folder", "library"]
    search_fields = ["name", "description", "ref_id"]

    permission_overrides = {"always_review": "change_quickform"}

    def get_queryset(self):
        return super().get_queryset().select_related("folder", "library")

    def create(self, request, *args, **kwargs):
        return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)

    @action(detail=True, methods=["post"], url_path="always-review")
    def always_review(self, request, pk=None):
        """The one setting an instance owns on a library form: whether accepting
        always takes a review, even when the submitter could apply it."""
        quick_form = self.get_object()
        value = request.data.get("always_review")
        if not isinstance(value, bool):
            return Response(
                {"error": "alwaysReviewMustBeBoolean"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        quick_form.always_review = value
        quick_form.save(update_fields=["always_review", "updated_at"])
        return Response({"always_review": value})

    @staticmethod
    def _assessable(request, target_key, subject_id):
        """(target, subject, may_start): the object a form would assess, and
        whether the caller may file a response in its domain. None when the
        target is unknown, does not apply to the subject, or the subject is out
        of the caller's sight."""
        from core.quick_form_targets import get_target

        target = get_target(str(target_key or ""))
        if target is None or not subject_id:
            return None
        model = apps.get_model(target.subject_model)
        try:
            subject = model.objects.filter(pk=subject_id).first()
        except ValueError, ValidationError:
            return None
        if subject is None or not RoleAssignment.is_object_readable(
            request.user, model, subject.pk
        ):
            return None
        if not target.applies_to(subject):
            return None
        permission = Permission.objects.get(codename="add_quickformresponse")
        may_start = RoleAssignment.is_access_allowed(
            user=request.user, perm=permission, folder=Folder.get_folder(subject)
        )
        return target, subject, may_start

    @action(detail=False, url_path="assess-options", name="Forms that assess an object")
    def assess_options(self, request):
        """What the caller can start to assess an object through `target`:
        forms they may fill straight from the object, else the publications
        they may file against. `?target=entity.tier&subject=<id>`."""
        found = self._assessable(
            request,
            request.query_params.get("target"),
            request.query_params.get("subject"),
        )
        if found is None:
            return Response([])
        target, _, may_start = found
        options, seen = [], set()
        if may_start:
            for quick_form in self.get_queryset().order_by("name"):
                if target.key in targets_of(quick_form):
                    seen.add(quick_form.id)
                    options.append(
                        {
                            "kind": "form",
                            "id": str(quick_form.id),
                            "name": quick_form.get_name_translated,
                        }
                    )
        for publication in entitled_quick_form_publications(request.user):
            if publication.quick_form_id not in seen and target.key in targets_of(
                publication.quick_form
            ):
                options.append(
                    {
                        "kind": "publication",
                        "id": str(publication.id),
                        "name": publication.name,
                    }
                )
        return Response(options)

    @action(detail=True, methods=["post"], name="Assess an object with this form")
    def start(self, request, pk):
        """Start (or resume) the caller's response about `subject`, filed in the
        subject's domain under the caller's own rights there. No publication:
        this is the in-house path, for those who may create responses."""
        from core.object_references import ReferenceError_

        # Not `get_object()`: as a POST it would demand `add_quickform` on the
        # form's folder (library content, in Global), which analysts — the
        # people assessing — do not hold. Reading the form is enough; the right
        # that matters is filing a response in the subject's domain (may_start).
        quick_form = self.get_queryset().filter(pk=pk).first()
        if quick_form is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        subject_id = request.data.get("subject")
        found = next(
            (
                f
                for key in targets_of(quick_form)
                if (f := self._assessable(request, key, subject_id)) is not None
            ),
            None,
        )
        if found is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        _, subject, may_start = found
        if not may_start:
            return Response(
                {"error": "permissionDenied"}, status=status.HTTP_403_FORBIDDEN
            )
        try:
            response_object, resumed = start_quick_form_response(
                request.user,
                subject_id=subject.pk,
                quick_form=quick_form,
                folder=Folder.get_folder(subject),
            )
        except ReferenceError_ as e:
            logger.info("Rejected assessment subject", error=e.detail or e.code)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "redirect": f"/quick-form-responses/{response_object.id}",
                "resumed": resumed,
                "ref_id": response_object.ref_id,
            }
        )

    @action(detail=True, methods=["post"], name="Preview a published form")
    def preview(self, request, pk):
        """Answer a published form without creating a response.

        The draft preview's pipeline — the live rows are turned back into the
        document shape it takes — so an author checking a published form and one
        checking a draft see the same thing.
        """
        from core.quick_form_preview import fill_preview, loaded_form_document

        return Response(
            fill_preview(
                loaded_form_document(self.get_object()), request.data.get("answers")
            )
        )

    @action(detail=True, methods=["get"], name="Quick form pages")
    def pages(self, request, pk):
        quick_form = self.get_object()
        pages = (
            QuickFormPage.objects.filter(quick_form=quick_form)
            .select_related("folder", "quick_form")
            .prefetch_related("questions__choices")
            .order_by("order")
        )
        return Response(QuickFormPageReadSerializer(pages, many=True).data)


class QuickFormPageViewSet(BaseModelViewSet):
    model = QuickFormPage
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["quick_form"]
    search_fields = ["name", "description"]
    ordering = ["order"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "quick_form")
            .prefetch_related("questions__choices")
        )


def _outcome_sla_due_date(response):
    """Earliest due date implied by the outcomes that fired.

    An outcome rule may carry `sla_days`; every key on a rule other than
    `expression`/`ref_id` passes through into `computed_outcome`, so this needs no
    schema of its own. Returns None when no fired outcome declares one.
    """
    days = []
    for payload in (response.computed_outcome or {}).values():
        if not isinstance(payload, dict) or "sla_days" not in payload:
            continue
        try:
            days.append(int(payload["sla_days"]))
        except TypeError, ValueError:
            continue
    days = [d for d in days if d >= 0]
    if not days:
        return None
    return (timezone.now() + timedelta(days=min(days))).date()


def emit_quick_form_event(response, action):
    """Announce a lifecycle point to the workflow engine.

    A CUD event cannot express these: answering saves the row too. Deferred to commit.
    `quick_form_ref`/`_urn` travel with the id because a pk does not survive export.
    """
    from automation.workflows.events import dispatch_named_event

    payload = {
        "id": str(response.id),
        "ref_id": response.ref_id,
        "name": response.name,
        "quick_form": str(response.quick_form_id),
        "quick_form_ref": response.quick_form.ref_id,
        "quick_form_urn": response.quick_form.urn,
        "publication": str(response.publication_id)
        if response.publication_id
        else None,
        "status": response.status,
        "resolution": response.resolution,
        "outcome_refs": response.outcome_refs,
        "computed_values": response.computed_values,
        "score": response.score,
        "submitted_by": str(response.submitted_by_id)
        if response.submitted_by_id
        else None,
        "decided_by": str(response.decided_by_id) if response.decided_by_id else None,
    }
    dispatch_named_event(f"quickformresponse.{action}", payload, response.folder_id)


def emit_quick_form_submitted(response):
    emit_quick_form_event(response, "submitted")


def _reference_labels(response, user=None):
    """{question urn: [{id, label, folder}]}, scoped like the picker."""
    from core.object_references import ReferenceError_, labels_for

    out = {}
    for answer in response.answers.select_related("question").all():
        if answer.question.type != Question.Type.OBJECT_REFERENCE:
            continue
        try:
            out[answer.question.urn] = labels_for(
                answer.question, response.folder, answer.value or [], user=user
            )
        except ReferenceError_:
            out[answer.question.urn] = []
    return out


class _NotAllApplied(Exception):
    pass


def _applies_on_submit(response, user, scored_complete) -> bool:
    """`can_apply_on_submit`, failing to review: a target that cannot even be
    planned (its current value unreadable…) must not turn a submit into a 500."""
    from core.quick_form_apply import can_apply_on_submit

    try:
        with transaction.atomic():
            return can_apply_on_submit(response, user, scored_complete=scored_complete)
    except Exception as e:
        logger.error(
            "on_submit_plan_failed", response=str(response.pk), error=e, exc_info=True
        )
        return False


def _close_on_submit(response, user, evaluation=None) -> list[dict] | None:
    """Apply a just-submitted response at once when its submitter could make
    every change by hand (see `can_apply_on_submit`); None when it goes to
    review. Accepted with the submitter as decider, so workflows and reports
    treat it as any acceptance; decider == submitter marks a self-assessment.
    All or nothing: if a target fails to write, nothing is kept and the
    response goes to review."""
    from core.cel_service import evaluate_quick_form
    from core.quick_form_apply import apply_on_accept

    if not response.quick_form.on_accept or always_reviewed(response):
        return None
    if evaluation is None:
        evaluation = evaluate_quick_form(response, persist=True)
    scored_complete = evaluation["context"]["response"]["scored_complete"]
    if not _applies_on_submit(response, user, scored_complete):
        return None
    try:
        with transaction.atomic():
            response.status = QuickFormResponse.Status.CLOSED
            response.resolution = QuickFormResponse.Resolution.ACCEPTED
            response.decided_by = user
            response.save(
                update_fields=["status", "resolution", "decided_by", "updated_at"]
            )
            applied = apply_on_accept(response, user)
            if not all(row["applied"] for row in applied):
                raise _NotAllApplied
    except _NotAllApplied:
        response.refresh_from_db()
        return None
    except Exception as e:
        logger.error(
            "on_submit_apply_failed", response=str(response.pk), error=e, exc_info=True
        )
        response.refresh_from_db()
        return None
    emit_quick_form_event(response, "closed")
    return applied


def _on_submit_outcome(response, user, evaluation) -> str | None:
    """For a draft with on-accept targets: "apply" when submitting will write
    them at once, "review" when it goes to a reviewer. Read from the answers as
    they stand, not the last persisted evaluation."""
    # Whoever submits decides the path, so only they get an answer.
    if (
        user is None
        or response.status != QuickFormResponse.Status.DRAFT
        or not response.quick_form.on_accept
        or not response.is_requester(user)
        # Planning costs queries: worth it only once Submit can be clicked.
        or not evaluation["progress"]["complete"]
    ):
        return None
    response.computed_values = evaluation["computed_values"]
    response.computed_outcome = evaluation["computed_outcome"]
    scored_complete = evaluation["context"]["response"]["scored_complete"]
    return "apply" if _applies_on_submit(response, user, scored_complete) else "review"


def _self_validation_allowed(response) -> bool:
    """The escape hatch for small organisations. Never in a personal folder: its owner
    holds analyst there, so they would raise and approve unseen."""
    from iam.models import Folder

    if response.folder.content_type == Folder.ContentType.PERSONAL:
        return False
    return general_setting_is_enabled("allow_self_validation")


def _can_review(user, response):
    """Holds `approve` on the folder and is not the requester."""
    if not RoleAssignment.is_access_allowed(
        user=user,
        perm=Permission.objects.get(codename="approve_quickformresponse"),
        folder=response.folder,
    ):
        return False
    if _self_validation_allowed(response):
        return True
    return not response.is_requester(user)


def quick_form_response_content(response, user=None):
    """Everything the fill view needs in one call: ordered pages with translated
    questions, the answers dict, hidden pages, progress, score and outcome. Shared by
    the reviewer surface and the requester's own, so the two cannot drift."""
    from core.cel_service import evaluate_quick_form
    from core.quick_form_ratings import ratings_for_display
    from core.utils import build_answers_dict

    evaluation = evaluate_quick_form(response, persist=False)
    subject = response.subject_summary(user)
    subject_readable = bool(subject and subject["str"] is not None)
    hidden = set(evaluation["hidden_pages"])
    pages = []
    for page in (
        QuickFormPage.objects.filter(quick_form_id=response.quick_form_id)
        .prefetch_related("questions__choices")
        .order_by("order")
    ):
        pages.append(
            {
                "id": str(page.id),
                "urn": page.urn,
                "ref_id": page.ref_id,
                "name": page.get_name_translated,
                "description": page.get_description_translated,
                "order": page.order,
                "hidden": page.urn in hidden,
                "facts": page.facts or [],
                "questions": page.get_questions_translated() or {},
            }
        )
    answers = build_answers_dict(
        response.answers.select_related("question").prefetch_related("selected_choices")
    )
    attachments = attachments_for(response.answers.all())
    references = _reference_labels(response, user)
    return Response(
        {
            "id": str(response.id),
            "name": response.name,
            "status": response.status,
            "quick_form": {
                "id": str(response.quick_form_id),
                "name": response.quick_form.get_name_translated,
                "description": response.quick_form.get_description_translated,
                "outcomes_definition": response.quick_form.outcomes_definition,
                "scores_definition": response.quick_form.scores_definition,
                "subject_question_urn": response.quick_form.subject_question_urn,
            },
            "pages": pages,
            "answers": answers,
            "attachments": attachments,
            "references": references,
            # Rating outcomes with their points, labels in the active language.
            "ratings": ratings_for_display(
                response.quick_form, evaluation.get("ratings") or []
            ),
            "produced_objects": response.produced_objects or [],
            "hidden_pages": evaluation["hidden_pages"],
            "missing_required": evaluation["missing_required"],
            "progress": evaluation["progress"],
            "score": evaluation["score"],
            "computed_outcome": evaluation["computed_outcome"],
            "computed_values": evaluation["computed_values"],
            # Until then an unanswered page scores 0: values read as results.
            "scored_complete": evaluation["context"]["response"]["scored_complete"],
            # Off on a publication by default (it may reach the vendor itself);
            # always on for an assessment started from the object, filled in-house.
            "projection": project(
                response.quick_form.on_accept,
                evaluation["computed_values"],
                evaluation["computed_outcome"],
                ready=evaluation["context"]["response"]["scored_complete"],
                score=evaluation["score"],
            )
            if response.quick_form.on_accept
            and (response.publication is None or response.publication.show_projection)
            else [],
            "subject": subject,
            # The subject's records the pages show: only to who may view it.
            "facts": facts_for(response) if subject_readable else {},
            "applications": [
                {
                    "target": a.target,
                    "label": getattr(get_target(a.target), "label", a.target),
                    # Values and note only for a caller who may view the subject.
                    "previous": a.previous_display if subject_readable else None,
                    "new": a.new_display if subject_readable else None,
                    "overridden": a.overridden,
                    "note": a.note if subject_readable else None,
                    # No `applied_by`: this payload also reaches requesters, and
                    # who decided is the reviewers' business (the log keeps it).
                    "applied_at": a.created_at,
                }
                for a in response.applications.all()
            ],
            "can_edit_answers": response.status == QuickFormResponse.Status.DRAFT
            and (user is None or response.is_requester(user)),
            "on_submit": _on_submit_outcome(response, user, evaluation),
            # Whether this viewer may decide. Computed here so the action bar shows
            # what the server will actually accept instead of 403ing on click.
            "can_review": _can_review(user, response) if user is not None else False,
            "started_at": response.started_at,
            "submitted_at": response.submitted_at,
            "observation": response.observation,
        }
    )


def my_request_row(r):
    """One row of a requester's own list: enough to decide what to open next."""
    return {
        "id": str(r.id),
        "ref_id": r.ref_id,
        "name": r.name,
        "status": r.status,
        "resolution": r.resolution,
        "quick_form": r.quick_form.name,
        "publication": r.publication.name if r.publication_id else None,
        "cloned_from": r.cloned_from.ref_id if r.cloned_from_id else None,
        "score": r.score,
        "computed_outcome": r.computed_outcome,
        "computed_values": r.computed_values,
        "progress": {
            "answered_count": r.answers.exclude(Answer.empty_value_q()).count(),
            "total_count": Question.objects.filter(
                page__quick_form_id=r.quick_form_id
            ).count(),
        },
        "due_date": r.due_date,
        "submitted_at": r.submitted_at,
        "updated_at": r.updated_at,
    }


def entitled_quick_form_publications(user):
    """Publications `user` may file against: enabled, and either targeted at one of
    their groups or untargeted.

    Audience entitlement is the access control for filing a request, so this
    deliberately bypasses IAM folder scoping — a requester is not expected to hold
    any role on the domain their response lands in.
    """
    return (
        QuickFormPublication.objects.filter(enabled=True)
        .filter(
            Q(audience_groups__in=user.user_groups.all())
            | Q(audience_groups__isnull=True)
        )
        .select_related("quick_form", "folder", "submission_folder")
        .distinct()
        .order_by("order", "name")
    )


def start_quick_form_response(
    user, publication=None, subject_id=None, *, quick_form=None, folder=None
):
    """Create `user`'s response for `publication`, or hand back the draft they
    already have. Returns (response, resumed).

    Without a publication, `quick_form` and `folder` say what is filled and where
    it lands: an assessment started from the object itself, under the caller's
    own rights on that folder (checked by the caller).

    With `subject_id`, the form's subject question is pre-answered with it, checked
    like any answer the requester could give, and only a draft about that same
    subject is resumed. Raises ReferenceError_ when the form has no subject
    question or the requester could not have picked that object.

    Built through the ORM rather than the write serializer: that serializer checks
    `add_quickformresponse` on the target folder, the permission a requester is
    precisely not expected to hold. Nothing here is user input — form, domain and
    reviewers all come from the publication, and entitlement is the caller's job to
    check before calling.
    """
    from core.object_references import ReferenceError_, validate_ids

    if publication is not None:
        quick_form, folder = publication.quick_form, publication.target_folder
    requester = Actor.objects.filter(user=user, entity__isnull=True).first()
    subject_question = None
    if subject_id is not None:
        probe = QuickFormResponse(quick_form=quick_form, folder=folder)
        subject_question = probe.subject_question()
        if subject_question is None:
            raise ReferenceError_("formHasNoSubjectQuestion")
        validate_ids(
            subject_question,
            folder,
            [str(subject_id)],
            user=user,
        )

    with transaction.atomic():
        multiple = publication is not None and publication.allow_multiple_drafts
        if requester is not None and not multiple:
            # Inside the transaction, and serialised on the requester's own Actor row.
            # A double click, or a tile clicked in two tabs, otherwise has both requests
            # find no draft and create one each — and `respondents` is an M2M, so no
            # unique constraint can catch it afterwards.
            Actor.objects.select_for_update().filter(pk=requester.pk).first()
            drafts = QuickFormResponse.objects.filter(
                publication=publication,
                quick_form=quick_form,
                status=QuickFormResponse.Status.DRAFT,
                respondents=requester,
            )
            if subject_id is not None:
                # A draft about another vendor is not the one being asked for.
                drafts = drafts.filter(subject_object_id=subject_id)
            draft = drafts.order_by("-created_at").first()
            if draft is not None:
                return draft, True

        response = QuickFormResponse.objects.create(
            name=publication.name if publication else quick_form.name,
            quick_form=quick_form,
            folder=folder,
            publication=publication,
            subject_locked=subject_question is not None,
            # Self-service has no "not started yet": the requester is filling it now,
            # and there are no respondents to notify — they are the respondent.
            started_at=timezone.now(),
        )
        response.seed_answers()
        if requester is not None:
            response.respondents.set([requester])
        reviewers = list(publication.default_reviewers.all()) if publication else []
        if reviewers:
            response.reviewers.set(reviewers)
        if subject_question is not None:
            Answer.objects.filter(response=response, question=subject_question).update(
                value=[str(subject_id)]
            )
            response.recompute()
    return response, False


class MyRequestViewSet(viewsets.ViewSet):
    """The requester's own surface, authorised by respondent membership.

    Someone who files through a publication holds no `view`/`change`/`delete` on the
    domain their response lands in — that is the whole point of the tier — so the
    ordinary response viewset 403s them out of their own request. Every action here
    resolves the row through `_own_response`, which is the authorisation: you may act
    on a response you are a respondent on, and on no other.

    Deliberately narrow. Reviewer transitions (claim, accept, reject, request changes)
    are not reachable here; they stay on QuickFormResponseViewSet under ordinary
    folder RBAC, because reviewers are privileged users by construction.
    """

    def _own_response(self, request, pk):
        actors = Actor.get_all_for_user(request.user)
        return (
            QuickFormResponse.objects.filter(pk=pk, respondents__in=actors)
            .select_related("quick_form", "folder", "publication")
            .distinct()
            .first()
        )

    def retrieve(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(QuickFormResponseReadSerializer(response).data)

    @action(detail=True, name="Fill payload for the caller's own request")
    def content(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return quick_form_response_content(response, request.user)

    @action(detail=True, methods=["patch"], name="Answer the caller's own request")
    def answers(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        # Applied directly rather than through the write serializer: that serializer
        # checks `change_quickformresponse` on the folder, which a requester does not
        # hold. The authorisation here is respondent membership, already established.
        from core.utils import apply_answers_dict

        answers = request.data.get("answers") or {}
        if not isinstance(answers, dict):
            return Response(
                {"answers": "must be an object keyed by URN"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        questions_by_urn = {
            q.urn: q
            for q in Question.objects.filter(
                page__quick_form_id=response.quick_form_id
            ).prefetch_related("choices")
        }
        unknown = set(answers) - set(questions_by_urn)
        if unknown:
            return Response(
                {"answers": f"unknown question urn(s): {sorted(unknown)[:3]}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if response.changes_locked_subject(answers):
            return Response(
                {"error": "subjectLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        with transaction.atomic():
            apply_answers_dict(
                "response", response, questions_by_urn, answers, user=request.user
            )
            response.refresh_title_from_answers()
        response.refresh_from_db()
        return Response(quick_form_response_content(response, request.user).data)

    @action(detail=True, methods=["post"], name="Submit the caller's own request")
    def submit(self, request, pk=None):
        from core.cel_service import evaluate_quick_form
        from core.tasks import send_quick_form_submitted_notification

        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "invalidTransition", "from": response.status},
                status=status.HTTP_400_BAD_REQUEST,
            )
        evaluation = evaluate_quick_form(response, persist=True)
        if not evaluation["progress"]["complete"]:
            return Response(
                {
                    "error": "responseIncomplete",
                    "progress": evaluation["progress"],
                    "missing_required": evaluation["missing_required"],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.status = QuickFormResponse.Status.SUBMITTED
        response.submitted_at = timezone.now()
        response.submitted_by = request.user
        response.observation = None
        update_fields = [
            "status",
            "submitted_at",
            "submitted_by",
            "observation",
            "updated_at",
        ]
        update_fields += freeze_facts(response)
        sla_due = _outcome_sla_due_date(response)
        if sla_due is not None and (
            response.due_date is None or sla_due < response.due_date
        ):
            response.due_date = sla_due
            update_fields.append("due_date")
        response.save(update_fields=update_fields)
        emit_quick_form_submitted(response)
        applied = _close_on_submit(response, request.user, evaluation)
        if applied is None:
            # Nobody to notify when nothing is left to review.
            transaction.on_commit(
                lambda pk=response.pk: send_quick_form_submitted_notification(pk)
            )
        data = QuickFormResponseReadSerializer(response).data
        if applied is not None:
            data = {**data, "on_accept": applied}
        return Response(data)

    @action(
        detail=True,
        methods=["post"],
        url_path="attachments",
        parser_classes=[MultiPartParser, FormParser],
        name="Attach a file to the caller's own request",
    )
    def attachments(self, request, pk=None):
        """Same upload rules as the reviewer path; the gate is respondent
        membership rather than folder RBAC, and only a draft accepts files."""
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        answer = answer_for_upload(response, request.data.get("question"))
        if answer is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"error": "noFile"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            attachment = add_attachment(answer, upload, request.user)
        except AttachmentError as e:
            return Response(
                {"error": e.code, "detail": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.recompute()
        return Response(
            serialize_attachment(attachment), status=status.HTTP_201_CREATED
        )

    @action(
        detail=True,
        methods=["get"],
        url_path="reference-options",
        name="Objects an object-reference question may point at",
    )
    def reference_options(self, request, pk=None):
        """Options for one object-reference question on this request."""
        from core.object_references import ReferenceError_, options_for

        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        question = Question.objects.filter(
            page__quick_form_id=response.quick_form_id,
            urn=request.query_params.get("question"),
            type=Question.Type.OBJECT_REFERENCE,
        ).first()
        if question is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            return Response(
                options_for(
                    question,
                    response.folder,
                    request.query_params.get("search", ""),
                    user=request.user,
                    subject=response.subject,
                )
            )
        except ReferenceError_ as e:
            logger.warning("Bad object-reference question config", error=e)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)

    @action(
        detail=True,
        methods=["get"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)/download",
        name="Read back a file on the caller's own request",
    )
    def download_attachment(self, request, pk=None, attachment_id=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return serve_attachment(attachment)

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)",
        name="Remove a file from the caller's own request",
    )
    def remove_attachment(self, request, pk=None, attachment_id=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if attachment.promoted_to_id:
            return Response(
                {"error": "alreadyPromoted"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment.delete()
        response.recompute()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], name="Abandon the caller's own request")
    def drop(self, request, pk=None):
        """Drop is the requester abandoning their own request. It is not a rejection
        — that verdict is the reviewer's — so it closes with its own resolution."""
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status not in (
            QuickFormResponse.Status.SUBMITTED,
            QuickFormResponse.Status.IN_REVIEW,
        ):
            return Response(
                {"error": "invalidTransition", "from": response.status},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.status = QuickFormResponse.Status.CLOSED
        response.resolution = QuickFormResponse.Resolution.DROPPED
        response.assignee = None
        observation = request.data.get("observation")
        if observation is not None:
            response.observation = observation
        response.save(
            update_fields=[
                "status",
                "resolution",
                "assignee",
                "observation",
                "updated_at",
            ]
        )
        return Response(QuickFormResponseReadSerializer(response).data)

    @action(detail=True, methods=["post"], name="Clone the caller's own request")
    def clone(self, request, pk=None):
        """A clone is a new request that happens to descend from an old one: all
        answers copied, a fresh reference, and `cloned_from` recording the chain —
        DER.000055 exists because DER.000012 was rejected. Contrast request-changes,
        which reopens the *same* request and keeps its reference."""
        source = self._own_response(request, pk)
        if source is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            clone = QuickFormResponse.objects.create(
                name=source.name,
                description=source.description,
                quick_form=source.quick_form,
                folder=source.folder,
                publication=source.publication,
                cloned_from=source,
                # A copy is about the same object.
                subject_locked=source.subject_locked,
            )
            clone.seed_answers()
            clone.respondents.set(source.respondents.all())
            clone.reviewers.set(source.reviewers.all())
            answers_by_question = {
                a.question_id: a
                for a in Answer.objects.filter(response=clone).select_related(
                    "question"
                )
            }
            through = []
            for original in Answer.objects.filter(response=source).prefetch_related(
                "selected_choices"
            ):
                target = answers_by_question.get(original.question_id)
                if target is None:
                    continue
                target.value = original.value
                target.save(update_fields=["value"])
                for choice in original.selected_choices.all():
                    through.append(
                        Answer.selected_choices.through(
                            answer_id=target.id, questionchoice_id=choice.id
                        )
                    )
            if through:
                Answer.selected_choices.through.objects.bulk_create(
                    through, ignore_conflicts=True
                )
            clone.refresh_from_db()
            clone.recompute()
        return Response(
            {
                "redirect": f"/quick-form-responses/{clone.id}",
                "ref_id": clone.ref_id,
                "cloned_from": source.ref_id,
            },
            status=status.HTTP_201_CREATED,
        )

    def destroy(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if not response.is_deletable(request.user):
            return Response(
                {"error": "onlyDraftsCanBeDeleted", "status": response.status},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def list(self, request):
        """The caller's own requests, drafts first. Not folder-scoped — this is the
        only way back to a draft — and narrower than folder scoping in the other
        direction: it can never surface someone else's request."""
        actors = Actor.get_all_for_user(request.user)
        # Ordered in the database so the rows a page contains are stable: sorting the
        # page after slicing would give a different answer per offset.
        responses = (
            QuickFormResponse.objects.filter(respondents__in=actors)
            .select_related("quick_form", "folder", "publication")
            .distinct()
            .annotate(
                status_rank=Case(
                    When(status=QuickFormResponse.Status.DRAFT, then=Value(0)),
                    When(status=QuickFormResponse.Status.SUBMITTED, then=Value(1)),
                    When(status=QuickFormResponse.Status.IN_REVIEW, then=Value(2)),
                    When(status=QuickFormResponse.Status.CLOSED, then=Value(3)),
                    default=Value(4),
                    output_field=IntegerField(),
                )
            )
            .order_by("status_rank", "-updated_at", "id")
        )
        paginator = CustomLimitOffsetPagination()
        page = paginator.paginate_queryset(responses, request, view=self)
        return paginator.get_paginated_response(
            [my_request_row(r) for r in (page if page is not None else responses)]
        )


class QuickFormPublicationViewSet(BaseModelViewSet):
    """Authoring CRUD is ordinary folder-scoped RBAC. The three audience actions
    below are not: they are the elevated path that lets someone file and follow a
    request without any role on the domain the response lands in.

    They deliberately avoid `get_object()` and `get_queryset()` — both enforce the
    folder scoping we are stepping around — and authorise on audience membership
    instead, exactly as PortalViewSet does for entitled portals. `RBACPermissions.
    has_permission` is a no-op, so no model-level gate fires on the way in.
    """

    model = QuickFormPublication
    filterset_fields = ["folder", "quick_form", "enabled"]
    search_fields = ["name", "description"]

    def _entitled_queryset(self, request):
        return entitled_quick_form_publications(request.user)

    @action(detail=False, url_path="on-accept-targets", name="Apply-on-accept targets")
    def on_accept_targets(self, request):
        from core.quick_form_apply import target_choices

        return Response(target_choices())

    @action(detail=False, name="Publications the caller may file against")
    def mine(self, request):
        return Response(
            [
                {
                    "id": str(publication.id),
                    "name": publication.name,
                    "description": publication.description,
                    "icon": publication.icon,
                    "quick_form": {
                        "id": str(publication.quick_form_id),
                        "name": publication.quick_form.name,
                    },
                    "domain": str(publication.target_folder),
                    # Lets an object page offer "assess" for the publications
                    # that write to it.
                    "targets": targets_of(publication.quick_form),
                }
                for publication in self._entitled_queryset(request)
            ]
        )

    @action(detail=True, methods=["post"], name="Start or resume a request")
    def start(self, request, pk=None):
        """Create the caller's response for this publication, or hand back the draft
        they already have.

        The elevated step: the row is built through the ORM rather than the write
        serializer, because that serializer checks `add_quickformresponse` on the
        target folder — the very permission a requester is not expected to hold.
        Nothing here is user input: the form, the domain and the reviewers all come
        from the publication, and entitlement was checked above.
        """
        publication = self._entitled_queryset(request).filter(pk=pk).first()
        if publication is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        from core.object_references import ReferenceError_

        try:
            response_object, resumed = start_quick_form_response(
                request.user, publication, subject_id=request.data.get("subject")
            )
        except ReferenceError_ as e:
            logger.info("Rejected request subject", error=e.detail or e.code)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "redirect": f"/quick-form-responses/{response_object.id}",
                "resumed": resumed,
                "ref_id": response_object.ref_id,
            }
        )


class QuickFormResponseViewSet(BaseModelViewSet):
    """Filled instances of a quick form. Regular RBAC only: respondents are
    the notification audience, not a grant."""

    model = QuickFormResponse
    filterset_fields = [
        "folder",
        "quick_form",
        "status",
        "respondents",
        "reviewers",
        "assignee",
        "resolution",
        # Outcome rows are the queryable projection of `computed_outcome`, which is
        # a JSON blob django-filter cannot reach.
        "outcomes__ref_id",
        "subject_content_type",
        "subject_object_id",
    ]
    search_fields = ["name", "description"]
    permission_overrides = {
        "awaiting_conversion": "view_quickformresponse",
        "content": "view_quickformresponse",
        "accept_preview": "view_quickformresponse",
        "set_status": "view_quickformresponse",
        "start": "change_quickformresponse",
        "status": "view_quickformresponse",
    }

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("folder", "quick_form")
            .prefetch_related("respondents", "reviewers")
        )
        if self.request.query_params.get("mine") in ("true", "1"):
            user_actors = Actor.get_all_for_user(self.request.user)
            qs = qs.filter(respondents__in=user_actors).distinct()
        # What the responses record, whatever form they came from: `processing.dpia`
        # lists every DPIA, clones and custom templates included.
        if target := self.request.query_params.get("target"):
            from core.quick_form_apply import forms_with_target

            qs = qs.filter(quick_form__in=forms_with_target(target))
        return qs

    def destroy(self, request, *args, **kwargs):
        """Deletion is narrow by design. A draft may be deleted; past that, only an
        administrator may delete (e.g. test answers). Others drop the request, which
        leaves a record."""
        response = self.get_object()
        if not response.is_deletable(request.user):
            return Response(
                {
                    "error": "closedRequestsAreAdminOnly"
                    if response.status == QuickFormResponse.Status.CLOSED
                    else "onlyDraftsCanBeDeleted",
                    "status": response.status,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)

    @action(
        detail=True,
        methods=["post"],
        url_path="attachments",
        parser_classes=[MultiPartParser, FormParser],
        name="Attach a file to an answer",
    )
    def attachments(self, request, pk):
        """Reviewer-side upload. The requester's equivalent lives on
        MyRequestViewSet; only the gate differs, the rules are shared."""
        response = self.get_object()
        if response.status == QuickFormResponse.Status.CLOSED:
            # Attaching re-scores, moving the outcome the decision rested on.
            return Response(
                {"error": "responseClosed"}, status=status.HTTP_400_BAD_REQUEST
            )
        answer = answer_for_upload(response, request.data.get("question"))
        if answer is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"error": "noFile"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            attachment = add_attachment(answer, upload, request.user)
        except AttachmentError as e:
            return Response(
                {"error": e.code, "detail": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.recompute()
        return Response(
            serialize_attachment(attachment), status=status.HTTP_201_CREATED
        )

    @action(
        detail=True,
        methods=["post"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)/promote",
        name="Promote an attachment to evidence",
    )
    def promote_attachment(self, request, pk, attachment_id=None):
        """A reviewer decides this file is worth keeping. Creates the evidence and
        its first revision; on an audit answer it also lands on the requirement."""
        response = self.get_object()
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        evidence, created = promote_to_evidence(attachment, request.user)
        if evidence is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "evidence": str(evidence.id),
                "name": evidence.name,
                "created": created,
            }
        )

    @action(
        detail=True,
        methods=["get"],
        url_path="reference-options",
        name="Objects an object-reference question may point at",
    )
    def reference_options(self, request, pk):
        """Options for one object-reference question on this request."""
        from core.object_references import ReferenceError_, options_for

        # `search` narrows the options below, not the request being looked up.
        response = self.get_object_unfiltered()
        question = Question.objects.filter(
            page__quick_form_id=response.quick_form_id,
            urn=request.query_params.get("question"),
            type=Question.Type.OBJECT_REFERENCE,
        ).first()
        if question is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            return Response(
                options_for(
                    question,
                    response.folder,
                    request.query_params.get("search", ""),
                    user=request.user,
                    subject=response.subject,
                )
            )
        except ReferenceError_ as e:
            logger.warning("Bad object-reference question config", error=e)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)

    @action(
        detail=True,
        methods=["get"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)/download",
        name="Open a file attached to this request",
    )
    def download_attachment(self, request, pk, attachment_id=None):
        """Needs no more than the view right `get_object` established."""
        response = self.get_object()
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return serve_attachment(attachment)

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)",
        name="Remove an attachment",
    )
    def remove_attachment(self, request, pk, attachment_id=None):
        response = self.get_object()
        if response.status == QuickFormResponse.Status.CLOSED:
            return Response(
                {"error": "responseClosed"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if attachment.promoted_to_id:
            # The evidence now depends on these bytes.
            return Response(
                {"error": "alreadyPromoted"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment.delete()
        response.recompute()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=False, url_path="awaiting-conversion", name="Accepted but unconverted"
    )
    def awaiting_conversion(self, request):
        """Accepted requests that produced nothing: the reconciliation worklist.

        A run that never started leaves no trace, so this reads the outcome rather than
        the machinery.
        """
        from django.contrib.contenttypes.models import ContentType

        produced = ProducedObjectLink.objects.filter(
            source_content_type=ContentType.objects.get_for_model(QuickFormResponse),
            source_object_id=models.OuterRef("pk"),
        )
        rows = list(
            self.get_queryset()
            .filter(
                status=QuickFormResponse.Status.CLOSED,
                resolution=QuickFormResponse.Resolution.ACCEPTED,
            )
            .annotate(has_produced=Exists(produced))
            .filter(has_produced=False)
            # Applying on accept (a vendor's tier…) is the conversion.
            .exclude(applications__isnull=False)
            .select_related("quick_form", "folder")
            .order_by("-updated_at")
        )
        return Response(
            {
                "count": len(rows),
                "results": [
                    {
                        "id": str(r.id),
                        "ref_id": r.ref_id,
                        "name": r.name,
                        "quick_form": r.quick_form.name,
                        "folder": r.folder.name,
                        "closed_at": r.updated_at,
                    }
                    for r in rows
                ],
            }
        )

    @action(detail=True, url_path="suggested-actions", name="Supervised actions")
    def suggested_actions(self, request, pk):
        """Manual workflows offered for this request.

        The reactive path decides for itself; this is the other half — the reviewer
        has read the request and commits to a sequence. The outcomes its own answers
        produced are what select which sequences are worth offering, so the list is a
        suggestion rather than a menu.
        """
        from automation.workflows.supervised import suggested_actions

        response = self.get_object()
        folder_ids = [f.id for f in response.folder.get_parent_folders()] + [
            response.folder_id
        ]
        return Response(suggested_actions(response, "quick_form_response", folder_ids))

    @action(detail=True, methods=["post"], url_path="run-action", name="Run an action")
    def run_action(self, request, pk):
        """Run one of the offered sequences against this request.

        Only a version this request actually offers may be started, so the endpoint
        cannot be used to point an arbitrary workflow at an arbitrary object.
        """
        from automation.workflows.engine import EngineError
        from automation.workflows.models import WorkflowNode, WorkflowVersion
        from automation.workflows.supervised import (
            run_supervised_action,
            suggested_actions,
        )

        response = self.get_object()
        # A supervised sequence acts on the request the way a decision does — same gate.
        denied = self._deciding_denied(request, response)
        if denied is not None:
            return denied
        folder_ids = [f.id for f in response.folder.get_parent_folders()] + [
            response.folder_id
        ]
        offered = suggested_actions(response, "quick_form_response", folder_ids)
        wanted = str(request.data.get("version") or "")
        match = next((o for o in offered if o["version"] == wanted), None)
        if match is None:
            return Response(
                {"error": "actionNotOffered"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            instance = run_supervised_action(
                response,
                "quick_form_response",
                WorkflowVersion.objects.get(pk=match["version"]),
                WorkflowNode.objects.get(pk=match["entry_node"]),
                request.user,
            )
        except EngineError as e:
            return Response(
                {"error": e.user_message}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(
            {
                "instance": str(instance.id),
                "status": instance.status,
                "workflow": match["name"],
            }
        )

    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(QuickFormResponse.Status.choices))

    @action(detail=True, methods=["get"], name="Quick form response content")
    def content(self, request, pk):
        return quick_form_response_content(self.get_object(), request.user)

    @action(detail=True, methods=["post"], name="Start quick form response")
    def start(self, request, pk):
        """Mark the response as started and notify the respondents. Idempotent
        on the timestamp; notifications are sent on every call."""
        from core.tasks import send_quick_form_started_notification

        response = self.get_object()
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseNotInProgress"}, status=status.HTTP_400_BAD_REQUEST
            )
        if response.started_at is None:
            response.started_at = timezone.now()
            response.save(update_fields=["started_at"])
        transaction.on_commit(
            lambda pk=response.pk: send_quick_form_started_notification(pk)
        )
        return Response(QuickFormResponseReadSerializer(response).data)

    # (from, to) -> config, the whole lifecycle in one table.
    #   check_completion: every visible required question must be answered
    #   observation: "clear" drops it, "optional" keeps it
    #   resolution: written to `resolution` when the request closes
    #   actor: who may drive it — "requester" transitions are also reachable
    #          through the audience-scoped MyRequestViewSet
    #   unlocks: hands authoring back to the requester
    TRANSITIONS = {
        ("draft", "submitted"): {
            "check_completion": True,
            "observation": "clear",
            "actor": "requester",
        },
        # Claiming is optional: a quick decision should not require it first.
        ("submitted", "in_review"): {"observation": "optional", "actor": "reviewer"},
        ("submitted", "closed"): {"observation": "optional", "actor": "reviewer"},
        ("submitted", "draft"): {
            "observation": "optional",
            "actor": "reviewer",
            "unlocks": True,
        },
        ("in_review", "closed"): {"observation": "optional", "actor": "reviewer"},
        ("in_review", "draft"): {
            "observation": "optional",
            "actor": "reviewer",
            "unlocks": True,
        },
        # Release: back to the open queue, assignee cleared.
        ("in_review", "submitted"): {"observation": "optional", "actor": "reviewer"},
    }

    # Reject is the reviewer's act, drop is the requester's; neither substitutes for
    # the other, so they are separate resolutions on the same closing transition.
    #: What a *reviewer* may put on a closing transition. The model defines four
    #: resolutions, but only two are a person's to choose here: `DROPPED` belongs to the
    #: requester and is set by `MyRequestViewSet.drop`, and `AUTO` means no person
    #: decided, so a person selecting it would be a lie in the register.
    REVIEWER_RESOLUTIONS = {
        QuickFormResponse.Resolution.ACCEPTED,
        QuickFormResponse.Resolution.REJECTED,
    }

    def _deciding_denied(self, request, response):
        """Error Response when this person may not decide, else None."""
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="approve_quickformresponse"),
            folder=response.folder,
        ):
            return Response(
                {"error": "approvalPermissionRequired"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if response.is_requester(request.user) and not _self_validation_allowed(
            response
        ):
            return Response(
                {"error": "selfValidationNotAllowed"},
                status=status.HTTP_403_FORBIDDEN,
            )
        return None

    @action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request, pk):
        from core.cel_service import evaluate_quick_form
        from core.tasks import (
            send_quick_form_reopened_notification,
            send_quick_form_submitted_notification,
        )

        response = self.get_object()
        new_status = request.data.get("status")
        if new_status not in QuickFormResponse.Status.values:
            return Response(
                {"error": "invalidStatus"}, status=status.HTTP_400_BAD_REQUEST
            )
        config = self.TRANSITIONS.get((response.status, new_status))
        if config is None:
            return Response(
                {
                    "error": "invalidTransition",
                    "from": response.status,
                    "to": new_status,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if config.get("actor") == "reviewer":
            denied = self._deciding_denied(request, response)
            if denied is not None:
                return denied
        elif config.get("actor") == "requester" and not response.is_requester(
            request.user
        ):
            # Folder rights let a reviewer read and route a request, not put it forward
            # on someone else's behalf.
            return Response(
                {"error": "onlyRequesterCanSubmit"}, status=status.HTTP_403_FORBIDDEN
            )
        evaluation = None
        if config.get("check_completion"):
            evaluation = evaluate_quick_form(response, persist=True)
            if not evaluation["progress"]["complete"]:
                return Response(
                    {
                        "error": "responseIncomplete",
                        "progress": evaluation["progress"],
                        "missing_required": evaluation["missing_required"],
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        observation = request.data.get("observation")
        if config.get("observation") == "clear":
            response.observation = None
        elif observation is not None:
            response.observation = observation

        resolution = request.data.get("resolution") or ""
        overrides = request.data.get("overrides") or {}
        planned = None
        if new_status == QuickFormResponse.Status.CLOSED:
            if resolution not in self.REVIEWER_RESOLUTIONS:
                return Response(
                    {
                        "error": "resolutionRequired",
                        "choices": sorted(self.REVIEWER_RESOLUTIONS),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if resolution == QuickFormResponse.Resolution.ACCEPTED and overrides:
                from core.quick_form_apply import plan

                if not isinstance(overrides, dict):
                    return Response(
                        {"error": "invalidOverride"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                planned = plan(response, request.user, overrides)
                for item in planned:
                    proposal = item["proposal"]
                    if (
                        item["target"] in overrides
                        and not proposal.ok
                        and proposal.reason != "targetNotApplicable"
                    ):
                        return Response(
                            {
                                "error": "invalidOverride",
                                "target": item["target"],
                                "reason": proposal.reason,
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
            response.resolution = resolution
        elif response.resolution:
            # Reopening clears the verdict: the request is live again.
            response.resolution = ""

        previous_status = response.status
        response.status = new_status
        update_fields = ["status", "resolution", "observation", "updated_at"]

        if new_status == QuickFormResponse.Status.CLOSED:
            # Who actually decided, as opposed to who picked it up: an exception raised
            # from this request needs an approver, and `assignee` is optional.
            response.decided_by = request.user
            update_fields.append("decided_by")
        elif response.decided_by_id is not None:
            # Reopened: the verdict is withdrawn, so its author is too.
            response.decided_by = None
            update_fields.append("decided_by")

        if new_status == QuickFormResponse.Status.IN_REVIEW:
            claimer = Actor.objects.filter(
                user=request.user, entity__isnull=True
            ).first()
            if claimer is not None:
                response.assignee = claimer
                update_fields.append("assignee")
        elif (
            response.status != QuickFormResponse.Status.CLOSED
            and response.assignee_id is not None
        ):
            # Released or sent back: nobody is working it any more.
            response.assignee = None
            update_fields.append("assignee")

        # A release (`in_review -> submitted`) is not a submission: recording the
        # reviewer as `submitted_by` would bar them from ever deciding it.
        is_real_submission = (
            new_status == QuickFormResponse.Status.SUBMITTED
            and previous_status == QuickFormResponse.Status.DRAFT
        )
        if is_real_submission:
            response.submitted_at = timezone.now()
            # Who pressed submit, not who created the row: the two differ whenever a
            # response is reassigned, and the reviewer set is derived against it.
            response.submitted_by = request.user
            update_fields += ["submitted_at", "submitted_by"]
            update_fields += freeze_facts(response)
            sla_due = _outcome_sla_due_date(response)
            # Most urgent wins, and an outcome never loosens a date a human set.
            if sla_due is not None and (
                response.due_date is None or sla_due < response.due_date
            ):
                response.due_date = sla_due
                update_fields.append("due_date")
        elif new_status == QuickFormResponse.Status.DRAFT:
            # Sent back: the pages read the subject live again until resubmitted.
            response.facts_snapshot = None
            update_fields.append("facts_snapshot")
        response.save(update_fields=update_fields)

        on_accept = None
        if (
            new_status == QuickFormResponse.Status.CLOSED
            and response.resolution == QuickFormResponse.Resolution.ACCEPTED
        ):
            from core.quick_form_apply import apply_on_accept

            on_accept = apply_on_accept(response, request.user, overrides, planned)

        if is_real_submission:
            emit_quick_form_submitted(response)
            on_accept = _close_on_submit(response, request.user, evaluation)
            if on_accept is None:
                transaction.on_commit(
                    lambda pk=response.pk: send_quick_form_submitted_notification(pk)
                )
        elif new_status == QuickFormResponse.Status.CLOSED:
            # The decision is the interesting moment: `resolution` is on the payload, so
            # a workflow waits for "accepted" rather than for "no longer open".
            emit_quick_form_event(response, "closed")
        elif (
            new_status == QuickFormResponse.Status.DRAFT
            and response.started_at is not None
        ):
            transaction.on_commit(
                lambda pk=response.pk: send_quick_form_reopened_notification(pk)
            )
        data = QuickFormResponseReadSerializer(
            response, context={"request": request}
        ).data
        if on_accept is not None:
            data = {**data, "on_accept": on_accept}
        return Response(data)

    @action(detail=True, methods=["get"], url_path="accept-preview")
    def accept_preview(self, request, pk):
        """What accepting would write through the publication's targets, for
        this reviewer: proposed values, or why a target would write nothing."""
        from core.quick_form_apply import plan, serialize_plan

        response = self.get_object()
        return Response(serialize_plan(plan(response, request.user)))
