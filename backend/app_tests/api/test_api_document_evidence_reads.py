"""What reads evidence, and who sees it, once a document has its evidence:
coverage and the "has evidence" flag count only evidence that holds something,
and the evidence of a draft is hidden from those who cannot read the draft.

See documentation/architecture/decisions/published-documents-count-as-evidence.md.
"""

import json

import pytest
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    EvidenceRevision,
    Framework,
    Perimeter,
    RequirementAssessment,
    RequirementNode,
)
from core.utils import RoleCodename
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, Role, RoleAssignment, User

pytestmark = pytest.mark.django_db


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def grant(user, folder, codenames=None, role=None, perimeter=None):
    """A recursive role assignment on `folder`, limited to `perimeter`."""
    if role is None:
        role = Role.objects.create(name=f"role-{user.email}", folder=folder)
        role.permissions.set(Permission.objects.filter(codename__in=codenames))
    RoleAssignment.objects.create(
        user=user, role=role, folder=folder, is_recursive=True
    ).perimeter_folders.add(perimeter or folder)


def new_document(folder, name, published):
    container = DocumentContainer.objects.create(name=name, folder=folder)
    document = ManagedDocument.objects.create(container=container, folder=folder)
    if published:
        DocumentRevision.objects.create(
            document=document,
            folder=folder,
            status=DocumentRevision.Status.VALIDATED,
            content="Text",
        ).publish()
    return Evidence.objects.get(document=container)


@pytest.fixture
def setup():
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        parent_folder=root, name="Own", content_type=Folder.ContentType.DOMAIN
    )
    admin = User.objects.create_superuser("reads-admin@tests.com")
    return {
        "root": root,
        "domain": domain,
        "admin": client_of(admin),
        "published": new_document(domain, "Access policy", published=True),
        "draft": new_document(domain, "Draft policy", published=False),
    }


@pytest.fixture
def audit(setup):
    domain = setup["domain"]
    framework = Framework.objects.create(name="Reads", folder=domain)
    perimeter = Perimeter.objects.create(name="Reads", folder=domain)
    assessment = ComplianceAssessment.objects.create(
        name="Reads", framework=framework, folder=domain, perimeter=perimeter
    )

    def requirement(key):
        node = RequirementNode.objects.create(
            framework=framework,
            urn=f"urn:test:risk:req_node:reads:{key}",
            ref_id=key.upper(),
            assessable=True,
            folder=domain,
        )
        return RequirementAssessment.objects.create(
            compliance_assessment=assessment, requirement=node, folder=domain
        )

    return assessment, requirement


def coverage(setup, assessment):
    res = setup["admin"].get(
        f"/api/compliance-assessments/{assessment.id}/evidence_coverage/"
    )
    assert res.status_code == 200, res.json()
    return res.json()


def flags(setup, assessment):
    res = setup["admin"].get(f"/api/compliance-assessments/{assessment.id}/tree/")
    assert res.status_code == 200, res.json()
    return json.dumps(res.json()).count('"has_evidence"')


class TestCoverageNeedsContent:
    def test_an_empty_collected_evidence_does_not_cover(self, setup, audit):
        assessment, requirement = audit
        empty = Evidence.objects.create(name="Declared", folder=setup["domain"])
        requirement("a").evidences.add(empty)

        assert coverage(setup, assessment)["with_evidence"] == 0
        assert flags(setup, assessment) == 0

    def test_a_collected_evidence_with_a_link_covers(self, setup, audit):
        assessment, requirement = audit
        filled = Evidence.objects.create(name="Report", folder=setup["domain"])
        EvidenceRevision.objects.create(evidence=filled, link="https://example.com/r")
        requirement("a").evidences.add(filled)

        data = coverage(setup, assessment)
        assert (data["with_evidence"], data["direct_only"]) == (1, 1)
        assert flags(setup, assessment) == 1

    def test_only_the_newest_revision_counts(self, setup, audit):
        assessment, requirement = audit
        evidence = Evidence.objects.create(name="Report", folder=setup["domain"])
        EvidenceRevision.objects.create(evidence=evidence, link="https://example.com/r")
        EvidenceRevision.objects.create(evidence=evidence, version=2)
        requirement("a").evidences.add(evidence)

        assert coverage(setup, assessment)["with_evidence"] == 0

    def test_a_published_document_covers_directly(self, setup, audit):
        assessment, requirement = audit
        requirement("a").evidences.add(setup["published"])

        data = coverage(setup, assessment)
        assert (data["with_evidence"], data["direct_only"]) == (1, 1)
        assert flags(setup, assessment) == 1

    def test_a_draft_proves_nothing(self, setup, audit):
        assessment, requirement = audit
        requirement("a").evidences.add(setup["draft"])
        control = AppliedControl.objects.create(name="MFA", folder=setup["domain"])
        control.evidences.add(setup["draft"])
        requirement("b").applied_controls.add(control)

        data = coverage(setup, assessment)
        assert (data["with_evidence"], data["without_evidence"]) == (0, 2)
        assert flags(setup, assessment) == 0

    def test_a_published_document_on_a_control_covers_indirectly(self, setup, audit):
        assessment, requirement = audit
        control = AppliedControl.objects.create(name="MFA", folder=setup["domain"])
        control.evidences.add(setup["published"])
        requirement("a").applied_controls.add(control)
        requirement("b")

        data = coverage(setup, assessment)
        assert (data["with_evidence"], data["indirect_only"]) == (1, 1)
        assert data["without_evidence"] == 1
        assert flags(setup, assessment) == 1

    def test_the_status_breakdown_still_lists_every_attached_evidence(
        self, setup, audit
    ):
        assessment, requirement = audit
        requirement("a").evidences.add(setup["draft"], setup["published"])

        assert coverage(setup, assessment)["evidence_status_distribution"] == {
            "draft": 1,
            "approved": 1,
        }


EVIDENCE_ONLY = ["view_folder", "view_evidence", "view_appliedcontrol"]


def listed(client):
    res = client.get("/api/evidences/")
    assert res.status_code == 200, res.json()
    return {row["name"] for row in res.json()["results"]}


class TestDraftsAreHidden:
    def test_without_a_document_permission_a_draft_is_not_listed(self, setup):
        user = User.objects.create_user("evidence-only@tests.com")
        grant(user, setup["domain"], EVIDENCE_ONLY)

        assert listed(client_of(user)) == {"Access policy"}

    def test_published_only_read_does_not_show_a_draft(self, setup):
        user = User.objects.create_user("published-only@tests.com")
        grant(
            user,
            setup["domain"],
            [*EVIDENCE_ONLY, "view_published_documentcontainer"],
        )

        assert listed(client_of(user)) == {"Access policy"}

    def test_a_draft_cannot_be_opened_or_changed(self, setup):
        user = User.objects.create_user("evidence-editor@tests.com")
        grant(user, setup["domain"], [*EVIDENCE_ONLY, "change_evidence"])
        client = client_of(user)
        draft = setup["draft"]

        assert client.get(f"/api/evidences/{draft.id}/").status_code in (403, 404)
        res = client.patch(
            f"/api/evidences/{draft.id}/", {"applied_controls": []}, format="json"
        )
        assert res.status_code in (403, 404)
        assert not RoleAssignment.is_object_readable(user, Evidence, draft.id)
        assert RoleAssignment.is_object_readable(user, Evidence, setup["published"].id)

    def test_a_draft_cannot_be_linked_by_someone_who_cannot_read_it(self, setup):
        user = User.objects.create_user("control-editor@tests.com")
        grant(user, setup["domain"], [*EVIDENCE_ONLY, "change_appliedcontrol"])
        control = AppliedControl.objects.create(name="MFA", folder=setup["domain"])

        res = client_of(user).patch(
            f"/api/applied-controls/{control.id}/",
            {"evidences": [str(setup["draft"].id)]},
            format="json",
        )
        assert res.status_code == 403, res.json()
        assert not control.evidences.exists()

    def test_attached_to_a_control_it_shows_as_a_hidden_item(self, setup):
        user = User.objects.create_user("control-reader@tests.com")
        grant(user, setup["domain"], EVIDENCE_ONLY)
        control = AppliedControl.objects.create(name="MFA", folder=setup["domain"])
        control.evidences.add(setup["draft"], setup["published"])

        res = client_of(user).get(f"/api/applied-controls/{control.id}/")
        assert res.status_code == 200, res.json()
        body = json.dumps(res.json())
        assert "Access policy" in body
        assert "Draft policy" not in body

    def test_a_reader_of_documents_sees_the_draft(self, setup):
        user = User.objects.create_user("analyst@tests.com")
        grant(
            user,
            setup["root"],
            role=Role.objects.get(name=RoleCodename.ANALYST.value),
            perimeter=setup["domain"],
        )

        assert listed(client_of(user)) == {"Access policy", "Draft policy"}

    def test_reading_documents_elsewhere_does_not_show_it(self, setup):
        other = Folder.objects.create(
            parent_folder=setup["root"],
            name="Other",
            content_type=Folder.ContentType.DOMAIN,
        )
        user = User.objects.create_user("two-domains@tests.com")
        grant(user, setup["domain"], EVIDENCE_ONLY)
        grant(user, other, ["view_folder", "view_documentcontainer"])

        assert listed(client_of(user)) == {"Access policy"}

    def test_seeing_all_evidence_from_the_root_does_not_show_it(self, setup):
        # The view-all shortcut of lists must not skip the rule.
        user = User.objects.create_user("root-evidence@tests.com")
        grant(user, setup["root"], EVIDENCE_ONLY)

        assert listed(client_of(user)) == {"Access policy"}

    def test_an_administrator_sees_everything(self, setup):
        assert listed(setup["admin"]) == {"Access policy", "Draft policy"}

    def test_it_becomes_visible_once_published(self, setup):
        user = User.objects.create_user("later@tests.com")
        grant(user, setup["domain"], EVIDENCE_ONLY)
        document = setup["draft"].document.documents.get()
        DocumentRevision.objects.create(
            document=document,
            folder=document.folder,
            status=DocumentRevision.Status.VALIDATED,
            content="Text",
        ).publish()

        assert listed(client_of(user)) == {"Access policy", "Draft policy"}
