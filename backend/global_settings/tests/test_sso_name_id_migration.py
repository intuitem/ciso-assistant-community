import importlib

import pytest
from django.apps import apps

from global_settings.models import GlobalSettings

migration = importlib.import_module(
    "global_settings.migrations.0012_sso_trust_name_id_as_email"
)


def _sso(value):
    GlobalSettings.objects.update_or_create(name="sso", defaults={"value": value})


def _advanced():
    return GlobalSettings.objects.get(name="sso").value["settings"].get("advanced", {})


@pytest.mark.django_db
def test_existing_saml_configuration_keeps_trusting_the_name_id():
    _sso({"provider": "saml", "settings": {"advanced": {"authn_request_signed": True}}})

    migration.trust_existing_saml_configurations(apps, None)

    assert _advanced() == {"authn_request_signed": True, "trust_name_id_as_email": True}


@pytest.mark.django_db
def test_an_explicit_choice_is_kept():
    _sso(
        {
            "provider": "saml",
            "settings": {"advanced": {"trust_name_id_as_email": False}},
        }
    )

    migration.trust_existing_saml_configurations(apps, None)

    assert _advanced() == {"trust_name_id_as_email": False}


@pytest.mark.django_db
def test_oidc_configuration_is_untouched():
    _sso({"provider": "openid_connect", "settings": {"server_url": "https://idp"}})

    migration.trust_existing_saml_configurations(apps, None)

    assert _advanced() == {}
