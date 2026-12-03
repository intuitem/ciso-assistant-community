import pytest
import yaml

from core.models import (
    Answer,
    PresetJourney,
    PresetJourneyStep,
    QuickForm,
    QuickFormApplication,
    QuickFormPublication,
    QuickFormResponse,
    StoredLibrary,
    User,
)
from core.preset_editor import validate_draft
from core.quick_form_apply import (
    apply_on_accept,
    on_accept_health,
    plan,
    project,
    subject_not_created,
)
from core.startup import startup
from iam.models import Folder, UserGroup
from library.preset_executor import PresetExecutor
from pmbok.models import Project
from rest_framework.exceptions import ValidationError

FORM_URN = "urn:test:risk:quick_form:isp"
PRESET_URN = "urn:test:risk:preset:isp"
NAME_QUESTION = f"{FORM_URN}:p:question:name"

FORM_YAML = f"""
urn: urn:test:risk:library:isp-form
locale: en
ref_id: isp-form
name: ISP form
description: test
copyright: test
version: 1
provider: test
packager: test
objects:
  quick_forms:
    - urn: {FORM_URN}
      ref_id: isp
      name: ISP
      subject_question_urn: {FORM_URN}:p:question:project
      outcomes_definition:
        - ref_id: sensitive
          kind: boolean
          expression: "true"
        - ref_id: exposed
          kind: boolean
          expression: "true"
      pages:
        - urn: {FORM_URN}:p
          ref_id: p
          name: P
          questions:
            {FORM_URN}:p:question:project:
              type: object_reference
              text: Project
              config:
                model: project
            {FORM_URN}:p:question:name:
              type: text
              text: Project name
"""


def preset_yaml(steps):
    return yaml.safe_dump(
        {
            "urn": PRESET_URN,
            "locale": "en",
            "ref_id": "isp",
            "name": "ISP",
            "description": "test",
            "copyright": "test",
            "version": 1,
            "provider": "test",
            "packager": "test",
            "objects": {"preset": {"journey": {"steps": steps}}},
        }
    ).encode()


STEPS = [
    {"key": "qualify", "title": "Qualify", "family": "framing"},
    {
        "key": "ebios",
        "title": "EBIOS RM",
        "family": "risk",
        "condition": ["sensitive"],
        "target_model": "ebios-rm",
        "target_ref": "ebios",
    },
    {"key": "pentest", "title": "Pentest", "condition": ["other", "exposed"]},
    {"key": "homologation", "title": "Homologation", "condition": ["unset"]},
    {"key": "golive", "title": "Go-live", "kind": "gate"},
]


@pytest.fixture
def setup():
    startup(sender=None, **{})
    stored, error = StoredLibrary.store_library_content(FORM_YAML.encode())
    assert error is None, error
    assert stored.load() is None
    domain = Folder.objects.create(
        name="isp",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    form = QuickForm.objects.get(urn=FORM_URN)
    form.outcomes_definition += [
        {"ref_id": ref, "kind": "boolean", "expression": "false"}
        for ref in ("other", "unset")
    ]
    form.on_accept = [
        {
            "target": "project.journey",
            "config": {"preset": PRESET_URN, "name_question": NAME_QUESTION},
        }
    ]
    form.save()
    user = User.objects.create_user(email="isp@test.local", is_published=True)
    group = UserGroup.objects.get(name="BI-UG-ADM")
    user.folder = group.folder
    user.save()
    group.user_set.add(user)
    return {
        "form": form,
        "project": Project.objects.create(name="Portal", folder=domain),
        "domain": domain,
        "user": user,
        "publication": QuickFormPublication.objects.create(
            name="Qualify", quick_form=form, folder=domain
        ),
    }


def store_preset(steps=STEPS):
    stored, error = StoredLibrary.store_library_content(preset_yaml(steps))
    assert error is None, error
    return stored


def accepted(setup, outcomes, project=None, name=None):
    project = setup["project"] if project is None else project or None
    response = QuickFormResponse.objects.create(
        name="r",
        quick_form=setup["form"],
        folder=setup["domain"],
        publication=setup["publication"],
        status=QuickFormResponse.Status.CLOSED,
        subject=project,
    )
    QuickFormResponse.objects.filter(pk=response.pk).update(
        computed_outcome={ref: True for ref in outcomes}
    )
    if name is not None:
        response.seed_answers()
        Answer.objects.filter(response=response, question__urn=NAME_QUESTION).update(
            value=name
        )
    response.refresh_from_db()
    return response


@pytest.mark.django_db
def test_self_service_creates_the_project_then_its_journey(setup):
    store_preset()
    response = accepted(setup, ["sensitive"], project=False, name=" New portal ")

    rows = apply_on_accept(response, setup["user"])

    assert rows[0]["applied"], rows
    assert rows[0]["new_subject"] == "New portal"
    created = Project.objects.get(name="New portal")
    assert created.folder_id == setup["domain"].id
    assert created.journeys.count() == 1
    response.refresh_from_db()
    assert response.subject == created


@pytest.mark.django_db
def test_self_service_refuses_without_name_or_with_a_taken_one(setup):
    store_preset()
    no_name = accepted(setup, ["sensitive"], project=False, name="")
    taken = accepted(setup, ["sensitive"], project=False, name="Portal")

    assert apply_on_accept(no_name, setup["user"])[0]["reason"] == "projectNameMissing"
    assert apply_on_accept(taken, setup["user"])[0]["reason"] == "projectNameTaken"
    assert Project.objects.count() == 1


@pytest.mark.django_db
def test_taken_name_shows_in_the_projection_and_blocks_accept(setup):
    store_preset()
    taken = accepted(setup, ["sensitive"], project=False, name="Portal")
    fresh = accepted(setup, ["sensitive"], project=False, name="Fresh")
    existing = accepted(setup, ["sensitive"])

    rows = project(setup["form"].on_accept, {}, {"sensitive": True}, response=taken)

    assert rows[0]["reason"] == "projectNameTaken"
    assert subject_not_created(plan(taken, setup["user"])) == "projectNameTaken"
    assert subject_not_created(plan(fresh, setup["user"])) is None
    assert subject_not_created(plan(existing, setup["user"])) is None


@pytest.mark.django_db
def test_self_service_needs_the_right_to_add_projects(setup):
    store_preset()
    viewer = User.objects.create_user(email="viewer@test.local", is_published=True)
    response = accepted(setup, ["sensitive"], project=False, name="Other")

    rows = apply_on_accept(response, viewer)

    assert rows[0]["reason"] == "subjectPermissionRequired"
    assert not Project.objects.filter(name="Other").exists()


@pytest.mark.django_db
def test_gate_steps_get_a_raci_activity_reused_on_rebuild(setup):
    store_preset()
    apply_on_accept(accepted(setup, []), setup["user"])
    apply_on_accept(accepted(setup, ["exposed"]), setup["user"])

    matrix = setup["project"].responsibility_matrices.get()
    assert matrix.roles.exists()
    activity = matrix.activities.get()
    assert activity.name == "Go-live"
    gates = PresetJourneyStep.objects.filter(kind=PresetJourneyStep.Kind.GATE)
    assert gates.count() == 2
    assert {g.target_params["raci_activity"] for g in gates} == {str(activity.id)}


@pytest.mark.django_db
def test_accepted_response_builds_the_journey_from_fired_outcomes(setup):
    store_preset()
    response = accepted(setup, ["sensitive", "exposed"])

    rows = apply_on_accept(response, setup["user"])

    assert rows[0]["applied"], rows
    journey = setup["project"].journeys.get()
    assert journey.folder_id == setup["domain"].id
    assert journey.name.endswith(" - Portal")
    assert journey.object_refs == {}
    steps = list(journey.steps.all())
    assert [s.key for s in steps] == ["qualify", "ebios", "pentest", "golive"]
    assert [s.order for s in steps] == [0, 1, 2, 3]
    assert steps[0].family == "framing"
    assert steps[1].target_ref == ""
    assert steps[3].kind == PresetJourneyStep.Kind.GATE
    assert QuickFormApplication.objects.filter(response=response).count() == 1


@pytest.mark.django_db
def test_form_preview_lists_the_steps_before_any_response_exists(setup):
    store_preset()
    row = project(setup["form"].on_accept, {}, {"sensitive": True})[0]

    assert row["ok"], row
    assert row["extra"]["steps"] == ["qualify", "ebios", "golive"]


@pytest.mark.django_db
def test_second_acceptance_adds_a_newer_journey(setup):
    store_preset()
    apply_on_accept(accepted(setup, ["exposed"]), setup["user"])
    apply_on_accept(accepted(setup, ["sensitive"]), setup["user"])

    journeys = list(setup["project"].journeys.all())
    assert len(journeys) == 2
    assert {s.key for s in journeys[0].steps.all()} == {"qualify", "ebios", "golive"}


@pytest.mark.django_db
def test_nothing_written_when_no_step_applies(setup):
    store_preset([{"key": "a", "title": "A", "condition": ["sensitive"]}])
    rows = apply_on_accept(accepted(setup, []), setup["user"])

    assert rows[0]["reason"] == "noStepApplies"
    assert not setup["project"].journeys.exists()


@pytest.mark.django_db
def test_missing_preset_or_renamed_rule_refuses_and_shows_in_health(setup):
    response = accepted(setup, ["sensitive"])
    assert apply_on_accept(response, setup["user"])[0]["reason"] == "presetNotFound"

    store_preset([{"key": "a", "title": "A", "condition": ["renamed"]}])
    assert (
        apply_on_accept(response, setup["user"])[0]["reason"]
        == "stepConditionUnknownOutcome"
    )
    assert on_accept_health(setup["form"])[0]["problems"] == [
        "stepConditionUnknownOutcome"
    ]
    assert not setup["project"].journeys.exists()


@pytest.mark.django_db
def test_plain_preset_apply_keeps_every_step_and_upgrade_adds_no_conditional_one(setup):
    stored = store_preset()
    journey = PresetExecutor(stored, setup["user"]).apply(
        folder_id=str(setup["domain"].id), create_objects=False
    )
    assert journey.steps.count() == len(STEPS)

    built = PresetExecutor(stored, setup["user"]).apply(
        folder_id=str(setup["domain"].id), create_objects=False, outcomes=set()
    )
    PresetExecutor(stored, setup["user"]).upgrade_journey(built)
    assert {s.key for s in built.steps.all()} == {"qualify", "golive"}


def test_editor_keeps_the_step_fields_and_refuses_bad_ones():
    step = {"key": "a", "title": "A", "condition": ["x"], "kind": "gate", "family": "f"}
    normalized = validate_draft({"steps": [step]}, strict=False)["steps"][0]
    assert (normalized["condition"], normalized["kind"], normalized["family"]) == (
        ["x"],
        "gate",
        "f",
    )
    for bad in ({"condition": "x"}, {"kind": "milestone"}):
        with pytest.raises(ValidationError):
            validate_draft({"steps": [{"key": "a", "title": "A", **bad}]}, strict=False)


def admin(email):
    user = User.objects.create_user(email=email, is_published=True)
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(user)
    return user


def client_for(user):
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(user)
    return client


def accountable(step, user):
    from core.models import Actor
    from pmbok.models import (
        ResponsibilityAssignment,
        ResponsibilityMatrixActivity,
        ResponsibilityRole,
    )

    activity = ResponsibilityMatrixActivity.objects.get(
        pk=step.target_params["raci_activity"]
    )
    ResponsibilityAssignment.objects.create(
        activity=activity,
        actor=Actor.objects.get_or_create(user=user)[0],
        role=activity.matrix.roles.get(code="A"),
        folder=activity.folder,
    )
    assert ResponsibilityRole.objects.filter(code="A").exists()


@pytest.mark.django_db
def test_gate_is_passed_through_a_validation_by_its_accountable(setup):
    from core.models import ValidationFlow

    store_preset()
    apply_on_accept(accepted(setup, []), setup["user"])
    gate = PresetJourneyStep.objects.get(kind=PresetJourneyStep.Kind.GATE)
    requester = client_for(setup["user"])
    url = f"/api/journey-steps/{gate.id}/request-validation/"

    assert requester.post(url).data["error"] == "gateApproverMissing"

    approver = admin("approver@test.local")
    accountable(gate, approver)
    response = requester.post(url)

    assert response.status_code == 200, response.data
    assert response.data["status"] == "in_progress"
    assert response.data["validation"]["approver"] == approver.email
    flow = ValidationFlow.objects.get()
    assert list(flow.projects.all()) == [setup["project"]]
    assert requester.post(url).data["error"] == "gateValidationPending"
    done = requester.patch(f"/api/journey-steps/{gate.id}/", {"status": "done"})
    assert done.status_code == 400

    decide = client_for(approver)
    flow_url = f"/api/validation-flows/{flow.id}/"
    assert decide.patch(flow_url, {"status": "accepted"}).status_code == 200
    gate.refresh_from_db()
    assert gate.status == PresetJourneyStep.Status.DONE
    assert gate.completed_by == approver
    assert requester.post(url).data["error"] == "gateAlreadyValidated"

    assert decide.patch(flow_url, {"status": "revoked"}).status_code == 200
    gate.refresh_from_db()
    assert gate.status == PresetJourneyStep.Status.IN_PROGRESS
    assert requester.post(url).status_code == 200


@pytest.mark.django_db
def test_only_project_gates_request_a_validation(setup):
    store_preset()
    apply_on_accept(accepted(setup, []), setup["user"])
    activity = PresetJourneyStep.objects.get(key="qualify")
    client = client_for(setup["user"])

    response = client.post(f"/api/journey-steps/{activity.id}/request-validation/")

    assert response.data["error"] == "notAGate"


@pytest.mark.django_db
def test_only_an_accountable_skips_a_project_gate(setup):
    store_preset()
    apply_on_accept(accepted(setup, []), setup["user"])
    gate = PresetJourneyStep.objects.get(kind=PresetJourneyStep.Kind.GATE)
    url = f"/api/journey-steps/{gate.id}/"
    skip = {"status": "skipped"}

    refused = client_for(setup["user"]).patch(url, skip)
    assert refused.status_code == 400
    assert "gateSkipNotAccountable" in str(refused.data)

    owner = admin("owner@test.local")
    accountable(gate, owner)
    assert client_for(owner).patch(url, skip).status_code == 200


@pytest.mark.django_db
def test_portfolio_shows_each_project_latest_journey_and_next_gate(setup):
    store_preset()
    apply_on_accept(accepted(setup, []), setup["user"])
    apply_on_accept(accepted(setup, []), setup["user"])
    latest = PresetJourney.objects.filter(project=setup["project"]).first()

    rows = client_for(setup["user"]).get("/api/journeys/portfolio/").data

    assert len(rows) == 1
    row = rows[0]
    assert row["project"]["name"] == "Portal"
    assert row["journey"]["id"] == str(latest.id)
    assert (row["done"], row["total"]) == (0, latest.steps.count())
    assert row["current_step"] == latest.steps.first().title
    gate = latest.steps.get(kind=PresetJourneyStep.Kind.GATE)
    assert row["next_gate"] == {"title": gate.title, "validation": None}


@pytest.mark.django_db
def test_starting_a_step_widens_its_audit_groups_and_reset_keeps_them(setup):
    from core.tests.test_weakest_link import make_audit

    store_preset()
    apply_on_accept(accepted(setup, []), setup["user"])
    audit, framework = make_audit(
        {
            "a": ("compliant", {"implementation_groups": ["basic"]}),
            "b": ("compliant", {"implementation_groups": ["reinforced"]}),
        },
        selected_implementation_groups=["basic"],
    )
    framework.implementation_groups_definition = [
        {"ref_id": "basic", "name": "Basic"},
        {"ref_id": "reinforced", "name": "Reinforced"},
    ]
    framework.save()
    step = PresetJourneyStep.objects.create(
        journey=PresetJourney.objects.get(),
        key="reinforced",
        order=99,
        title="Reinforced measures",
        target_model="compliance-assessments",
        target_ref=str(audit.id),
        target_params={"implementation_groups": "reinforced"},
    )
    client = client_for(setup["user"])
    url = f"/api/journey-steps/{step.id}/"

    assert client.patch(url, {"status": "in_progress"}).status_code == 200
    audit.refresh_from_db()
    assert audit.selected_implementation_groups == ["basic", "reinforced"]

    assert client.patch(url, {"status": "not_started"}).status_code == 200
    audit.refresh_from_db()
    assert audit.selected_implementation_groups == ["basic", "reinforced"]

    audit.selected_implementation_groups = ["basic"]
    audit.is_locked = True
    audit.save()
    refused = client.patch(url, {"status": "in_progress"})
    assert refused.status_code == 400
    assert refused.data["status"] == ["stepAuditScopeRefused"]
    step.refresh_from_db()
    assert step.status == PresetJourneyStep.Status.NOT_STARTED
