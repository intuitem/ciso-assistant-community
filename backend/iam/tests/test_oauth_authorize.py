import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from datetime import timedelta

from allauth.idp.oidc.models import Client, Token
from django.utils import timezone
from django.conf import settings
from knox.models import AuthToken

from global_settings.models import GlobalSettings
from iam.models import ConnectedAppUse, User

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("mcp_on")]

AUTHORIZE_URL = "/api/identity/o/authorize"
REDIRECT_URI = "http://localhost:9999/callback"
ISSUER = settings.CISO_ASSISTANT_URL.rstrip("/") + "/api"


@pytest.fixture
def oauth_client():
    client = Client(name="Test client", type=Client.Type.PUBLIC, skip_consent=True)
    client.set_redirect_uris([REDIRECT_URI])
    client.save()
    return client


@pytest.fixture
def knox_token():
    user = User.objects._create_user(
        email="oauth@example.com",
        password=None,
        mailing=False,
        initial_group=None,
        can_connect_apps=True,
    )
    return AuthToken.objects.create(user=user)[1]


def _params(oauth_client):
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return {
        "response_type": "code",
        "client_id": oauth_client.id,
        "redirect_uri": REDIRECT_URI,
        "scope": "openid",
        "state": "xyz",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }


def test_anonymous_user_is_sent_to_frontend_login(client, oauth_client):
    response = client.get(AUTHORIZE_URL, _params(oauth_client))
    assert response.status_code == 302
    location = response["Location"]
    assert location.startswith(settings.CISO_ASSISTANT_URL.rstrip("/") + "/login?")
    assert parse_qs(urlsplit(location).query)["next"][0].startswith(AUTHORIZE_URL)


def test_invalid_knox_cookie_is_sent_to_login(client, oauth_client):
    client.cookies["token"] = "not-a-real-token"
    response = client.get(AUTHORIZE_URL, _params(oauth_client))
    assert "/login?" in response["Location"]


def test_a_scim_token_cookie_is_not_a_session(client, oauth_client):
    from iam.models import SCIMToken

    user = User.objects._create_user(
        email="scim@example.com",
        password=None,
        mailing=False,
        initial_group=None,
        can_connect_apps=True,
    )
    auth_token, raw = AuthToken.objects.create(user=user)
    SCIMToken.objects.create(auth_token=auth_token)
    client.cookies["token"] = raw
    response = client.get(AUTHORIZE_URL, _params(oauth_client))
    assert "/login?" in response["Location"]


def _openid_token(app, user):
    token = Token(
        type=Token.Type.ACCESS_TOKEN,
        client=app,
        user=user,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    token.set_value(secrets.token_urlsafe(32))
    token.set_scopes(["openid"])
    token.save()


def _silent(http, app, knox_token):
    http.cookies["token"] = knox_token
    return parse_qs(
        urlsplit(
            http.get(AUTHORIZE_URL, {**_params(app), "prompt": "none"})["Location"]
        ).query
    )


def test_a_silent_request_from_an_unapproved_client_gets_no_code(
    client, oauth_client, knox_token
):
    # the user holds a token for another app, which allauth alone would accept
    user = AuthToken.objects.get().user
    other = Client(name="Other", type=Client.Type.PUBLIC)
    other.set_redirect_uris([REDIRECT_URI])
    other.save()
    _openid_token(other, user)

    query = _silent(client, oauth_client, knox_token)

    assert "code" not in query
    assert query["error"] == ["consent_required"]


def test_a_silent_request_from_an_approved_client_gets_a_code(
    client, oauth_client, knox_token
):
    user = AuthToken.objects.get().user
    ConnectedAppUse.record_authorization(user.pk, oauth_client.pk)
    _openid_token(oauth_client, user)

    assert "code" in _silent(client, oauth_client, knox_token)


def test_logged_in_user_gets_code_and_iss(client, oauth_client, knox_token):
    client.cookies["token"] = knox_token
    response = client.get(AUTHORIZE_URL, _params(oauth_client))
    assert response.status_code == 302
    location = urlsplit(response["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == REDIRECT_URI
    query = parse_qs(location.query)
    assert "code" in query
    assert query["state"] == ["xyz"]
    assert query["iss"] == [ISSUER]


def test_no_code_before_an_enforced_mfa_is_set_up(client, oauth_client, knox_token):
    GlobalSettings.objects.update_or_create(
        name="general", defaults={"value": {"enforce_mfa": True}}
    )
    client.cookies["token"] = knox_token
    response = client.get(AUTHORIZE_URL, _params(oauth_client))
    assert response.status_code == 302
    location = urlsplit(response["Location"])
    assert location.path == "/setup-mfa"
    # The setup page resumes the request.
    resumed = urlsplit(parse_qs(location.query)["next"][0])
    assert resumed.path == AUTHORIZE_URL
    assert parse_qs(resumed.query)["state"] == ["xyz"]

    assert not Token.objects.exists()

    # A silent request never shows a page, even from an app approved before.
    user = AuthToken.objects.get().user
    ConnectedAppUse.record_authorization(user.pk, oauth_client.pk)
    _openid_token(oauth_client, user)
    query = _silent(client, oauth_client, knox_token)
    assert "code" not in query
    assert query["error"] == ["interaction_required"]
    assert query["state"] == ["xyz"]


def test_consent_page_when_client_does_not_skip_consent(
    client, oauth_client, knox_token
):
    oauth_client.skip_consent = False
    oauth_client.save()
    client.cookies["token"] = knox_token
    response = client.get(AUTHORIZE_URL, _params(oauth_client))
    assert response.status_code == 200
    assert b"You are adding a new app" not in response.content


def test_metadata_advertises_issuer_and_iss_support(client):
    data = client.get("/api/.well-known/openid-configuration").json()
    assert data["issuer"] == ISSUER
    assert data["authorization_response_iss_parameter_supported"] is True
    assert "mcp" in data["scopes_supported"]


def test_knox_cookie_is_not_accepted_by_the_rest_api(client, knox_token):
    client.cookies["token"] = knox_token
    assert client.get("/api/folders/").status_code in (401, 403)
