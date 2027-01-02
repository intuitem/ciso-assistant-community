from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Font
import json
import re
from django_filters.constants import EMPTY_VALUES
import uuid
from datetime import datetime
from typing import Any
from django.db.models import (
    F,
    CharField,
    Count,
    Q,
    IntegerField,
    Value,
    Subquery,
    OuterRef,
    When,
    Case,
    Exists,
    Prefetch,
)
from django.db.models.functions import Coalesce
from django.contrib.contenttypes.models import ContentType

from collections import Counter
from uuid import UUID
import django_filters as df


import io

from django.db.models.functions import Lower


from django.utils import translation
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page

from core.permissions import FeatureFlagRequired

from django.contrib.auth.models import Permission
from django.conf import settings

from django.db import models, transaction
from django.http import HttpResponse
from django.utils.functional import Promise
from django_filters.rest_framework import DjangoFilterBackend
from iam.models import Folder, IdPGroup, Permission, RoleAssignment, User, UserGroup
from core.domain_quality_checks import (
    linked_findings_filter,
    BLOCKS as DOMAIN_QUALITY_BLOCKS,
    domain_quality_checks,
)
from rest_framework import permissions, serializers, status
from rest_framework.decorators import (
    action,
    api_view,
    permission_classes,
)
from rest_framework.parsers import (
    FileUploadParser,
)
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
from core.models import (
    DemoManifest,
    AppliedControl,
    ComplianceAssessment,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    Team,
)
from core.serializers import (
    USER_FULL_VIEW_FIELDS,
    ComplianceAssessmentReadSerializer,
    full_user_view_folder_ids,
    holds_group_only_through,
    makes_domain_manager,
    team_user_groups_by_user,
)
from core.utils import (
    escape_excel_formula,
    get_respondent_scoped_folder_ids,
    UserGroupCodename,
    is_third_party_respondent_group,
)

from ebios_rm.models import (
    KillChain,
)

from tprm.models import Entity, Representative, SolutionSubcontractor
from resilience.models import (
    DoraIncidentReport,
)

from ..models import *
from ..serializers import *


DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from global_settings.models import GlobalSettings
from global_settings.utils import (
    USER_FEATURE_FLAGS_PREFERENCE_KEY,
    get_user_hideable_feature_flags,
    idp_group_role_inheritance_enabled,
)


from .base import (
    ACTOR_ORDERING_LABEL,
    BATCH_SIZE_LIMIT,
    BaseModelViewSet,
    ExportMixin,
    GenericFilterSet,
    LONG_CACHE_TTL,
    MODULE_PATHS,
    SmartOrderingFilter,
    logger,
)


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
    representative__entity = df.ModelChoiceFilter(
        queryset=Entity.objects.all(), method="filter_representative_entity"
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
            queryset = queryset.exclude(user_groups__id=value)
            # Nor users the group cannot take: a third party joins respondent
            # groups only (add_members would refuse it).
            group = UserGroup.objects.filter(pk=value).first()
            if group and not is_third_party_respondent_group(group):
                queryset = queryset.exclude(is_third_party=True)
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

    def filter_representative_entity(self, queryset, name, value):
        # A subquery, not a join: a user may represent the same entity twice.
        return queryset.filter(
            id__in=Representative.objects.filter(entity=value).values("user_id")
        )

    def filter_approver(self, queryset, name, value):
        """we don't know yet which folders will be used, so filter on any folder"""
        approvers_id = RoleAssignment.users_with_permission_anywhere(
            Permission.objects.filter(codename="approve_riskacceptance")
        ).values("id")
        if value:
            return queryset.filter(id__in=approvers_id)
        return queryset.exclude(id__in=approvers_id)

    def filter_applied_control_owner(self, queryset, name, value):
        # Owners are actors; only controls the requester can see count, so the
        # filter does not reveal who owns the others.
        if self.request is None:
            return queryset.none()
        owner_ids = AppliedControl.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, AppliedControl
            ),
            owner__user__isnull=False,  # NOT IN over a NULL matches nothing
        ).values("owner__user")
        if value:
            return queryset.filter(id__in=owner_ids)
        return queryset.exclude(id__in=owner_ids)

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


def validation_flow_queue(user, scope: str) -> Q:
    """Personal queues: what awaits me, what I sent, what is closed for me."""
    if scope == "sent":
        return Q(requester=user) & ValidationFlow.open_filter()
    seats = StageApprover.objects.filter(StageApprover.seats_of(user))
    if scope == "received":
        waiting = seats.filter(
            decision=StageApprover.Decision.PENDING,
            stage__status=ValidationStage.Status.ACTIVE,
        ).exclude(stage__approvers__decided_by=user)
        return Q(
            status=ValidationFlow.Status.SUBMITTED,
            pk__in=waiting.values("stage__validation_flow"),
        )
    return (
        Q(requester=user) | Q(pk__in=seats.values("stage__validation_flow"))
    ) & ~ValidationFlow.open_filter()


class ValidationFlowFilterSet(GenericFilterSet):
    folder = df.ModelMultipleChoiceFilter(queryset=Folder.objects.all())
    requester = df.ModelMultipleChoiceFilter(queryset=User.objects.all())
    approver = df.ModelMultipleChoiceFilter(
        queryset=User.objects.all(), method="filter_flow_approver"
    )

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

    def filter_flow_approver(self, queryset, name, value):
        """Asked to decide any stage, by name or through a team."""
        if not value:
            return queryset
        seats = Q()
        for user in value:
            seats |= StageApprover.seats_of(user)
        return queryset.filter(
            pk__in=StageApprover.objects.filter(seats).values("stage__validation_flow")
        )

    def filter_scope(self, queryset, name, value):
        """Personal queues: what awaits me, what I sent, what is closed for me."""
        user = getattr(self.request, "user", None)
        if user is None or not user.is_authenticated:
            return queryset.none()
        if value in ("received", "sent", "history"):
            return queryset.filter(validation_flow_queue(user, value))
        return queryset

    def filter_linked_models(self, queryset, name, value):
        """
        Filter validation flows by linked model types.
        Usage: ?linked_models=risk_assessments,evidences
        """
        if not value:
            return queryset

        for name in value.split(","):
            if (name := name.strip()) not in ValidationFlow.ITEM_TYPES:
                return queryset.none()
            queryset = self._linked_to(
                queryset, name, ValidationFlow.item_queryset(name)
            )
        return queryset

    @staticmethod
    def _linked_to(queryset, name, objects):
        content_type = ContentType.objects.get_for_model(
            ValidationFlow.item_model(name)
        )
        return queryset.filter(
            pk__in=ValidationFlowItem.objects.filter(
                content_type=content_type, object_id__in=objects.values("pk")
            ).values("validation_flow_id")
        )

    def filter_linked_object(self, queryset, name, value):
        if not value:
            return queryset
        return self._linked_to(
            queryset,
            name,
            ValidationFlow.item_queryset(name).filter(pk__in=[obj.pk for obj in value]),
        )

    @classmethod
    def get_filters(cls):
        filters = super().get_filters()
        for name in ValidationFlow.ITEM_TYPES:
            filters[name] = df.ModelMultipleChoiceFilter(
                field_name=name,
                method="filter_linked_object",
                queryset=ValidationFlow.item_queryset(name),
            )
        return filters

    class Meta:
        model = ValidationFlow
        fields = ["status", "filtering_labels", "validation_deadline"]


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

        events_qs = FlowEvent.objects.select_related("event_actor").order_by(
            "-created_at"
        )
        return queryset.select_related("requester", "approver").prefetch_related(
            Prefetch("events", queryset=events_qs),
            "stages__approvers__user",
            "stages__approvers__team",
            "stages__approvers__decided_by",
            ValidationFlow.items_prefetch(),
        )

    def _resolve_related_model(self, source: str, *, model=None):
        """Linked objects are no model field, and must be masked all the same."""
        prefix, _, name = source.partition(".")
        if prefix == "linked_objects" and name in ValidationFlow.ITEM_TYPES:
            return ValidationFlow.item_model(name)
        return super()._resolve_related_model(source, model=model)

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
            "applied_controls": "Applied Controls",
            "assets": "Assets",
            "findings": "Findings",
            "vulnerabilities": "Vulnerabilities",
        }
        return Response(model_types)

    @action(detail=False, methods=["post"], url_path="check-approvers")
    def check_approvers(self, request):
        """Which of these users and teams could not approve these objects, because they
        cannot view them all. Only says so about objects the caller can view. `step`: a
        journey gate, to check its default approvers too."""
        if not isinstance(request.data, dict):
            raise DRFValidationError({"error": "invalidRequest"})
        uuids = serializers.ListField(child=serializers.UUIDField(), max_length=1000)
        ids = {
            kind: uuids.run_validation(request.data.get(kind) or [])
            for kind in ("users", "teams")
        }
        fixed = {"user": set(), "team": set()}
        if step_id := request.data.get("step"):
            from core import gates

            step = PresetJourneyStep.objects.filter(
                Q(pk=serializers.UUIDField().run_validation(step_id)),
                pk__in=RoleAssignment.get_viewable_object_ids(
                    request.user, PresetJourneyStep
                ),
            ).first()
            if step:
                fixed = gates.approver_ids(gates.default_approvers(step, request.user))
        linked = {}
        for name in ValidationFlow.ITEM_TYPES:
            wanted = uuids.run_validation(request.data.get(name) or [])
            if wanted:
                model = ValidationFlow.item_model(name)
                linked[model] = set(
                    model.objects.filter(
                        pk__in=RoleAssignment.get_viewable_object_ids(
                            request.user, model
                        )
                    )
                    .filter(pk__in=wanted)
                    .values_list("pk", flat=True)
                ) | linked.get(model, set())

        def can_view_all(user):
            return all(
                not pks
                - set(
                    model.objects.filter(
                        pk__in=RoleAssignment.get_viewable_object_ids(user, model)
                    )
                    .filter(pk__in=pks)
                    .values_list("pk", flat=True)
                )
                for model, pks in linked.items()
            )

        def visible(model, pks):
            return model.objects.filter(
                Q(pk__in=RoleAssignment.get_viewable_object_ids(request.user, model))
                & Q(pk__in=pks)
                | Q(pk__in=fixed[model._meta.model_name])
            )

        return Response(
            {
                "without_access": [
                    str(user)
                    for user in visible(User, ids["users"])
                    if not can_view_all(user)
                ]
                + [
                    str(team)
                    for team in visible(Team, ids["teams"])
                    if not any(can_view_all(user) for user in team.get_users())
                ]
            }
        )

    @action(detail=False, methods=["get"], name="Get inbox counts")
    def inbox_counts(self, request):
        """Tab badges for the personal queues, in a single query round-trip each."""
        user = request.user
        queryset = self.get_queryset()
        return Response(
            {
                scope: queryset.filter(validation_flow_queue(user, scope)).count()
                for scope in ("received", "sent", "history")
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


class ActorFilter(GenericFilterSet):
    type = df.MultipleChoiceFilter(
        choices=[(kind, kind) for kind in ("user", "team", "entity")],
        method="filter_type",
    )

    def filter_type(self, queryset, name, value):
        # An actor's type is which of its three links is set, not a column.
        query = Q()
        for kind in value:
            query |= Q(**{f"{kind}__isnull": False})
        return queryset.filter(query)

    class Meta:
        model = Actor
        fields = []


class ActorViewSet(BaseModelViewSet):
    """
    Users, teams and entities that can own or be assigned to objects.

    Lists hide third-party users and deactivated users by default; pass
    `include_third_parties=true` or `include_inactive=true` to include them.
    A deactivated user's actor can still be retrieved by id. `type` keeps
    users, teams or entities only, and can be repeated.
    """

    http_method_names = ["get", "head", "options"]

    model = Actor
    filterset_class = ActorFilter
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
    # The two list columns are computed: they sort through their annotations.
    ordering_remap = {"specific": "name_label", "type": "type_rank"}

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
            name_label=ACTOR_ORDERING_LABEL,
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


class TeamFilter(GenericFilterSet):
    user_groups = df.ModelMultipleChoiceFilter(
        queryset=UserGroup.objects.all(), method="filter_readable_groups"
    )
    filter_readable_groups = UserFilter.filter_readable_groups
    exclude_user_groups = df.UUIDFilter(method="filter_exclude_user_groups")
    editable = df.BooleanFilter(method="filter_editable")

    def filter_exclude_user_groups(self, queryset, name, value):
        # Honoured for a group the caller can read only, as on users: otherwise
        # it would tell which teams a hidden group is assigned to.
        if (
            value
            and self.request
            and RoleAssignment.is_object_readable(self.request.user, UserGroup, value)
        ):
            queryset = queryset.exclude(user_groups__id=value)
        return queryset

    def filter_editable(self, queryset, name, value):
        if not value or self.request is None:
            return queryset
        return queryset.filter(
            id__in=RoleAssignment.get_changeable_object_ids(self.request.user, Team)
        )

    class Meta:
        model = Team
        fields = ["name", "folder", "user_groups"]


class TeamViewSet(BaseModelViewSet):
    model = Team
    filterset_class = TeamFilter

    def get_queryset(self):
        viewable_user_group_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, UserGroup
        )
        return (
            super()
            .get_queryset()
            .select_related("folder", "leader")
            .prefetch_related(
                "members",
                "deputies",
                Prefetch(
                    "user_groups",
                    queryset=UserGroup.objects.filter(
                        id__in=viewable_user_group_ids
                    ).select_related("folder"),
                ),
            )
        )

    def perform_update(self, serializer):
        with transaction.atomic():
            # Save the row as it is under the lock, not as the request loaded
            # it: that copy would write back a leader replaced since.
            team = (
                Team.objects.select_for_update()
                .filter(pk=serializer.instance.pk)
                .first()
            )
            if team is None:
                raise NotFound()
            serializer.instance = team
            serializer.refuse_outsiders(serializer.validated_data)
            serializer.enforce_group_rights(serializer.validated_data)
            return super().perform_update(serializer)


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

    @classmethod
    def listed_for(cls, request) -> models.QuerySet:
        """The users this endpoint lists for the request, as a bare queryset: what
        a count of users shown elsewhere must be limited to, so that it never
        tells more than the list does."""
        view = cls()
        view.request = request
        view.action = "autocomplete"
        return view.get_queryset()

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
        # No .distinct(): these joins are to-one, so rows are already unique, and
        # DISTINCT over every column costs each page a full sort at 50k+ users.
        # A to-many filter dedupes on its own (filter_readable_groups,
        # filter_representative_entity).
        if self.action == "autocomplete":
            return queryset

        # Add prefetch for user_groups visibility
        viewable_user_group_ids = RoleAssignment.get_viewable_object_ids(
            self.request.user, UserGroup
        )
        # folder: serialized by UserReadSerializer.folder
        return queryset.select_related("folder").prefetch_related(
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

    def _get_optimized_object_data(self, queryset):
        optimized_data = super()._get_optimized_object_data(queryset)
        # UserReadSerializer.team_user_groups, for the page rather than per row.
        optimized_data["team_user_groups"] = team_user_groups_by_user(
            self.request, queryset
        )
        return optimized_data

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

    def domain_sort_key(self, obj):
        """By the domain's name as the list shows it, then by group name. Not by
        its path: a column sorts on what it displays."""
        return (str(obj.folder).casefold(), str(obj).casefold(), str(obj.pk))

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
        field = ordering[0].lstrip("-") if len(ordering) == 1 else None
        desc = field is not None and ordering[0].startswith("-")
        if field == "folder__name":
            # The Domain column: `folder` as SmartOrderingFilter resolves it.
            data.sort(key=self.domain_sort_key, reverse=desc)
        elif field in ("user_count", "team_count", "idp_group_count"):
            # A count the requester is not given sorts as zero.
            data.sort(
                key=lambda obj: (
                    getattr(obj, field, None) or 0,
                    self._stable_sort_key(obj),
                ),
                reverse=desc,
            )
        elif field == self.translated_ordering_field:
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
    ordering_fields = ["name", "folder", "user_count", "team_count", "idp_group_count"]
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
        if self.action in ("list", "retrieve"):
            queryset = queryset.annotate(**self._member_counts())
        return queryset

    def _member_counts(self) -> dict:
        """How many users, teams and IdP groups a group has, among those the
        requester may see: what its Users and Teams tabs and the IdP groups
        screen list. One subquery each: joined together, the three relations
        would multiply each other's rows. IdP groups are left out for a requester
        who may view none, and while the feature is off, so that the answer is
        "unknown" and not zero."""
        user = self.request.user

        def count(related_model, member, visible):
            rows = related_model.user_groups.through.objects.filter(
                usergroup_id=OuterRef("pk"), **{f"{member}_id__in": visible}
            )
            per_group = rows.order_by().values("usergroup_id")
            return Coalesce(Subquery(per_group.annotate(n=Count("pk")).values("n")), 0)

        counts = {
            "user_count": count(
                User, "user", UserViewSet.listed_for(self.request).values("pk")
            ),
            "team_count": count(
                Team, "team", RoleAssignment.get_viewable_object_ids(user, Team)
            ),
        }
        # As the IdP groups screen: only while the feature is on.
        if (
            idp_group_role_inheritance_enabled()
            and RoleAssignment.has_permission_anywhere(user, "view_idpgroup")
        ):
            counts["idp_group_count"] = count(
                IdPGroup,
                "idpgroup",
                RoleAssignment.get_viewable_object_ids(user, IdPGroup),
            )
        return counts

    # Deletion of built-in groups is blocked generically by the permission layer.

    MEMBER_BATCH_LIMIT = BATCH_SIZE_LIMIT

    def _ids(self, request, field: str) -> list[str]:
        ids = request.data.get(field)
        if isinstance(ids, str):
            ids = [i for i in ids.split(",") if i]
        ids = [i for i in (ids or []) if i]
        if len(ids) > self.MEMBER_BATCH_LIMIT:
            raise DRFValidationError(
                {field: [f"Too many ids (max {self.MEMBER_BATCH_LIMIT})"]}
            )
        return ids

    def _member_ids(self, request) -> tuple[list[str], list[str]]:
        """The users and the teams the request names: at least one of either."""
        user_ids, team_ids = self._ids(request, "users"), self._ids(request, "teams")
        if not user_ids and not team_ids:
            raise DRFValidationError({"users": ["This field is required."]})
        return user_ids, team_ids

    @staticmethod
    def _teams(request, team_ids: list[str], reachable) -> list[Team]:
        """The teams the request names, every one of which the requester must
        reach (`reachable`: the IAM lookup giving the team ids they may). Locked
        for the caller's transaction: see TeamViewSet.perform_update."""
        if not team_ids:
            return []
        teams = list(
            Team.objects.select_for_update().filter(
                pk__in=team_ids, id__in=reachable(request.user, Team)
            )
        )
        if {str(team.pk) for team in teams} != {str(i).lower() for i in team_ids}:
            raise PermissionDenied({"error": "missingPermissionOnTeam"})
        return teams

    def _assign_to_teams(self, request, group, team_ids: list[str]) -> list[Team]:
        """Assign the group to the teams, through the team's own write
        serializer rather than its M2M: the team form's rules apply as they are
        (the administrator group, PRO license seats), and so does its right. A
        team's groups decide who may change its people, so assigning one is an
        edit of the team, not just of the group."""
        teams = self._teams(request, team_ids, RoleAssignment.get_changeable_object_ids)
        if not teams:
            return teams
        serializer_class = SerializerFactory(
            self.serializers_module, MODULE_PATHS.get("serializers", [])
        ).get_serializer(Team.__name__, "update")
        for team in teams:
            if not team.user_groups.filter(pk=group.pk).exists():
                serializer_class(
                    team, context=self.get_serializer_context()
                ).assign_user_group(group)
        return teams

    def _take_off_teams(self, request, group, team_ids: list[str]) -> list[Team]:
        """Take the group off the teams. Only needs to see them: this is the
        group's manager withdrawing what the group gives, as for a user. The
        team form asks nothing more of a removal than change_usergroup on the
        group, which this action already requires."""
        teams = self._teams(request, team_ids, RoleAssignment.get_viewable_object_ids)
        for team in teams:
            team.user_groups.remove(group)
        return teams

    @staticmethod
    def _error_response(exc) -> Response:
        """A refusal of the teams part, which may come from the team serializer,
        in this endpoint's own `{"error": key}` shape: the one its callers show."""
        detail = exc.detail
        while isinstance(detail, (dict, list)) and detail:
            detail = next(iter(detail.values() if isinstance(detail, dict) else detail))
        return Response({"error": str(detail)}, status=exc.status_code)

    @action(detail=True, methods=["post"], url_path="add-members")
    def add_members(self, request, pk=None):
        """Add users to this group, and assign it to teams. For users only the
        M2M through-rows are written — no User attribute is touched — so
        membership management is granted without leaking change_user.
        Authorized on the group's folder (see permission_overrides)."""
        group = self.get_object()
        user_ids, team_ids = self._member_ids(request)
        users = User.objects.filter(pk__in=user_ids)
        # Same rule as UserWriteSerializer._enforce_third_party_rules: a third
        # party holds rights through respondent groups only.
        if (
            not is_third_party_respondent_group(group)
            and users.filter(is_third_party=True).exists()
        ):
            return Response(
                {"error": "thirdPartyUserGroupsLimitedToRespondent"},
                status=status.HTTP_403_FORBIDDEN,
            )
        # A service account holds its configured role only.
        if users.filter(service_account__isnull=False).exists():
            return Response(
                {"error": "serviceAccountCannotJoinUserGroup"},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            with transaction.atomic():
                teams = self._assign_to_teams(request, group, team_ids)
                group.user_set.add(*users)
        except (PermissionDenied, DRFValidationError) as exc:
            return self._error_response(exc)
        logger.info(
            "users added to user group",
            user_group=group,
            users=list(users),
            teams=teams,
            actor=request.user,
        )
        return Response({"count": group.user_set.count(), "teams": group.teams.count()})

    def _blocks_domain_admin_self_removal(self, actor, group, ids, team_ids=()) -> bool:
        """A user may not strip their own domain-admin entitlement by removing
        themselves from a group that grants Domain Manager (BI-RL-DMA), or by
        taking it off every team they hold it through — that would be a
        self-lockout. Exempt when the actor still administers the domain from a
        higher level (a global admin, or a parent-domain manager); removal by anyone
        else is unaffected."""
        removes_self = str(actor.pk) in {str(i) for i in ids} or (
            bool(team_ids) and holds_group_only_through(actor, group, team_ids)
        )
        return removes_self and makes_domain_manager(actor, group)

    @action(detail=True, methods=["post"], url_path="remove-members")
    def remove_members(self, request, pk=None):
        """Remove users from this group, and take it off teams (batch). Same
        authorization as add_members. Protects the last direct BI-UG-ADM
        administrator, mirroring UserViewSet, so membership management can never
        strip the lockout-proof admin anchor."""
        group = self.get_object()
        user_ids, team_ids = self._member_ids(request)
        users = User.objects.filter(pk__in=user_ids)

        try:
            # One transaction, and both refusals below come before any write:
            # users and teams are removed together or not at all.
            with transaction.atomic():
                if group.name == "BI-UG-ADM" and user_ids:
                    # Lock the admin group row so concurrent removals serialize;
                    # without it the last-admin check is a TOCTOU that can strip
                    # every admin.
                    UserGroup.objects.select_for_update().get(pk=group.pk)
                    direct_admin_count = User.objects.filter(
                        user_groups__name="BI-UG-ADM"
                    ).count()
                    removing = group.user_set.filter(pk__in=user_ids).count()
                    if direct_admin_count - removing < 1:
                        return Response(
                            {"error": "attemptToRemoveOnlyAdminUserGroup"},
                            status=status.HTTP_403_FORBIDDEN,
                        )
                elif self._blocks_domain_admin_self_removal(
                    request.user, group, user_ids, team_ids
                ):
                    return Response(
                        {"error": "attemptToRemoveSelfFromDomainAdminGroup"},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                teams = self._take_off_teams(request, group, team_ids)
                group.user_set.remove(*users)
        except (PermissionDenied, DRFValidationError) as exc:
            return self._error_response(exc)

        logger.info(
            "users removed from user group",
            user_group=group,
            users=list(users),
            teams=teams,
            actor=request.user,
        )
        return Response({"count": group.user_set.count(), "teams": group.teams.count()})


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
    # folder_subtree: every domain below the ones asked for, not only their children.
    SUBTREE_FILTER = "parent_folder"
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
    usage_relations = (
        ("iam.Folder", "parent_folder"),
        ("core.Perimeter", "folder"),
        ("core.RiskAssessment", "folder"),
        ("core.FindingsAssessment", "folder"),
        ("pmbok.Accreditation", "folder"),
        ("tprm.Entity", "folder"),
        ("core.Asset", "folder"),
        ("core.AppliedControl", "folder"),
        ("core.Evidence", "folder"),
        ("core.TaskTemplate", "folder"),
        ("privacy.Processing", "folder"),
    )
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

    def _iam_group_cleanup_domains(self, user) -> models.QuerySet:
        """The domains whose IAM groups `user` may clean. Changing the domain is
        required as well as deleting its groups: the cleanup switches its
        `create_iam_groups` flag off."""
        return Folder.objects.filter(
            content_type=Folder.ContentType.DOMAIN,
            id__in=RoleAssignment.get_allowed_folder_ids(user, ("change", Folder)),
        ).filter(
            id__in=RoleAssignment.get_allowed_folder_ids(user, ("delete", UserGroup))
        )

    @action(detail=False, methods=["get", "post"], url_path="clean-unused-iam-groups")
    def clean_unused_iam_groups(self, request):
        """Remove the IAM groups of the domains where none of them is in use,
        among the domains the caller manages, and switch `create_iam_groups` off
        there. A domain's groups go together or not at all: one of them in use
        (see `UserGroup.uses`) keeps them all.

        GET returns what a POST would do, POST does it. Both answer `groups`,
        the number of groups removed, and `domains`, the domains that lose
        theirs: `id`, `str`, `path` and `groups`, by path. A POST may carry
        `folders`, the ids of the domains to clean among those: the others are
        left as they are. 403 when the caller manages no domain.
        """
        managed = self._iam_group_cleanup_domains(request.user)
        if not managed.exists():
            raise PermissionDenied()

        # Only a POST removes anything: a HEAD is routed here as a GET.
        if request.method != "POST":
            removed = Counter(
                Folder.cleanable_iam_groups(managed).values_list("folder_id", flat=True)
            )
        else:
            selected = request.data.get("folders")
            if selected is not None:
                try:
                    selected = {UUID(str(folder_id)) for folder_id in selected}
                except TypeError, ValueError:
                    return Response(
                        {"folders": "invalidParameters"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            with transaction.atomic():
                # The tree first, as a domain deletion takes it: one order
                # rules out a deadlock.
                Folder._lock_folder_tree()
                if selected is None:
                    removed = Counter(Folder.clean_unused_iam_groups(managed))
                else:
                    # In batches: a selection can hold more ids than a query
                    # takes as parameters.
                    removed = Counter()
                    chosen = sorted(selected)
                    for start in range(0, len(chosen), 500):
                        removed.update(
                            Folder.clean_unused_iam_groups(
                                managed.filter(pk__in=chosen[start : start + 500])
                            )
                        )

        # Matched here and not in a query: on a large instance the ids are more
        # than a query takes as parameters.
        domains = sorted(
            (
                {
                    "id": str(folder.id),
                    "str": str(folder),
                    "path": [
                        ancestor.name for ancestor in folder.get_folder_full_path()
                    ],
                    "groups": removed[folder.id],
                }
                for folder in managed.prefetch_related("ancestors")
                if folder.id in removed
            ),
            key=lambda domain: [name.casefold() for name in domain["path"]],
        )
        groups = sum(removed.values())
        if request.method == "POST":
            logger.info(
                "unused IAM groups cleaned",
                groups=groups,
                domains=[domain["id"] for domain in domains],
                actor=request.user,
            )
        return Response({"groups": groups, "domains": domains})

    @action(detail=False, methods=["post"])
    def reorganize(self, request):
        """Apply a set of folder moves and deletions as one transaction.

        Payload: {"moves": [{"folder", "parent_folder", "from_parent"}],
                  "deletes": [{"folder"}]}
        """
        from .library_evidence import ReorganisationConflict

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
            if folder.content_type == Folder.ContentType.ROOT:
                conflicts.append({"folder": folder_id, "reason": "cannotMoveRoot"})
                continue
            if target is None:
                conflicts.append({"folder": folder_id, "reason": "targetGone"})
                continue
            # Enclaves are third-party spaces: no domain goes under one.
            if folder.content_type != Folder.ContentType.DOMAIN or (
                target.content_type
                not in (Folder.ContentType.DOMAIN, Folder.ContentType.ROOT)
            ):
                conflicts.append({"folder": folder_id, "reason": "onlyDomains"})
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
            if folder.content_type != Folder.ContentType.DOMAIN:
                conflicts.append({"folder": folder_id, "reason": "onlyDomains"})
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

    def cascade_blockers(self, instance):
        """What outlives the folder while configured with a group that goes
        with it: a portal or a quick form whose audience names the group (without
        it, it could be open to everyone), the SSO settings that list it as a
        default group (a first sign-in would fail on it)."""
        deleted_folders = set(
            instance.get_sub_folders(include_self=True).values_list("pk", flat=True)
        )
        return [
            kept
            for kept in UserGroup.configured_with(
                UserGroup.objects.filter(folder__in=deleted_folders)
            )
            if getattr(Folder.get_folder(kept), "pk", None) not in deleted_folders
        ]

    def perform_destroy(self, instance):
        # The tree, then the groups that go with the folder, held until the
        # commit and taken before cascade_blockers tests them.
        with transaction.atomic():
            Folder._lock_folder_tree()
            UserGroup.lock_before_removal(
                UserGroup.objects.filter(
                    folder__in=instance.get_sub_folders(include_self=True)
                )
            )
            super().perform_destroy(instance)

    @staticmethod
    def _folder_emptiness_blocker(folder, content_models) -> "str | None":
        """Why this folder may not be deleted, or None."""
        if Folder.objects.filter(parent_folder=folder).exists():
            return "hasSubDomains"
        for model in content_models:
            if model.objects.filter(folder=folder).exists():
                return "notEmpty"
        # Its groups go with the folder. People in them are no reason to keep it,
        # but a group something is configured with is: left without its audience
        # group, a portal or a quick form would be open to everyone, and a first
        # SSO sign-in fails on a default group that is gone.
        if UserGroup.objects.filter(
            UserGroup.uses(beyond_members=True), folder=folder
        ).exists():
            return "groupRestrictsAccess"
        return None

    def _authorize_reorganisation(self, planned, planned_deletes):
        """Check every right on the tree as it stands, before anything moves.

        Rights are inherited through the tree, so checking a folder once part of the
        plan is applied would answer for a position the user was never granted.
        """
        serializer = self.get_serializer_class(action="partial_update")(
            context=self.get_serializer_context()
        )
        for folder, target, _ in planned:
            serializer._check_object_perm(folder, "change")
            # The target was visible before the lock; it may not be any more.
            serializer._check_object_perm(folder, "view", folder=target)
            serializer._check_object_perm(folder, "add", folder=target)
        for folder in planned_deletes:
            serializer._check_object_perm(folder, "delete")

    @staticmethod
    def _parents_first(planned):
        """Order the moves by depth in the final tree.

        Each folder then lands under a chain already in its final place, so a valid
        arrangement (swapping a parent and its child) never goes through a cycle.
        """
        parents = dict(Folder.objects.values_list("id", "parent_folder_id"))
        parents.update({folder.id: target.id for folder, target, _ in planned})

        def depth(folder_id):
            hops = 0
            while (folder_id := parents.get(folder_id)) is not None:
                hops += 1
                if hops > len(parents):
                    raise DRFValidationError(
                        {"parent_folder": ["errorFolderGraphMustNotContainCycles"]}
                    )
            return hops

        return sorted(planned, key=lambda move: depth(move[0].id))

    def _apply_reorganisation(self, planned, planned_deletes):
        from .library_evidence import ReorganisationConflict

        with transaction.atomic():
            # First, as in Folder.save(): the shape checked below must be the one the
            # moves are applied to, and the same lock order rules out a deadlock.
            Folder._lock_folder_tree()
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

            self._authorize_reorganisation(planned, planned_deletes)

            # Without the request the serializer skips its permission checks, done
            # above; it still applies the edition's nesting policy.
            context = self.get_serializer_context()
            context.pop("request")
            for folder, target, _ in self._parents_first(planned):
                serializer = self.get_serializer_class(action="partial_update")(
                    folder,
                    data={"parent_folder": str(target.id)},
                    partial=True,
                    context=context,
                )
                serializer.is_valid(raise_exception=True)
                serializer.save()

            # Last, so a folder emptied by the moves above qualifies. The model scan
            # is resolved once for the whole batch, not per folder. The groups that
            # go with the folders are locked before they are tested.
            if planned_deletes:
                UserGroup.lock_before_removal(
                    UserGroup.objects.filter(folder__in=planned_deletes)
                )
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
        if include_perimeters:
            viewable_perimeters = set(
                RoleAssignment.get_viewable_object_ids(request.user, Perimeter)
            )
            perimeters_by_folder = {
                folder_id: [p for p in perimeters if p["id"] in viewable_perimeters]
                for folder_id, perimeters in perimeters_by_folder.items()
            }

        # Opt-in: one grouped query per curated content model.
        with_counts = request.query_params.get("with_counts", "").lower() in [
            "true",
            "1",
            "yes",
        ]
        content_counts = (
            folder_direct_content_counts(request.user) if with_counts else None
        )

        # Ancestors, so viewable folders aren't orphaned, but none above an enclave.
        # In memory: against the DB this cost one query per folder per level.
        root_folder = Folder.get_root_folder()
        enclave_ids = {
            f["id"]
            for children in children_by_parent.values()
            for f in children
            if f["content_type"] == Folder.ContentType.ENCLAVE
        }
        needed_folders = folders_shown_in_tree(viewable_objects, parent_of, enclave_ids)
        children_by_parent = children_by_shown_parent(
            children_by_parent, parent_of, needed_folders, root_folder.id
        )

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
        """Export the domain as a zip file containing a JSON dump of all objects and their relationships

        `?include_assignments=true` adds who the objects are assigned to (users by
        email address), their commitments and the requirement assignments.
        """
        from serdes import domain_io

        return domain_io.export_domain(
            self.get_object(),
            request.user,
            include_assignments=request.query_params.get(
                "include_assignments", ""
            ).lower()
            == "true",
        )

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
            if "experience" in new_ui:
                new_experience = new_ui.get("experience")
                if new_experience not in ("new", "basics", "expert"):
                    return Response(
                        {"error": "This experience level doesn't exist."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                ui_prefs["experience"] = new_experience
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
