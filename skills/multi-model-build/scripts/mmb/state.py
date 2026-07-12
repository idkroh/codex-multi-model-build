import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .errors import MMBError
from .util import read_json, secure_write, secure_write_json


class RunState:
    def __init__(self, run_dir):
        self.run_dir = Path(run_dir).expanduser().resolve()
        self.path = self.run_dir / "run.json"
        if not self.path.exists():
            raise MMBError("MMB_RUN_MISSING", "configuration", "Run does not exist: {}".format(run_dir))

    @classmethod
    def create(cls, run_root, mode, repository, request):
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        run_id = "{}-{}".format(timestamp, uuid.uuid4().hex[:10])
        run_dir = Path(run_root).expanduser().resolve() / run_id
        run_dir.mkdir(parents=True, mode=0o700)
        os.chmod(run_dir, 0o700)
        state = {
            "run_id": run_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "status": "prepared",
            "stage": "created",
            "repository": str(Path(repository).expanduser().resolve()),
            "workspace": "",
            "base_commit": "",
            "source_fingerprint": "",
            "models": {},
            "counters": {
                "implementation": 0,
                "correction": 0,
                "review": 0,
                "identical_failures": 0,
                "implementation_provider_attempts": 0,
                "correction_provider_attempts": 0,
            },
            "events": [],
        }
        secure_write_json(run_dir / "run.json", state)
        secure_write_json(run_dir / "request.json", request)
        return cls(run_dir)

    @property
    def data(self):
        return read_json(self.path)

    def update(self, **values):
        data = self.data
        data.update(values)
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        secure_write_json(self.path, data)
        return data

    def event(self, event_type, details=None):
        data = self.data
        data.setdefault("events", []).append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "type": event_type,
            "details": details or {},
        })
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        secure_write_json(self.path, data)

    def artifact_path(self, name):
        if "/" in name or name.startswith("."):
            raise MMBError("MMB_ARTIFACT_NAME", "configuration", "Invalid artifact name.")
        return self.run_dir / name

    def write_json(self, name, value):
        secure_write_json(self.artifact_path(name), value)

    def write_text(self, name, value):
        secure_write(self.artifact_path(name), value)

    def read_json(self, name, required=True):
        path = self.artifact_path(name)
        if not path.exists():
            if required:
                raise MMBError("MMB_ARTIFACT_MISSING", "configuration", "Missing run artifact: {}".format(name))
            return None
        return read_json(path)

    def read_text(self, name, required=True):
        path = self.artifact_path(name)
        if not path.exists():
            if required:
                raise MMBError("MMB_ARTIFACT_MISSING", "configuration", "Missing run artifact: {}".format(name))
            return ""
        return path.read_text(encoding="utf-8")

    def cleanup_workspace(self):
        workspace = self.data.get("workspace")
        if workspace and Path(workspace).exists():
            workspace_path = Path(workspace).resolve()
            run_id = self.data["run_id"]
            parent = workspace_path.parent
            if workspace_path.name != "repo" or not parent.name.startswith("multi-model-build-{}-".format(run_id)):
                raise MMBError(
                    "MMB_CLEANUP_BOUNDARY", "safety",
                    "Refusing to remove a workspace outside the expected temporary-run boundary.",
                    exit_code=4, details={"workspace": str(workspace_path)},
                )
            shutil.rmtree(str(parent))
            self.event("workspace_removed", {"workspace": workspace})
