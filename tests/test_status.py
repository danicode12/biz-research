import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs
import status


class StatusTest(unittest.TestCase):
    def test_render_from_disk(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "2026-11-08-x"
            for sub in ("jobs", "evidence", "verification"):
                (run / sub).mkdir(parents=True)
            jobs.new_job(run, "collect", {"question": "q"})
            (run / "verification" / "merge-summary.json").write_text(json.dumps(
                {"rows": 5, "found": 4, "quote_ok": 4, "rejects": 0, "items_met": 1, "items_total": 2,
                 "mandatory_unmet": ["K02", "K05"]}))
            status.log(run, "wave", "launched c01", next_step="validate c01")
            text = status.render(run).read_text()
            self.assertIn("pending 1", text)
            self.assertIn("checklist items met 1/2", text)
            self.assertIn("mandatory items not yet met: K05", text)
            self.assertIn("grade: not graded yet", text)
            self.assertIn("validate c01", text)

    def test_grade_line_and_mandatory_exclude_k01_k02(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "2026-11-08-x"
            for sub in ("jobs", "evidence", "verification"):
                (run / sub).mkdir(parents=True)
            v = run / "verification"
            (v / "merge-summary.json").write_text(json.dumps(
                {"rows": 5, "found": 4, "quote_ok": 4, "rejects": 0, "items_met": 2, "items_total": 3,
                 "mandatory_unmet": ["K01", "K02", "K05"]}))
            (v / "g01.grade.json").write_text(json.dumps({"pass": False, "failures": [{}, {}]}))
            (v / "g02.grade.json").write_text(json.dumps({"pass": True, "failures": []}))
            text = status.render(run).read_text()
            self.assertIn("mandatory items not yet met: K05", text)
            self.assertNotIn("K01", text)
            self.assertIn("grade: pass (g02), failures 0", text)


if __name__ == "__main__":
    unittest.main()
