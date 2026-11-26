import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import calc


def make_run(d):
    run = Path(d) / "run"
    (run / "evidence").mkdir(parents=True)
    rows = [{"id": "c01-001", "value": 100}, {"id": "c01-002", "value": "121"}]
    (run / "evidence" / "c01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return run


class CalcTest(unittest.TestCase):
    def test_cagr_recorded_as_inference_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            rid, value = calc.calc(run, ["c01-001", "c01-002"], "(b/a)**(1/2)-1", "CAGR 2 years", "ratio")
            self.assertEqual(rid, "calc-001")
            self.assertAlmostEqual(value, 0.1)
            row = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[0])
            self.assertEqual((row["type"], row["inputs"]), ("INFERENCE", ["c01-001", "c01-002"]))
            self.assertIn("a=100.0", row["method"])

    def test_unsafe_or_unknown_expressions_rejected(self):
        with self.assertRaises(ValueError):
            calc.safe_eval("__import__('os').system('true')", {"a": 1.0})
        with self.assertRaises(ValueError):
            calc.safe_eval("a + z", {"a": 1.0})

    def test_unusable_inputs_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "ledger.csv").write_text("id,quote_ok,verification,inputs\nc01-001,True,contradicted,\n")
            with self.assertRaisesRegex(ValueError, "c01-001"):
                calc.calc(run, ["c01-001", "c01-002"], "b/a", "ratio")
            self.assertFalse((run / "evidence" / "calc.jsonl").exists())

    def test_cli_reports_errors_as_json_without_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "ledger.csv").write_text("id,quote_ok,verification,inputs\nc01-001,True,contradicted,\n")
            for args, needle in (([" c01-001, c01-002", "b/a"], "c01-001"), (["c01-001", "a/0"], "division")):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                    calc.main([str(run), "--inputs", args[0], "--expr", args[1], "--claim", "x"])
                self.assertEqual(cm.exception.code, 1)
                self.assertIn(needle, json.loads(out.getvalue())["error"])
                (run / "ledger.csv").unlink(missing_ok=True)

    def test_non_numeric_value_names_the_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "evidence" / "c02.jsonl").write_text(json.dumps({"id": "c02-001", "value": "5.2%"}) + "\n")
            with self.assertRaisesRegex(ValueError, "c02-001"):
                calc.row_value(run, "c02-001")

    def test_ensemble_aggregates(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            vals = [10, 12, 13, 20, 40]
            for i, v in enumerate(vals, 1):
                (run / "evidence" / f"e0{i}.jsonl").write_text(json.dumps({"id": f"e0{i}-001", "value": v}) + "\n")
            ids = [f"e0{i}-001" for i in range(1, 6)]
            for how, want in (("median", 13), ("trimmed_mean", 15.0), ("mean", 19.0), ("min", 10), ("max", 40)):
                self.assertEqual(calc.aggregate(run, ids, how, f"{how} of the estimates")[1], want)
            row = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[0])
            self.assertEqual((row["inputs"], row["method"]),
                             (ids, "median of 5: e01-001=10.0, e02-001=12.0, e03-001=13.0, e04-001=20.0, e05-001=40.0"
                                   "; shared sources: none"))
            with self.assertRaises(ValueError):
                calc.aggregate(run, ids[:1], "median", "one is not an ensemble")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                calc.main([str(run), "--inputs", ",".join(ids), "--agg", "median", "--claim", "m"])
            self.assertEqual(json.loads(out.getvalue())["value"], 13)

    def test_aggregate_refuses_repeated_inputs_and_mixed_units(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for i, (v, u) in enumerate(((10, "USD"), (12, "usd "), (0.4, "%")), 1):
                (run / "evidence" / f"e0{i}.jsonl").write_text(json.dumps({"id": f"e0{i}-001", "value": v, "unit": u}) + "\n")
            with self.assertRaisesRegex(ValueError, "each named once"):
                calc.aggregate(run, ["e01-001", "e01-001", "e02-001"], "median", "x")
            with self.assertRaisesRegex(ValueError, "different units"):
                calc.aggregate(run, ["e01-001", "e03-001"], "median", "x")
            self.assertEqual(calc.aggregate(run, ["e01-001", "e02-001"], "mean", "x")[1], 11.0)

    def test_aggregate_treats_plural_and_spacing_variants_of_a_unit_as_one_unit(self):
        # Run 2026-11-10: an ensemble's framings wrote "usd million" and "USD millions" and --agg refused it
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for i, (v, u) in enumerate(((10, "usd million"), (12, "USD  millions"), (14, "USD Million")), 1):
                (run / "evidence" / f"e0{i}.jsonl").write_text(json.dumps({"id": f"e0{i}-001", "value": v, "unit": u}) + "\n")
            self.assertEqual(calc.aggregate(run, ["e01-001", "e02-001", "e03-001"], "median", "x")[1], 12.0)
            (run / "evidence" / "e04.jsonl").write_text(json.dumps({"id": "e04-001", "value": 1, "unit": "usd thousand"}) + "\n")
            with self.assertRaisesRegex(ValueError, "different units"):  # a different scale is still a different unit
                calc.aggregate(run, ["e01-001", "e04-001"], "median", "x")
            self.assertEqual(calc.calc(run, ["e01-001", "e02-001"], "a+b", "sum")[1], 22.0)  # same unit in a sum
            with self.assertRaisesRegex(ValueError, "units differ"):
                calc.calc(run, ["e01-001", "e04-001"], "a+b", "sum")


    # B (known issue 5): calc-019 added a percentage to a dollar amount; --expr never checked units
    def test_a_sum_of_inputs_in_different_units_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            rows = [{"id": "c03-001", "value": 3.087003, "unit": "%"}, {"id": "c03-002", "value": 1752344.16, "unit": "USD"},
                    {"id": "c03-003", "value": 12, "unit": "usd "}]
            (run / "evidence" / "c03.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            ids = ["c03-001", "c03-002"]
            with self.assertRaisesRegex(ValueError, r"units differ: a \(%\) \+ b \(usd\)"):
                calc.calc(run, ids, "a+b", "x")
            self.assertAlmostEqual(calc.calc(run, ids, "a*b/100", "share of a total")[1], 3.087003 * 1752344.16 / 100)
            self.assertAlmostEqual(calc.calc(run, ["c03-002", "c03-003"], "a-b", "difference")[1], 1752332.16)
            calc.calc(run, ids, "a+b", "x", mixed_units="index points added to a level on purpose")
            row = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[-1])
            self.assertIn("mixed units (a (%) + b (usd)) allowed: index points", row["method"])

    # A F6: four of five size framings started from one census row, yet the memo called them independent
    def test_an_ensemble_records_the_base_rows_its_framings_share(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "evidence" / "c07.jsonl").write_text("".join(
                json.dumps({"id": f"c07-00{i}", "value": v, "type": "FACT"}) + "\n" for i, v in ((1, 27449), (2, 0.266))))
            (run / "evidence" / "calc.jsonl").write_text(json.dumps(
                {"id": "calc-001", "type": "INFERENCE", "value": 7301, "inputs": ["c07-001", "c07-002"]}) + "\n")
            for j, ins in (("e01", ["calc-001"]), ("e02", ["c07-001"]), ("e03", ["c01-001"])):
                (run / "evidence" / f"{j}.jsonl").write_text(json.dumps(
                    {"id": f"{j}-001", "type": "INFERENCE", "value": 2000000, "inputs": ins, "method": "estimate: x"}) + "\n")
            self.assertEqual(calc.base_rows(run, "e01-001"), {"c07-001", "c07-002"})
            self.assertEqual(calc.shared_base(run, ["e01-001", "e02-001", "e03-001"]), "c07-001 (2 of 3)")
            self.assertEqual(calc.shared_base(run, ["e01-001", "e03-001"]), "none")
            calc.aggregate(run, ["e01-001", "e02-001", "e03-001"], "median", "size (median of 3 estimates)")
            method = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[-1])["method"]
            self.assertTrue(method.endswith("; shared sources: c07-001 (2 of 3)"), method)
            # A F6 again: two estimators that each captured the same census table share a source, not a row
            for j in ("e04", "e05"):
                (run / "evidence" / f"{j}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
                    {"id": f"{j}-001", "type": "INFERENCE", "value": 2000000, "inputs": [f"{j}-002"], "method": "estimate: x"},
                    {"id": f"{j}-002", "type": "FACT", "value": 27449, "origin": "Census EC 2022 NAICS 561710"})))
            self.assertEqual(calc.shared_base(run, ["e04-001", "e05-001"]), "Census EC 2022 NAICS 561710 (2 of 2)")

    # final review (B I1, ledger Task 1): only found, finite numbers enter arithmetic
    def test_only_found_finite_values_are_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            rows = [{"id": "c02-001", "value": "4.2", "state": "blocked"}, {"id": "c02-002", "value": "37", "state": "not_found"},
                    {"id": "c02-003", "value": "nan"}, {"id": "c02-004", "value": "inf"}, {"id": "c02-005", "value": "1e999"}]
            (run / "evidence" / "c02.jsonl").write_text("[1, 2]\n" + "".join(json.dumps(r) + "\n" for r in rows))
            for r in rows:
                with self.assertRaisesRegex(ValueError, r["id"]):
                    calc.row_value(run, r["id"])
            with self.assertRaises(ValueError):
                calc.calc(run, ["c02-001", "c02-002"], "a*b", "product")
            self.assertFalse((run / "evidence" / "calc.jsonl").exists())

    def test_powers_overflow_at_once_and_ensembles_keep_their_unit(self):  # final review (B M11, ledger Task 14)
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with self.assertRaises(OverflowError):
                calc.calc(run, ["c01-001"], "a*9**9**9", "huge")
            for i, v in enumerate((10, 12), 1):
                (run / "evidence" / f"e0{i}.jsonl").write_text(json.dumps({"id": f"e0{i}-001", "value": v, "unit": "USD"}) + "\n")
            calc.aggregate(run, ["e01-001", "e02-001"], "median", "m")
            self.assertEqual(json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[-1])["unit"], "usd")

    def test_agg_count_tallies_its_input_rows(self):
        # "how many independent reporters": a tally of rows, whatever their values or units
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            rows = [{"id": "c05-001", "value": 3, "unit": "%", "state": "found"},
                    {"id": "c05-002", "value": "a plan", "unit": "", "state": "found"},
                    {"id": "c05-003", "state": "found", "origin": "Reuters"}, {"id": "c05-004", "state": "blocked"}]
            (run / "evidence" / "c05.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            ids = ["c05-001", "c05-002", "c05-003"]
            self.assertEqual(calc.aggregate(run, ids, "count", "reporters")[1], 3)
            row = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[-1])
            self.assertEqual((row["value"], row["unit"], row["method"]),
                             (3, "rows", "count of 3 rows: c05-001, c05-002, c05-003; shared sources: none"))
            self.assertEqual(calc.aggregate(run, ["c05-003"], "count", "one reporter")[1], 1)  # one row is a count
            with self.assertRaisesRegex(ValueError, "c05-004"):
                calc.aggregate(run, ["c05-001", "c05-004"], "count", "x")  # only found rows are counted
            with self.assertRaises(KeyError):
                calc.aggregate(run, ["c05-001", "c05-009"], "count", "x")
            with self.assertRaisesRegex(ValueError, "each named once"):
                calc.aggregate(run, ["c05-001", "c05-001"], "count", "x")
            (run / "ledger.csv").write_text("id,quote_ok,verification,inputs\nc05-001,True,contradicted,\n")
            with self.assertRaisesRegex(ValueError, "unusable"):
                calc.aggregate(run, ids, "count", "x")
            (run / "ledger.csv").unlink()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                calc.main([str(run), "--inputs", ",".join(ids), "--agg", "count", "--claim", "n", "--unit", "reporters"])
            self.assertEqual(json.loads(out.getvalue())["value"], 3)

    def test_more_than_26_inputs_are_named_x27_on(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            rows = [{"id": f"c06-{i:03d}", "value": i} for i in range(1, 31)]
            (run / "evidence" / "c06.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            ids = [r["id"] for r in rows]
            self.assertEqual([calc.input_name(i) for i in (0, 25, 26, 29)], ["a", "z", "x27", "x30"])
            self.assertEqual(calc.calc(run, ids, "a + z + x27 + x30", "sum")[1], 1 + 26 + 27 + 30)
            method = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[-1])["method"]
            self.assertTrue(method.startswith("a + z + x27 + x30 with a=1.0, b=2.0,") and method.endswith("x30=30.0"), method)
            self.assertEqual(calc.aggregate(run, ids, "max", "max")[1], 30)


if __name__ == "__main__":
    unittest.main()
