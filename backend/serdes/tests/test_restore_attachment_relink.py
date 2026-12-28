"""A restored database dump keeps the attachment paths the source host had."""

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
