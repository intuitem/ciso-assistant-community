from collections.abc import Iterator

import pytest
from django.utils import translation
from rest_framework.test import APIClient

from core.models import RiskAssessment
from ebios_rm.models import EbiosRMStudy, FearedEvent
from ebios_rm.tests.test_operational_scenario_sync import _build_scenario_chain
from iam.models import User

CRITICAL_GRAVITY = 3


@pytest.fixture(autouse=True)
def reset_language() -> Iterator[None]:
    yield
    translation.deactivate()


@pytest.fixture
def french_user_client(admin_client: APIClient) -> APIClient:
    admin = User.objects.get(email="admin@kill-chain-steps-tests.com")
    admin.preferences["lang"] = "fr"
    admin.save()
    return admin_client


def _generate(client: APIClient, **headers: str) -> str:
    study = EbiosRMStudy.objects.get(name="test study")
    _build_scenario_chain(
        study, attack_path_selected=True, operational_scenario_selected=True
    )
    FearedEvent.objects.filter(ebios_rm_study=study).update(gravity=CRITICAL_GRAVITY)
    response = client.post(
        "/api/risk-assessments/",
        {
            "name": "generated",
            "folder": str(study.folder_id),
            "risk_matrix": str(study.risk_matrix_id),
            "ebios_rm_study": str(study.id),
        },
        format="json",
        **headers,
    )
    assert response.status_code == 201, response.json()
    risk_assessment = RiskAssessment.objects.get(id=response.json()["id"])
    return risk_assessment.risk_scenarios.get().description


@pytest.mark.django_db
@pytest.mark.usefixtures("basic_ebios_rm_study_fixture")
class TestGeneratedLanguage:
    """A risk assessment generated from a study through the API (MCP, scripts)."""

    def test_no_requested_language_uses_the_user_preference(
        self, french_user_client: APIClient
    ) -> None:
        description = _generate(french_user_client)

        assert "**Evénements redoutés:**" in description
        assert "[Gravité: Critique]" in description
        assert "**Source de risque:**" in description

    def test_a_requested_language_wins_over_the_preference(
        self, french_user_client: APIClient
    ) -> None:
        description = _generate(french_user_client, HTTP_ACCEPT_LANGUAGE="en")

        assert "**Feared events:**" in description
        assert "[Gravity: Critical]" in description

    def test_an_unrecognised_requested_language_uses_the_preference(
        self, french_user_client: APIClient
    ) -> None:
        description = _generate(french_user_client, HTTP_ACCEPT_LANGUAGE="French")

        assert "**Evénements redoutés:**" in description

    def test_a_malformed_requested_language_uses_the_preference(
        self, french_user_client: APIClient
    ) -> None:
        # Django rejects the whole header (bad q value) and activates English, so
        # the fallback must read the header the same way and still apply the
        # preference.
        description = _generate(french_user_client, HTTP_ACCEPT_LANGUAGE="fr;q=bogus")

        assert "**Evénements redoutés:**" in description
        assert "[Gravité: Critique]" in description

    def test_a_wildcard_before_a_language_uses_the_preference(
        self, french_user_client: APIClient
    ) -> None:
        # Django stops at the wildcard and activates English; the fallback must
        # stop there too rather than reading the `en` the wildcard masks.
        description = _generate(
            french_user_client, HTTP_ACCEPT_LANGUAGE="*;q=1,en;q=0.5"
        )

        assert "**Evénements redoutés:**" in description

    def test_a_language_cookie_django_rejects_uses_the_preference(
        self, french_user_client: APIClient
    ) -> None:
        # The cookie is a whole language code, not an Accept-Language value:
        # Django rejects "fr;q=0.5" and activates English, so the fallback must
        # not parse it as a header and read "fr" out of it.
        french_user_client.cookies["django_language"] = "fr;q=0.5"
        description = _generate(french_user_client)

        assert "**Evénements redoutés:**" in description
