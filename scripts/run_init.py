"""Create a research run folder, and parse PLAN.md's checklist into checklist.json."""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import prior
from common import (DEFAULT_WAVE_CAP, MARKER, MODEL_IDS, ROLE_BY_TYPE, SKILL_DIR, clean_captures, log_event, model_id,
                    research_root, run_dir)

SUBDIRS = ["jobs", "evidence", "sources", "searchlog", "verification", "analysis", "drafts", "deliverables"]
TEMPLATES = ["BRIEF.md", "PLAN.md"]
ITEM = re.compile(r"^\s*-\s*(?:\[[ xX]\]\s*)?(K\d{2,3})\s*((?:\[[MD]\]\s*)*)(.+?)\s*$")  # [M] mandatory, [D] deliverable
TIER = re.compile(r"\*\*Tier:\*\*\s*(Quick|Deep|Campaign)\b", re.I)
WAVE_CAP = re.compile(r"\bwave cap[\s:—–-]*(\d+)", re.I)
USAGE = re.compile(r"\busage per job\s*(\d+(?:\.\d+)?)\s*%", re.I)
CARRY = re.compile(r"\*\*Carry:\*\*\s*([A-Za-z0-9._-]+)")
GAP_CAP = re.compile(r"\bgap cap[\s:—–-]*(\d+)", re.I)
# depth-stage plan flags (blueprint §0): one line each; plan.json gets a key only when its line is there. A label
# captures its value loosely (to the next "**" or the end of the line, so "**A:** x · **B:** y" works) and
# parse_flags validates it: a value the owner typed is never dropped silently.
def _flag(label):
    return re.compile(r"\*\*" + label + r":\*\*((?:(?!\*\*)[^\n])*)", re.I)  # "**Firecrawl credit budget:**" is another label


DEPTH, MODELS, FIRECRAWL = _flag("Depth"), _flag("Models"), _flag("Firecrawl")
QTYPES, WEEKLY, MATERIALITY = _flag("Question types"), _flag("Weekly windows"), _flag("Materiality")
DEPTH_VALUE = re.compile(r"(v1|off)\b", re.I)
FIRECRAWL_VALUE = re.compile(r"(on|off)\b", re.I)
WEEKLY_VALUE = re.compile(r"(\d+)(?![\d.])")
MATERIALITY_VALUE = re.compile(r"(\d+(?:\.\d+)?)[ \t]*%")
QUESTION_TYPES = ("decision", "market", "growth", "discovery", "demand", "fundraising", "regulation", "ai-ml")


def new_run(slug, root="research", day=None):
    day = day or date.today().isoformat()
    slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")
    run = Path(root) / f"{day}-{slug}"
    for d in SUBDIRS:
        (run / d).mkdir(parents=True, exist_ok=True)
    (run / "log.jsonl").touch()
    for t in TEMPLATES:
        if not (run / t).exists():
            shutil.copy(SKILL_DIR / "templates" / t, run / t)
    (research_root(run) / MARKER).touch()  # the biz-research mod acts only where this marker exists
    clean_captures(run)  # Quick runs never unlock, so old captures would pile up
    kb = Path(root) / "_kb"
    kb.mkdir(parents=True, exist_ok=True)
    for name, head in (("LESSONS.md", "# Method lessons\n"), ("index.md", "# Research runs\n")):
        if not (kb / name).exists():
            (kb / name).write_text(head)
    return run


CARRY_DROP = ("STATUS.md", "fit.json", "stop.json", ".lock")  # engine state of the old run, never resumed


def carry(new, old, deep=False, frozen=False):
    """Start an analysis campaign from a finished run. NEW is a clone of OLD (an APFS clone, else a copy), so every
    evidence ID, snapshot, verdict and calc row keeps its identity. OLD's deliverables, analyses, model spec, BRIEF.md
    and PLAN.md move to prior/ folders; a fresh BRIEF.md and PLAN.md are copied in. Old job files stay in jobs/
    (all done or failed): new_job numbers new jobs from them, so a new c01 never appends to the old evidence/c01.jsonl.
    deep (a depth run, blueprint §4): also prior.deepen (old engine state to prior/, items prefixed prior:,
    local/prior-ids.json, the manifest's class P item, the _kb copy); frozen (with deep): stop.json, no collection."""
    old, new = Path(old), Path(new)
    if frozen and not deep:
        raise ValueError("--frozen needs --deep")
    if new.exists():
        raise ValueError(f"{new} already exists: carry makes a new run folder")
    if not (old / "ledger.csv").is_file():
        raise ValueError(f"{old} has no ledger.csv: carry needs a finished run")
    if deep:  # before the clone: an unreadable manifest is never replaced, and no half-made run is left behind
        try:
            prior.manifest_items(old)
        except ValueError as e:
            raise ValueError(f"{old.name}: {e}. Fix it, then carry again: carry --deep never replaces a manifest") from e
    new.parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run(["cp", "-c", "-pR", str(old), str(new)], capture_output=True).returncode != 0:
        if new.exists():
            shutil.rmtree(new)
        shutil.copytree(old, new)  # copy2 keeps mtimes, so merge's quote cache still matches
    moves = [(f, new / "deliverables" / "prior") for f in (new / "deliverables").glob("*") if f.is_file()]
    moves += [(f, new / "analysis" / "prior") for f in (new / "analysis").glob("a*.md")]
    moves += [(f, new / "analysis" / "prior") for f in [new / "analysis" / "model.json"] if f.is_file()]
    moves += [(new / t, new / "prior") for t in TEMPLATES if (new / t).is_file()]
    for f, dest in moves:
        dest.mkdir(parents=True, exist_ok=True)
        f.rename(dest / f.name)
    for t in TEMPLATES:
        shutil.copy(SKILL_DIR / "templates" / t, new / t)
    for name in CARRY_DROP:
        (new / name).unlink(missing_ok=True)
    for f in (new / "verification").glob("stats-at-write-*.json"):  # the source's [run:] snapshots: the new run's
        f.unlink()  # resolve reads live statistics until its own write job snapshots them
    info = prior.deepen(new, old, frozen) if deep else None
    with (new / "ledger.csv").open(encoding="utf-8") as f:
        rows = max(sum(1 for _ in f) - 1, 0)
    if deep:
        log_event(new, "carry", f"carried from {old.name}{' (frozen)' if frozen else ''}: {rows} ledger rows, items "
                                f"prefixed prior:, old engine state in prior/; prior answer in deliverables/prior/",
                  next_step="2: plan", mode="deep", **({"frozen": True} if frozen else {}))
        return {"run": str(new), "from": str(old), "rows": rows, "deep": info}
    log_event(new, "carry", f"carried from {old.name}: {rows} ledger rows; prior answer in deliverables/prior/",
              next_step="analysis-campaign 0.2: brief and plan")
    return {"run": str(new), "from": str(old), "rows": rows}


def parse_checklist(plan_text):
    items = []
    for line in plan_text.splitlines():
        m = ITEM.match(line)
        if m:
            items.append({"id": m.group(1), "mandatory": "[M]" in m.group(2), "text": m.group(3), "status": "open",
                          **({"kind": "deliverable"} if "[D]" in m.group(2) else {})})
    return items


def parse_plan(plan_text):
    """The engine parameters from PLAN.md: tier, wave cap (the tier's default cap when none is set), usage per job
    (% of the 5-hour window), carry (the source run folder of an analysis campaign, else None) and gap cap (the most
    collect jobs a campaign may add, default 40)."""
    plan_text = re.sub(r"<!--.*?-->", "", plan_text, flags=re.S)  # a comment's example never sets a parameter
    t, c, u = TIER.search(plan_text), WAVE_CAP.search(plan_text), USAGE.search(plan_text)
    k, g = CARRY.search(plan_text), GAP_CAP.search(plan_text)
    tier = t.group(1).lower() if t else "quick"
    out = {"tier": tier, "wave_cap": (int(c.group(1)) if c else 0) or DEFAULT_WAVE_CAP.get(tier),
           "usage_per_job": float(u.group(1)) if u else None,
           "carry": k.group(1) if k else None, "gap_cap": int(g.group(1)) if g else 40}
    return {**out, **parse_flags(plan_text)}


def parse_models(text):
    """'claude-opus-5-5; verifier=claude-sonnet-5-5; fable-session' -> {"default", "roles", "fable_session"}.
    Entries are split on ';', ',' or '·'. A bare model (alias or exact ID) is the default; role=model overrides one
    role (an engine/wave.js role name); `fable-session` lets a Fable session conduct a depth run."""
    out = {"default": None, "roles": {}, "fable_session": False}
    roles = set(ROLE_BY_TYPE.values())
    for part in (p.strip() for p in re.split(r"[;,·]", text)):
        if not part:
            continue
        if part.lower() == "fable-session":
            out["fable_session"] = True
            continue
        role, _, name = part.rpartition("=")
        mid = model_id(name)
        if mid is None:
            raise ValueError(f"Models line: {name.strip()!r} is not a model: use one of {', '.join(MODEL_IDS.values())}")
        if not role:
            out["default"] = mid
        elif role.strip().lower() in roles:
            out["roles"][role.strip().lower()] = mid
        else:
            raise ValueError(f"Models line: {role.strip()!r} is not a role: one of {', '.join(sorted(roles))}")
    if out["default"] is None:
        raise ValueError("Models line: name a default model first, e.g. **Models:** claude-opus-5-5")
    return out


def _value(m, pattern, label, expect):
    """The validated match of a flag line's value, else ValueError naming the line and what it takes."""
    value = re.sub(r"[\s·]+$", "", m.group(1)).strip()
    v = pattern.match(value)
    if not v:
        raise ValueError(f"{label} line: {value or 'empty'!r} is not valid: use {expect}")
    return v


def parse_flags(plan_text):
    """The six depth-stage flag lines (Depth, Models, Firecrawl, Question types, Weekly windows, Materiality), each
    only when PLAN.md has it, so a plan without them parses to exactly the baseline keys. A bad value raises
    ValueError: a flag the owner approved is never dropped silently."""
    f = {}
    if m := DEPTH.search(plan_text):
        f["depth"] = _value(m, DEPTH_VALUE, "Depth", "v1 or off").group(1).lower()
    if m := MODELS.search(plan_text):
        f["models"] = parse_models(m.group(1))
    if m := FIRECRAWL.search(plan_text):
        f["firecrawl"] = _value(m, FIRECRAWL_VALUE, "Firecrawl", "on or off").group(1).lower()
    if m := QTYPES.search(plan_text):
        types = [t.strip().lower() for t in re.split(r"[,;·]", m.group(1)) if t.strip()]
        bad = [t for t in types if t not in QUESTION_TYPES]
        if bad or not types:
            raise ValueError(f"Question types line: {', '.join(bad) or 'empty'}: use {', '.join(QUESTION_TYPES)}")
        f["question_types"] = types
    if m := WEEKLY.search(plan_text):
        f["weekly_windows"] = int(_value(m, WEEKLY_VALUE, "Weekly windows", "a whole number, e.g. 6").group(1))
    if m := MATERIALITY.search(plan_text):
        f["materiality"] = float(_value(m, MATERIALITY_VALUE, "Materiality", "a percent, e.g. 25%").group(1))
    return f


def write_checklist(run):
    run = run_dir(run)
    text = (run / "PLAN.md").read_text(encoding="utf-8")
    items = parse_checklist(text)
    if not items:
        sys.exit("PLAN.md has no checklist items like '- [ ] K01 [M] text'")
    try:
        plan = parse_plan(text)
    except ValueError as e:  # checked before anything is written, so a bad flag line never leaves half a plan
        sys.exit(f"PLAN.md: {e}")
    (run / "checklist.json").write_text(json.dumps(items, indent=2, ensure_ascii=False))
    (run / "plan.json").write_text(json.dumps(plan, indent=2))
    return items


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("slug")
    n.add_argument("--root", default="research")
    n.add_argument("--date")
    c = sub.add_parser("carry")
    c.add_argument("new")
    c.add_argument("--from", dest="old", required=True)
    c.add_argument("--deep", action="store_true", help="a depth run: prior items, prior-ids.json, the _kb copy")
    c.add_argument("--frozen", action="store_true", help="with --deep: stop.json rule frozen: no collection loop or verification stage")
    sub.add_parser("checklist").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "new":
        print(new_run(a.slug, a.root, a.date))
    elif a.cmd == "carry":
        if a.frozen and not a.deep:  # before anything: no folder is made
            sys.exit("error: --frozen needs --deep")
        if not a.deep:  # a plain carry behaves as in the baseline: its errors raise
            print(json.dumps(carry(a.new, a.old, a.deep, a.frozen), indent=2))
        else:
            try:
                print(json.dumps(carry(a.new, a.old, a.deep, a.frozen), indent=2))
            except ValueError as e:  # carry --deep: an unreadable manifest (or any refusal) is a clear error, exit 1
                sys.exit(f"error: {e}")
    else:
        print(json.dumps(write_checklist(a.run), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
