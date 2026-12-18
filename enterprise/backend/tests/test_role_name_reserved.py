"""Custom role names cannot take the BI- prefix of built-in roles and groups: each
role names a user group per domain, and BI-UG-ADM is the administrator group."""

import pytest

from iam.models import Role, UserGroup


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
