from urllib.parse import urlparse

from allauth.account.adapter import DefaultAccountAdapter
from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.socialaccount.adapter import (
    DefaultSocialAccountAdapter,
    MultipleObjectsReturned,
    warnings,
)
from allauth.socialaccount.models import app_settings
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _

from core.custom_middleware import resolve_client_ip
from iam.login_refusals import record_refused_login

import structlog

logger = structlog.get_logger(__name__)

User = get_user_model()

DEFAULT_ATTRIBUTE_MAPPING_GROUPS = ["groups"]

# allauth puts the IdP's raw token endpoint response in the exception message,
# so cap what we log of it.
SSO_ERROR_MESSAGE_MAX_LENGTH = 500


class AccountAdapter(DefaultAccountAdapter):
    def is_safe_url(self, url):
        allowed_hosts = {urlparse(settings.CISO_ASSISTANT_URL).hostname} | set(
            settings.ALLOWED_HOSTS
        )

        if urlparse(url).port:
            url = url.replace(":" + str(urlparse(url).port), "")

        return url_has_allowed_host_and_scheme(url, allowed_hosts=allowed_hosts)

    def is_open_for_signup(self, request):
        return False

    def get_client_ip(self, request):
        client_ip = resolve_client_ip(request)
        if client_ip is not None:
            return client_ip
        else:
            return super().get_client_ip(request)

    def pre_authenticate(self, request, **credentials):
        try:
            super().pre_authenticate(request, **credentials)
        except ValidationError:  # refused by the failed-login rate limit
            record_refused_login(request, credentials)
            raise

    def reauthenticate(self, user, password):
        from allauth.mfa.utils import is_mfa_enabled

        if is_mfa_enabled(user):
            raise ValidationError(
                _("Confirm with your second factor instead of your password."),
                code="mfa_required",
            )
        return super().reauthenticate(user, password)

    def is_reauthentication_required(self, *, app, **kwargs):
        from allauth.account.internal.flows.reauthentication import (
            get_reauthentication_flows,
        )
        from allauth.core import context

        user = context.request.user
        if user.is_authenticated and not get_reauthentication_flows(user):
            # SSO-only accounts have no way to reauthenticate here (allauth < 65.23 behavior)
            return False
        return super().is_reauthentication_required(app=app, **kwargs)


class MFAAdapter(DefaultMFAAdapter):
    def is_mfa_enabled(self, user, types=None) -> bool:
        from allauth.account.authentication import get_authentication_records
        from allauth.core import context

        # Skip local MFA challenge for SSO logins — the IdP already
        # authenticated the user.
        records = get_authentication_records(context.request, user)
        if any(r.get("method") == "socialaccount" for r in records):
            return False

        return super().is_mfa_enabled(user, types=types)

    def get_public_key_credential_rp_entity(self):
        rp_id = urlparse(settings.CISO_ASSISTANT_URL).hostname
        return {
            "id": rp_id,
            "name": "CISO Assistant",
        }


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    @staticmethod
    def _extract_claim_values(extra, claim_names):
        if not claim_names:
            return []
        sources = [
            extra,
            extra.get("userinfo", {}) or {},
            extra.get("id_token", {}) or {},
        ]
        values = []
        for claim in claim_names:
            for source in sources:
                value = source.get(claim)
                if isinstance(value, str) and value:
                    values.append(value)
                elif isinstance(value, list):
                    values.extend(v for v in value if isinstance(v, str) and v)
        return values

    @staticmethod
    def _require_verified_email(extra, sso_settings):
        """Accept the IdP's email only on the IdP's own word (OIDC).

        `email_verified` (standard) and `xms_edov` (Microsoft Entra ID) are read
        from every claim source. An explicit false anywhere rejects the login.
        An explicit true accepts it, and so does 1, which some IdPs send in
        place of the boolean. No claim at all is accepted only when the
        operator enabled "trust email without verification claim" for this
        provider, which Entra ID tenants need because Entra emits neither claim
        by default. Anything else present is not proof and is rejected rather
        than guessed at.

        Returns True when the IdP vouched for the email, False when the email
        is trusted by the operator's setting.
        """
        from .sso.errors import AuthError

        sources = (extra, extra.get("userinfo") or {}, extra.get("id_token") or {})
        verdicts = [
            str(source[claim]).strip().lower()
            for source in sources
            for claim in ("email_verified", "xms_edov")
            if claim in source
        ]
        if verdicts:
            if all(verdict in ("true", "1") for verdict in verdicts):
                return True
            logger.error(
                "pre_social_login: IdP does not vouch for the email, refusing login",
                verdicts=verdicts,
            )
            raise ValidationError(
                "Email not verified by the identity provider.",
                code=AuthError.EMAIL_NOT_VERIFIED,
            )
        if sso_settings and (sso_settings.settings or {}).get(
            "trust_email_without_verified_claim"
        ):
            logger.debug(
                "pre_social_login: no email verification claim, trusted by setting"
            )
            return False
        logger.error(
            "pre_social_login: IdP sent no email verification claim and "
            "'trust email without verification claim' is off, refusing login"
        )
        raise ValidationError(
            "The identity provider sent no email verification claim.",
            code=AuthError.EMAIL_VERIFICATION_CLAIM_MISSING,
        )

    def on_authentication_error(
        self, request, provider, error=None, exception=None, extra_context=None
    ):
        cause = exception.__cause__ if exception else None
        logger.error(
            "SSO authentication error",
            provider=getattr(provider, "id", provider),
            error=error,
            # allauth passes "state_id" only when it found no stashed state for
            # the callback (lost session cookie, expired or replayed callback).
            state_lookup_failed="state_id" in (extra_context or {}),
            error_type=type(exception).__name__ if exception else None,
            error_message=str(exception)[:SSO_ERROR_MESSAGE_MAX_LENGTH]
            if exception
            else None,
            cause_type=type(cause).__name__ if cause else None,
            cause_message=str(cause)[:SSO_ERROR_MESSAGE_MAX_LENGTH] if cause else None,
        )
        return super().on_authentication_error(
            request,
            provider,
            error=error,
            exception=exception,
            extra_context=extra_context,
        )

    def pre_social_login(self, request, sociallogin):
        extra = sociallogin.account.extra_data
        logger.debug(
            "pre_social_login: extra_data received",
            extra_data=extra,
            provider=sociallogin.account.provider,
        )
        from global_settings.utils import ff_is_enabled
        from .sso.models import SSOSettings

        try:
            sso_settings = SSOSettings.objects.get()
        except SSOSettings.DoesNotExist:
            sso_settings = None

        # SAML assertions are resolved by the SAML ACS view; the verification
        # claim rule is OIDC's. Keyed on this login's provider class, not on the
        # stored configuration or the configurable provider_id.
        idp_vouched_for_email = False
        if sociallogin.provider.id != "saml":
            idp_vouched_for_email = self._require_verified_email(extra, sso_settings)

        # Primary lookup (legacy format)
        email_address = extra.get("email") or extra.get("email_address")
        # allauth 65.8.0+ stores userinfo under "userinfo" key
        if not email_address:
            userinfo = extra.get("userinfo", {})
            email_address = userinfo.get("email") or userinfo.get("email_address")
        # Also check id_token claims (for OIDC providers)
        if not email_address:
            id_token = extra.get("id_token", {})
            email_address = id_token.get("email") or id_token.get("email_address")
        # The IdP's verdict is about its email claim. The fallbacks below read
        # other claims, which that verdict does not cover.
        if not email_address and idp_vouched_for_email:
            from .sso.errors import AuthError

            logger.error(
                "pre_social_login: IdP reports a verified email but sent no "
                "email claim, refusing login",
                provider=sociallogin.account.provider,
            )
            raise ValidationError(
                "The identity provider sent no email claim.",
                code=AuthError.EMAIL_VERIFICATION_CLAIM_MISSING,
            )
        # Fallback: preferred_username / upn, which Entra ID sends in place of
        # the email claim. Only reached when the operator trusts this IdP's
        # email. Nested claims and other '@' strings are never read as the email.
        if not email_address:
            for source in (
                extra,
                extra.get("userinfo") or {},
                extra.get("id_token") or {},
            ):
                candidate = source.get("preferred_username") or source.get("upn")
                if isinstance(candidate, str) and "@" in candidate:
                    email_address = candidate
                    break
        if isinstance(email_address, list):
            # We assume the first email is the primary one
            email_address = email_address[0] if email_address else None
        jit_provisioning_active = (
            bool(sso_settings)
            and sso_settings.jit_provisioning_enabled
            and ff_is_enabled("jit_provisioning")
        )
        if (
            not email_address
            and sociallogin.is_existing
            and sociallogin.provider.id != "saml"
        ):
            # Linked to this IdP subject: the link is the identity. Still sync
            # the groups, so roles the IdP took away do not linger.
            logger.info(
                "pre_social_login: no email claim, using the existing link",
                provider=sociallogin.account.provider,
                user_id=str(sociallogin.user.pk),
            )
            if jit_provisioning_active:
                self._sync_groups(sso_settings, extra, sociallogin.user)
            return
        if not email_address:
            if sociallogin.provider.id == "saml":
                # The SAML view resolved the user from its own attributes before calling this hook.
                return
            logger.error(
                "pre_social_login: no email found in extra_data",
                extra_data_keys=list(extra.keys()),
                userinfo_keys=list(extra.get("userinfo", {}).keys()),
                id_token_keys=list(extra.get("id_token", {}).keys()),
            )
            from .sso.errors import AuthError

            # Raised, not returned: allauth ignores what this hook returns.
            raise ValidationError("Email not provided.", code=AuthError.FAILED_SSO)
        logger.debug(
            "pre_social_login: resolved email from IdP",
            idp_email=email_address,
            idp_email_repr=repr(email_address),
            provider=sociallogin.account.provider,
        )

        try:
            user = User.objects.get(email__iexact=email_address)
            logger.debug(
                "pre_social_login: user matched",
                idp_email=email_address,
                db_email=user.email,
                user_id=str(user.id),
                is_active=user.is_active,
            )
            sociallogin.user = user
            sociallogin.connect(request, user)
            logger.info(
                "pre_social_login: social account connected",
                provider=sociallogin.account.provider,
                user_id=str(user.id),
            )
            if not user.is_active:
                logger.error(
                    "pre_social_login: user account is inactive",
                    provider=sociallogin.account.provider,
                    user_id=str(user.id),
                )
        except User.DoesNotExist:
            if not jit_provisioning_active:
                if sociallogin.provider.id == "saml":
                    # The SAML view refuses unknown users itself, from the
                    # attributes it reads, which need not be this one.
                    return
                logger.error(
                    "pre_social_login: user not found",
                    provider=sociallogin.account.provider,
                )
                logger.debug(
                    "pre_social_login: user not found - check DB for this email",
                    idp_email=email_address,
                    idp_email_repr=repr(email_address),
                    provider=sociallogin.account.provider,
                )
                from .sso.errors import AuthError

                raise ValidationError(
                    "User not found.", code=AuthError.USER_DOES_NOT_EXIST
                )

            user = User.objects.create_user(
                email=email_address,
                password=None,
                first_name=sociallogin.user.first_name,
                last_name=sociallogin.user.last_name,
                user_groups=sso_settings.default_user_groups,
                is_jit_provisioned=True,
            )
            logger.info(
                "pre_social_login: user auto-provisioned via JIT",
                provider=sociallogin.account.provider,
                user_id=str(user.id),
            )
            sociallogin.user = user
            sociallogin.connect(request, user)

        if jit_provisioning_active:
            self._sync_groups(sso_settings, extra, user)
        elif user.is_third_party:
            # no sync without JIT, but a third party never keeps IdP groups
            # (see sync_user_idp_groups)
            user.idp_groups.clear()

    def _sync_groups(self, sso_settings, extra, user):
        from .utils import sync_user_idp_groups

        group_claims = (sso_settings.settings or {}).get("attribute_mapping", {}).get(
            "groups"
        ) or DEFAULT_ATTRIBUTE_MAPPING_GROUPS
        if group_claims:
            sync_user_idp_groups(user, self._extract_claim_values(extra, group_claims))

    def list_apps(self, request, provider=None, client_id=None):
        """SSOSettings's can be setup in the database, or, via
        `settings.SOCIALACCOUNT_PROVIDERS`.  This methods returns a uniform list
        of all known apps matching the specified criteria, and blends both
        (db/settings) sources of data.
        """
        # NOTE: Avoid loading models at top due to registry boot...
        from .sso.models import SSOSettings

        # Map provider to the list of apps.
        provider_to_apps = {}

        # First, populate it with the DB backed apps.
        db_apps = SSOSettings.objects.all()
        if provider:
            db_apps = db_apps.filter(Q(provider=provider) | Q(provider_id=provider))
        if client_id:
            db_apps = db_apps.filter(client_id=client_id)
        for app in db_apps:
            apps = provider_to_apps.setdefault(app.provider, [])
            apps.append(app)

        # Then, extend it with the settings backed apps.
        for p, pcfg in app_settings.PROVIDERS.items():
            app_configs = pcfg.get("APPS")
            if app_configs is None:
                app_config = pcfg.get("APP")
                if app_config is None:
                    continue
                app_configs = [app_config]

            apps = provider_to_apps.setdefault(p, [])
            for config in app_configs:
                app = SSOSettings(provider=p)
                for field in [
                    "name",
                    "provider_id",
                    "client_id",
                    "secret",
                    "key",
                    "settings",
                ]:
                    if field in config:
                        setattr(app, field, config[field])
                if "certificate_key" in config:
                    warnings.warn("'certificate_key' should be moved into app.settings")
                    app.settings["certificate_key"] = config["certificate_key"]
                if client_id and app.client_id != client_id:
                    continue
                if (
                    provider
                    and app.provider_id != provider
                    and app.provider != provider
                ):
                    continue
                apps.append(app)

        # Flatten the list of apps.
        apps = []
        for provider_apps in provider_to_apps.values():
            apps.extend(provider_apps)
        return apps

    def get_app(self, request, provider, client_id=None):
        from .sso.models import SSOSettings

        apps = self.list_apps(request, provider=provider, client_id=client_id)
        if len(apps) > 1:
            visible_apps = [app for app in apps if not app.settings.get("hidden")]
            if len(visible_apps) != 1:
                raise MultipleObjectsReturned
            apps = visible_apps
        elif len(apps) == 0:
            raise SSOSettings.DoesNotExist()
        return apps[0]
