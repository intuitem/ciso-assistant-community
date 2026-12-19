import pytest
from django.urls import reverse
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.startup import startup
from global_settings.models import GlobalSettings
from iam.models import User, UserGroup


@pytest.fixture
def admin_client():
    startup(sender=None, **{})
    admin = User.objects.create_superuser("admin@saml-keys-tests.com")
    admin_group = UserGroup.objects.get(name="BI-UG-ADM")
    admin.folder = admin_group.folder
    admin.save()
    admin_group.user_set.add(admin)
    client = APIClient()
    token = AuthToken.objects.create(user=admin)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token[1]}")
    return client


@pytest.mark.django_db
def test_key_generation_only_changes_the_key_pair(admin_client):
    # The view saves the whole SSO value: everything but the two keys must come
    # back out as it went in.
    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.SSO,
        defaults={
            "value": {
                "is_enabled": True,
                "auto_login": True,
                "provider": "saml",
                "client_id": "org",
                "settings": {
                    "idp": {"entity_id": "https://idp.example.com"},
                    "advanced": {"authn_request_signed": True},
                },
            }
        },
    )

    response = admin_client.post(
        reverse("generate_saml_keys", kwargs={"organization_slug": "org"})
    )
    assert response.status_code == 201, response.content

    value = GlobalSettings.objects.get(name=GlobalSettings.Names.SSO).value
    advanced = value["settings"]["advanced"]
    assert advanced.pop("private_key").startswith("-----BEGIN PRIVATE KEY-----")
    assert advanced.pop("x509cert") == response.json()["cert"]
    assert value == {
        "is_enabled": True,
        "auto_login": True,
        "provider": "saml",
        "client_id": "org",
        "settings": {
            "idp": {"entity_id": "https://idp.example.com"},
            "advanced": {"authn_request_signed": True},
        },
    }
