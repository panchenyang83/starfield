"""deploy/backup.sh: an online copy, a files snapshot and pruning.

The script is what the nightly timer runs, so it is tested the way the timer
runs it: a real legacy database, a temporary destination, a small retention.
"""
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "backup.sh"


def shell_is_usable(shell="sh"):
    """False when this host cannot spawn the shell at all.

    A sandbox may block process creation or stdio pipes; that is an
    environment limit, not a broken script, so the tests skip instead of
    failing. CI runs them for real.
    """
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
    """subprocess.run without pipes: some sandboxes deny CreatePipe."""
    with tempfile.TemporaryFile() as sink:
        result = subprocess.run(argv, stdout=sink, stderr=sink, **kwargs)
        sink.seek(0)
        output = sink.read().decode("utf-8", "replace")
    return result, output


class BackupScriptTests(unittest.TestCase):
    def setUp(self):
        if not shell_is_usable():
            self.skipTest("no usable POSIX shell to run deploy/backup.sh")
        self.dir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".backup-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        sys.path.insert(0, str(ROOT))
        from tests import legacy_database

        self.database = self.dir / "starfield.sqlite3"
        legacy_database.create(self.database)
        self.files = self.dir / "files"
        self.files.mkdir()
        (self.files / "f-0123456789abcdef").write_bytes(b"hello upload")
        self.dest = self.dir / "backups"
        self.env = dict(os.environ,
                        STARFIELD_DATABASE=str(self.database),
                        STARFIELD_BACKUP_DIR=str(self.dest),
                        STARFIELD_BACKUP_KEEP="2",
                        STARFIELD_PYTHON=sys.executable)

    def backup(self):
        result, output = run_script(["sh", str(SCRIPT)], env=self.env,
                                    cwd=str(ROOT))
        self.assertEqual(result.returncode, 0, output)
        return output

    def copies(self):
        return sorted(self.dest.glob("starfield-*.sqlite3"))

    def test_a_live_database_is_copied_consistently(self):
        self.backup()
        copies = self.copies()
        self.assertEqual(len(copies), 1)
        db = sqlite3.connect(str(copies[0]))
        try:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            usernames = [row[0] for row in db.execute("SELECT username FROM users")]
            self.assertEqual(usernames, ["alice"])
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            db.close()
        self.assertIn("spaces", tables)
        # Password hashes and session tokens live in this file.
        if os.name != "nt":
            self.assertEqual(copies[0].stat().st_mode & 0o777, 0o600)

    def test_uploads_are_snapshotted_next_to_the_database_copy(self):
        self.backup()
        snapshots = sorted(self.dest.glob("files-*"))
        self.assertEqual(len(snapshots), 1)
        copied = snapshots[0] / "f-0123456789abcdef"
        self.assertTrue(copied.is_file())
        self.assertEqual(copied.read_bytes(), b"hello upload")

    def test_old_copies_are_pruned_to_the_retention_count(self):
        self.dest.mkdir(parents=True)
        for day in (1, 2, 3):
            old = self.dest / ("starfield-2020010%dT000000Z.sqlite3" % day)
            old.write_bytes(b"")
            stamp = 1577836800 + day * 86400
            os.utime(old, (stamp, stamp))
        self.backup()
        copies = self.copies()
        self.assertEqual(len(copies), 2, [path.name for path in copies])
        # The newest copy is the one just taken, not one of the old ones.
        self.assertNotIn(copies[-1].name, {
            "starfield-20200101T000000Z.sqlite3",
            "starfield-20200102T000000Z.sqlite3",
            "starfield-20200103T000000Z.sqlite3",
        })

    def test_a_missing_database_fails_instead_of_writing_an_empty_copy(self):
        self.env["STARFIELD_DATABASE"] = str(self.dir / "absent.sqlite3")
        result, output = run_script(["sh", str(SCRIPT)], env=self.env,
                                    cwd=str(ROOT))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no database", output)
        self.assertFalse(self.dest.exists() and self.copies())


if __name__ == "__main__":
    unittest.main()
