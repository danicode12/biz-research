# tests/carry_fixture.py
"""Fixtures for the deep-carry tests: a small finished run with its _kb, and the two archived e2e runs (T1, T2),
which tests copy to a temp dir and never write."""
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs
import merge

# The archived runs (about 75 MB of saved web pages) are not in the repository. BIZR_E2E_RUNS names their folder;
# the default is where the development checkout keeps them. Tests that need them skip when they are absent.
E2E = Path(os.environ.get("BIZR_E2E_RUNS") or Path(__file__).resolve().parents[2] / "scratch" / "e2e-runs")
NO_ARCHIVE = "needs an archived end-to-end run, which is not in the repository (set BIZR_E2E_RUNS to its folder)"
M1 = E2E / "2026-11-08-m1-quick" / "2026-11-08-pr-pest-control-market"
M2 = E2E / "2026-11-08-m2-deep" / "2026-11-08-pr-commercial-termite"
TEXT = "Receipts were 34 million dollars in 2022. The island had 442 workers."


def finished_run(root):
    old = Path(root) / "src" / "research" / "2026-11-10-old"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "deliverables"):
        (old / sub).mkdir(parents=True)
    (old / "sources" / "a.txt").write_text(TEXT)
    rows = [{"id": "c01-001", "job": "c01", "item": "K03", "claim": "receipts", "type": "FACT", "state": "found",
             "value": 34, "unit": "USD million", "quote": "Receipts were 34 million dollars in 2022",
             "url": "https://stats.example/a", "snapshot": "sources/a.txt", "origin": "census", "reliability": "A"},
            {"id": "c01-002", "job": "c01", "item": "", "claim": "nothing", "type": "UNKNOWN", "state": "not_found",
             "searches": ["q"]}]
    (old / "evidence" / "c01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (old / "jobs" / "c01.json").write_text(json.dumps({"id": "c01", "type": "collect", "items": ["K03"], "key": "k"}))
    (old / "jobs" / "c01.done").write_text(jobs.spec_hash(old, "c01"))
    (old / "jobs" / "a01.json").write_text(json.dumps({"id": "a01", "type": "analyze", "key": "analyze"}))
    (old / "jobs" / "a01.done").write_text(jobs.spec_hash(old, "a01"))
    (old / "checklist.json").write_text(json.dumps([{"id": "K03", "mandatory": True, "text": "x", "status": "open"}]))
    (old / "plan.json").write_text(json.dumps({"tier": "deep"}))
    for f in ("waves.jsonl", "stoprule.jsonl", "BRIEF.md", "PLAN.md", "stop.json"):
        (old / f).write_text("{}\n")
    (old / "log.jsonl").write_text("".join(json.dumps(e) + "\n" for e in (
        {"ts": "t", "event": "approval", "detail": "plan approved", "next": "engine 1: before the first wave"},
        {"ts": "t", "event": "stage", "detail": "analyzed", "next": "engine 4.2: red team"},
        {"ts": "t", "event": "stage", "detail": "lessons saved", "next": "done"})))
    merge.merge(old)
    kb = old.parent / "_kb"
    kb.mkdir()
    (kb / "index.md").write_text("# Research runs\n- 2026-11-10 · 2026-11-10-old · Is it big? · yes\n- 2026-11-09 · other · q · a\n")
    (kb / "LESSONS.md").write_text("# Method lessons\n\n## 2026-11-09 other\n- not this one\n\n## 2026-11-10 old (Deep)\n"
                                   "- Census API needs a key.\n")
    return old


def copy_real(src, base):
    """Copy an archived run's parent folder (the run and the _kb beside it) under BASE/src; return the copied run."""
    dest = Path(base) / "src" / src.parent.name
    shutil.copytree(src.parent, dest, symlinks=True)
    return dest / src.name
