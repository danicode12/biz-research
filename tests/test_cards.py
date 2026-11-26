# tests/test_cards.py
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import calc
import cards
import packs
import tags


class CardsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        fx.write_tree(self.run)
        tags.write_rule(self.run)
        packs.build_all(self.run)
        (self.run / "analysis" / "cards").mkdir()
        self.job = {"id": "l01", "type": "leaf", "leaf": "P1.1.1"}

    def tearDown(self):
        self.tmp.cleanup()

    def problem(self, **over):
        (self.run / "analysis" / "cards" / "l01.json").write_text(json.dumps(fx.card(**over)))
        return cards.card_problem(self.run, self.job)

    def test_a_good_card_passes(self):
        self.assertEqual(self.problem(), "")

    def test_answer_numbers_must_resolve_against_the_ledger(self):
        self.assertIn("uncited", self.problem(answer="The margin is 31% this year."))
        self.assertIn("mismatched", self.problem(answer="The margin is 31% [d01-001]."))
        self.assertIn("dangling", self.problem(answer="The margin is 24.3% [d09-001]."))

    def test_each_number_needs_a_complete_universe_and_a_basis_when_the_pack_mixes_bases(self):
        n = fx.card()["numbers"][0]
        u = dict(n["universe"])
        u.pop("period")
        self.assertIn("lacks period", self.problem(numbers=[{**n, "universe": u}]))
        u = dict(n["universe"])
        u.pop("basis")
        self.assertIn("lacks basis", self.problem(numbers=[{**n, "universe": u}]))

    def test_annualized_values_need_a_term_and_its_source_row(self):
        rid, _ = calc.calc(self.run, ["c01-001"], "a/12*12", "annualized", "USD million")
        self.assertIn("term_months", self.problem(annualized=[{"id": rid, "term_months": 0, "term_source": "c01-001"}]))
        self.assertEqual(self.problem(annualized=[{"id": rid, "term_months": 59, "term_source": "c01-001"}]), "")
        for bad in (float("inf"), True, "12", 10 ** 400):
            self.assertIn("term_months", self.problem(annualized=[{"id": rid, "term_months": bad, "term_source": "c01-001"}]))
        self.assertIn("term_months", self.problem(annualized=[{"id": "c99-999", "term_months": 59, "term_source": "c01-001"}]))

    def test_gates_must_be_calc_rows(self):
        self.assertIn("gate", self.problem(gates=[{"id": "c01-004", "threshold_of": "margin"}]))
        rid, _ = calc.calc(self.run, ["c01-004", "c01-006"], "(a+b)/2", "break-even margin", "%")
        self.assertEqual(self.problem(gates=[{"id": rid, "threshold_of": "margin"}]), "")

    def test_a_gate_on_a_calc_row_with_a_refuted_input_is_refused(self):
        rid, _ = calc.calc(self.run, ["c01-004", "c01-006"], "(a+b)/2", "break-even margin", "%")
        (self.run / "verification" / "v01.verdicts.jsonl").write_text(
            json.dumps({"id": "c01-004", "verdict": "contradicted", "lens": "contrary"}) + "\n")
        self.assertIn("gate", self.problem(gates=[{"id": rid, "threshold_of": "margin"}]))

    def test_contrary_rows_in_the_pack_must_be_weighed(self):
        self.assertIn("contrary_considered", self.problem(contrary_considered=[]))

    def test_model_inputs_need_a_matching_row_value_or_a_judgment(self):
        self.assertIn("must equal", self.problem(model_inputs=[{"name": "p1_m", "value": 25.0, "unit": "%", "id": "d01-001"}]))
        self.assertIn("judgment", self.problem(model_inputs=[{"name": "p1_m", "value": 25.0, "unit": "%"}]))
        self.assertIn("model name", self.problem(model_inputs=[{"name": "P1 M", "value": 1, "judgment": "x"}]))

    def test_missing_fields_and_wrong_leaf_are_refused(self):
        c = fx.card()
        c.pop("weakest_input")
        (self.run / "analysis" / "cards" / "l01.json").write_text(json.dumps(c))
        self.assertIn("weakest_input", cards.card_problem(self.run, self.job))
        self.assertIn("not the job's leaf", self.problem(leaf="P2.1.1"))

    def test_odd_card_shapes_give_a_problem_never_a_raise(self):
        huge = [{"name": "p1_m", "value": 10 ** 400, "id": "d01-001"}]
        for field, v in (("annualized", 5), ("gates", True), ("annualized", "x"), ("model_inputs", huge),
                         ("numbers", 7), ("answer", "\ud800"), ("answer", None), ("contrary_considered", 3)):
            with self.subTest(field=field, v=v):
                self.assertIsInstance(self.problem(**{field: v}), str)
        self.assertIn("gate", self.problem(gates=5))
        self.assertIn("term_months", self.problem(annualized=5))
        self.assertIn("must equal", self.problem(model_inputs=huge))

    def test_non_finite_model_inputs_are_refused(self):
        for v in (float("inf"), "inf", float("nan"), "-Infinity"):
            with self.subTest(v=v):
                self.assertIn("must equal", self.problem(model_inputs=[{"name": "p1_m", "value": v, "id": "d01-001"}]))


if __name__ == "__main__":
    unittest.main()
