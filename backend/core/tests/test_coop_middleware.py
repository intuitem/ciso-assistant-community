"""OAuthPopupCOOPMiddleware relaxes Cross-Origin-Opener-Policy to unsafe-none on
the OAuth IdP's HTML pages (authorize/consent). Django's SecurityMiddleware
otherwise defaults it to same-origin, which severs the auth popup's
window.opener and breaks M365 Copilot's MCP sign-in."""

from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory

from core.custom_middleware import OAuthPopupCOOPMiddleware


def _run(path: str, response: HttpResponse) -> HttpResponse:
    middleware = OAuthPopupCOOPMiddleware(lambda request: response)
    return middleware(RequestFactory().get(path))


def test_coop_relaxed_on_idp_html_page() -> None:
    response = _run("/api/identity/o/authorize", HttpResponse("<html></html>"))
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"


def test_coop_overrides_an_existing_same_origin_header() -> None:
    page = HttpResponse("<html></html>")
    page["Cross-Origin-Opener-Policy"] = "same-origin"
    response = _run("/api/identity/o/authorize", page)
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"


def test_coop_untouched_on_idp_json_endpoint() -> None:
    response = _run("/api/identity/o/api/token", JsonResponse({"access_token": "x"}))
    assert "Cross-Origin-Opener-Policy" not in response


def test_coop_untouched_outside_idp() -> None:
    response = _run("/api/compliance/assessments", HttpResponse("<html></html>"))
    assert "Cross-Origin-Opener-Policy" not in response
