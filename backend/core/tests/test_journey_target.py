import pytest
import yaml

from core.models import (
    PresetJourneyStep,
    QuickForm,
    QuickFormApplication,
    QuickFormPublication,
    QuickFormResponse,
    StoredLibrary,
    User,
)
from core.preset_editor import validate_draft
from core.quick_form_apply import apply_on_accept, on_accept_health, project
from core.startup import startup
from iam.models import Folder, UserGroup
from library.preset_executor import PresetExecutor
from pmbok.models import Project
from rest_framework.exceptions import ValidationError

FORM_URN = "urn:test:risk:quick_form:isp"
PRESET_URN = "urn:test:risk:preset:isp"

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
    form.on_accept = [{"target": "project.journey", "config": {"preset": PRESET_URN}}]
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


def accepted(setup, outcomes):
    project = setup["project"]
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
    response.refresh_from_db()
    return response


@pytest.mark.django_db
def test_accepted_response_builds_the_journey_from_fired_outcomes(setup):
    store_preset()
    response = accepted(setup, ["sensitive", "exposed"])

    rows = apply_on_accept(response, setup["user"])

    assert rows[0]["applied"], rows
    journey = setup["project"].journeys.get()
    assert journey.folder_id == setup["domain"].id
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
