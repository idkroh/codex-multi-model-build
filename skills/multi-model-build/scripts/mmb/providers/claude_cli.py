import json

from .base import ProviderAdapter
from ..errors import EXIT_PROVIDER, MMBError
from ..schema import extract_json_objects, load_schema, validate
from ..security import codex_sandbox_context, require_secret_free
from ..util import run_command, secure_write


class ClaudeCLIAdapter(ProviderAdapter):
    provider_name = "claude"

    def remediation(self):
        return "Run `claude auth login` and choose the Claude.ai Pro/Max account sign-in."

    @staticmethod
    def _normalize_review_output(output, expected_review_id):
        try:
            wrapper = json.loads(output)
        except json.JSONDecodeError:
            wrapper = {}
        result_text = wrapper.get("result", "") if isinstance(wrapper, dict) else ""
        candidates = extract_json_objects(result_text)
        source = next((item for item in candidates if item.get("review_id") == expected_review_id), None)
        if not source:
            raise MMBError(
                "MMB_CLAUDE_FALLBACK", "provider",
                "Claude fallback output did not contain a matching review_id.",
                exit_code=EXIT_PROVIDER,
            )
        raw_findings = source.get("findings", source)
        if not isinstance(raw_findings, dict):
            raise MMBError("MMB_CLAUDE_FALLBACK_SHAPE", "provider", "Claude fallback findings were not categorized.", exit_code=EXIT_PROVIDER)
        mapping = {
            "confirmed_defects": ("confirmed_defect", "high", True),
            "likely_risks": ("likely_risk", "medium", False),
            "optional_improvements": ("optional_improvement", "low", False),
            "style_preferences": ("style_preference", "info", False),
        }
        findings = []
        evidence_basis = (source.get("assessment") or {}).get("evidence_basis", "Derived from the supplied review packet.")
        for category, (classification, default_severity, default_blocking) in mapping.items():
            for index, item in enumerate(raw_findings.get(category, []) or []):
                if not isinstance(item, dict):
                    continue
                location = str(item.get("location", item.get("file", "")))
                file_name = location.split(":", 1)[0] if location else ""
                explanation = str(item.get("description", item.get("explanation", item.get("detail", item.get("title", "")))))
                severity = str(item.get("severity", default_severity)).lower()
                if severity == "blocker":
                    severity = "high"
                if severity not in ("critical", "high", "medium", "low", "info"):
                    severity = default_severity
                findings.append({
                    "finding_id": str(item.get("id", "{}-{}".format(classification, index + 1))),
                    "severity": severity,
                    "category": str(item.get("category", category)),
                    "classification": classification,
                    "file": file_name,
                    "symbol_or_lines": location,
                    "explanation": explanation,
                    "evidence": str(item.get("evidence", evidence_basis)),
                    "impact": str(item.get("impact", item.get("title", "Not separately stated by the reviewer."))),
                    "recommended_correction": str(item.get("recommended_correction", item.get("recommendation", explanation))),
                    "blocks_completion": bool(item.get("blocks_completion", default_blocking)),
                })
        normalized = {
            "review_id": expected_review_id,
            "summary": str((source.get("assessment") or {}).get("summary", source.get("summary", "Review completed."))),
            "findings": findings,
        }
        validate(normalized, "review-response")
        return normalized

    @staticmethod
    def _live_metadata(output):
        try:
            wrapper = json.loads(output)
        except json.JSONDecodeError:
            return False, []
        structured = wrapper.get("structured_output")
        ok = isinstance(structured, dict) and structured.get("ok") is True
        observed = sorted((wrapper.get("modelUsage") or {}).keys())
        return ok, observed

    def probe(self, live=False):
        executable = self.executable()
        version, _ = self.run_probe([executable, "--version"], timeout=30, retry_if=lambda result: False)
        help_result, _ = self.run_probe([executable, "--help"], timeout=30, retry_if=lambda result: False)

        def auth_object(output):
            for candidate in extract_json_objects(output):
                if "loggedIn" in candidate:
                    return candidate
            return None

        auth, auth_attempts = self.run_probe(
            [executable, "auth", "status", "--json"], timeout=30,
            retry_if=lambda result: auth_object(result.stdout) is None,
        )
        auth_data = auth_object(auth.stdout)
        sandbox = codex_sandbox_context()
        auth_text = (auth.stdout + "\n" + auth.stderr).lower()
        if auth_data and auth_data.get("loggedIn") is True:
            auth_status = "authenticated"
            auth_evidence = "Claude Code reported a reusable authenticated session."
        elif auth_data and auth_data.get("loggedIn") is False:
            auth_status = "unknown" if sandbox["sandboxed"] else "unauthenticated"
            auth_evidence = ("The sandboxed subprocess could not access a reusable Claude login."
                             if sandbox["sandboxed"] else "Claude Code explicitly reported no login.")
        elif "not logged in" in auth_text:
            auth_status = "unknown" if sandbox["sandboxed"] else "unauthenticated"
            auth_evidence = ("The sandboxed subprocess reported no accessible login."
                             if sandbox["sandboxed"] else "Claude Code explicitly reported no login.")
        else:
            auth_status = "unknown"
            auth_evidence = "Claude authentication status was not valid structured output."

        required_flags = ("--model", "--safe-mode", "--tools", "--permission-mode", "--no-session-persistence", "--output-format", "--json-schema")
        missing_flags = [flag for flag in required_flags if flag not in (help_result.stdout + help_result.stderr)]
        connectivity_status = "unknown"
        connectivity_evidence = "Run doctor --live to test inference connectivity."
        model_status = "unknown"
        result = {
            "provider": "claude",
            "executable": executable,
            "version": (version.stdout or version.stderr).strip(),
            "installed": True,
            "authentication": {"status": auth_status, "method": (auth_data or {}).get("authMethod", self.config["auth_method"]), "evidence": auth_evidence},
            "authenticated": True if auth_status == "authenticated" else (False if auth_status == "unauthenticated" else None),
            "auth_method": (auth_data or {}).get("authMethod", self.config["auth_method"]),
            "subscription_type": (auth_data or {}).get("subscriptionType", "unknown"),
            "connectivity": {"status": connectivity_status, "evidence": connectivity_evidence},
            "model_resolution": {"status": model_status, "configured_model": self.config["model"], "observed_models": []},
            "model": self.config["model"],
            "model_available": None,
            "required_flags_available": not missing_flags,
            "missing_required_flags": missing_flags,
            "probe_attempts": auth_attempts,
            "sandbox": sandbox,
        }
        if live and auth_status == "authenticated" and not missing_flags:
            schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
            command = [
                executable, "-p", "--model", self.config["model"], "--safe-mode",
                "--tools", "", "--permission-mode", "plan", "--no-session-persistence",
                "--output-format", "json", "--json-schema", json.dumps(schema, separators=(",", ":")),
            ]
            live_result = run_command(command, input_text="Return exactly {\"ok\":true}. Do not use tools.",
                                      timeout=self.config["timeout_seconds"], env=self.environment())
            valid_reply, observed_models = self._live_metadata(live_result.stdout)
            live_text = (live_result.stdout + "\n" + live_result.stderr).lower()
            if live_result.exit_code == 0 and valid_reply:
                connectivity_status = "reachable"
                connectivity_evidence = "A minimal configured-model invocation succeeded."
                model_status = "available"
            elif "not logged in" in live_text:
                auth_status = "unknown" if sandbox["sandboxed"] else "unauthenticated"
                auth_evidence = "The live subprocess could not access a reusable Claude login."
            elif any(marker in live_text for marker in ("network", "dns", "connection", "timed out", "certificate")):
                connectivity_status = "unreachable"
                connectivity_evidence = "The minimal inference probe reported a network failure."
                model_status = "unknown"
            else:
                connectivity_status = "unknown"
                connectivity_evidence = "The minimal inference probe failed without a decisive network classification."
                model_status = "unavailable" if live_result.exit_code != 0 else "unknown"
            result["authenticated"] = True if auth_status == "authenticated" else (False if auth_status == "unauthenticated" else None)
            result["authentication"] = {"status": auth_status, "method": result["auth_method"], "evidence": auth_evidence}
            result["connectivity"] = {"status": connectivity_status, "evidence": connectivity_evidence}
            result["model_resolution"] = {"status": model_status, "configured_model": self.config["model"], "observed_models": observed_models}
            result["model_available"] = True if model_status == "available" else (False if model_status == "unavailable" else None)
            result["observed_models"] = observed_models
            if observed_models and self.config["model"] not in observed_models:
                result["model_mapping"] = {
                    "requested_cli_identifier": self.config["model"],
                    "observed_backend_models": observed_models,
                }

        if missing_flags:
            status = "blocked"
            remediation = "Install a Claude Code version supporting the required safe headless flags."
        elif auth_status == "unauthenticated":
            status = "blocked"
            remediation = self.remediation()
        elif auth_status == "unknown":
            status = "verification_required"
            remediation = ("Rerun the read-only doctor outside the Codex sandbox before changing authentication."
                           if sandbox["sandboxed"] else "Retry `claude auth status --json`; the output was inconclusive, so do not log in again yet.")
        elif live and connectivity_status == "unreachable":
            status = "verification_required" if sandbox["network_disabled"] else "blocked"
            remediation = ("Rerun doctor --live outside the network-restricted Codex sandbox."
                           if sandbox["network_disabled"] else "Check Claude network, proxy, DNS, and certificate settings.")
        elif live and model_status != "available":
            status = "verification_required" if sandbox["sandboxed"] else "blocked"
            remediation = "Verify the configured Claude model in an unsandboxed headless invocation."
        else:
            status = "ready"
            remediation = ""
        result["status"] = status
        result["remediation"] = remediation
        result["requires_unsandboxed_probe"] = status == "verification_required" and sandbox["sandboxed"]
        return result

    def invoke(self, review_request, run_dir=None):
        probe = self.probe()
        if probe["status"] != "ready":
            recovery = ("Rerun this Claude provider stage outside the Codex sandbox after user approval."
                        if probe.get("requires_unsandboxed_probe") else probe["remediation"])
            raise MMBError(
                "MMB_CLAUDE_PREFLIGHT", "provider", "Claude preflight is not ready for review.",
                exit_code=EXIT_PROVIDER, recovery_actions=[recovery], details=probe,
            )
        prompt = (
            "Act as an independent read-only software reviewer. Review only the supplied packet. "
            "Do not edit files, use tools, assume missing evidence, or decide final acceptance. "
            "Distinguish confirmed defects, likely risks, optional improvements, and style preferences. "
            "Return exactly the review-response JSON object required by the schema.\n\nREVIEW PACKET:\n" +
            json.dumps(review_request, indent=2, sort_keys=True)
        )
        require_secret_free(prompt, "Claude review request")
        schema_text = json.dumps(load_schema("review-response"), separators=(",", ":"))
        argv = [
            self.executable(), "-p", "--model", self.config["model"], "--safe-mode",
            "--tools", "", "--permission-mode", "plan", "--no-session-persistence",
            "--output-format", "json", "--json-schema", schema_text,
        ]
        result = run_command(
            argv,
            input_text=prompt,
            timeout=self.config["timeout_seconds"],
            max_output_bytes=self.config["max_output_bytes"],
            env=self.environment(),
        )
        if result.exit_code != 0:
            raise MMBError(
                "MMB_CLAUDE_FAILED", "provider", "Claude review failed.",
                exit_code=EXIT_PROVIDER,
                recovery_actions=[self.remediation()] if "auth" in (result.stderr + result.stdout).lower() else ["Inspect the redacted Claude output and retry once."],
                details={"exit_code": result.exit_code, "timed_out": result.timed_out, "stderr": result.stderr[-4000:]},
            )
        if run_dir:
            secure_write(str(run_dir) + "/claude-output.log", result.stdout + ("\n" if result.stderr else "") + result.stderr)
        try:
            wrapper = json.loads(result.stdout)
            result.observed_models = sorted((wrapper.get("modelUsage") or {}).keys())
        except json.JSONDecodeError:
            result.observed_models = []
        try:
            parsed = self.parse(result.stdout, "review-response")
            result.response_format = "structured"
        except MMBError:
            parsed = self._normalize_review_output(result.stdout, review_request["review_id"])
            result.response_format = "normalized-fallback"
        return parsed, result
