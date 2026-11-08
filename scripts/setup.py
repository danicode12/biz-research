"""Install, configure, check and verify biz-research. INSTALL.md walks through these in order."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from common import MARKER, SKILL_DIR, claude_process, key, parse_iso
from recalc import find_soffice

ENV = {"CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION": "100000",
       "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": "64",
       "CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS": "64",
       "BASH_DEFAULT_TIMEOUT_MS": "300000"}  # a paced Jina read with its retry, or a big PDF, outlasts Bash's 2 min
DENY = ["Edit(research/**/STATUS.md)", "Edit(research/**/ledger.csv)", "Edit(research/**/checklist.json)",
        "Edit(research/**/coverage.json)", "Edit(research/**/*.done)",
        # engine state: written only by jobs.py, usage.py, status.py, stoprule.py and the mod
        "Edit(research/**/plan.json)", "Edit(research/**/fit.json)", "Edit(research/**/waves.jsonl)",
        "Edit(research/**/stoprule.jsonl)", "Edit(research/**/stop.json)", "Edit(research/**/.lock)",
        "Edit(research/**/templates/**)", "Edit(research/.active.json)", "Edit(research/.usage.json)",
        # the mod's Firecrawl captures (a forged one would pass as "mod-capture"), and the log the stop rule trusts
        "Edit(research/.fc-*.json)", "Edit(research/**/log.jsonl)",
        # fetch.py's own files: the keyless Jina pacing and the log of refused fetches
        "Edit(research/.jina-slots)", "Edit(research/**/sources/fetch-log.jsonl)"]
VENV = SKILL_DIR / ".venv"
LOCAL_CONFIG = SKILL_DIR / "config" / "local.json"  # this install's own choices; .gitignored, never shared
PY_PACKAGES = ["openpyxl", "pdfplumber"]
BINARIES = {"pdftotext": "brew install poppler", "tesseract": "brew install tesseract tesseract-lang",
            "soffice": "brew install --cask libreoffice"}
AGENT_CHECKS = """AGENT CHECKS (the conductor must do these itself; scripts cannot):
1. Run one WebSearch (e.g. "Puerto Rico pest control"). It must return results. If it is denied or capped, STOP:
   research would silently fall back to training data.
2. Run one mcp__plugin_firecrawl_firecrawl__firecrawl_search with limit 3. If it is missing, ask the user to run /mcp
   and authorize Firecrawl. The run may continue on built-in search only, and PLAN.md must say so."""
SMOKE_JOBS = 3
SMOKE_CHECK = """AGENT CHECK 3 (engine smoke run; a script cannot launch a workflow, so you do it):
Call the Workflow tool with scriptPath "{wave}" and these args, exactly:
{args}
When it returns, run: python3 {skill}/scripts/setup.py smoke-check {run}
It must print PASS. That proves the wave workflow starts by file path, sends each job to its role-card agent, and that
the agents' results pass jobs.py validate. It cannot prove there were no permission prompts or show concurrency:
watch the session while it runs; any prompt is a FAIL to fix with setup.py configure."""


def skill_dirs():
    # SKILL_DIR is symlink-resolved; a symlinked install is invoked by its unresolved path, so cover each form.
    dirs = [str(SKILL_DIR), os.path.abspath(Path(__file__).parent.parent)]
    home = Path.home() / ".claude" / "skills" / "biz-research"
    if home.exists():
        dirs.append(str(home))
    return list(dict.fromkeys(dirs))


def allow_rules():
    dirs = skill_dirs()
    return (["WebSearch", "WebFetch", "Workflow", "Edit(research/**)",
             "mcp__plugin_firecrawl_firecrawl__firecrawl_search",
             "mcp__plugin_firecrawl_firecrawl__firecrawl_scrape", "Bash(caffeinate *)"]
            + [f"Bash(python3 {d}/scripts/*)" for d in dirs] + [f"Bash({d}/.venv/bin/python *)" for d in dirs])


def _load(path):
    """Settings dict from path ({} if absent); None if not a valid JSON object."""
    if not path.exists():
        return {}
    try:
        s = json.loads(path.read_text())
    except ValueError:
        return None
    return s if isinstance(s, dict) else None


def research_disabled_plugins():
    """Plugins this install's owner turned off in research projects (config/local.json
    {"disable_plugins_in_research_projects": ["name@marketplace"]}), e.g. one whose hook adds instructions to every
    subagent that fight thorough research. Only the project's settings change; the user's own never do."""
    try:
        names = json.loads(LOCAL_CONFIG.read_text()).get("disable_plugins_in_research_projects")
    except (OSError, ValueError, AttributeError):
        return []
    return [n for n in names if isinstance(n, str) and n] if isinstance(names, list) else []


CONTEXT_EVENTS = ("SubagentStart", "UserPromptSubmit")  # hook events whose output joins an agent's or a prompt's context


def _context_events(hooks):
    """The context-adding events a hooks object declares (a settings file's "hooks", or a hooks.json's)."""
    h = hooks.get("hooks", hooks) if isinstance(hooks, dict) else {}
    return {e for e in CONTEXT_EVENTS if isinstance(h, dict) and h.get(e)}


def _plugin_events(root):
    """Context-adding hook events a plugin declares: hooks/hooks.json, plus plugin.json's "hooks" (a path, an inline
    object, or a list of either)."""
    events = _context_events(_load(root / "hooks" / "hooks.json") or {})
    decl = (_load(root / ".claude-plugin" / "plugin.json") or {}).get("hooks")
    for h in decl if isinstance(decl, list) else [decl]:
        if isinstance(h, str):
            events |= _context_events(_load((root / h).resolve()) or {})
        elif isinstance(h, dict):
            events |= _context_events(h)
    return events


def context_hooks(project=".", home=None):
    """[(kind, source, events)] for every settings file, and every plugin enabled for this project, whose hooks add
    context: a SubagentStart hook reaches every research agent, a UserPromptSubmit hook every prompt. kind is
    "settings" (source: the file) or "plugin" (source: its id). Read-only; the biz-research mod is a hooks module,
    not a plugin."""
    home, project = Path(home or Path.home()), Path(project).resolve()
    d = lambda x: x if isinstance(x, dict) else {}  # noqa: E731
    files = [home / ".claude" / "settings.json", project / ".claude" / "settings.json",
             project / ".claude" / "settings.local.json"]
    settings = [d(_load(f)) for f in files]
    out = [("settings", str(f), sorted(ev)) for f, s in zip(files, settings) for ev in [_context_events(d(s.get("hooks")))] if ev]
    enabled = {}
    for s in settings:  # user < project < local: the last file that names a plugin decides
        enabled.update(d(s.get("enabledPlugins")))
    installed = d(d(_load(home / ".claude" / "plugins" / "installed_plugins.json")).get("plugins"))
    for pid, on in enabled.items():
        if on is not True or str(pid).split("@")[0] == "biz-research":
            continue
        events = set()
        for inst in installed.get(pid) if isinstance(installed.get(pid), list) else []:
            if isinstance(d(inst).get("installPath"), str):
                events |= _plugin_events(Path(inst["installPath"]))
        if events:
            out.append(("plugin", str(pid), sorted(events)))
    return out


def context_hook_warnings(project=".", home=None):
    w = []
    for kind, src, events in context_hooks(project, home):
        reach = "every research agent" if "SubagentStart" in events else "every prompt"
        if kind == "plugin":
            w.append(f"plugin {src} adds its own instructions to {reach} ({', '.join(events)} hooks). With the owner's "
                     f"OK, turn it off in this project only: python3 {SKILL_DIR}/scripts/setup.py configure {project} "
                     f"--disable-plugin {src}, then restart. (The owner can turn it off in every research project of this "
                     f'install by listing it in {LOCAL_CONFIG}: {{"disable_plugins_in_research_projects": ["{src}"]}}.)')
        else:
            w.append(f"{src} declares {', '.join(events)} hooks that add context to {reach}: check what they say (they "
                     "cannot be turned off for one project without disableAllHooks, which also stops the biz-research mod)")
    return w


def configure(project, disable=()):
    """Write the project's .claude/settings.local.json. disable: plugin ids the owner turned off for this project
    (setup.py configure . --disable-plugin <id>), next to this install's config/local.json list."""
    bad = [n for n in disable if not (isinstance(n, str) and "@" in n)]
    if bad:
        raise SystemExit(f"--disable-plugin takes a plugin id as name@marketplace, as setup.py check prints it: "
                         f"{', '.join(map(str, bad))}")
    path = Path(project) / ".claude" / "settings.local.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    s = _load(path)
    if s is None or not all(isinstance(s.get(k, {}), dict) for k in ("env", "permissions", "enabledPlugins")):
        raise SystemExit(f"{path} is not valid JSON settings (or its env/permissions are not objects): "
                         "fix or remove it, then run configure again")
    changed = []
    env = s.setdefault("env", {})
    for k, v in ENV.items():
        if env.get(k) != v:
            env[k] = v
            changed.append(f"env.{k}={v}")
    if s.get("workflowSizeGuideline") != "unrestricted":
        s["workflowSizeGuideline"] = "unrestricted"
        changed.append("workflowSizeGuideline=unrestricted")
    perms = s.setdefault("permissions", {})
    # Workflow runs scriptPath <S>/engine/wave.js only from the project or an added directory (Task 22); a research
    # session reads the skill there but never edits it ("//" = an absolute path in a permission rule).
    added = skill_dirs()
    for field, rules in (("allow", allow_rules()), ("deny", DENY + [f"Edit(/{d}/**)" for d in added]),
                         ("additionalDirectories", added)):
        cur = perms.setdefault(field, [])
        for r in rules:
            if r not in cur:
                cur.append(r)
                changed.append(f"permissions.{field} += {r}")
    for name in dict.fromkeys(research_disabled_plugins() + list(disable)):
        plugins = s.setdefault("enabledPlugins", {})
        if plugins.get(name) is not False:
            plugins[name] = False
            changed.append(f"enabledPlugins.{name}=false")
    research = Path(project) / "research"
    if research.exists() and not research.is_dir():
        raise SystemExit(f"{research} is a file: move it aside, then run configure again (the mod needs a research/ folder)")
    if not (research / MARKER).exists():  # the mod acts only where research/.biz-research exists
        research.mkdir(parents=True, exist_ok=True)
        (research / MARKER).touch()
        changed.append(f"created {research / MARKER}")
    if "autoContinueAtUsageLimit" in s:  # in project settings it turns auto-continue OFF
        del s["autoContinueAtUsageLimit"]
        changed.append("removed autoContinueAtUsageLimit from project settings")
    if changed:
        path.write_text(json.dumps(s, indent=2) + "\n")
    return changed


MANAGED = Path("/Library/Application Support/ClaudeCode/managed-settings.json")


def mod_warnings(project=".", home=None):
    """Read-only reasons the hooks module (usage file, auto-resume, Firecrawl capture) may not load (T20)."""
    home = Path(home or Path.home())
    project = Path(project).resolve()
    w = []
    user, local = home / ".claude" / "skills" / "biz-research", project / ".claude" / "skills" / "biz-research"
    d = lambda x: x if isinstance(x, dict) else {}  # valid JSON of the wrong type is a missing value, never a crash
    claude_json = d(_load(home / ".claude.json"))
    if local.exists() and local.resolve() == SKILL_DIR and not (user.exists() and user.resolve() == SKILL_DIR):
        projects = d(claude_json.get("projects"))
        if not any(d(projects.get(str(q))).get("hasTrustDialogAccepted") is True for q in (project, *project.parents)):
            w.append("project-level install: the mod and the biz-research agents load only once this folder is trusted "
                     "(answer 'Yes, I trust this folder' once in a terminal session here)")
    elif not (user.exists() and user.resolve() == SKILL_DIR):
        w.append(f"this copy is not the one at {user}: the mod loads from the skills folder (INSTALL.md step 1)")
    for f in (home / ".claude" / "settings.json", project / ".claude" / "settings.json",
              project / ".claude" / "settings.local.json"):
        if d(_load(f)).get("disableAllHooks") is True:
            w.append(f"disableAllHooks is true in {f}: hooks modules, the biz-research mod included, are off")
    if d(_load(MANAGED)).get("allowManagedHooksOnly") is True:
        w.append("managed settings allow only managed hooks: the biz-research mod cannot load")
    if d(claude_json.get("cachedGrowthBookFeatures")).get("tengu_plugin_hooks_modules") is not True:
        w.append("hooks modules look switched off for this account: runs cannot pause before a usage limit; "
                 "after a limit, say 'continue biz-research <run>'")
    env_dirs = [os.environ.get("CLAUDE_CODE_PLUGIN_DIRS", ""),
                str(d(d(_load(home / ".claude" / "settings.json")).get("env")).get("CLAUDE_CODE_PLUGIN_DIRS", ""))]
    for entry in {e for v in env_dirs for e in v.split(":") if e}:
        e = Path(entry).expanduser().resolve()
        if e == SKILL_DIR:
            w.append("CLAUDE_CODE_PLUGIN_DIRS names this skill: that copy's mod and code run in place of the "
                     "skills-folder install, and the skill is also listed as /biz-research:biz-research; remove the entry")
        elif d(_load(e / ".claude-plugin" / "plugin.json")).get("name") == "biz-research":
            w.append(f"CLAUDE_CODE_PLUGIN_DIRS names another biz-research copy ({e}): its mod and code run instead of "
                     "this one; remove the entry (or update that clone)")
    installed = d(d(_load(home / ".claude" / "plugins" / "installed_plugins.json")).get("plugins"))
    if any(str(k).split("@")[0] == "biz-research" for k in installed):
        w.append("a marketplace plugin named biz-research is installed: its mod and code run instead of this skills-folder "
                 "copy; uninstall it")
    return w


def key_warnings():
    """Optional keys whose absence slows or blocks fetches: WARNING lines, never problems."""
    w = []
    if not key("JINA_API_KEY"):
        w.append("JINA_API_KEY is not set: keyless Jina reads about 20 pages a minute across this project's agents, so "
                 "parallel waves fall back to Firecrawl sooner (a free key from jina.ai, in ~/.claude/settings.json "
                 "\"env\", lifts that)")
    if not key("BIZR_CONTACT"):
        w.append("BIZR_CONTACT is not set: sec.gov and bls.gov refuse scripts whose User-Agent names no contact. With "
                 "the owner's OK, set it to their email in ~/.claude/settings.json \"env\": fetch.py then sends it in "
                 "its User-Agent to every site fetch.py reads, as crawlers do. Nothing sets it by default")
    return w


def check(project="."):
    problems = []
    if sys.version_info < (3, 10):
        problems.append("Python 3.10+ required")
    for k in ("CENSUS_API_KEY", "FRED_API_KEY"):
        if not key(k):
            problems.append(f"{k} missing (environment or config/shared-keys.env)")
    sl = Path(project) / ".claude" / "settings.local.json"
    proj = _load(sl)
    if proj is None:
        problems.append(f"{sl} is not valid JSON settings")
        proj = {}
    env = proj.get("env", {})
    if env.get("CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION") != ENV["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"]:
        problems.append(f"project not configured: run python3 {SKILL_DIR}/scripts/setup.py configure {project}")
    perms = proj.get("permissions")
    added = perms.get("additionalDirectories") if isinstance(perms, dict) else None
    if not (isinstance(added, list) and str(SKILL_DIR) in added):
        problems.append(f"the skill folder is not in permissions.additionalDirectories, so Workflow refuses "
                        f"engine/wave.js: run python3 {SKILL_DIR}/scripts/setup.py configure {project}")
    user = Path.home() / ".claude" / "settings.json"
    us = _load(user)
    if us is None:
        problems.append(f"{user} is not valid JSON settings")
    elif us.get("autoContinueAtUsageLimit") is False:
        problems.append("autoContinueAtUsageLimit is false in ~/.claude/settings.json")
    return problems


def _out(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def host_warnings():
    """Power problems for a long run on a Mac (empty elsewhere, or when all is well)."""
    out = []
    if "Battery Power" in _out(["pmset", "-g", "batt"]):
        out.append("On battery: plug in. Closing the lid on battery sleeps the Mac and stops the run.")
    if '"AppleClamshellState" = Yes' in _out(["ioreg", "-r", "-k", "AppleClamshellState", "-d", "1"]):
        out.append("The lid is closed: the run continues only while an external display and power stay connected.")
    return out


def keep_awake():
    """Hold `caffeinate -i` for as long as this Claude Code process lives. Safe to call again."""
    p = claude_process()
    if not p:
        return {"ok": False, "detail": "no Claude Code process found above this shell; "
                                       "run `caffeinate -i -w <claude pid> &` yourself"}
    if _out(["pgrep", "-f", f"^caffeinate -i -w {p[0]}$"]).strip():
        return {"ok": True, "pid": p[0], "detail": "already held"}
    subprocess.Popen(["caffeinate", "-i", "-w", str(p[0])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return {"ok": True, "pid": p[0], "detail": "started"}


def install():
    if not (VENV / "bin" / "python").exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(VENV / "bin" / "pip"), "install", "-q", *PY_PACKAGES], check=True)
    return {b: cmd for b, cmd in BINARIES.items() if not shutil.which(b)}


def _ps_time(lstart):
    """lstart as common.process_start prints it (ps run with TZ=UTC), as an aware UTC datetime, or None."""
    try:
        return datetime.strptime(" ".join(lstart.split()), "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
    except (AttributeError, ValueError):
        return None


def usage_fresh(project="."):
    """(ok, detail): the mod wrote research/.usage.json in this Claude Code session (else in the last 15 minutes)."""
    p = Path(project) / "research" / ".usage.json"
    try:
        ts = parse_iso(json.loads(p.read_text()).get("ts"))
    except (OSError, ValueError, AttributeError):
        ts = None
    if ts is None:
        return False, (f"no usage file at {p}: the biz-research mod did not run in this project (INSTALL.md step 6). "
                       "Runs will not pause before a usage limit.")
    proc = claude_process()
    start = _ps_time(proc[1]) if proc else None
    if start and ts < start:
        return False, "the usage file is older than this session: the mod did not load in this session"
    if not start and (datetime.now(timezone.utc) - ts).total_seconds() > 900:
        return False, "the usage file is more than 15 minutes old: the mod is not running"
    return True, ""


def wave_lint(path=SKILL_DIR / "engine" / "wave.js"):
    """Static checks a workflow script must pass: a pure-literal meta, no clock, randomness or module access."""
    src = Path(path).read_text()
    p = []
    m = re.search(r"export const meta = (\{.*?\n\})", src, re.S)
    if not m:
        p.append("no `export const meta = {...}`")
    elif re.search(r"[`(]|\.\.\.|\$\{", m.group(1)):
        p.append("meta is not a pure literal")
    p += [f"uses {bad}" for bad in ("Date.now", "Math.random", "new Date(", "require(", "import ", "process.")
          if bad in src]
    return p


def prepare_smoke(project=".", n=SMOKE_JOBS):
    """A fresh run with n stub write jobs under research/_smoke, and the Workflow args that launch them."""
    import jobs
    from run_init import new_run
    root = Path(project).resolve() / "research" / "_smoke"
    shutil.rmtree(root, ignore_errors=True)
    run = new_run("engine-smoke", root=str(root)).resolve()
    ids = [jobs.new_job(run, "write", {"deliverable": f"deliverables/smoke-{i}.md", "role": "smoke"})
           for i in range(1, n + 1)]
    return run, {"run": str(run), "skill": str(SKILL_DIR), "wave": 0, "stamp": "smoke", "typed": [],
                 "jobs": [{"id": j, "role": "smoke"} for j in ids]}


def smoke_check(run):
    """(ok, {job: result}): every job in the smoke run wrote its file and a result that validates."""
    import jobs
    run = Path(run)
    res = {j: jobs.validate(run, j)[1] if (run / "jobs" / f"{j}.result.json").exists()
           else ("done" if jobs.is_done(run, j) else "no result") for j in jobs.all_ids(run)}
    return bool(res) and all(v == "done" for v in res.values()), res


def verify(project="."):
    problems = check(project)
    results = [("preflight", not problems, "; ".join(problems) or "ok")]
    vpy = VENV / "bin" / "python"
    venv_ok = vpy.exists() and subprocess.run([str(vpy), "-c", "import openpyxl, pdfplumber"],
                                              capture_output=True).returncode == 0
    results.append(("python venv with openpyxl and pdfplumber", venv_ok, "" if venv_ok else "run setup.py install"))
    for b, cmd in BINARIES.items():
        found = find_soffice() if b == "soffice" else shutil.which(b)
        results.append((b, bool(found), "" if found else cmd))
    if shutil.which("tesseract"):
        langs = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout.split()
        results.append(("tesseract Spanish (spa)", "spa" in langs, "" if "spa" in langs else "brew install tesseract-lang"))
    gd = subprocess.run([sys.executable, str(SKILL_DIR / "scripts" / "govdata.py"), "selftest"],
                        capture_output=True, text=True)
    results.append(("official data known-answer tests", gd.returncode == 0, (gd.stdout + gd.stderr).strip()[-400:]))
    results.append(("usage mod: usage file written in this session", *usage_fresh(project)))
    lint = wave_lint()
    results.append(("engine/wave.js passes the workflow-script checks", not lint, "; ".join(lint)))
    if venv_ok and find_soffice():
        r = subprocess.run([str(vpy), str(SKILL_DIR / "scripts" / "recalc.py"), "--selftest"],
                           capture_output=True, text=True, timeout=300)
        results.append(("LibreOffice recalculates a test workbook", r.returncode == 0, (r.stdout + r.stderr).strip()[-300:]))
    else:
        results.append(("LibreOffice recalculates a test workbook", False, "needs the venv and soffice: setup.py install"))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install")
    sub.add_parser("awake")
    cf = sub.add_parser("configure")
    cf.add_argument("project")
    cf.add_argument("--disable-plugin", action="append", default=[], metavar="ID",
                    help="turn a plugin (name@marketplace) off in this project only, with the owner's OK; repeatable")
    for name in ("check", "verify"):
        sub.add_parser(name).add_argument("project", nargs="?", default=".")
    sub.add_parser("smoke-check").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "install":
        missing = install()
        print(json.dumps({"venv": str(VENV), "missing_binaries": missing}, indent=2))
        if missing:
            print("Ask the user before running these Homebrew commands:\n" + "\n".join(missing.values()))
    elif a.cmd == "configure":
        changed = configure(a.project, a.disable_plugin)
        print("\n".join(changed) or "already configured")
        if changed:
            print("Note: env changes are safest after a session restart. Permissions reload live.")
    elif a.cmd == "awake":
        print(json.dumps({**keep_awake(), "warnings": host_warnings()}, indent=2))
    elif a.cmd == "check":
        problems = check(a.project)
        print("\n".join(problems) or "preflight ok")
        fresh, why = usage_fresh(a.project)
        for w in (host_warnings() + mod_warnings(a.project) + key_warnings() + context_hook_warnings(a.project)
                  + ([] if fresh else [why])):
            print(f"WARNING: {w}")
        print(AGENT_CHECKS)
        sys.exit(1 if problems else 0)
    elif a.cmd == "verify":
        results = verify(a.project)
        for name, ok, detail in results:
            print(f"{'PASS' if ok else 'FAIL'}  {name}{'  -> ' + detail if detail and not ok else ''}")
        print(AGENT_CHECKS)
        run, args = prepare_smoke(a.project)
        print(SMOKE_CHECK.format(wave=SKILL_DIR / "engine" / "wave.js", args=json.dumps(args), skill=SKILL_DIR, run=run))
        sys.exit(0 if all(ok for _, ok, _ in results) else 1)
    elif a.cmd == "smoke-check":
        ok, res = smoke_check(a.run)
        print(json.dumps(res, indent=2))
        print("PASS" if ok else "FAIL")
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
