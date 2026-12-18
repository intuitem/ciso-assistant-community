"""
`include_subfolders=true` widens a list's domain filter to the sub-domains of
the domains asked for, on any model filtered by `folder`.
"""

import pytest

from core.models import Asset, Evidence
from iam.models import Folder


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
class TestIncludeSubfolders:
    # Assets filter on several domains at once, evidences on one: both filter types.
    @pytest.mark.parametrize(
        "model, url", [(Asset, "/api/assets/"), (Evidence, "/api/evidences/")]
    )
    def test_domain_filter_reaches_the_sub_domains(
        self, authenticated_client, tree, model, url
    ):
        for key, folder in tree.items():
            model.objects.create(name=f"in {key}", folder=folder)

        def names(folder, **extra):
            return _names(authenticated_client, url, folder=str(folder.id), **extra)

        assert names(tree["plant"]) == ["in plant"]
        assert names(tree["plant"], include_subfolders="true") == [
            "in cell",
            "in line",
            "in plant",
        ]
        assert names(tree["line"], include_subfolders="true") == ["in cell", "in line"]
        assert names(tree["cell"], include_subfolders="true") == ["in cell"]
        # Explicitly off behaves as without the flag.
        assert names(tree["plant"], include_subfolders="false") == ["in plant"]

    def test_the_flag_alone_filters_nothing(self, authenticated_client, tree):
        for key, folder in tree.items():
            Asset.objects.create(name=f"in {key}", folder=folder)
        assert _names(authenticated_client, "/api/assets/") == _names(
            authenticated_client, "/api/assets/", include_subfolders="true"
        )

    def test_domains_below_a_parent(self, authenticated_client, tree):
        def names(folder, **extra):
            return _names(
                authenticated_client,
                "/api/folders/",
                parent_folder=str(folder.id),
                **extra,
            )

        assert names(tree["plant"]) == ["Line 1"]
        assert names(tree["plant"], include_subfolders="true") == ["Cell A", "Line 1"]
        assert names(tree["cell"], include_subfolders="true") == []
