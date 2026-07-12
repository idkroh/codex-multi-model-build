import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .errors import EXIT_PROVIDER, MMBError
from .security import minimal_environment, redact


@dataclass
class CommandResult:
    argv: list
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool = False
    truncated: bool = False


def _truncate(value, limit):
    encoded = value.encode("utf-8", errors="replace")
    if len(encoded) <= limit:
        return value, False
    half = max(1, limit // 2)
    head = encoded[:half].decode("utf-8", errors="replace")
    tail = encoded[-half:].decode("utf-8", errors="replace")
    return head + "\n<... output truncated ...>\n" + tail, True


def run_command(argv, cwd=None, timeout=60, max_output_bytes=2097152,
                input_text=None, env=None, check=False):
    started = time.monotonic()
    effective_env = minimal_environment() if env is None else env
    try:
        completed = subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            input=input_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=effective_env,
            timeout=timeout,
            shell=False,
            check=False,
        )
        stdout, t1 = _truncate(redact(completed.stdout), max_output_bytes)
        stderr, t2 = _truncate(redact(completed.stderr), max_output_bytes)
        result = CommandResult(list(argv), completed.returncode, stdout, stderr,
                               round(time.monotonic() - started, 3), False, t1 or t2)
    except subprocess.TimeoutExpired as exc:
        stdout, t1 = _truncate(redact(exc.stdout or ""), max_output_bytes)
        stderr, t2 = _truncate(redact(exc.stderr or ""), max_output_bytes)
        result = CommandResult(list(argv), 124, stdout, stderr,
                               round(time.monotonic() - started, 3), True, t1 or t2)
    except FileNotFoundError as exc:
        result = CommandResult(list(argv), 127, "", redact(str(exc)),
                               round(time.monotonic() - started, 3))
    if check and result.exit_code != 0:
        raise MMBError(
            "MMB_COMMAND_FAILED", "provider", "Command failed: {}".format(argv[0]),
            exit_code=EXIT_PROVIDER,
            details={"exit_code": result.exit_code, "stderr": result.stderr[-4000:]},
        )
    return result


def secure_write(path, content, binary=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + ".tmp-{}".format(os.getpid()))
    mode = "wb" if binary else "w"
    kwargs = {} if binary else {"encoding": "utf-8"}
    with tmp.open(mode, **kwargs) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(tmp, 0o600)
    os.replace(str(tmp), str(path))


def secure_write_json(path, value):
    secure_write(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MMBError("MMB_JSON_READ", "configuration", "Could not read JSON: {}".format(path),
                       details={"reason": str(exc)})
