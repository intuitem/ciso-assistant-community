"""Smoke + redaction tests for the Typst audit posture PDF."""

from datetime import datetime, timedelta, timezone as dt_timezone
from io import BytesIO
import json
import os
import subprocess

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status

from pypdf import PdfReader
import pytest

from core.generators import (
    REPORT_PROFILES,
    TYPST_SAMPLE_DIR,
    TYPST_SAMPLE_READERS,
    audit_context_for_typst,
    check_typst_override,
    gen_audit_context,
    questionnaire_submissions,
)
from core.models import (
    Actor,
    ComplianceAssessment,
    RequirementAssessment,
    RequirementAssignment,
    RequirementAssignmentEvent,
)
from core.typst_render import TEMPLATE_DIR, localized_template, render_pdf
from core.helpers import (
    annotate_tree_with_aggregated_scores,
    get_sorted_requirement_nodes,
    scoped_requirement_assessments,
)
from core.models import RequirementNode
from iam.models import User

from core.tests.test_audit_word_export import (  # noqa: F401  (fixtures)
    admin_client,
    app_config,
    assessable_assessments,
    audit,
    audit_with_groups,
    respondent,
)


def _tree(audit_obj):
    tree = get_sorted_requirement_nodes(
        RequirementNode.objects.filter(framework=audit_obj.framework).all(),
        RequirementAssessment.objects.filter(compliance_assessment=audit_obj).all(),
        audit_obj.max_score
        if audit_obj.max_score is not None
        else audit_obj.framework.max_score,
        audit_obj.min_score
        if audit_obj.min_score is not None
        else audit_obj.framework.min_score,
    )
    annotate_tree_with_aggregated_scores(tree, audit_obj)
    return tree


def _context(audit_obj):
    return gen_audit_context(audit_obj.id, _tree(audit_obj), "en")


def _render(audit_obj, role, profile="full", lang="en"):
    payload, images = audit_context_for_typst(
        _context(audit_obj), audit_obj, role, lang, profile
    )
    from core.generators import REPORT_PROFILES

    template = localized_template(REPORT_PROFILES[profile]["template"], lang)
    return render_pdf(template, payload, images=images), payload


@pytest.mark.django_db
def test_renders_a_pdf_for_the_auditor(audit):
    pdf, _ = _render(audit, "auditor")
    assert pdf[:5] == b"%PDF-", "output is not a PDF"
    doc = PdfReader(BytesIO(pdf)).pages
    assert len(doc) >= 2
    assert audit.name in doc[0].extract_text()


@pytest.mark.django_db
def test_respondent_render_omits_hidden_fields(audit):
    _, payload = _render(audit, "respondent")
    hidden = set(payload["hidden_fields"])
    assert hidden, "expected the default visibility map to hide something"
    for ra in payload["requirement_assessments"]:
        assert not (hidden & set(ra)), f"hidden field leaked into payload: {ra}"


@pytest.mark.django_db
def test_respondent_pdf_text_has_no_auditor_only_values(audit):
    reqs = list(RequirementAssessment.objects.filter(compliance_assessment=audit))
    for req in reqs:
        req.observation = "canary-observation"
        req.save()

    pdf, payload = _render(audit, "respondent")
    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "canary-observation" in text, "sanity: visible content must be rendered"
    if "status" in set(payload["hidden_fields"]):
        assert "Progress:" not in text
    if "score" in set(payload["hidden_fields"]):
        assert "Score:" not in text


@pytest.mark.django_db
def test_posture_pdf_endpoint_returns_pdf(admin_client, audit):
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    response = admin_client.get(url)

    assert response.status_code == status.HTTP_200_OK
    assert response["Content-Type"] == "application/pdf"
    today = datetime.now(dt_timezone.utc).date().isoformat()
    assert f"{audit.name}-full-{today}.pdf" in response["Content-Disposition"]
    assert response.content[:5] == b"%PDF-"


@pytest.mark.django_db
def test_posture_pdf_endpoint_rejects_anonymous(audit):
    from rest_framework.test import APIClient

    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    response = APIClient().get(url)
    assert response.status_code in (
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
    )


@pytest.mark.django_db
def test_attestation_profile_renders_and_drops_measurement(audit):
    pdf, payload = _render(audit, "auditor", profile="attestation")
    assert pdf[:5] == b"%PDF-"

    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "Signatures" in text, "attestation must carry a signature block"

    # Dropped by the profile even though the reader is an auditor: the values must
    # be absent from the payload, not merely hidden by a template flag.
    for ra in payload["requirement_assessments"]:
        assert "score" not in ra
        assert "max_score" not in ra
        assert "extended_result" not in ra
    assert "category_scores" not in payload
    assert payload["charts"] == []


@pytest.mark.django_db
def test_full_profile_is_the_superset(audit):
    _, payload = _render(audit, "auditor", profile="full")
    assert payload["charts"], "full profile renders charts"
    assert "commitments" in payload
    assert "signatures" not in payload["sections"]


@pytest.mark.django_db
def test_scores_follow_the_audit_visibility_map(audit):
    """`score` is hidden from everyone by default; a scoring framework turns it on."""
    _, hidden_payload = _render(audit, "auditor", profile="full")
    assert "score" in hidden_payload["hidden_fields"]
    assert "category_scores" not in hidden_payload
    assert "category_radar.png" not in hidden_payload["charts"], (
        "a chart drawn from a hidden field must be dropped with it"
    )

    audit.field_visibility = {"score": {"auditor": "edit", "respondent": "hidden"}}
    audit.save()

    _, shown_payload = _render(audit, "auditor", profile="full")
    assert "score" not in shown_payload["hidden_fields"]
    assert "category_scores" in shown_payload
    assert "category_radar.png" in shown_payload["charts"]


@pytest.mark.django_db
def test_attestation_follows_the_respondent_visibility(audit):
    audit.field_visibility = {
        "result": {"auditor": "edit", "respondent": "hidden"},
        "score": {"auditor": "edit", "respondent": "hidden"},
        "applied_controls": {"auditor": "edit", "respondent": "hidden"},
    }
    audit.save()

    _, full = _render(audit, "auditor", profile="full")
    assert "score" not in full["hidden_fields"]

    _, att = _render(audit, "auditor", profile="attestation")
    # Configured hidden-from-respondent fields drop, even for an auditor caller...
    assert "score" in att["hidden_fields"]
    assert "applied_controls" in att["hidden_fields"]
    # ...except the verdict the auditor sends for countersignature.
    assert "result" not in att["hidden_fields"]
    for ra in att["requirement_assessments"]:
        assert "result" in ra
        assert "score" not in ra
        assert "applied_controls" not in ra

    _, own = _render(audit, "respondent", profile="attestation")
    assert "result" in own["hidden_fields"]
    assert all("result" not in ra for ra in own["requirement_assessments"])


@pytest.mark.django_db
def test_respondent_cannot_escalate_via_the_full_profile(audit):
    _, payload = _render(audit, "respondent", profile="full")
    assert "status" in payload["hidden_fields"]


@pytest.mark.django_db
def test_unknown_profile_is_rejected(admin_client, audit):
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    assert admin_client.get(url, {"profile": "nope"}).status_code == 400
    assert admin_client.get(url, {"profile": "attestation"}).status_code == 200


@pytest.mark.django_db
def test_attestation_endpoint_filename_carries_the_profile(admin_client, audit):
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    response = admin_client.get(url, {"profile": "attestation"})
    assert response.status_code == status.HTTP_200_OK
    today = datetime.now(dt_timezone.utc).date().isoformat()
    assert f"{audit.name}-attestation-{today}.pdf" in response["Content-Disposition"]
    assert response.content[:5] == b"%PDF-"


@pytest.mark.django_db
def test_attestation_is_a_content_record_not_an_analysis(audit):
    """Same content selection as the zip's audit_report.html: no generated aggregates."""
    _, payload = _render(audit, "auditor", profile="attestation")
    sections = payload["sections"]
    for generated in ("summary", "charts", "drifts", "categories", "controls"):
        assert generated not in sections, (
            f"{generated} is derived, not recorded content"
        )
    for recorded in ("requirements", "answers", "commitments", "tasks"):
        assert recorded in sections
    assert payload["charts"] == []


@pytest.mark.django_db
def test_requirement_rows_carry_questions_and_answers(audit):
    _, payload = _render(audit, "auditor", profile="attestation")
    assert all("answers" in ra for ra in payload["requirement_assessments"]), (
        "the respondent's input is what the countersigned copy records"
    )


@pytest.mark.django_db
def test_disclosure_never_overrides_a_framework_wide_hide(audit):
    """A field hidden from the auditor too is hidden for a reason the attestation
    must not second-guess — the external copy can never show more than the internal."""
    audit.field_visibility = {"result": {"auditor": "hidden", "respondent": "hidden"}}
    audit.save()

    _, att = _render(audit, "auditor", profile="attestation")
    assert "result" in att["hidden_fields"]
    for ra in att["requirement_assessments"]:
        assert "result" not in ra


@pytest.mark.django_db
def test_counterparty_block_is_absent_for_a_plain_internal_audit(audit):
    """An audit not reached through an entity assessment identifies no counterparty."""
    _, payload = _render(audit, "auditor", profile="attestation")
    assert payload["counterparty"] is None


@pytest.mark.django_db
def test_requirement_rows_carry_evidences_and_opted_in_tasks(audit):
    """`evidences` is visible by default; `task_templates` is HIDDEN until the audit
    opts in (third-party questionnaires do, via THIRD_PARTY_VISIBILITY)."""
    _, default_payload = _render(audit, "auditor", profile="full")
    for ra in default_payload["requirement_assessments"]:
        assert "evidences" in ra
        assert "task_templates" not in ra

    audit.field_visibility = {
        "task_templates": {"auditor": "edit", "respondent": "edit"}
    }
    audit.save()

    _, opted_in = _render(audit, "auditor", profile="full")
    for ra in opted_in["requirement_assessments"]:
        assert "task_templates" in ra


@pytest.mark.django_db
def test_hiding_result_drops_the_aggregates_derived_from_it(audit):
    """Redacting rows is not enough: totals and charts recompute the same thing."""
    audit.field_visibility = {"result": {"auditor": "hidden", "respondent": "hidden"}}
    audit.save()

    _, payload = _render(audit, "auditor", profile="full")
    assert "result" in payload["hidden_fields"]
    assert "req" not in payload, "the counts disclose the result distribution"
    assert "drifts_per_domain" not in payload
    for chart in ("compliance_donut.png", "compliance_radar.png", "completion_bar.png"):
        assert chart not in payload["charts"]
    for ra in payload["requirement_assessments"]:
        assert "result_key" not in ra, "the raw value must follow its label"


@pytest.mark.django_db
def test_long_observations_are_not_silently_dropped(audit):
    """A non-breakable block discards overflow without any visible marker."""
    marker = "TAILSENTINEL"
    for ra in RequirementAssessment.objects.filter(compliance_assessment=audit):
        ra.observation = ("Observation text that runs on and on. " * 240) + marker
        ra.save()

    pdf, _ = _render(audit, "auditor", profile="attestation")
    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert text.count(marker) >= 1, "the end of a long observation was clipped"


@pytest.mark.django_db
def test_scoping_helper_matches_the_interactive_endpoint(
    admin_client, audit, django_user_model
):
    """The PDF and `requirements_list` must scope rows the same way; an auditor with
    no respondent folders sees every assessment."""
    user = django_user_model.objects.filter(is_superuser=True).first()
    assert user is not None, "without a superuser the scoping contract is not exercised"
    assessments, hidden_urns = scoped_requirement_assessments(audit, user)
    total = audit.get_requirement_assessments(include_non_assessable=True).count()
    assert len(assessments) == total
    assert hidden_urns == set() or isinstance(hidden_urns, (set, frozenset))


@pytest.mark.django_db
@pytest.mark.parametrize("lang", ["en", "fr", "hu", "tr"])
def test_every_locale_template_renders(audit, lang):
    pdf, _ = _render(audit, "auditor", profile="attestation", lang=lang)
    assert pdf[:5] == b"%PDF-"


@pytest.mark.django_db
def test_locale_templates_do_not_drift(audit):
    """Self-contained templates are twins: a change to one must reach the other.

    Same page count and the same headings for the same payload; the strings differ
    but the structure must not.
    """
    en_pdf, _ = _render(audit, "auditor", profile="attestation", lang="en")
    fr_pdf, _ = _render(audit, "auditor", profile="attestation", lang="fr")

    en_doc = PdfReader(BytesIO(en_pdf)).pages
    fr_doc = PdfReader(BytesIO(fr_pdf)).pages
    assert len(en_doc) == len(fr_doc)

    fr_text = "".join(page.extract_text() for page in fr_doc)
    for english_only in ("Detailed results", "Signatures", "Assessed entity"):
        if english_only == "Signatures":
            continue  # spelled the same in French
        assert english_only not in fr_text, (
            "the French template still has English chrome"
        )


def test_unknown_locale_falls_back_whole():
    """No half-translated documents: an unauthored locale falls back entirely."""
    for stem in ("audit_report", "attestation"):
        assert localized_template(stem, "de") == f"{stem}_en.typ"
        assert localized_template(stem, "fr") == f"{stem}_fr.typ"
        assert localized_template(stem, "fr-CA") == f"{stem}_fr.typ"
        assert localized_template(stem, "hu") == f"{stem}_hu.typ"
        assert localized_template(stem, "hu-HU") == f"{stem}_hu.typ"
        assert localized_template(stem, "tr") == f"{stem}_tr.typ"
        assert localized_template(stem, "tr-TR") == f"{stem}_tr.typ"
        assert localized_template(stem, None) == f"{stem}_en.typ"


@pytest.mark.django_db
def test_turkish_template_does_not_drift_from_english(audit):
    """Same page count as the English twin, and none of its English chrome."""
    en_pdf, _ = _render(audit, "auditor", profile="attestation", lang="en")
    tr_pdf, _ = _render(audit, "auditor", profile="attestation", lang="tr")

    en_doc = PdfReader(BytesIO(en_pdf)).pages
    tr_doc = PdfReader(BytesIO(tr_pdf)).pages
    assert len(en_doc) == len(tr_doc)

    tr_text = "".join(page.extract_text() for page in tr_doc)
    for english_only in ("Detailed results", "Assessed entity", "Signatures"):
        assert english_only not in tr_text, (
            "the Turkish template still has English chrome"
        )


@pytest.mark.django_db
def test_turkish_requirement_status_values_are_localised(audit):
    """Progress comes from `i18n_dict`, not from the template: without a `tr`
    block it would fall back to English inside a Turkish document. The context is
    built with `tr` here, as the views do from the user's language preference."""
    for ra in RequirementAssessment.objects.filter(compliance_assessment=audit):
        ra.status = "in_progress"
        ra.result = "compliant"
        ra.save()

    context = gen_audit_context(audit.id, _tree(audit), "tr")
    payload, images = audit_context_for_typst(context, audit, "auditor", "tr", "full")
    statuses = {
        ra["status"] for ra in payload["requirement_assessments"] if "status" in ra
    }
    assert statuses == {"Devam ediyor"}

    pdf = render_pdf(localized_template("audit_report", "tr"), payload, images=images)
    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "Devam ediyor" in text
    assert "In progress" not in text, "status fell back to English"


def test_turkish_commitment_states_cover_every_state():
    from core.generators import _STATE_LABELS

    assert set(_STATE_LABELS["tr"]) == set(_STATE_LABELS["en"])


@pytest.mark.django_db
def test_hungarian_template_does_not_drift_from_english(audit):
    """Same page count as the English twin, and none of its English chrome."""
    en_pdf, _ = _render(audit, "auditor", profile="attestation", lang="en")
    hu_pdf, _ = _render(audit, "auditor", profile="attestation", lang="hu")

    en_doc = PdfReader(BytesIO(en_pdf)).pages
    hu_doc = PdfReader(BytesIO(hu_pdf)).pages
    assert len(en_doc) == len(hu_doc)

    hu_text = "".join(page.extract_text() for page in hu_doc)
    for english_only in ("Detailed results", "Assessed entity", "Signatures"):
        assert english_only not in hu_text, (
            "the Hungarian template still has English chrome"
        )


@pytest.mark.django_db
def test_hungarian_requirement_status_values_are_localised(audit):
    """Progress comes from `i18n_dict`, not from the template: without a `hu`
    block it would fall back to English inside a Hungarian document. The context is
    built with `hu` here, as the views do from the user's language preference."""
    for ra in RequirementAssessment.objects.filter(compliance_assessment=audit):
        ra.status = "in_progress"
        ra.result = "compliant"
        ra.save()

    context = gen_audit_context(audit.id, _tree(audit), "hu")
    payload, images = audit_context_for_typst(context, audit, "auditor", "hu", "full")
    statuses = {
        ra["status"] for ra in payload["requirement_assessments"] if "status" in ra
    }
    assert statuses == {"Folyamatban"}

    pdf = render_pdf(localized_template("audit_report", "hu"), payload, images=images)
    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "Folyamatban" in text
    assert "In progress" not in text, "status fell back to English"


def test_hungarian_commitment_states_cover_every_state():
    from core.generators import _STATE_LABELS

    assert set(_STATE_LABELS["hu"]) == set(_STATE_LABELS["en"])


@pytest.mark.django_db
def test_french_result_badges_are_singular(audit):
    """One badge qualifies one requirement. `i18n_dict` carries plurals because it
    was written for chart legends and aggregate counts, so the badge must not use it."""
    for ra in RequirementAssessment.objects.filter(compliance_assessment=audit):
        ra.result = "compliant"
        ra.save()

    pdf, _ = _render(audit, "auditor", profile="attestation", lang="fr")
    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    assert "Conforme" in text
    assert "Conformes" not in text, "badge picked up the plural aggregate label"


@pytest.mark.django_db
def test_charts_are_not_rendered_when_the_profile_drops_them(audit):
    """Matplotlib is ~99% of the context phase; a profile without charts must not
    pay for images it then discards."""
    from unittest.mock import patch

    with patch("core.generators.plot_donut") as donut:
        gen_audit_context(str(audit.id), _tree(audit), "en", charts=False)
    donut.assert_not_called()

    with patch("core.generators.plot_donut", wraps=None) as donut:
        gen_audit_context(str(audit.id), _tree(audit), "en", charts=True)
    assert donut.called


@pytest.mark.django_db
def test_cover_carries_generation_timestamp_and_document_id(audit):
    pdf, payload = _render(audit, "auditor", profile="attestation")
    assert payload["generated_at"], "traceability needs a full timestamp"
    text = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    assert str(audit.id) in text, "the audit uuid identifies the render"


@pytest.mark.django_db
def test_undertakings_follow_the_scoped_assessments(audit):
    """Commitments and tasks must obey the same row-level scope as the rows: a
    respondent must not see undertakings hanging off unassigned requirements."""
    from core.generators import audit_undertakings

    scoped = list(RequirementAssessment.objects.filter(compliance_assessment=audit))[:1]
    all_commitments, all_tasks = audit_undertakings(audit, "en")
    scoped_commitments, scoped_tasks = audit_undertakings(audit, "en", scoped)

    assert len(scoped_commitments) <= len(all_commitments)
    assert len(scoped_tasks) <= len(all_tasks)


@pytest.mark.django_db
def test_hidden_categories_drop_their_undertakings(audit):
    """`applied_controls` hidden means no control commitments reach the payload."""
    from core.generators import audit_undertakings

    commitments, _ = audit_undertakings(
        audit, "en", None, hidden={"applied_controls", "task_templates"}
    )
    assert commitments == []


def _override(profile_key, body):
    from django.core.files.base import ContentFile

    from core.models import CustomWordTemplate

    return CustomWordTemplate.objects.create(
        template_key=profile_key,
        language="en",
        file=ContentFile(body.encode(), name="custom.typ"),
    )


CUSTOM_TYPST = (
    "#let d = json(bytes(sys.inputs.data))\ncustom-override-marker #d.audit.name\n"
)


@pytest.mark.django_db
def test_posture_pdf_uses_the_custom_override(admin_client, audit):
    _override("audit_attestation", CUSTOM_TYPST)
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})

    attestation = admin_client.get(url, {"profile": "attestation"})
    text = PdfReader(BytesIO(attestation.content)).pages[0].extract_text()
    assert "custom-override-marker" in text
    assert audit.name in text

    full = admin_client.get(url)
    text = PdfReader(BytesIO(full.content)).pages[0].extract_text()
    assert "custom-override-marker" not in text, "override leaked to another profile"


@pytest.mark.django_db
def test_broken_override_fails_instead_of_falling_back(admin_client, audit):
    _override(
        "audit_posture", "#let d = json(bytes(sys.inputs.data))\n#d.no_such_key\n"
    )
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})

    response = admin_client.get(url)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"error": "customWordTemplateFailed"}


def test_override_compile_is_killed_past_the_timeout(monkeypatch):
    import subprocess

    from core import typst_render

    monkeypatch.setattr(typst_render, "OVERRIDE_TIMEOUT_SEC", 2)
    with pytest.raises(subprocess.TimeoutExpired):
        render_pdf(
            "", {}, source=b"#for i in range(100000) { for j in range(100000) {} }"
        )


@pytest.mark.django_db
def test_typst_override_passes_model_validation():
    from django.core.files.base import ContentFile

    from core.models import CustomWordTemplate, Folder

    template = CustomWordTemplate(
        template_key="audit_posture",
        language="en",
        folder=Folder.get_root_folder(),
        file=ContentFile(CUSTOM_TYPST.encode(), name="custom.typ"),
    )
    template.full_clean()


SUBMITTED_AT = datetime(2026, 11, 20, 14, 30, tzinfo=dt_timezone.utc)


def _assign(
    audit_obj: ComplianceAssessment, email: str, status: str
) -> RequirementAssignment:
    """An assignment of every requirement of `audit_obj` to a new respondent,
    with a submission event dated `SUBMITTED_AT`."""
    respondent = User.objects.create_user(email)
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=audit_obj, folder=audit_obj.folder, status=status
    )
    assignment.actor.add(Actor.objects.get_or_create(user=respondent)[0])
    assignment.requirement_assessments.set(
        RequirementAssessment.objects.filter(compliance_assessment=audit_obj)
    )
    event = RequirementAssignmentEvent.objects.create(
        assignment=assignment,
        event_type=RequirementAssignment.Status.SUBMITTED,
        event_actor=respondent,
        folder=audit_obj.folder,
    )
    RequirementAssignmentEvent.objects.filter(id=event.id).update(
        created_at=SUBMITTED_AT
    )
    return assignment


@pytest.mark.django_db
def test_attestation_states_when_the_questionnaire_was_submitted(
    audit: ComplianceAssessment,
) -> None:
    _assign(audit, "respondent@submission.test", "submitted")

    _, payload = _render(audit, "respondent", profile="attestation")

    assert payload["submissions"] == [
        {
            "respondents": "respondent@submission.test",
            "status_key": "submitted",
            "submitted_at": "2026-11-20 14:30:00 (UTC)",
        }
    ]


@pytest.mark.django_db
def test_a_questionnaire_sent_back_has_no_submission_time(
    audit: ComplianceAssessment,
) -> None:
    _assign(audit, "respondent@sent-back.test", "changes_requested")

    _, payload = _render(audit, "respondent", profile="attestation")

    assert payload["submissions"][0]["submitted_at"] == "-"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "lang, status_label, submitted_label",
    [
        ("en", "Submitted", "Submitted at"),
        ("fr", "Soumis", "Soumis le"),
        ("hu", "Beküldve", "Beküldés ideje"),
        ("tr", "Gönderildi", "Gönderilme zamanı"),
    ],
)
def test_attestation_cover_prints_the_submission(
    audit: ComplianceAssessment, lang: str, status_label: str, submitted_label: str
) -> None:
    _assign(audit, "respondent@cover.test", "submitted")

    pdf, _ = _render(audit, "respondent", profile="attestation", lang=lang)
    cover = PdfReader(BytesIO(pdf)).pages[0].extract_text()

    assert f"{status_label} (respondent@cover.test)" in cover
    assert f"{submitted_label} 2026-11-20 14:30:00 (UTC)" in cover


@pytest.mark.django_db
def test_contributors_have_no_dangling_separator_without_reviewers(
    audit: ComplianceAssessment,
) -> None:
    author = User.objects.create_user("author@contributors.test")
    audit.authors.set([Actor.objects.get_or_create(user=author)[0]])
    audit.reviewers.clear()

    _, payload = _render(audit, "auditor", profile="full")

    assert payload["contributors"] == "author@contributors.test"


@pytest.mark.django_db
def test_external_attestation_has_no_internal_emails(
    audit: ComplianceAssessment,
) -> None:
    author = User.objects.create_user("author@contributors.test")
    audit.authors.set([Actor.objects.get_or_create(user=author)[0]])

    _, payload = _render(audit, "auditor", profile="attestation")

    assert payload["contributors"] == ""


@pytest.mark.django_db
@pytest.mark.parametrize("profile", ["full", "attestation"])
@pytest.mark.parametrize("lang", ["en", "fr"])
def test_requirement_labels_are_not_quoted(
    audit: ComplianceAssessment, lang: str, profile: str
) -> None:
    RequirementAssessment.objects.filter(compliance_assessment=audit).update(
        observation="label-quote-canary"
    )

    pdf, _ = _render(audit, "auditor", profile=profile, lang=lang)
    text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)

    assert "Observation: label-quote-canary" in text
    assert "“" not in text and "”" not in text


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status, label",
    [
        ("closed", "Fermé"),
        ("draft", "Pas encore démarré"),
        ("changes_requested", "Modifications demandées"),
    ],
)
def test_attestation_status_matches_the_respondent_page(
    audit: ComplianceAssessment, status: str, label: str
) -> None:
    _assign(audit, "respondent@labels.test", status)

    pdf, _ = _render(audit, "respondent", profile="attestation", lang="fr")
    cover = PdfReader(BytesIO(pdf)).pages[0].extract_text()

    assert f"Statut du questionnaire {label}" in cover


@pytest.mark.django_db
def test_a_respondent_export_lists_only_their_own_assignment(
    audit_with_groups: ComplianceAssessment,
) -> None:
    audit = audit_with_groups
    first, second, *_ = assessable_assessments(audit)
    alice = respondent(audit, "alice@scope.test", [first])
    respondent(audit, "bob@scope.test", [second])
    assessments, _ = scoped_requirement_assessments(audit, alice)

    payload, _ = audit_context_for_typst(
        gen_audit_context(audit.id, _tree(audit), "en", assessments=assessments),
        audit,
        "respondent",
        profile="attestation",
        assessments=assessments,
    )

    assert [s["respondents"] for s in payload["submissions"]] == ["alice@scope.test"]


@pytest.mark.django_db
def test_score_aggregates_cover_only_the_respondents_requirements(
    audit_with_groups: ComplianceAssessment,
) -> None:
    audit = audit_with_groups
    RequirementAssessment.objects.filter(
        compliance_assessment=audit, requirement__assessable=True
    ).update(is_scored=True, score=80, result="compliant")
    first, second, *_ = assessable_assessments(audit)
    alice = respondent(audit, "alice@aggregate.test", [first])
    respondent(audit, "bob@aggregate.test", [second])
    assessments, _ = scoped_requirement_assessments(audit, alice)

    context = gen_audit_context(audit.id, _tree(audit), "en", assessments=assessments)

    assert context["overall_scores"]["item_count"] == 1


@pytest.mark.django_db
def test_only_the_attestation_computes_submissions(audit: ComplianceAssessment) -> None:
    _assign(audit, "respondent@profile.test", "submitted")

    _, full = _render(audit, "auditor", profile="full")

    assert "submissions" not in _context(audit)
    assert "submissions" not in full


@pytest.mark.django_db
def test_submission_time_is_the_last_submission(audit: ComplianceAssessment) -> None:
    assignment = _assign(audit, "respondent@resubmitted.test", "submitted")
    later = RequirementAssignmentEvent.objects.create(
        assignment=assignment,
        event_type=RequirementAssignment.Status.SUBMITTED,
        folder=audit.folder,
    )
    RequirementAssignmentEvent.objects.filter(id=later.id).update(
        created_at=SUBMITTED_AT + timedelta(days=2)
    )

    _, payload = _render(audit, "respondent", profile="attestation")

    assert payload["submissions"][0]["submitted_at"] == "2026-11-22 14:30:00 (UTC)"


@pytest.mark.django_db
def test_cover_names_the_respondents_when_several_answer(
    audit: ComplianceAssessment,
) -> None:
    _assign(audit, "first@several.test", "submitted")
    _assign(audit, "second@several.test", "in_progress")

    pdf, _ = _render(audit, "auditor", profile="attestation", lang="fr")
    cover = PdfReader(BytesIO(pdf)).pages[0].extract_text()

    assert "Soumis (first@several.test)" in cover
    assert "En cours (second@several.test)" in cover


@pytest.mark.django_db
def test_submissions_queries_do_not_grow_with_respondents(
    audit: ComplianceAssessment,
) -> None:
    assessments = list(
        RequirementAssessment.objects.filter(compliance_assessment=audit)
    )
    _assign(audit, "one@queries.test", "submitted")
    with CaptureQueriesContext(connection) as one_respondent:
        questionnaire_submissions(audit, assessments, dt_timezone.utc)

    _assign(audit, "two@queries.test", "submitted")
    _assign(audit, "three@queries.test", "submitted")
    with CaptureQueriesContext(connection) as three_respondents:
        questionnaire_submissions(audit, assessments, dt_timezone.utc)

    assert len(three_respondents) == len(one_respondent)


def _shape(value):
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    return None


def _fill_every_loop(audit_obj):
    """One row in each loop a template walks, so the upload check reaches them."""
    from core.models import AppliedControl, Commitment, Evidence, Question, TaskTemplate

    folder = audit_obj.folder
    control = AppliedControl.objects.create(
        name="Sample control", folder=folder, priority=1
    )
    task = TaskTemplate.objects.create(name="Sample task", folder=folder)
    evidence = Evidence.objects.create(name="Sample evidence", folder=folder)
    for target in (control, task):
        Commitment.objects.create(target=target, state=Commitment.State.COMMITTED)
    # Every row, so _shape (which reads the first) does not depend on row order.
    for i, ra in enumerate(
        RequirementAssessment.objects.filter(
            compliance_assessment=audit_obj, requirement__assessable=True
        )
    ):
        ra.applied_controls.add(control)
        ra.task_templates.add(task)
        ra.evidences.add(evidence)
        Question.objects.create(
            requirement_node=ra.requirement,
            urn=f"urn:sample:question:q{i}",
            text="Sample question",
            type=Question.Type.TEXT,
            folder=folder,
        )
    # As third-party questionnaires set it: the verdict is the auditor's.
    audit_obj.field_visibility = {
        "result": {"auditor": "edit", "respondent": "hidden"},
        "task_templates": {"auditor": "edit", "respondent": "edit"},
    }
    audit_obj.save()


@pytest.mark.django_db
@pytest.mark.parametrize("profile,role", TYPST_SAMPLE_READERS)
def test_upload_samples_match_the_payload(audit, profile, role):
    """Rewrite the samples with UPDATE_TYPST_SAMPLES=1 after a payload change."""
    _fill_every_loop(audit)
    payload, images = audit_context_for_typst(
        _context(audit), audit, role, "en", profile
    )
    fresh = json.loads(
        json.dumps({"payload": payload, "images": sorted(images)}, default=str)
    )
    path = TYPST_SAMPLE_DIR / f"{profile}_{role}.json"
    if os.environ.get("UPDATE_TYPST_SAMPLES"):
        path.write_text(json.dumps(fresh, indent=1, ensure_ascii=False) + "\n")
    assert _shape(json.loads(path.read_text())) == _shape(fresh)


@pytest.mark.parametrize(
    "override_key,template",
    [
        (spec["override_key"], path.name)
        for spec in REPORT_PROFILES.values()
        for path in sorted(TEMPLATE_DIR.glob(f"{spec['template']}_*.typ"))
    ],
)
def test_shipped_templates_pass_the_upload_check(override_key, template):
    check_typst_override(override_key, (TEMPLATE_DIR / template).read_bytes())


def test_upload_check_refuses_a_broken_template():
    with pytest.raises(subprocess.CalledProcessError):
        check_typst_override("audit_attestation", b"#data.missing.key")


# --- Branding logo in Typst reports (CA-1967) ---


@pytest.mark.django_db
def test_branding_logo_is_injected_into_report_inputs(audit, monkeypatch):
    import core.generators as gen

    monkeypatch.setattr(gen, "_branding_logo", lambda: ("logo.webp", b"LOGOBYTES"))
    # Works for a chart profile (full) and a chartless one (attestation): the
    # logo must survive the chart-clearing step.
    for profile in ("full", "attestation"):
        payload, images = audit_context_for_typst(
            _context(audit), audit, "auditor", "en", profile
        )
        assert payload["logo"] == "logo.webp"
        assert images.get("logo.webp") == b"LOGOBYTES"
        assert "logo.webp" not in payload["charts"]


@pytest.mark.django_db
def test_no_branding_logo_leaves_the_field_empty(audit, monkeypatch):
    import core.generators as gen

    monkeypatch.setattr(gen, "_branding_logo", lambda: None)
    payload, images = audit_context_for_typst(
        _context(audit), audit, "auditor", "en", "full"
    )
    assert payload["logo"] == ""
    assert not any(name.startswith("logo.") for name in images)


def test_a_guarded_logo_template_passes_the_upload_check():
    # `d.logo` is exposed to report templates; a guarded draw compiles against the
    # sample (where no logo is set), so authors can add the logo safely.
    source = (
        b'#let d = json(bytes(sys.inputs.data))\n#if d.logo != "" [ #image(d.logo) ]\n'
    )
    check_typst_override("audit_posture", source)


@pytest.mark.django_db
def test_report_renders_with_a_branding_logo(audit, monkeypatch):
    import core.generators as gen
    from core.generators import _BLANK_PNG

    monkeypatch.setattr(gen, "_branding_logo", lambda: ("logo.png", _BLANK_PNG))
    pdf, payload = _render(audit, "auditor")
    assert pdf[:5] == b"%PDF-"
    assert payload["logo"] == "logo.png"


@pytest.mark.django_db
def test_export_falls_back_when_the_logo_cannot_be_rendered(
    admin_client, audit, monkeypatch
):
    import core.generators as gen

    # A logo Typst cannot decode must not break the export (it rendered fine
    # before the logo feature); the default path retries without the logo.
    monkeypatch.setattr(gen, "_branding_logo", lambda: ("logo.png", b"not-an-image"))
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    response = admin_client.get(url)
    assert response.status_code == 200
    assert response.content[:5] == b"%PDF-"


@pytest.mark.django_db
def test_report_renders_with_an_svg_logo(audit, monkeypatch):
    import core.generators as gen

    svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        b'<rect width="10" height="10" fill="#000"/></svg>'
    )
    monkeypatch.setattr(gen, "_branding_logo", lambda: ("logo.svg", svg))
    pdf, payload = _render(audit, "auditor")
    assert pdf[:5] == b"%PDF-"
    assert payload["logo"] == "logo.svg"


@pytest.mark.django_db
def test_custom_override_falls_back_when_the_logo_cannot_be_rendered(
    admin_client, audit, monkeypatch
):
    import core.generators as gen

    # A guarded custom template + an undecodable logo must retry without the logo
    # (not return 400), like the built-in path does.
    monkeypatch.setattr(gen, "_branding_logo", lambda: ("logo.png", b"not-an-image"))
    _override(
        "audit_posture",
        "#let d = json(bytes(sys.inputs.data))\n"
        '#if d.logo != "" [ #image(d.logo) ]\n'
        "custom-logo-override\n",
    )
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    response = admin_client.get(url)
    assert response.status_code == 200
    assert response.content[:5] == b"%PDF-"
    assert (
        "custom-logo-override"
        in PdfReader(BytesIO(response.content)).pages[0].extract_text()
    )


def test_logo_fallback_does_not_retry_on_timeout(monkeypatch):
    from core.views import base as views

    calls = []

    def fake(template, payload, images=None, source=None):
        calls.append(payload.get("logo"))
        raise subprocess.TimeoutExpired(cmd="typst", timeout=60)

    monkeypatch.setattr(views, "render_pdf", fake)
    with pytest.raises(subprocess.TimeoutExpired):
        views._render_report_pdf_with_logo_fallback(
            "t", {"logo": "logo.png"}, {"logo.png": b"x"}
        )
    assert calls == ["logo.png"]  # a timeout is not retried


def test_logo_fallback_retries_once_without_the_logo(monkeypatch):
    from core.views import base as views

    calls = []

    def fake(template, payload, images=None, source=None):
        calls.append(payload.get("logo"))
        if payload.get("logo"):
            raise ValueError("undecodable logo")
        return b"%PDF-"

    monkeypatch.setattr(views, "render_pdf", fake)
    out = views._render_report_pdf_with_logo_fallback(
        "t", {"logo": "logo.png"}, {"logo.png": b"x"}
    )
    assert out == b"%PDF-"
    assert calls == ["logo.png", ""]  # tried with the logo, then retried without


def test_upload_check_rejects_a_typo_in_the_logo_branch():
    # The logo branch runs only when a logo is set; the upload check compiles the
    # sample both ways, so a typo there is caught at upload, not on a later export.
    source = (
        b"#let d = json(bytes(sys.inputs.data))\n"
        b'#if d.logo != "" [ #image(d.logo, hieght: 1.6cm) ]\n'
    )
    with pytest.raises(subprocess.CalledProcessError):
        check_typst_override("audit_posture", source)


@pytest.mark.django_db
def test_custom_override_with_an_unreadable_file_returns_400(admin_client, audit):
    override = _override(
        "audit_posture", "#let d = json(bytes(sys.inputs.data))\nhello\n"
    )
    override.file.storage.delete(override.file.name)  # file gone from storage
    url = reverse("compliance-assessments-posture-pdf", kwargs={"pk": str(audit.pk)})
    response = admin_client.get(url)
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"error": "customWordTemplateFailed"}


def test_oversized_raster_logo_is_downscaled_for_typst():
    from io import BytesIO

    from PIL import Image

    from core.generators import _LOGO_MAX_PX, _fit_logo_for_typst

    buf = BytesIO()
    Image.new("RGBA", (2000, 1200)).save(buf, format="PNG")
    data, ext = _fit_logo_for_typst(buf.getvalue(), "png")
    assert ext == "png"
    with Image.open(BytesIO(data)) as img:
        assert max(img.size) <= _LOGO_MAX_PX


def test_small_logo_and_svg_pass_through_unchanged():
    from io import BytesIO

    from PIL import Image

    from core.generators import _fit_logo_for_typst

    buf = BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="PNG")
    small = buf.getvalue()
    assert _fit_logo_for_typst(small, "png") == (small, "png")
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
    assert _fit_logo_for_typst(svg, "svg") == (svg, "svg")


def test_unprocessable_logo_is_dropped():
    from core.generators import _fit_logo_for_typst

    assert _fit_logo_for_typst(b"not-an-image", "png") is None


def test_high_resolution_logo_is_dropped_without_decoding():
    from io import BytesIO

    from PIL import Image

    from core.generators import _LOGO_MAX_SOURCE_PIXELS, _fit_logo_for_typst

    buf = BytesIO()
    Image.new("RGBA", (3000, 3000)).save(buf, format="PNG")
    assert 3000 * 3000 > _LOGO_MAX_SOURCE_PIXELS
    assert _fit_logo_for_typst(buf.getvalue(), "png") is None


def _webp_vp8x(width: int, height: int) -> bytes:
    body = (
        b"VP8X"
        + (10).to_bytes(4, "little")
        + b"\x00" * 4
        + (width - 1).to_bytes(3, "little")
        + (height - 1).to_bytes(3, "little")
    )
    return b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body


def _real_png(width: int, height: int) -> bytes:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (width, height)).save(buf, format="PNG")
    return buf.getvalue()


def test_oversized_webp_logo_is_dropped_from_its_header():
    # Tiny bytes claiming 8000x8000: dropped before Image.open builds a WebP decoder.
    from core.generators import _fit_logo_for_typst

    assert _fit_logo_for_typst(_webp_vp8x(8000, 8000), "webp") is None


def test_svg_with_oversized_embedded_raster_is_dropped():
    import base64

    from core.generators import _fit_logo_for_typst

    def svg_with(mime: bytes, raster: bytes) -> bytes:
        b64 = base64.b64encode(raster)
        return (
            b'<svg xmlns="http://www.w3.org/2000/svg"><image href="data:'
            + mime
            + b";base64,"
            + b64
            + b'"/></svg>'
        )

    oversized = svg_with(b"image/webp", _webp_vp8x(8000, 8000))
    assert _fit_logo_for_typst(oversized, "svg") is None
    small = svg_with(b"image/png", _real_png(64, 64))
    assert _fit_logo_for_typst(small, "svg") == (small, "svg")
