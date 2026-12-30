---
description: Answer seven questions about an application and get the security steps its project should follow
---

# Security in projects

Not every project needs a penetration test. Answer seven yes/no questions about the application a project builds or changes: it gets a **security tier**, and the project gets the security steps that fit it.

## Set it up once

Turn on **Project management** in the [feature flags](../configuration/settings/feature-flags.md), if it is off.

This also loads the form and the security steps. If **Project management** was already on and the form is missing, an administrator loads it with a first click on **Assess security needs**, in the **Security** tab of any project.

## Assess the security needs of a project

The tier belongs to the asset, not to the project: all the projects with the same **Main asset** share it. When it changes, their unstarted security steps follow, and the form names those projects before the result is accepted.

1. Open the project and go to its **Security** tab.
2. Click **Assess security needs**. If the project has no **Main asset** yet, pick the application, or type its name and it is created for you.
3. Answer the seven questions and click **Submit**.

If you have the rights to edit the asset and the project and to start a journey, the result applies at once. Otherwise it waits for a reviewer (see [below](#optional-let-project-teams-ask)). The answer about internet exposure also sets **Internet-facing** on the asset.

If the application already has a tier, click **Start the security steps** instead: there is nothing to answer again.

## What each tier asks for

| Step | Standard | Important | Critical |
|---|:---:|:---:|:---:|
| Intake | ✓ | ✓ | ✓ |
| Qualification | ✓ | ✓ | ✓ |
| Security self-check | ✓ | | |
| Security requirements and design review | | ✓ | ✓ |
| Code scans | | ✓ | ✓ |
| Penetration test | | | ✓ |
| Go-live sign-off | | ✓ | |
| Go-live sign-off by the central security team | | | ✓ |
| Follow-up in operation | ✓ | ✓ | ✓ |

The answers add up to 16 points at most: Important starts at 5, Critical at 10. Sensitive data makes the application at least Important, whatever the total.

{% hint style="info" %}
These steps only know the three tiers above. If you add your own tier in **Terminologies**, its projects only get the steps marked for all three. To give it more, use your own preset and list the tier's name under `tiers` in each step that applies to it (see [below](#optional-use-your-own-form)).
{% endhint %}

## Work through the steps

The **Security** tab shows the steps and their progress. Click **Open** to work on them: create or link the audit, risk assessment or findings of a step, which also starts it, then mark it as done. For a step with nothing to create or link, click **Start** first. Go-live steps work differently: they need an approval (see [below](#ask-for-the-go-live-approval)).

Once a step after the qualification is started, the project's **Main asset** can no longer change, so finished work always belongs to the right application. If that asset is deleted, create a new project for its replacement.

## Ask for the go-live approval

Nobody can mark a go-live step as done: it is completed when its approver approves.

1. On the go-live step, click **Request approval**.
2. Choose the approvers, people or teams, and add a message. The project's **Sponsor** is suggested if they can approve, except on the step kept for Critical applications. If an administrator set [default approvers](#optional-set-who-approves), they are shown and you cannot change them.
3. Click **Request approval** to send it.

The approval covers the project's **Main asset** and the work linked to the steps. Under **More**, you can untick some of that work, set a deadline or add approval stages. You can ask while earlier steps are still open.

Before you send, the form warns you if an approver cannot view some of the work. Leave that work out, or have access given to them. The approver sees the steps still open, the work left out, and any change of security tier with its reason.

Approvers find the request in **Assignments**, even when **Validations** is off in the feature flags. Then:

| What happens to the request | The go-live step |
|---|---|
| Approved | Done, with the approver and the date |
| Rejected, expired or dropped | In progress: you can ask again |
| Approval revoked | Back in progress |
| Request deleted | Not started |

To reopen an approved step, an approver revokes the approval. The work signed off is not locked.

When the application needs a go-live step, only an administrator or a manager of the domain can delete the journey. A request still waiting is then dropped.

An administrator can **Skip** a go-live step and must give the reason. If a request is waiting, it is dropped. An administrator or a manager of the domain can reopen a skipped step. If the tier is lowered afterwards, the skip also covers the go-live step of the lower tier.

The sign-off also shows on the project's **Security** tab and on the page of the asset.

## Follow all your projects

Open **Project management → Project security** to see which projects need you, and why. The page covers the open projects you can view: programs, portfolios, and closed or cancelled projects are left out.

Use **Projects** to create and manage projects: status, owner, dates. Use **Project security** to decide where security needs you. Both show the same projects.

Each project has one situation, the most urgent that applies:

| Situation | When |
|---|---|
| **Act now** | The application is live while a go-live step is still open, or with serious issues |
| **To decide** | The project is not qualified yet, or an approval is waiting |
| **At risk** | The project's ETA is within 30 days or past, and security steps are left |
| **On track** | None of the above. The reason tells how many steps are left |

An application is live when the **Lifecycle** of the main asset is **Active** or **Phasing out**. Critical and Important projects need a sign-off even before their steps are started. A step skipped by an administrator counts as signed off.

The table lists the most urgent projects first:

- **Security steps**: steps done or skipped, out of those that apply.
- **Compliance**: compliant requirements, out of the applicable ones, in the audits linked to the project's steps and those with its main asset under **Assets**. An audit about several assets counts for each of their projects.
- **Open issues**: open findings of **High** or **Critical** severity, and risk scenarios above the risk tolerance that are not accepted, in the work linked to the steps. Set a risk tolerance on the risk assessment, or its risks cannot be compared.
- **Next**: the next step, or who has to approve and since when.

**No audit** and **Not assessed** are gaps to fill, not good results. **Nothing to count** means there is an audit, but none of its requirements applies, or you can't view them. **--** means you can't be told, for instance because you only answer audits.

Below, two charts show the **Security tiers by domain** and the **Security steps by tier**. The figures and the charts always cover all the open projects you can view. Click one to filter the table. You can also search the table, and filter it by domain, security tier, security status and labels.

The project list has the same **Security status** filter. Its column picker also offers **Sign-off**, which shows where the go-live step stands, **Main asset** and **Lifecycle**.

{% hint style="info" %}
The page only uses the work you can view, so a colleague with other rights may see another situation. If your access does not cover the main asset or the security steps of a project, it is listed without a situation.
{% endhint %}

## If the tier is wrong

Open the asset and click **Force tier**, then give the reason. Every change is kept in the **Security tier history**.

The steps of the asset's projects follow the new tier. Steps already started or done stay as they are.

Go-live steps have rules of their own, so that nobody avoids a sign-off by changing the tier:

- **Lower tier**: an open go-live step stays, and stands in for the one of the lower tier. The approver sees who changed the tier and why.
- **Important to Critical**: the Critical step replaces the Important one, unless that one is approved or its request is still waiting. An approval already given stays on record, and the Critical one is needed too.
- **Your own tiers** have no order: open go-live steps stay.

## Optional: set who approves

By default, the person asking chooses the approvers. An administrator can decide instead:

1. Open **Journeys** and find the template under **Available Templates**. It is there once its library is loaded, or once a first project has started its steps.
2. On its card, click **Default approvers**.
3. For each step that needs an approval, choose the approvers, people or teams.
4. If some domains have their own approvers, click **Add an exception** and choose the domain.
5. Click **Save**. Each step is saved on its own.

An exception also applies to sub-domains, and the closest domain wins. The domain that counts is the one of the project's steps, not the one of the asset. A step without default approvers leaves the choice to the person asking.

Changes only apply to new requests. To apply them to a request already sent, drop it and ask again. Updating the library keeps your default approvers.

Where one approver is enough, the person asking and people who left are skipped. If nobody is left to approve, or if every approver must approve and one of them cannot, the request is refused until an administrator updates the default approvers.

## Optional: let project teams ask

People without edit rights can answer too, and a reviewer accepts the result from **Requests**. The reviewer needs the right to edit the asset and, if the form names a project, to edit that project, or create it if it is new, and to start its steps. Otherwise the request cannot be accepted. For this, turn on **Forms and Requests** in the feature flags. To offer the form outside the project page, publish it and add it to a portal. There, **Project name** is optional. If it is filled in, the project is created too, with its security steps ready to start. See [Quick forms and requests](../concepts/quick-forms.md) and [Portals](../features/portals.md).

The person who sent the request becomes the owner of the new project. That gives them no access to its domain: to have them answer an audit afterwards, an administrator first adds them to the domain's **Respondent** group. Then create the audit from its step and assign them the requirements. Without that group, the assignment is sent but they don't see it. See [Assignments / respondent mode](../features/assignments.md).

## Optional: use your own form

In the library builder, copy the form into a draft with **Import objects (clone)**, then change its questions, points and rules. Every form that starts a project's security steps gets its own button on the **Security** tab. See [Library builder](../configuration/authoring/library-builder.md).

The points needed for each tier and the preset that brings the steps are set under `on_accept` in the library's YAML file. The builder keeps them but does not show them: export the library, edit the file, then bring it back with **Import YAML**.
