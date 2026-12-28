"""A custom role may not take a name starting with "BI-", which marks what is
builtin: its group on a domain is named after the role, and would be taken for
a builtin group."""

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse
from rest_framework import status

from iam.models import Folder, Role


def _payload(name):
    return {
        "name": name,
        "permissions": [Permission.objects.get(codename="view_folder").id],
        "folder": str(Folder.get_root_folder().id),
    }


@pytest.mark.django_db
class TestReservedRoleNames:
    @pytest.mark.parametrize("name", ["BI-UG-ADM", "BI-UG-ANA", "BI-UG-custom", "BI-x"])
    def test_a_name_marked_as_builtin_is_refused(self, admin_client, name):
        response = admin_client.post(
            reverse("roles-list"), _payload(name), format="json"
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert response.json() == {"name": ["roleNameReserved"]}
        assert not Role.objects.filter(name=name).exists()

    def test_a_rename_to_one_is_refused(self, admin_client):
        role = Role.objects.create(name="custom", folder=Folder.get_root_folder())
        response = admin_client.patch(
            reverse("roles-detail", args=[role.id]),
            {"name": "BI-UG-ADM"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        role.refresh_from_db()
        assert role.name == "custom"

    @pytest.mark.parametrize("name", ["BIA owner", "Big team", "UG-BI-ADM"])
    def test_another_name_is_accepted(self, admin_client, name):
        response = admin_client.post(
            reverse("roles-list"), _payload(name), format="json"
        )
        assert response.status_code == status.HTTP_201_CREATED, response.content

    def test_a_role_that_already_has_one_can_still_be_edited(self, admin_client):
        """Created before the rule: its permissions and description stay
        editable, with or without the name in the request."""
        role = Role.objects.create(name="BI-UG-custom", folder=Folder.get_root_folder())
        url = reverse("roles-detail", args=[role.id])

        response = admin_client.put(url, _payload("BI-UG-custom"), format="json")
        assert response.status_code == status.HTTP_200_OK, response.content
        response = admin_client.patch(url, {"description": "kept"}, format="json")
        assert response.status_code == status.HTTP_200_OK, response.content
        role.refresh_from_db()
        assert role.name == "BI-UG-custom" and role.description == "kept"
        assert role.permissions.filter(codename="view_folder").exists()
