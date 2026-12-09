# YumYum recipe ops

An agent team that adds and repairs recipes in the live YumYum app (App Store id 6829632671) without an App Store update. Agents draft and verify. Code checks and publishes. A person approves every recipe before it ships, and a person cooks it before it reaches the production channel.

## Roles

| Step | Who | Tool | Output |
|---|---|---|---|
| Request | operator or `ops/requests.txt` | text file | dish name |
| Draft | drafting agent (`claude -p`, instructions `ops/agents/drafter.md`) | Read, write one candidate file, run `ops/check.py` | `ops/queue/<id>/candidate.json` |
| Code gate | `ops/check.py` | JSON Schema plus domain rules (`ops/rules.py`, profile) | `check.json` |
| Verify | verifying agent (`ops/agents/verifier.md`) | Read, public food-safety sites, `ops/check.py` | `verify.json`: approve, revise or reject |
| Approve | operator | `ops/approve.py <id>` (typed `approve <id>`) | `ops/content/approved/<id>.json` plus `.approval.json` |
| Publish | `ops/publish.py` | app's Dart contract validator, S3, smoke test | channel manifest, `ops/releases.jsonl` |
| Deliver | the app | SHA-256, size, schema and host checks, keeps the last good release | new catalog on the phone |
| Watch | GitHub Actions every 3 hours (`popo473056/yumyum-ref`, `content-monitor`) and `ops/daily.py` at 09:05 | `ops/monitor.py`, heartbeat | email on failure |

Channels: `staging` needs the code gate, the verifier and a human approval. `production` also needs `cookTestedAt` on every agent recipe, which only a person who cooked it can fill in.

## Quick start

Requirements: macOS with `say`, Python 3.13 with `boto3`, Dart 3, Claude Code logged in (`claude -p` works), AWS keys for the `yum-` resources in `.env` (see `.env.example` at the repository root).

```sh
python3.13 ops/pipeline.py audit                 # check every shipped recipe, list defects
python3.13 ops/pipeline.py add "Dakgalbi"        # draft, gate, verify a new dish
python3.13 ops/pipeline.py fix samgyetang        # repair a shipped recipe the audit flagged
python3.13 ops/pipeline.py status                # queue with status
python3.13 ops/approve.py dakgalbi               # read the sheet, type: approve dakgalbi
python3.13 ops/publish.py --dry-run              # build and validate the bundle
python3.13 ops/publish.py --channel staging      # upload, swap the manifest, smoke test
python3.13 ops/publish.py --rollback             # point the channel back at the previous release
python3.13 ops/monitor.py --manifest https://yum-content-apne2.s3.ap-northeast-2.amazonaws.com/staging/manifest.json
```

Tests: `python3.13 -m unittest ops/test_rules.py ops/test_pipeline.py ops/test_publish.py ops/test_daily.py`.

## Reuse for another user group or another dataset

| To change | Edit | Example in this repo |
|---|---|---|
| User group (diet, locale, banned ingredients, doneness floors) | a profile JSON, passed with `--profile` | `ops/profiles/vegan.json`: no anchovy stock, fish sauce, salted shrimp, oyster sauce, beef stock powder |
| Recipe dataset and format | `SEED` in `ops/pipeline.py` and `ops/publish.py`, JSON Schemas in `packages/content-contract/schema/` | `apps/mobile/assets/seed/en-US.json` |
| Domain rules | `ops/rules.py` (one function per rule family) and `ops/agents/*.md` | USDA doneness, Revised Romanization, allergens |
| Delivery bucket | `BUCKET`, `REGION` in `ops/publish.py`, URL in `ops/daily.py` and the monitor workflow | `yum-content-apne2` |

The Claude Code skill `ops/skill/SKILL.md` tells an agent how to run the whole loop.

## Limits (measured 2026-12-09)

| Item | Value |
|---|---|
| New recipe, agents end to end | about 175 s, 0.62 USD at API list price (Claude subscription in practice) |
| Repair of a shipped recipe | about 142 s, 0.50 USD |
| Cost cap per agent call | `--max-budget-usd 2` |
| Publish | 8.3 s first release (400 audio uploads), 3.5 s after |
| Throughput bound | the human: one approval and one test cook per recipe |
| First release on a phone | downloads all 400 seed audio files, about 15 MB, once |
