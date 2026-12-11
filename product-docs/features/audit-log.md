---
description: The append-only record of who changed what, and when
---

# Audit log

{% hint style="info" %}
The audit log is a **PRO** capability — both the instance-wide log and the per-object trail. The per-object trail is additionally gated by the `object_audit_trail` feature flag; see [Feature flags](../configuration/settings/feature-flags.md).
{% endhint %}

CISO Assistant keeps an append-only audit log: every create, update, and delete on a tracked object is recorded with the user who made it, the timestamp, and exactly which fields changed. Two surfaces read from it — an instance-wide log for administrators, and a per-object trail on detail pages.

## The instance-wide log

Administrators open it from the sidebar under **Extra → Audit log**. It's gated by the **Can access the central audit log** permission — held by administrators by default, and grantable to any custom role.

The page is a single table of every recorded change across the instance:

- **Actor** — the user who made the change.
- **Action** — Create, Update, Delete, Access, Login failed, or Export.
- **Content type** — the kind of object affected.
- **Timestamp**.
- **Folder** — the domain the object belongs to.

Filter by **action** and **content type**, and search by **actor** or **folder**. Open a row to see the full entry, including the object it referred to and the per-field `old → new` changes.

### Exports

Files exported by a signed-in user are recorded with the **Export** action: the full backup, table exports (CSV, Excel), and reports such as audit, risk assessment, BIA or incident exports. Exporting the audit log itself is recorded too.

The entry is written when the server sends the file, so a download cancelled halfway still has one. Recording never blocks an export: if the entry cannot be written, the user still gets the file and the error goes to the application log.

The entry names what was exported and how, for example `Assets (export_csv)` for a table or `ISO 27001 audit (word_report)` for a single object, and keeps the filters the table export used (the first 2,000 characters of them). Exports of a whole table, the full backup and the analytics workbook are recorded on the root domain, as they span domains.

Not recorded:

- Downloads of a single stored file, such as an evidence attachment, a document file or a template. Downloading attachments in bulk through the API (`/api/serdes/batch-download-attachments/`) is an export and is recorded.
- Files built in the browser, such as the framework report workbook and the mapping table CSV.
- Downloads from a public portal, which nobody signs in to.

{% hint style="info" %}
When audit events are forwarded to a SIEM, a sink restricted with **Target Domains** only receives the exports of objects in those domains. To receive table exports and full backups as well, include the root domain or leave **Target Domains** empty.
{% endhint %}

### Downloading the log

**Export** opens **Export options**: a **CSV file** or an **Excel workbook**, either for the **Current view (filtered)**, with the active filters and search, or for the **Entire table**. Each row carries the timestamp, actor, action, model, object ID and name, folder, the field changes and the source IP address.

The Excel export is capped at 100,000 rows by default (`AUDITLOG_EXPORT_XLSX_MAX_ROWS` on the backend changes it); above it, narrow the filters or use CSV, which has no cap.

## Per-object audit trail

The **object audit trail** brings that same history to a single object's detail page, so you don't have to scan the instance-wide log to answer "what happened to *this* control?".

{% hint style="info" %}
Gated by the `object_audit_trail` feature flag (on by default) and the **Can view object audit trails** permission.
{% endhint %}

### Opening a trail

On an object's detail page, click the **Audit trail** button (clock icon) in the action bar. A panel opens listing that object's history, most recent first. If you don't hold the permission in the object's domain, the panel shows **Permission denied** instead.

### Reading the timeline

Each entry is one save, showing:

- an action badge — **Create**, **Update**, or **Delete**;
- the user who made the change and the timestamp;
- a per-field breakdown of what changed, as `old → new`.

All the changes from a single save are grouped into one entry, including related many-to-many edits. Reassigning an owner from one actor to another, for instance, reads as a single `alice@company.com → DIR` line rather than two separate rows.

### Who can see it

Visibility is governed by the **Can view object audit trails** permission — distinct from the central **Can access the central audit log** permission above. By default it's granted to the **Analyst**, **Domain manager**, and **Administrator** built-in roles, and you can add it to any custom role.

The permission is domain-scoped: a user sees an object's trail only when they hold the permission in that object's domain. Read-only **Reader** and **Approver** roles, external respondents (auditees), and third-party users don't get it. Because user accounts live in the global domain, account history is visible only to roles holding the permission there — in practice, administrators.

The trail shows the most recent 200 changes per object. Turning the `object_audit_trail` flag off hides the button everywhere and disables the lookup, without deleting any recorded history.

## Forwarding to a SIEM

Beyond the two in-app surfaces, the log can be streamed to an external SIEM (Splunk, Elastic, Sentinel…) over HTTP or Kafka. See [Audit log forwarding](../integrations/audit-log-forwarding.md).

## What's never logged

Some data is deliberately kept out of the audit log:

- **Timestamps** (`created_at` / `updated_at`) — churn, not meaningful change.
- **Password hashes** — excluded from the user record's history entirely.

History exists only from the point an object starts being tracked; changes that predate audit logging aren't reconstructed.
