"""Compare a database built by replaying migrations with one built by `bootstrap_schema`.

  python db_state.py dump OUT.json   (run from backend/, with the usual DB env vars)
  python db_state.py diff A.json B.json

Dumps every table's columns, constraints (names dropped) and rows (ids, UUIDs and
timestamps masked). Exits 1 on any difference not listed in KNOWN_DIFFS.
"""

import json
import os
import re
import sys

# Differences that are not a bootstrap defect; keep each one justified.
KNOWN_DIFFS = {
    # one audit log entry per row startup() seeds through the ORM, where migrations
    # wrote the same rows on a replay
    ("auditlog_logentry", "rows"),
    # ids depend on creation order, which differs; the set of (app_label, model) is compared
    ("django_content_type", "rows"),
    # its metrics reference content type ids (see above)
    ("metrology_builtinmetricsample", "rows"),
    # Postgres replay never created unique(urn, locale, version): core 0012 declared it with
    # AlterModelOptions, which changes state only. SQLite got it from a later table rebuild,
    # and a bootstrapped Postgres DB gets it from the model, as declared.
    ("core_loadedlibrary", "cons"),
}
UUID = re.compile(
    r"^([0-9a-f]{32}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})$", re.IGNORECASE
)
TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\d[T ]")
ROW_COUNT_ONLY = {"django_migrations", "auditlog_logentry", "django_session"}
MAX_ROWS = 500


def mask(value):
    import datetime
    import uuid

    if isinstance(value, (uuid.UUID, datetime.date)):
        return "<m>"
    if isinstance(value, str) and (UUID.match(value) or TIMESTAMP.match(value)):
        return "<m>"
    if isinstance(value, (bytes, memoryview)):
        return "<bin>"
    return value


def dump(out_path):
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ciso_assistant.settings")
    import django

    django.setup()
    from django.db import connection

    intro = connection.introspection
    state = {}
    with connection.cursor() as cursor:
        for table in sorted(intro.table_names(cursor)):
            cols = {
                d.name: [str(d.type_code), d.null_ok]
                for d in intro.get_table_description(cursor, table)
            }
            cons = sorted(
                json.dumps(
                    {k: v for k, v in c.items() if k != "definition"},
                    sort_keys=True,
                    default=str,
                )
                for c in intro.get_constraints(cursor, table).values()
            )
            entry = {"cols": cols, "cons": cons}
            if table in ROW_COUNT_ONLY:
                cursor.execute(f'SELECT count(*) FROM "{table}"')
                entry["rows"] = f"{cursor.fetchone()[0]} rows"
            else:
                cursor.execute(f'SELECT * FROM "{table}"')
                names = [d[0] for d in cursor.description]
                rows = sorted(
                    json.dumps(
                        dict(zip(names, map(mask, r))), sort_keys=True, default=str
                    )
                    for r in cursor.fetchall()
                )
                entry["rows"] = rows if len(rows) <= MAX_ROWS else f"{len(rows)} rows"
            if table == "django_content_type":
                entry["rows"] = sorted(
                    json.dumps([r["app_label"], r["model"]])
                    for r in map(json.loads, entry["rows"])
                )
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
        for key in ("cols", "cons", "rows"):
            x, y = a[table][key], b[table][key]
            if x == y:
                continue
            if (table, key) in KNOWN_DIFFS:
                print(f"known difference: {table} {key}")
                continue
            if isinstance(x, list) and isinstance(y, list):
                x = [i for i in x if i not in y][:3]
                y = [i for i in b[table][key] if i not in a[table][key]][:3]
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
