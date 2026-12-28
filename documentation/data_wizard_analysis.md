# Data Wizard Analysis: Supported Models and Fields

## Overview

The Data Wizard is located in `/backend/data_wizard/`. It supports importing data from Excel/CSV files into CISO Assistant.

## Supported Model Types

The Data Wizard defines the following `ModelType` enum for supported imports:

| Model Type | Import Method | Status |
|------------|---------------|--------|
| `Asset` | Single sheet CSV/Excel | **Supported** |
| `AppliedControl` | Single sheet CSV/Excel | **Supported** |
| `Perimeter` | Single sheet CSV/Excel | **Supported** |
| `User` | Single sheet CSV/Excel | **Supported** |
| `ComplianceAssessment` | Single sheet CSV/Excel | **Supported** |
| `FindingsAssessment` | Single sheet CSV/Excel | **Supported** |
| `RiskAssessment` | Single sheet CSV/Excel | **Supported** |
| `ElementaryAction` | Single sheet CSV/Excel | **Supported** |
| `ReferenceControl` | Single sheet CSV/Excel | **Supported** |
| `Threat` | Single sheet CSV/Excel | **Supported** |
| `Processing` | Single sheet CSV/Excel | **Supported** |
| `Folder` | Single sheet CSV/Excel | **Supported** |
| `Evidence` | Single sheet CSV/Excel | **Supported** |
| `Policy` | Single sheet CSV/Excel | **Supported** |
| `SecurityException` | Single sheet CSV/Excel | **Supported** |
| `Incident` | Single sheet CSV/Excel | **Supported** |
| `TPRM` | Multi-sheet Excel (Entities, Solutions, EntityAssessments, Contracts, Representatives) | **Supported** |
| `EbiosRMStudyARM` | Multi-sheet Excel (ARM format) | **Supported** |
| `EbiosRMStudyExcel` | Multi-sheet Excel (Native export format) | **Supported** |
| `BusinessImpactAnalysis` | Multi-sheet Excel (Summary, Assessments, Thresholds) | **Supported** |
| `TaskTemplate` | Multi-sheet Excel (Summary + per-template node sheets) or CSV | **Supported** |

---

## Detailed Field Mappings by Model

### 1. Asset (`AssetRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID |
| `name` | **Yes** | Asset name |
| `type` | No | Mapped: primary/PR, support/SP (defaults to "SP") |
| `domain` | No | Folder name lookup |
| `description` | No | |
| `business_value` | No | Free text |
| `reference_link` | No | URL (also accepts `link`) |
| `observation` | No | Free text |
| `parent_assets` | No | Comma/pipe-separated ref_ids (linked in second pass) |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing) |
| `is_business_function`| No | DORA specific field. Either `true`/`yes` or `false`/`no` |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `owner` | M2M Actor | Medium |
| `asset_class` | FK AssetClass | Medium |
| `security_objectives` | JSONField | Low (complex) |
| `disaster_recovery_objectives` | JSONField | Low (complex) |
| DORA-related fields | Various | Low |

---

### 2. AppliedControl (`AppliedControlRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID |
| `name` | **Yes** | Control name |
| `description` | No | |
| `category` | No | |
| `domain` | No | Folder lookup |
| `status` | No | Defaults to "to_do" |
| `priority` | No | Integer (1-4) |
| `csf_function` | No | Defaults to "govern" |
| `eta` | No | Date (YYYY-MM-DD) |
| `expiry_date` | No | Date (YYYY-MM-DD) |
| `start_date` | No | Date (YYYY-MM-DD) |
| `link` | No | URL |
| `effort` | No | Mapped: XS, S, M, L, XL (or full names) |
| `control_impact` | No | Integer (1-5), also accepts `impact` |
| `progress` | No | Integer (0-100), `75%` accepted, also accepts `progress_field`. Forced to 100 when status is `active` |
| `reference_control` | No | Lookup by ref_id (also accepts `reference_control_ref_id`) |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing) |
| `observation` | No | Free text |
| `owner` | No | Semicolon-delimited list of user emails and/or team names. Resolved case-insensitively: first by user email, then by team name. Unresolved entries are skipped with a warning. |
| `amortization_period` | No | Integer (1-50) |
| `build_fixed_cost` | No | Integer |
| `build_people_days` | No | Integer |
| `run_fixed_cost` | No | Integer |
| `run_people_days` | No | Integer |

> **Note:** The `owner` field resolves entries against existing users (by email) and teams (by name). Ensure any referenced users and teams are created in CISO Assistant before importing. Unresolved entries will be skipped with a warning and will not block the import.

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `cost` | JSONField | Medium (complex structure) |
| `evidences` | M2M | Medium |
| `assets` | M2M | Medium |

---

### 3. Evidence (`EvidenceRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Evidence name |
| `description` | No | |
| `ref_id` | No | Reference ID |
| `domain` | No | Folder lookup |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing) |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `attachment` | FileField | Medium |
| `link` | URLField | High |
| `expiry_date` | DateField | Medium |
| `owner` | FK User | Medium |

---

### 4. User (`UserRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `email` | **Yes** | User email |
| `first_name` | No | |
| `last_name` | No | |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `is_active` | BooleanField | High |
| `is_superuser` | BooleanField | Low |
| `mailing_list_consent` | BooleanField | Low |
| `preferences` | JSONField | Low |

---

### 5. Perimeter (`PerimeterRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Perimeter name |
| `domain` | No | Folder lookup |
| `ref_id` | No | Reference ID |
| `description` | No | |
| `status` | No | Alias accepted (mapped to `lc_status`) |
| `default_assignee` | No | User email or team name, semicolon-separated |

**Missing Fields from Model:**

| Field | Type | Priority |
|-------|------|----------|
| None | - | - |

---

### 6. Threat (`ThreatRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Threat name |
| `description` | No | |
| `domain` | No | Folder lookup |
| `ref_id` | No | Reference ID |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing) |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `annotation` | TextField | Medium |
| `provider` | CharField | Low |
| i18n fields | Various | Low |

---

### 7. ReferenceControl (`ReferenceControlRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Control name |
| `description` | No | |
| `ref_id` | No | Reference ID |
| `domain` | No | Folder lookup |
| `category` | No | Mapped: policy, process, technical, physical, procedure |
| `function` | No | Maps to `csf_function`: govern, identify, protect, detect, respond, recover |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `annotation` | TextField | Medium |
| `provider` | CharField | Low |
| `typical_evidence` | TextField | Medium |
| `implementation_groups` | ArrayField | Low |
| i18n fields | Various | Low |

---

### 8. FindingsAssessment (`FindingsAssessmentRecordConsumer`)

**Supported Fields (for Finding):**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Finding name |
| `description` | No | |
| `ref_id` | No | Reference ID |
| `status` | No | |
| `severity` | No | Mapped: info, low, medium, high, critical |
| `filtering_labels` | No | Pipe- or comma-separated values (created if missing) |
| `eta` | No | Date (YYYY-MM-DD) |
| `due_date` | No | Date (YYYY-MM-DD) |
| `priority` | No | Integer (1-4: P1-P4) |
| `observation` | No | Free text |
| `vulnerabilities` | No | Pipe- or comma-separated vulnerability names (created in the perimeter's folder if missing) |
| `applied_controls` | No | Pipe-, newline-, semicolon- or comma-separated; matching controls are created or found in the domain (lookup by ref_id then name) |
| `owner` | No | Semicolon-delimited list of user emails and/or team names. Resolved case-insensitively: first by user email, then by team name. Unresolved entries are skipped with a warning. |

> **Note:** The `owner` field resolves entries against existing users (by email) and teams (by name). Ensure any referenced users and teams are created in CISO Assistant before importing. Unresolved entries will be skipped with a warning and will not block the import.

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `evidences` | M2M | Medium |
| `threats` | M2M | Medium |

---

### 9. ComplianceAssessment

**Behavior:** Creates a new ComplianceAssessment and updates RequirementAssessments

**Supported Fields (for RequirementAssessment):**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` or `urn` | **Yes** | Used to match requirements |
| `assessable` | No | Skips non-assessable items |
| `compliance_result` | No | Maps to `result` |
| `extended_result` | No | Maps to `extended_result` |
| `requirement_progress` | No | Maps to `status` |
| `observations` | No | Maps to `observation` |
| `implementation_score` | No | Maps to `score` |
| `documentation_score` | No | |
| `score` | No | Same as `implementation_score`, read when that cell is blank. Either score can be filled without the other |
| `Q: <question text>` | No | Flattened questionnaire answers (see below) |

**Dynamic Questionnaire Support (Q: columns):**

For frameworks using dynamic questionnaires, the export/import supports flattened question columns:

- **Export:** Each question appears as a column header `Q: <question text>`. Cell values are human-readable choice texts. Multiple-choice answers are pipe-separated (`choice1 | choice2`). Text/date answers appear as-is.
- **Import:** The importer matches `Q: ` column headers to the requirement's question texts, reverse-maps choice values to URNs, and builds the `answers` JSON. The existing `compute_score_and_result()` then automatically computes score and compliance result from the imported answers.
- Columns only appear when the framework has questions. Non-questionnaire frameworks are unaffected.
- Conditional question visibility (`depends_on`) is handled automatically during score/result computation.

**Missing RequirementAssessment Fields:**
| Field | Type | Priority |
|-------|------|----------|
| `mapping_inference` | CharField | Low |
| `selected` | BooleanField | Medium |
| `eta` | DateField | High |
| `due_date` | DateField | High |
| `owner` | FK User | High |
| `reviewer` | FK User | Medium |
| `applied_controls` | M2M | High |
| `evidences` | M2M | High |

---

### 10. RiskAssessment

**Behavior:** Creates RiskAssessment with RiskScenarios

**Supported Fields (for RiskScenario):**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID |
| `name` | **Yes** | Scenario name |
| `description` | No | |
| `inherent_impact` | No | |
| `inherent_proba` | No | |
| `current_impact` | No | |
| `current_proba` | No | |
| `residual_impact` | No | |
| `residual_proba` | No | |
| `existing_applied_controls` | No | Pipe-, newline-, semicolon- or comma-separated; matching controls are created or found in the domain |
| `additional_controls` | No | Pipe-, newline-, semicolon- or comma-separated; matching controls are created or found in the domain. Alias: `applied_controls` (used by the CSV/XLSX export). |
| `treatment` | No | Defaults to "open" |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing, set post-save) |
| `justification` | No | Free text (max 2000 chars) |
| `assets` | No | Pipe-, newline-, semicolon- or comma-separated asset names. Missing assets are auto-created in the domain folder with the default type **Support**; users can re-classify them afterward from the UI. |
| `qualifications` | No | Pipe-, newline-, semicolon- or comma-separated Terminology names or translations; unknown or ambiguous ones are reported as a warning, and an updated scenario then keeps its current ones. Alias: `risk_categories`. |

**Missing RiskScenario Fields:**
| Field | Type | Priority |
|-------|------|----------|
| `strength_of_knowledge` | CharField | Medium |
| `owner` | FK User | High |
| `threats` | M2M | High |
| `vulnerabilities` | M2M | Medium |

---

### 11. ElementaryAction

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Action name |
| `description` | No | |
| `ref_id` | No | Reference ID |
| `domain` | No | Folder lookup |
| `attack_stage` | No | Mapped FR/EN: know/connaitre→0, enter/pénétrer→1, discover/trouver→2, exploit/exploiter→3 |
| `icon` | No | Mapped: server, computer, cloud, file, etc. |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `threat` | FK Threat | Medium |

---

### 12. Processing (Privacy)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Processing name |
| `description` | No | |
| `ref_id` | No | Reference ID |
| `domain` | No | Folder lookup |
| `status` | No | Supports display value mapping |
| `dpia_required` | No | Boolean |
| `dpia_reference` | No | |
| `processing_nature` | No | Comma-separated names |
| `assigned_to` | No | Comma-separated emails |
| `labels` | No | Maps to `filtering_labels`, comma-separated |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `author` | FK User | Medium |
| `information_channel` | TextField | Low |
| `usage_channel` | TextField | Low |
| `has_sensitive_personal_data` | BooleanField | High |
| `associated_controls` | M2M | Medium |
| `evidences` | M2M | Medium |
| `perimeters` | M2M | Medium |

---

### 13. Folder

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Folder name |
| `description` | No | |
| `domain` | No | Maps to `parent_folder` (name lookup) |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `default_role` | FK Role | Medium |
| `content_type` | CharField | Low |
| `builtin` | BooleanField | Low |
| `hide_in_selects` | BooleanField | Low |

---

### 14. Policy (`PolicyRecordConsumer`)

Policy is a proxy model of AppliedControl with `category='policy'`.

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID |
| `name` | **Yes** | Policy name |
| `description` | No | |
| `domain` | No | Folder name lookup |
| `status` | No | Defaults to "to_do" |
| `priority` | No | Integer (1-4) |
| `csf_function` | No | Defaults to "govern" |
| `eta` | No | Date (YYYY-MM-DD) |
| `expiry_date` | No | Date (YYYY-MM-DD) |
| `link` | No | URL |
| `effort` | No | XS, S, M, L, XL |
| `progress` | No | Integer (0-100), `75%` accepted, also accepts `progress_field`. Forced to 100 when status is `active` |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing) |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `owner` | M2M Actor | High |
| `evidences` | M2M | Medium |
| `reference_control` | FK | Medium |
| `cost` | IntegerField | Low |
| `start_date` | DateField | Low |

---

### 15. SecurityException (`SecurityExceptionRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID |
| `name` | **Yes** | Exception name |
| `description` | No | |
| `domain` | No | Folder name lookup |
| `severity` | No | Mapped: undefined, info, low, medium, high, critical |
| `status` | No | Mapped: draft, in_review, approved, resolved, expired, deprecated |
| `expiration_date` | No | Date (YYYY-MM-DD) |
| `observation` | No | Text observations |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `owners` | M2M Actor | High |
| `approver` | FK User | High |
| `requirement_assessments` | M2M | Medium |
| `applied_controls` | M2M | Medium |
| `assets` | M2M | Medium |

---

### 16. Incident (`IncidentRecordConsumer`)

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID |
| `name` | **Yes** | Incident name |
| `description` | No | |
| `domain` | No | Folder name lookup |
| `severity` | No | Mapped: critical/sev1(1), major/sev2(2), moderate/sev3(3), minor/sev4(4), low/sev5(5), unknown(6) |
| `status` | No | Mapped: new, ongoing, resolved, closed, dismissed |
| `detection` | No | Mapped: internal/internally_detected, external/externally_detected |
| `link` | No | URL |
| `reported_at` | No | DateTime |
| `filtering_labels` | No | Pipe- or comma-separated label names (created if missing) |

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `owners` | M2M Actor | High |
| `threats` | M2M | High |
| `assets` | M2M | High |
| `entities` | M2M | Medium |
| `qualifications` | M2M Terminology | Medium |

---

### 17. TPRM (Multi-sheet Import)

#### Entities Sheet

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID; entities without one are matched/referenced by name downstream |
| `name` | **Yes** | Entity name |
| `description` | No | |
| `mission` | No | |
| `domain` | No | Folder lookup |
| `country` | No | |
| `currency` | No | |
| `dependency` | No | Maps to `default_dependency` |
| `penetration` | No | Maps to `default_penetration` |
| `maturity` | No | Maps to `default_maturity` |
| `trust` | No | Maps to `default_trust` |
| `lei` | No | Maps to `legal_identifiers.lei` |
| `euid` | No | Maps to `legal_identifiers.euid` |
| `duns` | No | Maps to `legal_identifiers.duns` |
| `vat` | No | Maps to `legal_identifiers.vat` |
| `parent_entity_ref_id` | No | Second pass relationship |

**Missing Entity Fields:**
| Field | Type | Priority |
|-------|------|----------|
| `reference_link` | URLField | Medium |
| `builtin` | BooleanField | Low |
| `is_active` | BooleanField | Medium |
| `owned_folders` | M2M | Low |
| `relationship` | CharField | Medium |
| DORA-specific fields | Various | Medium |

#### Solutions Sheet

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | **Yes** | Reference ID |
| `name` | **Yes** | Solution name |
| `description` | No | |
| `provider_entity_ref_id` | Conditional | Provider entity reference; one of ref_id/name required |
| `provider_entity_name` | Conditional | Lookup by entity name, used only when `provider_entity_ref_id` is not provided (a provided but unknown ref_id fails the row) |
| `criticality` | No | |

**Missing Solution Fields:**
| Field | Type | Priority |
|-------|------|----------|
| `recipient_entity` | FK | Medium |
| `is_active` | BooleanField | Medium |
| `reference_link` | URLField | Medium |
| `owner` | FK User | Medium |
| `assets` | M2M | High |
| `dora_ict_service_type` | CharField | Medium |
| `filtering_labels` | M2M | Medium |
| All other DORA fields | Various | Medium |

#### EntityAssessments Sheet

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `name` | **Yes** | Assessment name |
| `entity_ref_id` | Conditional | Provider entity reference; one of ref_id/name required |
| `entity_name` | Conditional | Lookup by entity name, used only when `entity_ref_id` is not provided (a provided but unknown ref_id fails the row) |
| `description` | No | |
| `domain` | No | Folder lookup, falls back to the form-selected folder |
| `perimeter` / `perimeter_ref_id` | No | Perimeter lookup by id, then by ref_id |
| `due_date` | No | Date (YYYY-MM-DD) |
| `criticality` | No | Integer (1-4); invalid values skipped with a warning |
| `solution_ref_id` | No | Newline/pipe/comma-separated solution ref_ids; unknown refs are reported as warnings |
| `audit_ref_id` | No | Links to an existing `ComplianceAssessment`, resolved by ref_id, scoped to audits the importing user can access |
| `audit_name` | No | Lookup by name, used only when `audit_ref_id` is not provided (a provided but unknown ref_id fails the row) |

**Conflict detection:** by `entity` + `name` + `folder` (dedup is domain-scoped, matching Entities/Contracts).

**Special considerations:** linking to an existing audit always re-parents it (`move`) into the entity assessment's dedicated enclave folder; its perimeter is cleared, since enclave audits carry no perimeter. Audits must pre-exist (typically imported first into a temporary domain); resolution is scoped to audits the importing user can change, and a provided but unknown `audit_ref_id` fails the row rather than falling back to the name.

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `penetration`, `dependency`, `maturity`, `trust` | IntegerField | Medium |
| `representatives` | M2M User | Medium (Representatives sheet creates standalone contacts, not linked to a specific assessment) |
| `evidence` | FK | Low |
| `conclusion` | CharField | Low |
| `reference_link` | URLField | Low |
| `authors`, `reviewers`, `status`, `version` | Various (inherited from `Assessment`) | Low |

#### Contracts Sheet

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | **Yes** | Reference ID |
| `name` | **Yes** | Contract name |
| `description` | No | |
| `provider_entity_ref_id` | Conditional | Provider entity reference; one of ref_id/name required |
| `provider_entity_name` | Conditional | Lookup by entity name, used only when `provider_entity_ref_id` is not provided (a provided but unknown ref_id fails the row) |
| `domain` | No | Folder lookup |
| `solution_ref_id` | No | Solution reference |
| `status` | No | |
| `start_date` | No | |
| `end_date` | No | |
| `annual_expense` | No | |
| `currency` | No | |

**Missing Contract Fields:**
| Field | Type | Priority |
|-------|------|----------|
| `beneficiary_entity` | FK | Medium |
| `evidences` | M2M | Medium |
| `owner` | FK User | Medium |
| `overarching_contract` | FK | Low |
| All DORA-related fields | Various | Medium |
| `filtering_labels` | M2M | Medium |

#### Representatives Sheet

**Supported Fields:**
| Field | Required | Notes |
|-------|----------|-------|
| `email` | **Yes** | Unique identifier for the representative |
| `provider_entity_ref_id` | Conditional | Entity reference; one of ref_id/name required |
| `provider_entity_name` | Conditional | Lookup by entity name, used only when `provider_entity_ref_id` is not provided (a provided but unknown ref_id fails the row) |
| `first_name` | No | |
| `last_name` | No | |
| `description` | No | |
| `phone` | No | |
| `role` | No | |

**Conflict detection:** by `email`.

**Missing Fields from Model:**
| Field | Type | Priority |
|-------|------|----------|
| `ref_id` | CharField | Low |
| `user` | FK User | Medium (no login account is created from the import; use the UI's "Create user" option for that) |

---

### 18. EbiosRMStudyARM (ARM Format Import)

**Creates the following objects:**
- EbiosRMStudy (name, description, risk_matrix, folder)
- Assets (primary and supporting, with parent relationships)
- AppliedControls
- FearedEvents (linked to assets)
- RoTo Couples (with Terminology creation for risk_origin)
- Stakeholders (with Entity and Terminology creation)
- StrategicScenarios (linked to RoTo)
- AttackPaths (linked to StrategicScenario)
- ElementaryActions

**Workshop Progress Tracking:** Updates study.meta for workshop steps 1-4

---

### 19. EbiosRMStudyExcel (Native Export Format Import)

**Additional objects created beyond ARM:**
- OperationalScenarios
- OperatingModes (with elementary action linking)

---


### 20. Vulnerability

| Field | Type | Required | Note |
|-------|------|---------|-------|
| `ref_id`      | string | No  ||
| `name`        | string | **Yes** ||
| `description` | string | No  ||
| `status`      | string | No  | The list of the possible statuses below |
| `severity`    | string | No  | The list of the possible severities below |
| `filtering_labels` | list | No | List of labels, pipe or comma-separated |
| `assets`      | list   | No | List of the names of the related assets, newline-separated |
| `applied_controls` | list | No | List of the names of the related applied controls, newline-separated |
| `security_exceptions`| list | No | List of the names of the related security exceptions, newline-separated |

**Vulnerability's status**
* undefined
* potential
* exploitable
* mitigated
* fixed
* not exploitable
* unaffected

**Vulnerability's severity**
* undefined
* info
* low
* medium
* high
* critical

### 21. BusinessImpactAnalysis (Multi-sheet Import)

**Behavior:** Creates a `BusinessImpactAnalysis` object plus `AssetAssessment` and `EscalationThreshold` child objects from a three-sheet workbook produced by the BIA export.

**Sheet layout:**

| Sheet | Purpose |
|-------|---------|
| `Summary` | One row per BIA — creates/updates `BusinessImpactAnalysis` objects |
| `<BIA name>` | One row per asset — creates/updates `AssetAssessment` objects |
| `<BIA name> - thresholds` | One row per point-in-time — creates/updates `EscalationThreshold` objects |

#### Summary Sheet Fields

| Field | Required | Notes |
|-------|----------|-------|
| `internal_id` | No | UUID of an existing BIA — used in UPDATE mode to locate the record by PK |
| `name` | **Yes** | BIA name |
| `description` | No | |
| `perimeter` | No | Perimeter name lookup |
| `perimeter_ref_id` | No | Alternative perimeter lookup by ref_id |
| `risk_matrix` | No | Risk matrix name lookup (ignored when a matrix is selected on the import form) |
| `risk_matrix_ref_id` | No | Alternative risk matrix lookup by ref_id (same precedence rule) |
| `domain` | No | Folder/domain name lookup (falls back to form-selected folder) |
| `version` | No | |
| `status` | No | |
| `eta` | No | Date (YYYY-MM-DD) |
| `due_date` | No | Date (YYYY-MM-DD) |
| `observation` | No | |

> **Note:** `authors` and `reviewers` columns are present in the export for reference but are not processed during import.

#### Asset Assessment Sheet Fields (`<BIA name>`)

| Field | Required | Notes |
|-------|----------|-------|
| `bia_name` | **Yes** | Links row to the BIA created from Summary sheet |
| `asset` | **Yes** | Asset name or ref_id lookup |
| `asset_ref_id` | No | Alternative asset lookup by ref_id |
| `recovery_documented` | No | Boolean |
| `recovery_tested` | No | Boolean |
| `recovery_targets_met` | No | Boolean |
| `dependencies` | No | Comma-separated asset names |
| `associated_controls` | No | Comma-separated control names |
| `evidences` | No | Comma-separated evidence names |
| `observation` | No | |

#### Threshold Sheet Fields (`<BIA name> - thresholds`)

| Field | Required | Notes |
|-------|----------|-------|
| `bia_name` | **Yes** | Links row to the BIA |
| `asset` | **Yes** | Asset name or ref_id lookup |
| `asset_ref_id` | No | Alternative asset lookup by ref_id |
| `point_in_time` | **Yes** | Integer — time index for the threshold |
| `quali_impact` | No | Integer index into BIA risk matrix impact levels; validated against matrix range |
| `quanti_impact` | No | Decimal value |
| `quanti_impact_unit` | No | Defaults to `"currency"` |
| `qualifications` | No | Comma-separated Terminology names |
| `justification` | No | |

**Special considerations:**

- **Get-or-create on AssetAssessment:** When importing a threshold sheet, if no `AssetAssessment` exists yet for the given BIA + asset pair, one is automatically created (with `folder` inherited from the BIA). This allows threshold-only imports without a prior assessment import pass.
- **Matrix validation on `quali_impact`:** The value is validated against the impact count of the BIA's risk matrix. Values outside `[0, n_impacts - 1]` produce a clear row-level error rather than silently passing an invalid index to the database.

---

### 21. TaskTemplate (Multi-sheet Import)

**Behavior:** Creates `TaskTemplate` objects (and optionally imports past `TaskNode` occurrences) from the multi-sheet workbook produced by the task export, or from a flat CSV for template-only imports.

**Sheet layout (Excel):**

| Sheet | Purpose |
|-------|---------|
| `Summary` | One row per template — creates/updates `TaskTemplate` objects |
| `{N}-{name}` | One row per past task node occurrence for template N |

> Future task nodes (due_date > today) are skipped on import because they are regenerated from the schedule.

#### Summary Sheet Fields

| Field | Required | Notes |
|-------|----------|-------|
| `ref_id` | No | Reference ID — used as primary lookup key when present |
| `name` | **Yes** | Task template name |
| `description` | No | |
| `folder` | No | Folder name lookup (falls back to form-selected folder) |
| `is_recurrent` | No | Boolean (`true`/`false`, `1`/`0`, `yes`/`no`) — defaults to `false` |
| `enabled` | No | Boolean — defaults to `true` |
| `link` | No | URL |
| `assigned_to` | No | Comma/semicolon-separated user emails or team names |
| `assets` | No | Comma-separated asset names or ref_ids |
| `applied_controls` | No | Comma-separated control names or ref_ids |
| `evidences` | No | Comma-separated evidence names |
| `compliance_assessments` | No | Comma-separated assessment names or ref_ids |
| `risk_assessments` | No | Comma-separated assessment names or ref_ids (supports the `"name - version"` format written by the export) |
| `findings_assessment` | No | Comma-separated findings assessment names or ref_ids |
| `schedule_frequency` | No | `DAILY`, `WEEKLY`, `MONTHLY`, or `YEARLY` — required together with `schedule_interval` |
| `schedule_interval` | No | Integer — repeat every N periods — required together with `schedule_frequency` |
| `schedule_days_of_week` | No | Comma-separated integers 1–7, Mon=1, Sun=7 (WEEKLY) |
| `schedule_weeks_of_month` | No | Comma-separated integers -1–4 (1=first, -1=last) |
| `schedule_months_of_year` | No | Comma-separated month numbers 1–12 (YEARLY) |
| `schedule_end_date` | No | Date (YYYY-MM-DD) — schedule end |
| `schedule_occurrences` | No | Integer — stop after N occurrences |
| `schedule_overdue_behavior` | No | `DELAY_NEXT` or `NO_IMPACT` |
| `task_date` | No | Due date for non-recurrent tasks (YYYY-MM-DD) |
| `status` | No | `pending`, `in_progress`, `completed`, `cancelled` (non-recurrent only — sets the single node) |
| `observation` | No | Free text (non-recurrent only — sets the single node) |

#### Per-template Node Sheet Fields (`{N}-{template name}`)

Each sheet imports past occurrences for one template. The sheet name is `"{counter}-{name}"` truncated to 31 characters, matching the export format.

| Field | Required | Notes |
|-------|----------|-------|
| `due_date` | **Yes** | Date (YYYY-MM-DD) — rows with future dates are skipped; unparsable dates are reported as errors |
| `scheduled_date` | No | Date (YYYY-MM-DD) — defaults to `due_date` |
| `status` | No | `pending`, `in_progress`, `completed`, `cancelled` |
| `observation` | No | Free text |

**Special considerations:**

- **Linked-record resolution is folder-scoped:** `assets`, `applied_controls`, `evidences` and the assessment columns are matched by ref_id or name within the folders the importing user can access. An exact ref_id match wins, then an object in the row's own folder. Entries that cannot be resolved are skipped and reported as import warnings.
- **M2M resolution for versioned models:** `risk_assessments` export as `"name - version"` (their `__str__`); the importer strips the version suffix, matches by name, then verifies `str(candidate) == entry`. Compliance and findings assessments export their plain name and are matched by name or ref_id.
- **Empty M2M cells clear links in UPDATE mode:** when a linked-record column is present in the file but empty, an UPDATE-mode import removes the existing links for that field.
- **PII protection:** Actor lookup warnings mask email addresses beyond the first 4 characters in server logs.
- **on_conflict applies to nodes:** SKIP/STOP/UPDATE conflict mode applies to both templates and their task nodes. Node sheets belonging to a template created by the same import update the node auto-created from `task_date` instead of raising a conflict.
- **Legacy exports:** files exported before sheet numbering was aligned with summary rows are re-matched by sheet name, with a warning when the counter and name disagree.
- **Multi-folder imports:** Each summary row's `folder` column is used to resolve its folder independently — the form-selected folder is only the fallback.
- **CSV mode:** When a CSV is uploaded instead of Excel, only `TaskTemplate` objects are created (no node sheets). All summary fields are supported. The delimiter is auto-detected among `, ; tab |` and a UTF-8 BOM is handled.
- **Upcoming occurrences:** future task nodes for recurrent templates are not generated by the import itself; they are synchronized when the template is next opened or edited.

---

## Models NOT Supported by Data Wizard

### Core App (`core/models.py`)

| Model | Status | Priority to Add |
|-------|--------|-----------------|
| StoredLibrary | Not supported | Low (system managed) |
| LoadedLibrary | Not supported | Low (system managed) |
| Terminology | Not supported | Low (created via EBIOS) |
| RiskMatrix | Not supported | Medium |
| Framework | Not supported | Low (library system) |
| RequirementNode | Not supported | Low (library system) |
| RequirementMappingSet | Not supported | Low |
| RequirementMapping | Not supported | Low |
| SecurityException | **Supported** | Done |
| AssetCapability | Not supported | Low |
| AssetClass | Not supported | Low |
| EvidenceRevision | Not supported | Low (system managed) |
| Incident | **Supported** | Done |
| TimelineEntry | Not supported | Low |
| OrganisationIssue | Not supported | Medium |
| OrganisationObjective | Not supported | Medium |
| Policy | **Supported** | Done |
| HistoricalMetric | Not supported | Low |
| Campaign | Not supported | Medium |
| RiskAcceptance | **Not supported** | **High** |
| TaskTemplate | **Supported** (multi-sheet) | Done |
| TaskNode | **Supported** (via TaskTemplate import) | Done |
| ValidationFlow | Not supported | Low |
| FlowEvent | Not supported | Low |
| Team | Not supported | Medium |
| Actor | Not supported | Medium |
| FilteringLabel | Not supported | Low (read-only lookup) |

### Resilience App (`resilience/models.py`)

| Model | Status | Priority to Add |
|-------|--------|-----------------|
| BusinessImpactAnalysis | **Supported** (multi-sheet) | Done |
| AssetAssessment | **Supported** (via BIA import) | Done |
| EscalationThreshold | **Supported** (via BIA import) | Done |

### EBIOS RM App (`ebios_rm/models.py`)

| Model | Direct Import | Via EBIOS Study Import | Priority |
|-------|---------------|------------------------|----------|
| EbiosRMStudy | Not directly | Yes (ARM & Excel) | Low |
| FearedEvent | Not directly | Yes | Low |
| RoTo | Not directly | Yes | Low |
| Stakeholder | Not directly | Yes | Low |
| StrategicScenario | Not directly | Yes | Low |
| AttackPath | Not directly | Yes | Low |
| ElementaryAction | Yes (single) | Yes (via study) | Done |
| OperatingMode | Not directly | Yes (Excel only) | Low |
| OperationalScenario | Not directly | Yes (Excel only) | Low |
| KillChain | **Not supported** | **Not supported** | Medium |

### TPRM App (`tprm/models.py`)

| Model | Status | Priority to Add |
|-------|--------|-----------------|
| Entity | Yes (via TPRM import) | Done |
| EntityAssessment | Yes (via TPRM import) | Done |
| Representative | Yes (via TPRM import) | Done |
| Solution | Yes (via TPRM import) | Done |
| Contract | Yes (via TPRM import) | Done |

### Privacy App (`privacy/models.py`)

| Model | Status | Priority to Add |
|-------|--------|-----------------|
| ProcessingNature | Not supported (lookup only) | Low |
| Processing | Yes (single sheet) | Done |
| Purpose | **Not supported** | **High** |
| PersonalData | **Not supported** | **High** |
| DataSubject | **Not supported** | **High** |
| DataRecipient | **Not supported** | **Medium** |
| DataContractor | **Not supported** | **Medium** |
| DataTransfer | **Not supported** | **Medium** |
| RightRequest | **Not supported** | **High** |
| DataBreach | **Not supported** | **High** |

### IAM App (`iam/models.py`)

| Model | Status | Priority to Add |
|-------|--------|-----------------|
| Folder | Yes (single sheet) | Done |
| UserGroup | Not supported | Medium |
| User | Yes (limited fields) | Partial |
| Role | Not supported | Low |
| RoleAssignment | Not supported | Medium |
| PersonalAccessToken | Not supported | Low |

---

## Summary Statistics

| Category | Count |
|----------|-------|
| **Total Models Identified** | ~70 |
| **Models with Direct Import Support** | 21 |
| **Models with Indirect Import Support** | ~14 (via EBIOS/TPRM) |
| **Models NOT Supported** | ~38 |

---

## Recommendations for Expansion

### High Priority (Core GRC Functionality)

1. **RiskAcceptance** - Risk management workflow completion
2. ~~**Vulnerability**~~ - ✅ Now supported
3. ~~**Incident**~~ - ✅ Now supported
4. ~~**SecurityException**~~ - ✅ Now supported
5. ~~**Policy**~~ - ✅ Now supported

### High Priority (TPRM Completion)

6. ~~**Representative**~~ - ✅ Now supported
7. ~~**EntityAssessment**~~ - ✅ Now supported, including linking to an existing audit

### High Priority (Privacy/GDPR Compliance)

7. **Purpose** - Processing purposes
8. **PersonalData** - Data categories
9. **DataSubject** - Data subject categories
10. **DataBreach** - Breach notification management
11. **RightRequest** - Data subject rights

### High Priority (Resilience)

12. ~~**BusinessImpactAnalysis**~~ - ✅ Now supported (multi-sheet)
13. ~~**AssetAssessment**~~ - ✅ Now supported (via BIA import)
14. ~~**EscalationThreshold**~~ - ✅ Now supported (via BIA import)

### Medium Priority (completed)

- ~~**TaskTemplate**~~ - ✅ Now supported (multi-sheet Excel + CSV)

### Low Priority (completed)
- ~~**TaskNode**~~ - ✅ Now supported (via TaskTemplate import)

### Medium Priority

14. **Team** - Organization structure
15. **Actor** - User profiles/personas
16. **UserGroup** - Group management
17. **RoleAssignment** - RBAC import
18. **Campaign** - Assessment campaigns

### Field Expansion Priority

For existing supported models, prioritize adding:
1. `owner` field (FK to User) - across all models
2. `eta` and `due_date` fields - for task tracking
3. ~~`filtering_labels` (M2M) - for organization~~ ✅ Added to Asset, AppliedControl, Evidence, Finding, Policy, Incident, RiskScenario
4. `applied_controls` and `evidences` (M2M) - for linking
5. `threats` and `assets` (M2M) - for RiskScenario
