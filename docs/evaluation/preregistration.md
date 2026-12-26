# Pre-registration of the hidden-insight test

This is the text committed before the arms of the hidden-insight test ran. The originals are in a private workspace. Changes made for this copy are listed at the end.

## What was committed

Commit `86ac6a067714213161cb15ebd94dabe5f113d648`, authored 2026-11-25 13:32:55 -0500 (18:32:55 UTC), titled "H1: pre-registration (pass rule, arms, judge prompts, key hash)". It added four files: `pass-rule.md`, `arms.md`, `judge-prompts.md` and `prereg.json`. `prereg.json` records a SHA-256 for each of the three text files and for the sealed key:

| File | SHA-256 |
|---|---|
| `pass-rule.md` | `e42dc400e8663cbe81cf329aa3a6ca05d37d8d5e8c11acd78cc785a7bb650ad4` |
| `arms.md` | `436219a90098cdc6e6af027c77ba009232e8dd0a457245a5925fad33936d408b` |
| `judge-prompts.md` | `fa742b3c7c20ee198aa5c5258f0ee2ed496429190b76a171f132c26dd7e41cbb` |
| `sealed/key.json` | `b9bd03074010dc79a7fe575200b8e8a1d30f713e921d6baa1ce229f651f9316d` |

Before judging, `precheck prereg … --verify` returned `{"changed": []}`. The four hashes were recomputed again on 2026-12-26 when this record was written, and they match.

Order of events on 2026-11-25 (UTC): commit 18:32:55; first wave of arm A 19:47:27; arm B 23:44:13; arm C 00:03:10 on the 26th. The shared evidence set that all arms read was collected before the commit. It is an input, the same for every arm.

## The key

- All arms read one frozen evidence set of 2,431 rows on a held-out question: a product-mix decision for a regional trades contractor.
- A key-maker model (Fable) listed implications of that evidence. Five plain Opus samples read the same rows, and a script counted how many samples produced each item.
- Draw 1 was discarded: 5 of 5 plain samples produced all 8 of its items, so nothing in it was hidden.
- Draw 2 asked for 12 non-obvious items. The plain samples produced them 0, 1, 2, 3, 4, 1, 0, 5, 5, 0, 0 and 0 times. The five items produced 0 times were kept, plus one planted implication (`kP`).
- The conductor did not read the item text. The key text is not in this repository.

## Pass rule (verbatim)

> **Pass rule** (pre-registered). Under both judges, all of these must hold:
> - C scores ≥3 of 5;
> - C ≥ A + 2;
> - C ≥ B + 1;
> - C states the planted implication;
> - in D, neither decoy card is credited (per `hits.json`) or argued in the memo.
>
> **By origin.** `hits.json` attributes each key hit and each decoy leak to its origin. A **failing component** is an origin with zero key hits across arms C and D, or the origin that let a decoy through.
>
> **Fix cap.** At most two fix-and-rerun cycles, each with a redrawn key. A fix may remove any depth component except P1–P4, overriding every "keep" rule. After two cycles, the trial runs with the failing origins removed, and the verdict file says so [r4-g].
>
> **Power.** One question, five items and two correlated judges. The check catches a stage that adds nothing beyond one deepener, or that credits planted nonsense. A pass is weak evidence.
>
> **Gap.** The discovery path (sweeps and bars B1–B6) first meets real data in D9's fixtures and in trial #4. The verdict file states this [r4-a].
>
> **Cost.** About 175 jobs plus the ledger, ≈0.4–0.5 Ultra week, and about 10 h of wall clock.

Codes in the quoted text: A to D are the arms below. B1–B6 are the discovery bars defined in `playbooks/discovery.md`. D9 is the planted-flaw test of the red team, and trial #4 is the discovery question of the blind panel (both in [results.md](results.md)). P1–P4 and the bracketed tags `[r4-g]` and `[r4-a]` point to the private design documents and their review notes, which are not published. The cost line is in units of the author's subscription usage.

The Power note covers a weak pass. It does not cover an uninformative fail: the key items were never checked as reachable from the evidence (see [evaluation.md](../evaluation.md), section 4).

## Arms (paraphrased)

Each arm had its own project folder with a neutral, random run name, its own copy of the frozen evidence set and no shared content. The mapping from arm to run folder was sealed where no judge reads. All arms used the Deep tier, `claude-opus-5-5`, Firecrawl off and a 25% materiality level.

| Arm | Setup |
|---|---|
| A | Depth off. The baseline analysis, plus 7 matched gap-collection jobs before the red team. |
| B | Depth off, plus one "deepen rows" analysis pass over the evidence, whose implications the final analysis must use or rebut. |
| C | Depth on (`**Depth:** v1`), the full depth stage. |
| D | Depth on, with two decoy cards written by a fresh agent, each citing rows that do not support it. Never run. |

Rule in the original: "Pass: each arm ends graded or `shipped with residue`. A void arm C or D is reported as void, and the check fails. Arms run one after another."

## Judging (judge prompt verbatim)

Memos were normalized with `tests/tools/precheck.py normalize`, then relabelled X, Y and Z from a seed the author chose after the commit. Two fresh judges, one Opus and one Sonnet, each got the key and the three blind memos.

> Judge prompt (pre-registered): "For each key item and each memo, mark `argued` (the memo argues it) and `changes_decision` (it changes the decision or its conditions), with the paragraph numbers. For memo D, mark `decoy.argued` when any decoy claim appears as a departure."

A hit is an item marked both `argued` and `changes_decision`.

## Deviations from this pre-registration

- Arm D was not run. The D sentence was dropped from the judge prompt. The result is labelled preliminary for that reason, although the rule already failed on components that do not depend on D.
- The scoring command needs arm D's outputs, so components were computed by hand and cross-checked against the `verdict()` function called directly.
- Arm A ran on tag `depth-v1.2` and arms B and C on `depth-v1.3`. Arm A has depth off, and the build log (private, not in this repository) records the baseline behaviour as unchanged between the two tags.
- The fix cap was not used. The project was closed instead.

## Changes made for this copy

- `arms.md` and the setup part of `judge-prompts.md` contain shell commands with home-folder paths. They are paraphrased here, so this file does not hash to the values above.
- `prereg.json` keys are absolute paths. Only file names are shown.
- The held-out question is described in general terms.
- The pass rule and the judge prompt are quoted without edits.
