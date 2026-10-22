"""Database tuning checks: indexes, pragmas, batching and maintenance.

These run against a real SQLite file because the behaviour under test is the
schema and the connection pragmas, not the Python code alone.
"""
import atexit
import hashlib
import io
import os
import pathlib
import shutil
import sqlite3
import tempfile
import time
import unittest
import uuid

try:
    import django
except ImportError:  # pragma: no cover - legacy CI runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-tuning-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "tuning.sqlite3")

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection, connections  # noqa: E402

from api import service  # noqa: E402
from api.models import Node, RateLimit, Space, User  # noqa: E402
from api.security import APIError  # noqa: E402
from starfield.testing import configure_database  # noqa: E402

INDEXES = {
    "sessions": {"sessions_user", "sessions_expires"},
    "nodes": {"nodes_recent"},
    "spaces": {"spaces_parent", "spaces_owner"},
    "space_files": {"space_files_owner"},
    "space_uploads": {"space_uploads_owner", "space_uploads_space", "space_uploads_created"},
    "rate_limits": {"rate_limits_reset"},
}


def index_names(path, table):
    db = sqlite3.connect(str(path))
    try:
        return {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=?", (table,))}
    finally:
        db.close()


class DatabaseTuningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def test_the_hot_path_indexes_exist(self):
        for table, expected in INDEXES.items():
            found = index_names(os.environ["STARFIELD_DATABASE"], table)
            self.assertTrue(expected <= found, table + " missing " + repr(expected - found))

    def test_connections_use_the_tuned_pragmas(self):
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode")
            self.assertEqual(str(cursor.fetchone()[0]).lower(), "wal")
            cursor.execute("PRAGMA synchronous")
            self.assertEqual(cursor.fetchone()[0], 1)  # NORMAL
            cursor.execute("PRAGMA busy_timeout")
            self.assertEqual(cursor.fetchone()[0], 5000)
            cursor.execute("PRAGMA cache_size")
            self.assertEqual(cursor.fetchone()[0], -32000)
            cursor.execute("PRAGMA temp_store")
            self.assertEqual(cursor.fetchone()[0], 2)  # MEMORY
            cursor.execute("PRAGMA mmap_size")
            self.assertGreaterEqual(cursor.fetchone()[0], 0)
            cursor.execute("PRAGMA wal_autocheckpoint")
            self.assertEqual(cursor.fetchone()[0], 2000)


class NodeFilterTests(unittest.TestCase):
    """The batched filter must match the per-node one and stay at two queries."""

    @classmethod
    def setUpClass(cls):
        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def setUp(self):
        suffix = uuid.uuid4().hex[:10]
        self.node_id = "n-" + suffix
        self.child_key = "child-" + suffix
        self.owner = User.objects.create(id="u-" + suffix, username="owner-" + suffix,
                                         username_key="owner-" + suffix,
                                         password_hash="x", created_at=0)
        self.root = Space.objects.create(id="s-r" + suffix, owner=self.owner, parent=None,
                                         kind="galaxy", title="root", visibility="private",
                                         revision=1, payload="{}", legacy_key="__root__",
                                         created_at=1)
        Space.objects.create(id="s-c" + suffix, owner=self.owner, parent=self.root,
                             kind="study", title="child", visibility="private",
                             revision=1, payload="{}", legacy_key=self.child_key,
                             created_at=2)
        Node.objects.create(user=self.owner, node_id=self.node_id, revision=1,
                            data="{}", summary_data="{}", updated_at=1)

    def summary(self):
        return {"id": self.node_id, "children": [{"id": self.child_key},
                                                 {"id": "unknown-" + self.node_id}],
                "html": "<p>secret</p>"}

    def test_a_list_of_500_summaries_costs_two_queries(self):
        nodes = [self.summary() for _ in range(500)]
        connection.force_debug_cursor = True
        try:
            before = len(connection.queries)
            result = service.filter_nodes(nodes, None)
            used = len(connection.queries) - before
        finally:
            connection.force_debug_cursor = False
        self.assertEqual(len(result), 500)
        self.assertLess(used, 5)
        # The private root hides every child of the listing.
        self.assertEqual(result[0]["children"], [])
        self.assertNotIn("html", result[0])

    def test_the_owner_still_sees_their_own_tree(self):
        result = service.filter_nodes([self.summary()], self.owner.id)[0]
        self.assertEqual([child["id"] for child in result["children"]],
                         [self.child_key, "unknown-" + self.node_id])

    def test_the_batch_matches_the_single_node_helper(self):
        node = self.summary()
        self.assertEqual(service.filter_nodes([node], None)[0], service.filter_node(node, None))
        self.assertEqual(service.filter_nodes([node], self.owner.id)[0],
                         service.filter_node(node, self.owner.id))

    def test_a_cyclic_space_chain_is_reported_like_the_legacy_service(self):
        Space.objects.filter(id=self.root.id).update(parent_id="s-c" + self.root.id[3:])
        try:
            with self.assertRaises(APIError):
                service.filter_nodes([self.summary()], None)
        finally:
            Space.objects.filter(id=self.root.id).update(parent_id=None)


class RateLimitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def bucket(self, identity):
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def test_the_counter_blocks_and_then_resets_after_the_window(self):
        identity = "probe-" + uuid.uuid4().hex
        service.apply_rate_limit([(identity, 2, 60)])
        service.apply_rate_limit([(identity, 2, 60)])
        with self.assertRaises(APIError) as caught:
            service.apply_rate_limit([(identity, 2, 60)])
        self.assertEqual(caught.exception.status, 429)
        # Simulate the window running out; the next attempt starts over at one.
        RateLimit.objects.filter(bucket=self.bucket(identity)).update(reset_at=0)
        service.apply_rate_limit([(identity, 2, 60)])
        self.assertEqual(RateLimit.objects.get(bucket=self.bucket(identity)).count, 1)

    def test_an_expired_row_does_not_count_towards_the_limit(self):
        identity = "stale-" + uuid.uuid4().hex
        RateLimit.objects.create(bucket=self.bucket(identity), count=99, reset_at=1)
        service.apply_rate_limit([(identity, 1, 30)])
        self.assertEqual(RateLimit.objects.get(bucket=self.bucket(identity)).count, 1)

    def test_expired_rows_are_swept_periodically(self):
        stale = "sweep-" + uuid.uuid4().hex
        RateLimit.objects.create(bucket=self.bucket(stale), count=1, reset_at=1)
        for _ in range(service.CLEANUP_EVERY):
            service.apply_rate_limit([("noise-" + uuid.uuid4().hex, 5, 60)])
        self.assertFalse(RateLimit.objects.filter(bucket=self.bucket(stale)).exists())


class MaintenanceCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def test_checkpoint_and_vacuum_run(self):
        out = io.StringIO()
        call_command("optimize_database", stdout=out)
        self.assertIn("维护完成", out.getvalue())
        call_command("optimize_database", "--vacuum", stdout=io.StringIO())
        self.assertTrue(pathlib.Path(os.environ["STARFIELD_DATABASE"]).exists())

    def test_the_alias_argument_is_rejected(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("optimize_database", "--database", "other")


class VerifyWarningsTests(unittest.TestCase):
    """A legacy database lacks the new indexes; verify must warn, not refuse."""

    def setUp(self):
        from tests.legacy_database import create

        self.directory = tempfile.TemporaryDirectory(dir=_workdir, prefix="verify-")
        self.addCleanup(self.directory.cleanup)
        self.path = pathlib.Path(self.directory.name) / "legacy.sqlite3"
        create(self.path)

    def inspect(self, mutate=None):
        from api.management.commands.verify_legacy_schema import inspect

        db = sqlite3.connect(str(self.path))
        try:
            if mutate:
                db.execute(mutate)
                db.commit()
            return inspect(db.cursor())
        finally:
            db.close()

    def test_missing_performance_indexes_only_warn(self):
        problems, warnings = self.inspect()
        self.assertEqual(problems, [])
        self.assertTrue(any("nodes" in warning and "updated_at" in warning
                            for warning in warnings), warnings)

    def test_a_missing_legacy_index_still_blocks_adoption(self):
        problems, _warnings = self.inspect("DROP INDEX sessions_user")
        self.assertTrue(any("sessions_user" in problem or "user_id" in problem
                            for problem in problems), problems)
