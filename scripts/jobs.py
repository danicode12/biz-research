"""Jobs as files. A job is done only when its result validated and a done marker holds its spec hash."""
import argparse
import copy
import csv
import json
import os
import re
import socket
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from common import (ADJUDICATORS, DELIVERABLE_ITEMS, active_path, append_jsonl, claude_process, clean_captures, is_internal, log_event, now_iso, owner_paused, parse_iso, plan_params, process_start, read_jsonl,
                    ROLE_BY_TYPE, flags, model_map, own_specs, prior_jobs, prior_rows, resolve_model, run_dir, run_mutex, set_active, sha256_text,
                    upgraded, write_atomic)
from merge import SEVERITY
import resolve

LETTERS = {"collect": "c", "datapull": "d", "extract": "x", "verify": "v", "estimate": "e",
           "gapfind": "f", "analyze": "a", "redteam": "r", "write": "w", "grade": "g", "pilotreview": "p",
           # analysis campaign (references/analysis-campaign.md)
           "tag": "t", "leaf": "l", "check": "h", "reduce": "u", "synth": "s", "integrate": "i",
           "strategist": "o", "judge": "j", "reader": "q"}
ANALYSIS_TYPES = ("tag", "leaf", "check", "reduce", "synth", "integrate", "strategist", "judge", "reader")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
TERMINAL = {"complete", "not_found", "blocked"}
MAX_ATTEMPTS = 3
LOCK_STALE_S = 6 * 3600  # only for an owner whose process cannot be checked
PILOT_MIN = 5  # a template with this many jobs runs a pilot first (spec 4.2)
ADMIT_CAP = {"quick": 5, "deep": 25, "campaign": 250}  # new jobs per gap-finder round; the rest wait a round
ADMIT_TYPES = ("collect", "estimate")
COUNT_KEYS = ("searches", "fetched", "firecrawl_searches", "firecrawl_scrapes")  # a budget and a result's counts share them
DEFAULT_BUDGET = {"collect": {"searches": 15, "fetched": 15, "firecrawl_searches": 10, "firecrawl_scrapes": 10},
                  "estimate": {"searches": 10, "fetched": 10, "firecrawl_searches": 5, "firecrawl_scrapes": 5}}
VERIFY_SIZE = 8  # claims per verifier (5-10 keeps it independent without paying per-claim overhead)
LENSES = {"quick": ["refetch", "numbers", "contrary"], "deep": ["refetch", "numbers", "contrary", "origin"],
          "campaign": ["refetch", "numbers", "contrary", "origin"]}
PROPOSAL_FIELDS = ("key", "question", "mode", "scope", "exclude", "langs", "hints", "why", "geo", "as_of",
                   "quantity", "unit", "framing", "base")  # agent-written: never role, model, template, pilot or not_before
VERDICTS = SEVERITY + ["unverified"]
GRADE_KINDS = ("writing", "evidence", "analysis", "unfixable")
FIRECRAWL_TYPES = ("collect", "estimate", "redteam", "verify")  # the web-tool roles
FIRECRAWL_OFF_HINT = ("Firecrawl is off for this run: never call firecrawl_search or firecrawl_scrape and skip the "
                      "firecrawl rungs (WebSearch, WebFetch and fetch.py only). A row whose route is firecrawl is dropped.")
SEVERITIES = ("critical", "minor")
# depth stage job modes (references/engine.md §4.1b): depth_cards.py checks their results
DEPTH_MODES = ("consensus", "depth-rank", "predict-match", "thesis", "inherited", "reconcile", "extract", "calc",
               "deepen-rows", "chain", "rederive", "depth-answer", "referee", "predict", "depth-redteam")


def _dir(run):
    return run_dir(run) / "jobs"


def template(run, name):
    """The current version of RUN/templates/<name>.json, or None."""
    try:
        t = json.loads((run_dir(run) / "templates" / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return t if isinstance(t, dict) else None


def set_template(run, name, body):
    """Write a template. A changed body bumps the version, keeps the old file, logs the changed fields,
    and moves the template's jobs to the new version so they run again."""
    if not NAME_RE.fullmatch(name or ""):
        raise ValueError("template names are lowercase letters, digits and dashes")
    body = {k: v for k, v in body.items() if k not in ("name", "version")}
    if body.get("type") not in LETTERS:
        raise ValueError(f"a template needs a job type: one of {sorted(LETTERS)}")
    if body["type"] in FIRECRAWL_TYPES and flags(run)["firecrawl"] == "off":  # P3: every edit keeps the off settings
        body = firecrawl_off(run, body["type"], body)
    d = run_dir(run) / "templates"
    d.mkdir(parents=True, exist_ok=True)
    cur = template(run, name)
    if cur is None:
        version, changed = 1, sorted(body)
    else:
        old = {k: v for k, v in cur.items() if k not in ("name", "version")}
        if old == body:
            return {"name": name, "version": cur["version"], "changed": []}
        if old.get("type") != body["type"]:
            raise ValueError("a template's job type never changes: make a new template")
        busy = sorted(j for j in in_flight(run) if _spec(run, j).get("template") == name)
        if busy:
            raise ValueError(f"{name}'s jobs {' '.join(busy)} are in flight: change it after status.py mark-done")
        version = cur["version"] + 1
        changed = sorted(k for k in set(old) | set(body) if old.get(k) != body.get(k))
        (d / f"{name}.v{cur['version']}.json").write_text(json.dumps(cur, indent=2, ensure_ascii=False))
        log_event(run, "template", f"{name} v{cur['version']} -> v{version}: changed {', '.join(changed)}")
    (d / f"{name}.json").write_text(json.dumps({"name": name, "version": version, **body}, indent=2, ensure_ascii=False))
    refresh(run)
    return {"name": name, "version": version, "changed": changed}


def refresh(run):
    """Move jobs made from an edited template to its current version: their spec hash changes, so they run again.
    A deep carry's prior jobs keep their specs (and so their done or failed markers): they belong to the source run."""
    out, skip = [], prior_jobs(run)
    for j in all_ids(run):
        if j in skip:
            continue
        p = _dir(run) / f"{j}.json"
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except ValueError as e:  # a hand edit (a send-back) that broke the JSON: say which file
            raise ValueError(f"{p} is not valid JSON ({e}): fix that edit") from None
        tpl = template(run, s["template"]) if s.get("template") else None
        if tpl and s.get("template_version") != tpl["version"]:
            s["template_version"] = tpl["version"]
            write_atomic(p, json.dumps(s, indent=2, ensure_ascii=False))  # pilot reviewers may refresh at once
            out.append(j)
    if out:
        log_event(run, "template", f"moved to the current template version: {' '.join(out)}")
    return out


def job_role(jtype, spec):
    """The role card a job runs (engine/wave.js): the spec's `role`, else its type's."""
    return spec["role"] if isinstance(spec.get("role"), str) and spec["role"] else ROLE_BY_TYPE.get(jtype)


def firecrawl_off(run, jtype, spec):
    """The spec (or template body) with FIRECRAWL_OFF_HINT in its hints and its budget's Firecrawl keys at 0 (its other
    keys kept); a spec of a type with a DEFAULT_BUDGET and no budget of its own gets that default. A template instance
    gets the off settings only on the hints or budget it overrides: the rest it reads from its template, which
    set_template keeps off, so a template edit (a pilot review) still reaches every instance. The exception is a
    template whose hints lack the off hint (written with Firecrawl on, e.g. carried from a source run): its instance
    gets the template's hints and budget, with the off settings, stamped on itself."""
    out, own = dict(spec), not spec.get("template")
    tpl = None if own else template(run, spec["template"])
    if tpl is not None and FIRECRAWL_OFF_HINT not in (tpl.get("hints") if isinstance(tpl.get("hints"), list) else []):
        own = True  # the template is not off: never let the instance read its Firecrawl budget or its hints alone
        for k in ("hints", "budget"):
            if k not in out and k in tpl:
                out[k] = copy.deepcopy(tpl[k])
        spec = out
    if isinstance(spec.get("budget"), dict):
        out["budget"] = {**spec["budget"], "firecrawl_searches": 0, "firecrawl_scrapes": 0}
    elif own and jtype in DEFAULT_BUDGET:
        out["budget"] = {**DEFAULT_BUDGET[jtype], "firecrawl_searches": 0, "firecrawl_scrapes": 0}
    if own or "hints" in spec:
        hints = [h for h in spec["hints"] if isinstance(h, str)] if isinstance(spec.get("hints"), list) else []
        out["hints"] = hints + ([] if FIRECRAWL_OFF_HINT in hints else [FIRECRAWL_OFF_HINT])
    return out


def drop_firecrawl_rows(run, jid):
    """With Firecrawl off, move the rows of evidence/<jid>.jsonl whose route is firecrawl (or firecrawl-stealth) to
    verification/<jid>.firecrawl-dropped.jsonl and log them; every other line is kept as it is. Returns their IDs."""
    shard = run_dir(run) / "evidence" / f"{jid}.jsonl"
    if flags(run)["firecrawl"] != "off" or not shard.exists():
        return []
    keep, dropped = [], []
    for line in shard.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            keep.append(line)
            continue
        if isinstance(r, dict) and str(r.get("route") or "").lower().startswith("firecrawl"):
            dropped.append(r)
        else:
            keep.append(line)
    if dropped:
        write_atomic(shard, "".join(f"{line}\n" for line in keep))
        for r in dropped:
            append_jsonl(run_dir(run) / "verification" / f"{jid}.firecrawl-dropped.jsonl", r)
        log_event(run, "firecrawl", f"{jid}: Firecrawl is off for this run: dropped {' '.join(str(r.get('id')) for r in dropped)}")
    return [r.get("id") for r in dropped]


def job_with_key(run, key):
    """The job of this run (never a deep carry's prior job) whose spec has `key`, or None. A spec that does not parse
    (a broken hand edit) is skipped here: refresh and validate name it."""
    if not (isinstance(key, str) and key):
        return None
    return next((j for j, s in own_specs(run, strict=False).items() if s.get("key") == key), None)


def new_job(run, jtype, spec):
    """Create a job and return its ID. In an upgraded run (common.upgraded) a spec whose `key` an existing job of this
    run already has returns that job's ID instead (J1): a re-entered step never makes a second job."""
    d = _dir(run)
    d.mkdir(parents=True, exist_ok=True)
    if upgraded(run) and (have := job_with_key(run, spec.get("key"))):
        if _spec(run, have)["type"] != jtype:
            raise ValueError(f"key {spec['key']!r} belongs to {have}, a {_spec(run, have)['type']} job, not {jtype}")
        return have
    version = spec.get("template_version", 1)
    if spec.get("template"):
        tpl = template(run, spec["template"])
        if tpl is None or tpl.get("type") != jtype:
            raise ValueError(f"no {jtype} template named {spec['template']!r}: create it with jobs.py template")
        version = tpl["version"]
    if jtype == "gapfind":  # the state it plans from (stoprule.py rule a), always computed, never passed in
        spec = {**spec, "coverage_unmet": _unmet(run)}
    fl = flags(run)
    if jtype != "datapull" and model_map(fl) is not None:  # P2: every agent job carries an exact model ID
        spec = {**spec, "model": resolve_model(fl, job_role(jtype, spec), spec.get("model"))}
    if fl["firecrawl"] == "off" and jtype in FIRECRAWL_TYPES:  # P3: budget 0 and the hint on every web-tool job
        spec = firecrawl_off(run, jtype, spec)
    if jtype == "write" and fl.get("depth") == "v1":  # a skipped or unconsumed depth stage is in every write's fix_list
        import depth  # here, not at the top: depth imports jobs
        have = spec.get("fix_list") if isinstance(spec.get("fix_list"), list) else []
        if add := [x for x in depth.fix_lines(run) if x not in have]:
            spec = {**spec, "fix_list": have + add}
    letter = LETTERS[jtype]
    while True:
        n = max((int(p.stem[1:]) for p in d.glob(f"{letter}*.json") if re.fullmatch(rf"{letter}\d+", p.stem)), default=0) + 1
        jid = f"{letter}{n:02d}"
        job = {**spec, "id": jid, "type": jtype, "template_version": version, "created": now_iso()}
        try:
            with (d / f"{jid}.json").open("x", encoding="utf-8") as f:  # O_EXCL: a parallel `new` took it -> next id
                f.write(json.dumps(job, indent=2, ensure_ascii=False))
            if jtype == "write":  # the run statistics its writer can cite; resolve.py checks [run:] against them
                resolve.snapshot_stats(run, jid)
            return jid
        except FileExistsError:
            continue


def _unmet(run):
    """Mandatory evidence items merge-summary.json lists as unmet, or None before the first merge."""
    try:
        ms = json.loads((run_dir(run) / "verification" / "merge-summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return [i for i in ms.get("mandatory_unmet") or [] if i not in DELIVERABLE_ITEMS]


def spec_hash(run, jid):
    return sha256_text((_dir(run) / f"{jid}.json").read_text(encoding="utf-8"))


def _marker(run, jid, kind):
    return _dir(run) / f"{jid}.{kind}"


def is_done(run, jid):
    m = _marker(run, jid, "done")
    return m.exists() and m.read_text().strip() == spec_hash(run, jid)


def is_failed(run, jid):
    m = _marker(run, jid, "failed")
    return m.exists() and m.read_text().split("\n", 1)[0] == spec_hash(run, jid)


def all_ids(run):
    return sorted(p.stem for p in _dir(run).glob("*.json") if re.fullmatch(r"[a-z]\d+", p.stem))


def fail(run, jid, reason):
    """Mark a job failed for its current spec; it is listed as a gap."""
    _marker(run, jid, "failed").write_text(f"{spec_hash(run, jid)}\n{reason}")


def pending(run):
    refresh(run)
    return [j for j in all_ids(run) if not is_done(run, j) and not is_failed(run, j)]


def proposals_problem(run, jid):
    """'' if analysis/<jid>.proposals.json is a valid proposals file (no length cap: a round may need many jobs)."""
    p = run_dir(run) / "analysis" / f"{jid}.proposals.json"
    try:
        text = p.read_text(encoding="utf-8")
        obj = json.loads(text)
    except (OSError, ValueError):
        return f"analysis/{jid}.proposals.json is missing or not JSON"
    props = obj.get("proposals") if isinstance(obj, dict) else None
    if not isinstance(props, list) or not all(isinstance(x, dict) for x in props):
        return 'the proposals file needs {"proposals": [{...}, ...]}'
    return ""


def grade_problem(run, jid):
    """'' if verification/<jid>.grade.json is consistent: every failure has an item, a kind and a severity; every
    checklist item has pass true or false; an item fails exactly when it has a critical failure; and the grade passes
    exactly when no failure is critical and resolve was clean."""
    try:
        g = json.loads((run / "verification" / f"{jid}.grade.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"verification/{jid}.grade.json is missing or not JSON"
    if not (isinstance(g, dict) and isinstance(g.get("items"), list) and isinstance(g.get("failures"), list)):
        return "grade.json needs an items list and a failures list"
    fails = g["failures"]
    if not all(isinstance(f, dict) and isinstance(f.get("item"), str) and f.get("kind") in GRADE_KINDS
               and f.get("severity") in SEVERITIES for f in fails):
        return (f"every failure needs item, kind ({'|'.join(GRADE_KINDS)}) and severity ({'|'.join(SEVERITIES)})")
    items = {i.get("id"): i.get("pass") for i in g["items"] if isinstance(i, dict)}
    try:
        ids = [c["id"] for c in json.loads((run / "checklist.json").read_text(encoding="utf-8"))]
    except (OSError, ValueError, KeyError, TypeError):
        ids = []
    missing = [i for i in ids if not isinstance(items.get(i), bool)]
    if missing:
        return f"items needs pass true or false for every checklist item: missing {', '.join(missing)}"
    critical = {f["item"] for f in fails if f["severity"] == "critical"}
    wrong = sorted(str(i) for i, p in items.items() if isinstance(p, bool) and p == (i in critical))
    if wrong:
        return f"items {', '.join(wrong)}: an item fails exactly when it has a critical failure"
    should = not critical and g.get("resolve_clean") is True
    if g.get("pass") is not should:
        return (f"pass must be {'true' if should else 'false'}: a grade passes exactly when no failure is critical "
                "and resolve_clean is true")
    return ""


def check_result(run, jid):
    """'' if the job's result is acceptable, else the reason."""
    run = run_dir(run)
    job = json.loads((_dir(run) / f"{jid}.json").read_text(encoding="utf-8"))
    try:
        res = json.loads((_dir(run) / f"{jid}.result.json").read_text(encoding="utf-8"))
    except ValueError:
        res = None
    if not isinstance(res, dict):
        return "result.json is not a valid JSON object"
    status = res.get("status")
    if status not in TERMINAL:
        return f"status {status!r} is not terminal ({sorted(TERMINAL)})"
    if status == "not_found" and not (isinstance(res.get("searches"), list) and res["searches"]):
        return "not_found needs the searches run"
    if status == "blocked" and not (isinstance(res.get("routes"), list) and res["routes"]):
        return "blocked needs the access routes tried"
    if status == "complete":
        if job["type"] in ("collect", "datapull"):
            rows = read_jsonl(run / "evidence" / f"{jid}.jsonl")
            if not any(isinstance(r, dict) and r.get("state") == "found" and (r.get("snapshot") or r.get("query_url")) for r in rows):
                return "complete needs at least one found row with a snapshot"
        else:
            outs = res.get("outputs")
            ok = lambda o: isinstance(o, str) and o and not Path(o).is_absolute() and ".." not in Path(o).parts
            if not isinstance(outs, list) or not outs or not all(ok(o) and (run / o).exists() for o in outs):
                return "complete needs existing output files listed in 'outputs'"
            if job["type"] == "write" and isinstance(job.get("brief"), str) and job["brief"] not in outs:
                return (f"list both deliverables in 'outputs': {job.get('deliverable')} and {job['brief']} "
                        "(the owner brief is part of the write job)")
            if job["type"] == "gapfind" and (why := proposals_problem(run, jid)):
                return why
            if job["type"] == "grade" and (why := grade_problem(run, jid)):
                return why
            if job["type"] == "estimate":  # engine §3.8 feeds `estimate` to calc.py --agg: never another job's row
                est = res.get("estimate")
                mine = [r for r in read_jsonl(run / "evidence" / f"{jid}.jsonl") if isinstance(r, dict) and r.get("id") == est]
                if not (isinstance(est, str) and mine and mine[0].get("type") == "INFERENCE"
                        and str(mine[0].get("method") or "").startswith("estimate:")):
                    return (f"'estimate' must be the ID of your own estimate row in evidence/{jid}.jsonl "
                            "(type INFERENCE, method starting 'estimate:')")
            if job["type"] == "verify":
                vs = [v for v in read_jsonl(run / "verification" / f"{jid}.verdicts.jsonl")
                      if isinstance(v, dict) and isinstance(v.get("id"), str) and v.get("verdict") in VERDICTS]
                if not vs:
                    return f"verification/{jid}.verdicts.jsonl needs lines with an id and a verdict in {VERDICTS}"
                missing = [c for c in job.get("claims") or [] if c not in {v["id"] for v in vs}]
                if missing:
                    return (f"no verdict for {', '.join(missing)}: write a line for every claim and lens "
                            "(verdict unverified, with the reason, if you could not check it)")
                have = {(v["id"], v.get("lens")) for v in vs}
                lenses = [x for x in job.get("lenses") or [] if isinstance(x, str)]
                gaps = [f"{c} {x}" for c in job.get("claims") or [] for x in lenses if (c, x) not in have]
                if gaps:
                    return (f"no verdict line for {', '.join(gaps[:10])}{' and more' if len(gaps) > 10 else ''}: write "
                            "one line per claim and lens (verdict unverified, with the reason, for a lens you could not apply)")
            # a depth mode is checked by depth_cards under depth v1, or when the conductor gave the job a depth section
            # (arm B of the pre-trial check runs deepen-rows with no Depth flag); depth_section is never agent-written
            depth_mode = job.get("mode") in DEPTH_MODES and (flags(run).get("depth") == "v1"
                                                             or isinstance(job.get("depth_section"), str))
            if job["type"] in ANALYSIS_TYPES and not depth_mode:
                import analysis_jobs  # here, not at the top: analysis_jobs imports model, which imports merge
                if why := analysis_jobs.problem(run, job, res):
                    return why
        import depth_cards  # here, not at the top: depth_cards imports jobs (an import cycle)
        if why := depth_cards.problem(run, job, res):
            return why
    return ""


def in_flight(run):
    """The jobs of the wave that was launched and not yet marked done (RUN/waves.jsonl)."""
    ws = read_jsonl(run_dir(run) / "waves.jsonl")
    done = {w.get("wave") for w in ws if w.get("event") == "done"}
    return {j for w in ws if w.get("event") == "launch" and w.get("wave") not in done for j in w.get("jobs") or []}


def validate(run, jid, count=True):
    """Accept a result, or reject it and count an attempt. count=False (a wave a usage limit may have cut):
    the bad result is set aside and costs no attempt."""
    d = _dir(run)
    rp = d / f"{jid}.result.json"
    if not rp.exists():
        return False, "no result yet"
    if rp.stat().st_mtime_ns < (d / f"{jid}.json").stat().st_mtime_ns:  # written for an older spec
        rp.replace(d / f"{jid}.result.stale.json")
        return False, "no result yet"
    drop_firecrawl_rows(run, jid)  # P3: only Firecrawl rows go; the job is judged on the rest
    reason = check_result(run, jid)
    h = spec_hash(run, jid)
    if not reason:
        _marker(run, jid, "done").write_text(h)
        return True, "done"
    if not count:
        rp.replace(d / f"{jid}.result.rejected-limit.json")
        return False, f"not counted (a usage limit may have cut the agent): {reason}"
    att = _marker(run, jid, "attempts")
    prev, _, ph = att.read_text().partition(" ") if att.exists() else ("0", "", "")
    n = (int(prev) if prev.isdigit() and ph.strip() == h else 0) + 1  # a corrupt count restarts at 1
    att.write_text(f"{n} {h}")
    rp.replace(d / f"{jid}.result.rejected-{n}.json")  # consume: the agent must write a fresh result
    if n >= MAX_ATTEMPTS:
        fail(run, jid, reason)
        return False, f"failed after {n} attempts: {reason}"
    return False, f"attempt {n}: {reason}"


def _spec(run, jid):
    return json.loads((_dir(run) / f"{jid}.json").read_text(encoding="utf-8"))


def _result(run, jid):
    try:
        return json.loads((_dir(run) / f"{jid}.result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def effective_spec(run, jid):
    """The job's spec over its template's fields (items, langs, geo, hints, ...): what its agent works from."""
    s = _spec(run, jid)
    return {**(template(run, s["template"]) or {}), **s} if s.get("template") else s


def has_result(run, jid):
    """A result written for the current spec. One older than the spec (a template bump, a send-back) is stale."""
    rp = _dir(run) / f"{jid}.result.json"
    return rp.exists() and rp.stat().st_mtime_ns >= (_dir(run) / f"{jid}.json").stat().st_mtime_ns


def launchable(run, now=None):
    """What the next wave may run: pending jobs an agent runs (not datapull), with no result waiting for
    validation, past their not_before time, and not held back by an unfinished template pilot. A deep carry's prior
    jobs are never launched (nor hold anything back): they ran in the source run, so a carried template's new
    instances run their own pilot and review."""
    run = run_dir(run)
    now = now or datetime.now(timezone.utc)
    skip = prior_jobs(run)
    pend = [j for j in pending(run) if j not in skip]
    specs = own_specs(run)  # pilots and reviews are grouped from this run's jobs only
    ready = []
    for j in pend:
        nb = parse_iso(specs[j].get("not_before")) if specs[j].get("not_before") else None
        if specs[j]["type"] == "datapull" or has_result(run, j) or (nb and nb > now):
            continue
        ready.append(j)
    held, review = set(), []
    if plan_params(run)["tier"] != "quick":
        by_t = {}
        for j, s in specs.items():
            if s.get("template"):
                by_t.setdefault(s["template"], []).append(j)
        reviews = {s.get("reviews"): j for j, s in specs.items() if s["type"] == "pilotreview"}
        for t, ids in by_t.items():
            rj = reviews.get(t)
            if len(ids) < PILOT_MIN or (rj and (is_done(run, rj) or is_failed(run, rj))):
                continue
            pilots = [j for j in ids if specs[j].get("pilot")] or ids[:3 if len(ids) >= 10 else 2]
            if all(is_done(run, j) or is_failed(run, j) for j in pilots):
                held |= set(ids)  # the pilot ran: hold the fan-out until its review is done
                if not rj:
                    review.append(t)
            else:
                held |= set(ids) - set(pilots)
                held |= {rj} if rj else set()  # a review created early waits for the pilot it reviews
    # a writer or grader never runs beside work that can still change what it reads (B F8): it waits until every other
    # agent job (collect, verify, estimate, analyze, red team...) is done or failed; a grader also waits for the writer
    others = [j for j in pend if specs[j]["type"] not in ("write", "grade", "datapull")]
    writing = [j for j in pend if specs[j]["type"] == "write"]
    for j in ready:
        t = specs[j]["type"]
        if (t in ("write", "grade") and others) or (t == "grade" and writing):
            held.add(j)
    if (run / "depth" / "void.json").exists():  # a void depth question never ships a memo (blueprint R2)
        held |= {j for j in ready if specs[j]["type"] in ("write", "grade")}
    writers = {j for j in ready if specs[j]["type"] in ("write", "grade")}
    if writers and flags(run).get("depth") == "v1":
        import depth  # nor before the depth stage settled (depth.write_hold); a trial below a quorum is voided there
        if depth.write_hold(run):
            held |= writers
        lines = depth.fix_lines(run)  # a state reached after new_job (not consumed): in the fix_list before launch
        for j in sorted(writers):
            have = specs[j].get("fix_list") if isinstance(specs[j].get("fix_list"), list) else []
            if specs[j]["type"] == "write" and (add := [x for x in lines if x not in have]):
                p = _dir(run) / f"{j}.json"
                s = json.loads(p.read_text(encoding="utf-8"))
                s["fix_list"] = have + add
                write_atomic(p, json.dumps(s, indent=2, ensure_ascii=False))
                log_event(run, "depth", f"{j}: fix_list gets {'; '.join(add)}")
    for j in ready:
        if specs[j]["type"] == "verify" and specs[j].get("local"):
            held.add(j)  # a local verify job (internal rows) is completed only by intake.py check, never launched
    # analysis campaign: a job waits for every job its spec lists in `after` that is still pending (done or failed
    # ones no longer hold it: a failed leaf is a gap its reducer discloses)
    pend_set = set(pend)
    for j in ready:
        if any(a in pend_set for a in specs[j].get("after") or []):
            held.add(j)
    # planner jobs first: the room fit trims to goes to the gap-finder and pilot reviews before collect jobs
    launch = sorted((j for j in ready if j not in held), key=lambda j: j[0] not in "pf")
    return {"launch": launch, "held": [j for j in ready if j in held], "needs_review": review}


def over_budget(run, jid):
    """'' or 'c04: searches 15 of 12, fetched 26 of 16' for a finished job whose result counts passed its budget (an
    older spec's `fetches` counts as `fetched`). Logged, never rejected: the evidence is kept."""
    spec, res = effective_spec(run, jid), _result(run, jid) or {}
    budget = spec.get("budget") if isinstance(spec.get("budget"), dict) else {}
    budget = {("fetched" if k == "fetches" else k): v for k, v in budget.items()}
    counts = res.get("counts") if isinstance(res.get("counts"), dict) else {}
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    over = [f"{k} {counts[k]} of {budget[k]}" for k in COUNT_KEYS
            if num(budget.get(k)) and num(counts.get(k)) and counts[k] > budget[k]]
    return f"{jid}: {', '.join(over)}" if over else ""


def estimate_proposal(p):
    """An estimate proposal in the estimator spec's own shape (engine.md §3 step 3), which gap-finders write: `items`
    (a list, or one ID) in place of `serves` becomes serves (its first ID) and `more_items` (the rest, which admit
    keeps in the job's items), and a missing question is made from the quantity and framing."""
    p = dict(p)
    items = [p["items"]] if isinstance(p.get("items"), str) else p.get("items")
    if p.get("serves") is None and isinstance(items, list) and items and isinstance(items[0], str):
        p["serves"] = items[0]
    if isinstance(items, list):
        p["more_items"] = list(dict.fromkeys(i for i in items if i != p.get("serves")))
    if not (isinstance(p.get("question"), str) and p["question"].strip()) and isinstance(p.get("quantity"), str) \
            and p["quantity"].strip():
        framing = f" ({p['framing']} framing)" if isinstance(p.get("framing"), str) and p["framing"].strip() else ""
        p["question"] = f"Estimate {p['quantity'].strip()}{framing}"
    return p


def admit(run, fid, accept):
    """Create jobs from the proposals of gap-finder job `fid` that the conductor accepted ("all", or a set of
    1-based numbers). Code checks each one, drops duplicates by ownership key, and clamps the round to the tier."""
    run = run_dir(run)
    if fid not in all_ids(run) or _spec(run, fid)["type"] != "gapfind":
        raise ValueError(f"{fid} is not a gapfind job of this run")
    if why := proposals_problem(run, fid):
        raise ValueError(why)
    props = json.loads((run / "analysis" / f"{fid}.proposals.json").read_text(encoding="utf-8"))["proposals"]
    try:
        items = {i["id"] for i in json.loads((run / "checklist.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        items = set()
    specs = list(own_specs(run).values())  # a deep carry's prior keys are the source run's: never taken here
    keys = {s.get("key") for s in specs if s.get("key")}
    # the cap is per gap-finder: what it already admitted counts, so a second call can't admit the deferred ones
    cap = ADMIT_CAP.get(plan_params(run)["tier"], min(ADMIT_CAP.values())) - sum(s.get("proposed_by") == fid for s in specs)
    out = {"created": [], "rejected": [], "invalid": [], "duplicate": [], "deferred": []}
    for n, p in enumerate(props, 1):
        if accept != "all" and n not in accept:
            out["rejected"].append(n)
            continue
        if p.get("type") == "estimate":
            p = estimate_proposal(p)
        jtype, serves, key = p.get("type", "collect"), p.get("serves"), p.get("key")
        bad = ([] if jtype in ADMIT_TYPES else [f"type {jtype!r} is not one of {ADMIT_TYPES}"]) + \
              ([] if isinstance(key, str) and key.strip() else ["no ownership key"]) + \
              ([] if isinstance(serves, str) and (serves == "brief" or serves in items) else [f"serves {serves!r} is neither a checklist item nor 'brief'"]) + \
              ([] if isinstance(p.get("question"), str) and p["question"].strip() else ["no question"]) + \
              [f"items {i!r} is not a checklist item" for i in p.get("more_items") or [] if i not in items]
        if bad:
            out["invalid"].append(f"{n}: {'; '.join(bad)}")
        elif key in keys:
            out["duplicate"].append(f"{n}: {key}")
        elif len(out["created"]) >= cap:
            out["deferred"].append(n)
        else:
            spec = {k: p[k] for k in PROPOSAL_FIELDS if k in p}
            spec.update(items=([] if serves == "brief" else [serves]) + (p.get("more_items") or []), proposed_by=fid,
                        budget=dict(DEFAULT_BUDGET[jtype]))
            out["created"].append(new_job(run, jtype, spec))
            keys.add(key)
    log_event(run, "admit", f"{fid}: created {' '.join(out['created']) or 'none'}; rejected {out['rejected']}; "
                            f"invalid {out['invalid']}; duplicate {out['duplicate']}; deferred {out['deferred']}")
    return out


# keys whose jobs' rows are load-bearing: red-team, analyst-gap, fix and campaign gap checks, and, under `depth: v1`
# only, the depth stage's screens, second sweeps, local-note URLs and assumption flags (implied cards' screens are
# screen: jobs too); a run with no Depth flag keeps the baseline's four
BASE_CHECK_PREFIXES = ("redteam:", "analyst:", "fix:", "gap:")
CHECK_PREFIXES = BASE_CHECK_PREFIXES + ("screen:", "sweep2:", "local:", "flag:")


def built_on(run, led):
    """Evidence rows numbers stand on, wherever their item: every input of an INFERENCE row (calc or estimate; an
    INFERENCE input is itself walked, as it is a ledger row too) and every analysis/model.json input. Plus every row
    of a red-team check, analyst-gap, fix or campaign gap job (key "redteam:...", "analyst:...", "fix:..." or "gap:..."),
    which the analysis or the memo asked for, and under depth v1 of the depth stage's own checks (CHECK_PREFIXES). In a
    deep carry, prior calc rows and prior check jobs are no roots: a prior row is load-bearing only when a new number
    stands on it or the conductor passes it as `extra`."""
    prows, pjobs = prior_rows(run), prior_jobs(run)  # a deep carry's own numbers and checks are not this run's
    prefixes = CHECK_PREFIXES if flags(run).get("depth") == "v1" else BASE_CHECK_PREFIXES
    ids = [i for rid, r in led.items() if r.get("type") == "INFERENCE" and rid not in prows
           for i in (r.get("inputs") or "").split(",") if i]
    if prows:  # a new number built on a prior calc row stands on that row's inputs too
        k, have = 0, set(ids)
        while k < len(ids):
            r = led.get(ids[k]) or {}
            if ids[k] in prows and r.get("type") == "INFERENCE":
                more = [i for i in (r.get("inputs") or "").split(",") if i and i not in have]
                ids += more
                have |= set(more)
            k += 1
    try:
        model = json.loads((run / "analysis" / "model.json").read_text(encoding="utf-8"))
        ids += [x["id"] for x in model.get("inputs") or [] if isinstance(x, dict) and isinstance(x.get("id"), str)]
    except (OSError, ValueError, AttributeError):
        pass
    checks = {j for j in all_ids(run) if j not in pjobs
              and str(_spec(run, j).get("key") or "").startswith(prefixes)}
    ids += [rid for rid, r in led.items() if r.get("job") in checks]
    return [i for i in dict.fromkeys(ids) if (led.get(i) or {}).get("type") != "INFERENCE"
            and (led.get(i) or {}).get("state", "found") == "found"]  # a lookup that found nothing has no claim


def verify_history(run, adjudicate=False):
    """(sent, misses): the claims some verify job (adjudicate: adjudicator job) holds or held, and for each claim how
    many such jobs failed, ended blocked, or (adjudicators) finished without ruling on it. A deep carry's prior verify
    job that failed or ended blocked (prior.deepen fails the ones still pending) is no miss of this run: its claims can
    still be batched, so a cited prior row (prior.py cited, then verify-batches --ids) is never blocked by the carry.
    A prior adjudicator that finished but abstained still counts, so an adjudication the source run closed stays
    closed."""
    seen, misses, prior = set(), {}, prior_jobs(run)
    for j in all_ids(run):
        s = _spec(run, j)
        if s.get("type", "verify") != "verify" or ("adjudicate" in (s.get("lenses") or [])) != adjudicate:
            continue
        res = _result(run, j) if is_done(run, j) else None
        missed = is_failed(run, j) or (isinstance(res, dict) and res.get("status") == "blocked")
        # an adjudicator that finished but only abstained on a claim (e.g. the page refused it) gave no ruling: a miss
        ruled = ({v.get("id") for v in read_jsonl(run / "verification" / f"{j}.verdicts.jsonl")
                  if isinstance(v, dict) and v.get("verdict") in SEVERITY} if adjudicate and res is not None else None)
        for c in s.get("claims") or []:
            if missed or (ruled is not None and c not in ruled):
                if not (missed and j in prior):
                    misses[c] = misses.get(c, 0) + 1
            else:
                seen.add(c)
    return seen, misses


def adjudication_over(run):
    """Claims whose adjudication gave up: two adjudicator jobs for them failed, ended blocked or abstained, and
    verify-batches never batches them again. Their dispute is over; the lenses' verdict stands."""
    return {c for c, n in verify_history(run, True)[1].items() if n >= 2}


OFFICIAL_API_HOSTS = ("api.stlouisfed.org",)  # official statistics outside .gov (FRED); fetch.py KEYED names it too


def official_host(url):
    """The row's URL is a government host (.gov, .gov.pr, .pr.gov) or an official statistics API: route and
    reliability are agent-written, the host is not."""
    try:
        host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return False
    return host.endswith((".gov", ".gov.pr", ".pr.gov")) or host in OFFICIAL_API_HOSTS


def verify_batches(run, extra=(), adjudicate=False, size=VERIFY_SIZE):
    """Create verify jobs for load-bearing rows no verifier has had: every row behind a mandatory item, every row a
    number is built on or a red-team check found (built_on), plus `extra` (numbers planned for the answer). Batches interleave items, so no verifier sees one item's whole
    story (when only one item has new rows, a batch holds only that item). adjudicate: rows verified unsupported
    or contradicted that no adjudicator has seen yet. Claims of a verify job that failed, or that ended blocked, are
    batched again once: after a second such job they stay unverified, so a claim no verifier can check never loops."""
    run = run_dir(run)
    tier = plan_params(run)["tier"]
    led = {}
    if (run / "ledger.csv").exists():
        with (run / "ledger.csv").open(encoding="utf-8") as f:
            led = {r["id"]: r for r in csv.DictReader(f)}
    try:
        cov = json.loads((run / "coverage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cov = []
    seen, misses = verify_history(run, adjudicate)
    seen |= {c for c, n in misses.items() if n >= 2}

    def wanted(rid):
        r = led.get(rid)
        if not r or rid in seen or r.get("type") == "INFERENCE" or r.get("quote_ok") == "False":
            return False
        if is_internal(r.get("url")):
            return False  # internal rows never reach a web verifier: only intake.py check verifies them
        return r.get("verification") in ("unsupported", "contradicted") if adjudicate else True

    # coverage lists a refuted row under `contradicted`, not `rows` (it supports nothing): it is still load-bearing
    queues = [list(c.get("rows") or []) + list(c.get("contradicted") or []) for c in cov if c.get("mandatory")]
    queues.append(list(extra) + built_on(run, led))
    picked = []
    while any(queues):
        for q in queues:
            while q:
                rid = q.pop(0)
                if rid not in picked and wanted(rid):
                    picked.append(rid)
                    break
    made, size = [], max(1, size)
    lenses = LENSES.get(tier, LENSES["deep"])

    def api_row(rid):  # an official API's own data: its origin is the publisher, and the origin lens never found otherwise
        r = led.get(rid) or {}
        return r.get("route") == "api" and r.get("reliability") == "A" and official_host(r.get("url"))

    groups = [(picked, ["adjudicate"])] if adjudicate else [
        ([r for r in picked if not api_row(r)], lenses), ([r for r in picked if api_row(r)], [l for l in lenses if l != "origin"])]
    for rows, lens in groups:
        for i in range(0, len(rows), size):
            batch = rows[i:i + size]
            if adjudicate:
                for m in ADJUDICATORS.get(tier, [None]):
                    made.append(new_job(run, "verify", {"claims": batch, "lenses": lens, **({"model": m} if m else {})}))
            else:
                made.append(new_job(run, "verify", {"claims": batch, "lenses": lens}))
    return made


def nothing_to_verify(run, ids, adjudicate=False):
    """What verify-batches prints when it made no job, so the step leaves a trace."""
    if adjudicate:
        return "0 new adjudicator jobs: no refuted load-bearing row awaits one"
    if not ids:
        return "0 new verify jobs: every load-bearing row already has a verifier"
    ids = list(dict.fromkeys(ids))
    have = sum(i in verify_history(run_dir(run))[0] for i in ids)
    if have == len(ids):
        return f"0 new verify jobs: all {len(ids)} IDs already verified"
    return (f"0 new verify jobs: {have} of {len(ids)} IDs already verified; the others are not verifiable rows "
            "(unknown, INFERENCE, quote not ok, internal, or left after two failed verify jobs)")


def summary(run):
    """Counts of this run's jobs by state and type. A deep carry's prior jobs are not counted: `prior` says how many
    there are (that key only in a deep carry)."""
    out, skip = {"total": 0, "done": 0, "failed": 0, "pending": 0, "by_type": {}}, prior_jobs(run)
    if skip:
        out["prior"] = len(skip & set(all_ids(run)))
    for j in all_ids(run):
        if j in skip:
            continue
        t = json.loads((_dir(run) / f"{j}.json").read_text(encoding="utf-8"))["type"]
        s = "done" if is_done(run, j) else "failed" if is_failed(run, j) else "pending"
        out["total"] += 1
        out[s] += 1
        out["by_type"].setdefault(t, {"done": 0, "failed": 0, "pending": 0})[s] += 1
    return out


def owner():
    """Who is conducting: the Claude Code process (pid and start time). BIZR_OWNER overrides it (tests)."""
    if os.environ.get("BIZR_OWNER"):
        return {"owner": os.environ["BIZR_OWNER"], "pid": None, "start": None}
    p = claude_process()
    if p and p[1]:
        return {"owner": f"claude:{p[0]}:{p[1]}", "pid": p[0], "start": p[1]}
    return {"owner": f"host:{socket.gethostname()}", "pid": None, "start": None}


def _alive(lk):
    """A lock's owner still runs. A wave can take hours, so a live process never goes stale by age."""
    if lk.get("pid"):
        return process_start(lk["pid"]) == lk.get("start")
    hb = parse_iso(lk.get("heartbeat"))
    return hb is not None and (datetime.now(timezone.utc) - hb).total_seconds() < LOCK_STALE_S


def _read_lock(run):
    try:
        lk = json.loads((run_dir(run) / ".lock").read_text())
    except (OSError, ValueError):
        return None
    return lk if isinstance(lk, dict) else None


def lock(run):
    """Take or renew RUN/.lock. 'held' means another live conductor owns the run."""
    run = run_dir(run)
    with run_mutex(run):  # two sessions resumed at the same moment must not both take over
        me, cur, now = owner(), _read_lock(run), now_iso()
        if cur and cur.get("owner") != me["owner"]:
            if _alive(cur):
                return {"status": "held", "owner": cur["owner"], "heartbeat": cur.get("heartbeat")}
            log_event(run, "lock", f"took over a stale lock from {cur.get('owner')} (last heartbeat {cur.get('heartbeat')})")
            status = "took_over"
        else:
            status = "renewed" if cur else "acquired"
        acquired = cur.get("acquired", now) if status == "renewed" else now
        (run / ".lock").write_text(json.dumps({**me, "acquired": acquired, "heartbeat": now}, indent=2))
        if not owner_paused(run):  # a wave boundary never clears the owner's pause; usage.py resume does
            set_active(run)
        return {"status": status, "owner": me["owner"]}


def unlock(run):
    """Release the lock and research/.active.json at the end of a run (only the owner can)."""
    run = run_dir(run)
    with run_mutex(run):
        cur = _read_lock(run)
        if cur and cur.get("owner") != owner()["owner"]:
            return {"status": "held", "owner": cur["owner"]}
        (run / ".lock").unlink(missing_ok=True)
        try:
            if json.loads(active_path(run).read_text()).get("run") == str(run.resolve()):
                active_path(run).unlink()
        except (OSError, ValueError, AttributeError):
            pass
    clean_captures(run)
    return {"status": "released"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("run")
    n.add_argument("type", choices=sorted(LETTERS))
    n.add_argument("spec", help="JSON string, @path/to/spec.json, or @path/to/specs.jsonl (one spec per line)")
    for name in ("pending", "summary", "lock", "unlock", "launchable"):
        sub.add_parser(name).add_argument("run")
    t = sub.add_parser("template")
    t.add_argument("run")
    t.add_argument("name")
    t.add_argument("body", help="JSON string, or @path/to/body.json (every field except name and version)")
    ad = sub.add_parser("admit")
    ad.add_argument("run")
    ad.add_argument("fid", help="the gap-finder job, e.g. f02")
    ad.add_argument("--accept", required=True, help="all, none, or proposal numbers like 1,3,4")
    vb = sub.add_parser("verify-batches")
    vb.add_argument("run")
    vb.add_argument("--ids", nargs="*", default=[], help="more load-bearing IDs: numbers planned for the answer")
    vb.add_argument("--adjudicate", action="store_true", help="adjudicate refuted load-bearing rows instead")
    vb.add_argument("--size", type=int, default=VERIFY_SIZE)
    v = sub.add_parser("validate")
    v.add_argument("run")
    v.add_argument("ids", nargs="*", help="default: every pending job that has a result file")
    a = ap.parse_args(argv)
    if a.cmd in ("new", "template"):
        raw = a.spec if a.cmd == "new" else a.body
        many = a.cmd == "new" and raw.startswith("@") and raw.endswith(".jsonl")  # one spec per line
        try:
            text = Path(raw[1:]).read_text(encoding="utf-8") if raw.startswith("@") else raw
            objs = [json.loads(line) for line in text.split("\n") if line.strip()] if many else [json.loads(text)]
        except (OSError, ValueError) as e:  # an unreadable file, or JSON that does not parse
            print(f"error: the spec is not valid JSON or cannot be read ({e}); write it to a file and pass @<file>",
                  file=sys.stderr)
            sys.exit(2)
        if not objs or not all(isinstance(o, dict) for o in objs):
            print("error: each spec must be a JSON object (one per line in a .jsonl file)", file=sys.stderr)
            sys.exit(2)
        missing = [o["template"] for o in objs if a.cmd == "new" and o.get("template")
                   and (template(a.run, o["template"]) or {}).get("type") != a.type]
        if missing:  # checked before any job exists, so a rerun of the file never duplicates the lines before it
            print(f"error: no {a.type} template named {missing[0]!r}: create it with jobs.py template", file=sys.stderr)
            sys.exit(2)
        try:
            if a.cmd == "new":
                for o in objs:
                    print(new_job(a.run, a.type, o))
            else:
                print(json.dumps(set_template(a.run, a.name, objs[0])))
        except ValueError as e:
            sys.exit(f"error: {e}")
    elif a.cmd == "pending":
        print("\n".join(pending(a.run)))
    elif a.cmd == "summary":
        print(json.dumps(summary(a.run), indent=2))
    elif a.cmd == "admit":
        try:
            acc = "all" if a.accept == "all" else set() if a.accept == "none" else {int(x) for x in a.accept.split(",")}
            print(json.dumps(admit(a.run, a.fid, acc), indent=2))
        except (ValueError, OSError) as e:
            sys.exit(f"error: {e}")
    elif a.cmd == "verify-batches":
        print("\n".join(verify_batches(a.run, a.ids, a.adjudicate, a.size)) or nothing_to_verify(a.run, a.ids, a.adjudicate))
    elif a.cmd == "launchable":
        print(json.dumps(launchable(a.run), indent=2))
    elif a.cmd in ("lock", "unlock"):
        res = (lock if a.cmd == "lock" else unlock)(a.run)
        print(json.dumps(res, indent=2))
        sys.exit(1 if res["status"] == "held" else 0)
    elif a.cmd == "validate":
        ids = a.ids or [j for j in pending(a.run) if (_dir(a.run) / f"{j}.result.json").exists()]
        results = {j: validate(a.run, j)[1] for j in ids}
        print(json.dumps(results, indent=2))
        sys.exit(0 if all(v == "done" for v in results.values()) else 1)


if __name__ == "__main__":
    main()
