import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.models import Evidence, EvidenceRevision
from iam.models import Folder


@pytest.mark.django_db
class TestEvidenceAttachmentField:
    """The evidence API returns the attachment's file name, not a storage URL.

    With S3 storage, attachment.url is a presigned URL: the evidence page then shows
    it as the title and the preview reads its query string as the file extension.
    Downloads go through /evidences/<id>/attachment/, which works on every storage.
    """

    FILE_NAME = "soc2-report.pdf"

    def _evidence_with_file(self, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        evidence = Evidence.objects.create(
            name="SOC 2 report", folder=Folder.get_root_folder()
        )
        revision = EvidenceRevision(evidence=evidence)
        revision.set_new_attachment(ContentFile(b"%PDF-1.4 test", name=self.FILE_NAME))
        revision.save()
        return evidence

    def test_read_returns_the_file_name(self, authenticated_client, settings, tmp_path):
        evidence = self._evidence_with_file(settings, tmp_path)
        response = authenticated_client.get(
            reverse("evidences-detail", args=[evidence.id])
        )
        assert response.status_code == 200, response.json()
        assert response.json()["attachment"] == self.FILE_NAME

    def test_create_response_returns_the_file_name(
        self, authenticated_client, settings, tmp_path
    ):
        settings.MEDIA_ROOT = str(tmp_path)
        response = authenticated_client.post(
            reverse("evidences-list"),
            {
                "name": "Uploaded report",
                "folder": str(Folder.get_root_folder().id),
                "attachment": SimpleUploadedFile(self.FILE_NAME, b"%PDF-1.4 test"),
            },
            format="multipart",
        )
        assert response.status_code == 201, response.json()
        assert response.json()["attachment"] == self.FILE_NAME

    def test_write_response_returns_the_file_name(
        self, authenticated_client, settings, tmp_path
    ):
        evidence = self._evidence_with_file(settings, tmp_path)
        response = authenticated_client.patch(
            reverse("evidences-detail", args=[evidence.id]),
            {"description": "updated"},
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert response.json()["attachment"] == self.FILE_NAME

    def test_no_attachment_returns_none(self, authenticated_client):
        evidence = Evidence.objects.create(
            name="Link only", folder=Folder.get_root_folder()
        )
        response = authenticated_client.get(
            reverse("evidences-detail", args=[evidence.id])
        )
        assert response.status_code == 200, response.json()
        assert response.json()["attachment"] is None
