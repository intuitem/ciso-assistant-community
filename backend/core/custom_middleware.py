from uuid import uuid4
from typing import Optional
import ipaddress

from auditlog import middleware
from auditlog.cid import correlation_id, get_cid, set_cid
from auditlog.context import set_extra_data
from django.utils.functional import SimpleLazyObject
from django.http import HttpRequest
import structlog

logger = structlog.get_logger(__name__)


def parse_ip(
    ip_address: str,
) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """
    Parse an IP address (which may come from the `X-Forwarded-For` HTTP header).

    Accepts:
    - `1.2.3.4`, `1.2.3.4:5678`, `2001:db8::1`, `[2001:db8::1]` and `[2001:db8::1]:443`.
    - IPv4-mapped IPv6 addresses (`::ffff:1.2.3.4`) are converted to IPv4.

    Return `None` if `ip_address` is not a valid IP address.
    """
    ip_address = (ip_address or "").strip()
    if ip_address.startswith("["):
        ip_address = ip_address[1:].split("]", 1)[0]
    elif ip_address.count(":") == 1:
        ip_address = ip_address.split(":", 1)[0]

    try:
        parsed_ip = ipaddress.ip_address(ip_address)
    except ValueError:
        return

    if isinstance(parsed_ip, ipaddress.IPv6Address) and parsed_ip.ipv4_mapped:
        return parsed_ip.ipv4_mapped
    return parsed_ip


def resolve_client_ip(request: Optional[HttpRequest]) -> Optional[str]:
    """Return the real client IP address from which the `request` originates (return `None` if resolution fails)."""
    if request is None:
        return

    x_forwarded_ip_entry = request.headers.get("X-Forwarded-For", "").split(",")[-1]
    x_forwarded_ip = parse_ip(x_forwarded_ip_entry)
    if x_forwarded_ip is None:
        # Malformed entry (nothing on its left can be trusted).
        client_ip = parse_ip(request.META.get("REMOTE_ADDR", ""))
        if client_ip is None:
            # IP address resolution failed.
            return
        else:
            return str(client_ip)

    return str(x_forwarded_ip)


# The OAuth/SSO sign-in runs in a popup; every navigation in it (the consent page
# and the SSO redirect hops to and from the IdP) must drop COOP same-origin, or the
# browser severs window.opener and the client never gets the result.
_SIGN_IN_PATH_PREFIXES = (
    "/api/identity/o/",
    "/api/iam/sso/",
    "/api/accounts/oidc/",
    "/api/accounts/saml/",
)


class OAuthPopupCOOPMiddleware:
    """Relax COOP to unsafe-none on the OAuth/SSO sign-in pages and their redirects:
    Django's default same-origin severs the auth popup's window.opener, so M365
    Copilot can't return its result."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(_SIGN_IN_PATH_PREFIXES) and response.get(
            "Content-Type", ""
        ).startswith("text/html"):
            response["Cross-Origin-Opener-Policy"] = "unsafe-none"
        return response


# Fix the actor resolution with the custom middleware
# Based on https://stackoverflow.com/questions/40740061/auditlog-with-django-and-drf
#
# Folder/actor enrichment of LogEntry is no longer done here via a post_save
# signal: folder is captured inline at log creation through
# AbstractBaseModel.get_additional_data(), and actor/actor_email are native
# LogEntry columns. This fixes delete events (instance still in memory) and
# covers m2m changes.
class AuditlogMiddleware(middleware.AuditlogMiddleware):
    @staticmethod
    def _get_actor(request):
        return SimpleLazyObject(
            lambda: middleware.AuditlogMiddleware._get_actor(request)
        )

    def __call__(self, request):
        # Reimplements the parent __call__ (cannot super(): it calls set_cid then
        # get_response in one go, leaving no seam to mint a cid between them).
        # set_cid honors an x-correlation-id header and resets the ContextVar per
        # request; mint one when absent so all audit entries in a request share a cid.
        set_cid(request)
        if correlation_id.get() is None:
            correlation_id.set(str(uuid4()))

        context_data = self.get_extra_data(request)
        client_ip = resolve_client_ip(request)
        if client_ip is not None:
            context_data["remote_addr"] = client_ip

        with set_extra_data(context_data=context_data):
            response = self.get_response(request)
            if _is_export(request, response):
                try:
                    _log_export(request, response)
                except Exception as e:
                    # A missing trail must not cost the user the file.
                    logger.error("Export audit logging failed", error=e, exc_info=True)
            return response


QUERY_MAX_LENGTH = 2000

# Plain file serving (evidence, documents, images, templates): not an export.
FILE_SERVING_VIEWS = frozenset(
    {
        "attachment",
        "file",
        "serve_image",
        "excel_template",
        "download_attachment",
        "run_attachment",
        "download_file",
        "download_default",
        "import-template",
        "download_saml_cert",
    }
)
# Some exports leave Content-Disposition to the SvelteKit proxy.
EXPORT_CONTENT_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/pdf",
        "application/zip",
        "text/csv",
        "text/markdown",
    }
)


def _view_name(request) -> Optional[str]:
    match = request.resolver_match
    actions = getattr(match.func, "actions", None) or {}
    return actions.get(request.method.lower()) or match.url_name


def _is_export(request, response) -> bool:
    if not 200 <= response.status_code < 300 or request.resolver_match is None:
        return False
    # Cheapest checks first: most responses are JSON and stop here.
    if not (
        response.get("Content-Disposition", "").startswith("attachment")
        or response.get("Content-Type", "").split(";")[0] in EXPORT_CONTENT_TYPES
    ):
        return False
    if _view_name(request) in FILE_SERVING_VIEWS:
        return False
    user = getattr(request, "user", None)
    return user is not None and user.is_authenticated


def _log_export(request, response):
    from auditlog.models import LogEntry
    from django.contrib.contenttypes.models import ContentType

    from iam.models import Folder
    from iam.signals import EXPORT_ACTION

    match = request.resolver_match
    view = getattr(match.func, "cls", None)
    model = getattr(view, "model", None) or getattr(
        getattr(view, "queryset", None), "model", None
    )
    pk = match.kwargs.get("pk")
    # The view already answered 2xx, so the user could see this object.
    target = model.objects.filter(pk=pk).first() if model and pk else None
    if target is not None:
        label = str(target)
        folder = Folder.get_folder(target)
    elif model is not None:
        label = str(model._meta.verbose_name_plural)
        folder = Folder.get_root_folder()
    else:  # not a model view: full backup, analytics, ...
        target = folder = Folder.get_root_folder()
        model, label = Folder, str(target)

    additional_data = {
        "folder_id": str(folder.id) if folder else None,
        "query": request.GET.urlencode()[:QUERY_MAX_LENGTH],
    }
    if archive_sha256 := getattr(response, "archive_sha256", None):
        additional_data["sha256sums_hash"] = archive_sha256

    LogEntry.objects.create(
        action=EXPORT_ACTION,
        content_type=ContentType.objects.get_for_model(model),
        object_pk=str(target.pk) if target is not None else "",
        object_repr=f"{label} ({_view_name(request)})",
        cid=get_cid(),
        actor=request.user,
        actor_email=request.user.email,
        additional_data=additional_data,
    )
