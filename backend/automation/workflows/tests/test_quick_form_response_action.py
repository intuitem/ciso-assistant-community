"""A workflow opens a quick form for someone, with the form's subject filled
in and locked, and respondents who can fill it without domain rights."""

import uuid
from datetime import date

import pytest
from django.contrib.auth.models import Permission
from knox.models import AuthToken
from rest_framework.test import APIClient

import core.tasks as core_tasks
from automation.workflows import authz
from automation.workflows.actions import required_permissions, validate_create_config
from automation.workflows.engine import run_identity, start_instance
from automation.workflows.graph import save_graph
from automation.workflows.models import Workflow, WorkflowInstance, WorkflowVersion
from automation.workflows.tests.helpers import publisher_user
from core.models import (
    Actor,
    Answer,
    Question,
    QuickForm,
    QuickFormPage,
    QuickFormResponse,
)
from iam.models import Folder, Role, RoleAssignment, User
from tprm.models import Entity, Solution


def node(type_, **kwargs):
    return {
        "id": str(uuid.uuid4()),
        "type": type_,
        "position": {"x": 0, "y": 0},
        **kwargs,
    }


def edge(source, target):
    return {"id": str(uuid.uuid4()), "source": source["id"], "target": target["id"]}


def make_domain(name):
    return Folder.objects.create(
        name=name,
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )


def make_form(folder, *, with_subject=True, enabled=True, model="entity"):
    urn = f"urn:test:quick_form:{uuid.uuid4()}"
    subject_urn = f"urn:test:quick_form:{uuid.uuid4()}:subject"
    note_urn = f"urn:test:quick_form:{uuid.uuid4()}:note"
    form = QuickForm.objects.create(
        name="Vendor review",
        urn=urn,
        ref_id="vendor-review",
        folder=folder,
        enabled=enabled,
        subject_question_urn=subject_urn if with_subject else "",
    )
    page = QuickFormPage.objects.create(
        name="Vendor",
        urn=f"urn:test:quick_form:{uuid.uuid4()}:page",
        quick_form=form,
        folder=folder,
    )
    if with_subject:
        Question.objects.create(
            page=page,
            urn=subject_urn,
            type=Question.Type.OBJECT_REFERENCE,
            config={"model": model},
            folder=folder,
            required=True,
        )
    Question.objects.create(
        page=page,
        urn=note_urn,
        type=Question.Type.TEXT,
        folder=folder,
        required=True,
    )
    return form, subject_urn, note_urn


def action_flow(folder, config, run_as=None):
    workflow = Workflow.objects.create(name=f"Flow {uuid.uuid4()}", folder=folder)
    version = WorkflowVersion.objects.create(
        workflow=workflow, run_as=run_as or publisher_user()
    )
    start = node("trigger", trigger_config={"type": "manual"})
    act = node("action", label="Open it", action_config=config)
    end = node("end")
    save_graph(
        version,
        {"nodes": [start, act, end], "edges": [edge(start, act), edge(act, end)]},
    )
    return version


def grant(user, folder, codenames):
    role = Role.objects.create(name=f"role-{uuid.uuid4()}")
    role.permissions.set(
        Permission.objects.filter(codename__in=[*codenames, "view_folder"])
    )
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=folder, is_recursive=True
    )
    assignment.perimeter_folders.add(folder)
    return assignment


def make_respondent(email="respondent@test.local"):
    user = User.objects.create_user(email=email, is_published=True)
    return user, Actor.objects.get(user=user)


def create_config(form, **fields):
    return {
        "type": "create_object",
        "model": "quick_form_response",
        "fields": {
            "quick_form": str(form.id),
            **fields,
        },
    }


def client_for(user):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


@pytest.mark.django_db
class TestQuickFormResponseCreation:
    def test_minimal_creation_names_it_after_the_form(self):
        domain = make_domain("Quick form minimal")
        form, _subject_urn, _note_urn = make_form(domain)
        instance = start_instance(action_flow(domain, create_config(form)))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.name == form.name
        assert response.folder == domain
        assert response.quick_form == form
        assert response.started_at is None
        assert response.respondents.count() == 0
        assert response.answers.count() == 2

    def test_explicit_fields_and_name(self):
        domain = make_domain("Quick form fields")
        form, _subject_urn, _note_urn = make_form(domain)
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    name="Annual vendor review",
                    description="Please answer before year end",
                    due_date="2026-12-31",
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.name == "Annual vendor review"
        assert response.description == "Please answer before year end"
        assert response.due_date == date(2026, 12, 31)

    @pytest.mark.parametrize("by_urn", [True, False])
    def test_form_reference_by_urn_or_uuid(self, by_urn):
        domain = make_domain(f"Quick form ref {by_urn}")
        form, _subject_urn, _note_urn = make_form(domain)
        config = create_config(form)
        config["fields"]["quick_form"] = str(form.urn if by_urn else form.id)
        instance = start_instance(action_flow(domain, config))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.quick_form == form

    def test_subject_is_prefilled_and_locked(self):
        domain = make_domain("Quick form subject")
        form, subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, subject=str(entity.id)),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.subject == entity
        assert response.subject_locked is True
        answer = Answer.objects.get(response=response, question__urn=subject_urn)
        assert answer.value == [str(entity.id)]

    def test_respondents_are_started_and_notified_after_commit(
        self, monkeypatch, django_capture_on_commit_callbacks
    ):
        domain = make_domain("Quick form respondents")
        form, _subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        _respondent_user, respondent = make_respondent()
        _reviewer_user, reviewer = make_respondent("reviewer@test.local")
        sent = []
        monkeypatch.setattr(
            core_tasks,
            "send_quick_form_started_notification",
            lambda pk: sent.append(pk),
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(
                action_flow(
                    domain,
                    create_config(
                        form,
                        subject=str(entity.id),
                        respondents=str(respondent.id),
                        reviewers=str(reviewer.id),
                    ),
                )
            )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.started_at is not None
        assert list(response.respondents.all()) == [respondent]
        assert list(response.reviewers.all()) == [reviewer]
        assert sent == [response.pk]

    def test_respondent_finds_and_submits_without_domain_rights(self):
        domain = make_domain("Quick form portal")
        form, subject_urn, note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        respondent_user, respondent = make_respondent()
        assert not RoleAssignment.objects.filter(user=respondent_user).exists()
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    subject=str(entity.id),
                    respondents=str(respondent.id),
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        client = client_for(respondent_user)
        listed = client.get("/api/my-requests/")
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()["results"]] == [str(response.id)]
        updated = client.patch(
            f"/api/my-requests/{response.id}/answers/",
            {"answers": {note_urn: "Looks good"}},
            format="json",
        )
        assert updated.status_code == 200
        submitted = client.post(f"/api/my-requests/{response.id}/submit/")
        assert submitted.status_code == 200
        response.refresh_from_db()
        assert response.status == QuickFormResponse.Status.SUBMITTED
        subject_answer = Answer.objects.get(
            response=response, question__urn=subject_urn
        )
        assert subject_answer.value == [str(entity.id)]

    def test_out_of_scope_subject_is_refused_and_nothing_is_left(self):
        domain = make_domain("Quick form scope")
        elsewhere = make_domain("Quick form elsewhere")
        form, _subject_urn, _note_urn = make_form(domain)
        hidden = Entity.objects.create(name="Hidden", folder=elsewhere)
        runner = User.objects.create_user(email="runner@test.local")
        grant(runner, domain, ["add_quickformresponse", "view_quickform"])
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, subject=str(hidden.id)),
                run_as=runner,
            )
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_neighbour_domain_subject_visible_to_identity_is_refused(self):
        domain = make_domain("Quick form neighbour")
        neighbour = make_domain("Quick form neighbour domain")
        form, _subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Neighbour", folder=neighbour)
        instance = start_instance(
            action_flow(domain, create_config(form, subject=str(entity.id)))
        )
        identity = run_identity(instance)
        assert authz.viewable_ids(identity, Entity).filter(id=entity.id).exists()
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_neighbour_domain_solution_subject_visible_to_identity_is_refused(self):
        domain = make_domain("Quick form neighbour solution")
        neighbour = make_domain("Quick form neighbour solution domain")
        form, _subject_urn, _note_urn = make_form(domain, model="solution")
        provider = Entity.objects.create(name="Provider", folder=neighbour)
        solution = Solution.objects.create(name="Tool", provider_entity=provider)
        instance = start_instance(
            action_flow(domain, create_config(form, subject=str(solution.id)))
        )
        identity = run_identity(instance)
        assert authz.viewable_ids(identity, Solution).filter(id=solution.id).exists()
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_subject_in_ancestor_folder_is_accepted(self):
        parent = make_domain("Quick form parent")
        domain = Folder.objects.create(
            name="Quick form child",
            parent_folder=parent,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Parent entity", folder=parent)
        instance = start_instance(
            action_flow(domain, create_config(form, subject=str(entity.id)))
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.subject == entity
        assert response.folder == domain

    def test_subject_in_subfolder_is_accepted(self):
        domain = make_domain("Quick form subtree root")
        subfolder = Folder.objects.create(
            name="Quick form subfolder",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Subfolder entity", folder=subfolder)
        instance = start_instance(
            action_flow(domain, create_config(form, subject=str(entity.id)))
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.subject == entity
        assert response.folder == subfolder

    def test_configured_folder_wins_over_the_subject_domain(self):
        domain = make_domain("Quick form configured folder")
        subfolder = Folder.objects.create(
            name="Quick form configured subfolder",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Subfolder entity", folder=subfolder)
        config = {
            **create_config(form, subject=str(entity.id)),
            "folder": str(domain.id),
        }
        instance = start_instance(action_flow(domain, config))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        assert QuickFormResponse.objects.get().folder == domain

    def test_add_right_is_checked_in_the_subject_domain(self):
        domain = make_domain("Quick form subject rights")
        subfolder = Folder.objects.create(
            name="Quick form subject rights child",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Subfolder entity", folder=subfolder)
        runner = User.objects.create_user(email="runner@test.local")
        grant(runner, domain, ["view_quickform", "view_entity"])
        assignment = grant(runner, domain, ["add_quickformresponse"])
        assignment.is_recursive = False
        assignment.save()
        instance = start_instance(
            action_flow(
                domain, create_config(form, subject=str(entity.id)), run_as=runner
            )
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    @pytest.mark.parametrize("role", ["respondents", "reviewers"])
    def test_third_party_actor_is_refused(self, role):
        domain = make_domain(f"Quick form third party {role}")
        form, _subject_urn, _note_urn = make_form(domain)
        Entity.objects.create(name="Acme", folder=domain)
        instance = start_instance(
            action_flow(domain, create_config(form, **{role: "Acme"}))
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        errors = instance.logs.filter(event_type="error")
        assert any("not third parties" in log.message for log in errors)
        assert not QuickFormResponse.objects.exists()

    def test_reviewers_default_to_the_run_identity(self):
        domain = make_domain("Quick form default reviewer")
        form, _subject_urn, _note_urn = make_form(domain)
        instance = start_instance(action_flow(domain, create_config(form)))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        reviewer = QuickFormResponse.objects.get().reviewers.get()
        assert reviewer.user == run_identity(instance)

    def test_projection_is_hidden_from_a_respondent_without_rights(self):
        domain = make_domain("Quick form projection")
        form, _subject_urn, _note_urn = make_form(domain)
        form.on_accept = [{"target": "entity.tier", "config": {}}]
        form.save(update_fields=["on_accept"])
        user, respondent = make_respondent()
        start_instance(
            action_flow(domain, create_config(form, respondents=str(respondent.id)))
        )
        url = f"/api/my-requests/{QuickFormResponse.objects.get().id}/content/"
        assert client_for(user).get(url).json()["projection"] == []
        grant(user, domain, ["view_quickformresponse"])
        assert client_for(user).get(url).json()["projection"] != []

    def test_malformed_subject_id_is_refused(self):
        domain = make_domain("Quick form malformed subject")
        form, _subject_urn, _note_urn = make_form(domain)
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, subject="not-a-uuid"),
            )
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_disabled_form_is_refused(self):
        domain = make_domain("Quick form disabled")
        form, _subject_urn, _note_urn = make_form(domain, enabled=False)
        instance = start_instance(action_flow(domain, create_config(form)))
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_form_without_subject_question_is_refused(self):
        domain = make_domain("Quick form no subject")
        form, _subject_urn, _note_urn = make_form(domain, with_subject=False)
        entity = Entity.objects.create(name="Acme", folder=domain)
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, subject=str(entity.id)),
            )
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_removed_subject_question_is_refused(self):
        domain = make_domain("Quick form removed subject")
        form, subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        Question.objects.filter(urn=subject_urn).update(is_removed=True)
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, subject=str(entity.id)),
            )
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_missing_permission_is_refused(self):
        domain = make_domain("Quick form permission")
        form, _subject_urn, _note_urn = make_form(domain)
        runner = User.objects.create_user(email="weak@test.local")
        grant(runner, domain, ["view_quickform"])
        instance = start_instance(
            action_flow(domain, create_config(form), run_as=runner)
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_required_permission_is_the_response_creation_right(self):
        config = {
            "type": "create_object",
            "model": "quick_form_response",
            "fields": {"quick_form": "urn:test"},
        }
        assert required_permissions(config) == ["add_quickformresponse"]

    def test_upsert_is_refused_at_publish_and_run(self):
        domain = make_domain("Quick form upsert")
        form, _subject_urn, _note_urn = make_form(domain)
        config = {**create_config(form), "upsert": True}
        version = action_flow(domain, config)
        action_node = version.nodes.get(type="action")
        errors = validate_create_config(action_node)
        assert [code for code, _message in errors] == [
            "action_create_upsert_unsupported"
        ]
        instance = start_instance(version)
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()


WorkflowInstanceStatus = WorkflowInstance.Status
