"""A third-party respondent reads only their assigned requirements, without the
fields the audit hides from them, through every read and export endpoint."""

import io
import json
import zipfile

import openpyxl
import pytest
from pypdf import PdfReader
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from openpyxl import Workbook
from rest_framework.test import APIClient

from core.models import (
    Answer,
    AppliedControl,
    Asset,
    Comment,
    ComplianceAssessment,
    CustomWordTemplate,
    Evidence,
    EvidenceRevision,
    FindingsAssessment,
    Framework,
    Question,
    QuestionChoice,
    RequirementAssignment,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    StoredLibrary,
    TaskNode,
    TaskTemplate,
    ValidationFlow,
)
from core.startup import startup
from core.tasks import notify_audit_assignees
from core.utils import UserGroupCodename
from core.views import ComplianceAssessmentViewSet, RequirementAssessmentViewSet
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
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
def test_xlsx_questions_sheet_holds_only_assigned_rows(setup):
    client, audit, ra1, ra2, *_ = setup
    for ra, tag in ((ra1, "RA1"), (ra2, "RA2")):
        question = Question.objects.create(
            requirement_node=ra.requirement,
            urn=f"urn:test:q:{tag.lower()}",
            text=f"QUESTION_{tag}",
            type=Question.Type.TEXT,
            folder=ra.requirement.folder,
        )
        Answer.objects.create(
            requirement_assessment=ra,
            question=question,
            value=f"ANSWER_{tag}",
            folder=ra.folder,
        )

    def rows(user_client):
        workbook = openpyxl.load_workbook(
            io.BytesIO(user_client.get(_url(audit, "xlsx")).content)
        )
        header, *values = workbook["Questions"].iter_rows(values_only=True)
        records = [dict(zip(header, value)) for value in values]
        return {(r["question"], r["answer"], r["compliance_result"]) for r in records}

    # The respondent does not see the result, nor the other respondent's requirement.
    assert rows(client) == {("QUESTION_RA1", "ANSWER_RA1", None)}

    auditor = APIClient()
    auditor.force_authenticate(
        user=User.objects.create_superuser("admin@internal.test", "x")
    )
    assert rows(auditor) == {
        ("QUESTION_RA1", "ANSWER_RA1", "non_compliant"),
        ("QUESTION_RA2", "ANSWER_RA2", "non_compliant"),
    }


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
    evidence = Evidence.objects.create(name="ev", folder=audit.folder)
    # The flag counts an evidence that holds something.
    EvidenceRevision.objects.create(evidence=evidence, link="https://example.com/ev")
    ra1.evidences.add(evidence)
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
def test_attestation_only_after_submission(setup):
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


def _other_rows(setup):
    """An auditor comment and an evidence on the row the respondent is not assigned."""
    _, audit, ra1, ra2, *_ = setup
    auditor = User.objects.get(email=INTERNAL_EMAIL)
    hidden = Comment.objects.create(
        body="AUDITOR_NOTE",
        author=auditor,
        requirement_assessment=ra2,
        folder=audit.folder,
    )
    own = Comment.objects.create(
        body="OWN", author=auditor, requirement_assessment=ra1, folder=audit.folder
    )
    evidence = Evidence.objects.create(name="EV_RA2", folder=audit.folder)
    ra2.evidences.add(evidence)
    question = Question.objects.create(
        requirement_node=ra2.requirement, urn="urn:test:q:ra2", type="text"
    )
    answer = Answer.objects.create(
        requirement_assessment=ra2,
        question=question,
        value="SECRET",
        folder=audit.folder,
    )
    return hidden, own, evidence, answer


@pytest.mark.django_db
def test_answers_comments_and_evidences_of_other_rows_are_hidden(setup):
    client, audit, ra1, ra2, *_ = setup
    hidden, own, evidence, answer = _other_rows(setup)
    comments = client.get("/api/comments/").json()["results"]
    assert [c["id"] for c in comments] == [str(own.id)]
    assert INTERNAL_EMAIL not in json.dumps(comments)
    assert client.get(f"/api/comments/{hidden.id}/").status_code == 404
    assert client.get(f"/api/answers/{answer.id}/").status_code == 404
    assert (
        client.patch(
            f"/api/answers/{answer.id}/", {"value": "x"}, format="json"
        ).status_code
        == 404
    )
    posted = client.post(
        "/api/comments/",
        {"body": "x", "requirement_assessment": str(ra2.id)},
        format="json",
    )
    assert posted.status_code >= 400
    assert not Comment.objects.filter(body="x").exists()
    listed = client.get(_url(audit, "evidences-list")).json()
    assert str(evidence.id) not in json.dumps(listed)


def _control_and_scenario_comments(folder):
    author = User.objects.get(email=INTERNAL_EMAIL)
    control = AppliedControl.objects.create(name="Control", folder=folder)
    matrix = RiskMatrix.objects.create(
        name="Matrix", folder=Folder.get_root_folder(), json_definition={}
    )
    scenario = RiskScenario.objects.create(
        name="Scenario",
        risk_assessment=RiskAssessment.objects.create(
            name="RA", folder=folder, risk_matrix=matrix
        ),
    )
    return (
        Comment.objects.create(body="AC", applied_control=control, author=author),
        Comment.objects.create(body="RS", risk_scenario=scenario, author=author),
    )


@pytest.mark.django_db
def test_comments_on_unreadable_controls_and_scenarios_are_hidden(setup):
    client, audit, ra1, *_ = setup
    hidden = _control_and_scenario_comments(audit.folder)
    own = Comment.objects.create(body="own", requirement_assessment=ra1)
    listed = client.get("/api/comments/").json()["results"]
    assert [c["id"] for c in listed] == [str(own.id)]
    for comment in hidden:
        assert client.get(f"/api/comments/{comment.id}/").status_code == 404
        assert client.get(f"/api/comments/{comment.id}/object/").status_code == 404


@pytest.mark.django_db
def test_auditee_reads_comments_on_controls_but_not_on_scenarios(setup):
    domain = Folder.objects.create(
        name="Internal",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(domain)
    on_control, on_scenario = _control_and_scenario_comments(domain)

    def listed(group):
        user = User.objects.create_user(f"{group.name}@internal.test")
        user.user_groups.add(
            UserGroup.objects.get(folder=domain, name=group.value, builtin=True)
        )
        client = APIClient()
        client.force_authenticate(user=user)
        return {c["id"] for c in client.get("/api/comments/").json()["results"]}

    assert listed(UserGroupCodename.AUDITEE) == {str(on_control.id)}
    assert listed(UserGroupCodename.READER) == {
        str(on_control.id),
        str(on_scenario.id),
    }


@pytest.mark.django_db
def test_filters_and_ordering_on_hidden_fields_are_ignored(setup):
    client, audit, ra1, ra2, _, a1 = setup
    RequirementAssignment.objects.get(actor=a1.actor).requirement_assessments.add(ra2)
    for ra, score in ((ra1, 1), (ra2, 9)):
        ra.score = score
        ra.save()
    base = f"/api/requirement-assessments/?compliance_assessment={audit.id}"
    ids = lambda query: [r["id"] for r in client.get(base + query).json()["results"]]
    expected = ids("")
    assert len(expected) == 2
    for query in ("&result=compliant", "&result=non_compliant"):
        assert ids(query) == expected
    # Another audit showing result must not re-enable the filter on this one.
    other = ComplianceAssessment.objects.exclude(id=audit.id).first()
    other.field_visibility = {"result": {"auditor": "edit", "respondent": "edit"}}
    other.save()
    assert ids(f"&compliance_assessment={other.id}&result=compliant") == expected
    for query in ("score", "-score", "%20score", "%20-score", "-is_score_overridden"):
        assert ids(f"&ordering={query}") == expected
    autocomplete = (
        f"/api/requirement-assessments/autocomplete/?compliance_assessment={audit.id}"
    )
    expected = client.get(autocomplete).json()
    assert client.get(autocomplete + "&result=compliant").json() == expected


@pytest.mark.django_db
def test_analytics_skip_respondent_audits(setup):
    client, audit, *_ = setup
    response = client.get("/api/compliance-assessments/analytics/")
    assert response.status_code == 200
    assert str(audit.id) not in json.dumps(response.json())


@pytest.mark.django_db
def test_audit_observation_is_auditor_only_by_default(setup):
    client, audit, *_ = setup
    audit.observation = "AUDIT_OBS"
    audit.save()
    assert (
        "observation"
        not in client.get(f"/api/compliance-assessments/{audit.id}/").json()
    )
    response = client.get(_url(audit, "word_report"))
    with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as z:
        assert "AUDIT_OBS" not in z.read("word/document.xml").decode()
    audit.field_visibility = {
        **(audit.field_visibility or {}),
        "audit_observation": {"auditor": "edit", "respondent": "read"},
    }
    audit.save()
    assert (
        client.get(f"/api/compliance-assessments/{audit.id}/").json()["observation"]
        == "AUDIT_OBS"
    )


@pytest.mark.django_db
def test_broken_word_override_in_any_language_fails_closed(setup):
    client, audit, *_ = setup
    CustomWordTemplate.objects.create(
        template_key="audit_report",
        language="zz",
        file=ContentFile(b"not a docx", name="broken.docx"),
    )
    assert client.get(_url(audit, "word_report")).status_code == 400


@pytest.mark.django_db
def test_tree_hides_aggregates_when_na_is_anchored(setup):
    client, audit, ra1, *_ = setup
    audit.anchor_na_to_target = True
    audit.field_visibility = {
        **(audit.field_visibility or {}),
        "score": {"auditor": "edit", "respondent": "read"},
    }
    audit.save()
    ra1.result = "not_applicable"
    ra1.save()
    assert '"aggregated_score"' not in json.dumps(
        client.get(_url(audit, "tree")).json()
    )


@pytest.mark.django_db
def test_representative_user_is_not_writable(setup, admin_user):
    _, audit, *_ = setup
    admin = APIClient()
    admin.force_authenticate(user=admin_user)
    entity = EntityAssessment.objects.get(compliance_assessment=audit).entity
    outsider = User.objects.get(email="b1@b.test")
    response = admin.post(
        "/api/representatives/",
        {"entity": str(entity.id), "email": "c@a.test", "user": str(outsider.id)},
        format="json",
    )
    assert response.status_code == 201
    assert Representative.objects.get(email="c@a.test").user is None


@pytest.mark.django_db
def test_deleting_a_representative_revokes_access(setup, admin_user):
    _, audit, ra1, ra2, _, a1 = setup
    admin = APIClient()
    admin.force_authenticate(user=admin_user)
    ea = EntityAssessment.objects.get(compliance_assessment=audit)
    a2 = User.objects.get(email="a2@a.test")
    rep = Representative.objects.get(user=a2)
    assert admin.delete(f"/api/representatives/{rep.id}/").status_code == 204
    assert a2 not in ea.representatives.all()
    a2_client = APIClient()
    a2_client.force_authenticate(user=a2)
    assert a2_client.get(f"/api/compliance-assessments/{audit.id}/").status_code in (
        403,
        404,
    )
    assert a1 in ea.representatives.all()
    # a1 keeps exactly their own rows; a2's rows go to no one.
    assignments = RequirementAssignment.objects.filter(compliance_assessment=audit)
    assert {
        ra.id
        for a in assignments.filter(actor=a1.actor)
        for ra in a.requirement_assessments.all()
    } == {ra1.id}
    assert not assignments.filter(actor=a2.actor).exists()


@pytest.mark.django_db
def test_stale_representative_does_not_block_edits(setup, admin_user):
    _, audit, *_ = setup
    admin = APIClient()
    admin.force_authenticate(user=admin_user)
    ea = EntityAssessment.objects.get(compliance_assessment=audit)
    # Deleted before the cleanup existed: still on the assessment.
    Representative.objects.filter(email="a2@a.test").delete()
    url = f"/api/entity-assessments/{ea.id}/"
    assert admin.patch(url, {"name": "renamed"}, format="json").status_code == 200
    kept = [str(u.id) for u in ea.representatives.all()]
    assert admin.patch(url, {"representatives": kept}, format="json").status_code == 200


@pytest.mark.django_db
def test_evidence_and_tasks_of_other_rows_are_hidden(setup):
    client, audit, ra1, ra2, *_ = setup
    _, _, other_evidence, _ = _other_rows(setup)
    revision = EvidenceRevision.objects.create(
        evidence=other_evidence, folder=audit.folder
    )
    own_evidence = Evidence.objects.create(name="EV_RA1", folder=audit.folder)
    ra1.evidences.add(own_evidence)
    draft = Evidence.objects.create(name="EV_DRAFT", folder=audit.folder)
    task = TaskTemplate.objects.create(name="TT_RA2", folder=audit.folder)
    task.requirement_assessments.add(ra2)

    listed = json.dumps(client.get("/api/evidences/").json())
    assert "EV_RA2" not in listed
    assert "EV_RA1" in listed and "EV_DRAFT" in listed
    for url in (
        f"/api/evidences/{other_evidence.id}/",
        f"/api/evidence-revisions/{revision.id}/",
        f"/api/task-templates/{task.id}/",
    ):
        assert client.get(url).status_code == 404
        assert client.patch(url, {"name": "x"}, format="json").status_code == 404
        assert client.delete(url).status_code == 404
    assert "TT_RA2" not in json.dumps(client.get("/api/task-templates/").json())
    task_comment = Comment.objects.create(
        body="TASK_NOTE",
        author=User.objects.get(email=INTERNAL_EMAIL),
        task_template=task,
        folder=audit.folder,
    )
    assert client.get(f"/api/comments/{task_comment.id}/").status_code == 404
    assert Evidence.objects.filter(id=other_evidence.id).exists()

    audit.field_visibility = {
        **(audit.field_visibility or {}),
        "evidences": {"auditor": "edit", "respondent": "hidden"},
    }
    audit_level = Evidence.objects.create(name="EV_AUDIT", folder=audit.folder)
    audit.evidences.add(audit_level)
    audit.save()
    listed = json.dumps(client.get("/api/evidences/").json())
    assert "EV_RA1" not in listed and "EV_AUDIT" not in listed


def _archive(client, audit):
    response = client.get(_url(audit, "submission-archive"))
    assert response.status_code == 200
    return zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))


@pytest.mark.django_db
def test_submission_archive_holds_only_what_the_respondent_may_read(setup):
    client, audit, ra1, ra2, _, a1 = setup
    for ra, name in ((ra1, "own"), (ra2, "other")):
        evidence = Evidence.objects.create(name=name, folder=audit.folder)
        EvidenceRevision.objects.create(
            evidence=evidence,
            folder=audit.folder,
            link=f"https://{name}.test",
            attachment=ContentFile(name.encode(), name=f"{name}.txt"),
        )
        ra.evidences.add(evidence)
    assert client.get(_url(audit, "submission-archive")).status_code == 403

    RequirementAssignment.objects.filter(actor=a1.actor).update(
        status=RequirementAssignment.Status.SUBMITTED
    )
    with _archive(client, audit) as z:
        files = [n for n in z.namelist() if n.startswith("evidences/")]
        assert len(files) == 1 and z.read(files[0]) == b"own"
        name = files[0].removeprefix("evidences/")
        assert z.read("evidences.txt").decode() == f"own: {name}, https://own.test"
        text = "".join(
            page.extract_text()
            for page in PdfReader(io.BytesIO(z.read("attestation.pdf"))).pages
        )
    assert "OBS_RA1" in text
    assert "OBS_RA2" not in text
    assert "Non-compliant" not in text

    audit.field_visibility = {
        **(audit.field_visibility or {}),
        "evidences": {"auditor": "edit", "respondent": "hidden"},
    }
    audit.save()
    with _archive(client, audit) as z:
        assert z.namelist() == ["attestation.pdf"]


@pytest.mark.django_db
def test_submission_archive_leaves_out_unsent_assignments(setup):
    client, audit, ra1, ra2, _, a1 = setup
    for ra, name in ((ra1, "sent"), (ra2, "unsent")):
        evidence = Evidence.objects.create(name=name, folder=audit.folder)
        EvidenceRevision.objects.create(
            evidence=evidence, folder=audit.folder, link=f"https://{name}.test"
        )
        ra.evidences.add(evidence)
    RequirementAssignment.objects.filter(actor=a1.actor).update(
        status=RequirementAssignment.Status.SUBMITTED
    )
    unsent = RequirementAssignment.objects.create(
        compliance_assessment=audit,
        folder=audit.folder,
        status=RequirementAssignment.Status.DRAFT,
    )
    unsent.actor.set([a1.actor])
    unsent.requirement_assessments.set([ra2])
    with _archive(client, audit) as z:
        assert z.read("evidences.txt").decode() == "sent: https://sent.test"

    ra2.evidences.add(Evidence.objects.get(name="sent"))
    with _archive(client, audit) as z:
        assert z.read("evidences.txt").decode() == "sent: https://sent.test"

    unsent.requirement_assessments.add(ra1)
    with _archive(client, audit) as z:
        assert z.read("evidences.txt").decode() == "sent: https://sent.test"

    ra2.assignments.exclude(pk=unsent.pk).update(
        status=RequirementAssignment.Status.SUBMITTED
    )
    with _archive(client, audit) as z:
        assert z.read("evidences.txt").decode() == "sent: https://sent.test"


@pytest.mark.django_db
def test_submission_archive_fails_when_a_file_is_missing(setup):
    client, audit, ra1, *_, a1 = setup
    evidence = Evidence.objects.create(name="own", folder=audit.folder)
    revision = EvidenceRevision.objects.create(
        evidence=evidence,
        folder=audit.folder,
        attachment=ContentFile(b"own", name="own.txt"),
    )
    ra1.evidences.add(evidence)
    RequirementAssignment.objects.filter(actor=a1.actor).update(
        status=RequirementAssignment.Status.SUBMITTED
    )
    revision.attachment.storage.delete(revision.attachment.name)
    response = client.get(_url(audit, "submission-archive"))
    assert response.status_code == 500
    assert response.json() == {"error": "submissionArchiveFailed"}


@pytest.mark.django_db
def test_hidden_annotation_is_not_served_to_respondents(setup):
    client, audit, ra1, *_ = setup
    ra1.requirement.annotation = "Reviewer note"
    ra1.requirement.save()
    question = Question.objects.create(
        requirement_node=ra1.requirement,
        urn=f"{ra1.requirement.urn}:question:1",
        type="unique_choice",
        annotation="Question note",
    )
    QuestionChoice.objects.create(
        question=question,
        urn=f"{question.urn}:choice:1",
        value="Yes",
        annotation="Choice note",
    )
    notes = ("Reviewer note", "Question note", "Choice note")
    assignment = ra1.assignments.get()
    auditor = APIClient()
    auditor.force_authenticate(
        user=User.objects.create_superuser("admin@internal.test", "x")
    )
    urls = [
        f"/api/requirement-assignments/{assignment.id}/requirements_list/",
        _url(audit, "requirements_list"),
        f"/api/requirement-assessments/{ra1.id}/",
        _url(audit, "compliance_assessment_csv"),
    ]

    assert all("Reviewer note" in client.get(url).content.decode() for url in urls)

    audit.field_visibility["annotation"] = {"auditor": "read", "respondent": "hidden"}
    audit.save()
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200
        assert not any(note in response.content.decode() for note in notes)
        assert "Reviewer note" in auditor.get(url).content.decode()
    served = auditor.get(urls[1]).content.decode()
    assert "Question note" in served and "Choice note" in served
    xlsx = lambda c: str(
        [
            *openpyxl.load_workbook(
                io.BytesIO(c.get(_url(audit, "xlsx")).content)
            ).active.values
        ]
    )
    assert "Reviewer note" not in xlsx(client)
    assert "Reviewer note" in xlsx(auditor)


@pytest.mark.django_db
def test_annotations_of_mapping_links_follow_the_annotation_setting(setup):
    client, audit, ra1, *_ = setup
    ra1.mapping_inference = {
        "source_requirement_assessments": {
            "urn:test:source:1": {"str": "Source 1", "annotation": "Link note"}
        }
    }
    ra1.save()
    auditor = APIClient()
    auditor.force_authenticate(
        user=User.objects.create_superuser("admin@internal.test", "x")
    )
    urls = [
        f"/api/requirement-assignments/{ra1.assignments.get().id}/requirements_list/",
        _url(audit, "requirements_list"),
        f"/api/requirement-assessments/{ra1.id}/",
    ]
    trees = [_url(audit, action) for action in ("tree", "combined_tree", "soa")]
    for hidden_from, reader in (("respondent", client), ("auditor", auditor)):
        for access in ("hidden", "read"):
            audit.field_visibility = {
                "result": {"auditor": "edit", "respondent": "read"},
                "annotation": {
                    "auditor": "read",
                    "respondent": "read",
                    hidden_from: access,
                },
            }
            audit.save()
            for url in urls:
                body = reader.get(url).content.decode()
                assert "Source 1" in body
                assert ("Link note" in body) is (access == "read")
    # The trees leave them out for every reader
    for url in trees:
        body = auditor.get(url).content.decode()
        assert "Source 1" in body
        assert "Link note" not in body


@pytest.mark.django_db
@pytest.mark.parametrize("old_format", [False, True])
def test_mapping_inference_follows_the_result_and_score_settings(setup, old_format):
    client, audit, ra1, *_ = setup
    source = {"str": "Source 1", "score": 4242, "is_scored": True}
    ra1.mapping_inference = {
        "result": "non_compliant",
        **(
            {"source_requirement_assessment": source}
            if old_format
            else {"source_requirement_assessments": {"urn:test:source:1": source}}
        ),
    }
    ra1.save()
    urls = [
        f"/api/requirement-assignments/{ra1.assignments.get().id}/requirements_list/",
        _url(audit, "requirements_list"),
        f"/api/requirement-assessments/{ra1.id}/",
        _url(audit, "tree"),
    ]
    shown = {"auditor": "edit", "respondent": "read"}
    hidden = {"auditor": "edit", "respondent": "hidden"}
    for result, score in ((hidden, shown), (shown, hidden), (shown, shown)):
        audit.field_visibility = {"result": result, "score": score, "is_scored": score}
        audit.save()
        for url in urls:
            response = client.get(url)
            assert response.status_code == 200
            body = response.content.decode()
            assert ("Source 1" in body) is (result is shown), url
            assert ('"score":4242' in body) is (result is shown and score is shown), url

    auditor = APIClient()
    auditor.force_authenticate(
        user=User.objects.create_superuser("admin@internal.test", "x")
    )
    everyone_hidden = {"auditor": "hidden", "respondent": "hidden"}
    audit.field_visibility = {"result": everyone_hidden, "score": everyone_hidden}
    audit.save()
    for url in urls[:3]:
        assert '"score":4242' in auditor.get(url).content.decode(), url
    audit.field_visibility = {"score": everyone_hidden}
    audit.save()
    assert '"score":4242' in auditor.get(urls[3]).content.decode()


@pytest.mark.django_db
def test_last_sent_date_follows_the_emails(setup, monkeypatch):
    _, audit, *_ = setup
    admin = APIClient()
    admin.force_authenticate(
        user=User.objects.create_superuser("admin@internal.test", "x")
    )
    ea = EntityAssessment.objects.get(compliance_assessment=audit)

    def sent_at():
        detail = admin.get(f"/api/entity-assessments/{ea.id}/").json()
        row = next(
            r
            for r in admin.get("/api/entity-assessments/").json()["results"]
            if r["id"] == str(ea.id)
        )
        assert row["questionnaire_sent_at"] == detail["questionnaire_sent_at"]
        return detail["questionnaire_sent_at"]

    def unreachable(*args, **kwargs):
        raise OSError

    for mailing in (unreachable, lambda *a, **k: False):
        monkeypatch.setattr(User, "mailing", mailing)
        notify_audit_assignees(audit)
        assert sent_at() is None

    monkeypatch.setattr(User, "mailing", lambda *a, **k: None)
    notify_audit_assignees(audit)
    first = sent_at()
    assert first
    notify_audit_assignees(audit)
    assert sent_at() > first


@pytest.mark.django_db
def test_evidence_and_tasks_linked_only_to_unreadable_objects_are_hidden(setup):
    client, audit, ra1, *_ = setup
    vendor = client.handler._force_user
    folder = audit.folder
    control = AppliedControl.objects.create(name="Control", folder=folder)

    def evidence(name, uploaded_by=None):
        ev = Evidence.objects.create(name=name, folder=folder)
        control.evidences.add(ev)
        EvidenceRevision.objects.create(
            evidence=ev,
            folder=folder,
            uploaded_by=uploaded_by,
            attachment=ContentFile(b"SECRET", name="s.txt"),
        )
        return ev

    def task(name):
        tt = TaskTemplate.objects.create(name=name, folder=folder)
        tt.applied_controls.add(control)
        return tt

    internal = User.objects.get(email=INTERNAL_EMAIL)
    hidden_evidence = evidence("EV_HIDDEN", internal)
    hidden_task = task("TT_HIDDEN")
    evidence("EV_ON_HIDDEN_TASK", internal).task_templates.add(hidden_task)
    note = Comment.objects.create(body="n", task_template=hidden_task, author=internal)

    evidence("EV_UPLOADED", vendor)
    evidence("EV_OWNED", internal).owner.add(vendor.actor)
    ra1.evidences.add(evidence("EV_ON_RA1", internal))
    audit.evidences.add(evidence("EV_ON_AUDIT", internal))
    Evidence.objects.create(name="EV_UNLINKED", folder=folder)
    assigned_task = task("TT_ASSIGNED")
    assigned_task.assigned_to.add(vendor.actor)
    evidence("EV_ON_TASK", internal).task_templates.add(assigned_task)
    TaskNode.objects.create(task_template=assigned_task, folder=folder).evidences.add(
        evidence("EV_ON_NODE", internal)
    )
    TaskTemplate.objects.create(name="TT_UNLINKED", folder=folder)

    def names(path):
        return {row["name"] for row in client.get(path).json()["results"]}

    assert names("/api/evidences/") == {
        "EV_UPLOADED",
        "EV_OWNED",
        "EV_ON_RA1",
        "EV_ON_AUDIT",
        "EV_UNLINKED",
        "EV_ON_TASK",
        "EV_ON_NODE",
    }
    assert names("/api/task-templates/") == {"TT_ASSIGNED", "TT_UNLINKED"}

    revision = hidden_evidence.revisions.get()
    for url in (
        f"/api/evidences/{hidden_evidence.id}/",
        f"/api/evidence-revisions/{revision.id}/",
        f"/api/task-templates/{hidden_task.id}/",
        f"/api/comments/{note.id}/",
    ):
        assert client.get(url).status_code == 404, url
        assert client.patch(url, {"name": "x"}, format="json").status_code == 404, url
        assert client.delete(url).status_code == 404, url
    for url in (
        f"/api/evidences/{hidden_evidence.id}/attachment/",
        f"/api/evidence-revisions/{revision.id}/attachment/",
    ):
        assert client.get(url).status_code in (403, 404), url

    # Uploading to a hidden evidence, or attaching it, would make it theirs.
    response = client.post(
        "/api/evidence-revisions/",
        {"evidence": str(hidden_evidence.id), "link": "https://example.test"},
        format="json",
    )
    assert response.status_code in (400, 403, 404)
    client.patch(
        f"/api/requirement-assessments/{ra1.id}/",
        {"evidences": [str(hidden_evidence.id)]},
        format="json",
    )
    assert hidden_evidence.revisions.count() == 1
    assert not hidden_evidence.requirement_assessments.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("strategy", ["skip", "add_revision", "replace", "rename"])
def test_batch_upload_does_not_reach_hidden_evidence(setup, strategy):
    client, audit, _, ra2, *_ = setup
    hidden = Evidence.objects.create(name="EV_HIDDEN", folder=audit.folder)
    ra2.evidences.add(hidden)
    EvidenceRevision.objects.create(
        evidence=hidden,
        folder=audit.folder,
        attachment=ContentFile(b"SECRET", name="s.txt"),
    )

    def upload(name, content):
        response = client.post(
            "/api/evidences/batch-upload/",
            {
                "folder": str(audit.folder_id),
                "conflict_strategy": strategy,
                "manifest": json.dumps([{"field": "file_0", "name": name}]),
                "file_0": ContentFile(content, name="n.txt"),
            },
            format="multipart",
        )
        assert str(hidden.id) not in response.content.decode()
        return response.json()["results"][0]["outcome"]

    same_name = upload("EV_HIDDEN", b"NEW")
    assert same_name == ("renamed" if strategy == "rename" else "error")
    assert upload("OTHER", b"SECRET") == "created"
    assert hidden.revisions.get().attachment.read() == b"SECRET"


@pytest.mark.django_db
def test_linked_internal_objects_are_not_named(setup):
    client, audit, ra1, _, _, a1 = setup
    internal = User.objects.get(email=INTERNAL_EMAIL)
    flow = ValidationFlow.objects.create(
        folder=audit.folder, approver=internal, request_notes="FLOW_NOTES"
    )
    flow.set_items("compliance_assessments", [audit])
    control = AppliedControl.objects.create(name="CONTROL_NAME", folder=audit.folder)
    evidence = Evidence.objects.create(name="EV", folder=audit.folder)
    ra1.evidences.add(evidence)
    control.evidences.add(evidence)
    task = TaskTemplate.objects.create(name="TT", folder=audit.folder)
    task.assigned_to.add(a1.actor, internal.actor)
    task.applied_controls.add(control)
    Comment.objects.create(body="c", requirement_assessment=ra1, author=internal)

    for url in (
        f"/api/compliance-assessments/{audit.id}/",
        f"/api/evidences/{evidence.id}/cascade-info/",
        f"/api/task-templates/{task.id}/cascade-info/",
        "/api/task-templates/export_csv/",
        "/api/comments/autocomplete/",
    ):
        response = client.get(url)
        assert response.status_code == 200, url
        body = response.content.decode()
        for secret in ("FLOW_NOTES", "CONTROL_NAME", INTERNAL_EMAIL):
            assert secret not in body, (url, secret)
    export = client.get("/api/task-templates/export_csv/").content.decode()
    assert a1.email in export


@pytest.mark.django_db
def test_auditee_sees_no_unassigned_audit_or_scenario_through_controls(setup):
    _, audit, *_ = setup
    domain = Folder.objects.create(
        name="Internal",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(domain)
    user = User.objects.create_user("auditee@internal.test")
    user.user_groups.add(
        UserGroup.objects.get(
            folder=domain, name=UserGroupCodename.AUDITEE.value, builtin=True
        )
    )
    on_control, on_scenario = _control_and_scenario_comments(domain)
    control = on_control.applied_control
    on_scenario.risk_scenario.applied_controls.add(control)

    def add_audit(name):
        ca = ComplianceAssessment.objects.create(
            name=name, framework=audit.framework, folder=domain
        )
        ca.create_requirement_assessments()
        ra = ca.get_requirement_assessments(include_non_assessable=False)[0]
        ra.applied_controls.add(control)
        return ca, ra

    add_audit("AUDIT_UNASSIGNED")
    assigned, ra = add_audit("AUDIT_ASSIGNED")
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=assigned, folder=domain
    )
    assignment.actor.set([user.actor])
    assignment.requirement_assessments.set([ra])

    client = APIClient()
    client.force_authenticate(user=user)
    for url in (
        "/api/applied-controls/impact_graph/",
        "/api/applied-controls/get_controls_info/",
        f"/api/frameworks/{audit.framework_id}/report/",
    ):
        body = client.get(url).content.decode()
        assert "AUDIT_ASSIGNED" in body, url
        assert "AUDIT_UNASSIGNED" not in body, url
        assert "Scenario" not in body, url


@pytest.mark.django_db
@pytest.mark.parametrize("model", [Evidence, TaskTemplate])
def test_file_import_does_not_update_hidden_rows(setup, model):
    client, audit, _, ra2, *_ = setup
    hidden = model.objects.create(
        name="HIDDEN", description="before", folder=audit.folder
    )
    hidden.requirement_assessments.add(ra2)
    workbook = Workbook()
    for row in (
        ["name", "description"],
        ["HIDDEN", "after"],
        ["OWN", "first"],
        ["OWN", "second"],
    ):
        workbook.active.append(row)
    content = io.BytesIO()
    workbook.save(content)
    response = client.post(
        "/api/data-wizard/load-file/",
        content.getvalue(),
        content_type="application/octet-stream",
        HTTP_CONTENT_DISPOSITION="attachment; filename=import.xlsx",
        HTTP_X_MODEL_TYPE=model.__name__,
        HTTP_X_FOLDER_ID=str(audit.folder_id),
        HTTP_X_ON_CONFLICT="update",
    )
    hidden.refresh_from_db()
    assert hidden.description == "before"
    # A row this very file created is still updated by a later one.
    own = model.objects.get(name="OWN", folder=audit.folder)
    assert own.description == "second", response.content


def _import_tasks(client, audit, sheets):
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    content = io.BytesIO()
    workbook.save(content)
    return client.post(
        "/api/data-wizard/load-file/",
        content.getvalue(),
        content_type="application/octet-stream",
        HTTP_CONTENT_DISPOSITION="attachment; filename=import.xlsx",
        HTTP_X_MODEL_TYPE="TaskTemplate",
        HTTP_X_FOLDER_ID=str(audit.folder_id),
        HTTP_X_ON_CONFLICT="update",
    )


@pytest.mark.django_db
@pytest.mark.parametrize("summary_name", ["HIDDEN", "OTHER"])
def test_task_import_does_not_write_hidden_occurrences(setup, summary_name):
    client, audit, _, ra2, *_ = setup
    hidden = TaskTemplate.objects.create(name="HIDDEN", folder=audit.folder)
    hidden.requirement_assessments.add(ra2)
    own = TaskTemplate.objects.create(name="OWN", folder=audit.folder)
    for task in (hidden, own):
        TaskNode.objects.create(
            task_template=task,
            folder=audit.folder,
            due_date="2026-01-05",
            observation="before",
        )
    rows = [
        ["due_date", "status", "observation"],
        ["2026-01-05", "completed", "after"],
        ["2026-01-06", "completed", "after"],
    ]
    _import_tasks(
        client,
        audit,
        {
            "Summary": [["name", "description"], [summary_name, "x"], ["OWN", "x"]],
            # Resolved by row number, or by the sheet name alone.
            "1-HIDDEN" if summary_name == "HIDDEN" else "9-HIDDEN": rows,
            "2-OWN": rows,
        },
    )

    def observations(task):
        nodes = TaskNode.objects.filter(task_template=task)
        return list(nodes.values_list("observation", flat=True))

    assert observations(hidden) == ["before"]
    assert observations(own).count("after") == 2


@pytest.mark.django_db
@pytest.mark.parametrize("by_id", [False, True])
def test_task_import_stops_once_the_assignment_is_cleared(setup, by_id):
    client, audit, *_, user = setup
    control = AppliedControl.objects.create(name="C", folder=audit.folder)
    task = TaskTemplate.objects.create(name="MINE", folder=audit.folder)
    task.applied_controls.add(control)
    task.assigned_to.add(user.actor)
    key = str(task.id) if by_id else ""
    _import_tasks(
        client,
        audit,
        {
            "Summary": [
                ["internal_id", "name", "description", "assigned_to"],
                [key, "MINE", "first", ""],
                [key, "MINE", "second", ""],
            ]
        },
    )
    task.refresh_from_db()
    assert task.description == "first"


@pytest.mark.django_db
def test_evidence_filed_for_a_hidden_occurrence_is_hidden(setup):
    client, audit, *_, user = setup
    control = AppliedControl.objects.create(name="C", folder=audit.folder)
    task = TaskTemplate.objects.create(name="T", folder=audit.folder)
    task.applied_controls.add(control)
    node = TaskNode.objects.create(
        task_template=task, folder=audit.folder, due_date="2026-01-05"
    )
    evidence = Evidence.objects.create(name="E", folder=audit.folder)
    EvidenceRevision.objects.create(evidence=evidence, task_node=node)
    url = f"/api/evidences/{evidence.id}/"
    assert client.get(url).status_code == 404
    task.assigned_to.add(user.actor)
    assert client.get(url).status_code == 200


def test_evidence_query_stays_flat_for_a_vendor(setup):
    # Each nested visibility query used to be inlined: older SQLite overflows parsing it.
    client, audit, *_ = setup
    task = TaskTemplate.objects.create(name="T", folder=audit.folder)
    node = TaskNode.objects.create(
        task_template=task, folder=audit.folder, due_date="2026-01-05"
    )
    evidence = Evidence.objects.create(name="E", folder=audit.folder)
    evidence.task_templates.add(task)
    EvidenceRevision.objects.create(evidence=evidence, task_node=node)
    with CaptureQueriesContext(connection) as ctx:
        client.get(f"/api/evidences/{evidence.id}/")
    assert max(q["sql"].count("SELECT") for q in ctx.captured_queries) < 60


@pytest.mark.django_db
def test_task_import_does_not_redirect_a_hidden_task_sheet(setup):
    client, audit, _, ra2, *_ = setup
    hidden = TaskTemplate.objects.create(name="SHARED HIDDEN", folder=audit.folder)
    hidden.requirement_assessments.add(ra2)
    own = TaskTemplate.objects.create(name="SHARED OWN", folder=audit.folder)
    for task in (hidden, own):
        TaskNode.objects.create(
            task_template=task,
            folder=audit.folder,
            due_date="2026-01-05",
            observation="before",
        )
    _import_tasks(
        client,
        audit,
        {
            "Summary": [
                ["name", "description"],
                ["SHARED HIDDEN", "x"],
                ["SHARED OWN", "x"],
            ],
            "1-SHARED": [
                ["due_date", "status", "observation"],
                ["2026-01-05", "completed", "after"],
            ],
        },
    )
    for task in (hidden, own):
        assert "after" not in TaskNode.objects.filter(task_template=task).values_list(
            "observation", flat=True
        )


@pytest.mark.django_db
@pytest.mark.parametrize("sheet, imported", [("2-SECRET", False), ("1-OWN", True)])
def test_task_import_legacy_sheet_name_ignores_access(setup, sheet, imported):
    # Legacy numbering: the sheet name wins over the row number, whoever can read it.
    client, audit, _, ra2, *_ = setup
    hidden = TaskTemplate.objects.create(
        name="SECRET", ref_id="H1", folder=audit.folder
    )
    hidden.requirement_assessments.add(ra2)
    own = TaskTemplate.objects.create(name="OWN", folder=audit.folder)
    for task in (hidden, own):
        TaskNode.objects.create(
            task_template=task,
            folder=audit.folder,
            due_date="2026-01-05",
            observation="before",
        )
    rows = [["ref_id", "name", "description"], ["H1", "ROW", "x"], ["", "OWN", "x"]]
    response = _import_tasks(
        client,
        audit,
        {
            "Summary": rows,
            sheet: [
                ["due_date", "status", "observation"],
                ["2026-01-05", "completed", "after"],
            ],
        },
    )

    def observations(task):
        return list(
            TaskNode.objects.filter(task_template=task).values_list(
                "observation", flat=True
            )
        )

    assert "after" not in observations(hidden)
    assert ("after" in observations(own)) == imported
    assert "('SECRET')" not in response.content.decode()


def _client_with(folder, codenames):
    role = Role.objects.create(name="Importer", folder=folder)
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    user = User.objects.create_user("importer@internal.test")
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder()
    )
    assignment.perimeter_folders.add(folder)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
def test_asset_import_does_not_link_parents_to_a_locked_asset(setup):
    _, audit, *_ = setup
    client = _client_with(audit.folder, ["view_folder", "view_asset", "add_asset"])
    asset = Asset.objects.create(name="LOCKED", ref_id="A1", folder=audit.folder)
    Asset.objects.create(name="PARENT", ref_id="P1", folder=audit.folder)
    workbook = Workbook()
    for row in (
        ["ref_id", "name", "parent_assets"],
        ["A1", "LOCKED", "P1"],
        ["N1", "NEW", "P1"],
    ):
        workbook.active.append(row)
    content = io.BytesIO()
    workbook.save(content)
    client.post(
        "/api/data-wizard/load-file/",
        content.getvalue(),
        content_type="application/octet-stream",
        HTTP_CONTENT_DISPOSITION="attachment; filename=import.xlsx",
        HTTP_X_MODEL_TYPE="Asset",
        HTTP_X_FOLDER_ID=str(audit.folder_id),
        HTTP_X_ON_CONFLICT="skip",
    )
    assert not asset.parent_assets.exists()
    # An asset this file created takes its parent with add rights alone.
    new = Asset.objects.get(ref_id="N1", folder=audit.folder)
    assert list(new.parent_assets.values_list("ref_id", flat=True)) == ["P1"]


@pytest.mark.django_db
def test_task_import_does_not_write_occurrences_of_a_read_only_task(setup):
    _, audit, *_ = setup
    client = _client_with(
        audit.folder,
        [
            "view_folder",
            "view_tasktemplate",
            "add_tasktemplate",
            "view_tasknode",
            "add_tasknode",
            "change_tasknode",
        ],
    )
    task = TaskTemplate.objects.create(name="READONLY", folder=audit.folder)
    TaskNode.objects.create(
        task_template=task,
        folder=audit.folder,
        due_date="2026-01-05",
        observation="before",
    )
    _import_tasks(
        client,
        audit,
        {
            "Summary": [["name", "description"], ["READONLY", "x"]],
            "1-READONLY": [
                ["due_date", "status", "observation"],
                ["2026-01-05", "completed", "after"],
                ["2026-01-06", "completed", "after"],
            ],
        },
    )
    assert list(
        TaskNode.objects.filter(task_template=task).values_list(
            "observation", flat=True
        )
    ) == ["before"]


@pytest.mark.django_db
def test_root_respondent_does_not_see_unassigned_audit_names(setup):
    _, audit, *_ = setup
    root = Folder.get_root_folder()
    role = Role.objects.create(name="Root respondent", folder=root)
    role.permissions.set(
        Permission.objects.filter(
            codename__in=[
                "view_folder",
                "view_complianceassessment",
                "view_findingsassessment",
            ]
        )
    )
    user = User.objects.create_user("root.respondent@internal.test")
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=root, is_recursive=True
    )
    assignment.perimeter_folders.add(root)
    findings = FindingsAssessment.objects.create(
        name="F", folder=audit.folder, compliance_assessment=audit
    )
    client = APIClient()
    client.force_authenticate(user=user)
    response = client.get(f"/api/findings-assessments/{findings.id}/")
    assert response.status_code == 200
    assert str(audit.id) not in response.content.decode()
