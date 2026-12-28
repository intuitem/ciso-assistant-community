"""Custom role names cannot take the BI- prefix of built-in roles and groups: each
role names a user group per domain, and BI-UG-ADM is the administrator group."""

import pytest

from iam.models import Role, RoleAssignment, UserGroup


@pytest.mark.django_db
class TestReservedRoleNamePrefix:
    @pytest.mark.parametrize("name", ["BI-UG-ADM", "bi-custom", "  BI-RL-ANA"])
    def test_refused_on_create(self, admin_client, domain, name):
        response = admin_client.post(
            "/api/roles/", {"name": name, "permissions": []}, format="json"
        )

        assert response.status_code == 400
        assert "roleNamePrefixReserved" in str(response.json())
        assert not UserGroup.objects.filter(folder=domain, name=name).exists()

    def test_refused_on_rename(self, admin_client):
        role = Role.objects.create(name="Auditors")

        response = admin_client.patch(
            f"/api/roles/{role.id}/", {"name": "BI-UG-ADM"}, format="json"
        )

        assert response.status_code == 400
        role.refresh_from_db()
        assert role.name == "Auditors"

    def test_existing_role_keeps_its_name(self, admin_client):
        """A role created before the rule stays editable."""
        role = Role.objects.create(name="BI-legacy")

        response = admin_client.patch(
            f"/api/roles/{role.id}/",
            {"name": "BI-legacy", "description": "edited"},
            format="json",
        )

        assert response.status_code == 200, response.content


@pytest.mark.django_db
class TestRoleGroupsAreItsOwn:
    """A role only creates and renames groups made for it, never another one."""

    def test_rename_leaves_a_group_shared_with_another_role(self, admin_client, admin):
        """A role created before the BI- rule may hold an assignment on the
        administrator group itself; renaming it must not rename that group."""
        admin_group = UserGroup.admin_groups().get()
        legacy = Role.objects.create(name="BI-UG-ADM")
        assignment = RoleAssignment.objects.create(
            user_group=admin_group, role=legacy, folder=admin_group.folder
        )
        assignment.perimeter_folders.add(admin_group.folder)

        response = admin_client.patch(
            f"/api/roles/{legacy.id}/", {"name": "Renamed"}, format="json"
        )

        assert response.status_code == 200, response.content
        admin_group.refresh_from_db()
        assert admin_group.name == "BI-UG-ADM"
        assert admin.is_admin()

    def test_rename_renames_the_role_own_groups(self, admin_client, domain):
        response = admin_client.post(
            "/api/roles/", {"name": "Auditors", "permissions": []}, format="json"
        )
        role_id = response.json()["id"]

        response = admin_client.patch(
            f"/api/roles/{role_id}/", {"name": "Reviewers"}, format="json"
        )

        assert response.status_code == 200, response.content
        assert UserGroup.objects.filter(folder=domain, name="Reviewers").exists()
        assert not UserGroup.objects.filter(name="Auditors").exists()

    def test_create_refuses_a_name_used_by_a_group(self, admin_client, domain):
        existing = UserGroup.objects.create(name="Auditors", folder=domain)

        response = admin_client.post(
            "/api/roles/", {"name": "Auditors", "permissions": []}, format="json"
        )

        assert response.status_code == 400
        assert "roleNameTakenByUserGroup" in str(response.json())
        assert not Role.objects.filter(name="Auditors").exists()
        assert not RoleAssignment.objects.filter(user_group=existing).exists()

    def test_rename_refuses_a_name_used_by_another_group(self, admin_client, domain):
        role_id = admin_client.post(
            "/api/roles/", {"name": "Auditors", "permissions": []}, format="json"
        ).json()["id"]
        UserGroup.objects.create(name="Reviewers", folder=domain)

        response = admin_client.patch(
            f"/api/roles/{role_id}/", {"name": "Reviewers"}, format="json"
        )

        assert response.status_code == 400
        assert "roleNameTakenByUserGroup" in str(response.json())
        assert Role.objects.get(id=role_id).name == "Auditors"
