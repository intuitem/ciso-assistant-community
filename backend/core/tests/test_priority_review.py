"""Priority review: impact x effort quadrants and applying suggested priorities."""

from unittest import mock
import uuid

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from core.models import AppliedControl
from core.startup import startup
from iam.models import Folder, Role, RoleAssignment, User, UserGroup


def _domain(name):
    return Folder.objects.create(
        name=name,
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )


def _grant(user, folder, codenames):
    role = Role.objects.create(name=f"role-{folder.name}", folder=folder)
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    group = UserGroup.objects.create(name=f"group-{folder.name}", folder=folder)
    group.user_set.add(user)
    RoleAssignment.objects.create(
        user_group=group, role=role, folder=folder, is_recursive=True
    ).perimeter_folders.add(folder)


@pytest.fixture
def setup(db):
    startup(sender=None, **{})
    editable, readonly = _domain("Editable"), _domain("ReadOnly")
    user = User.objects.create_user("prio@review.test")
    _grant(
        user, editable, ["view_folder", "view_appliedcontrol", "change_appliedcontrol"]
    )
    _grant(user, readonly, ["view_folder", "view_appliedcontrol"])
    mk = AppliedControl.objects.create
    controls = {
        "quick": mk(name="quick", folder=editable, control_impact=5, effort="S"),
        "conflict": mk(
            name="conflict", folder=editable, control_impact=1, effort="XL", priority=1
        ),
        "unestimated": mk(name="unestimated", folder=editable, effort="M"),
        "done": mk(
            name="done", folder=editable, control_impact=4, effort="XS", status="active"
        ),
        "readonly": mk(name="readonly", folder=readonly, control_impact=4, effort="L"),
    }
    client = APIClient()
    client.force_authenticate(user=user)
    return client, controls, editable


def test_quadrant_rule():
    q = AppliedControl.get_quadrant
    assert [q(3, "S"), q(3, "M"), q(2, "M"), q(2, "L"), q(None, "S"), q(4, None)] == [
        "quick_win",
        "major_project",
        "fill_in",
        "questionable",
        None,
        None,
    ]


@pytest.mark.django_db
def test_impact_effort_rows(setup):
    client, controls, editable = setup
    rows = {
        r["name"]: r for r in client.get("/api/applied-controls/impact_effort/").json()
    }
    assert set(rows) == {"quick", "conflict", "unestimated", "readonly"}
    assert (rows["quick"]["quadrant"], rows["quick"]["suggested_priority"]) == (
        "quick_win",
        1,
    )
    assert rows["conflict"]["suggested_priority"] == 4
    assert rows["unestimated"]["quadrant"] is None
    assert rows["quick"]["editable"] and not rows["readonly"]["editable"]

    done = client.get("/api/applied-controls/impact_effort/?include_done=true").json()
    assert "done" in {r["name"] for r in done}
    scoped = client.get(
        f"/api/applied-controls/impact_effort/?folder={editable.id}"
    ).json()
    assert "readonly" not in {r["name"] for r in scoped}
    assert (
        client.get("/api/applied-controls/impact_effort/?folder=nope").status_code
        == 400
    )


@pytest.mark.django_db
def test_apply_never_overwrites_unexpected_or_forbidden(setup):
    client, c, _ = setup
    url = "/api/applied-controls/apply_priority_suggestions/"
    res = client.post(
        url,
        {
            "items": [
                {"id": str(c["quick"].id), "expected_priority": None},
                # stale: the client thinks it is empty, it is P1
                {"id": str(c["conflict"].id), "expected_priority": None},
                {"id": str(c["readonly"].id), "expected_priority": None},
                {"id": str(c["unestimated"].id), "expected_priority": None},
            ]
        },
        format="json",
    )
    assert res.json() == {"updated": 1, "skipped": 3}
    for obj in c.values():
        obj.refresh_from_db()
    assert (c["quick"].priority, c["conflict"].priority, c["readonly"].priority) == (
        1,
        1,
        None,
    )

    # explicit opt-in on a conflict overwrites it
    res = client.post(
        url,
        {"items": [{"id": str(c["conflict"].id), "expected_priority": 1}]},
        format="json",
    )
    assert res.json() == {"updated": 1, "skipped": 0}
    c["conflict"].refresh_from_db()
    assert c["conflict"].priority == 4
    assert client.post(url, {"items": "x"}, format="json").status_code == 400


@pytest.mark.django_db
def test_unknown_folder_answers_like_an_invisible_one(setup):
    client, _, _ = setup
    url = f"/api/applied-controls/impact_effort/?folder={uuid.uuid4()}"
    assert client.get(url).json() == []


@pytest.mark.django_db
def test_apply_goes_through_perform_update(setup):
    client, c, _ = setup
    with mock.patch("core.views.dispatch_webhook_event") as dispatch:
        res = client.post(
            "/api/applied-controls/apply_priority_suggestions/",
            {"items": [{"id": str(c["quick"].id), "expected_priority": None}]},
            format="json",
        )
    assert res.json() == {"updated": 1, "skipped": 0}
    dispatch.assert_called_once()


@pytest.mark.django_db
def test_impact_effort_query_count_is_flat(setup):
    client, _, editable = setup
    url = "/api/applied-controls/impact_effort/"

    def count():
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(url).status_code == 200
        return len(ctx.captured_queries)

    count()  # warm per-request caches (root folder, roles)
    before = count()
    AppliedControl.objects.bulk_create(
        AppliedControl(name=f"bulk-{i}", folder=editable, control_impact=3, effort="M")
        for i in range(50)
    )
    assert count() == before


@pytest.mark.django_db
def test_deferred_snapshots_compute_each_folder_once(setup):
    from metrology.models import BuiltinMetricSample

    _, c, editable = setup
    with mock.patch.object(
        BuiltinMetricSample, "compute_metrics", return_value={}
    ) as compute:
        with BuiltinMetricSample.deferred_snapshots():
            for name in ("quick", "conflict", "unestimated"):
                c[name].save()
            assert compute.call_count == 0
    assert compute.call_count == 1
    assert BuiltinMetricSample.objects.filter(object_id=editable.id).exists()
