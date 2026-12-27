"""The builtin evidence of a document: created with it, filled by its
publications, and written by nothing else.

See documentation/architecture/decisions/published-documents-count-as-evidence.md.
"""

import json
from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import AppliedControl, Evidence, EvidenceRevision
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, User

pytestmark = pytest.mark.django_db

backfill = import_module("core.migrations.0218_data_backfill_document_evidence")


@pytest.fixture
def setup():
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        parent_folder=root, name="Own", content_type=Folder.ContentType.DOMAIN
    )
    other_domain = Folder.objects.create(
        parent_folder=root, name="Other", content_type=Folder.ContentType.DOMAIN
    )
    admin = User.objects.create_superuser("document-evidence-admin@tests.com")
    client = APIClient()
    client.force_authenticate(admin)
    return {"domain": domain, "other_domain": other_domain, "client": client}


def new_document(folder, name="Access policy", **fields):
    container = DocumentContainer.objects.create(name=name, folder=folder, **fields)
    document = ManagedDocument.objects.create(container=container, folder=folder)
    return container, document


def publish(document, number=1):
    author = User.objects.get_or_create(email="author@tests.com")[0]
    reviewer = User.objects.get_or_create(email="reviewer@tests.com")[0]
    revision = DocumentRevision.objects.create(
        document=document,
        folder=document.folder,
        version_number=number,
        status=DocumentRevision.Status.VALIDATED,
        author=author,
        reviewer=reviewer,
        content=f"Text {number}",
    )
    revision.publish()
    return revision


def with_content(evidence):
    return EvidenceRevision.current_with_content().filter(evidence=evidence).exists()


class TestCreatedWithTheDocument:
    def test_a_document_has_an_empty_draft_evidence(self, setup):
        container, _ = new_document(setup["domain"])

        evidence = container.evidence
        assert evidence.builtin
        assert evidence.name == "Access policy"
        assert evidence.folder == setup["domain"]
        assert evidence.status == Evidence.Status.DRAFT
        assert not evidence.revisions.exists()
        assert not with_content(evidence)

    def test_an_ordinary_evidence_is_not_builtin(self, setup):
        evidence = Evidence.objects.create(name="Report", folder=setup["domain"])
        assert evidence.document is None
        assert not evidence.builtin

    def test_saving_a_document_again_keeps_its_single_evidence(self, setup):
        container, _ = new_document(setup["domain"])
        container.description = "Updated"
        container.save()
        assert Evidence.objects.filter(document=container).count() == 1

    def test_it_follows_a_rename(self, setup):
        container, _ = new_document(setup["domain"])
        container.name = "Access control policy"
        container.save()
        container.evidence.refresh_from_db()
        assert container.evidence.name == "Access control policy"

    def test_a_document_without_a_name_gives_its_reference(self, setup):
        container, _ = new_document(setup["domain"], name="", ref_id="POL-7")
        assert container.evidence.name == "POL-7"

    def test_it_follows_the_document_to_another_domain(self, setup):
        container, document = new_document(setup["domain"])
        publish(document)
        container.folder = setup["other_domain"]
        container.save()

        evidence = Evidence.objects.get(document=container)
        assert evidence.folder == setup["other_domain"]
        assert evidence.revisions.get().folder == setup["other_domain"]

    def test_it_is_deleted_with_its_document(self, setup):
        container, document = new_document(setup["domain"])
        publish(document)
        evidence_id = container.evidence.id
        container.delete()
        assert not Evidence.objects.filter(id=evidence_id).exists()
        assert not EvidenceRevision.objects.filter(evidence_id=evidence_id).exists()


class TestNames:
    def test_a_name_already_used_by_an_evidence_does_not_collide(self, setup):
        copy = Evidence.objects.create(name="Access policy", folder=setup["domain"])
        container, _ = new_document(setup["domain"])
        assert container.evidence.name == "Access policy"

        # The uploaded copy can still be saved: the document's evidence is left
        # out of the uniqueness of evidence names.
        copy.description = "Uploaded before documents counted"
        copy.save()

    def test_an_evidence_can_take_the_name_of_a_document(self, setup):
        new_document(setup["domain"])
        Evidence.objects.create(name="Access policy", folder=setup["domain"])

    def test_two_ordinary_evidence_still_cannot_share_a_name(self, setup):
        Evidence.objects.create(name="Report", folder=setup["domain"])
        with pytest.raises(ValidationError):
            Evidence.objects.create(name="Report", folder=setup["domain"])


class TestPublication:
    def test_the_first_publication_files_a_revision_and_approves(self, setup):
        container, document = new_document(setup["domain"])
        revision = publish(document)

        evidence = Evidence.objects.get(document=container)
        filed = evidence.revisions.get()
        assert filed.document_revision == revision
        assert filed.version == 1
        assert not filed.attachment and not filed.link
        assert filed.review_status == EvidenceRevision.ReviewStatus.APPROVED
        assert filed.reviewed_by == revision.reviewer
        assert filed.uploaded_by == revision.author
        assert evidence.status == Evidence.Status.APPROVED
        assert filed.has_content
        assert with_content(evidence)

    def test_each_publication_files_one_more_revision(self, setup):
        container, document = new_document(setup["domain"])
        control = AppliedControl.objects.create(name="MFA", folder=setup["domain"])
        publish(document)
        container.evidence.applied_controls.add(control)

        second = publish(document, number=2)

        evidence = Evidence.objects.get(document=container)
        assert list(evidence.revisions.order_by("version").values_list("version")) == [
            (1,),
            (2,),
        ]
        assert evidence.last_revision.document_revision == second
        assert list(evidence.applied_controls.all()) == [control]

    def test_publishing_the_same_revision_twice_files_one_revision(self, setup):
        container, document = new_document(setup["domain"])
        revision = publish(document)
        revision.publish()
        assert container.evidence.revisions.count() == 1

    def test_a_second_language_files_on_the_same_evidence(self, setup):
        container, english = new_document(setup["domain"])
        french = ManagedDocument.objects.create(
            container=container, folder=setup["domain"], locale="fr"
        )
        publish(english)
        publish(french)

        assert Evidence.objects.filter(document=container).count() == 1
        assert container.evidence.revisions.count() == 2

    def test_deleting_a_language_keeps_the_content_of_the_other(self, setup):
        container, english = new_document(setup["domain"])
        french = ManagedDocument.objects.create(
            container=container, folder=setup["domain"], locale="fr"
        )
        kept = publish(english)
        publish(french)

        french.delete()

        evidence = Evidence.objects.get(document=container)
        assert evidence.last_revision.document_revision == kept
        assert with_content(evidence)

    def test_a_failed_publication_leaves_no_revision(self, setup, monkeypatch):
        container, document = new_document(setup["domain"])
        revision = DocumentRevision.objects.create(
            document=document,
            folder=document.folder,
            status=DocumentRevision.Status.VALIDATED,
            content="Text",
        )

        def fail(self):
            raise RuntimeError("storage is down")

        monkeypatch.setattr(DocumentRevision, "_file_evidence_revision", fail)
        with pytest.raises(RuntimeError):
            revision.publish()

        revision.refresh_from_db()
        assert revision.status == DocumentRevision.Status.VALIDATED
        assert not container.evidence.revisions.exists()
        assert container.evidence.status == Evidence.Status.DRAFT


class TestWrittenByNothingElse:
    @pytest.fixture
    def evidence(self, setup):
        container, document = new_document(setup["domain"])
        publish(document)
        return Evidence.objects.get(document=container)

    def test_its_name_status_and_expiry_are_not_editable(self, setup, evidence):
        res = setup["client"].patch(
            f"/api/evidences/{evidence.id}/",
            {"name": "Mine", "status": "rejected", "expiry_date": "2030-01-01"},
            format="json",
        )
        assert res.status_code == 200, res.json()
        evidence.refresh_from_db()
        assert evidence.name == "Access policy"
        assert evidence.status == Evidence.Status.APPROVED
        assert evidence.expiry_date is None

    def test_its_links_are_editable(self, setup, evidence):
        control = AppliedControl.objects.create(name="MFA", folder=setup["domain"])
        res = setup["client"].patch(
            f"/api/evidences/{evidence.id}/",
            {"applied_controls": [str(control.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert list(evidence.applied_controls.all()) == [control]

    def test_it_cannot_be_moved_to_another_domain(self, setup, evidence):
        setup["client"].patch(
            f"/api/evidences/{evidence.id}/",
            {"folder": str(setup["other_domain"].id)},
            format="json",
        )
        evidence.refresh_from_db()
        assert evidence.folder == setup["domain"]

    def test_it_cannot_be_deleted(self, setup, evidence):
        res = setup["client"].delete(f"/api/evidences/{evidence.id}/")
        assert res.status_code == 403
        assert Evidence.objects.filter(id=evidence.id).exists()

    def test_it_cannot_be_deleted_in_a_batch(self, setup, evidence):
        res = setup["client"].post(
            "/api/evidences/batch-action/",
            {"action": "delete", "ids": [str(evidence.id)]},
            format="json",
        )
        assert res.status_code == 200, res.json()
        assert res.json()["failed"]
        assert Evidence.objects.filter(id=evidence.id).exists()

    def test_a_link_cannot_be_filed_on_it(self, setup, evidence):
        res = setup["client"].post(
            "/api/evidence-revisions/",
            {"evidence": str(evidence.id), "link": "https://example.com/policy"},
            format="json",
        )
        assert res.status_code == 400, res.json()
        evidence.refresh_from_db()
        assert evidence.revisions.count() == 1
        assert evidence.status == Evidence.Status.APPROVED

    @pytest.mark.parametrize("strategy", ["add_revision", "replace"])
    def test_a_batch_upload_named_like_it_leaves_it_alone(
        self, setup, evidence, strategy
    ):
        res = setup["client"].post(
            "/api/evidences/batch-upload/",
            {
                "folder": str(setup["domain"].id),
                "conflict_strategy": strategy,
                "manifest": json.dumps(
                    [
                        {"field": "file_0", "name": evidence.name},
                        {"field": "file_1", "name": "other.pdf"},
                    ]
                ),
                "file_0": SimpleUploadedFile("policy.pdf", b"%PDF-1.4 one"),
                "file_1": SimpleUploadedFile("other.pdf", b"%PDF-1.4 two"),
            },
            format="multipart",
        )
        assert res.status_code == 200, res.json()
        # The file becomes an evidence of its own, and the batch goes on.
        assert [r["outcome"] for r in res.json()["results"]] == ["created", "created"]
        assert evidence.revisions.count() == 1
        collected = Evidence.objects.get(name=evidence.name, document__isnull=True)
        assert collected.revisions.get().attachment

    def test_no_upload_link_is_issued_for_it(self, setup, evidence):
        res = setup["client"].post(
            f"/api/evidences/{evidence.id}/upload-url/",
            {"filename": "proof.pdf"},
            format="json",
        )
        assert res.status_code == 400, res.json()
        assert res.json() == {"evidence": ["documentEvidenceIsReadOnly"]}

    def test_no_review_decision_can_be_recorded_on_it(self, setup, evidence):
        revision = evidence.revisions.get()
        res = setup["client"].post(
            f"/api/evidence-revisions/{revision.id}/review/",
            {"decision": "rejected", "comment": "Not good enough"},
            format="json",
        )
        assert res.status_code == 400, res.json()
        revision.refresh_from_db()
        evidence.refresh_from_db()
        assert revision.review_status == EvidenceRevision.ReviewStatus.APPROVED
        assert evidence.status == Evidence.Status.APPROVED

    def test_its_revision_cannot_be_deleted(self, setup, evidence):
        revision = evidence.revisions.get()
        res = setup["client"].delete(f"/api/evidence-revisions/{revision.id}/")
        assert res.status_code == 403
        assert evidence.revisions.count() == 1

    def test_the_api_names_its_document(self, setup, evidence):
        data = setup["client"].get(f"/api/evidences/{evidence.id}/").json()
        assert data["document"]["id"] == str(evidence.document_id)

        ordinary = Evidence.objects.create(name="Report", folder=setup["domain"])
        data = setup["client"].get(f"/api/evidences/{ordinary.id}/").json()
        assert data["document"] is None


class TestUpgrade:
    def test_existing_documents_get_their_evidence(self, setup):
        published, document = new_document(setup["domain"], name="Published")
        revision = publish(document)
        draft, _ = new_document(setup["domain"], name="Draft")
        Evidence.objects.filter(document__isnull=False).delete()

        backfill.backfill_document_evidence(apps, None)

        evidence = Evidence.objects.get(document=published)
        assert evidence.name == "Published"
        assert evidence.folder == setup["domain"]
        assert evidence.status == Evidence.Status.APPROVED
        filed = evidence.revisions.get()
        assert filed.document_revision == revision
        assert filed.review_status == EvidenceRevision.ReviewStatus.APPROVED
        assert filed.reviewed_by == revision.reviewer
        assert with_content(evidence)

        empty = Evidence.objects.get(document=draft)
        assert empty.status == Evidence.Status.DRAFT
        assert not empty.revisions.exists()

    def test_a_publication_keeps_its_date(self, setup):
        """The staleness warning reads when a revision was last updated."""
        container, document = new_document(setup["domain"])
        revision = publish(document)
        long_ago = timezone.now() - timedelta(days=800)
        DocumentRevision.objects.filter(pk=revision.pk).update(published_at=long_ago)
        Evidence.objects.filter(document__isnull=False).delete()

        backfill.backfill_document_evidence(apps, None)

        filed = Evidence.objects.get(document=container).revisions.get()
        assert filed.reviewed_at == long_ago
        assert filed.updated_at == long_ago

    def test_the_backfill_can_run_twice(self, setup):
        container, document = new_document(setup["domain"])
        publish(document)

        backfill.backfill_document_evidence(apps, None)

        assert Evidence.objects.filter(document=container).count() == 1
        assert container.evidence.revisions.count() == 1
