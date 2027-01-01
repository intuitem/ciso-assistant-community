---
description: Author a whole library — frameworks, matrices, threats, controls, presets — as a draft document, then publish it through the standard loader
---

# Library builder

The **Library builder** is the single place to author library content in CISO Assistant. It sits in the sidebar under **Catalog → Library Builder**, and replaces the earlier per-object builders (framework builder, matrix editor, preset editor): they are now surfaces _inside_ one builder rather than separate tools.

Reaching it needs permission to add at least one kind of catalog object — a framework, a risk matrix, a threat, or a reference control.

You edit a **draft document** — a `LibraryDraft` — not live database objects. Think of it as a spreadsheet editor for a library: you assemble frameworks (with requirement trees that can reference reference controls and threats), risk matrices, threats, reference controls, and journey presets into one draft, and nothing touches the live catalog until you **publish**. Publishing hands the draft to the **standard library loader** — the same code path that imports any built-in or community library — so authored content behaves exactly like everything else: versioned, upgradable, exportable.

Because a draft serializes to a plain library **YAML**, you can also export it and re-import it on another instance, or import an existing library YAML straight into a new editable draft.

{% hint style="warning" %}
**Experimental.** The menu entry now sits alongside the rest of the catalog, but the builder still answers at **`/experimental/library-builder`** while its UX is being polished — the URL may move once it graduates, and individual surfaces may change between releases. Your drafts and published libraries are not at risk. Feedback is welcome.
{% endhint %}

## Concepts in one minute

- **Draft (`LibraryDraft`)** — the working document. Editing a draft never mutates live objects.
- **Identity** — a library is identified by its **packager** and **ref_id** (e.g. `packager = acme`, `ref_id = my-policy`). Every URN in the library derives from them: `urn:acme:risk:framework:my-policy`. The packager holds at most 32 characters. Identity is **editable while the library is a draft** and **frozen on first publish** — renaming a draft rewrites the whole URN family for you; once published, it's locked.
- **Publish** — the library-level action (on the draft page) that hands the draft to the standard loader, materializing its objects live and freezing the identity.
- **Library publication states** (the badge on the draft page and the builder list):
  - **Draft** — never published; identity still editable.
  - **Published** — published, with no changes since.
  - **Published · unpublished changes** — published, but edited since; publish again to push the edits live.
- **Save state** — separate from publication. Inside each object editor (framework/matrix/quick form/preset) the badge tracks whether your local edits are **saved to the draft** yet — **Empty**, **Saved to draft**, or **Unsaved changes**. You save in the editor; you publish from the draft page.
- **Adopt** — bring an existing custom library (or a library-less framework left by the old builders) into a draft so you can keep editing it, identity preserved.
- **Clone** — copy objects _by value_ from another library or draft into yours, rebased onto your URN family so they evolve independently.

## Getting started

### Author a single framework or matrix (simple mode)

For the common case — one framework, or one matrix, with no other objects — you don't need to think about libraries at all.

1. Open **Catalog → Library Builder**.
2. Click **New framework**, **New matrix** or **New quick form**.
3. Enter a **name** and a **packager** (your namespace, e.g. `acme`). The packager is remembered after the first time, and the default can be set instance-wide (see [Set the default packager](#set-the-default-packager)).
4. Click **Create and edit**. The wrapping library is minted behind the scenes — its ref_id is slugged from the name and de-duplicated against your corpus — and you land straight in the object's editor.
5. Edit and save, then publish from the draft page.

The draft page shows a **Simple view** for single-object libraries and a toggle to the **Full view** when you need the library-level surfaces.

### Author a full library (multiple objects)

1. Open **Catalog → Library Builder** and click **New Library Draft**.
2. Set the **name**, **packager**, and **Reference ID** (the ref_id). The assembled URN previews live below the inputs, and an identity check warns if it collides with an existing library or object ("This identity collides with … existing object(s)") or confirms "Identity is free."
3. Click **Create**. You land on the draft page in Full view.
4. Add objects from the draft page:
   - **Framework** — opens the framework editor (requirement tree, scoring, implementation groups, and node-level references to reference controls and threats).
   - **Risk matrix** — opens the matrix editor (levels, grid, palette, translations).
   - **Threats** and **Reference controls** — table editors for the catalog objects a framework can reference.
   - **Preset** — a journey preset that scaffolds objects for a recurring assessment.
5. Save as you go. The draft's **Contents** column summarizes what it holds (e.g. _1 framework, 2 threats_).
6. Publish when ready (see [Publishing and lifecycle](#publishing-and-lifecycle)).

## Authoring frameworks

A framework is a tree of **requirement nodes**. Open the framework editor from a draft, then use these recipes. You don't have to start from a blank page — [adopting or cloning](#bringing-in-existing-content) an existing framework is often the faster route.

### Build the requirement tree

1. Click **Add top-level node** at the bottom, or the **Add child** menu inside an existing node to nest.
2. Pick a preset from the node-type menu:
   - **Blank node** — start empty and flip the flags yourself.
   - **Group** — a section header (not assessed).
   - **Requirement** — a leaf the analyst will answer.
   - **Splash screen** — a presentational markdown block (intro, methodology).
3. Fill in the **ref_id** (e.g. `5.3.2`) and **name**. The name field warns past 180 characters (200-character limit).
4. Grow the tree from the keyboard:
   - `Alt + →` / `Alt + ←` — indent / outdent the focused node.
   - `Alt + Enter` — add a child; `Alt + Shift + Enter` — add a sibling below.
   - `⌘ + .` / `Ctrl + .` — toggle assessable.
5. Drag the grip handle (left of any node) to reorder against siblings.
6. Save with `⌘ + S` / `Ctrl + S` as you go — the editor's badge flips between **Unsaved changes** and **Saved to draft**.

### Require an evidence

Under **Advanced** on an assessable node, tick **Evidence required**. Respondents then cannot submit an assignment while that requirement carries no evidence. See [Assignments](../../features/assignments.md#requirements-that-require-an-evidence).

The **Typical evidence** field next to it stays descriptive: it tells the respondent what to look for, it does not make the evidence compulsory.

### Add implementation groups (IGs)

For tiered selection (e.g. _Basic_ / _Standard_ / _Advanced_):

1. Open **Framework Settings** → **Implementation groups** → **Add group**, and set each group's **ref_id** (`IG1`), **name**, **description**, and **Selected by default**.
2. On each requirement node, use the **Implementation groups** chip selector to tick the IGs that include it. An empty selection means _every IG_ includes the node.

See [Implementation groups](../../concepts/audits.md#implementation-groups) for the conceptual context.

### Add a scoring scale

1. Open **Framework Settings** → the scoring section.
2. Set **Minimum score** and **Maximum score** (e.g. 0–5 for CMMI-style, 0–100 for percentage).
3. Choose **Aggregation**: _Average_ (leaf scores average up to the parent) or _Sum_.
4. Under **Score scale**, **Add scale level** for each level and set its **score**, **name** (_Initial_, _Managed_, _Defined_…), and **description** (the criteria for reaching it).
5. Set the defaults proposed to every new audit of the framework:
   - **Score calculation method** — **Average**, **Sum**, or **Average of averages** (each category is averaged, then the category averages), as the [score calculation method](../../guides/customize-audit.md#score-calculation-method) of an audit.
   - **Target score** — the score the audit aims at.
   - **Anchor N/A to target score** — not-applicable requirements count as the target score instead of being left out. It needs a target score: clearing the target clears it too.

   These are only defaults: each audit can change them on its own form. The CyFun 2025 framework uses them to match the CCB tools (see [CyFun](../../features/framework-specific/cyfun.md#before-you-export)).

Match the standard the framework comes from (CMMI 0–5, NIST CSF 2.0 1–4) rather than inventing a scale, and document each level so an analyst can tell level 3 from level 4. (Per-requirement score overrides are a library-YAML feature, not exposed in the builder UI — author them in [Excel/YAML](excel.md) if you need them.)

### Add questions and choices

On a requirement node, click **Add question**:

- **Boolean** — a yes/no question (e.g. _"Is the policy reviewed annually?"_). Use the Advanced disclosure to set a **weight** or a **depends_on** rule (show only when a previous question on the node has specific answers).
- **Single choice** — a scoring question where each choice contributes points. Under the question, **Add choice** and set per choice:
  - **Value** — the label.
  - **Score** (`add_score`) — points contributed when picked.
  - **Result** (`compute_result`) — optionally map to a compliance result (`compliant`, `partially_compliant`, `non_compliant`, `not_applicable`). Contributing choices aggregate _worst-wins_, with `not_applicable` neutral. The legacy literals `true` / `false` are still read as `compliant` / `non_compliant`.
  - **Color** — optional, for visual differentiation.

The order in the editor is the order respondents see. Keep conditional (`depends_on`) chains shallow — a single hop is easy to reason about; chains are expensive to debug.

By default, questions are numbered under their requirement — `1`, `2`, …, a new question taking the next number after the highest one used: their URN ends with `…:question:1`, and their choices with `…:question:1:choice:1`. To refer to a question by name in CEL, give it a ref_id such as `headcount` before its first save: its URN then ends with `:question:headcount`, and a rule reads `answers["<requirement>:question:headcount"].value`.

`<requirement>` is the requirement's id inside its URN, set when the requirement is first saved: its ref_id lowercased, with each run of characters other than `a`–`z`, `0`–`9` and `[]()._-` replaced by a single `-` (accented letters included) (`A 1/Access` gives `a-1-access`), and a `-2`, `-3`, … suffix when that id is already taken. A requirement without ref_id gets a generated id, and imported requirements keep the id already in their URN.

### Add outcome rules

Outcome rules judge each audit of the framework and show on the audit page. To label a result based on the maturity score (_Bronze_ at 60+, _Silver_ at 80+, _Gold_ at 95+ on a 0–100 scale):

1. Open **Framework Settings** → **Outcome rules** → **Add rule**.
2. Per tier, set a **ref_id** (`bronze`), a **CEL Expression** (a boolean, e.g. `assessment.maturity_score >= 60`), a **Label** (what reaching this tier means), and a **color**.
3. Every matching yes/no rule applies; use the literal `true` as a catch-all default tier. The **CEL context reference** toggle lists the variables expressions can read.

Rules can do more than label a score:

- **Number rules.** Set **Result** to **Number** to compute a value instead of a yes/no verdict (an average, a count). Number rules below it and every yes/no rule read it as `values.<ref_id>`; with a label, the value shows on the audit to those who see its **Score**.
- **Rule order.** Number rules run first, in order, each seeing the ones above it. Yes/no rules then run in order and see the yes/no rules above them that fired, as `computed_outcomes` — so a summary rule such as `"maturity" in computed_outcomes && "exclusions" in computed_outcomes` goes below the rules it reads.
- **Maturity level.** Set **Result** to **Maturity level** (offered when the framework has implementation groups) to give the audit the highest level fully met, level by level, as in Essential Eight. Pick the implementation groups under **Levels, lowest first** and name level 0 in **Name of level 0**. Only requirements tagged with a level count: a requirement with no implementation group is left out of every level, even though elsewhere an untagged requirement belongs to every group, so tag each requirement that must count. A level is met when the level below it is met and every requirement tagged with it passes: compliant or not applicable pass, partially compliant and non compliant fail, and a requirement not yet assessed leaves the level pending. Tick **One level per top-level section** to rate each section separately, the audit then getting the lowest of them; tick **Requirements tagged with a lower level count at higher levels too** when requirements carry only the level that introduces them. The **How the level is computed** panel shows the result in plain words. Every rule reads the level as `values.<ref_id>`.
- **Weakest link.** Set **Result** to **Weakest link** to rate each node at a given **Depth of the rated nodes** (1 = top level) by its worst requirement, not applicable ones aside, as in ASD Essentials. The audit, or each top-level section with **One summary per top-level section**, is scored as the weighted mean of its rated nodes (compliant 1, partially compliant 0.5, non compliant 0, not assessed 0). A section where no rated node is assessed, or where all are not applicable, has no score and is left out of the overall score rather than counted as 0: one compliant section next to a wholly unassessed one gives 100%. **Result names (optional)** renames the results, for instance _Fully effective_. Number rules read the overall score, as a percentage, as `values.<ref_id>`.
- **Applies to.** When the framework has implementation groups, limit a rule to some of them: it then applies only to audits whose scope includes one of these groups (or covers the whole framework, with no group selected). Use it for criteria that differ by level, as the CyFun 2025 [conformity criteria](../../features/framework-specific/cyfun.md#checking-the-ccb-conformity-criteria) do.

What an expression can read:

| Variable                                               | Fields                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `assessment`                                           | `implementation_score`, `documentation_score`, `maturity_score`, `target_score`, `anchor_na_to_target` (whether N/A counts at the target), `score_calculation_method` (`average`, `sum` or `average_of_averages`), `selected_implementation_groups`, and the answer counts (`score_sum`, `score_max`, `answered_count`, `total_count`)                                                                                                       |
| `requirements["NODE_ID"]`                              | `score`, `documentation_score`, `maturity_score`, `max_score`, `result`, `status`, `implementation_groups`                                                                                                                                                                                                                                                                         |
| `groups["GROUP_ID"]`, `sections["NODE_ID"]`            | the scores of their requirements (`implementation_score`, `documentation_score`, `maturity_score`), `scored_count`, `total_count`, `not_applicable_count`, `done_count` (status **Done**), `missing_score_count` (applicable requirements with an empty score) and `min_maturity_score` (the lowest requirement maturity); sections also `depth` (1 at the top level) and `ref_id` |
| `answers["…"]`, `values.<ref_id>`, `computed_outcomes` | question answers, number rules, yes/no rules above                                                                                                                                                                                                                                                                                                                                 |

Scores are the ones the audit page shows — same calculation method, over the requirements in the audit's scope — but unrounded: a maturity of 2.497 shows as 2.50 and does not reach 2.5. A score is `-1` when nothing counts (nothing scored, or a group or section with no requirement in scope): a minimum such as `>= 3.0` then fails, but an upper bound such as `< 2.0` holds, so a rule that flags low scores should also check the score is not `-1` (or, for groups and sections, that `scored_count > 0`). A requirement's `maturity_score` is the average of its implementation and documentation scores, or `-1` when it isn't counted (not scored, or not applicable without [N/A anchoring](../../guides/customize-audit.md#anchor-na-to-target-score)).

An empty documentation score counts as the bottom of the scale, so no score can tell it from one entered there. A rule that needs both scores of every applicable requirement should check `missing_score_count == 0`, which looks at the implementation score, and at the documentation score when the audit uses it. Editing an audit normally fills in its empty documentation scores; with such a rule in the framework, they stay empty.

Rules are evaluated again after every score, result, status or scope change, so prefer the group and section fields to loops over requirements: `groups["K"].min_maturity_score >= 3.0` checks every key measure at once, where `requirements.all(k, …)` is much slower. Requirement visibility expressions run before the scores are computed and cannot read them, nor `groups`, `sections` or `values`.

Saving the framework, and loading or updating its library, refuses a rule that names a requirement, group or section that doesn't exist, reads a yes/no rule listed below it, or has an unknown kind: at runtime such a rule would only fail silently.

### Reference reference controls and threats from a requirement

A requirement node has **Add reference control** and **Add threat** pickers. Each offers the objects available to the draft — those defined in the same draft, plus objects from libraries the draft **depends on** — with tabs to _link an existing_ object, _create a new_ one, or browse another library. Picking an object from another library automatically records the dependency so the reference resolves at load time.

Bundle controls and threats in the same library as the framework when the framework prescribes its own catalogue (e.g. CIS Controls v8); otherwise ship them separately so the framework stays leaner and users can mix and match.

## Authoring risk matrices

A risk matrix declares the **probability** scale, the **impact** scale, and the **risk** levels their combination yields. New matrices seed as 3×3. The matrix editor page presents its content as stacked sections — **Probability**, **Impact**, **Risk**, and **Grid** — and its only action is **Save to draft**; validation and publishing happen at the library level from the draft page.

### Set up the levels

1. Fill in the matrix **name** and optional description.
2. In the **Probability** section, use **Add level** / **Remove level** (the trash icon) to reach the count you want (a 5×5 needs 5). Per level set the **abbreviation** (`VL`, `L`, `M`, `H`, `VH`), **name**, **description** (anchor it with numbers where you can — _"More than 10 per year"_ is testable, _"Frequent"_ isn't), and a **Color**.
3. Repeat in the **Impact** section.
4. In the **Risk** section, set the number of risk classes and each one's name, description, and colour.

The editor enforces a minimum of 2 levels per axis.

### Edit the grid

The **Grid** section maps every `(probability, impact)` pair to a risk level:

- **Click** a cell to cycle to the next risk level, or **hover** it and pick a level directly from the dropdown. Focusing a cell and pressing `Enter` / `Space` cycles too.

Deleting a risk level that cells still point at is the most fragile operation: affected cells fall back to the first risk level. Prefer cloning to a new matrix over destructive level removal on a matrix already in use. (The publishable check surfaces such issues when you **Validate** on the draft page — see below.)

### Customise the EBIOS RM scales

The **EBIOS RM rating scales** section holds the scales EBIOS RM studies apply with this matrix: the **Workshop 2 · Pertinence of RO/TO couples** grid, and the **Workshop 4 · Likelihood of operating modes** grid (success probability × technical difficulty) used by the [standard and advanced quotation methods](../../guides/ebios-rm.md#standard-and-advanced). They start from the **EBIOS RM guide values**; click **Customise** to edit them, a cell click moving it to the next level, and **Back to the guide values** to undo.

### Apply a colour palette

Each level section offers four colour palettes — **classic** (green→red), **accessible** (Wong's colourblind-safe set), **warm**, and **cool** — as swatch buttons. Selecting one rewrites every colour in that section in order (overwriting custom hex). Apply the same palette across sections for a coherent look; the _accessible_ palette is the safe default, and keeps risk-level colours monotonic (green → yellow → orange → red).

## Authoring quick forms

A [quick form](../../concepts/quick-forms.md) is a short questionnaire made of pages. Start one with **New quick form** on the builder list, or copy a shipped one into a draft with [Import objects (clone)](#clone-objects-from-another-library-or-draft) and click **Edit visually**. Changing a copy is usually faster than starting blank: the vendor tiering forms are a good base for your own tiering method.

### Build the pages and questions

1. Use **Add page** (or **Add page below** on an existing page) and give each page a name. The table of contents on the left jumps between pages.
2. On a page, click **Add question** and pick its type: **Single choice**, **Multiple choice**, **Boolean**, **Text**, **Number**, **Date**, **File upload**, or **Object reference** (pick an object of the platform, such as a vendor).
3. For a choice question, **Add choice** and set, per choice, its value, a **score** (the points it contributes), and a **description**. Respondents see the description behind an info icon next to the choice: use it to say what the level means, so two people pick the same one.
4. Under **Advanced** on a page, set a weight, an annotation, whether evidence is expected, and a visibility condition on earlier answers.
5. Set each page's **Page score**: **Sum**, **Maximum** or **Average** of its question scores. Rules read it as `pages["PAGE_ID"].score`.

### Score the form and name its subject

Under the form's description, write in one sentence when to use it. People see it as **Use it when**, [next to what the form does](../../concepts/quick-forms.md#say-what-the-form-is-for).

Open **Form settings** at the top of the editor:

- **Score** — how the form score is built from the answers: **Sum of questions**, **Average of questions**, **Sum of page scores** or **Average of page scores**, with a minimum and maximum. Rules read the unrounded value as `response.score`. Scores are decimals: write `3.0` rather than `3` when testing equality.
- **Subject** — the question where respondents pick what the form is about, for example the vendor being assessed. Only a question that picks a single object can be used. A subject is required for [On accept](#write-back-on-accept).

### Add rules to a form

Rules work as they do for [frameworks](#add-outcome-rules): under **Outcome rules**, **Add rule**, then set an ID, a **CEL Expression**, a label and a color. Set **Result** to **Number** to compute a value instead of a yes/no verdict. Number rules run first, in order, and later rules read them as `values.<ref_id>`.

To write an expression, **Insert condition** builds a test on a question's answer (_is_, _includes_, _is answered_…), and **Use a page's score** inserts a page score. For instance, the EBIOS RM tiering form computes its threat level as `values.dependency * values.penetration / (values.maturity * values.trust)`, from four number rules that turn each answer into a level from 1 to 4.

| Variable | Fields |
| --- | --- |
| `response` | `score` (unrounded), `score_sum`, `score_max`, `answered_count`, `total_count`, `complete`, `scored_complete` (every scored question is answered) |
| `pages["PAGE_ID"]` | `visible`, `score`, `score_max`, `answered_count`, `total_count` |
| `answers["QUESTION_ID"]` | `value`, `score`, `selected_choices`, `weight`, `type`, `answered` |
| `values.<ref_id>`, `computed_outcomes`, `hidden_pages` | number rules, yes/no rules above that fired, pages hidden by their condition |

Page visibility conditions run before the rules and cannot read `values`. Saving refuses a rule that names a question, a page or a rule the form does not have, or reads a yes/no rule listed below it.

### Write back on accept

The **On accept** section of **Form settings** says what an accepted response writes onto its subject. It needs a subject question. Today it can set a vendor's criticality tier:

1. Tick **Assign the vendor's criticality tier**.
2. Choose where the tier comes from. You can combine both:
   - **From the form score** — bands on `response.score`.
   - **From rules** — **Use a rule** and pick a rule of the form. A number rule gets bands, like the form score. A yes/no rule gives at least its tier when it fires: a knock-out, such as _a regulated critical function makes the vendor Critical_.
3. For bands, list the tiers from the most critical down, each with the lowest value that reaches it (**from**). Leave the last band empty to catch everything below. **Add a band** for more.

When several bands and rules apply, the highest tier wins. A response where nothing applies writes nothing and goes to review.

<figure><img src="../../.gitbook/assets/tiering-builder-on-accept.png" alt="The On accept section of the EBIOS RM tiering form: four bands on the threat level"><figcaption><p>Bands on a number rule: Critical from 2.5, Important from 0.9, Standard from 0.2, Low impact below</p></figcaption></figure>

The editor warns when no question gives points but bands read the form score, and when a band names a tier your scale does not have. Bands must go from the most to the least critical tier with decreasing minimums.

Use **Preview** to fill the form as a respondent would and check the computed values before you publish. See [Tiering your vendors](../../guides/vendor-tiering.md) for the full loop.

## Authoring journey presets

A **journey preset** is a reusable template for a journey — the bundle of audits, risk assessments, and supporting objects a team applies to a new perimeter (_new project intake_, _supplier onboarding_, _annual ISO recertification_). Open the preset editor from a draft.

### Add steps

1. Click **Add step**, or hover the gap between two steps and click **Insert step** to splice one in.
2. Per step set a **title** (a verb phrase users see in the journey progress — _"Define the perimeter"_, _"Run the audit"_), an optional **description**, and an **ID** (auto-generated `step_1`…; edit to something meaningful like `perimeter_setup`).
3. Tick **Needs approval** if the step must be signed off: nobody can mark it as done, it is completed when an approver approves it. When an existing journey is upgraded, a step already done or skipped stays as it is. Approvers are not part of the library: an administrator can set them on the installed template (see [Security in projects](../../guides/security-in-projects.md#optional-set-who-approves)).

Keep one milestone per step — the instantiation UI uses step boundaries as natural pause points.

### Point a step at something

Each step can land the user on _something_ when they reach it. Set the pointer mode:

- **None** — no landing target.
- **Model** — a model list page (e.g. `assets`, `applied-controls`) where the user picks or creates their own, _or_ an object the preset scaffolds (see below).
- **URL / report** — an external SOP or embedded handbook link (relative or absolute).

### Scaffold objects

When a step should create an object at instantiation time, set its target model and click **Add {type}** (e.g. _Add compliance assessment_). Supported target models:

- **`compliance-assessments`** (audit) — set **ref**, **name**, a **framework** (from the loaded-library dropdown), and the **implementation groups** to scope to.
- **`risk-assessments`** / **`business-impact-analysis`** / **`ebios-rm`** — set ref, name, description, and a **risk matrix** where applicable.
- **`findings-assessments`** — set ref, name, and a **category** (`pentest`, `audit`, `review`, `other`).
- **`assets`** — set ref, name, and an **asset type** (`SP` Supporting / `PR` Primary).

The step focuses on the scaffold you just added. Scaffold objects the preset always creates; point (no scaffold) at objects the user supplies.

The framework and matrix fields store the **library URN**, not the object's own URN — so a preset shipped as YAML resolves on any instance where the referenced library is loaded. The editor handles this: you pick from a loaded-library dropdown.

### Cross-step focus and parameters

- **Cross-step focus** — to have several steps act on the _same_ scaffold (_"Set up"_ → _"Fill in"_ → _"Sign off"_ on one audit): scaffold the object once on one step, then on the others (same target model) use the **Or open a scaffold from another step** dropdown to point at it. Renaming the scaffold's ref updates every step that points at it. Scaffolding twice creates two objects.
- **Parameters** — a step whose pointer mode is **URL / report** has a **Params** section with **Add param** for key/value parameters (comma-separate a value for arrays).

## Multi-language authoring

Frameworks, matrices, and presets all support translations, with the same flow:

1. In the object's settings (or the Languages strip), add a **target language** from the dropdown.
2. Switch to that language with the **language selector** — the editor enters translation mode, splitting every translatable field into a read-only base value and an editable translation.
3. Click **Copy base** to seed untranslated fields with the base content as a starting point (existing translations are preserved), then walk through every field. An asterisk (`*`) flags fields that still have no translation, and a `translated/total` counter shows live coverage — it turns green at 100%.
4. Save.

Author in the base language first, and don't translate `ref_id`s, URNs, or matrix abbreviations — they're identifiers, not user-facing text. Removing a language (via the `×` on its chip) drops every translation for it, after a confirmation.

## Bringing in existing content

### Import a library YAML

1. On the builder list, click **Import YAML** and choose a `.yaml` / `.yml` file.
2. The file is parsed and validated, and a **new editable draft** is created from it.
3. The **packager and Reference ID remain editable** (the draft is not published), so you can rename the identity — renaming rebases the whole URN family — before publishing under your own namespace.

### Adopt a custom library

To keep editing a library that's already loaded:

1. On the builder list, pick the library from the **Adopt a custom library…** select and click **Adopt**.
2. A draft is created that keeps the library's identity. Editing and re-publishing upgrades the loaded objects in place.

Library-less frameworks left by the retired standalone builder appear in the same select under **Custom frameworks (no library yet)** and can be adopted the same way.

Adopt applies only to **custom** libraries (`builtin = false`) — you can't adopt a library shipped with the product, because its identity isn't yours. Built-in content can still be **cloned** or **referenced**.

### Clone objects from another library or draft

When building a draft, copy objects **by value** from an existing source:

1. In the draft's **Import objects (clone)** card, use the source select. It groups **Stored libraries** and **Your drafts**.
2. Pick the source and the objects to copy. They are copied into the current draft and **rebased** onto its URN family, so the clones belong to your library and evolve independently of the source.

When a cloned framework references a control or threat _outside_ the selection, you choose per reference how to resolve it: **skip** (drop the link — a self-contained framework, the default), **pull-in** (also copy the referenced object), or **reference** (keep the original URN and record a dependency on the source library).

### Convert between a quick form and a framework

A quick form and a framework share the same building blocks: a page of a quick form is a requirement with its questions. The builder converts one into the other, so a questionnaire can start as a quick form and become an audit framework, or the reverse.

1. On the draft page, find the object to convert.
2. Click **Convert to framework** on a quick form, or **Convert to quick form** on a framework.
3. The converted copy is added to the same draft and opens in its editor. The source stays in the draft: delete it if you no longer need it.

| From | To | What is carried over | What is left behind |
| --- | --- | --- | --- |
| Quick form | Framework | Each page becomes an assessable requirement, with its questions, choices, scores, translations and conditions. A question that uses a scale gets the scale's levels as its choices. | Outcome rules, scales, form score settings, the subject question, **On accept** and page scores |
| Framework | Quick form | Each assessable requirement that has at least one question becomes a page, with its questions, choices, scores, translations and conditions. A page also gets the visibility conditions of the sections above it. | Requirements without questions, sections and the questions placed on them (pages cannot be nested), scoring scale, outcome rules |

A framework with no assessable requirement carrying questions cannot be converted.

The two kinds read different values in their conditions: a quick form has `response` and `pages`, a framework has `assessment` and `requirements`, and both have `answers`. A visibility condition that does not work in the new object is not copied, and a message lists the pages or requirements it was on: write their condition again in the editor.

The copy gets new identifiers in the draft's URN family, so it has no link to audits or requests filed against the source. A library holds at most one framework and one quick form: the button only shows when the draft has none of the target kind.

## Publishing and lifecycle

Publishing is a **library-level** action on the draft page. The object editors (framework/matrix/quick form/preset) only **save to the draft**; you publish the whole library from the draft page toolbar, which has three controls: **Validate**, **Export**, and **Publish**.

### Validate

Click **Validate** to run the publishable check. The result renders in a panel: it reports **This library is publishable** when clean, or lists **errors** (which block publishing) and **warnings**. Use it before publishing to catch problems — unresolved references, a matrix with out-of-range cells, a name over 200 characters, and so on.

### Publish

Click **Publish** to hand the draft to the loader. On the first publish this **freezes the library's identity** (its URN family) and materializes the live objects. Re-publishing updates the existing library in place, by URN, so dependents (audits, mappings, other libraries) follow the same object identities.

The server enforces the rules and the UI prompts you when needed:

- **Version bump** — re-publishing changed content requires a higher version; you're asked to confirm the bump. Content that hasn't actually changed is refused.
- **Score-boundary changes** — if a scoring change affects existing assessments, a panel asks you to choose a **strategy** before the publish proceeds.
- **Removing preset steps** — if publishing would drop steps from a preset already in use, you're warned (with a count of steps that have user progress) and asked to continue.
- **Validation errors** — a failing publish drops the error list into the validation panel.

Only the objects and audits you're allowed to see are considered — the whole flow is RBAC-scoped.

The publication badge on the draft page (and the builder list) reflects the result: **Draft**, **Published**, or **Published · unpublished changes**, with the last-published timestamp shown alongside.

### Export as YAML

Click **Export** to download the library in library-format YAML — ready to load on another instance via the [Libraries](../libraries/README.md) section, or to commit to source control. If the draft has unpublished changes, export asks you to **publish first** (or confirm you want a working-copy export of the unpublished draft). In the framework editor, the **Export** control shows a warning indicator while you have _unsaved_ local edits — save first so the export reflects the saved draft.

### Revert edits (preset editor)

The preset editor has a **Revert** control that throws away edits since the last save and reloads the last saved draft. The framework and matrix editors and the draft page don't have a revert/discard control — to abandon an object entirely, delete it from the draft.

## Delete an object from a draft

Each framework, matrix, and preset card in the Full view has a **delete** button. Deleting removes the object from the draft document only — it doesn't touch anything live. If the object is still referenced elsewhere in the draft (e.g. a control or threat linked from requirement nodes), you're warned and asked to confirm; confirming removes the links and deletes the object. Deleting a step from a preset already instantiated in a journey can leave that journey broken — the publish flow warns about step removals so you can review before committing.

## Editorial discipline

The builder will let you do almost anything; the choices that age well are narrower.

**Frameworks**

- **Prefer breadth over depth.** Two levels suit most standards; three is the realistic limit before navigation hurts. If a section has a single assessable child, flatten it.
- **Stable `ref_id`s outlive renames.** They appear in mappings, exports, and analyst conversations ("we're failing 5.3.2"). Zero-pad so they sort (`05.03.02`, not `5.3.2` past 9).
- **The URN namespace identifies the publisher, not the framework** — one namespace per organisation (`acme`), with the ref_id differentiating frameworks. Settle it before publishing widely; once published the identity locks.
- **Add IGs only when there are two real tiers**, and prefer cumulative tiers (IG1 ⊂ IG2 ⊂ IG3). **Match the standard's scoring scale** rather than inventing one, and document each level.
- **Drive flash-mode scoring from choice `add_score`**, not manual per-requirement scoring — the question layer is the structured-input layer.

**Risk matrices**

- **Pick the size deliberately.** 3×3 for early programmes, 5×5 for mature ones (ISO 27005, EBIOS RM, NIST). Beyond 5×5, discrimination doesn't actually improve.
- **Anchor axis levels with numbers**, keep one term (likelihood / frequency / probability), and mirror the business's own impact grading.
- **Keep risk-level colours monotonic** and lean on the _accessible_ palette. Make the acceptable-vs-unacceptable boundary visually obvious.
- **Once in use, changes ripple.** Renaming/recolouring/adding levels is safe; removing a level or changing a cell re-evaluates scenarios that land there — validate before publishing.

**Presets**

- **One milestone per step**, titled as a verb phrase.
- **Scaffold what the preset always creates** (the audit, the perimeter); **point** (no scaffold) at objects the user supplies at run time.
- **Cross-step focus for shared objects** — scaffold once, focus from each step; don't scaffold twice.

**Localisation** — author the base language first; don't translate identifiers (`ref_id`, URN, matrix abbreviation).

## Builder vs Excel

- **Builder** — for content that lives primarily on this instance (internal policies, forked variants, in-progress drafts), for iterative editing, and anywhere a translation pass matters (the side-by-side editing and coverage counter are hard to replicate in a spreadsheet).
- **Excel** — for content you ship as a library file across instances or to the community catalogue, for constructs the builder UI doesn't expose (e.g. per-requirement score overrides), and for the initial conversion of a published standard from its source spreadsheet. See [Excel-driven authoring](excel.md) and [Create a Library](../libraries/create-library.md).

The two paths compose: an Excel-built library can be imported into a draft and tuned in place, and a builder draft can be exported to YAML for redistribution.

## Set the default packager

The packager used to pre-fill new drafts is an instance-wide setting.

- Go to **Settings → General settings** and set **Default packager** (defaults to `custom`). It must match `^[a-z0-9_-]+$` and hold at most 32 characters.

Individual users' most recently typed packager is also remembered locally and takes precedence in the quick-create forms.

## Notes and limitations

- **No splash-screen images.** The requirement-node "splash screen" no longer supports uploading an image: images don't travel in library YAML, so they'd break on import elsewhere. Use markdown text for intros and methodology blocks.
- **No respondent preview inside the builder.** The framework editor here doesn't offer the "preview as respondent" view the standalone builder had; publish the library (or a working copy) to see it rendered.
- **Everything is RBAC-scoped.** The builder only shows and resolves against libraries and objects you're allowed to see — including during validation and dependency resolution. You see what you're allowed to see.
- **Migration from the old builders.** In-flight drafts from the previous per-object builders were migrated into draft libraries on upgrade, so existing work is preserved.
- **Author mappings as a separate library**, not inside a framework, and map at the leaf level — section-to-section mappings rarely survive reorganisations. See the [Mappings concept](../../concepts/mappings.md).

## Related

- [Libraries](../libraries/README.md) — how to load, upgrade, and clean up authored content.
- [Excel-driven authoring](excel.md) — the alternative Excel-to-YAML workflow for cross-instance publishing.
- [Library objects](../libraries/library-objects/README.md) — the available objects, with links to their Excel fields and YAML examples.
- [Guided example: create your first framework](../libraries/guided-example.md) — a step-by-step framework workbook.
- [Update a library](../libraries/update-library.md) — how to publish a new version and apply it to existing audits.
- Concepts: [Frameworks](../../concepts/frameworks.md) · [Risk matrices](../../concepts/risk-matrices.md) · [Quick forms](../../concepts/quick-forms.md) · [Journeys](../../concepts/journeys.md) · [Mappings](../../concepts/mappings.md).
- [Contributing → Frameworks and libraries](../../contributing/framework.md) — how to upstream authored content to the community catalogue.
