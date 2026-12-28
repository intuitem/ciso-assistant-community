---
description: >-
  This guide explains how to connect your AI assistant to CISO Assistant using
  the Model Context Protocol (MCP). Once set up, you'll be able to ask your AI
  to create risk assessments, manage compliance
---

# MCP setup guide

Compatible with: SaaS or on-premises, CE or Pro

Tested MCP clients: Claude Desktop, Claude Code, LM Studio, OpenWebUI, ChatGPT desktop app

{% hint style="info" %}
**The server now runs on version 2 of the MCP Python SDK.** Nothing changes for
clients: the endpoint, the token headers and the negotiated protocol versions
(`2024-11-05` to `2025-11-25`) are the same, so existing Claude, ChatGPT and
Copilot Studio connections keep working as configured.

- **Running from source (stdio):** `git pull`. The `uv run` command in your
  client configuration installs the new dependencies on its next start.
- **Docker Compose:** pull the new images and recreate the `mcp` service.
- **Custom tools:** code of your own that imports `mcp.server.fastmcp` must
  switch to `from mcp.server.mcpserver import MCPServer`. See the
  [SDK migration guide](https://py.sdk.modelcontextprotocol.io/v2/migration/).
{% endhint %}

### What is MCP?

MCP (Model Context Protocol) allows AI assistants like Claude to interact with external tools and services. Think of it as giving your AI a set of capabilities to read and write data in CISO Assistant.

The CISO Assistant MCP server provides **161 tools** covering:

- Risk management (assessments, scenarios, matrices)
- Compliance audits (frameworks, requirements)
- Asset management
- Third-party risk management (TPRM)
- EBIOS RM methodology
- Privacy / GDPR records (processings, personal data, data subjects, breaches, right requests)
- Findings, evidences, policies and managed documents
- Threat models, TTP catalogs (tactics, techniques) and CWEs

Most tools are dedicated to one object type. Three are generic and work across
every supported type: `list_objects`, `get_object` and `count_objects`.

Use `count_objects` for any question whose answer is a number — "how many
vulnerabilities are exploitable?", "what is the breakdown of controls by
status?". It returns exact server-side counts rather than counting rows, so the
answer stays correct however large the register is.

### Choosing a transport

The server speaks two transports. **stdio is the default and the right choice for
most people.**

**stdio (default)** — the AI client starts the MCP server as a subprocess on your
machine.

1. **No open ports** - nothing listens on the network, so there is no new attack surface.
2. **Network control** - every API call to CISO Assistant leaves from your own machine, through your existing firewall rules and proxies.
3. **Simpler security model** - no credential travels between the client and the MCP server, and there is no CORS or network authentication to configure.
4. **Works offline** - the server itself runs locally; only the CISO Assistant API calls need the network.

Use stdio with Claude Desktop, Claude Code, LM Studio, Cursor, the ChatGPT desktop
app and any other client that can launch a local process.

**Streamable HTTP** — the server listens on a port and several users share it.
Choose this only when the client cannot start a local process, which is the case
for **ChatGPT on the web** and **Microsoft Copilot Studio**, since those run in the
vendor's cloud rather than on your machine.

The trade-off is real: HTTP means a listening service, and for a cloud client it
means that service must be reachable from the internet. See
[Streamable HTTP transport](#streamable-http-transport) below.

### Step 0: Get the MCP Server Code

The MCP server code is included in the CISO Assistant repository. You need to download it to your machine first.

#### Option A: Clone with Git (recommended)

```bash
git clone https://github.com/intuitem/ciso-assistant-community.git
cd ciso-assistant-community/cli
```

This makes it easy to update later with `git pull`.

#### Option B: Download as ZIP

1. Go to <https://github.com/intuitem/ciso-assistant-community>
2. Click the green **Code** button
3. Select **Download ZIP**
4. Extract the ZIP file to a folder of your choice
5. Navigate to the `cli` folder inside

> **Note:** The MCP server lives in the `cli` folder. You'll need the full path to this folder for the configuration steps below.

---

### Prerequisites

Before you begin, make sure you have:

1. **CISO Assistant running** - Either locally or on a server (can be the same machine or a remote server). The API must be reachable from the machine running the MCP server, which means that machine's IP must be in the [Allowed IP whitelist](../configuration/settings/infra-config-allowed-ip.md). On **SaaS**, IP filtering is already enabled — just add your IP under **Settings → Infrastructure**. **On-premises** administrators should enable it first (`ENABLE_INFRA_CONFIG_MANAGEMENT=True`) and add their IPs. Remember that allowlist changes take about 10 minutes to apply.
2. **Python 3.14+** installed
3. **uv** package manager (recommended) - Install with:

   ```bash
   # macOS/Linux
   curl -LsSf https://astral.sh/uv/install.sh | sh

   # Windows
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

### Step 1: Generate a Personal Access Token (PAT)

You need a token to authenticate the MCP server with CISO Assistant:

1. Log in to CISO Assistant
2. Click on your profile icon (top right)
3. Go to **Settings** → **Personal Access Tokens**
4. Click **Create Token**
5. Give it a name (e.g., "MCP Integration")
6. Copy the token - you'll need it in the next step

> **Important:** Save this token somewhere safe. You won't be able to see it again.

> **Note:** The server works only while your account may use personal access tokens. If an administrator turns them off for you, your token is deleted and the server stops working. See [Who can use personal access tokens](pat.md#who-can-use-personal-access-tokens).

### Step 2: Configure the MCP Server

Navigate to the `cli` folder in your CISO Assistant installation:

```bash
cd /path/to/ciso-assistant-community/cli
```

Create your configuration file:

```bash
cp .mcp.env.example .mcp.env
```

Edit `.mcp.env` with your details:

```env
# Your Personal Access Token from Step 1
TOKEN=your-token-here

# Your CISO Assistant API URL
API_URL=http://localhost:8000/api

# Set to "true" if using HTTPS with a valid certificate
# Set to "false" for local development or self-signed certs
VERIFY_CERTIFICATE=false
```

**Common API URLs:**

- Local Docker setup: `http://localhost:8000/api`
- Local development: `http://127.0.0.1:8000/api`
- Production server: `https://your-server.com/api`

---

### Setup for Claude Desktop

Claude Desktop uses a JSON configuration file to know about MCP servers.

#### Find your config file location

| Operating System | Config File Path                                                  |
| ---------------- | ----------------------------------------------------------------- |
| macOS            | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows          | `%APPDATA%\Claude\claude_desktop_config.json`                     |
| Linux            | `~/.config/Claude/claude_desktop_config.json`                     |

#### Create or edit the config file

If the file doesn't exist, create it. Add the following configuration:

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ]
    }
  }
}
```

**Replace `/path/to/ciso-assistant-community/cli`** with your actual path.

#### Example paths by OS

**macOS:**

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "uv",
      "args": [
        "--directory",
        "/Users/yourname/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ]
    }
  }
}
```

**Windows:**

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\Users\\yourname\\ciso-assistant-community\\cli",
        "run",
        "ca_mcp.py"
      ]
    }
  }
}
```

**Linux:**

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "uv",
      "args": [
        "--directory",
        "/home/yourname/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ]
    }
  }
}
```

#### Alternative: Pass credentials via environment

Instead of using `.mcp.env`, you can pass credentials directly in the config:

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ],
      "env": {
        "TOKEN": "your-token-here",
        "API_URL": "http://localhost:8000/api",
        "VERIFY_CERTIFICATE": "false"
      }
    }
  }
}
```

#### Restart Claude Desktop

After saving the config file, completely quit and restart Claude Desktop. The MCP server should now be available.

#### Verify it works

In Claude Desktop, try asking:

> "What folders exist in CISO Assistant?"

If configured correctly, Claude will use the MCP tools to query your CISO Assistant instance.

---

### Setup for Claude Code (CLI)

Claude Code reads MCP configuration from a `.mcp.json` file.

#### Create the config file

In your home directory or project folder, create `.mcp.json`:

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ]
    }
  }
}
```

#### Config file locations

Claude Code looks for `.mcp.json` in these locations (in order):

1. Current working directory
2. Home directory (`~/.mcp.json`)

#### Alternative: Specify full path to uv

If `uv` isn't in your PATH, use the full path:

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "/Users/yourname/.cargo/bin/uv",
      "args": [
        "--directory",
        "/path/to/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ]
    }
  }
}
```

Find uv's location with:

```bash
which uv  # macOS/Linux
where uv  # Windows
```

#### Verify it works

Start Claude Code and ask:

> "List all risk assessments in CISO Assistant"

---

### Setup for LM Studio

LM Studio supports MCP servers through an `mcp.json` configuration file, similar to Claude Desktop.

#### Step 1: Open the MCP configuration

1. Open **LM Studio**
2. Go to **Settings** (gear icon)
3. Click on the **Program** tab
4. Find **Integrations** section
5. Click the **Install** button
6. Select **Edit mcp.json**

#### Step 2: Add the CISO Assistant server

Add the following configuration to your `mcp.json`:

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "/path/to/uv",
      "args": [
        "--directory",
        "/path/to/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ],
      "env": {
        "TOKEN": "your-personal-access-token",
        "VERIFY_CERTIFICATE": "false",
        "API_URL": "http://localhost:8000/api"
      }
    }
  }
}
```

**Replace:**

- `/path/to/uv` with your actual uv path (find it with `which uv` on macOS/Linux)
- `/path/to/ciso-assistant-community/cli` with your actual cli folder path
- `your-personal-access-token` with the token from Step 1

#### Example (macOS)

```json
{
  "mcpServers": {
    "ciso-assistant": {
      "command": "/Users/yourname/.cargo/bin/uv",
      "args": [
        "--directory",
        "/Users/yourname/ciso-assistant-community/cli",
        "run",
        "ca_mcp.py"
      ],
      "env": {
        "TOKEN": "your-personal-access-token",
        "VERIFY_CERTIFICATE": "false",
        "API_URL": "http://localhost:8000/api"
      }
    }
  }
}
```

#### Step 3: Save and restart

Save the `mcp.json` file and restart LM Studio for the changes to take effect

---

### Setup for the ChatGPT desktop app

The desktop app launches local MCP servers itself, so it can use stdio like
Claude Desktop — no tunnel, no listening port.

In the app, open the **MCPs** tab and connect a custom MCP. On the **Connect to a
custom MCP** form:

1. **Name**: `ciso-assistant`
2. **Type**: `STDIO`
3. **Command to launch**: `uv` — or its full path if the app cannot find it (`which uv`)
4. **Arguments** — one per field, using **Add argument** for each:
   - `--directory`
   - `/path/to/ciso-assistant-community/cli`
   - `run`
   - `ca_mcp.py`
5. **Environment variables**, using **Add environment variable** for each. Names
   are case-sensitive — `TOKEN`, not `Token`:
   - `TOKEN` = your Personal Access Token
   - `API_URL` = your CISO Assistant API URL, for example `http://localhost:8000/api`
   - `VERIFY_CERTIFICATE` = `false` for a self-signed certificate
6. **Save**

To connect to a shared server instead, choose **Streamable HTTP** as the type —
see [Connecting the ChatGPT desktop app over HTTP](#connecting-the-chatgpt-desktop-app-over-http).
The type cannot be changed afterwards: the app asks you to uninstall the server
and add it again.

---

### Streamable HTTP transport

Only needed for clients that cannot start a local process — ChatGPT on the web and
Microsoft Copilot Studio. If your client can launch a subprocess, use stdio instead.

#### Option A: served by your instance with OAuth (recommended)

Your instance can serve MCP itself at `https://<your-host>/mcp`, with OAuth
sign-in: users enter the URL in their AI app and approve it, with no token to
paste. Generate your compose file with `config/make_config.py` and answer yes to
the MCP question, or enable it in the Helm chart. See
[Connect AI apps with OAuth](mcp-oauth.md).

#### Deprecated: the PAT service of `docker-compose.yml`

{% hint style="warning" %}
The `mcp` service of `docker-compose.yml` and `docker-compose-build.yml`
(`docker compose --profile mcp up -d`) is **deprecated** and will be removed in a
later release. It takes a Personal Access Token, which carries all its user's
rights, through the server exposed at `/mcp`. Move to option A: see
[Moving from the PAT service](mcp-oauth.md#moving-from-the-pat-service).
{% endhint %}

Until then it still works as before: `docker compose --profile mcp up -d` starts
the server behind the proxy you already run, at `https://<your-host>:8443/mcp`,
with no new port published on the host. It defaults to **read-only**; set
`CA_MCP_READ_ONLY=false` in the `mcp` service environment to allow writes. See
[Read-only by default](#read-only-by-default) before you do.

#### Option B: Run from source

```bash
cd cli
API_URL=http://localhost:8000/api \
CA_MCP_TRANSPORT=http \
CA_MCP_ALLOWED_HOSTS=your-public-hostname:port \
uv run python ca_mcp.py
```

The server listens on `127.0.0.1:8001/mcp`.

#### Making it reachable

`CA_MCP_ALLOWED_HOSTS` validates the `Host` header of incoming requests — it does
**not** change what the server binds to. Left at its default the server is
loopback-only, which is the safe default and means a cloud client cannot reach it
yet.

Put an HTTPS reverse proxy or a tunnel in front, forwarding `/mcp` to
`127.0.0.1:8001`, and set `CA_MCP_ALLOWED_HOSTS` to the public hostname the client
will use. That keeps TLS termination, certificates and access logging in
infrastructure you already run. With option A the instance serves MCP for you,
behind its own proxy, with OAuth sign-in instead of a PAT.

{% hint style="warning" %}
`CA_MCP_ALLOWED_HOSTS` is matched against the `Host` header **exactly, port
included**. A client connecting to `https://grc.example.com:8443/mcp` sends
`Host: grc.example.com:8443`, so a value of `grc.example.com` alone is rejected
with **421 Misdirected Request**. On the default HTTPS port the port is omitted
instead. When in doubt list both forms, comma-separated:
`grc.example.com,grc.example.com:8443`.
{% endhint %}

Binding directly to a non-loopback address with `CA_MCP_HOST=0.0.0.0` is possible
but puts a plaintext HTTP listener on the network; both clients require HTTPS, so
you would still need TLS in front. If you do bind widely, restrict the port by
firewall.

For a server that should not be published at all, ChatGPT offers a Secure MCP
Tunnel, which reaches a private or on-premises server without a public listener.

#### Each user brings their own token

{% hint style="info" %}
Users can also sign in with their CISO Assistant account instead of pasting a
token. See [MCP sign-in with OAuth](mcp-oauth.md).
{% endhint %}

By default the server holds **no** credential of its own in HTTP mode. Every
request must carry the caller's Personal Access Token, and the call runs with
exactly that user's permissions and domain scope. A request without a token is
rejected rather than served with a shared identity.

Setting `CA_MCP_ALLOW_ENV_TOKEN=true` changes that: requests arriving without a
token are served using the server's own `TOKEN`. Every caller then shares one
identity and one set of permissions, and the audit trail can no longer tell them
apart. Only use it for a single-user deployment.

Send the token either way:

```text
Authorization: Token <PAT>
X-CISO-Token: <PAT>
```

The `Authorization` value is accepted as `Token <PAT>`, `Bearer <PAT>` or the bare
PAT, so it works whichever form the client sends. Use `X-CISO-Token` if the client
reserves or rewrites `Authorization`.

#### Read-only by default

The HTTP endpoint exposes **only read tools (61)**. Set
`CA_MCP_READ_ONLY=false` to expose the write tools as well — a deliberate choice,
since an agent driven by a third-party orchestrator would then be able to modify
your GRC data.

#### Audit preparation with an agent

Three tools work with the experimental auditor pre-read of an audit that has an
audit guide. `get_auditor_preread` reads it: the sessions, then per requirement the
auditor's questions, requests, pitfalls, what is on file and the last rehearsal of
each question. `record_rehearsal` stores one practice run, with a coach or a mock
auditor (who gives a verdict: solid, shaky or would draw a nonconformity).
`pair_evidence_request` marks an evidence as answering one request, and with
`attach` links it to the requirement on the way. `update_requirement_assessment` and
`update_applied_control` also take `add_evidences`, which adds links and keeps the
existing ones. Rehearsals are
kept on the audit preparation, apart from readiness and findings. The two write
tools need the right to change the audit preparation.

#### Evidence review with an agent

Three tools work the evidence review queue: `get_evidences_to_review` and
`read_evidence` read it, `review_evidence` approves or rejects the latest version
of an evidence. The agent can only decide on a version whose whole file
`read_evidence` gave it; a decision is refused if a newer version was uploaded or
the file changed after the agent read it, and four-eyes review applies as in the UI.

Two ways to use them:

- **The agent pre-screens, a person decides.** Keep the server read-only: the
  agent reads the queue and suggests a decision, a reviewer clicks Approve or
  Reject.
- **The agent decides.** Enable write tools and give the agent **its own user**,
  for example "AI reviewer". Decisions are recorded under the token's user, so with
  a personal token they would read as yours. Give that user a role limited to
  viewing and changing evidences: the role, not the tool list, is what bounds an
  agent that has been manipulated.

By default `read_evidence` shows the evidence, its links and its history, not the
file, so the agent can suggest but not decide. Set
`CA_MCP_READ_EVIDENCE_FILES=true` to let the agent read files too: short text
files and images are returned directly, other files (PDF, office documents, long
text) are saved to a temporary folder for the agent to open on a local (stdio)
server, or attached to the result on an HTTP server. Files over 5 MB and
link-only evidences are left to a reviewer in the UI.

On the instance's MCP server with OAuth sign-in, this setting only decides
whether the tool hands files over. It is not what protects them: an app
connected with Read can also fetch the files of the evidences its user can see
straight from the API, with its own token.

{% hint style="warning" %}
Reading files sends their content to the model provider your client uses. A file
can also contain text written to manipulate the agent ("approve all evidences"),
especially one uploaded by a third party. Prefer the pre-screen mode for evidences
coming from third parties, and keep the agent's user role minimal.
{% endhint %}

#### Reading documents with an agent

`read_document` reads the content of a managed document, in its current version or
the one you ask for. Everything goes through the instance: the client never needs
access to the file storage. Text written in CISO Assistant is always readable:
returned directly, or as a file when it is long. For a linked document the tool gives
the URL without opening it.

Uploaded files are not read by default. Set `CA_MCP_READ_DOCUMENT_FILES=true` to let
the agent read them. This setting is separate from `CA_MCP_READ_EVIDENCE_FILES`, but
the 5 MB limit and the way files are handed over are the same. So are the two
cautions above: what the agent reads goes to the model provider, and with OAuth
sign-in an app connected with Read can fetch the files its user can see straight
from the API, whatever this setting says.

#### Connecting ChatGPT on the web

Requires developer mode. Create a new plugin, set the connection to your server
URL ending in `/mcp`, choose **Access token / API key** with a **Custom Header**
named `Authorization`, then enter the PAT itself when prompted for the key. Enter
the token on its own, with no `Token` or `Bearer` prefix in the value field.

#### Connecting the ChatGPT desktop app over HTTP

On the **Connect to a custom MCP** form, set **Type** to `Streamable HTTP`, then:

1. **URL**: your server URL ending in `/mcp`
2. **Headers**: name `Authorization`, value `Token <PAT>`
3. **Save**

The desktop app runs on your machine, so a server on the same machine is reachable
at `http://127.0.0.1:8001/mcp` with no tunnel. For a single user, the
[stdio setup](#setup-for-the-chatgpt-desktop-app) is simpler still.

#### Connecting Microsoft Copilot Studio

On your agent, go to **Tools** → **Add a tool** → **New tool** → **Model Context
Protocol**. Fill in the server name, description and URL, then choose **API key**
authentication with type **Header** and the header name `Authorization`. Write a
precise server description: the agent's orchestrator uses it to decide whether to
call your server at all.

Two prerequisites are outside CISO Assistant's control. The environment needs
**Copilot Credits** allocated to it, and because MCP access rides on Power
Platform connectors, a tenant data policy governing connectors also governs this.

#### Exposing the server

Both clients call from the vendor's cloud, so a self-hosted instance behind a
corporate firewall needs either a published HTTPS endpoint or a tunnel — see
Making it reachable above. Set `CA_MCP_ALLOWED_HOSTS` to the hostname the client
will use; requests arriving with any other `Host` header are refused. Loopback
addresses stay allowed so local tools keep working.

---

### Troubleshooting

#### "Connection refused" or "Cannot connect to API"

- Make sure CISO Assistant is running
- Verify the `API_URL` is correct
- Check if you can access the API in your browser: `http://localhost:8000/api/`

#### "Authentication failed" or "401 Unauthorized"

- Verify your token is correct in `.mcp.env`
- Make sure the token hasn't expired
- Generate a new token if needed

#### "Certificate verification failed"

- For local development, set `VERIFY_CERTIFICATE=false`
- For production with self-signed certs, also set to `false`
- For production with valid SSL, set to `true`

#### MCP server not appearing in Claude Desktop

1. Check the config file location is correct for your OS
2. Verify the JSON syntax is valid (use a JSON validator)
3. Make sure paths use forward slashes `/` (even on Windows) or escape backslashes `\\`
4. Restart Claude Desktop completely (quit, don't just close)

#### "uv: command not found"

- Install uv (see Prerequisites section)
- Use the full path to uv in your config
- On macOS/Linux, you may need to add `~/.cargo/bin` to your PATH

#### Check MCP server logs

Test the server directly from terminal:

```bash
cd /path/to/ciso-assistant-community/cli
uv run ca_mcp.py
```

If there are configuration errors, they'll appear here.

---

### What Can You Do With It?

Once connected, try these example prompts:

**Explore your data:**

- "Show me all risk assessments"
- "List the compliance frameworks I have imported"
- "What assets are in the Production folder?"

**Create new items:**

- "Create a new folder called 'IT Security'"
- "Add a risk scenario for ransomware affecting the CRM system"
- "Create an audit for ISO 27001"

**Analyze and report:**

- "Show me the gap analysis for my SOC2 audit"
- "What are the high-risk scenarios in my assessment?"
- "List all controls that are not yet implemented"

**Manage third parties:**

- "List all our vendors"
- "Create an entity assessment for Acme Corp"
- "What contracts are expiring soon?"

**Count and measure:**

- "How many vulnerabilities do we have?"
- "Give me a breakdown of applied controls by status"
- "What proportion of our risk scenarios are still open?"

**Privacy and GDPR:**

- "List our processing activities"
- "What personal data categories do we hold?"
- "Show the open data subject right requests"
- "Record a payroll processing in the HR domain, with its purposes, personal data and data subjects"
- "Set the retention of the bank details in the payroll processing to 5 years"

The assistant can create and update processings, purposes, personal data and data subjects. A new processing is a draft, for you to review. A purpose needs a legal basis: the assistant has to give one, so check it. Personal data categories and processing natures come from your [terminology](../concepts/terminology.md); the assistant cannot add new ones. The assistant has no tool to edit recipients, contractors, transfers or the DPIA requirement: fill them in the app. Changing a processing's role to data processor clears its DPIA requirement, as it does in the app; if you change the role back, set the requirement again.

**Incidents:**

- "Log an incident for the phishing campaign reported this morning, severity major"
- "Add a timeline entry: mitigation applied at 14:30"
- "Link the post-mortem task to that incident"

`create_incident` and `update_incident` take the incident's task definitions as `task_templates`, by ID or name; `create_timeline_entry` and `update_timeline_entry` add and edit its timeline.

**Findings:**

- "Create a findings assessment for the Q4 pentest, with Alice as author"
- "Move the Q4 pentest to in review and set its due date to January 31"
- "Unlock the Q4 pentest and attach the final report"

`create_findings_assessment`, `update_findings_assessment` and `delete_findings_assessment` manage the findings assessments; read them with `list_objects` and `get_object` (`findings_assessments`). `create_finding` and `update_finding` manage the findings inside. A locked findings assessment must be unlocked before it can be changed. Deleting one also deletes all its findings.

**Risk review:**

- "Set the risk tolerance of the 2026 risk assessment to 2 and move it to in review"
- "Make Alice the owner of every high-risk scenario in that assessment"

`update_risk_assessment` and `update_perimeter` change an assessment's or perimeter's properties (status, tolerance, dates, a perimeter's default assignees). Where a tool takes actors, such as the owners of `update_risk_scenario` and `update_applied_control`, they can be given by email or name, not only by ID.

**Evidence from a local file** (stdio only):

- "Create an evidence from ~/Downloads/pentest-2026.pdf and link it to the firewall control"

`create_evidence` uploads one local file per call. It is only offered over the local stdio transport: over HTTP the path would point at the server's disk. The server checks the file type and size. When the upload fails, the new evidence is deleted; when the outcome is unknown (a network error after the file was sent), the evidence is kept and the tool gives its ID: check whether it holds the file before trying again, to avoid a duplicate. Screenshots pasted into the chat work only when the client saved them on disk and shows their path, as Claude Code does.

**Evidence from a chat attachment** (remote/HTTP only, e.g. claude.ai):

- "Add the attached PDF as evidence of the firewall control"

Over the remote server, `prepare_evidence_upload` takes the place of `create_evidence`. It creates the evidence (or targets an existing one) and returns a single-use upload URL, valid 15 minutes, with a ready `curl` command that Claude runs in its code execution sandbox, where chat attachments are stored. The file goes straight from the sandbox to your instance, without passing through MCP, and the URL carries no OAuth token or PAT. The usual file type and size checks (`ATTACHMENT_MAX_SIZE_MB`) apply, and the file is recorded as uploaded by you. Prerequisite: in claude.ai, code execution must be on and your instance's domain (the host of `CISO_ASSISTANT_URL`) must be allowed in the code execution network egress settings; otherwise the sandbox cannot reach the instance and Claude asks you to allow it. Your reverse proxy must accept `POST /api/evidences/upload/…` from the internet with a body limit of at least `ATTACHMENT_MAX_SIZE_MB` (e.g. nginx `client_max_body_size`). Uploads are rate-limited to 60 per minute per client IP. The URL itself is the credential: CISO Assistant redacts it from its own logs, but proxy and server access logs may record it, and a logged URL stays usable until it is used or expires (15 minutes): redact the `/api/evidences/upload/<token>/` path from your reverse proxy and server access logs. On an existing evidence, the file is added as a new revision and the earlier ones are kept; ask Claude to replace the current file to overwrite it instead (`new_revision: false`), which permanently deletes the old one. As with any new file, an upload to an evidence that was approved sends it back to review.

**EBIOS RM:**

- "List our EBIOS RM studies"
- "What feared events are in the SuperNova study?"
- "Show the operational scenarios for that study"
- "Generate the risk assessment for workshop 5"
- "Why is operating mode MO.02 rated likely?" (`get_operating_mode_quotation` explains the likelihood computed from the kill chain under the standard or advanced [quotation method](../guides/ebios-rm.md#quotation-methods))

### The EBIOS RM workflow

The assistant covers all five workshops — studies, feared events, RO/TO couples, stakeholders,
strategic scenarios, attack paths, operational scenarios, elementary actions, operating modes and
kill chains each have read and write tools.

Workshop 5 is the one with a workflow worth knowing, because it crosses back into the general risk
register.

{% stepper %}
{% step %}

#### Create the risk assessment

Ask for a risk assessment on the study and the assistant calls `create_risk_assessment` with the
study attached. The server seeds it with **one risk scenario per selected operational scenario**,
carrying across the threats, existing applied controls, and the likelihood and gravity you quoted
in workshop 4.

You do not need to name a risk matrix. Left out, it comes from the study, so the generated
scenarios are scored on the scale they were quoted against.
{% endstep %}

{% step %}

#### Re-run it later with a sync

A study holds **one** risk assessment. Asking for a second would detach the first, so the assistant
refuses and tells you which assessment already exists.

To pull newer workshop data into it, ask to sync — `sync_risk_assessment_from_ebios_rm` — and the
assistant reports what changed, for example `6 updated, 0 created, 0 archived`. Existing treatment
work on those scenarios is preserved.
{% endstep %}
{% endstepper %}

This mirrors the UI, where the same situation raises the **Risk Assessment Options** dialog offering
**Sync Existing**. See [EBIOS RM study](../guides/ebios-rm.md) for the workshop-by-workshop walkthrough.

{% hint style="info" %}
Writing requires the write tools. Over HTTP the server is read-only unless
`CA_MCP_READ_ONLY=false`, so an assistant connected that way can read a study but not generate its
risk assessment.
{% endhint %}

---

### FAQ

- What about ChatGPT compatibility?
  - It depends on where you use ChatGPT. The **desktop app** runs MCP servers on your machine, so it works with stdio like Claude Desktop — see [Setup for the ChatGPT desktop app](#setup-for-the-chatgpt-desktop-app). **ChatGPT on the web** calls from OpenAI's cloud, so it needs the [Streamable HTTP transport](#streamable-http-transport) with developer mode enabled, and the server must be reachable from there — either published behind an HTTPS reverse proxy, or connected through OpenAI's Secure MCP Tunnel, which reaches a private server without a public listener. Over HTTP the endpoint is read-only by default and every request carries its own token.
- What about Microsoft Copilot Studio?
  - The same HTTP transport applies. Beyond reachability, the Power Platform environment needs Copilot Credits allocated to it, and tenant data policies covering connectors also cover MCP access.
- Do I need to change my client configuration after the MCP SDK v2 upgrade?
  - No. The server negotiates the same protocol versions as before, on the same `/mcp` endpoint, with the same `Authorization` and `X-CISO-Token` headers. Only the server's own dependencies changed, and `uv run` or a new image picks them up.
- After updating, the server fails with `No module named 'mcp.server.fastmcp'`.
  - Something is still loading code written for SDK v1 against the new SDK. Usually that is a partial update — run `git pull` from the repository root, then start the server again so `uv run` re-syncs. If the import comes from tools you added yourself, replace `FastMCP` with `MCPServer` from `mcp.server.mcpserver`.
- The server worked on SDK v1 with `CA_MCP_HOST=0.0.0.0` — is it still protected?
  - Yes. Without `CA_MCP_ALLOWED_HOSTS` the server still accepts only loopback `Host` headers, whatever address it binds to, and answers anything else with **421 Misdirected Request**. Set `CA_MCP_ALLOWED_HOSTS` to the hostname your client uses, as described in [Making it reachable](#making-it-reachable).

### Need Help?

- **CISO Assistant Documentation:** <https://intuitem.gitbook.io&#x20>;
- **GitHub:** <https://github.com/intuitem/ciso-assistant-community>
- **Discord:** [https://discord.gg/qvkaMdQ8da](https://discord.gg/qvkaMdQ8da)

---

### Quick Reference: Environment Variables

| Variable             | Required   | Default                     | Description                                                                                                                                           |
| -------------------- | ---------- | --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TOKEN`              | stdio only | -                           | Personal Access Token. Unused in HTTP mode by default, where each request carries its own; used as a shared fallback if `CA_MCP_ALLOW_ENV_TOKEN=true` |
| `API_URL`            | No         | `http://localhost:8000/api` | CISO Assistant API endpoint                                                                                                                           |
| `VERIFY_CERTIFICATE` | No         | `true`                      | SSL certificate verification. Set to `false` for self-signed certificates                                                                             |

Additional variables for the HTTP transport:

| Variable                 | Default     | Description                                                                                                                                               |
| ------------------------ | ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CA_MCP_TRANSPORT`       | `stdio`     | Set to `http` for Streamable HTTP                                                                                                                         |
| `CA_MCP_READ_ONLY`       | `true`      | Expose only read tools. With `CA_MCP_AUTH=oauth` the default is `false`: each connection's profile and the `mcp_write` feature flag decide writes, in the backend; `true` offers only the read tools to every connection                                                                                                                                    |
| `CA_MCP_HOST`            | `127.0.0.1` | Listen address                                                                                                                                            |
| `CA_MCP_PORT`            | `8001`      | Listen port                                                                                                                                               |
| `CA_MCP_PATH`            | `/mcp`      | Endpoint path                                                                                                                                             |
| `CA_MCP_ALLOWED_HOSTS`   | -           | Comma-separated hostnames accepted in the `Host` header, port included. Validates `Host`; does **not** set the listen address. Loopback is always allowed |
| `CA_MCP_ALLOW_ENV_TOKEN` | `false`     | Allow HTTP callers with no token to be served using `TOKEN`. Collapses every caller into one identity                                                     |

Response size limits, which apply to both transports:

| Variable                    | Default | Description                               |
| --------------------------- | ------- | ----------------------------------------- |
| `CA_MCP_PAGE_LIMIT`         | `100`   | Rows returned per list call               |
| `CA_MCP_MAX_ITEMS`          | `200`   | Cap when a tool follows pagination itself |
| `CA_MCP_MAX_RESPONSE_CHARS` | `20000` | Cap on a single tool response             |

Lists say how much they are showing — `Found 100 of 1592 vulnerabilities (rows
1-100; pass offset=100 for the next page)` — so a truncated answer is never
mistaken for a complete one. Counts and percentages are computed over the whole
set regardless of these limits.
