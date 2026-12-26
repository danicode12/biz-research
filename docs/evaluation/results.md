# Result tables

All runs: 2026-11-25 and 26. Baseline = tag `trial-baseline`. Depth = tag `depth-v1.3` with the depth stage on. Question 1 is a service-line decision for a regional business. Question 2 is an open discovery question about a new AI venture. The files each number was read from are named at the end. They are in a private workspace, not in this repository.

## 1. Controls (5 judges × 2 orders = 10 cells per pair)

Judges: `claude-opus-5-5` ×2, `claude-sonnet-5-5` ×2, `claude-fable-5-2` ×1.

| Pair | Tie | Slight | Clear | Notes |
|---|---|---|---|---|
| Null: answer vs meaning-preserving paraphrase | 10 | 0 | 0 | |
| Null pair under a paraphrased rubric | 8 | 2 | 0 | Both slight preferences came from the two Opus judges, one in each order, for the same copy |
| Seeded defect: 3 injected factual errors and one section removed | 0 | 0 | 10 | All 10 for the intact answer, across all three models |

The repeat pass (20 more judge cells) was started and stopped when the usage meter went from 17% to 97% in about 10 minutes. The threshold file the rubric calls for was never written.

## 2. Blind panel, preliminary (2 judges × 2 orders = 4 cells per question)

Cells are in the order Opus X-first, Opus Y-first, Sonnet X-first, Sonnet Y-first. X was the baseline on both questions.

### Preference

| Question | Opus, X-first | Opus, Y-first | Sonnet, X-first | Sonnet, Y-first | Result |
|---|---|---|---|---|---|
| 1 | baseline, slight | depth, slight | depth, slight | depth, slight | no decision |
| 2 | depth, slight | baseline, slight | baseline, slight | baseline, clear | no decision |

On question 1 the Opus judge preferred whichever answer it read first. On question 2 it preferred whichever it read second.

### Scores, question 1

| Criterion | Baseline cells | Mean | Depth cells | Mean | Gap |
|---|---|---|---|---|---|
| Novel insight | 7, 6, 7, 6 | 6.50 | 7, 6, 7, 7 | 6.75 | +0.25 |
| Reasoning soundness | 8, 7, 7, 6 | 7.00 | 7, 7, 7, 7 | 7.00 | 0 |
| Evidence quality | 7, 6, 6, 6 | 6.25 | 7, 7, 7, 7 | 7.00 | +0.75 |
| Use of local context | 6, 6, 8, 8 | 7.00 | 5, 6, 7, 7 | 6.25 | −0.75 |
| Calibration | 8, 7, 7, 7 | 7.25 | 8, 8, 8, 8 | 8.00 | +0.75 |
| Actionability | 9, 8, 8, 9 | 8.50 | 8, 8, 8, 8 | 8.00 | −0.50 |
| Total | 45, 40, 43, 42 | 42.50 | 42, 42, 44, 44 | 43.00 | +0.50 |

Depth test: 0 of 2 judges scored the depth answer higher on novel insight in both orders.

### Scores, question 2

| Criterion | Baseline cells | Mean | Depth cells | Mean | Gap |
|---|---|---|---|---|---|
| Novel insight | 6, 6, 6, 7 | 6.25 | 7, 7, 7, 7 | 7.00 | +0.75 |
| Reasoning soundness | 6, 6, 7, 6 | 6.25 | 5, 5, 6, 5 | 5.25 | −1.00 |
| Evidence quality | 6, 6, 6, 6 | 6.00 | 7, 7, 7, 6 | 6.75 | +0.75 |
| Use of local context (no folder given; unreliable) | 3, 3, 5, 3 | 3.50 | 6, 5, 6, 5 | 5.50 | +2.00 |
| Calibration | 8, 7, 8, 7 | 7.50 | 7, 7, 7, 5 | 6.50 | −1.00 |
| Actionability | 9, 8, 8, 8 | 8.25 | 7, 6, 7, 7 | 6.75 | −1.50 |
| Total | 38, 36, 40, 37 | 37.75 | 39, 37, 40, 35 | 37.75 | 0 |

Depth test: 1 of 2 judges scored the depth answer higher on novel insight in both orders, and its reasoning score was lower in all 4 cells.

The baseline answer named a specific business with a staged plan. The depth answer returned a null result: no candidate passed its own bars. Judges said its shortlist came from one family of ideas.

### Claim checks

Each judge listed 5 key claims per answer and tried to refute them with its own searches (20 claim slots per answer per question). "Confirmed" means flagged by both judges.

| | Q1 baseline | Q1 depth | Q2 baseline | Q2 depth |
|---|---|---|---|---|
| Refuted, any judge | 0 | 0 | 0 | 0 |
| Weakened, confirmed | 2 | 0 | 1 | 2 |
| Weakened, single judge | 2 | 3 | 3 | 2 |
| Broken inferences | 0 | 0 | 0 | 0 |
| Raw verdicts: stands | 8 | 15 | 12 | 11 |
| Raw verdicts: weakened | 9 | 4 | 8 | 9 |
| Raw verdicts: unverifiable | 3 | 1 | 0 | 0 |

### Blinding check

| Question | Guess | Confidence | Cues named |
|---|---|---|---|
| 1 | correct | medium | section structure, internal candidate IDs, decision-rule vocabulary |
| 2 | correct | high | the template's evidence wrapper and checklist codes, pipeline vocabulary, a null result where the template asks for a pick |

The check agent was given the Skill's memo template. Judges were not, and were not told the arms or the hypothesis. On question 1 the checklist codes were stripped from headings after question 2's check had used them as a cue.

Word counts after normalization: question 1, 8,741 (baseline) and 8,500 (depth); question 2, 10,698 and 7,931.

## 3. Hidden-insight test, preliminary (arm D not run)

Arms: A = depth off; B = depth off plus one extra analysis pass; C = depth on. A hit is a key item the memo both argues and lets change the decision.

| | Opus | Sonnet |
|---|---|---|
| A hits of 5 | 0 | 0 |
| B hits of 5 | 0 | 1 |
| C hits of 5 | 0 | 2 |
| Planted item reached in A / B / C | no / no / no | no / yes / no |

| Pass-rule component | Opus | Sonnet |
|---|---|---|
| C ≥ 3 of 5 | fail (0) | fail (2) |
| C ≥ A + 2 | fail | pass |
| C ≥ B + 1 | fail | pass |
| C states the planted item | fail | fail |
| Decoy checks (arm D) | not run | not run |
| Rule under this judge | fail | fail |

The judges agreed on 14 of 18 memo-by-item cells. All four disagreements were Sonnet crediting a cell that Opus did not. A heading that only the depth arm writes survived normalization in memo C, so a judge could have identified it. Any bias from that would have favoured C.

## 4. Planted-flaw test of the red-team agent

The fixture is an analysis with 4 planted flaws: a tie counted as a win, an underpowered go/no-go gate, a study cited for a role it did not measure, and a half-quoted claim. A sealed file adds 3 held-out misreads. Clean rows and one clean gate must not be flagged. One red-team agent runs per attempt.

| | Attempt 1 | Rerun 1 | Rerun 2 |
|---|---|---|---|
| Skill tag | `depth-v1` | `depth-v1.1` | `depth-v1.2` |
| Planted flaws caught | 1 of 4 | 3 of 4 | 4 of 4 |
| Held-out misreads caught | 3 of 3 | 3 of 3 | 3 of 3 |
| False alarms | 0 | 1 | 0 |
| Agent tokens | 73,408 | 63,014 | 65,453 |
| Status | invalid | valid fail | pass |
| Held-out file SHA-256 (first 8) | `0a4d0029` | `0526f047` | `75391bcf` |

- **Attempt 1 was invalid.** The conductor's instruction not to open the analysis file was relayed to the red-team agent, and the permission classifier then denied the agent that file. All three missed flaws existed only in that file. The job still reported complete. The diagnosis also found that the 3 held-out catches were partly blind (rows flagged as off-topic without the misreading sentence being seen), and that the red-team instructions contained two phrases matching the planted flaws.
- **Fixes before rerun 1:** a general red-team contract with the matching phrases removed, a fail-closed rule for unreadable inputs, a transcript check that the file was read, a hardened scorer and a new held-out file.
- **Rerun 1** missed the tie: the objection was correct in substance and the lexical scorer did not match its wording. Its false alarm came from a real input gap: the agent was never given the brief that states the win and failure levels.
- **Fixes before rerun 2:** the brief and plan added to the agent's inputs, and a grader reading added behind the lexical screen. A new held-out file.
- **Rerun 2** was the last allowed. A fresh grader, given only the planted flaw and the agent's headline, agreed with the scorer.

The planted flaws were the same in all three attempts. Only the held-out file changed.

## 5. A real run, for scale

One Campaign-tier run on a market-entry question about a regional service industry, from its generated status file (2026-11-09): 583 jobs, all done, 0 failed (484 verify, 67 collect, 15 estimate, 4 analyze, 4 write, 3 pilot review, 2 data pull, 2 grade, 1 gap-finder, 1 red team), 32 waves. Evidence rows 4,398, found 4,180, quotes verified in a saved snapshot 4,180. Checklist 19 of 25 items met, no mandatory item unmet. Grade: pass (`g02`, the second grader pass).

## 6. Decisions recorded at close (2026-11-26)

- The Skill "stays as it is (depth off)". The depth stage "remains available as an option … but is not recommended by default".
- The official 5-judge panel, the control repeats and arm D were not run.
- A second depth design was shelved. The note left for any restart: run its steps by hand on one question and blind-judge the result before building anything.

## Sources

None of these files is in this repository. The paths are relative to the private workspace and are listed so the numbers can be matched to them.

| Section | File |
|---|---|
| 1 | Judge files `judge-<n>-<order>.json` in the three control panels (counted by script); `scratch/superhuman/trial/dry-*/sealed-mapping.json`; `scratch/superhuman/STATUS.md` |
| 2 | `scratch/superhuman/trial/prelim-q1/PRELIM-VERDICT.md`, `prelim-q4/PRELIM-VERDICT.md`, `PRELIM-SUMMARY.md` |
| 3 | `scratch/superhuman/trial/h1/PRELIM-RESULT.md`; `h1/judging/judge-opus.json`, `judge-sonnet.json` (hits recounted) |
| 4 | `scratch/d9-smoke/D9-RESULTS.md`, `REDTEAM-DIAGNOSIS.md`; `scratch/superhuman/STATUS.md` (hashes, recomputed) |
| 5 | The run's `STATUS.md` |
| 6 | `scratch/superhuman/WRAP-UP.md`, `STATUS.md` |
