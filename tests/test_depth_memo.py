"""The grader's depth checks (D7): credited departures argued in the memo, the opening statements, reconcile pairs
and caps, the regulation line, and a grade that passes a flagged memo is refused (T12, T14)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import depth_cards
import depth_io as dio
import depth_memo

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer survey"}],
       "losing": ["c01-001"], "caps": [{"id": "CAP1", "quantity": "commercial work", "cap": 3.0, "unit": "USD million",
                                        "row": "c02-002", "applies_to": ["c01-001"], "bridge": "calc-002"}],
       "claims_check": []}
ARGUED = ("# Memo\n\n_Run x._\n\n## Answer\nGrow drywood work first [delta:d1]: drywood treatments grew 12% [c02-003], "
          "so the residential mechanism outruns commercial entry.\n\n## Residue\n- none\n")


def grade(failures=(), passed=None):
    crit = any(f["severity"] == "critical" for f in failures)
    return {"pass": (not crit) if passed is None else passed, "resolve_clean": True,
            "items": [{"id": "K03", "pass": True, "note": ""}], "failures": list(failures), "judgments": []}


class MemoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, self.th = fx.credited_stage(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"},
                     lambda j: {f"depth/answers/{j}.json": {"answers": []}})

    def tearDown(self):
        self.tmp.cleanup()

    def probs(self, text):
        fx.write(self.run, "deliverables/memo.md", text)
        return depth_memo.memo_problems(self.run, self.run / "deliverables" / "memo.md")

    def test_an_argued_credited_departure_passes(self):  # T14
        self.assertEqual(self.probs(ARGUED), [])

    def test_a_credited_departure_missing_from_the_memo_fails(self):  # T14 (fails on v3)
        p = self.probs("# Memo\n\n## Answer\nEnter commercial work [c01-001, c02-002].\n")
        self.assertEqual([x["kind"] for x in p], ["writing"])
        self.assertIn("credited departure d1 is not argued", p[0]["note"])
        p = self.probs("# Memo\n\n## Answer\nyes\n\n## Evidence\n[delta:d1] drywood [c02-003]\n")
        self.assertIn("not argued in the Answer or Key judgments", p[0]["note"])  # tag outside the decision sections

    def test_a_losing_row_alone_and_a_row_above_its_cap_fail(self):  # T12
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": REC, "depth/reconcile.md": "c02-002 c01-001"})
        notes = [x["note"] for x in self.probs(ARGUED + "\nCommercial work was 4.0 million [c01-001].\n")]
        self.assertTrue(any("losing row c01-001 without its pair c02-002" in n for n in notes))
        self.assertTrue(any("above cap CAP1" in n for n in notes))
        self.assertEqual(self.probs(ARGUED + "\nCommercial work: 4.0 or 2.5 million [c01-001, c02-002, calc-002].\n"), [])

    def test_a_row_in_another_unit_than_its_cap_needs_the_bridge(self):  # as build_flags' cap-unit flag
        rec = {**REC, "caps": [{**REC["caps"][0], "cap": 3000.0, "unit": "USD thousand"}]}
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": rec, "depth/reconcile.md": "c02-002 c01-001"})
        notes = [x["note"] for x in self.probs(ARGUED + "\nCommercial work: 4.0 or 2.5 million [c01-001, c02-002].\n")]
        self.assertEqual(len(notes), 1)
        self.assertIn("c01-001 (4.0 USD million) and cap CAP1 (3000.0 USD thousand) are in different units", notes[0])
        self.assertEqual(self.probs(ARGUED + "\nCommercial work: 4.0 or 2.5 million [c01-001, c02-002, calc-002].\n"), [])

    def test_a_regulatory_premise_needs_the_memo_line(self):
        ch = dio.load_dict(self.run / "depth" / "chain.json")
        ch["cards"][self.th]["assumptions"] = [fx.assumption(regulatory=True)]
        dio.dump(self.run / "depth" / "chain.json", ch)
        self.assertIn("supersession and program status not swept", self.probs(ARGUED)[0]["note"])
        self.assertEqual(self.probs(ARGUED + "\nSupersession and program status not swept.\n"), [])


class OpeningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def probs(self, text):
        fx.write(self.run, "deliverables/memo.md", text)
        return depth_memo.memo_problems(self.run, self.run / "deliverables" / "memo.md")

    def test_zero_credits_print_the_statement_and_fail_the_check(self):  # T14
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False)])
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        p = self.probs("# Memo\n\n## Answer\nEnter.\n")
        self.assertEqual(p[0]["kind"], "unfixable")
        self.assertIn(depth_memo.NOTHING, p[0]["note"])
        p = self.probs(f"# Memo\n\n{depth_memo.NOTHING}.\n\n## Answer\nEnter.\n")
        self.assertEqual(p, [{"kind": "unfixable", "note": "zero credited departures: the depth check fails"}])

    def test_an_unconsumed_stage_opens_the_memo(self):  # R2 failure rule, owner run
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:1"})
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2"})
        self.assertIn(depth_memo.NOT_CONSUMED, self.probs("# Memo\n\n## Answer\nEnter.\n")[0]["note"])
        self.assertEqual(self.probs(f"# Memo\n\n{depth_memo.NOT_CONSUMED}.\n\n## Answer\nEnter.\n"), [])

    def test_an_unfixable_problem_needs_an_unfixable_failure(self):
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:1"})
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2"})
        fx.write(self.run, "deliverables/memo.md", "# Memo\n\n## Answer\nEnter.\n")
        for key, kind, want in (("g1", "writing", False), ("g2", "unfixable", True)):
            fail = {"item": "depth", "kind": kind, "severity": "critical", "note": "not consumed"}
            _, ok, why = fx.finish(self.run, "grade", {"deliverable": "deliverables/memo.md", "key": key},
                                   lambda j, f=fail: {f"verification/{j}.grade.json": grade([f])})
            self.assertEqual(ok, want, why)
            if not want:
                self.assertIn("depth failures need kind unfixable", why)


class GradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        fx.credited_stage(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})

    def tearDown(self):
        self.tmp.cleanup()

    def grade(self, memo, body, key):
        fx.write(self.run, "deliverables/memo.md", memo)
        return fx.finish(self.run, "grade", {"deliverable": "deliverables/memo.md", "key": key},
                         lambda j: {f"verification/{j}.grade.json": body})

    def test_a_grade_that_passes_a_memo_missing_its_departure_is_refused(self):  # T14
        _, ok, why = self.grade("# Memo\n\n## Answer\nEnter.\n", grade(), "g1")
        self.assertFalse(ok)
        self.assertIn("record each as a critical failure with item depth", why)
        fail = {"item": "depth", "kind": "writing", "severity": "critical", "note": "d1 missing"}
        _, ok, why = self.grade("# Memo\n\n## Answer\nEnter.\n", grade([fail]), "g2")
        self.assertTrue(ok, why)
        _, ok, why = self.grade(ARGUED, grade(), "g3")
        self.assertTrue(ok, why)

    def test_the_grade_replays_the_red_teams_measured_lines(self):
        fx.seed_done(self.run, "redteam", {"mode": "depth-redteam", "key": "redteam"},
                     lambda j: {f"depth/redteam/{j}.json": {"measured": [
                         {"cited": "c02-003", "line": "measured: a / b / c / d / 40", "mismatch": False}]}})
        _, ok, why = self.grade(ARGUED, grade(), "g4")
        self.assertIn("replays every red-team measured line: missing c02-003", why)
        _, ok, why = self.grade(ARGUED, {**grade(), "depth": {"measured": [{"cited": "c02-003", "ok": True}]}}, "g5")
        self.assertTrue(ok, why)

    def test_without_depth_the_grade_is_unchanged(self):
        memo = "# Memo\n\n## Answer\nEnter.\n"
        fx.write(self.run, "deliverables/memo.md", memo)
        self.assertTrue(depth_memo.memo_problems(self.run, self.run / "deliverables" / "memo.md"))  # flagged under v1
        p = json.loads((self.run / "plan.json").read_text())
        for n, plan in enumerate(({**p, "depth": None}, {k: v for k, v in p.items() if k != "depth"})):
            fx.write(self.run, "plan.json", plan)  # a null flag, and a plan with no depth key (the baseline's plan.json)
            _, ok, why = self.grade(memo, grade(), f"g6-{n}")
            self.assertTrue(ok, why)
            self.assertEqual(depth_cards.grade_hook(self.run, {"type": "grade", "id": "g01"}, {}), "")


if __name__ == "__main__":
    unittest.main()
