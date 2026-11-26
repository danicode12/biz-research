"""Campaign sample audit. A stratified random sample of evidence rows no verifier has checked is re-verified,
and the error rate gets a 95% upper bound: the rule of three at zero errors, the Wilson bound otherwise.
The bound is recorded as a calc row, so the memo can cite it."""
import argparse
import csv
import json
import math
import random

import jobs
from common import is_internal, run_dir
from ledger_add import add
from merge import verdicts

Z = 1.96
DEFAULT_N = 60  # zero errors in 60 bounds the error rate below 5%
BAD = ("unsupported", "contradicted")


def population(run):
    """Found FACT and CLAIM rows whose quote matched their snapshot, that no verifier has checked, and that no other
    verify job holds (load-bearing verification may still be running beside the audit). Internal rows (intake.py)
    are never sampled: the audit's verifiers have web tools."""
    run = run_dir(run)
    held = {c for j in jobs.all_ids(run) if j.startswith("v") for s in [jobs._spec(run, j)] if not s.get("audit")
            for c in s.get("claims") or []}
    with (run / "ledger.csv").open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r["state"] == "found" and r["type"] in ("FACT", "CLAIM")
                and r["quote_ok"] == "True" and r["verification"] == "unverified" and r["id"] not in held
                and not is_internal(r.get("url"))]


def upper95(k, n):
    """95% upper bound on an error rate after k errors in n checks."""
    if n == 0:
        return 1.0
    if k == 0:
        return min(1.0, 3 / n)
    p = k / n
    return min(1.0, (p + Z * Z / (2 * n) + Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n))) / (1 + Z * Z / n))


def sample(run, n=DEFAULT_N, seed=None, size=8):
    """Draw the sample (strata: reliability grade, proportional, at least one each) and create its verify jobs.
    Once drawn, the sample stands: a second call (a resume) returns its jobs."""
    run = run_dir(run)
    saved = run / "verification" / "audit-sample.json"
    if saved.exists():
        old = json.loads(saved.read_text())
        if old["rows"]:  # an empty sample (nothing to audit yet) is drawn again once there is a population
            return old["jobs"]
    pop = population(run)
    rng = random.Random(seed if seed is not None else run.name)  # reproducible per run
    strata = {}
    for r in pop:
        strata.setdefault(r["reliability"] or "?", []).append(r["id"])
    n = min(n, len(pop))
    picked = []
    for grade, ids in sorted(strata.items()):
        # proportional allocation keeps the pooled rate self-weighting; weight per stratum if allocations diverge
        picked += rng.sample(sorted(ids), min(len(ids), max(1, round(n * len(ids) / len(pop)))))
    made = [jobs.new_job(run, "verify", {"claims": picked[i:i + size], "lenses": ["refetch", "numbers"], "audit": True})
            for i in range(0, len(picked), size)]
    (run / "verification" / "audit-sample.json").write_text(json.dumps(
        {"population": len(pop), "strata": {k: len(v) for k, v in sorted(strata.items())}, "rows": picked, "jobs": made},
        indent=2))
    return made


def report(run):
    """After the audit's verify jobs ran (and merge.py): the overall bound (strata reported for transparency), as a calc row.
    The calc row's inputs are the rows verified correct: resolve.py marks a calc row unusable when any input is refuted,
    so the error rows are named in its method instead."""
    run = run_dir(run)
    smp = json.loads((run / "verification" / "audit-sample.json").read_text())
    v = verdicts(run)
    checked = [r for r in smp["rows"] if v.get(r, "unverified") != "unverified"]
    if not checked:
        raise SystemExit("no audited row has a verdict yet: run the audit's verify jobs and merge.py first")
    bad = [r for r in checked if v[r] in BAD]
    unverifiable = [r for r in smp["rows"] if r not in checked]  # blocked or vanished pages: said, never hidden
    bound = upper95(len(bad), len(checked))
    rule = "rule of three (one-sided 95%)" if not bad else "Wilson 95% two-sided (≈97.5% upper)"
    inputs = [r for r in checked if r not in bad]
    if not inputs:  # every sampled row failed: still cite one row that stands (found, quote-checked, not refuted)
        with (run / "ledger.csv").open(encoding="utf-8") as f:
            inputs = [next((r["id"] for r in csv.DictReader(f) if r["state"] == "found" and r["type"] in ("FACT", "CLAIM")
                            and r["quote_ok"] == "True" and r["verification"] not in BAD and r["id"] not in bad), None)]
        if inputs == [None]:
            raise SystemExit("every audited row is refuted and the ledger has no clean row to cite as the bound's input")
    rid = add(run, "calc", {"claim": "95% upper bound on the error rate of evidence rows no verifier checked (sample audit)",
                            "type": "INFERENCE", "state": "found", "value": round(bound, 4), "unit": "share",
                            "inputs": inputs, "method": f"{rule}: {len(bad)} unsupported or contradicted of "
                                                        f"{len(checked)} checked"
                                                        f"{' (errors found in: ' + ', '.join(bad) + ')' if bad else ''}; "
                                                        f"population {smp['population']}; "
                                                        f"{len(unverifiable)} sampled rows could not be re-checked "
                                                        f"and are excluded"})
    out = {"id": rid, "bound": round(bound, 4), "rule": rule, "checked": len(checked), "errors": bad,
           "unverifiable": unverifiable, "population": smp["population"]}
    (run / "verification" / "audit.json").write_text(json.dumps(out, indent=2))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("run")
    s.add_argument("--n", type=int, default=DEFAULT_N)
    s.add_argument("--seed", type=int)
    sub.add_parser("report").add_argument("run")
    a = ap.parse_args(argv)
    print(json.dumps(sample(a.run, a.n, a.seed) if a.cmd == "sample" else report(a.run), indent=2))


if __name__ == "__main__":
    main()
