"""Stages of a validation flow: who decides, in which order, and what a decision does."""

import importlib
from datetime import date, timedelta

import pytest
from django.apps import apps
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    Asset,
    FlowEvent,
    StageApprover,
    Team,
    ValidationFlow,
    ValidationStage,
    enough_people,
)
from core.tasks import expire_validation_flows
from core.utils import RoleCodename
from global_settings.models import GlobalSettings
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from notifications.models import Notification

pytestmark = pytest.mark.django_db
URL = "/api/validation-flows/"


@pytest.fixture
def domain(db):
    return Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="Stages",
        content_type=Folder.ContentType.DOMAIN,
    )


@pytest.fixture
def people(domain):
    found = {}
    for name in ("requester", "ann", "bob", "cat"):
        user = User.objects.create_user(f"{name}@stages.test")
        RoleAssignment.objects.create(
            user=user,
            role=Role.objects.get(name=RoleCodename.DOMAIN_MANAGER.value),
            folder=Folder.get_root_folder(),
            is_recursive=True,
        ).perimeter_folders.add(
            # Users live in the root folder: only there can one be picked.
            Folder.get_root_folder() if name == "requester" else domain
        )
        found[name] = user
    return found


def api(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def create(people, domain, *stages, **extra):
    """Stages are `(mode, *approvers)`."""
    flow = ValidationFlow.objects.create(
        folder=domain, requester=people["requester"], **extra
    )
    flow.set_stages(
        [
            {
                "mode": mode,
                "approvers": [
                    {"team" if isinstance(a, Team) else "user": a} for a in approvers
                ],
            }
            for mode, *approvers in stages
        ]
    )
    return flow


def act(user, flow, status, **extra):
    return api(user).patch(
        f"{URL}{flow.id}/", {"status": status, **extra}, format="json"
    )


def setting(**values):
    row, _ = GlobalSettings.objects.get_or_create(name="general")
    row.value = {**(row.value or {}), **values}
    row.save()


def stage_statuses(flow):
    return list(flow.stages.values_list("status", flat=True))


def test_stages_are_decided_in_order(people, domain):
    flow = create(people, domain, ("any", people["ann"]), ("any", people["bob"]))
    assert act(people["bob"], flow, "accepted").status_code == 403

    assert act(people["ann"], flow, "accepted").json()["status"] == "submitted"
    flow.refresh_from_db()
    assert flow.approver == people["bob"]
    assert stage_statuses(flow) == ["accepted", "active"]

    assert act(people["bob"], flow, "accepted").json()["status"] == "accepted"
    assert list(
        flow.events.order_by("created_at").values_list("event_type", "stage__order")
    ) == [("approved", 1), ("accepted", 2)]


def test_all_needs_everyone_and_one_rejection_is_enough(people, domain):
    flow = create(people, domain, ("all", people["ann"], people["bob"]))
    act(people["ann"], flow, "accepted")
    flow.refresh_from_db()
    assert flow.status == "submitted"
    assert act(people["ann"], flow, "accepted").status_code == 403
    act(people["bob"], flow, "rejected")
    flow.refresh_from_db()
    assert flow.status == "rejected"
    assert stage_statuses(flow) == ["rejected"]


def test_any_member_answers_for_a_team(people, domain):
    team = Team.objects.create(name="Reviewers", folder=domain, leader=people["ann"])
    team.members.add(people["bob"])
    flow = create(people, domain, ("any", team))
    detail = api(people["bob"]).get(f"{URL}{flow.id}/").json()
    assert detail["can_decide"] and detail["approval_blocked_reason"] is None
    assert not api(people["cat"]).get(f"{URL}{flow.id}/").json()["can_decide"]

    assert act(people["bob"], flow, "accepted").json()["status"] == "accepted"
    row = StageApprover.objects.get(stage__validation_flow=flow)
    assert (row.team, row.decided_by) == (team, people["bob"])


def test_requester_cannot_approve_through_a_team(people, domain):
    team = Team.objects.create(name="Mixed", folder=domain, leader=people["requester"])
    flow = create(people, domain, ("any", team))
    res = act(people["requester"], flow, "accepted")
    assert res.status_code == 403
    assert "validationSelfApprovalNotAllowed" in str(res.json())
    setting(allow_self_validation=True)
    assert act(people["requester"], flow, "accepted").status_code == 200


def test_same_person_on_two_stages_follows_the_setting(people, domain):
    team = Team.objects.create(name="Second", folder=domain, leader=people["ann"])
    flow = create(people, domain, ("any", people["ann"]), ("any", team))
    act(people["ann"], flow, "accepted")
    res = act(people["ann"], flow, "accepted")
    assert res.status_code == 403
    assert "validationAlreadyApprovedEarlierStage" in str(res.json())

    ann = {"approvers": [{"user": str(people["ann"].id)}]}
    body = {"folder": str(domain.id), "stages": [ann, ann]}
    client = api(people["requester"])
    assert client.post(URL, body, format="json").status_code == 400
    setting(allow_same_validation_approver=True)
    assert client.post(URL, body, format="json").status_code == 201
    assert act(people["ann"], flow, "accepted").json()["status"] == "accepted"


def test_resubmitting_restarts_at_the_first_stage(people, domain):
    flow = create(people, domain, ("any", people["ann"]), ("any", people["bob"]))
    act(people["ann"], flow, "accepted")
    act(people["bob"], flow, "change_requested")
    flow.refresh_from_db()
    assert stage_statuses(flow) == ["accepted", "change_requested"]
    assert act(people["requester"], flow, "submitted").status_code == 200
    flow.refresh_from_db()
    assert stage_statuses(flow) == ["active", "pending"]
    assert flow.approver == people["ann"]
    assert not StageApprover.objects.exclude(decision="pending").exists()
    assert flow.events.filter(event_type="approved").exists()


def test_approving_needs_access_to_the_linked_objects(people, domain):
    hidden = Asset.objects.create(
        name="Hidden",
        folder=Folder.objects.create(
            parent_folder=Folder.get_root_folder(),
            name="Elsewhere",
            content_type=Folder.ContentType.DOMAIN,
        ),
    )
    flow = create(people, domain, ("any", people["ann"]))
    flow.set_items("assets", [hidden])
    detail = api(people["ann"]).get(f"{URL}{flow.id}/").json()
    assert detail["approval_blocked_reason"] == "validationApproverCannotViewObjects"
    assert act(people["ann"], flow, "accepted").status_code == 403

    # The picker warns, but only about objects the person asking can view.
    body = {"users": [str(people["ann"].id)], "assets": [str(hidden.id)]}
    for name, expected in (("requester", ["ann@stages.test"]), ("ann", [])):
        res = api(people[name]).post(f"{URL}check-approvers/", body, format="json")
        assert res.json() == {"without_access": expected}
    assert act(people["ann"], flow, "rejected").status_code == 200


def test_stages_lock_once_someone_decided(people, domain):
    flow = create(people, domain, ("any", people["ann"]), ("any", people["bob"]))
    stages = [{"approvers": [{"user": str(people["cat"].id)}]}]
    url = f"{URL}{flow.id}/"
    # An approver never picks the deciders.
    own = [{"approvers": [{"user": str(people["ann"].id)}]}]
    assert act(people["ann"], flow, "accepted", stages=own).status_code == 403
    act(people["ann"], flow, "accepted")
    client = api(people["requester"])
    assert client.patch(url, {"stages": stages}, format="json").status_code == 400
    res = client.patch(url, {"approver": str(people["cat"].id)}, format="json")
    assert res.status_code == 400
    assert flow.stages.count() == 2


def test_only_requester_and_admins_change_the_stages(people, domain):
    flow = create(people, domain, ("any", people["ann"]), ("any", people["bob"]))
    url = f"{URL}{flow.id}/"

    def swap(user, name):
        body = {"stages": [{"approvers": [{"user": str(people[name].id)}]}]}
        return api(user).patch(url, body, format="json")

    # Neither the current approver nor a bystander removes the second signature.
    for name in ("ann", "cat"):
        assert swap(people[name], "cat").status_code == 403
    assert flow.stages.count() == 2
    # The requester does not name themselves either.
    assert swap(people["requester"], "requester").status_code == 400
    assert swap(people["requester"], "cat").status_code == 200
    admin = User.objects.create_user("admin@stages.test")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    assert swap(admin, "bob").status_code == 200
    assert act(people["bob"], flow, "accepted").status_code == 200
    assert swap(admin, "cat").status_code == 403


def test_content_locks_once_someone_decided(people, domain):
    control = AppliedControl.objects.create(name="Asked", folder=domain)
    other = AppliedControl.objects.create(name="Other", folder=domain)
    flow = create(people, domain, ("any", people["ann"]), ("any", people["bob"]))
    flow.set_items("applied_controls", [control])
    swap = {"applied_controls": [str(other.pk)], "request_notes": "New"}

    def edit(**data):
        return api(people["requester"]).patch(f"{URL}{flow.id}/", data, format="json")

    # Swapping the object while approving it counts too.
    assert act(people["ann"], flow, "accepted", **swap).status_code == 403
    assert act(people["ann"], flow, "accepted").status_code == 200
    assert edit(**swap).status_code == 400
    assert act(people["bob"], flow, "change_requested").status_code == 200
    assert edit(**swap).status_code == 200
    assert act(people["requester"], flow, "submitted").status_code == 200
    for name in ("ann", "bob"):
        assert act(people[name], flow, "accepted").status_code == 200
    assert edit(applied_controls=[str(control.pk)]).status_code == 403
    assert list(flow.get_items("applied_controls")) == [other]


def test_linked_requirement_assessments_can_be_edited(people, domain):
    flow = create(people, domain, ("any", people["ann"]))
    res = api(people["requester"]).patch(
        f"{URL}{flow.id}/", {"requirement_assessments": []}, format="json"
    )
    assert res.status_code == 200


def test_check_approvers_refuses_a_body_that_is_not_an_object(people):
    res = api(people["requester"]).post(f"{URL}check-approvers/", [], format="json")
    assert res.status_code == 400


def test_queues_and_approver_filter_follow_the_stages(people, domain):
    team = Team.objects.create(name="Queue", folder=domain, leader=people["bob"])
    flow = create(people, domain, ("any", people["ann"]), ("any", team))

    def received(name):
        counts = api(people[name]).get(f"{URL}inbox_counts/").json()
        listed = api(people[name]).get(f"{URL}?scope=received").json()["count"]
        assert counts["received"] == listed
        return listed

    assert (received("ann"), received("bob")) == (1, 0)
    act(people["ann"], flow, "accepted")
    assert (received("ann"), received("bob")) == (0, 1)
    row = api(people["bob"]).get(f"{URL}?scope=received").json()["results"][0]
    assert row["current_approvers"] == ["Queue"]
    listed = api(people["ann"]).get(f"{URL}?approver={people['bob'].id}").json()
    assert listed["count"] == 1


def test_only_deadlines_set_after_the_upgrade_expire(people, domain):
    yesterday = date.today() - timedelta(days=1)
    due, old, today = (
        create(people, domain, ("any", people["ann"]), validation_deadline=deadline)
        for deadline in (yesterday, yesterday, date.today())
    )
    ValidationFlow.objects.filter(pk=old.pk).update(expires_at_deadline=False)
    Notification.objects.create(
        recipient=people["ann"], type="validation_flow_created", target=due
    )
    expire_validation_flows.call_local()
    for flow, status in ((due, "expired"), (old, "submitted"), (today, "submitted")):
        flow.refresh_from_db()
        assert flow.status == status
    assert stage_statuses(due) == ["skipped"]
    assert due.events.get().event_actor is None
    assert not Notification.objects.filter(recipient=people["ann"]).exists()

    new_deadline = {"validation_deadline": str(date.today() - timedelta(days=2))}
    api(people["requester"]).patch(f"{URL}{old.id}/", new_deadline, format="json")
    old.refresh_from_db()
    assert old.expires_at_deadline


def test_overdue_request_is_not_answered(people, domain):
    yesterday = date.today() - timedelta(days=1)
    due, old, today = (
        create(people, domain, ("any", people["ann"]), validation_deadline=deadline)
        for deadline in (yesterday, yesterday, date.today())
    )
    ValidationFlow.objects.filter(pk=old.pk).update(expires_at_deadline=False)
    shown = api(people["ann"]).get(f"{URL}{due.id}/").json()
    assert shown["approval_blocked_reason"] == "validationDeadlinePassed"
    for status in ("accepted", "rejected", "change_requested"):
        res = act(people["ann"], due, status)
        assert (res.status_code, res.json()) == (
            403,
            {"error": "validationDeadlinePassed"},
        )
    # Overdue since before the upgrade, or due today: still open.
    for flow in (old, today):
        assert act(people["ann"], flow, "accepted").status_code == 200
    assert act(people["requester"], due, "dropped").status_code == 200


def test_migration_gives_existing_flows_one_stage(people, domain):
    flows = {}
    for status in ValidationFlow.Status.values:
        flow = ValidationFlow.objects.create(
            folder=domain, requester=people["requester"], approver=people["ann"]
        )
        FlowEvent.objects.create(
            validation_flow=flow,
            event_type=status,
            event_actor=people["ann"],
            folder=domain,
        )
        ValidationFlow.objects.filter(pk=flow.pk).update(
            status=status, validation_deadline=date(2020, 1, 1)
        )
        flows[status] = flow
    ValidationStage.objects.all().delete()
    importlib.import_module(
        "core.migrations.0218_validation_stages_and_items"
    ).create_stages(apps, None)
    for status, flow in flows.items():
        flow.refresh_from_db()
        row = StageApprover.objects.get(stage__validation_flow=flow)
        assert row.user == people["ann"]
        assert flow.events.get().stage == row.stage
        assert flow.expires_at_deadline == (
            status not in ("submitted", "change_requested")
        )
    accepted = StageApprover.objects.get(stage__validation_flow=flows["accepted"])
    assert (accepted.decision, accepted.decided_by) == ("approved", people["ann"])
    assert act(people["ann"], flows["submitted"], "accepted").status_code == 200
    assert act(people["ann"], flows["accepted"], "revoked").status_code == 200


# ---------- one person, one approval ----------


def test_everyone_must_approve_means_different_people(people, domain):
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    team.members.add(people["bob"])
    flow = create(people, domain, ("all", people["ann"], team))
    ann = api(people["ann"])
    queue = f"{URL}?scope=received"
    assert ann.get(queue).json()["count"] == 1

    assert act(people["ann"], flow, "accepted").json()["status"] == "submitted"
    # Ann also belongs to the team, whose answer is still awaited: not hers.
    assert not ann.get(f"{URL}{flow.id}/").json()["can_decide"]
    assert ann.get(queue).json()["count"] == 0
    res = act(people["ann"], flow, "accepted")
    assert res.status_code == 403 and "validationAlreadyDecided" in str(res.json())
    flow.refresh_from_db()
    assert flow.awaiting_emails() == ["bob@stages.test"]

    assert act(people["bob"], flow, "accepted").json()["status"] == "accepted"
    rows = StageApprover.objects.filter(stage__validation_flow=flow)
    assert {str(r): r.decided_by for r in rows} == {
        "ann@stages.test": people["ann"],
        "Team": people["bob"],
    }


def test_approving_for_the_team_that_leaves_the_others_someone(people, domain):
    """Ann is in both teams, Bob only in the first: Ann answers for the second."""
    wide = Team.objects.create(name="Wide", folder=domain, leader=people["ann"])
    wide.members.add(people["bob"])
    narrow = Team.objects.create(name="Narrow", folder=domain, leader=people["ann"])
    flow = create(people, domain, ("all", wide, narrow))
    assert act(people["ann"], flow, "accepted").json()["status"] == "submitted"
    assert act(people["bob"], flow, "accepted").json()["status"] == "accepted"


@pytest.mark.parametrize("why", ["requester", "no_role", "inactive", "hidden_object"])
def test_the_seat_left_goes_to_someone_who_can_approve(people, domain, why):
    """Bob is in both teams. He must answer for the one nobody else can."""
    other = people["requester"]
    if why != "requester":
        other = User.objects.create_user("other@stages.test")
        if why == "inactive":
            RoleAssignment.objects.create(
                user=other,
                role=Role.objects.get(name=RoleCodename.DOMAIN_MANAGER.value),
                folder=Folder.get_root_folder(),
                is_recursive=True,
            ).perimeter_folders.add(domain)
            User.objects.filter(pk=other.pk).update(is_active=False)
    cat_team = Team.objects.create(name="Cat's", folder=domain, leader=people["cat"])
    stuck = Team.objects.create(name="Stuck", folder=domain, leader=other)
    for team in (cat_team, stuck):
        team.members.add(people["bob"])
    flow = create(people, domain, ("all", cat_team, stuck))
    if why == "hidden_object":
        # May decide in the flow's domain, but not see what is approved.
        elsewhere = Folder.objects.create(
            parent_folder=Folder.get_root_folder(),
            name="Elsewhere",
            content_type=Folder.ContentType.DOMAIN,
        )
        role = Role.objects.get(name=RoleCodename.DOMAIN_MANAGER.value)
        for user, folders in (
            (other, [domain]),
            (people["bob"], [elsewhere]),
            (people["cat"], [elsewhere]),
        ):
            RoleAssignment.objects.create(
                user=user,
                role=role,
                folder=Folder.get_root_folder(),
                is_recursive=True,
            ).perimeter_folders.add(*folders)
        asset = Asset.objects.create(name="Hidden", folder=elsewhere)
        flow.set_items("assets", [asset])

    assert act(people["bob"], flow, "accepted").json()["status"] == "submitted"
    assert act(people["cat"], flow, "accepted").json()["status"] == "accepted"


def test_one_rejection_still_closes_a_stage_with_a_shared_member(people, domain):
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    team.members.add(people["bob"])
    flow = create(people, domain, ("all", people["ann"], team))
    assert act(people["ann"], flow, "rejected").json()["status"] == "rejected"


def test_stage_without_enough_different_people_is_refused(people, domain):
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    client = api(people["requester"])

    def ask(mode):
        stage = {
            "mode": mode,
            "approvers": [{"user": str(people["ann"].id)}, {"team": str(team.id)}],
        }
        body = {"folder": str(domain.id), "stages": [stage]}
        return client.post(URL, body, format="json")

    res = ask("all")
    assert res.status_code == 400
    assert "validationNotEnoughApprovers" in str(res.json())
    assert ask("any").status_code == 201
    # The requester cannot approve, so does not count.
    team.members.add(people["requester"])
    assert ask("all").status_code == 400
    setting(allow_self_validation=True)
    assert ask("all").status_code == 201
    setting(allow_self_validation=False)
    team.members.add(people["bob"])
    assert ask("all").status_code == 201


def test_stages_that_only_one_person_can_approve_are_refused(people, domain):
    """Ann alone could answer both stages, and nobody approves twice."""
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    body = {
        "folder": str(domain.id),
        "stages": [
            {"approvers": [{"user": str(people["ann"].id)}]},
            {"approvers": [{"team": str(team.id)}]},
        ],
    }
    client = api(people["requester"])

    res = client.post(URL, body, format="json")
    assert res.status_code == 400
    assert "validationNotEnoughPeopleForStages" in str(res.json())
    # The requester cannot approve, so does not count.
    team.members.add(people["requester"])
    assert client.post(URL, body, format="json").status_code == 400
    team.members.add(people["bob"])
    assert client.post(URL, body, format="json").status_code == 201
    team.members.clear()
    setting(allow_same_validation_approver=True)
    assert client.post(URL, body, format="json").status_code == 201


def test_approver_a_later_stage_needs_leaves_this_one_to_others(people, domain):
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    team.members.add(people["bob"])
    flow = create(people, domain, ("any", team), ("any", people["ann"]))
    res = act(people["ann"], flow, "accepted")
    assert res.status_code == 403
    assert "validationNeededAtLaterStage" in str(res.json())
    detail = api(people["ann"]).get(f"{URL}{flow.id}/").json()
    assert detail["can_decide"]
    assert detail["approval_blocked_reason"] == "validationNeededAtLaterStage"

    assert act(people["bob"], flow, "accepted").json()["status"] == "submitted"
    assert act(people["ann"], flow, "accepted").json()["status"] == "accepted"


def test_needed_later_only_bars_an_approval_that_would_block(people, domain):
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    team.members.add(people["bob"])
    stages = (("any", team), ("any", people["ann"]))
    assert (
        act(people["ann"], create(people, domain, *stages), "rejected").status_code
        == 200
    )
    setting(allow_same_validation_approver=True)
    assert (
        act(people["ann"], create(people, domain, *stages), "accepted").status_code
        == 200
    )
    setting(allow_same_validation_approver=False)
    # Bob can answer either stage: nobody is indispensable.
    assert (
        act(
            people["ann"],
            create(people, domain, ("any", team), ("any", team)),
            "accepted",
        ).status_code
        == 200
    )
    # Bob left: blocking Ann would not help the second stage.
    flow = create(people, domain, *stages)
    team.members.clear()
    assert act(people["ann"], flow, "accepted").status_code == 200


def test_seat_taken_leaves_enough_people_for_the_next_stage(people, domain):
    """Cat is in both teams of stage 1. Ann must keep stage 2, so Cat answers for the
    team that only Ann could answer for otherwise."""
    with_bob = Team.objects.create(name="Bob's", folder=domain, leader=people["bob"])
    with_ann = Team.objects.create(name="Ann's", folder=domain, leader=people["ann"])
    for team in (with_bob, with_ann):
        team.members.add(people["cat"])
    flow = create(people, domain, ("all", with_bob, with_ann), ("any", people["ann"]))
    assert act(people["cat"], flow, "accepted").json()["status"] == "submitted"
    assert act(people["bob"], flow, "accepted").json()["status"] == "submitted"
    assert act(people["ann"], flow, "accepted").json()["status"] == "accepted"


def test_deactivated_accounts_do_not_count_as_approvers(people, domain):
    team = Team.objects.create(name="Left", folder=domain, leader=people["ann"])
    User.objects.filter(pk=people["ann"].pk).update(is_active=False)
    client = api(people["requester"])

    def ask(**approver):
        body = {"folder": str(domain.id), **approver}
        return client.post(URL, body, format="json")

    ann, by_team = {"user": str(people["ann"].id)}, {"team": str(team.id)}
    res = ask(stages=[{"approvers": [by_team]}])
    assert res.status_code == 400 and "validationEmptyTeam" in str(res.json())
    for alone in (
        {"stages": [{"approvers": [ann]}]},
        {"approver": str(people["ann"].id)},
    ):
        res = ask(**alone)
        assert res.status_code == 400
        assert "validationNobodyCanApprove" in str(res.json())
    team.members.add(people["bob"])
    assert ask(stages=[{"approvers": [by_team]}]).status_code == 201
    stage = {"mode": "all", "approvers": [ann, by_team]}
    assert ask(stages=[stage]).status_code == 400


@pytest.mark.parametrize("mode", ["any", "all"])
@pytest.mark.parametrize("decided", [True, False])
def test_untouched_stages_survive_an_approver_who_left(people, domain, mode, decided):
    team = Team.objects.create(name="Team", folder=domain, leader=people["ann"])
    flow = create(people, domain, (mode, team), ("any", people["bob"]))
    if decided:
        assert act(people["ann"], flow, "accepted").status_code == 200
    User.objects.filter(pk__in=[people["ann"].pk, people["bob"].pk]).update(
        is_active=False
    )

    def edit(**body):
        client = api(people["requester"])
        return client.patch(f"{URL}{flow.id}/", body, format="json")

    first = {"mode": mode, "approvers": [{"team": str(team.id)}]}
    second = {"mode": "any", "approvers": [{"user": str(people["bob"].id)}]}
    deadline = date.today() + timedelta(days=9)
    res = edit(stages=[first, second], validation_deadline=str(deadline))
    assert res.status_code == 200, res.json()
    flow.refresh_from_db()
    assert flow.validation_deadline == deadline
    # Any change to the stages is checked again.
    assert edit(stages=[second, first]).status_code == 400


def test_stages_edited_without_a_mode(people, domain):
    """PATCH does not fill the default mode in."""
    flow = create(people, domain, ("any", people["ann"]))
    body = {"stages": [{"approvers": [{"user": str(people["bob"].id)}]}]}
    res = api(people["requester"]).patch(f"{URL}{flow.id}/", body, format="json")
    assert res.status_code == 200
    assert flow.stages.get().mode == "any"


@pytest.mark.parametrize(
    "groups, expected",
    [
        ([], True),
        ([{1}, set()], False),
        ([{1}, {1}], False),
        ([{1, 2}, {1}], True),
        ([{1, 2}, {2, 3}, {1}], True),
        ([{1, 2}, {1, 2}, {1, 2}], False),
    ],
)
def test_enough_people(groups, expected):
    assert enough_people(groups) is expected


# ---------- who a closed flow names, and late answers ----------


@pytest.mark.parametrize("status", ["rejected", "change_requested"])
def test_closed_early_names_the_stage_that_closed_it(people, domain, status):
    flow = create(people, domain, ("any", people["ann"]), ("any", people["bob"]))
    act(people["ann"], flow, status)
    flow.refresh_from_db()
    assert flow.current_approvers == ["ann@stages.test"]
    assert flow.decider_emails() == ["ann@stages.test"]


def test_answer_meant_for_an_earlier_stage_is_refused(people, domain):
    setting(allow_same_validation_approver=True)
    flow = create(people, domain, ("any", people["ann"]), ("any", people["ann"]))
    seen = str(flow.current_stage.pk)
    assert act(people["ann"], flow, "accepted", stage=seen).status_code == 200
    # Sent again from a page opened before the first answer.
    res = act(people["ann"], flow, "accepted", stage=seen)
    assert res.status_code == 400 and "validationStageMoved" in str(res.json())
    assert stage_statuses(flow) == ["accepted", "active"]

    second = str(flow.current_stage.pk)
    res = act(people["ann"], flow, "accepted", stage=second)
    assert res.json()["status"] == "accepted"


def test_answer_to_the_version_before_a_revision_is_refused(people, domain):
    team = Team.objects.create(name="Board", folder=domain, leader=people["ann"])
    team.members.add(people["cat"])
    flow = create(people, domain, ("any", people["bob"]), ("all", team))
    # An approver whose account was deleted still counts as a missing signature.
    StageApprover.objects.create(stage=flow.stages.last())
    act(people["bob"], flow, "accepted")
    seen = str(flow.current_stage.pk)
    act(people["cat"], flow, "change_requested", stage=seen)
    requester = api(people["requester"])
    url = f"{URL}{flow.id}/"
    requester.patch(url, {"request_notes": "Revised"}, format="json")
    assert act(people["requester"], flow, "submitted").status_code == 200
    act(people["bob"], flow, "accepted")

    # Ann's page still shows the first version of the same stage.
    res = act(people["ann"], flow, "accepted", stage=seen)
    assert res.status_code == 400 and "validationStageMoved" in str(res.json())
    assert flow.stages.last().approvers.count() == 2
    assert list(
        flow.events.order_by("created_at").values_list("event_type", "stage__order")
    ) == [
        ("approved", 1),
        ("change_requested", 2),
        ("submitted", 2),
        ("approved", 1),
    ]


def test_same_approver_setting_is_a_boolean(people):
    admin = User.objects.create_user("settings@stages.test")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    GlobalSettings.objects.get_or_create(name="general")
    url = "/api/settings/general/"
    for value, code in (("false", 400), (True, 200)):
        body = {"value": {"allow_same_validation_approver": value}}
        assert api(admin).put(url, body, format="json").status_code == code
