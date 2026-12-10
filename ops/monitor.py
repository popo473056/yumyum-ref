import argparse
import concurrent.futures
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

REQUIRED_FIELDS = ("channel", "releaseId", "publishedAt", "schemaVersion", "minimumAppVersion", "bundle")
REQUEST_TIMEOUT = 20


def fetch_once(url, method="GET"):
    request = urllib.request.Request(url, method=method, headers={"User-Agent": "yum-monitor"})
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return response.status, headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, {key.lower(): value for key, value in error.headers.items()}, b""


def http_fetch(url, method="GET", attempts=4, sleep=time.sleep):
    for attempt in range(attempts):
        try:
            status, headers, body = fetch_once(url, method)
        except OSError:
            if attempt == attempts - 1:
                raise
            sleep(0.5 * 2**attempt)
            continue
        if status < 500 or attempt == attempts - 1:
            return status, headers, body
        sleep(0.5 * 2**attempt)


def cache_busted(url):
    return f"{url}{'&' if '?' in url else '?'}cb={time.time_ns()}"


def mime(headers):
    return (headers.get("content-type") or "").split(";")[0].strip().lower()


def audio_errors(asset, fetch):
    label = f"audio {asset.get('id')}"
    try:
        status, headers, _ = fetch(asset["url"], "HEAD")
    except Exception as error:
        return [f"{label}: {error}"]
    if status != 200:
        return [f"{label}: HTTP {status}"]
    errors = []
    if headers.get("content-length") != str(asset["bytes"]):
        errors.append(f"{label}: content-length {headers.get('content-length')}, bundle says {asset['bytes']}")
    if mime(headers) != asset["mimeType"]:
        errors.append(f"{label}: content type {headers.get('content-type')!r}, expected {asset['mimeType']}")
    return errors


def check_manifest(url, fetch=http_fetch, expect_recipes=None, workers=8, timeout=120):
    deadline = time.monotonic() + timeout
    failures = []
    report = {"url": url, "failures": failures}
    try:
        status, _, body = fetch(cache_busted(url))
    except Exception as error:
        failures.append(f"manifest: {error}")
        return report
    if status != 200:
        failures.append(f"manifest: HTTP {status}")
        return report
    try:
        manifest = json.loads(body)
        missing = [field for field in REQUIRED_FIELDS if field not in manifest]
        bundle_ref = manifest.get("bundle") or {}
        missing += [f"bundle.{field}" for field in ("url", "sha256", "bytes") if field not in bundle_ref]
    except (ValueError, TypeError, AttributeError) as error:
        failures.append(f"manifest: unparsable ({error!r})")
        return report
    if missing:
        failures.append(f"manifest: missing fields {', '.join(missing)}")
        return report
    report.update(channel=manifest["channel"], releaseId=manifest["releaseId"], bundle=bundle_ref)

    try:
        status, headers, body = fetch(bundle_ref["url"])
    except Exception as error:
        failures.append(f"bundle: {error}")
        return report
    if status != 200:
        failures.append(f"bundle: HTTP {status}")
        return report
    if len(body) != bundle_ref["bytes"]:
        failures.append(f"bundle: {len(body)} bytes, manifest says {bundle_ref['bytes']}")
    digest = hashlib.sha256(body).hexdigest()
    if digest != bundle_ref["sha256"]:
        failures.append(f"bundle: sha256 {digest} does not match {bundle_ref['sha256']}")
    if mime(headers) != "application/json":
        failures.append(f"bundle: content type {headers.get('content-type')!r}, expected application/json")
    try:
        bundle = json.loads(body)
        recipes = bundle["recipes"]
        audio = bundle["audio"]
    except (ValueError, KeyError, TypeError) as error:
        failures.append(f"bundle: unparsable ({error!r})")
        return report
    report.update(recipes=len(recipes), audio=len(audio))
    if bundle.get("releaseId") != manifest["releaseId"]:
        failures.append(f"bundle: releaseId {bundle.get('releaseId')} does not match the manifest")
    if not recipes:
        failures.append("bundle: no recipes")
    if expect_recipes is not None and len(recipes) != expect_recipes:
        failures.append(f"bundle: {len(recipes)} recipes, expected {expect_recipes}")

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    futures = [pool.submit(audio_errors, asset, fetch) for asset in audio]
    done, pending = concurrent.futures.wait(futures, timeout=max(0, deadline - time.monotonic()))
    pool.shutdown(wait=False, cancel_futures=True)
    for future in futures:
        if future in done:
            failures.extend(future.result())
    if pending:
        failures.append(f"audio: {len(pending)} checks did not finish within {timeout}s")
    return report


def check_heartbeat(url, max_age_hours=26, fetch=http_fetch, now=None):
    now = now or datetime.now(timezone.utc)
    failures = []
    report = {"url": url, "failures": failures}
    try:
        status, _, body = fetch(cache_busted(url))
    except Exception as error:
        failures.append(f"heartbeat: missing ({error})")
        return report
    if status != 200:
        failures.append(f"heartbeat: missing (HTTP {status})")
        return report
    try:
        heartbeat = json.loads(body)
        run_at = datetime.fromisoformat(heartbeat["runAt"])
        if run_at.tzinfo is None:
            raise ValueError("runAt has no time zone")
    except (ValueError, KeyError, TypeError) as error:
        failures.append(f"heartbeat: unparsable ({error!r})")
        return report
    age_hours = round((now - run_at).total_seconds() / 3600, 2)
    report.update(runAt=heartbeat["runAt"], ageHours=age_hours, status=heartbeat.get("status"), job=heartbeat.get("job"))
    if age_hours > max_age_hours:
        failures.append(f"heartbeat: stale, runAt {heartbeat['runAt']} is {age_hours}h old (max {max_age_hours}h)")
    if heartbeat.get("status") == "failed":
        failures.append(f"heartbeat: job {heartbeat.get('job')} failed: {heartbeat.get('detail')}")
    elif heartbeat.get("status") != "ok":
        failures.append(f"heartbeat: unknown status {heartbeat.get('status')!r}")
    return report


def summary(report):
    parts = []
    if "manifest" in report:
        m = report["manifest"]
        parts.append(
            f"{m['channel']} {m['releaseId']}: {m.get('recipes')} recipes, {m.get('audio')} audio"
            if "releaseId" in m else f"manifest {m['url']}"
        )
    if "heartbeat" in report:
        h = report["heartbeat"]
        parts.append(f"heartbeat {h.get('status')} {h.get('ageHours')}h old")
    head = "OK" if report["ok"] else f"FAIL ({len(report['failures'])}: {report['failures'][0]})"
    return f"{head} | {' | '.join(parts)}"


def run(args, fetch=http_fetch):
    started = time.monotonic()
    report = {"checkedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if args.manifest:
        report["manifest"] = check_manifest(args.manifest, fetch, args.expect_recipes, args.workers, args.timeout)
    if args.heartbeat:
        report["heartbeat"] = check_heartbeat(args.heartbeat, args.max_heartbeat_age_hours, fetch)
    report["failures"] = [f for key in ("manifest", "heartbeat") if key in report for f in report[key]["failures"]]
    report["ok"] = not report["failures"]
    report["seconds"] = round(time.monotonic() - started, 2)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest")
    parser.add_argument("--heartbeat")
    parser.add_argument("--max-heartbeat-age-hours", type=float, default=26)
    parser.add_argument("--expect-recipes", type=int)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    if not args.manifest and not args.heartbeat:
        parser.error("give --manifest and/or --heartbeat")
    report = run(args)
    print(json.dumps(report, indent=2))
    print(summary(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
