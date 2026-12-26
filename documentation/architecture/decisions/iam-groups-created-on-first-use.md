# Create a domain's IAM groups on first use; `create_iam_groups` forces them all

- Status: Proposed
- Date: 2026-12-24
- Deciders: @eric-intuitem
- Related: [is-published-field-removal](is-published-field-removal.md) (members and default roles), [global-user-creator-role](global-user-creator-role.md)

## Context

A domain with `create_iam_groups` set gets one user group and one recursive role assignment per role: `Folder.create_default_ug_and_ra` walks six built-in roles (reader, approver, analyst, domain manager, auditee, technical tester) and every custom role. The domain form ticks the flag by default, `startup()` completes the groups of every flagged domain at each boot, and creating a custom role adds a group to each of them. Most of these groups never receive a member. The flag was added so that an administrator can opt a domain out, but the choice is all or nothing, it has to be made before anyone knows who needs access, and a domain with the flag off cannot have groups at all.

These generated groups are how a person gets a role on a domain: no built-in role holds `add_usergroup` or `add_roleassignment`, so in practice the groups and assignments of an instance are the ones the product generates. A generated group is also fully determined by its domain and its role. It records nothing of its own until it has a member, and the code that creates it is already an idempotent get-or-create per pair. The respondent group of a third-party workspace is already created at the moment it is needed (`tprm/services.py`).

Two things must not change. Administrators think in groups ("put this person in *Subsidiary - Analyst*"), and that stays the way access is given. And API clients read and write `create_iam_groups`; some create a domain with the flag and then look its groups up to place users.

## Decision

We will create a domain's IAM group for a role the first time that role is given on the domain, instead of creating every group when the domain is created. `create_iam_groups` keeps its name and now means **force creation of IAM groups**: on, every group is created and kept complete, exactly as today; off, groups appear on first use. Off is already the default of the API; the domain form stops ticking it. A **Clean unused groups** action removes the generated groups nobody uses. Existing domains keep the value they have: no migration touches the flag or the groups.

The rules:

1. **One function creates a group.** `Folder.create_default_ug_and_ra` becomes a loop over a function that takes a domain and a role and creates what the loop body creates today: the group (same name, `builtin=True`, in the domain) and its role assignment (stored in the root folder, recursive, the domain as its only perimeter). It accepts only folders of type domain, and only the roles generation covers: the six built-in ones and custom roles. The dedicated role of a service account is not one, and generation stops creating a group for it. Calls for the same domain are serialised by locking the domain's row, so two first uses cannot create the group twice.
2. **First use is an action on the domain**, `POST /folders/{id}/iam-groups/`. It takes a role, is authorised by `change_usergroup` on the domain, calls the function and returns the group. Read with `GET`, under the same permission, it lists the roles that can be given on the domain, each with its group when it exists: a domain manager cannot list roles otherwise. Putting people in the group then goes through the existing paths, unchanged: **Add members**, the user form, an IdP group, a team, the SSO default groups. One path gives a role without a person at the screen: the workflow step **Manage group membership**, which names a domain and a built-in group. When it adds someone and the group does not exist yet, it calls the same function, for a domain inside the workflow's scope only.
3. **Turning the flag off removes the domain's unused groups and keeps the others.** It is no longer refused when some groups are in use.
4. **Clean unused groups**, `POST /folders/clean-unused-iam-groups/`, acts on every domain where the caller holds both `change_folder` and `delete_usergroup`. It removes the unused generated groups with their assignments. Where it removes a group from a flagged domain it switches the flag off, since `startup()` would otherwise create the group again; a flagged domain whose groups are all in use keeps its flag. Reading the action returns what it would do (groups removed, domains whose flag is switched off), and the confirmation dialog shows these numbers.
5. **A group is in use** when anything refers to it: a user, an IdP group or a team in it, or a portal or a quick form that names it as its audience. The relations are read from the models, so one added later counts without being listed. It is also in use when the SSO settings list it as a default group, or when it carries more than its generated assignment (another assignment, or other domains added to the generated one). One function answers this for the cleanup and for the flag.
6. **Global and third-party workspaces are out of scope.** Global keeps its flag on and its groups, created by `startup()`. The action and the cleanup refuse or skip any folder that is not a domain.

## Consequences

- **Nothing changes for API clients that set the flag.** Same field, same values, and a domain created with `true` has all its groups at once. One response changes: setting it to `false` on a domain whose groups are in use used to answer 400 (`cannotDisableIamGroupsAssignedUsers`) and now succeeds, removing the unused groups only. The data import follows the same rule.
- **A domain created from the form has no group until someone is given a role there.** A script that expects the groups of a hand-made domain to exist must call the first-use action, or the domain must be created with the flag on.
- **Nothing changes on an existing instance at upgrade.** Flagged domains keep every group and still receive one for each new custom role. The administrator runs the cleanup when they choose to.
- **The flag is no longer needed to make a domain "organisational only".** Every unflagged domain is one until a role is given on it, and stops being one without any setting to change.
- **"Off" no longer withholds groups from a domain.** Whoever holds `change_usergroup` on a domain can now give roles on it, where an unflagged domain used to accept none. See Security.
- **The members rule is untouched.** A domain's members are still the people its groups and its sub-domains' groups give roles to. A group that does not exist yet has no members, like an empty one.
- **Places that pick a group to give access** (user form, IdP group form, team form, SSO default groups) pick the domain first, then the roles to give on it, as access screens do elsewhere (scope, then role). The field still holds groups and shows them by name (*Subsidiary - Analyst*), with a button that opens a dialog: the domain is picked in the tree or by a search on the server, and its groups, a dozen, are shown as toggles; ticking one that does not exist yet creates it. The tree is loaded a level and a page at a time from `GET /folders/tree-children/`, which answers what `org_tree` shows under one domain, since `org_tree` returns every domain at once. The dialog is a native one: the modal store shows one modal at a time and this field also sits in forms that are modals. Two earlier versions were dropped after testing: listing existing groups only, with a separate domain-then-role control, read as "the group does not exist"; listing every possible group in one flat list worked but does not scale, 10,000 domains and 12 roles being 120,000 entries. The group endpoints take `folder=<id>&include_uncreated=true`: for that one domain, when the caller holds `change_usergroup` on it, they add a stand-in for each group not created yet, under the id `<domain id>:<role id>`. Ticking a stand-in calls the first-use action. Without both parameters the endpoints answer as before, and the user groups list shows existing groups only. A third party's groups are picked from the flat list of existing groups, since it only joins the respondent groups of its workspaces. The domain page offers a role selector next to **Add members**. Pickers that choose an audience (quick forms, the portal) list existing groups only.
- **What the product creates itself stops forcing the flag:** presets, the starter domain, domain import and demo data create domains with the flag off, and only the groups they put someone in.
- **Custom roles need no other change.** Creation still adds groups to flagged domains and Global only; renaming and deleting a role act on whatever groups exist.
- **A new built-in domain role no longer needs a backfill** on unflagged domains. The loop in `startup()` stays for flagged ones.
- **An emptied group stays until the cleanup removes it**, so an id held by a client stays valid as long as the group is used. After a cleanup, a group created again has a new id: clients must not keep the ids of empty groups.
- **A group listed in the SSO default groups is kept by the cleanup and when the flag is turned off.** These are ids in a settings field, not a relation, and turning the flag off used to delete such a group. Deleting its domain still removes it.
- **A domain is not deleted while one of its groups, or of its sub-domains' groups, is the audience of a portal or a quick form that would outlive it.** `DELETE /folders/{id}/` answers 409 and the delete preview lists the portal or the form as blocking, as for a protected reference, so the dialog says so before asking to confirm; a batch delete leaves the domain in place. The domain whiteboard refuses for the same reason. Emptying that audience, or deleting the portal or the form, lifts the refusal. People in the groups never block a deletion.
- **A refused membership can leave an empty group behind** (the action succeeded, the addition was refused). It grants nothing and the cleanup removes it.
- **Required:** groups and their assignments are created by that one function. Never add a second path, and never let a caller choose the name, the recursion or the perimeter.
- **Required:** the cleanup only ever deletes groups with `builtin=True` that sit in a domain and are not in use. No group is deleted automatically when it becomes empty.
- **Flagged domains stop receiving a group per service account role.** The groups already created for such roles stay until the cleanup removes them.

## Security

**Conclusion: the decision moves the moment a group is created and adds no way to obtain a right.** The rows the new action writes are the ones ticking the flag writes today, the permission it asks for is the one that already governs who joins a domain's groups, and joining a group goes through the same guarded paths as before.

### Threat model

Worth protecting: who holds which role on which domain, the access people already have, and the record of who gave it. The attacker is an authenticated user with rights on one domain (a domain manager, or the holder of a custom role) who tries to reach another domain, to give more than their domain allows, or to make others lose access. No new trust boundary is created: the action and the cleanup sit behind the same permission checks, on the same folders, as the group endpoints.

### Why it cannot be turned into more access

1. **The action creates only what generation creates.** One function, called with a domain and a role. The role must be one generation covers, so Administrator, the Global roles, the respondent role and the roles reserved for default roles are refused. The assignment is always recursive over that one domain. The caller controls nothing else.
2. **Listing the groups not created yet shows nothing new.** The stand-ins exist only in the response, for one domain per request and only where the caller holds `change_usergroup` on it: the same condition as the list of roles. They name a domain the caller manages and a role, both of which the caller can already read there.
3. **It asks for the right that already decides who joins the domain's groups.** `change_usergroup` is checked on the domain where the grant lands. Among built-in roles only Domain manager and Administrator hold it. A domain manager also holds `change_folder` there, so they can already obtain every group of their domain by ticking the flag; the action gives them one group instead of all.
4. **An empty group grants nothing.** Rights reach a person through membership, and a group without members adds nobody to a domain's members either. Membership still goes through the existing endpoints and their checks: `change_usergroup` on the group's folder, third parties refused outside respondent groups, service accounts refused, and the guard against a manager removing their own access.
5. **Nothing is created outside domains.** Global and third-party workspaces are refused, so the administrator group and the respondent role stay out of reach. `RoleAssignment.save` already refuses the respondent role outside a workspace.
6. **MCP tokens can neither create nor clean groups.** `usergroup` and `folder` are control-plane models in `iam/delegation.py`, which refuses every write on them, and both actions are checked with write permissions on them.
7. **The cleanup removes no access and opens none.** It deletes a group only when nothing gives it a member or a use (rule 5 of the Decision), and it locks the SSO settings row and the candidate groups before testing them. A group named as an audience is a use even with nobody in it: a portal or a quick form left without its last audience group is open to everyone. A membership written at the same time either makes the group in use, so it is kept, or fails with an error after the group is gone. It is never accepted and then lost silently.
8. **The cleanup stays inside the caller's rights.** It acts only on domains where the caller holds `change_folder` and `delete_usergroup`. On those domains the caller can already remove unused groups by turning the flag off.
9. **Giving a role is traced as before.** `User` is registered with the audit log, group membership included, and so is `Folder`, which covers the flag. Both actions also write an application log line naming the actor.

### Verification

`backend/app_tests/api/test_api_iam_groups.py`:

- the rows of a group created on first use equal those of the same group on a flagged domain, and a second call creates nothing;
- the action is refused without `change_usergroup` on the domain, on Global, in a third-party workspace and for each role generation does not cover; extra parameters have no effect; neither route is in the inventory of operations an MCP token may call, and the permissions they check are refused to one;
- `include_uncreated` lists a stand-in per missing group of the domain asked for, when the caller manages it and nowhere else (not on Global, not in a workspace, not without a domain), creates nothing, and is ignored on a lookup by id;
- the cleanup keeps a group with a user, an IdP group, a team, a portal that names it as its audience, an SSO default listing or an extra assignment, removes the others, skips domains where a permission is missing, and `startup()`, which does recreate a group missing from a flagged domain, does not create the removed groups again;
- an SSO settings save that names a group removed since its validation is refused;
- turning the flag off keeps the groups in use;
- every relation that points at a group is part of the in-use rule;
- a domain whose group, or whose sub-domain's group, is the audience of a portal kept elsewhere is not deleted, directly or in a batch, and its delete preview names the portal; a portal deleted with the domain does not block, nor do people in its groups.

`backend/automation/workflows/tests/test_integration_actions.py`: the membership step creates the group of a domain that has none, and creates nothing outside the workflow's scope or for a removal. `test_assignment_respondents_e2e.py`: the shipped workflow that turns assignees into respondents completes on such a domain.

The existing `TestUserGroupMembership` and `TestUserPrivilegeEscalationGuards` keep covering the membership checks. The behaviour of a membership written during a cleanup is checked by hand on PostgreSQL.

### Remaining risks, accepted as low

- **An unflagged domain no longer blocks grants at its level.** Someone holding `change_usergroup` on a domain can give any domain role on it, a custom one included, as they already can on a flagged domain. This is what the permission means. A manager of a parent domain gains nothing: a role given on the sub-domain is narrower than the same role given on the parent, which they can already give.
- **Built-in groups are created and removed outside the audit log**, as today (`_skip_builtin_rbac`). What matters for access, membership, is logged.
- **A stale group id after a cleanup.** A client that kept the id of an empty group gets a 404, a refusal and not an exposure. Ids referenced by an IdP group or a team are in use and never removed. The SSO default list is not a relation, so nothing in the database ties it to its groups: the cleanup and the SSO settings save take the same lock on the settings row, and the save checks its group ids again under that lock, so a group cannot be removed while it is being listed. One way to a stale id remains, and predates this decision: deleting a domain removes a listed group and leaves its id in the stored settings, where it stays until the settings are saved again.
- **Many empty groups created on purpose.** Bounded by the roles times the domains the caller manages, which is what ticking the flag on each of them produces today.
- **A membership that collides with a cleanup fails** and has to be sent again.

### What would change this assessment

Letting the action accept anything besides a domain and a role, or a role generation does not cover. Checking it with a weaker permission or on another folder. A second path that creates groups or assignments. Deleting groups automatically when they empty, or cleaning groups that are not generated, on Global or in a workspace. Giving a role `add_usergroup` or `add_roleassignment`, which would make groups something administrators define by hand: that is a different model and a new decision.
