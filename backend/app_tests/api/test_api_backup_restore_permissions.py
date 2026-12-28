"""Backup reads the database out; restore writes it back. A role holding only
`backup` must be able to export and nothing more."""

import pytest
from django.contrib.auth.models import Permission
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.startup import startup
from iam.models import Folder, Role, RoleAssignment, User, UserGroup

RESTORE_ENDPOINTS = (
    "/api/serdes/load-backup/",
    "/api/serdes/full-restore/",
    "/api/serdes/batch-upload-attachments/",
)


def _client_with(*codenames):
    startup(sender=None)
    root = Folder.get_root_folder()
    role = Role.objects.create(name="Backup operator")
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    group = UserGroup.objects.create(name="Backup operators", folder=root)
    assignment = RoleAssignment.objects.create(
        user_group=group, role=role, folder=root, is_recursive=True
    )
    assignment.perimeter_folders.add(root)
    user = User.objects.create_user("operator@tests.com")
    group.user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


@pytest.mark.django_db
class TestBackupWithoutRestore:
    @pytest.mark.parametrize("url", RESTORE_ENDPOINTS)
    def test_restore_endpoints_are_refused(self, url):
        client = _client_with("backup")

        assert client.post(url, {}, format="json").status_code == 403

    def test_export_is_allowed(self):
        client = _client_with("backup")

        assert client.get("/api/serdes/dump-db/").status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("url", RESTORE_ENDPOINTS)
def test_restore_permission_opens_the_restore_endpoints(url):
    client = _client_with("backup", "restore")

    assert client.post(url, {}, format="json").status_code != 403
