import argparse
import base64
import concurrent.futures
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "services" / "release-worker"), str(ROOT / "ops")]

import boto3
from botocore.exceptions import ClientError

import canonical_json
import monitor
import validate
import worker
from worker import ReleaseBlocked

BUCKET = "yum-content-apne2"
REGION = "ap-northeast-2"
PUBLIC_BASE = f"https://{BUCKET}.s3.{REGION}.amazonaws.com"
SEED = ROOT / "apps/mobile/assets/seed/en-US.json"
SEED_AUDIO = ROOT / "apps/mobile/assets/seed/audio"
MINIMUM_APP_VERSION = "1.0.0"
CONTRACT = ROOT / "packages/content-contract"
APPROVED = ROOT / "ops/content/approved"
LOG = ROOT / "ops/releases.jsonl"
VOICE = "Samantha"
VOICE_VERSION = "macos-say-samantha"
IMMUTABLE = "public, max-age=31536000, immutable"
POLICY = {
    "Version": "2012-10-17",
    "Statement": [{
        "Sid": "PublicReadContent",
        "Effect": "Allow",
        "Principal": "*",
        "Action": "s3:GetObject",
        "Resource": [f"arn:aws:s3:::{BUCKET}/{prefix}/*" for prefix in ("immutable", "staging", "production")],
    }],
}


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip().startswith("AWS_"):
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def s3_client():
    return boto3.client("s3", region_name=REGION)


def public_url(key):
    return f"{PUBLIC_BASE}/{key}"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_approved(approved_dir=APPROVED):
    recipes, skipped = [], []
    for path in sorted(approved_dir.glob("*.json")):
        if path.name.endswith(".approval.json"):
            continue
        approval = path.with_name(f"{path.stem}.approval.json")
        if not approval.exists():
            skipped.append({"id": path.stem, "reason": "no approval file"})
            continue
        record = json.loads(approval.read_text())
        if not record.get("approver") or not record.get("approvedAt"):
            skipped.append({"id": path.stem, "reason": "approval file lacks approver or approvedAt"})
            continue
        recipe = json.loads(path.read_text())
        if recipe.get("id") != path.stem:
            raise ReleaseBlocked([f"{path.name}: recipe id {recipe.get('id')!r} does not match the file name"])
        if record.get("revision", recipe.get("revision")) != recipe.get("revision"):
            skipped.append({"id": path.stem, "reason": f"approval is for revision {record['revision']}"})
            continue
        recipes.append(recipe)
    return recipes, skipped


def gate_errors(approved, channel):
    if channel != "production":
        return []
    errors = []
    for recipe in approved:
        if not recipe.get("cookTestedAt"):
            errors.append(f"{recipe['id']}: production needs cookTestedAt (a person must cook it first)")
        if recipe.get("rightsStatus") != "approved":
            errors.append(f"{recipe['id']}: production needs rightsStatus approved")
        if VOICE_VERSION.startswith("macos-say"):
            errors.append(f"{recipe['id']}: production audio needs a voice licensed for public release; macOS system voices are for personal use only")
    return errors


def synthesize(audio_id, text, workdir):
    text_path = Path(workdir) / f"{audio_id}.txt"
    out_path = Path(workdir) / f"{audio_id}.m4a"
    text_path.write_text(text)
    subprocess.run(
        ["/usr/bin/say", "-v", VOICE, "--file-format=m4af", "--data-format=aac", "-f", str(text_path), "-o", str(out_path)],
        check=True,
    )
    info = subprocess.run(["/usr/bin/afinfo", str(out_path)], capture_output=True, text=True, check=True).stdout
    seconds = round(float(re.search(r"estimated duration: ([0-9.]+)", info).group(1)), 1)
    return out_path.read_bytes(), seconds


def merge_recipes(seed, approved):
    recipes = list(seed["recipes"])
    index = {recipe["id"]: i for i, recipe in enumerate(recipes)}
    agent, added, replaced = [], [], []
    for recipe in approved:
        recipe = dict(recipe)
        agent.append(recipe)
        i = index.get(recipe["id"])
        if i is None:
            index[recipe["id"]] = len(recipes)
            recipes.append(recipe)
            added.append(recipe["id"])
            continue
        if not isinstance(recipe.get("revision"), int) or recipe["revision"] <= recipes[i]["revision"]:
            raise ReleaseBlocked([
                f"recipe {recipe['id']}: revision {recipe.get('revision')} must be higher than {recipes[i]['revision']} to replace it"
            ])
        recipes[i] = recipe
        replaced.append(recipe["id"])
    categories = copy.deepcopy(seed["categories"])
    for recipe in agent:
        for category in categories:
            ids, member = category["recipeIds"], category["id"] in recipe.get("categories", [])
            if member and recipe["id"] not in ids:
                ids.append(recipe["id"])
            elif not member and recipe["id"] in ids:
                ids.remove(recipe["id"])
    return {"categories": categories, "recipes": recipes}, agent, added, replaced


def build(seed, approved, synth, now, seed_audio=SEED_AUDIO):
    content, agent, added, replaced = merge_recipes(seed, approved)
    worker.step2_validate_content(content)

    seed_assets = {asset["id"]: asset for asset in seed["audio"]}
    seed_text = dict(unit for recipe in seed["recipes"] for unit in worker._speech_units(recipe))
    to_synthesize = {}
    for recipe in agent:
        for audio_id, text in worker._speech_units(recipe):
            if audio_id in seed_assets:
                if seed_text.get(audio_id) != text:
                    raise ReleaseBlocked([
                        f"recipe {recipe['id']}: audio id {audio_id} is seed audio for other speech text; give the changed line a new audio id"
                    ])
            elif to_synthesize.setdefault(audio_id, text) != text:
                raise ReleaseBlocked([f"audio id {audio_id} is used for two different speech texts"])
            else:
                recipe["voiceVersion"] = VOICE_VERSION

    referenced = {audio_id for recipe in content["recipes"] for audio_id, _ in worker._speech_units(recipe)}
    audio_manifest, uploads, errors = {}, {}, []
    for asset in seed["audio"]:
        if asset["id"] not in referenced:
            continue
        path = seed_audio / f"{asset['id']}.m4a"
        data = path.read_bytes() if path.is_file() else b""
        if len(data) != asset["bytes"] or sha256(data) != asset["sha256"]:
            errors.append(f"seed audio {asset['id']}: local file does not match bytes and sha256 in the seed")
        key = f"immutable/{asset['sha256']}.m4a"
        audio_manifest[asset["id"]] = {**asset, "url": public_url(key)}
        uploads[key] = (data, "audio/mp4")
    if errors:
        raise ReleaseBlocked(errors)

    for audio_id, text in to_synthesize.items():
        data, seconds = synth(audio_id, text)
        key = f"immutable/{sha256(data)}.m4a"
        audio_manifest[audio_id] = {
            "id": audio_id,
            "url": public_url(key),
            "sha256": sha256(data),
            "bytes": len(data),
            "mimeType": "audio/mp4",
            "seconds": seconds,
        }
        uploads[key] = (data, "audio/mp4")

    ctx = types.SimpleNamespace(
        schema_version=seed["schemaVersion"],
        locale=seed["locale"],
        voice_version=seed["voiceVersion"],
        now=lambda: now,
    )
    bundle, data, digest = worker.step6_serialize_bundle(content, audio_manifest, ctx, worker.generate_release_id(now))
    report = {
        "added": added,
        "replaced": replaced,
        "synthesizedAudio": sorted(to_synthesize),
        "droppedAudio": sorted(set(seed_assets) - referenced),
    }
    return bundle, data, digest, uploads, report


def make_manifest(channel, release_id, published_at, digest, size, previous_release_id):
    return {
        "channel": channel,
        "releaseId": release_id,
        "publishedAt": published_at,
        "schemaVersion": 1,
        "minimumAppVersion": MINIMUM_APP_VERSION,
        "bundle": {"url": public_url(f"immutable/{digest}.json"), "sha256": digest, "bytes": size},
        "previousReleaseId": previous_release_id,
    }


def validate_release(data, manifest):
    errors = validate.validate_bundle(json.loads(data)) + validate.manifest_schema_errors(manifest)
    if errors:
        raise ReleaseBlocked(errors)
    with tempfile.TemporaryDirectory() as tmp:
        bundle_path, manifest_path = Path(tmp) / "bundle.json", Path(tmp) / "manifest.json"
        bundle_path.write_bytes(data)
        manifest_path.write_bytes(canonical_json.canonical_bytes(manifest))
        result = subprocess.run(
            ["dart", "run", "tool/validate_bundle.dart", str(bundle_path), str(manifest_path)],
            cwd=CONTRACT, capture_output=True, text=True,
        )
    if result.returncode != 0:
        raise ReleaseBlocked([f"dart contract: {line}" for line in (result.stdout + result.stderr).splitlines()])


def put(s3, key, data, content_type, cache_control):
    s3.put_object(
        Bucket=BUCKET, Key=key, Body=data, ContentType=content_type, CacheControl=cache_control,
        ChecksumSHA256=base64.b64encode(hashlib.sha256(data).digest()).decode(),
    )


def ensure_bucket(s3):
    try:
        s3.head_bucket(Bucket=BUCKET)
    except ClientError as error:
        if error.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
            raise
        s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
    s3.put_public_access_block(Bucket=BUCKET, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True,
        "IgnorePublicAcls": True,
        "BlockPublicPolicy": False,
        "RestrictPublicBuckets": False,
    })
    s3.put_bucket_policy(Bucket=BUCKET, Policy=json.dumps(POLICY))


def existing_keys(s3, prefix="immutable/"):
    keys = set()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys.update(item["Key"] for item in page.get("Contents", []))
    return keys


def upload_missing(s3, uploads):
    missing = sorted(set(uploads) - existing_keys(s3))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda key: put(s3, key, uploads[key][0], uploads[key][1], IMMUTABLE), missing))
    return missing


def live_manifest(s3, channel):
    try:
        body = s3.get_object(Bucket=BUCKET, Key=f"{channel}/manifest.json")["Body"].read()
    except ClientError as error:
        if error.response["Error"]["Code"] in ("NoSuchKey", "NoSuchBucket"):
            return None, None
        raise
    return json.loads(body), body


def live_errors(url, manifest, fetch):
    report = monitor.check_manifest(url, fetch)
    errors = list(report["failures"])
    if report.get("releaseId") != manifest["releaseId"] or report.get("bundle") != manifest["bundle"]:
        errors.append(f"{url} does not serve release {manifest['releaseId']}")
    return errors


def swap_manifest(s3, channel, manifest, previous_bytes, fetch=monitor.http_fetch):
    key = f"{channel}/manifest.json"
    url = public_url(key)
    data = canonical_json.canonical_bytes(manifest)

    def candidate_fetch(target, method="GET"):
        return (200, {}, data) if target.startswith(url) else fetch(target, method)

    errors = live_errors(url, manifest, candidate_fetch)
    if errors:
        raise ReleaseBlocked([f"smoke test before swap: {error}" for error in errors])
    put(s3, key, data, "application/json", "no-cache")
    errors = live_errors(url, manifest, fetch)
    if errors:
        if previous_bytes:
            put(s3, key, previous_bytes, "application/json", "no-cache")
        restored = "previous manifest restored" if previous_bytes else "no previous manifest to restore"
        raise ReleaseBlocked([f"smoke test after swap: {error}" for error in errors] + [restored])


def put_heartbeat(payload):
    if payload.get("status") not in ("ok", "failed") or not payload.get("runAt"):
        raise ValueError("heartbeat needs runAt and status ok or failed")
    load_env()
    put(s3_client(), "staging/heartbeat.json", json.dumps(payload).encode(), "application/json", "no-cache")
    return public_url("staging/heartbeat.json")


def read_log(path=LOG):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def append_log(entry, path=LOG):
    with path.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


def rollback_target(entries, channel, live_release_id):
    published = {e["releaseId"]: e for e in entries if e["channel"] == channel and e.get("action") == "publish"}
    current = published.get(live_release_id)
    if current is None:
        raise ReleaseBlocked([f"live {channel} release {live_release_id} is not recorded in {LOG.name}"])
    target = published.get(current.get("previousReleaseId"))
    if target is None:
        raise ReleaseBlocked([f"no earlier {channel} release recorded before {live_release_id}"])
    return target


def publish(channel, dry_run):
    started = time.monotonic()
    timings = {}

    def lap(name):
        timings[name] = round(time.monotonic() - started - sum(timings.values()), 2)

    now = datetime.now(timezone.utc)
    seed = json.loads(SEED.read_bytes())
    approved, skipped = load_approved()
    errors = gate_errors(approved, channel)
    if errors:
        raise ReleaseBlocked(errors)
    with tempfile.TemporaryDirectory() as tmp:
        bundle, data, digest, uploads, report = build(
            seed, approved, lambda audio_id, text: synthesize(audio_id, text, tmp), now
        )
    lap("build")
    s3 = s3_client()
    live, live_bytes = live_manifest(s3, channel)
    previous = live["releaseId"] if live else None
    manifest = make_manifest(channel, bundle["releaseId"], bundle["publishedAt"], digest, len(data), previous)
    validate_release(data, manifest)
    lap("validate")
    result = {
        "action": "publish",
        "channel": channel,
        "dryRun": dry_run,
        "releaseId": bundle["releaseId"],
        "publishedAt": bundle["publishedAt"],
        "sha256": digest,
        "bytes": len(data),
        "recipeCount": len(bundle["recipes"]),
        "added": report["added"],
        "replaced": report["replaced"],
        "skipped": skipped,
        "audioCount": len(bundle["audio"]),
        "synthesizedAudio": report["synthesizedAudio"],
        "droppedAudio": report["droppedAudio"],
        "previousReleaseId": previous,
        "manifestUrl": public_url(f"{channel}/manifest.json"),
    }
    if dry_run:
        return {**result, "timings": timings, "seconds": round(time.monotonic() - started, 2)}

    ensure_bucket(s3)
    uploaded = upload_missing(s3, uploads)
    put(s3, f"immutable/{digest}.json", data, "application/json", IMMUTABLE)
    lap("upload")
    swap_manifest(s3, channel, manifest, live_bytes)
    lap("smoke_and_swap")
    seconds = round(time.monotonic() - started, 2)
    log_fields = (
        "action", "releaseId", "channel", "publishedAt", "sha256", "bytes", "recipeCount", "added", "replaced", "previousReleaseId"
    )
    append_log({**{field: result[field] for field in log_fields}, "seconds": seconds})
    return {**result, "audioUploaded": len(uploaded), "timings": timings, "seconds": seconds}


def rollback(channel, dry_run):
    started = time.monotonic()
    s3 = s3_client()
    live, live_bytes = live_manifest(s3, channel)
    if live is None:
        raise ReleaseBlocked([f"no live {channel} manifest to roll back"])
    target = rollback_target(read_log(), channel, live["releaseId"])
    manifest = make_manifest(
        channel, target["releaseId"], target["publishedAt"], target["sha256"], target["bytes"], target["previousReleaseId"]
    )
    errors = validate.manifest_schema_errors(manifest)
    if errors:
        raise ReleaseBlocked(errors)
    if not dry_run:
        swap_manifest(s3, channel, manifest, live_bytes)
    entry = {
        **target,
        "action": "rollback",
        "rolledBackFrom": live["releaseId"],
        "rolledBackAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seconds": round(time.monotonic() - started, 2),
    }
    if not dry_run:
        append_log(entry)
    return {**entry, "dryRun": dry_run, "manifestUrl": public_url(f"{channel}/manifest.json")}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=["staging", "production"], default="staging")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args(argv)
    load_env()
    try:
        result = rollback(args.channel, args.dry_run) if args.rollback else publish(args.channel, args.dry_run)
    except ReleaseBlocked as blocked:
        print(json.dumps({"ok": False, "blocked": blocked.reasons}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
