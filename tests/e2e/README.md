# M1 end-to-end Quick run (acceptance test of milestone 1, the Quick tier)

> Before publication this repository's history was filtered to remove API keys, private file paths and internal planning documents, so the commit ids cited in these notes refer to the private history and will not resolve here; the commits, their order and dates, and the Claude co-author trailers are otherwise unchanged.

> Development record, lightly edited for publication. It reports the first full Quick-tier run (2026-11-08) and the defects it found. The archived run folders and review files it cites (`scratch/...`, `/tmp/...`) are not in this repository, and commit ids refer to the private development history. "Owner" means the author, who ran the session; "controller" is the Claude Code session that coordinated the build; "Task 22" and "Task 23" are steps of the build plan, which is not published. In the memo, one small local firm is named by a label ("Firm O").

**Question:** "Is the pest control market in Puerto Rico growing, and how big is it? Quick tier."
**Run folder:** `research/2026-11-08-pr-pest-control-market`. It ran in a scratch project, `/tmp/bizr-e2e`; the archived copy (`scratch/e2e-runs/2026-11-08-m1-quick/`) is outside this repository.
**Host:** the VS Code extension. The skill was linked from the development clone (`~/.claude/skills/biz-research`), and `setup.py verify` passed every check.
**Code:** m1-foundation at 52c09f6. The final-review fixes (52c09f6..2b27e1d) landed after the run. The deliverable was re-checked with them, below.
**Deliverable:** [2026-11-08-pr-pest-control-memo.md](2026-11-08-pr-pest-control-memo.md) (4,418 words).

## Timeline (UTC, from log.jsonl)
| Time | Event |
|---|---|
| 06:06 | Run created after the interview |
| 06:08 | Plan approved |
| 06:08 | Data pulls done |
| 06:09 | 4 researchers launched |
| 06:14 | c02 sent back once |
| 06:18 | Collect round done; nothing unmet, so no gap round |
| 06:18–06:21 | 2 verifiers |
| 06:21 | Derived numbers done |
| 06:21–06:26 | First draft (w01). The writer listed 4 gaps, which started fix round 1 (targeted collect job c05, rewrite w02) |
| 06:32 | First grade (g01): fail on K10, a writing item |
| 06:33 | Fix round 2 (rewrite w03) |
| 06:35 | Second grade (g02): pass. Delivered, and lessons saved |

**Wall-clock:** about 27 minutes from plan approval to delivery, and about 29 minutes from run creation.

## Results
- **Jobs:** 15 total, all done; none pending or failed. The breakdown is 5 collect, 3 datapull, 2 verify, 3 write and 2 grade.
- **Merge summary:**
  - 155 rows, of which 151 found;
  - 151 quotes verified in their snapshots;
  - 0 rejects;
  - checklist 7/10 met. The 3 unmet are K01 and K02, which the grader judges, plus one non-mandatory item.
- **Verdicts:** 54 lens verdicts on load-bearing claims. 52 supported, 1 partial and 1 unverified, both on c03-013, a 2000 statute whose later amendments were not checked. No claim was unsupported or contradicted.
- **resolve.py:** exit 0, with 0 dangling, 0 uncited, 0 mismatched and 19 `[J]` judgment numbers listed.
- **Re-check with the post-review gates (2b27e1d):** merge is unchanged. resolve finds 0 unusable rows, still exits 0, and the per-row table check passes.
- **Grade:** g01 failed on K10, a writing failure (summary likelihoods did not match the scenario weights). g02 passed.
- **Citations:** 57 URLs, 0 unfetched, 2 dead without an archive. One is a keyed FRED API URL, a false positive fixed below; the other is a PR Health Department PDF.
- **Search:** 52 logged queries, 16 of them in Spanish. Firecrawl was used for Spanish and PR-local queries and found the deal history, which built-in search missed.
- **Lessons:** `research/_kb/LESSONS.md` gained 8 lessons, and `index.md` gained one line.

## Acceptance criteria
| Criterion | Result |
|---|---|
| STATUS: every job done or failed with a reason; none pending | ✅ 15/15 done |
| merge-summary rejects = 0 or explained | ✅ 0 |
| citecheck unfetched = [] | ✅ |
| QCEW/CBP rows exist with the known values | ✅ d01-013 = 92 (2025Q1); d02-004/005 = 90 / 633 (2022) |
| At least one Spanish query and one Firecrawl search in searchlog | ✅ 16 Spanish queries; Firecrawl used |
| Every load-bearing claim has a verdict entry | ✅ 54 verdicts across v01 and v02 |
| `resolve.py RUN memo.md` exits 0 | ✅ |
| Grade pass, or failures in Residue after 2 rounds | ✅ g02 pass |
| LESSONS.md gained a lesson | ✅ 8 |

## What the conductor flow showed
- **Stage tracking worked:** every `--next` named the right step, including both fix rounds and the targeted job launched from 3.8.
- **Send-back worked:** c02 cited a FRED page it never fetched. The conductor sent it back once with a `sent back:` hint, it was redone, and no further loop followed.
- **The writer-gaps loop worked:** a targeted collect job (c05, CPI series) fed the rewrite.

## Problems found, and fixes
| # | Problem | Fix |
|---|---|---|
| 1 | The govdata CBP recipe fails for 2012–2016 (those years need `NAICS2012`) | e2e-fix item 1 |
| 2 | The QCEW recipe drops the wage fields, so a separate job was needed | e2e-fix item 2: wage rows added |
| 3 | A keyless Census API "Missing Key" page was saved by the curl rung as ok | e2e-fix item 3: API-key error markers |
| 4 | citecheck reported a keyed datapull API URL as dead, and counted 401/403/429/0 as dead | e2e-fix item 4: datapull rows skipped; those codes become `unknown` |
| 5 | The writer's summary likelihoods disagreed with its own scenario weights, failing g01 | e2e-fix item 5: writer.md derives the bands from the weights |
| 6 | Searchlog `tool` names were inconsistent (`websearch`/`WebSearch`, `firecrawl`/`firecrawl_search`) | e2e-fix item 6: a fixed vocabulary |
| 7 | STATUS still listed K01/K02 as unmet after a passing grade | e2e-fix item 7: STATUS shows the latest grade |
| 8 | The PDF, apostrophe-quote, Wayback and gate problems from the final review were present in this run's code | Fixed in 52c09f6..2b27e1d before merge |

These are noted and left for M2, with no fix in M1:
- fred.stlouisfed.org returns status 0 to plain curl on this machine, but Firecrawl scrape works. The access ladder already handles this.
- The PR CPI series is single-origin. That is a research lesson, not a code defect.
