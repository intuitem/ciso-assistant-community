import pytest
from rest_framework.test import APIClient

from core.apps import startup
from core.models import AppliedControl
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


def _search(client, q, type="document-containers"):
    response = client.get("/api/search/", {"q": q, "type": type})
    return [r["name"] for r in response.json()["results"]]


def _controls(*names):
    for name in names:
        AppliedControl.objects.create(name=name, folder=Folder.get_root_folder())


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


@pytest.mark.django_db
@pytest.mark.parametrize("q", ["sécurité", "securite"])
def test_accents_fold_both_ways(client, q):
    _controls("Sécurité réseau", "Securite physique")
    assert sorted(_search(client, q, "applied-controls")) == [
        "Securite physique",
        "Sécurité réseau",
    ]


@pytest.mark.django_db
def test_typo_prefix_matches_word_starts_only(client):
    _controls("Policy review", "Network topology")
    assert _search(client, "polcy", "applied-controls") == ["Policy review"]


@pytest.mark.django_db
def test_all_words_must_match(client):
    _controls("Firewall policy", "Password policy", "Firewall hardening")
    assert _search(client, "firewall policy", "applied-controls") == ["Firewall policy"]


@pytest.mark.django_db
def test_falls_back_to_any_word(client):
    _controls("Password policy", "Firewall hardening")
    assert sorted(_search(client, "firewall rotation", "applied-controls")) == [
        "Firewall hardening"
    ]
