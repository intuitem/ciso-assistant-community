# Teams

**Teams** in CISO Assistant are used to group users who work together on the same security activities, such as risk assessments, compliance programs, or audits.&#x20;

Each team has a **Team Leader**, optional **Deputies**, and **Members**, making it easy to reflect real-world responsibilities and delegation. A team can also have a dedicated **team email address** for shared communications. Teams centralize ownership, collaboration, and notifications by allowing CISO Assistant to automatically reach the right people based on their role within the team.&#x20;

Tasks, assessments, assets, applied controls, etc., can be assigned to teams, in the same way as to users.

## Assigning user groups to a team

You can assign [user groups](user-groups.md) to a team. Everyone in the team (its leader, deputies and members) then gets the roles of those groups. Someone who leaves the team loses them straight away, and removing a group from the team takes it away from everyone in it.

To set it up, edit the team and pick the groups in the **User groups** field. You can also start from the group: on its page, click **Add members**, switch to **Teams** and pick the teams.

To see who gets what:

* a group's **Teams** tab lists the teams it is assigned to;
* in the users list, the **Team user groups** column shows the groups each user holds through teams, next to the groups they hold directly;
* on their own profile, a user sees these groups with their other user groups.

A few rules keep this safe:

* Assigning a group to a team, or removing it, needs the right to manage that group's members: the *change user group* permission on the group's domain. The same right is needed to change the leader, deputies or members of a team that has user groups, and to delete it. Without this rule, anyone who can edit a team could hand out access they do not manage.
* Assigning a group from the group's page also needs the right to edit the team, so only the teams you can edit are offered there. Taking the group back from a team only needs the right on the group.
* The *Global - Administrator* group cannot be assigned to a team. Add administrators to it directly.
* A domain manager who holds that role only through a team cannot drop the group from the team, leave the team or delete it. Another administrator has to do it.
* Third-party users and [service accounts](../../integrations/service-accounts.md) cannot be added to a team, and third-party users never get roles through one.
* In the PRO edition, people who get write permissions through a team's user groups take a [contributor seat](../../introduction/editions.md#contributor-seats), as if they were in the group directly.
