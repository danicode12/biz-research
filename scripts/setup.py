"""Install, configure, check and verify biz-research. INSTALL.md walks through these in order."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from common import SKILL_DIR, key

ENV = {"CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION": "100000",
       "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": "64",
       "CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS": "64"}
DENY = ["Edit(research/**/STATUS.md)", "Edit(research/**/ledger.csv)", "Edit(research/**/checklist.json)",
        "Edit(research/**/coverage.json)", "Edit(research/**/*.done)"]
VENV = SKILL_DIR / ".venv"
PY_PACKAGES = ["openpyxl", "pdfplumber"]
BINARIES = {"pdftotext": "brew install poppler", "tesseract": "brew install tesseract tesseract-lang",
            "soffice": "brew install --cask libreoffice"}
AGENT_CHECKS = """AGENT CHECKS (the conductor must do these itself; scripts cannot):
1. Run one WebSearch (e.g. "Puerto Rico pest control"). It must return results. If it is denied or capped, STOP:
   research would silently fall back to training data.
2. Run one mcp__plugin_firecrawl_firecrawl__firecrawl_search with limit 3. If it is missing, ask the user to run /mcp
   and authorize Firecrawl. The run may continue on built-in search only, and PLAN.md must say so."""


def allow_rules():
    # SKILL_DIR is symlink-resolved; a symlinked install is invoked by its unresolved path, so cover each form.
    dirs = [str(SKILL_DIR), os.path.abspath(Path(__file__).parent.parent)]
    home = Path.home() / ".claude" / "skills" / "biz-research"
    if home.exists():
        dirs.append(str(home))
    dirs = list(dict.fromkeys(dirs))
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


def configure(project):
    path = Path(project) / ".claude" / "settings.local.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    s = json.loads(path.read_text()) if path.exists() else {}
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
    for field, rules in (("allow", allow_rules()), ("deny", DENY)):
        cur = perms.setdefault(field, [])
        for r in rules:
            if r not in cur:
                cur.append(r)
                changed.append(f"permissions.{field} += {r}")
    if "autoContinueAtUsageLimit" in s:  # in project settings it turns auto-continue OFF
        del s["autoContinueAtUsageLimit"]
        changed.append("removed autoContinueAtUsageLimit from project settings")
    if changed:
        path.write_text(json.dumps(s, indent=2) + "\n")
    return changed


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
    user = Path.home() / ".claude" / "settings.json"
    us = _load(user)
    if us is None:
        problems.append(f"{user} is not valid JSON settings")
    elif us.get("autoContinueAtUsageLimit") is False:
        problems.append("autoContinueAtUsageLimit is false in ~/.claude/settings.json")
    return problems


def install():
    if not (VENV / "bin" / "python").exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(VENV / "bin" / "pip"), "install", "-q", *PY_PACKAGES], check=True)
    return {b: cmd for b, cmd in BINARIES.items() if not shutil.which(b)}


def verify(project="."):
    problems = check(project)
    results = [("preflight", not problems, "; ".join(problems) or "ok")]
    vpy = VENV / "bin" / "python"
    ok = vpy.exists() and subprocess.run([str(vpy), "-c", "import openpyxl, pdfplumber"],
                                         capture_output=True).returncode == 0
    results.append(("python venv with openpyxl and pdfplumber", ok, "" if ok else "run setup.py install"))
    for b, cmd in BINARIES.items():
        results.append((b, bool(shutil.which(b)), "" if shutil.which(b) else cmd))
    if shutil.which("tesseract"):
        langs = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout.split()
        results.append(("tesseract Spanish (spa)", "spa" in langs, "" if "spa" in langs else "brew install tesseract-lang"))
    gd = subprocess.run([sys.executable, str(SKILL_DIR / "scripts" / "govdata.py"), "selftest"],
                        capture_output=True, text=True)
    results.append(("official data known-answer tests", gd.returncode == 0, (gd.stdout + gd.stderr).strip()[-400:]))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install")
    sub.add_parser("configure").add_argument("project")
    for name in ("check", "verify"):
        sub.add_parser(name).add_argument("project", nargs="?", default=".")
    a = ap.parse_args(argv)
    if a.cmd == "install":
        missing = install()
        print(json.dumps({"venv": str(VENV), "missing_binaries": missing}, indent=2))
        if missing:
            print("Ask the user before running these Homebrew commands:\n" + "\n".join(missing.values()))
    elif a.cmd == "configure":
        changed = configure(a.project)
        print("\n".join(changed) or "already configured")
        if changed:
            print("Note: env changes are safest after a session restart. Permissions reload live.")
    elif a.cmd == "check":
        problems = check(a.project)
        print("\n".join(problems) or "preflight ok")
        print(AGENT_CHECKS)
        sys.exit(1 if problems else 0)
    else:
        results = verify(a.project)
        for name, ok, detail in results:
            print(f"{'PASS' if ok else 'FAIL'}  {name}{'  -> ' + detail if detail and not ok else ''}")
        print(AGENT_CHECKS)
        sys.exit(0 if all(ok for _, ok, _ in results) else 1)


if __name__ == "__main__":
    main()
