"""The MSS link of one asset: which service it follows, and syncing it as a
proposal to review (see `integrations.mss.sync`)."""

import requests
import structlog
from django.contrib.auth.models import Permission
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Asset
from core.net_safety import DnsLookupError
from iam.models import RoleAssignment
from integrations.models import IntegrationConfiguration

from . import sync
from .client import MSSClient

logger = structlog.get_logger(__name__)

# What applying may create or change in the asset's domain.
APPLY_PERMISSIONS = (
    "add_riskassessment",
    "add_riskscenario",
    "change_riskscenario",
    "add_complianceassessment",
    "change_complianceassessment",
    "change_requirementassessment",
    "add_accreditation",
    "change_accreditation",
)
# Fixed codes for what the MSS API answered; never its text.
HTTP_ERRORS = {
    401: "mssUnauthorized",
    403: "mssForbidden",
    404: "serviceNotFound",
    429: "mssRateLimited",
}


def _allowed(user, folder, *codenames) -> bool:
    return all(
        RoleAssignment.is_access_allowed(
            user=user, perm=Permission.objects.get(codename=codename), folder=folder
        )
        for codename in codenames
    )


def _error(code: str, http_status=status.HTTP_400_BAD_REQUEST) -> Response:
    return Response({"error": code}, status=http_status)


def _remote_error(error: Exception) -> Response:
    logger.warning("mss_request_failed", error=error)
    code = "mssUnavailable"
    if isinstance(error, requests.HTTPError) and error.response is not None:
        code = HTTP_ERRORS.get(error.response.status_code, code)
    elif isinstance(error, LookupError):
        code = "serviceNotFound"
    return _error(code, status.HTTP_502_BAD_GATEWAY)


def _configurations(user):
    return IntegrationConfiguration.objects.filter(
        provider__name="mss",
        is_active=True,
        id__in=RoleAssignment.get_viewable_object_ids(user, IntegrationConfiguration),
    )


def _link_payload(mapping) -> dict | None:
    if mapping is None:
        return None
    data = mapping.remote_data or {}
    return {
        "id": str(mapping.pk),
        "configuration": str(mapping.configuration_id),
        "service_id": mapping.remote_id,
        "service": data.get("service"),
        "indice_cyber": data.get("indice_cyber"),
        "measures_summary": data.get("measures_summary"),
        "skipped_measures": data.get("skipped_measures"),
        # When something was last applied; previews also save the mapping.
        "last_synced_at": mapping.sync_events.order_by("-created_at")
        .values_list("created_at", flat=True)
        .first(),
    }


class AssetMSSView(APIView):
    """GET where the asset stands; POST {configuration, service_id} links it;
    DELETE unlinks it (what was synced stays)."""

    def _asset(self, request, pk):
        if not RoleAssignment.is_object_readable(request.user, Asset, pk):
            return None
        return Asset.objects.filter(pk=pk).first()

    def get(self, request, pk):
        asset = self._asset(request, pk)
        if asset is None:
            return _error("notFound", status.HTTP_404_NOT_FOUND)
        configurations = _configurations(request.user)
        return Response(
            {
                "configurations": [
                    {"id": str(c.pk), "str": str(c)} for c in configurations
                ],
                "link": _link_payload(sync.mapping_for(asset)),
            }
        )

    def post(self, request, pk):
        asset = self._asset(request, pk)
        if asset is None:
            return _error("notFound", status.HTTP_404_NOT_FOUND)
        if not _allowed(request.user, asset.folder, "change_asset"):
            return _error("permissionDenied", status.HTTP_403_FORBIDDEN)
        configuration = (
            _configurations(request.user)
            .filter(pk=request.data.get("configuration"))
            .first()
        )
        service_id = str(request.data.get("service_id") or "")
        if configuration is None or not service_id:
            return _error("invalidLink")
        try:
            services = MSSClient(configuration).list_remote_objects({"id": service_id})
        except (requests.RequestException, ValueError, DnsLookupError) as error:
            return _remote_error(error)
        if not services:
            return _error("serviceNotFound")
        mapping = sync.link(configuration, service_id, asset)
        mapping.remote_data = {
            **(mapping.remote_data or {}),
            "service": services[0]["fields"],
        }
        mapping.save(update_fields=["remote_data"])
        return Response(
            {"link": _link_payload(mapping)}, status=status.HTTP_201_CREATED
        )

    def delete(self, request, pk):
        asset = self._asset(request, pk)
        if asset is None:
            return _error("notFound", status.HTTP_404_NOT_FOUND)
        if not _allowed(request.user, asset.folder, "change_asset"):
            return _error("permissionDenied", status.HTTP_403_FORBIDDEN)
        mapping = sync.mapping_for(asset)
        if mapping is not None:
            mapping.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AssetMSSPreviewView(APIView):
    """GET: fetch the service and list what syncing would change."""

    def get(self, request, pk):
        if not RoleAssignment.is_object_readable(request.user, Asset, pk):
            return _error("notFound", status.HTTP_404_NOT_FOUND)
        asset = Asset.objects.get(pk=pk)
        mapping = sync.mapping_for(asset)
        if (
            mapping is None
            or not _configurations(request.user)
            .filter(pk=mapping.configuration_id)
            .exists()
        ):
            return _error("notLinked", status.HTTP_404_NOT_FOUND)
        try:
            return Response(
                sync.preview(mapping, asset, MSSClient(mapping.configuration))
            )
        except (
            requests.RequestException,
            ValueError,
            LookupError,
            DnsLookupError,
        ) as error:
            return _remote_error(error)


class AssetMSSApplyView(APIView):
    """POST {keys: [...]}: write the previewed rows kept by the reviewer."""

    def post(self, request, pk):
        if not RoleAssignment.is_object_readable(request.user, Asset, pk):
            return _error("notFound", status.HTTP_404_NOT_FOUND)
        asset = Asset.objects.get(pk=pk)
        if not _allowed(request.user, asset.folder, *APPLY_PERMISSIONS):
            return _error("permissionDenied", status.HTTP_403_FORBIDDEN)
        mapping = sync.mapping_for(asset)
        if mapping is None:
            return _error("notLinked", status.HTTP_404_NOT_FOUND)
        keys = request.data.get("keys")
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            return _error("invalidKeys")
        try:
            return Response(sync.apply(mapping, asset, keys))
        except LookupError:
            return _error("nothingToApply")
