# Rigor

## Labels
- FACT: the source states it, and the source is not the interested party.
- CLAIM: self-reported or vendor-reported (a company about itself, a market-research vendor).
- INFERENCE: we derived it (by calculation, analysis or judgment). Numbers come only from `calc.py`.
- UNKNOWN: we searched and did not find it. List the searches.

## Likelihood (ICD 203 bands, used for judgments and forecasts, not for sourced facts)
| Term | Range |
|---|---|
| almost no chance | 1–5% |
| very unlikely | 5–20% |
| unlikely | 20–45% |
| roughly even chance | 45–55% |
| likely | 55–80% |
| very likely | 80–95% |
| almost certain(ly) | 95–99% |

Write the term, its range and a point estimate: "likely (55–80%), ~70%". Never use "possible", "could" or "may" as a probability.

## Confidence (a separate sentence)
High, moderate or low, naming what drives it: source quality, agreement between independent origins, directness, and the assumptions it depends on. Example: "Confidence is moderate: two independent official series agree, but both stop in 2025."

Confidence follows the weakest load-bearing input. If the answer rests on a judgment number (`[J]`), a benchmark borrowed from another geography or customer universe, or a row no verifier supported, confidence is low unless independent evidence corroborates it. When parts of the answer differ, say so: "moderate on the industry trend, low on the go/no-go".

## Judgment numbers [J]
Numbers that are the analyst's own judgment (scenario ranges, indicator thresholds, estimates without a source) carry `[J]` right after the number or its unit words (`2–3% a year [J]`, `below 85 [J]`) and are justified in the same paragraph. `resolve.py` lists them for the grader instead of blocking delivery. Never mark a sourced fact `[J]`: it needs a ledger ID. ICD probability bands need no `[J]`.

## Habits
- Run a disconfirming search for every key question.
- Forecasts take the outside view first (base rate or reference class), then adjust for the specifics.
- Never average conflicting sources. Report both and explain the gap.
- Show growth over several base years and name the shocks (hurricanes, pandemic).
- Premortem for growth decisions: "It is 2 years later and this plan failed. Why?" List the reasons, then add indicators for them.
