import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIT = ROOT / "deploy" / "starfield-django.service"


class DeployUnitTests(unittest.TestCase):
    """The unit is the only description of how production starts the API."""

    def test_unit_starts_the_production_runner_on_the_nginx_port(self):
        text = UNIT.read_text(encoding="utf-8")
        start = [line for line in text.splitlines() if line.startswith("ExecStart=")]
        self.assertEqual(len(start), 1)
        self.assertIn("/starfield/serve.py", start[0])
        self.assertIn("--host 127.0.0.1", start[0])
        self.assertIn("--port 8091", start[0])
        self.assertIn("--origin https://star.wmmath.xin", start[0])
        # --dev would drop Secure cookies and the HTTPS origin requirement.
        self.assertNotIn("--dev", start[0])

    def test_unit_adopts_the_legacy_database_before_starting(self):
        text = UNIT.read_text(encoding="utf-8")
        pre = [line for line in text.splitlines() if line.startswith("ExecStartPre=")]
        self.assertTrue(any("test -x" in line for line in pre), pre)
        self.assertTrue(any("--fake-initial" in line for line in pre), pre)
        self.assertTrue(any("verify_legacy_schema" in line for line in pre), pre)
        # verify_legacy_schema needs the nine tables, so the fake adopt runs first.
        self.assertLess(text.index("--fake-initial"), text.index("verify_legacy_schema"))

    def test_unit_keeps_the_hardening_settings(self):
        text = UNIT.read_text(encoding="utf-8")
        for setting in ["NoNewPrivileges=true", "ProtectSystem=strict",
                        "ProtectHome=true", "PrivateTmp=true",
                        "ReadWritePaths=/var/lib/starfield", "UMask=0077",
                        "Restart=on-failure", "StartLimitBurst=3"]:
            self.assertIn(setting, text, setting)


if __name__ == "__main__":
    unittest.main()
