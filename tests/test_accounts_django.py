"""The account contract suite, re-run against the Django implementation.

tests/test_accounts.py is the specification.  This module keeps those tests
untouched and only swaps the server factory, so a behaviour change in either
implementation breaks exactly the same assertions.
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
# The sibling contract modules import each other by bare module name, exactly
# as `unittest discover -s tests` arranges for the legacy job.
sys.path.insert(0, str(ROOT / "tests"))

_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-accounts-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "django.sqlite3")

django.setup()

from starfield import testing  # noqa: E402
from tests import test_accounts, test_deletion_http, test_space_http  # noqa: E402


class DjangoAccountHTTPTests(test_accounts.AccountHTTPTests):
    """Mirror of the legacy setUp, pointed at the Django server factory."""

    def setUp(self):
        self.create_server = testing.create_server
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "tests", prefix=".django-accounts-")
        self.database = pathlib.Path(self.directory.name) / "accounts.sqlite3"
        self.server = None
        self.start()
        self.cookie = None
        self.csrf = None

    def tearDown(self):
        from django.db import connections
        connections.close_all()
        try:
            super().tearDown()
        except OSError:
            # Windows keeps the SQLite handle until the last request thread
            # exits; the temporary directory is disposable either way.
            pass


class DjangoSpaceHTTPTests(test_space_http.SpaceHTTPTests):
    """Spaces, streamed uploads and authorized binary downloads through Django."""

    FIXTURE = DjangoAccountHTTPTests


class DjangoDeletionHTTPTests(test_deletion_http.DeletionHTTPTests):
    """Preview, confirm and file collection for subtree deletion through Django."""

    FIXTURE = DjangoAccountHTTPTests


if __name__ == "__main__":
    unittest.main()