# Evidence contracts

## IDs
- Job IDs are a type letter plus a two-digit (or longer) number, or `calc`: collect `c`, datapull `d`, extract `x`, verify `v`, estimate `e`, gapfind `f`, analyze `a`, redteam `r`, write `w`, grade `g`, pilotreview `p`. Examples: `c01`, `d02`. Scripts reject `c1`.
- Citation brackets may use `,` or `;` and are case-insensitive.
- Evidence IDs are `<job>-<nnn>`. Derived numbers are `calc-<nnn>`. Cite inline as `[c01-004]` or `[c01-004, d01-001]`.

## Evidence row (one per atomic claim; add with `scripts/ledger_add.py`)
| Field | When | Notes |
|---|---|---|
| claim, type, state | always | type: FACT, CLAIM (vendor or self-reported), INFERENCE, UNKNOWN. state: found, not_found, blocked, error |
| value, unit, as_of, geo, item | when known | `item` = the one checklist ID this row serves, as a string (`"K04"`, never a list). Every number in a found row's `value` must appear in its own quote, as is or at a scale the row names: ×10^±3, ±6 or ±9 only when the `unit` or the quote names thousands (thousand, miles, mil, K), millions (million, millones, M, MM) or billions (billion, bn, B, mil millones); ×10^±2 only when the value, unit or quote has `%`, percent or por ciento, or the unit is a share or fraction (`0.125` with unit `share` against "12,5"). So `1.234` against "1,234 firms" is refused. resolve.py scales a memo number the same way: `ledger_add.py` refuses it otherwise ("value ... is not in the quote"), and merge rejects it. Write the value with a decimal point (`12.5`), never a decimal comma; the quote keeps the source's own form (`12,5%`, `1.234,5`, `1 234 567`) |
| quote | found | verbatim from the snapshot, ≤40 words; never from WebFetch output. `ledger_add.py` rejects a quote it can't find in the snapshot, using merge.py's normalization |
| url, locator, publisher, published | found, blocked | locator = page, section, table cell or CSV row |
| origin | found | upstream root for independence counting (e.g. "BLS QCEW", "NPMA 2025 survey") |
| reliability | found | A–F (see sources.md) |
| snapshot | found | `sources/<hash>-<job>-<rung>.txt`, written by `fetch.py get` or `fetch.py save`. Copy the exact `path` from fetch.py's output. `fetch.py save` refuses block pages unless `--force`. A wayback snapshot (`fetch.py get ... --rungs wayback`) starts with a line naming its `archive_url` and `captured` time, which `sources/index.jsonl` also records; its rows name the capture date in `locator`. Without --from, fetch.py save uses the mod's raw capture of the URL (research/.fc-<hash>.json, under an hour old), which is the tool's own output, never retyped; sources/index.jsonl records "via": "mod-capture" or "file". A --from file holding Firecrawl's JSON (the file Claude Code saves for a large result) is saved as its markdown. The mod acts only in a project whose research/ folder holds the .biz-research marker. A PDF is converted to text locally before any Jina call. sources/fetch-log.jsonl records each fetch some rung refused ({"ts", "job", "url", "ok", "tried"}). A registry POST's index record holds "request": {"post", "token_from"}, and its snapshot name hashes the URL and the request; fetch.py replay RUN <job> <row> repeats the request behind a row. For api.census.gov and api.stlouisfed.org, fetch.py adds the key to the request only: rows, snapshots and the index keep the URL without it. |
| query_url | datapull | the API URL without keys |
| route, lang | found | access route (curl, jina, firecrawl, firecrawl-stealth, playwright, wayback, api) and language |
| searches | not_found / UNKNOWN | queries tried |
| routes | blocked | access routes tried, e.g. `["curl 403", "jina 403", "firecrawl 403"]` |
| inputs, method | INFERENCE | evidence IDs and the expression, never the row's own ID. Written by `calc.py`, `model.py` and `audit.py` (job `calc`), and by estimators for their one estimate row (method starting `estimate:`); `ledger_add.py` refuses INFERENCE rows from any other job, and merge rejects one found in any other shard |

FACT or CLAIM in technical domains (AI and ML systems, software, hardware, biotech): a system's self-described design (its architecture, inputs, what it does) is a FACT. Its self-reported performance (accuracy, speed, savings, benchmark scores) is a CLAIM unless it is peer-reviewed, replicated by others, or backed by released code and data.

`merge.py` adds two fields:
- `quote_ok`: the quote appears in the snapshot after normalization; for INFERENCE rows, all inputs resolve.
- `verification`: the most severe verdict across lenses, unless adjudicated (see Verdicts).

ledger.csv also keeps a row's `routes` and `searches`, each `;`-joined.

`credibility` (Admiralty 1–6, by a fixed rule): 1 = supported, and its item has ≥2 independent origins and no unsupported or contradicted row; 2 = supported; 3 = unverified or partial; 4 = unsupported; 5 = contradicted; 6 = the quote is not in the snapshot. Read it with `reliability` as an Admiralty code, e.g. B2.

A row with `quote_ok` False or verification `unsupported`/`contradicted` is unusable, and so is a calc row with an unusable input, an input that found nothing (not_found, blocked, error), or an input chain that leads back to itself: calc.py refuses it as an input and resolve.py blocks a deliverable that cites it (`unusable`). A not_found, blocked or error row supports no number: cite it only for an abstention ("no public figure").

`merge.py` keeps a shard's row only under its own job's ID (`evidence/c05.jsonl` holds only `c05-…` rows, each once); anything else is skipped with a warning. `merge.py RUN --usable-facts` prints the usable FACT rows (`id item claim value unit`) and changes nothing: the estimator's listing.

## Event-level sources (counts of events: permits, installs, awards, licenses, new firms)
- Prefer public records of the event itself over keyword proxies: permits (e.g. a city's Socrata portal), registries (e.g. NREL AFDC stations), awards filtered by type (e.g. USAspending), license lists.
- Define the population before pulling: which events, where, when, and what counts as one.
- Spot-check 10 rows against that definition and report the precision (matching rows out of 10, e.g. 8/10) in your result's `summary`.
- Job boards and SEC full-text keyword search scored 1–3 of 10 in a test: use them as context only.
- A source with precision under 0.7 never carries a headline number.

## Job result (`jobs/<id>.result.json`, written by the agent)
`{"status": "complete|not_found|blocked", "summary": "...", "searches": [], "routes": [], "outputs": [], "leads": [], "gaps": [], "conflicts": [], "throttled": [], "counts": {}}`
- `counts`: `{"searches", "fetched", "firecrawl_searches", "firecrawl_scrapes", "rows"}`, the same keys as a job's `budget`. A count above its budget is logged (`budget` in log.jsonl), never rejected. STATUS sums the Firecrawl counts into credits (about 2 per search, 1 per scrape) against PLAN.md's budget.
- Paths in `outputs` are relative to the run folder (e.g. `deliverables/memo.md`); an absolute path or one with `..` is refused. `searches` and `routes` are lists.
- A `complete` estimate job's `estimate` is the ID of its own estimate row (in `evidence/<job>.jsonl`, INFERENCE, method starting `estimate:`).
- `complete` for collect and datapull jobs needs at least one found row. For other jobs it needs `outputs` that exist.
- `not_found` needs `searches`. `blocked` needs `routes`.
- `jobs.py validate` writes `<id>.done`. After 3 bad attempts the job becomes `<id>.failed` and is reported as a gap. A missing result file is not an attempt.
- A failed validation moves the result aside as `<id>.result.rejected-<n>.json`, so the agent must write a fresh result.json on retry.
- A result older than the job spec is ignored as stale.
- Editing a job spec resets its attempts.

## Job specs (`jobs.py new <run> <type> '<json>'`)
- `jobs.py new RUN <type> @specs.jsonl` creates one job per line; every line is checked first, and nothing is created if one is bad. A spec that does not parse, is not a JSON object, or names a template that does not exist for that type exits 2 with an `error:` line.
- collect: `{"question", "items": ["K01"], "scope", "exclude", "geo", "langs": ["en","es"], "budget": {"searches": 15, "fetched": 15, "firecrawl_searches": 10, "firecrawl_scrapes": 10}, "hints": []}`
- datapull: `{"recipe": "qcew|cbp|fred", "params": {}, "items": []}`. The conductor runs `govdata.py pull` itself, then writes the result.
- verify: `{"claims": ["c01-003", "..."], "lenses": ["refetch", "numbers", "contrary"]}`, with 5–10 claims per job
- `jobs.py verify-batches RUN [--ids ...]` creates verify jobs for every load-bearing row no verifier has had: every row behind a mandatory item, plus `--ids` (numbers planned for the Answer). It takes 8 claims per job, interleaved across items, with lenses `refetch, numbers, contrary` (quick) or `+ origin` (deep, campaign). The claims of a verify job that failed, or that mark-done closed as blocked, are batched again once; after a second such job they stay unverified. `--adjudicate` creates `["adjudicate"]` jobs for load-bearing rows verified unsupported or contradicted: one job in Deep, three (opus, sonnet, opus) in Campaign. Every found row of a collect job whose key starts `redteam:`, `analyst:` or `fix:` is load-bearing too, as is every row a calc row or a model input stands on. Rows with route api, reliability A and an official host (.gov, .gov.pr, .pr.gov, or api.stlouisfed.org) skip the origin lens, in batches of their own: it never found anything on them. Refetch, numbers and contrary still run, and a vendor API keeps all four lenses.
- write: `{"deliverable": "deliverables/memo.md", "brief": "deliverables/brief.md", "playbooks": ["market-trend"], "fix_list": []}` (`fix_list`: the items a fix round must address; empty for the first draft) A write job with a brief lists both files in its result's outputs.
- grade: `{"deliverable": "deliverables/memo.md", "brief": "deliverables/brief.md"}` → `verification/<g>.grade.json`: `{"pass", "resolve_clean", "items": [{"id", "pass", "note"}], "failures": [{"item", "kind": "writing|evidence|analysis|unfixable", "severity": "critical|minor", "note"}], "judgments", "dissent"}`. `jobs.py validate` requires every checklist item in `items`, an item failing exactly when it has a critical failure, and `pass` true exactly when no failure is critical and `resolve_clean` is true.
- analyze: `{"xlsx": true|false, "key"}`, plus `"delta"` to fold new rows into a full new analysis: a red-team job `"<r>"` for its checks' rows (`key` `analyze:redteam`) or an analyze job `"<a>"` for the rows its gaps found (collect jobs keyed `analyst:<a>:<n>`; `key` `analyze:gaps`), or `"fix_list": [...]` to fix the grader's `analysis` failures (`key` `analyze:fix<n>`). Each writes a full `analysis/<a>.md` that supersedes the earlier one.

## Search log (`searchlog/<job>.tsv`)
Columns: `tool, lang, query, results, kept`. `tool` is exactly one of `websearch`, `firecrawl`, `api`.

## Citecheck (`verification/citecheck.json`, by `citecheck.py`)
`{"urls", "unfetched", "results", "unknown", "dead_without_archive"}`
- Rows from datapull jobs (job letter `d`) are skipped: they cite keyed API URLs, and their proof is the saved raw response.
- `unknown`: URLs answering HTTP 401, 403, 429, 999 or status 0. The site refused the check, so they are not counted dead. The memo's Residue lists them as unchecked.
- `dead_without_archive`: dead URLs (other statuses) with no Wayback copy.
- `--offline` (each wave) computes only `unfetched`, keeping the URLs already known live. The live check (before each write job) reuses every URL an earlier check found live and counts as live every URL a verifier's `refetch` lens re-opened and found the claim on (`"via": "verifier refetch"`; never a row whose copy is an archive, route `wayback`). It checks only the rest, 8 at a time, so a refused, timed-out or dead URL is checked again each time.
- The exit code is 1 only when `unfetched` is non-empty.

## Verdicts (`verification/<job>.verdicts.jsonl`)
`{"id", "lens": "refetch|numbers|contrary|origin|adjudicate", "verdict": "supported|partial|unsupported|contradicted|unverified", "passage", "note"}`
- One JSON object per line and nothing else. `jobs.py validate` rejects a verify result unless every claim in the job has a line with its `id`, the `lens` and one of these verdicts for every lens the job lists; `merge.py` skips malformed lines with a warning.
- An `origin` line with verdict `partial` carries `"origin": "<root>"`, the corrected root; merge applies it before counting origins, but never when that would split one origin into two. That `partial` is not a verdict on the number. Adjudicate verdicts, from jobs whose spec has `"lenses": ["adjudicate"]`, overrule the other lenses (majority; ties go to the more severe). Lifting a row to a less severe verdict needs a majority of the adjudicators the tier runs: in Campaign 2 of the 3 (an abstention or a failed job is no vote); otherwise the row keeps its earlier verdict and stays unusable.

## Coverage (`coverage.json`, by `merge.py`)
An item is **met** when all of these hold:
- it has qualifying rows (found, quote_ok, not INFERENCE, and not verified unsupported or contradicted: a refuted row never supports anything);
- either ≥2 distinct origins among FACT rows, OR ≥1 FACT row rated A/B;
- no dispute about it is open: a refuted row (listed under `contradicted`) blocks the item until an adjudicator has ruled on it, or adjudication gave up on it (two adjudicator jobs for it failed, ended blocked, or finished without a ruling, e.g. both abstained because the page refused them). Then the row is out, and the item stands on its other rows.

Deliverable items (K01, K02 and `[D]` items; `"kind": "deliverable"`) are listed too, but never met by evidence: the grader judges them.

CLAIM rows (vendor or self-reported) never meet an item alone.

`merge-summary.json` `source_mix`: rows by reliability and by language, the most frequent origin and its share, and the items met by a single origin (the source-mix audit). It also holds "verification" (ledger rows by verdict: supported, partial, unsupported, contradicted, unverified) and "searches" (the queries logged in searchlog/*.tsv).

## Delivery gate (`resolve.py RUN <deliverable>`)
- Every number cites a ledger ID in the same paragraph (a table: the same row) and must match a cited row's value or quote, at a scale the row names. A cited row that is unusable, an unknown ID, an uncited number or a mismatch fails the gate; `[J]` numbers are listed for the grader.
- A quantity in words needs a citation too: one with a qualifier ("about eight"), above ten ("twelve hundred", "twenty-five") or with a multiplier ("hundred", "hundreds", "dozen") is `uncited` in a paragraph with no citation. In a cited paragraph a quantity in words is `mismatched`: write it in digits so it can be checked. A bare one to ten is prose.
- Run statistics are cited as `[run:<key>]` and checked against the latest write job's snapshot, `verification/stats-at-write-<w>.json` (taken from the files below when the job is created and again when the writer launches, so a later verify wave does not move them), else, with no write job or no snapshot, against `verification/merge-summary.json`, `verification/citecheck.json` and `coverage.json` as they are now: `rows`, `found`, `quote_ok`, `rejects`, `searches`, `evidence_items_met`, `evidence_items_total` (deliverable items left out), `verified_<verdict>`, `reliability_<a..f>` and `reliability_<a..f>_share` (a fraction of the found FACT and CLAIM rows that carry a reliability grade, not of all found rows: cite it as a %), `top_origin_share`, `citecheck_urls`, `citecheck_unknown`, `citecheck_dead`, `citecheck_unfetched`. `resolve.py RUN --stats` prints them. An unknown key is `dangling`.
- A fact the owner stated about their own business in the interview (their accounts, crews, investment ceiling, baseline) is recorded in BRIEF.md's "Owner facts" entry and cited `[brief]`; its numbers must appear in that entry. The rest of BRIEF.md (the question, what the owner has heard) is never a source.
- Footnotes: a `[^n]` marker cites the bracketed IDs on its definition line (`[^n]: Census receipts [c07-008, calc-084]`), and the definition line is checked as a paragraph of its own; a marker without a definition is `dangling` (`^n`).
- The memo also needs a cited row from every red-team check job that found usable rows (`unused_checks`). The owner brief is checked with `--brief`: no check-job rule; a whole number's trailing zeros are rounding, by at most a tenth of the number (900 stands for 850 to 950; 1,000 for 900 to 1,100); and every ID it cites must be cited in `memo.md` beside it (`not_in_memo`).

## Who writes what
Only scripts write `STATUS.md`, `ledger.csv`, `checklist.json`, `coverage.json` and `*.done`. Each agent writes only its own job's files.

## Run lock (`jobs.py lock RUN`, engine runs)
- `RUN/.lock` holds the owner (the Claude Code process: its pid and start time), when the lock was acquired, and a heartbeat refreshed by every `lock` call.
- `lock` prints one of:
  - `acquired`;
  - `renewed`: this session already owns the run;
  - `took_over`: the owner's process is gone, and log.jsonl gets a notice;
  - `held`: exit 1. Another live conductor owns the run, so stop.
- A live owner never goes stale, however long a wave runs. Age counts only when the owner's process cannot be identified (after 6 hours).
- `lock` also writes `research/.active.json` (`{"run", "paused": false}`); the mod reads that file to resume the run. `jobs.py unlock RUN` releases both at the end of the run.
- `lock` and `unlock` hold `RUN/.mutex` while they read and write, so two sessions that get the same resume prompt cannot both take over.

## Job templates (`jobs.py template RUN <name> @file`, Deep and Campaign)
- A template is the shared spec of a fan-out of similar jobs. `RUN/templates/<name>.json` = `{"name", "version", "type", "instructions", ...}`.
- To create or change one, write the body (every field except name and version) to `RUN/jobs/spec-tmp.json`, then run `jobs.py template RUN <name> @RUN/jobs/spec-tmp.json`. A changed body bumps the version, keeps the old file as `<name>.v<N>.json` and logs the changed fields. Only this script writes templates.
- Instances: `jobs.py new RUN collect '{"template": "<name>", "key": "...", ...}'`. The job records `template_version`, and its own fields override the template's.
- A version bump moves every instance to the new version. Their spec hash changes, so done instances run again, and results written for the old version are ignored.

## Plan parameters (`plan.json`, by `run_init.py checklist`)
`{"tier": "quick|deep|campaign", "wave_cap": N or null, "usage_per_job": X or null}`, parsed from PLAN.md's `**Tier:**` and `**Engine ...:** wave cap N · usage per job X%` line. The defaults are quick and 1.0%. Default cap if you don't set one: Deep 8, Campaign 30 gap-finder rounds (recorded in plan.json), so every engine run ends; Quick has none (it never uses the engine). A cap of 0 also means the default.

## Pilot and launchable jobs (`jobs.py launchable RUN`)
- What the next wave may run: pending jobs that an agent runs (never `datapull`), that have no fresh result waiting for validation, whose `not_before` (if any) has passed, and that no unfinished pilot holds.
- Pilot (Deep and Campaign): a template with 5 or more jobs runs a pilot first. The pilot is the jobs marked `"pilot": true`, else the first 2 (or the first 3 when the template has 10 or more jobs). The rest are held. When the pilot has finished, the template is listed in `needs_review`. Create `jobs.py new RUN pilotreview '{"reviews": "<template>"}'`. Its pilot reviewer may bump the template, and the fan-out is released when the review is done. A review created before its pilot finished is held until then.
- Planner jobs (gap-finder `f`, pilot review `p`) come first in `launch`, so a wave trimmed for usage keeps them.
- A writer or grader is held while any other agent job (collect, verify, estimate, analyze, red team...) is pending, and a grader also while a writer is: it never runs beside work that can still change what it reads.

## Gap-finder and admission (`jobs.py admit RUN <f> --accept ...`)
- `jobs.py new RUN gapfind '{}'` records `coverage_unmet`: the mandatory items still unmet when it was created (the stop rule's (a) needs a gap-finder that ran with none unmet).
- The gap-finder writes `drafts/outline.md` (the living draft) and `analysis/<f>.proposals.json`: `{"proposals": [{"type": "collect|estimate", "key", "serves": "K04|brief", "question", "mode": "gap|conflict|deepdive", "scope", "exclude", "langs", "hints", "why"}], "notes"}`. `jobs.py validate` rejects a missing or invalid file.
- `admit` creates only `collect` and `estimate` jobs, from the proposals the conductor accepted, and only for an existing gapfind job with a valid proposals file (else `error:`, exit 1, nothing created). It rejects any proposal without a key, without a question, or serving neither a checklist item nor the brief. An estimate proposal written in the estimator spec's shape is repaired first: with no `serves`, its `items` serve (the first becomes `serves`, and every item, each a checklist ID, stays in the job's `items`), and with no question, one is made from its `quantity` and `framing`. It drops duplicates of an existing job's `key`. It creates at most 5 (quick), 25 (deep) or 250 (campaign) jobs per round and defers the rest. It logs the decision to log.jsonl. A job's spec gets only the proposal fields `key`, `question`, `mode`, `scope`, `exclude`, `langs`, `hints`, `why`, `geo`, `as_of`, `quantity`, `unit`, `framing` and `base`, plus `items` (from `serves`, and an estimate proposal's other `items`), `proposed_by` and the default `budget` for its type (`jobs.DEFAULT_BUDGET`).
- Collect specs may carry `key` (ownership), `mode`, `template`, `pilot`, `proposed_by`, `retry_of`, `lookups` and `not_before` (no launch before this time).
- Pilot review spec: `{"reviews": "<template>"}`.

## Usage and pacing (`usage.py`)
- `research/.usage.json` is written by the biz-research mod: `{"ts", "why", "five_hour": {"percentUsed", "resetsAt"}, "seven_day": {...}}`. Either window can be missing. A file older than 15 minutes, or one with no window, means usage is **unknown**: no proactive pause. A window whose `resetsAt` has passed reads 0%.
- `usage.py fit RUN` writes `fit.json`: `{"action": "launch|pause|empty", "jobs", "trimmed", "held", "needs_review", "reason", "windows", "host", "resume_at", "wait_until"}`.
  - It launches as many launchable jobs as keep every window under 95%, keeping room for one planner step until collection stops (`stop.json`), and running at most 1,000 jobs.
  - Usage per job is measured from `waves.jsonl` as (rise + 1) ÷ jobs, pooled over the last 3 measured waves. The jobs are the ones that finished: launched minus `no_result` minus `cut_jobs`, and a wave where none finished is not measured. A wave that crossed a reset of that window is measured only if the limit cut it (some job did not finish), with its rise taken up to 100%; otherwise it is not measured. A wave that crossed the weekly (`seven_day`) reset is never measured for that window: costed to 100% it could pause the run for days while the week has room. Before that, it is the plan's `usage_per_job`. Reset times within 60 seconds of each other are the same reset.
  - The cost per job is capped at about 31.7% (95% ÷ 3), so one job and the planner step fit whenever a window reads about 31% or less (right after a reset, the conductor's own turn already reads above 0%): a wave that measured too high never pauses the run for good.
  - Taper: after a wave a usage limit may have cut (`usage.cut_by_limit`, below), the next wave runs at most max(1, the jobs that finished in it), whatever the readings, and `reason` says so. Relaunching the whole fan-out would be cut the same way, and a cut wave where nothing finished measures nothing. The jobs left out only wait.
  - `pause` comes back when not even one job fits. Its `resume_at` is 5 minutes after the full window resets, or 30 minutes from now when that window has no reset time.
  - `empty` with `wait_until`: every job left waits for its `not_before` (a Retry-After); `wait_until` is the earliest.
- A wave counts as cut by a usage limit (`usage.cut_by_limit`) when a window read 99% or more at its done record, a window reset between its launch and done records, the conductor marked it done with `--cut`, it was all-silent (below), or a usage reading (launch or done) is unknown and some job left no result. Such a wave never counts against a job or against collection: `status.py mark-done` and `stoprule.py` use this one test.
- `usage.py pause RUN [--in-minutes N]` writes `research/.active.json` with `{"paused": true, "resume_at", "reason"}`, logs the pause (its Next keeps the step the run was on) and renders STATUS. Without `--in-minutes` it pauses until fit.json's `resume_at` or `wait_until`. The mod sends `continue biz-research <run>` at `resume_at`. usage.py pause RUN --owner (the owner said "pause biz-research") writes {"paused": true, "owner": true, "resume_at": null, "after_wave": <the wave in flight or null>}: fit returns "pause" with "owner": true and launches nothing, jobs.py lock keeps it, the mod never resumes it, and its Next is "engine: paused by the owner; then <step>". usage.py resume RUN, on the owner's "continue", clears it.
- `usage.py show RUN` prints the readings, the measured cost per job and the plan's estimate, plus `"weekly": "not reported"` when the mod's file has no `seven_day` window (STATUS says so too).

## Waves (`waves.jsonl`, by `status.py`)
- `status.py mark-launch RUN [--typed ROLE ...]` appends `{"wave", "event": "launch", "ts", "jobs", "trimmed", "held", "usage"}` BEFORE the workflow starts, and prints the wave workflow's args. `--typed` names the roles whose `biz-research:<role>` agent type this session lists. It launches only fit.json's jobs that are still pending with no result, and refuses while a wave is in flight.
- `status.py mark-done RUN [--cut]` appends `{"wave", "event": "done", "ts", "usage", "no_result", "cut_jobs"}`, plus `"cut": "reported"` with `--cut` and `"all_silent": true` for an all-silent wave. `cut_jobs` lists the jobs whose result was set aside because a usage limit may have cut the wave (below). It appends the record last, after the steps below, so a crash in between loses nothing and a re-run makes no second retry job. It also:
  - validates every result the wave left;
  - creates one retry job per collect job that reported `throttled` lookups (`retry_of`, `lookups`, `not_before` = now + the largest Retry-After, at most 6 hours). A lookup the retry job reports throttled again is not retried again: it becomes a gap row in the retry job's evidence (state `blocked`, type `UNKNOWN`, `searches` = the lookup, `routes`, and `url` when the lookup is a URL), and the log says so;
  - closes as `blocked` a job whose agent wrote no result in 3 counted waves ("agent wrote no result in 3 waves"), or ended without a result it kept in 6 waves it ran alone, cut or all-silent included ("agent produced nothing in 6 waves"). A wave of several jobs never counts toward the 6: they shared the window, so usage could have done it. After any cut wave where nothing finished, the taper makes the next wave a solo one, so no job loops forever.
- A wave a usage limit may have cut (`usage.cut_by_limit`) costs its jobs nothing: a bad result is set aside as `<id>.result.rejected-limit.json` without using an attempt, and the wave doesn't count toward the 3 waves.
  - `--cut`: the conductor passes it when its session stopped at a usage limit while the wave ran. It needs no usage reading, so it covers a run without the mod.
  - All-silent: a wave where every launched job is silent (no result file, and no evidence rows written since the launch) never ran, or was killed whole. It counts as cut whatever the usage readings, and it is not measured for cost. Its mark-done output (`warning`) and log line say "all agents were silent: check the launch (Workflow call, permissions, agent types) before relaunching": repeated, it usually means a broken launch, not a limit.
  - Usage unknown (no mod reading at launch or at done) and some job left no result: nothing rules out a limit, so the wave counts as cut. Without the mod, the 6-wave bound (solo waves) is what closes a job that keeps ending without a result.
- `jobs.py template` refuses to change a template while any of its jobs is in flight.
- `mark-launch` and `mark-done` hold `RUN/.mutex` (as `jobs.py lock` does), so two sessions cannot launch or close the same wave twice.
- `usage` is the mod's reading at that moment, or null when unknown. `usage.py` measures usage per job from these pairs.

## Stop rule (`stoprule.py RUN`, by code, never by the model)
Collection stops at the first of these. Collection jobs are every type a gap-finder admits (`jobs.ADMIT_TYPES`: collect and estimate). Mandatory items exclude deliverable items, which the grader judges: K01, K02 and every item PLAN.md tags `[D]`. A gap-finder counts only once it is done and `jobs.py admit` logged its proposals; one that failed or ended blocked (no proposals file) counts as a spent round toward (c).
- **(a) sufficient:** every mandatory item meets its bar (coverage `met`), a gap-finder created with no unmet item has finished, and no collection job is pending.
- **(b) saturated:** once at least one gap-finder round (admitted or spent) has run, and a collection wave after the latest admitted round, 2 collection waves in a row in which no unmet mandatory item, and no mandatory item the wave's jobs serve, moved toward its bar (it became met, gained independent origins, a better best reliability, or fewer contradictions), or nothing is left to try (a gap-finder launched in a later wave than the last collection job, and no collection job is pending).
- **(c) cap:** the plan's `wave cap`, counted in gap-finder rounds (admitted gap-finders plus spent ones). Once the rounds reach the cap, `stoprule.py` prints `"last_round": true` and the conductor creates no more gap-finders; (c) fires when the cap round's collection jobs have all finished, or at once if a round past the cap was admitted.
- Usage never counts: a wave trimmed for usage, or one a usage limit may have cut (`usage.cut_by_limit`: a window at 99% or more when it was marked done, a window that reset while it ran, `--cut`, an all-silent wave, or an unknown usage reading with some job left without a result), never counts toward (b), and (c) counts rounds, not waves. Waves run while a pilot held a fan-out, and gap-finder waves, don't count toward (b) either; collection jobs that rode in a gap-finder wave are credited to the evaluation of the collection wave before it.
- `stoprule.py` decides only between waves: while a wave is in flight it returns `"inflight": true` and changes nothing.
- On firing it writes `stop.json` (`rule`, `reason`, `gaps` with each unmet item's rows, origins and searches tried, and `skipped`) and logs the event. Under rule (b), or rule (c) past the cap, collection jobs still pending are marked failed ("skipped: collection stopped by rule X") and listed as gaps. Each evaluation is appended to `stoprule.jsonl`.

## Estimates (`estimate` jobs, Deep and Campaign)
- Spec: `{"quantity", "unit", "as_of", "geo", "framing": "outside-view|top-down|bottom-up|analog|skeptic", "base", "items", "key", "model"}`. Each framing has a different `base` (engine.md §3.3). There are 5 jobs per quantity, 2 of them on another model tier, and never a template.
- Each estimator records one INFERENCE row (`method` starting `estimate:`, `inputs` = the IDs it used) before it reads any published forecast. Forecasts it finds afterwards are CLAIM rows.
- The conductor combines the ensemble in code: `calc.py RUN --inputs <the 5 estimate IDs, comma-separated> --agg median --claim "..."`, plus `--agg min` and `--agg max` for the spread. `--agg` takes `median`, `mean`, `trimmed_mean`, `min` or `max`, which need at least 2 distinct inputs in one unit, or `count`: the number of input rows (at least 1, each a found, usable row, whatever its value or unit), for a tally such as how many independent reporters state a fact. `trimmed_mean` drops the lowest and highest value of 5 or more. The median is the ensemble's central value, not a reconciliation: when max/min exceeds 1.5, the analyst reconciles the framings (top-down vs bottom-up sizing), never averaging methods. Every --agg row's `method` ends with `shared sources: ` and the sources (origin, else URL, else row) more than one input rests on (walked through calc and estimate rows), each with how many inputs share it (`Census EC 2022 (4 of 5)`), or `none`; only `none` makes an ensemble independent.
- Every row `ledger_add.py` adds gets its ID under a lock on the shard, so concurrent `calc.py` runs never share an ID.
- `calc.py --expr` names the inputs a, b, ... z in order, then x27, x28, ... (the input's position). It refuses `+` or `-` between inputs whose `unit`s differ (`units differ: a (%) + b (usd)`): convert one side first with its own calc row, or pass `--mixed-units '<why>'`, which the row's method records. Products, quotients and powers never clash.

## Sample audit (`audit.py`, Campaign)
- `audit.py sample RUN [--n 60]` draws a stratified random sample (by reliability grade, proportional, at least one per grade, reproducible per run) of the found FACT and CLAIM rows that no verifier has checked and no other verify job holds. It writes `verification/audit-sample.json` and creates verify jobs with `"audit": true` and lenses `refetch, numbers`. Run again (a resume), it returns the same jobs.
- After those jobs and `merge.py`: `audit.py report RUN` writes `verification/audit.json` and a calc row holding the 95% upper bound on the error rate (unsupported or contradicted). That bound is the rule of three (3/n, one-sided 95%) at zero errors, else the Wilson bound (z = 1.96: two-sided 95%, about 97.5% upper). The calc row's inputs are the sampled rows verified correct, so the bound stays citable when errors exist; the error rows' IDs are named in its method. Sampled rows that could not be re-checked (verdict unverified, e.g. a blocked page) are excluded from the bound and listed as `unverifiable`; the calc row's method states their count. The memo's Method note cites the calc ID and states that count.

## Model spec (`RUN/analysis/model.json`, built by `<S>/.venv/bin/python <S>/scripts/model.py RUN RUN/analysis/model.json`)
- `{"inputs": [{"name", "label", "value", "unit", "id" | "judgment"}], "workings": [{"name", "label", "formula", "unit"}], "outputs": [{"name", "label", "formula", "unit", "claim"}], "checks": [{"label", "formula"}], "tests": [{"name", "expect", "tol"}]}`
- Every formula starts with `=` (`"=revenue*(1+growth)"`). Names are lowercase letters, digits and `_`, and never cell addresses like `ab12` or Excel's R1C1 forms (`r`, `c`, `rc`, `r1c1`). Formulas use the names (Excel defined names) and only these functions: SUM, MIN, MAX, AVERAGE, MEDIAN, IF, AND, OR, NOT, ROUND, ABS, PRODUCT, POWER, SQRT, LN, EXP, IFERROR (no WEBSERVICE, no INDIRECT). **No numeric literal other than 0 and 1** may appear in a formula, `.5` and `1e+1` included (FAST: constants are inputs). A formula holds only names, those functions, `0`, `1`, `+ - * / ^`, comparisons, parentheses, commas and spaces: no text, `%`, `$`, or cell, sheet or range references. Input values and test `expect`/`tol` are finite numbers.
- In a Quick run that needs a model, the conductor writes this file, per this section, before SKILL.md §3.8, so the memo can cite the calc rows.
- Every input has an evidence `id` whose ledger value it equals and which is usable, or a `judgment` reason. model.py runs merge.py first, so calc rows made since the last merge (the ensemble's, your own) can be inputs. Control characters in web text are dropped from the workbook.
- The workbook is `deliverables/model.xlsx`: Inputs, Workings, Outputs, Checks, Sources. `recalc.py` recalculates it with LibreOffice. The build fails on any formula error, a check that is not TRUE, or a spot test off by more than `tol`, which is relative.
- Each output becomes a calc row: INFERENCE, `inputs` = the evidence IDs behind it, `method` = `model.xlsx Outputs!C<r>: <formula>` plus any judgment inputs. A rebuild reuses identical rows (same formula, value and inputs). An output resting only on judgment inputs gets no row: cite it with `[J]`.
- In a run with a model, every constructed number the memo reports is a model output: scenario values and weights, the probability-weighted expected value, break-even points, gate thresholds, lever values and sensitivities. calc.py rows are for arithmetic on evidence.
