"""Supervised actions: workflows a person runs against one object.

The reactive path decides for itself — an event fires, the rules read the answers,
something happens unattended. This is the other half: a reviewer who has read a
request presses a button and a named sequence runs on it. The decision is the
person's; the workflow is their hands.

A manual trigger declares what it applies to:

    trigger_config:
      type: manual
      applies_to:
        model: quick_form_response
        outcome: ciso_approval      # optional — offer it only when this fired

`outcome` is what makes the button a *suggestion* rather than a menu: the answers
select which sequences are worth offering, and the reviewer chooses.
"""

from django.db.models import OuterRef, Q, Subquery
from django.db.models.fields.json import KT

from .models import WorkflowNode, WorkflowVersion


def _requester_emails(obj) -> str:
    """Who to tell about a request, as `send_email` wants them: comma-separated.

    Same notion of "the asking side" as `QuickFormResponse.is_requester` — the
    submitter plus the respondents — so a notification cannot reach someone the
    request does not consider its owner. Team and entity actors have no address of
    their own and are skipped; a workflow that needs them should address a group.
    """
    emails = []
    if obj.submitted_by_id and obj.submitted_by.email:
        emails.append(obj.submitted_by.email)
    for actor in obj.respondents.select_related("user").all():
        email = getattr(actor.user, "email", "") if actor.user_id else ""
        if email:
            emails.append(email)
    seen = set()
    return ",".join(e for e in emails if not (e in seen or seen.add(e)))


#: Object kinds a supervised action may target. Keyed by the string an author
#: writes in `applies_to.model`; the value reads the object's outcome refs so a
#: trigger can be narrowed to the classifications it is meant for.
SUPERVISED_TARGETS = {
    "quick_form_response": {
        "label": "Quick form response",
        "outcomes": lambda obj: [
            ref for ref in (obj.outcome_refs or "").split(",") if ref
        ],
        #: Seeded into the run, but only for variables the workflow declares.
        "variables": lambda obj: {
            "request_id": str(obj.id),
            "request_ref": obj.ref_id or "",
            "outcomes": obj.outcome_refs or "",
            "requester_emails": _requester_emails(obj),
        },
    },
}


def _manual_entry_nodes(version):
    return [
        node
        for node in version.nodes.all()
        if node.type == WorkflowNode.Type.TRIGGER
        and (node.trigger_config or {}).get("type") == WorkflowNode.TriggerType.MANUAL
    ]


def _display_name(user):
    if user is None:
        return None
    return f"{user.first_name} {user.last_name}".strip() or user.email


def _last_runs(obj, model_key, entry_node_ids, single_button_workflow_ids):
    """Most recent manual run of each entry node against `obj`, in one query.

    Keyed by (workflow, node ref): a workflow may offer several buttons, and the
    ref is what a node keeps from one version to the next. Runs started before the
    ref was recorded count, under a None ref, where the workflow has a single button.
    """
    if not entry_node_ids:
        return {}
    from .models import WorkflowInstance

    # The database keeps the newest run per button: a long history is not loaded.
    newest = (
        WorkflowInstance.objects.annotate(entry_ref=KT("payload__entry_ref"))
        .filter(
            Q(entry_ref=OuterRef("ref"))
            | Q(entry_ref__isnull=True, workflow_id__in=single_button_workflow_ids),
            workflow_id=OuterRef("version__workflow_id"),
            trigger=WorkflowInstance.Trigger.MANUAL,
            payload__model=model_key,
            payload__id=str(obj.id),
        )
        .order_by("-created_at", "-pk")
        .values("pk")[:1]
    )
    instances = (
        WorkflowInstance.objects.filter(
            pk__in=WorkflowNode.objects.filter(pk__in=entry_node_ids)
            .annotate(newest_run=Subquery(newest))
            .values("newest_run")
        )
        .select_related("initiated_by")
        .defer("variables", "node_outputs")
    )
    return {
        (str(instance.workflow_id), instance.payload.get("entry_ref")): {
            "at": instance.created_at.isoformat(),
            "by": _display_name(instance.initiated_by),
            "status": instance.status,
        }
        for instance in instances
    }


def suggested_actions(obj, model_key, folder_ids, include_last_run=False):
    """Published manual workflows offered for `obj`, newest first.

    Narrowed three ways: the trigger must name this object kind, the workflow must
    live in a folder the object is inside, and an `outcome` on the trigger must be
    one the object actually fired.
    """
    target = SUPERVISED_TARGETS.get(model_key)
    if target is None:
        return []
    fired = set(target["outcomes"](obj))
    versions = (
        WorkflowVersion.objects.filter(
            status=WorkflowVersion.Status.PUBLISHED,
            is_active=True,
            workflow__is_active=True,
            workflow__folder_id__in=folder_ids,
        )
        .select_related("workflow")
        .prefetch_related("nodes")
    )
    offered = []
    entry_refs = {}
    single_button_workflow_ids = []
    for version in versions:
        buttons = [
            node
            for node in _manual_entry_nodes(version)
            if ((node.trigger_config or {}).get("applies_to") or {}).get("model")
            == model_key
        ]
        # Counted before the outcomes narrow them: the other button may have run.
        if len(buttons) == 1:
            single_button_workflow_ids.append(version.workflow_id)
        for node in buttons:
            applies = node.trigger_config["applies_to"]
            wanted = applies.get("outcome")
            if wanted and wanted not in fired:
                continue
            entry_refs[str(node.id)] = node.ref
            offered.append(
                {
                    "workflow": str(version.workflow_id),
                    "version": str(version.id),
                    "entry_node": str(node.id),
                    "name": version.workflow.name,
                    "description": version.workflow.description,
                    "label": node.label or version.workflow.name,
                    # Present when the button is offered because of an outcome,
                    # so the UI can say why it is being suggested.
                    "because": wanted or None,
                }
            )
    if include_last_run and offered:
        runs = _last_runs(obj, model_key, list(entry_refs), single_button_workflow_ids)
        for action in offered:
            workflow_id, ref = action["workflow"], entry_refs[action["entry_node"]]
            action["last_run"] = runs.get((workflow_id, ref)) or runs.get(
                (workflow_id, None)
            )
    return offered


def run_supervised_action(obj, model_key, version, entry_node, user):
    """Start a manual run against `obj`. Seeds only the variables the workflow
    declares, so a sequence takes what it asked for and nothing else."""
    from .engine import trigger_instance

    target = SUPERVISED_TARGETS[model_key]
    declared = set(version.variables.values_list("key", flat=True))
    seeded = {k: v for k, v in target["variables"](obj).items() if k in declared}
    return trigger_instance(
        version,
        trigger="manual",
        initiated_by=user,
        entry_node=entry_node,
        initial_variables=seeded,
        payload={"model": model_key, "id": str(obj.id), "entry_ref": entry_node.ref},
    )
