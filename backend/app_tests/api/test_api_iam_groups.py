"""A domain's IAM groups are created on first use; `create_iam_groups` forces them all.

See documentation/architecture/decisions/iam-groups-created-on-first-use.md.
"""

import pytest
from django.apps import apps
from django.contrib.auth.models import Permission
from django.urls import reverse
from knox.models import AuthToken
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from core.models import Team
from core.startup import startup
from global_settings.models import GlobalSettings
from iam.delegation import allows
from iam.mcp_inventory import OPERATIONS
from iam.models import (
    Folder,
    IdPGroup,
    Role,
    RoleAssignment,
    ServiceAccount,
    User,
    UserGroup,
)
from iam.sso.serializers import SSOSettingsWriteSerializer
from portals.models import Portal

DOMAIN_ROLES = (
    "BI-RL-AUD",
    "BI-RL-APP",
    "BI-RL-ANA",
    "BI-RL-DMA",
    "BI-RL-ADE",
    "BI-RL-TST",
)
CLEAN_URL = "folders-clean-unused-iam-groups"


def _domain(name, *, forced=False, parent=None) -> Folder:
    folder = Folder.objects.create(
        name=name,
        parent_folder=parent or Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
        create_iam_groups=forced,
    )
    Folder.create_default_ug_and_ra(folder)
    return folder


def _role(name) -> Role:
    return Role.objects.get(name=name)


def _group(folder, role_name) -> UserGroup:
    return Folder.get_or_create_iam_group(folder, _role(role_name))


def _client(user) -> APIClient:
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


def _member(folder, role_name, email) -> User:
    """A user holding `role_name` on `folder` through its IAM group."""
    user = User.objects.create_user(email)
    _group(folder, role_name).user_set.add(user)
    return user


def _rows(group):
    """What a group and its assignment are, whatever created them."""
    return (
        group.name,
        group.builtin,
        sorted(
            (
                assignment.role.name,
                assignment.builtin,
                assignment.is_recursive,
                assignment.folder_id,
                tuple(assignment.perimeter_folders.values_list("name", flat=True)),
            )
            for assignment in group.roleassignment_set.all()
        ),
    )


def _post_role(client, folder, role, extra=None):
    return client.post(
        reverse("folders-iam-groups", args=[folder.id]),
        {"role": str(role.id), **(extra or {})},
        format="json",
    )


@pytest.mark.django_db
class TestCreation:
    def test_a_domain_has_no_group_until_a_role_is_given(self, app_config):
        domain = _domain("on demand")
        assert not UserGroup.objects.filter(folder=domain).exists()

    def test_first_use_creates_what_the_flag_creates(self, app_config):
        forced = _domain("same name", forced=True)
        forced_rows = {
            _rows(g)[0]: _rows(g) for g in UserGroup.objects.filter(folder=forced)
        }
        assert len(forced_rows) == len(DOMAIN_ROLES)
        forced.delete()

        on_demand = _domain("same name")
        for role_name in DOMAIN_ROLES:
            group = _group(on_demand, role_name)
            assert _rows(group) == forced_rows[group.name]

    def test_a_second_use_creates_nothing(self, app_config):
        domain = _domain("twice")
        first = _group(domain, "BI-RL-ANA")
        assert _group(domain, "BI-RL-ANA") == first
        assert UserGroup.objects.filter(folder=domain).count() == 1
        assert RoleAssignment.objects.filter(user_group=first).count() == 1

    def test_a_custom_role_gets_a_group_named_after_it(self, app_config):
        role = Role.objects.create(name="Custom", folder=Folder.get_root_folder())
        forced = _domain("forced", forced=True)
        assert UserGroup.objects.filter(folder=forced, name="Custom").exists()
        group = Folder.get_or_create_iam_group(_domain("on demand"), role)
        assert (group.name, group.builtin) == ("Custom", True)

    @pytest.mark.parametrize("role_name", ["BI-RL-ADM", "BI-RL-TPR", "BI-RL-BSL"])
    def test_other_builtin_roles_are_refused(self, app_config, role_name):
        with pytest.raises(ValueError):
            _group(_domain("refused"), role_name)

    def test_a_service_account_role_is_refused(self, app_config):
        role = Role.objects.create(name="SA-x", folder=Folder.get_root_folder())
        user = User.objects.create_user("sa@tests.com")
        ServiceAccount.objects.create(user=user, role=role, name="sa")
        assert role not in Folder.iam_group_roles()
        with pytest.raises(ValueError):
            Folder.get_or_create_iam_group(_domain("refused"), role)
        assert not UserGroup.objects.filter(
            folder=_domain("forced", forced=True), name=role.name
        ).exists()

    def test_a_builtin_role_shared_by_service_accounts_is_listed_once(self, app_config):
        for index in range(2):
            ServiceAccount.objects.create(
                user=User.objects.create_user(f"sa{index}@tests.com"),
                role=_role("BI-RL-AUD"),
                name=f"sa{index}",
            )
        assert sorted(Folder.iam_group_roles().values_list("name", flat=True)) == (
            sorted(DOMAIN_ROLES)
        )

    def test_only_domains_get_groups(self, app_config):
        enclave = Folder.objects.create(
            name="workspace",
            parent_folder=_domain("host"),
            content_type=Folder.ContentType.ENCLAVE,
        )
        for folder in (Folder.get_root_folder(), enclave):
            with pytest.raises(ValueError):
                _group(folder, "BI-RL-ANA")


@pytest.mark.django_db
class TestFirstUseAction:
    def test_a_domain_manager_gets_the_group(self, app_config):
        domain = _domain("managed")
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        response = _post_role(_client(manager), domain, _role("BI-RL-ANA"))
        assert response.status_code == status.HTTP_200_OK, response.content
        group = UserGroup.objects.get(folder=domain, name="BI-UG-ANA")
        assert response.json()["id"] == str(group.id)
        assert response.json()["name"] == str(group)

    def test_the_right_on_the_groups_is_enough(self, app_config):
        """change_usergroup on the domain, as for membership: no right on the
        domain object itself is asked for."""
        domain = _domain("managed")
        role = Role.objects.create(name="Group manager", folder=domain)
        role.permissions.set(
            Permission.objects.filter(
                codename__in=["view_folder", "view_usergroup", "change_usergroup"]
            )
        )
        user = User.objects.create_user("groups@tests.com")
        assignment = RoleAssignment.objects.create(
            user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
        )
        assignment.perimeter_folders.add(domain)

        response = _post_role(_client(user), domain, _role("BI-RL-ANA"))
        assert response.status_code == status.HTTP_200_OK, response.content
        assert UserGroup.objects.filter(folder=domain, name="BI-UG-ANA").exists()

    def test_the_request_chooses_nothing_else(self, app_config):
        domain, other = _domain("managed"), _domain("other")
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        response = _post_role(
            _client(manager),
            domain,
            _role("BI-RL-ANA"),
            {
                "name": "mine",
                "builtin": False,
                "is_recursive": False,
                "folder": str(other.id),
                "perimeter_folders": [str(other.id)],
            },
        )
        assert response.status_code == status.HTTP_200_OK
        group = UserGroup.objects.get(pk=response.json()["id"])
        root_id = Folder.get_root_folder().id
        assert _rows(group) == (
            "BI-UG-ANA",
            True,
            [("BI-RL-ANA", True, True, root_id, ("managed",))],
        )
        assert group.folder == domain
        assert not UserGroup.objects.filter(folder=other).exists()

    def test_the_roles_are_listed_with_their_groups(self, app_config):
        domain = _domain("managed")
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        response = _client(manager).get(reverse("folders-iam-groups", args=[domain.id]))
        assert response.status_code == status.HTTP_200_OK
        listed = {row["role"]: row["user_group"] for row in response.json()}
        assert set(listed) == {str(_role(name).id) for name in DOMAIN_ROLES}
        manager_group = UserGroup.objects.get(folder=domain, name="BI-UG-DMA")
        assert listed.pop(str(_role("BI-RL-DMA").id)) == str(manager_group.id)
        assert set(listed.values()) == {None}

    def test_refused_without_the_right_on_the_domain(self, app_config):
        domain, other = _domain("managed"), _domain("other")
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        analyst = _member(other, "BI-RL-ANA", "analyst@tests.com")
        url = reverse("folders-iam-groups", args=[other.id])
        # The manager does not see the other domain; the analyst sees it and
        # holds no right on its groups.
        assert _client(manager).get(url).status_code == status.HTTP_404_NOT_FOUND
        assert _post_role(_client(manager), other, _role("BI-RL-ANA")).status_code in (
            status.HTTP_403_FORBIDDEN,
            status.HTTP_404_NOT_FOUND,
        )
        assert _client(analyst).get(url).status_code == status.HTTP_403_FORBIDDEN
        assert (
            _post_role(_client(analyst), other, _role("BI-RL-DMA")).status_code
            == status.HTTP_403_FORBIDDEN
        )
        assert UserGroup.objects.filter(folder=other).count() == 1

    def test_refused_outside_domains(self, authenticated_client, app_config):
        enclave = Folder.objects.create(
            name="workspace",
            parent_folder=_domain("host"),
            content_type=Folder.ContentType.ENCLAVE,
        )
        for folder in (Folder.get_root_folder(), enclave):
            before = UserGroup.objects.filter(folder=folder).count()
            response = _post_role(authenticated_client, folder, _role("BI-RL-ANA"))
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            assert response.json() == {"error": "iamGroupsOnlyInDomains"}
            assert UserGroup.objects.filter(folder=folder).count() == before

    @pytest.mark.parametrize("role_name", ["BI-RL-ADM", "BI-RL-TPR", "BI-RL-BSL"])
    def test_refused_for_a_role_generation_does_not_cover(
        self, authenticated_client, role_name
    ):
        domain = _domain("managed")
        response = _post_role(authenticated_client, domain, _role(role_name))
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"role": "iamGroupRoleNotAllowed"}
        assert not UserGroup.objects.filter(folder=domain).exists()

    @pytest.mark.parametrize("role", [None, "", "not-a-uuid", 12, ["x"]])
    def test_refused_for_a_malformed_role(self, authenticated_client, role):
        domain = _domain("managed")
        response = authenticated_client.post(
            reverse("folders-iam-groups", args=[domain.id]),
            {"role": role},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not UserGroup.objects.filter(folder=domain).exists()

    def test_out_of_reach_of_an_mcp_token(self):
        """Neither route is in the inventory of what an AI app may call, and the
        rights they check are refused to a token whatever its connection allows."""
        names = {name for _, name in OPERATIONS}
        assert not {"folders-iam-groups", CLEAN_URL} & names
        everything = type(
            "Access", (), {"actions": ["read", "create", "update", "delete"]}
        )
        for codename in ("change_usergroup", "delete_usergroup", "change_folder"):
            assert not allows(codename, everything)


@pytest.mark.django_db
class TestNameTakenByAnotherGroup:
    """A group found under the generated name is the role's only if generation
    made it. Any other group is left alone: giving it the role would give the
    role to whoever is in it."""

    def test_an_ordinary_group_is_not_given_the_role(self, authenticated_client):
        domain = _domain("on demand")
        plain = UserGroup.objects.create(name="BI-UG-ANA", folder=domain)
        member = User.objects.create_user("member@tests.com")
        plain.user_set.add(member)

        response = _post_role(authenticated_client, domain, _role("BI-RL-ANA"))
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert response.json() == {"error": "iamGroupNameTaken"}
        plain.refresh_from_db()
        assert not plain.builtin
        assert not plain.roleassignment_set.exists()
        assert UserGroup.objects.filter(folder=domain).count() == 1

    def test_the_group_of_another_role_is_not_given_the_role(
        self, authenticated_client
    ):
        """A custom role named as the group of a built-in role."""
        domain = _domain("on demand")
        analysts = _group(domain, "BI-RL-ANA")
        custom = Role.objects.create(name="BI-UG-ANA", folder=Folder.get_root_folder())

        response = _post_role(authenticated_client, domain, custom)
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert [a.role.name for a in analysts.roleassignment_set.all()] == ["BI-RL-ANA"]

    def test_a_group_with_an_extra_assignment_is_still_the_role_s(self, app_config):
        domain = _domain("on demand")
        group = _group(domain, "BI-RL-ANA")
        RoleAssignment.objects.create(
            user_group=group, role=_role("BI-RL-AUD"), folder=Folder.get_root_folder()
        )
        assert _group(domain, "BI-RL-ANA") == group

    def test_first_use_leaves_an_existing_assignment_as_it_was_set(
        self, authenticated_client
    ):
        """Asking for a group is not a right to change what it gives."""
        domain, other = _domain("on demand"), _domain("other")
        group = _group(domain, "BI-RL-ANA")
        assignment = group.roleassignment_set.get()
        RoleAssignment.objects.filter(pk=assignment.pk).update(is_recursive=False)
        assignment.perimeter_folders.set([other])

        response = _post_role(authenticated_client, domain, _role("BI-RL-ANA"))
        assert response.status_code < 300, response.content
        assignment.refresh_from_db()
        assert not assignment.is_recursive
        assert list(assignment.perimeter_folders.all()) == [other]

    def test_forced_creation_puts_back_what_generation_gives(self, app_config):
        domain = _domain("forced", forced=True)
        assignment = _group(domain, "BI-RL-ANA").roleassignment_set.get()
        RoleAssignment.objects.filter(pk=assignment.pk).update(is_recursive=False)
        assignment.perimeter_folders.clear()

        Folder.create_default_ug_and_ra(domain)
        assignment.refresh_from_db()
        assert assignment.is_recursive
        assert list(assignment.perimeter_folders.all()) == [domain]

    def test_forced_creation_skips_the_taken_name_only(self, app_config):
        domain = Folder.objects.create(
            name="forced",
            parent_folder=Folder.get_root_folder(),
            content_type=Folder.ContentType.DOMAIN,
            create_iam_groups=True,
        )
        plain = UserGroup.objects.create(name="BI-UG-ANA", folder=domain)
        Folder.create_default_ug_and_ra(domain)
        plain.refresh_from_db()
        assert not plain.builtin and not plain.roleassignment_set.exists()
        assert UserGroup.objects.filter(folder=domain, builtin=True).count() == (
            len(DOMAIN_ROLES) - 1
        )


def _last_migrated_app():
    """The sender `startup` waits for before it does anything."""
    return [c for c in apps.get_app_configs() if c.models_module is not None][-1]


def _unused(domain) -> set[str]:
    return set(Folder.unused_iam_groups([domain]).values_list("name", flat=True))


@pytest.mark.django_db
class TestInUse:
    def test_an_empty_generated_group_is_unused(self, app_config):
        domain = _domain("forced", forced=True)
        assert len(_unused(domain)) == len(DOMAIN_ROLES)

    def test_a_user_an_idp_group_or_a_team_makes_it_used(self, app_config):
        domain = _domain("forced", forced=True)
        _member(domain, "BI-RL-AUD", "reader@tests.com")
        idp_group = IdPGroup.objects.create(name="idp")
        idp_group.user_groups.add(_group(domain, "BI-RL-APP"))
        team = Team.objects.create(name="team", folder=domain)
        team.user_groups.add(_group(domain, "BI-RL-ANA"))
        assert _unused(domain) == {"BI-UG-DMA", "BI-UG-ADE", "BI-UG-TST"}

    def test_being_the_audience_of_a_portal_makes_it_used(self, authenticated_client):
        """Without its last audience group a portal is open to everyone, so the
        group must survive the cleanup and the flag being turned off, members or
        not."""
        domain = _domain("forced", forced=True)
        portal = Portal.objects.create(name="restricted", folder=domain)
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))
        assert "BI-UG-AUD" not in _unused(domain)

        assert authenticated_client.post(reverse(CLEAN_URL)).status_code == 200
        assert [g.name for g in portal.audience_groups.all()] == ["BI-UG-AUD"]
        domain.refresh_from_db()
        assert not domain.create_iam_groups

    def test_every_relation_to_a_group_counts_as_a_use(self, app_config):
        """The rule reads the relations from the models: none can be forgotten."""
        relations = {
            relation.related_model._meta.label
            for relation in UserGroup._meta.related_objects
        }
        assert {"portals.Portal", "core.QuickFormPublication"} <= relations
        condition = str(UserGroup.objects.filter(UserGroup.uses()).query)
        for label in relations - {"iam.RoleAssignment"}:
            model = apps.get_model(label)
            assert f'"{model._meta.db_table}"' in condition, label

    def test_an_edited_assignment_makes_it_used(self, app_config):
        """Only the assignment generation gave may go with an empty group."""
        domain = _domain("forced", forced=True)
        assignment = _group(domain, "BI-RL-AUD").roleassignment_set.get()
        assignment.role = _role("BI-RL-ANA")
        assignment.save()
        not_recursive = _group(domain, "BI-RL-APP").roleassignment_set.get()
        RoleAssignment.objects.filter(pk=not_recursive.pk).update(is_recursive=False)
        assert _unused(domain) == {"BI-UG-ANA", "BI-UG-DMA", "BI-UG-ADE", "BI-UG-TST"}

    def test_an_sso_default_listing_makes_it_used(self, app_config):
        domain = _domain("forced", forced=True)
        sso, _ = GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.SSO, defaults={"value": {}}
        )
        sso.value = {
            **sso.value,
            "default_user_groups": [str(_group(domain, "BI-RL-AUD").id)],
        }
        sso.save()
        assert "BI-UG-AUD" not in _unused(domain)
        assert "BI-UG-ANA" in _unused(domain)

    def test_a_group_removed_before_the_sso_save_is_refused_there(self, app_config):
        """The save checks its default groups again under the lock it shares
        with the cleanup, so it cannot store the id of a group removed since."""
        GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.SSO, defaults={"value": {}}
        )
        domain = _domain("on demand")
        group = _group(domain, "BI-RL-AUD")
        serializer = SSOSettingsWriteSerializer(
            data={"default_user_groups": [str(group.id)]}
        )
        assert serializer.is_valid(), serializer.errors
        assert Folder.delete_unused_iam_groups([domain.pk]) == {domain.pk: 1}

        with pytest.raises(ValidationError) as refused:
            serializer.update(None, serializer.validated_data)
        assert "default_user_groups" in refused.value.detail
        stored = GlobalSettings.objects.get(name=GlobalSettings.Names.SSO).value
        assert str(group.id) not in stored.get("default_user_groups", [])

    def test_more_than_its_generated_assignment_makes_it_used(self, app_config):
        domain, other = _domain("forced", forced=True), _domain("other")
        widened = _group(domain, "BI-RL-AUD")
        widened.roleassignment_set.get().perimeter_folders.add(other)
        extra = RoleAssignment.objects.create(
            user_group=_group(domain, "BI-RL-APP"),
            role=_role("BI-RL-AUD"),
            folder=Folder.get_root_folder(),
        )
        extra.perimeter_folders.add(domain)
        assert _unused(domain) == {
            "BI-UG-ANA",
            "BI-UG-DMA",
            "BI-UG-ADE",
            "BI-UG-TST",
        }

    def test_a_group_made_by_hand_is_never_unused(self, app_config):
        domain = _domain("by hand")
        UserGroup.objects.create(name="by hand", folder=domain)
        assert _unused(domain) == set()


@pytest.mark.django_db
class TestFlagOff:
    def _patch(self, client, domain, value):
        return client.patch(
            reverse("folders-detail", args=[domain.id]),
            {"create_iam_groups": value},
            format="json",
        )

    def test_turning_the_flag_off_keeps_the_groups_in_use(self, authenticated_client):
        domain = _domain("forced", forced=True)
        reader = _member(domain, "BI-RL-AUD", "reader@tests.com")
        response = self._patch(authenticated_client, domain, False)
        assert response.status_code == status.HTTP_200_OK, response.content
        assert [g.name for g in UserGroup.objects.filter(folder=domain)] == [
            "BI-UG-AUD"
        ]
        assert reader.user_groups.filter(folder=domain).exists()
        assert (
            not RoleAssignment.objects.filter(
                perimeter_folders=domain, user_group__isnull=False
            )
            .exclude(user_group__folder=domain)
            .exists()
        )

    def test_turning_the_flag_on_completes_the_groups(self, authenticated_client):
        domain = _domain("on demand")
        kept = _group(domain, "BI-RL-AUD")
        assert self._patch(authenticated_client, domain, True).status_code == 200
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)
        assert UserGroup.objects.get(folder=domain, name="BI-UG-AUD") == kept


@pytest.mark.django_db
class TestCleanUnusedGroups:
    def test_it_removes_the_unused_groups_and_keeps_the_others(
        self, authenticated_client
    ):
        forced, on_demand = _domain("forced", forced=True), _domain("on demand")
        reader = _member(forced, "BI-RL-AUD", "reader@tests.com")
        _group(on_demand, "BI-RL-ANA")
        by_hand = UserGroup.objects.create(name="by hand", folder=on_demand)
        global_groups = UserGroup.objects.filter(
            folder=Folder.get_root_folder()
        ).count()
        expected = {"groups": len(DOMAIN_ROLES), "domains": 1}

        url = reverse(CLEAN_URL)
        assert authenticated_client.get(url).json() == expected
        assert UserGroup.objects.filter(folder=forced).count() == len(DOMAIN_ROLES)

        response = authenticated_client.post(url)
        assert response.status_code == status.HTTP_200_OK, response.content
        assert response.json() == expected
        assert [g.name for g in UserGroup.objects.filter(folder=forced)] == [
            "BI-UG-AUD"
        ]
        assert reader.user_groups.filter(folder=forced).exists()
        assert list(UserGroup.objects.filter(folder=on_demand)) == [by_hand]
        assert not RoleAssignment.objects.filter(
            user_group__isnull=True, user__isnull=True
        ).exists()
        assert (
            UserGroup.objects.filter(folder=Folder.get_root_folder()).count()
            == global_groups
        )
        assert authenticated_client.get(url).json() == {"groups": 0, "domains": 0}

    def test_startup_does_not_create_them_again(self, authenticated_client):
        forced = _domain("forced", forced=True)
        full = _domain("all used", forced=True)
        for index, role_name in enumerate(DOMAIN_ROLES):
            _member(full, role_name, f"user{index}@tests.com")

        assert authenticated_client.post(reverse(CLEAN_URL)).status_code == 200
        forced.refresh_from_db()
        full.refresh_from_db()
        assert not forced.create_iam_groups
        # Nothing was removed there, so its groups stay forced.
        assert full.create_iam_groups

        # A forced domain that lost a group shows that startup did run its
        # backfill: it only does for the last app with models, as post_migrate
        # sends it.
        UserGroup.objects.get(folder=full, name="BI-UG-ADE").delete()
        startup(sender=_last_migrated_app())
        assert UserGroup.objects.filter(folder=full).count() == len(DOMAIN_ROLES)
        assert not UserGroup.objects.filter(folder=forced).exists()

    def test_it_stays_inside_the_domains_the_caller_manages(self, app_config):
        mine, other = _domain("mine", forced=True), _domain("other", forced=True)
        manager = _member(mine, "BI-RL-DMA", "dm@tests.com")
        client = _client(manager)

        expected = {"groups": len(DOMAIN_ROLES) - 1, "domains": 1}
        assert client.get(reverse(CLEAN_URL)).json() == expected
        assert client.post(reverse(CLEAN_URL)).json() == expected
        assert [g.name for g in UserGroup.objects.filter(folder=mine)] == ["BI-UG-DMA"]
        assert UserGroup.objects.filter(folder=other).count() == len(DOMAIN_ROLES)
        other.refresh_from_db()
        assert other.create_iam_groups

    def test_refused_to_someone_who_manages_no_domain(self, app_config):
        domain = _domain("forced", forced=True)
        analyst = _member(domain, "BI-RL-ANA", "analyst@tests.com")
        client = _client(analyst)
        assert client.get(reverse(CLEAN_URL)).status_code == status.HTTP_403_FORBIDDEN
        assert client.post(reverse(CLEAN_URL)).status_code == status.HTTP_403_FORBIDDEN
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)


@pytest.mark.django_db
class TestCleanupUnderLock:
    """What the cleanup decides on is what it locked: a group created, or come
    into use, after that is neither removed nor a reason to change its domain."""

    def test_a_group_that_was_not_locked_is_left_alone(self, app_config, monkeypatch):
        domain = _domain("forced", forced=True)
        monkeypatch.setattr(UserGroup, "lock_before_removal", lambda groups: [])
        assert Folder.delete_unused_iam_groups([domain.pk]) == {}
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)

    def test_the_flag_stays_where_nothing_was_removed(
        self, authenticated_client, monkeypatch
    ):
        kept, cleaned = _domain("kept", forced=True), _domain("cleaned", forced=True)
        real = Folder.unused_iam_groups
        # As if every group of `kept` came into use after the preview.
        monkeypatch.setattr(
            Folder,
            "unused_iam_groups",
            lambda folders: real(folders).exclude(folder=kept),
        )
        response = authenticated_client.post(reverse(CLEAN_URL))
        assert response.json() == {"groups": len(DOMAIN_ROLES), "domains": 1}
        kept.refresh_from_db()
        cleaned.refresh_from_db()
        assert kept.create_iam_groups and not cleaned.create_iam_groups


def _delete(client, folder):
    return client.delete(reverse("folders-detail", args=[folder.id]))


def _blocking(client, folder) -> list[str]:
    preview = client.get(reverse("folders-cascade-info", args=[folder.id])).json()
    return [blocker["name"] for blocker in preview["blocked"]["related_objects"]]


@pytest.mark.django_db
class TestDomainDeletionAndAudiences:
    """Left without its last audience group, a portal or a quick form is open to
    everyone: a domain is not deleted while one of its groups is the audience
    of an object that would outlive it."""

    def test_a_domain_whose_group_is_an_audience_elsewhere_is_kept(
        self, authenticated_client
    ):
        domain = _domain("leaf")
        group = _group(domain, "BI-RL-AUD")
        portal = Portal.objects.create(
            name="restricted", folder=Folder.get_root_folder()
        )
        portal.audience_groups.add(group)

        assert _blocking(authenticated_client, domain) == ["restricted"]
        response = _delete(authenticated_client, domain)
        assert response.status_code == status.HTTP_409_CONFLICT, response.content
        assert "restricted" in response.json()["detail"]
        assert Folder.objects.filter(pk=domain.pk).exists()
        assert list(portal.audience_groups.all()) == [group]

    def test_a_group_of_a_sub_domain_keeps_the_parent_too(self, authenticated_client):
        parent = _domain("parent")
        portal = Portal.objects.create(
            name="restricted", folder=Folder.get_root_folder()
        )
        portal.audience_groups.add(_group(_domain("child", parent=parent), "BI-RL-AUD"))

        assert _blocking(authenticated_client, parent) == ["restricted"]
        response = _delete(authenticated_client, parent)
        assert response.status_code == status.HTTP_409_CONFLICT, response.content
        assert Folder.objects.filter(pk=parent.pk).exists()

    def test_a_portal_deleted_with_the_domain_does_not_keep_it(
        self, authenticated_client
    ):
        parent = _domain("parent")
        portal = Portal.objects.create(name="inside", folder=parent)
        portal.audience_groups.add(_group(_domain("child", parent=parent), "BI-RL-AUD"))

        assert _blocking(authenticated_client, parent) == []
        response = _delete(authenticated_client, parent)
        assert response.status_code == status.HTTP_204_NO_CONTENT, response.content
        assert not Portal.objects.filter(pk=portal.pk).exists()

    def test_people_in_its_groups_do_not_keep_it(self, authenticated_client):
        domain = _domain("leaf")
        reader = _member(domain, "BI-RL-AUD", "reader@tests.com")

        assert _blocking(authenticated_client, domain) == []
        response = _delete(authenticated_client, domain)
        assert response.status_code == status.HTTP_204_NO_CONTENT, response.content
        assert not reader.user_groups.exists()

    def test_a_domain_whose_group_is_an_sso_default_is_kept(self, authenticated_client):
        """A first SSO sign-in fails on a default group that no longer exists."""
        domain = _domain("leaf")
        sso, _ = GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.SSO, defaults={"value": {}}
        )
        sso.value = {
            **sso.value,
            "default_user_groups": [str(_group(domain, "BI-RL-AUD").id)],
        }
        sso.save()

        assert _blocking(authenticated_client, domain) == ["sso"]
        response = _delete(authenticated_client, domain)
        assert response.status_code == status.HTTP_409_CONFLICT, response.content
        assert "(sso)" in response.json()["detail"]

        sso.value = {**sso.value, "default_user_groups": []}
        sso.save()
        assert _blocking(authenticated_client, domain) == []
        response = _delete(authenticated_client, domain)
        assert response.status_code == status.HTTP_204_NO_CONTENT, response.content

    def test_a_blocker_the_caller_cannot_see_is_counted_not_named(self, app_config):
        """The dialog must not offer a deletion that will be refused."""
        domain = _domain("leaf")
        portal = Portal.objects.create(name="restricted", folder=_domain("sibling"))
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))
        manager = _client(_member(domain, "BI-RL-DMA", "manager@tests.com"))

        preview = manager.get(reverse("folders-cascade-info", args=[domain.id])).json()
        assert preview["blocked"]["count"] == 1
        assert preview["blocked"]["hidden_count"] == 1
        assert preview["blocked"]["related_objects"] == []
        response = _delete(manager, domain)
        assert response.status_code == status.HTTP_409_CONFLICT, response.content
        assert "restricted" not in response.json()["detail"]
        assert Folder.objects.filter(pk=domain.pk).exists()

    def test_a_blocker_in_a_visible_domain_still_needs_its_view_right(self, app_config):
        """Seeing the domain a blocker is in does not give the right to read it."""
        domain, sibling = _domain("leaf"), _domain("sibling")
        portal = Portal.objects.create(name="restricted", folder=sibling)
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))
        user = _member(domain, "BI-RL-DMA", "manager@tests.com")
        role = Role.objects.create(name="sees the domain only")
        role.permissions.add(Permission.objects.get(codename="view_folder"))
        assignment = RoleAssignment.objects.create(
            user=user, role=role, folder=Folder.get_root_folder()
        )
        assignment.perimeter_folders.add(sibling)
        manager = _client(user)

        folders = manager.get(reverse("folders-list") + "?limit=100").json()
        assert "sibling" in [row["name"] for row in folders["results"]]
        preview = manager.get(reverse("folders-cascade-info", args=[domain.id])).json()
        assert preview["blocked"]["count"] == 1
        assert preview["blocked"]["hidden_count"] == 1
        assert preview["blocked"]["related_objects"] == []
        # Nor as an object that loses its link to the deleted group.
        assert "restricted" not in str(preview)
        assert str(portal.id) not in str(preview)

    def test_a_batch_delete_is_refused_as_well(self, authenticated_client):
        domain = _domain("leaf")
        portal = Portal.objects.create(
            name="restricted", folder=Folder.get_root_folder()
        )
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))

        authenticated_client.post(
            reverse("folders-batch-action"),
            {"action": "delete", "ids": [str(domain.id)]},
            format="json",
        )
        assert Folder.objects.filter(pk=domain.pk).exists()
        assert portal.audience_groups.count() == 1


def _names(response) -> list[str]:
    return [row["name"] for row in response.json()["results"]]


@pytest.mark.django_db
class TestGroupsOfADomainInPickers:
    """A picker that gives access shows a domain, then every group that can be
    given on it: the ones not created yet are listed on request, for that
    domain, and created when picked."""

    @staticmethod
    def _url(route, folder, extra=""):
        query = f"?folder={folder.id}&include_uncreated=true&limit=100{extra}"
        return reverse(route) + query

    @pytest.mark.parametrize("route", ["user-groups-list", "user-groups-autocomplete"])
    def test_they_are_listed_with_the_groups_that_exist(self, app_config, route):
        domain = _domain("managed")
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        existing = UserGroup.objects.get(folder=domain, name="BI-UG-DMA")

        response = _client(manager).get(self._url(route, domain))
        assert response.status_code == status.HTTP_200_OK, response.content
        rows = {row["name"]: row for row in response.json()["results"]}
        assert len(rows) == len(DOMAIN_ROLES)
        assert rows[str(existing)]["id"] == str(existing.id)
        analyst = rows["managed - Analyst"]
        assert analyst["id"] == f"{domain.id}:{_role('BI-RL-ANA').id}"
        assert analyst["folder"]["id"] == str(domain.id)
        # Listing them creates nothing.
        assert UserGroup.objects.filter(folder=domain).count() == 1

    def test_the_id_says_what_to_ask_for(self, app_config):
        domain = _domain("managed")
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        client = _client(manager)
        url = self._url("user-groups-list", domain, "&search=reader")
        (row,) = client.get(url).json()["results"]
        folder_id, role_id = row["id"].split(":")

        created = client.post(
            reverse("folders-iam-groups", args=[folder_id]),
            {"role": role_id},
            format="json",
        ).json()
        assert created["name"] == row["name"] == "managed - Reader"
        (row,) = client.get(url).json()["results"]
        assert row["id"] == created["id"]

    def test_only_on_a_domain_the_caller_manages(self, app_config):
        mine, other = _domain("mine"), _domain("other", forced=True)
        manager = _member(mine, "BI-RL-DMA", "dm@tests.com")
        analyst = _member(other, "BI-RL-ANA", "analyst@tests.com")

        assert _names(_client(manager).get(self._url("user-groups-list", other))) == []
        # The analyst sees the groups of the domain, and is offered no other.
        rows = _client(analyst).get(self._url("user-groups-list", other)).json()
        assert len(rows["results"]) == len(DOMAIN_ROLES)
        assert all(":" not in row["id"] for row in rows["results"])

    def test_global_and_workspaces_only_have_the_groups_that_exist(
        self, authenticated_client
    ):
        root = Folder.get_root_folder()
        enclave = Folder.objects.create(
            name="workspace",
            parent_folder=_domain("host"),
            content_type=Folder.ContentType.ENCLAVE,
        )
        on_root = authenticated_client.get(self._url("user-groups-list", root)).json()
        assert len(on_root["results"]) == UserGroup.objects.filter(folder=root).count()
        assert all(":" not in row["id"] for row in on_root["results"])
        assert (
            _names(authenticated_client.get(self._url("user-groups-list", enclave)))
            == []
        )

    def test_never_without_a_domain_nor_on_a_lookup_by_id(self, authenticated_client):
        domain = _domain("managed")
        for route in ("user-groups-list", "user-groups-autocomplete"):
            for query in ("?limit=100", "?include_uncreated=true&limit=100"):
                names = _names(authenticated_client.get(reverse(route) + query))
                assert all("managed" not in name for name in names)
            names = _names(
                authenticated_client.get(reverse(route) + f"?folder={domain.id}")
            )
            assert names == []
        admins = UserGroup.objects.get(name="BI-UG-ADM")
        looked_up = authenticated_client.get(
            reverse("user-groups-autocomplete")
            + f"?include_uncreated=true&folder={domain.id}&id={admins.id}"
        )
        assert all(":" not in row["id"] for row in looked_up.json()["results"])
        assert not UserGroup.objects.filter(folder=domain).exists()


@pytest.mark.django_db
class TestDomainTreeLevels:
    """The group picker browses the domain tree a level at a time."""

    URL = "folders-tree-children"

    def _level(self, client, parent=None, extra=""):
        query = f"?parent={parent.id}" if parent else "?"
        response = client.get(reverse(self.URL) + query + extra)
        assert response.status_code == status.HTTP_200_OK, response.content
        return response.json()

    def test_a_level_lists_its_domains_by_name(self, authenticated_client):
        beta, alpha = _domain("beta"), _domain("Alpha")
        child = _domain("child", parent=alpha)
        Folder.objects.create(
            name="workspace",
            parent_folder=alpha,
            content_type=Folder.ContentType.ENCLAVE,
        )

        top = self._level(authenticated_client)
        assert top["count"] == 2
        assert [(row["name"], row["has_children"]) for row in top["results"]] == [
            ("Alpha", True),
            ("beta", False),
        ]
        assert top["results"][0]["uuid"] == str(alpha.id)
        assert all(row["viewable"] for row in top["results"])
        # Enclaves are not domains: the workspace is not listed under Alpha.
        below = self._level(authenticated_client, alpha)
        assert [row["uuid"] for row in below["results"]] == [str(child.id)]
        assert self._level(authenticated_client, beta) == {"count": 0, "results": []}

    def test_a_level_is_paged(self, authenticated_client):
        for index in range(5):
            _domain(f"domain {index}")
        first = self._level(authenticated_client, extra="&limit=2")
        last = self._level(authenticated_client, extra="&limit=2&offset=4")
        assert first["count"] == last["count"] == 5
        assert [row["name"] for row in first["results"]] == ["domain 0", "domain 1"]
        assert [row["name"] for row in last["results"]] == ["domain 4"]

    def test_a_domain_leading_to_a_viewable_one_is_shown_greyed(self, app_config):
        parent, other = _domain("parent"), _domain("other")
        child = _domain("child", parent=parent)
        client = _client(_member(child, "BI-RL-DMA", "dm@tests.com"))

        top = self._level(client)
        assert [(row["name"], row["viewable"]) for row in top["results"]] == [
            ("parent", False)
        ]
        below = self._level(client, parent)
        assert [(row["uuid"], row["viewable"]) for row in below["results"]] == [
            (str(child.id), True)
        ]
        # A domain the caller is not shown answers as one without children.
        assert self._level(client, other) == {"count": 0, "results": []}

    def test_a_malformed_parameter_is_refused(self, authenticated_client):
        for query in ("?parent=nope", "?limit=many", "?offset=x"):
            response = authenticated_client.get(reverse(self.URL) + query)
            assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestUserGroupListByDomain:
    def test_the_list_sorts_by_domain(self, authenticated_client):
        """By the domain's own name, as the column shows it, whatever its parent
        and its case."""
        beta, alpha = _domain("beta"), _domain("Alpha")
        child = _domain("child", parent=alpha)
        for folder in (beta, alpha, child):
            _group(folder, "BI-RL-AUD")
        _group(alpha, "BI-RL-ANA")
        expected = [
            "Alpha - Analyst",
            "Alpha - Reader",
            "beta - Reader",
            "child - Reader",
        ]

        def listed(ordering):
            response = authenticated_client.get(
                reverse("user-groups-list") + f"?limit=100&ordering={ordering}"
            )
            assert response.status_code == status.HTTP_200_OK, response.content
            return [name for name in _names(response) if "Global" not in name]

        assert listed("folder") == expected
        assert listed("-folder") == expected[::-1]


@pytest.mark.django_db
class TestUserGroupListCounts:
    def _rows(self, client, extra=""):
        response = client.get(reverse("user-groups-list") + "?limit=100" + extra)
        assert response.status_code == status.HTTP_200_OK, response.content
        return {
            row["name"]: (row["user_count"], row["team_count"])
            for row in response.json()["results"]
        }

    def test_each_group_gives_its_users_and_teams(self, authenticated_client):
        domain = _domain("counted")
        readers = _group(domain, "BI-RL-AUD")
        for index in range(2):
            readers.user_set.add(User.objects.create_user(f"reader{index}@tests.com"))
        for index in range(3):
            Team.objects.create(name=f"team {index}", folder=domain).user_groups.add(
                readers
            )
        _group(domain, "BI-RL-ANA")

        rows = self._rows(authenticated_client)
        assert rows["counted - Reader"] == (2, 3)
        assert rows["counted - Analyst"] == (0, 0)
        detail = authenticated_client.get(
            reverse("user-groups-detail", args=[readers.id])
        ).json()
        assert (detail["user_count"], detail["team_count"]) == (2, 3)

    def test_only_what_the_requester_may_see_is_counted(self, app_config):
        """A count must not tell more than the group's own tabs list."""
        domain = _domain("counted")
        readers = _group(domain, "BI-RL-AUD")
        readers.user_set.add(User.objects.create_user("reader@tests.com"))
        Team.objects.create(name="team", folder=domain).user_groups.add(readers)
        # Sees the groups of the domain, and neither users nor teams.
        role = Role.objects.create(name="Group viewer", folder=domain)
        role.permissions.set(
            Permission.objects.filter(codename__in=["view_folder", "view_usergroup"])
        )
        viewer = User.objects.create_user("viewer@tests.com")
        assignment = RoleAssignment.objects.create(
            user=viewer, role=role, folder=Folder.get_root_folder(), is_recursive=True
        )
        assignment.perimeter_folders.add(domain)

        assert self._rows(_client(viewer))["counted - Reader"] == (0, 0)

    def test_the_list_sorts_by_count(self, authenticated_client):
        domain = _domain("counted")
        for role_name, members in (
            ("BI-RL-AUD", 2),
            ("BI-RL-ANA", 0),
            ("BI-RL-APP", 1),
        ):
            group = _group(domain, role_name)
            for index in range(members):
                group.user_set.add(
                    User.objects.create_user(f"{role_name}{index}@tests.com".lower())
                )
        names = [
            name
            for name in self._rows(authenticated_client, "&ordering=-user_count")
            if name.startswith("counted")
        ]
        assert names == ["counted - Reader", "counted - Approver", "counted - Analyst"]

    def test_a_group_not_created_yet_has_no_count(self, authenticated_client):
        domain = _domain("counted")
        rows = self._rows(
            authenticated_client, f"&folder={domain.id}&include_uncreated=true"
        )
        assert set(rows.values()) == {(None, None)}

    def test_idp_groups_are_counted_for_those_who_may_see_them(
        self, authenticated_client
    ):
        domain = _domain("counted")
        readers = _group(domain, "BI-RL-AUD")
        for index in range(2):
            IdPGroup.objects.create(name=f"idp {index}").user_groups.add(readers)
        manager = _member(domain, "BI-RL-DMA", "dm@tests.com")
        url = reverse("user-groups-list") + f"?limit=100&folder={domain.id}"

        def counts(client):
            rows = client.get(url).json()["results"]
            return {row["name"]: row["idp_group_count"] for row in rows}

        assert counts(authenticated_client) == {
            "counted - Domain manager": 0,
            "counted - Reader": 2,
        }
        # A domain manager may view no IdP group: unknown, not zero.
        assert counts(_client(manager)) == {
            "counted - Domain manager": None,
            "counted - Reader": None,
        }
        by_count = authenticated_client.get(url + "&ordering=-idp_group_count")
        assert _names(by_count)[0] == "counted - Reader"
