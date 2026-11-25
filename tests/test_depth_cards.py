"""Depth cards (D1, D2): the consensus, thesis and inherited modes validate, and depth.py check's refusals (T8, T9)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import jobs

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer, independent survey"}],
       "losing": ["c01-001"], "caps": [], "claims_check": []}


class ConsensusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def consensus(self, key="depth:consensus", **over):
        return fx.finish(self.run, "judge", {"mode": "consensus", "key": key},
                         lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j, **over)})

    def test_a_full_consensus_card_validates(self):  # T8
        _, ok, why = self.consensus()
        self.assertTrue(ok, why)

    def test_a_thin_consensus_card_is_refused(self):  # T9: missing size, timing or conditions
        for k in ("size", "timing", "conditions"):
            _, ok, why = self.consensus(key=f"depth:consensus:{k}", **{k: ""})
            self.assertFalse(ok)
            self.assertIn(f"attempt 1: the consensus card must state {k}", why)

    def test_claims_need_ids_and_rows(self):
        _, ok, why = self.consensus(claims=[{"claim": "no id", "rows": ["c01-001"]}])
        self.assertFalse(ok)
        self.assertIn("unique ids", why)

    def test_unusable_rows_are_refused(self):
        _, ok, why = self.consensus(mechanism=[{"step": "x", "rows": ["c09-001"]}])
        self.assertFalse(ok)
        self.assertIn("not usable", why)

    def test_campaign_judge_modes_are_unchanged(self):  # baseline: a rank judge still checks analysis/judges/
        _, ok, why = fx.finish(self.run, "judge", {"mode": "rank", "key": "rank:1"},
                               lambda j: {f"analysis/judges/{j}.json": {"ranks": [{"strategy": "s", "rank": 1, "why": "w"}]}})
        self.assertTrue(ok, why)
        _, ok, why = fx.finish(self.run, "judge", {"mode": "oops", "key": "rank:2"},
                               lambda j: {f"analysis/judges/{j}.json": {}})
        self.assertIn("judge spec mode must be one of", why)


class ThesisTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons = fx.seed_done(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                                 lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})

    def tearDown(self):
        self.tmp.cleanup()

    def thesis(self, direction="else", spec=None, **over):
        return fx.finish(self.run, "strategist", {"mode": "thesis", "direction": direction,
                                                  "key": f"depth:thesis:{direction}", **(spec or {})},
                         lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, direction, self.cons, **over)})

    def test_a_full_thesis_validates(self):  # T8
        _, ok, why = self.thesis()
        self.assertTrue(ok, why)

    def test_no_first_unjustified_step_uses_an_attempt(self):  # T8
        jid, ok, why = self.thesis(first_unjustified_step="")
        self.assertFalse(ok)
        self.assertTrue(why.startswith("attempt 1: the card misses first_unjustified_step"), why)
        self.assertEqual((self.run / "jobs" / f"{jid}.attempts").read_text().split()[0], "1")

    def test_a_list_where_an_id_belongs_is_refused_not_raised(self):  # a crash in mark-done would stop the run
        jid, ok, why = self.thesis(attack=[{"claim": ["C1"], "rows": ["c02-002"]}])
        self.assertFalse(ok)
        self.assertIn("attempt 1: malformed depth output of the strategist thesis job", why)
        self.assertEqual((self.run / "jobs" / f"{jid}.attempts").read_text().split()[0], "1")

    def test_attack_names_consensus_claims_and_the_rival_is_the_consensus_card(self):
        _, ok, why = self.thesis(attack=[{"claim": "C9", "rows": ["c02-002"]}])
        self.assertFalse(ok)
        self.assertIn("attack must list consensus claims (C1, C2)", why)
        _, ok, why = self.thesis(direction="anomaly", discriminating_check={"check": "x", "rival": "o99"})
        self.assertFalse(ok)
        self.assertIn(f'"rival": "{self.cons}"', why)

    def test_a_contrarian_card_takes_another_position(self):
        _, ok, why = self.thesis(direction="contrarian", spec={"contrarian": True}, position_id="enter-commercial")
        self.assertFalse(ok)
        self.assertIn("position_id must differ", why)

    def test_folder_blind_cites_only_the_public_pack(self):
        _, ok, why = self.thesis(direction="folder-blind")  # cites prior row c01-002
        self.assertIn("folder-blind card cites only the public pack: c01-002", why)
        mech = [{"step": "drywood demand grows", "rows": ["c02-003"]}, {"step": "buyers pay", "rows": ["c02-001"]}]
        jid = jobs.new_job(self.run, "strategist", {"mode": "thesis", "direction": "folder-blind",
                                                    "key": "depth:thesis:folder-blind"})
        fx.write(self.run, f"depth/cards/{jid}.json", fx.thesis_card(jid, "folder-blind", self.cons, mechanism=mech))
        fx.write(self.run, f"jobs/{jid}.result.json", {"status": "complete", "outputs": [f"depth/cards/{jid}.json"]})
        ok, why = jobs.validate(self.run, jid)
        self.assertTrue(ok, why)

    def test_a_losing_reconcile_row_needs_its_pair(self):  # T9
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": REC, "depth/reconcile.md": "c02-002 beats c01-001"})
        _, ok, why = self.thesis(attack=[{"claim": "C1", "rows": ["c01-001"]}])
        self.assertIn("cites losing row c01-001 without its pair c02-002", why)
        _, ok, why = self.thesis(direction="defer", attack=[{"claim": "C1", "rows": ["c01-001", "c02-002"]}])
        self.assertTrue(ok, why)

    def test_inherited_mode(self):
        _, ok, why = fx.finish(self.run, "strategist", {"mode": "inherited", "key": "depth:inherited"},
                               lambda j: {f"depth/cards/{j}.json": fx.inherited_card(j, self.cons)})
        self.assertTrue(ok, why)
        _, ok, why = fx.finish(self.run, "strategist", {"mode": "inherited", "key": "depth:inherited:2"},
                               lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, "else", self.cons)})
        self.assertIn('"origin": "inherited"', why)

    def test_an_unknown_mode_is_refused(self):
        _, ok, why = fx.finish(self.run, "strategist", {"mode": "consensus", "key": "x"},
                               lambda j: {f"depth/cards/{j}.json": {}})
        self.assertIn("mode 'consensus' is not a depth mode of a strategist job", why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "consensus", "key": "x2"},
                               lambda j: {f"depth/x/{j}.json": {}})
        self.assertIn("mode 'consensus' is not a depth mode of an analyze job", why)

    def test_a_thesis_needs_a_known_direction(self):
        for k, spec in (("none", {}), ("bogus", {"direction": "bogus"})):
            _, ok, why = fx.finish(self.run, "strategist", {"mode": "thesis", "key": f"depth:thesis:{k}", **spec},
                                   lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, "else", self.cons)})
            self.assertFalse(ok)
            self.assertIn("a thesis job needs a direction, one of", why)


class DiscoveryCardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name, qtypes=("discovery",))
        self.cons = fx.seed_done(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                                 lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})

    def tearDown(self):
        self.tmp.cleanup()

    def test_discovery_cards_carry_pending_fields_and_a_capability_row(self):
        _, ok, why = fx.finish(self.run, "strategist", {"mode": "thesis", "direction": "anomaly", "key": "t1"},
                               lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, "anomaly", self.cons)})
        self.assertIn("pending business fields", why)

    def test_a_discovery_consensus_card_names_its_players_as_strings(self):  # the sweeps' recall control
        for n, players in enumerate(([], ["Firm Q", ""], ["Firm Q", "  "], [{"name": "Firm Q"}], "Firm Q"), 1):
            _, ok, why = fx.finish(self.run, "judge", {"mode": "consensus", "key": f"depth:consensus:p{n}"},
                                   lambda j, p=players: {f"depth/cards/{j}.json": fx.consensus_card(j, players=p)})
            self.assertFalse(ok, players)
            self.assertIn("names its players", why)
        _, ok, why = fx.finish(self.run, "judge", {"mode": "consensus", "key": "depth:consensus:ok"},
                               lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})
        self.assertTrue(ok, why)

    def test_a_refuted_capability_row_needs_its_overturning_row(self):  # T9
        rec = {**REC, "pairs": [], "losing": [], "claims_check": [{"row": "c02-004", "verdict": "refuted", "rows": []}]}
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": rec, "depth/reconcile.md": "claims check"})
        extras = {**fx.discovery_extras(), "capability_row": "c02-004"}
        _, ok, why = fx.finish(self.run, "strategist", {"mode": "thesis", "direction": "anomaly", "key": "t2"},
                               lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, "anomaly", self.cons, **extras)})
        self.assertIn("capability_row c02-004 is refuted", why)
        extras["overturning_row"] = "c02-003"
        _, ok, why = fx.finish(self.run, "strategist", {"mode": "thesis", "direction": "demand-pull", "key": "t3"},
                               lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, "demand-pull", self.cons, **extras)})
        self.assertTrue(ok, why)


class NoFlagTest(unittest.TestCase):
    """A run without `depth: v1` stays baseline: a depth mode name alone never routes a job to depth_cards."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        plan = json.loads((self.run / "plan.json").read_text())
        del plan["depth"]
        fx.write(self.run, "plan.json", plan)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_collect_job_with_a_depth_mode_name_validates(self):
        row = {"id": "x", "state": "found", "snapshot": "sources/a.txt", "claim": "c", "quote": "Q"}
        _, ok, why = fx.finish(self.run, "collect", {"mode": "extract", "key": "gap:1"},
                               lambda j: {f"evidence/{j}.jsonl": json.dumps({**row, "id": f"{j}-001"}) + "\n"})
        self.assertTrue(ok, why)

    def test_a_consensus_judge_gets_the_baseline_mode_check(self):
        _, ok, why = fx.finish(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                               lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})
        self.assertFalse(ok)
        self.assertIn("judge spec mode must be one of", why)


if __name__ == "__main__":
    unittest.main()
