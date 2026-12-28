"""Focus mode scopes what the API returns to one domain.

A focus on a domain that no longer exists must not scope it to nothing: the
browser keeps the focus in a cookie, and a domain can be deleted meanwhile.
"""

import uuid

import pytest

from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder

LISTS = ("/api/folders/", "/api/user-groups/")


def _names(client, url, focus=None) -> list[str]:
    headers = {"HTTP_X_FOCUS_FOLDER_ID": str(focus)} if focus else {}
    response = client.get(url, **headers)
    assert response.status_code == 200, response.content
    return sorted(row["name"] for row in response.json()["results"])


@pytest.fixture
def focus_mode(app_config):
    flags, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS, defaults={"value": {}}
    )
    flags.value = {**(flags.value or {}), "focus_mode": True}
    flags.save()
    clear_feature_flags_cache()


@pytest.fixture
def leaf(app_config) -> Folder:
    """root -> alpha -> beta"""
    alpha = Folder.objects.create(name="alpha", parent_folder=Folder.get_root_folder())
    return Folder.objects.create(name="beta", parent_folder=alpha)


@pytest.mark.django_db
class TestFocusOnADomain:
    def test_a_focus_narrows_to_its_domain_and_global(
        self, admin_client, focus_mode, leaf
    ):
        assert _names(admin_client, "/api/folders/", leaf.id) == ["Global", "beta"]

    @pytest.mark.parametrize("gone", ["deleted", "never existed"])
    def test_a_focus_on_a_domain_that_is_gone_is_no_focus(
        self, admin_client, focus_mode, leaf, gone
    ):
        if gone == "deleted":
            doomed = Folder.objects.create(
                name="doomed", parent_folder=Folder.get_root_folder()
            )
            focus = doomed.id
            doomed.delete()
        else:
            focus = uuid.uuid4()
        for url in LISTS:
            unfocused = _names(admin_client, url)
            assert unfocused, url
            assert _names(admin_client, url, focus) == unfocused, url
