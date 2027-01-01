# PowerPoint exports: research and proposed shape

Status: BUILT, 2026-12-16 (v1, the four decks and their overrides). Scope: risk assessments, audits, findings binders, EBIOS RM studies.
The default decks are for everyone; overriding them with your own template is PRO, as for Word.

## Recommendation

Jinja tags in a normal .pptx, the same language as our Word templates, rendered by a small engine of ours on
`python-pptx` (139 lines in the spike). A thin layer fills native PowerPoint charts and draws risk matrices as
editable shapes. Retire the January POC engine (PR #3175).

First idea, dropped on 2026-12-16: vendor `pptxtpl` (about 1,000 lines without its autofit). Ours gives the same slide
content on the same template, plus speaker notes, charts copied per looped slide, and correct escaping. Not covered:
loops over a group of slides, conditional table columns, text autofit.

## What the market offers (checked 2026-12-15)

| Option | Licence | Verdict |
|---|---|---|
| python-pptx 1.0.2 | MIT | Base. No release since 2024-08, but about 113M downloads a month and works on Python 3.14. No templating, no slide duplication. |
| pptxtpl (mtucker502) 0.4.0 | MIT | Not retained, see above. Closest to docxtpl: text, `{%tr for %}`, slide loops (nested), conditional slides, accepts our sandbox. Created 2026-02, 2 stars, one main author. **Not on PyPI: the `pptxtpl` there is an unrelated 2022 package.** |
| power-pptx 2.16.1 | MIT | Active python-pptx fork (since 2026-04) with slide duplication and layout lint. No template language. Young, one maintainer. Fallback if python-pptx breaks: near drop-in. |
| pptx-automizer | MIT | Active, edits native charts, but Node and driven by code, not by tags. Rendering would move away from our permissions, redaction and sandbox. |
| docxtemplater | MIT/GPL core | Slides, charts and images are paid modules. Shipping to on-premise customers needs the Appliance licence: 6,500 to 15,000 EUR a year, 10 instances by default. |
| Carbone | CCL | Source-available, not open source. Charts and dynamic images are Enterprise only. |
| Aspose.Slides | Proprietary | Reseller price about 2,900 USD per developer (OEM). Cannot ship in the AGPL edition. No template language found. |
| template-pptx-jinja, pptx-template, pptx-renderer, templatepptx | mixed | Stale or too limited; pptx-renderer runs Python written in the slides. |

## POC versus proposal

| | POC engine (about 2,250 lines) | Proposal |
|---|---|---|
| Syntax | Its own (`{{#each}}`) | Jinja, as in Word templates |
| Conditions, filters | No (tag left in the slide) | Yes |
| Long tables | Run off the slide | `controls|batch(8)` gives one slide per 8 rows |
| Charts | PNG | Native: editable, in the template's colours |
| Unknown tag | Printed as is | Renders empty, or fails with an error (`{{ nope.x }}`) |
| Speaker notes | Not rendered | Not rendered by pptxtpl either: ours to add |

## What the spike showed

- A chart or a shape is bound through its alt text: `{{ chart(results) }}`, `{{ draw(matrix) }}`. The user
  styles a real chart in PowerPoint; we replace only its data, and write a real description as alt text.
- Looped slides share one chart part after cloning, so each needs its own copy. Solved in the spike.
- python-pptx caches shapes: save and reopen between the Jinja pass and the chart pass.
- 111 slides render in 0.2 s. No duplicate parts, broken links or duplicate shape ids in `out.pptx`.
- The immutable Jinja sandbox blocks attribute escapes and huge ranges. Nested loops still need the time and memory
  limits of `render_docx_report_bounded`.
- **Not tested:** opening the result in PowerPoint (rendered with LibreOffice only).

## The customer's template

Two different expectations hide behind "use our template":

1. **A template with our tags.** Reliable. The user downloads our starter deck, pastes its slides into the
   corporate deck with "Use Destination Theme", adjusts, uploads.
2. **The bare corporate file, no tags.** Tempting, not reliable. Tried on 6 real corporate decks: 1 clean,
   3 visibly broken (cover layout picked for content, title under the chart, invisible title), 2 failed. Over 79
   decks, only 23 have both a standard cover and a title-only layout.

Ship 1. Our starter decks must use theme colours and layout placeholders only, or pasting will not restyle them.

## Fit with the code

- Override: `CustomWordTemplate` already holds .docx and .typ with a `format` in `WORD_TEMPLATE_REGISTRY`. Add
  "pptx" as a third format, as migration 0202 did for Typst (validator-only migration).
- Audit: `gen_audit_context` gives everything but chart data, which it turns into PNG. Expose the data beside the PNG.
  **The new keys must be added to `_FIELD_DERIVED_KEYS`**, or a respondent's export leaks hidden results: native
  charts carry their numbers in an embedded workbook.
- Risk: `risk_assessment_context` already gives the oriented matrix with references and colours. Best fit.
- EBIOS RM: no server-side report today, the PDF is the browser printing the page. The `report_data` action builds the
  payload inline with masking; move it to a function and reuse it. The ecosystem radar and the attack graphs are ECharts
  in the browser, so they must be redrawn as native shapes.

## V1 (everything ships together)

One worktree and branch from main (`pptx-export`), built in this order:

1. Engine, file check, bounded render, native charts and matrix + **risk assessment** deck.
2. **Audit** and **findings binder** decks.
3. **PRO override** for every type: registry, upload, starter deck download, sample payloads.
4. **EBIOS RM** deck: payload moved out of `report_data`, radar and kill chains as native shapes.

### Default decks (English and French, English for other languages)

- **Risk**: cover; key figures by level and treatment; current matrix; residual matrix; top 10 scenarios by current risk;
  top 10 treatment controls. Inherent matrix only when that feature is on.
- **Audit**: cover; scope and progress; results doughnut; compliance by category; score radar if scores are used;
  top 10 gaps (non-compliant, then partial); top 10 planned controls.
- **Findings**: cover; key figures; severity chart; status chart; top 10 open findings; one slide per critical finding, up to 5.
- **EBIOS RM**: one section per workshop, selected items only, empty workshops skipped: scope and feared events; risk origins and
  objectives; radar (current, residual) and strategic scenarios; one kill chain per operating mode; matrix and treatment.

Kill chains reuse the app's four stage columns and the saved `position_x` / `position_y`, with AND/OR operators and highlights.

## Security (SSTI and hostile files)

`ssti.py`-style cases run against both engines with `DocxReportSandbox`: every escape attempt fails, and tags or XML held in
user data come out as plain text. pptxtpl without an explicit environment is exploitable, and escapes values before filters, so
`{{ name|upper }}` on "Risk & Co" breaks the file. Ours takes the environment as a required argument and uses autoescape.

The sandbox does not cover the file: a VBA project, an OLE object and an external image link planted in a template all
reached the exported deck.

## Decisions

- 2026-12-15: full sandboxed Jinja, same sandbox class as Word. Opening and rendering both run in the bounded child process.
- 2026-12-15: reject templates with macros, embedded objects, ActiveX or external media, naming what was found; check at
  upload and again at render. Web links stay allowed. Chart workbooks are legitimate embeddings.
- 2026-12-15: the default deck is a short committee deck, about 8 to 15 slides.
- 2026-12-16: own engine, not pptxtpl. Internal users only: respondents get a 403 on the audit deck.
- 2026-12-16: long lists show the top 10 plus "10 of 64 shown"; the full lists stay in the context for custom templates.
- 2026-12-16: a custom template that fails gives a clear error, never our default deck.
- 2026-12-16: uploads are rendered with sample data, and errors name the slide.
- 2026-12-16: Claude drafts the decks in CISO Assistant colours; Abder refines them in PowerPoint.

- 2026-12-16: an override failure is a code from a fixed list plus the slide number; the template error itself only goes to the logs.
- 2026-12-16: uploads are tested on two samples per deck, full and bare (`core/pptx_samples`), so a template relying on
  optional data is refused too. `UPDATE_DECK_SAMPLES=1` rewrites them, a test keeps them in step with the contexts.

- 2026-12-16: kill chains keep the stage and height of each step, not `position_x`: inside a stage, a step goes to the right of
  those it follows, so every arrow reads left to right. Arrows that skip a column get room between its boxes.
- 2026-12-16: radars number the 12 most critical stakeholders, named beside them; names on the radar overlapped.
- 2026-12-17: tried on a real steering committee template. Drawings shade the main background colour, the second one can be a
  vivid brand colour. Controls also carry category, priority, effort and the risks they treat; strategic scenarios their
  feared events, and attack paths their likelihood.
- 2026-12-16: at most 10 kill chain slides, highest risk first. The treatment plan leaves out the audits' controls.
