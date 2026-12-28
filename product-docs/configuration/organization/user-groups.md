---
description: >-
  User groups are built-in objects giving permissions to all users inside of
  them, with a specific role across a scope.
---

# User Groups

Built-in user groups link a domain with a role, which carries a precise set of permissions. Every user in the group receives those permissions on that domain and its sub-domains. If the built-in roles are not granular enough, the PRO edition also lets you define [custom roles](custom-roles.md).

### Roles

There are 8 built-in roles, plus one more in the PRO edition (see [Delegating user creation](#delegating-user-creation-pro)). The table below gives the high-level shape of each one — the underlying permission matrix has more than 200 entries, so this is deliberately a summary, not an exhaustive list.

| Role                   | Can                                                                                                                                                                                | Cannot                                                                                                                        |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Administrator          | Everything, on the whole instance: all business objects, plus domains, users, user groups, roles, libraries, instance settings and backups. Also approves risk acceptances.          | — this is the only role that can change instance-wide configuration.                                                             |
| Domain manager         | Everything an Analyst can, on its own domains, plus creating sub-domains and managing the user groups of those domains. Read access to global objects.                               | Approve risk acceptances. Manage users, roles, libraries or instance settings.                                                   |
| Analyst                | Create, update and delete the operational objects of its domains — audits, risk assessments, applied controls, assets, evidences, tasks, findings… Read global and domain objects.   | Touch access control (domains, user groups, roles, users). Approve risk acceptances.                                             |
| Reader                 | Read everything in its domains: assessments, controls, assets, third-party module, dashboards and metrics.                                                                            | Create, update or delete anything.                                                                                               |
| Approver               | Read the objects of its domains, and approve or reject risk acceptances and validation flow steps.                                                                                   | Create or update business objects. Its read scope is slightly narrower than Reader — no third-party module, dashboards or metrics. |
| Respondent             | Answer the requirements assigned to it: set compliance results, attach or create applied controls and evidences, comment. See [assignments.md](../../features/assignments.md "mention"). | Create audits or assessments. Reach the risk, governance or administration modules.                                              |
| Third-party respondent | The same answering capability as a Respondent, restricted to the questionnaire of the entity assessment the user was invited to. See [tprm.md](../../guides/tprm.md "mention").      | See or do anything outside that questionnaire. Create or update applied controls.                                                |
| Technical tester       | Create and run [technical postures](../../concepts/technical-postures.md) and their results, and manage the findings binders and findings that follow up on them.                | Everything else — read-only on assets, frameworks and perimeters, no access to audits or risk assessments.                        |

The _Technical tester_ role is only useful once the `posture_assessments` feature flag is on (default off) — see [Technical postures](../../concepts/technical-postures.md). Its user group is created on every domain regardless.

{% hint style="info" %}
Django superuser is given administrator rights automatically on startup.
{% endhint %}

### Global user groups

Once your instance is created, five user groups are already present:

* Global - Administrator
* Global - Analyst
* Global - Reader
* Global - Approver
* Global - Respondent

They give corresponding permissions on Global scope so on every object of your instance.

### Delegating user creation (PRO)

In the PRO edition, a sixth global group, _Global - User creator_, lets people other than administrators create users. Its _User creator_ role can do only two things: create users and see the list of users. It cannot put users in groups (that takes group-management rights, such as a domain manager has on their own domain's groups), and it cannot edit, deactivate or delete users; those stay with administrators.

Users always belong to the Global domain, so the role only exists in this Global group and is not granted on sub-domains. Like any role with a create permission, it makes its holder a [contributor](../../introduction/editions.md#contributor-seats).

A domain manager who also belongs to _Global - User creator_ can onboard someone end to end: create the user from the **Users** page, then add them to one of their domain's groups with **Add members** (see [Managing group members](#managing-group-members)). The same role can also be given to a [service account](../../integrations/service-accounts.md) that provisions users, on the Global domain.

### Domain user groups

They are created for each domain you add. For example, if you create a domain _R\&D_, there will be:

* R\&D - Domain Manager
* R\&D - Analyst
* R\&D - Reader
* R\&D - Approver
* R\&D - Respondent
* R\&D - Technical tester

They give corresponding permissions on the domain scope so on every object inside _R\&D_.

The _Third-party respondent_ group is the exception: it is not created upfront on domains, but on the [third-party workspace](../../concepts/third-party-risk.md#the-third-party-workspace) of an entity, when you invite that third party's contacts to answer a questionnaire. There is one workspace — and therefore one respondent group — per third party per domain, so a vendor assessed several times keeps the same access across rounds.

### The user groups list

The **User groups** page lists every group you may see, with:

* **Domain**: the domain the group belongs to. Use the domain filter to show the groups of one domain; the search field matches the group's name, which contains its role;
* **Users** and **Teams**: how many users are in the group and how many teams it is assigned to;
* **IdP groups**: how many IdP groups give it, shown when IdP groups are enabled.

Every column sorts. The counts cover what you are allowed to see, as the group's own **Users** and **Teams** tabs do.

### Cleaning unused groups

On an instance with many domains, most domain groups may never be used. **Clean unused groups**, on the **User groups** page, removes them in one go:

* it looks at each domain you manage, and removes the domain's groups only when **none** of them is in use. A domain keeps all its groups as long as one of them has a member, is assigned to a team, is given by an IdP group, is the audience of a portal or a quick form, is named in a workflow step that manages group membership, or is listed as an SSO default group. A group that a workflow works out only when it runs is not detected;
* on the domains it cleans, it also switches **Create IAM groups** off (see [Domains](../../concepts/domains.md)), so the groups are not created again;
* before anything is removed, it shows the domains concerned and how many groups each one loses, and asks you to confirm.

The button is shown to administrators and to domain managers, each for the domains they manage. Groups you created yourself and Global groups are never removed. To get a domain's groups back, tick **Create IAM groups** on the domain again.

### Managing group members

You can manage the members of a user group directly from the group's detail page. This is available to administrators, and to domain managers for the groups of their own domains: membership is governed by the *change user group* permission on the group's domain, so a domain manager can add or remove members without needing global user-management rights.

#### Adding members

Open the user group and click **Add members**. A picker opens, with a switch at the top for what it lists:

1. **Users**: the users that are not yet in the group;
2. **Teams**: the teams the group is not yet assigned to (see [Assigning a group to a team](#assigning-a-group-to-a-team)).

Then:

* type in the search field to filter the list: users by email, first name or last name, teams by name or description;
* with **Users** selected, tick **Include inactive** to also list deactivated users;
* tick the entries to add, or **Select all** for the page shown. A selection covers the page shown only, so confirm it before you search again or change page;
* click **Add members** to confirm. The picker stays open, so you can add more.

<figure><img src="../../.gitbook/assets/user-group-add-members.png" alt="Add members picker on a user group"><figcaption><p>Adding members to a user group</p></figcaption></figure>

#### Removing members

On the group's **Users** tab (1), tick the members to remove, then click **Remove from group**. Teams are removed the same way from the **Teams** tab (2):

<figure><img src="../../.gitbook/assets/user-group-remove-members.png" alt="Selecting members and removing them from the group"><figcaption><p>Removing selected members from a user group</p></figcaption></figure>

{% hint style="info" %}
Two safeguards apply: the last member of the *Global - Administrator* group can never be removed, and domain managers cannot remove themselves from a domain administrator group, or take it off the team that gives it to them — another administrator has to do it.
{% endhint %}

#### Assigning a group to a team

A user group can also be assigned to a team: everyone in the team then gets the group's role while they are in it.

* To assign it, click **Add members** and switch the picker from **Users** to **Teams**. It lists the teams you are allowed to edit that do not have the group yet.
* The group's **Teams** tab lists the teams it is assigned to. To take the group back, tick the teams there, then click **Remove from group**.

The *Global - Administrator* group cannot be assigned to a team. See [Assigning user groups to a team](teams.md#assigning-user-groups-to-a-team) for the rules.
