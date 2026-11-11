import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/generate_config.py"


class GenerateConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.config = self.root / "config.ini"
        self.config.write_text((ROOT / "tests/config.test.ini").read_text())
        self.output = self.root / "generated/config.hpp"

    def run_generator(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--config", str(self.config),
             "--output", str(self.output)],
            capture_output=True, text=True,
        )

    def test_unchanged_output_and_manual_edit(self):
        self.assertEqual(self.run_generator().returncode, 0)
        original = self.output.read_bytes()
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        old_time = 1_000_000_000
        os.utime(self.output, ns=(old_time, old_time))
        unchanged = self.run_generator()
        self.assertEqual(unchanged.returncode, 0)
        self.assertEqual(self.output.stat().st_mtime_ns, old_time)
        self.assertNotIn("WARNING", unchanged.stderr)

        self.output.write_text("manual edit")
        edited = self.run_generator()
        self.assertEqual(edited.returncode, 0)
        self.assertIn("WARNING", edited.stderr)
        self.assertEqual(self.output.read_bytes(), original)

    def test_input_change_and_manual_edit_are_distinguished(self):
        self.assertEqual(self.run_generator().returncode, 0)
        self.config.write_text(self.config.read_text().replace("YOUR_GATEWAY_ID", "new-gateway"))
        changed = self.run_generator()
        self.assertEqual(changed.returncode, 0)
        self.assertNotIn("WARNING", changed.stderr)
        self.assertIn('gateway_id = "new-gateway"', self.output.read_text())

        self.output.write_text("manual edit")
        self.config.write_text(self.config.read_text().replace("new-gateway", "other-gateway"))
        changed = self.run_generator()
        self.assertIn("WARNING", changed.stderr)
        self.assertIn('gateway_id = "other-gateway"', self.output.read_text())

    def test_invalid_input_keeps_existing_output_and_hides_value(self):
        self.assertEqual(self.run_generator().returncode, 0)
        original = self.output.read_bytes()
        self.config.write_text(self.config.read_text().replace("YOUR_GATEWAY_ID", "secret/invalid"))
        failed = self.run_generator()
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("secret/invalid", failed.stderr)
        self.assertEqual(self.output.read_bytes(), original)

    def test_mqtt_enabled_by_default_and_can_be_disabled(self):
        self.assertNotIn("mqtt_enabled", self.config.read_text())
        self.assertEqual(self.run_generator().returncode, 0)
        self.assertIn("mqtt_enabled = true;", self.output.read_text())

        self.config.write_text(self.config.read_text().replace(
            "[broker]\n", "[broker]\nmqtt_enabled = false\n").replace(
            "password = test-password\n", "password =\n", 1))
        self.assertEqual(self.run_generator().returncode, 0)
        self.assertIn("mqtt_enabled = false;", self.output.read_text())

    def test_enabled_mqtt_requires_credentials(self):
        for field in ("username = YOUR_MQTT_USERNAME", "password = test-password"):
            with self.subTest(field=field):
                original = self.config.read_text()
                self.config.write_text(original.replace(field, field.split(" =")[0] + " ="))
                result = self.run_generator()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Enabled MQTT requires credentials", result.stderr)
                self.config.write_text(original)


if __name__ == "__main__":
    unittest.main()
