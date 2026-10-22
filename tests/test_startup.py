"""Boot checks: refuse a stale schema, honour the deployment environment.

The old service created missing tables on every start.  Under gunicorn the
database is adopted once (migrate --fake-initial) and then checked at boot, so
a half-migrated file fails loudly in the master process instead of answering
500s from every worker.
"""
import atexit
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import unittest

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-startup-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "startup.sqlite3")

django.setup()

from django.conf import settings  # noqa: E402
from django.db import connections  # noqa: E402
from starfield import startup, testing  # noqa: E402


def point_at(database):
    settings.DATABASES["default"]["NAME"] = str(database)
    connections.close_all()


class StartupTests(unittest.TestCase):
    def tearDown(self):
        connections.close_all()

    def test_a_missing_database_is_not_ready(self):
        self.assertFalse(startup.applied(_workdir / "absent.sqlite3"))

    def test_an_untouched_database_file_is_not_ready(self):
        path = _workdir / "empty.sqlite3"
        path.touch()
        point_at(path)
        with self.assertRaises(SystemExit) as caught:
            startup.assert_ready()
        self.assertIn("migrate --fake-initial", str(caught.exception))

    def test_a_migrated_database_is_ready(self):
        database = _workdir / "ready.sqlite3"
        testing.configure_database(database)
        startup.assert_ready()
        self.assertTrue(startup.applied(database))

    def test_a_database_missing_a_later_migration_is_not_ready(self):
        # Faking 0001 alone is the situation that used to start happily and
        # then fail on the missing ON CONFLICT unique index from 0002/0003.
        database = _workdir / "partial.sqlite3"
        testing.configure_database(database)
        db = sqlite3.connect(str(database))
        try:
            db.execute("DELETE FROM django_migrations WHERE app = 'api' AND name = '0003_performance_indexes'")
            db.commit()
        finally:
            db.close()
        with self.assertRaises(SystemExit):
            startup.assert_ready()


class ConfigureSiteTests(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        for key in ("STARFIELD_ORIGIN", "STARFIELD_INSECURE"):
            os.environ.pop(key, None)
        os.environ.update({key: value for key, value in self.saved.items()
                          if key in ("STARFIELD_ORIGIN", "STARFIELD_INSECURE")})
        startup.configure_site()

    def test_the_deployment_environment_is_honoured(self):
        from api.http import SITE

        os.environ["STARFIELD_ORIGIN"] = "https://example.test"
        os.environ.pop("STARFIELD_INSECURE", None)
        origin, secure = startup.configure_site()
        self.assertEqual(origin, "https://example.test")
        self.assertTrue(secure)
        self.assertEqual(SITE.origin, "https://example.test")
        self.assertTrue(SITE.secure)

    def test_the_insecure_flag_drops_the_secure_cookie(self):
        os.environ["STARFIELD_INSECURE"] = "1"
        _origin, secure = startup.configure_site()
        self.assertFalse(secure)

    def test_the_defaults_match_the_documented_origin(self):
        os.environ.pop("STARFIELD_ORIGIN", None)
        os.environ.pop("STARFIELD_INSECURE", None)
        origin, secure = startup.configure_site()
        self.assertEqual(origin, startup.DEFAULT_ORIGIN)
        self.assertEqual(origin, "https://star.wmmath.xin")
        self.assertTrue(secure)


if __name__ == "__main__":
    unittest.main()
