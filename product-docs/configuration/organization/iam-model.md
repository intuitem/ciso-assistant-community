---
description: Deep dive into CISO Asisstant IAM model
---

# Understanding the IAM model

Access security is a foundational aspect of any risk or compliance management platform. In this article, we’ll explore how **authentication**, **authorization**, and **accounting** — the three pillars of the AAA model — are structured and applied within **CISO Assistant**.

***

### 1. Authentication: SAML vs OIDC <a href="#ember923" id="ember923"></a>

CISO Assistant integrates with leading identity providers (IdPs) via **SAML** and **OIDC**, enabling secure and seamless single sign-on (SSO).

#### SAML <a href="#ember925" id="ember925"></a>

* legacy protocol based on XML
* common in large enterprises, especially for AD
* browser-based redirection with signed assertions

#### OIDC (OpenID Connect) <a href="#ember927" id="ember927"></a>

* modern standard built on OAuth2
* uses JWT tokens for identity transport
* also browser-based, but more lightweight and versatile

> **Recommendation**: If your IdP supports both, **prefer OIDC** — it's more modern, flexible, and aligned with today’s security practices.

***

### 2. MFA <a href="#ember930" id="ember930"></a>

Multi-Factor Authentication (MFA) is critical for access protection. CISO Assistant supports MFA in two distinct modes, depending on how users authenticate:

#### SSO-Based Authentication (SAML / federated OIDC) <a href="#ember932" id="ember932"></a>

* MFA is handled entirely by the identity provider (IdP)
* the IdP enforces the policy (push notifications, TOTP, biometrics, etc.)

#### Local Authentication <a href="#ember934" id="ember934"></a>

* for local accounts, CISO Assistant includes native MFA
* based on **TOTP** (e.g., Google/Microsoft Authenticators) and **WebAuthn / passkeys** (hardware security keys, platform authenticators)
* recovery codes are issued at enrolment so the user can self-recover from a lost factor
* if a user loses every factor and runs out of recovery codes, an **administrator can disable their MFA** from the user's edit page — see [Setting up MFA → Admin recovery](../mfa.md#admin-recovery-disabling-another-users-mfa). The link is hidden on your own edit page; to disable your own MFA, use the standard MFA settings page on My profile → Settings.

***

### 3. Authorization: Structured and Hierarchical RBAC <a href="#ember936" id="ember936"></a>

CISO Assistant implements a robust **Role-Based Access Control (RBAC)** model that balances flexibility, clarity, and operational simplicity.

#### Fine-Grained Permissions <a href="#ember938" id="ember938"></a>

Each object type has granular **CRUD permissions** (create, read, update, delete). This model applies across all business entities: users, backups, risks, policies, incidents, data processing, and more. There are more than 200 permissions in CISO Assistant.

Where some details of an object are only for some viewers, **View** gives the base view and a separate permission adds the rest. Compliance assessments have one: **View** gives the respondent view, and **See all requirements (auditor view)** adds the auditor view. Users have one too: **View** lists users with what pickers and owner fields need (name, email, visible groups), and **View full user record** adds their sign-in and administration details (superuser flag, MFA status, expiry date, local login, AI app connections and personal access tokens allowed or not, provisioning, observation). **Administrator** and **Reader** hold the full record; the other roles that see users hold **View** only. Users live in the Global domain, so only assignments on Global make the difference: a Global reader sees the full record, a reader on a domain doesn't. **Change** on users, assigned on Global, also shows the full record. Everyone sees their own full record. A user's audit trail follows the same rule. The **Users** page is listed for holders of the full record on Global, and for those who can change or create users there. Third-party users are listed only to those who can see one of their representatives or the full user record, and to themselves.

#### Predefined Roles <a href="#ember940" id="ember940"></a>

Permissions are grouped into a small set of **standard roles** — Administrator, Domain manager, Analyst, Reader, Approver, Respondent, Third-party respondent and Technical tester, plus User creator in the PRO edition.

See [User groups → Roles](user-groups.md#roles) for what each of them can and cannot do.

#### Hierarchical Domains <a href="#ember943" id="ember943"></a>

Roles are assigned **within a domain** — a flexible concept representing any relevant business context.

For example, a domain can represent:

* a **legal entity**
* a **country** or **region**
* a **subsidiary**
* a **business unit**
* any other meaningful organizational structure

> Domains are **hierarchical**: a role assigned to a parent domain (e.g., "Group") automatically applies to all its subdomains (e.g., subsidiaries, teams).

#### Role Assignments <a href="#ember948" id="ember948"></a>

Access control is defined via explicit assignments:

> _A role_ ➡️ _on a domain_ ➡️ _for a user group_

#### User Groups <a href="#ember951" id="ember951"></a>

Users **do not have direct roles**. They get the roles of the user groups they hold, in three ways that add up:

* **directly**: they are in the group;
* **through a team**: they are the leader, a deputy or a member of a [team](teams.md#assigning-user-groups-to-a-team) the group is assigned to, for as long as they stay in the team. Third-party users never get roles this way;
* **through an IdP group**: they are in an [IdP group](../sso/scim.md) mapped to the group, whether SCIM pushed the membership or the SSO login carried it (when the `idp_groups` or `jit_provisioning` feature flag is on).

Groups act as the central pivot for managing access:

* receive role assignments
* grant those roles to their members, to the people of the teams they are assigned to, and to the users of the IdP groups mapped to them
* defined locally

[Service accounts](../../integrations/service-accounts.md) are the exception: they are never in a group, a team or an IdP group, and hold a single direct role assignment instead.

🚀 This simple yet powerful model accommodates the vast majority of real-world access scenarios. And when needed, the system is fully extensible: it supports **custom roles**, **custom role assignments**, and **custom user groups** to fit even the most specific organizational needs.

***

### 4. Machine Identity: Personal Access Tokens with Expiration & Control <a href="#ember956" id="ember956"></a>

CISO Assistant doesn’t just secure human access — it also supports secure, auditable access for **automated systems** and **integrations** through **Personal Access Tokens (PATs)**.

#### Definition <a href="#ember958" id="ember958"></a>

A **Personal Access Token** is a time-limited secret that allows a script, CI/CD pipeline, or service to authenticate with the platform's API on behalf of the user who created it — without requiring an interactive login. Integrations that should not depend on a person use a [service account](../../integrations/service-accounts.md) instead, which authenticates on its own through the OAuth2 client credentials grant.

#### Key features <a href="#ember960" id="ember960"></a>

* **time-bounded**: expiration is mandatory
* **RBAC-compliant**: inherits the creator’s permissions
* **revocable**: can be revoked by user or admin

#### Governance controls <a href="#ember962" id="ember962"></a>

* admins can turn PATs off per user, which deletes that user's existing tokens at once (see [Generating a PAT](../../integrations/pat.md#who-can-use-personal-access-tokens))
* all tokens are auditable and managed via UI or API

> This ensures **tight control over non-human access**, balancing automation flexibility with strict security hygiene.



### 5. Illustration <a href="#ember969" id="ember969"></a>

The following schematic illustrates the fundamental concepts of IAM in CISO Assistant.

<figure><img src="../../.gitbook/assets/iam-model.svg" alt="Users reach the EMEA - Reader group directly, through a team, through an IdP group, or through a script using their personal access token. The group's role assignment gives the Reader role on the EMEA domain and its sub-domains. A service account takes the group's place in its own role assignment. Roles are sets of permissions."><figcaption><p>A role assignment ties a role to a domain for a user group, or for a service account.</p></figcaption></figure>

A user reaches a user group in one of the three ways described in [User Groups](#ember951); an agent using their personal access token acts with the same permissions. A [service account](../../integrations/service-accounts.md) (dashed) takes none of these paths: it takes the group's place in a role assignment of its own, with either a built-in role or a dedicated role holding the permissions picked for it. The permissions shown are examples, not the full lists.

### 6. Default role mechanism

Every domain has **members**: the people its own and its sub-domains' IAM groups grant roles to, whether they are in a group directly, through a team or through an IdP group. A domain can carry a **default role** — the role it grants its members, on the domain itself: never recursively, and only there.

For example: if the **Domain** domain has the **Baseline reader** default role, then a user granted any role on **Domain** itself or on its sub-domain **ChildDomain** through the IAM groups is a member of **Domain**, and receives **Baseline reader** on it.

Who is *not* a member follows from the definition — no exception list to remember:

* **third parties** hold their grants inside third-party workspaces, which are not the domain's groups → never members;
* **service accounts** hold direct role assignments — no group grants them anything, so they read exactly what their own assignment names (least privilege by design);
* a grant made outside the IAM groups (a direct assignment) gives exactly what it names, nothing ambient;
* deactivated users cannot sign in and therefore exercise no permission at all.

Only roles containing view permissions can be used as a default role, and enclave domains cannot carry one.

Configuring default roles is an **enterprise** capability: the domain form exposes the control there, and it can be tuned per domain — set to a narrower view-only role, or **cleared entirely** for domains that should share nothing ambiently. Clearing the root domain's default role gives the instance an **explicit-grant policy**: no ambient visibility at all, every access traceable to an assigned role. If the root domain carries a custom default role, leave **View full user record** out of it, or every member sees every user's full record. In the community edition, the default role exists only on the root domain, fixed to **Baseline reader**, and cannot be changed.

#### Can I make an object visible to all users without attaching it to global?

Yes — the shelf pattern: attach the object to a sub-domain (e.g. named "shared"), and add the intended readers, or their team, to that sub-domain's reader group. This uses ordinary role assignments only, works for any object type, and the audience is exactly the people the group reaches — its members, the people of its teams and the users of its IdP groups: explicit and auditable.

### 7. Accounting: Full Audit and Traceability <a href="#ember965" id="ember965"></a>

CISO Assistant includes native tracking of all key actions:

* logins, restorations, configuration changes, approvals…
* a searchable audit log accessible via the UI or API

> This enables complete accountability over critical operations.

### In Summary <a href="#ember969" id="ember969"></a>

CISO Assistant's AAA model is built on:

* **Open standards** (SAML, OIDC, TOTP, RBAC)
* A **structured yet manageable authorization system**
* **secure automation** through scoped, revocable **Personal Access Tokens** (PATs)
* **Built-in traceability** from the ground up

It supports complex organizations while remaining readable, scalable, and compliant with modern security expectations.
