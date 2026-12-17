"""Sample data the custom decks are checked against at upload (`core.pptx_decks`)."""

import json
import os
from datetime import date

import pytest

from core.models import (
    AppliedControl,
    ComplianceAssessment,
    RequirementNode,
)
from core.pptx_decks import SAMPLES, TEMPLATES, check_deck_override, render_deck
from core.pptx_render import PptxFileRejected, PptxTemplateError
from core.tests.test_audit_findings_decks import _finding
from core.tests.test_audit_typst_pdf import _fill_every_loop, _shape
from core.tests.test_audit_word_export import (  # noqa: F401
    _load_framework,
    _make_audit,
    app_config,
    assessable_assessments,
)
from core.tests.test_findings_report_pdf import assessment  # noqa: F401
from core.tests.test_pptx_render import _deck
from core.tests.test_scenario_selection import (  # noqa: F401
    admin_client,
    domain,
    setup,
)
from ebios_rm.models import EbiosRMStudy
from ebios_rm.tests.test_ebios_deck import full_study
from global_settings.models import GlobalSettings

DECKS = ("risk", "audit", "findings", "ebios")
VARIANTS = ("full", "bare")


def _full_audit():
    framework = _load_framework()
    for i in range(2):
        urn = f"urn:intuitem:test:req_node:audit-word-reg:cat-extra-{i}"
        for node, parent in ((urn, None), (f"{urn}-req", urn)):
            RequirementNode.objects.create(
                framework=framework,
                folder=framework.folder,
                urn=node,
                parent_urn=parent,
                ref_id=f"X{i}",
                name=f"Extra {i}",
                assessable=parent is not None,
                order_id=100 + i,
            )
    audit = _make_audit(framework)
    audit.create_requirement_assessments()
    audit = ComplianceAssessment.objects.get(id=audit.id)
    _fill_every_loop(audit)
    audit.field_visibility = {
        "task_templates": {"auditor": "edit", "respondent": "edit"}
    }
    audit.scoring_enabled = audit.show_documentation_score = True
    audit.min_score, audit.max_score = 1, 5
    audit.save()
    rows = assessable_assessments(audit)
    for row in rows:
        row.result, row.is_scored = "compliant", True
        row.score, row.documentation_score = 4, 3
        row.save()
    for row, result in zip(rows, ("non_compliant", "partially_compliant")):
        row.result = result
        row.save()
    rows[0].applied_controls.add(
        AppliedControl.objects.create(
            name="Deploy MFA", folder=audit.folder, status="to_do", eta=date(2027, 1, 1)
        )
    )
    return audit


def _full_findings(binder):
    _finding(binder, "F-1", 4, description="Seen twice.", recommendation="Patch.")
    finding = _finding(binder, "F-2", 3, due_date=date(2027, 1, 1))
    finding.applied_controls.add(
        AppliedControl.objects.create(name="Deploy MFA", folder=binder.folder)
    )


@pytest.fixture
def sample(admin_client, setup, assessment, monkeypatch):  # noqa: F811
    """The context a deck is rendered with."""
    rendered = []

    def context_of(name, variant):
        full = variant == "full"
        monkeypatch.setattr(
            "core.views.render_deck",
            lambda name, lang, context: rendered.append(context) or b"",
        )
        if name == "risk":
            path = f"risk-assessments/{setup['ra'].id}/risk_assessment_pptx"
            if full:
                flags, _ = GlobalSettings.objects.get_or_create(
                    name=GlobalSettings.Names.FEATURE_FLAGS
                )
                flags.value = {**(flags.value or {}), "inherent_risk": True}
                flags.save()
                path += "/?scenario__within_tolerance=NO"
            else:
                setup["ra"].risk_scenarios.all().delete()
        elif name == "audit":
            if full:
                audit = _full_audit()
            else:
                audit = _make_audit(_load_framework())
                audit.create_requirement_assessments()
            path = f"compliance-assessments/{audit.id}/pptx"
        elif name == "ebios":
            matrix = setup["ra"].risk_matrix
            study = (
                full_study(matrix, setup["ra"])
                if full
                else EbiosRMStudy.objects.create(name="Empty", risk_matrix=matrix)
            )
            if full:
                study.compliance_assessments.add(_make_audit(_load_framework()))
            path = f"ebios-rm/studies/{study.id}/pptx"
        else:
            if full:
                _full_findings(assessment)
            path = f"findings-assessments/{assessment.id}/pptx"
        path = path if "?" in path else f"{path}/"
        assert admin_client.get(f"/api/{path}").status_code == 200
        return json.loads(json.dumps(rendered[-1], default=str))

    return context_of


@pytest.mark.django_db
@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("name", DECKS)
def test_samples_match_the_context(sample, name, variant):
    """Rewrite the samples with UPDATE_DECK_SAMPLES=1 after a context change."""
    fresh = sample(name, variant)
    path = SAMPLES / f"{name}_{variant}.json"
    if os.environ.get("UPDATE_DECK_SAMPLES"):
        path.write_text(json.dumps(fresh, indent=1, ensure_ascii=False) + "\n")
    assert _shape(json.loads(path.read_text())) == _shape(fresh)


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("name", DECKS)
def test_shipped_decks_pass_the_upload_check(name, lang):
    check_deck_override(
        name, (TEMPLATES / f"{name}_deck_template_{lang}.pptx").read_bytes()
    )


@pytest.mark.parametrize("name", DECKS)
def test_full_samples_fill_every_slide(name):
    """Or the check would skip the slides behind a condition."""
    import io

    from pptx import Presentation

    from core.pptx_render import render_pptx

    template = (TEMPLATES / f"{name}_deck_template_en.pptx").read_bytes()
    context = json.loads((SAMPLES / f"{name}_full.json").read_text())
    count = lambda content: len(Presentation(io.BytesIO(content)).slides)  # noqa: E731
    assert count(render_pptx(template, context)) >= count(template)


@pytest.mark.parametrize("name", DECKS)
def test_pasted_control_characters_do_not_break_a_deck(name):
    def dirty(value, key=""):
        if isinstance(value, dict):
            return {k: dirty(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [dirty(v, key) for v in value]
        typed = key in ("name", "description", "str", "categories", "label")
        return f"{value}\x0b\x1b" if typed and isinstance(value, str) else value

    context = json.loads((SAMPLES / f"{name}_full.json").read_text())
    assert render_deck(name, "en", dirty(context))


@pytest.mark.parametrize(
    "name, text, code",
    [
        ("risk", "{{ no_such_thing }}", "unknownVariable"),
        ("risk", "{{ top_scenarios[0].name }}", "optionalData"),
        ("audit", "{{ ''.__class__ }}", "notAllowed"),
        ("audit", "{{ charts.scores.alt }}", "optionalData"),
        ("findings", "{% if findings %}", "syntax"),
    ],
)
def test_upload_check_names_the_problem(name, text, code):
    with pytest.raises(PptxTemplateError) as error:
        check_deck_override(name, _deck("fine", text))
    assert (error.value.code, error.value.slide) == (code, 2)


def test_upload_check_refuses_other_files():
    with pytest.raises(PptxFileRejected):
        check_deck_override("risk", b"not a deck")
