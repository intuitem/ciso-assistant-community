import pytest
from rest_framework.test import APIClient

from core.apps import startup
from core.models import AppliedControl
from iam.models import Folder, User, UserGroup


@pytest.fixture
def client(db):
    startup(sender=None, **{})
    admin = User.objects.create_user(email="admin@test.local")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    client.force_authenticate(admin)
    return client


def _list_search(client, query):
    response = client.get("/api/applied-controls/", {"search": query})
    return sorted(row["name"] for row in response.json()["results"])


@pytest.mark.django_db
@pytest.mark.parametrize("query", ["modele", "modèle", "MODELE", "Modèle"])
def test_list_search_is_accent_and_case_insensitive(client, query):
    AppliedControl.objects.create(
        name="Modèle de contrôle", folder=Folder.get_root_folder()
    )
    AppliedControl.objects.create(name="Autre mesure", folder=Folder.get_root_folder())
    assert _list_search(client, query) == ["Modèle de contrôle"]
