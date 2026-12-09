import subprocess
import sys
import time

from pipeline import OPS, QUEUE, ROOT, diff, load, now, save, sha256

APPROVED = OPS / "content" / "approved"


def ready(rid, queue_dir=QUEUE):
    qdir = queue_dir / rid
    if not (qdir / "run.json").exists():
        raise SystemExit(f"'{rid}' is not in the queue")
    run = load(qdir / "run.json")
    if run["status"] != "ready_for_human":
        raise SystemExit(f"'{rid}' has status '{run['status']}', only ready_for_human can be decided")
    if sha256(qdir / "candidate.json") != run.get("checkSha256"):
        raise SystemExit(f"'{rid}' candidate.json changed after the check; run the pipeline again")
    return qdir, run


def sheet(rid, queue_dir=QUEUE):
    qdir, run = ready(rid, queue_dir)
    r = load(qdir / "candidate.json")
    check = load(qdir / "check.json")
    verify = load(qdir / "verify.json")
    out = [
        f"{r['title']}  |  {r.get('koreanTitle')}  |  {r.get('romanizedTitle')}",
        f"id {r['id']}  mode {run.get('mode', 'add')}  revision {r['revision']}  profile {run['profile']}",
        f"serves {r['servings']}  prep {r.get('prepMinutes')} min  cook {r.get('cookMinutes')} min  total {r.get('totalMinutes')} min  {r['difficulty']}  categories {', '.join(r['categories'])}",
        f"allergens: {', '.join(r.get('allergens') or []) or 'none'}",
        "safety notes:",
        *[f"  - {n}" for n in r.get("safetyNotes") or []],
        "ingredients:",
    ]
    for g in r["ingredientGroups"]:
        for i in g["ingredients"]:
            sub = f"  (substitute: {i['substituteNote']})" if i.get("substituteNote") else ""
            out.append(f"  {i['amount']['display']:<18} {i['name']} / {i.get('koreanName')}{sub}")
    out.append("steps:")
    for s in r["steps"]:
        timer = f"timer {s.get('durationSeconds')}s" if s.get("timerRecommended") else None
        extra = [x for x in (s.get("temperature"), timer) if x]
        out.append(f"  {s['order']}. {s['displayText']}" + (f"  [{', '.join(extra)}]" if extra else ""))
        if s.get("safetyNote"):
            out.append(f"     safety: {s['safetyNote']}")
    if run.get("mode") == "fix":
        out.append("changes from the published revision:")
        show = lambda v: f"step '{v.get('displayText')}'" if isinstance(v, dict) else repr(v)
        out += [f"  {p}: {show(a)} -> {show(b)}" for p, a, b in diff(load(qdir / "original.json"), r)]
    out.append(f"checker: {'PASS' if check['ok'] else 'FAIL'}, {len(check['errors'])} errors, {len(check['warnings'])} warnings")
    out += [f"  warning {w['rule']} {w['path']}: {w['message']}" for w in check["warnings"]]
    out.append(f"verifier: {verify['verdict']}, {len(verify['issues'])} issues")
    out += [f"  - {i['path']}: {i['problem']} -> {i['fix']}" for i in verify["issues"]]
    out += [f"  checked: {c}" for c in verify["checked"]]
    fixed = [c for c in run["catches"] if c["fixed"]]
    out.append(f"agent run: {run.get('totalSeconds')} s, ${run.get('totalCostUsd')}, {len(fixed)}/{len(run['catches'])} catches fixed")
    return "\n".join(out)


def approve(rid, approver, queue_dir=QUEUE, approved_dir=APPROVED, at=None, review=None):
    qdir, run = ready(rid, queue_dir)
    at = at or now()
    recipe = load(qdir / "candidate.json")
    recipe["rightsStatus"] = "approved"
    recipe["editor"] = approver
    for s in recipe["sources"]:
        s["rightsStatus"] = "approved"
    verdict = load(qdir / "verify.json")["verdict"]
    approval = {"id": rid, "mode": run.get("mode", "add"), "revision": recipe["revision"], "approver": approver, "approvedAt": at, "checkSha256": run["checkSha256"], "verifyVerdict": verdict, **(review or {})}
    approved_dir.mkdir(parents=True, exist_ok=True)
    save(approved_dir / f"{rid}.json", recipe)
    save(approved_dir / f"{rid}.approval.json", approval)
    run["status"] = "approved"
    run["human"] = {"decision": "approve", "by": approver, "at": at, **(review or {})}
    save(qdir / "run.json", run)
    return approval


def reject(rid, approver, reason, queue_dir=QUEUE, at=None, review=None):
    qdir, run = ready(rid, queue_dir)
    run["status"] = "rejected"
    run["reason"] = f"human: {reason}"
    run["human"] = {"decision": "reject", "by": approver, "at": at or now(), "reason": reason, **(review or {})}
    save(qdir / "run.json", run)


def main():
    if len(sys.argv) not in (2, 4) or (len(sys.argv) == 4 and sys.argv[2] != "--note"):
        raise SystemExit('usage: python3.13 ops/approve.py <recipe-id> [--note "how the decision reached this terminal"]')
    rid = sys.argv[1]
    if not sys.stdin.isatty():
        raise SystemExit("approval needs a person typing at a terminal; piped or scripted input is refused")
    approver = subprocess.run(["git", "config", "user.name"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if not approver:
        raise SystemExit("set git config user.name first; it is recorded as the approver")
    print(sheet(rid))
    shown = time.monotonic()
    try:
        answer = input(f"\nType 'approve {rid}' or 'reject <reason>': ").strip()
    except EOFError:
        answer = ""
    review = {"reviewSeconds": round(time.monotonic() - shown, 1)}
    if len(sys.argv) == 4:
        review["note"] = sys.argv[3]
    if answer == f"approve {rid}":
        approve(rid, approver, review=review)
        print(f"approved by {approver}: ops/content/approved/{rid}.json")
    elif answer.startswith("reject ") and answer[7:].strip():
        reject(rid, approver, answer[7:].strip(), review=review)
        print(f"rejected by {approver}")
    else:
        raise SystemExit("no decision recorded")


if __name__ == "__main__":
    main()
