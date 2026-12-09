import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "ops" / "runs"
MANIFEST = "https://yum-content-apne2.s3.ap-northeast-2.amazonaws.com/staging/manifest.json"
MAX_WAITING = 3
STEPS = [
    ("monitor", [sys.executable, "ops/monitor.py", "--manifest", MANIFEST], 300),
    ("draft-next", [sys.executable, "ops/pipeline.py", "next"], 1800),
]


def waiting_for_human(queue=ROOT / "ops" / "queue"):
    count = 0
    for run in queue.glob("*/run.json"):
        if json.loads(run.read_text()).get("status") == "ready_for_human":
            count += 1
    return count


def has_request():
    sys.path.insert(0, str(ROOT / "ops"))
    from pipeline import next_request

    return next_request() is not None


def load_env(path=ROOT / ".env"):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.startswith("AWS_"):
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def run_step(name, command, timeout):
    started = time.monotonic()
    try:
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        status = "ok" if done.returncode == 0 else "failed"
        output = done.stdout + done.stderr
    except subprocess.TimeoutExpired as error:
        status, output = "failed", f"timeout after {timeout}s\n{error.stdout or ''}"
    return {"name": name, "status": status, "seconds": round(time.monotonic() - started, 1)}, output


def notify(message):
    subprocess.run(["osascript", "-e", f'display notification "{message}" with title "YumYum ops"'], check=False)


def main():
    monitor_only = "--monitor-only" in sys.argv
    load_env()
    run_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    steps, log = [], []
    waiting = waiting_for_human()
    for name, command, timeout in STEPS[:1] if monitor_only else STEPS:
        if name == "draft-next" and waiting >= MAX_WAITING:
            steps.append({"name": name, "status": "skipped", "seconds": 0})
            log.append(f"## {name} skipped: {waiting} drafts wait for human approval")
            continue
        if name == "draft-next" and not has_request():
            steps.append({"name": name, "status": "skipped", "seconds": 0})
            log.append(f"## {name} skipped: no new line in ops/requests.txt")
            continue
        step, output = run_step(name, command, timeout)
        steps.append(step)
        log.append(f"## {name} {step['status']} {step['seconds']}s\n{output}")
    failed = [step["name"] for step in steps if step["status"] == "failed"]
    status = "failed" if failed else "ok"
    payload = {
        "runAt": run_at,
        "status": status,
        "job": "monitor" if monitor_only else "daily",
        "trigger": os.environ.get("YUM_TRIGGER", "manual"),
        "steps": steps,
        "detail": ("failed: " + ", ".join(failed)) if failed else f"ok, {waiting} drafts wait for human approval",
    }
    if monitor_only:
        payload["heartbeat"] = "not sent"
    else:
        try:
            sys.path.insert(0, str(ROOT / "ops"))
            from publish import put_heartbeat

            put_heartbeat(payload)
            payload["heartbeat"] = "uploaded"
        except Exception as error:
            payload["heartbeat"] = f"upload failed: {error}"
    (RUNS / "daily").mkdir(parents=True, exist_ok=True)
    (RUNS / "daily" / f"{run_at.replace(':', '')}.md").write_text("\n".join(log))
    with (RUNS / "daily.jsonl").open("a") as handle:
        handle.write(json.dumps(payload) + "\n")
    print(json.dumps(payload))
    if status != "ok":
        notify(payload["detail"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
