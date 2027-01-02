"""A workflow opens a quick form for someone, with the form's subject filled
in and locked, and respondents who can fill it without domain rights."""

import uuid
from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from knox.models import AuthToken
from rest_framework.test import APIClient
from structlog.testing import capture_logs

import core.tasks as core_tasks
from automation.workflows import authz
from automation.workflows.actions import (
    FatalActionError,
    _render_quick_form_answer,
    _validate_quick_form_answers,
    required_permissions,
    validate_create_config,
)
from automation.workflows.engine import run_identity, start_instance
from automation.workflows.graph import save_graph
from automation.workflows.models import Workflow, WorkflowInstance, WorkflowVersion
from automation.workflows.tests.helpers import publisher_user
from core.models import (
    Actor,
    Answer,
    Question,
    QuestionChoice,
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


def add_question(
    form,
    *,
    type_="text",
    config=None,
    choices=0,
    urn=None,
    is_removed=False,
    required=False,
):
    urn = urn or f"urn:test:quick_form:{uuid.uuid4()}:q"
    question = Question.objects.create(
        page=form.pages.first(),
        urn=urn,
        type=type_,
        config=config or {},
        folder=form.folder,
        is_removed=is_removed,
        required=required,
    )
    choice_urns = []
    for index in range(choices):
        choice_urn = f"{urn}:choice:{index}"
        QuestionChoice.objects.create(
            question=question,
            urn=choice_urn,
            value=f"Choice {index}",
            add_score=index,
            folder=form.folder,
        )
        choice_urns.append(choice_urn)
    return question, choice_urns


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


class TestQuickFormAnswerPrefill:
    def test_without_answers_the_response_is_unchanged(self):
        domain = make_domain("Quick form no answers")
        form, _subject_urn, note_urn = make_form(domain)
        instance = start_instance(action_flow(domain, create_config(form)))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.name == form.name
        assert (
            Answer.objects.get(response=response, question__urn=note_urn).value is None
        )

    def test_answers_use_the_value_types_the_api_expects(self):
        domain = make_domain("Quick form answer types")
        form, _subject_urn, note_urn = make_form(domain)
        unique, unique_choices = add_question(form, type_="unique_choice", choices=3)
        multiple, multiple_choices = add_question(
            form, type_="multiple_choice", choices=4
        )
        number, _ = add_question(form, type_="number")
        boolean, _ = add_question(form, type_="boolean")
        date_q, _ = add_question(form, type_="date")
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    answers={
                        unique.urn: unique_choices[1],
                        multiple.urn: [multiple_choices[0], multiple_choices[2]],
                        note_urn: "Looks good",
                        number.urn: 3.5,
                        boolean.urn: True,
                        date_q.urn: "2026-05-01",
                    },
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        unique_answer = Answer.objects.get(response=response, question=unique)
        multiple_answer = Answer.objects.get(response=response, question=multiple)
        assert list(unique_answer.selected_choices.values_list("urn", flat=True)) == [
            unique_choices[1]
        ]
        assert set(multiple_answer.selected_choices.values_list("urn", flat=True)) == {
            multiple_choices[0],
            multiple_choices[2],
        }
        assert Answer.objects.get(response=response, question__urn=note_urn).value == (
            "Looks good"
        )
        assert Answer.objects.get(response=response, question=number).value == 3.5
        assert Answer.objects.get(response=response, question=boolean).value is True
        assert Answer.objects.get(response=response, question=date_q).value == (
            "2026-05-01"
        )

    def test_templates_keep_the_type_they_resolve_to(self):
        domain = make_domain("Quick form template answer types")
        form, _subject_urn, _note_urn = make_form(domain)
        number, _ = add_question(form, type_="number")
        boolean, _ = add_question(form, type_="boolean")
        multiple, choices = add_question(form, type_="multiple_choice", choices=3)
        date_q, _ = add_question(form, type_="date")
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    answers={
                        number.urn: "{{payload.n}}",
                        boolean.urn: "{{payload.flag}}",
                        multiple.urn: "{{payload.selected}}",
                        date_q.urn: "{{payload.when}}",
                    },
                ),
            ),
            payload={
                "n": 120,
                "flag": True,
                "selected": [choices[0], choices[2]],
                "when": "2026-05-01",
            },
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert Answer.objects.get(response=response, question=number).value == 120
        assert Answer.objects.get(response=response, question=boolean).value is True
        multiple_answer = Answer.objects.get(response=response, question=multiple)
        assert set(multiple_answer.selected_choices.values_list("urn", flat=True)) == {
            choices[0],
            choices[2],
        }
        assert Answer.objects.get(response=response, question=date_q).value == (
            "2026-05-01"
        )

    def test_large_number_prefill_keeps_its_value(self):
        domain = make_domain("Quick form large number prefill")
        form, _subject_urn, _note_urn = make_form(domain)
        number, _ = add_question(form, type_="number")
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, answers={number.urn: "{{payload.n}}"}),
            ),
            payload={"n": 1e30},
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        # PostgreSQL stores JSON numbers exactly and gives back the integer 10**30.
        value = Answer.objects.get(response=response, question=number).value
        assert float(value) == 1e30

    def test_wrong_answer_types_fail_without_draft(self):
        domain = make_domain("Quick form wrong answer types")
        form, _subject_urn, _note_urn = make_form(domain)
        number, _ = add_question(form, type_="number")
        boolean, _ = add_question(form, type_="boolean")
        text, _ = add_question(form, type_="text")
        date_q, _ = add_question(form, type_="date")
        unique, _ = add_question(form, type_="unique_choice", choices=1)
        multiple, _ = add_question(form, type_="multiple_choice", choices=1)
        for answers in (
            {number.urn: "120"},
            {boolean.urn: "true"},
            {text.urn: 7},
            {date_q.urn: "1 May 2026"},
            {unique.urn: [unique.urn]},
            {multiple.urn: "not a list"},
        ):
            instance = start_instance(
                action_flow(domain, create_config(form, answers=answers))
            )
            assert instance.status == WorkflowInstanceStatus.FAILED
            assert not QuickFormResponse.objects.exists()

    def test_unknown_question_or_choice_fails_without_draft_or_notice(
        self, monkeypatch, django_capture_on_commit_callbacks
    ):
        domain = make_domain("Quick form unknown answer")
        form, _subject_urn, _note_urn = make_form(domain)
        unique, _choices = add_question(form, type_="unique_choice", choices=2)
        _user, respondent = make_respondent()
        sent = []
        monkeypatch.setattr(
            core_tasks,
            "send_quick_form_started_notification",
            lambda pk: sent.append(pk),
        )
        for answers, expected in (
            (
                {"urn:test:unknown": "value"},
                "an answer names a question the form does not hold",
            ),
            (
                {unique.urn: "urn:test:unknown-choice"},
                "an answer names a choice the question does not offer",
            ),
        ):
            with django_capture_on_commit_callbacks(execute=True):
                instance = start_instance(
                    action_flow(
                        domain,
                        create_config(
                            form,
                            answers=answers,
                            respondents=str(respondent.id),
                        ),
                    )
                )
            assert instance.status == WorkflowInstanceStatus.FAILED
            assert not QuickFormResponse.objects.exists()
            assert sent == []
            messages = list(
                instance.logs.filter(event_type="error").values_list(
                    "message", flat=True
                )
            )
            assert any(expected in message for message in messages)

    def test_empty_template_rendering_leaves_questions_unanswered(self):
        domain = make_domain("Quick form empty answers")
        form, _subject_urn, note_urn = make_form(domain)
        second, _ = add_question(form, type_="text")
        unique, _choices = add_question(form, type_="unique_choice", choices=2)
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    answers={
                        note_urn: "{{missing_value}}",
                        second.urn: None,
                        unique.urn: "{{missing_value}}",
                    },
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert (
            Answer.objects.get(response=response, question__urn=note_urn).value is None
        )
        assert Answer.objects.get(response=response, question=second).value is None
        unique_answer = Answer.objects.get(response=response, question=unique)
        assert not unique_answer.selected_choices.exists()

    def test_subject_file_and_removed_questions_are_refused(self):
        domain = make_domain("Quick form refused questions")
        form, subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        file_question, _ = add_question(form, type_="file")
        removed, _ = add_question(form, type_="text", is_removed=True)
        for answers in (
            {subject_urn: [str(entity.id)]},
            {file_question.urn: "attachment"},
            {removed.urn: "old"},
        ):
            instance = start_instance(
                action_flow(domain, create_config(form, answers=answers))
            )
            assert instance.status == WorkflowInstanceStatus.FAILED
            assert not QuickFormResponse.objects.exists()

    def test_object_reference_answers_follow_subject_reach_and_question_filter(self):
        domain = make_domain("Quick form answer reference")
        neighbour = make_domain("Quick form answer neighbour")
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        entity = Entity.objects.create(name="Local", folder=domain)
        hidden = Entity.objects.create(name="Hidden Vendor", folder=neighbour)
        instance = start_instance(
            action_flow(
                domain,
                create_config(form, answers={reference.urn: str(entity.id)}),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        answer = Answer.objects.get(response=response, question=reference)
        assert answer.value == [str(entity.id)]

        failed = start_instance(
            action_flow(
                domain,
                create_config(form, answers={reference.urn: [str(hidden.id)]}),
            )
        )
        assert failed.status == WorkflowInstanceStatus.FAILED
        assert QuickFormResponse.objects.count() == 1

        filtered, _ = add_question(
            form,
            type_="object_reference",
            config={"model": "entity", "filters": {"folder": str(neighbour.id)}},
        )
        refused = start_instance(
            action_flow(
                domain,
                create_config(form, answers={filtered.urn: [str(entity.id)]}),
            )
        )
        assert refused.status == WorkflowInstanceStatus.FAILED
        assert QuickFormResponse.objects.count() == 1

    def test_prefilled_answers_drive_score_outcome_refs_and_title(self):
        domain = make_domain("Quick form answers results")
        form, _subject_urn, note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        choice, choice_urns = add_question(form, type_="unique_choice", choices=4)
        form.title_question_urn = note_urn
        form.scores_definition = {"aggregation": "sum", "min": 0, "max": 3}
        form.outcomes_definition = [
            {"ref_id": "high", "expression": "response.score >= 3"}
        ]
        form.save(
            update_fields=[
                "title_question_urn",
                "scores_definition",
                "outcomes_definition",
            ]
        )
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    subject=str(entity.id),
                    answers={note_urn: "Prefilled title", choice.urn: choice_urns[3]},
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.name == "Prefilled title"
        assert response.score == 3.0
        assert response.outcome_refs == "high"

    def test_explicit_name_wins_over_a_prefilled_title(self):
        domain = make_domain("Quick form answers explicit name")
        form, _subject_urn, note_urn = make_form(domain)
        form.title_question_urn = note_urn
        form.save(update_fields=["title_question_urn"])
        config = create_config(form, answers={note_urn: "Prefilled title"})
        config["fields"]["name"] = "Explicit name"
        instance = start_instance(action_flow(domain, config))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        assert QuickFormResponse.objects.get().name == "Explicit name"

    def test_draft_stays_draft_and_a_respondent_can_edit_then_submit(self):
        domain = make_domain("Quick form answer draft")
        form, _subject_urn, note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        respondent_user, respondent = make_respondent()
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    subject=str(entity.id),
                    respondents=str(respondent.id),
                    answers={note_urn: "Prefilled"},
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.status == QuickFormResponse.Status.DRAFT
        assert response.started_at is not None
        client = client_for(respondent_user)
        updated = client.patch(
            f"/api/my-requests/{response.id}/answers/",
            {"answers": {note_urn: "Edited"}},
            format="json",
        )
        assert updated.status_code == 200
        submitted = client.post(f"/api/my-requests/{response.id}/submit/")
        assert submitted.status_code == 200
        response.refresh_from_db()
        assert response.status == QuickFormResponse.Status.SUBMITTED
        assert Answer.objects.get(response=response, question__urn=note_urn).value == (
            "Edited"
        )

    def test_error_messages_reveal_no_object_name_or_answer_content(self):
        domain = make_domain("Quick form answer messages")
        neighbour = make_domain("Quick form answer messages neighbour")
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        unique, _choices = add_question(form, type_="unique_choice", choices=1)
        hidden = Entity.objects.create(name="Hidden Vendor", folder=neighbour)
        for answers in (
            {reference.urn: [str(hidden.id)]},
            {unique.urn: "ConfidentialChoice"},
        ):
            instance = start_instance(
                action_flow(domain, create_config(form, answers=answers))
            )
            assert instance.status == WorkflowInstanceStatus.FAILED
            messages = " ".join(
                instance.logs.filter(event_type="error").values_list(
                    "message", flat=True
                )
            )
            assert "Hidden Vendor" not in messages
            assert str(hidden.id) not in messages
            assert "ConfidentialChoice" not in messages

    def test_publish_checks_answers_table_and_known_question_urns(self):
        domain = make_domain("Quick form answer publish")
        form, _subject_urn, note_urn = make_form(domain)
        bad_table = action_flow(
            domain, create_config(form, answers="not a table")
        ).nodes.get(type="action")
        assert [code for code, _ in validate_create_config(bad_table)] == [
            "action_create_bad_answers"
        ]
        unknown = action_flow(
            domain,
            create_config(form, answers={"urn:test:unknown-question": "value"}),
        ).nodes.get(type="action")
        unknown_errors = validate_create_config(unknown)
        assert [code for code, _ in unknown_errors] == [
            "action_create_unknown_answer_question"
        ]
        assert "urn:test:unknown-question" in unknown_errors[0][1]
        known = action_flow(
            domain, create_config(form, answers={note_urn: "value"})
        ).nodes.get(type="action")
        assert validate_create_config(known) == []
        # Values are only resolved at run time: publishing accepts a nested
        # value or a template the run will check against the question type.
        typed = action_flow(
            domain, create_config(form, answers={note_urn: [["{{payload.value}}"]]})
        ).nodes.get(type="action")
        assert validate_create_config(typed) == []

    def test_queries_do_not_grow_with_the_number_of_choices(self):
        def queries_for(choice_count):
            domain = make_domain(f"Quick form queries {choice_count}")
            form, _subject_urn, _note_urn = make_form(domain)
            question, choices = add_question(
                form, type_="multiple_choice", choices=choice_count
            )
            config = create_config(form, answers={question.urn: choices})
            with CaptureQueriesContext(connection) as captured:
                instance = start_instance(action_flow(domain, config))
            assert instance.status == WorkflowInstanceStatus.COMPLETED
            return len(captured)

        queries_for(3)  # warm the model and permission caches
        assert queries_for(2) == queries_for(20)

    def test_validation_queries_do_not_grow_with_the_number_of_choice_answers(self):
        domain = make_domain("Quick form validation queries")
        form, _subject_urn, _note_urn = make_form(domain)
        questions = []
        for _ in range(10):
            question, choices = add_question(form, type_="unique_choice", choices=2)
            questions.append((question, choices[0]))
        instance = start_instance(action_flow(domain, create_config(form)))

        def queries_for(count):
            answers = {question.urn: choice for question, choice in questions[:count]}
            with CaptureQueriesContext(connection) as captured:
                _validate_quick_form_answers(
                    form, answers, instance, None, instance.folder
                )
            return len(captured)

        queries_for(1)  # warm the model and permission caches
        assert queries_for(1) == queries_for(10)

    def test_empty_list_elements_are_removed(self):
        domain = make_domain("Quick form empty list elements")
        form, _subject_urn, _note_urn = make_form(domain)
        partial, partial_choices = add_question(
            form, type_="multiple_choice", choices=3
        )
        emptied, _ = add_question(form, type_="multiple_choice", choices=2)
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    answers={
                        partial.urn: [
                            partial_choices[0],
                            "{{missing_value}}",
                            None,
                        ],
                        emptied.urn: ["{{missing_value}}", None],
                    },
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        partial_answer = Answer.objects.get(response=response, question=partial)
        assert list(partial_answer.selected_choices.values_list("urn", flat=True)) == [
            partial_choices[0]
        ]
        emptied_answer = Answer.objects.get(response=response, question=emptied)
        assert not emptied_answer.selected_choices.exists()

    def test_object_reference_answer_obeys_response_domain_and_automation_scope(
        self, monkeypatch, django_capture_on_commit_callbacks
    ):
        domain = make_domain("Quick form parent domain")
        subject_domain = Folder.objects.create(
            name="Quick form subject domain",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        sibling_domain = Folder.objects.create(
            name="Quick form sibling domain",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        subject = Entity.objects.create(name="Subject", folder=subject_domain)
        local = Entity.objects.create(name="Local", folder=subject_domain)
        sibling = Entity.objects.create(name="Sibling", folder=sibling_domain)

        same_domain = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    subject=str(subject.id),
                    answers={reference.urn: [str(local.id)]},
                ),
            )
        )
        assert same_domain.status == WorkflowInstanceStatus.COMPLETED, (
            same_domain.variables
        )
        response = QuickFormResponse.objects.get()
        assert Answer.objects.get(response=response, question=reference).value == [
            str(local.id)
        ]

        _user, respondent = make_respondent()
        sent = []
        monkeypatch.setattr(
            core_tasks,
            "send_quick_form_started_notification",
            lambda pk: sent.append(pk),
        )
        with django_capture_on_commit_callbacks(execute=True):
            failed = start_instance(
                action_flow(
                    domain,
                    create_config(
                        form,
                        subject=str(subject.id),
                        respondents=str(respondent.id),
                        answers={reference.urn: [str(sibling.id)]},
                    ),
                )
            )
        assert failed.status == WorkflowInstanceStatus.FAILED
        assert QuickFormResponse.objects.count() == 1
        assert sent == []
        messages = list(
            failed.logs.filter(event_type="error").values_list("message", flat=True)
        )
        assert any(
            "an answer is not an accepted object reference" in message
            for message in messages
        )

    def test_reference_outside_workflow_scope_is_refused_for_a_reaching_folder(self):
        parent = make_domain("Quick form ancestor parent")
        domain = Folder.objects.create(
            name="Quick form ancestor workflow domain",
            parent_folder=parent,
            content_type=Folder.ContentType.DOMAIN,
        )
        sibling = Folder.objects.create(
            name="Quick form ancestor sibling domain",
            parent_folder=parent,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        outside = Entity.objects.create(name="Sibling object", folder=sibling)
        instance = start_instance(action_flow(domain, create_config(form)))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        # A folder reach (parent) that contains the object still cannot widen
        # the workflow's own scope.
        with pytest.raises(FatalActionError):
            _validate_quick_form_answers(
                form,
                {reference.urn: [str(outside.id)]},
                instance,
                None,
                parent,
            )

    def test_subject_field_reference_in_response_child_domain_is_accepted(self):
        domain = make_domain("Quick form subject field parent")
        child = Folder.objects.create(
            name="Quick form subject field child",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form,
            type_="object_reference",
            config={
                "model": "entity",
                "multiple": True,
                "subject_field": "associated_controls",
            },
        )
        first = Entity.objects.create(name="First local", folder=child)
        second = Entity.objects.create(name="Second local", folder=child)
        config = create_config(
            form, answers={reference.urn: [str(first.id), str(second.id)]}
        )
        config["folder"] = str(child.id)
        instance = start_instance(action_flow(domain, config))
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        assert response.folder == child
        assert Answer.objects.get(response=response, question=reference).value == [
            str(first.id),
            str(second.id),
        ]

    def test_multiple_object_references_outside_reach_are_refused(self):
        domain = make_domain("Quick form multiple reach")
        neighbour = make_domain("Quick form multiple reach neighbour")
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form,
            type_="object_reference",
            config={"model": "entity", "multiple": True},
        )
        local = Entity.objects.create(name="Local", folder=domain)
        hidden = Entity.objects.create(name="Hidden", folder=neighbour)
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form, answers={reference.urn: [str(local.id), str(hidden.id)]}
                ),
            )
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_whole_template_lists_drop_empty_items_without_rerendering(self):
        question = SimpleNamespace(type=Question.Type.MULTIPLE_CHOICE)
        context = {
            "payload": {
                "selected": ["choice-a", "", None, "{{payload.other}}"],
                "other": "rendered",
            }
        }
        assert _render_quick_form_answer("{{payload.selected}}", question, context) == [
            "choice-a",
            "{{payload.other}}",
        ]

    def test_nested_values_drop_empty_items(self):
        question = SimpleNamespace(type=Question.Type.MULTIPLE_CHOICE)
        context = {"payload": {"keep": "choice-a"}}
        value = {
            "choices": [
                "{{payload.keep}}",
                "{{missing_value}}",
                None,
                {"nested": ["{{payload.keep}}", None]},
            ]
        }
        assert _render_quick_form_answer(value, question, context) == {
            "choices": [
                "choice-a",
                {"nested": ["choice-a"]},
            ]
        }

    def test_whole_template_list_answers_drop_empties_and_empty_lists_skip(self):
        domain = make_domain("Quick form whole template lists")
        form, _subject_urn, _note_urn = make_form(domain)
        partial, partial_choices = add_question(
            form, type_="multiple_choice", choices=2
        )
        emptied, _ = add_question(form, type_="multiple_choice", choices=2)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        instance = start_instance(
            action_flow(
                domain,
                create_config(
                    form,
                    answers={
                        partial.urn: "{{payload.partial}}",
                        emptied.urn: "{{payload.emptied}}",
                        reference.urn: "{{payload.emptied}}",
                    },
                ),
            ),
            payload={
                "partial": [partial_choices[0], "", None],
                "emptied": ["", None],
            },
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        response = QuickFormResponse.objects.get()
        partial_answer = Answer.objects.get(response=response, question=partial)
        assert list(partial_answer.selected_choices.values_list("urn", flat=True)) == [
            partial_choices[0]
        ]
        emptied_answer = Answer.objects.get(response=response, question=emptied)
        assert not emptied_answer.selected_choices.exists()
        reference_answer = Answer.objects.get(response=response, question=reference)
        assert reference_answer.value is None

    def test_boolean_is_refused_for_a_number_question(self):
        domain = make_domain("Quick form boolean number")
        form, _subject_urn, _note_urn = make_form(domain)
        number, _ = add_question(form, type_="number")
        instance = start_instance(
            action_flow(domain, create_config(form, answers={number.urn: True}))
        )
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()
        messages = " ".join(
            instance.logs.filter(event_type="error").values_list("message", flat=True)
        )
        assert number.urn in messages

    def test_answer_failures_name_the_question_urn(self):
        domain = make_domain("Quick form answer urn messages")
        form, subject_urn, _note_urn = make_form(domain)
        entity = Entity.objects.create(name="Acme", folder=domain)
        file_question, _ = add_question(form, type_="file")
        removed, _ = add_question(form, type_="text", is_removed=True)
        number, _ = add_question(form, type_="number")
        unique, _choices = add_question(form, type_="unique_choice", choices=1)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        cases = (
            ({subject_urn: [str(entity.id)]}, subject_urn),
            ({file_question.urn: "attachment"}, file_question.urn),
            ({removed.urn: "old"}, removed.urn),
            ({number.urn: True}, number.urn),
            ({unique.urn: "not-offered"}, unique.urn),
            ({reference.urn: ["not-a-uuid"]}, reference.urn),
            ({"urn:test:unknown": "value"}, "urn:test:unknown"),
        )
        for answers, expected_urn in cases:
            instance = start_instance(
                action_flow(domain, create_config(form, answers=answers))
            )
            assert instance.status == WorkflowInstanceStatus.FAILED
            messages = " ".join(
                instance.logs.filter(event_type="error").values_list(
                    "message", flat=True
                )
            )
            assert expected_urn in messages, answers

    def test_refused_reference_logs_warning_with_urn_and_code(self):
        domain = make_domain("Quick form reference warning")
        neighbour = make_domain("Quick form reference warning neighbour")
        form, _subject_urn, _note_urn = make_form(domain)
        reference, _ = add_question(
            form, type_="object_reference", config={"model": "entity"}
        )
        hidden = Entity.objects.create(name="Hidden Vendor", folder=neighbour)
        with capture_logs() as logs:
            instance = start_instance(
                action_flow(
                    domain,
                    create_config(form, answers={reference.urn: [str(hidden.id)]}),
                )
            )
        assert instance.status == WorkflowInstanceStatus.FAILED
        refused = [
            entry
            for entry in logs
            if entry.get("event") == "quick_form_answer_refused"
            and entry.get("urn") == reference.urn
        ]
        assert refused
        assert refused[-1]["code"] == "unreachableObjectReference"
        message = " ".join(
            instance.logs.filter(event_type="error").values_list("message", flat=True)
        )
        assert "outside this workflow" not in message
        assert "reach" not in message
        assert "Hidden Vendor" not in message
        assert str(hidden.id) not in message

    def test_unreadable_template_is_refused_at_publish_and_run(self):
        domain = make_domain("Quick form unreadable template")
        form, _subject_urn, note_urn = make_form(domain)
        version = action_flow(
            domain,
            create_config(
                form,
                answers={note_urn: "{{nodes.read.object.answers.request:question:q}}"},
            ),
        )
        errors = validate_create_config(version.nodes.get(type="action"))
        assert [code for code, _ in errors] == ["action_create_bad_answer_template"]
        instance = start_instance(version)
        assert instance.status == WorkflowInstanceStatus.FAILED
        assert not QuickFormResponse.objects.exists()

    def test_publish_refuses_questions_and_choices_the_run_would_refuse(self):
        domain = make_domain("Quick form static answer checks")
        form, subject_urn, _note_urn = make_form(domain)
        file_question, _ = add_question(form, type_="file")
        removed, _ = add_question(form, type_="text", is_removed=True)
        unique, choices = add_question(form, type_="unique_choice", choices=2)
        multiple, _ = add_question(form, type_="multiple_choice", choices=2)
        for answers in (
            {subject_urn: "x"},
            {file_question.urn: "attachment"},
            {removed.urn: "old"},
            {unique.urn: "urn:test:typo"},
            {multiple.urn: ["urn:test:typo"]},
        ):
            step = action_flow(domain, create_config(form, answers=answers)).nodes.get(
                type="action"
            )
            assert [code for code, _ in validate_create_config(step)] == [
                "action_create_bad_answer"
            ]
        accepted = action_flow(
            domain,
            create_config(
                form,
                answers={unique.urn: choices[0], multiple.urn: ["{{picked}}"]},
            ),
        ).nodes.get(type="action")
        assert validate_create_config(accepted) == []

    def test_compute_step_carries_an_answer_keyed_by_urn(self):
        domain = make_domain("Quick form compute carry")
        form, _subject_urn, note_urn = make_form(domain)
        workflow = Workflow.objects.create(name="Carry", folder=domain)
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        compute = node(
            "action",
            label="Pick",
            action_config={
                "type": "compute",
                "expressions": [
                    {
                        "key": "scope",
                        "expression": 'payload.answers["request:question:scope"]',
                    }
                ],
            },
        )
        act = node(
            "action",
            label="Open it",
            action_config=create_config(form, answers={note_urn: "{{scope}}"}),
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, compute, act, end],
                "edges": [edge(start, compute), edge(compute, act), edge(act, end)],
            },
        )
        instance = start_instance(
            version, payload={"answers": {"request:question:scope": "Plant A"}}
        )
        assert instance.status == WorkflowInstanceStatus.COMPLETED, instance.variables
        answer = Answer.objects.get(
            response=QuickFormResponse.objects.get(), question__urn=note_urn
        )
        assert answer.value == "Plant A"

    def test_publish_does_not_inspect_a_form_outside_the_workflow_reach(self):
        domain = make_domain("Quick form publish reach")
        other = make_domain("Quick form publish elsewhere")
        form, _subject_urn, _note_urn = make_form(other)
        step = action_flow(
            domain, create_config(form, answers={"urn:test:probe": "value"})
        ).nodes.get(type="action")
        assert validate_create_config(step) == []


WorkflowInstanceStatus = WorkflowInstance.Status
