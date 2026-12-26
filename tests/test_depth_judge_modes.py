"""Judge and red-team depth modes (D5 rank, D7) and the sweeps (D4): depth-rank, predict-match, referee, predict,
the depth red team's three lines, and logged sweep families (T8)."""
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
import depth_io as dio
import depth_rank

Q2_NA = {"Q2": {"na": True, "rows": ["calc-001"],  # the bridge calc
               "why": "residential universe: Q2 applies only to commercial cards"}}
Q2_PASS = {"Q2": {"pass": True, "rows": ["calc-002"], "why": "ties to the carried total"}}
FUNDS = [{"fund": f"Fund {x}", "led": True, "row": r} for x, r in (("A", "c01-001"), ("B", "c01-003"), ("C", "c02-002"))]
DISCOVERY = {  # passing discovery verdicts, each carrying the field bar_pass reads (B2 is code)
    "B1": {"pass": True, "date_row": "c02-003", "perf_row": "c01-001", "why": "dated, non-vendor"},
    "B3": {"pass": True, "rows": ["calc-002"], "why": "share of the buyer universe"},
    "B4": {"pass": True, "signals": [{"row": "c01-001", "rung": "solution-spend"}, {"row": "c02-003", "rung": "behavioural"}],
           "vs_control": True, "why": "spend and behaviour"},
    "B5": {"pass": True, "funds": FUNDS, "why": "three lead funds"},
    "B6": {"pass": True, "rows": ["calc-002"], "why": "milestones"}}


def drop_consensus(run, cons):
    """Relabel the consensus card: the run has no consensus card (a non-departure card stays)."""
    p = dio.ddir(run) / "cards" / f"{cons}.json"
    c = json.loads(p.read_text())
    c["origin"] = "other"
    p.write_text(json.dumps(c))


class RankTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)
        self.screen = fx.seed_screen(self.run, self.th, "a", rows=["drywood"])
        self.own = f"{self.screen}-001"

    def tearDown(self):
        self.tmp.cleanup()

    def rank(self, placements, key="depth-rank:1"):
        return fx.finish(self.run, "judge", {"mode": "depth-rank", "key": key},
                         lambda j: {f"depth/rank/{j}.json": {"placements": placements}})

    def both(self, below=(), q2=None):
        return [fx.placement(self.cons, {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}, order=1),
                fx.placement(self.th, {**fx.passing(fx.DECISION_FIRST), **(q2 or Q2_NA)}, order=2,
                             holds=[("C1", [self.own])], below=below)]

    def test_rank_rejects_a_campaign_shaped_result(self):  # T8
        _, ok, why = fx.finish(self.run, "judge", {"mode": "depth-rank", "key": "depth-rank:1"},
                               lambda j: {f"depth/rank/{j}.json": {"ranks": [{"strategy": "s", "rank": 1, "why": "w"}]},
                                          f"analysis/judges/{j}.json": {"ranks": [{"strategy": "s", "rank": 1, "why": "w"}]}})
        self.assertFalse(ok)
        self.assertIn("campaign-shaped result", why)

    def test_every_card_and_every_bar(self):
        _, ok, why = self.rank(self.both(below=[self.own])[:1])
        self.assertIn("place every card exactly once", why)
        pl = self.both(below=[self.own])
        del pl[0]["bars"]["D3"]
        _, ok, why = self.rank(pl, key="k2")
        self.assertIn("bars needs a verdict for D1, D2, D3, D4, Q1, Q2, B0", why)
        pl = self.both(below=[self.own])
        pl[0]["bars"]["D1"] = {"pass": True, "why": "no rows"}
        _, ok, why = self.rank(pl, key="k3")
        self.assertIn("a pass cites its rows", why)

    def test_a_d2_pass_may_cite_only_its_win_row(self):  # bar_pass passes D2 on a dated win_row
        pl = self.both(below=[self.own])
        pl[0]["bars"]["D2"] = {"pass": True, "win_row": "c01-003", "why": "Firm Q won school work in 2025"}
        _, ok, why = self.rank(pl)
        self.assertTrue(ok, why)

    def test_a_pass_carries_the_field_bar_pass_reads(self):  # else the verdict counts for less than it says
        cases = [("D2", {"pass": True, "rows": ["c01-003"], "why": "w"}, "D2 names a usable win_row"),
                 ("D2", {"pass": True, "win_row": ["c01-003"], "why": "w"}, "D2 names a usable win_row"),
                 ("D2", {"pass": True, "win_row": "zz-999", "why": "w"}, "D2 names a usable win_row"),
                 ("D1", {"pass": True, "signals": [{"row": "c01-001"}], "why": "w"}, "a usable calc- row"),
                 ("D1", {"pass": True, "rows": ["c01-001"], "why": "w"}, "a usable calc- row"),
                 ("Q2", {"pass": True, "rows": ["zz-999"], "why": "w"}, "a usable row in rows")]
        for n, (b, v, msg) in enumerate(cases, 1):
            pl = self.both(below=[self.own])
            pl[0]["bars"][b] = v
            _, ok, why = self.rank(pl, key=f"k{n}")
            self.assertFalse(ok, (b, v))
            self.assertIn("a pass cites its rows", why)
            self.assertIn(msg, why)

    def test_b0_rows_are_row_ids(self):
        for n, rows in enumerate((5, "c02-001", [1]), 1):
            pl = self.both(below=[self.own])
            pl[0]["bars"]["B0"] = {"certifies_control": False, "rows": rows, "why": "w"}
            _, ok, why = self.rank(pl, key=f"k{n}")
            self.assertFalse(ok, rows)
            self.assertIn("B0: rows must be a list of row IDs", why)

    def test_a_non_departure_card_needs_no_below_consensus_row(self):  # R1.8 binds departures only
        other = fx.seed_done(self.run, "strategist", {"mode": "thesis", "direction": "defer", "key": "depth:thesis:defer"},
                             lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, "defer", self.cons, origin="other")})
        self.assertFalse(dio.is_departure(dio.live_cards(self.run)[other]))
        pl = self.both(below=[self.own]) + [fx.placement(other, {**fx.passing(fx.DECISION_FIRST), **Q2_NA}, order=3)]
        _, ok, why = self.rank(pl)
        self.assertTrue(ok, why)

    def test_q2_na_cites_its_bridge_calc_row(self):  # bar_pass counts an N/A Q2 only with a calc row
        for n, q2 in enumerate(({"na": True, "why": "residential"},
                                {"na": True, "rows": ["c01-002"], "why": "residential"}), 1):
            pl = self.both(below=[self.own])
            pl[1]["bars"]["Q2"] = q2
            _, ok, why = self.rank(pl, key=f"k{n}")
            self.assertFalse(ok)
            self.assertIn("Q2 N/A cites its bridge calc row", why)

    def test_only_q2_may_be_na(self):
        pl = self.both(below=[self.own])
        pl[1]["bars"]["D1"] = {"na": True, "rows": ["calc-001"], "why": "not ours"}
        _, ok, why = self.rank(pl)
        self.assertFalse(ok)
        self.assertIn("only Q2 may be na", why)

    def test_bar_rows_are_lists_of_ids(self):
        pl = self.both(below=[self.own])
        pl[0]["bars"]["D1"] = {"pass": True, "rows": "calc-002", "why": "a string, not a list"}
        _, ok, why = self.rank(pl)
        self.assertFalse(ok)
        self.assertIn("rows must be a list of row IDs", why)

    def test_attack_holds_entries_are_well_formed(self):
        bad = ["C1", {"claim": 1, "holds": True, "rows": [self.own]}, {"claim": "C1", "holds": "yes", "rows": [self.own]},
               {"claim": "C1", "holds": True, "rows": self.own}, {"claim": "C1", "holds": True, "rows": [1]},
               {"claim": "C1", "rows": [self.own]}]
        for n, h in enumerate(bad, 1):
            pl = self.both(below=[self.own])
            pl[1]["attack_holds"] = [h]
            _, ok, why = self.rank(pl, key=f"k{n}")
            self.assertFalse(ok, h)
            self.assertIn("each attack_holds entry needs claim (a consensus claim ID), holds (true|false) and rows", why)

    def test_a_departure_below_consensus_in_its_tier_cites_its_own_screen_row(self):  # R1.8
        _, ok, why = self.rank(self.both())
        self.assertIn("sits below the consensus card in its tier", why)
        _, ok, why = self.rank(self.both(below=["c02-002"]), key="k2")  # a row, but not one of its own screens
        self.assertFalse(ok)
        _, ok, why = self.rank(self.both(below=[self.own]), key="k3")
        self.assertTrue(ok, why)

    def test_a_departure_in_a_lower_tier_needs_no_below_consensus_row(self):  # R1.8 binds only within a tier
        _, ok, why = self.rank(self.both(q2={"Q2": {"pass": False, "why": "no commercial tie-out"}}))
        self.assertTrue(ok, why)

    def test_below_consensus_rows_is_a_list_of_ids(self):
        pl = self.both()
        pl[1]["below_consensus_rows"] = [{"row": self.own}]
        _, ok, why = self.rank(pl)
        self.assertFalse(ok)
        self.assertIn("below_consensus_rows must be a list of row IDs", why)


class FundsTest(unittest.TestCase):
    """B5 under the code rules: each fund led a round, on a usable dated row (a fundraising question)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name, qtypes=("fundraising",))
        self.cons, (self.th,) = fx.seed_cards(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def rank(self, funds, key="depth-rank:1"):
        b5 = {"pass": True, "funds": funds, "why": "three lead funds"}
        pl = [fx.placement(self.cons, {**fx.passing(("B6",)), "B5": b5}, order=2),
              fx.placement(self.th, {**fx.passing(("B6",)), "B5": b5}, order=1)]
        return fx.finish(self.run, "judge", {"mode": "depth-rank", "key": key},
                         lambda j: {f"depth/rank/{j}.json": {"placements": pl}})

    def test_each_fund_led_on_a_usable_dated_row(self):
        good = [{"fund": f"Fund {x}", "led": True, "row": r} for x, r in (("A", "c01-001"), ("B", "c01-003"), ("C", "c02-002"))]
        _, ok, why = self.rank(good)
        self.assertTrue(ok, why)
        for n, f in enumerate(({"fund": "Fund D", "row": "c01-001"}, {"fund": "Fund D", "led": False, "row": "c01-001"},
                               {"fund": "Fund D", "led": True}, {"fund": "Fund D", "led": True, "row": "zz-999"},
                               {"fund": "", "led": True, "row": "c01-001"}, "Fund D"), 1):
            _, ok, why = self.rank(good + [f], key=f"k{n}")
            self.assertFalse(ok, f)
            self.assertIn('each B5 fund needs fund, "led": true and a usable dated row', why)


class DiscoveryRankTest(unittest.TestCase):
    """Discovery bars; a run with no consensus card; malformed shapes never reach select (crash safety)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, qtypes, consensus=True):
        run = fx.make_run(tempfile.mkdtemp(dir=self.tmp.name), qtypes=qtypes)
        cons, (th,) = fx.seed_cards(run)
        if not consensus:
            drop_consensus(run, cons)
        bars = dict(DISCOVERY) if "discovery" in qtypes else {**fx.passing(fx.DECISION_FIRST), **Q2_PASS}
        return run, [fx.placement(cons, json.loads(json.dumps(bars)), order=1),
                     fx.placement(th, json.loads(json.dumps(bars)), order=1)]

    def rank(self, run, pl, key="depth-rank:1"):
        return fx.finish(run, "judge", {"mode": "depth-rank", "key": key},
                         lambda j: {f"depth/rank/{j}.json": {"placements": pl}})

    def test_discovery_passes_carry_their_fields(self):
        run, pl = self.make(("discovery",))
        _, ok, why = self.rank(run, pl)
        self.assertTrue(ok, why)
        for n, (b, v, msg) in enumerate((
                ("B1", {"pass": True, "rows": ["c02-003"], "why": "w"}, "B1 names a usable date_row and perf_row"),
                ("B4", {"pass": True, "rows": ["c01-001"], "vs_control": True, "why": "w"}, "B4 lists its signals"),
                ("B5", {"pass": True, "rows": ["c01-001"], "why": "w"}, "B5 lists its funds")), 1):
            run, pl = self.make(("discovery",))
            pl[0]["bars"][b] = v
            _, ok, why = self.rank(run, pl, key=f"k{n}")
            self.assertFalse(ok, b)
            self.assertIn(msg, why)

    def test_malformed_signals_are_refused_with_no_consensus_card(self):
        run, pl = self.make(("discovery",), consensus=False)
        self.assertIsNone(dio.consensus(run)[0])
        pl[0]["bars"]["B4"] = {"pass": True, "signals": 5, "vs_control": True, "why": "w"}
        _, ok, why = self.rank(run, pl)
        self.assertFalse(ok)
        self.assertIn("B4 signals lists {row, rung} entries", why)

    def test_a_result_check_rank_accepts_never_crashes_select(self):  # property: done implies select is safe
        values = [5, "c01-001", [1], {"a": 1}, None, True, [{"row": 5}], [{"fund": 1, "led": True, "row": "c01-001"}]]
        fields = {"B0": ("rows", "certifies_control"), "B1": ("pass", "date_row", "perf_row"),
                  "B4": ("signals", "vs_control"), "B5": ("funds",), "D1": ("pass", "na", "rows"),
                  "D2": ("rows", "win_row"), "Q2": ("na", "rows", "why")}
        top = ("bars", "order", "attack_holds", "below_consensus_rows", "card")
        for qtypes in (("decision", "market"), ("discovery",)):
            for consensus in (True, False):
                run, base = self.make(qtypes, consensus)
                jids = fx.seed_rank(run, [base, base, base])
                job = dio.spec(run, jids[0])
                path = dio.ddir(run) / "rank" / f"{jids[0]}.json"
                muts = [(i, b, k, v) for i in (0, 1) for b, ks in fields.items() for k in ks for v in values] + [(i, None, k, v) for i in (0, 1) for k in top for v in values]
                accepted = 0
                for i, b, k, v in muts:
                    pl = json.loads(json.dumps(base))
                    if b is None:
                        pl[i][k] = v
                    else:
                        pl[i]["bars"][b] = {**pl[i]["bars"].get(b, {"pass": True, "why": "w"}), k: v}
                    dio.dump(path, {"placements": pl})
                    with self.subTest(qtypes=qtypes, consensus=consensus, i=i, bar=b, field=k, value=v):
                        if depth_cards.problem(run, job, {"status": "complete", "outputs": []}):
                            continue
                        accepted += 1
                        (dio.ddir(run) / "selection.json").unlink(missing_ok=True)
                        led = dio.ledger(run)
                        cards = dio.live_cards(run)
                        _, cons = dio.consensus(run, cards)
                        for p in pl:
                            depth_rank.placement_score(run, p["card"], cards[p["card"]], cons, p, led)
                        depth_rank.select(run)
                self.assertGreater(accepted, 0)  # some mutations are harmless (an extra field), so the loop ran


class PredictRefereeRedteamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, self.cons, self.th)

    def tearDown(self):
        self.tmp.cleanup()

    def test_predict_lists_its_implications_for_the_decision_question(self):  # v1.3 (d): no delta question
        q = "- Decision: enter commercial termite work in 2027, or not."
        spec = lambda n: {"mode": "predict", "key": f"depth:predict:{n}", "question": q,  # noqa: E731
                          "consensus_card": fx.consensus_card(self.cons)}
        _, ok, why = fx.finish(self.run, "redteam", spec(1),
                               lambda j: {f"depth/predict/{j}.json": {"question": q, "implications": ["drywood grows"]}})
        self.assertTrue(ok, why)
        for n, body in enumerate(({"question": "another", "implications": ["x"]},
                                  {"question": q, "answer": "drywood"},  # the v1.2 shape: an answer, no list
                                  {"question": q, "implications": []},
                                  {"question": q, "implications": "drywood grows"},
                                  {"question": q, "implications": ["drywood grows", ""]},
                                  {"question": q, "implications": [f"item {i}" for i in range(21)]}), 2):
            with self.subTest(body=body):
                _, ok, why = fx.finish(self.run, "redteam", spec(n), lambda j, b=body: {f"depth/predict/{j}.json": b})
                self.assertFalse(ok)
                self.assertIn("implications", why)

    def predict_sample(self, implications=("drywood work grows faster than commercial work",)):
        n = len(dio.complete_keys(self.run, "depth:predict:")) + 1
        return fx.seed_done(self.run, "redteam", {"mode": "predict", "key": f"depth:predict:{n}", "question": "q"},
                            lambda j: {f"depth/predict/{j}.json": {"question": "q", "implications": list(implications)}})

    def test_predict_match_rules_every_pair(self):
        r01, r02 = self.predict_sample(), self.predict_sample(("commercial stays larger",))
        pairs = [{"delta": "d1", "sample": r01}, {"delta": "d1", "sample": r02}]
        _, ok, why = fx.finish(self.run, "judge", {"mode": "predict-match", "key": "m1", "pairs": pairs},
                               lambda j: {f"depth/predict-match/{j}.json": {"matches": [
                                   {"delta": "d1", "sample": r01, "stated": True, "quote": ""}]}})
        self.assertIn(f"missing d1/{r02}", why)
        _, ok, why = fx.finish(self.run, "judge", {"mode": "predict-match", "key": "m2", "pairs": pairs},
                               lambda j: {f"depth/predict-match/{j}.json": {"matches": [
                                   {"delta": "d1", "sample": r01, "stated": True, "quote": ""},
                                   {"delta": "d1", "sample": r02, "stated": False}]}})
        self.assertIn("a stated match quotes the sample", why)

    def test_a_malformed_sample_never_crashes_the_match_check(self):  # review M4: a file written over a done job's
        r01 = self.predict_sample()
        pairs = [{"delta": "d1", "sample": r01}]
        for n, imps in enumerate((5, True, "drywood work grows faster", None, {"a": 1}), 1):
            with self.subTest(implications=imps):
                dio.dump(self.run / "depth" / "predict" / f"{r01}.json", {"question": "q", "implications": imps})
                _, ok, why = fx.finish(self.run, "judge", {"mode": "predict-match", "key": f"mm{n}", "pairs": pairs},
                                       lambda j: {f"depth/predict-match/{j}.json": {"matches": [
                                           {"delta": "d1", "sample": r01, "stated": True, "quote": "drywood"}]}})
                self.assertFalse(ok)
                self.assertIn("implications", why)

    def test_a_stated_match_quotes_an_implication_of_its_sample(self):  # v1.3: the delta is in the sample's list
        r01, r02 = self.predict_sample(), self.predict_sample(("commercial stays larger",))
        pairs = [{"delta": "d1", "sample": r01}, {"delta": "d1", "sample": r02}]
        body = lambda quote: {"matches": [{"delta": "d1", "sample": r01, "stated": True, "quote": quote},  # noqa: E731
                                          {"delta": "d1", "sample": r02, "stated": False}]}
        _, ok, why = fx.finish(self.run, "judge", {"mode": "predict-match", "key": "m3", "pairs": pairs},
                               lambda j: {f"depth/predict-match/{j}.json": body("drywood is the better bet")})
        self.assertFalse(ok)
        self.assertIn("implications", why)
        _, ok, why = fx.finish(self.run, "judge", {"mode": "predict-match", "key": "m4", "pairs": pairs},
                               lambda j: {f"depth/predict-match/{j}.json": body("Drywood work  grows faster")})
        self.assertTrue(ok, why)

    def referee(self, fm, body, key=None):
        return fx.finish(self.run, "redteam", {"mode": "referee", "failure_mode": fm, "key": key or f"referee:{fm}"},
                         lambda j: {f"depth/referees/{j}.json": body})

    def test_referees(self):
        major = lambda n: {"rank": n, "target": "d1", "claim": "x", "rows": [], "disputes": ["d1"]}  # noqa: E731
        _, ok, why = self.referee("M4", {"failure_mode": "M4", "majors": [major(1), major(2), major(3), major(4)]})
        self.assertIn("at most three", why)
        _, ok, why = self.referee("M3", {"failure_mode": "M3", "majors": [], "rulings": []}, key="m3a")
        self.assertIn("M3 rules every delta: d1", why)
        _, ok, why = self.referee("M3", {"failure_mode": "M3", "majors": [major(1)], "rulings": [fx.ruling("d1")]})
        self.assertTrue(ok, why)
        _, ok, why = self.referee("M6", {"failure_mode": "M4", "majors": []})
        self.assertIn('"failure_mode": "M6"', why)
        _, ok, why = self.referee("M6", {"failure_mode": "M6", "majors": [{**major(1), "rows": [1]}]}, key="m6b")
        self.assertIn("each major needs rank", why)
        _, ok, why = self.referee("M6", {"failure_mode": "M6", "majors": [{**major(1), "rank": True}]}, key="m6c")
        self.assertFalse(ok)
        self.assertIn("each major needs rank", why)

    def test_a_referee_major_names_a_real_target_and_its_stance(self):  # v1.3 review C1, I2
        major = lambda **m: {"rank": 1, "target": self.th, "claim": "x", "rows": ["c02-002"],  # noqa: E731
                             "disputes": [], **m}
        for n, (m, want) in enumerate(((major(target="d 1"), "target"), (major(target="o99"), "target"),
                                       ({k: v for k, v in major().items() if k != "disputes"}, "disputes"),
                                       (major(disputes="d1"), "disputes"), (major(disputes=["d1", 5]), "disputes")), 1):
            with self.subTest(major=m):
                _, ok, why = self.referee("M4", {"failure_mode": "M4", "majors": [m]}, key=f"m4-{n}")
                self.assertFalse(ok)
                self.assertIn(want, why)
        # re-review I-a: the stance's scope is never refused; gate (f) ignores what falls outside it
        for n, m in enumerate((major(), major(disputes=["d1"]), major(target="D1", disputes=["d1"]),
                               major(disputes=["d9"]), major(target=self.cons, disputes=["d1"]),
                               major(target="d1", disputes=[])), 1):
            _, ok, why = self.referee("M4", {"failure_mode": "M4", "majors": [m]}, key=f"m4-ok{n}")
            self.assertTrue(ok, why)

    def test_an_m3_major_ruling_cites_its_rows(self):  # v1.3 review I1: it becomes a rejectable flag
        _, ok, why = self.referee("M3", {"failure_mode": "M3", "majors": [],
                                         "rulings": [fx.ruling("d1", major=True)]}, key="m3-r1")
        self.assertFalse(ok)
        self.assertIn("major_rows", why)
        _, ok, why = self.referee("M3", {"failure_mode": "M3", "majors": [], "rulings": [
            {**fx.ruling("d1", major=True), "major_rows": ["c02-002"]}]}, key="m3-r2")
        self.assertTrue(ok, why)

    RT_ANALYSIS = ("# Analysis\n\n## Answer\nGrow drywood work first: drywood treatments grew 12% [c02-003], while "
                   "commercial work\nis 2.5 to 4.0 million a year [c01-001, c02-002].\n\n## Evidence\n"
                   "- Commercial buyers in the metro pay on normal 30-day terms [c02-001].\n")
    RT_USED = {"c02-003": "Grow drywood work first: drywood treatments grew 12%, while commercial work is 2.5 to 4.0 "
                          "million a year.",
               "c01-001": "drywood treatments grew 12% [c02-003], while commercial work is 2.5 to 4.0 million a year "
                          "[c01-001, c02-002]",
               "c02-002": "while commercial work is 2.5 to 4.0 million a year",
               "c02-001": "- Commercial buyers in the metro pay on normal 30-day terms [c02-001]."}

    def red_team(self, body, key, analysis=True, result=None, inputs=None):
        """A depth-redteam job as depth.py s_redteam specs it, its analysis seeded first: (job, ok, why)."""
        target = (f"analysis/{fx.seed_a01(self.run, self.RT_ANALYSIS)}.md" if analysis is True
                  else analysis or "analysis/a99.md")
        spec = {"mode": "depth-redteam", "key": key,
                "inputs": ["depth/chain.json", "depth/delta.json", target] if inputs is None else inputs}
        body = body(target) if callable(body) else body
        return fx.finish(self.run, "redteam", spec,
                         lambda j: {f"analysis/{j}.redteam.md": "# Red team", f"depth/redteam/{j}.json": body},
                         result=result)

    def rt_body(self, target, **over):
        measured = [{"cited": c, "line": "measured: analysts / survey / metro firms / none / 40", "used": u,
                     "mismatch": False} for c, u in self.RT_USED.items()]
        return {"read": ["depth/chain.json", "depth/delta.json", target], "deltas": ["d1"],
                "quotes": ["Grow drywood work first: drywood treatments grew 12%, while commercial work",
                           "Commercial buyers in the metro pay on normal 30-day terms"],
                "headline": {"probability": 55, "line": "55% that commercial entry meets the win condition"},
                "power": [{"line": "n=5 pilot accounts cannot separate go from no-go", "separates": False}],
                "measured": measured,
                "majors": [{"target": "d1", "claim": "drywood growth is one survey", "rows": ["c02-003"],
                            "disputes": ["d1"]}], **over}

    def test_a_red_team_major_names_a_real_target_and_its_stance(self):  # v1.3 review C1, I2
        rt = lambda **m: (lambda t: self.rt_body(t, majors=[  # noqa: E731
            {"target": "d1", "claim": "x", "rows": ["c02-003"], "disputes": ["d1"], **m}]))
        for n, (over, want) in enumerate((({"target": "delta d1"}, "target"),
                                          ({"disputes": None}, "disputes"),
                                          ({"disputes": "d1"}, "disputes")), 1):
            with self.subTest(over=over):
                body = rt(**over)
                if over.get("disputes", 0) is None:
                    body = lambda t, b=body: {**b(t), "majors": [  # noqa: E731
                        {k: v for k, v in b(t)["majors"][0].items() if k != "disputes"}]}
                _, ok, why = self.red_team(body, f"rt-t{n}")
                self.assertFalse(ok)
                self.assertIn(want, why)
        _, ok, why = self.red_team(rt(target=" D1 "), "rt-ok1")  # matched after strip and lower case
        self.assertTrue(ok, why)
        _, ok, why = self.red_team(rt(target=self.cons, disputes=[]), "rt-ok2")
        self.assertTrue(ok, why)
        for n, over in enumerate(({"disputes": []}, {"target": self.cons, "disputes": ["d1"]}), 3):  # re-review I-a
            _, ok, why = self.red_team(rt(**over), f"rt-ok{n}")
            self.assertTrue(ok, why)

    def test_the_depth_red_team_writes_its_three_lines(self):  # R2 step-3 lines
        _, ok, why = self.red_team(self.rt_body, "redteam")
        self.assertTrue(ok, why)
        line = lambda t: {**self.rt_body(t), "measured": [  # noqa: E731
            {**self.rt_body(t)["measured"][0], "line": "measured: analysts"}]}
        _, ok, why = self.red_team(line, "rt2")
        self.assertIn("measured: role / task / population / model / n", why)
        _, ok, why = self.red_team(lambda t: self.rt_body(t, headline={"probability": 155, "line": "155%"}), "rt3")
        self.assertIn('"headline": {"probability"', why)
        _, ok, why = self.red_team(lambda t: self.rt_body(t, majors=[{"target": "d1", "claim": "x", "rows": [None]}]),
                                   "rt4")
        self.assertIn("majors lists each finding", why)

    def test_a_red_team_that_did_not_read_the_analysis_is_refused(self):  # D9 diagnosis: fail closed
        for key, read in (("rt-no-a", ["depth/chain.json", "depth/delta.json"]), ("rt-none", None),
                          ("rt-str", "everything")):
            _, ok, why = self.red_team(lambda t, read=read: {**self.rt_body(t), "read": read}, key)
            self.assertFalse(ok, key)
            self.assertIn('"read"', why)
            self.assertIn("blocked", why)
        _, ok, why = self.red_team(lambda t: {**self.rt_body(t), "read": [t, "depth/chain.json"]}, "rt-no-delta")
        self.assertIn("missing depth/delta.json", why)
        # a read named as RUN/... or as an absolute path is the same file
        _, ok, why = self.red_team(lambda t: {**self.rt_body(t), "read": [
            "RUN/depth/chain.json", str(self.run / "depth" / "delta.json"), f"RUN/{t}"]}, "rt-paths")
        self.assertTrue(ok, why)

    def test_a_red_team_whose_analysis_is_missing_must_end_blocked(self):
        _, ok, why = self.red_team(self.rt_body, "rt-missing", analysis="analysis/a99.md")
        self.assertFalse(ok)
        self.assertIn("analysis/a99.md does not exist", why)
        self.assertIn('"status": "blocked"', why)
        jid, ok, why = self.red_team(self.rt_body, "rt-blocked", analysis="analysis/a99.md",
                                     result={"status": "blocked", "routes": ["analysis/a99.md: missing"]})
        self.assertTrue(ok, why)
        self.assertEqual(dio.job_state(self.run, jid), "blocked")

    def test_a_spec_without_an_analysis_falls_back_to_the_latest_one(self):
        target = f"analysis/{fx.seed_a01(self.run, self.RT_ANALYSIS)}.md"
        _, ok, why = self.red_team(lambda t: {**self.rt_body(target), "read": ["depth/chain.json"]}, "rt-fb",
                                   analysis=target, inputs=["depth/chain.json"])
        self.assertFalse(ok)
        self.assertIn(f"missing {target}", why)
        _, ok, why = self.red_team(lambda t: self.rt_body(target), "rt-fb2", analysis=target, inputs=[])
        self.assertTrue(ok, why)

    def test_every_row_the_analysis_cites_gets_a_measured_entry(self):
        drop = lambda t: {**self.rt_body(t), "measured": [  # noqa: E731
            m for m in self.rt_body(t)["measured"] if m["cited"] != "c02-002"]}
        _, ok, why = self.red_team(drop, "rt-cover")
        self.assertFalse(ok)
        self.assertIn("missing c02-002", why)

    def test_used_must_be_the_sentence_that_cites_the_row(self):
        def used(rid, text):
            return lambda t: {**self.rt_body(t), "measured": [
                {**m, "used": text} if m["cited"] == rid else m for m in self.rt_body(t)["measured"]]}
        for key, rid, text in (
                ("rt-u1", "c02-001", "Grow drywood work first"),  # in the analysis, but not where c02-001 is cited
                ("rt-u2", "c02-003", "drywood treatments grew 12% a year in the metro"),  # a paraphrase
                ("rt-u3", "c02-003", "12%"),  # too short to be the sentence
                ("rt-u4", "c02-003", None), ("rt-u5", "c02-003", "")):
            _, ok, why = self.red_team(used(rid, text), key)
            self.assertFalse(ok, key)
            self.assertIn('"used"', why, key)
            self.assertIn(rid, why, key)
        _, ok, why = self.red_team(used("c02-003", ["drywood"]), "rt-u6")
        self.assertFalse(ok)
        self.assertIn("used", why)
        # curly quotes, dashes and markdown emphasis are no difference
        _, ok, why = self.red_team(used("c02-001", "Commercial buyers in the metro pay on *normal* 30-day terms"),
                                   "rt-u7")
        self.assertTrue(ok, why)
        # an elided quote: parts copied exactly, in order, within the citing paragraph (review M1)
        for key, text in (("rt-u8", "Grow drywood work first ... while commercial work is 2.5 to 4.0 million"),
                          ("rt-u9", "Grow drywood work first\u2026 drywood treatments grew 12%")):
            _, ok, why = self.red_team(used("c02-003", text), key)
            self.assertTrue(ok, (key, why))
        for key, text in (("rt-u10", "while commercial work is 2.5 ... Grow drywood work first"),  # out of order
                          ("rt-u11", "Grow drywood work first ... 12%")):  # a part under three words
            _, ok, why = self.red_team(used("c02-003", text), key)
            self.assertFalse(ok, key)

    def test_the_red_team_proves_it_read_the_chain_and_the_analysis_text(self):  # review C1(b), M6
        _, ok, why = self.red_team(lambda t: self.rt_body(t, deltas=[]), "rt-d1")
        self.assertIn('"deltas"', why)
        _, ok, why = self.red_team(lambda t: self.rt_body(t, quotes=None), "rt-q1")
        self.assertIn('"quotes"', why)
        _, ok, why = self.red_team(lambda t: self.rt_body(t, quotes=["Grow drywood work first: drywood treatments "
                                                                     "grew 12%, while commercial work"]), "rt-q2")
        self.assertIn('"quotes"', why)  # one quote is not two
        _, ok, why = self.red_team(lambda t: self.rt_body(t, quotes=[
            "Commercial buyers in the metro pay on normal 30-day terms",
            "Commercial buyers in the metro pay on normal 30-day terms"]), "rt-q3")
        self.assertIn("answer section", why)  # none from the answer section
        _, ok, why = self.red_team(lambda t: self.rt_body(t, quotes=[
            "Grow drywood work first: drywood treatments grew 12%, while commercial work",
            "Commercial buyers everywhere pay on normal 30-day terms always"]), "rt-q4")
        self.assertIn("not found", why)  # a paraphrase
        _, ok, why = self.red_team(lambda t: self.rt_body(t, quotes=["Grow drywood work first", "drywood treatments"]),
                                   "rt-q5")
        self.assertIn("8 words", why)

    def test_a_missing_input_other_than_the_analysis_also_ends_blocked(self):
        (self.run / "depth" / "delta.json").unlink()
        _, ok, why = self.red_team(self.rt_body, "rt-nodelta")
        self.assertFalse(ok)
        self.assertIn("depth/delta.json does not exist", why)
        self.assertIn('"status": "blocked"', why)


REAL = Path(__file__).resolve().parent / "fixtures" / "depth" / "analyses"


class RealCitationFormsTest(unittest.TestCase):
    """Review C1: real analyses cite rows in parentheses, bare and as ranges, not in brackets. Copies of the M2
    termite a01 (a real run's analysis) and of discovery-a01.md, a synthetic analysis with the layout and citation
    forms of a real discovery-question analysis (never written in place)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, self.cons, self.th)

    def tearDown(self):
        self.tmp.cleanup()

    def analysis(self, name):
        text = (REAL / name).read_text()
        return f"analysis/{fx.seed_a01(self.run, text)}.md", text

    def test_the_scan_finds_parenthesized_bare_and_range_citations(self):
        m2 = (REAL / "m2-termite-a01.md").read_text()
        rows = depth_cards.cited_rows(m2)
        self.assertEqual(dio.cited_in_text(m2), set())  # the bracket-only scan saw none of them
        self.assertGreater(len(rows), 100)
        for r in ("c07-008", "calc-038", "c35-001", "c35-019", "calc-097", "calc-108"):
            self.assertIn(r, rows)
        ans = depth_cards.answer_rows(m2)
        self.assertIn("calc-038", ans)
        self.assertNotIn("c15-001", ans)  # cited above the answer section, not in it
        sh = (REAL / "discovery-a01.md").read_text()
        self.assertGreater(len(depth_cards.cited_rows(sh)), 100)
        self.assertIn("calc-025", depth_cards.cited_rows(sh))  # "calc-001 to calc-025"
        self.assertTrue(depth_cards.answer_rows(sh))
        self.assertEqual(depth_cards.cited_rows("see [c01-002, c02-003] and (r01-001 to r01-003); covid-19, x1-2"),
                         ["c01-002", "c02-003", "r01-001", "r01-003"])

    def body(self, target, text, rows):
        units = {r: depth_cards.citing_units(text, r)[0] for r in rows}
        sec = depth_cards.answer_section(text)
        sents = [s for s in (" ".join(x.split()) for x in sec.split(". ")) if len(s.split()) >= 10]
        return {"read": ["depth/chain.json", "depth/delta.json", target], "deltas": ["d1"],
                "quotes": [sents[0], sents[1]],
                "headline": {"probability": 60, "line": "60%; the staged entry meets the contribution rule"},
                "power": [], "majors": [],
                "measured": [{"cited": r, "line": "measured: buyers / spend / metro firms / census / 40", "used": u,
                              "mismatch": False} for r, u in units.items()]}

    def finish(self, key, body):
        return fx.finish(self.run, "redteam", {"mode": "depth-redteam", "key": key, "inputs": [
            "depth/chain.json", "depth/delta.json", body["read"][2]]},
            lambda j: {f"analysis/{j}.redteam.md": "# Red team", f"depth/redteam/{j}.json": body})

    def test_a_blind_red_team_is_refused_on_a_real_analysis(self):
        for name in ("m2-termite-a01.md", "discovery-a01.md"):
            target, text = self.analysis(name)
            blind = {**self.body(target, text, []), "measured": []}
            _, ok, why = self.finish(f"blind-{name}", blind)
            self.assertFalse(ok, name)
            self.assertIn("measured needs an entry for every row the answer section", why)

    def test_a_red_team_that_read_a_real_analysis_passes_with_a_bounded_coverage(self):  # review I5
        target, text = self.analysis("m2-termite-a01.md")
        must = depth_cards.answer_rows(text)
        rest = [r for r in depth_cards.cited_rows(text) if r not in must]
        need = depth_cards.REDTEAM_MIN
        _, ok, why = self.finish("rt-real-1", self.body(target, text, must + rest[:need - len(must) - 1]))
        self.assertFalse(ok)
        self.assertIn(f"at least {need}", why)
        self.assertIn("depth.py redteam-inventory", why)
        jid, ok, why = self.finish("rt-real-2", self.body(target, text, must + rest[:need - len(must)]))
        self.assertTrue(ok, why)
        inv = depth.redteam_inventory(self.run, jid)
        self.assertEqual((inv["analysis"], inv["answer_rows"], inv["min_entries"]), (target, must, need))
        self.assertNotIn("units", json.dumps(inv))  # IDs only: the sentences still need a read of the analysis
        with self.assertRaises(ValueError):  # a job that is not a depth red team
            depth.redteam_inventory(self.run, dio.keyed(self.run)["analyze:depth"])


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name, qtypes=("discovery",))

    def tearDown(self):
        self.tmp.cleanup()

    def sweep(self, block, queries, key="screen:j01:b", must=()):
        tsv = "tool\tlang\tquery\tresults\tkept\n" + "".join(f"websearch\ten\t{q}\t10\t1\n" for q in queries)
        return fx.finish(self.run, "collect", {"question": "sweep", "key": key, "sweep": True, "card": "j01",
                                               "must_include": list(must)},
                         lambda j: {f"evidence/{j}.jsonl": json.dumps(fx.row(f"{j}-001", *fx.SCREEN_ROWS["drywood"], "s")) + "\n",
                                    f"searchlog/{j}.tsv": tsv},
                         result={"sweep": block})

    def test_every_sweep_query_is_logged(self):
        _, ok, why = self.sweep(fx.sweep_block(), fx.sweep_queries()[:3])
        self.assertIn("log every sweep query", why)
        _, ok, why = self.sweep(fx.sweep_block(), fx.sweep_queries(), key="k2")
        self.assertTrue(ok, why)

    def test_the_second_sweep_searches_what_the_first_did_not(self):
        _, ok, why = self.sweep(fx.sweep_block(), fx.sweep_queries(), key="sweep2:j01", must=["openvc"])
        self.assertIn("must also search openvc", why)

    def test_a_result_without_a_sweep_block(self):
        _, ok, why = self.sweep(None, [], key="k3")
        self.assertIn('needs "sweep"', why)

    def test_found_names_and_competitor_names_are_names(self):  # the recall control reads them as the players are
        for n, block in enumerate(({**fx.sweep_block(), "found_names": ["Firm Q", 7]},
                                   {**fx.sweep_block(), "found_names": ["Firm Q", " "]}), 1):
            _, ok, why = self.sweep(block, fx.sweep_queries(), key=f"f{n}")
            self.assertFalse(ok)
            self.assertIn("sweep.found_names lists names", why)
        _, ok, why = self.sweep({**fx.sweep_block(), "found_names": ["Firm Q", "Inc."]}, fx.sweep_queries(), key="f3")
        self.assertFalse(ok)
        self.assertIn("'Inc.' is only a legal suffix", why)
        block = {**fx.sweep_block(), "competitors": [{"name": ["Firm Q"], "row": ""}]}
        _, ok, why = self.sweep(block, fx.sweep_queries(), key="c1")
        self.assertFalse(ok)
        self.assertIn("each competitor needs a name", why)


if __name__ == "__main__":
    unittest.main()
