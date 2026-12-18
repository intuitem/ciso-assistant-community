"""Publishing a managed document to a trust center: a frozen copy of its version in force."""

import mimetypes

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils.text import slugify

from core.signals import _delete_field_file
from doc_management.access import readable_ids
from doc_management.models import DocumentRevision, ManagedDocument

from .models import PublicDocument


def version_in_force(document):
    return (
        document.revisions.filter(status=DocumentRevision.Status.PUBLISHED)
        .order_by("-version_number")
        .first()
    )


def readable_document(user, document_id):
    """The managed document, or None when `user` cannot read it."""
    if document_id not in readable_ids(user, ManagedDocument):
        return None
    return ManagedDocument.objects.select_related("container").get(pk=document_id)


def _public_file(revision, user):
    """(filename, bytes) to publish, or None when we do not hold a file."""
    from doc_management.views import DocumentRevisionViewSet

    if revision.source == DocumentRevision.Source.LINK:
        return None
    stem = f"{slugify(revision.document.display_name) or 'document'}_v{revision.version_number}"
    if revision.source == DocumentRevision.Source.UPLOADED:
        if not revision.file:
            return None
        with revision.file.open("rb") as handle:
            _, dot, extension = revision.file.name.rpartition(".")
            return f"{stem}{dot}{extension if dot else ''}", handle.read()
    # Not `pdf_snapshot`: it names the author and the reviewer, and may be missing.
    pdf = DocumentRevisionViewSet()._render_pdf_bytes(revision, user, with_names=False)
    return f"{stem}.pdf", pdf


def publish_version(public_document, document, version, user):
    """Copy `version` of `document` into `public_document` and save it. Returns False when
    it is not the version in force, or when we hold no file for it."""
    revision = version_in_force(document)
    if revision is None or revision.version_number != version:
        return False
    copy = _public_file(revision, user)
    if copy is None:
        return False
    filename, content = copy
    with transaction.atomic():
        # Rendering takes time: the version in force, the source's readability, the file
        # or its domain may have changed.
        if version_in_force(document) != revision or document.id not in readable_ids(
            user, ManagedDocument
        ):
            return False
        if not public_document._state.adding:
            folder_id = public_document.folder_id
            public_document.refresh_from_db(
                from_queryset=PublicDocument.objects.select_for_update()
            )
            if (
                public_document.source_document_id != document.id
                or public_document.folder_id != folder_id
            ):
                return False
        if public_document.file:
            _delete_field_file(
                public_document, public_document.file, public_document._state.db
            )
        public_document.source_document = document
        public_document.source_version = revision.version_number
        public_document.source_published_at = revision.published_at
        public_document.filename = filename
        public_document.mime_type = (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )
        public_document.size = len(content)
        public_document.file.save(filename, ContentFile(content), save=False)
        public_document.save()
    return True


def source_state(public_document, readable):
    """What an author should know about the source. `readable` holds the ids of the
    managed documents they can read: others stay unnamed."""
    if public_document.source_version is None:
        return None
    state = {
        "version": public_document.source_version,
        "published_at": public_document.source_published_at,
    }
    document = public_document.source_document
    if document is None or document.id not in readable:
        return state
    revision = version_in_force(document)
    return state | {
        "container": str(document.container_id) if document.container_id else None,
        "document": str(document.id),
        "available_version": revision.version_number if revision else None,
    }
