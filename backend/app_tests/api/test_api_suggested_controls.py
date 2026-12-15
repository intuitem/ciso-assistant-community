"""Creating the suggested controls of an audit, or of one of its requirements."""

import pytest

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Framework,
    Perimeter,
    ReferenceControl,
    RequirementAssessment,
    RequirementNode,
)
from iam.models import Folder


@pytest.fixture
def requirement_assessment(app_config):
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="fw", folder=root)
    requirement = RequirementNode.objects.create(
        name="req", framework=framework, folder=root, assessable=True
    )
    requirement.reference_controls.add(
        ReferenceControl.objects.create(name="ref", folder=root)
    )
    domain = Folder.objects.create(name="d", parent_folder=root)
    audit = ComplianceAssessment.objects.create(
        name="audit",
        framework=framework,
        folder=domain,
        perimeter=Perimeter.objects.create(name="p", folder=domain),
    )
    return RequirementAssessment.objects.create(
        compliance_assessment=audit, requirement=requirement, folder=domain
    )


@pytest.mark.django_db
@pytest.mark.parametrize("scope", ["compliance-assessments", "requirement-assessments"])
def test_suggested_controls_are_created_and_returned(
    scope, requirement_assessment, authenticated_client
):
    pk = (
        requirement_assessment.id
        if scope == "requirement-assessments"
        else requirement_assessment.compliance_assessment_id
    )
    response = authenticated_client.post(
        f"/api/{scope}/{pk}/suggestions/applied-controls/"
    )
    assert response.status_code == 200, response.content
    (control,) = AppliedControl.objects.all()
    assert [c["id"] for c in response.json()] == [str(control.id)]
    assert list(requirement_assessment.applied_controls.all()) == [control]
