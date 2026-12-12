"""File exports leave an EXPORT entry in the audit log (core.custom_middleware)."""

import pytest
from auditlog.models import LogEntry
from django.core.files.uploadedfile import SimpleUploadedFile
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.apps import startup
from core.models import Asset, Evidence, EvidenceRevision
from iam.models import Folder, User, UserGroup
from iam.signals import EXPORT_ACTION
from privacy.models import Processing


@pytest.fixture
def admin():
    startup(sender=None)
    user = User.objects.create_superuser("admin@export-audit-tests.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(user)
    return user


@pytest.fixture
def client(admin):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=admin)[1]}"
    )
    return client


def exports():
    return LogEntry.objects.filter(action=EXPORT_ACTION)


@pytest.mark.django_db
def test_table_export_is_logged_with_filters(client, admin):
    Asset.objects.create(name="A", folder=Folder.get_root_folder())
    assert client.get("/api/assets/export_csv/?type=PR").status_code == 200

    entry = exports().get()
    assert entry.content_type.model == "asset"
    assert entry.object_repr == "Assets (export_csv)"
    assert entry.actor == admin
    assert entry.additional_data["query"] == "type=PR"
    assert entry.additional_data["folder_id"] == str(Folder.get_root_folder().id)


@pytest.mark.django_db
def test_object_export_points_at_the_object(client):
    processing = Processing.objects.create(
        name="Payroll", folder=Folder.get_root_folder()
    )
    response = client.get(f"/api/privacy/processings/{processing.id}/export-xlsx/")
    assert response.status_code == 200

    entry = exports().get()
    assert entry.content_type.model == "processing"
    assert entry.object_pk == str(processing.id)
    assert entry.object_repr == "Payroll (export_record_xlsx)"


@pytest.mark.django_db
def test_full_backup_is_logged_on_the_root_folder(client):
    assert client.get("/api/serdes/dump-db/").status_code == 200

    entry = exports().get()
    assert entry.content_type.model == "folder"
    assert entry.object_pk == str(Folder.get_root_folder().id)
    assert entry.object_repr.endswith("(dump-db)")


@pytest.mark.django_db
def test_plain_reads_and_file_serving_are_not_exports(client):
    evidence = Evidence.objects.create(name="E", folder=Folder.get_root_folder())
    EvidenceRevision.objects.create(
        evidence=evidence,
        folder=evidence.folder,
        attachment=SimpleUploadedFile("proof.pdf", b"%PDF-1.4"),
    )
    assert client.get("/api/assets/").status_code == 200
    assert client.get(f"/api/evidences/{evidence.id}/attachment/").status_code == 200

    assert not exports().exists()
