"""The auditee dashboard must only list assignments the user can open.

The assessment page fetches the assignment through the scoped viewset
(`view_requirementassignment`), while the dashboard used to select assignments
by actor match alone: a user whose role grants audit access but not assignment
access would see a card whose "continue assessment" click 404s.
"""

from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from core.models import (
    Actor,
    ComplianceAssessment,
    Framework,
    Perimeter,
    Question,
    RequirementAssessment,
    RequirementAssignment,
    RequirementAssignmentEvent,
    StoredLibrary,
)
from core.startup import startup
from iam.models import Folder, Role, RoleAssignment, User, UserGroup

FIXTURE = Path(__file__).parent / "fixtures" / "test-splash-assessable.yaml"


@pytest.fixture
def app_config():
    startup(sender=None, **{})


@pytest.fixture
def audit_with_assignment(app_config):
    stored, err = StoredLibrary.store_library_content(FIXTURE.read_bytes())
    assert err is None
    assert stored.load() is None
    framework = Framework.objects.get(
        urn="urn:intuitem:test:framework:splash-assessable"
    )
    domain = Folder.objects.create(
        name="DashboardScopingDomain",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(domain)
    perimeter = Perimeter.objects.create(name="P1", folder=domain)
    ca = ComplianceAssessment.objects.create(
        name="Audit", framework=framework, perimeter=perimeter, folder=domain
    )
    ca.create_requirement_assessments()

    respondent = User.objects.create_user("respondent@dashboard-scoping-tests.com")
    actor, _ = Actor.objects.get_or_create(user=respondent)
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=ca, folder=domain, status="in_progress"
    )
    assignment.actor.add(actor)
    assignment.requirement_assessments.set(
        RequirementAssessment.objects.filter(
            compliance_assessment=ca, requirement__assessable=True
        )
    )
    return domain, ca, respondent, assignment


@pytest.mark.django_db
def test_dashboard_hides_assignments_the_user_cannot_open(audit_with_assignment):
    domain, ca, respondent, assignment = audit_with_assignment

    # Custom role: audit access without assignment access.
    role = Role.objects.create(
        name="PartialRespondent", folder=Folder.get_root_folder()
    )
    role.permissions.set(
        Permission.objects.filter(
            codename__in=[
                "view_complianceassessment",
                "view_requirementassessment",
                "view_folder",
            ]
        )
    )
    ug = UserGroup.objects.create(name="PartialUG", folder=domain)
    ug.user_set.add(respondent)
    ra = RoleAssignment.objects.create(
        user_group=ug, role=role, folder=Folder.get_root_folder(), is_recursive=True
    )
    ra.perimeter_folders.add(domain)

    client = APIClient()
    client.force_authenticate(user=respondent)

    # The page the card links to is inaccessible...
    page = client.get(f"/api/requirement-assignments/{assignment.id}/")
    assert page.status_code == 404

    # ... so the dashboard must not advertise it.
    dash = client.get("/api/compliance-assessments/auditee-dashboard/")
    assert dash.status_code == 200
    assert dash.json() == []


@pytest.mark.django_db
def test_dashboard_lists_assignments_for_builtin_auditee(audit_with_assignment):
    domain, ca, respondent, assignment = audit_with_assignment

    auditee_group = UserGroup.objects.get(name="BI-UG-ADE", folder=domain)
    auditee_group.user_set.add(respondent)

    client = APIClient()
    client.force_authenticate(user=respondent)

    dash = client.get("/api/compliance-assessments/auditee-dashboard/")
    assert dash.status_code == 200
    cards = dash.json()
    assert len(cards) == 1
    assert cards[0]["assignment_id"] == str(assignment.id)

    # The card's target page loads.
    assert (
        client.get(f"/api/requirement-assignments/{assignment.id}/").status_code == 200
    )
    assert client.get(f"/api/compliance-assessments/{ca.id}/").status_code == 200
    assert (
        client.get(
            f"/api/requirement-assignments/{assignment.id}/requirements_list/"
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_third_party_task_is_assigned_to_its_creator(audit_with_assignment):
    domain, ca, respondent, assignment = audit_with_assignment
    respondent.is_third_party = True
    respondent.save()
    workspace = Folder.objects.create(
        name="Vendor workspace",
        parent_folder=domain,
        content_type=Folder.ContentType.ENCLAVE,
    )
    ug = UserGroup.objects.create(name="VendorUG", folder=workspace)
    ug.user_set.add(respondent)
    ra = RoleAssignment.objects.create(
        user_group=ug,
        role=Role.objects.get(name="BI-RL-TPR"),
        folder=workspace,
        is_recursive=True,
    )
    ra.perimeter_folders.add(workspace)

    client = APIClient()
    client.force_authenticate(user=respondent)
    with patch("core.tasks.send_task_template_assignment_notification") as notify:
        res = client.post(
            "/api/task-templates/",
            {"name": "Vendor task", "folder": str(workspace.id)},
            format="json",
        )
    assert res.status_code == 201, res.content
    notify.assert_not_called()
    assert (
        client.get(f"/api/task-templates/?assigned_to={respondent.actor.id}").json()[
            "count"
        ]
        == 1
    )


@pytest.mark.django_db
def test_dashboard_card_shows_questions_due_date_and_submission(audit_with_assignment):
    domain, ca, respondent, assignment = audit_with_assignment
    UserGroup.objects.get(name="BI-UG-ADE", folder=domain).user_set.add(respondent)
    ca.due_date = date(2027, 1, 14)
    ca.save()
    client = APIClient()
    client.force_authenticate(user=respondent)

    def card():
        return client.get("/api/compliance-assessments/auditee-dashboard/").json()[0]

    before = card()
    assert before["due_date"] == "2027-01-14"
    assert before["submitted_at"] is None
    assert before["total_questions"] is None

    Question.objects.create(
        requirement_node=assignment.requirement_assessments.first().requirement,
        urn="urn:test:question:1",
        text="Q",
        type=Question.Type.TEXT,
        folder=Folder.get_root_folder(),
    )
    assert card()["total_questions"] == assignment.requirement_assessments.count()
    assert card()["answered_questions"] == 0

    url = f"/api/requirement-assignments/{assignment.id}/set_status/"
    assert client.post(url, {"status": "submitted"}, format="json").status_code == 200
    assert card()["submitted_at"] is not None


@pytest.mark.django_db
def test_last_submission_is_the_respondents(audit_with_assignment):
    domain, _ca, respondent, assignment = audit_with_assignment
    reviewer = User.objects.create_user("reviewer@dashboard-scoping-tests.com")

    def record(event_type, user):
        return RequirementAssignmentEvent.objects.create(
            assignment=assignment,
            event_type=event_type,
            event_actor=user,
            folder=domain,
        )

    assert assignment.last_submission is None
    record("in_progress", reviewer)
    submitted = record("submitted", respondent)
    record("closed", reviewer)
    record("submitted", reviewer)  # reopened by the reviewer
    assert assignment.last_submission == submitted
    record("changes_requested", reviewer)
    resubmitted = record("submitted", respondent)
    assert assignment.last_submission == resubmitted


@pytest.mark.django_db
def test_saving_one_answer_keeps_the_others(audit_with_assignment):
    domain, _ca, respondent, assignment = audit_with_assignment
    UserGroup.objects.get(name="BI-UG-ADE", folder=domain).user_set.add(respondent)
    ra = assignment.requirement_assessments.first()
    for urn in ("urn:test:question:1", "urn:test:question:2"):
        Question.objects.create(
            requirement_node=ra.requirement,
            urn=urn,
            text="Q",
            type=Question.Type.TEXT,
            folder=Folder.get_root_folder(),
        )
    client = APIClient()
    client.force_authenticate(user=respondent)

    for urn in ("urn:test:question:1", "urn:test:question:2"):
        res = client.patch(
            f"/api/requirement-assessments/{ra.id}/",
            {"answers": {urn: "typed"}},
            format="json",
        )
        assert res.status_code == 200

    assert ra.get_visible_questions_counts() == (2, 2)
