import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import daily


class WaitingTest(unittest.TestCase):
    def test_counts_only_drafts_waiting_for_a_human(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, status in [("a", "ready_for_human"), ("b", "approved"), ("c", "ready_for_human"), ("d", "failed")]:
                (Path(tmp) / name).mkdir()
                (Path(tmp) / name / "run.json").write_text(json.dumps({"status": status}))
            self.assertEqual(daily.waiting_for_human(Path(tmp)), 2)


if __name__ == "__main__":
    unittest.main()
