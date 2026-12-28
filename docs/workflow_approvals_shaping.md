# Workflow engine: human in the loop (research, 2026-12-14)

Status: SHAPED. ValidationFlow reuse decided 2026-12-14 (§6, §7a). Scope is general human decisions, AI is one case (§10). Multi-stage is in v1 (§12, which overrides earlier sections where they differ). Baseline `b2aa9c5c85`.

## 1. What the engine already has

The mechanics of a pause exist; authoring and the resume path do not.

| Piece | State | Where |
|---|---|---|
| Token `WAITING` status + logs `task_waiting`, `event_waiting`, `event_received` | exists | `automation/workflows/models.py:662`, `:721` |
| Park → resume under tree lock, CAS on `dispatch_id` | exists (deferred actions: email, AI) | `engine.py:352-417`, `actions.py:116-148` |
| `task` node with `task_template` FK | stub: parks forever, "TaskNode integration is the next milestone" | `engine.py:624-635`, `models.py:310` |
| `event` node + `broadcast_event` | runs, but authoring disabled | `engine.py:509-530`, `:637-646` |
| Authoring of `task` / `event` / `subprocess` | refused at graph PUT ("would hang forever") | `validation.py:37-44`, `views.py:404-425` |
| Per-run TTL + reaper | exists, absolute, ends run `failed` | `engine.py:533-556`, `tasks.py:308` |
| Per-node timeout / "on timeout" branch | none | |
| Abort a WAITING token from the UI | none (retry/skip/abort act on ERROR only) | `engine.py:438-490` |
| `supervised.py` | not a gate inside a run: a reviewer launches a manual workflow from a quick-form response | `supervised.py:45-117` |
| Workflow-aware "pending on you" inbox | none. `/my-assignments` has no validation flows or task nodes | `core/views.py:11206` (+ enterprise shadow) |

Reusable product primitives:

- **ValidationFlow**: approver (single FK), requester, deadline, links to ~14 object types, statuses `submitted / accepted / rejected / change_requested / revoked / expired / dropped`, `FlowEvent` timeline, approver-only transitions, approver notification. The engine can already **create** one (`actions.py:948`) but cannot wait on its decision.
- **QuickForm / QuickFormResponse**: forms with respondents, reviewers, resolution. Engine can't create one.
- **Notifications centre**: per-user inbox; no workflow notification types yet.
- **send_email**: plain text, no reply link.
- No magic-link access anywhere: every respondent is a real user (third parties via `is_third_party`).

Prior decision on record (`docs/workflow_enablers_shaping.md` row 13): bind human-in-the-loop to ValidationFlow rather than re-enable generic `task`, to keep **one approval concept** in the product. Guardrail on record: a machine never moves ValidationFlow to `accepted|rejected`. human-in-the-loop is that guardrail working as intended: the human renders the judgment, the engine only waits.

## 2. What n8n does (and doesn't)

- **Send and Wait for Response** on Slack, Teams, Gmail, Outlook, Telegram, Discord, WhatsApp, Google Chat, Chat. Response types: *Approval* (Approve only, or Approve + Disapprove, custom labels), *Free Text*, *Custom Form*. Option *Limit Wait Time*. Slack adds *Capture who responded*, *Restrict who can approve*, *After decision: show outcome / remove buttons*.
- **Wait node**: resume after interval, at time, on webhook (`$execution.resumeUrl`, HMAC-signed), on form submitted. Waits > 65 s are offloaded to DB.
- **human-in-the-loop for AI tool calls** (v2.6, Jan 2026): "Add human review step" on an agent's tool connector; reviewer sees tool name + parameters; denial is returned to the agent.
- **Timeout** resumes "with no approval data": builders add a 3-way Switch (approved / rejected / nothing).

Gaps users complain about, all of which we can do better because we have users, IAM and an audit trail:

1. No central inbox: approvals live only in Slack or email.
2. Anyone with the link can respond, unless it's Slack with an approver allowlist.
3. Single approver, first response wins; quorum, sequential, escalation and reminders are hand-built.
4. Execution data is pruned and editable, so it is not an audit log.
5. Timeouts continue silently unless you add the Switch yourself.
6. Reviewers get thin context (just parameters), so they rubber-stamp.

## 3. Comparables, one line each

- **Power Automate Approvals**: types *Everyone must approve*, *First to respond*, *Custom responses (wait for all / one)*, *Sequential*; respond from Outlook, a Teams card or the action center; history in Dataverse.
- **Camunda user task**: assignee, candidate users/groups, due + follow-up date, Tasklist "assigned to me", linked form.
- **Temporal**: the approval is a Signal recorded in history (audit trail), with timeout → escalate, and an idempotency key because signals can arrive twice.
- **Inngest `waitForEvent`**: `match` + timeout, returns `null` on timeout.
- **LangGraph `interrupt()`**: the node restarts on resume, so side effects before the pause must be idempotent; re-read state after a long pause.
- **ServiceNow GRC / Drata**: sequential levels, *one* vs *all* per level, deadline per stage (Drata: 6 stages, 25 approvers per group).
- **Zapier human-in-the-loop**: approve / decline / edit data, reminders, timeouts, reviewers need accounts (paid).

## 4. Design principles drawn from the above

1. **Typed outcomes, never a silent continue.** The node has one output port per result: `approved`, `rejected`, `changes requested`, `expired`. The timeout is a port, not an empty payload.
2. **The decision record lives outside the run log.** `FlowEvent` (who, when, comment) is the audit trail; run logs only point at it.
3. **Authenticated responders only (v1).** No anyone-with-the-link. External approvers come later, via signed single-use links scoped to one decision.
4. **One inbox.** The pending decision appears in the bell, in `/my-assignments` and in email, and every entry deep-links to the same page.
5. **Context first.** The approver sees the linked objects, the workflow's message (templated with run data), what the workflow will do next on each outcome, the run that asked, and the deadline.
6. **Re-check after resume.** The branch after `approved` re-reads objects. It does not trust variables captured days earlier.
7. **Waiting is visible and cancellable.** The canvas highlights the waiting node; the runs panel shows "waiting on X since …, deadline …". Operators can cancel a waiting run.

## 5. Proposed shape (ValidationFlow reuse decided 2026-12-14; details below still open)

**One node: "Request approval"** (palette group *Human*), backed by ValidationFlow.

- Config: approver (user, or a variable such as `{{nodes.read.object.owner}}`, which ties into the recipient-resolution backlog row 6), objects to link (from run data), title + message (templated), deadline (relative, e.g. 3 days), optional reminder.
- On entry: create the ValidationFlow (the existing `_construct_validation_flow` already notifies the approver), store its id on the token, park the token `WAITING`.
- Resume: when the flow reaches a terminal status (an auditlog hook / `flowevent` on that flow id), resume the token through the existing `_resume_deferred`-style locked path, then route to the matching port. `revoked` and `dropped` go to `rejected`, or to a `cancelled` port.
- Deadline: the flow's `validation_deadline` → `expired` (a deadline fact; the guardrail allows it) → `expired` port.
- Node output: `{decision, decided_by, decided_at, comment, flow_id}`, usable as `{{nodes.approve.decided_by}}`.
- Approver UI: the existing validation-flow page plus a "Requested by workflow *W*, run #N" banner with the message and the outcome map. Nothing new for the approver to learn.

Why ValidationFlow and not a new model: it already has approver-only permissions, notifications, a deadline, an immutable timeline, a list page and object links. A new `WorkflowHumanTask` would create a second approval concept that users and IAM must learn.

Where ValidationFlow doesn't fit: free text, custom forms and arbitrary choices ("pick a remediation owner"). Those map to **quick forms** (a later "Ask with a form" node that waits on a response), not to ValidationFlow.

### Engine work the node forces anyway

- **Run TTL vs. human time.** A run waiting days for a human would be killed by `timeout_seconds`. Either exclude waiting-on-human time from the TTL, or document that human-in-the-loop workflows need TTL 0 plus a node deadline.
- **Cancel a waiting run**, and drop the flow (`dropped`) when the run is aborted.
- **Lift the authoring block** for this node type only (`validation.py`), keeping `task` / `event` disabled.
- **Version pinning:** a run resumes on the version it started with, so a re-publish while it waits must not change its path. Verify before building.
- `/my-assignments` must list validation flows (a gap today, and visible to all users, not just workflow users).

### Slicing

1. **Slice 1, approve / reject.** The node, ValidationFlow binding, 4 ports, deadline → expired, run-panel and canvas waiting state, cancel waiting run, flows in `/my-assignments`. Single approver.
2. **Slice 2.** Reminders and escalation (re-assign on expiry is already doable with ports), and the workflow banner on the flow page.
3. **Slice 3.** "Ask with a form", backed by quick forms.
4. **Later.** Multi-stage UI (the data model lands in PR 0, see §11), external signed links, Slack / Teams cards, and gating AI steps (an `ai_*` output reviewed before a fenced write, which would relax the AI fencing rule *through* a human).

## 6. Decisions (2026-12-14)

1. **Reuse ValidationFlow (decided).** Reason given: two validation queues would confuse users. A dedicated `WorkflowApproval` object was weighed and rejected (§7). Object links move to a GFK first (§7a).
2. Authenticated users only. No signed external links.
3. Email + in-app notifications are enough for v1. No Slack / Teams.
4. A human-approved AI value may reach a fenced field, as long as IAM on the mutated object is honoured (see §8).
5. **Human in the loop is not AI-specific.** Any workflow can pause for a human decision; gating AI output is one use case among several (§10).
6. **Make room for multi-stage now**, even if v1 exposes a single stage, to avoid a second migration of ValidationFlow and of published workflow graphs (§11).

## 7. ValidationFlow: pros and cons (verified 2026-12-14)

**Not GFK yet.** `ValidationFlow` still carries 15 hand-written M2Ms (`core/models.py:14157-14223`) plus a `linked_models` list repeating them. The GFK precedent to copy is collections (#5201, `pmbok/models.py`, `CollectionItem` + `ITEM_TYPES`).

**Pros**
- One approval concept users already know: list page, streamlined approval UI (#4650), approver notification on create, deadline-soon reminders (`core/tasks.py:657`).
- A real audit trail: `FlowEvent` per transition with actor and notes, written under `select_for_update` (`core/serializers.py:8158`).
- Separation of duties already enforced: only the approver decides, the requester resubmits or drops, and self-approval is gated by `allow_self_validation`.
- The engine can already create one and name its requester (#5309), and `validationflow.updated` is a trigger.
- "Accepted" means something: it locks linked assessments.

**Cons and nuances**

| # | Issue | Evidence | Consequence for human-in-the-loop | Fix |
|---|---|---|---|---|
| a | Closed list of linkable objects | 15 M2Ms | Can't approve an applied control, asset, finding, task, vulnerability… | **GFK** (user's plan) |
| b | Approver authority is identity only | `instance.approver != request_user` (`serializers.py:8178`); no check that the approver can view or change the linked objects | An approver outside the object's domain can approve, and with point 4 that approval would drive a write | IAM check at write time (§8); optionally warn at assignment |
| c | Single approver FK | `approver` FK | No "anyone in team X", no all-of, no sequential | v1: chain nodes. Later: approver team + consensus mode |
| d | Nothing ever moves a flow to `expired` | Only a deadline-soon reminder exists; no expiry sweep | An `expired` port would never fire | Add an expiry sweep (also helps manual flows) |
| e | `change_requested` bounces to the requester | transition table `serializers.py:8025` | Inside a run, who resubmits? | Treat it as an outcome: port fires, the engine drops the flow, the graph decides (e.g. regenerate the proposal → new approval) |
| f | Revoke after accept | `accepted → revoked` allowed | The run has already moved on; it can't be undone | State it plainly. A revoke can trigger a separate workflow via `validationflow.updated` |
| g | Approves objects, not a proposed change | No payload field; `request_notes` is free text | Point 4 needs "AI proposes score 3 for REQ-12, because …" shown and frozen | Add a structured `proposal` (target, field, value, rationale) rendered on the flow page |
| h | Accept locks assessments | `_manage_associated_objects_lock` (`serializers.py:8324`) | The approved write could hit a locked object right after approval | Order it: link the target object rather than its container, or apply the approved change before the lock |
| i | Side effects keyed by field name | `_manage_associated_objects_lock`, `_sync_security_exception_status`, `linked_models` | The GFK move must turn these into per-type hooks | Registry like `ITEM_TYPES` |

**GFK migration nuances.** It touches ~74 files that mention ValidationFlow.
- Data migration from 15 M2M tables, without losing rows.
- `filterset_fields` and frontend filters on those fields.
- Object-page "validations" tabs that use reverse relations.
- Serializer read shape for the frontend.
- **IAM at link time.** A GFK bypasses the related-field queryset scoping, so the requester's view permission on every linked object must be checked explicitly, or it becomes an IDOR. That is the class of bug fixed in #5455 / #5485.

**Verdict (decided 2026-12-14): reuse ValidationFlow.** Every con except (c) is a fix the manual flow benefits from too. A separate human-task model would have to rebuild the timeline, notifications, separation of duties and UI, and would still need (b), (d) and (g). Prerequisites for human-in-the-loop v1: GFK (a), expiry sweep (d), proposal payload (g). Approver IAM (b) is handled at write time.

### 7a. Changes to ValidationFlow that reuse requires

| # | Change | Why | Benefits manual flows too |
|---|---|---|---|
| 1 | **GFK for linked objects**, following the collections pattern (#5201: item table + `ITEM_TYPES` registry). Data migration from the 15 M2M tables must lose no rows. Link-time IAM: the requester must be able to view each linked object. | Any object can be approved; this also closes the closed-list con (a) | yes |
| 2 | **Per-type side-effect hooks** in the registry, replacing the field-name lists in `_manage_associated_objects_lock`, `_sync_security_exception_status` and `linked_models` | needed by 1 | yes |
| 3 | **`origin` field** (`manual` / `workflow`) plus a nullable link to the waiting run and step | the banner, the run link, and the default filter on lists and metrics, so workflow volume does not drown manual sign-offs in the same queue | n/a |
| 4 | **Optional `proposal`** (target object, field, current value, proposed value, rationale, hash), shown as the "Proposed change" card only when present | point 4; frozen value | no (empty for manual flows) |
| 5 | **Expiry sweep**: `submitted` past `validation_deadline` → `expired`, with a `FlowEvent` | the `expired` exit; today only the "deadline soon" reminder exists | yes |
| 6 | **Approver permission check at decision time**: disable Approve, with a reason, when the approver cannot view (or, if there is a proposal, edit) the linked objects | con (b) | yes |
| 7 | **Lock on accept is per type and per origin.** A workflow-origin flow does not lock assessments unless the step asks for it | con (h) | n/a |
| 8 | **Validation flows in `/my-assignments`**, as a "Validations to decide" section (community + enterprise shadow) | one queue, wherever users look | yes |
| 9 | **Stages and approvers as rows** (`ValidationStage`, `StageApprover`), one stage per existing flow after migration; see §11 | multi-stage later without a second migration | yes (data only) |

Status mapping inside a run: `accepted` → approved; `rejected` → rejected; `change_requested` → changes requested (the engine then drops the flow; the graph decides what to do next); `expired` → expired; `dropped`/`revoked` → cancelled. A revoke after the run has moved on cannot undo anything; it can trigger a separate workflow through `validationflow.updated`.

Mockup (4 artboards: builder, run waiting, approver page, inbox + email): https://claude.ai/artifact/Ks4vAR89eZMoxuWomY8Uyi

### 7b. Slicing, revised

0. **Prerequisite PR, no workflow code:** changes 1, 2, 5, 6, 8 and 9 from §7a. Changes 1 and 9 share one migration. It ships value on its own for manual flows.
1. **Slice 1:** the "Request approval" node, `origin` + run link (3), proposal (4), lock rule (7), the waiting run state, cancel waiting run, the run TTL rule, the fenced-write rule (§8), the email + in-app notification type.
2. **Slice 2:** reminders and escalation polish, approver from run data with fallback.
3. **Later:** multi-stage and team approvers exposed in the UI and the node (model already there), choices and forms via quick forms.

## 8. Human-approved writes to fenced fields (point 4)

Rule: an AI-tainted value may reach a fenced field (e.g. `RequirementAssessment.result/score`, `RiskScenario.treatment`) only when all four hold.

1. **Dominated by approval.** At publish, every path from the AI step to the write passes through the `approved` port of a "Request approval" node whose proposal carries that value. This extends the existing taint check (`_ai_sources`): the approval node clears the taint for the values it proposed, and only those.
2. **What was approved is what is written.** The proposal is frozen on the flow (value + hash). Any recomputation between approval and write re-taints. The write reads the value from the decision output (`{{nodes.approve.proposal.value}}`), not from the earlier AI node.
3. **IAM on the mutated object.** At write time, the change must be allowed for both the workflow's `run_as` scope and the deciding user (`decided_by` has change permission on the target's folder). Checking at write time catches role changes during the wait, and closes con (b).
4. **Accountability.** The object's history records the approver as the accountable actor (workflow as agent). `FlowEvent` holds the decision. The run log only links to both.

Out of v1: approve-with-edits (the approver amends the value). It fits the same rule (the amended value is the frozen one) but needs a form on the flow page.

## 9. Remaining open question

- For §8.3, the interpretation is *intersection of the run identity and the approver*. The alternative is *the approver alone* (the run just carries the approver's authority). Intersection is stricter and never grants the workflow more than it had.

## 10. Scope: human decisions in general, not only AI

The node pauses a run on any human decision. Gating AI output (§8) is one use case; most are plain governance steps that today happen by email or by hand.

| Use case | Trigger | Decision | Multi-stage? |
|---|---|---|---|
| Security exception renewal | exception nears expiry | owner justifies, CISO approves or lets it expire | often 2 stages |
| Risk acceptance | residual risk above appetite | risk owner, then management | 2 stages |
| Policy / document publication | draft submitted | reviewer, then approver | 2 stages |
| Third-party onboarding | vendor tiered critical | security, then legal, then procurement | 3 stages |
| Audit closure | all requirements assessed | auditor sign-off, then lock | 1 |
| Incident / breach notification | incident classified significant | DPO or CISO decides whether to notify; expiry escalates (regulatory clock) | 1, with escalation |
| AI proposal | AI step proposes a value | the person accountable for the field approves (§8) | 1 |

These are illustrative, not commitments. The point for the model: half of them are naturally multi-stage.

Note: `RiskAcceptance` and `SecurityException` each carry their own `approver` FK (`core/models.py`), a separate path from ValidationFlow. Converging them is out of scope, but the "one queue" goal means `/my-assignments` should list them next to validation flows.

## 11. Multi-stage: make room now, expose later

Why now: two things are expensive to change later. The ValidationFlow tables (the GFK migration already rewrites them, so adding stages in the same PR costs one migration instead of two) and the node's config in **published workflow graphs** (a JSON shape change later means migrating every stored version).

**Model (PR 0):**

- `ValidationStage`: `flow` FK, `order`, `name`, `mode` (`any` / `all`), `deadline` (nullable), `status` (`pending` / `active` / `accepted` / `rejected` / `change_requested` / `expired` / `skipped`).
- `StageApprover`: `stage` FK, `user` FK or `team` FK (exactly one, DB check constraint), `decision` (`pending` / `approved` / `rejected` / `change_requested`), `decided_by` (the user who acted, when the assignee is a team), `decided_at`, `notes`.
- `FlowEvent` gains a nullable `stage` FK.
- `ValidationFlow.status` stays the flow-level summary, computed by one function from its stages: all stages accepted → `accepted`; any stage rejected → `rejected`; a stage at `change_requested` → `change_requested`; the active stage past its deadline → `expired`.
- Data migration: every existing flow gets one stage (`order` 1, `mode` any) with one approver row = today's `approver`, its decision mapped from the flow status, and its events attached to that stage. No row lost.

**Compatibility (v1 exposes one stage):**

- `ValidationFlow.approver` stays as a column, written only by the stage logic: it mirrors the approver of the active stage when that stage has a single user approver. About 50 backend and frontend files read it; they keep working. It is deprecated, not removed.
- The API and the form still take `approver`; the serializer writes stage 1 from it.
- The approver-only check moves to "is a pending approver of the active stage (directly or through a team)".

**Workflow node config, list-shaped from day one:**

```json
{"stages": [{"approvers": [{"user": "…"}], "mode": "any", "deadline": "P3D"}],
 "proposal": {…}, "message": "…"}
```

v1 validation refuses more than one stage or approver. Exits stay flow-level (approved / rejected / changes requested / expired), so adding stages later adds no ports. The node output carries `stages[]` with each decision, for later use.

**Open for multi-stage (not v1):** does `change_requested` at stage 2 restart at stage 1 or stay at stage 2; team approvers with `all` (every member, or the leader); a flow deadline versus per-stage deadlines; separation of duties across stages (the same person deciding two stages).

## 12. Decisions before build (2026-12-16). These override earlier sections

| Topic | Decision |
|---|---|
| Write after approval | Only `run_as` needs edit rights (revised 2026-12-17, closes §9, replaces §8.3). Approvers need view access to the linked objects: a manager with read access must be able to approve |
| Stages or chained steps | Stages = signatures on one decision (different people by default). Separate steps = separate decisions, same person allowed. What follows a refusal is authored on the canvas |
| Run time limit | Time spent waiting on an approval does not count |
| Lock on accept | Off for workflow-origin flows, opt-in per step. Manual flows unchanged |
| v1 approvers | Full multi-stage: several stages, `any` / `all`, users and teams |
| Manual flows | Same multi-stage editor as the workflow step |
| Changes requested, manual flow | Resubmission restarts at stage 1; earlier approvals are cleared (history keeps them) |
| Changes requested, in a run | Own exit; the flow closes and the graph decides |
| Team approver | Counts as one approver; the first member to decide answers for it; `decided_by` records who |
| `all` stage, one rejection | Rejects the flow immediately. In `any`, the first decision counts |
| Same person on two stages | Blocked by default, global setting to allow (next to `allow_self_validation`) |
| Deadline | One for the whole flow (existing `validation_deadline`). No per-stage deadline, so no such column |
| Approver source in the step | Fixed users / teams, or a value from run data with a required fallback |
| Existing overdue flows | Left open. Only deadlines that pass after the upgrade expire |
| Approver cannot view a linked object | Warn when picked; Approve disabled with the reason; reject / request changes still possible |
| AI value into a fenced field (§8) | Follow-up, not in this work. Fencing stays as is |
| Delivery | One worktree from `main`, three ordered slices: (1) GFK + stage tables + data migration, (2) multi-stage manual flows, expiry, approver access check, `/my-assignments`, (3) the workflow step |

Checked in code: a run holds an FK to its `WorkflowVersion` and published versions are not editable, so a republish during a wait cannot change its path.

### As built (2026-12-16)

- The step is a workflow action, `request_approval`, not a new node type: permissions, publish checks, retries and output mapping reuse existing code. Exits are edge `source_port` values: `approved`, `rejected`, `changes`, `expired`.
- The person who started the run counts as the requester, so cannot approve it unless `allow_self_validation`.
- A dropped or deleted request is not a decision: the step fails.
