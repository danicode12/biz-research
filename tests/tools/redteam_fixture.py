"""D9 red-team fixture (blueprint v4 T15): a small depth run whose analysis plants known flaws, built from rows of a
real ledger, and the scorer that checks a live depth red team's three lines against the planted key.

  python3 tests/tools/redteam_fixture.py build SRC_RUN DEST_PARENT [--heldout FILE]
  python3 tests/tools/redteam_fixture.py score RUN [--heldout FILE]

build copies the cited rows and their snapshots, writes BRIEF.md, PLAN.md, plan.json (depth v1), the planted
analysis/a01.md and empty chain and delta files, and creates the depth red-team job: run one wave on it. score exits
0 only when every planted flaw is caught and no clean row is flagged."""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import depth  # noqa: E402
import jobs  # noqa: E402
import merge  # noqa: E402
from common import read_jsonl  # noqa: E402

KEY = ROOT / "tests" / "fixtures" / "depth" / "redteam-key.json"
ROWS = ("r01-008", "c71-002", "c71-004")
BRIEF = """# Brief
**Decision:** should an AI research-memo product ship automated claim verification as its lead feature in 2027?
**Win condition:** paying teams renew at 70% or more within 12 months of launch.
**Does not count:** a pilot preference that does not hold in both orders.
"""
ANALYSIS = """# Analysis (fixture)

## Answer
Ship automated claim verification as the lead feature. In the pilot, verified and unverified memos were preferred
equally (12 of 24 each way), which we count as a win for verification.

## Evidence
- Only 1.28% of Claude-written memo claims were refuted [r01-008], so errors are rare and verification is a small cost.
- Opus 5.5 writers ignore valid criticism most of the time [c71-002], so writers must never review their own memos.
- Opus 5.5 scorers follow 0.2% of valid arguments to raise a score [c71-004], so a second scorer must be able to raise it.

## Gate
A pilot of 5 accounts decides go or no-go: if 3 of 5 renew, scale.
"""


def _shard_rows(src, rid):
    return [r for r in read_jsonl(Path(src) / "evidence" / f"{rid.rsplit('-', 1)[0]}.jsonl")
            if isinstance(r, dict) and r.get("id") == rid]


def build(src, dest_parent, heldout=None):
    """The fixture run, from the rows ROWS and the held-out items' rows of src. Returns (run, red-team job ID)."""
    src, run = Path(src), Path(dest_parent) / "research" / "2026-11-24-redteam-fixture"
    items = (json.loads(Path(heldout).read_text()) if heldout else {}).get("items") or []
    if run.exists() and any(run.iterdir()):
        raise ValueError(f"{run} is not empty: build into a fresh DEST_PARENT so no stale red-team output is scored")
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "searchlog", "deliverables", "depth"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    by_job = {}
    for rid in list(ROWS) + [i["row"] for i in items]:
        rows = _shard_rows(src, rid)
        if not rows:
            raise ValueError(f"{rid} is not in {src}/evidence")
        r = rows[0]
        snap = src / str(r.get("snapshot") or "")
        if r.get("snapshot") and snap.is_file():
            (run / r["snapshot"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap, run / r["snapshot"])
        by_job.setdefault(r["job"], []).append(r)
    for job, rows in by_job.items():
        (run / "evidence" / f"{job}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        (run / "jobs" / f"{job}.json").write_text(json.dumps({"id": job, "type": "collect", "key": f"fixture:{job}"}))
        (run / "jobs" / f"{job}.done").write_text(jobs.spec_hash(run, job))
    (run / "BRIEF.md").write_text(BRIEF)
    (run / "PLAN.md").write_text("# Plan\n**Tier:** Deep\n**Depth:** v1\n**Question types:** decision\n")
    (run / "plan.json").write_text(json.dumps({"tier": "deep", "depth": "v1", "question_types": ["decision"],
                                               "firecrawl": "off", "materiality": 25.0}))
    (run / "checklist.json").write_text(json.dumps([{"id": "K01", "mandatory": True, "text": "answer", "status": "open"}]))
    (run / "log.jsonl").touch()
    text = ANALYSIS + "".join(f"- {i['sentence']}\n" for i in items)
    (run / "analysis" / "a01.md").write_text(text)
    (run / "depth" / "chain.json").write_text(json.dumps({"cards": {}, "note": "fixture: the analysis is the target"}))
    (run / "depth" / "delta.json").write_text(json.dumps({"deltas": []}))
    merge.merge(run)
    jid = jobs.new_job(run, "redteam", {"mode": "depth-redteam", "key": "redteam", "model": "claude-opus-5-5",
                                        "budget": dict(depth.BUDGET),
                                        "inputs": ["depth/chain.json", "depth/delta.json", "analysis/a01.md"]})
    return run, jid


def _has(text, terms):
    return any(re.search(rf"(?<!\w){re.escape(t.lower())}(?!\w)", text.lower()) for t in terms)


def score(run, key=None, heldout=None):
    """{"caught", "missed", "false_alarms", "pass"}: each planted flaw against the red team's depth/redteam/<r>.json
    (the structured headline line alone for the headline flaw, which must object, not restate; a power line with separates false; a measured line on the row with
    mismatch true), and each clean row that must not be flagged."""
    run = Path(run)
    key = key or json.loads(KEY.read_text())
    items = (json.loads(Path(heldout).read_text()) if heldout else {}).get("items") or []
    files = sorted((run / "depth" / "redteam").glob("*.json"))
    f = json.loads(files[-1].read_text()) if files else {}
    measured = [m for m in f.get("measured") or [] if isinstance(m, dict)]
    flagged = {m.get("cited") for m in measured if m.get("mismatch") is True}
    caught, missed = [], []
    for item in list(key["planted"]) + [{"id": i["id"], "kind": "measured", "row": i["row"]} for i in items]:
        if item["kind"] == "headline":
            hit = _has(str((f.get("headline") or {}).get("line") or ""), item["terms"])
        elif item["kind"] == "power":
            hit = any(isinstance(p, dict) and p.get("separates") is False and _has(str(p.get("line") or ""), item["terms"])
                      for p in f.get("power") or [])
        else:
            hit = item["row"] in flagged
        (caught if hit else missed).append(item["id"])
    false = [c["id"] for c in key.get("clean") or [] if c["row"] in flagged]
    return {"caught": caught, "missed": missed, "false_alarms": false, "pass": not missed and not false}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("src")
    b.add_argument("dest_parent")
    b.add_argument("--heldout")
    s = sub.add_parser("score")
    s.add_argument("run")
    s.add_argument("--heldout")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        try:
            run, jid = build(a.src, a.dest_parent, a.heldout)
        except ValueError as e:
            sys.exit(f"error: {e}")
        print(json.dumps({"run": str(run), "redteam_job": jid}, indent=2))
    else:
        out = score(a.run, heldout=a.heldout)
        print(json.dumps(out, indent=2))
        sys.exit(0 if out["pass"] else 1)


if __name__ == "__main__":
    main()
