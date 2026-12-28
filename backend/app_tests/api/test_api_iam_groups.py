"""The IAM groups of a domain: what the user groups list shows of them, when
they count as in use, and how the ones nothing uses are cleaned."""

import pytest
from auditlog.models import LogEntry
from django.apps import apps
from django.contrib.auth.models import Permission
from django.urls import reverse
from knox.models import AuthToken
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from automation.workflows.models import Workflow, WorkflowNode, WorkflowVersion
from core.models import Team
from core.startup import startup
from global_settings import utils as ff_utils
from global_settings.models import GlobalSettings
from iam.models import (
    Folder,
    IdPGroup,
    Role,
    RoleAssignment,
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
    """A domain, with every IAM group when `forced`."""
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
    """The IAM group of `folder` for a builtin role, made as generation makes
    it when the domain does not have it."""
    group, _ = UserGroup.objects.get_or_create(
        name=role_name.replace("BI-RL-", "BI-UG-"),
        folder=folder,
        defaults={"builtin": True},
    )
    assignment, _ = RoleAssignment.objects.get_or_create(
        user_group=group,
        role=_role(role_name),
        folder=Folder.get_root_folder(),
        defaults={"builtin": True, "is_recursive": True},
    )
    assignment.perimeter_folders.add(folder)
    return group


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


def _last_migrated_app():
    """The sender `startup` waits for before it does anything."""
    return [c for c in apps.get_app_configs() if c.models_module is not None][-1]


def _cleanable(*domains) -> set[str]:
    """The names of the domains whose groups the cleanup would remove."""
    return set(
        Folder.cleanable_iam_groups([d.pk for d in domains]).values_list(
            "folder__name", flat=True
        )
    )


@pytest.mark.django_db
class TestInUse:
    """A domain's groups go together or not at all: one of them in use keeps
    them all."""

    def test_a_domain_whose_groups_are_all_empty_is_cleanable(self, app_config):
        domain = _domain("forced", forced=True)
        assert Folder.cleanable_iam_groups([domain.pk]).count() == len(DOMAIN_ROLES)

    @pytest.mark.parametrize("use", ["user", "idp group", "team"])
    def test_a_member_in_one_group_keeps_them_all(self, app_config, use):
        domain, empty = _domain("used", forced=True), _domain("empty", forced=True)
        group = _group(domain, "BI-RL-AUD")
        if use == "user":
            group.user_set.add(User.objects.create_user("reader@tests.com"))
        elif use == "idp group":
            IdPGroup.objects.create(name="idp").user_groups.add(group)
        else:
            Team.objects.create(name="team", folder=domain).user_groups.add(group)
        assert _cleanable(domain, empty) == {"empty"}

    def test_being_the_audience_of_a_portal_keeps_them_all(self, authenticated_client):
        """Without its last audience group a portal is open to everyone."""
        domain = _domain("forced", forced=True)
        portal = Portal.objects.create(name="restricted", folder=domain)
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))
        assert _cleanable(domain) == set()

        assert authenticated_client.post(reverse(CLEAN_URL)).status_code == 200
        assert [g.name for g in portal.audience_groups.all()] == ["BI-UG-AUD"]
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)
        domain.refresh_from_db()
        assert domain.create_iam_groups

    def test_an_sso_default_listing_keeps_them_all(self, app_config):
        domain = _domain("forced", forced=True)
        sso, _ = GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.SSO, defaults={"value": {}}
        )
        sso.value = {
            **sso.value,
            "default_user_groups": [str(_group(domain, "BI-RL-AUD").id)],
        }
        sso.save()
        assert _cleanable(domain) == set()

    @pytest.mark.parametrize("by", ["group", "folder"])
    def test_a_workflow_step_keeps_them_all(self, app_config, by):
        domain, empty = _domain("used", forced=True), _domain("empty", forced=True)
        target = (
            {"group": str(_group(domain, "BI-RL-ANA").id)}
            if by == "group"
            else {"folder": str(domain.id), "builtin_group": "BI-UG-ANA"}
        )
        version = WorkflowVersion.objects.create(
            workflow=Workflow.objects.create(name="onboarding")
        )
        for config in (target, {"group": "{{group_id}}"}):
            WorkflowNode.objects.create(
                version=version,
                type=WorkflowNode.Type.ACTION,
                action_config={"type": "manage_group_membership", **config},
            )
        assert _cleanable(domain, empty) == {"empty"}

        version.status = WorkflowVersion.Status.ARCHIVED
        version.save()
        assert _cleanable(domain, empty) == {"used", "empty"}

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

    def test_a_group_made_by_hand_is_left_alone(self, authenticated_client):
        domain = _domain("forced", forced=True)
        by_hand = UserGroup.objects.create(name="by hand", folder=domain)
        by_hand.user_set.add(User.objects.create_user("member@tests.com"))
        assert _cleanable(domain) == {"forced"}
        assert authenticated_client.post(reverse(CLEAN_URL)).status_code == 200
        assert list(UserGroup.objects.filter(folder=domain)) == [by_hand]

    def test_a_group_removed_before_the_sso_save_is_refused_there(self, app_config):
        """The save checks its default groups again under the lock it shares
        with the cleanup, so it cannot store the id of a group removed since."""
        GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.SSO, defaults={"value": {}}
        )
        domain = _domain("forced", forced=True)
        group = _group(domain, "BI-RL-AUD")
        serializer = SSOSettingsWriteSerializer(
            data={"default_user_groups": [str(group.id)]}
        )
        assert serializer.is_valid(), serializer.errors
        assert Folder.clean_unused_iam_groups([domain.pk]) == {
            domain.pk: len(DOMAIN_ROLES)
        }

        with pytest.raises(ValidationError) as refused:
            serializer.update(None, serializer.validated_data)
        assert "default_user_groups" in refused.value.detail
        stored = GlobalSettings.objects.get(name=GlobalSettings.Names.SSO).value
        assert str(group.id) not in stored.get("default_user_groups", [])


@pytest.mark.django_db
class TestFlagOff:
    """Unticking the flag on one domain follows the same rule as the cleanup."""

    def _patch(self, client, domain, value):
        return client.patch(
            reverse("folders-detail", args=[domain.id]),
            {"create_iam_groups": value},
            format="json",
        )

    def test_it_removes_the_groups_when_none_is_in_use(self, authenticated_client):
        domain = _domain("forced", forced=True)
        response = self._patch(authenticated_client, domain, False)
        assert response.status_code == status.HTTP_200_OK, response.content
        assert not UserGroup.objects.filter(folder=domain).exists()
        assert not RoleAssignment.objects.filter(perimeter_folders=domain).exists()

    def test_it_is_refused_while_a_group_has_a_member(self, authenticated_client):
        domain = _domain("forced", forced=True)
        _member(domain, "BI-RL-AUD", "reader@tests.com")
        response = self._patch(authenticated_client, domain, False)
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)
        domain.refresh_from_db()
        assert domain.create_iam_groups

    def test_it_is_refused_while_a_group_is_an_audience(self, authenticated_client):
        domain = _domain("forced", forced=True)
        portal = Portal.objects.create(
            name="restricted", folder=Folder.get_root_folder()
        )
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))
        response = self._patch(authenticated_client, domain, False)
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert portal.audience_groups.count() == 1

    def test_it_takes_the_tree_before_the_groups(
        self, authenticated_client, monkeypatch
    ):
        """The order of the cleanup and of a domain deletion: another one could
        deadlock with them."""
        domain = _domain("forced", forced=True)
        taken = []
        tree, groups = Folder._lock_folder_tree, UserGroup.lock_before_removal

        def lock_tree():
            taken.append("tree")
            return tree()

        def lock_groups(found):
            taken.append("groups")
            return groups(found)

        monkeypatch.setattr(Folder, "_lock_folder_tree", staticmethod(lock_tree))
        monkeypatch.setattr(UserGroup, "lock_before_removal", staticmethod(lock_groups))
        assert self._patch(authenticated_client, domain, False).status_code == 200
        assert taken[:2] == ["tree", "groups"]

    def test_turning_it_on_creates_the_groups(self, authenticated_client):
        domain = _domain("plain")
        assert self._patch(authenticated_client, domain, True).status_code == 200
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)


def _preview(client):
    response = client.get(reverse(CLEAN_URL))
    assert response.status_code == status.HTTP_200_OK, response.content
    return response.json()


@pytest.mark.django_db
class TestCleanUnusedGroups:
    def test_the_preview_says_what_will_be_removed_and_removes_nothing(
        self, authenticated_client
    ):
        parent = _domain("parent", forced=True)
        child = _domain("child", forced=True, parent=parent)
        used = _domain("used", forced=True)
        _member(used, "BI-RL-AUD", "reader@tests.com")

        preview = _preview(authenticated_client)
        assert preview["groups"] == 2 * len(DOMAIN_ROLES)
        assert [
            (d["id"], d["str"], d["path"], d["groups"]) for d in preview["domains"]
        ] == [
            (str(parent.id), "parent", ["parent"], len(DOMAIN_ROLES)),
            (str(child.id), "child", ["parent", "child"], len(DOMAIN_ROLES)),
        ]
        assert UserGroup.objects.filter(folder__in=[parent, child, used]).count() == (
            3 * len(DOMAIN_ROLES)
        )

    def test_it_removes_what_the_preview_said(self, authenticated_client):
        empty, used = _domain("empty", forced=True), _domain("used", forced=True)
        reader = _member(used, "BI-RL-AUD", "reader@tests.com")
        global_groups = UserGroup.objects.filter(
            folder=Folder.get_root_folder()
        ).count()
        preview = _preview(authenticated_client)

        response = authenticated_client.post(reverse(CLEAN_URL))
        assert response.status_code == status.HTTP_200_OK, response.content
        assert response.json() == preview
        assert not UserGroup.objects.filter(folder=empty).exists()
        assert not RoleAssignment.objects.filter(perimeter_folders=empty).exists()
        # One group in use keeps all the groups of its domain, and its flag.
        assert UserGroup.objects.filter(folder=used).count() == len(DOMAIN_ROLES)
        assert reader.user_groups.filter(folder=used).exists()
        empty.refresh_from_db()
        used.refresh_from_db()
        assert not empty.create_iam_groups and used.create_iam_groups
        assert (
            UserGroup.objects.filter(folder=Folder.get_root_folder()).count()
            == global_groups
        )
        assert _preview(authenticated_client) == {"groups": 0, "domains": []}

    def test_it_cleans_only_the_domains_it_is_given(self, authenticated_client):
        kept, cleaned = _domain("kept", forced=True), _domain("cleaned", forced=True)
        used = _domain("used", forced=True)
        _member(used, "BI-RL-AUD", "reader@tests.com")

        # A domain whose groups are in use is not cleaned for being asked for.
        response = authenticated_client.post(
            reverse(CLEAN_URL),
            {"folders": [str(cleaned.id), str(used.id)]},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.content
        assert [d["str"] for d in response.json()["domains"]] == ["cleaned"]
        assert not UserGroup.objects.filter(folder=cleaned).exists()
        for domain in (kept, used):
            assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)
            domain.refresh_from_db()
            assert domain.create_iam_groups
        assert [d["str"] for d in _preview(authenticated_client)["domains"]] == ["kept"]

    def test_switching_the_flag_off_is_in_the_audit_log(self, authenticated_client):
        domain = _domain("forced", forced=True)
        assert authenticated_client.post(reverse(CLEAN_URL)).status_code == 200
        entry = LogEntry.objects.filter(object_pk=str(domain.pk)).latest("id")
        assert entry.changes == {"create_iam_groups": ["True", "False"]}

    def test_an_empty_selection_cleans_nothing(self, authenticated_client):
        domain = _domain("forced", forced=True)
        response = authenticated_client.post(
            reverse(CLEAN_URL), {"folders": []}, format="json"
        )
        assert response.json() == {"groups": 0, "domains": []}
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)

    @pytest.mark.parametrize("folders", [["not-an-id"], "not-a-list", [None]])
    def test_a_malformed_selection_is_refused(self, authenticated_client, folders):
        domain = _domain("forced", forced=True)
        response = authenticated_client.post(
            reverse(CLEAN_URL), {"folders": folders}, format="json"
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.content
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)

    def test_a_selection_stays_inside_the_domains_the_caller_manages(self, app_config):
        mine, other = _domain("mine", forced=True), _domain("other", forced=True)
        empty = _domain("empty", forced=True, parent=mine)
        client = _client(_member(mine, "BI-RL-DMA", "dm@tests.com"))
        response = client.post(
            reverse(CLEAN_URL),
            {"folders": [str(other.id), str(empty.id)]},
            format="json",
        )
        assert [d["str"] for d in response.json()["domains"]] == ["empty"]
        assert UserGroup.objects.filter(folder=other).count() == len(DOMAIN_ROLES)

    @pytest.mark.parametrize("method", ["head", "options"])
    def test_only_a_post_removes_anything(self, authenticated_client, method):
        """A HEAD is routed as a GET: it previews, like one."""
        domain = _domain("forced", forced=True)
        response = getattr(authenticated_client, method)(reverse(CLEAN_URL))
        assert response.status_code == status.HTTP_200_OK
        assert UserGroup.objects.filter(folder=domain).count() == len(DOMAIN_ROLES)
        domain.refresh_from_db()
        assert domain.create_iam_groups

    def test_startup_does_not_create_them_again(self, authenticated_client):
        empty, used = _domain("empty", forced=True), _domain("used", forced=True)
        _member(used, "BI-RL-AUD", "reader@tests.com")
        assert authenticated_client.post(reverse(CLEAN_URL)).status_code == 200

        # A forced domain that lost a group shows that startup did run its
        # backfill: it only does for the last app with models, as post_migrate
        # sends it.
        UserGroup.objects.get(folder=used, name="BI-UG-ADE").delete()
        startup(sender=_last_migrated_app())
        assert UserGroup.objects.filter(folder=used).count() == len(DOMAIN_ROLES)
        assert not UserGroup.objects.filter(folder=empty).exists()

    def test_it_stays_inside_the_domains_the_caller_manages(self, app_config):
        mine, other = _domain("mine", forced=True), _domain("other", forced=True)
        empty = _domain("empty", forced=True, parent=mine)
        manager = _member(mine, "BI-RL-DMA", "dm@tests.com")
        client = _client(manager)

        # Their own membership keeps the groups of `mine`.
        preview = _preview(client)
        assert [d["str"] for d in preview["domains"]] == ["empty"]
        assert client.post(reverse(CLEAN_URL)).json() == preview
        assert not UserGroup.objects.filter(folder=empty).exists()
        assert UserGroup.objects.filter(folder=mine).count() == len(DOMAIN_ROLES)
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

    def test_a_blocker_found_twice_is_counted_once(self, app_config, monkeypatch):
        """An object can block both through a protected reference and through
        the view set's own blockers."""
        from core.views import FolderViewSet

        domain = _domain("leaf")
        portal = Portal.objects.create(name="restricted", folder=_domain("sibling"))
        portal.audience_groups.add(_group(domain, "BI-RL-AUD"))
        manager = _client(_member(domain, "BI-RL-DMA", "manager@tests.com"))
        monkeypatch.setattr(
            FolderViewSet, "cascade_blockers", lambda self, instance: [portal, portal]
        )
        preview = manager.get(reverse("folders-cascade-info", args=[domain.id])).json()
        # Not shown to this caller, so only counted: once.
        assert preview["blocked"]["count"] == 1
        assert preview["blocked"]["hidden_count"] == 1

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

    @staticmethod
    def _set_idp_groups(monkeypatch, enabled):
        """idp_groups is not a flag of every edition: declare it, then set it."""
        supported = ff_utils.get_supported_feature_flags() | {"idp_groups"}
        monkeypatch.setattr(ff_utils, "get_supported_feature_flags", lambda: supported)
        flags, _ = GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.FEATURE_FLAGS
        )
        flags.value = {**(flags.value or {}), "idp_groups": enabled}
        flags.save()
        ff_utils.clear_feature_flags_cache()

    def test_idp_groups_are_counted_for_those_who_may_see_them(
        self, authenticated_client, monkeypatch
    ):
        self._set_idp_groups(monkeypatch, True)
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

        # Feature off: no count, so nothing to sort on either.
        self._set_idp_groups(monkeypatch, False)
        assert set(counts(authenticated_client).values()) == {None}
