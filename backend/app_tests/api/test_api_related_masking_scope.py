"""Masking of related objects works out what the user may view only for the
related models a response names.

A list serializer declares many related fields. Working out what the user may
view costs one permission question per related model, and for a user without a
global role it lists every object of that model they can see. A field that is
empty on every row has nothing to mask, so its model is left out.
"""

import pytest
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from core.models import AppliedControl, Asset, Evidence
from core.views import BaseModelViewSet
from iam.models import Folder, Role, RoleAssignment, User

pytestmark = pytest.mark.django_db


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def setup():
    root = Folder.get_root_folder()
    own = Folder.objects.create(
        parent_folder=root, name="Own", content_type=Folder.ContentType.DOMAIN
    )
    other = Folder.objects.create(
        parent_folder=root, name="Other", content_type=Folder.ContentType.DOMAIN
    )
    reader = User.objects.create_user("masking-reader@tests.com")
    role = Role.objects.create(name="masking reader", folder=own)
    role.permissions.set(Permission.objects.filter(codename__startswith="view_"))
    RoleAssignment.objects.create(
        user=reader, role=role, folder=own, is_recursive=True
    ).perimeter_folders.add(own)
    return {
        "own": own,
        "other": other,
        "control": AppliedControl.objects.create(name="Access reviews", folder=own),
        "admin": client_of(User.objects.create_superuser("masking-admin@tests.com")),
        "reader": client_of(reader),
    }


@pytest.fixture
def asked(monkeypatch):
    """The related models each response asked about, one set per response."""
    seen = []
    original = BaseModelViewSet._get_accessible_ids_map

    def spy(self, related_models):
        seen.append({model.__name__ for model in related_models})
        return original(self, related_models)

    monkeypatch.setattr(BaseModelViewSet, "_get_accessible_ids_map", spy)
    return seen


class TestRelatedModelsIn:
    def test_a_model_is_kept_when_a_row_names_it(self):
        rows = [{"folder": {"id": "1"}, "evidences": []}, {"evidences": [{"id": "2"}]}]
        fields = {"folder": Folder, "evidences": Evidence, "owner": User}
        assert BaseModelViewSet._related_models_in(rows, fields) == {Folder, Evidence}

    def test_empty_values_name_nothing(self):
        row = {"folder": None, "evidences": [], "owner": {}}
        fields = {"folder": Folder, "evidences": Evidence, "owner": User}
        assert BaseModelViewSet._related_models_in(row, fields) == set()

    def test_no_row_names_nothing(self):
        assert BaseModelViewSet._related_models_in([], {"folder": Folder}) == set()


class TestOnlyWhatIsNamedIsResolved:
    def test_a_list_asks_only_about_the_models_its_rows_name(self, setup, asked):
        res = setup["reader"].get("/api/applied-controls/")
        assert res.status_code == 200
        assert asked == [{"Folder"}]

    def test_a_related_object_brings_its_model_in(self, setup, asked):
        setup["control"].evidences.add(
            Evidence.objects.create(name="Export", folder=setup["own"])
        )
        setup["reader"].get(f"/api/applied-controls/{setup['control'].id}/")
        assert asked == [{"Folder", "Evidence"}]

    def test_a_list_with_no_row_asks_nothing(self, setup, asked):
        res = setup["reader"].get("/api/applied-controls/?name=nothing-by-that-name")
        assert res.json()["count"] == 0
        assert asked == [set()]

    def test_one_object_asks_only_about_what_it_names(self, setup, asked):
        setup["reader"].get(f"/api/applied-controls/{setup['control'].id}/")
        assert asked == [{"Folder"}]

    @pytest.mark.parametrize("path", ["{id}/", "full/", "autocomplete/"])
    @pytest.mark.parametrize("model", [AppliedControl, Asset])
    def test_views_with_their_own_masking_follow_the_rule(
        self, setup, asked, model, path
    ):
        """These viewsets override some of the base views and mask there."""
        url = {AppliedControl: "applied-controls", Asset: "assets"}[model]
        obj = model.objects.filter(folder=setup["own"]).first()
        obj = obj or model.objects.create(name="Payroll", folder=setup["own"])
        res = setup["reader"].get(f"/api/{url}/{path.format(id=obj.id)}")
        assert res.status_code == 200
        assert asked == [{"Folder"}]


class TestMaskingIsUnchanged:
    @pytest.mark.parametrize("path", ["{id}/", "full/"])
    def test_an_asset_still_masks_a_parent_the_user_cannot_view(self, setup, path):
        asset = Asset.objects.create(name="Payroll", folder=setup["own"])
        seen = Asset.objects.create(name="Servers", folder=setup["own"])
        hidden = Asset.objects.create(name="Elsewhere", folder=setup["other"])
        asset.parent_assets.add(seen, hidden)

        body = setup["reader"].get(f"/api/assets/{path.format(id=asset.id)}").json()
        rows = body["results"] if "results" in body else [body]
        row = next(r for r in rows if r["id"] == str(asset.id))
        assert [a.get("id") for a in row["parent_assets"] if a] == [str(seen.id)]
        assert {} in row["parent_assets"]
        assert str(hidden.id) not in str(row)

    def test_a_related_object_the_user_cannot_view_is_still_masked(self, setup):
        control = setup["control"]
        seen = Evidence.objects.create(name="Export", folder=setup["own"])
        hidden = Evidence.objects.create(name="Elsewhere", folder=setup["other"])
        control.evidences.add(seen, hidden)

        row = setup["reader"].get(f"/api/applied-controls/{control.id}/").json()
        assert [e.get("id") for e in row["evidences"] if e] == [str(seen.id)]
        assert {} in row["evidences"]
        assert str(hidden.id) not in str(row["evidences"])

    def test_an_administrator_sees_every_related_object(self, setup):
        control = setup["control"]
        hidden = Evidence.objects.create(name="Elsewhere", folder=setup["other"])
        control.evidences.add(hidden)
        row = setup["admin"].get(f"/api/applied-controls/{control.id}/").json()
        assert [e["id"] for e in row["evidences"]] == [str(hidden.id)]
