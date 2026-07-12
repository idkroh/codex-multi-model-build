import json
import os
from pathlib import Path

from .errors import MMBError


SKILL_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = SKILL_ROOT / "assets" / "default-config.json"


def _merge(base, override):
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def _read_json(path):
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise MMBError(
            "MMB_CONFIG_INVALID", "configuration",
            "Could not read JSON configuration: {}".format(path),
            recovery_actions=["Fix the JSON file or omit --config."],
            details={"reason": str(exc)},
        )
    if not isinstance(value, dict):
        raise MMBError("MMB_CONFIG_TYPE", "configuration", "Configuration must be a JSON object.")
    return value


def load_config(explicit_path=None):
    config = _read_json(DEFAULT_CONFIG)
    if explicit_path:
        config = _merge(config, _read_json(Path(explicit_path).expanduser()))
    config["skill_root"] = str(SKILL_ROOT)
    codex_home = Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser()
    config["codex_home"] = str(codex_home)
    config["run_root"] = str(codex_home / "multi-model-build" / "runs")
    return config
