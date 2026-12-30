"""Integration coverage for SSRF guard wiring in doc_management."""

from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from django.db import connection
from django.db.models import Prefetch
from django.test.utils import CaptureQueriesContext

from core.models import Policy
from core.net_safety import BlockedRequestError
from doc_management.models import (
    DocumentContainer,
    DocumentRevision,
    ManagedDocument,
    create_default_document_types,
)
from doc_management.serializers import (
    DocumentContainerReadSerializer,
    ManagedDocumentWriteSerializer,
)
from doc_management.access import PublishedReadMixin
from doc_management.views import (
    DocumentContainerViewSet,
    DocumentRevisionViewSet,
    _safe_url_fetcher,
)
from global_settings.models import GlobalSettings
from iam.models import Folder, User


class TestSafeUrlFetcher:
    def test_blocks_file_scheme(self):
        with pytest.raises(BlockedRequestError):
            _safe_url_fetcher("file:///etc/passwd")

    def test_blocks_http_scheme(self):
        with pytest.raises(BlockedRequestError):
            _safe_url_fetcher("http://example.com/img.png")

    def test_data_uri_passes_through(self):
        # data: URIs are delegated to WeasyPrint's default fetcher and
        # must not be rejected by our SSRF guard.
        _safe_url_fetcher(
            "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+P+/HgAFhAJ/wlseKgAAAABJRU5ErkJggg=="
        )

    def test_rejection_surfaces_as_url_fetching_error(self):
        # WeasyPrint >= 70 reads `_fail_on_errors` on the fetcher when a fetch
        # raises; a plain callable would surface AttributeError and abort the
        # whole render instead of skipping the resource.
        from weasyprint.urls import URLFetchingError, fetch

        with (
            pytest.raises(URLFetchingError),
            fetch(_safe_url_fetcher, "http://example.com/img.png"),
        ):
            pass


@pytest.mark.django_db
class TestDeferredContent:
    def test_content_not_fetched_when_deferred(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from doc_management.models import DocumentRevision

        folder = Folder.objects.create(
            name="DF", parent_folder=Folder.get_root_folder()
        )
        s = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Deferred"},
            context={},
        )
        s.is_valid(raise_exception=True)
        doc = s.save()
        rev_id = doc.revisions.first().id

        with CaptureQueriesContext(connection) as ctx:
            rev = DocumentRevision.objects.only("id").get(id=rev_id)
        assert len(ctx) == 1
        assert "content" not in rev.__dict__


@pytest.fixture
def document_types(db):
    create_default_document_types()


@pytest.mark.django_db
@pytest.mark.usefixtures("document_types")
class TestContainerGrouping:
    """Stream A: documents group under a DocumentContainer, per-locale lifecycle.

    Uses an empty serializer context to unit-test the grouping logic without the
    IAM add-permission gate (which early-returns when no request is present).
    """

    def _create(self, **data):
        s = ManagedDocumentWriteSerializer(data=data, context={})
        s.is_valid(raise_exception=True)
        return s.save()

    def test_policy_document_creates_container_and_links_policy(self):
        folder = Folder.objects.create(
            name="D1", parent_folder=Folder.get_root_folder()
        )
        policy = Policy.objects.create(name="P1", folder=folder)
        doc = self._create(policy=str(policy.id), locale="en", name="P1 doc")
        assert doc.container is not None
        assert list(doc.container.policies.all()) == [policy]
        assert doc.folder_id == folder.id
        assert doc.default_locale is True

    def test_second_locale_reuses_container(self):
        folder = Folder.objects.create(
            name="D2", parent_folder=Folder.get_root_folder()
        )
        policy = Policy.objects.create(name="P2", folder=folder)
        en = self._create(policy=str(policy.id), locale="en")
        fr = self._create(policy=str(policy.id), locale="fr")
        assert en.container_id == fr.container_id
        assert fr.default_locale is False
        assert DocumentContainer.objects.filter(policies=policy).count() == 1

    def test_standalone_document_creates_own_container(self):
        folder = Folder.objects.create(
            name="D3", parent_folder=Folder.get_root_folder()
        )
        doc = self._create(
            folder=str(folder.id),
            locale="en",
            name="Charter",
            document_type="charter",
        )
        assert doc.container is not None
        assert doc.container.policies.count() == 0
        assert doc.container.document_type.name == "charter"
        assert doc.folder_id == folder.id

    def test_custom_document_type_is_accepted_and_protected(self):
        from django.db.models import ProtectedError
        from core.models import Terminology

        term = Terminology.objects.create(
            name="guideline",
            field_path=Terminology.FieldPath.DOCUMENT_TYPE,
            folder=Folder.get_root_folder(),
        )
        doc = self._create(locale="en", name="G", document_type="guideline")
        assert doc.container.document_type == term
        with pytest.raises(ProtectedError):
            term.delete()

    def test_unknown_document_type_is_rejected(self):
        s = ManagedDocumentWriteSerializer(
            data={"locale": "en", "name": "X", "document_type": "bogus"}, context={}
        )
        assert not s.is_valid()
        assert "document_type" in s.errors

    def test_ambiguous_document_type_name_is_rejected(self):
        from core.models import Terminology

        domain = Folder.objects.create(
            name="Dup", parent_folder=Folder.get_root_folder()
        )
        for folder in (Folder.get_root_folder(), domain):
            Terminology.objects.create(
                name="dup",
                field_path=Terminology.FieldPath.DOCUMENT_TYPE,
                folder=folder,
            )
        s = ManagedDocumentWriteSerializer(
            data={"locale": "en", "name": "X", "document_type": "dup"}, context={}
        )
        assert not s.is_valid()
        assert "document_type" in s.errors

    def test_resolver_rejects_ambiguous_names_and_default_stays_builtin(self):
        from core.models import Terminology
        from doc_management.models import resolve_document_type

        domain = Folder.objects.create(
            name="Dup2", parent_folder=Folder.get_root_folder()
        )
        for name in ("dup", "policy"):
            Terminology.objects.create(
                name=name, field_path=Terminology.FieldPath.DOCUMENT_TYPE, folder=domain
            )
        Terminology.objects.create(
            name="dup",
            field_path=Terminology.FieldPath.DOCUMENT_TYPE,
            folder=Folder.get_root_folder(),
        )
        assert resolve_document_type("dup") is None
        assert resolve_document_type("charter").name == "charter"
        container = DocumentContainer.objects.create(name="Defaulted")
        assert container.document_type.builtin

    def test_used_document_type_cannot_move_to_another_field_path(self):
        from core.models import Terminology
        from core.serializers import TerminologyWriteSerializer

        term = Terminology.objects.create(
            name="guideline",
            field_path=Terminology.FieldPath.DOCUMENT_TYPE,
            folder=Folder.get_root_folder(),
        )
        DocumentContainer.objects.create(name="In use", document_type=term)
        s = TerminologyWriteSerializer(
            instance=term,
            data={"field_path": Terminology.FieldPath.PROJECT_STATUS},
            partial=True,
            context={},
        )
        assert not s.is_valid()
        assert "field_path" in s.errors

    def test_used_document_type_cannot_be_renamed(self):
        from core.models import Terminology
        from core.serializers import TerminologyWriteSerializer

        term = Terminology.objects.create(
            name="guideline",
            field_path=Terminology.FieldPath.DOCUMENT_TYPE,
            folder=Folder.get_root_folder(),
        )

        def rename(name):
            s = TerminologyWriteSerializer(
                instance=term, data={"name": name}, partial=True, context={}
            )
            return s.is_valid(), s.errors

        assert rename("guide")[0]
        DocumentContainer.objects.create(name="In use", document_type=term)
        valid, errors = rename("guide")
        assert not valid and "name" in errors
        assert rename("guideline")[0]

    def test_managed_documents_filter_by_document_type_name(self):
        from django.http import QueryDict

        from doc_management.views import ManagedDocumentFilter

        charter = self._create(locale="en", name="C", document_type="charter")
        self._create(locale="en", name="R", document_type="record")
        qs = ManagedDocumentFilter(
            QueryDict("container__document_type=charter"),
            queryset=ManagedDocument.objects.all(),
        ).qs
        assert list(qs) == [charter]

    def test_container_without_type_defaults_to_policy(self):
        container = DocumentContainer.objects.create(name="No type")
        assert container.document_type.name == "policy"

    def test_template_used_seeds_content_from_db(self):
        from doc_management.models import DocumentTemplate

        folder = Folder.objects.create(
            name="DT", parent_folder=Folder.get_root_folder()
        )
        # builtin -> resolvable without a request (the create() path scopes custom
        # templates to the requesting user's accessible folders).
        DocumentTemplate.objects.create(
            ref_id="my_tmpl",
            locale="en",
            name="My Template",
            content="# Hello from template",
            builtin=True,
            folder=Folder.get_root_folder(),
        )
        doc = self._create(
            folder=str(folder.id), locale="en", template_used="my_tmpl", name="D"
        )
        assert doc.revisions.first().content == "# Hello from template"

    def test_template_picker_falls_back_to_english_per_template(self):
        from doc_management.models import DocumentTemplate, resolve_document_type
        from doc_management.views import ManagedDocumentViewSet
        from rest_framework.test import APIRequestFactory, force_authenticate

        for ref_id, locale, document_type in [
            ("tr", "en", "charter"),
            ("tr", "es", "charter"),
            ("only_en", "en", "charter"),
            ("only_es", "es", "charter"),
            # Creation would resolve this one to the Spanish policy.
            ("mixed", "en", "charter"),
            ("mixed", "es", "policy"),
        ]:
            DocumentTemplate.objects.create(
                ref_id=ref_id,
                locale=locale,
                name=f"{ref_id} {locale}",
                content="x",
                document_type=resolve_document_type(document_type),
                builtin=True,
                folder=Folder.get_root_folder(),
            )
        user = User.objects.create_user("picker@example.com")
        # The document's locale must win over the user's saved language.
        user.preferences = {"lang": "es"}
        user.save()

        def listed(lang):
            request = APIRequestFactory().get(
                "/", {"lang": lang, "document_type": "charter"}
            )
            force_authenticate(request, user)
            view = ManagedDocumentViewSet.as_view(
                {"get": "templates"}, permission_classes=[]
            )
            return {(t["id"], t["lang"]) for t in view(request).data}

        assert listed("es") == {("tr", "es"), ("only_en", "en"), ("only_es", "es")}
        english = {("tr", "en"), ("only_en", "en"), ("mixed", "en")}
        assert listed("en") == english
        assert listed("de") == english

    def test_references_computed_from_content_links(self):
        from doc_management.models import DocumentReference

        folder = Folder.objects.create(
            name="DR", parent_folder=Folder.get_root_folder()
        )
        target = self._create(folder=str(folder.id), locale="en", name="Target")
        source = self._create(folder=str(folder.id), locale="en", name="Source")

        rev = source.revisions.first()
        rev.content = f"See [Target](document:{target.container_id}) for details."
        rev.save()

        assert DocumentReference.objects.filter(
            source_container=source.container, target_container=target.container
        ).exists()
        # self-links and dangling ids are dropped
        rev.content += " and [self](document:%s)" % source.container_id
        rev.save()
        assert not DocumentReference.objects.filter(
            source_container=source.container, target_container=source.container
        ).exists()
        # removing the link drops the edge
        rev.content = "no links here"
        rev.save()
        assert not DocumentReference.objects.filter(
            source_container=source.container
        ).exists()

    def test_custom_html_override_used_when_active(self):
        from core.models import CustomDocHtmlTemplate
        from django.core.files.base import ContentFile
        from doc_management.views import DocumentRevisionViewSet

        folder = Folder.objects.create(
            name="OV", parent_folder=Folder.get_root_folder()
        )
        doc = self._create(folder=str(folder.id), locale="en", name="Doc")
        rev = doc.revisions.first()

        vs = DocumentRevisionViewSet()
        # no override -> built-in template
        default_html = vs._resolve_document_html(
            rev, {"title": "T", "content": "<p>C</p>"}
        )
        assert "OVERRIDE-MARKER" not in default_html

        tmpl = CustomDocHtmlTemplate.objects.create(
            template_key="document_pdf",
            language="en",
            is_active=True,
            folder=Folder.get_root_folder(),
        )
        tmpl.file.save("ov.html", ContentFile(b"<h1>OVERRIDE-MARKER {{ title }}</h1>"))

        html = vs._resolve_document_html(rev, {"title": "Hello", "content": "<p>C</p>"})
        assert "OVERRIDE-MARKER Hello" in html
        # inactive override is ignored
        tmpl.is_active = False
        tmpl.save()
        assert "OVERRIDE-MARKER" not in vs._resolve_document_html(rev, {"title": "T"})

    def test_sync_parses_document_type_from_frontmatter(self, tmp_path, monkeypatch):
        from django.core.management import call_command
        from doc_management.management.commands import sync_document_templates as cmd
        from doc_management.models import DocumentTemplate

        en = tmp_path / "en"
        en.mkdir()
        (en / "my_charter.md").write_text(
            "---\ntitle: My Charter\ndocument_type: charter\n---\nbody",
            encoding="utf-8",
        )
        (en / "plain.md").write_text("# no frontmatter", encoding="utf-8")
        (en / "bad_type.md").write_text(
            "---\ndocument_type: nonsense\n---\nx", encoding="utf-8"
        )
        monkeypatch.setattr(cmd, "TEMPLATES_DIR", tmp_path)
        call_command("sync_document_templates")

        get = lambda ref: DocumentTemplate.objects.get(ref_id=ref, locale="en")
        assert get("my_charter").document_type.name == "charter"
        # no frontmatter -> default policy
        assert get("plain").document_type.name == "policy"
        # invalid type -> falls back to policy
        assert get("bad_type").document_type.name == "policy"

    def test_import_templates_from_zip(self):
        import io
        import zipfile
        from doc_management.template_import import import_templates_from_zip
        from doc_management.models import DocumentTemplate

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "en/access_ctl.md",
                "---\ntitle: Access Control\ndocument_type: procedure\n---\n# body",
            )
            zf.writestr("fr/access_ctl.md", "---\ntitle: Contrôle\n---\n# corps")
            zf.writestr("en/notes.txt", "ignored non-markdown")
            zf.writestr("toplevel.md", "no locale dir")
        buf.seek(0)

        result = import_templates_from_zip(buf, Folder.get_root_folder())
        assert result["created"] == 2
        en = DocumentTemplate.objects.get(ref_id="access_ctl", locale="en")
        assert en.document_type.name == "procedure"
        assert en.builtin is False
        assert en.default_locale is True
        assert (
            DocumentTemplate.objects.get(
                ref_id="access_ctl", locale="fr"
            ).document_type.name
            == "policy"
        )
        assert any("toplevel.md" in e for e in result["errors"])

        # re-import upserts (no duplicates)
        buf.seek(0)
        again = import_templates_from_zip(buf, Folder.get_root_folder())
        assert again["updated"] == 2 and again["created"] == 0

    def test_custom_html_forbidden_tags_fall_back(self):
        from core.models import CustomDocHtmlTemplate
        from django.core.files.base import ContentFile
        from doc_management.views import DocumentRevisionViewSet
        from doc_management.html_templates import find_forbidden_template_tags

        assert find_forbidden_template_tags("{% load x %}{{ title }}") == ["load"]
        assert find_forbidden_template_tags("<h1>{{ title }}</h1>") == []

        folder = Folder.objects.create(
            name="FT", parent_folder=Folder.get_root_folder()
        )
        doc = self._create(folder=str(folder.id), locale="en", name="Doc")
        rev = doc.revisions.first()
        tmpl = CustomDocHtmlTemplate.objects.create(
            template_key="document_pdf",
            language="en",
            is_active=True,
            folder=Folder.get_root_folder(),
        )
        tmpl.file.save(
            "bad.html", ContentFile(b"{% include 'x.html' %}OVERRIDE-MARKER")
        )
        # a forbidden tag -> the override is skipped, built-in layout used
        html = DocumentRevisionViewSet()._resolve_document_html(rev, {"title": "T"})
        assert "OVERRIDE-MARKER" not in html

    def test_initial_version_sets_first_revision_number(self):
        folder = Folder.objects.create(
            name="IV", parent_folder=Folder.get_root_folder()
        )
        doc = self._create(folder=str(folder.id), locale="en", initial_version=4)
        assert doc.current_revision.version_number == 4
        default = self._create(folder=str(folder.id), locale="en")
        assert default.current_revision.version_number == 1
        with pytest.raises(Exception):
            self._create(folder=str(folder.id), locale="en", initial_version=0)

    def test_linked_document_revision(self):
        folder = Folder.objects.create(
            name="LK", parent_folder=Folder.get_root_folder()
        )
        doc = self._create(folder=str(folder.id), locale="en", name="External")
        rev = doc.revisions.first()
        rev.source = "link"
        rev.content = ""
        rev.url = "https://example.com/policy"
        rev.save()  # exercises recompute_references with no content
        rev.refresh_from_db()
        assert rev.source == "link"
        assert rev.url == "https://example.com/policy"


@pytest.mark.django_db
class TestPdfApproverRow:
    """`reviewer` is written by both approval and change-request, so the PDF must
    only call that user an approver once the revision is actually approved."""

    def _revision(self, status):
        folder = Folder.objects.create(
            name=f"PDF-{status}", parent_folder=Folder.get_root_folder()
        )
        s = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        s.is_valid(raise_exception=True)
        doc = s.save()
        rev = doc.revisions.first()
        rev.status = status
        rev.reviewer = User.objects.create_user(email=f"rev-{status}@test.com")
        rev.save()
        return rev

    def _reviewer_name(self, rev):
        view = DocumentRevisionViewSet()
        captured = {}

        def capture(revision, context):
            captured.update(context)
            return "<html></html>"

        view._resolve_document_html = capture
        view._render_pdf_bytes(rev, rev.reviewer)
        return captured["reviewer_name"]

    def test_change_requested_reviewer_is_not_an_approver(self):
        rev = self._revision(DocumentRevision.Status.CHANGE_REQUESTED)
        assert self._reviewer_name(rev) == ""

    def test_in_review_reviewer_is_not_an_approver(self):
        rev = self._revision(DocumentRevision.Status.IN_REVIEW)
        assert self._reviewer_name(rev) == ""

    def test_published_revision_names_its_approver(self):
        rev = self._revision(DocumentRevision.Status.PUBLISHED)
        assert self._reviewer_name(rev) == str(rev.reviewer)

    def test_retired_change_requested_reviewer_is_not_an_approver(self):
        rev = self._revision(DocumentRevision.Status.CHANGE_REQUESTED)
        DocumentRevision.objects.create(
            document=rev.document,
            version_number=2,
            status=DocumentRevision.Status.VALIDATED,
        ).publish()
        rev.refresh_from_db()
        assert rev.status == DocumentRevision.Status.DEPRECATED
        assert self._reviewer_name(rev) == ""

    def test_replaced_published_revision_names_its_approver(self):
        rev = self._revision(DocumentRevision.Status.VALIDATED)
        rev.publish()
        DocumentRevision.objects.create(
            document=rev.document,
            version_number=2,
            status=DocumentRevision.Status.VALIDATED,
        ).publish()
        rev.refresh_from_db()
        assert rev.status == DocumentRevision.Status.DEPRECATED
        assert self._reviewer_name(rev) == str(rev.reviewer)

    def test_validated_revision_names_its_approver(self):
        rev = self._revision(DocumentRevision.Status.VALIDATED)
        assert self._reviewer_name(rev) == str(rev.reviewer)


@pytest.mark.django_db
class TestPdfDatesInReportTimezone:
    """The PDF prints local days in the report time zone: 23:30 UTC on 1 July is
    already 2 July in Paris."""

    LATE_EVENING_UTC = datetime(2026, 7, 1, 23, 30, tzinfo=UTC)

    def _dates(self, report_timezone):
        settings, _ = GlobalSettings.objects.get_or_create(name="general")
        settings.value = {**(settings.value or {}), "report_timezone": report_timezone}
        settings.save()
        folder = Folder.objects.create(
            name="PDF-dates", parent_folder=Folder.get_root_folder()
        )
        s = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        s.is_valid(raise_exception=True)
        rev = s.save().revisions.first()
        DocumentRevision.objects.filter(pk=rev.pk).update(
            published_at=self.LATE_EVENING_UTC
        )
        rev.refresh_from_db()
        user = User.objects.create_user(email="pdf-dates@test.com")

        view = DocumentRevisionViewSet()
        captured = {}

        def capture(revision, context):
            captured.update(context)
            return "<html></html>"

        view._resolve_document_html = capture
        with patch(
            "doc_management.views.timezone.now", return_value=self.LATE_EVENING_UTC
        ):
            view._render_pdf_bytes(rev, user)
        return captured["published_at"], captured["date"]

    def test_dates_are_local_days_in_the_report_time_zone(self):
        assert self._dates("Europe/Paris") == ("2026-07-02", "2026-07-02")

    def test_dates_stay_utc_days_by_default(self):
        assert self._dates("UTC") == ("2026-07-01", "2026-07-01")


@pytest.mark.django_db
class TestContainerPendingRevision:
    """A container keeps showing its published revision (that is the one in
    force), so a newer revision still in the approval loop is invisible from the
    list. `pending_revision` surfaces it without overwriting `status`.
    """

    def _container_with(self, *, pending_status=None, suffix=""):
        folder = Folder.objects.create(
            name=f"PR-{pending_status}{suffix}", parent_folder=Folder.get_root_folder()
        )
        s = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        s.is_valid(raise_exception=True)
        doc = s.save()
        doc.revisions.first().publish()
        if pending_status:
            DocumentRevision.objects.create(
                document=doc, version_number=2, status=pending_status
            )
        doc.refresh_from_db()
        return doc.container

    def _serialize(self, container):
        return DocumentContainerReadSerializer(container).data

    def test_the_revision_in_force_is_not_reported_as_pending(self):
        """A new document points current_revision at its own draft, and a
        validated first revision stays current too. Reporting it as pending
        showed the same revision twice in the table."""
        folder = Folder.objects.create(
            name="PR-current", parent_folder=Folder.get_root_folder()
        )
        s = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        s.is_valid(raise_exception=True)
        doc = s.save()
        assert doc.current_revision == doc.revisions.first()

        data = self._serialize(doc.container)
        assert data["status"] == DocumentRevision.Status.DRAFT
        assert data["pending_revision"] is None

    def test_no_pending_revision_when_only_published(self):
        data = self._serialize(self._container_with())
        assert data["pending_revision"] is None

    def test_in_review_revision_is_reported_as_pending(self):
        data = self._serialize(
            self._container_with(pending_status=DocumentRevision.Status.IN_REVIEW)
        )
        assert data["pending_revision"] == {
            "version_number": 2,
            "status": DocumentRevision.Status.IN_REVIEW,
        }

    def test_validated_revision_is_reported_as_pending(self):
        data = self._serialize(
            self._container_with(pending_status=DocumentRevision.Status.VALIDATED)
        )
        assert data["pending_revision"]["status"] == DocumentRevision.Status.VALIDATED

    def test_published_status_and_progress_survive_a_pending_revision(self):
        data = self._serialize(
            self._container_with(pending_status=DocumentRevision.Status.IN_REVIEW)
        )
        assert data["status"] == DocumentRevision.Status.PUBLISHED
        assert data["progress"] == 100

    def _revision_queries(self, count):
        batch = uuid4().hex[:6]
        for i in range(count):
            self._container_with(
                pending_status=DocumentRevision.Status.IN_REVIEW, suffix=f"-{batch}-{i}"
            )
        # Mirrors DocumentContainerViewSet.get_queryset: current_revision feeds
        # status/progress, revisions feeds pending_revision.
        qs = DocumentContainer.objects.filter(
            folder__name__startswith=f"PR-in_review-{batch}"
        ).prefetch_related(
            Prefetch(
                "documents",
                queryset=ManagedDocument.objects.select_related(
                    "current_revision"
                ).prefetch_related("revisions"),
            )
        )
        with CaptureQueriesContext(connection) as ctx:
            data = DocumentContainerReadSerializer(list(qs), many=True).data
        assert len(data) == count
        assert all(d["pending_revision"] is not None for d in data)
        return sum(
            1 for q in ctx.captured_queries if "documentrevision" in q["sql"].lower()
        )

    def test_pending_revision_does_not_query_per_container(self):
        """It must come off the prefetch: `revisions` is not covered by the
        viewset's `current_revision` select_related, so a naive lookup is one
        query per row."""
        assert self._revision_queries(5) == self._revision_queries(1)


@pytest.mark.django_db
class TestCatalogQueryCount:
    """`catalog` reads five revision fields the list serializer never touches.

    Goes through the real action rather than a copy of the queryset: the defect
    lives in the seam between `get_queryset` and `catalog`.
    """

    def _published_container(self, suffix):
        folder = Folder.objects.create(
            name=f"CAT-{suffix}", parent_folder=Folder.get_root_folder()
        )
        s = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        s.is_valid(raise_exception=True)
        doc = s.save()
        doc.revisions.first().publish()

    def _revision_queries(self, count):
        batch = uuid4().hex[:6]
        for i in range(count):
            self._published_container(f"{batch}-{i}")
        scoped = DocumentContainer.objects.filter(
            folder__name__startswith=f"CAT-{batch}"
        )
        view = DocumentContainerViewSet()
        with patch.object(PublishedReadMixin, "get_queryset", return_value=scoped):
            with CaptureQueriesContext(connection) as ctx:
                response = view.catalog(request=None)
        assert len(response.data) == count
        return sum(
            1 for q in ctx.captured_queries if "documentrevision" in q["sql"].lower()
        )

    def test_catalog_does_not_query_per_published_revision(self):
        assert self._revision_queries(3) == self._revision_queries(1)


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, 1),
        ("", 1),
        (4, 4),
        ("4", 4),
        (9999, 9999),
        (0, None),
        ("0", None),
        (2.5, None),
        ("2.5", None),
        (True, None),
        (10000, None),
        ("abc", None),
    ],
)
def test_upload_link_initial_version_parsing(raw, expected):
    from types import SimpleNamespace

    from doc_management.views import _initial_version

    data = {} if raw is None else {"initial_version": raw}
    assert _initial_version(SimpleNamespace(data=data)) == expected


@pytest.mark.django_db
class TestPublishRetiresOlderRevisions:
    def _document(self):
        folder = Folder.objects.create(
            name="stale-revision", parent_folder=Folder.get_root_folder()
        )
        serializer = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    def _validated(self, document, version_number, content):
        return DocumentRevision.objects.create(
            document=document,
            version_number=version_number,
            status=DocumentRevision.Status.VALIDATED,
            content=content,
        )

    @pytest.mark.parametrize(
        "older_status",
        [
            DocumentRevision.Status.VALIDATED,
            DocumentRevision.Status.IN_REVIEW,
            DocumentRevision.Status.CHANGE_REQUESTED,
            DocumentRevision.Status.DRAFT,
        ],
    )
    def test_an_older_live_revision_is_retired_when_a_newer_one_publishes(
        self, older_status
    ):
        document = self._document()
        older = document.revisions.first()
        older.status = older_status
        older.save()
        newer = self._validated(document, 2, "the text in force")

        newer.publish()

        older.refresh_from_db()
        assert older.status == DocumentRevision.Status.DEPRECATED

    def test_a_newer_validated_revision_still_publishes(self):
        document = self._document()
        first = document.revisions.first()
        first.publish()
        second = self._validated(document, 2, "the new text")
        second.publish()

        first.refresh_from_db()
        document.refresh_from_db()
        assert first.status == DocumentRevision.Status.DEPRECATED
        assert document.current_revision == second


@pytest.mark.django_db
class TestOneRevisionInProgress:
    @pytest.fixture
    def client(self):
        client = APIClient()
        client.force_authenticate(User.objects.create_superuser("editor@tests.com"))
        return client

    @pytest.fixture
    def revision(self):
        folder = Folder.objects.create(
            name="in-progress", parent_folder=Folder.get_root_folder()
        )
        serializer = ManagedDocumentWriteSerializer(
            data={"folder": str(folder.id), "locale": "en", "name": "Doc"},
            context={},
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save().revisions.first()

    def _set(self, revision, status):
        DocumentRevision.objects.filter(pk=revision.pk).update(status=status)

    def _post(self, client, revision, action, **data):
        return client.post(
            f"/api/document-revisions/{revision.id}/{action}/", data, format="json"
        )

    def _link(self, client, revision):
        return client.post(
            f"/api/managed-documents/{revision.document_id}/link-revision/",
            {"url": "https://example.com/v2"},
            format="json",
        )

    @pytest.mark.parametrize(
        "live", ["draft", "change_requested", "in_review", "validated"]
    )
    def test_no_new_draft_next_to_a_live_revision(self, client, revision, live):
        self._set(revision, live)
        response = client.post(
            f"/api/managed-documents/{revision.document_id}/create-new-draft/"
        )
        assert response.status_code == 400
        assert revision.document.revisions.count() == 1

    @pytest.mark.parametrize("live", ["in_review", "validated"])
    def test_no_new_file_or_link_next_to_a_submitted_revision(
        self, client, revision, live
    ):
        self._set(revision, live)
        assert self._link(client, revision).status_code == 400
        upload = client.post(
            f"/api/managed-documents/{revision.document_id}/upload-revision/",
            {"file": SimpleUploadedFile("v2.pdf", b"%PDF-1.4")},
            format="multipart",
        )
        assert upload.status_code == 400
        assert revision.document.revisions.count() == 1

    def test_replacing_a_returned_link_keeps_the_reviewed_version(
        self, client, revision
    ):
        self._set(revision, "change_requested")
        assert self._link(client, revision).status_code == 201
        assert revision.document.revisions.count() == 2

    def test_an_approved_revision_can_be_sent_back(self, client, revision):
        self._set(revision, "validated")
        response = self._post(
            client, revision, "request-changes", reviewer_comments="Typo"
        )
        assert response.status_code == 200, response.content
        revision.refresh_from_db()
        assert revision.status == DocumentRevision.Status.CHANGE_REQUESTED
        assert revision.reviewer_comments == "Typo"
        assert self._post(client, revision, "publish").status_code == 400

    def test_a_published_revision_cannot_be_sent_back(self, client, revision):
        self._set(revision, "validated")
        assert self._post(client, revision, "publish").status_code == 200
        assert self._post(client, revision, "request-changes").status_code == 400
