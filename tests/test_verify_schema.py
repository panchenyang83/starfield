"""The schema check that has to run before --fake-initial adopts a database.

Django fakes an existing table on the name alone, so drift would only surface
as a request-time error.  These tests pin the two failures the review found:
a dropped index and a missing column both have to be reported.
"""
import io
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")

try:
    import django  # noqa: E402
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.core.management.base import CommandError  # noqa: E402
from django.db import connections  # noqa: E402

from tests.legacy_database import create  # noqa: E402


class VerifySchemaTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(connections.close_all)
        self.database = pathlib.Path(self.directory.name) / "legacy.sqlite3"
        create(self.database)
        # Point the ORM at the legacy file without migrating: the command has to
        # work against the database as it is, before anything is faked.
        settings.DATABASES["default"]["NAME"] = str(self.database)
        connections.close_all()

    def execute(self, statement):
        connections.close_all()
        db = sqlite3.connect(self.database)
        try:
            db.execute(statement)
            db.commit()
        finally:
            db.close()

    def test_a_fresh_legacy_database_is_accepted(self):
        out = io.StringIO()
        call_command("verify_legacy_schema", stdout=out)
        # The edges table arrives with 0004, so its absence is a warning, not drift.
        self.assertIn("edges", out.getvalue())
        self.assertIn("migrate", out.getvalue())

    def test_a_dropped_index_is_reported(self):
        self.execute("DROP INDEX sessions_user")
        with self.assertRaises(CommandError) as caught:
            call_command("verify_legacy_schema", stdout=io.StringIO())
        self.assertIn("sessions", str(caught.exception))
        self.assertIn("user_id", str(caught.exception))

    def test_a_dropped_column_is_reported(self):
        self.execute("ALTER TABLE spaces DROP COLUMN payload")
        with self.assertRaises(CommandError) as caught:
            call_command("verify_legacy_schema", stdout=io.StringIO())
        self.assertIn("payload", str(caught.exception))
