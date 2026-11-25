"""Derived depth state (blueprint v4 R1.12, R2, §7.1): the flags analyze:redteam must answer, the credited-departure
gate, the swap, the per-origin hits, the quorums, and whether the stage was consumed. Derived from the files on disk
and deterministic, so two depth.py status calls in a row write the same bytes. Not strictly pure: dio.ledger reads
through cards.fresh_ledger, which re-merges ledger.csv when an evidence shard is newer."""
import depth_io as dio
import depth_rank
import jobs
from common import run_dir

ANSWER_KEYS = ("analyze:redteam", "analyze:redteam:retry:1", "analyze:redteam:retry:2")
FAILED = ("failed", "blocked", "not_found")
PREDICTORS = 3  # the shared predict samples, keys depth:predict:1..3 (gate (d))


def baseline(run, keys=None):
    """The consensus card's ID: the expert default the depth:consensus judge wrote (depth/cards/<job>.json) before any
    delta existed, so the independent baseline gate (b) is judged against. None until that job completed."""
    keys = dio.keyed(run) if keys is None else keys
    j = keys.get("depth:consensus")
    return j if j and dio.job_state(run, j) == "complete" else None


def chain(run, keys=None):
    """depth/chain.json once its analyze:depth job completed, else {}."""
    return dio.load_dict(dio.ddir(run) / "chain.json") if dio.key_state(run, "analyze:depth", keys) == "complete" else {}


def deltas(run, keys=None):
    if dio.key_state(run, "analyze:depth", keys) != "complete":
        return []
    return [d for d in dio.load_dict(dio.ddir(run) / "delta.json").get("deltas") or [] if isinstance(d, dict)]


def group(flag):
    """The split retry's halves: referee and red-team flags (and unused implied cards), or local ones (reconcile,
    re-deriver, assumptions)."""
    o = flag["origin"]
    return "referee" if o.startswith("referee:") or o in ("redteam", "implied") else "local"


def _target(t):
    """A MAJOR's target as a string, stripped and lower-cased as card and delta IDs are (the validators refuse a target
    that is no card or delta ID after the same folding): the validators refuse any other type, but a file written over
    a done job's must never crash a reader (gate() and swap() match targets as set members). None stays None."""
    return None if t is None else (t if isinstance(t, str) else str(t)).strip().lower()


def _rows(rows):
    return [r for r in rows if isinstance(r, str)] if isinstance(rows, list) else []


def majors(run, keys=None):
    """Every MAJOR of the complete referees and the depth red team: [{"id", "origin", "target", "claim", "rows",
    "disputes"}] (disputes as written: the delta IDs it opposes, or anything else for gate (f) to fail closed on).
    M3's `major` ruling with `major_rows` counts too (v1.3 review I1): id referee:M3:ruling:<delta>, on that delta."""
    keys = dio.keyed(run) if keys is None else keys
    out = []
    for _, j in sorted(dio.complete_keys(run, "referee:", keys).items()):
        f = dio.load_dict(dio.ddir(run) / "referees" / f"{j}.json")
        for m in f.get("majors") or []:
            if isinstance(m, dict):
                out.append({"id": f"referee:{f.get('failure_mode')}:{j}:{m.get('rank')}",
                            "origin": f"referee:{f.get('failure_mode')}", "target": _target(m.get("target")),
                            "claim": str(m.get("claim")), "rows": _rows(m.get("rows")), "disputes": m.get("disputes")})
        if f.get("failure_mode") == "M3":
            for r in f.get("rulings") or []:
                if isinstance(r, dict) and r.get("major") is True and isinstance(r.get("delta"), str) and _rows(
                        r.get("major_rows")):
                    t = _target(r["delta"])
                    out.append({"id": f"referee:M3:ruling:{t}", "origin": "referee:M3", "target": t,
                                "claim": str(r.get("why")), "rows": _rows(r["major_rows"]), "disputes": [t]})
    j = keys.get("redteam")
    if j and dio.job_state(run, j) == "complete":
        for n, m in enumerate(dio.load_dict(dio.ddir(run) / "redteam" / f"{j}.json").get("majors") or [], 1):
            if isinstance(m, dict):
                out.append({"id": f"redteam:{j}:{n}", "origin": "redteam", "target": _target(m.get("target")),
                            "claim": str(m.get("claim")), "rows": _rows(m.get("rows")), "disputes": m.get("disputes")})
    return out


def merged_answers(run, keys=None):
    """{flag ID: answer} from every complete depth-answer job (analyze:redteam and its retries)."""
    keys = dio.keyed(run) if keys is None else keys
    out = {}
    for k in ANSWER_KEYS:
        j = keys.get(k)
        if j and dio.job_state(run, j) == "complete":
            for a in dio.load_dict(dio.ddir(run) / "answers" / f"{j}.json").get("answers") or []:
                if isinstance(a, dict) and isinstance(a.get("flag"), str):
                    out[a["flag"]] = a
    return out


def rejected(answers, fid, led, own=()):
    """The flag was rejected with a row: status rejected, rows a list of row IDs, and at least one of them usable and
    not among the flag's own rows (a MAJOR is not rejected by citing its own evidence back)."""
    a = answers.get(fid)
    if not (isinstance(a, dict) and a.get("status") == "rejected"):
        return False
    rows = a.get("rows")
    if not (isinstance(rows, list) and all(isinstance(r, str) for r in rows)):
        return False
    return any(dio.usable(led, r) and r not in own for r in rows)


def standing(m, led, answers):
    """A MAJOR that counts against its target: backed by a usable row and not rejected with another row."""
    return any(dio.usable(led, x) for x in m["rows"]) and not rejected(answers, m["id"], led, m["rows"])


def _unit(u):
    return " ".join(str(u or "").lower().split())


def _flag(fid, origin, kind, text, target=None, rows=()):
    return {"id": fid, "origin": origin, "kind": kind, "text": text, "target": target, "rows": list(rows)}


def build_flags(run, keys=None):
    """Every flag analyze:redteam must answer, each with a stable ID and its origin: re-deriver diffs, reconcile
    breaches in the first analysis, untested load-bearing assumptions, MAJORs, and implied cards no delta uses."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    led = dio.ledger(run)
    ch = chain(run, keys)
    flags = []
    j = keys.get("depth:rederive")
    if j and dio.job_state(run, j) == "complete":
        p1 = dio.load_dict(dio.ddir(run) / "rederive" / f"{j}.phase1.json")
        p2 = dio.load_dict(dio.ddir(run) / "rederive" / f"{j}.json")
        hd = ch.get("headline") if isinstance(ch.get("headline"), dict) else {}
        if p1.get("card") != hd.get("card"):
            flags.append(_flag("rederive:recommendation", "rederive", "recommendation",
                               f"the re-deriver recommends {p1.get('card')} ({p1.get('recommendation')}), the chain leads "
                               f"with {hd.get('card')}", p1.get("card")))
        if dio.num(p1.get("probability")) and dio.num(hd.get("probability")) and abs(p1["probability"] - hd["probability"]) > 10:
            flags.append(_flag("rederive:probability", "rederive", "probability",
                               f"the re-deriver's probability {p1['probability']} is more than 10 points from the "
                               f"headline's {hd['probability']}", hd.get("card")))
        for r in p2.get("reproofs") or []:
            if isinstance(r, dict) and r.get("proved") is False:
                flags.append(_flag(f"rederive:reproof:{r.get('id')}", "rederive", "reproof", str(r.get("why")), r.get("id")))
    rec = dio.reconcile(run, keys)
    a01 = keys.get("analyze")
    path = run / "analysis" / f"{a01}.md" if a01 else None
    if rec.get("status") == "complete" and path and path.exists():
        used = dio.cited_in_text(path.read_text(encoding="utf-8"))
        winners = {p["loser"]: p.get("winner") for p in rec.get("pairs") or []
                   if isinstance(p, dict) and p.get("rule") != "unresolved" and isinstance(p.get("loser"), str)}
        for loser in sorted(set(winners) & used):
            flags.append(_flag(f"reconcile:loser:{loser}", "reconcile", "losing-row",
                               f"analysis/{a01}.md uses {loser}, which reconcile ranks below {winners[loser]}", loser,
                               [loser, winners[loser]]))
        for c in rec.get("caps") or []:
            if not (isinstance(c, dict) and dio.num(c.get("cap"))):  # check_reconcile refuses it; never crash here
                continue
            for rid in sorted({r for r in c.get("applies_to") or [] if isinstance(r, str)} & used):
                v = dio.value(led, rid)
                have, want = (led.get(rid) or {}).get("unit"), c.get("unit")
                if v is not None and _unit(have) != _unit(want):
                    flags.append(_flag(f"reconcile:cap:{c.get('id')}:{rid}", "reconcile", "cap-unit",
                                       f"{rid} ({v} {have or 'no unit'}) and cap {c.get('id')} ({c['cap']} "
                                       f"{want or 'no unit'}) are in different units: compare them through a calc row "
                                       f"(bridge {c.get('bridge')}) before calling it a breach", rid, [rid, c.get("row")]))
                elif v is not None and v > c["cap"]:
                    flags.append(_flag(f"reconcile:cap:{c.get('id')}:{rid}", "reconcile", "above-cap",
                                       f"{rid} ({v}) is above cap {c.get('id')} ({c['cap']}); bridge {c.get('bridge')}",
                                       rid, [rid, c.get("row")]))
    for cid, c in sorted((ch.get("cards") if isinstance(ch.get("cards"), dict) else {}).items()):
        for a in c.get("assumptions") or [] if isinstance(c, dict) else []:
            if isinstance(a, dict) and a.get("load_bearing") is True and a.get("status") == "untested":
                flags.append(_flag(f"assumption:{cid}:{a.get('id')}", "assumption",
                                   "regulatory" if a.get("regulatory") else "assumption", str(a.get("text")), cid))
    for m in majors(run, keys):
        flags.append(_flag(m["id"], m["origin"], "major", m["claim"], m["target"], m["rows"]))
    used = {d["source"].get("implied") for d in deltas(run, keys)
            if isinstance(d.get("source"), dict) and isinstance(d["source"].get("implied"), str)}
    for cid, c in sorted(dio.live_cards(run, keys).items()):
        if c.get("origin") == "implied" and cid not in used:
            flags.append(_flag(f"implied:{cid}", "implied", "implied-unused",
                               f"implied card {cid} is not used by any chain: use it or rebut it", cid))
    return flags


def m3_on_baseline(run, keys=None):
    """Gate (b)'s input (v1.3): M3 ruled `absent` against the consensus card, never against depth/chain.json, which
    the job that wrote the deltas also wrote (D9 d3: the chain had absorbed the departure). Read from M3's spec, as
    depth.py s_referees writes it: the consensus card among its inputs and the chain not."""
    keys = dio.keyed(run) if keys is None else keys
    j, cons = keys.get("referee:M3"), baseline(run, keys)
    ins = dio.spec(run, j).get("inputs") if j and cons else None
    return isinstance(ins, list) and f"depth/cards/{cons}.json" in ins and "depth/chain.json" not in ins


def m3_rulings(run, keys=None):
    keys = dio.keyed(run) if keys is None else keys
    j = keys.get("referee:M3")
    if not j or dio.job_state(run, j) != "complete":
        return {}
    return {r["delta"]: r for r in dio.load_dict(dio.ddir(run) / "referees" / f"{j}.json").get("rulings") or []
            if isinstance(r, dict) and isinstance(r.get("delta"), str)}


def predict_matches(run, keys=None):
    """{(delta, sample job): stated} from the complete predict-match job."""
    keys = dio.keyed(run) if keys is None else keys
    j = keys.get("depth:predict-match")
    if not j or dio.job_state(run, j) != "complete":
        return {}
    f = dio.load_dict(dio.ddir(run) / "predict-match" / f"{j}.json")
    return {(m["delta"], m["sample"]): m.get("stated") for m in f.get("matches") or []
            if isinstance(m, dict) and isinstance(m.get("delta"), str) and isinstance(m.get("sample"), str)}


def blocks(m, d, card_of):
    """Gate (f), v1.3 review: a MAJOR counts against delta d only when it disputes d, inside its own scope. It targets
    d (a MAJOR on a delta disputes it), or it targets d's card or another delta of that card and its `disputes` list
    names d. A MAJOR that agrees with d or is neutral to it lists none, and never blocks it, even when it argues from
    d's premise rows (D9 d2, d3). A MAJOR on another card, the consensus card included, never blocks d. Without a
    valid `disputes` list (a v1.2 file, or one written over a done job's), a missing stance means disputes: the MAJOR
    blocks d when it targets d or d's card, as v1.2 did (fail closed). card_of: {delta ID: its card}."""
    did, card, t = _target(d.get("id")), _target(d.get("card")), m["target"]
    if t == did:
        return True
    if not (t == card or card_of.get(t) == card):
        return False
    disp = m.get("disputes")
    if isinstance(disp, list) and all(isinstance(x, str) for x in disp):
        return did in {_target(x) for x in disp}
    return t == card


def gate(run, answers=None, keys=None):
    """The credited-departure gate (R1.12), per delta: conditions (a)-(f) and whether all hold. (b): M3 rules it
    absent from the consensus card (m3_on_baseline). (d): the three shared predict samples, given only the decision
    question and the consensus card, ran for every delta past (a), and none of their lists states it. (e): every
    premise row is a usable, verified evidence row (never a calc row). (f): no row-backed MAJOR that disputes the delta
    stands unrejected (blocks; M3's `major` ruling counts only with usable `major_rows`). answers: the flag answers to apply (default: every complete analyze:redteam job's)."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    led = dio.ledger(run)
    mat = dio.materiality(run)
    m3 = m3_rulings(run, keys)
    on_baseline = m3_on_baseline(run, keys)
    answers = merged_answers(run, keys) if answers is None else answers
    pm = predict_matches(run, keys)
    mj = majors(run, keys)
    samples = [keys.get(f"depth:predict:{n}") for n in range(1, PREDICTORS + 1)]
    done = [s for s in samples if s and dio.job_state(run, s) == "complete"]
    ds = deltas(run, keys)
    card_of = {_target(d.get("id")): _target(d.get("card")) for d in ds}
    out = []
    for d in ds:
        did = d.get("id")
        r = m3.get(did) or {}
        e = d.get("effect") if isinstance(d.get("effect"), dict) else {}
        prem = [x for x in d.get("premise_rows") or [] if isinstance(x, str)]
        cond = {
            "a": dio.credit_origin(d.get("origin")),
            "b": on_baseline and r.get("absent") is True,
            "c": r.get("material") is True and (e.get("kind") in ("flip", "bar") or (
                e.get("kind") == "number" and dio.num(e.get("change")) and abs(e["change"]) > mat)),
            "d": len(done) == PREDICTORS and all(pm.get((did, s)) is False for s in done),
            "e": bool(prem) and all(dio.usable(led, x) and dio.verified(led, x) and led[x].get("type") != "INFERENCE"
                                    for x in prem),
            # Conductor ruling 2026-11-25: red-team MAJORs count in (f) as well as referee ones (row-backed and rejectable, so stricter is the safe direction).
            # v1.3 reverses the earlier conductor ruling that a MAJOR on a card blocks all of that card's deltas: a
            # card-level MAJOR now blocks only the deltas its `disputes` list names (D9 failure analysis, finding 6;
            # v1.3 review C1, I1). A card MAJOR with no stance still blocks them all (fail closed).
            "f": not any(blocks(m, d, card_of) and standing(m, led, answers) for m in mj),
        }
        out.append({"id": did, "origin": d.get("origin"), "card": d.get("card"), "conditions": cond,
                    "credited": all(cond.values())})
    return out


def sweep2_failure(run, cid, led, keys=None):
    """'sweep2:<job>' when the card's complete second sweep leaves it failing B2 on rows: more than N funded direct
    competitors, each named on a usable row, across its two sweeps (screen b and sweep2); else None. It counts for a
    promoted card too, whose second sweep runs after the selection."""
    keys = dio.keyed(run) if keys is None else keys
    j = keys.get(f"sweep2:{cid}")
    if not j or dio.job_state(run, j) != "complete":
        return None
    names = set()
    for k in (f"screen:{cid}:b", f"sweep2:{cid}"):
        jj = keys.get(k)
        sw = (jobs._result(run_dir(run), jj) or {}).get("sweep") if jj and dio.job_state(run, jj) == "complete" else None
        for c in (sw.get("competitors") if isinstance(sw, dict) else None) or []:
            if isinstance(c, dict) and dio.usable(led, c.get("row")) and depth_rank.name_key(c.get("name")):
                names.add(depth_rank.name_key(c["name"]))
    return f"sweep2:{j}" if len(names) > depth_rank.frozen_n_x(run)[0] else None


def swap(run, keys=None):
    """depth/swap.json (R2 swap rule), at most one swap: the top card fails on a row-backed MAJOR (M4, M6 or the red
    team) that analyze:redteam did not reject with a row, or on its second sweep; or the re-deriver recommends the slot
    card unrejected. Then the slot card leads. If the slot card failed too and so did the top card, the next card in the
    order is promoted (its second sweep counts), only from the top card's tier (the same score in selection.json) and
    never below the consensus card's score; if none remains, the consensus card leads and the memo says so. A failed
    slot card with a sound top card leaves the top card leading. reasons ends with 'slot-failed:<its failures>' when the
    slot card failed and a swap was due."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    sel = dio.load_dict(dio.ddir(run) / "selection.json")
    if not sel:
        return {}
    led = dio.ledger(run)
    answers = merged_answers(run, keys)
    mj = majors(run, keys)
    top, slot = sel.get("top"), sel.get("slot")

    def failures(cid):
        out = [m["id"] for m in mj if m["target"] == cid and m["origin"] in ("referee:M4", "referee:M6", "redteam")
               and standing(m, led, answers)]
        sw = sweep2_failure(run, cid, led, keys)
        return out + [sw] if sw else out

    top_failed = failures(top) if top else []
    why = list(top_failed)
    j = keys.get("depth:rederive")
    if slot and j and dio.job_state(run, j) == "complete":
        p1 = dio.load_dict(dio.ddir(run) / "rederive" / f"{j}.phase1.json")
        if p1.get("card") == slot and not rejected(answers, "rederive:recommendation", led):
            why.append("rederive:recommendation")
    cons = sel.get("consensus")
    sc = sel.get("scores") if isinstance(sel.get("scores"), dict) else {}

    def score(cid):
        s = (sc.get(cid) or {}).get("score") if isinstance(sc.get(cid), dict) else None
        return s if isinstance(s, list) else None

    def in_tier(cid):  # the failed top card's tier, never below the consensus card
        s, floor = score(cid), score(cons)
        return s is not None and s == score(top) and (floor is None or s >= floor)

    slot_failed = failures(slot) if slot else []
    lead, promoted = top, None
    if why:
        if slot and not slot_failed:
            lead = slot
        elif top_failed:  # both cards failed; a failed slot card alone leaves the top card leading
            promoted = next((c for c in sel.get("order") or [] if c not in (top, slot, cons) and in_tier(c)
                             and not failures(c)), None)
            lead = promoted or cons
        if slot_failed:
            why.append(f"slot-failed:{','.join(slot_failed)}")
    return {"top": top, "slot": slot, "lead": lead, "swapped": lead != top, "reasons": why, "promoted": promoted,
            "slot_failures": slot_failed,
            "consensus_leads": bool(why) and lead == cons and top != cons}


def recommendation_change(run, keys=None):
    """How the final recommendation left the expert default, or None when it kept it (the memo's opening line, v1.3):
    the lead card (swap) is another card holding another position_id than the consensus card, or a complete depth-answer
    job (analyze:redteam or a retry) wrote `"expert_default": "changed"`. {"from": <consensus card>, "to": <the lead
    card, or the consensus card>, "by": ["rank:<card>" (the rank put it on top) or "swap:<card>" (the swap rule led
    with it), and/or "<answer key>:<job>"]}."""
    keys = dio.keyed(run) if keys is None else keys
    cons = baseline(run, keys)
    if not cons:
        return None
    cards = dio.live_cards(run, keys)
    sw = swap(run, keys)
    lead = sw.get("lead")
    by = []
    if lead and lead != cons:
        pos = (cards.get(lead) or {}).get("position_id")
        if pos is None or pos != (cards.get(cons) or {}).get("position_id"):
            by.append(f"{'swap' if sw.get('swapped') else 'rank'}:{lead}")  # what moved it: the swap rule or the rank
    for k in ANSWER_KEYS:
        j = keys.get(k)
        if j and dio.job_state(run, j) == "complete" and dio.load_dict(
                dio.ddir(run) / "answers" / f"{j}.json").get("expert_default") == "changed":
            by.append(f"{k}:{j}")
    return {"from": cons, "to": lead or cons, "by": by} if by else None


def hits(run, keys=None):
    """Per-origin counts (R1 'measure, don't assert'): cards, deltas, credited deltas, flags, selected cards and the
    lead, recomputed from the files on every call."""
    keys = dio.keyed(run) if keys is None else keys
    cards = dio.live_cards(run, keys)
    sel = dio.load_dict(dio.ddir(run) / "selection.json")
    g = gate(run, keys=keys)
    out = {}

    def bump(origin, k):
        o = out.setdefault(str(origin or "unknown"),
                           {"cards": 0, "deltas": 0, "credited": 0, "flags": 0, "selected": 0, "lead": 0})
        o[k] += 1
    for c in cards.values():
        bump(c.get("origin"), "cards")
    for x in g:
        bump(x["origin"], "deltas")
        if x["credited"]:
            bump(x["origin"], "credited")
    for f in build_flags(run, keys):
        bump(f["origin"], "flags")
    for cid in (sel.get("top"), sel.get("slot")):
        if cid in cards:
            bump(cards[cid].get("origin"), "selected")
    lead = swap(run, keys).get("lead")
    if lead in cards:
        bump(cards[lead].get("origin"), "lead")
    return {"origins": out, "credited": sorted(x["id"] for x in g if x["credited"])}


def quorum(run, keys=None):
    """('ok' | 'pending' | 'skipped', why): §7.1 quorums. Below quorum, once the step settled, the stage is skipped."""
    keys = dio.keyed(run) if keys is None else keys
    for name, prefix, need in (("consensus", "depth:consensus", 1), ("theses", "depth:thesis:", 3),
                               ("rank", "depth-rank:", 2), ("chain", "analyze:depth", 1)):
        ks = [k for k in keys if k.startswith(prefix)]
        states = [dio.key_state(run, k, keys) for k in ks]
        if states.count("complete") >= need:
            continue
        if not ks or "pending" in states:
            return "pending", f"{name} not settled"
        return "skipped", f"{name}: {states.count('complete')} complete, below the quorum of {need}"
    return "ok", ""


def consumption(run, keys=None):
    """consumed | pending | retry-due | void (trial) | not-consumed (owner run): R2's failure rule for analyze:redteam."""
    keys = dio.keyed(run) if keys is None else keys
    s = dio.key_state(run, ANSWER_KEYS[0], keys)
    if s == "complete":
        return "consumed"
    if s not in FAILED:
        return "pending"
    r = [dio.key_state(run, k, keys) for k in ANSWER_KEYS[1:]]
    if all(x == "complete" for x in r):
        return "consumed"
    if "absent" in r:
        return "retry-due"
    if any(x in FAILED for x in r):
        return "void" if dio.is_trial(run) else "not-consumed"
    return "pending"
