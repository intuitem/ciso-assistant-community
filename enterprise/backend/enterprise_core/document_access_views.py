"""Documents on request: what visitors call, and what the people answering them call."""

from django.conf import settings
from django.contrib.auth.models import Permission
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed
from rest_framework.response import Response

from core.email_utils import _language_code as email_language
from core.views import EvidenceUploadThrottle
from iam.models import Folder, RoleAssignment
from portals.access import digest
from portals.models import DocumentAccessRequest, Portal, PublicDocument
from portals.views import (
    CustomPortalsViewSet,
    PublicPortalAPIView,
    _document_response,
    _portal_document_map,
)

from .document_access import can_email_links, email_links, grant, is_served, submit
from .serializers import AccessSubmissionSerializer


class DocumentAccessRequestViewSet(CustomPortalsViewSet):
    model = DocumentAccessRequest
    serializers_module = "enterprise_core.serializers"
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

    @action(detail=False, methods=["get"])
    def availability(self, request):
        return Response({"can_email_links": can_email_links()})

    def _locked(self, expected):
        """The request, locked, or None when someone else already answered it."""
        access = self.get_object()
        return (
            DocumentAccessRequest.objects.select_for_update()
            .filter(pk=access.pk, status=expected, folder=access.folder_id)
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
            # `submit` takes the same lock: no new link while this one is revoked.
            PublicDocument.objects.select_for_update().filter(
                pk=self.get_object().document_id
            ).first()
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
