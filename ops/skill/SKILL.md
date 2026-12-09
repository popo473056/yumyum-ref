---
name: recipe-ops
description: Run the YumYum recipe ops loop (audit, draft, repair, approve, publish, monitor) from Claude Code. Use when asked to add a Korean dish to the app, repair a shipped recipe, publish approved recipes, roll back the channel, or check the live channel.
---

# Recipe ops

Run every command from the repository root. Read `ops/README.md` first.

## Loop

1. `python3.13 ops/pipeline.py audit` lists shipped recipes that break a rule. Pick one and run `python3.13 ops/pipeline.py fix <id>`, or run `python3.13 ops/pipeline.py add "<dish>"` for a new dish. Pass `--profile ops/profiles/<name>.json` for another user group.
2. Wait for `READY_FOR_HUMAN`. On `FAILED` or `REJECTED`, read `ops/queue/<id>/run.json` (`reason`, `catches`) and `verify.json`, then report the cause to the operator. Never edit `candidate.json` yourself.
3. Show the operator the review sheet: `python3.13 ops/approve.py <id>`. Only the operator types `approve <id>`. Never type it for them and never pipe it in.
4. After an approval, run `python3.13 ops/publish.py --dry-run`, then `python3.13 ops/publish.py --channel staging`. Report the `releaseId`.
5. Confirm with `python3.13 ops/monitor.py --manifest https://yum-content-apne2.s3.ap-northeast-2.amazonaws.com/staging/manifest.json`. On failure run `python3.13 ops/publish.py --rollback` and monitor again.

## Rules

- `production` needs `cookTestedAt`, which the operator fills in after cooking the dish. Do not publish to production otherwise.
- Do not change `ops/rules.py` to make a draft pass. A rule change needs its own test in `ops/test_rules.py` and the operator's agreement.
- Keep `.env` out of every output.

## Reuse elsewhere

Copy `ops/`, swap the seed bundle and JSON Schemas (`SEED`, `packages/content-contract/schema/`), write a profile for the new audience, and change `BUCKET` in `ops/publish.py`. The table in `ops/README.md` lists each edit point.
