# Sizing and the interview

## Tiers
| Tier | When | Mechanism and agents | Verification |
|---|---|---|---|
| Quick | minutes to ~1 h; one question or a few related ones | the conductor launches 3–10 researchers with the Agent tool, plus 1–3 verifiers, a writer and a grader (SKILL.md §3) | scripted checks on every citation, and an independent verifier for every load-bearing claim |
| Deep | hours; a multi-part question | engine waves (`references/engine.md`): about 100–250 agents over many waves (the 2026-11-08 Deep run used 198), a pilot before every fan-out of 5+ jobs, a gap-finder between waves | all of Quick, plus an origin lens, adjudication of refuted claims, estimate ensembles, the source mix and a clean-context red team |
| Campaign | days; hundreds to thousands of agents | the same engine, wave after wave from the job files, pausing and resuming around usage limits | all of Deep, plus a stratified sample audit with a stated error bound and three adjudicators on contested claims |

Agent counts are starting estimates, not limits. Usage never limits scope: a long run pauses before a usage limit and resumes by itself when the window resets.

Recommend Quick when one or two sub-questions answer the decision; Deep when the decision is material and the question has several parts; Campaign when it spans many entities (competitors, municipios, documents) or needs days of collection. "Large Quick" (up to ~20 researchers, 3 gap rounds) remains an option between Quick and Deep.

**Engine parameters** (Deep and Campaign; PLAN.md's Engine line):
- `wave cap`: gap-finder rounds (collection passes) before the stop rule's cap fires; the last round's jobs still run. Typical: Deep 6–8, Campaign 20–40. With no number, or 0, it is 8 for Deep and 30 for Campaign. Usage never uses it up: it counts rounds, not waves.
- `usage per job`: the share of the 5-hour window one agent takes, as a percentage. It is 1.0% unless earlier runs measured otherwise (`usage.py show RUN` prints the measured value). 1.0% matches the live lesson that about 105 agents used up a 5-hour window.

**Job sizing:** every agent costs ~40k tokens of fixed overhead (about 120k on real verification work), so give each one substantial work. One researcher covers one sub-question in depth (about 10–20 searches). One verifier checks 5–10 claims.

## Interview (AskUserQuestion: at most 4 questions per call, 1–2 calls, about 3 at most)
Ask only what would change the plan. Pre-fill what the owner already said or what memory holds.
1. What decision will this research feed, and what are the alternatives?
2. Geography and time window?
3. What do you already know or have (documents in the project, numbers)?
4. Effort tier: recommend one, with a one-line reason.
5. Deliverable: an owner brief and a memo, always; xlsx model if money is involved (a report page is not available yet).
6. Anything to prefer or avoid (sources, assumptions)?

**Facts that would flip the answer** (the second call, once you have drafted the key questions): ask for the facts only the owner knows that could change the recommendation. For entering a segment: whether they already have accounts in it and how many, how many crews and licensed staff they have, the most they would invest and how long they would wait for it to pay back. For an acquisition: the price range and the financing. Offer "I don't know" as an answer: an unknown becomes a scenario, not a guess. Record every number the owner gives about their own business (the growth baseline too) in BRIEF.md's "Owner facts" entry (the deliverables cite it `[brief]`), and PLAN.md lists them under "Answers that would change the recommendation".


Write BRIEF.md in the owner's words. Unasked dimensions go into PLAN.md under Assumptions.

## Agent estimate (PLAN.md's "Estimated agents")
- Quick: one researcher per sub-question, one verifier per 8 load-bearing claims, a writer and a grader.
- Deep: about 20 agents per mandatory evidence item (about 5 researchers and 15 verifiers: an item gathers about 120 load-bearing rows, and a verifier checks 8), plus 5 per estimated quantity, plus about 15 for gap-finders, pilot reviews, the analyst, the red team and its checks, the writer and the grader. The M2 Deep run had 8 evidence items and 2 estimated quantities, and used 195 agents (128 of them verifiers) over about 3 hours.
- Campaign: the Deep figure per item, plus about 8 verifiers for the sample audit and two more adjudicators per refuted batch.
- Usage: that Deep run measured about 0.4% of the 5-hour window per agent. The plan's `usage per job` stays 1.0% unless earlier runs measured otherwise: pacing replaces it with the measured cost after the first wave.
