// Statement of Applicability: full report and public extract, every locale.
// Payload: `core.helpers.soa_document` via sys.inputs.data, labels included.

#let d = json(bytes(sys.inputs.data))
#let l = d.labels

#let ink = rgb("#0a1245")
#let muted = rgb("#5b6078")
#let hairline = 0.6pt + rgb("#cfd2e3")

#let title = if d.extract [#l.title, #lower(l.extract.first())#l.extract.slice(l.extract.first().len())] else [#l.title]

#set document(title: title)
#set page(
  paper: "a4",
  flipped: d.include_controls,
  margin: (x: 1.8cm, top: 1.8cm, bottom: 1.9cm),
  footer: context {
    set text(7.5pt, fill: muted)
    grid(
      columns: (1fr, auto),
      column-gutter: 1cm,
      d.footer, counter(page).display("1 / 1", both: true),
    )
  },
)
#set text(font: "Inter", size: 9pt, fill: ink.darken(30%), lang: d.lang)
#set par(leading: 0.6em)

// Unbroken strings (URLs, long identifiers) may break anywhere instead of overflowing.
#let prose(body) = {
  show regex("\S{28,}"): it => it.text.clusters().join("\u{200b}")
  body
}
// Long identifiers break after their separators; short ones stay searchable as typed.
#let ref(value) = if value.len() > 10 { value.replace(regex("[._/-]"), m => m.text + "\u{200b}") } else { value }

#if d.logo != none {
  block(below: 16pt, image(d.logo, height: 26pt))
} else if d.organization != "" {
  block(below: 16pt, text(13pt, weight: "semibold", d.organization))
}

#block(below: 14pt, text(22pt, weight: "semibold", fill: ink, l.title))
#if d.intro != "" { block(width: 94%, below: 16pt, d.intro) }

#let definitions(rows) = block(
  width: 100%,
  stroke: (top: hairline, bottom: hairline),
  inset: (y: 8pt),
  grid(
    columns: (4.4cm, 1fr),
    column-gutter: 8pt,
    row-gutter: 8pt,
    ..rows.map(((label, value)) => (strong(label), prose(value))).flatten(),
  ),
)
#set strong(delta: 300)
#if d.details.len() > 0 { definitions(d.details) }
#if d.summary != "" { block(above: 14pt, below: 14pt, text(weight: "semibold", d.summary)) }
#if d.extract {
  block(below: 16pt, text(fill: muted, l.extract_note))
}

#let heading-cell(body, ..args) = table.cell(
  fill: ink,
  inset: (x: 5pt, y: 7pt),
  ..args,
  text(fill: white, weight: "semibold", body),
)
#let name-of(row) = {
  prose(row.name)
  if row.description != "" {
    block(above: 6pt, text(7.5pt, fill: muted, prose(row.description)))
  }
}
#let controls-of(row) = stack(
  spacing: 5pt,
  ..row.controls.map(c => {
    prose(c.name)
    if c.status != "" { [ ] + box(text(7.5pt, fill: muted)[· #c.status]) }
  }),
)
// Rows stay whole, except those long enough to outgrow a page. A line break weighs a line of text.
#let cells(row, ..contents) = {
  let text = row.name + row.description + row.justification
  let size = text.len() + 100 * text.matches("\n").len() + row.controls.map(c => c.name.len() + 100).sum(default: 0)
  contents.pos().map(c => table.cell(breakable: size > 900, c))
}
#let rules = (
  stroke: (_, y) => (bottom: hairline),
  inset: (x: 5pt, y: 5.5pt),
  align: left + top,
)

#let longest = calc.max(0, ..d.sections.map(s => s.rows.map(r => r.justification.len())).flatten())
// A public extract without any justification drops the empty column.
#let justified = not d.extract or longest > 0
#let columns = (2cm, if d.include_controls { 1.1fr } else { 1.25fr }, 2.4cm)
// Short reasons ("Security baseline") leave the width to the control names.
#if justified { columns.push(if not d.include_controls and longest <= 24 { 4cm } else { 1fr }) }
#if d.include_controls { columns.push(1.1fr) }

#show table.cell.where(y: 0): set text(hyphenate: false)
#table(
  columns: columns,
  ..rules,
  table.header(
    heading-cell(l.ref_id),
    heading-cell(if d.extract { l.control } else { l.name }),
    heading-cell(l.applicable),
    ..if justified { (heading-cell(l.justification),) },
    ..if d.include_controls { (heading-cell(l.controls),) },
  ),
  ..d
    .sections
    .map(section => (
      // A level-2 header never sits alone at the bottom of a page.
      ..if section.title != "" {
        (
          table.header(
            level: 2,
            repeat: false,
            table.cell(
              colspan: columns.len(),
              inset: (x: 5pt, top: 13pt, bottom: 6pt),
              stroke: (bottom: 1pt + ink),
              text(10.5pt)[#strong(section.title) #text(fill: muted)[#section.rows.len()]],
            ),
          ),
        )
      },
      ..section
        .rows
        .map(row => cells(
          row,
          ref(row.ref_id),
          name-of(row),
          if row.applicable { d.yes } else { strong(d.no) },
          ..if justified {
            (
              if row.justification != "" { prose(row.justification) } else if not row.applicable and not d.extract {
                text(fill: rgb("#b45309"), l.missing)
              },
            )
          },
          ..if d.include_controls { (controls-of(row),) },
        ))
        .flatten(),
    ))
    .flatten(),
)

#if d.additional.len() > 0 {
  pagebreak()
  block(below: 12pt, text(15pt, weight: "semibold", fill: ink, l.additional))
  table(
    columns: (2cm, 1.1fr, 1fr, 2.4cm, 1.1fr),
    ..rules,
    table.header(
      ..("ref_id", "name", "justification", "coverage", "controls").map(k => heading-cell(l.at(k))),
    ),
    ..d
      .additional
      .map(row => cells(
        row,
        ref(row.ref_id),
        name-of(row),
        prose(row.justification),
        str(row.coverage),
        controls-of(row),
      ))
      .flatten(),
  )
}
