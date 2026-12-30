"""Applied control list filters: linked risk scenarios and viewable choices."""

from uuid import uuid4

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    Asset,
    ComplianceAssessment,
    Finding,
    FindingsAssessment,
    Framework,
    RequirementAssessment,
    RequirementNode,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
)
from core.startup import startup
from core.views import AppliedControlFilterSet
from iam.models import Folder, RoleAssignment, User, UserGroup
from resilience.models import AssetAssessment, BusinessImpactAnalysis
from test_fixtures import RISK_MATRIX_JSON_DEFINITION

pytestmark = pytest.mark.django_db


@pytest.fixture
def domain():
    startup(sender=None, **{})
    return Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="filters domain",
        content_type=Folder.ContentType.DOMAIN,
    )


def _token_client(user):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


@pytest.fixture
def client(domain):
    admin = User.objects.create_superuser("admin@control-filters-tests.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    return _token_client(admin)


def _risk_assessment(folder, name):
    matrix = RiskMatrix.objects.create(
        name=f"{name} matrix",
        folder=Folder.get_root_folder(),
        json_definition=RISK_MATRIX_JSON_DEFINITION,
    )
    return RiskAssessment.objects.create(name=name, folder=folder, risk_matrix=matrix)


@pytest.fixture
def scenarios(domain):
    ra = _risk_assessment(domain, "filters ra")
    return (
        RiskScenario.objects.create(risk_assessment=ra, name="S1"),
        RiskScenario.objects.create(risk_assessment=ra, name="S2"),
    )


def _control(domain, name, **kwargs):
    return AppliedControl.objects.create(name=name, folder=domain, **kwargs)


def _names(client, query):
    response = client.get(f"/api/applied-controls/?{query}")
    assert response.status_code == 200, response.content
    return {row["name"] for row in response.json()["results"]}


def test_linked_risk_scenarios_matches_existing_and_additional(
    client, domain, scenarios
):
    s1, s2 = scenarios
    existing = _control(domain, "existing")
    additional = _control(domain, "additional")
    other = _control(domain, "other scenario")
    _control(domain, "unlinked")
    s1.existing_applied_controls.add(existing)
    s1.applied_controls.add(additional)
    s2.applied_controls.add(other)

    assert _names(client, f"linked_risk_scenarios={s1.id}") == {
        "existing",
        "additional",
    }
    assert _names(
        client, f"linked_risk_scenarios={s1.id}&linked_risk_scenarios={s2.id}"
    ) == {"existing", "additional", "other scenario"}


def test_linked_risk_scenarios_lists_a_control_once(client, domain, scenarios):
    s1, s2 = scenarios
    both = _control(domain, "both links")
    s1.existing_applied_controls.add(both)
    s1.applied_controls.add(both)
    s2.applied_controls.add(both)

    response = client.get(
        f"/api/applied-controls/?linked_risk_scenarios={s1.id}"
        f"&linked_risk_scenarios={s2.id}"
    )
    assert response.json()["count"] == 1


def test_linked_risk_assessments_matches_both_link_types_once(
    client, domain, scenarios
):
    s1, s2 = scenarios
    other_ra = _risk_assessment(domain, "other ra")
    other_scenario = RiskScenario.objects.create(risk_assessment=other_ra, name="S3")
    existing = _control(domain, "existing")
    additional = _control(domain, "additional")
    other = _control(domain, "other assessment")
    _control(domain, "unlinked")
    s1.existing_applied_controls.add(existing)
    s2.applied_controls.add(additional, existing)
    other_scenario.applied_controls.add(other, additional)

    def listed(*assessments):
        query = "&".join(f"linked_risk_assessments={ra.id}" for ra in assessments)
        response = client.get(f"/api/applied-controls/?{query}")
        assert response.status_code == 200, response.content
        return sorted(row["name"] for row in response.json()["results"])

    first_ra = s1.risk_assessment
    assert listed(first_ra) == ["additional", "existing"]
    assert listed(first_ra, other_ra) == ["additional", "existing", "other assessment"]
    # The older filter keeps matching additional measures only.
    assert _names(client, f"risk_assessments={first_ra.id}") == {
        "additional",
        "existing",
    }
    s2.applied_controls.remove(existing)
    assert _names(client, f"risk_assessments={first_ra.id}") == {"additional"}
    assert listed(first_ra) == ["additional", "existing"]
    assert listed(_risk_assessment(domain, "no scenario")) == []


def test_business_impact_analysis_lists_the_controls_of_its_assessments(client, domain):
    backup, failover, elsewhere = (
        _control(domain, name) for name in ("backup", "failover", "elsewhere")
    )
    _control(domain, "unlinked")
    matrix = _risk_assessment(domain, "bia").risk_matrix

    def bia(name, *assessments):
        analysis = BusinessImpactAnalysis.objects.create(
            name=name, folder=domain, risk_matrix=matrix
        )
        for index, controls in enumerate(assessments):
            asset = Asset.objects.create(name=f"{name} asset {index}", folder=domain)
            assessment = AssetAssessment.objects.create(
                bia=analysis, asset=asset, folder=domain
            )
            assessment.associated_controls.set(controls)
        return analysis

    # Two assessments share a control: it is still listed once.
    analysis = bia("analysis", [backup], [backup, failover])
    bia("other", [elsewhere])
    empty = bia("empty", [])

    response = client.get(
        f"/api/applied-controls/?business_impact_analyses={analysis.id}"
    )
    assert sorted(row["name"] for row in response.json()["results"]) == [
        "backup",
        "failover",
    ]
    first = analysis.assetassessment_set.get(asset__name="analysis asset 0")
    assert _names(client, f"asset_assessments={first.id}") == {"backup"}

    assert _names(client, f"business_impact_analyses={empty.id}") == set()
    unassigned = empty.assetassessment_set.get()
    assert _names(client, f"asset_assessments={unassigned.id}") == set()


@pytest.fixture
def hidden_link(domain):
    """A reader of one domain, and a control there linked to a scenario, an audit,
    a findings assessment and an asset assessment in that domain and in one they cannot view."""

    def iam_domain(name):
        folder = Folder.objects.create(
            parent_folder=Folder.get_root_folder(),
            name=name,
            content_type=Folder.ContentType.DOMAIN,
            create_iam_groups=True,
        )
        Folder.create_default_ug_and_ra(folder)
        return folder

    visible_domain = iam_domain("visible domain")
    hidden_domain = iam_domain("hidden domain")
    root = Folder.get_root_folder()
    framework = Framework.objects.create(
        name="filters fw", urn="urn:test:control-filters:fw", folder=root
    )
    requirement = RequirementNode.objects.create(
        framework=framework,
        urn="urn:test:control-filters:req",
        assessable=True,
        folder=root,
    )
    control = _control(visible_domain, "shared control")

    def linked_objects(folder, name):
        scenario = RiskScenario.objects.create(
            risk_assessment=_risk_assessment(folder, f"{name} ra"), name=name
        )
        scenario.applied_controls.add(control)
        scenario.existing_applied_controls.add(control)
        audit = ComplianceAssessment.objects.create(
            name=f"{name} audit", framework=framework, folder=folder
        )
        RequirementAssessment.objects.create(
            compliance_assessment=audit, requirement=requirement, folder=folder
        ).applied_controls.add(control)
        findings = FindingsAssessment.objects.create(
            name=f"{name} findings", folder=folder
        )
        Finding.objects.create(
            findings_assessment=findings, folder=folder, name=f"{name} finding"
        ).applied_controls.add(control)
        asset_assessment = AssetAssessment.objects.create(
            bia=BusinessImpactAnalysis.objects.create(
                name=f"{name} bia",
                folder=folder,
                risk_matrix=scenario.risk_assessment.risk_matrix,
            ),
            asset=Asset.objects.create(name=f"{name} asset", folder=folder),
            folder=folder,
        )
        asset_assessment.associated_controls.add(control)
        return {
            "linked_risk_scenarios": scenario.id,
            "risk_scenarios": scenario.id,
            "risk_scenarios_e": scenario.id,
            "risk_assessments": scenario.risk_assessment_id,
            "linked_risk_assessments": scenario.risk_assessment_id,
            "compliance_assessments": audit.id,
            "findings_assessments": findings.id,
            "asset_assessments": asset_assessment.id,
            "business_impact_analyses": asset_assessment.bia_id,
        }

    seen = linked_objects(visible_domain, "seen")
    unseen = linked_objects(hidden_domain, "unseen")

    reader = User.objects.create_user("reader@control-filters-tests.com")
    UserGroup.objects.get(name="BI-UG-AUD", folder=visible_domain).user_set.add(reader)
    return _token_client(reader), seen, unseen


@pytest.mark.parametrize(
    "param",
    [
        "linked_risk_scenarios",
        "risk_scenarios",
        "risk_scenarios_e",
        "risk_assessments",
        "linked_risk_assessments",
        "compliance_assessments",
        "findings_assessments",
        "asset_assessments",
        "business_impact_analyses",
    ],
)
def test_filters_reject_objects_the_user_cannot_view(hidden_link, param):
    reader_client, seen, unseen = hidden_link

    assert _names(reader_client, f"{param}={seen[param]}") == {"shared control"}
    # A hidden object is refused exactly like one that does not exist.
    hidden = reader_client.get(f"/api/applied-controls/?{param}={unseen[param]}")
    unknown = reader_client.get(f"/api/applied-controls/?{param}={uuid4()}")
    assert hidden.status_code == unknown.status_code == 400
    assert set(hidden.json()) == set(unknown.json()) == {param}


def test_business_impact_analysis_leaves_out_hidden_assessments(hidden_link):
    reader_client, seen, unseen = hidden_link
    visible = AssetAssessment.objects.get(id=seen["asset_assessments"])
    hidden = AssetAssessment.objects.get(id=unseen["asset_assessments"])
    hidden.bia = visible.bia
    hidden.save()
    linked = _control(visible.folder, "control of the hidden assessment")
    hidden.associated_controls.add(linked)

    query = f"business_impact_analyses={visible.bia_id}"
    assert _names(reader_client, query) == {"shared control"}

    visible.associated_controls.add(linked)
    assert _names(reader_client, query) == {"shared control", linked.name}


def test_unused_filters_do_not_scope_their_choices(hidden_link, monkeypatch):
    """Working out what a user can view costs queries: a list request pays for
    it only for the scoped filters it uses."""
    reader_client, seen, _ = hidden_link
    original = RoleAssignment.get_viewable_object_ids
    asked = []

    def spy(user, model, *args, **kwargs):
        asked.append(model)
        return original(user, model, *args, **kwargs)

    monkeypatch.setattr(RoleAssignment, "get_viewable_object_ids", spy)
    scoped_models = set(AppliedControlFilterSet.VIEWABLE_CHOICES.values())

    assert reader_client.get("/api/applied-controls/").status_code == 200
    assert scoped_models.isdisjoint(asked)

    asked.clear()
    _names(reader_client, f"risk_scenarios={seen['risk_scenarios']}")
    assert (set(asked) & scoped_models) == {RiskScenario}
