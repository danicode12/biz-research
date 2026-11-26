"""A small depth-stage run for the depth tests: carried prior rows, web rows, one internal row, calc rows and a plan
with depth v1, plus stubs that write what each depth job leaves behind. No client names."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import calc
import depth_io as dio
import jobs
import merge

TEXT = ("Commercial termite work in the metro was 4.0 million in 2025. Residential termite work was 6.0 million in "
        "2025. Firm Q won a 0.9 million school termite contract in 2025. Commercial buyers pay in 60 days. A newer "
        "survey says commercial termite work was 2.5 million in 2025. Drywood treatments grew 12 percent in 2025. "
        "2 firms offer drywood tenting in the metro. Condominium boards paid 0.3 million for termite inspections in 2025.")
INTERNAL = "Owner notes: our commercial termite revenue in 2025 was 0.4 million."
# plan.json as run_init.py checklist writes it for a depth plan (Plan A's flag keys)
PLAN = {"tier": "deep", "wave_cap": 8, "usage_per_job": 1.0, "carry": None, "gap_cap": 40, "depth": "v1",
        "models": {"default": "claude-opus-5-5", "roles": {}, "fable_session": False}, "firecrawl": "off",
        "question_types": ["decision", "market"], "materiality": 25.0}
DECISION_FIRST = ("D1", "D2", "D3", "D4", "Q1")  # decision + market: first group; Q2 is the second


def row(rid, claim, value, unit, quote, origin, typ="FACT", url="https://stats.example/t", snap="sources/a.txt",
        as_of="2025-12"):
    return {"id": rid, "job": rid.rsplit("-", 1)[0], "item": "K03", "claim": claim, "type": typ, "state": "found",
            "value": value, "unit": unit, "quote": quote, "url": url, "locator": "p1", "publisher": origin,
            "origin": origin, "reliability": "B", "snapshot": snap, "as_of": as_of, "geo": "metro"}


PRIOR = [  # carried from the earlier run: local/prior-ids.json
    row("c01-001", "Commercial termite work in the metro, 2025", 4.0, "USD million",
        "Commercial termite work in the metro was 4.0 million in 2025", "survey-a"),
    row("c01-002", "Residential termite work in the metro, 2025", 6.0, "USD million",
        "Residential termite work was 6.0 million in 2025", "survey-a"),
    row("c01-003", "Firm Q won a school termite contract, 2025", 0.9, "USD million",
        "Firm Q won a 0.9 million school termite contract in 2025", "registry"),
]
WEB = [
    row("c02-001", "Commercial buyers pay in 60 days", 60, "days", "Commercial buyers pay in 60 days", "trade-assoc"),
    row("c02-002", "Commercial termite work in the metro, 2025 (newer survey)", 2.5, "USD million",
        "A newer survey says commercial termite work was 2.5 million in 2025", "survey-b"),
    row("c02-003", "Drywood treatments grew 12 percent in 2025", 12, "%", "Drywood treatments grew 12 percent in 2025",
        "survey-b"),
    row("c02-004", "2 firms offer drywood tenting in the metro", 2, "firms", "2 firms offer drywood tenting in the metro",
        "directory", typ="CLAIM"),
]
INTERNAL_ROW = row("d01-001", "Owner's commercial termite revenue, 2025", 0.4, "USD million",
                   "our commercial termite revenue in 2025 was 0.4 million", "owner notes",
                   url="https://internal.owner.invalid/notes", snap="sources/b.txt")
SCREEN_ROWS = {  # (claim, value, unit, quote) a screen job may capture; every quote is in TEXT
    "spend": ("Condominium boards paid for termite inspections, 2025", 0.3, "USD million",
              "Condominium boards paid 0.3 million for termite inspections in 2025"),
    "terms": ("Commercial buyers pay in 60 days", 60, "days", "Commercial buyers pay in 60 days"),
    "drywood": ("Drywood treatments grew 12 percent in 2025", 12, "%", "Drywood treatments grew 12 percent in 2025"),
}


def write(run, rel, obj):
    p = Path(run) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


def make_run(d, qtypes=("decision", "market"), arm=None, prior=True):
    run = Path(d) / "research" / "2026-11-24-depth"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "searchlog", "deliverables", "local", "depth"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    (run / "sources" / "a.txt").write_text(TEXT)
    (run / "sources" / "b.txt").write_text(INTERNAL)
    write(run, "checklist.json", [{"id": "K03", "mandatory": True, "text": "market", "status": "open"}])
    write(run, "plan.json", {**PLAN, "question_types": list(qtypes)})
    write(run, "PLAN.md", "# Plan\n**Tier:** Deep\n")
    (run / "log.jsonl").touch()
    for jid, rows in (("c01", PRIOR), ("c02", WEB), ("d01", [INTERNAL_ROW])):
        write(run, f"evidence/{jid}.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        write(run, f"jobs/{jid}.json", {"id": jid, "type": "datapull" if jid == "d01" else "collect", "key": f"seed:{jid}"})
        write(run, f"jobs/{jid}.done", jobs.spec_hash(run, jid))
    if prior:  # as carry --deep writes it: the carried rows and jobs
        write(run, "local/prior-ids.json", {"source": "2026-11-08-old", "rows": [r["id"] for r in PRIOR], "jobs": ["c01"]})
    ids = [r["id"] for r in PRIOR + WEB]
    write(run, "jobs/v01.json", {"id": "v01", "type": "verify", "claims": ids, "lenses": ["refetch"], "key": "seed:v01"})
    write(run, "jobs/v01.done", jobs.spec_hash(run, "v01"))
    write(run, "verification/v01.verdicts.jsonl",
          "".join(json.dumps({"id": i, "verdict": "supported", "lens": "refetch"}) + "\n" for i in ids))
    merge.merge(run)
    calc.calc(run, ["c01-002"], "a*0.1", "Residential termite value at a 10% share", unit="USD million")  # calc-001
    calc.calc(run, ["c01-001"], "a*0.1", "Commercial termite value at a 10% share", unit="USD million")  # calc-002
    calc.calc(run, ["c02-001"], "a/30", "Months of receivables per invoice", unit="months")  # calc-003
    merge.merge(run)
    if arm:
        dio.dump(run / "depth" / "arm.json", arm)
    return run


def _files(files, jid):
    return files(jid) if callable(files) else dict(files or {})


def seed_done(run, jtype, spec, files=None, status="complete", result=None):
    """A job marked done WITHOUT validation: a prerequisite that another job's check reads."""
    jid = jobs.new_job(run, jtype, spec)
    for rel, obj in _files(files, jid).items():
        write(run, rel, obj)
    res = {"status": status, "outputs": [], **({"routes": ["stub"]} if status == "blocked" else {}), **(result or {})}
    write(run, f"jobs/{jid}.result.json", res)
    write(run, f"jobs/{jid}.done", jobs.spec_hash(run, jid))
    return jid


def seed_failed(run, jtype, spec):
    jid = jobs.new_job(run, jtype, spec)
    jobs.fail(run, jid, "stub: failed after 3 attempts")
    return jid


def finish(run, jtype, spec, files=None, result=None):
    """Create a job, write what its agent would, and validate it as mark-done does: (job ID, ok, reason)."""
    jid = jobs.new_job(run, jtype, spec)
    fs = _files(files, jid)
    for rel, obj in fs.items():
        write(run, rel, obj)
    outs = [r for r in fs if r.startswith(("depth/", "analysis/", "verification/", "deliverables/"))]
    write(run, f"jobs/{jid}.result.json", {"status": "complete", "outputs": outs, "searches": ["stub query"],
                                           **(result or {})})
    ok, why = jobs.validate(run, jid)
    return jid, ok, why


def consensus_card(cid, **over):
    c = {"card": cid, "origin": "consensus", "position_id": "enter-commercial",
         "decision": "Enter commercial termite work in the metro within 12 months",
         "size": {"value": "about 2.5 to 4.0 million a year", "rows": ["c01-001", "c02-002"]},
         "timing": "start in 2027 Q1, after the school bid cycle",
         "conditions": ["two school contracts won by 2027 Q3"],
         "mechanism": [{"step": "commercial demand is 2.5 to 4.0 million a year", "rows": ["c01-001", "c02-002"]},
                       {"step": "non-incumbents win school work", "rows": ["c01-003"]}],
         "claims": [{"id": "C1", "claim": "commercial demand is 2.5 to 4.0 million a year", "rows": ["c01-001", "c02-002"]},
                    {"id": "C2", "claim": "buyers pay on normal terms", "rows": ["c02-001"]}],
         "universe": {"geo": "metro", "period": "2025", "measure": "revenue", "entity": "commercial buyers"},
         "players": ["Firm Q"]}
    c.update(over)
    return c


def thesis_card(cid, direction, cons_id, **over):
    c = {"card": cid, "origin": f"thesis:{direction}", "direction": direction, "position_id": f"{direction}-position",
         "title": f"{direction} thesis", "decision": "Grow residential and drywood termite work instead",
         "mechanism": [{"step": "residential work is larger", "rows": ["c01-002"]},
                       {"step": "drywood demand grows", "rows": ["c02-003"]}],
         "attack": [{"claim": "C1", "rows": ["c02-002"]}],
         "discriminating_check": {"check": "compare residential and commercial work on one 2025 survey", "rival": cons_id},
         "kill_test": "residential work under 3 million in the newer survey",
         "first_unjustified_step": "that the firm wins drywood tenting work against 2 firms",
         "local_bearing": "none", "control": {"name": "Firm R", "why": "tried residential drywood and quit"},
         "universe": {"geo": "metro", "period": "2025", "measure": "revenue", "entity": "residential buyers"}}
    c.update(over)
    return c


def discovery_extras():
    """What a discovery card adds: its capability row (bar B1) and pending business fields."""
    return {"capability_row": "c02-003", "pending": {"demand": "screen c", "universe": "screen c", "price": "screen c",
                                                     "fundraising": "screen d"}}


def inherited_card(cid, cons_id):
    c = thesis_card(cid, "else", cons_id, origin="inherited", position_id="carried-commercial")
    del c["direction"]
    return c


def implied_card(cid):
    return thesis_card(cid, "else", "", origin="implied", attack=[], position_id="implied-drywood",
                       discriminating_check={"check": "drywood growth against residential size", "rival": ""})


def seed_cards(run, directions=("else",)):
    """A done consensus card and done thesis cards: (consensus ID, [thesis IDs])."""
    cons = seed_done(run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                     lambda j: {f"depth/cards/{j}.json": consensus_card(j)})
    ths = [seed_done(run, "strategist", {"mode": "thesis", "direction": d, "key": f"depth:thesis:{d}"},
                     lambda j, d=d: {f"depth/cards/{j}.json": thesis_card(j, d, cons)}) for d in directions]
    return cons, ths


def delta(did, card, origin="thesis:else", kind="flip", change=None, rows=("c02-003",), source=None):
    e = {"kind": kind}
    if change is not None:
        e["change"] = change
    if kind == "bar":
        e["bar"] = "D1"
    d = {"id": did, "card": card, "origin": origin, "claim": "drywood growth outweighs commercial size",
         "question": "Which termite segment in the metro grows fastest?", "premise_rows": list(rows), "effect": e}
    if source:
        d["source"] = source
    return d


def assumption(aid="A1", status="untested", load_bearing=True, regulatory=False, rows=()):
    return {"id": aid, "text": "drywood tenting needs no new license", "falsifier": "a rule requiring a fumigation license",
            "status": status, "load_bearing": load_bearing, "regulatory": regulatory, "rows": list(rows)}


def chain_files(cons, slot, deltas=None, assumptions=(), headline=60):
    step = lambda t, r: {"step": t, "rows": [r]}  # noqa: E731
    cards = {cons: {"origin": "consensus", "chain": [step("commercial demand is 4.0 million", "c01-001")],
                    "weakest": ["demand size", "win rate"], "assumptions": []},
             slot: {"origin": "thesis:else", "chain": [step("residential work is 6.0 million", "c01-002"),
                                                       step("drywood grows 12 percent", "c02-003")],
                    "weakest": ["share", "drywood capacity"], "assumptions": list(assumptions)}}
    return {"depth/chain.json": {"cards": cards, "consensus": cons, "headline": {"card": cons, "probability": headline}},
            "depth/delta.json": {"deltas": [delta("d1", slot)] if deltas is None else list(deltas)}}


def seed_chain(run, cons, slot, deltas=None, assumptions=(), headline=60):
    dio.dump(run / "depth" / "selection.json", {"top": cons, "slot": slot, "consensus": cons, "order": [cons, slot]})
    return seed_done(run, "analyze", {"mode": "chain", "key": "analyze:depth"},
                     chain_files(cons, slot, deltas, assumptions, headline))


def ruling(did, absent=True, material=True, major=False):
    return {"delta": did, "absent": absent, "material": material, "major": major, "why": "stub"}


def referee_inputs(run, fm):
    """A referee's inputs as depth.py s_referees specs them: M3 reads the consensus card in place of the chain."""
    if fm == "M3":
        return [f"depth/cards/{dio.keyed(run).get('depth:consensus')}.json", "depth/delta.json", "depth/selection.json"]
    return ["depth/chain.json", "depth/delta.json", "depth/selection.json"]


def seed_referee(run, fm, rulings=(), majors=(), inputs=None):
    body = {"failure_mode": fm, "majors": list(majors), **({"rulings": list(rulings)} if fm == "M3" else {})}
    return seed_done(run, "redteam", {"mode": "referee", "failure_mode": fm, "key": f"referee:{fm}",
                                      "inputs": referee_inputs(run, fm) if inputs is None else list(inputs)},
                     lambda j: {f"depth/referees/{j}.json": body})


IMPLICATIONS = ["commercial work stays the larger market", "school bids decide the timing"]


def seed_predict(run, dids, stated=(False, False, False)):
    """The three shared predict samples (keys depth:predict:<n>, as gate (d) reads them) and one predict-match job
    ruling each delta in dids (one ID or a list) against each sample, stated as `stated` says per sample."""
    dids = [dids] if isinstance(dids, str) else list(dids)
    samples = [seed_done(run, "redteam", {"mode": "predict", "key": f"depth:predict:{n}", "question": "q"},
                         lambda j: {f"depth/predict/{j}.json": {"question": "q", "implications": IMPLICATIONS}})
               for n in range(1, len(stated) + 1)]
    seed_done(run, "judge", {"mode": "predict-match", "key": "depth:predict-match",
                             "pairs": [{"delta": d, "sample": s} for d in dids for s in samples]},
              lambda j: {f"depth/predict-match/{j}.json": {"matches": [
                  {"delta": d, "sample": s, "stated": st, "quote": IMPLICATIONS[0] if st else ""}
                  for d in dids for s, st in zip(samples, stated)]}})
    return samples


def credited_stage(run):
    """Consensus and an 'else' thesis, a chain whose delta d1 passes every gate condition: (consensus, thesis)."""
    cons, (th,) = seed_cards(run)
    seed_chain(run, cons, th)
    seed_referee(run, "M3", [ruling("d1")])
    seed_predict(run, "d1")
    return cons, th


def seed_screen(run, cid, group, rows=(), sweep=None, queries=()):
    """A done screen job (group 'sweep2' makes the second sweep) with evidence rows from SCREEN_ROWS keys."""
    key = f"sweep2:{cid}" if group == "sweep2" else f"screen:{cid}:{group}"

    def files(j):
        out = {}
        if rows:
            out[f"evidence/{j}.jsonl"] = "".join(json.dumps(row(f"{j}-{n:03d}", *SCREEN_ROWS[k], "screen")) + "\n"
                                                 for n, k in enumerate(rows, 1))
        if queries:
            out[f"searchlog/{j}.tsv"] = "tool\tlang\tquery\tresults\tkept\n" + "".join(
                f"websearch\ten\t{q}\t10\t1\n" for q in queries)
        return out
    jid = seed_done(run, "collect", {"question": "screen", "key": key, "card": cid, "group": group,
                                     **({"sweep": True} if sweep is not None else {})},
                    files, result={"sweep": sweep} if sweep is not None else None)
    merge.merge(run)
    return jid


def sweep_block(families=4, found=("Firm Q", "Firm R"), competitors=()):
    fams = {f: [f"{f} query"] for f in dio.SWEEP_FAMILIES[:families]}
    return {"families": fams, "found_names": list(found), "competitors": [{"name": c, "row": ""} for c in competitors]}


def sweep_queries(families=4):
    return [f"{f} query" for f in dio.SWEEP_FAMILIES[:families]]


def passing(bars, rows=("c01-001", "calc-002")):
    """Passing verdicts; D2 also names its win row (a non-incumbent's win within 24 months)."""
    return {b: {"pass": True, "rows": list(rows), "why": "stub", **({"win_row": "c01-003"} if b == "D2" else {})}
            for b in bars}


def placement(cid, bars, order=1, holds=(), b0=False, below=()):
    return {"card": cid, "bars": {**bars, "B0": {"certifies_control": b0, "rows": ["c02-001"] if b0 else [],
                                                "why": "stub"}},
            "order": order, "attack_holds": [{"claim": c, "holds": True, "rows": list(r)} for c, r in holds],
            "below_consensus_rows": list(below), "why": "stub"}


def seed_rank(run, judges):
    """Three depth-rank jobs; judges is a list (one per judge) of placement lists. None marks a failed judge."""
    out = []
    for n, pl in enumerate(judges, 1):
        if pl is None:
            out.append(seed_failed(run, "judge", {"mode": "depth-rank", "key": f"depth-rank:{n}"}))
        else:
            out.append(seed_done(run, "judge", {"mode": "depth-rank", "key": f"depth-rank:{n}"},
                                 lambda j, pl=pl: {f"depth/rank/{j}.json": {"placements": pl}}))
    return out


def seed_a01(run, text="# Analysis\nCommercial demand is 4.0 million [c01-001].\n"):
    return seed_done(run, "analyze", {"key": "analyze", "xlsx": False}, lambda j: {f"analysis/{j}.md": text})
