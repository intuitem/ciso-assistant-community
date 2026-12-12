# Build fresh databases from the final migration state, so every migration must stay expressible in model state

- Status: Proposed
- Date: 2026-12-11
- Deciders: Abderrahmane Smimite (PR #5518)

## Context

A fresh install used to replay every migration: 489 in community and 493 in enterprise, as of December 2026. Almost all of that time is Django rebuilding its model state in Python for each operation, not SQL, so Postgres is as slow as SQLite. The time also grows faster than the schema: 66s in August 2026, about 145s in December on a fast laptop, and about 7 minutes reported on smaller hosts. Customers are split roughly evenly between SQLite and Postgres, so a fix has to cover both.

Two approaches were measured. Squashing only got 66s down to 34s, because the per-operation cost dominates whatever the number of files, and it needed surgery on circular dependencies between apps. Shipping a prebuilt SQLite database in the image got the time down to about 30s, but it left Postgres out and added a snapshot to regenerate on every migration.

What made a better option possible: in December 2026, no migration (ours, enterprise's or any third-party app's) uses `RunSQL` or `SeparateDatabaseAndState`. So the final migration state *is* the schema, and Django can create it in a single pass in under a second.

## Decision

We will build a database that has no migration history with `manage.py bootstrap_schema`. It creates every table from `loader.project_state()` in one atomic schema editor, records every migration in the plan as applied, and is followed by the usual `migrate`, which then has nothing to apply but still runs the `post_migrate` seeding. `startup.sh` runs it before `migrate`; if it fails, `migrate` replays everything as before. Databases that already have a migration history never take this path. To keep this correct, every migration must leave the database in exactly the state its model operations describe, and every row a data migration would seed on an empty database must also be seeded by `startup()`. The `fresh-schema-check` CI job enforces both.

## Consequences

- **Do not use `RunSQL` or `SeparateDatabaseAndState` for schema changes.** A fresh install never runs them, so the change would silently exist only on upgraded installs. Express the change in the models instead: `Meta.indexes` (partial, expression and opclass indexes included), `Meta.constraints`, `db_default`, `GeneratedField`, `db_comment`. These cover almost every case.
- **If something truly can't be expressed in a model** (a Postgres extension, a trigger, a database function), do not put it in a migration alone. Create it from an idempotent `post_migrate` step, which runs on both paths, and write a new ADR, because it widens what the comparison has to cover.
- **Data migrations that only transform user data are fine:** on an empty database they do nothing, either way.
- **`startup()` must reproduce the final state of every row that migrations seed into an empty database**, not just the row as first seeded. A migration that seeds a row needs an idempotent counterpart in `startup()`, and so does a later migration that changes a seeded row: replay applies the change, bootstrap never sees it. Better still, seed only in `startup()`. Today the only tables seeded by migrations are `iam_folder`, `iam_role` and `core_terminology`; `startup()` recreates them, including the root folder's `create_iam_groups` (iam 0020) and the enterprise `BI-RL-BSL` default role (iam 0029).
- **When `fresh-schema-check` fails, fix the migration or `startup()`, never the comparison.** Add an entry to `KNOWN_ROW_DIFFS` or `KNOWN_SCHEMA_DIFFS` in `.github/scripts/db_state.py` only for a difference that is harmless, and give the reason next to it, as the existing entries do.
- **A PR that touches `backend/**` or `enterprise/backend/**` merges only with a green `fresh-schema-check` run on its latest commit.** A missing run counts as a failure: push a commit to trigger it. Like the other backend test jobs, this is enforced by review, not by branch protection. The job's path filter covers those directories, which includes dependency bumps that pull in new third-party migrations. To make it a required status check, first move the path filter from the workflow trigger into the job, so it still reports on PRs outside those paths; otherwise GitHub leaves those PRs waiting on a check that never runs.
- Squashing is still allowed: `bootstrap_schema` records the migrations a squash replaces, the same way `migrate` does.
- Nothing needs regenerating when migrations change. The image is unchanged.

## Security considerations

**Conclusion: the decision moves where authorization seed data comes from on fresh installs, from migrations to `startup()`; CI parity checks keep the two paths equal, so no risk is added.**

### Threat model

What matters is the initial authorization state of a new install: the root folder, its `create_iam_groups` flag and default role, the built-in roles and their permissions. If the two paths disagree, a fresh install could grant more or less access than an upgraded one, with no error. The attacker is not external: the risk is a future migration that quietly changes that state on one path only.

### Why the attack fails

1. `bootstrap_schema` acts only when the `django_migrations` table is absent, so it never rewrites the schema or the data of an existing install.
2. Table creation and migration recording happen in one transaction. A crash leaves no history, so the next boot starts over cleanly or replays the migrations.
3. In `startup()`, creating the root folder and setting its default role happen in one transaction, so an interrupted first boot can't leave a root without its role that later boots would treat as configured.
4. `fresh-schema-check` compares a replayed database with a bootstrapped one, on SQLite and Postgres, for community and enterprise. It compares columns, constraints, index and constraint definitions (with the one exception listed under remaining risks), and every seeded row. IDs are replaced by stable names (content type, permission name, unique urn, name or email), so a permission moved from one role to another is a difference even when the row count doesn't change.

### Verification

`fresh-schema-check` in `.github/workflows/backend-migrations-check.yaml`. These faults were introduced by hand and the job flagged each one: a root folder without `create_iam_groups`, a permission moved from `BI-RL-ADM` to `BI-RL-AUD` with the row count unchanged, and a changed partial-index condition.

### Remaining risks, accepted as low

- **The check only protects `main` if reviewers require a green run.** It is not a required status check (see Consequences for what that needs).
- **On SQLite, check-constraint expressions are not compared**, only index definitions. They are compared on Postgres, which covers the same migrations.
- **On Postgres, the `core_loadedlibrary` unique constraint on `(urn, locale, version)` is not compared.** A replayed Postgres database never got it (core 0012 declared it with `AlterModelOptions`, which only changes model state), while bootstrapped databases and all SQLite databases have it. `KNOWN_SCHEMA_DIFFS` exempts exactly those Postgres definitions, plus the leftover `urn` index on replayed databases; any other change to that table is still compared. Existing Postgres installs lack the constraint until a migration adds it, after checking for duplicates.
- **Rows in tables without a unique natural key are compared with their UUIDs masked.** A relationship that moves between two such rows can go unnoticed. The built-in authorization tables (roles, folders, permissions, content types) all have such a key.

### What would change this assessment

A migration that has to use raw SQL; a model whose seeded rows can't be recreated by `startup()`; a third-party app whose migrations use `RunSQL`. Each of these makes `bootstrap_schema` incomplete and needs a new decision.

## Alternatives considered

- **Squash migrations:** only halves the time (66s to 34s), needs cycle surgery between apps, and needs a minimum supported upgrade version.
- **Ship a prebuilt SQLite database in the image:** fast, but leaves out Postgres, about half the installs, and must be regenerated on every migration.
- **Postgres dump restored on first boot:** needs a Postgres server at image build time, plus ownership and role handling, for the same result.
- **Pin a reviewed baseline migration set and replay the rest:** brings back the regeneration chore. The CI comparison already catches the risk it addresses.
- **Speed up Django's state rendering:** the cost is inside Django and grows with every model; not ours to fix.
