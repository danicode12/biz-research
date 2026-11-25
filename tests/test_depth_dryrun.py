"""Depth stage dry run (D8, D9 stub part): stub agents drive the real scripts through every recipe step of
references/engine.md §4.1b, with a kill and resume mid-stage, a failed analyze:redteam and its split retry; a trial
whose retry fails is void and never launches a writer, an owner run ships a memo the grader accepts (T13)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth
import depth_cards
import depth_fixture as fx
import depth_gate
import depth_io as dio
import depth_memo
import jobs
import merge

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer, independent survey"}],
       "losing": ["c01-001"], "caps": [], "claims_check": []}
PASS = {**fx.passing(fx.DECISION_FIRST), "Q2": {"pass": True, "rows": ["calc-002"], "why": "ties to the total"}}
NA = {**fx.passing(fx.DECISION_FIRST), "Q2": {"na": True, "rows": ["calc-001"], "why": "not a commercial card"}}
MEMO = ("# Termite growth\n\n_Run dry._\n\n## Answer\nGrow residential and drywood work before commercial entry "
        "[delta:d1]: drywood treatments grew 12% [c02-003], and that mechanism outruns commercial work of 2.5 to "
        "4.0 million [c01-001, c02-002].\n\n## Residue\n- Supersession and program status not swept.\n")


def create(run, step):
    out = depth.specs(run, step)
    lines = [json.loads(x) for x in Path(out["file"]).read_text().splitlines() if x.strip()]
    return [jobs.new_job(run, out["type"], s) for s in lines]


class Stubs:
    """What each depth agent leaves behind: the files its mode's check reads, then result.json."""

    def __init__(self, run):
        self.run = run

    def __call__(self, jid):
        spec = dio.spec(self.run, jid)
        files = getattr(self, spec.get("mode", spec["type"]).replace("-", "_"))(jid, spec)
        for rel, obj in files.items():
            fx.write(self.run, rel, obj)
        outs = [r for r in files if r.startswith(("depth/", "analysis/", "verification/"))]
        fx.write(self.run, f"jobs/{jid}.result.json", {"status": "complete", "outputs": outs, "searches": ["stub"]})

    def cons(self):
        return dio.consensus(self.run)[0]

    def collect(self, jid, spec):
        kind = {"a": "drywood", "e": "terms"}.get(spec.get("group"), "spend")
        return {f"evidence/{jid}.jsonl": json.dumps(fx.row(f"{jid}-001", *fx.SCREEN_ROWS[kind], "screen")) + "\n"}

    def reconcile(self, jid, spec):
        return {"depth/reconcile.json": REC, "depth/reconcile.md": "c02-002 wins over the carried c01-001."}

    def consensus(self, jid, spec):
        return {f"depth/cards/{jid}.json": fx.consensus_card(jid)}

    def inherited(self, jid, spec):
        return {f"depth/cards/{jid}.json": fx.inherited_card(jid, self.cons())}

    def thesis(self, jid, spec):
        over = {}
        if spec["direction"] == "folder-blind":
            over["mechanism"] = [{"step": "drywood grows", "rows": ["c02-003"]}, {"step": "buyers pay", "rows": ["c02-001"]}]
        return {f"depth/cards/{jid}.json": fx.thesis_card(jid, spec["direction"], self.cons(), **over)}

    def calc(self, jid, spec):
        cards = [c for c, x in dio.live_cards(self.run).items() if x.get("origin") != "implied"]
        return {"depth/calc.json": {"cards": {c: {"value": "calc-001", "ev": "calc-002"} for c in cards}}}

    def depth_rank(self, jid, spec):
        led, cons = dio.ledger(self.run), self.cons()
        pl, n = [fx.placement(cons, PASS, order=1)], 2
        for cid, c in sorted(dio.live_cards(self.run).items()):
            if cid != cons and c.get("origin") != "implied":
                own = sorted(dio.own_rows(self.run, cid, led))
                order = 2 if c.get("direction") == "else" else (n := n + 1)
                pl.append(fx.placement(cid, NA, order=order, holds=[("C1", own)], below=own))
        return {f"depth/rank/{jid}.json": {"placements": pl}}

    def deepen_rows(self, jid, spec):
        imps = [{"id": f"I{n}", "claim": f"implication {n}", "rows": ["c01-002", "c02-003"],
                 "decision_effect": "favours drywood", "used_by": None} for n in range(1, 6)]
        return {"depth/deepen-rows.json": {"origin": "deepen:rows", "implications": imps, "implied": [f"{jid}-i1"]},
                f"depth/cards/{jid}-i1.json": fx.implied_card(f"{jid}-i1")}

    def chain(self, jid, spec):
        sel = dio.load_dict(self.run / "depth" / "selection.json")
        own = sorted(dio.own_rows(self.run, sel["slot"], dio.ledger(self.run)))[0]  # a screen row: no verdict yet
        return fx.chain_files(sel["consensus"], sel["slot"], deltas=[fx.delta("d1", sel["slot"], rows=(own,))],
                              assumptions=[fx.assumption(regulatory=True)])

    def verify(self, jid, spec):
        lines = [{"id": c, "verdict": "supported", "lens": lens, "why": "stub"} for c in spec["claims"]
                 for lens in spec.get("lenses") or []]
        return {f"verification/{jid}.verdicts.jsonl": "".join(json.dumps(x) + "\n" for x in lines)}

    def referee(self, jid, spec):
        fm = spec["failure_mode"]
        return {f"depth/referees/{jid}.json": {"failure_mode": fm, "majors": [],
                                               **({"rulings": [fx.ruling("d1")]} if fm == "M3" else {})}}

    def depth_redteam(self, jid, spec):
        """As the section asks: read every input, then the inventory's rows with the units that cite them, delta.json's
        IDs and two passages of the analysis."""
        target = depth_cards.redteam_target(self.run, spec)
        text = (self.run / target).read_text()
        inv = depth_cards.redteam_inventory(text)
        rows = list(dict.fromkeys(inv["answer_rows"] + inv["cited_rows"]))[:max(inv["min_entries"],
                                                                               len(inv["answer_rows"]))]
        measured = [{"cited": r, "line": "measured: survey / treatments / metro firms / none / 40",
                     "used": depth_cards.citing_units(text, r)[0], "mismatch": False} for r in rows]
        lines = [x for x in (" ".join(u.split()) for u in depth_cards._units(text)) if len(x.split()) >= 8]
        ans = [x for x in (" ".join(u.split()) for u in depth_cards._units(depth_cards.answer_section(text)))
               if len(x.split()) >= 8]
        deltas = [d["id"] for d in dio.load_dict(self.run / "depth" / "delta.json").get("deltas") or []]
        return {f"analysis/{jid}.redteam.md": "# Red team\nPremortem.",
                f"depth/redteam/{jid}.json": {
                    "read": list(spec["inputs"]), "deltas": deltas, "quotes": [ans[0], lines[-1]],
                    "headline": {"probability": 55, "line": "55% that the lead option meets the win condition"},
                    "power": [{"line": "two school contracts can separate go from no-go", "separates": True}],
                    "measured": measured, "majors": []}}

    def predict(self, jid, spec):
        return {f"depth/predict/{jid}.json": {"question": spec["question"],
                                              "implications": ["commercial work stays the larger market"]}}

    def predict_match(self, jid, spec):
        return {f"depth/predict-match/{jid}.json": {"matches": [{**p, "stated": False} for p in spec["pairs"]]}}

    def rederive(self, jid, spec):
        bare = dio.load_dict(self.run / "depth" / "chain-bare.json")["statements"]
        return {f"depth/rederive/{jid}.phase1.json": {"recommendation": "enter commercial", "card": self.cons(),
                                                      "probability": 60},
                f"depth/rederive/{jid}.json": {"reproofs": [{"id": s["id"], "proved": True, "why": "rows hold"}
                                                            for s in bare]}}

    def depth_answer(self, jid, spec):
        grp = spec["flags"]
        flags = [f for f in depth_gate.build_flags(self.run) if grp == "all" or depth_gate.group(f) == grp]
        text = f"# {jid}\n"
        if grp in ("all", "referee"):
            text += "## Beyond the expert default\n- [delta:d1] drywood growth outruns commercial size [c02-003].\n"
        if grp in ("all", "local"):
            text += "## Where local and web evidence disagree\n- c02-002 wins over c01-001.\n"
        return {f"analysis/{jid}.md": text, f"depth/answers/{jid}.json": {"expert_default": "kept", "answers": [
            {"flag": f["id"], "status": "fixed", "note": "answered in the analysis"} for f in flags]}}


class DepthDryRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.agent = Stubs(self.run)
        # every real run has BRIEF.md (a run_init template), and the depth red team reads it (D9 rerun 1)
        fx.write(self.run, "BRIEF.md", "# Brief\n- **Decision this research feeds:** enter commercial termite work?\n")
        fx.seed_a01(self.run, "# Analysis\n\n## Answer\nEnter commercial work: commercial demand is 4.0 million a year "
                              "[c01-001].\n\n## Evidence\n- Drywood treatments in the metro grew 12% last year "
                              "(c02-003).\n")

    def tearDown(self):
        self.tmp.cleanup()

    def wave(self, ids, fail=()):
        for j in ids:
            if j in fail:
                jobs.fail(self.run, j, "stub: failed after 3 attempts")
                continue
            self.agent(j)
            ok, why = jobs.validate(self.run, j)
            self.assertTrue(ok, f"{j} {dio.spec(self.run, j).get('mode')}: {why}")
        merge.merge(self.run)
        return depth.status(self.run)

    def step(self, name, fail=()):
        ids = create(self.run, name)
        self.wave(ids, fail)
        return ids

    def through_answer(self, redteam_blocked=False):
        for name in ("reconcile", "consensus", "inherited", "theses"):
            self.step(name)
        self.assertEqual(len(dio.live_cards(self.run)), 6)  # consensus, inherited and four theses
        screens = create(self.run, "screens")
        self.assertEqual(len(screens), 12)  # six cards, groups a and e each (a decision question)
        self.wave(screens[:5])
        self.assertEqual(create(self.run, "screens"), screens)  # killed mid-step: the rerun reuses every job
        self.assertIn("waiting for sweep2", depth.ready(self.run, "calc"))
        v = jobs.new_job(self.run, "verify", {"claims": [f"{screens[0]}-001"], "lenses": ["refetch"]})
        self.wave(screens[5:])
        self.assertIn("verify jobs are pending", depth.ready(self.run, "calc"))
        jobs.fail(self.run, v, "stub")
        self.assertEqual(self.step("sweep2"), [])  # a decision question has no sweeps
        for name in ("calc", "rank"):
            self.step(name)
        sel = dio.load_dict(self.run / "depth" / "selection.json")
        self.assertEqual(dio.live_cards(self.run)[sel["slot"]]["direction"], "else")
        self.assertEqual(sel["top"], dio.consensus(self.run)[0])
        for name in ("deepen", "implied-screens", "chain"):
            self.step(name)
        st = depth.status(self.run)  # the premise row has no verdict yet: the steps after the chain wait for it
        self.assertEqual(len(st["verify_ids"]), 1)
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["e"])  # gate (e): no verdict, no credit
        self.assertIn("premise rows not sent to verification yet", depth.ready(self.run, "flags"))
        self.wave(jobs.verify_batches(self.run, extra=st["verify_ids"]))  # engine.md §4.1b step 3, after the chain
        self.assertEqual(depth.status(self.run)["verify_ids"], [])
        self.assertTrue(depth_gate.gate(self.run)[0]["conditions"]["e"])
        for name in ("flags", "referees", "redteam", "predict", "predict-match", "rederive"):
            if name == "redteam" and redteam_blocked:  # review I4: refused its analysis once, then sent back
                (rt,) = create(self.run, "redteam")
                fx.write(self.run, f"jobs/{rt}.result.json",
                         {"status": "blocked", "routes": ["analysis/a02.md: refused: auto mode classifier"]})
                self.assertTrue(jobs.validate(self.run, rt)[0])
                st = depth.status(self.run)
                self.assertEqual((st["redteam_blocked"]["retry"], dio.job_state(self.run, rt)), ("sent back", "pending"))
                self.assertEqual(depth.ready(self.run, "answer"), "waiting for redteam, predict-match, rederive")
                self.wave([rt])
                self.assertIsNone(depth.status(self.run)["redteam_blocked"])
                continue
            self.step(name)
        self.assertEqual(len(dio.complete_keys(self.run, "depth:predict:")), 3)
        self.assertEqual({f["origin"] for f in depth_gate.build_flags(self.run)}, {"reconcile", "assumption", "implied"})
        rt = dio.keyed(self.run)["redteam"]  # §4 step 2: the red team's evidence checks run before the answer
        check = jobs.new_job(self.run, "collect", {"question": "red-team check", "key": f"redteam:{rt}:1", "items": []})
        self.assertIn(f"the red team's evidence checks are pending ({check})", depth.ready(self.run, "answer"))
        self.wave([check])
        (self.run / "depth" / "flags.json").unlink()
        (answer,) = create(self.run, "answer")
        self.assertTrue((self.run / "depth" / "flags.json").exists())  # specs answer refreshes what the agent reads
        self.wave([answer], fail=[answer])
        self.assertEqual(depth.status(self.run)["consumption"], "retry-due")
        return answer

    def test_owner_run_retries_once_and_ships(self):
        self.through_answer(redteam_blocked=True)
        self.step("retry")
        st = depth.status(self.run)
        self.assertEqual((st["consumption"], st["credited"], st["lead"]), ("consumed", ["d1"], dio.consensus(self.run)[0]))
        hits = dio.load_dict(self.run / "depth" / "hits.json")
        self.assertEqual(hits["origins"]["thesis:else"]["credited"], 1)
        premise = depth_gate.deltas(self.run)[0]["premise_rows"][0]  # the verified screen row d1 stands on
        fx.write(self.run, "deliverables/memo.md", MEMO.replace("[c02-003]", f"[c02-003, {premise}]"))
        self.assertEqual(depth_memo.memo_problems(self.run, self.run / "deliverables" / "memo.md"), [])
        replay = [{"cited": m["cited"], "ok": True} for f in sorted((self.run / "depth" / "redteam").glob("*.json"))
                  for m in dio.load_dict(f).get("measured") or []]  # the grader replays every measured line
        _, ok, why = fx.finish(self.run, "grade", {"deliverable": "deliverables/memo.md", "key": "grade:1"},
                               lambda j: {f"verification/{j}.grade.json": {
                                   "pass": True, "resolve_clean": True, "items": [{"id": "K03", "pass": True}],
                                   "failures": [], "judgments": [], "depth": {"measured": replay}}})
        self.assertTrue(ok, why)

    def test_a_trial_whose_retry_fails_is_void(self):  # T13 (fails on v3, which shipped a baseline memo)
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "C"})
        self.through_answer()
        retries = create(self.run, "retry")
        self.wave(retries, fail=retries[1:])
        st = depth.status(self.run)
        self.assertEqual((st["consumption"], st["void"]), ("void", True))
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md", "key": "write:1"})
        self.assertIn(w, jobs.launchable(self.run)["held"])
        self.assertNotIn(w, jobs.launchable(self.run)["launch"])


if __name__ == "__main__":
    unittest.main()
