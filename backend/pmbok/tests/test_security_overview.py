"""The "Project security" overview: every figure matches the project list it opens, and
none tells a reader about something they may not view."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from core.models import (
    Asset,
    ComplianceAssessment,
    FilteringLabel,
    Finding,
    FindingsAssessment,
    Framework,
    PresetJourney,
    PresetJourneyStep,
    ProducedObjectLink,
    RequirementAssessment,
    RequirementAssignment,
    RequirementNode,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    Terminology,
    ValidationFlow,
)
from core.tests.test_approval_guards import make_domain
from core.tests.test_go_live_approvals import limited, tier
from django.db import connection
from django.test.utils import CaptureQueriesContext
from iam.models import Folder

from pmbok import security_status
from pmbok.models import Project
from pmbok.security_status import SITUATIONS
from pmbok.security_status import _situations as situations_of

pytestmark = pytest.mark.django_db
Status = PresetJourneyStep.Status
LIST = "/api/pmbok/projects/"
VIEWS = [
    f"view_{model}"
    for model in ("folder", "project", "asset", "presetjourney", "validationflow")
]


def term(path, name):
    return Terminology.objects.get_or_create(field_path=path, name=name)[0]


def make(w, name, tier_name=None, stage=None, steps=None, flow=None, **project):
    """A project in domain D1; `steps` are statuses, the last one the go-live gate."""
    asset = None
    if tier_name:
        asset = Asset.objects.create(
            name=f"{name} asset",
            folder=project.pop("asset_folder", w.d),
            security_tier=None if tier_name == "none" else tier(tier_name),
            lifecycle_stage=stage
            and term(Terminology.FieldPath.ASSET_LIFECYCLE_STAGE, stage),
        )
    created = Project.objects.create(
        name=name, main_asset=asset, **{"folder": w.d, **project}
    )
    if steps:
        journey = PresetJourney.objects.create(
            name=name, folder=created.folder, project=created
        )
        request = flow and ValidationFlow.objects.create(
            folder=w.d, requester=w.boss, approver=w.boss, status=flow
        )
        for order, status in enumerate(steps):
            is_gate = order == len(steps) - 1
            PresetJourneyStep.objects.create(
                journey=journey,
                key=str(order),
                order=order,
                title=str(order),
                status=status,
                kind="gate" if is_gate else "activity",
                validation_flow=request if is_gate else None,
            )
    return created


@pytest.fixture
def w(db):
    w = SimpleNamespace()
    w.d, w.d2 = make_domain("D1"), make_domain("D2")
    w.boss, w.boss_c = limited("boss", Folder.get_root_folder(), *VIEWS)
    done, open_ = Status.DONE, Status.NOT_STARTED
    make(w, "no asset")
    make(w, "no tier", "none", "active")
    make(w, "not started", "standard", "active")
    make(w, "never asked", "critical", "active")
    make(w, "planned", "critical", "planned", [done, open_])
    make(w, "gap", "important", "phasing_out", [done, open_])
    make(
        w, "waiting", "critical", "active", [done, Status.IN_PROGRESS], flow="submitted"
    )
    make(
        w, "refused", "critical", "active", [done, Status.IN_PROGRESS], flow="rejected"
    )
    make(w, "approved", "critical", "active", [done, done], flow="accepted")
    make(w, "skipped", "critical", "active", [done, Status.SKIPPED])
    make(w, "no gate", "critical", "active", [done, Status.NOT_APPLICABLE])
    make(w, "own tier", "home made", "active", [done, open_])
    make(w, "elsewhere", "critical", "active", folder=w.d2, asset_folder=w.d2)
    make(w, "hidden asset", "critical", "active", [done, open_], asset_folder=w.d2)
    # Out of scope, whatever their security.
    make(w, "program", "critical", "active", kind=Project.Kind.PROGRAM)
    for name in ("closed", "cancelled"):
        status = term(Terminology.FieldPath.PROJECT_STATUS, name)
        make(w, name, "critical", "active", status=status)
    status = term(Terminology.FieldPath.PROJECT_STATUS, "on_hold")
    make(w, "on hold", "standard", "planned", status=status)
    return w


def rows(client, **params):
    response = client.get(
        "/api/pmbok/projects/security-situations/", {"limit": 100, **params}
    )
    assert response.status_code == 200, response.content
    return response.json()["results"]


def overview(client):
    res = client.get(f"{LIST}security-overview/")
    assert res.status_code == 200, res.content
    return res.json()


def names(client, **query):
    res = client.get(LIST, query)
    assert res.status_code == 200, res.content
    return {row["name"] for row in res.json()["results"]}


def assert_figures_match_lists(client):
    """Follow the link of every figure, as the page builds it."""
    data = overview(client)
    for status, count in data["counts"].items():
        assert len(names(client, security_status=status)) == count, status
    for domain in data["domains"]:
        for key, count in domain["counts"].items():
            query = (
                {"security_status": key}
                if key in data["counts"]
                else {"security_status": "open", "main_asset__security_tier": key}
            )
            assert len(names(client, folder=domain["id"], **query)) == count, key
    for key, counts in data["progress"].items():
        for status, count in counts.items():
            query = {"security_status": status, "main_asset__security_tier": key}
            assert len(names(client, **query)) == count, (key, status)
    everything = rows(client)
    assert len(everything) == data["counts"]["open"]
    for situation in SITUATIONS:
        listed = names(client, security_status=situation)
        assert {
            row["name"] for row in everything if row["situation"] == situation
        } == listed
        filtered = rows(client, security_status=situation)
        assert {row["name"] for row in filtered} == listed
    total = sum(sum(d["counts"].values()) for d in data["domains"])
    assert total == data["counts"]["open"]
    return data


def test_every_figure_matches_its_list(w):
    data = assert_figures_match_lists(w.boss_c)
    assert data["counts"] == {
        "act_now": 7,
        "to_decide": 2,
        "at_risk": 0,
        "on_track": 6,
        "open": 15,
        "not_qualified": 2,
        "not_started": 4,
        "in_progress": 5,
        "waiting": 1,
        "done": 3,
        "live_without_sign_off": 7,
        "tier_not_visible": 0,
    }
    assert names(w.boss_c, security_status="live_without_sign_off") == {
        "never asked",
        "elsewhere",
        "gap",
        "waiting",
        "refused",
        "own tier",
        "hidden asset",
    }
    assert names(w.boss_c, security_status=["waiting", "not_qualified"]) == {
        "waiting",
        "no asset",
        "no tier",
    }
    assert names(w.boss_c, security_status="nonsense") == set()


def test_a_reader_of_one_domain_learns_nothing_about_the_other(w):
    _, client = limited("lead", w.d, *VIEWS)
    data = assert_figures_match_lists(client)
    assert (data["counts"]["open"], data["counts"]["tier_not_visible"]) == (14, 1)
    assert [d["name"] for d in data["domains"]] == ["D1"]
    assert names(client, security_status="tier_not_visible") == {"hidden asset"}
    for status in set(data["counts"]) - {"open", "tier_not_visible"}:
        assert "hidden asset" not in names(client, security_status=status), status
    (row,) = [
        r for r in client.get(LIST).json()["results"] if r["name"] == "hidden asset"
    ]
    assert row["main_asset_name"] == row["main_asset_lifecycle"] == {}


def test_without_the_right_to_view_assets(w):
    _, client = limited(
        "lead", w.d, "view_folder", "view_project", "view_presetjourney"
    )
    counts = assert_figures_match_lists(client)["counts"]
    # The one project without an asset is the only one known not to be qualified.
    assert counts == dict.fromkeys(counts, 0) | {
        "to_decide": 1,
        "open": 14,
        "not_qualified": 1,
        "tier_not_visible": 13,
    }


def test_without_the_right_to_view_journeys(w):
    _, client = limited("lead", w.d, "view_folder", "view_project", "view_asset")
    data = assert_figures_match_lists(client)
    # Not even "not started": it would be a guess.
    for status in ("not_started", "in_progress", "waiting", "done"):
        assert data["counts"][status] == 0
    assert data["counts"]["live_without_sign_off"] == 0
    assert data["counts"]["not_qualified"] == 2
    assert all(row["sign_off"] is None for row in client.get(LIST).json()["results"])


def test_a_hidden_journey_is_not_reported_as_missing(w):
    project = Project.objects.get(name="gap")
    project.journeys.update(folder=w.d2)
    _, client = limited("lead", w.d, *VIEWS)
    data = assert_figures_match_lists(client)
    for status in ("not_started", "in_progress", "live_without_sign_off"):
        assert "gap" not in names(client, security_status=status)
    assert "gap" in names(client, security_status="open")
    assert data["counts"]["open"] == 14


def row_of(client, name):
    return next(row for row in rows(client) if row["name"] == name)


def test_a_hidden_request_only_shows_that_it_waits(w):
    readable = [codename for codename in VIEWS if codename != "view_validationflow"]
    _, client = limited("lead", w.d, *readable)
    assert assert_figures_match_lists(client)["counts"]["waiting"] == 1
    assert row_of(client, "waiting")["next"] == {
        "kind": "approval",
        "status": "submitted",
    }
    _, client = limited("viewer", w.d, *VIEWS)
    row = row_of(client, "waiting")
    assert row["next"]["approvers"] == [str(w.boss)]
    assert row["next"]["since"]
    assert [reason["code"] for reason in row["reasons"]] == [
        "live_without_sign_off",
        "approval_waiting",
    ]


def test_what_each_situation_says(w):
    today = date.today()
    codes = {
        row["name"]: (row["situation"], [r["code"] for r in row["reasons"]])
        for row in rows(w.boss_c)
    }
    assert codes["no asset"] == codes["no tier"] == ("to_decide", ["not_qualified"])
    assert codes["never asked"] == ("act_now", ["live_without_sign_off"])
    assert codes["approved"] == ("on_track", ["all_steps_done"])
    assert codes["on hold"] == ("on_track", ["not_started"])
    assert codes["planned"] == ("on_track", ["left"])

    due = Project.objects.filter(name__in=["planned", "on hold", "approved"])
    due.update(eta=today + timedelta(days=30))
    assert row_of(w.boss_c, "planned")["reasons"] == [
        {"code": "due", "days": 30},
        {"code": "left", "count": 1},
    ]
    assert row_of(w.boss_c, "on hold")["situation"] == "at_risk"
    assert row_of(w.boss_c, "approved")["situation"] == "on_track"
    assert_figures_match_lists(w.boss_c)
    due.update(eta=today - timedelta(days=2))
    assert row_of(w.boss_c, "planned")["reasons"][0] == {"code": "due", "days": -2}
    due.update(eta=today + timedelta(days=31))
    assert row_of(w.boss_c, "planned")["situation"] == "on_track"


def test_the_most_urgent_come_first(w):
    order = [row["situation"] for row in rows(w.boss_c)]
    assert order == sorted(order, key=SITUATIONS.index)
    # Without a tier, last of its situation however short the list.
    make(w, "zz unknown")
    steps = [Status.DONE, Status.IN_PROGRESS]
    make(w, "zz waiting", "standard", "planned", steps, flow="submitted")
    listed = [row["name"] for row in rows(w.boss_c, search="zz")]
    assert listed == ["zz waiting", "zz unknown"]


def test_steps_all_not_applicable_are_done(w):
    make(w, "spared", "standard", "active", [Status.NOT_APPLICABLE] * 2)
    assert row_of(w.boss_c, "spared")["reasons"] == [{"code": "all_steps_done"}]
    assert "spared" in names(w.boss_c, security_status="done")
    assert "spared" not in names(w.boss_c, security_status="not_started")
    assert_figures_match_lists(w.boss_c)


def test_search_filters_and_pages(w):
    everything = [row["name"] for row in rows(w.boss_c)]
    url = "/api/pmbok/projects/security-situations/"
    first = w.boss_c.get(url, {"limit": 4}).json()
    second = w.boss_c.get(url, {"limit": 4, "offset": 4}).json()
    assert first["count"] == second["count"] == len(everything) == 15
    paged = [row["name"] for page in (first, second) for row in page["results"]]
    assert paged == everything[:8]
    assert [row["name"] for row in rows(w.boss_c, search="never asked")] == [
        "never asked"
    ]
    assert {row["folder"]["id"] for row in rows(w.boss_c, folder=str(w.d2.pk))} == {
        str(w.d2.pk)
    }
    # A project with both labels is listed once.
    labels = [FilteringLabel.objects.create(label=label, folder=w.d) for label in "ab"]
    Project.objects.get(name="planned").filtering_labels.set(labels)
    chosen = rows(w.boss_c, filtering_labels=[str(label.pk) for label in labels])
    assert [row["name"] for row in chosen] == ["planned"]


WORK = ("findingsassessment", "finding", "riskassessment", "riskscenario") + (
    "complianceassessment",
    "requirementassessment",
)


def link(project, target, done=True):
    step = project.journeys.get().steps.order_by("order").first()
    PresetJourneyStep.objects.filter(pk=step.pk).update(
        status=Status.DONE if done else Status.IN_PROGRESS
    )
    ProducedObjectLink.record(step, target)


def test_open_issues(w):
    project = Project.objects.get(name="approved")
    assert row_of(w.boss_c, "approved")["issues"]["assessed"] is False
    client = limited("full", w.d, *VIEWS, *(f"view_{model}" for model in WORK))[1]

    pentest = FindingsAssessment.objects.create(name="Pentest", folder=w.d)
    link(project, pentest, done=False)
    assert row_of(client, "approved")["issues"]["assessed"] is False
    link(project, pentest)
    row = row_of(client, "approved")
    assert (row["issues"]["assessed"], row["issues"]["findings"]) == (True, 0)
    for severity, status in ((4, "identified"), (3, "resolved"), (2, "identified")):
        Finding.objects.create(
            name="F",
            findings_assessment=pentest,
            folder=w.d,
            severity=severity,
            status=status,
        )
    matrix = RiskMatrix.objects.create(name="M", folder=w.d, json_definition={})
    risks = RiskAssessment.objects.create(name="R", folder=w.d, risk_matrix=matrix)
    link(project, risks)
    scenarios = [
        RiskScenario.objects.create(name=f"S{i}", risk_assessment=risks)
        for i in range(3)
    ]
    for scenario, level, treatment in zip(
        scenarios, (3, 3, 1), ("open", "accept", "open")
    ):
        RiskScenario.objects.filter(pk=scenario.pk).update(
            current_level=level, treatment=treatment
        )
    assert row_of(client, "approved")["issues"] == {
        "findings": 1,
        "risks": 0,
        "assessed": True,
        "no_tolerance": True,
    }
    RiskAssessment.objects.filter(pk=risks.pk).update(risk_tolerance=2)
    row = row_of(client, "approved")
    assert (row["issues"]["findings"], row["issues"]["risks"]) == (1, 1)
    assert (row["situation"], row["reasons"]) == (
        "act_now",
        [{"code": "live_with_issues"}],
    )
    assert row["next"] == {"kind": "issues"}
    assert "approved" in names(client, security_status="act_now")
    assert_figures_match_lists(client)

    # Who may not view that work is not told about it, nor by the filter.
    _, client = limited("lead", w.d, *VIEWS)
    row = row_of(client, "approved")
    assert (row["situation"], row["issues"]["assessed"]) == ("on_track", False)
    assert "approved" not in names(client, security_status="act_now")
    # Seeing the assessments without what they hold tells nothing either.
    partial = [f"view_{m}" for m in ("findingsassessment", "riskassessment")]
    _, client = limited("partial", w.d, *VIEWS, *partial)
    assert row_of(client, "approved")["issues"]["findings"] == 0


def audit(w, name, results, folder=None):
    framework = Framework.objects.create(name=name, folder=Folder.get_root_folder())
    created = ComplianceAssessment.objects.create(
        name=name, framework=framework, folder=folder or w.d
    )
    for i, result in enumerate(results):
        node = RequirementNode.objects.create(
            framework=framework,
            urn=f"urn:test:{name}:{i}",
            assessable=True,
            folder=Folder.get_root_folder(),
        )
        RequirementAssessment.objects.create(
            compliance_assessment=created,
            requirement=node,
            folder=created.folder,
            result=result,
        )
    return created


def test_an_audit_with_nothing_to_count_is_not_a_missing_one(w):
    project = Project.objects.get(name="approved")
    codenames = [*VIEWS, *(f"view_{model}" for model in WORK)]
    full = "view_compliance_assessment_full"
    _, client = limited("full", w.d, *codenames, full)
    fewer = [name for name in codenames if name != "view_requirementassessment"]
    _, partial = limited("partial", w.d, *fewer, full)
    respondent = limited("respondent", w.d, *codenames)[1]
    # The same, whether or not there is one they may not open.
    unknown = {"applicable": 0, "percent": None, "audits": []}
    assert row_of(respondent, "approved")["compliance"] == unknown

    for name, reader, results, groups in (
        ("not applicable", client, ["not_applicable"], None),
        ("other group", client, ["compliant"], ["elsewhere"]),
        ("empty", client, [], None),
        ("out of sight", partial, ["compliant"], None),
    ):
        about = audit(w, name, results)
        about.selected_implementation_groups = groups
        about.save()
        about.assets.add(project.main_asset)
        assert row_of(reader, "approved")["compliance"] == {
            "applicable": 0,
            "percent": None,
            "audits": [str(about.pk)],
        }
        assert row_of(respondent, "approved")["compliance"] == unknown
        about.delete()
    assert row_of(client, "approved")["compliance"] is None


def test_compliance(w):
    project = Project.objects.get(name="approved")
    codenames = [*VIEWS, *(f"view_{model}" for model in WORK)]
    respondent, respondent_c = limited("respondent", w.d, *codenames)
    client = limited("full", w.d, *codenames, "view_compliance_assessment_full")[1]
    assert row_of(client, "approved")["compliance"] is None

    fresh = audit(w, "fresh", ["not_assessed"])
    link(project, fresh)
    assert row_of(client, "approved")["compliance"] == {
        "applicable": 1,
        "percent": None,
        "audits": [str(fresh.pk)],
    }
    about = audit(
        w,
        "about",
        ["compliant", "compliant", "non_compliant", "not_applicable"],
    )
    about.assets.add(project.main_asset)
    # Three requirements of four apply here, plus the one nobody looked at.
    assert row_of(client, "approved")["compliance"]["percent"] == 50
    hidden = audit(w, "hidden", ["non_compliant"] * 5, folder=w.d2)
    hidden.assets.add(project.main_asset)
    row = row_of(client, "approved")
    assert row["compliance"]["percent"] == 50
    assert str(hidden.pk) not in row["compliance"]["audits"]
    ComplianceAssessment.objects.filter(pk=fresh.pk).update(status="deprecated")
    assert row_of(client, "approved")["compliance"]["percent"] == 66
    # Nor may who only answers the audit learn its results from here.
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=about, folder=w.d
    )
    assignment.actor.add(respondent.actor)
    assignment.requirement_assessments.set(about.requirement_assessments.all())
    seen = respondent_c.get("/api/compliance-assessments/").json()["results"]
    assert [row["id"] for row in seen] == [str(about.pk)]
    assert row_of(respondent_c, "approved")["compliance"] == {
        "applicable": 0,
        "percent": None,
        "audits": [],
    }


def test_a_domain_the_reader_may_not_view_is_not_named(w):
    _, client = limited("lead", w.d, "view_project", "view_asset")
    data = overview(client)
    assert [(d["id"], d["name"]) for d in data["domains"]] == [(None, None)]


def test_the_sign_off_column(w):
    rows = {r["name"]: r for r in w.boss_c.get(LIST).json()["results"]}
    assert {
        name: row["sign_off"] and row["sign_off"]["status"]
        for name, row in rows.items()
        if name in ("gap", "waiting", "refused", "approved", "skipped", "no gate")
    } == {
        "gap": "not_requested",
        "waiting": "submitted",
        "refused": "rejected",
        "approved": "accepted",
        "skipped": "skipped",
        "no gate": None,
    }
    assert rows["never asked"]["sign_off"] is None


def test_the_latest_journey_counts(w):
    project = Project.objects.get(name="approved")
    newer = PresetJourney.objects.create(name="again", folder=w.d, project=project)
    PresetJourneyStep.objects.create(
        journey=newer, key="gate", order=0, title="Gate", kind="gate"
    )
    assert "approved" in names(w.boss_c, security_status="not_started")
    assert "approved" in names(w.boss_c, security_status="live_without_sign_off")
    assert_figures_match_lists(w.boss_c)


def test_the_sign_offs_cost_the_same_whatever_the_number_of_projects(w):
    def cost(url):
        with CaptureQueriesContext(connection) as queries:
            assert w.boss_c.get(url).status_code == 200
        # Other columns of the list still cost a query per project.
        return sum(
            table in query["sql"]
            for query in queries
            for table in ("core_presetjourney", "core_validation", "core_flowevent")
        )

    urls = (LIST, f"{LIST}security-overview/")
    before = [cost(url) for url in urls]
    for i in range(4):
        steps = [Status.DONE, Status.IN_PROGRESS]
        make(w, f"more {i}", "critical", "active", steps, flow="submitted")
    assert [cost(url) for url in urls] == before


@pytest.mark.parametrize(
    "statuses",
    [
        ["open"],
        ["waiting", "not_qualified"],
        ["act_now", "to_decide"],
        ["act_now", "not_qualified"],
        ["on_track", "nonsense"],
        ["nonsense"],
    ],
)
def test_both_lists_keep_the_same_projects(w, statuses, monkeypatch):
    calls = []
    monkeypatch.setattr(
        security_status,
        "_situations",
        lambda *args: calls.append(args) or situations_of(*args),
    )
    table = {row["name"] for row in rows(w.boss_c, security_status=statuses)}
    # Judging every project is the slow part: once per request.
    assert len(calls) == 1
    assert table == names(w.boss_c, security_status=statuses)
