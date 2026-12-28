"""The "Request approval" step: a run waits for people, then takes the exit that
matches their decision."""

import importlib
import json
import uuid
from datetime import date, timedelta

import pytest
from django.apps import apps
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from huey.contrib.djhuey import HUEY
from rest_framework.test import APIClient

from automation.workflows import approvals, engine
from automation.workflows.graph import save_graph
from automation.workflows.import_export import export_workflow, import_workflow
from automation.workflows.models import (
    Workflow,
    WorkflowInstance,
    WorkflowToken,
    WorkflowVersion,
)
from automation.workflows.tasks import reap_timed_out_runs, resume_decided_approvals
from automation.workflows.tests.helpers import publisher_user
from automation.workflows.tests.test_run_authz import edge, grant, node
from automation.workflows.validation import validate_graph
from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Framework,
    Perimeter,
    SecurityException,
    Team,
    ValidationFlow,
)
from core.tasks import expire_validation_flows
from core.utils import RoleCodename
from global_settings.models import GlobalSettings
from iam.models import Folder, Role, RoleAssignment, User
from notifications.models import Notification

pytestmark = pytest.mark.django_db

EXITS = ("approved", "rejected", "changes", "expired")


@pytest.fixture
def domain(db):
    return Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="Approvals",
        content_type=Folder.ContentType.DOMAIN,
    )


@pytest.fixture
def people(domain):
    found = {}
    for name in ("ann", "bob", "cat"):
        found[name] = User.objects.create_user(f"{name}@approvals.test")
        RoleAssignment.objects.create(
            user=found[name],
            role=Role.objects.get(name=RoleCodename.DOMAIN_MANAGER.value),
            folder=Folder.get_root_folder(),
            is_recursive=True,
        ).perimeter_folders.add(domain)
    return found


@pytest.fixture
def control(domain):
    return AppliedControl.objects.create(name="MFA", folder=domain, status="to_do")


@pytest.fixture(autouse=True)
def run_tasks(monkeypatch):
    """Tasks run where they are queued, so a decision resumes the run."""
    monkeypatch.setattr(HUEY, "immediate", True)


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    return lambda: django_capture_on_commit_callbacks(execute=True)


def setting(**values):
    row, _ = GlobalSettings.objects.get_or_create(name="general")
    row.value = {**(row.value or {}), **values}
    row.save()


def user_stage(*users, mode="any"):
    return {"mode": mode, "approvers": [{"user": str(u.pk)} for u in users]}


def logger(name):
    return node("action", label=name, action_config={"type": "log", "message": name})


def update_status(control, value="active"):
    return node(
        "action",
        label="Write",
        action_config={
            "type": "update_object",
            "model": "applied_control",
            "id": str(control.pk),
            "fields": {"status": value},
        },
    )


def build(domain, config, after=None, publish=True, timeout=0, event_key=None):
    """trigger -> Ask -> one step per exit, named after it."""
    workflow = Workflow.objects.create(
        name=f"W {uuid.uuid4()}", folder=domain, timeout_seconds=timeout
    )
    version = WorkflowVersion.objects.create(workflow=workflow)
    trigger = node(
        "trigger",
        ref="start",
        trigger_config={"type": "internal_event", "event_key": event_key}
        if event_key
        else {"type": "manual"},
    )
    ask = node(
        "action", label="Ask", action_config={"type": "request_approval", **config}
    )
    exits = {name: logger(name) for name in EXITS} | (after or {})
    save_graph(
        version,
        {
            "nodes": [trigger, ask, *exits.values()],
            "edges": [edge(trigger, ask)]
            + [edge(ask, step, source_port=port) for port, step in exits.items()],
            "variables": [],
        },
    )
    if publish:
        assert validate_graph(version) == []
        version.publish(publisher_user())
        workflow.triggers.update(enabled=True)
    return version


def start(version, commit, **kwargs):
    with commit():
        instance = engine.start_instance(version, **kwargs)
    return instance, ValidationFlow.objects.filter(
        workflow_token__instance=instance
    ).first()


def decide(user, flow, status, commit, **extra):
    client = APIClient()
    client.force_authenticate(user)
    with commit():
        return client.patch(
            f"/api/validation-flows/{flow.id}/",
            {"status": status, **extra},
            format="json",
        )


def ran(instance):
    """Labels of the steps that ran after the approval."""
    return [
        log.node.label
        for log in instance.logs.filter(event_type="node_entered")
        if log.node.label not in ("", "Ask")
    ]


# ---------- the four exits ----------


@pytest.mark.parametrize(
    "status, port, decision",
    [
        ("accepted", "approved", "approved"),
        ("rejected", "rejected", "rejected"),
        ("change_requested", "changes", "changes_requested"),
    ],
)
def test_decision_picks_the_exit(
    people, domain, control, commit, status, port, decision
):
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "message": "Please check",
            "objects": [{"type": "applied_controls", "id": str(control.pk)}],
            "deadline_days": 3,
        },
    )
    instance, flow = start(version, commit)
    assert instance.status == "active"
    assert instance.tokens.get(status="waiting").current_node.label == "Ask"
    assert flow.origin == "workflow" and flow.requester is None
    assert flow.request_notes == "Please check"
    assert flow.validation_deadline == timezone.localdate() + timedelta(days=3)
    assert flow.linked_objects["applied_controls"] == [control]
    assert Notification.objects.filter(
        recipient=people["ann"], object_id=flow.id
    ).exists()

    res = decide(people["ann"], flow, status, commit, event_notes="Because")
    assert res.status_code == 200, res.json()
    instance.refresh_from_db()
    assert instance.status == "completed"
    assert ran(instance) == [port]
    output = instance.node_outputs["ask"]
    assert (output["decision"], output["decided_by"], output["comment"]) == (
        decision,
        "ann@approvals.test",
        "Because",
    )
    assert output["stages"][0]["decisions"][0]["decided_by"] == "ann@approvals.test"


def test_deadline_takes_the_expired_exit(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])], "deadline_days": 1})
    instance, flow = start(version, commit)
    ValidationFlow.objects.filter(pk=flow.pk).update(
        validation_deadline=date.today() - timedelta(days=1)
    )
    with commit():
        expire_validation_flows.call_local()
    instance.refresh_from_db()
    assert (instance.status, ran(instance)) == ("completed", ["expired"])


@pytest.mark.parametrize("status", ["accepted", "rejected", "change_requested"])
def test_nobody_answers_after_the_deadline(people, domain, commit, status):
    """The nightly expiry has not run yet: the request is still open."""
    version = build(domain, {"stages": [user_stage(people["ann"])], "deadline_days": 1})
    instance, flow = start(version, commit)
    ValidationFlow.objects.filter(pk=flow.pk).update(
        validation_deadline=date.today() - timedelta(days=1)
    )
    res = decide(people["ann"], flow, status, commit)
    assert (res.status_code, res.json()) == (403, {"error": "validationDeadlinePassed"})
    with commit():
        expire_validation_flows.call_local()
    instance.refresh_from_db()
    assert (instance.status, ran(instance)) == ("completed", ["expired"])


def test_run_waits_for_every_stage(people, domain, commit):
    version = build(
        domain,
        {"stages": [user_stage(people["ann"]), user_stage(people["bob"])]},
    )
    instance, flow = start(version, commit)
    decide(people["ann"], flow, "accepted", commit)
    instance.refresh_from_db()
    assert instance.status == "active" and ran(instance) == []
    decide(people["bob"], flow, "accepted", commit)
    instance.refresh_from_db()
    assert ran(instance) == ["approved"]


def test_unwired_exit_ends_the_run(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    version.edges.filter(source_port="rejected").delete()
    instance, flow = start(version, commit)
    decide(people["ann"], flow, "rejected", commit)
    instance.refresh_from_db()
    assert (instance.status, ran(instance)) == ("completed", [])


# ---------- a closed flow stays closed ----------


def test_changes_requested_in_a_run_cannot_be_resubmitted(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    setting(allow_self_validation=True)
    instance, flow = start(version, commit, initiated_by=people["bob"])
    decide(people["ann"], flow, "change_requested", commit)
    assert decide(people["bob"], flow, "submitted", commit).status_code == 403
    ValidationFlow.objects.filter(pk=flow.pk).update(
        validation_deadline=date.today() - timedelta(days=1)
    )
    expire_validation_flows.call_local()
    flow.refresh_from_db()
    assert flow.status == "change_requested"


def test_api_cannot_bind_a_flow_to_a_run(people, domain, commit):
    """Otherwise anyone could approve a run with a flow of their own."""
    setting(allow_self_validation=True)
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit)
    client = APIClient()
    client.force_authenticate(people["cat"])
    token = instance.tokens.get(status="waiting")
    res = client.post(
        "/api/validation-flows/",
        {
            "folder": str(domain.pk),
            "approver": str(people["cat"].pk),
            "workflow_token": str(token.pk),
            "origin": "workflow",
            "lock_on_accept": False,
        },
        format="json",
    )
    assert res.status_code == 201, res.json()
    mine = ValidationFlow.objects.get(pk=res.json()["id"])
    assert (mine.workflow_token, mine.origin, mine.lock_on_accept) == (
        None,
        "manual",
        True,
    )


@pytest.mark.parametrize(
    "change",
    [
        lambda cat, other: {"approver": str(cat.pk)},
        lambda cat, other: {"stages": [user_stage(cat)]},
        lambda cat, other: {"applied_controls": [str(other.pk)]},
        lambda cat, other: {"request_notes": "Something else"},
        lambda cat, other: {"validation_deadline": "2099-01-01"},
        lambda cat, other: {"folder": str(Folder.get_root_folder().pk)},
    ],
)
def test_nobody_changes_what_a_workflow_asked(people, domain, control, commit, change):
    other = AppliedControl.objects.create(name="Other", folder=domain)
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "objects": [{"type": "applied_controls", "id": str(control.pk)}],
        },
    )
    _instance, flow = start(version, commit)
    for user in (people["cat"], people["ann"]):
        client = APIClient()
        client.force_authenticate(user)
        response = client.patch(
            f"/api/validation-flows/{flow.id}/",
            change(people["cat"], other),
            format="json",
        )
        assert response.status_code in (400, 403)
    flow.refresh_from_db()
    assert flow.approver == people["ann"] and flow.folder == domain
    assert list(flow.get_items("applied_controls")) == [control]
    assert (flow.request_notes, flow.validation_deadline) == ("", None)
    assert decide(people["cat"], flow, "accepted", commit).status_code == 403
    assert decide(people["ann"], flow, "accepted", commit).status_code == 200


# ---------- no decision ----------


def test_withdrawn_request_fails_the_step_and_can_be_asked_again(
    people, domain, commit
):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit)
    decide(people["ann"], flow, "dropped", commit)
    instance.refresh_from_db()
    token = instance.tokens.get(status="error")
    assert instance.status == "failed" and ran(instance) == []
    with pytest.raises(engine.EngineError):
        engine.skip_token(token)

    with commit():
        engine.retry_token(token)
    again = token.validation_flows.get(status="submitted")
    # The first flow going away says nothing about the second.
    with commit():
        flow.delete()
    instance.refresh_from_db()
    assert instance.status == "active"
    decide(people["ann"], again, "accepted", commit)
    instance.refresh_from_db()
    assert ran(instance) == ["approved"]


def test_deleting_the_flow_fails_the_step(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit)
    with commit():
        flow.delete()
    instance.refresh_from_db()
    assert instance.status == "failed"


def test_stopping_the_run_withdraws_the_request(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit)
    with commit():
        engine.abort_token(instance.tokens.get(status="waiting"))
    flow.refresh_from_db()
    instance.refresh_from_db()
    assert (flow.status, instance.status) == ("dropped", "abandoned")
    assert instance.waiting_since is None
    assert not Notification.objects.filter(object_id=flow.id).exists()


def test_deleting_the_workflow_withdraws_the_request(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    _instance, flow = start(version, commit)
    with commit():
        version.workflow.delete()
    flow.refresh_from_db()
    assert (flow.status, flow.workflow_token) == ("dropped", None)


def test_deleting_the_domain_with_a_waiting_run(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    _instance, flow = start(version, commit)
    with commit():
        domain.delete()
    assert not ValidationFlow.objects.filter(pk=flow.pk).exists()


def test_lost_wake_up_is_caught(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit)
    resume_decided_approvals.call_local()
    instance.refresh_from_db()
    assert instance.status == "active"
    ValidationFlow.objects.filter(pk=flow.pk).update(status="rejected")
    resume_decided_approvals.call_local()
    instance.refresh_from_db()
    assert ran(instance) == ["rejected"]


# ---------- time limit ----------


def test_one_failing_run_does_not_hold_the_others(people, domain, commit, monkeypatch):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    runs = [start(version, commit)[0] for _ in range(2)]
    ValidationFlow.objects.update(status="rejected")
    resume, calls = engine.resume_approval, []

    def fail_once(token_id):
        calls.append(token_id)
        if len(calls) == 1:
            raise RuntimeError
        resume(token_id)

    monkeypatch.setattr(engine, "resume_approval", fail_once)
    resume_decided_approvals.call_local()
    for run in runs:
        run.refresh_from_db()
    assert sorted(run.status for run in runs) == ["active", "completed"]


def test_waiting_does_not_count_against_the_time_limit(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]}, timeout=60)
    instance, flow = start(version, commit)
    long_ago = timezone.now() - timedelta(days=2)
    WorkflowInstance.objects.filter(pk=instance.pk).update(
        created_at=long_ago, waiting_since=long_ago + timedelta(seconds=5)
    )
    reap_timed_out_runs.call_local()
    instance.refresh_from_db()
    assert instance.status == "active"
    decide(people["ann"], flow, "accepted", commit)
    instance.refresh_from_db()
    assert (instance.status, ran(instance)) == ("completed", ["approved"])
    assert instance.waited_seconds > 100_000 and instance.waiting_since is None


# ---------- rights ----------


def test_approver_with_read_access_is_enough(people, domain, control, commit):
    """The approver decides; the run makes the change with its own identity."""
    reader = User.objects.create_user("reader@approvals.test")
    grant(
        reader,
        domain,
        ["view_validationflow", "change_validationflow", "view_appliedcontrol"],
    )
    version = build(
        domain,
        {
            "stages": [user_stage(reader)],
            "objects": [{"type": "applied_controls", "id": str(control.pk)}],
        },
        after={"approved": update_status(control)},
    )
    instance, flow = start(version, commit)
    assert decide(reader, flow, "accepted", commit).status_code == 200
    instance.refresh_from_db()
    control.refresh_from_db()
    assert (instance.status, control.status) == ("completed", "active")


def test_approval_never_lends_rights_to_the_run(people, domain, control, commit):
    runner = User.objects.create_user("runner@approvals.test")
    grant(runner, Folder.get_root_folder(), ["view_user", "add_validationflow"])
    version = build(
        domain,
        {"stages": [user_stage(people["ann"])]},
        after={"approved": update_status(control)},
    )
    version.run_as = runner
    version.save(update_fields=["run_as"])
    instance, flow = start(version, commit)
    decide(people["ann"], flow, "accepted", commit)
    instance.refresh_from_db()
    control.refresh_from_db()
    assert (instance.status, control.status) == ("failed", "to_do")


def test_person_who_started_the_run_cannot_approve_it(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit, initiated_by=people["ann"])
    assert instance.status == "failed" and flow is None
    setting(allow_self_validation=True)
    instance, flow = start(version, commit, initiated_by=people["ann"])
    assert flow.requester == people["ann"]
    assert decide(people["ann"], flow, "accepted", commit).status_code == 200


def test_person_whose_change_started_the_run_cannot_approve_it(
    people, domain, control, commit
):
    team = Team.objects.create(name="Committee", folder=domain, leader=people["ann"])
    team.members.add(people["bob"])
    build(
        domain,
        {"stages": [{"mode": "any", "approvers": [{"team": str(team.pk)}]}]},
        event_key="appliedcontrol.updated",
    )
    client = APIClient()
    client.force_authenticate(people["ann"])
    with commit():
        res = client.patch(
            f"/api/applied-controls/{control.pk}/", {"status": "active"}, format="json"
        )
    assert res.status_code == 200, res.json()
    flow = ValidationFlow.objects.get()
    assert flow.requester == people["ann"]
    assert flow.workflow_token.instance.initiated_by is None

    res = decide(people["ann"], flow, "accepted", commit)
    assert (res.status_code, res.json()) == (
        403,
        {"error": "validationSelfApprovalNotAllowed"},
    )
    assert decide(people["bob"], flow, "accepted", commit).status_code == 200


@pytest.mark.parametrize("key", ["actor_email", "submitted_by"])
def test_event_author_is_never_the_only_approver(people, domain, commit, key):
    ann = people["ann"]
    payload = {key: ann.email if key == "actor_email" else str(ann.pk)}
    version = build(domain, {"stages": [user_stage(ann)]})
    event = {"trigger": "internal_event", "payload": payload}
    instance, flow = start(version, commit, **event)
    assert instance.status == "failed" and flow is None
    # A webhook's sender writes its payload: it names nobody.
    _instance, flow = start(version, commit, trigger="webhook", payload=payload)
    assert flow.requester is None
    setting(allow_self_validation=True)
    _instance, flow = start(version, commit, **event)
    assert flow.requester == ann
    assert decide(ann, flow, "accepted", commit).status_code == 200


# ---------- approvers from the run ----------


def test_approver_is_the_owner_with_a_fallback(people, domain, control, commit):
    team = Team.objects.create(name="Committee", folder=domain, leader=people["cat"])
    workflow = Workflow.objects.create(name="Owner", folder=domain)
    version = WorkflowVersion.objects.create(workflow=workflow)
    trigger = node("trigger", trigger_config={"type": "manual"})
    read = node(
        "action",
        label="Read",
        action_config={
            "type": "read_objects",
            "model": "applied_control",
            "mode": "first",
        },
    )
    ask = node(
        "action",
        label="Ask",
        action_config={
            "type": "request_approval",
            "stages": [
                {
                    "approvers": [
                        {
                            "from": "{{nodes.read.object.owner}}",
                            "fallback": {"team": str(team.pk)},
                        }
                    ]
                }
            ],
        },
    )
    save_graph(
        version,
        {
            "nodes": [trigger, read, ask],
            "edges": [edge(trigger, read), edge(read, ask)],
            "variables": [],
        },
    )
    version.publish(publisher_user())
    instance, flow = start(version, commit)
    assert instance.status == "active", instance.node_outputs
    assert flow.current_approvers == ["Committee"]

    control.owner.add(people["bob"].actor)
    _instance, flow = start(version, commit)
    assert flow.approver == people["bob"]


def test_same_person_is_not_asked_at_two_stages(people, domain, commit):
    from_run = {
        "approvers": [
            {"from": "{{who}}", "fallback": {"user": str(people["bob"].pk)}},
        ]
    }
    version = build(
        domain, {"stages": [from_run, user_stage(people["ann"], people["cat"])]}
    )
    instance = engine.create_instance(
        version, initial_variables={"who": "ann@approvals.test"}
    )
    with commit():
        engine.run_instance(instance)
    flow = ValidationFlow.objects.get(workflow_token__instance=instance)
    assert [
        [str(row.user) for row in stage.approvers.all()] for stage in flow.stages.all()
    ] == [["ann@approvals.test"], ["cat@approvals.test"]]


# ---------- several approval steps ----------


def test_separate_steps_can_ask_the_same_person_and_go_back(people, domain, commit):
    """Scope -> Work -> Review, all decided by Ann; changes asked at the review
    lead back to the scope."""
    version = WorkflowVersion.objects.create(
        workflow=Workflow.objects.create(name="Two decisions", folder=domain)
    )
    trigger = node("trigger", trigger_config={"type": "manual"})
    config = {"type": "request_approval", "stages": [user_stage(people["ann"])]}
    scope = node("action", label="Scope", action_config=config)
    work = logger("Work")
    review = node("action", label="Review", action_config=config)
    done = logger("Done")
    save_graph(
        version,
        {
            "nodes": [trigger, scope, work, review, done],
            "edges": [
                edge(trigger, scope),
                edge(scope, work, source_port="approved"),
                edge(work, review),
                edge(review, done, source_port="approved"),
                edge(review, scope, source_port="changes"),
            ],
            "variables": [],
        },
    )
    assert validate_graph(version) == []
    version.publish(publisher_user())
    instance, _flow = start(version, commit)
    for answer in ("accepted", "change_requested", "accepted", "accepted"):
        flow = ValidationFlow.objects.get(
            workflow_token__instance=instance, status="submitted"
        )
        assert decide(people["ann"], flow, answer, commit).status_code == 200
    instance.refresh_from_db()
    assert instance.status == "completed"
    assert ran(instance) == ["Scope", "Work", "Review"] * 2 + ["Done"]


def test_stop_run_withdraws_what_parallel_paths_asked(people, domain, commit):
    version = WorkflowVersion.objects.create(
        workflow=Workflow.objects.create(name="Parallel", folder=domain)
    )
    trigger = node("trigger", trigger_config={"type": "manual"})
    ann, bob = (
        node(
            "action",
            label=name,
            action_config={
                "type": "request_approval",
                "stages": [user_stage(people[name])],
            },
        )
        for name in ("ann", "bob")
    )
    stop = node("end")
    save_graph(
        version,
        {
            "nodes": [trigger, ann, bob, stop],
            "edges": [
                edge(trigger, ann),
                edge(trigger, bob),
                edge(ann, stop, source_port="rejected"),
            ],
            "variables": [],
        },
    )
    assert validate_graph(version) == []
    version.publish(publisher_user())
    instance, _flow = start(version, commit)
    asked = {
        flow.current_approvers[0]: flow
        for flow in ValidationFlow.objects.filter(workflow_token__instance=instance)
    }
    decide(people["ann"], asked["ann@approvals.test"], "rejected", commit)
    instance.refresh_from_db()
    asked["bob@approvals.test"].refresh_from_db()
    assert instance.status == "completed"
    assert asked["bob@approvals.test"].status == "dropped"


# ---------- loops ----------


def loop_version(domain, people, control, body_edges=EXITS):
    version = WorkflowVersion.objects.create(
        workflow=Workflow.objects.create(name="Loop", folder=domain)
    )
    trigger = node("trigger", trigger_config={"type": "manual"})
    items = node(
        "action",
        label="Items",
        action_config={"type": "set_variables", "variables": {"items": ["a", "b"]}},
    )
    loop = node(
        "loop",
        label="Each",
        loop_config={"collection": "{{nodes.items.items}}", "on_item_error": "stop"},
    )
    ask = node(
        "action",
        label="Ask",
        action_config={
            "type": "request_approval",
            "message": "{{item}}",
            "stages": [user_stage(people["reader"])],
        },
    )
    write = update_status(control)
    save_graph(
        version,
        {
            "nodes": [trigger, items, loop, ask, write],
            "edges": [
                edge(trigger, items),
                edge(items, loop),
                edge(loop, ask, source_port="each"),
                edge(loop, write, source_port="done"),
                *[edge(ask, loop, source_port=port) for port in body_edges],
            ],
            "variables": [],
        },
    )
    return version


def test_loop_asks_for_each_item(people, domain, control, commit):
    people["reader"] = User.objects.create_user("reader@approvals.test")
    grant(people["reader"], domain, ["view_validationflow", "change_validationflow"])
    version = loop_version(domain, people, control)
    assert validate_graph(version) == []
    version.publish(publisher_user())
    instance, flow = start(version, commit)
    for item in ("a", "b"):
        flow = ValidationFlow.objects.get(
            workflow_token__instance=instance, status="submitted"
        )
        assert flow.request_notes == item
        decide(people["reader"], flow, "accepted", commit)
    instance.refresh_from_db()
    control.refresh_from_db()
    assert (instance.status, control.status) == ("completed", "active")


def test_loop_refuses_an_exit_that_does_not_come_back(people, domain, control):
    people["reader"] = people["ann"]
    version = loop_version(domain, people, control, body_edges=["approved"])
    assert "approval_exit_unwired" in {e["code"] for e in validate_graph(version)}


# ---------- locking ----------


@pytest.mark.parametrize("opted_in", [False, True])
def test_accepted_objects_are_locked_only_on_request(people, domain, commit, opted_in):
    audit = ComplianceAssessment.objects.create(
        name="Audit",
        framework=Framework.objects.create(name="F", folder=Folder.get_root_folder()),
        perimeter=Perimeter.objects.create(name="P", folder=domain),
        folder=domain,
    )
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "objects": [{"type": "compliance_assessments", "id": str(audit.pk)}],
            "lock_on_accept": opted_in,
        },
    )
    _instance, flow = start(version, commit)
    assert decide(people["ann"], flow, "accepted", commit).status_code == 200
    audit.refresh_from_db()
    assert audit.is_locked is opted_in


@pytest.mark.parametrize("opted_in", [False, True])
def test_run_locks_only_what_it_may_change(people, domain, commit, opted_in):
    audit = ComplianceAssessment.objects.create(
        name="Audit",
        framework=Framework.objects.create(name="F", folder=Folder.get_root_folder()),
        perimeter=Perimeter.objects.create(name="P", folder=domain),
        folder=domain,
    )
    runner = User.objects.create_user("runner@approvals.test")
    grant(
        runner,
        Folder.get_root_folder(),
        [
            "view_user",
            "add_validationflow",
            "view_complianceassessment",
            "view_compliance_assessment_full",
        ],
    )
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "objects": [{"type": "compliance_assessments", "id": str(audit.pk)}],
            "lock_on_accept": opted_in,
        },
    )
    version.run_as = runner
    version.save(update_fields=["run_as"])
    instance, flow = start(version, commit)
    assert (instance.status, flow is None) == (
        ("failed", True) if opted_in else ("active", False)
    )
    refused = instance.logs.filter(message__contains="may not update")
    assert refused.exists() is opted_in


@pytest.mark.parametrize("may_change", [False, True])
def test_approval_changes_only_exceptions_the_run_may_change(
    people, domain, commit, may_change
):
    exception = SecurityException.objects.create(
        name="Legacy VPN", folder=domain, status="in_review"
    )
    runner = User.objects.create_user("runner@approvals.test")
    grant(
        runner,
        Folder.get_root_folder(),
        ["view_user", "add_validationflow", "view_securityexception"]
        + (["change_securityexception"] if may_change else []),
    )
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "objects": [{"type": "security_exceptions", "id": str(exception.pk)}],
        },
    )
    version.run_as = runner
    version.save(update_fields=["run_as"])
    # The person who started it may change the exception; the run may not.
    _instance, flow = start(version, commit, initiated_by=people["cat"])
    assert decide(people["ann"], flow, "accepted", commit).status_code == 200
    exception.refresh_from_db()
    assert exception.status == ("approved" if may_change else "in_review")


# ---------- authoring ----------


@pytest.mark.parametrize(
    "config, code",
    [
        ({}, "action_approval_no_stage"),
        ({"stages": [{"approvers": []}]}, "action_approval_no_approver"),
        (
            {"stages": [{"approvers": [{"user": str(uuid.uuid4())}]}]},
            "action_approval_unknown_approver",
        ),
        (
            {"stages": [{"approvers": [{"from": "{{x}}"}]}]},
            "action_approval_no_fallback",
        ),
        ({"deadline_days": 0}, "action_approval_bad_deadline"),
        ({"objects": [{"type": "users", "id": "x"}]}, "action_approval_bad_object"),
        ({"objects": [{"type": [], "id": "x"}]}, "action_approval_bad_object"),
        ({"objects": [{"type": {}, "id": "x"}]}, "action_approval_bad_object"),
    ],
)
def test_publish_refuses_a_bad_step(people, domain, config, code):
    version = build(
        domain, {"stages": [user_stage(people["ann"])], **config}, publish=False
    )
    if config == {}:
        ask = version.nodes.get(label="Ask")
        ask.action_config = {"type": "request_approval"}
        ask.save()
    assert code in {e["code"] for e in validate_graph(version)}


def test_publish_refuses_the_same_person_twice(people, domain):
    stages = [user_stage(people["ann"]), user_stage(people["ann"])]
    version = build(domain, {"stages": stages}, publish=False)
    assert [e["code"] for e in validate_graph(version)] == [
        "action_approval_duplicate_approver"
    ]
    setting(allow_same_validation_approver=True)
    assert validate_graph(version) == []


def test_publish_refuses_approvers_who_cannot_decide(people, domain):
    nobody = User.objects.create_user("nobody@approvals.test")
    sub = Folder.objects.create(
        parent_folder=domain, name="Sub", content_type=Folder.ContentType.DOMAIN
    )
    local = User.objects.create_user("local@approvals.test")
    grant(local, sub, ["view_validationflow", "change_validationflow"])
    empty = Team.objects.create(name="Empty", folder=domain)

    def codes(*approvers):
        version = build(domain, {"stages": [{"approvers": approvers}]}, publish=False)
        return [e["code"] for e in validate_graph(version)]

    refused = ["action_approval_approver_without_rights"]
    assert codes({"user": str(nobody.pk)}) == refused
    assert codes({"team": str(empty.pk)}) == refused
    assert (
        codes({"from": "{{payload.who}}", "fallback": {"user": str(nobody.pk)}})
        == refused
    )
    # Enough to decide in a subdomain: the request follows the triggering object.
    assert codes({"user": str(local.pk)}) == []


def test_export_and_import_keep_the_exits(people, domain):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    document = json.loads(json.dumps(export_workflow(version.workflow)))
    copy = import_workflow(document, domain)[0]
    ports = copy.versions.get().edges.values_list("source_port", flat=True)
    assert set(ports) == {"", *EXITS}


def test_detail_page_says_who_asks_and_what_follows(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    _instance, flow = start(version, commit)
    client = APIClient()
    client.force_authenticate(people["ann"])
    data = client.get(f"/api/validation-flows/{flow.id}/").json()
    assert data["origin"] == "workflow" and "workflow_token" not in data
    assert data["workflow_request"]["name"] == version.workflow.name
    assert data["workflow_request"]["outcomes"] == {p: [p] for p in EXITS}
    row = client.get("/api/validation-flows/").json()["results"][0]
    assert row["workflow_request"] is None


def test_runs_list_links_a_waiting_run_to_its_request(people, domain, commit):
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    instance, flow = start(version, commit)
    client = APIClient()
    client.force_authenticate(people["bob"])

    def active():
        runs = client.get("/api/workflows/workflow-instances/").json()["results"]
        return next(r for r in runs if r["id"] == str(instance.pk))["active_nodes"]

    [waiting] = active()
    assert waiting["approval"] == {"id": str(flow.pk), "ref_id": flow.ref_id}
    with commit():
        response = client.post(
            f"/api/workflows/workflow-tokens/{waiting['token']}/abort/"
        )
    assert response.status_code == 200
    assert active() == []
    flow.refresh_from_db()
    assert flow.status == "dropped"


def test_list_costs_the_same_for_one_or_many_requests(people, domain, control, commit):
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "objects": [{"type": "applied_controls", "id": str(control.pk)}],
        },
    )
    client = APIClient()
    client.force_authenticate(people["ann"])

    def cost():
        with CaptureQueriesContext(connection) as queries:
            rows = client.get("/api/validation-flows/").json()["results"]
        assert all(r["can_decide"] for r in rows)
        assert all(r["approval_blocked_reason"] is None for r in rows)
        return len(queries)

    start(version, commit)
    cost()
    one = cost()
    for _ in range(4):
        start(version, commit)
    assert cost() == one


# ---------- failed asks, distinct people, names ----------


def test_missing_object_leaves_no_request_behind(people, domain, control, commit):
    version = build(
        domain,
        {
            "stages": [user_stage(people["ann"])],
            "objects": [{"type": "applied_controls", "id": "{{target}}"}],
        },
    )
    instance = engine.create_instance(
        version, initial_variables={"target": "Not there yet"}
    )
    with commit():
        engine.run_instance(instance)
    instance.refresh_from_db()
    assert instance.status == "failed"
    assert not ValidationFlow.objects.exists()

    AppliedControl.objects.filter(pk=control.pk).update(name="Not there yet")
    with commit():
        engine.retry_token(instance.tokens.get(status="error"))
    flow = ValidationFlow.objects.get()
    assert flow.linked_objects["applied_controls"][0].pk == control.pk
    decide(people["ann"], flow, "accepted", commit)
    instance.refresh_from_db()
    assert ran(instance) == ["approved"]


def test_everyone_must_approve_needs_enough_people(people, domain, commit):
    team = Team.objects.create(name="Solo", folder=domain, leader=people["ann"])
    stage = {
        "mode": "all",
        "approvers": [{"user": str(people["ann"].pk)}, {"team": str(team.pk)}],
    }
    version = build(domain, {"stages": [stage]}, publish=False)
    assert [e["code"] for e in validate_graph(version)] == [
        "action_approval_not_enough_people"
    ]
    team.members.add(people["bob"])
    assert validate_graph(version) == []
    version.publish(publisher_user())
    # The team shrank since the workflow was published.
    team.members.clear()
    instance, flow = start(version, commit)
    instance.refresh_from_db()
    assert (instance.status, flow) == ("failed", None)


def test_publish_sees_one_person_named_in_two_ways(people, domain):
    stages = [
        user_stage(people["ann"]),
        {"approvers": [{"user": str(people["ann"].pk).upper()}]},
    ]
    version = build(domain, {"stages": stages}, publish=False)
    ask = version.nodes.get(label="Ask")
    ask.action_config["stages"][0]["approvers"][0]["user"] = "ann@approvals.test"
    ask.save()
    assert "action_approval_duplicate_approver" in {
        e["code"] for e in validate_graph(version)
    }


def test_saving_turns_names_into_ids(people, domain):
    """The pickers only know ids: a name would vanish on the first edit."""
    elsewhere = Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="Elsewhere",
        content_type=Folder.ContentType.DOMAIN,
    )
    team = Team.objects.create(name="Board", folder=domain, leader=people["bob"])
    Team.objects.create(name="Board", folder=elsewhere)
    Team.objects.create(name="Far", folder=elsewhere)
    approvers = [
        {"user": "Ann@approvals.test"},
        {"team": "Board"},
        {"team": "Far"},
        {"user": "nobody@approvals.test"},
        {"from": "{{who}}", "fallback": {"user": "cat@approvals.test"}},
    ]
    version = build(domain, {"stages": [{"approvers": approvers}]}, publish=False)
    [stage] = version.nodes.get(label="Ask").action_config["stages"]
    assert stage["approvers"] == [
        {"user": str(people["ann"].pk)},
        {"team": str(team.pk)},
        # Out of this workflow's reach, or unknown: kept, and refused on publishing.
        {"team": "Far"},
        {"user": "nobody@approvals.test"},
        {"from": "{{who}}", "fallback": {"user": str(people["cat"].pk)}},
    ]


@pytest.mark.parametrize("stages", [None, "x", [None], [{"approvers": "x"}], [{}]])
def test_unfinished_drafts_can_be_saved(domain, stages):
    build(domain, {"stages": stages}, publish=False)


def test_rollback_is_refused_while_a_run_waits(people, domain, commit):
    check = importlib.import_module(
        "core.migrations.0218_validation_stages_and_items"
    ).check_single_stage
    version = build(domain, {"stages": [user_stage(people["ann"])]})
    _instance, flow = start(version, commit)
    with pytest.raises(RuntimeError, match="waiting for an approval"):
        check(apps, None)
    decide(people["ann"], flow, "accepted", commit)
    check(apps, None)


def test_a_large_team_is_checked_until_someone_can_decide(
    people, domain, commit, monkeypatch
):
    from automation.workflows import authz

    team = Team.objects.create(name="Crowd", folder=domain, leader=people["ann"])
    team.members.add(people["bob"], people["cat"])
    version = build(domain, {"stages": [{"approvers": [{"team": str(team.pk)}]}]})
    checked = set()
    real = authz.can

    def can(user, codename, folder):
        if codename == "change_validationflow":
            checked.add(user)
        return real(user, codename, folder)

    monkeypatch.setattr(authz, "can", can)
    _, flow = start(version, commit)
    assert flow is not None
    assert len(checked & set(people.values())) == 1


def test_stages_need_enough_different_people(people, domain, commit):
    """Ann alone could answer both stages, and nobody approves twice."""
    team = Team.objects.create(name="Solo", folder=domain, leader=people["ann"])
    stages = [user_stage(people["ann"]), {"approvers": [{"team": str(team.pk)}]}]
    version = build(domain, {"stages": stages}, publish=False)
    assert [e["code"] for e in validate_graph(version)] == [
        "action_approval_not_enough_people"
    ]
    team.members.add(people["bob"])
    assert validate_graph(version) == []
    version.publish(publisher_user())
    # The team shrank since the workflow was published.
    team.members.clear()
    instance, flow = start(version, commit)
    instance.refresh_from_db()
    assert (instance.status, flow) == ("failed", None)

    setting(allow_same_validation_approver=True)
    assert validate_graph(version) == []
    assert start(version, commit)[1] is not None


@pytest.mark.parametrize("why", ["earlier_stage", "earlier_team", "hidden_object"])
def test_fallback_when_the_person_named_cannot_approve(people, domain, commit, why):
    named, stages, objects = people["ann"], [user_stage(people["ann"])], []
    if why == "earlier_team":
        team = Team.objects.create(name="Solo", folder=domain, leader=named)
        stages = [{"approvers": [{"team": str(team.pk)}]}]
    if why == "hidden_object":
        # May decide in the domain, but does not see what is below it.
        named = User.objects.create_user("limited@approvals.test")
        RoleAssignment.objects.create(
            user=named,
            role=Role.objects.get(name=RoleCodename.DOMAIN_MANAGER.value),
            folder=Folder.get_root_folder(),
            is_recursive=False,
        ).perimeter_folders.add(domain)
        below = Folder.objects.create(
            parent_folder=domain,
            name="Below",
            content_type=Folder.ContentType.DOMAIN,
        )
        hidden = AppliedControl.objects.create(name="Hidden", folder=below)
        stages = []
        objects = [{"type": "applied_controls", "id": str(hidden.pk)}]
    source = {"from": "{{who}}", "fallback": {"user": str(people["bob"].pk)}}
    version = build(
        domain,
        {"stages": [*stages, {"approvers": [source]}], "objects": objects},
        publish=False,
    )
    version.publish(publisher_user())
    instance = engine.create_instance(version, initial_variables={"who": named.email})
    with commit():
        engine.run_instance(instance)
    flow = ValidationFlow.objects.get()
    assert [row.user for row in flow.stages.last().approvers.all()] == [people["bob"]]


def test_publish_finds_approvers_as_the_run_does(people, domain):
    """A name shared by several, or known only elsewhere, fails every run."""
    other = Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="Other",
        content_type=Folder.ContentType.DOMAIN,
    )
    team = Team.objects.create(name="Board", folder=other, leader=people["ann"])

    def codes(value):
        stages = [{"approvers": [{"team": value}]}]
        version = build(domain, {"stages": stages}, publish=False)
        return [e["code"] for e in validate_graph(version)]

    unknown = ["action_approval_unknown_approver"]
    assert codes("Board") == codes(str(team.pk)) == unknown
    Team.objects.create(name="Board", folder=domain, leader=people["ann"])
    assert codes("board") == []
    sub = Folder.objects.create(
        parent_folder=domain, name="Sub", content_type=Folder.ContentType.DOMAIN
    )
    Team.objects.create(name="Board", folder=sub, leader=people["bob"])
    assert codes("Board") == unknown


@pytest.fixture
def blind(domain):
    """May decide in the domain, but sees nothing below it. With the objects to ask."""
    user = User.objects.create_user("blind@approvals.test")
    RoleAssignment.objects.create(
        user=user,
        role=Role.objects.get(name=RoleCodename.DOMAIN_MANAGER.value),
        folder=Folder.get_root_folder(),
        is_recursive=False,
    ).perimeter_folders.add(domain)
    below = Folder.objects.create(
        parent_folder=domain, name="Below", content_type=Folder.ContentType.DOMAIN
    )
    hidden = AppliedControl.objects.create(name="Hidden", folder=below)
    return user, [{"type": "applied_controls", "id": str(hidden.pk)}]


@pytest.mark.parametrize(
    "with_bob, asked",
    [
        # Bob is the only one who can sign stage 1.
        (True, "cat"),
        # Nobody can: keeping Bob away from stage 2 would not help.
        (False, "bob"),
    ],
)
def test_earlier_signers_must_see_the_objects(
    people, domain, commit, blind, with_bob, asked
):
    user, objects = blind
    team = Team.objects.create(name="First", folder=domain, leader=user)
    if with_bob:
        team.members.add(people["bob"])
    source = {"from": "{{who}}", "fallback": {"user": str(people["cat"].pk)}}
    stages = [{"approvers": [{"team": str(team.pk)}]}, {"approvers": [source]}]
    version = build(domain, {"stages": stages, "objects": objects})
    instance = engine.create_instance(
        version, initial_variables={"who": people["bob"].email}
    )
    with commit():
        engine.run_instance(instance)
    flow = ValidationFlow.objects.get()
    assert [r.user for r in flow.stages.last().approvers.all()] == [people[asked]]


@pytest.mark.parametrize("reuse", [False, True])
def test_team_named_by_the_run_is_checked_until_one_can_sign(
    people, domain, commit, monkeypatch, reuse
):
    setting(allow_same_validation_approver=reuse)
    team = Team.objects.create(name="Everyone", folder=domain, leader=people["ann"])
    team.members.add(people["bob"], people["cat"])
    checked = []
    sees = approvals._Approvers._sees_objects
    monkeypatch.setattr(
        approvals._Approvers,
        "_sees_objects",
        lambda self, user: checked.append(user) or sees(self, user),
    )
    source = {"from": "{{who}}", "fallback": {"user": str(people["cat"].pk)}}
    version = build(domain, {"stages": [{"approvers": [source]}]})
    instance = engine.create_instance(version, initial_variables={"who": "Everyone"})
    with commit():
        engine.run_instance(instance)
    assert ValidationFlow.objects.get().stages.get().approvers.get().team == team
    assert len(checked) == 1


def test_publish_checks_the_fallback_against_earlier_stages(people, domain):
    ann, bob, cat = people["ann"], people["bob"], people["cat"]
    solo = Team.objects.create(name="Solo", folder=domain, leader=ann)

    def codes(first, fallback, *others, mode="any"):
        source = {"from": "{{who}}", "fallback": {"user": str(fallback.pk)}}
        second = user_stage(*others, mode=mode)
        second["approvers"].append(source)
        version = build(domain, {"stages": [first, second]}, publish=False)
        return [e["code"] for e in validate_graph(version)]

    by_team = {"approvers": [{"team": str(solo.pk)}]}
    assert codes(user_stage(ann), ann) == ["action_approval_duplicate_approver"]
    assert codes(user_stage(ann, bob), ann) == ["action_approval_duplicate_approver"]
    assert codes(by_team, ann) == ["action_approval_not_enough_people"]
    assert codes(user_stage(ann), bob) == []
    # Somebody else is left to answer.
    assert codes(user_stage(ann), ann, cat) == []
    assert codes(user_stage(ann), ann, cat, mode="all") == []
    setting(allow_same_validation_approver=True)
    assert codes(user_stage(ann), ann) == codes(by_team, ann) == []


def test_publish_replays_the_run_that_asks_every_fallback(people, domain, commit):
    """What publishes must run when the values are empty, and the reverse."""
    ann, bob = people["ann"], people["bob"]
    solo = Team.objects.create(name="Solo", folder=domain, leader=ann)
    duo = Team.objects.create(name="Duo", folder=domain, leader=ann)
    duo.members.add(bob)

    def fixed(who):
        return {"team" if isinstance(who, Team) else "user": str(who.pk)}

    def source(who):
        return {"from": "{{who}}", "fallback": fixed(who)}

    def stage(*approvers, mode="any"):
        return {"mode": mode, "approvers": list(approvers)}

    cases = [
        # (stages, may run without reuse, may run with reuse)
        ([stage(source(ann)), stage(fixed(ann))], False, True),
        ([stage(source(ann)), stage(source(ann))], False, True),
        ([stage(source(ann)), stage(fixed(ann), fixed(bob))], True, True),
        ([stage(source(solo)), stage(fixed(ann))], False, True),
        ([stage(source(duo)), stage(fixed(ann))], True, True),
        ([stage(fixed(ann), source(solo), mode="all")], False, False),
        ([stage(fixed(ann), source(duo), mode="all")], True, True),
        ([stage(source(ann), source(solo), mode="all")], False, False),
    ]
    for reuse in (False, True):
        setting(allow_same_validation_approver=reuse)
        for number, (stages, *runs) in enumerate(cases):
            version = build(domain, {"stages": stages}, publish=False)
            assert (validate_graph(version) == []) is runs[reuse], (number, reuse)
            version.publish(publisher_user())
            _instance, flow = start(version, commit)
            assert (flow is not None) is runs[reuse], (number, reuse)


@pytest.mark.parametrize("reuse", [False, True])
@pytest.mark.parametrize("run_first", [False, True])
def test_fallback_when_the_team_named_has_nobody_else(
    people, domain, commit, reuse, run_first
):
    """Every approver must approve: the team's only member is already asked."""
    ann, cat = people["ann"], people["cat"]
    setting(allow_same_validation_approver=reuse)
    Team.objects.create(name="Solo", folder=domain, leader=ann)
    approvers = [
        {"user": str(ann.pk)},
        {"from": "{{payload.who}}", "fallback": {"user": str(cat.pk)}},
    ]
    if run_first:
        approvers.reverse()
    version = build(domain, {"stages": [{"mode": "all", "approvers": approvers}]})
    _instance, flow = start(version, commit, payload={"who": "Solo"})
    rows = flow.stages.get().approvers.all()
    assert {row.user for row in rows} == {ann, cat}
    # The same person named twice still signs once.
    _instance, flow = start(version, commit, payload={"who": ann.email})
    assert flow.stages.get().approvers.get().user == ann
