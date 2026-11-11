"""Migration 0006: responsibility columns, agent tables and the backfill.

Adoption of a pre-0006 database is exercised too: --fake-initial only fakes
0001, so 0006 really runs and has to leave the existing rows attributed to
their owner.
"""
import atexit
import importlib
import os
import pathlib
import shutil
import sqlite3
import tempfile
import unittest

try:
    import django
except ImportError:  # pragma: no cover - the legacy-only CI job has no Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-0006-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "django.sqlite3")

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import IntegrityError, connections, transaction  # noqa: E402

NEW_TABLES = {"account_bindings", "api_tokens", "moderation_events", "reports"}
NEW_COLUMNS = {
    "users": {"role", "primary_user_id", "account_kind", "status",
              "policy_version", "policy_accepted_at"},
    "nodes": {"responsible_user_id", "ai_generated", "ai_label_version"},
    "spaces": {"responsible_user_id", "ai_generated", "ai_label_version"},
}


def columns(path, table):
    db = sqlite3.connect(str(path))
    try:
        return {row[1] for row in db.execute('PRAGMA table_info("%s")' % table)}
    finally:
        db.close()


def tables(path):
    db = sqlite3.connect(str(path))
    try:
        return {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        db.close()


class ResponsibilitySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from starfield.testing import configure_database

        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def test_the_four_new_tables_exist(self):
        self.assertTrue(NEW_TABLES <= tables(os.environ["STARFIELD_DATABASE"]))

    def test_every_responsibility_column_exists(self):
        path = os.environ["STARFIELD_DATABASE"]
        for table, expected in NEW_COLUMNS.items():
            self.assertTrue(expected <= columns(path, table), table)

    def test_new_accounts_are_primary_humans_and_content_is_not_ai(self):
        from api.models import Node, Space, User

        user = User.objects.create(id="u-role", username="role", username_key="role",
                                   password_hash="x", created_at=1)
        user.refresh_from_db()
        self.assertEqual((user.role, user.account_kind, user.status),
                         ("primary", "human", "active"))
        self.assertIsNone(user.primary_user_id)
        node = Node.objects.create(user=user, node_id="user-role", revision=1,
                                   data="{}", summary_data="{}", updated_at=1)
        node.refresh_from_db()
        self.assertEqual(node.ai_generated, 0)
        self.assertIsNone(node.responsible_user_id)
        space = Space.objects.create(id="s-role", owner=user, parent=None, kind="galaxy",
                                     title="root", visibility="public", revision=1,
                                     payload="{}", legacy_key="__root__", created_at=1)
        space.refresh_from_db()
        self.assertEqual(space.ai_generated, 0)

    def test_the_backfill_only_touches_rows_that_have_no_owner(self):
        from api import models

        migration = importlib.import_module("api.migrations.0006_responsibility")
        owner = models.User.objects.create(id="u-keep", username="keep", username_key="keep",
                                          password_hash="x", created_at=1)
        kept = models.Node.objects.create(user=owner, node_id="user-keep", revision=1,
                                          data="{}", summary_data="{}", updated_at=1,
                                          responsible_user_id="u-elsewhere")
        pending_user = models.User.objects.create(id="u-fill", username="fill",
                                                  username_key="fill", password_hash="x",
                                                  created_at=1)
        pending = models.Node.objects.create(user=pending_user, node_id="user-fill",
                                             revision=1, data="{}", summary_data="{}",
                                             updated_at=1)
        migration.backfill_responsibility(django.apps.apps, None)
        kept.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(kept.responsible_user_id, "u-elsewhere")
        self.assertEqual(pending.responsible_user_id, "u-fill")

    def test_one_agent_belongs_to_one_principal(self):
        import uuid

        from api.models import AccountBinding, User

        def account(name):
            return User.objects.create(id=str(uuid.uuid4()), username=name,
                                       username_key=name, password_hash="x", created_at=1)

        first, second, agent = account("p1"), account("p2"), account("agent")
        AccountBinding.objects.create(id="b-1", primary_user=first, sub_user=agent,
                                      created_at=1)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AccountBinding.objects.create(id="b-2", primary_user=second, sub_user=agent,
                                              created_at=1)

    def test_fts_triggers_survive_the_added_columns(self):
        path = os.environ["STARFIELD_DATABASE"]
        db = sqlite3.connect(str(path))
        try:
            if not db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'"
                              " AND name = 'node_search'").fetchone()[0]:
                self.skipTest("this SQLite build has no trigram tokenizer")
            triggers = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        finally:
            db.close()
        self.assertTrue({"node_search_ai", "node_search_au", "node_search_ad"} <= triggers,
                        "ADD COLUMN must not rebuild nodes and drop the FTS triggers")


class LegacyAdoptionBackfillTests(unittest.TestCase):
    """A pre-0006 database gets its rows attributed during adoption."""

    def setUp(self):
        from tests.legacy_database import create

        self.directory = tempfile.TemporaryDirectory(dir=_workdir, prefix="adopt-")
        self.addCleanup(self.directory.cleanup)
        self.path = pathlib.Path(self.directory.name) / "legacy.sqlite3"
        create(self.path)
        self.addCleanup(self._restore)

    def _restore(self):
        from starfield.testing import configure_database

        configure_database(os.environ["STARFIELD_DATABASE"])

    def _adopt(self):
        from django.conf import settings

        settings.DATABASES["default"]["NAME"] = str(self.path)
        connections.close_all()
        call_command("migrate", fake_initial=True, verbosity=0, interactive=False)

    def test_adoption_attributes_existing_content_to_its_owner(self):
        self._adopt()
        db = sqlite3.connect(str(self.path))
        try:
            self.assertEqual(db.execute(
                "SELECT role, status, account_kind FROM users").fetchall(),
                [("primary", "active", "human")])
            self.assertEqual(db.execute(
                "SELECT responsible_user_id FROM nodes").fetchall(), [("u-1",)])
            self.assertEqual(db.execute(
                "SELECT responsible_user_id FROM spaces").fetchall(), [("u-1",)])
            self.assertEqual(db.execute(
                "SELECT ai_generated FROM nodes").fetchall(), [(0,)])
        finally:
            db.close()

    def test_the_adopted_database_still_verifies(self):
        self._adopt()
        from django.conf import settings

        settings.DATABASES["default"]["NAME"] = str(self.path)
        connections.close_all()
        call_command("verify_legacy_schema", verbosity=0)


if __name__ == "__main__":
    unittest.main()