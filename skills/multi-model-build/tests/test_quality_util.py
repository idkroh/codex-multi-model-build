import json
import tempfile
import unittest
from pathlib import Path
import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.config import load_config
from mmb.quality import discover, run_gates
from mmb.util import run_command


class QualityAndUtilityTests(unittest.TestCase):
    def test_discovers_node_and_python_gates(self):
        root = Path(tempfile.mkdtemp(prefix="mmb-quality-"))
        (root / "package.json").write_text(json.dumps({"scripts": {"test": "node test.js", "lint": "eslint ."}}), encoding="utf-8")
        (root / "pyproject.toml").write_text("[build-system]\n", encoding="utf-8")
        commands = [item["argv"] for item in discover(root)]
        self.assertIn(["npm", "test"], commands)
        self.assertIn(["npm", "run", "lint"], commands)
        self.assertIn(["python3", "-m", "unittest", "discover"], commands)

    def test_runs_and_classifies_gates(self):
        config = load_config()
        root = Path(tempfile.mkdtemp(prefix="mmb-gate-run-"))
        passed = run_gates(root, [[sys.executable, "-c", "print('ok')"]], config)
        self.assertEqual(passed["overall_status"], "passed")
        failed = run_gates(root, [[sys.executable, "-c", "raise SystemExit(1)"]], config)
        self.assertEqual(failed["overall_status"], "failed")

    def test_records_skipped_and_credential_gates(self):
        config = load_config()
        root = Path(tempfile.mkdtemp(prefix="mmb-gate-skip-"))
        results = run_gates(root, [
            {"gate_id": "e2e", "argv": ["npm", "run", "e2e"], "skip_reason": "Service is intentionally offline."},
            {"gate_id": "cloud", "argv": ["python3", "cloud_test.py"], "requires_external_credentials": True,
             "credential_reason": "Cloud test credentials are unavailable."}
        ], config)
        self.assertEqual(results["overall_status"], "incomplete")
        self.assertEqual([item["status"] for item in results["results"]], ["skipped", "external_credentials_required"])

    def test_timeout_and_output_truncation(self):
        timeout = run_command([sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.05)
        self.assertTrue(timeout.timed_out)
        large = run_command([sys.executable, "-c", "print('x' * 10000)"], max_output_bytes=100)
        self.assertTrue(large.truncated)
        self.assertIn("output truncated", large.stdout)


if __name__ == "__main__":
    unittest.main()
