"""A third-party respondent reads only their assigned requirements, without the
fields the audit hides from them, through every read and export endpoint."""

import io
import json
import zipfile

import openpyxl
import pytest
from pypdf import PdfReader
from rest_framework.test import APIClient

from django.core.files.base import ContentFile

from core.models import (
    Answer,
    Comment,
    ComplianceAssessment,
    CustomWordTemplate,
    Evidence,
    EvidenceRevision,
    Question,
    Framework,
    RequirementAssignment,
    StoredLibrary,
    TaskTemplate,
)
from core.startup import startup
from core.tasks import notify_audit_assignees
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
        assert "Reviewer note" not in response.content.decode()
        assert "Reviewer note" in auditor.get(url).content.decode()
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
