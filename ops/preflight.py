import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops"))

from daily import MANIFEST, load_env
from monitor import cache_busted, http_fetch
from publish import BUCKET, REGION

APP = "com.teamgold.yumyum2"
ACTIVE = "Library/Application Support/yumyum/release/active.json"


def run(command, timeout=60):
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def check_claude():
    status = json.loads(run(["claude", "auth", "status"]).stdout)
    return status.get("loggedIn") is True, f"logged in: {status.get('loggedIn')}"


def check_aws():
    import boto3

    head = boto3.client("s3", region_name=REGION).head_object(Bucket=BUCKET, Key="staging/manifest.json")
    return True, f"read s3://{BUCKET}/staging/manifest.json ({head['ContentLength']} bytes)"


def check_channel():
    done = run([sys.executable, "ops/monitor.py", "--manifest", MANIFEST], 300)
    lines = (done.stdout + done.stderr).strip().splitlines()
    return done.returncode == 0, lines[-1][:160] if lines else "no output"


def check_demo_sample():
    done = run([sys.executable, "ops/check.py", "samples/broken-dakgalbi.json"])
    rejected = done.returncode == 1 and "doneness.visual-only" in done.stdout + done.stderr
    return rejected, "rejected with doneness.visual-only" if rejected else f"exit {done.returncode}"


def check_phone():
    with tempfile.TemporaryDirectory() as tmp:
        devices_file, active_file = Path(tmp) / "devices.json", Path(tmp) / "active.json"
        run(["xcrun", "devicectl", "list", "devices", "--json-output", str(devices_file)])
        devices = json.loads(devices_file.read_text())["result"]["devices"]
        reachable = [d for d in devices if d["connectionProperties"].get("tunnelState") != "unavailable"]
        if not reachable:
            return False, "no reachable iPhone: plug it in and unlock it"
        udid = reachable[0]["hardwareProperties"]["udid"]
        run(["xcrun", "devicectl", "device", "copy", "from", "--device", udid,
             "--domain-type", "appDataContainer", "--domain-identifier", APP,
             "--source", ACTIVE, "--destination", str(active_file)])
        if not active_file.exists():
            return False, "active.json not found on the phone: open the app once"
        active = json.loads(active_file.read_text())["releaseId"]
    status, _, body = http_fetch(cache_busted(MANIFEST))
    live = json.loads(body)["releaseId"] if status == 200 else f"HTTP {status}"
    return active == live, f"phone {active}, channel {live}"


CHECKS = [
    ("claude login", check_claude),
    ("aws read", check_aws),
    ("channel monitor", check_channel),
    ("demo sample", check_demo_sample),
    ("phone release", check_phone),
]


def main():
    load_env()
    failed = 0
    for name, check in CHECKS:
        try:
            ok, detail = check()
        except Exception as error:
            ok, detail = False, f"{type(error).__name__}: {error}"
        failed += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {name}: {detail}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
