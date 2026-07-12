import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.cli import cmd_executor, cmd_review
from mmb.config import load_config
from mmb.errors import EXIT_BLOCKED, EXIT_PROVIDER, MMBError
from mmb.state import RunState
from mmb.util import CommandResult, run_command


def executor_value(status="completed"):
    return {
        "task_id": "fixture",
        "status": status,
        "summary": "fixture result",
        "changed_files": [],
        "tests": [],
        "risks": [],
        "unresolved_issues": [],
    }


class ExecutorRecoveryTests(unittest.TestCase):
    def make_run(self):
        repository = Path(tempfile.mkdtemp(prefix="mmb-executor-repo-"))
        (repository / "base.txt").write_text("base\n", encoding="utf-8")
        run_command(["git", "init", "-q", str(repository)])
        run_command(["git", "-C", str(repository), "add", "."])
        run_command([
            "git", "-C", str(repository), "-c", "user.name=test",
            "-c", "user.email=test@invalid", "commit", "-q", "--no-gpg-sign", "-m", "base",
        ])
        commit = run_command(["git", "-C", str(repository), "rev-parse", "HEAD"]).stdout.strip()
        state = RunState.create(Path(tempfile.mkdtemp(prefix="mmb-executor-runs-")), "full", repository, {"request": "fixture"})
        state.update(workspace=str(repository), base_commit=commit, source_fingerprint="fixture")
        contract = {
            "task_id": "fixture",
            "objective": "Create output.txt",
            "base_state": {"commit": commit},
            "relevant_context": [],
            "permitted_paths": ["output.txt"],
            "prohibited_actions": [],
            "constraints": [],
            "conventions": [],
            "acceptance_criteria": ["output exists"],
            "test_commands": [["python3", "-m", "unittest"]],
            "protected_change_permissions": [],
            "expected_response": "executor-result",
        }
        contract_path = repository / ".git" / "contract.json"
        contract_path.write_text(json.dumps(contract), encoding="utf-8")
        args = SimpleNamespace(run=str(state.run_dir), contract=str(contract_path), phase="implementation")
        return repository, state, args

    def test_provider_failure_does_not_consume_semantic_pass_and_retry_can_succeed(self):
        repository, state, args = self.make_run()
        config = load_config()

        class Adapter:
            calls = 0

            def invoke(self, contract, workspace, run_dir):
                self.calls += 1
                if self.calls == 1:
                    raise MMBError("MMB_GROK_CANCELLED", "provider", "cancelled", exit_code=EXIT_PROVIDER)
                (Path(workspace) / "output.txt").write_text("done\n", encoding="utf-8")
                return executor_value(), CommandResult([], 0, "", "", 0.01)

        adapter = Adapter()
        with patch("mmb.cli.provider", return_value=adapter):
            with self.assertRaises(MMBError):
                cmd_executor(args, config)
            after_failure = state.data["counters"]
            self.assertEqual(after_failure["implementation"], 0)
            self.assertEqual(after_failure["implementation_provider_attempts"], 1)
            self.assertEqual(cmd_executor(args, config), 0)

        after_success = state.data["counters"]
        self.assertEqual(after_success["implementation"], 1)
        self.assertEqual(after_success["implementation_provider_attempts"], 0)
        self.assertEqual((repository / "output.txt").read_text(encoding="utf-8"), "done\n")

    def test_partial_result_blocks_review(self):
        _repository, state, args = self.make_run()
        config = load_config()

        class Adapter:
            def invoke(self, contract, workspace, run_dir):
                return executor_value(status="partial"), CommandResult([], 0, "", "", 0.01)

        with patch("mmb.cli.provider", return_value=Adapter()):
            self.assertEqual(cmd_executor(args, config), EXIT_BLOCKED)
        self.assertEqual(state.data["status"], "partial")

        review_args = SimpleNamespace(run=str(state.run_dir), request_file=None, type="general")
        with self.assertRaises(MMBError) as raised:
            cmd_review(review_args, config)
        self.assertEqual(raised.exception.code, "MMB_EXECUTOR_INCOMPLETE")
        self.assertEqual(state.data["counters"]["review"], 0)


if __name__ == "__main__":
    unittest.main()
