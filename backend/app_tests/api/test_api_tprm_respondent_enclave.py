"""Respondents of a third-party questionnaire get a recursive role on the folder of
its audit, so that folder must always be the third-party workspace (enclave)."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import (
    ComplianceAssessment,
    Evidence,
    Framework,
    Perimeter,
    RequirementAssignment,
    RequirementNode,
)
from core.startup import startup
from core.utils import UserGroupCodename
from iam.models import Folder, User, UserGroup
from tprm.models import EntityAssessment
from tprm.services import grant_respondent_access


def _client(user):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


@pytest.fixture
def setup():
    """A domain, its manager, a vendor contact and a questionnaire sent to them."""
    startup(sender=None)
    domain = Folder.objects.create(
        name="Domain", parent_folder=Folder.get_root_folder(), create_iam_groups=True
    )
    Folder.create_default_ug_and_ra(domain)
    manager = User.objects.create_user("manager@tests.com")
    UserGroup.objects.get(folder=domain, name="BI-UG-DMA").user_set.add(manager)
    client = _client(manager)

    entity_id = client.post(
        "/api/entities/", {"name": "Vendor", "folder": str(domain.id)}, format="json"
    ).json()["id"]
    client.post(
        "/api/representatives/",
        {"entity": entity_id, "email": "contact@vendor.test", "create_user": True},
        format="json",
    )
    vendor = User.objects.get(email="contact@vendor.test")
    framework = Framework.objects.create(name="Questionnaire", folder=domain)
    # One requirement to answer: a respondent only sees an audit assigned to them,
    # and an audit with nothing to answer is assigned to nobody.
    RequirementNode.objects.create(
        name="Requirement",
        urn="urn:test:respondent-enclave:requirement",
        ref_id="R.1",
        framework=framework,
        assessable=True,
        folder=domain,
    )
    response = client.post(
        "/api/entity-assessments/",
        {
            "name": "Q1",
            "folder": str(domain.id),
            "entity": entity_id,
            "create_audit": True,
            "framework": str(framework.id),
            "representatives": [str(vendor.id)],
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    assessment = EntityAssessment.objects.get(name="Q1")
    return domain, client, vendor, assessment


def _respondent_groups(user):
    return UserGroup.objects.filter(
        user=user, name=UserGroupCodename.THIRD_PARTY_RESPONDENT.value
    )


def _leaked_assignment(group, folder):
    """A respondent assignment outside a workspace, as earlier versions made them.
    bulk_create, as RoleAssignment.save() now refuses it."""
    from iam.models import Role, RoleAssignment

    (assignment,) = RoleAssignment.objects.bulk_create(
        [
            RoleAssignment(
                user_group=group,
                role=Role.objects.get(name="BI-RL-TPR"),
                folder=folder,
                is_recursive=True,
                builtin=True,
            )
        ]
    )
    assignment.perimeter_folders.add(folder)
    return assignment


def _move_out(assessment, domain):
    """The audit placed outside its workspace by any means (older data, direct
    database edits, a move through the API)."""
    ComplianceAssessment.objects.filter(pk=assessment.compliance_assessment_id).update(
        folder=domain
    )
    assessment.refresh_from_db()


@pytest.mark.django_db
class TestRespondentAccessStaysInTheWorkspace:
    def test_respondent_gets_the_workspace(self, setup):
        _, _, vendor, assessment = setup
        workspace = assessment.compliance_assessment.folder

        assert workspace.content_type == Folder.ContentType.ENCLAVE
        assert list(_respondent_groups(vendor).values_list("folder", flat=True)) == [
            workspace.id
        ]

    def test_audit_can_leave_the_workspace_and_the_vendor_loses_it(self, setup):
        domain, client, vendor, assessment = setup
        audit_id = assessment.compliance_assessment_id
        assert (
            _client(vendor).get(f"/api/compliance-assessments/{audit_id}/").status_code
            == 200
        )

        response = client.patch(
            f"/api/compliance-assessments/{audit_id}/",
            {"folder": str(domain.id)},
            format="json",
        )

        assert response.status_code == 200, response.content
        assert ComplianceAssessment.objects.get(pk=audit_id).folder == domain
        assert (
            _client(vendor).get(f"/api/compliance-assessments/{audit_id}/").status_code
            == 404
        )
        assert not _respondent_groups(vendor).filter(folder=domain).exists()

    def test_audit_can_leave_the_workspace_by_batch_action(self, setup):
        domain, client, _, assessment = setup
        audit_id = str(assessment.compliance_assessment_id)

        response = client.post(
            "/api/compliance-assessments/batch-action/",
            {"action": "change_folder", "ids": [audit_id], "value": str(domain.id)},
            format="json",
        )

        assert response.status_code == 200
        assert [row["id"] for row in response.json()["succeeded"]] == [audit_id]

    def test_internal_audit_cannot_enter_a_workspace(self, setup):
        domain, client, _, assessment = setup
        internal = ComplianceAssessment.objects.create(
            name="Internal",
            folder=domain,
            framework=Framework.objects.get(name="Questionnaire"),
        )

        response = client.patch(
            f"/api/compliance-assessments/{internal.id}/",
            {"folder": str(assessment.compliance_assessment.folder_id)},
            format="json",
        )

        assert response.status_code == 400
        assert "auditCannotEnterThirdPartyWorkspace" in str(response.json())

    def test_internal_audit_cannot_follow_a_perimeter_into_a_workspace(self, setup):
        domain, client, _, assessment = setup
        workspace = assessment.compliance_assessment.folder
        internal = ComplianceAssessment.objects.create(
            name="Internal",
            folder=domain,
            framework=Framework.objects.get(name="Questionnaire"),
        )
        perimeter = Perimeter.objects.create(name="In the workspace", folder=workspace)

        response = client.patch(
            f"/api/compliance-assessments/{internal.id}/",
            {"perimeter": str(perimeter.id)},
            format="json",
        )

        assert response.status_code == 400
        assert "auditCannotEnterThirdPartyWorkspace" in str(response.json())
        internal.refresh_from_db()
        assert internal.folder == domain

    def test_internal_audit_cannot_fall_back_on_a_perimeter_in_a_workspace(self, setup):
        domain, _, _, assessment = setup
        workspace = assessment.compliance_assessment.folder
        # A perimeter that ended up in the workspace while the audit kept it.
        perimeter = Perimeter.objects.create(name="In the workspace", folder=workspace)
        internal = ComplianceAssessment.objects.create(
            name="Internal",
            folder=domain,
            framework=Framework.objects.get(name="Questionnaire"),
        )
        ComplianceAssessment.objects.filter(pk=internal.pk).update(perimeter=perimeter)
        admin = User.objects.create_user("admin@tests.com")
        UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)

        # Left on the root folder, an audit lands in the folder of its perimeter:
        # the perimeter is not in the request, the workspace is still where it goes.
        response = _client(admin).patch(
            f"/api/compliance-assessments/{internal.id}/",
            {"folder": str(Folder.get_root_folder().id)},
            format="json",
        )

        assert response.status_code == 400, response.content
        assert "auditCannotEnterThirdPartyWorkspace" in str(response.json())
        internal.refresh_from_db()
        assert internal.folder == domain

    def test_audit_cannot_be_created_in_a_workspace(self, setup):
        _, client, _, assessment = setup
        workspace = assessment.compliance_assessment.folder

        response = client.post(
            "/api/compliance-assessments/",
            {
                "name": "Straight into the workspace",
                "folder": str(workspace.id),
                "framework": str(Framework.objects.get(name="Questionnaire").id),
            },
            format="json",
        )

        assert response.status_code == 400
        assert "auditCannotEnterThirdPartyWorkspace" in str(response.json())
        assert not ComplianceAssessment.objects.filter(
            name="Straight into the workspace"
        ).exists()

    def test_audit_in_a_workspace_can_still_be_edited(self, setup):
        _, client, _, assessment = setup
        audit = assessment.compliance_assessment

        response = client.patch(
            f"/api/compliance-assessments/{audit.id}/",
            {"folder": str(audit.folder_id), "description": "Edited in place"},
            format="json",
        )

        assert response.status_code == 200, response.content

    def test_no_grant_when_the_audit_is_outside_a_workspace(self, setup):
        domain, _, vendor, assessment = setup
        internal_evidence = Evidence.objects.create(name="Internal", folder=domain)
        audit_id = assessment.compliance_assessment_id
        _move_out(assessment, domain)

        # The grant must not follow the audit into the domain. It only refuses:
        # the link is the user's to remove.
        assert grant_respondent_access(assessment) is None
        assert not _respondent_groups(vendor).filter(folder=domain).exists()
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit_id
        assert (
            _client(vendor).get(f"/api/evidences/{internal_evidence.id}/").status_code
            == 404
        )

    def test_representatives_saved_again_outside_a_workspace(self, setup):
        domain, client, vendor, assessment = setup
        audit = assessment.compliance_assessment
        _move_out(assessment, domain)
        audit.authors.clear()

        response = client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"representatives": [str(vendor.id)]},
            format="json",
        )

        assert response.status_code == 200, response.content
        assert response.json()["audit_outside_workspace"] is True
        # What the edit form loads, to show the warning and offer the unlink.
        form_data = client.get(f"/api/entity-assessments/{assessment.id}/object/")
        assert form_data.json()["audit_outside_workspace"] is True
        assert not _respondent_groups(vendor).filter(folder=domain).exists()
        # Still linked, and left alone: the vendor is not put back on an audit
        # that now sits in a domain.
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit.id
        assert not audit.authors.exists()

    def test_mailing_starts_nothing_outside_a_workspace(self, setup):
        domain, client, _, assessment = setup
        audit = assessment.compliance_assessment
        # As created: a draft assignment pointing at the vendor's contact.
        assignment = audit.requirement_assignments.get()
        assert assignment.status == RequirementAssignment.Status.DRAFT
        _move_out(assessment, domain)

        response = client.post(f"/api/compliance-assessments/{audit.id}/mailing/")

        # Neither started nor sent: the contact would get a link that leads nowhere.
        assert response.status_code == 200, response.content
        assert response.json() == {
            "started": 0,
            "warning": ["auditOutsideThirdPartyWorkspace"],
        }
        assignment.refresh_from_db()
        assert assignment.status == RequirementAssignment.Status.DRAFT
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit.id

    def test_nobody_is_assigned_outside_a_workspace(self, setup):
        from core.utils import ensure_audit_assignment

        domain, _, _, assessment = setup
        audit = assessment.compliance_assessment
        _move_out(assessment, domain)
        audit.requirement_assignments.all().delete()
        audit.authors.clear()

        assert ensure_audit_assignment(audit) is None
        assert not audit.requirement_assignments.exists()
        assert not audit.authors.exists()


@pytest.mark.django_db
class TestUnlinkIsExplicit:
    def test_audit_outside_a_workspace_is_unlinked_on_request(self, setup):
        domain, client, _, assessment = setup
        audit_id = assessment.compliance_assessment_id
        _move_out(assessment, domain)

        response = client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"unlink_audit": True},
            format="json",
        )

        assert response.status_code == 200, response.content
        assert response.json()["audit_outside_workspace"] is False
        assessment.refresh_from_db()
        assert assessment.compliance_assessment is None
        # The audit itself stays where it was moved.
        assert ComplianceAssessment.objects.get(pk=audit_id).folder == domain

    def test_audit_in_its_workspace_cannot_be_unlinked(self, setup):
        _, client, _, assessment = setup
        audit_id = assessment.compliance_assessment_id

        response = client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"unlink_audit": True},
            format="json",
        )

        assert response.status_code == 400
        assert "unlinkAuditOnlyOutsideThirdPartyWorkspace" in str(response.json())
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit_id

    def test_unlink_takes_the_third_party_off_the_audit(self, setup):
        domain, client, vendor, assessment = setup
        audit = assessment.compliance_assessment
        # As created: the contact is an author and holds a draft assignment.
        assert audit.authors.filter(user=vendor).exists()
        assert audit.requirement_assignments.filter(actor__user=vendor).exists()
        _move_out(assessment, domain)

        response = client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"unlink_audit": True},
            format="json",
        )

        # Once unlinked, nothing says whose questionnaire it was: the contact,
        # who cannot open it, must not be left on it to be emailed later.
        assert response.status_code == 200, response.content
        assert not audit.authors.filter(user__is_third_party=True).exists()
        assert not audit.requirement_assignments.exists()
        response = client.post(f"/api/compliance-assessments/{audit.id}/mailing/")
        assert response.json() == {"started": 0, "warning": ["noAssigneeToNotify"]}

    def test_sending_an_audit_nobody_holds_reports_it(self, setup):
        domain, client, _, assessment = setup
        audit = assessment.compliance_assessment
        assignment = audit.requirement_assignments.get()
        assignment.status = RequirementAssignment.Status.SUBMITTED
        assignment.save(update_fields=["status"])
        _move_out(assessment, domain)
        client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"unlink_audit": True},
            format="json",
        )
        # Work under way is kept on unlink, with nobody left on it.
        assert not assignment.actor.exists()

        response = client.post(f"/api/compliance-assessments/{audit.id}/mailing/")

        # An assignment nobody holds is no better than none.
        assert response.json() == {"started": 0, "warning": ["noAssigneeToNotify"]}
        assignment.refresh_from_db()
        assert assignment.status == RequirementAssignment.Status.SUBMITTED

    @pytest.mark.parametrize("started", [False, True])
    def test_unlinked_audit_can_be_linked_again(self, setup, started):
        domain, client, vendor, assessment = setup
        audit_id = assessment.compliance_assessment_id
        assignments = RequirementAssignment.objects.filter(
            compliance_assessment=audit_id
        )
        if started:
            assignments.update(status=RequirementAssignment.Status.IN_PROGRESS)
        _move_out(assessment, domain)
        client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"unlink_audit": True},
            format="json",
        )
        # Work under way is kept, without the contact; a draft is only wiring.
        assert assignments.count() == (1 if started else 0)
        assert not assignments.filter(actor__user=vendor).exists()

        response = client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"link_audit": str(audit_id)},
            format="json",
        )

        assert response.status_code == 200, response.content
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit_id
        workspace = assessment.compliance_assessment.folder
        assert workspace.content_type == Folder.ContentType.ENCLAVE
        assert _respondent_groups(vendor).filter(folder=workspace).exists()
        # The assignment comes along: it is what the emailed link opens, and a
        # respondent's rights stop at the workspace.
        assignment = RequirementAssignment.objects.get(compliance_assessment=audit_id)
        assert assignment.folder == workspace
        assert list(assignment.actor.all()) == [vendor.actor]
        if started:
            assert assignment.status == RequirementAssignment.Status.IN_PROGRESS
        assert (
            _client(vendor).get(f"/api/compliance-assessments/{audit_id}/").status_code
            == 200
        )


def _iam_migration():
    from importlib import import_module

    return import_module(
        "iam.migrations.0038_remove_respondent_groups_outside_enclaves"
    )


@pytest.mark.django_db
def test_migration_revokes_respondent_access_outside_workspaces(setup):
    from django.apps import apps

    from iam.models import RoleAssignment

    domain, _, vendor, assessment = setup
    workspace = assessment.compliance_assessment.folder
    leaked = UserGroup.objects.create(
        name=UserGroupCodename.THIRD_PARTY_RESPONDENT.value, folder=domain, builtin=True
    )
    assignment = _leaked_assignment(leaked, domain)
    leaked.user_set.add(vendor)

    _iam_migration().revoke_respondent_access_outside_enclaves(apps, None)

    # Emptied, not deleted: as the audience of a portal or of a quick form, a
    # deleted group would leave no audience, which means every user.
    assert UserGroup.objects.filter(pk=leaked.pk).exists()
    assert not leaked.user_set.exists()
    assert not RoleAssignment.objects.filter(pk=assignment.pk).exists()
    assert list(_respondent_groups(vendor).values_list("folder", flat=True)) == [
        workspace.id
    ]


@pytest.mark.django_db
def test_migrations_report_what_changes_for_existing_data(setup, caplog):
    from importlib import import_module

    from django.apps import apps

    domain, _, vendor, assessment = setup
    # Allowed until third parties were limited to respondent groups.
    UserGroup.objects.get(folder=domain, name="BI-UG-AUD").user_set.add(vendor)
    _move_out(assessment, domain)

    with caplog.at_level("WARNING"):
        _iam_migration().report_third_parties_outside_enclaves(apps, None)
        import_module(
            "tprm.migrations.0033_report_audits_outside_workspaces"
        ).report_audits_outside_workspaces(apps, None)

    assert str(vendor.pk) in caplog.text
    assert str(assessment.pk) in caplog.text
    # Reported only: nothing is removed or unlinked.
    assert UserGroup.objects.filter(
        folder=domain, name="BI-UG-AUD", user=vendor
    ).exists()
    assessment.refresh_from_db()
    assert assessment.compliance_assessment is not None


@pytest.mark.django_db
def test_new_round_after_a_move_starts_a_blank_audit_in_the_workspace(setup):
    domain, client, vendor, assessment = setup
    moved_id = assessment.compliance_assessment_id
    client.patch(
        f"/api/compliance-assessments/{moved_id}/",
        {"folder": str(domain.id)},
        format="json",
    )

    response = client.patch(
        f"/api/entity-assessments/{assessment.id}/",
        {
            "unlink_audit": True,
            "create_audit": True,
            "framework": str(Framework.objects.get(name="Questionnaire").id),
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    assessment.refresh_from_db()
    new_audit = assessment.compliance_assessment
    assert new_audit is not None and new_audit.id != moved_id
    assert new_audit.folder.content_type == Folder.ContentType.ENCLAVE
    assert ComplianceAssessment.objects.get(pk=moved_id).folder == domain
    assert _respondent_groups(vendor).filter(folder=new_audit.folder).exists()
    assert not _respondent_groups(vendor).filter(folder=domain).exists()


@pytest.mark.django_db
def test_a_respondent_assignment_outside_a_workspace_grants_nothing(setup):
    domain, _, vendor, _ = setup
    internal_evidence = Evidence.objects.create(name="Internal", folder=domain)
    leaked = UserGroup.objects.create(
        name=UserGroupCodename.THIRD_PARTY_RESPONDENT.value, folder=domain, builtin=True
    )
    _leaked_assignment(leaked, domain)
    leaked.user_set.add(vendor)

    assert (
        _client(vendor).get(f"/api/evidences/{internal_evidence.id}/").status_code
        == 404
    )


@pytest.mark.django_db
def test_a_third_party_cannot_join_a_respondent_group_outside_a_workspace(setup):
    domain, _, vendor, _ = setup
    leaked = UserGroup.objects.create(
        name=UserGroupCodename.THIRD_PARTY_RESPONDENT.value, folder=domain, builtin=True
    )
    admin = User.objects.create_superuser("admin@tests.com")

    response = _client(admin).post(
        f"/api/user-groups/{leaked.id}/add-members/",
        {"users": [str(vendor.id)]},
        format="json",
    )

    assert response.status_code == 403
    # Refused by the rule, not for want of a right on the group.
    assert response.json() == {"error": "thirdPartyUserGroupsLimitedToRespondent"}
    assert not leaked.user_set.filter(pk=vendor.pk).exists()


@pytest.mark.django_db
def test_the_respondent_role_cannot_be_saved_outside_a_workspace(setup):
    from django.core.exceptions import ValidationError

    from iam.models import Role, RoleAssignment

    domain, _, _, _ = setup
    group = UserGroup.objects.create(name="Some group", folder=domain)

    with pytest.raises(ValidationError):
        RoleAssignment.objects.create(
            user_group=group,
            role=Role.objects.get(name="BI-RL-TPR"),
            folder=domain,
            is_recursive=True,
        )


@pytest.mark.django_db
def test_a_service_account_can_still_hold_the_respondent_role(setup):
    from iam.models import Role, RoleAssignment
    from iam.service_accounts import provision_service_account

    _, _, _, assessment = setup
    workspace = assessment.compliance_assessment.folder

    account, _ = provision_service_account(
        name="Vendor bot",
        description=None,
        folder_ids=[workspace.id],
        permission_ids=None,
        role_id=Role.objects.get(name="BI-RL-TPR").id,
        is_recursive=True,
        created_by=None,
    )

    # A service account's assignment is stored in the root folder, whatever it
    # reaches: the rule on groups must not catch it.
    assignment = RoleAssignment.objects.get(user=account.user)
    assert assignment.folder == Folder.get_root_folder()
    assert list(assignment.perimeter_folders.all()) == [workspace]


@pytest.mark.django_db
def test_entity_cannot_change_while_an_audit_is_linked(setup):
    domain, client, _, assessment = setup
    workspace = assessment.compliance_assessment.folder
    other_id = client.post(
        "/api/entities/", {"name": "Other vendor", "folder": str(domain.id)}, "json"
    ).json()["id"]
    client.post(
        "/api/representatives/",
        {"entity": other_id, "email": "contact@other.test", "create_user": True},
        format="json",
    )
    other = User.objects.get(email="contact@other.test")

    response = client.patch(
        f"/api/entity-assessments/{assessment.id}/",
        {"entity": other_id, "representatives": [str(other.id)]},
        format="json",
    )

    # The audit sits in the first vendor's workspace: the other vendor's contact
    # must not be let into it.
    assert response.status_code == 400, response.content
    assert "entityAssessmentEntityLockedByAudit" in str(response.json())
    assert not _respondent_groups(other).filter(folder=workspace).exists()
    assessment.refresh_from_db()
    assert str(assessment.entity_id) != other_id
