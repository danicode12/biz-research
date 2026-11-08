# Installing biz-research (any agent can follow this, step by step)

Work through the steps in order and report each step's result to the user. Wherever a step says **Ask the user**, stop, ask, and wait for the answer. Shell variables do not persist between your commands, so substitute the absolute install path for `$S` in every command.

## Before step 1: prerequisites
- `python3 --version` must print 3.10 or newer. If not, **Ask the user** to approve `brew install python`, then re-check.
- `brew --version` (Homebrew). If `brew` is not installed, **Ask the user** whether to install it. Homebrew is needed for the optional document tools and for a newer Python.
- `gh auth status` must show a logged-in account. The repo is private. If `gh` is missing, **Ask the user** to approve `brew install gh`, then re-check. If gh is not logged in, **Ask the user** to run `gh auth login` (or to give you SSH access to GitHub).
- If `git clone` in step 1 fails with an auth or 404 error, stop and **Ask the user** to get collaborator access from the owner (danicode12).

## 1. Get the skill
The repo is private: `https://github.com/danicode12/biz-research`.
- For all projects:
  `git clone https://github.com/danicode12/biz-research ~/.claude/skills/biz-research`
- For one project only:
  `git clone https://github.com/danicode12/biz-research <project>/.claude/skills/biz-research`
- To update later: `git -C <install path> pull`
- If the clone fails with an authentication error and `gh auth status` shows you are logged in, run `gh auth setup-git` and retry once. As an alternative, use `gh repo clone danicode12/biz-research <path>`. Only if it still fails (auth error or 404): **Ask the user** for collaborator access from danicode12.
- A symlink works too: if the clone lives elsewhere, `ln -s <clone path> ~/.claude/skills/biz-research`. Step 4 then covers both the installed path and the resolved path.

`S` = the absolute install path. Write it into every later command.

## 2. Find the Claude Code CLI (needed for the `claude plugin` commands in step 5)
Check `which claude`. In VS Code it is often not on PATH. It is bundled at:
`~/.vscode/extensions/anthropic.claude-code-<version>-<platform>/resources/native-binary/claude`
Pick the highest version and this machine's platform suffix: `ls -d ~/.vscode/extensions/anthropic.claude-code-* | sort -V | tail -1`, then append `/resources/native-binary/claude`. Call this path `<claude>` below. If there is no `claude` on PATH and no bundled CLI, **Ask the user** where the Claude Code CLI is.

## 3. Python environment and tools
Run `python3 $S/scripts/setup.py install`. It creates `$S/.venv` with openpyxl and pdfplumber (system pip is often blocked) and lists missing tools. **Ask the user** before running any Homebrew command it prints. If `brew` is not installed, **Ask the user** whether to install Homebrew first:
- `brew install poppler` (pdftotext)
- `brew install tesseract tesseract-lang` (OCR, including Spanish)
- `brew install --cask libreoffice` (recalculating Excel models)

If the user declines one, step 7 shows FAIL for that tool. That is acceptable only for poppler, tesseract and LibreOffice in M1, because document processing arrives in M3.

## 4. Configure the project that will hold research
Run from the root of the project that will hold research: `python3 $S/scripts/setup.py configure .`. If it is unclear which project will hold research (for example, you are in the home folder), **Ask the user** first. This writes `.claude/settings.local.json`:
- env: 100k web searches per session, 64 concurrent subagents, 64 workflow agents
- `workflowSizeGuideline: unrestricted`
- allow rules: WebSearch, WebFetch, Workflow, the Firecrawl search/scrape tools, `Edit(research/**)`, caffeinate, and `python3 <S>/scripts/*` and `<S>/.venv/bin/python *` for both the installed path and the resolved (symlink-free) path
- deny rules: agents can't edit the files that only scripts write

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
- (c) Then say in the new session: **"continue INSTALL.md at step 7, skill installed at <S>"**, with the real absolute install path filled in for `<S>`. Wait for the user before going on.

Note for the resuming agent: if the path was not given, look for `~/.claude/skills/biz-research/INSTALL.md`, then `<project>/.claude/skills/biz-research/INSTALL.md`.

Other keys and accounts:
- **Census and FRED:** free shared keys ship in `$S/config/shared-keys.env`. Personal keys named `CENSUS_API_KEY` and `FRED_API_KEY` in `~/.claude/settings.json` → `"env"` override them.
- **Optional:** `JINA_API_KEY` in the same `"env"` raises Jina Reader's limits.
- **Privacy:** before using confidential company documents, check claude.ai → Settings → Privacy (model training).

## 7. Verify
Run `python3 $S/scripts/setup.py verify .` from the root of the configured project. The official-data check needs network access to BLS, Census and FRED. Every line must PASS, except that poppler (pdftotext), tesseract (+ Spanish) and LibreOffice (soffice) may FAIL in M1 if the user declined Homebrew. In that case `verify` exits non-zero, and that is expected. The lines are:
- preflight
- the venv
- pdftotext, tesseract (+ Spanish), soffice
- the official-data known-answer tests

Then do the AGENT CHECKS it prints: one WebSearch, and one Firecrawl search. Fix each FAIL with the hint printed next to it. If the Firecrawl search fails with an unknown-tool or auth error, return to step 6.

## 8. Use it
In the configured project: `/biz-research <your question>`. Or ask a business research question in plain language.
