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


if __name__ == "__main__":
    unittest.main()
