# YumYum recipe ops

An agent team that adds and repairs recipes in the live YumYum app (App Store id 6829632671) without an App Store update. Agents draft and verify. Code checks and publishes. A person approves every recipe before it ships, and a person cooks it before it reaches the production channel.

## Roles

| Step | Who | Tool | Output |
|---|---|---|---|
| Request | operator or `ops/requests.txt` | text file | dish name |
| Draft | drafting agent (`claude -p`, instructions `ops/agents/drafter.md`) | Read, write one candidate file, run `ops/check.py` | `ops/queue/<id>/candidate.json` |
| Code gate | `ops/check.py` | JSON Schema plus domain rules (`ops/rules.py`, profile) | `check.json` |
| Verify | verifying agent (`ops/agents/verifier.md`) | Read, doneness chart pinned from FSIS and FoodSafety.gov snapshots, `ops/check.py` | `verify.json`: approve, revise or reject |
| Approve | operator | `ops/approve.py <id>` (typed `approve <id>`) | `ops/content/approved/<id>.json` plus `.approval.json` |
| Publish | `ops/publish.py` | app's Dart contract validator, S3, smoke test | channel manifest, `ops/releases.jsonl` |
| Deliver | the app | SHA-256, size, schema and host checks, keeps the last good release | new catalog on the phone |
| Watch | GitHub Actions every 3 hours (`popo473056/yumyum-ref`, `content-monitor`), `ops/daily.py` at 09:05, and `ops/daily.py --monitor-only` from launchd every 3 hours at :47 | `ops/monitor.py`, heartbeat | email on failure |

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
python3.13 ops/preflight.py                      # before a live demo: Claude login, AWS read, channel, demo sample, phone release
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
| New recipe, agents end to end | 154 to 175 s, 0.49 to 0.62 USD at API list price (5 runs; Claude subscription in practice) |
| Repair of a shipped recipe | 30 to 150 s, 0.13 to 0.53 USD (12 recorded runs) |
| Cost cap per run | `--max-budget-usd 2` per agent call, at most 6 calls (2 verify rounds, each with a draft, one redraft when the checker fails, and a verify): 12 USD |
| Daily job | one draft per day, none while 3 drafts wait for a human (`MAX_WAITING`) or when `ops/requests.txt` has no unqueued line |
| Publish | 8.3 s first release (400 audio uploads), about 25 s with new lines voiced (57 recipes, 426 audio) |
| Throughput bound | the human: one approval and one test cook per recipe |
| First release on a phone | downloads all 400 seed audio files, about 15 MB, once |
