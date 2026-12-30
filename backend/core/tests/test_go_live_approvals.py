"""Journey gates that wait for an approval, over the API with real roles."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from knox.models import AuthToken
from library.preset_executor import PresetExecutor
from library.utils import upsert_preset_from_stored_library
from pmbok.models import Project
from rest_framework.test import APIClient

from core.apps import startup
from core.asset_tiers import set_asset_tier
from core.models import (
    Asset,
    Evidence,
    FindingsAssessment,
    Perimeter,
    Preset,
    PresetJourney,
    PresetJourneyStep,
    ProducedObjectLink,
    SecurityException,
    Team,
    Terminology,
    ValidationFlow,
)
from core.preset_editor import _validate_steps
from core.tasks import expire_validation_flows
from core.tests.test_approval_guards import make_domain, make_user

pytestmark = pytest.mark.django_db
Status = PresetJourneyStep.Status

STEPS = [
    {"key": "check", "title": "Check", "phase": "Build"},
    {"key": "build_gate", "title": "B", "phase": "Build", "kind": "gate"}
    | {"tiers": ["important"]},
    {"key": "important", "title": "Go-live", "phase": "Run", "kind": "gate"}
    | {"tiers": ["important"]},
    {"key": "critical", "title": "Central go-live", "phase": "Run", "kind": "gate"}
    | {"tiers": ["critical"]},
]


def tier(name):
    return Terminology.objects.get_or_create(
        field_path=Terminology.FieldPath.ASSET_SECURITY_TIER, name=name
    )[0]


def set_tier(w, name, asset=None, user=None, note=""):
    asset = asset or w.asset
    asset.refresh_from_db()
    set_asset_tier(asset, tier(name), source="manual", user=user, note=note)


def start(w, name="Shop", initial="important"):
    asset = Asset.objects.create(name=name, folder=w.d)
    set_tier(w, initial, asset)
    project = Project.objects.create(name=name, folder=w.d, main_asset=asset)
    journey = PresetExecutor(w.preset, w.admin).apply(
        folder_id=str(w.d.id),
        create_objects=False,
        apply_feature_flags=False,
        project=project,
    )
    return asset, project, journey


@pytest.fixture
def w(db):
    startup(sender=None)
    w = SimpleNamespace()
    w.d, w.d2 = make_domain("D1"), make_domain("D2")
    w.ana, w.ana_c = make_user("ana", "BI-UG-ANA", w.d)
    w.app, w.app_c = make_user("app", "BI-UG-APP", w.d)
    w.mgr, w.mgr_c = make_user("mgr", "BI-UG-DMA", w.d)
    w.reader, w.reader_c = make_user("reader", "BI-UG-AUD", w.d)
    w.admin, w.admin_c = make_user("admin", "BI-UG-ADM", Folder.get_root_folder())
    w.preset = Preset.objects.create(name="P", steps=STEPS)
    w.asset, w.project, w.journey = start(w)
    return w


def step(w, key="important"):
    return w.journey.steps.get(key=key)


def statuses(w):
    return dict(w.journey.steps.values_list("key", "status"))


def ask(w, key="important", client=None, **data):
    return (client or w.ana_c).put(
        f"/api/journey-steps/{step(w, key).id}/request-approval/",
        {"approver": str(w.app.id), **data},
        format="json",
    )


def asked(w, key="important", **data):
    res = ask(w, key, **data)
    assert res.status_code == 200, res.content
    return step(w, key).validation_flow


def decide(client, flow, status):
    res = client.patch(
        f"/api/validation-flows/{flow.id}/", {"status": status}, format="json"
    )
    assert res.status_code == 200, res.content
    return res


def patch(client, target, **data):
    return client.patch(f"/api/journey-steps/{target.id}/", data, format="json")


def limited(name, folder, *codenames):
    """A user whose only role, on `folder`, grants `codenames`."""
    user = User.objects.create_user(f"{name}@limited.test", is_published=True)
    role = Role.objects.create(name=name)
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
    ).perimeter_folders.add(folder)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return user, client


# ---------- asking ----------


def test_asking_does_not_need_the_right_to_change_the_step(w):
    views = [f"view_{m}" for m in ("presetjourney", "presetjourneystep", "user")]
    _, viewer_c = limited("viewer", w.d, *views, "view_validationflow")
    assert ask(w, client=viewer_c).status_code == 403
    assert step(w).status == Status.NOT_STARTED
    _, asker_c = limited(
        "asker", Folder.get_root_folder(), *views, "add_validationflow"
    )
    assert patch(asker_c, step(w), status="in_progress").status_code == 403
    assert ask(w, client=asker_c).status_code == 200


def test_an_analyst_asks(w):
    res = ask(w, request_notes="Ready")
    assert res.status_code == 200, res.content
    flow = step(w).validation_flow
    assert (res.json()["status"], res.json()["approval"]["id"]) == (
        Status.IN_PROGRESS,
        str(flow.id),
    )
    assert "validation_flow" not in res.json()
    assert (flow.requester, flow.approver, flow.folder) == (w.ana, w.app, w.d)
    assert flow.request_notes == "Ready"
    assert flow.lock_on_accept is False
    assert list(flow.get_items("assets")) == [w.asset]
    # One request at a time.
    assert ask(w).status_code == 400
    assert ValidationFlow.objects.count() == 1


def test_who_and_what_cannot_ask(w):
    assert ask(w, client=w.reader_c).status_code == 403
    _, stranger = make_user("stranger", "BI-UG-ANA", w.d2)
    assert ask(w, client=stranger).status_code == 404
    assert ask(w, approver=None).status_code == 400
    assert ask(w, approver=str(w.ana.id)).status_code == 400
    assert ask(w, key="check").status_code == 400
    assert ask(w, key="critical").status_code == 400  # not applicable
    url = f"/api/journey-steps/{step(w).id}/request-approval/"
    assert w.ana_c.put(url, [], format="json").status_code == 400
    assert not ValidationFlow.objects.exists()
    assert step(w).status == Status.NOT_STARTED


def test_the_linked_work_is_signed_off_but_not_locked(w):
    pentest = FindingsAssessment.objects.create(name="Pentest", folder=w.d)
    away = Evidence.objects.create(name="Away", folder=w.d2)
    direct = Evidence.objects.create(name="Direct", folder=w.d)
    ProducedObjectLink.record(step(w, "check"), pentest)
    ProducedObjectLink.record(step(w, "check"), away)
    w.journey.steps.filter(key="build_gate").update(
        target_model="evidences", target_ref=str(direct.id)
    )
    preview = w.ana_c.get(f"/api/journey-steps/{step(w).id}/request-approval/").json()
    assert {(o["type"], o["id"]) for o in preview["linked_work"]} == {
        ("assets", str(w.asset.id)),
        ("findings_assessments", str(pentest.id)),
        ("evidences", str(direct.id)),
    }
    assert preview["hidden_work"] == 1
    assert [s["title"] for s in preview["open_steps"]] == ["Check", "B"]

    flow = asked(w)
    assert flow.items.count() == 3
    decide(w.app_c, flow, "accepted")
    pentest.refresh_from_db()
    assert pentest.is_locked is False


@pytest.mark.parametrize("status", ["accepted", "rejected"])
def test_a_go_live_decision_leaves_the_exceptions_alone(w, status):
    exception = SecurityException.objects.create(
        name="E", folder=w.d, status=SecurityException.Status.IN_REVIEW
    )
    ProducedObjectLink.record(step(w, "check"), exception)
    flow = asked(w)
    assert flow.get_items("security_exceptions").exists()
    decide(w.app_c, flow, status)
    exception.refresh_from_db()
    assert exception.status == SecurityException.Status.IN_REVIEW


def test_suggested_approver(w):
    def suggested(client, key="important"):
        url = f"/api/journey-steps/{step(w, key).id}/request-approval/"
        return client.get(url).json()["suggested_approver"]

    assert suggested(w.ana_c) is None
    Project.objects.filter(pk=w.project.pk).update(sponsor=w.app.actor)
    assert suggested(w.ana_c)["id"] == str(w.app.id)
    assert suggested(w.mgr_c)["type"] == "user"
    assert suggested(w.ana_c, "critical") is None
    Project.objects.filter(pk=w.project.pk).update(sponsor=w.ana.actor)
    assert suggested(w.ana_c) is None
    team = Team.objects.create(name="T", folder=w.d, leader=w.app)
    Project.objects.filter(pk=w.project.pk).update(sponsor=team.actor)
    assert suggested(w.ana_c)["type"] == "team"
    hidden = Team.objects.create(name="H", folder=w.d2, leader=w.app)
    Project.objects.filter(pk=w.project.pk).update(sponsor=hidden.actor)
    assert suggested(w.ana_c) is None


# ---------- the step follows ----------


def test_approved_then_revoked(w):
    flow = asked(w)
    decide(w.app_c, flow, "accepted")
    done = step(w)
    assert (done.status, done.completed_by) == (Status.DONE, w.app)
    assert done.completed_at == flow.stages.get().approvers.get().decided_at
    # Revoking is the only way back, administrators included.
    for client in (w.mgr_c, w.admin_c):
        for status in ("not_started", "in_progress", "skipped"):
            res = patch(client, done, status=status, notes="x")
            assert res.status_code == 400, (status, res.content)
        assert patch(client, done, status="done", notes="ok").status_code == 200
    done.refresh_from_db()
    assert (done.completed_by, done.notes) == (w.app, "ok")

    decide(w.app_c, flow, "revoked")
    reopened = step(w)
    assert (reopened.status, reopened.completed_by, reopened.completed_at) == (
        Status.IN_PROGRESS,
        None,
        None,
    )
    # Shown with the revocation's date, not the approval's.
    dashboard = w.ana_c.get(f"/api/journeys/{w.journey.id}/dashboard/").json()
    shown = next(x for x in dashboard["steps"] if x["id"] == str(done.id))["approval"]
    event = flow.events.get(event_type="revoked")
    assert shown["decided_by"] == str(w.app)
    assert datetime.fromisoformat(shown["decided_at"]) == event.created_at
    assert asked(w) != flow
    # The previous request no longer moves the step.
    flow.delete()
    assert step(w).status == Status.IN_PROGRESS


def test_all_stages_must_approve(w):
    boss, boss_c = make_user("boss", "BI-UG-APP", w.d)
    stages = [{"approvers": [{"user": str(u.id)}]} for u in (w.app, boss)]
    flow = asked(w, approver=None, stages=stages)
    decide(w.app_c, flow, "accepted")
    assert step(w).status == Status.IN_PROGRESS
    decide(boss_c, flow, "accepted")
    assert (step(w).status, step(w).completed_by) == (Status.DONE, boss)


@pytest.mark.parametrize("end", ["rejected", "dropped", "expired"])
def test_a_request_that_fails_can_be_sent_again(w, end):
    flow = asked(w)
    if end == "expired":
        ValidationFlow.objects.filter(pk=flow.pk).update(
            validation_deadline=date.today() - timedelta(days=1)
        )
        expire_validation_flows.call_local()
    else:
        decide(w.app_c if end == "rejected" else w.ana_c, flow, end)
    assert ValidationFlow.objects.get(pk=flow.pk).status == end
    assert step(w).status == Status.IN_PROGRESS
    assert asked(w) != flow


def test_requested_changes_keep_the_request_open(w):
    flow = asked(w)
    decide(w.app_c, flow, "change_requested")
    assert ask(w).status_code == 400
    decide(w.ana_c, flow, "submitted")
    decide(w.app_c, flow, "accepted")
    assert step(w).status == Status.DONE


@pytest.mark.parametrize("approved", [True, False])
def test_deleting_the_request_reopens_the_step(w, approved):
    flow = asked(w)
    if approved:
        decide(w.app_c, flow, "accepted")
    ValidationFlow.objects.filter(pk=flow.pk).delete()
    reopened = step(w)
    assert (reopened.status, reopened.completed_by, reopened.validation_flow) == (
        Status.NOT_STARTED,
        None,
        None,
    )


def test_a_domain_with_requests_can_be_deleted(w):
    decide(w.app_c, asked(w), "accepted")
    w.d.delete()
    assert not PresetJourneyStep.objects.exists()


def test_an_ordinary_request_behaves_as_before(w):
    before = statuses(w)
    findings = FindingsAssessment.objects.create(name="F", folder=w.d)
    exception = SecurityException.objects.create(
        name="E", folder=w.d, status=SecurityException.Status.IN_REVIEW
    )
    made = w.mgr_c.post(
        "/api/validation-flows/",
        {
            "folder": str(w.d.id),
            "approver": str(w.app.id),
            "assets": [str(w.asset.id)],
            "findings_assessments": [str(findings.id)],
            "security_exceptions": [str(exception.id)],
        },
        format="json",
    )
    assert made.status_code == 201, made.content
    flow = ValidationFlow.objects.get()
    decide(w.app_c, flow, "accepted")
    findings.refresh_from_db()
    exception.refresh_from_db()
    assert findings.is_locked
    assert exception.status == SecurityException.Status.APPROVED
    page = w.app_c.get(f"/api/validation-flows/{flow.id}/").json()
    assert page["journey_request"] is None
    decide(w.app_c, flow, "revoked")
    flow.delete()
    assert statuses(w) == before


# ---------- guards ----------


def test_done_is_never_set_by_hand(w):
    for client in (w.mgr_c, w.admin_c):
        res = patch(client, step(w), status="done")
        assert res.status_code == 400
        assert "journeyGateNeedsApproval" in str(res.json())
    assert patch(w.mgr_c, step(w), status="in_progress").status_code == 200
    assert patch(w.mgr_c, step(w, "check"), status="done").status_code == 200
    asked(w)
    assert patch(w.mgr_c, step(w), status="not_started").status_code == 400
    assert patch(w.mgr_c, step(w), notes="Later").status_code == 200


def test_the_rule_holds_outside_projects(w):
    journey = PresetJourney.objects.create(name="J", folder=w.d)
    gate = PresetJourneyStep.objects.create(
        journey=journey, key="g", order=0, title="G", kind="gate"
    )
    assert patch(w.mgr_c, gate, status="done").status_code == 400
    url = f"/api/journey-steps/{gate.id}/request-approval/"
    res = w.ana_c.put(url, {"approver": str(w.app.id)}, format="json")
    assert res.status_code == 200, res.content
    gate.refresh_from_db()
    decide(w.app_c, gate.validation_flow, "accepted")
    gate.refresh_from_db()
    assert gate.status == Status.DONE


def test_a_gate_already_done_by_hand_stays_done(w):
    w.journey.steps.filter(key="important").update(status=Status.DONE)
    set_tier(w, "standard")
    assert step(w).status == Status.DONE
    assert patch(w.mgr_c, step(w), status="in_progress").status_code == 200
    assert patch(w.mgr_c, step(w), status="done").status_code == 400


def test_only_administrators_skip_and_say_why(w):
    flow = asked(w)
    assert patch(w.mgr_c, step(w), status="skipped", notes="x").status_code == 403
    assert patch(w.admin_c, step(w), status="skipped").status_code == 400
    assert patch(w.admin_c, step(w), status="skipped", notes=" ").status_code == 400
    flow.refresh_from_db()
    assert flow.status == "submitted"
    res = patch(w.admin_c, step(w), status="skipped", notes="Pilot")
    assert res.status_code == 200, res.content
    skipped = step(w)
    assert (skipped.status, skipped.notes, skipped.completed_by) == (
        Status.SKIPPED,
        "Pilot",
        w.admin,
    )
    flow.refresh_from_db()
    assert flow.status == "dropped"
    # The reason stays the administrator's; a domain manager may undo the skip.
    for client in (w.mgr_c, w.ana_c):
        assert patch(client, skipped, notes="").status_code == 403
    assert patch(w.ana_c, skipped, status="not_started").status_code == 403
    assert ask(w).status_code == 400
    flow.delete()
    assert step(w).status == Status.SKIPPED
    assert patch(w.mgr_c, skipped, status="done").status_code == 400
    assert patch(w.mgr_c, skipped, status="not_started").status_code == 200
    reopened = step(w)
    assert (reopened.status, reopened.completed_by) == (Status.NOT_STARTED, None)
    assert ask(w).status_code == 200


def test_undoing_a_skip_takes_the_management_of_the_journeys_domain(w):
    def skipped():
        w.journey.steps.filter(key="important").update(status=Status.SKIPPED)
        return step(w)

    elsewhere, elsewhere_c = make_user("elsewhere", "BI-UG-DMA", w.d2)
    assert patch(elsewhere_c, skipped(), status="not_started").status_code == 404
    # Manager of another domain, analyst on this one.
    UserGroup.objects.get(name="BI-UG-ANA", folder=w.d).user_set.add(elsewhere)
    assert patch(elsewhere_c, skipped(), status="not_started").status_code == 403
    assert patch(w.mgr_c, skipped(), status="not_started").status_code == 200


def test_work_no_request_can_hold_is_reported(w):
    shown = Perimeter.objects.create(name="Shown", folder=w.d)
    away = Perimeter.objects.create(name="Away", folder=w.d2)
    for obj in (shown, away):
        ProducedObjectLink.record(step(w, "check"), obj)
    expected = [{"model": "perimeter", "id": str(shown.id), "str": str(shown)}]
    preview = w.ana_c.get(f"/api/journey-steps/{step(w).id}/request-approval/").json()
    assert (preview["not_covered"], preview["not_covered_hidden"]) == (expected, 1)
    flow = asked(w)
    seen = w.app_c.get(f"/api/validation-flows/{flow.id}/").json()["journey_request"]
    assert (seen["not_covered"], seen["not_covered_hidden"]) == (expected, 1)
    assert seen["left_out"] == []


# ---------- tiers ----------


def test_a_new_journey_only_opens_the_gates_of_its_tier(w):
    NS, NA = Status.NOT_STARTED, Status.NOT_APPLICABLE
    assert statuses(w) == {
        "check": NS,
        "build_gate": NS,
        "important": NS,
        "critical": NA,
    }
    _, _, standard = start(w, "Std", "standard")
    assert set(standard.steps.filter(kind="gate").values_list("status", flat=True)) == {
        NA
    }


def test_lowering_the_tier_never_removes_an_open_gate(w):
    set_tier(w, "critical")
    assert step(w).status == Status.NOT_APPLICABLE
    assert step(w, "critical").status == Status.NOT_STARTED
    # No critical gate in this phase to replace it.
    assert step(w, "build_gate").status == Status.NOT_STARTED
    for name in ("important", "standard", "important"):
        set_tier(w, name)
        assert step(w, "critical").status == Status.NOT_STARTED
        assert step(w).status == Status.NOT_APPLICABLE
    decide(w.app_c, asked(w, "critical"), "accepted")
    set_tier(w, "important")
    assert step(w).status == Status.NOT_APPLICABLE


def test_raising_the_tier_after_an_approval_asks_for_a_new_one(w):
    decide(w.app_c, asked(w), "accepted")
    set_tier(w, "critical")
    assert (step(w).status, step(w, "critical").status) == (
        Status.DONE,
        Status.NOT_STARTED,
    )


def test_raising_the_tier_while_a_request_waits(w):
    flow = asked(w)
    set_tier(w, "critical")
    assert step(w).status == Status.IN_PROGRESS
    assert step(w, "critical").status == Status.NOT_STARTED
    decide(w.app_c, flow, "rejected")
    assert step(w).status == Status.NOT_APPLICABLE
    assert step(w, "critical").status == Status.NOT_STARTED


@pytest.mark.parametrize("sent", [True, False])
def test_raising_the_tier_replaces_a_gate_with_nothing_waiting(w, sent):
    if sent:
        decide(w.app_c, asked(w), "rejected")
    else:
        patch(w.mgr_c, step(w), status="in_progress")
    set_tier(w, "critical")
    assert step(w).status == Status.NOT_APPLICABLE


def test_custom_tiers_have_no_order(w):
    set_tier(w, "critical")
    set_tier(w, "house")
    assert step(w, "critical").status == Status.NOT_STARTED
    set_tier(w, "important")
    set_tier(w, "standard")
    assert step(w, "critical").status == Status.NOT_STARTED


def test_swapping_the_asset_keeps_the_open_gate(w):
    other = Asset.objects.create(name="Other", folder=w.d)
    set_tier(w, "standard", other)
    for asset in (other, w.asset):
        res = w.mgr_c.patch(
            f"/api/pmbok/projects/{w.project.id}/",
            {"main_asset": str(asset.id)},
            format="json",
        )
        assert res.status_code == 200, res.content
        assert step(w).status == Status.NOT_STARTED


def test_an_upgrade_keeps_the_approval(w):
    decide(w.app_c, asked(w), "accepted")
    set_tier(w, "standard")
    w.preset.version += 1
    w.preset.steps = [s for s in STEPS if s["key"] != "important"] + [
        {"key": "new", "title": "N", "phase": "Run", "kind": "gate"}
        | {"tiers": ["critical"]}
    ]
    w.preset.save()
    PresetExecutor(w.preset, w.admin).upgrade_journey(w.journey)
    assert step(w).status == Status.DONE
    assert step(w).validation_flow is not None
    assert step(w, "build_gate").status == Status.NOT_STARTED
    assert step(w, "new").status == Status.NOT_APPLICABLE
    set_tier(w, "critical")
    assert step(w, "new").status == Status.NOT_STARTED


def test_an_upgrade_outside_projects_keeps_the_approval(w):
    journey = PresetExecutor(w.preset, w.admin).apply(
        folder_id=str(w.d.id), create_objects=False, apply_feature_flags=False
    )
    gate = journey.steps.get(key="important")
    assert gate.status == Status.NOT_STARTED
    url = f"/api/journey-steps/{gate.id}/request-approval/"
    assert (
        w.ana_c.put(url, {"approver": str(w.app.id)}, format="json").status_code == 200
    )
    w.preset.version += 1
    w.preset.steps = STEPS[:1]
    w.preset.save()
    PresetExecutor(w.preset, w.admin).upgrade_journey(
        journey, apply_feature_flags=False
    )
    assert set(journey.steps.values_list("key", flat=True)) == {"check", "important"}


# ---------- what people see ----------


def test_the_approver_sees_what_matters_before_deciding(w):
    set_tier(w, "critical")
    set_tier(w, "important", user=w.ana, note="Smaller scope")
    shown = Evidence.objects.create(name="Shown", folder=w.d)
    away = Evidence.objects.create(name="Away", folder=w.d2)
    for obj in (shown, away):
        ProducedObjectLink.record(step(w, "check"), obj)
    # Can decide, sees the evidences, but neither the journey nor the project.
    rights = ["view_validationflow", "change_validationflow", "view_evidence"]
    signer, signer_c = limited("signer", w.d, *rights, "view_asset")
    _, other_c = limited("other", w.d, *rights)
    flow = asked(w, "critical", approver=str(signer.id), assets=[str(w.asset.id)])
    assert flow.items.count() == 1
    url = f"/api/validation-flows/{flow.id}/"
    seen = signer_c.get(url).json()["journey_request"]
    assert seen["step"] == "Central go-live"
    assert seen["journey"] == {"id": None, "name": w.journey.name}
    assert seen["project"] == {"id": None, "name": "Shop"}
    assert [s["title"] for s in seen["open_steps"]] == ["Check", "B"]
    lowered = seen["tier_changes"][0]
    assert (lowered["from"], lowered["to"]) == ("Critical", "Important")
    assert (lowered["note"], lowered["changed_by"]) == ("Smaller scope", str(w.ana))
    assert len(seen["tier_changes"]) == 2
    assert [o["str"] for o in seen["left_out"]] == [str(shown)]
    assert seen["left_out_hidden"] == 1
    assert "Away" not in str(seen)
    # Nobody's list grows heavier.
    listed = signer_c.get("/api/validation-flows/").json()["results"]
    assert [row["journey_request"] for row in listed] == [None]
    # Not asked, and without the journey.
    assert other_c.get(url).json()["journey_request"] is None

    decide(signer_c, flow, "accepted")
    closed = signer_c.get(url).json()["journey_request"]
    assert set(closed) == {"step", "journey", "project"}


def test_sign_offs_on_the_project_and_the_asset(w):
    asset_url = f"/api/assets/{w.asset.id}/sign-offs/"
    assert w.ana_c.get(asset_url).json() == []
    decide(w.app_c, asked(w), "accepted")
    (row,) = w.ana_c.get(asset_url).json()
    assert row["project"]["id"] == str(w.project.id)
    assert row["approval"]["decided_by"] == str(w.app)
    assert row["approval"]["status"] == "accepted"
    _, stranger = make_user("stranger", "BI-UG-ANA", w.d2)
    assert stranger.get(asset_url).status_code == 404
    # The asset, but neither the request nor the project.
    _, viewer_c = limited("viewer", w.d, "view_asset")
    assert viewer_c.get(asset_url).json() == []

    # What the project's Security tab and the journey page read.
    listed = w.ana_c.get(f"/api/journeys/?project={w.project.id}").json()["results"][0]
    dashboard = w.ana_c.get(f"/api/journeys/{w.journey.id}/dashboard/").json()
    for steps in (listed["steps"], dashboard["steps"]):
        gate = next(s for s in steps if s["key"] == "important")
        assert gate["approval"] == row["approval"]
    _, blind_c = limited("blind", w.d, "view_presetjourney", "view_presetjourneystep")
    dashboard = blind_c.get(f"/api/journeys/{w.journey.id}/dashboard/").json()
    gate = next(s for s in dashboard["steps"] if s["key"] == "important")
    assert gate["approval"] == {"status": "accepted"}


def test_the_journey_page_is_told_what_the_reader_may_do(w):
    def told(client):
        res = client.get(f"/api/journeys/{w.journey.id}/dashboard/")
        assert res.status_code == 200, res.content
        return res.json()

    work = {"add_validationflow", "change_presetjourneystep", "delete_presetjourney"}
    assert set(told(w.admin_c)["permissions"]) == work | {"change_folder"}
    assert set(told(w.mgr_c)["permissions"]) == work | {"change_folder"}
    assert set(told(w.ana_c)["permissions"]) == work
    assert told(w.reader_c)["permissions"] == []
    assert "change_presetjourneystep" not in told(w.app_c)["permissions"]
    # Even when the domain itself is out of their sight.
    _, worker_c = limited(
        "worker",
        w.d,
        "view_presetjourney",
        "view_presetjourneystep",
        "change_presetjourneystep",
    )
    page = told(worker_c)
    assert not page["journey"]["folder"]
    assert page["permissions"] == ["change_presetjourneystep"]
    assert patch(worker_c, step(w, "check"), status="in_progress").status_code == 200


def test_only_library_templates_start_from_a_project(w):
    def told():
        return w.admin_c.get(f"/api/presets/{w.preset.id}/").json()["for_projects"]

    def apply():
        return w.admin_c.post(
            f"/api/presets/{w.preset.id}/apply/",
            {"folder_id": str(w.d.id)},
            format="json",
        )

    # Its steps have tiers, but projects cannot start it: Journeys must.
    assert told() is False
    started = apply()
    assert started.status_code == 201, started.content

    Preset.objects.filter(pk=w.preset.pk).update(
        urn="urn:test:risk:preset:p", version=2
    )
    assert told() is True
    journeys = PresetJourney.objects.count()
    assert apply().status_code == 400
    assert PresetJourney.objects.count() == journeys
    # Those already started without a project go on.
    old = PresetJourney.objects.get(pk=started.json()["journey_id"])
    PresetJourney.objects.filter(pk=old.pk).update(applied_version=1)
    upgraded = w.admin_c.post(f"/api/journeys/{old.pk}/upgrade/")
    assert upgraded.status_code == 200, upgraded.content
    old.refresh_from_db()
    assert old.applied_version == 2
    assert patch(w.ana_c, old.steps.get(key="check"), status="done").status_code == 200


# ---------- two people at once ----------


# Skipped before its fixtures: transactional_db empties the database for later tests.
needs_row_locks = pytest.mark.skipif(
    connection.vendor != "postgresql", reason="SQLite has no row locks"
)


def together(*calls):
    """Run the calls at the same instant, each on its own connection."""
    barrier = Barrier(len(calls))

    def run(call):
        try:
            barrier.wait()
            return call().status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


@needs_row_locks
def test_two_requests_at_once(transactional_db, w):
    codes = together(lambda: ask(w), lambda: ask(w, client=w.mgr_c))
    assert sorted(codes) == [200, 400]
    assert ValidationFlow.objects.count() == 1


@needs_row_locks
def test_an_approval_and_a_skip_at_once(transactional_db, w):
    flow, gate = asked(w), step(w)
    url = f"/api/validation-flows/{flow.id}/"
    codes = together(
        lambda: w.app_c.patch(url, {"status": "accepted"}, format="json"),
        lambda: patch(w.admin_c, gate, status="skipped", notes="Pilot"),
    )
    flow.refresh_from_db()
    # Whoever comes first wins; the step and the request always agree.
    assert codes.count(200) == 1, codes
    assert (step(w).status, flow.status) in (
        (Status.DONE, "accepted"),
        (Status.SKIPPED, "dropped"),
    )


@needs_row_locks
def test_a_journey_deleted_while_an_approval_is_asked(transactional_db, w):
    journey = w.journey.pk
    codes = together(
        lambda: ask(w),
        lambda: w.mgr_c.delete(f"/api/journeys/{journey}/"),
    )
    assert codes[0] in (200, 404) and codes[1] in (204, 400), codes
    # No open request is left without its step.
    for flow in ValidationFlow.objects.filter(status="submitted"):
        assert flow.journey_steps.exists()


@needs_row_locks
def test_requests_are_locked_before_their_steps(transactional_db, w):
    """Or a deletion and a decision could wait for each other."""

    def locks(call):
        with CaptureQueriesContext(connection) as queries:
            assert call().status_code in (200, 204)
        tables = ("core_validationflow", "core_presetjourneystep")
        return [
            table
            for query in queries
            if "FOR UPDATE" in query["sql"]
            for table in tables
            if f'FROM "{table}"' in query["sql"]
        ][:2]

    expected = ["core_validationflow", "core_presetjourneystep"]
    flow = asked(w)
    assert (
        locks(lambda: w.admin_c.delete(f"/api/validation-flows/{flow.id}/")) == expected
    )
    asked(w)
    assert (
        locks(lambda: patch(w.admin_c, step(w), status="skipped", notes="P"))
        == expected
    )
    assert patch(w.admin_c, step(w), status="not_started").status_code == 200
    asked(w)
    assert locks(lambda: w.mgr_c.delete(f"/api/journeys/{w.journey.id}/")) == expected


# ---------- default approvers ----------


def one_of(*people, mode="any"):
    kinds = {User: "user", Team: "team"}
    return [
        {
            "mode": mode,
            "approvers": [{kinds[type(who)]: str(who.pk)} for who in people],
        }
    ]


def set_defaults(w, stages, domains=(), key="important", client=None):
    return (client or w.admin_c).put(
        f"/api/presets/{w.preset.id}/default-approvers/",
        {
            "step": key,
            "stages": stages,
            "domains": [{"folder": str(f.id), "stages": s} for f, s in domains],
        },
        format="json",
    )


def defaults(w, *args, **kwargs):
    res = set_defaults(w, *args, **kwargs)
    assert res.status_code == 200, res.content
    return res.json()["steps"]


def ask_default(w, client=None, **data):
    return (client or w.ana_c).put(
        f"/api/journey-steps/{step(w).id}/request-approval/", data, format="json"
    )


def approvers_of(flow):
    return {
        row.user or row.team for s in flow.stages.all() for row in s.approvers.all()
    }


@pytest.fixture
def central(w):
    """An approver whose team the analyst cannot see."""
    boss, boss_c = make_user("boss", "BI-UG-GAP", Folder.get_root_folder())
    team = Team.objects.create(name="Central", folder=w.d2, leader=boss)
    # Chosen by the analyst, it would be refused.
    refused = ask(w, approver=None, stages=one_of(team))
    assert "validationApproverNotVisible" in str(refused.json())
    return SimpleNamespace(boss=boss, boss_c=boss_c, team=team)


def test_only_administrators_see_and_set_default_approvers(w):
    url = f"/api/presets/{w.preset.id}/default-approvers/"
    for client in (w.ana_c, w.mgr_c, w.app_c, w.reader_c):
        # 404 for those who cannot see the preset.
        assert client.get(url).status_code in (403, 404)
        assert set_defaults(w, one_of(w.app), client=client).status_code in (403, 404)
    steps = defaults(w, one_of(w.app), [(w.d2, one_of(w.mgr))])
    assert [s["key"] for s in steps] == ["build_gate", "important", "critical"]
    important = w.admin_c.get(url).json()["steps"][1]
    assert important["stages"][0]["approvers"] == [
        {"user": str(w.app.id), "team": None}
    ]
    assert important["domains"][0]["folder"]["id"] == str(w.d2.id)
    listed = w.admin_c.get(f"/api/presets/{w.preset.id}/").json()
    assert listed["has_gates"] is True and "default_approvers" not in listed


def test_default_approvers_are_checked_when_set(w):
    stages = one_of(w.app)
    assert set_defaults(w, stages, key="check").status_code == 400
    assert set_defaults(w, [{"mode": "any", "approvers": []}]).status_code == 400
    assert set_defaults(w, stages, [(w.d, [])]).status_code == 400
    assert set_defaults(w, stages, [(w.d, stages), (w.d, stages)]).status_code == 400
    root = Folder.get_root_folder()
    assert set_defaults(w, stages, [(root, stages)]).status_code == 400
    # An administrator may name themselves: they are not the requester.
    assert set_defaults(w, one_of(w.admin)).status_code == 200


def test_default_approvers_replace_the_choice(w, central):
    defaults(w, one_of(central.team))
    url = f"/api/journey-steps/{step(w).id}/request-approval/"
    preview = w.ana_c.get(url).json()
    assert preview["suggested_approver"] is None
    assert preview["default_approvers"][0]["approvers"] == [str(central.team)]
    refused = ask(w)
    assert refused.status_code == 400
    assert refused.json() == {"stages": "journeyGateApproversFixed"}
    assert ask_default(w).status_code == 200
    flow = step(w).validation_flow
    assert approvers_of(flow) == {central.team}
    decide(central.boss_c, flow, "accepted")
    assert step(w).status == Status.DONE


def test_the_closest_domain_wins(w):
    child = Folder.objects.create(
        name="Child", parent_folder=w.d, content_type=Folder.ContentType.DOMAIN
    )
    PresetJourney.objects.filter(pk=w.journey.pk).update(folder=child)
    url = f"/api/journey-steps/{step(w).id}/request-approval/"

    def named():
        return [
            name
            for stage in w.admin_c.get(url).json()["default_approvers"]
            for name in stage["approvers"]
        ]

    general, on_d, on_child = one_of(w.app), one_of(w.mgr), one_of(w.reader)
    defaults(w, general, [(w.d2, on_d)])
    assert named() == [str(w.app)]
    defaults(w, general, [(w.d, on_d)])
    assert named() == [str(w.mgr)]
    defaults(w, general, [(w.d, on_d), (child, on_child)])
    assert named() == [str(w.reader)]
    # Only an exception elsewhere: the requester chooses.
    defaults(w, [], [(w.d2, on_d)])
    assert named() == []


def test_the_requester_cannot_change_default_approvers(w):
    defaults(w, one_of(w.app))
    assert ask_default(w).status_code == 200
    flow = step(w).validation_flow
    url = f"/api/validation-flows/{flow.id}/"
    for change in ({"stages": one_of(w.mgr)}, {"approver": str(w.mgr.id)}):
        res = w.ana_c.patch(url, change, format="json")
        assert res.status_code == 403, res.content
        assert "journeyGateApproversFixed" in str(res.json())
    # Sent back untouched, they do not block another change.
    same = {"stages": one_of(w.app), "validation_deadline": "2099-01-01"}
    assert w.ana_c.patch(url, same, format="json").status_code == 200
    res = w.admin_c.patch(url, {"stages": one_of(w.mgr)}, format="json")
    assert res.status_code == 200, res.content
    assert approvers_of(flow) == {w.mgr}


def test_a_chosen_approver_can_still_be_changed(w):
    """Defaults set later only count for new requests."""
    flow = asked(w)
    defaults(w, one_of(w.app))
    res = w.ana_c.patch(
        f"/api/validation-flows/{flow.id}/", {"stages": one_of(w.mgr)}, format="json"
    )
    assert res.status_code == 200, res.content
    decide(w.mgr_c, flow, "rejected")
    assert ask_default(w).status_code == 200
    assert approvers_of(step(w).validation_flow) == {w.app}


def test_default_approvers_who_cannot_decide(w):
    unavailable = {"error": "journeyGateDefaultApproversUnavailable"}

    def error():
        res = ask_default(w)
        assert res.status_code == 400, res.content
        return {key: str(value) for key, value in res.json().items()}

    # The requester alone, or needed among others.
    defaults(w, one_of(w.ana))
    assert error() == unavailable
    defaults(w, one_of(w.ana, w.app, mode="all"))
    assert error() == unavailable
    # Someone who left, where everyone must approve.
    gone, _ = make_user("gone", "BI-UG-APP", w.d)
    defaults(w, one_of(gone, w.app, mode="all"))
    gone_id = gone.pk
    gone.delete()
    assert error() == unavailable
    assert step(w).status == Status.NOT_STARTED
    # The administrator no longer sees them, and can save again.
    shown = w.admin_c.get(f"/api/presets/{w.preset.id}/default-approvers/")
    assert str(gone_id) not in str(shown.json())

    # Where one approver is enough, the others do.
    left, _ = make_user("left", "BI-UG-APP", w.d)
    empty = Team.objects.create(name="Empty", folder=w.d, leader=left)
    defaults(w, one_of(w.ana, left, empty, w.app))
    User.objects.filter(pk=left.pk).update(is_active=False)
    assert ask_default(w).status_code == 200
    assert approvers_of(step(w).validation_flow) == {w.app}


def test_a_library_update_keeps_default_approvers(w):
    urn = "urn:test:risk:preset:p"
    Preset.objects.filter(pk=w.preset.pk).update(urn=urn)
    defaults(w, one_of(w.app))
    stored = SimpleNamespace(
        urn=urn,
        name="P2",
        description="",
        ref_id="p",
        version=2,
        provider="",
        translations={},
        dependencies=[],
        content={"preset": {"journey": {"steps": STEPS}}},
    )
    updated = upsert_preset_from_stored_library(stored)
    assert (updated.pk, updated.version) == (w.preset.pk, 2)
    assert updated.default_approvers["important"]["stages"]


def test_the_access_check_covers_hidden_default_approvers(w, central):
    member, _ = make_user("outsider", "BI-UG-APP", w.d2)
    outsider = Team.objects.create(name="Outsiders", folder=w.d2, leader=member)
    defaults(w, one_of(central.team, outsider))

    def without_access(**data):
        return w.ana_c.post(
            "/api/validation-flows/check-approvers/",
            {"assets": [str(w.asset.id)], **data},
            format="json",
        ).json()["without_access"]

    assert without_access(step=str(step(w).id)) == [str(outsider)]
    assert without_access(teams=[str(outsider.id)]) == []


def test_the_library_builder_keeps_needs_approval(w):
    """Phases and tiers, which it does not show, included."""
    gate = {"key": "go", "title": "Go", "phase": "Run", "tiers": ["critical"]}
    for kind in ("gate", "activity"):
        (saved,) = _validate_steps([gate | {"kind": kind}], set())
        assert saved.items() >= (gate | {"kind": kind}).items()


def test_default_approvers_in_several_stages(w):
    defaults(w, one_of(w.ana, w.app) + one_of(w.mgr))
    assert ask_default(w).status_code == 200
    flow = step(w).validation_flow
    assert [
        [row.user for row in stage.approvers.all()] for stage in flow.stages.all()
    ] == [[w.app], [w.mgr]]
    decide(w.app_c, flow, "accepted")
    assert step(w).status == Status.IN_PROGRESS
    decide(w.mgr_c, flow, "accepted")
    assert step(w).status == Status.DONE
    # A stage nobody can decide refuses the whole request.
    decide(w.mgr_c, flow, "revoked")
    defaults(w, one_of(w.app) + one_of(w.ana))
    assert ask_default(w).json() == {"error": "journeyGateDefaultApproversUnavailable"}


# ---------- deleting, replacing an approver ----------


def test_deleting_a_journey_drops_the_open_request(w):
    exception = SecurityException.objects.create(name="E", folder=w.d, status="draft")
    flow = asked(w, security_exceptions=[str(exception.id)])
    # Analysts could otherwise lower the tier, then start again without the gate.
    url = f"/api/journeys/{w.journey.id}/"
    refused = w.ana_c.delete(url)
    assert refused.status_code == 403
    assert refused.json() == {"error": "journeyGateDeleteNotAllowed"}
    w.ana_c.post(
        "/api/journeys/batch-action/",
        {"action": "delete", "ids": [str(w.journey.id)]},
        format="json",
    )
    flow.refresh_from_db()
    assert (step(w).validation_flow, flow.status) == (flow, "submitted")

    assert w.mgr_c.delete(url).status_code == 204
    flow.refresh_from_db()
    assert flow.status == "dropped"
    late = w.app_c.patch(
        f"/api/validation-flows/{flow.id}/", {"status": "accepted"}, format="json"
    )
    assert late.status_code == 403
    exception.refresh_from_db()
    assert exception.status == "draft"


def test_analysts_can_delete_a_journey_without_open_gate(w):
    _, _, journey = start(w, name="Small", initial="standard")
    assert w.ana_c.delete(f"/api/journeys/{journey.id}/").status_code == 204


def test_replacing_a_lost_approver_keeps_the_approval_date(w):
    flow = asked(w)
    decide(w.app_c, flow, "accepted")
    approved_at = step(w).completed_at
    w.app.delete()
    res = w.admin_c.patch(
        f"/api/validation-flows/{flow.id}/", {"approver": str(w.mgr.id)}, format="json"
    )
    assert res.status_code == 200, res.content
    assert (step(w).status, step(w).completed_at) == (Status.DONE, approved_at)


def test_a_default_approver_cannot_hand_the_request_over(w):
    defaults(w, one_of(w.app))
    assert ask_default(w).status_code == 200
    url = f"/api/validation-flows/{step(w).validation_flow.id}/"
    res = w.app_c.patch(url, {"approver": str(w.mgr.id)}, format="json")
    assert res.status_code == 403
    assert res.json() == {"stages": "journeyGateApproversFixed"}
    res = w.admin_c.patch(url, {"approver": str(w.mgr.id)}, format="json")
    assert res.status_code == 200, res.content


def test_the_asset_only_lists_sign_offs_of_visible_steps(w):
    asked(w)
    url = f"/api/assets/{w.asset.id}/sign-offs/"
    assert len(w.reader_c.get(url).json()) == 1
    _, viewer_c = limited("no_journey", w.d, "view_asset", "view_validationflow")
    res = viewer_c.get(url)
    assert (res.status_code, res.json()) == (200, [])


# ---------- decided on purpose ----------


def test_a_skipped_sign_off_covers_the_one_of_a_lower_tier(w):
    set_tier(w, "critical")
    skipped = patch(w.admin_c, step(w, "critical"), status="skipped", notes="Waived")
    assert skipped.status_code == 200
    set_tier(w, "important")
    assert statuses(w)["critical"] == Status.SKIPPED
    assert statuses(w)["important"] == Status.NOT_APPLICABLE


@pytest.mark.parametrize("status", [Status.DONE, Status.SKIPPED])
def test_an_upgrade_keeps_a_finished_step_that_becomes_a_gate(w, status):
    w.journey.steps.filter(key="check").update(status=status)
    w.preset.steps = [STEPS[0] | {"kind": "gate"}, *STEPS[1:]]
    w.preset.save()
    PresetExecutor(w.preset, w.admin).upgrade_journey(w.journey)
    check = step(w, "check")
    assert (check.kind, check.status) == ("gate", status)
