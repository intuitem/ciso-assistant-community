"""What the setup wizard relies on in the shipped journeys."""

from pathlib import Path

import pytest
from rest_framework.test import APIClient

from core.models import Asset, RiskScenario, StoredLibrary
from core.utils import yaml_safe_load
from global_settings.models import GlobalSettings
from iam.models import Folder, User, UserGroup
from tprm.models import Entity

LIBRARIES = Path(__file__).resolve().parents[1] / "libraries"
PRESETS = sorted(LIBRARIES.glob("*preset*.yaml"))
GOALS = {"basics", "cert", "reg", "risk", "vendor"}

# Pages that a module shows or hides in the menu.
STEP_MODULE = {
    "accreditations": "accreditations",
    "business-impact-analysis": "bia",
    "compliance-assessments": "compliance",
    "ebios-rm": "ebiosrm",
    "entities": "tprm",
    "entity-assessments": "tprm",
    "findings-assessments": "follow_up",
    "incidents": "incidents",
    "metric-instances": "metrology",
    "organisation-issues": "organisation_issues",
    "organisation-objectives": "organisation_objectives",
    "processings": "privacy",
    "risk-acceptances": "risk_acceptances",
    "risk-assessments": "risk_management",
    "risk-scenarios": "risk_management",
    "solutions": "tprm",
    "task-templates": "tasks",
}
# Applied from a project, which leaves the menu alone.
WITHOUT_MENU = {"preset-security-in-projects"}


def _preset(path):
    return yaml_safe_load(path.read_text(encoding="utf-8"))["objects"]["preset"]


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_journey_enables_the_module_of_each_step(path):
    if path.stem in WITHOUT_MENU:
        return
    preset = _preset(path)
    needed = {
        STEP_MODULE[step["target_model"]]
        for step in preset["journey"]["steps"]
        if step.get("target_model") in STEP_MODULE
    }
    assert needed <= set(preset["feature_flags"]["enable"])


def test_every_goal_has_a_starting_point():
    goals = {
        goal
        for path in PRESETS
        for goal in _preset(path)["profile"].get("setup_goals", [])
    }
    assert goals == GOALS


@pytest.fixture
def admin_client(db):
    from core.startup import startup

    startup(sender=None)
    user = User.objects.create_superuser("setup-admin@example.com", is_published=True)
    user.user_groups.add(UserGroup.objects.get(name="BI-UG-ADM"))
    client = APIClient()
    client.force_authenticate(user)
    return client


def _store(stem):
    path = LIBRARIES / f"{stem}.yaml"
    library, error = StoredLibrary.store_library_file(path)
    if error == "libraryAlreadyLoadedError":
        urn = yaml_safe_load(path.read_text(encoding="utf-8"))["urn"]
        return StoredLibrary.objects.get(urn=urn)
    assert library, error
    return library


@pytest.mark.parametrize(
    "stem, dependencies, enabled",
    [
        (
            "preset-first-risk-assessment",
            ["intuitem-common-catalog", "risk-matrix-3x3-mult"],
            {"risk_management"},
        ),
        (
            "preset-first-vendor-review",
            ["vendor-due-diligence"],
            {"compliance", "tprm"},
        ),
        ("preset-cyber-essentials", ["cyber_essentials"], {"compliance"}),
        ("preset-pgssi-s", ["pgssi-s-1.0"], {"compliance"}),
    ],
)
def test_starting_point_can_be_applied(admin_client, stem, dependencies, enabled):
    for dependency in dependencies:
        _store(dependency)
    from library.utils import upsert_preset_from_stored_library

    library = _store(stem)
    preset = upsert_preset_from_stored_library(library)
    source = yaml_safe_load((LIBRARIES / f"{stem}.yaml").read_text(encoding="utf-8"))

    listed = next(
        item
        for item in admin_client.get("/api/presets/").json()["results"]
        if item["id"] == str(preset.id)
    )
    assert listed["labels"] == sorted(source.get("labels", []))
    assert listed["creates_controls"] == any(
        item.get("create_suggested_controls")
        for item in source["objects"]["preset"].get("scaffolded_objects", [])
    )
    assert listed["steps_count"] == len(source["objects"]["preset"]["journey"]["steps"])

    response = admin_client.post(
        f"/api/presets/{preset.id}/apply/",
        {"folder_name": "Acme", "create_objects": True, "apply_feature_flags": True},
        format="json",
    )
    assert response.status_code == 201, response.json()

    folder = Folder.objects.get(name="Acme")
    flags = GlobalSettings.objects.get(name="feature-flags").value
    assert {flag for flag, on in flags.items() if on} - {"journeys"} == enabled
    if stem == "preset-first-risk-assessment":
        assert Asset.objects.filter(folder=folder).count() == 5
        scenarios = RiskScenario.objects.filter(risk_assessment__folder=folder)
        assert scenarios.count() == 5
        assert all(s.assets.exists() and s.threats.exists() for s in scenarios)
    if stem == "preset-first-vendor-review":
        assert Entity.objects.filter(folder=folder).count() == 4


def test_a_second_goal_adds_to_the_menu(admin_client):
    from library.utils import upsert_preset_from_stored_library

    for stem in ("intuitem-common-catalog", "risk-matrix-3x3-mult"):
        _store(stem)
    _store("vendor-due-diligence")
    for name, stem, keep, expected in [
        ("One", "preset-first-risk-assessment", False, {"risk_management"}),
        (
            "Two",
            "preset-first-vendor-review",
            True,
            {"risk_management", "compliance", "tprm"},
        ),
    ]:
        preset = upsert_preset_from_stored_library(_store(stem))
        response = admin_client.post(
            f"/api/presets/{preset.id}/apply/",
            {
                "folder_name": name,
                "apply_feature_flags": True,
                "keep_enabled_modules": keep,
            },
            format="json",
        )
        assert response.status_code == 201, response.json()
        flags = GlobalSettings.objects.get(name="feature-flags").value
        assert {flag for flag, on in flags.items() if on} - {"journeys"} == expected


def test_upgrading_a_journey_keeps_the_other_modules(admin_client):
    from core.models import PresetJourney
    from library.utils import upsert_preset_from_stored_library

    for stem in ("intuitem-common-catalog", "risk-matrix-3x3-mult"):
        _store(stem)
    preset = upsert_preset_from_stored_library(_store("preset-first-risk-assessment"))
    response = admin_client.post(
        f"/api/presets/{preset.id}/apply/",
        {"folder_name": "Acme", "apply_feature_flags": True},
        format="json",
    )
    assert response.status_code == 201, response.json()

    settings = GlobalSettings.objects.get(name="feature-flags")
    settings.value = {**settings.value, "tprm": True, "risk_management": False}
    settings.save()
    PresetJourney.objects.update(applied_version=0)
    journey = PresetJourney.objects.get()
    response = admin_client.post(f"/api/journeys/{journey.id}/upgrade/")
    assert response.status_code == 200, response.json()

    settings.refresh_from_db()
    assert settings.value["tprm"] and settings.value["risk_management"]
