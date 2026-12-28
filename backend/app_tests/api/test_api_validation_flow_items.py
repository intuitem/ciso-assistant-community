"""Generic links of validation flows: what can be linked, and who sees it."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from core.applied_controls_helper import _rewire_generic_items
from core.models import (
    AppliedControl,
    Asset,
    Evidence,
    Policy,
    SecurityException,
    ValidationFlow,
    ValidationFlowItem,
)
from core.utils import RoleCodename
from iam.models import Folder, Role, RoleAssignment, User

URL = "/api/validation-flows/"


@pytest.fixture
def setup(db):
    root = Folder.get_root_folder()
    own, other = (
        Folder.objects.create(
            parent_folder=root, name=name, content_type=Folder.ContentType.DOMAIN
        )
        for name in ("Own", "Other")
    )
    analyst = User.objects.create_user("flow-analyst@tests.com")
    RoleAssignment.objects.create(
        user=analyst,
        role=Role.objects.get(name=RoleCodename.ANALYST.value),
        folder=root,
        is_recursive=True,
    ).perimeter_folders.add(own)
    client = APIClient()
    client.force_authenticate(analyst)
    admin = APIClient()
    admin.force_authenticate(User.objects.create_superuser("flow-admin@tests.com"))
    return {
        "own": own,
        "other": other,
        "analyst": analyst,
        "client": client,
        "admin": admin,
    }


@pytest.mark.django_db
def test_round_trip_of_old_and_new_types(setup):
    policy = Policy.objects.create(name="Policy", folder=setup["own"])
    control = AppliedControl.objects.create(name="Control", folder=setup["own"])
    asset = Asset.objects.create(name="Asset", folder=setup["own"])
    res = setup["client"].post(
        URL,
        {
            "folder": str(setup["own"].id),
            "policies": [str(policy.id)],
            "applied_controls": [str(control.id)],
            "assets": [str(asset.id)],
        },
        format="json",
    )
    assert res.status_code == 201, res.json()
    data = setup["client"].get(f"{URL}{res.json()['id']}/").json()
    assert [o["id"] for o in data["policies"]] == [str(policy.id)]
    assert [o["id"] for o in data["applied_controls"]] == [str(control.id)]
    assert [o["id"] for o in data["assets"]] == [str(asset.id)]
    assert set(data["linked_models"]) == {"policies", "applied_controls", "assets"}

    def found(query):
        return setup["client"].get(f"{URL}?{query}").json()["count"]

    assert found(f"assets={asset.id}") == 1
    assert found(f"policies={policy.id}") == 1
    assert found("linked_models=assets,policies") == 1
    assert found("linked_models=evidences") == 0
    assert found("linked_models=folder__name") == 0


@pytest.mark.django_db
def test_objects_out_of_sight_are_masked_kept_and_not_linkable(setup):
    hidden = Evidence.objects.create(name="Secret", folder=setup["other"])
    mine = Evidence.objects.create(name="Mine", folder=setup["own"])
    flow = ValidationFlow.objects.create(
        folder=setup["own"], requester=setup["analyst"]
    )
    flow.set_items("evidences", [hidden])
    client = setup["client"]

    for url in (URL, f"{URL}{flow.id}/", f"{URL}{flow.id}/object/"):
        body = client.get(url)
        assert body.status_code == 200
        assert "Secret" not in body.content.decode(), url
        assert str(hidden.id) not in body.content.decode(), url

    res = client.patch(f"{URL}{flow.id}/", {"evidences": [str(mine.id)]}, format="json")
    assert res.status_code == 200, res.json()
    assert set(flow.get_items("evidences")) == {hidden, mine}

    res = client.post(
        URL,
        {"folder": str(setup["own"].id), "evidences": [str(hidden.id)]},
        format="json",
    )
    assert res.status_code in (400, 403)
    assert ValidationFlow.objects.count() == 1


@pytest.mark.django_db
def test_deleting_an_object_drops_its_links(setup):
    policy = Policy.objects.create(name="Policy", folder=setup["own"])
    evidence = Evidence.objects.create(name="Evidence", folder=setup["own"])
    flow = ValidationFlow.objects.create(folder=setup["own"])
    flow.set_items("policies", [policy])
    flow.set_items("evidences", [evidence])
    # A policy can be deleted through its concrete model.
    AppliedControl.objects.get(pk=policy.pk).delete()
    Evidence.objects.filter(pk=evidence.pk).delete()
    assert not ValidationFlowItem.objects.exists()
    assert ValidationFlow.objects.filter(pk=flow.pk).exists()


@pytest.mark.django_db
def test_merging_controls_moves_their_flows(setup):
    source, target = (
        AppliedControl.objects.create(name=name, folder=setup["own"])
        for name in ("source", "target")
    )
    flow = ValidationFlow.objects.create(folder=setup["own"])
    flow.set_items("applied_controls", [source])
    _rewire_generic_items(
        ValidationFlowItem, "validation_flow_id", [source.id], target.id
    )
    assert list(flow.get_items("applied_controls")) == [target]


@pytest.mark.django_db
def test_lists_cost_the_same_for_one_or_many_flows(setup):
    def linked(index):
        exception = SecurityException.objects.create(
            name=f"e{index}", folder=setup["own"]
        )
        flow = ValidationFlow.objects.create(folder=setup["own"])
        flow.set_items("security_exceptions", [exception])

    def cost(url):
        with CaptureQueriesContext(connection) as queries:
            assert setup["admin"].get(url).status_code == 200
        return sum("validationflow" in query["sql"] for query in queries)

    urls = (URL, "/api/security-exceptions/")
    linked(0)
    [cost(url) for url in urls]
    one = [cost(url) for url in urls]
    for index in range(1, 6):
        linked(index)
    assert [cost(url) for url in urls] == one

    row = setup["admin"].get("/api/security-exceptions/").json()["results"][0]
    assert len(row["validation_flows"]) == 1
