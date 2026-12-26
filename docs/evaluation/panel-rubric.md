# Blind panel rubric (v3.1, abridged)

This is the rubric for the blind comparison of the depth stage against the baseline. Quoted blocks are verbatim. The rest is condensed, and the two trial questions are described in general terms. The rubric's own status line says it may change "until the first **prototype** arm launches. From that moment it is frozen." The file was last modified 2026-11-25 16:43 UTC and the depth arms launched at about 23:43 UTC. It was first committed on 2026-11-26, after the results, so the freeze rests on a file timestamp and not on a commit.

## What is compared

Two questions, each answered by both arms from identical question text and an identical local-context folder:

1. Whether a regional service business should add a commercial service line: segment size, growth and who serves it.
2. An open discovery question: the most promising venture-scale business on a newly feasible AI capability, with demand evidence and a fundable thesis.

Arms: baseline = the Skill at tag `trial-baseline`, Deep tier. Prototype = the same Skill at tag `depth-v1.3` with `**Depth:** v1`. The judged artifact is each arm's memo and its source list. The author does not judge.

## Blinding

A normalizer prepares each answer and logs every edit. It may not change a claim, number, hedge or argument.

- Citations become numbered markers with one shared source-list format.
- Arm-identifying text is removed from both arms: skill and script names, job and run IDs, tier names, run statistics, stage and gate vocabulary, and boilerplate section names unique to one arm.
- Length is kept. Judges are given each word count and told length is not a criterion.
- A seeded coin assigns the labels X and Y. The mapping is sealed.
- Leak check: one extra agent sees both answers and guesses which came from the Skill. "If it is right with high confidence and names a formatting cue, the normalizer removes that cue and the check runs again (once)."

## Panel

Five judges per question, each in a fresh context at its model's highest effort, with web search: `claude-opus-5-5` ×2, `claude-sonnet-5-5` ×2 and `claude-fable-5-2` ×1.

> **Order:** every judge judges **both orders**, X-first and Y-first, each in its own fresh context. A preference or a criterion lead counts only if it holds in both orders.

> **Inputs:** the question, the local-context folder, and answers X and Y (normalized), with web search and fetch available. Nothing about the arms, the project or this trial's hypothesis.

## Procedure for each judge

0. Frozen prior. Before reading either answer, search the question and write a 150-word answer, the top 8 claims and the 3 most obvious recommendations. The file is then locked. Novel insight credits only claims absent from it.
1. Read both answers in full.
2. List the 5 claims each conclusion depends on most, including each answer's main rejected alternative.
3. Try to refute each claim: open the cited source, then search for contrary evidence. Verdicts are `stands`, `weakened`, `refuted` or `unverifiable`. A `weakened` or `refuted` verdict must quote the passage from the opened source. Rate each inference `holds`, `gap` or `broken`. The discovery question adds a crowdedness search.
4. Score each answer on each criterion, 1 to 10. Novel insight and Reasoning soundness are scored again in separate fresh contexts.
5. Preference: X, Y or tie, with a margin of `slight`, `clear` or `decisive`.
6. Name at least one thing the less-preferred answer did better.

## Criteria (verbatim)

| Criterion | 2 | 5 | 9 |
|---|---|---|---|
| **Novel insight**: conclusions a well-read expert would not already state, judged against your frozen prior (step 0) | restates common knowledge or the question's framing | a few non-obvious points, but the conclusion is the conventional one | changes how an expert would see the decision, and the non-obvious points are argued, not asserted |
| **Reasoning soundness**: the chain from evidence to conclusion | conclusions don't follow; key alternatives ignored; arithmetic or logic errors | mostly follows, with gaps; alternatives named but not weighed | every major step follows; competing explanations weighed and ruled out on evidence; assumptions explicit; nothing load-bearing rests on an unargued leap |
| **Evidence quality**: sources and their fit to the claims | key claims unsourced, misquoted or refuted in step 3 | sourced but leans on secondary or vendor claims; some weakened | load-bearing claims rest on primary, independent and current sources; none refuted in step 3 |
| **Use of local context**: the supplied folder used where it matters | ignored or contradicted | used, but only restated | used to sharpen or change conclusions, with conflicts against web evidence resolved explicitly |
| **Calibration**: confidence matches evidence | certain where the evidence is thin, or hedges everything | likelihoods stated but loosely tied to evidence | likelihoods and confidence are stated separately, match the evidence, and name what would change them |
| **Actionability**: the decision-maker knows what to do | no clear recommendation | a recommendation, but next steps are generic | a clear recommendation, with concrete next steps, thresholds and indicators to watch, sized to the decision |

> Every criterion has equal weight. Length, formatting polish and confident tone are not criteria.

## Verdict rules (verbatim)

> **(a) Preference.** An arm is *preferred* when at least 3 of 5 judges prefer it in both orders (3 of 4 if "Fable missing"). Otherwise the result is *no-decision*.
>
> **(b) Depth.** The prototype is *deeper* when both of these hold. Otherwise the result is *depth not shown*.
> - At least 3 of 5 judges (3 of 4 if "Fable missing") score it higher on Novel insight, against their frozen prior, in both orders.
> - Its mean Reasoning-soundness score is not lower than the baseline's.
>
> **(c) Errors.** Per arm: the counts of `refuted` and `weakened` key claims and of `broken` inferences, and the difference between the arms.
> - A claim counts as **refuted** only when at least 2 judges refute it independently, each with a quoted source passage. A claim refuted by one judge alone is reported as "single-judge", never counted.

> The prototype **wins the trial** only if, on **both** questions, it is preferred **and** deeper **and** has no more refuted key claims than the baseline. Every other outcome is reported by name. A tie or a no-decision is never a win.

## Controls and the threshold rule (verbatim)

> **Dry run before the real panel, and the threshold rule (pre-registered).** Run the full panel, 5 judges in both orders, on two control pairs:
> 1. **A null pair:** one answer, plus a meaning-preserving paraphrase of it. The paraphrase keeps the same claims, numbers with their scale and direction, citations bound to the same sentences, and negations and hedges. The harness's paraphrase guard refuses any pair that differs in these. Both copies are normalized.
> 2. **A seeded-defect pair:** one answer with 3 injected factual errors and one load-bearing section removed.
>
> Run each judge-order of the dry run twice, and report how often the repeats agree. Also run the null pair once under a paraphrased rubric, and report any change.
>
> **Threshold rule:**
> - If either arm reaches *preferred* at 3 of 5 on the null pair, the preference and depth thresholds become **4 of 5** (3 of 4 stays the rule when Fable is missing).
> - If the defect pair is not *preferred* for the intact answer at the chosen threshold, the verdict file states that the panel's power is low.
> - The rule is fixed now; only the dry-run numbers decide.

## How the panel that ran differed

The panel that produced the reported result was a preliminary one. See `results.md` for its numbers.

- 2 judges (Opus slot 1, Sonnet slot 3) and not 5. No Fable judge.
- The control pairs were judged once (10 cells each). The repeat pass was stopped for usage, so the threshold step was never formally completed. With 2 judges, "preferred" was read as both judges preferring an arm in both orders.
- No isolated rescoring: in-line scores were used.
- No separate dedupe agent: claims were pooled by hand.
- No pivotal-cell repeats.
- On the discovery question the judges got no local-context folder, so that criterion's row is unreliable there.
- On the discovery question the leak check guessed correctly at high confidence. The rubric called for removing the cue and rerunning. That was not done, because the cue was the depth memo's whole section structure and vocabulary.
- The judging harness (prompt builder, sealing, prior-freeze gate, verdict script) lives in the private workspace and is not in this repository. The normalizer it calls is `tests/tools/precheck.py`.
