"""Scaffold checks: the health probe and schema parity with the legacy service.

Environments without Django (the legacy CI job) skip this module; the Django
job runs it.  Adoption of a live database with --fake-initial is exercised as
a separate CI step because it needs a fresh process.
"""
import atexit
import os
import pathlib
import shutil
import sqlite3
import tempfile
import unittest

try:
    import django
except ImportError:  # pragma: no cover - legacy CI runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
TABLES = ["users", "sessions", "nodes", "deleted_nodes", "rate_limits",
          "spaces", "space_files", "space_uploads", "file_gc"]
# Tables the Django models added after the legacy DDL; migrations create them.
LATER_TABLES = ["edges", "account_bindings", "api_tokens", "moderation_events", "reports"]
# Columns migration 0006 adds to legacy tables, so the legacy DDL stays the
# baseline the parity test asserts against.
LATER_COLUMNS = {
    "users": {"role", "primary_user_id", "account_kind", "status",
              "policy_version", "policy_accepted_at"},
    "nodes": {"responsible_user_id", "ai_generated", "ai_label_version"},
    "spaces": {"responsible_user_id", "ai_generated", "ai_label_version"},
}

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-scaffold-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "django.sqlite3")

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402


def columns(path):
    db = sqlite3.connect(path)
    try:
        return {
            name: {row[1]: row[2].upper() for row in db.execute('PRAGMA table_info("%s")' % name)}
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
        }
    finally:
        db.close()


class DjangoScaffoldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Another test module may have pointed the ORM elsewhere; re-pin ours.
        from starfield.testing import configure_database

        configure_database(os.environ["STARFIELD_DATABASE"])

    def test_health_probe_matches_the_contract(self):
        response = Client().get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_health_rejects_other_methods(self):
        response = Client().post("/api/health")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["code"], "method")

    def test_migrations_match_the_legacy_schema(self):
        from tests.legacy_database import create

        legacy = create(_workdir / "legacy.sqlite3")
        expected = columns(str(legacy))
        actual = columns(os.environ["STARFIELD_DATABASE"])
        self.assertEqual(set(expected), set(TABLES))
        for table in TABLES:
            self.assertIn(table, actual)
            # Legacy columns keep their exact types; the only extra columns are
            # the responsibility ones 0006 declares, no more and no fewer.
            extra = set(actual[table]) - set(expected[table])
            self.assertEqual(extra, LATER_COLUMNS.get(table, set()), table)
            self.assertEqual({name: actual[table][name] for name in expected[table]},
                             expected[table], table)
        self.assertNotIn("django_migrations", expected)
        self.assertIn("django_migrations", actual)


class SchemaParityGuard(unittest.TestCase):
    """The legacy DDL lives in backend/; keep both in sync until PR 3 removes it."""

    def test_every_legacy_table_has_a_model(self):
        from api import models

        tables = {model._meta.db_table for model in models.__dict__.values()
                  if isinstance(model, type) and getattr(model, "_meta", None)}
        self.assertEqual(tables, set(TABLES) | set(LATER_TABLES))


def spaces_indexes(path):
    """Return {(unique, columns)} for every index on the spaces table."""
    db = sqlite3.connect(str(path))
    try:
        found = set()
        for _seq, name, unique, _origin, partial in db.execute('PRAGMA index_list("spaces")'):
            if partial:
                continue
            columns = tuple(row[2] for row in db.execute('PRAGMA index_info("%s")' % name))
            found.add((bool(unique), columns))
        return found
    finally:
        db.close()


def named_indexes(path, table):
    """Return {name: (unique, columns)} for the indexes that carry a name."""
    db = sqlite3.connect(str(path))
    try:
        found = {}
        for _seq, name, unique, _origin, partial in db.execute('PRAGMA index_list("%s")' % table):
            if name.startswith("sqlite_autoindex"):
                continue
            columns = tuple(row[2] for row in db.execute('PRAGMA index_info("%s")' % name))
            found[name] = (bool(unique), columns)
        return found
    finally:
        db.close()


def strip_spaces_indexes(path):
    """Rebuild spaces without UNIQUE(owner_id, legacy_key) or spaces_parent.

    This is the shape --fake-initial cannot repair on its own: it only checks
    that the tables exist, so 0001's AddIndex and AddConstraint never reach
    SQLite and ON CONFLICT(owner_id, legacy_key) fails at request time.
    """
    db = sqlite3.connect(str(path))
    try:
        db.executescript("""
            CREATE TABLE spaces_new (
                id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
                parent_id TEXT REFERENCES spaces(id), kind TEXT NOT NULL,
                title TEXT NOT NULL, visibility TEXT NOT NULL, revision INTEGER NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}', legacy_key TEXT,
                created_at INTEGER NOT NULL);
            INSERT INTO spaces_new SELECT id, owner_id, parent_id, kind, title,
                visibility, revision, payload, legacy_key, created_at FROM spaces;
            DROP TABLE spaces;
            ALTER TABLE spaces_new RENAME TO spaces;
        """)
        db.commit()
    finally:
        db.close()


class AdoptionTests(unittest.TestCase):
    """migrate --fake-initial over a legacy database, in a scratch file."""

    def setUp(self):
        from tests.legacy_database import create

        self.directory = tempfile.TemporaryDirectory(dir=_workdir, prefix="adopt-")
        self.addCleanup(self.directory.cleanup)
        self.path = pathlib.Path(self.directory.name) / "legacy.sqlite3"
        create(self.path)
        # The ORM connection is process-wide; point it back at the module
        # database after every test.
        from starfield.testing import configure_database

        self.addCleanup(configure_database, os.environ["STARFIELD_DATABASE"])

    def point_at(self, path):
        from django.conf import settings
        from django.db import connections

        settings.DATABASES["default"]["NAME"] = str(path)
        connections.close_all()

    def adopt(self):
        self.point_at(self.path)
        call_command("migrate", fake_initial=True, verbosity=0, interactive=False)

    def test_fake_initial_keeps_the_legacy_indexes_without_duplicating_them(self):
        self.adopt()
        # 0006 adds users_primary/nodes_responsible/spaces_responsible; the
        # spaces one lands next to the two legacy indexes.
        self.assertEqual(named_indexes(self.path, "spaces"),
                         {"spaces_parent": (False, ("parent_id",)),
                          "spaces_owner": (False, ("owner_id",)),
                          "spaces_responsible": (False, ("responsible_user_id",))})
        found = spaces_indexes(self.path)
        self.assertIn((True, ("owner_id", "legacy_key")), found)
        self.assertIn((False, ("parent_id",)), found)
        # The schema the legacy service relied on still passes verification.
        call_command("verify_legacy_schema", verbosity=0)

    def test_pending_indexes_are_created_for_a_schema_that_lacks_them(self):
        strip_spaces_indexes(self.path)
        self.assertNotIn((False, ("parent_id",)), spaces_indexes(self.path))
        self.adopt()
        found = spaces_indexes(self.path)
        self.assertIn((True, ("owner_id", "legacy_key")), found)
        self.assertIn((False, ("parent_id",)), found)
        # The UNIQUE index is what makes ON CONFLICT(owner_id, legacy_key) legal.
        insert = ("INSERT INTO spaces (id, owner_id, parent_id, kind, title, visibility,"
                  " revision, payload, legacy_key, created_at) VALUES (?, 'u-1', NULL,"
                  " 'galaxy', 'x', 'public', 1, '{}', 'root', 1700000003)")
        db = sqlite3.connect(str(self.path))
        try:
            db.execute(insert, ("s-" + "b" * 32,))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(insert, ("s-" + "c" * 32,))
        finally:
            db.close()
        call_command("verify_legacy_schema", verbosity=0)

    def test_applied_reports_pending_migrations(self):
        from starfield.serve import applied

        self.point_at(self.path)
        self.assertFalse(applied(self.path))
        self.adopt()
        self.assertTrue(applied(self.path))


if __name__ == "__main__":
    unittest.main()