# biz-research

![tests](https://github.com/danicode12/biz-research/actions/workflows/tests.yml/badge.svg)

Ask an LLM a business question ("should we add this service line?") and it returns market sizes and growth rates with no way to check where they came from. `biz-research` is a Claude Code Skill that runs the question as a pipeline of agents and scripts in which every number in the answer must point to a quote found in a saved copy of its source. One optional stage was tested against the Skill without it, and I found no evidence that it improved the answers; those results are below.

I built this because I was making real decisions on research an LLM had written, and I could not trace its numbers back to anything. I wanted every figure to arrive with the sentence it came from. Testing it taught me something I did not expect: the "depth" stage I had put the most work into did not beat the pipeline without it, so it now ships switched off by default.

Built and used privately from early November 2026, over more than 70 hours of research runs, before this public release ([About this history](#about-this-history)).

## What a run looks like

[`examples/commercial-termite-san-juan/`](examples/commercial-termite-san-juan/) holds files from one real run (2026-11-25) on whether a pest control company should add commercial termite contracts in the San Juan metro. It ran 208 jobs in 22 waves (35 collect, 146 verify, 27 others) and took 2 h 22 min from plan approval to delivery. The run was one arm of an evaluation, so the interview answers and the plan approval came from a prepared answer sheet, not a live user. The ledger has 1,674 evidence rows citing 369 URLs; 1,532 are marked found, and the quote-in-saved-page check passed on all 1,532. That figure is true by construction: `scripts/ledger_add.py` refuses a found row whose quote is not in the saved page. Verifiers marked 1,038 rows supported, 75 partial, 2 contradicted and 559 unverified. The first grader pass failed with 7 critical findings, including a brief that overstated a competitor's hold on national accounts ([`examples/commercial-termite-san-juan/verification/g01.grade.json`](examples/commercial-termite-san-juan/verification/g01.grade.json)). After a rewrite, the second pass passed. The answer was a conditional yes at low confidence. No Puerto Rico price data was found.

## Was it tested?

Two evaluations compare an optional "depth" stage with the Skill without it; one tests the red-team agent. Full record: [`docs/evaluation.md`](docs/evaluation.md).

| Evaluation | Result | What it does not show |
|---|---|---|
| Blind panel: 2 judges, 2 orders, 2 questions | A tie. Mean total of 60: 42.50 baseline vs 43.00 depth on one question, 37.75 vs 37.75 on the other. | Cells scoring the same answer differed by up to 5 points of 60, so these gaps cannot be told apart from noise. |
| Hidden-insight test: sealed key, rule fixed in advance | Failed. Depth-on hit 0 of 5 under the Opus judge and 2 of 5 under the Sonnet judge. The rule needed 3 of 5 and the planted item under both. | One held-out question, and a section heading marked the depth memo. The key items were never checked as reachable from the evidence, and the Opus judge scored every arm 0, so the test may not have been passable. |
| Planted-flaw test of the red team | Passed on the third and last allowed attempt, after two tuning rounds on the same planted flaws. Run 1 invalid, run 2 failed (3 of 4 planted, 1 false alarm), run 3 caught 4 of 4 planted and 3 of 3 held-out with 0 false alarms. | The agent's instructions and the scorer were both changed between attempts, so this is a regression test that now passes, not evidence that the red team generalises. Only the held-out items were fresh. |

All graders were Claude models. The depth stage stays in the code, off by default.

## How it works

1. Interview and one plan approval: `SKILL.md` §1–2, `templates/PLAN.md`.
2. Collection waves of parallel agents: `engine/wave.js`, `references/engine.md`, `agents/researcher.md`.
3. Evidence ledger: `scripts/fetch.py` saves each page, and `scripts/merge.py` marks a row `quote_ok` only when its quote and value appear in the saved copy.
4. Independent verification: `agents/verifier.md`. Verifiers see claims and sources, never the draft.
5. Analysis: `agents/analyst.md`, with arithmetic done by `scripts/calc.py`.
6. Red team in a clean context on a model tier other than the conductor's: `agents/red-teamer.md`.
7. Writer, then a grader that did not write the memo: `agents/writer.md`, `agents/grader.md`.
8. Delivery gate: `scripts/resolve.py` exits non-zero when a number in the memo or brief has no cited ledger row that states it.

`agents/` holds 18 role cards; the 12 not named above cover gap-finding, estimates, pilot reviews and the analysis-campaign stage.

Choices made to keep the model honest: quotes are checked against saved pages, not a model's summary of them; only scripts write the ledger and status files (`scripts/setup.py` denies agents those edits); a "not found" row must list the searches tried. The cost is time and usage: 146 of the example's 208 jobs were verification.

## Why this many agents

I have not compared this pipeline with a single Claude session that has web search, so I cannot show that the extra agents produce a better answer. The one time I tested adding a stage (the depth stage above), I found no evidence of a gain and switched it off. Parallel collectors, and verifiers that never see the draft, are a design argument here, not a measured result. The cost is measured: the first Deep run on the example's question (2026-11-08) used 198 agents for 208 jobs, and 292.9M cache-read, 18.3M cache-write and 3.9M output tokens ([`tests/e2e/M2-deep-run.md`](tests/e2e/M2-deep-run.md)). The experiment that would settle it is the same questions answered by one session and by the pipeline, graded blind for wrong or unsupported numbers, with a count of how often a verifier's verdict changed the memo's answer. Until that is run, one agent loop is the simpler default, and this Skill is for cases where a checkable source for every number is worth that cost.

## Limits

- The evaluations compare two versions of the Skill. None compares it with a plain Claude session or a human analyst.
- A verified quote shows the source says it, not that the source is right. 559 of the example's 1,674 rows ended unverified.
- `resolve.py` matches numbers to rows. It cannot judge the sentence around them: the example's first draft passed it and still failed the grader.
- After the last fix round, a memo that still fails the gate ships with the failures listed in its Residue section.
- Official data pulls cover three recipes (BLS QCEW, Census CBP, FRED). Everything else is web search.
- Run-to-run variation has not been measured. Two runs of the example's question, 17 days apart, gave different market sizes; see the [example's README](examples/commercial-termite-san-juan/README.md).
- No acquisition playbook is included; acquisition questions run on the general playbook.
- The install is written for macOS (Homebrew, `caffeinate`).

## How this was built

I designed the system, wrote the specifications and acceptance checks, and directed and reviewed the work. Claude Code wrote the code, and the commit trailers show it. The suite has 964 test functions in 60 files, standard library only: `python3 -m unittest discover -s tests`.

## Install

```
git clone https://github.com/danicode12/biz-research ~/.claude/skills/biz-research
```

Then tell Claude Code to read [`INSTALL.md`](INSTALL.md) and follow it, or follow it by hand; the three agent checks at the end of its step 7 run inside a Claude Code session either way. It needs Python 3.10 or newer and free Census and FRED keys. INSTALL.md lists the other prerequisites: macOS, Homebrew, the Firecrawl plugin and its sign-in, and a restart of Claude Code. To use it: `/biz-research <your question>`.

What the install grants: `setup.py configure` writes project settings that raise limits (100k web searches per session, 64 concurrent subagents), allow web tools and the Skill's own scripts, and deny agents edits to the files only scripts write and to the Skill folder. Deep and Campaign runs (hours to days, on the wave engine) need Claude Code's auto permission mode.

## About this history

This is the public release of a Skill developed in a private repository. The first commit is dated 2026-11-07 and the release was merged on 2026-11-26; the commits dated 2026-12-26 prepared this copy. Between 2026-11-08 and 2026-12-06 its runs, evaluation runs included, were active for more than 70 hours, summed from the run logs (launch to finish of each wave, with overlapping runs counted once). Apart from the example, those runs are not in this repository. Before publication the history was filtered to remove API keys, private file paths and internal planning documents. Commit ids cited in older test notes refer to the private history and will not resolve here. The commits, their order and dates, and the Claude co-author trailers are otherwise as they were.

Licence: MIT
