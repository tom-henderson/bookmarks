"""
One-off repair: rebuild the SQLite database with Django's own schema.

The production database was at some point rebuilt by an external tool, which
dropped NOT NULL and UNIQUE constraints and Django's indexes from every table
(and made taggit migration 0006 fail at startup). This script:

  1. creates a brand-new database next to the current one by running
     `manage.py migrate`, so every table has exactly the schema Django expects;
  2. copies every row from the current database into it (normalising
     ISO-8601 'T' / '+00:00' datetimes to Django's SQLite format);
  3. checks row counts, foreign keys and integrity, and aborts if anything
     looks wrong, leaving the current database untouched;
  4. only then swaps the files, keeping the old database as a backup.

Run it with the app stopped, e.g.:

    docker compose stop bookmarks
    docker compose run --rm -T bookmarks python - < rebuild_sqlite_db.py
    docker compose start bookmarks
"""
import datetime
import os
import sqlite3
import subprocess
import sys

SRC = os.environ["SQLITE_DATABASE_PATH"]
MANAGE = os.environ.get("MANAGE_PY", "/app/manage.py")
STAMP = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
NEW = SRC + ".rebuilt"
BACKUP = SRC + ".pre-rebuild-" + STAMP


def fail(msg):
    print("ABORTED: " + msg)
    print("The current database has not been changed.")
    sys.exit(1)


def columns(conn, table):
    # name -> (declared type, notnull)
    return {
        r[1]: (r[2].lower(), bool(r[3]))
        for r in conn.execute('PRAGMA table_info("%s")' % table)
    }


def tables(conn):
    return [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%'"
        )
    ]


def normalise_datetime(value):
    """'2005-09-08T04:08:32+00:00' -> '2005-09-08 04:08:32' (naive UTC)."""
    if not isinstance(value, str) or ("T" not in value and "+" not in value[10:]):
        return value
    try:
        dt = datetime.datetime.fromisoformat(value)
    except ValueError:
        return value
    if dt.tzinfo is not None:
        dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return str(dt)


for suffix in ("-wal", "-journal"):
    if os.path.exists(SRC + suffix) and os.path.getsize(SRC + suffix):
        fail(SRC + suffix + " exists: stop the app before running this script.")
if os.path.exists(NEW):
    os.remove(NEW)

print("Creating a fresh schema in " + NEW)
subprocess.run(
    [sys.executable, MANAGE, "migrate", "--noinput", "-v", "0"],
    env={**os.environ, "SQLITE_DATABASE_PATH": NEW},
    check=True,
)

src = sqlite3.connect("file:%s?mode=ro" % SRC, uri=True)
dst = sqlite3.connect(NEW, isolation_level=None)
dst.execute("PRAGMA foreign_keys = OFF")
dst.execute("BEGIN")

src_tables = set(tables(src))
problems = []

for table in tables(dst):
    if table == "django_migrations":
        continue
    if table not in src_tables:
        print("  %-32s not in old database, left as created by migrate" % table)
        continue

    dcols, scols = columns(dst, table), columns(src, table)
    common = [c for c in dcols if c in scols]
    for c in dcols:
        if c not in scols and dcols[c][1]:
            problems.append("%s.%s is required but missing in the old database" % (table, c))
    for c in scols:
        if c not in dcols:
            problems.append("%s.%s exists only in the old database" % (table, c))

    dt_idx = [i for i, c in enumerate(common) if dcols[c][0] == "datetime"]
    bool_idx = [i for i, c in enumerate(common) if dcols[c][0] == "bool"]

    collist = ", ".join('"%s"' % c for c in common)
    rows = []
    for row in src.execute('SELECT %s FROM "%s"' % (collist, table)):
        row = list(row)
        for i in dt_idx:
            row[i] = normalise_datetime(row[i])
        for i in bool_idx:
            if row[i] not in (0, 1, None):
                problems.append("%s.%s has non-boolean value %r" % (table, common[i], row[i]))
        rows.append(row)

    dst.execute('DELETE FROM "%s"' % table)
    try:
        dst.executemany(
            'INSERT INTO "%s" (%s) VALUES (%s)'
            % (table, collist, ", ".join("?" * len(common))),
            rows,
        )
    except sqlite3.IntegrityError as e:
        problems.append("%s: %s" % (table, e))
        continue

    copied = dst.execute('SELECT count(*) FROM "%s"' % table).fetchone()[0]
    print("  %-32s %6d rows" % (table, copied))
    if copied != len(rows):
        problems.append("%s: copied %d of %d rows" % (table, copied, len(rows)))

# Keep migrate's own records (they match the new schema) and add any older
# records it doesn't know about, e.g. for apps that have since been removed.
known = set(dst.execute("SELECT app, name FROM django_migrations"))
for app, name, applied in src.execute("SELECT app, name, applied FROM django_migrations"):
    if (app, name) not in known:
        dst.execute(
            "INSERT INTO django_migrations (app, name, applied) VALUES (?, ?, ?)",
            (app, name, normalise_datetime(applied)),
        )

for t, rowid, parent, _ in dst.execute("PRAGMA foreign_key_check"):
    problems.append("broken foreign key: %s row %s -> %s" % (t, rowid, parent))
integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
if integrity != "ok":
    problems.append("integrity_check: " + integrity)

if problems:
    dst.execute("ROLLBACK")
    dst.close()
    os.remove(NEW)
    print("\n".join("  - " + p for p in problems))
    fail("%d problem(s) found." % len(problems))

dst.execute("COMMIT")
dst.execute("VACUUM")
dst.close()
src.close()

subprocess.run(
    [sys.executable, MANAGE, "migrate", "--check", "-v", "0"],
    env={**os.environ, "SQLITE_DATABASE_PATH": NEW},
    check=True,
)

os.replace(SRC, BACKUP)
os.replace(NEW, SRC)
print("Done. Old database kept at " + BACKUP)
