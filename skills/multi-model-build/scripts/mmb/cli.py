import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .errors import EXIT_BLOCKED, EXIT_PROVIDER, EXIT_QUALITY, MMBError
from .providers import provider
from .quality import discover, run_gates
from .repository import (agent_changed_files, integrate, prepare_isolated_repository,
                         validate_agent_changes)
from .schema import validate
from .security import require_secret_free
from .state import RunState
from .util import read_json, run_command, secure_write_json


MODES = ("full", "implementation-only", "review-only", "security-review",
         "architecture-review", "tests-only", "dry-run", "plan-only")


def _print(value):
    print(json.dumps(value, indent=2, sort_keys=True))


def _codex_probe(config):
    codex_home = Path(config["codex_home"])
    config_path = codex_home / "config.toml"
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        return {"status": "blocked", "reason": str(exc), "model": "", "reasoning_effort": ""}
    model_match = re.search(r'^\s*model\s*=\s*["\']([^"\']+)', text, re.MULTILINE)
    effort_match = re.search(r'^\s*model_reasoning_effort\s*=\s*["\']([^"\']+)', text, re.MULTILINE)
    model = model_match.group(1) if model_match else ""
    effort = effort_match.group(1) if effort_match else ""
    expected_prefix = config["orchestrator"]["model_prefix"]
    expected_effort = config["orchestrator"]["reasoning_effort"]
    ready = model.startswith(expected_prefix) and effort == expected_effort
    return {
        "status": "ready" if ready else "blocked",
        "model": model,
        "reasoning_effort": effort,
        "expected_model_prefix": expected_prefix,
        "expected_reasoning_effort": expected_effort,
        "authority": "active-codex-session",
    }


def doctor_report(config, mode="full", live=False):
    codex = _codex_probe(config)
    required = set()
    if mode in ("full", "implementation-only"):
        required.add("grok")
    if mode in ("full", "review-only", "security-review", "architecture-review"):
        required.add("claude")
    providers = {}
    for name in ("grok", "claude"):
        if name not in required:
            providers[name] = {
                "provider": name, "status": "not_required", "required_for_mode": False,
                "remediation": "", "requires_unsandboxed_probe": False,
            }
            continue
        try:
            providers[name] = provider(name, config).probe(live=live)
            providers[name]["required_for_mode"] = True
        except MMBError as exc:
            providers[name] = {
                "provider": name, "status": "blocked", "required_for_mode": True,
                "installed": False if exc.code == "MMB_PROVIDER_MISSING" else None,
                "authentication": {"status": "unknown", "method": "unknown", "evidence": exc.message},
                "connectivity": {"status": "unknown", "evidence": "Probe did not complete."},
                "model_resolution": {"status": "unknown", "configured_model": config["providers"][name]["model"]},
                "remediation": (exc.recovery_actions[0] if exc.recovery_actions else exc.message),
                "requires_unsandboxed_probe": False,
                "error": exc.as_dict(),
            }
    blockers = []
    verification_actions = []
    if codex["status"] != "ready":
        blockers.append("Active Codex must use a GPT-5.6-family model with xhigh reasoning.")
    for name in ("grok", "claude"):
        if name not in required:
            continue
        if providers[name]["status"] == "blocked":
            blockers.append(providers[name].get("remediation") or "{} is not ready".format(name))
        elif providers[name]["status"] == "verification_required":
            verification_actions.append(providers[name].get("remediation") or "Verify {} outside the sandbox.".format(name))
    if blockers:
        status = "blocked"
    elif verification_actions:
        status = "verification_required"
    else:
        status = "ready"
    return {
        "status": status,
        "mode": mode,
        "orchestrator": codex,
        "providers": providers,
        "allow_billed_api": config["allow_billed_api"],
        "blockers": blockers,
        "verification_actions": verification_actions,
    }


def cmd_doctor(args, config):
    report = doctor_report(config, args.mode, args.live)
    _print(report)
    return 0 if report["status"] == "ready" else EXIT_PROVIDER


def _load_request(args):
    if getattr(args, "request_file", None):
        request = read_json(args.request_file)
    else:
        request = {"requirement": args.request}
    if not isinstance(request, dict):
        raise MMBError("MMB_REQUEST_TYPE", "configuration", "Request must be a JSON object.")
    require_secret_free(json.dumps(request), "user request")
    return request


def cmd_start(args, config):
    request = _load_request(args)
    state = RunState.create(config["run_root"], args.mode, args.repo, request)
    if args.mode not in ("plan-only", "dry-run"):
        isolated = prepare_isolated_repository(args.repo, state.data["run_id"])
        state.update(
            repository=isolated["original"], workspace=isolated["workspace"],
            base_commit=isolated["base_commit"], source_fingerprint=isolated["source_fingerprint"],
            stage="isolated", status="prepared",
        )
        state.event("repository_isolated", {"base_commit": isolated["base_commit"]})
    else:
        state.update(stage="planned", status="prepared")
    _print(state.data)
    return 0


def _state(path, config=None, enforce_timeout=False):
    state = RunState(path)
    if config and enforce_timeout:
        created = datetime.fromisoformat(state.data["created_at"])
        elapsed = (datetime.now(timezone.utc) - created).total_seconds()
        if elapsed > config["limits"]["overall_timeout_seconds"]:
            raise MMBError(
                "MMB_OVERALL_TIMEOUT", "unresolved_blockers", "The run exceeded its overall execution limit.",
                exit_code=EXIT_BLOCKED, recovery_actions=["Report current evidence and start a fresh run if useful."],
                details={"elapsed_seconds": round(elapsed, 1)},
            )
    return state


def _counter(state, name, limit, fingerprint_value=None):
    data = state.data
    counters = data["counters"]
    current = counters.get(name, 0)
    if current >= limit:
        raise MMBError(
            "MMB_LOOP_LIMIT", "unresolved_blockers", "{} pass limit reached.".format(name),
            exit_code=EXIT_BLOCKED,
            recovery_actions=["Report unresolved issues and stop the loop."],
        )
    counters[name] = current + 1
    if fingerprint_value:
        previous = data.get("last_failure_fingerprint")
        counters["identical_failures"] = counters["identical_failures"] + 1 if previous == fingerprint_value else 0
        data["last_failure_fingerprint"] = fingerprint_value
    data["counters"] = counters
    state.update(counters=counters, last_failure_fingerprint=data.get("last_failure_fingerprint", ""))


def _ensure_counter_available(state, name, limit):
    if state.data["counters"].get(name, 0) >= limit:
        raise MMBError(
            "MMB_LOOP_LIMIT", "unresolved_blockers", "{} pass limit reached.".format(name),
            exit_code=EXIT_BLOCKED,
            recovery_actions=["Report unresolved issues and stop the loop."],
        )


def _reset_counter(state, name):
    data = state.data
    counters = data["counters"]
    counters[name] = 0
    state.update(counters=counters)


def _record_identical_failure(state, fingerprint_value, limit):
    data = state.data
    counters = data["counters"]
    previous = data.get("last_failure_fingerprint")
    counters["identical_failures"] = counters.get("identical_failures", 0) + 1 if previous == fingerprint_value else 1
    state.update(counters=counters, last_failure_fingerprint=fingerprint_value)
    if counters["identical_failures"] >= limit:
        raise MMBError(
            "MMB_IDENTICAL_FAILURE_LIMIT", "unresolved_blockers",
            "The same external-agent failure repeated {} times.".format(counters["identical_failures"]),
            exit_code=EXIT_BLOCKED,
            recovery_actions=["Stop the agent loop and report the unresolved failure."],
        )


def cmd_executor(args, config):
    state = _state(args.run, config, enforce_timeout=True)
    contract = read_json(args.contract)
    validate(contract, "implementation-contract")
    contract_commit = str(contract.get("base_state", {}).get("commit", ""))
    if contract_commit and contract_commit != state.data.get("base_commit"):
        raise MMBError("MMB_CONTRACT_BASE_STATE", "stale_state", "Contract base commit does not match the isolated baseline.", exit_code=EXIT_BLOCKED)
    phase = args.phase
    limit_name = "implementation_passes" if phase == "implementation" else "correction_passes"
    counter_name = "implementation" if phase == "implementation" else "correction"
    attempt_name = "{}_provider_attempts".format(phase)
    _ensure_counter_available(state, counter_name, config["limits"][limit_name])
    _counter(state, attempt_name, config["limits"]["provider_attempts_per_pass"])
    workspace = state.data.get("workspace")
    if not workspace:
        raise MMBError("MMB_WORKSPACE_MISSING", "configuration", "This run has no isolated workspace.")
    state.write_json("{}-contract.json".format(phase), contract)
    result, process = provider("grok", config).invoke(contract, workspace, state.run_dir)
    _counter(state, counter_name, config["limits"][limit_name])
    _reset_counter(state, attempt_name)
    paths, diff = validate_agent_changes(workspace, contract)
    result["changed_files"] = paths
    state.write_json("{}-result.json".format(phase), result)
    state.write_text("agent.patch", diff)
    models = state.data.get("models", {})
    models["executor"] = config["providers"]["grok"]["model"]
    completed = result["status"] == "completed"
    state.update(stage="executed", status="running" if completed else "partial", models=models)
    state.event("executor_completed", {"phase": phase, "status": result["status"], "changed_files": paths,
                                       "duration_seconds": process.duration_seconds})
    _print(result)
    if not completed:
        failure = hashlib.sha256(json.dumps(result, sort_keys=True).encode("utf-8")).hexdigest()
        _record_identical_failure(state, failure, config["limits"]["identical_failures"])
        return EXIT_BLOCKED
    return 0


def cmd_gates(args, config):
    state = _state(args.run, config, enforce_timeout=True)
    workspace = state.data.get("workspace")
    if not workspace:
        raise MMBError("MMB_WORKSPACE_MISSING", "configuration", "This run has no isolated workspace.")
    candidates = discover(workspace)
    state.write_json("gate-candidates.json", {"candidates": candidates})
    if args.discover:
        _print({"candidates": candidates})
        return 0
    if args.commands_file:
        selected = read_json(args.commands_file)
        commands = selected.get("commands", []) if isinstance(selected, dict) else selected
    else:
        contract = state.read_json("correction-contract.json", required=False) or state.read_json("implementation-contract.json")
        commands = contract["test_commands"]
    results = run_gates(workspace, commands, config)
    validate(results, "quality-gates")
    state.write_json("quality-gates.json", results)
    state.update(stage="quality_gates", status="running")
    state.event("quality_gates_completed", {"overall_status": results["overall_status"]})
    _print(results)
    return 0 if results["overall_status"] == "passed" else EXIT_QUALITY


def _bounded(value, max_bytes):
    raw = value.encode("utf-8", errors="replace")
    if len(raw) <= max_bytes:
        return value
    half = max_bytes // 2
    return raw[:half].decode("utf-8", errors="replace") + "\n<... context bounded ...>\n" + raw[-half:].decode("utf-8", errors="replace")


def cmd_review(args, config):
    state = _state(args.run, config, enforce_timeout=True)
    if state.data["mode"] == "full":
        executor_result = (state.read_json("correction-result.json", required=False)
                           or state.read_json("implementation-result.json", required=False))
        if not executor_result or executor_result.get("status") != "completed":
            raise MMBError(
                "MMB_EXECUTOR_INCOMPLETE", "unresolved_blockers",
                "Full-mode review requires a completed executor result.",
                exit_code=EXIT_BLOCKED,
                recovery_actions=["Complete or correct the Grok implementation before invoking Claude review."],
            )
    _counter(state, "review", config["limits"]["review_passes"])
    if args.request_file:
        request = read_json(args.request_file)
    else:
        contract = state.read_json("correction-contract.json", required=False) or state.read_json("implementation-contract.json")
        requirement = state.read_json("request.json")
        gates = state.read_json("quality-gates.json", required=False) or {"overall_status": "incomplete", "results": []}
        diff = state.read_text("agent.patch")
        max_bytes = config["limits"]["provider_context_bytes"]
        request = {
            "review_id": "{}-review-{}".format(state.data["run_id"], state.data["counters"]["review"]),
            "review_type": args.type,
            "original_requirement": _bounded(json.dumps(requirement, sort_keys=True), max_bytes // 8),
            "contract": contract,
            "architecture_context": contract.get("relevant_context", []),
            "diff": _bounded(diff, max_bytes * 3 // 4),
            "quality_gates": gates,
            "expected_response": "review-response",
        }
    validate(request, "review-request")
    require_secret_free(json.dumps(request), "review request")
    state.write_json("review-request.json", request)
    response, process = provider("claude", config).invoke(request, state.run_dir)
    if response["review_id"] != request["review_id"]:
        raise MMBError("MMB_REVIEW_ID", "provider", "Claude returned a mismatched review_id.", exit_code=EXIT_PROVIDER)
    state.write_json("review-response.json", response)
    models = state.data.get("models", {})
    models["reviewer"] = config["providers"]["claude"]["model"]
    state.update(stage="reviewed", status="running", models=models)
    state.event("review_completed", {"findings": len(response["findings"]), "duration_seconds": process.duration_seconds,
                                     "observed_models": getattr(process, "observed_models", []),
                                     "response_format": getattr(process, "response_format", "unknown")})
    _print(response)
    return 0


def cmd_decision(args, config):
    state = _state(args.run, config, enforce_timeout=True)
    review = state.read_json("review-response.json")
    decisions = read_json(args.file)
    validate(decisions, "finding-decisions")
    if decisions["review_id"] != review["review_id"]:
        raise MMBError("MMB_DECISION_REVIEW_ID", "configuration", "Decision review_id does not match the current review.")
    finding_ids = {item["finding_id"] for item in review["findings"]}
    decision_ids = {item["finding_id"] for item in decisions["decisions"]}
    if finding_ids != decision_ids:
        raise MMBError("MMB_DECISION_COVERAGE", "configuration", "Every Claude finding must receive exactly one Codex decision.",
                       details={"missing": sorted(finding_ids - decision_ids), "extra": sorted(decision_ids - finding_ids)})
    blocking = [item for item in decisions["decisions"]
                if item["decision"] in ("accept", "merge", "reframe") and item["blocks_completion"]]
    state.write_json("finding-decisions.json", decisions)
    state.update(stage="decided", status="blocked" if blocking else "running")
    state.event("findings_decided", {"blocking": [item["finding_id"] for item in blocking]})
    _print({"status": "blocked" if blocking else "accepted", "blocking_findings": blocking})
    return EXIT_BLOCKED if blocking else 0


def _integration_preconditions(state):
    data = state.data
    gates = state.read_json("quality-gates.json", required=False)
    if gates and gates["overall_status"] != "passed":
        raise MMBError("MMB_GATES_BLOCK", "quality", "Quality gates are not fully passing.", exit_code=EXIT_QUALITY)
    if data["mode"] == "full":
        review = state.read_json("review-response.json")
        decisions = state.read_json("finding-decisions.json")
        if not review or not decisions:
            raise MMBError("MMB_REVIEW_REQUIRED", "unresolved_blockers", "Full mode requires review and Codex decisions.", exit_code=EXIT_BLOCKED)
        if decisions.get("review_id") != review.get("review_id"):
            raise MMBError("MMB_STALE_DECISIONS", "unresolved_blockers", "Finding decisions do not belong to the current review.", exit_code=EXIT_BLOCKED)
        finding_ids = {item["finding_id"] for item in review.get("findings", [])}
        decision_ids = {item["finding_id"] for item in decisions.get("decisions", [])}
        if finding_ids != decision_ids:
            raise MMBError("MMB_STALE_DECISION_COVERAGE", "unresolved_blockers", "Current review findings are not fully covered by Codex decisions.",
                           exit_code=EXIT_BLOCKED, details={"missing": sorted(finding_ids - decision_ids), "extra": sorted(decision_ids - finding_ids)})
        blocking = [item for item in decisions["decisions"]
                    if item["decision"] in ("accept", "merge", "reframe") and item["blocks_completion"]]
        if blocking:
            raise MMBError("MMB_FINDINGS_BLOCK", "unresolved_blockers", "Accepted blocking findings remain.", exit_code=EXIT_BLOCKED)


def cmd_integrate(args, config):
    state = _state(args.run, config, enforce_timeout=True)
    if state.data["mode"] in ("review-only", "security-review", "architecture-review", "dry-run", "plan-only"):
        raise MMBError("MMB_MODE_NO_INTEGRATE", "configuration", "This run mode cannot integrate changes.")
    _integration_preconditions(state)
    contract = state.read_json("correction-contract.json", required=False) or state.read_json("implementation-contract.json")
    result = integrate(state.data["repository"], state.data["workspace"], state.data["source_fingerprint"], contract)
    state.write_json("integration.json", result)
    state.update(stage="integrated", status="success")
    state.event("integrated", result)
    _print(result)
    return 0


def _summary(state, config):
    data = state.data
    gates = state.read_json("quality-gates.json", required=False) or {}
    review = state.read_json("review-response.json", required=False) or {}
    integration = state.read_json("integration.json", required=False) or {}
    unresolved = []
    if gates and gates.get("overall_status") != "passed":
        unresolved.append("Quality gates are not fully passing.")
    decisions = state.read_json("finding-decisions.json", required=False) or {"decisions": []}
    for item in decisions["decisions"]:
        if item["decision"] in ("accept", "merge", "reframe") and item["blocks_completion"]:
            unresolved.append("Blocking finding {} remains.".format(item["finding_id"]))
    changed = integration.get("changed_files") or (agent_changed_files(data["workspace"]) if data.get("workspace") and Path(data["workspace"]).exists() else [])
    summary = {
        "run_id": data["run_id"],
        "status": data["status"],
        "mode": data["mode"],
        "repository": data["repository"],
        "base_commit": data.get("base_commit", ""),
        "models": data.get("models", {}),
        "changed_files": changed,
        "quality_gates": gates,
        "review": review,
        "unresolved_issues": unresolved,
    }
    if summary["status"] not in ("success", "failed", "blocked", "partial", "prepared", "running"):
        summary["status"] = "partial"
    validate(summary, "run-summary")
    return summary


def cmd_report(args, config):
    state = _state(args.run)
    summary = _summary(state, config)
    state.write_json("summary.json", summary)
    lines = [
        "# Multi-model build run {}".format(summary["run_id"]), "",
        "- Status: `{}`".format(summary["status"]),
        "- Mode: `{}`".format(summary["mode"]),
        "- Repository: `{}`".format(summary["repository"]),
        "- Base commit: `{}`".format(summary["base_commit"]),
        "- Changed files: {}".format(", ".join(summary["changed_files"]) or "none"),
        "- Quality gates: `{}`".format(summary["quality_gates"].get("overall_status", "not-run")),
        "- Review findings: {}".format(len(summary["review"].get("findings", []))), "",
        "## Unresolved issues", "",
    ]
    lines.extend(["- " + item for item in summary["unresolved_issues"]] or ["- None"])
    state.write_text("summary.md", "\n".join(lines) + "\n")
    _print(summary)
    return 0


def cmd_cleanup(args, config):
    state = _state(args.run)
    state.cleanup_workspace()
    fixture = state.read_json("live-fixture.json", required=False)
    if fixture:
        fixture_path = Path(fixture.get("path", "")).resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        if (fixture_path.parent == temp_root and fixture_path.name.startswith("multi-model-build-live-e2e-")
                and str(fixture_path) == str(Path(state.data["repository"]).resolve()) and fixture_path.exists()):
            shutil.rmtree(str(fixture_path))
            state.event("live_fixture_removed", {"path": str(fixture_path)})
    _print({"status": "cleaned", "run_id": state.data["run_id"]})
    return 0


def _write_sample_repo():
    root = Path(tempfile.mkdtemp(prefix="multi-model-build-live-e2e-"))
    (root / "calculator.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (root / "test_calculator.py").write_text(
        "import unittest\nfrom calculator import add\n\nclass TestCalculator(unittest.TestCase):\n"
        "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n\nif __name__ == '__main__':\n    unittest.main()\n",
        encoding="utf-8",
    )
    run_command(["git", "init", "-q", str(root)], timeout=30)
    run_command(["git", "-C", str(root), "add", "."], timeout=30)
    run_command(["git", "-C", str(root), "-c", "user.name=multi-model-build", "-c", "user.email=local@invalid",
                 "commit", "-q", "--no-gpg-sign", "-m", "fixture"], timeout=30)
    return root


def cmd_test(args, config):
    if not args.live:
        result = run_command([sys.executable, "-m", "unittest", "discover", "-s", str(Path(config["skill_root"]) / "tests"), "-v"],
                             timeout=600, max_output_bytes=4 * 1024 * 1024)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        return result.exit_code
    readiness = doctor_report(config, "full", live=True)
    if readiness["status"] != "ready":
        _print({"status": "blocked", "stage": "provider-preflight", "details": readiness})
        return EXIT_PROVIDER
    sample = _write_sample_repo()
    request = {"requirement": "Fix calculator.add so the included unit test passes. Change only calculator.py."}
    state = RunState.create(config["run_root"], "full", str(sample), request)
    state.write_json("live-fixture.json", {"path": str(sample.resolve())})
    isolated = prepare_isolated_repository(sample, state.data["run_id"])
    state.update(repository=isolated["original"], workspace=isolated["workspace"], base_commit=isolated["base_commit"],
                 source_fingerprint=isolated["source_fingerprint"], stage="isolated")
    contract = {
        "task_id": "live-e2e-fix-add", "objective": request["requirement"],
        "base_state": {"commit": isolated["base_commit"]}, "relevant_context": ["Small Python unittest fixture."],
        "permitted_paths": ["calculator.py"], "prohibited_actions": ["Do not change tests or dependencies."],
        "constraints": ["Preserve the function signature."], "conventions": ["Use standard Python."],
        "acceptance_criteria": ["python3 -m unittest discover passes"],
        "test_commands": [["python3", "-m", "unittest", "discover"]],
        "protected_change_permissions": [], "expected_response": "executor-result",
    }
    state.write_json("implementation-contract.json", contract)
    result, _ = provider("grok", config).invoke(contract, isolated["workspace"], state.run_dir)
    paths, diff = validate_agent_changes(isolated["workspace"], contract)
    result["changed_files"] = paths
    state.write_json("implementation-result.json", result)
    state.write_text("agent.patch", diff)
    gates = run_gates(isolated["workspace"], contract["test_commands"], config)
    state.write_json("quality-gates.json", gates)
    review_request = {
        "review_id": state.data["run_id"] + "-review-1", "review_type": "general",
        "original_requirement": request["requirement"], "contract": contract,
        "architecture_context": ["Small Python unittest fixture."], "diff": diff,
        "quality_gates": gates, "expected_response": "review-response",
    }
    review, _ = provider("claude", config).invoke(review_request, state.run_dir)
    state.write_json("review-request.json", review_request)
    state.write_json("review-response.json", review)
    counters = state.data["counters"]
    counters["review"] = 1
    state.update(stage="reviewed", status="blocked", counters=counters,
                 models={"executor": config["providers"]["grok"]["model"], "reviewer": config["providers"]["claude"]["model"]})
    _print({"status": "blocked", "stage": "awaiting-codex-finding-decisions", "run": str(state.run_dir),
            "sample_repository": str(sample), "quality_gates": gates, "review": review,
            "next": "Have the active Codex session create finding-decisions.json, then run decision, integrate, and report."})
    return EXIT_BLOCKED


def build_parser():
    parser = argparse.ArgumentParser(prog="multi-model-build", description="Safe support CLI for the multi-model-build Codex skill")
    parser.add_argument("--config", help="Explicit JSON configuration override; repository config is never loaded automatically")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="Check Codex and provider readiness")
    doctor.add_argument("--mode", choices=MODES, default="full")
    doctor.add_argument("--live", action="store_true", help="Perform minimal configured-model probes for every provider required by the mode")
    start = sub.add_parser("start", help="Create a secure run and isolated repository")
    start.add_argument("--repo", required=True)
    start.add_argument("--mode", choices=MODES, default="full")
    request_group = start.add_mutually_exclusive_group(required=True)
    request_group.add_argument("--request-file")
    request_group.add_argument("--request")
    executor = sub.add_parser("executor", help="Invoke Grok with a bounded implementation contract")
    executor.add_argument("--run", required=True)
    executor.add_argument("--contract", required=True)
    executor.add_argument("--phase", choices=("implementation", "correction"), default="implementation")
    gates = sub.add_parser("gates", help="Discover or run repository quality gates")
    gates.add_argument("--run", required=True)
    gates.add_argument("--discover", action="store_true")
    gates.add_argument("--commands-file")
    review = sub.add_parser("review", help="Invoke Claude in read-only structured review mode")
    review.add_argument("--run", required=True)
    review.add_argument("--type", choices=("general", "security", "architecture"), default="general")
    review.add_argument("--request-file")
    decision = sub.add_parser("decision", help="Record active-Codex decisions for every Claude finding")
    decision.add_argument("--run", required=True)
    decision.add_argument("--file", required=True)
    integrate_parser = sub.add_parser("integrate", help="Guardedly apply the isolated agent patch")
    integrate_parser.add_argument("--run", required=True)
    report = sub.add_parser("report", help="Create human and machine-readable run reports")
    report.add_argument("--run", required=True)
    cleanup = sub.add_parser("cleanup", help="Remove the temporary isolated workspace")
    cleanup.add_argument("--run", required=True)
    test = sub.add_parser("test", help="Run offline tests or prepare a live provider end-to-end run")
    test.add_argument("--live", action="store_true")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        commands = {
            "doctor": cmd_doctor, "start": cmd_start, "executor": cmd_executor,
            "gates": cmd_gates, "review": cmd_review, "decision": cmd_decision,
            "integrate": cmd_integrate, "report": cmd_report, "cleanup": cmd_cleanup,
            "test": cmd_test,
        }
        return commands[args.command](args, config)
    except MMBError as exc:
        print(json.dumps(exc.as_dict(), indent=2, sort_keys=True), file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print(json.dumps({"error_code": "MMB_INTERRUPTED", "category": "internal", "message": "Interrupted", "recoverable": True, "recovery_actions": ["Inspect run status before retrying."]}), file=sys.stderr)
        return EXIT_BLOCKED


if __name__ == "__main__":
    sys.exit(main())
