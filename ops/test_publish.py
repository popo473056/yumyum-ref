import copy
import hashlib
import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import monitor
import publish
import validate
from publish import ReleaseBlocked

SEED = json.loads(publish.SEED.read_bytes())
NOW = datetime(2026, 12, 9, 4, 0, 0, tzinfo=timezone.utc)


def fake_synth(audio_id, text):
    return f"{audio_id}:{text}".encode(), 2.5


def new_recipe(recipe_id="test-jjigae"):
    recipe = copy.deepcopy(SEED["recipes"][0])
    recipe["id"] = recipe_id
    recipe["introSpeech"]["audioId"] = f"{recipe_id}-intro"
    recipe["ingredientSpeech"]["audioId"] = f"{recipe_id}-ingredients"
    for step in recipe["steps"]:
        step["audioId"] = f"{recipe_id}-step-{step['order']}"
    recipe["rightsStatus"] = "approved"
    recipe["cookTestedAt"] = None
    return recipe


def audio_ids(bundle):
    return {asset["id"] for asset in bundle["audio"]}


class BuildTest(unittest.TestCase):
    def test_appends_approved_recipe_with_synthesized_audio(self):
        recipe = new_recipe()
        bundle, data, digest, uploads, report = publish.build(SEED, [recipe], fake_synth, NOW)
        self.assertEqual(report["added"], ["test-jjigae"])
        self.assertEqual(len(bundle["recipes"]), len(SEED["recipes"]) + 1)
        added = bundle["recipes"][-1]
        self.assertEqual(added["voiceVersion"], publish.VOICE_VERSION)
        category = next(c for c in bundle["categories"] if c["id"] == recipe["categories"][0])
        self.assertIn("test-jjigae", category["recipeIds"])
        self.assertEqual(len(report["synthesizedAudio"]), len(recipe["steps"]) + 2)
        self.assertEqual(len(bundle["audio"]), len(SEED["audio"]) + len(recipe["steps"]) + 2)
        self.assertTrue(all(a["url"].startswith(publish.PUBLIC_BASE + "/immutable/") for a in bundle["audio"]))
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())
        self.assertEqual(len(uploads), len({a["sha256"] for a in bundle["audio"]}))
        manifest = publish.make_manifest("staging", bundle["releaseId"], bundle["publishedAt"], digest, len(data), None)
        publish.validate_release(data, manifest)

    def test_replaces_seed_recipe_in_place(self):
        original = SEED["recipes"][0]
        fix = copy.deepcopy(original)
        fix["revision"] = original["revision"] + 1
        old_audio = fix["steps"][0]["audioId"]
        fix["steps"][0]["speechText"] = "Pour three cups of water into a pot and bring it to a boil."
        fix["steps"][0]["audioId"] = f"{fix['id']}-r{fix['revision']}-step-1"
        bundle, data, digest, _, report = publish.build(SEED, [fix], fake_synth, NOW)
        self.assertEqual(report["replaced"], [original["id"]])
        self.assertEqual(report["added"], [])
        self.assertEqual(len(bundle["recipes"]), len(SEED["recipes"]))
        self.assertEqual(bundle["recipes"][0]["revision"], fix["revision"])
        self.assertEqual(report["synthesizedAudio"], [fix["steps"][0]["audioId"]])
        self.assertEqual(report["droppedAudio"], [old_audio])
        self.assertNotIn(old_audio, audio_ids(bundle))
        self.assertIn(original["introSpeech"]["audioId"], audio_ids(bundle))
        self.assertEqual(validate.validate_bundle(json.loads(data)), [])

    def test_replacement_needs_higher_revision(self):
        with self.assertRaises(ReleaseBlocked):
            publish.build(SEED, [copy.deepcopy(SEED["recipes"][0])], fake_synth, NOW)

    def test_changed_speech_cannot_reuse_seed_audio_id(self):
        fix = copy.deepcopy(SEED["recipes"][0])
        fix["revision"] += 1
        fix["steps"][0]["speechText"] = "Something else entirely."
        with self.assertRaises(ReleaseBlocked):
            publish.build(SEED, [fix], fake_synth, NOW)

    def test_skips_recipe_without_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for recipe_id in ("approved-one", "unapproved-one"):
                (folder / f"{recipe_id}.json").write_text(json.dumps(new_recipe(recipe_id)))
            (folder / "approved-one.approval.json").write_text(
                json.dumps({"approver": "op", "approvedAt": "2026-12-09T00:00:00Z", "checkSha256": "x", "verifyVerdict": "approve"})
            )
            recipes, skipped = publish.load_approved(folder)
        self.assertEqual([r["id"] for r in recipes], ["approved-one"])
        self.assertEqual(skipped, [{"id": "unapproved-one", "reason": "no approval file"}])


class GateTest(unittest.TestCase):
    def test_production_blocks_recipe_without_cook_test(self):
        recipe = new_recipe()
        self.assertEqual(publish.gate_errors([recipe], "staging"), [])
        errors = publish.gate_errors([recipe], "production")
        self.assertEqual(len(errors), 2)
        self.assertIn("cookTestedAt", errors[0])
        recipe["cookTestedAt"] = "2026-12-08T18:00:00Z"
        errors = publish.gate_errors([recipe], "production")
        self.assertEqual(len(errors), 1)
        self.assertIn("personal use only", errors[0])
        with mock.patch.object(publish, "VOICE_VERSION", "qwen3-tts-12hz-1.7b-customvoice-ryan-2"):
            self.assertEqual(publish.gate_errors([recipe], "production"), [])


class RollbackTest(unittest.TestCase):
    LOG = [
        {"action": "publish", "channel": "staging", "releaseId": "A", "previousReleaseId": None},
        {"action": "publish", "channel": "production", "releaseId": "P", "previousReleaseId": None},
        {"action": "publish", "channel": "staging", "releaseId": "B", "previousReleaseId": "A"},
        {"action": "rollback", "channel": "staging", "releaseId": "A", "previousReleaseId": None},
        {"action": "publish", "channel": "staging", "releaseId": "C", "previousReleaseId": "A"},
    ]

    def test_target_is_the_release_the_live_one_replaced(self):
        self.assertEqual(publish.rollback_target(self.LOG, "staging", "C")["releaseId"], "A")
        self.assertEqual(publish.rollback_target(self.LOG, "staging", "B")["releaseId"], "A")

    def test_blocks_without_earlier_release(self):
        with self.assertRaises(ReleaseBlocked):
            publish.rollback_target(self.LOG, "staging", "A")
        with self.assertRaises(ReleaseBlocked):
            publish.rollback_target(self.LOG, "production", "P")
        with self.assertRaises(ReleaseBlocked):
            publish.rollback_target(self.LOG, "staging", "unknown")

    def test_reads_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "releases.jsonl"
            for entry in self.LOG:
                publish.append_log(entry, path)
            self.assertEqual(publish.read_log(path), self.LOG)


def site(pages):
    def fetch(url, method="GET"):
        status, headers, body = pages.get(url.split("?")[0], (404, {}, b""))
        return status, headers, b"" if method == "HEAD" else body
    return fetch


class MonitorTest(unittest.TestCase):
    def pages(self, bundle_sha=None):
        audio = {"id": "a-intro", "url": "https://x.test/a.m4a", "sha256": "0" * 64, "bytes": 3, "mimeType": "audio/mp4"}
        bundle = json.dumps({"releaseId": "R", "recipes": [{"id": "r"}], "audio": [audio]}).encode()
        manifest = {
            "channel": "staging", "releaseId": "R", "publishedAt": "2026-12-09T00:00:00Z", "schemaVersion": 1,
            "minimumAppVersion": "1.0.1",
            "bundle": {"url": "https://x.test/b.json", "sha256": bundle_sha or hashlib.sha256(bundle).hexdigest(), "bytes": len(bundle)},
        }
        return {
            "https://x.test/m.json": (200, {"content-type": "application/json"}, json.dumps(manifest).encode()),
            "https://x.test/b.json": (200, {"content-type": "application/json"}, bundle),
            "https://x.test/a.m4a": (200, {"content-type": "audio/mp4", "content-length": "3"}, b"abc"),
        }

    def test_passes_on_consistent_release(self):
        report = monitor.check_manifest("https://x.test/m.json", site(self.pages()))
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["recipes"], 1)

    def test_fails_on_sha_mismatch(self):
        report = monitor.check_manifest("https://x.test/m.json", site(self.pages(bundle_sha="f" * 64)))
        self.assertEqual(len(report["failures"]), 1)
        self.assertIn("sha256", report["failures"][0])

    def test_fails_on_missing_audio(self):
        pages = self.pages()
        del pages["https://x.test/a.m4a"]
        report = monitor.check_manifest("https://x.test/m.json", site(pages))
        self.assertEqual(report["failures"], ["audio a-intro: HTTP 404"])

    def heartbeat(self, **fields):
        body = {"runAt": "2026-12-09T03:00:00Z", "status": "ok", "job": "daily", "steps": [], "detail": ""}
        body.update(fields)
        pages = {"https://x.test/h.json": (200, {}, json.dumps(body).encode())}
        return monitor.check_heartbeat("https://x.test/h.json", 26, site(pages), NOW)

    def test_heartbeat_ok(self):
        self.assertEqual(self.heartbeat()["failures"], [])

    def test_heartbeat_stale(self):
        stale = (NOW - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        failures = self.heartbeat(runAt=stale)["failures"]
        self.assertEqual(len(failures), 1)
        self.assertIn("stale", failures[0])

    def test_heartbeat_failed(self):
        failures = self.heartbeat(status="failed", detail="publish blocked")["failures"]
        self.assertEqual(len(failures), 1)
        self.assertIn("publish blocked", failures[0])

    def test_heartbeat_missing_and_unparsable(self):
        self.assertIn("missing", monitor.check_heartbeat("https://x.test/none.json", 26, site({}), NOW)["failures"][0])
        pages = {"https://x.test/h.json": (200, {}, b"not json")}
        self.assertIn("unparsable", monitor.check_heartbeat("https://x.test/h.json", 26, site(pages), NOW)["failures"][0])


class RetryTest(unittest.TestCase):
    def test_server_error_is_retried(self):
        answers = [(503, {}, b""), (503, {}, b""), (200, {}, b"ok")]
        original = monitor.fetch_once
        monitor.fetch_once = lambda url, method="GET": answers.pop(0)
        try:
            self.assertEqual(monitor.http_fetch("https://x.test/a", "HEAD", sleep=lambda s: None)[0], 200)
        finally:
            monitor.fetch_once = original

    def test_network_timeout_is_retried(self):
        answers = [TimeoutError("timed out"), urllib.error.URLError("[Errno 60] Operation timed out"), (200, {}, b"ok")]

        def flaky(url, method="GET"):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        original = monitor.fetch_once
        monitor.fetch_once = flaky
        try:
            self.assertEqual(monitor.http_fetch("https://x.test/a", "HEAD", sleep=lambda s: None)[0], 200)
        finally:
            monitor.fetch_once = original

    def test_client_error_is_not_retried(self):
        answers = [(403, {}, b""), (200, {}, b"ok")]
        original = monitor.fetch_once
        monitor.fetch_once = lambda url, method="GET": answers.pop(0)
        try:
            self.assertEqual(monitor.http_fetch("https://x.test/a", sleep=lambda s: None)[0], 403)
        finally:
            monitor.fetch_once = original


if __name__ == "__main__":
    unittest.main()
