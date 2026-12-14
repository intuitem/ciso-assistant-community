---
description: >-
  Which features of CISO Assistant use AI, which model they use, what data
  reaches it, and how each one is switched on. Written for security and
  procurement reviews.
---

# AI in CISO Assistant

Compatible with: SaaS or on-premises, CE or Pro

CISO Assistant ships no AI model of its own and sends nothing to an AI service unless you configure one. AI comes in through two routes, both off by default:

* **The built-in assistant, with your own model.** You choose the model and where it runs: on your servers, or at a provider you have approved. Every AI feature inside the product uses that one model.
* **MCP, with your own AI app.** Teams that already use an assistant or an agent (Claude, ChatGPT, Microsoft Copilot Studio...) connect it to CISO Assistant. The AI runs in that app, under that vendor's terms, and reaches your data with the rights of the user who connected it.

intuitem does not track how you use these features and does not train any model on your data. The code is open source, so every statement on this page can be checked in the repository.

## What uses AI

| Feature | What it does | Model used |
| --- | --- | --- |
| Chat assistant | Answers questions about your data and frameworks, in natural language | The model you configure |
| Guided flows in the chat | Suggests controls, risk treatments and evidence, helps with EBIOS RM workshops, imports a document, rehearses an audit on the auditor pre-read. Proposals are shown for a person to accept | The model you configure |
| Questionnaire autopilot | Pre-fills a questionnaire from your existing data, with citations | The model you configure |
| **Ask AI for values** and **Ask AI for text** workflow steps | Classify or summarise text inside an automated workflow | The model you configure |
| Search behind the assistant | Finds the passages of your data and frameworks that are relevant to a question, by meaning rather than exact words | By default, a small embedding model that runs inside the backend, with no external call. If you set **Embedding backend** to Ollama, your Ollama server |
| MCP server | Lets an outside AI app read, and if you allow it change, your data | The app's own model, not configured in CISO Assistant |

Features with "assistant" or "suggestion" in their name are not all AI. [Controls autosuggestion](../features/controls-autosuggestion.md) follows the reference controls of your frameworks, and the [Scoring assistant](../features/scoring-assistant.md) is a fixed OWASP questionnaire. Neither calls a model.

## Off until you turn it on

| Route | What has to happen |
| --- | --- |
| Built-in assistant | The backend and worker are started with `ENABLE_CHAT=True` (on SaaS, on request to support), an administrator turns on the **Chat mode** feature flag, then fills in the **Chat / AI assistant** settings. See [Setting up the AI assistant](ai-assistant-setup.md) |
| Workflow AI steps | Use the model saved under **Chat / AI assistant**, and run whenever a published workflow contains one. They do not check `ENABLE_CHAT` or **Chat mode**, so turning the assistant off does not stop them: unpublish or edit those workflows too. With nothing saved there, the defaults apply: Ollama at `http://localhost:11434` with the `mistral` model. The step fails only if no such server answers, so do not count on empty settings to stop it |
| MCP | An administrator turns on **AI app connections (MCP)**, and each user needs **Can connect AI apps (MCP)** in their profile. See [MCP setup guide](mcp.md) |
| Changes made through MCP | Off unless an administrator also turns on **AI apps may change data (MCP)**. Until then, connected apps can only read |

Without `ENABLE_CHAT`, the **Chat mode** flag does not even appear in the settings.

## Where your data goes

**With the built-in assistant**, a question travels like this:

1. The backend turns the question into a vector. By default it uses the embedding model that runs inside it, whose files are part of the container image, so this step needs no network access.
2. It looks up matching passages in Qdrant, the vector database at the address set by `QDRANT_URL`: the one shipped next to the backend, unless you point it elsewhere. Only objects the user is allowed to see are returned.
3. It sends the question, those passages and the conversation so far to the model you configured.
4. The answer is streamed back, and the conversation is stored in your CISO Assistant database.

With the default setup, step 3 is the only one where data leaves the platform, and it goes to the model you chose. A model served on your own network keeps everything in-house. A hosted provider receives the prompts and the retrieved passages, under its own terms: [Hosted AI providers](ai-providers.md) compares the options. If you set **Embedding backend** to Ollama, step 1 calls your Ollama server instead, and so does indexing: the text of your objects, frameworks and uploaded documents is sent there to be turned into vectors. Run that server on your own network to keep this in-house. Qdrant, for its part, stores the text of everything indexed alongside its vectors, so an external Qdrant holds a copy of that text.

**With MCP**, the AI app calls the CISO Assistant API with the connecting user's token. It sees what that user can see, no more, and every change it makes is recorded in the audit log under that user. What the app does with what it reads is governed by its vendor's terms, not by CISO Assistant.

## Guardrails

* **A person decides.** The guided flows propose; nothing they suggest is recorded until a user accepts it.
* **AI does not fill in decisions directly.** A workflow cannot write an AI answer into a field with a fixed set of values, such as a status, a severity or a result. That would record a guess as someone's decision. A workflow can still branch on the answer with a Condition and write a value chosen by its author on each branch. That rule is written by a person and visible in the workflow, but it runs without anyone approving each result, so review workflows that do this as you would any automated decision. See [Workflow actions](../features/workflows/actions.md).
* **Same permissions as the user.** The assistant and MCP both act within the rights and domains of the user, never as an administrator.
* **Read-only by default over MCP.** Write access is a separate switch, because an AI app can be misled by text it reads.

## Checklist for a security review

* Is `ENABLE_CHAT` set on the backend and worker? If not, the built-in assistant does not exist on this instance.
* Is **Chat mode** on, which model is configured under **Chat / AI assistant**, is **Embedding backend** set to Ollama, and where does `QDRANT_URL` point? Those are the only places data is sent to.
* Is the model on your network, or with a provider whose terms you have reviewed?
* Are **AI app connections (MCP)** and **AI apps may change data (MCP)** on, and which users have **Can connect AI apps (MCP)**?
* Which AI apps are your users allowed to connect, under your own AI policy?
* Do published workflows contain **Ask AI for values** or **Ask AI for text** steps? They keep running when the assistant is turned off, and any that branch on an AI answer to set a status deserve the same review as other automated decisions.

## Related pages

* [Setting up the AI assistant](ai-assistant-setup.md)
* [Hosted AI providers](ai-providers.md)
* [Paul, the EBIOS RM model](paul.md): an open model from intuitem that you can run yourself
* [MCP setup guide](mcp.md)
* [Feature flags](../configuration/settings/feature-flags.md)
