"""Creating the suggested controls of an audit, or of one of its requirements."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    Framework,
    Perimeter,
    ReferenceControl,
    RequirementAssessment,
    RequirementNode,
)
from iam.models import Folder, Role, RoleAssignment, User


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


@pytest.mark.django_db
@pytest.mark.parametrize("scope", ["compliance-assessments", "requirement-assessments"])
def test_objects_the_requester_cannot_view_are_masked(scope, requirement_assessment):
    domain = requirement_assessment.folder
    reference = ReferenceControl.objects.get(name="ref")
    control = AppliedControl.objects.create(
        name="c",
        folder=domain,
        reference_control=reference,
        category=reference.category,
    )
    other = Folder.objects.create(name="other", parent_folder=domain.parent_folder)
    control.evidences.set(
        [
            Evidence.objects.create(name="Visible", folder=domain),
            Evidence.objects.create(name="Secret", folder=other),
        ]
    )
    analyst = User.objects.create_user("analyst@tests.com")
    assignment = RoleAssignment.objects.create(
        user=analyst,
        role=Role.objects.get(name="BI-RL-ANA"),
        folder=domain.parent_folder,
        is_recursive=True,
    )
    assignment.perimeter_folders.add(domain)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=analyst)[1]}"
    )

    pk = (
        requirement_assessment.id
        if scope == "requirement-assessments"
        else requirement_assessment.compliance_assessment_id
    )
    response = client.post(f"/api/{scope}/{pk}/suggestions/applied-controls/")
    assert response.status_code == 200, response.content
    (returned,) = response.json()
    assert len(returned["evidences"]) == 2
    assert "Visible" in str(returned)
    assert "Secret" not in str(returned)
