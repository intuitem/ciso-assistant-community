from base64 import urlsafe_b64decode
from datetime import timedelta

import structlog
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialApp
from django.contrib.auth import get_user_model, login, logout
from django.db import transaction
from django.db.models import Q, Exists, OuterRef
from django.db.models.deletion import ProtectedError
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from knox import crypto
from knox.auth import get_token_model, knox_settings
from knox.models import AuthToken
from knox.views import DateTimeField
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, serializers, status, views, viewsets
from rest_framework.response import Response
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_202_ACCEPTED,
    HTTP_401_UNAUTHORIZED,
    HTTP_500_INTERNAL_SERVER_ERROR,
)

from django.conf import settings

from global_settings.models import GlobalSettings
from core import mailer
from core.models import Actor
from core.utils import RoleCodename
from .authentication import KnoxTokenAuthentication
from .models import (
    Folder,
    PersonalAccessToken,
    Role,
    RoleAssignment,
    SCIMToken,
    ServiceAccount,
)
from core.permissions import IsGlobalAdmin, FeatureFlagRequired
from iam.sso.slo import copy_slo_state_from_session_key
from .service_accounts import (
    UNSET as UNSET_FIELD,
    get_selectable_permissions,
    provision_federated_service_account,
    provision_service_account,
    update_service_account,
)
from .oidc_federation import register_social_app, update_social_app
from .serializers import (
    ChangePasswordSerializer,
    PersonalAccessTokenReadSerializer,
    DisableMFASerializer,
    ResetPasswordConfirmSerializer,
    ServiceAccountReadSerializer,
    SetPasswordSerializer,
    SocialAppReadSerializer,
    SocialAppWriteSerializer,
)

logger = structlog.get_logger(__name__)

User = get_user_model()


class LogoutView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    @method_decorator(ensure_csrf_cookie)
    def post(self, request) -> Response:
        try:
            logger.info("logout request", user=request.user)
            try:
                auth_header = request.META.get("HTTP_AUTHORIZATION")
                if auth_header and " " in auth_header:
                    access_token = auth_header.split(" ")[1]
                    digest = crypto.hash_token(access_token)
                    auth_token = AuthToken.objects.get(digest=digest)
                    auth_token.delete()
                else:
                    logger.warning(
                        "No valid authorization header found during logout",
                        user=request.user,
                    )
            except Exception as e:
                logger.error(
                    "Error deleting token during logout",
                    user=request.user,
                    error=str(e),
                )
            logout(request)
            logger.info("logout successful", user=request.user)
        except Exception as e:
            logger.error("logout failed", user=request.user, error=e)
        return Response({"message": "Logged out successfully."}, status=HTTP_200_OK)


class PersonalAccessTokenViewSet(views.APIView):
    def get_queryset(self):
        return PersonalAccessToken.objects.filter(auth_token__user=self.request.user)

    def get_context(self):
        return {"request": self.request, "format": self.format_kwarg, "view": self}

    def get_token_prefix(self):
        return knox_settings.TOKEN_PREFIX

    def get_token_limit_per_user(self):
        return 5

    def get_expiry_datetime_format(self):
        return knox_settings.EXPIRY_DATETIME_FORMAT

    def format_expiry_datetime(self, expiry):
        datetime_format = self.get_expiry_datetime_format()
        return DateTimeField(format=datetime_format).to_representation(expiry)

    def create_token(self, expiry):
        token_prefix = self.get_token_prefix()
        return get_token_model().objects.create(
            user=self.request.user, expiry=expiry, prefix=token_prefix
        )

    def get_post_response_data(self, request, token, name, instance):
        data = {
            "name": name,
            "expiry": self.format_expiry_datetime(instance.expiry),
            "token": token,
        }
        return data

    def get_post_response(self, request, token, name, instance):
        data = self.get_post_response_data(request, token, name, instance)
        return Response(data)

    def post(self, request, format=None):
        # A service account signs in with its client credentials or a federated
        # identity only: a personal access token would outlive a secret rotation.
        if (
            request.user.is_third_party
            or ServiceAccount.objects.filter(user=request.user).exists()
        ):
            return Response(
                {"error": "Forbidden"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Existing tokens skip this check at authentication: they must not
        # renew themselves.
        if request.user.must_set_up_mfa():
            return Response(
                {"error": "mfaSetupRequired"},
                status=status.HTTP_403_FORBIDDEN,
            )

        token_limit_per_user = self.get_token_limit_per_user()
        name = request.data.get("name")
        try:
            expiry_days = int(request.data.get("expiry", 30))
            if expiry_days <= 0:
                raise ValueError
        except TypeError, ValueError:
            return Response(
                {"error": "Expiry must be a positive integer (days)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if token_limit_per_user is not None:
            now = timezone.now()
            token = request.user.auth_token_set.filter(expiry__gt=now).filter(
                personalaccesstoken__isnull=False
            )
            if token.count() >= token_limit_per_user:
                return Response(
                    {"error": "errorMaxPatAmountExceeded"},
                    status=status.HTTP_403_FORBIDDEN,
                )
        with transaction.atomic():
            # the row lock orders this against a disable, whose revocation then sees the new token
            if (
                not User.objects.select_for_update()
                .filter(pk=request.user.pk, can_use_pat=True)
                .exists()
            ):
                return Response(
                    {"error": "errorPatNotAllowed"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            instance, token = self.create_token(timedelta(days=int(expiry_days)))
            pat = PersonalAccessToken.objects.create(auth_token=instance, name=name)
        return self.get_post_response(request, token, pat.name, pat.auth_token)

    def get(self, request, *args, **kwargs):
        """
        Get all personal access tokens for the user.
        """
        queryset = self.get_queryset()
        serializer = PersonalAccessTokenReadSerializer(
            queryset, many=True, context=self.get_context()
        )
        return Response(serializer.data)


class AuthTokenDetailView(views.APIView):
    def delete(self, request, *args, **kwargs):
        if request.user.is_third_party:
            return Response(
                {"error": "Forbidden"},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            token = AuthToken.objects.get(digest=kwargs["pk"])
            if token.user != request.user:
                return Response(
                    {"error": "You do not have permission to delete this token."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            token.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except AuthToken.DoesNotExist:
            logger.info(
                "Attempt to delete non-existent token",
                digest=kwargs["pk"],
                user=request.user.id,
            )
            return Response(
                {"error": "Token not found or already deleted."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            logger.error(
                "Error deleting token",
                error=str(e),
                digest=kwargs["pk"],
                user=request.user.id,
            )
            return Response(
                {"error": "Failed to delete token due to an internal error."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class CurrentUserView(views.APIView):
    # Is this condition really necessary if we have permission_classes = [permissions.IsAuthenticated] ?
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request) -> Response:
        if not request.user.is_authenticated:
            return Response(
                {"error": "You are not logged in. Please ensure you are logged in."},
                status=HTTP_401_UNAUTHORIZED,
            )

        # getting only what we need
        user_groups_data = list(request.user.user_groups.values("name", "builtin"))
        user_groups = [(ug["name"], ug["builtin"]) for ug in user_groups_data]

        accessible_domains_ids = RoleAssignment.get_allowed_folder_ids(
            request.user, ("view", Folder)
        )
        accessible_domains = Folder.objects.filter(
            id__in=accessible_domains_ids,
            content_type=Folder.ContentType.DOMAIN,
        ).values_list("id", flat=True)

        # Most folders share the same codenames (a recursive grant covers a whole
        # subtree), so each distinct set is sent once and folders point to it by
        # index: sending the sets inline cost O(folders x codenames) bytes.
        permission_sets: list[list[str]] = []
        set_indexes: dict[frozenset[str], int] = {}
        domain_permissions: dict[str, int] = {}
        for folder_id, codenames in RoleAssignment.get_permissions_per_folder(
            principal=request.user, is_recursive=True
        ).items():
            key = frozenset(codenames)
            if key not in set_indexes:
                set_indexes[key] = len(permission_sets)
                permission_sets.append(sorted(key))
            domain_permissions[folder_id] = set_indexes[key]

        res_data = {
            "id": request.user.id,
            "actor_id": request.user.actor.id,
            "all_actor_ids": [str(a.id) for a in Actor.get_all_for_user(request.user)],
            "email": request.user.email,
            "first_name": request.user.first_name,
            "last_name": request.user.last_name,
            "is_active": request.user.is_active,
            "date_joined": request.user.date_joined,
            "user_groups": user_groups,
            "roles": request.user.get_roles(),
            "is_third_party": request.user.is_third_party,
            "is_auditee": request.user.is_auditee,
            "is_admin": request.user.is_admin(),
            "is_local": request.user.is_local,
            "is_sso": request.user.is_sso,
            "can_connect_apps": request.user.can_connect_apps,
            "can_use_pat": request.user.can_use_pat,
            "accessible_domains": [str(f) for f in accessible_domains],
            "permission_sets": permission_sets,
            "domain_permissions": domain_permissions,
            "root_folder_id": Folder.get_root_folder().id,
            "preferences": request.user.get_preferences(),
            "has_mfa_enabled": request.user.has_mfa_enabled(),
            "is_superuser": request.user.is_superuser,
        }
        return Response(res_data, status=HTTP_200_OK)


class SessionTokenView(views.APIView):
    """
    API Endpoint for getting the session token from an access token
    This is needed for allauth's authentication flows.
    """

    def post(self, request):
        access_token = request.META.get("HTTP_AUTHORIZATION").split(" ")[1]
        if not access_token:
            return Response(
                {"error": "No access token provided"}, status=HTTP_401_UNAUTHORIZED
            )
        # Get user from token
        auth = KnoxTokenAuthentication()
        user, _ = auth.authenticate_credentials(access_token.encode())
        if not user:
            return Response(
                {"error": "Invalid access token"}, status=HTTP_401_UNAUTHORIZED
            )
        # Log the user in and get the session token
        # This token is used for allauth's authentication flows
        login(request, user)
        # Same-hostname deployments forward the browser cookies here, so this
        # may be the callback session and its short TTL must not be inherited.
        request.session.set_expiry(None)
        copy_slo_state_from_session_key(
            request, request.META.get("HTTP_X_SSO_SESSION_KEY")
        )
        session_token = request.session.session_key
        return Response({"token": session_token})


class PasswordResetView(views.APIView):
    permission_classes = [permissions.AllowAny]

    @method_decorator(ensure_csrf_cookie)
    def post(self, request):
        email = request.data.get("email")
        if not isinstance(email, str) or not email:
            return Response(
                {"error": "email is required"}, status=status.HTTP_400_BAD_REQUEST
            )
        associated_user = User.objects.filter(email__iexact=email).first()
        if mailer.mailing_enabled():
            if associated_user is not None and associated_user.is_local:
                try:
                    logger.info(
                        "Attempting to send password reset email", recipient=email
                    )
                    associated_user.mailing(
                        email_template_name="registration/password_reset_email.html",
                        subject=_("CISO Assistant: Password Reset"),
                    )
                    logger.info(
                        "Password reset email request processed", recipient=email
                    )
                except Exception as e:
                    logger.error(
                        "Failed to send password reset email",
                        recipient=email,
                        error=e,
                    )
            else:
                # Provide detailed logging about why password reset was not sent
                if associated_user is None:
                    logger.info(
                        "Password reset requested for non-existent user",
                        email=email,
                    )
                elif not associated_user.is_active:
                    logger.info(
                        "Password reset requested for inactive user",
                        email=email,
                        user_id=associated_user.id,
                    )
                else:
                    # User exists and is active but is_local is False
                    # Check why is_local is False

                    try:
                        sso_settings = GlobalSettings.objects.get(
                            name=GlobalSettings.Names.SSO
                        ).value
                    except GlobalSettings.DoesNotExist:
                        sso_settings = {}

                    sso_enabled = sso_settings.get("is_enabled", False)
                    sso_forced = sso_settings.get("force_sso", False)

                    logger.info(
                        "Password reset requested for non-local user",
                        email=email,
                        user_id=associated_user.id,
                        keep_local_login=associated_user.keep_local_login,
                        sso_enabled=sso_enabled,
                        sso_forced=sso_forced,
                    )
            return Response(status=HTTP_202_ACCEPTED)
        logger.warning("Password reset requested but email server not configured")
        return Response(
            data={
                "error": "Email server not configured, please contact your administrator"
            },
            status=HTTP_500_INTERNAL_SERVER_ERROR,
        )


class ResetPasswordConfirmView(views.APIView):
    """
    API Endpoint for reset password confirm
    """

    default_token_generator = PasswordResetTokenGenerator()
    permission_classes = [permissions.AllowAny]
    serialier_class = ResetPasswordConfirmSerializer
    token_generator = default_token_generator

    def get_user(self, uidb64):
        try:
            # urlsafe_base64_decode() decodes to bytestring
            uid = urlsafe_b64decode(uidb64).decode()
            user = User.objects.get(pk=uid)
        except (
            TypeError,
            ValueError,
            OverflowError,
            User.DoesNotExist,
        ):
            user = None
        return user

    @method_decorator(ensure_csrf_cookie)
    def post(self, request, *args, **kwargs):
        serializer = ResetPasswordConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uidb64 = serializer.validated_data.get("uidb64")
        token = serializer.validated_data.get("token")
        new_password = serializer.validated_data.get("new_password")
        user = self.get_user(uidb64)
        if (
            user is not None and user.is_local
        ):  # Only local user can reset their password.
            if self.token_generator.check_token(user, token):
                with transaction.atomic():
                    user.set_password(new_password)
                    user.save()
                    _revoke_login_tokens(user)
                return Response(status=status.HTTP_200_OK)
        return Response(
            data={"error": "The link is invalid or has expired."},
            status=status.HTTP_400_BAD_REQUEST,
        )


@csrf_exempt
def headless_password_reset_not_served(request, client, action):
    """
    Stands in for allauth's headless password reset, which knows nothing of the
    rules PasswordResetView and ResetPasswordConfirmView apply: local users only,
    mail sent through core.mailer, login tokens revoked.
    """
    return JsonResponse(
        {
            "error": "Not served here. Start a new reset by sending your email to /api/iam/password-reset/."
        },
        status=status.HTTP_404_NOT_FOUND,
    )


@csrf_exempt
def headless_account_not_served(request, client):
    """
    Stands in for allauth's headless password change and email/phone management:
    the product changes passwords at /api/iam/change-password/, which revokes
    login tokens, and does not let users manage their own addresses.
    """
    return JsonResponse({"error": "Not served here."}, status=status.HTTP_404_NOT_FOUND)


def _revoke_login_tokens(user, keep_digest=None):
    return (
        AuthToken.objects.filter(user=user)
        .exclude(
            Q(digest=keep_digest)
            | Q(Exists(PersonalAccessToken.objects.filter(auth_token=OuterRef("pk"))))
            | Q(Exists(SCIMToken.objects.filter(auth_token=OuterRef("pk"))))
        )
        .delete()[0]
    )


class ChangePasswordView(views.APIView):
    """
    An endpoint for changing password.
    """

    permission_classes = (permissions.IsAuthenticated,)

    serializer_class = ChangePasswordSerializer

    def post(self, request, *args, **kwargs):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = self.request.user
        old_password = serializer.validated_data.get("old_password")
        new_password = serializer.validated_data.get("new_password")
        if not user.check_password(old_password):
            raise serializers.ValidationError(
                "Your old password was entered incorrectly. Please enter it again."
            )
        with transaction.atomic():
            user.set_password(new_password)
            user.save()
            _revoke_login_tokens(
                user, keep_digest=getattr(request.auth, "digest", None)
            )
        return Response(status=status.HTTP_200_OK)


class SetPasswordView(views.APIView):
    """
    An endpoint for setting a password as an administrator.
    """

    permission_classes = (permissions.IsAuthenticated, IsGlobalAdmin)

    serializer_class = SetPasswordSerializer

    def post(self, request, *args, **kwargs):
        serializer = SetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_password = serializer.validated_data.get("new_password")
        user = serializer.validated_data.get("user")
        with transaction.atomic():
            user.set_password(new_password)
            user.save()
            _revoke_login_tokens(user)
        try:
            email_address = EmailAddress.objects.get(user=user, primary=True)
            email_address.verified = True
            email_address.save()
        except Exception as e:
            logger.error(
                "Error setting email address as verified",
                user=user,
                error=e,
            )
        return Response(status=status.HTTP_200_OK)


class DisableMFAView(views.APIView):
    """
    An endpoint for disabling another user's MFA as an administrator.
    Removes all MFA authenticators (TOTP, WebAuthn, recovery codes).
    The user will need to enable MFA again on their next login.
    """

    permission_classes = (permissions.IsAuthenticated, IsGlobalAdmin)
    serializer_class = DisableMFASerializer

    def post(self, request, *args, **kwargs):
        serializer = DisableMFASerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target_user = serializer.validated_data.get("user")

        # Delete first and branch on the deleted count to avoid an
        # exists-then-delete race where a concurrent request could empty the
        # authenticators between the check and the delete.
        deleted_count, _ = Authenticator.objects.filter(user=target_user).delete()
        if deleted_count > 0:
            logger.warning(
                "Admin disabled MFA for another user",
                admin_id=str(request.user.id),
                admin_email=request.user.email,
                target_user_id=str(target_user.id),
                target_user_email=target_user.email,
                deleted_authenticators=deleted_count,
            )
            return Response(status=status.HTTP_200_OK)

        return Response(
            {"error": "userHasNoMFAEnabled"},
            status=status.HTTP_400_BAD_REQUEST,
        )


class RevokeOtherSessionsView(views.APIView):
    """
    An endpoint for revoking all other user sessions (except the current one).
    """

    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request, *args, **kwargs):
        auth_header = request.META.get("HTTP_AUTHORIZATION")
        if not auth_header or " " not in auth_header:
            return Response(
                {"error": "Invalid authorization header"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        access_token = auth_header.split(" ")[1]
        digest = crypto.hash_token(access_token)
        deleted_count = _revoke_login_tokens(request.user, keep_digest=digest)

        return Response(
            {"revoked_sessions": deleted_count},
            status=status.HTTP_200_OK,
        )


class SCIMTokenViewSet(views.APIView):
    """
    GET  /api/iam/scim-token/   — list all SCIM tokens (admin only)
    POST /api/iam/scim-token/   — create a new SCIM token (admin only)
    """

    permission_classes = [
        permissions.IsAuthenticated,
        IsGlobalAdmin,
        FeatureFlagRequired,
    ]
    feature_flag = "idp_groups"

    def get(self, request, *args, **kwargs):
        tokens = SCIMToken.objects.select_related("auth_token").all()
        data = [
            {
                "id": t.id,
                "name": t.name,
                "created": t.auth_token.created,
                "digest": t.auth_token.digest,
            }
            for t in tokens
        ]
        return Response(data, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        name = request.data.get("name") or "SCIM provisioning token"
        if len(name) > 255:
            return Response(
                {"error": "scimTokenNameTooLong"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            sso_settings = GlobalSettings.objects.get(
                name=GlobalSettings.Names.SSO
            ).value
        except GlobalSettings.DoesNotExist:
            sso_settings = {}
        if not sso_settings.get("is_enabled", False):
            return Response(
                {"error": "scimTokenRequiresSso"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        token_prefix = knox_settings.TOKEN_PREFIX
        with transaction.atomic():
            instance, raw_token = get_token_model().objects.create(
                user=request.user,
                expiry=None,
                prefix=token_prefix,
            )
            scim_token = SCIMToken.objects.create(auth_token=instance, name=name)
        return Response(
            {
                "id": scim_token.id,
                "name": scim_token.name,
                "token": raw_token,
                "created": instance.created,
            },
            status=status.HTTP_201_CREATED,
        )


class SCIMTokenDeleteView(views.APIView):
    """
    DELETE /api/iam/scim-token/{token_id}/  — revoke a SCIM token (admin only)
    """

    permission_classes = [
        permissions.IsAuthenticated,
        IsGlobalAdmin,
        FeatureFlagRequired,
    ]
    feature_flag = "idp_groups"

    def delete(self, request, token_id, *args, **kwargs):
        try:
            scim_token = SCIMToken.objects.select_related("auth_token").get(id=token_id)
        except SCIMToken.DoesNotExist:
            return Response(
                {"error": "Token not found."}, status=status.HTTP_404_NOT_FOUND
            )
        scim_token.auth_token.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


MAX_GRACE_PERIOD_DAYS = 30


class ServiceAccountViewSet(viewsets.ModelViewSet):
    """Admin-only management of OAuth2 service accounts; secret is returned once, on create/rotate."""

    permission_classes = [
        permissions.IsAuthenticated,
        IsGlobalAdmin,
        FeatureFlagRequired,
    ]
    feature_flag = "service_accounts"
    serializer_class = ServiceAccountReadSerializer
    queryset = ServiceAccount.objects.select_related(
        "client", "user", "role", "created_by", "social_app"
    ).order_by("-created_at")

    def get_write_serializer_class(self):
        """Resolve the write serializer by name through MODULE_PATHS, like
        BaseModelViewSet does — the seam the enterprise build uses to layer
        its license rules on top without any license code here."""
        # Deferred import: core.serializers circles into iam at import time.
        from core.serializers import SerializerFactory

        factory = SerializerFactory(
            "iam.serializers", settings.MODULE_PATHS.get("serializers", [])
        )
        return factory.get_serializer("ServiceAccount", "create")

    def create(self, request, *args, **kwargs):
        serializer = self.get_write_serializer_class()(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        is_federated = (
            data.get("identity_source", ServiceAccount.IdentitySource.LOCAL)
            == ServiceAccount.IdentitySource.FEDERATED
        )
        try:
            if is_federated:
                service_account = provision_federated_service_account(
                    name=data["name"],
                    description=data.get("description"),
                    permission_ids=data.get("permissions"),
                    role_id=data["role"].id if data.get("role") else None,
                    folder_ids=data["folders"],
                    is_recursive=data["is_recursive"],
                    created_by=request.user,
                    social_app=data["social_app"],
                    federated_subject=data["federated_subject"],
                    expiry_date=data.get("expiry_date"),
                )
                payload = ServiceAccountReadSerializer(service_account).data
            else:
                service_account, plain_secret = provision_service_account(
                    name=data["name"],
                    description=data.get("description"),
                    permission_ids=data.get("permissions"),
                    role_id=data["role"].id if data.get("role") else None,
                    folder_ids=data["folders"],
                    is_recursive=data["is_recursive"],
                    created_by=request.user,
                    expiry_date=data.get("expiry_date"),
                )
                payload = ServiceAccountReadSerializer(service_account).data
                payload["client_secret"] = plain_secret
        except DjangoValidationError as e:
            return Response({"error": e.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(payload, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        service_account = self.get_object()

        def _changed(field, current):
            if field not in request.data:
                return False
            normalize = lambda v: None if v in (None, "") else str(v)
            return normalize(request.data[field]) != normalize(current)

        # identity_source is structural (a local account has an OAuth2 client/secret a
        # federated one doesn't, and update_service_account has no code path to create
        # or tear one down), so switching it isn't supported. social_app and
        # federated_subject are just the federated account's identity and may be
        # re-pointed, subject to the same checks creation applies (see below).
        if _changed("identity_source", service_account.identity_source):
            return Response(
                {"error": ["identity_source cannot be changed after creation."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        federation_fields_changed = _changed(
            "social_app", service_account.social_app_id
        ) or _changed("federated_subject", service_account.federated_subject)
        if (
            federation_fields_changed
            and service_account.identity_source
            != ServiceAccount.IdentitySource.FEDERATED
        ):
            return Response(
                {
                    "error": [
                        "social_app and federated_subject are only valid for "
                        "federated service accounts."
                    ]
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = self.get_write_serializer_class()(
            data=request.data, partial=True, context={"instance": service_account}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            update_service_account(
                service_account,
                name=data.get("name"),
                description=data["description"]
                if "description" in data
                else UNSET_FIELD,
                permission_ids=data.get("permissions"),
                role_id=data["role"].id if data.get("role") else None,
                folder_ids=data.get("folders"),
                is_recursive=data.get("is_recursive"),
                expiry_date=data["expiry_date"]
                if "expiry_date" in data
                else UNSET_FIELD,
                social_app=data["social_app"] if "social_app" in data else UNSET_FIELD,
                federated_subject=data["federated_subject"]
                if "federated_subject" in data
                else UNSET_FIELD,
                is_active=data.get("is_active"),
            )
        except DjangoValidationError as e:
            return Response({"error": e.messages}, status=status.HTTP_400_BAD_REQUEST)
        service_account.refresh_from_db()
        return Response(ServiceAccountReadSerializer(service_account).data)

    def destroy(self, request, *args, **kwargs):
        service_account = self.get_object()
        with transaction.atomic():
            service_account.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def rotate_secret(self, request, pk=None):
        service_account = self.get_object()
        if service_account.identity_source == ServiceAccount.IdentitySource.FEDERATED:
            return Response(
                {
                    "error": [
                        "Federated service accounts have no local secret to "
                        "rotate; key rotation is the identity provider's "
                        "responsibility."
                    ]
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        grace_period_days = request.data.get("grace_period_days") or 0
        try:
            grace_period_days = int(grace_period_days)
        except TypeError, ValueError:
            return Response(
                {"error": ["grace_period_days must be an integer"]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not 0 <= grace_period_days <= MAX_GRACE_PERIOD_DAYS:
            return Response(
                {
                    "error": [
                        f"grace_period_days must be between 0 and {MAX_GRACE_PERIOD_DAYS}"
                    ]
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        grace_period = timedelta(days=grace_period_days) if grace_period_days else None
        with transaction.atomic():
            plain_secret = service_account.rotate_secret(grace_period=grace_period)
        logger.info(
            "service account secret rotated",
            service_account=service_account.name,
            by=request.user,
        )
        return Response(
            {
                "client_id": service_account.client_id,
                "client_secret": plain_secret,
                "secret_preview": service_account.secret_preview,
            }
        )

    def permissions_catalog(self, request):
        # Deferred: core.serializers -> ebios_rm.models circles back into iam at import time.
        from core.serializers import PermissionReadSerializer

        return Response(
            PermissionReadSerializer(get_selectable_permissions(), many=True).data
        )

    def builtin_roles(self, request):
        selectable_ids = set(get_selectable_permissions().values_list("id", flat=True))
        roles = Role.objects.filter(builtin=True).prefetch_related("permissions")
        return Response(
            [
                {
                    "id": str(role.id),
                    "name": str(role),
                    # Administrator is only linkable through the explicit
                    # global-admin case (perimeter = Global, recursive).
                    "global_only": role.name == RoleCodename.ADMINISTRATOR.value,
                    "permissions": [
                        p.id for p in role.permissions.all() if p.id in selectable_ids
                    ],
                }
                for role in roles
            ]
        )


class SocialAppViewSet(viewsets.ModelViewSet):
    """Admin-only registry of external OIDC providers for federated service accounts."""

    permission_classes = [
        permissions.IsAuthenticated,
        IsGlobalAdmin,
        FeatureFlagRequired,
    ]
    feature_flag = "service_accounts"
    serializer_class = SocialAppReadSerializer
    queryset = SocialApp.objects.order_by("name")

    def create(self, request, *args, **kwargs):
        serializer = SocialAppWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            social_app = register_social_app(**serializer.validated_data)
        except DjangoValidationError as e:
            return Response({"error": e.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            SocialAppReadSerializer(social_app).data, status=status.HTTP_201_CREATED
        )

    def partial_update(self, request, *args, **kwargs):
        social_app = self.get_object()
        serializer = SocialAppWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            social_app = update_social_app(social_app, **serializer.validated_data)
        except DjangoValidationError as e:
            return Response({"error": e.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(SocialAppReadSerializer(social_app).data)

    def destroy(self, request, *args, **kwargs):
        social_app = self.get_object()
        try:
            social_app.delete()
        except ProtectedError:
            return Response(
                {
                    "error": [
                        "This identity provider is still used by one or more "
                        "federated service accounts."
                    ]
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
