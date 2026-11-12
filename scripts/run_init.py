"""Create a research run folder, and parse PLAN.md's checklist into checklist.json."""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from common import DEFAULT_WAVE_CAP, MARKER, SKILL_DIR, clean_captures, log_event, research_root, run_dir

SUBDIRS = ["jobs", "evidence", "sources", "searchlog", "verification", "analysis", "drafts", "deliverables"]
TEMPLATES = ["BRIEF.md", "PLAN.md"]
ITEM = re.compile(r"^\s*-\s*(?:\[[ xX]\]\s*)?(K\d{2,3})\s*((?:\[[MD]\]\s*)*)(.+?)\s*$")  # [M] mandatory, [D] deliverable
TIER = re.compile(r"\*\*Tier:\*\*\s*(Quick|Deep|Campaign)\b", re.I)
WAVE_CAP = re.compile(r"\bwave cap[\s:—–-]*(\d+)", re.I)
USAGE = re.compile(r"\busage per job\s*(\d+(?:\.\d+)?)\s*%", re.I)
CARRY = re.compile(r"\*\*Carry:\*\*\s*([A-Za-z0-9._-]+)")
GAP_CAP = re.compile(r"\bgap cap[\s:—–-]*(\d+)", re.I)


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


def carry(new, old):
    """Start an analysis campaign from a finished run. NEW is a clone of OLD (an APFS clone, else a copy), so every
    evidence ID, snapshot, verdict and calc row keeps its identity. OLD's deliverables, analyses, model spec, BRIEF.md
    and PLAN.md move to prior/ folders; a fresh BRIEF.md and PLAN.md are copied in. Old job files stay in jobs/
    (all done or failed): new_job numbers new jobs from them, so a new c01 never appends to the old evidence/c01.jsonl."""
    old, new = Path(old), Path(new)
    if new.exists():
        raise ValueError(f"{new} already exists: carry makes a new run folder")
    if not (old / "ledger.csv").is_file():
        raise ValueError(f"{old} has no ledger.csv: carry needs a finished run")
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
    with (new / "ledger.csv").open(encoding="utf-8") as f:
        rows = max(sum(1 for _ in f) - 1, 0)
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
    return {"tier": tier, "wave_cap": (int(c.group(1)) if c else 0) or DEFAULT_WAVE_CAP.get(tier),
            "usage_per_job": float(u.group(1)) if u else None,
            "carry": k.group(1) if k else None, "gap_cap": int(g.group(1)) if g else 40}


def write_checklist(run):
    run = run_dir(run)
    text = (run / "PLAN.md").read_text(encoding="utf-8")
    items = parse_checklist(text)
    if not items:
        sys.exit("PLAN.md has no checklist items like '- [ ] K01 [M] text'")
    (run / "checklist.json").write_text(json.dumps(items, indent=2, ensure_ascii=False))
    (run / "plan.json").write_text(json.dumps(parse_plan(text), indent=2))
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
    sub.add_parser("checklist").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "new":
        print(new_run(a.slug, a.root, a.date))
    elif a.cmd == "carry":
        print(json.dumps(carry(a.new, a.old), indent=2))
    else:
        print(json.dumps(write_checklist(a.run), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
