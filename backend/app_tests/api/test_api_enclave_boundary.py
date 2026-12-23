"""Nothing above an enclave is disclosed through access to the enclave.

Enclaves are third-party workspaces under an internal domain. Their members may see
the enclave, never the name, id or position of the folders above it, which the org
tree and every object `path` used to carry.
"""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.utils import RoleCodename, UserGroupCodename
from iam.models import Folder, Role, RoleAssignment, User, UserGroup

ORG_TREE = "/api/folders/org_tree/"


def _client(user):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


def _enclave(name, parent):
    """An enclave with its respondent group, as tprm.services.grant_respondent_access
    sets it up."""
    enclave = Folder.objects.create(
        name=name, parent_folder=parent, content_type=Folder.ContentType.ENCLAVE
    )
    group = UserGroup.objects.create(
        name=UserGroupCodename.THIRD_PARTY_RESPONDENT, folder=enclave, builtin=True
    )
    assignment = RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name=RoleCodename.THIRD_PARTY_RESPONDENT),
        builtin=True,
        folder=enclave,
        is_recursive=True,
    )
    assignment.perimeter_folders.add(enclave)
    return enclave, group


def _member(email, group, *, third_party=True):
    user = User.objects.create_user(email, is_third_party=third_party)
    user.user_groups.add(group)
    return _client(user)


def _names(node):
    yield node["name"]
    for child in node.get("children", []):
        yield from _names(child)


@pytest.fixture
def tree(app_config):
    """root -> TEST (domain) -> Entitest (enclave)"""
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        name="TEST", parent_folder=root, create_iam_groups=True
    )
    Folder.create_default_ug_and_ra(domain)
    enclave, respondents = _enclave("Entitest", domain)
    return {"root": root, "domain": domain, "enclave": enclave, "group": respondents}


@pytest.mark.django_db
class TestEnclaveBoundary:
    @pytest.mark.parametrize("third_party", [True, False])
    def test_org_tree_hangs_the_enclave_under_the_root(self, tree, third_party):
        # Not tied to is_third_party: an internal user can be put in the
        # respondent group too, and is just as much outside the domain.
        client = _member(
            "member@enclave-tests.com", tree["group"], third_party=third_party
        )

        body = client.get(f"{ORG_TREE}?include_enclaves=true").json()

        assert [(c["name"], c["viewable"]) for c in body["children"]] == [
            ("Entitest", True)
        ]
        assert str(tree["domain"].id) not in str(body)

    def test_org_tree_without_enclaves_shows_no_dead_end_parent(self, tree):
        client = _member("member@enclave-tests.com", tree["group"])

        body = client.get(ORG_TREE).json()

        assert body["children"] == []

    def test_folder_paths_stop_at_the_enclave(self, tree):
        client = _member("member@enclave-tests.com", tree["group"])
        enclave_id = str(tree["enclave"].id)

        listed = client.get("/api/folders/").json()["results"]
        detail = client.get(f"/api/folders/{enclave_id}/").json()

        assert [row["path"] for row in listed] == [[]]
        assert [p["id"] for p in detail["path"]] == [enclave_id]
        assert "TEST" not in str(listed) + str(detail)

    def test_who_sees_the_domain_still_sees_it_above_the_enclave(self, tree):
        manager = User.objects.create_user("manager@enclave-tests.com")
        manager.user_groups.add(
            UserGroup.objects.get(name="BI-UG-DMA", folder=tree["domain"])
        )
        client = _client(manager)
        enclave_id = str(tree["enclave"].id)

        body = client.get(f"{ORG_TREE}?include_enclaves=true").json()
        (domain,) = body["children"]
        assert domain["name"] == "TEST" and domain["viewable"]
        assert [c["name"] for c in domain["children"]] == ["Entitest"]

        detail = client.get(f"/api/folders/{enclave_id}/").json()
        assert [p["str"] for p in detail["path"]] == ["TEST", "Entitest"]

    def test_hidden_domain_ancestors_are_still_named(self, app_config):
        """Unchanged outside enclaves: a user knows where their domain sits."""
        root = Folder.get_root_folder()
        parent = Folder.objects.create(name="Parent", parent_folder=root)
        child = Folder.objects.create(
            name="Child", parent_folder=parent, create_iam_groups=True
        )
        Folder.create_default_ug_and_ra(child)
        user = User.objects.create_user("child@enclave-tests.com")
        user.user_groups.add(UserGroup.objects.get(name="BI-UG-DMA", folder=child))
        client = _client(user)

        (shown,) = client.get(ORG_TREE).json()["children"]
        assert (shown["name"], shown["viewable"]) == ("Parent", False)
        detail = client.get(f"/api/folders/{child.id}/").json()
        assert [p["str"] for p in detail["path"]] == ["Parent", "Child"]

    def test_enclave_hangs_under_its_nearest_shown_ancestor(self, tree):
        """root -> TEST (viewable) -> Hidden -> Deep (enclave): Hidden is cut out,
        Deep stays under TEST."""
        hidden = Folder.objects.create(name="Hidden", parent_folder=tree["domain"])
        deep, group = _enclave("Deep", hidden)
        user = User.objects.create_user("both@enclave-tests.com")
        user.user_groups.add(group)
        auditors = UserGroup.objects.get(name="BI-UG-AUD", folder=tree["domain"])
        RoleAssignment.objects.filter(user_group=auditors).update(is_recursive=False)
        user.user_groups.add(auditors)
        client = _client(user)

        body = client.get(f"{ORG_TREE}?include_enclaves=true").json()

        (domain,) = body["children"]
        assert domain["name"] == "TEST"
        assert "Hidden" not in set(_names(body))
        assert "Deep" in [c["name"] for c in domain.get("children", [])]
        detail = client.get(f"/api/folders/{deep.id}/").json()
        assert [p["str"] for p in detail["path"]] == ["TEST", "Deep"]
