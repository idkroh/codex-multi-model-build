import json
import tempfile
import unittest
from pathlib import Path

import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.config import load_config
from mmb.errors import MMBError
from mmb.schema import parse_structured_output, validate
from mmb.security import (is_sensitive_path, redact, require_secret_free,
                          minimal_environment, validate_argv,
                          validate_changed_paths)
from mmb.providers.claude_cli import ClaudeCLIAdapter


class SecurityAndSchemaTests(unittest.TestCase):
    def test_redacts_tokens_and_assignments(self):
        value = redact("api_key=xai-abcdefghijklmnopqrstuv Authorization: Bearer abcdefghijklmnop")
        self.assertNotIn("abcdefghijkl", value)
        self.assertIn("<redacted", value)

    def test_detects_sensitive_paths_and_secret_content(self):
        self.assertTrue(is_sensitive_path("services/.env.production"))
        self.assertTrue(is_sensitive_path("keys/server.pem"))
        with self.assertRaises(MMBError):
            require_secret_free("password=supersecretvalue123", "fixture")

    def test_scope_and_protected_permissions(self):
        validate_changed_paths(["src/app.py"], ["src/**"], [])
        with self.assertRaises(MMBError):
            validate_changed_paths(["tests/test_app.py"], ["src/**"], [])
        with self.assertRaises(MMBError):
            validate_changed_paths(["package-lock.json"], ["**"], [])
        validate_changed_paths(["package-lock.json"], ["**"], ["dependencies"])

    def test_denies_destructive_command(self):
        config = load_config()
        with self.assertRaises(MMBError):
            validate_argv(["rm", "-rf", "."], config)
        with self.assertRaises(MMBError):
            validate_argv(["git", "push"], config)
        self.assertEqual(validate_argv(["python3", "-m", "unittest"], config)[0], "python3")

    def test_minimal_environment_prevents_python_bytecode_artifacts(self):
        self.assertEqual(minimal_environment()["PYTHONDONTWRITEBYTECODE"], "1")

    def test_schema_validation_and_wrapped_fallback(self):
        value = {
            "task_id": "t1", "status": "completed", "summary": "done",
            "changed_files": ["a.py"], "tests": [], "risks": [], "unresolved_issues": []
        }
        validate(value, "executor-result")
        wrapped = json.dumps({"type": "result", "structured_output": value})
        self.assertEqual(parse_structured_output(wrapped, "executor-result"), value)
        grok_wrapped = json.dumps({"text": json.dumps(value), "structuredOutput": value, "stopReason": "EndTurn"})
        self.assertEqual(parse_structured_output(grok_wrapped, "executor-result"), value)
        with self.assertRaises(MMBError):
            validate({"task_id": "missing-fields"}, "executor-result")

    def test_rejects_ambiguous_structured_output(self):
        one = {"task_id": "a", "status": "completed", "summary": "a", "changed_files": [], "tests": [], "risks": [], "unresolved_issues": []}
        two = dict(one, task_id="b")
        with self.assertRaises(MMBError):
            parse_structured_output(json.dumps(one) + "\n" + json.dumps(two), "executor-result")

    def test_normalizes_categorized_claude_fallback(self):
        legacy = {
            "review_id": "review-1",
            "findings": {"confirmed_defects": [], "likely_risks": [], "optional_improvements": [
                {"id": "opt-1", "location": "a.py:1", "description": "Add another test.", "severity": "optional"}
            ], "style_preferences": []},
            "assessment": {"summary": "No defects", "evidence_basis": "Supplied diff"}
        }
        wrapper = json.dumps({"result": "```json\n{}\n```".format(json.dumps(legacy))})
        normalized = ClaudeCLIAdapter._normalize_review_output(wrapper, "review-1")
        self.assertEqual(normalized["summary"], "No defects")
        self.assertEqual(normalized["findings"][0]["classification"], "optional_improvement")
        self.assertEqual(normalized["findings"][0]["severity"], "low")
        self.assertFalse(normalized["findings"][0]["blocks_completion"])

    def test_normalizes_top_level_blocking_claude_fallback(self):
        legacy = {
            "review_id": "review-2", "summary": "No diff",
            "confirmed_defects": [{"id": "CD-1", "title": "Fix missing", "detail": "The diff is empty.", "evidence": "Empty diff", "severity": "blocker"}],
            "likely_risks": [], "optional_improvements": [], "style_preferences": []
        }
        wrapper = json.dumps({"result": "```json\n{}\n```".format(json.dumps(legacy))})
        normalized = ClaudeCLIAdapter._normalize_review_output(wrapper, "review-2")
        self.assertEqual(normalized["findings"][0]["severity"], "high")
        self.assertTrue(normalized["findings"][0]["blocks_completion"])
        self.assertEqual(normalized["findings"][0]["explanation"], "The diff is empty.")


if __name__ == "__main__":
    unittest.main()
