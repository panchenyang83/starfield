"""deploy/uptime_check.sh is what tells a human the API died.

The probe is run the way the timer runs it: a real HTTP server, a real
interpreter, a real exit code.  A sandbox that cannot spawn a POSIX shell skips
these; CI runs them for real.
"""
import http.server
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "uptime_check.sh"


def shell_is_usable(shell="sh"):
    if shutil.which(shell) is None:
        return False
    try:
        probe = subprocess.run([shell, "-c", "exit 0"],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=60)
    except (PermissionError, OSError):
        return False
    return probe.returncode == 0


def run_script(argv, **kwargs):
    """No pipes: some sandboxes deny CreatePipe."""
    with tempfile.TemporaryFile() as sink:
        result = subprocess.run(argv, stdout=sink, stderr=sink, **kwargs)
        sink.seek(0)
        output = sink.read().decode("utf-8", "replace")
    return result, output


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {
            "/ok": (200, b'{"ok":true}'),
            "/wrong": (200, b'{"ok":false}'),
            "/broken": (500, b'{"error":"boom"}'),
            "/text": (200, b"not json"),
            "/degraded": (200, b'{"ok":true,"status":"degraded",'
                               b'"checks":{"database":"ok","redis":"error"}}'),
            "/down": (503, b'{"ok":false,"status":"down",'
                           b'"checks":{"database":"stale","redis":"off"}}'),
        }
        status, body = routes.get(self.path, (404, b"{}"))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class UptimeScriptTests(unittest.TestCase):
    def setUp(self):
        if not shell_is_usable():
            self.skipTest("no usable POSIX shell to run deploy/uptime_check.sh")
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _Health)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 10)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.dir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".uptime-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.env = dict(os.environ,
                        STARFIELD_HEALTH_URL=self.base + "/ok",
                        STARFIELD_PYTHON=sys.executable)
        self.env.pop("STARFIELD_UPTIME_HOOK", None)

    def probe(self, path="/ok", **extra):
        self.env["STARFIELD_HEALTH_URL"] = self.base + path
        self.env.update(extra)
        return run_script(["sh", str(SCRIPT)], env=self.env, cwd=str(ROOT))

    def test_a_healthy_api_exits_zero(self):
        result, output = self.probe()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("uptime: ok", output)

    def test_a_non_200_answer_fails(self):
        result, output = self.probe("/broken")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("status 500", output)

    def test_a_health_payload_that_says_not_ok_fails(self):
        result, output = self.probe("/wrong")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("health payload", output)

    def test_a_body_that_is_not_json_fails(self):
        result, output = self.probe("/text")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not JSON", output)

    def test_a_degraded_api_exits_zero_and_names_the_check(self):
        # Readiness can be non-fatal: the site still serves, one optional
        # dependency is down.  The probe must stay quiet (no alert) but record it.
        result, output = self.probe("/degraded")
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("degraded", output)
        self.assertIn("redis", output)

    def test_a_503_reports_the_failing_checks(self):
        result, output = self.probe("/down")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("status 503", output)
        self.assertIn("database", output)

    def test_an_unreachable_api_fails(self):
        # Nothing listens on port 9 (discard); the probe must say so, not hang.
        self.env["STARFIELD_HEALTH_URL"] = "http://127.0.0.1:9/api/health"
        result, output = run_script(["sh", str(SCRIPT)], env=self.env, cwd=str(ROOT))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("request failed", output)

    def test_the_optional_hook_receives_the_reason(self):
        hook_file = self.dir / "hook.txt"
        # sh needs a POSIX path: a literal C:\... loses its backslashes.
        hook = 'echo "$STARFIELD_UPTIME_MESSAGE" >> "%s"' % hook_file.as_posix()
        result, output = self.probe("/broken", STARFIELD_UPTIME_HOOK=hook)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("status 500", hook_file.read_text(encoding="utf-8"))
