"""Real HTTP contracts: the tests never mock authentication, SQLite, or routing."""
import concurrent.futures
import contextlib
import http.client
import json
import pathlib
import sqlite3
import sys
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ORIGIN = "https://star.wmmath.xin"


def candidate(name="我的数学星系"):
    return {"name": name, "bio": "一起研究几何", "tags": ["数学", "几何"],
            "cluster": "math", "children": [{"id": "personal-space-1", "title": "证明小屋",
                "description": "一些草稿", "template": "math", "html": "<h1>几何</h1>"}]}


class AccountHTTPTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "backend/server.py").exists(), "Account HTTP backend is not implemented yet")
        from backend.server import create_server
        self.create_server = create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix=".accounts-")
        self.database = pathlib.Path(self.directory.name) / "accounts.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def start(self, secure=True, origin=ORIGIN):
        self.server = self.create_server(self.database, origin, port=0, secure=secure)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(3)
        self.server = None

    def tearDown(self):
        if getattr(self, "server", None):
            self.stop()
        if hasattr(self, "directory"):
            self.directory.cleanup()

    def request(self, method, path, data=None, headers=None, cookie=True, csrf=True, raw=None):
        sent = {"Origin": ORIGIN, "Content-Type": "application/json"}
        if cookie and self.cookie:
            sent["Cookie"] = self.cookie
        if csrf and self.csrf:
            sent["X-CSRF-Token"] = self.csrf
        sent.update(headers or {})
        body = raw if raw is not None else (json.dumps(data, ensure_ascii=False).encode() if data is not None else None)
        for attempt in (0, 1):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
            try:
                conn.request(method, path, body=body, headers=sent)
                response = conn.getresponse()
                content = response.read()
                result = json.loads(content) if content else None
                return response.status, dict(response.getheaders()), result
            except (ConnectionAbortedError, ConnectionResetError):
                # Windows sends a TCP reset when the server closes a socket that
                # still holds unread request bytes, which the legacy service does
                # on early 4xx answers (it answered before reading the body).  A
                # response was produced without consuming the body, so no state
                # changed and one retry is safe; a real failure repeats.
                if attempt:
                    raise
            finally:
                conn.close()

    def duplicated(self, method, path, name, value=None, data=None):
        """Send one envelope header twice and return (status, body).

        http.client rejects a repeated header through request(), so the raw
        putrequest/putheader path is used.  Both implementations read Origin,
        Content-Type and Content-Length with get_all() and must refuse a
        repeated value: two Content-Length lines are the classic smuggling
        primitive.
        """
        body = json.dumps(data if data is not None else {}).encode()
        if value is None:
            value = str(len(body))
        for attempt in (0, 1):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
            try:
                conn.putrequest(method, path, skip_accept_encoding=True)
                conn.putheader(name, value)
                conn.putheader(name, value)
                if name != "Origin":
                    conn.putheader("Origin", ORIGIN)
                if name != "Content-Type":
                    conn.putheader("Content-Type", "application/json")
                if name != "Content-Length":
                    conn.putheader("Content-Length", str(len(body)))
                conn.endheaders()
                conn.send(body)
                response = conn.getresponse()
                content = response.read()
                return response.status, json.loads(content) if content else None
            except (ConnectionAbortedError, ConnectionResetError):
                if attempt:
                    raise
            finally:
                conn.close()

    def test_repeated_envelope_headers_are_rejected(self):
        self.register()
        cases = [("Origin", ORIGIN, 403, "origin"),
                 ("Content-Type", "application/json", 415, "content_type"),
                 ("Content-Length", None, 400, "invalid_body")]
        for name, value, status, code in cases:
            with self.subTest(name):
                got_status, got_body = self.duplicated("POST", "/api/auth/login", name, value,
                                                       {"username": "tester_1",
                                                        "password": "correct horse battery"})
                self.assertEqual(got_status, status, got_body)
                self.assertEqual(got_body["code"], code)
        # A repeated header must never reach the handler: the account is intact.
        self.assertEqual(self.request("GET", "/api/session")[0], 200)

    def raw_get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response, response.read()
        finally:
            conn.close()

    def test_transport_headers_match_the_legacy_service(self):
        """Status line, Server, Connection and Content-Length stay on the wire.

        The legacy handler was BaseHTTPRequestHandler with protocol_version
        HTTP/1.1, server_version StarfieldAPI and an explicit Connection: close
        plus Content-Length on every answer.  wsgiref defaults to HTTP/1.0 and
        computes Content-Length only for a list result, so a Django migration
        has to restore each of these deliberately.
        """
        response, body = self.raw_get("/api/health")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.version, 11, "HTTP/1.1 status line")
        # The legacy handler built "StarfieldAPI " out of server_version plus an
        # empty sys_version, so only the trailing space differs.
        self.assertEqual(response.getheader("Server").strip(), "StarfieldAPI")
        self.assertEqual(response.getheader("Connection"), "close")
        self.assertEqual(response.getheader("Content-Length"), str(len(body)))
        self.assertEqual(json.loads(body), {"ok": True})
        # Error envelopes are sized too, which is what lets a client reuse the
        # connection state and what the legacy send_bytes always did.
        response, body = self.raw_get("/no-such-page")
        self.assertEqual(response.status, 404)
        self.assertEqual(response.getheader("Content-Length"), str(len(body)))
        self.assertEqual(json.loads(body)["code"], "not_found")

    def register(self, username="tester_1", password="correct horse battery"):
        status, headers, body = self.request("POST", "/api/auth/register", {"username": username, "password": password})
        self.assertEqual(status, 201, body)
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.csrf = body["csrfToken"]
        return body

    def save(self, node=None, revision=None):
        return self.request("PUT", "/api/me/node", {"node": node or candidate(), "revision": revision})

    def test_registration_sets_private_cookie_and_stores_only_hashes(self):
        body = self.register()
        self.assertEqual(body["user"]["username"], "tester_1")
        self.assertIsNone(body["node"])
        self.assertGreaterEqual(len(body["csrfToken"]), 32)
        status, headers, session = self.request("GET", "/api/session")
        self.assertEqual(status, 200)
        self.assertEqual(session["user"], body["user"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            user = db.execute("SELECT password_hash FROM users").fetchone()[0]
            token_hash = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
        self.assertNotIn("correct horse battery", user)
        self.assertTrue(user.startswith("scrypt$"))
        self.assertNotEqual(token_hash, self.cookie.split("=", 1)[1])
        status, headers, _ = self.request("POST", "/api/auth/login", {"username": "TESTER_1", "password": "correct horse battery"})
        self.assertEqual(status, 200)
        for flag in ["__Host-starfield_session=", "HttpOnly", "Secure", "SameSite=Lax", "Path=/"]:
            self.assertIn(flag, headers["Set-Cookie"])
        self.assertNotIn("Domain=", headers["Set-Cookie"])

    def test_duplicate_and_invalid_credentials_do_not_create_accounts(self):
        self.register()
        self.assertEqual(self.request("POST", "/api/auth/register", {"username": "TESTER_1", "password": "a good password"})[0], 409)
        for username, password in [("ab", "long enough pass"), ("空白名字", "long enough pass"), ("valid_name", "short")]:
            self.assertEqual(self.request("POST", "/api/auth/register", {"username": username, "password": password})[0], 400)
        wrong = self.request("POST", "/api/auth/login", {"username": "tester_1", "password": "wrong password"})
        missing = self.request("POST", "/api/auth/login", {"username": "unknown_1", "password": "wrong password"})
        self.assertEqual(wrong[0], 401)
        self.assertEqual(missing[0], 401)
        self.assertEqual(wrong[2], missing[2])

    def test_write_origin_json_csrf_and_anonymous_authorization(self):
        self.assertEqual(self.save()[0], 401)
        self.register()
        self.assertEqual(self.save()[0], 200)
        for change in [{"Origin": "https://evil.example"}, {"Origin": ""}, {"Content-Type": "text/plain"}, {"X-CSRF-Token": "wrong"}]:
            expected = 415 if "Content-Type" in change else 403
            self.assertEqual(self.request("PUT", "/api/me/node", {"node": candidate(), "revision": 1}, headers=change)[0], expected)
        self.assertEqual(self.request("PUT", "/api/me/node", {"node": candidate(), "revision": 1}, csrf=False)[0], 403)

    def test_malformed_json_types_and_lengths_return_four_hundreds(self):
        self.register()
        for raw in [b"{", b"[]", b"null", b'{"revision":NaN}', b'{"node":1,"node":2}', b'{"node":"\\ud800"}']:
            status, _, body = self.request("PUT", "/api/me/node", raw=raw)
            self.assertEqual(status, 400, (raw, status, body))
            self.assertNotIn("traceback", json.dumps(body).lower())
        for value in [True, -1, "1", 1.5, 2**64]:
            self.assertEqual(self.request("PUT", "/api/me/node", {"node": candidate(), "revision": value})[0], 400)
        status, _, _ = self.request("POST", "/api/auth/login", raw=b"{}", headers={"Transfer-Encoding": "chunked"})
        self.assertEqual(status, 400)
        self.assertEqual(self.request("POST", "/api/auth/login", raw=b"", headers={"Content-Length": str(13 * 1024 * 1024)})[0], 413)

    def test_server_owns_identity_and_users_cannot_overwrite_each_other(self):
        first = self.register()
        node = candidate()
        node.update({"id": "lin-xu", "owner": "冒名", "position": [999, 999, 999], "color": "red", "featured": True})
        status, _, saved = self.save(node)
        self.assertEqual(status, 200, saved)
        alice = saved["node"]
        self.assertEqual(alice["id"], "user-" + first["user"]["id"])
        self.assertEqual(alice["owner"], "tester_1")
        self.assertEqual(alice["ownerId"], first["user"]["id"])
        self.assertEqual(alice["color"], "#99caff")
        self.assertNotEqual(alice["position"], [999, 999, 999])
        self.assertNotIn("featured", alice)
        self.register("another_user")
        node["id"] = alice["id"]
        status, _, saved = self.save(node)
        self.assertEqual(status, 200)
        self.assertNotEqual(saved["node"]["id"], alice["id"])
        self.assertEqual(self.request("GET", "/api/nodes/" + alice["id"])[2]["node"], alice)
        self.assertEqual(self.request("PUT", "/api/nodes/" + alice["id"], {"node": node})[0], 405)

    def test_public_lists_exclude_html_and_full_nodes_load_on_demand(self):
        self.register()
        self.assertEqual(self.save()[0], 200)
        _, _, public = self.request("GET", "/api/nodes", cookie=False)
        self.assertFalse(public["truncated"])
        child = public["nodes"][0]["children"][0]
        self.assertNotIn("html", child)
        self.assertTrue(child["hasHtml"])
        full = self.request("GET", "/api/nodes/" + public["nodes"][0]["id"], cookie=False)
        self.assertEqual(full[0], 200)
        self.assertEqual(full[2]["node"]["children"][0]["html"], "<h1>几何</h1>")
        self.assertEqual(self.request("GET", "/api/nodes/invalid")[0], 404)

    def test_revisions_reject_stale_and_simultaneous_writes(self):
        self.register()
        saved = self.save()[2]["node"]
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(self.save(candidate("覆盖旧内容"))[0], 409)
        def update(name):
            return self.save(candidate(name), 1)[0]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(update, ["第一个修改", "第二个修改"]))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(self.request("GET", "/api/session")[2]["node"]["revision"], 2)

    def test_session_and_node_survive_restart_and_logout_revokes_cookie(self):
        self.register()
        node = self.save()[2]["node"]
        self.stop()
        self.start()
        session = self.request("GET", "/api/session")[2]
        self.assertEqual(session["node"], node)
        self.assertEqual(self.request("POST", "/api/auth/logout", {})[0], 200)
        self.assertIsNone(self.request("GET", "/api/session")[2]["user"])
        self.assertEqual(self.save(candidate("不能保存"), 1)[0], 401)

    def test_password_change_revokes_all_old_sessions_and_issues_one_new(self):
        self.register()
        old_cookie = self.cookie
        login = self.request("POST", "/api/auth/login", {"username": "tester_1", "password": "correct horse battery"})
        other_cookie = login[1]["Set-Cookie"].split(";", 1)[0]
        self.assertEqual(self.request("POST", "/api/auth/password", {"currentPassword": "incorrect pass", "newPassword": "a brand new password"})[0], 401)
        status, headers, body = self.request("POST", "/api/auth/password", {"currentPassword": "correct horse battery", "newPassword": "a brand new password"})
        self.assertEqual(status, 200, body)
        self.assertNotEqual(headers["Set-Cookie"].split(";", 1)[0], old_cookie)
        for cookie in [old_cookie, other_cookie]:
            self.assertIsNone(self.request("GET", "/api/session", headers={"Cookie": cookie})[2]["user"])
        self.cookie = headers["Set-Cookie"].split(";", 1)[0]
        self.csrf = body["csrfToken"]
        self.assertIsNotNone(self.request("GET", "/api/session")[2]["user"])
        self.assertEqual(self.request("POST", "/api/auth/login", {"username": "tester_1", "password": "correct horse battery"})[0], 401)
        self.assertEqual(self.request("POST", "/api/auth/login", {"username": "tester_1", "password": "a brand new password"})[0], 200)

    def test_content_validator_rejects_bad_metadata_ids_and_html_quotas(self):
        self.register()
        cases = []
        for key, value in [("name", "a"*31), ("bio", "a"*161), ("tags", ["a"]*7), ("tags", ["a"*13]), ("cluster", "invalid")]:
            node = candidate(); node[key] = value; cases.append(node)
        for key, value in [("title", "a"*31), ("description", "a"*161), ("id", "../oops"), ("template", "javascript"), ("html", "a"*(2*1024*1024+1))]:
            node = candidate(); node["children"][0][key] = value; cases.append(node)
        duplicate = candidate(); duplicate["children"] *= 2; cases.append(duplicate)
        total = candidate(); total["children"] = [{**total["children"][0], "id": "space-"+str(i), "html": "a"*(2*1024*1024)} for i in range(5)]; cases.append(total)
        for node in cases:
            self.assertEqual(self.save(node)[0], 400)
        self.assertIsNone(self.request("GET", "/api/session")[2]["node"])
        node = candidate(); node["children"][0]["html"] = "a"*(2*1024*1024)
        self.assertEqual(self.save(node)[0], 200)

    def test_persistent_username_and_ip_login_rate_limits(self):
        self.register()
        for i in range(8):
            status, _, _ = self.request("POST", "/api/auth/login", {"username": "tester_1", "password": "a wrong password"}, headers={"X-Real-IP": "192.0.2." + str(i+1)})
            self.assertEqual(status, 401)
        self.stop(); self.start()
        self.assertEqual(self.request("POST", "/api/auth/login", {"username": "tester_1", "password": "correct horse battery"}, headers={"X-Real-IP": "192.0.2.99"})[0], 429)
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            db.execute("DELETE FROM rate_limits")
            db.commit()
        for i in range(30):
            self.assertEqual(self.request("POST", "/api/auth/login", {"username": "missing_"+str(i), "password": "a wrong password"})[0], 401)
        status, headers, _ = self.request("POST", "/api/auth/login", {"username": "fresh_name", "password": "a wrong password"})
        self.assertEqual(status, 429)
        self.assertIn("Retry-After", headers)

    def test_expired_sessions_are_anonymous(self):
        self.register()
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE sessions SET expires_at=0")
            db.commit()
        self.assertIsNone(self.request("GET", "/api/session")[2]["user"])
        self.assertEqual(self.save()[0], 401)

    def test_auth_payloads_are_small_and_rejected_before_expensive_work(self):
        status, _, body = self.request("POST", "/api/auth/register", {"username": "tester_1", "password": "correct horse battery", "padding": "a"*4096})
        self.assertEqual(status, 413, body)
        self.assertIsNone(self.request("GET", "/api/session")[2]["user"])

    def test_oversized_json_structure_and_numeric_costs_are_rejected(self):
        self.register()
        excessive = {"node": candidate(), "revision": None, "padding": [0]*3000}
        self.assertEqual(self.request("PUT", "/api/me/node", excessive)[0], 400)
        deep = candidate(); deep["unused"] = [[[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]]]]]
        self.assertEqual(self.save(deep)[0], 400)
        for raw in [b'{"node":{},"revision":99999999999999999999999999999999999999999}', b'{"node":{},"revision":1e99999}']:
            self.assertEqual(self.request("PUT", "/api/me/node", raw=raw)[0], 400)

    def test_anonymous_save_is_rejected_before_waiting_for_body(self):
        # A client announces a valid large body but never sends it: authentication must run first.
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=2)
        try:
            conn.putrequest("PUT", "/api/me/node")
            for key, value in {"Origin": ORIGIN, "Content-Type": "application/json", "Content-Length": "1000000"}.items():
                conn.putheader(key, value)
            conn.endheaders()
            response = conn.getresponse()
            self.assertEqual(response.status, 401)
            response.read()
        finally:
            conn.close()

    def test_public_list_caps_at_500_and_reports_truncation(self):
        # Seed genuine storage rows without 501 expensive password hashes.
        self.register()
        self.save()
        with contextlib.closing(sqlite3.connect(self.database)) as db:
            # Read the two payload columns by name: the legacy DDL declares
            # summary_data before data while the Django model declares data
            # first, and the Django tables carry extra responsibility columns
            # that a positional INSERT would miss.
            summary_data, data = db.execute(
                "SELECT summary_data, data FROM nodes").fetchone()
            for i in range(500):
                key = "fixture-"+str(i)
                db.execute("INSERT INTO users (id, username, username_key, password_hash,"
                           " created_at) VALUES (?,?,?,?,?)", (key, key, key, "unused", 0))
                summary_node = json.loads(data); summary_node["id"] = key
                db.execute("INSERT INTO nodes (user_id, node_id, revision, summary_data,"
                           " data, updated_at) VALUES (?,?,?,?,?,?)",
                           (key, key, 1, summary_data, json.dumps(summary_node), i))
            db.commit()
        status, _, body = self.request("GET", "/api/nodes", cookie=False)
        self.assertEqual(status, 200)
        self.assertEqual(len(body["nodes"]), 500)
        self.assertTrue(body["truncated"])
        self.assertTrue(all("html" not in child for node in body["nodes"] for child in node["children"]))

    def test_dev_static_mode_blocks_private_files_and_traversal(self):
        self.stop(); self.start(secure=False, origin="http://127.0.0.1:4183")
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        conn.request("GET", "/")
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
        self.assertIn(b"<!doctype html>", response.read().lower())
        conn.close()
        # A static asset keeps the legacy preview headers: a real content type, a
        # length that matches the body, and no Content-Disposition.
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        conn.request("GET", "/app.js")
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "text/javascript")
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
        self.assertIsNone(response.getheader("Content-Disposition"))
        length = int(response.getheader("Content-Length"))
        self.assertGreater(length, 1000)
        self.assertEqual(len(response.read()), length)
        conn.close()
        for path in ["/backend/server.py", "/../backend/server.py", "/%2e%2e/backend/server.py", "/%zz", "/%00", "/api/nodes/%zz"]:
            status, _, _ = self.request("GET", path)
            self.assertIn(status, [400, 404])

    def test_trailing_slash_is_not_a_route(self):
        # The legacy router compared the decoded path verbatim, so these were
        # 404s rather than aliases; the Django router must stay equally strict.
        for path in ["/api/health/", "/api/session/", "/api/nodes/"]:
            status, _, body = self.request("GET", path)
            self.assertEqual(status, 404, path)
            self.assertEqual(body["code"], "not_found", path)


if __name__ == "__main__":
    unittest.main()
