"""The "Request approval" step: a run that waits for people to decide.

The request is a ValidationFlow, so approvers find it where they find every
other one. The step creates it and parks its token; closing the flow resumes
the run through the exit matching the decision.
"""

from datetime import timedelta
from itertools import islice

from django.db import transaction
from django.utils import timezone

from core.models import Actor, FlowEvent, Team, ValidationFlow, enough_people
from iam.models import RoleAssignment, User

from .actions import (
    UUID_RE,
    ActionError,
    DeferredTask,
    FatalActionError,
    _as_id_list,
    _authorize_creation_folder,
    _creation_folder,
    _identifier_q,
    _name_scope_folder_ids,
    _notify_approver,
    _render_context,
    _rows_for,
    json_loads_or_none,
    render,
)
from .models import (
    WorkflowInstance,
    WorkflowInstanceLog,
    WorkflowNode,
    WorkflowToken,
)

ACTION_TYPE = "request_approval"
DECIDE_PERMISSIONS = ("view_validationflow", "change_validationflow")

# Exit taken for each way the flow can close. Any other closure (withdrawn,
# deleted, revoked before the run resumed) is no decision: the step fails.
PORTS = {
    ValidationFlow.Status.ACCEPTED: "approved",
    ValidationFlow.Status.REJECTED: "rejected",
    ValidationFlow.Status.CHANGE_REQUESTED: "changes",
    ValidationFlow.Status.EXPIRED: "expired",
}


def is_approval(node) -> bool:
    return (
        node.type == WorkflowNode.Type.ACTION
        and (node.action_config or {}).get("type") == ACTION_TYPE
    )


def waiting_tokens(**filters):
    return WorkflowToken.objects.filter(
        status=WorkflowToken.Status.WAITING,
        current_node__type=WorkflowNode.Type.ACTION,
        current_node__action_config__type=ACTION_TYPE,
        **filters,
    )


# ---------- who decides ----------


def pin_approvers(config, folder) -> None:
    """Emails and team names become ids, which the builder's pickers need. A name that
    matches nobody, or several, stays: publishing reports it."""
    entries = [
        entry
        for stage in _dicts(config.get("stages"))
        for approver in _dicts(stage.get("approvers"))
        for entry in _dicts([approver, approver.get("fallback")])
    ]
    for entry in entries:
        for key, model in (("user", User), ("team", Team)):
            value = entry.get(key)
            if not isinstance(value, str) or not value or UUID_RE.match(value):
                continue
            found = model.objects.filter(
                _identifier_q(model, value),
                folder_id__in=_name_scope_folder_ids(folder),
            )[:2]
            if len(found) == 1:
                entry[key] = str(found[0].pk)


def _dicts(value) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def requester_of(instance):
    """Who is behind the run: whoever started it, or whose change or form did."""
    if instance.initiated_by:
        return instance.initiated_by
    # Only events carry a payload the server wrote: a webhook could name anyone.
    if instance.trigger != WorkflowInstance.Trigger.INTERNAL_EVENT:
        return None
    if email := instance.payload.get("actor_email"):
        return User.objects.filter(email=email).first()
    if pk := instance.payload.get("submitted_by"):
        return User.objects.filter(pk=pk).first()
    return None


class _Approvers:
    """Turns the step's approvers into users and teams who can really decide."""

    def __init__(self, instance, folder, links, requester):
        from global_settings.utils import general_setting_is_enabled

        self.instance = instance
        self.folder = folder
        self.links = links
        self.requester = requester
        self.context = _render_context(instance)
        self.reuse = general_setting_is_enabled("allow_same_validation_approver")
        self.self_approval = general_setting_is_enabled("allow_self_validation")

    def _can_decide(self, user) -> bool:
        from . import authz

        if user == self.requester and not self.self_approval:
            return False
        return all(
            authz.can(user, codename, self.folder) for codename in DECIDE_PERMISSIONS
        )

    @staticmethod
    def _users(approver):
        return approver.get_users() if isinstance(approver, Team) else [approver]

    def _people(self, approver, limit=None, able=None) -> set:
        found = filter(able or self._can_decide, self._users(approver))
        return {user.pk for user in islice(found, limit)}

    def _usable(self, approver) -> bool:
        return any(self._can_decide(user) for user in self._users(approver))

    def _sees_objects(self, user) -> bool:
        for name, rows in self.links.items():
            model = ValidationFlow.item_model(name)
            pks = {row.pk for row in rows}
            seen = model.objects.filter(
                pk__in=RoleAssignment.get_viewable_object_ids(user, model)
            ).filter(pk__in=pks)
            if seen.count() < len(pks):
                return False
        return True

    def _can_sign(self, user) -> bool:
        return self._can_decide(user) and self._sees_objects(user)

    def _signers(self, signatures, able=None) -> list[set]:
        """Who can give each signature. One person more than there are signatures always
        leaves one free: no need to check every member of a large team."""
        limit = len(signatures) + 1
        return [
            set().union(*(self._people(approver, limit, able) for approver in group))
            for group in signatures
        ]

    def _can_approve(self, approver, signatures) -> bool:
        """Can someone sign for `approver`, and the other signatures find theirs?"""
        if not signatures:
            return bool(self._people(approver, 1, self._can_sign))
        able = self._people(approver, len(signatures) + 1, self._can_sign)
        if not able:
            return False
        before = self._signers(signatures, self._can_sign)
        # Signatures that nobody could complete anyway do not rule anyone out.
        return enough_people([*before, able]) or not enough_people(before)

    def _find(self, model, value):
        try:
            rows = _rows_for(model, [value], self.instance, "approver")
        except ActionError:
            return None
        return rows[0] if rows else None

    def _fixed(self, spec):
        model, value = (
            (User, spec["user"]) if spec.get("user") else (Team, spec.get("team"))
        )
        approver = self._find(model, str(value or ""))
        if approver is None:
            raise ActionError(
                "request_approval: an approver no longer exists, or is outside "
                "this workflow's scope"
            )
        if not self._usable(approver):
            raise ActionError(
                f"request_approval: '{approver}' cannot decide validation flows in "
                f"'{self.folder}', or started this run and may not approve it"
            )
        return approver

    def _from_run(self, spec, earlier, signatures, beside):
        """The users and teams a run value names: ids, emails, team names, or the
        actors an object lists as its owners. The fallback, if none could approve.
        `beside` are the approvers who must approve the same stage too."""
        before = [] if self.reuse else signatures
        raw = render(spec["from"], self.context)
        value = json_loads_or_none(raw) if isinstance(raw, str) else raw
        if isinstance(value, dict):
            value = [value]
        if isinstance(value, list):
            value = [v.get("id") if isinstance(v, dict) else v for v in value]
        found = []
        for item in _as_id_list(value if value is not None else raw) or []:
            for model in (User, Team, Actor):
                if (row := self._find(model, item)) is not None:
                    found.append(row.user or row.team if model is Actor else row)
                    break
        usable = [
            a
            for a in found
            if a is not None
            and (self.reuse or a not in earlier)
            and self._can_approve(a, [*before, *([b] for b in beside if b != a)])
        ]
        return usable or [self._fixed(spec["fallback"])]

    def stages(self, specs) -> list[dict]:
        stages, earlier, signatures = [], set(), []
        for order, spec in enumerate(specs, start=1):
            every = spec.get("mode") == "all"
            # The fixed ones first: the others are chosen around them.
            approvers = [self._fixed(e) for e in spec["approvers"] if not e.get("from")]
            for entry in spec["approvers"]:
                if entry.get("from"):
                    beside = approvers if every else []
                    approvers += self._from_run(entry, earlier, signatures, beside)
            # Run data can name someone already asked: nobody decides two stages
            # unless the setting allows it.
            approvers = [
                a for a in dict.fromkeys(approvers) if self.reuse or a not in earlier
            ]
            name = str(render(spec.get("name") or "", self.context))[:200]
            if not approvers:
                raise FatalActionError(
                    f"request_approval: everyone asked at stage {order} already "
                    "decides an earlier one"
                )
            if every and not enough_people([self._people(a) for a in approvers]):
                raise FatalActionError(
                    f"request_approval: every approver of stage {order} must approve, "
                    "but there are not enough different people to do so"
                )
            earlier |= {a for a in approvers if isinstance(a, User)}
            signatures += [[a] for a in approvers] if every else [approvers]
            stages.append(
                {
                    "name": name,
                    "mode": spec.get("mode") or "any",
                    "approvers": [
                        {"team" if isinstance(a, Team) else "user": a}
                        for a in approvers
                    ],
                }
            )
        if (
            len(stages) > 1
            and not self.reuse
            and not enough_people(self._signers(signatures))
        ):
            raise FatalActionError(
                "request_approval: nobody can approve two stages, and these stages do "
                "not have enough different people"
            )
        return stages


# ---------- asking ----------


class ApprovalRequest(DeferredTask):
    """Parks the token on a validation flow instead of a background task."""

    def __init__(self, config, instance):
        self.config = config
        self.instance = instance

    def dispatch(self, token) -> None:
        from .engine import _log

        config, instance = self.config, self.instance
        context = _render_context(instance)
        folder = _creation_folder(instance)
        _authorize_creation_folder(ValidationFlow, folder, instance)
        days = config.get("deadline_days")
        message = str(render(config.get("message") or "", context))

        # Before the request exists: a missing object must not leave one behind.
        links = {}
        for item in config.get("objects") or []:
            links.setdefault(item["type"], []).extend(
                _rows_for(
                    ValidationFlow.item_model(item["type"]),
                    render(item["id"], context),
                    instance,
                    item["type"],
                )
            )
        if config.get("lock_on_accept"):
            for name in ValidationFlow.LOCKED_ON_ACCEPT:
                for row in links.get(name, []):
                    _authorize_creation_folder(
                        type(row), row.folder, instance, verb="change"
                    )
        requester = requester_of(instance)
        stages = _Approvers(instance, folder, links, requester).stages(config["stages"])

        flow = ValidationFlow.objects.create(
            folder=folder,
            request_notes=message,
            requester=requester,
            validation_deadline=timezone.localdate() + timedelta(days=int(days))
            if days
            else None,
            origin=ValidationFlow.Origin.WORKFLOW,
            workflow_token=token,
            lock_on_accept=bool(config.get("lock_on_accept")),
        )
        flow.set_stages(stages)
        for name, rows in links.items():
            flow.set_items(name, rows)
        FlowEvent.objects.create(
            validation_flow=flow,
            event_type=flow.status,
            event_actor=requester,
            event_notes=message or None,
            stage=flow.current_stage,
            folder=folder,
        )
        _notify_approver(flow)

        token.status = WorkflowToken.Status.WAITING
        token.save(update_fields=["status", "updated_at"])
        if instance.waiting_since is None:
            instance.waiting_since = timezone.now()
            instance.save(update_fields=["waiting_since", "updated_at"])
        _log(
            instance,
            WorkflowInstanceLog.EventType.TASK_WAITING,
            node=token.current_node,
            message=f"{flow.ref_id}: {', '.join(flow.current_approvers)}",
            data={"flow_id": str(flow.id)},
        )


# ---------- the answer ----------


def outcome(flow) -> dict:
    """What the following steps can read as {{nodes.<ref>.…}}."""
    closing = flow.events.filter(event_type=flow.status).first()
    actor = closing.event_actor if closing else None
    port = PORTS[flow.status]
    return {
        "decision": "changes_requested" if port == "changes" else port,
        "decided_by": actor.email if actor else None,
        "decided_at": closing.created_at.isoformat() if closing else None,
        "comment": (closing.event_notes if closing else None) or "",
        "flow_id": str(flow.id),
        "ref_id": flow.ref_id,
        "stages": [
            {
                "name": stage.name,
                "status": stage.status,
                "decisions": [
                    {
                        "approver": str(row),
                        "decision": row.decision,
                        "decided_by": row.decided_by.email if row.decided_by else None,
                        "decided_at": row.decided_at.isoformat()
                        if row.decided_at
                        else None,
                    }
                    for row in stage.approvers.select_related(
                        "user", "team", "decided_by"
                    )
                ],
            }
            for stage in flow.stages.all()
        ],
    }


def flow_identity(flow):
    """Who the run behind a request acts as. None once the run is gone."""
    from .engine import run_identity

    return run_identity(flow.workflow_token.instance) if flow.workflow_token else None


def resume_clock(instance) -> None:
    """Count the run's time again once no approval is awaited."""
    if instance.waiting_since and not waiting_tokens(instance=instance).exists():
        waited = timezone.now() - instance.waiting_since
        instance.waited_seconds += int(waited.total_seconds())
        instance.waiting_since = None
        instance.save(update_fields=["waited_seconds", "waiting_since", "updated_at"])


def drop_flows(flow_ids) -> None:
    """Withdraw the requests nobody has to answer any more."""
    with transaction.atomic():
        for flow in ValidationFlow.objects.select_for_update().filter(
            pk__in=flow_ids, status=ValidationFlow.Status.SUBMITTED
        ):
            flow.close_unanswered(ValidationFlow.Status.DROPPED)


def withdraw_requests(instance) -> None:
    """The run stopped: nobody should be asked on its behalf any more."""
    waiting = waiting_tokens(instance=instance).values("pk")
    flows = ValidationFlow.objects.filter(
        workflow_token__instance=instance, status=ValidationFlow.Status.SUBMITTED
    ).exclude(workflow_token__in=waiting)
    drop_flows(list(flows.values_list("pk", flat=True)))


# ---------- signals ----------


def flow_closed(sender, instance, raw=False, **kwargs):
    """A flow was decided, closed or deleted: wake the run that waits for it."""
    from .tasks import resume_approval_task

    token_id = instance.workflow_token_id
    if raw or not token_id:
        return
    if "created" in kwargs and instance.status == ValidationFlow.Status.SUBMITTED:
        return
    transaction.on_commit(lambda: resume_approval_task(str(token_id)), robust=True)


def token_deleted(sender, instance, **kwargs):
    """A deleted run withdraws its requests. After commit: creating rows during the
    cascade would leave them behind when the flow's domain is deleted too."""
    if instance.status != WorkflowToken.Status.WAITING:
        return
    flow_ids = list(instance.validation_flows.values_list("pk", flat=True))
    if flow_ids:
        transaction.on_commit(lambda: drop_flows(flow_ids), robust=True)
