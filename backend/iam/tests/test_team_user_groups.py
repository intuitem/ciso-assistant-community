"""User groups assigned to a team reach everyone in it (leader, deputies,
members), never a third party, and the administrator group cannot be one of
them; assigning a group to a team needs the same change_usergroup right as
direct membership."""

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import Actor, Team
from core.startup import startup
from iam.models import Folder, Role, RoleAssignment, User, UserGroup

GRANTED = "view_asset"


def _role(name, codenames):
    role = Role.objects.create(name=name)
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    return role


def _group(name, folder, role, *, builtin=False):
    group = UserGroup.objects.create(name=name, folder=folder, builtin=builtin)
    assignment = RoleAssignment.objects.create(
        role=role, user_group=group, folder=folder, is_recursive=True
    )
    assignment.perimeter_folders.add(folder)
    return group


def _allowed(user, folder, codename=GRANTED):
    user = User.objects.get(pk=user.pk)
    return RoleAssignment.is_access_allowed(
        user, Permission.objects.get(codename=codename), folder
    )


@pytest.fixture
def setup(db):
    startup(sender=None)
    root = Folder.get_root_folder()
    domain_a = Folder.objects.create(
        name="A", parent_folder=root, content_type=Folder.ContentType.DOMAIN
    )
    domain_b = Folder.objects.create(
        name="B", parent_folder=root, content_type=Folder.ContentType.DOMAIN
    )
    reader = _role("reader", [GRANTED, "view_folder"])
    return {
        "root": root,
        "a": domain_a,
        "b": domain_b,
        "reader": reader,
        "group_a": _group("readers A", domain_a, reader),
        "group_b": _group("readers B", domain_b, reader),
    }


@pytest.mark.django_db
class TestInheritance:
    @pytest.mark.parametrize("position", ["leader", "deputies", "members"])
    def test_everyone_in_the_team_inherits(self, setup, position):
        user = User.objects.create_user(email="u@tests.com")
        team = Team.objects.create(name="team", folder=setup["a"])
        team.user_groups.add(setup["group_a"])
        assert not _allowed(user, setup["a"])

        if position == "leader":
            team.leader = user
            team.save()
        else:
            getattr(team, position).add(user)

        assert _allowed(user, setup["a"])
        assert not _allowed(user, setup["b"])
        assert "reader" in User.objects.get(pk=user.pk).get_roles()

    def test_leaving_the_team_or_removing_the_group_revokes(self, setup):
        user = User.objects.create_user(email="u@tests.com")
        team = Team.objects.create(name="team", folder=setup["a"])
        team.user_groups.add(setup["group_a"])
        team.members.add(user)
        assert _allowed(user, setup["a"])

        team.members.remove(user)
        assert not _allowed(user, setup["a"])

        team.members.add(user)
        team.user_groups.remove(setup["group_a"])
        assert not _allowed(user, setup["a"])

    def test_third_party_and_inactive_users_inherit_nothing(self, setup):
        third_party = User.objects.create_user(
            email="tp@tests.com", is_third_party=True
        )
        inactive = User.objects.create_user(email="off@tests.com", is_active=False)
        team = Team.objects.create(name="team", folder=setup["a"])
        team.user_groups.add(setup["group_a"])
        team.members.add(third_party, inactive)

        assert not _allowed(third_party, setup["a"])
        assert not _allowed(inactive, setup["a"])
        assert "reader" not in third_party.get_roles()

    def test_administrator_group_is_never_inherited(self, setup):
        # Even if it reached a team outside the API (import, shell...).
        user = User.objects.create_user(email="u@tests.com")
        team = Team.objects.create(name="team", folder=setup["a"])
        team.user_groups.add(UserGroup.objects.get(name="BI-UG-ADM"))
        team.members.add(user)

        assert not user.is_admin()
        assert not _allowed(user, setup["root"], "change_folder")
        assert user not in User.get_admin_users()

    def test_builtin_group_grants_the_folder_default_role(self, setup):
        # Deepest nesting of the grant query (default role folders), which
        # SQLite rejects when subqueries nest too far.
        setup["a"].default_role = _role("default", ["view_requirementnode"])
        setup["a"].save()
        builtin = _group("builtin A", setup["a"], setup["reader"], builtin=True)
        user = User.objects.create_user(email="u@tests.com")
        team = Team.objects.create(name="team", folder=setup["a"], leader=user)
        team.user_groups.add(builtin)

        assert _allowed(user, setup["a"], "view_requirementnode")
        assert "view_requirementnode" in RoleAssignment.get_permissions_per_folder(
            User.objects.get(pk=user.pk)
        ).get(str(setup["a"].id), set())

    def test_listings_include_team_members(self, setup):
        leader = User.objects.create_user(email="leader@tests.com")
        deputy = User.objects.create_user(email="deputy@tests.com")
        member = User.objects.create_user(email="member@tests.com")
        third_party = User.objects.create_user(
            email="tp@tests.com", is_third_party=True
        )
        outsider = User.objects.create_user(email="out@tests.com")
        team = Team.objects.create(name="team", folder=setup["a"], leader=leader)
        team.deputies.add(deputy)
        team.members.add(member, third_party)
        team.user_groups.add(setup["group_a"])
        in_team = {leader, deputy, member}

        holders = set(
            RoleAssignment.users_with_permission_anywhere(
                Permission.objects.filter(codename=GRANTED)
            )
        )
        assert in_team <= holders
        assert third_party not in holders
        assert outsider not in holders

        folder_roles = setup["a"].get_user_roles()
        assert {user.pk for user in in_team} <= set(folder_roles)
        assert third_party.pk not in folder_roles
        assert outsider.pk not in folder_roles

    def test_team_actor_still_resolves_for_each_position(self, setup):
        leader = User.objects.create_user(email="leader@tests.com")
        deputy = User.objects.create_user(email="deputy@tests.com")
        member = User.objects.create_user(email="member@tests.com")
        team = Team.objects.create(name="team", folder=setup["a"], leader=leader)
        team.deputies.add(deputy)
        team.members.add(member)

        for user in (leader, deputy, member):
            assert Actor.objects.get(team=team) in Actor.get_all_for_user(user)


@pytest.fixture
def domains(setup):
    """Three domains with their builtin groups. The manager is the builtin
    domain manager of A, can see (not change) the groups of B, and cannot see
    the groups of C at all."""
    created = {}
    for name in ("A2", "B2", "C2"):
        folder = Folder.objects.create(
            name=name,
            parent_folder=setup["root"],
            content_type=Folder.ContentType.DOMAIN,
            create_iam_groups=True,
        )
        Folder.create_default_ug_and_ra(folder)
        created[name] = folder

    def readers(folder):
        return UserGroup.objects.get(folder=folder, name="BI-UG-AUD", builtin=True)

    user = User.objects.create_user(email="manager@tests.com")
    UserGroup.objects.get(
        folder=created["A2"], name="BI-UG-DMA", builtin=True
    ).user_set.add(user)
    viewer = RoleAssignment.objects.create(
        role=_role("group viewer", ["view_usergroup"]),
        user=user,
        folder=created["B2"],
    )
    viewer.perimeter_folders.add(created["B2"])
    client = APIClient()
    client.force_authenticate(user=user)
    return {
        "a": created["A2"],
        "group_a": readers(created["A2"]),
        "group_b": readers(created["B2"]),
        "group_c": readers(created["C2"]),
        "manager": client,
    }


@pytest.fixture
def admin_client(setup):
    admin = User.objects.create_superuser("admin@tests.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    client.force_authenticate(user=admin)
    return client


def _team_url(team=None):
    if team is None:
        return reverse("teams-list")
    return reverse("teams-detail", args=[team.id])


@pytest.mark.django_db
class TestAssignmentRights:
    def test_manager_assigns_a_group_they_manage(self, domains):
        member = User.objects.create_user(email="m@tests.com")
        response = domains["manager"].post(
            _team_url(),
            {
                "name": "team",
                "folder": str(domains["a"].id),
                "members": [str(member.id)],
                "user_groups": [str(domains["group_a"].id)],
            },
            format="json",
        )
        assert response.status_code == 201, response.json()
        assert _allowed(member, domains["a"])

    def test_manager_cannot_assign_a_group_they_only_see(self, domains):
        team = Team.objects.create(name="team", folder=domains["a"])
        response = domains["manager"].patch(
            _team_url(team),
            {"user_groups": [str(domains["group_b"].id)]},
            format="json",
        )
        assert response.status_code == 403
        assert response.json() == {
            "user_groups": ["missingPermissionToManageUserGroupMembership"]
        }
        assert not team.user_groups.exists()

    def test_manager_cannot_remove_a_group_they_only_see(self, domains):
        team = Team.objects.create(name="team", folder=domains["a"])
        team.user_groups.add(domains["group_a"], domains["group_b"])
        response = domains["manager"].patch(
            _team_url(team),
            {"user_groups": [str(domains["group_a"].id)]},
            format="json",
        )
        assert response.status_code == 403
        assert team.user_groups.count() == 2

    def test_manager_cannot_change_people_of_a_team_with_others_groups(self, domains):
        member = User.objects.create_user(email="m@tests.com")
        team = Team.objects.create(name="team", folder=domains["a"])
        team.user_groups.add(domains["group_b"])

        for field, value in (
            ("members", [str(member.id)]),
            ("deputies", [str(member.id)]),
            ("leader", str(member.id)),
        ):
            response = domains["manager"].patch(
                _team_url(team), {field: value}, format="json"
            )
            assert response.status_code == 403, field
            assert response.json() == {field: ["teamHasUserGroupsYouCannotManage"]}
        assert not Team.objects.get(pk=team.pk).members.exists()

        # Anything that does not change who is in the team stays allowed.
        response = domains["manager"].patch(
            _team_url(team), {"name": "renamed"}, format="json"
        )
        assert response.status_code == 200, response.json()

    def test_hidden_groups_survive_a_full_echo(self, domains):
        team = Team.objects.create(name="team", folder=domains["a"])
        team.user_groups.add(domains["group_a"], domains["group_c"])

        detail = domains["manager"].get(_team_url(team)).json()
        assert [g["id"] for g in detail["user_groups"]] == [str(domains["group_a"].id)]

        # The manager cannot see group C, so the form sends back group A only.
        response = domains["manager"].patch(
            _team_url(team),
            {"user_groups": [str(domains["group_a"].id)]},
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert response.json()["user_groups"] == [str(domains["group_a"].id)]
        assert set(team.user_groups.all()) == {domains["group_a"], domains["group_c"]}

    def test_filtering_by_a_hidden_group_matches_no_team(self, domains):
        team = Team.objects.create(name="team", folder=domains["a"])
        team.user_groups.add(domains["group_a"], domains["group_c"])

        def listed(group):
            response = domains["manager"].get(
                _team_url(), {"user_groups": str(group.id)}
            )
            assert response.status_code == 200, response.json()
            return [row["id"] for row in response.json()["results"]]

        assert listed(domains["group_a"]) == [str(team.id)]
        assert listed(domains["group_c"]) == []

    def test_deleting_a_team_needs_rights_on_its_groups(self, domains):
        own = Team.objects.create(name="own", folder=domains["a"])
        own.user_groups.add(domains["group_a"])
        foreign = Team.objects.create(name="foreign", folder=domains["a"])
        foreign.user_groups.add(domains["group_b"])

        response = domains["manager"].delete(_team_url(foreign))
        assert response.status_code == 403
        assert Team.objects.filter(pk=foreign.pk).exists()
        assert domains["manager"].delete(_team_url(own)).status_code == 204

    def test_administrator_group_cannot_be_assigned(self, setup, admin_client):
        team = Team.objects.create(name="team", folder=setup["a"])
        response = admin_client.patch(
            _team_url(team),
            {"user_groups": [str(UserGroup.objects.get(name="BI-UG-ADM").id)]},
            format="json",
        )
        assert response.status_code == 403
        assert response.json() == {
            "user_groups": ["administratorGroupCannotBeAssignedToTeam"]
        }

    def test_turning_off_iam_groups_is_blocked_while_a_team_has_one(
        self, domains, admin_client
    ):
        team = Team.objects.create(name="team", folder=domains["a"])
        team.user_groups.add(domains["group_a"])

        response = admin_client.patch(
            reverse("folders-detail", args=[domains["a"].id]),
            {"create_iam_groups": False},
            format="json",
        )
        assert response.status_code == 400
        assert response.json()["create_iam_groups"] == (
            "cannotDisableIamGroupsAssignedUsers"
        )
