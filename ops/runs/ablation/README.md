# Ablation: the same model without the domain rules

2026-12-09. Model `sonnet` through `claude -p`, no tools, system prompt "You write recipes for a cooking app.", user prompt: write Samgyetang as one JSON object in the shape of the seed recipe `galbi-jjim` (shown in full). No drafter instructions, no checker loop, no verifier. 30.2 s, 0.0697 USD at list price.

| Check | Result on `samgyetang-no-rules.json` |
|---|---|
| `ops/check.py` (schema first) | `schema $.steps[2].speechText: longer than 200` |
| `ops/rules.py` on the same draft (`samgyetang-no-rules.rules.json`) | `safety.wash-raw-meat steps[1]` ("Rinse the chickens inside and out under cold water", USDA FSIS advises against washing raw poultry); `profile.category` twice (`soup`, `poultry` are not app categories) |

The same dish through the pipeline (`ops/queue/samgyetang/`, repair of the shipped recipe) passed the checker and, after one revise round, the verifier: thigh and stuffing at 165°F (74°C), checked after lifting the hen out of the pot.

The shipped bundle itself is the larger ablation: the 55 recipes written before these rules existed carry 17 rule errors in 11 recipes (`python3.13 ops/pipeline.py audit`).
