"""The PowerPoint deck of an EBIOS RM study."""

import io
from datetime import date

import pytest
from pptx import Presentation

from core.models import (
    AppliedControl,
    Asset,
    Perimeter,
    RiskAssessment,
    RiskScenario,
    Terminology,
)
from core.pptx_decks import _DECK_LABELS, _kill_chain, _radars
from core.pptx_render import check_pptx_file
from ebios_rm.models import (
    AttackPath,
    EbiosRMStudy,
    ElementaryAction,
    FearedEvent,
    KillChain,
    OperatingMode,
    OperationalScenario,
    RoTo,
    Stakeholder,
    StrategicScenario,
)
from iam.models import Folder, User
from tprm.models import Entity


def _term(field_path):
    return Terminology.objects.filter(field_path=field_path).order_by("name").first()


def full_study(matrix, risk_assessment=None):
    """A study with something selected, and something not, in every workshop."""
    folder = Folder.get_root_folder()
    study = EbiosRMStudy.objects.create(
        name="Smart locks", version="1.2", objectives="Stay *safe*", risk_matrix=matrix
    )
    if risk_assessment:
        risk_assessment.ebios_rm_study = study
        risk_assessment.save()
    primary = Asset.objects.create(name="Door codes", type="PR", folder=folder)
    support = Asset.objects.create(name="Lock hub", type="SP", folder=folder)
    study.assets.set([primary, support])
    events = [
        FearedEvent.objects.create(
            ebios_rm_study=study, name=name, gravity=gravity, is_selected=selected
        )
        for name, gravity, selected in (
            ("Codes leaked", 1, True),
            ("Event left out", 0, False),
        )
    ]
    events[0].assets.add(primary)
    couples = []
    for selected in (True, False):
        couple = RoTo.objects.create(
            ebios_rm_study=study,
            risk_origin=Terminology.objects.get(
                name="organized_crime", field_path="ro_to.risk_origin"
            ),
            target_objective="Burgle homes" if selected else "Couple left out",
            motivation=3,
            resources=3,
            activity=3,
            is_selected=selected,
        )
        couple.feared_events.set(events)
        couples.append(couple)
    control = AppliedControl.objects.create(
        name="Rotate codes", folder=folder, status="to_do", eta=date(2027, 1, 1)
    )
    for index in range(2):
        stakeholder = Stakeholder.objects.create(
            ebios_rm_study=study,
            entity=Entity.objects.create(name=f"Supplier {index}", folder=folder),
            category=_term("entity.relationship"),
            current_dependency=4,
            current_penetration=3,
            current_maturity=1 + index,
            current_trust=1,
            residual_dependency=1,
            residual_penetration=1,
            residual_maturity=3,
            residual_trust=3,
            is_selected=True,
        )
        stakeholder.applied_controls.add(control)
    actions = {
        stage: ElementaryAction.objects.create(
            name=f"Step {stage}", attack_stage=stage, folder=folder
        )
        for stage in (0, 1, 3)
    }
    for couple, name in zip(couples, ("Hub hijack", "Scenario left out")):
        strategic = StrategicScenario.objects.create(
            ebios_rm_study=study, ro_to_couple=couple, ref_id="SS.1", name=name
        )
        for selected in (True, False):
            path = AttackPath.objects.create(
                ebios_rm_study=study,
                strategic_scenario=strategic,
                ref_id="AP.1" if selected else "AP.2",
                name=f"{name} path" if selected else f"{name} left out",
                is_selected=selected,
            )
            path.stakeholders.add(stakeholder)
            operational = OperationalScenario.objects.create(
                ebios_rm_study=study,
                attack_path=path,
                likelihood=1,
                is_selected=selected and couple.is_selected,
            )
            mode = OperatingMode.objects.create(
                operational_scenario=operational,
                name="Phish the installer" if operational.is_selected else "Mode out",
                likelihood=1,
            )
            steps = [
                KillChain.objects.create(
                    operating_mode=mode,
                    elementary_action=action,
                    logic_operator="AND",
                    is_highlighted=stage == 3,
                )
                for stage, action in actions.items()
            ]
            steps[1].antecedents.set(steps[:1])
            steps[2].antecedents.set(steps[:2])
    return study


def _slides(client, study):
    response = client.get(f"/api/ebios-rm/studies/{study.id}/pptx/")
    assert response.status_code == 200
    assert response["Content-Disposition"].endswith('_ebios_deck.pptx"')
    check_pptx_file(response.content)
    return list(Presentation(io.BytesIO(response.content)).slides)


def _titles(slides):
    return [slide.shapes.title.text_frame.text for slide in slides]


def _text(slides):
    return "\n".join(
        t.text or ""
        for slide in slides
        for t in slide._element.iter()
        if t.tag.endswith("}t")
    )


@pytest.mark.django_db
def test_the_deck_follows_the_workshops_with_selected_items(
    admin_client, ebios_rm_matrix_fixture
):
    slides = _slides(admin_client, full_study(ebios_rm_matrix_fixture))
    assert _titles(slides) == [
        "Smart locks",
        "Overview",
        "Feared events",
        "Risk origins and target objectives",
        "Ecosystem",
        "Strategic scenarios",
        "Operational scenarios",
        "Phish the installer",
        "Treatment plan",
    ]
    text = _text(slides)
    assert "left out" not in text and "Mode out" not in text
    for expected in ("Codes leaked", "Organized crime", "SS.1 AP.1", "Rotate codes"):
        assert expected in text


@pytest.mark.django_db
def test_drawings_are_native_shapes_held_together(
    admin_client, ebios_rm_matrix_fixture
):
    slides = _slides(admin_client, full_study(ebios_rm_matrix_fixture))
    by_title = dict(zip(_titles(slides), slides))
    (graph,) = [s for s in by_title["Phish the installer"].shapes if s.shape_type == 6]
    names = [shape.name for shape in graph.shapes]
    assert {"Step 0", "Step 1", "Step 3"} <= set(names)
    ids = {shape.shape_id for shape in graph.shapes}
    arrows = graph._element.xpath(".//p:cxnSp")
    assert len(arrows) == 3
    for arrow in arrows:
        ends = arrow.xpath(".//a:stCxn/@id | .//a:endCxn/@id")
        assert len(ends) == 2 and set(map(int, ends)) <= ids
    radars = [s for s in by_title["Ecosystem"].shapes if s.shape_type == 6]
    assert len(radars) == 2
    # A brand template can have a vivid second background colour.
    assert not any(g._element.xpath(".//*[@val='bg2']") for g in (graph, *radars))
    assert "Supplier 0 (12)" in radars[0]._element.xpath(".//p:cNvPr")[0].get("descr")


@pytest.mark.django_db
def test_paths_and_controls_carry_what_committees_ask_for(
    admin_client, ebios_rm_matrix_fixture, monkeypatch
):
    study = full_study(ebios_rm_matrix_fixture)
    folder = Folder.get_root_folder()
    assessment = RiskAssessment.objects.create(
        name="Treatment",
        perimeter=Perimeter.objects.create(name="Homes", folder=folder),
        risk_matrix=ebios_rm_matrix_fixture,
        ebios_rm_study=study,
    )
    control = AppliedControl.objects.get(name="Rotate codes")
    AppliedControl.objects.filter(id=control.id).update(
        category="technical", priority=1, effort="S"
    )
    RiskScenario.objects.create(
        risk_assessment=assessment, name="Break-in", ref_id="R.7"
    ).applied_controls.add(control)
    Stakeholder.objects.update(
        category=Terminology.objects.get(
            name="accreditation_authority", field_path="entity.relationship"
        )
    )
    seen = {}
    monkeypatch.setattr(
        "core.views.base.render_deck", lambda name, lang, context: seen.update(context)
    )
    url = f"/api/ebios-rm/studies/{study.id}/pptx/"
    admin_client.get(url)

    (row,) = seen["controls"]
    wanted = {"category": "Technical", "priority": "P1", "effort": "Small"}
    assert row.items() >= wanted.items() and row["risks"] == ["R.7"]
    (scenario,) = seen["strategic_scenarios"]
    assert [event["name"] for event in scenario["feared_events"]] == ["Codes leaked"]
    (path,) = scenario["attack_paths"]
    assert path["likelihood"]["value"] == 1
    assert path["stakeholders"] == ["Supplier 1 (Accreditation authority)"]

    OperationalScenario.objects.update(is_selected=False)
    StrategicScenario.objects.filter(name="Hub hijack").update(
        focused_feared_event=FearedEvent.objects.get(name="Event left out")
    )
    assessment.delete()
    admin_client.get(url)
    (scenario,) = seen["strategic_scenarios"]
    assert [event["name"] for event in scenario["feared_events"]] == ["Event left out"]
    assert scenario["attack_paths"][0]["likelihood"]["name"] == "Not rated"
    assert seen["controls"][0]["risks"] == []


@pytest.mark.django_db
def test_an_empty_study_gets_a_cover_and_an_overview(
    admin_client, ebios_rm_matrix_fixture
):
    study = EbiosRMStudy.objects.create(
        name="Empty", risk_matrix=ebios_rm_matrix_fixture
    )
    assert _titles(_slides(admin_client, study)) == ["Empty", "Overview"]


@pytest.mark.django_db
def test_the_deck_speaks_french(admin_client, ebios_rm_matrix_fixture):
    user = User.objects.get(email="admin@kill-chain-steps-tests.com")
    user.preferences = {"lang": "fr"}
    user.save()
    text = _text(_slides(admin_client, full_study(ebios_rm_matrix_fixture)))
    for expected in ("Événements redoutés", "Crime organisé", "Connaître", "ET"):
        assert expected in text


def _mode(edges, positions=None, stages=None):
    """An operating mode whose steps are the numbers in `stages`."""
    return {
        "graph_columns": {},
        "graph": {
            "elementary_actions": [
                {"id": str(i), "name": f"a{i}", "attack_stage": stage}
                for i, stage in enumerate(stages)
            ],
            "kill_chain_steps": [
                {
                    "id": f"s{i}",
                    "elementary_action": {"id": str(i)},
                    "antecedents": [{"id": f"s{a}"} for a, b in edges if b == i],
                    "logic_operator": None,
                    "is_highlighted": False,
                    "position_x": 0,
                    "position_y": (positions or {}).get(i, 0),
                }
                for i in range(len(stages))
            ],
        },
    }


def _chain(**kwargs):
    return _kill_chain(_mode(**kwargs), set(), _DECK_LABELS["en"])


def test_steps_of_a_stage_follow_one_another():
    chain = _chain(stages=[0, 0, 1], edges=[(0, 1), (1, 2), (0, 2)])
    assert [stage["lanes"] for stage in chain["stages"]] == [2, 1, 1, 1]
    assert [node["lane"] for node in chain["nodes"]] == [0, 1, 0]
    assert {(e["source"], e["target"]): e["skips"] for e in chain["edges"]} == {
        (0, 1): False,
        (1, 2): False,
        (0, 2): True,
    }
    # The step that the long arrow passes leaves it the way.
    assert chain["nodes"][1]["y"] != chain["nodes"][0]["y"]
    assert [node["operator"] for node in chain["nodes"]] == ["", "", "OR"]


def test_steps_keep_the_height_they_have_in_the_editor():
    chain = _chain(stages=[0, 0], edges=[], positions={0: 300, 1: 100})
    assert [node["y"] for node in chain["nodes"]] == [300, 100]


def test_a_chain_that_loops_still_draws():
    chain = _chain(stages=[0, 0, 0], edges=[(0, 1), (1, 2), (2, 0)])
    assert len(chain["edges"]) == 3
    for node in chain["nodes"]:
        assert node["lane"] < chain["stages"][0]["lanes"]


def test_the_most_critical_stakeholders_are_closest_to_the_centre():
    def row(number, dependency):
        ratings = {
            f"{when}_{key}": value
            for when in ("current", "residual")
            for key, value in (
                ("dependency", dependency),
                ("penetration", 4),
                ("maturity", 1),
                ("trust", 1),
                ("criticality", str(4 * dependency)),
            )
        }
        return {"number": number, "name": f"S{number}", "category": "Client", **ratings}

    current, _ = _radars([row(1, 4), row(2, 1), row(3, 0)], {}, _DECK_LABELS["en"])
    radius = {point["name"]: point["radius"] for point in current["points"]}
    assert 0 < radius["S1"] < radius["S2"] < radius["S3"] == 1
