from django.db import transaction
from django.utils import timezone

from core.models import Asset, AssetTierChange, PresetJourney, PresetJourneyStep


def replan(asset: Asset) -> None:
    """Fit the journeys of the asset's projects to its tier. Only steps nobody
    started change: done and in-progress work always stays."""
    if asset.security_tier is None:
        return
    Status = PresetJourneyStep.Status
    steps = PresetJourneyStep.objects.filter(
        journey__in=PresetJourney.objects.filter(project__main_asset=asset),
        status__in=[Status.NOT_STARTED, Status.NOT_APPLICABLE],
    )
    for step in steps:
        status = (
            Status.NOT_STARTED
            if not step.tiers or asset.security_tier.name in step.tiers
            else Status.NOT_APPLICABLE
        )
        if step.status != status:
            PresetJourneyStep.objects.filter(pk=step.pk, status=step.status).update(
                status=status, updated_at=timezone.now()
            )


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
