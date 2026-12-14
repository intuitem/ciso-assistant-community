# Changelog

## 1.1.1

**Breaking: re-enter your Personal Access Token.** The credential field that holds the token is renamed from `patKey` to `patToken`, to follow the n8n community node rules (`@n8n/community-nodes/credential-unnecessary-password` expects a masked field to have a secret-sounding name). n8n stores credential values by field name, so after upgrading, open each **CISO Assistant API** credential, paste the token again and save. Until you do, the node's requests are rejected as unauthenticated. The API URL and Skip TLS Verification settings are kept.

- Node and credential icons declared for both light and dark themes.
- Codex `nodeVersion` set to 2.0, to match the node version.

## 1.1.0

- Fixed Data Breach and Right Request, which called endpoints that don't exist (`/data-breaches`, `/right-requests` instead of `/privacy/...`) and always failed. Create now sends the fields shown in the form (discovered on, breach type, risk level, affected subjects, requested on, request type, due date, observation), and their Get by Name and Update operations work. Type, risk level and status gain a "No Change" choice, which is the default; on create it gives the same values as before.
- Fixed Entity Assessment Get by Name, which always failed. Get Many can now filter by entity, and its folder filter is applied.
- Added missing choices: applied control status Degraded; findings assessment categories Threat Hunting, Red Teaming, Posture Follow-Up and Responsible Disclosure; security exception status Rejected; risk scenario treatment Cancelled.
- Create Asset: Owner takes comma-separated owner UUIDs. Before, it sent a single value and the API rejected it. Business Value and Tags are removed, because the API ignored them; Additional Fields are no longer shown for Domain and Perimeter, where they had no effect.
- Get Many Domains: the folder filter now returns subdomains of that folder; before, it was ignored. Solutions and Representatives no longer show a folder filter, because these have no folder.
- README: requires n8n 1.121.1 or later (CVE-2025-68613, exploited in the wild).
- Build tooling updated (`@n8n/node-cli` 1.5.5, eslint 10, vitest 5).

## 1.0.1

- README: example workflows and a link to the documentation.
- Build tooling updated (`@n8n/node-cli` 0.54.0). The node itself is unchanged.

## 1.0.0

First release on npm as `@intuitem/n8n-nodes-ciso-assistant`.

- Rebuilt on `@n8n/node-cli` (strict mode): `n8n-node build`/`lint`, published with npm provenance.
- Credential: authentication and connection test are handled by n8n. **Skip TLS Verification now defaults to off**, so re-enable it on credentials that connect to an instance with a self-signed certificate.
- API errors are reported as n8n API errors, keeping the HTTP status and response body.
- Node is usable as an AI agent tool.
- **Node version 2** (default for new nodes): Get Many and lookup operations (Get by Name, Get by Ref ID, Get User by Email, requirement assessments, evidence revisions) output one item per record instead of a single `{count, results}` item, and no matches means no items. Nodes already in saved workflows stay on version 1 and keep the old output.
- New **Get** operation (by ID) on every resource except System. "List" is labelled "Get Many".
- Listing requirement assessments and evidence revisions now pages through all results instead of stopping at the server's page size.
- Fixed Task Definition and Task Occurrence, which called endpoints that don't exist (`task-definitions`, `task-occurrences`) and always failed. They now use `task-templates` and `task-nodes`.
- Update Requirement Assessment (version 2) defaults status, result and score to "No Change", so updating only the observation no longer resets them to To Do / Not Assessed / 0. Version 1 nodes keep the old defaults.
- Update Requirement Assessment now looks the requirement up with a filter the API supports, and refuses to update unless exactly one matches. Before, it could overwrite a different requirement of the same audit.
- Create Incident no longer fails when status, severity or detection is left on "No Change"; the API's defaults apply.
- Evidence file uploads use the credential's authentication like every other request, report API errors with their status, and remove the empty revision if the upload fails.
- Object IDs used in Get and Update must be UUIDs. Values such as `..` or `../folders/<id>`, which could come from upstream data, are rejected before any request is sent instead of redirecting it to another endpoint.
- Options in dropdowns are listed alphabetically. The Entity Assessment conclusion gains an explicit "Not Set" choice, which is its existing default.
- License changed to MIT.
