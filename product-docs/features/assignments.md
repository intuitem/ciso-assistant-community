---
description: Overview of the requirements dispatch mode
---

# Assignments / respondent mode

This feature is intended for organisations who wish to rely on a single audit where multiple users or teams will collaborate by responding to their specific sections (one or multiple requirements).

The feature flag can be enabled from Extra/Settings/Feature flags:

<figure><img src="../.gitbook/assets/image (80).png" alt=""><figcaption></figcaption></figure>

Once the feature flag is enabled, the design is as follows:

- an analyst (or higher role) starts an audit
- through the assignment management, we assign a group of requirements to one or multiple users or teams
- the assignments can be made to a user or a team, over one or multiple requirements\
  \
  ![](<../.gitbook/assets/image (1).png>)

<figure><img src="../.gitbook/assets/image (2) (1).png" alt=""><figcaption></figcaption></figure>

- the assignees need just the `respondent` role on the domain to interact with their assigned sections, and they can do that directly from the respondent view

<figure><img src="../.gitbook/assets/image (1) (1).png" alt=""><figcaption></figcaption></figure>

- when `respondent` users sign it, they get automatically redirected to the dedicated page. Users can find it later on the side nav bar

<figure><img src="../.gitbook/assets/image (3) (1).png" alt=""><figcaption></figcaption></figure>

- Users will see their assigned sections of all the audits organised by domains and they can interact with it by answering the compliance status, attaching applied controls or evidences directly.
- Keep in mind that `respondent` can create, pick or update applied controls or evidences of the domains, to encourage reusability.

<figure><img src="../.gitbook/assets/image (79).png" alt=""><figcaption></figcaption></figure>

### Workflow

The intereaction between the auditor and respondents follows these steps:\
<br>

<figure><img src="../.gitbook/assets/image (1) (2).png" alt=""><figcaption></figcaption></figure>

The default state is `draft` and you can set them and send feedbacks individually:\
&#x20;&#x20;

<figure><img src="../.gitbook/assets/image (2).png" alt=""><figcaption></figcaption></figure>

An assignment moves through the following states:

- `draft`: being prepared. Actors and requirements can be edited, and the assignment can be deleted.
- `in_progress`: launched, the respondent is working on it.
- `submitted`: the respondent has handed the work back for review.
- `changes_requested`: the reviewer asked for corrections, the respondent is expected to resubmit.
- `closed`: reviewed and accepted.

Once an assignment leaves `draft`, its scope (assigned actors and requirements) is locked, so the agreement between the auditor and the respondent stays consistent while work is ongoing. Edit and delete are therefore only available in `draft`. Dynamic frameworks are the one exception, described below.

To change a locked assignment, a reviewer reopens it back to `draft` from any other state, which unlocks editing and reassignment. Respondents are notified by email of a reopening only when it comes from `in_progress` or `changes_requested`, the states where they were actively working; reopening a `submitted` or `closed` assignment stays silent.

### Answering a questionnaire

Answers are saved as the respondent works, and the top of the page shows **Saved at** with the time. If the connection drops, the page stays open, shows what is not saved yet and tries again automatically. If the questionnaire was submitted or closed in the meantime, a refused choice goes back to the stored answer, and refused text stays on screen so it can be copied.

A questionnaire opens where work is needed: on the first flagged requirement when changes were requested, otherwise on the first required question without an answer. The table of contents shows how many questions are answered, and a check mark once nothing required is missing. The counter at the top goes to the next missing item. The search box above the table of contents finds a requirement by its title, its description or the text of its questions.

**Review and submit** shows every answer on one page, with what is missing first:

- a required question without an answer is a warning, and the questionnaire can still be submitted;
- a missing required evidence, or an answer that is not saved, blocks the submission.

After the submission, the page shows who submitted the answers and when. The answers stay readable.

From that page, a third-party respondent can keep a record of what they sent, once all their assignments on the audit are submitted or closed:

- **Attestation to countersign**: a PDF with their answers, the submission date and a signature block;
- **Download my answers (ZIP)**: the same PDF, the files attached as evidence in their latest version, and `evidences.txt`, which gives the file or the link of each evidence.

Both follow the audit's field visibility for respondents: a verdict hidden from them is not in their copy. They show the questionnaire as it is at the time of the download, so a record meant as proof should be downloaded right after the submission.

### Requirements that require an evidence

Evidence attached to a requirement is optional by default. A framework can mark a requirement with `evidence_required`, and that requirement then cannot be handed back empty: submitting an assignment is refused while it carries no evidence holding a file, a link or a published [document](../concepts/documents.md#documents-as-evidence), and the refusal names the requirements that are missing one. An evidence record left empty does not count.

This is set per requirement by whoever authors the framework, in the [library builder](../configuration/authoring/library-builder.md#require-an-evidence) or in the [Excel source](../configuration/libraries/library-objects/framework.md). It is separate from `importance`, which states how much a requirement matters, and from `typical_evidence`, which describes what to attach without making it compulsory.

Respondents see the obligation while they work, not only when they submit: the requirement carries an **Evidence required** badge that turns into **Evidence provided** once a file, a link or a published document is attached, its table of contents entry shows amber where it would otherwise carry a check mark, and **Review and submit** lists the requirements still missing one.

The check only covers requirements that are actually part of the questionnaire. A requirement hidden by a visibility condition never blocks a submission. The rule is enforced by the API, so it applies the same way to an integration posting the transition directly.

Existing frameworks are unaffected: nothing requires an evidence until a framework says so.

### Assignments on a dynamic framework

Some frameworks are dynamic: a choice in a question selects an implementation group, which decides which requirements the audit actually covers. On those, answering a question can select a new implementation group and bring requirements into the audit that were not visible when the assignment was built. Those requirements are added automatically to the assignment holding the question that revealed them, so the respondent actually gets the follow-up questions their own answer triggered.

This is the only case where an assignment's scope changes outside `draft`, and it stays narrow:

- only requirements that were genuinely hidden before are added, never one the auditor saw and chose to leave out;
- a `submitted` or `closed` assignment is never touched, in either direction, and keeps the scope it was reviewed on;
- if the revealing question belongs to no assignment, nothing is added and the auditor dispatches the new requirements manually.

The reverse applies too: changing an answer so an implementation group is deselected removes the requirements that left the scope from their assignment. A requirement that comes back later is routed again by the same rule, so it may land on a different assignment than the one it had.

### Reviewing item by item

The assignment status says where the round as a whole stands. Underneath it, each requirement carries its own **review state**, so a reviewer can be specific about what needs work instead of bouncing the whole assignment back with a note.

Reading the respondent's answers, a reviewer has two buttons on every requirement:

- **Flag for changes** — flags this item. The respondent sees the request on the item, with the reviewer's latest comment when comments are on.
- the check button (**Mark as accepted**) — records that this one is settled.

An item is therefore in one of four states: unreviewed, `changes_requested`, `resubmitted`, or `accepted`. The flags then follow the assignment's own transitions:

- When the respondent hands back a `changes_requested` assignment, everything flagged becomes **Resubmitted** — it's been answered and is waiting for another look.
- When the reviewer closes a `submitted` assignment, everything resubmitted becomes **Accepted**.
- Every other transition leaves the flags alone. Reopening an assignment does not clear them: an accepted item records a verdict that was actually given, and re-flagging it is the reviewer's call, not a side effect.

Sending an assignment back opens a dialog that says how many items are currently flagged, with a link to them — or tells you that none are, and that the respondent will only get the note you write. Flagging the items first is what turns "please fix this" into something actionable.

Progress through the review is shown as a **Review progress** bar alongside completion, and the flagged count is surfaced on the [campaign](campaigns.md) dashboard so a reviewer can see across a whole round which questionnaires are waiting on rework.

For review, if the auditors don't have the permissions to update the requirements compliance result, which will be the general case to keep consistent inputs from the respondent side, they can interact with comments on each one:\
<br>

<figure><img src="../.gitbook/assets/image (3).png" alt=""><figcaption></figcaption></figure>
