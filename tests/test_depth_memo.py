"""The grader's depth checks (D7): credited departures argued in the memo, the opening statements, reconcile pairs
and caps, the regulation line, and a grade that passes a flagged memo is refused (T12, T14)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import depth
import depth_cards
import depth_gate
import depth_io as dio
import depth_memo

REC = {"status": "complete", "pairs": [{"id": "P1", "quantity": "commercial termite work 2025", "rule": "market",
                                        "winner": "c02-002", "loser": "c01-001", "why": "newer survey"}],
       "losing": ["c01-001"], "caps": [{"id": "CAP1", "quantity": "commercial work", "cap": 3.0, "unit": "USD million",
                                        "row": "c02-002", "applies_to": ["c01-001"], "bridge": "calc-002"}],
       "claims_check": []}
ARGUED = ("# Memo\n\n_Run x._\n\n## Answer\nGrow drywood work first [delta:d1]: drywood treatments grew 12% [c02-003], "
          "so the residential mechanism outruns commercial entry.\n\n## Residue\n- none\n")


def two_credited(run):
    """Consensus and an 'else' thesis whose chain has two deltas, d1 and d2, both passing every gate condition."""
    cons, (th,) = fx.seed_cards(run)
    fx.seed_chain(run, cons, th, deltas=[fx.delta("d1", th), fx.delta("d2", th, rows=("c02-002",))])
    fx.seed_referee(run, "M3", [fx.ruling("d1"), fx.ruling("d2")])
    fx.seed_predict(run, ["d1", "d2"])
    return cons, th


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

    def test_a_tag_without_a_premise_row_in_its_paragraph_fails(self):
        p = self.probs("# Memo\n\n## Answer\nGrow drywood work first [delta:d1].\n\nDrywood grew 12% [c02-003].\n")
        self.assertEqual([x["kind"] for x in p], ["writing"])
        self.assertIn("credited departure d1 is not argued", p[0]["note"])

    def test_a_departure_argued_only_under_key_judgments_passes(self):
        self.assertEqual(self.probs("# Memo\n\n## Answer\nGrow residential work.\n\n## Key judgments\n"
                                    "Grow drywood work first [delta:d1]: drywood grew 12% [c02-003].\n"), [])

    def test_premise_rows_match_whatever_their_case(self):
        dl = dio.load_dict(self.run / "depth" / "delta.json")
        dl["deltas"][0]["premise_rows"] = ["C02-003"]
        dio.dump(self.run / "depth" / "delta.json", dl)
        credited = [{"id": "d1", "credited": True}]  # the gate's verdict, held fixed: only the memo match is tested
        with mock.patch.object(depth_gate, "gate", return_value=credited):
            self.assertEqual(self.probs(ARGUED), [])
            self.assertIn("['c02-003']", self.probs("# Memo\n\n## Answer\nEnter.\n")[0]["note"])

    def test_a_row_losing_two_pairs_may_cite_either_winner(self):
        rec = {**REC, "pairs": REC["pairs"] + [{"id": "P2", "quantity": "commercial termite work 2025", "rule": "market",
                                                "winner": "c02-004", "loser": "c01-001", "why": "directory count"}]}
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     {"depth/reconcile.json": rec, "depth/reconcile.md": "c02-002 c02-004 c01-001"})
        notes = [x["note"] for x in self.probs(ARGUED + "\nCommercial work [c01-001, calc-002].\n")]
        self.assertTrue(any("losing row c01-001 without one of its pairs c02-002, c02-004" in n for n in notes), notes)
        for w in ("c02-002", "c02-004"):
            self.assertEqual(self.probs(ARGUED + f"\nCommercial work [c01-001, {w}, calc-002].\n"), [])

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

    def test_two_credited_departures_need_both_argued(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = fx.make_run(tmp.name)
        two_credited(run)
        fx.seed_done(run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        fx.write(run, "deliverables/memo.md", ARGUED)
        p = depth_memo.memo_problems(run, run / "deliverables" / "memo.md")
        self.assertEqual(len(p), 1)
        self.assertIn("credited departure d2 is not argued", p[0]["note"])
        fx.write(run, "deliverables/memo.md", ARGUED + "\n## Key judgments\nCommercial work is smaller [delta:d2] "
                 "than the old survey says [c02-002].\n")
        self.assertEqual(depth_memo.memo_problems(run, run / "deliverables" / "memo.md"), [])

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
        cons, (th, *_) = fx.seed_cards(self.run, ("else", "defer", "anomaly"))  # every quorum met: the stage ran
        fx.seed_rank(self.run, [[], []])
        fx.seed_chain(self.run, cons, th)
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False)])
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        p = self.probs("# Memo\n\n## Answer\nEnter.\n")
        self.assertEqual(p[0]["kind"], "unfixable")
        self.assertIn(depth_memo.NOTHING, p[0]["note"])
        p = self.probs(f"# Memo\n\n{depth_memo.NOTHING}.\n\n## Answer\nEnter.\n")
        self.assertEqual(p, [{"kind": "unfixable", "note": "zero credited departures: the depth check fails"}])

    def changed_stage(self, answer=None, top=None):
        """Every quorum met, zero credits; the analysis update says `answer` about the expert default, and the
        selection's top card is `top` (the consensus card by default)."""
        cons, (th, *_) = fx.seed_cards(self.run, ("else", "defer", "anomaly"))
        fx.seed_rank(self.run, [[], []])
        fx.seed_chain(self.run, cons, th)
        if top:
            dio.dump(self.run / "depth" / "selection.json", {"top": top, "slot": None, "consensus": cons,
                                                             "order": [top, cons]})
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False)])
        body = {"answers": [], **({"expert_default": answer} if answer else {})}
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"},
                     lambda j: {f"depth/answers/{j}.json": body})
        return cons, th

    def test_first_line(self):
        self.assertEqual(depth_memo.first_line("consumed", []), depth_memo.NOTHING)
        self.assertEqual(depth_memo.first_line("consumed", [], {"from": "j01", "to": "o01"}), depth_memo.CHANGED)
        self.assertIsNone(depth_memo.first_line("consumed", ["d1"], {"from": "j01", "to": "o01"}))
        self.assertEqual(depth_memo.first_line("not-consumed", [], {"from": "j01"}), depth_memo.NOT_CONSUMED)

    def test_a_recommendation_changed_by_the_review_is_not_nothing(self):  # D9: the pilot was withdrawn
        cons, _ = self.changed_stage(answer="changed")
        ch = depth_gate.recommendation_change(self.run)
        self.assertEqual((ch["from"], ch["to"]), (cons, cons))
        self.assertEqual(depth.status(self.run)["memo_first_line"], depth_memo.CHANGED)
        p = self.probs(f"# Memo\n\n{depth_memo.NOTHING}.\n\n## Answer\nDo not enter.\n")
        self.assertEqual([x["kind"] for x in p], ["unfixable", "writing"])
        self.assertIn("changed the expert default's recommendation", p[0]["note"])
        self.assertIn(depth_memo.CHANGED, p[1]["note"])
        p = self.probs(f"# Memo\n\n{depth_memo.CHANGED[0].upper()}{depth_memo.CHANGED[1:]}.\n\n## Answer\nNo.\n")
        self.assertEqual([x["kind"] for x in p], ["unfixable", "writing"])  # the change is not named
        self.assertIn(cons, p[1]["note"])
        p = self.probs(f"# Memo\n\n{depth_memo.CHANGED}. The expert default (card {cons}) entered commercial work; "
                       "the referees withdrew it.\n\n## Answer\nDo not enter.\n")
        self.assertEqual([x["kind"] for x in p], ["unfixable", "writing"])  # named, but not in the line's sentence,
        # so the blind normalizer (precheck ARTEFACTS) would leave the card ID behind
        for line in (depth_memo.CHANGED, depth_memo.CHANGED.replace("'", "\u2019")):  # a typographic apostrophe
            p = self.probs(f"# Memo\n\n{line}: the expert default (card {cons}) entered commercial work; "
                           "the referees withdrew it.\n\n## Answer\nDo not enter.\n")
            self.assertEqual([x["kind"] for x in p], ["unfixable"])

    def test_a_lead_card_with_another_position_changes_the_recommendation(self):
        cons, th = self.changed_stage(answer="kept", top=None)
        self.assertIsNone(depth_gate.recommendation_change(self.run))
        self.assertEqual(depth.status(self.run)["memo_first_line"], depth_memo.NOTHING)
        dio.dump(self.run / "depth" / "selection.json", {"top": th, "slot": None, "consensus": cons,
                                                         "order": [th, cons]})
        self.assertEqual(depth_gate.recommendation_change(self.run), {"from": cons, "to": th, "by": [f"rank:{th}"]})
        self.assertEqual(depth.status(self.run)["memo_first_line"], depth_memo.CHANGED)
        dio.dump(self.run / "depth" / "selection.json", {"top": cons, "slot": th, "consensus": cons,
                                                         "order": [cons, th]})
        fx.seed_referee(self.run, "M4", majors=[{"rank": 1, "target": cons, "claim": "x", "rows": ["c02-002"],
                                                 "disputes": []}])
        self.assertEqual(depth_gate.recommendation_change(self.run)["by"], [f"swap:{th}"])  # M2: what moved it

    def test_a_lead_card_holding_the_consensus_position_changes_nothing(self):
        cons, th = self.changed_stage(answer="kept")
        card = dio.load_dict(self.run / "depth" / "cards" / f"{th}.json")
        dio.dump(self.run / "depth" / "cards" / f"{th}.json", {**card, "position_id": "enter-commercial"})
        dio.dump(self.run / "depth" / "selection.json", {"top": th, "slot": None, "consensus": cons,
                                                         "order": [th, cons]})
        self.assertIsNone(depth_gate.recommendation_change(self.run))

    def test_an_unconsumed_stage_opens_the_memo(self):  # R2 failure rule, owner run
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:1"})
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2"})
        self.assertIn(depth_memo.NOT_CONSUMED, self.probs("# Memo\n\n## Answer\nEnter.\n")[0]["note"])
        self.assertEqual(self.probs(f"# Memo\n\n{depth_memo.NOT_CONSUMED}.\n\n## Answer\nEnter.\n"), [])

    def test_an_unsettled_stage_cannot_be_graded(self):
        cons, ths = fx.seed_cards(self.run, directions=("else", "defer", "contrarian"))
        fx.seed_rank(self.run, [[], []])
        fx.seed_chain(self.run, cons, ths[0])
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False)])  # zero credits
        self.assertEqual(depth_gate.quorum(self.run)[0], "ok")
        memo = f"# Memo\n\n{depth_memo.NOTHING}.\n\n## Answer\nEnter.\n"
        self.assertEqual(depth_gate.consumption(self.run), "pending")
        want = {"kind": "unfixable", "note": "depth stage not settled (consumption pending): the memo cannot be graded yet"}
        self.assertEqual(self.probs(memo), [want])
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        self.assertEqual(depth_gate.consumption(self.run), "retry-due")
        self.assertEqual(self.probs(memo), [{**want, "note": want["note"].replace("pending", "retry-due")}])
        fail = {"item": "depth", "kind": "writing", "severity": "critical", "note": "unsettled"}
        _, ok, why = fx.finish(self.run, "grade", {"deliverable": "deliverables/memo.md", "key": "g1"},
                               lambda j: {f"verification/{j}.grade.json": grade([fail])})
        self.assertFalse(ok)
        self.assertIn("depth failures need kind unfixable", why)

    def test_a_skipped_stage_is_settled(self):  # below quorum, an owner run goes on to the baseline red team and grade
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th)
        self.assertEqual(depth_gate.quorum(self.run)[0], "skipped")
        self.assertEqual(depth_gate.consumption(self.run), "pending")
        self.assertEqual(self.probs("# Memo\n\n## Answer\nEnter.\n"), [])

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

    def test_the_grade_checks_its_own_deliverable(self):
        fx.write(self.run, "deliverables/brief.md", ARGUED)
        fail = {"item": "depth", "kind": "writing", "severity": "critical", "note": "d1 missing"}
        for key, deliverable, body, ok_want, needle in (
                ("g7", "deliverables/brief.md", grade(), True, ""),  # memo.md is unargued; the brief is graded
                ("g8", "deliverables/gone.md", grade([fail]), False, "deliverables/gone.md is missing")):
            fx.write(self.run, "deliverables/memo.md", "# Memo\n\n## Answer\nEnter.\n")
            _, ok, why = fx.finish(self.run, "grade", {"deliverable": deliverable, "key": key},
                                   lambda j, b=body: {f"verification/{j}.grade.json": b})
            self.assertEqual(ok, ok_want, why)
            self.assertIn(needle, why)
        _, ok, why = fx.finish(self.run, "grade", {"key": "g9"},  # no deliverable field: memo.md
                               lambda j: {f"verification/{j}.grade.json": grade()})
        self.assertIn("record each as a critical failure with item depth", why)

    def test_each_problem_needs_its_own_failure(self):
        ch = dio.load_dict(self.run / "depth" / "chain.json")
        ch["cards"][[c for c in ch["cards"] if c != ch["consensus"]][0]]["assumptions"] = [fx.assumption(regulatory=True)]
        dio.dump(self.run / "depth" / "chain.json", ch)
        fail = {"item": "depth", "kind": "writing", "severity": "critical", "note": "x"}
        _, ok, why = self.grade("# Memo\n\n## Answer\nEnter.\n", grade([fail]), "g10")  # two writing problems
        self.assertFalse(ok)
        self.assertIn("depth failures need kind writing: 2 problems, 1 recorded", why)
        _, ok, why = self.grade("# Memo\n\n## Answer\nEnter.\n", grade([fail, {**fail, "note": "y"}]), "g11")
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
