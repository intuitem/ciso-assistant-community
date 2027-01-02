# Each document has a builtin evidence that follows it; audits keep reading evidence only

- Status: Proposed
- Date: 2026-12-25, revised 2026-12-26
- Deciders: @eric-intuitem
- Related: [reports-read-through-a-scope](reports-read-through-a-scope.md) (how exports and reports read linked objects)

## Executive summary

A document already managed in CISO Assistant cannot count as evidence today. It has to be uploaded a second time or referenced by a URL, which duplicates content and creates a second revision history.

This decision gives every document one evidence of its own, created with it and kept up to date by the system, the way every user has an actor.

- **A document's evidence** is an ordinary evidence for everything that reads evidence: audits, exports, the API, workflows. It is builtin: nobody changes its content or deletes it by hand. It carries the document's name. It is empty while the document is a draft, and each publication files a revision on it.
- **Collected evidence** is every other evidence, unchanged: uploads, validation, expiry, recurring collection, respondent uploads.

Evidence remains the only thing an audit reads. A document becomes the evidence of a requirement or a control when its evidence is selected there, like any other evidence. A draft proves nothing until it is published.

**What changes**

- One pointer from an evidence to its document, and one from an evidence revision to the document revision it stands for.
- Creating a document creates its evidence, and each publication files a revision on it. At upgrade, each existing document gets one.
- On an applied control and on a policy, documents and evidence become one list. The fields that exposed their documents stay in the API as views of that list. A policy's own document, its text, counts as its evidence too, and the policy points to it.
- Coverage and the "has evidence" flag count only evidence that holds something, as the submission gate and the quality check already do.
- The evidence list shows a type, Document or Collected, and can filter on it.
- Generic collections name their items like every other object: evidence under `evidences`, documents under `documents`. This breaks clients of that API, which is experimental.

**What does not change**

The control plan, evidence validation, respondent uploads, upload paths and the shape of existing API fields. The Policy document block still shows the text of the policy. The documents of tasks, processings and assets stay as they are.

**Known limits**

- Audit figures move once at upgrade. Documents attached to applied controls and policies start counting, so indirect coverage can rise. Evidence that holds nothing stops counting, so coverage can also drop.
- The name of a published document becomes visible to whoever can see evidence in its domain, auditees included. Its content still needs a document permission. A draft's evidence is visible only to those who can read the draft.
- A locked audit keeps following the latest publication, as it follows the latest revision of any evidence. Freezing evidence at lock is a separate decision.
- Five known behaviours of evidence now apply to a document's evidence as well. They are left to separate work. The most serious, audit exports that include evidence files the exporter cannot read, is already covered by [reports-read-through-a-scope](reports-read-through-a-scope.md).

## Context

Two objects hold content that can prove something.

- A **document** (`DocumentContainer`, with one `ManagedDocument` per language and its `DocumentRevision` chain) is written or uploaded, reviewed, then published. Publishing a revision deprecates the previous one.
- An **evidence** (`Evidence` and its `EvidenceRevision` chain) is a file or a link filed as proof. Each revision can be validated, the evidence can expire, and a recurring task expects it: each occurrence files a new revision. Auditees and third-party respondents upload evidence and hold no document permission.

Documents link to policies, applied controls, task templates, processings and assets, as their documentation. None of these links counts in an audit, and a document cannot be linked to a requirement. A policy managed in Documents therefore proves nothing until someone uploads it again as an evidence or creates an evidence that points to its URL. The copy has its own revisions and goes stale when the policy is republished. The URL stays current, but it says nothing about publication and exports keep no trace of the version.

An applied control shows the problem most plainly. It has two lists side by side: its documents, which nothing reads, and its evidence, which audits read. A procedure attached to the first does not count, and has to be attached again to the second. A policy has a third place: its own document, the text of the policy, which does not count either.

Evidence is carried by fourteen kinds of object, among them requirement assessments, applied controls, audits, findings, security exceptions, tasks and contracts. It is read in many places, which do not follow the same links and share no common path.

| Reach | Read by |
|---|---|
| The requirement | The submission gate, the respondent's submission archive, and the evidence list and count of a requirement in workflow and derived-metric reads |
| The requirement, its controls and policies | Coverage, the "has evidence" flag of the audit tree, quality warnings such as "compliant but has no evidence attached", the evidence counts of the framework report, the audit export and the framework evidence archive |
| The requirement, its controls and its tasks | The auditor pre-read |
| The requirement, its controls and policies, its tasks, and the audit itself | The audit evidence list |

Audit mapping also carries the evidence links of a requirement over to the mapped one.

These reads do not agree on an evidence that holds nothing. The submission gate and the quality check count an evidence only when its latest revision holds a file or a link. Coverage and the "has evidence" flag count any evidence that is attached, even an empty one.

A second kind of proof beside evidence would have to be taught to each of these places, to each object that carries evidence, and to every one written later. This decision avoids that.

The code already has the pattern for an object that the system creates for another and keeps in step with it. Every user, team and entity has an actor, created with it and deleted with it.

## Decision

We will give each document one builtin evidence, created with it and maintained by the system. We will keep `Evidence` as the only object that audits, exports and the API read as proof. On applied controls and policies, we will merge the documents into the list of evidence, a policy's own document included. A policy will point to the one document that is its text.

### Vocabulary

- **Document:** any content the organisation manages, whatever its type (policy, procedure, record, minutes, report).
- **Evidence:** what supports a requirement, a control or another object.
- **A document's evidence:** the builtin evidence of a document. The interface shows it with the type Document.
- **Collected evidence:** every other evidence. The interface shows it with the type Collected.

In the API, `evidences` names evidence on every object that carries it. An applied control lists its documents under `control_documents`, and a document lists the applied controls and the policies it is attached to. These three stay as views of the evidence list (rule 7). In generic collections, documents are under `documents`. The pointer from an evidence to its document is named `document`, and so is the pointer from a policy to its text.

| | A document's evidence | Collected evidence |
|---|---|---|
| Created by | The system, with the document | A user, a respondent or a workflow |
| Content | The published document, opened through Documents. None while it is a draft | Its own file or link |
| Name | The document's | Its own |
| Revisions | One per publication | One per upload |
| Status | Draft until the first publication, then approved | Per revision: pending, approved, rejected |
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

    EVIDENCE               ||--o| DOCUMENT_CONTAINER     : "stands_for (new)"
    APPLIED_CONTROL        }o--o| DOCUMENT_CONTAINER     : "has_as_text (new)"
    EVIDENCE_REVISION      }o--o| DOCUMENT_REVISION      : "stands_for (new)"
    DOCUMENT_CONTAINER     |o--o{ MANAGED_DOCUMENT       : "has, one per language"
    MANAGED_DOCUMENT       ||--o{ DOCUMENT_REVISION      : has

    COMPLIANCE_ASSESSMENT {
        boolean is_locked
        json    field_visibility
    }
    APPLIED_CONTROL {
        string category "policy: the control is a policy"
    }
    EVIDENCE {
        string name "the document's, when it has one"
        string status "for a document: draft, then approved"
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
- **Bottom:** the document. Every document has exactly one evidence. The three links marked new are the only additions to the schema. The third one is used by policies only.
- **Removed:** the two stored links from documents, to applied controls and to policies. Both are now read from the evidence of the control or the policy (rule 7).

Other objects that carry evidence, and evidence attached to the audit itself, are not drawn. They are unchanged.

### 1. One evidence per document

- A document's evidence is created with the document, in the same transaction, as an actor is created with its user.
- Every document has exactly one evidence, and an evidence stands for at most one document.
- It lives in the document's domain and follows the document when it moves.
- It is deleted with its document.
- A data migration creates the evidence of every existing document. A published document gets one revision per language published at that time.

### 2. It follows the document

- **Name.** It shows the document's name and follows renames. It has no name of its own: the stored copy exists for search and sorting. It is exempt from the rule that evidence names are unique in a domain, and it is left out of that rule for other evidence. Where a document has no name, its evidence shows the document's reference.
- **Revisions.** Each publication, in any language, files one revision on the evidence. That revision points to the document revision just published. It holds no file and no link of its own. It is removed with the document revision it stands for, for instance when a language version is deleted, so the latest revision always stands for a published one.
- **Status.** It is Draft while the document has never been published. It becomes approved at the first publication, because the document was approved to be published, and stays so. The revision records the document's approver as its reviewer. It never enters the evidence review queue.
- **No expiry date.** Documents get no expiry date, and neither does their evidence.

### 3. It is builtin

An evidence that has a document is builtin. The existing protection of builtin objects applies to it.

- Its links to the objects it supports, its collections and its labels can be edited. Every other field is read-only: a write to one is ignored without an error, as on every builtin object.
- It cannot be deleted by hand, one by one or in a batch, and it cannot be moved to another domain.
- A batch action on it is refused whatever it changes, links and labels included, as for every builtin object. Lists do not offer it for selection.
- No revision can be added, replaced or removed by hand. Every upload path is refused: file, URL, batch upload, upload link, workflow, and promotion of an answer attachment.
- No review decision can be recorded on it.

Only four things write to it: the creation of its document, a publication, the removal of its document or of one of its language versions, and the data migration at upgrade.

### 4. Its content is the document

- A revision that points to a published document revision counts as having content. The test that already says whether a revision holds a file or a link learns this one rule, and the two places that repeat that test by hand call it instead.
- A draft's evidence has no revision, so it holds nothing.
- Opening a document's evidence leads to the document, in its published languages, under the permissions of Documents: full read or published-only read. The evidence's own file endpoints serve nothing for it.
- Exports and archives list it by name and add no file, as they do today for an evidence that holds no file. Naming the published version and adding its file are deferred.

### 5. Whatever reads evidence reads it as evidence

A document's evidence is an evidence. No reader tells the two types apart.

- **A draft proves nothing.** While its document has never been published, the evidence holds nothing. It does not satisfy the submission gate, it does not count in coverage, and the quality check reports that none of the evidence has left draft.
- **Coverage and the "has evidence" flag need content.** These two reads counted any attached evidence, even an empty one. They now use the test of the submission gate and the quality check: an evidence counts when its latest revision holds something. This holds for collected evidence too, so an evidence with no file and no link stops counting in coverage.
- **Presence.** Once published and linked to a requirement, it satisfies the submission gate of a requirement flagged `evidence_required`, whoever linked it. It sets the "has evidence" flag, counts in coverage and clears "no evidence" warnings, within the reach of each read.
- **Lists and counts.** It appears in every evidence list and adds to every evidence count, including the ones that workflows and derived metrics read.
- **Status and age.** Rules that look at status, expiry or age apply as written. Once published it is approved, it never expires, and its age is that of the last publication. The warning that the most recent evidence has not been updated for too long can therefore fire for a requirement whose latest proof is an old publication.
- **Direct and indirect** keep their meaning. Linked to a requirement it is direct evidence; linked to one of its controls it is indirect.
- **Every object that carries evidence accepts it**: findings, security exceptions, contracts and the others, with no change to them.
- **Control plan.** A recurring task expects proof filed at each occurrence. A document's evidence files revisions at publication only, so it does not mark an occurrence done. Nothing forbids selecting it there.

These reads say that proof exists. Whether it is relevant and sufficient, and the resulting compliance, remain the judgement of the assessor and of the reviewer of a submission.

### 6. Selecting it

- A document's evidence is selected with the existing "select an existing evidence" action, wherever that action exists. Pickers show its type and its status.
- The existing rule for links applies: the right to edit the object being edited, and the right to see the evidence. No document permission is needed to link the evidence of a published document, and linking it grants none.
- A draft's evidence can be selected by those who can read the draft (rule 8). It starts counting when the document is published.
- A user who can read published documents but cannot see evidence in the document's domain cannot select it.

### 7. One list on applied controls and policies

- An applied control no longer has a separate list of documents. A document is attached to a control by attaching its evidence, and it counts: direct evidence of the control, indirect evidence of the requirements the control answers. A policy is an applied control and follows the same rule.
- **A policy's text.** A policy points to the one document that is its text. The document can be of any type, and one document can be the text of several policies. The pointer is set from the policy: by choosing a document in the policy form, or by creating the document from the policy page. The Policy document block shows the document the policy points to.
- **The text counts as evidence.** Setting the pointer attaches the document's evidence to the policy, so the text counts as the policy's evidence once it is published. Changing or clearing the pointer detaches the evidence of the former text. Removing that evidence from the policy by hand does not change the text: it stops counting, and stays the text.
- Any other document attached to a policy is its evidence only, whatever its type. It appears in the policy's evidence list, never in the block.
- **Views kept in the API.** `control_documents` on an applied control, and a document's lists of applied controls and of policies, remain as views of the evidence list. Reading one returns the documents, or the controls, that an evidence links. Writing one attaches or detaches that evidence. The filter that finds the language versions of a policy's text remains too, and reads the pointer.
- The two links from documents, to applied controls and to policies, are no longer stored. At upgrade, every existing link becomes a link between the control or the policy and the document's evidence, drafts included. The former link to policies also sets each policy's text. Where it held several documents for one policy, the text is the first of type Policy, else the first one linked: the policy page showed any of them.
- **Not merged.** The documents of tasks, processings and assets are instructions and reference, and keep their fields.

### 8. Who sees it

A document's evidence is seen under the rules of any evidence, with one addition for drafts.

- **Drafts.** While its document has no published revision, the evidence is visible only to those who can read the draft, that is with full read on the document. Readers with published-only read, auditees, and anyone without a document permission do not see it. Where it is attached to an object they can read, it shows as a hidden item. The rule lives where rows are already hidden from respondents.
- **Published documents.** The evidence is visible to whoever can see evidence in the document's domain.
- **Auditees.** An auditee sees it under the rule that applies to any evidence: in a domain where they respond, while it is attached to no requirement, or to one of theirs. They can select the evidence of a published document on their own requirements, where the audit lets them edit the evidence field. It satisfies their submission gate like any evidence, and they can remove it again.
- **Seeing the evidence is not reading the document.** An auditee opens the document only with a document permission, which the auditee role does not carry. An administrator who wants auditees to read what they cite gives them published-only read through another role.
- **Third-party respondents** see evidence only inside their enclave. A document kept elsewhere has its evidence elsewhere, so they do not see it. A third-party role never holds a permission that the auditee role lacks.
- A respondent cannot edit or delete a document's evidence, since it is builtin.

### 9. Audit lock and the evidence-field setting

A document's evidence follows the rules of any evidence, on a locked audit and under the audit's setting for the evidence field. Locking does not freeze its revisions. Deleting a document removes its evidence, including from locked audits, as deleting an evidence does today. Both belong to the separate decision on historical integrity.

### Interface

- **Evidence list.** A type column and a type filter, Document or Collected. The Evidence menu label does not change.
- **Applied control page.** One Evidence list, with the type of each row. Its Documents tab becomes that list filtered on the type Document.
- **Page of a document's evidence.** Read-only, with a link to the document. Its revisions are the publications.
- **Pickers and panels** show the type and the status, so that a document's evidence can be told from an uploaded copy that has the same name, and a draft from a published document.
- **Add evidence** keeps its actions: upload a file, provide a URL, select an existing evidence.
- **Document page.** It links to the document's evidence, whose page lists the objects the document supports.
- **Policy page.** The Policy document block shows the policy's text as before, now the document the policy points to. The policy form chooses that document. The text also appears in the policy's evidence list, with the type Document. A policy has no separate list of documents, and the document form no longer selects policies, in a field of their own or among applied controls: a document reaches a policy as its text or as evidence, from the policy.
- **Feature flag.** Turning `document_management` off hides the link to the document. The evidence stays listed, linked and counted.

## Consequences

- **Effect at upgrade.** Three things happen without any user action:
  - each existing document gets its evidence, so the evidence list and evidence totals grow, for those who can see each one;
  - documents attached to applied controls and policies, a policy's own document included, become their evidence. Where they are published, indirect coverage can rise and "no evidence" warnings can clear;
  - evidence that holds nothing stops counting in coverage and in the "has evidence" flag, so these figures can drop.

  The submission gate does not move: it reads the requirement only, and nothing new is attached to a requirement.
- **Migration.** One schema migration adds the three pointers. One data migration creates the evidence of every existing document; a second one converts the links from documents to applied controls and to policies, and sets the text of each policy. A last schema migration removes the two stored links. They run on PostgreSQL and SQLite, and do not rely on model methods. Going back returns each policy's text to the former link with policies, and the other attached documents to the one with applied controls.
- **Existing API clients.** Existing fields keep their shape. `control_documents` on an applied control, and a document's applied controls and policies, accept the same writes; attaching a document to a control or a policy now also makes it count as evidence. Their values change in two cases. A policy's text now also appears among the documents attached to the policy. And a document's two lists are sorted by what the object is, whichever list it was written to: a policy appears among the document's policies, any other control among its applied controls. Evidence lists return documents' evidence too, so they hold more rows after the upgrade. A policy gains a `document` field, read and write: its text. An evidence gains three read-only fields: `document`, `type` (document or collected) and `builtin`. The evidence list gains a filter on `type`. An evidence revision gains a read-only pointer to its document revision, and a document a read-only `evidence` field. On a document's evidence, a write to a field other than its links and labels is ignored, as on every builtin object. Deletion, uploads, review decisions and batch actions are refused. Coverage figures change in value. The release notes state these changes.
- **Generic collections, breaking.** The key `documents`, which held evidence, becomes `evidences`. The key `document_containers` becomes `documents`. A client that still reads `documents` gets documents where it got evidence. A client that still writes evidence under `documents` is refused. A client that still writes `document_containers` is ignored without an error. The release notes state it.
- **Required:** a document's evidence is created with its document or by the upgrade migration, and by nothing else.
- **Required:** no check, count, list, export or visibility rule treats a document's evidence differently. A rule added to evidence later applies to it. The two exceptions are written here: the test for content (rule 4) and the visibility of drafts (rule 8).
- **Required:** the content of a document is never copied into an evidence, and never served through one.
- **Harder:** a policy uploaded earlier as an evidence now sits beside the document's evidence, under the same name. The type tells them apart. Retiring the copy is done by hand.
- **Unchanged:** evidence validation and expiry for collected evidence, the document publication lifecycle, the control plan, upload paths, respondent uploads and file storage.

### Acceptance criteria

| Scenario | Expected result |
|---|---|
| A document is created | Its evidence is created with it, in the document's domain, with status Draft and no revision |
| The creation of a document fails | No evidence is left behind |
| A document is published for the first time | One revision is filed on its evidence, pointing to the published revision, and the evidence becomes approved |
| A publication fails | No revision is left behind and the status does not change |
| A draft's evidence is linked to a requirement or a control | It does not satisfy the submission gate, does not count in coverage or the "has evidence" flag, and the quality check reports that none of the evidence has left draft |
| A new revision of the document is published | One revision is filed on its evidence; its links are untouched and no validation is asked |
| A second language is published | One more revision is filed; the document still has a single evidence |
| A language version is deleted while another is still published | The revisions that stood for it are removed; the evidence still has content |
| The document is renamed | Its evidence shows the new name |
| An evidence with the same name already exists in the domain | The document's evidence is created without error, and the other one can still be saved |
| The document has no name | Its evidence shows the document's reference |
| The document moves to another domain | Its evidence follows |
| The document is deleted | Its evidence is deleted with it, including where it was linked to a locked audit |
| A user changes the name, status, expiry date or domain of a document's evidence | The change is ignored and the values stay those of the document; in a batch it is refused |
| A user deletes a document's evidence, alone or in a batch | Refused |
| A file, a URL, a batch upload, an upload link, a workflow or a promoted answer attachment targets a document's evidence | Refused |
| A batch upload holds a file named like a document of the domain | The file becomes a collected evidence of its own; the document's evidence is left alone and the batch goes on |
| A review decision is sent on a revision of a document's evidence | Refused |
| The evidence of a published document is linked to a requirement that has no other evidence | The requirement is covered by direct evidence, its "has evidence" flag is set and its "no evidence" warning clears |
| It is linked to a control of a requirement that has no other evidence | The requirement is covered by indirect evidence and its "no evidence" warning clears; the submission gate does not move |
| It is linked to an `evidence_required` requirement assigned to a respondent | The respondent can submit without uploading, and sees it by name |
| The last publication is older than the staleness threshold and the requirement has no more recent evidence | The "not updated in over N days" warning fires |
| A document was published long before the upgrade | Its evidence carries the date of that publication, and the warning counts from it |
| It is attached to a task of a requirement and to nothing else | The auditor pre-read shows it as holding a file once it is published |
| A domain that holds documents is exported | The export leaves out the documents' evidence, as it leaves out the documents; an import brings no empty evidence in their name |
| It is linked to a finding, a security exception or a contract | Accepted, as any evidence |
| A workflow reads the `evidences` and `evidences_count` of a requirement that has one | Both include it |
| A collected evidence with no file and no link is the only evidence of a requirement | The requirement no longer counts as covered, and its "has evidence" flag is not set |
| A document is attached to an applied control through `control_documents` | Its evidence is attached to the control and appears in the control's evidence |
| `control_documents` is read on an applied control | It returns the documents whose evidence is attached to the control, for the documents the reader can read |
| A document's evidence is removed from an applied control | The document leaves `control_documents`, and the control leaves the document's applied controls |
| A document is created from the policy page | The policy points to it, its evidence is attached to the policy, and the Policy document block shows the document |
| The text of a policy is published | It counts as the policy's evidence, and as indirect evidence of the requirements the policy answers |
| A document is chosen as the text of a policy | The policy points to it, the block shows it, and its evidence is attached to the policy |
| Another document is chosen in its place | The policy points to the new one; the evidence of the former text is detached, the policy's other evidence stays |
| Two editors choose a different text for the same policy at the same time | The policy points to the later choice, and only that text stays attached as its evidence |
| An upload link is asked for a document's evidence | Refused at once; no link is issued |
| A second document is attached to a policy that has a text | The block keeps showing the text; both appear in the policy's evidence list |
| One document is chosen as the text of two policies | Both blocks show it, and once published it counts as evidence of both |
| The text of a policy is deleted | The policy has no text, and loses that evidence |
| A user who cannot see a document chooses it as the text of a policy | Refused; one already in place stays through their other edits, and its name is hidden from them |
| A member of a domain chooses a published document of Global as the text of a policy of their domain | Accepted: the baseline role lets every member read it once published. A draft of Global is refused |
| A user who reads a document as published-only opens a policy or an evidence that points to it | The document is named and linked; one that is still a draft stays hidden |
| Two policies are merged and only the merged one has a text | The survivor takes it. Where the survivor has its own, or the merged ones disagree, no pointer moves and the texts stay as evidence |
| Document management is switched off while the policy editor stays on | The policy form and page no longer show the document field; the Policy document block stays |
| A policy had its own document before the upgrade | The block shows the same document, and its evidence is attached to the policy |
| A policy had several documents linked before the upgrade | Its text is the first of type Policy, else the first one linked; all of them are attached as its evidence |
| A user who can see it and may edit the target selects it | It is linked; no document permission is checked |
| A user who can read a draft selects its evidence on a control | It is linked, shows as Draft, and counts once the document is published |
| A user with published-only read lists evidence in a domain that has drafts | The evidence of drafts does not appear |
| A draft's evidence is attached to a control that such a user can read | The user sees a hidden item, not its name |
| A user with published-only read of documents and no right to see evidence in that domain looks for the evidence of a published document | It is not offered |
| A user who can see it but has no document permission opens it | The user sees its name, type and publication dates; the document itself is refused |
| An auditee lists evidence in a domain where they respond | The evidence of a published document appears under the rule of any evidence: attached to no requirement, or to one of theirs. The evidence of a draft does not appear |
| An auditee selects the evidence of a published document on one of their requirements, where the audit lets them edit the evidence field | Accepted; it satisfies their submission gate |
| An auditee without a document permission opens it | The auditee sees its name, type and publication dates; the document itself is refused |
| An auditee removes it from their own requirement, where the audit lets them edit the evidence field | Accepted, as for any evidence |
| A third-party respondent lists evidence in their enclave | No evidence of a document kept outside the enclave appears |
| An audit export or an evidence archive covers a requirement that has one | It is listed by name; no file is added |
| `document_management` is off | The evidence stays listed, linked and counted; the link to the document is hidden |
| A published document was attached to an applied control before the upgrade | Its evidence is attached to the control, and counts as indirect evidence of the control's requirements |
| A draft was attached to an applied control before the upgrade | Its evidence is attached to the control, and counts for nothing until the document is published |
| An existing installation is upgraded | Each document has one evidence; a published one has one revision per published language |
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

**Conclusion: the decision adds no way to read a document.** It adds one row per document. For a published document, that row shows the name, the type and the publication dates to whoever can see evidence in the document's domain. For a draft, it shows nothing to anyone who could not already read the draft. The content keeps a single door, and that door checks document permissions.

### Why a document's evidence does not expose the document

1. **The content has one door.** A document's evidence holds no file, no link and no copy. Its own file endpoints have nothing to serve. Opening it goes through the endpoints of Documents, which check full or published-only read on the document itself.
2. **A draft shows nothing new and counts for nothing.** Its evidence has no revision. It is visible only to those with full read on the document, and published-only read stays published-only. No revision is ever filed for a document revision that is not published.
3. **Nobody writes to it by hand.** It is builtin: read-only apart from its links and labels, not deletable, not movable. Every upload path and the review decision are refused. The protection is the one builtin objects already have.
4. **It is created with its document, and a revision with a publication.** Each happens in one transaction. A failure leaves less evidence, never more.
5. **Linking follows the existing rule.** The right to edit the object being edited, and the right to see the evidence. Linking grants nothing on the document.
6. **Respondents gain no access to documents.** They hold no document permission. An auditee sees the evidence of a published document as any evidence of the domain, by name, and cannot open the document. A third-party respondent sees only their enclave.
7. **A view cannot show more than its list.** The views kept in the API return documents and controls from the evidence list, and only those the reader can read.
8. **A policy's text follows the linking rule.** Choosing it takes the right to edit the policy and to read the document, in full or once published. The pointer shows a reader nothing of a document they cannot read, and grants nothing on it. The same reading decides whether an evidence names its document.

The acceptance criteria above become API tests when the decision is implemented. The canary test of [reports-read-through-a-scope](reports-read-through-a-scope.md) will cover exports once that decision is implemented.

### Remaining risks, accepted as low

- **The name of a published document is visible without a document permission.** Whoever can see evidence in the document's domain sees the name, the type and the publication dates. This includes the auditees of that domain, who already see every evidence there that is attached to no requirement, with its file. The content stays closed. An uploaded copy named after the policy discloses the same today, and its file with it.
- **Hiding a draft's evidence rests on one rule.** If that rule failed, the name of a draft would show to evidence readers of its domain. Its content would stay closed. The rule sits with the one that hides rows from respondents, and has its own tests.
- **Attaching a document to a control or a policy now claims proof.** Whoever may edit one can raise the indirect coverage of its requirements by attaching a published document, as they can today with any evidence. The assessor still judges the proof.
- **An auditee can back their own requirement with any published document of the domain.** It satisfies their submission gate whether or not the document is relevant. They can already do so with any unattached evidence, and the reviewer of the submission can request changes.
- **Evidence can be attached by someone who cannot edit the audit.** A user who may edit evidence in the document's domain and can view a requirement can link them from the evidence side. On a requirement this satisfies the submission gate; on a control it adds to indirect coverage. Any evidence allows this today. The reviewer of the submission can still request changes, and the assessor still judges the proof.
- **A document can be published by its author alone.** Where a document names no reviewer, whoever may edit it can also approve and publish it. Collected evidence already counts at upload, before any validation, so a document's evidence is not the weaker of the two.
- **The five known behaviours of evidence apply to it.** Counts can include it for a viewer who cannot see it, and an export can list its name. None of them serves its content.
- **A locked audit follows the latest publication.** A document republished after the lock shows its new version in the audit. Each publication keeps its revision, and the separate decision on historical integrity covers this.
- **Deleting a document removes proof from finished audits.** Deleting an evidence does the same today.

### What would change this assessment

- Serving the content of a document through an evidence endpoint, or copying its file into the evidence.
- Letting users edit a document's evidence beyond its links and labels.
- Showing a draft's evidence to someone who cannot read the draft, or filing a revision for a document revision that is not published.
- Keeping a document's evidence in another domain than its document, which would show it to other readers.
- Giving the auditee or third-party respondent role a document permission.

Each of these reopens the question and requires a new decision.
