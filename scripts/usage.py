"""Usage pacing. Usage never limits scope: it decides only how many pending jobs the next wave runs, and when
to pause until a window resets. The biz-research mod writes research/.usage.json; status.py records a usage
reading when each wave launches and ends (waves.jsonl), which is how usage per job is measured."""
import argparse
import json
import math
import time
from datetime import datetime, timedelta, timezone

import jobs
from common import log_event, owner_paused, parse_iso, plan_params, read_jsonl, research_root, run_dir, set_active
from setup import host_warnings

THRESHOLD = 95.0                    # no window may be projected past this % (spec 11)
STALE_S = 900                       # the mod rewrites the file every 60 s; older means it is not running
RESOLUTION = 1.0                    # added to each measured rise: an overestimate, so a 2-job pilot never measures as free
RESUME_DELAY = timedelta(minutes=5)  # wait this long after a window resets
RECHECK = timedelta(minutes=30)     # when the full window has no reset time
MAX_WAVE = 1000                     # a workflow runs at most 1000 agents
RESERVE = 1                         # keep room for the planner step after the wave (the gap-finder), until stop.json
MEASURED_WAVES = 3
LIMIT_PCT = 99.0                    # a reading this high means the wave hit the limit
MAX_COST = THRESHOLD / (2 + RESERVE)  # cap on the cost per job: a job and the planner fit while a window reads <= ~31%
RESET_SLACK = timedelta(seconds=60)  # two readings of one reset time may differ by this much


def _iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def usage_file(run):
    return research_root(run) / ".usage.json"


def _load(path):
    for retry in (True, False):
        try:
            return json.loads(path.read_text())
        except OSError:
            return None
        except ValueError:
            if not retry:
                return None
            time.sleep(0.2)  # the mod may be mid-write (it cannot rename atomically): read once more


def read_usage(run, now=None):
    """{window: {"pct", "resets_at"}} from the mod's file; None when it is missing, stale or empty (unknown).
    A window whose reset time has passed reads 0%: the reading predates the reset."""
    now = now or datetime.now(timezone.utc)
    rec = _load(usage_file(run))
    ts = parse_iso(rec.get("ts")) if isinstance(rec, dict) else None
    if ts is None or now - ts > timedelta(seconds=STALE_S):
        return None
    out = {}
    for k, v in rec.items():
        if isinstance(v, dict) and isinstance(v.get("percentUsed"), (int, float)):
            reset = parse_iso(v.get("resetsAt")) if v.get("resetsAt") else None
            out[k] = ({"pct": 0.0, "resets_at": None} if reset and reset <= now
                      else {"pct": float(v["percentUsed"]), "resets_at": v.get("resetsAt")})
    return out or None


def _same_reset(x, y):
    """Two resets_at readings name the same reset. A missing one matches only a missing one."""
    a, b = (parse_iso(x) if x else None), (parse_iso(y) if y else None)
    return a == b if a is None or b is None else abs(a - b) <= RESET_SLACK


def cut_by_limit(launch, done):
    """A usage limit may have cut this wave: the conductor reported its session stopped at a limit during it
    (status.py mark-done --cut), none of its agents left a result or evidence (all_silent: it never ran, or was
    killed whole), a usage reading is unknown and some agent wrote no result (nothing rules out a limit), a window
    read >= LIMIT_PCT when it was marked done, or a window reset while it ran (mark-done often runs only after the
    reset, because the conductor stops at the limit too). The one test for both status.py (attempts and the
    no-result count) and stoprule.py (b): such a wave never counts against a job or against collection."""
    a, b = launch.get("usage") or {}, done.get("usage") or {}
    if done.get("cut") or done.get("all_silent") or ((not a or not b) and done.get("no_result")):
        return True
    return (any(v.get("pct", 0) >= LIMIT_PCT for v in b.values())
            or any(k in a and not _same_reset(a[k].get("resets_at"), v.get("resets_at")) for k, v in b.items()))


def finished(launch, done):
    """How many jobs of a wave ran to their end: launched minus no_result minus cut_jobs (set aside mid-job)."""
    return len(launch.get("jobs") or []) - len(done.get("no_result") or []) - len(done.get("cut_jobs") or [])


def taper(run):
    """(wave, finished) when the last wave marked done may have been cut by a usage limit, else None. The next wave
    then runs at most max(1, finished) jobs: the same fan-out would be cut the same way, and with usage unknown (or a
    cut wave that measured nothing) fit has nothing else to size it by. One job always runs."""
    ws = read_jsonl(run_dir(run) / "waves.jsonl")
    last = next((w for w in reversed(ws) if w.get("event") == "done"), None)
    launch = next((w for w in ws if w.get("event") == "launch" and last and w.get("wave") == last.get("wave")), None)
    return (last["wave"], finished(launch, last)) if launch and cut_by_limit(launch, last) else None


def per_job_cost(run, window, estimate):
    """% of `window` one job uses, pooled over the last measured waves; the plan's estimate until one is measured.
    A wave is measured per finished job: launched minus no_result minus cut_jobs (set aside mid-job). That is an
    overestimate (the safe side) when a limit cut the wave, and the reading that shows the estimate was too low. A wave
    where no job finished is not measured. A wave that crossed this window's reset is measured only when some job did
    not finish (the limit cut it): its rise is taken up to 100%. Otherwise it is not measured, and neither is a wave
    that crossed a weekly (seven_day) reset: costed to 100% it could pause the run for days while the week has room. The cost is capped at MAX_COST, so a
    wave that measured too high can never pause the run for good."""
    launches, pairs = {}, []
    for r in read_jsonl(run_dir(run) / "waves.jsonl"):
        if r.get("event") == "launch":
            launches[r.get("wave")] = r
        elif r.get("event") == "done" and r.get("wave") in launches:
            lr = launches[r["wave"]]
            a, b = (lr.get("usage") or {}).get(window), (r.get("usage") or {}).get(window)
            launched, n = len(lr.get("jobs") or []), finished(lr, r)
            if not (a and b and n > 0):
                continue
            if _same_reset(a.get("resets_at"), b.get("resets_at")) and a["pct"] <= b["pct"]:
                pairs.append((b["pct"] - a["pct"] + RESOLUTION, n))
            elif (a.get("resets_at") and not _same_reset(a["resets_at"], b.get("resets_at")) and n < launched
                  and not window.startswith("seven_day")):  # a week's reset inside a wave is a coincidence, not a cut
                pairs.append((100.0 - a["pct"] + RESOLUTION, n))  # it hit the limit, then the window reset
    pairs = pairs[-MEASURED_WAVES:]
    return min(sum(p for p, _ in pairs) / sum(n for _, n in pairs) if pairs else estimate, MAX_COST)


EFFORT_MIN_JOBS = 8  # finished jobs per effort level before a factor is reported (blueprint §6, P7)


def effort_factor(run, window="five_hour"):
    """Usage per finished job by effort level, from measured waves whose jobs all ran at one level (waves.jsonl
    `efforts`; a wave without it ran at the session's default), and each level's factor against the default. A level
    with fewer than EFFORT_MIN_JOBS finished jobs reports no factor. Mixed-level waves are not measured."""
    launches, per = {}, {}
    for r in read_jsonl(run_dir(run) / "waves.jsonl"):
        if r.get("event") == "launch":
            launches[r.get("wave")] = r
        elif r.get("event") == "done" and r.get("wave") in launches:
            lr = launches[r["wave"]]
            levels = set((lr.get("efforts") or {}).values()) or {"default"}
            a, b = (lr.get("usage") or {}).get(window), (r.get("usage") or {}).get(window)
            n = finished(lr, r)
            if len(levels) != 1 or not (a and b and n > 0) or cut_by_limit(lr, r):
                continue
            if _same_reset(a.get("resets_at"), b.get("resets_at")) and a["pct"] <= b["pct"]:
                level = levels.pop()
                rise, k = per.get(level, (0.0, 0))
                per[level] = (rise + b["pct"] - a["pct"], k + n)
    levels = {k: {"jobs": n, "per_job": round(rise / n, 4)} for k, (rise, n) in sorted(per.items())}
    base = levels.get("default")
    enough = lambda v: v["jobs"] >= EFFORT_MIN_JOBS  # noqa: E731
    factor = {k: round(v["per_job"] / base["per_job"], 3) for k, v in levels.items()
              if base and enough(base) and enough(v) and base["per_job"] > 0}
    return {"window": window, "levels": levels, "factor": factor, "min_jobs": EFFORT_MIN_JOBS}


def fit(run, now=None):
    """Choose the next wave: as many launchable jobs as fit under THRESHOLD in every window, or pause. After a wave
    a usage limit may have cut, at most max(1, the jobs that finished in it) (taper). Usage only delays jobs: the
    rest stay pending. Writes RUN/fit.json, which status.py mark-launch and usage.py pause read."""
    run = run_dir(run)
    now = now or datetime.now(timezone.utc)
    busy = jobs.in_flight(run)
    for j in jobs.pending(run):  # a late or misdirected agent's result: validate it, or the job is never launched again
        if j not in busy and jobs.has_result(run, j):
            jobs.validate(run, j)
    cand = jobs.launchable(run, now)
    ids = cand["launch"]
    use = read_usage(run, now)
    dec = {"ts": _iso(now), "held": cand["held"], "needs_review": cand["needs_review"], "windows": use,
           "host": host_warnings()}
    tp = taper(run)
    cap = max(1, tp[1]) if tp else MAX_WAVE
    note = f"; tapered to {cap}: wave {tp[0]} may have been cut by a usage limit, and {tp[1]} of its jobs finished" if tp else ""
    if owner_paused(run):  # the owner said "pause biz-research": nothing launches until their "continue"
        dec.update(action="pause", owner=True, jobs=[], trimmed=len(ids),
                   reason="paused by the owner: nothing launches until they say continue")
    elif not ids:
        waits = [nb for j in jobs.pending(run) for nb in [parse_iso(jobs._spec(run, j).get("not_before"))] if nb and nb > now]
        dec.update(action="empty", jobs=[], trimmed=0, reason="no launchable job",
                   **({"wait_until": _iso(min(waits))} if waits else {}))  # jobs that wait for a Retry-After
    elif use is None:
        n0 = min(len(ids), MAX_WAVE)
        n = min(n0, cap)
        dec.update(action="launch", jobs=ids[:n], trimmed=len(ids) - n,
                   reason="usage unknown (no fresh usage file): no proactive pause" + (note if n < n0 else ""))
    else:
        est = plan_params(run)["usage_per_job"]
        reserve = 0 if (run / "stop.json").exists() else RESERVE  # after collection no gap-finder follows a wave
        room = {k: max(0, math.floor((THRESHOLD - w["pct"]) / max(per_job_cost(run, k, est), 0.01)) - reserve)
                for k, w in use.items()}
        n0 = min(min(room.values()), len(ids), MAX_WAVE)
        if n0 == 0:
            full = [k for k, r in room.items() if r == 0]
            resets = [parse_iso(use[k]["resets_at"]) for k in full]
            at = max(resets) + RESUME_DELAY if all(resets) else now + RECHECK
            dec.update(action="pause", jobs=[], trimmed=len(ids), resume_at=_iso(at),
                       reason="no room under {:g}% for one more job: {}".format(
                           THRESHOLD, ", ".join("{} at {:g}%".format(k, use[k]["pct"]) for k in full)))
        else:
            tight, n = min(room, key=room.get), min(n0, cap)
            dec.update(action="launch", jobs=ids[:n], trimmed=len(ids) - n,
                       reason="room for {} jobs ({} at {:g}%)".format(room[tight], tight, use[tight]["pct"])
                       + (note if n < n0 else ""))
    (run / "fit.json").write_text(json.dumps(dec, indent=2))
    return dec


def pause(run, minutes=None, owner=False):
    """Record a pause: research/.active.json (the mod resumes from it), the decision log and STATUS.
    Uses fit.json's decision (a pause, or an empty wave whose jobs wait until `wait_until`), or `minutes` from now
    (a manual pause, or a live resume test). owner: the owner said "pause biz-research": no resume time, so the mod
    never resumes it, and only usage.py resume ends it; a wave in flight still finishes. The log's Next keeps the
    step the run was on."""
    import status  # status imports this module
    run = run_dir(run)
    prev = next((e["next"] for e in reversed(read_jsonl(run / "log.jsonl")) if e.get("next") and e.get("event") != "pause"),
                "engine 2: wave loop")
    if owner:
        n = status.inflight(status.waves(run))
        rec = set_active(run, paused=True, owner=True, resume_at=None, reason="paused by the owner", after_wave=n)
        log_event(run, "pause", "paused by the owner" + (f"; wave {n} is still in flight" if n is not None else ""),
                  next_step=f"engine: paused by the owner; then {prev}")
        status.render(run)
        return {**rec, "inflight": n}
    if minutes is not None:
        at, reason = _iso(datetime.now(timezone.utc) + timedelta(minutes=minutes)), f"manual pause for {minutes} min"
    else:
        dec = json.loads((run / "fit.json").read_text())
        if dec.get("action") == "pause" and dec.get("resume_at"):
            at, reason = dec["resume_at"], dec["reason"]
        elif dec.get("wait_until"):
            at, reason = dec["wait_until"], "every job left waits for its not_before time (a Retry-After)"
        else:
            raise SystemExit("fit.json says neither pause nor wait_until: run usage.py fit first")
    after = max((r.get("wave", 0) for r in read_jsonl(run / "waves.jsonl")), default=0)
    rec = set_active(run, paused=True, resume_at=at, reason=reason, after_wave=after)
    log_event(run, "pause", f"paused until {at}: {reason}", next_step=f"engine: paused until {at}; then {prev}")
    status.render(run)
    return rec


def resume(run):
    """The owner's "continue" after an owner pause: clear it (the mod's safety net applies again), log it, render STATUS."""
    import status  # status imports this module
    run = run_dir(run)
    if not owner_paused(run):
        return {"resumed": False, "detail": "the run is not paused by the owner"}
    rec = set_active(run)
    log_event(run, "resume", "resumed by the owner")
    status.render(run)
    return {"resumed": True, **rec}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("fit", "show", "effort-factor"):
        sub.add_parser(name).add_argument("run")
    p = sub.add_parser("pause")
    p.add_argument("run")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--in-minutes", type=float, help="pause for this long instead of until fit.json's resume time")
    how.add_argument("--owner", action="store_true", help="the owner paused the run: nothing resumes it but their continue")
    sub.add_parser("resume").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "fit":
        out = fit(a.run)
    elif a.cmd == "pause" and a.owner:
        rec = pause(a.run, owner=True)
        n = rec["inflight"]
        out = {**rec, "say": (f"Pause recorded. Wave {n} is still running: keep this session open; I will tell you "
                              "when it is safe to close." if n is not None else
                              f"Paused. It is safe to close this session. To resume, say 'continue biz-research "
                              f"{rec['run']}' in any session.")}
    elif a.cmd == "pause":
        rec = pause(a.run, a.in_minutes)
        out = {**rec, "say": f"Paused until {rec['resume_at']}. If this session stays open, the biz-research mod "
                             f"sends 'continue biz-research {rec['run']}' then. Otherwise say it in any session after that time."}
    elif a.cmd == "resume":
        out = resume(a.run)
    elif a.cmd == "effort-factor":
        out = effort_factor(a.run)
    else:
        use, est = read_usage(a.run), plan_params(a.run)["usage_per_job"]
        out = {"windows": use, "per_job": {k: per_job_cost(a.run, k, est) for k in (use or {})}, "estimate": est,
               **({"weekly": "not reported"} if use and not any(k.startswith("seven_day") for k in use) else {})}
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
