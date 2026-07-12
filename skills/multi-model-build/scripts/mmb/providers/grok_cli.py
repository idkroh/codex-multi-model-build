import json
import os
import re
from pathlib import Path

from .base import ProviderAdapter
from ..errors import EXIT_PROVIDER, MMBError
from ..schema import extract_json_objects, load_schema
from ..security import codex_sandbox_context, require_secret_free
from ..util import run_command, secure_write


ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
NETWORK_MARKERS = (
    "failed to fetch models", "settings fetch failed", "network error", "dns error",
    "failed to lookup address", "connection refused", "timed out",
)
AUTH_NEGATIVE_MARKERS = ("not authenticated", "not logged in", "run `grok login`", "run grok login")


def _clean(text):
    return ANSI_RE.sub("", text or "")


def _has_any(text, markers):
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


def _available_models(text):
    models = []
    in_models = False
    for raw_line in _clean(text).splitlines():
        line = raw_line.strip()
        if line.lower().startswith("available models:"):
            in_models = True
            continue
        if not in_models:
            continue
        match = re.match(r"^[*-]\s+([^\s]+)", line)
        if match:
            models.append(match.group(1))
    return sorted(set(models))


def _live_ok(output):
    try:
        wrapper = json.loads(output)
    except json.JSONDecodeError:
        return False
    for key in ("structuredOutput", "structured_output"):
        value = wrapper.get(key)
        if isinstance(value, dict) and value.get("ok") is True:
            return True
    text = wrapper.get("text")
    if isinstance(text, str):
        for candidate in extract_json_objects(text):
            if candidate.get("ok") is True:
                return True
    return False


def _wrapper_metadata(output):
    try:
        wrapper = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(wrapper, dict):
        return {}
    return {
        "stop_reason": str(wrapper.get("stopReason") or wrapper.get("stop_reason") or ""),
        "session_id": str(wrapper.get("sessionId") or wrapper.get("session_id") or ""),
        "request_id": str(wrapper.get("requestId") or wrapper.get("request_id") or ""),
        "structured_output_error": str(wrapper.get("structuredOutputError") or wrapper.get("structured_output_error") or ""),
    }


class GrokCLIAdapter(ProviderAdapter):
    provider_name = "grok"

    def environment(self):
        environment = super().environment()
        # Grok's strict sandbox cannot read the user's global Git configuration.
        # The executor never commits, so an isolated, config-free Git view is both
        # sufficient and safer than granting access outside the workspace.
        environment["GIT_CONFIG_GLOBAL"] = os.devnull
        environment["GIT_CONFIG_NOSYSTEM"] = "1"
        return environment

    def remediation(self):
        return "Run `grok login --oauth` and complete the browser sign-in, then rerun doctor outside any restrictive sandbox."

    def probe(self, live=False):
        executable = self.executable()
        version, _ = self.run_probe([executable, "--version"], timeout=30, retry_if=lambda result: False)
        help_result, _ = self.run_probe([executable, "--help"], timeout=30, retry_if=lambda result: False)
        models, model_attempts = self.run_probe(
            [executable, "models"], timeout=60,
            retry_if=lambda result: result.exit_code != 0 or _has_any(result.stdout + "\n" + result.stderr, NETWORK_MARKERS),
        )
        output = _clean(models.stdout + "\n" + models.stderr)
        sandbox = codex_sandbox_context()

        if "you are logged in" in output.lower():
            auth_status = "authenticated"
            auth_evidence = "Grok CLI reported an active account session."
        elif _has_any(output, AUTH_NEGATIVE_MARKERS):
            auth_status = "unknown" if sandbox["sandboxed"] else "unauthenticated"
            auth_evidence = "The sandboxed CLI could not access a reusable login." if sandbox["sandboxed"] else "Grok CLI explicitly reported no login."
        else:
            auth_status = "unknown"
            auth_evidence = "Grok CLI returned no decisive authentication signal."

        network_failed = _has_any(output, NETWORK_MARKERS)
        if network_failed:
            connectivity_status = "unreachable"
            connectivity_evidence = "Model/settings refresh reported a network failure."
        elif models.exit_code == 0:
            connectivity_status = "reachable"
            connectivity_evidence = "Model discovery completed without a network error."
        else:
            connectivity_status = "unknown"
            connectivity_evidence = "Model discovery failed without a recognized network classification."

        model = self.config["model"]
        available = _available_models(output)
        if model in available:
            model_status = "available"
        elif connectivity_status == "reachable":
            model_status = "unavailable"
        else:
            model_status = "unknown"
        model_source = "cache" if network_failed and available else ("live" if connectivity_status == "reachable" else "unknown")

        required_flags = (
            "--prompt-file", "--model", "--cwd", "--output-format", "--json-schema", "--max-turns",
            "--sandbox", "--permission-mode", "--no-plan", "--no-subagents", "--no-memory", "--disable-web-search",
        )
        help_text = help_result.stdout + help_result.stderr
        missing_flags = [flag for flag in required_flags if flag not in help_text]

        if live and auth_status == "authenticated" and not missing_flags:
            schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
            command = [
                executable, "--single", "Return exactly {\"ok\":true}. Do not use tools.",
                "--model", model, "--output-format", "json", "--json-schema", json.dumps(schema, separators=(",", ":")),
                "--max-turns", "2", "--sandbox", "read-only", "--permission-mode", "dontAsk",
                "--no-plan", "--no-subagents", "--no-memory", "--disable-web-search", "--verbatim",
            ]
            live_result = run_command(command, timeout=min(120, self.config["timeout_seconds"]), env=self.environment())
            live_text = _clean(live_result.stdout + "\n" + live_result.stderr)
            if live_result.exit_code == 0 and _live_ok(live_result.stdout):
                connectivity_status = "reachable"
                connectivity_evidence = "A minimal configured-model invocation succeeded."
                model_status = "available"
                model_source = "live-inference"
            elif _has_any(live_text, AUTH_NEGATIVE_MARKERS):
                auth_status = "unknown" if sandbox["sandboxed"] else "unauthenticated"
                auth_evidence = "The live probe could not access a reusable login."
            elif _has_any(live_text, NETWORK_MARKERS):
                connectivity_status = "unreachable"
                connectivity_evidence = "The live configured-model invocation hit a network failure."
                model_status = "unknown"
            else:
                model_status = "unavailable" if live_result.exit_code != 0 else "unknown"

        if missing_flags:
            status = "blocked"
            remediation = "Install a Grok CLI version supporting the required headless safety flags."
        elif auth_status == "unauthenticated":
            status = "blocked"
            remediation = self.remediation()
        elif auth_status == "unknown":
            status = "verification_required"
            remediation = ("Rerun the read-only doctor outside the Codex sandbox before changing authentication."
                           if sandbox["sandboxed"] else "Retry `grok models`; authentication could not be classified, so do not log in again yet.")
        elif connectivity_status == "unreachable":
            status = "verification_required" if sandbox["network_disabled"] else "blocked"
            remediation = ("Rerun doctor outside the network-restricted Codex sandbox." if sandbox["network_disabled"]
                           else "Check Grok network, proxy, DNS, and certificate settings.")
        elif model_status == "unavailable":
            status = "blocked"
            remediation = "Run `grok models` and configure an available model identifier; do not log in again."
        elif model_status == "unknown":
            status = "verification_required"
            remediation = "Rerun model discovery outside the sandbox or use `doctor --live` to verify the configured model."
        else:
            status = "ready"
            remediation = ""

        authenticated = True if auth_status == "authenticated" else (False if auth_status == "unauthenticated" else None)
        model_available = True if model_status == "available" else (False if model_status == "unavailable" else None)
        return {
            "provider": "grok",
            "executable": executable,
            "version": (version.stdout or version.stderr).strip(),
            "installed": True,
            "authentication": {"status": auth_status, "method": self.config["auth_method"], "evidence": auth_evidence},
            "authenticated": authenticated,
            "auth_method": self.config["auth_method"],
            "connectivity": {"status": connectivity_status, "evidence": connectivity_evidence},
            "model_resolution": {"status": model_status, "configured_model": model, "available_models": available, "source": model_source},
            "model": model,
            "model_available": model_available,
            "required_flags_available": not missing_flags,
            "missing_required_flags": missing_flags,
            "probe_attempts": model_attempts,
            "sandbox": sandbox,
            "requires_unsandboxed_probe": status == "verification_required" and sandbox["sandboxed"],
            "status": status,
            "remediation": remediation,
        }

    def invoke(self, contract, workspace, run_dir):
        probe = self.probe()
        if probe["status"] != "ready":
            recovery = ("Rerun this Grok provider stage outside the Codex sandbox after user approval."
                        if probe.get("requires_unsandboxed_probe") else probe["remediation"])
            raise MMBError(
                "MMB_GROK_PREFLIGHT", "provider", "Grok preflight is not ready for execution.",
                exit_code=EXIT_PROVIDER, recovery_actions=[recovery], details=probe,
            )
        prompt = (
            "You are the bounded implementation agent. Implement only the supplied contract in the "
            "current isolated repository. Do not redesign architecture, broaden scope, access secrets, "
            "change prohibited paths, use the network, or decide final acceptance. Use only authorized "
            "tools and commands. Use dedicated Read and Grep tools for repository discovery. Do not use "
            "the terminal, shell, or Bash for discovery commands such as ls, find, cat, head, wc, or git. "
            "Use the terminal only for an exact test command listed in test_commands, one command at a "
            "time. Never chain commands or use shell operators, pipes, redirections, substitutions, or "
            "globs. If a needed action is not authorized, return a blocked executor-result instead of "
            "requesting permission. Return exactly the required executor-result JSON object.\n\nCONTRACT:\n" +
            json.dumps(contract, indent=2, sort_keys=True)
        )
        if len(prompt.encode("utf-8")) > self.root_config["limits"]["provider_context_bytes"]:
            raise MMBError("MMB_GROK_CONTEXT_LIMIT", "configuration", "Grok contract exceeds the configured provider context limit.")
        require_secret_free(prompt, "Grok task contract")
        prompt_path = Path(workspace) / ".git" / "multi-model-build-prompt.txt"
        secure_write(prompt_path, prompt)
        schema_text = json.dumps(load_schema("executor-result"), separators=(",", ":"))
        argv = [
            self.executable(), "--prompt-file", str(prompt_path),
            "--model", self.config["model"], "--cwd", str(workspace),
            "--output-format", "json", "--json-schema", schema_text,
            "--max-turns", str(self.config["max_turns"]), "--sandbox", self.config["sandbox"],
            "--permission-mode", self.config["permission_mode"],
            "--no-plan", "--no-subagents", "--no-memory", "--disable-web-search", "--verbatim",
            "--allow", "Read", "--allow", "Grep",
        ]
        for pattern in contract["permitted_paths"]:
            argv.extend(["--allow", "Edit({})".format(str(Path(workspace).resolve() / pattern))])
        for command in contract["test_commands"]:
            argv.extend(["--allow", "Bash({})".format(" ".join(command))])
        for command in ("rm *", "sudo *", "git push*", "git reset*", "git clean*", "curl *", "wget *", "ssh *"):
            argv.extend(["--deny", "Bash({})".format(command)])
        try:
            result = run_command(
                argv, cwd=workspace, timeout=self.config["timeout_seconds"],
                max_output_bytes=self.config["max_output_bytes"], env=self.environment(),
            )
        finally:
            try:
                prompt_path.unlink()
            except FileNotFoundError:
                pass
        secure_write(Path(run_dir) / "grok-output.log", result.stdout + ("\n" if result.stderr else "") + result.stderr)
        if result.exit_code != 0:
            raise MMBError(
                "MMB_GROK_FAILED", "provider", "Grok execution failed.", exit_code=EXIT_PROVIDER,
                recovery_actions=["Inspect the redacted Grok output and issue one bounded retry."],
                details={"exit_code": result.exit_code, "timed_out": result.timed_out, "stderr": result.stderr[-4000:]},
            )
        metadata = _wrapper_metadata(result.stdout)
        if metadata.get("stop_reason", "").lower() in ("cancelled", "canceled"):
            raise MMBError(
                "MMB_GROK_CANCELLED", "provider",
                "Grok cancelled before producing a completed structured result.",
                exit_code=EXIT_PROVIDER,
                recovery_actions=[
                    "Inspect the local Grok session trace for the denied or failed tool call.",
                    "Retry once in the same semantic pass after correcting the bounded permission or environment issue.",
                ],
                details=metadata,
            )
        return self.parse(result.stdout, "executor-result"), result
