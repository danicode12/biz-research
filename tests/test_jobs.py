import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs


def make_run(d):
    run = Path(d) / "run"
    for sub in ("jobs", "evidence", "sources"):
        (run / sub).mkdir(parents=True)
    return run


def result(run, jid, obj):
    (run / "jobs" / f"{jid}.result.json").write_text(json.dumps(obj))


class JobsTest(unittest.TestCase):
    def test_ids_increment_per_type(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            self.assertEqual(jobs.new_job(run, "collect", {"question": "q1"}), "c01")
            self.assertEqual(jobs.new_job(run, "collect", {"question": "q2"}), "c02")
            self.assertEqual(jobs.new_job(run, "verify", {"claims": []}), "v01")
            self.assertEqual(jobs.pending(run), ["c01", "c02", "v01"])

    def test_complete_collect_needs_found_row_then_done(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            result(run, jid, {"status": "complete"})
            ok, msg = jobs.validate(run, jid)
            self.assertFalse(ok)
            self.assertIn("found row", msg)
            row = {"id": "c01-001", "state": "found", "snapshot": "sources/x.txt"}
            (run / "evidence" / f"{jid}.jsonl").write_text(json.dumps(row) + "\n")
            result(run, jid, {"status": "complete"})
            self.assertEqual(jobs.validate(run, jid), (True, "done"))
            self.assertEqual(jobs.pending(run), [])

    def test_no_result_is_not_an_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            self.assertEqual(jobs.validate(run, jid), (False, "no result yet"))
            self.assertFalse((run / "jobs" / f"{jid}.attempts").exists())

    def test_three_bad_attempts_fail_the_job(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            for _ in range(2):
                result(run, jid, {"status": "not_found"})
                self.assertFalse(jobs.validate(run, jid)[0])
            result(run, jid, {"status": "not_found"})
            ok, msg = jobs.validate(run, jid)
            self.assertFalse(ok)
            self.assertIn("failed after 3", msg)
            self.assertTrue(jobs.is_failed(run, jid))
            self.assertEqual(jobs.pending(run), [])

    def test_not_found_with_searches_is_done(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            result(run, jid, {"status": "not_found", "searches": ["q1 en", "q1 es"]})
            self.assertEqual(jobs.validate(run, jid), (True, "done"))

    def test_editing_spec_invalidates_done(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "write", {"deliverable": "deliverables/memo.md"})
            (run / "deliverables").mkdir()
            (run / "deliverables" / "memo.md").write_text("x")
            result(run, jid, {"status": "complete", "outputs": ["deliverables/memo.md"]})
            self.assertTrue(jobs.validate(run, jid)[0])
            spec = json.loads((run / "jobs" / f"{jid}.json").read_text())
            spec["template_version"] = 2
            (run / "jobs" / f"{jid}.json").write_text(json.dumps(spec))
            self.assertEqual(jobs.pending(run), [jid])

    def test_summary_counts(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jobs.new_job(run, "collect", {"question": "q"})
            s = jobs.summary(run)
            self.assertEqual((s["total"], s["pending"], s["by_type"]["collect"]["pending"]), (1, 1, 1))

    def test_repeated_validate_without_new_result_is_not_an_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            result(run, jid, {"status": "not_found"})
            self.assertFalse(jobs.validate(run, jid)[0])
            self.assertEqual(jobs.validate(run, jid), (False, "no result yet"))
            self.assertEqual((run / "jobs" / f"{jid}.attempts").read_text().split()[0], "1")

    def test_malformed_result_counts_as_attempt_and_is_moved_aside(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            (run / "jobs" / f"{jid}.result.json").write_text('{"status": ')
            ok, msg = jobs.validate(run, jid)
            self.assertFalse(ok)
            self.assertIn("not a valid JSON object", msg)
            self.assertTrue((run / "jobs" / f"{jid}.result.rejected-1.json").exists())
            self.assertFalse((run / "jobs" / f"{jid}.result.json").exists())

    def test_stale_result_after_spec_edit_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "write", {"deliverable": "deliverables/memo.md"})
            (run / "deliverables").mkdir()
            (run / "deliverables" / "memo.md").write_text("x")
            result(run, jid, {"status": "complete", "outputs": ["deliverables/memo.md"]})
            self.assertTrue(jobs.validate(run, jid)[0])
            specp = run / "jobs" / f"{jid}.json"
            spec = json.loads(specp.read_text())
            spec["template_version"] = 2
            specp.write_text(json.dumps(spec))
            future = specp.stat().st_mtime_ns + 5_000_000_000
            os.utime(specp, ns=(future, future))
            self.assertEqual(jobs.validate(run, jid), (False, "no result yet"))
            self.assertEqual(jobs.pending(run), [jid])
            self.assertTrue((run / "jobs" / f"{jid}.result.stale.json").exists())

    def test_spec_edit_resets_failed(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            for _ in range(3):
                result(run, jid, {"status": "not_found"})
                jobs.validate(run, jid)
            self.assertTrue(jobs.is_failed(run, jid))
            specp = run / "jobs" / f"{jid}.json"
            spec = json.loads(specp.read_text())
            spec["question"] = "q2"
            specp.write_text(json.dumps(spec))
            self.assertFalse(jobs.is_failed(run, jid))
            self.assertEqual(jobs.pending(run), [jid])

    def test_ids_never_collide_after_deletion(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for _ in range(3):
                jobs.new_job(run, "collect", {"question": "q"})
            (run / "jobs" / "c02.json").unlink()
            self.assertEqual(jobs.new_job(run, "collect", {"question": "q"}), "c04")

    def test_verify_needs_a_well_formed_verdict_line(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "verification").mkdir()
            jid = jobs.new_job(run, "verify", {"claims": ["c01-001"]})
            vf = run / "verification" / f"{jid}.verdicts.jsonl"
            res = {"status": "complete", "outputs": [f"verification/{jid}.verdicts.jsonl"]}
            bad = ["not json at all\n",
                   '{"claim_id": "c01-001", "verdict": "supported"}\n{"id": "c01-001", "verdict": "fine"}\n']
            for text in bad:
                vf.write_text(text)
                result(run, jid, res)
                with contextlib.redirect_stderr(io.StringIO()):
                    ok, msg = jobs.validate(run, jid)
                self.assertFalse(ok)
                self.assertIn("verdict", msg)
            vf.write_text('{"id": "c01-001", "lens": "refetch", "verdict": "supported"}\n')
            result(run, jid, res)
            self.assertEqual(jobs.validate(run, jid), (True, "done"))

    def test_non_object_shard_line_does_not_crash_validate(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            row = {"id": "c01-001", "state": "found", "snapshot": "sources/x.txt"}
            (run / "evidence" / f"{jid}.jsonl").write_text('["junk"]\n"text"\n' + json.dumps(row) + "\n")
            result(run, jid, {"status": "complete"})
            self.assertEqual(jobs.validate(run, jid), (True, "done"))


if __name__ == "__main__":
    unittest.main()
