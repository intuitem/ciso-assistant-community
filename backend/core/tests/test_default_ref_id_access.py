import uuid

import pytest
from rest_framework.test import APIClient

from core.models import Perimeter, RiskAssessment, RiskMatrix, RiskScenario
from crq.models import QuantitativeRiskStudy
from iam.models import Folder, User
from privacy.test_data_breach import admin_client, domain  # noqa: F401
from test_fixtures import RISK_MATRIX_JSON_DEFINITION


@pytest.mark.django_db
def test_default_ref_id_hides_unreadable_parents(admin_client, domain):  # noqa: F811
    perimeter = Perimeter.objects.create(name="p", folder=domain)
    matrix = RiskMatrix.objects.create(
        name="m",
        json_definition=RISK_MATRIX_JSON_DEFINITION,
        folder=Folder.get_root_folder(),
    )
    ra = RiskAssessment.objects.create(
        name="ra", perimeter=perimeter, risk_matrix=matrix, folder=domain
    )
    RiskScenario.objects.create(name="s", risk_assessment=ra, folder=domain)
    study = QuantitativeRiskStudy.objects.create(name="q", folder=domain)

    outsider = APIClient()
    outsider.force_authenticate(User.objects.create(email="outsider@test.local"))

    cases = [
        ("/api/risk-scenarios/default_ref_id/", "risk_assessment", ra.id),
        (
            "/api/crq/quantitative-risk-scenarios/default_ref_id/",
            "quantitative_risk_study",
            study.id,
        ),
    ]
    for url, param, real_id in cases:
        assert admin_client.get(url, {param: str(real_id)}).status_code == 200
        hidden = outsider.get(url, {param: str(real_id)})
        missing = outsider.get(url, {param: str(uuid.uuid4())})
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json()
