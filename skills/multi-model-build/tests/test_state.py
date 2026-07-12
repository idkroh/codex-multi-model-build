import json
import tempfile
import unittest
from pathlib import Path
import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from mmb.errors import MMBError
from mmb.state import RunState


class StateTests(unittest.TestCase):
    def test_cleanup_refuses_unexpected_boundary(self):
        run_root = Path(tempfile.mkdtemp(prefix="mmb-state-runs-"))
        unrelated = Path(tempfile.mkdtemp(prefix="mmb-unrelated-"))
        state = RunState.create(run_root, "full", str(unrelated), {"requirement": "test"})
        state.update(workspace=str(unrelated))
        with self.assertRaises(MMBError):
            state.cleanup_workspace()
        self.assertTrue(unrelated.exists())


if __name__ == "__main__":
    unittest.main()
