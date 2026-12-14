import pytest
from rest_framework.fields import empty

from global_settings.models import GlobalSettings
from iam.sso.models import SSOSettings
from iam.sso.serializers import SSOSettingsWriteSerializer


def test_no_write_field_declares_a_default():
    # A default turns an omitted field into an explicit value and defeats the
    # "omitted keeps stored" contract implemented in update().
    offenders = [
        name
        for name, field in SSOSettingsWriteSerializer().fields.items()
        if field.default is not empty
    ]
    assert offenders == []


@pytest.mark.django_db
def test_update_omitting_flags_keeps_stored_values():
    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.SSO,
        defaults={
            "value": {
                "is_enabled": True,
                "slo_enabled": True,
                "provider": "openid_connect",
                "client_id": "cid",
                "settings": {
                    "trust_email_without_verified_claim": True,
                    "oauth_pkce_enabled": True,
                    "advanced": {},
                },
            }
        },
    )
    serializer = SSOSettingsWriteSerializer(
        SSOSettings.objects.get(), data={"force_sso": True}
    )
    assert serializer.is_valid(), serializer.errors
    serializer.save()

    value = GlobalSettings.objects.get(name=GlobalSettings.Names.SSO).value
    assert value["slo_enabled"] is True
    assert value["settings"]["trust_email_without_verified_claim"] is True
    assert value["settings"]["oauth_pkce_enabled"] is True


@pytest.mark.django_db
def test_forcing_sso_keeps_auth_hash_of_already_unusable_passwords():
    # allauth's OIDC provider revokes OAuth tokens when this hash changes
    from django.contrib.auth.hashers import make_password
    from rest_framework.test import APIClient

    from core.startup import startup
    from iam.models import User, UserGroup

    startup(sender=None)
    admin = User.objects.create_superuser("admin@tests.com")
    admin_group = UserGroup.objects.get(name="BI-UG-ADM")
    admin.folder = admin_group.folder
    admin.save()
    admin_group.user_set.add(admin)
    sso_user = User.objects.create_user(email="sso@tests.com", password=None)
    local_user = User.objects.create_user(email="local@tests.com")
    User.objects.filter(pk=local_user.pk).update(password=make_password("x-Y-z-123!"))
    auth_hash = User.objects.get(pk=sso_user.pk).get_session_auth_hash()

    client = APIClient()
    client.force_authenticate(admin)
    response = client.put(
        "/api/settings/sso/",
        {"is_enabled": True, "force_sso": True},
        format="json",
    )
    assert response.status_code == 200, response.content

    assert User.objects.get(pk=sso_user.pk).get_session_auth_hash() == auth_hash
    assert not User.objects.get(pk=local_user.pk).has_usable_password()


@pytest.mark.django_db
def test_server_url_trailing_slash_is_stripped():
    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.SSO,
        defaults={"value": {"settings": {"advanced": {}}}},
    )
    serializer = SSOSettingsWriteSerializer(
        SSOSettings.objects.get(),
        data={"server_url": "https://idp.example.com/application/o/app/"},
    )
    assert serializer.is_valid(), serializer.errors
    serializer.save()

    value = GlobalSettings.objects.get(name=GlobalSettings.Names.SSO).value
    assert (
        value["settings"]["server_url"] == "https://idp.example.com/application/o/app"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://idp.example.com/.well-known/openid-configuration",
        "https://idp.example.com/.well-known/openid-configuration/",
    ],
)
def test_full_discovery_url_is_left_unchanged(url):
    assert SSOSettingsWriteSerializer().validate_server_url(url) == url
