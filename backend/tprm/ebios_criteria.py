"""An entity's EBIOS RM criteria, their criticality and their history."""

from tprm.models import Entity, EntityEbiosCriteriaChange, TierSource

FIELDS = {
    "dependency": "default_dependency",
    "penetration": "default_penetration",
    "maturity": "default_maturity",
    "trust": "default_trust",
}
#: The model defaults: criteria never rated.
UNRATED = {"dependency": 0, "penetration": 0, "maturity": 1, "trust": 1}


def criteria_of(entity: Entity) -> dict[str, int]:
    return {name: getattr(entity, field) for name, field in FIELDS.items()}


def criticality(criteria: dict[str, int]) -> float:
    """(dependency × penetration) ÷ (maturity × trust), as on the entity list."""
    divisor = criteria["maturity"] * criteria["trust"]
    if not divisor:
        return 0.0
    return round(criteria["dependency"] * criteria["penetration"] / divisor, 2)


def record_change(
    entity: Entity,
    previous: dict[str, int] | None,
    *,
    source: str = TierSource.MANUAL,
    user=None,
    response=None,
) -> EntityEbiosCriteriaChange | None:
    """Appends a history row when the criteria differ from `previous`."""
    current = criteria_of(entity)
    if current == previous:
        return None
    return EntityEbiosCriteriaChange.objects.create(
        entity=entity,
        criteria=current,
        previous_criteria=previous or {},
        criticality=criticality(current),
        previous_criticality=criticality(previous) if previous else None,
        source=source,
        response=response,
        changed_by=user if getattr(user, "is_authenticated", False) else None,
    )
