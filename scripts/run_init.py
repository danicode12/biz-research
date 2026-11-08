"""Create a research run folder, and parse PLAN.md's checklist into checklist.json."""
import argparse
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from common import SKILL_DIR, run_dir

SUBDIRS = ["jobs", "evidence", "sources", "searchlog", "verification", "analysis", "drafts", "deliverables"]
TEMPLATES = ["BRIEF.md", "PLAN.md"]
ITEM = re.compile(r"^\s*-\s*(?:\[[ xX]\]\s*)?(K\d{2,3})\s*(\[M\])?\s*(.+?)\s*$")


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
            items.append({"id": m.group(1), "mandatory": bool(m.group(2)), "text": m.group(3), "status": "open"})
    return items


def write_checklist(run):
    run = run_dir(run)
    items = parse_checklist((run / "PLAN.md").read_text(encoding="utf-8"))
    if not items:
        sys.exit("PLAN.md has no checklist items like '- [ ] K01 [M] text'")
    (run / "checklist.json").write_text(json.dumps(items, indent=2, ensure_ascii=False))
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
