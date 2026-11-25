"""Run one baseline scenario (a plan with no flag lines) with the scripts of SKILL_A and SKILL_B and compare every file
it writes, with timestamps and temp paths masked. Usage: python3 baseline_diff.py <skill folder A> <skill folder B>.
Exit 1 on a diff."""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCENARIO = r'''
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/scripts")
os.environ["BIZR_OWNER"] = "conductor"
import jobs, merge, run_init, status, stoprule
root = Path(sys.argv[2])
run = run_init.new_run("base", root=str(root / "research"), day="2026-11-24").resolve()
(run / "PLAN.md").write_text("# Plan\n**Tier:** Deep\n**Firecrawl credit budget:** 100\n- [ ] K01 [M] a\n- [ ] K03 [M] sizes\n")
run_init.write_checklist(run)
(run / "sources" / "a.txt").write_text("The island had 442 workers in 2022.")
c = jobs.new_job(run, "collect", {"question": "q", "items": ["K03"], "key": "k:1"})
jobs.new_job(run, "collect", {"question": "q", "items": ["K03"], "key": "k:1"})
r = jobs.new_job(run, "redteam", {"model": "sonnet", "key": "redteam"})
(run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c, r], "trimmed": 0, "held": []}))
print(json.dumps(status.mark_launch(run, ["researcher"])["jobs"]))
(run / "evidence" / f"{c}.jsonl").write_text(json.dumps({"id": f"{c}-001", "job": c, "item": "K03", "claim": "w",
    "type": "FACT", "state": "found", "value": 442, "unit": "workers", "quote": "The island had 442 workers in 2022",
    "url": "https://stats.example/a", "snapshot": "sources/a.txt", "route": "firecrawl", "origin": "s", "reliability": "A"}) + "\n")
(run / "jobs" / f"{c}.result.json").write_text(json.dumps({"status": "complete",
    "throttled": [{"what": "pest 2022", "tool": "websearch", "retry_after": 0}]}))
print(json.dumps(status.mark_done(run, now=datetime(2026, 11, 24, tzinfo=timezone.utc)), sort_keys=True))
merge.merge(run)
print(jobs.verify_batches(run))
f = jobs.new_job(run, "gapfind", {})
(run / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": [{"type": "collect", "key": "k2", "serves": "K03", "question": "q"}]}))
print(json.dumps(jobs.admit(run, f, "all")))
status.log(run, "approval", "plan approved", "engine 1: before the first wave")
print(json.dumps(stoprule.evaluate(run)))
run_init.carry(root / "research" / "2026-11-25-carried", run)
'''
MASK = re.compile(r'"(ts|created|stamp|heartbeat|acquired|added)": "[^"]*"|\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z'
                  r'|/[^"\s]*/(a|b)/research')


def snapshot(skill, base):
    script = Path(base) / "scenario.py"
    script.write_text(SCENARIO)
    out = subprocess.run([sys.executable, str(script), skill, base], capture_output=True, text=True)
    if out.returncode:
        sys.exit(out.stderr)
    files = {"stdout": out.stdout}
    for p in sorted(Path(base, "research").rglob("*")):
        if p.is_file() and ".quote-cache" not in p.name and p.name != ".lock":
            files[str(p.relative_to(base))] = p.read_text(errors="replace")
    return {k: MASK.sub("<masked>", v) for k, v in files.items()}


def main():
    a, b = sys.argv[1], sys.argv[2]
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(f"{d}/a")
        os.makedirs(f"{d}/b")
        x, y = snapshot(a, f"{d}/a"), snapshot(b, f"{d}/b")
    diff = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
    for k in diff:
        print(f"DIFF {k}\n--- A\n{x.get(k)}\n--- B\n{y.get(k)}")
    print(f"{len(x)} files compared, {len(diff)} differ")
    sys.exit(1 if diff else 0)


if __name__ == "__main__":
    main()
