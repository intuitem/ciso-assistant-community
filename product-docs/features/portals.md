---
description: Configurable launcher surfaces — internal tile dashboards and public, read-only trust centers
---

# Portals and trust center

{% hint style="info" %}
**Feature flag.** Portals are off by default. An administrator enables them under **Settings → Feature flags → `custom_portals`**. With the flag off, the menu entry is hidden and the whole API (authoring and public) is unreachable. Available on both the community and enterprise editions, except [documents on request](#documents-on-request), which need the PRO edition.
{% endhint %}

A **portal** is a configurable grid of tiles you compose yourself. Two flavours share the same editor:

- **Internal portals** — an authenticated launcher (behind login) that points users at the objects, pages, and questionnaires you want them to reach.
- **Public portals (trust centers)** — a read-only, unauthenticated page reachable by anyone with the link, surfacing your compliance posture, certifications, and published documents.

## For users

### Where it lives

- **Authoring:** sidebar → **Manage portals** (`/portal-editor`), or the **Portals** button in the top app bar.
- **Internal viewer:** `/portal` (the launcher) and `/portal/<id>` (a specific portal).
- **Public trust center:** `/trust/<link-token>`, plus the short `/trust` vanity URL for the one you mark as primary.

### When to use it

- Give a team or audience a curated home screen instead of the full app — _"here are the three things you do here."_
- Publish a customer-facing **trust center** so prospects and auditors can self-serve your certifications and live compliance status without an account or a back-and-forth email thread.

### Building an internal portal

1. On **Manage portals**, under **Internal portals**, select **Add** → **New internal portal**. This opens the editor.
2. Name the portal in the title field (it auto-saves on blur).
3. A portal is a list of **groups**, each holding **tiles**. Use **Add group** and **Add item** to build the grid.
4. Each tile has an **Icon**, a **Title**, a **Kind**, and a kind-specific target. Internal portals offer these kinds:
   - **Create** — a button that opens the create form for a model (e.g. incidents, applied controls).
   - **Navigate** — link to a model's list page or a built-in page, picked under **Destination**. With documents as the destination, pick one **Document** to open it directly, or **Whole library (filtered by type below)** to list the documents, narrowed with **Document types** (leave all off to show every type).
   - **Questionnaire** — launch an audit from a framework you pick (see below).
   - **External** — open an external `https://` link in a new tab.

   To move a tile to another group, use **Move to group** on the tile.
5. Use the **Edit / Preview / Settings** control at the top to preview the portal or change its settings. The preview shows your changes before you save them.
6. **Save** keeps your items and settings. **Publish** makes the portal visible. With unsaved changes it becomes **Save and publish**, which does both. **Unpublish** takes the portal offline and leaves your unsaved changes in the editor.

Working in the editor:

- Items open and close one by one. **Expand all** and **Collapse all** act on the whole page, which helps when reordering groups.
- When you delete a group or an item, select **Undo** in the message that appears. Nothing is final until you save.
- A draft can be saved with unfinished items. **Items to complete before publishing** counts them: select it to go to the first one.
- The editor warns you before you leave with unsaved changes.

{% hint style="info" %}
**Questionnaire tiles** create a real audit when clicked. The framework, domain, and mode come from the tile configuration, not the clicker — so a user can only create what you wired up. You can fix the domain, or leave it to the clicker (including their personal **My space**), let them name the audit (**Let the user name it**), pick implementation groups, set answering visibility, and choose a full audit or a self-service respondent run.
{% endhint %}

### Building a public portal (trust center)

1. Under **Public portals**, select **Add** → **New public portal**, or open any portal's **Settings** and turn on **Make this portal public**. An empty trust center offers a choice of sections to start with, and **Add group** offers the same choice later.
2. Public portals offer only public-safe tile kinds: **Certification / Document**, **Framework**, **External**, **Text**, **Sub-Processor**, **Question**, **Update** and **Control**.
   - **Certification / Document** — a badge built from a FontAwesome icon + your label, with optional validity dates, linking to an external URL or an uploaded document.
   - **Framework** — shows the compliance percentage of a **framework snapshot** and, if you allow it, drills down into the requirement tree (see below). The percentage leaves out requirements that are not applicable.
   - **Text** — paragraphs in your own words, with an optional title. You can format them with Markdown.
   - **Sub-Processor** — a company that processes data for you, with its **Purpose**, **Location** and an optional link.
   - **Question** — a question and its answer.
   - **Update** — a dated piece of news. Updates are shown latest first.
   - **Control** — a security measure you have in place, with an optional **Theme** to group it with others.
3. Choose how each group is displayed with the **Layout** selector next to its title. **Automatic layout** shows groups made only of files or links as a list. A group made only of text is shown as plain paragraphs, one made only of sub-processors becomes a table, a group of questions becomes a list visitors can unfold, a group of updates becomes a timeline, and a group of controls becomes one card per theme. Everything else is shown as cards. **Cards** and **List** override it. Visitors see the first 8 entries of a group with more than 10, and **View more** shows the rest. For controls, this applies to each theme. A first group that holds only certifications with validity dates sits right under the banner.
4. In **Settings → Public page**, set the **Tagline**, **Introduction**, **Contact email**, **Logo URL**, and **Accent color**. On the PRO edition, leave **Logo URL** empty to use the logo set in **Settings → Instance**. That logo only appears on the trust center if it may be shown to visitors who are not signed in. **Reset to default** brings back the original color. Under **Trust center**, mark one portal as the **Primary trust center** to claim the short `/trust` URL. Setting or removing it requires administrator rights.
5. Trust centers are hidden from search engines. On the primary one, **Let search engines list this page** allows the short `/trust` address to be listed. Pages opened with a private link are never listed.
6. The **Public link** panel shows the shareable URL; **Regenerate link** revokes the old one instantly, after you confirm. Personal links to documents keep working.
7. **Duplicate**, at the top right, creates a draft with the same content and its own link.

{% hint style="warning" %}
A public portal is only served while it is **published and enabled**. Unpublishing it (or disabling it) takes the trust center — and the snapshots and documents it surfaces — offline immediately, even for someone who already has the link.
{% endhint %}

Visitors whose browser is in English or French see the page's own texts in that language. Others get the instance's default language. What you write is shown as you wrote it.

### Subprocessors from the privacy register

When your processings list sub-processors, the editor offers **Import subprocessors**. It adds each company once, with its purpose and its countries, even when it appears in several processings. Check the entries before you select **Save**. The import is a one-time copy: later changes in the register are not published, and companies already on the page are left as they are.

### Controls from your applied controls

Select **Choose controls** to pick among the active applied controls you can read. Only the name is copied, never the description, owner, domain or evidence. Names written for colleagues may say too much: rename them if needed before you select **Save**. The theme starts from the control's CSF function, or its category when it has none, and you can change it. Controls with the same name are added once.

Before new control names go live, the editor lists them and asks you to confirm.

Visitors see no status. If a control you published is later no longer active, the editor lists it at the top, but it stays on the public page until you remove it.

### Framework snapshots

A **framework snapshot** is a frozen, audit-derived view of a framework's compliance posture. Manage them from the **Public portals** section → **Framework snapshots** (`/portal-editor/snapshots`).

- Create one by picking a **domain**, then one of its **audits**, then the **implementation groups** to mirror. The groups selected in the audit are filled in for you (leave empty to mirror all).
- Each snapshot captures the result breakdown, score, the per-requirement tree, and the controls touched — and only changes when you **re-sync** or change its implementation groups. Use **Review changes** to preview the diff before **Apply sync**.
- Choose what the public tile shows: **Score and result**, **Score only**, or **Result only**. The choice also applies to the requirement tree and to the CSV / Excel export: visitors never receive what it leaves out.
- On the trust center, a framework tile shows the percentage, the result breakdown and the score. Visitors see only these totals unless you tick **Show the requirements to visitors**: the tile then opens the collapsible requirement tree, with a CSV / Excel export. The tree shows which requirements are not compliant, unless the snapshot is set to **Score only**. New snapshots start with this box cleared.

### Public documents

Files published to your trust center — certifications, reports, policies. Manage them under **Public documents** (`/portal-editor/documents`). Each is stored in an **isolated public URL, separate from internal evidence**, and is served from your own origin (no external image or document hotlinking required). A document is only reachable while a published public portal references it. Uploads accept the same file types and size as evidence attachments.

#### Publishing a document from CISO Assistant

With the documents module enabled, **Publish from** also offers **A document in CISO Assistant**. Pick a document and a **Domain**, then select **Publish**. Its version in force becomes a public file:

- A document written in CISO Assistant is published as a PDF, without the author's and reviewer's names.
- An uploaded file is published as it is, including any names inside. Check it first.
- A linked document cannot be published, because CISO Assistant does not hold the file.

Later versions are never published automatically. When one comes into force, the page shows that it is available: **Review** opens it, and **Publish version** replaces the public file. Links to the document stay the same.

Visitors see the version number and the date that version was published in CISO Assistant. This is not the date you put it on the trust center. For an uploaded file, it can differ from the date written in the file.

You can only publish documents you are allowed to read. A public file stays online when its source document is deleted: delete the public document to remove it.

### Documents on request

{% hint style="info" %}
On the PRO edition. On the community edition, public documents can be downloaded by anyone who can open the trust center.
{% endhint %}

Each public document has an **Access** setting, changed from the **Public documents** page:

- **Public**: anyone who can open the trust center can download it.
- **On request**: visitors give their name, company and work email, and receive a personal link by email straight away.
- **On request, with approval**: the link is sent only after someone approves the request.

Visitors use **Request access** on the trust center. In the portal's **Settings → Documents on request**, write the **Confidentiality terms** they must accept (leave empty to ask for nothing) and choose how long **Links stay valid for**: 7, 14 or 30 days. A personal link can be used several times until it expires. Changing a document's **Access** does not affect the links already sent: they keep working until they expire, and give the current file if you replace it. To stop them sooner, **Revoke** the requests (see below).

To send someone straight to one document, open the trust center, select **Request access** on that document and copy the address from your browser. Whoever opens it gets the form with that document already ticked. It only opens the form: they still have to make the request.

Follow and answer requests under **Public portals** → **Access requests**. The button shows how many are pending. People who can approve requests also get a notification, and at most one email a day per trust center. **Approve** sends the link, **Reject** closes the request without telling the visitor, and **Revoke** stops at once every link this visitor has to that document, on every trust center whose requests you can answer. If they ask for it again with the same email address, the request waits for approval, even when the document does not normally need it. Deleting the revoked request lifts this. Each request keeps the terms as they were accepted. It is deleted 12 months after its link expires, or 12 months after the request if no link was sent.

{% hint style="warning" %}
- Documents on request need outgoing email. Without it, documents can only be **Public**.
- Once a document is no longer **Public**, links shared earlier stop working.
- Revoking a link does not stop the same person from asking again. Use **On request, with approval** when you need to decide who gets a document.
{% endhint %}

### Landing on a portal

Set **default landing** to a portal so users arrive on `/portal` instead of analytics — configurable per-user (profile preference) or as the organisation default in general settings.

## For implementers

- **Surface area.** Django app `backend/portals/` — models `Portal`, `PortalPreset`, `FrameworkSnapshot`, `PublicDocument`, `DocumentAccessRequest` (a portal's groups/tiles live in `Portal.content` JSON, not separate models). Routers and public views are mounted at the API root via `portals/urls.py`. Frontend: authoring under `routes/(app)/(internal)/portal-editor/`, the authenticated viewer under `routes/(portal)/portal/`, and the public trust center under `routes/trust/`; components in `lib/components/PortalEditor/`, `PortalGrid/`, and `TrustPortal/`. Documents on request live in `enterprise/backend/enterprise_core/document_access*.py` and `enterprise/frontend/`; the `DocumentAccessRequest` model and the refusal to serve a restricted file stay in `backend/portals/`.
- **API.** Authenticated, flag-gated, IAM-scoped: `/api/portals/`, `/api/portal-presets/`, `/api/framework-snapshots/`, `/api/public-documents/` (with `from-document` and `sync` actions), `/api/document-access-requests/` (PRO, with `approve`, `reject` and `revoke` actions). Unauthenticated, token-gated: `/api/public/portals/<token>/`, `/api/public/portals/primary/`, `/api/public/snapshots/<token>/` (+ `/export/`), `/api/public/documents/<token>/`, and on PRO `/api/public/portals/<token>/access-requests/`, `/api/public/access/<token>/` (+ `/file/`).
- **Key integration points.** Snapshots derive from `ComplianceAssessment` and its `RequirementAssessment` results. Questionnaire tiles create a `ComplianceAssessment` (and, in respondent mode, a `RequirementAssignment`). Personal **My space** folders are provisioned just-in-time via the `personal_folders` setting.
- **Gotchas.**
  - Public portal serving requires `is_public=True`, `enabled=True`, and `status=PUBLISHED` together.
  - Snapshot and document tokens are only served while a published public portal still references them (reachability gate), so unpublishing revokes public access even if a token leaked.
  - The permanent token of a document on request is never sent to visitors and is refused by the public endpoint. Personal links are stored hashed, and also stop working when their own portal is unpublished or no longer shows the document.
  - Publishing a managed document copies it. The read permission on the source is checked on creation and on every `sync`, and the request names the version reviewed, so a newer one is never published unseen.
  - Access requests are limited to 20 per hour per visitor address, 5 per day per recipient and 200 per day per portal. Reaching the recipient limit is not reported to the visitor, because it would reveal earlier requests.
  - Access requests hold visitors' personal data: the built-in roles that can change portals can see them, readers cannot.
  - Marking a portal **Primary trust center** (`is_primary`) or **Default portal** (`is_default`) is an instance-wide effect and requires `change_globalsettings` on the root folder, not just folder-scoped `change_portal`.
  - `branding` values (`accent_color`, `logo_url`, `contact_email`) are validated server-side and re-guarded client-side, since they render on an anonymous page.
- **Configuration.** Feature flag `custom_portals` (default off) gates the whole feature — viewsets append `FeatureFlagRequired`, and the public views are gated by it too.

## Status

- **Owner:** intuitem
- **Feature flag:** `custom_portals` — default **off**
- **Edition:** community and enterprise; documents on request: PRO only

## Related

- [Audits](../concepts/audits.md) — the source of framework snapshots
- [Domains](../concepts/domains.md) and [IAM and scoping](../concepts/iam-and-scoping.md) — audience and folder scoping
- [Feature flags](../configuration/settings/feature-flags.md) — enabling `custom_portals`
- [Assignments / respondent mode](assignments.md) — how questionnaire tiles provision self-service runs
