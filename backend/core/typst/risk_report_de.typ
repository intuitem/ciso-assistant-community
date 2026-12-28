// Risikoanalysebericht — Deutsch.
// Payload: `core.generators.risk_assessment_context` via sys.inputs.data.

#let d = json(bytes(sys.inputs.data))
#let ra = d.assessment

#let accent = rgb("#1e3a8a")
#let muted = rgb("#6b7280")
#let rule = rgb("#cbd5e1")

#let assessment-status-label = (
  "planned": "Geplant",
  "in_progress": "In Bearbeitung",
  "in_review": "In Prüfung",
  "done": "Abgeschlossen",
  "deprecated": "Veraltet",
)

#let view-label = (
  inherent: "Inhärentes Risiko",
  current: "Aktuelles Risiko",
  residual: "Restrisiko",
)

#let axis-title = (
  probabilityISO: "Wahrscheinlichkeit",
  probabilityEBIOS: "Wahrscheinlichkeit",
  impactISO: "Auswirkung",
  impactEBIOS: "Schweregrad",
)
#let axis-name(kind) = axis-title.at(kind + d.label_standard)
#let qualification-label = if d.use_risk_category_label { "Risikokategorien" } else { "Qualifikationen" }

#let treatment-label = (
  open: "Offen",
  mitigate: "Mindern",
  accept: "Akzeptieren",
  avoid: "Vermeiden",
  transfer: "Übertragen",
  cancelled: "Abgebrochen",
)

// Gesetzt, wenn der Bericht eine Szenarioauswahl statt der gesamten Analyse abdeckt.
#let selection = d.at("selection", default: none)
#let selection-filter-label = (
  within_tolerance: "Tolerierbar",
  treatment: "Behandlung",
  current_level: "Aktuelles Niveau",
  residual_level: "Restniveau",
  owner: "Verantwortlich",
  threats: "Bedrohungen",
  assets: "Assets",
  qualifications: "Qualifikationen",
  filtering_labels: "Labels",
)
#let tolerance-label = ("YES": "Ja", "NO": "Nein", "--": "Nicht festgelegt")
#let selection-value(key, value) = if key == "within_tolerance" {
  tolerance-label.at(value, default: value)
} else if key == "treatment" {
  treatment-label.at(value, default: value)
} else { value }
#let selection-box = if selection != none {
  block(width: 100%, fill: rgb("#eef2ff"), stroke: 0.6pt + accent, radius: 3pt, inset: 8pt)[
    #set par(justify: false)
    #set align(left)
    #text(weight: "bold", fill: accent)[Szenarioauswahl] · #selection.count von #selection.total Szenarien
    #v(2pt)
    #for f in selection.filters [
      #selection-filter-label.at(f.key, default: f.key): #f.values.map(v => selection-value(f.key, v)).join(", ") \
    ]
    #text(fill: muted)[Szenarien außerhalb der Auswahl sind nicht in diesem Bericht enthalten.]
  ]
}

#let level-badge(level) = box(
  fill: rgb(level.hexcolor),
  inset: (x: 5pt, y: 2pt),
  radius: 3pt,
)[#text(8pt)[#level.name]]

#set page(
  paper: "a4",
  margin: (x: 2cm, top: 2.2cm, bottom: 2cm),
  header: context {
    if counter(page).get().first() > 1 {
      set text(8pt, fill: muted)
      grid(columns: (1fr, auto), [Risikoanalyse], align(right)[#ra.name])
      line(length: 100%, stroke: 0.4pt + muted)
    }
  },
  footer: context {
    set text(8pt, fill: muted)
    grid(
      columns: (1fr, auto),
      [#d.date · #d.timezone#if selection != none [ · Auswahl #selection.count/#selection.total]],
      align(right)[#counter(page).display("1 / 1", both: true)],
    )
  },
)
#set text(10pt, lang: "de")
#set par(justify: true)
#show heading.where(level: 1): set text(15pt, fill: accent)
#show heading.where(level: 2): set text(12pt, fill: accent)

// ---------------------------------------------------------------- Titelseite

#page(header: none, footer: none)[
  // Flattersatz: Blocksatz trennt Adressen.
  #set par(justify: false)
  #align(center + horizon)[
    #text(26pt, weight: "bold", fill: accent)[#ra.name]
    #v(0.4em)
    #text(14pt, fill: muted)[Risikoanalyse — #ra.version]
    #if ra.description != "" [
      #v(0.6em)
      #block(width: 75%)[#text(9.5pt, fill: muted)[#ra.description]]
    ]
    #v(2em)
    #block(width: 75%)[
      #set align(left)
      #set text(10pt)
      #grid(
        columns: (auto, 1fr),
        row-gutter: 8pt,
        column-gutter: 12pt,
        [*Domäne*], [#ra.folder],
        [*Perimeter*], [#ra.perimeter],
        [*Risikomatrix*], [#ra.matrix],
        [*Status*], [#assessment-status-label.at(ra.status_key, default: "-")],
        [*Autoren*], [#ra.authors],
        [*Prüfer*], [#ra.reviewers],
        [*Geplant / Fällig*], [#ra.eta — #ra.due_date],
      )
      #if selection != none [
        #v(1em)
        #selection-box
      ]
      #v(1em)
      #block(width: 100%)[
        #set text(7.5pt, fill: muted)
        #grid(
          columns: (auto, 1fr),
          row-gutter: 3pt,
          column-gutter: 12pt,
          [Erstellt am], [#d.generated_at],
          [Zeitzone], [#d.timezone - jede Zeitangabe zeigt ihren UTC-Versatz],
          [Dokument-ID], [#raw(d.id)],
        )
      ]
    ]
  ]
]

// -------------------------------------------------------------- Matrixansichten

= Risikomatrix

#for view in d.matrix_views [
  #block(breakable: false, above: 1.2em)[
    #text(12pt, weight: "bold", fill: accent)[#view-label.at(view.key)]
    #v(0.5em)
    #grid(
      columns: (0.9cm, 1fr),
      align: center + horizon,
      rotate(-90deg, reflow: true)[#text(9pt, fill: muted)[#axis-name(view.y_type)]],
      table(
      columns: (2.2cm,) + view.x_axis.map(_ => 1fr),
      rows: (auto,) * view.cells.len() + (auto,),
      stroke: 2pt + white,
      align: center + horizon,
      inset: (x: 5pt, y: 12pt),
      ..view
        .cells
        .enumerate()
        .map(((index, row)) => (
          table.cell(fill: rgb("#e5e7eb"))[#text(8pt)[#view.y_axis.at(index).name]],
        ) + row.map(cell => table.cell(fill: rgb(cell.hexcolor))[
          #text(7.5pt)[#cell.refs.join(", ")]
        ]))
        .flatten(),
      table.cell(fill: white)[],
      ..view.x_axis.map(axis => table.cell(fill: rgb("#e5e7eb"))[#text(8pt)[#axis.name]]),
      ),
    )
    #align(center)[#text(9pt, fill: muted)[#axis-name(view.x_type)]]
  ]
]

#pagebreak(weak: true)
= Szenarioübersicht

#let with-inherent = d.include_inherent
#table(
  columns: if with-inherent { (1.6cm, 3fr, 4fr, auto, auto, auto, auto) } else {
    (1.6cm, 3fr, 4fr, auto, auto, auto)
  },
  stroke: 0.5pt + rule,
  fill: (_, y) => if y == 0 { rgb("#e8edf7") },
  align: left + top,
  inset: 5pt,
  // Wird auf jeder Seite wiederholt.
  table.header(
    [*Ref.*],
    [*Name*],
    [*Beschreibung*],
    ..if with-inherent { ([*Inhärent*],) } else { () },
    [*Aktuell*],
    [*Rest*],
    [*Behandlung*],
  ),
  ..d.scenarios.enumerate().map(((index, scenario)) => (
    // Springt zum passenden Block unter "Risikoszenarien".
    [#text(8pt)[#link(label("scn-" + str(index)))[#scenario.ref_id]]],
    [#text(8pt)[#scenario.name]],
    [#text(8pt)[#scenario.description]],
  ) + (if with-inherent { (level-badge(scenario.inherent),) } else { () }) + (
    level-badge(scenario.current),
    level-badge(scenario.residual),
    [#text(8pt)[#treatment-label.at(scenario.treatment_key, default: scenario.treatment_key)]],
  )).flatten(),
)

// ----------------------------------------------------------------- Szenarien

#pagebreak(weak: true)
= Risikoszenarien

#text(fill: muted)[#d.scenarios.len() Szenarien.]
#v(0.6em)

#for (index, scenario) in d.scenarios.enumerate() [
  #block(
    breakable: true,
    width: 100%,
    above: 0.9em,
    inset: (bottom: 0.7em),
    stroke: (bottom: 0.4pt + rule),
  )[
    #text(weight: "bold")[#scenario.ref_id — #scenario.name] #label("scn-" + str(index))
    #v(4pt)
    #set text(9pt)
    #let row(label, body) = (text(fill: muted)[#label], body)
    #grid(
      // Breit genug für das längste Label: eine schmale Spalte trennt sie.
      columns: (4.2cm, 1fr),
      column-gutter: 6pt,
      row-gutter: 3pt,
      ..(
        if scenario.description != "" { row("Beschreibung", [#scenario.description]) } else { () }
          + if scenario.qualifications.len() > 0 { row(qualification-label, [#scenario.qualifications.join(", ")]) } else { () }
          + if scenario.owners.len() > 0 { row("Verantwortlich", [#scenario.owners.join(", ")]) } else { () }
          + if scenario.assets.len() > 0 { row("Assets", [#scenario.assets.join(", ")]) } else { () }
          + if scenario.threats.len() > 0 { row("Bedrohungen", [#scenario.threats.join(", ")]) } else { () }
          + if "inherent" in scenario { row("Inhärentes Niveau", level-badge(scenario.inherent)) } else { () }
          + if scenario.existing_controls.len() > 0 { row("Bestehende Maßnahmen", [#scenario.existing_controls.join(", ")]) } else { () }
          + row("Aktuelles Niveau", level-badge(scenario.current))
          + if scenario.controls.len() > 0 { row("Zusätzliche Maßnahmen", [#scenario.controls.join(", ")]) } else { () }
          + row("Restniveau", level-badge(scenario.residual))
          + row("Wissensstärke", [#scenario.strength_of_knowledge])
          + row("Behandlung", [#treatment-label.at(scenario.treatment_key, default: scenario.treatment_key)])
          + if scenario.justification != "" { row("Begründung", [#scenario.justification]) } else { () }
      ),
    )
  ]
]
