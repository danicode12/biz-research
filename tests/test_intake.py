# tests/test_intake.py
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import intake
import jobs
import ledger_add
from common import read_jsonl


class IntakeTest(unittest.TestCase):
    def test_extract_saves_a_text_document_as_a_snapshot_on_a_non_resolving_url(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            doc = Path(d) / "profile.txt"
            doc.write_text("Revenue 2025 was 39.4 million. Infrastructure 14.8 million. Consulting 15.0 million. "
                           "Software 5.4 million. Contact center 4.2 million.")
            j = jobs.new_job(run, "datapull", {"recipe": "internal", "items": ["K03"], "key": "intake:profile"})
            rec = intake.extract(run, doc, j, "client", "profile-2026")
            self.assertEqual(rec["url"], "https://internal.client.invalid/profile-2026")
            self.assertTrue((run / rec["path"]).read_text().startswith("Revenue 2025"))
            self.assertEqual(rec["rung"], "text")

    def test_check_verifies_rows_locally_and_reports_feet_that_do_not_add_up(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            doc = Path(d) / "profile.txt"
            doc.write_text("Revenue 2025 was 39.4 million. Infrastructure 14.8 million. Consulting 15.0 million. "
                           "Software 5.4 million. Contact center 4.2 million.")
            j = jobs.new_job(run, "datapull", {"recipe": "internal", "items": ["K03"], "key": "intake:profile"})
            rec = intake.extract(run, doc, j, "client", "profile-2026")
            for claim, v, q in (("Revenue 2025", 39.4, "Revenue 2025 was 39.4 million"),
                                ("Infrastructure 2025", 14.8, "Infrastructure 14.8 million"),
                                ("Consulting 2025", 15.0, "Consulting 15.0 million"),
                                ("Software 2025", 5.4, "Software 5.4 million"),
                                ("Contact center 2025", 4.2, "Contact center 4.2 million")):
                ledger_add.add(run, j, {"item": "K03", "claim": claim, "type": "FACT", "state": "found", "value": v,
                                        "unit": "USD million", "quote": q, "url": rec["url"], "locator": "table 1",
                                        "publisher": "client", "origin": "client management accounts",
                                        "reliability": "B", "snapshot": rec["path"]})
            ids = [f"{j}-00{i}" for i in range(1, 6)]
            good = {"label": "divisions = total", "parts": ids[1:], "total": ids[0], "tol": 0.051}
            out = intake.check(run, j, feet=[good])
            self.assertEqual((out["supported"], out["unverified"]), (5, []))
            self.assertTrue(jobs.is_done(run, out["verify_job"]))
            verdicts = read_jsonl(run / "verification" / f"{out['verify_job']}.verdicts.jsonl")
            self.assertEqual({v["verdict"] for v in verdicts}, {"supported"})
            # a foot that does not add up leaves its rows unverified, with the reason
            bad = {"label": "wrong total", "parts": ids[1:3], "total": ids[0], "tol": 0.05}
            out2 = intake.check(run, j, feet=[bad])
            self.assertEqual(sorted(out2["unverified"]), sorted([ids[0], ids[1], ids[2]]))
            self.assertFalse(out2["feet"][0]["ok"])

    def test_internal_rows_checked_locally_never_go_to_web_verifiers(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            out = intake.check(run, "d01")
            self.assertEqual(out["supported"], 1)
            jobs.verify_batches(run)
            sent = [c for p in (run / "jobs").glob("v*.json")
                    for c in json.loads(p.read_text()).get("claims", []) if p.stem != out["verify_job"]]
            self.assertNotIn("d01-001", sent)
            self.assertIn("c01-001", sent)  # external rows still go to the web verifiers


if __name__ == "__main__":
    unittest.main()
