# Installing biz-research (any agent can follow this, step by step)

## Terms used below
- **Quick** is the smallest effort tier: minutes to about an hour on one question or a few related ones, with 3–10 researchers launched directly.
- **Deep** is the middle tier: hours on a multi-part question, run as engine waves of about 100–250 agents.
- **Campaign** is the largest tier: days, hundreds to thousands of agents on the same engine, pausing and resuming around usage limits.
- **Auto mode** is Claude Code's auto permission mode, chosen in the mode selector below the prompt box or with Shift+Tab. Deep and Campaign runs need it because their workflow agents cannot answer a permission prompt.

## What you need
- **Claude Code**, in the terminal or in VS Code. Deep and Campaign runs use its Workflow tool and auto mode.
- **macOS.** The steps below use Homebrew, and long runs use `caffeinate` to keep the Mac awake. The scripts and tests are plain Python, but the install has only been written for a Mac.
- **Python 3.10 or newer** and `git`. `setup.py verify` rejects older versions: its preflight line FAILs with "Python 3.10+ required". The scripts use the standard library only. `setup.py install` adds a virtual environment with `openpyxl` and `pdfplumber` for spreadsheets and PDFs.
- **Free Census and FRED API keys** (step 3).
- **The Firecrawl plugin** (step 5). Its free plan works but is slow for parallel research.
- **Optional: LibreOffice.** It recalculates the Excel model a Deep run builds. Without it, runs deliver no `model.xlsx`.
- **Optional: poppler and tesseract.** `pdftotext` reads PDFs (the venv's `pdfplumber` is the fallback), and tesseract reads scanned documents, in Spanish too.
- **Optional: Node.** Only the tests use it, to run `hooks/logic.mjs` and `engine/wave.js`. Those tests skip themselves without it.

Work through the steps in order and report each step's result to the user. Wherever a step says **Ask the user**, stop, ask, and wait for the answer. Shell variables do not persist between your commands, so substitute the absolute install path for `$S` in every command.

## Before step 1: prerequisites
- `python3 --version` must print 3.10 or newer. On a fresh Mac, `python3` may instead open a dialog to install the Command Line Tools: **Ask the user** to click Install and wait for it, then re-check. If the version is older, **Ask the user** to approve `brew install python`, then re-check. If it still prints the old version, this shell has not picked up Homebrew's Python: **Ask the user** to restart Claude Code and say "continue INSTALL.md before step 1".
- `brew --version` (Homebrew). If `brew` is not installed, **Ask the user** whether to install it. Homebrew is needed for the optional document tools and for a newer Python. Its installer asks for the user's Mac password, so the user runs it in Terminal: `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`.
- `git --version` must print a version. On a fresh Mac it comes with the Command Line Tools above.

## 1. Get the skill
The repo is public, so the clone needs no GitHub account: `https://github.com/danicode12/biz-research`.
- For all projects:
  `git clone https://github.com/danicode12/biz-research ~/.claude/skills/biz-research`
- For one project only:
  `git clone https://github.com/danicode12/biz-research <project>/.claude/skills/biz-research`
- To update later: `git -C <install path> pull`
- If the clone fails, check the network and the URL, retry once, then **Ask the user**.
- A symlink works too: if the clone lives elsewhere, `ln -s <clone path> ~/.claude/skills/biz-research`. Step 4 then covers both the installed path and the resolved path.
- The usage and auto-resume mod (`hooks/`) loads automatically from the skills folder, so there is nothing to install or enable. Never also install the skill as a marketplace plugin or name it in `CLAUDE_CODE_PLUGIN_DIRS`: the skill keeps its bare name, but the other copy's mod and code run instead of this one (and the skill is also listed as `/biz-research:biz-research`).
- A project-level install (`<project>/.claude/skills/biz-research`) loads the mod and the `biz-research:*` agents only once that folder is trusted. Only the user can grant that: step 6 asks them to do it.

`S` = the absolute install path. Write it into every later command.

## 2. Find the Claude Code CLI (needed for the `claude plugin` commands in step 5)
Check `which claude`. In VS Code it is often not on PATH. It is bundled at:
`~/.vscode/extensions/anthropic.claude-code-<version>-<platform>/resources/native-binary/claude`
Pick the highest version and this machine's platform suffix: `ls -d ~/.vscode/extensions/anthropic.claude-code-* | sort -V | tail -1`, then append `/resources/native-binary/claude`. Call this path `<claude>` below. If there is no `claude` on PATH and no bundled CLI, **Ask the user** where the Claude Code CLI is.

## 3. Python environment and tools
Run `python3 $S/scripts/setup.py install`. It creates `$S/.venv` with openpyxl and pdfplumber (system pip is often blocked) and lists missing tools. It prints JSON whose `missing_binaries` field maps each missing tool to its Homebrew command, then repeats the commands. On a machine with none of the three tools:
```
{
  "venv": "<S>/.venv",
  "missing_binaries": {
    "pdftotext": "brew install poppler",
    "tesseract": "brew install tesseract tesseract-lang",
    "soffice": "brew install --cask libreoffice"
  }
}
Ask the user before running these Homebrew commands:
brew install poppler
brew install tesseract tesseract-lang
brew install --cask libreoffice
```
`missing_binaries` is `{}` when all three are installed. **Ask the user** before running any Homebrew command it prints. If `brew` is not installed, **Ask the user** whether to install Homebrew first:
- `brew install poppler` (pdftotext)
- `brew install tesseract tesseract-lang` (OCR, including Spanish)
- `brew install --cask libreoffice` (recalculating Excel models)

If the user declines one, step 7 shows FAIL for that tool. That is acceptable for poppler and tesseract: the venv's `pdfplumber` reads PDFs without `pdftotext`, and tesseract is only needed for scanned documents. LibreOffice builds the xlsx models of Deep runs: if the user declines it, step 7's soffice and LibreOffice lines FAIL, which you ACCEPT after telling the user that runs then cannot build an xlsx model (the analyst reports it as a gap).
If the LibreOffice recalc check times out on its first run, open LibreOffice once from Finder (a freshly installed app waits behind macOS's Gatekeeper prompt).

**Data keys.** `govdata.py` pulls Census (CBP) and FRED series with an API key for each. BLS QCEW needs none. Both keys are free:
1. `cp $S/config/shared-keys.env.example $S/config/shared-keys.env`
2. **Ask the user** to get a Census key (https://api.census.gov/data/key_signup.html) and a FRED key (https://fred.stlouisfed.org/docs/api/api_key.html) and to paste each in place of `PASTE_YOUR_KEY_HERE` in `$S/config/shared-keys.env`. Git ignores that file; never commit it.

Keys with the same names in `~/.claude/settings.json` → `"env"` work too, and win over the file. Without the keys: `setup.py check` lists each one as missing at the start of every run, step 7's preflight and official-data lines FAIL, and a Census or FRED pull fails and is recorded as a blocked job. QCEW pulls and web research still work.

## 4. Configure the project that will hold research
Run from the root of the project that will hold research: `python3 $S/scripts/setup.py configure .`. If it is unclear which project will hold research (for example, you are in the home folder), **Ask the user** first. This writes `.claude/settings.local.json`:
- env: 100k web searches per session, 64 concurrent subagents, 64 workflow agents
- `workflowSizeGuideline: unrestricted`
- allow rules: WebSearch, WebFetch, Workflow, the Firecrawl search/scrape tools, `Edit(research/**)`, caffeinate, and `python3 <S>/scripts/*` and `<S>/.venv/bin/python *` for both the installed path and the resolved (symlink-free) path
- deny rules: agents can't edit the files that only scripts write, or the skill folder itself
- `additionalDirectories`: the skill folder (both path forms), because the Workflow tool runs `<S>/engine/wave.js` by path only from the project or an added directory
- `enabledPlugins`: if this install's `config/local.json` (never committed) lists `"disable_plugins_in_research_projects": ["name@marketplace"]`, those plugins are turned off in this project only, never in the user's own settings. Use it for a plugin whose hook adds instructions to every subagent that work against thorough research (for example a "be minimal" coding style). Ask the user before adding one. `setup.py check` prints a WARNING naming any enabled plugin, or settings hook, whose `SubagentStart` or `UserPromptSubmit` hook adds text to every subagent or prompt. `setup.py configure <project> --disable-plugin <id>` turns one off in that project only.
- creates the project's research/ folder and its .biz-research marker (the mod acts only in a project that has it)

It never writes `autoContinueAtUsageLimit` into project settings (there, it turns auto-continue off).

## 5. Install the Firecrawl plugin
The skill's search tools are named `mcp__plugin_firecrawl_firecrawl__*` and exist only once this plugin is installed. Use the CLI from step 2:
1. `<claude> plugin marketplace list`. If `claude-plugins-official` is not listed, run `<claude> plugin marketplace add anthropics/claude-plugins-official`.
2. `<claude> plugin install firecrawl@claude-plugins-official`
3. `<claude> plugin list` should show `firecrawl@claude-plugins-official` as enabled.

If `plugin install` asks for a confirmation the agent cannot give, **Ask the user**. The Firecrawl tools only become callable after the restart in step 6.

## 6. Restart and authenticate (user-only steps)
You cannot do these yourself. Deliver ALL of the following to the user in ONE message, before the restart:
- (a) Restart Claude Code: open a new session in this project, so the step 4 env values and the new plugin load.
- (b) In the new session, run `/mcp`, choose firecrawl and authenticate (interactive browser OAuth). The Hobby plan ($19/mo) or higher is recommended; the free plan's 10 requests/min throttles parallel research.
- (c) Only if the skill was installed for one project only (`<project>/.claude/skills/biz-research`): before restarting, run `<claude>` (the CLI from step 2) once in a terminal in that project folder and answer "Yes, I trust this folder". Without that trust the mod and the `biz-research:*` agents do not load.
- (d) Then say in the new session: **"continue INSTALL.md at step 7, skill installed at <S>"**, with the real absolute install path filled in for `<S>`. If this restart was requested by step 7 (a retry), the message is **"continue INSTALL.md at step 7 (retry), skill installed at <S>"**. Wait for the user before going on.

Note for the resuming agent: if the path was not given, look for `~/.claude/skills/biz-research/INSTALL.md`, then `<project>/.claude/skills/biz-research/INSTALL.md`.

Other keys and accounts:
- **Census and FRED:** set in step 3, in `$S/config/shared-keys.env` or as `CENSUS_API_KEY` and `FRED_API_KEY` in `~/.claude/settings.json` → `"env"`.
- **Recommended for Deep and Campaign:** `JINA_API_KEY` (a free key from jina.ai) in the same `"env"`: without it, fetch.py paces Jina Reader to about 20 reads a minute across the project's agents. `BIZR_CONTACT` (the user's email) in the same `"env"`: fetch.py names it in its User-Agent, which sec.gov and bls.gov require of scripts. It is sent to every site fetch.py reads, as crawlers do, and nothing sets it by default. **Ask the user** before adding either.
- **Privacy:** before using confidential company documents, check claude.ai → Settings → Privacy (model training).

## 7. Verify
Run `python3 $S/scripts/setup.py verify .` from the root of the configured project, in the session started in step 6. The official-data check needs network access to BLS, Census and FRED. Every line must PASS, with three kinds of accepted exception: poppler (pdftotext), tesseract (+ Spanish) and LibreOffice (soffice, and the recalculation line) may FAIL if the user declined them in step 3; the preflight and official-data lines may FAIL if the user chose not to add the Census and FRED keys in step 3, and only for that reason; and the usage mod line may FAIL in the accepted cases below. Then `verify` exits non-zero, and that is expected. The lines are:
- preflight
- the venv
- pdftotext, tesseract (+ Spanish), soffice
- the official-data known-answer tests
- the usage mod: the usage file was written in this session. If it FAILs, run `python3 $S/scripts/setup.py check .` and act on each WARNING line once. Do not loop on restarts: **if the message that brought you to step 7 says "(retry)", one restart already happened, so ACCEPT any remaining usage-mod FAIL (as in the "switched off" case below), tell the user, and continue.** Otherwise:
  - `disableAllHooks is true in <file>`: **Ask the user** to remove it from that settings file, then restart with the step 6 (d) "(retry)" message. If the user declines, ACCEPT the FAIL as in the "switched off" case below.
  - `project-level install ... trusted`: **Ask the user** to run `<claude>` in a terminal in that folder and answer "Yes, I trust this folder" (step 6 (c)), then restart with the step 6 (d) "(retry)" message. If the user declines, ACCEPT the FAIL as in the "switched off" case below.
  - `CLAUDE_CODE_PLUGIN_DIRS names ...` or `a marketplace plugin named biz-research is installed`: **Ask the user** to remove the `CLAUDE_CODE_PLUGIN_DIRS` entry (process env or `~/.claude/settings.json` env) or to uninstall the plugin (`<claude> plugin uninstall biz-research@<marketplace>`), then restart with the step 6 (d) "(retry)" message. If the user declines, ACCEPT the FAIL as in the "switched off" case below and say that the other copy's mod runs instead of this one.
  - `hooks modules look switched off for this account` or `managed settings allow only managed hooks`: ACCEPT the FAIL and continue. The account or an organization policy turns hooks modules off, so nothing here can fix it. It means no proactive pause before a usage limit and no auto-resume. After a limit, the user says "continue biz-research <run>" in a session (terminal sessions also have Claude Code's native auto-continue). The skill still works, and usage never limits scope.
  - `this copy is not the one at ~/.claude/skills/biz-research`: the install is not where the skills folder looks. Fix step 1 (clone or symlink there).
  - No WARNING explains it: **Ask the user** to restart once with the step 6 (d) "(retry)" message (the usage file appears after the first hooks-module load). In the retry session, the "(retry)" rule above applies: ACCEPT and continue.
- `engine/wave.js` passes the workflow-script checks
- LibreOffice recalculates a test workbook

Step 7's verify ends when every line other than the mod line PASSes (apart from the declined Homebrew tools, LibreOffice included, and the two key-dependent lines if the keys were declined) and the mod line either PASSes or shows one of the accepted cases above.

Then do the AGENT CHECKS it prints: one WebSearch, one Firecrawl search, and AGENT CHECK 3, the engine smoke run. For AGENT CHECK 3, call the Workflow tool with the printed scriptPath and args, then run the printed `setup.py smoke-check` command, which must print PASS. Fix each FAIL with the hint printed next to it. If the Firecrawl search fails with an unknown-tool or auth error, return to step 6.

## 8. Use it
In the configured project: `/biz-research <your question>`. Or ask a business research question in plain language.

**Deep and Campaign runs need auto mode.** Tell the user: before approving a Deep or Campaign plan, switch the session's permission mode to auto (the mode selector below the prompt box, or Shift+Tab). The run's workflow agents cannot answer permission prompts, and the project's allow rules cover only the skill's own scripts, so in any other mode the agents stall. A Quick run works in any mode, with more prompts.
