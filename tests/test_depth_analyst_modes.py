"""Analyst depth modes (D4 calc, D6): reconcile, extract, calc, the discovery long list, deepen:rows, chain and the
two-phase re-deriver validate, and refuse what the depth stage forbids (T8, T11)."""
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import depth_io as dio
import depth_cards
import jobs
import status


def reconcile_files(**over):
    rec = {"status": "complete",
           "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market", "winner": "c02-002",
                      "loser": "c01-001", "why": "newer, independent survey"}],
           "losing": ["c01-001"],
           "caps": [{"id": "CAP1", "quantity": "commercial work", "cap": 3.0, "unit": "USD million", "row": "c02-002",
                     "applies_to": ["c01-001"], "bridge": "calc-002"}],
           "claims_check": [{"row": "c02-004", "verdict": "unclear", "rows": []}]}
    rec.update(over)
    return {"depth/reconcile.json": rec, "depth/reconcile.md": "# Reconcile\nc02-002 wins over c01-001.\n"}


class ReconcileExtractCalcTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def reconcile(self, key="analyze:reconcile", files=None):
        return fx.finish(self.run, "analyze", {"mode": "reconcile", "key": key}, files or reconcile_files())

    def test_reconcile_validates(self):  # T8
        _, ok, why = self.reconcile()
        self.assertTrue(ok, why)

    def test_reconcile_refusals(self):
        _, ok, why = self.reconcile("r2", reconcile_files(losing=[]))
        self.assertIn("losing must list exactly the resolved pairs' losers: ['c01-001']", why)
        bad = reconcile_files(pairs=[{"id": "P1", "quantity": "q", "rule": "unresolved", "winner": "c02-002",
                                      "loser": "c01-001"}], losing=[])
        _, ok, why = self.reconcile("r3", bad)
        self.assertIn("unresolved: say what would settle it", why)
        files = reconcile_files()
        files["depth/reconcile.md"] = "no ids here"
        _, ok, why = self.reconcile("r4", files)
        self.assertIn("reconcile.md must name both rows of every pair", why)

    def test_extract(self):
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "extract", "key": "depth:extract"},
                               {"depth/extract.json": {"urls": [{"url": "https://a.example/x", "why": "w"}],
                                                       "claims": [{"claim": "c", "source": "notes"}]}})
        self.assertTrue(ok, why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "extract", "key": "e2"},
                               {"depth/extract.json": {"urls": [{"url": "ftp://x"}], "claims": []}})
        self.assertIn("http(s) url", why)

    def test_calc_covers_every_card_with_calc_rows(self):
        cons, (th,) = fx.seed_cards(self.run)
        entry = {"value": "calc-001", "ev": "calc-002",
                 "judgment_inputs": [{"name": "ramp", "low": 6, "high": 18, "label": "judgment"}]}
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "calc", "key": "depth:calc"},
                               {"depth/calc.json": {"cards": {cons: entry}}})
        self.assertIn(f"no entry for {th}", why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "calc", "key": "c2"},
                               {"depth/calc.json": {"cards": {cons: entry, th: {**entry, "ev": "c01-001"}}}})
        self.assertIn("ev must be usable calc rows", why)
        bad = {**entry, "judgment_inputs": [{"name": "burn", "low": 9, "high": 3, "label": "judgment"}]}
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "calc", "key": "c3"},
                               {"depth/calc.json": {"cards": {cons: entry, th: bad}}})
        self.assertIn("low < high", why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "calc", "key": "c4"},
                               {"depth/calc.json": {"cards": {cons: entry, th: entry}}})
        self.assertTrue(ok, why)


class LongListTest(unittest.TestCase):
    def test_a_discovery_a01_writes_20_to_30_pairs(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d, qtypes=("discovery",))
            pairs = [{"capability": f"cap {n}", "workflow": f"workflow {n}", "rows": []} for n in range(19)]
            _, ok, why = fx.finish(run, "analyze", {"key": "analyze", "xlsx": False},
                                   {"analysis/a.md": "x", "depth/longlist.json": {"pairs": pairs}})
            self.assertIn("depth/longlist.json", why)
            fx.write(run, "depth/longlist.json", {"pairs": pairs + [{"capability": "c", "workflow": "w"}]})
            fx.write(run, "jobs/a01.result.json", {"status": "complete", "outputs": ["analysis/a.md"]})
            import jobs
            self.assertEqual(jobs.validate(run, "a01"), (True, "done"))

    def test_a_decision_a01_needs_no_long_list(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            _, ok, why = fx.finish(run, "analyze", {"key": "analyze", "xlsx": False}, {"analysis/a.md": "x"})
            self.assertTrue(ok, why)


class DeepenChainRederiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def deepen(self, n_imps=5, implied=1, key="deepen:rows"):
        imps = [{"id": f"I{n}", "claim": f"implication {n}", "rows": ["c01-002", "c02-003"],
                 "decision_effect": "favours drywood", "used_by": None} for n in range(1, n_imps + 1)]
        return fx.finish(self.run, "analyze", {"mode": "deepen-rows", "key": key},
                         lambda j: {"depth/deepen-rows.json": {"origin": "deepen:rows", "implications": imps,
                                                               "implied": [f"{j}-i{n}" for n in range(1, implied + 1)]},
                                    **{f"depth/cards/{j}-i{n}.json": fx.implied_card(f"{j}-i{n}")
                                       for n in range(1, implied + 1)}})

    def test_deepen_rows(self):  # T8
        _, ok, why = self.deepen(n_imps=4, key="d1")
        self.assertIn('"implications": [5, ranked]', why)
        _, ok, why = self.deepen(implied=4, key="d2")
        self.assertIn("at most 3", why)
        jid, ok, why = self.deepen()
        self.assertTrue(ok, why)
        self.assertEqual(dio.live_cards(self.run)[f"{jid}-i1"]["origin"], "implied")

    def chain(self, key="analyze:depth", **over):
        dio.dump(self.run / "depth" / "selection.json", {"top": self.cons, "slot": self.th, "consensus": self.cons})
        files = fx.chain_files(self.cons, self.th, **over)
        return fx.finish(self.run, "analyze", {"mode": "chain", "key": key}, files)

    def test_chain_and_deltas(self):  # T8, T16 (every delta carries its card's origin)
        _, ok, why = self.chain(assumptions=[fx.assumption()])
        self.assertTrue(ok, why)
        _, ok, why = self.chain(key="c2", deltas=[fx.delta("d1", self.th, origin="thesis:defer")])
        self.assertIn("d1: origin must be thesis:else", why)
        _, ok, why = self.chain(key="c3", deltas=[fx.delta("d1", self.th, kind="number")])
        self.assertIn("a number effect gives change", why)
        _, ok, why = self.chain(key="c4", deltas=[fx.delta("d1", self.cons, origin="consensus")])
        self.assertIn("a selected non-consensus card", why)
        _, ok, why = self.chain(key="c5", assumptions=[fx.assumption(status="supported")])
        self.assertIn("a tested assumption cites its rows", why)
        _, ok, why = self.chain(key="c6", deltas=[fx.delta("d1", self.th, rows=("calc-001",))])  # gate (e) needs evidence
        self.assertIn("for calc-001 cite its input rows", why)

    def test_the_chain_covers_the_consensus_control(self):
        dio.dump(self.run / "depth" / "selection.json", {"top": self.cons, "slot": self.th, "consensus": self.cons})
        files = fx.chain_files(self.cons, self.th)
        del files["depth/chain.json"]["cards"][self.cons]
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "chain", "key": "analyze:depth"}, files)
        self.assertIn("covers exactly the selected cards and the consensus control", why)

    def test_rederive_writes_phase_1_before_phase_2(self):
        fx.seed_chain(self.run, self.cons, self.th)
        dio.dump(self.run / "depth" / "chain-bare.json", {"statements": [{"id": "s1", "card": self.cons, "text": "t"}]})
        p1 = {"recommendation": "enter commercial", "card": self.cons, "probability": 60}
        p2 = {"reproofs": [{"id": "s1", "proved": True, "why": "c01-001 says so"}]}

        def files(j):
            return {f"depth/rederive/{j}.phase1.json": p1, f"depth/rederive/{j}.json": p2}
        jid, ok, why = fx.finish(self.run, "analyze", {"mode": "rederive", "key": "depth:rederive"}, files)
        self.assertTrue(ok, why)
        jid2 = fx.seed_done(self.run, "analyze", {"mode": "rederive", "key": "r2"}, files)
        later = (self.run / "depth" / "rederive" / f"{jid2}.json").stat().st_mtime + 5
        os.utime(self.run / "depth" / "rederive" / f"{jid2}.phase1.json", (later, later))
        import depth_cards
        self.assertIn("phase 1", depth_cards.check_rederive(self.run, {"id": jid2}, {}))
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "rederive", "key": "r3"},
                               lambda j: {f"depth/rederive/{j}.phase1.json": p1,
                                          f"depth/rederive/{j}.json": {"reproofs": []}})
        self.assertIn("missing s1", why)


class MalformedTest(unittest.TestCase):
    """A list where an ID belongs is refused (it costs an attempt), never raised: a crash in mark-done stops the run."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.bad = reconcile_files(pairs=[{"id": "P1", "quantity": "q", "rule": "market", "winner": ["c02-002"],
                                           "loser": "c01-001", "why": "w"}])

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_refuses_a_list_winner(self):
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"}, self.bad)
        self.assertFalse(ok)  # final review C1: the check reads the IDs as strings, so it names the field
        self.assertIn("attempt 1: each pair needs id, quantity, rule", why)

    def test_mark_done_refuses_a_list_winner(self):
        jid = jobs.new_job(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"})
        fx.write(self.run, "fit.json", {"action": "launch", "jobs": [jid], "trimmed": 0, "held": []})
        status.mark_launch(self.run)
        for rel, obj in self.bad.items():
            fx.write(self.run, rel, obj)
        fx.write(self.run, f"jobs/{jid}.result.json", {"status": "complete", "outputs": list(self.bad)})
        out = status.mark_done(self.run)
        self.assertIn("attempt 1: each pair needs id", out["validated"][jid])
        self.assertIsNone(status.inflight(status.waves(self.run)))  # the wave closed

    def test_a_hook_is_wrapped_too(self):
        def hook(run, job, res):
            raise KeyError("pairs")
        with unittest.mock.patch.object(depth_cards, "HOOKS", [hook]):
            self.assertIn("malformed depth output of the analyze job",
                          depth_cards.problem(self.run, {"id": "a09", "type": "analyze", "key": "analyze"}, {}))

    def test_other_errors_still_raise(self):  # only the malformed-input errors are caught: a real bug stays loud
        def hook(run, job, res):
            raise RuntimeError("bug")
        with unittest.mock.patch.object(depth_cards, "HOOKS", [hook]), self.assertRaises(RuntimeError):
            depth_cards.problem(self.run, {"id": "a09", "type": "analyze", "key": "analyze"}, {})



class RefusalBranchTest(unittest.TestCase):
    """Triage (Task 3): the refusal branches no earlier test reached."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reconcile_cap_and_claims_check_branches(self):
        cap = reconcile_files()["depth/reconcile.json"]["caps"][0]
        for n, bad in enumerate(({**cap, "cap": "3"}, {**cap, "row": "c09-999"}, {**cap, "applies_to": None})):
            _, ok, why = fx.finish(self.run, "analyze", {"mode": "reconcile", "key": f"k{n}"}, reconcile_files(caps=[bad]))
            self.assertIn("each cap needs id, a numeric cap", why)
        for n, bad in enumerate(({"row": "c02-004", "verdict": "maybe"}, {"row": ["c02-004"], "verdict": "unclear"})):
            _, ok, why = fx.finish(self.run, "analyze", {"mode": "reconcile", "key": f"q{n}"},
                                   reconcile_files(claims_check=[bad]))
            self.assertIn("each claims_check entry needs a ledger row and a verdict", why)

    def test_extract_needs_lists_and_sourced_claims(self):
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "extract", "key": "e1"},
                               {"depth/extract.json": {"urls": {}, "claims": []}})
        self.assertIn("write depth/extract.json", why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "extract", "key": "e2"},
                               {"depth/extract.json": {"urls": [], "claims": [{"claim": "c"}]}})
        self.assertIn("each claims entry needs the claim and its source", why)

    def test_a_long_list_over_30_pairs_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d, qtypes=("discovery",))
            pairs = [{"capability": f"cap {n}", "workflow": f"workflow {n}", "rows": []} for n in range(31)]
            _, ok, why = fx.finish(run, "analyze", {"key": "analyze", "xlsx": False},
                                   {"analysis/a.md": "x", "depth/longlist.json": {"pairs": pairs}})
            self.assertIn("(20-30)", why)

    def test_rederive_refusals(self):
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th)
        dio.dump(self.run / "depth" / "chain-bare.json", {"statements": [{"id": "s1", "card": cons, "text": "t"}]})
        good1 = {"recommendation": "enter commercial", "card": cons, "probability": 60}
        good2 = {"reproofs": [{"id": "s1", "proved": True, "why": "c01-001 says so"}]}
        cases = (({}, good2, "write depth/rederive/"),
                 ({**good1, "probability": 101}, good2, "phase 1 needs recommendation"),
                 ({**good1, "card": [cons]}, good2, "phase 1 needs recommendation"),
                 ({**good1, "card": "o99"}, good2, "phase 1 needs recommendation"),
                 (good1, {"reproofs": [{"id": "s1", "proved": "yes", "why": "w"}]}, "each re-proof needs proved"),
                 (good1, {"reproofs": [{"id": ["s1"], "proved": True, "why": "w"}]}, "missing s1"))
        for n, (p1, p2, want) in enumerate(cases):
            files = {**({"depth/rederive/{j}.phase1.json": p1} if p1 else {}), "depth/rederive/{j}.json": p2}
            _, ok, why = fx.finish(self.run, "analyze", {"mode": "rederive", "key": f"r{n}"},
                                   lambda j, f=files: {k.format(j=j): v for k, v in f.items()})
            self.assertIn(want, why, (p1, p2))

    def test_a_bar_effect_names_its_bar(self):
        cons, (th,) = fx.seed_cards(self.run)
        dio.dump(self.run / "depth" / "selection.json", {"top": cons, "slot": th, "consensus": cons})
        d = fx.delta("d1", th, kind="bar")
        del d["effect"]["bar"]
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "chain", "key": "analyze:depth"},
                               fx.chain_files(cons, th, deltas=[d]))
        self.assertIn("d1: a bar effect names the bar or gate", why)
        d = fx.delta("d1", th, source={"implication": ["I1"]})
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "chain", "key": "c2"}, fx.chain_files(cons, th, deltas=[d]))
        self.assertIn("source.implied and source.implication are IDs", why)


if __name__ == "__main__":
    unittest.main()
