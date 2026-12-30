"""
`folder_subtree=<domain>` lists what lives in a domain or anywhere below it, on
any list filtered by `folder`. The `folder` filter keeps matching one domain
exactly, so the two combine.
"""

import pytest
from django.contrib.auth.models import Permission
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import Asset, Evidence
from iam.models import Folder, Role, RoleAssignment, User


@pytest.fixture
def tree():
    root = Folder.get_root_folder()
    plant = Folder.objects.create(name="Plant", parent_folder=root)
    line = Folder.objects.create(name="Line 1", parent_folder=plant)
    cell = Folder.objects.create(name="Cell A", parent_folder=line)
    office = Folder.objects.create(name="Office", parent_folder=root)
    return {"root": root, "plant": plant, "line": line, "cell": cell, "office": office}


def _names(client, url, **params):
    response = client.get(url, params)
    assert response.status_code == 200
    return sorted(row["name"] for row in response.json()["results"])


@pytest.mark.django_db
class TestFolderSubtree:
    @pytest.mark.parametrize(
        "model, url", [(Asset, "/api/assets/"), (Evidence, "/api/evidences/")]
    )
    def test_subtree_reaches_the_sub_domains(
        self, authenticated_client, tree, model, url
    ):
        for key, folder in tree.items():
            model.objects.create(name=f"in {key}", folder=folder)

        def names(**params):
            return _names(authenticated_client, url, **params)

        assert names(folder=str(tree["plant"].id)) == ["in plant"]
        assert names(folder_subtree=str(tree["plant"].id)) == [
            "in cell",
            "in line",
            "in plant",
        ]
        assert names(folder_subtree=str(tree["line"].id)) == ["in cell", "in line"]
        assert names(folder_subtree=str(tree["cell"].id)) == ["in cell"]

    def test_folder_filter_narrows_inside_the_subtree(self, authenticated_client, tree):
        for key, folder in tree.items():
            Asset.objects.create(name=f"in {key}", folder=folder)

        def names(**params):
            return _names(authenticated_client, "/api/assets/", **params)

        plant, line, office = (str(tree[k].id) for k in ("plant", "line", "office"))
        assert names(folder_subtree=plant, folder=line) == ["in line"]
        # A domain outside the subtree matches nothing.
        assert names(folder_subtree=plant, folder=office) == []
        # Several subtrees add up.
        assert names(folder_subtree=[line, office]) == [
            "in cell",
            "in line",
            "in office",
        ]

    def test_include_subfolders_does_not_widen_the_folder_filter(
        self, authenticated_client, tree
    ):
        # That flag belongs to the lists that define it (the control plan).
        for key, folder in tree.items():
            Asset.objects.create(name=f"in {key}", folder=folder)
        assert _names(
            authenticated_client,
            "/api/assets/",
            folder=str(tree["plant"].id),
            include_subfolders="true",
        ) == ["in plant"]

    def test_domains_below_a_domain(self, authenticated_client, tree):
        def names(**params):
            return _names(authenticated_client, "/api/folders/", **params)

        assert names(parent_folder=str(tree["plant"].id)) == ["Line 1"]
        assert names(folder_subtree=str(tree["plant"].id)) == ["Cell A", "Line 1"]
        assert names(folder_subtree=str(tree["cell"].id)) == []

    def test_a_hidden_domain_is_rejected_like_an_unknown_one(self, tree):
        for key, folder in tree.items():
            Asset.objects.create(name=f"in {key}", folder=folder)
        role = Role.objects.create(name="subtree assets only")
        role.permissions.set(
            Permission.objects.filter(codename__in=["view_folder", "view_asset"])
        )
        user = User.objects.create_user("subtree-reader@tests.com")
        RoleAssignment.objects.create(
            user=user, role=role, folder=tree["root"], is_recursive=True
        ).perimeter_folders.add(tree["line"])
        client = APIClient()
        _, token = AuthToken.objects.create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

        assert _names(client, "/api/assets/", folder_subtree=str(tree["line"].id)) == [
            "in cell",
            "in line",
        ]
        # Plant holds what they can read, but confirming that would place Line 1 under it.
        for hidden in ("plant", "root"):
            response = client.get(
                "/api/assets/", {"folder_subtree": str(tree[hidden].id)}
            )
            assert response.status_code == 400
