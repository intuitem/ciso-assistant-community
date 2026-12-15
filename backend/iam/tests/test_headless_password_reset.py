"""allauth's headless password reset is not served: the product has its own
flow (PasswordResetView, ResetPasswordConfirmView), and allauth's applies none
of its rules."""

import json

import pytest
from allauth.account.forms import default_token_generator
from allauth.account.utils import user_pk_to_url_str
from django.core import mail
from django.core.cache import cache
from django.test import Client

from iam.models import User

pytestmark = pytest.mark.django_db

EMAIL = "reset@tests.local"
PASSWORD = "Correct-Horse-Battery-9!"
NEW_PASSWORD = "Another-Horse-Battery-7!"


@pytest.fixture(autouse=True)
def fresh_limits():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def mailbox(settings):
    settings.MAILERS = {
        "default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}
    }
    settings.DEFAULT_FROM_EMAIL = "ciso@tests.local"


@pytest.fixture
def user():
    user = User.objects.create_user(email=EMAIL, password=PASSWORD)
    mail.outbox.clear()
    return user


def post(client, action, data):
    """Like a real caller: no CSRF token, and an exception is a 500."""
    return Client(enforce_csrf_checks=True, raise_request_exception=False).post(
        f"/api/_allauth/{client}/v1/auth/password/{action}",
        data=json.dumps(data),
        content_type="application/json",
    )


@pytest.mark.parametrize("client", ["app", "browser"])
def test_request_answers_the_same_whether_or_not_the_email_is_known(client, user):
    known = post(client, "request", {"email": EMAIL})
    unknown = post(client, "request", {"email": "nobody@tests.local"})

    assert (known.status_code, unknown.status_code) == (404, 404)
    assert known.json() == unknown.json()
    assert "/api/iam/password-reset/" in known.json()["error"]
    assert mail.outbox == []


@pytest.mark.parametrize("client", ["app", "browser"])
def test_a_valid_allauth_key_does_not_change_the_password(client, user):
    key = f"{user_pk_to_url_str(user)}-{default_token_generator.make_token(user)}"

    response = post(client, "reset", {"key": key, "password": NEW_PASSWORD})

    assert response.status_code == 404
    assert (
        "Start a new reset by sending your email to /api/iam/password-reset/"
        in response.json()["error"]
    )
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


@pytest.mark.parametrize("client", ["app", "browser"])
@pytest.mark.parametrize("route", ["password/change", "email", "phone"])
def test_account_management_is_not_served(client, route, user):
    response = Client(enforce_csrf_checks=True, raise_request_exception=False).post(
        f"/api/_allauth/{client}/v1/account/{route}",
        data=json.dumps({"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
        content_type="application/json",
    )

    assert response.status_code == 404
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
