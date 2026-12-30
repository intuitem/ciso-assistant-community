"""Security in projects with the shipped starter: the questionnaire settles the
asset's tier, and the project of that asset gets its journey."""

from pathlib import Path

import pytest
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.apps import startup
from core.models import (
    Asset,
    AssetTierChange,
    Perimeter,
    Preset,
    PresetJourney,
    PresetJourneyStep,
    ProducedObjectLink,
    Question,
    QuickForm,
    QuickFormPublication,
    QuickFormResponse,
    StoredLibrary,
    Terminology,
    User,
)
from core.quick_form_apply import on_accept_health, plan
from core.quick_form_targets import get_target
from core.utils import _is_question_visible, apply_answers_dict
from global_settings.models import GlobalSettings
from iam.models import Folder, Role, RoleAssignment, UserGroup
from pmbok.models import Project

LIBRARIES = Path(__file__).resolve().parents[2] / "library" / "libraries"
PRESET = "urn:intuitem:risk:preset:security-in-projects"
PAGE = "urn:intuitem:risk:qf_page:app-qualification"
APP = f"{PAGE}:application:question"
QUESTIONS = f"{PAGE}:questions:question"
KEYS = [
    "personal_data",
    "internet",
    "critical",
    "third_parties",
    "regulated",
    "sensitive_data",
    "identities",
]
STANDARD = ["internet"]
IMPORTANT = ["internet", "personal_data"]
CRITICAL = ["internet", "personal_data", "critical", "regulated"]
Status = PresetJourneyStep.Status


def _store(filename):
    stored, error = StoredLibrary.store_library_content(
        (LIBRARIES / filename).read_bytes()
    )
    if stored is None:
        urn = f"urn:intuitem:risk:{filename}"
        stored = StoredLibrary.objects.get(
            urn=urn.replace("quick-form-", "library:")
            .replace("preset-", "preset:")
            .removesuffix(".yaml")
        )
    return stored


@pytest.fixture
def ctx(db):
    startup(sender=None)
    _store("preset-security-in-projects.yaml")
    _store("quick-form-app-qualification.yaml").load()
    domain = Folder.objects.create(
        name="apps",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    user = User.objects.create_user(email="analyst@test.local", is_published=True)
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    form = QuickForm.objects.get(urn="urn:intuitem:risk:quick_form:app-qualification")
    return {"domain": domain, "user": user, "client": client, "form": form}


def _fill(response, yes, **application):
    questions = {
        q.urn: q for q in Question.objects.filter(page__quick_form=response.quick_form)
    }
    answers = {
        f"{QUESTIONS}:{key}": f"{QUESTIONS}:{key}:choice:{'yes' if key in yes else 'no'}"
        for key in KEYS
    }
    answers |= {f"{APP}:{key}": value for key, value in application.items()}
    apply_answers_dict("response", response, questions, answers)
    response.refresh_from_db()
    response.recompute()


def _submitted(ctx, yes, **application):
    publication, _ = QuickFormPublication.objects.get_or_create(
        name="Qualify", quick_form=ctx["form"], folder=ctx["domain"]
    )
    response = QuickFormResponse.objects.create(
        name="r",
        quick_form=ctx["form"],
        folder=ctx["domain"],
        publication=publication,
    )
    response.seed_answers()
    _fill(response, yes, **application)
    owner, _ = User.objects.get_or_create(email="owner@test.local")
    response.respondents.add(owner.actor)
    QuickFormResponse.objects.filter(pk=response.pk).update(
        status=QuickFormResponse.Status.SUBMITTED, submitted_by=owner
    )
    response.refresh_from_db()
    return response


def _accept(ctx, response, **extra):
    return ctx["client"].post(
        f"/api/quick-form-responses/{response.id}/set-status/",
        {"status": "closed", "resolution": "accepted", **extra},
        format="json",
    )


def _statuses(journey):
    return dict(journey.steps.values_list("key", "status"))


def _override(ctx, asset, tier, note="Decided with the CISO"):
    term = Terminology.objects.get(
        field_path=Terminology.FieldPath.ASSET_SECURITY_TIER, name=tier
    )
    return ctx["client"].post(
        "/api/asset-tier-changes/",
        {"asset": str(asset.id), "tier": str(term.id), "note": note},
        format="json",
    )


def test_starter_is_healthy(ctx):
    assert [row["problems"] for row in on_accept_health(ctx["form"])] == [[], [], []]


@pytest.mark.parametrize(
    "yes,tier",
    [
        ([], "standard"),
        (STANDARD, "standard"),
        (["sensitive_data"], "important"),
        (IMPORTANT, "important"),
        (CRITICAL, "critical"),
        (KEYS, "critical"),
    ],
)
def test_answers_give_the_tier(ctx, yes, tier):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    response = _submitted(ctx, yes, asset=[str(asset.id)])
    result = _accept(ctx, response)
    assert result.status_code == 200, result.content
    asset.refresh_from_db()
    assert asset.security_tier.name == tier
    assert asset.is_internet_facing is ("internet" in yes)
    change = asset.tier_changes.get()
    assert (change.source, change.response) == ("assessment", response)
    assert not PresetJourney.objects.filter(project__isnull=False).exists()


def test_new_application_and_project_are_created_on_accept(ctx):
    response = _submitted(ctx, IMPORTANT, asset_name="Shop", project_name="Shop v2")
    assert not Asset.objects.filter(name="Shop").exists()
    result = _accept(ctx, response)
    assert result.status_code == 200, result.content
    asset = Asset.objects.get(name="Shop")
    project = Project.objects.get(name="Shop v2")
    assert project.main_asset == asset
    assert project.owner == response.submitted_by.actor == asset.owner.get()
    content = ctx["client"].get(f"/api/quick-form-responses/{response.id}/content/")
    links = {a["target"]: a["link"] for a in content.json()["applications"]}
    assert links == {
        "asset.security_tier": None,
        "asset.internet_facing": None,
        "asset.project": f"/projects/{project.id}",
    }
    statuses = _statuses(project.journeys.get())
    assert statuses["qualification"] == Status.DONE
    assert statuses["design_review"] == Status.NOT_STARTED
    assert statuses["self_check"] == statuses["pentest"] == Status.NOT_APPLICABLE


def test_only_the_project_named_in_the_form_is_touched(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    first, second = (
        Project.objects.create(name=name, folder=ctx["domain"], main_asset=main)
        for name, main in (("First", None), ("Second", asset))
    )
    result = _accept(ctx, _submitted(ctx, STANDARD, asset=[str(asset.id)]))
    assert result.status_code == 200, result.content
    assert not PresetJourney.objects.filter(project__isnull=False).exists()

    response = _submitted(ctx, STANDARD, asset=[str(asset.id)], project=[str(first.id)])
    result = _accept(ctx, response)
    assert result.status_code == 200, result.content
    first.refresh_from_db()
    assert first.main_asset == asset
    assert first.journeys.exists() and not second.journeys.exists()


def test_the_project_is_only_asked_by_name_unless_prefilled():
    def shown(key, answers):
        questions = {
            "p": {"urn": "p", "depends_on": {"question": "p", "condition": "answered"}},
            "n": {
                "urn": "n",
                "depends_on": {"question": "p", "condition": "unanswered"},
            },
        }
        return _is_question_visible(questions[key], answers, questions)

    assert (shown("p", {}), shown("n", {})) == (False, True)
    assert (shown("p", {"p": ["id"]}), shown("n", {"p": ["id"]})) == (True, False)


def test_a_taken_name_blocks_the_accept(ctx):
    Asset.objects.create(name="Shop", folder=ctx["domain"])
    response = _submitted(ctx, STANDARD, asset_name="shop")
    result = _accept(ctx, response)
    assert result.status_code == 400, result.content
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED
    assert Asset.objects.filter(name__iexact="shop").count() == 1


def test_a_taken_project_name_blocks_until_the_reviewer_renames_it(ctx):
    Project.objects.create(name="Shop v2", folder=ctx["domain"])
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    response = _submitted(ctx, STANDARD, asset=[str(asset.id)], project_name="shop V2")
    for name in ("", "SHOP v2"):
        refused = _accept(ctx, response, overrides={"asset.project": {"name": name}})
        assert refused.status_code == 400, refused.content
        assert refused.json()["error"] == "projectNameTaken"
    asset.refresh_from_db()
    assert asset.security_tier is None

    renamed = {"asset.project": {"name": "Shop v3"}}
    assert _accept(ctx, response, overrides=renamed).status_code == 200
    assert asset.main_projects.get().name == "Shop v3"


def test_a_reviewer_without_rights_on_the_asset_cannot_accept(ctx):
    other = Folder.objects.create(
        name="it",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    asset = Asset.objects.create(name="Shop", folder=other)
    response = _submitted(ctx, STANDARD)
    QuickFormResponse.objects.filter(pk=response.pk).update(
        subject_content_type=ContentType.objects.get_for_model(Asset),
        subject_object_id=asset.pk,
    )
    reviewer = _client_with(
        ctx["domain"],
        "view_folder",
        "view_quickformresponse",
        "change_quickformresponse",
        "approve_quickformresponse",
        "change_asset",
    )
    refused = _accept({"client": reviewer}, response)
    assert refused.status_code == 400, refused.content
    assert refused.json()["error"] == "subjectPermissionRequired"
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED

    rejected = reviewer.post(
        f"/api/quick-form-responses/{response.id}/set-status/",
        {"status": "closed", "resolution": "rejected"},
        format="json",
    )
    assert rejected.status_code == 200, rejected.content


def test_an_asset_that_cannot_be_created_leaves_the_response_open(ctx):
    response = _submitted(ctx, STANDARD, asset_name="x" * 201, project_name="Shop v2")
    refused = _accept(ctx, response)
    assert refused.status_code == 400
    assert refused.json()["error"] == "subjectNotCreated"
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED
    assert not Project.objects.filter(name="Shop v2").exists()


def test_the_asset_may_live_in_another_domain(ctx):
    other = Folder.objects.create(
        name="it",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    asset = Asset.objects.create(name="Shop", folder=other)
    project = Project.objects.create(
        name="Shop v2", folder=ctx["domain"], main_asset=asset
    )
    started = ctx["client"].put(
        f"/api/pmbok/projects/{project.id}/qualify/",
        {"quick_form": str(ctx["form"].id)},
        "json",
    )
    assert started.status_code == 200, started.content
    response = QuickFormResponse.objects.get(
        pk=started.json()["redirect"].split("/")[-1]
    )
    assert response.subject == asset

    questions = {
        q.urn: q for q in Question.objects.filter(page__quick_form=ctx["form"])
    }
    answers = {f"{QUESTIONS}:{key}": f"{QUESTIONS}:{key}:choice:yes" for key in KEYS}
    apply_answers_dict("response", response, questions, answers, user=ctx["user"])
    response.refresh_from_db()
    response.recompute()
    lead = User.objects.create_user(email="lead@test.local")
    response.respondents.set([lead.actor])
    QuickFormResponse.objects.filter(pk=response.pk).update(
        status=QuickFormResponse.Status.SUBMITTED, submitted_by=lead
    )
    accepted = _accept(ctx, response)
    assert accepted.status_code == 200, accepted.content
    asset.refresh_from_db()
    assert asset.security_tier.name == "critical"
    assert project.journeys.exists()


def test_project_lead_qualifies_from_the_project(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(
        name="Shop v2", folder=ctx["domain"], main_asset=asset
    )
    url = f"/api/pmbok/projects/{project.id}"
    client = ctx["client"]
    forms = client.get(f"{url}/security-forms/").json()
    assert [f["id"] for f in forms] == [str(ctx["form"].id)]
    assert forms[0]["guide"]["use_when"].startswith("You are starting")
    assert [effect["text"] for effect in forms[0]["guide"]["effects"]] == [
        "effectAssetSecurityTier",
        "effectAssetCreated",
        "effectAssetInternetFacing",
        "effectAssetProject",
    ]
    body = {"quick_form": forms[0]["id"]}

    early = client.put(
        f"{url}/qualify/", {**body, "start_journey": True}, format="json"
    )
    assert (early.status_code, early.json()["error"]) == (400, "assetTierRequired")

    started = client.put(f"{url}/qualify/", body, format="json")
    assert started.status_code == 200, started.content
    response = QuickFormResponse.objects.get(
        pk=started.json()["redirect"].split("/")[-1]
    )
    _fill(response, CRITICAL)
    submitted = client.post(
        f"/api/quick-form-responses/{response.id}/set-status/",
        {"status": "submitted"},
        format="json",
    )
    assert submitted.status_code == 200, submitted.content
    asset.refresh_from_db()
    assert asset.security_tier.name == "critical"
    journey = project.journeys.get()
    assert _statuses(journey)["pentest"] == Status.NOT_STARTED

    row = client.get(
        f"/api/pmbok/projects/?main_asset__security_tier={asset.security_tier_id}"
    )
    (found,) = row.json()["results"]
    assert found["main_asset"]["security_tier"]["name"] == "critical"
    assert found["security_path"] == {"id": str(journey.id), "done": 1, "total": 7}


def test_a_disabled_form_is_not_offered(ctx):
    project = Project.objects.create(name="Shop v2", folder=ctx["domain"])
    ctx["form"].enabled = False
    ctx["form"].save()
    url = f"/api/pmbok/projects/{project.id}"
    assert ctx["client"].get(f"{url}/security-forms/").json() == []
    body = {"quick_form": str(ctx["form"].id)}
    assert ctx["client"].put(f"{url}/qualify/", body, "json").status_code == 404


def test_qualify_loads_the_shipped_form(ctx):
    project = Project.objects.create(name="Shop v2", folder=ctx["domain"])
    urn = "urn:intuitem:risk:library:app-qualification"
    ctx["form"].library.delete()
    url = f"/api/pmbok/projects/{project.id}"
    reader = User.objects.create_user(email="reader@test.local", is_published=True)
    UserGroup.objects.get(name="BI-UG-GAD").user_set.add(reader)
    limited = APIClient()
    limited.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=reader)[1]}"
    )
    assert limited.get(f"{url}/security-forms/").json() == []
    body = {"quick_form": urn}
    assert limited.put(f"{url}/qualify/", body, "json").status_code in (403, 404)
    assert not QuickForm.objects.filter(library__urn=urn).exists()

    (form,) = ctx["client"].get(f"{url}/security-forms/").json()
    assert form["id"] == urn
    # Said the same before the form is loaded.
    assert form["guide"]["use_when"].startswith("You are starting")
    assert len(form["guide"]["effects"]) == 4
    started = ctx["client"].put(f"{url}/qualify/", body, "json")
    assert started.status_code == 200, started.content
    assert QuickForm.objects.filter(library__urn=urn).exists()


def test_a_settled_tier_starts_the_journey_without_asking_again(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(
        name="Shop v2", folder=ctx["domain"], main_asset=asset
    )
    assert _override(ctx, asset, "standard").status_code == 201
    for _ in range(2):
        started = ctx["client"].put(
            f"/api/pmbok/projects/{project.id}/qualify/",
            {"quick_form": str(ctx["form"].id), "start_journey": True},
            format="json",
        )
        assert started.status_code == 200, started.content
    assert _statuses(project.journeys.get())["self_check"] == Status.NOT_STARTED
    steps = ctx["client"].get(
        f"/api/journeys/{project.journeys.get().id}/dashboard/",
        HTTP_ACCEPT_LANGUAGE="fr",
    )
    assert steps.json()["steps"][0]["phase"] == "Démarrage"


def test_override_needs_a_reason_and_only_goes_through_its_endpoint(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    assert _override(ctx, asset, "critical", note="").status_code == 400
    assert _override(ctx, asset, "critical").status_code == 201
    asset.refresh_from_db()
    change = asset.tier_changes.get()
    assert (change.source, change.changed_by, change.note) == (
        AssetTierChange.Source.MANUAL,
        ctx["user"],
        "Decided with the CISO",
    )
    patched = ctx["client"].patch(
        f"/api/assets/{asset.id}/", {"security_tier": None}, format="json"
    )
    assert patched.status_code == 200
    asset.refresh_from_db()
    assert asset.security_tier.name == "critical"


def test_a_tier_change_replans_only_what_nobody_started(ctx):
    response = _submitted(ctx, CRITICAL, asset_name="Shop", project_name="Shop v2")
    _accept(ctx, response)
    asset = Asset.objects.get(name="Shop")
    journey = PresetJourney.objects.get(project__name="Shop v2")
    journey.steps.filter(key="pentest").update(status=Status.IN_PROGRESS)
    journey.steps.filter(key="design_review").update(status=Status.DONE)

    _override(ctx, asset, "standard")
    statuses = _statuses(journey)
    assert statuses["pentest"] == Status.IN_PROGRESS
    assert statuses["design_review"] == Status.DONE
    assert statuses["code_scans"] == Status.NOT_APPLICABLE
    assert statuses["self_check"] == Status.NOT_STARTED

    _override(ctx, asset, "critical")
    assert _statuses(journey)["code_scans"] == Status.NOT_STARTED


def test_the_projects_that_follow_the_tier_are_announced(ctx):
    _accept(ctx, _submitted(ctx, CRITICAL, asset_name="Shop", project_name="Shop v2"))
    asset = Asset.objects.get(name="Shop")
    Project.objects.create(name="No steps", folder=ctx["domain"], main_asset=asset)
    response = _submitted(ctx, STANDARD, asset=[str(asset.id)])

    preview = ctx["client"].get(
        f"/api/quick-form-responses/{response.id}/accept-preview/"
    )
    affects = {row["target"]: row.get("affects") for row in preview.json()}
    assert affects == {
        "asset.security_tier": "Shop v2",
        "asset.internet_facing": None,
        "asset.project": None,
    }
    stranger = User.objects.create_user(email="stranger@test.local")
    target = get_target("asset.security_tier")
    assert target.affects(asset, stranger) == "…"


def test_step_deliverables(ctx):
    _accept(ctx, _submitted(ctx, CRITICAL, asset_name="Shop", project_name="Shop v2"))
    step = PresetJourneyStep.objects.get(key="design_review")
    asset = Asset.objects.create(name="Diagram", folder=ctx["domain"])
    url = f"/api/journey-steps/{step.id}/deliverables/"
    body = {"model": "assets", "id": str(asset.id)}
    for _ in range(2):
        linked = ctx["client"].put(url, body, format="json")
        assert linked.status_code == 200, linked.content
    (deliverable,) = linked.json()["deliverables"]
    assert linked.json()["status"] == Status.IN_PROGRESS
    assert deliverable["id"] == str(asset.id)
    steps = (
        ctx["client"].get(f"/api/journeys/{step.journey_id}/dashboard/").json()["steps"]
    )
    assert [s["deliverables"] for s in steps if s["id"] == str(step.id)] == [
        [deliverable]
    ]
    unknown = ctx["client"].put(url, {"model": "nope", "id": "x"}, format="json")
    assert unknown.status_code == 404
    removed = ctx["client"].put(url, {**body, "linked": False}, format="json")
    assert removed.json()["deliverables"] == []
    assert Asset.objects.filter(pk=asset.pk).exists()


def _client_with(folder, *codenames):
    """A client whose only role, on `folder`, grants `codenames`."""
    user = User.objects.create_user(email="limited@test.local", is_published=True)
    role = Role.objects.create(name="limited")
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
    )
    assignment.perimeter_folders.add(folder)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


def test_the_main_asset_is_locked_once_the_work_has_started(ctx):
    _accept(ctx, _submitted(ctx, CRITICAL, asset_name="Shop", project_name="Shop v2"))
    project = Project.objects.get(name="Shop v2")
    other = Asset.objects.create(name="Other", folder=ctx["domain"])
    url = f"/api/pmbok/projects/{project.id}/"
    shop = str(project.main_asset_id)

    def move(asset):
        return ctx["client"].patch(url, {"main_asset": asset}, format="json")

    # Nothing after the qualification has started: still free to change.
    project.journeys.get().steps.filter(key="intake").update(status=Status.IN_PROGRESS)
    assert move(str(other.id)).status_code == 200
    assert move(shop).status_code == 200
    project.journeys.get().steps.filter(key="pentest").update(status=Status.IN_PROGRESS)
    for asset in (str(other.id), None):
        refused = move(asset)
        assert refused.status_code == 400
        assert refused.json() == {"main_asset": ["mainAssetLocked"]}
    assert move(shop).status_code == 200

    # Resetting a step keeps what was linked to it.
    step = project.journeys.get().steps.get(key="pentest")
    PresetJourneyStep.objects.filter(pk=step.pk).update(status=Status.NOT_STARTED)
    assert move(str(other.id)).status_code == 200
    assert move(shop).status_code == 200
    report = Asset.objects.create(name="Report", folder=ctx["domain"])
    ProducedObjectLink.record(step, report)
    assert move(str(other.id)).status_code == 400
    report.delete()
    assert move(str(other.id)).status_code == 200
    assert move(shop).status_code == 200
    PresetJourneyStep.objects.filter(pk=step.pk).update(status=Status.IN_PROGRESS)

    # Deleting the application does not hand its work over to the next one.
    Asset.objects.get(pk=shop).delete()
    assert move(str(other.id)).status_code == 400
    response = _submitted(ctx, STANDARD, asset=[str(other.id)])
    _pick_project(response, project)
    refused = _accept(ctx, response)
    assert (refused.status_code, refused.json()["error"]) == (400, "mainAssetLocked")


def test_no_form_is_opened_once_the_asset_of_the_started_work_is_deleted(ctx):
    _accept(ctx, _submitted(ctx, CRITICAL, asset_name="Shop", project_name="Shop v2"))
    project = Project.objects.get(name="Shop v2")
    url = f"/api/pmbok/projects/{project.id}/qualify/"

    def qualify():
        return ctx["client"].put(
            url, {"quick_form": str(ctx["form"].id)}, format="json"
        )

    # Work started, asset still there: it can be assessed again.
    pentest = project.journeys.get().steps.filter(key="pentest")
    pentest.update(status=Status.IN_PROGRESS)
    assert qualify().status_code == 200
    QuickFormResponse.objects.exclude(status="closed").delete()

    Asset.objects.get(name="Shop").delete()
    refused = qualify()
    assert (refused.status_code, refused.json()["error"]) == (400, "mainAssetLocked")
    assert not QuickFormResponse.objects.exclude(status="closed").exists()

    # Nothing started: another asset may take over.
    pentest.update(status=Status.NOT_STARTED)
    assert qualify().status_code == 200


def test_upgrading_a_journey_whose_project_is_deleted_keeps_the_feature_flags(ctx):
    _accept(ctx, _submitted(ctx, CRITICAL, asset_name="Shop", project_name="Shop v2"))
    project = Project.objects.get(name="Shop v2")
    journey = project.journeys.get()
    journey.steps.filter(key="pentest").update(status=Status.DONE)
    project.delete()
    preset = journey.preset
    preset.version += 1
    preset.steps = [
        step for step in preset.steps if step["key"] not in ("pentest", "code_scans")
    ]
    preset.save()
    flags = GlobalSettings.objects.get(name="feature-flags")
    before = dict(flags.value)
    assert before["compliance"] is True

    upgraded = ctx["client"].post(f"/api/journeys/{journey.id}/upgrade/")
    assert upgraded.status_code == 200, upgraded.content
    flags.refresh_from_db()
    journey.refresh_from_db()
    assert flags.value == before
    assert journey.project is None
    assert journey.applied_version == preset.version
    # The work done stays, and nothing is scaffolded in the domain.
    statuses = _statuses(journey)
    assert statuses["pentest"] == Status.DONE
    assert "code_scans" not in statuses
    assert not Perimeter.objects.filter(folder=ctx["domain"]).exists()
    assert (
        ctx["client"].get(f"/api/journeys/{journey.id}/dashboard/").status_code == 200
    )


def _pick_project(response, project):
    answer = response.answers.get(question__urn=f"{APP}:project")
    answer.value = [str(project.id)]
    answer.save()


def test_steps_that_cannot_be_created_leave_the_response_open(ctx, monkeypatch):
    def fail(*args):
        raise RuntimeError

    monkeypatch.setattr("pmbok.security_targets.start_journey", fail)
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    response = _submitted(ctx, STANDARD, asset=[str(asset.id)], project_name="Shop v2")
    refused = _accept(ctx, response)
    assert (refused.status_code, refused.json()["error"]) == (400, "targetError")
    response.refresh_from_db()
    asset.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED
    assert asset.security_tier is None
    assert not asset.tier_changes.exists()
    assert not Project.objects.filter(name="Shop v2").exists()


@pytest.mark.parametrize(
    "reason",
    [
        "projectHasOtherAsset",
        "projectPermissionRequired",
        "presetNotFound",
        "presetNotInstalled",
    ],
)
def test_nothing_is_accepted_when_the_project_cannot_follow(ctx, reason):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(name="Shop v2", folder=ctx["domain"])
    response = _submitted(ctx, STANDARD, asset=[str(asset.id)])
    _pick_project(response, project)
    rights = [
        "view_folder",
        "view_quickformresponse",
        "change_quickformresponse",
        "approve_quickformresponse",
        "view_asset",
        "change_asset",
        "change_project",
        "add_presetjourney",
    ]
    if reason == "projectHasOtherAsset":
        project.main_asset = Asset.objects.create(name="Other", folder=ctx["domain"])
        project.save()
    elif reason == "projectPermissionRequired":
        rights.remove("change_project")
    elif reason == "presetNotFound":
        StoredLibrary.objects.filter(urn=PRESET).delete()
    else:
        Preset.objects.filter(urn=PRESET).delete()
    refused = _accept({"client": _client_with(ctx["domain"], *rights)}, response)
    assert refused.status_code == 400, refused.content
    assert refused.json()["error"] == reason
    asset.refresh_from_db()
    response.refresh_from_db()
    assert asset.security_tier is None
    assert response.status == QuickFormResponse.Status.SUBMITTED


@pytest.mark.parametrize("change", ["deleted", "journey removed"])
def test_what_changed_since_the_plan_leaves_the_response_open(ctx, monkeypatch, change):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(name="Shop v2", folder=ctx["domain"])
    response = _submitted(ctx, STANDARD, asset=[str(asset.id)])
    _pick_project(response, project)

    def plan_then_change(*args):
        items = plan(*args)
        assert all(item["proposal"].ok for item in items)
        if change == "deleted":
            project.delete()
        else:
            monkeypatch.setattr(
                "pmbok.security_targets.may_use_preset", lambda *args: False
            )
        return items

    monkeypatch.setattr("core.quick_form_apply.plan", plan_then_change)
    refused = _accept(ctx, response)
    assert (refused.status_code, refused.json()["error"]) == (400, "targetError")
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED


def test_accepting_fits_an_existing_journey_to_the_new_asset(ctx):
    _accept(ctx, _submitted(ctx, STANDARD, asset_name="Old", project_name="Shop v2"))
    project = Project.objects.get(name="Shop v2")
    journey = project.journeys.get()
    assert _statuses(journey)["pentest"] == Status.NOT_APPLICABLE
    project.main_asset.delete()
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    assert _override(ctx, asset, "critical").status_code == 201
    response = _submitted(ctx, CRITICAL, asset=[str(asset.id)])
    _pick_project(response, project)
    assert _accept(ctx, response).status_code == 200
    assert _statuses(journey)["pentest"] == Status.NOT_STARTED


def test_starting_the_steps_does_not_reveal_a_hidden_asset(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(
        name="Shop v2", folder=ctx["domain"], main_asset=asset
    )
    assert _override(ctx, asset, "standard").status_code == 201
    lead = _client_with(
        Folder.get_root_folder(),
        "view_folder",
        "view_project",
        "view_quickform",
        "change_project",
        "add_presetjourney",
    )
    refused = lead.put(
        f"/api/pmbok/projects/{project.id}/qualify/",
        {"quick_form": str(ctx["form"].id), "start_journey": True},
        format="json",
    )
    assert refused.status_code == 400, refused.content
    assert refused.json()["error"] == "assetTierRequired"
    assert not project.journeys.exists()


def test_rights_are_checked_where_the_project_is_when_accepting(ctx, monkeypatch):
    other = Folder.objects.create(
        name="it",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(name="Shop v2", folder=ctx["domain"])
    response = _submitted(ctx, STANDARD, asset=[str(asset.id)])
    _pick_project(response, project)
    reviewer = _client_with(
        ctx["domain"],
        "view_folder",
        "view_quickformresponse",
        "change_quickformresponse",
        "approve_quickformresponse",
        "view_asset",
        "change_asset",
        "change_project",
        "add_presetjourney",
    )

    def plan_then_move(*args):
        items = plan(*args)
        assert all(item["proposal"].ok for item in items)
        Project.objects.filter(pk=project.pk).update(folder=other)
        return items

    monkeypatch.setattr("core.quick_form_apply.plan", plan_then_move)
    refused = _accept({"client": reviewer}, response)
    assert (refused.status_code, refused.json()["error"]) == (400, "targetError")
    project.refresh_from_db()
    assert project.main_asset is None
    assert not project.journeys.exists()


def test_the_tier_filter_does_not_reveal_a_hidden_asset(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    Project.objects.create(name="Shop v2", folder=ctx["domain"], main_asset=asset)
    assert _override(ctx, asset, "critical").status_code == 201
    asset.refresh_from_db()
    url = f"/api/pmbok/projects/?main_asset__security_tier={asset.security_tier_id}"
    assert ctx["client"].get(url).json()["count"] == 1
    reader = _client_with(ctx["domain"], "view_folder", "view_project")
    assert reader.get("/api/pmbok/projects/").json()["count"] == 1
    assert reader.get(url).json()["count"] == 0


def test_starting_the_steps_leaves_the_installed_preset_alone(ctx):
    _accept(ctx, _submitted(ctx, STANDARD, asset_name="A", project_name="A"))
    Preset.objects.filter(journeys__project__name="A").update(name="Ours")
    _accept(ctx, _submitted(ctx, STANDARD, asset_name="B", project_name="B"))
    assert PresetJourney.objects.get(project__name="B").preset.name == "Ours"


def test_an_open_form_belongs_to_the_project_it_names(ctx):
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    first, second = (
        Project.objects.create(name=name, folder=ctx["domain"], main_asset=asset)
        for name in ("First", "Second")
    )

    def open_response(project):
        url = f"/api/pmbok/projects/{project.id}/security-forms/"
        return ctx["client"].get(url).json()[0]["open_response"]

    _submitted(ctx, STANDARD, asset=[str(asset.id)])
    assert open_response(first) is None

    body = {"quick_form": str(ctx["form"].id)}
    started = ctx["client"].put(
        f"/api/pmbok/projects/{first.id}/qualify/", body, "json"
    )
    response_id = started.json()["redirect"].split("/")[-1]
    assert open_response(first) == response_id
    assert open_response(second) is None
    Project.objects.update(main_asset=None)
    assert open_response(first) == response_id
    assert open_response(second) is None


def test_names_and_progress_are_hidden_from_who_may_not_view_them(ctx):
    response = _submitted(ctx, STANDARD, asset_name="Shop", project_name="Secret")
    _accept(ctx, response)
    project = Project.objects.get(name="Secret")
    journey = project.journeys.get()
    client = _client_with(
        ctx["domain"],
        "view_folder",
        "view_asset",
        "view_quickform",
        "view_quickformresponse",
        "view_presetjourney",
        "view_presetjourneystep",
    )
    content = client.get(f"/api/quick-form-responses/{response.id}/content/").json()
    (shown,) = [a for a in content["applications"] if a["target"] == "asset.project"]
    assert shown["new"] == "…"
    dashboard = client.get(f"/api/journeys/{journey.id}/dashboard/")
    assert dashboard.status_code == 200
    assert "Secret" not in str(dashboard.json()["journey"])

    RoleAssignment.objects.filter(role__name="limited").first().role.permissions.set(
        Permission.objects.filter(codename__in=["view_folder", "view_project"])
    )
    row = client.get(f"/api/pmbok/projects/{project.id}/")
    assert row.status_code == 200
    assert row.json()["security_path"] is None


def test_loading_the_form_installs_the_preset(ctx):
    assert Preset.objects.filter(urn=PRESET).exists()


def test_only_library_admins_may_install_the_preset(ctx):
    """Starting a journey must not bring a library in for who may not load one."""
    Preset.objects.filter(urn=PRESET).delete()
    asset = Asset.objects.create(name="Shop", folder=ctx["domain"])
    project = Project.objects.create(
        name="Shop v2", folder=ctx["domain"], main_asset=asset
    )
    assert _override(ctx, asset, "standard").status_code == 201
    ctx["domain"].create_iam_groups = True
    ctx["domain"].save()
    Folder.create_default_ug_and_ra(ctx["domain"])
    limited = User.objects.create_user(email="domain@test.local", is_published=True)
    UserGroup.objects.get(name="BI-UG-ANA", folder=ctx["domain"]).user_set.add(limited)
    analyst = APIClient()
    analyst.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=limited)[1]}"
    )
    url = f"/api/pmbok/projects/{project.id}/qualify/"
    body = {"quick_form": str(ctx["form"].id), "start_journey": True}
    refused = analyst.put(url, body, "json")
    assert (refused.status_code, refused.json()) == (
        403,
        {"error": "presetNotInstalled"},
    )

    response = _submitted(ctx, STANDARD, asset_name="Other", project_name="Other v2")
    config = next(
        e["config"] for e in ctx["form"].on_accept if e["target"] == "asset.project"
    )
    target = get_target("asset.project")
    assert target.refusal(limited, response, config) == "presetNotInstalled"
    assert not Preset.objects.filter(urn=PRESET).exists()

    assert ctx["client"].put(url, body, "json").status_code == 200
    assert Preset.objects.filter(urn=PRESET).exists()
    # Installed now: the analyst no longer needs anyone.
    assert target.refusal(limited, response, config) == ""
    fresh = Project.objects.create(name="v3", folder=ctx["domain"], main_asset=asset)
    url = f"/api/pmbok/projects/{fresh.id}/qualify/"
    assert analyst.put(url, body, "json").status_code == 200
    assert fresh.journeys.exists()
