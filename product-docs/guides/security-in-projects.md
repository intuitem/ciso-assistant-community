---
description: Answer seven questions about an application and get the security steps its project should follow
---

# Security in projects

Not every project needs a penetration test. Answer seven yes/no questions about the application a project builds or changes: it gets a **security tier**, and the project gets the security steps that fit it.

## Set it up once

Turn on **Project management** in the [feature flags](../configuration/settings/feature-flags.md), if it is off.

The first click on **Assess security needs** loads the form for you if you are allowed to load libraries. Otherwise, ask an administrator to load **Application security qualification** from **Libraries**.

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

The **Security** tab shows the steps and their progress. Click **Open** to work on them: create or link the audit, risk assessment or findings of a step, which also starts it, then mark it as done. For a step with nothing to create or link, such as a go-live one, click **Start** first.

Once a step after the qualification is started, the project's **Main asset** can no longer change, so finished work always belongs to the right application. If that asset is deleted, create a new project for its replacement.

{% hint style="warning" %}
The go-live steps record a decision, they do not enforce it: anyone who can edit the journey can mark them as done.
{% endhint %}

## If the tier is wrong

Open the asset and click **Force tier**, then give the reason. Every change is kept in the **Security tier history**.

The steps of the asset's projects follow the new tier. Steps already started or done stay as they are.

## Optional: let project teams ask

People without edit rights can answer too, and a reviewer accepts the result from **Requests**. The reviewer needs the right to edit the asset and, if the form names a project, to edit that project, or create it if it is new, and to start its steps. Otherwise the request cannot be accepted. For this, turn on **Forms and Requests** in the feature flags. To offer the form outside the project page, publish it and add it to a portal. There, **Project name** is optional. If it is filled in, the project is created too, with its security steps ready to start. See [Quick forms and requests](../concepts/quick-forms.md) and [Portals](../features/portals.md).

## Optional: use your own form

In the library builder, copy the form into a draft with **Import objects (clone)**, then change its questions, points and rules. Every form that starts a project's security steps gets its own button on the **Security** tab. See [Library builder](../configuration/authoring/library-builder.md).

The points needed for each tier and the preset that brings the steps are set under `on_accept` in the library's YAML file. The builder keeps them but does not show them: export the library, edit the file, then bring it back with **Import YAML**.
