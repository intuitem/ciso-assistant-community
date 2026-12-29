"""Security regression tests for SCIM 2.0 provisioning and IdP-group inheritance.

These pin the invariants added to harden the feature for release:
  * SCIM only reads/mutates the accounts it provisioned (is_scim_managed),
    and never adopts or rewrites an administrator / local-login account.
  * Only SCIM-managed users can be pulled into an IdP group, so a locally
    managed admin can never inherit admin via a SCIM membership push.
  * SCIM cannot deactivate the last active administrator.
  * IdP-group role inheritance is gated behind the idp_groups feature flag.
"""

import json

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from global_settings import utils as ff_utils
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache

from iam.models import IdPGroup, SCIMToken, User, UserGroup

USERS_URL = "/api/scim/v2/Users"
GROUPS_URL = "/api/scim/v2/Groups"


@pytest.fixture(autouse=True)
def _enterprise_flags(monkeypatch):
    """idp_groups is enterprise-only (declared on the EE FeatureFlagsSerializer,
    hence unsupported on CE); these tests exercise the EE-gated behavior from
    the CE test bed."""
    supported = ff_utils.get_supported_feature_flags() | {"idp_groups"}
    monkeypatch.setattr(ff_utils, "get_supported_feature_flags", lambda: supported)


def _set_idp_groups_flag(enabled: bool):
    ff, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS
    )
    ff.value = {**(ff.value or {}), "idp_groups": enabled}
    ff.save()
    # Direct ORM write: bypasses the serializer, the single invalidation point.
    clear_feature_flags_cache()


@pytest.fixture
def enable_idp_groups(app_config):
    _set_idp_groups_flag(True)


def _scim_client():
    """A client authenticated with a genuine SCIM bearer token (Knox token
    wrapped in a SCIMToken). The owner is a non-admin so it does not affect
    admin-count assertions."""
    owner = User.objects.create_user("scim-bot@tests.com")
    instance, token = AuthToken.objects.create(user=owner)
    SCIMToken.objects.create(auth_token=instance, name="test")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def _scim_user(email, external_id):
    # create_user only persists a whitelist of fields, so set the SCIM markers
    # explicitly. is_scim_managed is what marks the account as SCIM-owned;
    # external_id is optional (RFC 7643) and kept here for realism.
    user = User.objects.create_user(email)
    user.scim_external_id = external_id
    user.is_scim_managed = True
    user.save(update_fields=["scim_external_id", "is_scim_managed"])
    return user


def _admin_group():
    return UserGroup.objects.get(name="BI-UG-ADM")


@pytest.mark.django_db
class TestSCIMAuthentication:
    def test_unauthenticated_is_rejected(self, enable_idp_groups):
        assert APIClient().get(USERS_URL).status_code == 401

    def test_non_scim_token_is_rejected(self, enable_idp_groups):
        # A valid Knox token that is NOT a SCIM token must not reach SCIM.
        user = User.objects.create_user("plain@tests.com")
        _, token = AuthToken.objects.create(user=user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert client.get(USERS_URL).status_code == 403

    def test_flag_off_is_forbidden(self, app_config):
        _set_idp_groups_flag(False)
        assert _scim_client().get(USERS_URL).status_code == 403


@pytest.mark.django_db
class TestSCIMOwnershipInvariant:
    def test_list_returns_only_scim_managed_users(self, enable_idp_groups):
        _scim_user("provisioned@tests.com", "ext-1")
        User.objects.create_user("local@tests.com")  # not SCIM
        resp = _scim_client().get(USERS_URL)
        assert resp.status_code == 200
        emails = {r["userName"] for r in json.loads(resp.content)["Resources"]}
        assert emails == {"provisioned@tests.com"}

    def test_provisioning_without_external_id_stays_manageable(self, enable_idp_groups):
        # externalId is optional (RFC 7643 §3.1). A user provisioned without one
        # must still be SCIM-managed: listed, retrievable and PATCH/DELETE-able.
        client = _scim_client()
        created = client.post(
            USERS_URL,
            data={"userName": "noext@tests.com", "active": True},
            format="json",
        )
        assert created.status_code == 201
        uid = json.loads(created.content)["id"]

        user = User.objects.get(email="noext@tests.com")
        assert user.scim_external_id is None
        assert user.is_scim_managed is True

        # listed
        listed = json.loads(client.get(USERS_URL).content)["Resources"]
        assert "noext@tests.com" in {r["userName"] for r in listed}

        # retrievable + PATCH-addressable (not a 404)
        assert client.get(f"{USERS_URL}/{uid}").status_code == 200
        patched = client.patch(
            f"{USERS_URL}/{uid}",
            data={"Operations": [{"op": "replace", "path": "active", "value": False}]},
            format="json",
        )
        assert patched.status_code == 200
        user.refresh_from_db()
        assert user.is_active is False

        # DELETE-addressable
        assert client.delete(f"{USERS_URL}/{uid}").status_code == 204

    @pytest.mark.parametrize("default", [True, False])
    def test_created_user_gets_the_default_pat_setting(
        self, enable_idp_groups, default
    ):
        general, _ = GlobalSettings.objects.get_or_create(name="general")
        general.value = {**(general.value or {}), "default_can_use_pat": default}
        general.save()
        resp = _scim_client().post(
            USERS_URL, data={"userName": "pushed@tests.com"}, format="json"
        )
        assert resp.status_code == 201
        assert User.objects.get(email="pushed@tests.com").can_use_pat is default

    def test_create_refuses_to_adopt_an_admin(self, enable_idp_groups):
        admin = User.objects.create_user("boss@tests.com")
        _admin_group().user_set.add(admin)
        resp = _scim_client().post(
            USERS_URL,
            data={"userName": "boss@tests.com", "active": False},
            format="json",
        )
        assert resp.status_code == 409
        admin.refresh_from_db()
        assert admin.is_active is True
        assert admin.scim_external_id is None

    def test_create_refuses_to_adopt_a_local_login_account(self, enable_idp_groups):
        User.objects.create_user("keeplocal@tests.com", keep_local_login=True)
        resp = _scim_client().post(
            USERS_URL, data={"userName": "keeplocal@tests.com"}, format="json"
        )
        assert resp.status_code == 409

    def test_create_adopts_a_plain_local_account(self, enable_idp_groups):
        User.objects.create_user("joiner@tests.com")
        resp = _scim_client().post(
            USERS_URL,
            data={"userName": "joiner@tests.com", "externalId": "ext-99"},
            format="json",
        )
        assert resp.status_code == 200
        adopted = User.objects.get(email="joiner@tests.com")
        assert adopted.is_scim_managed is True
        assert adopted.scim_external_id == "ext-99"

    def test_adopted_account_can_have_its_email_changed_by_scim(
        self, enable_idp_groups
    ):
        """SCIM may freely redirect an adopted account's email — on the same
        request or a later one — because is_local closes the actual
        exploitation surface (local login / password-reset) regardless."""
        User.objects.create_user("joiner2@tests.com")
        client = _scim_client()
        first = client.post(
            USERS_URL,
            data={
                "userName": "joiner2@tests.com",
                "emails": [{"value": "new-address@tests.com", "primary": True}],
            },
            format="json",
        )
        assert first.status_code == 200
        user = User.objects.get(id=json.loads(first.content)["id"])
        assert user.email == "new-address@tests.com"

    def test_adopted_account_loses_local_login_regardless_of_email_changes(
        self, enable_idp_groups
    ):
        """The real security boundary: once is_scim_managed, is_local is
        False (unless keep_local_login), so no email SCIM puts on the
        account ever re-opens local password login or password-reset."""
        User.objects.create_user("joiner3@tests.com")
        resp = _scim_client().post(
            USERS_URL,
            data={
                "userName": "joiner3@tests.com",
                "emails": [{"value": "attacker@evil.test", "primary": True}],
            },
            format="json",
        )
        assert resp.status_code == 200
        user = User.objects.get(id=json.loads(resp.content)["id"])
        assert user.email == "attacker@evil.test"
        assert user.is_local is False

    def test_cannot_patch_a_non_scim_user(self, enable_idp_groups):
        local = User.objects.create_user("local@tests.com")
        resp = _scim_client().patch(
            f"{USERS_URL}/{local.id}",
            data={"Operations": [{"op": "replace", "path": "active", "value": False}]},
            format="json",
        )
        assert resp.status_code == 404
        local.refresh_from_db()
        assert local.is_active is True


@pytest.mark.django_db
class TestSCIMGroupMembershipEscalation:
    def test_non_scim_user_cannot_be_added_to_a_group(self, enable_idp_groups):
        local_admin = User.objects.create_user("victim@tests.com")
        resp = _scim_client().post(
            GROUPS_URL,
            data={
                "displayName": "engineers",
                "members": [{"value": str(local_admin.id)}],
            },
            format="json",
        )
        assert resp.status_code == 201
        idp_group = IdPGroup.objects.get(name="engineers")
        # The locally-managed user is dropped: it never becomes a member.
        assert idp_group.users.count() == 0

    def test_scim_user_inherits_admin_via_mapped_group(self, enable_idp_groups):
        member = _scim_user("eng@tests.com", "ext-eng")
        idp_group = IdPGroup.objects.create(name="admins-idp")
        idp_group.user_groups.add(_admin_group())  # admin maps the group
        resp = _scim_client().patch(
            f"{GROUPS_URL}/{idp_group.id}",
            data={
                "Operations": [
                    {
                        "op": "add",
                        "path": "members",
                        "value": [{"value": str(member.id)}],
                    }
                ]
            },
            format="json",
        )
        assert resp.status_code == 200
        assert idp_group.users.filter(pk=member.pk).exists()
        assert member.is_admin() is True


@pytest.mark.django_db
class TestSCIMLastAdminGuard:
    def test_cannot_deactivate_the_last_admin(self, enable_idp_groups):
        admin = _scim_user("solo-admin@tests.com", "ext-solo")
        _admin_group().user_set.add(admin)
        resp = _scim_client().delete(f"{USERS_URL}/{admin.id}")
        assert resp.status_code == 409
        admin.refresh_from_db()
        assert admin.is_active is True

    def test_can_deactivate_a_non_last_admin(self, enable_idp_groups):
        a = _scim_user("admin-a@tests.com", "ext-a")
        b = _scim_user("admin-b@tests.com", "ext-b")
        _admin_group().user_set.add(a, b)
        resp = _scim_client().delete(f"{USERS_URL}/{a.id}")
        assert resp.status_code == 204
        a.refresh_from_db()
        assert a.is_active is False

    def test_patch_cannot_deactivate_last_admin(self, enable_idp_groups):
        admin = _scim_user("solo-admin@tests.com", "ext-solo")
        _admin_group().user_set.add(admin)
        resp = _scim_client().patch(
            f"{USERS_URL}/{admin.id}",
            data={"Operations": [{"op": "replace", "path": "active", "value": False}]},
            format="json",
        )
        assert resp.status_code == 409
        admin.refresh_from_db()
        assert admin.is_active is True

    def test_put_cannot_deactivate_last_admin(self, enable_idp_groups):
        admin = _scim_user("solo-admin@tests.com", "ext-solo")
        _admin_group().user_set.add(admin)
        resp = _scim_client().put(
            f"{USERS_URL}/{admin.id}",
            data={"userName": "solo-admin@tests.com", "active": False},
            format="json",
        )
        assert resp.status_code == 409
        admin.refresh_from_db()
        assert admin.is_active is True


@pytest.mark.django_db
class TestSCIMDisplayNameValidation:
    """Unit-level tests for _display_name_error, which guards all group
    endpoints against names that won't fit IdPGroup.name."""

    def test_rejects_too_long_name(self, enable_idp_groups):
        from iam.scim.views import _display_name_error

        max_len = IdPGroup._meta.get_field("name").max_length
        assert _display_name_error("x" * max_len) is None
        resp = _display_name_error("x" * (max_len + 1))
        assert resp is not None
        assert resp.status_code == 400

    def test_rejects_non_string(self, enable_idp_groups):
        from iam.scim.views import _display_name_error

        resp = _display_name_error(12345)
        assert resp is not None
        assert resp.status_code == 400

    def test_accepts_none(self, enable_idp_groups):
        from iam.scim.views import _display_name_error

        assert _display_name_error(None) is None


@pytest.mark.django_db
class TestIdPGroupsFlagGating:
    def test_flag_toggle_revokes_inherited_admin(self, app_config):
        _set_idp_groups_flag(True)
        member = _scim_user("inherits@tests.com", "ext-i")
        idp_group = IdPGroup.objects.create(name="admins-idp")
        idp_group.user_groups.add(_admin_group())
        idp_group.users.add(member)
        assert member.is_admin() is True
        assert member in User.get_admin_users()

        _set_idp_groups_flag(False)
        assert member.is_admin() is False
        assert member not in User.get_admin_users()
