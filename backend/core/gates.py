"""Journey steps that wait for an approval: `kind: gate`.

The request is an ordinary ValidationFlow. Nothing here acts on a flow that no
step points to.
"""

import uuid
from collections import defaultdict

from django.contrib.auth.models import Permission
from django.db.models import F
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from rest_framework.exceptions import PermissionDenied, ValidationError

from core.asset_tiers import replan
from core.models import (
    Asset,
    PresetJourneyStep,
    StageApprover,
    Team,
    ValidationFlow,
    ValidationStage,
)
from global_settings.utils import general_setting_is_enabled
from iam.models import RoleAssignment, User

Status = PresetJourneyStep.Status
OPEN_STATUSES = (Status.NOT_STARTED, Status.IN_PROGRESS)


def lock(steps) -> list[PresetJourneyStep]:
    """Lock gates with their requests. Always the request first, as a decision does:
    the other way round, the two would wait for each other."""
    flows = ValidationFlow.objects.select_for_update().in_bulk(
        [pk for pk in steps.values_list("validation_flow", flat=True) if pk]
    )
    locked = list(steps.select_for_update())
    for step in locked:
        if step.validation_flow_id and step.validation_flow_id not in flows:
            # Another request was sent in between.
            raise ValidationError({"status": "journeyGateAwaitingApproval"})
        step.validation_flow = flows.get(step.validation_flow_id)
    return locked


def last_decision(flow) -> StageApprover | None:
    # Not from the events: they are written after the flow's status is saved.
    stage = flow.latest_stage
    return stage and (
        stage.approvers.filter(decided_by__isnull=False)
        .select_related("decided_by")
        .order_by("-decided_at")
        .first()
    )


@receiver(post_save, sender=ValidationFlow, dispatch_uid="gate_follows_request")
def follow_request(sender, instance, created, raw=False, **kwargs):
    """An approval closes the step; any other outcome leaves or puts it back in
    progress. A skipped step stays skipped."""
    if raw or created:
        return
    accepted = instance.status == ValidationFlow.Status.ACCEPTED
    steps = (
        PresetJourneyStep.objects.select_for_update()
        .filter(validation_flow=instance)
        .exclude(status__in=[Status.SKIPPED, Status.NOT_APPLICABLE])
    )
    for step in steps:
        if accepted and step.status == Status.DONE:
            # Later changes, such as a new approver, do not move the approval's date.
            continue
        decision = last_decision(instance) if accepted else None
        step.status = Status.DONE if accepted else Status.IN_PROGRESS
        step.completed_at = decision and decision.decided_at
        step.completed_by = decision and decision.decided_by
        step.save(
            update_fields=["status", "completed_at", "completed_by", "updated_at"]
        )
        if not instance.is_open:
            _refit(step)


@receiver(pre_delete, sender=ValidationFlow, dispatch_uid="gate_reopens")
def reopen_step(sender, instance, **kwargs):
    # Before the deletion: SET_NULL has already cut the link in post_delete.
    # The request first, see `lock`.
    ValidationFlow.objects.select_for_update().filter(pk=instance.pk).first()
    for step in PresetJourneyStep.objects.select_for_update().filter(
        validation_flow=instance
    ):
        step.validation_flow = None
        if step.status in (Status.IN_PROGRESS, Status.DONE):
            step.status = Status.NOT_STARTED
            step.completed_at = step.completed_by = None
        step.save()
        _refit(step)


def release(steps, folder, user) -> None:
    """Before deleting `steps`, in the same transaction: whoever could not skip or
    reopen a gate cannot delete it either, and nobody has to answer its request any
    more."""
    gates = steps.filter(kind=PresetJourneyStep.Kind.GATE)
    if gates.exclude(
        status=Status.NOT_APPLICABLE
    ).exists() and not RoleAssignment.is_access_allowed(
        user=user, perm=Permission.objects.get(codename="change_folder"), folder=folder
    ):
        raise PermissionDenied({"error": "journeyGateDeleteNotAllowed"})
    for step in lock(gates):
        flow = step.validation_flow
        if flow and flow.is_open:
            flow.close_unanswered(ValidationFlow.Status.DROPPED)


def _refit(step) -> None:
    """A gate kept only for its request may have been replaced by a stricter one."""
    project = step.journey.project
    if project and project.main_asset:
        replan(project.main_asset)


def open_earlier_steps(step) -> list[dict]:
    return [
        {
            "id": str(earlier.pk),
            "title": earlier.get_title_translated,
            "phase": earlier.get_phase_translated,
            "status": earlier.status,
        }
        for earlier in step.journey.steps.filter(
            order__lt=step.order, status__in=OPEN_STATUSES
        )
    ]


def _linked_ids(journey) -> dict[type, set]:
    """The project's main asset and the objects linked to the steps, by model."""
    from core.urls import router

    models = {prefix: viewset for prefix, viewset, _ in router.registry}
    steps = list(journey.steps.prefetch_related("produced_links__content_type"))
    found = defaultdict(set)
    if journey.project and journey.project.main_asset_id:
        found[Asset].add(journey.project.main_asset_id)
    for step in steps:
        for link in step.produced_links.all():
            found[link.content_type.model_class()].add(link.object_id)
        model = getattr(models.get(step.target_model), "model", None)
        if model and step.target_ref:
            try:
                target = uuid.UUID(step.target_ref)
            except ValueError:
                continue
            found[model._meta.concrete_model].add(target)
    found.pop(None, None)
    return found


def linked_work(journey) -> dict[str, set]:
    """What a gate signs off, by validation item type."""
    found = _linked_ids(journey)
    work = {}
    for name in ValidationFlow.ITEM_TYPES:
        if pks := found.get(ValidationFlow.item_model(name)._meta.concrete_model):
            work[name] = set(
                ValidationFlow.item_queryset(name)
                .filter(pk__in=pks)
                .values_list("pk", flat=True)
            )
    return {name: pks for name, pks in work.items() if pks}


def not_covered(journey, user) -> dict:
    """Linked work of a type no request can hold, such as documents and tasks: what
    `user` may view, and how much they may not."""
    types = {
        ValidationFlow.item_model(name)._meta.concrete_model
        for name in ValidationFlow.ITEM_TYPES
    }
    visible, hidden = [], 0
    for model, pks in _linked_ids(journey).items():
        if model in types:
            continue
        for obj in model.objects.filter(pk__in=pks):
            try:
                readable = RoleAssignment.is_object_readable(user, model, obj.pk)
            except NotImplementedError:
                readable = False
            if readable:
                visible.append(
                    {
                        "model": model._meta.model_name,
                        "id": str(obj.pk),
                        "str": str(obj),
                    }
                )
            else:
                hidden += 1
    return {"not_covered": visible, "not_covered_hidden": hidden}


def split_visible(work, viewable_ids) -> tuple[dict[str, list], int]:
    """The objects of `work` the user may view, and how many they may not."""
    visible, hidden = {}, 0
    for name, pks in work.items():
        objects = list(
            ValidationFlow.item_queryset(name)
            .filter(pk__in=pks)
            .filter(pk__in=viewable_ids(ValidationFlow.item_model(name)))
        )
        hidden += len(pks) - len(objects)
        if objects:
            visible[name] = objects
    return visible, hidden


def describe(work) -> list[dict]:
    return [
        {"type": name, "id": str(obj.pk), "str": str(obj)}
        for name, objects in work.items()
        for obj in objects
    ]


def left_out(flow, journey) -> dict[str, set]:
    """Linked work that is not part of the request."""
    asked = flow.linked_objects
    rest = {
        name: pks - {obj.pk for obj in asked[name]}
        for name, pks in linked_work(journey).items()
    }
    return {name: pks for name, pks in rest.items() if pks}


def default_stages(step) -> list[dict]:
    """The approvers an administrator set for this gate: those of the closest domain,
    else the default. Empty when the requester chooses."""
    preset = step.journey.preset
    rules = preset and preset.default_approvers.get(step.key)
    if not rules:
        return []
    for folder in step.journey.folder.get_parent_folders(include_self=True):
        if stages := rules["domains"].get(str(folder.pk)):
            return stages
    return rules["stages"]


def default_approvers(step, requester) -> list[dict]:
    """`default_stages` without those who cannot decide this request, where one
    approver is enough. A stage may end up empty: nobody can approve."""
    barred = (
        set() if general_setting_is_enabled("allow_self_validation") else {requester.pk}
    )

    def can_decide(approver):
        if "user" in approver:
            people = User.objects.filter(pk=approver["user"])
        else:
            team = Team.objects.filter(pk=approver["team"]).first()
            people = team.get_users() if team else []
        return any(user.is_active and user.pk not in barred for user in people)

    return [
        stage
        if stage["mode"] == ValidationStage.Mode.ALL
        else stage | {"approvers": [a for a in stage["approvers"] if can_decide(a)]}
        for stage in default_stages(step)
    ]


def approver_ids(stages) -> dict[str, set]:
    return {
        kind: {a[kind] for s in stages for a in s["approvers"] if kind in a}
        for kind in ("user", "team")
    }


def name_approvers(stages) -> list[dict]:
    """The stages with the names of their approvers."""
    ids = approver_ids(stages)
    names = {
        str(obj.pk): str(obj)
        for model, kind in ((User, "user"), (Team, "team"))
        for obj in model.objects.filter(pk__in=ids[kind])
    }
    return [
        stage
        | {
            "approvers": [
                names[pk]
                for a in stage["approvers"]
                for pk in a.values()
                if pk in names
            ]
        }
        for stage in stages
    ]


def suggested_approver(step, user) -> dict | None:
    """The project's sponsor, when `user` could pick them."""
    project = step.journey.project
    if step.tiers == ["critical"] or project is None or project.sponsor is None:
        return None
    sponsor = project.sponsor.specific
    if not isinstance(sponsor, (User, Team)) or not all(
        RoleAssignment.is_object_readable(user, type(obj), obj.pk)
        for obj in (project, sponsor)
    ):
        return None
    if isinstance(sponsor, User) and (
        not sponsor.is_active
        # As the approver picker, which would not offer them.
        or not RoleAssignment.users_with_permission_anywhere(
            Permission.objects.filter(codename="approve_riskacceptance")
        )
        .filter(pk=sponsor.pk)
        .exists()
        or (sponsor == user and not general_setting_is_enabled("allow_self_validation"))
    ):
        return None
    return {
        "type": "team" if isinstance(sponsor, Team) else "user",
        "id": str(sponsor.pk),
        "str": str(sponsor),
    }


def tier_changes(journey) -> list[dict]:
    """Changes of the main asset's tier since the journey started, latest first."""
    asset = journey.project and journey.project.main_asset
    if not asset:
        return []
    return [
        {
            "from": str(change.previous_tier),
            "to": str(change.tier),
            "changed_by": str(change.changed_by) if change.changed_by else None,
            "note": change.note,
            "source": change.source,
            "at": change.created_at.isoformat(),
        }
        for change in asset.tier_changes.filter(
            created_at__gt=journey.applied_at, previous_tier__isnull=False
        )
        .exclude(tier=F("previous_tier"))
        .select_related("tier", "previous_tier", "changed_by")
    ]
