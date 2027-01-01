# `romania/` – Romanian NIS2 measures · Măsurile NIS2 din România

| File | Content |
|---|---|
| `ro-dnsc-ordin-1-2026.xlsx` | texts, levels and scale of the framework, in the v2 Excel format |
| `../../build_ro_dnsc_ordin_1_2026.py` | builds the library from the workbook and adds the conformity rules |
| `../../../backend/library/libraries/ro-dnsc-ordin-1-2026.yaml` | the library |

## English

The cybersecurity risk-management measures that essential and important entities in Romania must implement, approved by Order No 1/2026 of the Director of the National Cyber Security Directorate (DNSC) under Emergency Ordinance No 155/2024, which transposes the NIS2 Directive. Locale: `ro`. The controls are in Romanian, as published; the library's name, descriptions, groups and rules are also in English.

### Sources

- [Annex 1, the measures](https://legislatie.just.ro/Public/DetaliiDocument/314682), and [annex 2, the self-assessment methodology](https://legislatie.just.ro/Public/DetaliiDocument/314683): Official Gazette, Part I, No 712 bis of 27 August 2026, as completed by [Order No 2/2026](https://legislatie.just.ro/Public/DetaliiDocument/314676) (No 792 of 18 September 2026).
- [Methodology for the risk level](https://legislatie.just.ro/Public/DetaliiDocument/301477), approved by Order No 2/2025, which decides the level an entity implements.
- [DNSC's self-assessment workbooks](https://www.dnsc.ro/pagini/obligatiile_entitatilor_inregistrate), for the calculation: EVAL_MMS_B v2, EVAL_MMS_I v4 and EVAL_MMS_E v4, of 13 November 2026.

Official texts are excluded from copyright protection (Law No 8/1996, Art. 9(b)). The text was taken from the extraction published in [Ratio1/edge_node](https://github.com/Ratio1/edge_node) (Apache-2.0), then compared with the [Official Gazette](https://monitoruloficial.ro/e-monitor/): every word of the texts, and every mark in the table of levels, key measures and management aspects. Where the Legislative Portal's transcription differs, such as "(R)" for "®", the Gazette's text is kept.

Issue [#5447](https://github.com/intuitem/ciso-assistant-community/issues/5447) links to B v1.1 and I/E v3.1. The regression tests use B v2 and I/E v4 as the newer calculation reference for the amended methodology. The control text and applicability table come from the order. The tests do not establish parity with the older workbooks.

### Structure

| Level | Node | Count | `ref_id` |
|---|---|---|---|
| 1 | function | 6 | `GV` |
| 2 | category | 22 | `GV.OC` |
| 3 | subcategory | 90 | `GV.OC-01` |
| 4 | control (assessable): `description` is the requirement, `annotation` the implementation guidance | 218 | `GV.OC-01.1` |

| Groups | Controls |
|---|---|
| `B`, `I`, `E`: Basic, Important, Essential (each includes the previous one) | 34, 133, 218 |
| `BK`, `IK`, `EK`: key measures of each level | 13, 22, 29 |
| `IG`, `EG`: management aspects | 9, 15 |

Identifiers, levels, key measures, management aspects and scoring settings are the same as in CyFun 2025 (`ccb/cyfun2025.xlsx`). Audits also show the auditor each control's **Status**, which the rules read.

### Building the library

Run from the repository root with Python 3.14 (as required by the backend), PyYAML and openpyxl. The builder imports the converter directly from `backend/scripts` so Git symlink support is optional.

```bash
python tools/build_ro_dnsc_ordin_1_2026.py          # writes the library
python tools/build_ro_dnsc_ordin_1_2026.py --check  # fails if it is out of date
```

Use this script instead of `convert_library_v2.py`, which it calls: the v2 format has no place for the rules (`outcomes_definition`), so the converter alone would drop them. Increment `version` in the workbook when the content changes.

### Rules

One set per level, shown in the audit as outcomes:

| Rule | Basic | Important | Essential | Methodology |
|---|---|---|---|---|
| `complete`: every control has the status **Done** and counts in the averages; every applicable one has both scores filled in | ✓ | ✓ | ✓ | Art. 2(2), 2(6)–(9) |
| `maturity`: total score, with the **Average of averages** method | ≥ 2.5 | ≥ 3 | ≥ 3.5 | Art. 2(6)–(9), 2(11) |
| `key_measures`: each key measure | ≥ 2.5 | ≥ 3 | ≥ 3 | Art. 2(11) |
| `categories`: each category | – | – | ≥ 3 | Art. 2(11) |
| `exclusions`: N/A controls, never a key measure (nor a management aspect at Essential) | ≤ 1, counted as 2.5 | ≤ 3, counted as 3 | ≤ 5, counted as 3 | Art. 4(1)–(3), 4(5) |
| `criteria_met`: all of the above | ✓ | ✓ | ✓ | |

A key measure is checked on the average of its documentation and implementation scores, as in the EVAL_MMS workbooks. Scores are compared unrounded: a total of 3.497 shows as 3.50 but doesn't reach 3.5.

EVAL_MMS_B v2 and EVAL_MMS_I v4 also colour each category against the level's target. The order sets a category target only at Essential, and so does the table in DNSC's [guide on remediation plans](https://www.dnsc.ro/vezi/document/dnsc-ghid-plan-de-masuri-v2026), so there is no such rule at Basic and Important.

For an applicable control with an implementation score, a blank documentation score counts as 1 in the averages. With no implementation score, both averages omit that control. Either missing score makes `complete` fail (`missing_score_count`), while an explicit 1 is valid. Excluded controls need no scores. Editing an audit's settings fills in empty documentation scores for other frameworks, but not for this one.

A new audit assigns an implementation score of 1 to each control. The rules cannot distinguish that default from a score of 1 entered by the auditor. Review both scores before marking a control **Done**. If the table shows `--` for documentation, open the control form to enter and save a score of 1.

When at least one control is excluded, the exclusions rule requires **Anchor N/A to target score** and the prescribed target. With no exclusions, the switch has no effect. Another calculation method, a hidden documentation score, or N/A not counted at the level's value makes the criteria fail instead of giving a verdict that DNSC's method wouldn't.

### Limits

- The rules can't check that each score and exclusion is right and justified in writing (Art. 2(5) and 4(4)). Written in the control's **Observation**, the justification also appears in the app's **Statement of Applicability** report, which the order asks for.
- Requirements from special or sector-specific rules, which complete these measures (Art. III of the order), are not included.
- The audit helps with preparation. The official self-assessment is done on the NIS2@RO platform or, when it is unavailable, with the EVAL_MMS workbooks. There is no export to them.

## Română

Măsurile de gestionare a riscurilor de securitate cibernetică pe care trebuie să le aplice entitățile esențiale și importante din România (Ordinul DNSC nr. 1/2026, completat prin Ordinul nr. 2/2026): 218 controale, cu cerința și ghidul de implementare, pe trei niveluri (Bază, Important, Esențial). Textul și tabelul nivelurilor sunt cele din Monitorul Oficial, comparate cuvânt cu cuvânt.

Regulile din audit verifică scorurile-țintă și limitele de excludere din Metodologia de autoevaluare (anexa nr. 2). Se îndeplinesc doar după ce fiecare control are starea „Finalizat”, iar cele aplicabile au ambele scoruri completate. Scorul de implementare pornește de la 1. Regulile nu pot deosebi valoarea implicită de un 1 introdus manual. Verificați ambele scoruri înainte de a marca un control drept „Finalizat”. Dacă în tabel apare `--` la documentație, puteți introduce și salva valoarea 1 din formularul controlului. Regulile nu pot verifica dacă scorurile sunt corecte și justificate în scris. Autoevaluarea oficială se face în Platforma NIS2@RO sau, dacă aceasta nu este disponibilă, cu instrumentele EVAL_MMS.
