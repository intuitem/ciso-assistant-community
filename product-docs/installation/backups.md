---
description: >-
  Backup recommendations for CISO Assistant, for on-premises deployments
  (Docker Compose, Helm) and for SaaS instances hosted by intuitem.
---

# Backup recommendations

## On-premises

### What to back up

| Item | Default location |
| --- | --- |
| Database | `db/ciso-assistant.sqlite3` (SQLite) or your PostgreSQL database |
| Attachments | `db/attachments/` (or your S3 / Azure Blob bucket) |
| Configuration | `docker-compose.yml`, `.env`, Helm `values.yaml`, `Caddyfile` |
| Secrets | `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `db/idp_oidc_private_key.pem` (if used) |

The database stores the paths of the attachments, not the files: back up both at the same time. Note the image tag you run, to restore with the same version (do not use the `latest` docker image tag to keep your version stable).

### Recommendations

* Back up daily, and before every upgrade.
* Keep at least one copy offsite.
* Encrypt backups and restrict access to them.
* Test a restore regularly on a separate instance.

### Docker Compose with SQLite

Back up the whole `db/` folder, as root, with the backend and Huey stopped:

```bash
docker compose stop backend huey && tar czf ciso-assistant-$(date +%F).tar.gz db/
docker compose start backend huey
```

The archive is only created if the services stopped. If attachments are stored in S3 or Azure Blob, back up the bucket at the same time.

Without downtime, use a filesystem or VM snapshot of `db/`. A plain copy of the SQLite file while the stack is running can be inconsistent.

To restore, stop the stack, move `db/` aside, extract the archive as root, and start the stack.

### PostgreSQL

Back up the database with `pg_dump` or your platform tooling, and the attachments (`db/attachments/` volume or S3 / Azure Blob bucket, with versioning) at the same time.

### Kubernetes (Helm)

By default, the chart uses SQLite without persistence: the database lives in the pod and is lost when the pod restarts. With PostgreSQL (`backend.config.databaseType: pgsql` or `externalPgsql`) or `backend.persistence.sqlite.enabled`, back up the database and snapshot the backend volumes. Enabling SQLite persistence starts from an empty database: the existing file is not copied to the volume.

### Export from the UI

**Extra > Backup & restore > Export database** downloads the database as a `.bak` file, which can be restored on an instance running the same version. It does not include attachments, the audit log or API tokens.

**Import backup**, on the same page, loads a `.bak` file and replaces the whole database.

Exporting needs the `backup` permission, and importing needs the `restore` permission, both on the Global domain. The Administrator role has both. A custom role with `backup` only can export but not import.

## SaaS

Backups and disaster recovery are handled by intuitem.

* **Frequency**: full backups every 24 hours.
* **Retention**: 14 days, then automated secure deletion.
* **Isolation**: each tenant runs as a dedicated instance with its own storage volumes. Periodic volume snapshots are also taken.
* **Hosting**: primary region in France, across two cloud providers (Scaleway and OVH), with a secondary region in the Netherlands for disaster recovery. If one provider is impaired, the service can fail over to the other.
* **Encryption**: encryption at rest at the disk level, TLS 1.3 in transit.
* **Restore tests**: disaster recovery procedures and restores are tested regularly.

See the [Service Level Objectives](https://intuitem.com/service-level-objectives) and the [Security Assurance Plan](https://intuitem.com/security). For a restore request, contact support.
