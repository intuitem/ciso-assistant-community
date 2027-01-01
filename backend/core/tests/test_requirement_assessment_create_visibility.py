import uuid

import pytest
from rest_framework.test import APIClient

from core.models import ComplianceAssessment, Framework, Perimeter
from iam.models import Folder, User


@pytest.mark.django_db
def test_create_answers_the_same_for_a_hidden_and_a_missing_audit():
    folder = Folder.objects.create(name="other domain")
    framework = Framework.objects.create(name="framework", folder=folder)
    perimeter = Perimeter.objects.create(name="perimeter", folder=folder)

    def audit(**kwargs):
        return ComplianceAssessment.objects.create(
            name=str(kwargs),
            framework=framework,
            perimeter=perimeter,
            folder=folder,
            **kwargs,
        )

    targets = [
        uuid.uuid4(),
        audit().id,
        audit(is_locked=True).id,
        audit(status="in_review").id,
    ]
    client = APIClient()
    client.force_authenticate(User.objects.create_user(email="norole@example.com"))

    responses = [
        client.post(
            "/api/requirement-assessments/",
            {"compliance_assessment": str(target)},
            format="json",
        )
        for target in targets
    ]

    assert {r.status_code for r in responses} == {400}
    assert {
        str(r.json()).replace(str(target), "") for r, target in zip(responses, targets)
    } == {str(responses[0].json()).replace(str(targets[0]), "")}
