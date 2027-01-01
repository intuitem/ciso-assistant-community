import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    Asset,
    ComplianceAssessment,
    Framework,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
)
from core.startup import startup
from core.views import (
    AppliedControlViewSet,
    AssetViewSet,
    ComplianceAssessmentViewSet,
    FindingViewSet,
    FindingsAssessmentViewSet,
    RiskAssessmentViewSet,
    RiskScenarioViewSet,
)
from iam.models import Folder, Role, RoleAssignment, User

URL = "/api/risk-scenarios/"


@pytest.fixture
def setup(db):
    startup(sender=None, **{})
    root = Folder.get_root_folder()
    matrix = RiskMatrix.objects.create(name="M", folder=root, json_definition={})
    owners = [User.objects.create_user(f"o{i}@example.com").actor for i in range(2)]
    scenarios = {}
    for domain, rows in {
        "Alpha": [("open", owners), ("open", owners[:1]), ("accept", [])],
        "Beta": [("mitigate", owners[1:])],
    }.items():
        folder = Folder.objects.create(
            name=domain, content_type=Folder.ContentType.DOMAIN, parent_folder=root
        )
        perimeter = Perimeter.objects.create(name="P", folder=folder)
        assessment = RiskAssessment.objects.create(
            name=domain, perimeter=perimeter, folder=folder, risk_matrix=matrix
        )
        for i, (treatment, actors) in enumerate(rows):
            scenario = RiskScenario.objects.create(
                name=f"{domain}{i}", risk_assessment=assessment, treatment=treatment
            )
            scenario.owner.set(actors)
            scenarios[scenario.name] = scenario

    reader = User.objects.create_user("reader@example.com")
    role = Role.objects.create(name="scenario reader")
    role.permissions.set(
        Permission.objects.filter(
            codename__in=["view_riskscenario", "view_riskassessment", "view_folder"]
        )
    )
    assignment = RoleAssignment.objects.create(
        user=reader, role=role, folder=root, is_recursive=True
    )
    assignment.perimeter_folders.add(root)
    admin = User.objects.create_superuser("boss@example.com", is_published=True)
    return admin, reader, owners


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _groups(client, **params):
    response = client.get(f"{URL}group_counts/", params)
    assert response.status_code == 200, response.content
    return response.json()["results"]


def _names(client, **params):
    response = client.get(URL, params)
    assert response.status_code == 200, response.content
    return {row["name"] for row in response.json()["results"]}


def test_groups_nest_and_match_their_rows(setup):
    admin, _, _ = setup
    client = _client(admin)
    domains = _groups(client, group_by="folder")
    assert [(g["label"], g["count"]) for g in domains] == [("Alpha", 3), ("Beta", 1)]

    alpha = domains[0]["value"]
    nested = _groups(client, group_by="treatment", group_folder=alpha)
    assert [(g["value"], g["count"]) for g in nested] == [("open", 2), ("accept", 1)]
    assert _names(client, group_folder=alpha, group_treatment="open") == {
        "Alpha0",
        "Alpha1",
    }


def test_locked_assessments_are_flagged(setup):
    admin, _, _ = setup
    RiskAssessment.objects.filter(name="Beta").update(is_locked=True)
    groups = _groups(_client(admin), group_by="risk_assessment")
    assert [(g["label"], g["locked"]) for g in groups] == [
        ("Alpha - 1.0", False),
        ("Beta - 1.0", True),
    ]
    assert not any(g.get("locked") for g in _groups(_client(admin), group_by="owner"))


def test_assessments_group_by_locked(setup):
    admin, _, _ = setup
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="F", folder=root)
    perimeter = Perimeter.objects.create(name="Q", folder=root)
    for name, locked in [("A", True), ("B", False), ("C", False)]:
        ComplianceAssessment.objects.create(
            name=name,
            framework=framework,
            perimeter=perimeter,
            folder=root,
            is_locked=locked,
        )
    client = _client(admin)
    url = "/api/compliance-assessments/"
    response = client.get(f"{url}group_counts/", {"group_by": "is_locked"})
    assert [
        (g["value"], g["label"], g["count"], g["locked"])
        for g in response.json()["results"]
    ] == [("True", "yes", 1, True), ("False", "no", 2, False)]
    listed = client.get(url, {"group_is_locked": "False"})
    assert listed.status_code == 200, listed.content
    rows = listed.json()["results"]
    assert {row["name"] for row in rows} == {"B", "C"}


@pytest.mark.parametrize("filtered", [False, True])
def test_every_owner_group_counts_the_rows_it_lists(setup, filtered):
    admin, _, owners = setup
    client = _client(admin)
    filters = {"owner": str(owners[0].id)} if filtered else {}
    groups = _groups(client, group_by="owner", **filters)
    assert [g["count"] for g in groups] == ([2, 1] if filtered else [2, 2, 1])
    for group in groups:
        rows = _names(client, group_owner=group["value"], **filters)
        assert len(rows) == group["count"]


def test_owners_the_reader_cannot_view_share_one_unnamed_group(setup):
    _, reader, owners = setup
    client = _client(reader)
    groups = _groups(client, group_by="owner")
    assert groups == [
        {"value": "hidden", "label": None, "count": 3},
        {"value": "", "label": "--", "count": 1},
    ]
    assert _names(client, group_owner="hidden") == {"Alpha0", "Alpha1", "Beta0"}
    assert _names(client, group_owner=str(owners[0].id)) == set()


@pytest.mark.parametrize(
    "path", ["group_counts/?group_by=name", "group_counts/", "?group_folder=nope"]
)
def test_bad_parameters_are_rejected(setup, path):
    admin, _, _ = setup
    assert _client(admin).get(f"{URL}{path}").status_code == 400


@pytest.mark.parametrize(
    "basename, viewset",
    [
        ("applied-controls", AppliedControlViewSet),
        ("assets", AssetViewSet),
        ("compliance-assessments", ComplianceAssessmentViewSet),
        ("findings", FindingViewSet),
        ("findings-assessments", FindingsAssessmentViewSet),
        ("risk-assessments", RiskAssessmentViewSet),
        ("risk-scenarios", RiskScenarioViewSet),
    ],
)
def test_every_declared_field_can_be_grouped(setup, basename, viewset):
    admin, _, _ = setup
    url = reverse(f"{basename}-group-counts")
    for name in viewset.group_by_fields:
        response = _client(admin).get(url, {"group_by": name})
        assert response.status_code == 200, (name, response.content)


def test_number_choices_are_named(setup):
    admin, _, _ = setup
    root = Folder.get_root_folder()
    AppliedControl.objects.create(name="C1", folder=root, priority=1)
    AppliedControl.objects.create(name="C2", folder=root)
    client = _client(admin)
    response = client.get(
        "/api/applied-controls/group_counts/", {"group_by": "priority"}
    )
    assert response.json()["results"] == [
        {"value": 1, "label": "P1", "count": 1},
        {"value": "", "label": "--", "count": 1},
    ]
    rows = client.get("/api/applied-controls/", {"group_priority": 1}).json()
    assert [row["name"] for row in rows["results"]] == ["C1"]
    rows = client.get("/api/applied-controls/", {"group_priority": ""}).json()
    assert [row["name"] for row in rows["results"]] == ["C2"]
    bad = client.get("/api/applied-controls/", {"group_priority": "high"})
    assert bad.status_code == 400


def test_text_choices_send_their_display_name(setup):
    admin, _, _ = setup
    Asset.objects.create(name="A1", folder=Folder.get_root_folder(), type="PR")
    response = _client(admin).get("/api/assets/group_counts/", {"group_by": "type"})
    assert response.json()["results"] == [
        {"value": "PR", "label": "Primary", "count": 1}
    ]
