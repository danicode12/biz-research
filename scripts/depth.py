"""The depth stage's file checks and status (blueprint v4 R1-R2). It never launches anything: the conductor creates
the jobs it prints (references/engine.md §4.1b) and the existing wave loop runs them.

  depth.py status RUN                   recompute selection, flags, gate, swap, hits and quorums; print the state
  depth.py specs RUN <step> [--out F]   write one recipe step's job specs (JSONL), refused until the step is ready
  depth.py packs RUN                    write the named packs to depth/packs/
  depth.py check RUN <card>             a card's problems, and the slot rule for the slot card
  depth.py redteam-inventory RUN <job>  the row IDs a depth red team owes measured entries (IDs only, no text)
  depth.py memo RUN <memo.md>           the memo problems the grader must fail (exit 1 when any)
  depth.py preflight RUN --typed ...    refuse to start or resume a depth run that cannot run safely (exit 1)
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import depth_cards
import depth_gate
import depth_io as dio
import depth_memo
import depth_rank
import jobs
from common import SKILL_DIR, flags, is_internal, log_event, log_since_carry, own_specs, plan_flags, run_dir, write_atomic

BUDGET = {"searches": 15, "fetched": 15}  # jobs.new_job zeroes Firecrawl and adds its hint under **Firecrawl:** off
SMALL = {"searches": 10, "fetched": 10}
PACK_ALL, PACK_PUBLIC, PACK_LOCAL = "depth/packs/all-usable.jsonl", "depth/packs/public.jsonl", "depth/packs/local.jsonl"
TERMINAL = ("complete", "blocked", "not_found", "failed")
GROUP_Q = {
    "a": ("Discriminating check for card {cid}: {check}. Also measure the control metric for its control ({control}) "
          "on the same metric the card's own argument uses."),
    "b": ("Absence sweep for card {cid} ({decision}): find every funded direct competitor, and every incumbent or "
          "model-vendor product, launch or roadmap page that does this. Search every family in your spec's families "
          "and log every query. Put every player you find in sweep.found_names, competitor or not."),
    "c": ("Demand, buyer universe and price for card {cid} ({decision}): solution-spend signals (spend on incumbent "
          "tools or services, RFPs naming the category, paid pilots or waitlists of a comparable product), behavioural "
          "signals, the buyer universe counted bottom-up, and prices."),
    "d": ("Fundraising for card {cid} ({decision}): funds that led a round at this stage in an adjacent (not direct) "
          "category in the last 18 months (Crunchbase News, SEC Form D, press), and the next-round bar for similar "
          "round sizes."),
    "e": ("Channel access and payment terms for card {cid} ({decision}): records that a non-incumbent won such work "
          "in the last 24 months, and the buyers' payment terms."),
}
SWEEP2_Q = ("Second absence sweep for card {cid} ({decision}), by a different agent than the first: find every funded "
            "direct competitor and every incumbent or model-vendor product, launch or roadmap page. Search every family "
            "in your spec's families, including each one in must_include (the first sweep logged none there), and log "
            "every query. Put every player you find in sweep.found_names.")
DIRECTION_LINE = re.compile(r"^\s*-\s*([a-z-]+):\s*(.+?)\s*$", re.M)
OFF_LINE = re.compile(r"\*\*Depth off:\*\*[ \t]*([^\n]+)", re.I)
OFFABLE = ("inherited", "deepen", "rederive")  # the §6.3 fix cap may remove these steps, and any thesis direction


def _collect(key, question, **extra):
    return {"question": question, "key": key, "items": [], "budget": dict(BUDGET), **extra}


def _latest_analysis(run):
    files = sorted((run_dir(run) / "analysis").glob("a*.md"), key=lambda p: (len(p.stem), p.stem))
    return f"analysis/{files[-1].name}" if files else None


def _xlsx(run, keys):
    a = keys.get("analyze")
    return bool(dio.spec(run, a).get("xlsx")) if a else False


def direction_hints(run):
    """PLAN.md's '## Depth directions' lines ('- else: residential and drywood instead'), by direction."""
    try:
        text = (run_dir(run) / "PLAN.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    return dict(DIRECTION_LINE.findall(dio.section(text, "depth directions") or ""))


def removed(run):
    """PLAN.md's `**Depth off:** deepen, anomaly` line: the steps (OFFABLE) and thesis directions a §6.3 fix removed."""
    try:
        m = OFF_LINE.search((run_dir(run) / "PLAN.md").read_text(encoding="utf-8"))
    except OSError:
        m = None
    names = {x.strip().lower() for x in re.split(r"[,;·]", m.group(1))} if m else set()
    return {x for x in names if x in OFFABLE or x in dio.run_directions(run)}


def plan_controls(run):
    """A hash of the PLAN.md lines the depth stage reads live, outside plan.json's flags: `**Depth off:**` and
    `**Discovery bars:**`. status.py logs it with an approval that has plan flags; edited_flags compares it, so an edit
    after the approval is refused like a flag's. `## Depth directions` is left out: engine.md §4.1b has the conductor
    write the owner's hints there after the approval (before `theses`), and they only steer the theses."""
    try:
        text = (run_dir(run) / "PLAN.md").read_text(encoding="utf-8")
    except OSError:
        text = ""
    off, bars = OFF_LINE.search(text), depth_rank.BAR_LINE.search(text)
    parts = [off.group(0).strip() if off else None, bars.group(0).strip() if bars else None]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()[:16]


def directions(run):
    """(directions, inherited): five on a decision question, four when an inherited card exists (the defer card then
    carries the contrarian position, §7.5); discovery drops regulated-vertical instead (its playbook is Stage 2)."""
    inherited = bool(dio.prior_ids(run))
    drop = "regulated-vertical" if dio.is_discovery(run) else "contrarian"
    return [d for d in dio.run_directions(run) if not (inherited and d == drop)], inherited


def card_groups(run, card):
    """Screen groups (R1.5): a for every card; b, c, d for discovery cards; e for decision cards. Implied: a only."""
    if card.get("origin") == "implied":
        return ["a"]
    return ["a"] + (["b", "c", "d"] if dio.is_discovery(run) else []) + (["e"] if dio.is_decision(run) else [])


def _screen(cid, card, g):
    ctl = card.get("control")
    dc = card.get("discriminating_check") if isinstance(card.get("discriminating_check"), dict) else {}
    q = GROUP_Q[g].format(cid=cid, decision=card.get("decision") or "",
                          check=dc.get("check") or f"the claim its decision rests on: {card.get('decision') or ''}",
                          control=ctl.get("name") if isinstance(ctl, dict) else str(ctl or "none-findable"))
    extra = {"card": cid, "group": g}
    if g == "b":
        extra.update(sweep=True, families=list(dio.SWEEP_FAMILIES))
    return _collect(f"screen:{cid}:{g}", q, **extra)


def s_extract(run, keys):
    return [{"mode": "extract", "key": "depth:extract", "xlsx": False}] if dio.class_n_items(run) else []


def s_local(run, keys):
    if dio.key_state(run, "depth:extract", keys) != "complete":
        return []
    out = []
    for u in dio.load_dict(dio.ddir(run) / "extract.json").get("urls") or []:
        if isinstance(u, dict) and isinstance(u.get("url"), str):
            h = hashlib.sha1(u["url"].encode("utf-8")).hexdigest()[:10]
            out.append(_collect(f"local:{h}", f"Capture what this source says that the owner's notes cite it for: "
                                f"{u['url']} ({u.get('why') or 'cited in the notes'})", url=u["url"]))
    return out


def s_reconcile(run, keys):
    return [{"mode": "reconcile", "key": "analyze:reconcile", "pack": PACK_LOCAL, "xlsx": False}]


def s_consensus(run, keys):
    return [{"mode": "consensus", "key": "depth:consensus", "pack": PACK_ALL}]


def s_inherited(run, keys):
    return [{"mode": "inherited", "key": "depth:inherited", "pack": PACK_ALL}] if dio.prior_ids(run) else []


def s_theses(run, keys):
    ds, inherited = directions(run)
    hints, off = direction_hints(run), removed(run)
    return [{"mode": "thesis", "direction": d, "key": f"depth:thesis:{d}",
             "pack": PACK_PUBLIC if d == "folder-blind" else PACK_ALL,
             "contrarian": d == "contrarian" or (inherited and d == "defer"), "hint": hints.get(d, "")}
            for d in ds if d not in off]


def s_screens(run, keys):
    return [_screen(cid, c, g) for cid, c in sorted(dio.live_cards(run, keys).items())
            if c.get("origin") != "implied" for g in card_groups(run, c)]


def _sweep2(run, cid, card, keys):
    """The card's second sweep: every family, must_include the ones its first sweep (screen b) logged none in."""
    j = keys.get(f"screen:{cid}:b")
    rec = depth_rank.sweep_record(run, j, []) if j else None
    logged = set(rec["families"]) if rec else set()
    return _collect(f"sweep2:{cid}", SWEEP2_Q.format(cid=cid, decision=card.get("decision") or ""), card=cid,
                    group="sweep2", sweep=True, families=list(dio.SWEEP_FAMILIES),
                    must_include=[f for f in dio.SWEEP_FAMILIES if f not in logged])


def s_sweep2(run, keys):
    if not dio.is_discovery(run):
        return []
    return [_sweep2(run, cid, c, keys) for cid, c in sorted(dio.live_cards(run, keys).items())
            if c.get("origin") != "implied"]


def s_calc(run, keys):
    return [{"mode": "calc", "key": "depth:calc", "xlsx": False}]


def s_rank(run, keys):
    return [{"mode": "depth-rank", "key": f"depth-rank:{n}"} for n in (1, 2, 3)]


def s_deepen(run, keys):
    return [{"mode": "deepen-rows", "key": "deepen:rows", "pack": PACK_ALL, "xlsx": False}]


def s_implied_screens(run, keys):
    return [_screen(cid, c, "a") for cid, c in sorted(dio.live_cards(run, keys).items()) if c.get("origin") == "implied"]


def s_chain(run, keys):
    return [{"mode": "chain", "key": "analyze:depth", "xlsx": False}]


def s_flags(run, keys):
    out = []
    for cid, c in sorted((depth_gate.chain(run, keys).get("cards") or {}).items()):
        for a in c.get("assumptions") or []:
            if isinstance(a, dict) and a.get("load_bearing") is True and a.get("status") == "untested":
                q = f"Test this assumption of card {cid}: {a.get('text')} (it fails if: {a.get('falsifier')})."
                if a.get("regulatory"):
                    q += " Capture the primary legal text: the section that says it and its effective date."
                out.append(_collect(f"flag:{cid}:{a.get('id')}", q, card=cid))
    return out


def s_referees(run, keys):
    """M3 reads the consensus card in place of the chain: gate (b) is judged against the expert default written before
    any delta, never against the chain the deltas came with (depth_gate.m3_on_baseline)."""
    m6 = set(dio.question_types(run)) & {"discovery", "growth", "fundraising", "decision"}
    base = f"depth/cards/{depth_gate.baseline(run, keys)}.json"
    return [{"mode": "referee", "failure_mode": m, "key": f"referee:{m}", "model": dio.MODEL, "budget": dict(SMALL),
             "inputs": [base if m == "M3" else "depth/chain.json", "depth/delta.json", "depth/selection.json"]}
            for m in ["M3", "M4"] + (["M6"] if m6 else [])]


def s_redteam(run, keys):
    return [{"mode": "depth-redteam", "key": "redteam", "model": dio.MODEL, "budget": dict(BUDGET),
             # the brief and plan carry the frozen question: the win condition and failure levels it judges gates by
             "inputs": ["BRIEF.md", "PLAN.md", "depth/chain.json", "depth/delta.json", _latest_analysis(run)]}]


def decision_question(run):
    """What the predict samples are asked: PLAN.md's Frozen question section, else (no such section) BRIEF.md (both
    written before any delta). '' when neither has text. A Frozen question heading with an empty section (a block
    pasted under it that keeps its own `## ` heading) raises ValueError: never a silent fall back to the brief."""
    def read(name):
        try:
            return (run_dir(run) / name).read_text(encoding="utf-8")
        except OSError:
            return ""
    frozen = dio.section(read("PLAN.md"), "frozen question")
    if frozen is not None and not frozen.strip():
        raise ValueError("PLAN.md's Frozen question section is empty (a block under it that keeps its own `## ` "
                         "heading ends the section): put the question's lines directly under `## Frozen question`")
    return (frozen or "").strip() or read("BRIEF.md").strip()


def s_predict(run, keys):
    """The three shared predict samples (gate (d)), once any delta passes condition (a), whatever (b) and (c) say. Each
    gets only the decision question and the consensus card, never a delta's question or wording, and lists the
    implications that would change the decision; predict-match then rules each delta against each list."""
    if not any(dio.credit_origin(d.get("origin")) for d in depth_gate.deltas(run, keys)):
        return []
    q, cons = decision_question(run), depth_gate.baseline(run, keys)
    card = dio.load_dict(dio.ddir(run) / "cards" / f"{cons}.json")  # in the spec: the sample never opens RUN/depth/
    return [{"mode": "predict", "key": f"depth:predict:{n}", "question": q, "consensus_card": card,
             "model": dio.MODEL, "budget": dict(SMALL)} for n in range(1, depth_gate.PREDICTORS + 1)]


def s_predict_match(run, keys):
    """One job ruling every delta past (a) against every complete predict sample (keys depth:predict:<n>, as gate (d)
    reads them)."""
    samples = [keys[f"depth:predict:{n}"] for n in range(1, depth_gate.PREDICTORS + 1)
               if dio.key_state(run, f"depth:predict:{n}", keys) == "complete"]
    pairs = [{"delta": d.get("id"), "sample": j} for d in depth_gate.deltas(run, keys)
             if dio.credit_origin(d.get("origin")) for j in samples]
    return [{"mode": "predict-match", "key": "depth:predict-match", "pairs": pairs}] if pairs else []


def s_rederive(run, keys):
    return [{"mode": "rederive", "key": "depth:rederive", "pack": PACK_ALL, "xlsx": False}]


def s_answer(run, keys):
    return [{"mode": "depth-answer", "key": "analyze:redteam", "delta": keys.get("redteam"), "flags": "all",
             "xlsx": _xlsx(run, keys)}]


def s_retry(run, keys):
    if depth_gate.consumption(run, keys) != "retry-due":
        return []
    return [{"mode": "depth-answer", "key": f"analyze:redteam:retry:{n}", "delta": keys.get("redteam"), "flags": g,
             "xlsx": _xlsx(run, keys)} for n, g in ((1, "referee"), (2, "local"))]


STEPS = {  # step: (job type, spec builder, predecessor steps) in recipe order (engine.md §4.1b)
    "extract": ("analyze", s_extract, ("a01",)),
    "local": ("collect", s_local, ("extract",)),
    "reconcile": ("analyze", s_reconcile, ("a01", "local")),
    "consensus": ("judge", s_consensus, ("reconcile",)),
    "inherited": ("strategist", s_inherited, ("consensus",)),
    "theses": ("strategist", s_theses, ("consensus",)),
    "screens": ("collect", s_screens, ("inherited", "theses")),
    "sweep2": ("collect", s_sweep2, ("screens",)),
    "calc": ("analyze", s_calc, ("sweep2",)),
    "rank": ("judge", s_rank, ("calc",)),
    "deepen": ("analyze", s_deepen, ("rank",)),
    "implied-screens": ("collect", s_implied_screens, ("deepen",)),
    "chain": ("analyze", s_chain, ("implied-screens",)),
    "flags": ("collect", s_flags, ("chain",)),
    "referees": ("redteam", s_referees, ("chain",)),
    "redteam": ("redteam", s_redteam, ("chain",)),
    "predict": ("redteam", s_predict, ("chain",)),  # needs only (a): independent of the referees' (b) and (c)
    "predict-match": ("judge", s_predict_match, ("predict",)),
    "rederive": ("analyze", s_rederive, ("chain",)),
    "answer": ("analyze", s_answer, ("flags", "redteam", "predict-match", "rederive")),
    "retry": ("analyze", s_retry, ("answer",)),
}
BEFORE_QUORUM = ("extract", "local", "reconcile", "consensus")
AFTER_CHAIN = ("flags", "referees", "redteam", "predict", "predict-match", "rederive", "answer", "retry")
NOT_RUN = ("deepen:", "depth:rederive", "depth:calc", "depth:predict:", "referee:")  # §7.1: printed "not run" in the memo


def build_specs(run, step, keys):
    """The step's specs: none for a step PLAN.md's Depth off line removed."""
    return [] if step in removed(run) else STEPS[step][1](run, keys)


def settled(run, step, keys, memo=None):
    """Every job the step makes exists and is done or failed, and so are its predecessors' (a step with no jobs to
    make settles with its predecessors)."""
    memo = {} if memo is None else memo
    if step not in memo:
        if step == "a01":
            memo[step] = dio.key_state(run, "analyze", keys) in TERMINAL
        else:
            memo[step] = all(settled(run, p, keys, memo) for p in STEPS[step][2]) and all(
                dio.key_state(run, s["key"], keys) in TERMINAL for s in build_specs(run, step, keys))
    return memo[step]


def premise_unsent(run, keys=None):
    """The deltas' premise rows that have no supported or partial verdict and that no verify job holds or held: gate
    condition (e) needs a verdict on each, so they go to `jobs.py verify-batches RUN --ids` right after the chain.
    Rows verify-batches never batches are left out, as jobs.verify_batches' wanted() leaves them out: internal rows
    (only intake.py check verifies them), INFERENCE rows, rows whose quote failed, and unusable rows. Gate (e) fails
    on such a row anyway; it never waits for a verdict that cannot come."""
    run = run_dir(run)
    led = dio.ledger(run)
    seen, misses = jobs.verify_history(run)
    seen |= {c for c, n in misses.items() if n >= 2}
    return sorted({r for x in depth_gate.deltas(run, keys) for r in x.get("premise_rows") or []
                   if isinstance(r, str) and r in led and not dio.verified(led, r) and r not in seen
                   and not is_internal(led[r].get("url")) and led[r].get("type") != "INFERENCE"
                   and str(led[r].get("quote_ok")) != "False" and dio.usable(led, r)})


def ready(run, step, keys=None):
    """'' when the step's jobs may be created, else why not (R1: predecessors done or failed, verify waves empty after a
    collect step and after the chain, every delta premise row sent to verification, and the stage not skipped)."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    if step not in STEPS:
        return f"unknown step {step!r}: one of {', '.join(STEPS)}"
    if step not in BEFORE_QUORUM:
        q, why = depth_gate.quorum(run, keys)
        if q == "skipped":
            then = ("the question is void (depth/void.json)" if dio.is_trial(run)
                    else "run the red team as in the baseline (engine.md §4.2)")
            return f"the depth stage was skipped ({why}): {then}"
    memo = {}
    waiting = [p for p in STEPS[step][2] if not settled(run, p, keys, memo)]
    if waiting:
        return f"waiting for {', '.join(waiting)}"
    if step in AFTER_CHAIN and (unsent := premise_unsent(run, keys)):
        return (f"premise rows not sent to verification yet: run jobs.py verify-batches RUN --ids {' '.join(unsent)}, "
                "then their waves until fit says empty")
    if (step in AFTER_CHAIN or any(STEPS.get(p, ("",))[0] == "collect" for p in STEPS[step][2])) and any(
            jobs._spec(run, j).get("type") == "verify" for j in jobs.pending(run)):
        return "verify jobs are pending: run their waves until fit says empty (verify-batches, then --adjudicate)"
    if step in ("answer", "retry") and (checks := sorted(j for k, j in keys.items() if k.startswith("redteam:")
                                                          and dio.job_state(run, j) == "pending")):
        return (f"the red team's evidence checks are pending ({', '.join(checks)}): run their waves and both "
                "verify-batches calls until empty")
    if step == "chain" and not depth_rank.select(run, keys):
        return "no depth/selection.json: the rank is below its quorum or unsettled"
    if step == "predict" and not decision_question(run) and build_specs(run, step, keys):
        return "no decision question for the predict samples: PLAN.md needs its ## Frozen question section"
    return ""


def write_packs(run):
    """depth/packs/all-usable.jsonl, public.jsonl and local.jsonl: one row per line (packs.KEEP fields, no URL)."""
    import packs
    run = run_dir(run)
    led = dio.ledger(run)
    out = {}
    for which, name in (("all", "all-usable"), ("public", "public"), ("local", "local")):
        ids = [i for i in dio.pack_ids(run, which) if i in led]
        text = "".join(json.dumps({k: led[i].get(k) for k in packs.KEEP}, ensure_ascii=False) + "\n" for i in ids)
        p = dio.ddir(run) / "packs" / f"{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        out[name] = len(ids)
    return out


def write_chain_bare(run, keys=None):
    """depth/chain-bare.json: each chain step as a bare statement, for the re-deriver's phase 2."""
    ch = depth_gate.chain(run, keys)
    steps = [(cid, s) for cid, c in sorted((ch.get("cards") or {}).items()) if isinstance(c, dict)
             for s in c.get("chain") or [] if isinstance(s, dict)]
    dio.dump(dio.ddir(run) / "chain-bare.json",
             {"statements": [{"id": f"s{n}", "card": cid, "text": s.get("step")} for n, (cid, s) in enumerate(steps, 1)]})


SKIPPED = "depth stage skipped: {why} (the red team ran as in the baseline)"
NOT_CONSUMED_FIX = ("depth stage not consumed: analyze:redteam failed after its split retry; the memo opens with "
                    f'"{depth_memo.NOT_CONSUMED}"')


RT_SENT_BACK = "sent back: depth red team "


def _redteam_end(run, jid, state):
    """Why a depth red team ended without a result: its routes when blocked, its failure reason when failed."""
    if state == "blocked":
        routes = [r for r in (jobs._result(run, jid) or {}).get("routes") or [] if isinstance(r, str)]
        return "; ".join(routes) or "no route given"
    if state == "failed":
        m = run_dir(run) / "jobs" / f"{jid}.failed"
        return (m.read_text(encoding="utf-8").split("\n", 1) + [""])[1].strip() if m.exists() else "failed"
    return state


def _redteam_state(run, keys):
    """The depth red team's end, read only: None while it has not ended blocked, failed or not_found (or for a
    baseline red team, which has no depth mode), else {"job", "state", "why", "retry": "due" | "spent"}."""
    run = run_dir(run)
    jid = keys.get("redteam")
    if not jid or dio.spec(run, jid).get("mode") != "depth-redteam":
        return None
    state = dio.job_state(run, jid)
    if state not in depth_gate.FAILED:
        return None
    hints = dio.spec(run, jid).get("hints")
    spent = isinstance(hints, list) and any(isinstance(h, str) and h.startswith(RT_SENT_BACK) for h in hints)
    return {"job": jid, "state": state, "why": _redteam_end(run, jid, state), "retry": "spent" if spent else "due"}


def redteam_retry(run, keys):
    """Review I4: the depth red team (key redteam, mode depth-redteam) that ended blocked, failed or not_found is sent
    back exactly once: its spec gains a `sent back:` hint naming why, which changes its hash, so it is pending and the
    next wave relaunches it. Returns _redteam_state with retry "sent back" when this call sent it back, "spent" when
    the retry ran and ended the same way (void_reason, in a trial, and fix_lines, in an owner run, take it from
    there), and None otherwise. Never a silent skip."""
    rt = _redteam_state(run, keys)
    if not rt or rt["retry"] == "spent":
        return rt
    run = run_dir(run)
    spec = jobs._spec(run, rt["job"])
    hints = [h for h in spec.get("hints") or [] if isinstance(h, str)] if isinstance(spec.get("hints"), list) else []
    spec["hints"] = hints + [f"{RT_SENT_BACK}{rt['state']}: {rt['why']}. Read every input in full; if one is still "
                             "missing or refused, end blocked again with its route"]
    write_atomic(run / "jobs" / f"{rt['job']}.json", json.dumps(spec, indent=2, ensure_ascii=False))
    log_event(run, "depth", f"{rt['job']}: the depth red team ended {rt['state']} ({rt['why']}): sent back once")
    return {**rt, "retry": "sent back"}


PREDICT_SENT_BACK = "sent back: predict sample "


def predict_retry(run, keys):
    """Review M6: a predict sample (key depth:predict:<n>) that ended failed, blocked or not_found is sent back exactly
    once, as the depth red team is (redteam_retry): one lost sample would leave gate (d) false for every delta. Its
    spec gains a `sent back:` hint, so it is pending and the next wave relaunches it. Returns the jobs sent back."""
    run = run_dir(run)
    out = []
    for n in range(1, depth_gate.PREDICTORS + 1):
        jid = keys.get(f"depth:predict:{n}")
        state = dio.job_state(run, jid) if jid else None
        if state not in depth_gate.FAILED:
            continue
        spec = jobs._spec(run, jid)
        hints = [h for h in spec.get("hints") or [] if isinstance(h, str)] if isinstance(spec.get("hints"), list) else []
        if any(h.startswith(PREDICT_SENT_BACK) for h in hints):
            continue  # spent: it stays failed and (d) stays false
        why = _redteam_end(run, jid, state)
        spec["hints"] = hints + [f"{PREDICT_SENT_BACK}{state}: {why}. Answer from your spec alone"]
        write_atomic(run / "jobs" / f"{jid}.json", json.dumps(spec, indent=2, ensure_ascii=False))
        log_event(run, "depth", f"{jid}: predict sample ended {state} ({why}): sent back once")
        out.append(jid)
    return out


def _redteam_spent(run, keys):
    rt = _redteam_state(run, keys)
    return rt if rt and rt["retry"] == "spent" else None


def void_reason(run, q, qwhy, cons, keys=None):
    """Why a trial's question is void (blueprint R2, §7.1): a quorum below its bar, or analyze:redteam failed after its
    split retry; '' otherwise and in an owner run."""
    if not dio.is_trial(run):
        return ""
    if q == "skipped":
        return f"stage skipped: {qwhy}"
    if rt := _redteam_spent(run, dio.keyed(run) if keys is None else keys):
        return f"depth red team {rt['state']} after its retry: {rt['why']}"
    return "analyze:redteam failed after its split retry" if cons == "void" else ""


def _void(run, reason):
    p = dio.ddir(run) / "void.json"
    if reason and not p.exists():
        dio.dump(p, {"reason": reason})


def fix_lines(run, keys=None):
    """The depth lines every write job's fix_list holds in an owner run (jobs.new_job adds them under depth v1): a
    stage skipped below a quorum, a stage not consumed. A trial has none: those cases void it."""
    run = run_dir(run)
    if dio.is_trial(run):
        return []
    keys = dio.keyed(run) if keys is None else keys
    q, qwhy = depth_gate.quorum(run, keys)
    if q == "skipped":  # the baseline red team ran: its analyze:redteam is no consumption of the stage
        return [SKIPPED.format(why=qwhy)]
    out = [NOT_CONSUMED_FIX] if depth_gate.consumption(run, keys) == "not-consumed" else []
    if rt := _redteam_spent(run, keys):
        out.append(f"depth red team did not run ({rt['state']} after its retry): {rt['why']}")
    return out


def write_hold(run, keys=None):
    """'' when a write or grade job may launch in a depth run (jobs.launchable holds both otherwise), else why not.
    A void question never writes; a trial whose quorum failed, or whose analyze:redteam failed after its split retry,
    is voided here (depth/void.json), so before any grade. An owner run whose quorum failed writes as the baseline
    does. Otherwise the stage must be settled: consumption neither pending nor retry-due."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    q, qwhy = depth_gate.quorum(run, keys)
    cons = depth_gate.consumption(run, keys)
    _void(run, void_reason(run, q, qwhy, cons, keys))
    if (dio.ddir(run) / "void.json").exists():
        return "the question is void (depth/void.json): no memo is written or graded"
    if q == "skipped":
        return ""
    if cons in depth_memo.UNSETTLED:
        return f"the depth stage is not settled (consumption {cons}): run answer (and retry) until status says consumed"
    return ""


MEMO = "deliverables/memo.md"


def depth_fix(run):
    """R2, §7.1 (conductor ruling): how the memo grade's critical depth failures are routed. Read from this run's done
    grade jobs of the memo (deliverable deliverables/memo.md, the default), in order.
    - unfixable (zero credits, a void or unsettled stage): never a fix round; straight to residue.
    - writing: exactly one fix round. round is true when the latest grade has one and no earlier grade had one;
      after that round they go to residue.
    ship: the latest grade's critical failures are all depth ones and none of them gets a round (ship with residue)."""
    run = run_dir(run)
    grades = []
    for j, s in sorted(own_specs(run, strict=False).items(), key=lambda x: (len(x[0]), x[0])):
        if s.get("type") == "grade" and (s.get("deliverable") or MEMO) == MEMO and jobs.is_done(run, j):
            g = dio.load_dict(run / "verification" / f"{j}.grade.json")
            grades.append([f for f in g.get("failures") or []
                           if isinstance(f, dict) and f.get("severity") == "critical"])
    latest = grades[-1] if grades else []
    deps = [f for f in latest if f.get("item") == "depth"]
    if not deps:
        return {"round": False, "ship": False, "residue": []}
    writing = [f for f in deps if f.get("kind") == "writing"]
    had_round = any(f.get("item") == "depth" and f.get("kind") == "writing" for g in grades[:-1] for f in g)
    rnd = bool(writing) and not had_round
    residue = [f"depth check failed, unfixable (no fix round): {f.get('note')}"
               for f in deps if f.get("kind") != "writing"]
    if had_round:
        residue += [f"depth check failed after its one fix round (writing): {f.get('note')}" for f in writing]
    return {"round": rnd, "ship": not rnd and len(deps) == len(latest), "residue": residue}


def promoted_sweep(run, sw, keys):
    """The promoted card's second sweep (blueprint R2: a promoted card gets its second sweep): the job keyed
    sweep2:<card>, created here when it does not exist yet; None when swap promoted no card, and in a decision run,
    which has no sweeps (s_sweep2): there the promotion stands on the other failure rules alone."""
    cid = sw.get("promoted")
    if not cid or not dio.is_discovery(run):
        return None
    if f"sweep2:{cid}" in keys:
        return keys[f"sweep2:{cid}"]
    card = dio.load_dict(dio.ddir(run) / "cards" / f"{cid}.json")
    return jobs.new_job(run, "collect", _sweep2(run, cid, card, keys))


def specs(run, step, out=None):
    """Write the step's job specs as JSONL and return {"step", "type", "file", "count", "keys"}. The conductor then runs
    `jobs.py new RUN <type> @<file>` (when count > 0); J1 makes a rerun after a resume create nothing twice."""
    run = run_dir(run)
    keys = dio.keyed(run)
    redteam_retry(run, keys)  # a blocked or failed depth red team runs once more before any step after it
    predict_retry(run, keys)  # and a failed predict sample, before predict-match is made without it
    if why := ready(run, step, keys):
        raise ValueError(why)
    if step in ("reconcile", "consensus", "inherited", "theses", "deepen", "rederive"):
        write_packs(run)
    if step == "rederive":
        write_chain_bare(run, keys)
    if step in ("answer", "retry"):  # the depth-answer agent reads these: as fresh as the files they derive from
        dio.dump(dio.ddir(run) / "flags.json", {"flags": depth_gate.build_flags(run, keys)})
        dio.dump(dio.ddir(run) / "gate.json", {"deltas": depth_gate.gate(run, keys=keys)})
    jtype = STEPS[step][0]
    items = build_specs(run, step, keys)
    path = Path(out) if out else run / "jobs" / f"depth-{step}.jsonl"
    path.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in items), encoding="utf-8")
    return {"step": step, "type": jtype, "file": str(path), "count": len(items), "keys": [s["key"] for s in items]}


def status(run, today=None):
    """Recompute and write the derived files (selection once; flags, gate, swap, hits, status every call; reconcile
    'not run' when reconcile failed; void.json in a void trial) and return the state the conductor acts on."""
    run = run_dir(run)
    d = dio.ddir(run)
    keys = dio.keyed(run)
    rt = redteam_retry(run, keys)
    predict_retry(run, keys)
    if dio.key_state(run, "analyze:reconcile", keys) in depth_gate.FAILED:
        dio.dump(d / "reconcile.json", {"status": "not run"})
    sel = depth_rank.select(run, keys, today)  # ValueError on an unreadable selection.json: main prints it
    if depth_gate.chain(run, keys):
        write_chain_bare(run, keys)
    q, qwhy = depth_gate.quorum(run, keys)
    cons = depth_gate.consumption(run, keys)
    sw = depth_gate.swap(run, keys)
    psweep = promoted_sweep(run, sw, keys)
    keys = dio.keyed(run)
    h = depth_gate.hits(run, keys)
    change = depth_gate.recommendation_change(run, keys)
    dio.dump(d / "flags.json", {"flags": depth_gate.build_flags(run, keys)})
    dio.dump(d / "gate.json", {"deltas": depth_gate.gate(run, keys=keys)})
    dio.dump(d / "swap.json", sw)
    dio.dump(d / "hits.json", h)
    _void(run, void_reason(run, q, qwhy, cons, keys))
    todo = [s for s in STEPS if not ready(run, s, keys)
            and any(dio.key_state(run, x["key"], keys) == "absent" for x in build_specs(run, s, keys))]
    out = {"quorum": q, "quorum_why": qwhy, "consumption": cons, "void": (d / "void.json").exists(),
           "selection": {"top": sel.get("top"), "slot": sel.get("slot")} if sel else None, "lead": sw.get("lead"),
           "credited": h["credited"],
           "memo_first_line": None if q == "skipped" else depth_memo.first_line(cons, h["credited"], change),
           "recommendation_change": change,
           "verify_ids": premise_unsent(run, keys),
           "not_run": sorted([k for k, j in keys.items() if k.startswith(NOT_RUN) and dio.job_state(run, j) in depth_gate.FAILED]
                             + (["redteam"] if rt and rt["retry"] == "spent" else [])),
           "redteam_blocked": rt,
           "fix_list": fix_lines(run, keys), "ready": todo, "write_hold": write_hold(run, keys),
           "depth_fix": depth_fix(run), "promoted_sweep": psweep}
    dio.dump(d / "status.json", out)
    return out


def redteam_inventory(run, jid):
    """What check_depth_redteam will hold a depth red team to: its analysis, the row IDs it cites (any citation form),
    those of its answer section, and the measured entries owed. Row IDs only, never the analysis's text: the `used`
    and `quotes` fields still need a read of the analysis."""
    run = run_dir(run)
    if jid not in jobs.all_ids(run) or dio.spec(run, jid).get("mode") != "depth-redteam":
        raise ValueError(f"{jid} is not a depth-redteam job of this run")
    target = depth_cards.redteam_target(run, {**dio.spec(run, jid), "id": jid})
    if not target or not (run / target).is_file():
        raise ValueError(f"{target or 'analysis/a<n>.md'} does not exist: the red team ends blocked")
    return {"job": jid, "analysis": target,
            **depth_cards.redteam_inventory((run / target).read_text(encoding="utf-8", errors="replace"))}


def check_card(run, cid):
    """A card's problems as the validators see them, plus the slot rule when it is the selected slot card."""
    run = run_dir(run)
    card = depth_cards._card(run, cid)
    if card is None:
        return [f"depth/cards/{cid}.json is missing or not a JSON object"]
    led = dio.ledger(run)
    o = str(card.get("origin") or "")
    if o == "consensus":
        why = depth_cards.consensus_problem(run, cid, card, led)
    elif o in ("implied", "decoy"):
        why = depth_cards.thesis_problem(run, cid, card, o, led, blind=o == "implied")
    else:
        spec = dio.spec(run, cid) if cid in jobs.all_ids(run) else {}
        d = (spec.get("direction") or o[len("thesis:"):]) if o.startswith("thesis:") else None
        why = (depth_cards.direction_problem(run, d) if d is not None else "") or depth_cards.thesis_problem(
            run, cid, card, o, led, card.get("direction") if d is not None else None, bool(spec.get("contrarian")))
    out = [why] if why else []
    sel = dio.load_dict(dio.ddir(run) / "selection.json")
    if sel.get("slot") == cid:
        if slot := depth_rank.slot_problem(run, cid, card, dio.consensus(run)[1], led=led):
            out.append(slot)
    return out


# The files each depth mode's agent writes (depth_cards checks them); any other job: its result.json (a sweep block)
AGENT_FILES = {"consensus": "depth/cards/{j}.json", "thesis": "depth/cards/{j}.json", "inherited": "depth/cards/{j}.json",
               "reconcile": "depth/reconcile.json", "extract": "depth/extract.json", "calc": "depth/calc.json",
               "deepen-rows": "depth/deepen-rows.json", "chain": "depth/chain.json, depth/delta.json",
               "rederive": "depth/rederive/{j}.json", "depth-rank": "depth/rank/{j}.json",
               "predict-match": "depth/predict-match/{j}.json", "referee": "depth/referees/{j}.json",
               "predict": "depth/predict/{j}.json", "depth-redteam": "depth/redteam/{j}.json",
               "depth-answer": "depth/answers/{j}.json"}


def suspects(run):
    """The complete jobs of this run whose agent files fail their depth checks now (a file written over a done job's,
    or one a check let through): ["<job> (<files>): <why>"], in job order. What depth.py prints after an error."""
    run = run_dir(run)
    out = []
    for j, s in own_specs(run, strict=False).items():
        if dio.job_state(run, j) != "complete":
            continue
        try:
            why = depth_cards.problem(run, {**s, "id": j}, jobs._result(run, j) or {})
        except Exception as e:  # noqa: BLE001 (a diagnostic: it must never raise)
            why = f"{type(e).__name__}: {e}"
        if why:
            m = s.get("mode")
            files = AGENT_FILES.get(m, "jobs/{j}.result.json") if isinstance(m, str) else "jobs/{j}.result.json"
            out.append(f"{j} ({files.format(j=j)}): {why}")
    return out


def _error(cmd, run, e):
    """Exit 1 with `<cmd> error: <type>: <message>` and the agent files at fault, never a traceback (an agent file
    the checks let through is the likely cause: the conductor fixes the file or reruns its job)."""
    lines = [f"{cmd} error: {type(e).__name__}: {e}"]
    try:
        bad = suspects(run)
    except Exception:  # noqa: BLE001 (the error itself is still printed)
        bad = []
    if bad:
        lines += ["agent files that fail their checks now (fix the file or rerun its job, then run this again):"]
        lines += [f"  {b}" for b in bad]
    sys.exit("\n".join(lines))


TYPED_NEEDED = ("researcher", "verifier", "writer", "grader", "gap-finder", "pilot-reviewer", "estimator", "analyst",
                "red-teamer", "judge", "strategist")


def git_tag():
    """The tag the skill checkout sits exactly on, or ''."""
    try:
        r = subprocess.run(["git", "-C", str(SKILL_DIR), "describe", "--tags", "--exact-match"], capture_output=True,
                           text=True)
    except OSError:  # git is not installed: the checkout's tag cannot be read, so it is on no tag
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


CONTROLS = "Depth off or Discovery bars"  # the lines plan_controls hashes


def edited_flags(run):
    """The plan flags that differ from what the latest approval (after the latest carry line) logged: {flag: (approved,
    now)}. {} before any approval, or when PLAN.md's flag lines still say what the owner approved. The lines the
    stage reads live (plan_controls) count as one entry, CONTROLS, when the approval logged their hash."""
    import status
    entries = [e for e in log_since_carry(run) if e.get("event") == "approval"]
    if not entries:
        return {}
    was, now = status.approved_flags(run), plan_flags(run)
    out = {k: (was.get(k), now.get(k)) for k in sorted(set(was) | set(now)) if was.get(k) != now.get(k)}
    ctl = entries[-1].get("plan_controls")
    if isinstance(ctl, str) and ctl != (cur := plan_controls(run)):
        out[CONTROLS] = (ctl, cur)
    return out


PLAN_LABELS = {"depth": "Depth", "models": "Models", "firecrawl": "Firecrawl", "question_types": "Question types",
               "weekly_windows": "Weekly windows", "materiality": "Materiality"}  # PLAN.md's line for each plan flag


def preflight(run, typed, session_model=None, tag=None):
    """§7.1 preflight, before the lock at §1 step 1 and at §5 step 0: a plan flag edited after the approval (any run);
    then, in a depth run, preflight.py's refusals (a confidential item; a Fable session without opt-in), every role
    typed (an untyped analyst or judge would have web tools), Question types set, Firecrawl off, and the skill checkout
    on the tag STATUS records. [] means go."""
    import preflight as plan_a
    run = run_dir(run)
    out = [f"PLAN.md's {PLAN_LABELS.get(k, k)} line{'s' if k == CONTROLS else ''} changed after the approval (approved "
           f"{was!r}, now {now!r}): ask the owner to approve the plan again (python3 <S>/scripts/status.py log RUN "
           'approval "<what the owner approved>"), or restore the line' for k, (was, now) in edited_flags(run).items()]
    if not dio.depth_on(run):
        return out
    out += list(plan_a.check(run, session_model)["problems"])
    out += [f"agent type biz-research:{r} is not listed: the depth stage never runs it untyped" for r in TYPED_NEEDED
            if r not in typed]
    if not dio.question_types(run):
        out.append("PLAN.md has no Question types line: the bars depend on it")
    if flags(run).get("firecrawl") != "off":
        out.append("PLAN.md needs **Firecrawl:** off: this build never uses Firecrawl")
    if tag and (have := git_tag()) != tag:
        out.append(f"the skill checkout {SKILL_DIR} is at {have or 'an untagged commit'}, not {tag}: restore it with "
                   f"`git -C {SKILL_DIR} checkout {tag}`")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("run")
    sp = sub.add_parser("specs")
    sp.add_argument("run")
    sp.add_argument("step", choices=list(STEPS))
    sp.add_argument("--out")
    sub.add_parser("packs").add_argument("run")
    ri = sub.add_parser("redteam-inventory")
    ri.add_argument("run")
    ri.add_argument("job")
    ck = sub.add_parser("check")
    ck.add_argument("run")
    ck.add_argument("card")
    mm = sub.add_parser("memo")
    mm.add_argument("run")
    mm.add_argument("memo")
    pf = sub.add_parser("preflight")
    pf.add_argument("run")
    pf.add_argument("--typed", nargs="*", default=[], metavar="ROLE")
    pf.add_argument("--session-model", help="this session's model ID (a Fable session stops unless PLAN.md opts in)")
    pf.add_argument("--tag", help="the git tag STATUS records for this build")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        try:
            out = status(a.run)
        except ValueError as e:  # an unreadable selection.json (depth_rank.select) names its file
            sys.exit(f"status error: {e}")
        except Exception as e:  # noqa: BLE001 (Recommendation 3: an error that names the file, never a traceback)
            _error("status", a.run, e)
        print(json.dumps(out, indent=2, ensure_ascii=False))
    elif a.cmd == "specs":
        try:
            out = specs(a.run, a.step, a.out)
        except ValueError as e:
            sys.exit(f"not ready: {e}")
        except Exception as e:  # noqa: BLE001
            _error("specs", a.run, e)
        print(json.dumps(out, indent=2, ensure_ascii=False))
    elif a.cmd == "redteam-inventory":
        try:
            out = redteam_inventory(a.run, a.job)
        except ValueError as e:
            sys.exit(f"redteam-inventory: {e}")
        print(json.dumps(out, indent=2, ensure_ascii=False))
    elif a.cmd == "packs":
        try:
            out = write_packs(a.run)
        except Exception as e:  # noqa: BLE001
            _error("packs", a.run, e)
        print(json.dumps(out, indent=2, ensure_ascii=False))
    elif a.cmd == "check":
        try:
            probs = check_card(a.run, a.card)
        except Exception as e:  # noqa: BLE001
            _error("check", a.run, e)
        print(json.dumps({"card": a.card, "problems": probs}, indent=2, ensure_ascii=False))
        sys.exit(1 if probs else 0)
    elif a.cmd == "memo":
        memo = Path(a.memo)
        if not memo.is_absolute() and not memo.is_file() and (run_dir(a.run) / memo).is_file():
            memo = run_dir(a.run) / memo  # RUN/deliverables/memo.md, or deliverables/memo.md inside the run
        if not memo.is_file():
            sys.exit(f"memo not found: {a.memo}")
        try:
            probs = depth_memo.memo_problems(a.run, memo)
        except Exception as e:  # noqa: BLE001
            _error("memo", a.run, e)
        print(json.dumps({"problems": probs}, indent=2, ensure_ascii=False))
        sys.exit(1 if probs else 0)
    elif a.cmd == "preflight":
        try:
            probs = preflight(a.run, a.typed, a.session_model, a.tag)
        except Exception as e:  # noqa: BLE001
            _error("preflight", a.run, e)
        print(json.dumps({"go": not probs, "problems": probs}, indent=2, ensure_ascii=False))
        sys.exit(1 if probs else 0)


if __name__ == "__main__":
    main()
