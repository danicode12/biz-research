"""Result checks for the depth stage's job modes (blueprint v4 R1-R2). jobs.check_result calls problem() for every
complete result; it returns '' or the reason the result is refused, so the job reruns with it (one of MAX_ATTEMPTS).
A run without `depth: v1` is never checked here, whatever its jobs' modes are called: the baseline is unchanged."""
import re

import depth_io as dio
import jobs
from common import run_dir

UNIVERSE = ("geo", "period", "measure", "entity")
SIX = ("mechanism", "decision", "attack", "discriminating_check", "kill_test", "first_unjustified_step")
ADDONS = ("position_id", "local_bearing", "control", "universe")
CONSENSUS_NEED = ("decision", "size", "timing", "conditions", "position_id", "mechanism", "claims", "universe")
CHECKS = {}  # (job type, mode) -> check(run, job, res)
HOOKS = []  # checks for jobs without a depth mode (a sweep, a discovery a01, a grade under depth v1)


def problem(run, job, res):
    run = run_dir(run)
    if not dio.depth_on(run):  # a no-flag run is the baseline, whatever a job's mode is called
        return ""
    m = job.get("mode")
    if m in jobs.DEPTH_MODES:
        fn = CHECKS.get((job["type"], m))
        t = job["type"]
        return fn(run, job, res) if fn else f"mode {m!r} is not a depth mode of {'an' if t[:1] in 'aeiou' else 'a'} {t} job"
    for hook in HOOKS:
        if why := hook(run, job, res):
            return why
    return ""


def _card(run, cid):
    c = dio.load(dio.ddir(run) / "cards" / f"{cid}.json")
    return c if isinstance(c, dict) else None


def _steps_problem(steps, name):
    if not (isinstance(steps, list) and steps):
        return f"{name} must be a non-empty list of steps"
    if not all(isinstance(s, dict) and dio.filled(s.get("step")) and isinstance(s.get("rows"), list) and s["rows"]
               for s in steps):
        return f"each {name} step needs 'step' and a non-empty 'rows' list"
    return ""


def _universe_problem(card):
    u = card.get("universe")
    lacks = [k for k in UNIVERSE if not (isinstance(u, dict) and dio.filled(u.get(k)))]
    return f"universe lacks {', '.join(lacks)}" if lacks else ""


def rows_problem(card, led, public=None):
    """Every row the card cites is usable; a folder-blind card (public: the public pack's IDs) cites only those."""
    bad = [r for r in dio.cited(card) if not dio.usable(led, r)]
    if bad:
        return f"rows not usable in the ledger: {', '.join(bad[:5])}"
    if public is not None:
        out = [r for r in dio.cited(card) if r not in public]
        if out:
            return f"a folder-blind card cites only the public pack: {', '.join(out[:5])} are internal or prior rows"
    return ""


def reconcile_problem(run, card):
    """depth/reconcile.json's refusals: a losing row cited without its pair's winner, or a capability_row a
    claims-check verdict refutes without the overturning_row."""
    rec = dio.reconcile(run)
    if rec.get("status") != "complete":
        return ""
    rows = set(dio.cited(card))
    for p in rec.get("pairs") or []:
        if (isinstance(p, dict) and p.get("rule") != "unresolved" and p.get("loser") in rows
                and p.get("winner") not in rows):
            return f"cites losing row {p['loser']} without its pair {p.get('winner')} (depth/reconcile.json)"
    refuted = {c.get("row") for c in rec.get("claims_check") or [] if isinstance(c, dict) and c.get("verdict") == "refuted"}
    if card.get("capability_row") in refuted:
        ov = card.get("overturning_row")
        if not (isinstance(ov, str) and ov and ov not in refuted):
            return (f"capability_row {card['capability_row']} is refuted by a claims-check verdict: cite the "
                    "overturning_row that overturns it")
    return ""


def consensus_problem(run, cid, card, led):
    """R1.2: the expert default states the decision, size, timing and conditions, so a thin card cannot inflate deltas."""
    if card.get("card") != cid or card.get("origin") != "consensus":
        return f'the card needs "card": "{cid}" and "origin": "consensus"'
    miss = [k for k in CONSENSUS_NEED if not dio.filled(card.get(k))]
    if miss:
        return f"the consensus card must state {', '.join(miss)} (a thin card would inflate the deltas)"
    if not isinstance(card["conditions"], list):
        return "conditions must be a list"
    if why := _steps_problem(card["mechanism"], "mechanism"):
        return why
    claims = card["claims"] if isinstance(card["claims"], list) else []
    ids = [c.get("id") for c in claims if isinstance(c, dict)]
    if (len(ids) != len(claims) or not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids)
            or not all(isinstance(c.get("rows"), list) and c["rows"] for c in claims)):
        return "claims must be a list of {id, claim, rows} with unique ids and rows"
    if why := _universe_problem(card):
        return why
    if dio.is_discovery(run) and not (isinstance(card.get("players"), list) and card["players"]):
        return "a discovery consensus card names its players (the sweeps' recall control)"
    return rows_problem(card, led) or reconcile_problem(run, card)


def thesis_problem(run, cid, card, origin, led, direction=None, contrarian=False, public=None, blind=False):
    """R1.4: a rival card's six fields and add-ons. blind: an implied card, written blind to the other cards, so its
    attack may be empty and its rival is not checked."""
    if card.get("card") != cid or card.get("origin") != origin:
        return f'the card needs "card": "{cid}" and "origin": "{origin}"'
    if direction is not None and card.get("direction") != direction:
        return f'the card needs "direction": "{direction}"'
    miss = [k for k in SIX + ADDONS if not dio.filled(card.get(k)) and not (blind and k == "attack")]
    if miss:
        return f"the card misses {', '.join(miss)}"
    if why := _steps_problem(card["mechanism"], "mechanism"):
        return why
    dc = card["discriminating_check"]
    if blind:
        if not (isinstance(card["attack"], list) and isinstance(dc, dict) and dio.filled(dc.get("check"))):
            return "attack must be a list and discriminating_check needs a check"
    else:
        cons_id, cons = dio.consensus(run)
        if not cons_id:
            return "no complete consensus card yet: a thesis is written against it"
        claim_ids = {c.get("id") for c in cons.get("claims") or [] if isinstance(c, dict)}
        if not (isinstance(card["attack"], list) and all(
                isinstance(a, dict) and a.get("claim") in claim_ids and isinstance(a.get("rows"), list) and a["rows"]
                for a in card["attack"])):
            return f"attack must list consensus claims ({', '.join(sorted(claim_ids))}), each with rows"
        if not (isinstance(dc, dict) and dio.filled(dc.get("check")) and dc.get("rival") == cons_id):
            return f'discriminating_check needs "check" and "rival": "{cons_id}" (the consensus card)'
        if contrarian and card["position_id"] == cons.get("position_id"):
            return f"a contrarian card's position_id must differ from the consensus card's ({cons.get('position_id')})"
    ctl = card["control"]
    if not (ctl == "none-findable" or (isinstance(ctl, dict) and dio.filled(ctl.get("name")))):
        return 'control must be {"name": ..., "why": ...} or "none-findable"'
    if why := _universe_problem(card):
        return why
    if dio.is_discovery(run):
        if not dio.filled(card.get("pending")):
            return "a discovery card carries its pending business fields (demand, universe, price, fundraising)"
        if not isinstance(card.get("capability_row"), str):
            return "a discovery card names its capability_row (bar B1)"
    return rows_problem(card, led, public) or reconcile_problem(run, card)


def _card_or_why(run, job, res):
    cid = job["id"]
    card = _card(run, cid)
    if card is None:
        return None, f"depth/cards/{cid}.json is missing or not a JSON object"
    outs = res.get("outputs") if isinstance(res.get("outputs"), list) else []
    if f"depth/cards/{cid}.json" not in outs:
        return None, f"outputs must list depth/cards/{cid}.json"
    return card, ""


def check_consensus(run, job, res):
    card, why = _card_or_why(run, job, res)
    return why or consensus_problem(run, job["id"], card, dio.ledger(run))


def check_thesis(run, job, res):
    card, why = _card_or_why(run, job, res)
    if why:
        return why
    if job["mode"] == "inherited":
        return thesis_problem(run, job["id"], card, "inherited", dio.ledger(run))
    d = job.get("direction")
    if d not in dio.DECISION_DIRECTIONS + dio.DISCOVERY_DIRECTIONS:
        known = ", ".join(dict.fromkeys(dio.DECISION_DIRECTIONS + dio.DISCOVERY_DIRECTIONS))
        return f"a thesis job needs a direction, one of {known} (spec has {d!r})"
    public = set(dio.pack_ids(run, "public")) if d == "folder-blind" else None
    return thesis_problem(run, job["id"], card, f"thesis:{d}", dio.ledger(run), d, bool(job.get("contrarian")), public)


CHECKS.update({("judge", "consensus"): check_consensus, ("strategist", "thesis"): check_thesis,
               ("strategist", "inherited"): check_thesis})
