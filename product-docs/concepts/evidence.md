# Evidence

**Evidence** is anything that substantiates a claim in CISO Assistant — that a control has been implemented, that a requirement is met, or that a process is being followed as described.

Evidence is the connective tissue between what the audit asks and what the organisation actually does.

## Mental model

```mermaid
graph LR
  AC[Applied control] -->|evidenced by| EV[Evidence]
  RA[Requirement assessment] -->|evidenced by| EV
  F[Finding] -->|evidenced by| EV
  EV -->|comprises| EVR[Evidence revision]
  EVR -.->|produced by| TN[Task occurrence]
  D[Document] -->|has its own| EV
```

Evidence is the shared substantiation surface — the same record can back an applied control, a requirement assessment, and a finding at the same time, which is why a single proof can satisfy many frameworks at once. Each evidence comprises a chain of revisions; the latest revision holds the current attachment (with its SHA-256 hash) or external link. When a recurring task produces evidence, the corresponding task occurrence is recorded on the revision so the audit trail goes both ways.

| User-facing | Internal | Notes |
|---|---|---|
| Evidence | `Evidence` | Logical record (stable identity) |
| Evidence revision | `EvidenceRevision` | Versioned payload (file or link) |
| Task occurrence | `TaskNode` | Optional producer back-link |

## What counts as evidence

- An uploaded file — PDF, screenshot, configuration export, signed approval, exported policy.
- A link to an external system — a Jira ticket, a Confluence page, a Git commit, a monitoring dashboard, a signed agreement.
- A free-form description, when the proof is the assertion itself (rare but allowed).
- A [document](documents.md) managed in CISO Assistant — a policy, a procedure, a record. Each document has its own evidence, so it counts without uploading a copy. See [Evidence of a document](#evidence-of-a-document).

An evidence counts once it holds something: a file, a link, or a published document. An evidence with no file and no link, whether a description alone or the evidence of a draft, adds nothing to the evidence coverage of an audit and does not satisfy a requirement that [requires an evidence](../features/assignments.md#requirements-that-require-an-evidence).

## Types

Every evidence has a **Type**:

- **Collected** — an evidence you create and fill yourself, with a file, a link or a description.
- **Document** — the evidence of a document. It is created with the document and follows it.

The **Evidences** list shows the type in a column and filters on it. Wherever you pick an existing evidence, each name is followed by its type and its status, so the evidence of a published policy (_Document · Approved_) can be told from an uploaded copy that has the same name (_Collected · Draft_).

<figure><img src="../.gitbook/assets/evidences-list.png" alt=""><figcaption><p>The Evidences list. The Type column reads Document for the evidence of a document and Collected for the others; a document's evidence can be opened, not edited or deleted</p></figcaption></figure>

## What evidence attaches to

Evidence attaches to two places:

- **Applied controls** — proof that the control is in place and working.
- **Requirement assessments** — proof that a specific compliance requirement is met.

Because the same applied control can satisfy many requirements across many frameworks, a single piece of evidence often substantiates compliance against several requirements at once — without duplication.

## Lifecycle

Evidence isn't attached once and forgotten. Each piece carries metadata — description, timestamp, expiry, assignee — and a status. Auditors regularly refresh evidence: a yearly penetration-test report needs to be re-uploaded each year; an exported configuration needs to be re-pulled after each significant change.

## Evidence of a document

Each [document](documents.md) has one evidence, created with it. It carries the document's name and stays in the document's domain.

- **It is filled by publication.** While the document is a draft, its evidence is empty, with the status **Draft**. Each publication adds a revision to it and sets it to **Approved**.
- **It is attached like any evidence**, to applied controls, policies, requirements, findings and the other objects that take evidence. A draft's evidence can be attached ahead of time; it starts counting when the document is published.
- **It is read-only.** Its name, status and content follow the document: it takes no file, no link and no review decision, and it cannot be edited or deleted by hand. What you decide is where it is attached. Deleting the document removes it.
- **It does not open the document.** Its page links to the document, and reading the document still needs a permission on documents. Without one, a reader sees the name, the type and the publication dates.
- **A draft stays private.** The evidence of a document that has never been published is visible only to those who can read drafts in its domain.

## Revisions

Each piece of evidence keeps a versioned history through **evidence revisions**. Replacing an attachment doesn't overwrite the previous file — it creates a new revision under the same evidence object. Every revision carries:

- A monotonically increasing **version number**.
- The **attachment** (file) or **link** for this revision.
- An **SHA-256 hash** of the attachment, computed automatically and used for integrity checks.
- An **observation** field for notes about what changed.
- An optional link to the **task occurrence** that produced it — when an evidence file is generated by completing a recurring task, the task occurrence is recorded on the revision so the audit trail goes both ways.

The current attachment shown on the evidence page is always the latest revision; older revisions remain accessible for audit. This matters when an assessor asks "what proof did you have on date X?" — the historical revision is still there.

For the evidence of a document, the revisions are the document's publications: one per published revision, pointing to it instead of holding a file.

## Review

Each revision carries a **Review status**: _Pending_ when uploaded, then **Approved** or **Rejected**, with **Reviewed by**, **Reviewed at** and a **Review comment**. A new revision starts pending again, so the decision always applies to the file it was made on.

**Review evidences** opens the review queue, one evidence at a time with its file or link previewed next to the decision:

- From the **Evidences** list (the clipboard icon), the queue takes the list's current filters and search.
- From an audit page, under the audit's actions, it is scoped to that audit: evidences attached to it directly and through its requirements, controls and tasks.

The queue has four tabs: **To review**, **Approved**, **Rejected** and **All**. For each evidence it shows when it expires (**Expires soon**), the requirements it supports (**Requirements (…)**, with **Open requirement**), and its **History**. When a file is identical to an earlier version, the queue says so (_Same file as v…, approved by …_), and otherwise flags it as **Changed since v…**, so re-uploads of unchanged documents are quick to clear.

- **Approve** or **Reject**. A rejection asks **Why is it rejected?**, with quick reasons (**Out of date**, **Wrong scope**, **Incomplete**, **Illegible**, **Not the expected document**) and a comment the owner will see.
- Keyboard: `j` / `k` or the arrow keys to move, `a` to approve, `r` to reject, `Ctrl`/`⌘` + `Z` to undo your last decision.
- If a newer version is uploaded while you look at an older one, the decision is refused and the latest version is shown, so an approval never lands on a file you didn't see.

Reviewing needs permission to change the evidence. With **Four-eyes review of evidences** on in the [general settings](../configuration/settings/general.md#behaviour), the person who uploaded a file cannot decide on it.

The evidence of a document never waits for a review here. The document's own approval workflow decides, and each publication is recorded as approved.

## Related

- [Applied controls](applied-controls.md)
- [Audits](audits.md)
- [Documents](documents.md)
- [Tasks](tasks.md)
- [Evidence preview](../features/evidence-preview.md)
- [Vocabulary → Evidence](../introduction/vocabulary.md)
- [Security exceptions](security-exceptions.md)
