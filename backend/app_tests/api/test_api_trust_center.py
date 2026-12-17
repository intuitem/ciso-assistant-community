import base64

import pytest
from django.core.files.base import ContentFile
from rest_framework.test import APIClient

from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder
from portals.models import Portal, PublicDocument
from portals.serializers import LOGO_MAX_BYTES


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


def data_uri(raw=b"x", mime="image/png"):
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def public(portal):
    return APIClient().get(f"/api/public/portals/{portal.public_token}/")


@pytest.mark.parametrize(
    "branding",
    [
        {"logo_data": data_uri(b"x" * LOGO_MAX_BYTES)},
        {"logo_data": data_uri(b"<svg/>", "image/svg+xml")},
        {"logo_data": "", "contact_email": "", "description": ""},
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
        {"logo_data": data_uri(b"x" * (LOGO_MAX_BYTES + 1))},
        {"logo_data": data_uri(mime="text/html")},
        {"logo_data": "https://acme.example/logo.png"},
        {"logo_data": "data:image/png;base64,A"},
        {"logo_data": data_uri() + '" onerror="x'},
        {"logo_data": data_uri() + "\n"},
        {"contact_email": "not an email"},
        {"contact_email": ["a@b.example"]},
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
        _blocks(QUESTION, UPDATE, noted),
        format="json",
    )
    assert r.status_code == 200, r.content
    portal.refresh_from_db()
    page = APIClient().get(f"/api/public/portals/{portal.public_token}/")
    question, update, subprocessor = page.json()["sections"][0]["items"]
    assert question["description"] == "Yes."
    assert update["target"] == UPDATE["target"]
    assert subprocessor["target"] == SUBPROCESSOR["target"]
    assert "internal" not in page.content.decode()


@pytest.mark.parametrize(
    "item",
    [
        {**QUESTION, "description": " "},
        {**QUESTION, "title": ""},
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
