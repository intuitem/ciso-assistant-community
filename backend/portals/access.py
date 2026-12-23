"""Documents on request. An edition that serves them lists its check in
settings.DOCUMENT_ACCESS_HANDLERS; without any, documents can only be public."""

import hashlib

from django.conf import settings
from django.utils.module_loading import import_string


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def can_request_documents():
    """Whether a visitor's request for a document can be answered at all."""
    return any(import_string(path)() for path in settings.DOCUMENT_ACCESS_HANDLERS)
