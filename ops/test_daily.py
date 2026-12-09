import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import daily


class WaitingTest(unittest.TestCase):
    def test_counts_only_drafts_waiting_for_a_human(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, status in [("a", "ready_for_human"), ("b", "approved"), ("c", "ready_for_human"), ("d", "failed")]:
                (Path(tmp) / name).mkdir()
                (Path(tmp) / name / "run.json").write_text(json.dumps({"status": status}))
            self.assertEqual(daily.waiting_for_human(Path(tmp)), 2)


class RequestTest(unittest.TestCase):
    def test_no_new_request_when_every_line_is_queued_or_paused(self):
        import pipeline

        with tempfile.TemporaryDirectory() as tmp:
            requests = Path(tmp) / "requests.txt"
            requests.write_text("Bulgogi (불고기)\n# Musaengchae (무생채)\n")
            (Path(tmp) / pipeline.recipe_id("Bulgogi (불고기)")).mkdir()
            self.assertIsNone(pipeline.next_request(requests, Path(tmp)))
            requests.write_text("Bulgogi (불고기)\nMusaengchae (무생채)\n")
            self.assertEqual(pipeline.next_request(requests, Path(tmp)), "Musaengchae (무생채)")


class MonitorOnlyTest(unittest.TestCase):
    def test_runs_only_the_monitor_and_marks_the_trigger(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(daily, "RUNS", Path(tmp)), \
                mock.patch.object(daily, "load_env"), \
                mock.patch.object(daily, "run_step", lambda name, command, timeout: (calls.append(name) or {"name": name, "status": "ok", "seconds": 0.1}, "")), \
                mock.patch.object(sys, "argv", ["daily.py", "--monitor-only"]), \
                mock.patch.dict(os.environ, {"YUM_TRIGGER": "launchd"}):
            self.assertEqual(daily.main(), 0)
            row = json.loads((Path(tmp) / "daily.jsonl").read_text())
        self.assertEqual(calls, ["monitor"])
        self.assertEqual((row["job"], row["trigger"], row["heartbeat"]), ("monitor", "launchd", "not sent"))


if __name__ == "__main__":
    unittest.main()
