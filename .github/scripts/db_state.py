"""Compare a database built by replaying migrations with one built by `bootstrap_schema`.

  python db_state.py dump OUT.json   (run from backend/, with the usual DB env vars)
  python db_state.py diff A.json B.json

Dumps every table's columns, constraints, index/constraint definitions (generated names
removed) and rows. In rows, ids that differ between two databases are replaced by a stable
label of the row they point to (content type app.model, permission codename, or the
target's urn/name when unique), so a grant moved to another role is still a difference.
Unlabelled UUIDs and timestamps are masked. Exits 1 on any difference not known below.
"""

import datetime
import hashlib
import json
import os
import re
import sys
import uuid

# Rows that legitimately differ; keep each one justified.
KNOWN_ROW_DIFFS = {
    # one entry per row startup() seeds through the ORM, where a replay wrote it in a migration
    "auditlog_logentry",
}
# Schema items that legitimately differ, ignored on both sides as exact strings; keep each
# justified. Exact Postgres-format strings, so they never hide a SQLite or a variant difference.
KNOWN_SCHEMA_DIFFS = {
    # Postgres replay never created unique(urn, locale, version): core 0012 declared it with
    # AlterModelOptions, which changes state only, and left a stray urn LIKE index behind.
    # SQLite got the constraint from a later table rebuild; a bootstrapped DB gets it from
    # the model. Existing Postgres installs need their own migration to add it.
    "core_loadedlibrary": {
        # only in a bootstrapped database
        (
            '{"check": false, "columns": ["urn", "locale", "version"], "foreign_key": null, '
            '"index": false, "options": null, "primary_key": false, "unique": true}'
        ),
        "CREATE UNIQUE INDEX ON public.core_loadedlibrary USING btree (urn, locale, version)",
        "UNIQUE (urn, locale, version)",
        # only in a replayed database
        (
            '{"check": false, "columns": ["urn"], "foreign_key": null, "index": true, '
            '"options": null, "orders": ["ASC"], "primary_key": false, "type": "idx", '
            '"unique": false}'
        ),
        "CREATE INDEX ON public.core_loadedlibrary USING btree (urn varchar_pattern_ops)",
    },
}
TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\d[T ]")
UUID = re.compile(
    r"^([0-9a-f]{32}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})$", re.IGNORECASE
)
ROW_COUNT_ONLY = {"django_migrations", "auditlog_logentry", "django_session"}
LABEL_COLUMNS = ("urn", "codename", "name", "email")
MAX_LISTED_ROWS = 500
INDEX_NAME = re.compile(r'INDEX (IF NOT EXISTS )?("[^"]+"|\S+) ON', re.IGNORECASE)


def as_uuid(value):
    if isinstance(value, uuid.UUID):
        return value.hex
    if isinstance(value, str) and UUID.match(value):
        return uuid.UUID(value).hex
    return None


def fetch(cursor, table):
    cursor.execute(f'SELECT * FROM "{table}"')
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, r)) for r in cursor.fetchall()]


def labels(cursor, tables):
    """Stable labels for ids: content types, permissions, and rows with a unique urn/name."""
    content_types = {
        r["id"]: f"{r['app_label']}.{r['model']}"
        for r in fetch(cursor, "django_content_type")
    }
    permissions = {
        r["id"]: f"{content_types[r['content_type_id']]}.{r['codename']}"
        for r in fetch(cursor, "auth_permission")
    }
    by_uuid = {}
    for table in tables:
        if table in ROW_COUNT_ONLY:
            continue
        rows = fetch(cursor, table)
        column = next((c for c in LABEL_COLUMNS if rows and c in rows[0]), None)
        if column is None or "id" not in rows[0]:
            continue
        values = [r[column] for r in rows]
        if len(set(values)) != len(values):
            continue  # not a natural key here; ids stay masked
        for r in rows:
            if key := as_uuid(r["id"]):
                by_uuid[key] = f"{table}:{r[column]}"
    return content_types, permissions, by_uuid


def canonical(row, content_types, permissions, by_uuid):
    out = {}
    for column, value in row.items():
        if column == "id" and isinstance(value, int):
            continue  # autoincrement order differs between the two databases
        if column.endswith("content_type_id") and value is not None:
            value = content_types.get(value, value)
        elif column == "permission_id":
            value = permissions.get(value, value)
        elif (key := as_uuid(value)) is not None:
            value = by_uuid.get(key, "<uuid>")
        elif isinstance(value, (datetime.date, datetime.time)) or (
            isinstance(value, str) and TIMESTAMP.match(value)
        ):
            value = "<time>"
        elif isinstance(value, (bytes, memoryview)):
            value = hashlib.sha256(bytes(value)).hexdigest()
        out[column] = value
    return json.dumps(out, sort_keys=True, default=str)


def definitions(cursor, vendor, table):
    if vendor == "postgresql":
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE tablename = %s", [table])
        defs = [r[0] for r in cursor.fetchall()]
        cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = %s::regclass",
            [f'"{table}"'],
        )
        defs += [r[0] for r in cursor.fetchall()]
    else:
        cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = %s "
            "AND sql IS NOT NULL",
            [table],
        )
        defs = [r[0] for r in cursor.fetchall()]
    return sorted(INDEX_NAME.sub("INDEX ON", d) for d in defs)


def dump(out_path):
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ciso_assistant.settings")
    import django

    django.setup()
    from django.db import connection

    intro = connection.introspection
    state = {}
    with connection.cursor() as cursor:
        tables = sorted(intro.table_names(cursor))
        content_types, permissions, by_uuid = labels(cursor, tables)
        for table in tables:
            entry = {
                "cols": {
                    d.name: [str(d.type_code), d.null_ok]
                    for d in intro.get_table_description(cursor, table)
                },
                "cons": sorted(
                    json.dumps(
                        {k: v for k, v in c.items() if k != "definition"},
                        sort_keys=True,
                        default=str,
                    )
                    for c in intro.get_constraints(cursor, table).values()
                ),
                "defs": definitions(cursor, connection.vendor, table),
            }
            if table in ROW_COUNT_ONLY:
                cursor.execute(f'SELECT count(*) FROM "{table}"')
                entry["rows"] = f"{cursor.fetchone()[0]} rows"
            else:
                rows = sorted(
                    canonical(r, content_types, permissions, by_uuid)
                    for r in fetch(cursor, table)
                )
                if len(rows) > MAX_LISTED_ROWS:  # keeps the dump small, still exact
                    digest = hashlib.sha256("\n".join(rows).encode()).hexdigest()
                    rows = f"{len(rows)} rows, sha256 {digest}"
                entry["rows"] = rows
            state[table] = entry
    with open(out_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    print(f"dumped {len(state)} tables to {out_path}")


def diff(path_a, path_b):
    with open(path_a) as fa, open(path_b) as fb:
        a, b = json.load(fa), json.load(fb)
    problems = [f"table only in {path_a}: {t}" for t in sorted(set(a) - set(b))]
    problems += [f"table only in {path_b}: {t}" for t in sorted(set(b) - set(a))]
    for table in sorted(set(a) & set(b)):
        for key in ("cols", "cons", "defs", "rows"):
            x, y = a[table][key], b[table][key]
            known = KNOWN_SCHEMA_DIFFS.get(table)
            if known and key in ("cons", "defs"):
                x = [i for i in x if i not in known]
                y = [i for i in y if i not in known]
            if x == y:
                continue
            if key == "rows" and table in KNOWN_ROW_DIFFS:
                print(f"known difference: {table} {key}")
                continue
            if isinstance(x, list) and isinstance(y, list):
                x, y = (
                    [i for i in x if i not in y][:3],
                    [i for i in y if i not in x][:3],
                )
            problems.append(f"{table} {key}:\n  - {x}\n  + {y}")
    for p in problems:
        print(p)
    print(f"{len(problems)} unexpected difference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["dump"]:
        dump(sys.argv[2])
    elif sys.argv[1:2] == ["diff"]:
        sys.exit(diff(sys.argv[2], sys.argv[3]))
    else:
        sys.exit(__doc__)
