"""Duplicating into another domain only copies what the requester can view."""

import pytest
from rest_framework.test import APIClient

from core.apps import startup
from core.models import (
    AppliedControl,
    Asset,
    Evidence,
    OrganisationObjective,
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    Threat,
)
from core.utils import UserGroupCodename
from iam.models import Folder, User, UserGroup


@pytest.fixture
def domains(db):
    """Source and target domains the analyst works in, and one they cannot see."""
    startup(sender=None)
    root = Folder.get_root_folder()
    folders = [
        Folder.objects.create(
            name=name,
            content_type=Folder.ContentType.DOMAIN,
            parent_folder=root,
            create_iam_groups=True,
        )
        for name in ("source", "target", "hidden")
    ]
    for folder in folders:
        Folder.create_default_ug_and_ra(folder)
    return folders


@pytest.fixture
def analyst_client(domains):
    analyst = User.objects.create_user(email="analyst@duplicate-tests.com")
    for domain in domains[:2]:
        UserGroup.objects.get(
            name=str(UserGroupCodename.ANALYST), folder=domain
        ).user_set.add(analyst)
    client = APIClient()
    client.force_authenticate(analyst)
    return client


def names(manager):
    return set(manager.values_list("name", flat=True))


def test_control_copy_leaves_out_hidden_evidences(domains, analyst_client):
    source, target, hidden = domains
    control = AppliedControl.objects.create(name="control", folder=source)
    control.evidences.set(
        [
            Evidence.objects.create(name="visible evidence", folder=source),
            Evidence.objects.create(name="secret evidence", folder=hidden),
            Evidence.objects.create(name="secret homonym", folder=hidden),
        ]
    )
    Evidence.objects.create(name="secret homonym", folder=target)

    response = analyst_client.post(
        f"/api/applied-controls/{control.id}/duplicate/",
        {
            "name": "copy",
            "description": "",
            "folder": str(target.id),
            "duplicate_evidences": True,
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    assert b"secret" not in response.content
    copy = AppliedControl.objects.get(name="copy")
    # a hidden evidence must not be matched by name either
    assert names(copy.evidences) == {"visible evidence"}
    assert names(Evidence.objects.filter(folder=target)) == {
        "visible evidence",
        "secret homonym",
    }


def test_control_copy_keeps_links_the_target_can_see(domains, analyst_client):
    source, _, _ = domains
    control = AppliedControl.objects.create(name="control", folder=source)
    child = Folder.objects.create(name="child", parent_folder=source)
    evidence = Evidence.objects.create(name="kept evidence", folder=child)
    control.evidences.add(evidence)

    response = analyst_client.post(
        f"/api/applied-controls/{control.id}/duplicate/",
        {
            "name": "copy",
            "description": "",
            "folder": str(source.id),
            "duplicate_evidences": True,
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    assert AppliedControl.objects.get(name="copy").evidences.get() == evidence


def test_risk_assessment_copy_leaves_out_hidden_objects(domains, analyst_client):
    source, target, hidden = domains
    assessment = RiskAssessment.objects.create(
        name="assessment",
        folder=source,
        perimeter=Perimeter.objects.create(name="perimeter", folder=source),
        risk_matrix=RiskMatrix.objects.create(
            name="matrix", folder=Folder.get_root_folder(), json_definition={}
        ),
    )
    scenario = RiskScenario.objects.create(name="scenario", risk_assessment=assessment)
    fields = {
        "applied_controls": AppliedControl,
        "existing_applied_controls": AppliedControl,
        "threats": Threat,
        "assets": Asset,
    }
    for field, model in fields.items():
        for label, folder in (("visible", source), ("secret", hidden)):
            getattr(scenario, field).add(
                model.objects.create(name=f"{label} {field}", folder=folder)
            )

    response = analyst_client.post(
        f"/api/risk-assessments/{assessment.id}/duplicate/",
        {
            "name": "copy",
            "description": "",
            "version": "1.0",
            "folder": str(target.id),
            "perimeter": str(
                Perimeter.objects.create(name="target perimeter", folder=target).id
            ),
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    copy = RiskScenario.objects.get(risk_assessment__name="copy")
    for field, model in fields.items():
        assert names(getattr(copy, field)) == {f"visible {field}"}
        assert not model.objects.filter(
            folder=target, name__startswith="secret"
        ).exists()


def test_objective_copy_masks_hidden_objects(domains, analyst_client):
    source, _, hidden = domains
    UserGroup.objects.get(
        name=str(UserGroupCodename.DOMAIN_MANAGER), folder=source
    ).user_set.add(User.objects.get(email="analyst@duplicate-tests.com"))
    objective = OrganisationObjective.objects.create(name="objective", folder=source)
    objective.assets.add(Asset.objects.create(name="secret asset", folder=hidden))

    response = analyst_client.post(
        f"/api/organisation-objectives/{objective.id}/duplicate/",
        {"name": "copy", "description": "", "folder": str(source.id)},
        format="json",
    )

    assert response.status_code == 200, response.content
    assert b"secret" not in response.content
