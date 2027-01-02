"""Quick forms: library import and update, builder bridge, response
lifecycle, CEL outcomes and page visibility, XOR parent constraints."""

import json
import uuid
from pathlib import Path

import pytest
import yaml
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from knox.models import AuthToken
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

import core.tasks as core_tasks
from core.apps import startup
from core.models import (
    Actor,
    Answer,
    LibraryDraft,
    LoadedLibrary,
    Question,
    QuickForm,
    QuickFormPage,
    QuickFormPublication,
    QuickFormResponse,
    RequirementNode,
    StoredLibrary,
)
from core.quick_form_apply import form_guide
from global_settings.models import GlobalSettings
from global_settings.serializers import GeneralSettingsSerializer
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from tprm.models import Entity

FORM_URN = "urn:test:risk:quick_form:dpia-screening"
PAGE1 = f"urn:test:risk:qf_page:dpia-screening:profile"
PAGE2 = f"urn:test:risk:qf_page:dpia-screening:details"
Q_SENSITIVE = f"{PAGE1}:question:sensitive_data"
Q_HEADCOUNT = f"{PAGE1}:question:headcount"
Q_COMMENT = f"{PAGE1}:question:comment"
Q_SCALE = f"{PAGE2}:question:scale"
C_SMALL = f"{Q_SCALE}:choice:1"
C_LARGE = f"{Q_SCALE}:choice:2"

LIBRARY_V1 = f"""
urn: urn:test:risk:library:dpia-screening
locale: en
ref_id: dpia-screening
name: DPIA screening
description: Quick form test library
copyright: Test
version: 1
publication_date: 2026-09-07
provider: test-provider
packager: test
objects:
  quick_forms:
    - urn: {FORM_URN}
      ref_id: dpia-screening
      name: DPIA screening
      description: Is a DPIA required?
      scores_definition:
        min: 0
        max: 100
        aggregation: sum
      outcomes_definition:
        - ref_id: dpia_required
          label: DPIA required
          expression: 'answers["profile:question:sensitive_data"].value == true'
        - ref_id: large_scale
          label: Large scale processing
          expression: '"details:question:scale:choice:2" in answers["details:question:scale"].selected_choices'
      pages:
        - urn: {PAGE1}
          ref_id: profile
          name: Processing profile
          description: |
            # Intro
            Describe the processing.
          questions:
            {Q_SENSITIVE}:
              type: boolean
              text: Does the processing involve sensitive data?
            {Q_HEADCOUNT}:
              type: number
              text: How many data subjects?
            {Q_COMMENT}:
              type: text
              text: Anything else?
              required: false
        - urn: {PAGE2}
          ref_id: details
          name: Details
          visibility_expression: 'answers["profile:question:sensitive_data"].value == true'
          questions:
            {Q_SCALE}:
              type: unique_choice
              text: Scale of the processing
              choices:
                - urn: {C_SMALL}
                  value: Small
                  add_score: 10
                - urn: {C_LARGE}
                  value: Large
                  add_score: 80
""".lstrip()

# v2: a new question on page 1, the "Large" choice dropped.
LIBRARY_V2 = (
    LIBRARY_V1.replace("version: 1", "version: 2")
    .replace(
        f"""                - urn: {C_LARGE}
                  value: Large
                  add_score: 80
""",
        "",
    )
    .replace(
        f"""            {Q_COMMENT}:
              type: text
              text: Anything else?
              required: false
""",
        f"""            {Q_COMMENT}:
              type: text
              text: Anything else?
              required: false
            {PAGE1}:question:dpo:
              type: text
              text: Who is the DPO?
""",
    )
)


@pytest.fixture
def app_config() -> None:
    startup(sender=None, **{})


def _admin_client(email="qf-admin@test.local"):
    user = User.objects.create_user(email=email, is_published=True)
    admin_group = UserGroup.objects.get(name="BI-UG-ADM")
    user.folder = admin_group.folder
    user.save()
    admin_group.user_set.add(user)
    client = APIClient()
    _auth_token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {_auth_token[1]}")
    return user, client


def _load(yaml_text):
    stored, error = StoredLibrary.store_library_content(yaml_text.encode("utf-8"))
    assert error is None, error
    if LoadedLibrary.objects.filter(urn=stored.urn).exists():
        assert LoadedLibrary.objects.get(urn=stored.urn).update() is None
    else:
        assert stored.load() is None
    return QuickForm.objects.get(urn=FORM_URN)


@pytest.mark.django_db
class TestQuickFormImport:
    def test_import_creates_form_pages_and_questions(self, app_config):
        form = _load(LIBRARY_V1)
        assert form.library is not None
        assert form.urn_namespace == "test"
        assert form.score_bounds == (0, 100)
        pages = list(form.pages.order_by("order"))
        assert [p.ref_id for p in pages] == ["profile", "details"]
        assert pages[1].visibility_expression.startswith("answers[")
        questions = Question.objects.filter(page__quick_form=form)
        assert questions.count() == 4
        comment = Question.objects.get(urn=Q_COMMENT)
        assert comment.required is False
        assert comment.requirement_node is None
        assert Question.objects.get(urn=Q_SENSITIVE).required is True
        assert form.is_deletable()

    def test_update_reconciles_responses(self, app_config):
        form = _load(LIBRARY_V1)
        response = QuickFormResponse.objects.create(
            name="Vendor X", quick_form=form, folder=Folder.get_root_folder()
        )
        response.seed_answers()
        large = Question.objects.get(urn=Q_SCALE).choices.get(urn=C_LARGE)
        answer = response.answers.get(question__urn=Q_SCALE)
        answer.selected_choices.set([large])
        assert response.answers.count() == 4

        _load(LIBRARY_V2)
        response.refresh_from_db()
        # New question seeded; the dropped choice a draft picked is kept, picked.
        assert response.answers.count() == 5
        assert response.answers.filter(question__urn=f"{PAGE1}:question:dpo").exists()
        assert list(
            response.answers.get(question__urn=Q_SCALE).selected_choices.all()
        ) == [large]
        assert Question.objects.get(urn=Q_SCALE).choices.filter(urn=C_LARGE).exists()

    def test_admin_can_delete_submitted_response(self, app_config):
        form = _load(LIBRARY_V1)
        response = QuickFormResponse.objects.create(
            name="Test answer",
            quick_form=form,
            folder=Folder.get_root_folder(),
            status=QuickFormResponse.Status.SUBMITTED,
        )
        other = User.objects.create_user(email="qf-other@test.local", is_published=True)
        assert not response.is_deletable(other)
        assert not response.is_deletable()
        _, client = _admin_client()
        res = client.delete(f"/api/quick-form-responses/{response.id}/")
        assert res.status_code == 204
        assert not QuickFormResponse.objects.filter(id=response.id).exists()

    def test_update_drops_choices_nobody_picked(self, app_config):
        form = _load(LIBRARY_V1)
        response = QuickFormResponse.objects.create(
            name="Vendor Y", quick_form=form, folder=Folder.get_root_folder()
        )
        response.seed_answers()
        _load(LIBRARY_V2)
        assert (
            not Question.objects.get(urn=Q_SCALE).choices.filter(urn=C_LARGE).exists()
        )

    def test_update_keeps_what_drafts_wrote(self, app_config):
        form = _load(LIBRARY_V1)
        response = QuickFormResponse.objects.create(
            name="DPIA", quick_form=form, folder=Folder.get_root_folder()
        )
        response.seed_answers()
        written = response.answers.get(question__urn=Q_COMMENT)
        written.value = "Weeks of writing"
        written.save()

        # v2 without the comment (answered) nor the headcount (left blank).
        dropped = (
            LIBRARY_V1.replace("version: 1", "version: 2")
            .replace(
                f"""            {Q_HEADCOUNT}:
              type: number
              text: How many data subjects?
""",
                "",
            )
            .replace(
                f"""            {Q_COMMENT}:
              type: text
              text: Anything else?
              required: false
""",
                "",
            )
        )
        _load(dropped)
        assert response.answers.get(question__urn=Q_COMMENT).value == "Weeks of writing"
        assert not Question.objects.filter(urn=Q_HEADCOUNT).exists()

    def test_always_review_comes_from_the_first_load_only(self, app_config):
        reviewed = LIBRARY_V1.replace(
            "      description: Is a DPIA required?\n",
            "      description: Is a DPIA required?\n      always_review: true\n",
        )
        form = _load(reviewed)
        assert form.always_review is True

        _user, client = _admin_client()
        url = f"/api/quick-forms/{form.id}/always-review/"
        assert (
            client.post(url, {"always_review": "no"}, format="json").status_code == 400
        )
        assert client.post(url, {"always_review": False}, format="json").json() == {
            "always_review": False
        }
        # The library still says true: an update keeps the instance's choice.
        _load(reviewed.replace("version: 1", "version: 2"))
        form.refresh_from_db()
        assert form.always_review is False

    def test_always_review_needs_only_the_change_right(self, app_config):
        form = _load(LIBRARY_V1)
        user = User.objects.create_user(email="qf-editor@test.local", is_published=True)
        role = Role.objects.create(name="QuickFormEditor", folder=form.folder)
        role.permissions.set(
            Permission.objects.filter(
                codename__in=["view_quickform", "change_quickform"]
            )
        )
        group = UserGroup.objects.create(name="QuickFormEditors", folder=form.folder)
        group.user_set.add(user)
        assignment = RoleAssignment.objects.create(
            user_group=group, role=role, folder=form.folder, is_recursive=True
        )
        assignment.perimeter_folders.add(form.folder)
        client = APIClient()
        client.force_authenticate(user=user)
        url = f"/api/quick-forms/{form.id}/always-review/"
        assert (
            client.post(url, {"always_review": True}, format="json").status_code == 200
        )
        form.refresh_from_db()
        assert form.always_review is True

    def test_enabled_is_instance_owned_and_switched_by_action(self, app_config):
        form = _load(LIBRARY_V1)
        assert form.enabled is True

        _user, client = _admin_client()
        url = f"/api/quick-forms/{form.id}/enabled/"
        assert client.post(url, {"enabled": "no"}, format="json").status_code == 400
        assert client.post(url, {"enabled": False}, format="json").json() == {
            "enabled": False
        }
        form.refresh_from_db()
        assert form.enabled is False

        # Updating the library keeps the instance's choice.
        _load(LIBRARY_V1.replace("version: 1", "version: 2"))
        form.refresh_from_db()
        assert form.enabled is False

    def test_answering_mode_is_instance_owned_and_reaches_the_fill_view(
        self, app_config
    ):
        form = _load(LIBRARY_V1)
        assert form.answering_mode == ""

        _user, client = _admin_client()
        url = f"/api/quick-forms/{form.id}/answering-mode/"
        for refused in ("other", None, ["modern"]):
            res = client.post(url, {"answering_mode": refused}, format="json")
            assert res.status_code == 400
        res = client.post(url, {"answering_mode": "modern"}, format="json")
        assert res.json() == {"answering_mode": "modern"}

        _load(LIBRARY_V1.replace("version: 1", "version: 2"))
        form.refresh_from_db()
        assert form.answering_mode == "modern"

        response = QuickFormResponse.objects.create(
            name="r", quick_form=form, folder=Folder.get_root_folder()
        )
        content = client.get(f"/api/quick-form-responses/{response.id}/content/")
        assert content.json()["quick_form"]["answering_mode"] == "modern"
        preview = client.post(
            f"/api/quick-forms/{form.id}/preview/", {"answers": {}}, format="json"
        )
        assert preview.json()["answering_mode"] == "modern"

    def test_answering_mode_follows_the_instance_default(self, app_config):
        form = _load(LIBRARY_V1)
        settings, _ = GlobalSettings.objects.get_or_create(name="general")
        settings.value = {}
        settings.save()
        assert form.effective_answering_mode == "classic"

        with pytest.raises(ValidationError):
            GeneralSettingsSerializer().update(
                settings, {"value": {"quick_form_answering_mode": "other"}}
            )
        GeneralSettingsSerializer().update(
            settings, {"value": {"quick_form_answering_mode": "modern"}}
        )
        assert form.effective_answering_mode == "modern"

        _user, client = _admin_client()
        url = f"/api/quick-forms/{form.id}/answering-mode/"
        for chosen, effective in (("classic", "classic"), ("", "modern")):
            client.post(url, {"answering_mode": chosen}, format="json")
            preview = client.post(
                f"/api/quick-forms/{form.id}/preview/", {"answers": {}}, format="json"
            )
            assert preview.json()["answering_mode"] == effective

    def test_answering_mode_needs_the_change_right(self, app_config):
        form = _load(LIBRARY_V1)
        user = User.objects.create_user(email="qf-reader@test.local", is_published=True)
        role = Role.objects.create(name="QuickFormReader", folder=form.folder)
        role.permissions.set(Permission.objects.filter(codename="view_quickform"))
        group = UserGroup.objects.create(name="QuickFormReaders", folder=form.folder)
        group.user_set.add(user)
        assignment = RoleAssignment.objects.create(
            user_group=group, role=role, folder=form.folder, is_recursive=True
        )
        assignment.perimeter_folders.add(form.folder)
        client = APIClient()
        client.force_authenticate(user=user)
        url = f"/api/quick-forms/{form.id}/answering-mode/"
        res = client.post(url, {"answering_mode": "modern"}, format="json")
        assert res.status_code == 403
        form.refresh_from_db()
        assert form.answering_mode == ""

    def test_enabled_needs_only_the_change_right(self, app_config):
        form = _load(LIBRARY_V1)
        user = User.objects.create_user(
            email="qf-enabler@test.local", is_published=True
        )
        role = Role.objects.create(name="QuickFormEnabler", folder=form.folder)
        role.permissions.set(
            Permission.objects.filter(
                codename__in=["view_quickform", "change_quickform"]
            )
        )
        group = UserGroup.objects.create(name="QuickFormEnablers", folder=form.folder)
        group.user_set.add(user)
        assignment = RoleAssignment.objects.create(
            user_group=group, role=role, folder=form.folder, is_recursive=True
        )
        assignment.perimeter_folders.add(form.folder)
        client = APIClient()
        client.force_authenticate(user=user)
        url = f"/api/quick-forms/{form.id}/enabled/"
        assert client.post(url, {"enabled": False}, format="json").status_code == 200
        form.refresh_from_db()
        assert form.enabled is False

    def test_answered_questions_and_choices_cannot_be_deleted(self, app_config):
        _user, client = _admin_client()
        form = _load(LIBRARY_V1)
        response = QuickFormResponse.objects.create(
            name="r", quick_form=form, folder=Folder.get_root_folder()
        )
        response.seed_answers()
        scale = Question.objects.get(urn=Q_SCALE)
        large = scale.choices.get(urn=C_LARGE)
        response.answers.get(question=scale).selected_choices.set([large])

        refused = client.delete(f"/api/questions/{scale.id}/")
        assert refused.status_code == 400
        assert refused.json()["error"] == "questionAnsweredInResponses"
        refused = client.delete(f"/api/question-choices/{large.id}/")
        assert refused.json()["error"] == "choiceSelectedInResponses"
        small = scale.choices.get(urn=C_SMALL)
        assert client.delete(f"/api/question-choices/{small.id}/").status_code == 204
        blank = Question.objects.get(urn=Q_HEADCOUNT)
        assert client.delete(f"/api/questions/{blank.id}/").status_code == 204


@pytest.mark.django_db
class TestParentConstraints:
    def test_question_needs_exactly_one_parent(self, app_config):
        form = _load(LIBRARY_V1)
        page = form.pages.first()
        node = RequirementNode.objects.create(
            urn="urn:test:risk:req_node:x:n1",
            folder=Folder.get_root_folder(),
            assessable=True,
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Question.objects.create(
                    urn="urn:test:q:orphan", folder=Folder.get_root_folder()
                )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Question.objects.create(
                    urn="urn:test:q:both",
                    folder=Folder.get_root_folder(),
                    page=page,
                    requirement_node=node,
                )

    def test_answer_needs_exactly_one_parent(self, app_config):
        form = _load(LIBRARY_V1)
        question = Question.objects.get(urn=Q_HEADCOUNT)
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Answer.objects.create(
                    question=question, folder=Folder.get_root_folder()
                )
        response = QuickFormResponse.objects.create(
            name="r", quick_form=form, folder=Folder.get_root_folder()
        )
        Answer.objects.create(
            question=question, response=response, folder=Folder.get_root_folder()
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Answer.objects.create(
                    question=question,
                    response=response,
                    folder=Folder.get_root_folder(),
                )

    def test_form_with_responses_is_protected(self, app_config):
        form = _load(LIBRARY_V1)
        QuickFormResponse.objects.create(
            name="r", quick_form=form, folder=Folder.get_root_folder()
        )
        assert not form.is_deletable()
        loaded = LoadedLibrary.objects.get(urn="urn:test:risk:library:dpia-screening")
        assert loaded.reference_count == 1


@pytest.mark.django_db
class TestResponseLifecycle:
    def _create_response(
        self, client, form, folder, respondents=(), start_now=False, name=None
    ):
        payload = {
            "name": name or f"Vendor screening {QuickFormResponse.objects.count() + 1}",
            "quick_form": str(form.id),
            "folder": str(folder.id),
            "respondents": [str(a.id) for a in respondents],
            "start_now": start_now,
        }
        res = client.post("/api/quick-form-responses/", payload, format="json")
        assert res.status_code == 201, res.json()
        return QuickFormResponse.objects.get(id=res.json()["id"])

    def test_create_seeds_answers_and_defaults_reviewers(self, app_config):
        user, client = _admin_client()
        form = _load(LIBRARY_V1)
        response = self._create_response(client, form, Folder.get_root_folder())
        assert response.answers.count() == 4
        assert response.status == QuickFormResponse.Status.DRAFT
        creator_actor = Actor.objects.filter(user=user).first()
        if creator_actor is not None:
            assert list(response.reviewers.all()) == [creator_actor]

    def test_start_now_notifies_respondents(
        self, app_config, monkeypatch, django_capture_on_commit_callbacks
    ):
        user, client = _admin_client()
        respondent = User.objects.create_user(
            email="resp@test.local", is_published=True
        )
        actor, _ = Actor.objects.get_or_create(user=respondent)
        form = _load(LIBRARY_V1)
        sent = []
        monkeypatch.setattr(
            core_tasks,
            "send_quick_form_started_notification",
            lambda pk: sent.append(pk),
        )
        with django_capture_on_commit_callbacks(execute=True):
            response = self._create_response(
                client, form, Folder.get_root_folder(), [actor], start_now=True
            )
        assert response.started_at is not None
        assert sent == [response.pk]

    def test_entity_actor_rejected(self, app_config):
        user, client = _admin_client()
        form = _load(LIBRARY_V1)
        entity = Entity.objects.create(name="ACME", folder=Folder.get_root_folder())
        actor, _ = Actor.objects.get_or_create(entity=entity)
        res = client.post(
            "/api/quick-form-responses/",
            {
                "name": "x",
                "quick_form": str(form.id),
                "folder": str(Folder.get_root_folder().id),
                "respondents": [str(actor.id)],
            },
            format="json",
        )
        assert res.status_code == 400
        assert "respondents" in res.json()

    def test_answers_visibility_outcomes_and_transitions(
        self, app_config, monkeypatch, django_capture_on_commit_callbacks
    ):
        user, client = _admin_client()
        form = _load(LIBRARY_V1)
        response = self._create_response(client, form, Folder.get_root_folder())
        url = f"/api/quick-form-responses/{response.id}/"

        # Page 2 hidden while sensitive_data is unanswered; optional comment
        # does not count against completion.
        content = client.get(f"{url}content/").json()
        assert content["hidden_pages"] == [PAGE2]
        assert content["progress"] == {
            "answered_count": 0,
            "total_count": 3,
            "complete": False,
        }
        assert [p["ref_id"] for p in content["pages"]] == ["profile", "details"]
        assert content["pages"][1]["hidden"] is True
        assert content["pages"][0]["questions"][Q_COMMENT]["required"] is False

        # Submitting an incomplete response is refused.
        res = client.post(f"{url}set-status/", {"status": "submitted"}, format="json")
        assert res.status_code == 400
        assert res.json()["error"] == "responseIncomplete"

        with django_capture_on_commit_callbacks(execute=True):
            res = client.patch(
                url,
                {"answers": {Q_SENSITIVE: True, Q_HEADCOUNT: 12000}},
                format="json",
            )
        assert res.status_code == 200, res.json()
        content = client.get(f"{url}content/").json()
        assert content["hidden_pages"] == []
        assert content["answers"][Q_SENSITIVE] is True
        assert content["progress"]["complete"] is False  # scale now required
        assert "dpia_required" in content["computed_outcome"]
        assert "large_scale" not in content["computed_outcome"]

        with django_capture_on_commit_callbacks(execute=True):
            res = client.patch(url, {"answers": {Q_SCALE: C_LARGE}}, format="json")
        assert res.status_code == 200
        response.refresh_from_db()
        assert response.score == 80
        assert set(response.computed_outcome) == {"dpia_required", "large_scale"}

        submitted = []
        monkeypatch.setattr(
            core_tasks,
            "send_quick_form_submitted_notification",
            lambda pk: submitted.append(pk),
        )
        with django_capture_on_commit_callbacks(execute=True):
            res = client.post(
                f"{url}set-status/", {"status": "submitted"}, format="json"
            )
        assert res.status_code == 200, res.json()
        response.refresh_from_db()
        assert response.status == QuickFormResponse.Status.SUBMITTED
        assert response.submitted_at is not None
        assert submitted == [response.pk]

        # Answers are frozen once submitted.
        res = client.patch(url, {"answers": {Q_HEADCOUNT: 1}}, format="json")
        assert res.status_code == 400

        # From here the reviewer acts, and it cannot be the same person: whoever
        # submitted a request is barred from deciding on it.
        assert (
            client.post(
                f"{url}set-status/",
                {"status": "closed", "resolution": "accepted"},
                format="json",
            ).status_code
            == 403
        )
        _, reviewer = _admin_client("qf-reviewer@test.local")

        # Request changes sends it back to the requester, keeping the observation.
        res = reviewer.post(
            f"{url}set-status/",
            {"status": "draft", "observation": "Please detail the scale"},
            format="json",
        )
        assert res.status_code == 200
        response.refresh_from_db()
        assert response.observation == "Please detail the scale"
        res = client.post(f"{url}set-status/", {"status": "submitted"}, format="json")
        assert res.status_code == 200

        # A reviewer may claim before deciding; claiming records the assignee.
        res = reviewer.post(f"{url}set-status/", {"status": "in_review"}, format="json")
        assert res.status_code == 200
        response.refresh_from_db()
        assert response.assignee is not None

        # Closing demands a resolution: status says where it is, resolution how it ended.
        res = reviewer.post(f"{url}set-status/", {"status": "closed"}, format="json")
        assert res.status_code == 400
        assert res.json()["error"] == "resolutionRequired"
        res = reviewer.post(
            f"{url}set-status/",
            {"status": "closed", "resolution": "accepted"},
            format="json",
        )
        assert res.status_code == 200
        response.refresh_from_db()
        assert response.resolution == QuickFormResponse.Resolution.ACCEPTED
        assert not response.is_deletable()

        # Closed is terminal.
        res = reviewer.post(f"{url}set-status/", {"status": "draft"}, format="json")
        assert res.status_code == 400
        assert res.json()["error"] == "invalidTransition"

    def test_mine_filter(self, app_config):
        user, client = _admin_client()
        actor, _ = Actor.objects.get_or_create(user=user)
        form = _load(LIBRARY_V1)
        mine = self._create_response(client, form, Folder.get_root_folder(), [actor])
        self._create_response(client, form, Folder.get_root_folder())
        res = client.get("/api/quick-form-responses/?mine=true")
        assert res.status_code == 200
        ids = {r["id"] for r in res.json()["results"]}
        assert ids == {str(mine.id)}


@pytest.mark.django_db
class TestBuilderBridge:
    def test_add_edit_publish_round_trip(self, app_config):
        user, client = _admin_client()
        res = client.post(
            "/api/library-drafts/",
            {
                "name": "Vendor intake",
                "ref_id": "vendor-intake",
                "packager": "acme",
                "locale": "en",
                "folder": str(Folder.get_root_folder().id),
            },
            format="json",
        )
        assert res.status_code == 201, res.json()
        draft_id = res.json()["id"]
        base = f"/api/library-drafts/{draft_id}/"

        res = client.post(f"{base}add-quick-form/", {}, format="json")
        assert res.status_code == 201, res.json()
        form_urn = res.json()["quick_form_urn"]
        assert form_urn == "urn:acme:risk:quick_form:vendor-intake"

        res = client.get(f"{base}quick-form-editor/")
        assert res.status_code == 200, res.json()
        doc = res.json()["editing_draft"]
        assert doc["kind"] == "quick_form"
        doc["framework_meta"]["use_when"] = "You are taking on a vendor."
        doc["framework_meta"]["translations"] = {
            "fr": {"use_when": "Vous engagez un fournisseur."}
        }
        assert len(doc["nodes"]) == 1
        page_id = doc["nodes"][0]["id"]

        # Add a question with a choice on the page, and a second page.
        doc["nodes"].append(
            {"id": "tmp-page-2", "urn": None, "name": "Security", "ref_id": "security"}
        )
        doc["questions"].append(
            {
                "id": "tmp-q1",
                "urn": None,
                "ref_id": "headcount",
                "text": "What is your headcount?",
                "type": "number",
                "order": 0,
                "required": False,
                "requirement_node_id": page_id,
            }
        )
        doc["questions"].append(
            {
                "id": "tmp-q2",
                "urn": None,
                "ref_id": "iso",
                "text": "ISO 27001 certified?",
                "type": "unique_choice",
                "order": 0,
                "requirement_node_id": "tmp-page-2",
            }
        )
        doc["choices"].append(
            {"id": "tmp-c1", "question_id": "tmp-q2", "value": "Yes", "order": 0}
        )
        doc["choices"].append(
            {"id": "tmp-c2", "question_id": "tmp-q2", "value": "No", "order": 1}
        )
        doc["framework_meta"]["outcomes_definition"] = [
            {
                "ref_id": "big",
                "expression": 'answers["page-1:question:headcount"].value > 250',
            }
        ]
        res = client.put(
            f"{base}quick-form-editor/", {"editing_draft": doc}, format="json"
        )
        assert res.status_code == 200, res.json()
        # What the editor needs to adopt the URNs the server minted.
        urn_map = res.json()["urn_map"]
        iso_urn = "urn:acme:risk:qf_page:vendor-intake:security:question:iso"
        assert urn_map["tmp-q2"] == iso_urn
        assert urn_map["tmp-c1"] == f"{iso_urn}:choice:1"

        draft = LibraryDraft.objects.get(id=draft_id)
        form = draft.content["quick_forms"][0]
        assert [p["ref_id"] for p in form["pages"]] == ["page-1", "security"]
        assert form["pages"][1]["urn"] == "urn:acme:risk:qf_page:vendor-intake:security"
        headcount = form["pages"][0]["questions"][
            "urn:acme:risk:qf_page:vendor-intake:page-1:question:headcount"
        ]
        assert headcount["required"] is False
        assert "assessable" not in form["pages"][0]
        iso = form["pages"][1]["questions"][
            "urn:acme:risk:qf_page:vendor-intake:security:question:iso"
        ]
        assert [c["urn"] for c in iso["choices"]] == [
            "urn:acme:risk:qf_page:vendor-intake:security:question:iso:choice:1",
            "urn:acme:risk:qf_page:vendor-intake:security:question:iso:choice:2",
        ]

        res = client.get(f"{base}validate/")
        assert res.status_code == 200, res.json()
        assert res.json()["errors"] == [], res.json()

        res = client.post(f"{base}publish/", {}, format="json")
        assert res.status_code in (200, 201), res.json()
        live = QuickForm.objects.get(urn=form_urn)
        assert live.pages.count() == 2
        assert Question.objects.filter(page__quick_form=live).count() == 2
        assert live.outcomes_definition[0]["ref_id"] == "big"
        assert live.use_when == "You are taking on a vendor."
        assert live.translations["fr"]["use_when"] == "Vous engagez un fournisseur."
        assert (
            QuickFormPage.objects.get(
                urn="urn:acme:risk:qf_page:vendor-intake:security"
            )
            .questions.first()
            .choices.count()
            == 2
        )

    def test_convert_between_quick_form_and_framework(self, app_config):
        user, client = _admin_client()
        res = client.post(
            "/api/library-drafts/",
            {
                "name": "Vendor intake",
                "ref_id": "vendor-intake",
                "packager": "acme",
                "locale": "en",
                "folder": str(Folder.get_root_folder().id),
            },
            format="json",
        )
        draft_id = res.json()["id"]
        base = f"/api/library-drafts/{draft_id}/"
        client.post(f"{base}add-quick-form/", {}, format="json")
        doc = client.get(f"{base}quick-form-editor/").json()["editing_draft"]
        doc["questions"].append(
            {
                "id": "tmp-q1",
                "ref_id": "iso",
                "text": "ISO 27001 certified?",
                "type": "unique_choice",
                "order": 0,
                "requirement_node_id": doc["nodes"][0]["id"],
            }
        )
        doc["choices"] += [
            {"id": "tmp-c1", "question_id": "tmp-q1", "value": "Yes", "order": 0},
            {"id": "tmp-c2", "question_id": "tmp-q1", "value": "No", "order": 1},
        ]
        res = client.put(
            f"{base}quick-form-editor/", {"editing_draft": doc}, format="json"
        )
        assert res.status_code == 200, res.json()

        res = client.post(f"{base}convert-object/", {"to": "frameworks"}, format="json")
        assert res.status_code == 201, res.json()
        framework_urn = res.json()["urn"]
        assert framework_urn == "urn:acme:risk:framework:vendor-intake"
        framework = LibraryDraft.objects.get(id=draft_id).content["frameworks"][0]
        assert "pages" not in framework
        (node,) = framework["requirement_nodes"]
        assert node["urn"] == "urn:acme:risk:req_node:vendor-intake:page-1"
        assert node["assessable"] is True
        question = node["questions"][f"{node['urn']}:question:iso"]
        assert [c["value"] for c in question["choices"]] == ["Yes", "No"]
        assert client.get(f"{base}validate/").json()["errors"] == []

        res = client.post(f"{base}convert-object/", {"to": "frameworks"}, format="json")
        assert res.json()["error"] == "singleObjectOfKindPerLibrary"

        draft = LibraryDraft.objects.get(id=draft_id)
        draft.content = {"frameworks": [framework]}
        draft.save()
        res = client.post(
            f"{base}convert-object/", {"to": "quick_forms"}, format="json"
        )
        assert res.status_code == 201, res.json()
        (page,) = LibraryDraft.objects.get(id=draft_id).content["quick_forms"][0][
            "pages"
        ]
        assert page["urn"] == "urn:acme:risk:qf_page:vendor-intake:page-1"
        assert "assessable" not in page
        assert list(page["questions"]) == [f"{page['urn']}:question:iso"]

        framework["requirement_nodes"][0].pop("questions")
        draft.content = {"frameworks": [framework]}
        draft.save()
        res = client.post(
            f"{base}convert-object/", {"to": "quick_forms"}, format="json"
        )
        assert res.json()["error"] == "noQuestionToConvert"


def _role_client(email, role_code, folder):
    """A user holding one built-in role on `folder`, with an authenticated client."""
    from iam.models import Role, RoleAssignment

    user = User.objects.create_user(email=email, is_published=True)
    user.folder = Folder.get_root_folder()
    user.save()
    group = UserGroup.objects.create(name=f"grp-{email}", folder=folder)
    group.user_set.add(user)
    assignment = RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name=role_code),
        folder=Folder.get_root_folder(),
        is_recursive=True,
    )
    assignment.perimeter_folders.add(folder)
    token = AuthToken.objects.create(user=user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token[1]}")
    return user, client


@pytest.mark.django_db
def test_listed_is_deletable_follows_status_and_caller(app_config):
    """The list answers `is_deletable` per caller and per status, on a page mixing
    statuses: drafts for anyone, everything past a draft for an administrator."""
    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name="qf-deletable", parent_folder=Folder.get_root_folder()
    )
    for index, status in enumerate(
        [
            QuickFormResponse.Status.DRAFT,
            QuickFormResponse.Status.SUBMITTED,
            QuickFormResponse.Status.DRAFT,
            QuickFormResponse.Status.CLOSED,
        ]
    ):
        QuickFormResponse.objects.create(
            name=f"deletable-{index}", quick_form=form, folder=folder, status=status
        )

    def listed(client):
        res = client.get(f"/api/quick-form-responses/?folder={folder.id}")
        assert res.status_code == 200, res.json()
        return {(row["status"], row["is_deletable"]) for row in res.json()["results"]}

    _, analyst = _role_client("qf-deleter@test.local", "BI-RL-ANA", folder)
    assert listed(analyst) == {
        ("draft", True),
        ("submitted", False),
        ("closed", False),
    }
    _, admin = _admin_client()
    assert listed(admin) == {("draft", True), ("submitted", True), ("closed", True)}


@pytest.mark.django_db
def test_requester_cannot_decide_on_their_own_request(app_config):
    """Separation of duties: whoever submitted a request may not close it, whatever
    folder rights they hold — unless an admin turns on self-validation."""
    from global_settings.models import GlobalSettings

    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-sod", parent_folder=Folder.get_root_folder()
    )

    analyst, analyst_client = _role_client("qf-analyst@test.local", "BI-RL-ANA", folder)
    response = QuickFormResponse.objects.create(
        name="self-filed",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=analyst,
    )
    url = f"/api/quick-form-responses/{response.id}/set-status/"
    payload = {"status": "closed", "resolution": "accepted"}

    res = analyst_client.post(url, payload, format="json")
    assert res.status_code == 403, res.json()
    assert res.json()["error"] == "selfValidationNotAllowed"

    # A different analyst on the same domain is unaffected.
    _, other_client = _role_client("qf-other@test.local", "BI-RL-ANA", folder)
    assert other_client.post(url, payload, format="json").status_code == 200, (
        "a colleague must still be able to decide"
    )

    # And the requester's own view says so, rather than offering a doomed button.
    content = analyst_client.get(
        f"/api/quick-form-responses/{response.id}/content/"
    ).json()
    assert content["can_review"] is False


@pytest.mark.django_db
def test_self_validation_setting_reopens_the_door(app_config):
    """The instance-wide escape hatch, for organisations too small to separate."""
    from global_settings.models import GlobalSettings

    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-sod2", parent_folder=Folder.get_root_folder()
    )
    analyst, client = _role_client("qf-solo@test.local", "BI-RL-ANA", folder)
    response = QuickFormResponse.objects.create(
        name="solo",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=analyst,
    )
    gs, _ = GlobalSettings.objects.get_or_create(name="general", defaults={"value": {}})
    gs.value = {**(gs.value or {}), "allow_self_validation": True}
    gs.save()

    res = client.post(
        f"/api/quick-form-responses/{response.id}/set-status/",
        {"status": "closed", "resolution": "accepted"},
        format="json",
    )
    assert res.status_code == 200, res.json()


@pytest.mark.django_db
def test_deciding_needs_the_approve_permission(app_config):
    """Reader may look at a request but not act on it."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-sod3", parent_folder=Folder.get_root_folder()
    )
    author, _ = _role_client("qf-author@test.local", "BI-RL-ANA", folder)
    response = QuickFormResponse.objects.create(
        name="readable",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=author,
    )
    # BI-RL-AUD carries the reader permission list: view without approve.
    _, reader_client = _role_client("qf-reader@test.local", "BI-RL-AUD", folder)
    res = reader_client.post(
        f"/api/quick-form-responses/{response.id}/set-status/",
        {"status": "closed", "resolution": "accepted"},
        format="json",
    )
    assert res.status_code in (403, 404), res.status_code


@pytest.mark.django_db
def test_only_the_requester_owns_the_content(app_config):
    """A reviewer sends a request back with a note; they do not answer it for you,
    and they do not resubmit it on your behalf — whatever folder rights they hold."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-content", parent_folder=Folder.get_root_folder()
    )
    requester, _ = _role_client("qf-asker@test.local", "BI-RL-ANA", folder)
    asker_actor = Actor.objects.filter(user=requester, entity__isnull=True).first()

    response = QuickFormResponse.objects.create(
        name="theirs",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.DRAFT,
        submitted_by=requester,
    )
    if asker_actor:
        response.respondents.add(asker_actor)

    # A global administrator, who is not the requester.
    _, admin = _admin_client("qf-content-admin@test.local")
    url = f"/api/quick-form-responses/{response.id}/"

    res = admin.patch(url, {"answers": {Q_HEADCOUNT: 42}}, format="json")
    assert res.status_code == 400, res.json()
    assert "answers" in res.json()

    res = admin.post(f"{url}set-status/", {"status": "submitted"}, format="json")
    assert res.status_code == 403, res.json()
    assert res.json()["error"] == "onlyRequesterCanSubmit"

    # And the admin's own view of the request says the content is not theirs to touch.
    content = admin.get(f"{url}content/").json()
    assert content["can_edit_answers"] is False


@pytest.mark.django_db
def test_release_does_not_make_the_reviewer_the_requester(app_config):
    """`in_review -> submitted` puts a claimed request back on the queue. It is not a
    submission: recording the reviewer as `submitted_by` would bar them from ever
    deciding it, because separation of duties reads exactly that field."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-release", parent_folder=Folder.get_root_folder()
    )
    requester, _ = _role_client("qf-rel-asker@test.local", "BI-RL-ANA", folder)
    reviewer, reviewer_client = _role_client(
        "qf-rel-rev@test.local", "BI-RL-ANA", folder
    )
    response = QuickFormResponse.objects.create(
        name="released",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=requester,
    )
    submitted_at = response.submitted_at
    url = f"/api/quick-form-responses/{response.id}/set-status/"

    assert (
        reviewer_client.post(url, {"status": "in_review"}, format="json").status_code
        == 200
    )
    assert (
        reviewer_client.post(url, {"status": "submitted"}, format="json").status_code
        == 200
    )

    response.refresh_from_db()
    assert response.submitted_by_id == requester.id, "release must not steal authorship"
    assert response.submitted_at == submitted_at, "release must not restamp submission"

    # And the reviewer can still decide the request they just released.
    res = reviewer_client.post(
        url, {"status": "closed", "resolution": "accepted"}, format="json"
    )
    assert res.status_code == 200, res.json()


@pytest.mark.django_db
def test_reviewer_cannot_drop_or_auto_close(app_config):
    """`drop` is the requester's word and `auto` means nobody decided."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-res", parent_folder=Folder.get_root_folder()
    )
    author, _ = _role_client("qf-res-asker@test.local", "BI-RL-ANA", folder)
    _, reviewer = _role_client("qf-res-rev@test.local", "BI-RL-ANA", folder)
    response = QuickFormResponse.objects.create(
        name="resolutions",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=author,
    )
    url = f"/api/quick-form-responses/{response.id}/set-status/"
    for refused in ("dropped", "auto"):
        res = reviewer.post(
            url, {"status": "closed", "resolution": refused}, format="json"
        )
        assert res.status_code == 400, f"{refused} should not be a reviewer's to set"
    assert (
        reviewer.post(
            url, {"status": "closed", "resolution": "rejected"}, format="json"
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_a_closed_request_cannot_gain_attachments(app_config):
    """Attaching re-scores the response, which moves the outcome the decision rested on."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-closed-att", parent_folder=Folder.get_root_folder()
    )
    author, _ = _role_client("qf-att-asker@test.local", "BI-RL-ANA", folder)
    _, reviewer = _role_client("qf-att-rev@test.local", "BI-RL-ANA", folder)
    response = QuickFormResponse.objects.create(
        name="decided",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.CLOSED,
        resolution=QuickFormResponse.Resolution.ACCEPTED,
        submitted_by=author,
    )
    res = reviewer.post(
        f"/api/quick-form-responses/{response.id}/attachments/",
        {"question": Q_COMMENT},
        format="multipart",
    )
    assert res.status_code == 400, res.json()
    assert res.json()["error"] == "responseClosed"


SCORING_LIBRARY = """
urn: urn:test:risk:library:score-parity
locale: en
ref_id: score-parity
name: Score parity
description: Mean scoring across scorable and non-scorable questions
copyright: Test
version: 1
publication_date: 2026-09-11
provider: test-provider
packager: test
objects:
  quick_forms:
    - urn: urn:test:risk:quick_form:score-parity
      ref_id: score-parity
      name: Score parity
      description: Two scorable questions and two that carry no score
      scores_definition:
        min: 0
        max: 100
        aggregation: mean
      pages:
        - urn: urn:test:risk:qf_page:score-parity:only
          ref_id: only
          name: Only page
          order: 1
          questions:
            urn:test:risk:qf_page:score-parity:only:question:a:
              type: unique_choice
              text: A
              order: 1
              choices:
                - urn: urn:test:risk:qf_page:score-parity:only:question:a:choice:1
                  value: five
                  add_score: 5
            urn:test:risk:qf_page:score-parity:only:question:b:
              type: unique_choice
              text: B
              order: 2
              choices:
                - urn: urn:test:risk:qf_page:score-parity:only:question:b:choice:1
                  value: five
                  add_score: 5
            urn:test:risk:qf_page:score-parity:only:question:c:
              type: text
              text: C
              order: 3
            urn:test:risk:qf_page:score-parity:only:question:d:
              type: text
              text: D
              order: 4
"""


@pytest.mark.django_db
def test_preview_score_matches_the_persisted_score(app_config):
    """The preview divided a mean by every visible question; the live path divides by
    the weight of the ones that actually scored. Two scorable questions worth 5 each,
    plus two text questions, must read 5 on both paths — not 3 on one of them."""
    from core.cel_service import evaluate_quick_form, evaluate_quick_form_document
    from core.utils import apply_answers_dict

    # Not `_load`: that helper returns the DPIA fixture's form by a fixed urn.
    stored, error = StoredLibrary.store_library_content(SCORING_LIBRARY.encode("utf-8"))
    assert error is None, error
    assert stored.load() is None
    form = QuickForm.objects.get(urn="urn:test:risk:quick_form:score-parity")
    folder = Folder.objects.create(
        name="qf-score", parent_folder=Folder.get_root_folder()
    )
    response = QuickFormResponse.objects.create(
        name="scored", quick_form=form, folder=folder
    )
    base = "urn:test:risk:qf_page:score-parity:only:question"
    answers = {
        f"{base}:a": f"{base}:a:choice:1",
        f"{base}:b": f"{base}:b:choice:1",
        f"{base}:c": "free text",
        f"{base}:d": "more free text",
    }
    questions = {q.urn: q for q in Question.objects.filter(page__quick_form=form)}
    apply_answers_dict("response", response, questions, answers)

    live = evaluate_quick_form(response, persist=False)["score"]
    preview = evaluate_quick_form_document(
        {
            "urn": form.urn,
            "scores_definition": form.scores_definition,
            "pages": [
                {
                    "urn": p.urn,
                    "ref_id": p.ref_id,
                    "name": p.name,
                    "order": p.order,
                    "questions": p.get_questions_translated() or {},
                }
                for p in form.pages.all().order_by("order")
            ],
        },
        answers,
    )["score"]
    assert live == preview, f"preview {preview} disagrees with live {live}"
    assert live == 5, f"mean of two 5s is 5, got {live}"


@pytest.mark.parametrize(
    "filename,accept,expected",
    [
        ("photo.png", ".png", True),
        ("photo.png", "image/*", True),
        ("photo.png", "image/png", True),
        ("photo.png", "*/*", True),
        ("photo.png", "png", True),
        ("photo.png", ".pdf,image/*", True),
        ("photo.png", ".pdf", False),
        ("photo.png", "video/*", False),
        ("report.pdf", "application/pdf", True),
        ("archive.zzz", "image/*", False),
    ],
)
def test_accept_matches_every_shape_html_allows(filename, accept, expected):
    """`accept` carries extensions, exact MIME types and MIME wildcards. Only the first
    is a suffix of the filename, so a suffix test alone rejects every MIME form."""
    from core.answer_attachments import _accepts

    allowed = [a.strip().lower() for a in accept.split(",") if a.strip()]
    assert _accepts(filename.lower(), allowed) is expected


@pytest.mark.django_db
def test_answer_endpoint_honours_the_requester_rule(app_config):
    """The `/answers/` surface is the same content, reached by a different door:
    folder-level rights on Answer are not rights over someone else's request."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    question = Question.objects.get(urn=Q_HEADCOUNT)
    folder = Folder.objects.create(
        name="qf-answer-door", parent_folder=Folder.get_root_folder()
    )
    requester, requester_client = _role_client(
        "qf-door@test.local", "BI-RL-ANA", folder
    )
    # Linking the library question needs view on it: members get Global's
    # baseline reader through its default role, a custom group does not.
    from iam.models import Role, RoleAssignment

    RoleAssignment.objects.create(
        user=requester,
        role=Role.objects.get(name="BI-RL-BSL"),
        folder=Folder.get_root_folder(),
    ).perimeter_folders.add(Folder.get_root_folder())
    response = QuickFormResponse.objects.create(
        name="theirs",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.DRAFT,
        submitted_by=requester,
    )
    payload = {
        "response": str(response.id),
        "question": str(question.id),
        "value": 42,
        "folder": str(folder.id),
    }

    _, admin = _admin_client("qf-door-admin@test.local")
    res = admin.post("/api/answers/", payload, format="json")
    assert res.status_code == 400, res.json()
    assert "Only the requester" in str(res.json())
    assert not Answer.objects.filter(response=response).exists()

    res = requester_client.post("/api/answers/", payload, format="json")
    assert res.status_code == 201, res.json()

    # And the same door stays shut on update.
    answer_id = res.json()["id"]
    res = admin.patch(f"/api/answers/{answer_id}/", {"value": 99}, format="json")
    assert res.status_code == 400, res.json()
    assert "Only the requester" in str(res.json())


@pytest.mark.django_db
def test_my_requests_pagination_is_stable_across_ties(app_config):
    """Offset pagination over a non-unique sort repeats or drops rows. Requests closed
    by one workflow run share `updated_at` to the microsecond, so the tie is real."""
    from datetime import datetime, timezone as dt_timezone

    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-paging", parent_folder=Folder.get_root_folder()
    )
    requester, client = _role_client("qf-paging@test.local", "BI-RL-ANA", folder)
    actor = Actor.objects.filter(user=requester, entity__isnull=True).first()

    made = []
    for i in range(7):
        r = QuickFormResponse.objects.create(
            name=f"req-{i}",
            quick_form=form,
            folder=folder,
            status=QuickFormResponse.Status.DRAFT,
            submitted_by=requester,
        )
        r.respondents.add(actor)
        made.append(r.id)

    # auto_now would defeat the point; .update() writes the column directly.
    tie = datetime(2026, 1, 1, 12, 0, 0, tzinfo=dt_timezone.utc)
    QuickFormResponse.objects.filter(id__in=made).update(updated_at=tie)

    seen = []
    for offset in range(0, 8, 2):
        page = client.get(f"/api/my-requests/?limit=2&offset={offset}").json()
        assert page["count"] == 7, page
        seen.extend(row["id"] for row in page["results"])

    assert len(seen) == len(set(seen)), "a row was served on two different pages"
    assert set(seen) == {str(i) for i in made}, "a row was never served"

    # The union being complete is necessary but not sufficient: SQLite happens to return
    # a consistent order for this query even without a tie-breaker, so assert the order
    # the tie-breaker *defines* instead. Insertion order is not UUID order.
    assert seen == [str(i) for i in sorted(made, key=lambda u: u.hex)], (
        "tied rows must fall back to a unique key"
    )


@pytest.mark.django_db
def test_supervised_run_seeds_the_real_requester_email(app_config):
    """The notification node addresses `{{requester_emails}}`. Unseeded, the workflow
    fell back to its declared default and mailed a placeholder domain."""
    from automation.workflows.supervised import SUPERVISED_TARGETS

    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-seed", parent_folder=Folder.get_root_folder()
    )
    requester, _ = _role_client("qf-seed@test.local", "BI-RL-ANA", folder)
    actor = Actor.objects.filter(user=requester, entity__isnull=True).first()

    response = QuickFormResponse.objects.create(
        name="needs-a-control",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=requester,
    )
    response.respondents.add(actor)

    variables = SUPERVISED_TARGETS["quick_form_response"]["variables"](response)
    assert variables["requester_emails"] == "qf-seed@test.local"
    assert "example.com" not in variables["requester_emails"]

    # A request nobody is on addresses nobody, rather than a placeholder.
    orphan = QuickFormResponse.objects.create(
        name="unclaimed", quick_form=form, folder=folder
    )
    orphan_vars = SUPERVISED_TARGETS["quick_form_response"]["variables"](orphan)
    assert orphan_vars["requester_emails"] == ""


@pytest.mark.django_db
def test_approver_role_can_decide_without_edit_rights(app_config):
    """BI-RL-APP is granted `approve` and deliberately not `change`. The DRF layer used
    to demand `change` on set-status, so the role could read a request and nothing else."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-approver", parent_folder=Folder.get_root_folder()
    )
    requester, _ = _role_client("qf-appr-asker@test.local", "BI-RL-ANA", folder)
    _approver, approver = _role_client("qf-appr@test.local", "BI-RL-APP", folder)

    response = QuickFormResponse.objects.create(
        name="decide-me",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=requester,
    )
    url = f"/api/quick-form-responses/{response.id}/"

    assert approver.get(f"{url}content/").status_code == 200
    res = approver.post(
        f"{url}set-status/",
        {"status": "closed", "resolution": "accepted"},
        format="json",
    )
    assert res.status_code == 200, res.json()
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.CLOSED
    assert response.resolution == QuickFormResponse.Resolution.ACCEPTED

    # Deciding is not editing: the role still cannot rewrite the request itself.
    assert approver.patch(url, {"name": "renamed"}, format="json").status_code == 403


@pytest.mark.django_db
def test_viewing_a_request_is_not_deciding_it(app_config):
    """set-status now only requires `view` at the DRF layer, so the per-transition
    actor checks inside the action are the whole authorisation. They must hold."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-viewer", parent_folder=Folder.get_root_folder()
    )
    requester, _ = _role_client("qf-view-asker@test.local", "BI-RL-ANA", folder)
    # Reader holds every quick-form `view` permission and no `approve`.
    _reader, reader = _role_client("qf-reader@test.local", "BI-RL-AUD", folder)

    response = QuickFormResponse.objects.create(
        name="not-yours-to-close",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=requester,
    )
    url = f"/api/quick-form-responses/{response.id}/set-status/"

    assert (
        reader.get(f"/api/quick-form-responses/{response.id}/content/").status_code
        == 200
    )
    res = reader.post(
        url, {"status": "closed", "resolution": "accepted"}, format="json"
    )
    assert res.status_code == 403, res.json()
    assert res.json()["error"] == "approvalPermissionRequired"

    res = reader.post(url, {"status": "in_review"}, format="json")
    assert res.status_code == 403, res.json()
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED


@pytest.mark.django_db
def test_running_a_suggested_action_takes_the_right_to_decide(app_config):
    """Same rule as set-status: an approver, who holds no `add`, may run an offered
    action; viewing the request, or having filed it, is not enough."""
    from automation.workflows.models import (
        Workflow,
        WorkflowInstance,
        WorkflowNode,
        WorkflowVersion,
    )

    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-run-action", parent_folder=Folder.get_root_folder()
    )
    requester, _ = _role_client("qf-run-asker@test.local", "BI-RL-ANA", folder)
    approver_user, approver = _role_client(
        "qf-run-appr@test.local", "BI-RL-APP", folder
    )
    _reader, reader = _role_client("qf-run-reader@test.local", "BI-RL-AUD", folder)

    workflow = Workflow.objects.create(name="qf-run-action", folder=folder)
    version = WorkflowVersion.objects.create(
        workflow=workflow,
        version_number=1,
        status=WorkflowVersion.Status.PUBLISHED,
    )
    WorkflowNode.objects.create(
        version=version,
        type=WorkflowNode.Type.TRIGGER,
        trigger_config={
            "type": "manual",
            "applies_to": {"model": "quick_form_response"},
        },
    )

    def run(client, submitted_by):
        response = QuickFormResponse.objects.create(
            name="act-on-me",
            quick_form=form,
            folder=folder,
            status=QuickFormResponse.Status.SUBMITTED,
            submitted_by=submitted_by,
        )
        return client.post(
            f"/api/quick-form-responses/{response.id}/run-action/",
            {"version": str(version.id)},
            format="json",
        )

    res = run(reader, requester)
    assert res.status_code == 403, res.json()
    assert res.json()["error"] == "approvalPermissionRequired"

    res = run(approver, approver_user)
    assert res.status_code == 403, res.json()
    assert res.json()["error"] == "selfValidationNotAllowed"
    assert not WorkflowInstance.objects.filter(workflow=workflow).exists()

    res = run(approver, requester)
    assert res.status_code == 200, res.json()
    assert WorkflowInstance.objects.filter(workflow=workflow).count() == 1


@pytest.mark.django_db
def test_baseline_role_sees_the_form_but_not_the_requests(app_config):
    """Ambient on the root folder: the catalog is fair game, people's requests are not."""
    from iam.models import Role

    _load(LIBRARY_V1)
    baseline = set(
        Role.objects.get(name="BI-RL-BSL").permissions.values_list(
            "codename", flat=True
        )
    )
    assert {"view_quickform", "view_quickformpage"} <= baseline
    assert not (
        {"view_quickformresponse", "view_answer", "view_quickformpublication"}
        & baseline
    )


@pytest.mark.django_db
def test_a_low_privilege_requester_can_still_submit(app_config):
    """`set_status` serves both sides. Gating it on `approve` would fix the reviewer and
    break the requester: filing your own request is not an approval."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-lowpriv", parent_folder=Folder.get_root_folder()
    )
    # Reader holds view on responses and neither `change` nor `approve`.
    reader, reader_client = _role_client("qf-lowpriv@test.local", "BI-RL-AUD", folder)
    actor = Actor.objects.filter(user=reader, entity__isnull=True).first()

    response = QuickFormResponse.objects.create(
        name="mine",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.DRAFT,
    )
    response.respondents.add(actor)

    res = reader_client.post(
        f"/api/quick-form-responses/{response.id}/set-status/",
        {"status": "submitted"},
        format="json",
    )
    # Reaching the completion check proves the permission layer let the requester in;
    # under an `approve` gate this is a flat 403.
    assert res.status_code != 403, "the requester was refused by the permission layer"
    assert res.json()["error"] == "responseIncomplete", res.json()


@pytest.mark.django_db
def test_preview_survives_non_choice_answers(app_config):
    """A boolean or number answer used to reach `extract_node_id` as a raw value, so
    previewing any form with one 500ed as soon as it was answered truthy."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    _user, client = _admin_client("qf-preview-bool@test.local")

    res = client.post(
        f"/api/quick-forms/{form.id}/preview/",
        {"answers": {Q_SENSITIVE: True, Q_HEADCOUNT: 12}},
        format="json",
    )
    assert res.status_code == 200, res.content[:300]
    body = res.json()

    # The boolean did not merely survive: it drove the rule that reads it.
    assert "dpia_required" in (body["computed_outcome"] or {}), body["computed_outcome"]
    assert body["progress"]["answered_count"] == 2, body["progress"]


@pytest.mark.django_db
def test_respondent_role_can_answer_and_submit(app_config):
    """BI-RL-ADE ("Respondent") holds no quick-form permission at all, and does not need
    one: `/my-requests` authorises on respondent membership, not folder RBAC."""
    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-respondent", parent_folder=Folder.get_root_folder()
    )
    user, client = _role_client("qf-respondent@test.local", "BI-RL-ADE", folder)
    actor = Actor.objects.filter(user=user, entity__isnull=True).first()

    response = QuickFormResponse.objects.create(
        name="theirs",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.DRAFT,
    )
    response.respondents.add(actor)
    base = f"/api/my-requests/{response.id}/"

    assert client.get("/api/my-requests/").status_code == 200
    assert client.get(f"{base}content/").status_code == 200

    res = client.patch(
        f"{base}answers/",
        {"answers": {Q_SENSITIVE: False, Q_HEADCOUNT: 5}},
        format="json",
    )
    assert res.status_code == 200, res.json()

    res = client.post(f"{base}submit/", {}, format="json")
    assert res.status_code == 200, res.json()
    response.refresh_from_db()
    assert response.status == QuickFormResponse.Status.SUBMITTED
    assert response.submitted_by_id == user.id

    # And the reviewer surface stays shut: answering is not reviewing. 404 rather than
    # 403 — folder scoping hides the row, so it does not leak that it exists.
    assert (
        client.get(f"/api/quick-form-responses/{response.id}/content/").status_code
        == 404
    )


@pytest.mark.django_db
def test_respondent_may_start_a_request_but_sees_only_their_own(app_config):
    """`add_quickformresponse` on BI-RL-ADE is what an inline portal tile checks. It is
    create-only on purpose: reading needs `view_quickformresponse`, which the role has
    not got, so a respondent never sees a request they are not on."""
    from django.contrib.auth.models import Permission

    _load(LIBRARY_V1)
    form = QuickForm.objects.get(urn=FORM_URN)
    folder = Folder.objects.create(
        name="qf-ade-grant", parent_folder=Folder.get_root_folder()
    )
    respondent, client = _role_client("qf-ade@test.local", "BI-RL-ADE", folder)
    other, _ = _role_client("qf-ade-other@test.local", "BI-RL-ANA", folder)

    # The gate the inline tile checks (portals/views.py).
    assert RoleAssignment.is_access_allowed(
        user=respondent,
        perm=Permission.objects.get(codename="add_quickformresponse"),
        folder=folder,
    )

    someone_elses = QuickFormResponse.objects.create(
        name="not yours",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=other,
    )

    # Create-only: the reviewer surface stays empty and closed.
    listing = client.get("/api/quick-form-responses/")
    assert listing.status_code == 200
    assert listing.json()["results"] == [], listing.json()
    assert (
        client.get(f"/api/quick-form-responses/{someone_elses.id}/content/").status_code
        == 404
    )

    # Their own request is reachable, answerable and submittable.
    mine = QuickFormResponse.objects.create(
        name="mine",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.DRAFT,
    )
    mine.respondents.add(
        Actor.objects.filter(user=respondent, entity__isnull=True).first()
    )
    base = f"/api/my-requests/{mine.id}/"
    assert [r["id"] for r in client.get("/api/my-requests/").json()["results"]] == [
        str(mine.id)
    ]
    assert (
        client.patch(
            f"{base}answers/",
            {"answers": {Q_SENSITIVE: False, Q_HEADCOUNT: 3}},
            format="json",
        ).status_code
        == 200
    )
    assert client.post(f"{base}submit/", {}, format="json").status_code == 200


@pytest.mark.django_db
def test_a_disabled_form_starts_no_new_response(app_config):
    """Direct creation, clone, inline portal tile and the shared start helper;
    existing work goes on."""
    from rest_framework.exceptions import ValidationError

    from core.views import start_quick_form_response
    from global_settings.models import GlobalSettings
    from portals.models import Portal

    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS,
        defaults={"value": {"custom_portals": True, "quick_forms": True}},
    )
    form = _load(LIBRARY_V1)
    user, client = _admin_client()
    folder = Folder.objects.create(
        name="qf-disabled", parent_folder=Folder.get_root_folder()
    )
    portal = Portal.objects.create(
        name="p",
        folder=folder,
        status=Portal.Status.PUBLISHED,
        content={
            "sections": [
                {
                    "items": [
                        {
                            "id": "tile",
                            "kind": "quickForm",
                            "title": "Ask",
                            "target": {
                                "quick_form": str(form.id),
                                "folder": str(folder.id),
                            },
                        }
                    ]
                }
            ]
        },
    )

    def launch():
        return client.post(
            f"/api/portals/{portal.id}/launch-quick-form/",
            {"item": "tile"},
            format="json",
        )

    def create():
        return client.post(
            "/api/quick-form-responses/",
            {"name": "direct", "quick_form": str(form.id), "folder": str(folder.id)},
            format="json",
        )

    assert launch().status_code == 200
    draft = QuickFormResponse.objects.get(folder=folder)
    clone_url = f"/api/my-requests/{draft.id}/clone/"

    QuickForm.objects.filter(pk=form.pk).update(enabled=False)
    form.refresh_from_db()
    # The draft already open is handed back, not refused.
    assert launch().json()["resumed"] is True
    res = client.patch(
        f"/api/quick-form-responses/{draft.id}/", {"name": "renamed"}, format="json"
    )
    assert res.status_code == 200, res.json()
    assert client.post(clone_url).json() == {"error": "quickFormDisabled"}
    assert create().json() == {"error": "quickFormDisabled"}
    helper = {"quick_form": form, "folder": folder}
    assert start_quick_form_response(user, **helper) == (draft, True)
    draft.respondents.clear()
    with pytest.raises(ValidationError):
        start_quick_form_response(user, **helper)
    res = launch()
    assert res.status_code == 400
    assert res.json() == {"error": "quickFormDisabled"}
    assert QuickFormResponse.objects.filter(folder=folder).count() == 1

    QuickForm.objects.filter(pk=form.pk).update(enabled=True)
    draft.respondents.add(Actor.objects.get(user=user, entity__isnull=True))
    assert client.post(clone_url).status_code == 201
    assert create().status_code == 201


@pytest.mark.django_db
def test_forms_not_loaded_yet_are_offered_to_who_may_load_them(app_config):
    path = (
        Path(__file__).parents[2] / "library/libraries/quick-form-vendor-tiering.yaml"
    )
    StoredLibrary.store_library_file(path)
    stored = StoredLibrary.objects.get(urn="urn:intuitem:risk:library:vendor-tiering")
    _, admin = _admin_client()
    domain = Folder.objects.create(name="d", parent_folder=Folder.get_root_folder())
    _, analyst = _role_client("no-load@test.local", "BI-RL-ANA", domain)

    def offered(client):
        res = client.get("/api/quick-forms/available/")
        assert res.status_code == 200, res.content
        return {form["library"]: form for form in res.json()}

    form = offered(admin)[str(stored.id)]
    assert form["guide"]["use_when"].startswith("You need to know")
    assert form["guide"]["effects"][0]["text"] == "effectEntityTier"
    assert len(form["pages"]) == 3 and all(p["questions"] for p in form["pages"])
    assert offered(analyst) == {}

    # Storing a library checks none of its forms: a broken one hides only itself.
    before = offered(admin).keys()
    for i, broken in enumerate(
        [
            {"name": "x", "pages": [{"name": "p", "questions": [{"text": "a"}]}]},
            {"name": "x", "pages": ["p"]},
            "x",
        ]
    ):
        other = StoredLibrary.objects.create(
            name="broken",
            urn=f"urn:test:risk:library:broken-{i}",
            version=1,
            content={"quick_forms": [broken]},
            hash_checksum=str(i),
            folder=Folder.get_root_folder(),
        )
        res = admin.get(f"/api/stored-libraries/{other.id}/")
        assert res.status_code == 200 and res.json()["quick_forms"] == []
    assert offered(admin).keys() == before

    url = f"/api/stored-libraries/{stored.id}/"
    french = admin.get(url, HTTP_ACCEPT_LANGUAGE="fr").json()["quick_forms"][0]
    assert french["guide"]["use_when"].startswith("Vous devez")
    assert french["pages"][0]["questions"] != form["pages"][0]["questions"]

    assert admin.post(f"{url}import/").status_code == 200
    assert str(stored.id) not in offered(admin)


def _tier_form(name, folder, target="entity.tier", **fields):
    return QuickForm.objects.create(
        name=name,
        ref_id=name,
        urn=f"urn:test:risk:quick_form:{name}",
        folder=folder,
        on_accept=[{"target": target, "config": {}}] if target else [],
        **fields,
    )


@pytest.mark.django_db
def test_every_effect_is_worded(app_config):
    """A target added without its sentence would show a raw key to respondents."""
    from core.quick_form_targets import TARGETS

    messages = Path(__file__).parents[3] / "frontend" / "messages"
    config = {"name_question": "x"}
    keys = {
        key
        for target in TARGETS.values()
        for effect in target.effects(config)
        for key in effect.values()
    }
    assert len(TARGETS) >= 8 and "" not in keys
    for locale in ("en", "fr"):
        known = json.loads((messages / f"{locale}.json").read_text())
        # Labels may come from the shared vocabulary, in any of its spellings.
        assert not {key for key in keys if key.startswith("effect")} - known.keys()


def test_shipped_forms_say_when_to_use_them_in_every_language_they_speak():
    libraries = Path(__file__).parents[2] / "library" / "libraries"
    paths = list(libraries.glob("quick-form-*.yaml"))
    assert len(paths) >= 8
    for path in paths:
        for form in yaml.safe_load(path.read_text())["objects"]["quick_forms"]:
            assert form["use_when"], path.name
            for locale, translation in form["translations"].items():
                assert translation.get("use_when"), (path.name, locale)


@pytest.mark.django_db
def test_guide_tells_what_a_form_is_for(app_config):
    _, client = _admin_client()
    root = Folder.get_root_folder()
    form = _tier_form(
        "one", root, use_when="Now", translations={"fr": {"use_when": "Ici"}}
    )
    _tier_form("two", root, use_when="Later")
    form.on_accept *= 2
    form.translations["de"] = {"description": "Lesbar"}
    form.save()
    _tier_form("other", root, target="solution.tier")
    _tier_form("off", root, enabled=False)
    plain = _tier_form("plain", root, target=None)

    url = f"/api/quick-forms/{form.id}/"
    guide = client.get(url).json()["guide"]
    assert guide["use_when"] == "Now"
    assert guide["effects"] == [{"label": "tier", "text": "effectEntityTier"}]
    assert [(f["name"], f["use_when"]) for f in guide["similar"]] == [("two", "Later")]
    french = client.get(url, HTTP_ACCEPT_LANGUAGE="fr").json()
    assert french["use_when"] == french["guide"]["use_when"] == "Ici"
    # A description they can read beats a sentence they cannot.
    german = client.get(url, HTTP_ACCEPT_LANGUAGE="de").json()
    assert (german["use_when"], german["description"]) == ("", "Lesbar")

    guide = client.get(f"/api/quick-forms/{plain.id}/").json()["guide"]
    assert (guide["effects"], guide["similar"]) == ([], [])
    listed = client.get("/api/quick-forms/").json()["results"]
    assert all("similar" not in row["guide"] for row in listed)


@pytest.mark.django_db
def test_guide_does_not_reveal_a_form_out_of_sight(app_config):
    mine, theirs = (
        Folder.objects.create(name=name, parent_folder=Folder.get_root_folder())
        for name in ("mine", "theirs")
    )
    form, hidden = _tier_form("seen", mine), _tier_form("secret", theirs)
    user, client = _role_client("guide@test.local", "BI-RL-ANA", mine)
    seen = client.get(f"/api/quick-forms/{form.id}/").json()
    assert seen["guide"]["similar"] == []
    # Someone answering a form they may not view is not pointed to others either.
    _tier_form("twin", mine)
    assert [f["name"] for f in form_guide(form, user)["similar"]] == ["twin"]
    assert form_guide(hidden, user)["similar"] == []


@pytest.mark.django_db
def test_portal_tile_says_when_to_use_its_form(app_config):
    from global_settings.models import GlobalSettings
    from portals.models import Portal

    GlobalSettings.objects.update_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS,
        defaults={"value": {"custom_portals": True, "quick_forms": True}},
    )
    domain, other = (
        Folder.objects.create(name=name, parent_folder=Folder.get_root_folder())
        for name in ("tiles", "elsewhere")
    )
    user, client = _role_client("tiles@test.local", "BI-RL-ANA", domain)
    form = _tier_form("tile-form", domain, use_when="You need it")
    bare = _tier_form("tile-bare", domain, description="**About** [it](x)")
    hidden = _tier_form("tile-hidden", other, use_when="Secret")
    group = UserGroup.objects.create(name="not theirs", folder=other)
    filed = QuickFormPublication.objects.create(
        name="open", quick_form=hidden, folder=domain, submission_folder=domain
    )
    closed = QuickFormPublication.objects.create(
        name="closed", quick_form=hidden, folder=domain, submission_folder=domain
    )
    closed.audience_groups.add(group)

    def tile(target, **fields):
        return {"kind": "quickForm", "title": "T", "target": target, **fields}

    portal = Portal.objects.create(
        name="p",
        folder=domain,
        status=Portal.Status.PUBLISHED,
        content={
            "sections": [
                {
                    "items": [
                        tile({"quick_form": str(form.id)}),
                        tile({"quick_form": str(form.id)}, description="Written here"),
                        tile({"quick_form": str(bare.id)}),
                        tile({"quick_form": str(hidden.id)}),
                        tile({"publication": str(filed.id)}),
                        tile({"publication": str(closed.id)}),
                        tile({"quick_form": "not-an-id"}),
                    ]
                }
            ]
        },
    )
    res = client.get(f"/api/portals/{portal.id}/content/")
    assert res.status_code == 200, res.content
    items = res.json()["sections"][0]["items"]
    assert [item.get("description") for item in items] == [
        "You need it",
        "Written here",
        "About it",
        None,
        "Secret",
        None,
        None,
    ]


WEIGHTED_SUM_LIBRARY = """
urn: urn:test:risk:library:qf-weighted-sum
locale: en
ref_id: qf-weighted-sum
name: Quick form weighted sum
description: Weighted SUM scoring
copyright: Test
version: 1
publication_date: 2026-09-18
provider: test-provider
packager: test
objects:
  quick_forms:
    - urn: urn:test:risk:quick_form:weighted-sum
      ref_id: weighted-sum
      name: Weighted sum
      description: Two 0/50 questions weighing 3 and 1
      scores_definition:
        min: 0
        max: 100
        aggregation: sum
      pages:
        - urn: urn:test:risk:qf_page:weighted-sum:only
          ref_id: only
          name: Only page
          order: 1
          questions:
            urn:test:risk:qf_page:weighted-sum:only:question:heavy:
              type: unique_choice
              text: Heavy
              order: 1
              weight: 3
              choices:
                - urn: urn:test:risk:qf_page:weighted-sum:only:question:heavy:choice:good
                  value: good
                  add_score: 50
                - urn: urn:test:risk:qf_page:weighted-sum:only:question:heavy:choice:bad
                  value: bad
                  add_score: 0
            urn:test:risk:qf_page:weighted-sum:only:question:light:
              type: unique_choice
              text: Light
              order: 2
              weight: 1
              choices:
                - urn: urn:test:risk:qf_page:weighted-sum:only:question:light:choice:good
                  value: good
                  add_score: 50
                - urn: urn:test:risk:qf_page:weighted-sum:only:question:light:choice:bad
                  value: bad
                  add_score: 0
"""


@pytest.mark.django_db
@pytest.mark.parametrize(
    "heavy,light,expected",
    [
        ("good", "bad", 75),
        ("bad", "good", 25),
        ("good", "good", 100),
        ("bad", "bad", 0),
    ],
)
def test_weighted_sum_scores_like_an_audit(app_config, heavy, light, expected):
    """Question weights mean the same thing in a quick form as in a requirement
    assessment: the weighted total is projected onto the unweighted 0-100 scale,
    on the live path and in the editor preview alike."""
    from core.cel_service import evaluate_quick_form, evaluate_quick_form_document
    from core.utils import apply_answers_dict

    stored, error = StoredLibrary.store_library_content(
        WEIGHTED_SUM_LIBRARY.encode("utf-8")
    )
    assert error is None, error
    assert stored.load() is None
    form = QuickForm.objects.get(urn="urn:test:risk:quick_form:weighted-sum")
    folder = Folder.objects.create(
        name="qf-wsum", parent_folder=Folder.get_root_folder()
    )
    response = QuickFormResponse.objects.create(
        name="weighted", quick_form=form, folder=folder
    )
    base = "urn:test:risk:qf_page:weighted-sum:only:question"
    answers = {
        f"{base}:heavy": f"{base}:heavy:choice:{heavy}",
        f"{base}:light": f"{base}:light:choice:{light}",
    }
    questions = {q.urn: q for q in Question.objects.filter(page__quick_form=form)}
    apply_answers_dict("response", response, questions, answers)

    live = evaluate_quick_form(response, persist=False)
    preview = evaluate_quick_form_document(
        {
            "urn": form.urn,
            "scores_definition": form.scores_definition,
            "pages": [
                {
                    "urn": p.urn,
                    "ref_id": p.ref_id,
                    "name": p.name,
                    "order": p.order,
                    "questions": p.get_questions_translated() or {},
                }
                for p in form.pages.all().order_by("order")
            ],
        },
        answers,
    )
    for result in (live, preview):
        assert result["score"] == expected
        # Every sum the rules can read sits on the same scale as the score.
        context = result["context"]
        assert context["response"]["score_sum"] == expected
        assert context["response"]["score_max"] == 100
        assert context["pages"]["only"]["score"] == expected
        assert context["pages"]["only"]["score_max"] == 100


@pytest.mark.django_db
def test_weighted_sum_counts_a_skipped_optional_question_as_zero(app_config):
    """On the live path too, skipping an optional heavy question scores like
    answering its lowest choice instead of inflating the answered ones' share."""
    from core.cel_service import evaluate_quick_form
    from core.utils import apply_answers_dict

    library = WEIGHTED_SUM_LIBRARY.replace(
        "weight: 3\n", "weight: 3\n              required: false\n"
    )
    stored, error = StoredLibrary.store_library_content(library.encode("utf-8"))
    assert error is None, error
    assert stored.load() is None
    form = QuickForm.objects.get(urn="urn:test:risk:quick_form:weighted-sum")
    folder = Folder.objects.create(
        name="qf-wsum-skip", parent_folder=Folder.get_root_folder()
    )
    response = QuickFormResponse.objects.create(
        name="weighted", quick_form=form, folder=folder
    )
    base = "urn:test:risk:qf_page:weighted-sum:only:question"
    questions = {q.urn: q for q in Question.objects.filter(page__quick_form=form)}
    assert questions[f"{base}:heavy"].required is False
    apply_answers_dict(
        "response", response, questions, {f"{base}:light": f"{base}:light:choice:good"}
    )

    assert evaluate_quick_form(response, persist=False)["score"] == 25


def _preview_form(questions):
    """A one-page quick form document, scored 0-100 as a weighted sum."""
    base = "urn:test:risk:qf_page:preview:only"
    return {
        "urn": "urn:test:risk:quick_form:preview",
        "scores_definition": {"min": 0, "max": 100, "aggregation": "sum"},
        "pages": [
            {
                "urn": base,
                "ref_id": "only",
                "name": "Only page",
                "order": 1,
                "questions": {
                    f"{base}:question:{key}": {
                        "type": "unique_choice",
                        "text": key,
                        "order": order,
                        **{k: v for k, v in extra.items() if k != "scores"},
                        "choices": [
                            {
                                "urn": f"{base}:question:{key}:choice:{value}",
                                "value": value,
                                "add_score": score,
                            }
                            for value, score in zip(
                                ("good", "bad"), extra.get("scores", (50, 0))
                            )
                        ],
                    }
                    for order, (key, extra) in enumerate(questions.items(), start=1)
                },
            }
        ],
    }


def _preview_score(questions, answers):
    from core.cel_service import evaluate_quick_form_document

    base = "urn:test:risk:qf_page:preview:only:question"
    return evaluate_quick_form_document(
        _preview_form(questions),
        {
            f"{base}:{key}": f"{base}:{key}:choice:{value}"
            for key, value in answers.items()
        },
    )["score"]


def test_preview_keeps_an_explicit_zero_weight():
    """Weight 0 means the question does not count, and must not default to 1."""
    questions = {"ignored": {"weight": 0}, "counted": {"weight": 1}}
    assert _preview_score(questions, {"ignored": "good", "counted": "bad"}) == 0
    assert _preview_score(questions, {"ignored": "bad", "counted": "good"}) == 100


def test_preview_keeps_a_skipped_optional_question_neutral():
    """An optional question can contribute 0, so 0 belongs to its reachable range
    even when none of its choices scores it."""
    questions = {
        "counted": {"weight": 1},
        "optional": {"weight": 3, "required": False, "scores": (-10, -20)},
    }
    assert _preview_score(questions, {"counted": "good"}) == 50


def test_preview_scores_a_form_whose_weights_are_all_zero():
    """Weights all at 0 leave score_max at 0, but the live response still stores
    a score once complete: the preview must not fall back to None."""
    questions = {"first": {"weight": 0}, "second": {"weight": 0}}
    assert _preview_score(questions, {"first": "good", "second": "good"}) == 0
    assert _preview_score(questions, {"first": "good"}) is None


def _preview(form, answers):
    from core.cel_service import evaluate_quick_form_document

    base = "urn:test:risk:qf_page:preview:only:question"
    return evaluate_quick_form_document(
        form,
        {
            f"{base}:{key}": f"{base}:{key}:choice:{value}"
            for key, value in answers.items()
        },
    )


def test_preview_page_sums_project_like_the_form_sum():
    """A one-page form scores the same summing its questions or its pages: the
    page sum is projected too, instead of saturating at the form maximum."""
    questions = {"heavy": {"weight": 3}, "light": {"weight": 1}}
    answers = {"heavy": "good", "light": "bad"}
    form = _preview_form(questions)
    form["scores_definition"]["aggregation"] = "pages_sum"
    assert _preview_score(questions, answers) == 75
    assert _preview(form, answers)["score"] == 75


def test_preview_rule_compares_score_with_score_max():
    """A rule reading `response.score` against `response.score_max` sees both on
    the projected scale."""
    form = _preview_form({"heavy": {"weight": 3}, "light": {"weight": 1}})
    form["outcomes_definition"] = [
        {
            "ref_id": "three_quarters",
            "expression": "response.score >= response.score_max * 0.75",
        }
    ]
    fired = _preview(form, {"heavy": "good", "light": "bad"})
    missed = _preview(form, {"heavy": "bad", "light": "good"})
    assert "three_quarters" in fired["computed_outcome"]
    assert "three_quarters" not in missed["computed_outcome"]


def test_preview_counts_an_unanswered_optional_question_as_zero():
    """A skipped optional question scores like its lowest choice, as it does
    unweighted: skipping a heavy question must not beat answering it."""
    questions = {
        "optional": {"weight": 3, "required": False},
        "answered": {"weight": 1},
    }
    skipped = _preview_score(questions, {"answered": "good"})
    assert skipped == _preview_score(questions, {"answered": "good", "optional": "bad"})
    assert skipped == 25


@pytest.mark.django_db
def test_the_fill_preview_offers_scale_levels_and_ratings(app_config):
    from pathlib import Path

    import yaml

    _user, client = _admin_client()
    res = client.post(
        "/api/library-drafts/",
        {
            "name": "DPIA draft",
            "ref_id": "dpia-draft",
            "packager": "acme",
            "locale": "en",
            "folder": str(Folder.get_root_folder().id),
        },
        format="json",
    )
    assert res.status_code == 201, res.json()
    source = Path(__file__).resolve().parents[2] / (
        "library/libraries/quick-form-dpia.yaml"
    )
    dpia = yaml.safe_load(source.read_text())["objects"]["quick_forms"][0]
    LibraryDraft.objects.filter(id=res.json()["id"]).update(
        content={"quick_forms": [dpia]}
    )
    page = "urn:intuitem:risk:qf_page:dpia:illegitimate_access"
    preview = client.post(
        f"/api/library-drafts/{res.json()['id']}/quick-form-fill-preview/",
        {
            "answers": {
                f"{page}:question:severity": f"{page}:question:severity:choice:maximum",
                f"{page}:question:likelihood": f"{page}:question:likelihood:choice:limited",
            }
        },
        format="json",
    )
    assert preview.status_code == 200, preview.json()
    body = preview.json()
    (risk_page,) = [p for p in body["pages"] if p["urn"] == page]
    severity = risk_page["questions"][f"{page}:question:severity"]
    assert [c["urn"].rsplit(":", 1)[-1] for c in severity["choices"]] == [
        "negligible",
        "limited",
        "significant",
        "maximum",
    ]
    (rating,) = body["ratings"]
    assert [p["level"] for p in rating["points"]] == ["unacceptable"]


@pytest.mark.django_db
def test_the_draft_preview_uses_the_mode_respondents_will_get(app_config):
    form = _load(LIBRARY_V1)
    settings, _ = GlobalSettings.objects.get_or_create(name="general")
    settings.value = {"quick_form_answering_mode": "modern"}
    settings.save()

    _user, client = _admin_client()
    draft = LibraryDraft.objects.create(
        name="d", ref_id="d", folder=Folder.get_root_folder()
    )

    def mode(urn):
        draft.content = {"quick_forms": [{"urn": urn, "ref_id": "f", "name": "f"}]}
        draft.save()
        res = client.post(
            f"/api/library-drafts/{draft.id}/quick-form-fill-preview/",
            {"answers": {}},
            format="json",
        )
        assert res.status_code == 200, res.json()
        return res.json()["answering_mode"]

    assert mode("urn:acme:risk:quick_form:unpublished") == "modern"
    assert mode(form.urn) == "modern"
    QuickForm.objects.filter(id=form.id).update(answering_mode="classic")
    assert mode(form.urn) == "classic"


@pytest.mark.django_db
def test_question_help_text_is_translated(app_config):
    from django.utils import translation

    from core.models import _translate_questions

    _load(LIBRARY_V1)
    Question.objects.filter(urn=Q_SENSITIVE).update(
        annotation="Health, biometrics, beliefs",
        translations={"de": {"text": "Sensible Daten?", "annotation": "Gesundheit"}},
    )
    page = QuickFormPage.objects.get(urn=PAGE1)
    with translation.override("de"):
        de = _translate_questions(page)
    assert de[Q_SENSITIVE]["annotation"] == "Gesundheit"
    with translation.override("en"):
        en = _translate_questions(page)
    assert en[Q_SENSITIVE]["annotation"] == "Health, biometrics, beliefs"
    # sync copies the text into an empty annotation; it must not come back as help
    assert "annotation" not in en[Q_HEADCOUNT]


LIBRARY_WITHOUT_HEADCOUNT = LIBRARY_V1.replace("version: 1", "version: 2").replace(
    f"""            {Q_HEADCOUNT}:
              type: number
              text: How many data subjects?
""",
    "",
)
assert Q_HEADCOUNT not in LIBRARY_WITHOUT_HEADCOUNT

LIBRARY_WITHOUT_DETAILS = (
    LIBRARY_V1.replace("version: 1", "version: 2")
    .replace(
        """        - ref_id: large_scale
          label: Large scale processing
          expression: '"details:question:scale:choice:2" in answers["details:question:scale"].selected_choices'
""",
        "",
    )
    .split(f"        - urn: {PAGE2}")[0]
)
assert PAGE2 not in LIBRARY_WITHOUT_DETAILS


def _draft_with_headcount(form: QuickForm) -> QuickFormResponse:
    """A draft that answered the required headcount question."""
    response = QuickFormResponse.objects.create(
        name="Test draft", quick_form=form, folder=Folder.get_root_folder()
    )
    response.seed_answers()
    answer = response.answers.get(question__urn=Q_HEADCOUNT)
    answer.value = 42
    answer.save()
    return response


def _content_pages(response: QuickFormResponse) -> list[dict]:
    from core.views import quick_form_response_content

    return quick_form_response_content(response).data["pages"]


def _content_question_urns(response: QuickFormResponse) -> set[str]:
    return {urn for page in _content_pages(response) for urn in page["questions"]}


def _new_response(
    form: QuickForm, status: str = QuickFormResponse.Status.DRAFT
) -> QuickFormResponse:
    response = QuickFormResponse.objects.create(
        name="New", quick_form=form, folder=Folder.get_root_folder(), status=status
    )
    response.seed_answers()
    return response


@pytest.mark.django_db
class TestRemovedQuestions:
    """A question dropped from the library while a response answered it."""

    def test_the_dropped_question_is_marked_removed(self, app_config: None) -> None:
        _draft_with_headcount(_load(LIBRARY_V1))

        _load(LIBRARY_WITHOUT_HEADCOUNT)

        assert Question.objects.get(urn=Q_HEADCOUNT).is_removed
        assert not Question.objects.get(urn=Q_SENSITIVE).is_removed

    def test_a_new_response_no_longer_asks_it(self, app_config: None) -> None:
        from core.cel_service import evaluate_quick_form

        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        fresh = QuickFormResponse.objects.create(
            name="New", quick_form=form, folder=Folder.get_root_folder()
        )
        fresh.seed_answers()

        assert not fresh.answers.filter(question__urn=Q_HEADCOUNT).exists()
        assert Q_HEADCOUNT not in _content_question_urns(fresh)
        assert (
            Q_HEADCOUNT
            not in evaluate_quick_form(fresh, persist=False)["missing_required"]
        )

    def test_the_response_that_answered_keeps_it(self, app_config: None) -> None:
        response = _draft_with_headcount(_load(LIBRARY_V1))

        _load(LIBRARY_WITHOUT_HEADCOUNT)

        assert Q_HEADCOUNT in _content_question_urns(response)
        assert response.answers.get(question__urn=Q_HEADCOUNT).value == 42

    def test_the_published_preview_no_longer_shows_it(self, app_config: None) -> None:
        from core.quick_form_preview import loaded_form_document

        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)

        document = loaded_form_document(form)

        assert Q_HEADCOUNT not in {
            urn for page in document["pages"] for urn in page["questions"]
        }

    def test_adding_it_back_restores_it(self, app_config: None) -> None:
        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)

        _load(LIBRARY_V1.replace("version: 1", "version: 3"))

        assert not Question.objects.get(urn=Q_HEADCOUNT).is_removed

    def test_a_cleared_removed_required_answer_does_not_block_submission(
        self, app_config: None
    ) -> None:
        # A removed question must not count as missing, or the draft can't submit.
        from core.cel_service import evaluate_quick_form

        response = _draft_with_headcount(_load(LIBRARY_V1))
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        answer = response.answers.get(question__urn=Q_HEADCOUNT)
        answer.value = None
        answer.save()

        result = evaluate_quick_form(response, persist=False)

        assert Q_HEADCOUNT not in result["missing_required"]

    def test_a_decided_response_keeps_its_blank_removed_question(
        self, app_config: None
    ) -> None:
        from core.cel_service import evaluate_quick_form

        form = _load(LIBRARY_V1)
        submitted = _new_response(form, QuickFormResponse.Status.SUBMITTED)
        before = evaluate_quick_form(submitted, persist=False)["progress"]

        _load(LIBRARY_WITHOUT_HEADCOUNT)

        assert Question.objects.get(urn=Q_HEADCOUNT).is_removed
        assert Q_HEADCOUNT in _content_question_urns(submitted)
        assert evaluate_quick_form(submitted, persist=False)["progress"] == before

    def test_a_later_publish_gives_no_row_to_a_newer_draft(
        self, app_config: None
    ) -> None:
        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        fresh = _new_response(form)

        _load(LIBRARY_WITHOUT_HEADCOUNT.replace("version: 2", "version: 3"))

        assert not fresh.answers.filter(question__urn=Q_HEADCOUNT).exists()

    def test_a_dropped_page_is_marked_removed(self, app_config: None) -> None:
        form = _load(LIBRARY_V1)
        draft = _new_response(form)
        answer = draft.answers.get(question__urn=Q_SCALE)
        answer.selected_choices.set(
            [Question.objects.get(urn=Q_SCALE).choices.get(urn=C_SMALL)]
        )

        _load(LIBRARY_WITHOUT_DETAILS)

        assert QuickFormPage.objects.get(urn=PAGE2).is_removed
        assert Question.objects.get(urn=Q_SCALE).is_removed
        assert PAGE2 not in {
            page["urn"] for page in _content_pages(_new_response(form))
        }
        assert PAGE2 in {page["urn"] for page in _content_pages(draft)}

    def test_list_progress_counts_what_each_response_shows(
        self, app_config: None
    ) -> None:
        from core.serializers import QuickFormResponseReadSerializer
        from core.views import my_request_row

        form = _load(LIBRARY_V1)
        draft = _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        fresh = _new_response(form)

        for row in (
            QuickFormResponseReadSerializer(fresh).data["progress"],
            my_request_row(fresh)["progress"],
        ):
            assert row == {"answered_count": 0, "total_count": 3}
        for row in (
            QuickFormResponseReadSerializer(draft).data["progress"],
            my_request_row(draft)["progress"],
        ):
            assert row == {"answered_count": 1, "total_count": 4}

    def test_publish_preview_does_not_report_it_removed_again(
        self, app_config: None
    ) -> None:
        import yaml

        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        _user, client = _admin_client()
        draft = LibraryDraft.objects.create(
            name="DPIA screening",
            ref_id="dpia-screening",
            packager="test",
            folder=Folder.get_root_folder(),
            content=yaml.safe_load(LIBRARY_WITHOUT_HEADCOUNT)["objects"],
        )

        res = client.post(
            f"/api/library-drafts/{draft.id}/quick-form-editor-preview/",
            {"quick_form_urn": FORM_URN},
            format="json",
        )

        assert res.status_code == 200, res.json()
        assert res.json()["removed"]["questions"] == 0

    def test_a_response_created_after_the_removal_stays_without_it(
        self, app_config: None
    ) -> None:
        from core.cel_service import evaluate_quick_form

        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        fresh = _new_response(form)

        fresh.status = QuickFormResponse.Status.SUBMITTED
        fresh.save()

        assert Q_HEADCOUNT not in _content_question_urns(fresh)
        assert (
            Q_HEADCOUNT
            not in evaluate_quick_form(fresh, persist=False)["missing_required"]
        )
        assert fresh.list_progress()["total_count"] == 3

    def test_a_blank_draft_row_does_not_bring_it_back(self, app_config: None) -> None:
        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        blank = _new_response(form)

        _load(LIBRARY_WITHOUT_HEADCOUNT)
        blank.status = QuickFormResponse.Status.SUBMITTED
        blank.save()

        assert not blank.answers.filter(question__urn=Q_HEADCOUNT).exists()
        assert Q_HEADCOUNT not in _content_question_urns(blank)

    def test_an_attachment_counts_as_an_answer(self, app_config: None) -> None:
        from django.core.files.base import ContentFile

        from core.models import AnswerAttachment

        form = _load(LIBRARY_V1)
        draft = _new_response(form)
        answer = draft.answers.get(question__urn=Q_HEADCOUNT)
        AnswerAttachment.objects.create(
            answer=answer,
            file=ContentFile(b"proof", name="proof.txt"),
            filename="proof.txt",
            folder=draft.folder,
        )

        _load(LIBRARY_WITHOUT_HEADCOUNT)

        assert draft.list_progress() == {"answered_count": 1, "total_count": 4}

    def test_a_dropped_page_leaves_the_rule_context(self, app_config: None) -> None:
        from core.cel_service import evaluate_quick_form

        form = _load(LIBRARY_V1)
        draft = _new_response(form)
        draft.answers.get(question__urn=Q_SCALE).selected_choices.set(
            [Question.objects.get(urn=Q_SCALE).choices.get(urn=C_SMALL)]
        )
        _load(LIBRARY_WITHOUT_DETAILS)

        context = evaluate_quick_form(_new_response(form), persist=False)["context"]

        assert "details" not in context["pages"]
        assert (
            "details" in evaluate_quick_form(draft, persist=False)["context"]["pages"]
        )

    def test_a_removed_question_takes_no_first_answer(self, app_config: None) -> None:
        from core.answer_attachments import answer_for_upload
        from core.serializers import QuickFormResponseWriteSerializer

        form = _load(LIBRARY_V1)
        draft = _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        fresh = _new_response(form)

        QuickFormResponseWriteSerializer()._apply_answers(fresh, {Q_HEADCOUNT: 7})

        assert not fresh.answers.filter(question__urn=Q_HEADCOUNT).exists()
        assert answer_for_upload(fresh, Q_HEADCOUNT) is None
        assert answer_for_upload(draft, Q_HEADCOUNT) is not None

    def test_submitting_a_new_response_does_not_bring_it_back(
        self, app_config: None
    ) -> None:
        _, client = _admin_client()
        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        res = client.post(
            "/api/quick-form-responses/",
            {
                "name": "After removal",
                "quick_form": str(form.id),
                "folder": str(Folder.get_root_folder().id),
            },
            format="json",
        )
        assert res.status_code == 201, res.json()
        url = f"/api/quick-form-responses/{res.json()['id']}/"
        res = client.patch(url, {"answers": {Q_SENSITIVE: False}}, format="json")
        assert res.status_code == 200, res.json()

        res = client.post(f"{url}set-status/", {"status": "submitted"}, format="json")
        assert res.status_code == 200, res.json()

        content = client.get(f"{url}content/").json()
        assert content["status"] == QuickFormResponse.Status.SUBMITTED
        shown = {urn for page in content["pages"] for urn in page["questions"]}
        assert Q_HEADCOUNT not in shown
        assert content["progress"]["total_count"] == 2

    def test_the_api_takes_no_first_answer_on_it(self, app_config: None) -> None:
        user, client = _admin_client()
        form = _load(LIBRARY_V1)
        _draft_with_headcount(form)
        _load(LIBRARY_WITHOUT_HEADCOUNT)
        fresh = _new_response(form)
        fresh.submitted_by = user
        fresh.save()

        res = client.post(
            "/api/answers/",
            {
                "response": str(fresh.id),
                "question": str(Question.objects.get(urn=Q_HEADCOUNT).id),
                "value": 7,
                "folder": str(fresh.folder_id),
            },
            format="json",
        )

        assert res.status_code == 400, res.json()
        assert not fresh.answers.filter(question__urn=Q_HEADCOUNT).exists()


@pytest.mark.django_db
def test_report_exports_an_escaped_docx_and_is_logged(app_config):
    import io
    import zipfile

    from auditlog.models import LogEntry

    from iam.signals import EXPORT_ACTION

    _admin, client = _admin_client()
    form = _load(LIBRARY_V1)
    # Jinja and OOXML payloads in user text must come out as literal text.
    evil = '{{ 7*7 }}</w:t></w:r><w:fldSimple w:instr="DDEAUTO cmd"/>'
    response = QuickFormResponse.objects.create(
        name=evil, quick_form=form, folder=Folder.get_root_folder()
    )

    res = client.get(f"/api/quick-form-responses/{response.id}/report/")
    assert res.status_code == 200
    assert res["Content-Disposition"].startswith("attachment;")
    xml = zipfile.ZipFile(io.BytesIO(res.content)).read("word/document.xml").decode()
    assert "{{ 7*7 }}&lt;/w:t&gt;" in xml
    assert "<w:fldSimple" not in xml

    entry = LogEntry.objects.get(action=EXPORT_ACTION)
    assert entry.object_pk == str(response.id)

    folder = Folder.objects.create(
        name="qf-elsewhere", parent_folder=Folder.get_root_folder()
    )
    _outsider, outsider = _role_client("qf-outsider@test.local", "BI-RL-ANA", folder)
    assert (
        outsider.get(f"/api/quick-form-responses/{response.id}/report/").status_code
        == 404
    )


@pytest.mark.django_db
def test_the_word_export_hides_a_question_whose_parent_is_on_a_hidden_page(app_config):
    from core.quick_form_report import quick_form_response_context

    middle = "urn:test:risk:qf_page:dpia-screening:middle"
    parent = f"{middle}:question:parent"

    def on(question):
        return f"{{question: '{question}', answers: [true], condition: any}}"

    library = LIBRARY_V1.replace(
        f"        - urn: {PAGE2}\n",
        f"""        - urn: {middle}
          ref_id: middle
          name: Middle
          visibility_expression: 'answers["profile:question:sensitive_data"].value == true'
          questions:
            {parent}:
              type: boolean
              text: Parent
              depends_on: {on(Q_SENSITIVE)}
        - urn: urn:test:risk:qf_page:dpia-screening:last
          ref_id: last
          name: Last
          questions:
            urn:test:risk:qf_page:dpia-screening:last:question:child:
              type: text
              text: Child
              depends_on: {on(parent)}
        - urn: {PAGE2}
""",
    )
    response = QuickFormResponse.objects.create(
        name="r", quick_form=_load(library), folder=Folder.get_root_folder()
    )
    _user, client = _admin_client()

    def exported(sensitive):
        res = client.patch(
            f"/api/quick-form-responses/{response.id}/",
            {"answers": {Q_SENSITIVE: sensitive, parent: True}},
            format="json",
        )
        assert res.status_code == 200, res.json()
        response.refresh_from_db()
        pages = quick_form_response_context(response)["pages"]
        return [row["question"] for page in pages for row in page["rows"]]

    assert "Child" in exported(True)
    assert "Child" not in exported(False)


def _last_run_workflow(
    folder, *, version_number=1, name=None, applies_to_model="quick_form_response"
):
    from automation.workflows.models import Workflow, WorkflowNode, WorkflowVersion

    workflow = Workflow.objects.create(name=name or f"wf-{uuid.uuid4()}", folder=folder)
    version = WorkflowVersion.objects.create(
        workflow=workflow,
        version_number=version_number,
        status=WorkflowVersion.Status.PUBLISHED,
    )
    WorkflowNode.objects.create(
        version=version,
        type=WorkflowNode.Type.TRIGGER,
        trigger_config={
            "type": "manual",
            "applies_to": {"model": applies_to_model},
        },
    )
    return workflow, version


def _last_run_response(form, folder, requester):
    return QuickFormResponse.objects.create(
        name=f"req-{uuid.uuid4()}",
        quick_form=form,
        folder=folder,
        status=QuickFormResponse.Status.SUBMITTED,
        submitted_by=requester,
    )


def _last_run_instance(
    version,
    response,
    user,
    *,
    trigger="manual",
    created_at=None,
    status="completed",
    entry_node=None,
):
    from automation.workflows.models import WorkflowInstance

    entry_node = entry_node or version.nodes.get()
    instance = WorkflowInstance.objects.create(
        workflow=version.workflow,
        version=version,
        trigger=trigger,
        initiated_by=user,
        payload={
            "model": "quick_form_response",
            "id": str(response.id),
            "entry_ref": entry_node.ref,
        },
        status=status,
    )
    if created_at is not None:
        WorkflowInstance.objects.filter(pk=instance.pk).update(created_at=created_at)
        instance.refresh_from_db()
    return instance


def _last_run_offers(response, folder, **kwargs):
    from automation.workflows.supervised import suggested_actions

    return suggested_actions(response, "quick_form_response", [folder.id], **kwargs)


@pytest.mark.django_db
def test_suggested_action_last_run_is_none_when_never_run(app_config):
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    _last_run_workflow(folder)

    offered = _last_run_offers(response, folder, include_last_run=True)

    assert len(offered) == 1
    assert "last_run" in offered[0]
    assert offered[0]["last_run"] is None


@pytest.mark.django_db
def test_suggested_action_last_run_reports_one_run(app_config):
    from datetime import UTC, datetime

    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    runner = User.objects.create_user(
        email=f"runner-{uuid.uuid4()}@test.local",
        first_name="Ada",
        last_name="Lovelace",
        is_published=True,
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    at = datetime(2026, 12, 31, 15, 30, tzinfo=UTC)
    _last_run_instance(version, response, runner, created_at=at)

    last_run = _last_run_offers(response, folder, include_last_run=True)[0]["last_run"]

    assert last_run == {
        "at": at.isoformat(),
        "by": "Ada Lovelace",
        "status": "completed",
    }


@pytest.mark.django_db
def test_suggested_action_last_run_keeps_the_most_recent_run(app_config):
    from datetime import UTC, datetime

    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    first = User.objects.create_user(
        email=f"first-{uuid.uuid4()}@test.local",
        first_name="First",
        last_name="Runner",
        is_published=True,
    )
    second = User.objects.create_user(
        email=f"second-{uuid.uuid4()}@test.local",
        first_name="Second",
        last_name="Runner",
        is_published=True,
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    _last_run_instance(
        version,
        response,
        first,
        created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    newest = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    _last_run_instance(version, response, second, created_at=newest)

    last_run = _last_run_offers(response, folder, include_last_run=True)[0]["last_run"]

    assert last_run["at"] == newest.isoformat()
    assert last_run["by"] == "Second Runner"


@pytest.mark.django_db
def test_suggested_action_last_run_loads_one_run_per_workflow(app_config):
    """A long history stays in the database: only the newest run is loaded."""
    from datetime import UTC, datetime

    from automation.workflows.models import WorkflowInstance
    from django.db.models.signals import post_init
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    for day in range(1, 6):
        _last_run_instance(
            version,
            response,
            requester,
            created_at=datetime(2026, 12, day, 10, 0, tzinfo=UTC),
        )

    loaded = []

    def count(**kwargs):
        loaded.append(kwargs["instance"])

    post_init.connect(count, sender=WorkflowInstance)
    try:
        offers = _last_run_offers(response, folder, include_last_run=True)
    finally:
        post_init.disconnect(count, sender=WorkflowInstance)

    assert offers[0]["last_run"]["at"].startswith("2026-12-05")
    assert len(loaded) == 1


@pytest.mark.django_db
def test_suggested_action_last_run_breaks_a_tie_on_the_date(app_config):
    """Runs sharing a timestamp always yield the same one."""
    from datetime import UTC, datetime

    from automation.workflows.models import WorkflowInstance
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    runners = {}
    for index in range(6):
        runner = User.objects.create_user(
            email=f"runner-{uuid.uuid4()}@test.local",
            first_name="Runner",
            last_name=str(index),
            is_published=True,
        )
        _last_run_instance(
            version,
            response,
            runner,
            created_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        )
        runners[WorkflowInstance.objects.get(initiated_by=runner).pk] = runner

    offers = _last_run_offers(response, folder, include_last_run=True)

    expected = runners[max(runners)]
    assert offers[0]["last_run"]["by"] == f"Runner {expected.last_name}"


@pytest.mark.django_db
def test_suggested_action_last_run_counts_a_previous_version(app_config):
    from automation.workflows.models import WorkflowVersion
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    runner = User.objects.create_user(
        email=f"runner-{uuid.uuid4()}@test.local",
        first_name="Ada",
        last_name="Lovelace",
        is_published=True,
    )
    response = _last_run_response(form, folder, requester)
    workflow, old_version = _last_run_workflow(folder)
    _last_run_instance(old_version, response, runner)
    WorkflowVersion.objects.filter(pk=old_version.pk).update(
        status=WorkflowVersion.Status.ARCHIVED
    )
    new_version = WorkflowVersion.objects.create(
        workflow=workflow,
        version_number=2,
        status=WorkflowVersion.Status.PUBLISHED,
    )
    from automation.workflows.models import WorkflowNode

    WorkflowNode.objects.create(
        version=new_version,
        type=WorkflowNode.Type.TRIGGER,
        trigger_config={
            "type": "manual",
            "applies_to": {"model": "quick_form_response"},
        },
    )

    offered = _last_run_offers(response, folder, include_last_run=True)

    assert offered[0]["version"] == str(new_version.id)
    assert offered[0]["last_run"]["by"] == "Ada Lovelace"


@pytest.mark.django_db
def test_suggested_action_last_run_ignores_another_response(app_config):
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    runner = User.objects.create_user(
        email=f"runner-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    other = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    _last_run_instance(version, other, runner)
    from automation.workflows.models import WorkflowInstance

    WorkflowInstance.objects.create(
        workflow=version.workflow,
        version=version,
        trigger="manual",
        initiated_by=runner,
        payload={
            "model": "entity",
            "id": str(response.id),
            "entry_ref": version.nodes.get().ref,
        },
        status="completed",
    )

    last_run = _last_run_offers(response, folder, include_last_run=True)[0]["last_run"]

    assert last_run is None


@pytest.mark.django_db
def test_suggested_action_last_run_ignores_non_manual_triggers(app_config):
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    runner = User.objects.create_user(
        email=f"runner-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    _last_run_instance(version, response, runner, trigger="subprocess")

    last_run = _last_run_offers(response, folder, include_last_run=True)[0]["last_run"]

    assert last_run is None


@pytest.mark.django_db
def test_suggested_action_last_run_without_a_run_user_has_no_name(app_config):
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    runner = User.objects.create_user(
        email=f"runner-{uuid.uuid4()}@test.local",
        first_name="Gone",
        last_name="Runner",
        is_published=True,
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    instance = _last_run_instance(version, response, runner)
    runner.delete()
    instance.refresh_from_db()
    assert instance.initiated_by_id is None

    last_run = _last_run_offers(response, folder, include_last_run=True)[0]["last_run"]

    assert last_run["by"] is None
    assert last_run["at"]
    assert last_run["status"] == "completed"


@pytest.mark.django_db
def test_suggested_action_last_run_is_hidden_from_a_requester_who_cannot_decide(
    app_config,
):
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester, requester_client = _role_client(
        f"requester-{uuid.uuid4()}@test.local", "BI-RL-AUD", folder
    )
    approver, approver_client = _role_client(
        f"approver-{uuid.uuid4()}@test.local", "BI-RL-APP", folder
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    _last_run_instance(version, response, approver)
    url = f"/api/quick-form-responses/{response.id}/suggested-actions/"

    res = requester_client.get(url)
    assert res.status_code == 200, res.json()
    assert res.json()
    assert "last_run" not in res.json()[0]

    res = approver_client.get(url)
    assert res.status_code == 200, res.json()
    assert res.json()[0]["last_run"]["by"]


@pytest.mark.django_db
def test_suggested_action_last_run_queries_do_not_grow_with_actions(app_config):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    runner = User.objects.create_user(
        email=f"runner-{uuid.uuid4()}@test.local",
        first_name="Ada",
        last_name="Lovelace",
        is_published=True,
    )
    _workflow, version = _last_run_workflow(folder)
    _last_run_instance(version, response, runner)

    with CaptureQueriesContext(connection) as one_action:
        one = _last_run_offers(response, folder, include_last_run=True)
    assert len(one) == 1
    instance_queries = [
        q["sql"]
        for q in one_action.captured_queries
        if "workflowinstance" in q["sql"].lower()
    ]
    assert len(instance_queries) == 1
    assert "variables" not in instance_queries[0]
    assert "node_outputs" not in instance_queries[0].lower()

    for _ in range(2):
        _workflow, extra = _last_run_workflow(folder)
        _last_run_instance(extra, response, runner)

    with CaptureQueriesContext(connection) as three_actions:
        three = _last_run_offers(response, folder, include_last_run=True)
    assert len(three) == 3
    assert len(three_actions) == len(one_action)

    with CaptureQueriesContext(connection) as without_history:
        default = _last_run_offers(response, folder)
    assert len(default) == 3
    assert not any(
        "workflowinstance" in q["sql"].lower() for q in without_history.captured_queries
    )

    empty_folder = Folder.objects.create(
        name=f"qf-last-run-empty-{uuid.uuid4()}",
        parent_folder=Folder.get_root_folder(),
    )
    _last_run_workflow(empty_folder, applies_to_model="entity")
    with CaptureQueriesContext(connection) as offered_nothing:
        assert _last_run_offers(response, empty_folder, include_last_run=True) == []
    assert not any(
        "workflowinstance" in q["sql"].lower() for q in offered_nothing.captured_queries
    )


@pytest.mark.django_db
def test_running_a_suggested_action_records_its_last_run(app_config, monkeypatch):
    from automation.workflows import supervised
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    manager, client = _role_client(
        f"manager-{uuid.uuid4()}@test.local", "BI-RL-DMA", folder
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    url = f"/api/quick-form-responses/{response.id}"
    assert client.get(f"{url}/suggested-actions/").json()[0]["last_run"] is None

    # Running an action has no use for the history, so it must not read it.
    with monkeypatch.context() as patched:
        patched.setattr(
            supervised, "_last_runs", lambda *args: pytest.fail("history was read")
        )
        res = client.post(
            f"{url}/run-action/", {"version": str(version.id)}, format="json"
        )
    assert res.status_code == 200, res.json()

    last_run = client.get(f"{url}/suggested-actions/").json()[0]["last_run"]
    assert last_run["by"] == manager.email
    assert last_run["status"] == res.json()["status"]


@pytest.mark.django_db
def test_two_buttons_of_one_workflow_keep_their_own_last_run(app_config):
    """A version may hold several manual triggers: each button runs its own entry
    node and reports its own runs, including after a new version is published."""
    from automation.workflows.models import (
        WorkflowInstance,
        WorkflowNode,
        WorkflowVersion,
    )
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    _approver, client = _role_client(
        f"analyst-{uuid.uuid4()}@test.local", "BI-RL-ANA", folder
    )
    response = _last_run_response(form, folder, requester)
    workflow, version = _last_run_workflow(folder)

    def add_button(to_version, label):
        return WorkflowNode.objects.create(
            version=to_version,
            type=WorkflowNode.Type.TRIGGER,
            label=label,
            trigger_config={
                "type": "manual",
                "applies_to": {"model": "quick_form_response"},
            },
        )

    first = version.nodes.get()
    second = add_button(version, "Second button")
    url = f"/api/quick-form-responses/{response.id}"

    res = client.post(
        f"{url}/run-action/",
        {"version": str(version.id), "entry_node": str(second.id)},
        format="json",
    )
    assert res.status_code == 200, res.json()
    run = WorkflowInstance.objects.get(pk=res.json()["instance"])
    assert run.payload["entry_ref"] == second.ref

    def last_runs():
        res = client.get(f"{url}/suggested-actions/")
        assert res.status_code == 200, res.json()
        return {o["entry_node"]: o["last_run"] for o in res.json()}

    runs = last_runs()
    assert runs[str(first.id)] is None
    assert runs[str(second.id)]["at"] == run.created_at.isoformat()

    # A newer run of one button does not hide the last run of the other.
    res = client.post(
        f"{url}/run-action/",
        {"version": str(version.id), "entry_node": str(first.id)},
        format="json",
    )
    assert res.status_code == 200, res.json()
    first_run = WorkflowInstance.objects.get(pk=res.json()["instance"])
    runs = last_runs()
    assert runs[str(first.id)]["at"] == first_run.created_at.isoformat()
    assert runs[str(second.id)]["at"] == run.created_at.isoformat()

    res = client.post(
        f"{url}/run-action/",
        {"version": str(version.id), "entry_node": str(uuid.uuid4())},
        format="json",
    )
    assert res.status_code == 404

    WorkflowVersion.objects.filter(pk=version.pk).update(
        status=WorkflowVersion.Status.ARCHIVED
    )
    new_version = WorkflowVersion.objects.create(
        workflow=workflow,
        version_number=2,
        status=WorkflowVersion.Status.PUBLISHED,
    )
    new_first = add_button(new_version, first.label)
    new_second = add_button(new_version, second.label)
    runs = last_runs()
    assert runs[str(new_first.id)]["at"] == first_run.created_at.isoformat()
    assert runs[str(new_second.id)]["at"] == run.created_at.isoformat()


@pytest.mark.django_db
def test_a_run_without_a_recorded_button_counts_for_a_single_button(app_config):
    """Runs started before the button was recorded carry only {model, id}: they
    belong to the workflow's only button, and to none when it has several, even if
    the outcomes offer just one."""
    from datetime import UTC, datetime

    from automation.workflows.models import WorkflowInstance, WorkflowNode
    from iam.models import Folder

    form = _load(LIBRARY_V1)
    folder = Folder.objects.create(
        name=f"qf-last-run-{uuid.uuid4()}", parent_folder=Folder.get_root_folder()
    )
    requester = User.objects.create_user(
        email=f"asker-{uuid.uuid4()}@test.local", is_published=True
    )
    response = _last_run_response(form, folder, requester)
    _workflow, version = _last_run_workflow(folder)
    old = _last_run_instance(
        version, response, requester, created_at=datetime(2026, 12, 1, tzinfo=UTC)
    )
    WorkflowInstance.objects.filter(pk=old.pk).update(
        payload={"model": "quick_form_response", "id": str(response.id)}
    )

    def last_run():
        (offer,) = _last_run_offers(response, folder, include_last_run=True)
        return offer["last_run"]

    assert last_run()["at"].startswith("2026-12-01")

    recorded = _last_run_instance(
        version, response, requester, created_at=datetime(2026, 12, 2, tzinfo=UTC)
    )
    assert last_run()["at"].startswith("2026-12-02")
    recorded.delete()

    WorkflowNode.objects.create(
        version=version,
        type=WorkflowNode.Type.TRIGGER,
        label="Second button",
        trigger_config={
            "type": "manual",
            "applies_to": {"model": "quick_form_response", "outcome": "not-fired"},
        },
    )
    assert last_run() is None
