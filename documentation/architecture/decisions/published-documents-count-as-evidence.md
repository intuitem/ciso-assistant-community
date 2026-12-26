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
- At upgrade, documents already linked to controls and policies start counting, without any user action: indirect coverage may rise, and "no evidence" warnings may clear. Only a schema migration is needed.
- Where a requirement asks the respondent for evidence, a published document linked to it is enough: the respondent can submit without uploading.
- Users who can read published documents only can link them to objects they are allowed to edit.

**What does not change**

The control plan, evidence validation, respondent uploads, upload paths and existing API fields, which keep listing and counting collected evidence.

**Known limits**

- A locked audit keeps following the current version of a document, as it does for collected evidence. Freezing evidence at lock is a separate decision.
- Five existing behaviours of collected evidence are left to separate work, and document evidence does not reproduce them. The most serious, audit exports that include evidence files the exporter cannot read, is already covered by [reports-read-through-a-scope](reports-read-through-a-scope.md).

## Context

Two objects hold content that can prove something.

- A **document** (`DocumentContainer`, with one `ManagedDocument` per language and its `DocumentRevision` chain) is written or uploaded, reviewed, then published. Publishing a revision deprecates the previous one.
- An **evidence** (`Evidence` and its `EvidenceRevision` chain) is a file or a link filed as proof. Each revision can be validated, the evidence can expire, and a recurring task expects it: each occurrence files a new revision. Auditees and third-party respondents upload evidence and hold no document permission.

Documents link to policies, applied controls, task templates, processings and assets, but not to requirement assessments, and none of these links counts in an audit. A policy managed in Documents therefore proves nothing until someone uploads it again as an evidence or creates an evidence that points to its URL. The copy then has its own revisions, and it goes stale when the policy is republished.

An audit reads evidence in many places, and they do not all follow the same links. This decision keeps each reach as it is.

| Reach | Read by |
|---|---|
| The requirement | The submission gate, the respondent's submission archive, and the evidence list and count of a requirement in workflow and derived-metric reads |
| The requirement, its controls and policies | Coverage, the "has evidence" flag of the audit tree, quality warnings such as "compliant but has no evidence attached", the evidence counts of the framework report, the audit export and the framework evidence archive. Workflow reads have this reach when they ask for the controls of a requirement with their evidence, or for its quality check |
| The requirement, its controls and policies, its tasks, and the audit itself | The audit evidence list |

The submission gate concerns requirements flagged `evidence_required`. A respondent cannot submit while one of them has no evidence holding a file or a link, and the respondent's page shows the same verdict.

Where a read follows both the requirement and its controls, evidence linked on the requirement is called direct and evidence reached through a control is called indirect.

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
        url    url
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

A document linked to a task is not drawn, because it does not count. Evidence and tasks attached to the audit itself are not drawn either: only the audit evidence list reads them.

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

Wherever an audit reads the evidence of a requirement or of its controls and policies, it reads document evidence too. Each read keeps the reach given in the context.

| Evidence linked on | Read by | Document evidence |
|---|---|---|
| The requirement | Every read | Yes |
| Its controls and policies | The reads whose reach includes them | Yes |
| Its tasks | The audit evidence list | No, collected only |
| The audit itself | The audit evidence list | No, collected only |

| Association | Counts in audits |
|---|---|
| Requirement assessment to document | Yes |
| Applied control to document (`control_documents`) | Yes |
| Policy to document (`documents`) | Yes |
| Task template to document | No |
| Processing, generic collection or asset to document | Not read by audits |

- For a policy, both `control_documents` and `documents` are read.
- A document linked to a task does not count. Proof that a task was carried out is still collected through the evidence revisions of its occurrences.
- A document cannot be attached to the audit itself. Evidence attached there stays collected.
- A document reached through several paths is counted once, and each path is kept as its provenance.
- **Submission gate.** A published document linked to a requirement flagged `evidence_required` satisfies the gate, whoever linked it. The respondent can then submit without uploading, and sees the document as a hidden item (rule 7). A document linked to a control does not satisfy the gate, which reads the requirement only.
- **Yes-or-no answers.** The gate, coverage, the tree flag and the quality warnings ask whether evidence exists, and any eligible document answers yes.
- **Lists and counts.** An existing field that lists or counts evidence keeps meaning collected evidence. This covers the evidence counts of the framework report, and the evidence list and count that workflows and derived metrics read. Documents are listed and counted in new fields beside them (rule 7). Where the interface shows one number of evidence, it adds the two.
- **Status.** Document evidence has no status and no expiry date. A rule that looks at them (every evidence expired, an evidence rejected, none past draft, none usable) treats a published document as usable evidence that is neither expired, rejected nor draft. A published document is never stale either: the warning that the most recent evidence has not been updated for too long does not fire while one is linked. The age of a document is a matter for document management. A breakdown of evidence by status keeps its keys and counts collected evidence only; documents are counted in a new field beside it.

These reads say that proof exists. Whether it is relevant and sufficient, and the resulting compliance, remain the judgement of the assessor and of the reviewer of a submission.

### 5. Associating a document

An association can be made from either end. In both cases the user needs the right to edit the object they are editing and read access to the object they link. Removing an association needs only the right to edit the object being edited. Adding and removing are both refused for respondents (rule 6), for a role whose evidence field the audit makes read-only or hidden (rule 7), and while the audit is locked (rule 8).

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
| Presence: submission gate, coverage, tree flag, quality warnings | All eligible documents within the read's reach |
| Evidence lists | Readable documents only |
| Document counts | Readable documents only. A read that runs without a user, such as a derived metric, counts the published documents within its own scope |
| Hidden documents | The existing "{count} you cannot see" mechanism |
| Previews and downloads | Readable documents only |
| Exports and archives | Readable documents only, in every published language, followed by the number of hidden ones |

A requirement can therefore have evidence that the viewer cannot open.

An export lists every document evidence the exporter can read and adds a file where the published revision has one:

- an uploaded revision gives its file;
- an authored revision gives the PDF snapshot made at publication. Where none is available, the document is listed without a file, and the export does not generate one;
- a revision that is a link is listed with its URL and adds no file, like collected evidence that holds only a link.

On a requirement assessment, document evidence follows the audit's visibility setting for the evidence field (editable, read-only or hidden), for the two roles the setting knows, auditor and respondent. This covers document rows, document counts and hidden-item counts, and document permissions still apply.

The setting holds from either end. Where it makes the evidence field read-only or hidden for auditors, the association cannot be added or removed from the document side either.

Collected evidence keeps its existing behaviour on every line of this table.

### 8. Audit lock

The association between a requirement assessment and a document cannot be created, changed or removed while the audit is locked, whether the change is made from the requirement assessment or from the document. The server enforces it. A document linked to a locked audit can still be edited, as long as that link is left as it is.

Locking does not freeze document revisions. Deleting a document still removes its associations, including those with locked audits, as deleting collected evidence does. Both belong to the separate decision on historical integrity.

### Interface

- **One Evidence panel** shows both kinds, with two row types: Document and Collected evidence. Where it applies, it tells direct from indirect and shows the provenance. The Evidence menu label does not change.
- **Add evidence** offers four actions, subject to permissions and feature flags: upload a file, provide a URL, select an existing evidence, select an existing document. The first three give collected evidence.
- **Scope.** The panel applies to requirement assessments, applied controls, policies and audit evidence lists. Other objects that carry evidence keep their current panel.
- **Policy page.** The policy's own document stays in the existing Policy document block. It counts as evidence and is not repeated in the panel. The block follows the `policy_documents` flag alone. When that flag is off, the document appears in the panel instead, provided `document_management` is on. Documents linked through `control_documents` appear in the panel.
- **Feature flag.** Turning `document_management` off hides document rows, their hidden-item count, document counts and the "select an existing document" action, and leaves documents out of audit exports and archives, as rows and as files. A number of evidence shown in the interface then counts collected evidence only. Associations are kept, the API still returns the document fields, and the yes-or-no answers (submission gate, coverage, tree flag, warnings) still take documents into account. A requirement can then show as covered with no document listed.

## Consequences

- **Effect at upgrade.** Documents already associated with controls and policies count as soon as they have a published revision. Without any user action:
  - indirect coverage may rise;
  - the "has evidence" flag of the audit tree may appear, and quality warnings about missing or expired evidence may clear;
  - these documents appear in audit evidence lists, and in audit exports and evidence archives subject to permissions and feature flags;
  - the submission gate does not move, because it reads the requirement only and no requirement is linked to a document yet;
  - existing evidence lists and counts do not move, because they keep meaning collected evidence.
- **Selection widens.** Linking a document to a control or a policy required full read access to the document. Published-only read access is now enough. It gives no access to unpublished content.
- **Migration.** One schema migration adds the association between `RequirementAssessment` and `DocumentContainer`. No data is converted, duplicated or backfilled.
- **Existing API clients.** Existing fields keep their shape and their meaning: evidence relationships, lists and counts stay collected evidence. New fields carry the document associations and their counts. Yes-or-no answers change in value, because they now take documents into account: coverage figures, the "has evidence" flag, quality warnings and the submission gate. The release notes state these changes and the change in selection rights.
- **Implementation keeps three concerns apart:** eligibility (does an item qualify), traversal (which associations a check follows) and visibility (what the viewer may see). One eligibility rule for documents serves every audit check. Document evidence takes no validation status from collected evidence.
- **Unchanged:** `Evidence` and `EvidenceRevision`, evidence validation and expiry, the document publication lifecycle, the control plan, upload paths, respondent uploads, file storage, and evidence panels outside the scope above.

### Acceptance criteria

| Scenario | Expected result |
|---|---|
| A published document is linked to a requirement that has no other evidence | The requirement is covered by direct evidence, its "has evidence" flag is set and its "no evidence" warning clears |
| A published document is linked to a control of a requirement that has no other evidence | The requirement is covered by indirect evidence and its "no evidence" warning clears; the submission gate does not move |
| A published document is linked to an `evidence_required` requirement assigned to a respondent | The respondent can submit without uploading, and sees a hidden-item count |
| The only collected evidence of a requirement has expired, and a published document is linked | The "every evidence has expired" warning does not fire |
| The collected evidence of a requirement has not been updated for a long time, and a published document is linked | The "not updated in over N days" warning does not fire |
| A workflow reads the `evidences` and `evidences_count` of a requirement that has a linked document | Both are unchanged, and the document comes in the new fields |
| A derived metric counts the documents of requirements | It counts the published documents within its folder scope |
| Coverage is read for an audit whose requirements have linked documents | The breakdown of evidence by status has the same keys as before, and documents are counted in a new field |
| A published policy document supports a requirement | It counts as indirect evidence |
| A document is linked only to a task | It does not count |
| A client sends a document association on the audit itself | No such field exists; evidence on the audit stays collected |
| A task occurrence files collected evidence | Behaviour is unchanged |
| A draft-only document is associated | It does not count |
| A document has a published revision and a newer draft | The published revision still counts |
| Only one language has a published revision | The document counts |
| A new document revision is published | No collected evidence and no validation is created |
| The same document is reached through several paths | It is counted once and its provenance is kept |
| A user has published-only read and may edit the target | The user can associate the published document |
| A user who edits a document and can read a requirement associates them from the document | The association is created and counts like one made from the requirement |
| A user who edits a document and cannot read the requirement tries the same | The association is refused |
| A user cannot read an eligible document | Coverage includes it, the list shows the hidden-item count, and document counts leave it out |
| A respondent sends a change to document associations | The change is ignored |
| An audit hides the evidence field from respondents | Document rows, document counts and hidden-item counts are hidden too |
| An audit makes the evidence field read-only for auditors | The association cannot be changed from the requirement nor from the document |
| An audit is locked and the association is added or removed from the requirement | The change is refused |
| An audit is locked and the association is added or removed from the document | The change is refused |
| A document linked to a locked audit is edited without touching that link | The edit is accepted |
| A document associated with a locked audit is deleted | The deletion succeeds and the association is removed, as stated under audit lock |
| `policy_documents` is on | The policy's own document shows in the Policy document block and is not repeated in the Evidence panel |
| `policy_documents` is off and `document_management` is on | The policy's own document appears in the Evidence panel |
| `policy_documents` is on and `document_management` is off | The Policy document block is unchanged and the panel shows no document rows |
| Both flags are off | The policy's own document appears nowhere on the page and still counts |
| An audit export includes document evidence | Only documents the exporter can read are listed, with the file of each published language, followed by the number of hidden ones |
| An exported document is a link, or an authored revision without a PDF snapshot | It is listed without a file |
| `document_management` is off | Document rows, their hidden-item count, document counts and the selection action disappear from the interface; the submission gate, coverage and warnings do not change |
| `document_management` is off and an audit is exported | The export lists no document and includes no document file |
| An existing installation is upgraded | Eligible associations count without a data migration |

### Separate issues

Five behaviours of collected evidence are outside this decision. Document evidence must not reproduce them.

- Audit exports include evidence files the exporter cannot read. [reports-read-through-a-scope](reports-read-through-a-scope.md) already names the audit export archive and fixes it with the audit family, the first in its order. This decision asks for no exception to that order.
- The evidence status breakdown in coverage counts evidence the viewer cannot read.
- The evidence counts of the framework report count evidence the viewer cannot read, and ignore the audit's setting for the evidence field.
- The evidence count that workflows and derived metrics read is a raw count of linked evidence, not limited to the scope of the read, while the evidence list beside it is.
- From the evidence side, an evidence can be linked to a requirement with no check of the audit lock or of the audit's setting for the evidence field.

The last three were found by reading the code and need to be confirmed by a test.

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
2. **Figures give presence, or a count of what the reader can read.** The submission gate, coverage, the tree flag and the quality warnings answer yes or no for a requirement the viewer can read. Document counts include only the documents their reader can read, or the published documents within the scope of a read that runs without a user. Lists add the number of hidden items, with the mechanism every other link already uses.
3. **Selection needs read access, and published-only stays published-only.** The rule that published-only access already follows (`PUBLISHED_FILTERS` in `doc_management/access.py`) decides both what can be selected and what counts, so a draft can be neither picked nor counted.
4. **Respondents stay where they are.** They hold no document permission, their changes to document associations are ignored, and the audit's setting for the evidence field hides document rows and counts with it.
5. **A locked audit refuses the change from both sides, removal included.** The audit's setting for the evidence field is enforced from both sides in the same way. This is stricter than what findings do today: they refuse being bound to a requirement of a locked audit, and no check was found on removal.
6. **Mistakes hide or discount.** A document that is not published does not count. A document the viewer cannot read is not shown. A role without document permission sees a count at most.

The acceptance criteria above become API tests when the decision is implemented. The canary test of [reports-read-through-a-scope](reports-read-through-a-scope.md) will cover exports once that decision is implemented. Until then the export rows above are the test.

### Remaining risks, accepted as low

- **Evidence can be attached by someone who cannot edit the audit.** A link can be made from either end, so a user who edits a published document and can view a requirement or a control can link them, unless the audit is locked or makes its evidence field read-only or hidden.
  - On a requirement, the link satisfies the submission gate: a respondent can submit an `evidence_required` requirement without uploading, on the strength of a document they cannot see.
  - On a control, it adds to indirect coverage and clears "no evidence" warnings.

  Collected evidence already allows both from the evidence side. The gate and these figures say that proof exists, not that it is sufficient: the reviewer of the submission can still request changes, the assessor still judges the proof, and respondents cannot do this since they edit no document.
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
