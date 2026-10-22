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
            self.assertEqual(expected[table], actual[table], table)
        self.assertNotIn("django_migrations", expected)
        self.assertIn("django_migrations", actual)


class SchemaParityGuard(unittest.TestCase):
    """The legacy DDL lives in backend/; keep both in sync until PR 3 removes it."""

    def test_every_legacy_table_has_a_model(self):
        from api import models

        tables = {model._meta.db_table for model in models.__dict__.values()
                  if isinstance(model, type) and getattr(model, "_meta", None)}
        self.assertEqual(tables, set(TABLES))


if __name__ == "__main__":
    unittest.main()
