from core.models import StoredLibrary
from core.quick_form_targets import Proposal, Target, register
from library.preset_executor import PresetExecutor, step_applies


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

    def apply(self, subject, proposal, *, response, user) -> None:
        PresetExecutor(_stored_preset(proposal.value["preset"]), user).apply(
            folder_id=str(subject.folder_id),
            create_objects=False,
            apply_feature_flags=False,
            project=subject,
            outcomes=set(proposal.value["outcomes"]),
        )
