"""**Enforce MFA** holds on the API, not only in the web pages."""

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added
from allauth.mfa.totp.internal.auth import (
    format_hotp_value,
    hotp_value,
    yield_hotp_counters_from_time,
)
from allauth.socialaccount.models import SocialAccount
from knox.models import AuthToken
from rest_framework.test import APIClient

from global_settings.models import GlobalSettings
from iam.models import PersonalAccessToken, User

pytestmark = pytest.mark.django_db

DATA = "/api/risk-assessments/"
PASSWORD = "a-long-Passw0rd"


@pytest.fixture(autouse=True)
def enforced():
    GlobalSettings.objects.update_or_create(
        name="general", defaults={"value": {"enforce_mfa": True}}
    )


@pytest.fixture
def user():
    user = User.objects.create(email="mfa@example.com")
    user.set_password(PASSWORD)
    user.save()
    return user


def client_for(user, personal=False):
    auth_token, raw = AuthToken.objects.create(user=user)
    if personal:
        PersonalAccessToken.objects.create(name="script", auth_token=auth_token)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
    return client


def enrol(user):
    Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={})


def test_a_password_login_gives_no_data_until_mfa_is_set_up(user):
    login = APIClient().post(
        "/api/_allauth/app/v1/auth/login",
        {"email": user.email, "password": PASSWORD},
        format="json",
    )
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {login.json()['meta']['access_token']}"
    )

    refused = client.get(DATA)
    # Not 401: the frontend would sign the user out.
    assert refused.status_code == 403
    assert refused.json()["detail"] == "mfaSetupRequired"

    enrol(user)
    assert client.get(DATA).status_code == 200


def test_the_setup_page_keeps_working(user):
    client = client_for(user)
    for url in (
        "/api/iam/current-user/",
        "/api/settings/general/object/",
        "/api/settings/general/default-language/",
        "/api/settings/feature-flags/effective/",
        "/api/settings/sso/info/",
        "/api/csrf/",
    ):
        assert client.get(url).status_code == 200, url
    session = client.post("/api/iam/session-token/")
    assert session.status_code == 200
    # Enrolment goes through allauth, with that session.
    totp = APIClient().get(
        "/api/_allauth/app/v1/account/authenticators/totp",
        HTTP_X_SESSION_TOKEN=session.json()["token"],
    )
    assert totp.json()["meta"]["secret"]
    assert client.post("/api/iam/revoke-sessions/").status_code == 200
    assert client.post("/api/iam/logout/").status_code in (200, 204)


def test_an_allowed_endpoint_is_allowed_for_its_methods_only(user):
    client = client_for(user)
    assert client.put("/api/settings/general/object/", {}).status_code == 403


def test_a_personal_access_token_works_but_cannot_be_created(user):
    assert client_for(user, personal=True).get(DATA).status_code == 200
    for personal in (False, True):
        created = client_for(user, personal=personal).post(
            "/api/iam/auth-tokens/", {"name": "new"}
        )
        assert created.status_code == 403
    assert not PersonalAccessToken.objects.filter(name="new").exists()


@pytest.mark.parametrize("exempt", ["superuser", "sso", "setting_off"])
def test_who_is_exempt(user, exempt):
    if exempt == "superuser":
        User.objects.filter(pk=user.pk).update(is_superuser=True)
    elif exempt == "sso":
        SocialAccount.objects.create(user=user, provider="saml", uid="x")
    else:
        GlobalSettings.objects.filter(name="general").update(value={})
    assert client_for(user).get(DATA).status_code == 200


@pytest.mark.parametrize("own_token_sent", [True, False])
def test_enrolling_ends_the_logins_made_without_mfa(
    user, own_token_sent, django_capture_on_commit_callbacks
):
    older, script = client_for(user), client_for(user, personal=True)
    login = (
        APIClient()
        .post(
            "/api/_allauth/app/v1/auth/login",
            {"email": user.email, "password": PASSWORD},
            format="json",
        )
        .json()["meta"]
    )
    own = APIClient()
    own.credentials(HTTP_AUTHORIZATION=f"Token {login['access_token']}")
    enrolling = APIClient()
    headers = {"HTTP_X_SESSION_TOKEN": login["session_token"]}
    if own_token_sent:
        headers["HTTP_AUTHORIZATION"] = f"Token {login['access_token']}"
    enrolling.credentials(**headers)

    enrolling.post(
        "/api/_allauth/app/v1/auth/reauthenticate",
        {"password": PASSWORD},
        format="json",
    )
    url = "/api/_allauth/app/v1/account/authenticators/totp"
    secret = enrolling.get(url).json()["meta"]["secret"]
    code = format_hotp_value(hotp_value(secret, next(yield_hotp_counters_from_time())))
    with django_capture_on_commit_callbacks(execute=True):
        with_factor = enrolling.post(url, {"code": code}, format="json")
    assert with_factor.status_code == 200, with_factor.json()

    assert older.get(DATA).status_code == 401
    assert own.get(DATA).status_code == (200 if own_token_sent else 401)
    assert script.get(DATA).status_code == 200


def test_another_factor_keeps_the_other_logins(user, rf):
    enrol(user)
    client = client_for(user)
    key = Authenticator.objects.create(
        user=user, type=Authenticator.Type.WEBAUTHN, data={}
    )
    authenticator_added.send(
        sender=Authenticator, request=rf.post("/"), user=user, authenticator=key
    )
    assert client.get(DATA).status_code == 200
