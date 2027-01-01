from django.db.utils import OperationalError, ProgrammingError
from openpyxl import Workbook
from openpyxl.styles import Alignment
import csv
import functools
import mimetypes
import re
from django_filters.filterset import filterset_factory
from django_filters.utils import try_dbfield
from django import forms
import subprocess
import os
import uuid
from collections.abc import Iterable, Sequence
from typing import Tuple
from django.db.models import (
    F,
    CharField,
    Q,
    Value,
    Subquery,
    OuterRef,
    When,
    Case,
    ForeignKey,
    OneToOneField,
    ManyToManyField,
    ProtectedError,
    QuerySet,
    Prefetch,
    Count,
    BooleanField,
)
from django.db.models.functions import Coalesce, Concat
from django.contrib.contenttypes.models import ContentType

from collections import defaultdict, deque
from uuid import UUID
import django_filters as df

import magic


import pandas as pd
import io

from django.db.models.functions import Lower

from webhooks.service import dispatch_webhook_event
from ..generators import (
    answer_rows,
    risk_assessment_context,
)
from ..framework_report import visible_layers
from ..pptx_decks import (
    deck_failure,
    render_deck,
)
from ..pptx_render import PPTX_CONTENT_TYPE, render_pptx_bounded
from ..typst_render import render_pdf
from ..serializer_fields import FieldsRelatedField, PathField, ValidationFlowsField

from django.utils.text import slugify


from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.exceptions import FieldDoesNotExist
from django.core.files.storage import default_storage

from django.db import models, transaction
from django.forms import ValidationError
from django.http import HttpResponse
from django.template.loader import render_to_string
from django_filters.rest_framework import DjangoFilterBackend
from iam.models import Folder, Permission, RoleAssignment, User
from iam.utils import ViewableFilter
from pmbok.models import CollectionItem, GenericCollection
from rest_framework import filters, generics, status, viewsets
from core.search_filters import LabelSearchFilter
from rest_framework.decorators import (
    action,
)
from rest_framework.relations import ManyRelatedField
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    ValidationError as DRFValidationError,
)


from core.helpers import *
from core.validators import sanitize_file_name
from core.markdown_utils import render_markdown_as_text
from core.models import (
    Commitment,
    AppliedControl,
    ComplianceAssessment,
    RiskAssessment,
    RiskScenario,
    StoredLibrary,
    Team,
)
from core.utils import (
    escape_excel_formula,
    sanitize_xlsx_value,
    get_report_timezone,
    get_respondent_scoped_folder_ids,
    is_field_visible_to,
    respondent_hidden_rows,
)


from tprm.models import Entity

from ..models import *
from ..serializers import *

from core.scenario_selection import (
    selection_report_context,
)

DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from django.contrib.admin.utils import NestedObjects
from django.db import router
from global_settings.models import GlobalSettings
from global_settings.utils import (
    ff_is_enabled,
    general_setting_is_enabled,
)


import structlog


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

        unset = Q(**{f"{self.field_name}__isnull": True})
        # Text choices may also be stored blank.
        if "__" not in self.field_name and isinstance(
            qs.model._meta.get_field(self.field_name), models.CharField
        ):
            unset |= Q(**{self.field_name: ""})

        if has_null and real_values:
            # Both null and specific values: OR condition
            return qs.filter(unset | Q(**{f"{self.field_name}__in": real_values}))
        elif has_null:
            # Only null values
            return qs.filter(unset)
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


def risk_report_payload(request, risk_assessment, selection, lang):
    """What the PDF report and the PowerPoint deck are both built from."""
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
        use_risk_category_label=settings_value.get("use_risk_category_label", False),
        tz=get_report_timezone(),
        readable=ViewableFilter(request.user).allows,
    )
    payload["selection"] = selection_report_context(
        selection, risk_assessment.risk_scenarios.count(), request.user
    )
    return payload


def deck_response(request, name, lang, context, instance):
    """The PowerPoint deck `name` of `instance`, as a download, from the custom
    template when there is one."""
    user_lang = request.user.preferences.get("lang") or "en"
    # An override in another language beats the default: it may withhold what
    # the default prints. For the same reason its failure is an error.
    customs = CustomWordTemplate.objects.filter(
        template_key=f"{name}_deck", is_active=True
    ).exclude(file="")
    custom = (
        customs.filter(language=user_lang).first()
        or customs.filter(language="en").first()
        or customs.order_by("language").first()
    )
    if custom:
        try:
            with custom.file.open("rb") as f:
                deck = render_pptx_bounded(f.read(), context)
        except Exception as e:
            logger.warning(
                "Custom PowerPoint template failed",
                template_key=custom.template_key,
                language=custom.language,
                template_id=str(custom.id),
                error=e,
            )
            return Response(deck_failure(e), status=status.HTTP_400_BAD_REQUEST)
    else:
        deck = render_deck(name, lang, context)
    response = HttpResponse(deck, content_type=PPTX_CONTENT_TYPE)
    safe_name = slugify(instance.name) or name
    response["Content-Disposition"] = (
        f'attachment; filename="{safe_name}_{name}_deck.pptx"'
    )
    return response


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


# Second sheet of the audit Excel export. The import wizard recognises it by
# these headers, so as not to read it as another audit.
AUDIT_QUESTIONS_SHEET = "Questions"
AUDIT_QUESTIONS_COLUMNS = [
    "urn",
    "ref_id",
    "name",
    "description",
    "question",
    "answer",
    "compliance_result",
]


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


def create_xlsx_response(entries, filename, wrap_columns=None, extra_sheets=None):
    """
    DRY helper to create XLSX response with consistent formatting.

    Args:
        entries: List of dictionaries with data
        filename: Output filename
        wrap_columns: List of column names to wrap text (default: ["name", "description"])
        extra_sheets: Optional {sheet title: entries} appended after the main sheet

    Returns:
        HttpResponse with XLSX file
    """
    if wrap_columns is None:
        wrap_columns = ["name", "description"]

    buffer = io.BytesIO()

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, sheet_entries in {
            "Sheet1": entries,
            **(extra_sheets or {}),
        }.items():
            df = pd.DataFrame(
                [
                    {k: sanitize_xlsx_value(v) for k, v in entry.items()}
                    for entry in sheet_entries
                ]
            )
            df.to_excel(writer, index=False, sheet_name=sheet_name)
            worksheet = writer.sheets[sheet_name]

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


def render_soa_pdf(document, organization, client_settings=None) -> bytes:
    """PDF of a `soa_document`, with the client logo (PRO) when there is a usable one."""
    labels = document["labels"]
    version = dict(document["details"]).get(labels["version"])
    payload = {
        **document,
        "organization": organization,
        "logo": None,
        "footer": ", ".join(
            filter(
                None,
                [
                    organization,
                    labels["title"],
                    labels["extract"].lower() if document["extract"] else "",
                    f"{labels['version'].lower()} {version}" if version else "",
                ],
            )
        ),
    }
    if client_settings and client_settings.logo:
        try:
            with client_settings.logo.open("rb") as f:
                logo = f.read()
            return render_pdf(
                "soa.typ", {**payload, "logo": "logo"}, images={"logo": logo}
            )
        except Exception as e:
            logger.warning("SoA rendered without the client logo", error=e)
    return render_pdf("soa.typ", payload)


class _ViewableObjects(list):
    """Related objects already narrowed to what the user may view, for formatters
    written against a manager."""

    def all(self):
        return self

    def exists(self):
        return bool(self)


class GroupByMixin:
    """Opt-in grouping for a list: `group_counts/?group_by=<name>` counts the rows per
    value, and `group_<name>=<value>` narrows any list request to one group."""

    group_by_fields: dict[str, str] = {}
    HIDDEN_GROUP = "hidden"

    def _hidden_group_values(self, related_model):
        allowed = self._get_accessible_ids_map({related_model})[related_model]
        if allowed is None:
            return related_model.objects.none()
        return related_model.objects.exclude(id__in=allowed)

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        for name, path in self.group_by_fields.items():
            value = self.request.query_params.get(f"group_{name}")
            if value is None:
                continue
            related_model = self._resolve_related_model(path.replace("__", "."))
            if value == "":
                condition = Q(**{f"{path}__isnull": True})
                if related_model is None and isinstance(
                    self.model._meta.get_field(path), CharField
                ):
                    condition |= Q(**{path: ""})
            elif related_model:
                group = self._hidden_group_values(related_model)
                if value != self.HIDDEN_GROUP:
                    group = related_model.objects.filter(id=value).exclude(
                        id__in=group.values("id")
                    )
                condition = Q(**{f"{path}__in": group})
            else:
                condition = Q(**{path: value})
            try:
                matching = self.model.objects.filter(condition)
            except ValueError, ValidationError:
                raise DRFValidationError({f"group_{name}": "invalid value"})
            queryset = queryset.filter(pk__in=matching.values("pk"))
        return queryset

    @action(detail=False, name="Row counts per group")
    def group_counts(self, request):
        name = request.query_params.get("group_by")
        if name not in self.group_by_fields:
            raise DRFValidationError({"group_by": "unsupported field"})
        path = self.group_by_fields[name]

        # Filters may join the grouped relation or duplicate rows: count from bare ids.
        ids = self.filter_queryset(self.get_queryset()).order_by().values("pk")
        rows = self.model.objects.filter(pk__in=ids)
        counts: dict = defaultdict(int)
        for value, count in rows.order_by().values_list(path).annotate(Count("pk")):
            counts["" if value in (None, "") else value] += count
        empty = counts.pop("", 0)

        related_model = self._resolve_related_model(path.replace("__", "."))
        field = related_model is None and self.model._meta.get_field(path)
        if isinstance(field, BooleanField):
            results = [
                {
                    "value": str(value),
                    "label": "yes" if value else "no",
                    "count": counts[value],
                    "locked": path == "is_locked" and value,
                }
                for value in (True, False)
                if value in counts
            ]
        elif related_model is None:
            # The display name, as list cells show it; the client translates it the same way.
            results = [
                {
                    "value": value,
                    "label": str(label),
                    "count": counts[value],
                }
                for value, label in field.choices
                if value in counts
            ]
        else:
            hidden = self._hidden_group_values(related_model)
            hidden_count = rows.filter(**{f"{path}__in": hidden}).distinct().count()
            names = {f.name for f in related_model._meta.fields}
            objects = (
                related_model.objects.filter(id__in=counts.keys())
                .exclude(id__in=hidden.values("id"))
                .select_related(*names & {"folder", "user", "team", "entity"})
            )
            results = [
                {
                    "value": str(obj.id),
                    "label": str(obj),
                    "count": counts[obj.id],
                    "locked": getattr(obj, "is_locked", False),
                }
                for obj in objects
            ]
            results.sort(key=lambda group: group["label"].lower())
            if hidden_count:
                results.append(
                    {"value": self.HIDDEN_GROUP, "label": None, "count": hidden_count}
                )
        if empty:
            results.append({"value": "", "label": "--", "count": empty})
        return Response({"results": results})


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
    # What lives in the domains asked for or anywhere below them. Its own parameter,
    # so it combines with the `folder` filter, which keeps matching one domain exactly.
    # Only domains the requester can view: a hidden one is rejected like an unknown
    # one, so the filter never confirms what sits below it. A lambda because the
    # helper is defined further down this module.
    folder_subtree = df.ModelMultipleChoiceFilter(
        queryset=lambda request: request_viewable_folders(request),
        method="filter_folder_subtree",
    )
    # The filter whose field says where a row lives.
    SUBTREE_FILTER = "folder"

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

    @classmethod
    def get_filters(cls):
        filters = super().get_filters()
        # A list without a domain filter has no subtree to offer.
        if cls.SUBTREE_FILTER not in filters:
            filters.pop("folder_subtree", None)
        return filters

    def filter_folder_subtree(self, queryset, name, value):
        folder_ids = [folder.pk for folder in value]
        if not folder_ids:
            return queryset
        field_name = self.filters[self.SUBTREE_FILTER].field_name
        # One subquery on the folder closure table, whatever the size of the tree.
        subtree = Folder.objects.filter(
            Q(id__in=folder_ids) | Q(ancestors__in=folder_ids)
        ).values("id")
        return queryset.filter(**{f"{field_name}__in": subtree})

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


def viewable_library_ids(user) -> set[str]:
    """Ids of the stored libraries *user* may see, as strings."""
    return {
        str(pk) for pk in RoleAssignment.get_viewable_object_ids(user, StoredLibrary)
    }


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


def _render_report_pdf_with_logo_fallback(template, payload, images, source=None):
    """Render a Typst report, retrying once without the Branding logo if one was
    set and the first attempt fails; unrelated failures propagate."""
    try:
        return render_pdf(template, payload, images=images, source=source)
    except Exception as e:
        # Don't retry a timeout: it would just double a slow template's compile time.
        if isinstance(e, subprocess.TimeoutExpired) or not payload.get("logo"):
            raise
        images = {
            name: data for name, data in images.items() if name != payload["logo"]
        }
        payload = {**payload, "logo": ""}
        return render_pdf(template, payload, images=images, source=source)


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
        "enclave_ids": {
            f.id
            for f in folders.values()
            if f.content_type == Folder.ContentType.ENCLAVE
        },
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
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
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
        LabelSearchFilter,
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

    # What this model's page lists in tabs: each related model, as "app.Model",
    # with the field that names this object on it. A count here must be the one
    # the tab's list would report, so only a relation to a list that adds no rule
    # of its own belongs here: the objects the user may view, filtered on that
    # field. A list that widens, narrows or drops filters (requirement
    # assessments, audits, documents, threats), or that asks for more than the
    # usual permissions (DORA incident reports, closed when the feature is off),
    # keeps answering for its own tab.
    usage_relations: tuple[tuple[str, str], ...] = ()

    @action(detail=True, methods=["get"], url_path="usage")
    def usage(self, request, pk=None):
        """How many objects of each kind this one is linked to, among those the
        user may view: the tab counts of its page in one request, where asking
        each tab's list for its count costs one request per tab."""
        if not self.usage_relations:
            raise NotFound()
        obj = self.get_object()
        counts = {}
        for label, field in self.usage_relations:
            model = apps.get_model(label)
            linked = model.objects.filter(**{field: obj})
            # Nothing linked, nothing to count: what the user may view of this
            # model is only worked out for a tab that has something in it.
            if not linked.exists():
                counts[model._meta.model_name] = 0
                continue
            viewable = RoleAssignment.get_viewable_object_ids(request.user, model)
            counts[model._meta.model_name] = linked.filter(id__in=viewable).count()
        return Response(counts)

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
                # A reverse accessor ("validationflow_set") is not a field name.
                field = next(
                    (
                        relation
                        for relation in model._meta.related_objects
                        if relation.get_accessor_name() == part
                    ),
                    None,
                )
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
            if isinstance(field, ValidationFlowsField):
                field_models[name] = ValidationFlow
                continue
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
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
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
        return (
            view_all_role_assignments.exists()
            and respondent_hidden_rows(user, model) is None
        )

    @staticmethod
    def _related_models_in(data, field_models) -> set:
        """The related models that `data` names at least once. A field left
        empty on every row has nothing to mask, so what the user may view of its
        model is not worked out: that work is paid per related model, and for
        some users it grows with the size of the instance."""
        rows = data if isinstance(data, list) else [data]
        return {
            model
            for name, model in field_models.items()
            if any(isinstance(row, dict) and row.get(name) for row in rows)
        }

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
                allowed_ids = self._get_accessible_ids_map(
                    self._related_models_in(data, field_models)
                )
                data = self._filter_related_fields(data, field_models, allowed_ids)

            return self.get_paginated_response(data)

        serializer = self.get_serializer(queryset, many=True, context=context)
        data = serializer.data

        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
            data = self._filter_related_fields(data, field_models, allowed_ids)

        return Response(data)

    def retrieve(self, request, *args, **kwargs):
        """Return a single object with unauthorized related fields masked."""
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        data = serializer.data
        field_models = self._get_fieldsrelated_map(serializer)
        if field_models:
            allowed_ids = self._get_accessible_ids_map(
                self._related_models_in(data, field_models)
            )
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

    def cascade_blockers(self, instance):
        """Objects that forbid deleting `instance` although no PROTECT reference
        says so. Listed here rather than in a perform_destroy override so the
        cascade_info preview shows them as blocking and the delete is refused
        for the same ones, as for a PROTECT reference."""
        return []

    def perform_destroy(self, instance):
        # resolve for "destroy" explicitly so batch_action can call this too
        serializer_class = self.get_serializer_class(action="destroy")
        serializer = serializer_class(instance, context=self.get_serializer_context())
        with transaction.atomic():
            if blockers := self.cascade_blockers(instance):
                raise ProtectedError(
                    f"Cannot delete '{instance}': other objects depend on it.",
                    set(blockers),
                )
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

        viewable = ViewableFilter(request.user)

        def is_visible(obj):
            # Sharing the folder is not enough: the role may not read this model.
            # Deleting a whole domain still names all it destroys.
            if not isinstance(instance, Folder) and not viewable.allows(obj):
                return False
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

        def add_affected(obj):
            # What outlives the delete is named only to who may read it, even
            # when a whole domain goes.
            if viewable.allows(obj):
                add_grouped(affected_bucket, obj)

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
        # ProtectedError and parks the blockers here. The view set's own
        # blockers refuse the delete the same way.
        # A blocker the caller may not see is not named, but still counted:
        # the delete would be refused all the same.
        hidden_blockers = 0
        seen_blockers = set()
        for obj in [
            *getattr(collector, "protected", ()),
            *self.cascade_blockers(instance),
        ]:
            key = (type(obj).__name__, str(getattr(obj, "pk", "")))
            # Once each: an object can block through both.
            if key in precleared_index or key in seen_blockers:
                continue
            seen_blockers.add(key)
            # A blocker outlives the delete, so even for a domain the caller
            # must be allowed to read it.
            if (
                is_hidden_model(type(obj))
                or not is_visible(obj)
                or not viewable.allows(obj)
            ):
                hidden_blockers += 1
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
                        add_affected(ep)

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
                            add_affected(o)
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
                            add_affected(o)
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
                        add_affected(rel_obj)

            # Local M2M targets: will remain; join rows are removed.
            elif isinstance(f, ManyToManyField):
                try:
                    manager = getattr(instance, f.name)
                    for rel_obj in manager.all():
                        key = rel_obj.__class__.__name__
                        pk = str(getattr(rel_obj, "pk", "")) or ""
                        if (key, pk) not in deleted_index:
                            add_affected(rel_obj)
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
                "count": blocked_count + hidden_blockers,
                "hidden_count": hidden_blockers,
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


# Risk Assessment


def inactive_assessment_filter(parent: str):
    """Yes/no on the parent assessment being a draft (no status) or deprecated,
    as the analytics summary leaves them out."""

    def method(queryset, name, value):
        inactive = inactive_parent(parent)
        return queryset.filter(inactive) if value else queryset.exclude(inactive)

    return df.BooleanFilter(method=method, label="Draft or deprecated assessment")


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


def request_viewable_choices(model):
    """
    Filter choices limited to the objects of `model` the requester can view.
    A hidden object is rejected like an unknown one, so filtering by it never
    reveals what it is linked to. Without a request nothing is a valid choice.
    """

    def queryset(request):
        if request is None:
            return model.objects.none()
        return model.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, model)
        )

    return queryset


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
    user: User,
) -> Tuple[str, list[Evidence], dict]:
    """Build the audit report, limited to the controls and evidences `user` can view."""
    selected_evidences = []
    viewable = ViewableFilter(user)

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
        "answers__attachments",
        "requirement__questions__choices",
        "evidences",
        "applied_controls__evidences",
    )
    assessment_by_urn = {a.requirement.urn: a for a in assessments_prefetched}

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
            "has_hidden": False,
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
                node_data["answers"] = answer_rows(assessment, missing="")
                node_data["result"] = assessment.get_result_display()
                node_data["status"] = assessment.get_status_display()
                linked_evidences = assessment.evidences.all()
                direct_evidences = sorted_by_name(
                    filter(viewable.allows, linked_evidences)
                )
                has_hidden = len(direct_evidences) < len(linked_evidences)
                if direct_evidences:
                    selected_evidences += direct_evidences
                    node_data["direct_evidences"] = direct_evidences

                linked_controls = assessment.applied_controls.all()
                measures = sorted_by_name(filter(viewable.allows, linked_controls))
                has_hidden |= len(measures) < len(linked_controls)
                if measures:
                    applied_controls = []
                    for measure in measures:
                        control_evidences = measure.evidences.all()
                        evidences = sorted_by_name(
                            filter(viewable.allows, control_evidences)
                        )
                        control_has_hidden = len(evidences) < len(control_evidences)
                        has_hidden |= control_has_hidden
                        applied_controls.append(
                            {
                                "measure": measure,
                                "evidences": evidences,
                                "has_hidden": control_has_hidden,
                            }
                        )
                        selected_evidences += evidences
                    node_data["applied_controls"] = applied_controls

                toc_entry["has_hidden"] = has_hidden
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
        "has_hidden": any(entry["has_hidden"] for entry in toc),
        "assessments": assessments,
        "ancestors": ancestors,
        "archive_names": archive_names,
    }

    return render_to_string("core/audit_report.html", data), evidences, archive_names


# Actions that serialize whole templates and so need the related columns resolved
# in the queryset rather than per row.
READ_HEAVY_ACTIONS = frozenset({"list", "retrieve", "yearly_review"})
