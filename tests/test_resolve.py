import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import resolve

ROWS = [{"id": "d01-001", "value": "92", "quote": '"72000","5","561710","58","0","2025","1","",92,382'},
        {"id": "d02-003", "value": "15417", "quote": '["90","633","15417"'},
        {"id": "calc-001", "value": "0.0612", "quote": ""}]


def check(md, extra=()):
    with tempfile.TemporaryDirectory() as d:
        run = Path(d) / "run"
        run.mkdir()
        with (run / "ledger.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "value", "quote", "quote_ok", "verification", "inputs"])
            w.writeheader()
            w.writerows(list(ROWS) + list(extra))
        (run / "memo.md").write_text(md)
        return resolve.resolve(run, run / "memo.md")


class ResolveTest(unittest.TestCase):
    def test_clean_memo(self):
        md = ("# Pest control in PR (2025)\n\nThere were 92 establishments in 2025 Q1 [d01-001].\n\n"
              "Annual payroll was about $15.4M [d02-003]. Growth ran 6.1% a year [calc-001].\n\n"
              "Growth will continue: likely (55–80%), ~70%. See https://data.bls.gov/cew/data/api/2025/1/x.\n\n"
              "1. Checklist K01 is met.")
        self.assertTrue(check(md)["clean"], check(md))

    def test_uncited_number(self):
        r = check("About 600 firms operate on the island.")
        self.assertEqual([u["number"] for u in r["uncited"]], ["600"])
        self.assertFalse(r["clean"])

    def test_dangling_id(self):
        self.assertEqual(check("Count is 92 [d09-001].")["dangling"], ["d09-001"])

    def test_mismatched_number(self):
        r = check("There were 95 establishments [d01-001].")
        self.assertEqual([m["number"] for m in r["mismatched"]], ["95"])

    def test_malformed_ids_are_dangling(self):
        self.assertEqual(check("Firms grew [d01-0011].")["dangling"], ["d01-0011"])
        self.assertEqual(check("95 [d01-001; D02-001]")["dangling"], ["d02-001"])

    def test_scale_depends_on_number_form(self):
        x1 = {"id": "x01-001", "value": "0.0612", "quote": ""}
        x2 = {"id": "x02-001", "value": "1.2", "quote": ""}
        r = check("Growth 61% [x01-001]", [x1])
        self.assertEqual([m["number"] for m in r["mismatched"]], ["61%"])
        r = check("Count 9,200 [d01-001]")
        self.assertEqual([m["number"] for m in r["mismatched"]], ["9,200"])
        self.assertTrue(check("Revenue $1.2B [x02-001]", [x2])["clean"])

    def test_dates_not_flagged(self):
        self.assertTrue(check("On September 12, 2026 there were 92 establishments [d01-001].")["clean"])
        self.assertTrue(check("El 12 de septiembre de 2026 había 92 [d01-001].")["clean"])

    def test_judgment_numbers_listed_not_blocked(self):
        r = check("Base case: growth of 2–3% a year [J] because permits are flat [d01-001].")
        self.assertTrue(r["clean"], r)
        self.assertEqual([j["number"] for j in r["judgments"]], ["2–3%"])

    def test_unmarked_number_still_uncited(self):
        r = check("Threshold 85 with no citation.")
        self.assertEqual([u["number"] for u in r["uncited"]], ["85"])
        self.assertEqual(r["judgments"], [])

    def test_judgment_threshold_in_table(self):
        md = "| Indicator | Threshold | Source | Review |\n|---|---|---|---|\n| QCEW establishments | below 85 [J] | [d01-001] | 2027-06 |"
        r = check(md)
        self.assertTrue(r["clean"], r)
        self.assertEqual([j["number"] for j in r["judgments"]], ["85"])
        self.assertTrue(r["judgments"][0]["text"].startswith("| QCEW establishments"), r)  # the row, not the header

    def test_judgment_after_citation_never_records_the_citation(self):
        r = check("There were 92 establishments [d01-001] [J].")
        self.assertEqual(r["judgments"], [])
        self.assertTrue(r["clean"], r)

    def test_rejected_or_refuted_rows_are_unusable(self):
        bad = [{"id": "c01-003", "value": "5000", "quote": "there are 5000 firms", "quote_ok": "False"},
               {"id": "c01-001", "value": "92", "quote": "92", "quote_ok": "True", "verification": "contradicted"}]
        r = check("There are 5,000 firms [c01-003]. There were 92 establishments [c01-001].", bad)
        self.assertEqual(r["unusable"], ["c01-001", "c01-003"])
        self.assertFalse(r["clean"])

    def test_calc_on_unusable_input_is_unusable(self):
        extra = [{"id": "c01-001", "value": "92", "quote": "92", "verification": "unsupported"},
                 {"id": "calc-002", "value": "1.5", "quote_ok": "True", "inputs": "c01-001"},
                 {"id": "calc-003", "value": "3", "quote_ok": "True", "inputs": "calc-002,d01-001"}]
        r = check("Ratio 3 [calc-003].", extra)
        self.assertEqual(r["unusable"], ["calc-003"])
        self.assertTrue(check("Growth ran 6.1% a year [calc-001].")["clean"])

    def test_each_table_row_is_checked_on_its_own(self):
        swapped = ("| Measure | Value | Source |\n|---|---|---|\n"
                   "| Employees | 92 | [d02-003] |\n| Establishments | 633 | [d01-001] |")
        self.assertEqual([m["number"] for m in check(swapped)["mismatched"]], ["92", "633"])
        r = check("| Year | Establishments | Source |\n|---|---|---|\n| 2025 | 92 | [d01-001] |\n| 2022 | 90 | |")
        self.assertEqual(([u["number"] for u in r["uncited"]], r["mismatched"]), (["90"], []))


if __name__ == "__main__":
    unittest.main()
