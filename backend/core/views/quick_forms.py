from datetime import timedelta, timezone
from django.db.models import (
    Q,
    IntegerField,
    Value,
    When,
    Case,
    Exists,
    Prefetch,
)


from django.utils import timezone

from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from core.helpers import get_instance_metrics
from core.instance_metrics import (
    nb_users_gauge,
    nb_first_login_gauge,
    nb_libraries_gauge,
    nb_domains_gauge,
    nb_perimeters_gauge,
    nb_assets_gauge,
    nb_threats_gauge,
    nb_functions_gauge,
    nb_measures_gauge,
    nb_evidences_gauge,
    nb_compliance_assessments_gauge,
    nb_risk_assessments_gauge,
    nb_risk_scenarios_gauge,
    nb_risk_acceptances_gauge,
    created_at_gauge,
    last_login_gauge,
    instance_status_extensions,
)

from django.apps import apps
from django.contrib.auth.models import Permission

from django.db import models, transaction
from django.forms import ValidationError
from django.http import HttpResponse
from iam.models import Folder, Permission, RoleAssignment
from rest_framework import status, viewsets
from rest_framework.decorators import (
    action,
)
from rest_framework.parsers import (
    FormParser,
    MultiPartParser,
)
from rest_framework.response import Response
from rest_framework.exceptions import (
    ValidationError as DRFValidationError,
)


from core.helpers import *
from core.answer_attachments import (
    answer_for_upload,
    AttachmentError,
    add_attachment,
    attachments_for,
    promote_to_evidence,
)
from core.answer_attachments import serialize as serialize_attachment
from core.answer_attachments import serve as serve_attachment
from core.models import (
    StoredLibrary,
    Team,
)
from core.pagination import CustomLimitOffsetPagination


from ..models import *
from ..serializers import *


DEPENDENCY_GRAPH_LIMIT = 300
DEPENDENCY_GRAPH_MAX_LIMIT = 2000

from global_settings.utils import (
    general_setting_is_enabled,
)


from core.quick_form_apply import (
    always_reviewed,
    form_guide,
    library_forms,
    project,
    targets_of,
)
from core.quick_form_facts import facts_for, freeze_facts
from core.quick_form_targets import get_target
from .base import BaseModelViewSet, logger


class QuestionViewSet(BaseModelViewSet):
    """API endpoint for Question CRUD."""

    model = Question
    search_fields = ["text", "annotation"]
    filterset_fields = [
        "requirement_node",
        "page",
        "type",
        "urn",
    ]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "requirement_node", "requirement_node__framework", "page", "folder"
            )
            .prefetch_related("choices")
        )
        # Allow filtering by framework
        framework_id = self.request.query_params.get("framework")
        if framework_id:
            qs = qs.filter(requirement_node__framework_id=framework_id)
        return qs

    def destroy(self, request, *args, **kwargs):
        # Deleting cascades into the quick form responses' answers.
        if _answered_in_responses(Answer.objects.filter(question=self.get_object())):
            return Response(
                {"error": "questionAnsweredInResponses"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


def _answered_in_responses(answers) -> bool:
    """Whether any quick form response holds an answer among `answers`."""
    return (
        answers.filter(response__isnull=False)
        .filter(
            Q(value__isnull=False)
            | Q(selected_choices__isnull=False)
            | Q(attachments__isnull=False)
        )
        .exists()
    )


class QuestionChoiceViewSet(BaseModelViewSet):
    """API endpoint for QuestionChoice CRUD."""

    model = QuestionChoice
    search_fields = ["value", "description"]
    filterset_fields = [
        "question",
        "urn",
    ]

    def get_queryset(self):
        return super().get_queryset().select_related("question", "folder")

    def destroy(self, request, *args, **kwargs):
        # Deleting silently empties the responses' selections.
        if _answered_in_responses(
            Answer.objects.filter(selected_choices=self.get_object())
        ):
            return Response(
                {"error": "choiceSelectedInResponses"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class AnswerViewSet(BaseModelViewSet):
    """API endpoint for Answer CRUD."""

    model = Answer
    search_fields = []
    filterset_fields = [
        "requirement_assessment",
        "response",
        "question",
    ]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "requirement_assessment",
                "requirement_assessment__compliance_assessment",
                "question",
                "folder",
            )
            .prefetch_related("selected_choices")
        )
        # Allow filtering by compliance assessment
        ca_id = self.request.query_params.get("compliance_assessment")
        if ca_id:
            qs = qs.filter(requirement_assessment__compliance_assessment_id=ca_id)
        return qs


def metrics_view(request):
    try:
        metrics = get_instance_metrics()
        nb_users_gauge.set(metrics.get("nb_users", 0))
        nb_first_login_gauge.set(metrics.get("nb_first_login", 0))
        nb_libraries_gauge.set(metrics.get("nb_libraries", 0))
        nb_domains_gauge.set(metrics.get("nb_domains", 0))
        nb_perimeters_gauge.set(metrics.get("nb_perimeters", 0))
        nb_assets_gauge.set(metrics.get("nb_assets", 0))
        nb_threats_gauge.set(metrics.get("nb_threats", 0))
        nb_functions_gauge.set(metrics.get("nb_functions", 0))
        nb_measures_gauge.set(metrics.get("nb_measures", 0))
        nb_evidences_gauge.set(metrics.get("nb_evidences", 0))
        nb_compliance_assessments_gauge.set(metrics.get("nb_compliance_assessments", 0))
        nb_risk_assessments_gauge.set(metrics.get("nb_risk_assessments", 0))
        nb_risk_scenarios_gauge.set(metrics.get("nb_risk_scenarios", 0))
        nb_risk_acceptances_gauge.set(metrics.get("nb_risk_acceptances", 0))
        created_at_gauge.set(metrics.get("created_at", 0))
        last_login_gauge.set(metrics.get("last_login", 0))
        for extension in instance_status_extensions():
            extension.update_metrics()
    except Exception as e:
        logger.warning(f"# Error collecting metrics: {e}\n", exc_info=True)
        return HttpResponse(
            "Error collecting metrics", status=500, content_type="text/plain"
        )

    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST)


# ---------------------------------------------------------------------------
# Quick forms
# ---------------------------------------------------------------------------


class QuickFormViewSet(BaseModelViewSet):
    """Read-only: quick forms are library content, authored in the library
    builder and published through the loader."""

    model = QuickForm
    # POST is allowed only so the `preview` action can take an answers body:
    # http_method_names is enforced before the action is dispatched, so leaving it out
    # 405s the preview. Creating a quick form stays closed, below.
    http_method_names = ["get", "head", "options", "post"]
    filterset_fields = ["folder", "library"]
    search_fields = ["name", "description", "use_when", "ref_id"]

    permission_overrides = {
        "always_review": "change_quickform",
        "enabled": "change_quickform",
        "answering_mode": "change_quickform",
    }

    def get_queryset(self):
        return super().get_queryset().select_related("folder", "library")

    def create(self, request, *args, **kwargs):
        return Response(status=status.HTTP_405_METHOD_NOT_ALLOWED)

    @action(detail=True, methods=["post"], url_path="always-review")
    def always_review(self, request, pk=None):
        """The one setting an instance owns on a library form: whether accepting
        always takes a review, even when the submitter could apply it."""
        quick_form = self.get_object()
        value = request.data.get("always_review")
        if not isinstance(value, bool):
            return Response(
                {"error": "alwaysReviewMustBeBoolean"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        quick_form.always_review = value
        quick_form.save(update_fields=["always_review", "updated_at"])
        return Response({"always_review": value})

    @staticmethod
    def _assessable(request, target_key, subject_id):
        """(target, subject, may_start): the object a form would assess, and
        whether the caller may file a response in its domain. None when the
        target is unknown, does not apply to the subject, or the subject is out
        of the caller's sight."""
        from core.quick_form_targets import get_target

        target = get_target(str(target_key or ""))
        if target is None or not subject_id:
            return None
        model = apps.get_model(target.subject_model)
        try:
            subject = model.objects.filter(pk=subject_id).first()
        except ValueError, ValidationError:
            return None
        if subject is None or not RoleAssignment.is_object_readable(
            request.user, model, subject.pk
        ):
            return None
        if not target.applies_to(subject):
            return None
        permission = Permission.objects.get(codename="add_quickformresponse")
        may_start = RoleAssignment.is_access_allowed(
            user=request.user, perm=permission, folder=Folder.get_folder(subject)
        )
        return target, subject, may_start

    @action(detail=True, methods=["post"], url_path="enabled")
    def enabled(self, request, pk=None):
        """The instance switch that hides a library form from assess menus."""
        quick_form = self.get_object()
        value = request.data.get("enabled")
        if not isinstance(value, bool):
            return Response(
                {"error": "enabledMustBeBoolean"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        quick_form.enabled = value
        quick_form.save(update_fields=["enabled", "updated_at"])
        return Response({"enabled": value})

    @action(detail=True, methods=["post"], url_path="answering-mode")
    def answering_mode(self, request, pk=None):
        quick_form = self.get_object()
        value = request.data.get("answering_mode")
        if value not in ("", *QuickForm.AnsweringMode.values):
            return Response(
                {"error": "invalidAnsweringMode"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        quick_form.answering_mode = value
        quick_form.save(update_fields=["answering_mode", "updated_at"])
        return Response({"answering_mode": value})

    @action(detail=False, name="Forms of the libraries not loaded yet")
    def available(self, request):
        """For who may load them; `library` is the stored library to load."""
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="add_loadedlibrary"),
            folder=Folder.get_root_folder(),
        ):
            return Response([])
        # The latest version of each, whatever the others say.
        latest = {
            stored.urn: stored
            for stored in StoredLibrary.objects.filter(
                content__quick_forms__isnull=False,
                id__in=RoleAssignment.get_viewable_object_ids(
                    request.user, StoredLibrary
                ),
            )
            .exclude(urn__in=LoadedLibrary.objects.values("urn"))
            .order_by("version")
        }
        forms = [
            {"library": str(stored.id), **form}
            for stored in latest.values()
            for form in library_forms(stored.content)
        ]
        return Response(sorted(forms, key=lambda form: str(form["name"]).lower()))

    @action(detail=False, url_path="assess-options", name="Forms that assess an object")
    def assess_options(self, request):
        """What the caller can start to assess an object through `target`:
        forms they may fill straight from the object, else the publications
        they may file against. `?target=entity.tier&subject=<id>`."""
        found = self._assessable(
            request,
            request.query_params.get("target"),
            request.query_params.get("subject"),
        )
        if found is None:
            return Response([])
        target, _, may_start = found
        options, seen = [], set()
        if may_start:
            for quick_form in self.get_queryset().filter(enabled=True).order_by("name"):
                if target.key in targets_of(quick_form):
                    seen.add(quick_form.id)
                    options.append(
                        {
                            "kind": "form",
                            "id": str(quick_form.id),
                            "name": quick_form.get_name_translated,
                        }
                    )
        for publication in entitled_quick_form_publications(request.user):
            if publication.quick_form_id not in seen and target.key in targets_of(
                publication.quick_form
            ):
                options.append(
                    {
                        "kind": "publication",
                        "id": str(publication.id),
                        "name": publication.name,
                    }
                )
        return Response(options)

    @action(detail=True, methods=["post"], name="Assess an object with this form")
    def start(self, request, pk):
        """Start (or resume) the caller's response about `subject`, filed in the
        subject's domain under the caller's own rights there. No publication:
        this is the in-house path, for those who may create responses."""
        from core.object_references import ReferenceError_

        # Not `get_object()`: as a POST it would demand `add_quickform` on the
        # form's folder (library content, in Global), which analysts — the
        # people assessing — do not hold. Reading the form is enough; the right
        # that matters is filing a response in the subject's domain (may_start).
        quick_form = self.get_queryset().filter(pk=pk, enabled=True).first()
        if quick_form is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        subject_id = request.data.get("subject")
        found = next(
            (
                f
                for key in targets_of(quick_form)
                if (f := self._assessable(request, key, subject_id)) is not None
            ),
            None,
        )
        if found is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        _, subject, may_start = found
        if not may_start:
            return Response(
                {"error": "permissionDenied"}, status=status.HTTP_403_FORBIDDEN
            )
        try:
            response_object, resumed = start_quick_form_response(
                request.user,
                subject_id=subject.pk,
                quick_form=quick_form,
                folder=Folder.get_folder(subject),
            )
        except ReferenceError_ as e:
            logger.info("Rejected assessment subject", error=e.detail or e.code)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "redirect": f"/quick-form-responses/{response_object.id}",
                "resumed": resumed,
                "ref_id": response_object.ref_id,
            }
        )

    @action(detail=True, methods=["post"], name="Preview a published form")
    def preview(self, request, pk):
        """Answer a published form without creating a response.

        The draft preview's pipeline — the live rows are turned back into the
        document shape it takes — so an author checking a published form and one
        checking a draft see the same thing.
        """
        from core.quick_form_preview import fill_preview, loaded_form_document

        quick_form = self.get_object()
        view = fill_preview(
            loaded_form_document(quick_form), request.data.get("answers")
        )
        return Response({**view, "answering_mode": quick_form.effective_answering_mode})

    @action(detail=True, methods=["get"], name="Quick form pages")
    def pages(self, request, pk):
        quick_form = self.get_object()
        pages = (
            QuickFormPage.objects.filter(quick_form=quick_form)
            .select_related("folder", "quick_form")
            .prefetch_related("questions__choices")
            .order_by("order")
        )
        return Response(QuickFormPageReadSerializer(pages, many=True).data)


class QuickFormPageViewSet(BaseModelViewSet):
    model = QuickFormPage
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["quick_form"]
    search_fields = ["name", "description"]
    ordering = ["order"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("folder", "quick_form")
            .prefetch_related("questions__choices")
        )


def _outcome_sla_due_date(response):
    """Earliest due date implied by the outcomes that fired.

    An outcome rule may carry `sla_days`; every key on a rule other than
    `expression`/`ref_id` passes through into `computed_outcome`, so this needs no
    schema of its own. Returns None when no fired outcome declares one.
    """
    days = []
    for payload in (response.computed_outcome or {}).values():
        if not isinstance(payload, dict) or "sla_days" not in payload:
            continue
        try:
            days.append(int(payload["sla_days"]))
        except TypeError, ValueError:
            continue
    days = [d for d in days if d >= 0]
    if not days:
        return None
    return (timezone.now() + timedelta(days=min(days))).date()


def emit_quick_form_event(response, action):
    """Announce a lifecycle point to the workflow engine.

    A CUD event cannot express these: answering saves the row too. Deferred to commit.
    `quick_form_ref`/`_urn` travel with the id because a pk does not survive export.
    """
    from automation.workflows.events import dispatch_named_event

    subject = response.subject_summary()
    payload = {
        "id": str(response.id),
        "ref_id": response.ref_id,
        "name": response.name,
        "quick_form": str(response.quick_form_id),
        "quick_form_ref": response.quick_form.ref_id,
        "quick_form_urn": response.quick_form.urn,
        "publication": str(response.publication_id)
        if response.publication_id
        else None,
        "status": response.status,
        "resolution": response.resolution,
        "outcome_refs": response.outcome_refs,
        "computed_values": response.computed_values,
        "score": response.score,
        "submitted_by": str(response.submitted_by_id)
        if response.submitted_by_id
        else None,
        "decided_by": str(response.decided_by_id) if response.decided_by_id else None,
        # Identity only: the runner may not be allowed to see the object's label.
        "subject": subject["id"] if subject else None,
        "subject_model": subject["model"] if subject else None,
    }
    dispatch_named_event(f"quickformresponse.{action}", payload, response.folder_id)


def emit_quick_form_submitted(response):
    emit_quick_form_event(response, "submitted")


def _reference_labels(response, user=None):
    """{question urn: [{id, label, folder}]}, scoped like the picker."""
    from core.object_references import ReferenceError_, labels_for

    out = {}
    for answer in response.answers.select_related("question").all():
        if answer.question.type != Question.Type.OBJECT_REFERENCE:
            continue
        try:
            out[answer.question.urn] = labels_for(
                answer.question,
                response.folder,
                answer.value or [],
                user=user,
                subject=response.subject,
            )
        except ReferenceError_:
            out[answer.question.urn] = []
    return out


class _NotAllApplied(Exception):
    pass


def _applies_on_submit(response, user, scored_complete) -> bool:
    """`can_apply_on_submit`, failing to review: a target that cannot even be
    planned (its current value unreadable…) must not turn a submit into a 500."""
    from core.quick_form_apply import can_apply_on_submit

    try:
        with transaction.atomic():
            return can_apply_on_submit(response, user, scored_complete=scored_complete)
    except Exception as e:
        logger.error(
            "on_submit_plan_failed", response=str(response.pk), error=e, exc_info=True
        )
        return False


def _close_on_submit(response, user, evaluation=None) -> list[dict] | None:
    """Apply a just-submitted response at once when its submitter could make
    every change by hand (see `can_apply_on_submit`); None when it goes to
    review. Accepted with the submitter as decider, so workflows and reports
    treat it as any acceptance; decider == submitter marks a self-assessment.
    All or nothing: if a target fails to write, nothing is kept and the
    response goes to review."""
    from core.cel_service import evaluate_quick_form
    from core.quick_form_apply import apply_on_accept, idle

    if not response.quick_form.on_accept or always_reviewed(response):
        return None
    if evaluation is None:
        evaluation = evaluate_quick_form(response, persist=True)
    scored_complete = evaluation["context"]["response"]["scored_complete"]
    if not _applies_on_submit(response, user, scored_complete):
        return None
    try:
        with transaction.atomic():
            response.status = QuickFormResponse.Status.CLOSED
            response.resolution = QuickFormResponse.Resolution.ACCEPTED
            response.decided_by = user
            response.save(
                update_fields=["status", "resolution", "decided_by", "updated_at"]
            )
            applied = apply_on_accept(response, user)
            if not all(
                row["applied"] or idle(row["target"], row["reason"]) for row in applied
            ):
                raise _NotAllApplied
    except _NotAllApplied:
        response.refresh_from_db()
        return None
    except Exception as e:
        logger.error(
            "on_submit_apply_failed", response=str(response.pk), error=e, exc_info=True
        )
        response.refresh_from_db()
        return None
    emit_quick_form_event(response, "closed")
    return applied


def _on_submit_outcome(response, user, evaluation) -> str | None:
    """For a draft with on-accept targets: "apply" when submitting will write
    them at once, "review" when it goes to a reviewer. Read from the answers as
    they stand, not the last persisted evaluation."""
    # Whoever submits decides the path, so only they get an answer.
    if (
        user is None
        or response.status != QuickFormResponse.Status.DRAFT
        or not response.quick_form.on_accept
        or not response.is_requester(user)
        # Planning costs queries: worth it only once Submit can be clicked.
        or not evaluation["progress"]["complete"]
    ):
        return None
    response.computed_values = evaluation["computed_values"]
    response.computed_outcome = evaluation["computed_outcome"]
    scored_complete = evaluation["context"]["response"]["scored_complete"]
    return "apply" if _applies_on_submit(response, user, scored_complete) else "review"


def _self_validation_allowed(response) -> bool:
    """The escape hatch for small organisations. Never in a personal folder: its owner
    holds analyst there, so they would raise and approve unseen."""
    from iam.models import Folder

    if response.folder.content_type == Folder.ContentType.PERSONAL:
        return False
    return general_setting_is_enabled("allow_self_validation")


def _can_review(user, response):
    """Holds `approve` on the folder and is not the requester."""
    if not RoleAssignment.is_access_allowed(
        user=user,
        perm=Permission.objects.get(codename="approve_quickformresponse"),
        folder=response.folder,
    ):
        return False
    if _self_validation_allowed(response):
        return True
    return not response.is_requester(user)


def quick_form_response_content(response, user=None):
    """Everything the fill view needs in one call: ordered pages with translated
    questions, the answers dict, hidden pages, progress, score and outcome. Shared by
    the reviewer surface and the requester's own, so the two cannot drift."""
    from core.cel_service import evaluate_quick_form
    from core.quick_form_ratings import ratings_for_display
    from core.utils import build_answers_dict

    evaluation = evaluate_quick_form(response, persist=False)
    subject = response.subject_summary(user)
    subject_readable = bool(subject and subject["str"] is not None)
    hidden = set(evaluation["hidden_pages"])
    own_questions = response.get_questions()
    pages = []
    for page in (
        response.get_pages()
        .prefetch_related(
            Prefetch(
                "questions",
                queryset=own_questions.prefetch_related("choices"),
            )
        )
        .order_by("order")
    ):
        pages.append(
            {
                "id": str(page.id),
                "urn": page.urn,
                "ref_id": page.ref_id,
                "name": page.get_name_translated,
                "description": page.get_description_translated,
                "order": page.order,
                "hidden": page.urn in hidden,
                "facts": page.facts or [],
                "questions": page.get_questions_translated() or {},
            }
        )
    answers = build_answers_dict(
        response.answers.select_related("question").prefetch_related("selected_choices")
    )
    attachments = attachments_for(response.answers.all())
    references = _reference_labels(response, user)

    def _shown(application, value, text):
        if not subject_readable:
            return None
        target = get_target(application.target)
        return target.display(value, text, user) if target else text

    return Response(
        {
            "id": str(response.id),
            "name": response.name,
            "status": response.status,
            "quick_form": {
                "id": str(response.quick_form_id),
                "name": response.quick_form.get_name_translated,
                "description": response.quick_form.get_description_translated,
                "guide": form_guide(response.quick_form, user),
                "outcomes_definition": response.quick_form.outcomes_definition,
                "scores_definition": response.quick_form.scores_definition,
                "subject_question_urn": response.quick_form.subject_question_urn,
                "answering_mode": response.quick_form.effective_answering_mode,
            },
            "pages": pages,
            "answers": answers,
            "attachments": attachments,
            "references": references,
            # Rating outcomes with their points, labels in the active language.
            "ratings": ratings_for_display(
                response.quick_form, evaluation.get("ratings") or []
            ),
            "produced_objects": response.produced_objects or [],
            "hidden_pages": evaluation["hidden_pages"],
            "missing_required": evaluation["missing_required"],
            "progress": evaluation["progress"],
            "score": evaluation["score"],
            "computed_outcome": evaluation["computed_outcome"],
            "computed_values": evaluation["computed_values"],
            # Until then an unanswered page scores 0: values read as results.
            "scored_complete": evaluation["context"]["response"]["scored_complete"],
            # Off on a publication by default (it may reach the vendor itself).
            # Without one, only for who may view responses in the domain: a
            # workflow can open a form for someone with no rights there.
            "projection": project(
                response.quick_form.on_accept,
                evaluation["computed_values"],
                evaluation["computed_outcome"],
                ready=evaluation["context"]["response"]["scored_complete"],
                answered=not evaluation["missing_required"],
                score=evaluation["score"],
                response=response,
                user=user,
            )
            if response.quick_form.on_accept
            and (
                response.publication.show_projection
                if response.publication
                else user is None
                or RoleAssignment.is_access_allowed(
                    user=user,
                    perm=Permission.objects.get(codename="view_quickformresponse"),
                    folder=response.folder,
                )
            )
            else [],
            "subject": subject,
            # The subject's records the pages show: only to who may view it.
            "facts": facts_for(response) if subject_readable else {},
            "applications": [
                {
                    "target": a.target,
                    "label": getattr(get_target(a.target), "label", a.target),
                    # Values and note only for a caller who may view the subject.
                    "previous": _shown(a, a.previous_value, a.previous_display),
                    "new": _shown(a, a.new_value, a.new_display),
                    "overridden": a.overridden,
                    "note": a.note if subject_readable else None,
                    "link": target.link(a, user)
                    if subject_readable and (target := get_target(a.target))
                    else None,
                    # No `applied_by`: this payload also reaches requesters, and
                    # who decided is the reviewers' business (the log keeps it).
                    "applied_at": a.created_at,
                }
                for a in response.applications.all()
            ],
            "can_edit_answers": response.status == QuickFormResponse.Status.DRAFT
            and (user is None or response.is_requester(user)),
            "on_submit": _on_submit_outcome(response, user, evaluation),
            # Whether this viewer may decide. Computed here so the action bar shows
            # what the server will actually accept instead of 403ing on click.
            "can_review": _can_review(user, response) if user is not None else False,
            "started_at": response.started_at,
            "submitted_at": response.submitted_at,
            "observation": response.observation,
        }
    )


def my_request_row(r):
    """One row of a requester's own list: enough to decide what to open next."""
    return {
        "id": str(r.id),
        "ref_id": r.ref_id,
        "name": r.name,
        "status": r.status,
        "resolution": r.resolution,
        "quick_form": r.quick_form.name,
        "publication": r.publication.name if r.publication_id else None,
        "cloned_from": r.cloned_from.ref_id if r.cloned_from_id else None,
        "score": r.score,
        "computed_outcome": r.computed_outcome,
        "computed_values": r.computed_values,
        "progress": r.list_progress(),
        "due_date": r.due_date,
        "submitted_at": r.submitted_at,
        "updated_at": r.updated_at,
    }


def entitled_quick_form_publications(user):
    """Publications `user` may file against: enabled, and either targeted at one of
    their groups or untargeted.

    Audience entitlement is the access control for filing a request, so this
    deliberately bypasses IAM folder scoping — a requester is not expected to hold
    any role on the domain their response lands in.
    """
    return (
        QuickFormPublication.objects.filter(enabled=True, quick_form__enabled=True)
        .filter(
            Q(audience_groups__in=user.user_groups.all())
            | Q(audience_groups__in=Team.inherited_user_groups(user))
            | Q(audience_groups__isnull=True)
        )
        .select_related("quick_form", "folder", "submission_folder")
        .distinct()
        .order_by("order", "name")
    )


def create_quick_form_response(
    user,
    *,
    quick_form,
    folder,
    publication=None,
    subject_id=None,
    references=None,
    fields=None,
    requester=None,
    respondents=None,
    reviewers=None,
    started_at=None,
    notify_respondents=False,
):
    """Create a response (or resume the requester's draft), the single path used
    by the API and workflows: seed the form's answers, lock the subject, attach
    respondents and reviewers, and recompute.

    With `subject_id`, the form's subject question is pre-answered with it, checked
    like any answer the requester could give, and only a draft about that same
    subject is resumed. Raises ReferenceError_ when the form has no subject
    question or the requester could not have picked that object.

    `references` pre-answers other object questions, {question: id}, with the same
    check.

    Built through the ORM rather than the write serializer: that serializer checks
    `add_quickformresponse` on the target folder, the permission a requester is
    precisely not expected to hold. Nothing here is user input — form, domain and
    reviewers all come from the publication, and entitlement is the caller's job to
    check before calling.
    """
    from core.object_references import ReferenceError_, validate_ids
    from core.tasks import send_quick_form_started_notification

    if publication is not None:
        quick_form, folder = publication.quick_form, publication.target_folder
    subject_question = None
    if subject_id is not None:
        probe = QuickFormResponse(quick_form=quick_form, folder=folder)
        subject_question = probe.subject_question()
        if subject_question is None:
            raise ReferenceError_("formHasNoSubjectQuestion")
        validate_ids(
            subject_question,
            folder,
            [str(subject_id)],
            user=user,
        )

    for question, object_id in (references or {}).items():
        validate_ids(question, folder, [str(object_id)], user=user)

    with transaction.atomic():
        multiple = publication is not None and publication.allow_multiple_drafts
        if requester is not None and not multiple:
            # Inside the transaction, and serialised on the requester's own Actor row.
            # A double click, or a tile clicked in two tabs, otherwise has both requests
            # find no draft and create one each — and `respondents` is an M2M, so no
            # unique constraint can catch it afterwards.
            Actor.objects.select_for_update().filter(pk=requester.pk).first()
            drafts = QuickFormResponse.objects.filter(
                publication=publication,
                quick_form=quick_form,
                status=QuickFormResponse.Status.DRAFT,
                respondents=requester,
            )
            if subject_id is not None:
                # A draft about another vendor is not the one being asked for.
                drafts = drafts.filter(subject_object_id=subject_id)
            for question, object_id in (references or {}).items():
                drafts = drafts.filter(
                    answers__question=question, answers__value=[str(object_id)]
                )
            draft = drafts.order_by("-created_at").first()
            if draft is not None:
                return draft, True

        # No draft to resume: seed_answers() skips a removed question, so a new
        # response could never store its subject. Refuse rather than create a
        # locked response with no subject.
        if subject_question is not None and subject_question.is_removed:
            raise ReferenceError_("formHasNoSubjectQuestion")

        create_fields = dict(fields or {})
        if not create_fields.get("name"):
            create_fields["name"] = publication.name if publication else quick_form.name
        response = QuickFormResponse.objects.create(
            quick_form=quick_form,
            folder=folder,
            publication=publication,
            subject_locked=subject_question is not None,
            started_at=started_at,
            **create_fields,
        )
        response.seed_answers()
        if requester is not None:
            response.respondents.set([requester])
        if respondents:
            response.respondents.set(respondents)
        final_reviewers = (
            reviewers
            if reviewers is not None
            else (list(publication.default_reviewers.all()) if publication else [])
        )
        if final_reviewers:
            response.reviewers.set(final_reviewers)
        if subject_question is not None:
            Answer.objects.filter(response=response, question=subject_question).update(
                value=[str(subject_id)]
            )
        for question, object_id in (references or {}).items():
            Answer.objects.filter(response=response, question=question).update(
                value=[str(object_id)]
            )
        if subject_question is not None or references:
            response.recompute()
        if notify_respondents and started_at is not None:
            transaction.on_commit(
                lambda pk=response.pk: send_quick_form_started_notification(pk)
            )
    return response, False


def start_quick_form_response(
    user,
    publication=None,
    subject_id=None,
    *,
    quick_form=None,
    folder=None,
    references: dict | None = None,
):
    """Create `user`'s response for `publication`, or hand back the draft they
    already have. Returns (response, resumed).

    Without a publication, `quick_form` and `folder` say what is filled and where
    it lands: an assessment started from the object itself, under the caller's
    own rights on that folder (checked by the caller).
    """
    requester = Actor.objects.filter(user=user, entity__isnull=True).first()
    return create_quick_form_response(
        user,
        quick_form=quick_form,
        folder=folder,
        publication=publication,
        subject_id=subject_id,
        references=references,
        requester=requester,
        # Self-service has no "not started yet": the requester is filling it now,
        # and there are no respondents to notify — they are the respondent.
        started_at=timezone.now(),
    )


class MyRequestViewSet(viewsets.ViewSet):
    """The requester's own surface, authorised by respondent membership.

    Someone who files through a publication holds no `view`/`change`/`delete` on the
    domain their response lands in — that is the whole point of the tier — so the
    ordinary response viewset 403s them out of their own request. Every action here
    resolves the row through `_own_response`, which is the authorisation: you may act
    on a response you are a respondent on, and on no other.

    Deliberately narrow. Reviewer transitions (claim, accept, reject, request changes)
    are not reachable here; they stay on QuickFormResponseViewSet under ordinary
    folder RBAC, because reviewers are privileged users by construction.
    """

    def _own_response(self, request, pk):
        actors = Actor.get_all_for_user(request.user)
        return (
            QuickFormResponse.objects.filter(pk=pk, respondents__in=actors)
            .select_related("quick_form", "folder", "publication")
            .distinct()
            .first()
        )

    def retrieve(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(QuickFormResponseReadSerializer(response).data)

    @action(detail=True, name="Fill payload for the caller's own request")
    def content(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return quick_form_response_content(response, request.user)

    @action(detail=True, methods=["patch"], name="Answer the caller's own request")
    def answers(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        # Applied directly rather than through the write serializer: that serializer
        # checks `change_quickformresponse` on the folder, which a requester does not
        # hold. The authorisation here is respondent membership, already established.
        from core.utils import apply_answers_dict

        answers = request.data.get("answers") or {}
        if not isinstance(answers, dict):
            return Response(
                {"answers": "must be an object keyed by URN"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        questions_by_urn = {
            q.urn: q for q in response.get_questions().prefetch_related("choices")
        }
        unknown = set(answers) - set(questions_by_urn)
        if unknown:
            return Response(
                {"answers": f"unknown question urn(s): {sorted(unknown)[:3]}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if response.changes_locked_subject(answers):
            return Response(
                {"error": "subjectLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        with transaction.atomic():
            apply_answers_dict(
                "response", response, questions_by_urn, answers, user=request.user
            )
            response.refresh_title_from_answers()
        response.refresh_from_db()
        return Response(quick_form_response_content(response, request.user).data)

    @action(detail=True, methods=["post"], name="Submit the caller's own request")
    def submit(self, request, pk=None):
        from core.cel_service import evaluate_quick_form
        from core.tasks import send_quick_form_submitted_notification

        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "invalidTransition", "from": response.status},
                status=status.HTTP_400_BAD_REQUEST,
            )
        evaluation = evaluate_quick_form(response, persist=True)
        if not evaluation["progress"]["complete"]:
            return Response(
                {
                    "error": "responseIncomplete",
                    "progress": evaluation["progress"],
                    "missing_required": evaluation["missing_required"],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.status = QuickFormResponse.Status.SUBMITTED
        response.submitted_at = timezone.now()
        response.submitted_by = request.user
        response.observation = None
        update_fields = [
            "status",
            "submitted_at",
            "submitted_by",
            "observation",
            "updated_at",
        ]
        update_fields += freeze_facts(response)
        sla_due = _outcome_sla_due_date(response)
        if sla_due is not None and (
            response.due_date is None or sla_due < response.due_date
        ):
            response.due_date = sla_due
            update_fields.append("due_date")
        response.save(update_fields=update_fields)
        emit_quick_form_submitted(response)
        applied = _close_on_submit(response, request.user, evaluation)
        if applied is None:
            # Nobody to notify when nothing is left to review.
            transaction.on_commit(
                lambda pk=response.pk: send_quick_form_submitted_notification(pk)
            )
        data = QuickFormResponseReadSerializer(response).data
        if applied is not None:
            data = {**data, "on_accept": applied}
        return Response(data)

    @action(
        detail=True,
        methods=["post"],
        url_path="attachments",
        parser_classes=[MultiPartParser, FormParser],
        name="Attach a file to the caller's own request",
    )
    def attachments(self, request, pk=None):
        """Same upload rules as the reviewer path; the gate is respondent
        membership rather than folder RBAC, and only a draft accepts files."""
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        answer = answer_for_upload(response, request.data.get("question"))
        if answer is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"error": "noFile"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            attachment = add_attachment(answer, upload, request.user)
        except AttachmentError as e:
            return Response(
                {"error": e.code, "detail": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.recompute()
        return Response(
            serialize_attachment(attachment), status=status.HTTP_201_CREATED
        )

    @action(
        detail=True,
        methods=["get"],
        url_path="reference-options",
        name="Objects an object-reference question may point at",
    )
    def reference_options(self, request, pk=None):
        """Options for one object-reference question on this request."""
        from core.object_references import ReferenceError_, options_for

        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        question = (
            response.get_questions()
            .filter(
                urn=request.query_params.get("question"),
                type=Question.Type.OBJECT_REFERENCE,
            )
            .first()
        )
        if question is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            return Response(
                options_for(
                    question,
                    response.folder,
                    request.query_params.get("search", ""),
                    user=request.user,
                    subject=response.subject,
                )
            )
        except ReferenceError_ as e:
            logger.warning("Bad object-reference question config", error=e)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)

    @action(
        detail=True,
        methods=["get"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)/download",
        name="Read back a file on the caller's own request",
    )
    def download_attachment(self, request, pk=None, attachment_id=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return serve_attachment(attachment)

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)",
        name="Remove a file from the caller's own request",
    )
    def remove_attachment(self, request, pk=None, attachment_id=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseLocked"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if attachment.promoted_to_id:
            return Response(
                {"error": "alreadyPromoted"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment.delete()
        response.recompute()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], name="Abandon the caller's own request")
    def drop(self, request, pk=None):
        """Drop is the requester abandoning their own request. It is not a rejection
        — that verdict is the reviewer's — so it closes with its own resolution."""
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if response.status not in (
            QuickFormResponse.Status.SUBMITTED,
            QuickFormResponse.Status.IN_REVIEW,
        ):
            return Response(
                {"error": "invalidTransition", "from": response.status},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.status = QuickFormResponse.Status.CLOSED
        response.resolution = QuickFormResponse.Resolution.DROPPED
        response.assignee = None
        observation = request.data.get("observation")
        if observation is not None:
            response.observation = observation
        response.save(
            update_fields=[
                "status",
                "resolution",
                "assignee",
                "observation",
                "updated_at",
            ]
        )
        return Response(QuickFormResponseReadSerializer(response).data)

    @action(detail=True, methods=["post"], name="Clone the caller's own request")
    def clone(self, request, pk=None):
        """A clone is a new request that happens to descend from an old one: all
        answers copied, a fresh reference, and `cloned_from` recording the chain —
        DER.000055 exists because DER.000012 was rejected. Contrast request-changes,
        which reopens the *same* request and keeps its reference."""
        source = self._own_response(request, pk)
        if source is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            clone = QuickFormResponse.objects.create(
                name=source.name,
                description=source.description,
                quick_form=source.quick_form,
                folder=source.folder,
                publication=source.publication,
                cloned_from=source,
                # A copy is about the same object.
                subject_locked=source.subject_locked,
            )
            clone.seed_answers()
            clone.respondents.set(source.respondents.all())
            clone.reviewers.set(source.reviewers.all())
            answers_by_question = {
                a.question_id: a
                for a in Answer.objects.filter(response=clone).select_related(
                    "question"
                )
            }
            through = []
            for original in Answer.objects.filter(response=source).prefetch_related(
                "selected_choices"
            ):
                target = answers_by_question.get(original.question_id)
                if target is None:
                    continue
                target.value = original.value
                target.save(update_fields=["value"])
                for choice in original.selected_choices.all():
                    through.append(
                        Answer.selected_choices.through(
                            answer_id=target.id, questionchoice_id=choice.id
                        )
                    )
            if through:
                Answer.selected_choices.through.objects.bulk_create(
                    through, ignore_conflicts=True
                )
            clone.refresh_from_db()
            clone.recompute()
        return Response(
            {
                "redirect": f"/quick-form-responses/{clone.id}",
                "ref_id": clone.ref_id,
                "cloned_from": source.ref_id,
            },
            status=status.HTTP_201_CREATED,
        )

    def destroy(self, request, pk=None):
        response = self._own_response(request, pk)
        if response is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if not response.is_deletable(request.user):
            return Response(
                {"error": "onlyDraftsCanBeDeleted", "status": response.status},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def list(self, request):
        """The caller's own requests, drafts first. Not folder-scoped — this is the
        only way back to a draft — and narrower than folder scoping in the other
        direction: it can never surface someone else's request."""
        actors = Actor.get_all_for_user(request.user)
        # Ordered in the database so the rows a page contains are stable: sorting the
        # page after slicing would give a different answer per offset.
        responses = (
            QuickFormResponse.objects.filter(respondents__in=actors)
            .select_related("quick_form", "folder", "publication")
            .distinct()
            .annotate(
                status_rank=Case(
                    When(status=QuickFormResponse.Status.DRAFT, then=Value(0)),
                    When(status=QuickFormResponse.Status.SUBMITTED, then=Value(1)),
                    When(status=QuickFormResponse.Status.IN_REVIEW, then=Value(2)),
                    When(status=QuickFormResponse.Status.CLOSED, then=Value(3)),
                    default=Value(4),
                    output_field=IntegerField(),
                )
            )
            .order_by("status_rank", "-updated_at", "id")
        )
        paginator = CustomLimitOffsetPagination()
        page = paginator.paginate_queryset(responses, request, view=self)
        return paginator.get_paginated_response(
            [my_request_row(r) for r in (page if page is not None else responses)]
        )


class QuickFormPublicationViewSet(BaseModelViewSet):
    """Authoring CRUD is ordinary folder-scoped RBAC. The three audience actions
    below are not: they are the elevated path that lets someone file and follow a
    request without any role on the domain the response lands in.

    They deliberately avoid `get_object()` and `get_queryset()` — both enforce the
    folder scoping we are stepping around — and authorise on audience membership
    instead, exactly as PortalViewSet does for entitled portals. `RBACPermissions.
    has_permission` is a no-op, so no model-level gate fires on the way in.
    """

    model = QuickFormPublication
    filterset_fields = ["folder", "quick_form", "enabled"]
    search_fields = ["name", "description"]

    def _entitled_queryset(self, request):
        return entitled_quick_form_publications(request.user)

    @action(detail=False, url_path="on-accept-targets", name="Apply-on-accept targets")
    def on_accept_targets(self, request):
        from core.quick_form_apply import target_choices

        return Response(target_choices())

    @action(detail=False, name="Publications the caller may file against")
    def mine(self, request):
        return Response(
            [
                {
                    "id": str(publication.id),
                    "name": publication.name,
                    "description": publication.description,
                    "icon": publication.icon,
                    "quick_form": {
                        "id": str(publication.quick_form_id),
                        "name": publication.quick_form.name,
                    },
                    "domain": str(publication.target_folder),
                    # Lets an object page offer "assess" for the publications
                    # that write to it.
                    "targets": targets_of(publication.quick_form),
                }
                for publication in self._entitled_queryset(request)
            ]
        )

    @action(detail=True, methods=["post"], name="Start or resume a request")
    def start(self, request, pk=None):
        """Create the caller's response for this publication, or hand back the draft
        they already have.

        The elevated step: the row is built through the ORM rather than the write
        serializer, because that serializer checks `add_quickformresponse` on the
        target folder — the very permission a requester is not expected to hold.
        Nothing here is user input: the form, the domain and the reviewers all come
        from the publication, and entitlement was checked above.
        """
        publication = self._entitled_queryset(request).filter(pk=pk).first()
        if publication is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        from core.object_references import ReferenceError_

        try:
            response_object, resumed = start_quick_form_response(
                request.user, publication, subject_id=request.data.get("subject")
            )
        except ReferenceError_ as e:
            logger.info("Rejected request subject", error=e.detail or e.code)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "redirect": f"/quick-form-responses/{response_object.id}",
                "resumed": resumed,
                "ref_id": response_object.ref_id,
            }
        )


class QuickFormResponseViewSet(BaseModelViewSet):
    """Filled instances of a quick form. Regular RBAC only: respondents are
    the notification audience, not a grant."""

    model = QuickFormResponse
    filterset_fields = [
        "folder",
        "quick_form",
        "status",
        "respondents",
        "reviewers",
        "assignee",
        "resolution",
        # Outcome rows are the queryable projection of `computed_outcome`, which is
        # a JSON blob django-filter cannot reach.
        "outcomes__ref_id",
        "subject_content_type",
        "subject_object_id",
    ]
    search_fields = ["name", "description"]
    permission_overrides = {
        "awaiting_conversion": "view_quickformresponse",
        "content": "view_quickformresponse",
        "accept_preview": "view_quickformresponse",
        # Gated in the action, like set_status: an approver holds no add right.
        "run_action": "view_quickformresponse",
        "set_status": "view_quickformresponse",
        "start": "change_quickformresponse",
        "status": "view_quickformresponse",
    }

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("folder", "quick_form")
            .prefetch_related("respondents", "reviewers")
        )
        if self.request.query_params.get("mine") in ("true", "1"):
            user_actors = Actor.get_all_for_user(self.request.user)
            qs = qs.filter(respondents__in=user_actors).distinct()
        # What the responses record, whatever form they came from: `processing.dpia`
        # lists every DPIA, clones and custom templates included.
        if target := self.request.query_params.get("target"):
            from core.quick_form_apply import forms_with_target

            qs = qs.filter(quick_form__in=forms_with_target(target))
        return qs

    def perform_destroy(self, instance):
        """Deletion is narrow by design. A draft may be deleted; past that, only an
        administrator may delete (e.g. test answers). Others drop the request, which
        leaves a record."""
        if not instance.is_deletable(self.request.user):
            raise DRFValidationError(
                {
                    "error": "closedRequestsAreAdminOnly"
                    if instance.status == QuickFormResponse.Status.CLOSED
                    else "onlyDraftsCanBeDeleted",
                    "status": instance.status,
                }
            )
        return super().perform_destroy(instance)

    @action(
        detail=True,
        methods=["post"],
        url_path="attachments",
        parser_classes=[MultiPartParser, FormParser],
        name="Attach a file to an answer",
    )
    def attachments(self, request, pk):
        """Reviewer-side upload. The requester's equivalent lives on
        MyRequestViewSet; only the gate differs, the rules are shared."""
        response = self.get_object()
        if response.status == QuickFormResponse.Status.CLOSED:
            # Attaching re-scores, moving the outcome the decision rested on.
            return Response(
                {"error": "responseClosed"}, status=status.HTTP_400_BAD_REQUEST
            )
        answer = answer_for_upload(response, request.data.get("question"))
        if answer is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"error": "noFile"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            attachment = add_attachment(answer, upload, request.user)
        except AttachmentError as e:
            return Response(
                {"error": e.code, "detail": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response.recompute()
        return Response(
            serialize_attachment(attachment), status=status.HTTP_201_CREATED
        )

    @action(
        detail=True,
        methods=["post"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)/promote",
        name="Promote an attachment to evidence",
    )
    def promote_attachment(self, request, pk, attachment_id=None):
        """A reviewer decides this file is worth keeping. Creates the evidence and
        its first revision; on an audit answer it also lands on the requirement."""
        response = self.get_object()
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        evidence, created = promote_to_evidence(attachment, request.user)
        if evidence is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "evidence": str(evidence.id),
                "name": evidence.name,
                "created": created,
            }
        )

    @action(
        detail=True,
        methods=["get"],
        url_path="reference-options",
        name="Objects an object-reference question may point at",
    )
    def reference_options(self, request, pk):
        """Options for one object-reference question on this request."""
        from core.object_references import ReferenceError_, options_for

        # `search` narrows the options below, not the request being looked up.
        response = self.get_object_unfiltered()
        question = (
            response.get_questions()
            .filter(
                urn=request.query_params.get("question"),
                type=Question.Type.OBJECT_REFERENCE,
            )
            .first()
        )
        if question is None:
            return Response(
                {"error": "unknownQuestion"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            return Response(
                options_for(
                    question,
                    response.folder,
                    request.query_params.get("search", ""),
                    user=request.user,
                    subject=response.subject,
                )
            )
        except ReferenceError_ as e:
            logger.warning("Bad object-reference question config", error=e)
            return Response({"error": e.code}, status=status.HTTP_400_BAD_REQUEST)

    @action(
        detail=True,
        methods=["get"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)/download",
        name="Open a file attached to this request",
    )
    def download_attachment(self, request, pk, attachment_id=None):
        """Needs no more than the view right `get_object` established."""
        response = self.get_object()
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return serve_attachment(attachment)

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"attachments/(?P<attachment_id>[^/.]+)",
        name="Remove an attachment",
    )
    def remove_attachment(self, request, pk, attachment_id=None):
        response = self.get_object()
        if response.status == QuickFormResponse.Status.CLOSED:
            return Response(
                {"error": "responseClosed"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment = AnswerAttachment.objects.filter(
            id=attachment_id, answer__response=response
        ).first()
        if attachment is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if attachment.promoted_to_id:
            # The evidence now depends on these bytes.
            return Response(
                {"error": "alreadyPromoted"}, status=status.HTTP_400_BAD_REQUEST
            )
        attachment.delete()
        response.recompute()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=False, url_path="awaiting-conversion", name="Accepted but unconverted"
    )
    def awaiting_conversion(self, request):
        """Accepted requests that produced nothing: the reconciliation worklist.

        A run that never started leaves no trace, so this reads the outcome rather than
        the machinery.
        """
        from django.contrib.contenttypes.models import ContentType

        produced = ProducedObjectLink.objects.filter(
            source_content_type=ContentType.objects.get_for_model(QuickFormResponse),
            source_object_id=models.OuterRef("pk"),
        )
        rows = list(
            self.get_queryset()
            .filter(
                status=QuickFormResponse.Status.CLOSED,
                resolution=QuickFormResponse.Resolution.ACCEPTED,
            )
            .annotate(has_produced=Exists(produced))
            .filter(has_produced=False)
            # Applying on accept (a vendor's tier…) is the conversion.
            .exclude(applications__isnull=False)
            .select_related("quick_form", "folder")
            .order_by("-updated_at")
        )
        return Response(
            {
                "count": len(rows),
                "results": [
                    {
                        "id": str(r.id),
                        "ref_id": r.ref_id,
                        "name": r.name,
                        "quick_form": r.quick_form.name,
                        "folder": r.folder.name,
                        "closed_at": r.updated_at,
                    }
                    for r in rows
                ],
            }
        )

    @action(detail=True, url_path="suggested-actions", name="Supervised actions")
    def suggested_actions(self, request, pk):
        """Manual workflows offered for this request.

        The reactive path decides for itself; this is the other half — the reviewer
        has read the request and commits to a sequence. The outcomes its own answers
        produced are what select which sequences are worth offering, so the list is a
        suggestion rather than a menu.
        """
        from automation.workflows.supervised import suggested_actions

        response = self.get_object()
        folder_ids = [f.id for f in response.folder.get_parent_folders()] + [
            response.folder_id
        ]
        # Same gate as run_action: only someone who may decide sees run history.
        include_last_run = self._deciding_denied(request, response) is None
        return Response(
            suggested_actions(
                response,
                "quick_form_response",
                folder_ids,
                include_last_run=include_last_run,
            )
        )

    @action(detail=True, methods=["post"], url_path="run-action", name="Run an action")
    def run_action(self, request, pk):
        """Run one of the offered sequences against this request.

        Only a version this request actually offers may be started, so the endpoint
        cannot be used to point an arbitrary workflow at an arbitrary object.
        """
        from automation.workflows.engine import EngineError
        from automation.workflows.models import WorkflowNode, WorkflowVersion
        from automation.workflows.supervised import (
            run_supervised_action,
            suggested_actions,
        )

        response = self.get_object()
        # A supervised sequence acts on the request the way a decision does — same gate.
        denied = self._deciding_denied(request, response)
        if denied is not None:
            return denied
        folder_ids = [f.id for f in response.folder.get_parent_folders()] + [
            response.folder_id
        ]
        offered = suggested_actions(response, "quick_form_response", folder_ids)
        wanted = str(request.data.get("version") or "")
        # A version may offer several buttons; without `entry_node`, the first one.
        entry_node = str(request.data.get("entry_node") or "")
        match = next(
            (
                o
                for o in offered
                if o["version"] == wanted
                and (not entry_node or o["entry_node"] == entry_node)
            ),
            None,
        )
        if match is None:
            return Response(
                {"error": "actionNotOffered"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            instance = run_supervised_action(
                response,
                "quick_form_response",
                WorkflowVersion.objects.get(pk=match["version"]),
                WorkflowNode.objects.get(pk=match["entry_node"]),
                request.user,
            )
        except EngineError as e:
            return Response(
                {"error": e.user_message}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(
            {
                "instance": str(instance.id),
                "status": instance.status,
                "workflow": match["name"],
            }
        )

    @action(detail=False, name="Get status choices")
    def status(self, request):
        return Response(dict(QuickFormResponse.Status.choices))

    @action(detail=True, methods=["get"], name="Quick form response content")
    def content(self, request, pk):
        return quick_form_response_content(self.get_object(), request.user)

    @action(
        detail=True,
        methods=["get"],
        url_path="report",
        name="Quick form response report",
    )
    def report(self, request, pk):
        """Word (.docx) export of one response: questions, resolved answers and the
        review decision. Mirrors the audit report path (docxtpl + render_docx_report)."""
        import io
        import re
        from pathlib import Path
        from django.http import HttpResponse
        from django.utils import translation
        from docxtpl import DocxTemplate
        from core.generators import render_docx_report
        from core.quick_form_report import quick_form_response_context

        obj = self.get_object()

        core_templates = (
            Path(__file__).resolve().parent.parent / "templates" / "core"
        ).resolve()
        # `lang` is user-controlled (a profile preference): keep it a bare locale
        # code, then confirm the resolved path stays inside the templates directory
        # so it can never load an arbitrary file (path traversal defence-in-depth).
        user_lang = request.user.preferences.get("lang") or "en"
        if not re.fullmatch(r"[a-z]{2,8}", user_lang):
            user_lang = "en"
        template_path = (
            core_templates / f"quick_form_report_template_{user_lang}.docx"
        ).resolve()
        if core_templates not in template_path.parents or not template_path.exists():
            template_path = core_templates / "quick_form_report_template_en.docx"

        # Build and render under the report language so translated labels
        # (Yes/No, object names) come out in it, not the request locale.
        with translation.override(user_lang):
            context = quick_form_response_context(obj, request.user)
            doc = DocxTemplate(template_path)
            render_docx_report(doc, context)
            buf = io.BytesIO()
            doc.save(buf)
        # ref_id is system-generated, but sanitise before it reaches a response
        # header anyway (no CR/LF or quote injection into Content-Disposition).
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", obj.ref_id or "derogation")
        resp = HttpResponse(
            buf.getvalue(),
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ),
        )
        resp["Content-Disposition"] = f'attachment; filename="{safe}.docx"'
        return resp

    @action(detail=True, methods=["post"], name="Start quick form response")
    def start(self, request, pk):
        """Mark the response as started and notify the respondents. Idempotent
        on the timestamp; notifications are sent on every call."""
        from core.tasks import send_quick_form_started_notification

        response = self.get_object()
        if response.status != QuickFormResponse.Status.DRAFT:
            return Response(
                {"error": "responseNotInProgress"}, status=status.HTTP_400_BAD_REQUEST
            )
        if response.started_at is None:
            response.started_at = timezone.now()
            response.save(update_fields=["started_at"])
        transaction.on_commit(
            lambda pk=response.pk: send_quick_form_started_notification(pk)
        )
        return Response(QuickFormResponseReadSerializer(response).data)

    # (from, to) -> config, the whole lifecycle in one table.
    #   check_completion: every visible required question must be answered
    #   observation: "clear" drops it, "optional" keeps it
    #   resolution: written to `resolution` when the request closes
    #   actor: who may drive it — "requester" transitions are also reachable
    #          through the audience-scoped MyRequestViewSet
    #   unlocks: hands authoring back to the requester
    TRANSITIONS = {
        ("draft", "submitted"): {
            "check_completion": True,
            "observation": "clear",
            "actor": "requester",
        },
        # Claiming is optional: a quick decision should not require it first.
        ("submitted", "in_review"): {"observation": "optional", "actor": "reviewer"},
        ("submitted", "closed"): {"observation": "optional", "actor": "reviewer"},
        ("submitted", "draft"): {
            "observation": "optional",
            "actor": "reviewer",
            "unlocks": True,
        },
        ("in_review", "closed"): {"observation": "optional", "actor": "reviewer"},
        ("in_review", "draft"): {
            "observation": "optional",
            "actor": "reviewer",
            "unlocks": True,
        },
        # Release: back to the open queue, assignee cleared.
        ("in_review", "submitted"): {"observation": "optional", "actor": "reviewer"},
    }

    # Reject is the reviewer's act, drop is the requester's; neither substitutes for
    # the other, so they are separate resolutions on the same closing transition.
    #: What a *reviewer* may put on a closing transition. The model defines four
    #: resolutions, but only two are a person's to choose here: `DROPPED` belongs to the
    #: requester and is set by `MyRequestViewSet.drop`, and `AUTO` means no person
    #: decided, so a person selecting it would be a lie in the register.
    REVIEWER_RESOLUTIONS = {
        QuickFormResponse.Resolution.ACCEPTED,
        QuickFormResponse.Resolution.REJECTED,
    }

    def _deciding_denied(self, request, response):
        """Error Response when this person may not decide, else None."""
        if not RoleAssignment.is_access_allowed(
            user=request.user,
            perm=Permission.objects.get(codename="approve_quickformresponse"),
            folder=response.folder,
        ):
            return Response(
                {"error": "approvalPermissionRequired"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if response.is_requester(request.user) and not _self_validation_allowed(
            response
        ):
            return Response(
                {"error": "selfValidationNotAllowed"},
                status=status.HTTP_403_FORBIDDEN,
            )
        return None

    @action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request, pk):
        from core.cel_service import evaluate_quick_form
        from core.tasks import (
            send_quick_form_reopened_notification,
            send_quick_form_submitted_notification,
        )

        response = self.get_object()
        new_status = request.data.get("status")
        if new_status not in QuickFormResponse.Status.values:
            return Response(
                {"error": "invalidStatus"}, status=status.HTTP_400_BAD_REQUEST
            )
        config = self.TRANSITIONS.get((response.status, new_status))
        if config is None:
            return Response(
                {
                    "error": "invalidTransition",
                    "from": response.status,
                    "to": new_status,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if config.get("actor") == "reviewer":
            denied = self._deciding_denied(request, response)
            if denied is not None:
                return denied
        elif config.get("actor") == "requester" and not response.is_requester(
            request.user
        ):
            # Folder rights let a reviewer read and route a request, not put it forward
            # on someone else's behalf.
            return Response(
                {"error": "onlyRequesterCanSubmit"}, status=status.HTTP_403_FORBIDDEN
            )
        evaluation = None
        if config.get("check_completion"):
            evaluation = evaluate_quick_form(response, persist=True)
            if not evaluation["progress"]["complete"]:
                return Response(
                    {
                        "error": "responseIncomplete",
                        "progress": evaluation["progress"],
                        "missing_required": evaluation["missing_required"],
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        observation = request.data.get("observation")
        if config.get("observation") == "clear":
            response.observation = None
        elif observation is not None:
            response.observation = observation

        resolution = request.data.get("resolution") or ""
        overrides = request.data.get("overrides") or {}
        planned = None
        if new_status == QuickFormResponse.Status.CLOSED:
            if resolution not in self.REVIEWER_RESOLUTIONS:
                return Response(
                    {
                        "error": "resolutionRequired",
                        "choices": sorted(self.REVIEWER_RESOLUTIONS),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if resolution == QuickFormResponse.Resolution.ACCEPTED:
                from core.quick_form_apply import (
                    blocking_reason,
                    plan,
                    subject_not_created,
                )

                if not isinstance(overrides, dict):
                    return Response(
                        {"error": "invalidOverride"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                planned = plan(response, request.user, overrides)
                reason = subject_not_created(planned)
                if reason:
                    return Response(
                        {"error": "subjectNotCreated", "reason": reason},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if reason := blocking_reason(planned):
                    return Response(
                        {"error": reason}, status=status.HTTP_400_BAD_REQUEST
                    )
                for item in planned:
                    proposal = item["proposal"]
                    if (
                        item["target"] in overrides
                        and not proposal.ok
                        and proposal.reason != "targetNotApplicable"
                    ):
                        return Response(
                            {
                                "error": "invalidOverride",
                                "target": item["target"],
                                "reason": proposal.reason,
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
            response.resolution = resolution
        elif response.resolution:
            # Reopening clears the verdict: the request is live again.
            response.resolution = ""

        previous_status = response.status
        response.status = new_status
        update_fields = ["status", "resolution", "observation", "updated_at"]

        if new_status == QuickFormResponse.Status.CLOSED:
            # Who actually decided, as opposed to who picked it up: an exception raised
            # from this request needs an approver, and `assignee` is optional.
            response.decided_by = request.user
            update_fields.append("decided_by")
        elif response.decided_by_id is not None:
            # Reopened: the verdict is withdrawn, so its author is too.
            response.decided_by = None
            update_fields.append("decided_by")

        if new_status == QuickFormResponse.Status.IN_REVIEW:
            claimer = Actor.objects.filter(
                user=request.user, entity__isnull=True
            ).first()
            if claimer is not None:
                response.assignee = claimer
                update_fields.append("assignee")
        elif (
            response.status != QuickFormResponse.Status.CLOSED
            and response.assignee_id is not None
        ):
            # Released or sent back: nobody is working it any more.
            response.assignee = None
            update_fields.append("assignee")

        # A release (`in_review -> submitted`) is not a submission: recording the
        # reviewer as `submitted_by` would bar them from ever deciding it.
        is_real_submission = (
            new_status == QuickFormResponse.Status.SUBMITTED
            and previous_status == QuickFormResponse.Status.DRAFT
        )
        if is_real_submission:
            response.submitted_at = timezone.now()
            # Who pressed submit, not who created the row: the two differ whenever a
            # response is reassigned, and the reviewer set is derived against it.
            response.submitted_by = request.user
            update_fields += ["submitted_at", "submitted_by"]
            update_fields += freeze_facts(response)
            sla_due = _outcome_sla_due_date(response)
            # Most urgent wins, and an outcome never loosens a date a human set.
            if sla_due is not None and (
                response.due_date is None or sla_due < response.due_date
            ):
                response.due_date = sla_due
                update_fields.append("due_date")
        elif new_status == QuickFormResponse.Status.DRAFT:
            # Sent back: the pages read the subject live again until resubmitted.
            response.facts_snapshot = None
            update_fields.append("facts_snapshot")
        on_accept = None
        with transaction.atomic():
            response.save(update_fields=update_fields)
            if (
                new_status == QuickFormResponse.Status.CLOSED
                and response.resolution == QuickFormResponse.Resolution.ACCEPTED
            ):
                from core.quick_form_apply import apply_on_accept

                on_accept = apply_on_accept(response, request.user, overrides, planned)
                if reason := subject_not_created(planned):
                    transaction.set_rollback(True)
                    return Response(
                        {"error": "subjectNotCreated", "reason": reason},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if reason := blocking_reason(planned):
                    transaction.set_rollback(True)
                    return Response(
                        {"error": reason}, status=status.HTTP_400_BAD_REQUEST
                    )

        if is_real_submission:
            emit_quick_form_submitted(response)
            on_accept = _close_on_submit(response, request.user, evaluation)
            if on_accept is None:
                transaction.on_commit(
                    lambda pk=response.pk: send_quick_form_submitted_notification(pk)
                )
        elif new_status == QuickFormResponse.Status.CLOSED:
            # The decision is the interesting moment: `resolution` is on the payload, so
            # a workflow waits for "accepted" rather than for "no longer open".
            emit_quick_form_event(response, "closed")
        elif (
            new_status == QuickFormResponse.Status.DRAFT
            and response.started_at is not None
        ):
            transaction.on_commit(
                lambda pk=response.pk: send_quick_form_reopened_notification(pk)
            )
        data = QuickFormResponseReadSerializer(
            response, context={"request": request}
        ).data
        if on_accept is not None:
            data = {**data, "on_accept": on_accept}
        return Response(data)

    @action(detail=True, methods=["get"], url_path="accept-preview")
    def accept_preview(self, request, pk):
        """What accepting would write through the publication's targets, for
        this reviewer: proposed values, or why a target would write nothing."""
        from core.quick_form_apply import plan, serialize_plan

        response = self.get_object()
        return Response(serialize_plan(plan(response, request.user), request.user))
