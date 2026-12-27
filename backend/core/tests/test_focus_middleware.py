"""The focus a request asks for, as the views see it.

A focus scopes every list to one folder. One set on a folder that no longer
exists would scope them to nothing, so it is ignored.
"""

import uuid

import pytest
from django.test import RequestFactory

from core import focus_middleware
from core.context import focus_folder_id_var
from iam.models import Folder


@pytest.fixture
def focus_seen(monkeypatch):
    """Returns the focus a view sees for a request carrying the given header."""
    monkeypatch.setattr(focus_middleware, "ff_is_enabled", lambda flag: True)

    def seen_for(header, path="/api/applied-controls/"):
        seen = []
        middleware = focus_middleware.FocusModeMiddleware(
            lambda request: seen.append(focus_folder_id_var.get())
        )
        headers = {"HTTP_X_FOCUS_FOLDER_ID": str(header)} if header else {}
        middleware(RequestFactory().get(path, **headers))
        return seen[0]

    yield seen_for
    # The variable outlives the request: the next test must not inherit it.
    focus_folder_id_var.set(None)


def _domain(name) -> Folder:
    return Folder.objects.create(
        name=name,
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )


@pytest.mark.django_db
class TestFocusModeMiddleware:
    def test_a_folder_that_exists_is_the_focus(self, focus_seen):
        domain = _domain("domain")
        assert focus_seen(domain.id) == domain.id
        assert focus_seen(Folder.get_root_folder().id) == Folder.get_root_folder().id

    def test_no_header_is_no_focus(self, focus_seen):
        assert focus_seen(None) is None

    def test_a_folder_that_was_deleted_is_no_focus(self, focus_seen):
        domain = _domain("domain")
        focus = domain.id
        domain.delete()
        assert focus_seen(focus) is None

    def test_a_folder_that_never_existed_is_no_focus(self, focus_seen):
        assert focus_seen(uuid.uuid4()) is None

    def test_a_value_that_is_refused_does_not_keep_the_previous_focus(self, focus_seen):
        """One thread serves many requests: the focus of one must not carry
        over to the next when the next one's is ignored."""
        domain = _domain("domain")
        assert focus_seen(domain.id) == domain.id
        assert focus_seen("not-a-uuid") is None
        assert focus_seen(domain.id) == domain.id
        assert focus_seen(uuid.uuid4()) is None

    def test_an_exempt_path_has_no_focus(self, focus_seen):
        domain = _domain("domain")
        assert focus_seen(domain.id, path="/api/iam/current-user/") is None
