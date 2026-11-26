"""Run one baseline scenario (a plan with no flag lines) with the scripts of SKILL_A and SKILL_B and compare every file
it writes, with timestamps and temp paths masked. Also compare: every role card (agents/*.md) byte for byte; the
conductor docs line by line (every non-empty line of A's SKILL.md, engine.md and analysis-campaign.md must be in B
byte for byte, except the lines the depth stage and release 2026-11-26 edit, listed in EDITED; a card in CARD_EDITS
may differ only in lines that start with its listed prefixes); and the agent() calls engine/wave.js makes
for the scenario's launch args (needs node; skipped without it). Usage: python3 baseline_diff.py <skill folder A>
<skill folder B>. Exit 1 on a diff."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The baseline lines the depth stage rewrites (Plan A and its final review), by their first words. Any other baseline
# line that is missing from B is a diff.
EDITED = {
    "SKILL.md": ("2. If RUN/log.jsonl has no `approval` line", "- `python3 $S/scripts/run_init.py new \"<slug>\"`",
                 # release 2026-11-26 (SKILL.md §3.8 steps 6 and 8)
                 "6. `jobs.py new RUN grade '", "8. When no fix round remains,"),
    "references/engine.md": ("Every command is `python3 <S>/scripts/<name>.py ...`", "1. `setup.py awake`:",
                             "8. `status.py log RUN stage \"engine ready\"", "2. `stoprule.py RUN`.", "3. **Estimates.**",
                             "2. **Red team:**", "First: if `RUN/log.jsonl` has no `approval` line",
                             "0. If this session is not in auto mode",
                             "8. **Ensembles.**"),  # release 2026-11-26 (engine.md §3 step 8)
    "references/analysis-campaign.md": ("1. `run_init.py carry research/", "3. `status.py log RUN approval"),
}
# The role-card lines release 2026-11-26 edits, by their first words (analyst: the two-series gap test and the shared
# sources wording; estimator: the plan's unit; gap-finder: estimate proposals; researcher: OCPR's search is the
# conductor's). A line of A missing from B, or a line of B not in A, must start with one of its card's prefixes. Every
# other card must still match A byte for byte.
CARD_EDITS = {
    "analyst.md": ("   - **Two-series gap test:**", "   - **Estimates:**"),
    "estimator.md": ("   Never change it afterwards.", "   `unit` is your spec's `unit`, verbatim"),
    "gap-finder.md": ("   - `\"type\": \"estimate\"` only for a key quantity",),
    "researcher.md": ("   **Official and registry APIs:**",),
}
WAVE_HARNESS = r"""
import { readFileSync } from 'node:fs'
const [, , path, argsJson] = process.argv
const src = readFileSync(path, 'utf8').replace('export const meta', 'const meta')
const calls = []
const agent = async (prompt, opts) => { calls.push({ prompt, opts }); return 'ok' }
const parallel = async thunks => Promise.all(thunks.map(t => t().catch(() => null)))
const body = new (async () => {}).constructor('agent', 'parallel', 'pipeline', 'phase', 'log', 'args', src)
const result = await body(agent, parallel, null, () => {}, () => {}, JSON.parse(argsJson))
console.log(JSON.stringify({ result, calls }))
"""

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
            text = p.read_text(errors="replace")
            spec = p.with_name(p.name.split(".")[0] + ".json")
            if p.suffix in (".done", ".failed") and spec.is_file():  # the spec's hash covers its masked timestamp
                h = hashlib.sha256(spec.read_bytes()).hexdigest()
                text = text.replace(h, "<hash of the spec>")
            files[str(p.relative_to(base))] = text
    return {k: MASK.sub("<masked>", v) for k, v in files.items()}


def static(a, b):
    """{name: (A's text, B's text)} for the role cards and the conductor docs (B's text "" when it holds A's lines)."""
    out = {}
    for card in sorted({p.name for p in Path(a, "agents").glob("*.md")} | {p.name for p in Path(b, "agents").glob("*.md")}):
        pa, pb = Path(a, "agents", card), Path(b, "agents", card)
        if card in CARD_EDITS and pa.exists() and pb.exists():
            la, lb = pa.read_text().splitlines(), pb.read_text().splitlines()
            off = [x for x in [l for l in la if l not in set(lb)] + [l for l in lb if l not in set(la)]
                   if x.strip() and not x.startswith(CARD_EDITS[card])]
            out[f"agents/{card}"] = ("\n".join(off), "")
            continue
        out[f"agents/{card}"] = (pa.read_bytes() if pa.exists() else None, pb.read_bytes() if pb.exists() else None)
    for doc, edited in EDITED.items():
        have = set(Path(b, doc).read_text().splitlines())
        gone = [line for line in Path(a, doc).read_text().splitlines()
                if line.strip() and line not in have and not line.startswith(edited)]
        out[f"{doc} (baseline lines)"] = ("\n".join(gone), "")
    return out


def wave_calls(skill, launch_args):
    """The agent() calls the skill's engine/wave.js makes for these jobs, or None without node."""
    node = shutil.which("node")
    if not node:
        return None
    args = {"run": "/r", "skill": "/s", "wave": 1, "stamp": "t", "typed": ["researcher", "red-teamer"], "jobs": launch_args}
    with tempfile.TemporaryDirectory() as d:
        h = Path(d) / "harness.mjs"
        h.write_text(WAVE_HARNESS)
        out = subprocess.run([node, str(h), str(Path(skill, "engine", "wave.js")), json.dumps(args)], capture_output=True,
                             text=True)
    if out.returncode:
        sys.exit(out.stderr)
    return out.stdout


def main():
    a, b = sys.argv[1], sys.argv[2]
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(f"{d}/a")
        os.makedirs(f"{d}/b")
        x, y = snapshot(a, f"{d}/a"), snapshot(b, f"{d}/b")
    launch = json.loads(x["stdout"].split("\n", 1)[0])  # the scenario's first line: mark-launch's job args (A's)
    calls = (wave_calls(a, launch), wave_calls(b, launch))
    if calls[0] is not None:
        x["engine/wave.js agent() calls"], y["engine/wave.js agent() calls"] = calls
    for k, (va, vb) in static(a, b).items():
        x[k], y[k] = va, vb
    diff = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
    for k in diff:
        print(f"DIFF {k}\n--- A\n{x.get(k)}\n--- B\n{y.get(k)}")
    print(f"{len(x)} files compared, {len(diff)} differ")
    sys.exit(1 if diff else 0)


if __name__ == "__main__":
    main()
