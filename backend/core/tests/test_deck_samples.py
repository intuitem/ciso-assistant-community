"""Sample data the custom decks are checked against at upload (`core.pptx_decks`)."""

import json
import os
from datetime import date

import pytest

from core.models import (
    AppliedControl,
    Asset,
    ComplianceAssessment,
    Evidence,
    FilteringLabel,
    RequirementNode,
    Terminology,
    Threat,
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
from ebios_rm.models import EbiosRMStudy, FearedEvent, OperationalScenario
from iam.models import User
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
    control = AppliedControl.objects.create(name="Deploy MFA", folder=binder.folder)
    evidence = Evidence.objects.create(name="Scan report", folder=binder.folder)
    label = FilteringLabel.objects.create(label="external", folder=binder.folder)
    for finding in (
        _finding(binder, "F-1", 4, description="Seen twice.", recommendation="Patch."),
        _finding(binder, "F-2", 3, due_date=date(2027, 1, 1)),
    ):
        finding.applied_controls.add(control)
        finding.evidences.add(evidence)
        finding.filtering_labels.add(label)


def _qualification():
    return Terminology.objects.filter(
        field_path=Terminology.FieldPath.QUALIFICATIONS
    ).first()


def _fill_scenarios(ra):
    """Every list of every scenario, so the loops over them are checked too."""
    asset = Asset.objects.create(name="ERP", folder=ra.folder)
    threat = Threat.objects.create(name="Ransomware", folder=ra.folder)
    owner = User.objects.get(email="admin@scenario-selection-tests.com")
    existing = AppliedControl.objects.create(name="Backups", folder=ra.folder)
    for scenario in ra.risk_scenarios.all():
        scenario.assets.add(asset)
        scenario.threats.add(threat)
        scenario.owner.add(owner.actor)
        scenario.qualifications.add(_qualification())
        scenario.existing_applied_controls.add(existing)


def _fill_study(study):
    owner = User.objects.get(email="admin@scenario-selection-tests.com").actor
    study.authors.add(owner)
    study.reviewers.add(owner)
    threat = Threat.objects.create(name="Phishing", folder=study.folder)
    for event in FearedEvent.objects.filter(ebios_rm_study=study):
        event.qualifications.add(_qualification())
    for scenario in OperationalScenario.objects.filter(ebios_rm_study=study):
        scenario.threats.add(threat)


@pytest.fixture
def sample(admin_client, setup, assessment, monkeypatch):  # noqa: F811
    """The context a deck is rendered with."""
    rendered = []

    def context_of(name, variant):
        full = variant == "full"
        monkeypatch.setattr(
            "core.views.base.render_deck",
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
                _fill_scenarios(setup["ra"])
                path += "/?scenario__within_tolerance=NO"
            else:
                setup["ra"].risk_scenarios.all().delete()
        elif name == "audit":
            if full:
                audit = _full_audit()
            else:
                audit = _make_audit(_load_framework())
                audit.create_requirement_assessments()
                # Results withheld: what they feed is None in the bare sample.
                audit.field_visibility = {
                    "result": {"auditor": "hidden", "respondent": "hidden"}
                }
                audit.save()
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
                _fill_scenarios(setup["ra"])
                _fill_study(study)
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


@pytest.mark.parametrize("name", DECKS)
def test_samples_keep_the_same_keys(name):
    """What is missing is None or empty, never absent: a template that passes
    both samples cannot fail later on a key that is not there."""

    def missing(full, bare, path=""):
        if not (isinstance(full, dict) and isinstance(bare, dict)):
            return set()
        # Series are named after what they count, scores after the framework.
        if path.endswith((".series", ".category_scores")):
            return set()
        return {f"{path}.{k}" for k in full.keys() ^ bare.keys()} | {
            key
            for k in full.keys() & bare.keys()
            for key in missing(full[k], bare[k], f"{path}.{k}")
        }

    full, bare = (
        json.loads((SAMPLES / f"{name}_{variant}.json").read_text())
        for variant in VARIANTS
    )
    assert missing(full, bare) == set()


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("name", DECKS)
def test_shipped_decks_pass_the_upload_check(name, lang):
    check_deck_override(
        name, (TEMPLATES / f"{name}_deck_template_{lang}.pptx").read_bytes()
    )


@pytest.mark.parametrize("name", DECKS)
def test_full_samples_fill_every_slide(name):
    """Or the check would skip the slides behind a condition. Counted per slide
    of the template: a repeated slide must not make up for a skipped one."""
    import io

    from pptx import Presentation

    from jinja2 import StrictUndefined

    from core.generators import DocxReportSandbox
    from core.pptx_render import _expand_slides

    template = (TEMPLATES / f"{name}_deck_template_en.pptx").read_bytes()
    context = json.loads((SAMPLES / f"{name}_full.json").read_text())
    prs = Presentation(io.BytesIO(template))
    count = len(prs.slides)
    kept = {
        number
        for number, *_ in _expand_slides(
            prs, DocxReportSandbox(undefined=StrictUndefined), context
        )
    }
    assert kept == set(range(1, count + 1))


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
        ("audit", "{{ charts.results.alt }}", "optionalData"),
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
