import json
import os
from pathlib import Path

from .security import validate_argv
from .util import run_command


def _candidate(gate_id, argv, reason, source):
    return {"gate_id": gate_id, "argv": argv, "reason": reason, "source": source}


def discover(workspace):
    root = Path(workspace)
    candidates = []
    package_json = root / "package.json"
    if package_json.exists():
        try:
            package = json.loads(package_json.read_text(encoding="utf-8"))
            scripts = package.get("scripts", {})
        except (OSError, json.JSONDecodeError):
            scripts = {}
        manager = "npm"
        if (root / "pnpm-lock.yaml").exists():
            manager = "pnpm"
        elif (root / "yarn.lock").exists():
            manager = "yarn"
        elif (root / "bun.lockb").exists() or (root / "bun.lock").exists():
            manager = "bun"
        for script in ("test", "lint", "typecheck", "check", "build"):
            if script in scripts:
                argv = [manager, "run", script] if manager != "npm" or script != "test" else ["npm", "test"]
                candidates.append(_candidate("node-{}".format(script), argv, "package.json script", "package.json"))
    if (root / "Cargo.toml").exists():
        candidates.extend([
            _candidate("cargo-test", ["cargo", "test"], "Rust test suite", "Cargo.toml"),
            _candidate("cargo-check", ["cargo", "check"], "Rust static check", "Cargo.toml"),
            _candidate("cargo-fmt", ["cargo", "fmt", "--", "--check"], "Rust formatting verification", "Cargo.toml"),
        ])
    if (root / "go.mod").exists():
        candidates.extend([
            _candidate("go-test", ["go", "test", "./..."], "Go test suite", "go.mod"),
            _candidate("go-vet", ["go", "vet", "./..."], "Go static analysis", "go.mod"),
        ])
    if (root / "pyproject.toml").exists() or (root / "setup.py").exists() or (root / "tests").exists():
        candidates.append(_candidate("python-unittest", ["python3", "-m", "unittest", "discover"], "Python standard-library tests", "Python project markers"))
        if (root / "pytest.ini").exists() or (root / "conftest.py").exists():
            candidates.append(_candidate("python-pytest", ["python3", "-m", "pytest"], "Pytest configuration detected", "pytest configuration"))
    if (root / "pom.xml").exists():
        candidates.append(_candidate("maven-test", ["mvn", "test"], "Maven test suite", "pom.xml"))
    if (root / "gradlew").exists():
        candidates.append(_candidate("gradle-test", ["./gradlew", "test"], "Gradle wrapper test suite", "gradlew"))
    elif (root / "build.gradle").exists() or (root / "build.gradle.kts").exists():
        candidates.append(_candidate("gradle-test", ["gradle", "test"], "Gradle test suite", "build.gradle"))
    if (root / "Gemfile").exists():
        candidates.append(_candidate("ruby-test", ["bundle", "exec", "rake", "test"], "Ruby test suite", "Gemfile"))
    if (root / "Package.swift").exists():
        candidates.append(_candidate("swift-test", ["swift", "test"], "Swift package tests", "Package.swift"))
    if (root / "Makefile").exists():
        text = (root / "Makefile").read_text(encoding="utf-8", errors="replace")
        for target in ("test", "lint", "check", "build"):
            if any(line.startswith(target + ":") for line in text.splitlines()):
                candidates.append(_candidate("make-{}".format(target), ["make", target], "Makefile target", "Makefile"))
    unique = []
    seen = set()
    for item in candidates:
        key = tuple(item["argv"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _classify(result):
    combined = (result.stdout + "\n" + result.stderr).lower()
    if result.timed_out:
        return "failed"
    if result.exit_code == 0:
        return "passed"
    if result.exit_code == 127 or "command not found" in combined or "no module named" in combined:
        return "unavailable"
    credential_markers = ("credentials", "authentication required", "not authenticated", "login required", "api key")
    if any(marker in combined for marker in credential_markers):
        return "external_credentials_required"
    return "failed"


def run_gates(workspace, commands, config):
    results = []
    for index, command in enumerate(commands):
        if isinstance(command, dict):
            gate_id = command.get("gate_id", "gate-{}".format(index + 1))
            argv = command.get("argv")
            if command.get("skip_reason"):
                results.append({"gate_id": gate_id, "argv": argv or [], "status": "skipped", "exit_code": None,
                                "duration_seconds": 0.0, "output": str(command["skip_reason"])})
                continue
            if command.get("requires_external_credentials"):
                results.append({"gate_id": gate_id, "argv": argv or [], "status": "external_credentials_required", "exit_code": None,
                                "duration_seconds": 0.0, "output": str(command.get("credential_reason", "External credentials are required."))})
                continue
        else:
            gate_id = "gate-{}".format(index + 1)
            argv = command
        validate_argv(argv, config)
        result = run_command(
            argv,
            cwd=workspace,
            timeout=config["limits"]["gate_timeout_seconds"],
            max_output_bytes=config["providers"]["grok"]["max_output_bytes"],
        )
        results.append({
            "gate_id": gate_id,
            "argv": argv,
            "status": _classify(result),
            "exit_code": result.exit_code,
            "duration_seconds": result.duration_seconds,
            "output": (result.stdout + ("\n" if result.stdout and result.stderr else "") + result.stderr).strip(),
        })
    statuses = {item["status"] for item in results}
    if "failed" in statuses:
        overall = "failed"
    elif statuses.intersection({"unavailable", "external_credentials_required", "skipped"}):
        overall = "incomplete"
    else:
        overall = "passed"
    return {"overall_status": overall, "results": results}
