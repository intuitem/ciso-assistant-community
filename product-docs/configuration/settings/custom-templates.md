{% hint style="info" %}
Available on the PRO plan.
{% endhint %}

# Custom templates

Custom templates let you replace the default content CISO Assistant uses for outbound emails and for document exports.

{% hint style="warning" %}
**Administrators only.** Creating, editing and deleting custom templates is restricted to users with the **Administrator** role. Templates control the wording of system emails and the body of exported documents, so a malicious or careless template could mislead recipients (e.g. a forged password-reset email) or embed inappropriate content in official exports.

Word templates carry additional risk:

- **Template injection** — `.docx` templates are rendered with a Jinja2-based engine. A crafted template can contain expressions that are evaluated on the server, which an attacker could abuse to read data or run unintended logic during export (server-side template injection).
- **Malicious macros** — `.docx` files can embed VBA macros that execute on the machine of whoever opens the exported document. A booby-trapped template effectively ships malware to every report recipient.

Document layout templates carry the same **template injection** consideration: `.html` templates are rendered server-side with Django's template engine before the PDF is produced, so a crafted template could evaluate unintended expressions.

PDF report templates are `.typ` files compiled by Typst, not by Django. The risk there is the content rather than the engine: a template decides what every audit PDF says, including the attestations people sign, so review it as you would an official form.

Keep this permission limited to trusted administrators, only upload templates from sources you control, and review any template before activating it.
{% endhint %}

Three template types live under this setting:

- **Email templates** — the body and subject of system-generated emails (notifications, invitations, password reset, …).
- **Word templates** — `.docx` files used as the visual skin for document exports (audit reports, risk-treatment plans, BIA outputs).
- **Document layout templates** — `.html` files that control the PDF layout of managed documents (cover page, header/footer, branding).
- **PDF report templates** — `.typ` files ([Typst](https://typst.app/)) that control the layout of the audit PDF reports.

## Template key and language

Every template is identified by two fields:

- **Template key** — a stable identifier for what the template represents (e.g. `audit_completion_notification`, `audit_report_export`). The platform looks up the active template by key when the relevant action fires.
- **Language** — the locale the template applies to. The platform falls back to the instance's default language if no template for the user's locale is present.

A template is only used when its `is_active` flag is on, which lets you stage a draft alongside the live version and flip the switch when ready.

## Email templates

Each email template carries a **subject** and a **body**. Body content supports the same templating variables as the default emails — use the in-app preview to inspect the variables available for a given key.

Whether each email is sent at all is set per notification type under **Settings → Notifications**; see [Notifications](../../features/notifications.md#choosing-channels-per-notification-type). An email turned off there is still listed here, marked as disabled, so you can keep editing its wording.

## Word templates

Each Word template is an uploaded `.docx` file containing styled placeholders. The platform substitutes the dynamic content (assessment data, scores, evidence list) when generating the export.

## Document layout templates

Document layout templates control how a managed document is rendered to PDF — on **Export PDF** and when a document is published. Each is an uploaded `.html` file (Django template syntax, with CSS in a `<style>` block), registered under the `document_pdf` template key, per language.

When an active template exists for the document's language, the platform renders the document's content into your layout instead of the built-in one — letting you add a **cover page**, **headers and footers**, and your **organisation's logo** (from [Branding](branding.md)). The template receives the document's `title`, rendered `content`, `version`, `document_type`, `date`, and the organisation logo.

Download the built-in default first (from the setting) to use as a starting point, then upload your customised version. The built-in layout is used as a fallback when no active template exists for a language, and also if a custom template contains a disallowed tag or fails to render — a broken template never blocks a document from being published or exported.

## PDF report templates

The audit PDF exports **Audit posture** and **Attestation to countersign** are rendered with Typst. Under **Report templates**, each has an entry (**Audit posture (PDF)**, **Attestation to countersign (PDF)**, template keys `audit_posture` and `audit_attestation`) where you can upload your own `.typ` file per language.

Download the built-in default first and start from it: your template reads the same data. The data is read with `#let d = json(bytes(sys.inputs.data))`, and the charts are loaded with `image("<name>.png")`. Your organisation's logo from [Branding](branding.md) is exposed as `d.logo`, the filename to draw with `image(d.logo)`, or an empty string when no logo is set, so guard it with `if d.logo != ""`. The data holds the audit, the export date, the contributors, the requirement rows (result, score, observation, answers, evidences, tasks, applied controls) and their sections; fields hidden from the reader by the audit's [field visibility](../../guides/customize-audit.md#field-visibility) are left out, and listed in `d.hidden_fields`.

A template is compiled against a sample report when you upload it, and refused if it fails. If it still fails on a real audit, the export returns an error instead of falling back to the built-in default, since your template may leave out data the default prints.

When no custom template exists for the export language, a custom template in another language is used, English first, and the built-in default only when there is no custom template at all. Upload one per language if you need localised PDFs.

## Operational notes

- Editing a template doesn't retroactively change documents that have already been exported.
- Inactive templates remain in the database for audit-trail purposes.
