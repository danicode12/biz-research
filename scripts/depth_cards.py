"""Result checks for the depth stage's job modes (blueprint v4 R1-R2). jobs.check_result calls problem() for every
complete result; it returns '' or the reason the result is refused, so the job reruns with it (one of MAX_ATTEMPTS).
A run without `depth: v1` is never checked here, whatever its jobs' modes are called: the baseline is unchanged."""
import re
from datetime import date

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
    # a no-flag run is the baseline, whatever a job's mode is called; the one exception is a job the conductor gave a
    # depth section (arm B of the pre-trial check): depth_section is conductor-only (jobs.PROPOSAL_FIELDS excludes it)
    if not (dio.depth_on(run) or isinstance(job.get("depth_section"), str)):
        return ""
    m = job.get("mode")
    t = job["type"]
    try:
        if m in jobs.DEPTH_MODES:
            fn = CHECKS.get((t, m))
            return fn(run, job, res) if fn else f"mode {m!r} is not a depth mode of {'an' if t[:1] in 'aeiou' else 'a'} {t} job"
        for hook in HOOKS:
            if why := hook(run, job, res):
                return why
    except (TypeError, KeyError, AttributeError, ValueError, IndexError, OSError, RecursionError) as e:
        # an agent file with a field of the wrong type (or a directory where a file belongs, or nesting too deep to
        # walk): refused (it costs an attempt), never raised, since a crash in mark-done would stop the whole run
        what = f"the {t} {m} job" if m in jobs.DEPTH_MODES else f"the {t} job"
        return (f"malformed depth output of {what}: {type(e).__name__}: {e} (a field holds the wrong type: an ID "
                "is a string, a list is a list)")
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
        if (isinstance(p, dict) and p.get("rule") != "unresolved" and _id(p.get("loser")) and p["loser"] in rows
                and not (_id(p.get("winner")) and p["winner"] in rows)):
            return f"cites losing row {p['loser']} without its pair {p.get('winner')} (depth/reconcile.json)"
    refuted = {c["row"] for c in rec.get("claims_check") or []
               if isinstance(c, dict) and _id(c.get("row")) and c.get("verdict") == "refuted"}
    if _id(card.get("capability_row")) and card["capability_row"] in refuted:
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
    players = card.get("players")
    if dio.is_discovery(run) and not (isinstance(players, list) and players
                                      and all(isinstance(p, str) and p.strip() for p in players)):
        return "a discovery consensus card names its players, a non-empty list of names (the sweeps' recall control)"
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


def direction_problem(run, d):
    """'' when d is one of this run's thesis directions (dio.run_directions: decision or discovery, never both)."""
    ds = dio.run_directions(run)
    if d in ds:
        return ""
    kind = "discovery" if dio.is_discovery(run) else "decision"
    return f"a thesis job needs a direction, one of {', '.join(ds)} in a {kind} run (spec has {d!r})"


def check_thesis(run, job, res):
    card, why = _card_or_why(run, job, res)
    if why:
        return why
    if job["mode"] == "inherited":
        return thesis_problem(run, job["id"], card, "inherited", dio.ledger(run))
    d = job.get("direction")
    if why := direction_problem(run, d):
        return why
    public = set(dio.pack_ids(run, "public")) if d == "folder-blind" else None
    return thesis_problem(run, job["id"], card, f"thesis:{d}", dio.ledger(run), d, bool(job.get("contrarian")), public)


CHECKS.update({("judge", "consensus"): check_consensus, ("strategist", "thesis"): check_thesis,
               ("strategist", "inherited"): check_thesis})


# --- analyst modes: reconcile, extract, calc, deepen-rows, chain, rederive; the discovery long list -------------------
ASSUMPTION_STATUS = ("supported", "refuted", "untested")
RULES = ("owner", "market", "unresolved")


def check_reconcile(run, job, res):
    """§4 Reconcile: pairs of local and web rows on one quantity, the losing rows, caps with bridges, claims-check."""
    rec = dio.load_dict(dio.ddir(run) / "reconcile.json")
    md = dio.ddir(run) / "reconcile.md"
    if rec.get("status") != "complete" or not md.exists():
        return 'write depth/reconcile.md and depth/reconcile.json with "status": "complete"'
    led = dio.ledger(run)
    pairs = rec.get("pairs")
    if not isinstance(pairs, list):
        return "pairs must be a list (empty when local and web rows never disagree)"
    for p in pairs:
        if not (isinstance(p, dict) and _id(p.get("id")) and dio.filled(p.get("quantity"))
                and p.get("rule") in RULES and _id(p.get("winner")) and p["winner"] in led
                and _id(p.get("loser")) and p["loser"] in led):
            return f"each pair needs id, quantity, rule ({'|'.join(RULES)}), and winner and loser rows in the ledger"
        if p["rule"] == "unresolved" and not dio.filled(p.get("settle")):
            return f"pair {p['id']} is unresolved: say what would settle it (settle)"
        if p["rule"] != "unresolved" and not dio.filled(p.get("why")):
            return f"pair {p['id']}: say why the winner wins (why)"
    want = sorted({p["loser"] for p in pairs if p["rule"] != "unresolved"})
    losing = rec.get("losing") or []
    if not _ids(losing) or sorted(losing) != want:
        return f"losing must list exactly the resolved pairs' losers: {want}"
    for c in rec.get("caps") or []:
        # IDs are ledger IDs, as written in the ledger: build_flags and depth_memo match them as set members against
        # the lowercased IDs a text cites, so a list, a dict or another case would crash them or disable the cap
        if not (isinstance(c, dict) and _id(c.get("id")) and dio.num(c.get("cap")) and _id(c.get("row"))
                and c["row"] in led and _ids(c.get("applies_to"))
                and all(r in led for r in c["applies_to"])):
            return "each cap needs id, a numeric cap, its row and applies_to (the ledger rows it caps)"
        if c.get("bridge") is not None and not (_id(c["bridge"]) and c["bridge"] in led):
            return f"cap {c['id']}: bridge is the ledger ID of its calc row (or absent)"
    for c in rec.get("claims_check") or []:
        if not (isinstance(c, dict) and _id(c.get("row")) and c["row"] in led
                and c.get("verdict") in ("supported", "refuted", "unclear")):
            return "each claims_check entry needs a ledger row and a verdict (supported|refuted|unclear)"
    text = md.read_text(encoding="utf-8")
    miss = [i for p in pairs for i in (p["winner"], p["loser"]) if i not in text]
    if miss:
        return f"reconcile.md must name both rows of every pair: missing {', '.join(miss[:4])}"
    return ""


def check_extract(run, job, res):
    ex = dio.load_dict(dio.ddir(run) / "extract.json")
    urls, claims = ex.get("urls"), ex.get("claims")
    if not (isinstance(urls, list) and isinstance(claims, list)):
        return 'write depth/extract.json: {"urls": [{"url", "why"}], "claims": [{"claim", "source"}]}'
    if any(not (isinstance(u, dict) and str(u.get("url") or "").startswith(("http://", "https://"))) for u in urls):
        return "each urls entry needs an http(s) url"
    if any(not (isinstance(c, dict) and dio.filled(c.get("claim")) and dio.filled(c.get("source"))) for c in claims):
        return "each claims entry needs the claim and its source (the manifest item)"
    return ""


def check_calc(run, job, res):
    """R1.7: each card's value on its own universe, gated EV (decision), venture arithmetic (discovery), milestone
    arithmetic (discovery, fundraising); burn and ramp are judgment inputs with ranges."""
    cl = dio.load_dict(dio.ddir(run) / "calc.json").get("cards")
    if not isinstance(cl, dict):
        return 'write depth/calc.json: {"cards": {"<card>": {"value": "calc-...", ...}}}'
    led = dio.ledger(run)
    cards = [c for c, x in dio.live_cards(run).items() if x.get("origin") != "implied"]
    missing = sorted(set(cards) - set(cl))
    if missing:
        return f"calc.json has no entry for {', '.join(missing)}"
    qt = dio.question_types(run)
    need = (["value"] + (["ev"] if "decision" in qt else []) + (["venture"] if "discovery" in qt else [])
            + (["milestones"] if {"discovery", "fundraising"} & set(qt) else []))
    for cid in cards:
        e = cl[cid] if isinstance(cl[cid], dict) else {}
        bad = [k for k in need if not (isinstance(e.get(k), str) and e[k].startswith("calc-") and dio.usable(led, e[k]))]
        if bad:
            return f"{cid}: {', '.join(bad)} must be usable calc rows (calc.py or model.xlsx)"
        for ji in e.get("judgment_inputs") or []:
            if not (isinstance(ji, dict) and dio.filled(ji.get("name")) and ji.get("label") == "judgment"
                    and dio.num(ji.get("low")) and dio.num(ji.get("high")) and ji["low"] < ji["high"]):
                return f"{cid}: each judgment input (burn, ramp) needs name, low < high and label judgment"
    return ""


def check_deepen(run, job, res):
    """R1.10: five ranked cross-row implications from the rows alone; at most three implied cards."""
    jid = job["id"]
    d = dio.load_dict(dio.ddir(run) / "deepen-rows.json")
    imps = d.get("implications")
    if d.get("origin") != "deepen:rows" or not (isinstance(imps, list) and len(imps) == 5):
        return 'write depth/deepen-rows.json: {"origin": "deepen:rows", "implications": [5, ranked], "implied": [...]}'
    led = dio.ledger(run)
    for i in imps:
        if not (isinstance(i, dict) and _id(i.get("id")) and dio.filled(i.get("claim"))
                and dio.filled(i.get("decision_effect")) and isinstance(i.get("rows"), list) and len(i["rows"]) >= 2
                and all(dio.usable(led, r) for r in i["rows"])):
            return "each implication needs id, claim, decision_effect and at least two usable rows (it is cross-row)"
    implied = d.get("implied")
    if not (isinstance(implied, list) and len(implied) <= 3):
        return "implied lists at most 3 implied cards"
    for n, cid in enumerate(implied, 1):
        if cid != f"{jid}-i{n}":
            return f"implied card IDs are {jid}-i1, {jid}-i2, ... in order"
        card = _card(run, cid)
        if card is None:
            return f"depth/cards/{cid}.json is missing"
        if why := thesis_problem(run, cid, card, "implied", led, blind=True):
            return f"{cid}: {why}"
    return ""


def check_chain(run, job, res):
    """R1.11: the chains of the two selected cards and the consensus control, with weakest joints and assumption
    sections; delta.json lists each non-consensus claim absent from the consensus card."""
    sel = dio.load_dict(dio.ddir(run) / "selection.json")
    if not sel:
        return "no depth/selection.json yet: the chain runs after the selection"
    ch = dio.load_dict(dio.ddir(run) / "chain.json")
    led = dio.ledger(run)
    cards = dio.live_cards(run)
    want = {c for c in (sel.get("top"), sel.get("slot"), sel.get("consensus")) if c}
    got = ch.get("cards") if isinstance(ch.get("cards"), dict) else None
    if got is None or set(got) != want:
        return f"chain.json covers exactly the selected cards and the consensus control: {', '.join(sorted(want))}"
    if ch.get("consensus") != sel.get("consensus"):
        return f'chain.json needs "consensus": "{sel.get("consensus")}"'
    for cid, c in got.items():
        if not isinstance(c, dict) or c.get("origin") != (cards.get(cid) or {}).get("origin"):
            return f"{cid}: origin must be its card's origin"
        if why := _steps_problem(c.get("chain"), f"{cid} chain"):
            return why
        if not (isinstance(c.get("weakest"), list) and len(c["weakest"]) == 2 and all(dio.filled(w) for w in c["weakest"])):
            return f"{cid}: weakest names its two weakest joints"
        if not isinstance(c.get("assumptions"), list):
            return f"{cid}: assumptions must be a list (each supplied assumption)"
        for a in c["assumptions"]:
            if not (isinstance(a, dict) and _id(a.get("id")) and dio.filled(a.get("text"))
                    and dio.filled(a.get("falsifier")) and a.get("status") in ASSUMPTION_STATUS
                    and isinstance(a.get("load_bearing"), bool) and isinstance(a.get("regulatory"), bool)):
                return (f"{cid}: each assumption needs id, text, falsifier, status ({'|'.join(ASSUMPTION_STATUS)}), "
                        "load_bearing and regulatory (true|false)")
            if a["status"] != "untested" and not any(dio.usable(led, r) for r in a.get("rows") or []):
                return f"{cid} assumption {a['id']}: a tested assumption cites its rows"
    hd = ch.get("headline")
    if not (isinstance(hd, dict) and hd.get("card") in got and dio.num(hd.get("probability"))
            and 0 <= hd["probability"] <= 100):
        return 'chain.json needs "headline": {"card", "probability": 0-100} for the leading card'
    deltas = dio.load_dict(dio.ddir(run) / "delta.json").get("deltas")
    if not isinstance(deltas, list):
        return 'write depth/delta.json: {"deltas": [...]} (empty when no chain departs from the consensus chain)'
    imps = {i["id"] for i in dio.load_dict(dio.ddir(run) / "deepen-rows.json").get("implications") or []
            if isinstance(i, dict) and _id(i.get("id"))}
    seen = set()
    for d in deltas:
        if not (isinstance(d, dict) and re.fullmatch(r"d\d+", str(d.get("id") or "")) and d["id"] not in seen):
            return "each delta needs a unique id d1, d2, ..."
        seen.add(d["id"])
        if d.get("card") not in got or d["card"] == sel.get("consensus"):
            return f"{d['id']}: card must be a selected non-consensus card"
        src = d.get("source") if isinstance(d.get("source"), dict) else {}
        if any(src.get(k) is not None and not _id(src[k]) for k in ("implied", "implication")):
            return f"{d['id']}: source.implied and source.implication are IDs (strings)"
        origin = ("implied" if (cards.get(src.get("implied")) or {}).get("origin") == "implied"
                  else "deepen:rows" if src.get("implication") in imps else got[d["card"]].get("origin"))
        if d.get("origin") != origin:
            return f"{d['id']}: origin must be {origin}"
        if not (dio.filled(d.get("claim")) and dio.filled(d.get("question"))):
            return f"{d['id']}: needs the claim and the question it answers"
        pr = d.get("premise_rows")
        if not (isinstance(pr, list) and pr and all(dio.usable(led, r) for r in pr)):
            return f"{d['id']}: premise_rows must be usable ledger rows"
        if calcs := [r for r in pr if led[r].get("type") == "INFERENCE"]:
            return (f"{d['id']}: premise rows are evidence rows: for {', '.join(calcs)} cite its input rows (a calc row is "
                    "never verified, so gate condition (e) could never hold)")
        e = d.get("effect")
        if not (isinstance(e, dict) and e.get("kind") in ("flip", "bar", "number")):
            return f"{d['id']}: effect.kind is flip, bar or number"
        if e["kind"] == "number" and not dio.num(e.get("change")):
            return f"{d['id']}: a number effect gives change (the fraction a key number moves)"
        if e["kind"] == "bar" and not dio.filled(e.get("bar")):
            return f"{d['id']}: a bar effect names the bar or gate"
    return ""


def check_rederive(run, job, res):
    """R2 re-deriver, two phases: its own recommendation first, then the re-proofs of the chains' bare statements."""
    jid = job["id"]
    d = dio.ddir(run) / "rederive"
    p1, p2 = d / f"{jid}.phase1.json", d / f"{jid}.json"
    a, b = dio.load_dict(p1), dio.load_dict(p2)
    if not a or not b:
        return f"write depth/rederive/{jid}.phase1.json first, then depth/rederive/{jid}.json"
    if p1.stat().st_mtime_ns > p2.stat().st_mtime_ns:
        return "phase 1 (your own recommendation) must be written before phase 2 (the re-proofs)"
    if not (dio.filled(a.get("recommendation")) and dio.num(a.get("probability")) and 0 <= a["probability"] <= 100
            and (a.get("card") is None or (_id(a["card"]) and a["card"] in dio.live_cards(run)))):
        return "phase 1 needs recommendation, card (a card ID or null) and probability (0-100)"
    bare = dio.load_dict(dio.ddir(run) / "chain-bare.json").get("statements") or []
    want = {s["id"] for s in bare if isinstance(s, dict) and isinstance(s.get("id"), str)}
    got = {r["id"]: r for r in b.get("reproofs") or [] if isinstance(r, dict) and _id(r.get("id"))}
    if want - set(got):
        return f"re-prove every statement in depth/chain-bare.json: missing {', '.join(sorted(want - set(got))[:5])}"
    if any(not isinstance(r.get("proved"), bool) or not dio.filled(r.get("why")) for r in got.values()):
        return "each re-proof needs proved (true|false) and why"
    return ""


def longlist_hook(run, job, res):
    """R1.1: a discovery run's first analysis (key 'analyze') writes the 20-30 pair long list."""
    if not (job["type"] == "analyze" and job.get("key") == "analyze" and dio.depth_on(run) and dio.is_discovery(run)):
        return ""
    pairs = dio.load_dict(dio.ddir(run) / "longlist.json").get("pairs")
    if not (isinstance(pairs, list) and 20 <= len(pairs) <= 30 and all(
            isinstance(p, dict) and dio.filled(p.get("capability")) and dio.filled(p.get("workflow")) for p in pairs)):
        return 'a discovery a01 writes depth/longlist.json: {"pairs": [{"capability", "workflow", "rows"}]} (20-30)'
    return ""


CHECKS.update({("analyze", "reconcile"): check_reconcile, ("analyze", "extract"): check_extract,
               ("analyze", "calc"): check_calc, ("analyze", "deepen-rows"): check_deepen,
               ("analyze", "chain"): check_chain, ("analyze", "rederive"): check_rederive})
HOOKS.append(longlist_hook)


# --- judge and red-team modes; sweeps -----------------------------------------------------------------------------------
FAILURE_MODES = ("M3", "M4", "M6")
MEASURED = re.compile(r"^measured:\s*[^/]+/[^/]+/[^/]+/[^/]+/[^/]+$")


def _ids(x):
    """A list of row IDs (strings)."""
    return isinstance(x, list) and all(isinstance(r, str) for r in x)


def _id(x):
    """An agent-written ID that code later uses as a set member or dict key: a non-empty string (never dio.filled,
    which accepts lists and dicts)."""
    return isinstance(x, str) and bool(x.strip())


def _funds_problem(cid, v, led):
    """B5's funds as depth_rank.b5_pass reads them: each fund led a round, on a usable row that dates it."""
    import depth_rank
    funds = v.get("funds")
    if funds is None:
        return ""
    today = date.today()
    if not (isinstance(funds, list) and all(
            isinstance(f, dict) and isinstance(f.get("fund"), str) and depth_rank.name_key(f["fund"])
            and f.get("led") is True and dio.usable(led, f.get("row"))
            and depth_rank.months_ago(led[f["row"]].get("as_of"), today) is not None for f in funds)):
        return (f'{cid} B5: each B5 fund needs fund, "led": true and a usable dated row (as_of YYYY-MM) for the round '
                "it led; list only funds that led")
    return ""


def _pass_needs(b, v, led):
    """'' when a pass carries the field depth_rank.bar_pass reads for bar b; else what it must carry."""
    import depth_rank
    if b == "D2":
        return "" if dio.usable(led, v.get("win_row")) else "D2 names a usable win_row (a non-incumbent's win)"
    if b == "B1":
        return ("" if dio.usable(led, v.get("date_row")) and dio.usable(led, v.get("perf_row"))
                else "B1 names a usable date_row and perf_row (non-vendor rows)")
    if b == "B4":
        return "" if v.get("signals") else "B4 lists its signals [{row, rung}]"
    if b == "B5":
        return "" if v.get("funds") else 'B5 lists its funds [{fund, "led": true, row}]'
    rows = [r for r in v.get("rows") or [] if dio.usable(led, r)]
    if b in depth_rank.CALC_BARS:
        return "" if any(r.startswith("calc-") for r in rows) else "a calc bar cites a usable calc- row in rows"
    return "" if rows else "a usable row in rows"


def _bar_problem(cid, b, v, led):
    """One judge verdict on one judged bar, checked for the fields depth_rank.bar_pass reads: a field of the wrong
    shape is refused, and a pass must carry what bar_pass counts (D2 a usable win_row, a calc bar a usable calc- row,
    B1 usable date_row and perf_row, B4 signals, B5 funds, any other bar a usable row). Whether the pass then holds
    (the date windows, rungs, vendor rows, three lead funds) is the code rules' call, never a refusal."""
    import depth_rank
    if not (isinstance(v.get("pass"), bool) or v.get("na") is True) or not dio.filled(v.get("why")):
        return f"{cid} {b}: give pass (true|false) or na, and why"
    if "rows" in v and not _ids(v["rows"]):
        return f"{cid} {b}: rows must be a list of row IDs"
    if b == "B4" and "signals" in v and not (isinstance(v["signals"], list) and all(
            isinstance(s, dict) and isinstance(s.get("row"), str) for s in v["signals"])):
        return f"{cid} B4: B4 signals lists {{row, rung}} entries, each row a row ID"
    if b == "B5" and (why := _funds_problem(cid, v, led)):
        return why
    if v.get("na") is True:
        if b not in depth_rank.NA_BARS:
            return f"{cid} {b}: only {', '.join(depth_rank.NA_BARS)} may be na; give pass true|false"
        if not any(r.startswith("calc-") and dio.usable(led, r) for r in v.get("rows") or []):
            return f"{cid} {b}: {b} N/A cites its bridge calc row in rows (a usable calc- row)"
    if v.get("pass") is True and (need := _pass_needs(b, v, led)):
        return f"{cid} {b}: a pass cites its rows: {need}"
    return ""


def check_rank(run, job, res):
    """R1.8: bars per card, an order within its tier, attack verdicts. A departure ordered below the consensus card
    in the same tier cites one of its own screen rows that contradicts it."""
    import depth_rank
    jid = job["id"]
    f = dio.load(dio.ddir(run) / "rank" / f"{jid}.json")
    if isinstance(f, dict) and "ranks" in f and "placements" not in f:
        return ("campaign-shaped result: a depth-rank judge writes depth/rank/<job>.json with placements (bars per "
                "card, order, attack_holds), not ranks of strategies")
    if not (isinstance(f, dict) and isinstance(f.get("placements"), list)):
        return (f'write depth/rank/{jid}.json: {{"placements": [{{"card", "bars", "order", "attack_holds", '
                '"below_consensus_rows", "why"}]}')
    cards = {c: x for c, x in dio.live_cards(run).items() if x.get("origin") != "implied"}
    pl = {p.get("card"): p for p in f["placements"] if isinstance(p, dict)}
    if set(pl) != set(cards) or len(f["placements"]) != len(cards):
        return f"place every card exactly once: {', '.join(sorted(cards))}"
    led = dio.ledger(run)
    first, second = depth_rank.groups(dio.question_types(run))
    need = [b for b in first + second if b not in depth_rank.CODE_BARS]
    for cid, p in pl.items():
        bars = p.get("bars")
        if not isinstance(bars, dict) or any(not isinstance(bars.get(b), dict) for b in need + ["B0"]):
            return f"{cid}: bars needs a verdict for {', '.join(need + ['B0'])}"
        for b in need:
            if why := _bar_problem(cid, b, bars[b], led):
                return why
        if not isinstance(bars["B0"].get("certifies_control"), bool):
            return f"{cid} B0: certifies_control true|false, from the group-a row"
        if "rows" in bars["B0"] and not _ids(bars["B0"]["rows"]):
            return f"{cid} B0: rows must be a list of row IDs"
        if type(p.get("order")) is not int or p["order"] < 1:
            return f"{cid}: order is an integer, 1 = best within its tier"
        if not isinstance(p.get("attack_holds"), list):
            return f"{cid}: attack_holds lists each attacked consensus claim with holds and rows (empty for consensus)"
        if not all(isinstance(h, dict) and isinstance(h.get("claim"), str) and h["claim"].strip()
                   and isinstance(h.get("holds"), bool) and _ids(h.get("rows")) for h in p["attack_holds"]):
            return (f"{cid}: each attack_holds entry needs claim (a consensus claim ID), holds (true|false) and rows "
                    "(a list of row IDs)")
        if "below_consensus_rows" in p and not _ids(p["below_consensus_rows"]):
            return f"{cid}: below_consensus_rows must be a list of row IDs"
    cons_id, cons = dio.consensus(run, cards)
    # every placement is scored, consensus card or not: a shape that would crash depth_rank.select is refused here
    tier = {c: depth_rank.placement_score(run, c, cards[c], cons, pl[c], led) for c in pl}
    if cons_id in pl:
        for cid, p in pl.items():
            if (cid != cons_id and dio.is_departure(cards[cid]) and tier[cid] == tier[cons_id]
                    and p["order"] > pl[cons_id]["order"]):
                if not set(p.get("below_consensus_rows") or []) & dio.own_rows(run, cid, led):
                    return (f"{cid} sits below the consensus card in its tier: cite a row of its own screens that "
                            "contradicts it in below_consensus_rows")
    return ""


def _norm(text):
    return " ".join(str(text).lower().split())


def check_predict_match(run, job, res):
    """v1.3: each pair rules whether the delta is in the sample's own list of implications; a stated match quotes the
    implication that states it (words copied from that list)."""
    f = dio.load_dict(dio.ddir(run) / "predict-match" / f"{job['id']}.json")
    got = {(m["delta"], m["sample"]): m for m in f.get("matches") or []
           if isinstance(m, dict) and _id(m.get("delta")) and _id(m.get("sample"))}
    want = [(p.get("delta"), p.get("sample")) for p in job.get("pairs") or [] if isinstance(p, dict)]
    miss = [f"{d}/{s}" for d, s in want if (d, s) not in got]
    if miss:
        return f"depth/predict-match/{job['id']}.json needs a match for every pair: missing {', '.join(miss[:5])}"
    for d, s in want:
        m = got[(d, s)]
        if not isinstance(m.get("stated"), bool) or (m["stated"] and not dio.filled(m.get("quote"))):
            return f"{d}/{s}: stated true|false, and a stated match quotes the sample"
        if m["stated"]:
            imps = dio.load_dict(dio.ddir(run) / "predict" / f"{s}.json").get("implications")
            imps = imps if isinstance(imps, list) else []  # a file written over a done job's never crashes the check
            if not any(_norm(m["quote"]) in _norm(i) for i in imps if isinstance(i, str)):
                return (f"{d}/{s}: the quote is copied from one of the sample's implications "
                        f"(depth/predict/{s}.json)")
    return ""


def _major_scope(run, m):
    """'' or why a MAJOR's target and stance fail (v1.3 review C1, I2). The target, stripped and lower-cased, is a live
    card or a delta of depth/delta.json. `disputes` lists the deltas the MAJOR opposes (their claim or premise rows),
    [] when it opposes none: only deltas of its target's card (the target card, or the target delta's card), and a
    MAJOR on a delta lists that delta. Gate (f) blocks exactly the deltas listed."""
    fold = lambda x: str(x).strip().lower()  # noqa: E731
    deltas = {fold(d["id"]): fold(d.get("card")) for d in dio.load_dict(dio.ddir(run) / "delta.json").get("deltas") or []
              if isinstance(d, dict) and isinstance(d.get("id"), str)}
    t = fold(m["target"])
    if t not in deltas and t not in dio.live_cards(run):
        return (f"major target {m['target']!r} is not a card or delta ID of this run: name a live card "
                "(depth/cards/) or a delta of depth/delta.json")
    disp = m.get("disputes")
    if not (isinstance(disp, list) and all(isinstance(x, str) for x in disp)):
        return ('each major needs "disputes": [<the delta IDs it opposes: their claim or premise rows>] ([] when it '
                "agrees with every delta or is neutral to them)")
    card = deltas.get(t, t)
    scope = sorted(i for i, c in deltas.items() if c == card)
    if bad := [x for x in disp if fold(x) not in scope]:
        return (f"major on {t}: disputes lists only deltas of card {card} ({', '.join(scope) or 'none'}), not "
                f"{', '.join(bad)}")
    if t in deltas and t not in {fold(x) for x in disp}:
        return f"a major on delta {t} disputes it: list {t} in its disputes"
    return ""


def check_referee(run, job, res):
    """R2 referees: one failure mode each, at most three ranked MAJORs; M3 rules conditions (b), (c), (f) per delta."""
    jid, fm = job["id"], job.get("failure_mode")
    f = dio.load_dict(dio.ddir(run) / "referees" / f"{jid}.json")
    if fm not in FAILURE_MODES or f.get("failure_mode") != fm:
        return f'write depth/referees/{jid}.json with "failure_mode": "{fm}" ({", ".join(FAILURE_MODES)})'
    majors = f.get("majors")
    if not (isinstance(majors, list) and len(majors) <= 3):
        return "majors: at most three, ranked"
    for n, m in enumerate(majors, 1):
        if not (isinstance(m, dict) and type(m.get("rank")) is int and m["rank"] == n and _id(m.get("target"))
                and dio.filled(m.get("claim")) and _ids(m.get("rows"))):
            return "each major needs rank (1, 2, 3 in order), target (a card or delta ID), claim and rows (row IDs)"
        if why := _major_scope(run, m):
            return why
    if fm == "M3":
        rulings = {r["delta"]: r for r in f.get("rulings") or [] if isinstance(r, dict) and _id(r.get("delta"))}
        for d in dio.load_dict(dio.ddir(run) / "delta.json").get("deltas") or []:
            if isinstance(d, dict) and dio.credit_origin(d.get("origin")):
                r = rulings.get(d.get("id")) or {}
                if not (all(isinstance(r.get(k), bool) for k in ("absent", "material", "major")) and dio.filled(r.get("why"))):
                    return f"M3 rules every delta: {d.get('id')} needs absent, material and major (true|false) and why"
                if r["major"] and not (_ids(r.get("major_rows")) and r["major_rows"]):
                    return (f"M3 ruled {d.get('id')} major: give major_rows, the rows that back it (it becomes a flag "
                            "the analysis must answer)")
    return ""


PREDICT_MAX = 20  # implications per predict sample


def check_predict(run, job, res):
    """v1.3: a predict sample answers the decision question with its own list of the implications that would change
    the consensus card's decision (1 to PREDICT_MAX non-empty strings)."""
    f = dio.load_dict(dio.ddir(run) / "predict" / f"{job['id']}.json")
    imps = f.get("implications")
    if f.get("question") != job.get("question") or not (
            isinstance(imps, list) and 0 < len(imps) <= PREDICT_MAX and all(isinstance(i, str) and i.strip() for i in imps)):
        return (f'write depth/predict/{job["id"]}.json: {{"question": <your spec\'s question, verbatim>, '
                f'"implications": [<1 to {PREDICT_MAX} strings>]}}')
    return ""


ANALYSIS_FILE = re.compile(r"^analysis/a\d+\.md$")
LIST_MARK = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
BLOCKED = '{"status": "blocked", "routes": ["<input>: <missing | refused: the reason shown>"]}'
# a row ID as analyses cite it: in brackets, in parentheses or bare, and the far end of a range (x-001..019, x-001 to x-013)
ROW_CITE = re.compile(r"(?<![\w-])((?:[a-z]\d{2,}|calc)-(\d{3,}))(?![\w-])"
                      r"(?:\s*\.\.\s*(\d{3,})(?![\w-])"  # x-001..019: the far end shares the prefix
                      r"|\s*(?:\.\.|–|—|\bto\b)\s*((?:[a-z]\d{2,}|calc)-\d{3,})(?![\w-]))?", re.I)
REDTEAM_MIN = 40  # measured entries a red team owes an analysis that cites more rows than this (review I5)
QUOTE_WORDS = 8
ELLIPSIS = re.compile(r"\.\.\.|…")


def cited_rows(text):
    """Every row ID a text cites, lowercased, in order of first citation: bracketed, parenthesized or bare, plus the far
    end of a range ("c35-001..019" cites c35-001 and c35-019; "r01-001 to r01-013" both ends)."""
    out = []
    for m in ROW_CITE.finditer(str(text)):
        out.append(m.group(1).lower())
        if m.group(3):
            out.append(m.group(1)[:-len(m.group(2))].lower() + m.group(3).zfill(len(m.group(2))))
        elif m.group(4):
            out.append(m.group(4).lower())
    return list(dict.fromkeys(out))


def answer_section(text):
    """The analysis's answer section: the first '## ' section whose heading names the answer, else the first '## '
    section, else the whole text."""
    parts = re.split(r"(?m)^##[ \t]+(.+?)[ \t]*$", str(text))
    if len(parts) < 3:
        return str(text)
    for i in range(1, len(parts) - 1, 2):
        if re.search(r"\banswer\b", parts[i], re.I):
            return parts[i + 1]
    return parts[2]


def answer_rows(text):
    return cited_rows(answer_section(text))


def redteam_target(run, job):
    """The analysis a depth red team attacks: the analysis/a<n>.md its spec's inputs name, else the run's latest."""
    named = [i for i in job.get("inputs") or [] if isinstance(i, str) and ANALYSIS_FILE.match(i)]
    if named:
        return named[-1]
    files = sorted((run_dir(run) / "analysis").glob("a*.md"), key=lambda p: (len(p.stem), p.stem))
    files = [f for f in files if ANALYSIS_FILE.match(f"analysis/{f.name}")]
    return f"analysis/{files[-1].name}" if files else None


def _same_file(got, want):
    """A `read` entry names an input: as the spec names it, as RUN/<input>, or as a path ending in /<input>."""
    g = got.strip().replace("\\", "/")
    return g == want or g.endswith("/" + want)


def _norm(text):
    """Text as compared with a quote: no brackets, no markdown emphasis, plain quotes and dashes, one space."""
    t = re.sub(r"\[[^\]]*\]", " ", str(text))
    t = t.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-",
                                   "—": "-", " ": " ", "*": " ", "`": " "}))
    t = re.sub(r"(?<!\w)_|_(?!\w)", " ", t)
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"\s+([,.;:!?)])", r"\1", t).strip().lower()


def _parts(quote):
    """A quote's exactly copied parts: split at an ellipsis, each normalised, without a list mark or edge punctuation."""
    out = [LIST_MARK.sub("", _norm(x)).strip(" \"'.,;:-") for x in ELLIPSIS.split(quote)]
    return [x for x in out if x]


def _in_order(parts, text):
    at = 0
    for x in parts:
        i = text.find(x, at)
        if i < 0:
            return False
        at = i + len(x)
    return True


def _units(text):
    """The paragraphs, list items, table rows and headings of a markdown text, each joined into one line."""
    units, cur = [], []
    for line in str(text).splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "|")) or LIST_MARK.match(s):
            if cur:
                units.append(" ".join(cur))
            cur = []
            if s.startswith(("#", "|")):
                units.append(s)
                continue
        if s:
            cur.append(s)
    if cur:
        units.append(" ".join(cur))
    return units


def citing_units(text, rid):
    """The units of a markdown text that cite row rid (in any citation form): where the sentence citing it lives."""
    return [u for u in _units(text) if rid.lower() in cited_rows(u)]


def used_matches(text, rid, used):
    """True when `used` is the analysis's sentence citing row rid: its parts (split at an ellipsis) found in order,
    after _norm, in one unit that cites the row, each part at least three words long (or a single part that is the
    whole unit), so a fragment such as a bare number never matches."""
    if not isinstance(used, str):
        return False
    parts = _parts(used)
    if not parts:
        return False
    for unit in citing_units(text, rid):
        n = LIST_MARK.sub("", _norm(unit))
        whole = len(parts) == 1 and parts[0] == n.strip(" \"'.,;:-")
        if _in_order(parts, n) and (whole or all(len(x.split()) >= 3 for x in parts)):
            return True
    return False


def quote_problem(text, quotes):
    """'' when `quotes` holds two or more passages copied from the analysis (8+ words each, parts split at an ellipsis
    found in order), one of them from its answer section; else why not."""
    if not (isinstance(quotes, list) and len(quotes) >= 2 and all(isinstance(q, str) for q in quotes)):
        return (f'"quotes" needs two or more passages copied verbatim from the analysis, each at least {QUOTE_WORDS} '
                "words, one of them from its answer section")
    whole, ans = _norm(text), _norm(answer_section(text))
    for q in quotes:
        parts = _parts(q)
        if sum(len(x.split()) for x in parts) < QUOTE_WORDS:
            return f'"quotes": {q[:60]!r} is under {QUOTE_WORDS} words: copy a longer passage'
        if not _in_order(parts, whole):
            return f'"quotes": {q[:60]!r} is not found in the analysis: copy it verbatim (mark a cut with ...)'
    if not any(_in_order(_parts(q), ans) for q in quotes):
        return '"quotes": none is from the analysis\'s answer section: copy one passage from it'
    return ""


def redteam_inventory(text):
    """The rows a red team owes measured entries: every row the answer section cites, and at least min_entries of the
    rows the analysis cites (all of them when it cites REDTEAM_MIN or fewer)."""
    rows = cited_rows(text)
    return {"cited_rows": rows, "answer_rows": answer_rows(text), "min_entries": min(len(rows), REDTEAM_MIN)}


def check_depth_redteam(run, job, res):
    """R2 red team: the premortem report plus its three step-3 lists and its MAJORs, as data. Fails closed (D9
    red-team diagnosis, review C1): a complete result must have every input, list each as read, and show the reads
    in a way only a reader can: delta.json's IDs, passages of the analysis, and a measured entry quoting the citing
    sentence for every row the answer section cites and for at least min_entries of the rows the analysis cites."""
    jid = job["id"]
    outs = res.get("outputs") if isinstance(res.get("outputs"), list) else []
    if f"analysis/{jid}.redteam.md" not in outs:
        return f"outputs must list analysis/{jid}.redteam.md"
    f = dio.load_dict(dio.ddir(run) / "redteam" / f"{jid}.json")
    target = redteam_target(run, job)
    if not target:
        return f"there is no analysis/a<n>.md to attack: a red team without its analysis ends blocked: {BLOCKED}"
    need = list(dict.fromkeys([i for i in job.get("inputs") or [] if isinstance(i, str)] + [target]))
    for i in need:
        if not (run / i).is_file():
            return f"{i} does not exist: a red team without its inputs ends blocked, never complete: {BLOCKED}"
    read = f.get("read")
    if not (isinstance(read, list) and all(isinstance(r, str) for r in read)):
        return (f'depth/redteam/{jid}.json needs "read": [every input you read in full: {", ".join(need)}]. An input '
                f"that is missing or whose read was refused ends the job blocked, never complete: {BLOCKED}")
    if missing := [i for i in need if not any(_same_file(r, i) for r in read)]:
        return (f'"read" must list every input you read in full: missing {", ".join(missing)}. An input that is '
                f"missing or whose read was refused ends the job blocked, never complete: {BLOCKED}")
    if "depth/delta.json" in need:
        ids = sorted(str(d.get("id")) for d in dio.load_dict(run / "depth" / "delta.json").get("deltas") or []
                     if isinstance(d, dict))
        got = f.get("deltas")
        if not (isinstance(got, list) and sorted(str(x) for x in got) == ids):
            return '"deltas" must list every delta ID in depth/delta.json ([] when it has none), as read there'
    text = (run / target).read_text(encoding="utf-8", errors="replace")
    if why := quote_problem(text, f.get("quotes")):
        return why
    h = f.get("headline")
    if not (isinstance(h, dict) and dio.filled(h.get("line")) and dio.num(h.get("probability"))
            and 0 <= h["probability"] <= 100):
        return (f'depth/redteam/{jid}.json needs "headline": {{"probability" (0-100), "line"}} against the frozen win '
                "condition")
    if not (isinstance(f.get("power"), list) and all(
            isinstance(p, dict) and dio.filled(p.get("line")) and isinstance(p.get("separates"), bool) for p in f["power"])):
        return "power lists each load-bearing number and gate: line, and separates (true|false)"
    if not (isinstance(f.get("measured"), list) and all(
            isinstance(m, dict) and _id(m.get("cited")) and MEASURED.match(str(m.get("line") or ""))
            and isinstance(m.get("mismatch"), bool) for m in f["measured"])):
        return ("measured lists each cited study: cited, line 'measured: role / task / population / model / n', "
                "used, mismatch")
    if not (isinstance(f.get("majors"), list) and all(
            isinstance(m, dict) and _id(m.get("target")) and dio.filled(m.get("claim"))
            and _ids(m.get("rows")) for m in f["majors"])):
        return "majors lists each finding against a card or delta: target, claim, rows (row IDs)"
    for m in f["majors"]:
        if why := _major_scope(run, m):
            return why
    inv = redteam_inventory(text)
    by = {}
    for m in f["measured"]:
        by.setdefault(m["cited"].strip().lower(), []).append(m)
    more = f" (python3 S/scripts/depth.py redteam-inventory RUN {jid} lists them)"
    if missing := [r for r in inv["answer_rows"] if r not in by]:
        return (f"measured needs an entry for every row the answer section of {target} cites: missing "
                f"{', '.join(missing[:10])}{' and more' if len(missing) > 10 else ''}{more}")
    covered = [r for r in inv["cited_rows"] if r in by]
    if len(covered) < inv["min_entries"]:
        return (f"measured covers {len(covered)} of the {len(inv['cited_rows'])} rows {target} cites: write entries "
                f"for at least {inv['min_entries']}, the answer section's rows first, then the rows its conclusions "
                f"rest on{more}")
    if bad := [r for r in covered if not any(used_matches(text, r, m.get("used")) for m in by[r])]:
        return (f'each measured entry copies into "used", verbatim, the sentence of {target} that cites its row: '
                f"no entry quotes it for {', '.join(bad[:10])}{' and more' if len(bad) > 10 else ''}")
    return ""


def sweep_hook(run, job, res):
    """R1.5-R1.6 sweeps: every query logged in the job's search log, by family; the names found; the competitors.
    Names are non-empty strings, as the consensus card's players are: B2's recall control matches them by tokens."""
    if not (job["type"] == "collect" and job.get("sweep")):
        return ""
    import depth_rank
    sw = res.get("sweep")
    if not isinstance(sw, dict):
        return 'a sweep job\'s result needs "sweep": {"families": {...}, "found_names": [...], "competitors": [...]}'
    fams = sw.get("families")
    if not (isinstance(fams, dict) and all(f in dio.SWEEP_FAMILIES and isinstance(q, list) for f, q in fams.items())):
        return f"sweep.families maps each family ({', '.join(dio.SWEEP_FAMILIES)}) to the queries run in it"
    logged = depth_rank.logged_queries(run, job["id"])
    missing = [q for qs in fams.values() for q in qs if not (isinstance(q, str) and q.strip() in logged)]
    if missing:
        return f"log every sweep query in searchlog/{job['id']}.tsv: missing {missing[:3]}"
    names = sw.get("found_names")
    if not (isinstance(names, list) and all(isinstance(n, str) and depth_rank.name_key(n) for n in names)):
        return "sweep.found_names lists names: every company or product found, each a non-empty string (empty when none)"
    if bare := [n for n in names if not depth_rank.name_tokens(n)]:
        return (f"sweep.found_names entry {bare[0]!r} is only a legal suffix: give the company's name "
                f"({', '.join(sorted(depth_rank.LEGAL_SUFFIXES))} are dropped when names are matched)")
    if not isinstance(sw.get("competitors"), list):
        return "sweep.competitors must be a list (empty when none)"
    if any(not (isinstance(c, dict) and isinstance(c.get("name"), str) and depth_rank.name_key(c["name"]))
           for c in sw["competitors"]):
        return "each competitor needs a name, a non-empty string (and the row that names it)"
    must = [f for f in job.get("must_include") or [] if not fams.get(f)]
    if must:
        return f"the second sweep must also search {', '.join(must)}"
    return ""


CHECKS.update({("judge", "depth-rank"): check_rank, ("judge", "predict-match"): check_predict_match,
               ("redteam", "referee"): check_referee, ("redteam", "predict"): check_predict,
               ("redteam", "depth-redteam"): check_depth_redteam})
HOOKS.append(sweep_hook)


# --- analyze:redteam under depth: every flag answered, and the two sections the writer reads ---------------------------
ANSWER_GROUPS = ("all", "referee", "local")


def check_answer(run, job, res):
    """R2 consumption: answer every flag of the job's group (fixed, or rejected with a row); 'all' and 'referee' write
    'Beyond the expert default' (one entry per credited delta), 'all' and 'local' write 'Where local and web evidence
    disagree' (both rows of every reconcile pair). Each answer has the shape depth_gate.rejected reads: an object with
    a string flag ID and, when it has rows, a list of row IDs; a rejection counts only as depth_gate.rejected counts
    it (a usable row other than the flag's own rows), so mark-done accepts no rejection the gate and the swap ignore.
    An answer to a flag outside the job's group is refused: each half answers only its own flags."""
    import depth_gate
    jid, grp = job["id"], job.get("flags", "all")
    if grp not in ANSWER_GROUPS:
        return f"spec flags is one of {', '.join(ANSWER_GROUPS)}"
    md = run_dir(run) / "analysis" / f"{jid}.md"
    ans = dio.load_dict(dio.ddir(run) / "answers" / f"{jid}.json").get("answers")
    if not md.exists() or not isinstance(ans, list):
        return f"write analysis/{jid}.md and depth/answers/{jid}.json"
    if dio.load_dict(dio.ddir(run) / "answers" / f"{jid}.json").get("expert_default") not in ("kept", "changed"):
        return (f'depth/answers/{jid}.json needs "expert_default": "kept|changed": changed when the analysis no longer '
                "makes the consensus card's recommendation (its decision, size, timing or conditions)")
    mine = {f["id"]: f for f in depth_gate.build_flags(run) if grp == "all" or depth_gate.group(f) == grp}
    for a in ans:
        if not (isinstance(a, dict) and isinstance(a.get("flag"), str)):
            return 'each answer is an object: {"flag" (its ID, a string), "status": "fixed|rejected", "rows", "note"}'
        if "rows" in a and not _ids(a["rows"]):
            return f"answer {a['flag']}: rows is a list of row IDs (strings)"
        if a["flag"] not in mine:  # a half never answers the other half's flags (the merged answers would mix)
            return f"answer {a['flag']} is not a flag of this job's group"
    led = dio.ledger(run)
    by = {a["flag"]: a for a in ans}
    for fid, f in mine.items():  # every answer is one of these, so every rejection passes depth_gate.rejected
        a = by.get(fid)
        if not (a and a.get("status") in ("fixed", "rejected")):
            return f"answer flag {fid}: fixed (a number or card moved) or rejected with a row"
        if a["status"] == "rejected" and not depth_gate.rejected(by, fid, led, f["rows"]):
            own = [r for r in f["rows"] if isinstance(r, str)]
            return (f"flag {fid} is rejected: cite the usable row that rejects it"
                    + (f" (not one of the flag's own rows: {', '.join(own)})" if own else ""))
        if a["status"] == "fixed" and not dio.filled(a.get("note")):
            return f"flag {fid} is fixed: say what moved (note)"
    text = md.read_text(encoding="utf-8")
    if grp in ("all", "referee"):
        sec = dio.section(text, "beyond the expert default")
        if sec is None:
            return 'the analysis needs a "## Beyond the expert default" section'
        credited = [g["id"] for g in depth_gate.gate(run, answers=by) if g["credited"]]
        miss = [d for d in credited if f"[delta:{d}]" not in sec]
        if miss:
            return f"Beyond the expert default needs one entry per credited delta: missing {', '.join(miss)}"
    if grp in ("all", "local"):
        sec = dio.section(text, "where local and web evidence disagree")
        if sec is None:
            return 'the analysis needs a "## Where local and web evidence disagree" section'
        rec = dio.reconcile(run)
        if rec.get("status") != "complete":
            if "reconcile not run" not in sec.lower():
                return 'reconcile did not run: say "reconcile not run" in that section'
        else:
            miss = [i for p in rec.get("pairs") or [] if isinstance(p, dict)
                    for i in (p.get("winner"), p.get("loser")) if i not in sec]
            if miss:
                return f"name both rows of every reconcile pair in that section: missing {', '.join(miss[:4])}"
    return ""


CHECKS.update({("analyze", "depth-answer"): check_answer})


def grade_hook(run, job, res):
    """Under depth v1, a grade of a memo that depth.py memo flags must fail it (depth_memo.grade_problem)."""
    if not (job["type"] == "grade" and dio.depth_on(run)):
        return ""
    import depth_memo
    return depth_memo.grade_problem(run, job["id"])


HOOKS.append(grade_hook)
