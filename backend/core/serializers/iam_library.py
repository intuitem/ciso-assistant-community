from typing import Any

from django.db import models, transaction

from django.db.models import Q

from django.conf import settings
from core import mailer
from core.models import *
from core.serializer_fields import (
    FieldsRelatedField,
    HashSlugRelatedField,
    PathField,
)
from core.utils import (
    is_third_party_respondent_group,
)
from tprm.models import Contract
from global_settings.utils import (
    default_can_use_pat,
)

from iam.models import *
from django.contrib.auth.models import Permission

from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from django.core.exceptions import FieldDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError

from .base import (
    AssignmentNotificationMixin,
    BaseModelSerializer,
    CollectionMembershipMixin,
    ReferentialSerializer,
    logger,
)


# A user's sign-in and administration details. Every domain member lists users
# through `view_user`, ambient on the root folder; these fields need the full view of
# the user: being them, or holding `view_user_full` or `change_user` on their folder
# (see the full-view-permissions ADR).
USER_FULL_VIEW_FIELDS = (
    "is_superuser",
    "has_mfa_enabled",
    "expiry_date",
    "keep_local_login",
    "can_connect_apps",
    "can_use_pat",
    "is_scim_managed",
    "is_jit_provisioned",
    "observation",
)


def full_user_view_folder_ids(request) -> models.QuerySet:
    """Folders where the requester has the full view of users, as a subquery looked
    up once per request."""
    folder_ids = getattr(request, "_full_user_view_folder_ids", None)
    if folder_ids is None:
        folder_ids = Folder.objects.filter(
            Q(
                id__in=RoleAssignment.get_allowed_folder_ids(
                    request.user, Permission.objects.get(codename="view_user_full")
                )
            )
            | Q(
                id__in=RoleAssignment.get_allowed_folder_ids(
                    request.user, ("change", User)
                )
            )
        ).values_list("id", flat=True)
        request._full_user_view_folder_ids = folder_ids
    return folder_ids


def has_full_user_view(request, user: User) -> bool:
    if user.pk == request.user.pk:
        return True
    # Asked once per serialized row, so tested in memory.
    folder_ids = getattr(request, "_full_user_view_folder_id_set", None)
    if folder_ids is None:
        folder_ids = set(full_user_view_folder_ids(request))
        request._full_user_view_folder_id_set = folder_ids
    return user.folder_id in folder_ids


def team_user_groups_by_user(request, users) -> dict:
    """For each of `users`, the user groups held through teams"""
    if request is None:
        return {}
    group_ids = Team.inherited_user_group_ids(user.pk for user in users)
    if not group_ids:
        return {}
    viewable = {
        group.pk: {"str": str(group), "builtin": group.builtin, "id": group.pk}
        for group in UserGroup.objects.filter(id__in=set().union(*group_ids.values()))
        .filter(id__in=RoleAssignment.get_viewable_object_ids(request.user, UserGroup))
        .select_related("folder")
        .only("id", "builtin", "name", "folder", "folder__name")
    }
    return {
        user_id: sorted(
            (viewable[pk] for pk in ids if pk in viewable),
            key=lambda group: group["str"].lower(),
        )
        for user_id, ids in group_ids.items()
    }


class UserFullViewMixin:
    full_view_fields = USER_FULL_VIEW_FIELDS

    def hide_full_view_fields(self, instance, data: dict) -> dict:
        """Drop the full-view fields unless the requester has the full view of the
        user. Without a request, nobody has."""
        request = self.context.get("request")
        if request is None or not has_full_user_view(request, instance):
            for field in self.full_view_fields:
                data.pop(field, None)
        return data


class UserReadSerializer(UserFullViewMixin, BaseModelSerializer):
    user_groups = FieldsRelatedField(fields=["builtin", "id"], many=True)
    team_user_groups = serializers.SerializerMethodField()
    idp_groups = FieldsRelatedField(many=True)
    has_mfa_enabled = serializers.BooleanField(read_only=True)
    folder = FieldsRelatedField()
    language = serializers.SerializerMethodField()

    def get_team_user_groups(self, obj) -> list[dict]:
        # A list works them out for its whole page (see UserViewSet); a single
        # user is looked up here.
        by_user = self.context.get("optimized_data", {}).get("team_user_groups")
        if by_user is None:
            by_user = team_user_groups_by_user(self.context.get("request"), [obj])
        return by_user.get(obj.pk, [])

    def get_language(self, obj):
        # The label, not the code: this feeds the detail view. The edit form reads the
        # code from the write serializer instead.
        code = obj.language_code()
        return dict(settings.LANGUAGES).get(code, code)

    def to_representation(self, instance):
        return self.hide_full_view_fields(instance, super().to_representation(instance))

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "user_groups",
            "idp_groups",
            "team_user_groups",
            "keep_local_login",
            "can_connect_apps",
            "can_use_pat",
            "is_third_party",
            "observation",
            "has_mfa_enabled",
            "expiry_date",
            "is_superuser",
            "is_scim_managed",
            "is_jit_provisioned",
            "folder",
            "language",
        ]


class UserRolesOnFolderSerializer(BaseModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "first_name", "last_name", "is_active", "roles"]

    def get_roles(self, obj):
        return [
            {"str": str(role)}
            for role in self.context["user_roles_map"].get(obj.id, [])
        ]


class UserWriteSerializer(UserFullViewMixin, BaseModelSerializer):
    # The edit form's state. `user_groups` is not the base-view field here: the
    # `object` action reads it through the viewset's visibility-filtered prefetch,
    # but a write drops that prefetch and returns the raw membership.
    full_view_fields = (*USER_FULL_VIEW_FIELDS, "is_local", "user_groups")

    is_local = serializers.BooleanField(required=False)
    has_mfa_enabled = serializers.BooleanField(read_only=True)
    # Deployment-owned bootstrap flag (CISO_ASSISTANT_SUPERUSER_EMAIL,
    # createsuperuser): the startup sync turns it into admin group membership,
    # so it must never be writable through the API, whoever the requester is.
    # validate() rejects attempted changes instead of letting DRF drop them.
    is_superuser = serializers.BooleanField(read_only=True)
    # Set once, when a representative's account is created (tprm): an account
    # never changes sides. Turning an internal user into a third party would
    # carry its internal groups along; the reverse would lift the limits a
    # third party is held to. Rejected in validate(), like is_superuser.
    is_third_party = serializers.BooleanField(read_only=True)
    # Lives in `preferences`, not a column, so it is declared rather than derived.
    language = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "language",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "user_groups",
            "keep_local_login",
            "can_connect_apps",
            "can_use_pat",
            "is_third_party",
            "is_local",
            "observation",
            "expiry_date",
            "is_superuser",
            "has_mfa_enabled",
        ]

    def validate_email(self, email):
        validate_email(email)
        unchanged = self.instance and self.instance.email.lower() == email.lower()
        if not unchanged and User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("user with this email already exists.")
        return email

    def validate_language(self, language):
        from iam.models import is_supported_language

        if language and not is_supported_language(language):
            raise serializers.ValidationError("unsupportedLanguage")
        return language

    @staticmethod
    def _change_usergroup_perm() -> Permission:
        return Permission.objects.get(
            codename="change_usergroup",
            content_type__app_label=UserGroup._meta.app_label,
            content_type__model=UserGroup._meta.model_name,
        )

    def _deny(self, guard: str, errors: dict) -> None:
        """Log the denied privileged user operation as a security event, then
        raise it. Error values are camelCase keys translated by the frontend."""
        request = self.context.get("request")
        requester = getattr(request, "user", None) if request else None
        logger.warning(
            "denied privileged user operation",
            guard=guard,
            errors=errors,
            requester=getattr(requester, "email", None),
            target=getattr(self.instance, "email", None),
        )
        raise PermissionDenied(errors)

    def _enforce_superuser_immutable(self) -> None:
        # The field is read-only, so DRF would silently ignore it; an attempted
        # change must fail loudly instead. Echoing the current value back (full
        # PUT of a previously fetched object) stays valid.
        if "is_superuser" not in self.initial_data:
            return
        requested = self.initial_data.get("is_superuser")
        if requested is None:
            return
        requested = serializers.BooleanField().run_validation(requested)
        current = bool(self.instance.is_superuser) if self.instance else False
        if requested != current:
            self._deny("superuser", {"is_superuser": ["cannotChangeSuperuserStatus"]})

    def _enforce_third_party_immutable(self) -> None:
        # Same reasoning as _enforce_superuser_immutable: fail loudly, and let
        # the current value be echoed back.
        requested = self.initial_data.get("is_third_party")
        if requested is None:
            return
        requested = serializers.BooleanField().run_validation(requested)
        current = bool(self.instance.is_third_party) if self.instance else False
        if requested != current:
            self._deny(
                "third_party", {"is_third_party": ["cannotChangeThirdPartyStatus"]}
            )

    def _enforce_group_membership_rights(self, attrs: dict) -> None:
        """Group membership grants the roles the group carries, so changing it
        requires change_usergroup on each affected group's folder — change_user
        alone must not let a user manager grant (or strip) the admin group.
        Only the delta is checked, so a full PUT echoing unchanged memberships
        still passes for a plain user manager."""
        if "user_groups" not in attrs:
            return
        request = self.context.get("request")
        if request is None:
            return
        # Not instance.user_groups.all(): the viewset prefetches that relation
        # filtered to the requester's viewable groups, which would hide the
        # memberships this guard exists to protect.
        current = (
            set(UserGroup.objects.filter(user=self.instance).select_related("folder"))
            if self.instance
            else set()
        )
        submitted = set(attrs["user_groups"] or [])
        if current:
            # Memberships in groups the requester cannot see are absent from a
            # full PUT echo; keep them rather than reading the omission as a
            # removal, which would strip them silently or 403 spuriously.
            viewable_ids = {
                str(pk)
                for pk in RoleAssignment.get_viewable_object_ids(
                    request.user, UserGroup
                )
            }
            submitted |= {g for g in current if str(g.id) not in viewable_ids}
            attrs["user_groups"] = list(submitted)
        delta = current.symmetric_difference(submitted)
        if not delta:
            return
        perm = self._change_usergroup_perm()
        for group in delta:
            if not RoleAssignment.is_access_allowed(
                user=request.user, perm=perm, folder=group.folder
            ):
                self._deny(
                    "group_membership",
                    {"user_groups": ["missingPermissionToManageUserGroupMembership"]},
                )

    def _enforce_third_party_rules(self, attrs: dict) -> None:
        """A third party holds rights only through the respondent groups of the
        workspaces it answers in. Hence, for everyone, admins included, it can
        be added to third-party respondent groups only (removals stay free, and
        so does re-adding one to repair a lost access).
        Runs after _enforce_group_membership_rights, which folds the memberships
        the requester cannot see back into attrs."""
        # is_third_party is read-only here, so a user created through this
        # serializer is never one
        if not (self.instance and self.instance.is_third_party):
            return
        if "user_groups" in attrs:
            current_ids = (
                set(
                    UserGroup.objects.filter(user=self.instance).values_list(
                        "pk", flat=True
                    )
                )
                if self.instance
                else set()
            )
            if any(
                group.pk not in current_ids
                and not is_third_party_respondent_group(group)
                for group in attrs["user_groups"] or []
            ):
                self._deny(
                    "third_party_groups",
                    {"user_groups": ["thirdPartyUserGroupsLimitedToRespondent"]},
                )

    def _enforce_last_admin_group(self, attrs: dict) -> None:
        """Stripping BI-UG-ADM from the last direct administrator would lock the
        deployment out of administration, so it is blocked for everyone —
        mirroring the delete and deactivation last-admin guards.

        Direct membership only: this edits the DIRECT group list, so the anchor
        it protects is the last *directly*-managed administrator, the one
        SCIM/IdP can never reach and that must always exist. Admins inherited
        via an IdP group are managed by the IdP, not here, so they neither gate
        this check nor count toward it.

        Runs after _enforce_group_membership_rights, which folds memberships
        invisible to the requester back into attrs — those must count as kept,
        not stripped.

        This is the fast fail, running before the lock: it reports a field-level
        error on the common case. It is NOT authoritative — the check is
        check-then-act, so UserViewSet.perform_update re-runs the predicate
        under the admin-group lock, in the same transaction as the write.
        """
        if "user_groups" not in attrs:
            return
        if self.strips_last_admin_group(self.instance, attrs["user_groups"]):
            # Top-level "error" key, not a field-keyed one: same response body
            # this returned from the view, and the same one UserGroupViewSet's
            # remove-members returns for the mirror-image operation.
            self._deny(
                "last_admin_group", {"error": "attemptToRemoveOnlyAdminUserGroup"}
            )

    @staticmethod
    def strips_last_admin_group(instance, submitted_groups) -> bool:
        """Would this membership write leave the deployment with no direct
        administrator? Pure predicate, no raising, so UserViewSet.perform_update
        can re-evaluate it under the BI-UG-ADM lock — the serializer reads it
        before any lock is held, which is only good enough to fail fast."""
        if instance is None:
            return False
        if not UserGroup.objects.filter(user=instance, name="BI-UG-ADM").exists():
            return False
        if User.objects.filter(user_groups__name="BI-UG-ADM").count() > 1:
            return False
        submitted = {str(group.pk) for group in submitted_groups or []}
        return not UserGroup.objects.filter(name="BI-UG-ADM", pk__in=submitted).exists()

    # Lifecycle/auth-surface fields: deactivation (directly, or deferred via
    # expiry_date and the nightly deactivate_expired_users task) and the
    # local-login fallback.
    LIFECYCLE_FIELDS = ("is_active", "keep_local_login", "expiry_date")

    def _enforce_scim_managed_fields(self, attrs: dict) -> None:
        """SCIM is the authoritative write channel for the identity fields of a
        SCIM-managed account: a manual edit is at best drift the next sync
        overwrites, at worst the SSO email re-binding attack. Immutable here for
        everyone, admins included — a legitimate rename arrives through the SCIM
        endpoint itself. `is_active` and `expiry_date` stay admin-only
        break-glass (emergency deactivation must not wait on IdP sync latency);
        `keep_local_login` can never be enabled (a SCIM identity stays SSO-only,
        admin or not) and only an admin can disable a legacy flag. Deleting the
        account (admin-only, see UserViewSet.destroy) remains the escape hatch
        for a decommissioned SCIM integration.
        Local-only fields SCIM has no concept of (user_groups, observation,
        expiry_date, ...) keep their own guards."""
        if self.instance is None or not self.instance.is_scim_managed:
            return
        request = self.context.get("request")
        if request is None:
            return
        if (
            "email" in attrs
            and (attrs["email"] or "").lower() != (self.instance.email or "").lower()
        ):
            self._deny("scim_identity", {"email": ["fieldManagedByScim"]})
        for field in ("first_name", "last_name"):
            if field in attrs and (attrs[field] or "") != (
                getattr(self.instance, field) or ""
            ):
                self._deny("scim_identity", {field: ["fieldManagedByScim"]})
        if attrs.get("keep_local_login") and not self.instance.keep_local_login:
            # A SCIM-owned identity stays SSO-only: no password fallback may be
            # opened on it, not even by an admin — deletion (admin-only, see
            # UserViewSet.destroy) is the decommission escape. Disabling a
            # legacy flag stays admin-only via the lifecycle loop below.
            self._deny(
                "scim_local_login",
                {"keep_local_login": ["scimAccountCannotEnableLocalLogin"]},
            )
        for field in self.LIFECYCLE_FIELDS:
            if (
                field in attrs
                and attrs[field] != getattr(self.instance, field)
                and not request.user.is_admin()
            ):
                self._deny("scim_lifecycle", {field: ["scimAccountFieldRequiresAdmin"]})

    def _require_group_rights_over_instance(
        self, request_user, field_name: str, error_key: str
    ) -> None:
        """Require change_usergroup on the folder of every group the target
        holds, directly, through a team or through an IdP group. DB queries,
        not the visibility-filtered prefetch: memberships the requester cannot
        see must still make the target privileged."""
        groups = {
            *UserGroup.objects.filter(user=self.instance).select_related("folder"),
            *Team.inherited_user_groups(self.instance).select_related("folder"),
            # Whether or not IdP groups give their roles today: turning that on
            # later must not hand them to an account re-bound in the meantime.
            *UserGroup.objects.filter(idp_groups__users=self.instance).select_related(
                "folder"
            ),
        }
        if not groups:
            return
        perm = self._change_usergroup_perm()
        for group in groups:
            if not RoleAssignment.is_access_allowed(
                user=request_user, perm=perm, folder=group.folder
            ):
                self._deny("group_rights_over_target", {field_name: [error_key]})

    def _enforce_last_active_admin(self, attrs: dict) -> None:
        """Deactivating — or scheduling expiry for — the last active
        directly-managed administrator would lock the deployment out of
        administration, so it is blocked for everyone, mirroring the
        delete/group-removal last-admin guards. Reactivating and clearing an
        expiry stay allowed. deactivate_expired_users carries the same backstop
        for expiries that predate this guard.

        Fast fail only, like _enforce_last_admin_group: the authoritative
        re-check runs under the admin-group lock in
        UserViewSet.perform_update."""
        offending = self.deactivates_last_active_admin(self.instance, attrs)
        if not offending:
            return
        self._deny(
            "last_active_admin",
            {
                field: ["attemptToDeactivateOnlyAdminAccountError"]
                for field in offending
            },
        )

    @staticmethod
    def deactivates_last_active_admin(instance, attrs: dict) -> set:
        """Fields in *attrs* whose write would leave no active direct
        administrator. Pure predicate, mirroring strips_last_admin_group, so the
        view can re-evaluate it under the lock."""
        if instance is None:
            return set()
        offending = set()
        if attrs.get("is_active") is False and instance.is_active:
            offending.add("is_active")
        if (
            "expiry_date" in attrs
            and attrs["expiry_date"] is not None
            and attrs["expiry_date"] != instance.expiry_date
        ):
            offending.add("expiry_date")
        if not offending:
            return set()
        if not UserGroup.objects.filter(user=instance, name="BI-UG-ADM").exists():
            return set()
        if (
            User.objects.filter(user_groups__name="BI-UG-ADM", is_active=True)
            .exclude(pk=instance.pk)
            .exists()
        ):
            return set()
        return offending

    def _enforce_lifecycle_field_rights(self, attrs: dict) -> None:
        """Deactivating an administrator — directly, or deferred via
        expiry_date and the nightly deactivate_expired_users task — or toggling
        their local-login fallback could lock the deployment out of
        administration, so on an admin account these fields require
        change_usergroup on the root folder: the same right that guards admin
        group membership. Non-admin accounts stay freely manageable by user
        managers (routine onboarding/offboarding), deliberately: deactivation
        is a recoverable denial of service, unlike the email re-binding, which
        is a takeover and therefore stays gated on all the target's groups."""
        if self.instance is None:
            return
        changed = {
            field
            for field in self.LIFECYCLE_FIELDS
            if field in attrs and attrs[field] != getattr(self.instance, field)
        }
        if not changed:
            return
        request = self.context.get("request")
        if request is None:
            return
        if not self.instance.is_admin():
            return
        if RoleAssignment.is_access_allowed(
            user=request.user,
            perm=self._change_usergroup_perm(),
            folder=Folder.get_root_folder(),
        ):
            return
        self._deny(
            "admin_lifecycle",
            {
                field: ["adminAccountLifecycleChangeRequiresAdminRights"]
                for field in changed
            },
        )

    @staticmethod
    def _is_sso_only(user) -> bool:
        """No local password path exists for this account, so the IdP assertion
        is the whole identity binding and its email is the only thing tying the
        two together.

        Deliberately not `not user.is_local`: that property also folds in
        `is_active`, so it reads False for a merely *deactivated* plain local
        account — which would make a routine offboarded user's email
        admin-only for no security reason.
        """
        if user.keep_local_login:
            return False
        from global_settings.models import GlobalSettings

        sso_settings = (
            GlobalSettings.objects.filter(name=GlobalSettings.Names.SSO)
            .values_list("value", flat=True)
            .first()
        ) or {}
        return bool(sso_settings.get("is_enabled")) and bool(
            sso_settings.get("force_sso")
        )

    def _enforce_email_change_rights(self, attrs: dict) -> None:
        """The SSO adapter maps logins to accounts by email, so rewriting a
        user's email re-binds their identity: with SSO it hands the account to
        whoever the IdP asserts the new address for, IdP MFA notwithstanding.
        Hence, beyond change_user:
        - a SCIM-managed account is fully immutable on email (see
          _enforce_scim_managed_fields, which runs first);
        - a JIT-provisioned or SSO-only account is admin-only: its authoritative
          email lives in the IdP, but no sync channel exists to repair drift, so
          an admin must be able to (e.g. an IdP-side rename would otherwise
          orphan the account and JIT-provision a duplicate);
        - a user already holding groups, directly, through a team or through
          an IdP group, requires the same change_usergroup rights as giving
          those groups would.
        """
        if self.instance is None or "email" not in attrs:
            return
        new_email = attrs["email"] or ""
        if new_email.lower() == (self.instance.email or "").lower():
            return
        request = self.context.get("request")
        if request is None:
            return
        idp_bound = (
            self.instance.is_scim_managed
            or self.instance.is_jit_provisioned
            or self._is_sso_only(self.instance)
        )
        if idp_bound and not request.user.is_admin():
            self._deny(
                "idp_bound_email",
                {"email": ["emailChangeOfIdpManagedUserRequiresAdmin"]},
            )
        self._require_group_rights_over_instance(
            request.user, "email", "emailChangeRequiresUserGroupManagementRights"
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._enforce_superuser_immutable()
        self._enforce_third_party_immutable()
        self._enforce_scim_managed_fields(attrs)
        self._enforce_group_membership_rights(attrs)
        self._enforce_third_party_rules(attrs)
        self._enforce_last_admin_group(attrs)
        self._enforce_last_active_admin(attrs)
        self._enforce_lifecycle_field_rights(attrs)
        self._enforce_email_change_rights(attrs)
        self._enforce_connect_apps_rights(attrs)
        self._enforce_pat_rights(attrs)
        return attrs

    def _enforce_pat_rights(self, attrs: dict) -> None:
        request = self.context.get("request")
        is_admin = request is None or request.user.is_admin()
        if "can_use_pat" not in attrs:
            # left out on create: UserManager applies the organisation default
            return
        # On create, the form starts from the organisation default: sending it
        # back is not a decision, departing from it is.
        current = self.instance.can_use_pat if self.instance else default_can_use_pat()
        if attrs["can_use_pat"] != current and not is_admin:
            self._deny("use_pat", {"can_use_pat": ["usePatRequiresAdmin"]})

    def _enforce_connect_apps_rights(self, attrs: dict) -> None:
        """Who may connect AI apps is an admin decision, like who keeps a local
        login when SSO is forced."""
        if "can_connect_apps" not in attrs:
            return
        current = self.instance.can_connect_apps if self.instance else False
        request = self.context.get("request")
        if (
            attrs["can_connect_apps"] != current
            and request is not None
            and not request.user.is_admin()
        ):
            self._deny(
                "connect_apps",
                {"can_connect_apps": ["connectAppsRequiresAdmin"]},
            )

    def to_representation(self, instance):
        # write_only so DRF never looks for a `language` attribute; the edit form
        # still reads its initial value from here.
        data = super().to_representation(instance)
        data["language"] = instance.get_preferences().get("lang")
        # Read-only provenance for the edit form: says which fields the SCIM
        # and admin-account guards will refuse before the user hits a 403.
        data["is_scim_managed"] = instance.is_scim_managed
        data["is_jit_provisioned"] = instance.is_jit_provisioned
        return self.hide_full_view_fields(instance, data)

    def create(self, validated_data):
        send_mail = mailer.mailing_enabled()
        if not RoleAssignment.is_access_allowed(
            user=self.context["request"].user,
            perm=Permission.objects.get(
                codename="add_user",
                content_type__app_label=User._meta.app_label,
                content_type__model=User._meta.model_name,
            ),
            folder=Folder.get_root_folder(),
        ):
            raise PermissionDenied(
                {"error": ["You do not have permission to create users"]}
            )
        try:
            user = User.objects.create_user(**validated_data)
        except Exception as e:
            logger.error(e)
            if (
                User.objects.filter(email=validated_data["email"]).exists()
                and send_mail
            ):
                logger.warning("mailing failed")
                raise serializers.ValidationError(
                    {
                        "warning": [
                            "User created successfully but an error occurred while sending the email"
                        ]
                    }
                )
            else:
                raise serializers.ValidationError(
                    {"error": ["An error occurred while creating the user"]}
                )
        return user

    def update(self, instance: User, validated_data: Any) -> User:
        language = validated_data.pop("language", None)

        user_groups_data = validated_data.get("user_groups")
        if user_groups_data is not None:
            # UserGroup.objects, not instance.user_groups.all(): the latter is the
            # viewset's visibility-filtered prefetch, which would under-report the
            # previous memberships in this audit line.
            initial_groups = set(UserGroup.objects.filter(user=instance))
            new_groups = set(group for group in user_groups_data)

            if initial_groups != new_groups:
                logger.info(
                    "user groups updated",
                    user=instance,
                    initial_user_groups=initial_groups,
                    new_user_groups=new_groups,
                )
                # instance.user_groups.set(user_groups_data)
        updated_instance = super().update(instance, validated_data)

        # After, not before: the change permission is enforced inside super().update(),
        # so writing preferences first would let an unauthorized request through.
        if language:
            preferences = updated_instance.get_preferences()
            preferences["lang"] = language
            updated_instance.preferences = preferences
            updated_instance.save(update_fields=["preferences"])

        return updated_instance


def build_autocomplete_serializer(model_cls, extra_fields=()):
    """Build a lightweight serializer for autocomplete/entity pickers: ``id`` plus
    the given fields, and always a display ``str``. Also carries the common
    label ingredients — ``ref_id``/``name`` (or ``description`` for models
    without a name) and a nested ``folder`` — when the model defines them, so
    lazily searched options render with the same composed labels as eagerly
    fetched ones. Enables server-side search so pickers scale to large
    datasets without loading every row client-side. Used by
    core.views.AutocompleteMixin."""

    def _has_field(name: str) -> bool:
        try:
            model_cls._meta.get_field(name)
            return True
        except FieldDoesNotExist:
            return False

    # urn: library objects are referenced by it where an id is not portable.
    label_fields = [
        f for f in ("ref_id", "name", "urn") if f not in extra_fields and _has_field(f)
    ]
    if (
        "name" not in label_fields
        and "description" not in extra_fields
        and _has_field("description")
    ):
        label_fields.append("description")
    has_folder = "folder" not in extra_fields and _has_field("folder")
    # Hierarchy breadcrumb used by pickers to disambiguate same-named rows.
    has_path = "path" not in extra_fields and hasattr(model_cls, "get_folder_full_path")

    class _AutocompleteSerializer(BaseModelSerializer):
        # Library objects label in the user's language, as their list serializers do.
        if "name" in label_fields and hasattr(model_cls, "get_name_translated"):
            name = serializers.CharField(source="get_name_translated", read_only=True)
        if has_folder:
            folder = FieldsRelatedField()
        if has_path:
            path = PathField(source="get_folder_full_path", read_only=True)

        class Meta:
            model = model_cls
            fields = [
                "id",
                *label_fields,
                *(["folder"] if has_folder else []),
                *(["path"] if has_path else []),
                *extra_fields,
            ]

        def to_representation(self, instance):
            data = super().to_representation(instance)
            data["str"] = str(instance)
            return data

    return _AutocompleteSerializer


class UserGroupReadSerializer(BaseModelSerializer):
    path = PathField(source="get_folder_full_path", read_only=True)
    name = serializers.CharField(source="__str__")
    folder = FieldsRelatedField()
    # Counted by UserGroupViewSet among what the requester may see. Null where
    # the group was not read through it.
    user_count = serializers.SerializerMethodField()
    team_count = serializers.SerializerMethodField()
    idp_group_count = serializers.SerializerMethodField()

    class Meta:
        model = UserGroup
        fields = "__all__"

    def get_user_count(self, obj) -> int | None:
        return getattr(obj, "user_count", None)

    def get_team_count(self, obj) -> int | None:
        return getattr(obj, "team_count", None)

    def get_idp_group_count(self, obj) -> int | None:
        return getattr(obj, "idp_group_count", None)


class UserGroupAutocompleteSerializer(build_autocomplete_serializer(UserGroup)):
    # Lazy pickers label options with `name`: serve the translated one, as the
    # list does, not the code a built-in group stores (BI-UG-ANA).
    name = serializers.CharField(source="__str__")


class UserGroupWriteSerializer(BaseModelSerializer):
    class Meta:
        model = UserGroup
        fields = "__all__"

    def validate_name(self, name):
        # User.is_admin() finds the administrators group by name.
        if name.startswith("BI-") and (
            self.instance is None or self.instance.name != name
        ):
            raise serializers.ValidationError("roleNameReserved")
        return name


class IdPGroupReadSerializer(BaseModelSerializer):
    user_groups = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()

    class Meta:
        model = IdPGroup
        fields = "__all__"


class IdPGroupWriteSerializer(BaseModelSerializer):
    class Meta:
        model = IdPGroup
        fields = "__all__"
        read_only_fields = ["source"]


class PermissionReadSerializer(BaseModelSerializer):
    content_type = FieldsRelatedField(fields=["id", "app_label", "model"])
    normalized_model = serializers.SerializerMethodField()
    normalized_codename = serializers.SerializerMethodField()
    action_label = serializers.SerializerMethodField()

    class Meta:
        model = Permission
        fields = "__all__"

    def get_normalized_model(self, obj):
        model_class = obj.content_type.model_class()
        return (
            model_class.__name__ if model_class else obj.content_type.model.capitalize()
        )

    def get_normalized_codename(self, obj):
        prefix, _, suffix = obj.codename.partition("_")
        if suffix == obj.content_type.model:
            return f"{prefix}{self.get_normalized_model(obj)}"
        # Custom permissions (e.g. view_compliance_assessment_full) keep their own key
        return prefix + "".join(part.capitalize() for part in suffix.split("_"))

    def get_action_label(self, obj):
        """i18n key naming the permission within its model group."""
        prefix, _, suffix = obj.codename.partition("_")
        if suffix == obj.content_type.model:
            return f"permission{prefix.capitalize()}"
        return self.get_normalized_codename(obj)


class PermissionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Permission
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.read_only = True


class RoleAssignmentReadSerializer(BaseModelSerializer):
    user = FieldsRelatedField()
    user_group = FieldsRelatedField()
    role = FieldsRelatedField()
    perimeter_folders = FieldsRelatedField(many=True)
    folder = FieldsRelatedField()

    class Meta:
        model = RoleAssignment
        fields = "__all__"


class RoleAssignmentWriteSerializer(BaseModelSerializer):
    class Meta:
        model = RoleAssignment
        fields = "__all__"


class FolderWriteSerializer(BaseModelSerializer):
    class Meta:
        read_only_fields = ["content_type"]
        model = Folder
        exclude = [
            "builtin",
            "descendants",
            # The default role is not configurable through this serializer: the
            # root folder carries the baseline reader role, pinned by startup(),
            # and no other folder gets one. A subclass may reopen the field
            # (and inherits the validator below).
            "default_role",
        ]

    def validate_default_role(self, default_role):
        if default_role is None:
            return default_role

        # The default role's audience is coarse (everyone working below), so only
        # read capability may ever be ambient — write capability reaches people
        # through explicit group placement, never through a default role.
        if default_role.permissions.exclude(codename__startswith="view_").exists():
            raise serializers.ValidationError(
                "defaultRoleMustContainOnlyViewPermissions"
            )

        # Enclaves are visitor spaces and receive explicit grants only; a member
        # audience there would contradict their purpose.
        if (
            self.instance is not None
            and self.instance.content_type == Folder.ContentType.ENCLAVE
        ):
            raise serializers.ValidationError("enclaveFolderCannotHaveDefaultRole")

        return default_role

    def update(self, instance, validated_data):
        if (
            instance.content_type == Folder.ContentType.ROOT
            and "create_iam_groups" in validated_data
            and validated_data["create_iam_groups"] != instance.create_iam_groups
        ):
            raise serializers.ValidationError(
                {"create_iam_groups": "globalFolderMustKeepIamGroupsEnabled"}
            )

        create_flag_changed = (
            instance.content_type == Folder.ContentType.DOMAIN
            and "create_iam_groups" in validated_data
            and validated_data["create_iam_groups"] != instance.create_iam_groups
        )
        if create_flag_changed:
            new_value = validated_data["create_iam_groups"]
            if new_value:
                with transaction.atomic():
                    updated_instance = super().update(instance, validated_data)
                    Folder.create_default_ug_and_ra(updated_instance)
                return updated_instance

            auto_groups = UserGroup.objects.filter(folder=instance, builtin=True)
            with transaction.atomic():
                # The tree first, as the cleanup and a domain deletion take it
                # (saving the domain below takes it too): one order rules out a
                # deadlock. Then the groups, locked before they are tested: see
                # UserGroup.lock_before_removal.
                Folder._lock_folder_tree()
                UserGroup.lock_before_removal(auto_groups)
                # In use: someone is in one, or a portal, a quick form or the SSO
                # settings are configured with one.
                if auto_groups.filter(UserGroup.uses()).exists():
                    raise serializers.ValidationError(
                        {"create_iam_groups": "cannotDisableIamGroupsAssignedUsers"}
                    )
                updated_instance = super().update(instance, validated_data)
                RoleAssignment.objects.filter(user_group__in=auto_groups).delete()
                auto_groups.delete()
            return updated_instance

        return super().update(instance, validated_data)

    def validate_name(self, value):
        """
        Check that the folder name does not contain the character "/"
        """
        if "/" in value:
            raise serializers.ValidationError(
                "The name cannot contain '/' for a Folder."
            )
        return value

    def _resolve_parent_folder(self, value):
        """Normalise and authorise a target parent, independent of edition policy.

        Kept out of `validate_parent_folder` so that editions which allow nesting can
        override the policy without losing these rules, and so permission is resolved
        before any policy — a 403 must beat "this needs PRO".
        """
        if not value:
            root = Folder.get_root_folder()
            # Detaching to the root is still an add there. Create is left to `create()`;
            # without this, `parent_folder: null` was the one target needing no rights.
            if self.instance is not None and str(self.instance.parent_folder_id) != str(
                root.id
            ):
                self._check_object_perm(self.instance, "add", folder=root)
            return root
        if self.instance is None:
            # The base class checks this only in `create()`, after field validation —
            # too late for a policy that rejects during `is_valid()`.
            self._check_object_perm(None, "add", folder=value)
        elif self.instance.parent_folder_id and str(value.id) != str(
            self.instance.parent_folder_id
        ):
            self._check_object_perm(self.instance, "add", folder=value)
        else:
            return value  # unchanged
        # Enclaves are third-party spaces: what sits below is shared with them.
        if value.content_type == Folder.ContentType.ENCLAVE:
            raise serializers.ValidationError("domainCannotBeInEnclave")
        return value

    def validate_parent_folder(self, value):
        """Community domains sit directly under the root; nesting is a PRO capability.

        Only *changing* the nesting is gated: an already-nested folder stays editable,
        so downgrading from PRO never strands existing data.
        """
        parent_folder = self._resolve_parent_folder(value)
        if parent_folder == Folder.get_root_folder():
            return parent_folder
        if self.instance is not None and parent_folder == self.instance.parent_folder:
            return parent_folder
        raise serializers.ValidationError("subDomainsRequirePro")


class FolderReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    parent_folder = FieldsRelatedField()
    filtering_labels = FieldsRelatedField(many=True)
    default_role = FieldsRelatedField()

    content_type = serializers.CharField(source="get_content_type_display")

    class Meta:
        model = Folder
        exclude = ["descendants"]


class FolderImportExportSerializer(BaseModelSerializer):
    parent_folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Folder
        fields = [
            "parent_folder",
            "ref_id",
            "name",
            "description",
            "content_type",
            "create_iam_groups",
            "created_at",
            "updated_at",
        ]


class RoleReadSerializer(BaseModelSerializer):
    name = serializers.CharField(source="__str__")
    permissions = serializers.SerializerMethodField()
    folder = FieldsRelatedField()

    class Meta:
        model = Role
        fields = "__all__"

    def get_permissions(self, obj):
        return [{"str": perm.codename} for perm in obj.permissions.all()]


class RoleWriteSerializer(BaseModelSerializer):
    class Meta:
        model = Role
        fields = "__all__"

    def validate_name(self, name):
        # "BI-" marks what is builtin. A role's group on a domain is named after
        # the role: named as a builtin group, it would be taken for that group
        # wherever one is looked up by name. A role that already carries such a
        # name can still be edited.
        if name.startswith("BI-") and (
            self.instance is None or self.instance.name != name
        ):
            raise serializers.ValidationError("roleNameReserved")
        return name

    def validate_permissions(self, permissions):
        # A role already in use as some folder's default role must stay view-only;
        # otherwise editing the role would silently hand write capability to every
        # member audience that references it.
        if (
            self.instance is not None
            and self.instance.default_role_folders.exists()
            and not all(
                permission.codename.startswith("view_") for permission in permissions
            )
        ):
            raise serializers.ValidationError("roleUsedAsDefaultRoleMustStayViewOnly")
        return permissions


# Compliance Assessment


class FrameworkOptionsSerializer(serializers.ModelSerializer):
    """Just enough to render a framework in a picker: the full read serializer
    carries the visibility maps, implementation groups and reference controls."""

    name = serializers.CharField(source="get_name_translated")

    class Meta:
        model = Framework
        fields = ["id", "ref_id", "name"]


class FrameworkReadSerializer(ReferentialSerializer):
    folder = FieldsRelatedField()
    library = FieldsRelatedField(["name", "id", "urn"])
    reference_controls = FieldsRelatedField(many=True)
    is_dynamic = serializers.BooleanField(read_only=True)
    has_required_evidence = serializers.BooleanField(read_only=True)
    has_update = serializers.BooleanField(read_only=True)
    has_compliance_assessments = serializers.SerializerMethodField()
    is_scale_bound = serializers.SerializerMethodField()
    scores_definition = serializers.SerializerMethodField()
    # The complete per-role visibility map a new CA created from this framework
    # would inherit: DEFAULT_VISIBILITY ⊕ framework.field_visibility. The
    # CA-creation form's editor reads this so its pills always reflect what
    # the backend will actually save.
    effective_field_visibility = serializers.SerializerMethodField()
    # Same map for an audit addressed to a third party: the entity-assessment form
    # reads this so its pills match what that path will save.
    third_party_field_visibility = serializers.SerializerMethodField()

    implementation_groups_definition = serializers.SerializerMethodField()
    default_scoring = serializers.DictField(read_only=True)

    def get_implementation_groups_definition(self, obj):
        return obj.get_implementation_groups_definition_translated()

    def get_has_compliance_assessments(self, obj):
        flag = getattr(obj, "has_compliance_assessments_flag", None)
        if flag is not None:
            return flag
        return obj.complianceassessment_set.exists()

    def get_is_scale_bound(self, obj):
        flag = getattr(obj, "scale_bound_flag", None)
        if flag is not None:
            return flag
        return obj.is_scale_bound

    def get_scores_definition(self, obj):
        sd = obj.scores_definition
        if isinstance(sd, dict) and "scale" in sd:
            return sd["scale"]
        return sd

    def get_effective_field_visibility(self, obj):
        from core.utils import build_initial_field_visibility

        return build_initial_field_visibility(obj)

    def get_third_party_field_visibility(self, obj):
        from core.utils import build_third_party_field_visibility

        return build_third_party_field_visibility(obj)

    class Meta:
        model = Framework
        exclude = ["translations"]


class FrameworkWriteSerializer(FrameworkReadSerializer):
    # Override ReferentialSerializer's source-mapped fields so DRF writes
    # to the actual model columns instead of the read-only translation properties.
    name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    description = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    annotation = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
    # reference_controls is a read-only property on Framework, not a writable DB field.
    reference_controls = serializers.ListField(required=False, read_only=True)
    implementation_groups_definition = serializers.JSONField(
        required=False, allow_null=True
    )
    score_calculation_method = serializers.ChoiceField(
        choices=ComplianceAssessment.CalculationMethod.choices, required=False
    )

    SCORING_DEFAULT_FIELDS = (
        "min_score",
        "max_score",
        "anchor_na_to_target",
        "target_score",
        "implementation_groups_definition",
    )

    def validate_field_visibility(self, value):
        from core.utils import validate_field_visibility

        return validate_field_visibility(value)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if any(field in attrs for field in self.SCORING_DEFAULT_FIELDS):
            current = {
                field: attrs.get(
                    field,
                    getattr(self.instance, field, None)
                    if self.instance
                    else Framework._meta.get_field(field).get_default(),
                )
                for field in self.SCORING_DEFAULT_FIELDS
            }
            if problem := Framework.scoring_defaults_problem(**current):
                error_key, _detail = problem
                raise serializers.ValidationError({"target_score": error_key})
        return attrs

    def create(self, validated_data):
        # Strip any non-model fields that leak through from the read serializer
        validated_data.pop("reference_controls", None)
        return super().create(validated_data)


class FrameworkImportExportSerializer(BaseModelSerializer):
    library = serializers.SlugRelatedField(slug_field="urn", read_only=True)

    class Meta:
        model = Framework
        fields = [
            "urn",
            "ref_id",
            "name",
            "library",
            "min_score",
            "max_score",
            "implementation_groups_definition",
            "outcomes_definition",
            "provider",
            "annotation",
            "translations",
            "locale",
            "default_locale",
            "created_at",
            "updated_at",
        ]


class RequirementNodeReadSerializer(ReferentialSerializer):
    reference_controls = FieldsRelatedField(many=True)
    threats = FieldsRelatedField(many=True)
    display_short = serializers.CharField()
    display_long = serializers.CharField()
    questions = serializers.SerializerMethodField()
    typical_evidence = serializers.CharField(
        source="get_typical_evidence_translated", allow_blank=True, allow_null=True
    )

    def get_questions(self, obj):
        """Reconstruct the old JSON format from Question/QuestionChoice models
        for backward compatibility with the frontend."""
        return obj.get_questions_translated

    class Meta:
        model = RequirementNode
        exclude = ["translations"]


class RequirementNodeWriteSerializer(BaseModelSerializer):
    def update(self, instance, validated_data):
        # Skip the URN-based "imported objects" guard from BaseModelSerializer
        # because requirement nodes on draft frameworks should be editable.
        self._check_object_perm(instance, "change")
        try:
            with transaction.atomic():
                m2m_field_names = {f.name for f in instance._meta.many_to_many}
                m2m_values = {
                    attr: validated_data.pop(attr)
                    for attr in list(validated_data.keys())
                    if attr in m2m_field_names
                }
                for attr, value in validated_data.items():
                    setattr(instance, attr, value)
                # Only the cross-field override constraints: full_clean() would
                # also re-run clean_fields() over untouched nullable columns and
                # reject them as blank. DRF already validated what was sent.
                instance.clean()
                instance.save()
                for attr, value in m2m_values.items():
                    getattr(instance, attr).set(value)
                return instance
        except DjangoValidationError as e:
            raise serializers.ValidationError(getattr(e, "message_dict", e.messages))
        except Exception:
            logger.error("Failed to update RequirementNode", exc_info=True)
            raise

    class Meta:
        model = RequirementNode
        exclude = ["created_at", "updated_at"]


class EvidenceReadSerializer(BaseModelSerializer):
    path = PathField(read_only=True)
    attachment = serializers.SerializerMethodField()
    size = serializers.CharField(source="get_size")
    folder = FieldsRelatedField()
    applied_controls = FieldsRelatedField(many=True)
    requirement_assessments = FieldsRelatedField(many=True)
    security_exceptions = FieldsRelatedField(many=True)
    contracts = FieldsRelatedField(many=True)
    task_templates = FieldsRelatedField(many=True)
    filtering_labels = FieldsRelatedField(["id", "folder"], many=True)
    owner = FieldsRelatedField(many=True)
    # The document this evidence stands for, when it is a document's evidence.
    # Masked for a reader who cannot see the document: `type` still tells.
    document = FieldsRelatedField()
    type = serializers.CharField(read_only=True)
    builtin = serializers.BooleanField(read_only=True)
    status = serializers.CharField(source="get_status_display")
    status_code = serializers.CharField(source="status", read_only=True)
    link = serializers.SerializerMethodField()
    latest_revision = serializers.SerializerMethodField()

    def get_latest_revision(self, obj):
        rev = obj.last_revision
        if rev is None:
            return None
        return {
            "id": rev.id,
            "version": rev.version,
            "review_status": rev.review_status,
            "created_at": rev.created_at,
            "uploaded_by": str(rev.uploaded_by)
            if not self._is_third_party() and rev.uploaded_by
            else None,
        }

    def _is_third_party(self):
        request = self.context.get("request")
        return getattr(getattr(request, "user", None), "is_third_party", False)

    def get_attachment(self, obj):
        last_revision = obj.last_revision
        if last_revision and last_revision.attachment:
            return last_revision.filename()
        return None

    def get_link(self, obj):
        last_revision = obj.last_revision
        return last_revision.link if last_revision else None

    class Meta:
        model = Evidence
        fields = "__all__"


class EvidenceWriteSerializer(
    CollectionMembershipMixin, AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {"owner": "object_assignment"}

    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True, queryset=AppliedControl.objects.all(), required=False
    )
    requirement_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=RequirementAssessment.objects.all(), required=False
    )
    findings = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Finding.objects.all()
    )
    findings_assessments = serializers.PrimaryKeyRelatedField(
        many=True, queryset=FindingsAssessment.objects.all(), required=False
    )
    security_exceptions = serializers.PrimaryKeyRelatedField(
        many=True, queryset=SecurityException.objects.all(), required=False
    )
    timeline_entries = serializers.PrimaryKeyRelatedField(
        many=True, queryset=TimelineEntry.objects.all(), required=False
    )
    contracts = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Contract.objects.all(), required=False
    )
    # Reverse M2M (declared on TaskTemplate): DRF does not pick it up from Meta.
    task_templates = serializers.PrimaryKeyRelatedField(
        many=True, queryset=TaskTemplate.objects.all(), required=False
    )
    vulnerabilities = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Vulnerability.objects.all(), required=False
    )
    owner = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Actor.objects.all(), required=False
    )
    attachment = serializers.FileField(required=False)
    link = serializers.URLField(required=False)
    observation = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, write_only=True
    )

    # A respondent deposits evidence but must not adjudicate it: the status
    # (in_review / approved / rejected / …) is an auditor-side decision.
    RESPONDENT_PROTECTED_FIELDS = {"status"}

    # A document's evidence is builtin: only where it is attached can be edited.
    # Its name, status and content follow the document.
    BUILTIN_EDITABLE_FIELDS = {
        "applied_controls",
        "requirement_assessments",
        "findings",
        "findings_assessments",
        "security_exceptions",
        "timeline_entries",
        "contracts",
        "task_templates",
        "vulnerabilities",
        "genericcollection",
        "filtering_labels",
    }

    class Meta:
        model = Evidence
        fields = "__all__"

    def create(self, validated_data):
        attachment = validated_data.pop("attachment", None)
        link = validated_data.pop("link", None)
        observation = validated_data.pop("observation", None)
        task_templates = validated_data.pop("task_templates", [])

        evidence = super().create(validated_data)

        if task_templates:
            evidence.task_templates.set(task_templates)

        # A revision stands for a deposited artifact. Opening an empty one just to
        # have a row makes an evidence that holds nothing look like it holds
        # something; a definition with no content stays revision-less until one
        # is filed against it.
        if attachment or link or observation:
            request = self.context.get("request")
            EvidenceRevision.objects.get_or_create(
                evidence=evidence,
                defaults={
                    "link": link,
                    "attachment": attachment,
                    "observation": observation,
                    "uploaded_by": getattr(request, "user", None),
                },
            )

        return evidence

    def update(self, instance, validated_data):
        # Track old folder before update
        old_folder_id = instance.folder_id
        old_status = instance.status
        task_templates = validated_data.pop("task_templates", None)

        # Handle properly owner field cleaning
        with transaction.atomic():
            instance = super().update(instance, validated_data)

            if task_templates is not None:
                instance.task_templates.set(task_templates)

            # Update all EvidenceRevisions' folder if the Evidence's folder changed
            if old_folder_id != instance.folder_id:
                EvidenceRevision.objects.filter(evidence=instance).update(
                    folder=instance.folder
                )

            if instance.status != old_status and instance.status in (
                Evidence.Status.APPROVED,
                Evidence.Status.REJECTED,
            ):
                # The status select is a review too: record it on the file it judged.
                revision = instance.last_revision
                request = self.context.get("request")
                if revision is not None and request is not None:
                    try:
                        revision.record_review(request.user, instance.status)
                    except DjangoValidationError as e:
                        raise serializers.ValidationError(e.message_dict)
                self._send_review_notification(instance)
            elif instance.status != old_status:
                # Leaving approved/rejected undoes the decision, so the file is queued again.
                revision = instance.last_revision
                if (
                    revision is not None
                    and revision.review_status != EvidenceRevision.ReviewStatus.PENDING
                ):
                    revision.clear_review()

        return instance

    def _send_review_notification(self, evidence):
        """Queue, after commit, the approved/rejected notice to the owners."""
        try:
            from ..tasks import send_evidence_reviewed_notification

            user = getattr(self.context.get("request"), "user", None)
            actor_name = (
                (f"{user.first_name} {user.last_name}".strip() or user.email)
                if user and user.is_authenticated
                else "System"
            )
            evidence_id, decision = evidence.id, str(evidence.status)
            transaction.on_commit(
                lambda: send_evidence_reviewed_notification(
                    evidence_id, decision, actor_name
                ),
                robust=True,
            )
        except Exception as e:
            logger.error("Failed to queue evidence review notification", error=e)

    def to_representation(self, instance):
        """Include link and attachment from the latest revision in the response"""
        data = super().to_representation(instance)

        # Add revision fields to the response
        latest_revision = instance.last_revision
        if latest_revision:
            data["link"] = latest_revision.link
            data["attachment"] = (
                latest_revision.filename() if latest_revision.attachment else None
            )
        else:
            data["link"] = None
            data["attachment"] = None

        return data


class EvidenceImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)

    class Meta:
        model = Evidence
        fields = [
            "folder",
            "ref_id",
            "name",
            "description",
            "created_at",
            "updated_at",
            "status",
            "expiry_date",
        ]


class EvidenceRevisionReadSerializer(BaseModelSerializer):
    attachment = serializers.CharField(source="filename")
    size = serializers.CharField(source="get_size")
    evidence = FieldsRelatedField()
    folder = FieldsRelatedField()
    str = serializers.CharField(source="__str__")
    task_node = FieldsRelatedField()
    uploaded_by = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    reviewed_by = FieldsRelatedField(["id", "email", "first_name", "last_name"])
    builtin = serializers.BooleanField(read_only=True)

    class Meta:
        model = EvidenceRevision
        fields = "__all__"

    # Review deliberation is internal: third parties see the outcome, not who or why.
    THIRD_PARTY_HIDDEN = ("uploaded_by", "reviewed_by", "review_comment")

    def to_representation(self, instance):
        return hide_review_details(self, super().to_representation(instance))


def hide_review_details(serializer, data):
    request = serializer.context.get("request")
    if getattr(getattr(request, "user", None), "is_third_party", False):
        for field in EvidenceRevisionReadSerializer.THIRD_PARTY_HIDDEN:
            if field in data:
                data[field] = None
    return data


class EvidenceRevisionWriteSerializer(BaseModelSerializer):
    class Meta:
        model = EvidenceRevision
        fields = "__all__"
        read_only_fields = [
            "version",
            "uploaded_by",
            "review_status",
            "reviewed_by",
            "reviewed_at",
            "review_comment",
        ]

    def to_representation(self, instance):
        return hide_review_details(self, super().to_representation(instance))

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # The submitted folder is decorative: EvidenceRevision.save() replaces it
        # with the evidence's own. Authorizing the submitted one therefore checks a
        # folder the row never lands in, letting a caller with rights in folder A
        # file a revision against evidence in folder B.
        evidence = attrs.get("evidence") or getattr(self.instance, "evidence", None)
        if evidence is not None:
            self._check_object_perm(attrs, "add", folder=evidence.folder)
            # create() flips the evidence to in_review, which is a write to the
            # parent row and not covered by add_evidencerevision.
            self._check_object_perm(
                attrs, "change", folder=evidence.folder, model=Evidence
            )
        return attrs

    def create(self, validated_data):
        with transaction.atomic():
            evidence = Evidence.objects.select_for_update().get(
                pk=validated_data["evidence"].pk
            )
            max_version = EvidenceRevision.objects.filter(evidence=evidence).aggregate(
                models.Max("version")
            )["version__max"]
            validated_data["version"] = (max_version or 0) + 1
            user = getattr(self.context.get("request"), "user", None)
            if user is not None and user.is_authenticated:
                validated_data["uploaded_by"] = user
            evidence.status = Evidence.Status.IN_REVIEW
            evidence.save()
            return super().create(validated_data)

    def update(self, instance, validated_data):
        # Four-eyes follows the content: whoever swaps the file or link is its uploader now.
        if "attachment" in validated_data or (
            "link" in validated_data and validated_data["link"] != instance.link
        ):
            user = getattr(self.context.get("request"), "user", None)
            if user is not None and user.is_authenticated:
                validated_data["uploaded_by"] = user
        return super().update(instance, validated_data)


class EvidenceRevisionImportExportSerializer(BaseModelSerializer):
    folder = HashSlugRelatedField(slug_field="pk", read_only=True)
    evidence = HashSlugRelatedField(slug_field="pk", read_only=True)
    attachment = serializers.CharField(allow_blank=True)
    size = serializers.CharField(source="get_size", read_only=True)
    attachment_hash = serializers.CharField(read_only=True)

    class Meta:
        model = EvidenceRevision
        fields = [
            "folder",
            "evidence",
            "observation",
            "version",
            "attachment",
            "original_filename",
            "link",
            "created_at",
            "updated_at",
            "size",
            "attachment_hash",
            "review_status",
            "reviewed_at",
            "review_comment",
        ]


class AttachmentUploadSerializer(serializers.Serializer):
    attachment = serializers.FileField(required=True)

    class Meta:
        model = Evidence
        fields = ["attachment"]


class OrganisationObjectiveReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    issues = FieldsRelatedField(many=True)
    tasks = FieldsRelatedField(many=True)
    metrics = FieldsRelatedField(many=True)
    status = serializers.CharField(source="get_status_display")
    status_code = serializers.CharField(source="status", read_only=True)
    health = serializers.CharField(source="get_health_display")
    assigned_to = FieldsRelatedField(many=True)

    class Meta:
        model = OrganisationObjective
        fields = "__all__"


class OrganisationObjectiveWriteSerializer(
    AssignmentNotificationMixin, BaseModelSerializer
):
    assignment_notifications = {"assigned_to": "object_assignment"}

    applied_controls = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=AppliedControl.objects.all(),
        required=False,
    )

    class Meta:
        model = OrganisationObjective
        fields = "__all__"

    def create(self, validated_data: Any):
        applied_controls = validated_data.pop("applied_controls", [])
        instance = super().create(validated_data)
        if applied_controls:
            instance.applied_controls.set(applied_controls)
        return instance

    def update(self, instance, validated_data):
        applied_controls = validated_data.pop("applied_controls", None)
        instance = super().update(instance, validated_data)
        if applied_controls is not None:
            instance.applied_controls.set(applied_controls)
        return instance


class OrganisationObjectiveDuplicateSerializer(BaseModelSerializer):
    class Meta:
        model = OrganisationObjective
        fields = ["name", "description", "folder"]


class OrganisationIssueReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    assets = FieldsRelatedField(many=True)
    category = serializers.CharField(source="get_category_display")
    origin = serializers.CharField(source="get_origin_display")

    class Meta:
        model = OrganisationIssue
        fields = "__all__"


class OrganisationIssueWriteSerializer(BaseModelSerializer):
    objectives = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=OrganisationObjective.objects.all(),
        required=False,
    )

    class Meta:
        model = OrganisationIssue
        fields = "__all__"

    def validate(self, attrs):
        start_date = attrs.get(
            "start_date",
            getattr(getattr(self, "instance", None), "start_date", None),
        )
        expiration_date = attrs.get(
            "expiration_date",
            getattr(getattr(self, "instance", None), "expiration_date", None),
        )
        if start_date and expiration_date and start_date > expiration_date:
            raise serializers.ValidationError(
                {"expiration_date": "Expiration date must be on or after start date"}
            )
        return super().validate(attrs)

    def create(self, validated_data: Any):
        objectives = validated_data.pop("objectives", [])
        instance = super().create(validated_data)
        if objectives:
            instance.objectives.set(objectives)
        return instance

    def update(self, instance, validated_data):
        objectives = validated_data.pop("objectives", None)
        instance = super().update(instance, validated_data)
        if objectives is not None:
            instance.objectives.set(objectives)
        return instance


class CampaignReadSerializer(BaseModelSerializer):
    folder = FieldsRelatedField()
    compliance_assessments = FieldsRelatedField(many=True)
    perimeters = FieldsRelatedField(many=True)
    entities = FieldsRelatedField(many=True)
    frameworks = FieldsRelatedField(many=True)

    class Meta:
        model = Campaign
        fields = "__all__"


class CampaignWriteSerializer(BaseModelSerializer):
    def validate_selected_implementation_groups(self, value):
        """Launch reads `framework` and `value` off each entry with bare subscripts,
        and the field is free-form JSON: a malformed entry would 500 there."""
        if not value:
            return value
        if not isinstance(value, list) or any(
            not isinstance(entry, dict)
            or "framework" not in entry
            or "value" not in entry
            for entry in value
        ):
            raise serializers.ValidationError(
                "Each entry must be an object carrying `framework` and `value`."
            )
        return value

    def validate_perimeters(self, value):
        """An internal campaign creates its audits in the folder of each perimeter,
        and an audit only gets into a third-party workspace through an entity
        assessment."""
        if any(
            perimeter.folder.content_type == Folder.ContentType.ENCLAVE
            for perimeter in value
        ):
            raise serializers.ValidationError("auditCannotEnterThirdPartyWorkspace")
        return value

    class Meta:
        model = Campaign
        fields = "__all__"

    def create(self, validated_data: Any):
        return super().create(validated_data)
