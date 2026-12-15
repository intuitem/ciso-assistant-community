---
description: >-
  Backup recommendations for CISO Assistant, for on-premises deployments
  (Docker Compose, Helm) and for SaaS instances hosted by intuitem.
---

# Backup recommendations

## On-premises

On-premises, backups are your responsibility. CISO Assistant holds your GRC records, evidence and audit trail: treat it as a business-critical application.

### What to back up

| Item | Default location | Why |
| --- | --- | --- |
| Database | `db/ciso-assistant.sqlite3` (SQLite) or your PostgreSQL database | All records, users, settings and audit log. |
| Attachments | `db/attachments/` (or your S3 / Azure Blob bucket) | Evidence files, documents and other uploads. The database only stores their paths. |
| Configuration | `docker-compose.yml`, `.env`, Helm `values.yaml`, `Caddyfile` | Needed to redeploy the same stack. |
| Secrets | `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `db/idp_oidc_private_key.pem` (if used), SSO and mailer credentials | Store them in your secrets manager, apart from the data backups. |
| Version | The image tag you run (for example `v3.x.y`) | A restore requires the exact same CISO Assistant version. |

`db/huey.db` (task queue) and `db/caddy/` (TLS certificates) can be regenerated, but backing up the whole `db/` folder is the simplest option.

{% hint style="warning" %}
A database backup without its attachments gives evidence records with broken files. Always back up both, at the same point in time.
{% endhint %}

### Recommended policy

* **Frequency**: at least one daily backup, plus one right before every upgrade.
* **Retention**: for example 7 daily, 4 weekly and 12 monthly copies. Align it with your own backup policy.
* **3-2-1 rule**: 3 copies, on 2 different media, 1 offsite (another site, another cloud account or immutable object storage).
* **Encryption**: backups contain sensitive data (risks, vulnerabilities, evidence). Encrypt them at rest and restrict access.
* **Restore tests**: restore into a separate instance at least once a quarter, and after each major upgrade. A backup that was never restored is not a backup.
* **Monitoring**: alert when a backup job fails or when the latest backup is older than expected.

### Backup methods

Pick the method that matches your deployment. They can be combined.

#### Option 1: `clica` full backup (recommended)

The `clica` CLI shipped under [`cli/`](https://github.com/intuitem/ciso-assistant-community/tree/main/cli) exports the database **and** all attachments through the API, with SHA-256 checks. It works the same on SQLite and PostgreSQL, and on any deployment method.

```bash
uv run clica.py backup-full --dest-dir ./backups/$(date +%F)
```

It requires a Personal Access Token with the backup permission, set in `.clica.env`. Schedule it with cron or a CI job, then copy the output folder offsite.

To restore, on an instance running the same version:

```bash
uv run clica.py restore-full --src-dir ./backups/2026-12-15
```

See `cli/README.md` for setup details.

#### Option 2: back up the `db/` folder (Docker Compose with SQLite)

The safest way is a short stop:

```bash
docker compose stop backend huey
tar czf ciso-assistant-$(date +%F).tar.gz db/
docker compose start backend huey
```

Without downtime, take a consistent SQLite copy from the host, then archive the attachments:

```bash
sqlite3 db/ciso-assistant.sqlite3 ".backup 'backup/ciso-assistant.sqlite3'"
tar czf backup/attachments-$(date +%F).tar.gz db/attachments/
```

{% hint style="danger" %}
Do not `cp` the SQLite file while the stack is running. You may get a corrupted or incomplete copy.
{% endhint %}

To restore, stop the stack, put the `db/` folder back in place with the right ownership (`1001:1001` by default), and start the stack with the same image tag.

#### Option 3: PostgreSQL and object storage

When the database runs on PostgreSQL:

* Use `pg_dump` for logical backups, or your platform's native tooling (managed PostgreSQL snapshots, point-in-time recovery, pgBackRest, Barman).
* Back up the attachments separately: the `db/attachments/` volume, or the S3 / Azure Blob bucket with versioning and a lifecycle policy enabled.

```bash
pg_dump -h <DB_HOST> -U <POSTGRES_USER> -Fc <POSTGRES_NAME> > ciso-assistant-$(date +%F).dump
```

#### Option 4: Kubernetes (Helm)

* Back up the PostgreSQL database as described above.
* Snapshot the backend persistent volumes (local storage and, if enabled, SQLite), for example with Velero or your CSI snapshot class.
* Keep your `values.yaml` and secrets under version control or in your secrets manager.

#### Manual export from the UI

**Extra > Backup & restore > Export database** downloads a `.bak` file. It is handy for a one-off export, but it does **not** include attachments and cannot be scheduled. Do not rely on it as your only backup.

### Before an upgrade

1. Take a full backup (database and attachments) with one of the methods above.
2. Write down the version you currently run.
3. Upgrade (see [Updating your local instance](updating.md)).

If the upgrade goes wrong, roll back by redeploying the **previous image tag** and restoring the backup. Database migrations are not reversible by downgrading the image alone.

## SaaS

On SaaS instances, backups and disaster recovery are handled by intuitem. You do not need to set up infrastructure backups yourself.

How it works:

* **Frequency**: full backups every 24 hours.
* **Retention**: 14 days, then automated secure deletion.
* **Isolation**: each tenant runs as a dedicated instance with its own storage volumes. Periodic volume snapshots are also taken.
* **Hosting**: primary region in France, across two cloud providers (Scaleway and OVH), with a secondary region in the Netherlands for disaster recovery. If one provider is impaired, the service can fail over to the other.
* **Encryption**: encryption at rest at the disk level, TLS 1.3 in transit.
* **Restore tests**: disaster recovery procedures and restores are tested regularly.

The reference documents are the [Service Level Objectives](https://intuitem.com/service-level-objectives) and the [Security Assurance Plan](https://intuitem.com/security). For a restore request, contact support.

You can still keep your own copies, for example for reversibility or internal policy:

* **Extra > Backup & restore > Export database** for a database export (without attachments).
* `clica backup-full` with a Personal Access Token for a full export including attachments, if API access is available on your instance.
* [Domain export/import](../features/domain-export-import.md) to export a single domain.
