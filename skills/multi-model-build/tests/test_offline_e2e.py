import tempfile
import unittest
from pathlib import Path
import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.config import load_config
from mmb.quality import run_gates
from mmb.repository import integrate, prepare_isolated_repository, validate_agent_changes
from mmb.schema import validate
from mmb.state import RunState
from mmb.util import run_command


class OfflineEndToEndTests(unittest.TestCase):
    def test_fake_provider_full_state_machine(self):
        root = Path(tempfile.mkdtemp(prefix="mmb-offline-e2e-source-"))
        (root / "value.py").write_text("VALUE = 1\n", encoding="utf-8")
        (root / "test_value.py").write_text("import unittest\nimport value\nclass T(unittest.TestCase):\n    def test_value(self): self.assertEqual(value.VALUE, 2)\n", encoding="utf-8")
        run_command(["git", "init", "-q", str(root)])
        run_command(["git", "-C", str(root), "add", "."])
        run_command(["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@invalid", "commit", "-q", "--no-gpg-sign", "-m", "base"])
        config = load_config()
        run_root = Path(tempfile.mkdtemp(prefix="mmb-offline-e2e-runs-"))
        state = RunState.create(run_root, "full", root, {"requirement": "Make VALUE equal 2"})
        isolated = prepare_isolated_repository(root, state.data["run_id"])
        state.update(repository=isolated["original"], workspace=isolated["workspace"], base_commit=isolated["base_commit"], source_fingerprint=isolated["source_fingerprint"])
        contract = {
            "task_id": "offline", "objective": "Make VALUE equal 2", "base_state": {"commit": isolated["base_commit"]},
            "relevant_context": [], "permitted_paths": ["value.py"], "prohibited_actions": [], "constraints": [],
            "conventions": [], "acceptance_criteria": ["tests pass"],
            "test_commands": [["python3", "-m", "unittest", "discover"]], "protected_change_permissions": [],
            "expected_response": "executor-result",
        }
        validate(contract, "implementation-contract")
        workspace = Path(isolated["workspace"])
        (workspace / "value.py").write_text("VALUE = 2\n", encoding="utf-8")
        paths, diff = validate_agent_changes(workspace, contract)
        self.assertEqual(paths, ["value.py"])
        gates = run_gates(workspace, contract["test_commands"], config)
        self.assertEqual(gates["overall_status"], "passed")
        review = {"review_id": "r", "summary": "No defects", "findings": []}
        validate(review, "review-response")
        decisions = {"review_id": "r", "authority": "active-codex-session", "decisions": []}
        validate(decisions, "finding-decisions")
        result = integrate(root, workspace, isolated["source_fingerprint"], contract)
        self.assertTrue(result["applied"])
        self.assertEqual((root / "value.py").read_text(encoding="utf-8"), "VALUE = 2\n")


if __name__ == "__main__":
    unittest.main()
