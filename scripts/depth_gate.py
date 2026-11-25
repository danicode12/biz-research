"""Derived depth state (blueprint v4 R1.12, R2, §7.1): the flags analyze:redteam must answer, the credited-departure
gate, the swap, the per-origin hits, the quorums, and whether the stage was consumed. Pure functions of the files on
disk: depth.py status writes them, so two calls in a row write the same bytes."""
import depth_io as dio
from common import run_dir

ANSWER_KEYS = ("analyze:redteam", "analyze:redteam:retry:1", "analyze:redteam:retry:2")
FAILED = ("failed", "blocked", "not_found")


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


def majors(run, keys=None):
    """Every MAJOR of the complete referees and the depth red team: [{"id", "origin", "target", "claim", "rows"}]."""
    keys = dio.keyed(run) if keys is None else keys
    out = []
    for _, j in sorted(dio.complete_keys(run, "referee:", keys).items()):
        f = dio.load_dict(dio.ddir(run) / "referees" / f"{j}.json")
        for m in f.get("majors") or []:
            if isinstance(m, dict):
                out.append({"id": f"referee:{f.get('failure_mode')}:{j}:{m.get('rank')}",
                            "origin": f"referee:{f.get('failure_mode')}", "target": m.get("target"),
                            "claim": str(m.get("claim")), "rows": [r for r in m.get("rows") or [] if isinstance(r, str)]})
    j = keys.get("redteam")
    if j and dio.job_state(run, j) == "complete":
        for n, m in enumerate(dio.load_dict(dio.ddir(run) / "redteam" / f"{j}.json").get("majors") or [], 1):
            if isinstance(m, dict):
                out.append({"id": f"redteam:{j}:{n}", "origin": "redteam", "target": m.get("target"),
                            "claim": str(m.get("claim")), "rows": [r for r in m.get("rows") or [] if isinstance(r, str)]})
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


def rejected(answers, fid, led):
    a = answers.get(fid)
    return (isinstance(a, dict) and a.get("status") == "rejected"
            and any(dio.usable(led, r) for r in a.get("rows") or []))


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
                   if isinstance(p, dict) and p.get("rule") != "unresolved"}
        for loser in sorted(set(winners) & used):
            flags.append(_flag(f"reconcile:loser:{loser}", "reconcile", "losing-row",
                               f"analysis/{a01}.md uses {loser}, which reconcile ranks below {winners[loser]}", loser,
                               [loser, winners[loser]]))
        for c in rec.get("caps") or []:
            for rid in sorted(set(c.get("applies_to") or []) & used):
                v = dio.value(led, rid)
                if v is not None and v > c["cap"]:
                    flags.append(_flag(f"reconcile:cap:{c['id']}:{rid}", "reconcile", "above-cap",
                                       f"{rid} ({v}) is above cap {c['id']} ({c['cap']}); bridge {c.get('bridge')}",
                                       rid, [rid, c.get("row")]))
    for cid, c in sorted((ch.get("cards") or {}).items()):
        for a in c.get("assumptions") or [] if isinstance(c, dict) else []:
            if isinstance(a, dict) and a.get("load_bearing") is True and a.get("status") == "untested":
                flags.append(_flag(f"assumption:{cid}:{a.get('id')}", "assumption",
                                   "regulatory" if a.get("regulatory") else "assumption", str(a.get("text")), cid))
    for m in majors(run, keys):
        flags.append(_flag(m["id"], m["origin"], "major", m["claim"], m["target"], m["rows"]))
    used = {(d.get("source") or {}).get("implied") for d in deltas(run, keys) if isinstance(d.get("source"), dict)}
    for cid, c in sorted(dio.live_cards(run, keys).items()):
        if c.get("origin") == "implied" and cid not in used:
            flags.append(_flag(f"implied:{cid}", "implied", "implied-unused",
                               f"implied card {cid} is not used by any chain: use it or rebut it", cid))
    return flags


def m3_rulings(run, keys=None):
    keys = dio.keyed(run) if keys is None else keys
    j = keys.get("referee:M3")
    if not j or dio.job_state(run, j) != "complete":
        return {}
    return {r.get("delta"): r for r in dio.load_dict(dio.ddir(run) / "referees" / f"{j}.json").get("rulings") or []
            if isinstance(r, dict)}


def predict_matches(run, keys=None):
    """{(delta, sample job): stated} from the complete predict-match job."""
    keys = dio.keyed(run) if keys is None else keys
    j = keys.get("depth:predict-match")
    if not j or dio.job_state(run, j) != "complete":
        return {}
    f = dio.load_dict(dio.ddir(run) / "predict-match" / f"{j}.json")
    return {(m.get("delta"), m.get("sample")): m.get("stated") for m in f.get("matches") or [] if isinstance(m, dict)}


def gate(run, answers=None, keys=None):
    """The credited-departure gate (R1.12), per delta: conditions (a)-(f) and whether all hold. answers: the flag
    answers to apply (default: every complete analyze:redteam job's)."""
    run = run_dir(run)
    keys = dio.keyed(run) if keys is None else keys
    led = dio.ledger(run)
    mat = dio.materiality(run)
    m3 = m3_rulings(run, keys)
    answers = merged_answers(run, keys) if answers is None else answers
    pm = predict_matches(run, keys)
    mj = majors(run, keys)
    out = []
    for d in deltas(run, keys):
        did = d.get("id")
        r = m3.get(did) or {}
        e = d.get("effect") if isinstance(d.get("effect"), dict) else {}
        samples = [keys.get(f"depth:predict:{did}:{n}") for n in (1, 2, 3)]
        done = [s for s in samples if s and dio.job_state(run, s) == "complete"]
        prem = [x for x in d.get("premise_rows") or [] if isinstance(x, str)]
        cond = {
            "a": dio.credit_origin(d.get("origin")),
            "b": r.get("absent") is True,
            "c": r.get("material") is True and (e.get("kind") in ("flip", "bar") or (
                e.get("kind") == "number" and dio.num(e.get("change")) and abs(e["change"]) > mat)),
            "d": len(done) == 3 and all(pm.get((did, s)) is False for s in done),
            "e": bool(prem) and all(dio.verified(led, x) for x in prem),
            "f": r.get("major") is False and not any(
                m["target"] == did and any(dio.usable(led, x) for x in m["rows"]) and not rejected(answers, m["id"], led)
                for m in mj),
        }
        out.append({"id": did, "origin": d.get("origin"), "card": d.get("card"), "conditions": cond,
                    "credited": all(cond.values())})
    return out


def swap(run, keys=None):
    """depth/swap.json (R2 swap rule), at most one swap: the top card fails on a row-backed MAJOR (M4, M6 or the red
    team) that analyze:redteam did not reject with a row, or the re-deriver recommends the slot card unrejected. Then
    the slot card leads; if it failed too, the next card in the order is promoted; if none remains, the consensus card
    leads and the memo says so."""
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
        return [m["id"] for m in mj if m["target"] == cid and m["origin"] in ("referee:M4", "referee:M6", "redteam")
                and any(dio.usable(led, x) for x in m["rows"]) and not rejected(answers, m["id"], led)]

    why = failures(top) if top else []
    j = keys.get("depth:rederive")
    if slot and j and dio.job_state(run, j) == "complete":
        p1 = dio.load_dict(dio.ddir(run) / "rederive" / f"{j}.phase1.json")
        if p1.get("card") == slot and not rejected(answers, "rederive:recommendation", led):
            why.append("rederive:recommendation")
    lead, promoted = top, None
    if why:
        if slot and not failures(slot):
            lead = slot
        else:
            promoted = next((c for c in sel.get("order") or [] if c not in (top, slot, sel.get("consensus"))
                             and not failures(c)), None)
            lead = promoted or sel.get("consensus")
    return {"top": top, "slot": slot, "lead": lead, "swapped": lead != top, "reasons": why, "promoted": promoted,
            "consensus_leads": bool(why) and lead == sel.get("consensus") and top != sel.get("consensus")}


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
