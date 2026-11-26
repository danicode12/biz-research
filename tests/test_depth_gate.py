"""Flags, the credited-departure gate and per-origin hits (D5, D6, D7): T11 (flags), T14 (gate), T16 (origin)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import depth_gate
import depth_io as dio
import jobs
import merge

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer survey"}],
       "losing": ["c01-001"], "caps": [{"id": "CAP1", "quantity": "commercial work", "cap": 3.0, "unit": "USD million",
                                        "row": "c02-002", "applies_to": ["c01-001"], "bridge": "calc-002"}],
       "claims_check": []}


def supported(run, *rids):
    """A done verify job with a supported verdict for each row, merged."""
    fx.seed_done(run, "verify", {"claims": list(rids), "lenses": ["refetch"], "key": "seed:v-extra"},
                 lambda j: {f"verification/{j}.verdicts.jsonl": "".join(
                     json.dumps({"id": r, "verdict": "supported", "lens": "refetch"}) + "\n" for r in rids)})
    merge.merge(run)


def answer(run, fid, rows, key="analyze:redteam"):
    return fx.seed_done(run, "analyze", {"mode": "depth-answer", "key": key, "flags": "all"},
                        lambda j: {f"depth/answers/{j}.json": {"answers": [
                            {"flag": fid, "status": "rejected", "rows": rows, "note": "stub"}]}})


def major(target, rank=1, rows=("c02-002",), disputes=None, claim="stub"):
    """A referee MAJOR; disputes None leaves the stance field out (a v1.2 file: (f) then fails closed)."""
    m = {"rank": rank, "target": target, "claim": claim, "rows": list(rows)}
    if disputes is not None:
        m["disputes"] = list(disputes)
    return m


class GateV13Test(unittest.TestCase):
    """v1.3 gate repairs (D9 failure analysis finding 6): (b) against the consensus card, (d) for every delta past
    (a), predictors blind to the delta."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def test_b_counts_only_an_m3_ruling_made_against_the_consensus_card(self):  # D9 d3: the chain absorbed it
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")],
                        inputs=["depth/chain.json", "depth/delta.json", "depth/selection.json"])
        fx.seed_predict(self.run, "d1")
        g = depth_gate.gate(self.run)[0]
        self.assertFalse(g["conditions"]["b"])  # judged against the chain the deltas came with: no (b)
        self.assertFalse(g["credited"])

    def test_b_never_counts_a_ruling_that_also_read_the_chain(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")],
                        inputs=fx.referee_inputs(self.run, "M3") + ["depth/chain.json"])
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["b"])

    def test_b_holds_on_an_m3_ruling_against_the_consensus_card(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        self.assertEqual(depth_gate.baseline(self.run), self.cons)
        self.assertTrue(depth_gate.gate(self.run)[0]["conditions"]["b"])

    def test_d_is_measured_for_a_delta_that_fails_b_and_c(self):  # D9: (d) was false by default for 10 of 11
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False, material=False)])
        fx.seed_predict(self.run, "d1")
        c = depth_gate.gate(self.run)[0]["conditions"]
        self.assertEqual((c["a"], c["b"], c["c"], c["d"]), (True, False, False, True))

    def test_d_fails_when_a_shared_sample_lists_the_delta(self):
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th), fx.delta("d2", self.th)])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1"), fx.ruling("d2")])
        samples = fx.seed_predict(self.run, ["d1", "d2"])
        pm = dio.keyed(self.run)["depth:predict-match"]
        f = dio.load_dict(self.run / "depth" / "predict-match" / f"{pm}.json")
        f["matches"][0].update(stated=True, quote=fx.IMPLICATIONS[0])  # d1 / the first sample
        dio.dump(self.run / "depth" / "predict-match" / f"{pm}.json", f)
        self.assertEqual(len(samples), 3)
        d = {g["id"]: g["conditions"]["d"] for g in depth_gate.gate(self.run)}
        self.assertEqual(d, {"d1": False, "d2": True})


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

    def test_a_calc_premise_earns_nothing(self):  # (e) is on evidence rows: a calc row fails on its type alone
        prior = self.run / "local" / "prior-ids.json"  # a carried calc row, with a supported verdict
        p = json.loads(prior.read_text())
        prior.write_text(json.dumps({**p, "rows": p["rows"] + ["calc-002"]}))
        supported(self.run, "calc-002")
        led = dio.ledger(self.run)
        self.assertEqual(led["calc-002"]["type"], "INFERENCE")
        self.assertTrue(dio.verified(led, "calc-002") and dio.usable(led, "calc-002"))
        self.assertIn("calc-002", dio.prior_ids(self.run))
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th, rows=("c02-003", "calc-002"))])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["e"])

    def test_a_verified_but_unusable_premise_earns_nothing(self):  # (e) needs usable, verified, evidence rows
        p = self.run / "evidence" / "c02.jsonl"
        p.write_text(p.read_text() + json.dumps({**fx.WEB[2], "id": "c02-005", "state": "not_found"}) + "\n")
        supported(self.run, "c02-005")
        led = dio.ledger(self.run)
        self.assertTrue(dio.verified(led, "c02-005"))
        self.assertFalse(dio.usable(led, "c02-005"))
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th, rows=("c02-003", "c02-005"))])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["e"])

    def test_c_passes_on_a_flip_and_on_a_bar(self):
        for kind in ("flip", "bar"):
            with self.subTest(kind=kind):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                run = fx.make_run(tmp.name)
                cons, (th,) = fx.seed_cards(run)
                fx.seed_chain(run, cons, th, deltas=[fx.delta("d1", th, kind=kind)])
                fx.seed_referee(run, "M3", [fx.ruling("d1")])
                fx.seed_predict(run, "d1")
                g = depth_gate.gate(run)[0]
                self.assertTrue(g["conditions"]["c"])
                self.assertTrue(g["credited"])

    def test_m3_ruling_immaterial_fails_c(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", material=False)])
        fx.seed_predict(self.run, "d1")
        self.assertFalse(depth_gate.gate(self.run)[0]["conditions"]["c"])
        self.assertEqual(self.credited(), [])

    def test_an_m3_major_ruling_without_a_row_backed_major_does_not_deny_credit(self):  # R1.12 (f)
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", major=True)])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), ["d1"])

    def test_a_major_without_usable_rows_does_not_deny_credit(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_referee(self.run, "M4", majors=[major("d1", rows=())])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), ["d1"])

    def test_a_card_major_that_disputes_the_delta_blocks_credit(self):  # v1.3 review: stance, scoped to its card
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        m6 = fx.seed_referee(self.run, "M6", majors=[major(self.th, rows=("c02-002",), disputes=["d1"])])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), [])
        answer(self.run, f"referee:M6:{m6}:1", ["c02-003"])
        self.assertEqual(self.credited(), ["d1"])

    def test_a_card_major_that_agrees_with_the_delta_does_not_block(self):  # D9 d2: M6 r03:3 on o04 argues d2's
        # own point (fumigation is ineffective) from d2's premise rows, and disputes no delta
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_referee(self.run, "M6", majors=[major(
            self.th, rows=("c02-003",), disputes=[],
            claim="drywood growth (c02-003) is real, so the card's residential sizing undersells it")])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), ["d1"])

    def test_a_card_major_without_a_stance_blocks_every_delta_of_its_card(self):  # fail closed: a missing stance
        # disputes; a v1.2 file blocks as v1.2 did, whatever rows it cites
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th), fx.delta("d2", self.th)])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1"), fx.ruling("d2")])
        fx.seed_referee(self.run, "M6", majors=[major(self.th, rows=("c02-002",))])
        fx.seed_predict(self.run, ["d1", "d2"])
        self.assertEqual(self.credited(), [])
        for bad in ("d1", ["D1", 5], {"d1": True}):  # not a list of strings: fail closed too
            with self.subTest(disputes=bad):
                j = dio.keyed(self.run)["referee:M6"]
                f = dio.load_dict(self.run / "depth" / "referees" / f"{j}.json")
                f["majors"][0]["disputes"] = bad
                dio.dump(self.run / "depth" / "referees" / f"{j}.json", f)
                self.assertEqual(self.credited(), [])

    def test_a_major_disputes_only_the_deltas_it_names(self):
        fx.seed_chain(self.run, self.cons, self.th, deltas=[fx.delta("d1", self.th), fx.delta("d2", self.th)])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1"), fx.ruling("d2")])
        fx.seed_referee(self.run, "M4", majors=[major("d2", rows=("c02-003",), disputes=["d2"])])  # d1's row too
        fx.seed_predict(self.run, ["d1", "d2"])
        self.assertEqual(self.credited(), ["d1"])

    def test_a_major_on_the_consensus_card_never_blocks_a_delta(self):  # D9 d3: red team r04:1 on j01 makes d3's
        # own point (the price is per month) from d3's premise rows
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        rt = fx.seed_done(self.run, "redteam", {"mode": "depth-redteam", "key": "redteam"})
        fx.seed_predict(self.run, "d1")
        for disputes in (None, ["d1"]):  # a stance naming another card's delta is out of its scope
            with self.subTest(disputes=disputes):
                body = {"target": self.cons, "claim": "the consensus misreads the survey (c02-003): drywood grows",
                        "rows": ["c02-003"], **({"disputes": disputes} if disputes is not None else {})}
                dio.dump(self.run / "depth" / "redteam" / f"{rt}.json", {"majors": [body]})
                self.assertEqual(len(depth_gate.majors(self.run)), 1)
                self.assertEqual(self.credited(), ["d1"])

    def test_an_m3_major_ruling_with_rows_blocks_until_rejected(self):  # v1.3 review I1: M3's per-delta objection
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [{**fx.ruling("d1", major=True), "major_rows": ["c02-002"]}])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), [])
        self.assertIn("referee:M3:ruling:d1", {f["id"] for f in depth_gate.build_flags(self.run)})
        answer(self.run, "referee:M3:ruling:d1", ["c02-003"])
        self.assertEqual(self.credited(), ["d1"])

    def test_a_row_backed_major_on_another_card_does_not_block(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_referee(self.run, "M6", majors=[major(self.cons)])
        fx.seed_predict(self.run, "d1")
        self.assertEqual(self.credited(), ["d1"])

    def test_a_rejection_citing_only_the_majors_own_rows_does_not_count(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        m4 = fx.seed_referee(self.run, "M4", majors=[major("d1", rows=("c02-002",))])
        fx.seed_predict(self.run, "d1")
        answer(self.run, f"referee:M4:{m4}:1", ["c02-002"])
        self.assertEqual(self.credited(), [])

    def test_a_rejection_whose_rows_are_not_a_list_of_strings_does_not_count(self):
        fx.seed_chain(self.run, self.cons, self.th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        m4 = fx.seed_referee(self.run, "M4", majors=[major("d1")])
        fx.seed_predict(self.run, "d1")
        fid = f"referee:M4:{m4}:1"
        for rows in ({"c02-003": "x"}, "c02-003", ["c02-003", 5], 7, None):
            with self.subTest(rows=rows):
                self.assertFalse(depth_gate.rejected({fid: {"flag": fid, "status": "rejected", "rows": rows}}, fid,
                                                     dio.ledger(self.run), ["c02-002"]))
        answer(self.run, fid, {"c02-003": "x"})
        self.assertEqual(self.credited(), [])
        self.assertTrue(depth_gate.rejected({fid: {"status": "rejected", "rows": ["c02-003"]}}, fid,
                                            dio.ledger(self.run), ["c02-002"]))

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
        kinds = {f["id"]: f["kind"] for f in depth_gate.build_flags(self.run)}
        self.assertEqual(kinds["reconcile:cap:CAP1:c01-001"], "above-cap")

    def test_a_cap_in_another_unit_flags_the_mismatch_not_a_breach(self):
        fx.seed_a01(self.run, "# Analysis\nCommercial work is 4.0 million [c01-001].\n")
        rec = {**REC, "caps": [{**REC["caps"][0], "cap": 3000.0, "unit": "USD thousand"}]}
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": rec, "depth/reconcile.md": "c02-002 c01-001"})
        f = {x["id"]: x for x in depth_gate.build_flags(self.run)}["reconcile:cap:CAP1:c01-001"]
        self.assertEqual(f["kind"], "cap-unit")
        self.assertIn("USD million", f["text"])
        self.assertIn("USD thousand", f["text"])
        self.assertNotIn("above", f["text"])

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

    def test_two_status_runs_write_byte_identical_hits_files(self):  # T16
        fx.seed_chain(self.run, self.cons, self.th, assumptions=[fx.assumption()])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1")])
        fx.seed_predict(self.run, "d1")
        path = dio.ddir(self.run) / "hits.json"
        dio.dump(path, depth_gate.hits(self.run))
        first = path.read_bytes()
        dio.dump(path, depth_gate.hits(self.run))
        self.assertEqual(path.read_bytes(), first)
        self.assertIn(b'"d1"', first)


class SwapTest(unittest.TestCase):
    """R2 swap rule: at most one swap, on a row-backed failure of the top card (red team, M4, M6 or the second sweep)
    or the re-deriver recommending the slot card unrejected; a failed slot card promotes the next card only when the
    top card failed too."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.t1, self.t2, self.t3) = fx.seed_cards(self.run, ("else", "defer", "contrarian"))
        self.select([self.t1, self.t2, self.t3, self.cons], {self.t1: [3, 1], self.t2: [3, 1], self.t3: [3, 1],
                                                              self.cons: [3, 1]})

    def select(self, order, scores):
        dio.dump(dio.ddir(self.run) / "selection.json",
                 {"top": self.t1, "slot": self.t2, "consensus": self.cons, "order": order,
                  "scores": {c: {"score": v} for c, v in scores.items()}})

    def tearDown(self):
        self.tmp.cleanup()

    def rederive(self, card):
        fx.seed_done(self.run, "analyze", {"mode": "rederive", "key": "depth:rederive"},
                     lambda j: {f"depth/rederive/{j}.phase1.json": {"recommendation": "r", "card": card,
                                                                    "probability": 60},
                                f"depth/rederive/{j}.json": {"reproofs": []}})

    def sweep2(self, cid, rows=("c01-001", "c01-002", "c02-002", "c02-004")):
        names = ("Firm A", "Firm B", "Firm C", "Firm D")
        return fx.seed_screen(self.run, cid, "sweep2", sweep={
            "families": {}, "found_names": list(names[:len(rows)]),
            "competitors": [{"name": n, "row": r} for n, r in zip(names, rows)]})

    def test_a_failed_slot_card_alone_keeps_the_top_card(self):  # review repro
        self.rederive(self.t2)
        fx.seed_referee(self.run, "M4", majors=[major(self.t2)])
        sw = depth_gate.swap(self.run)
        self.assertEqual(sw["lead"], self.t1)
        self.assertFalse(sw["swapped"])
        self.assertIsNone(sw["promoted"])
        m4 = depth_gate.majors(self.run)[0]["id"]
        self.assertEqual(sw["slot_failures"], [m4])
        self.assertEqual(sw["reasons"], ["rederive:recommendation", f"slot-failed:{m4}"])

    def test_the_rederiver_recommending_the_slot_card_swaps(self):
        self.rederive(self.t2)
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["swapped"], sw["reasons"]), (self.t2, True, ["rederive:recommendation"]))

    def test_when_both_cards_fail_the_next_card_in_the_tier_is_promoted(self):
        m4 = fx.seed_referee(self.run, "M4", majors=[major(self.t1)])
        m6 = fx.seed_referee(self.run, "M6", majors=[major(self.t2)])
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["promoted"], sw["swapped"]), (self.t3, self.t3, True))
        self.assertFalse(sw["consensus_leads"])
        self.assertEqual(sw["slot_failures"], [f"referee:M6:{m6}:1"])
        self.assertEqual(sw["reasons"], [f"referee:M4:{m4}:1", f"slot-failed:referee:M6:{m6}:1"])

    def test_promotion_never_leaves_the_top_cards_tier(self):  # review repro (tiercheck.py)
        self.select([self.t1, self.t2, self.cons, self.t3], {self.t1: [3, 1], self.t2: [3, 1], self.cons: [3, 1],
                                                              self.t3: [1, 0]})
        fx.seed_referee(self.run, "M4", majors=[major(self.t1)])
        fx.seed_referee(self.run, "M6", majors=[major(self.t2)])
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["promoted"], sw["consensus_leads"]), (self.cons, None, True))

    def test_promotion_never_goes_below_the_consensus_cards_score(self):
        self.select([self.t1, self.t2, self.t3, self.cons], {self.t1: [3, 1], self.t2: [3, 1], self.t3: [3, 1],
                                                              self.cons: [4, 0]})
        fx.seed_referee(self.run, "M4", majors=[major(self.t1)])
        fx.seed_referee(self.run, "M6", majors=[major(self.t2)])
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["promoted"], sw["consensus_leads"]), (self.cons, None, True))

    def test_a_second_sweep_failure_of_the_top_card_swaps(self):
        j = self.sweep2(self.t1)
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["swapped"]), (self.t2, True))
        self.assertEqual(sw["reasons"], [f"sweep2:{j}"])

    def test_a_second_sweep_within_n_or_without_rows_is_no_failure(self):
        self.sweep2(self.t1, rows=("c01-001", "c01-002", "c02-002"))  # N = 3: at most 3 funded competitors pass
        self.sweep2(self.t2, rows=("", "", "", "zz9-999"))
        self.assertEqual(depth_gate.swap(self.run)["lead"], self.t1)
        self.assertEqual(depth_gate.sweep2_failure(self.run, self.t2, dio.ledger(self.run)), None)

    def test_a_promoted_cards_second_sweep_counts_and_then_the_consensus_card_leads(self):
        fx.seed_referee(self.run, "M4", majors=[major(self.t1)])
        fx.seed_referee(self.run, "M6", majors=[major(self.t2)])
        self.sweep2(self.t3)
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["promoted"]), (self.cons, None))
        self.assertTrue(sw["consensus_leads"])


class QuorumTest(unittest.TestCase):
    """§7.1: a consensus card, at least 3 thesis cards, at least 2 of 3 rank judges, and the chain."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def step(self, jtype, keys, done):
        for n, k in enumerate(keys):
            (fx.seed_done if n < done else fx.seed_failed)(self.run, jtype, {"mode": "stub", "key": k})

    def test_each_quorum_at_and_below_its_threshold(self):
        q = lambda: depth_gate.quorum(self.run)  # noqa: E731
        self.assertEqual(q(), ("pending", "consensus not settled"))
        jid = jobs.new_job(self.run, "judge", {"mode": "stub", "key": "depth:consensus"})
        self.assertEqual(q()[0], "pending")
        jobs.fail(self.run, jid, "stub")
        self.assertEqual(q(), ("skipped", "consensus: 0 complete, below the quorum of 1"))

        for case, (theses, ranks, chain, want) in {
                "theses 2/3": (2, 0, None, ("skipped", "theses: 2 complete, below the quorum of 3")),
                "rank 1/3": (3, 1, None, ("skipped", "rank: 1 complete, below the quorum of 2")),
                "chain absent": (3, 2, None, ("pending", "chain not settled")),
                "chain failed": (3, 2, False, ("skipped", "chain: 0 complete, below the quorum of 1")),
                "all met": (3, 2, True, ("ok", ""))}.items():
            with self.subTest(case=case):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                self.run = fx.make_run(tmp.name)
                self.step("judge", ["depth:consensus"], 1)
                self.step("strategist", [f"depth:thesis:{d}" for d in ("else", "defer", "contrarian")], theses)
                self.step("judge", [f"depth-rank:{n}" for n in (1, 2, 3)], ranks)
                if chain is not None:
                    self.step("analyze", ["analyze:depth"], int(chain))
                self.assertEqual(q(), want)


class ConsumptionTest(unittest.TestCase):
    """R2 failure rule for analyze:redteam: one split retry, then void (trial) or not consumed (owner run)."""

    def make(self, arm=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return fx.make_run(tmp.name, arm=arm)

    def answer_jobs(self, run, first, retries=()):
        (fx.seed_done if first else fx.seed_failed)(run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        for n, ok in enumerate(retries, 1):
            (fx.seed_done if ok else fx.seed_failed)(run, "analyze", {"mode": "depth-answer",
                                                                      "key": f"analyze:redteam:retry:{n}"})

    def test_the_failure_rule(self):
        trial = {"trial": True, "arm": "A"}
        for case, (arm, first, retries, want) in {
                "not created": (None, None, (), "pending"),
                "consumed": (None, True, (), "consumed"),
                "retry due": (None, False, (), "retry-due"),
                "retry half due": (None, False, (True,), "retry-due"),
                "retry pending": (trial, False, (True, None), "pending"),
                "retry consumed": (None, False, (True, True), "consumed"),
                "void in a trial": (trial, False, (True, False), "void"),
                "not consumed in an owner run": (None, False, (True, False), "not-consumed")}.items():
            with self.subTest(case=case):
                run = self.make(arm)
                if first is not None:
                    self.answer_jobs(run, first, [r for r in retries if r is not None])
                    if None in retries:
                        jobs.new_job(run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2"})
                self.assertEqual(depth_gate.consumption(run), want)


if __name__ == "__main__":
    unittest.main()
