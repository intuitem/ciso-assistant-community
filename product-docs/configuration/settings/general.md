# General settings

Instance-wide settings that don't belong to a more specific category. Grouped here by intent — the order in the UI may differ.

## Display and interface

- **Security objective scale** — the labels used for ratings of security objectives (e.g. C/I/A).
- **EBIOS radar configuration** — the max radius and the green / yellow / red zone radii used to draw the EBIOS RM radar chart.
- **Aggregated scenario matrix** — toggles the aggregated view of scenarios on the risk-matrix display.
- **Risk matrix axis options** — `swap axes`, `flip vertical`, custom axis labels. Cosmetic adjustments to how every risk matrix is rendered.
- **Display qualifications as risk categories** — swaps the term _qualification_ for _risk category_ throughout the interface: field labels on risk scenarios, incidents, feared events, escalation thresholds and quantitative risk scenarios, plus the matching filters and analytics charts. The values themselves (confidentiality, integrity, …) are managed as [terminology](../../concepts/terminology.md) either way.
- **Quick forms: default answering mode**: how quick forms are answered, **Classic** (a page at a time) or **Modern** (one question at a time). Defaults to **Classic**, and each form can pick its own. See [Quick form answering modes](../../features/quick-form-answering-modes.md).

## Language

- **Default language** — fallback locale for users who haven't picked a preference and for system-generated emails. Must be one of the languages enabled in the instance build.

## Date format

- **Default date format** — the format new users start with. **Force date format for all users** applies the saved default to every existing user once. See [Date format](../date-format.md#set-a-default-for-the-organisation).

## Reports

- **Report time zone**: the time zone used for the times printed in reports and exports, `UTC` by default. See [Report time zone](../report-time-zone.md).

## Money

- **Currency** — the unit used when displaying applied-control costs and quantitative-risk amounts.
- **Daily rate** — default daily cost used when expressing effort in monetary terms.
- **Conversion rate** — write-only field used when changing the currency to convert existing cost amounts in one operation.

> When you change the currency with a conversion rate, the platform sweeps every applied control's cost structure and applies the conversion. Without a conversion rate it just relabels — the numbers stay the same.

## Behaviour

- **Allow self-validation** — whether a user can validate workflows they themselves created. Off by default for separation-of-duty reasons.
- **Allow the same approver on several stages** — whether one person can approve more than one stage of the same [validation](../../concepts/validation-flows.md#approvers-and-stages). Off by default.
- **Four-eyes review of evidences** — when on, whoever uploaded an evidence file cannot approve or reject it in the [evidence review](../../concepts/evidence.md#review). Next to **Allow self-validation**, under **Workflows**.
- **Auto-lock overdue assessments**: when on, audits that belong to a campaign or a third-party assessment are locked and moved to **In review** the night after their due date passes. Audits already **Done** or **Deprecated** are left as they are. Off by default, under **Workflows**.
- **Show warning on external links** — interstitial prompt before opening links that leave the platform.
- **Enforce MFA** — make multi-factor authentication mandatory for every user account.
- **Allow assignments to entities** — whether requirements and tasks can be assigned to third-party entities (not just internal users).
- **Mapping max depth** — how many frameworks a chained mapping path may span when projecting one framework onto another, counted as nodes in the path (2–5, default 3). A value of 3 allows one pivot — A → B → C. See [transitive inference](../../concepts/mappings.md#transitive-inference-pivot-mappings).

## Retention

- **Built-in metrics retention (days)** — how long built-in metric samples are kept before being aged out. Minimum 1.

## Notifications

- **Enable email notifications** — master switch for outbound email notifications. It doesn't affect the in-app [notification inbox](../../features/notifications.md). See also [Setting up mailer](../../installation/mailer.md).

## AI / LLM provider

These settings drive the optional AI features (chat mode, agentic workflows, RAG over the knowledge base):

- **LLM provider** — which model server the platform calls: `Ollama`, or `OpenAI-compatible (hosted gateway or local server)` for any server speaking the OpenAI chat completions API, hosted or local.
- **Ollama base URL**, **Ollama model**, **Ollama embedding model** — used when the provider is Ollama.
- **API base URL**, **Model name**, **API key** — used when the provider is OpenAI-compatible. The key is write-only and never returned by GET.
- **Embedding backend** — which backend powers semantic search over knowledge. Local sentence transformers or Ollama; hosted providers are not offered here, so selecting one for the LLM leaves embeddings where they are.
- **System prompt** — system prompt prepended to chat-mode conversations.
- **Send temperature to the model** and **Temperature** — whether to pass a sampling temperature, and its value. Some servers reject the parameter, which is why it can be switched off.

To connect a hosted service such as OVHcloud AI Endpoints or OpenRouter, see [Hosted AI providers](../../integrations/ai-providers.md).

{% hint style="warning" %}
**Local or self-hosted LLMs.** The **Ollama URL** and OpenAI **API base URL** are checked when you save them and must resolve to a public address — private, loopback, and internal IPs are rejected to prevent server-side request forgery (SSRF). To point at a local or in-network model (for example Ollama on `localhost`, LM Studio, or an in-cluster endpoint), start the backend with the environment variable `ALLOW_PRIVATE_NETWORK_REQUESTS=True`. (This variable was previously named `WEBHOOK_ALLOW_PRIVATE_IPS`; the old name is no longer recognized.)
{% endhint %}

## Analytics

- **Default custom analytics dashboard** — UUID of the dashboard shown by default on the analytics page.

## Audits

- **Score scale** — the organisation default scale, proposed on the audit form for frameworks without a scale of their own. Pick a preset (**0–100**, **0–5**, **1–5**, **1–4**, **0–3**) or **Custom** to set your own **Minimum score** and **Maximum score** (whole numbers). A custom scale of up to 11 levels can name each level, one column per language (**Add translation**); the first column is shown to anyone whose language has no label. Wider scales are continuous and carry no labels. Defaults to **0–5**. Changing it affects new audits only — existing audits keep their scale. See [Choosing the score scale](../../guides/customize-audit.md#choosing-the-score-scale).
- **Show the documentation score first** — where an audit shows both scores (requirement tree, requirement page and form, table mode, auditee view, Advanced Analytics), shows the documentation score before the implementation score, as tools such as the CCB CyFun self-assessment do. Off by default: implementation first.

## Domain-tree audit inheritance

Shown only when the **Domain-tree audit inheritance** feature flag is on (under the **Audits** group).

- **Domain inheritance strategy** — when the same framework is audited at several levels of the domain tree, decides how a child audit combines results with its parent audits. Options: _No inheritance_ (default), _Parent always wins_, _Child always wins_, _Best case (optimistic)_, _Worst case (prudent)_. Scores from a different scale are normalised to the top parent's scale. This one org-wide setting drives the **Combined view** on the [Framework report](../../features/framework-report.md#combined-view-domain-tree-inheritance) and the inheritance panel in [Advanced Analytics](../../features/audit-analytics.md). Leaving it on _No inheritance_ keeps the feature dormant even with the flag enabled.
