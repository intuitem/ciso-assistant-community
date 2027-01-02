"""The PowerPoint decks of audits and findings assessments."""

import io
from datetime import date

import pytest
from knox.models import AuthToken
from pptx import Presentation
from rest_framework.test import APIClient

from core.models import AppliedControl, Finding
from core.pptx_decks import DECK_CRITICAL
from core.pptx_render import check_pptx_file
from core.tests.test_audit_word_export import (  # noqa: F401
    admin_client,
    app_config,
    assessable_assessments,
    audit,
)
from core.tests.test_findings_report_pdf import assessment  # noqa: F401
from iam.models import Folder, User
from tprm.models import Entity


def _slides(client, path):
    response = client.get(f"/api/{path}/pptx/")
    assert response.status_code == 200
    check_pptx_file(response.content)
    slides = list(Presentation(io.BytesIO(response.content)).slides)
    text = _text(slides)
    assert "{{" not in text and "{%" not in text
    return slides


def _audit_slides(client, ca):
    return _slides(client, f"compliance-assessments/{ca.id}")


def _finding_slides(client, binder):
    return _slides(client, f"findings-assessments/{binder.id}")


def _titles(slides):
    return [slide.shapes.title.text_frame.text for slide in slides]


def _rows(slide):
    table = next(s for s in slide.shapes if s.has_table).table
    return [[cell.text for cell in row.cells] for row in table.rows][1:]


def _chart(slide):
    return next(s for s in slide.shapes if s.has_chart).chart


def _text(slides):
    return "\n".join(
        t.text or ""
        for slide in slides
        for t in slide._element.iter()
        if t.tag.endswith("}t")
    )


def _client(user):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


@pytest.fixture
def assessed(audit):  # noqa: F811
    """One requirement per result, and a control left to do on the gap."""
    rows = assessable_assessments(audit)
    for row, result in zip(
        rows, ("compliant", "partially_compliant", "non_compliant", "not_applicable")
    ):
        row.result = result
        row.save()
    control = AppliedControl.objects.create(
        name="Deploy MFA", folder=audit.folder, status="to_do", eta=date(2027, 1, 1)
    )
    done = AppliedControl.objects.create(
        name="Done already", folder=audit.folder, status="active"
    )
    rows[2].applied_controls.add(control, done)
    return audit


@pytest.mark.django_db
def test_audit_deck(admin_client, assessed):  # noqa: F811
    slides = _audit_slides(admin_client, assessed)
    titles = _titles(slides)
    assert titles[:3] == [assessed.name, "Scope and progress", "Results"]
    assert titles[-2:] == ["Main gaps", "Planned controls"]
    assert "33%" in _text([slides[1]]), "one of the three applicable ones complies"
    assert list(_chart(slides[2]).plots[0].series[0].values) == [1, 1, 1, 1, 0]
    gaps = _rows(slides[-2])
    assert [row[2] for row in gaps] == ["Non-compliant", "Partially compliant"]
    assert [row[0] for row in _rows(slides[-1])] == ["Deploy MFA"]


@pytest.mark.django_db
def test_audit_deck_leaves_hidden_results_out(admin_client, assessed):  # noqa: F811
    assessed.field_visibility = {
        **(assessed.field_visibility or {}),
        "result": {"auditor": "hidden", "respondent": "hidden"},
        "applied_controls": {"auditor": "hidden", "respondent": "hidden"},
    }
    assessed.save()
    slides = _audit_slides(admin_client, assessed)
    assert _titles(slides) == [assessed.name, "Scope and progress"]
    assert "33%" not in _text(slides) and "Deploy MFA" not in _text(slides)


@pytest.mark.django_db
def test_audit_deck_with_controls_hidden_but_results_shown(admin_client, assessed):  # noqa: F811
    """A hidden field is None, which the gap table's default() replaces."""
    assessed.field_visibility = {
        **(assessed.field_visibility or {}),
        "applied_controls": {"auditor": "hidden", "respondent": "hidden"},
    }
    assessed.save()
    slides = _audit_slides(admin_client, assessed)
    assert _titles(slides)[-1] == "Main gaps"
    assert [row[2] for row in _rows(slides[-1])] == [
        "Non-compliant",
        "Partially compliant",
    ]
    assert "None" not in _text(slides) and "Deploy MFA" not in _text(slides)


@pytest.mark.django_db
def test_audit_deck_hides_controls_the_user_cannot_view(assessed):
    from core.tests.test_scenario_selection import _hidden_domain, _reader

    hidden = AppliedControl.objects.create(
        name="hidden control", folder=_hidden_domain(), status="to_do"
    )
    assessable_assessments(assessed)[2].applied_controls.add(hidden)
    Folder.objects.filter(id=assessed.folder_id).update(content_type="DO")
    text = _text(_audit_slides(_client(_reader(assessed.folder)), assessed))
    assert "Deploy MFA" in text and "hidden" not in text


@pytest.mark.django_db
def test_findings_deck_hides_what_the_user_cannot_view(assessment):  # noqa: F811
    from core.tests.test_scenario_selection import _hidden_domain, _reader

    hidden = _hidden_domain()
    finding = _finding(assessment, "F-1", 4)
    for name, folder in (("Deploy MFA", assessment.folder), ("hidden control", hidden)):
        finding.applied_controls.add(
            AppliedControl.objects.create(name=name, folder=folder, status="to_do")
        )
    # People are named wherever they are linked; a third party follows its entity.
    supplier = Entity.objects.create(name="hidden supplier", folder=hidden)
    finding.owner.add(supplier.actor)
    assessment.authors.add(supplier.actor)
    Folder.objects.filter(id=assessment.folder_id).update(content_type="DO")
    reader = _client(_reader(assessment.folder))
    text = _text(_finding_slides(reader, assessment))
    assert "Finding F-1" in text and "hidden" not in text


def _finding(binder, ref_id, severity, status="identified", **kwargs):
    return Finding.objects.create(
        findings_assessment=binder,
        folder=binder.folder,
        ref_id=ref_id,
        name=f"Finding {ref_id}",
        severity=severity,
        status=status,
        **kwargs,
    )


@pytest.mark.django_db
def test_findings_deck(admin_client, assessment):  # noqa: F811
    _finding(assessment, "LOW", 1)
    _finding(assessment, "LATER", 4, due_date=date(2027, 5, 1))
    _finding(
        assessment, "SOON", 4, due_date=date(2027, 1, 1), description="**Bold** text"
    )
    _finding(assessment, "CLOSED", 4, status="closed")
    slides = _finding_slides(admin_client, assessment)
    assert _titles(slides) == [
        assessment.name,
        "Key figures",
        "Main open findings",
        "Finding SOON",
        "Finding LATER",
    ]
    assert [row[0] for row in _rows(slides[2])] == ["SOON", "LATER", "LOW"]
    assert list(_chart(slides[1]).plots[0].series[0].values) == [3, 1]
    assert "Bold text" in _text([slides[3]]), "Markdown is shown as plain text"


@pytest.mark.django_db
def test_findings_deck_caps_its_lists(admin_client, assessment):  # noqa: F811
    for i in range(12):
        _finding(assessment, f"C{i:02}", 4)
    slides = _finding_slides(admin_client, assessment)
    assert len(slides) == 3 + DECK_CRITICAL
    assert len(_rows(slides[2])) == 10 and "10 of 12" in _text([slides[2]])
    assert "Critical finding 1 of 12" in _text([slides[3]])


@pytest.mark.django_db
def test_empty_findings_deck_and_outsiders(admin_client, assessment):  # noqa: F811
    assert _titles(_finding_slides(admin_client, assessment)) == [assessment.name]
    outsider = User.objects.create_user("outsider@findings-deck-tests.com")
    response = _client(outsider).get(f"/api/findings-assessments/{assessment.id}/pptx/")
    assert response.status_code == 403
