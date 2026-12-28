from types import SimpleNamespace
from unittest.mock import patch

import pytest
from allauth.headless.socialaccount import internal
from django.core.exceptions import ValidationError
from django.test import RequestFactory

from iam.sso.errors import AuthError
from iam.sso.oidc.views import _forwarded_auth_error

LOGIN_URL = "https://ciso.example/login"


def _allauth_redirect_for(code):
    """The redirect allauth's headless flow answers when pre_social_login
    refuses the login with a ValidationError carrying `code`."""
    sociallogin = SimpleNamespace(state={"next": LOGIN_URL, "process": "login"})
    with patch.object(
        internal.flows.login,
        "complete_login",
        side_effect=ValidationError("refused", code=code),
    ):
        response = internal.complete_login(RequestFactory().get("/"), sociallogin)
    return response["Location"]


@pytest.mark.parametrize(
    "code",
    [
        AuthError.EMAIL_NOT_VERIFIED,
        AuthError.EMAIL_VERIFICATION_CLAIM_MISSING,
        AuthError.USER_DOES_NOT_EXIST,
    ],
)
def test_explained_refusal_reaches_the_login_page(code):
    # Guards the contract with allauth: the refusal code travels as the `error`
    # query parameter of its redirect. If allauth changes that, the login page
    # would silently fall back to the generic message.
    assert _forwarded_auth_error(_allauth_redirect_for(code)) == code


def test_other_refusal_codes_stay_generic():
    location = _allauth_redirect_for("somethingElse")

    assert _forwarded_auth_error(location) == AuthError.FAILED_SSO


def test_redirect_without_error_is_generic():
    assert _forwarded_auth_error(LOGIN_URL) == AuthError.FAILED_SSO
    assert _forwarded_auth_error("") == AuthError.FAILED_SSO
