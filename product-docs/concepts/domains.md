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

## Organisational-only domains — the "Create IAM groups" flag

Not every domain needs to be an IAM boundary. Sometimes you want a domain purely as an **organisational container** — a folder in the tree to group related work — without the platform spinning up the per-role user groups that come with a "real" scoping domain.

The **Create IAM groups** checkbox on the domain form controls this:

- **On** _(default for new domains)_ — the platform auto-provisions one user group per role for the domain. Anyone who needs access to objects in this domain gets placed into one of those groups; the domain is a true IAM scope.
- **Off** — no user groups are created. The domain exists in the tree, can be picked from selectors, and can host objects, but it carries **no scoping machinery of its own**. Access flows from whatever parent domain it sits under.

Turn the flag off when you want sub-domains that are just structure — for example, breaking a "Subsidiary" domain into a "2025 audits" / "2026 audits" tree purely for organisation, without giving each year its own IAM surface. The setting is shown by the on-form help text: _"IAM groups are used to assign roles to users."_

The flag is **not a one-way choice**. You can flip it on a domain at any time — turning it on later provisions the per-role user groups, turning it off later removes them. So a domain you initially created as a pure folder can later become a real IAM scope (or vice versa) without recreating it or moving its content.

Turning it off is refused while one of the domain's groups is in use: it has a member, is assigned to a team, is given by an IdP group, is the audience of a portal or a quick form, or is listed as an SSO default group. To switch it off at once on every domain whose groups are all unused, use **Clean unused groups** on the user groups page (see [User groups](../configuration/organization/user-groups.md#cleaning-unused-groups)).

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
