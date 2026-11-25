"""Consuming the stage (D5 swap and quorums, D7 analyze:redteam, D8 engine hooks): the swap rule, quorums, the split
retry and the void (T13), the analyze:redteam sections (T11), the void hold on the writer, and built_on prefixes."""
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
import resolve

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer survey"}],
       "losing": ["c01-001"], "caps": [], "claims_check": []}
BEYOND = "## Beyond the expert default\n- [delta:d1] drywood growth outweighs commercial size [c02-003]; M3: absent.\n"
LOCAL = "## Where local and web evidence disagree\n- c02-002 wins over the carried c01-001 (newer survey).\n"


class SwapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th, self.other) = fx.seed_cards(self.run, ("else", "anomaly"))
        dio.dump(self.run / "depth" / "selection.json", {"top": self.th, "slot": self.other, "consensus": self.cons,
                                                         "order": [self.th, self.other, self.cons]})

    def tearDown(self):
        self.tmp.cleanup()

    def major(self, fm, target, rows=("c02-002",)):
        return fx.seed_referee(self.run, fm, majors=[{"rank": 1, "target": target, "claim": "fails", "rows": list(rows)}])

    def test_no_failure_no_swap(self):
        self.assertEqual(depth_gate.swap(self.run)["lead"], self.th)

    def test_a_row_backed_m4_failure_of_the_top_card_swaps_once(self):  # T10 swap.json
        self.major("M4", self.th)
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["swapped"]), (self.other, True))

    def test_a_major_without_rows_or_rejected_with_a_row_does_not_swap(self):
        m4 = self.major("M4", self.th, rows=())
        self.assertFalse(depth_gate.swap(self.run)["swapped"])
        m6 = self.major("M6", self.th)
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"},
                     lambda j: {f"depth/answers/{j}.json": {"answers": [
                         {"flag": f"referee:M6:{m6}:1", "status": "rejected", "rows": ["c02-003"]}]}})
        self.assertFalse(depth_gate.swap(self.run)["swapped"], m4)

    def test_both_fail_and_none_remains_the_consensus_card_leads(self):
        fx.seed_referee(self.run, "M4", majors=[{"rank": 1, "target": self.th, "claim": "x", "rows": ["c02-002"]}])
        fx.seed_referee(self.run, "M6", majors=[{"rank": 1, "target": self.other, "claim": "y", "rows": ["c02-002"]}])
        sw = depth_gate.swap(self.run)
        self.assertEqual((sw["lead"], sw["consensus_leads"]), (self.cons, True))

    def test_the_rederiver_recommending_the_slot_card_swaps(self):
        fx.seed_done(self.run, "analyze", {"mode": "rederive", "key": "depth:rederive"},
                     lambda j: {f"depth/rederive/{j}.phase1.json": {"recommendation": "r", "card": self.other,
                                                                    "probability": 50},
                                f"depth/rederive/{j}.json": {"reproofs": []}})
        self.assertEqual(depth_gate.swap(self.run)["lead"], self.other)


class QuorumConsumptionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_quorums(self):
        self.assertEqual(depth_gate.quorum(self.run)[0], "pending")
        cons, ths = fx.seed_cards(self.run, ("else", "defer"))
        fx.seed_failed(self.run, "strategist", {"mode": "thesis", "direction": "anomaly", "key": "depth:thesis:anomaly"})
        self.assertEqual(depth_gate.quorum(self.run), ("skipped", "theses: 2 complete, below the quorum of 3"))

    def answer(self, status="failed"):
        if status == "failed":
            return fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        return fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})

    def test_a_failed_answer_gets_one_split_retry_then_consumed(self):  # T13
        self.assertEqual(depth_gate.consumption(self.run), "pending")
        self.answer()
        self.assertEqual(depth_gate.consumption(self.run), "retry-due")
        for n in (1, 2):
            fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": f"analyze:redteam:retry:{n}"})
        self.assertEqual(depth_gate.consumption(self.run), "consumed")

    def test_a_second_failure_voids_a_trial_and_flags_an_owner_run(self):  # T13
        self.answer()
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:1"})
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2"})
        self.assertEqual(depth_gate.consumption(self.run), "not-consumed")
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "C"})
        self.assertEqual(depth_gate.consumption(self.run), "void")

    def test_a_void_question_never_launches_its_writer(self):  # T13
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md"})
        self.assertIn(w, jobs.launchable(self.run)["launch"])
        dio.dump(self.run / "depth" / "void.json", {"reason": "stub"})
        self.assertIn(w, jobs.launchable(self.run)["held"])


class AnswerTest(unittest.TestCase):
    """analyze:redteam under depth (T11): every flag answered; the two sections the writer reads."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, self.th = fx.credited_stage(self.run)
        fx.seed_a01(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": REC, "depth/reconcile.md": "c02-002 c01-001"})
        self.flag = "reconcile:loser:c01-001"

    def tearDown(self):
        self.tmp.cleanup()

    def answer(self, text, answers, flags="all", key="analyze:redteam"):
        return fx.finish(self.run, "analyze", {"mode": "depth-answer", "key": key, "flags": flags},
                         lambda j: {f"analysis/{j}.md": text, f"depth/answers/{j}.json": {"answers": answers}})

    def test_full_answer(self):
        ans = [{"flag": self.flag, "status": "fixed", "note": "a02 now uses c02-002"}]
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, ans)
        self.assertTrue(ok, why)

    def test_refusals(self):
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, [], key="k1")
        self.assertIn(f"answer flag {self.flag}", why)
        rej = [{"flag": self.flag, "status": "rejected", "rows": []}]
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, rej, key="k2")
        self.assertIn("cite the usable row that rejects it", why)
        ans = [{"flag": self.flag, "status": "fixed", "note": "moved"}]
        _, ok, why = self.answer("# a02\n" + LOCAL, ans, key="k3")
        self.assertIn("Beyond the expert default", why)
        _, ok, why = self.answer("# a02\n## Beyond the expert default\nnothing\n" + LOCAL, ans, key="k4")
        self.assertIn("missing d1", why)
        _, ok, why = self.answer("# a02\n" + BEYOND + "## Where local and web evidence disagree\nc02-002\n", ans, key="k5")
        self.assertIn("missing c01-001", why)

    def test_answers_have_the_shape_the_gate_reads(self):  # depth_gate.rejected: a dict, rows a list of row IDs
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, [self.flag], key="s1")
        self.assertIn("each answer is an object", why)
        for n, rows in enumerate(("c02-003", [{"id": "c02-003"}], None)):
            _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, [{"flag": self.flag, "status": "rejected", "rows": rows}],
                                     key=f"s2:{n}")
            self.assertIn(f"answer {self.flag}: rows is a list of row IDs", why)
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, [{"flag": self.flag, "status": "fixed", "note": "moved",
                                                               "rows": "c02-002"}], key="s3")
        self.assertIn("rows is a list of row IDs", why)

    def test_a_rejection_cites_a_row_other_than_the_flags_own(self):  # as depth_gate.rejected counts it
        m4 = fx.seed_referee(self.run, "M4", majors=[{"rank": 1, "target": self.th, "claim": "one survey",
                                                      "rows": ["c02-002"]}])
        fid = f"referee:M4:{m4}:1"
        fixed = {"flag": self.flag, "status": "fixed", "note": "a02 now uses c02-002"}
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, [fixed, {"flag": fid, "status": "rejected",
                                                                      "rows": ["c02-002"]}], key="o1")
        self.assertIn(f"flag {fid} is rejected: cite the usable row that rejects it (not one of the flag's own rows: "
                      "c02-002)", why)
        _, ok, why = self.answer("# a02\n" + BEYOND + LOCAL, [fixed, {"flag": fid, "status": "rejected",
                                                                      "rows": ["c02-002", "c02-003"]}], key="o2")
        self.assertTrue(ok, why)

    def test_split_halves(self):  # T13: (referee and red-team flags) and (reconcile, rederive, assumption flags)
        _, ok, why = self.answer("# a\n" + BEYOND, [], flags="referee", key="analyze:redteam:retry:1")
        self.assertTrue(ok, why)
        ans = [{"flag": self.flag, "status": "fixed", "note": "moved"}]
        _, ok, why = self.answer("# a\n" + LOCAL, ans, flags="local", key="analyze:redteam:retry:2")
        self.assertTrue(ok, why)


class BuiltOnTest(unittest.TestCase):
    def test_screen_rows_are_load_bearing(self):  # D8 built_on prefixes
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            s = fx.seed_screen(run, "j01", "a", rows=["spend"])
            self.assertIn(f"{s}-001", jobs.built_on(run, resolve.load_ledger(run)))


if __name__ == "__main__":
    unittest.main()
