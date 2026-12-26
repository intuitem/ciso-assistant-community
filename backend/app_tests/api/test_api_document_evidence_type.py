"""What the API tells the interface about a document's evidence: its type, that
it is builtin, and the link between a document and its evidence.

See documentation/architecture/decisions/published-documents-count-as-evidence.md.
"""

import pytest
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from core.models import Evidence
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, Role, RoleAssignment, User

pytestmark = pytest.mark.django_db


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def reader(email, folder, codenames):
    """A user who holds only `codenames`, on `folder` and below."""
    user = User.objects.create_user(email)
    role = Role.objects.create(name=f"role-{email}", folder=folder)
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    RoleAssignment.objects.create(
        user=user, role=role, folder=folder, is_recursive=True
    ).perimeter_folders.add(folder)
    return client_of(user)


def rows(response):
    data = response.json()
    return data["results"] if isinstance(data, dict) else data


@pytest.fixture
def setup():
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        parent_folder=root, name="Own", content_type=Folder.ContentType.DOMAIN
    )
    container = DocumentContainer.objects.create(name="Access policy", folder=domain)
    document = ManagedDocument.objects.create(container=container, folder=domain)
    DocumentRevision.objects.create(
        document=document,
        folder=domain,
        status=DocumentRevision.Status.VALIDATED,
        content="Text",
    ).publish()
    return {
        "domain": domain,
        "admin": client_of(User.objects.create_superuser("type-admin@tests.com")),
        "container": container,
        "of_document": Evidence.objects.get(document=container),
        "collected": Evidence.objects.create(name="Access policy", folder=domain),
    }


class TestTheTypeOfAnEvidence:
    def test_a_documents_evidence_has_the_type_document(self, setup):
        evidence = setup["of_document"]
        data = setup["admin"].get(f"/api/evidences/{evidence.id}/").json()
        assert data["type"] == "document"
        assert data["builtin"] is True

    def test_any_other_evidence_has_the_type_collected(self, setup):
        evidence = setup["collected"]
        data = setup["admin"].get(f"/api/evidences/{evidence.id}/").json()
        assert data["type"] == "collected"
        assert data["builtin"] is False

    def test_the_type_does_not_depend_on_seeing_the_document(self, setup):
        client = reader("evidence-only@tests.com", setup["domain"], ["view_evidence"])
        evidence = setup["of_document"]
        data = client.get(f"/api/evidences/{evidence.id}/").json()
        assert data["type"] == "document"
        assert data["document"] == {}

    def test_the_type_cannot_be_written(self, setup):
        evidence = setup["collected"]
        res = setup["admin"].patch(
            f"/api/evidences/{evidence.id}/", {"type": "document"}, format="json"
        )
        assert res.status_code == 200
        evidence.refresh_from_db()
        assert evidence.type == "collected"

    def test_its_revisions_are_builtin_with_it(self, setup):
        revision = setup["of_document"].revisions.get()
        data = setup["admin"].get(f"/api/evidence-revisions/{revision.id}/").json()
        assert data["builtin"] is True


class TestTheTypeFilter:
    @pytest.mark.parametrize(
        "query, expected",
        [
            ("type=document", {"of_document"}),
            ("type=collected", {"collected"}),
            ("type=document&type=collected", {"of_document", "collected"}),
            ("", {"of_document", "collected"}),
        ],
    )
    def test_the_list_is_filtered_on_the_type(self, setup, query, expected):
        res = setup["admin"].get(f"/api/evidences/?{query}")
        assert res.status_code == 200
        assert {row["id"] for row in rows(res)} == {
            str(setup[name].id) for name in expected
        }

    def test_an_unknown_type_is_refused(self, setup):
        assert setup["admin"].get("/api/evidences/?type=policy").status_code == 400


class TestThePicker:
    def test_it_is_given_the_type_and_the_status(self, setup):
        res = setup["admin"].get("/api/evidences/autocomplete/")
        assert res.status_code == 200
        shown = {row["id"]: (row["type"], row["status"]) for row in rows(res)}
        assert shown[str(setup["of_document"].id)] == ("document", "approved")
        assert shown[str(setup["collected"].id)] == ("collected", "draft")


class TestTheDocumentNamesItsEvidence:
    def test_the_document_links_to_its_evidence(self, setup):
        container = setup["container"]
        data = setup["admin"].get(f"/api/document-containers/{container.id}/").json()
        assert data["evidence"]["id"] == str(setup["of_document"].id)

    def test_the_link_is_masked_without_a_right_on_evidence(self, setup):
        client = reader(
            "documents-only@tests.com", setup["domain"], ["view_documentcontainer"]
        )
        container = setup["container"]
        data = client.get(f"/api/document-containers/{container.id}/").json()
        assert data["evidence"] == {}
