import pytest
from rest_framework.test import APIClient

from core.models import AppliedControl, Finding, FindingsAssessment
from iam.models import Folder, User


@pytest.fixture
def setup(db):
    domain = Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="Findings domain",
        content_type=Folder.ContentType.DOMAIN,
    )
    assessment = FindingsAssessment.objects.create(name="Pentest", folder=domain)
    other = FindingsAssessment.objects.create(name="Other", folder=domain)

    def finding(name, fa, *controls):
        f = Finding.objects.create(name=name, findings_assessment=fa, folder=domain)
        f.applied_controls.set(controls)

    mfa = AppliedControl.objects.create(name="MFA", folder=domain, progress_field=40)
    edr = AppliedControl.objects.create(name="EDR", folder=domain, progress_field=81)
    soc = AppliedControl.objects.create(name="SOC", folder=domain, progress_field=0)
    # MFA answers two findings: it must still count once.
    finding("Weak auth", assessment, mfa)
    finding("No monitoring", assessment, mfa, edr)
    finding("Elsewhere", other, soc)

    client = APIClient()
    client.force_authenticate(User.objects.create_superuser("findings@tests.com"))
    return {"assessment": assessment, "client": client}


def overview_url(assessment):
    return f"/api/findings-assessments/{assessment.id}/action-plan/budget-overview/"


def test_average_progress_covers_the_controls_of_the_assessment_findings(setup):
    res = setup["client"].get(overview_url(setup["assessment"]))
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["count"] == 2
    assert body["average_progress"] == 60.5


def test_an_assessment_without_controls_has_no_average_progress(setup):
    empty = FindingsAssessment.objects.create(
        name="Empty", folder=setup["assessment"].folder
    )
    body = setup["client"].get(overview_url(empty)).json()
    assert body["count"] == 0
    assert body["average_progress"] is None


def test_a_user_without_access_to_the_assessment_is_refused(setup):
    client = APIClient()
    client.force_authenticate(User.objects.create_user("outsider@tests.com"))
    res = client.get(overview_url(setup["assessment"]))
    assert res.status_code == 403
