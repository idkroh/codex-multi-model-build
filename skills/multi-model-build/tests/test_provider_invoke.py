import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.config import load_config
from mmb.errors import MMBError
from mmb.providers.grok_cli import GrokCLIAdapter
from mmb.util import CommandResult


def command_result(stdout="", stderr="", exit_code=0):
    return CommandResult([], exit_code, stdout, stderr, 0.01)


def executor_value(status="completed"):
    return {
        "task_id": "fixture",
        "status": status,
        "summary": "done",
        "changed_files": [],
        "tests": [],
        "risks": [],
        "unresolved_issues": [],
    }


class GrokInvokeTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config()
        self.config["providers"]["grok"]["executable"] = "/fake/grok"
        self.workspace = Path(tempfile.mkdtemp(prefix="mmb-grok-workspace-"))
        (self.workspace / ".git").mkdir()
        self.run_dir = Path(tempfile.mkdtemp(prefix="mmb-grok-run-"))
        self.contract = {
            "task_id": "fixture",
            "objective": "Create one file.",
            "base_state": {"commit": "abc"},
            "relevant_context": [],
            "permitted_paths": ["output.txt", "tests/**"],
            "prohibited_actions": [],
            "constraints": [],
            "conventions": [],
            "acceptance_criteria": ["tests pass"],
            "test_commands": [["npm", "test"]],
            "protected_change_permissions": [],
            "expected_response": "executor-result",
        }

    def test_environment_isolates_git_configuration(self):
        environment = GrokCLIAdapter(self.config).environment()
        self.assertEqual(environment["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertEqual(environment["GIT_CONFIG_NOSYSTEM"], "1")

    @patch.object(GrokCLIAdapter, "probe", return_value={"status": "ready"})
    @patch("mmb.providers.grok_cli.run_command")
    def test_cancelled_wrapper_is_rejected_even_with_valid_fallback(self, mocked_run, _mocked_probe):
        wrapper = {
            "text": json.dumps(executor_value(status="partial")),
            "stopReason": "Cancelled",
            "sessionId": "session-1",
            "requestId": "request-1",
            "structuredOutput": None,
            "structuredOutputError": "model did not produce structured output",
        }
        mocked_run.return_value = command_result(json.dumps(wrapper))
        with self.assertRaises(MMBError) as raised:
            GrokCLIAdapter(self.config).invoke(self.contract, self.workspace, self.run_dir)
        self.assertEqual(raised.exception.code, "MMB_GROK_CANCELLED")
        self.assertIn("Cancelled", (self.run_dir / "grok-output.log").read_text(encoding="utf-8"))

    @patch.object(GrokCLIAdapter, "probe", return_value={"status": "ready"})
    @patch("mmb.providers.grok_cli.run_command")
    def test_prompt_forbids_terminal_discovery_and_keeps_exact_test_rule(self, mocked_run, _mocked_probe):
        captured = {}

        def fake_run(argv, **kwargs):
            prompt_path = Path(argv[argv.index("--prompt-file") + 1])
            captured["prompt"] = prompt_path.read_text(encoding="utf-8")
            captured["argv"] = argv
            wrapper = {"structuredOutput": executor_value(), "stopReason": "EndTurn"}
            return command_result(json.dumps(wrapper))

        mocked_run.side_effect = fake_run
        value, _ = GrokCLIAdapter(self.config).invoke(self.contract, self.workspace, self.run_dir)
        self.assertEqual(value["status"], "completed")
        self.assertIn("Do not use the terminal, shell, or Bash for discovery", captured["prompt"])
        self.assertIn("Never chain commands", captured["prompt"])
        joined = "\n".join(captured["argv"])
        self.assertIn("Bash(npm test)", joined)


if __name__ == "__main__":
    unittest.main()
