# Make the perimeter a pure cross-domain group and merge generic collections into it

- Status: Proposed
- Date: 2026-12-18
- Deciders: @eric-intuitem

## Executive summary

1. **Today's perimeter is half a place and half a group.** Setting it on an audit moves the audit into the perimeter's domain, as a place would. Moving the audit to another domain leaves the perimeter set, as a group would. Neither reading holds, and that is the inconsistency users see.
2. **The perimeter becomes a pure group.** The domain is the only place: it says where an object is and who can access it. A perimeter says which groups an object belongs to: any number of them, for any registered type, across domains.
3. **Perimeters and generic collections become one object.** Once a perimeter is a group, the two do the same job. The perimeter survives, with its word, its endpoint and its ids, and every collection becomes a perimeter. Projects and accreditations are based on a perimeter.
4. **There is one kind of membership.** An object is in a perimeter or it is not. Nothing has to be in the same domain, and a membership never moves an object.
5. **Nothing here grants access, and a perimeter's content belongs to the perimeter.** Being in a perimeter gives nobody a right on an object, and a perimeter shows each viewer only the members that viewer can already see. Adding an object takes the right to read the object and a dedicated right on the perimeter, separate from the right to edit it.
6. **Existing data, ids and endpoints stay valid.** Every perimeter, collection and membership is kept. The `perimeter` field of assessments stays, deprecated, and still shows and replaces one perimeter. A compatibility flag on the perimeter says which perimeters that field sees: by default, all of them except those created as collections.
7. **What we give up, knowingly, is the perimeter as a subdivision of a domain.** A moved object keeps its perimeters. When a real subdivision is needed, with its own names and access, it is a sub-domain.
8. **The price is a set of rules for "several", one permission merge, one new permission and one compatibility flag.** Features that assumed "exactly one perimeter" each get a rule, the permissions of the two objects are merged, and adding or removing members gets a permission of its own.

## Context

**Today's perimeter.** A `Perimeter` is an object filed in a domain, with a lifecycle status and default assignees. Six assessment types (risk, compliance, findings, business impact, posture, entity) carry a nullable `perimeter` foreign key through the abstract `Assessment` model. Campaigns and processings link to perimeters through many-to-many fields.

**It is half a place.**

- Its display name is `Domain/Perimeter`, and its own domain cannot be changed.
- An assessment that has a perimeter and no domain, or the Global domain, is placed in the perimeter's domain. This runs at every save, so such an assessment can never sit in Global.
- For four of the six types, changing the perimeter moves the assessment to the perimeter's domain.
- Name uniqueness is scoped by it (`get_scope`).
- A campaign creates one audit per perimeter and framework, filed in the perimeter's domain and assigned to its default assignees.

**And half a group.** Nothing keeps an assessment in the domain of its perimeter:

- A request that changes only the domain keeps the perimeter. The batch "change domain" action does this.
- For risk, compliance and findings assessments, a request that changes the domain and also carries the perimeter, as a full update does, has its domain silently set back to the perimeter's. The move is dropped without an error.
- The domain import moves third-party audits into their enclave with a queryset update that keeps the perimeter.
- An audit with a perimeter is compared, for name uniqueness, with the audits of that perimeter; an audit without one with every audit of the domain. Whether two same-named audits are accepted depends on the order they were created in.

**Generic collections.** A `GenericCollection` (`pmbok`) holds generic links (`CollectionItem`) to twelve hard-coded types, across domains, and shows each viewer only the items that viewer can see. Projects and accreditations each link to one collection. An audit can therefore be in one perimeter and in several collections, through two fields with two rules: setting its perimeter needs change on the audit and view on the perimeter, while adding it to a collection or removing it needs change on the collection.

**Constraints.**

- The access model is settled ([is-published-field-removal](is-published-field-removal.md)): a folder is the unit of access, the role-assignment kernel is frozen, and "placement is audiencing".
- Clients have automated against `/perimeters/` and the `perimeter` field of assessments, and cannot be updated in step with a release.

## Decision

### 1. The domain is the place, the perimeter is a group

| | Domain (folder) | Perimeter |
|---|---|---|
| Question | Where is it, and who may access it? | Which groups does it belong to? |
| Per object | Exactly one | Any number |
| Crosses domains | No | Yes |
| Effect on access | All of it | None |
| Stored as | `folder` foreign key | Generic link |

Azure makes the same separation between its resource hierarchy, which carries role assignments, and tags, which group resources across it and carry none.

A perimeter keeps a home domain (`folder`). It decides who may view and edit the perimeter, who may add or remove its members, and where a campaign files the audits it creates for it. It says nothing about access to the members. A perimeter can be moved to another domain, and its members do not move; the right to add and remove its members then follows the new domain.

One feature reads memberships to assign work: a campaign's default assignees (section 4).

### 2. One object

- **The perimeter survives:** its model, endpoint, permissions and ids.
- **It takes over what a collection has:** the items (the link rows of `CollectionItem`) and labels. It keeps its lifecycle status and default assignees. The `dependencies` of a collection are dropped: a plain link to other collections that nothing reads, that the interface cannot set, and that has no check against loops.
- **Projects and accreditations point at a perimeter** (`linked_collection`, same ids).
- **Names.** Uniqueness is today's perimeter rule, applied to every perimeter: in a home domain, no two perimeters share a name and a reference id, compared without case, and an empty reference id is ignored. A new project still gets its own perimeter, named after the project, with a suffix when that name is taken. That perimeter, and one created through the old collection endpoint, has the status Undefined.
- **Types.** The hard-coded `ITEM_TYPES` becomes a registry. A type registers its queryset, its visibility rule (document containers already need their own) and its deletion cleanup, which is wired per listed type today. Posture assessments and processings join it, so that everything that has a perimeter today keeps it. Assets, incidents and vulnerabilities join it too. These three are new members: they get `perimeters` and the `?perimeter=` filter, and not the deprecated `genericcollection` field.
- **No nesting.** A perimeter does not contain other perimeters, and nothing links one perimeter to another. A later step lets a perimeter hold domains in place of objects (section 8).

### 3. One kind of membership

- **One link row per membership,** whatever the type of the object.
- **No same-domain rule.** An enclave audit can be a member like any other object, and an audit that enters an enclave keeps its memberships. Today its perimeter is removed.
- **A membership never moves an object.** One default is kept from today, because it is what a client expects when it creates an object inside a perimeter.
  - An object created with no domain and exactly one perimeter, given in `perimeter` or `perimeters`, is created in that perimeter's home domain. This holds for every registered type.
  - The Global domain counts as no domain only for the six assessment types, as today. For any other type, Global means Global.
  - With several values in `perimeters` and no domain, the request is refused, since nothing says which domain is meant.
  - `genericcollection` never chooses a domain, as today. Neither do the perimeters a derived object takes from its source.
  - Nothing moves an object afterwards.
- **Membership is the perimeter's content, with a permission of its own.** A new permission on perimeters, to add and remove members, governs it whichever screen or endpoint the request comes from. Its working codename is `link_perimeter`; the final name is to be chosen.
  - Adding an object needs that permission in the perimeter's home domain, view on the perimeter, and view on the object.
  - Removing an object needs that permission in the perimeter's home domain, and view on the perimeter.
  - A request made on the object, through its `perimeters` field, also needs change on the object, like any other field of it.
  - A request made on the perimeter, through its member lists, needs that permission and not change on the perimeter. A request that also writes the perimeter's own fields needs both.
  - `change_perimeter` covers the perimeter's own fields only, such as its name, status and default assignees.
  - What a user cannot view is kept when that user edits: an object's memberships in perimeters hidden from them, and a perimeter's members hidden from them.
- **Why a separate permission.** Some roles use perimeters without managing them. The built-in technical tester writes its own postures and findings assessments and only reads the structure around them: today it puts them in a perimeter with view on that perimeter alone. Roles that can change a membership today receive the new permission (section 7), so nobody has to be given the right to edit, create or delete perimeters. Section 7 states which accounts are refused all the same.
- **Locked audits.** A locked audit refuses a membership change made on the audit, like any other field. From the perimeter it can be added or removed, as it can with a collection today.
- **Derived objects.** An object created from another (a duplicate, a findings binder, a follow-up, a clone) starts with the perimeters its request names, under the rules above. When the request names none, it starts with those of its source in which its author can add members. An object the system creates with no user behind it takes all of its source's perimeters.
- **Merges and deletions.** When objects are merged, the surviving one takes the memberships of the merged ones, with no check, as today: each such perimeter already held an object that the survivor replaces. Deleting an object removes its memberships, and deleting a perimeter removes all of its memberships; each takes the right to delete and nothing more.
- **Batch actions** on `perimeters` go through the same checks, one perimeter at a time.
- **One resolver.** A single piece of code reads and writes membership in both directions: the members of a perimeter, and the perimeters of an object. Every read made for a user is filtered by that user's rights. Three readers have no viewer and see every membership: the name rule, campaign assignment and the domain export.

### 4. Rules for "several"

| Feature | Rule |
|---|---|
| Names of assessments | Two assessments of one type and one domain cannot share a name and version when they are in exactly the same perimeters. Being in none counts as the same. |
| Lists, exports and reports | Where one perimeter was shown, all the object's perimeters that the viewer can view are shown. |
| Figures per perimeter | An object counts in each of its perimeters. Totals count distinct objects, so a breakdown can add up to more than its total. |
| Comparisons | "Same perimeter" becomes "shares a perimeter". |
| Filters and sorting | `?perimeter=X` means "is in X", and returns nothing for a perimeter the viewer cannot view. `?genericcollection=X`, which every list accepts today, stays as a deprecated synonym. A filter on the perimeter's domain means "is in a perimeter of that domain". Sorting uses the first perimeter name. For a child record, the parent's perimeters apply. |
| Figures per domain | An object counts in its own domain, not in the domain of a perimeter it is in. |
| Default assignees | When a campaign starts or an audit is mailed, an audit with no assignment takes the default assignees of those of its perimeters that its campaign targets. An audit outside a campaign takes none from its perimeters. Being added to another perimeter therefore assigns nobody. |
| Domain export | Objects are selected by domain alone. A membership is exported when its perimeter and its object are both in the export. |

**The name rule** is today's rule extended from one perimeter to a set, and made symmetric. It is checked wherever a name, a domain or a membership is written, from either end. The check needs the memberships being written, so it lives in the resolver and not in the model's own validation, which cannot see them at creation. Deleting a perimeter is not blocked: it can leave two same-named assessments in the same perimeters, and the next edit of either asks for a new name, as today. Fields left empty are not compared, as today. The rule replaces the perimeter scope of `get_scope`, and it also applies where audits are created without a serializer, as a campaign does. Other types keep their own name rule, which does not look at perimeters.

### 5. The API

Memberships are link rows, each with the date it was made. The `perimeter` column of the six assessment types is dropped once its values have become memberships. Old clients are served through a **compatibility flag** on the perimeter.

- **What it is.** A yes/no on each perimeter that says the deprecated `perimeter` field sees it.
- **Where it is set.** On the perimeters that exist before the migration, and by default on every perimeter created afterwards. It is reset on a migrated collection, on the perimeter a project creates for itself, and on a perimeter created through the deprecated collection endpoint.
- **It is settable.** Whoever can edit a perimeter can set or reset it, through the API and the perimeter form, whether or not the perimeter has members. No membership changes, but the deprecated fields see the perimeter differently from then on:
  - Reset on a perimeter: its assessments stop showing it in `perimeter`, and a write of `genericcollection` on one of its members can now remove that member from it.
  - Set on a perimeter: `genericcollection` no longer manages it, it leaves the list of the old collection endpoint, and it can become an assessment's `perimeter`.
- **Nothing else reads it.** Only the deprecated fields and the alias below, and a filter on `/perimeters/` that lets a client list one kind or the other. It is carried by the domain export and import. It goes away with the deprecated fields.

| Field | Reads | Writes |
|---|---|---|
| `perimeters`, on every registered type | The object's perimeters that the viewer can view | Sets them. Each perimeter added or removed needs the membership permission on it. Those the user cannot view are kept. |
| `perimeter`, deprecated, on the six assessment types | Among the object's perimeters that carry the flag and that the viewer can view, the one whose membership is the oldest | Replaces that membership with the new value, which takes its date, or removes it for an empty value. The new value must carry the flag; otherwise the request is refused with a message that names the flag. It needs the membership permission on the perimeters involved. Other memberships are untouched. |
| `genericcollection`, deprecated, write only | | Sets the object's memberships among the perimeters without the flag. A value that carries the flag is refused. Each one added or removed needs the membership permission on it. Those the user cannot view are kept. |

- **Oldest.** Memberships are ranked by their date, then by the perimeter's id. A replacement keeps the date of the membership it replaces, so the value written is the value read back.
- **Several flagged perimeters.** This only happens to an object that was given several through `perimeters`. Clearing `perimeter` then removes the one shown, and the next one shows.
- **A flagged membership the user cannot view** is never the one shown or replaced. It is kept.
- **Precedence.** A field sent with its current value counts as not sent. This matters because the editable form of an object (`…/object/`) returns `perimeters` next to `perimeter`, and an unchanged client sends back all it read. When `perimeters` and a deprecated field both change in one request, the request is refused. The two deprecated fields need no order between themselves, since they act on separate perimeters.
- **Child records.** A read-only `perimeter` that a child record shows for its parent has the same value as its parent's, next to a new `perimeters`.
- **`/pmbok/generic-collections/`** stays as a deprecated alias of `/perimeters/`, with the same ids and its current field names. Its list is limited to the perimeters without the flag. It answers by id for any perimeter, so the id a project gives in `linked_collection` always resolves. `linked_collection` keeps its name.
- **Campaigns.** The `perimeters` field of a campaign names its targets, not memberships, and keeps its meaning.

### 6. Campaigns

- A campaign still creates one audit per perimeter and framework, files it in the perimeter's home domain and adds it to the perimeter.
- Creating a campaign requires the membership permission on each target perimeter, since it adds audits to it, and the right to add audits in the target's home domain. Today only view on the target is checked.
- **No assignee, no campaign.** Creating a campaign is refused when one of its target perimeters has no default assignee, and the refusal names those targets. Today the audit is created with nobody assigned, and the gap is only reported when the campaign starts. Third-party campaigns are unchanged.
- Campaigns over domains come later, with section 8: the target is a perimeter of domains, and each audit goes to its domain's owner. A campaign keeps one list of targets.

### 7. Migration

1. Each collection becomes a perimeter with the same id, name, reference id, description, domain and labels. Its dependencies are not migrated. It has the status Undefined and no compatibility flag. A `/` in its name is replaced, since perimeter names refuse it. Collections have no uniqueness rule today, so two of one domain can share a name. A suffix is added to the name, within the field's length, whenever the perimeter rule of section 2 would refuse the result, against the perimeters of the domain and against the collections already migrated.
2. Link rows keep their ids and point at that perimeter. Project and accreditation links keep their ids.
3. The perimeters that existed before the migration receive the compatibility flag. Each assessment's perimeter becomes a membership dated with the assessment's creation, and the column is dropped.
4. Processing links become memberships.
5. Each role holding a permission on collections receives the same permission on perimeters. The collection permissions are then removed.
6. The membership permission is given to every role that can change a membership today on its own: a role holding change on perimeters or on collections, and a role holding view on perimeters together with add or change on a type that has a perimeter field today, or with the right to create campaigns. The built-in technical tester is of the second kind.
   - **This cannot preserve every account's ability.** Today the two rights needed to set a perimeter, view on the perimeter and change on the object, can come from two roles or from two domains. A migration works role by role, and the new permission is checked in the perimeter's home domain.
   - Refused after the migration: an account that only views the perimeter's home domain and edits the object from another domain, an account whose view on perimeters and change on the object come from two roles, and an account whose view on perimeters comes from a default role.
   - The remedy is to grant the permission in the perimeter's home domain. Refusing these accounts is the rule of section 3 at work: viewing a domain does not allow adding to its perimeters.
   - Built-in roles are rebuilt from their lists at startup, so steps 5 and 6 also change those lists.
7. No object's `folder` changes. Assessments that sit in another domain than their perimeter need no correction: they are members like any other.
8. Schema changes and data changes go in separate migrations, since PostgreSQL refuses to alter a table that has pending row changes in the same transaction.

The name rule never refuses an assessment that today's validation accepts: two assessments with the same perimeters after the migration had the same perimeter before it. Duplicates that exist today because a perimeter was deleted stay duplicates, and the next edit of either asks for a new name, as today.

### 8. Later step: a perimeter of domains

This is not part of the merge. It comes after it, as its own delivery step.

A perimeter can hold domains in place of objects. It then contains everything that is in those domains and in their sub-domains, now and later, without anyone adding each object. "The perimeter of the project is the whole HR domain" needs no upkeep.

- **Domains or objects, never both.** A perimeter that holds a domain refuses objects, from any field, and a perimeter that holds an object refuses domains. An empty perimeter can become either. The rule can be relaxed later without breaking a client; the reverse would not be true.
- **Computed, not stored.** No link row exists for an object of an included domain. The resolver adds these objects when it reads a perimeter's members or an object's perimeters, so lists, figures and `?perimeter=` see them.
- **Only registered types count.**
- **Per viewer, as always.** A viewer sees the objects they can already view. Including a domain reveals nothing.
- **Its own check.** Including a domain, or taking it out, needs the membership permission on the perimeter and view on the domain.
- **Out of the rules that need a stored membership.** A perimeter of domains has none, so the name rule, default assignees and the deprecated `perimeter` and `genericcollection` fields never see it.
- **Sub-domains follow.** An included domain brings its sub-domains, as a role assigned on a domain already reaches them. A sub-domain created later is included too.
- **The content follows the domain.** Whoever creates, moves or deletes an object in an included domain or one of its sub-domains changes what the perimeter contains, without holding a right on the perimeter. The person who included the domain accepted that.
- **A perimeter still does not contain another perimeter.**

**Campaigns over domains.** A domain gets an `owner`. A campaign that targets a perimeter of domains creates one audit per framework and per domain listed in the perimeter, files it in that domain and assigns it to that domain's owner. When a listed domain has no owner, creating the campaign is refused, and the refusal names those domains.

- The audit is in the perimeter because it is in the domain. Nothing is added, so the membership permission is not needed.
- Creating the campaign needs view on the perimeter and the right to add audits in each listed domain. It is refused when one of them is hidden from its author.
- A campaign on a perimeter of objects is unchanged: one audit for the perimeter, assigned to its default assignees.
- The campaign keeps one list of targets, its `perimeters`. It can mix perimeters of objects and perimeters of domains: each target is handled according to its kind.
- **The perimeter of the campaign.** The campaign form can create a perimeter for the campaign, named after it, in the campaign's domain, and the user adds domains to it there. It is a normal perimeter of domains: it is listed, it can be opened, and a later campaign can target it again. It is one of the campaign's targets, not a new field.
- Changing the domains of a perimeter does not touch a campaign already launched: its audits exist from the launch.

## Consequences

For API clients:

- **`/perimeters/`** keeps its ids and fields.
  - It also lists the former collections, including the one each project created.
  - It gains items, labels and the compatibility flag. A perimeter created through it carries the flag unless the request resets it.
  - A filter on the flag returns the list as it was before: the perimeters that were not created as collections.
  - Counts of perimeters include the former collections.
  - A perimeter's domain can now be changed.
  - A client that resolves a perimeter by name finds more candidates.
- **Registered types gain `perimeters`.** These are the twelve types a collection holds today, posture assessments, processings, assets, incidents and vulnerabilities.
- **`perimeter` still shows and replaces one perimeter.** It acts on the object's perimeters that carry the compatibility flag, whichever way the object was added. The perimeters that exist at the upgrade carry it, and so does every perimeter created afterwards through `/perimeters/`. A client that creates a perimeter and then files audits under it sends the same requests as today; section 7 says which accounts are refused.
  - For an object that someone put in several flagged perimeters through `perimeters`, the field shows the oldest. Clearing it removes that one, and the next one shows.
  - The value is the oldest the caller can view, so two callers can read different values for such an object.
  - A request that changes both `perimeter` and `perimeters` is refused.
- **`perimeter` refuses a perimeter without the flag.** By default these are a former collection, a project's own perimeter, or one created through the collection endpoint. They now appear in `/perimeters/`.
- **A membership no longer moves an object.**
  - Changing an audit's `perimeter` leaves the audit in its domain. Before, four types followed the perimeter's domain.
  - A full update that changes an audit's domain is no longer undone.
  - An audit with a perimeter can be moved to Global.
- **Creation.** An object created with one perimeter and no domain still lands in that perimeter's home domain, whether the request uses `perimeter` or `perimeters`. For the six assessment types, Global still counts as no domain. With several values in `perimeters`, a domain must be given. `genericcollection` still chooses no domain.
- **Derived objects.** A findings binder, a follow-up or a clone made by a user who cannot add members to one of the source's perimeters is created outside that perimeter. Today the perimeter is copied without a check. When the request names no perimeter, a derived object also joins the source's other perimeters, such as a project's.
- **Enclaves.** An audit that enters an enclave keeps its memberships.
- **`?perimeter=X`** returns every object in X, including those whose `perimeter` field shows another value or none. It returns nothing when the caller cannot view X.
- **Exports, reports and analytics** can show several perimeters where they showed one.
- **`genericcollection`, `/pmbok/generic-collections/` and `linked_collection` keep working.**
  - The alias lists the perimeters without the compatibility flag. By default these are the former collections, the perimeters that projects create for themselves, and those created through the alias. It answers by id for any perimeter.
  - `?genericcollection=X` keeps working on every list, as a deprecated synonym of `?perimeter=X`.
  - A collection can come out of the migration with a suffix in its name.
  - `dependencies` is gone from the alias. The values stored today are lost, a read no longer returns the field, and a write of it has no effect.
  - The label of a `linked_collection` becomes `Domain/Name`, as for any perimeter, and search results list former collections as perimeters.
  - Creating through the alias follows the perimeter's rules: a name unique in its domain, without `/`. The perimeter it creates does not carry the flag.
- **Setting, changing or clearing an assessment's `perimeter` needs the membership permission on the perimeters involved.** Before, view on the new one was enough, and clearing needed nothing. The same holds for the `perimeters` of a processing.
  - A role that can do it today on its own receives the permission.
  - Some accounts are refused all the same: one that only views the perimeter's home domain, one whose two rights come from two roles, and one whose view comes from a default role. They need the permission in the perimeter's home domain.
  - A role created afterwards needs it.
- **Names.** No assessment that today's validation accepts is refused, and the outcome no longer depends on creation order.
- **Default assignees.** An audit takes them only from the perimeters its campaign targets. An audit outside a campaign that is mailed no longer takes those of its perimeter.
- **History.** A membership change is recorded on the link, in the perimeter's home domain, and no longer in the audit's own history.
- **Campaigns.** Creating one is refused when its author cannot add members to a target perimeter, or cannot add audits in its home domain. It is also refused when a target perimeter has no default assignee; today it succeeds and leaves the audit unassigned. A client that creates the campaign first and assigns the audits by hand must set the perimeter's default assignees first.
- **Roles.** `*_genericcollection` permissions no longer exist. A client that manages roles with them must use `*_perimeter`. Perimeters gain one permission, to add and remove members.
- **Domain export.** An audit of another domain is no longer exported because its perimeter is. Imports, the data wizard and MCP tools carry memberships, and still accept one perimeter per audit.

Required and forbidden:

- Any reader or writer of membership goes through the resolver. Existing direct writes to the link table move to it, the merge of applied controls included.
- The interface changes with the same release. It must stop limiting the perimeter picker to the selected domain, clearing the perimeter when the domain changes, and showing one perimeter per object in lists, filters, reports and comparisons. The collection pages, the project and accreditation pages, the search page and the navigation move to perimeters. The same holds for every copy of these screens kept outside this code base.
- Every output that names an object's perimeters reads them through the resolver. Today exports, reports, analytics and the `?perimeter=` filter use the perimeter without checking that the viewer can view it.
- No access decision on an existing object may read a perimeter. When access must differ, the answer is a sub-domain, as the access model already says.
- No feature may read the compatibility flag. Only the two deprecated fields and the alias do.
- `PerimeterViewSet.names` returns names for arbitrary ids without checking view rights. It must filter by viewable ids.
- `AccreditationReadSerializer.get_collection_data` returns the linked collection without checking that the viewer can view it. It must be hidden like any other related object.
- The `generic_collections` switch goes away: perimeters are always available, as they are today.
- Domain nesting rules do not change.

Delivery order:

1. A perimeter no longer moves an assessment after its creation, and never overrides a domain other than Global given at creation. This removes the three serializer overrides that set the domain back, the same rule on entity assessments, the pull at every save, and the forced domain in duplication and imports. It fixes the silently dropped move on its own, with no data change.
2. One object: the perimeter takes over the collections, their items, the type registry, the aliases and the permissions, and gains the membership permission.
3. Several per object: memberships for assessments and processings, the fields of section 5, and the rules for "several". Steps 2 and 3 ship in one release, so that an audit never shows "its perimeter" and "the perimeters it is in" as two different things.
4. A perimeter of domains, with domain owners and campaigns over domains (section 8).

## Security considerations

**Conclusion: access to an object is always decided on the folder the object is in, and this decision moves no object. Nobody can read a member object they could not read before, and a user changes a perimeter's content only with the membership permission in its home domain, or by copying, merging or deleting a member under the rules of section 3. Two grants change, on purpose and within bounds: the permissions on perimeters and collections are merged, and roles that could only set the perimeter of their own assessments can now change the content of the perimeters of their domains.**

### Threat model

Worth protecting:

- The existence, names and figures of objects in domains a user holds no role in.
- The names of perimeters a user cannot view.
- The content of a perimeter that defines the scope of a project or an accreditation.

Attackers:

- A user with a role in one domain who tries to learn about another through a perimeter.
- A user who tries to pull objects they cannot read into a perimeter.
- A user who edits objects in order to change the content of a perimeter without holding the membership permission on it.
- A user who creates a campaign to get audits created where they could not create one.

The boundary is the domain. A perimeter crosses it by design, with links only.

### Why the attack fails

1. **Access is decided on the folder an object is in.** Grant resolution (`is_access_allowed`, the coverage predicate of `GrantFolderSet`) is untouched, and each model's folder is resolved as today (`get_iam_folder_field`). An object created with one perimeter and no domain is checked against the perimeter's home domain, which is the folder it is created in. `Folder.get_folder` resolves this today from the `perimeter` field; the resolver does it for both fields. A link row follows its perimeter's home domain (`CollectionItem.IAM_SCOPE_FIELD`), as it follows its collection's today.
2. **Adding needs view on both ends.** Whichever side the request comes from, the user needs view on the object, view on the perimeter and the membership permission on the perimeter. `_check_m2m_visibility` checks today the end that is not being edited; the resolver checks both. Nobody can link what they cannot see.
3. **Content is resolved per viewer.** The resolver intersects a perimeter's members with the viewer's viewable ids for each type, as `GenericCollectionReadSerializer` does today, and figures are computed on that filtered set.
4. **A perimeter's name is hidden with the perimeter.** Fields, filters, exports, reports and analytics read an object's perimeters through the resolver, which returns only those the viewer can view. A user's edit keeps the memberships that user cannot see (`CollectionMembershipMixin`). For exports, reports, analytics and `?perimeter=`, this check is new.
5. **A perimeter's content changes only by someone who holds the membership permission in its home domain.** Editing an object is not enough: a membership change made on the object is refused without that permission, in a batch action as in a single request. The exceptions are the ones section 3 lists: a derived object made by the system, a merge and a deletion. `CollectionMembershipMixin` applies the same check to collections today, with change on the collection. For the `perimeter` field, where view is enough today, the check is new.
6. **The migration moves nothing.** No object's folder changes. The only grants that change are the permission merge and the new membership permission, steps 5 and 6.
7. **A campaign cannot create audits where its author could not.** Creating it checks the membership permission on each target perimeter and the right to add audits in its home domain. Both checks are new.
8. **Adding an audit to a perimeter assigns nobody.** Default assignees are taken only from the perimeters that the audit's campaign targets (`ensure_audit_assignment`). Today they come from the audit's perimeter, which only an editor of the audit can set.

### Verification

No test exists yet for the new rules; they are written with each delivery step.

- Link and visibility rules: `backend/app_tests/api/test_api_generic_collections.py` already holds them (`TestGenericCollectionItems`, `TestCollectionMembershipFromTheObject`). They carry over to perimeters, with the membership permission in place of change on the collection, and a test is added for the hidden linked perimeter of an accreditation.
- Perimeter fields: `backend/app_tests/api/test_api_perimeters.py`, covering the three fields and their precedence on an object in one perimeter and in several, the flag set on a perimeter created through `/perimeters/` and reset on one created by a project or through the alias, a write to `perimeter` refused for a perimeter without the compatibility flag, refused without the membership permission and accepted for a technical tester, and a move that keeps its perimeters, for a partial and for a full update.
- Hidden names: each export, report, analytics output and filter, for a viewer who can view the object and not one of its perimeters.
- Rules for "several": names, default assignees, figures and export, each on an object in two perimeters of two domains. Default assignees are also tested on an audit added to a perimeter that its campaign does not target.
- Deprecated field: the value read back after a write, after a clear and with a hidden older membership, on an object in several flagged perimeters; a request that changes both fields; a round trip through `…/object/`.
- Flag changes on a perimeter that has members, and the alias answering by id afterwards.
- Derived objects, merges and batch actions, each by a user without the membership permission.
- Migration: a PostgreSQL migration test covering collections, name collisions, link rows, assessment and processing memberships, the permission mapping, and the roles that receive the membership permission.
- Campaign creation: refused without the membership permission on a target perimeter, without the right to add audits in its home domain, and for a target with no default assignee.

### Remaining risks, accepted as low

- **Merged permissions.** A role that holds a permission on one of the two objects holds it on the merged one, in the domains where it is assigned.
  - Among built-in roles, the merge affects only the technical tester, which gains view on former collections. The others hold the same permissions on both objects.
  - A custom role may gain change or delete on what was the other object, for example on the perimeter of a project or on a perimeter's default assignees.
  - Members stay filtered per viewer.
- **Some roles can change more memberships than today.** A role that could only set the perimeter of assessments it can edit receives the membership permission. In its domains it can then add any object it can view to any perimeter, and remove any member it can view, including in the perimeter of a project or an accreditation. Among built-in roles this is the technical tester. It cannot edit, create or delete a perimeter, and a perimeter is only a way to group objects, so this gives access to nothing.
- **Whoever holds the membership permission on a perimeter can add any object they can view, from any domain.** The object's own editors are not asked. The membership shows on the object to those who can view the perimeter, and it changes nobody's access. This is how collections work today.
- **A membership can still lead to an assignment inside one campaign.** Someone who can add members to a perimeter that a campaign targets, and can view another audit of that same campaign, can add that audit to it. At the next start or mailing, that perimeter's default assignees are assigned to it. They are already respondents of that campaign.
- **Copies, merges and deletions change content without the membership permission.** A copy made by the system and a merge only put an object where its source already was. A deletion removes a member, as deleting an item of a collection does today.
- **The name rule can reveal a hidden membership.** A refusal tells the user that another audit with that name is in the same perimeters, some of which they may not see.
- **A locked audit's memberships can change from the perimeter.** This is how collections work today. It is new for the value shown in `perimeter`.
- **A perimeter's name and description cross domains.** Whoever can view perimeters in its home domain reads them, even when its members sit in domains they cannot see.
- **Figures depend on the viewer.** Two users can see different totals for one perimeter. We accept it and say so on the figure.
- **The deprecated `perimeter` field shows one perimeter at most.** A client that reads only this field misses the others. It is a compatibility limit, with no access effect.
- **The compatibility flag can be changed by whoever can edit the perimeter.** It changes what the deprecated fields show and accept, and so which memberships a later write of a deprecated field can remove. It changes nobody's access, and no membership by itself.
- **Moving a perimeter moves the right to manage its members.** Whoever can change it in one domain and add perimeters in another can move it there. Its members and the audits of its campaigns stay where they are.
- **A domain owner receives campaign assignments,** once section 8 is delivered. Setting it needs change on the domain. It assigns work and grants no role.

### What would change this assessment

- Any rule that makes access depend on a perimeter, such as roles granted on a perimeter or sharing by perimeter.
- Letting an object's editor change its memberships without the membership permission on the perimeter.
- Letting a perimeter contribute the members of another perimeter.
- The step of section 8. It makes a perimeter's content depend on who can write in a domain, so it gets its own review when it is delivered. This assessment covers it only if the objects of an included domain stay filtered per viewer, and if a perimeter of domains stays without stored members.
- Letting membership move an object again.
- A writer of memberships that does not go through the resolver, in bulk or not.
- Taking default assignees from a perimeter that the audit's campaign does not target.
- Showing perimeter figures that are not filtered by the viewer's rights.
