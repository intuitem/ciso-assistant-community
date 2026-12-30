from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from core.models import (
    Asset,
    AssetTierChange,
    PresetJourney,
    PresetJourneyStep,
    Terminology,
)

Status = PresetJourneyStep.Status
# Built-in tiers only, strictest first. Custom ones have no order.
TIER_RANKS = {
    tier["name"]: rank
    for rank, tier in enumerate(Terminology.DEFAULT_ASSET_SECURITY_TIERS)
}


def replan(asset: Asset) -> None:
    """Fit the journeys of the asset's projects to its tier. Only steps nobody
    started change: done and in-progress work always stays. Gates have their own
    rules, see `_plan_gates`."""
    if asset.security_tier is None:
        return
    tier = asset.security_tier.name
    gates = defaultdict(list)
    for step in PresetJourneyStep.objects.filter(
        journey__in=PresetJourney.objects.filter(project__main_asset=asset)
    ).select_related("validation_flow"):
        if step.tiers and step.kind == PresetJourneyStep.Kind.GATE:
            gates[step.journey_id, step.phase].append(step)
        elif step.status in (Status.NOT_STARTED, Status.NOT_APPLICABLE):
            _set_status(
                step,
                Status.NOT_STARTED
                if not step.tiers or tier in step.tiers
                else Status.NOT_APPLICABLE,
            )
    for group in gates.values():
        _plan_gates(group, tier)


def _plan_gates(gates: list[PresetJourneyStep], tier: str) -> None:
    """The gates of one phase. An open gate is never removed because the tier was
    lowered, or people could drop their own sign-off: it stands in for the lower
    tier's one. A higher tier's gate replaces a lower one, unless that one is
    approved or waiting for an answer."""
    rank = TIER_RANKS.get(tier)
    needed = [gate for gate in gates if tier in gate.tiers]
    others = [gate for gate in gates if tier not in gate.tiers]

    def is_live(gate):
        return gate.status != Status.NOT_APPLICABLE

    if not any(is_live(gate) and _is_stricter(gate, rank) for gate in others):
        for gate in needed:
            if not is_live(gate):
                _set_status(gate, Status.NOT_STARTED)
    for gate in others:
        if (
            needed
            and _is_looser(gate, rank)
            and gate.status in (Status.NOT_STARTED, Status.IN_PROGRESS)
            and not (gate.validation_flow and gate.validation_flow.is_open)
        ):
            _set_status(gate, Status.NOT_APPLICABLE)


def _gate_ranks(gate) -> list[int] | None:
    ranks = [TIER_RANKS.get(name) for name in gate.tiers]
    return None if None in ranks else ranks


def _is_stricter(gate, rank) -> bool:
    ranks = _gate_ranks(gate)
    return rank is not None and ranks is not None and min(ranks) < rank


def _is_looser(gate, rank) -> bool:
    ranks = _gate_ranks(gate)
    return rank is not None and ranks is not None and min(ranks) > rank


def _set_status(step, status) -> None:
    if step.status != status:
        # Unless someone started the step or asked for its approval meanwhile.
        PresetJourneyStep.objects.filter(
            pk=step.pk, status=step.status, validation_flow=step.validation_flow_id
        ).update(status=status, updated_at=timezone.now())


@transaction.atomic
def set_asset_tier(
    asset: Asset,
    tier,
    *,
    source: str,
    user=None,
    note: str = "",
    value: float | None = None,
    response=None,
) -> AssetTierChange:
    """The only way an asset's security tier changes."""
    previous_id = (
        Asset.objects.select_for_update()
        .values_list("security_tier_id", flat=True)
        .get(pk=asset.pk)
    )
    asset.security_tier = tier
    asset.save(update_fields=["security_tier", "updated_at"])
    change = AssetTierChange.objects.create(
        asset=asset,
        tier=tier,
        previous_tier_id=previous_id,
        source=source,
        value=value,
        response=response,
        changed_by=user if getattr(user, "is_authenticated", False) else None,
        note=note,
    )
    replan(asset)
    return change
