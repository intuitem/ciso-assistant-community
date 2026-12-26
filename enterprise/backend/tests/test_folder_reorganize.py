"""Rights on /api/folders/reorganize/, with the PRO nesting policy and builtin groups.

Rights are inherited through the tree the request rewrites, so each test acts as the
manager of one branch. An administrator holds every right everywhere and sees none of it.
"""

import pytest
from auditlog.models import LogEntry
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import AppliedControl, Perimeter
from global_settings.models import GlobalSettings
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from portals.models import Portal

ENDPOINT = "/api/folders/reorganize/"


def _domain(name, parent):
    folder = Folder.objects.create(
        name=name, parent_folder=parent, create_iam_groups=True
    )
    Folder.create_default_ug_and_ra(folder)
    return folder


def _client(folder, role="BI-RL-DMA"):
    """A client whose user is in the builtin group holding `role` on `folder`."""
    assignment = RoleAssignment.objects.get(role__name=role, perimeter_folders=folder)
    user = User.objects.create_user(f"{folder.name}-{role}@ee-tests.com".lower())
    user.user_groups.add(assignment.user_group)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


def _move(folder, target):
    return {
        "folder": str(folder.id),
        "parent_folder": str(target.id),
        "from_parent": str(folder.parent_folder_id),
    }


def _post(client, moves=(), deletes=()):
    return client.post(
        ENDPOINT,
        {
            "moves": [_move(folder, target) for folder, target in moves],
            "deletes": [{"folder": str(folder.id)} for folder in deletes],
        },
        format="json",
    )


@pytest.fixture
def tree(app_config):
    """root -> p -> (a -> x, b), root -> q"""
    root = Folder.get_root_folder()
    p = _domain("P", root)
    a = _domain("A", p)
    return {
        "root": root,
        "p": p,
        "a": a,
        "b": _domain("B", p),
        "x": _domain("X", a),
        "q": _domain("Q", root),
    }


def _parent_id(folder):
    return Folder.objects.get(pk=folder.pk).parent_folder_id


@pytest.mark.django_db
class TestReorganizeRights:
    def test_branch_manager_moves_within_the_branch(self, tree):
        response = _post(_client(tree["p"]), [(tree["x"], tree["b"])])
        assert response.status_code == 200, response.json()
        assert _parent_id(tree["x"]) == tree["b"].id

    def test_detaching_to_the_top_level_needs_add_on_the_root(self, tree):
        """Same answer as a PATCH: managing a domain is not managing the top level."""
        client = _client(tree["x"])
        patch = client.patch(
            f"/api/folders/{tree['x'].id}/",
            {"parent_folder": str(tree["root"].id)},
            format="json",
        )
        assert patch.status_code == 403
        assert _post(client, [(tree["x"], tree["root"])]).status_code == 403
        assert _parent_id(tree["x"]) == tree["a"].id

    def test_a_refused_move_applies_none(self, tree):
        response = _post(
            _client(tree["p"]),
            [(tree["x"], tree["b"]), (tree["b"], tree["root"])],
        )
        assert response.status_code == 403
        assert _parent_id(tree["x"]) == tree["a"].id
        assert _parent_id(tree["b"]) == tree["p"].id

    def test_a_move_grants_no_right_to_the_rest_of_the_plan(self, tree):
        """Once X is under B, B's manager could also move what X holds. The plan is
        judged on the tree as it stands, where that is not granted."""
        inner = _domain("Inner", tree["x"])
        client = _client(tree["b"])
        user = User.objects.get(email="b-bi-rl-dma@ee-tests.com")
        for role, is_recursive in (("BI-RL-DMA", False), ("BI-RL-AUD", True)):
            RoleAssignment.objects.create(
                user=user,
                role=Role.objects.get(name=role),
                folder=tree["root"],
                is_recursive=is_recursive,
            ).perimeter_folders.add(tree["x"])
        response = _post(client, [(tree["x"], tree["b"]), (inner, tree["b"])])
        assert response.status_code == 403
        assert _parent_id(tree["x"]) == tree["a"].id
        assert _parent_id(inner) == tree["x"].id

    def test_branch_manager_swaps_a_parent_and_its_child(self, tree):
        response = _post(
            _client(tree["p"]), [(tree["a"], tree["x"]), (tree["x"], tree["p"])]
        )
        assert response.status_code == 200, response.json()
        assert _parent_id(tree["x"]) == tree["p"].id
        assert _parent_id(tree["a"]) == tree["x"].id
        assert tree["a"] in tree["x"].get_sub_folders()
        assert tree["x"] not in tree["a"].get_sub_folders()

    def test_a_cycle_is_refused(self, tree):
        response = _post(_client(tree["p"]), [(tree["a"], tree["x"])])
        assert response.status_code == 400
        assert response.json()["parent_folder"] == [
            "errorFolderGraphMustNotContainCycles"
        ]
        assert _parent_id(tree["a"]) == tree["p"].id

    def test_reader_changes_nothing(self, tree):
        client = _client(tree["p"], "BI-RL-AUD")
        assert _post(client, [(tree["x"], tree["b"])]).status_code == 403
        assert _post(client, deletes=[tree["b"]]).status_code == 403
        assert _parent_id(tree["x"]) == tree["a"].id
        assert Folder.objects.filter(pk=tree["b"].pk).exists()

    def test_the_root_cannot_be_moved(self, tree, admin_client):
        response = admin_client.post(
            ENDPOINT,
            {
                "moves": [
                    {
                        "folder": str(tree["root"].id),
                        "parent_folder": str(tree["q"].id),
                        "from_parent": "None",
                    }
                ]
            },
            format="json",
        )
        assert response.status_code == 409
        assert response.json()["conflicts"][0]["reason"] == "cannotMoveRoot"

    def test_enclaves_stay_where_they_are(self, tree, admin_client):
        enclave = Folder.objects.create(
            name="E",
            parent_folder=tree["a"],
            content_type=Folder.ContentType.ENCLAVE,
        )
        for plan in (
            {"moves": [(enclave, tree["q"])]},
            {"moves": [(tree["q"], enclave)]},
            {"deletes": [enclave]},
        ):
            response = _post(admin_client, **plan)
            assert response.status_code == 409
            assert response.json()["conflicts"][0]["reason"] == "onlyDomains"
        assert _parent_id(enclave) == tree["a"].id
        assert _parent_id(tree["q"]) == tree["root"].id

    def test_no_domain_goes_under_an_enclave(self, tree, admin_client):
        enclave = Folder.objects.create(
            name="E",
            parent_folder=tree["a"],
            content_type=Folder.ContentType.ENCLAVE,
        )
        for response in (
            admin_client.patch(
                f"/api/folders/{tree['x'].id}/", {"parent_folder": str(enclave.id)}
            ),
            admin_client.post(
                "/api/folders/", {"name": "new", "parent_folder": str(enclave.id)}
            ),
        ):
            assert response.status_code == 400
            assert response.json() == {"parent_folder": ["domainCannotBeInEnclave"]}
        # One already there stays editable, and can be moved out.
        Folder.objects.filter(pk=tree["x"].pk).update(parent_folder=enclave)
        for parent in (enclave, tree["a"]):
            response = admin_client.patch(
                f"/api/folders/{tree['x'].id}/",
                {"name": "renamed", "parent_folder": str(parent.id)},
            )
            assert response.status_code == 200, response.content
            assert _parent_id(tree["x"]) == parent.id

    def test_a_domain_whose_groups_have_members_can_be_deleted(
        self, tree, admin_client
    ):
        """As in a plain delete, its groups go with it: people in them are no
        reason to keep a domain."""
        _client(tree["b"])
        response = _post(admin_client, deletes=[tree["b"]])
        assert response.status_code == 200, response.json()
        assert not Folder.objects.filter(pk=tree["b"].pk).exists()
        member = User.objects.get(email="b-bi-rl-dma@ee-tests.com")
        assert not member.user_groups.exists()

    def test_a_domain_whose_group_restricts_a_portal_is_kept(self, tree, admin_client):
        """Without its audience group the portal would be open to everyone."""
        group = UserGroup.objects.get(folder=tree["b"], name="BI-UG-AUD")
        portal = Portal.objects.create(name="restricted", folder=tree["p"])
        portal.audience_groups.add(group)
        response = _post(admin_client, deletes=[tree["b"]])
        assert response.status_code == 409
        assert response.json()["conflicts"][0]["reason"] == "groupRestrictsAccess"
        assert Folder.objects.filter(pk=tree["b"].pk).exists()
        assert list(portal.audience_groups.all()) == [group]

    def test_a_domain_whose_group_is_an_sso_default_is_kept(self, tree, admin_client):
        """A first SSO sign-in fails on a default group that no longer exists."""
        group = UserGroup.objects.get(folder=tree["b"], name="BI-UG-AUD")
        sso, _ = GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.SSO, defaults={"value": {}}
        )
        sso.value = {**sso.value, "default_user_groups": [str(group.id)]}
        sso.save()
        response = _post(admin_client, deletes=[tree["b"]])
        assert response.status_code == 409
        assert response.json()["conflicts"][0]["reason"] == "groupRestrictsAccess"
        assert Folder.objects.filter(pk=tree["b"].pk).exists()

    def test_a_move_is_audited_once(self, tree, admin_client):
        """The trail must show the move, not a detour through another parent."""
        entries = LogEntry.objects.get_for_object(tree["x"])
        before = set(entries.values_list("pk", flat=True))
        assert _post(admin_client, [(tree["x"], tree["q"])]).status_code == 200
        new = [e for e in entries.all() if e.pk not in before]
        assert [e.changes["parent_folder"] for e in new] == [
            [str(tree["a"].id), str(tree["q"].id)]
        ]


@pytest.mark.django_db
class TestOtherDomains:
    """A user knows where their domain sits, and nothing of the domains beside it."""

    def test_parents_are_named_but_not_described(self, tree):
        response = _client(tree["x"]).get("/api/folders/org_tree/?with_counts=true")
        (p,) = response.json()["children"]
        (a,) = p["children"]
        assert [(n["name"], n["viewable"]) for n in (p, a)] == [
            ("P", False),
            ("A", False),
        ]
        assert "content_count" not in p and "content_count" not in a

    def test_tree_lists_only_viewable_perimeters(self, tree):
        perimeter = Perimeter.objects.create(name="per", folder=tree["x"])
        client = _client(tree["x"], role="BI-RL-AUD")

        def listed():
            node = client.get("/api/folders/org_tree/").json()
            for _ in "pax":
                (node,) = node["children"]
            return [(c["content_type"], c["uuid"]) for c in node.get("children") or []]

        assert listed() == [("PERIMETER", str(perimeter.id))]
        Role.objects.get(name="BI-RL-AUD").permissions.remove(
            *Role.objects.get(name="BI-RL-AUD").permissions.filter(
                codename="view_perimeter"
            )
        )
        assert listed() == []

    def test_timeline_names_only_the_domains_of_its_controls(self, tree):
        AppliedControl.objects.create(name="c", folder=tree["x"], eta="2030-01-01")
        response = _client(tree["x"]).get("/api/applied-controls/get_timeline_info/")
        assert list(response.json()["colorMap"]) == ["X"]
