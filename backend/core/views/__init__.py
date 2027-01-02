"""Re-exports the split modules so `from <pkg> import X` keeps working."""

from .base import (
    ACTOR_ORDERING_LABEL,
    ALLOWED_IMAGE_TYPES,
    AUDIT_QUESTIONS_COLUMNS,
    AUDIT_QUESTIONS_SHEET,
    AutocompleteMixin,
    BATCH_SIZE_LIMIT,
    BaseModelViewSet,
    CommitmentStateFilter,
    ExportMixin,
    GenericFilterSet,
    GroupByMixin,
    LONG_CACHE_TTL,
    MAPPING_MAX_DEPTH,
    MAX_CALENDAR_RANGE_DAYS,
    MED_CACHE_TTL,
    MODULE_PATHS,
    NullableChoiceFilter,
    NullableModelChoiceFilter,
    NullableModelMultipleChoiceField,
    PERSONAL_FOLDER_SENTINEL,
    READ_HEAVY_ACTIONS,
    RESTRICTED_BUCKET_KEY,
    RespondentActionGuardMixin,
    SETTINGS_MODULE,
    SmartOrderingFilter,
    SparseFieldsMixin,
    _ViewableObjects,
    _preview_suggestions_for_compliance_assessment,
    _render_report_pdf_with_logo_fallback,
    _serialize_suggestion_preview,
    _serve_attachment,
    _validate_and_upload_image,
    actor_bucket_identity,
    actor_prefetch,
    annotate_actor_ordering,
    audit_reader_role,
    build_evidence_archive_names,
    check_folder_add_permission,
    check_folder_view_permission,
    create_xlsx_response,
    deck_response,
    escape_csv_row,
    export_documentation_and_maturity,
    export_shows_documentation_score,
    field_reader,
    generate_html,
    get_mapping_max_depth,
    get_optimized_object_data,
    get_or_create_personal_folder,
    inactive_assessment_filter,
    logger,
    render_soa_pdf,
    request_viewable_choices,
    request_viewable_folders,
    requirement_assessments_payload,
    respondent_forbidden,
    risk_report_payload,
    task_node_read_queryset,
    viewable_actor_ids,
    viewable_library_ids,
)
from .assets_risk import (
    AssetCapabilityViewSet,
    AssetClassViewSet,
    AssetFilter,
    AssetTierChangeViewSet,
    AssetViewSet,
    ContentTypeListView,
    FilteringLabelFilterSet,
    FilteringLabelViewSet,
    IntegrationLinkViewSetMixin,
    LibraryFilteringLabelViewSet,
    PerimeterFilter,
    PerimeterViewSet,
    ReferenceControlViewSet,
    RiskAssessmentFilterSet,
    RiskAssessmentViewSet,
    RiskMatrixViewSet,
    ThreatViewSet,
    VulnerabilityFilterSet,
    VulnerabilityViewSet,
    XRaysMixin,
    _filtering_label_relations,
    _label_usage_count,
    _visible_label_links,
)
from .controls import (
    APPLIED_CONTROL_LINKED_FIELDS,
    APPLIED_CONTROL_LINKED_FIELD_NAMES,
    ActionPlanBudgetOverview,
    ActionPlanList,
    AppliedControlFilterSet,
    AppliedControlViewSet,
    CommitmentActionsMixin,
    CommitmentRegisterViewSet,
    ComplianceAssessmentActionPlanBudgetOverview,
    ComplianceAssessmentActionPlanList,
    ComplianceAssessmentEvidenceList,
    FindingsAssessmentActionPlanBudgetOverview,
    IntegerInFilter,
    MaskedListMixin,
    PolicyViewSet,
    RiskAcceptanceFilterSet,
    RiskAcceptanceViewSet,
    RiskAssessmentActionPlanBudgetOverview,
    RiskAssessmentActionPlanList,
    RiskScenarioFilter,
    RiskScenarioViewSet,
    UserRolesOnFolderList,
    convert_date_to_timestamp,
    scoped_findings_prefetch,
)
from .iam_folders import (
    ActorFilter,
    ActorViewSet,
    FolderFilter,
    FolderViewSet,
    IdPGroupViewSet,
    RoleAssignmentViewSet,
    RoleFilter,
    RoleViewSet,
    TeamFilter,
    TeamViewSet,
    TranslatedNameOrderingFilter,
    UserFilter,
    UserGroupFilter,
    UserGroupViewSet,
    UserPreferencesView,
    UserViewSet,
    ValidationFlowFilterSet,
    ValidationFlowViewSet,
    get_agg_data,
    get_analytics_export_xlsx,
    get_audits_metrics_view,
    get_combined_assessments_status_view,
    get_composer_data,
    get_counters_view,
    get_governance_calendar_data_view,
    get_metrics_view,
    serialize_nested,
    validation_flow_queue,
)
from .library_evidence import (
    CampaignViewSet,
    DraftValidationError,
    EVIDENCE_UPLOAD_MAX_AGE,
    EVIDENCE_UPLOAD_SALT,
    EvidenceFilterSet,
    EvidenceRevisionViewSet,
    EvidenceTokenUploadView,
    EvidenceUploadThrottle,
    EvidenceViewSet,
    FrameworkFilter,
    FrameworkViewSet,
    JourneyStepViewSet,
    JourneyViewSet,
    OrganisationIssueViewSet,
    OrganisationObjectiveViewSet,
    PresetViewSet,
    QuickStartView,
    ReorganisationConflict,
    RequirementNodeViewSet,
    RequirementViewSet,
    UploadAttachmentView,
    _draft_record_label,
    attach_file_to_revision,
    clean_upload_filename,
    evidence_upload_state,
    issue_evidence_upload_url,
    latest_or_new_revision,
    revision_in_use,
)
from .compliance import ComplianceAssessmentFilterSet, ComplianceAssessmentViewSet
from .requirements_findings import (
    CommentViewSet,
    FindingFilterSet,
    FindingViewSet,
    FindingsAssessmentViewSet,
    IncidentFilterSet,
    IncidentViewSet,
    RequirementAssessmentFilterSet,
    RequirementAssessmentViewSet,
    RequirementMappingSetViewSet,
    SecurityExceptionViewSet,
    TimelineEntryViewSet,
    export_mp_csv,
    get_build,
    get_csrf_token,
    get_disk_usage,
    healthcheck,
)
from .tasks import (
    ClassificationLevelViewSet,
    ObjectClassificationViewSet,
    RequirementAssignmentViewSet,
    TaskNodeEvidenceList,
    TaskNodeFilterSet,
    TaskNodeViewSet,
    TaskTemplateFilter,
    TaskTemplateViewSet,
    TerminologyViewSet,
    _bucket_by_date,
    _due_bucket,
    _last_occurrence_status,
    _next_occurrence_status,
    _ra_ids_with_usable_evidence,
)
from .quick_forms import (
    AnswerViewSet,
    MyRequestViewSet,
    QuestionChoiceViewSet,
    QuestionViewSet,
    QuickFormPageViewSet,
    QuickFormPublicationViewSet,
    QuickFormResponseViewSet,
    QuickFormViewSet,
    _NotAllApplied,
    _answered_in_responses,
    _applies_on_submit,
    _can_review,
    _close_on_submit,
    _on_submit_outcome,
    _outcome_sla_due_date,
    _reference_labels,
    _self_validation_allowed,
    create_quick_form_response,
    emit_quick_form_event,
    emit_quick_form_submitted,
    entitled_quick_form_publications,
    metrics_view,
    my_request_row,
    quick_form_response_content,
    start_quick_form_response,
)

# The old single module's imports stay reachable for `import *` users.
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
    prefetch_related_objects,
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
from ..generators import (
    REPORT_PROFILES,
    action_plan_context,
    answer_rows,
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
    DocxTemplateProblem,
)
from ..framework_report import visible_layers
from ..pptx_decks import (
    audit_deck_context,
    deck_failure,
    deck_language,
    findings_deck_context,
    render_deck,
    risk_deck_context,
    with_mitigated_risks,
)
from ..pptx_render import PPTX_CONTENT_TYPE, render_pptx_bounded
from ..typst_render import localized_template, render_pdf
from ..serializer_fields import FieldsRelatedField, PathField, ValidationFlowsField

from django.utils import timezone, translation
from django.utils.text import slugify
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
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
from core.search_filters import LabelSearchFilter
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
from rest_framework.throttling import SimpleRateThrottle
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
    StoredLibrary,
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
    holds_group_only_through,
    makes_domain_manager,
    team_user_groups_by_user,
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
    hidden_rows,
    is_applicability_readable,
    is_field_visible_to,
    render_answers_cell,
    respondent_progress_counts,
    restrict_to_respondent_assignments,
    _generate_occurrences,
    _create_task_dict,
    UserGroupCodename,
    is_third_party_respondent_group,
)
from dateutil import relativedelta as rd

from ebios_rm.models import (
    EbiosRMStudy,
    KillChain,
    RoTo,
    Stakeholder,
)

from doc_management.access import PublishedRelatedMixin
from tprm.models import Entity, Representative, SolutionSubcontractor
from privacy.models import Processing, DataBreach
from resilience.models import (
    AssetAssessment,
    BusinessImpactAnalysis,
    DoraIncidentReport,
)

from ..models import *
from ..serializers import *

from ..models import Severity
from .. import dora, framework_exports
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
    idp_group_role_inheritance_enabled,
)

from core import commitment
from core import mailer

import structlog

from core.quick_form_apply import (
    always_reviewed,
    form_guide,
    library_forms,
    project,
    targets_of,
)
from core.quick_form_facts import facts_for, freeze_facts
from core.quick_form_targets import get_target

# `import *` keeps exporting what the old module did, not the submodule names.
__all__ = [
    n
    for n in dir()
    if not n.startswith("_")
    and n
    not in {
        "quick_forms",
        "base",
        "assets_risk",
        "requirements_findings",
        "iam_folders",
        "controls",
        "tasks",
        "compliance",
        "library_evidence",
    }
]
