"""OAuthPopupCOOPMiddleware relaxes Cross-Origin-Opener-Policy to unsafe-none on
the OAuth/SSO sign-in pages (consent and the SSO redirect hops). Django's
SecurityMiddleware otherwise defaults it to same-origin, which severs the auth
popup's window.opener and breaks M365 Copilot's MCP sign-in."""

import pytest
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.test import Client, RequestFactory

from core.custom_middleware import OAuthPopupCOOPMiddleware


def _run(path: str, response: HttpResponse) -> HttpResponse:
    middleware = OAuthPopupCOOPMiddleware(lambda request: response)
    return middleware(RequestFactory().get(path))


@pytest.mark.parametrize(
    "path",
    [
        "/api/identity/o/authorize",
        "/api/iam/sso/redirect/",
        "/api/accounts/oidc/azure/login/callback/",
        "/api/accounts/saml/acme/acs/",
    ],
)
def test_coop_relaxed_on_sign_in_html_page(path: str) -> None:
    response = _run(path, HttpResponse("<html></html>"))
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"


def test_coop_relaxed_on_sign_in_redirect() -> None:
    response = _run("/api/accounts/saml/acme/acs/", HttpResponseRedirect("/next/"))
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"


def test_coop_overrides_an_existing_same_origin_header() -> None:
    page = HttpResponse("<html></html>")
    page["Cross-Origin-Opener-Policy"] = "same-origin"
    response = _run("/api/identity/o/authorize", page)
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"


def test_coop_untouched_on_idp_json_endpoint() -> None:
    response = _run("/api/identity/o/api/token", JsonResponse({"access_token": "x"}))
    assert "Cross-Origin-Opener-Policy" not in response


def test_coop_untouched_outside_sign_in() -> None:
    response = _run("/api/compliance/assessments", HttpResponse("<html></html>"))
    assert "Cross-Origin-Opener-Policy" not in response


@pytest.mark.django_db
def test_coop_wired_through_middleware_stack() -> None:
    """The authorize endpoint redirects to the login page and must carry
    unsafe-none, while a plain JSON API response keeps same-origin. This pins the
    settings.py wiring and the ordering with SecurityMiddleware."""
    client = Client()
    assert (
        client.get("/api/identity/o/authorize")["Cross-Origin-Opener-Policy"]
        == "unsafe-none"
    )
    assert client.get("/api/")["Cross-Origin-Opener-Policy"] == "same-origin"
