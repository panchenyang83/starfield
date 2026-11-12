"""The on-host self-check and the operator playbook are part of the release.

deploy/verify_deployment.sh is what an operator runs on the box after a
deploy; deploy/RUNBOOK.md is what they read when a check is red.  Both are
asserted statically here: this suite runs on a machine with no systemd, no
nginx and no starfield database, so it can only pin the contract.

The self-check must stay read-only.  A verification command that restarts a
unit or writes a file is worse than no verification: it turns "does this box
still match the RUNBOOK" into another change to audit.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
VERIFY = DEPLOY / "verify_deployment.sh"
RUNBOOK = DEPLOY / "RUNBOOK.md"


def text(path):
    return path.read_text(encoding="utf-8")


class VerifyDeploymentScriptTests(unittest.TestCase):
    """Pin the read-only contract of deploy/verify_deployment.sh."""

    def test_the_script_is_posix_sh_with_fail_fast(self):
        body = text(VERIFY)
        self.assertTrue(body.startswith("#!/bin/sh\n"), "missing #!/bin/sh")
        self.assertIn("set -eu", body)

    def test_the_script_never_changes_the_host(self):
        lowered = text(VERIFY).lower()
        # Nothing here may restart/stop a unit, delete a file or send a write
        # request.  "systemctl enable" appears only in FAIL remediation text.
        for forbidden in (
            "restart",
            "rm -rf",
            "rm -f",
            "systemctl start",
            "systemctl stop",
            "curl -x post",
            "--data",
            "mkdir",
            "tee ",
        ):
            self.assertNotIn(forbidden, lowered, forbidden)

    def test_the_script_checks_every_layer_the_runbook_names(self):
        body = text(VERIFY)
        for needle in (
            "starfield-django",
            "redis-starfield",
            "starfield-backup.timer",
            "starfield-maintain.timer",
            "/api/health",
            "/api/readyz",
            "showmigrations",
            "--plan",
            "backup.sh",
            "--verify",
            "nginx -t",
            "nginx -T",
            "limit_req_zone",
            "/tools",
            "journald",
            "PASS",
            "WARN",
            "FAIL",
            "exit 1",
        ):
            self.assertIn(needle, body, needle)

    def test_the_script_honours_the_documented_overrides(self):
        body = text(VERIFY)
        for name in (
            "STARFIELD_PREFIX",
            "STARFIELD_DATABASE",
            "STARFIELD_BACKUP_DIR",
            "STARFIELD_PORT",
        ):
            self.assertIn(name, body, name)
        self.assertIn("STARFIELD_PREFIX:-/opt/starfield", body)
        self.assertIn("STARFIELD_PORT:-8091", body)

    def test_the_summary_counts_and_only_fail_sets_the_exit_status(self):
        body = text(VERIFY)
        for counter in ("PASSED", "WARNED", "FAILED"):
            self.assertIn(counter + "=0", body)
        self.assertIn("PASS %d / WARN %d / FAIL %d", body)
        self.assertIn('if [ "$FAILED" -gt 0 ]; then', body)

    def test_a_503_readyz_is_a_warning_not_a_failure(self):
        body = text(VERIFY)
        self.assertIn("503)", body)
        # The 503 arm of the readyz case must call warn(), never fail().
        arm = body.split("503)", 1)[1].split(";;", 1)[0]
        self.assertIn("warn", arm)
        self.assertNotIn("fail", arm)

    def test_a_stale_backup_is_a_warning_but_a_missing_one_is_a_failure(self):
        body = text(VERIFY)
        self.assertIn("BACKUP_MAX_AGE_HOURS", body)
        self.assertIn('warn "backup/newest"', body)
        self.assertIn('fail "backup/newest"', body)

    def test_the_script_parses_as_shell(self):
        if shutil.which("bash") is None:
            self.skipTest("no bash to syntax-check the script")
        # Mirrors tests/test_deploy_unit.py: the sandbox can block spawning the
        # shell itself; that is an environment limit, not a broken script.
        try:
            probe = subprocess.run(["bash", "-n", str(VERIFY)],
                                   stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=60)
        except (PermissionError, OSError) as error:
            self.skipTest("cannot spawn bash here: %s" % (error,))
        if probe.returncode not in (0, 2):
            self.skipTest("bash is not usable here")
        # A pipe is blocked in this sandbox, so collect the message in a
        # temporary file instead of stderr=PIPE.
        with tempfile.TemporaryFile() as errors:
            try:
                result = subprocess.run(["bash", "-n", str(VERIFY)],
                                        stdout=subprocess.DEVNULL,
                                        stderr=errors, timeout=60)
            except (PermissionError, OSError) as error:
                self.skipTest("cannot spawn bash here: %s" % (error,))
            errors.seek(0)
            message = errors.read().decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, message)


class RunbookTokenAndSuspensionTests(unittest.TestCase):
    """The RUNBOOK is the only explanation of the two new operator verbs."""

    def test_the_runbook_documents_token_lifecycle(self):
        body = text(RUNBOOK)
        for needle in (
            "## 12. 令牌",
            "issue_token",
            "--scopes",
            "revoke_token",
            "--username",
            "moderation_events",
            "code=token",
            "api_tokens",
        ):
            self.assertIn(needle, body, needle)

    def test_the_runbook_documents_suspension_semantics(self):
        body = text(RUNBOOK)
        for needle in (
            "## 13. 停用账号",
            "suspend_account",
            "--reinstate",
            "code=suspended",
            "primary_user_id",
            "只拦写",
        ):
            self.assertIn(needle, body, needle)

    def test_the_runbook_documents_the_on_host_checklist(self):
        body = text(RUNBOOK)
        for needle in (
            "## 14. 上机验证清单",
            "deploy/verify_deployment.sh",
            "STARFIELD_DATABASE",
            "STARFIELD_BACKUP_DIR",
            "STARFIELD_PORT",
            "backup.sh --verify",
            "integrity_check",
            "sqlite3",
            "exit=",
        ):
            self.assertIn(needle, body, needle)

    def test_the_new_sections_are_appended_after_the_existing_ones(self):
        body = text(RUNBOOK)
        for earlier in ("## 0. 服务地图", "## 4. 备份、验证、恢复", "## 11. 发布顺序与已知边界"):
            self.assertIn(earlier, body, earlier)
        self.assertGreater(body.index("## 12. 令牌"), body.index("## 11. 发布顺序与已知边界"))
        self.assertGreater(body.index("## 14. 上机验证清单"), body.index("## 13. 停用账号"))


if __name__ == "__main__":
    unittest.main()
