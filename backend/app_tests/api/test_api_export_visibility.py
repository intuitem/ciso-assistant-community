"""Exports never hand out what the exporting user cannot open.

A control or an evidence from another domain can be linked to an audit or a
domain's objects; a user who cannot open it must not get it, nor its file,
through an export either."""

import io
import zipfile

import pytest
from django.core.files.base import ContentFile
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    EvidenceRevision,
    Framework,
    RequirementAssessment,
    RequirementNode,
)
from iam.models import Folder, User, UserGroup

HIDDEN_CONTROL = "HIDDEN-CONTROL-D2"
HIDDEN_FILE = b"HIDDEN-FILE-CONTENT-D2"
SHOWN_CONTROL = "SHOWN-CONTROL-D1"
SHOWN_FILE = b"SHOWN-FILE-CONTENT-D1"


def _domain(name):
    folder = Folder.objects.create(
        name=name,
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(folder)
    return folder


def _client(email, group_name, folder):
    user = User.objects.create_user(email)
    UserGroup.objects.get(name=group_name, folder=folder).user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


def _control_with_file(name, folder, content):
    evidence = Evidence.objects.create(name=f"evidence of {name}", folder=folder)
    revision = EvidenceRevision(evidence=evidence, folder=folder)
    revision.attachment.save(f"{name}.txt", ContentFile(content), save=True)
    control = AppliedControl.objects.create(name=name, folder=folder)
    control.evidences.add(evidence)
    return control, evidence


def _zip(response):
    body = (
        b"".join(response.streaming_content) if response.streaming else response.content
    )
    archive = zipfile.ZipFile(io.BytesIO(body))
    return {name: archive.read(name) for name in archive.namelist()}


@pytest.fixture
def world(app_config):
    d1, d2 = _domain("D1"), _domain("D2")
    hidden, hidden_evidence = _control_with_file(HIDDEN_CONTROL, d2, HIDDEN_FILE)
    shown, shown_evidence = _control_with_file(SHOWN_CONTROL, d1, SHOWN_FILE)
    return {
        "d1": d1,
        "d2": d2,
        "hidden": hidden,
        "hidden_evidence": hidden_evidence,
        "shown": shown,
        "shown_evidence": shown_evidence,
    }


@pytest.fixture
def audit(world):
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="FW", folder=root, urn="urn:test:fw")
    RequirementNode.objects.create(
        framework=framework,
        folder=root,
        urn="urn:test:req:0",
        ref_id="R0",
        name="Req 0",
        assessable=True,
    )
    audit = ComplianceAssessment.objects.create(
        name="Audit D1", folder=world["d1"], framework=framework
    )
    audit.create_requirement_assessments()
    requirement = RequirementAssessment.objects.get(compliance_assessment=audit)
    requirement.applied_controls.add(world["hidden"], world["shown"])
    requirement.evidences.add(world["hidden_evidence"])
    return audit


@pytest.mark.django_db
class TestAuditExport:
    def test_hidden_control_and_file_stay_out(self, world, audit):
        reader = _client("reader@tests.com", "BI-UG-AUD", world["d1"])
        assert (
            reader.get(f"/api/applied-controls/{world['hidden'].id}/").status_code
            == 404
        )

        response = reader.get(f"/api/compliance-assessments/{audit.id}/export/")

        assert response.status_code == 200
        members = _zip(response)
        assert HIDDEN_CONTROL.encode() not in members["index.html"]
        assert not any(HIDDEN_FILE in content for content in members.values())
        assert SHOWN_CONTROL.encode() in members["index.html"]
        assert any(SHOWN_FILE in content for content in members.values())
        # Counted instead of named: the hidden control and the hidden evidence.
        assert members["index.html"].count(b"1 hidden link") == 2

    def test_user_who_sees_both_domains_gets_everything(self, world, audit):
        client = _client("reader@tests.com", "BI-UG-AUD", world["d1"])
        UserGroup.objects.get(name="BI-UG-AUD", folder=world["d2"]).user_set.add(
            User.objects.get(email="reader@tests.com")
        )

        members = _zip(client.get(f"/api/compliance-assessments/{audit.id}/export/"))

        assert HIDDEN_CONTROL.encode() in members["index.html"]
        assert any(HIDDEN_FILE in content for content in members.values())
        assert b"hidden link" not in members["index.html"]


@pytest.fixture
def risk_in_d1(world):
    from core.models import RiskAssessment, RiskMatrix, RiskScenario

    def level(name):
        return {
            "abbreviation": name[0],
            "name": name,
            "description": name,
            "hexcolor": "#ccc",
        }

    matrix = RiskMatrix.objects.create(
        name="m",
        folder=world["d1"],
        json_definition={
            "probability": [level("Low"), level("High")],
            "impact": [level("Low"), level("High")],
            "risk": [level("Low"), level("High")],
            "grid": [[0, 0], [0, 1]],
        },
    )
    assessment = RiskAssessment.objects.create(
        name="RA D1", folder=world["d1"], risk_matrix=matrix
    )
    scenario = RiskScenario.objects.create(name="RS D1", risk_assessment=assessment)
    scenario.applied_controls.add(world["hidden"], world["shown"])
    return scenario


@pytest.fixture
def entity_assessment_on_hidden_entity(world):
    from tprm.models import Entity, EntityAssessment

    hidden_entity = Entity.objects.create(name="HIDDEN-ENTITY-D2", folder=world["d2"])
    return EntityAssessment.objects.create(
        name="EA D1", folder=world["d1"], entity=hidden_entity
    )


@pytest.mark.django_db
class TestDomainExport:
    def test_export_linking_hidden_objects_is_refused(self, world, risk_in_d1):
        reader = _client("reader@tests.com", "BI-UG-AUD", world["d1"])

        response = reader.get(f"/api/folders/{world['d1'].id}/export/")

        assert response.status_code == 403
        body = response.json()
        assert body["error"] == "domainExportHasHiddenObjects"
        assert body["hidden"]["appliedcontrol"] == "1"
        assert body["hidden"]["evidence"] == "1"
        assert HIDDEN_CONTROL.encode() not in response.content

    def test_object_requiring_a_hidden_one_refuses_the_export(
        self, world, entity_assessment_on_hidden_entity
    ):
        reader = _client("reader@tests.com", "BI-UG-AUD", world["d1"])

        response = reader.get(f"/api/folders/{world['d1'].id}/export/")

        assert response.status_code == 403
        assert response.json()["hidden"] == {"entity": "1"}

    def test_domain_linking_only_visible_objects_exports(self, world):
        reader = _client("reader@tests.com", "BI-UG-AUD", world["d1"])

        response = reader.get(f"/api/folders/{world['d1'].id}/export/")

        assert response.status_code == 200
        members = _zip(response)
        data = next(v for k, v in members.items() if k.endswith(".json"))
        assert SHOWN_CONTROL.encode() in data
        assert any(SHOWN_FILE in content for content in members.values())

    def test_user_who_sees_both_domains_gets_everything(
        self, world, risk_in_d1, entity_assessment_on_hidden_entity
    ):
        client = _client("reader@tests.com", "BI-UG-AUD", world["d1"])
        UserGroup.objects.get(name="BI-UG-AUD", folder=world["d2"]).user_set.add(
            User.objects.get(email="reader@tests.com")
        )

        response = client.get(f"/api/folders/{world['d1'].id}/export/")
        members = _zip(response)
        data = next(v for k, v in members.items() if k.endswith(".json"))

        assert HIDDEN_CONTROL.encode() in data
        assert any(HIDDEN_FILE in content for content in members.values())
        assert b"HIDDEN-ENTITY-D2" in data
