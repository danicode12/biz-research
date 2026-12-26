# Evaluation record

On 2026-11-25 and 26 I tested an optional "depth" stage (tag `depth-v1.3`) against the Skill without it (tag `trial-baseline`). I found no evidence that the stage made answers deeper; with two questions, two judges and the noise floor in section 4, the data cannot show more than that. It stays in the code, off by default. Claude Code built the harness and ran the agents under my direction. All graders were Claude models.

## 1. The questions

| Evaluation | Question |
|---|---|
| Blind panel | Do blind graders prefer the depth-stage answer, and score it higher on novel insight with reasoning no worse? |
| Hidden-insight test | Does the depth stage reach non-obvious implications of a shared evidence set that plain model samples miss? |
| Planted-flaw test | Does the red-team agent catch flaws it was not told about, without flagging clean rows? |

## 2. Fixed in advance

**Hidden-insight test.** Pass rule, arms, judge prompt and the SHA-256 of a sealed answer key went into one commit: `86ac6a0`, 2026-11-25 13:32:55 -0500, "H1: pre-registration (pass rule, arms, judge prompts, key hash)" (H1 was the working name of this test). Key hash: `b9bd0307…f9316d`. The first arm launched 75 minutes later. The key held 5 items that 0 of 5 plain model samples produced, plus 1 planted implication. A first draw was discarded because 5 of 5 plain samples produced all 8 of its items.

**Blind panel.** The rubric fixed six criteria (1 to 10 each), both reading orders per judge, a prior each judge froze before opening either answer, and a win rule: preferred, deeper, and no more refuted claims, on both questions. It was last edited seven hours before the first depth arm launched. That rests on a file timestamp. The rubric was not committed until the project closed.

**Controls** (5 judges, 2 orders, 10 cells each, run before the trial judging):

| Control pair | Expected | Result |
|---|---|---|
| Answer vs meaning-preserving paraphrase | tie | 10 of 10 ties |
| Same pair, paraphrased rubric | tie | 8 of 10 ties, 2 slight preferences |
| Answer vs copy with 3 injected errors and one section removed | intact preferred | 10 of 10, all "clear" |

**Planted-flaw test.** 4 planted flaws, 3 held-out misreads in a sealed file hashed before each run, clean rows that must not be flagged, and a cap of two reruns.

## 3. Results

**Blind panel: a tie.** Two judges (one Opus, one Sonnet), two orders, two questions. Mean total of 60:

| Question | Baseline | Depth | Preference | Deeper? |
|---|---|---|---|---|
| Service-line decision for a regional business | 42.50 | 43.00 | no decision; 1 of 2 judges for depth, all margins slight | not shown: novel insight 6.50 vs 6.75, reasoning 7.00 vs 7.00 |
| Open discovery question (new AI venture) | 37.75 | 37.75 | no decision; 1 of 2 judges for baseline | not shown: novel insight +0.75, reasoning −1.00 in all 4 cells |

On both questions the Opus judge's preference flipped with reading order. No claim was refuted. Depth had fewer claims confirmed as overstated on the first question (0 vs 2) and more on the second (2 vs 1). The baseline led on actionability on both (+0.50, +1.50). On the discovery question the depth arm returned a null result where the question asked for a pick.

**Hidden-insight test: failed.** Hits out of 5, arms relabelled blind:

| Judge | Depth off | Depth off + one extra pass | Depth on | Planted item reached |
|---|---|---|---|---|
| Opus | 0 | 0 | 0 | by none |
| Sonnet | 0 | 1 | 2 | by the extra-pass arm only |

The rule needed depth-on to reach 3 of 5 and the planted item under both judges.

**Planted-flaw test: passed on the third and last allowed attempt, after two tuning rounds on the same four planted flaws.** The agent's instructions and the scorer were both changed between attempts (section 5), so the pass shows a regression test that now passes, not that the red team generalises.

| Run | Planted caught | Held-out caught | False alarms | Status |
|---|---|---|---|---|
| 1 | 1 of 4 | 3 of 3 | 0 | invalid: the agent was denied the file under attack, yet the job reported complete |
| 2 | 3 of 4 | 3 of 3 | 1 | fail |
| 3 | 4 of 4 | 3 of 3 | 0 | pass |

Each rerun used a new held-out file.

## 4. What this does not show

- **Sample size.** Two questions, two judges, one held-out question, one fixture with 7 items. I chose not to run the planned 5-judge panel or the decoy arm.
- **Noise floor.** Cells scoring the same answer differed by up to 5 points of 60. Mean gaps of 0.50 and 0 cannot be told apart from that. The control repeats were stopped for usage, so repeat agreement was never measured.
- **Blinding leaked.** A check agent given the Skill's memo template identified the arms, at high confidence on one question and medium on the other. In the hidden-insight test a section heading marked the depth memo. Judges were not told the arms or the hypothesis.
- **Shortcuts in the preliminary panel.** No isolated rescoring, no pivotal repeats, claims pooled by hand.
- **One model family** generated and graded everything.
- **The hidden-insight key was not validated.** Its items were written by a model and kept because no plain sample produced them. Nobody checked that they were true, derivable from the evidence or relevant to the decision, and the Opus judge scored every arm 0. The test may not have been passable, so its fail says as much about the key as about the stage.
- **The red-team pass followed two fix rounds** on the same four planted flaws. Only the held-out items were fresh, and they were caught 3 of 3 even in run 1, where the agent could not open the analysis, so at that point they did not discriminate. One agent run per attempt, no repeats.
- **No baseline and no test-retest.** Nothing here compares the Skill with a single Claude session or a human analyst. Run-to-run variation was not measured; the one informal comparison is in the [example's README](../examples/commercial-termite-san-juan/README.md).
- **Not checkable from here.** The commit, the sealed key, the judging harness and the judges' output files are in a private workspace. This repository holds the text and the hashes.

## 5. What changed

- The depth stage ships off by default (`**Depth:** v1` in a plan turns it on).
- A larger second design was shelved before it was built.
- Red-team contract: fixture-specific hints removed, fail closed on an unreadable input, brief and plan added as inputs. The lexical scorer got a grader reading behind it.

## 6. Inspect

| What | Where |
|---|---|
| Pass rule, judge prompt, arms, hashes | [evaluation/preregistration.md](evaluation/preregistration.md) |
| Rubric, win rule, control rule | [evaluation/panel-rubric.md](evaluation/panel-rubric.md) |
| Per-cell scores, source of each number | [evaluation/results.md](evaluation/results.md) |
| Normalizer, labels, hash check, verdict code | `tests/tools/precheck.py` |
| Planted-flaw fixture, scorer, key | `tests/tools/redteam_fixture.py`, `tests/fixtures/depth/redteam-key.json` |
| Red-team contract | `references/depth-modes.md`, `depth-redteam` |

For scale, one real run of the Skill finished 583 jobs with 4,398 evidence rows, 4,180 of them with a quote verified against a saved page (the check is applied when a row is added, so found rows pass it by construction).
