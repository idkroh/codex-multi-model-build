import tempfile
import unittest
from pathlib import Path
import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.errors import MMBError
from mmb.repository import integrate, prepare_isolated_repository, validate_agent_changes
from mmb.util import run_command


def make_repo():
    root = Path(tempfile.mkdtemp(prefix="mmb-repo-test-"))
    (root / "app.py").write_text("base\n", encoding="utf-8")
    run_command(["git", "init", "-q", str(root)])
    run_command(["git", "-C", str(root), "add", "."])
    run_command(["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@invalid",
                 "commit", "-q", "--no-gpg-sign", "-m", "base"])
    return root


def contract(pattern="app.py"):
    return {
        "task_id": "t", "objective": "change app", "base_state": {},
        "permitted_paths": [pattern], "prohibited_actions": [], "constraints": [],
        "conventions": [], "acceptance_criteria": ["works"], "test_commands": [],
        "protected_change_permissions": [], "expected_response": "executor-result",
    }


class RepositoryTests(unittest.TestCase):
    def test_preserves_dirty_work_and_applies_agent_only_diff(self):
        original = make_repo()
        (original / "app.py").write_text("user-change\n", encoding="utf-8")
        isolated = prepare_isolated_repository(original, "test")
        workspace = Path(isolated["workspace"])
        self.assertEqual((workspace / "app.py").read_text(encoding="utf-8"), "user-change\n")
        (workspace / "app.py").write_text("user-change\nagent-change\n", encoding="utf-8")
        paths, diff = validate_agent_changes(workspace, contract())
        self.assertEqual(paths, ["app.py"])
        self.assertIn("agent-change", diff)
        result = integrate(original, workspace, isolated["source_fingerprint"], contract())
        self.assertTrue(result["applied"])
        self.assertEqual((original / "app.py").read_text(encoding="utf-8"), "user-change\nagent-change\n")

    def test_refuses_stale_source(self):
        original = make_repo()
        isolated = prepare_isolated_repository(original, "stale")
        workspace = Path(isolated["workspace"])
        (workspace / "app.py").write_text("agent\n", encoding="utf-8")
        (original / "app.py").write_text("concurrent-user-edit\n", encoding="utf-8")
        with self.assertRaises(MMBError):
            integrate(original, workspace, isolated["source_fingerprint"], contract())

    def test_refuses_sensitive_untracked_file(self):
        original = make_repo()
        (original / ".env").write_text("TOKEN=secret", encoding="utf-8")
        with self.assertRaises(MMBError):
            prepare_isolated_repository(original, "secret")

    def test_refuses_secret_content_in_tracked_file(self):
        original = make_repo()
        (original / "app.py").write_text("api_key=xai-abcdefghijklmnopqrstuvwxyz123456\n", encoding="utf-8")
        run_command(["git", "-C", str(original), "add", "app.py"])
        run_command(["git", "-C", str(original), "-c", "user.name=test", "-c", "user.email=test@invalid",
                     "commit", "-q", "--no-gpg-sign", "-m", "secret-fixture"])
        with self.assertRaises(MMBError):
            prepare_isolated_repository(original, "tracked-secret")

    def test_refuses_out_of_scope_agent_change(self):
        original = make_repo()
        isolated = prepare_isolated_repository(original, "scope")
        workspace = Path(isolated["workspace"])
        (workspace / "other.py").write_text("x = 1\n", encoding="utf-8")
        with self.assertRaises(MMBError):
            validate_agent_changes(workspace, contract("app.py"))


if __name__ == "__main__":
    unittest.main()
