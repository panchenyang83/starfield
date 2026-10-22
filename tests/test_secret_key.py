"""SECRET_KEY must never fall back to a value published in the repository.

The API signs nothing with Django today, so the value is inert; it becomes a
real vulnerability the moment a later feature uses django.core.signing, which
is why starfield.secret_key generates and persists one instead of shipping a
default.
"""
import contextlib
import os
import pathlib
import stat
import tempfile
import unittest

from starfield.secret_key import FILENAME, load

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEYS = ("STARFIELD_DJANGO_SECRET", "STARFIELD_SECRET_FILE")


@contextlib.contextmanager
def clean_environment(**values):
    saved = {name: os.environ.get(name) for name in KEYS}
    for name in KEYS:
        os.environ.pop(name, None)
    os.environ.update(values)
    try:
        yield
    finally:
        for name in KEYS:
            os.environ.pop(name, None)
            if saved[name] is not None:
                os.environ[name] = saved[name]


class SecretKeyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="starfield-secret-")
        self.addCleanup(self.directory.cleanup)
        self.base = pathlib.Path(self.directory.name)

    def test_environment_value_wins_and_creates_no_file(self):
        with clean_environment(STARFIELD_DJANGO_SECRET="from-the-environment"):
            self.assertEqual(load(self.base), "from-the-environment")
        self.assertFalse((self.base / "var" / FILENAME).exists())

    def test_a_generated_file_is_owner_only_and_stable(self):
        with clean_environment():
            first = load(self.base)
            second = load(self.base)
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first), 32)
        path = self.base / "var" / FILENAME
        self.assertTrue(path.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        # The value is not the public constant this project used to ship.
        self.assertNotEqual(first, "starfield-does-not-use-django-signing")

    def test_secret_file_override_is_honoured(self):
        elsewhere = self.base / "elsewhere" / "key.txt"
        with clean_environment(STARFIELD_SECRET_FILE=str(elsewhere)):
            value = load(self.base)
        self.assertEqual(elsewhere.read_text(encoding="ascii").strip(), value)

    def test_a_read_only_location_degrades_to_an_ephemeral_key(self):
        if os.name != "posix":
            self.skipTest("POSIX permissions are needed to make the path read-only")
        locked = self.base / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        with clean_environment():
            self.assertTrue(load(locked))

    def test_settings_no_longer_contains_a_public_default(self):
        text = (ROOT / "starfield" / "settings.py").read_text(encoding="utf-8")
        self.assertNotIn("starfield-does-not-use-django-signing", text)
        self.assertIn("load_secret_key", text)


if __name__ == "__main__":
    unittest.main()
