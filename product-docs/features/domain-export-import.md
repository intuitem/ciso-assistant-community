# Domain export/import

Pro users (eg. consultants) can export a full domain with its affiliated objects, and anyone, on Pro or Community, can import it into another instance. It is how a consultant hands a client the work done for them, or how a domain moves between instances.

## Export a domain

Open the domain, click **Export**, choose whether to include the assignments and commitments (see below), and click **Export** again. The download is a ZIP holding the domain's data and the files of its evidences.

<figure><img src="../.gitbook/assets/image (1) (2) (1).png" alt=""><figcaption></figcaption></figure>

The export takes the domain and its sub-domains, flattened into one, with everything that lives in them:

- **Governance and risk** — perimeters, campaigns, risk assessments and their scenarios, risk acceptances, security exceptions, EBIOS RM studies with all their workshop objects, and the risk matrices they use.
- **Compliance** — audits with their requirement assessments and answers, the frameworks they follow, findings binders and findings.
- **Operations** — assets, applied controls, reference controls, threats and techniques, vulnerabilities, incidents, task definitions and occurrences, evidences with their revisions.
- **Third parties** — entities, solutions and their subcontractors, contracts, representatives, entity assessments with the questionnaire audits and quick form responses behind them, and the third-party workspaces those audits live in.
- **Libraries** — the loaded libraries the objects come from.

Every kind of object needs your permission to view it: if you can't view one of them in the domain, the export is refused.

The export follows links to other domains, such as an applied control shared by several domains. Linked objects that you can't view are left out, along with what can't exist without them (the assessment of an entity you can't view, for example). A warning tells you how many were left out after the export, and again when the file is imported. To move a domain in full, export it with an account that can view everything linked to it. Frameworks, risk matrices and quick forms used by the exported objects are always included, and so is the main entity when an EBIOS RM study refers to it.

### Assignments and commitments

**Include assignments and commitments** decides whether the export also says who does what. It is off by default:

- **Off** — the file holds the objects only: nobody is assigned to them, and they come without commitment history or audit assignments. Use it to share a domain.
- **On** — the objects name who they are assigned to (owners, authors, reviewers, approvers, assignees, representatives...): a user by email address, a team by name, a third party by its entity. The commitment history of tasks and applied controls travels too, as do the audit assignments (who answers which requirements, and where each round stands). Use it to move a domain between instances. **The ZIP then contains the email addresses of these users**: handle it accordingly.

User accounts and teams themselves are never exported. The contacts of third parties are, either way, with their name, email address and phone number.

With the option on, you also need the permission to view commitments and audit assignments. An assignee you are not allowed to see in the app is left out of the export, as the app hides it from you. The export file records how many were left out. Exporting with an account that can see every user and team keeps them all.

## Import a domain

<figure><img src="../.gitbook/assets/image (1) (2) (1) (1).png" alt=""><figcaption></figcaption></figure>

On the domains list, click **Import domain**, give the new domain a name, and pick the exported file (JSON or ZIP). Two options:

- **Load missing libraries** — load the libraries the export relies on when they aren't loaded on this instance yet.
- **Create missing asset classes** — create the asset classes the exported assets use when this instance doesn't have them. They join the global catalogue, visible to every user.

The import always creates a new domain. When an imported object's name clashes with an existing one, a unique suffix is appended to the clashing name; if the clash can't be solved that way, the import fails with an error.

### Who objects are assigned to

This applies to a file exported with its assignments and commitments. The import never creates an account or a team. It links each object to what already exists on this instance:

- **Users** — by email address. When none matches exactly, an address differing only in upper/lower case is accepted, if exactly one account has it.
- **Teams** — by name, among the teams of the global folder only, and only if the name is unique there. A team that belongs to another domain is never used.
- **Third parties** — to the entities imported with the domain. Your main entity stays the one of this instance.

Some assignments are refused, as the app would refuse them:

- A risk acceptance's approver must be allowed to approve risk acceptances in the new domain. Permissions granted on the source domain do not travel, so only approvers whose permission covers the new domain (for example one granted on the global folder) are kept.
- An internal account is never linked as a third party's contact or as an entity assessment's representative.

Whoever is not found, or is refused, is dropped from the object. At the end of the import, a warning lists them (the first ten, then how many more), and stays until you close it: reassign their objects by hand. A commitment whose accountable people were all dropped goes back to negotiation, since nobody left could close it.

### Third-party questionnaires

The third-party workspaces and their questionnaires always come back.

From a file exported with its assignments, they come back with them: representatives found on this instance get access to their workspace again, and see only the requirements assigned to them; a submitted or closed round stays locked.

Otherwise nobody has access to them: set the representatives up again before sending the questionnaires.
