"""The demo 书房 pilot: seeds have to behave like ordinary public content."""
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")

try:
    import django  # noqa: E402
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connections  # noqa: E402

from api import demo_notes  # noqa: E402
from api.files import database_files_root  # noqa: E402
from api.models import Node, Space, SpaceFile, User  # noqa: E402
from starfield import testing  # noqa: E402

OWNER = "starfield_demo"
PASSWORD = "seed-password-123"
ORIGIN = "https://star.wmmath.xin"


class SeedCase(unittest.TestCase):
    """A fresh database per test; the command runs exactly like on a server."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix=".django-seed-", dir=ROOT / "tests")
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(connections.close_all)
        self.database = pathlib.Path(self.directory.name) / "seed.sqlite3"
        testing.configure_database(self.database)
        self.server = None

    def seed(self, *args):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            call_command("seed_demo", "--password", PASSWORD, *args, verbosity=0)
        self.seed_output = buffer.getvalue()

    def start(self):
        self.server = testing.create_server(self.database, origin=ORIGIN, secure=True)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.stop)

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.worker.join(3)
            self.server = None
        connections.close_all()

    def get(self, path):
        connection = HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        try:
            connection.request("GET", path, headers={"Accept": "*/*"})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def counts(self):
        user = User.objects.get(username_key=OWNER)
        return (Space.objects.filter(owner_id=user.id, kind="study").count(),
                Space.objects.filter(owner_id=user.id, kind="book").count(),
                Space.objects.filter(owner_id=user.id, kind="writing").count(),
                SpaceFile.objects.filter(owner_id=user.id).count())


class SeedCommandTests(SeedCase):
    def test_seeding_creates_a_readable_library(self):
        self.seed()
        self.assertEqual(self.counts(), (2, len(demo_notes.NOTES) + 1, 1,
                                         len(demo_notes.NOTES) + 1))
        user = User.objects.get(username_key=OWNER)
        node = Node.objects.get(user_id=user.id)
        self.assertEqual(node.node_id, "user-" + user.id)
        study = Space.objects.get(owner_id=user.id, kind="study", visibility="public")
        books = Space.objects.filter(parent_id=study.id)
        self.assertEqual(books.count(), len(demo_notes.NOTES))
        self.assertEqual({book.visibility for book in books}, {"public"})
        self.assertEqual({book.kind for book in books}, {"book"})
        for book in books.values("id", "payload"):
            payload = json.loads(book["payload"])
            self.assertIn("fileId", payload)
            self.assertTrue((database_files_root() / payload["fileId"]).is_file())

    def test_running_twice_is_a_no_op(self):
        self.seed()
        before = self.counts()
        self.seed()
        self.assertEqual(self.counts(), before)

    def test_reset_rebuilds_without_duplicating(self):
        self.seed()
        user = User.objects.get(username_key=OWNER)
        study_before = Space.objects.get(owner_id=user.id, kind="study", visibility="public").id
        self.assertEqual(self.counts(), (2, len(demo_notes.NOTES) + 1, 1,
                                         len(demo_notes.NOTES) + 1))
        self.seed("--reset")
        self.assertEqual(self.counts(), (2, len(demo_notes.NOTES) + 1, 1,
                                         len(demo_notes.NOTES) + 1))
        study_after = Space.objects.get(owner_id=user.id, kind="study",
                                        visibility="public").id
        self.assertNotEqual(study_before, study_after)

    def test_notes_limit_controls_how_much_is_published(self):
        self.seed("--notes", "2")
        user = User.objects.get(username_key=OWNER)
        study = Space.objects.get(owner_id=user.id, kind="study", visibility="public")
        self.assertEqual(Space.objects.filter(parent_id=study.id).count(), 2)


class SeedHTTPTests(SeedCase):
    def setUp(self):
        super().setUp()
        self.seed()
        self.start()

    def test_a_guest_can_read_the_library(self):
        status, headers, body = self.get("/api/gallery?kind=book")
        self.assertEqual(status, 200)
        listing = json.loads(body)
        self.assertEqual(len(listing["spaces"]), len(demo_notes.NOTES))
        self.assertTrue(all(space["kind"] == "book" for space in listing["spaces"]))
        self.assertEqual(listing["spaces"][0]["kindLabel"], "笔记")
        self.assertEqual(listing["spaces"][0]["owner"], OWNER)

        books = json.loads(self.get("/api/gallery")[2])["spaces"]
        self.assertEqual(len(books), len(demo_notes.NOTES) + 1)
        self.assertIn("writing", {space["kind"] for space in books})

    def test_the_library_is_searchable_and_readable(self):
        listing = json.loads(self.get("/api/search?q=" + "%E8%AF%BB%E4%B9%A6")[2])
        self.assertTrue(any(space["kind"] == "study" for space in listing["spaces"]),
                        listing)

        user = User.objects.get(username_key=OWNER)
        study = Space.objects.get(owner_id=user.id, kind="study", visibility="public")
        status, headers, body = self.get("/api/spaces/" + study.id)
        self.assertEqual(status, 200)
        view = json.loads(body)["space"]
        self.assertEqual(len(view["children"]), len(demo_notes.NOTES))

        payload = json.loads(Space.objects.get(id=view["children"][0]["id"]).payload)
        status, headers, body = self.get("/api/files/" + payload["fileId"])
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("星屿示范书房".encode("utf-8"), body)

    def test_the_private_shelf_stays_private(self):
        user = User.objects.get(username_key=OWNER)
        private = Space.objects.get(owner_id=user.id, kind="study", visibility="private")
        status, _, body = self.get("/api/spaces/" + private.id)
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["code"], "not_found")
        listing = json.loads(self.get("/api/gallery")[2])
        self.assertNotIn(private.id, {space["id"] for space in listing["spaces"]})
        book = Space.objects.get(parent_id=private.id)
        status, _, _ = self.get("/api/files/" + json.loads(book.payload)["fileId"])
        self.assertEqual(status, 404)
