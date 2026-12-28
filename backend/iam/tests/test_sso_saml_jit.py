from unittest.mock import MagicMock, patch

import pytest
from django.http import HttpRequest
from django.test import Client
from django.urls import reverse

from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import IdPGroup, User, UserGroup

GIVENNAME_URI = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname"
SURNAME_URI = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname"
EMAIL_URI = "test-email-uri"
GROUPS_URI = "groups"
NAMEID_EMAIL = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
NAMEID_UNSPECIFIED = "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified"
NAMEID_PERSISTENT = "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent"


def _set_feature_flag(name, value):
    settings, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS,
        defaults={"value": {}},
    )
    settings.value = {**(settings.value or {}), name: value}
    settings.save(update_fields=["value"])
    clear_feature_flags_cache()


def _make_sso_settings(
    jit_provisioning_enabled=False, default_user_groups=None, advanced=None
):
    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.SSO,
        defaults={
            "value": {
                "is_enabled": True,
                "provider": "saml",
                "provider_id": "test-saml",
                "name": "Test SAML",
                "client_id": "client-id",
                "jit_provisioning_enabled": jit_provisioning_enabled,
                "default_user_groups": default_user_groups or [],
                "settings": {
                    "attribute_mapping": {"email": [EMAIL_URI], "groups": [GROUPS_URI]},
                    "advanced": {
                        "reject_idp_initiated_sso": False,
                        **(advanced or {}),
                    },
                },
            }
        },
    )


def _make_mock_auth(nameid, attributes=None, nameid_format=NAMEID_EMAIL):
    attrs = attributes or {}
    auth = MagicMock()
    auth.process_response.return_value = None
    auth.get_errors.return_value = []
    auth.is_authenticated.return_value = True
    auth.get_last_response_in_response_to.return_value = None
    auth.get_nameid.return_value = nameid
    auth.get_nameid_format.return_value = nameid_format
    auth.get_attribute.side_effect = lambda uri: attrs.get(uri, [])
    return auth


def _make_mock_provider(app):
    provider = MagicMock()
    provider.app = app
    login = MagicMock()
    login.state = {}
    provider.sociallogin_from_response.return_value = login
    return provider


def _call_finish_acs(auth, sso_settings=None):
    from iam.sso.models import SSOSettings

    app = sso_settings or SSOSettings.objects.get()
    provider = _make_mock_provider(app)

    session_instance = MagicMock()
    session_instance.store = {"request": "dummy"}

    with (
        patch("iam.sso.saml.views.FinishACSView.get_provider", return_value=provider),
        patch("iam.sso.saml.views.build_auth", return_value=auth),
        patch("iam.sso.saml.views.LoginSession", return_value=session_instance),
        patch(
            "iam.sso.saml.views.httpkit.deserialize_request",
            return_value=HttpRequest(),
        ),
        patch("iam.sso.saml.views.pre_social_login"),
        patch("iam.sso.saml.views.record_authentication"),
        patch("iam.sso.saml.views.stash_saml_slo_state"),
    ):
        client = Client()
        url = reverse("saml_finish_acs", kwargs={"organization_slug": "default"})
        return client.get(url)


@pytest.mark.django_db
class TestSAMLNameIdFormat:
    @pytest.mark.parametrize("nameid_format", [NAMEID_UNSPECIFIED, NAMEID_PERSISTENT])
    def test_non_email_nameid_does_not_match_a_local_account(self, nameid_format):
        User.objects.create_user(email="admin@company.com", password="pw")
        _make_sso_settings()
        # the IdP lets users pick their username, and one picked an email
        auth = _make_mock_auth(
            nameid="admin@company.com",
            attributes={EMAIL_URI: ["mallory@example.com"]},
            nameid_format=nameid_format,
        )

        response = _call_finish_acs(auth)

        assert "error" in response.url

    def test_unspecified_nameid_matches_when_trusted(self):
        User.objects.create_user(email="alice@example.com", password="pw")
        _make_sso_settings(advanced={"trust_name_id_as_email": True})
        auth = _make_mock_auth(
            nameid="alice@example.com", nameid_format=NAMEID_UNSPECIFIED
        )

        response = _call_finish_acs(auth)

        assert "error" not in response.url

    def test_persistent_nameid_matches_when_trusted(self):
        # ADFS and Entra setups that put the email in a persistent NameID
        User.objects.create_user(email="alice@example.com", password="pw")
        _make_sso_settings(advanced={"trust_name_id_as_email": True})
        auth = _make_mock_auth(
            nameid="alice@example.com", nameid_format=NAMEID_PERSISTENT
        )

        response = _call_finish_acs(auth)

        assert "error" not in response.url

    def test_email_attribute_still_logs_in_with_an_opaque_nameid(self):
        User.objects.create_user(email="alice@example.com", password="pw")
        _make_sso_settings()
        auth = _make_mock_auth(
            nameid="a1b2c3",
            attributes={EMAIL_URI: ["alice@example.com"]},
            nameid_format=NAMEID_PERSISTENT,
        )

        response = _call_finish_acs(auth)

        assert "error" not in response.url


@pytest.mark.django_db
class TestSAMLMainBehavior:
    def test_existing_user_is_matched_by_nameid(self):
        User.objects.create_user(email="alice@example.com", password="pw")
        _make_sso_settings()
        auth = _make_mock_auth(nameid="alice@example.com")

        response = _call_finish_acs(auth)

        assert response.status_code == 302
        assert "error" not in response.url

    def test_existing_user_name_is_synced_from_idp_claims_every_login(self):
        user = User.objects.create_user(
            email="alice@example.com",
            password="pw",
            first_name="Stale",
            last_name="Name",
        )
        _make_sso_settings()
        auth = _make_mock_auth(
            nameid="alice@example.com",
            attributes={GIVENNAME_URI: ["Alice"], SURNAME_URI: ["Wonderland"]},
        )

        _call_finish_acs(auth)

        user.refresh_from_db()
        assert user.first_name == "Alice"
        assert user.last_name == "Wonderland"

    def test_unknown_user_without_jit_is_rejected(self):
        _make_sso_settings(jit_provisioning_enabled=False)
        auth = _make_mock_auth(
            nameid="ghost@example.com",
            attributes={EMAIL_URI: ["ghost@example.com"]},
        )

        response = _call_finish_acs(auth)

        assert response.status_code == 302
        assert "error" in response.url
        assert not User.objects.filter(email="ghost@example.com").exists()

    def test_name_sync_does_not_overwrite_when_idp_sends_no_name(self):
        user = User.objects.create_user(
            email="alice@example.com",
            password="pw",
            first_name="Keep",
            last_name="Me",
        )
        _make_sso_settings()
        auth = _make_mock_auth(nameid="alice@example.com", attributes={})

        _call_finish_acs(auth)

        user.refresh_from_db()
        assert user.first_name == "Keep"
        assert user.last_name == "Me"


@pytest.mark.django_db
class TestSAMLJitProvisioning:
    def test_jit_creates_user_via_email_fallback(self):
        group = UserGroup.objects.create(name="Analysts")
        _make_sso_settings(
            jit_provisioning_enabled=True, default_user_groups=[str(group.id)]
        )
        _set_feature_flag("jit_provisioning", True)
        auth = _make_mock_auth(
            nameid="unmatched-nameid",
            attributes={
                EMAIL_URI: ["new.saml.user@example.com"],
                GIVENNAME_URI: ["New"],
                SURNAME_URI: ["User"],
            },
        )

        response = _call_finish_acs(auth)

        assert response.status_code == 302
        assert "error" not in response.url
        user = User.objects.get(email="new.saml.user@example.com")
        assert user.is_jit_provisioned is True
        assert user.first_name == "New"
        assert user.last_name == "User"
        assert list(user.user_groups.all()) == [group]

    @pytest.mark.parametrize("default", [True, False])
    def test_jit_user_gets_the_default_pat_setting(self, default):
        general, _ = GlobalSettings.objects.get_or_create(name="general")
        general.value = {**(general.value or {}), "default_can_use_pat": default}
        general.save()
        _make_sso_settings(jit_provisioning_enabled=True)
        _set_feature_flag("jit_provisioning", True)
        auth = _make_mock_auth(
            nameid="unmatched-nameid",
            attributes={EMAIL_URI: ["new.saml.user@example.com"]},
        )

        _call_finish_acs(auth)

        user = User.objects.get(email="new.saml.user@example.com")
        assert user.can_use_pat is default

    def test_jit_creation_syncs_idp_groups_with_sso_source(self):
        _make_sso_settings(jit_provisioning_enabled=True)
        _set_feature_flag("jit_provisioning", True)
        auth = _make_mock_auth(
            nameid="unmatched-nameid",
            attributes={
                EMAIL_URI: ["new.saml.user@example.com"],
                GROUPS_URI: ["Engineering"],
            },
        )

        _call_finish_acs(auth)

        user = User.objects.get(email="new.saml.user@example.com")
        idp_group = IdPGroup.objects.get(name="Engineering")
        assert idp_group.source == IdPGroup.Source.SSO
        assert list(user.idp_groups.all()) == [idp_group]

    def test_jit_flag_off_leaves_unknown_user_rejected_even_if_per_provider_enabled(
        self,
    ):
        _make_sso_settings(jit_provisioning_enabled=True)
        _set_feature_flag("jit_provisioning", False)
        auth = _make_mock_auth(
            nameid="unmatched-nameid",
            attributes={EMAIL_URI: ["new.saml.user@example.com"]},
        )

        response = _call_finish_acs(auth)

        assert response.status_code == 302
        assert "error" in response.url
        assert not User.objects.filter(email="new.saml.user@example.com").exists()
