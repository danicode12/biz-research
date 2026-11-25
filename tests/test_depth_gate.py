"""Flags, the credited-departure gate and per-origin hits (D5, D6, D7): T11 (flags), T14 (gate), T16 (origin)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import depth_gate

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer survey"}],
       "losing": ["c01-001"], "caps": [{"id": "CAP1", "quantity": "commercial work", "cap": 3.0, "unit": "USD million",
                                        "row": "c02-002", "applies_to": ["c01-001"], "bridge": "calc-002"}],
       "claims_check": []}


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def credited(self):
        return [g["id"] for g in depth_gate.gate(self.run) if g["credited"]]

    def test_a_delta_that_passes_every_condition_is_credited(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), ["d1"])

    def test_an_elaborated_consensus_chain_yields_nothing(self):  # T14 (and T15: an obvious card ruled conventional)
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False)])
        fx.seed_predict(self.run, "d1")
        g = depth_gate.gate(self.run)[0]
        self.assertFalse(g["conditions"]["b"])
        self.assertEqual(self.credited(), [])

    def test_a_delta_below_materiality_earns_nothing(self):  # T14
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th, kind="number", change=0.1)])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["c"])

    def test_a_delta_a_predict_sample_states_earns_nothing(self):  # T14
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1", stated=(False, True, False))
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["d"])

    def test_a_missing_predict_sample_fails_condition_d(self):  # §7.1 quorum row
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1", stated=(False, False))
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["d"])

    def test_an_unverified_premise_earns_nothing(self):
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th, rows=("d01-001",))])  # no verdict
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["e"])

    def test_a_calc_premise_earns_nothing(self):  # check_chain refuses one; a hand edit past it still fails (e)
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th, rows=("c02-003", "calc-002"))])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["e"])

    def test_a_row_backed_major_blocks_credit_until_rejected_with_a_row(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        m4 = fx.seed_referee(self.run, "M4", majors=[{"rank": 1, "target": "d1", "claim": "one survey", "rows": ["c02-002"]}])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), [])
        fid = f"referee:M4:{m4}:1"
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam", "flags": "all"},
                     lambda j: {f"depth/answers/{j}.json": {"answers": [
                         {"flag": fid, "status": "rejected", "rows": ["c02-003"], "note": "two surveys agree"}]}})
        self.assertEqual(self.credited(), ["d1"])

    def test_consensus_origin_never_departs(self):  # gate (a)
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th, origin="consensus")])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["a"])


class FlagsAndHitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self):
        return {f["id"] for f in depth_gate.build_flags(self.run)}

    def test_rederive_diffs_and_untested_assumptions_become_flags(self):  # T11
        fx.seed_chain(self.run, self.cons, self.th, assumptions=[fx.assumption(regulatory=True)])
        fx.seed_done(self.run, "analyze", {"mode": "rederive", "key": "depth:rederive"},
                     lambda j: {f"depth/rederive/{j}.phase1.json": {"recommendation": "residential", "card": self.th,
                                                                    "probability": 75},
                                f"depth/rederive/{j}.json": {"reproofs": [{"id": "s2", "proved": False, "why": "no row"}]}})
        self.assertEqual(self.ids(), {"rederive:recommendation", "rederive:probability", "rederive:reproof:s2",
                                      f"assumption:{self.th}:A1"})
        kinds = {f["id"]: f["kind"] for f in depth_gate.build_flags(self.run)}
        self.assertEqual(kinds[f"assumption:{self.th}:A1"], "regulatory")

    def test_reconcile_breaches_in_the_first_analysis_become_flags(self):  # T12 (flags part)
        fx.seed_a01(self.run, "# Analysis\nCommercial work is 4.0 million [c01-001].\n")
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": REC, "depth/reconcile.md": "c02-002 c01-001"})
        self.assertEqual(self.ids(), {"reconcile:loser:c01-001", "reconcile:cap:CAP1:c01-001"})

    def test_majors_and_unused_implied_cards_become_flags(self):
        fx.seed_chain(self.run, self.cons, self.th)
        m6 = fx.seed_referee(self.run, "M6", majors=[{"rank": 1, "target": self.th, "claim": "no channel", "rows": []}])
        imp = fx.seed_done(self.run, "analyze", {"mode": "deepen-rows", "key": "deepen:rows"},
                           lambda j: {f"depth/cards/{j}-i1.json": fx.implied_card(f"{j}-i1")})
        self.assertEqual(self.ids(), {f"referee:M6:{m6}:1", f"implied:{imp}-i1"})
        self.assertEqual({depth_gate.group(f) for f in depth_gate.build_flags(self.run)}, {"referee"})

    def test_every_flag_and_delta_carries_an_origin_and_hits_are_stable(self):  # T16
        fx.seed_chain(self.run, self.cons, self.th, assumptions=[fx.assumption()])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertTrue(all(f["origin"] for f in depth_gate.build_flags(self.run)))
        h1, h2 = depth_gate.hits(self.run), depth_gate.hits(self.run)
        self.assertEqual(h1, h2)
        self.assertEqual(h1["origins"]["thesis:else"], {"cards": 1, "deltas": 1, "credited": 1, "flags": 0,
                                                        "selected": 1, "lead": 0})
        self.assertEqual(h1["origins"]["assumption"]["flags"], 1)
        self.assertEqual(h1["origins"]["consensus"]["lead"], 1)
        self.assertEqual(h1["credited"], ["d1"])


if __name__ == "__main__":
    unittest.main()
