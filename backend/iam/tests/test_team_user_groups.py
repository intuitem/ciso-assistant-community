"""User groups assigned to a team reach everyone in it (leader, deputies,
members), never a third party, and the administrator group cannot be one of
them; assigning a group to a team needs the same change_usergroup right as
direct membership."""

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import Actor, Team
from core.serializers import TeamWriteSerializer
from core.startup import startup
from iam.models import Folder, Role, RoleAssignment, ServiceAccount, User, UserGroup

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

    def test_people_change_is_checked_again_at_save(self, domains, monkeypatch):
        """A group assigned to the team after the request was validated must
        still refuse the people change."""
        member = User.objects.create_user(email="m@tests.com")
        team = Team.objects.create(name="team", folder=domains["a"])
        validate = TeamWriteSerializer.validate

        def validate_then_another_request_assigns(self, attrs):
            attrs = validate(self, attrs)
            team.user_groups.add(domains["group_b"])
            return attrs

        monkeypatch.setattr(
            TeamWriteSerializer, "validate", validate_then_another_request_assigns
        )
        response = domains["manager"].patch(
            _team_url(team), {"members": [str(member.id)]}, format="json"
        )

        assert response.status_code == 403
        assert response.json() == {"members": ["teamHasUserGroupsYouCannotManage"]}
        assert not team.members.exists()

    def test_edit_does_not_write_back_a_leader_replaced_meanwhile(
        self, domains, monkeypatch
    ):
        """An edit that does not touch the leader saves the team as it is now,
        not as it was loaded: a leader replaced meanwhile must stay replaced."""
        old_leader = User.objects.create_user(email="old@tests.com")
        new_leader = User.objects.create_user(email="new@tests.com")
        team = Team.objects.create(name="team", folder=domains["a"], leader=old_leader)
        team.user_groups.add(domains["group_a"])
        validate = TeamWriteSerializer.validate

        def validate_then_another_request_replaces_the_leader(self, attrs):
            attrs = validate(self, attrs)
            Team.objects.filter(pk=team.pk).update(leader=new_leader)
            return attrs

        monkeypatch.setattr(
            TeamWriteSerializer,
            "validate",
            validate_then_another_request_replaces_the_leader,
        )
        response = domains["manager"].patch(
            _team_url(team), {"name": "renamed"}, format="json"
        )

        assert response.status_code == 200, response.json()
        team.refresh_from_db()
        assert (team.name, team.leader) == ("renamed", new_leader)
        assert not _allowed(old_leader, domains["a"])

    @pytest.mark.parametrize("how", ["drops the group", "leaves the team", "deletes"])
    def test_domain_manager_cannot_lock_themselves_out_from_the_team(
        self, domains, how
    ):
        """The self-lockout guard of the group page, from the team form."""
        managers = UserGroup.objects.get(
            folder=domains["a"], name="BI-UG-DMA", builtin=True
        )
        through_team = User.objects.create_user(email="through-team@tests.com")
        other = User.objects.create_user(email="other@tests.com")
        team = Team.objects.create(name="managers", folder=domains["a"])
        team.user_groups.add(managers)
        team.members.add(through_team, other)
        client = APIClient()
        client.force_authenticate(user=through_team)

        if how == "deletes":
            response = client.delete(_team_url(team))
            refusal = {"error": "attemptToRemoveSelfFromDomainAdminGroup"}
        elif how == "drops the group":
            response = client.patch(_team_url(team), {"user_groups": []}, format="json")
            refusal = {"user_groups": ["attemptToRemoveSelfFromDomainAdminGroup"]}
        else:
            response = client.patch(
                _team_url(team), {"members": [str(other.id)]}, format="json"
            )
            refusal = {"members": ["attemptToRemoveSelfFromDomainAdminGroup"]}

        assert response.status_code == 403
        assert response.json() == refusal
        team.refresh_from_db()
        assert managers in team.user_groups.all()
        assert through_team in team.members.all()

    def test_domain_manager_keeping_the_group_another_way_may_change_the_team(
        self, domains
    ):
        managers = UserGroup.objects.get(
            folder=domains["a"], name="BI-UG-DMA", builtin=True
        )
        manager = User.objects.get(email="manager@tests.com")
        team = Team.objects.create(name="managers", folder=domains["a"])
        team.user_groups.add(managers)
        team.members.add(manager)

        # A direct member of the group: leaving the team costs them nothing.
        response = domains["manager"].patch(
            _team_url(team), {"members": []}, format="json"
        )
        assert response.status_code == 200, response.json()
        response = domains["manager"].patch(
            _team_url(team), {"user_groups": []}, format="json"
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


def _in_team(user, folder, *groups, position="members"):
    team = Team.objects.create(name=f"team of {user.email}", folder=folder)
    team.user_groups.add(*groups)
    if position == "leader":
        team.leader = user
        team.save()
    else:
        getattr(team, position).add(user)
    return team


@pytest.mark.django_db
class TestTeamUserGroupsOfUsers:
    """`team_user_groups` on a user: what the users list and the profile show."""

    def test_batch_lookup_follows_the_single_user_rules(self, setup):
        leader = User.objects.create_user(email="leader@tests.com")
        deputy = User.objects.create_user(email="deputy@tests.com")
        member = User.objects.create_user(email="member@tests.com")
        third_party = User.objects.create_user(
            email="tp@tests.com", is_third_party=True
        )
        admin_only = User.objects.create_user(email="adm@tests.com")
        outsider = User.objects.create_user(email="out@tests.com")
        _in_team(leader, setup["a"], setup["group_a"], position="leader")
        _in_team(deputy, setup["b"], setup["group_b"], position="deputies")
        both = _in_team(member, setup["a"], setup["group_a"], setup["group_b"])
        both.members.add(third_party)
        _in_team(admin_only, setup["a"], UserGroup.objects.get(name="BI-UG-ADM"))
        users = [leader, deputy, member, third_party, admin_only, outsider]

        assert Team.inherited_user_group_ids(user.pk for user in users) == {
            user.pk: set(Team.inherited_user_groups(user).values_list("pk", flat=True))
            for user in (leader, deputy, member)
        }

    @pytest.mark.parametrize("position", ["leader", "deputies", "members"])
    def test_shown_like_direct_groups(self, setup, admin_client, position):
        user = User.objects.create_user(email="u@tests.com")
        _in_team(user, setup["a"], setup["group_a"], position=position)

        detail = admin_client.get(reverse("users-detail", args=[user.id])).json()

        assert detail["user_groups"] == []
        assert detail["team_user_groups"] == [
            {
                "str": str(setup["group_a"]),
                "builtin": False,
                "id": str(setup["group_a"].id),
            }
        ]

    def test_only_the_groups_the_requester_may_view(self, domains):
        user = User.objects.create_user(email="u@tests.com")
        _in_team(user, domains["a"], domains["group_a"], domains["group_c"])

        detail = domains["manager"].get(reverse("users-detail", args=[user.id]))
        rows = domains["manager"].get(reverse("users-list")).json()["results"]

        visible = [str(domains["group_a"].id)]
        assert [g["id"] for g in detail.json()["team_user_groups"]] == visible
        row = next(row for row in rows if row["id"] == str(user.id))
        assert [g["id"] for g in row["team_user_groups"]] == visible

    def test_list_does_not_look_them_up_row_by_row(self, setup, admin_client):
        def queries_to_list():
            with CaptureQueriesContext(connection) as captured:
                response = admin_client.get(reverse("users-list"))
            assert response.status_code == 200
            return len(captured), response.json()["results"]

        for i in range(2):
            user = User.objects.create_user(email=f"first{i}@tests.com")
            _in_team(user, setup["a"], setup["group_a"])
        queries_to_list()  # warms the per-process caches
        few, _ = queries_to_list()

        for i in range(6):
            user = User.objects.create_user(email=f"more{i}@tests.com")
            _in_team(user, setup["a"], setup["group_a"], setup["group_b"])
        many, rows = queries_to_list()

        assert many == few
        assert sum(1 for row in rows if row["team_user_groups"]) == 8


def _members_url(group, action="add"):
    return reverse(f"user-groups-{action}-members", args=[group.id])


@pytest.mark.django_db
class TestAssignmentFromTheGroup:
    """The user group's add-members / remove-members, given teams."""

    def test_manager_assigns_their_group_to_a_team_they_edit(self, domains):
        member = User.objects.create_user(email="m@tests.com")
        team = Team.objects.create(name="team", folder=domains["a"])
        team.members.add(member)

        response = domains["manager"].post(
            _members_url(domains["group_a"]), {"teams": [str(team.id)]}, format="json"
        )

        assert response.status_code == 200, response.json()
        assert response.json()["teams"] == 1
        assert _allowed(member, domains["a"])

    def test_assigning_needs_the_right_to_edit_the_team(self, setup, domains):
        # A team in Global: the manager sees it and cannot edit it.
        team = Team.objects.create(name="global team", folder=setup["root"])
        newcomer = User.objects.create_user(email="new@tests.com")

        response = domains["manager"].post(
            _members_url(domains["group_a"]),
            {"teams": [str(team.id)], "users": [str(newcomer.id)]},
            format="json",
        )

        assert response.status_code == 403
        assert response.json() == {"error": "missingPermissionOnTeam"}
        assert not team.user_groups.exists()
        # Nothing of the request is applied, the users neither.
        assert not domains["group_a"].user_set.filter(pk=newcomer.pk).exists()

    def test_hidden_groups_of_the_team_are_kept(self, domains):
        team = Team.objects.create(name="team", folder=domains["a"])
        team.user_groups.add(domains["group_c"])

        response = domains["manager"].post(
            _members_url(domains["group_a"]), {"teams": [str(team.id)]}, format="json"
        )

        assert response.status_code == 200, response.json()
        assert set(team.user_groups.all()) == {domains["group_a"], domains["group_c"]}

    @pytest.mark.parametrize("other_request", ["assigns", "withdraws"])
    def test_assigning_writes_its_own_link_only(
        self, domains, monkeypatch, other_request
    ):
        """What another request changes on the team just before the write is
        neither undone nor brought back."""
        team = Team.objects.create(name="team", folder=domains["a"])
        if other_request == "withdraws":
            team.user_groups.add(domains["group_b"])

        def another_request():
            if other_request == "assigns":
                team.user_groups.add(domains["group_b"])
            else:
                team.user_groups.remove(domains["group_b"])

        # Whichever way the endpoint writes to the team.
        for write in ("save", "assign_user_group"):
            original = getattr(TeamWriteSerializer, write)

            def write_after_another_request(self, *args, _original=original, **kwargs):
                another_request()
                return _original(self, *args, **kwargs)

            monkeypatch.setattr(TeamWriteSerializer, write, write_after_another_request)

        response = domains["manager"].post(
            _members_url(domains["group_a"]), {"teams": [str(team.id)]}, format="json"
        )

        assert response.status_code == 200, response.json()
        expected = {domains["group_a"]}
        if other_request == "assigns":
            expected.add(domains["group_b"])
        assert set(team.user_groups.all()) == expected

    def test_domain_manager_cannot_take_the_group_off_their_own_team(self, domains):
        """The self-lockout guard of direct membership, through a team."""
        managers = UserGroup.objects.get(
            folder=domains["a"], name="BI-UG-DMA", builtin=True
        )
        team = Team.objects.create(name="managers", folder=domains["a"])
        team.user_groups.add(managers)
        through_team = User.objects.create_user(email="through-team@tests.com")
        team.members.add(through_team)
        client = APIClient()
        client.force_authenticate(user=through_team)

        response = client.post(
            _members_url(managers, "remove"), {"teams": [str(team.id)]}, format="json"
        )

        assert response.status_code == 403
        assert response.json() == {"error": "attemptToRemoveSelfFromDomainAdminGroup"}
        assert managers in team.user_groups.all()

        # Who keeps the group another way (here, directly) may still do it.
        team.members.add(User.objects.get(email="manager@tests.com"))
        response = domains["manager"].post(
            _members_url(managers, "remove"), {"teams": [str(team.id)]}, format="json"
        )
        assert response.status_code == 200, response.json()
        assert not team.user_groups.exists()

    def test_administrator_group_is_refused(self, setup, admin_client):
        team = Team.objects.create(name="team", folder=setup["a"])
        response = admin_client.post(
            _members_url(UserGroup.objects.get(name="BI-UG-ADM")),
            {"teams": [str(team.id)]},
            format="json",
        )
        assert response.status_code == 403
        assert response.json() == {"error": "administratorGroupCannotBeAssignedToTeam"}
        assert not team.user_groups.exists()

    def test_manager_takes_their_group_back_from_a_team_they_only_see(
        self, setup, domains
    ):
        team = Team.objects.create(name="global team", folder=setup["root"])
        team.user_groups.add(domains["group_a"], domains["group_c"])

        response = domains["manager"].post(
            _members_url(domains["group_a"], "remove"),
            {"teams": [str(team.id)]},
            format="json",
        )

        assert response.status_code == 200, response.json()
        assert set(team.user_groups.all()) == {domains["group_c"]}

    def test_picker_lists_the_teams_the_group_can_still_go_to(self, setup, domains):
        free = Team.objects.create(name="free", folder=domains["a"])
        taken = Team.objects.create(name="taken", folder=domains["a"])
        taken.user_groups.add(domains["group_a"])
        not_editable = Team.objects.create(name="global", folder=setup["root"])
        hidden_group = Team.objects.create(name="hidden", folder=domains["a"])
        hidden_group.user_groups.add(domains["group_c"])

        def listed(**params):
            response = domains["manager"].get(reverse("teams-autocomplete"), params)
            assert response.status_code == 200, response.json()
            return {row["id"] for row in response.json()["results"]}

        everything = {str(t.id) for t in (free, taken, not_editable, hidden_group)}
        assert listed() == everything
        assert listed(
            exclude_user_groups=str(domains["group_a"].id), editable="true"
        ) == {str(free.id), str(hidden_group.id)}
        # A group the requester cannot read excludes nothing.
        assert listed(exclude_user_groups=str(domains["group_c"].id)) == everything


OUTSIDERS = {
    "third party": "thirdPartyCannotJoinTeam",
    "service account": "serviceAccountCannotJoinTeam",
}


def _outsider(kind):
    if kind == "third party":
        return User.objects.create_user(email="tp@tests.com", is_third_party=True)
    account = User.objects.create_user(email="sa@tests.com")
    ServiceAccount.objects.create(
        name="sa", user=account, role=Role.objects.create(name="sa role")
    )
    return account


def _in_position(position, user):
    return str(user.id) if position == "leader" else [str(user.id)]


def _put_in(team, position, user):
    if position == "leader":
        team.leader = user
        team.save()
    else:
        getattr(team, position).add(user)


def _people(team):
    team = Team.objects.get(pk=team.pk)
    return {
        team.leader_id,
        *team.deputies.values_list("pk", flat=True),
        *team.members.values_list("pk", flat=True),
    } - {None}


@pytest.mark.django_db
@pytest.mark.parametrize("kind", OUTSIDERS)
@pytest.mark.parametrize("position", TeamWriteSerializer.PEOPLE_FIELDS)
class TestTeamPeople:
    """A team's leader, deputies and members are internal users. The form
    does not offer a third party or a service account; the API refuses them."""

    def test_refused_in_a_new_team(self, setup, admin_client, kind, position):
        outsider = _outsider(kind)

        response = admin_client.post(
            _team_url(),
            {
                "name": "team",
                "folder": str(setup["a"].id),
                position: _in_position(position, outsider),
            },
            format="json",
        )

        assert response.status_code == 403, response.json()
        assert OUTSIDERS[kind] in response.json()[position]
        assert not Team.objects.filter(name="team").exists()

    def test_refused_in_an_existing_team(self, setup, admin_client, kind, position):
        outsider = _outsider(kind)
        team = Team.objects.create(name="team", folder=setup["a"])

        response = admin_client.patch(
            _team_url(team),
            {position: _in_position(position, outsider)},
            format="json",
        )

        assert response.status_code == 403, response.json()
        assert OUTSIDERS[kind] in response.json()[position]
        assert _people(team) == set()

    def test_one_already_there_stays_through_an_edit_and_can_leave(
        self, setup, admin_client, kind, position
    ):
        outsider = _outsider(kind)
        team = Team.objects.create(name="team", folder=setup["a"])
        _put_in(team, position, outsider)

        echoed = admin_client.patch(
            _team_url(team),
            {"name": "renamed", position: _in_position(position, outsider)},
            format="json",
        )
        assert echoed.status_code == 200, echoed.json()
        assert _people(team) == {outsider.pk}

        emptied = admin_client.patch(
            _team_url(team),
            {position: None if position == "leader" else []},
            format="json",
        )
        assert emptied.status_code == 200, emptied.json()
        assert _people(team) == set()

    def test_one_taken_out_meanwhile_is_not_put_back(
        self, setup, admin_client, monkeypatch, kind, position
    ):
        """The rule holds on the team as it is at save: an edit validated while
        they were still there must not put them back."""
        outsider = _outsider(kind)
        team = Team.objects.create(name="team", folder=setup["a"])
        _put_in(team, position, outsider)
        validate = TeamWriteSerializer.validate

        def validate_then_another_request_takes_them_out(self, attrs):
            attrs = validate(self, attrs)
            if position == "leader":
                Team.objects.filter(pk=team.pk).update(leader=None)
            else:
                getattr(team, position).remove(outsider)
            return attrs

        monkeypatch.setattr(
            TeamWriteSerializer,
            "validate",
            validate_then_another_request_takes_them_out,
        )
        response = admin_client.patch(
            _team_url(team),
            {position: _in_position(position, outsider)},
            format="json",
        )

        assert response.status_code == 403, response.json()
        assert OUTSIDERS[kind] in response.json()[position]
        assert _people(team) == set()

    def test_cannot_move_to_another_position(self, setup, admin_client, kind, position):
        outsider = _outsider(kind)
        team = Team.objects.create(name="team", folder=setup["a"])
        _put_in(team, position, outsider)
        other = "members" if position != "members" else "deputies"

        response = admin_client.patch(
            _team_url(team), {other: [str(outsider.id)]}, format="json"
        )

        assert response.status_code == 403, response.json()
        assert OUTSIDERS[kind] in response.json()[other]


@pytest.mark.django_db
class TestServiceAccountAndUserGroups:
    def test_group_refuses_a_service_account(self, setup, admin_client):
        account = _outsider("service account")
        human = User.objects.create_user(email="human@tests.com")

        response = admin_client.post(
            _members_url(setup["group_a"]),
            {"users": [str(account.id), str(human.id)]},
            format="json",
        )

        assert response.status_code == 403, response.json()
        assert response.json() == {"error": "serviceAccountCannotJoinUserGroup"}
        assert not setup["group_a"].user_set.exists()

    def test_one_already_in_a_group_can_be_removed(self, setup, admin_client):
        account = _outsider("service account")
        setup["group_a"].user_set.add(account)

        response = admin_client.post(
            _members_url(setup["group_a"], "remove"),
            {"users": [str(account.id)]},
            format="json",
        )

        assert response.status_code == 200, response.json()
        assert not setup["group_a"].user_set.exists()
