"""Create the spaces indexes that --fake-initial would skip.

The legacy DDL creates an index on spaces(parent_id) and a UNIQUE index on
spaces(owner_id, legacy_key).  0001_initial declares both, but
"migrate --fake-initial" only checks that the tables exist
(django/db/migrations/executor.py) and fakes the whole migration, so on an
adopted database those two operations never reach SQLite.  Every
ON CONFLICT(owner_id, legacy_key) upsert in api/spaces.py needs the unique
index, and a missing one fails at request time with
"ON CONFLICT clause does not match any PRIMARY KEY or UNIQUE constraint".

This migration is idempotent: it inspects the real indexes first and skips an
equivalent one that the legacy DDL already created, so it is correct for a
fresh database, an adopted database and a database that ran it before.
"""
from django.db import migrations

OWNER_LEGACY = ("owner_id", "legacy_key")
PARENT = ("parent_id",)


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def indexes(cursor, table):
    """Return (unique, columns) for every non-partial index of one table."""
    cursor.execute("PRAGMA index_list(" + _quote(table) + ")")
    found = []
    for _seq, name, unique, _origin, partial in cursor.fetchall():
        if partial:
            continue
        cursor.execute("PRAGMA index_info(" + _quote(name) + ")")
        found.append((bool(unique), tuple(row[2] for row in cursor.fetchall())))
    return found


def create_indexes(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        found = indexes(cursor, "spaces")
        if (True, OWNER_LEGACY) not in found:
            cursor.execute('CREATE UNIQUE INDEX "spaces_owner_legacy_key"'
                           ' ON "spaces" ("owner_id", "legacy_key")')
        if (False, PARENT) not in found:
            cursor.execute('CREATE INDEX "spaces_parent" ON "spaces" ("parent_id")')


class Migration(migrations.Migration):

    dependencies = [("api", "0001_initial")]

    operations = [
        # 0001_initial already declares both objects in the project state; this
        # migration only has to touch SQLite (a faked 0001 skipped the real
        # CREATE INDEX).  Declaring them a second time in state_operations made
        # the model state hold two identical indexes, so any later schema
        # rebuild of "spaces" ran CREATE INDEX spaces_parent twice and died
        # with "index spaces_parent already exists" -- exactly what adding the
        # 0006 columns hit.  State stays as 0001 left it, which agrees for a
        # fresh database, an adopted database and one that already ran this.
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(create_indexes, migrations.RunPython.noop),
            ],
            state_operations=[],
        ),
    ]
