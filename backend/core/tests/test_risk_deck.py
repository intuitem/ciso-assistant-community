"""The PowerPoint deck of a risk assessment."""

import io
from datetime import date
from unittest import mock

import pytest
from pptx import Presentation

from core.models import AppliedControl, Asset
from core.pptx_decks import risk_deck_context
from core.pptx_render import check_pptx_file
from core.tests.test_scenario_selection import (  # noqa: F401
    LOW,
    _assessment_only_viewer,
    _client,
    _control,
    _hidden_domain,
    _reader,
    _scenario,
    admin_client,
    app_config,
    domain,
    setup,
)
from global_settings.models import GlobalSettings
from iam.models import Permission, Role, User


def _deck(client, ra, query=""):
    response = client.get(f"/api/risk-assessments/{ra.id}/risk_assessment_pptx/{query}")
    assert response.status_code == 200
    assert response["Content-Disposition"].endswith('_risk_deck.pptx"')
    check_pptx_file(response.content)
    return list(Presentation(io.BytesIO(response.content)).slides)


def _titles(slides):
    return [slide.shapes.title.text_frame.text for slide in slides]


def _rows(slide):
    table = next(s for s in slide.shapes if s.has_table).table
    return [[cell.text for cell in row.cells] for row in table.rows][1:]


def _text(slides):
    return "\n".join(
        t.text or ""
        for slide in slides
        for t in slide._element.iter()
        if t.tag.endswith("}t")
    )


def _speak(lang):
    admin = User.objects.get(email="admin@scenario-selection-tests.com")
    admin.preferences = {**(admin.preferences or {}), "lang": lang}
    admin.save()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "lang, titles",
    [
        (
            "en",
            ["Key figures", "Current risk", "Residual risk"]
            + ["Top risks", "Treatment plan"],
        ),
        (
            "fr",
            ["Chiffres clés", "Risque courant", "Risque résiduel"]
            + ["Principaux risques", "Plan de traitement"],
        ),
        (
            "de",
            ["Key figures", "Current risk", "Residual risk"]
            + ["Top risks", "Treatment plan"],
        ),
    ],
)
def test_deck_slides(admin_client, setup, lang, titles):  # noqa: F811
    _speak(lang)
    slides = _deck(admin_client, setup["ra"])
    assert _titles(slides) == [setup["ra"].name, *titles]
    assert "{{" not in _text(slides) and "{%" not in _text(slides)
    assert "@" not in "".join(
        shape._element.xpath(".//p:cNvPr")[0].get("descr", "")
        for slide in slides
        for shape in slide.shapes
    )


@pytest.mark.django_db
def test_inherent_matrix_follows_its_feature_flag(admin_client, setup):  # noqa: F811
    flags, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS
    )
    flags.value = {**(flags.value or {}), "inherent_risk": True}
    flags.save()
    assert "Inherent risk" in _titles(_deck(admin_client, setup["ra"]))


@pytest.mark.django_db
def test_top_lists_are_cut_and_counted(admin_client, setup, domain):  # noqa: F811
    ra = setup["ra"]
    for i in range(12):
        scenario = _scenario(ra, f"X{i:02}", LOW)
        scenario.applied_controls.add(_control(domain, f"extra {i:02}"))
    AppliedControl.objects.filter(name="extra 11").update(eta=date(2020, 1, 1))
    AppliedControl.objects.filter(name="only R1").update(status="active")
    slides = _deck(admin_client, ra)
    scenarios, controls = _rows(slides[-2]), _rows(slides[-1])

    assert len(scenarios) == len(controls) == 10
    assert "10 of 15" in _text([slides[-2]])
    highest = ra.risk_scenarios.order_by("-current_level", "ref_id")
    assert [row[0] for row in scenarios] == [s.ref_id for s in highest[:10]]
    assert controls[0][0] == "extra 11", "the soonest comes first"
    assert "only R1" not in [row[0] for row in controls], "done comes last"


@pytest.mark.django_db
def test_chart_counts_unrated_scenarios(admin_client, setup):  # noqa: F811
    ra = setup["ra"]
    _scenario(ra, "R9", (-1, -1))
    slide = _deck(admin_client, ra)[1]
    chart = next(s for s in slide.shapes if s.has_chart).chart
    assert list(chart.plots[0].categories)[-1] == "Not rated"
    for series in chart.plots[0].series:
        assert sum(series.values) == ra.risk_scenarios.count()


@pytest.mark.django_db
def test_deck_holds_only_the_selection(admin_client, setup):  # noqa: F811
    slides = _deck(admin_client, setup["ra"], "?scenario__within_tolerance=NO")
    assert "Selection: 2 of 3 scenarios" in _text(slides[:1])
    assert {row[0] for row in _rows(slides[-2])} == {"R1", "R2"}
    assert {row[0] for row in _rows(slides[-1])} == {"only R1", "R1 and R3"}


@pytest.mark.django_db
def test_deck_of_an_empty_assessment(admin_client, setup):  # noqa: F811
    setup["ra"].risk_scenarios.all().delete()
    assert _titles(_deck(admin_client, setup["ra"])) == [setup["ra"].name]


@pytest.mark.django_db
def test_deck_hides_what_the_user_cannot_view(setup, domain):  # noqa: F811
    ra = setup["ra"]
    hidden = _control(_hidden_domain(), "hidden control")
    asset = Asset.objects.create(name="hidden asset", folder=hidden.folder)
    setup["scenarios"]["R1"].applied_controls.add(hidden)
    setup["scenarios"]["R1"].assets.add(asset)
    assert "hidden" not in _text(_deck(_client(_reader(domain)), ra))

    outsider = User.objects.create_user("outsider@scenario-selection-tests.com")
    response = _client(outsider).get(
        f"/api/risk-assessments/{ra.id}/risk_assessment_pptx/"
    )
    assert response.status_code == 403


@pytest.mark.django_db
def test_plan_holds_only_controls_of_scenarios_the_user_can_view(setup, domain):  # noqa: F811
    """A role can show the controls and not the scenarios they treat: none of
    those scenarios, nor their controls, reach the deck."""
    ra = setup["ra"]
    setup["scenarios"]["R1"].applied_controls.add(_control(domain, "shared control"))
    viewer = _assessment_only_viewer(domain)
    Role.objects.get(name="assessment-only").permissions.add(
        Permission.objects.get(codename="view_appliedcontrol")
    )
    with mock.patch(
        "core.views.assets_risk.risk_deck_context", wraps=risk_deck_context
    ) as context:
        _deck(_client(viewer), ra)
    assert list(context.call_args.args[1]) == []
