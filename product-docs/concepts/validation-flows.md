---
description: Formal sign-off workflow that routes assessments, policies, evidence, and other artefacts through one or more approvers
---

# Validation flows

Compatible with: SaaS or on-premises, CE or Pro

Validation flows are off by default. An administrator turns them on with the **Validations** [feature flag](../configuration/settings/feature-flags.md).

A **validation flow** (labelled **Validations** in the sidebar) is the platform's structured sign-off workflow. It takes one or more objects — an audit, a risk assessment, a policy, a security exception, a contract, an accreditation — bundles them into a single request, and routes that request to its approvers for a formal decision. The decision and its context are preserved as an audit trail.

It's the answer to _"who approved this, when, and on what evidence?"_ — the question that comes up in every certification audit, every internal review, and every regulator visit.

## Mental model

```mermaid
graph LR
  R[Requester] -->|submits| VF[Validation flow]
  VF -->|bundles| OBJ[Audits / risk assessments / BIAs / findings binders / policies / exceptions / processings / accreditations / contracts]
  VF -->|routed to| A[Approver]
  A -->|decision| ST{Status}
  ST -.->|accepted| OK[Accepted]
  ST -.->|rejected| KO[Rejected]
  ST -.->|change requested| CR[Change requested]
```

A **requester** submits a validation flow for one or more objects in their domain. The flow carries optional **request notes**, a **validation deadline**, and is routed to its **approvers**, in one or more stages. Their decisions move the flow through a status machine ending in one of: _Accepted_, _Rejected_, _Change requested_, _Revoked_, _Expired_, or _Dropped_. The decision is recorded on the validation flow itself, with the link back to whatever was up for approval. Two things also change on the linked objects: accepting a flow locks its audits, risk assessments, business impact analyses and findings binders, and security exceptions follow the decision (see below).

| User-facing | Internal | Notes |
|---|---|---|
| Validation flow | `ValidationFlow` | Lives in a domain; carries the request, the bundled objects, the deadline, and the decision |
| Validations (sidebar) | `validationFlows` i18n key | The list view label |
| Requester | `requester` FK to User | The platform account that submitted the flow |
| Approvers | `ValidationStage`, `StageApprover` | Users or teams, grouped in stages. See [Approvers and stages](#approvers-and-stages) |
| Request notes | `request_notes` | Free-text explanation of what's being asked for |
| Validation deadline | `validation_deadline` | Optional date used for expiry and dashboards |

## What can be validated

There are two ways to start a flow, and they cover slightly different objects:

- **From the Validations list** — click **+**, then expand the **More** section to attach objects. The picker offers **Audits**, **Risk assessments**, **Business impact analyses**, **Findings binders**, **Security exceptions**, **Processings** (privacy), **Accreditations**, **Contracts** (third-party), **Applied controls**, **Assets**, **Findings**, and **Vulnerabilities**. You can mix several types in one flow when they belong to the same approval decision (e.g. "approve this audit and the related exceptions").
- **From an object's own page** — objects that carry a validation section let you submit the open object directly. This is the only way to route a **Policy** through a flow, and it's also available on audits, risk assessments, BIAs, findings binders, exceptions, processings, accreditations, and contracts.

So the full set of objects that can go through a validation flow is: audits, risk assessments, business impact analyses, findings binders, policies, security exceptions, processings, accreditations, contracts, applied controls, assets, findings, and vulnerabilities.

## Status lifecycle

The flow moves through a small state machine:

| Status | Meaning |
|---|---|
| **Submitted** | Sent to the approver; awaiting decision |
| **Change requested** | Approver wants edits before deciding; the requester reworks and resubmits |
| **Accepted** | Approved — decision and timestamp recorded |
| **Rejected** | Declined — decision and rationale recorded |
| **Revoked** | Approval was rescinded after the fact (e.g. underlying conditions changed) |
| **Expired** | Validation deadline passed without a decision |
| **Dropped** | Requester withdrew the flow before a decision was reached |

The decision also carries onto linked **security exceptions**: _Accepted_ moves those in _Draft_ or _In review_ to _Approved_, _Rejected_ moves them to _Rejected_, and _Revoked_ sends _Approved_ ones back to _In review_. This only applies to exceptions the requester is allowed to edit (for a request made by a workflow, its run identity must be allowed too), and an exception stays _Approved_ while another accepted flow still covers it. Exceptions in any other status are left alone, and their owners are notified of the change.

The status is the audit-trail field that gets cited in evidence reports — "policy v3 was _Accepted_ by Jane Doe on 2026-03-12" is what makes the decision provable later.

## The Validations page

**Validations** in the sidebar is a personal inbox: _Approve what is waiting on you, follow up on what you sent._ It has four tabs, each with its count:

- **Received** — flows **Submitted** to you, waiting for your decision.
- **Sent** — flows you requested that are still open (submitted or with changes requested).
- **History** — closed flows you took part in, as requester or approver: accepted, rejected, revoked, expired or dropped.
- **All** — every flow you can see, as a regular table with filters.

The page opens on the first tab with something in it. Each card shows the flow, its linked objects and its status, with the actions open to you: the approver can approve, reject or request changes, and later revoke an approval; the requester can resubmit after changes or drop the flow. Cards show the 100 most recent flows; the **All** tab holds the rest.

To start a flow, open an audit, a policy or another object and use **Request validation**.

## Approvers and stages

A request has one or more **stages**, decided in order: the next stage is only asked once the current one is approved. Use **Add a stage** in the request form to add one.

Each stage names its **Approvers** (users with an approver role), its **Approver teams**, or both. With more than one, choose who must approve:

- **One approver is enough** — the first decision settles the stage.
- **Every approver must approve** — the stage waits for all of them. Each approver counts for a different person: someone who is named and also belongs to an approver team answers once, and another member answers for the team. A stage without enough different people is refused.

In both cases, one rejection rejects the whole request, and one request for changes sends it back to the requester. Resubmitting restarts at the first stage; earlier approvals stay in the **Events history**. An answer sent from a page opened before the resubmission is refused.

Any member of a team, its leader or a deputy can decide for it. The request records who did, so approval stays traceable to a person.

Separation of duties applies by default:

- One person cannot approve two stages of the same request, unless **Allow the same approver on several stages** is on in the [general settings](../configuration/settings/general.md). Stages that together do not have enough different people are refused, and someone a later stage cannot do without has to leave the current one to another approver.
- A requester cannot be named as approver, or approve their own request as a member of an approver team, unless **Allow self-validation** is on.

A request cannot be edited from the interface: drop it and send a new one. Through the API, the requester can edit it, an administrator can change its approvers, and a request's only approver can hand it over to someone else. Once someone has decided, the linked objects and the request notes can no longer change, unless changes were requested.

An approver needs access to every linked object to approve. The form warns you when someone you pick does not have it. They can still reject the request or ask for changes.

## Requests made by a workflow

A workflow can ask for a validation with its [Request approval](../features/workflows/actions.md#request-approval) step. The request then names the workflow and shows what it does next for each answer.

It differs from a manual request in four ways:

- It can only be answered: nobody can change its approvers, objects, notes or deadline.
- Asking for changes closes it. There is nothing to resubmit: the workflow decides what comes next.
- Accepting it does not lock the linked assessments, unless the step says so.
- The person who started the workflow, or whose change or form submission triggered it, is the requester and cannot approve it, unless **Allow self-validation** is on.

## Deadline

The **validation deadline** covers the whole request, not each stage. From the day after, nobody can answer the request any more: it becomes **Expired** during the night and the requester is notified. Requests that were already overdue when you upgraded to the version introducing this stay open, until you give them a new deadline.

## Reference ID

Each validation flow carries an optional, unique **reference ID** — useful when you need to cite the approval in external systems (a change-management ticket, a regulator submission, an internal governance record). The platform enforces uniqueness across the instance.

## When to use a validation flow

The pattern fits anywhere a decision needs **formal, traceable sign-off**:

- A policy moving from _validated_ to _published_ — the approver records that the document is fit for release.
- A security exception being granted — naming the risk-owner who accepted the residual risk.
- An audit's results being signed off before publication to stakeholders.
- A risk assessment's residual-risk acceptance — the formal capture required by ISO 27005 and most internal risk frameworks.
- A third-party contract going through procurement sign-off.

It is _not_ the right tool for casual review or peer feedback — for those, use comments, the requirement-assessment review status, or a [findings binder](findings-assessments.md). Validation flows are explicitly heavy: they exist so that the approval is preserved as evidence.

## Related

- [Policies](policies.md) — typical objects routed through validation flows for publication
- [Findings binders](findings-assessments.md) — lighter-weight review/remediation tracking
- [Risk assessments](risk-assessments.md) — formal risk acceptance is one of the most common reasons a validation flow is submitted
- [My assignments](../features/my-assignments.md) — where approvers see flows queued for them
- [Actors and teams](actors-and-teams.md) — how teams are built
