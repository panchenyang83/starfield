"""FTS5 indexes for the two search paths.

Search was the last statement that had to read every row: galaxies scanned
node summaries with LIKE, and rooms scanned titles and writing payloads inside
the visibility CTE.  Both are now answered by a trigram FTS5 table, which turns
a substring search into an index lookup while keeping the same matching rule
(trigram matching is a case-folded substring, which is what LIKE '%q%' did for
these columns).

Each virtual table is keyed by the rowid of the row it describes, so a hit
joins straight back to nodes/spaces and nothing is stored twice.  Triggers keep
them in step with every write: an insert, an update of the summary (or of a
space title/payload) and a delete.

Only public galaxies are indexed at all (summary_data is NULL for a private
node), and spaces are still filtered by the visibility CTE at query time, so
the index can never widen what a visitor is allowed to see.

The trigram tokenizer needs SQLite 3.34+.  The migration probes for it; when
the probe fails nothing is created and api/search.py keeps its LIKE path.
"""
from django.db import migrations

PROBE = "CREATE VIRTUAL TABLE temp.__starfield_fts_probe USING fts5(body, tokenize='trigram')"

NODES = [
    "CREATE VIRTUAL TABLE node_search USING fts5(body, tokenize='trigram')",
    """
    INSERT INTO node_search(rowid, body)
        SELECT rowid, summary_data FROM nodes WHERE summary_data IS NOT NULL
    """,
    """
    CREATE TRIGGER node_search_ai AFTER INSERT ON nodes
    WHEN new.summary_data IS NOT NULL
    BEGIN
        INSERT INTO node_search(rowid, body) VALUES (new.rowid, new.summary_data);
    END
    """,
    """
    CREATE TRIGGER node_search_au AFTER UPDATE OF summary_data ON nodes
    BEGIN
        DELETE FROM node_search WHERE rowid = old.rowid;
        INSERT INTO node_search(rowid, body)
            SELECT new.rowid, new.summary_data WHERE new.summary_data IS NOT NULL;
    END
    """,
    """
    CREATE TRIGGER node_search_ad AFTER DELETE ON nodes
    BEGIN
        DELETE FROM node_search WHERE rowid = old.rowid;
    END
    """,
]

SPACES = [
    "CREATE VIRTUAL TABLE space_search USING fts5(body, tokenize='trigram')",
    """
    INSERT INTO space_search(rowid, body)
        SELECT rowid, coalesce(title, '') || ' ' ||
               coalesce(json_extract(payload, '$.text'), '')
        FROM spaces
    """,
    """
    CREATE TRIGGER space_search_ai AFTER INSERT ON spaces
    BEGIN
        INSERT INTO space_search(rowid, body)
            VALUES (new.rowid, coalesce(new.title, '') || ' ' ||
                    coalesce(json_extract(new.payload, '$.text'), ''));
    END
    """,
    """
    CREATE TRIGGER space_search_au AFTER UPDATE OF title, payload ON spaces
    BEGIN
        DELETE FROM space_search WHERE rowid = old.rowid;
        INSERT INTO space_search(rowid, body)
            VALUES (new.rowid, coalesce(new.title, '') || ' ' ||
                    coalesce(json_extract(new.payload, '$.text'), ''));
    END
    """,
    """
    CREATE TRIGGER space_search_ad AFTER DELETE ON spaces
    BEGIN
        DELETE FROM space_search WHERE rowid = old.rowid;
    END
    """,
]

DROPS = [
    "DROP TRIGGER IF EXISTS node_search_ai",
    "DROP TRIGGER IF EXISTS node_search_au",
    "DROP TRIGGER IF EXISTS node_search_ad",
    "DROP TABLE IF EXISTS node_search",
    "DROP TRIGGER IF EXISTS space_search_ai",
    "DROP TRIGGER IF EXISTS space_search_au",
    "DROP TRIGGER IF EXISTS space_search_ad",
    "DROP TABLE IF EXISTS space_search",
]


def _trigram_available(cursor):
    try:
        cursor.execute(PROBE)
    except Exception:  # noqa: BLE001 - any failure means "no FTS5 trigram here"
        return False
    finally:
        try:
            cursor.execute("DROP TABLE IF EXISTS temp.__starfield_fts_probe")
        except Exception:  # noqa: BLE001
            pass
    return True


def forwards(apps, schema_editor):
    cursor = schema_editor.connection.cursor()
    if not _trigram_available(cursor):
        # Older SQLite: no index, and api/search.py stays on LIKE.  Nothing
        # breaks; the query is just as expensive as it was before.
        return
    for statement in NODES + SPACES:
        cursor.execute(statement)


def backwards(apps, schema_editor):
    cursor = schema_editor.connection.cursor()
    for statement in DROPS:
        cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [("api", "0004_edge")]
    operations = [migrations.RunPython(forwards, backwards)]
