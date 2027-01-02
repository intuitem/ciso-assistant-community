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

Select one assurance level (`B`, `I` or `E`) per audit. The other groups identify subsets of controls. Keep the framework's scoring defaults and check the following outcomes for the selected level.

| Rule | Basic | Important | Essential | Methodology |
|---|---|---|---|---|
| `complete` requires **Done** on every control, all controls counted and documentation scoring enabled | ✓ | ✓ | ✓ | Library safeguard |
| `maturity` checks the total score | ≥ 2.5 | ≥ 3 | ≥ 3.5 | Art. 2(6)–(9), 2(11) |
| `key_measures`: each key measure | ≥ 2.5 | ≥ 3 | ≥ 3 | Art. 2(11) |
| `categories`: each category | – | – | ≥ 3 | Art. 2(11) |
| `exclusions`: N/A controls, never a key measure (nor a management aspect at Essential) | ≤ 1, counted as 2.5 | ≤ 3, counted as 3 | ≤ 5, counted as 3 | Art. 4(1)–(3), 4(5) |
| `criteria_met`: all of the above | ✓ | ✓ | ✓ | |

A key measure is checked on the average of its documentation and implementation scores, as in the EVAL_MMS workbooks. Scores are compared unrounded: a total of 3.497 shows as 3.50 but doesn't reach 3.5.

EVAL_MMS_B v2 and EVAL_MMS_I v4 also colour each category against the level's target. The order sets a category target only at Essential, and so does the table in DNSC's [guide on remediation plans](https://www.dnsc.ro/vezi/document/dnsc-ghid-plan-de-masuri-v2026), so there is no such rule at Basic and Important.

### What the auditor must check

**Review both scores before marking a control Done.** Article 2(2) requires documentation and implementation scores for each applicable control. The library adds **Done** as an audit safeguard. Implementation starts at 1. Blank documentation counts as 1 and the edit form can save that minimum. CEL cannot distinguish either case from a deliberate 1. For example, a Basic audit with every control Done, implementation at 4 and documentation blank can pass at 2.5.

**Keep Average of averages selected.** Article 2(6)–(9) averages controls within subcategories, then subcategories within categories, then categories for the total. CEL receives the resulting scores but cannot check the selected method. A different method can still produce a passing outcome.

**Keep Anchor N/A to target score enabled for exclusions.** Excluded controls need no individual scores but must be Done. The rules check the target when there are exclusions. CEL cannot read the switch directly. An unanchored exclusion drops out of the scored count, so both `complete` and `exclusions` fail. An applicable control without an implementation score also drops out, so finish scoring before interpreting the exclusion result.

`requirements.all(...)` checks the status of controls belonging to each level. The rules also compare each level's scored and total counts and check that its documentation score is available. Treat `criteria_met` as provisional until you finish the manual checks above.

### Limits

- The rules can't check that each score and exclusion is right and justified in writing (Art. 2(5) and 4(4)). Written in the control's **Observation**, the justification also appears in the app's **Statement of Applicability** report, which the order asks for.
- Requirements from special or sector-specific rules, which complete these measures (Art. III of the order), are not included.
- The audit helps with preparation. The official self-assessment is done on the NIS2@RO platform or, when it is unavailable, with the EVAL_MMS workbooks. There is no export to them.

## Română

Măsurile de gestionare a riscurilor de securitate cibernetică pe care trebuie să le aplice entitățile esențiale și importante din România (Ordinul DNSC nr. 1/2026, completat prin Ordinul nr. 2/2026): 218 controale, cu cerința și ghidul de implementare, pe trei niveluri (Bază, Important, Esențial). Textul și tabelul nivelurilor sunt cele din Monitorul Oficial, comparate cuvânt cu cuvânt.

Selectați un singur nivel de asigurare (`B`, `I` sau `E`) pentru fiecare audit. Art. 2 alin. (2) din Metodologia de autoevaluare cere ambele scoruri pentru fiecare control aplicabil. Starea „Finalizat” este o măsură de precauție adăugată în bibliotecă. Verificați ambele scoruri înainte de a marca un control drept „Finalizat”. Scorul de implementare pornește de la 1, iar un scor de documentație necompletat contează ca 1 și poate fi salvat ca atare din formular. Regulile nu pot distinge aceste valori de un 1 introdus manual.

Păstrați metoda „Media mediilor” prevăzută la art. 2 alin. (6)–(9). Regulile verifică scorurile calculate și limitele de excludere, dar nu pot verifica metoda aleasă. Pentru excluderi, păstrați activă opțiunea „Anchor N/A to target score” și setați scorul-țintă la 2,5 pentru Bază sau la 3 pentru Important și Esențial. Un control exclus trebuie marcat drept „Finalizat”. Dacă nu intră în calcul la scorul-țintă, evaluarea nu îndeplinește toate criteriile.

Verificați separat corectitudinea scorurilor și justificările scrise. Autoevaluarea oficială se face în Platforma NIS2@RO sau, dacă aceasta nu este disponibilă, cu instrumentele EVAL_MMS.
