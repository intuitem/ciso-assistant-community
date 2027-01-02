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
    RequirementAssessment,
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

    def test_linked_audit_cannot_leave_its_workspace(self, setup):
        domain, client, vendor, assessment = setup
        audit = assessment.compliance_assessment
        workspace = audit.folder

        response = client.patch(
            f"/api/compliance-assessments/{audit.id}/",
            {"folder": str(domain.id)},
            format="json",
        )

        assert response.status_code == 400
        assert "linkedAuditCannotLeaveThirdPartyWorkspace" in str(response.json())
        assert ComplianceAssessment.objects.get(pk=audit.id).folder == workspace
        assert (
            _client(vendor).get(f"/api/compliance-assessments/{audit.id}/").status_code
            == 200
        )

    def test_audit_whose_assessment_is_gone_cannot_leave_its_workspace(self, setup):
        domain, client, vendor, assessment = setup
        audit = assessment.compliance_assessment
        workspace = audit.folder
        assignment = audit.requirement_assignments.get()
        # Deleting the entity takes its assessments with it and keeps the audit,
        # with the third party's contact still on its assignment.
        assert (
            client.delete(f"/api/entities/{assessment.entity_id}/").status_code == 204
        )
        assert not EntityAssessment.objects.filter(pk=assessment.pk).exists()

        response = client.patch(
            f"/api/compliance-assessments/{audit.id}/",
            {"folder": str(domain.id)},
            format="json",
        )

        # Moved, it would leave that assignment and its answers in the workspace,
        # where the contact could still read and answer them.
        assert response.status_code == 400
        assert "linkedAuditCannotLeaveThirdPartyWorkspace" in str(response.json())
        audit.refresh_from_db()
        assert audit.folder == workspace
        assert assignment.actor.filter(user=vendor).exists()

    def test_linked_audit_cannot_leave_its_workspace_by_batch_action(self, setup):
        domain, client, _, assessment = setup
        audit = assessment.compliance_assessment
        workspace = audit.folder

        response = client.post(
            "/api/compliance-assessments/batch-action/",
            {
                "action": "change_folder",
                "ids": [str(audit.id)],
                "value": str(domain.id),
            },
            format="json",
        )

        assert response.status_code == 200
        assert response.json()["succeeded"] == []
        (failed,) = response.json()["failed"]
        assert "linkedAuditCannotLeaveThirdPartyWorkspace" in str(failed["error"])
        assert ComplianceAssessment.objects.get(pk=audit.id).folder == workspace

    def test_linked_audit_cannot_follow_a_perimeter_out_of_its_workspace(self, setup):
        domain, client, _, assessment = setup
        audit = assessment.compliance_assessment
        workspace = audit.folder
        perimeter = Perimeter.objects.create(name="In the domain", folder=domain)

        # update() files an audit under the folder of a submitted perimeter.
        response = client.patch(
            f"/api/compliance-assessments/{audit.id}/",
            {"perimeter": str(perimeter.id)},
            format="json",
        )

        assert response.status_code == 400
        assert "linkedAuditCannotLeaveThirdPartyWorkspace" in str(response.json())
        assert ComplianceAssessment.objects.get(pk=audit.id).folder == workspace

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

        # A linked audit cannot leave its workspace any more; should one be found
        # outside anyway, the grant must not follow it into the domain.
        assert grant_respondent_access(assessment) is None
        assert not _respondent_groups(vendor).filter(folder=domain).exists()
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit_id
        assert (
            _client(vendor).get(f"/api/evidences/{internal_evidence.id}/").status_code
            == 404
        )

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
class TestRepresentativesLeftOutOfTheWorkspace:
    def test_sending_the_questionnaire_lets_them_in(self, setup):
        _, client, vendor, assessment = setup
        audit = assessment.compliance_assessment
        _respondent_groups(vendor).get().user_set.remove(vendor)
        url = f"/api/compliance-assessments/{audit.id}/"
        assert _client(vendor).get(url).status_code == 404

        response = client.post(f"{url}mailing/")

        assert response.status_code == 200, response.content
        assert _client(vendor).get(url).status_code == 200

    def test_a_new_round_lets_them_in(self, setup):
        _, client, vendor, assessment = setup
        _respondent_groups(vendor).get().user_set.remove(vendor)

        response = client.post(
            f"/api/entity-assessments/{assessment.id}/clone/",
            {"name": "Q2", "version": "2.0"},
            format="json",
        )

        assert response.status_code == 201, response.content
        audit_id = response.json()["compliance_assessment"]
        assert (
            _client(vendor).get(f"/api/compliance-assessments/{audit_id}/").status_code
            == 200
        )


@pytest.mark.django_db
class TestAnswersLeaveByCloning:
    """A questionnaire stays in its workspace; "Clone audit" is how its answers
    are kept in a domain."""

    def _clone(self, setup):
        domain, client, _, assessment = setup
        audit = assessment.compliance_assessment
        answered = audit.requirement_assessments.get()
        answered.result = "compliant"
        answered.respondent_alignment = "yes"
        answered.save(update_fields=["result", "respondent_alignment"])
        proof = Evidence.objects.create(name="Vendor proof", folder=audit.folder)
        answered.evidences.add(proof)

        response = client.post(
            "/api/compliance-assessments/",
            {
                "name": "Kept answers",
                "folder": str(domain.id),
                "framework": str(audit.framework_id),
                "baseline": str(audit.id),
            },
            format="json",
        )

        assert response.status_code == 201, response.content
        return ComplianceAssessment.objects.get(name="Kept answers"), proof

    def test_a_questionnaire_is_cloned_into_a_domain(self, setup):
        domain, _, vendor, assessment = setup
        audit = assessment.compliance_assessment
        workspace = audit.folder

        clone, proof = self._clone(setup)

        assert clone.folder == domain
        copied = clone.requirement_assessments.get()
        assert copied.result == "compliant"
        # With what the third party answered, not only the result drawn from it.
        assert copied.respondent_alignment == "yes"
        # Evidence is linked, not copied: it stays in the workspace.
        assert list(copied.evidences.all()) == [proof]
        # An internal audit: nobody from the third party is on it or can open it.
        assert not clone.authors.exists()
        assert not clone.requirement_assignments.exists()
        assert not EntityAssessment.objects.filter(compliance_assessment=clone).exists()
        vendor_client = _client(vendor)
        assert (
            vendor_client.get(f"/api/compliance-assessments/{clone.id}/").status_code
            == 404
        )
        # The questionnaire itself is untouched.
        assessment.refresh_from_db()
        assert assessment.compliance_assessment_id == audit.id
        assert ComplianceAssessment.objects.get(pk=audit.id).folder == workspace
        assert (
            vendor_client.get(f"/api/compliance-assessments/{audit.id}/").status_code
            == 200
        )

    def test_a_clone_outlives_the_workspace_without_its_evidence(self, setup):
        _, client, _, assessment = setup
        clone, proof = self._clone(setup)

        response = client.delete(f"/api/entity-assessments/{assessment.id}/")

        assert response.status_code == 204, response.content
        assert clone.requirement_assessments.get().result == "compliant"
        assert not Evidence.objects.filter(pk=proof.pk).exists()


@pytest.mark.django_db
class TestAssignmentsNobodyHolds:
    def test_sending_an_audit_nobody_holds_reports_it(self, setup):
        domain, client, _, assessment = setup
        audit = ComplianceAssessment.objects.create(
            name="Internal",
            folder=domain,
            framework=assessment.compliance_assessment.framework,
        )
        assignment = RequirementAssignment.objects.create(
            compliance_assessment=audit,
            folder=domain,
            status=RequirementAssignment.Status.SUBMITTED,
        )

        response = client.post(f"/api/compliance-assessments/{audit.id}/mailing/")

        # An assignment nobody holds is no better than none.
        assert response.json() == {"started": 0, "warning": ["noAssigneeToNotify"]}
        assignment.refresh_from_db()
        assert assignment.status == RequirementAssignment.Status.SUBMITTED

    def test_representatives_are_put_back_on_every_assignment_nobody_holds(self, setup):
        from core.utils import ensure_audit_assignment

        _, _, vendor, assessment = setup
        audit = assessment.compliance_assessment
        first = audit.requirement_assignments.get()
        second = RequirementAssignment.objects.create(
            compliance_assessment=audit,
            folder=audit.folder,
            status=RequirementAssignment.Status.SUBMITTED,
        )
        first.actor.clear()

        ensure_audit_assignment(audit)

        # An audit split in several assignments: each gets its holders back.
        assert list(first.actor.all()) == [vendor.actor]
        assert list(second.actor.all()) == [vendor.actor]
        second.refresh_from_db()
        assert second.status == RequirementAssignment.Status.SUBMITTED

    def test_representatives_are_put_back_on_an_assignment_nobody_holds(self, setup):
        from core.utils import ensure_audit_assignment

        _, _, vendor, assessment = setup
        audit = assessment.compliance_assessment
        assignment = audit.requirement_assignments.get()
        assignment.status = RequirementAssignment.Status.IN_PROGRESS
        assignment.save(update_fields=["status"])
        # As when every representative was taken off the assessment for a while.
        assignment.actor.clear()

        ensure_audit_assignment(audit)

        assignment.refresh_from_db()
        assert list(assignment.actor.all()) == [vendor.actor]
        assert assignment.status == RequirementAssignment.Status.IN_PROGRESS

    @pytest.mark.parametrize("started", [False, True])
    def test_linking_an_audit_brings_its_assignment_into_the_workspace(
        self, setup, started
    ):
        domain, client, vendor, assessment = setup
        framework = assessment.compliance_assessment.framework
        created = client.post(
            "/api/compliance-assessments/",
            {
                "name": "Internal",
                "folder": str(domain.id),
                "framework": str(framework.id),
            },
            format="json",
        )
        assert created.status_code == 201, created.content
        audit = ComplianceAssessment.objects.get(name="Internal")
        assignment = RequirementAssignment.objects.create(
            compliance_assessment=audit,
            folder=domain,
            status=RequirementAssignment.Status.IN_PROGRESS
            if started
            else RequirementAssignment.Status.DRAFT,
        )
        assignment.requirement_assessments.set(audit.requirement_assessments.all())
        second_round = client.post(
            "/api/entity-assessments/",
            {
                "name": "Q2",
                "folder": str(domain.id),
                "entity": str(assessment.entity_id),
                "representatives": [str(vendor.id)],
            },
            format="json",
        )
        assert second_round.status_code == 201, second_round.content

        response = client.patch(
            f"/api/entity-assessments/{second_round.json()['id']}/",
            {"link_audit": str(audit.id)},
            format="json",
        )

        assert response.status_code == 200, response.content
        audit.refresh_from_db()
        workspace = audit.folder
        assert workspace.content_type == Folder.ContentType.ENCLAVE
        assert _respondent_groups(vendor).filter(folder=workspace).exists()
        # The assignment comes along: it is what the emailed link opens, and a
        # respondent's rights stop at the workspace.
        assignment.refresh_from_db()
        assert assignment.folder == workspace
        assert list(assignment.actor.all()) == [vendor.actor]
        if started:
            assert assignment.status == RequirementAssignment.Status.IN_PROGRESS
        assert (
            _client(vendor).get(f"/api/compliance-assessments/{audit.id}/").status_code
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
def test_migration_reports_third_parties_outside_workspaces(setup, caplog):
    from django.apps import apps

    domain, _, vendor, _ = setup
    # Allowed until third parties were limited to respondent groups.
    UserGroup.objects.get(folder=domain, name="BI-UG-AUD").user_set.add(vendor)

    with caplog.at_level("WARNING"):
        _iam_migration().report_third_parties_outside_enclaves(apps, None)

    assert str(vendor.pk) in caplog.text
    # Reported only: nothing is removed.
    assert UserGroup.objects.filter(
        folder=domain, name="BI-UG-AUD", user=vendor
    ).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("rows_left_behind", [True, False])
def test_startup_returns_a_linked_audit_to_its_workspace(setup, rows_left_behind):
    from core.startup import normalize_third_party_workspaces

    domain, _, vendor, assessment = setup
    audit = assessment.compliance_assessment
    workspace = audit.folder
    assignment = audit.requirement_assignments.get()
    assignment.status = RequirementAssignment.Status.IN_PROGRESS
    assignment.save(update_fields=["status"])
    # What saving the audit's form did in earlier versions: the audit followed its
    # perimeter into the domain, with its requirement assessments and nothing else.
    perimeter = Perimeter.objects.create(name="Perimeter", folder=domain)
    ComplianceAssessment.objects.filter(pk=audit.pk).update(
        folder=domain, perimeter=perimeter
    )
    RequirementAssessment.objects.filter(compliance_assessment=audit).update(
        folder=domain
    )
    if not rows_left_behind:
        RequirementAssignment.objects.filter(pk=assignment.pk).update(folder=domain)
    assert (
        _client(vendor).get(f"/api/compliance-assessments/{audit.id}/").status_code
        == 404
    )

    normalize_third_party_workspaces()

    assessment.refresh_from_db()
    audit.refresh_from_db()
    assert assessment.compliance_assessment == audit
    if rows_left_behind:
        # Its own rows still said which workspace it came from.
        assert audit.folder == workspace
    else:
        assert audit.folder.content_type == Folder.ContentType.ENCLAVE
        assert audit.folder.parent_folder == domain
    # No perimeter left to pull it out again on its next save.
    assert audit.perimeter is None
    assert set(audit.requirement_assessments.values_list("folder", flat=True)) == {
        audit.folder_id
    }
    # Nothing is lost: the assignment, its status and its holder.
    assignment.refresh_from_db()
    assert assignment.folder == audit.folder
    assert assignment.status == RequirementAssignment.Status.IN_PROGRESS
    assert list(assignment.actor.all()) == [vendor.actor]
    # And the third party opens it again, through the workspace only.
    assert set(_respondent_groups(vendor).values_list("folder", flat=True)) == {
        workspace.id,
        audit.folder_id,
    }
    assert (
        _client(vendor).get(f"/api/compliance-assessments/{audit.id}/").status_code
        == 200
    )


@pytest.mark.django_db
def test_startup_leaves_an_audit_in_its_workspace_alone(setup):
    from tprm.services import return_audits_to_workspaces

    _, _, vendor, assessment = setup
    audit = assessment.compliance_assessment
    workspace = audit.folder

    assert return_audits_to_workspaces() == []

    audit.refresh_from_db()
    assert audit.folder == workspace
    assert audit.requirement_assignments.filter(actor__user=vendor).exists()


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
