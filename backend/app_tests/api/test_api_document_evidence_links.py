"""One list on applied controls and policies: a document is attached through
its evidence, and the fields that carried the former links are views of it.

See documentation/architecture/decisions/published-documents-count-as-evidence.md.
"""

import json

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from rest_framework.test import APIClient, APIRequestFactory

from core.models import AppliedControl, Evidence, EvidenceRevision, Policy
from core.serializers import PolicyWriteSerializer
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, Role, RoleAssignment, User, UserGroup

pytestmark = pytest.mark.django_db

CONTROLS = "/api/applied-controls/"
POLICIES = "/api/policies/"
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
    def test_the_lazy_picker_gets_its_type(self, setup):
        """Above a hundred documents a picker asks for this lighter list."""
        res = setup["client"].get(f"{DOCUMENTS}autocomplete/?search=Access")
        assert res.status_code == 200, res.json()
        rows = res.json()["results"] if isinstance(res.json(), dict) else res.json()
        assert [row["document_type"] for row in rows] == ["procedure"]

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
    """A policy points to the one document that is its text. Other documents
    attached to it are its evidence, like on any control."""

    def create_text(self, setup, **extra):
        return setup["client"].post(
            "/api/managed-documents/",
            {"policy": str(setup["policy"].id), "locale": "en", **extra},
            format="json",
        )

    def choose(self, setup, text, client=None):
        return (client or setup["client"]).patch(
            f"{POLICIES}{setup['policy'].id}/",
            {"document": str(text.id) if text else None},
            format="json",
        )

    def text_documents(self, setup, policy=None):
        res = setup["client"].get(
            f"/api/managed-documents/?container__policies={(policy or setup['policy']).id}"
        )
        assert res.status_code == 200, res.json()
        return res.json()["results"]

    def policy(self, setup):
        return Policy.objects.get(pk=setup["policy"].pk)

    def test_created_from_the_policy_it_becomes_its_document(self, setup):
        res = self.create_text(setup)
        assert res.status_code == 201, res.json()
        policy = self.policy(setup)

        assert policy.document is not None
        assert policy.document.document_type == "policy"
        assert list(policy.evidences.all()) == [policy.document.evidence]
        assert ids(self.text_documents(setup)) == {res.json()["id"]}

    def test_a_second_language_joins_the_same_text(self, setup):
        self.create_text(setup)
        res = self.create_text(setup, locale="fr")
        assert res.status_code == 201, res.json()

        assert DocumentContainer.objects.filter(document_type="policy").count() == 1
        assert len(self.text_documents(setup)) == 2

    def test_it_can_be_of_any_type(self, setup):
        res = self.create_text(setup, document_type="charter")
        assert res.status_code == 201, res.json()

        assert self.policy(setup).document.document_type == "charter"
        assert ids(self.text_documents(setup)) == {res.json()["id"]}

    def test_a_document_attached_as_evidence_is_not_the_text(self, setup):
        setup["procedure"].attach_to([setup["policy"]])
        assert self.policy(setup).document is None
        assert self.text_documents(setup) == []

        self.create_text(setup)
        policy = self.policy(setup)
        assert policy.document not in (None, setup["procedure"])
        assert set(policy.evidences.all()) == {
            setup["procedure"].evidence,
            policy.document.evidence,
        }

    def test_choosing_a_document_attaches_its_evidence(self, setup):
        text = document(setup["domain"], "Security policy")
        res = self.choose(setup, text)
        assert res.status_code == 200, res.json()
        policy = self.policy(setup)

        assert policy.document == text
        assert list(policy.evidences.all()) == [text.evidence]
        read = setup["client"].get(f"{POLICIES}{policy.id}/").json()
        assert read["document"]["id"] == str(text.id)

    def test_changing_it_swaps_the_evidence(self, setup):
        first = document(setup["domain"], "Security policy")
        second = document(setup["domain"], "Group policy", "charter")
        self.choose(setup, first)
        res = self.choose(setup, second)
        assert res.status_code == 200, res.json()
        policy = self.policy(setup)

        assert policy.document == second
        assert list(policy.evidences.all()) == [second.evidence]

    def test_clearing_it_detaches_the_evidence(self, setup):
        self.choose(setup, document(setup["domain"], "Security policy"))
        res = self.choose(setup, None)
        assert res.status_code == 200, res.json()
        policy = self.policy(setup)

        assert policy.document is None
        assert not policy.evidences.exists()

    def test_the_other_evidence_of_the_policy_is_left_alone(self, setup):
        minutes = Evidence.objects.create(name="Minutes", folder=setup["domain"])
        setup["policy"].evidences.add(minutes)
        setup["procedure"].attach_to([setup["policy"]])
        first = document(setup["domain"], "Security policy")
        second = document(setup["domain"], "Group policy")

        self.choose(setup, first)
        self.choose(setup, second)

        assert set(self.policy(setup).evidences.all()) == {
            minutes,
            setup["procedure"].evidence,
            second.evidence,
        }

    def test_removing_its_evidence_does_not_change_the_text(self, setup):
        text = document(setup["domain"], "Security policy")
        self.choose(setup, text)
        res = setup["client"].patch(
            f"{POLICIES}{setup['policy'].id}/", {"evidences": []}, format="json"
        )
        assert res.status_code == 200, res.json()
        policy = self.policy(setup)

        assert policy.document == text
        assert not policy.evidences.exists()

    def test_one_document_is_the_text_of_several_policies(self, setup):
        created = self.create_text(setup)
        text = self.policy(setup).document
        other = Policy.objects.create(name="Password policy", folder=setup["domain"])
        res = setup["client"].patch(
            f"{POLICIES}{other.id}/", {"document": str(text.id)}, format="json"
        )
        assert res.status_code == 200, res.json()

        assert set(text.text_of.all()) == {
            AppliedControl.objects.get(pk=setup["policy"].pk),
            AppliedControl.objects.get(pk=other.pk),
        }
        assert ids(self.text_documents(setup, other)) == {created.json()["id"]}
        assert list(other.evidences.all()) == [text.evidence]

    def test_the_texts_of_several_policies_are_listed_together(self, setup):
        first = self.create_text(setup).json()["id"]
        other = Policy.objects.create(name="Password policy", folder=setup["domain"])
        second = (
            setup["client"]
            .post(
                "/api/managed-documents/",
                {"policy": str(other.id), "locale": "en"},
                format="json",
            )
            .json()["id"]
        )
        without = Policy.objects.create(name="Remote work", folder=setup["domain"])

        def listed(*policies):
            query = "&".join(f"container__policies={p.id}" for p in policies)
            res = setup["client"].get(f"/api/managed-documents/?{query}")
            assert res.status_code == 200, res.json()
            return ids(res.json()["results"])

        assert listed(setup["policy"], other) == {first, second}
        assert listed(setup["policy"], without) == {first}
        assert listed(without) == set()

    def test_two_editors_changing_it_at_once_leave_one_text(self, setup):
        """The second edit starts from a policy read before the first one landed:
        it must still detach the text the first one put in place."""
        first = document(setup["domain"], "Security policy")
        theirs = document(setup["domain"], "Their choice")
        mine = document(setup["domain"], "My choice")
        self.choose(setup, first)
        stale = self.policy(setup)

        self.choose(setup, theirs)
        request = APIRequestFactory().patch("/")
        request.user = User.objects.get(email="links-admin@tests.com")
        serializer = PolicyWriteSerializer(
            stale,
            data={"document": str(mine.id)},
            partial=True,
            context={"request": request},
        )
        assert serializer.is_valid(), serializer.errors
        serializer.save()
        policy = self.policy(setup)

        assert policy.document == mine
        assert list(policy.evidences.all()) == [mine.evidence]

    def test_a_deleted_document_leaves_the_policy_without_text(self, setup):
        text = document(setup["domain"], "Security policy")
        self.choose(setup, text)
        text.delete()
        policy = self.policy(setup)

        assert policy.document is None
        assert not policy.evidences.exists()
        assert self.text_documents(setup) == []

    def test_it_is_set_at_creation(self, setup):
        text = document(setup["domain"], "Security policy")
        res = setup["client"].post(
            POLICIES,
            {
                "name": "Remote work policy",
                "folder": str(setup["domain"].id),
                "document": str(text.id),
            },
            format="json",
        )
        assert res.status_code == 201, res.json()
        policy = Policy.objects.get(pk=res.json()["id"])

        assert policy.document == text
        assert list(policy.evidences.all()) == [text.evidence]

    def test_it_takes_the_right_to_read_the_document(self, setup):
        elsewhere = Folder.objects.create(
            parent_folder=setup["root"],
            name="Elsewhere",
            content_type=Folder.ContentType.DOMAIN,
        )
        hidden = document(elsewhere, "Secret policy")
        user = User.objects.create_user("policy-editor@tests.com")
        role = Role.objects.create(name="policy-editor", folder=setup["domain"])
        role.permissions.set(
            Permission.objects.filter(
                codename__in=[
                    "view_folder",
                    "view_policy",
                    "change_policy",
                    "view_documentcontainer",
                ]
            )
        )
        RoleAssignment.objects.create(
            user=user, role=role, folder=setup["domain"], is_recursive=True
        ).perimeter_folders.add(setup["domain"])
        editor = client_of(user)

        res = self.choose(setup, hidden, client=editor)
        assert res.status_code == 403, res.json()
        assert self.policy(setup).document is None

        # One a colleague put in place stays through an unrelated edit.
        self.choose(setup, hidden)
        res = editor.patch(
            f"{POLICIES}{setup['policy'].id}/",
            {"document": str(hidden.id), "name": "Access policy, renamed"},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert self.policy(setup).document == hidden
        # And its name is not shown to someone who cannot read it.
        assert editor.get(f"{POLICIES}{setup['policy'].id}/").json()["document"] == {}


class TestADocumentOfGlobal:
    """The baseline role gives every member a published-only reading of the
    documents of Global: enough to use one as the text of a policy of their
    domain, and to be shown it wherever it is pointed to."""

    @pytest.fixture
    def member(self, setup):
        root = setup["root"]
        baseline = Role.objects.get(name="BI-RL-BSL")
        if root.default_role_id != baseline.id:
            root.default_role = baseline
            root.save()
        domain = Folder.objects.create(
            parent_folder=root,
            name="Site",
            content_type=Folder.ContentType.DOMAIN,
            create_iam_groups=True,
        )
        Folder.create_default_ug_and_ra(domain)
        analyst = User.objects.create_user("site-analyst@tests.com")
        UserGroup.objects.get(folder=domain, name="BI-UG-ANA").user_set.add(analyst)

        published = document(root, "Group security policy")
        managed = ManagedDocument.objects.create(container=published, folder=root)
        DocumentRevision.objects.create(
            document=managed,
            folder=root,
            version_number=1,
            status=DocumentRevision.Status.VALIDATED,
            content="Text",
        ).publish()
        return {
            "client": client_of(analyst),
            "policy": Policy.objects.create(name="Site access policy", folder=domain),
            "published": published,
            "draft": document(root, "Group policy, next version"),
        }

    def choose(self, member, text):
        return member["client"].patch(
            f"{POLICIES}{member['policy'].id}/",
            {"document": str(text.id)},
            format="json",
        )

    def test_a_member_chooses_a_published_one_as_the_text_of_their_policy(self, member):
        res = self.choose(member, member["published"])
        assert res.status_code == 200, res.json()
        policy = Policy.objects.get(pk=member["policy"].pk)

        assert policy.document == member["published"]
        assert list(policy.evidences.all()) == [member["published"].evidence]
        read = member["client"].get(f"{POLICIES}{policy.id}/").json()
        assert read["document"]["id"] == str(member["published"].id)

    def test_a_draft_one_is_refused(self, member):
        res = self.choose(member, member["draft"])
        assert res.status_code == 403, res.json()
        assert Policy.objects.get(pk=member["policy"].pk).document is None

    def test_a_policy_of_global_shows_its_published_text_only(self, setup, member):
        shown = Policy.objects.create(
            name="Group policy", folder=setup["root"], document=member["published"]
        )
        hidden = Policy.objects.create(
            name="Group policy, next", folder=setup["root"], document=member["draft"]
        )

        read = member["client"].get(f"{POLICIES}{shown.id}/").json()
        assert read["document"]["id"] == str(member["published"].id)
        assert member["client"].get(f"{POLICIES}{hidden.id}/").json()["document"] == {}

    def test_its_evidence_names_it(self, member):
        evidence = member["published"].evidence
        read = member["client"].get(f"/api/evidences/{evidence.id}/")
        assert read.status_code == 200, read.json()
        assert read.json()["document"]["id"] == str(member["published"].id)

        listed = member["client"].get("/api/evidences/?type=document").json()
        assert {
            row["document"]["id"] for row in listed["results"] if row["document"]
        } == {str(member["published"].id)}
        # The evidence of a draft stays hidden from who cannot read the draft.
        draft = member["client"].get(f"/api/evidences/{member['draft'].evidence.id}/")
        assert draft.status_code == 404


class TestUpgrade:
    def migrate_with(self, link_formerly):
        """Runs the link conversion over former links that `link_formerly`
        writes with the models as they were before it."""
        executor = MigrationExecutor(connection)
        before = [
            ("doc_management", "0011_standard_plan_manual_document_types"),
            ("core", "0225_data_backfill_document_evidence"),
        ]
        executor.migrate(before)
        try:
            link_formerly(
                executor.loader.project_state(before).apps.get_model(
                    "doc_management", "DocumentContainer"
                )
            )
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())

    def domain(self):
        return Folder.objects.create(
            parent_folder=Folder.get_root_folder(),
            name="Upgraded",
            content_type=Folder.ContentType.DOMAIN,
        )

    def test_the_former_links_become_evidence_links(self, transactional_db):
        domain = self.domain()
        control = AppliedControl.objects.create(name="MFA", folder=domain)
        policy = Policy.objects.create(name="Access policy", folder=domain)
        text = document(domain, "Access policy")
        other_policy_document = document(domain, "Group policy")
        procedure = document(domain, "Access procedure", "procedure")

        def link_formerly(former):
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

        self.migrate_with(link_formerly)

        assert list(control.evidences.all()) == [procedure.evidence]
        assert set(policy.evidences.all()) == {
            text.evidence,
            other_policy_document.evidence,
        }
        # The policy's own document stays its text.
        assert Policy.objects.get(pk=policy.pk).document == text
        assert AppliedControl.objects.get(pk=control.pk).document is None
        assert list(control.control_documents.all()) == [procedure]

    def test_a_policy_keeps_the_document_its_page_showed(self, transactional_db):
        domain = self.domain()
        typed = Policy.objects.create(name="Access policy", folder=domain)
        untyped = Policy.objects.create(name="Security charter", folder=domain)
        without = Policy.objects.create(name="Password policy", folder=domain)
        procedure = document(domain, "Access procedure", "procedure")
        text = document(domain, "Access policy")
        charter = document(domain, "Security charter", "charter")
        record = document(domain, "Approval record", "record")
        edited = Policy.objects.get(pk=untyped.pk).updated_at

        def link_formerly(former):
            links = former.policies.through.objects
            # A related procedure was linked before the text of type Policy.
            links.create(documentcontainer_id=procedure.id, policy_id=typed.id)
            links.create(documentcontainer_id=text.id, policy_id=typed.id)
            # No document of type Policy: the first one linked was on the page.
            links.create(documentcontainer_id=charter.id, policy_id=untyped.id)
            links.create(documentcontainer_id=record.id, policy_id=untyped.id)

        self.migrate_with(link_formerly)

        assert Policy.objects.get(pk=typed.pk).document == text
        assert Policy.objects.get(pk=untyped.pk).document == charter
        assert Policy.objects.get(pk=without.pk).document is None
        # Every former link still counts as evidence of its policy.
        assert set(typed.evidences.all()) == {procedure.evidence, text.evidence}
        assert set(untyped.evidences.all()) == {charter.evidence, record.evidence}
        assert Policy.objects.get(pk=untyped.pk).updated_at == edited

    def test_going_back_restores_the_text_of_a_policy(self, transactional_db):
        domain = self.domain()
        policy = Policy.objects.create(name="Access policy", folder=domain)
        control = AppliedControl.objects.create(name="MFA", folder=domain)
        text = document(domain, "Access policy")
        procedure = document(domain, "Access procedure", "procedure")
        Policy.objects.filter(pk=policy.pk).update(document=text)
        text.attach_to([policy])
        procedure.attach_to([policy, control])

        seen = {}

        def read_former(former):
            seen["policies"] = set(
                former.policies.through.objects.values_list(
                    "documentcontainer_id", "policy_id"
                )
            )
            seen["controls"] = set(
                former.applied_controls.through.objects.values_list(
                    "documentcontainer_id", "appliedcontrol_id"
                )
            )

        self.migrate_with(read_former)

        assert seen["policies"] == {(text.id, policy.id)}
        assert seen["controls"] == {
            (procedure.id, policy.id),
            (procedure.id, control.id),
        }
        assert Policy.objects.get(pk=policy.pk).document == text
