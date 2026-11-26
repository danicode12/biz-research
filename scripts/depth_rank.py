"""Placement (blueprint v4 §3, R1.8-R1.9). Each bar is read from the rank judges' verdicts under code rules (a judge's
pass is necessary, never sufficient; B2 is computed from the sweeps alone). Tiers are lexicographic: the first group
of bars decides before the second is counted. B0 (a card whose argument certifies its own control) and a decision
card's `none-findable` control each drop a card one tier. The selection picks the top card and the reserved slot."""
import re
import statistics
from datetime import date

import depth_io as dio
import jobs
from common import run_dir

BARS = {  # question type: (first group, second group)
    "discovery": (("B1", "B2", "B3", "B4"), ("B5", "B6")),
    "demand": (("B4",), ()),
    "fundraising": (("B5", "B6"), ()),
    "decision": (("D1", "D2", "D3", "D4"), ("Q1", "Q2")),
    "market": (("Q1", "D4"), ()),
    "growth": (("Q1", "D4", "B4"), ()),
}
CALC_BARS = ("B3", "B6", "D1", "D3", "D4", "Q1")  # passes only on a usable calc row
NA_BARS = ("Q2",)  # applies only to cards that claim the commercial market
CODE_BARS = ("B2",)  # computed from the two sweeps, never from a judge's word
DEFAULT_N, DEFAULT_X = 3, 10  # [J] frozen before the trial (playbooks/discovery.md); PLAN.md may only tighten them
STRONG_RUNGS = ("solution-spend", "behavioural")
LEGAL_SUFFIXES = {"inc", "llc", "ltd", "corp", "co", "sa", "gmbh"}
BAR_LINE = re.compile(r"\*\*Discovery bars:\*\*\s*N\s*(\d+)\D+X\s*(\d+(?:\.\d+)?)\s*%", re.I)


def groups(qtypes):
    """(first, second) over the run's question types: a bar in any type's first group is in the first group."""
    first, second = [], []
    for q in qtypes:
        f, s = BARS.get(q, ((), ()))
        first += [b for b in f if b not in first]
        second += [b for b in s if b not in second]
    return tuple(first), tuple(b for b in second if b not in first)


def frozen_n_x(run):
    """N (most funded direct competitors for B2) and X (B3's share of the buyer universe, %), tightened by PLAN.md's
    **Discovery bars:** line, never loosened."""
    try:
        m = BAR_LINE.search((run_dir(run) / "PLAN.md").read_text(encoding="utf-8"))
    except OSError:
        m = None
    if not m:
        return DEFAULT_N, DEFAULT_X
    return min(DEFAULT_N, int(m.group(1))), min(DEFAULT_X, float(m.group(2)))


def name_key(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def name_tokens(s):
    """A name's tokens for the recall control: lowercased, punctuation stripped, legal suffixes dropped."""
    return {t for t in name_key(s).split() if t not in LEGAL_SUFFIXES}


def months_ago(as_of, today):
    m = re.match(r"^(\d{4})-(\d{2})", str(as_of or ""))
    return (today.year * 12 + today.month) - (int(m.group(1)) * 12 + int(m.group(2))) if m else None


def b1_pass(v, led, today):
    """B1: the capability dated within 12 months, and its performance at the card's threshold, both by non-vendor
    rows (a vendor or self-reported figure is a CLAIM)."""
    d, p = v.get("date_row"), v.get("perf_row")
    if not (dio.usable(led, d) and dio.usable(led, p)):
        return False
    if any(led[r].get("type") == "CLAIM" for r in (d, p)):
        return False
    return within(led, d, today, 12)


def within(led, rid, today, months):
    """The row is dated (as_of YYYY-MM) no more than `months` months before today."""
    ago = months_ago((led.get(rid) or {}).get("as_of"), today)
    return ago is not None and 0 <= ago <= months


def d2_pass(v, led, today):
    """D2: channel access, from a row showing that a non-incumbent won such work in the last 24 months."""
    w = v.get("win_row")
    return dio.usable(led, w) and within(led, w, today, 24)


def b4_pass(v, led):
    """B4: one solution-spend signal plus one more at the behavioural rung or above, at least the control's. Job
    posts and search trends are pain proxies and never count."""
    sig = [s for s in v.get("signals") or [] if isinstance(s, dict) and dio.usable(led, s.get("row"))]
    spend = [s for s in sig if s.get("rung") == "solution-spend"]
    strong = {s["row"] for s in sig if s.get("rung") in STRONG_RUNGS}
    return bool(spend) and len(strong) >= 2 and v.get("vs_control") is True


def b5_pass(v, led, today):
    """B5: at least 3 distinct funds that led a round at this stage in an adjacent category in the last 18 months,
    each with "led": true on a usable row that dates the round."""
    funds = {name_key(f.get("fund")) for f in v.get("funds") or []
             if isinstance(f, dict) and name_key(f.get("fund")) and f.get("led") is True
             and dio.usable(led, f.get("row")) and within(led, f.get("row"), today, 18)}
    return len(funds) >= 3


def bar_pass(bar, v, led, today):
    """One judge's verdict v on one bar, under the code rules."""
    if not isinstance(v, dict):
        return False
    good = [r for r in v.get("rows") or [] if dio.usable(led, r)] if isinstance(v.get("rows"), list) else []
    has_calc = any(r.startswith("calc-") for r in good)
    if v.get("na") is True:  # N/A only with a bridge calc (blueprint §3)
        return bar in NA_BARS and dio.filled(v.get("why")) and has_calc
    if v.get("pass") is not True:
        return False
    if bar in CALC_BARS and not has_calc:
        return False
    if bar == "B1":
        return b1_pass(v, led, today)
    if bar == "B4":
        return b4_pass(v, led)
    if bar == "B5":
        return b5_pass(v, led, today)
    if bar == "D2":
        return d2_pass(v, led, today)
    return bool(good)


def logged_queries(run, jid):
    """The queries searchlog/<job>.tsv logged with tool websearch or api (Firecrawl is off in depth runs)."""
    try:
        lines = (run_dir(run) / "searchlog" / f"{jid}.tsv").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()
    return {c[2].strip() for c in (line.split("\t") for line in lines)
            if len(c) >= 3 and c[0].strip().lower() in ("websearch", "api")}


def required_names(card, cons):
    """The recall control: the consensus card's named players and the card's control."""
    names = [p for p in cons.get("players") or [] if isinstance(p, str)]
    ctl = card.get("control")
    if isinstance(ctl, dict) and isinstance(ctl.get("name"), str):
        names.append(ctl["name"])
    return [n for n in names if name_tokens(n)]


def sweep_record(run, jid, required):
    """For a complete sweep job: the families it logged (a family counts only when one of its queries is in the
    search log), whether it found every required name, and its competitors. None otherwise. A required name is found
    when all its tokens are among one found name's; with no required name, recall fails (no vacuous absence)."""
    if dio.job_state(run, jid) != "complete":
        return None
    sw = (jobs._result(run_dir(run), jid) or {}).get("sweep")
    if not isinstance(sw, dict) or not isinstance(sw.get("families"), dict):
        return None
    logged = logged_queries(run, jid)
    families = sorted(f for f, qs in sw["families"].items() if f in dio.SWEEP_FAMILIES and isinstance(qs, list)
                      and any(isinstance(q, str) and q.strip() in logged for q in qs))
    found = [name_tokens(n) for n in sw.get("found_names") or [] if isinstance(n, str)]
    req = [name_tokens(r) for r in required]
    recall = bool(req) and all(r and any(r <= f for f in found) for r in req)
    comps = sorted({name_key(c.get("name")) for c in sw.get("competitors") or []
                    if isinstance(c, dict) and name_key(c.get("name"))})
    return {"families": families, "recall": recall, "competitors": comps}


def b2(run, cid, card, cons, keys=None):
    """B2 from the card's two sweeps (screen b and sweep2): pass on at most N funded direct competitors in their union,
    or on a verified absence: none found, each sweep logged at least 4 of the 6 families and passed the recall control
    (else its absence is void). A missing, unfinished or empty sweep fails the bar."""
    keys = dio.keyed(run) if keys is None else keys
    n, _ = frozen_n_x(run)
    req = required_names(card, cons)
    recs = [sweep_record(run, keys[k], req) if k in keys else None for k in (f"screen:{cid}:b", f"sweep2:{cid}")]
    if any(r is None for r in recs):
        return {"pass": False, "why": "a sweep is missing, not complete, or has no sweep block"}
    comps = set(recs[0]["competitors"]) | set(recs[1]["competitors"])
    if comps:
        return {"pass": len(comps) <= n, "basis": "count", "count": len(comps), "n": n}
    ok = all(len(r["families"]) >= 4 and r["recall"] for r in recs)
    return {"pass": ok, "basis": "absence", "families": [r["families"] for r in recs],
            "recall": [r["recall"] for r in recs], "why": "" if ok else "absence void: under 4 families, or a recall miss"}


def bars_of(placement):
    b = placement.get("bars") if isinstance(placement, dict) else None
    return b if isinstance(b, dict) else {}


def b0_flag(placement, led):
    v = bars_of(placement).get("B0")
    return (isinstance(v, dict) and v.get("certifies_control") is True
            and any(dio.usable(led, r) for r in v.get("rows") or []))


def penalty(run, card, b0):
    return int(b0) + int(dio.is_decision(run) and card.get("control") == "none-findable")


def placement_score(run, cid, card, cons, placement, led, today=None, keys=None):
    """[first-group passes - penalty, second-group passes] for one judge's placement of one card."""
    today = today or date.today()
    first, second = groups(dio.question_types(run))
    bars = bars_of(placement)
    ok = {b: b2(run, cid, card, cons, keys)["pass"] if b in CODE_BARS else bar_pass(b, bars.get(b), led, today)
          for b in first + second}
    return [sum(ok[b] for b in first) - penalty(run, card, b0_flag(placement, led)), sum(ok[b] for b in second)]


def rank_files(run, keys=None):
    """{rank job ID: {card: placement}} of the complete depth-rank jobs."""
    keys = dio.keyed(run) if keys is None else keys
    out = {}
    for _, j in sorted(dio.complete_keys(run, "depth-rank:", keys).items()):
        f = dio.load_dict(dio.ddir(run) / "rank" / f"{j}.json")
        out[j] = {p["card"]: p for p in f.get("placements") or [] if isinstance(p, dict) and isinstance(p.get("card"), str)}
    return out


def majority(votes):
    return bool(votes) and sum(votes) * 2 > len(votes)


def scores(run, cards=None, keys=None, today=None):
    """{card: {"bars", "first", "second", "penalty", "score", "order"}} over the complete rank judges: a bar passes when
    most judges' verdicts pass under the code rules; order is the median of their orders. Implied cards are not placed
    (they come after the rank)."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    cards = dio.live_cards(run, keys) if cards is None else cards
    today = today or date.today()
    led = dio.ledger(run)
    first, second = groups(dio.question_types(run))
    _, cons = dio.consensus(run, cards)
    judges = rank_files(run, keys)
    out = {}
    for cid, card in cards.items():
        if card.get("origin") == "implied":
            continue
        pl = [j[cid] for j in judges.values() if cid in j]
        bars = {b: b2(run, cid, card, cons, keys)["pass"] if b in CODE_BARS
                else majority([bar_pass(b, bars_of(p).get(b), led, today) for p in pl]) for b in first + second}
        b0 = majority([b0_flag(p, led) for p in pl])
        pen = penalty(run, card, b0)
        f, s = sum(bars[b] for b in first), sum(bars[b] for b in second)
        orders = [p["order"] for p in pl if type(p.get("order")) is int]
        out[cid] = {"bars": bars, "first": f, "second": s, "penalty": pen, "score": [f - pen, s],
                    "order": statistics.median(orders) if orders else 99}
    return out


def ordered(sc):
    return sorted(sc, key=lambda c: (-sc[c]["score"][0], -sc[c]["score"][1], sc[c]["order"], c))


def slot_problem(run, cid, card, cons, keys=None, led=None):
    """'' when the card may take the reserved slot (R1.9): most rank judges found one of its attack claims holding on a
    row of its own screens; a defer or do-nothing card also has a mechanism step on a row the consensus card never cites."""
    keys = dio.keyed(run) if keys is None else keys
    led = dio.ledger(run) if led is None else led
    own = dio.own_rows(run, cid, led, keys)
    claims = {a["claim"] for a in card.get("attack") or [] if isinstance(a, dict) and isinstance(a.get("claim"), str)}
    votes = []
    for placements in rank_files(run, keys).values():
        p = placements.get(cid) or {}
        holds = p.get("attack_holds") if isinstance(p.get("attack_holds"), list) else []
        well_formed = [h for h in holds if isinstance(h, dict) and isinstance(h.get("claim"), str)
                       and isinstance(h.get("rows"), list) and all(isinstance(r, str) for r in h["rows"])]
        votes.append(any(h.get("holds") is True and h["claim"] in claims and set(h["rows"]) & own
                         for h in well_formed))
    if not majority(votes):
        return f"{cid}: no attack claim that its own screen rows contradict (most rank judges)"
    if card.get("direction") in ("defer", "do-nothing"):
        mine = {r for s in card.get("mechanism") or [] if isinstance(s, dict) for r in s.get("rows") or []
                if isinstance(r, str)}
        if not mine - set(dio.cited(cons)):
            return f"{cid}: a defer card needs a mechanism step on a row the consensus card does not cite"
    return ""


def select(run, keys=None, today=None):
    """depth/selection.json, written once: when every depth-rank job is done or failed and at least 2 completed. The top
    card, plus the reserved slot: the best eligible departure other than the top card whose score is at least the
    consensus card's. Returns the selection, or {} while the rank is unsettled or below quorum."""
    run = run_dir(run)
    path = dio.ddir(run) / "selection.json"
    if path.exists():
        sel = dio.load(path)
        if not isinstance(sel, dict):
            raise ValueError(f"selection.json is unreadable: {path} is not a JSON object; repair or remove it")
        return sel
    keys = dio.keyed(run) if keys is None else keys
    rank = [j for k, j in keys.items() if k.startswith("depth-rank:")]
    states = [dio.job_state(run, j) for j in rank]
    if len(rank) < 3 or "pending" in states or states.count("complete") < 2:
        return {}
    cards = dio.live_cards(run, keys)
    sc = scores(run, cards, keys, today)
    cons_id, cons = dio.consensus(run, cards)
    order = ordered(sc)
    top = order[0] if order else None
    led = dio.ledger(run)
    slot, refused = None, {}
    for cid in order:
        if cid == top or not dio.is_departure(cards[cid]):
            continue
        if cons_id in sc and sc[cid]["score"] < sc[cons_id]["score"]:
            refused[cid] = "score below the consensus card's"
            continue
        why = slot_problem(run, cid, cards[cid], cons, keys, led)
        if why:
            refused[cid] = why
            continue
        slot = cid
        break
    sel = {"top": top, "slot": slot, "consensus": cons_id, "order": order, "scores": sc, "refused": refused,
           "rank_jobs": sorted(rank)}
    dio.dump(path, sel)
    return sel
