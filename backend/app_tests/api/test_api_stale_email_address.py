"""A user's email change must not leave allauth's EmailAddress on the former
address: SSO email authentication finds users by those rows, so whoever holds
the former address next would be logged into this account."""

from importlib import import_module

import pytest
from allauth.account.models import EmailAddress
from allauth.core import context
from allauth.socialaccount.adapter import get_adapter
from allauth.socialaccount.internal.flows import login as flows
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.apps import apps
from django.contrib.auth.middleware import AuthenticationMiddleware
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import ValidationError
from django.test import RequestFactory

from global_settings.models import GlobalSettings
from iam.models import User
from iam.scim.views import _save_user_or_scim_error

OLD = "alice@tests.com"
NEW = "alice.new@tests.com"


def _sso(jit=False):
    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.SSO,
        defaults={
            "value": {
                "is_enabled": True,
                "provider": "openid_connect",
                "provider_id": "oidc",
                "name": "IdP",
                "client_id": "client-id",
                "jit_provisioning_enabled": jit,
                "settings": {"server_url": "https://idp.example.test"},
            }
        },
    )
    flags, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS, defaults={"value": {}}
    )
    flags.value = {**(flags.value or {}), "jit_provisioning": jit}
    flags.save(update_fields=["value"])
    from global_settings.utils import clear_feature_flags_cache

    clear_feature_flags_cache()


def _sso_login(email, subject):
    """Run allauth's whole login flow for an IdP identity; returns who is logged in."""
    request = RequestFactory().get("/")
    SessionMiddleware(lambda r: None).process_request(request)
    request.session.save()
    AuthenticationMiddleware(lambda r: None).process_request(request)
    MessageMiddleware(lambda r: None).process_request(request)
    with context.request_context(request):
        provider = get_adapter().get_provider(request, "oidc")
        sociallogin = SocialLogin(
            account=SocialAccount(
                provider=provider.sub_id,
                uid=subject,
                extra_data={"email": email, "email_verified": True, "sub": subject},
            ),
            provider=provider,
            user=User(email=email),
            email_addresses=[EmailAddress(email=email, verified=True, primary=True)],
        )
        sociallogin.state = {"process": "login"}
        try:
            flows.complete_login(request, sociallogin)
        except ValidationError:
            pass  # a refusal: the SSO views turn it into an error redirect
    return request.user if request.user.is_authenticated else None


def _addresses(user):
    return list(
        EmailAddress.objects.filter(user=user).values_list(
            "email", "primary", "verified"
        )
    )


@pytest.fixture
def alice(app_config):
    return User.objects.create_user(email=OLD)


@pytest.mark.django_db
class TestEmailChange:
    def test_ui_rename_moves_the_email_address(self, authenticated_client, alice):
        response = authenticated_client.patch(
            f"/api/users/{alice.id}/", {"email": NEW}, format="json"
        )

        assert response.status_code == 200
        assert _addresses(alice) == [(NEW, True, True)]

    def test_save_with_other_update_fields_leaves_addresses_alone(self, alice):
        alice.first_name = "Alice"
        alice.save(update_fields=["first_name"])

        assert _addresses(alice) == [(OLD, True, True)]

    def test_another_users_stale_row_on_the_new_email_is_dropped(self, alice):
        bob = User.objects.create_user(email="bob@tests.com")
        EmailAddress.objects.filter(user=bob).update(email=NEW)

        alice.email = NEW
        alice.save()

        assert _addresses(alice) == [(NEW, True, True)]
        assert _addresses(bob) == []

    def test_case_variant_of_another_users_email_is_refused(
        self, authenticated_client, alice
    ):
        bob = User.objects.create_user(email="bob@tests.com")

        response = authenticated_client.patch(
            f"/api/users/{bob.id}/", {"email": "Alice@tests.com"}, format="json"
        )

        assert response.status_code == 400
        assert "email" in response.json()
        assert _addresses(alice) == [(OLD, True, True)]

    def test_changing_only_the_case_of_ones_own_email_is_allowed(
        self, authenticated_client, alice
    ):
        response = authenticated_client.patch(
            f"/api/users/{alice.id}/", {"email": "Alice@tests.com"}, format="json"
        )

        assert response.status_code == 200
        assert _addresses(alice) == [(OLD, True, True)]

    def test_scim_rename_to_a_case_variant_is_refused(self, app_config):
        carol = User.objects.create_user(email="Carol@tests.com")
        bob = User.objects.create_user(email="bob@tests.com")
        bob.email = "carol@tests.com"

        response = _save_user_or_scim_error(bob)

        assert response.status_code == 409
        assert _addresses(carol) == [("Carol@tests.com", True, True)]

    def test_rows_differing_by_case_keep_the_primary_one(self, alice):
        EmailAddress.objects.filter(user=alice).delete()
        EmailAddress.objects.bulk_create(
            [
                EmailAddress(user=alice, email="Alice.New@tests.com"),
                EmailAddress(user=alice, email=NEW, verified=True, primary=True),
            ]
        )

        alice.email = NEW
        alice.save()

        assert (NEW, True, True) in _addresses(alice)


@pytest.mark.django_db
class TestSSOAfterRename:
    def test_former_address_does_not_log_into_the_account(
        self, authenticated_client, alice
    ):
        _sso(jit=False)
        authenticated_client.patch(
            f"/api/users/{alice.id}/", {"email": NEW}, format="json"
        )

        assert _sso_login(OLD, "someone-else") is None
        assert not SocialAccount.objects.filter(user=alice).exists()

    def test_former_address_gets_its_own_account_with_jit(
        self, authenticated_client, alice
    ):
        _sso(jit=True)
        authenticated_client.patch(
            f"/api/users/{alice.id}/", {"email": NEW}, format="json"
        )

        newcomer = _sso_login(OLD, "someone-else")

        assert newcomer is not None and newcomer.pk != alice.pk
        assert newcomer.email == OLD

    def test_current_address_still_logs_in(self, authenticated_client, alice):
        _sso(jit=False)
        authenticated_client.patch(
            f"/api/users/{alice.id}/", {"email": NEW}, format="json"
        )

        logged_in = _sso_login(NEW, "alice-subject")

        assert logged_in is not None and logged_in.pk == alice.pk

    @pytest.mark.parametrize("jit", [False, True])
    def test_linked_user_renamed_before_the_idp_still_logs_in(self, alice, jit):
        _sso(jit=jit)
        _sso_login(OLD, "alice-subject")
        alice.refresh_from_db()
        alice.email = NEW
        alice.save()

        logged_in = _sso_login(OLD, "alice-subject")

        assert logged_in is not None and logged_in.pk == alice.pk
        assert SocialAccount.objects.get(uid="alice-subject").user == alice
        assert not User.objects.filter(email=OLD).exists()


@pytest.mark.django_db
def test_migration_repairs_stale_rows(app_config):
    alice = User.objects.create_user(email=OLD)
    bob = User.objects.create_user(email="bob@tests.com")
    # As left by a rename made before the fix.
    User.objects.filter(pk=alice.pk).update(email=NEW)
    alice.refresh_from_db()

    migration = import_module("iam.migrations.0039_sync_stale_email_addresses")
    migration.sync_stale_email_addresses(apps, None)

    assert _addresses(alice) == [(NEW, True, True)]
    assert _addresses(bob) == [("bob@tests.com", True, True)]


@pytest.mark.django_db
def test_migration_promotes_the_current_row_and_drops_links(app_config):
    alice = User.objects.create_user(email=OLD)
    bob = User.objects.create_user(email="bob@tests.com")
    User.objects.filter(pk=alice.pk).update(email=NEW)
    EmailAddress.objects.create(user=alice, email=NEW, verified=False, primary=False)
    SocialAccount.objects.create(user=alice, provider="oidc", uid="someone-else")
    SocialAccount.objects.create(user=bob, provider="oidc", uid="bob-subject")

    migration = import_module("iam.migrations.0039_sync_stale_email_addresses")
    migration.sync_stale_email_addresses(apps, None)

    assert _addresses(alice) == [(NEW, True, True)]
    assert list(SocialAccount.objects.values_list("uid", flat=True)) == ["bob-subject"]


@pytest.mark.django_db
def test_migration_leaves_an_address_another_user_holds(app_config):
    alice = User.objects.create_user(email=OLD)
    bob = User.objects.create_user(email="bob@tests.com")
    User.objects.filter(pk=alice.pk).update(email=NEW)
    User.objects.filter(pk=bob.pk).update(email=NEW.upper())
    EmailAddress.objects.filter(user=bob).update(email=NEW)

    migration = import_module("iam.migrations.0039_sync_stale_email_addresses")
    migration.sync_stale_email_addresses(apps, None)

    assert _addresses(alice) == []
    assert _addresses(bob) == [(NEW, True, True)]
