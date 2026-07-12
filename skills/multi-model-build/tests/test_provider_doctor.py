import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.cli import doctor_report
from mmb.config import load_config
from mmb.errors import MMBError
from mmb.providers.claude_cli import ClaudeCLIAdapter
from mmb.providers.grok_cli import GrokCLIAdapter
from mmb.security import provider_environment
from mmb.util import CommandResult


GROK_FLAGS = " ".join([
    "--prompt-file", "--model", "--cwd", "--output-format", "--json-schema", "--max-turns",
    "--sandbox", "--permission-mode", "--no-plan", "--no-subagents", "--no-memory", "--disable-web-search",
])
CLAUDE_FLAGS = " ".join([
    "--model", "--safe-mode", "--tools", "--permission-mode", "--no-session-persistence", "--output-format", "--json-schema",
])


def command_result(stdout="", stderr="", exit_code=0):
    return CommandResult([], exit_code, stdout, stderr, 0.01)


class ProviderDoctorTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config()
        self.config["providers"]["grok"]["executable"] = "/fake/grok"
        self.config["providers"]["claude"]["executable"] = "/fake/claude"
        self.config["providers"]["grok"]["probe_retry_delay_seconds"] = 0
        self.config["providers"]["claude"]["probe_retry_delay_seconds"] = 0

    @patch("mmb.providers.base.run_command")
    def test_grok_login_survives_sandboxed_model_refresh_failure(self, mocked):
        models = "You are logged in with grok.com.\n\nDefault model: grok-build\n\nAvailable models:\n  * grok-build (default)\n"
        network = "Failed to fetch models: dns error\nSettings fetch failed"
        mocked.side_effect = [
            command_result("grok 1.0"), command_result(GROK_FLAGS),
            command_result(models, network), command_result(models, network),
        ]
        with patch.dict(os.environ, {"CODEX_SANDBOX": "seatbelt", "CODEX_SANDBOX_NETWORK_DISABLED": "1"}):
            result = GrokCLIAdapter(self.config).probe()
        self.assertEqual(result["authentication"]["status"], "authenticated")
        self.assertTrue(result["authenticated"])
        self.assertEqual(result["connectivity"]["status"], "unreachable")
        self.assertEqual(result["model_resolution"]["status"], "unknown")
        self.assertEqual(result["status"], "verification_required")
        self.assertTrue(result["requires_unsandboxed_probe"])
        self.assertNotIn("login", result["remediation"].lower())
        self.assertEqual(result["probe_attempts"], 2)

    @patch("mmb.providers.base.run_command")
    def test_grok_ready_when_login_network_and_model_are_confirmed(self, mocked):
        models = "You are logged in with grok.com.\n\nAvailable models:\n  * grok-4.5 (default)\n"
        mocked.side_effect = [command_result("grok 1.0"), command_result(GROK_FLAGS), command_result(models)]
        with patch.dict(os.environ, {"CODEX_SANDBOX": "", "CODEX_SANDBOX_NETWORK_DISABLED": ""}):
            result = GrokCLIAdapter(self.config).probe()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["model_resolution"]["source"], "live")

    @patch("mmb.providers.base.run_command")
    def test_claude_logout_inside_sandbox_requires_external_verification(self, mocked):
        auth = json.dumps({"loggedIn": False, "authMethod": "none"})
        mocked.side_effect = [command_result("Claude 1.0"), command_result(CLAUDE_FLAGS), command_result(auth, exit_code=1)]
        with patch.dict(os.environ, {"CODEX_SANDBOX": "seatbelt", "CODEX_SANDBOX_NETWORK_DISABLED": "1"}):
            result = ClaudeCLIAdapter(self.config).probe()
        self.assertIsNone(result["authenticated"])
        self.assertEqual(result["authentication"]["status"], "unknown")
        self.assertEqual(result["status"], "verification_required")
        self.assertNotIn("auth login", result["remediation"])

    @patch("mmb.providers.base.run_command")
    def test_claude_explicit_logout_outside_sandbox_is_blocking(self, mocked):
        auth = json.dumps({"loggedIn": False, "authMethod": "none"})
        mocked.side_effect = [command_result("Claude 1.0"), command_result(CLAUDE_FLAGS), command_result(auth, exit_code=1)]
        with patch.dict(os.environ, {"CODEX_SANDBOX": "", "CODEX_SANDBOX_NETWORK_DISABLED": ""}):
            result = ClaudeCLIAdapter(self.config).probe()
        self.assertFalse(result["authenticated"])
        self.assertEqual(result["authentication"]["status"], "unauthenticated")
        self.assertEqual(result["status"], "blocked")
        self.assertIn("auth login", result["remediation"])

    @patch("mmb.providers.base.run_command")
    def test_malformed_claude_status_is_unknown_not_logged_out(self, mocked):
        mocked.side_effect = [
            command_result("Claude 1.0"), command_result(CLAUDE_FLAGS),
            command_result("update notice before status"), command_result("still not json"),
        ]
        with patch.dict(os.environ, {"CODEX_SANDBOX": "", "CODEX_SANDBOX_NETWORK_DISABLED": ""}):
            result = ClaudeCLIAdapter(self.config).probe()
        self.assertIsNone(result["authenticated"])
        self.assertEqual(result["authentication"]["status"], "unknown")
        self.assertEqual(result["status"], "verification_required")
        self.assertNotIn("auth login", result["remediation"])
        self.assertEqual(result["probe_attempts"], 2)

    def test_provider_environment_preserves_routing_but_not_unapproved_credentials(self):
        with patch.dict(os.environ, {
            "GROK_HOME": "/tmp/grok-home", "HTTPS_PROXY": "http://proxy.invalid",
            "XAI_API_KEY": "should-not-pass",
        }):
            environment = provider_environment("grok", self.config)
        self.assertEqual(environment["GROK_HOME"], "/tmp/grok-home")
        self.assertEqual(environment["HTTPS_PROXY"], "http://proxy.invalid")
        self.assertNotIn("XAI_API_KEY", environment)

    def test_unapproved_billed_credential_environment_is_rejected(self):
        self.config["providers"]["grok"]["pass_environment"].append("XAI_API_KEY")
        with patch.dict(os.environ, {"XAI_API_KEY": "dummy"}):
            with self.assertRaises(MMBError):
                provider_environment("grok", self.config)

    def test_doctor_probes_only_required_provider(self):
        calls = []

        class ReadyAdapter:
            def probe(self, live=False):
                return {"status": "ready", "remediation": "", "requires_unsandboxed_probe": False}

        def factory(name, config):
            calls.append(name)
            return ReadyAdapter()

        with patch("mmb.cli.provider", side_effect=factory), patch("mmb.cli._codex_probe", return_value={"status": "ready"}):
            report = doctor_report(self.config, mode="implementation-only")
        self.assertEqual(calls, ["grok"])
        self.assertEqual(report["providers"]["claude"]["status"], "not_required")
        self.assertEqual(report["status"], "ready")

    def test_doctor_isolates_provider_probe_exception(self):
        class BrokenAdapter:
            def probe(self, live=False):
                raise MMBError("MMB_PROVIDER_MISSING", "provider", "missing", recovery_actions=["Install provider."])

        with patch("mmb.cli.provider", return_value=BrokenAdapter()), patch("mmb.cli._codex_probe", return_value={"status": "ready"}):
            report = doctor_report(self.config, mode="review-only")
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["providers"]["claude"]["status"], "blocked")
        self.assertIn("Install provider.", report["blockers"])


if __name__ == "__main__":
    unittest.main()
