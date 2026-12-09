import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPS = ROOT / "ops"
QUEUE = OPS / "queue"
REQUESTS = OPS / "requests.txt"
SEED = ROOT / "apps" / "mobile" / "assets" / "seed" / "en-US.json"
DEFAULT_PROFILE = "ops/profiles/default.json"
EXAMPLES = ("galbi-jjim", "sigeumchi-namul")
MAX_VERIFY_ROUNDS = 2
SOURCE_DOMAINS = ("www.fsis.usda.gov", "fsis.usda.gov", "www.foodsafety.gov", "www.cdc.gov", "www.fda.gov", "www.korean.go.kr", "korean.go.kr")
READ_RULES = ["Read(./ops/**)", "Read(./packages/content-contract/schema/**)"]
CHECK_RULE = "Bash(python3.13 ops/check.py:*)"
VERIFY_SCHEMA = {
    "type": "object",
    "required": ["verdict", "issues", "checked"],
    "properties": {
        "verdict": {"enum": ["approve", "revise", "reject"]},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["path", "problem", "fix", "source"],
                "properties": {k: {"type": "string"} for k in ("path", "problem", "fix", "source")},
            },
        },
        "checked": {"type": "array", "items": {"type": "string"}},
    },
}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def recipe_id(name):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\(.*?\)", " ", name).lower()).strip("-")[:64].strip("-")


def next_request(requests_path=REQUESTS, queue_dir=QUEUE):
    for line in Path(requests_path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and recipe_id(line) and not (Path(queue_dir) / recipe_id(line)).exists():
            return line
    return None


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in list(a) + [k for k in b if k not in a]:
            yield from diff(a.get(k), b.get(k), f"{path}.{k}" if path else k)
    elif isinstance(a, list) and isinstance(b, list) and a and b and all(isinstance(x, dict) and "id" in x for x in a + b):
        old, kept = {x["id"]: x for x in a}, {y["id"] for y in b}
        for i, y in enumerate(b):
            yield from diff(old.get(y["id"]), y, f"{path}[{i}]")
        for x in a:
            if x["id"] not in kept:
                yield f"{path}[id={x['id']}]", x, None
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from diff(x, y, f"{path}[{i}]")
    elif a != b:
        yield path, a, b


def fix_findings(original, candidate):
    rid = original["id"]
    rev = original.get("revision", 1) + 1
    out = []
    if candidate.get("id") != rid:
        out.append({"rule": "fix.id", "path": "id", "message": f"a repair must keep id '{rid}'"})
    if candidate.get("revision") != rev:
        out.append({"rule": "fix.revision", "path": "revision", "message": f"revision must be {rev}, got {candidate.get('revision')}"})
    units = [(k, original.get(k), candidate.get(k), f"{rid}-r{rev}-{suffix}") for k, suffix in (("introSpeech", "intro"), ("ingredientSpeech", "ingredients"))]
    old_steps = {s.get("id"): s for s in original.get("steps") or []}
    for i, s in enumerate(candidate.get("steps") or []):
        units.append((f"steps[{i}]", old_steps.get(s.get("id")), s, f"{rid}-r{rev}-step-{s.get('order')}"))
    for path, old, new, fresh in units:
        same = bool(old) and old.get("speechText") == (new or {}).get("speechText")
        want = old.get("audioId") if same else fresh
        if (new or {}).get("audioId") != want:
            state = "unchanged" if same else "changed"
            out.append({"rule": "fix.audio-id", "path": f"{path}.audioId", "message": f"speechText {state}, audio id must be '{want}'"})
    return out


def say(run, text):
    print(f"[{run['id']}] {text}", flush=True)


def next_round(run, stage):
    return 1 + sum(1 for s in run["stages"] if s["stage"] == stage)


def claude(prompt, agent, tools, allowed, model, schema=None):
    cmd = [
        "claude", "-p", prompt,
        "--system-prompt-file", str(OPS / "agents" / f"{agent}.md"),
        "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
        "--output-format", "json", "--model", model, "--max-budget-usd", "2",
        "--tools", ",".join(tools), "--allowedTools", *allowed,
        "--disallowedTools", "Read(./.env*)", "--permission-mode", "dontAsk",
    ]
    if schema:
        cmd += ["--json-schema", json.dumps(schema)]
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=1200)
        return json.loads(p.stdout)
    except subprocess.TimeoutExpired:
        return {"is_error": True, "result": "timed out after 1200 s"}
    except ValueError:
        return {"is_error": True, "result": (p.stderr or p.stdout)[-500:]}


def agent_stage(run, qdir, stage, prompt, tools, allowed, schema=None):
    rnd = next_round(run, stage)
    say(run, f"-> {stage:<6} r{rnd}  started")
    start, t0 = now(), time.monotonic()
    out = claude(prompt, "drafter" if stage == "draft" else "verifier", tools, allowed, run["model"], schema)
    usage = out.get("usage") or {}
    entry = {
        "stage": stage, "round": rnd, "start": start, "end": now(), "seconds": round(time.monotonic() - t0, 1),
        "model": run["model"], "total_cost_usd": out.get("total_cost_usd", 0),
        "usage": {k: usage.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")},
        "num_turns": out.get("num_turns"), "is_error": bool(out.get("is_error")),
        "permission_denials": [f"{d.get('tool_name')} {json.dumps(d.get('tool_input'), ensure_ascii=False)[:160]}" for d in out.get("permission_denials") or []],
    }
    if stage == "verify":
        entry["output"] = out.get("structured_output")
        entry["is_error"] = entry["is_error"] or not isinstance(entry["output"], dict)
    entry["result"] = str(out.get("result", ""))[-1500:]
    run["stages"].append(entry)
    save(qdir / "run.json", run)
    say(run, f"<- {stage:<6} r{rnd}  {'ERROR' if entry['is_error'] else 'done'} in {entry['seconds']:.0f}s, ${entry['total_cost_usd']:.3f}, {entry['num_turns']} turns")
    return entry


def run_check(path, profile):
    p = subprocess.run(["python3.13", "ops/check.py", str(path), "--profile", profile], cwd=ROOT, capture_output=True, text=True)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"ok": False, "errors": [{"rule": "check.crash", "path": "", "message": (p.stderr or p.stdout)[-500:]}], "warnings": []}


def resolve(run, by, still_open):
    for c in run["catches"]:
        if c["by"] in by and c["fixed"] is None:
            c["fixed"] = c["key"] not in still_open


def gate(run, qdir):
    rnd = next_round(run, "check")
    start, t0 = now(), time.monotonic()
    cand = qdir / "candidate.json"
    result = run_check(cand, run["profile"])
    if run["mode"] == "fix" and cand.exists():
        extra = fix_findings(load(qdir / "original.json"), load(cand))
        result["errors"] += extra
        result["ok"] = result["ok"] and not extra
    save(qdir / "check.json", result)
    run["checkSha256"] = sha256(cand) if cand.exists() else None
    keys = {f"{e['rule']} {e['path']}" for e in result["errors"]}
    resolve(run, ("check", "audit"), keys)
    for e in result["errors"]:
        run["catches"].append({"by": "check", "round": rnd, "key": f"{e['rule']} {e['path']}", "problem": e["message"], "fixed": None})
    run["stages"].append({"stage": "check", "round": rnd, "start": start, "end": now(), "seconds": round(time.monotonic() - t0, 1), "ok": result["ok"], "errors": len(result["errors"]), "warnings": len(result["warnings"])})
    save(qdir / "run.json", run)
    verdict = "PASS" if result["ok"] else "FAIL"
    say(run, f"<- check  r{rnd}  {verdict} ({len(result['errors'])} errors, {len(result['warnings'])} warnings)")
    for e in result["errors"][:6]:
        say(run, f"     {e['path'] or e['rule']}: {e['message'][:110]}")
    return result


def lines(items):
    return "\n".join(f"- {json.dumps(i, ensure_ascii=False)}" for i in items)


def draft_prompt(run, qdir, feedback):
    rel = qdir.relative_to(ROOT)
    head = [f"Recipe id: {run['id']}", f"Candidate path: {rel}/candidate.json", f"Profile path: {run['profile']}", f"Timestamp: {now()} (today is {now()[:10]})"]
    if run["mode"] == "fix":
        head = ["Mode: repair", f"Original path: {rel}/original.json", f"New revision: {run['revision']}"] + head
    else:
        cats = ", ".join(f"{c['id']} ({c['title']})" for c in load(SEED)["categories"])
        head = ["Mode: new recipe", f"Dish: {run['dish']}"] + head + [f"Examples path: {rel}/examples.json", f"Category ids: {cats}"]
    if feedback:
        head.append("Fix every item below in the candidate file, then run the check again:\n" + lines(feedback))
    return "\n".join(head)


def draft(run, qdir, feedback):
    allowed = READ_RULES + [f"Edit(./{qdir.relative_to(ROOT)}/candidate.json)", CHECK_RULE]
    entry = agent_stage(run, qdir, "draft", draft_prompt(run, qdir, feedback), ["Read", "Write", "Bash"], allowed)
    return not entry["is_error"] and (qdir / "candidate.json").exists()


def draft_and_gate(run, qdir, feedback):
    if not draft(run, qdir, feedback):
        return False
    result = gate(run, qdir)
    if result["ok"]:
        return True
    return draft(run, qdir, result["errors"]) and gate(run, qdir)["ok"]


def verify(run, qdir, previous):
    rel = qdir.relative_to(ROOT)
    prompt = [f"Candidate path: {rel}/candidate.json", f"Check path: {rel}/check.json", f"Profile path: {run['profile']}"]
    if run["mode"] == "fix":
        changed = [p for p, _, _ in diff(load(qdir / "original.json"), load(qdir / "candidate.json"))]
        prompt = ["Mode: repair", f"Original path: {rel}/original.json"] + prompt
        prompt += ["Findings the repair had to fix:\n" + lines(run["findings"]), "Changed paths (computed by the pipeline):\n" + "\n".join(changed)]
    else:
        prompt = ["Mode: new recipe", f"Dish: {run['dish']}"] + prompt
    if previous:
        prompt.append("Your issues from the previous round (confirm each is fixed):\n" + lines(previous))
    allowed = READ_RULES + [CHECK_RULE] + [f"WebFetch(domain:{d})" for d in SOURCE_DOMAINS]
    entry = agent_stage(run, qdir, "verify", "\n".join(prompt), ["Read", "WebFetch", "Bash"], allowed, VERIFY_SCHEMA)
    out = entry.get("output")
    if entry["is_error"]:
        return None
    save(qdir / "verify.json", out)
    resolve(run, ("verify",), {i["path"] for i in out["issues"]})
    if out["verdict"] == "revise":
        for i in out["issues"]:
            run["catches"].append({"by": "verify", "round": entry["round"], "key": i["path"], "problem": i["problem"], "fixed": None})
    save(qdir / "run.json", run)
    say(run, f"   verdict: {out['verdict'].upper()}, {len(out['issues'])} issues")
    for i in out["issues"][:6]:
        say(run, f"     {i['path']}: {i['problem'][:110]}")
    return out


def finish(run, qdir, status, reason=""):
    for c in run["catches"]:
        if c["fixed"] is None:
            c["fixed"] = False
    run["status"], run["reason"], run["finishedAt"] = status, reason, now()
    started = datetime.strptime(run["startedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    run["totalSeconds"] = round((datetime.now(timezone.utc) - started).total_seconds())
    run["totalCostUsd"] = round(sum(s.get("total_cost_usd", 0) for s in run["stages"]), 4)
    save(qdir / "run.json", run)
    fixed = sum(1 for c in run["catches"] if c["fixed"])
    say(run, f"== {status.upper()} in {run['totalSeconds']:.0f}s, total ${run['totalCostUsd']:.3f}, catches {fixed}/{len(run['catches'])} fixed{'  (' + reason + ')' if reason else ''}")
    if status == "ready_for_human":
        say(run, f"   next: python3.13 ops/approve.py {run['id']}")
    return 0 if status == "ready_for_human" else 1


def process(run, qdir):
    feedback = run.get("findings")
    previous = None
    for vround in range(1, MAX_VERIFY_ROUNDS + 1):
        if not draft_and_gate(run, qdir, feedback):
            return finish(run, qdir, "failed", "draft did not pass the code gate")
        out = verify(run, qdir, previous)
        if out is None:
            return finish(run, qdir, "failed", "verifier error")
        if out["verdict"] == "approve":
            return finish(run, qdir, "ready_for_human")
        if out["verdict"] == "reject":
            return finish(run, qdir, "rejected", "verifier rejected the draft")
        feedback = previous = out["issues"]
    return finish(run, qdir, "failed", f"verifier still asks for revisions after {MAX_VERIFY_ROUNDS} rounds")


def new_run(rid, mode, profile, model, **extra):
    return {"id": rid, "mode": mode, "profile": profile, "model": model, "status": "running", "startedAt": now(), "stages": [], "catches": [], **extra}


def seed_recipes():
    return {r["id"]: r for r in load(SEED)["recipes"]}


def add(name, profile, model):
    rid = recipe_id(name)
    if not rid:
        sys.exit(f"cannot derive a recipe id from '{name}', give the romanized name")
    if rid in seed_recipes():
        sys.exit(f"'{rid}' is already in the seed bundle; use: python3.13 ops/pipeline.py fix {rid}")
    qdir = QUEUE / rid
    if qdir.exists():
        sys.exit(f"'{rid}' is already queued ({load(qdir / 'run.json').get('status') if (qdir / 'run.json').exists() else 'no run.json'})")
    qdir.mkdir(parents=True)
    seed = seed_recipes()
    save(qdir / "examples.json", [seed[i] for i in EXAMPLES])
    run = new_run(rid, "add", profile, model, dish=name)
    save(qdir / "run.json", run)
    say(run, f"== new recipe '{name}' (profile {profile}, model {model})")
    return process(run, qdir)


def fix(rid, profile, model):
    original = seed_recipes().get(rid)
    if original is None:
        sys.exit(f"'{rid}' is not in the seed bundle")
    qdir = QUEUE / rid
    if qdir.exists():
        sys.exit(f"'{rid}' is already queued; remove {qdir} to start over")
    qdir.mkdir(parents=True)
    save(qdir / "original.json", original)
    findings = run_check(qdir / "original.json", profile)["errors"]
    if not findings:
        shutil.rmtree(qdir)
        sys.exit(f"'{rid}' passes the checker; nothing to fix")
    run = new_run(rid, "fix", profile, model, baseRevision=original.get("revision", 1), revision=original.get("revision", 1) + 1, findings=findings)
    run["catches"] = [{"by": "audit", "round": 0, "key": f"{e['rule']} {e['path']}", "problem": e["message"], "fixed": None} for e in findings]
    save(qdir / "run.json", run)
    say(run, f"== repair of seed recipe, revision {run['baseRevision']} -> {run['revision']}, {len(findings)} findings")
    for e in findings:
        say(run, f"     {e['path']}: {e['message'][:110]}")
    return process(run, qdir)


def audit(profile):
    sys.path.insert(0, str(OPS))
    import check
    recipes = load(SEED)["recipes"]
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for r in recipes:
            path = Path(tmp) / f"{r['id']}.json"
            save(path, r)
            rows += [(r["id"], e["rule"], e["path"]) for e in check.check_file(path, ROOT / profile)["errors"]]
    for row in rows:
        print("  ".join(row))
    print(f"{len(rows)} errors in {len({r[0] for r in rows})} of {len(recipes)} seed recipes")
    return 1 if rows else 0


def status(queue_dir=QUEUE):
    for run_path in sorted(Path(queue_dir).glob("*/run.json")):
        r = load(run_path)
        cost = sum(s.get("total_cost_usd", 0) for s in r.get("stages", []))
        verdicts = [s["output"]["verdict"] for s in r.get("stages", []) if s["stage"] == "verify" and s.get("output")]
        print(f"{r['id']:<24} {r.get('mode', 'add'):<4} {r['status']:<16} verifier={'/'.join(verdicts) or '-':<16} ${cost:.3f}  {r.get('finishedAt') or r['startedAt']}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pipeline.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("add", "next", "fix"):
        p = sub.add_parser(cmd)
        if cmd == "add":
            p.add_argument("name")
        if cmd == "fix":
            p.add_argument("id")
        p.add_argument("--profile", default=DEFAULT_PROFILE)
        p.add_argument("--model", default="sonnet")
    sub.add_parser("audit").add_argument("--profile", default=DEFAULT_PROFILE)
    sub.add_parser("status")
    args = parser.parse_args(argv)
    if args.cmd == "add":
        return add(args.name, args.profile, args.model)
    if args.cmd == "next":
        name = next_request()
        if not name:
            sys.exit("every line in ops/requests.txt is already queued")
        return add(name, args.profile, args.model)
    if args.cmd == "fix":
        return fix(args.id, args.profile, args.model)
    if args.cmd == "audit":
        return audit(args.profile)
    return status()


if __name__ == "__main__":
    sys.exit(main())
