"""Respondents of a third-party questionnaire get a recursive role on the folder of
its audit, so that folder must always be the third-party workspace (enclave)."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import ComplianceAssessment, Evidence, Framework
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

    def test_no_grant_when_the_audit_is_outside_a_workspace(self, setup):
        domain, _, vendor, assessment = setup
        internal_evidence = Evidence.objects.create(name="Internal", folder=domain)
        # An audit placed outside a workspace by any other means (older data,
        # direct database edits): the grant must not follow it into the domain.
        ComplianceAssessment.objects.filter(
            pk=assessment.compliance_assessment_id
        ).update(folder=domain)
        assessment.refresh_from_db()

        assert grant_respondent_access(assessment) is None
        assert not _respondent_groups(vendor).filter(folder=domain).exists()
        assessment.refresh_from_db()
        assert assessment.compliance_assessment is None
        assert (
            _client(vendor).get(f"/api/evidences/{internal_evidence.id}/").status_code
            == 404
        )

    def test_representatives_saved_again_outside_a_workspace(self, setup):
        domain, client, vendor, assessment = setup
        ComplianceAssessment.objects.filter(
            pk=assessment.compliance_assessment_id
        ).update(folder=domain)

        response = client.patch(
            f"/api/entity-assessments/{assessment.id}/",
            {"representatives": [str(vendor.id)]},
            format="json",
        )

        assert response.status_code == 200, response.content
        assert not _respondent_groups(vendor).filter(folder=domain).exists()
        assessment.refresh_from_db()
        assert assessment.compliance_assessment is None


@pytest.mark.django_db
def test_migration_removes_respondent_groups_outside_workspaces(setup):
    from importlib import import_module

    from django.apps import apps

    from iam.models import Role, RoleAssignment

    domain, _, vendor, assessment = setup
    workspace = assessment.compliance_assessment.folder
    leaked = UserGroup.objects.create(
        name=UserGroupCodename.THIRD_PARTY_RESPONDENT.value, folder=domain, builtin=True
    )
    assignment = _leaked_assignment(leaked, domain)
    leaked.user_set.add(vendor)

    import_module(
        "iam.migrations.0038_remove_respondent_groups_outside_enclaves"
    ).remove_respondent_groups_outside_enclaves(apps, None)

    assert not UserGroup.objects.filter(pk=leaked.pk).exists()
    assert not RoleAssignment.objects.filter(pk=assignment.pk).exists()
    assert list(_respondent_groups(vendor).values_list("folder", flat=True)) == [
        workspace.id
    ]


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
