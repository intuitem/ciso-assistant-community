import re
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import User
from enterprise_core import document_access as access
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder, Role, RoleAssignment, UserGroup
from portals.models import DocumentAccessRequest, Portal, PublicDocument

pytestmark = pytest.mark.django_db

LINK = re.compile(r"/trust/access/([\w-]+)")


def set_general(**values):
    row, _ = GlobalSettings.objects.get_or_create(
        name="general", defaults={"value": {}}
    )
    row.value = {**(row.value or {}), **values}
    row.save()


@pytest.fixture
def sent(app_config, monkeypatch, settings, tmp_path):
    """Custom portals on, mailing configured; collects (subject, body, recipient, html)."""
    cache.clear()
    settings.MEDIA_ROOT = str(tmp_path)
    settings.MAILERS = {
        "default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}
    }
    settings.DEFAULT_FROM_EMAIL = "ca@acme.example"
    flags, _ = GlobalSettings.objects.get_or_create(
        name="feature-flags", defaults={"value": {}}
    )
    flags.value = {**(flags.value or {}), "custom_portals": True}
    flags.save()
    clear_feature_flags_cache()
    set_general(notifications_enable_mailing=True)
    # The test's own transaction never commits.
    monkeypatch.setattr("django.db.transaction.on_commit", lambda f, **_: f())
    emails = []
    monkeypatch.setattr(
        "core.tasks.send_notification_email", lambda *args: emails.append(args)
    )
    yield emails
    cache.clear()


def make_document(mode, name="Report"):
    return PublicDocument.objects.create(
        name=name,
        folder=Folder.get_root_folder(),
        file=ContentFile(b"secret", name="r.pdf"),
        filename="r.pdf",
        access_mode=mode,
    )


def show(portal, *documents):
    portal.content = {
        "sections": [
            {
                "items": [
                    {
                        "kind": "certificationDocument",
                        "title": d.name,
                        "target": {"dest": "document", "token": d.token},
                    }
                    for d in documents
                ]
            }
        ]
    }
    portal.save()


@pytest.fixture
def portal(sent):
    return Portal.objects.create(
        name="Acme Trust Center",
        folder=Folder.get_root_folder(),
        is_public=True,
        status=Portal.Status.PUBLISHED,
        access_terms="Keep it confidential.",
    )


def ask(portal, *documents, **overrides):
    return APIClient().post(
        f"/api/public/portals/{portal.public_token}/access-requests/",
        {
            "name": "C. Renard",
            "company": "Northgate",
            "email": "c.renard@northgate.example",
            "documents": [access.digest(d.token) for d in documents],
            "terms_version": access.digest(portal.access_terms),
            **overrides,
        },
        format="json",
    )


def open_link(sent, suffix="file/"):
    token = LINK.search(sent[-1][1])[1]
    return APIClient().get(f"/api/public/access/{token}/{suffix}")


def test_permanent_token_never_leaves_for_gated_documents(portal):
    gated = [make_document("request"), make_document("approval")]
    free = make_document("public")
    show(portal, *gated, free)
    client = APIClient()
    r = client.get(f"/api/public/portals/{portal.public_token}/")
    items = r.json()["sections"][0]["items"]
    assert [i["document"].get("access") for i in items] == ["request", "approval", None]
    for d in gated:
        assert d.token not in r.content.decode()
        assert str(d.id) not in r.content.decode()
        assert client.get(f"/api/public/documents/{d.token}/").status_code == 404
        assert (
            client.get(f"/api/public/access/{access.digest(d.token)}/").status_code
            == 404
        )
    assert client.get(f"/api/public/documents/{free.token}/").status_code == 200


def test_on_request_emails_a_working_link(portal, sent):
    doc = make_document("request")
    show(portal, doc)
    r = ask(portal, doc, email="C.Renard@Northgate.example", language="fr-FR")
    assert r.status_code == 202 and not r.content
    ((subject, body, recipient, html),) = sent
    assert recipient == "c.renard@northgate.example"
    assert "Bonjour" in body and 'href="' in html
    row = DocumentAccessRequest.objects.get()
    assert row.accepted_terms == "Keep it confidential."
    assert row.token_hash not in body

    info = open_link(sent, "")
    assert info.json()["name"] == "Report"
    row.refresh_from_db()
    assert row.download_count == 0
    assert b"".join(open_link(sent).streaming_content) == b"secret"
    row.refresh_from_db()
    assert row.download_count == 1 and row.last_downloaded_at


def test_visitor_text_stays_out_of_the_email(portal, sent):
    doc = make_document("request")
    show(portal, doc)
    ask(portal, doc, name="http://evil.example", company="[win](http://evil.example)")
    assert "evil.example" not in "".join(map(str, sent[0]))


@pytest.mark.parametrize(
    "stop",
    ["expire", "revoke", "unpublish", "untile", "delete_document", "delete_portal"],
)
def test_link_stops_working(portal, sent, stop):
    doc = make_document("request")
    show(portal, doc)
    ask(portal, doc)
    assert open_link(sent).status_code == 200
    rows = DocumentAccessRequest.objects.all()
    if stop == "expire":
        rows.update(expires_at=timezone.now() - timedelta(seconds=1))
    elif stop == "revoke":
        rows.update(status="revoked")
    elif stop == "unpublish":
        Portal.objects.filter(pk=portal.pk).update(status="draft")
    elif stop == "untile":
        # Another live portal still shows the document: not this visitor's concern.
        show(
            Portal.objects.create(name="Other", is_public=True, status="published"), doc
        )
        show(portal)
    elif stop == "delete_document":
        doc.delete()
    else:
        portal.delete()
    assert open_link(sent).status_code == 404
    assert open_link(sent, "").status_code == 404
    # What the visitor accepted outlives the document and the portal.
    assert rows.get().document_name == "Report"


def test_approval(admin_client, portal, sent):
    doc = make_document("approval")
    show(portal, doc)
    assert ask(portal, doc).status_code == 202
    assert ask(portal, doc).status_code == 202
    assert not sent
    row = DocumentAccessRequest.objects.get()

    def act(action):
        return admin_client.post(
            f"/api/document-access-requests/{row.id}/{action}/"
        ).status_code

    assert act("revoke") == 400
    assert act("approve") == 200
    assert len(sent) == 1 and open_link(sent).status_code == 200
    assert act("approve") == 400 and act("reject") == 400
    assert act("revoke") == 200
    assert open_link(sent).status_code == 404
    row.refresh_from_db()
    assert row.decided_by is not None


def test_revoked_visitor_needs_approval(admin_client, portal, sent):
    doc, other = make_document("request"), make_document("request", "Other")
    show(portal, doc, other)
    ask(portal, doc)
    ask(portal, doc)
    ask(portal, doc, email="someone.else@northgate.example")
    rows = DocumentAccessRequest.objects.filter(email="c.renard@northgate.example")
    url = "/api/document-access-requests/"
    r = admin_client.post(f"{url}{rows.first().id}/revoke/")
    assert r.status_code == 200
    # Both links of this visitor stop, the other visitor keeps theirs.
    links = [LINK.search(e[1])[1] for e in sent if LINK.search(e[1])]
    codes = [
        APIClient().get(f"/api/public/access/{link}/").status_code for link in links
    ]
    assert codes == [404, 404, 200]

    def emailed():
        return sum(bool(LINK.search(e[1])) for e in sent)

    # Same answer, on any portal and whatever the case, but no link.
    elsewhere = Portal.objects.create(
        name="Other", is_public=True, status="published", public_token="elsewhere"
    )
    show(elsewhere, doc)
    for where in (portal, elsewhere):
        r = ask(where, doc, email="C.Renard@Northgate.example")
        assert r.status_code == 202
    assert emailed() == 3 and rows.filter(status="pending").count() == 2
    # Another document is not concerned, and an approval still works.
    ask(portal, other)
    assert emailed() == 4
    again = rows.get(status="pending", portal=portal)
    assert admin_client.post(f"{url}{again.id}/approve/").status_code == 200
    assert emailed() == 5


def test_restriction_made_during_a_submission_applies(portal, sent):
    doc = make_document("request")
    show(portal, doc)
    PublicDocument.objects.update(access_mode="approval")
    visitor = {"name": "C", "company": "N", "email": "c@northgate.example"}
    access.submit(portal, [doc], visitor, "en", access.digest(portal.access_terms))
    assert DocumentAccessRequest.objects.get().status == "pending"
    assert not any(LINK.search(e[1]) for e in sent)

    # Taken offline meanwhile: `portal` is the copy loaded before.
    PublicDocument.objects.update(access_mode="request")
    DocumentAccessRequest.objects.all().delete()
    Portal.objects.update(status="draft")
    access.submit(portal, [doc], visitor, "en", access.digest(portal.access_terms))
    assert not DocumentAccessRequest.objects.exists()


def test_revoking_reaches_the_other_portals_one_can_manage(admin_client, portal, sent):
    doc = make_document("request")
    show(portal, doc)
    domains = [
        Folder.objects.create(name=n, parent_folder=Folder.get_root_folder())
        for n in ("Mine", "Theirs")
    ]
    others = [
        Portal.objects.create(name=f.name, folder=f, is_public=True, status="published")
        for f in domains
    ]
    for where in others:
        show(where, doc)
        ask(where, doc)
    mine, theirs = (where.access_requests.get() for where in others)
    manager = User.objects.create_user(email="manager@acme.example")
    RoleAssignment.objects.create(
        user=manager,
        role=Role.objects.get(name="BI-RL-DMA"),
        folder=domains[0],
        is_recursive=True,
    ).perimeter_folders.add(domains[0])
    client = APIClient()
    client.force_authenticate(manager)
    url = "/api/document-access-requests"
    assert client.post(f"{url}/{mine.id}/revoke/").status_code == 200
    theirs.refresh_from_db()
    assert theirs.status == "approved"

    ask(portal, doc, email="other@northgate.example")
    ask(others[1], doc, email="other@northgate.example")
    first = portal.access_requests.get()
    assert admin_client.post(f"{url}/{first.id}/revoke/").status_code == 200
    rows = DocumentAccessRequest.objects.filter(email="other@northgate.example")
    assert {r.status for r in rows} == {"revoked"} and len(rows) == 2


def test_approval_needs_a_live_document_and_mail(admin_client, portal, sent):
    doc = make_document("approval")
    show(portal, doc)
    ask(portal, doc)
    row = DocumentAccessRequest.objects.get()
    url = f"/api/document-access-requests/{row.id}/approve/"
    set_general(notifications_enable_mailing=False)
    assert admin_client.post(url).status_code == 400
    set_general(notifications_enable_mailing=True)
    show(portal)
    assert admin_client.post(url).status_code == 400
    row.refresh_from_db()
    assert row.status == "pending" and not sent


def test_answer_never_depends_on_the_address(portal, sent):
    on_request, reviewed = make_document("request"), make_document("approval")
    show(portal, on_request, reviewed)
    answers = [ask(portal, on_request, reviewed) for _ in range(3)]
    answers += [ask(portal, reviewed)]
    answers += [ask(portal, on_request) for _ in range(5)]
    assert {(r.status_code, r.content) for r in answers} == {(202, b"")}
    # The recipient limit held, silently.
    assert len(sent) < access.RECIPIENT_DAILY_LIMIT + 1
    count = len(sent)
    ask(portal, on_request, email="someone.else@northgate.example")
    assert len(sent) == count + 1


def test_portal_and_visitor_limits(portal, sent, monkeypatch, settings):
    doc = make_document("request")
    show(portal, doc)
    monkeypatch.setattr(access, "PORTAL_DAILY_LIMIT", 2)
    codes = [ask(portal, doc, email=f"v{i}@x.example").status_code for i in range(3)]
    assert codes == [202, 202, 429] and len(sent) == 2
    cache.clear()
    settings.DOCUMENT_ACCESS_THROTTLE_RATE = "1/hour"
    monkeypatch.setattr(access, "PORTAL_DAILY_LIMIT", 200)
    codes = [ask(portal, doc, email=f"w{i}@x.example").status_code for i in range(2)]
    assert codes == [202, 429]


def test_refused_submissions(portal, sent):
    doc, free, elsewhere = (make_document(m) for m in ("request", "public", "request"))
    show(portal, doc, free)
    assert ask(portal, free).status_code == 400
    assert ask(portal, elsewhere).status_code == 400
    assert ask(portal, doc, email="nope").status_code == 400
    assert ask(portal, doc, name="").status_code == 400
    assert ask(portal, doc, terms_version="old").status_code == 409
    set_general(notifications_enable_mailing=False)
    assert ask(portal, doc).status_code == 503
    assert not sent and not DocumentAccessRequest.objects.exists()


def test_gated_modes_need_mail(admin_client, portal):
    doc = make_document("public")
    url = f"/api/public-documents/{doc.id}/"

    def patch(**data):
        return admin_client.patch(url, data, format="json").status_code

    set_general(notifications_enable_mailing=False)
    assert patch(access_mode="request") == 400
    set_general(notifications_enable_mailing=True)
    assert patch(access_mode="approval") == 200
    set_general(notifications_enable_mailing=False)
    assert patch(access_mode="approval", name="Renamed") == 200
    assert patch(access_mode="public") == 200


@pytest.mark.parametrize("role, allowed", [("BI-UG-GAD", False), ("BI-UG-ADM", True)])
def test_who_sees_requests(portal, sent, role, allowed):
    doc = make_document("approval")
    show(portal, doc)
    ask(portal, doc)
    row = DocumentAccessRequest.objects.get()
    user = User.objects.create_user("someone@acme.example")
    user.user_groups.add(UserGroup.objects.get(name=role))
    client = APIClient()
    client.force_authenticate(user)
    base = "/api/document-access-requests/"
    listing = client.get(base).json()
    assert listing["count"] == (1 if allowed else 0)
    assert "token_hash" not in str(listing)
    r = client.post(f"{base}{row.id}/approve/")
    assert r.status_code == (200 if allowed else 404)
    assert client.post(base, {}, format="json").status_code in (403, 405)
    assert client.patch(f"{base}{row.id}/", {"status": "approved"}).status_code == 405


def test_requests_follow_the_portal(admin_client, portal, sent):
    doc = make_document("approval")
    show(portal, doc)
    ask(portal, doc)
    folder = Folder.objects.create(name="Sales", parent_folder=Folder.get_root_folder())
    r = admin_client.patch(
        f"/api/portals/{portal.id}/", {"folder": str(folder.id)}, format="json"
    )
    assert r.status_code == 200, r.content
    assert DocumentAccessRequest.objects.get().folder == folder


def test_cleanup_after_twelve_months(portal, sent):
    doc = make_document("approval")
    show(portal, doc)
    for i in range(4):
        ask(portal, doc, email=f"v{i}@x.example")
    old = timezone.now() - timedelta(days=366)
    recent = timezone.now() - timedelta(days=300)
    rows = list(DocumentAccessRequest.objects.all())
    for row, values in zip(
        rows,
        (
            {"created_at": old},
            {"created_at": old, "expires_at": old},
            {"created_at": old, "expires_at": recent},
            {},
        ),
    ):
        DocumentAccessRequest.objects.filter(pk=row.pk).update(**values)
    access.delete_old_requests()
    assert set(DocumentAccessRequest.objects.values_list("pk", flat=True)) == {
        rows[2].pk,
        rows[3].pk,
    }


def test_personal_link_is_redacted_from_logs():
    from ciso_assistant.settings import redact_upload_tokens

    event = redact_upload_tokens(
        None, None, {"request": "GET /api/public/access/s3cret-token/file/"}
    )
    assert event["request"] == "GET /api/public/access/REDACTED/file/"


@pytest.mark.parametrize(
    "role,allowed", [("BI-UG-GAD", False), ("BI-UG-GAP", False), ("BI-UG-ADM", True)]
)
def test_only_authors_get_the_file_behind_a_request(portal, sent, role, allowed):
    """Viewing a public document is enough to list it, not to skip the request."""
    doc = make_document("approval")
    user = User.objects.create_user("someone@acme.example")
    user.user_groups.add(UserGroup.objects.get(name=role))
    client = APIClient()
    client.force_authenticate(user)
    url = f"/api/public-documents/{doc.id}/"
    assert client.get(url).status_code == 200
    assert client.get(f"{url}file/").status_code == (200 if allowed else 403)
    # On S3 the address of the file is a signed link to it.
    assert "file" not in client.get(f"{url}object/").json()


def test_approvers_are_alerted(portal, sent, monkeypatch):
    from notifications.models import Notification
    from enterprise_core import tasks

    monkeypatch.setattr(
        access,
        "send_document_access_requested_notification",
        tasks.send_document_access_requested_notification.call_local,
    )
    for group in ("BI-UG-ADM", "BI-UG-GAD"):
        User.objects.create_user(f"{group.lower()}@acme.example").user_groups.add(
            UserGroup.objects.get(name=group)
        )
    approver = User.objects.get(email="bi-ug-adm@acme.example")

    def alerts():
        return [e[2] for e in sent if "portal-editor/requests" in e[1]]

    automatic, report = make_document("request"), make_document("approval")
    show(portal, automatic, report)
    ask(portal, automatic)
    assert not Notification.objects.exists() and not alerts()

    ask(portal, report)
    row = Notification.objects.get(recipient=approver)
    assert row.context == {"portal_name": "Acme Trust Center"}
    assert alerts().count(approver.email) == 1
    assert not Notification.objects.filter(
        recipient__email="bi-ug-gad@acme.example"
    ).exists()
    assert "bi-ug-gad@acme.example" not in alerts()

    # A second visitor the same day: the inbox row comes back unread, no second email.
    Notification.set_read(Notification.objects.all(), True)
    ask(portal, report, email="b@northgate.example")
    row.refresh_from_db()
    assert not row.is_read
    assert Notification.objects.filter(recipient=approver).count() == 1
    assert alerts().count(approver.email) == 1


def test_shared_notification_rows_match_the_community_ones():
    """The community registry tests do not see this type."""
    from core.email_utils import TEMPLATE_BASE_PATH
    from notifications.registry import NOTIFICATION_REGISTRY

    entry = NOTIFICATION_REGISTRY["document_access_requested"]
    assert entry.keys() == NOTIFICATION_REGISTRY["document_review_requested"].keys()
    for locale in ("en", "fr", "de", "nl", "hu"):
        for template in ("document_access_requested", "document_access_granted"):
            assert (TEMPLATE_BASE_PATH / locale / f"{template}.yaml").exists()
