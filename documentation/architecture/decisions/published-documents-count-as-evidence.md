# Each published document gets a builtin evidence that follows it; audits keep reading evidence only

- Status: Proposed
- Date: 2026-12-25, revised 2026-12-26
- Deciders: @eric-intuitem
- Related: [reports-read-through-a-scope](reports-read-through-a-scope.md) (how exports and reports read linked objects)

## Executive summary

A document already managed in CISO Assistant cannot count as evidence today. It has to be uploaded a second time or referenced by a URL, which duplicates content and creates a second revision history.

This decision gives every published document one evidence of its own, created and kept up to date by the system, the way every user has an actor.

- **A document's evidence** is an ordinary evidence for everything that reads evidence: audits, exports, the API, workflows. It is builtin: nobody changes its content or deletes it by hand. It carries the document's name, and each publication files a revision on it.
- **Collected evidence** is every other evidence, unchanged: uploads, validation, expiry, recurring collection, respondent uploads.

Evidence remains the only thing an audit reads. A document becomes the evidence of a requirement or a control when its evidence is selected there, like any other evidence.

**What changes**

- One pointer from an evidence to its document, and one from an evidence revision to the document revision it stands for.
- Publishing a document creates or refreshes its evidence. At upgrade, each document already published gets one.
- The evidence list shows a type, Document or Collected, and can filter on it.
- Generic collections name their items like every other object: evidence under `evidences`, documents under `documents`. This breaks clients of that API, which is experimental.

**What does not change**

Every place that reads evidence, the control plan, evidence validation, respondent uploads, upload paths and existing API fields. Documents already linked to a control or a policy stay documentation: no audit figure moves at upgrade.

**Known limits**

- The name of a published document becomes visible to whoever can see evidence in its domain, auditees included. Its content still needs a document permission.
- A locked audit keeps following the latest publication, as it follows the latest revision of any evidence. Freezing evidence at lock is a separate decision.
- Five known behaviours of evidence now apply to a document's evidence as well. They are left to separate work. The most serious, audit exports that include evidence files the exporter cannot read, is already covered by [reports-read-through-a-scope](reports-read-through-a-scope.md).

## Context

Two objects hold content that can prove something.

- A **document** (`DocumentContainer`, with one `ManagedDocument` per language and its `DocumentRevision` chain) is written or uploaded, reviewed, then published. Publishing a revision deprecates the previous one.
- An **evidence** (`Evidence` and its `EvidenceRevision` chain) is a file or a link filed as proof. Each revision can be validated, the evidence can expire, and a recurring task expects it: each occurrence files a new revision. Auditees and third-party respondents upload evidence and hold no document permission.

Documents link to policies, applied controls, task templates, processings and assets, as their documentation. None of these links counts in an audit, and a document cannot be linked to a requirement. A policy managed in Documents therefore proves nothing until someone uploads it again as an evidence or creates an evidence that points to its URL. The copy has its own revisions and goes stale when the policy is republished. The URL stays current, but it says nothing about publication and exports keep no trace of the version.

Evidence is carried by fourteen kinds of object, among them requirement assessments, applied controls, audits, findings, security exceptions, tasks and contracts. It is read in many places, which do not follow the same links and share no common path.

| Reach | Read by |
|---|---|
| The requirement | The submission gate, the respondent's submission archive, and the evidence list and count of a requirement in workflow and derived-metric reads |
| The requirement, its controls and policies | Coverage, the "has evidence" flag of the audit tree, quality warnings such as "compliant but has no evidence attached", the evidence counts of the framework report, the audit export and the framework evidence archive |
| The requirement, its controls and its tasks | The auditor pre-read |
| The requirement, its controls and policies, its tasks, and the audit itself | The audit evidence list |

Audit mapping also carries the evidence links of a requirement over to the mapped one.

A second kind of proof beside evidence would have to be taught to each of these places, to each object that carries evidence, and to every one written later. This decision avoids that.

The code already has the pattern for an object that the system creates for another and keeps in step with it. Every user, team and entity has an actor, created with it and deleted with it.

## Decision

We will give each published document one builtin evidence, created at its first publication and maintained by the system, and we will keep `Evidence` as the only object that audits, exports and the API read as proof.

### Vocabulary

- **Document:** any content the organisation manages, whatever its type (policy, procedure, record, minutes, report).
- **Evidence:** what supports a requirement, a control or another object.
- **A document's evidence:** the builtin evidence of a published document. The interface shows it with the type Document.
- **Collected evidence:** every other evidence. The interface shows it with the type Collected.

In the API, `evidences` names evidence on every object that carries it. Documents are under `documents` on policies, tasks, processings, assets and generic collections. On an applied control they are under `control_documents`, because a policy is an applied control and `documents` already names the policy's own document. The pointer from an evidence to its document is named `document`.

| | A document's evidence | Collected evidence |
|---|---|---|
| Created by | The system, at first publication | A user, a respondent or a workflow |
| Content | The published document, opened through Documents | Its own file or link |
| Name | The document's | Its own |
| Revisions | One per publication | One per upload |
| Validation | Approved at publication | Per revision: pending, approved, rejected |
| Expiry date | None | Optional |
| Edited by hand | Its links and labels only | Yes |
| Filed by a task or uploaded by a respondent | No | Yes |

### Data model

```mermaid
erDiagram

    COMPLIANCE_ASSESSMENT  ||--o{ REQUIREMENT_ASSESSMENT : contains
    REQUIREMENT_ASSESSMENT }o--o{ APPLIED_CONTROL        : is_answered_by
    REQUIREMENT_ASSESSMENT }o--o{ TASK_TEMPLATE          : is_supported_by
    TASK_TEMPLATE          |o--o{ TASK_NODE              : generates

    REQUIREMENT_ASSESSMENT }o--o{ EVIDENCE               : is_proved_by
    APPLIED_CONTROL        }o--o{ EVIDENCE               : is_proved_by
    TASK_TEMPLATE          }o--o{ EVIDENCE               : expects
    EVIDENCE               ||--o{ EVIDENCE_REVISION      : has
    TASK_NODE              |o--o{ EVIDENCE_REVISION      : files

    EVIDENCE               |o--o| DOCUMENT_CONTAINER     : "stands_for (new)"
    EVIDENCE_REVISION      }o--o| DOCUMENT_REVISION      : "stands_for (new)"
    DOCUMENT_CONTAINER     |o--o{ MANAGED_DOCUMENT       : "has, one per language"
    MANAGED_DOCUMENT       ||--o{ DOCUMENT_REVISION      : has
    APPLIED_CONTROL        }o--o{ DOCUMENT_CONTAINER     : "is_documented_by (not evidence)"

    COMPLIANCE_ASSESSMENT {
        boolean is_locked
        json    field_visibility
    }
    APPLIED_CONTROL {
        string category "policy: the control is a policy"
    }
    EVIDENCE {
        string name "the document's, when it has one"
        string status
        date   expiry_date
    }
    EVIDENCE_REVISION {
        int    version
        file   attachment
        url    link
        string review_status
    }
    DOCUMENT_CONTAINER {
        string name
        string document_type
    }
    MANAGED_DOCUMENT {
        string locale
    }
    DOCUMENT_REVISION {
        int    version_number
        string source "authored, uploaded or link"
        string status "an evidence revision is filed when published"
        file   file
        url    url
        file   pdf_snapshot
    }
```

- **Top:** what an audit assesses. A policy is an applied control whose category is `policy`.
- **Middle:** evidence, as today. Every link that carries proof ends on an evidence.
- **Bottom:** the document. The two links marked new are the only schema change.
- **The link marked not evidence** stands for `control_documents` and, for a policy, `documents`. They exist today and stay documentation.

Other objects that carry evidence, and evidence attached to the audit itself, are not drawn. They work the same way.

### 1. One evidence per published document

- A document's evidence is created at the document's first publication, in the same transaction. A draft has none: a draft is not an evidence.
- A document has at most one evidence, and an evidence stands for at most one document.
- It lives in the document's domain and follows the document when it moves.
- It is deleted with its document, as an actor is deleted with its user.
- A data migration creates the evidence of every document already published, with one revision per language published at that time.

### 2. It follows the document

- **Name.** It shows the document's name and follows renames. It has no name of its own: the stored copy exists for search and sorting. It is exempt from the rule that evidence names are unique in a domain, and it is left out of that rule for other evidence. Where a document has no name, its evidence shows the document's reference.
- **Revisions.** Each publication, in any language, files one revision on the evidence. That revision points to the document revision just published. It holds no file and no link of its own. It is removed with the document revision it stands for, for instance when a language version is deleted, so the latest revision always stands for a published one.
- **Status.** The evidence is approved at publication, because the document was approved to be published. The revision records the document's approver as its reviewer. It never enters the evidence review queue.
- **No expiry date.** Documents get no expiry date, and neither does their evidence.

### 3. It is builtin

An evidence that has a document is builtin. The existing protection of builtin objects applies to it.

- Its links to the objects it supports, its collections and its labels can be edited. Every other field is read-only.
- It cannot be deleted by hand, one by one or in a batch, and it cannot be moved to another domain.
- No revision can be added, replaced or removed by hand. Every upload path is refused: file, URL, batch upload, upload link, workflow, and promotion of an answer attachment.
- No review decision can be recorded on it.

Only three things write to it: a publication, the removal of its document or of one of its language versions, and the data migration at upgrade.

### 4. Its content is the document

- A revision that points to a published document revision counts as having content. The test that already says whether a revision holds a file or a link learns this one rule, and the two places that repeat that test by hand call it instead.
- Opening a document's evidence leads to the document, in its published languages, under the permissions of Documents: full read or published-only read. The evidence's own file endpoints serve nothing for it.
- Exports and archives list it by name and add no file, as they do today for an evidence that holds no file. Naming the published version and adding its file are deferred.

### 5. Everything that reads evidence reads it unchanged

A document's evidence is an evidence. No reader tells the two types apart.

- **Presence.** Linked to a requirement, it satisfies the submission gate of a requirement flagged `evidence_required`, whoever linked it. It sets the "has evidence" flag, counts in coverage and clears "no evidence" warnings, within the reach of each read.
- **Lists and counts.** It appears in every evidence list and adds to every evidence count, including the ones that workflows and derived metrics read.
- **Status and age.** Rules that look at status, expiry or age apply as written. It is approved, it never expires, and its age is that of the last publication. The warning that the most recent evidence has not been updated for too long can therefore fire for a requirement whose latest proof is an old publication.
- **Direct and indirect** keep their meaning. Linked to a requirement it is direct evidence; linked to one of its controls it is indirect.
- **Every object that carries evidence accepts it**: findings, security exceptions, contracts and the others, with no change to them.
- **Control plan.** A recurring task expects proof filed at each occurrence. A document's evidence files revisions at publication only, so it does not mark an occurrence done. Nothing forbids selecting it there.

These reads say that proof exists. Whether it is relevant and sufficient, and the resulting compliance, remain the judgement of the assessor and of the reviewer of a submission.

### 6. Selecting it

- A document's evidence is selected with the existing "select an existing evidence" action, wherever that action exists. Pickers show its type.
- The existing rule for links applies: the right to edit the object being edited, and the right to see the evidence. No document permission is needed to link it, and linking it grants none.
- A user who can read published documents but cannot see evidence in the document's domain cannot select it.
- A document that is not published has no evidence and cannot be selected.
- **A documentation link is not evidence.** A document linked to a control or a policy, or kept as the policy's own document, counts only if its evidence is also linked there. Existing links are not converted.

### 7. Respondents

Auditees and third-party respondents keep their evidence submission as it is, and get no document permission. A third-party role never holds a permission that the auditee role lacks.

- A respondent sees a document's evidence under the rule that applies to any evidence. In a domain where they respond, an auditee sees it while it is attached to no requirement, or to one of theirs.
- An auditee can therefore select the evidence of a published document on their own requirements, where the audit lets them edit the evidence field. It satisfies their submission gate like any evidence, and they can remove it again.
- Seeing the evidence is not reading the document. An auditee opens the document only with a document permission, which the auditee role does not carry. An administrator who wants auditees to read what they cite gives them published-only read through another role.
- A respondent cannot edit or delete a document's evidence, since it is builtin.
- A third-party respondent sees evidence only inside their enclave. A document published elsewhere has its evidence elsewhere, so they do not see it.

### 8. Audit lock and the evidence-field setting

A document's evidence follows the rules of any evidence, on a locked audit and under the audit's setting for the evidence field. Locking does not freeze its revisions. Deleting a document removes its evidence, including from locked audits, as deleting an evidence does today. Both belong to the separate decision on historical integrity.

### Interface

- **Evidence list.** A type column and a type filter, Document or Collected. The Evidence menu label does not change.
- **Page of a document's evidence.** Read-only, with a link to the document. Its revisions are the publications.
- **Pickers and panels** show the type, so that a document's evidence can be told from an uploaded copy that has the same name.
- **Add evidence** keeps its actions: upload a file, provide a URL, select an existing evidence.
- **Document page.** It links to the document's evidence.
- **Policy page.** The Policy document block is unchanged.
- **Feature flag.** Turning `document_management` off hides the link to the document. The evidence stays listed, linked and counted.

## Consequences

- **Effect at upgrade.** Each published document gets its evidence. The evidence list and evidence totals grow by that number. Nothing is linked, so no coverage figure, warning or gate moves.
- **Documentation links stay what they are.** Documents linked to controls and policies before the upgrade do not start counting.
- **Migration.** One schema migration adds the two pointers. One data migration creates the evidence of documents already published. It runs on PostgreSQL and SQLite, and does not rely on model methods.
- **Existing API clients.** Existing fields keep their shape and their meaning. Evidence lists return documents' evidence too, so they hold more rows after the upgrade. An evidence gains a read-only `document` field, and an evidence revision a read-only pointer to its document revision. Writes to a document's evidence are refused, except to its links and labels.
- **Generic collections, breaking.** The key `documents`, which held evidence, becomes `evidences`. The key `document_containers` becomes `documents`. A client that still reads `documents` gets documents where it got evidence. A client that still writes evidence under `documents` is refused. A client that still writes `document_containers` is ignored without an error. The release notes state it.
- **Required:** a document's evidence is created by the publication or by the upgrade migration, and by nothing else.
- **Required:** no check, count, list, export or visibility rule treats a document's evidence differently. A rule added to evidence later applies to it. The one exception is written here: the test for content (rule 4).
- **Required:** the content of a document is never copied into an evidence, and never served through one.
- **Harder:** a policy uploaded earlier as an evidence now sits beside the document's evidence, under the same name. The type tells them apart. Retiring the copy is done by hand.
- **Unchanged:** every reader of evidence, evidence validation and expiry for collected evidence, the document publication lifecycle, the control plan, upload paths, respondent uploads and file storage.

### Acceptance criteria

| Scenario | Expected result |
|---|---|
| A document is published for the first time | Its evidence is created with it, in the document's domain, approved, with one revision pointing to the published revision |
| The publication fails | No evidence and no revision is left behind |
| A document has only a draft | It has no evidence and cannot be selected |
| A new revision of the document is published | One revision is filed on its evidence; its links are untouched and no validation is asked |
| A second language is published | One more revision is filed; the document still has a single evidence |
| A language version is deleted while another is still published | The revisions that stood for it are removed; the evidence still has content |
| The document is renamed | Its evidence shows the new name |
| An evidence with the same name already exists in the domain | The document's evidence is created without error, and the other one can still be saved |
| The document has no name | Its evidence shows the document's reference |
| The document moves to another domain | Its evidence follows |
| The document is deleted | Its evidence is deleted with it, including where it was linked to a locked audit |
| A user changes the name, status, expiry date or domain of a document's evidence | Refused |
| A user deletes a document's evidence, alone or in a batch | Refused |
| A file, a URL, a batch upload, an upload link, a workflow or a promoted answer attachment targets a document's evidence | Refused |
| A review decision is sent on a revision of a document's evidence | Refused |
| A document's evidence is linked to a requirement that has no other evidence | The requirement is covered by direct evidence, its "has evidence" flag is set and its "no evidence" warning clears |
| It is linked to a control of a requirement that has no other evidence | The requirement is covered by indirect evidence and its "no evidence" warning clears; the submission gate does not move |
| It is linked to an `evidence_required` requirement assigned to a respondent | The respondent can submit without uploading, and sees it by name |
| The last publication is older than the staleness threshold and the requirement has no more recent evidence | The "not updated in over N days" warning fires |
| It is linked to a finding, a security exception or a contract | Accepted, as any evidence |
| A workflow reads the `evidences` and `evidences_count` of a requirement that has one | Both include it |
| A user who can see it and may edit the target selects it | It is linked; no document permission is checked |
| A user with published-only read of documents and no right to see evidence in that domain looks for it | It is not offered |
| A user who can see it but has no document permission opens it | The user sees its name, type and publication dates; the document itself is refused |
| An auditee lists evidence in a domain where they respond | A document's evidence appears under the rule of any evidence: attached to no requirement, or to one of theirs |
| An auditee selects the evidence of a published document on one of their requirements, where the audit lets them edit the evidence field | Accepted; it satisfies their submission gate |
| An auditee without a document permission opens it | The auditee sees its name, type and publication dates; the document itself is refused |
| An auditee removes it from their own requirement, where the audit lets them edit the evidence field | Accepted, as for any evidence |
| A third-party respondent lists evidence in their enclave | No evidence of a document published outside the enclave appears |
| An audit export or an evidence archive covers a requirement that has one | It is listed by name; no file is added |
| `document_management` is off | The evidence stays listed, linked and counted; the link to the document is hidden |
| A document was linked to a control before the upgrade | Nothing counts for that control until the document's evidence is linked to it |
| An existing installation is upgraded | Each published document has one evidence, with one revision per published language; no audit figure moves |
| A generic collection is read | Evidence is under `evidences` and documents under `documents` |

### Separate issues

Five behaviours of evidence are outside this decision. A document's evidence inherits them, and fixing each one fixes it for both types.

- Audit exports include evidence files the exporter cannot read. [reports-read-through-a-scope](reports-read-through-a-scope.md) already names the audit export archive and fixes it with the audit family, the first in its order. A document's evidence has no file, so an export shows its name at most.
- The evidence status breakdown in coverage counts evidence the viewer cannot read.
- The evidence counts of the framework report count evidence the viewer cannot read, and ignore the audit's setting for the evidence field.
- The evidence count that workflows and derived metrics read is a raw count of linked evidence, not limited to the scope of the read, while the evidence list beside it is.
- From the evidence side, an evidence can be linked to a requirement with no check of the audit lock or of the audit's setting for the evidence field.

The last three were found by reading the code and need to be confirmed by a test.

### Deferred

- **Historical integrity.** Keeping the links and the exact revisions considered when an audit is locked. The revision filed at each publication gives the trail this will need. Until then an audit follows the latest revision.
- **Files in exports and archives.** Naming the published version of a document and adding its file, in each published language, checked against the exporter's document permission.
- **Withdrawing a document**, as part of document management. A withdrawn document must leave its evidence without content.
- **Retiring uploaded copies.** Finding collected evidence that duplicates a document, and moving its links to the document's evidence.
- **A review cadence for documents.** Today the staleness warning is the only signal that a published document is old.
- Promoting a collected evidence to a document.
- Validation rules for collected evidence: whether a revision awaiting validation counts, validating an older revision, a permission for validators.

## Security

**Conclusion: the decision adds no way to read a document.** It adds one row per published document. That row shows the document's name, its type and its publication dates to whoever can see evidence in the document's domain. The content keeps a single door, and that door checks document permissions.

### Why a document's evidence does not expose the document

1. **The content has one door.** A document's evidence holds no file, no link and no copy. Its own file endpoints have nothing to serve. Opening it goes through the endpoints of Documents, which check full or published-only read on the document itself.
2. **Nothing unpublished has an evidence.** The evidence is created at first publication, and a revision is filed only by a publication. A draft, or a revision still in review, is never pointed to and never counted.
3. **Nobody writes to it by hand.** It is builtin: read-only apart from its links and labels, not deletable, not movable. Every upload path and the review decision are refused. The protection is the one builtin objects already have.
4. **It is created with the publication, or not at all.** Both happen in one transaction. A failure leaves less evidence, never more.
5. **Linking follows the existing rule.** The right to edit the object being edited, and the right to see the evidence. Linking grants nothing on the document.
6. **Respondents gain no access to documents.** They hold no document permission. An auditee sees a document's evidence as any evidence of the domain, by name, and cannot open the document. A third-party respondent sees only their enclave, where the evidence of a document published elsewhere is not.
7. **Mistakes hide or discount.** A document that is not published has no evidence. An evidence the viewer cannot see is masked like any other. A role without document permission sees a name at most.

The acceptance criteria above become API tests when the decision is implemented. The canary test of [reports-read-through-a-scope](reports-read-through-a-scope.md) will cover exports once that decision is implemented.

### Remaining risks, accepted as low

- **The name of a published document is visible without a document permission.** Whoever can see evidence in the document's domain sees the name, the type and the publication dates. This includes the auditees of that domain, who already see every evidence there that is attached to no requirement, with its file. The content stays closed. An uploaded copy named after the policy discloses the same today, and its file with it.
- **An auditee can back their own requirement with any published document of the domain.** It satisfies their submission gate whether or not the document is relevant. They can already do so with any unattached evidence, and the reviewer of the submission can request changes.
- **Evidence can be attached by someone who cannot edit the audit.** A user who may edit evidence in the document's domain and can view a requirement can link them from the evidence side. On a requirement this satisfies the submission gate; on a control it adds to indirect coverage. Any evidence allows this today. The reviewer of the submission can still request changes, and the assessor still judges the proof.
- **A document can be published by its author alone.** Where a document names no reviewer, whoever may edit it can also approve and publish it. Collected evidence already counts at upload, before any validation, so a document's evidence is not the weaker of the two.
- **The five known behaviours of evidence apply to it.** Counts can include it for a viewer who cannot see it, and an export can list its name. None of them serves its content.
- **A locked audit follows the latest publication.** A document republished after the lock shows its new version in the audit. Each publication keeps its revision, and the separate decision on historical integrity covers this.
- **Deleting a document removes proof from finished audits.** Deleting an evidence does the same today.

### What would change this assessment

- Serving the content of a document through an evidence endpoint, or copying its file into the evidence.
- Letting users edit a document's evidence beyond its links and labels.
- Creating the evidence before publication, or pointing a revision at a document revision that is not published.
- Keeping a document's evidence in another domain than its document, which would show it to other readers.
- Giving the auditee or third-party respondent role a document permission.

Each of these reopens the question and requires a new decision.
