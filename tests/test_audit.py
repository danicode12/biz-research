import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import audit
import jobs


def make_run(d, n_a=30, n_c=10):
    run = Path(d) / "research" / "2026-11-08-x"
    for sub in ("jobs", "evidence", "verification"):
        (run / sub).mkdir(parents=True)
    rows = [{"id": f"c01-{i:03d}", "state": "found", "type": "FACT", "quote_ok": "True", "verification": "unverified",
             "reliability": "A"} for i in range(1, n_a + 1)]
    rows += [{"id": f"c02-{i:03d}", "state": "found", "type": "CLAIM", "quote_ok": "True", "verification": "unverified",
              "reliability": "C"} for i in range(1, n_c + 1)]
    rows += [{"id": "c03-001", "state": "found", "type": "FACT", "quote_ok": "True", "verification": "supported", "reliability": "A"},
             {"id": "c03-002", "state": "found", "type": "FACT", "quote_ok": "False", "verification": "unverified", "reliability": "A"},
             {"id": "calc-001", "state": "found", "type": "INFERENCE", "quote_ok": "True", "verification": "unverified", "reliability": ""}]
    with (run / "ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return run


class AuditTest(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(audit.upper95(0, 60), 0.05)
        self.assertAlmostEqual(audit.upper95(2, 60), 0.1136, places=4)
        self.assertEqual(audit.upper95(0, 0), 1.0)

    def test_stratified_sample_is_proportional_and_reproducible(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            self.assertEqual(len(audit.population(run)), 40)
            made = audit.sample(run, n=20, seed=7, size=8)
            smp = json.loads((run / "verification" / "audit-sample.json").read_text())
            self.assertEqual(smp["strata"], {"A": 30, "C": 10})
            self.assertEqual((sum(r.startswith("c01") for r in smp["rows"]), sum(r.startswith("c02") for r in smp["rows"])), (15, 5))
            self.assertEqual(made, ["v01", "v02", "v03"])
            spec = json.loads((run / "jobs" / "v01.json").read_text())
            self.assertEqual((spec["lenses"], spec["audit"]), (["refetch", "numbers"], True))
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            audit.sample(run, n=20, seed=7, size=8)
            self.assertEqual(json.loads((run / "verification" / "audit-sample.json").read_text())["rows"], smp["rows"])

    def test_report_records_the_bound_as_a_calc_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            audit.sample(run, n=20, seed=7)
            rows = json.loads((run / "verification" / "audit-sample.json").read_text())["rows"]
            lines = [{"id": r, "lens": "refetch", "verdict": "supported"} for r in rows]
            lines[0]["verdict"], lines[-1]["verdict"] = "contradicted", "unverified"  # the last page was blocked
            (run / "verification" / "v01.verdicts.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
            out = audit.report(run)
            self.assertEqual((out["checked"], out["errors"], out["rule"]), (19, [rows[0]], "Wilson 95% two-sided (≈97.5% upper)"))
            self.assertEqual(out["unverifiable"], [rows[-1]])
            row = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[0])
            self.assertEqual((row["id"], row["value"], len(row["inputs"])), (out["id"], out["bound"], 18))
            self.assertIn("1 sampled rows could not be re-checked", row["method"])

    def test_the_sample_skips_rows_another_verify_job_holds_and_is_drawn_once(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jobs.new_job(run, "verify", {"claims": ["c01-001"], "lenses": ["refetch"]})  # load-bearing, still running
            self.assertEqual(len(audit.population(run)), 39)
            made = audit.sample(run, n=20, seed=7)
            self.assertEqual(audit.sample(run, n=20, seed=7), made)  # a resume reuses the sample
            self.assertEqual(len(list((run / "jobs").glob("v*.json"))), 1 + len(made))

    def test_a_bound_with_errors_stays_citable_after_merge(self):
        import merge
        import resolve
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "2026-11-08-x"
            for sub in ("jobs", "evidence", "verification", "sources"):
                (run / sub).mkdir(parents=True)
            (run / "sources" / "a.txt").write_text("There were 92 establishments in Puerto Rico.")
            rows = [{"id": f"c01-{i:03d}", "job": "c01", "claim": "c", "type": "FACT", "state": "found", "quote": "92 establishments",
                     "url": "https://a.example/x", "locator": "p1", "publisher": "a", "origin": "a", "reliability": "A",
                     "snapshot": "sources/a.txt"} for i in range(1, 11)]
            (run / "evidence" / "c01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            merge.merge(run)
            audit.sample(run, n=10, seed=1)
            ids = json.loads((run / "verification" / "audit-sample.json").read_text())["rows"]
            lines = [{"id": r, "lens": "refetch", "verdict": "supported"} for r in ids]
            lines[0]["verdict"] = "contradicted"
            (run / "verification" / "v01.verdicts.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
            out = audit.report(run)
            self.assertEqual(out["errors"], [ids[0]])
            merge.merge(run)
            ledger = resolve.load_ledger(run)
            self.assertTrue(resolve.unusable(ledger, ids[0]))
            self.assertFalse(resolve.unusable(ledger, out["id"]))
            self.assertNotIn(ids[0], ledger[out["id"]]["inputs"])
            self.assertIn(f"errors found in: {ids[0]}", ledger[out["id"]]["method"] if "method" in ledger[out["id"]] else
                          json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[0])["method"])
            (run / "memo.md").write_text(f"The audit bounds the error rate at {out['bound']} [{out['id']}].\n")
            rep = resolve.resolve(run, run / "memo.md")
            self.assertEqual((rep["unusable"], rep["dangling"]), ([], []))

    def test_when_every_sampled_row_is_an_error_inputs_fall_back_to_a_clean_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, n_a=2, n_c=0)
            audit.sample(run, n=2, seed=1)
            rows = json.loads((run / "verification" / "audit-sample.json").read_text())["rows"]
            (run / "verification" / "v01.verdicts.jsonl").write_text(
                "".join(json.dumps({"id": r, "lens": "refetch", "verdict": "unsupported"}) + "\n" for r in rows))
            out = audit.report(run)
            row = json.loads((run / "evidence" / "calc.jsonl").read_text().splitlines()[0])
            self.assertEqual(row["inputs"], ["c03-001"])  # the one found, quote-checked row that no verifier refuted

    def test_an_empty_sample_is_drawn_again_once_there_is_a_population(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, n_a=0, n_c=0)
            self.assertEqual(audit.sample(run, n=5, seed=1), [])
            run2 = make_run(Path(d) / "later")
            (run / "ledger.csv").write_text((run2 / "ledger.csv").read_text())
            self.assertTrue(audit.sample(run, n=5, seed=1))


if __name__ == "__main__":
    unittest.main()
