"""Deleting a custom role removes the groups generated for it, unless something
is configured with one of them."""

import pytest
from django.urls import reverse
from rest_framework import status

from global_settings.models import GlobalSettings
from iam.models import Folder, Role, User, UserGroup
from portals.models import Portal


@pytest.fixture
def role(domain):
    role = Role.objects.create(name="custom", folder=Folder.get_root_folder())
    Folder.create_default_ug_and_ra(domain)
    return role


def _delete(client, role):
    return client.delete(reverse("roles-detail", args=[role.id]))


@pytest.mark.django_db
class TestRoleDeletion:
    def test_its_groups_go_with_it_even_with_members(self, admin_client, domain, role):
        group = UserGroup.objects.get(folder=domain, name="custom")
        group.user_set.add(User.objects.create_user("member@ee-tests.com"))
        others = UserGroup.objects.filter(folder=domain).exclude(pk=group.pk).count()

        assert _delete(admin_client, role).status_code == status.HTTP_204_NO_CONTENT
        assert not Role.objects.filter(pk=role.pk).exists()
        assert not UserGroup.objects.filter(pk=group.pk).exists()
        assert UserGroup.objects.filter(folder=domain).count() == others

    @pytest.mark.parametrize("use", ["portal", "sso"])
    def test_it_is_refused_while_something_is_configured_with_its_group(
        self, admin_client, domain, role, use
    ):
        group = UserGroup.objects.get(folder=domain, name="custom")
        if use == "portal":
            portal = Portal.objects.create(name="restricted", folder=domain)
            portal.audience_groups.add(group)
        else:
            GlobalSettings.objects.update_or_create(
                name=GlobalSettings.Names.SSO,
                defaults={"value": {"default_user_groups": [str(group.id)]}},
            )

        response = _delete(admin_client, role)
        assert response.status_code == status.HTTP_409_CONFLICT, response.content
        assert Role.objects.filter(pk=role.pk).exists()
        assert UserGroup.objects.filter(pk=group.pk).exists()
        assert role.roleassignment_set.filter(user_group=group).exists()
