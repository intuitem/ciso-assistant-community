"""A journey can be attached to a project of its own domain and filtered by it."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import PresetJourney
from core.startup import startup
from iam.models import Folder, User, UserGroup
from pmbok.models import Project


@pytest.fixture
def admin_client():
    startup(sender=None, **{})
    admin = User.objects.create_superuser("admin@journey-project-tests.com")
    admin_group = UserGroup.objects.get(name="BI-UG-ADM")
    admin.folder = admin_group.folder
    admin.save()
    admin_group.user_set.add(admin)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=admin)[1]}"
    )
    return client


@pytest.mark.django_db
def test_attach_journey_to_project_and_filter(admin_client):
    domain = Folder.objects.create(
        name="ISP domain",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    other = Folder.objects.create(
        name="Other domain",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    project = Project.objects.create(name="Citizen portal", folder=domain)
    foreign = Project.objects.create(name="Elsewhere", folder=other)
    journey = PresetJourney.objects.create(name="ISP", folder=domain)
    PresetJourney.objects.create(name="Unrelated", folder=domain)

    url = f"/api/journeys/{journey.id}/"
    assert admin_client.patch(url, {"project": str(foreign.id)}).status_code == 400
    assert admin_client.patch(url, {"project": str(project.id)}).status_code == 200

    res = admin_client.get(f"/api/journeys/?project={project.id}")
    assert [j["id"] for j in res.data["results"]] == [str(journey.id)]
    assert str(res.data["results"][0]["project"]["id"]) == str(project.id)

    project.delete()
    journey.refresh_from_db()
    assert journey.project_id is None
