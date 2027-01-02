"""What the setup wizard relies on in the shipped journeys."""

from pathlib import Path

import pytest
from rest_framework.test import APIClient

from core.models import Asset, RiskScenario, StoredLibrary
from core.utils import yaml_safe_load
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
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


def test_suggested_controls_are_promised_only_where_they_exist():
    links = {}
    for path in LIBRARIES.glob("*.yaml"):
        library = yaml_safe_load(path.read_text(encoding="utf-8"))
        objects = library.get("objects") or {}
        frameworks = objects.get("frameworks") or [objects.get("framework") or {}]
        links[library["urn"].lower()] = any(
            node.get("reference_controls")
            for framework in frameworks
            for node in framework.get("requirement_nodes") or []
        )
    promised = {
        (path.stem, item["framework"].lower())
        for path in PRESETS
        for item in _preset(path).get("scaffolded_objects", [])
        if item.get("create_suggested_controls")
    }
    assert promised
    assert [stem for stem, framework in promised if not links[framework]] == []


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


@pytest.mark.parametrize("keep", [False, True])
def test_the_menu_preview_is_what_applying_gives(admin_client, keep):
    from core.models import Preset

    settings = GlobalSettings.objects.get(name="feature-flags")
    before = {**settings.value, "bia": True, "quick_forms": False, "tprm": False}
    user = User.objects.get(email="setup-admin@example.com")
    user.preferences = {"feature_flags": {"tprm": False}}
    user.save()
    # The client holds its own copy of the user, without the hide.
    admin_client.force_authenticate(user)
    root = Folder.get_root_folder()
    presets = [
        Preset.objects.create(name=name, folder=root, feature_flags=flags)
        for name, flags in [
            ("no modules", {}),
            ("needs quick forms", {"enable": ["dpias"]}),
            ("hidden by the user", {"enable": ["tprm", "compliance"]}),
        ]
    ]

    def effective():
        return admin_client.get("/api/settings/feature-flags/effective/").json()[
            "flags"
        ]

    for preset in presets:
        settings.value = before
        settings.save()
        clear_feature_flags_cache()
        preview = admin_client.get(
            f"/api/presets/flags-preview/?keep_enabled_modules={str(keep).lower()}"
        ).json()
        response = admin_client.post(
            f"/api/presets/{preset.id}/apply/",
            {
                "folder_name": preset.name,
                "apply_feature_flags": True,
                "keep_enabled_modules": keep,
            },
            format="json",
        )
        assert response.status_code == 201, response.json()
        assert preview["presets"][str(preset.id)] == effective()
        if preset.name == "hidden by the user":
            assert not effective()["tprm"] and effective()["compliance"]
    assert preview["demo"]["quick_forms"]


@pytest.mark.parametrize(
    "flags", [{"enable": None}, {"enable": "tprm"}, {"disable": [1]}, ["tprm"]]
)
def test_a_malformed_preset_is_refused_and_does_not_break_the_preview(
    admin_client, flags
):
    from core.models import Preset

    root = Folder.get_root_folder()
    response = admin_client.post(
        "/api/presets/",
        {"name": "New", "folder": str(root.id), "feature_flags": flags},
        format="json",
    )
    assert response.status_code == 400 and "feature_flags" in response.json()

    stored = Preset.objects.create(name="Old", folder=root, feature_flags=flags)
    response = admin_client.get("/api/presets/flags-preview/")
    assert response.status_code == 200
    assert str(stored.id) in response.json()["presets"]


def test_apply_reads_its_options_as_booleans(admin_client):
    from core.models import Preset

    settings = GlobalSettings.objects.get(name="feature-flags")
    settings.value = {**settings.value, "bia": True}
    settings.save()
    preset = Preset.objects.create(
        name="Options",
        folder=Folder.get_root_folder(),
        feature_flags={"enable": ["compliance"]},
    )

    def apply(keep):
        return admin_client.post(
            f"/api/presets/{preset.id}/apply/",
            {
                "folder_name": "Acme",
                "apply_feature_flags": "true",
                "keep_enabled_modules": keep,
            },
            format="json",
        ).status_code

    assert apply("maybe") == 400
    assert apply("false") == 201
    settings.refresh_from_db()
    assert not settings.value["bia"]
