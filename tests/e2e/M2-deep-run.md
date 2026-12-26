# M2 end-to-end Deep run (Task 23)

> Development record, lightly edited for publication. It reports the first full Deep-tier run (2026-11-08), scored against 17 criteria, and the defects it found. The archived run folders and review files it cites (`scratch/...`, `/tmp/...`) are not in this repository, and commit ids refer to the private development history. "Owner" means the author, who ran the session; "controller" is the Claude Code session that coordinated the build; "Task 22" and "Task 23" are steps of the build plan, which is not published.

**Question:** "Should a pest control company in Puerto Rico add commercial termite contracts in the San Juan metro over the next 3 years? How big is that segment, is it growing, and who serves it? Deep tier."
**Run:** `/tmp/bizr-m2/research/2026-11-08-pr-commercial-termite`, archived at `scratch/e2e-runs/2026-11-08-m2-deep/` (with `p1.log`, `overlap.txt` and `_kb/`).
**Tier:** Deep · **Session:** VS Code extension, auto mode, Claude Code 2.1.319 · **Plan approved:** 16:23:34Z · **Delivered:** 19:36:23Z (3 h 13 min wall clock) · **Skill:** m2-engine from bb54448. Two fixes landed mid-run, both in code the run had not yet reached: e2af45b (govdata annual QCEW) and 4322344 (malformed URLs).

Three full reviews were written (in `scratch/m2-deep-review/`, not published):
- A-memo-quality.md: the deliverable, from a demanding client's view;
- B-process.md: the conductor and engine;
- C-criteria.md: an independent pass over the 17 criteria.

Every fix below comes from them or from the controller's checks during the run.

## Outcome
- **Jobs:** 208 jobs over 29 waves; 198 agents (P9 measure); 0 failed, 0 trimmed, no pause.
  - by type: collect 42, datapull 16, verify 128 (one of them the adjudicator v112), estimate 10, gapfind 4, pilotreview 1, analyze 1, redteam 1, write 3, grade 2.
- **Stop:** collection stopped at wave 17 by rule (b) (saturation), after 4 gap-finder rounds (f01–f04 admitted 7, 5, 4 and 2 jobs).
- **Evidence:**
  - rows: 1,240 total, 1,140 found, 1,140 quote_ok, 0 rejects;
  - reliability of found FACT/CLAIM rows: A 661, B 117, C 175, D 50, E 10;
  - language: en 720, es 255, unknown 38;
  - top origin: BLS QCEW, 10.7% of found rows.
- **Verification:**
  - found rows: supported 893, partial 77, contradicted 3 (all three upheld by adjudicator v112), unverified 167. Of the unverified rows, 117 are calc rows (verified through their inputs), 40 sit behind optional items, and 10 are estimates. Every collected row behind a mandatory item was verified.
- **Estimates:**
  - size: median $2,016,000 a year (calc-038), min $1.75M (calc-040), max $5.85M (calc-042);
  - growth: median 4.18% a year (calc-039), range 2.5–4.6% (calc-041, calc-043);
  - 4 of the 10 estimators ran on Sonnet.
- **Model:** model.xlsx, 48 formulas, recalc 0 errors; 18 outputs (calc-084 to calc-103), all cited in the memo and tying out exactly.
- **Red team:** r01 ran on Sonnet (the conductor, analyst and writer ran on Opus). Of its 8 findings, 6 were adopted and 2 went to Residue. Its 5 evidence checks (c37–c41) found 81 verified rows; the memo used none of them (defect 7).
- **Delivery:** resolve.py exit 0. The grade failed in round 1 (g01: K01, K02, K10, writing) and passed in round 2 (g02). The answer: "conditional, staged go", about 50%, confidence low to moderate.

## Waves (five-hour usage at launch → done; the 7-day window was never reported)
| wave | jobs | kinds | held | usage % |
|---|---|---|---|---|
| 1 | 12 | c12 | 3 | 8 → 17 |
| 2 | 33 | c1 p1 v31 | 3 | 17 → 26 |
| 3 | 6 | c5 v1 | 0 | 26 → 30 |
| 4 | 12 | c1 v11 | 0 | 30 → 32 |
| 5 | 1 | v1 | 0 | 32 → 32 |
| 6 | 1 | f1 | 0 | 32 → 33 |
| 7 | 7 | c7 | 0 | 33 → 38 |
| 8 | 38 | v38 | 0 | 38 → 45 |
| 9 | 1 | f1 | 0 | 45 → 46 |
| 10 | 5 | c5 | 0 | 46 → 51 |
| 11 | 14 | c1 v13 | 0 | 51 → 55 |
| 12 | 1 | v1 | 0 | 56 → 56 |
| 13 | 1 | f1 | 0 | 56 → 56 |
| 14 | 4 | c4 | 0 | 56 → 60 |
| 15 | 10 | c1 v9 | 0 | 60 → 63 |
| 16 | 1 | f1 | 0 | 63 → 64 |
| 17 | 2 | c2 | 0 | 64 → 65 |
| 18 | 16 | e10 v6 | 0 | 65 → 69 |
| 19 | 1 | v1 (adjudicator) | 0 | 69 → 69 |
| 20 | 1 | a1 | 0 | 69 → 70 |
| 21 | 1 | r1 | 0 | 70 → 71 |
| 22 | 5 | c5 (red-team checks) | 0 | 71 → 74 |
| 23 | 12 | v12 | 0 | 74 → 77 |
| 24 | 1 | w1 | 0 | 77 → 78 |
| 25 | 1 | c1 (fix round) | 0 | 78 → 79 |
| 26 | 5 | v4 w1 | 0 | 79 → 80 |
| 27 | 1 | g1 | 0 | 80 → 80 |
| 28 | 1 | w1 | 0 | 80 → 81 |
| 29 | 1 | g1 | 0 | 81 → 81 |

## Measures
- **P1:** the claude process peaked at 531 MB RSS. The median 1-minute load was 1.75 on 10 cores. Free memory never fell below 33%. One load spike, to 27.18 at 18:34Z, overlapped the controller's own test runs. Local hardware was never the limit.
- **P7:** about 0.37 points of the 5-hour window per job over the run. The worst under-prediction was 3.3 points, against at least 14 points of headroom; there was no done record at ≥99% and no cut wave (table in C-criteria.md §14).
- **P9:** `overlap.py --agents` gives complete per-agent durations and tokens for all 198 agents (`overlap.txt`), so overlap.py is the ETA source. Agent tokens: cache read 292.9M, cache write 18.3M, output 3.9M.
- **Wall time:** 29% (55 of 191 min) fell between waves. About 51 of those minutes were citecheck re-checking every URL serially after each collect wave; the conductor's own bookkeeping took about 12 s a wave.

## The 17 criteria (independent evaluation: C-criteria.md)
| # | Criterion | Result |
|---|---|---|
| 1 | Pre-launch records | PASS: 29 launch and 29 done records; every `--next` names a step |
| 2 | Lock | PASS: 1 acquired, 30 renewed, 0 held, then released |
| 3 | Templates | PASS: competitor fan-out of 5, held 3 in wave 1 |
| 4 | Pilot review | PASS: p01 bumped v1 → v2; c01 and c02 reran |
| 5 | Stop rule | PASS: stop.json rule b with gaps and searches; 18 stoprule records match 18 calls |
| 6 | Gap-finder | PASS: f01–f04 with 4 admit lines (no duplicates or deferrals exercised) |
| 7 | Verification | PASS: all 973 mandatory rows have verdicts including origin; source_mix and credibility present; 3 adjudications |
| 8 | Estimates | PASS: 5 + 5, with median, min and max calc rows |
| 9 | Analysis and model | PASS: a01.md; model.xlsx recalc 0 errors; the memo cites the model.xlsx calc rows |
| 10 | Red team | PASS: Sonnet against Opus; all 8 findings answered |
| 11 | T19 | PASS: `refused` empty for all 3 writer waves |
| 12 | Delivery gate | PASS: resolve exit 0, g02 pass |
| 13 | Memo form | PASS: all sections plus a premortem |
| 14 | P7 | FAIL (strict): Claude Code reported only the 5-hour window, so 7-day readings don't exist; the pacing itself held |
| 15 | Pause | NOT EXERCISED: usage peaked at 81%; the pause was proven live in Task 22 |
| 16 | T15 compaction | NOT EXERCISED: the owner skipped the manual /compact, and the session never compacted |
| 17 | Lessons | PASS: 8 lessons for this run |

## Problems found, and their fixes
Fixed during the run:
1. govdata.py crashed on QCEW annual averages (qtr `a`): fixed in e2af45b.
2. citecheck crashed on a malformed URL, and ledger_add accepted a non-URL: fixed in 4322344.

Fixed after the run (Part 1, branch m2-fixes):

3. **Coverage steering:**
   - one refuted side detail kept K04 (193 rows) and K06 (308 rows) unmet for the whole run;
   - refuted rows still counted as support;
   - K10 (a synthesis) could never be met;
   - deepening rounds scored as saturation.

   Fixed in 9dd0b12 (settled refutations) and e9896d0 (`[D]` deliverable items, adjudication every wave, progress on served items).
4. **The headline size's two shares were never verified** (optional item): fixed in da5bec6 (verify-batches queues every row a number or the model stands on, and every red-team check row).
5. **The red team's 81 check rows were unused:** fixed in 4a14010:
   - an analysis update after the checks;
   - resolve.py `unused_checks` (on this memo it lists all 5);
   - the writer and grader cards.
6. **Citecheck took 51 of the 55 idle minutes**, and its "unconfirmed" list was mostly URLs verifiers had re-opened: fixed in f974483 (offline per wave, live once before writing, cached, verifier-confirmed, parallel).
7. **40 failed lookups had no item:** fixed in 496c569.
8. **Autonomy depended on auto mode, which nothing mentioned:** fixed in 38df95a (SKILL.md asks before approval; INSTALL and README).

Planned (Part 2 of the fix plan):
- **Analysis rigor:** sizing that mixes geographies and customer universes, and a bound that confused commercial pest work with termite work; a gate that counts sunk costs and would stop the base case; no expected value; job-equivalents used as prices; "independent" estimates that share a base.
- **The memo:** an owner brief separate from the analyst memo; a claim-support pass; Residue checked against the ledger; citable run statistics.
- **The interview:** ask the facts that flip the decision.
- **Research breadth:** Census customer-class tables, a Hawaii analogue, a NOAA base rate.
- **The fetch layer:** Jina rate limits, local PDF text, no spoofed user agent.
- **Ops:** an owner pause, lessons kept separate from skill bugs, a warning about plugins that inject context into agents, the gap-finder's character cap.

Not exercised in this run: the usage pause (Task 22 proved it live) and recovery after compaction (T15).
