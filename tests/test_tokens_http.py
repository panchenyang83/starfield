"""Bearer tokens over real HTTP, next to the cookie contract.

The point of these tests is the boundary between the two ways in: a token must
work without Origin or a CSRF header, a cookie must keep requiring both, and
neither may quietly borrow the other's privileges.
"""
import http.client
import json
import os
import pathlib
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

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")

django.setup()

from django.db import connections  # noqa: E402

from api import service, tokens  # noqa: E402
from api.models import Node, User  # noqa: E402
from api.security import hash_password  # noqa: E402
from starfield import testing  # noqa: E402
from tests import test_accounts  # noqa: E402
from tests.test_accounts import candidate  # noqa: E402

PASSWORD = "correct horse battery"


class TokenHTTPTests(test_accounts.AccountHTTPTests):
    def setUp(self):
        self.create_server = testing.create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests",
                                                      prefix=".django-tokens-http-")
        self.database = pathlib.Path(self.directory.name) / "tokens.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def tearDown(self):
        connections.close_all()
        try:
            super().tearDown()
        except OSError:
            pass

    # -- helpers ---------------------------------------------------------
    def account(self, kind="human", primary=None, name=None):
        name = name or "tok_" + uuid.uuid4().hex[:8]
        return User.objects.create(
            id=str(uuid.uuid4()), username=name, username_key=name.lower(),
            password_hash=hash_password(PASSWORD), created_at=int(time.time()),
            role="primary" if primary is None else "sub", primary_user_id=primary,
            account_kind=kind)

    def issued(self, user, scopes=("read", "write"), expires_at=None):
        raw, _row = tokens.issue(user, scopes, provider="test", expires_at=expires_at)
        return raw

    def bearer(self, method, path, raw, data=None, headers=None, attempts=2):
        """A request with no Origin, no Cookie and no CSRF header."""
        sent = {"Authorization": "Bearer " + raw}
        body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        if body is not None:
            sent["Content-Type"] = "application/json"
        sent.update(headers or {})
        for attempt in range(attempts):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1],
                                              timeout=15)
            try:
                conn.request(method, path, body=body, headers=sent)
                response = conn.getresponse()
                content = response.read()
                return (response.status, dict(response.getheaders()),
                        json.loads(content) if content else None)
            except (ConnectionAbortedError, ConnectionResetError):
                if attempt + 1 == attempts:
                    raise
            finally:
                conn.close()

    def duplicate_authorization(self, raw):
        body = json.dumps({"node": candidate(), "revision": None}).encode()
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        try:
            conn.putrequest("PUT", "/api/me/node", skip_accept_encoding=True)
            conn.putheader("Authorization", "Bearer " + raw)
            conn.putheader("Authorization", "Bearer " + raw)
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(body)))
            conn.endheaders()
            conn.send(body)
            response = conn.getresponse()
            content = response.read()
            return response.status, json.loads(content) if content else None
        finally:
            conn.close()

    # -- a token is enough to read and to write --------------------------
    def test_a_token_reads_the_session_without_origin_or_csrf(self):
        user = self.account()
        raw = self.issued(user)
        status, _headers, body = self.bearer("GET", "/api/session", raw)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["user"], {"id": user.id, "username": user.username})
        self.assertIsNone(body["csrfToken"])
        self.assertIsNone(body["node"])

    def test_a_token_saves_the_graph_and_records_the_principal(self):
        user = self.account()
        raw = self.issued(user)
        status, _headers, body = self.bearer(
            "PUT", "/api/me/node", raw, {"node": candidate(), "revision": None})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["node"]["revision"], 1)
        self.assertEqual(Node.objects.get(user_id=user.id).responsible_user_id, user.id)
        status, _headers, again = self.bearer(
            "PUT", "/api/me/node", raw, {"node": candidate("第二版"), "revision": 1})
        self.assertEqual(status, 200, again)
        self.assertEqual(again["node"]["revision"], 2)

    def test_a_read_only_token_may_read_but_not_write(self):
        user = self.account()
        raw = self.issued(user, scopes=("read",))
        self.assertEqual(self.bearer("GET", "/api/session", raw)[0], 200)
        status, _headers, body = self.bearer(
            "PUT", "/api/me/node", raw, {"node": candidate(), "revision": None})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "scope")
        self.assertFalse(Node.objects.filter(user_id=user.id).exists())

    def test_a_write_only_token_cannot_read(self):
        user = self.account()
        raw = self.issued(user, scopes=("write",))
        status, _headers, body = self.bearer("GET", "/api/session", raw)
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "scope")

    # -- revocation, expiry and malformed headers ------------------------
    def test_a_revoked_or_expired_token_is_rejected(self):
        user = self.account()
        revoked = self.issued(user)
        tokens.revoke(token=revoked)
        status, _headers, body = self.bearer("GET", "/api/session", revoked)
        self.assertEqual(status, 401, body)
        self.assertEqual(body["code"], "token")

        expired = self.issued(user, expires_at=int(time.time()) - 1)
        status, _headers, body = self.bearer("GET", "/api/session", expired)
        self.assertEqual(status, 401, body)

        status, _headers, body = self.bearer(
            "PUT", "/api/me/node", revoked, {"node": candidate(), "revision": None})
        self.assertEqual(status, 401, body)

    def test_a_malformed_authorization_header_is_rejected(self):
        user = self.account()
        self.issued(user)
        for header in ("Basic abc", "Bearer", "Bearer nope"):
            with self.subTest(header):
                status, _headers, body = self.bearer(
                    "GET", "/api/session", "x", headers={"Authorization": header})
                self.assertEqual(status, 401, body)
                self.assertEqual(body["code"], "token")

    def test_a_repeated_authorization_header_is_refused(self):
        user = self.account()
        raw = self.issued(user)
        status, body = self.duplicate_authorization(raw)
        self.assertEqual(status, 400, body)
        self.assertEqual(body["code"], "invalid_body")
        self.assertFalse(Node.objects.filter(user_id=user.id).exists())

    # -- the cookie keeps its own rules ---------------------------------
    def test_the_cookie_still_requires_its_csrf_header(self):
        self.register()
        status, _headers, body = self.request("PUT", "/api/me/node",
                                              {"node": candidate(), "revision": None},
                                              csrf=False)
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "csrf")

    def test_a_cookie_wins_over_a_token(self):
        self.register()
        cookie_user = self.request("GET", "/api/session")[2]["user"]["id"]
        other = self.account()
        bogus = self.issued(other)
        status, _headers, body = self.request(
            "GET", "/api/session", headers={"Authorization": "Bearer " + bogus})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["user"]["id"], cookie_user)
        # The cookie path keeps working, CSRF included, with a token header present.
        status, _headers, saved = self.request(
            "PUT", "/api/me/node", {"node": candidate(), "revision": None},
            headers={"Authorization": "Bearer " + bogus})
        self.assertEqual(status, 200, saved)

    def test_a_stale_cookie_does_not_fall_back_to_a_token(self):
        """Cookie precedence is deliberate: a logged-out browser stays anonymous."""
        user = self.account()
        raw = self.issued(user)
        # Well-formed but unknown: exactly what a deleted session looks like.
        self.cookie = "__Host-starfield_session=" + "a" * 43
        self.csrf = None
        status, _headers, body = self.request(
            "GET", "/api/session", headers={"Authorization": "Bearer " + raw})
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["user"])
        status, _headers, body = self.request(
            "PUT", "/api/me/node", {"node": candidate(), "revision": None},
            headers={"Authorization": "Bearer " + raw})
        self.assertEqual(status, 401, body)
        self.assertEqual(body["code"], "session")

    def test_a_malformed_cookie_value_is_ignored(self):
        user = self.account()
        raw = self.issued(user)
        self.cookie = "__Host-starfield_session=nonsense"
        status, _headers, body = self.request(
            "GET", "/api/session", headers={"Authorization": "Bearer " + raw})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["user"]["id"], user.id)

    # -- suspension and the two session-only endpoints -------------------
    def test_a_suspended_person_cannot_write_through_an_agent_token(self):
        owner = self.account()
        worker = self.account(kind="agent", primary=owner.id)
        raw = self.issued(worker)
        service.suspend_principal(owner.id, "spam")
        # Suspension revokes the agent's tokens as well.
        status, _headers, body = self.bearer(
            "PUT", "/api/me/node", raw, {"node": candidate(), "revision": None})
        self.assertEqual(status, 401, body)

        # A freshly issued token still cannot write, but it can read.
        fresh = self.issued(worker)
        status, _headers, body = self.bearer(
            "PUT", "/api/me/node", fresh, {"node": candidate(), "revision": None})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "suspended")
        self.assertEqual(self.bearer("GET", "/api/session", fresh)[0], 200)

    def test_password_and_logout_require_a_browser_session(self):
        user = self.account()
        raw = self.issued(user)
        status, _headers, body = self.bearer(
            "POST", "/api/auth/password", raw,
            {"currentPassword": PASSWORD, "newPassword": "a brand new password"})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "session")
        status, _headers, body = self.bearer("POST", "/api/auth/logout", raw, {})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], "session")


if __name__ == "__main__":
    unittest.main()
