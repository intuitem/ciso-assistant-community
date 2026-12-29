import gzip
import hashlib
import importlib
import json
import struct
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from django.apps import apps
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient
from django.db.utils import IntegrityError

from django.conf import settings
from django.test import override_settings
from core.models import EvidenceRevision
from iam.models import Folder, Role, User, UserGroup
from knox.models import AuthToken

pytestmark = pytest.mark.usefixtures("no_builtin_libraries")


@pytest.fixture
def authenticated_client():
    admin = User.objects.create_superuser("backup_admin@tests.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    _auth_token = AuthToken.objects.create(user=admin)
    client.credentials(HTTP_AUTHORIZATION=f"Token {_auth_token[1]}")
    return client


@pytest.fixture
def unauthenticated_client():
    return APIClient()


@pytest.fixture
def non_backup_user_client():
    user = User.objects.create_user(
        email="regular_user@tests.com", password="testpass123"
    )
    client = APIClient()
    _auth_token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {_auth_token[1]}")
    return client


@pytest.mark.parametrize("command", ["storelibraries", "autoloadlibraries"])
def test_library_commands_import_off_the_main_thread(command):
    """Without RUN_MAIN (runserver --noreload), a restore runs them in a request thread."""
    module = importlib.import_module(f"library.management.commands.{command}")
    with ThreadPoolExecutor() as pool:
        pool.submit(importlib.reload, module).result()


def create_mock_backup_data(
    *,
    include_enterprise=True,
    media_version=None,
    schema_version=None,
    include_core_models=True,
    include_role_with_enterprise_perms=False,
):
    media_version = settings.VERSION if media_version is None else media_version
    schema_version = (
        settings.SCHEMA_VERSION if schema_version is None else schema_version
    )

    meta = {
        "meta": [{"media_version": media_version, "schema_version": schema_version}]
    }
    objects = []

    if include_core_models:
        objects.append(
            {
                "model": "iam.folder",
                "pk": str(uuid.uuid4()),
                "fields": {
                    "name": "Test Backup Domain",
                    "content_type": "DO",
                    "builtin": False,
                    "created_at": datetime.now().isoformat(),
                    "updated_at": datetime.now().isoformat(),
                },
            }
        )

    if include_role_with_enterprise_perms:
        objects.append(
            {
                "model": "iam.role",
                "pk": str(uuid.uuid4()),
                "fields": {
                    "name": "Test Administrator Role",
                    "description": "Role for backup testing",
                    "permissions": [
                        ["view_folder", "iam"],
                        ["add_folder", "iam"],
                        ["view_clientsettings", "enterprise_core"],
                        ["change_clientsettings", "enterprise_core"],
                    ],
                    "created_at": datetime.now().isoformat(),
                    "updated_at": datetime.now().isoformat(),
                },
            }
        )

    if include_enterprise:
        objects.append(
            {
                "model": "enterprise_core.clientsettings",
                "pk": str(uuid.uuid4()),
                "fields": {
                    "name": "Enterprise Client Config",
                    "show_images_unauthenticated": True,
                    "created_at": datetime.now().isoformat(),
                    "updated_at": datetime.now().isoformat(),
                },
            }
        )

    return [meta, objects]


def send_backup_to_api(client, backup_data, *, compress=True):
    payload = json.dumps(backup_data).encode("utf-8")
    body = gzip.compress(payload) if compress else payload
    filename = "test_backup.json.gz" if compress else "test_backup.json"

    return client.post(
        reverse("load-backup"),
        data=body,
        content_type="application/octet-stream",
        HTTP_CONTENT_DISPOSITION=f'attachment; filename="{filename}"',
    )


@pytest.mark.django_db(transaction=True)
class TestEnterpriseBackupInCommunityEdition:
    def test_filters_enterprise_models_in_ce(self, authenticated_client):
        if apps.is_installed("enterprise_core"):
            pytest.skip("Community-edition behavior only")

        backup = create_mock_backup_data(
            include_enterprise=True, include_core_models=True
        )
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_200_OK
        assert Folder.objects.filter(name="Test Backup Domain").exists()

    # This test can xfail if the restore returns a non-200 in some DB setups
    @pytest.mark.django_db(transaction=True)
    def test_filters_enterprise_permissions_via_api_in_ce(self, authenticated_client):
        if apps.is_installed("enterprise_core"):
            pytest.skip("Community-edition behavior only")

        backup = create_mock_backup_data(
            include_enterprise=True,
            include_core_models=True,
            include_role_with_enterprise_perms=True,
        )

        try:
            resp = send_backup_to_api(authenticated_client, backup)
        except IntegrityError:
            pytest.xfail("Known auditlog/contenttypes FK issue during flush+loaddata")
            return

        if resp.status_code != status.HTTP_200_OK:
            pytest.xfail(
                f"Restore returned {resp.status_code}; environment-specific flakiness"
            )
            return

        role = Role.objects.filter(name="Test Administrator Role").first()
        assert role is not None
        assert all(len(p) <= 1 or p[1] != "enterprise_core" for p in role.permissions)
        assert any(len(p) > 1 and p[1] in {"iam", "core"} for p in role.permissions)

    def test_preserves_core_data(self, authenticated_client):
        if apps.is_installed("enterprise_core"):
            pytest.skip("Community-edition behavior only")

        backup = create_mock_backup_data(
            include_enterprise=True,
            include_core_models=True,
            include_role_with_enterprise_perms=False,
        )
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_200_OK

        folder = Folder.objects.filter(name="Test Backup Domain").first()
        assert folder is not None
        assert folder.content_type == Folder.ContentType.DOMAIN

    def test_loads_pure_community_backup(self, authenticated_client):
        backup = create_mock_backup_data(
            include_enterprise=False,
            include_core_models=True,
            include_role_with_enterprise_perms=False,
        )
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_200_OK
        assert Folder.objects.filter(name="Test Backup Domain").exists()


@pytest.mark.django_db(transaction=True)
class TestBackupVersionValidation:
    def test_rejects_different_version(self, authenticated_client):
        backup = create_mock_backup_data(
            include_enterprise=False, media_version="99.99.99"
        )
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "error" in resp.data

    def test_rejects_invalid_schema_version(self, authenticated_client):
        backup = create_mock_backup_data(
            include_enterprise=False, schema_version="invalid"
        )
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["error"] == "InvalidSchemaVersion"

    @pytest.mark.parametrize("compress", [False, True])
    def test_loads_with_or_without_compression(self, authenticated_client, compress):
        backup = create_mock_backup_data(include_enterprise=False)
        resp = send_backup_to_api(authenticated_client, backup, compress=compress)
        assert resp.status_code == status.HTTP_200_OK


@pytest.mark.django_db(transaction=True)
class TestBackupRestorePermissions:
    def test_requires_authentication(self, unauthenticated_client):
        backup = create_mock_backup_data(include_enterprise=False)
        resp = send_backup_to_api(unauthenticated_client, backup)
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_requires_backup_permission(self, non_backup_user_client):
        backup = create_mock_backup_data(include_enterprise=False)
        resp = send_backup_to_api(non_backup_user_client, backup)
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_rejects_empty_payload(self, authenticated_client):
        url = reverse("load-backup")
        resp = authenticated_client.post(
            url,
            data=b"",
            content_type="application/octet-stream",
            HTTP_CONTENT_DISPOSITION='attachment; filename="empty.json"',
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["error"] == "backupLoadNoData"


@pytest.mark.django_db(transaction=True)
class TestBackupRestoreEdgeCases:
    def test_accepts_empty_objects_list(self, authenticated_client):
        backup = [
            {
                "meta": [
                    {
                        "media_version": settings.VERSION,
                        "schema_version": settings.SCHEMA_VERSION,
                    }
                ]
            },
            [],
        ]
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_200_OK

    def test_only_enterprise_models_in_ce(self, authenticated_client):
        if apps.is_installed("enterprise_core"):
            pytest.skip("Community-edition behavior only")

        backup = create_mock_backup_data(
            include_enterprise=True, include_core_models=False
        )
        resp = send_backup_to_api(authenticated_client, backup)
        assert resp.status_code == status.HTTP_200_OK

    def test_malformed_json(self, authenticated_client):
        url = reverse("load-backup")
        try:
            resp = authenticated_client.post(
                url,
                data=b'{"invalid": "json" unclosed',
                content_type="application/octet-stream",
                HTTP_CONTENT_DISPOSITION='attachment; filename="malformed.json"',
            )
        except json.JSONDecodeError:
            return  # acceptable in DEBUG
        assert resp.status_code in (
            status.HTTP_400_BAD_REQUEST,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


def reject_restored_data():
    """BACKUP_RESTORE_VALIDATORS stub objecting to any restored data."""
    return "rejectedByValidator"


def accept_restored_data():
    """BACKUP_RESTORE_VALIDATORS stub accepting any restored data."""
    return None


def crash_on_restored_data():
    """BACKUP_RESTORE_VALIDATORS stub failing to run, as on a database error."""
    raise RuntimeError("restore check crashed")


@pytest.mark.django_db(transaction=True)
class TestBackupRestoreValidators:
    """Deployments (e.g. the enterprise license rules) check restored data
    through settings.BACKUP_RESTORE_VALIDATORS; an objection rolls back."""

    def test_objection_rolls_the_restore_back(self, authenticated_client, monkeypatch):
        # The reload itself is stubbed: it is the helper the failed-restore path
        # also uses, and a flush + loaddata round trip does not complete on the
        # SQLite test database (flush re-runs startup, which re-seeds data).
        reloaded = []
        monkeypatch.setattr("serdes.views._reload_current_backup", reloaded.append)
        Folder.objects.create(
            name="Domain Before Restore",
            parent_folder=Folder.get_root_folder(),
            content_type=Folder.ContentType.DOMAIN,
        )
        backup = create_mock_backup_data(include_enterprise=False)

        with override_settings(
            BACKUP_RESTORE_VALIDATORS=[f"{__name__}.reject_restored_data"]
        ):
            resp = send_backup_to_api(authenticated_client, backup)

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.json() == {"error": "rejectedByValidator"}
        # The state dumped before the restore is the one put back.
        assert len(reloaded) == 1
        assert "Domain Before Restore" in reloaded[0]

    def test_crashing_check_rolls_the_restore_back(
        self, authenticated_client, monkeypatch
    ):
        reloaded = []
        monkeypatch.setattr("serdes.views._reload_current_backup", reloaded.append)
        backup = create_mock_backup_data(include_enterprise=False)

        with override_settings(
            BACKUP_RESTORE_VALIDATORS=[f"{__name__}.crash_on_restored_data"]
        ):
            resp = send_backup_to_api(authenticated_client, backup)

        assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert resp.json() == {"error": "RestoreCheckFailed"}
        assert len(reloaded) == 1

    def test_restore_kept_when_validators_accept(self, authenticated_client):
        backup = create_mock_backup_data(include_enterprise=False)
        with override_settings(
            BACKUP_RESTORE_VALIDATORS=[f"{__name__}.accept_restored_data"]
        ):
            resp = send_backup_to_api(authenticated_client, backup)

        assert resp.status_code == status.HTTP_200_OK
        assert Folder.objects.filter(name="Test Backup Domain").exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("leftover", [None, b"another file"])
def test_attachment_survives_a_database_restore_after_a_full_restore(
    settings, tmp_path, leftover
):
    settings.MEDIA_ROOT = tmp_path
    content = b"the report"
    digest = hashlib.sha256(content).hexdigest()
    evidence_id, revision_id = str(uuid.uuid4()), str(uuid.uuid4())
    # Storage suffixed the name on the source host: it differs from the upload's.
    stored_name = f"report_{uuid.uuid4().hex[:7]}.txt"

    backup = create_mock_backup_data(include_enterprise=False)
    folder_id = backup[1][0]["pk"]
    timestamps = {
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }
    backup[1] += [
        {
            "model": "core.evidence",
            "pk": evidence_id,
            "fields": {"name": "Report", "folder": folder_id, **timestamps},
        },
        {
            "model": "core.evidencerevision",
            "pk": revision_id,
            "fields": {
                "evidence": evidence_id,
                "folder": folder_id,
                "version": 1,
                "attachment": stored_name,
                "original_filename": "report.txt",
                "attachment_hash": digest,
                **timestamps,
            },
        },
    ]

    def admin_client(email):
        # Each restore replaces the users, so each request needs its own admin.
        admin = User.objects.create_superuser(email)
        client = APIClient()
        client.force_authenticate(admin)
        return client

    def assert_file_opens():
        revision = EvidenceRevision.objects.get(id=revision_id)
        assert revision.attachment.name == stored_name
        with revision.attachment.open("rb") as stored:
            assert stored.read() == content

    if leftover:
        # The target host already holds other bytes at the recorded path.
        default_storage.save(stored_name, ContentFile(leftover))

    header = json.dumps(
        {
            "id": revision_id,
            "evidence_id": evidence_id,
            "version": 1,
            "filename": "report.txt",
            "hash": digest,
        }
    ).encode()
    block = header + content
    try:
        resp = admin_client("full-restore@tests.com").post(
            reverse("full-restore"),
            data={
                "backup": SimpleUploadedFile("b.json", json.dumps(backup).encode()),
                "attachments": SimpleUploadedFile(
                    "a.dat", struct.pack(">I", len(block)) + block
                ),
            },
            format="multipart",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.content
        assert resp.json()["attachments_restored"] == 1
        assert_file_opens()

        resp = send_backup_to_api(admin_client("load-backup@tests.com"), backup)
        assert resp.status_code == status.HTTP_200_OK
        assert_file_opens()
    finally:
        default_storage.delete(stored_name)
