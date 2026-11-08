"""Create a research run folder, and parse PLAN.md's checklist into checklist.json."""
import argparse
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from common import DEFAULT_WAVE_CAP, MARKER, SKILL_DIR, clean_captures, research_root, run_dir

SUBDIRS = ["jobs", "evidence", "sources", "searchlog", "verification", "analysis", "drafts", "deliverables"]
TEMPLATES = ["BRIEF.md", "PLAN.md"]
ITEM = re.compile(r"^\s*-\s*(?:\[[ xX]\]\s*)?(K\d{2,3})\s*((?:\[[MD]\]\s*)*)(.+?)\s*$")  # [M] mandatory, [D] deliverable
TIER = re.compile(r"\*\*Tier:\*\*\s*(Quick|Deep|Campaign)\b", re.I)
WAVE_CAP = re.compile(r"\bwave cap[\s:—–-]*(\d+)", re.I)
USAGE = re.compile(r"\busage per job\s*(\d+(?:\.\d+)?)\s*%", re.I)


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
    (% of the 5-hour window)."""
    t, c, u = TIER.search(plan_text), WAVE_CAP.search(plan_text), USAGE.search(plan_text)
    tier = t.group(1).lower() if t else "quick"
    return {"tier": tier, "wave_cap": (int(c.group(1)) if c else 0) or DEFAULT_WAVE_CAP.get(tier),
            "usage_per_job": float(u.group(1)) if u else None}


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
    sub.add_parser("checklist").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "new":
        print(new_run(a.slug, a.root, a.date))
    else:
        print(json.dumps(write_checklist(a.run), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
