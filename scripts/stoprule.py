"""The collection stop rule, evaluated in code, never by the model (spec 4.3). Collection stops at the first of:
Collection work is every job type a gap-finder admits (jobs.ADMIT_TYPES: collect and estimate).
(a) sufficient: every mandatory evidence item (deliverable items are the grader's) meets its evidence bar, a gap-finder ran on that state, and no collection job waits;
(b) saturated: after at least one gap-finder round (admitted or spent), and a collection wave after the latest
    admitted round, 2 collection waves in a row moved no unmet mandatory item, and no mandatory item the wave's jobs
    serve, toward its bar; or nothing is left to try
    (a gap-finder launched after the last collection job, its proposals were admitted, and no collection job waits);
(c) cap: the plan's wave cap in gap-finder rounds, once the cap round's collection jobs have finished, or at once when
    a round past the cap was admitted (its jobs are skipped). From the cap round on, the output says last_round and the
    conductor runs no more gap-finders.
Usage never counts against the run: a wave trimmed for usage or cut by a usage limit (usage.cut_by_limit) never
counts toward (b), and (c) counts planning rounds, never launches. A wave run while a pilot held a fan-out, or one that
also ran a gap-finder, does not count toward (b) either; collection jobs riding in a gap-finder wave are credited to the
evaluation of the collection wave before it. A gap-finder counts once `jobs.py admit` logged its proposals (detail
"<f>: created ..."); one that ended blocked or failed, with nothing to admit, counts as a spent round."""
import argparse
import json
import re

import jobs
from common import append_jsonl, is_deliverable, log_event, now_iso, plan_params, prior_jobs, read_jsonl, run_dir
from usage import cut_by_limit

REL_RANK = {r: i for i, r in enumerate("FEDCBA")}  # A is best
WINDOW = 2  # collection waves in a row without progress
WORK = {jobs.LETTERS[t] for t in jobs.ADMIT_TYPES}  # job-id letters of collection work


def _work(ids):
    return any(j[:1] in WORK for j in ids or [])


def mandatory(run):
    try:
        cov = json.loads((run / "coverage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [c for c in cov if c.get("mandatory") and not is_deliverable(c)]


def score(c):
    """Progress toward the bar: met, independent origins, best reliability, open contradictions (fewer is better)."""
    return [int(bool(c.get("met"))), len(c.get("origins") or []), REL_RANK.get(c.get("best_reliability"), -1),
            -len(c.get("contradicted") or [])]


def collect_waves(run):
    """Finished collection waves that count toward (b): they ran collection jobs, were not trimmed for usage, were not
    cut by a usage limit, and were not a planner wave (one that also ran a gap-finder). [(wave, held)]"""
    ws = read_jsonl(run / "waves.jsonl")
    done = {w.get("wave"): w for w in ws if w.get("event") == "done"}
    return [(w["wave"], w.get("held", 0)) for w in ws
            if w.get("event") == "launch" and w.get("wave") in done and not w.get("trimmed")
            and not cut_by_limit(w, done[w["wave"]])
            and _work(w.get("jobs"))
            and not any(j.startswith("f") for j in w.get("jobs") or [])]


def moved(old, new, served=()):
    """Some item unmet in `old`, or served by the jobs of `new`'s wave (a deepening round the conductor admitted on
    a met item), got closer to its bar in `new`."""
    return any(any(b > a for a, b in zip(old["scores"].get(i, [0, 0, -1, 0]), new["scores"].get(i, [0, 0, -1, 0])))
               for i in set(old["unmet"]) | set(served))


def live_specs(run):
    """Effective specs of this run's jobs (a template instance's items live in its template), without a deep carry's
    prior jobs: their items, gap-finders and searches belong to the source run."""
    skip = prior_jobs(run)
    return {j: jobs.effective_spec(run, j) for j in jobs.all_ids(run) if j not in skip}


def evaluate(run):
    run = run_dir(run)
    if (run / "stop.json").exists():
        return json.loads((run / "stop.json").read_text())
    if jobs.in_flight(run):  # a redundant "continue" mid-wave: decide only between waves
        return {"fired": None, "wave": None, "unmet": [], "inflight": True}
    cov = mandatory(run)
    unmet = [c["item"] for c in cov if not c.get("met")]
    cw = collect_waves(run)
    wave = cw[-1][0] if cw else 0
    append_jsonl(run / "stoprule.jsonl", {"ts": now_iso(), "wave": wave, "unmet": unmet,
                                          "scores": {c["item"]: score(c) for c in cov}})
    last = {r["wave"]: r for r in read_jsonl(run / "stoprule.jsonl")}  # the latest evaluation after each wave
    specs = live_specs(run)
    waiting = [j for j in jobs.pending(run) if j in specs and specs[j]["type"] in jobs.ADMIT_TYPES]  # never a prior job
    admitted = {m.group(1) for e in read_jsonl(run / "log.jsonl") if e.get("event") == "admit"
                for m in [re.match(r"(f\d+): created ", str(e.get("detail") or ""))] if m}  # jobs.py admit's own line
    finders = [j for j, s in specs.items() if s["type"] == "gapfind"]
    planned = [j for j in finders if jobs.is_done(run, j) and j in admitted]  # gap-finders whose plan was acted on
    spent = [j for j in finders if jobs.is_failed(run, j)  # blocked or failed: nothing to admit, a round all the same
             or (jobs.is_done(run, j) and j not in admitted and jobs.proposals_problem(run, j))]
    rounds = len(planned) + len(spent)
    launched = [w for w in read_jsonl(run / "waves.jsonl") if w.get("event") == "launch"]
    last_plan = max((w["wave"] for w in launched if set(w.get("jobs") or []) & set(planned)), default=0)
    served = {w["wave"]: {i for j in w.get("jobs") or [] if j in specs for i in specs[j].get("items") or []}
              for w in launched}
    fired = None
    if not unmet and not waiting and any(specs[j].get("coverage_unmet") == [] for j in planned):
        fired = ("a", "every mandatory item meets its evidence bar, and a gap-finder ran on that state")
    if not fired:
        counted = [w for w, held in cw if not held][-(WINDOW + 1):]
        seq = [last[w] for w in counted if w in last]
        # unmet: with every item met, (a) decides; rounds: a gap-finder targets the holes before collection saturates
        # counted[-1] > last_plan: the jobs the latest admitted round created have run before collection saturates
        if (unmet and rounds and len(seq) == WINDOW + 1 and counted[-1] > last_plan
                and not any(moved(a, b, served.get(b["wave"], ())) for a, b in zip(seq, seq[1:]))):
            fired = ("b", f"{WINDOW} collection waves in a row moved no unmet or served mandatory item toward its bar")
    if not fired and planned and not waiting:
        last_collect = max((w["wave"] for w in launched if _work(w.get("jobs"))), default=0)
        if last_plan > last_collect:  # a gap-finder launched after every collection job had finished
            fired = ("b", "nothing left to try: no collection job waits after the last gap-finder")
    cap = plan_params(run)["wave_cap"]
    if not fired and cap and (rounds > cap or (rounds >= cap and not waiting)):
        fired = ("c", f"the plan's wave cap ({cap} gap-finder rounds) is reached")
    if not fired:  # last_round: the cap round is admitted, so run its jobs but no further gap-finder
        return {"fired": None, "wave": wave, "unmet": unmet, "last_round": bool(cap and rounds >= cap)}
    return stop(run, fired, wave, unmet, cov, specs, waiting)


def stop(run, fired, wave, unmet, cov, specs, waiting):
    rule, reason = fired
    by_item = {c["item"]: c for c in cov}
    skip = prior_jobs(run)  # a prior collect job's searches were for the source run's items
    gaps = []
    for item in unmet:
        searches = []
        for j, s in specs.items():
            if j not in skip and s["type"] in jobs.ADMIT_TYPES and item in (s.get("items") or []):
                res = jobs._result(run, j)
                tried = res.get("searches") if isinstance(res, dict) else None  # agent-written
                searches += [x for x in tried if isinstance(x, str)] if isinstance(tried, list) else []
        c = by_item[item]
        gaps.append({"item": item, "text": c.get("text"), "rows": c.get("rows") or [], "origins": c.get("origins") or [],
                     "searches": searches})
    for j in waiting:
        jobs.fail(run, j, f"skipped: collection stopped by rule ({rule})")
    out = {"fired": rule, "rule": rule, "reason": reason, "wave": wave, "ts": now_iso(), "gaps": gaps, "skipped": waiting}
    (run / "stop.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    log_event(run, "stop", f"collection stopped by rule ({rule}): {reason}; unmet {', '.join(unmet) or 'none'}; "
                           f"skipped {' '.join(waiting) or 'none'}",
              next_step="engine: verification (references/engine.md, Verification)")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    print(json.dumps(evaluate(ap.parse_args(argv).run), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
