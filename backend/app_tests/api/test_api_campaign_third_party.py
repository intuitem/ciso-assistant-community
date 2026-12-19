"""A third-party campaign builds its questionnaires by hand rather than through
EntityAssessmentWriteSerializer, so the access that serializer grants has to be
granted on this path too — otherwise the representatives are emailed a link to a
questionnaire they cannot open."""

import pytest
from rest_framework.test import APIClient

from core.models import Campaign, Framework, RequirementAssignment, RequirementNode
from iam.models import Folder, User, UserGroup
from tprm.models import Entity, EntityAssessment, Representative


@pytest.fixture
def setup(db):
    domain = Folder.objects.create(
        parent_folder=Folder.get_root_folder(),
        name="Campaign Domain",
        content_type=Folder.ContentType.DOMAIN,
    )
    entity = Entity.objects.create(name="Vendor Co", folder=domain)
    respondent = User.objects.create_user("campaign-rep@tests.com", is_third_party=True)
    Representative.objects.create(
        entity=entity, email=respondent.email, user=respondent
    )

    admin = APIClient()
    admin.force_authenticate(User.objects.create_superuser("campaign-admin@tests.com"))
    respondent_client = APIClient()
    respondent_client.force_authenticate(respondent)

    framework = Framework.objects.create(name="F", min_score=0, max_score=100)
    # An assignment covers the audit's requirement assessments, so the framework needs
    # at least one assessable node for the questionnaire to have anything to hold.
    RequirementNode.objects.create(
        framework=framework,
        folder=Folder.get_root_folder(),
        urn="urn:test:campaign:req:001",
        ref_id="REQ-001",
        assessable=True,
    )

    return {
        "domain": domain,
        "entity": entity,
        "respondent": respondent,
        "admin": admin,
        "respondent_client": respondent_client,
        "framework": framework,
    }


def launch(setup):
    response = setup["admin"].post(
        "/api/campaigns/",
        {
            "name": "Vendor round",
            "folder": str(setup["domain"].id),
            "kind": "third_party",
            "frameworks": [str(setup["framework"].id)],
            "entities": [str(setup["entity"].id)],
        },
        format="json",
    )
    assert response.status_code == 201, response.data
    return Campaign.objects.get(id=response.json()["id"])


def test_launch_lets_the_representatives_into_the_workspace(setup):
    launch(setup)
    assessment = EntityAssessment.objects.get(entity=setup["entity"])
    enclave = assessment.compliance_assessment.folder

    assert assessment.representatives.count() == 1
    assert UserGroup.objects.filter(folder=enclave).exists()
    assert setup["respondent"].user_groups.filter(folder=enclave).exists()


def test_the_questionnaire_opens_for_the_representative_it_was_sent_to(setup):
    campaign = launch(setup)
    started = setup["admin"].post(f"/api/campaigns/{campaign.id}/start/", {}, "json")
    assert started.status_code == 200, started.data

    assessment = EntityAssessment.objects.get(entity=setup["entity"])
    audit = assessment.compliance_assessment
    assignment = RequirementAssignment.objects.filter(
        compliance_assessment=audit
    ).first()
    assert assignment is not None, "starting the campaign must wire an assignment"

    client = setup["respondent_client"]
    assert client.get(f"/api/compliance-assessments/{audit.id}/").status_code == 200
    assert (
        client.get(f"/api/requirement-assignments/{assignment.id}/").status_code == 200
    )


def test_a_questionnaire_moved_out_of_its_workspace_is_not_started(setup, monkeypatch):
    from core import tasks
    from core.models import ComplianceAssessment

    campaign = launch(setup)
    assessment = EntityAssessment.objects.get(entity=setup["entity"])
    audit = assessment.compliance_assessment
    assignment = RequirementAssignment.objects.get(compliance_assessment=audit)
    # Moved to the domain: the representative can no longer open it.
    ComplianceAssessment.objects.filter(pk=audit.pk).update(folder=setup["domain"])

    started = setup["admin"].post(f"/api/campaigns/{campaign.id}/start/", {}, "json")

    assert started.status_code == 200, started.data
    assert started.json()["started"] == 0
    assert started.json()["outside_workspace"] == [audit.name]
    assignment.refresh_from_db()
    assert assignment.status == RequirementAssignment.Status.DRAFT
    audit.refresh_from_db()
    assert audit.status == ComplianceAssessment.Status.PLANNED
    assessment.refresh_from_db()
    assert assessment.status == ComplianceAssessment.Status.PLANNED
    # The background notification leaves it out too. call_local: calling the
    # task would only queue it.
    notified = []
    monkeypatch.setattr(tasks, "notify_audit_assignees", notified.append)
    tasks.notify_campaign_assignees.call_local(str(campaign.id))
    assert notified == []


def test_an_unlinked_questionnaire_reaches_no_third_party(setup, monkeypatch):
    from core import tasks
    from core.models import ComplianceAssessment

    campaign = launch(setup)
    assessment = EntityAssessment.objects.get(entity=setup["entity"])
    audit = assessment.compliance_assessment
    ComplianceAssessment.objects.filter(pk=audit.pk).update(folder=setup["domain"])
    unlinked = setup["admin"].patch(
        f"/api/entity-assessments/{assessment.id}/", {"unlink_audit": True}, "json"
    )
    assert unlinked.status_code == 200, unlinked.data

    started = setup["admin"].post(f"/api/campaigns/{campaign.id}/start/", {}, "json")

    # Still the campaign's audit, no longer anybody's questionnaire: reported as
    # unassigned, and the representative hears nothing about it.
    assert started.status_code == 200, started.data
    assert started.json()["started"] == 0
    assert started.json()["unassigned"] == [audit.name]
    mailed = []
    monkeypatch.setattr(
        User, "mailing", lambda self, **kwargs: mailed.append(self.email)
    )
    tasks.notify_campaign_assignees.call_local(str(campaign.id))
    assert mailed == []


def test_a_started_questionnaire_left_with_nobody_counts_as_unassigned(setup):
    from core.models import ComplianceAssessment, Perimeter

    def unassigned_on_dashboard():
        dashboard = setup["admin"].get(f"/api/campaigns/{campaign.id}/dashboard/")
        return dashboard.json()["assignments"]["unassigned"]

    campaign = launch(setup)
    assessment = EntityAssessment.objects.get(entity=setup["entity"])
    audit = assessment.compliance_assessment
    setup["admin"].post(f"/api/campaigns/{campaign.id}/start/", {}, "json")
    assert unassigned_on_dashboard() == 0
    ComplianceAssessment.objects.filter(pk=audit.pk).update(folder=setup["domain"])
    setup["admin"].patch(
        f"/api/entity-assessments/{assessment.id}/", {"unlink_audit": True}, "json"
    )
    # Work under way is kept on unlink, with nobody left on it.
    assignment = RequirementAssignment.objects.get(compliance_assessment=audit)
    assert assignment.status == RequirementAssignment.Status.IN_PROGRESS
    assert not assignment.actor.exists()

    started = setup["admin"].post(f"/api/campaigns/{campaign.id}/start/", {}, "json")

    # An assignment nobody holds is no better than none: reported either way.
    assert started.json()["unassigned"] == [audit.name]
    assert unassigned_on_dashboard() == 1

    # And wired the same way: once somebody answers for the audit's perimeter,
    # Start puts them on the retained assignment, which keeps its status.
    assignee = User.objects.create_user("internal-assignee@tests.com")
    perimeter = Perimeter.objects.create(name="Internal", folder=setup["domain"])
    perimeter.default_assignee.add(assignee.actor)
    ComplianceAssessment.objects.filter(pk=audit.pk).update(perimeter=perimeter)

    started = setup["admin"].post(f"/api/campaigns/{campaign.id}/start/", {}, "json")

    assert started.json()["unassigned"] == []
    assert unassigned_on_dashboard() == 0
    assignment.refresh_from_db()
    assert list(assignment.actor.all()) == [assignee.actor]
    assert assignment.status == RequirementAssignment.Status.IN_PROGRESS


def test_an_internal_campaign_cannot_put_an_audit_in_a_workspace(setup):
    from core.models import ComplianceAssessment, Perimeter

    launch(setup)
    workspace = EntityAssessment.objects.get(
        entity=setup["entity"]
    ).compliance_assessment.folder
    assert workspace.content_type == Folder.ContentType.ENCLAVE
    perimeter = Perimeter.objects.create(name="In the workspace", folder=workspace)

    # An internal campaign creates its audits in the folder of each perimeter:
    # that would be an audit in the workspace with no entity assessment.
    response = setup["admin"].post(
        "/api/campaigns/",
        {
            "name": "Internal round",
            "folder": str(setup["domain"].id),
            "kind": "internal",
            "frameworks": [str(setup["framework"].id)],
            "perimeters": [str(perimeter.id)],
        },
        format="json",
    )

    assert response.status_code == 400, response.data
    assert "auditCannotEnterThirdPartyWorkspace" in str(response.json())
    assert not Campaign.objects.filter(name="Internal round").exists()
    assert ComplianceAssessment.objects.filter(folder=workspace).count() == 1
