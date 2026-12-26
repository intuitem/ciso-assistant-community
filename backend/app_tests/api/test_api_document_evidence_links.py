"""One list on applied controls and policies: a document is attached through
its evidence, and the fields that carried the former links are views of it.

See documentation/architecture/decisions/published-documents-count-as-evidence.md.
"""

import json

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from rest_framework.test import APIClient

from core.models import AppliedControl, Evidence, EvidenceRevision, Policy
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, Role, RoleAssignment, User

pytestmark = pytest.mark.django_db

CONTROLS = "/api/applied-controls/"
DOCUMENTS = "/api/document-containers/"


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def document(folder, name, document_type="policy"):
    return DocumentContainer.objects.create(
        name=name, folder=folder, document_type=document_type
    )


def ids(rows):
    return {str(row["id"]) for row in rows}


@pytest.fixture
def setup():
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        parent_folder=root, name="Own", content_type=Folder.ContentType.DOMAIN
    )
    return {
        "root": root,
        "domain": domain,
        "client": client_of(User.objects.create_superuser("links-admin@tests.com")),
        "control": AppliedControl.objects.create(name="MFA", folder=domain),
        "policy": Policy.objects.create(name="Access policy", folder=domain),
        "procedure": document(domain, "Access procedure", "procedure"),
    }


class TestControlDocumentsIsAView:
    def test_attaching_a_document_attaches_its_evidence(self, setup):
        control, procedure = setup["control"], setup["procedure"]
        res = setup["client"].patch(
            f"{CONTROLS}{control.id}/",
            {"control_documents": [str(procedure.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert list(control.evidences.all()) == [procedure.evidence]
        assert list(control.control_documents.all()) == [procedure]

    def test_attaching_its_evidence_shows_the_document(self, setup):
        control, procedure = setup["control"], setup["procedure"]
        control.evidences.add(procedure.evidence)

        data = setup["client"].get(f"{CONTROLS}{control.id}/object/").json()
        assert data["control_documents"] == [str(procedure.id)]

    def test_detaching_a_document_detaches_its_evidence_only(self, setup):
        control, procedure = setup["control"], setup["procedure"]
        report = Evidence.objects.create(name="Report", folder=setup["domain"])
        control.evidences.add(procedure.evidence, report)

        res = setup["client"].patch(
            f"{CONTROLS}{control.id}/", {"control_documents": []}, format="json"
        )
        assert res.status_code == 200, res.json()
        assert list(control.evidences.all()) == [report]

    def test_a_list_sent_back_unchanged_leaves_evidence_in_charge(self, setup):
        # A form resends every field: removing the document's evidence from the
        # evidence list must not be undone by the unchanged list of documents.
        control, procedure = setup["control"], setup["procedure"]
        control.evidences.add(procedure.evidence)

        res = setup["client"].patch(
            f"{CONTROLS}{control.id}/",
            {"evidences": [], "control_documents": [str(procedure.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert not control.evidences.exists()

    def test_a_control_can_be_created_with_documents(self, setup):
        res = setup["client"].post(
            CONTROLS,
            {
                "name": "Backups",
                "folder": str(setup["domain"].id),
                "control_documents": [str(setup["procedure"].id)],
            },
            format="json",
        )
        assert res.status_code == 201, res.json()
        created = AppliedControl.objects.get(id=res.json()["id"])
        assert list(created.evidences.all()) == [setup["procedure"].evidence]

    def test_a_published_document_attached_this_way_holds_content(self, setup):
        control, procedure = setup["control"], setup["procedure"]
        version = ManagedDocument.objects.create(
            container=procedure, folder=setup["domain"]
        )
        DocumentRevision.objects.create(
            document=version,
            folder=setup["domain"],
            status=DocumentRevision.Status.VALIDATED,
            content="Text",
        ).publish()
        procedure.attach_to([control])

        assert EvidenceRevision.evidence_ids_with_content(
            control.evidences.values_list("id", flat=True)
        ) == {procedure.evidence.id}

    def test_attaching_a_document_needs_to_see_it(self, setup):
        elsewhere = Folder.objects.create(
            parent_folder=setup["root"],
            name="Elsewhere",
            content_type=Folder.ContentType.DOMAIN,
        )
        hidden = document(elsewhere, "Hidden policy")
        user = User.objects.create_user("control-editor@tests.com")
        role = Role.objects.create(name="control-editor", folder=setup["domain"])
        role.permissions.set(
            Permission.objects.filter(
                codename__in=[
                    "view_folder",
                    "view_appliedcontrol",
                    "change_appliedcontrol",
                ]
            )
        )
        RoleAssignment.objects.create(
            user=user, role=role, folder=setup["domain"], is_recursive=True
        ).perimeter_folders.add(setup["domain"])

        res = client_of(user).patch(
            f"{CONTROLS}{setup['control'].id}/",
            {"control_documents": [str(hidden.id)]},
            format="json",
        )
        assert res.status_code == 403, res.json()
        assert not setup["control"].evidences.exists()


class TestTheDocumentSide:
    def test_its_lists_keep_policies_apart(self, setup):
        procedure = setup["procedure"]
        procedure.attach_to([setup["control"], setup["policy"]])

        data = setup["client"].get(f"{DOCUMENTS}{procedure.id}/").json()
        assert ids(data["applied_controls"]) == {str(setup["control"].id)}
        assert ids(data["policies"]) == {str(setup["policy"].id)}

    def test_writing_its_lists_attaches_its_evidence(self, setup):
        procedure, control, policy = (
            setup["procedure"],
            setup["control"],
            setup["policy"],
        )
        res = setup["client"].patch(
            f"{DOCUMENTS}{procedure.id}/",
            {"applied_controls": [str(control.id)], "policies": [str(policy.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert set(
            procedure.evidence.applied_controls.values_list("id", flat=True)
        ) == {
            control.id,
            policy.id,
        }

    def test_emptying_one_list_leaves_the_other(self, setup):
        procedure, control, policy = (
            setup["procedure"],
            setup["control"],
            setup["policy"],
        )
        procedure.attach_to([control, policy])

        res = setup["client"].patch(
            f"{DOCUMENTS}{procedure.id}/", {"applied_controls": []}, format="json"
        )
        assert res.status_code == 200, res.json()
        assert list(procedure.evidence.applied_controls.all()) == [
            AppliedControl.objects.get(id=policy.id)
        ]

    def test_a_document_can_be_created_attached(self, setup):
        res = setup["client"].post(
            DOCUMENTS,
            {
                "name": "Backup procedure",
                "folder": str(setup["domain"].id),
                "document_type": "procedure",
                "applied_controls": [str(setup["control"].id)],
            },
            format="json",
        )
        assert res.status_code == 201, res.json()
        created = DocumentContainer.objects.get(id=res.json()["id"])
        assert list(setup["control"].evidences.all()) == [created.evidence]

    def test_documents_are_listed_by_control_or_policy(self, setup):
        procedure = setup["procedure"]
        other = document(setup["domain"], "Unrelated")
        procedure.attach_to([setup["control"], setup["policy"]])

        for parameter, target in (
            ("applied_controls", setup["control"]),
            ("policies", setup["policy"]),
            ("applied_controls", setup["policy"]),
        ):
            res = setup["client"].get(f"{DOCUMENTS}?{parameter}={target.id}")
            assert res.status_code == 200, res.json()
            assert ids(res.json()["results"]) == {str(procedure.id)}, parameter
        assert other.evidence is not None

    def test_a_control_the_reader_cannot_see_is_masked(self, setup):
        elsewhere = Folder.objects.create(
            parent_folder=setup["root"],
            name="Elsewhere",
            content_type=Folder.ContentType.DOMAIN,
        )
        hidden = AppliedControl.objects.create(name="Secret control", folder=elsewhere)
        procedure = setup["procedure"]
        procedure.attach_to([setup["control"], hidden])
        user = User.objects.create_user("document-reader@tests.com")
        role = Role.objects.create(name="document-reader", folder=setup["domain"])
        role.permissions.set(
            Permission.objects.filter(
                codename__in=[
                    "view_folder",
                    "view_documentcontainer",
                    "view_appliedcontrol",
                ]
            )
        )
        RoleAssignment.objects.create(
            user=user, role=role, folder=setup["domain"], is_recursive=True
        ).perimeter_folders.add(setup["domain"])

        res = client_of(user).get(f"{DOCUMENTS}{procedure.id}/")
        assert res.status_code == 200, res.json()
        body = json.dumps(res.json())
        assert "MFA" in body
        assert "Secret control" not in body


class TestThePolicyText:
    def create_text(self, setup, **extra):
        return setup["client"].post(
            "/api/managed-documents/",
            {"policy": str(setup["policy"].id), "locale": "en", **extra},
            format="json",
        )

    def text_documents(self, setup):
        res = setup["client"].get(
            f"/api/managed-documents/?container__policies={setup['policy'].id}"
        )
        assert res.status_code == 200, res.json()
        return res.json()["results"]

    def test_created_from_the_policy_it_is_attached_to_it(self, setup):
        res = self.create_text(setup)
        assert res.status_code == 201, res.json()
        text = DocumentContainer.text_of(setup["policy"])

        assert text is not None
        assert text.document_type == "policy"
        assert list(setup["policy"].evidences.all()) == [text.evidence]
        assert ids(self.text_documents(setup)) == {res.json()["id"]}

    def test_a_second_language_joins_the_same_text(self, setup):
        self.create_text(setup)
        res = self.create_text(setup, locale="fr")
        assert res.status_code == 201, res.json()

        assert DocumentContainer.objects.filter(document_type="policy").count() == 1
        assert len(self.text_documents(setup)) == 2

    def test_a_procedure_attached_first_is_not_the_text(self, setup):
        setup["procedure"].attach_to([setup["policy"]])
        assert DocumentContainer.text_of(setup["policy"]) is None
        assert self.text_documents(setup) == []

        self.create_text(setup)
        text = DocumentContainer.text_of(setup["policy"])
        assert text is not None and text != setup["procedure"]

    def test_with_two_policy_documents_the_first_attached_is_the_text(self, setup):
        self.create_text(setup)
        text = DocumentContainer.text_of(setup["policy"])
        other = document(setup["domain"], "Group policy")
        other.attach_to([setup["policy"]])

        assert DocumentContainer.text_of(setup["policy"]) == text
        assert setup["policy"].evidences.count() == 2

    def test_the_text_of_a_policy_is_of_type_policy(self, setup):
        res = self.create_text(setup, document_type="procedure")
        assert res.status_code == 400, res.json()
        assert DocumentContainer.text_of(setup["policy"]) is None


class TestUpgrade:
    def test_the_former_links_become_evidence_links(self, transactional_db):
        domain = Folder.objects.create(
            parent_folder=Folder.get_root_folder(),
            name="Upgraded",
            content_type=Folder.ContentType.DOMAIN,
        )
        control = AppliedControl.objects.create(name="MFA", folder=domain)
        policy = Policy.objects.create(name="Access policy", folder=domain)
        text = document(domain, "Access policy")
        other_policy_document = document(domain, "Group policy")
        procedure = document(domain, "Access procedure", "procedure")

        executor = MigrationExecutor(connection)
        before = [
            ("doc_management", "0009_published_read_permission"),
            ("core", "0218_data_backfill_document_evidence"),
        ]
        executor.migrate(before)
        try:
            former = executor.loader.project_state(before).apps.get_model(
                "doc_management", "DocumentContainer"
            )
            # A document attached to the policy before its own text was linked.
            former.applied_controls.through.objects.create(
                documentcontainer_id=other_policy_document.id,
                appliedcontrol_id=policy.id,
            )
            former.applied_controls.through.objects.create(
                documentcontainer_id=procedure.id, appliedcontrol_id=control.id
            )
            former.policies.through.objects.create(
                documentcontainer_id=text.id, policy_id=policy.id
            )
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())

        assert list(control.evidences.all()) == [procedure.evidence]
        assert set(policy.evidences.all()) == {
            text.evidence,
            other_policy_document.evidence,
        }
        # The policy's own document stays its text.
        assert DocumentContainer.text_of(policy) == text
        assert list(control.control_documents.all()) == [procedure]
