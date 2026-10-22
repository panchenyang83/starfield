"""The dependency-free entry point must honour its own --dev flags.

`starfield/wsgi.py` configures the public origin from the environment when it is
imported, and `serve.py` imports it while booting.  When the flags were applied
before that import they were silently overwritten: --dev kept enforcing the
HTTPS origin (every POST answered 403 origin) and kept issuing the Secure
__Host- cookie, which a browser on http://127.0.0.1 drops.  This test starts the
real entry point and drives an account request through it.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import django  # noqa: F401
except ImportError:  # the checks job runs the legacy suite without Django
    django = None

requires_django = unittest.skipUnless(
    django is not None, "serve.py needs Django; skipped in the legacy-only run")


def free_port():
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


@requires_django
class DevEntryPointCase(unittest.TestCase):
    """One real `serve.py --dev --migrate`, then a login through it."""

    @classmethod
    def setUpClass(cls):
        cls.workdir = tempfile.mkdtemp(prefix="serve-entry-")
        cls.database = os.path.join(cls.workdir, "starfield.sqlite3")
        cls.port = free_port()
        cls.origin = "http://127.0.0.1:%d" % cls.port
        cls.log_path = os.path.join(cls.workdir, "serve.log")
        environment = dict(os.environ)
        environment.setdefault("STARFIELD_DJANGO_SECRET", "serve-entry-secret")
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        # A deployment origin in the environment is exactly what the bug needed
        # in order to look harmless: the command line must still win.
        environment["STARFIELD_ORIGIN"] = "https://star.wmmath.xin"
        cls.log = open(cls.log_path, "wb")
        cls.process = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "starfield", "serve.py"),
             "--database", cls.database, "--dev", "--migrate", "--port", str(cls.port)],
            cwd=ROOT, env=environment, stdout=cls.log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL)
        deadline = time.time() + 60.0
        while time.time() < deadline:
            try:
                status, _, _ = cls.request("GET", "/api/health")
            except (urllib.error.URLError, OSError):
                time.sleep(0.2)
                continue
            if status == 200:
                return
            time.sleep(0.2)
        cls.dump_log()
        raise AssertionError("serve.py --dev never became healthy")

    @classmethod
    def tearDownClass(cls):
        if cls.process.poll() is None:
            cls.process.terminate()
        try:
            cls.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        cls.log.close()

    @classmethod
    def dump_log(cls):
        cls.log.flush()
        with open(cls.log_path, "rb") as handle:
            sys.stderr.write(handle.read().decode("utf-8", "replace"))

    @classmethod
    def request(cls, method, path, payload=None, origin=True, timeout=20.0):
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(cls.origin + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if origin:
            request.add_header("Origin", cls.origin)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                return answer.status, dict(answer.headers), answer.read()
        except urllib.error.HTTPError as refused:
            return refused.code, dict(refused.headers), refused.read()

    def test_a_development_origin_can_register(self):
        status, headers, body = self.request(
            "POST", "/api/auth/register",
            {"username": "dev_entry_1", "password": "correct horse battery"})
        self.assertEqual(status, 201, body)
        cookie = headers.get("Set-Cookie", "")
        self.assertTrue(cookie.startswith("starfield_session="), cookie)
        self.assertNotIn("__Host-", cookie)
        self.assertNotIn("Secure", cookie)

    def test_the_origin_check_still_runs(self):
        status, _, body = self.request(
            "POST", "/api/auth/register",
            {"username": "dev_entry_2", "password": "correct horse battery"},
            origin=False)
        self.assertEqual(status, 403)
        self.assertIn('"code":"origin"'.encode(), body)

    def test_the_tools_panel_is_available_in_development(self):
        status, _, body = self.request("GET", "/tools")
        self.assertEqual(status, 200, body)
        self.assertIn(b"htmx.min.js", body)


if __name__ == "__main__":
    unittest.main()
