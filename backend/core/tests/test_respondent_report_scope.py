"""A third-party respondent reads only their assigned requirements, without the
fields the audit hides from them, through every read and export endpoint."""

import io
import json
import zipfile

import pytest
from rest_framework.test import APIClient

from core.models import (
    Evidence,
    Framework,
    RequirementAssignment,
    StoredLibrary,
)
from core.startup import startup
from core.views import ComplianceAssessmentViewSet, RequirementAssessmentViewSet
from iam.models import Folder, User
from tprm.models import Entity, EntityAssessment, Representative
from tprm.services import create_enclave_audit, grant_respondent_access

LIBRARY_URN = "urn:lulustucru-dsn:risk:library:ans-hospiconnect-hopen2"
INTERNAL_EMAIL = "auditor@internal.test"


def _vendor(name, emails, domain, framework):
    entity = Entity.objects.create(name=name, folder=domain)
    users = []
    for email in emails:
        user = User.objects.create_user(email, is_third_party=True)
        Representative.objects.create(entity=entity, email=email, user=user)
        users.append(user)
    ea = EntityAssessment.objects.create(
        name=f"{name} EA", folder=domain, entity=entity
    )
    audit = create_enclave_audit(ea, framework)
    ea.compliance_assessment = audit
    ea.save()
    ea.representatives.set(users)
    grant_respondent_access(ea)
    return audit, users


@pytest.fixture
def setup(db):
    startup(sender=None, **{})
    assert StoredLibrary.objects.get(urn=LIBRARY_URN).load() is None
    framework = Framework.objects.filter(library__urn=LIBRARY_URN).first()
    domain = Folder.objects.create(
        name="Vendors",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    audit, (a1, a2) = _vendor("VendorA", ["a1@a.test", "a2@a.test"], domain, framework)
    other_audit, _ = _vendor("VendorB", ["b1@b.test"], domain, framework)

    auditor = User.objects.create_user(INTERNAL_EMAIL)
    audit.reviewers.set([auditor.actor])

    ra1, ra2 = audit.get_requirement_assessments(include_non_assessable=False)[:2]
    for ra, tag in ((ra1, "RA1"), (ra2, "RA2")):
        ra.result = "non_compliant"
        ra.score = 7
        ra.is_scored = True
        ra.observation = f"OBS_{tag}"
        ra.save()

    RequirementAssignment.objects.filter(compliance_assessment=audit).delete()
    for user, ra in ((a1, ra1), (a2, ra2)):
        assignment = RequirementAssignment.objects.create(
            compliance_assessment=audit,
            folder=audit.folder,
            status=RequirementAssignment.Status.IN_PROGRESS,
        )
        assignment.actor.set([user.actor])
        assignment.requirement_assessments.set([ra])

    client = APIClient()
    client.force_authenticate(user=a1)
    return client, audit, ra1, ra2, other_audit, a1


def _url(audit, action):
    return f"/api/compliance-assessments/{audit.id}/{action}/"


@pytest.mark.django_db
def test_requirement_assessment_api_hides_auditor_fields(setup):
    client, audit, ra1, ra2, *_ = setup
    detail = client.get(f"/api/requirement-assessments/{ra1.id}/").json()
    assert "result" not in detail
    assert "score" not in detail
    assert client.get(f"/api/requirement-assessments/{ra2.id}/").status_code == 404
    listed = client.get(
        f"/api/requirement-assessments/?compliance_assessment={audit.id}"
    ).json()["results"]
    assert [r["id"] for r in listed] == [str(ra1.id)]
    assert all("result" not in r for r in listed)


@pytest.mark.django_db
def test_audit_api_hides_computed_outcome(setup):
    client, audit, *_ = setup
    detail = client.get(f"/api/compliance-assessments/{audit.id}/").json()
    assert "computed_outcome" not in detail
    listed = client.get("/api/compliance-assessments/").json()["results"]
    assert all("computed_outcome" not in row for row in listed)


@pytest.mark.django_db
def test_csv_and_xlsx_hold_only_assigned_rows_without_hidden_fields(setup):
    client, audit, *_ = setup
    text = b"".join(client.get(_url(audit, "compliance_assessment_csv"))).decode()
    assert "OBS_RA2" not in text
    assert "OBS_RA1" in text
    assert "non_compliant" not in text

    xlsx = client.get(_url(audit, "xlsx"))
    assert xlsx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(xlsx.content)) as z:
        content = "".join(z.read(n).decode(errors="ignore") for n in z.namelist())
    assert "OBS_RA2" not in content
    assert "non_compliant" not in content


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action",
    [
        "export",
        "soa",
        "section_compliance",
        "controls_coverage",
        "evidence_coverage",
        "combined_tree",
    ],
)
def test_audit_wide_views_are_forbidden(setup, action):
    client, audit, *_ = setup
    assert client.get(_url(audit, action)).status_code == 403


@pytest.mark.django_db
def test_compare_is_forbidden(setup):
    client, audit, ra1, ra2, other_audit, a1 = setup
    url = _url(audit, "compare") + f"?compare_id={audit.id}"
    assert client.get(url).status_code == 403


@pytest.mark.django_db
def test_recap_skips_respondent_audits(setup):
    client, audit, *_ = setup
    rows = client.get("/api/compliance-assessments/recap/").json()
    assert str(audit.id) not in json.dumps(rows)


@pytest.mark.django_db
def test_inspect_requirement_has_no_metrics_from_respondent_audits(setup):
    client, audit, ra1, *_ = setup
    response = client.get(
        f"/api/requirement-nodes/{ra1.requirement_id}/inspect_requirement/"
    )
    assert response.status_code == 200
    assert "compliant_count" not in json.dumps(response.json().get("metrics"))


@pytest.mark.django_db
def test_tree_drops_evidence_flag_when_evidences_are_hidden(setup):
    client, audit, ra1, *_ = setup
    ra1.evidences.add(Evidence.objects.create(name="ev", folder=audit.folder))
    assert '"has_evidence"' in json.dumps(client.get(_url(audit, "tree")).json())
    audit.field_visibility = {"evidences": {"auditor": "edit", "respondent": "hidden"}}
    audit.save()
    body = json.dumps(client.get(_url(audit, "tree")).json())
    assert '"has_evidence"' not in body


@pytest.mark.django_db
def test_tree_and_aggregates_drop_hidden_fields(setup):
    client, audit, *_ = setup
    tree = client.get(_url(audit, "tree"))
    assert tree.status_code == 200
    body = json.dumps(tree.json())
    assert '"result"' not in body
    assert '"aggregated_score"' not in body

    donut = client.get(_url(audit, "donut_data")).json()
    assert donut["result"]["values"] == []
    score = client.get(_url(audit, "global_score")).json()
    assert score["implementation_score"] == -1


@pytest.mark.django_db
def test_word_report_has_no_internal_email_or_tally(setup):
    client, audit, *_ = setup
    response = client.get(_url(audit, "word_report"))
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as z:
        document = z.read("word/document.xml").decode()
    assert INTERNAL_EMAIL not in document


@pytest.mark.django_db
def test_attestation_only_after_closed_review(setup):
    client, audit, ra1, ra2, other_audit, a1 = setup
    url = _url(audit, "posture-pdf") + "?profile=attestation"
    detail = f"/api/compliance-assessments/{audit.id}/"
    assert client.get(url).status_code == 403
    assert client.get(detail).json()["attestation_ready"] is False
    RequirementAssignment.objects.filter(actor=a1.actor).update(
        status=RequirementAssignment.Status.SUBMITTED
    )
    draft = RequirementAssignment.objects.create(
        compliance_assessment=audit,
        folder=audit.folder,
        status=RequirementAssignment.Status.DRAFT,
    )
    draft.actor.set([a1.actor])
    assert client.get(detail).json()["attestation_ready"] is False
    assert client.get(url).status_code == 403
    RequirementAssignment.objects.filter(
        actor=a1.actor, status=RequirementAssignment.Status.SUBMITTED
    ).update(status=RequirementAssignment.Status.CLOSED)
    assert client.get(detail).json()["attestation_ready"] is True
    assert client.get(url).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action", ["compliance_assessment_csv", "xlsx", "export", "tree", "donut_data"]
)
def test_no_access_to_another_vendor(setup, action):
    client, audit, ra1, ra2, other_audit, a1 = setup
    assert client.get(_url(other_audit, action)).status_code in (403, 404)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "viewset,base",
    [
        (ComplianceAssessmentViewSet, "compliance-assessments"),
        (RequirementAssessmentViewSet, "requirement-assessments"),
    ],
)
def test_every_other_detail_action_is_forbidden(setup, viewset, base):
    """Deny by default: a new detail action stays closed to respondents until
    it is scoped and added to RESPONDENT_ACTIONS."""
    client, audit, ra1, *_ = setup
    pk = audit.id if viewset is ComplianceAssessmentViewSet else ra1.id
    for action in viewset.get_extra_actions():
        if not action.detail or action.__name__ in viewset.RESPONDENT_ACTIONS:
            continue
        for method in action.mapping:
            response = getattr(client, method)(f"/api/{base}/{pk}/{action.url_path}/")
            assert response.status_code == 403, (action.__name__, method)


@pytest.mark.django_db
def test_object_and_patch_responses_are_redacted(setup):
    client, audit, ra1, *_ = setup
    ra_url = f"/api/requirement-assessments/{ra1.id}/"
    for body in (
        client.get(ra_url + "object/").json(),
        client.patch(ra_url, {"observation": "new"}, format="json").json(),
    ):
        assert "result" not in body
        assert "score" not in body
    audit_object = client.get(_url(audit, "object")).json()
    assert "computed_outcome" not in audit_object


@pytest.mark.django_db
def test_representatives_must_represent_the_entity(setup, admin_user):
    _, audit, ra1, ra2, other_audit, a1 = setup
    admin = APIClient()
    admin.force_authenticate(user=admin_user)
    ea = EntityAssessment.objects.get(compliance_assessment=audit)
    url = f"/api/entity-assessments/{ea.id}/"
    outsider = User.objects.get(email="b1@b.test")
    response = admin.patch(url, {"representatives": [str(outsider.id)]}, format="json")
    assert response.status_code == 400
    assert "representatives" in response.json()
    response = admin.patch(url, {"representatives": [str(a1.id)]}, format="json")
    assert response.status_code == 200
