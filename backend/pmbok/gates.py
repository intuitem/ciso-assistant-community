from django.utils import timezone

from core.models import PresetJourneyStep, ValidationFlow
from pmbok.models import ResponsibilityAssignment

OPEN = (ValidationFlow.Status.SUBMITTED, ValidationFlow.Status.CHANGE_REQUESTED)


def gate_flow(step):
    flow_id = (step.target_params or {}).get("validation_flow")
    return ValidationFlow.objects.filter(pk=flow_id).first() if flow_id else None


def accountables(step):
    return ResponsibilityAssignment.objects.filter(
        activity_id=(step.target_params or {}).get("raci_activity"),
        role__code="A",
        actor__user__isnull=False,
    )


def accountable_user(step):
    assignment = (
        accountables(step).select_related("actor__user").order_by("created_at").first()
    )
    return assignment.actor.user if assignment else None


def is_accountable(step, user):
    return accountables(step).filter(actor__user=user).exists()


def gate_summary(step):
    flow = gate_flow(step)
    if flow is None:
        return None
    return {
        "id": str(flow.id),
        "ref_id": flow.ref_id,
        "status": flow.status,
        "approver": flow.approver.email if flow.approver else None,
    }


def sync_gate_steps(flow, new_status):
    if new_status == ValidationFlow.Status.ACCEPTED:
        status, completed_at, completed_by = (
            PresetJourneyStep.Status.DONE,
            timezone.now(),
            flow.approver,
        )
    elif new_status == ValidationFlow.Status.REVOKED:
        status, completed_at, completed_by = (
            PresetJourneyStep.Status.IN_PROGRESS,
            None,
            None,
        )
    else:
        return
    PresetJourneyStep.objects.filter(
        kind=PresetJourneyStep.Kind.GATE,
        target_params__validation_flow=str(flow.id),
    ).update(
        status=status,
        completed_at=completed_at,
        completed_by=completed_by,
        updated_at=timezone.now(),
    )
