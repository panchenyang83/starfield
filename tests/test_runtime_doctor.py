"""The runtime doctor answers "is this box patched?" for the runtimes we do not
pin: Python itself, node, PHP, Tomcat, Go, Rust, Java, .NET, LiteLLM.  The
versions come from upstream advisories, so they are facts worth pinning; the
comparison is branch-aware (3.13.16 < 3.13.17) and must not turn a distribution
backport into a false alarm.

The doctor is Python (not bash) on purpose: the rest of this suite runs on a
Windows sandbox with no POSIX shell, so these tests exercise the real logic
instead of grepping a script.
"""
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
DOCTOR = DEPLOY / "runtime-doctor.py"
BASELINES = DEPLOY / "runtime-baselines.tsv"


def load_doctor():
    spec = importlib.util.spec_from_file_location("starfield_runtime_doctor", DOCTOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses 需要能在 sys.modules 里找到自己
    spec.loader.exec_module(module)
    return module


doctor = load_doctor()
ROWS = doctor.load_baselines(BASELINES)


def detector(version, where="/usr/bin/fake"):
    return lambda: (version, where)


def scratch_directory(name):
    """系统临时目录在沙箱里不可写；夹具放仓库的 .tmp/（git 忽略）。"""
    directory = ROOT / ".tmp" / ("runtime-doctor-" + name)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def run_doctor(*arguments):
    environment = dict(os.environ, PYTHONIOENCODING="utf-8")
    # A pipe is denied to the test runner in this sandbox, so capture through
    # files instead of capture_output (the doctor's own output is unchanged).
    argv = [sys.executable, str(DOCTOR)] + list(arguments)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        completed = subprocess.run(argv, cwd=str(ROOT), stdout=out, stderr=err,
                                   timeout=120, env=environment)
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(
            completed.args, completed.returncode,
            out.read().decode("utf-8", "replace"),
            err.read().decode("utf-8", "replace"))


class BaselineTableTests(unittest.TestCase):
    def test_the_october_baselines_are_the_upstream_fixed_versions(self):
        expected = {
            ("python", "3.10"): "3.10.22",
            ("python", "3.11"): "3.11.17",
            ("python", "3.12"): "3.12.15",
            ("python", "3.13"): "3.13.17",
            ("python", "3.14"): "3.14.9",
            ("python", "3.15"): "3.15.1",
            ("django", "5.2"): "5.2.18",
            ("django", "6.0"): "6.0.9",
            ("django", "6.1"): "6.1.2",
            ("node", "22"): "22.23.4",
            ("node", "24"): "24.22.1",
            ("node", "26"): "26.12.1",
            ("php", "8.2"): "8.2.35",
            ("php", "8.3"): "8.3.36",
            ("php", "8.4"): "8.4.27",
            ("php", "8.5"): "8.5.12",
            ("tomcat", "9.0"): "9.0.123",
            ("tomcat", "10.1"): "10.1.61",
            ("tomcat", "11.0"): "11.0.27",
            ("go", "1.26"): "1.26.9",
            ("go", "1.27"): "1.27.2",
            ("rustup", "any"): "1.29.2",
            ("litellm", "any"): "1.83.10",
            ("nginx", "1.30"): "1.30.6",
            ("nginx", "1.31"): "1.31.7",
        }
        for key, minimum in expected.items():
            self.assertIn(key, ROWS, key)
            self.assertEqual(ROWS[key].minimum, minimum, key)

    def test_every_runtime_the_doctor_probes_has_a_baseline(self):
        products = {product for (product, _branch) in ROWS}
        self.assertEqual(
            products,
            {
                "python",
                "django",
                "pip",
                "node",
                "php",
                "tomcat",
                "java",
                "go",
                "rustup",
                "cargo",
                "dotnet",
                "litellm",
                "nginx",
            },
        )

    def test_java_dotnet_and_cargo_are_manual_because_backports_differ(self):
        for product in ("java", "dotnet", "cargo"):
            self.assertEqual(ROWS[(product, "any")].minimum, "manual", product)

    def test_the_advisory_ids_survive_in_the_table(self):
        self.assertIn("CVE-2026-77050", ROWS[("django", "5.2")].cves)
        self.assertIn("CVE-2026-109618", ROWS[("php", "8.4")].cves)
        self.assertIn("CVE-2026-111497", ROWS[("node", "24")].cves)
        self.assertIn("CVE-2026-101296", ROWS[("tomcat", "11.0")].cves)
        self.assertIn("CVE-2026-97629", ROWS[("nginx", "1.31")].cves)
        self.assertIn("CVE-2026-42208", ROWS[("litellm", "any")].cves)
        self.assertIn("CVE-2026-78659", ROWS[("go", "1.27")].cves)
        self.assertIn("CVE-2026-111943", ROWS[("rustup", "any")].cves)
        self.assertIn("CVE-2026-5222", ROWS[("cargo", "any")].cves)

    def test_the_role_column_says_how_the_project_uses_each_runtime(self):
        expected = {
            "python": "used",
            "django": "used",
            "nginx": "used",
            "pip": "dev",
            "node": "dev",
            "php": "unused",
            "tomcat": "unused",
            "java": "unused",
            "go": "unused",
            "rustup": "unused",
            "cargo": "unused",
            "dotnet": "unused",
            "litellm": "unused",
        }
        for (product, _branch), baseline in ROWS.items():
            self.assertEqual(baseline.role, expected[product], product)

    def test_an_unknown_role_is_rejected(self):
        directory = scratch_directory("role")
        try:
            path = directory / "baselines.tsv"
            path.write_text(
                "python\t3.13\t3.13.17\t\twhy\tproduction\n", encoding="utf-8"
            )
            with self.assertRaises(ValueError) as caught:
                doctor.load_baselines(path)
            self.assertIn("未知的 role", str(caught.exception))
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def test_duplicate_rows_are_rejected(self):
        directory = scratch_directory("duplicate")
        try:
            path = directory / "baselines.tsv"
            path.write_text(
                "python\t3.13\t3.13.17\t\tfirst\tused\n"
                "python\t3.13\t3.13.18\t\tsecond\tused\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                doctor.load_baselines(path)
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def test_a_row_needs_six_tab_separated_columns(self):
        directory = scratch_directory("columns")
        try:
            path = directory / "baselines.tsv"
            path.write_text("python 3.13 3.13.17\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                doctor.load_baselines(path)
        finally:
            shutil.rmtree(directory, ignore_errors=True)


class VersionTests(unittest.TestCase):
    def test_branch_of_uses_the_upstream_branching(self):
        self.assertEqual(doctor.branch_of("python", "3.13.16"), "3.13")
        self.assertEqual(doctor.branch_of("django", "5.2.7"), "5.2")
        self.assertEqual(doctor.branch_of("node", "24.22.1"), "24")
        self.assertEqual(doctor.branch_of("php", "8.4.26"), "8.4")
        self.assertEqual(doctor.branch_of("tomcat", "10.1.60"), "10.1")
        self.assertEqual(doctor.branch_of("go", "1.27.1"), "1.27")
        self.assertEqual(doctor.branch_of("nginx", "1.31.3"), "1.31")
        self.assertEqual(doctor.branch_of("rustup", "1.29.1"), "any")
        self.assertEqual(doctor.branch_of("python", None), "any")

    def test_version_ge_is_numeric_not_lexicographic(self):
        self.assertTrue(doctor.version_ge("5.2.18", "5.2.9"))
        self.assertTrue(doctor.version_ge("3.13.17", "3.13.17"))
        self.assertFalse(doctor.version_ge("3.13.16", "3.13.17"))
        self.assertFalse(doctor.version_ge("10.0.13", "10.1.0"))
        self.assertTrue(doctor.version_ge("11.0.27", "11.0.26"))
        self.assertFalse(doctor.version_ge("1.31.0", "1.31.7"))


class JudgeTests(unittest.TestCase):
    def judge(self, product, version, mode="report"):
        results = doctor.inspect(ROWS, {product: detector(version)}, mode=mode)
        self.assertEqual(len(results), 1)
        return results[0]

    def test_a_patched_version_passes(self):
        self.assertEqual(self.judge("django", "5.2.18").status, "PASS")
        self.assertEqual(self.judge("node", "24.22.1").status, "PASS")

    def test_an_older_patch_warns_by_default_and_carries_the_cves(self):
        result = self.judge("django", "5.2.7")
        self.assertEqual(result.status, "WARN")
        self.assertIn("CVE-2026-77050", result.cves)
        self.assertEqual(doctor.exit_code([result]), 1)

    def test_strict_turns_the_warning_into_a_failure(self):
        result = self.judge("django", "5.2.7", mode="strict")
        self.assertEqual(result.status, "FAIL")
        self.assertEqual(doctor.exit_code([result]), 2)

    def test_patched_declares_a_distribution_backport(self):
        result = self.judge("node", "24.22.0", mode="patched")
        self.assertEqual(result.status, "PASS")

    def test_an_unknown_branch_warns_instead_of_passing(self):
        result = self.judge("python", "3.9.18")
        self.assertEqual(result.status, "WARN")
        self.assertIn("基线表里没有 python/3.9", result.note)

    def test_manual_baselines_are_for_humans_and_do_not_fail_the_run(self):
        # judge() 只回答“版本够不够”；manual 基线的语义是人工核对。
        baseline = ROWS[("java", "any")]
        self.assertEqual(doctor.judge("21.0.5", baseline, "report"), "CHECK")
        self.assertEqual(doctor.judge("21.0.5", baseline, "strict"), "CHECK")
        # 但 Java 在本项目里 role=unused，所以整份体检里它只算 NOTE。
        result = self.judge("java", "21.0.5")
        self.assertEqual(result.status, "NOTE")
        self.assertEqual(result.minimum, "manual")
        self.assertEqual(doctor.exit_code([result]), 0)

    def test_an_absent_runtime_is_skipped(self):
        result = self.judge("php", None)
        self.assertEqual(result.status, "SKIP")
        self.assertEqual(result.note, "未安装或读不到版本")
        self.assertEqual(doctor.exit_code([result]), 0)

    def test_a_runtime_the_project_does_not_use_is_only_a_note(self):
        # 机器上装着旧 PHP 不是本项目的问题：严格模式下也只是 NOTE。
        result = self.judge("php", "8.1.2", mode="strict")
        self.assertEqual(result.status, "NOTE")
        self.assertEqual(result.role, "unused")
        self.assertIn("本项目未使用", result.note)
        self.assertEqual(doctor.exit_code([result]), 0)
        # 连 manual 基线也不该因为“未使用”变成 CHECK。
        manual = self.judge("java", "17.0.2", mode="strict")
        self.assertEqual(manual.status, "NOTE")

    def test_a_development_tool_still_has_to_be_patched(self):
        # node 只用于 CI，但它确实跑我们的测试，所以旧版本在严格模式下要失败。
        result = self.judge("node", "22.22.0", mode="strict")
        self.assertEqual(result.role, "dev")
        self.assertEqual(result.status, "FAIL")

    def test_missing_python_is_a_warning_because_the_project_needs_it(self):
        result = self.judge("python", None)
        self.assertEqual(result.status, "WARN")
        self.assertIn("本项目必需", result.note)

    def test_the_summary_counts_every_status(self):
        results = doctor.inspect(
            ROWS,
            {
                "python": detector("3.13.17"),
                "django": detector("5.2.7"),
                "php": detector(None),
                "java": detector("21.0.5"),
            },
        )
        summary = doctor.summarize(results)
        self.assertEqual(summary["pass"], 1)
        self.assertEqual(summary["warn"], 1)
        self.assertEqual(summary["skip"], 1)
        # java 是本项目不使用的运行时：装了就只计数为 note，不参与判断。
        self.assertEqual(summary["check"], 0)
        self.assertEqual(summary["fail"], 0)
        self.assertEqual(summary["note"], 1)
        self.assertEqual(doctor.exit_code(results), 1)

    def test_a_detector_that_raises_does_not_break_the_run(self):
        def broken():
            raise OSError("cannot exec")

        results = doctor.inspect(ROWS, {"php": broken})
        self.assertEqual(results[0].status, "SKIP")
        self.assertIn("探测出错", results[0].where)


class ReportTests(unittest.TestCase):
    def render(self, results, mode="report"):
        buffer = io.StringIO()
        doctor.render(results, mode, BASELINES, stream=buffer)
        return buffer.getvalue()

    def test_the_report_shows_the_cves_and_a_summary(self):
        results = doctor.inspect(ROWS, {"django": detector("5.2.7"), "php": detector(None)})
        body = self.render(results)
        self.assertIn("CVE-2026-77050", body)
        self.assertIn(
            "SUMMARY: 0 pass / 1 warn / 0 fail / 0 check / 0 note / 1 skip", body
        )

    def test_the_report_says_which_runtimes_the_project_uses(self):
        results = doctor.inspect(
            ROWS,
            {
                "python": detector("3.13.17"),
                "django": detector("5.2.18"),
                "pip": detector("26.2.2"),
                "php": detector("8.1.2"),
            },
        )
        body = self.render(results)
        self.assertIn("本项目使用: python、django", body)
        self.assertIn("开发/CI 工具: pip", body)
        self.assertIn("未使用（仅供参考，不参与退出码）: php", body)
        # php 装了也只有一个版本行，不会被当成项目的告警。
        self.assertNotIn("php       -           WARN", body)

    def test_json_is_machine_readable(self):
        completed = run_doctor("--json")
        self.assertIn(completed.returncode, (0, 1), completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["mode"], "report")
        self.assertEqual(
            set(payload["summary"]), {"pass", "warn", "fail", "check", "skip", "note"}
        )
        self.assertEqual(payload["exit"], completed.returncode)
        products = [row["product"] for row in payload["rows"]]
        self.assertEqual(products, list(doctor.ORDER))
        self.assertTrue(all(set(row) == {
            "product", "branch", "version", "minimum", "status", "cves", "note",
            "role", "where"
        } for row in payload["rows"]))

    def test_help_lists_the_modes(self):
        completed = run_doctor("--help")
        self.assertEqual(completed.returncode, 0)
        self.assertIn("--strict", completed.stdout)
        self.assertIn("--patched", completed.stdout)
        self.assertIn("--json", completed.stdout)

    def test_a_broken_baseline_table_fails_loudly(self):
        directory = scratch_directory("broken")
        try:
            path = directory / "baselines.tsv"
            path.write_text("python 3.13 3.13.17\n", encoding="utf-8")
            completed = run_doctor("--baselines", str(path))
            self.assertEqual(completed.returncode, 2)
            self.assertIn("读不到基线表", completed.stderr)
        finally:
            shutil.rmtree(directory, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
