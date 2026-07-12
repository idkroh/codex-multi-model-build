import fnmatch
import os
import re
import shlex
from pathlib import PurePosixPath

from .errors import EXIT_SAFETY, MMBError


SENSITIVE_PATH_PATTERNS = (
    ".env", ".env.*", "**/.env", "**/.env.*", "**/*.pem", "**/*.key",
    "**/id_rsa", "**/id_ed25519", "**/.aws/**", "**/.ssh/**",
    "**/.gnupg/**", "**/*credentials*", "**/*secret*",
)

PROTECTED_PATTERNS = {
    "ci": (".github/workflows/**", ".gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile"),
    "infrastructure": ("**/*.tf", "**/*.tfvars", "infra/**", "infrastructure/**", "terraform/**"),
    "deployment": ("deploy/**", "deployment/**", "k8s/**", "helm/**", "Dockerfile", "docker-compose*.yml"),
    "migration": ("migrations/**", "db/migrate/**", "alembic/versions/**"),
    "dependencies": ("package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "Cargo.toml", "Cargo.lock", "pyproject.toml", "poetry.lock", "requirements*.txt", "Gemfile", "Gemfile.lock"),
    "generated": ("dist/**", "build/**", "coverage/**", "vendor/**", "**/*.generated.*"),
}

SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*['\"]?[A-Za-z0-9_./+=-]{12,}"),
    re.compile(r"\b(?:sk|xai)-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)authorization:\s*(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{10,}"),
)

REDACTIONS = (
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"), "<redacted-private-key>"),
    (re.compile(r"(?i)(\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*)[^\s,;]+"), r"\1<redacted>"),
    (re.compile(r"\b(?:sk|xai)-[A-Za-z0-9_-]{12,}\b"), "<redacted-token>"),
    (re.compile(r"(?i)(authorization:\s*(?:bearer|basic)\s+)[^\s]+"), r"\1<redacted>"),
)


def _matches(path, pattern):
    normalized = str(PurePosixPath(path.replace(os.sep, "/")))
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return fnmatch.fnmatch(normalized, pattern) or PurePosixPath(normalized).match(pattern)


def is_sensitive_path(path):
    return any(_matches(path, pattern) for pattern in SENSITIVE_PATH_PATTERNS)


def protected_categories(path):
    return [name for name, patterns in PROTECTED_PATTERNS.items()
            if any(_matches(path, pattern) for pattern in patterns)]


def scan_secrets(text):
    return [pattern.pattern for pattern in SECRET_PATTERNS if pattern.search(text)]


def require_secret_free(text, label):
    matches = scan_secrets(text)
    if matches:
        raise MMBError(
            "MMB_SECRET_DETECTED", "safety",
            "High-confidence secret material was detected in {}.".format(label),
            exit_code=EXIT_SAFETY,
            recovery_actions=["Remove or rotate the secret, then retry.", "Do not send this content to an external model."],
            details={"detector_count": len(matches)},
        )


def redact(text):
    result = text
    for pattern, replacement in REDACTIONS:
        result = pattern.sub(replacement, result)
    return result


def path_is_allowed(path, allowed_patterns):
    return any(_matches(path, pattern) for pattern in allowed_patterns)


def validate_changed_paths(paths, allowed_patterns, protected_permissions):
    out_of_scope = [path for path in paths if not path_is_allowed(path, allowed_patterns)]
    unauthorized = {}
    granted = set(protected_permissions)
    for path in paths:
        missing = [category for category in protected_categories(path) if category not in granted]
        if missing:
            unauthorized[path] = missing
    sensitive = [path for path in paths if is_sensitive_path(path)]
    if out_of_scope or unauthorized or sensitive:
        raise MMBError(
            "MMB_SCOPE_VIOLATION", "safety", "Changed-file scope validation failed.",
            exit_code=EXIT_SAFETY,
            recovery_actions=["Discard the isolated changes or issue a narrower correction contract."],
            details={"out_of_scope": out_of_scope, "unauthorized_protected": unauthorized, "sensitive": sensitive},
        )


def validate_argv(argv, config):
    if not isinstance(argv, list) or not argv or not all(isinstance(item, str) and item for item in argv):
        raise MMBError("MMB_COMMAND_FORMAT", "configuration", "Commands must be non-empty argv arrays.")
    executable = argv[0]
    basename = os.path.basename(executable)
    denied = set(config["security"]["denied_executables"])
    allowed = set(config["security"]["allowed_gate_executables"])
    if executable in denied or basename in denied:
        raise MMBError("MMB_COMMAND_DENIED", "safety", "Denied executable: {}".format(executable), exit_code=EXIT_SAFETY)
    if executable not in allowed and basename not in allowed:
        raise MMBError("MMB_COMMAND_NOT_ALLOWED", "safety", "Executable is not allowlisted: {}".format(executable), exit_code=EXIT_SAFETY)
    if basename in ("sh", "bash", "zsh", "fish"):
        raise MMBError("MMB_SHELL_DENIED", "safety", "Shell command strings are not permitted.", exit_code=EXIT_SAFETY)
    joined = " ".join(shlex.quote(item) for item in argv)
    for pattern in ("git push", "git reset --hard", "git clean", "git checkout", "git switch"):
        if joined.startswith(pattern):
            raise MMBError("MMB_GIT_COMMAND_DENIED", "safety", "Destructive Git operation denied: {}".format(pattern), exit_code=EXIT_SAFETY)
    return argv


def minimal_environment(extra_names=None):
    names = {"HOME", "PATH", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "USER", "LOGNAME", "SHELL"}
    names.update(extra_names or [])
    environment = {name: os.environ[name] for name in names if name in os.environ}
    # Python test and discovery commands must not leave interpreter artifacts in
    # the isolated clone. Those files are neither user work nor agent work and
    # would otherwise be mistaken for out-of-scope changes during integration.
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def provider_environment(provider_name, config):
    provider_config = config["providers"][provider_name]
    requested = set(provider_config.get("pass_environment", []))
    credential_names = {
        "XAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
        "GOOGLE_APPLICATION_CREDENTIALS", "AZURE_CLIENT_SECRET",
    }
    forbidden = requested.intersection(credential_names)
    if forbidden and not config.get("allow_billed_api", False):
        raise MMBError(
            "MMB_BILLED_AUTH_ENV", "configuration",
            "Credential environment variables require allow_billed_api=true.",
            details={"variable_names": sorted(forbidden)},
        )
    return minimal_environment(requested)


def codex_sandbox_context():
    def enabled(name):
        value = os.environ.get(name, "").strip().lower()
        return value not in ("", "0", "false", "no", "off", "none")

    return {
        "sandboxed": enabled("CODEX_SANDBOX"),
        "network_disabled": enabled("CODEX_SANDBOX_NETWORK_DISABLED"),
        "permission_profile_present": bool(os.environ.get("CODEX_PERMISSION_PROFILE")),
    }
