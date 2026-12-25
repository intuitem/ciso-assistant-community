# Published documents count as evidence through a link; the Evidence object stays for collected evidence

- Status: Proposed
- Date: 2026-12-25
- Deciders: @eric-intuitem
- Related: [reports-read-through-a-scope](reports-read-through-a-scope.md) (how exports and reports read linked objects)

## Executive summary

A document already managed in CISO Assistant cannot count as evidence today. It has to be uploaded a second time or referenced by a URL, which duplicates content and creates a second revision history.

This decision treats evidence as a role that two kinds of object can fulfil:

- **Document evidence:** a published document (policy, procedure, architecture diagram) linked to a requirement, a control or a policy. It counts as long as it has a published version, with no extra validation.
- **Collected evidence:** the existing evidence object, unchanged, with its revisions, validation, expiry, recurring collection and respondent uploads.

A single Evidence panel shows both. Uploads work as today; selecting an existing document is the new action.

**What changes**

- One new link, between requirement assessments and documents. Audit figures, lists and exports take linked documents into account.
- At upgrade, documents already linked to controls and policies start counting, so indirect coverage may rise without any user action. Only a schema migration is needed.
- Users who can read published documents only can link them to objects they are allowed to edit.

**What does not change**

The control plan, evidence validation, respondent workflows, upload paths and existing API fields.

**Known limits**

- A locked audit keeps following the current version of a document, as it does for collected evidence. Freezing evidence at lock is a separate decision.
- Three existing issues found while preparing this decision are handled separately. One should be treated as a priority: audit exports include evidence files the exporter cannot read.

## Context

Two objects hold content that can prove something.

- A **document** (`DocumentContainer`, with one `ManagedDocument` per language and its `DocumentRevision` chain) is written or uploaded, reviewed, then published. Publishing a revision deprecates the previous one.
- An **evidence** (`Evidence` and its `EvidenceRevision` chain) is a file or a link filed as proof. Each revision can be validated, the evidence can expire, and a recurring task expects it: each occurrence files a new revision. Auditees and third-party respondents upload evidence and hold no document permission.

Documents link to policies, applied controls, task templates, processings and assets, but not to requirement assessments, and none of these links counts in an audit. A policy managed in Documents therefore proves nothing until someone uploads it again as an evidence or creates an evidence that points to its URL. The copy then has its own revisions, and it goes stale when the policy is republished.

Audit checks do not all read the same links. This decision keeps each reach as it is.

| Check | Reads evidence linked on |
|---|---|
| Missing evidence | The requirement |
| Coverage | The requirement, its controls and policies |
| Audit evidence list | The requirement, its controls and policies, and its tasks |

In coverage, evidence linked on the requirement is called direct and evidence reached through a control is called indirect.

## Decision

We will let a published document count as evidence wherever it is linked to a requirement assessment, an applied control or a policy, through a plain link that carries no state. We will keep `Evidence` unchanged for proof that is collected, validated and renewed.

### Vocabulary

- **Document:** any content the organisation manages, whatever its type (policy, procedure, record, minutes, report).
- **Evidence:** a role. What supports a requirement or a control.
- **Document evidence:** a document associated with a requirement assessment, an applied control or a policy.
- **Collected evidence:** the existing `Evidence` object. A declaration of expected proof, fulfilled by successive revisions.

Two independent dimensions describe evidence: its nature (document or collected evidence) and its origin (direct or indirect). Direct and indirect keep their existing meaning. A document associated with a control is indirect evidence for the requirements that control covers.

| | Document evidence | Collected evidence |
|---|---|---|
| Object | Document | Evidence |
| History | Document revisions | Evidence revisions |
| Eligibility | At least one language has a published revision | Existing rules |
| Validation | Document approval | Per revision: pending, approved, rejected |
| Renewal | Document publication | Explicit or scheduled collection |
| Control plan | No | Yes |
| Respondent submission | No | Yes |
| Typical use | Policy, procedure, architecture diagram | Periodic report, screenshot, respondent upload |

### Data model

```mermaid
erDiagram

    COMPLIANCE_ASSESSMENT  ||--o{ REQUIREMENT_ASSESSMENT : contains
    REQUIREMENT_ASSESSMENT }o--o{ APPLIED_CONTROL        : is_answered_by
    REQUIREMENT_ASSESSMENT }o--o{ TASK_TEMPLATE          : is_supported_by
    TASK_TEMPLATE          |o--o{ TASK_NODE              : generates

    REQUIREMENT_ASSESSMENT }o--o{ DOCUMENT_CONTAINER     : "is_proved_by (new)"
    APPLIED_CONTROL        }o--o{ DOCUMENT_CONTAINER     : "is_proved_by (existing, now counted)"
    DOCUMENT_CONTAINER     |o--o{ MANAGED_DOCUMENT       : "has, one per language"
    MANAGED_DOCUMENT       ||--o{ DOCUMENT_REVISION      : has

    REQUIREMENT_ASSESSMENT }o--o{ EVIDENCE               : is_proved_by
    APPLIED_CONTROL        }o--o{ EVIDENCE               : is_proved_by
    TASK_TEMPLATE          }o--o{ EVIDENCE               : expects
    EVIDENCE               ||--o{ EVIDENCE_REVISION      : has
    TASK_NODE              |o--o{ EVIDENCE_REVISION      : files

    COMPLIANCE_ASSESSMENT {
        boolean is_locked
        json    field_visibility
    }
    APPLIED_CONTROL {
        string category "policy: the control is a policy"
    }
    DOCUMENT_CONTAINER {
        string document_type
    }
    MANAGED_DOCUMENT {
        string locale
    }
    DOCUMENT_REVISION {
        int    version_number
        string source "authored, uploaded or link"
        string status "counts when published"
        file   file
        file   pdf_snapshot
    }
    EVIDENCE {
        string status
        date   expiry_date
    }
    EVIDENCE_REVISION {
        int    version
        file   attachment
        url    link
        string review_status
    }
```

- **Top:** what an audit assesses. A policy is an applied control whose category is `policy`.
- **Left branch:** document evidence. A document (`DocumentContainer`) has one `ManagedDocument` per language, each with its revisions. It counts while one of them is published.
- **Right branch:** collected evidence, unchanged. A task expects an evidence, and each occurrence (`TaskNode`) files a revision of it.
- **The link marked new** is the only schema change.
- **The link marked existing** stands for `control_documents` and, for a policy, `documents`. Both exist today and start counting.

A document linked to a task is not drawn, because it does not count.

### 1. Document eligibility

A document is eligible as evidence when at least one of its languages has a published revision.

| Document state | Counts as evidence |
|---|---|
| Draft only | No |
| Published | Yes |
| New draft after a published revision | Yes, through the published revision |

A draft never replaces a published revision for evidence purposes. Documents get no expiry date. If documents later get a review due date, an overdue review will not make a published document ineligible.

### 2. The place of upload decides what is created

- Uploading from the Evidence panel creates collected evidence.
- Uploading from Documents creates a document.
- Selecting an existing document creates an association.

Nobody chooses an object type when uploading a file.

### 3. A document is linked, never copied

A document serves as evidence without any `Evidence` or `EvidenceRevision` being created. Each store keeps its own files, revisions and lifecycle. Publishing a new document revision creates no evidence revision and starts no validation.

### 4. Audit traversal

Each audit check keeps its reach, and document evidence follows collected evidence in it.

| Check | Requirement | Controls and policies | Tasks |
|---|---|---|---|
| Missing evidence | Both | None | None |
| Coverage | Both | Both | None |
| Audit evidence list | Both | Both | Collected only |

"Both" means document evidence and collected evidence.

| Association | Counts in audits |
|---|---|
| Requirement assessment to document | Yes |
| Applied control to document (`control_documents`) | Yes |
| Policy to document (`documents`) | Yes |
| Task template to document | No |
| Processing, generic collection or asset to document | Not read by audits |

- For a policy, both `control_documents` and `documents` are read.
- A document linked to a task does not count. Proof that a task was carried out is still collected through the evidence revisions of its occurrences.
- A document reached through several paths is counted once, and each path is kept as its provenance.
- A document linked to a control adds to indirect coverage and does not satisfy the missing-evidence check of the requirement.

Coverage and the missing-evidence check say that proof exists. Whether it is relevant and sufficient, and the resulting compliance, remain the assessor's judgement.

### 5. Associating a document

An association can be made from either end. In both cases the user needs the right to edit the object they are editing and read access to the object they link. Removing an association needs only the right to edit the object being edited, except for respondents (rule 6).

| Made from | Right to edit | Read access to |
|---|---|---|
| The requirement assessment, applied control or policy | That object | The document |
| The document | The document | The requirement assessment, applied control or policy |

- Published-only read access (`view_published_documentcontainer`) is enough to link a document that has a published revision. It never exposes drafts, unpublished revisions or anything else outside the user's permissions. Generic collections already accept it.
- No right to edit the document is needed to link it from the other end.
- A user with full read access can associate a document that is not yet published. It starts counting when it is published.

### 6. Respondents submit collected evidence

Auditees and third-party respondents keep their evidence submission as it is, and get no document permission. A third-party role never holds a permission that the auditee role lacks.

Respondents can neither add nor remove document associations, whatever the audit's setting for the evidence field.

### 7. Restricted evidence

Associating a document with an object grants no access to the document. Eligibility and visibility are evaluated separately.

| Information | Document evidence |
|---|---|
| Evidence availability, coverage, missing evidence | All eligible documents within the check's reach |
| Evidence lists | Readable documents only |
| Object counts | Readable documents only |
| Hidden documents | The existing "{count} you cannot see" mechanism |
| Previews and downloads | Readable documents only |
| Exports | Readable documents only, in every published language |

A requirement can therefore have evidence that the viewer cannot open.

An export lists every document evidence the exporter can read and adds a file where the published revision has one:

- an uploaded revision gives its file;
- an authored revision gives the PDF snapshot made at publication. Where none is available, the document is listed without a file, and the export does not generate one;
- a revision that is a link is listed with its URL and adds no file, like collected evidence that holds only a link.

On a requirement assessment, document evidence follows the audit's visibility setting for the evidence field (editable, read-only or hidden). This covers document rows and hidden-item counts, and document permissions still apply.

Collected evidence keeps its existing behaviour on every line of this table.

### 8. Audit lock

The association between a requirement assessment and a document cannot be created, changed or removed while the audit is locked, whether the change is made from the requirement assessment or from the document. The server enforces it.

Locking does not freeze document revisions. Deleting a document still removes its associations, including those with locked audits, as deleting collected evidence does. Both belong to the separate decision on historical integrity.

### Interface

- **One Evidence panel** shows both kinds, with two row types: Document and Collected evidence. Where it applies, it tells direct from indirect and shows the provenance. The Evidence menu label does not change.
- **Add evidence** offers four actions, subject to permissions and feature flags: upload a file, provide a URL, select an existing evidence, select an existing document. The first three give collected evidence.
- **Scope.** The panel applies to requirement assessments, applied controls, policies and audit evidence lists. Other objects that carry evidence keep their current panel.
- **Policy page.** The policy's own document stays in the existing Policy document block. It counts as evidence and is not repeated in the panel. The block follows the `policy_documents` flag alone. When that flag is off, the document appears in the panel instead, provided `document_management` is on. Documents linked through `control_documents` appear in the panel.
- **Feature flag.** Turning `document_management` off hides document rows and the "select an existing document" action, and leaves document files out of audit exports. Associations are kept, and coverage and missing-evidence figures still count them.

## Consequences

- **Effect at upgrade.** Documents already associated with controls and policies count as soon as they have a published revision:
  - indirect coverage may rise;
  - they appear in audit evidence lists, and in audit exports subject to permissions and feature flags;
  - the missing-evidence indicator of a requirement does not move for documents linked only through controls or policies.
- **Selection widens.** Linking a document to a control or a policy required full read access to the document. Published-only read access is now enough. It gives no access to unpublished content.
- **Migration.** One schema migration adds the association between `RequirementAssessment` and `DocumentContainer`. No data is converted, duplicated or backfilled.
- **Existing API clients.** Existing fields keep their shape, and evidence relationships are unchanged. New fields carry the document associations. Coverage figures change in value, because they now include documents. The release notes state the change in figures and the change in selection rights.
- **Implementation keeps three concerns apart:** eligibility (does an item qualify), traversal (which associations a check follows) and visibility (what the viewer may see). One eligibility rule for documents serves every audit check. Document evidence takes no validation status from collected evidence.
- **Unchanged:** `Evidence` and `EvidenceRevision`, evidence validation and expiry, the document publication lifecycle, the control plan, upload paths, respondent workflows, file storage, and evidence panels outside the scope above.

### Acceptance criteria

| Scenario | Expected result |
|---|---|
| A published document is linked to a requirement that has no other evidence | The requirement is covered by direct evidence and its missing-evidence check is satisfied |
| A published document is linked to a control of a requirement that has no other evidence | The requirement is covered by indirect evidence; its missing-evidence check is unchanged |
| A published policy document supports a requirement | It counts as indirect evidence |
| A document is linked only to a task | It does not count |
| A task occurrence files collected evidence | Behaviour is unchanged |
| A draft-only document is associated | It does not count |
| A document has a published revision and a newer draft | The published revision still counts |
| Only one language has a published revision | The document counts |
| A new document revision is published | No collected evidence and no validation is created |
| The same document is reached through several paths | It is counted once and its provenance is kept |
| A user has published-only read and may edit the target | The user can associate the published document |
| A user who edits a document and can read a requirement associates them from the document | The association is created and counts like one made from the requirement |
| A user who edits a document and cannot read the requirement tries the same | The association is refused |
| A user cannot read an eligible document | Coverage includes it and the list shows the hidden-item count |
| A respondent sends a change to document associations | The change is ignored |
| An audit hides the evidence field from respondents | Document rows and hidden-item counts are hidden too |
| An audit is locked | The association cannot be changed from either side |
| A document associated with a locked audit is deleted | The deletion succeeds and the association is removed, as stated under audit lock |
| `policy_documents` is on | The policy's own document shows in the Policy document block and is not repeated in the Evidence panel |
| `policy_documents` is off and `document_management` is on | The policy's own document appears in the Evidence panel |
| `policy_documents` is on and `document_management` is off | The Policy document block is unchanged and the panel shows no document rows |
| Both flags are off | The policy's own document appears nowhere on the page and still counts |
| An audit export includes document evidence | Only documents the exporter can read are listed, with the file of each published language |
| An exported document is a link, or an authored revision without a PDF snapshot | It is listed without a file |
| `document_management` is off | Document rows and the selection action disappear; figures do not change |
| An existing installation is upgraded | Eligible associations count without a data migration |

### Separate issues

Three behaviours of collected evidence are outside this decision. Document evidence must not reproduce them.

- Audit exports include evidence files the exporter cannot read. This one comes first, as a possible authorization defect; [reports-read-through-a-scope](reports-read-through-a-scope.md) covers it.
- The evidence status breakdown in coverage counts evidence the viewer cannot read.
- An evidence can be linked to a requirement from the evidence side, and no audit-lock check was found there. This needs to be confirmed by a test.

### Deferred

- **Historical integrity.** Keeping the associations and the exact revisions considered when an audit is locked, for both kinds of evidence. Keeping old revisions is not enough to rebuild past associations. Until then both kinds follow the live reference.
- **Withdrawing a document**, as part of document management. A withdrawn document has no published revision, so the eligibility rule already covers it.
- Promoting a collected evidence to a document.
- Letting an evidence revision reference a document revision.
- Evidence sources other than documents.
- Validation rules for collected evidence: whether a revision awaiting validation counts, validating an older revision, a permission for validators.

## Security

**Conclusion: the decision adds no way to read a document and one way to link one.** A link carries no access. What a viewer can learn about documents they cannot read is that they exist as proof for an object the viewer can already read, and how many there are. The only widened right is linking with published-only read access, and it reveals nothing unpublished.

### Why a link does not expose a document

1. **A link grants nothing.** Lists, previews, downloads and exports check the viewer's right to read the document itself, full or published-only. Being able to read the requirement or the control is not enough.
2. **Figures give presence only.** Coverage and the missing-evidence check answer yes or no for a requirement the viewer can read. Lists add the number of hidden items, with the mechanism every other link already uses.
3. **Selection needs read access, and published-only stays published-only.** The rule that published-only access already follows (`PUBLISHED_FILTERS` in `doc_management/access.py`) decides both what can be selected and what counts, so a draft can be neither picked nor counted.
4. **Respondents stay where they are.** They hold no document permission, their changes to document associations are ignored, and the audit's setting for the evidence field hides document rows and counts with it.
5. **A locked audit refuses the change from both sides.** Findings already work this way.
6. **Mistakes hide or discount.** A document that is not published does not count. A document the viewer cannot read is not shown. A role without document permission sees a count at most.

The acceptance criteria above become API tests when the decision is implemented. Exports are also covered by the canary test of [reports-read-through-a-scope](reports-read-through-a-scope.md).

### Remaining risks, accepted as low

- **Evidence can be attached by someone who cannot edit the audit.** A link can be made from either end, so a user who edits a published document and can view a requirement or a control can link them. That satisfies the missing-evidence check of the requirement, or adds to the indirect coverage behind the control. Collected evidence already allows the same from the evidence side. These figures say that proof exists, not that it is sufficient: the assessor still judges it, respondents cannot do this since they edit no document, and a locked audit refuses the link.
- **A document can be published by its author alone.** Where a document names no reviewer, whoever may edit it can also approve and publish it. Collected evidence already counts at upload, before any validation, so document evidence is not the weaker of the two.
- **The number of hidden documents is visible.** The same holds for every hidden link in the interface.
- **A locked audit follows the current revision.** A document republished after the lock shows its new version in the audit. Old revisions are kept, and the separate decision on historical integrity covers this.

### What would change this assessment

- Giving auditees or third-party respondents a document permission.
- A link that carries state, or that grants access to the document.
- A check that counts a revision that is not published.
- Published-only access extended to drafts.
- A new list, export or report that follows these associations without checking the right to read the document.

Each of these reopens the question and requires a new decision.
