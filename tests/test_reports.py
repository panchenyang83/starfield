"""Report intake and the operator queue (P1a PR 4a).

A report is a write: it needs a session, it cannot name a space the reporter
could not already open, it is rate limited per person and it keeps a 72 hour
service level.  The queue itself has no web console - it is read from a shell
with manage.py list_reports - and suspending an account settles every open
report against that person.
"""
import http.client
import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
import uuid

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ.pop("STARFIELD_REDIS_URL", None)

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connections  # noqa: E402

from api.models import (ModerationEvent, Node, RateLimit, Report, Session,  # noqa: E402
                        Space, User)
from api.security import hash_password  # noqa: E402
from starfield import testing  # noqa: E402

PASSWORD = "correct horse battery"
ORIGIN = "https://star.wmmath.xin"
SLA_SECONDS = 72 * 3600


class ReportHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests",
                                                      prefix=".django-reports-")
        cls.database = pathlib.Path(cls.directory.name) / "reports.sqlite3"
        cls.server = testing.create_server(cls.database, ORIGIN, port=0, secure=True)
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        connections.close_all()
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join(3)
        cls.directory.cleanup()

    def setUp(self):
        for model in (Report, ModerationEvent, RateLimit, Session, Node, Space, User):
            model.objects.all().delete()
        self.cookie = None
        self.csrf = None

    # -- helpers ---------------------------------------------------------
    def request(self, method, path, data=None, headers=None, cookie=True, csrf=True):
        sent = {"Origin": ORIGIN, "Content-Type": "application/json"}
        if cookie and self.cookie:
            sent["Cookie"] = self.cookie
        if csrf and self.csrf:
            sent["X-CSRF-Token"] = self.csrf
        sent.update(headers or {})
        body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        for attempt in (0, 1):
            conn = http.client.HTTPConnection(
                "127.0.0.1", self.server.server_address[1], timeout=15)
            try:
                conn.request(method, path, body=body, headers=sent)
                response = conn.getresponse()
                content = response.read()
                return (response.status, dict(response.getheaders()),
                        json.loads(content) if content else None)
            except (ConnectionAbortedError, ConnectionResetError):
                if attempt:
                    raise
            finally:
                conn.close()

    def register(self, username):
        status, headers, body = self.request("POST", "/api/auth/register",
                                             {"username": username, "password": PASSWORD})
        self.assertEqual(status, 201, body)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.csrf = body["csrfToken"]
        return body["user"]

    def account(self, name, primary=None, kind="human"):
        now = int(time.time())
        return User.objects.create(
            id=str(uuid.uuid4()), username=name, username_key=name.lower(),
            password_hash=hash_password(PASSWORD), created_at=now,
            role="primary" if primary is None else "sub", primary_user_id=primary,
            account_kind=kind)

    def report(self, target_type, target_id, reason="内容不当", **kwargs):
        return self.request("POST", "/api/reports",
                            {"targetType": target_type, "targetId": target_id,
                             "reason": reason}, **kwargs)

    def space(self, owner, visibility="public"):
        return Space.objects.create(
            id="s-" + uuid.uuid4().hex, owner_id=owner.id, parent=None,
            kind="galaxy", title="某个空间", visibility=visibility, revision=1,
            payload="{}", legacy_key=None, created_at=int(time.time()),
            responsible_user_id=None)

    # -- intake ----------------------------------------------------------
    def test_anonymous_report_is_rejected(self):
        status, _headers, body = self.report("user", str(uuid.uuid4()))
        self.assertEqual(status, 401, body)
        self.assertEqual(body["code"], "session")
        self.assertEqual(Report.objects.count(), 0)

    def test_creates_report_with_sla_and_camel_case_shape(self):
        alice = self.register("alice_1")
        bob = self.account("bob_1")
        status, headers, body = self.report("user", bob.id, reason="  滥用内容  ")
        self.assertEqual(status, 201, body)
        report = body["report"]
        self.assertEqual(set(report), {"id", "targetType", "targetId", "state", "createdAt"})
        self.assertEqual(report["targetType"], "user")
        self.assertEqual(report["targetId"], bob.id)
        self.assertEqual(report["state"], "open")
        self.assertIsInstance(report["createdAt"], int)
        self.assertNotIn("reporter", json.dumps(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        row = Report.objects.get(id=report["id"])
        self.assertEqual(row.reporter_user_id, alice["id"])
        self.assertEqual(row.reason, "滥用内容")
        self.assertEqual(row.state, "open")
        self.assertEqual(row.created_at, report["createdAt"])
        self.assertEqual(row.sla_due_at, row.created_at + SLA_SECONDS)
        self.assertIsNone(row.resolved_at)

    def test_private_space_is_invisible_but_public_and_own_are_reportable(self):
        self.register("alice_1")
        alice = User.objects.get(username_key="alice_1")
        private = self.space(alice, "private")
        public = self.space(alice, "public")
        # The owner sees their own private space, so the owner may report it.
        self.assertEqual(self.report("space", private.id)[0], 201)
        self.register("bob_1")
        status, _headers, body = self.report("space", private.id)
        self.assertEqual(status, 404, body)
        self.assertEqual(body["code"], "not_found")
        self.assertEqual(self.report("space", public.id)[0], 201)
        self.assertEqual(Report.objects.count(), 2)

    def test_unknown_targets_are_not_found(self):
        self.register("alice_1")
        for kind, target in (("user", str(uuid.uuid4())),
                             ("node", "user-" + str(uuid.uuid4())),
                             ("space", "s-" + uuid.uuid4().hex)):
            with self.subTest(kind):
                status, _headers, body = self.report(kind, target)
                self.assertEqual(status, 404, body)
                self.assertEqual(body["code"], "not_found")
        self.assertEqual(Report.objects.count(), 0)

    def test_node_target_must_exist(self):
        alice = self.register("alice_1")
        bob = self.account("bob_1")
        Node.objects.create(user_id=alice["id"], node_id="user-" + alice["id"],
                            revision=1, data="{}", summary_data="{}",
                            updated_at=int(time.time()))
        self.assertEqual(self.report("node", "user-" + alice["id"])[0], 201)
        self.assertEqual(Report.objects.get().target_type, "node")

    def test_reason_is_stripped_and_bounded(self):
        self.register("alice_1")
        bob = self.account("bob_1")
        for reason in ("", "   ", "x" * 1001, 123, None):
            with self.subTest(reason=reason):
                status, _headers, body = self.report("user", bob.id, reason=reason)
                self.assertEqual(status, 400, body)
                self.assertEqual(body["code"], "invalid_body")
        self.assertEqual(Report.objects.count(), 0)
        self.assertEqual(self.report("user", bob.id, reason=" " + "x" * 1000 + " ")[0], 201)
        self.assertEqual(len(Report.objects.get().reason), 1000)

    def test_target_shape_is_validated_before_storage(self):
        self.register("alice_1")
        bad = [("post", str(uuid.uuid4())), (None, str(uuid.uuid4())),
               ("user", "not-a-user"), ("user", ""), ("node", "user-xyz"),
               ("space", "s-xyz")]
        for kind, target in bad:
            with self.subTest(kind=kind, target=target):
                status, _headers, body = self.request(
                    "POST", "/api/reports",
                    {"targetType": kind, "targetId": target, "reason": "理由"})
                self.assertEqual(status, 400, body)
                self.assertEqual(body["code"], "invalid_body")
        self.assertEqual(Report.objects.count(), 0)

    def test_duplicate_open_report_conflicts_and_resolution_unblocks(self):
        self.register("alice_1")
        bob = self.account("bob_1")
        self.assertEqual(self.report("user", bob.id)[0], 201)
        status, _headers, body = self.report("user", bob.id)
        self.assertEqual(status, 409, body)
        self.assertEqual(body["code"], "duplicate")
        self.assertEqual(Report.objects.count(), 1)
        Report.objects.filter(state="open").update(state="resolved", resolved_at=int(time.time()))
        self.assertEqual(self.report("user", bob.id)[0], 201)
        self.assertEqual(Report.objects.count(), 2)

    def test_sixth_report_in_an_hour_is_rate_limited(self):
        self.register("alice_1")
        targets = [self.account("target_%d" % index) for index in range(1, 7)]
        for target in targets[:5]:
            self.assertEqual(self.report("user", target.id)[0], 201)
        status, headers, body = self.report("user", targets[5].id)
        self.assertEqual(status, 429, body)
        self.assertEqual(body["code"], "ratelimit")
        self.assertIn("Retry-After", headers)
        self.assertEqual(Report.objects.count(), 5)

    def test_suspension_blocks_reporting(self):
        user = self.register("carol_1")
        bob = self.account("bob_1")
        User.objects.filter(id=user["id"]).update(status="suspended")
        status, _headers, body = self.report("user", bob.id)
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "suspended")
        self.assertEqual(Report.objects.count(), 0)

    # -- operator queue --------------------------------------------------
    def test_list_reports_masks_reporters_and_filters_state(self):
        alice = self.register("alice_1")
        bob = self.account("bob_1")
        now = int(time.time())
        open_one = Report.objects.create(
            id=str(uuid.uuid4()), target_type="user", target_id=bob.id,
            reporter_user_id=alice["id"], reason="第一条\n举报", state="open",
            sla_due_at=now + SLA_SECONDS, created_at=now)
        open_two = Report.objects.create(
            id=str(uuid.uuid4()), target_type="node", target_id="user-" + alice["id"],
            reporter_user_id=alice["id"], reason="第二条", state="open",
            sla_due_at=now + SLA_SECONDS, created_at=now + 1)
        resolved = Report.objects.create(
            id=str(uuid.uuid4()), target_type="space", target_id="s-" + uuid.uuid4().hex,
            reporter_user_id=alice["id"], reason="已经处理", state="resolved",
            resolution="suspended", sla_due_at=now + SLA_SECONDS, created_at=now + 2,
            resolved_at=now + 3)

        out = io.StringIO()
        call_command("list_reports", stdout=out)
        text = out.getvalue()
        self.assertIn(open_one.id, text)
        self.assertIn(open_two.id, text)
        self.assertNotIn(resolved.id, text)
        self.assertIn("al*****", text)
        self.assertNotIn("alice_1", text)
        self.assertIn("第一条 举报", text)

        out = io.StringIO()
        call_command("list_reports", "--state", "resolved", stdout=out)
        text = out.getvalue()
        self.assertIn(resolved.id, text)
        self.assertNotIn(open_one.id, text)

        out = io.StringIO()
        call_command("list_reports", "--state", "all", "--limit", "1", stdout=out)
        lines = [line for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn(resolved.id, lines[0])

    def test_suspending_an_account_resolves_open_reports_against_it(self):
        alice = self.register("alice_1")
        self.register("bob_1")
        bob = User.objects.get(username_key="bob_1")
        against_bob = Report.objects.create(
            id=str(uuid.uuid4()), target_type="user", target_id=bob.id,
            reporter_user_id=alice["id"], reason="冒充他人", state="open",
            sla_due_at=int(time.time()) + SLA_SECONDS, created_at=int(time.time()))
        by_bob = Report.objects.create(
            id=str(uuid.uuid4()), target_type="user", target_id=alice["id"],
            reporter_user_id=bob.id, reason="无端举报", state="open",
            sla_due_at=int(time.time()) + SLA_SECONDS, created_at=int(time.time()))

        call_command("suspend_account", "bob_1", stdout=io.StringIO())

        against_bob.refresh_from_db()
        by_bob.refresh_from_db()
        self.assertEqual(against_bob.state, "resolved")
        self.assertEqual(against_bob.resolution, "suspended")
        self.assertIsNotNone(against_bob.resolved_at)
        self.assertEqual(by_bob.state, "open")
        self.assertIsNone(by_bob.resolution)
        self.assertEqual(User.objects.get(id=bob.id).status, "suspended")
