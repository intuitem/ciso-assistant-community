from core.models import Answer, PresetJourneyStep, StoredLibrary
from core.quick_form_targets import Proposal, Target, register
from library.preset_executor import PresetExecutor, step_applies
from pmbok.models import Project, ResponsibilityMatrix, ResponsibilityMatrixActivity
from pmbok.serializers import (
    ProjectWriteSerializer,
    ResponsibilityMatrixWriteSerializer,
)


def _stored_preset(urn):
    stored = StoredLibrary.objects.filter(urn=urn).order_by("-version").first()
    return stored if stored and stored.content.get("preset") else None


def _steps(stored) -> list[dict]:
    return (stored.content["preset"].get("journey") or {}).get("steps") or []


@register
class ProjectJourneyTarget(Target):
    key = "project.journey"
    subject_model = "pmbok.Project"
    permission = "change_project"
    create_permission = "add_project"
    label = "journey"

    def validate_config(self, config, quick_form) -> list[str]:
        return [] if isinstance(config.get("preset"), str) else ["presetRequired"]

    def _setup_problem(self, stored, quick_form) -> str | None:
        if stored is None:
            return "presetNotFound"
        if quick_form is None:
            return None
        rules = {r.get("ref_id") for r in quick_form.outcomes_definition or []}
        used = {ref_id for s in _steps(stored) for ref_id in s.get("condition") or []}
        return "stepConditionUnknownOutcome" if used - rules else None

    def health(self, config, quick_form, cache=None) -> list[str]:
        problems = self.validate_config(config, quick_form)
        if problems:
            return problems
        problem = self._setup_problem(_stored_preset(config["preset"]), quick_form)
        return [problem] if problem else []

    def current(self, subject):
        journey = subject.journeys.first()
        return (str(journey.id), journey.name) if journey else (None, "")

    def resolve(self, response, config, override=None) -> Proposal:
        quick_form = getattr(response, "quick_form", None)
        if self.validate_config(config, quick_form):
            return Proposal.refuse("presetRequired")
        stored = _stored_preset(config["preset"])
        problem = self._setup_problem(stored, quick_form)
        if problem:
            return Proposal.refuse(problem)
        outcomes = sorted(response.computed_outcome or {})
        steps = [s for s in _steps(stored) if step_applies(s, set(outcomes))]
        if not steps:
            return Proposal.refuse("noStepApplies")
        return Proposal(
            ok=True,
            value={"preset": stored.urn, "outcomes": outcomes},
            display=f"{stored.name} ({len(steps)})",
            extra={"steps": [s["key"] for s in steps]},
        )

    def new_subject(self, response, config) -> Proposal:
        value = (
            Answer.objects.filter(
                response=response, question__urn=str(config.get("name_question"))
            )
            .values_list("value", flat=True)
            .first()
        )
        name = value.strip() if isinstance(value, str) else ""
        if not name:
            return Proposal.refuse("projectNameMissing")
        if Project.objects.filter(folder=response.folder, name=name).exists():
            return Proposal.refuse("projectNameTaken")
        return Proposal(ok=True, value={"name": name}, display=name)

    def create_subject(self, fields, response, user):
        serializer = ProjectWriteSerializer(
            data={"folder": str(response.folder_id), "kind": "project", **fields}
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    def apply(self, subject, proposal, *, response, user) -> None:
        journey = PresetExecutor(_stored_preset(proposal.value["preset"]), user).apply(
            folder_id=str(subject.folder_id),
            create_objects=False,
            apply_feature_flags=False,
            project=subject,
            outcomes=set(proposal.value["outcomes"]),
        )
        gates = journey.steps.filter(kind=PresetJourneyStep.Kind.GATE)
        if not gates:
            return
        matrix = subject.responsibility_matrices.first() or self._matrix(subject)
        for step in gates:
            activity, _ = ResponsibilityMatrixActivity.objects.get_or_create(
                matrix=matrix, name=step.title, defaults={"order": step.order}
            )
            step.target_params = {
                **(step.target_params or {}),
                "raci_activity": str(activity.id),
            }
            step.save(update_fields=["target_params"])

    def _matrix(self, project) -> ResponsibilityMatrix:
        serializer = ResponsibilityMatrixWriteSerializer(
            data={
                "folder": str(project.folder_id),
                "name": f"{project.name} RACI",
                "preset": ResponsibilityMatrix.Preset.RACI,
            }
        )
        serializer.is_valid(raise_exception=True)
        matrix = serializer.save()
        matrix.projects.add(project)
        return matrix
