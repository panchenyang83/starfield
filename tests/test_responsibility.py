"""Responsibility (principal wiring): every write names who answers for it.

The actor is whoever holds the session; the principal is the person
answerable for the content.  For an ordinary account the two are the same,
so the existing contract is unchanged.  These tests pin the three new
guarantees: writes record the principal, a suspension blocks writes without
hiding reads, and a suspended person also stops the agents working for them.
"""
import atexit
import contextlib
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
import uuid

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-responsibility-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "responsibility.sqlite3")
os.environ.pop("STARFIELD_REDIS_URL", None)

django.setup()

from django.db import connections  # noqa: E402

from api import responsibility, service  # noqa: E402
from api.http import SITE  # noqa: E402
from api.models import Node, Space, User  # noqa: E402
from api.security import csrf_token, hash_password, new_token, token_hash  # noqa: E402
from starfield import cache, testing  # noqa: E402
from tests import test_accounts  # noqa: E402
from tests.test_accounts import candidate  # noqa: E402

PASSWORD = "correct horse battery"


class MemoryCache:
    """The five operations starfield.cache uses, without a Redis server.

    Enabling a cache in an HTTP test is what proves the suspension gate reads
    the row rather than the session entry: the cached entry keeps saying
    "active" while a moderation decision already says otherwise.
    """

    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value
        return True

    def exists(self, key):
        return 1 if key in self.values else 0

    def delete(self, *keys):
        return sum(1 for key in keys if self.values.pop(key, None) is not None)

    def incr(self, key):
        self.values[key] = str(int(self.values.get(key, "0")) + 1)
        return int(self.values[key])


class ResponsibilityHTTPTests(test_accounts.AccountHTTPTests):
    """Mirror of the Django fixture: a real HTTP server, a real SQLite file."""

    def setUp(self):
        self.cache = MemoryCache()
        cache.configure(self.cache)
        self.create_server = testing.create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests",
                                                      prefix=".django-responsibility-")
        self.database = pathlib.Path(self.directory.name) / "responsibility.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def tearDown(self):
        cache.configure(None)
        cache.reset()
        connections.close_all()
        try:
            super().tearDown()
        except OSError:
            # Windows keeps the SQLite handle until the last request thread
            # exits; the temporary directory is disposable either way.
            pass

    # -- helpers ---------------------------------------------------------
    def sign_in(self, user_id):
        """Hand a session to an account that was created without HTTP."""
        token = new_token()
        service.put_session(user_id, token)
        self.cookie = SITE.cookie_name + "=" + token
        self.csrf = csrf_token(token)
        return token

    def agent(self, primary_id, name=None):
        name = name or ("agent_" + uuid.uuid4().hex[:8])
        return User.objects.create(
            id=str(uuid.uuid4()), username=name, username_key=name.lower(),
            password_hash=hash_password(PASSWORD), created_at=int(time.time()),
            role="sub", primary_user_id=primary_id, account_kind="agent").id

    def root_space(self, node_id):
        status, _headers, body = self.request("GET", "/api/spaces/root/" + node_id)
        self.assertEqual(status, 200, body)
        return body["space"]

    def responsible_of_node(self, user_id):
        return Node.objects.filter(user_id=user_id).values_list(
            "responsible_user_id", flat=True).first()

    def responsible_of_space(self, space_id):
        return Space.objects.filter(id=space_id).values_list(
            "responsible_user_id", flat=True).first()

    def suspend(self, user_id):
        User.objects.filter(id=user_id).update(status="suspended")

    # -- the cache may not hide a revoked or expired session -------------
    def test_expired_sessions_are_anonymous(self):
        """The catalog test, with the cache entry this fixture installs dropped.

        tests/test_accounts.py sets expires_at=0 behind the session cache; the
        cache would keep answering for the row, so the entry is removed first
        exactly as the logout path does.
        """
        self.register()
        self.assertIsNotNone(self.request("GET", "/api/session")[2]["user"])
        digest = token_hash(self.cookie.split("=", 1)[1])
        cache.delete(service.SESSION_KEY + digest)
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE sessions SET expires_at=0")
            db.commit()
        self.assertIsNone(self.request("GET", "/api/session")[2]["user"])
        self.assertEqual(self.save()[0], 401)

    # -- a primary account answers for its own writes --------------------
    def test_a_primary_account_answers_for_every_write_it_makes(self):
        body = self.register()
        user_id = body["user"]["id"]
        status, _headers, saved = self.save()
        self.assertEqual(status, 200, saved)
        self.assertEqual(self.responsible_of_node(user_id), user_id)

        root = self.root_space(saved["node"]["id"])
        # Materialising the node creates the galaxy space: it inherits the
        # same responsibility instead of falling back to NULL.
        self.assertEqual(self.responsible_of_space(root["id"]), user_id)

        status, _headers, made = self.request(
            "POST", "/api/spaces/" + root["id"] + "/children",
            {"kind": "study", "title": "责任归属书房"})
        self.assertEqual(status, 201, made)
        self.assertEqual(self.responsible_of_space(made["space"]["id"]), user_id)

        status, _headers, edited = self.request(
            "PUT", "/api/spaces/" + made["space"]["id"],
            {"revision": 1, "title": "改过名字的书房"})
        self.assertEqual(status, 200, edited)
        self.assertEqual(self.responsible_of_space(made["space"]["id"]), user_id)

    # -- an agent writes under its principal -----------------------------
    def test_an_agent_writes_under_the_person_behind_it(self):
        owner_id = self.register()["user"]["id"]
        worker = self.agent(owner_id)
        self.sign_in(worker)

        status, _headers, saved = self.save()
        self.assertEqual(status, 200, saved)
        # The row still belongs to the actor; the responsibility column names
        # the principal, so an export groups an agent's work with its owner.
        self.assertEqual(self.responsible_of_node(worker), owner_id)

        root = self.root_space(saved["node"]["id"])
        self.assertEqual(self.responsible_of_space(root["id"]), owner_id)

        status, _headers, made = self.request(
            "POST", "/api/spaces/" + root["id"] + "/children",
            {"kind": "writing", "title": "代理人写的文案"})
        self.assertEqual(status, 201, made)
        self.assertEqual(self.responsible_of_space(made["space"]["id"]), owner_id)

        status, _headers, edited = self.request(
            "PUT", "/api/spaces/" + made["space"]["id"],
            {"revision": 1, "title": "代理人改过的文案"})
        self.assertEqual(status, 200, edited)
        self.assertEqual(self.responsible_of_space(made["space"]["id"]), owner_id)

    # -- suspension blocks writes, never reads ---------------------------
    def test_suspension_blocks_writes_but_not_reads(self):
        body = self.register()
        user_id = body["user"]["id"]
        _status, _headers, saved = self.save()
        node_id = saved["node"]["id"]
        root = self.root_space(node_id)

        # The session entry in the cache still says "active": the gate must
        # read the row, otherwise a decision waits out the cache TTL.
        digest = token_hash(self.cookie.split("=", 1)[1])
        entry = cache.load(service.SESSION_KEY + digest)
        self.assertEqual(entry["status"], "active")
        self.suspend(user_id)

        status, _headers, body = self.save(candidate("不能保存"))
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "suspended")
        self.assertEqual(body["error"], responsibility.SUSPENDED_MESSAGE)

        status, _headers, body = self.request(
            "POST", "/api/spaces/" + root["id"] + "/children",
            {"kind": "study", "title": "停用后不能建"})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "suspended")

        status, _headers, body = self.request(
            "PUT", "/api/spaces/" + root["id"], {"revision": 1, "title": "不能改名"})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "suspended")

        # Reading is untouched: the map, the session and the public listing
        # all still work while the account cannot publish.
        self.assertEqual(self.request("GET", "/api/session")[0], 200)
        self.assertEqual(self.request("GET", "/api/session")[2]["node"]["id"], node_id)
        self.assertEqual(self.request("GET", "/api/nodes/" + node_id)[0], 200)
        self.assertEqual(self.request("GET", "/api/nodes")[0], 200)

    def test_suspending_the_person_also_stops_their_agents(self):
        owner_id = self.register()["user"]["id"]
        worker = self.agent(owner_id)
        self.sign_in(worker)
        self.assertEqual(self.save()[0], 200)

        # Suspension is inherited: what an agent publishes is the person's
        # responsibility, so the person's suspension has to stop the agent.
        self.suspend(owner_id)
        status, _headers, body = self.save(candidate("代理人也被挡住"))
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "suspended")
        self.assertEqual(self.request("GET", "/api/session")[0], 200)

        status, _headers, body = self.request(
            "POST", "/api/auth/password",
            {"currentPassword": PASSWORD, "newPassword": "a brand new password"})
        # Password rotation is not content: it stays available, so a person
        # whose account was compromised can still change the password.
        self.assertEqual(status, 200, body)

    def test_an_agent_is_not_suspended_by_its_own_status_alone(self):
        owner_id = self.register()["user"]["id"]
        worker = self.agent(owner_id)
        self.sign_in(worker)
        self.suspend(worker)
        self.assertEqual(self.save()[0], 403)
        # The principal is fine, so the owner keeps writing.
        self.sign_in(owner_id)
        self.assertEqual(self.save(candidate("主人照常保存"))[0], 200)

    def test_an_anonymous_write_is_still_a_session_error(self):
        self.cookie = None
        self.csrf = None
        status, _headers, body = self.save()
        self.assertEqual(status, 401, body)
        self.assertEqual(body["code"], "session")


if __name__ == "__main__":
    unittest.main()
