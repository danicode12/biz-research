# biz-research

A Claude Code skill that researches a business question the way a careful analyst team would, and hands you a decision. It covers market and trend questions ("is X growing, and will it keep growing?") and growth questions for a specific business ("should we add Y?").

You answer a short interview and approve one plan. After that it runs on its own:
- parallel research agents, in English and Spanish;
- official data pulled from BLS, Census and FRED;
- every number backed by a quote from a saved copy of its source;
- independent verifiers who re-check the facts the answer rests on;
- a red team on a different model that attacks the conclusions;
- a grader that checks the result before you see it.

## What you get
Everything lands in `research/<date>-<topic>/` inside the project you ran it from:
- **`deliverables/brief.md`**: a two-page owner brief in plain language. Read this first.
- **`deliverables/memo.md`**: the full decision memo. It has the answer with its likelihood and confidence, key judgments, alternatives, the assumptions it hinges on, indicators to watch, method, and what is still unknown (Residue). Every number carries an evidence ID.
- **`deliverables/model.xlsx`** (when money is involved): the sizing and scenario model, with every input tied to a source or marked as a judgment.
- **`ledger.csv`**: every piece of evidence, with its quote, source, reliability grade and verification verdict.
- **`STATUS.md`**: where the run is, and what it is doing next.

A script blocks delivery if any number in the brief or memo lacks a source that states it.

## Effort tiers
The interview recommends one, and you choose.

| Tier | Good for | Typical scale | Typical time and usage |
|---|---|---|---|
| **Quick** | one or two sub-questions | 5–20 agents | under an hour; a small part of a 5-hour usage window |
| **Deep** | a material decision with several parts | typically 100–250 agents; several hundred if the evidence calls for more rounds | 2–4 hours; most of one 5-hour window |
| **Campaign** | many companies, towns or products, over days | hundreds to thousands of agents | days; it pauses at usage limits and resumes by itself |

Deep and Campaign stop collecting when the evidence is in, or when new searches stop adding anything. Usage limits never cut the research: they only move it later. You can raise the number of research rounds in the plan (for example "wave cap 12") or redirect a run mid-way ("keep digging on competitor pricing").

## Install (once per computer)
Open Claude Code in any folder and say:

> Clone the private GitHub repo danicode12/biz-research into ~/.claude/skills/biz-research (use gh), then read its INSTALL.md and follow it.

The install does all of this, and asks before anything that needs you:
- clones the skill into `~/.claude/skills/biz-research`;
- sets up its Python environment;
- installs the Firecrawl plugin;
- configures the project and verifies everything.

The repo is private, so you need access to `danicode12/biz-research` on GitHub.

**After that, the skill is available in every Claude Code session on your computer**, in the terminal and in VS Code, in any project. Updating later is `git -C ~/.claude/skills/biz-research pull`.

## Use it
1. Open the project where you want the research to live, and say:
   `/biz-research Should my pest control company add commercial termite contracts in San Juan?`
   Or just ask a business question that needs sourced evidence.
2. **First time in a project:** it sets the project up (permissions and a `research/` folder) and asks you to restart the session once. After that it starts right away.
3. **Answer the interview.** If you know facts about your own business (accounts, crews, budget), give them: they can flip the answer.
4. **Deep and Campaign:** switch the session to **auto mode** (the mode selector below the prompt box, or Shift+Tab) before you approve. The run's agents can't answer permission prompts.
5. **Approve the plan** with a normal reply. Then leave it running, with the Mac awake and plugged in.

## Pause, continue, check
- **Pause (Deep and Campaign):** say "pause biz-research". It pauses at a safe point and tells you when it's safe to close.
- **Continue:** in any session in the same project, say `continue biz-research <run folder name>`. It picks up exactly where it stopped and never redoes finished work.
- **Usage limits:** Deep and Campaign pause on their own before your 5-hour window runs out, and resume about 5 minutes after it resets, as long as the session stays open and the Mac is awake. If you closed it, type the continue line after the reset. Claude Code only reports the 5-hour window, so a weekly limit can stop a run mid-way. Nothing is lost: type `continue` after the weekly reset.
- **Progress:** open the run's `STATUS.md`, or ask "how's the run going?".

## Good to know
- **Data coverage:** official series cover the US and Puerto Rico (BLS QCEW and OEWS, Census CBP and the Economic Census, FRED). Elsewhere it relies on the web and Firecrawl. Puerto Rico has its own guide: Spanish sources, government contract registries, and which datasets exclude the island.
- **Honest about gaps:** when data doesn't exist (for example private prices that are never published), the memo says so and lowers its stated confidence rather than guessing.
- **Not covered:** reading your company's confidential documents, and document-based acquisition due diligence. An acquisition question still runs, as general market research. Keep confidential files out of research projects: agents search the web with what they read.
- **Optional settings** (in `~/.claude/settings.json` → `env`):
  - `JINA_API_KEY`: a free key from jina.ai, which speeds up page reading on big runs;
  - `BIZR_CONTACT`: your email, which sec.gov and bls.gov ask scripts for. It is sent to every site the skill reads, so it is off unless you set it.
- **Plugins that add instructions to every agent** (for example a "be minimal" coding-style plugin) can hurt research. The setup check warns about them, and `setup.py configure . --disable-plugin <id>` turns one off in a research project only. To turn some off in every research project, list them in `config/local.json` (never committed):
  `{"disable_plugins_in_research_projects": ["<name>@<marketplace>"]}`

## For maintainers
- **Layout:**
  - `SKILL.md`: the conductor's instructions; `references/engine.md` for Deep and Campaign;
  - `agents/`: role cards (researcher, verifier, estimator, analyst, red-teamer, writer, grader, gap-finder, pilot reviewer);
  - `scripts/`: the bookkeeping (jobs, merge, verification batches, stop rule, usage pacing, the delivery gate), with tests in `tests/`;
  - `engine/wave.js`: the wave workflow, launched by file path;
  - `hooks/`: the mod (usage file, timed auto-resume, raw Firecrawl capture);
  - `playbooks/`, `references/`, `templates/`;
  - `config/shared-keys.env`: free shared Census and FRED keys. The repo is private; regenerate the keys if it is ever made public.
- **Tests:** `python3 -m unittest discover -s tests`.
- **End-to-end records:**
  - `tests/e2e/M2-build-tests.md`: live engine checks;
  - `tests/e2e/M2-deep-run.md`: a full Deep run and the fixes it drove.
