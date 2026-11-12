# Analysis campaign: conductor procedure

An analysis campaign re-plans from a finished run. It carries that run's verified ledger forward, adds the owner's internal documents (verified locally), and builds the plan with many narrow analysts whose outputs are checked, reduced and integrated into one model and one short decision document.

Quality comes first, then cost, then speed: the agent count is a ceiling, never a target. Every command is `python3 <S>/scripts/<name>.py ...` with `<S>` and `RUN` expanded (`model.py` runs with `<S>/.venv/bin/python`). Waves run exactly as engine.md §2 steps 1 and 3–5 say (`jobs.py lock`, `usage.py fit`, `status.py mark-launch`, the Workflow with `<S>/engine/wave.js`, `status.py mark-done`, `merge.py`); this file says which jobs to create and what to check between waves. Create once: before any `jobs.py new`, check the keys that exist (`grep -h '"key"' RUN/jobs/*.json`). Pass the new roles to `--typed` only when this session lists their `biz-research:<role>` agent types (engine.md §1 step 7).

**Confidentiality.** Internal documents never leave the machine: only `intake.py` reads them, and internal rows (URLs on a `.invalid` host) are verified only by `intake.py check` (`jobs.py verify-batches` and `audit.py` never pick them, and a verify job with `"local": true` is never launched). The new agent roles have no web tools; the red team does, and it never receives packs or internal figures (its spec carries the confidentiality hint from the plan).

## 0. Carry-in
1. With the owner, write BRIEF.md and PLAN.md (SKILL.md §1–2) with a `**Carry:** <source run folder>` line, the Engine line (`wave cap`, `usage per job`, `gap cap`), the key questions and the checklist. The owner approves PLAN.md once.
2. `run_init.py carry research/<new run> --from research/<source run>`, then copy the approved BRIEF.md and PLAN.md into the new run and `run_init.py checklist RUN`.
3. `status.py log RUN stage "carried" --next "analysis-campaign 1: intake"`.

## 1. Intake (repeat for every new internal document)
1. `jobs.py new RUN datapull '{"recipe": "internal", "items": [<items it serves>], "key": "intake:<slug>"}'` → job `d<NN>`.
2. `intake.py extract RUN <file> --job d<NN> --client <client> --slug <slug>`. Read the text it saved (the printed `path`) yourself.
3. Add one row per figure the plan needs with `ledger_add.py` (job `d<NN>`; quote verbatim from the snapshot; reliability A audited, B compiled or management-prepared, C verbal answers, which are CLAIM).
4. Write the feet (the parts that must add to a total: divisions to company, lines to totals) as JSON and run `intake.py check RUN --job d<NN> --feet <file>`. Every row must come back supported (it exits 1 and prints `unsupported` and `unverified` lists otherwise). An `unsupported` row's value is not in its quote, or its quote is not in the snapshot: a transcription error. It stays refuted (the most severe verdict wins), so never edit it in place: add the corrected row under a new datapull job for the same document (step 1, then `intake.py extract` again with the new job) and check that job. An `unverified` row belongs to a foot that does not add up: fix the feet file (or the part's row) and run the check again (a later `supported` verdict replaces `unverified`), or, when the document itself does not add up, disclose it. Then close each datapull job: write `RUN/jobs/d<NN>.result.json` (`{"status": "complete", "summary": "<document>: <n> rows, checked locally"}`) and run `jobs.py validate RUN d<NN>`.
5. **Bridge.** When two internal sources measure the same quantity on different bases (a management P&L against audited statements), build the bridge with `calc.py`: one calc row per reconciling item (reclassification, revenue timing, entity scope) and one for the unexplained remainder. The remainder becomes an owner question.
6. `merge.py RUN`. For a later document, after this step: `tags.py RUN rule`, then `packs.py RUN affected` (leaves whose pack membership, contrary flags or tags changed; not credibility or verification churn), then `packs.py RUN build <leaf>` for each leaf it lists (the leaf agents read the saved pack, and `affected` compares against it). Rerun only those leaves (edit each leaf job's spec, adding `"rerun": <n>`, so its attempts reset), then their checks, reducers and synths, and the integrator. Rerun the tournament only if a driver input or a pillar headline moved by more than the plan's tolerance.
7. `status.py log RUN stage "intake done" --next "analysis-campaign 2: index"`.

## 2. Question tree and index
1. Write `RUN/analysis/tree.json` (spec §4.4): the vocab (account, line, topic, geo, period, entity, basis; each value with its keywords), `by_item`, `by_key`, the pillars, sub-questions and leaves. Give each leaf narrow `tags` (one pack of at most 300 rows), mark the 6–8 driver leaves `"driver": true`, mark 2–3 pilot leaves per pillar (`"pilot": true`), and give every leaf whose answer the source run already established a `known_answer` with `value` and `tol`.
2. Render it as `RUN/TREE.md` (pillars → sub-questions → leaves, drivers and pilots marked) and get the owner's approval once. `status.py log RUN approval "tree"`.
3. `tags.py RUN rule`. If the remainder is large, create the tag jobs: `tags.py RUN batches --out RUN/jobs/tag-specs.jsonl`, then `jobs.py new RUN tag @RUN/jobs/tag-specs.jsonl`; run waves until `empty`. Then the audit: `jobs.py new RUN tag '<the JSON tags.py RUN audit prints>'`, a wave, and `tags.py RUN agreement <t>`. Any field below 0.9 agreement: fix the vocab or the tagger's batches and tag again.
4. `packs.py RUN build --all`. Read three packs yourself: do they hold what their leaf needs? Widen or narrow tags in tree.json, then build again.
5. `status.py log RUN stage "indexed" --next "analysis-campaign 3: leaves"`.

## 3. Leaves, checks and ensembles
1. One template per pillar: `jobs.py template RUN leaf-<pillar> @<file>` with `{"type": "leaf", "instructions": "<what a good card for this pillar looks like>"}`.
2. One leaf job per leaf: `jobs.py new RUN leaf '{"template": "leaf-<pillar>", "leaf": "<leaf id>", "key": "leaf:<leaf id>", "pilot": <true for pilots>}'`. Pillars with 5 or more leaves pilot automatically (`launchable` holds the rest until a `pilotreview` job has read the pilots; the pilot reviewer compares known answers). For a pillar with fewer than 5 leaves, run its pilot leaves first by creating the others only after you have read the pilot cards.
3. Driver ensembles: for each driver leaf, 5 estimate jobs with different framings, outside view first (engine.md §3 estimates), with a fixed `unit` string in each spec. Then `calc.py RUN --inputs <the estimate row IDs> --agg median|min|max --claim "<quantity> (median of <n> estimates)"` (engine.md §3 step 8).
4. Run waves until `empty`. After each wave, read the refusals mark-done prints: a card refused by `cards.py` reruns with the reason.
5. Checks: one `check` job per load-bearing card (drivers, pilots, and any card a reducer will cite): `jobs.py new RUN check '{"card": "<l>", "key": "check:<l>", "after": ["<l>"]}'`. A failing check sends its leaf back once (edit the leaf spec: `"fix": "<the check's notes>"`); if it fails again, the card is low confidence and may not carry a headline or a driver input.
6. **Gate (stage 4).** Sample 10 passing cards and check them yourself against their rows. Any miss: raise the checker's bar (add the miss to every check spec as `"watch"`) and rerun the checks. Then read the cards against PLAN.md's key questions: does each sub-question have what it needs? `status.py log RUN gate "leaves: pass"` or a fix list.

## 4. Capped gap jobs
1. Collect every card's `gaps`. Keep only those whose `would_change` names a decision or a driver input. At most `gap_cap` (plan.json) collect jobs in the whole run, red-team checks included: `jobs.py new RUN collect '{"question": "<need>", "items": [...], "key": "gap:<leaf>:<n>"}'`, with the plan's confidentiality hint.
2. Waves until `empty`; `jobs.py verify-batches RUN`, then `--adjudicate`, each with waves until `empty`; `tags.py RUN rule`; `packs.py RUN affected`, then `packs.py RUN build <leaf>` for each leaf it lists; rerun those leaves and their checks.

## 5. Reduce, synthesize, integrate
1. One reduce job per sub-question: `{"sub": "<id>", "cards": [<leaf jobs>], "key": "reduce:<sub>", "after": [<its leaves and their checks>]}`. Read the first two reducers' output before the rest run (create the others after).
2. Unresolved conflicts on a driver: three judge jobs `{"mode": "adjudicate", "question", "ids", "key": "adjudicate:<sub>:<n>", "model": "<a tier>"}` on different model tiers; still unresolved, it becomes a scenario.
3. One synth job per pillar: `{"pillar": "<P>", "reducers": [...], "key": "synth:<P>", "after": [<its reducers>]}`. Read the first one before the rest run.
4. One integrate job: `{"key": "integrate", "after": [<every synth>]}`. It is complete only when `model.py --modules` printed `"ok": true` (every check TRUE). If it wrote `{"status": "blocked", "routes": [...], "gaps": [...]}` instead, `jobs.py` still counts it done and the tournament would start without a model, so read the result first: a `gaps` entry names a pillar module's problem, so rerun that pillar's synth with a `fix_list` and then the integrator (edit its spec, `"rerun": <n>`); otherwise fix `analysis/model/core.json` yourself, run `<S>/.venv/bin/python <S>/scripts/model.py RUN --modules RUN/analysis/model` until it prints `"ok": true`, and rerun the integrator. After 3 rejected results the job fails: do the same.
5. **Gate (stage 6).** Read the pillar files and the integrate summary against the key questions. `status.py log RUN gate "model: pass"` or a fix list (rerun the synth or the integrator with `fix_list`).

## 6. Tournament
1. Two strategist jobs (`{"key": "strategist:<n>", "after": ["<integrate job>"]}`). Merge their strategies into at most 5 distinct ones in `RUN/analysis/strategies/merged.md` (log the duplicates you dropped).
2. One red-team job per strategy (`jobs.py new RUN redteam '{"model": "<another tier>", "budget": {"searches": 15}, "key": "redteam:<strategy>", "strategy": "<name>"}'`); its evidence checks become gap jobs within `gap_cap` (§4).
3. Three judge jobs `{"mode": "rank", "key": "rank:<n>", "model": "<tier>"}` on different tiers where available; take the median rank. One judge job `{"mode": "advocate", "leader": "<1st>", "runner_up": "<2nd>", "key": "advocate"}`.
4. Write `RUN/analysis/tournament.json`: `{"ranks": {...}, "median": [...], "chosen": "<name>", "dissent": [...], "advocate": "<strongest point>"}`.
5. **Gate (stage 7).** Does the chosen strategy answer the owner's decision within the constraints? `status.py log RUN gate "tournament: pass"`.

## 7. Write, read, grade
1. `jobs.py new RUN write '{"deliverable": "deliverables/decision.md", "brief": "deliverables/brief.md", "shape": "decision", "fix_list": []}'`; waves.
2. A reader job (`{"key": "reader:<round>"}`); its issues go into the next write job's `fix_list`.
3. Then SKILL.md §3.8 with engine.md §4.3's changes (resolve, re-verification of every cited ID, the grader against PLAN.md's checklist, at most 3 fix rounds), and SKILL.md §4–5 (deliver, lessons). Deliverables stay local.
