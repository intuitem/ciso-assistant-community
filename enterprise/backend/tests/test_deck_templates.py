"""Custom PowerPoint templates: upload check, download, and use at export."""

import io
import json

import pytest
from pptx import Presentation

from core.models import CustomWordTemplate, FindingsAssessment
from core.pptx_decks import SAMPLES, TEMPLATES
from enterprise_core.template_registry import WORD_TEMPLATE_REGISTRY

URL = "/api/custom-word-templates/"
DECKS = [
    k for k, meta in WORD_TEMPLATE_REGISTRY.items() if meta.get("format") == "pptx"
]


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


def _deck(text):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(0, 0, 9144000, 914400).text_frame.text = text
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _upload(client, key, content, name="custom.pptx"):
    record = client.post(
        URL, {"template_key": key, "language": "en", "is_active": True}, format="json"
    ).json()
    response = client.post(
        f"{URL}{record['id']}/upload/",
        content,
        content_type="application/octet-stream",
        HTTP_CONTENT_DISPOSITION=f"attachment; filename={name}",
    )
    return record["id"], response


@pytest.mark.parametrize("key", DECKS)
def test_registry_lists_what_a_deck_gets(key):
    sample = json.loads(
        (SAMPLES / f"{key.removesuffix('_deck')}_full.json").read_text()
    )
    documented = {v["name"] for v in WORD_TEMPLATE_REGISTRY[key]["variables"]}
    assert documented == set(sample)


@pytest.mark.django_db
@pytest.mark.parametrize("key", DECKS)
def test_the_starter_deck_can_be_uploaded_back(admin_client, key):
    starter = admin_client.get(f"{URL}download-default/{key}/de/")
    assert f"{key}_template_en.pptx" in starter["Content-Disposition"]
    content = b"".join(starter.streaming_content)
    assert content == (TEMPLATES / f"{key}_template_en.pptx").read_bytes()

    pk, response = _upload(admin_client, key, content)
    assert response.status_code == 200
    stored = admin_client.get(f"{URL}{pk}/download/")
    assert "presentationml" in stored["Content-Type"]
    assert b"".join(stored.streaming_content) == content


@pytest.mark.django_db
@pytest.mark.parametrize(
    "content, name, answer",
    [
        (
            _deck("{{ nope }}"),
            "custom.pptx",
            {
                "error": "pptxTemplateInvalid",
                "problem": "unknownVariable",
                "slide": 1,
            },
        ),
        (
            b"not a deck",
            "custom.pptx",
            {"error": "pptxTemplateRejected", "reasons": ["invalidFile"]},
        ),
        (_deck("x"), "custom.docx", {"file": "invalidFileType"}),
    ],
)
def test_broken_uploads_are_refused(admin_client, content, name, answer):
    pk, response = _upload(admin_client, "findings_deck", content, name)
    assert (response.status_code, response.json()) == (400, answer)
    template = CustomWordTemplate.objects.get(id=pk)
    assert not template.file and not template.is_active


@pytest.mark.django_db
def test_the_export_uses_the_custom_deck(admin_client, domain):
    binder = FindingsAssessment.objects.create(name="Pentest", folder=domain)
    _, response = _upload(
        admin_client, "findings_deck", _deck("Ours: {{ assessment.name }}")
    )
    assert response.status_code == 200

    export = admin_client.get(f"/api/findings-assessments/{binder.id}/pptx/")
    (slide,) = Presentation(io.BytesIO(export.content)).slides
    assert slide.shapes[0].text_frame.text == "Ours: Pentest"


@pytest.mark.django_db
def test_a_failing_custom_deck_never_falls_back(admin_client, domain):
    """It may leave out what the default shows."""
    binder = FindingsAssessment.objects.create(name="Pentest", folder=domain)
    _upload(admin_client, "findings_deck", _deck("fine"))
    template = CustomWordTemplate.objects.get()
    with template.file.storage.open(template.file.name, "wb") as f:
        f.write(_deck("{{ gone }}"))

    export = admin_client.get(f"/api/findings-assessments/{binder.id}/pptx/")
    assert export.status_code == 400
    assert export.json()["error"] == "pptxTemplateInvalid"

    template.file.storage.delete(template.file.name)
    export = admin_client.get(f"/api/findings-assessments/{binder.id}/pptx/")
    assert (export.status_code, export.json()) == (
        400,
        {"error": "pptxTemplateFailed"},
    )
