import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from core.models import ComplianceAssessment, Framework, RequirementNode
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder, User
from portals import views
from portals.models import FrameworkSnapshot, Portal, PublicDocument


pytestmark = pytest.mark.django_db


@pytest.fixture
def portal(app_config):
    gs, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS, defaults={"value": {}}
    )
    gs.value = {**(gs.value or {}), "custom_portals": True}
    gs.save()
    clear_feature_flags_cache()
    return Portal.objects.create(
        name="Trust center",
        folder=Folder.get_root_folder(),
        is_public=True,
        status=Portal.Status.PUBLISHED,
        branding={"tagline": "kept"},
    )


def public(portal):
    return APIClient().get(f"/api/public/portals/{portal.public_token}/")


@pytest.mark.parametrize(
    "branding",
    [
        {"logo_url": "", "contact_email": "", "description": ""},
        {"contact_email": "security@acme.example", "indexable": True},
        {"description": "x" * 1000},
    ],
)
def test_branding_accepted(authenticated_client, portal, branding):
    r = authenticated_client.patch(
        f"/api/portals/{portal.id}/", {"branding": branding}, format="json"
    )
    assert r.status_code == 200, r.content
    assert public(portal).json()["branding"] == branding


@pytest.mark.parametrize(
    "branding",
    [
        {"logo_url": "javascript:alert(1)"},
        {"contact_email": "not an email"},
        {"contact_email": ["a@b.example"]},
        {"contact_email": 5},
        {"indexable": "yes"},
        {"description": "x" * 1001},
    ],
)
def test_branding_refused(authenticated_client, portal, branding):
    r = authenticated_client.patch(
        f"/api/portals/{portal.id}/", {"branding": branding}, format="json"
    )
    assert r.status_code == 400, r.content
    portal.refresh_from_db()
    assert portal.branding == {"tagline": "kept"}


def test_section_layout(authenticated_client, portal):
    def save(**section):
        return authenticated_client.patch(
            f"/api/portals/{portal.id}/",
            {"content": {"sections": [{"title": "Docs", "items": [], **section}]}},
            format="json",
        ).status_code

    assert save() == 200
    assert public(portal).json()["sections"][0]["layout"] == ""
    assert save(layout="list") == 200
    assert public(portal).json()["sections"][0]["layout"] == "list"
    assert save(layout="carousel") == 400
    assert save(layout=["list"]) == 400


def test_document_tile_shows_size_and_type(portal, settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    doc = PublicDocument.objects.create(
        name="Policy",
        folder=portal.folder,
        file=ContentFile(b"x", name="p.pdf"),
        filename="policy.v2.pdf",
        size=2048,
    )
    portal.content = {
        "sections": [
            {
                "items": [
                    {
                        "kind": "certificationDocument",
                        "target": {"dest": "document", "token": token},
                    }
                    for token in (doc.token, "deleted")
                ]
            }
        ]
    }
    portal.save()
    items = public(portal).json()["sections"][0]["items"]
    assert items[0]["document"] == {"size": 2048, "extension": "pdf"}
    assert "document" not in items[1]


def _blocks(*items):
    return {"content": {"sections": [{"title": "S", "items": list(items)}]}}


TEXT = {"kind": "text", "title": "", "description": "We **test** our backups."}
QUESTION = {"kind": "question", "title": "Is data encrypted?", "description": "Yes."}
UPDATE = {"kind": "update", "title": "New report", "target": {"date": "2026-12-01"}}
SUBPROCESSOR = {
    "kind": "subprocessor",
    "title": "Hosting Co",
    "target": {"purpose": "Hosting", "location": "France", "url": "https://h.example"},
}


CONTROL = {
    "kind": "control",
    "title": "Backups tested every quarter",
    "target": {
        "theme": "Protect",
        "control": "5f0c9a52-6d1b-4c0e-9a53-0d3c1c1f6a11",
    },
}


def test_published_control_hides_its_source(authenticated_client, portal):
    r = authenticated_client.patch(
        f"/api/portals/{portal.id}/", _blocks(CONTROL), format="json"
    )
    assert r.status_code == 200, r.content
    portal.refresh_from_db()
    page = public(portal)
    (item,) = page.json()["sections"][0]["items"]
    assert item["target"] == {"theme": "Protect"}
    assert CONTROL["target"]["control"] not in page.content.decode()


def test_text_blocks_reach_the_public_page(authenticated_client, portal):
    noted = {**SUBPROCESSOR, "target": {**SUBPROCESSOR["target"], "note": "internal"}}
    r = authenticated_client.patch(
        f"/api/portals/{portal.id}/",
        _blocks(TEXT, QUESTION, UPDATE, noted),
        format="json",
    )
    assert r.status_code == 200, r.content
    portal.refresh_from_db()
    page = APIClient().get(f"/api/public/portals/{portal.public_token}/")
    text, question, update, subprocessor = page.json()["sections"][0]["items"]
    assert text["description"] == TEXT["description"]
    assert question["description"] == "Yes."
    assert update["target"] == UPDATE["target"]
    assert subprocessor["target"] == SUBPROCESSOR["target"]
    assert "internal" not in page.content.decode()


@pytest.mark.parametrize(
    "item",
    [
        {**TEXT, "title": "Our approach", "description": " "},
        {**TEXT, "description": "x" * 10_001},
        {**QUESTION, "description": " "},
        {**QUESTION, "title": ""},
        {**QUESTION, "target": {"url": 5}},
        {**QUESTION, "title": {"a": 1}},
        {**QUESTION, "description": "x" * 10_001},
        {**UPDATE, "target": {}},
        {**UPDATE, "target": {"date": "2026-13-01"}},
        {**UPDATE, "target": {"date": 20261201}},
        {**SUBPROCESSOR, "target": {"url": "javascript:alert(1)"}},
        {**SUBPROCESSOR, "target": {"purpose": "x" * 501}},
        {**SUBPROCESSOR, "target": ["a"]},
        {**CONTROL, "target": {"theme": "x" * 101}},
        {**CONTROL, "target": {"control": "not-an-id"}},
        {**CONTROL, "target": {"control": ["a"]}},
    ],
)
def test_text_blocks_refused(authenticated_client, portal, item):
    r = authenticated_client.patch(
        f"/api/portals/{portal.id}/", _blocks(item), format="json"
    )
    assert r.status_code == 400


@pytest.mark.parametrize(
    "item",
    [
        {**QUESTION, "description": " "},
        {**UPDATE, "target": {}},
        {**CONTROL, "title": ""},
        {"kind": "external", "title": "Status page", "target": {}},
        {"kind": "framework", "title": "ISO", "target": {}},
        {"kind": "certificationDocument", "title": "ISO", "target": {}},
    ],
)
def test_only_drafts_hold_unfinished_items(authenticated_client, portal, item):
    url = f"/api/portals/{portal.id}/"

    def patch(**data):
        return authenticated_client.patch(url, data, format="json").status_code

    assert patch(**_blocks(item)) == 400
    assert patch(status="draft", **_blocks(item)) == 200
    assert patch(**_blocks(item, item)) == 200
    assert patch(status="published") == 400
    portal.refresh_from_db()
    assert portal.status == Portal.Status.DRAFT
    assert patch(status="published", **_blocks(QUESTION)) == 200
    # Content saved before this rule must not block the other settings.
    Portal.objects.filter(pk=portal.pk).update(content=_blocks(item)["content"])
    assert patch(name="Renamed") == 200
    body = {"name": "New", "status": "published", **_blocks(item)}
    assert (
        authenticated_client.post("/api/portals/", body, format="json").status_code
        == 400
    )


def show(portal, *items):
    portal.content = {"sections": [{"title": "S", "items": list(items)}]}
    portal.save()


@pytest.mark.parametrize(
    "mode, hidden, headers",
    [
        ("both", set(), "ref_id,name,result,score"),
        ("score", {"non_compliant", "compliant"}, "ref_id,name,score"),
        ("result", {"1.5", "3.7", "max_score"}, "ref_id,name,result"),
    ],
)
def test_display_mode_is_applied_by_the_server(portal, mode, hidden, headers):
    """Hiding the results or the scores in the browser only would still publish them."""
    leaf = {
        "ref_id": "A.1",
        "name": "Leaf",
        "assessable": True,
        "result": "non_compliant",
        "score": 1.5,
        "children": [],
    }
    snapshot = FrameworkSnapshot.objects.create(
        name="S",
        folder=portal.folder,
        display_mode=mode,
        show_requirements=True,
        summary={
            "compliant": 0,
            "non_compliant": 1,
            "score": 3.7,
            "max_score": 5,
            "requirement_count": 1,
        },
        content=[{"ref_id": "A", "name": "Root", "children": [leaf]}],
    )
    show(portal, {"kind": "framework", "target": {"snapshot": str(snapshot.id)}})
    url = f"/api/public/snapshots/{snapshot.public_token}/"
    export = APIClient().get(f"{url}export/").content.decode()
    assert export.splitlines()[0] == headers
    for page in (
        public(portal).content.decode(),
        APIClient().get(url).content.decode(),
        export,
    ):
        assert not [value for value in hidden if value in page]
    summary = APIClient().get(url).json()["summary"]
    assert summary["requirement_count"] == 1


def test_documents_on_request_need_a_handler(
    authenticated_client, portal, settings, tmp_path
):
    """Without one, nothing can be restricted, and what already is stays closed."""
    settings.MEDIA_ROOT = str(tmp_path)
    settings.DOCUMENT_ACCESS_HANDLERS = []
    free, gated = (
        PublicDocument.objects.create(
            name=mode,
            folder=portal.folder,
            access_mode=mode,
            file=ContentFile(b"x", name="p.pdf"),
        )
        for mode in ("public", "approval")
    )
    show(
        portal,
        *(
            {
                "kind": "certificationDocument",
                "title": d.name,
                "target": {"dest": "document", "token": d.token},
            }
            for d in (free, gated)
        ),
    )
    page = public(portal)
    assert page.json()["access"]["available"] is False
    assert gated.token not in page.content.decode()
    assert APIClient().get(f"/api/public/documents/{gated.token}/").status_code == 404

    def set_mode(document, mode):
        return authenticated_client.patch(
            f"/api/public-documents/{document.id}/",
            {"access_mode": mode},
            format="json",
        ).status_code

    assert set_mode(free, "request") == 400
    assert set_mode(gated, "public") == 200
    assert APIClient().get(f"/api/public/documents/{gated.token}/").status_code == 200


def test_requirements_stay_private_until_the_author_opens_them(
    authenticated_client, portal
):
    r = authenticated_client.post(
        "/api/framework-snapshots/",
        {"name": "S", "folder": str(portal.folder_id)},
        format="json",
    )
    assert r.status_code == 201, r.content
    snapshot = FrameworkSnapshot.objects.get(name="S")
    snapshot.summary = {"compliant": 3, "requirement_count": 4}
    snapshot.content = [{"ref_id": "A.1", "name": "Secret gap"}]
    snapshot.save()
    show(portal, {"kind": "framework", "target": {"snapshot": str(snapshot.id)}})
    url = f"/api/public/snapshots/{snapshot.public_token}/"

    def answers():
        return [APIClient().get(u).status_code for u in (url, f"{url}export/")]

    (item,) = public(portal).json()["sections"][0]["items"]
    assert item["snapshot"]["summary"]["compliant"] == 3
    assert item["snapshot"]["token"] is None
    assert snapshot.public_token not in public(portal).content.decode()
    assert answers() == [404, 404]

    r = authenticated_client.patch(
        f"/api/framework-snapshots/{snapshot.id}/",
        {"show_requirements": True},
        format="json",
    )
    assert r.status_code == 200, r.content
    assert answers() == [200, 200]


@pytest.fixture
def snapshot(portal):
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="F", folder=root, urn="urn:x:f")
    for ref_id in ("basic", "full"):
        RequirementNode.objects.create(
            framework=framework,
            folder=root,
            urn=f"urn:x:f:{ref_id}",
            ref_id=ref_id,
            assessable=True,
            implementation_groups=[ref_id],
        )
    audit = ComplianceAssessment.objects.create(
        name="A", framework=framework, folder=root
    )
    audit.create_requirement_assessments()
    snapshot = FrameworkSnapshot.objects.create(
        name="S", folder=root, source_audit=audit, show_requirements=True
    )
    views._apply_snapshot_sync(snapshot)
    return snapshot


def captured(snapshot):
    snapshot.refresh_from_db()
    return [node["ref_id"] for node in snapshot.content]


def test_changing_the_groups_changes_the_content(
    authenticated_client, snapshot, monkeypatch
):
    def patch(**data):
        return authenticated_client.patch(
            f"/api/framework-snapshots/{snapshot.id}/", data, format="json"
        ).status_code

    assert captured(snapshot) == ["basic", "full"]
    synced_at = snapshot.synced_at
    with monkeypatch.context() as m:
        m.setattr(views, "can_snapshot_audit", lambda *args: False)
        assert patch(implementation_groups=["basic"]) == 403
        assert captured(snapshot) == ["basic", "full"]
        assert not snapshot.implementation_groups
        assert patch(name="Renamed") == 200
    captured(snapshot)
    assert snapshot.name == "Renamed" and snapshot.synced_at == synced_at

    assert patch(implementation_groups=["basic"]) == 200
    assert captured(snapshot) == ["basic"]

    FrameworkSnapshot.objects.update(source_audit=None)
    assert patch(implementation_groups=[]) == 400
    assert patch(name="Kept") == 200
    assert captured(snapshot) == ["basic"]


def test_edits_and_syncs_keep_what_changed_meanwhile(
    authenticated_client, snapshot, monkeypatch
):
    """The other editor saves between the moment a row is loaded and the moment it is saved."""
    url = f"/api/framework-snapshots/{snapshot.id}/"
    document = PublicDocument.objects.create(
        name="D",
        folder=Folder.get_root_folder(),
        file=ContentFile(b"x", name="d.pdf"),
        access_mode="public",
    )
    lock = views._lock

    def meanwhile(change):
        def change_then_lock(row):
            change()
            lock(row)

        monkeypatch.setattr(views, "_lock", change_then_lock)

    meanwhile(lambda: FrameworkSnapshot.objects.update(show_requirements=False))
    assert authenticated_client.post(f"{url}sync/").status_code == 200
    snapshot.refresh_from_db()
    assert snapshot.show_requirements is False

    meanwhile(lambda: PublicDocument.objects.update(access_mode="approval"))
    r = authenticated_client.patch(
        f"/api/public-documents/{document.id}/", {"name": "New"}, format="json"
    )
    assert r.status_code == 200, r.content
    document.refresh_from_db()
    assert (document.name, document.access_mode) == ("New", "approval")

    # The audit it now points to is the one that must be readable.
    other = ComplianceAssessment.objects.create(
        name="Other",
        framework=snapshot.source_audit.framework,
        folder=Folder.get_root_folder(),
    )
    monkeypatch.setattr(
        views, "can_snapshot_audit", lambda user, audit: audit.pk != other.pk
    )
    meanwhile(lambda: FrameworkSnapshot.objects.update(source_audit=other))
    assert authenticated_client.post(f"{url}sync/").status_code == 403


def test_file_is_withdrawn_when_its_tile_becomes_a_link(portal, settings, tmp_path):
    """The editor keeps the former file in the tile: it must not stay downloadable."""
    settings.MEDIA_ROOT = str(tmp_path)
    doc = PublicDocument.objects.create(
        name="Policy", folder=portal.folder, file=ContentFile(b"x", name="p.pdf")
    )
    target = {"dest": "document", "token": doc.token, "url": "https://old.internal"}
    show(portal, {"kind": "certificationDocument", "target": target})
    url = f"/api/public/documents/{doc.token}/"
    assert APIClient().get(url).status_code == 200
    assert "old.internal" not in public(portal).content.decode()

    show(
        portal, {"kind": "certificationDocument", "target": {**target, "dest": "link"}}
    )
    assert APIClient().get(url).status_code == 404
    assert doc.token not in public(portal).content.decode()


def test_leftovers_of_another_tile_type_stay_private(portal):
    leftovers = {"folder": "f-id", "reviewers": ["r-id"], "framework": "fw-id"}
    for kind, target in (
        ("external", {"url": "https://a.example"}),
        ("metric", {"value": 0}),
    ):
        show(
            portal,
            {
                "kind": kind,
                "title": "T",
                "icon": "fa-x",
                "target": {**target, **leftovers},
            },
        )
        (item,) = public(portal).json()["sections"][0]["items"]
        assert item == {
            "kind": kind,
            "title": "T",
            "description": "",
            "icon": "fa-x",
            "target": target,
        }


def test_third_party_accounts_get_no_internal_portal(portal):
    """The app sends them to their own dashboard; the API has to agree."""
    internal = Portal.objects.create(
        name="Staff", folder=portal.folder, status=Portal.Status.PUBLISHED
    )
    client = APIClient()
    for third_party, expected in ((False, 200), (True, 404)):
        user = User.objects.create_user(email=f"{third_party}@acme.example")
        User.objects.filter(pk=user.pk).update(is_third_party=third_party)
        client.force_authenticate(User.objects.get(pk=user.pk))
        assert bool(client.get("/api/portals/mine/").json()) is not third_party
        url = f"/api/portals/{internal.id}/content/"
        assert client.get(url).status_code == expected


def test_internal_portals_keep_the_token_of_documents_on_request(
    authenticated_client, portal
):
    def document(mode):
        return PublicDocument.objects.create(
            name=mode,
            folder=portal.folder,
            file=ContentFile(b"x", name="d.pdf"),
            access_mode=mode,
        )

    tiles = [
        {"kind": "certificationDocument", "target": {"token": d.token}}
        for d in (document("public"), document("approval"))
    ]
    internal = Portal.objects.create(
        name="Staff",
        folder=portal.folder,
        status=Portal.Status.PUBLISHED,
        content={"sections": [{"items": tiles}]},
    )
    items = authenticated_client.get(f"/api/portals/{internal.id}/content/").json()[
        "sections"
    ][0]["items"]
    assert items[0]["target"] == tiles[0]["target"]
    assert items[1]["target"] == {}


def test_uploaded_files_are_checked(authenticated_client, portal, settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)

    def upload(name, content=b"x", mime="text/html"):
        return authenticated_client.post(
            "/api/public-documents/",
            {
                "name": "File",
                "folder": str(portal.folder_id),
                "file": SimpleUploadedFile(name, content, mime),
            },
            format="multipart",
        )

    assert upload("page.html").status_code == 400
    assert upload("setup.exe").status_code == 400
    r = upload("report.pdf")
    assert r.status_code == 201, r.content
    # Served to visitors under the type of the file, not the one the uploader claimed.
    assert PublicDocument.objects.get(pk=r.json()["id"]).mime_type == "application/pdf"
    settings.ATTACHMENT_MAX_SIZE_MB = 0
    assert upload("report.pdf").status_code == 400


def test_copy_of_a_trust_center_is_a_draft_trust_center(authenticated_client, portal):
    show(
        portal,
        {"title": "Status", "kind": "external", "target": {"url": "https://a.example"}},
    )
    response = authenticated_client.post(f"/api/portals/{portal.id}/duplicate/")
    assert response.status_code == 201, response.json()
    clone = Portal.objects.get(id=response.json()["id"])
    assert (clone.is_public, clone.status) == (True, Portal.Status.DRAFT)
    assert clone.public_token not in ("", None, portal.public_token)
    assert (
        APIClient().get(f"/api/public/portals/{clone.public_token}/").status_code == 404
    )
