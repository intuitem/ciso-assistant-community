# Third-party risk

**Third-party risk management** (TPRM) is the discipline of evaluating the security and compliance posture of the vendors, suppliers, and service providers your organisation depends on.

CISO Assistant treats third parties as a first-class concern with their own object graph, separate from internal compliance work.

## Mental model

Four interlocking objects model the third-party landscape:

- **Entity** — a vendor, supplier, or service provider. The unit of organisational identity.
- **Solution** — a specific product or service provided by an entity. An entity can have many solutions.
- **Contract** — the formal agreement covering one or more solutions, with dates, renewal terms, and obligations.
- **Representative** — the person on the entity side who answers questionnaires and signs off on assessments.

## Entity assessment

The actual review of a third party is an **entity assessment**. It can:

- Use a questionnaire — custom, or imported from a library (CAIQ, SIG, …).
- Trigger an audit that lives in the entity's third-party workspace, so the third party can fill it in directly.
- Capture the residual risk you accept by working with this entity.
- Carry **labels**, to sort and filter assessments in the list. The list offers labels as an opt-in column and a filter, labels can be added or removed in bulk, and the CSV/Excel export of the list includes them. Only labels you are allowed to see appear, on screen and in the export.
- Carry [custom fields](../features/custom-fields.md), when the feature is enabled.

The entity assessment page summarises its questionnaire: a **Compliance** share (compliant plus half of partially compliant, over every applicable requirement) with the breakdown by result, and the **Maturity** score when the audit is scored. Each part follows the audit's [field visibility](../guides/customize-audit.md#field-visibility), and the summary needs permission to view the audit. An assessment without a questionnaire shows **No questionnaire attached**.

The entity assessments list exports to CSV and Excel, like the other lists: one row per assessment with its entity and solutions (name and reference ID), questionnaire and framework, status, assignment status, completion, review progress, dates, criticality, conclusion and observation. Related objects you cannot view are masked.

### The third-party workspace

The questionnaire behind an entity assessment is a real audit, and it lives in a folder of its own — a **third-party workspace** (an *enclave*, internally). The workspace is what makes the vendor's access safe: view rights granted there never reach up into the parent domain, so a representative sees their questionnaire and nothing else.

Each third party gets **one workspace per domain**, named after the entity. Everything the vendor relationship accumulates — evidences, tasks, the respondent group, the representatives' access — sits in that one folder and carries across assessment rounds.

{% hint style="warning" %}
Instances created before this rule was introduced gave each *assessment* its own workspace, so a vendor assessed several times held several. Upgrading consolidates them automatically at startup: only folders move, so links, exports and history keep working. If an entity is skipped because of a conflict, support can replay it with `python manage.py consolidate_entity_workspaces --entity "<name>" --apply`; without `--apply` the command prints the plan and changes nothing.
{% endhint %}

A third party only ever holds rights in a workspace, and a questionnaire only gets into one through its entity assessment: **Create audit** builds it there, **Link existing audit** moves it there. An audit cannot be created in a workspace or moved into one any other way.

A questionnaire stays in its workspace: it cannot be moved to a domain, even once its entity assessment is gone. Earlier versions moved a questionnaire to its perimeter's domain when its form was saved, out of the third party's reach; upgrading puts each of them back into its workspace at startup, with its answers, assignments and history, so the third party can open it again. To keep a third party's answers in a domain, open the audit and choose **Clone audit**. The copy carries the answers, the compliance and the scores into the domain you pick, with none of the third party's contacts on it. Evidence is not copied: the clone points to the evidence kept in the workspace. The third party can still change or remove that evidence while they have access, and the clone loses it if the workspace is deleted with its last entity assessment.

### Revisions

Reassessing a vendor is a **New revision**, from the entity assessment's page. It creates a fresh assessment for the same third party in the same workspace, with a questionnaire that carries over the previous round's answers, results and evidences — so the vendor confirms or corrects rather than starting from a blank form. Solutions, reviewers, authors, representatives, labels and custom field values come across too.

Two things deliberately do not: the **criticality** rating and its inputs, which are a judgement to be made again each round, and the source assessment itself, which is left untouched as the record of the previous round.

Because name and version identify an assessment within a domain, a revision needs a different name or a different version from the one it came from.

### The register

The entity list carries a **Last assessment** column — the most recent assessment for each third party, with its date and status — so the register answers "who is overdue for a review?" without opening anything. Third parties that have never been assessed are shown as **Never assessed**, and can be filtered on that.

## Tier

An entity's **tier** is its criticality on your organisation's scale, managed under **Third parties > Criticality**. The default scale has four tiers: _Critical_, _Important_, _Standard_ and _Low impact_. Solutions are ranked on the same scale.

The tier and the entity assessment answer different questions. The tier is a qualification: how much the vendor matters to you, and so how closely to follow it. The assessment is the vendor's posture: how well it protects what you entrust to it. A critical vendor can have an excellent posture.

Each tier can carry a **Compliance target**: the questionnaire compliance a vendor of this tier is expected to reach, set on **Third parties > Criticality**. Leave it empty for no target.

A tier is set in one of two ways:

- **Assessed.** A tiering form is filled for the entity and accepted. The form computes a value from the answers, and its bands and knock-out rules turn that value into a tier. Two forms ship with the platform, one of them built on the EBIOS RM stakeholder criteria.
- **Forced.** Someone who can edit the entity picks a tier directly, with an optional reason.

The latest decision wins, whichever way it was made. Each change is kept in the entity's **Tier history**: the tier before and after, who made the change, when, and which response it came from.

Solutions are tiered the same way, from a form whose subject is a solution (the **Solution tiering** library) or by hand, with their own **Tier history**. A vendor's tier can then follow its most critical active solution: the **From solutions to vendors** setting on the Criticality page is **Off**, **Suggest** (the vendor shows the tier its solutions call for) or **Raise automatically** (the vendor's tier is raised when a solution's tier changes or a solution is reactivated). A vendor's tier is never lowered automatically, and a raise shows in its history as **Raised by a solution**.

### Vendor posture

**Third parties > Overview** opens on the **Vendor posture** tab, which sets each vendor's latest questionnaire against its tier. Pick the **Posture metric** (**Compliance**, or **Score** on each questionnaire's own scale) and a view:

- **Tier list** — vendors per tier, split into **Below target** and **Meets target** when the tier has a compliance target.
- **Lanes** — one lane per tier, vendors placed by their compliance, with the tier's target drawn on the lane.
- **Quadrant** — choose from which tier to **Act first from**. Vendors of those tiers below target land in **Act first**, those above in **Maintain**; lower tiers read **Improve when due** and **Low concern**.

Unanswered requirements count against the vendor, and tier targets apply to compliance only. Clicking a tier opens the **Entity assessments** tab filtered on it.

See [Tiering your vendors](../guides/vendor-tiering.md) for the walkthrough and how to adapt the forms to your method.

## External ratings

Many organisations buy a continuous outside-in rating of their vendors. With the **external_ratings** [feature flag](../configuration/settings/feature-flags.md) on, entities gain an **External ratings** tab where those readings are recorded:

- **Rating provider** — SecurityScorecard, Bitsight, CyberVadis, and so on. The list is yours to define through [terminology](terminology.md).
- **Score** and **Scale maximum** — the value as the provider publishes it, plus the top of that provider's scale (100 for SecurityScorecard, 900 for Bitsight). Recording the scale is what lets scores from different providers be compared: a normalised 0–100 value is derived from the two.
- **Grade** — the letter rating, when the provider publishes one.
- **As of** — the date the provider published this reading.
- **Link** and **Observation** — where the report lives, and what you make of it.

Readings accumulate as history rather than overwriting each other — one per provider per day — so a vendor's trajectory is visible, not just its current number. Ratings sit alongside assessments rather than replacing them: an outside-in score is evidence, not an answer to a questionnaire.

## How the vendor answers the questionnaire

CISO Assistant supports two modes for getting the actual answers back from the vendor, depending on whether the third party is allowed to access your instance.

### Online mode — the representative logs in

This is the default workflow. You create a **representative** on the entity side, the platform issues credentials, and the representative logs into CISO Assistant directly to fill in the questionnaire. Their access is scoped: they only see the entity assessment(s) attached to their entity, and they land on the respondent dashboard inside a simplified layout: a header with your logo, their questionnaires, a language picker and their profile. There is no sidebar, search, command palette or chat assistant, so they never see the rest of your workspace.

This surface is gated by the **`auditee_mode`** [feature flag](../configuration/settings/feature-flags.md), which has to be on for the third-party login flow to be available.

Use this mode when:

- Your instance is reachable from the internet (or from the vendor's network).
- You want live progress visibility — answers land in the database as they're typed, so the dashboard updates in real time.
- You want comments, validation flows, and the full audit trail to apply to the vendor's answers automatically.

> Don't confuse this with the [Assignments / respondent mode](../features/assignments.md) feature — that one is for **internal** users splitting one audit across teammates using the `respondent` role within your own organisation. The third-party flow described here is for **external vendors** answering through the auditee surface.

### Offline mode — Excel exchange via the data wizard

Many organisations don't want to expose their CISO Assistant instance to third parties — for security, network, or contractual reasons. In that case, the platform supports a fully **file-based round trip**:

1. **Export the questionnaire from the framework page.** On the framework backing the entity assessment, use the **Export to Excel** action. You get an `.xlsx` file containing every requirement of the framework, structured so the vendor can fill in the answers, observations, and supporting evidence references in dedicated columns.
2. **Send the file to the vendor.** Email, secure file share, sneakernet — whatever channel your procurement and security policies allow. The vendor opens the spreadsheet in any tool that can edit Excel.
3. **Receive the filled-in file back.** The vendor returns the spreadsheet with their answers populated. No platform access was needed at any point.
4. **Re-import via the data import wizard.** Use the [data import wizard](../configuration/data-import.md) to upload the filled-in spreadsheet. The wizard maps the rows back to the requirement assessments on the existing entity assessment, populating answers, observations, and any other captured columns.

Use this mode when:

- Your instance can't be (or shouldn't be) exposed to the vendor's environment.
- The vendor refuses to log into a third-party platform.
- You want a tangible artefact — the signed-off Excel — as part of the audit record.

Both modes produce the **same internal state** at the end: a populated entity assessment with per-requirement answers and observations. You can mix them within an organisation (online for one vendor, offline for another) or switch a single vendor from one mode to the other mid-cycle if the situation changes.

## Why a separate model

Treating third parties as a parallel surface — rather than just "another perimeter" — matters because:

- Permissions differ: third-party representatives need restricted access, not full role-assignment privileges in your domain.
- Lifecycle differs: contracts have renewal dates, vendors come and go, but your internal frameworks stay stable.
- Reporting differs: TPRM dashboards aggregate across many entities, not down inside one.

## Related

- [Domains](domains.md)
- [Audits](audits.md)
- [Guide → Third-party risk management](../guides/tprm.md)
- [Guide → Tiering your vendors](../guides/vendor-tiering.md)
- [Vocabulary → Entity / Solution / Contract / Representative / Entity assessment](../introduction/vocabulary.md)
