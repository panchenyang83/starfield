"""Build a database with the legacy backend/ schema, for schema-parity checks.

Used by tests/test_django_scaffold.py and by the CI step that verifies
"manage.py migrate --fake-initial" adopts an existing database.
"""
import pathlib


def create(path):
    """Create every legacy table and one representative row per account table."""
    import sqlite3

    from backend.files import Files
    from backend.spaces import Spaces
    from backend.storage import Store

    path = pathlib.Path(path)
    store = Store(str(path))
    spaces = Spaces(store)
    Files(store, spaces, path.parent / (path.stem + "-files"))
    db = sqlite3.connect(str(path))
    try:
        db.execute("INSERT INTO users VALUES ('u-1', 'alice', 'alice', 'hash', 1700000000)")
        db.execute("INSERT INTO nodes VALUES ('u-1', 'user-1', 7, '{}', '{}', 1700000001)")
        db.execute("INSERT INTO spaces VALUES (?,?,?,?,?,?,?,?,?,?)",
                   ("s-" + "a" * 32, "u-1", None, "galaxy", "root", "public", 1, "{}", None, 1700000002))
        db.commit()
    finally:
        db.close()
    return path


def accounts(path):
    import sqlite3

    db = sqlite3.connect(str(path))
    try:
        return {
            "users": db.execute("SELECT username FROM users").fetchall(),
            "nodes": db.execute("SELECT node_id, revision FROM nodes").fetchall(),
            "spaces": db.execute("SELECT kind, title FROM spaces").fetchall(),
        }
    finally:
        db.close()
