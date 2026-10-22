"""The operator panel: opt-in routing, token gate, masking and asset allowlist.

The panel is the one place that reads account rows, so its access control and
its redaction are contract, not polish: it must 404 unless an operator asked
for it, it must never print a username or a password hash, and it must serve
exactly the two vendored scripts.
"""
import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-tools-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "tools.sqlite3")

django.setup()

from django.test import Client  # noqa: E402

from api.http import SITE  # noqa: E402
from api.security import hash_password  # noqa: E402

ORIGIN = "https://star.wmmath.xin"
OPERATOR = "operator_probe"


class ToolPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from starfield.testing import configure_database

        configure_database(os.environ["STARFIELD_DATABASE"])
        from api import service
        service.register(OPERATOR, OPERATOR, hash_password("operator passphrase"))

    def setUp(self):
        self.environment = {name: os.environ.get(name)
                            for name in ("STARFIELD_TOOLS", "STARFIELD_TOOLS_TOKEN")}
        SITE.configure(ORIGIN, secure=False)
        os.environ["STARFIELD_TOOLS"] = "1"
        os.environ.pop("STARFIELD_TOOLS_TOKEN", None)

    def tearDown(self):
        SITE.configure(ORIGIN, secure=True)
        for name, value in self.environment.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_panel_is_off_unless_the_operator_asks_for_it(self):
        os.environ.pop("STARFIELD_TOOLS", None)
        response = Client().get("/tools/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "没有找到这个页面。", "code": "not_found"})

    def test_panel_renders_the_vendored_htmx_and_alpine_shell(self):
        response = Client().get("/tools/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", response["Content-Security-Policy"])
        page = response.content.decode("utf-8")
        self.assertIn("/tools/assets/htmx.min.js", page)
        self.assertIn("/tools/assets/alpine.min.js", page)
        self.assertIn('x-data="panel()"', page)
        self.assertIn('hx-get="/tools/stats/"', page)

    def test_stats_fragment_reports_tables_and_masks_accounts(self):
        response = Client().get("/tools/stats/")
        self.assertEqual(response.status_code, 200)
        fragment = response.content.decode("utf-8")
        self.assertIn("表行数", fragment)
        self.assertIn("<code>users</code>", fragment)
        self.assertIn("<code>django_migrations</code>", fragment)
        self.assertIn("最近迁移", fragment)
        self.assertIn("<code>api</code>", fragment)
        masked = OPERATOR[:2] + "*" * (len(OPERATOR) - 2)
        self.assertIn(masked, fragment)
        self.assertNotIn(OPERATOR, fragment)
        self.assertNotIn("scrypt$", fragment)

    def test_stats_honour_the_query_filter(self):
        response = Client().get("/tools/stats/", {"q": "space"})
        fragment = response.content.decode("utf-8")
        self.assertIn("<code>spaces</code>", fragment)
        self.assertIn("<code>space_files</code>", fragment)
        self.assertNotIn("<code>users</code>", fragment)
        self.assertIn("过滤「space」", fragment)

    def test_assets_serve_only_the_two_vendored_scripts(self):
        for name, size in (("htmx.min.js", 50917), ("alpine.min.js", 55935)):
            response = Client().get("/tools/assets/" + name)
            self.assertEqual(response.status_code, 200, name)
            self.assertTrue(response["Content-Type"].startswith("text/javascript"))
            self.assertEqual(len(response.content), size, name)
        for name in ("settings.py", "nope.js", "htmx.min.js.bak"):
            self.assertEqual(Client().get("/tools/assets/" + name).status_code, 404, name)

    def test_secure_mode_needs_the_operator_token(self):
        SITE.configure(ORIGIN, secure=True)
        # Without a configured token the panel stays invisible, not merely locked.
        self.assertEqual(Client().get("/tools/").status_code, 404)
        os.environ["STARFIELD_TOOLS_TOKEN"] = "operator-token-42"
        locked = Client().get("/tools/")
        self.assertEqual(locked.status_code, 403)
        self.assertEqual(locked.json()["code"], "tools")
        self.assertEqual(Client().get("/tools/?token=operator-token-42").status_code, 200)
        self.assertEqual(Client().get("/tools/", HTTP_X_TOOLS_TOKEN="operator-token-42").status_code,
                         200)
        # A script tag cannot send the header, so the vendored libraries stay
        # reachable once the panel itself is enabled.
        self.assertEqual(Client().get("/tools/assets/htmx.min.js").status_code, 200)


if __name__ == "__main__":
    unittest.main()
