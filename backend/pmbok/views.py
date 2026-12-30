import structlog
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response


from core.constants import CURRENCY_CHOICES
from core.models import (
    Answer,
    Asset,
    LoadedLibrary,
    PresetJourney,
    Question,
    QuickForm,
    QuickFormResponse,
    StoredLibrary,
)
from core.object_references import ReferenceError_
from core.quick_form_apply import form_guide
from core.views import BaseModelViewSet, start_quick_form_response
from custom_fields.filters import CustomFieldFilterBackend, CustomFieldSearchFilter
from core.search_filters import LabelSearchFilter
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
from iam.models import Folder, RoleAssignment
from pmbok.security_status import (
    SIGN_OFF_PREFETCH,
    filter_by_status,
    overview,
    project_rows,
)
from pmbok.security_targets import (
    may_use_preset,
    start_journey,
    stored_preset,
)
from pmbok.serializers import ResponsibilityMatrixActivityReadSerializer

logger = structlog.get_logger(__name__)

LONG_CACHE_TTL = 60  # mn

STARTER_URN = "urn:intuitem:risk:library:app-qualification"


class GenericCollectionViewSet(BaseModelViewSet):
    model = GenericCollection
    serializers_module = "pmbok.serializers"
    filterset_fields = [
        "folder",
        "filtering_labels",
    ]
    search_fields = ["name", "description", "ref_id"]
    ordering = ["created_at"]

    @action(detail=True, name="Get write data")
    def object(self, request, pk):
        serializer_class = self.get_serializer_class(action="update")
        return Response(
            serializer_class(
                self.get_object(), context=self.get_serializer_context()
            ).data
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Generic Collection status choices")
    def status(self, request):
        return Response({})


class AccreditationViewSet(BaseModelViewSet):
    model = Accreditation
    serializers_module = "pmbok.serializers"
    filterset_fields = [
        "folder",
        "status",
        "category",
        "author",
        "authority",
        "asset",
        "linked_collection",
        "checklist",
        "filtering_labels",
        "expiry_date",
    ]
    search_fields = ["name", "description", "ref_id", "authority", "authority_name"]
    ordering = ["created_at"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Accreditation status choices")
    def status(self, request):
        return Response(dict(Accreditation.STATUS_CHOICES))

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Accreditation category choices")
    def category(self, request):
        return Response(dict(Accreditation.CATEGORY_CHOICES))


class ProjectViewSet(BaseModelViewSet):
    model = Project
    serializers_module = "pmbok.serializers"
    filter_backends = [
        CustomFieldSearchFilter if backend is LabelSearchFilter else backend
        for backend in BaseModelViewSet.filter_backends
    ] + [CustomFieldFilterBackend]
    filterset_fields = [
        "folder",
        "kind",
        "status",
        "priority",
        "health",
        "owner",
        "sponsor",
        "parent_project",
        "main_asset",
        "main_asset__security_tier",
        "linked_collection",
        "filtering_labels",
    ]
    search_fields = ["name", "description", "ref_id", "purpose", "objectives"]
    ordering = ["created_at"]

    def get_queryset(self):
        # Prefetch custom field values so the serializer's custom_fields dict
        # doesn't trigger one query per row.
        return (
            super()
            .get_queryset()
            .select_related("main_asset__security_tier")
            .prefetch_related(
                "custom_field_values__definition",
                "main_asset__lifecycle_stage",
                *SIGN_OFF_PREFETCH,
            )
        )

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if self.request.query_params.get("main_asset__security_tier"):
            # Or the result would tell the tier of an asset they may not view.
            queryset = queryset.filter(
                main_asset__in=RoleAssignment.get_viewable_object_ids(
                    self.request.user, Asset
                )
            )
        if statuses := self.request.query_params.getlist("security_status"):
            queryset = filter_by_status(queryset, statuses, self.request.user)
        return queryset

    @action(detail=False, url_path="security-overview", name="Security overview")
    def security_overview(self, request):
        return Response(
            overview(self.filter_queryset(self.get_queryset()), request.user)
        )

    @action(detail=False, url_path="security-situations", name="Security situations")
    def security_situations(self, request):
        return self.get_paginated_response(
            project_rows(
                self.filter_queryset(self.get_queryset()),
                request.user,
                self.paginate_queryset,
            )
        )

    def _security_forms(self) -> dict[str, tuple]:
        """{id: (form, config)} of the forms that can qualify a project."""
        readable = RoleAssignment.get_viewable_object_ids(self.request.user, QuickForm)
        return {
            str(form.id): (form, entry.get("config") or {})
            for form in QuickForm.objects.filter(
                id__in=readable, enabled=True
            ).order_by("name")
            for entry in form.on_accept or []
            if entry.get("target") == "asset.project"
        }

    def _starter(self) -> StoredLibrary | None:
        """The shipped form's library, while it is unloaded and the user may load it."""
        stored = (
            StoredLibrary.objects.filter(urn=STARTER_URN).order_by("-version").first()
        )
        if (
            stored is None
            or LoadedLibrary.objects.filter(urn=STARTER_URN).exists()
            or not RoleAssignment.is_object_readable(
                self.request.user, StoredLibrary, stored.id
            )
            or not RoleAssignment.is_access_allowed(
                user=self.request.user,
                perm=Permission.objects.get(codename="add_loadedlibrary"),
                folder=Folder.get_root_folder(),
            )
        ):
            return None
        return stored

    def _open_response(self, project, form, config) -> str | None:
        """The qualification of this project already under way with `form`."""
        responses = QuickFormResponse.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(
                self.request.user, QuickFormResponse
            ),
            quick_form=form,
        ).exclude(status=QuickFormResponse.Status.CLOSED)
        if project.main_asset_id:
            responses = responses.filter(subject_object_id=project.main_asset_id)
        # Only the answer naming the project ties a response to it.
        answers = Answer.objects.filter(
            response__in=responses,
            question__urn=str(config.get("project_question")).lower(),
        ).values_list("response_id", "value")
        return next(
            (str(id) for id, value in answers if str(project.pk) in (value or [])),
            None,
        )

    @action(detail=True, url_path="security-forms", name="Forms that qualify it")
    def security_forms(self, request, pk):
        project = self.get_object()
        forms = [
            {
                "id": key,
                "name": form.get_name_translated,
                "description": form.get_description_translated,
                "guide": form_guide(form),
                "open_response": self._open_response(project, form, config),
            }
            for key, (form, config) in self._security_forms().items()
        ]
        if not forms and (starter := self._starter()):
            # Not loaded yet: told from the library, never saved.
            content = starter.content["quick_forms"][0]
            fields = ("description", "use_when", "translations", "on_accept")
            form = QuickForm(**{k: content[k] for k in fields if k in content})
            forms = [
                {
                    "id": STARTER_URN,
                    "name": starter.get_name_translated,
                    "description": form.get_description_translated,
                    "guide": form_guide(form),
                }
            ]
        return Response(forms)

    # PUT, as POST would ask for `add_project`.
    @action(detail=True, methods=["put"], name="Qualify the project's main asset")
    def qualify(self, request, pk):
        """Answer `quick_form` about this project, or with `start_journey` build the
        journey at once: its main asset already has a tier."""
        project = self.get_object()
        start = bool(request.data.get("start_journey"))
        permission = "add_presetjourney" if start else "add_quickformresponse"
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename=permission),
            folder=project.folder,
        ):
            return Response(
                {"error": "permissionDenied"}, status=status.HTTP_403_FORBIDDEN
            )
        wanted = str(request.data.get("quick_form"))
        if wanted == STARTER_URN:
            if (starter := self._starter()) and (error := starter.load()):
                logger.error("Failed to load the qualification form", error=error)
            wanted = str(
                QuickForm.objects.filter(library__urn=STARTER_URN)
                .values_list("id", flat=True)
                .first()
            )
        form, config = self._security_forms().get(wanted, (None, None))
        if form is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if start:
            stored = stored_preset(config.get("preset"))
            with transaction.atomic():
                # The permission was checked on this folder.
                project = get_object_or_404(
                    Project.objects.select_for_update(),
                    pk=project.pk,
                    folder=project.folder_id,
                )
                journey = PresetJourney.objects.filter(project=project).first()
                if journey is None:
                    asset = project.main_asset
                    if asset and not RoleAssignment.is_object_readable(
                        request.user, Asset, asset.pk
                    ):
                        asset = None
                    if stored is None or asset is None or asset.security_tier is None:
                        return Response(
                            {
                                "error": "assetTierRequired"
                                if stored
                                else "presetNotFound"
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    if not may_use_preset(request.user, stored.urn):
                        return Response(
                            {"error": "presetNotInstalled"},
                            status=status.HTTP_403_FORBIDDEN,
                        )
                    journey = start_journey(project, stored, request.user)
            return Response({"redirect": f"/journeys/{journey.id}"})
        if project.main_asset_id is None and project.security_work_started():
            # Its asset was deleted: no answer could be accepted for another one.
            return Response(
                {"error": "mainAssetLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        question = Question.objects.filter(
            page__quick_form=form, urn__iexact=str(config.get("project_question"))
        ).first()
        try:
            response, resumed = start_quick_form_response(
                request.user,
                subject_id=project.main_asset_id,
                quick_form=form,
                folder=project.folder,
                references={question: project.id} if question else None,
            )
        except ReferenceError_ as e:
            logger.info("Rejected qualification", error=e.detail or e.code)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"redirect": f"/quick-form-responses/{response.id}", "resumed": resumed}
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Project priority choices")
    def priority(self, request):
        return Response(
            [{"value": v, "label": str(label)} for v, label in Project.PRIORITY]
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Project kind choices")
    def kind(self, request):
        return Response(
            [{"value": v, "label": str(label)} for v, label in Project.Kind.choices]
        )

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get supported currency choices")
    def currencies(self, request):
        return Response(
            [
                {"value": code, "label": f"{code} – {name}"}
                for code, name in CURRENCY_CHOICES
            ]
        )


class ResponsibilityRoleViewSet(BaseModelViewSet):
    # Read-only: roles are seeded via ResponsibilityRole.create_default_roles().
    model = ResponsibilityRole
    serializers_module = "pmbok.serializers"
    filterset_fields = ["folder", "taxonomy", "builtin", "is_visible"]
    search_fields = ["code", "name", "description"]
    ordering = ["taxonomy", "order", "code"]
    http_method_names = ["get", "head", "options"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Responsibility Role taxonomy choices")
    def taxonomy(self, request):
        return Response(dict(ResponsibilityRole.Taxonomy.choices))


class ResponsibilityMatrixViewSet(BaseModelViewSet):
    model = ResponsibilityMatrix
    serializers_module = "pmbok.serializers"
    filterset_fields = ["folder", "preset", "roles", "filtering_labels"]
    search_fields = ["name", "description", "ref_id"]
    ordering = ["created_at"]

    @method_decorator(cache_page(60 * LONG_CACHE_TTL))
    @action(detail=False, name="Get Responsibility Matrix preset choices")
    def preset(self, request):
        return Response(dict(ResponsibilityMatrix.Preset.choices))

    @action(detail=True, methods=["post"], url_path="cycle-cell")
    def cycle_cell(self, request, pk=None):
        # Body: {activity, actor, direction: "forward"|"backward"}.
        # Returns: {role: {id, code, name, color} | null, assignment_id: uuid | null}.
        # Cycles empty -> roles[0] -> ... -> roles[-1] -> empty.
        matrix = self.get_object()
        activity_id = request.data.get("activity")
        actor_id = request.data.get("actor")
        direction = request.data.get("direction", "forward")
        if not activity_id or not actor_id:
            return Response(
                {"detail": "activity and actor are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            activity = matrix.activities.get(id=activity_id)
        except ResponsibilityMatrixActivity.DoesNotExist:
            return Response(
                {"detail": "activity does not belong to this matrix"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Off-matrix actor assignments would persist in the DB even if the UI hides them.
        if not matrix.matrix_actors.filter(actor_id=actor_id).exists():
            return Response(
                {"detail": "actor is not a member of this matrix"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        roles = list(matrix.roles.all().order_by("order", "code"))
        if not roles:
            return Response(
                {"detail": "this matrix has no roles attached"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            existing = ResponsibilityAssignment.objects.filter(
                activity=activity, actor_id=actor_id
            ).first()
            if existing is None:
                next_role = roles[0] if direction == "forward" else roles[-1]
            else:
                current_idx = next(
                    (i for i, r in enumerate(roles) if r.id == existing.role_id), -1
                )
                if direction == "forward":
                    next_idx = current_idx + 1
                    next_role = roles[next_idx] if next_idx < len(roles) else None
                else:
                    next_idx = current_idx - 1
                    next_role = roles[next_idx] if next_idx >= 0 else None

            if next_role is None:
                if existing:
                    existing.delete()
                payload = {"role": None, "assignment_id": None}
            else:
                if existing:
                    existing.role = next_role
                    existing.save(update_fields=["role", "updated_at"])
                    assignment = existing
                else:
                    # Concurrent cycle-cells race here; loser hits the unique constraint, then patches the winner's row.
                    try:
                        assignment = ResponsibilityAssignment.objects.create(
                            activity=activity, actor_id=actor_id, role=next_role
                        )
                    except IntegrityError:
                        assignment = ResponsibilityAssignment.objects.get(
                            activity=activity, actor_id=actor_id
                        )
                        assignment.role = next_role
                        assignment.save(update_fields=["role", "updated_at"])
                payload = {
                    "role": {
                        "id": str(next_role.id),
                        "code": next_role.code,
                        "name": next_role.name,
                        "color": next_role.color,
                    },
                    "assignment_id": str(assignment.id),
                }

        return Response(payload)

    @action(detail=True, methods=["post"], url_path="reorder-activities")
    def reorder_activities(self, request, pk=None):
        # Body: {ids: [activity_uuid, ...]} in the desired display order.
        matrix = self.get_object()
        ids = request.data.get("ids") or []
        with transaction.atomic():
            for idx, aid in enumerate(ids):
                ResponsibilityMatrixActivity.objects.filter(
                    id=aid, matrix=matrix
                ).update(order=idx)
        return Response({"updated": len(ids)})

    @action(detail=True, methods=["post"], url_path="reorder-actors")
    def reorder_actors(self, request, pk=None):
        # Body: {ids: [matrix_actor_uuid, ...]} in the desired column order.
        matrix = self.get_object()
        ids = request.data.get("ids") or []
        with transaction.atomic():
            for idx, mid in enumerate(ids):
                ResponsibilityMatrixActor.objects.filter(id=mid, matrix=matrix).update(
                    order=idx
                )
        return Response({"updated": len(ids)})


class ResponsibilityMatrixActorViewSet(BaseModelViewSet):
    model = ResponsibilityMatrixActor
    serializers_module = "pmbok.serializers"
    filterset_fields = ["matrix", "actor"]
    ordering = ["order", "id"]

    def perform_destroy(self, instance):
        # Remove the actor's assignments in this matrix as part of the same transaction.
        with transaction.atomic():
            ResponsibilityAssignment.objects.filter(
                activity__matrix=instance.matrix, actor=instance.actor
            ).delete()
            instance.delete()


class ResponsibilityMatrixActivityViewSet(BaseModelViewSet):
    model = ResponsibilityMatrixActivity
    serializers_module = "pmbok.serializers"
    filterset_fields = ["matrix"]
    search_fields = ["name", "description"]
    ordering = ["matrix", "order"]

    def update(self, request, *args, **kwargs):
        # Return the Read shape so the frontend can rehydrate M2M links without
        # re-fetching lookup pools (~7 fetches per matrix detail mount). Masked like
        # `retrieve`: the activity may link objects the user cannot view.
        response = super().update(request, *args, **kwargs)
        instance = self.get_object()
        response.data = self._mask_related_objects(
            ResponsibilityMatrixActivityReadSerializer(instance)
        )
        return response


class ResponsibilityAssignmentViewSet(BaseModelViewSet):
    # Read-only: writes route through ResponsibilityMatrixViewSet.cycle_cell, which
    # validates actor-in-matrix and role-in-taxonomy. Direct writes would bypass both.
    model = ResponsibilityAssignment
    serializers_module = "pmbok.serializers"
    filterset_fields = ["activity", "actor", "role", "activity__matrix"]
    ordering = ["activity", "role", "actor"]
    http_method_names = ["get", "head", "options"]
