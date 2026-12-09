import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import approve
import pipeline


def step(sid, order, speech, audio):
    return {"id": sid, "order": order, "displayText": speech, "speechText": speech, "audioId": audio}


class IdTest(unittest.TestCase):
    def test_recipe_id(self):
        self.assertEqual(pipeline.recipe_id("Japchae"), "japchae")
        self.assertEqual(pipeline.recipe_id("Kimchi-jeon (김치전, kimchi pancake)"), "kimchi-jeon")
        self.assertEqual(pipeline.recipe_id("  Mul Naengmyeon "), "mul-naengmyeon")
        self.assertEqual(pipeline.recipe_id("김치전"), "")

    def test_next_request_skips_queued_and_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "requests.txt").write_text("# header\n\nDakgalbi (닭갈비)\nKimchi-jeon\nMusaengchae\n", encoding="utf-8")
            (tmp / "queue" / "dakgalbi").mkdir(parents=True)
            self.assertEqual(pipeline.next_request(tmp / "requests.txt", tmp / "queue"), "Kimchi-jeon")
            (tmp / "queue" / "kimchi-jeon").mkdir()
            (tmp / "queue" / "musaengchae").mkdir()
            self.assertIsNone(pipeline.next_request(tmp / "requests.txt", tmp / "queue"))


class FixGateTest(unittest.TestCase):
    def setUp(self):
        self.original = {
            "id": "djj", "revision": 1,
            "introSpeech": {"speechText": "hi", "audioId": "djj-intro"},
            "ingredientSpeech": {"speechText": "need", "audioId": "djj-ingredients"},
            "steps": [step("boil", 1, "Boil.", "djj-step-1"), step("cook", 2, "Cook it.", "djj-step-2")],
        }

    def candidate(self, speech2, audio2, revision=2):
        c = json.loads(json.dumps(self.original))
        c["revision"] = revision
        c["steps"][1].update(speechText=speech2, audioId=audio2)
        return c

    def test_changed_speech_needs_new_audio_id(self):
        self.assertEqual(pipeline.fix_findings(self.original, self.candidate("Cook to 165.", "djj-r2-step-2")), [])
        rules = [(f["rule"], f["path"]) for f in pipeline.fix_findings(self.original, self.candidate("Cook to 165.", "djj-step-2"))]
        self.assertEqual(rules, [("fix.audio-id", "steps[1].audioId")])

    def test_unchanged_speech_keeps_audio_id_and_revision_must_increase(self):
        rules = [f["rule"] for f in pipeline.fix_findings(self.original, self.candidate("Cook it.", "djj-r2-step-2", revision=1))]
        self.assertEqual(rules, ["fix.revision", "fix.audio-id"])

    def test_diff_paths(self):
        paths = [p for p, _, _ in pipeline.diff(self.original, self.candidate("Cook to 165.", "djj-r2-step-2"))]
        self.assertEqual(paths, ["revision", "steps[1].speechText", "steps[1].audioId"])
        added = self.candidate("Cook it.", "djj-step-2")
        added["steps"].insert(1, step("check", 2, "Check 165.", "djj-r2-step-2"))
        added["steps"][2]["order"] = 3
        paths = [p for p, _, _ in pipeline.diff(self.original, added)]
        self.assertEqual(paths, ["revision", "steps[1]", "steps[2].order"])


class ApproveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.queue = Path(self.tmp.name) / "queue"
        self.approved = Path(self.tmp.name) / "approved"
        self.qdir = self.queue / "dakgalbi"
        self.qdir.mkdir(parents=True)
        recipe = {"id": "dakgalbi", "revision": 1, "rightsStatus": "pending", "editor": "YumYum recipe agent", "sources": [{"type": "original", "rightsStatus": "pending"}]}
        pipeline.save(self.qdir / "candidate.json", recipe)
        pipeline.save(self.qdir / "verify.json", {"verdict": "approve", "issues": [], "checked": []})
        self.run_data = {"id": "dakgalbi", "mode": "add", "status": "ready_for_human", "checkSha256": pipeline.sha256(self.qdir / "candidate.json"), "catches": []}
        pipeline.save(self.qdir / "run.json", self.run_data)

    def tearDown(self):
        self.tmp.cleanup()

    def test_refuses_changed_candidate(self):
        (self.qdir / "candidate.json").write_text('{"id": "dakgalbi", "edited": true}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            approve.approve("dakgalbi", "Tester", self.queue, self.approved)
        self.assertFalse(self.approved.exists())

    def test_refuses_wrong_status(self):
        pipeline.save(self.qdir / "run.json", {**self.run_data, "status": "failed"})
        with self.assertRaises(SystemExit):
            approve.approve("dakgalbi", "Tester", self.queue, self.approved)

    def test_approve_writes_recipe_and_record(self):
        approve.approve("dakgalbi", "Tester", self.queue, self.approved, at="2026-12-09T00:00:00Z")
        recipe = pipeline.load(self.approved / "dakgalbi.json")
        record = pipeline.load(self.approved / "dakgalbi.approval.json")
        self.assertEqual((recipe["rightsStatus"], recipe["sources"][0]["rightsStatus"], recipe["editor"]), ("approved", "approved", "Tester"))
        self.assertEqual(record["approver"], "Tester")
        self.assertEqual(record["approvedAt"], "2026-12-09T00:00:00Z")
        self.assertEqual(record["checkSha256"], self.run_data["checkSha256"])
        self.assertEqual(record["verifyVerdict"], "approve")
        self.assertEqual(pipeline.load(self.qdir / "run.json")["status"], "approved")

    def test_main_refuses_piped_input(self):
        result = subprocess.run([sys.executable, str(Path(__file__).with_name("approve.py")), "dakgalbi"], input="approve dakgalbi\n", capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("piped or scripted input is refused", result.stderr)

    def test_reject_records_reason(self):
        approve.reject("dakgalbi", "Tester", "too salty", self.queue)
        run = pipeline.load(self.qdir / "run.json")
        self.assertEqual((run["status"], run["human"]["reason"]), ("rejected", "too salty"))


if __name__ == "__main__":
    unittest.main()
