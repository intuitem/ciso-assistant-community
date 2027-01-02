"""`entity.ebios_criteria`: an accepted response sets its vendor's EBIOS RM
stakeholder criteria, the defaults new stakeholders of a study start from.

Config (on the form's `on_accept` entry), each criterion naming the number rule
that gives it; list only the criteria the form rates:

    dependency: dependency       # 0-4
    penetration: penetration     # 0-4
    maturity: maturity           # 1-4
    trust: trust                 # 1-4

A criterion whose rule has no value is left as it is. A value that is not a
whole number in its range refuses the whole write.
"""

from django.utils.translation import gettext as _

from core.quick_form_targets import Proposal, Target, register

# criterion -> (entity field, lowest, highest)
CRITERIA = {
    "dependency": ("default_dependency", 0, 4),
    "penetration": ("default_penetration", 0, 4),
    "maturity": ("default_maturity", 1, 4),
    "trust": ("default_trust", 1, 4),
}


def _labels() -> dict[str, str]:
    return {
        "dependency": _("Dependency"),
        "penetration": _("Penetration"),
        "maturity": _("Maturity"),
        "trust": _("Trust"),
    }


def _display(values: dict) -> str:
    labels = _labels()
    return " · ".join(
        f"{labels[name]} {values[name]}" for name in CRITERIA if name in values
    )


def current_assessment(entity):
    """The accepted response the entity's criteria still come from, or None."""
    from django.contrib.contenttypes.models import ContentType

    from core.models import QuickFormApplication

    application = (
        QuickFormApplication.objects.filter(
            target=EntityEbiosCriteriaTarget.key,
            subject_content_type=ContentType.objects.get_for_model(entity),
            subject_object_id=entity.pk,
        )
        .select_related("response")
        .first()
    )
    if application is None:
        return None
    written = application.new_value or {}
    if any(
        getattr(entity, CRITERIA[name][0]) != level for name, level in written.items()
    ):
        return None
    return application


def _number_rules(quick_form) -> set[str]:
    return {
        rule["ref_id"]
        for rule in quick_form.outcomes_definition or []
        if rule.get("ref_id") and rule.get("kind") == "number"
    }


def _level(value, lowest: int, highest: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if float(value) != int(value) or not lowest <= value <= highest:
        return None
    return int(value)


@register
class EntityEbiosCriteriaTarget(Target):
    key = "entity.ebios_criteria"
    subject_model = "tprm.Entity"
    permission = "change_entity"
    label = "ebiosRmDefaults"
    effect = "effectEntityEbiosCriteria"
    needs_required_answers = True

    def validate_config(self, config, quick_form) -> list[str]:
        if not isinstance(config, dict) or not config:
            return ["criteriaRequired"]
        errors = []
        if set(config) - set(CRITERIA):
            errors.append("criterionUnknown")
        numeric = _number_rules(quick_form)
        for name in set(config) & set(CRITERIA):
            if not isinstance(config[name], str) or config[name] not in numeric:
                errors.append("criterionRuleNotNumeric")
        return sorted(set(errors), key=errors.index)

    def current(self, subject):
        values = {name: getattr(subject, spec[0]) for name, spec in CRITERIA.items()}
        return values, _display(values)

    def resolve(self, response, config, override=None) -> Proposal:
        if override:
            return Proposal.refuse("overrideUnsupported")
        quick_form = getattr(response, "quick_form", None)
        if quick_form is not None and self.validate_config(config, quick_form):
            return Proposal.refuse("criteriaSetupInvalid")
        computed = response.computed_values or {}
        values = {}
        for name, (_field, lowest, highest) in CRITERIA.items():
            rule = config.get(name)
            if rule is None or computed.get(rule) is None:
                continue
            level = _level(computed[rule], lowest, highest)
            if level is None:
                return Proposal.refuse("criterionOutOfRange")
            values[name] = level
        if not values:
            return Proposal.refuse("criteriaNotRated")
        return Proposal(ok=True, value=values, display=_display(values))

    def apply(self, subject, proposal, *, response, user) -> None:
        fields = []
        for name, level in proposal.value.items():
            field = CRITERIA[name][0]
            setattr(subject, field, level)
            fields.append(field)
        subject.save(update_fields=[*fields, "updated_at"])
