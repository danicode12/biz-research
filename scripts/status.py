"""Render STATUS.md from what is on disk, append decisions to log.jsonl, and record engine waves (waves.jsonl)."""
import argparse
import json
import math
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

import jobs
import ledger_add
from common import (EFFORTS, SKILL_DIR, active_path, append_jsonl, flags, log_event, log_since_carry, model_map, now_iso,
                    parse_iso, plan_flags, prior_ids, prior_jobs, read_jsonl, resolve_model, run_dir, run_mutex)
from jobs import summary as job_summary
import resolve
from resolve import load_ledger
from usage import cut_by_limit, read_usage, usage_file

NO_RESULT_LIMIT = 3   # waves an agent may end without writing a result before its job is closed as blocked
NO_RESULT_BOUND = 6   # waves the job ran ALONE without finishing, cut or not: no job loops forever
SILENT_WAVE = "all agents were silent: check the launch (Workflow call, permissions, agent types) before relaunching"
RETRY_DEFAULT_S = 60  # wait before retrying throttled lookups when no Retry-After was given
RETRY_MAX_S = 6 * 3600  # an agent-written Retry-After never pushes a retry further than this
FC_BUDGET = re.compile(r"\*\*Firecrawl credit budget:\*\*\s*([\d,]+)", re.I)
FC_SEARCH_CREDITS = 2  # a Firecrawl search costs about 2 credits and a plain scrape 1; a stealth scrape costs more

def log(run, event, detail, next_step=None):
    """status.py log RUN <event> <detail> --next <step>. An `approval` line also records the depth-stage flags the
    owner approved (plan_flags), when PLAN.md set any: resume reads them from the approval after the latest carry. It
    then also records plan_controls, the hash of the PLAN.md lines the depth stage reads live (depth.plan_controls)."""
    pf = plan_flags(run) if event == "approval" else {}
    if not pf:
        log_event(run, event, detail, next_step)
        return
    import depth  # here, not at the top: depth imports status (only a flagged plan's approval reads it)
    log_event(run, event, detail, next_step, plan_flags=pf, plan_controls=depth.plan_controls(run))


# engine.md §5 step 4's fallback: the step after the latest stage line (after the latest carry line)
STAGE_STEPS = [("collection stopped", "engine 3.2: verification"), ("verified", "engine 4.1: analyze"),
               ("analyzed", "engine 4.2: red team"), ("red-teamed", "engine 4.3: write"), ("graded", "4 deliver"),
               ("shipped with residue", "4 deliver"), ("delivered", "5 lessons"), ("lessons saved", "done")]
# collection and verification steps, also when usage.py pause wrapped them ("engine: paused ...; then <step>")
FROZEN_SKIP = re.compile(r"(?:^|; then )(?:engine (?:2|3)\b|engine: verification)")


# a depth run (depth: v1 logged at approval): "analyzed" resumes at the depth stage, "deepened" at the red team
DEPTH_STAGE_STEPS = [("deepened", "engine 4.2: red team"), ("analyzed", "engine 4.1b: depth stage")]


def stage_steps(run):
    """STAGE_STEPS, with the depth stage's two lines first when the latest approval logged depth v1."""
    return DEPTH_STAGE_STEPS + STAGE_STEPS if approved_flags(run).get("depth") == "v1" else STAGE_STEPS


def resume_point(run):
    """Where a resumed conductor continues, read only from the log after the latest carry line (a carried log holds
    the source run's approval and stage lines): {"step", "why"}. No approval there: the plan step (SKILL.md §2;
    after a plain carry, analysis-campaign.md §0 step 2). Else the latest Next from that approval on, except that a `carry --frozen` run (stop.json rule frozen) never enters collection or
    verification: such a Next becomes engine 4.1. With no Next: the step after the latest stage line, else engine 2
    (before stop.json) or engine 3.1 (after it). A void depth trial (a `void` line, or RUN/depth/void.json, which only
    a depth run writes) is done, whatever its Next."""
    run = run_dir(run)
    entries = log_since_carry(run)
    approvals = [n for n, e in enumerate(entries) if e.get("event") == "approval"]
    if not approvals:
        carry = entries[0] if entries and entries[0].get("event") == "carry" else None
        if carry and carry.get("mode") != "deep":  # a plain carry starts an analysis campaign
            return {"step": "plan", "why": "no approval after the latest carry line: references/analysis-campaign.md §0 "
                                           "step 2 (an analysis campaign: BRIEF.md and PLAN.md with its Carry line, ask once)"}
        return {"step": "plan", "why": "no approval after the latest carry line: SKILL.md §2 (show PLAN.md, ask once)"}
    if any(e.get("event") == "void" for e in entries) or (run / "depth" / "void.json").exists():
        return {"step": "done (void trial)", "why": "the depth question is void (a void line or depth/void.json): "
                                                   "no memo is written or graded; run jobs.py unlock RUN and stop"}
    stop = _json(run / "stop.json")
    frozen = bool(stop) and stop.get("rule") == "frozen"
    nxt = next((e["next"] for e in reversed(entries[approvals[-1]:]) if isinstance(e.get("next"), str) and e["next"]), None)
    if nxt and not (frozen and FROZEN_SKIP.search(nxt)):
        return {"step": nxt, "why": "the latest Next after the latest approval"}
    if frozen:
        return {"step": "engine 4.1: analyze", "why": "carried with --frozen: the collection loop (§2) and §3 never run"}
    stages = [str(e.get("detail") or "") for e in entries if e.get("event") == "stage"]
    steps = stage_steps(run)
    for detail in reversed(stages):
        step = next((s for k, s in steps if detail.startswith(k)), None)
        if step:
            return {"step": step, "why": f"the step after the stage line {detail!r}"}
    return ({"step": "engine 3.1: verification", "why": "stop.json exists and no stage line follows it"} if stop
            else {"step": "engine 2: wave loop", "why": "approved, nothing logged since"})


def approved_flags(run):
    """The plan flags logged by the latest approval after the latest carry line, else {} (never approved, or the
    approval is the source run's)."""
    ap = [e for e in log_since_carry(run) if e.get("event") == "approval"]
    f = ap[-1].get("plan_flags") if ap else None
    return f if isinstance(f, dict) else {}


def grade_line(run):
    files = sorted((run / "verification").glob("g*.grade.json"), key=lambda f: (len(f.name), f.name))
    if not files:
        return "not graded yet"
    try:
        g = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        g = None
    if not isinstance(g, dict):
        return f"unreadable grade file {files[-1].name}"
    fl = g.get("failures")
    return f"{'pass' if g.get('pass') else 'fail'} ({files[-1].name.split('.')[0]}), failures {len(fl) if isinstance(fl, list) else '?'}"


def firecrawl_spend(run):
    """(searches, scrapes, estimated credits, the plan's budget or None), from the agents' result counts of this run's
    jobs (a deep carry's prior jobs spent the source run's credits). A job run again overwrote its result, so this is
    a floor."""
    s = p = 0
    skip = prior_jobs(run)
    for f in (run / "jobs").glob("*.result.json"):
        if f.name.split(".")[0] in skip:
            continue
        c = (_json(f) or {}).get("counts")
        if isinstance(c, dict):
            s += c["firecrawl_searches"] if isinstance(c.get("firecrawl_searches"), int) else 0
            p += c["firecrawl_scrapes"] if isinstance(c.get("firecrawl_scrapes"), int) else 0
    try:
        m = FC_BUDGET.search((run / "PLAN.md").read_text(encoding="utf-8"))
    except OSError:
        m = None
    return s, p, FC_SEARCH_CREDITS * s + p, int(m.group(1).replace(",", "")) if m else None


def render(run):
    run = run_dir(run)
    js = job_summary(run)
    ms_path = run / "verification" / "merge-summary.json"
    try:
        ms = json.loads(ms_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ms = {}
    if isinstance(ms, dict) and ms:  # an older or partial summary may lack fields
        ms = {"rows": 0, "found": 0, "quote_ok": 0, "rejects": 0, "items_met": 0, "items_total": 0,
              "mandatory_unmet": [], **ms}
    else:
        ms = {}
    entries = read_jsonl(run / "log.jsonl")
    lines = [f"# STATUS: {run.name}", "", f"_Generated {now_iso()} by status.py from files on disk. Do not edit._", "",
             "## Jobs", f"- total {js['total']} · done {js['done']} · pending {js['pending']} · failed {js['failed']}"]
    lines += [f"  - {t}: done {c['done']}, pending {c['pending']}, failed {c['failed']}" for t, c in sorted(js["by_type"].items())]
    if js.get("prior"):
        lines.append(f"  - prior jobs carried from {prior_ids(run).get('source')}: {js['prior']} (not counted above)")
    lines += ["", "## Evidence"]
    if ms:
        lines += [f"- rows {ms['rows']} · found {ms['found']} · quotes verified in snapshot {ms['quote_ok']} · rejects {ms['rejects']}",
                  f"- checklist items met {ms['items_met']}/{ms['items_total']}",
                  f"- mandatory items not yet met: {', '.join(i for i in ms['mandatory_unmet'] if i not in ('K01', 'K02')) or 'none'}"]
        mix = ms.get("source_mix") or {}
        if mix.get("top_origin"):
            lines.append(f"- source mix: top origin {mix['top_origin']} ({mix['top_origin_share']:.0%} of found rows); "
                         f"items met by a single origin: {', '.join(mix.get('single_origin_items') or []) or 'none'}")
    else:
        lines.append("- not merged yet")
    s, p, credits, budget = firecrawl_spend(run)
    if s or p:
        lines.append(f"- Firecrawl: at least {credits} credits so far" + (f" of the plan's {budget}" if budget else "")
                     + f" ({s} searches, {p} scrapes, from the agents' counts; a stealth scrape costs more)")
        if budget and credits >= budget:
            lines.append("- WARNING: Firecrawl use has reached the plan's credit budget: tell the owner (it spends their credits)")
    lines.append(f"- grade: {grade_line(run)}")
    usage = usage_file(run)
    if usage.exists():
        raw = usage.read_text().strip()
        lines += ["", "## Usage", "```", raw, "```"]
        if '"seven_day' not in raw:
            lines.append("- weekly (seven_day): not reported by Claude Code; pacing uses the 5-hour window alone")
    eng = engine_lines(run)
    if eng:
        lines += ["", "## Engine"] + eng
    lines += ["", "## Recent log"] + [f"- {e.get('ts', '')} {e.get('event', '')}: {e.get('detail', '')}" for e in entries[-10:]]
    nxt = next((e["next"] for e in reversed(entries) if e.get("next")), None)
    lines += ["", "## Next", f"- {nxt or 'follow the conductor loop in SKILL.md'}", ""]
    (run / "STATUS.md").write_text("\n".join(lines), encoding="utf-8")
    return run / "STATUS.md"


def _render_quietly(run):
    """STATUS.md is a view: a bad file it shows (an agent's grade, a hand edit) must never block a launch or a close."""
    try:
        render(run)
    except Exception as e:  # noqa: BLE001 - any error here is cosmetic; the wave records are already written
        print(f"warning: STATUS.md not rendered: {type(e).__name__}: {e}", file=sys.stderr)


def _json(path):
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def waves(run):
    return read_jsonl(run_dir(run) / "waves.jsonl")


def inflight(ws):
    """The wave that was launched and not yet marked done, or None."""
    done = {w.get("wave") for w in ws if w.get("event") == "done"}
    open_ = [w["wave"] for w in ws if w.get("event") == "launch" and w.get("wave") not in done]
    return open_[-1] if open_ else None


def engine_lines(run):
    out = []
    lk = _json(run / ".lock")
    if lk:
        out.append(f"- lock: {lk.get('owner')} (heartbeat {lk.get('heartbeat')})")
    ws = waves(run)
    launched = [w for w in ws if w.get("event") == "launch"]
    if launched:
        out.append(f"- waves launched {len(launched)}, done {sum(w.get('event') == 'done' for w in ws)}")
        n = inflight(ws)
        if n is not None:
            w = next(x for x in launched if x.get("wave") == n)
            out.append(f"- wave {n} IN FLIGHT since {w.get('ts')}: {' '.join(w.get('jobs') or [])}")
    act = _json(active_path(run))
    if act and act.get("paused") and act.get("run") == str(run.resolve()):
        resume = f"Resume: `continue biz-research {act.get('run')}`"
        if act.get("owner"):
            n = inflight(ws)
            out.append("- PAUSED BY THE OWNER. " + (f"Wave {n} is still in flight: keep this session open until it ends. "
                                                    if n is not None else "Safe to close this session. ") + resume)
        else:
            out.append(f"- PAUSED until {act.get('resume_at')}: {act.get('reason')}. {resume} "
                       "(the mod sends it at that time if this session stays open)")
    stop = _json(run / "stop.json")
    if stop:
        out.append(f"- collection stopped by rule ({stop.get('rule')}): {stop.get('reason')}")
    return out


def mark_launch(run, typed=()):
    """Record the wave fit.json chose BEFORE it starts (an abrupt stop then leaves a clean resume point),
    and return the wave workflow's args. `typed`: the roles whose biz-research:<role> agent type this session lists."""
    run = run_dir(run).resolve()
    with run_mutex(run):
        fit = _json(run / "fit.json") or {}
        pend = set(jobs.pending(run))
        ids = [j for j in fit.get("jobs") or [] if j in pend and not jobs.has_result(run, j)]  # fit.json may be stale
        if fit.get("action") != "launch" or not ids:
            raise SystemExit("fit.json has no wave to launch: run usage.py fit first")
        ws = waves(run)
        if inflight(ws) is not None:
            raise SystemExit(f"wave {inflight(ws)} is still in flight: run status.py mark-done first")
        n = max((w.get("wave", 0) for w in ws), default=0) + 1
        stamp = now_iso()
        specs = {j: json.loads((run / "jobs" / f"{j}.json").read_text(encoding="utf-8")) for j in ids}
        for j in ids:  # the run statistics a writer can cite, as of its launch (a write job may wait for verify waves)
            if specs[j].get("type") == "write":
                resolve.snapshot_stats(run, j)
        # only a model name reaches the workflow: an analyze job's "xlsx" flag or any non-string never does
        args = [{"id": j, **{k: specs[j][k] for k in ("role", "model") if isinstance(specs[j].get(k), str) and specs[j][k]}}
                for j in ids]
        fl = flags(run)
        if fl["firecrawl"] == "off":  # P3: engine/wave.js adds the Firecrawl-off paragraph to these jobs' prompts
            args = [{**a, "firecrawl": "off"} for a in args]
        if prior_jobs(run):  # a deep carry: engine/wave.js adds the paragraph on the source run's jobs (cards unchanged)
            args = [{**a, "carry": "deep"} for a in args]
        import depth_io  # here, not at the top: depth_io imports `cards` lazily (inside ledger()), and `cards` imports merge
        for a in args:  # the depth stage: engine/wave.js adds a paragraph naming the job's section of depth-modes.md
            if sec := depth_io.section_for(run, specs[a["id"]]):
                a["depth"] = sec
        extra, missing = {}, []
        if model_map(fl) is not None:  # P2: never refuse a job without a model; resolve it from the map, never edit the spec
            for a in args:
                missing += [] if "model" in a else [a["id"]]
                a["model"] = resolve_model(fl, jobs.job_role(specs[a["id"]]["type"], specs[a["id"]]), a.get("model"))
            extra["models"] = {a["id"]: a["model"] for a in args}
        for a in args:  # P7: an effort level reaches the workflow only when it is one agent() accepts
            if specs[a["id"]].get("effort") in EFFORTS:
                a["effort"] = specs[a["id"]]["effort"]
        if any("effort" in a for a in args):
            extra["efforts"] = {a["id"]: a.get("effort", "default") for a in args}
        append_jsonl(run / "waves.jsonl", {"wave": n, "event": "launch", "ts": stamp, "jobs": ids,
                                           "trimmed": fit.get("trimmed", 0), "held": len(fit.get("held") or []),
                                           "usage": read_usage(run), **extra})
        if missing:
            log(run, "model", f"wave {n}: no model in the spec of {' '.join(missing)}: launched on "
                              f"{', '.join(sorted({extra['models'][j] for j in missing}))} from the plan's model map")
        log(run, "launch", f"wave {n}: {' '.join(ids)}",
            next_step=f"engine: wave {n} in flight: when it ends (or on resume), run status.py mark-done {run}")
    _render_quietly(run)
    return {"run": str(run), "skill": str(SKILL_DIR), "wave": n, "stamp": stamp, "typed": sorted(set(typed)),
            "jobs": args}


def waves_without_result(ws, jid):
    """(counted, alone): waves whose agent for jid ended without a result it kept (no_result, or cut_jobs). counted
    leaves out the waves a usage limit may have cut (usage.cut_by_limit, which includes a wave none of whose agents
    ran). alone counts, cut or not, only the waves jid ran by itself: nothing else used that window, so usage alone
    never charges it, and the taper (usage.fit) makes the wave after any cut wave where nothing finished a solo one."""
    launches = {w.get("wave"): w for w in ws if w.get("event") == "launch"}
    hit = [(launches.get(w.get("wave"), {}), w) for w in ws if w.get("event") == "done"
           and jid in (w.get("no_result") or []) + (w.get("cut_jobs") or [])]
    return sum(not cut_by_limit(l, w) for l, w in hit), sum(len(l.get("jobs") or []) == 1 for l, w in hit)


def _wrote_since(path, t):
    """Some agent wrote `path` (non-empty) at or after timestamp t."""
    return path.exists() and path.stat().st_size > 0 and path.stat().st_mtime >= t


def throttled_url(what):
    """The url a throttled lookup names: `what` itself when, stripped, it is one token ledger_add accepts as a url;
    else its first whitespace-separated token when that one is (a URL plus prose); else None (a query)."""
    tokens = what.split()
    for tok in ([what.strip()] if len(tokens) == 1 else tokens[:1]):
        if ledger_add.URL_RE.fullmatch(tok):
            return tok
    return None


def throttled_again(run, jid, thr):
    """A retry job's lookups that were throttled again are not retried again: each becomes a blocked gap row in its
    evidence (once: a re-run writes no duplicate), and the log says so; a row ledger_add refuses is logged, never raised. Every row is type UNKNOWN, which ledger_add
    validates on its searches (the full `what`); a row whose `what` names a url (throttled_url) also carries it.
    Returns the lookups it wrote rows for."""
    have = {r.get("claim") for r in read_jsonl(run / "evidence" / f"{jid}.jsonl") if isinstance(r, dict)}
    served = ledger_add.job_items(run, jid)  # a blocked row of a job that serves items needs one of them
    new = []
    for t in thr:
        claim = f"throttled again after one retry: {t['what']}"
        if claim in have:
            continue
        what = str(t["what"])
        url = throttled_url(what)
        try:
            ledger_add.add(run, jid, {"claim": claim, "type": "UNKNOWN", "state": "blocked", "searches": [what],
                                      "routes": [f"{t.get('tool') or 'tool'} throttled twice: not retried again"],
                                      **({"item": served[0]} if served else {}), **({"url": url} if url else {})})
        except ValueError as e:  # a refused gap row never aborts mark-done mid-wave: log it and go on
            log(run, "throttled", f"{jid}: gap row refused for {what!r}: {e}")
            continue
        have.add(claim)
        new.append(what)
    if new:
        log(run, "throttled", f"{jid}: lookups throttled again, not retried again (gap rows): {'; '.join(new)}")
    return new


def requeue_throttled(run, ids, now=None):
    """One retry job per finished collect job that reported throttled lookups, never before Retry-After. What its
    retry job reports throttled again becomes gap rows (throttled_again)."""
    now = now or datetime.now(timezone.utc)
    specs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (run / "jobs").glob("c*.json")
             if p.stem[1:].isdigit()}
    retried = {s.get("retry_of") for s in specs.values()}
    made = []
    for j in ids:
        spec = jobs.effective_spec(run, j) if j in specs else {}  # a template instance's items live in its template
        res = _json(run / "jobs" / f"{j}.result.json") or {}
        thr = res.get("throttled") if isinstance(res.get("throttled"), list) else []  # agent-written
        thr = [t for t in thr if isinstance(t, dict) and t.get("what")]
        if spec.get("type") != "collect" or not thr:
            continue
        if spec.get("retry_of"):
            throttled_again(run, j, thr)
            continue
        if j in retried:
            continue
        waits = []
        for t in thr:  # agent-written: "inf", "nan" or 1e20 must not break the date arithmetic
            try:
                w = float(t.get("retry_after") or RETRY_DEFAULT_S)
            except (TypeError, ValueError):
                w = RETRY_DEFAULT_S
            waits.append(min(max(w, 0), RETRY_MAX_S) if math.isfinite(w) else RETRY_DEFAULT_S)
        about = f" (about {spec['subject']})" if isinstance(spec.get("subject"), str) and spec["subject"] else ""
        made.append(jobs.new_job(run, "collect", {
            "question": f"Retry the lookups that were throttled in {j}{about}", "retry_of": j, "lookups": thr,
            "items": spec.get("items") or [], "geo": spec.get("geo"), "langs": spec.get("langs"), "key": f"retry:{j}",
            "not_before": (now + timedelta(seconds=max(waits))).strftime("%Y-%m-%dT%H:%M:%SZ")}))
    return made


def mark_done(run, next_step=None, now=None, cut_reported=False):
    """Close the wave in flight: validate what its agents wrote, record a usage reading, re-queue throttled
    lookups once, and close as blocked any job whose agent wrote nothing in NO_RESULT_LIMIT waves, or in
    NO_RESULT_BOUND waves of any kind that it ran alone. A wave a usage limit may have cut costs its jobs nothing: no attempt, and no
    count toward NO_RESULT_LIMIT (usage.cut_by_limit, which stoprule.py uses too). cut_reported (--cut): the
    conductor's session stopped at a usage limit during the wave. A wave where no agent left a result or evidence
    (all_silent) never ran, or was killed whole. The done record is appended last, so a crash before it loses nothing."""
    run = run_dir(run).resolve()
    with run_mutex(run):
        ws = waves(run)
        n = inflight(ws)
        if n is None:
            return {"wave": None, "detail": "no wave in flight"}
        launch = next(w for w in ws if w.get("event") == "launch" and w.get("wave") == n)
        ids = launch["jobs"]
        has = [j for j in ids if jobs.has_result(run, j)]  # a stale result (older than the spec) is no result
        no_result = [j for j in ids if j not in has and not jobs.is_done(run, j) and not jobs.is_failed(run, j)]
        rec = {"wave": n, "event": "done", "ts": now_iso(), "usage": read_usage(run), "no_result": no_result,
               **({"cut": "reported"} if cut_reported else {})}
        since = (parse_iso(launch.get("ts")) or datetime.fromtimestamp(0, timezone.utc)).timestamp()
        if not any(j not in no_result or _wrote_since(run / "evidence" / f"{j}.jsonl", since) for j in ids):
            rec["all_silent"] = True
        cut = cut_by_limit(launch, rec)  # decided once, before validation: attempts and counts agree
        validated = {j: jobs.validate(run, j, count=not cut)[1] for j in has}
        rec["cut_jobs"] = [j for j, v in validated.items() if v != "done"] if cut else []
        given_up = []
        for j in no_result + rec["cut_jobs"]:
            counted, alone = waves_without_result(ws + [rec], j)
            why = (f"agent wrote no result in {NO_RESULT_LIMIT} waves" if counted >= NO_RESULT_LIMIT
                   else f"agent produced nothing in {NO_RESULT_BOUND} waves" if alone >= NO_RESULT_BOUND else None)
            if why:
                (run / "jobs" / f"{j}.result.json").write_text(json.dumps({"status": "blocked", "routes": [why]}))
                validated[j] = jobs.validate(run, j)[1]
                given_up.append(j)
        retries = requeue_throttled(run, [j for j, v in validated.items() if v == "done"], now)
        over = [o for o in (jobs.over_budget(run, j) for j, v in validated.items() if v == "done") if o]
        if over:  # kept, never rejected: the pilot reviewer and the gap-finder see it in the log
            log(run, "budget", "over budget: " + "; ".join(over))
        append_jsonl(run / "waves.jsonl", rec)  # last: re-running after a crash makes no second retry (retry_of)
        left = [j for j in no_result if j not in given_up]
        warn = SILENT_WAVE if rec.get("all_silent") else ""  # repeated, it means a broken launch more than a limit
        log(run, "wave", f"wave {n} done{' (a usage limit may have cut it)' if cut else ''}: "
                         f"{sum(v == 'done' for v in validated.values())} done, "
                         f"{len(left)} without a result, retries {' '.join(retries) or 'none'}{'; ' + warn if warn else ''}",
            next_step=next_step or f"engine: after wave {n}: merge.py and citecheck.py, then the next step in references/engine.md")
        (run / "fit.json").unlink(missing_ok=True)  # spent: the next launch needs a fit that saw this wave (the taper)
    _render_quietly(run)
    return {"wave": n, "validated": validated, "no_result": left, "given_up": given_up, "retries": retries,
            "cut_by_limit": cut, **({"warning": warn} if warn else {})}


def _host(url):
    try:
        return urllib.parse.urlsplit(url).hostname or "?"
    except (TypeError, ValueError, AttributeError):
        return "?"


def _by_size(d):
    """Sites with the most entries first (a count dict's total, or a list's length), then by name."""
    size = lambda v: sum(v.values()) if isinstance(v, dict) else len(v)  # noqa: E731
    return dict(sorted(d.items(), key=lambda kv: (-size(kv[1]), kv[0])))


def lessons(run):
    """The data behind a run's research and access lessons (SKILL.md §5), per site: the fetch rungs that worked
    (sources/index.jsonl), what refused us and how (sources/fetch-log.jsonl: rung and status), and the blocked rows
    with the routes tried (ledger.csv). Read-only."""
    run = run_dir(run)
    worked, refused, blocked = {}, {}, {}
    for r in read_jsonl(run / "sources" / "index.jsonl"):
        if isinstance(r, dict):
            c = worked.setdefault(_host(r.get("url")), {})
            c[str(r.get("rung"))] = c.get(str(r.get("rung")), 0) + 1
    for r in read_jsonl(run / "sources" / "fetch-log.jsonl"):
        for t in (r.get("tried") or []) if isinstance(r, dict) else []:
            if isinstance(t, dict):
                c, k = refused.setdefault(_host(r.get("url")), {}), f"{t.get('rung')} {t.get('status')}"
                c[k] = c.get(k, 0) + 1
    for rid, row in load_ledger(run).items():
        if row.get("state") == "blocked":
            blocked.setdefault(_host(row.get("url")), []).append({"id": rid, "routes": row.get("routes") or ""})
    return {"worked": _by_size(worked), "refused": _by_size(refused), "blocked": _by_size(blocked)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("render").add_argument("run")
    lg = sub.add_parser("log")
    for arg in ("run", "event", "detail"):
        lg.add_argument(arg)
    lg.add_argument("--next")
    ml = sub.add_parser("mark-launch")
    ml.add_argument("run")
    ml.add_argument("--typed", nargs="*", default=[], metavar="ROLE",
                    help="the roles whose biz-research:<role> agent type this session lists, e.g. researcher verifier")
    md = sub.add_parser("mark-done")
    md.add_argument("run")
    md.add_argument("--next")
    md.add_argument("--cut", action="store_true",
                    help="this session stopped at a usage limit while the wave ran: the wave costs its jobs nothing")
    sub.add_parser("lessons").add_argument("run")
    sub.add_parser("resume-point").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "render":
        print(render(a.run))
    elif a.cmd == "log":
        log(a.run, a.event, a.detail, a.next)
    elif a.cmd == "mark-launch":
        print(json.dumps(mark_launch(a.run, a.typed), indent=2))
    elif a.cmd == "mark-done":
        print(json.dumps(mark_done(a.run, a.next, cut_reported=a.cut), indent=2))
    elif a.cmd == "lessons":
        print(json.dumps(lessons(a.run), indent=2, ensure_ascii=False))
    elif a.cmd == "resume-point":
        print(json.dumps(resume_point(a.run), indent=2))


if __name__ == "__main__":
    main()
