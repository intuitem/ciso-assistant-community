# Domain export/import

Pro users (eg. consultants) can export a full domain with its affiliated objects, and anyone, on Pro or Community, can import it into another instance. It is how a consultant hands a client the work done for them, or how a domain moves between instances.

## Export a domain

Open the domain, click **Export**, choose whether to include the assigned users (see below), and click **Export** again. The download is a ZIP holding the domain's data and the files of its evidences.

<figure><img src="../.gitbook/assets/image (1) (2) (1).png" alt=""><figcaption></figcaption></figure>

The export takes the domain and its sub-domains, flattened into one, with everything that lives in them:

- **Governance and risk** — perimeters, campaigns, risk assessments and their scenarios, risk acceptances, security exceptions, EBIOS RM studies with all their workshop objects, and the risk matrices they use.
- **Compliance** — audits with their requirement assessments, answers and assignments (who answers which requirements, and where each round stands), the frameworks they follow, findings binders and findings.
- **Operations** — assets, applied controls, reference controls, threats and techniques, vulnerabilities, incidents, task definitions and occurrences with their commitment history, evidences with their revisions.
- **Third parties** — entities, solutions and their subcontractors, contracts, representatives, entity assessments with the questionnaire audits and quick form responses behind them, and the third-party workspaces those audits live in.
- **Libraries** — the loaded libraries the objects come from.

Every kind of object needs your permission to view it: if you can't view one of them in the domain, the export is refused.

### Assigned users

User accounts and teams are never exported. The objects can only name who they are assigned to (owners, authors, reviewers, approvers, assignees, representatives...).

**Include assigned users** decides whether they name user accounts. It is off by default:

- **Off** — no user account is named. After the import, assign the users again by hand. Use it to share a domain.
- **On** — each user is named by email address, so the import can find them again. Use it to move a domain between instances. **The ZIP then contains the email addresses of these users**: handle it accordingly.

Teams, by name, and third parties are exported either way, as are the contacts of the third parties, with their name, email address and phone number. The option does not touch what is written in text fields or in evidence files.

An assignee you are not allowed to see in the app is left out of the export, as the app hides it from you. The export file records how many were left out. Exporting with an account that can see every user and team, with the option on, keeps them all.

## Import a domain

<figure><img src="../.gitbook/assets/image (1) (2) (1) (1).png" alt=""><figcaption></figcaption></figure>

On the domains list, click **Import domain**, give the new domain a name, and pick the exported file (JSON or ZIP). Two options:

- **Load missing libraries** — load the libraries the export relies on when they aren't loaded on this instance yet.
- **Create missing asset classes** — create the asset classes the exported assets use when this instance doesn't have them. They join the global catalogue, visible to every user.

The import always creates a new domain. When an imported object's name clashes with an existing one, a unique suffix is appended to the clashing name; if the clash can't be solved that way, the import fails with an error.

### Who objects are assigned to

The import never creates an account or a team. It links each object to what already exists on this instance:

- **Users** — by email address. When none matches exactly, an address differing only in upper/lower case is accepted, if exactly one account has it.
- **Teams** — by name, among the teams of the global folder only, and only if the name is unique there. A team that belongs to another domain is never used.
- **Third parties** — to the entities imported with the domain. Your main entity stays the one of this instance.

Some assignments are refused, as the app would refuse them:

- A risk acceptance's approver must be allowed to approve risk acceptances in the new domain. Permissions granted on the source domain do not travel, so only approvers whose permission covers the new domain (for example one granted on the global folder) are kept.
- An internal account is never linked as a third party's contact or as an entity assessment's representative.

When the file was exported without its assigned users, a message says so at the end of the import. Teams and third parties are still matched.

Whoever is not found, or is refused, is dropped from the object. At the end of the import, a warning lists them (the first ten, then how many more), and stays until you close it: reassign their objects by hand. A commitment whose accountable people were all dropped goes back to negotiation, since nobody left could close it.

### Third-party questionnaires

The third-party workspaces and their questionnaires come back with their assignments. Representatives found on this instance get access to their workspace again, and see only the requirements assigned to them; a submitted or closed round stays locked.

When the file was exported without its assigned users, the assignments keep their requirements and status, but nobody holds them and no third party has access: set the representatives of the entity assessment again. A round that was submitted or closed must be reopened before they can edit it.

Exports made before assignments were included have none: each representative found is then assigned the whole questionnaire, as when it is first sent.
