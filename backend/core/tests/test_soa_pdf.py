"""The SoA document: full PDF report and public extract (PDF, XLSX)."""

from io import BytesIO

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from core.helpers import drop_soa_descriptions, soa_document
from core.models import AppliedControl
from core.views import render_soa_pdf

from core.tests.test_audit_word_export import (  # noqa: F401  (fixtures)
    admin_client,
    app_config,
    assessable_assessments,
    audit,
)


def pdf_text(content: bytes) -> str:
    return " ".join(
        " ".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)
        .replace("\u200b", "")
        .split()
    )


@pytest.fixture
def soa(admin_client, audit):  # noqa: F811
    """GET the SoA export of an audit holding one applied and one excluded requirement."""
    applied, excluded = assessable_assessments(audit)[:2]
    control = AppliedControl.objects.create(
        name="Secret firewall", folder=audit.folder, status="active"
    )
    applied.applied_controls.add(control)
    applied.observation = "=Security baseline"
    applied.save()
    excluded.result = "not_applicable"
    excluded.observation = ""
    excluded.save()

    def get(**params):
        response = admin_client.get(
            f"/api/compliance-assessments/{audit.id}/soa/", params
        )
        assert response.status_code == 200
        return response

    return get


@pytest.mark.django_db
def test_full_pdf_has_the_page_content(soa, audit):  # noqa: F811
    response = soa(export="pdf")
    assert response["Content-Type"] == "application/pdf"
    text = pdf_text(response.content)
    assert audit.name in text
    assert "Secret firewall" in text
    assert "=Security baseline" in text
    assert "Justification missing" in text
    assert "Excluded: 1." in text

    assert "Secret firewall" not in pdf_text(
        soa(export="pdf", include_controls="false").content
    )


@pytest.mark.django_db
def test_audit_metadata_can_be_left_out(soa, audit):  # noqa: F811
    for export in ("pdf", "md", "xlsx", "csv"):
        with_it = soa(export=export)
        without = soa(export=export, include_metadata="false")
        assert "soa_" in with_it["Content-Disposition"]
        assert f'"soa.{export}"' in without["Content-Disposition"]
        if export == "pdf":
            assert audit.name in pdf_text(with_it.content)
            assert audit.name not in pdf_text(without.content)
            assert audit.framework.name in pdf_text(without.content)
        elif export == "md":
            assert audit.name in with_it.content.decode()
            assert audit.name not in without.content.decode()


@pytest.mark.django_db
def test_public_extract_holds_no_internal_data(soa, audit):  # noqa: F811
    params = {
        "extract": "true",
        "include_controls": "true",  # ignored: an extract never lists controls
        "organization": "ACME",
        "scope": "The SaaS service",
        "certificate": "=No. 42",
    }
    response = soa(export="pdf", **params)
    assert "soa_public_extract.pdf" in response["Content-Disposition"]
    text = pdf_text(response.content)
    for shown in ("ACME", "The SaaS service", "No. 42", "=Security baseline"):
        assert shown in text
    for hidden in (audit.name, "Secret firewall", "Justification missing"):
        assert hidden not in text

    workbook = load_workbook(BytesIO(soa(export="xlsx", **params).content))
    sheet, about = workbook.worksheets
    cells = [str(c) for ws in workbook for r in ws.values for c in r if c]
    assert "'=Security baseline" in cells  # not a formula
    assert "'=No. 42" in cells
    assert not any(audit.name in c or "Secret firewall" in c for c in cells)
    assert [c.value for c in sheet[1]][:3] == ["Reference", "Theme", "Control"]
    assert ["Organization", "ACME"] in [list(r) for r in about.values]


@pytest.mark.parametrize("lang", ["en", "fr", "nl", "de", "hu", "tr"])
@pytest.mark.parametrize("extract", [True, False])
def test_every_locale_renders_awkward_content(lang, extract):
    row = {"assessable": True, "ra_id": "x", "selected": True, "applied_controls": []}
    tree = {
        "s": {
            "name": "Section",
            "children": {
                "a": {**row, "ref_id": "PROC.BCP_EXERCISE", "name": "#a *b* $c$ <d@e>"},
                "b": {**row, "description": "No name", "observation": "long " * 3000},
                "c": {**row, "name": "N", "observation": "https://x.y/" + "z" * 500},
            },
        }
    }
    document = soa_document(tree, "ISO", lang, extract=extract, details={"scope": ""})
    text = pdf_text(render_soa_pdf(document, ""))
    assert "#a *b* $c$ <d@e>" in text
    assert "No name" in text


def test_descriptions_can_be_dropped_except_in_place_of_a_name():
    base = {"assessable": True, "ra_id": "x"}
    named = {**base, "name": "Policies", "description": "Long text"}
    unnamed = {**base, "description": "Only text"}
    additional = [{"reference_control": {"name": "EDR", "description": "Long text"}}]
    additional.append({"reference_control": None})
    drop_soa_descriptions({"a": named, "b": unnamed}, additional)
    assert named["description"] == ""
    assert unnamed["description"] == "Only text"
    assert additional[0]["reference_control"]["description"] == ""


def test_short_references_stay_searchable():
    node = {"assessable": True, "ra_id": "x", "ref_id": "A.5.1", "name": "Policies"}
    pdf = render_soa_pdf(soa_document({"a": node}, "ISO"), "")
    assert "A.5.1" in PdfReader(BytesIO(pdf)).pages[0].extract_text()


def test_empty_and_unusable_logo_still_render():
    class Broken:
        class logo:
            @staticmethod
            def open(mode):
                return BytesIO(b"not an image")

    document = soa_document({}, "ISO", "en", extract=True)
    assert render_soa_pdf(document, "ACME", Broken).startswith(b"%PDF")


@pytest.mark.django_db
def test_extract_refuses_other_formats_and_keeps_cleared_fields_out(
    soa,
    admin_client,  # noqa: F811
    audit,  # noqa: F811
):
    for export in ("csv", "md"):
        response = admin_client.get(
            f"/api/compliance-assessments/{audit.id}/soa/",
            {"export": export, "extract": "true"},
        )
        assert response.status_code == 400
    cells = [
        list(r)
        for r in load_workbook(
            BytesIO(soa(export="xlsx", extract="true", standard="").content)
        )
        .worksheets[1]
        .values
    ]
    assert not any(r[0] == "Standard" for r in cells)


def test_additional_controls_follow_the_applied_controls_option():
    additional = [
        {
            "name": "EDR",
            "status": "active",
            "reference_control": None,
            "observation": "",
            "risk_scenarios": [],
        }
    ]
    for include, expected in ((True, 1), (False, 0)):
        document = soa_document(
            {}, "ISO", include_controls=include, additional_controls=additional
        )
        assert len(document["additional"]) == expected


def test_a_tall_row_breaks_across_pages():
    row = {"assessable": True, "ra_id": "x", "name": "Tall"}
    tree = {"a": {**row, "observation": "line\n" * 150 + "END"}}
    pdf = render_soa_pdf(soa_document(tree, "ISO", extract=True), "")
    # Kept whole, the row would sit on page 2 and run off its bottom.
    assert len(PdfReader(BytesIO(pdf)).pages) >= 3
