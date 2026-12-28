"""A restored database dump keeps the attachment paths the source host had."""

import hashlib
from unittest.mock import patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from core.models import Evidence, EvidenceRevision
from iam.models import Folder
from serdes.views import relink_restored_attachments


def _evidence(name: str) -> Evidence:
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        name=f"{name} domain",
        parent_folder=root,
        content_type=Folder.ContentType.DOMAIN,
    )
    return Evidence.objects.create(name=name, folder=domain)


@pytest.mark.django_db
class TestRelinkRestoredAttachments:
    def test_points_the_row_at_the_file_under_the_restored_layout(self):
        evidence = _evidence("Relinked evidence")
        revision = EvidenceRevision.objects.create(evidence=evidence, version=1)
        # The row carries the source host's path, which does not exist here.
        EvidenceRevision.objects.filter(id=revision.id).update(
            attachment="relink-report.txt"
        )
        # The file itself sits where a restore-full puts it.
        restored_path = f"evidence-revisions/{evidence.id}/v1/relink-report.txt"
        default_storage.save(restored_path, ContentFile(b"the report"))

        assert relink_restored_attachments() == 1

        revision.refresh_from_db()
        assert revision.attachment.name == restored_path
        assert default_storage.exists(revision.attachment.name)
        default_storage.delete(restored_path)

    def test_leaves_a_row_whose_file_is_nowhere(self):
        evidence = _evidence("Unrecoverable evidence")
        revision = EvidenceRevision.objects.create(evidence=evidence, version=1)
        EvidenceRevision.objects.filter(id=revision.id).update(
            attachment="nowhere.txt"
        )

        assert relink_restored_attachments() == 0

        revision.refresh_from_db()
        assert revision.attachment.name == "nowhere.txt"

    def test_uses_the_original_filename_restore_full_writes(self):
        evidence = _evidence("Renamed evidence")
        revision = EvidenceRevision.objects.create(evidence=evidence, version=1)
        # Storage suffixed the stored name; the upload was called report.txt.
        EvidenceRevision.objects.filter(id=revision.id).update(
            attachment="report_AbC1234.txt", original_filename="report.txt"
        )
        restored_path = f"evidence-revisions/{evidence.id}/v1/report.txt"
        default_storage.save(restored_path, ContentFile(b"the report"))

        assert relink_restored_attachments() == 1

        revision.refresh_from_db()
        assert revision.attachment.name == restored_path
        default_storage.delete(restored_path)

    def test_leaves_a_file_whose_digest_is_not_the_recorded_one(self):
        evidence = _evidence("Stale bytes evidence")
        revision = EvidenceRevision.objects.create(evidence=evidence, version=1)
        EvidenceRevision.objects.filter(id=revision.id).update(
            attachment="relink-report.txt",
            attachment_hash=hashlib.sha256(b"newer bytes").hexdigest(),
        )
        restored_path = f"evidence-revisions/{evidence.id}/v1/relink-report.txt"
        default_storage.save(restored_path, ContentFile(b"older bytes"))

        assert relink_restored_attachments() == 0

        revision.refresh_from_db()
        assert revision.attachment.name == "relink-report.txt"
        default_storage.delete(restored_path)

    def test_a_failing_storage_lookup_does_not_escape(self):
        evidence = _evidence("Unreadable storage evidence")
        revision = EvidenceRevision.objects.create(evidence=evidence, version=1)
        EvidenceRevision.objects.filter(id=revision.id).update(
            attachment="relink-report.txt"
        )

        with patch.object(
            default_storage, "exists", side_effect=OSError("storage is down")
        ):
            assert relink_restored_attachments() == 0

    def test_a_row_with_no_attachment_does_not_stop_the_pass(self):
        empty = _evidence("No attachment evidence")
        empty_revision = EvidenceRevision.objects.create(
            evidence=empty, version=1
        )
        EvidenceRevision.objects.filter(id=empty_revision.id).update(attachment=None)

        evidence = _evidence("Still relinked evidence")
        revision = EvidenceRevision.objects.create(evidence=evidence, version=1)
        EvidenceRevision.objects.filter(id=revision.id).update(
            attachment="relink-report.txt"
        )
        restored_path = f"evidence-revisions/{evidence.id}/v1/relink-report.txt"
        default_storage.save(restored_path, ContentFile(b"the report"))

        assert relink_restored_attachments() == 1

        revision.refresh_from_db()
        assert revision.attachment.name == restored_path
        empty_revision.refresh_from_db()
        assert not empty_revision.attachment
        default_storage.delete(restored_path)
