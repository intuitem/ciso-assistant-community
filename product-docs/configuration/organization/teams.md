# Teams

**Teams** in CISO Assistant are used to group users who work together on the same security activities, such as risk assessments, compliance programs, or audits.&#x20;

Each team has a **Team Leader**, optional **Deputies**, and **Members**, making it easy to reflect real-world responsibilities and delegation. A team can also have a dedicated **team email address** for shared communications. Teams centralize ownership, collaboration, and notifications by allowing CISO Assistant to automatically reach the right people based on their role within the team.&#x20;

Tasks, assessments, assets, applied controls, etc., can be assigned to teams, in the same way as to users.

## Assigning user groups to a team

You can assign [user groups](user-groups.md) to a team. Everyone in the team (its leader, deputies and members) then gets the roles of those groups. Someone who leaves the team loses them straight away, and removing a group from the team takes it away from everyone in it.

To set it up, edit the team and pick the groups in the **User groups** field. A group's **Teams** tab lists the teams it is assigned to.

A few rules keep this safe:

* Assigning a group to a team, or removing it, needs the right to manage that group's members: the *change user group* permission on the group's domain. The same right is needed to change the leader, deputies or members of a team that has user groups, and to delete it. Without this rule, anyone who can edit a team could hand out access they do not manage.
* The *Global - Administrator* group cannot be assigned to a team. Add administrators to it directly.
* Third-party users never get roles through a team.
* In the PRO edition, people who get write permissions through a team's user groups take a [contributor seat](../../introduction/editions.md#contributor-seats), as if they were in the group directly.
