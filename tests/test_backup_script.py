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

    def verify(self):
        return run_script(["sh", str(SCRIPT), "--verify"], env=self.env,
                          cwd=str(ROOT))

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

    def test_a_destination_without_space_fails_before_writing(self):
        # A full disk must not be discovered halfway through a snapshot.
        self.env["STARFIELD_BACKUP_MIN_FREE_MB"] = str(1024 * 1024)  # one TiB
        result, output = run_script(["sh", str(SCRIPT)], env=self.env,
                                    cwd=str(ROOT))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("free at", output)
        self.assertEqual(self.copies(), [])

    def test_a_size_budget_removes_the_oldest_snapshot(self):
        # Retention by count alone lets seven copies of a growing database fill
        # the disk.  The budget keeps the total under a ceiling as well.
        self.dest.mkdir(parents=True)
        # One MiB each: with a one MiB budget even a single old copy plus the
        # new snapshot is over the ceiling, so the budget alone must prune.
        for day in (1, 2):
            old = self.dest / ("starfield-2020010%dT000000Z.sqlite3" % day)
            old.write_bytes(b"x" * (1024 * 1024))
            stamp = 1577836800 + day * 86400
            os.utime(old, (stamp, stamp))
        # Keep both old copies for the count pass so only the budget can remove
        # them; one 700 KiB copy would already fit under 1 MiB.
        self.env["STARFIELD_BACKUP_KEEP"] = "3"
        self.env["STARFIELD_BACKUP_MAX_MB"] = "1"
        output = self.backup()
        self.assertIn("pruned snapshot", output)
        copies = self.copies()
        self.assertEqual(len(copies), 1, [path.name for path in copies])
        self.assertNotIn("20200101", copies[0].name)
        self.assertNotIn("20200102", copies[0].name)

    def test_a_missing_database_fails_instead_of_writing_an_empty_copy(self):
        self.env["STARFIELD_DATABASE"] = str(self.dir / "absent.sqlite3")
        result, output = run_script(["sh", str(SCRIPT)], env=self.env,
                                    cwd=str(ROOT))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no database", output)
        self.assertFalse(self.dest.exists() and self.copies())

    def test_manifest_records_a_checksum_and_verify_accepts_it(self):
        self.backup()
        result, output = self.verify()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("verified", output)
        manifests = sorted(self.dest.glob("starfield-*.manifest"))
        self.assertEqual(len(manifests), 1)
        body = manifests[0].read_text(encoding="utf-8")
        self.assertIn("format=starfield-backup-v1", body)
        self.assertIn("files_count=1", body)
        self.assertIn("files_bytes=12", body)
        if os.name != "nt":
            self.assertEqual(manifests[0].stat().st_mode & 0o777, 0o600)

    def test_verify_refuses_a_tampered_copy(self):
        self.backup()
        copy = self.copies()[0]
        with copy.open("ab") as handle:
            handle.write(b"junk")
        result, output = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not match", output)

    def test_verify_without_a_manifest_fails(self):
        self.dest.mkdir(parents=True)
        result, output = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no manifest", output)

    def test_a_remote_directory_receives_the_copy_manifest_and_uploads(self):
        offsite = self.dir / "offsite"
        self.env["STARFIELD_BACKUP_REMOTE"] = str(offsite)
        output = self.backup()
        self.assertIn("copied to", output)
        self.assertEqual(len(list(offsite.glob("starfield-*.sqlite3"))), 1)
        self.assertEqual(len(list(offsite.glob("starfield-*.manifest"))), 1)
        snapshot = next(offsite.glob("files-*"))
        self.assertTrue((snapshot / "f-0123456789abcdef").is_file())


if __name__ == "__main__":
    unittest.main()
