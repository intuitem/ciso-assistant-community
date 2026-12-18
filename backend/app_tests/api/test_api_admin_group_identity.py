"""The administrator group is the built-in BI-UG-ADM group of the root folder.

Another group carrying the same name (a custom role of that name provisions one
per domain) must grant no administrator status, and must not count as an
administrator in the last-admin guards.
"""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.startup import startup
from iam.models import Folder, User, UserGroup


def _client(user):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


@pytest.fixture
def domain():
    startup(sender=None)
    folder = Folder.objects.create(
        name="Domain", parent_folder=Folder.get_root_folder(), create_iam_groups=True
    )
    Folder.create_default_ug_and_ra(folder)
    return folder


@pytest.fixture
def admin(domain):
    return User.objects.create_superuser("admin@tests.com")


@pytest.fixture
def look_alike(domain):
    """A domain group named like the administrator group, as a custom role of
    that name would create."""
    return UserGroup.objects.create(name="BI-UG-ADM", folder=domain, builtin=True)


@pytest.mark.django_db
class TestAdminGroupIdentity:
    def test_real_administrator_is_admin(self, admin):
        assert admin.is_admin()
        assert User.get_admin_users().filter(pk=admin.pk).exists()

    def test_look_alike_group_grants_nothing(self, admin, look_alike):
        member = User.objects.create_user("member@tests.com")
        look_alike.user_set.add(member)

        assert not member.is_admin()
        assert not User.get_admin_users().filter(pk=member.pk).exists()
        assert _client(member).get("/api/iam/connected-apps/all/").status_code == 403

    def test_look_alike_member_is_not_counted_as_last_admin(self, admin, look_alike):
        look_alike.user_set.add(User.objects.create_user("member@tests.com"))

        response = _client(admin).patch(
            f"/api/users/{admin.id}/", {"user_groups": []}, format="json"
        )

        assert response.status_code == 403
        assert admin.is_admin()

    def test_look_alike_group_is_not_protected_as_admin_group(self, admin, look_alike):
        member = User.objects.create_user("member@tests.com")
        look_alike.user_set.add(member)

        response = _client(admin).post(
            f"/api/user-groups/{look_alike.id}/remove-members/",
            {"users": [str(member.id)]},
            format="json",
        )

        assert response.status_code == 200
        assert not look_alike.user_set.filter(pk=member.pk).exists()

    def test_superuser_creation_ignores_look_alike_groups(self, look_alike):
        superuser = User.objects.create_superuser("second@tests.com")

        assert UserGroup.admin_groups().get().user_set.filter(pk=superuser.pk).exists()
        assert not look_alike.user_set.filter(pk=superuser.pk).exists()
