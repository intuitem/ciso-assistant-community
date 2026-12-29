"""Creating the suggested controls of an audit, or of one of its requirements,
and what a respondent can reach of an audit through its side endpoints."""

import pytest
from django.contrib.auth.models import Permission
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import (
    Actor,
    Answer,
    AppliedControl,
    ComplianceAssessment,
    Evidence,
    Framework,
    Perimeter,
    Question,
    ReferenceControl,
    RequirementAssessment,
    RequirementAssignment,
    RequirementNode,
)
from iam.models import Folder, Role, RoleAssignment, User, UserGroup


@pytest.fixture
def requirement_assessment(app_config):
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="fw", folder=root)
    requirement = RequirementNode.objects.create(
        name="req", framework=framework, folder=root, assessable=True
    )
    requirement.reference_controls.add(
        ReferenceControl.objects.create(name="ref", folder=root)
    )
    domain = Folder.objects.create(name="d", parent_folder=root)
    audit = ComplianceAssessment.objects.create(
        name="audit",
        framework=framework,
        folder=domain,
        perimeter=Perimeter.objects.create(name="p", folder=domain),
    )
    return RequirementAssessment.objects.create(
        compliance_assessment=audit, requirement=requirement, folder=domain
    )


@pytest.mark.django_db
@pytest.mark.parametrize("scope", ["compliance-assessments", "requirement-assessments"])
def test_suggested_controls_are_created_and_returned(
    scope, requirement_assessment, authenticated_client
):
    pk = (
        requirement_assessment.id
        if scope == "requirement-assessments"
        else requirement_assessment.compliance_assessment_id
    )
    response = authenticated_client.post(
        f"/api/{scope}/{pk}/suggestions/applied-controls/"
    )
    assert response.status_code == 200, response.content
    (control,) = AppliedControl.objects.all()
    assert [c["id"] for c in response.json()] == [str(control.id)]
    assert list(requirement_assessment.applied_controls.all()) == [control]


@pytest.mark.django_db
@pytest.mark.parametrize("scope", ["compliance-assessments", "requirement-assessments"])
def test_objects_the_requester_cannot_view_are_masked(scope, requirement_assessment):
    domain = requirement_assessment.folder
    reference = ReferenceControl.objects.get(name="ref")
    control = AppliedControl.objects.create(
        name="c",
        folder=domain,
        reference_control=reference,
        category=reference.category,
    )
    other = Folder.objects.create(name="other", parent_folder=domain.parent_folder)
    control.evidences.set(
        [
            Evidence.objects.create(name="Visible", folder=domain),
            Evidence.objects.create(name="Secret", folder=other),
        ]
    )
    analyst = User.objects.create_user("analyst@tests.com")
    assignment = RoleAssignment.objects.create(
        user=analyst,
        role=Role.objects.get(name="BI-RL-ANA"),
        folder=domain.parent_folder,
        is_recursive=True,
    )
    assignment.perimeter_folders.add(domain)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=analyst)[1]}"
    )

    pk = (
        requirement_assessment.id
        if scope == "requirement-assessments"
        else requirement_assessment.compliance_assessment_id
    )
    response = client.post(f"/api/{scope}/{pk}/suggestions/applied-controls/")
    assert response.status_code == 200, response.content
    (returned,) = response.json()
    assert len(returned["evidences"]) == 2
    assert "Visible" in str(returned)
    assert "Secret" not in str(returned)


@pytest.fixture
def respondent_audit(app_config):
    """An audit with requirements A (assigned to a respondent, who is an analyst
    in another domain) and B (not assigned)."""
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="fw", folder=root, urn="urn:t:fw")
    domains = []
    for name in ("source", "target"):
        domain = Folder.objects.create(
            name=name, content_type="DO", parent_folder=root, create_iam_groups=True
        )
        Folder.create_default_ug_and_ra(domain)
        domains.append(domain)
    for ref in "AB":
        requirement = RequirementNode.objects.create(
            name=ref,
            ref_id=ref,
            urn=f"urn:t:fw:{ref}",
            framework=framework,
            folder=root,
            assessable=True,
        )
        requirement.reference_controls.add(
            ReferenceControl.objects.create(name=f"control-{ref}", folder=root)
        )
    source, target = (
        ComplianceAssessment.objects.create(
            name=domain.name, framework=framework, folder=domain
        )
        for domain in domains
    )
    for audit in (source, target):
        audit.create_requirement_assessments()
    source.requirement_assessments.update(observation="SECRET")

    user = User.objects.create_user("respondent@tests.com")
    actor, _ = Actor.objects.get_or_create(user=user)
    UserGroup.objects.get(name="BI-UG-ADE", folder=domains[0]).user_set.add(user)
    UserGroup.objects.get(name="BI-UG-ANA", folder=domains[1]).user_set.add(user)
    reader = Role.objects.create(name="framework reader", folder=root)
    reader.permissions.set(Permission.objects.filter(codename="view_framework"))
    RoleAssignment.objects.create(
        user=user, role=reader, folder=root
    ).perimeter_folders.add(root)
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=source, folder=domains[0], status="in_progress"
    )
    assignment.actor.add(actor)
    assignment.requirement_assessments.set(
        source.requirement_assessments.filter(requirement__ref_id="A")
    )
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client, source, target


@pytest.mark.django_db
def test_respondent_suggestions_stop_at_their_assignment(respondent_audit):
    client, source, _ = respondent_audit
    own, other = source.requirement_assessments.order_by("requirement__ref_id")
    url = "/api/{}/{}/suggestions/applied-controls/"

    assert client.get(url.format("requirement-assessments", own.id)).status_code == 200
    other_url = url.format("requirement-assessments", other.id)
    assert client.get(other_url).status_code == 404
    assert client.post(other_url).status_code == 404
    audit_url = url.format("compliance-assessments", source.id)
    assert client.get(audit_url).status_code == 403
    assert client.post(audit_url).status_code == 403
    assert not AppliedControl.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status, expected, links",
    [("in_progress", 200, 1), ("submitted", 403, 0), ("closed", 403, 0)],
)
def test_respondent_suggestions_stop_once_submitted(
    respondent_audit, status, expected, links
):
    client, source, _ = respondent_audit
    RequirementAssignment.objects.update(status=status)
    own = source.requirement_assessments.get(requirement__ref_id="A")
    url = f"/api/requirement-assessments/{own.id}/suggestions/applied-controls/"

    assert client.get(url).status_code == 200
    assert client.post(url).status_code == expected
    assert own.applied_controls.count() == links


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["in_progress", "submitted", "closed"])
@pytest.mark.parametrize(
    "url, relation",
    [("applied-controls", "applied_controls"), ("evidences", "evidences")],
)
def test_respondent_cannot_change_links_once_submitted(
    respondent_audit, status, url, relation
):
    client, source, _ = respondent_audit
    own = source.requirement_assessments.get(requirement__ref_id="A")
    links = getattr(own, relation)
    linked = links.create(name="linked", folder=source.folder)
    RequirementAssignment.objects.update(status=status)
    is_open = status == "in_progress"

    def patch(**data):
        return client.patch(f"/api/{url}/{linked.id}/", data, format="json").status_code

    # An edit that keeps the link stays possible.
    assert patch(name="renamed", requirement_assessments=[str(own.id)]) == 200
    assert patch(requirement_assessments=[]) == (200 if is_open else 400)
    assert links.filter(id=linked.id).exists() is not is_open
    created = client.post(
        f"/api/{url}/",
        {
            "name": "new",
            "folder": str(source.folder_id),
            "requirement_assessments": [str(own.id)],
        },
        format="json",
    )
    assert created.status_code == (201 if is_open else 400), created.content
    assert links.filter(name="new").exists() is is_open
    listed = client.get(
        f"/api/compliance-assessments/{source.id}/requirements_list/"
    ).json()
    assert listed["submitted_ids"] == ([] if is_open else [str(own.id)])


@pytest.mark.django_db
def test_auditor_can_change_links_once_submitted(respondent_audit):
    _, source, _ = respondent_audit
    own = source.requirement_assessments.get(requirement__ref_id="A")
    RequirementAssignment.objects.update(status="submitted")
    auditor = User.objects.create_user("auditor@tests.com")
    UserGroup.objects.get(name="BI-UG-ANA", folder=source.folder).user_set.add(auditor)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=auditor)[1]}"
    )
    created = client.post(
        "/api/applied-controls/",
        {
            "name": "new",
            "folder": str(source.folder_id),
            "requirement_assessments": [str(own.id)],
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    listed = client.get(
        f"/api/compliance-assessments/{source.id}/requirements_list/"
    ).json()
    assert listed["submitted_ids"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("status, expected", [("in_progress", 201), ("submitted", 400)])
def test_third_party_cannot_link_a_task_once_submitted(
    respondent_audit, status, expected
):
    client, source, _ = respondent_audit
    own = source.requirement_assessments.get(requirement__ref_id="A")
    Role.objects.get(name="BI-RL-ADE").permissions.add(
        *Permission.objects.filter(
            codename__in=["add_tasktemplate", "view_tasktemplate"]
        )
    )
    RequirementAssignment.objects.update(status=status)
    created = client.post(
        "/api/task-templates/",
        {
            "name": "new",
            "folder": str(source.folder_id),
            "requirement_assessments": [str(own.id)],
        },
        format="json",
    )
    assert created.status_code == expected, created.content
    assert own.task_templates.count() == (1 if expected == 201 else 0)


@pytest.mark.django_db
def test_reading_suggestions_writes_nothing(
    requirement_assessment, authenticated_client
):
    response = authenticated_client.get(
        f"/api/requirement-assessments/{requirement_assessment.id}"
        "/suggestions/applied-controls/"
    )
    assert response.status_code == 200
    assert not AppliedControl.objects.exists()


@pytest.mark.django_db
def test_respondent_cannot_copy_the_audit(respondent_audit):
    client, source, target = respondent_audit
    url = f"/api/compliance-assessments/{target.id}"
    source_id = str(source.id)

    preview = client.get(f"{url}/map_from_preview/", {"source_audit_id": source_id})
    assert preview.status_code == 403
    apply = client.post(
        f"{url}/map_from/", {"source_audit_id": source_id}, format="json"
    )
    assert apply.status_code == 403
    payload = {
        "name": "copy",
        "folder": str(target.folder_id),
        "framework": str(source.framework_id),
    }
    copy = client.post(
        "/api/compliance-assessments/",
        {**payload, "baseline": source_id},
        format="json",
    )
    assert copy.status_code == 403
    assert not RequirementAssessment.objects.filter(
        folder=target.folder, observation="SECRET"
    ).exists()
    plain = client.post("/api/compliance-assessments/", payload, format="json")
    assert plain.status_code == 201, plain.content


@pytest.mark.django_db
def test_respondent_cannot_read_audit_metrics(respondent_audit):
    client, source, target = respondent_audit
    url = "/api/metrology/builtin-metric-samples"
    for audit, refreshed, listed in ((source, 404, 404), (target, 200, 200)):
        params = {"object_id": str(audit.id), "model": "complianceassessment"}
        assert (
            client.post(f"{url}/refresh/", params, format="json").status_code
            == refreshed
        )
        assert client.get(f"{url}/for_object/", params).status_code == listed


@pytest.mark.django_db
def test_respondent_cannot_move_a_requirement_or_answer(respondent_audit):
    client, source, target = respondent_audit
    own = source.requirement_assessments.get(requirement__ref_id="A")
    question = Question.objects.create(
        requirement_node=own.requirement,
        urn="urn:t:q",
        type="text",
        folder=own.requirement.folder,
    )
    answer = Answer.objects.create(
        requirement_assessment=own, question=question, value="x", folder=own.folder
    )
    twin = target.requirement_assessments.get(requirement__ref_id="A")

    for url, field, new, same in (
        ("requirement-assessments", "compliance_assessment", target, source),
        ("answers", "requirement_assessment", twin, own),
    ):
        pk = own.id if url == "requirement-assessments" else answer.id
        for value, expected in ((new, 403), (same, 200)):
            response = client.patch(
                f"/api/{url}/{pk}/", {field: str(value.id)}, format="json"
            )
            assert response.status_code == expected, response.content
    own.refresh_from_db()
    answer.refresh_from_db()
    assert own.compliance_assessment == source
    assert answer.requirement_assessment == own


@pytest.mark.django_db
def test_respondent_cannot_change_or_sort_by_the_mapping_inference(respondent_audit):
    client, source, _ = respondent_audit
    rows = list(source.requirement_assessments.order_by("requirement__ref_id"))
    source.requirement_assignments.get().requirement_assessments.set(rows)
    for row, result in zip(rows, ("compliant", "non_compliant")):
        row.mapping_inference = {"result": result}
        row.save()

    client.patch(
        f"/api/requirement-assessments/{rows[0].id}/",
        {"mapping_inference": {"result": "forged"}},
        format="json",
    )
    rows[0].refresh_from_db()
    assert rows[0].mapping_inference == {"result": "compliant"}
    orders = [
        [
            row["id"]
            for row in client.get(
                "/api/requirement-assessments/",
                {"ordering": ordering, "compliance_assessment": str(source.id)},
            ).json()["results"]
        ]
        for ordering in ("mapping_inference", "-mapping_inference")
    ]
    assert orders[0] == orders[1]
