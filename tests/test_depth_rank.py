"""Bars, tiers and selection (D3 bars in code, D5): lexicographic tiers, the B0 penalty, B1/B2/B4/B5 rules, the
reserved slot and selection.json (T9 slot rule, T10, T15 bar fixtures)."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import depth_io as dio
import depth_rank
import jobs

TODAY = date(2026, 11, 24)
Q2_NA = {"Q2": {"na": True, "rows": ["calc-001"],  # the bridge calc (blueprint §3)
               "why": "residential universe: Q2 applies only to commercial cards"}}
Q2_PASS = {"Q2": {"pass": True, "rows": ["calc-002"], "why": "ties to the carried total"}}


class BarRuleTest(unittest.TestCase):
    """Pure bar rules on a ledger (T15: vendor-only fails B1, pain proxies fail B4)."""
    LED = {"f1": {"type": "FACT", "state": "found", "as_of": "2026-06", "quote_ok": "True", "verification": "supported"},
           "f2": {"type": "FACT", "state": "found", "as_of": "2026-03", "quote_ok": "True"},
           "old": {"type": "FACT", "state": "found", "as_of": "2024-01", "quote_ok": "True"},
           "m19": {"type": "FACT", "state": "found", "as_of": "2025-04", "quote_ok": "True"},
           "v1": {"type": "CLAIM", "state": "found", "as_of": "2026-09", "quote_ok": "True"},
           "calc-1": {"type": "INFERENCE", "state": "found", "quote_ok": "True", "inputs": "f1"}}

    def test_groups_are_the_union_and_the_first_group_decides(self):
        self.assertEqual(depth_rank.groups(["decision", "market", "growth"]),
                         (("D1", "D2", "D3", "D4", "Q1", "B4"), ("Q2",)))
        self.assertEqual(depth_rank.groups(["discovery"]), (("B1", "B2", "B3", "B4"), ("B5", "B6")))

    def test_b1_needs_non_vendor_rows_dated_within_12_months(self):
        ok = lambda d, p: depth_rank.bar_pass("B1", {"pass": True, "date_row": d, "perf_row": p}, self.LED, TODAY)  # noqa
        self.assertTrue(ok("f1", "f2"))
        self.assertFalse(ok("v1", "v1"))  # vendor-only capability
        self.assertFalse(ok("f1", "v1"))
        self.assertFalse(ok("old", "f2"))

    def test_b4_needs_solution_spend_and_ignores_pain_proxies(self):
        sig = lambda *rs: {"pass": True, "vs_control": True, "signals": [{"row": r, "rung": g} for r, g in rs]}  # noqa
        self.assertFalse(depth_rank.bar_pass("B4", sig(("f1", "pain-proxy"), ("f2", "pain-proxy")), self.LED, TODAY))
        self.assertFalse(depth_rank.bar_pass("B4", sig(("f1", "behavioural"), ("f2", "behavioural")), self.LED, TODAY))
        self.assertTrue(depth_rank.bar_pass("B4", sig(("f1", "solution-spend"), ("f2", "behavioural")), self.LED, TODAY))
        self.assertFalse(depth_rank.bar_pass("B4", {**sig(("f1", "solution-spend"), ("f2", "behavioural")),
                                                    "vs_control": False}, self.LED, TODAY))

    def test_b5_counts_three_distinct_lead_funds(self):
        v = {"pass": True, "funds": [{"fund": "Fund A", "row": "f1", "led": True}, {"fund": "fund a", "row": "f2", "led": True},
                                     {"fund": "Fund B", "row": "f2", "led": True}]}
        self.assertFalse(depth_rank.bar_pass("B5", v, self.LED, TODAY))
        v["funds"].append({"fund": "Fund C", "row": "f1", "led": True})
        self.assertTrue(depth_rank.bar_pass("B5", v, self.LED, TODAY))

    def test_b5_counts_only_funds_that_led_a_round_in_the_last_18_months(self):  # blueprint §3
        two = [{"fund": "Fund A", "row": "f1", "led": True}, {"fund": "Fund B", "row": "f2", "led": True}]
        for third in ({"fund": "Fund C", "row": "f1"}, {"fund": "Fund C", "row": "f1", "led": False},
                      {"fund": "Fund C", "row": "m19", "led": True}, {"fund": "Fund C", "row": "old", "led": True}):
            self.assertFalse(depth_rank.bar_pass("B5", {"pass": True, "funds": two + [third]}, self.LED, TODAY), third)

    def test_d2_needs_a_win_row_dated_within_24_months(self):  # blueprint §3
        d2 = lambda w: depth_rank.bar_pass("D2", {"pass": True, "rows": ["f1"], **w}, self.LED, TODAY)  # noqa
        self.assertTrue(d2({"win_row": "f1"}))
        self.assertTrue(d2({"win_row": "m19"}))
        self.assertFalse(d2({"win_row": "old"}))
        self.assertFalse(d2({}))
        self.assertFalse(d2({"win_row": "missing"}))

    def test_calc_bars_need_a_calc_row_and_only_q2_may_be_na(self):
        self.assertFalse(depth_rank.bar_pass("D1", {"pass": True, "rows": ["f1"]}, self.LED, TODAY))
        self.assertTrue(depth_rank.bar_pass("D1", {"pass": True, "rows": ["f1", "calc-1"]}, self.LED, TODAY))
        self.assertTrue(depth_rank.bar_pass("Q2", {"na": True, "rows": ["calc-1"], "why": "residential"}, self.LED, TODAY))
        self.assertFalse(depth_rank.bar_pass("D2", {"na": True, "why": "x"}, self.LED, TODAY))

    def test_a_q2_na_needs_a_bridge_calc(self):  # blueprint §3: N/A, with a bridge calc
        self.assertFalse(depth_rank.bar_pass("Q2", {"na": True, "why": "residential"}, self.LED, TODAY))
        self.assertFalse(depth_rank.bar_pass("Q2", {"na": True, "rows": ["f1"], "why": "residential"}, self.LED, TODAY))
        self.assertFalse(depth_rank.bar_pass("Q2", {"na": True, "rows": ["calc-9"], "why": "residential"}, self.LED, TODAY))


class SweepBarTest(unittest.TestCase):
    """B2 from the sweeps (T15: crowded fails; a verified absence passes; a recall miss voids the absence)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name, qtypes=("discovery",))
        self.cons, (self.th,) = fx.seed_cards(self.run)
        self.card = dio.live_cards(self.run)[self.th]
        self.cons_card = dio.live_cards(self.run)[self.cons]

    def tearDown(self):
        self.tmp.cleanup()

    def sweeps(self, first, second, families=4):
        fx.seed_screen(self.run, self.th, "b", rows=["drywood"], sweep=first, queries=fx.sweep_queries(families))
        fx.seed_screen(self.run, self.th, "sweep2", rows=["drywood"], sweep=second, queries=fx.sweep_queries(families))
        return depth_rank.b2(self.run, self.th, self.card, self.cons_card)

    def test_a_crowded_idea_fails(self):
        r = self.sweeps(fx.sweep_block(competitors=("A", "B")), fx.sweep_block(competitors=("C", "D")))
        self.assertEqual((r["pass"], r["basis"], r["count"]), (False, "count", 4))

    def test_an_uncrowded_card_with_a_verified_absence_passes(self):
        r = self.sweeps(fx.sweep_block(), fx.sweep_block())
        self.assertEqual((r["pass"], r["basis"]), (True, "absence"))

    def test_a_sweep_that_misses_a_planted_name_voids_the_absence(self):
        r = self.sweeps(fx.sweep_block(), fx.sweep_block(found=("Firm Q",)))  # misses the control, Firm R
        self.assertFalse(r["pass"])
        self.assertEqual(r["recall"], [True, False])

    def test_recall_needs_every_token_of_a_required_name_in_one_found_name(self):
        for found in (("Firm",), ("Q", "r"), ("Firm Q", "Firm Rx")):  # "firm r" is a substring of "firm rx", not its tokens
            r = self.sweeps(fx.sweep_block(), fx.sweep_block(found=found))
            self.assertEqual((r["pass"], r["recall"]), (False, [True, False]), found)

    def test_recall_ignores_case_punctuation_and_legal_suffixes(self):
        r = self.sweeps(fx.sweep_block(), fx.sweep_block(found=("FIRM Q, Inc.", "firm-r llc")))
        self.assertEqual((r["pass"], r["recall"]), (True, [True, True]))

    def test_no_required_names_voids_the_absence(self):  # dict players and no named control: recall cannot pass
        self.cons_card = {**self.cons_card, "players": [{"name": "Firm Q"}]}
        self.card = {**self.card, "control": "none-findable"}
        r = self.sweeps(fx.sweep_block(), fx.sweep_block())
        self.assertEqual((r["pass"], r["recall"]), (False, [False, False]))

    def test_three_families_cannot_support_an_absence(self):
        r = self.sweeps(fx.sweep_block(families=3), fx.sweep_block(families=3), families=3)
        self.assertFalse(r["pass"])

    def test_a_missing_sweep_fails_the_bar(self):
        fx.seed_screen(self.run, self.th, "b", rows=["drywood"], sweep=fx.sweep_block(), queries=fx.sweep_queries())
        self.assertFalse(depth_rank.b2(self.run, self.th, self.card, self.cons_card)["pass"])

    def test_plan_md_may_only_tighten_n_and_x(self):
        fx.write(self.run, "PLAN.md", "**Discovery bars:** N 5 · X 4%\n")
        self.assertEqual(depth_rank.frozen_n_x(self.run), (3, 4.0))


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def cards(self, *directions, **over):
        cons = fx.seed_done(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                            lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})
        ids = []
        for d in directions:
            ids.append(fx.seed_done(self.run, "strategist", {"mode": "thesis", "direction": d, "key": f"depth:thesis:{d}"},
                                    lambda j, d=d: {f"depth/cards/{j}.json": fx.thesis_card(j, d, cons, **over.get(d, {}))}))
        return cons, ids

    def own(self, cid):
        return f"{fx.seed_screen(self.run, cid, 'a', rows=['drywood'])}-001"

    def test_a_residential_card_on_its_own_universe_takes_the_slot(self):  # T10 (fails under v3's bars)
        cons, (res,) = self.cards("else")
        own = self.own(res)
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
              fx.placement(res, {**fx.passing(fx.DECISION_FIRST), **Q2_NA}, order=2, holds=[("C1", [own])], below=[own])]
        fx.seed_rank(self.run, [pl, pl, pl])
        sel = depth_rank.select(self.run, today=TODAY)
        self.assertEqual((sel["top"], sel["slot"]), (cons, res))
        self.assertEqual(sel["scores"][res]["score"], sel["scores"][cons]["score"])

    def test_under_v3_bars_the_residential_card_loses_the_slot(self):
        cons, (res,) = self.cards("else")
        own = self.own(res)
        v3 = {"Q2": {"pass": False, "why": "not tied to the commercial total"}}
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
              fx.placement(res, {**fx.passing(fx.DECISION_FIRST), **v3}, order=2, holds=[("C1", [own])], below=[own])]
        fx.seed_rank(self.run, [pl, pl, pl])
        sel = depth_rank.select(self.run, today=TODAY)
        self.assertIsNone(sel["slot"])
        self.assertIn("below the consensus", sel["refused"][res])

    def test_a_straw_defer_cannot_take_the_slot(self):  # T10
        straw = {"mechanism": [{"step": "wait for the bid cycle", "rows": ["c01-003"]}]}  # a row consensus already cites
        cons, (dfr,) = self.cards("defer", defer=straw)
        own = self.own(dfr)
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
              fx.placement(dfr, {**fx.passing(fx.DECISION_FIRST), **Q2_NA}, order=2, holds=[("C1", [own])], below=[own])]
        fx.seed_rank(self.run, [pl, pl, pl])
        sel = depth_rank.select(self.run, today=TODAY)
        self.assertIsNone(sel["slot"])
        self.assertIn("defer card needs a mechanism step", sel["refused"][dfr])

    def test_a_slot_card_needs_an_attack_its_own_screens_contradict(self):  # T9
        cons, (th,) = self.cards("else")
        own = self.own(th)
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
              fx.placement(th, {**fx.passing(fx.DECISION_FIRST), **Q2_NA}, order=2, holds=[("C1", ["c02-002"])],
                           below=[own])]
        fx.seed_rank(self.run, [pl, pl, pl])
        sel = depth_rank.select(self.run, today=TODAY)
        self.assertIsNone(sel["slot"])
        self.assertIn("no attack claim that its own screen rows contradict", sel["refused"][th])

    def test_lexicographic_tiers_and_the_b0_penalty(self):  # T15: a card that certifies its own control drops a tier
        cons, (a, b) = self.cards("else", "anomaly")
        oa, ob = self.own(a), self.own(b)
        four = {**fx.passing(fx.DECISION_FIRST[:4]), "Q1": {"pass": False, "why": "x"}, **Q2_PASS}
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), "Q2": {"pass": False, "why": "x"}}, order=2),
              fx.placement(a, four, order=1, holds=[("C1", [oa])]),
              fx.placement(b, {**fx.passing(fx.DECISION_FIRST), "Q2": {"pass": False, "why": "x"}}, order=3, b0=True,
                           holds=[("C1", [ob])])]
        fx.seed_rank(self.run, [pl, pl, pl])
        sc = depth_rank.scores(self.run, today=TODAY)
        self.assertEqual(sc[cons]["score"], [5, 0])
        self.assertEqual(sc[a]["score"], [4, 1])  # its second-group pass never outweighs a first-group bar
        self.assertEqual(sc[b]["score"], [4, 0])  # B0: five first-group passes, one tier down
        self.assertEqual(depth_rank.ordered(sc), [cons, a, b])

    def test_a_decision_card_without_a_control_drops_a_tier(self):  # blueprint §3: none-findable, one tier down
        cons, (th,) = self.cards("else", **{"else": {"control": "none-findable"}})
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
              fx.placement(th, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=2)]
        fx.seed_rank(self.run, [pl, pl, pl])
        sc = depth_rank.scores(self.run, today=TODAY)
        self.assertEqual((sc[cons]["penalty"], sc[cons]["score"]), (0, [5, 1]))
        self.assertEqual((sc[th]["penalty"], sc[th]["score"]), (1, [4, 1]))

    def test_a_malformed_attack_hold_is_skipped_not_raised(self):
        cons, (th,) = self.cards("else")
        own = self.own(th)
        bad = fx.placement(th, {**fx.passing(fx.DECISION_FIRST), **Q2_NA}, order=2, holds=[("C1", [own])], below=[own])
        bad["attack_holds"] = [{"claim": ["C1"], "holds": True, "rows": [own]}, "C1",
                               {"claim": "C1", "holds": True, "rows": own}, {"claim": "C1", "holds": True, "rows": [[own]]}]
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1), bad]
        fx.seed_rank(self.run, [pl, pl, pl])
        sel = depth_rank.select(self.run, today=TODAY)
        self.assertIsNone(sel["slot"])
        self.assertIn("no attack claim that its own screen rows contradict", sel["refused"][th])

    def test_an_unreadable_selection_is_an_error_not_an_empty_selection(self):
        fx.write(self.run, "depth/selection.json", "{not json")
        with self.assertRaisesRegex(ValueError, "selection.json is unreadable"):
            depth_rank.select(self.run, today=TODAY)
        fx.write(self.run, "depth/selection.json", "[]")
        with self.assertRaisesRegex(ValueError, "selection.json is unreadable"):
            depth_rank.select(self.run, today=TODAY)

    def test_selection_waits_for_every_rank_job_and_is_written_once(self):  # T10
        cons, (th,) = self.cards("else")
        own = self.own(th)
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
              fx.placement(th, {**fx.passing(fx.DECISION_FIRST), **Q2_NA}, order=2, holds=[("C1", [own])], below=[own])]
        fx.seed_rank(self.run, [pl, pl])
        pending = jobs.new_job(self.run, "judge", {"mode": "depth-rank", "key": "depth-rank:3"})
        self.assertEqual(depth_rank.select(self.run, today=TODAY), {})
        self.assertFalse((self.run / "depth" / "selection.json").exists())
        jobs.fail(self.run, pending, "stub")
        first = depth_rank.select(self.run, today=TODAY)
        self.assertEqual(first["slot"], th)
        (self.run / "depth" / "cards" / f"{th}.json").unlink()  # a later change never rewrites the selection
        self.assertEqual(depth_rank.select(self.run, today=TODAY), first)

    def test_below_quorum_no_selection(self):
        cons, (th,) = self.cards("else")
        pl = [fx.placement(cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1)]
        fx.seed_rank(self.run, [pl, None, None])
        self.assertEqual(depth_rank.select(self.run, today=TODAY), {})


if __name__ == "__main__":
    unittest.main()
