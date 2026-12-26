"""Sync to actions leaves a locked assessment as it is."""

import pytest

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Framework,
    RequirementAssessment,
    RequirementNode,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
)
from iam.models import Folder
from test_fixtures import RISK_MATRIX_JSON_DEFINITION


@pytest.fixture
def control(app_config):
    return AppliedControl.objects.create(
        name="ctl",
        folder=Folder.get_root_folder(),
        status=AppliedControl.Status.ACTIVE,
    )


@pytest.fixture
def audit(control):
    framework = Framework.objects.create(name="fw")
    requirement = RequirementNode.objects.create(
        framework=framework, urn="urn:test:sync-locked:1", assessable=True
    )
    audit = ComplianceAssessment.objects.create(name="audit", framework=framework)
    ra = RequirementAssessment.objects.create(
        compliance_assessment=audit, requirement=requirement
    )
    ra.applied_controls.add(control)
    return audit


@pytest.fixture
def scenario(control):
    matrix = RiskMatrix.objects.create(
        name="matrix", json_definition=RISK_MATRIX_JSON_DEFINITION
    )
    ra = RiskAssessment.objects.create(name="risk", risk_matrix=matrix)
    scenario = RiskScenario.objects.create(name="scenario", risk_assessment=ra)
    scenario.applied_controls.add(control)
    return scenario


def _lock(model, pk, locked):
    model.objects.filter(pk=pk).update(is_locked=locked)


@pytest.mark.django_db
def test_locked_audit_is_not_synced(authenticated_client, audit):
    url = f"/api/compliance-assessments/{audit.id}/syncToActions/"
    result = audit.requirement_assessments.values_list("result", flat=True)

    _lock(ComplianceAssessment, audit.pk, True)
    assert authenticated_client.post(f"{url}?dry_run=false").status_code == 403
    assert result.get() == RequirementAssessment.Result.NOT_ASSESSED
    # The preview writes nothing, so it stays available.
    assert authenticated_client.post(url).status_code == 200

    _lock(ComplianceAssessment, audit.pk, False)
    assert authenticated_client.post(f"{url}?dry_run=false").status_code == 200
    assert result.get() == RequirementAssessment.Result.COMPLIANT


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["risk-assessments", "risk-scenarios"])
def test_locked_risk_assessment_is_not_synced(authenticated_client, scenario, route):
    pk = scenario.pk if route == "risk-scenarios" else scenario.risk_assessment_id
    url = f"/api/{route}/{pk}/sync-to-actions/?dry_run=false"

    _lock(RiskAssessment, scenario.risk_assessment_id, True)
    assert authenticated_client.post(url).status_code == 403
    assert scenario.applied_controls.count() == 1
    assert scenario.existing_applied_controls.count() == 0

    _lock(RiskAssessment, scenario.risk_assessment_id, False)
    assert authenticated_client.post(url).status_code == 200
    assert scenario.applied_controls.count() == 0
    assert scenario.existing_applied_controls.count() == 1
