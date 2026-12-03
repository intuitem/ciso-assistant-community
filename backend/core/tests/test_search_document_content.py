import pytest
from rest_framework.test import APIClient

from core.apps import startup
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, User, UserGroup


def _publish(container, locale, content):
    doc = ManagedDocument.objects.create(
        container=container, folder=container.folder, locale=locale
    )
    revision = DocumentRevision.objects.create(
        document=doc, folder=container.folder, version_number=1, content=content
    )
    revision.publish()
    return doc


@pytest.fixture
def client(db):
    startup(sender=None, **{})
    admin = User.objects.create_user(email="admin@test.local")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    client.force_authenticate(admin)
    return client


def _search(client, q):
    response = client.get("/api/search/", {"q": q, "type": "document-containers"})
    return [r["name"] for r in response.json()["results"]]


@pytest.mark.django_db
def test_published_content_is_searchable_once_per_container(client):
    container = DocumentContainer.objects.create(
        name="Backup policy", folder=Folder.get_root_folder()
    )
    _publish(container, "en", "Tapes rotate weekly to the vault.")
    _publish(container, "fr", "Les bandes partent au vault chaque semaine.")

    assert _search(client, "vault") == ["Backup policy"]


@pytest.mark.django_db
def test_draft_content_is_not_searchable(client):
    container = DocumentContainer.objects.create(
        name="Backup policy", folder=Folder.get_root_folder()
    )
    doc = _publish(container, "en", "Tapes rotate weekly.")
    DocumentRevision.objects.create(
        document=doc, folder=container.folder, version_number=2, content="vault"
    )

    assert _search(client, "vault") == []
