from datetime import UTC, datetime
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from rest_framework.test import APIClient

from core.models import User
from doc_management import views as document_views
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder, UserGroup
from portals import publication
from portals.models import Portal, PublicDocument

pytestmark = pytest.mark.django_db

URL = "/api/public-documents/"


@pytest.fixture
def rendered(app_config, autocommit_hooks, monkeypatch, settings, tmp_path):
    """Both features on; collects the HTML given to the PDF renderer."""
    settings.MEDIA_ROOT = str(tmp_path)
    flags, _ = GlobalSettings.objects.get_or_create(
        name="feature-flags", defaults={"value": {}}
    )
    flags.value = {
        **(flags.value or {}),
        "custom_portals": True,
        "document_management": True,
    }
    flags.save()
    clear_feature_flags_cache()
    pages = []

    class FakeHTML:
        def __init__(self, string, **kwargs):
            pages.append(string)

        def write_pdf(self):
            return b"%PDF " + str(len(pages)).encode()

    monkeypatch.setattr(document_views, "HTML", FakeHTML)
    return pages


@pytest.fixture
def document(rendered):
    folder = Folder.objects.create(
        name="Policies",
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    container = DocumentContainer.objects.create(name="Access policy", folder=folder)
    return ManagedDocument.objects.create(container=container, folder=folder)


def release(document, number=1, **fields):
    author = User.objects.get_or_create(
        email="author@acme.example", first_name="Ada", last_name="Writer"
    )[0]
    reviewer = User.objects.get_or_create(
        email="reviewer@acme.example", first_name="Rex", last_name="Checker"
    )[0]
    revision = DocumentRevision.objects.create(
        document=document,
        folder=document.folder,
        version_number=number,
        status=DocumentRevision.Status.VALIDATED,
        author=author,
        reviewer=reviewer,
        **{"content": f"Text {number}", **fields},
    )
    revision.publish()
    return revision


def publish(client, document, version=1, **data):
    return client.post(
        f"{URL}from-document/",
        {
            "document": str(document.id),
            "version": version,
            "folder": str(Folder.get_root_folder().id),
            **data,
        },
        format="json",
    )


def sync(client, pk, version):
    return client.post(f"{URL}{pk}/sync/", {"version": version}, format="json")


def content(public_document):
    public_document.refresh_from_db()
    with public_document.file.open("rb") as handle:
        return handle.read()


def test_authored_version_is_published_without_names(
    authenticated_client, document, rendered
):
    revision = release(document)
    r = publish(authenticated_client, document)
    assert r.status_code == 200, r.content
    copy = PublicDocument.objects.get()
    assert copy.name == "Access policy" and copy.mime_type == "application/pdf"
    assert content(copy) == b"%PDF 1"
    assert "Text 1" in rendered[0]
    for word in ("Ada", "Writer", "Rex", "Checker", "@acme.example"):
        assert word not in rendered[0]
    # The internal export keeps them.
    authenticated_client.get(f"/api/document-revisions/{revision.id}/export-pdf/")
    assert "Ada Writer" in rendered[1] and "Rex Checker" in rendered[1]


def test_nothing_changes_until_the_author_syncs(authenticated_client, document):
    release(document)
    pk = publish(authenticated_client, document).json()["id"]
    copy = PublicDocument.objects.get()
    token, old_file = copy.token, Path(copy.file.path)
    release(document, 2)
    assert content(copy) == b"%PDF 1"
    source = authenticated_client.get(f"{URL}{pk}/").json()["source"]
    assert (source["version"], source["available_version"]) == (1, 2)

    # The version reviewed is no longer the one in force.
    assert sync(authenticated_client, pk, 1).status_code == 400
    assert authenticated_client.post(f"{URL}{pk}/sync/").status_code == 400
    assert content(copy) == b"%PDF 1"

    assert sync(authenticated_client, pk, 2).status_code == 200
    assert content(copy) == b"%PDF 2"
    assert copy.token == token and copy.source_version == 2
    assert not old_file.exists()


def test_visitors_see_the_date_of_the_version(authenticated_client, document):
    def shown():
        page = APIClient().get(f"/api/public/portals/{portal.public_token}/")
        return page.json()["sections"][0]["items"][0]["document"]

    def release_on(number, day):
        revision = release(document, number)
        revision.published_at = day
        revision.save()

    release_on(1, datetime(2025, 3, 5, 12, tzinfo=UTC))
    pk = publish(authenticated_client, document).json()["id"]
    copy = PublicDocument.objects.get()
    tile = {
        "kind": "certificationDocument",
        "title": "Policy",
        "target": {"dest": "document", "token": copy.token},
    }
    portal = Portal.objects.create(
        name="Trust",
        is_public=True,
        status="published",
        public_token="trust-token",
        content={"sections": [{"title": "Documents", "items": [tile]}]},
    )
    assert (shown()["version"], shown()["version_date"]) == (1, "2025-03-05")
    # A newer version, or any change to the public copy, does not move the date.
    release_on(2, datetime(2025, 9, 1, 12, tzinfo=UTC))
    copy.save()
    assert (shown()["version"], shown()["version_date"]) == (1, "2025-03-05")
    sync(authenticated_client, pk, 2)
    assert (shown()["version"], shown()["version_date"]) == (2, "2025-09-01")
    # A version without a date shows no date.
    PublicDocument.objects.update(source_published_at=None)
    assert shown()["version"] == 2 and "version_date" not in shown()


def test_failed_rendering_keeps_the_public_file(
    authenticated_client, document, monkeypatch
):
    release(document)
    pk = publish(authenticated_client, document).json()["id"]
    release(document, 2)

    def fail(*args, **kwargs):
        raise RuntimeError("internal detail")

    monkeypatch.setattr(document_views, "HTML", fail)
    r = sync(authenticated_client, pk, 2)
    assert r.status_code == 500 and "internal detail" not in r.content.decode()
    copy = PublicDocument.objects.get()
    assert content(copy) == b"%PDF 1" and copy.source_version == 1


def test_changes_made_during_a_sync_are_kept(
    authenticated_client, document, monkeypatch
):
    release(document)
    pk = publish(authenticated_client, document).json()["id"]
    release(document, 2)
    render = publication._public_file

    def restrict_meanwhile(*args):
        PublicDocument.objects.update(access_mode="approval")
        return render(*args)

    copy = PublicDocument.objects.get()
    tile = {
        "kind": "certificationDocument",
        "target": {"dest": "document", "token": copy.token},
    }
    Portal.objects.create(
        name="Trust",
        is_public=True,
        status="published",
        content={"sections": [{"items": [tile]}]},
    )

    def download():
        return APIClient().get(f"/api/public/documents/{copy.token}/").status_code

    assert download() == 200
    monkeypatch.setattr(publication, "_public_file", restrict_meanwhile)
    assert sync(authenticated_client, pk, 2).status_code == 200
    copy.refresh_from_db()
    assert copy.access_mode == "approval" and copy.source_version == 2
    assert download() == 404

    release(document, 3)

    def release_meanwhile(*args):
        release(document, 4)
        return render(*args)

    monkeypatch.setattr(publication, "_public_file", release_meanwhile)
    assert sync(authenticated_client, pk, 3).status_code == 400
    copy.refresh_from_db()
    assert copy.source_version == 2

    def move_meanwhile(*args):
        PublicDocument.objects.update(folder=document.folder)
        return render(*args)

    monkeypatch.setattr(publication, "_public_file", move_meanwhile)
    assert sync(authenticated_client, pk, 4).status_code == 400
    copy.refresh_from_db()
    assert copy.source_version == 2

    def detach_meanwhile(*args):
        PublicDocument.objects.update(source_document=None, source_version=None)
        return render(*args)

    monkeypatch.setattr(publication, "_public_file", detach_meanwhile)
    assert sync(authenticated_client, pk, 4).status_code == 400
    copy.refresh_from_db()
    assert copy.source_version is None


def test_first_publication_checks_again_after_rendering(
    authenticated_client, document, monkeypatch
):
    release(document)
    render = publication._public_file

    def release_meanwhile(*args):
        release(document, 2)
        return render(*args)

    monkeypatch.setattr(publication, "_public_file", release_meanwhile)
    assert publish(authenticated_client, document).status_code == 400

    def unreadable_meanwhile(*args):
        monkeypatch.setattr(publication, "readable_ids", lambda *a: set())
        return render(*args)

    monkeypatch.setattr(publication, "_public_file", unreadable_meanwhile)
    assert publish(authenticated_client, document, 2).status_code == 400
    assert not PublicDocument.objects.exists()


def test_uploaded_file_is_copied(authenticated_client, document):
    revision = release(
        document,
        source="uploaded",
        content="",
        file=ContentFile(b"original", name="p.docx"),
    )
    assert publish(authenticated_client, document).status_code == 200
    copy = PublicDocument.objects.get()
    assert content(copy) == b"original" and copy.filename.endswith(".docx")
    assert copy.file.name != revision.file.name


def test_linked_and_unpublished_documents_are_refused(authenticated_client, document):
    DocumentRevision.objects.create(
        document=document, folder=document.folder, content="Draft"
    )
    assert publish(authenticated_client, document).status_code == 400
    release(document, 2, source="link", url="https://example.com/p", content="")
    assert publish(authenticated_client, document, 2).status_code == 400
    assert not PublicDocument.objects.exists()


def test_source_must_be_readable_each_time(authenticated_client, document):
    """Someone who manages public files, but cannot read the document."""
    from iam.models import Role, RoleAssignment
    from django.contrib.auth.models import Permission

    release(document)
    pk = publish(authenticated_client, document).json()["id"]
    release(document, 2)
    user = User.objects.create_user("editor@acme.example")
    role = Role.objects.create(name="Public files")
    role.permissions.set(
        Permission.objects.filter(
            codename__in=[
                "view_publicdocument",
                "add_publicdocument",
                "change_publicdocument",
                "view_folder",
            ]
        )
    )
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
    )
    assignment.perimeter_folders.add(Folder.get_root_folder())
    client = APIClient()
    client.force_authenticate(user)
    assert publish(client, document, 2).status_code == 404
    assert sync(client, pk, 2).status_code == 404
    source = client.get(f"{URL}{pk}/").json()["source"]
    assert source["version"] == 1 and "document" not in source


def test_readers_cannot_publish(authenticated_client, document):
    release(document)
    pk = publish(authenticated_client, document).json()["id"]
    release(document, 2)
    user = User.objects.create_user("reader@acme.example")
    user.user_groups.add(UserGroup.objects.get(name="BI-UG-GAD"))
    client = APIClient()
    client.force_authenticate(user)
    assert publish(client, document, 2).status_code == 403
    assert sync(client, pk, 2).status_code == 403
    assert PublicDocument.objects.get().source_version == 1


def test_replacing_the_file_by_hand_drops_the_source(authenticated_client, document):
    release(document)
    pk = publish(authenticated_client, document).json()["id"]
    r = authenticated_client.patch(
        f"{URL}{pk}/", {"file": ContentFile(b"mine", name="m.pdf")}, format="multipart"
    )
    assert r.status_code == 200, r.content
    assert authenticated_client.get(f"{URL}{pk}/").json()["source"] is None
    assert sync(authenticated_client, pk, 1).status_code == 400


def test_public_file_outlives_the_document(authenticated_client, document):
    release(document)
    publish(authenticated_client, document)
    document.container.delete()
    copy = PublicDocument.objects.get()
    assert copy.source_document is None and content(copy) == b"%PDF 1"


def test_needs_the_documents_feature(authenticated_client, document):
    release(document)
    flags = GlobalSettings.objects.get(name="feature-flags")
    flags.value = {**flags.value, "document_management": False}
    flags.save()
    clear_feature_flags_cache()
    assert publish(authenticated_client, document).status_code == 403
