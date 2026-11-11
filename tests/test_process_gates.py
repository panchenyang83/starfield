"""Run two HTTP servers against one Redis so shared gates are observed end to end.

The gate-level cross-process test proves the leases are shared; this one proves
the middleware and the request path actually consult them.  Two real
`starfield/serve.py` processes (the same entry point the production unit uses)
share a single fake TCP Redis; the test process takes a lease and checks that
both servers answer 503 for the paths the lease protects while cheap reads stay
green.
"""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.pop("STARFIELD_REDIS_URL", None)

try:
    import fakeredis
except ImportError:  # pragma: no cover - the dependency is optional locally
    fakeredis = None

try:
    import django  # noqa: F401
except ImportError:  # the checks job runs the legacy suite without Django
    django = None

from starfield import cache, gate

requires_redis = unittest.skipUnless(
    fakeredis is not None and hasattr(fakeredis, "TcpFakeServer") and django is not None,
    "fakeredis with Lua support and Django are both needed (pip install fakeredis lupa)")


def free_port():
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


def get(port, path, timeout=5.0):
    """A GET that keeps the status and the headers of an error response."""
    request = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.status, dict(answer.headers), answer.read()
    except urllib.error.HTTPError as refused:
        return refused.code, dict(refused.headers), refused.read()


@requires_redis
class ProcessGateCase(unittest.TestCase):
    """Two servers, one Redis, gates taken from outside both of them."""

    @classmethod
    def setUpClass(cls):
        cls.workdir = tempfile.mkdtemp(prefix="process-gates-")
        cls.database = os.path.join(cls.workdir, "starfield.sqlite3")
        cls.redis = fakeredis.TcpFakeServer(("127.0.0.1", 0))
        cls.url = "redis://127.0.0.1:%d/0" % cls.redis.server_address[1]
        cls.thread = threading.Thread(target=cls.redis.serve_forever, daemon=True)
        cls.thread.start()
        cls.ports = [free_port(), free_port()]
        cls.servers = []
        try:
            # The first server migrates; the second must only start once the
            # schema exists, or `applied()` refuses it as an unsettled database.
            for index, port in enumerate(cls.ports):
                cls.servers.append(cls.spawn(port, migrate=index == 0))
                cls.wait_for(port)
        except Exception:
            cls.stop_all()
            raise

    @classmethod
    def spawn(cls, port, migrate):
        command = [sys.executable, os.path.join(ROOT, "starfield", "serve.py"),
                   "--database", cls.database, "--dev", "--port", str(port)]
        if migrate:
            command.append("--migrate")
        environment = dict(os.environ)
        environment["STARFIELD_REDIS_URL"] = cls.url
        environment.setdefault("STARFIELD_DJANGO_SECRET", "process-gate-secret")
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        log = open(os.path.join(cls.workdir, "serve-%d.log" % port), "wb")
        cls.logs = getattr(cls, "logs", [])
        cls.logs.append(log)
        return subprocess.Popen(command, cwd=ROOT, env=environment,
                                stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL)

    @classmethod
    def wait_for(cls, port):
        deadline = time.time() + 40.0
        while time.time() < deadline:
            try:
                status, _, body = get(port, "/api/health", timeout=2.0)
            except (urllib.error.URLError, OSError):
                time.sleep(0.2)
                continue
            if status == 200 and b'"ok":true' in body:
                return
            time.sleep(0.2)
        cls.dump_logs()
        raise AssertionError("server on %d never became healthy" % port)

    @classmethod
    def dump_logs(cls):
        for log in getattr(cls, "logs", []):
            log.flush()
        for name in sorted(os.listdir(cls.workdir)):
            if name.endswith(".log"):
                with open(os.path.join(cls.workdir, name), "rb") as handle:
                    sys.stderr.write("--- %s ---\n%s\n" % (name, handle.read().decode("utf-8", "replace")))

    @classmethod
    def stop_all(cls):
        for process in getattr(cls, "servers", []):
            if process.poll() is None:
                process.terminate()
        for process in getattr(cls, "servers", []):
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
        for log in getattr(cls, "logs", []):
            try:
                log.close()
            except OSError:
                pass

    @classmethod
    def tearDownClass(cls):
        cls.stop_all()
        cls.redis.shutdown()
        cls.redis.server_close()

    def setUp(self):
        gate.configure(gate.RedisBackend(self.url))
        self.raw = gate.RedisBackend(self.url).client
        self.raw.flushall()
        cache.configure(None)

    def tearDown(self):
        gate.configure(None)
        cache.configure(None)
        self.raw.close()

    def test_both_servers_answer_health(self):
        for port in self.ports:
            status, headers, body = get(port, "/api/health")
            self.assertEqual(status, 200)
            self.assertIn(b'"ok":true', body)
            self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_the_heavy_slots_are_shared_across_servers(self):
        handles = [gate.HEAVY.acquire(timeout=0) for _ in range(gate.HEAVY_LIMIT)]
        self.assertTrue(all(handles))
        try:
            for port in self.ports:
                # GET /api/session is one of the heavy paths, like the old server.
                # The view waits up to heavy's five second budget for the slot,
                # so the client timeout has to be larger than that budget.
                status, headers, body = get(port, "/api/session", timeout=15.0)
                self.assertEqual(status, 503)
                self.assertIn('"code":"busy"'.encode(), body)
                self.assertEqual(headers.get("Retry-After"), "3")
                # Cheap reads must keep working while a heavy request is running.
                status, _, body = get(port, "/api/health")
                self.assertEqual(status, 200)
                self.assertIn(b'"ok":true', body)
        finally:
            for handle in handles:
                gate.HEAVY.release(handle)
        for port in self.ports:
            status, _, _ = get(port, "/api/session", timeout=15.0)
            self.assertEqual(status, 200)

    def test_the_worker_slots_are_shared_across_servers(self):
        handles = [gate.WORKER.acquire(timeout=0) for _ in range(gate.WORKER_LIMIT)]
        self.assertTrue(all(handle is not None for handle in handles))
        try:
            self.assertIsNone(gate.WORKER.acquire(timeout=0))
            for port in self.ports:
                status, headers, body = get(port, "/api/nodes")
                self.assertEqual(status, 503)
                self.assertEqual(headers.get("Retry-After"), "3")
                self.assertIn('"code":"overloaded"'.encode(), body)
                # The probe stays exempt on every server, so the timer is not
                # alarmed by a pool that is merely full.
                self.assertEqual(get(port, "/api/health")[0], 200)
        finally:
            for handle in handles:
                gate.WORKER.release(handle)
        for port in self.ports:
            self.assertEqual(get(port, "/api/nodes")[0], 200)

    def test_the_limiter_is_shared_across_servers(self):
        # Five registrations are allowed per address; the sixth is refused, and
        # the budget is spent across both servers, not once per server.
        codes = []
        for index in range(6):
            port = self.ports[index % 2]
            payload = ('{"username":"wired_%d","password":"correct horse battery"}' % index).encode()
            request = urllib.request.Request("http://127.0.0.1:%d/api/auth/register" % port, data=payload, method="POST")
            request.add_header("Content-Type", "application/json")
            request.add_header("Origin", "http://127.0.0.1:%d" % port)
            try:
                with urllib.request.urlopen(request, timeout=10) as answer:
                    codes.append(answer.status)
            except urllib.error.HTTPError as refused:
                codes.append(refused.code)
        self.assertEqual(codes[:1], [201])
        self.assertIn(429, codes)


if __name__ == "__main__":
    unittest.main()
