# tests/test_intake.py
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import audit
import intake
import jobs
import ledger_add
import merge
from common import is_internal, read_jsonl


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

    def _sent(self, run, skip):
        return [c for p in (run / "jobs").glob("v*.json") if p.stem not in skip
                for c in json.loads(p.read_text()).get("claims", [])]

    def test_internal_row_added_after_check_is_never_batched(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            v = intake.check(run, "d01")["verify_job"]
            with (run / "evidence" / "d01.jsonl").open("a") as f:
                f.write(json.dumps(dict(fx.INTERNAL_ROW, id="d01-002")) + "\n")
            merge.merge(run)
            jobs.verify_batches(run)
            self.assertNotIn("d01-002", self._sent(run, {v}))
            self.assertIn("c01-001", self._sent(run, {v}))

    def test_internal_row_with_a_stale_unsupported_verdict_is_never_adjudicated_on_the_web(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            ev = run / "evidence" / "d01.jsonl"
            good = json.loads(ev.read_text())
            ev.write_text(json.dumps(dict(good, value=99.9)) + "\n")
            v = intake.check(run, "d01")["verify_job"]
            ev.write_text(json.dumps(good) + "\n")
            merge.merge(run)
            with (run / "ledger.csv").open(encoding="utf-8") as f:
                led = {r["id"]: r for r in csv.DictReader(f)}
            self.assertEqual((led["d01-001"]["verification"], led["d01-001"]["quote_ok"]), ("unsupported", "True"))
            before = {p.stem for p in (run / "jobs").glob("v*.json")}
            jobs.verify_batches(run, adjudicate=True)
            self.assertNotIn("d01-001", self._sent(run, before))

    def test_a_pending_local_verify_job_is_held_never_launched(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            v = jobs.new_job(run, "verify", {"claims": ["d01-001"], "lenses": ["numbers"], "local": True})
            out = jobs.launchable(run)
            self.assertIn(v, out["held"])
            self.assertNotIn(v, out["launch"])

    def test_check_lists_unsupported_rows(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            ev = run / "evidence" / "d01.jsonl"
            ev.write_text(json.dumps(dict(json.loads(ev.read_text()), value=99.9)) + "\n")
            out = intake.check(run, "d01")
            self.assertEqual((out["unsupported"], out["supported"]), (["d01-001"], 0))

    def test_a_failure_while_judging_leaves_no_verify_job_behind(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            ev = run / "evidence" / "d01.jsonl"
            ev.write_text(json.dumps(dict(json.loads(ev.read_text()), snapshot=5)) + "\n")
            before = set((run / "jobs").glob("v*.json"))
            with self.assertRaises(Exception):
                intake.check(run, "d01")
            self.assertEqual(set((run / "jobs").glob("v*.json")), before)

    def test_audit_never_samples_internal_rows(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            intake.check(run, "d01")
            with (run / "evidence" / "d01.jsonl").open("a") as f:
                f.write(json.dumps(dict(fx.INTERNAL_ROW, id="d01-002")) + "\n")
            merge.merge(run)
            pop = {r["id"] for r in audit.population(run)}
            self.assertNotIn("d01-002", pop)
            self.assertIn("c01-001", pop)  # an external row stays eligible
            audit.sample(run, seed=1)
            sent = [c for p in (run / "jobs").glob("v*.json") for s in [json.loads(p.read_text())] if s.get("audit")
                    for c in s["claims"]]
            self.assertNotIn("d01-002", sent)
            self.assertIn("c01-001", sent)

    def test_a_check_that_fails_validation_leaves_the_verify_job_failed_not_pending(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            with mock.patch.object(jobs, "validate", return_value=(False, "x")):
                with self.assertRaises(RuntimeError):
                    intake.check(run, "d01")
            v = [j for j in jobs.all_ids(run) if j.startswith("v")][-1]
            self.assertTrue(jobs.is_failed(run, v))
            self.assertNotIn(v, jobs.pending(run))

    def test_summary_reports_the_unsupported_count(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            ev = run / "evidence" / "d01.jsonl"
            ev.write_text(json.dumps(dict(json.loads(ev.read_text()), value=99.9)) + "\n")
            v = intake.check(run, "d01")["verify_job"]
            summary = json.loads((run / "jobs" / f"{v}.result.json").read_text())["summary"]
            self.assertEqual(summary, f"local check of d01: 0 supported, 0 unverified, 1 unsupported")

    def test_is_internal(self):
        for url, want in (("https://internal.client.invalid/x", True), ("https://registry.example/x", False),
                          ("", False), (None, False), ("https://evil.com/?h=a.invalid", False)):
            self.assertIs(is_internal(url), want, url)


if __name__ == "__main__":
    unittest.main()
