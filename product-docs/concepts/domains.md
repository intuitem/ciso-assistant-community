# Domains

A **domain** is a top-level container in CISO Assistant. It represents an organisational scope — a business unit, a subsidiary, or any boundary you want to manage access and reporting around.

Domains are the platform's primary mechanism for **access control** and **reporting boundaries**: a user's roles are granted _on a domain_, and most reports, dashboards, and audit roll-ups can be filtered by domain.

<figure><img src="../.gitbook/assets/domains-list.png" alt=""><figcaption><p>The domain list — the Parent domain column is what makes the hierarchy visible</p></figcaption></figure>

## Building a hierarchy

A domain can have a **parent domain** (`parent_folder` internally) — that's how you build a tree of sub-domains beneath a top-level one. The hierarchy lets you mirror the shape of your organisation in the platform: a "Group" domain on top, "Region" or "Subsidiary" domains beneath, "Business unit" or "Programme" domains beneath those, and so on.

When a parent-child relationship is in place, two things follow:

- **Permissions can flow downward.** A user with a role on a parent domain can be configured to see and act on objects in its sub-domains, without re-assigning them at every level.
- **Reporting can roll up.** Dashboards and analytics aggregate across a domain _and_ its descendants, so leadership-level views work the same way the org chart does.

{% hint style="info" %}
**Sub-domains are an Enterprise (PRO) feature.** The community edition ships with a flat structure — every domain you create sits directly at the root. The **Parent domain** field on the domain form is only exposed in the Enterprise edition, where you can nest domains to whatever depth you need to mirror your organisation.
{% endhint %}

The root is reserved for global, cross-organisation objects (built-in catalogues, the global library) — your own domains always live one level under it, even when no other hierarchy is in place.

## Browsing the hierarchy

The domain list has a **List / Tree** switch. The tree shows each domain under its parent, with a search box, the number of objects you can see in each domain and how many more sit below it. The count covers perimeters, assets, applied controls (policies included), evidences, audits, risk assessments, risk scenarios, findings binders and entities; other object types are not counted. The chosen view is remembered in your browser.

A parent domain you cannot read is shown greyed, by name only, so the domains you can read stay in their place.

A domain's own page lists its direct sub-domains in the **Domains** tab. Tick **Include sub-domains** to make every object tab list the objects of the whole sub-tree instead of the domain alone; a **Domain** column then tells where each object lives. The **Users** tab is not affected.

## IAM groups — created when a role is first given

People get access to a domain through its **IAM groups**: one user group per role (_Subsidiary - Analyst_, _Subsidiary - Reader_…). A domain does not need all of them, so a group is created the first time its role is given on the domain:

- in a form that picks user groups (a user, a team, an IdP group, the SSO default groups), click **Add or change groups**. Pick the domain in the tree or with the search, then tick the roles to give on it. The field lists the chosen groups by name (_Subsidiary - Analyst_), and a group that does not exist yet is created when its role is ticked;
- on the domain's own page, pick a role and click **Add members**.

The **User groups** list itself shows only the groups that exist.

A domain nobody was given a role on has no group at all: it is a plain **organisational container**, a folder in the tree that groups related work. Access to its objects comes from the roles given on its parent domains. It becomes an IAM boundary the day someone is given a role on it, with nothing to configure.

The **Force creation of IAM groups** checkbox on the domain form changes this for one domain:

- **Off** _(default for new domains)_ — groups are created on first use, as described above.
- **On** — every role gets its group on the domain right away, and each new custom role adds one. Use it when a script or an integration expects all the groups of a domain to exist.

You can flip it at any time. Turning it on creates the missing groups. Turning it off removes the groups nothing uses and keeps the others.

### Cleaning unused groups

On the **User groups** list, **Clean unused groups** removes the domain groups that nothing uses, on the domains you manage. It first tells you how many groups it will remove. A group is kept when it has a member, when a team or an IdP group uses it, when a portal or a quick form names it as its audience, when the SSO settings list it as a default group, or when an administrator gave it more than its original role assignment. Global groups and third-party workspace groups are never touched.

Where it removes groups from a domain that has **Force creation of IAM groups** on, it also switches that setting off, otherwise the groups would be created again at the next restart. A removed group is created again the next time its role is given, with a new identifier.

## Restructuring the tree

The hierarchy is **not frozen at creation**. Editing a domain lets you change its **Parent domain** (PRO), which moves the whole sub-tree — the domain itself and every domain beneath it — under the new parent. Use this to:

- Reorganise as your business changes (a programme becomes a subsidiary, two business units merge).
- Promote a sub-domain to top-level by setting its parent back to the root.
- Re-parent for IAM reasons (giving a parent role-holder access to a sub-tree that wasn't previously under them).

The platform prevents cycles — you can't move a domain under one of its own descendants — but everything else is reachable.

## Objects move between domains

Almost every operational object in CISO Assistant is bound to a domain: assessments and audits, applied controls, evidences, risk scenarios, assets, tasks, policies, findings, incidents, exceptions, contracts, entities, and so on. The domain a record lives in is what drives who can see it and how it rolls up in reports.

Because reorganisations happen, the domain assignment is **not permanent**:

- **One at a time** — edit any object and pick a different **Domain** in the form. The platform re-evaluates IAM scoping on save, so the object disappears from one domain's views and appears in the other's.
- **In bulk** — for models that opt in to bulk operations, the [batch actions](../features/working-with-tables.md#batch-actions-many-rows) toolbar exposes a **Change folder** action: select multiple rows in the table, choose the destination domain, and the move is applied across the selection in one go. Useful when reorganising a subsidiary into its own sub-tree, or pulling a programme's controls into a dedicated domain.

A handful of objects whose domain is forced by a parent (e.g. risk scenarios always inherit their risk assessment's domain) intentionally don't expose the batch **Change folder** action — moving the parent moves the children.

## Related

- [Perimeters](perimeters.md)
- [Actors and teams](actors-and-teams.md) — how users, teams, and entities get scoped to a domain
