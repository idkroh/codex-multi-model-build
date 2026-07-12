import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from .errors import EXIT_BLOCKED, EXIT_SAFETY, MMBError
from .security import is_sensitive_path, require_secret_free, scan_secrets, validate_changed_paths
from .util import run_command


def _git(repo, args, timeout=120, input_text=None, check=True):
    result = run_command(["git", "-C", str(repo)] + list(args), timeout=timeout,
                         input_text=input_text, max_output_bytes=16 * 1024 * 1024)
    if check and result.exit_code != 0:
        raise MMBError(
            "MMB_GIT_FAILED", "configuration", "Git operation failed: {}".format(" ".join(args)),
            details={"exit_code": result.exit_code, "stderr": result.stderr[-4000:]},
            recovery_actions=["Run the reported Git command manually and resolve the repository error."],
        )
    return result


def repository_root(path):
    result = _git(Path(path).expanduser(), ["rev-parse", "--show-toplevel"], check=False)
    if result.exit_code != 0:
        raise MMBError(
            "MMB_GIT_REQUIRED", "configuration", "Mutating pipeline modes require a Git repository.",
            recovery_actions=["Initialize Git or use plan-only/dry-run mode."],
        )
    return Path(result.stdout.strip()).resolve()


def _nul_items(value):
    return [item for item in value.split("\0") if item]


def untracked_files(repo):
    result = _git(repo, ["ls-files", "--others", "--exclude-standard", "-z"])
    return _nul_items(result.stdout)


def sensitive_files_on_disk(repo):
    repo = Path(repo)
    found = []
    pruned = {".git", "node_modules", ".venv", "venv", "vendor", "dist", "build", "coverage", "__pycache__"}
    for current, directories, files in os.walk(str(repo), followlinks=False):
        directories[:] = [name for name in directories if name not in pruned]
        current_path = Path(current)
        for name in files:
            relative = str((current_path / name).relative_to(repo)).replace(os.sep, "/")
            if is_sensitive_path(relative):
                found.append(relative)
    return sorted(found)


def changed_from_head(repo):
    result = _git(repo, ["diff", "--name-only", "-z", "HEAD", "--"])
    return _nul_items(result.stdout)


def tracked_secret_files(repo):
    tracked = _nul_items(_git(repo, ["ls-files", "-z"]).stdout)
    findings = []
    for relative in tracked:
        source = Path(repo) / relative
        if not source.is_file() or source.is_symlink():
            continue
        try:
            with source.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    if b"\0" in chunk[:8192]:
                        break
                    if scan_secrets(chunk.decode("utf-8", errors="ignore")):
                        findings.append(relative)
                        break
        except OSError:
            continue
    return sorted(set(findings))


def fingerprint(repo):
    repo = repository_root(repo)
    sensitive = sensitive_files_on_disk(repo)
    if sensitive:
        raise MMBError(
            "MMB_SENSITIVE_PATH_PRESENT", "safety",
            "Sensitive files are present inside the repository and strict isolation will not continue.",
            exit_code=EXIT_SAFETY,
            recovery_actions=["Move secrets outside the repository for the run or use a sanitized checkout."],
            details={"paths": sensitive},
        )
    content_secrets = tracked_secret_files(repo)
    if content_secrets:
        raise MMBError(
            "MMB_TRACKED_SECRET_PRESENT", "safety",
            "High-confidence secret content exists in tracked files.",
            exit_code=EXIT_SAFETY,
            recovery_actions=["Use a sanitized checkout and rotate any exposed credential."],
            details={"paths": content_secrets},
        )
    digest = hashlib.sha256()
    head = _git(repo, ["rev-parse", "HEAD"]).stdout.strip()
    digest.update(head.encode("utf-8"))
    status = _git(repo, ["status", "--porcelain=v1", "-z", "--untracked-files=all"]).stdout
    digest.update(status.encode("utf-8", errors="replace"))
    diff = _git(repo, ["diff", "--binary", "HEAD", "--"], timeout=300).stdout
    digest.update(diff.encode("utf-8", errors="replace"))
    for relative in sorted(untracked_files(repo)):
        if is_sensitive_path(relative):
            raise MMBError(
                "MMB_SENSITIVE_UNTRACKED", "safety",
                "Sensitive untracked path cannot be included in repository state: {}".format(relative),
                exit_code=EXIT_SAFETY,
                recovery_actions=["Move the sensitive file outside the repository or add an appropriate ignore rule."],
            )
        source = repo / relative
        if source.is_symlink():
            raise MMBError("MMB_UNTRACKED_SYMLINK", "safety", "Untracked symlinks are not copied: {}".format(relative), exit_code=EXIT_SAFETY)
        if source.is_file():
            digest.update(relative.encode("utf-8"))
            with source.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
    return {"head": head, "digest": digest.hexdigest()}


def prepare_isolated_repository(repo, run_id):
    original = repository_root(repo)
    initial_fingerprint = fingerprint(original)
    changed = changed_from_head(original)
    sensitive_changed = [path for path in changed if is_sensitive_path(path)]
    if sensitive_changed:
        raise MMBError(
            "MMB_SENSITIVE_TRACKED", "safety", "Sensitive changed paths cannot enter model context.",
            exit_code=EXIT_SAFETY, details={"paths": sensitive_changed},
        )
    temp_parent = Path(tempfile.mkdtemp(prefix="multi-model-build-{}-".format(run_id))).resolve()
    os.chmod(temp_parent, 0o700)
    workspace = temp_parent / "repo"
    clone = run_command(["git", "clone", "--quiet", "--no-hardlinks", str(original), str(workspace)],
                        timeout=600, max_output_bytes=4 * 1024 * 1024)
    if clone.exit_code != 0:
        shutil.rmtree(temp_parent, ignore_errors=True)
        raise MMBError("MMB_CLONE_FAILED", "configuration", "Could not create isolated clone.",
                       details={"stderr": clone.stderr[-4000:]})
    tracked_patch = _git(original, ["diff", "--binary", "HEAD", "--"], timeout=300).stdout
    if tracked_patch:
        applied = _git(workspace, ["apply", "--binary", "-"], timeout=300, input_text=tracked_patch, check=False)
        if applied.exit_code != 0:
            shutil.rmtree(temp_parent, ignore_errors=True)
            raise MMBError("MMB_BASELINE_APPLY", "configuration", "Could not reproduce tracked working changes in isolation.",
                           details={"stderr": applied.stderr[-4000:]})
    for relative in untracked_files(original):
        source = original / relative
        destination = workspace / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(source), str(destination), follow_symlinks=False)
    dirty = _git(workspace, ["status", "--porcelain"], check=True).stdout.strip()
    if dirty:
        _git(workspace, ["add", "-A"])
        committed = _git(
            workspace,
            ["-c", "user.name=multi-model-build", "-c", "user.email=local@multi-model-build.invalid",
             "commit", "--quiet", "--no-gpg-sign", "-m", "multi-model-build isolated baseline"],
            timeout=300, check=False,
        )
        if committed.exit_code != 0:
            shutil.rmtree(temp_parent, ignore_errors=True)
            raise MMBError("MMB_BASELINE_COMMIT", "configuration", "Could not create isolated baseline commit.",
                           details={"stderr": committed.stderr[-4000:]})
    baseline = _git(workspace, ["rev-parse", "HEAD"]).stdout.strip()
    return {
        "original": str(original),
        "workspace": str(workspace),
        "temp_parent": str(temp_parent),
        "base_commit": baseline,
        "source_fingerprint": initial_fingerprint["digest"],
        "source_head": initial_fingerprint["head"],
    }


def agent_diff(workspace):
    workspace = Path(workspace)
    _git(workspace, ["add", "-N", "--", "."], check=False)
    return _git(workspace, ["diff", "--binary", "HEAD", "--"], timeout=300).stdout


def agent_changed_files(workspace):
    workspace = Path(workspace)
    _git(workspace, ["add", "-N", "--", "."], check=False)
    return _nul_items(_git(workspace, ["diff", "--name-only", "-z", "HEAD", "--"]).stdout)


def validate_agent_changes(workspace, contract):
    paths = agent_changed_files(workspace)
    validate_changed_paths(paths, contract["permitted_paths"], contract["protected_change_permissions"])
    diff = agent_diff(workspace)
    require_secret_free(diff, "agent diff")
    return paths, diff


def integrate(original, workspace, expected_fingerprint, contract):
    current = fingerprint(original)["digest"]
    if current != expected_fingerprint:
        raise MMBError(
            "MMB_STALE_SOURCE", "stale_state", "The source repository changed during the run.",
            exit_code=EXIT_BLOCKED,
            recovery_actions=["Inspect the preserved patch and restart from the new repository state."],
        )
    paths, diff = validate_agent_changes(workspace, contract)
    if not diff:
        return {"status": "success", "changed_files": [], "applied": False}
    checked = _git(original, ["apply", "--check", "--binary", "-"], timeout=300,
                   input_text=diff, check=False)
    if checked.exit_code != 0:
        raise MMBError("MMB_PATCH_CHECK", "stale_state", "The final patch does not apply cleanly.",
                       exit_code=EXIT_BLOCKED, details={"stderr": checked.stderr[-4000:]})
    applied = _git(original, ["apply", "--binary", "-"], timeout=300, input_text=diff, check=False)
    if applied.exit_code != 0:
        raise MMBError("MMB_PATCH_APPLY", "stale_state", "The checked patch failed during application.",
                       exit_code=EXIT_BLOCKED, details={"stderr": applied.stderr[-4000:]})
    return {"status": "success", "changed_files": paths, "applied": True}
