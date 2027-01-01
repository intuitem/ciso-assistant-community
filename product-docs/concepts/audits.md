# Audits

An **audit** is the evaluation of a perimeter against a framework. It produces a per-requirement view of status, score, evidence, and the applied controls that substantiate each requirement.

Because applied controls are decoupled from compliance requirements, a single set of controls can be evaluated against many frameworks in parallel without re-doing the work.

## Mental model

```mermaid
graph LR
  D[Domain] -->|scopes| CA[Audit]
  P[Perimeter] -.->|narrows| CA
  F[Framework] -->|standard for| CA
  CA -->|comprises| RA[Requirement assessment]
  RA -->|evaluates| RN[Requirement]
  RA -->|satisfied by| AC[Applied controls]
  RA -->|evidenced by| EV[Evidences]
```

An audit always lives inside a **domain** (the mandatory IAM scope) and is assessed against one **framework**. A **perimeter** can optionally narrow the audit further — e.g. to a specific service or process inside the domain. On creation the platform spawns one **requirement assessment** per requirement in the framework — those rows are where status, score, and the supporting **applied controls** and **evidences** live.

| User-facing | Internal | Notes |
|---|---|---|
| Audit | `ComplianceAssessment` | One audit = one framework × one domain (× optional perimeter) |
| Requirement assessment | `RequirementAssessment` | Per-requirement row inside the audit |
| Requirement | `RequirementNode` | Read-only catalog entry from the framework library |
| Domain | `Folder` | Required; drives IAM scoping |
| Framework | `Framework` | Read-only library import |

## Framework

The fundamental input to an audit is a **framework** — a published standard such as ISO/IEC 27001:2022 or NIST CSF. Frameworks ship as YAML libraries. If you can't find one that fits your needs, you can build your own and import it.

## Audit

An audit assesses compliance against the chosen framework. The evaluation of a single requirement inside an audit is called a **requirement assessment**.

A requirement assessment is not a single value — it captures _several dimensions_ at once, separating **the compliance result** from **how the work got done** and from **the depth of the implementation**. The point is that the same row tracks the auditor's view, the analyst's progress, and the maturity of the underlying implementation without conflating them.

<figure><img src="../.gitbook/assets/audits-list.png" alt=""><figcaption><p>Audits listed with their framework, perimeter and Progress percentage</p></figcaption></figure>

### Progress column

Every audit in the audit tables (and on dashboards and campaigns) shows a **Progress** percentage. It answers a single question: _how much of the audit has been assessed?_

What counts as **assessed** depends on which fields the audit exposes to the auditor. A single rule drives every surface (audit tables, the audit page, journeys, and My assignments), so the number never diverges between views:

- **Status mode** — the default, and active whenever the [workflow status](#analyst-dimension-assignee--workflow-status) field is visible to the auditor. A requirement counts as assessed only once its status is **Done**. Nothing else moves the needle: a requirement can already be _Compliant_ or scored and still not count until it is explicitly marked **Done**. This makes progress the analyst's own "I'm finished with this one" signal.
- **Content mode** — active when the status field is hidden. A requirement counts as assessed when:
  - for **questionnaire** requirements, the questionnaire is **fully answered** (every question answered), or it already carries a result or a score;
  - otherwise, when the **result** is visible, as soon as it leaves the default **Not assessed** state (**Compliant**, **Partially compliant**, **Non compliant**, or **Not applicable**);
  - otherwise, for **scoring-only** audits, when the score is _strictly above_ the applicable minimum of the scale.

Enabling scoring pre-fills every requirement at the scale minimum, so a bare minimum score is treated as "not touched yet" and does **not** count. Only a score genuinely moved above the minimum counts as assessed, which stops empty maturity- or scoring-only audits from showing 100%.

In other words, **progress is an auditing-activity signal, not a compliance signal**. An audit can be 100% _in progress_ and still be largely non-compliant — the column tells you the team has gone through every requirement and reached a verdict, not that the verdicts are good. The actual compliance picture lives in the donut and score read-outs computed from the [compliance result](#compliance-result) below.

Only **assessable** requirements count toward the denominator — section titles and headings from the framework are skipped. When the audit is scoped to specific [implementation groups](#implementation-groups), only the requirements inside those groups count, so progress reflects the work you actually committed to rather than the framework's full catalogue.

### Implementation groups

Several frameworks ship with their requirements pre-tagged into **implementation groups (IG)** — labels that act as filters over the requirement catalogue. They serve two recurring purposes, depending on how the framework's authors used them:

- **Maturity tiers** — _basic / intermediate / advanced_ (CIS Controls' IG1 / IG2 / IG3, CyFun's _Basic / Important / Essential_, FedRAMP's _Low / Moderate / High_). Picking IG1 narrows the audit to the minimum baseline; IG2 adds the next tier; IG3 expands to the full catalogue. This is the "how mature do we want to be?" axis.
- **Scope or applicability** — slices like _physical security_, _SaaS_, _cloud_, or framework-specific selectors like ISO 27001's `SoA` group. Picking these narrows the audit to the requirements that actually apply to your context, regardless of maturity.

The two patterns are not exclusive — a single framework can mix them, and several IGs can be combined on the same audit. If no IG is selected the audit covers the full catalogue, and you can change the selection later (adding or removing IGs) without losing the work already done on requirements that stay in scope.

Where IGs show up in the platform:

- **Audit scope** — selected at creation, editable afterwards. Anything outside the selection isn't dropped, it's simply hidden from the audit's assessable count.
- **Progress, score, donut, and analytics** — all roll-ups respect the IG selection. The [Implementation Groups Breakdown](../features/audit-analytics.md) widget in audit analytics shows progress _per IG_ when you want to compare tiers.
- **Framework report** — the report filter lets you re-slice the audit by IG after the fact, so the same audit can produce an IG1-only view and a full-catalogue view without re-running the assessment.

See [Multi-level support](../features/multi-level-support.md) for the mechanic of selecting IGs at audit creation, and the framework library's own documentation for which IG taxonomy a given standard ships with.

### Compliance result

The headline dimension — the actual answer to _"does this requirement hold?"_. Each requirement carries one of:

- **Compliant**
- **Partially compliant**
- **Non compliant**
- **Not applicable**

This is the field that feeds the framework's compliance percentages, the report, and the cross-framework roll-ups.

For questionnaire-driven frameworks (whether authored in the [library builder](../configuration/authoring/library-builder.md#add-questions-and-choices) or imported from an [Excel source](../configuration/authoring/excel.md) — same vocabulary on both paths), the result is computed from the `compute_result` tag carried by each question choice and aggregated _worst-wins_ across the requirement's questions, with `not_applicable` neutral.

Text type questions are not taken into account for the result computation: leaving one empty does not hold the requirement at **Not assessed**.

If you maintain a tenant whose audits were produced under the older boolean-collapse logic, see [Special cases — Recompute assessment results](../installation/special-cases.md#recompute-assessment-results-after-the-semantic-compute_result-upgrade) for the realignment procedure.

<figure><img src="../.gitbook/assets/audit-detail.png" alt=""><figcaption><p>The audit page — the compliance donut summarises the results across every assessable requirement</p></figcaption></figure>

### Analyst dimension (assignee + workflow status)

Independently of the compliance result, each requirement assessment captures _who is working on it_ and _where they are in their process_:

- An **assignee** (an actor — user, team, or entity) — who is responsible for assessing this requirement.
- A **workflow status** — **To do** / **In progress** / **In review** / **Done**. This is the _analyst's_ status, not the auditor's verdict.

The two layers exist because the same requirement can be _Compliant_ but still _In review_ (the analyst has reached a conclusion, but a peer hasn't validated it yet) — and an _In progress_ requirement obviously doesn't have a final compliance result yet. Splitting analyst progress from compliance result lets dashboards and the campaign view show meaningful "still to do" counts without polluting the compliance percentage.

### Extended results (severity of non-conformities)

When you enable [extended results](extended-results.md) on the audit, each non-compliant or partially-compliant requirement can carry an additional qualification on a specific scale:

- **Major nonconformity**
- **Minor nonconformity**
- **Observation**
- **Opportunity for improvement**
- **Good practice**

This is the auditor's grading language, useful when the framework requires distinguishing _major_ from _minor_ non-conformities (ISO certification audits being the canonical case). It's an extra layer attached to the result — not a replacement for it.

### Scoring layers

Beyond the binary compliance result, each requirement assessment can carry a **score** on the audit's scale. Scoring captures _how mature or deep_ an implementation is, not just whether it exists. There are two ways to score, depending on what the audit needs:

- **Maturity score** _(single layer)_ — one score per requirement, typically used for CMMI-style or NIST-CSF-style maturity assessments.
- **Implementation + Documentation scores** _(two layers)_ — toggle on **documentation score** to split scoring into _is this implemented?_ and _is the implementation documented?_. The platform computes the maturity score as the average of the enabled layers.

Each requirement assessment uses an **effective scoring scale**, resolved in this order:

1. **Requirement scale** — a requirement can carry its own `min_score`, `max_score`, and level labels, set by the framework author.
2. **Audit scale** — otherwise, the audit's own scoring scale (`ComplianceAssessment`).

The audit scale is chosen when the audit is created and stored on the audit. The form proposes the baseline audit's scale for a copy, otherwise the framework's scale when the framework declares one, otherwise the **organisation default** set in [general settings](../configuration/settings/general.md#audits) (0–5 out of the box); a preset can be picked instead. Changing the organisation default later leaves existing audits alone. The audit scale can also be changed after creation, with existing scores converted proportionally — unless the framework's questionnaire computes the scores or some requirements carry their own scale, in which case the framework's scale is fixed. See [Choosing the score scale](../guides/customize-audit.md#choosing-the-score-scale).

The scoring UI, documentation score, exports, and tree views use that effective scale for the requirement.

When an audit contains mixed scales, average-based roll-ups normalise each requirement against its effective range before aggregating, then display the result on the audit scale. Sum-based roll-ups stay raw: they add `score x weight`, and their maximum is the sum of each requirement's effective maximum times its weight.

If **anchor N/A to target** is enabled, not-applicable requirements contribute the audit target projected onto their own effective range. If no target is configured, they contribute their effective maximum.

Together with the compliance result, the analyst dimension, the extended results, and the scoring layers, a single requirement assessment can record: _what's the compliance state_, _who is working on it and where they are_, _how severe any non-conformity is_, and _how mature the implementation is_ — all without conflating them.

### Comments

Each requirement assessment can carry a thread of **comments** — short, dated, author-attributed notes used for in-context conversation during the audit. They sit alongside the formal fields and don't change the compliance result or the score; they're where the back-and-forth between the analyst, the reviewer, and the auditee happens (clarifications, follow-up questions, agreed-upon next steps).

Each comment has a body, an author, a creation timestamp, and an **active / processed** toggle so resolved threads can be filtered out of the default view without losing the history. Comments can be edited (the platform records the edited state), preserving who said what and when. The panel is collapsed by default and shows the comment count, so it stays out of the way until you open it.

Comments are not exclusive to requirement assessments — the same thread is available on **risk scenarios**, **applied controls**, and **findings**.

On audits, **Comments** is governed by two controls: the `comments` [feature flag](../configuration/settings/feature-flags.md) (the platform-wide master switch, default on) and the per-audit [field-visibility editor](../guides/customize-audit.md), which lets you make the thread visible to respondents, auditor-only, or hidden. So you can keep comments enabled everywhere while still hiding the discussion from third-party respondents on a sensitive audit. Authors are also masked for third-party participants who can't see other users.

See [Comments](../features/comments.md) for the full feature reference — processed state, edit history, permissions, and author privacy.

## Working on the audit page

### Filtering the requirement tree

**Filters** above the tree narrows the requirements shown by **Result**, **Status** and **Extended result** (when those fields are visible), and by coverage:

- **Applied controls**: **With applied controls** or **Without applied controls**.
- **Evidence**: **With evidences** or **Without evidences**, counting evidences attached directly or through applied controls.
- **Only assessable** hides the non-assessable entries that have nothing below them; section headings that hold requirements stay visible.

<figure><img src="../.gitbook/assets/audit-tree-filters.png" alt=""><figcaption><p>The <strong>Filters</strong> panel of the requirement tree, with the <strong>Applied controls</strong> and <strong>Evidence</strong> coverage filters</p></figcaption></figure>

Filters are remembered per audit in your browser. Next to them, **Exclude not applicable requirements** hides the requirements marked _Not applicable_, in the tree and in table mode; click **Include not applicable requirements** to bring them back.

### Table mode

**Table mode** shows the requirements one after another, with a **Table of contents**, so you can set results, scores, observations, applied controls and evidences in a single pass without opening each requirement. Fields follow the audit's [field visibility](../guides/customize-audit.md#field-visibility). Without permission to change the audit, the page opens read only.

### Evidences

The **Evidences** button lists every evidence of the audit: those attached to the audit itself, to its requirement assessments, and those reached through the requirements' applied controls and task definitions. Only the evidences, applied controls and task definitions you can view are listed.

### Insights

When the framework defines them (see [outcome rules](../configuration/authoring/library-builder.md#add-outcome-rules)), the **Insights** block shows their results. The yes/no and number rules share one verdicts tile, counting the verdicts met; open it to see each rule. Two kinds of rule get a tile of their own:

- **Maturity level** — the level reached, and a grid of each level (and section) as **Met**, **Not met**, **Pending: some requirements not assessed** or **Not in the audit scope**, with the requirements blocking the next level. On these frameworks, selecting a level on the audit form also selects the levels below it, since they are needed to tell which level is reached.
- **Weakest link** — the rating of each node and the weighted score per section.

These tiles show to whoever sees the audit's **Result**. When the audit has threats, or the advanced analytics feature is on, the block also links to the potential threats and the advanced analytics.

### Exports

**Export** opens **Export options**. Its **Action plan** group exports the applied controls (**Controls list**, **Controls workbook**, **Status-grouped report**); its **Audit** group offers, depending on your role and the framework:

| Entry | Format | Content |
|---|---|---|
| **Requirements data** | CSV | Flat list of requirements with scores, observations and answers |
| **Requirements workbook** | XLSX | Full data including answers, scoring and progress. A **Questions** sheet lists one question per row with its answer and the requirement's result, or no result when you cannot see the results. It omits the conditional questions that do not apply, and is only added when the export has questions to show and you can see the answers. The import wizard lists this sheet as not imported: keep its name and headers unchanged |
| **Executive summary** | DOCX | Cover page, spider chart, category scores, framework tree, scored requirements |
| **Audit presentation** | PPTX | Short deck for a committee: progress, results, scores, main gaps and planned controls |
| **Audit posture** | PDF | Full detail: results, scores, charts and observations per requirement |
| **Attestation to countersign** | PDF | Compliance status, commitments and tasks with a signature block, no scores or ratings |
| **Bundle with evidences** | ZIP | HTML snapshot bundled with all attached evidence files |
| **SoA builder** | HTML | ISO 27001 audits only: opens the Statement of Applicability report builder |

<figure><img src="../.gitbook/assets/audit-export-options.png" alt=""><figcaption><p><strong>Export options</strong> on an ISO 27001 audit, with the <strong>Audit</strong> and <strong>Action plan</strong> groups</p></figcaption></figure>

Exports leave the score of a _Not applicable_ requirement empty. Per-category scores in the reports follow the audit's scoring rules: N/A requirements are left out, or count at the target when **anchor N/A to target** is enabled. An **Overall** row closes the category table with the audit's own score. On a sum-based audit, category and overall scores are shown on the audit's scale.

When the audit has a documentation score, the reports show the implementation, documentation and maturity scores side by side, per category and per requirement, as [Framework Insights](../features/framework-report.md) does. The maturity score leads: the category radar plots it. The pair follows the **Show the documentation score first** setting. A requirement shows its documentation score as recorded, empty when none was entered; its maturity score counts a missing documentation score at the bottom of the scale. A reader who may not see the documentation score gets the implementation score alone. The CSV export adds `documentation_score` and `maturity_score` columns, and the Excel export adds a `maturity_score` column after the others. The import ignores that column: edit the two scores it is computed from.

Framework-specific exports, such as the [CyFun self-assessment](../features/framework-specific/cyfun.md#exporting-an-audit-to-the-workbook), are added to the list. Third-party respondents only get the posture PDF, and, once they have submitted their answers, the attestation and a ZIP of it with their evidence files. What they download follows the audit's field visibility for respondents: a verdict hidden from them is not in their copy. The attestation an auditor issues carries the compliance status.

The **Bundle with evidences** report opens with a table of contents, is written in the export language, and flags evidences whose file is missing instead of silently leaving them out.

## Evidence

Evidence justifies the status of a compliance requirement or proves that an applied control has been implemented. It can be a description, a link, or an uploaded file, and it can be attached to any number of applied controls or requirement assessments.

## Raising findings

With the **findings_from_requirements** [feature flag](../configuration/settings/feature-flags.md) on, a requirement assessment gains a **Findings** tab. **Raise a finding** records a non-compliance without leaving the requirement; the picker next to it binds an existing finding, so an issue raised elsewhere (a pentest binder, say) is tied to the requirement it violates. The audit's own findings collect in a [findings binder](findings-assessments.md#raising-a-finding-from-a-requirement) created on first use.

A finding belongs to one requirement assessment at a time. The picker only offers findings not bound to another requirement; to move one, edit the finding itself. Binding and unbinding are refused while the finding's binder is locked, and a locked audit does not take new findings. Raising needs permission to add findings, picking needs permission to change them.

## Related

- [Applied controls](applied-controls.md)
- [Findings binders](findings-assessments.md)
- [Perimeters](perimeters.md)
- [Vocabulary → Audit / Requirement / Evidence](../introduction/vocabulary.md)
