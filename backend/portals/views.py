import re

import structlog
from django.conf import settings
from django.contrib.auth.models import Permission
from django.db import transaction
from django.db.models import F, Q
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, NotFound, PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.email_utils import _language_code as email_language
from core.models import (
    Actor,
    QuickFormResponse,
    RequirementAssessment,
    RequirementAssignment,
)
from core.permissions import FeatureFlagRequired
from core.serializers import (
    ComplianceAssessmentWriteSerializer,
    QuickFormResponseWriteSerializer,
)
from core.views import (
    PERSONAL_FOLDER_SENTINEL,
    BaseModelViewSet,
    EvidenceUploadThrottle,
    entitled_quick_form_publications,
    escape_excel_formula,
    get_or_create_personal_folder,
    start_quick_form_response,
)
from global_settings.utils import ff_is_enabled, general_setting_is_enabled
from iam.models import Folder, RoleAssignment

logger = structlog.get_logger(__name__)

# The whole feature is opt-in: the API is unreachable unless `custom_portals` is on,
# mirroring the UI flag gating so a flag-off build can't reach it through the API.
FEATURE_FLAG = "custom_portals"
# A quick-form tile spans two features. `FeatureFlagRequired` reads a single view-level
# attribute and ORs a tuple, so the second flag is checked per-action instead.
QUICK_FORMS_FLAG = "quick_forms"


class CustomPortalsViewSet(BaseModelViewSet):
    feature_flag = FEATURE_FLAG

    def get_permissions(self):
        return super().get_permissions() + [FeatureFlagRequired()]


class PublicPortalAPIView(APIView):
    """Base for the unauthenticated trust-center endpoints: token-gated, and only live
    while `custom_portals` is enabled."""

    permission_classes = [FeatureFlagRequired]
    authentication_classes = []
    feature_flag = FEATURE_FLAG


from .access import (
    can_email_links,
    digest,
    email_links,
    grant,
    is_served,
    submit,
)
from .models import (
    DocumentAccessRequest,
    FrameworkSnapshot,
    Portal,
    PortalPreset,
    PublicDocument,
)
from .publication import publish_version, readable_document
from .serializers import (
    TEXT_BLOCKS,
    AccessSubmissionSerializer,
    FrameworkSnapshotReadSerializer,
    PortalReadSerializer,
    PortalWriteSerializer,
    PublicDocumentReadSerializer,
    PublishDocumentSerializer,
    _tile_refs,
    can_snapshot_audit,
)
from .snapshots import compute_snapshot


class PortalPresetViewSet(CustomPortalsViewSet):
    model = PortalPreset
    serializers_module = "portals.serializers"
    filterset_fields = ["folder", "provider"]
    search_fields = ["name", "description", "ref_id", "urn"]

    def _reject_if_library_backed(self):
        if self.get_object().urn is not None:
            return Response(
                {"detail": "Library-backed presets are read-only. Duplicate first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    def update(self, request, *args, **kwargs):
        return self._reject_if_library_backed() or super().update(
            request, *args, **kwargs
        )

    def partial_update(self, request, *args, **kwargs):
        return self._reject_if_library_backed() or super().partial_update(
            request, *args, **kwargs
        )

    def destroy(self, request, *args, **kwargs):
        return self._reject_if_library_backed() or super().destroy(
            request, *args, **kwargs
        )


def _resolve_launch_folder(request, target):
    """Resolve the domain for a launched assessment: forced by the author when the tile
    carries one, otherwise the clicker's choice (a reachable domain, or their personal
    'My space'). Returns (folder, error_response) with exactly one non-None."""
    folder_id = target.get("folder") or request.data.get("folder")
    if not folder_id:
        return None, Response(
            {"detail": "Select a domain."}, status=status.HTTP_400_BAD_REQUEST
        )
    if folder_id == PERSONAL_FOLDER_SENTINEL:
        if not general_setting_is_enabled("personal_folders"):
            return None, Response(
                {"detail": "Personal folders are not enabled."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        folder = get_or_create_personal_folder(request.user)
        if folder is None:
            return None, Response(
                {"detail": "Personal folders are not configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return folder, None
    folder = Folder.objects.filter(pk=folder_id).first()
    if folder is None:
        return None, Response(
            {"detail": "Domain not found."}, status=status.HTTP_404_NOT_FOUND
        )
    return folder, None


def _provision_auditee_assignment(assessment, folder, user):
    """Self-service: provision the assignment ready to answer. 'draft' would show the
    respondent "Not started yet" (only a reviewer can start it), and requirements_list
    intersects with this M2M — an empty set shows nothing — so assign the whole in-scope
    assessment."""
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=assessment,
        folder=folder,
        status=RequirementAssignment.Status.IN_PROGRESS,
    )
    assignment.actor.set([user.actor])
    assignment.requirement_assessments.set(
        assessment.get_requirement_assessments(include_non_assessable=True)
    )
    return assignment


class PortalViewSet(CustomPortalsViewSet):
    model = Portal
    serializers_module = "portals.serializers"
    filterset_fields = ["folder", "status", "is_public", "is_default", "enabled"]
    search_fields = ["name", "description"]

    def _entitled_queryset(self, request):
        """Portals the current user may see: enabled, and either targeted at one of
        the user's groups, untargeted (visible to all), public, or the default.
        Audience entitlement is the access control here, so this intentionally
        bypasses IAM folder scoping (like the dashboard endpoints)."""
        if request.user.is_third_party:
            # Vendors have their own dashboard: an untargeted portal is for staff.
            return Portal.objects.none()
        groups = request.user.user_groups.all()
        return (
            Portal.objects.filter(enabled=True, status=Portal.Status.PUBLISHED)
            .filter(
                Q(audience_groups__in=groups)
                | Q(audience_groups__isnull=True)
                | Q(is_public=True)
                | Q(is_default=True)
            )
            .distinct()
            .order_by("order", "name")
        )

    @action(detail=False, methods=["get"])
    def mine(self, request):
        portals = self._entitled_queryset(request)
        return Response(
            [
                {"id": str(p.id), "name": p.name, "is_default": p.is_default}
                for p in portals
            ]
        )

    @action(detail=True, methods=["get"])
    def content(self, request, pk=None):
        portal = self._entitled_queryset(request).filter(pk=pk).first()
        if portal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "id": str(portal.id),
                "name": portal.name,
                "branding": portal.branding,
                "sections": (portal.content or {}).get("sections", []),
            }
        )

    @action(detail=False, methods=["post"], url_path="from-preset")
    def from_preset(self, request):
        """Clone a preset's design into a new editable portal (cord cut, no sync)."""
        preset = PortalPreset.objects.filter(pk=request.data.get("preset")).first()
        if preset is None:
            return Response(
                {"detail": "Preset not found."}, status=status.HTTP_404_NOT_FOUND
            )
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="view_portalpreset"),
            folder=preset.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        data = {
            "name": request.data.get("name") or preset.name,
            "folder": str(preset.folder_id),
            "content": preset.content,
            "source_ref": preset.urn or preset.ref_id or str(preset.id),
        }
        serializer = PortalWriteSerializer(data=data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        portal = serializer.save()
        return Response(
            PortalReadSerializer(portal).data, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"], url_path="regenerate-public-token")
    def regenerate_public_token(self, request, pk=None):
        """Mint a fresh public token, instantly revoking any link built on the old one."""
        import secrets

        portal = self.get_object()
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_portal"),
            folder=portal.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        portal.public_token = secrets.token_urlsafe(32)
        portal.save(update_fields=["public_token"])
        return Response({"public_token": portal.public_token})

    @staticmethod
    def _find_item(portal, item_id):
        for section in (portal.content or {}).get("sections", []):
            for item in section.get("items", []):
                if item.get("id") == item_id:
                    return item
        return None

    @action(detail=True, methods=["post"], url_path="launch-assessment")
    def launch_assessment(self, request, pk=None):
        """Instantiate the audit configured on an 'assessment' tile, then hand back the
        route the clicker should land on. The framework / domain / mode come from the
        author-stored tile config (never the request body) so a clicker can only create
        what the portal author wired up."""
        portal = self._entitled_queryset(request).filter(pk=pk).first()
        if portal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        item = self._find_item(portal, request.data.get("item"))
        if item is None or item.get("kind") != "assessment":
            return Response(
                {"detail": "Tile not found."}, status=status.HTTP_404_NOT_FOUND
            )

        target = item.get("target") or {}
        framework_id = target.get("framework")
        if not framework_id:
            return Response(
                {"detail": "Tile is misconfigured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        folder, err = _resolve_launch_folder(request, target)
        if err is not None:
            return err
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_complianceassessment"),
            folder=folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)

        # Name defaults to the tile title; the clicker may override only when the
        # author opted in (user_names).
        name = item.get("title") or ""
        if target.get("user_names") and request.data.get("name"):
            name = request.data.get("name")
        data = {
            "name": name.strip() or "Assessment",
            "framework": framework_id,
            "folder": str(folder.id),
        }
        igs = target.get("implementation_groups") or []
        if igs:
            data["selected_implementation_groups"] = igs
        # Author-configured field visibility; the serializer merges it over the
        # framework defaults, so a partial map is fine.
        field_visibility = target.get("field_visibility")
        if field_visibility:
            data["field_visibility"] = field_visibility
        serializer = ComplianceAssessmentWriteSerializer(
            data=data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            assessment = serializer.save()
            assessment.create_requirement_assessments()
            if target.get("mode") == "auditee":
                assignment = _provision_auditee_assignment(
                    assessment, folder, request.user
                )
                return Response({"redirect": f"/auditee-assessments/{assignment.id}"})

        return Response({"redirect": f"/compliance-assessments/{assessment.id}"})

    @action(detail=True, methods=["post"], url_path="launch-quick-form")
    def launch_quick_form(self, request, pk=None):
        """Open the quick form wired on a 'quickForm' tile and hand back the route the
        clicker should land on. The form and domain come from the author-stored tile
        config, never the request body."""
        if not ff_is_enabled(QUICK_FORMS_FLAG):
            return Response(
                {"detail": "This feature is not enabled."},
                status=status.HTTP_403_FORBIDDEN,
            )
        portal = self._entitled_queryset(request).filter(pk=pk).first()
        if portal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        item = self._find_item(portal, request.data.get("item"))
        if item is None or item.get("kind") != "quickForm":
            return Response(
                {"detail": "Tile not found."}, status=status.HTTP_404_NOT_FOUND
            )

        target = item.get("target") or {}

        # A tile that names a publication defers to it entirely — form, domain,
        # reviewers, drafts policy — so the two entry points cannot drift, and the
        # audience becomes the authorisation in place of folder RBAC.
        publication_id = target.get("publication")
        if publication_id:
            publication = (
                entitled_quick_form_publications(request.user)
                .filter(pk=publication_id)
                .first()
            )
            if publication is None:
                return Response(status=status.HTTP_403_FORBIDDEN)
            response_object, resumed = start_quick_form_response(
                request.user, publication
            )
            return Response(
                {
                    "redirect": f"/quick-form-responses/{response_object.id}",
                    "resumed": resumed,
                    "ref_id": response_object.ref_id,
                }
            )

        quick_form_id = target.get("quick_form")
        if not quick_form_id:
            return Response(
                {"detail": "Tile is misconfigured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        folder, err = _resolve_launch_folder(request, target)
        if err is not None:
            return err
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_quickformresponse"),
            folder=folder,
        ):
            # An inline tile borrows folder RBAC, so an author can wire a domain their
            # audience cannot reach. Say so instead of failing anonymously.
            return Response(
                {"detail": "You cannot file a request in this domain."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Actors are attached outside the serializer: its m2m visibility check is
        # scoped to the caller, and a self-service requester typically cannot view
        # any Actor at all — not even their own. Neither link is user input: the
        # respondent is the caller, the reviewers come from the author-configured
        # tile, so the check has nothing to protect here.
        clicker = Actor.objects.filter(user=request.user, entity__isnull=True).first()
        with transaction.atomic():
            return self._launch_or_resume(
                request, item, target, folder, clicker, quick_form_id
            )

    def _launch_or_resume(self, request, item, target, folder, clicker, quick_form_id):
        """The draft check and the create, under one transaction so the lock holds
        across both."""

        # Many submitted requests are the point of a self-service tile; many
        # simultaneous half-filled drafts of the same form by the same person are
        # not. Answers autosave, so an unfinished response is a draft to return to
        # rather than something to start over — hand the requester theirs back.
        if clicker is not None and not target.get("allow_multiple_drafts"):
            # Serialised on the clicker's own Actor row and held until the create
            # commits: otherwise a double click has both requests find no draft and
            # make one each, and `respondents` being an M2M means no unique constraint
            # can catch it afterwards.
            Actor.objects.select_for_update().filter(pk=clicker.pk).first()
            draft = (
                QuickFormResponse.objects.filter(
                    quick_form_id=quick_form_id,
                    folder=folder,
                    status=QuickFormResponse.Status.DRAFT,
                    respondents=clicker,
                )
                .order_by("-created_at")
                .first()
            )
            if draft is not None:
                return Response(
                    {
                        "redirect": f"/quick-form-responses/{draft.id}",
                        "resumed": True,
                        "ref_id": draft.ref_id,
                    }
                )

        name = item.get("title") or ""
        if target.get("user_names") and request.data.get("name"):
            name = request.data.get("name")
        data = {
            "name": name.strip() or "Quick form",
            "quick_form": quick_form_id,
            "folder": str(folder.id),
        }
        serializer = QuickFormResponseWriteSerializer(
            data=data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        reviewers = Actor.objects.filter(
            id__in=target.get("reviewers") or [], entity__isnull=True
        )

        response_object = serializer.save()
        if clicker is not None:
            # How the requester finds their own request again (`?mine=true`).
            response_object.respondents.set([clicker])
        if reviewers:
            # Overrides the serializer default, which is the creator — on a
            # self-service tile that is the requester reviewing themselves.
            response_object.reviewers.set(reviewers)

        return Response(
            {
                "redirect": f"/quick-form-responses/{response_object.id}",
                "resumed": False,
                "ref_id": response_object.ref_id,
            }
        )

    @action(detail=True, methods=["post"])
    def duplicate(self, request, pk=None):
        portal = self.get_object()
        data = {
            "name": f"{portal.name} (copy)",
            "folder": str(portal.folder_id),
            "content": portal.content,
            "branding": portal.branding,
            "source_ref": portal.source_ref,
            "access_terms": portal.access_terms,
            "access_link_days": portal.access_link_days,
            "is_public": portal.is_public,
        }
        # The clone starts as a draft, so the source's tiles count as kept, not added:
        # publishing it checks them all.
        serializer = PortalWriteSerializer(
            data=data, context={"request": request, "source_content": portal.content}
        )
        serializer.is_valid(raise_exception=True)
        clone = serializer.save()
        return Response(
            PortalReadSerializer(clone).data, status=status.HTTP_201_CREATED
        )


class PublicDocumentViewSet(CustomPortalsViewSet):
    model = PublicDocument
    serializers_module = "portals.serializers"
    filterset_fields = ["folder", "access_mode"]
    permission_overrides = {"sync": "change_publicdocument"}
    search_fields = ["name", "description"]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @action(detail=True, methods=["get"])
    def file(self, request, pk=None):
        """For authors: the public link refuses documents on request."""
        doc = self.get_object()
        # Not through permission_overrides: they are ignored on GET.
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_publicdocument"),
            folder=doc.folder,
        ):
            raise PermissionDenied()
        return _document_response(doc)

    def get_queryset(self):
        return super().get_queryset().select_related("source_document__container")

    def _publish(self, public_document, document_id, version):
        """Copy the version the author reviewed into `public_document`, new or not."""
        if not ff_is_enabled("document_management"):
            raise PermissionDenied("This feature is not enabled.")
        document = readable_document(self.request.user, document_id)
        if document is None:
            raise NotFound("Document not found.")
        if not public_document.name:
            public_document.name = document.display_name
        try:
            published = publish_version(
                public_document, document, version, self.request.user
            )
        except Exception as e:
            logger.warning("Failed to publish a document version", error=e)
            return Response(
                {"detail": "The document could not be converted to a file."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        if not published:
            return Response(
                {
                    "detail": "This version cannot be published. Linked documents have no file to publish, and only the version in force can be used."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            PublicDocumentReadSerializer(
                public_document, context=self.get_serializer_context()
            ).data
        )

    @action(detail=False, methods=["post"], url_path="from-document")
    def from_document(self, request):
        serializer = PublishDocumentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_publicdocument"),
            folder=data["folder"],
        ):
            raise PermissionDenied()
        return self._publish(
            PublicDocument(name=data["name"].strip(), folder=data["folder"]),
            data["document"],
            data["version"],
        )

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Replace the public file with the version now in force."""
        public_document = self.get_object()
        if public_document.source_document_id is None:
            return Response(
                {"detail": "This file has no source document."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        version = serializers.IntegerField().run_validation(request.data.get("version"))
        return self._publish(
            public_document, public_document.source_document_id, version
        )

    @action(detail=False, methods=["get"], url_path="can-email-links")
    def can_email_links(self, request):
        return Response({"can_email_links": can_email_links()})


class DocumentAccessRequestViewSet(CustomPortalsViewSet):
    model = DocumentAccessRequest
    serializers_module = "portals.serializers"
    filterset_fields = ["folder", "portal", "document", "status"]
    search_fields = ["name", "company", "email", "document_name", "portal_name"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "delete", "head", "options"]
    permission_overrides = {
        "approve": "change_documentaccessrequest",
        "reject": "change_documentaccessrequest",
        "revoke": "change_documentaccessrequest",
    }

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)

    def _locked(self, expected):
        """The request, locked, or None when someone else already answered it."""
        access = self.get_object()
        return (
            DocumentAccessRequest.objects.select_for_update()
            .filter(pk=access.pk, status=expected)
            .first()
        )

    def _close(self, request, expected, outcome):
        with transaction.atomic():
            access = self._locked(expected)
            if access is None:
                return _already_answered()
            access.status = outcome
            access.decided_by = request.user
            access.decided_at = timezone.now()
            access.save()
        return Response({"status": access.status})

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        with transaction.atomic():
            access = self._locked(DocumentAccessRequest.Status.PENDING)
            if access is None:
                return _already_answered()
            if not is_served(access.portal, access.document):
                return Response(
                    {
                        "detail": "This document is no longer on a published trust center."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not can_email_links():
                return Response(
                    {"detail": "This instance cannot send emails."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            email_links([(access, grant(access, request.user))])
        return Response({"status": access.status})

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._close(
            request,
            DocumentAccessRequest.Status.PENDING,
            DocumentAccessRequest.Status.REJECTED,
        )

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        """Stop every link this visitor holds to the document, not just this one: on
        every portal whose requests the caller answers."""
        approved = DocumentAccessRequest.Status.APPROVED
        revoked = DocumentAccessRequest.Status.REVOKED
        with transaction.atomic():
            response = self._close(request, approved, revoked)
            if response.status_code == status.HTTP_200_OK:
                access = self.get_object()
                links = DocumentAccessRequest.objects.filter(
                    document=access.document, email=access.email, status=approved
                )
                perm = Permission.objects.get(codename="change_documentaccessrequest")
                folders = [
                    folder
                    for folder in Folder.objects.filter(id__in=links.values("folder"))
                    if RoleAssignment.is_access_allowed(request.user, perm, folder)
                ]
                links.filter(folder__in=folders).update(
                    status=revoked,
                    decided_by=request.user,
                    decided_at=access.decided_at,
                    updated_at=access.updated_at,
                )
        return response


def _already_answered():
    return Response(
        {"detail": "This request has already been answered."},
        status=status.HTTP_400_BAD_REQUEST,
    )


def _apply_snapshot_sync(snapshot):
    """Pull the source audit into the snapshot's captured fields and stamp synced_at."""
    if snapshot.source_audit is None:
        return False
    payload = compute_snapshot(snapshot.source_audit, snapshot.implementation_groups)
    snapshot.framework_name = payload["framework_name"]
    snapshot.framework_ref_id = payload["framework_ref_id"]
    snapshot.framework_version = payload["framework_version"]
    snapshot.summary = payload["summary"]
    snapshot.content = payload["content"]
    snapshot.control_ids = payload["control_ids"]
    snapshot.synced_at = timezone.now()
    snapshot.save()
    return True


class FrameworkSnapshotViewSet(CustomPortalsViewSet):
    model = FrameworkSnapshot
    serializers_module = "portals.serializers"
    filterset_fields = ["folder", "source_audit"]
    search_fields = ["name", "description", "framework_name", "framework_ref_id"]

    def perform_create(self, serializer):
        # source_audit read permission is enforced in the write serializer's
        # validate_source_audit (covers create + update); just capture here.
        snapshot = serializer.save()
        _apply_snapshot_sync(snapshot)

    @action(detail=False, methods=["post"])
    def preview(self, request):
        """Compute a fresh projection without saving — feeds the pre-sync diff view."""
        from core.models import ComplianceAssessment

        audit = ComplianceAssessment.objects.filter(
            pk=request.data.get("source_audit")
        ).first()
        if audit is None:
            return Response(
                {"detail": "Audit not found."}, status=status.HTTP_404_NOT_FOUND
            )
        if not can_snapshot_audit(request.user, audit):
            return Response(status=status.HTTP_403_FORBIDDEN)
        return Response(
            compute_snapshot(audit, request.data.get("implementation_groups") or [])
        )

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Manual re-pull: recompute from the (possibly changed) source audit."""
        snapshot = self.get_object()
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="change_frameworksnapshot"),
            folder=snapshot.folder,
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        if snapshot.source_audit and not can_snapshot_audit(
            request.user, snapshot.source_audit
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        if not _apply_snapshot_sync(snapshot):
            return Response(
                {"detail": "Snapshot has no source audit to sync from."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(FrameworkSnapshotReadSerializer(snapshot).data)


# --- Trust center: unauthenticated, token-gated public surface ---------------
# These views are AllowAny on purpose and never touch internal models other than
# the explicitly-published Portal / PublicDocument rows.

# The tile kinds served to visitors, each with the target fields they may see. The editor
# keeps the fields of a tile's former kind, so nothing else may reach the page.
PUBLIC_TILE_FIELDS = {
    "certificationDocument": ("dest", "valid_from", "valid_until", "image_url"),
    "metric": ("value",),
    "external": ("url",),
    "framework": (),
    **TEXT_BLOCKS,
}


def _published_public_portal_contents():
    return Portal.objects.filter(
        is_public=True, enabled=True, status=Portal.Status.PUBLISHED
    ).values_list("content", flat=True)


def _is_publicly_reachable(*, snapshot_id=None, document_token=None):
    """A token-served resource is public only while a published public portal still
    references it — so unpublishing the portal (or removing the tile) revokes access,
    even if the token itself leaked."""
    for content in _published_public_portal_contents():
        snapshots, tokens = _tile_refs(content)
        if document_token in tokens or (snapshot_id and str(snapshot_id) in snapshots):
            return True
    return False


def _safe_download_name(name, fallback="download"):
    """Strip characters that could break out of the Content-Disposition header."""
    cleaned = re.sub(r'[\r\n";\\]', "", name or "").strip()
    return cleaned or fallback


def _document_response(doc):
    """The document's file as a download, or a 404 when storage no longer has it."""
    try:
        handle = doc.file.open("rb") if doc.file else None
    except FileNotFoundError, OSError:
        handle = None
    if handle is None:
        return Response(status=status.HTTP_404_NOT_FOUND)
    return FileResponse(
        handle,
        content_type=doc.mime_type or "application/octet-stream",
        as_attachment=True,
        filename=_safe_download_name(
            doc.filename or doc.file.name.rsplit("/", 1)[-1] or doc.name
        ),
    )


def _portal_snapshot_map(portal):
    """Load every FrameworkSnapshot referenced by the portal's framework tiles, keyed by id."""
    ids = set()
    for section in (portal.content or {}).get("sections", []):
        for item in section.get("items") or []:
            if item.get("kind") == "framework":
                sid = (item.get("target") or {}).get("snapshot")
                if sid:
                    ids.add(sid)
    return {str(s.id): s for s in FrameworkSnapshot.objects.filter(id__in=ids)}


# What each display mode leaves out, in the summary, the requirements and the export.
_HIDDEN_BY_MODE = {
    FrameworkSnapshot.DisplayMode.SCORE: {
        "result",
        *RequirementAssessment.Result.values,
    },
    FrameworkSnapshot.DisplayMode.RESULT: {"score", "max_score"},
}


def _public_summary(snap):
    hidden = _HIDDEN_BY_MODE.get(snap.display_mode, ())
    return {k: v for k, v in (snap.summary or {}).items() if k not in hidden}


def _public_content(snap):
    hidden = _HIDDEN_BY_MODE.get(snap.display_mode, ())

    def project(nodes):
        return [
            {k: v for k, v in node.items() if k not in hidden}
            | {"children": project(node.get("children"))}
            for node in nodes or []
        ]

    return project(snap.content)


def _public_tile(item):
    target = item.get("target") or {}
    fields = PUBLIC_TILE_FIELDS[item["kind"]]
    if item["kind"] == "certificationDocument":
        fields += ("token" if target.get("dest") == "document" else "url",)
    return {
        "kind": item["kind"],
        "title": item.get("title", ""),
        "description": item.get("description", ""),
        "icon": item.get("icon", ""),
        "target": {f: target[f] for f in fields if target.get(f) not in (None, "")},
    }


def _enrich_framework_tile(item, snapshots):
    """Attach the captured snapshot summary to a framework tile, or None to drop the tile
    when its snapshot is missing."""
    snap = snapshots.get((item.get("target") or {}).get("snapshot"))
    if snap is None:
        return None
    return {
        **_public_tile(item),
        "snapshot": {
            "name": snap.name,
            "framework_name": snap.framework_name,
            "summary": _public_summary(snap),
            "display_mode": snap.display_mode,
            "token": snap.public_token if snap.show_requirements else None,
        },
    }


def _portal_document_map(portal):
    """Load every PublicDocument referenced by the portal's file tiles, keyed by token."""
    _, tokens = _tile_refs(portal.content)
    return {d.token: d for d in PublicDocument.objects.filter(token__in=tokens)}


def _enrich_document_tile(item, documents):
    """Tell visitors what they are about to download."""
    item = _public_tile(item)
    doc = documents.get(item["target"].get("token"))
    if doc is None:
        return item
    _, _, extension = doc.filename.rpartition(".")
    document = {
        "size": doc.size,
        "extension": extension if "." in doc.filename else "",
    }
    if doc.source_version is not None:
        document["version"] = doc.source_version
        if doc.source_published_at:
            # The date of the version itself, not of its release on the trust center.
            document["version_date"] = timezone.localdate(
                doc.source_published_at
            ).isoformat()
    target = item["target"]
    if doc.access_mode != PublicDocument.AccessMode.PUBLIC:
        # The permanent token stays here; the digest only serves to ask for access.
        document |= {"access": doc.access_mode, "request_id": digest(doc.token)}
        target = {k: v for k, v in target.items() if k != "token"}
    return {**item, "target": target, "document": document}


def _enrich_metric_tile(item, computed):
    """Fill a computed metric tile's value from the portal-scoped counts."""
    source = (item.get("target") or {}).get("source")
    item = _public_tile(item)
    if source in computed:
        item["target"]["value"] = computed[source]
    return item


def _serialize_public_portal(portal):
    """Project a portal down to what's safe to expose anonymously: name, branding, and
    only the public-safe tile kinds. Framework tiles are enriched with their captured
    snapshot summary; computed metric tiles (frameworks_count / controls_count) are filled
    from the portal's own snapshots (scope = this portal)."""
    snapshots = _portal_snapshot_map(portal)
    documents = _portal_document_map(portal)
    control_union = set()
    for snap in snapshots.values():
        control_union.update(snap.control_ids or [])
    computed = {
        "frameworks_count": len(snapshots),
        "controls_count": len(control_union),
    }

    sections = []
    for section in (portal.content or {}).get("sections", []):
        items = []
        for item in section.get("items") or []:
            kind = item.get("kind")
            if kind not in PUBLIC_TILE_FIELDS:
                continue
            if kind == "framework":
                item = _enrich_framework_tile(item, snapshots)
                if item is None:
                    continue
            elif kind == "metric":
                item = _enrich_metric_tile(item, computed)
            elif kind == "certificationDocument":
                item = _enrich_document_tile(item, documents)
            else:
                item = _public_tile(item)
            items.append(item)
        sections.append(
            {
                "title": section.get("title", ""),
                "description": section.get("description", ""),
                "layout": section.get("layout") or "",
                "items": items,
            }
        )
    return {
        "name": portal.name,
        "branding": portal.branding,
        "sections": sections,
        "access": {
            "available": can_email_links(),
            "terms": portal.access_terms,
            "terms_version": digest(portal.access_terms),
        }
        if any(
            d.access_mode != PublicDocument.AccessMode.PUBLIC
            for d in documents.values()
        )
        else None,
    }


class PublicPortalView(PublicPortalAPIView):
    def get(self, request, token):
        portal = Portal.objects.filter(
            is_public=True,
            enabled=True,
            status=Portal.Status.PUBLISHED,
            public_token=token,
        ).first()
        if portal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(_serialize_public_portal(portal))


class PublicPrimaryPortalView(PublicPortalAPIView):
    """Vanity `/trust` surface: the single portal flagged is_primary."""

    def get(self, request):
        portal = Portal.objects.filter(
            is_public=True,
            is_primary=True,
            enabled=True,
            status=Portal.Status.PUBLISHED,
        ).first()
        if portal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(_serialize_public_portal(portal))


class PublicDocumentServeView(PublicPortalAPIView):
    def get(self, request, token):
        doc = PublicDocument.objects.filter(
            token=token, access_mode=PublicDocument.AccessMode.PUBLIC
        ).first()
        if doc is None or not _is_publicly_reachable(document_token=token):
            return Response(status=status.HTTP_404_NOT_FOUND)
        return _document_response(doc)


class AccessRequestThrottle(EvidenceUploadThrottle):
    scope = "document_access_request"

    def get_rate(self):
        return getattr(settings, "DOCUMENT_ACCESS_THROTTLE_RATE", "20/hour")


class PublicAccessRequestView(PublicPortalAPIView):
    """Ask for gated documents. The answer never depends on the address given."""

    throttle_classes = [AccessRequestThrottle]

    def post(self, request, token=None):
        lookup = {"public_token": token} if token else {"is_primary": True}
        portal = Portal.objects.filter(
            is_public=True, enabled=True, status=Portal.Status.PUBLISHED, **lookup
        ).first()
        if portal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if not can_email_links():
            return Response(
                {"code": "unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        serializer = AccessSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        visitor = serializer.validated_data
        wanted = set(visitor.pop("documents"))
        documents = [
            d
            for d in _portal_document_map(portal).values()
            if d.access_mode != PublicDocument.AccessMode.PUBLIC
            and digest(d.token) in wanted
        ]
        if not documents:
            return Response({"code": "no_document"}, status=status.HTTP_400_BAD_REQUEST)
        refusal = submit(
            portal,
            documents,
            language=email_language(visitor.pop("language")),
            terms_version=visitor.pop("terms_version"),
            visitor=visitor,
        )
        if refusal:
            return Response(
                {"code": refusal},
                status=status.HTTP_409_CONFLICT
                if refusal == "terms_changed"
                else status.HTTP_429_TOO_MANY_REQUESTS,
            )
        return Response(status=status.HTTP_202_ACCEPTED)


def _live_access(token):
    """The request behind a personal link, while the link works."""
    access = (
        DocumentAccessRequest.objects.select_related("portal", "document")
        .filter(
            token_hash=digest(token),
            status=DocumentAccessRequest.Status.APPROVED,
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    return access if access and is_served(access.portal, access.document) else None


class PublicAccessView(PublicPortalAPIView):
    """What a personal link opens. Reading it does not count as a download: mail
    scanners open links too."""

    def get(self, request, token):
        access = _live_access(token)
        if access is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "portal": {
                    "name": access.portal.name,
                    "branding": access.portal.branding,
                },
                "name": access.document_name,
                "size": access.document.size,
                "filename": access.document.filename,
                "expires_at": access.expires_at,
                "terms": access.accepted_terms,
            }
        )


class PublicAccessFileView(PublicPortalAPIView):
    def get(self, request, token):
        access = _live_access(token)
        if access is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        response = _document_response(access.document)
        if response.status_code == status.HTTP_200_OK:
            DocumentAccessRequest.objects.filter(pk=access.pk).update(
                download_count=F("download_count") + 1,
                last_downloaded_at=timezone.now(),
            )
        return response


def _public_requirements(token):
    """The snapshot behind a drill-down link, if its author opened the requirements."""
    snap = FrameworkSnapshot.objects.filter(
        public_token=token, show_requirements=True
    ).first()
    return snap if snap and _is_publicly_reachable(snapshot_id=snap.id) else None


class PublicFrameworkSnapshotView(PublicPortalAPIView):
    """Drill-down for a framework tile: the captured per-requirement rows + summary.
    Serves only the frozen snapshot, never live audit data; control_ids stay private."""

    def get(self, request, token):
        snap = _public_requirements(token)
        if snap is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "name": snap.name,
                "framework_name": snap.framework_name,
                "framework_ref_id": snap.framework_ref_id,
                "framework_version": snap.framework_version,
                "synced_at": snap.synced_at,
                "display_mode": snap.display_mode,
                "summary": _public_summary(snap),
                "content": _public_content(snap),
            }
        )


_EXPORT_HEADERS = ["ref_id", "name", "result", "score"]


def _escape_cell(value):
    """Formula-injection escaping for string cells only, so numeric scores stay numeric."""
    return escape_excel_formula(value) if isinstance(value, str) else value


def _flatten_snapshot(content, depth=0):
    """DFS the requirement tree into flat export rows, indenting names by depth so the
    hierarchy survives a spreadsheet. Tolerates the legacy flat shape (no children)."""
    rows = []
    for node in content or []:
        rows.append(
            {
                "ref_id": node.get("ref_id", ""),
                "name": ("    " * depth) + (node.get("name") or ""),
                "result": node.get("result") or "",
                "score": node.get("score") if node.get("score") is not None else "",
            }
        )
        rows.extend(_flatten_snapshot(node.get("children"), depth + 1))
    return rows


def _snapshot_export_xlsx(rows, headers, slug):
    from io import BytesIO

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append([h.replace("_", " ").title() for h in headers])
    for r in rows:
        ws.append([_escape_cell(r.get(h, "")) for h in headers])
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{slug}.xlsx"'
    return resp


def _snapshot_export_csv(rows, headers, slug):
    import csv
    from io import StringIO

    buf = StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({h: _escape_cell(r.get(h, "")) for h in headers})
    resp = HttpResponse(buf.getvalue(), content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{slug}.csv"'
    return resp


class PublicFrameworkSnapshotExportView(PublicPortalAPIView):
    def perform_content_negotiation(self, request, force=False):
        return super().perform_content_negotiation(request, force=True)

    def get(self, request, token):
        snap = _public_requirements(token)
        if snap is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        rows = _flatten_snapshot(snap.content)
        hidden = _HIDDEN_BY_MODE.get(snap.display_mode, ())
        headers = [h for h in _EXPORT_HEADERS if h not in hidden]
        slug = _safe_download_name(
            (snap.framework_ref_id or snap.name or "framework").replace(" ", "_"),
            fallback="framework",
        )
        if request.query_params.get("format") == "xlsx":
            return _snapshot_export_xlsx(rows, headers, slug)
        return _snapshot_export_csv(rows, headers, slug)
