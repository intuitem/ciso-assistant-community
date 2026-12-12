---
description: Cross-cutting analytical views — impact graph, priority/effort matrix, timeline — across the whole estate
---

# Insights

{% hint style="info" %}
**Enterprise (PRO) feature** — ships in the Enterprise edition and is not reachable on the community edition. No feature flag; visibility depends only on edition + the per-view permissions listed below.
{% endhint %}

The **Insights** menu groups three cross-cutting analytical views that don't belong to any single object — they aggregate across all your applied controls and assessments to surface estate-wide patterns.

## Where this sits in the analytical stack

Insights is the **cross-cutting / estate-wide** layer of the platform's advanced analytics. Two more focused layers exist in community for the per-audit and per-framework views:

| Surface | Scope | Edition | Gating |
|---|---|---|---|
| **[Audit advanced analytics](audit-analytics.md)** | One audit | Community | `advanced_analytics` flag |
| **[Framework report](framework-report.md)** | One framework, every live audit using it | Community | None (permission-gated) |
| **Insights** (this page) | Cross-cutting (impact graph, priority/effort, Gantt timeline) | Enterprise (PRO) | None (permission-gated) |

## Where to find it

Sidebar → **Insights**. The group hosts three sub-pages.

## What's in the menu

### Impact analysis

`/insights/impact-analysis` — a force-directed **graph explorer** linking applied controls to the audits, requirements, risk scenarios, and assets they touch. Useful for answering _"if we drop this control, what coverage do we lose?"_ and for spotting controls that carry an outsized share of compliance load.

Underlying endpoint: `/applied-controls/impact_graph/`.

### Priority review

`/insights/priority-review` — places applied controls on an **impact × effort matrix** and turns each control's quadrant into a suggested priority:

| Quadrant | Rule | Suggested priority |
|---|---|---|
| **Quick Wins** | impact Medium or more, effort XS or S | P1 |
| **Major Projects** | impact Medium or more, effort M, L or XL | P2 |
| **Fill-ins** | impact Low or Very low, effort XS, S or M | P3 |
| **Questionable** | impact Low or Very low, effort L or XL | P4 |

What's on the page:

- **Counters** — **Open quick wins**, **No priority yet**, **Priority differs from quadrant**, **Not estimated**. Click one to filter the table.
- **Matrix and quadrant cards** — click a cell or a quadrant to filter the table.
- **Domain** picker and **Include done controls** toggle (done = Active or Deprecated, hidden by default).
- **Table** — Impact and Effort are editable in place; the quadrant, suggestion and counters update right away. The Priority column shows the current value and, when it differs, the suggested one.
- **Apply suggestions (n)** — sets the suggested priority on the ticked rows. Controls without a priority are ticked by default; a control whose priority differs from its quadrant is only changed if you tick it. A control whose priority changed since the page loaded is skipped.

Each change goes through the normal edit path (audit log, webhooks, ITSM sync). Only controls you can change get a checkbox and editable cells.

Underlying endpoints: `/applied-controls/impact_effort/` (`?folder=<uuid>`, `?include_done=true`) and `/applied-controls/apply_priority_suggestions/` (at most 100 controls per call). Both are in the community API.

### Timeline view

`/insights/timeline-view` — a **Gantt chart** plotting applied controls, compliance assessments, risk assessments, business impact analyses, findings binders, and security exceptions on a single timeline, with swimlanes by domain.

Controls:

- Toggle each category on/off independently.
- Filter by one or more domains.
- Zoom between weekly / monthly / yearly.
- Optional "use creation date as start" toggle for items without an explicit start date.

It's the answer to _"what's actually on our calendar across all programmes?"_

## Permissions

All three views require: `view_perimeter`, `view_riskscenario`, `view_referencecontrol`, `view_assessment`, `view_riskassessment`. Anyone with those permissions on the Enterprise edition sees the menu.

## Related

- [Audit advanced analytics](audit-analytics.md) — single-audit deep dive (community feature, separate)
- [Applied controls analytics](applied-controls-analytics.md) — applied-controls dashboard with filters
- [Dashboards](dashboards.md)
- [Mapping explorer](mapping-explorer.md) — different graph view (framework-to-framework)
- [Feature flags](../configuration/settings/feature-flags.md)
