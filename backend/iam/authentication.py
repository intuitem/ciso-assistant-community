"""Service account authentication."""

from collections.abc import Callable
from datetime import date
from functools import wraps
from typing import Any

import jwt
import requests
from allauth.idp.oidc.contrib.rest_framework.authentication import (
    TokenAuthentication as OIDCTokenAuthentication,
)
from allauth.socialaccount.providers.oauth2.client import OAuth2Error
from django.conf import settings
from django.utils import translation
from django.utils.translation.trans_real import parse_accept_lang_header
from knox.auth import TokenAuthentication
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.request import Request

from core.net_safety import BlockedRequestError, DnsLookupError
from iam.models import ServiceAccount, User
from iam.oidc_federation import (
    resolve_social_app_provider_config,
    verify_and_decode_cached,
)

MAX_AUDIENCE_CANDIDATES = 10


def is_self_registered(client) -> bool:
    data = getattr(client, "data", None) or {}
    return bool(data.get("dcr") or data.get("cimd"))


AuthResult = tuple[User, Any] | None
Authenticate = Callable[[BaseAuthentication, Request], AuthResult]


def header_names_a_supported_language(value: str) -> bool:
    """Whether the Accept-Language header names a supported language, read as
    Django reads it: parsed, and stopped at the first '*' (Django selects the
    default there, so entries the wildcard masks must not count)."""
    for code, _priority in parse_accept_lang_header(value):
        if code == "*":
            break
        try:
            translation.get_supported_language_variant(code)
        except LookupError:
            continue
        return True
    return False


def cookie_names_a_supported_language(value: str) -> bool:
    """Whether the language cookie's whole value is a supported language. The
    cookie is a plain code, not an Accept-Language value, so 'fr;q=0.5' is
    rejected the way Django rejects it."""
    try:
        translation.get_supported_language_variant(value)
    except LookupError:
        return False
    return True


def activate_preferred_language(request: Request, user: User) -> None:
    """Activate the user's preferred language when the request names no supported one.

    LocaleMiddleware runs before token authentication, so a client sending no
    usable Accept-Language (MCP, scripts) would otherwise get LANGUAGE_CODE,
    whatever the user chose.
    """
    header = request.META.get("HTTP_ACCEPT_LANGUAGE", "")
    cookie = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME, "")
    if not header_names_a_supported_language(
        header
    ) and not cookie_names_a_supported_language(cookie):
        translation.activate(user.language_code())


def in_preferred_language(authenticate: Authenticate) -> Authenticate:
    """Wrap an authenticate() so a successful one applies activate_preferred_language."""

    @wraps(authenticate)
    def wrapper(self: BaseAuthentication, request: Request) -> AuthResult:
        result = authenticate(self, request)
        if result is not None:
            activate_preferred_language(request, result[0])
        return result

    return wrapper


# What a user who must still set up MFA may call: the setup page, sign-out, and the
# public endpoints the frontend calls with the user's token.
MFA_SETUP_ENDPOINTS = {
    "/api/iam/current-user/": ("GET",),
    "/api/iam/session-token/": ("POST",),
    "/api/iam/revoke-sessions/": ("POST",),
    "/api/iam/logout/": ("POST",),
    "/api/iam/sso/logout-url/": ("GET", "POST"),
    "/api/user-preferences/": ("GET", "PATCH"),
    "/api/settings/general/object/": ("GET",),
    "/api/settings/general/default-language/": ("GET",),
    "/api/settings/feature-flags/effective/": ("GET",),
    "/api/settings/sso/info/": ("GET",),
    "/api/client-settings/info/": ("GET",),
    "/api/client-settings/logo/": ("GET",),
    "/api/client-settings/favicon/": ("GET",),
    "/api/csrf/": ("GET",),
}


class KnoxTokenAuthentication(TokenAuthentication):
    @in_preferred_language
    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, auth_token = result
        if (
            request.method not in MFA_SETUP_ENDPOINTS.get(request.path_info, ())
            and user.must_set_up_mfa()
            # Scripts cannot answer a second factor: their tokens keep working.
            and not auth_token.personalaccesstoken_set.exists()
        ):
            # 403, as the frontend signs out on a 401.
            raise exceptions.PermissionDenied("mfaSetupRequired")
        return result

    def authenticate_credentials(self, token):
        user, auth_token = super().authenticate_credentials(token)
        if auth_token.scim_token.exists():
            raise exceptions.AuthenticationFailed("Invalid token.")
        if (
            not user.can_use_pat or user.is_third_party
        ) and auth_token.personalaccesstoken_set.exists():
            raise exceptions.AuthenticationFailed("Invalid token.")
        return user, auth_token


class OIDCServiceAccountAuthentication(OIDCTokenAuthentication):
    @in_preferred_language
    def authenticate(self, request):
        from core.context import mcp_access_var
        from iam.mcp_access import is_mcp_token

        # MCPTokenMiddleware checked the MCP token of this request
        access = mcp_access_var.get()
        if access is not None:
            return (access.user, access.token)
        result = super().authenticate(request)
        if result is None:
            # No/invalid bearer token: fall through to the next authenticator.
            return None
        user, token = result
        client = getattr(token, "client", None)
        if is_mcp_token(token):
            raise exceptions.AuthenticationFailed(
                "This AI app connection is not allowed."
            )
        if user is not None and getattr(user, "is_authenticated", False):
            # Nobody vetted a self-registered client: it gets nothing but MCP.
            if client is not None and is_self_registered(client):
                raise exceptions.AuthenticationFailed(
                    "This client can only access the MCP endpoint."
                )
            if client is not None:
                from iam.models import ConnectedAppUse

                ConnectedAppUse.record(user.pk, client.pk)
            return (user, token)
        service_account = (
            getattr(client, "service_account", None) if client is not None else None
        )
        if service_account is None:
            raise exceptions.AuthenticationFailed(
                "Token is not bound to a service account."
            )
        if not service_account.is_active or not service_account.user.is_active:
            raise exceptions.AuthenticationFailed("Service account is inactive.")
        return (service_account.user, token)


class FederatedServiceAccountAuthentication(BaseAuthentication):
    keyword = "bearer"

    @in_preferred_language
    def authenticate(self, request):
        auth = get_authorization_header(request).split()
        if not auth or auth[0].lower() != self.keyword.encode():
            return None
        if len(auth) != 2:
            return None
        try:
            token = auth[1].decode()
        except UnicodeError as error:
            raise exceptions.AuthenticationFailed("Invalid token.") from error

        try:
            unverified = jwt.decode(token, options={"verify_signature": False})
        except jwt.PyJWTError:
            return None
        aud = unverified.get("aud")
        aud_candidates = aud if isinstance(aud, list) else [aud] if aud else []
        # Unverified and caller-supplied: keep it small before it reaches the DB.
        aud_candidates = [a for a in aud_candidates if isinstance(a, str)][
            :MAX_AUDIENCE_CANDIDATES
        ]
        if not aud_candidates:
            return None
        unverified_subject = unverified.get("sub")
        if not unverified_subject:
            return None

        # client_id uniqueness across SocialApps is application-enforced, not
        # a DB constraint, so don't assume a single match: verify against each
        # candidate's own provider and keep the first that checks out.
        candidates = list(
            ServiceAccount.objects.filter(
                identity_source=ServiceAccount.IdentitySource.FEDERATED,
                social_app__client_id__in=aud_candidates,
                federated_subject=unverified_subject,
            )
            .select_related("social_app", "user")
            .order_by("created_at")
        )
        # Unknown (client_id, subject) pairs get the same failure as a bad
        # token on a registered one, so an unauthenticated caller can't probe
        # which pairs exist.
        if not candidates:
            raise exceptions.AuthenticationFailed("Invalid token.")

        service_account = None
        claims = None
        last_error = None
        for candidate in candidates:
            try:
                provider_config = resolve_social_app_provider_config(
                    candidate.social_app
                )
                claims = verify_and_decode_cached(
                    credential=token,
                    keys_url=provider_config["jwks_uri"],
                    issuer=provider_config["issuer"],
                    audience=[candidate.social_app.client_id],
                )
                service_account = candidate
                break
            except (
                OAuth2Error,
                KeyError,
                requests.RequestException,
                BlockedRequestError,
                DnsLookupError,
            ) as error:
                last_error = error
        if service_account is None:
            raise exceptions.AuthenticationFailed("Invalid token.") from last_error

        if claims.get("sub") != service_account.federated_subject:
            raise exceptions.AuthenticationFailed(
                "Token subject does not match the registered service account."
            )
        if not service_account.is_active or not service_account.user.is_active:
            raise exceptions.AuthenticationFailed("Service account is inactive.")
        # The daily deactivation cron leaves a window between expiry_date
        # passing and is_active flipping; unlike the local path there is no
        # token-revocation backstop here, so enforce expiry directly.
        if (
            service_account.expiry_date is not None
            and service_account.expiry_date < date.today()
        ):
            raise exceptions.AuthenticationFailed("Service account has expired.")

        return (service_account.user, token)

    def authenticate_header(self, request):
        return "Bearer"
