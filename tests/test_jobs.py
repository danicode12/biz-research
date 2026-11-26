import contextlib
import fcntl
import io
import csv
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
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

    def test_corrupt_attempts_file_restarts_the_count(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jid = jobs.new_job(run, "collect", {"question": "q"})
            # a matching hash makes the old code reach int("garbage") and crash
            (run / "jobs" / f"{jid}.attempts").write_text("garbage " + jobs.spec_hash(run, jid))
            result(run, jid, {"status": "not_found"})
            self.assertEqual(jobs.validate(run, jid), (False, "attempt 1: not_found needs the searches run"))

    def test_verify_needs_a_verdict_for_every_claim(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "verification").mkdir()
            jid = jobs.new_job(run, "verify", {"claims": ["c01-001", "c01-002"]})
            (run / "verification" / f"{jid}.verdicts.jsonl").write_text(
                '{"id": "c01-001", "lens": "refetch", "verdict": "supported"}\n')
            result(run, jid, {"status": "complete", "outputs": [f"verification/{jid}.verdicts.jsonl"]})
            ok, msg = jobs.validate(run, jid)
            self.assertFalse(ok)
            self.assertIn("no verdict for c01-002", msg)

    # B F7: g01 marked K01 and K10 pass while filing failures on both; the conductor could not tell what to fix
    def test_a_grade_must_agree_with_its_failures(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "verification").mkdir()
            (run / "checklist.json").write_text(json.dumps([{"id": "K01"}, {"id": "K10"}]))
            g = jobs.new_job(run, "grade", {"deliverable": "deliverables/memo.md"})

            def check(**over):
                body = {"pass": False, "resolve_clean": True,
                        "items": [{"id": "K01", "pass": True}, {"id": "K10", "pass": False}],
                        "failures": [{"item": "K10", "kind": "writing", "severity": "critical", "note": "gate wording"}]}
                body.update({k.rstrip("_"): v for k, v in over.items()})
                (run / "verification" / f"{g}.grade.json").write_text(json.dumps(body))
                result(run, g, {"status": "complete", "outputs": [f"verification/{g}.grade.json"]})
                return jobs.check_result(run, g)

            both_pass = [{"id": "K01", "pass": True}, {"id": "K10", "pass": True}]
            self.assertEqual(check(), "")
            self.assertIn("exactly when", check(items=both_pass))
            self.assertIn("pass must be false", check(pass_=True))
            self.assertIn("severity", check(failures=[{"item": "K10", "kind": "writing", "note": "x"}]))
            self.assertIn("kind", check(failures=[{"item": "K10", "kind": "style", "severity": "minor"}]))
            self.assertIn("missing K01", check(items=[{"id": "K10", "pass": False}]))
            minor = [{"item": "K01", "kind": "writing", "severity": "minor", "note": "a duplicated clause"}]
            self.assertEqual(check(pass_=True, items=both_pass, failures=minor), "")
            self.assertIn("pass must be false", check(pass_=True, resolve_clean=False, items=both_pass, failures=[]))
            self.assertEqual(check(failures=[{"item": "K10", "kind": "analysis", "severity": "critical", "note": "gate"}]), "")

    def test_a_write_job_with_a_brief_delivers_both(self):  # A F9: the owner brief is part of the write job
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "deliverables").mkdir()
            for f in ("memo.md", "brief.md"):
                (run / "deliverables" / f).write_text("x")
            w = jobs.new_job(run, "write", {"deliverable": "deliverables/memo.md", "brief": "deliverables/brief.md"})
            result(run, w, {"status": "complete", "outputs": ["deliverables/memo.md"]})
            self.assertIn("deliverables/brief.md", jobs.check_result(run, w))
            result(run, w, {"status": "complete", "outputs": ["deliverables/memo.md", "deliverables/brief.md"]})
            self.assertEqual(jobs.check_result(run, w), "")

    def test_verify_needs_a_line_for_every_claim_and_lens(self):  # B M2: 63 of 976 claims lacked a lens
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "verification").mkdir()
            jid = jobs.new_job(run, "verify", {"claims": ["c01-001"], "lenses": ["refetch", "contrary"]})
            vf = run / "verification" / f"{jid}.verdicts.jsonl"
            vf.write_text('{"id": "c01-001", "lens": "refetch", "verdict": "supported"}\n')
            result(run, jid, {"status": "complete", "outputs": [f"verification/{jid}.verdicts.jsonl"]})
            self.assertIn("c01-001 contrary", jobs.check_result(run, jid))
            vf.write_text(vf.read_text() + '{"id": "c01-001", "lens": "contrary", "verdict": "unverified", "note": "none"}\n')
            self.assertEqual(jobs.check_result(run, jid), "")

    def test_new_takes_a_batch_and_reports_bad_json_without_a_traceback(self):  # B M7
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            specs = Path(d) / "specs.jsonl"
            specs.write_text('{"question": "a", "key": "k:a"}\n\n{"question": "b", "key": "k:b"}\n')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                jobs.main(["new", str(run), "collect", f"@{specs}"])
            self.assertEqual(out.getvalue().split(), ["c01", "c02"])
            err = io.StringIO()
            for bad in ('{"question": ', "[1, 2]"):
                with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                    jobs.main(["new", str(run), "collect", bad])
                self.assertEqual(cm.exception.code, 2)
            self.assertIn("not valid JSON", err.getvalue())
            specs.write_text('{"question": "c", "key": "k:c"}\n{"template": "nope", "key": "k:d"}\n')  # M7: checked first
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                jobs.main(["new", str(run), "collect", f"@{specs}"])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("no collect template named 'nope'", err.getvalue())
            self.assertEqual(jobs.all_ids(run), ["c01", "c02"])

    def test_a_job_waits_for_the_jobs_it_runs_after(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            a = jobs.new_job(run, "leaf", {"leaf": "P1.1.1"})
            u = jobs.new_job(run, "reduce", {"sub": "P1.1", "after": [a]})
            got = jobs.launchable(run)
            self.assertIn(a, got["launch"])
            self.assertIn(u, got["held"])
            jobs.fail(run, a, "test")  # a failed job holds nothing back: it is a disclosed gap
            self.assertIn(u, jobs.launchable(run)["launch"])


def finish(run, jid):
    """A collect job's agent wrote one found row and a complete result; validate it."""
    row = {"id": f"{jid}-001", "state": "found", "snapshot": "sources/x.txt"}
    (run / "evidence" / f"{jid}.jsonl").write_text(json.dumps(row) + "\n")
    result(run, jid, {"status": "complete"})
    return jobs.validate(run, jid)


class TemplateTest(unittest.TestCase):
    def test_template_bump_reruns_only_its_jobs_and_rejects_old_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            self.assertEqual(jobs.set_template(run, "competitor", {"type": "collect", "instructions": "v1"})["version"], 1)
            a = jobs.new_job(run, "collect", {"template": "competitor", "subject": "A"})
            b = jobs.new_job(run, "collect", {"question": "no template"})
            for j in (a, b):
                self.assertEqual(finish(run, j), (True, "done"))
            self.assertEqual(jobs.pending(run), [])
            res = jobs.set_template(run, "competitor", {"type": "collect", "instructions": "v2"})
            self.assertEqual((res["version"], res["changed"]), (2, ["instructions"]))
            self.assertEqual(jobs.pending(run), [a])
            self.assertEqual(json.loads((run / "jobs" / f"{a}.json").read_text())["template_version"], 2)
            os.utime(run / "jobs" / f"{a}.result.json", (1, 1))  # the v1 result predates the v2 spec
            self.assertEqual(jobs.validate(run, a), (False, "no result yet"))
            self.assertTrue((run / "templates" / "competitor.v1.json").exists())
            self.assertIn("competitor v1 -> v2", (run / "log.jsonl").read_text())

    def test_unchanged_body_keeps_the_version(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jobs.set_template(run, "t", {"type": "collect", "instructions": "x"})
            self.assertEqual(jobs.set_template(run, "t", {"type": "collect", "instructions": "x", "version": 9}),
                             {"name": "t", "version": 1, "changed": []})

    def test_bad_templates_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for name, body in (("Bad Name", {"type": "collect"}), ("t", {"instructions": "no type"})):
                with self.assertRaises(ValueError):
                    jobs.set_template(run, name, body)
            jobs.set_template(run, "t", {"type": "collect"})
            with self.assertRaises(ValueError):
                jobs.set_template(run, "t", {"type": "verify"})
            with self.assertRaises(ValueError):
                jobs.new_job(run, "verify", {"template": "t"})
            with self.assertRaises(ValueError):
                jobs.new_job(run, "collect", {"template": "missing"})


def tier(run, name):
    (run / "plan.json").write_text(json.dumps({"tier": name}))


class LaunchableTest(unittest.TestCase):
    def fan_out(self, run, n, pilots=()):
        jobs.set_template(run, "comp", {"type": "collect", "instructions": "x"})
        return [jobs.new_job(run, "collect", {"template": "comp", "key": f"comp:{i}", **({"pilot": True} if i in pilots else {})})
                for i in range(n)]

    def test_pilot_then_review_then_fan_out(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            tier(run, "deep")
            ids = self.fan_out(run, 6)
            lc = jobs.launchable(run)
            self.assertEqual((lc["launch"], lc["held"]), (ids[:2], ids[2:]))
            for j in ids[:2]:
                self.assertTrue(finish(run, j)[0])
            lc = jobs.launchable(run)
            self.assertEqual((lc["launch"], lc["needs_review"]), ([], ["comp"]))
            p = jobs.new_job(run, "pilotreview", {"reviews": "comp"})
            self.assertEqual(p, "p01")
            self.assertEqual(jobs.launchable(run), {"launch": [p], "held": ids[2:], "needs_review": []})
            (run / "analysis").mkdir()
            (run / "analysis" / "p01.review.md").write_text("ok")
            result(run, p, {"status": "complete", "outputs": ["analysis/p01.review.md"]})
            self.assertTrue(jobs.validate(run, p)[0])
            self.assertEqual(jobs.launchable(run)["launch"], ids[2:])

    def test_flagged_pilots_win_and_ten_jobs_pilot_three(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            tier(run, "campaign")
            ids = self.fan_out(run, 10)
            self.assertEqual(jobs.launchable(run)["launch"], ids[:3])
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            tier(run, "deep")
            ids = self.fan_out(run, 6, pilots=(4, 5))
            self.assertEqual(jobs.launchable(run)["launch"], ids[4:])

    def test_quick_runs_and_small_fan_outs_skip_the_pilot(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            ids = self.fan_out(run, 6)  # no plan.json: quick
            self.assertEqual(jobs.launchable(run)["launch"], ids)
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            tier(run, "deep")
            ids = self.fan_out(run, 4)
            self.assertEqual(jobs.launchable(run)["launch"], ids)

    def test_a_review_created_early_waits_for_its_pilot(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            tier(run, "deep")
            ids = self.fan_out(run, 6)
            p = jobs.new_job(run, "pilotreview", {"reviews": "comp"})
            lc = jobs.launchable(run)
            self.assertEqual((lc["launch"], lc["held"]), (ids[:2], ids[2:] + [p]))

    def test_planner_jobs_launch_first(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            cs = [jobs.new_job(run, "collect", {"question": "q"}) for _ in range(3)]
            f = jobs.new_job(run, "gapfind", {})
            self.assertEqual(jobs.launchable(run)["launch"], [f] + cs)  # fit trims from the end

    # final review (B M4): the ensemble reads `estimate`, so it must point at the job's own estimate row
    def test_a_complete_estimate_names_its_own_estimate_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            e = jobs.new_job(run, "estimate", {"quantity": "q", "framing": "skeptic"})
            (run / "evidence" / f"{e}.jsonl").write_text(
                json.dumps({"id": f"{e}-001", "type": "CLAIM", "state": "found"}) + "\n"
                + json.dumps({"id": f"{e}-002", "type": "INFERENCE", "state": "found", "method": "estimate: skeptic; base"}) + "\n")
            for est in (None, "c01-001", f"{e}-001", ["e01-002"]):
                result(run, e, {"status": "complete", "outputs": [f"evidence/{e}.jsonl"], **({"estimate": est} if est else {})})
                self.assertIn("estimate", jobs.check_result(run, e), est)
            result(run, e, {"status": "complete", "outputs": [f"evidence/{e}.jsonl"], "estimate": f"{e}-002"})
            self.assertEqual(jobs.check_result(run, e), "")

    # final review (A I3): agent-written outputs are paths inside the run that exist, nothing else
    def test_outputs_must_be_existing_relative_paths_inside_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run.parent / "x.md").write_text("outside")
            for outs in (["/etc/hosts"], ["../x.md"], [5], [None], [{"path": "x.md"}], "analysis/a.md", []):
                w = jobs.new_job(run, "write", {})
                result(run, w, {"status": "complete", "outputs": outs})
                self.assertIn("outputs", jobs.check_result(run, w), outs)
            for res in ({"status": "not_found", "searches": 5}, {"status": "blocked", "routes": "curl 403"}):
                c = jobs.new_job(run, "collect", {"question": "q"})
                result(run, c, res)
                self.assertTrue(jobs.check_result(run, c), res)

    def test_parallel_new_jobs_never_share_an_id(self):  # final review (A M2)
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            script = Path(jobs.__file__)
            ps = [subprocess.Popen([sys.executable, str(script), "new", str(run), "collect", f'{{"question": "q{i}"}}'],
                                   stdout=subprocess.PIPE, text=True) for i in range(12)]
            ids = [p.communicate()[0].strip() for p in ps]
            self.assertEqual((len(set(ids)), len(jobs.all_ids(run))), (12, 12))

    def test_a_result_older_than_its_spec_is_stale_not_waiting(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            c = jobs.new_job(run, "collect", {"question": "q"})
            result(run, c, {"status": "complete"})
            self.assertEqual(jobs.launchable(run)["launch"], [])
            os.utime(run / "jobs" / f"{c}.result.json", (1, 1))  # the spec changed after it (a send-back)
            self.assertEqual(jobs.launchable(run)["launch"], [c])

    def test_skips_datapulls_waiting_results_and_future_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jobs.new_job(run, "datapull", {"recipe": "qcew"})
            waiting = jobs.new_job(run, "collect", {"question": "q"})
            result(run, waiting, {"status": "complete"})
            later = jobs.new_job(run, "collect", {"question": "q", "not_before": "2999-01-01T00:00:00Z"})
            now = jobs.new_job(run, "collect", {"question": "q", "not_before": "2000-01-01T00:00:00Z"})
            self.assertEqual(jobs.launchable(run)["launch"], [now])
            self.assertNotIn(later, jobs.launchable(run)["launch"])

    # B F8: the writer w02 ran in one wave with the verify jobs of the rows it cited
    def test_a_writer_waits_for_every_job_that_can_change_what_it_reads(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            tier(run, "deep")
            c = jobs.new_job(run, "collect", {"question": "q", "key": "fix:c01-001"})
            v = jobs.new_job(run, "verify", {"claims": ["c01-001"]})
            w = jobs.new_job(run, "write", {"deliverable": "deliverables/memo.md"})
            g = jobs.new_job(run, "grade", {"deliverable": "deliverables/memo.md"})
            lc = jobs.launchable(run)
            self.assertEqual((lc["launch"], sorted(lc["held"])), ([c, v], [g, w]))
            jobs.fail(run, c, "x")
            jobs.fail(run, v, "x")
            self.assertEqual(jobs.launchable(run)["launch"], [w])  # the grader still waits for the writer
            jobs.fail(run, w, "x")
            self.assertEqual(jobs.launchable(run)["launch"], [g])

def proposals(run, fid, props):
    (run / "analysis").mkdir(exist_ok=True)
    (run / "analysis" / f"{fid}.proposals.json").write_text(json.dumps({"proposals": props}))


def prop(key, serves="K03", **kw):
    return {"type": "collect", "key": key, "serves": serves, "question": f"q {key}", "why": "hole", **kw}


class GapFinderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)
        (self.run / "checklist.json").write_text(json.dumps([{"id": "K03"}, {"id": "K04"}]))
        tier(self.run, "deep")
        self.assertEqual(jobs.new_job(self.run, "gapfind", {}), "f01")  # the gap-finder whose proposals the tests admit

    def tearDown(self):
        self.tmp.cleanup()

    def test_gapfind_job_records_the_unmet_items_it_plans_from(self):
        (self.run / "verification").mkdir()
        (self.run / "verification" / "merge-summary.json").write_text(json.dumps({"mandatory_unmet": ["K01", "K03"]}))
        f = jobs.new_job(self.run, "gapfind", {"coverage_unmet": []})  # never taken from the caller
        self.assertEqual(json.loads((self.run / "jobs" / f"{f}.json").read_text())["coverage_unmet"], ["K03"])

    def test_admit_checks_dedupes_and_logs(self):
        jobs.new_job(self.run, "collect", {"question": "q", "key": "comp:a"})
        proposals(self.run, "f01", [prop("K03:es"), prop("comp:a"), prop("x", serves="K99"), prop("brief:q", serves="brief"),
                                    prop("e:size", type="estimate", quantity="market size")])
        out = jobs.admit(self.run, "f01", {1, 2, 3, 5})
        self.assertEqual(out["created"], ["c02", "e01"])
        self.assertEqual(out["duplicate"], ["2: comp:a"])
        self.assertEqual(len(out["invalid"]), 1)
        self.assertIn("K99", out["invalid"][0])
        self.assertEqual(out["rejected"], [4])
        spec = json.loads((self.run / "jobs" / "c02.json").read_text())
        self.assertEqual((spec["items"], spec["key"], spec["proposed_by"]), (["K03"], "K03:es", "f01"))
        self.assertIn("f01: created c02 e01", (self.run / "log.jsonl").read_text())

    def test_admit_keeps_only_proposal_fields(self):
        proposals(self.run, "f01", [prop("k1", role="writer", model="haiku", template="nope", pilot=True)])
        spec = json.loads((self.run / "jobs" / f"{jobs.admit(self.run, 'f01', 'all')['created'][0]}.json").read_text())
        self.assertFalse({"role", "model", "template", "pilot"} & set(spec))

    def test_fan_out_is_clamped_to_the_tier(self):
        tier(self.run, "quick")
        proposals(self.run, "f01", [prop(f"k{i}") for i in range(7)])
        out = jobs.admit(self.run, "f01", "all")
        self.assertEqual((len(out["created"]), out["deferred"]), (5, [6, 7]))

    def test_a_non_string_serves_is_invalid_and_admission_goes_on(self):
        proposals(self.run, "f01", [prop("a"), prop("b", serves=["K03"]), prop("c")])
        out = jobs.admit(self.run, "f01", "all")
        self.assertEqual(len(out["created"]), 2)
        self.assertEqual(len(out["invalid"]), 1)
        self.assertTrue(out["invalid"][0].startswith("2: "))
        self.assertIn("f01: created", (self.run / "log.jsonl").read_text())

    def test_the_cap_holds_per_gap_finder_across_calls(self):
        tier(self.run, "quick")
        proposals(self.run, "f01", [prop(f"k{i}") for i in range(8)])
        self.assertEqual(len(jobs.admit(self.run, "f01", "all")["created"]), 5)
        again = jobs.admit(self.run, "f01", "all")
        self.assertEqual(again["created"], [])
        self.assertEqual(again["duplicate"], [f"{n}: k{n - 1}" for n in range(1, 6)])
        self.assertEqual(again["deferred"], [6, 7, 8])

    def test_admit_refuses_a_bad_gap_finder_or_proposals_file(self):
        with self.assertRaises(ValueError):
            jobs.admit(self.run, "c09", "all")  # no such job
        jobs.new_job(self.run, "collect", {"question": "q"})
        proposals(self.run, "c01", [prop("k")])
        with self.assertRaises(ValueError):
            jobs.admit(self.run, "c01", "all")  # not a gapfind job
        (self.run / "analysis" / "f01.proposals.json").write_text(json.dumps({"proposals": "x"}))
        with self.assertRaises(ValueError):
            jobs.admit(self.run, "f01", "all")  # not a list of proposals
        self.assertEqual(jobs.all_ids(self.run), ["c01", "f01"])

    def test_a_proposal_that_is_not_an_object_stops_admission_before_anything_is_created(self):
        proposals(self.run, "f01", ["K03", prop("ok")])
        with self.assertRaises(ValueError):  # proposals_problem refuses the whole file
            jobs.admit(self.run, "f01", "all")
        self.assertEqual(jobs.all_ids(self.run), ["f01"])

    def test_an_unknown_tier_gets_the_smallest_cap(self):
        tier(self.run, "bogus")
        proposals(self.run, "f01", [prop(f"k{i}") for i in range(7)])
        self.assertEqual(len(jobs.admit(self.run, "f01", "all")["created"]), 5)

    def test_cli_rejects_a_bad_accept_value_without_a_traceback(self):
        proposals(self.run, "f01", [prop("k")])
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()) as err:
            jobs.main(["admit", str(self.run), "f01", "--accept", "a,b"])
        self.assertIn("error:", str(cm.exception.code))
        self.assertEqual(jobs.all_ids(self.run), ["f01"])

    def test_admit_allows_only_collect_and_estimate_and_strips_scheduling_fields(self):
        proposals(self.run, "f01", [prop("w", type="write"), prop("k", not_before="2999-01-01T00:00:00Z"),
                                    prop("b", serves="brief")])
        out = jobs.admit(self.run, "f01", "all")
        self.assertIn("write", out["invalid"][0])
        specs = [json.loads((self.run / "jobs" / f"{j}.json").read_text()) for j in out["created"]]
        self.assertEqual(len(specs), 2)
        self.assertNotIn("not_before", specs[0])
        self.assertEqual(specs[1]["items"], [])

    def test_gapfind_result_needs_a_short_valid_proposals_file(self):
        (self.run / "drafts").mkdir()
        (self.run / "drafts" / "outline.md").write_text("x")
        f = jobs.new_job(self.run, "gapfind", {})
        res = {"status": "complete", "outputs": ["drafts/outline.md"]}
        (self.run / "analysis").mkdir()
        for body in ("not json", json.dumps({"proposals": ["K03"]})):  # two attempts; a third would fail it
            (self.run / "analysis" / f"{f}.proposals.json").write_text(body)
            result(self.run, f, res)
            self.assertFalse(jobs.validate(self.run, f)[0])
        (self.run / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": "x"}))
        self.assertIn("needs", jobs.proposals_problem(self.run, f))
        proposals(self.run, f, [prop("k1")])
        result(self.run, f, res)
        self.assertEqual(jobs.validate(self.run, f), (True, "done"))

    def test_admitted_jobs_get_the_default_budget(self):  # B M1: every gap-finder job had budget {}
        proposals(self.run, "f01", [prop("k1"), prop("e:x", type="estimate", quantity="q")])
        out = jobs.admit(self.run, "f01", "all")
        budgets = [json.loads((self.run / "jobs" / f"{j}.json").read_text())["budget"] for j in out["created"]]
        self.assertEqual(budgets, [jobs.DEFAULT_BUDGET["collect"], jobs.DEFAULT_BUDGET["estimate"]])

    def test_an_estimate_proposal_with_items_and_no_serves_is_admitted(self):
        # Runs 2026-11-25 (q1 termite, d9 mosquito): "serves None" for an estimate proposal that carried items
        est = {"type": "estimate", "key": "estimate:size:analog", "items": ["K04"], "quantity": "market size",
               "unit": "USD", "framing": "analog", "base": "Florida"}
        proposals(self.run, "f01", [{**est, "question": "q"}, {**est, "key": "estimate:size:skeptic"},
                                    {**est, "key": "c", "type": "collect", "question": "q"},
                                    {**est, "key": "estimate:x", "items": ["K99"], "question": "q"}])
        out = jobs.admit(self.run, "f01", "all")
        self.assertEqual(out["created"], ["e01", "e02"])
        self.assertEqual([i[:2] for i in out["invalid"]], ["3:", "4:"])  # a collect proposal still needs serves
        specs = [json.loads((self.run / "jobs" / f"{j}.json").read_text()) for j in out["created"]]
        self.assertEqual([s["items"] for s in specs], [["K04"], ["K04"]])
        self.assertEqual(specs[1]["question"], "Estimate market size (analog framing)")  # no question: from quantity
        # release review M4: an estimate that serves several items keeps them all (an estimate spec's items is a list)
        proposals(self.run, "f01", [{**est, "key": "estimate:size:top-down", "items": ["K04", "K03", "K04"]},
                                    {**est, "key": "estimate:size:bottom-up", "items": ["K04", "K99"]}])
        out = jobs.admit(self.run, "f01", "all")
        self.assertEqual(json.loads((self.run / "jobs" / f"{out['created'][0]}.json").read_text())["items"], ["K04", "K03"])
        self.assertEqual(len(out["created"]), 1)
        self.assertIn("'K99' is not a checklist item", out["invalid"][-1])

    def test_a_long_proposals_file_is_fine(self):  # own: the 8,000-character cap cut real proposals
        proposals(self.run, "f01", [prop(f"k{i}", why="w" * 900) for i in range(12)])
        self.assertEqual(jobs.proposals_problem(self.run, "f01"), "")

def ledger(run, rows):
    """rows: (id, verification[, quote_ok[, type]])"""
    lines = ["id,type,quote_ok,verification"]
    for r in rows:
        rid, ver, ok, typ = (*r, *("True", "FACT")[len(r) - 2:])
        lines.append(f"{rid},{typ},{ok},{ver}")
    (run / "ledger.csv").write_text("\n".join(lines) + "\n")


class VerifyBatchesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)
        tier(self.run, "deep")
        (self.run / "coverage.json").write_text(json.dumps([
            {"item": "K03", "mandatory": True, "rows": ["c01-001", "c01-002", "c01-003"]},
            {"item": "K04", "mandatory": True, "rows": ["c02-001"]},
            {"item": "K05", "mandatory": False, "rows": ["c03-001"]}]))
        ledger(self.run, [("c01-001", "unverified"), ("c01-002", "unverified"), ("c01-003", "unverified"),
                          ("c02-001", "unverified"), ("c03-001", "unverified"), ("c04-001", "unverified", "False"),
                          ("calc-001", "unverified", "True", "INFERENCE")])

    def tearDown(self):
        self.tmp.cleanup()

    def claims(self, jid):
        return json.loads((self.run / "jobs" / f"{jid}.json").read_text())

    def test_batches_interleave_items_and_skip_what_was_sent(self):
        made = jobs.verify_batches(self.run, extra=["c04-001", "calc-001"], size=2)
        self.assertEqual(made, ["v01", "v02"])
        self.assertEqual([self.claims(j)["claims"] for j in made], [["c01-001", "c02-001"], ["c01-002", "c01-003"]])
        self.assertEqual(self.claims("v01")["lenses"], ["refetch", "numbers", "contrary", "origin"])
        self.assertEqual(jobs.verify_batches(self.run), [])

    def test_cli_says_so_when_every_id_already_has_a_verifier(self):
        # Run 2026-11-25 (q1 termite): verify-batches --ids printed nothing, so the step left no trace
        jobs.verify_batches(self.run)
        ids = ["c01-001", "c02-001"]
        for args, line in ((ids, "0 new verify jobs: all 2 IDs already verified"),
                           (ids + ["calc-001"], "0 new verify jobs: 2 of 3 IDs already verified; the others are not "
                                                "verifiable rows (unknown, INFERENCE, quote not ok, internal, or left after two failed verify jobs)"),
                           ([], "0 new verify jobs: every load-bearing row already has a verifier")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                jobs.main(["verify-batches", str(self.run), *(["--ids", *args] if args else [])])
            self.assertEqual(out.getvalue().strip(), line)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            jobs.main(["verify-batches", str(self.run), "--adjudicate"])
        self.assertEqual(out.getvalue().strip(), "0 new adjudicator jobs: no refuted load-bearing row awaits one")

    def test_rows_numbers_are_built_on_and_red_team_check_rows_are_load_bearing(self):
        # Task 23: the headline size's two shares sat under an optional item and were never verified; neither were
        # the 81 rows the red team's checks found
        check = jobs.new_job(self.run, "collect", {"question": "q", "key": "redteam:r01:1", "items": []})
        rows = [("c09-001", "FACT", "unverified", ""), ("c05-001", "FACT", "unverified", ""),
                ("c06-001", "FACT", "unverified", ""), (f"{check}-001", "FACT", "unverified", ""),
                ("c08-001", "FACT", "unverified", ""), ("calc-002", "INFERENCE", "unverified", "c05-001"),
                ("calc-001", "INFERENCE", "unverified", "calc-002,c09-001")]
        with (self.run / "ledger.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "job", "type", "quote_ok", "verification", "inputs"])
            w.writerows([rid, rid.split("-")[0], typ, "True", ver, ins] for rid, typ, ver, ins in rows)
        (self.run / "coverage.json").write_text(json.dumps([{"item": "K03", "mandatory": True, "rows": ["c09-001"]}]))
        (self.run / "analysis").mkdir(exist_ok=True)
        (self.run / "analysis" / "model.json").write_text(json.dumps({"inputs": [
            {"name": "share", "value": 0.2, "id": "c06-001"}, {"name": "margin", "value": 0.45, "judgment": "J"}]}))
        claims = sorted(c for j in jobs.verify_batches(self.run) for c in self.claims(j)["claims"])
        self.assertEqual(claims, sorted(["c09-001", "c05-001", "c06-001", f"{check}-001"]))  # c08-001 feeds nothing

    def test_a_refuted_mandatory_row_gets_its_adjudicator_after_a_real_merge(self):
        # part-1 review: coverage drops refuted rows from `rows`, so --adjudicate must also read `contradicted`
        import merge
        run = self.run
        for sub in ("evidence", "sources", "verification"):
            (run / sub).mkdir(exist_ok=True)
        (run / "sources" / "a.txt").write_text("There were 92 establishments in Puerto Rico.")
        (run / "checklist.json").write_text(json.dumps([{"id": "K04", "mandatory": True, "text": "trend", "status": "open"}]))
        base = {"type": "FACT", "state": "found", "item": "K04", "quote": "92 establishments", "value": 92,
                "url": "https://x.gov", "locator": "p", "publisher": "p", "reliability": "A", "snapshot": "sources/a.txt"}
        (run / "evidence" / "c01.jsonl").write_text("".join(json.dumps({**base, "id": f"c01-00{i}", "job": "c01",
                                                                       "origin": o}) + "\n" for i, o in ((1, "bls"), (2, "pct"))))
        (run / "verification" / "v09.verdicts.jsonl").write_text(
            json.dumps({"id": "c01-002", "lens": "contrary", "verdict": "contradicted"}) + "\n")
        merge.merge(run)
        made = jobs.verify_batches(run, adjudicate=True)
        self.assertEqual([self.claims(j)["claims"] for j in made], [["c01-002"]])

    def test_an_abstaining_adjudicator_gets_one_more_then_the_dispute_is_over(self):
        # part-1 re-review (R1): a done adjudicator job that only abstained ("unverified": the page refused it) left the
        # claim "seen", so no second adjudicator and no settlement: the item stayed blocked. Driven through the real flow.
        import merge
        run = self.run
        for sub in ("evidence", "sources", "verification"):
            (run / sub).mkdir(exist_ok=True)
        (run / "sources" / "a.txt").write_text("There were 92 establishments in Puerto Rico.")
        (run / "checklist.json").write_text(json.dumps([{"id": "K04", "mandatory": True, "text": "trend", "status": "open"}]))
        base = {"type": "FACT", "state": "found", "item": "K04", "quote": "92 establishments", "value": 92,
                "url": "https://x.gov", "locator": "p", "publisher": "p", "reliability": "A", "snapshot": "sources/a.txt"}
        (run / "evidence" / "c01.jsonl").write_text("".join(json.dumps({**base, "id": f"c01-00{i}", "job": "c01",
                                                                       "origin": o}) + "\n" for i, o in ((1, "bls"), (2, "pct"))))
        (run / "verification" / "v90.verdicts.jsonl").write_text(
            json.dumps({"id": "c01-002", "lens": "contrary", "verdict": "contradicted"}) + "\n")

        def abstain(jid):
            (run / "verification" / f"{jid}.verdicts.jsonl").write_text(
                json.dumps({"id": "c01-002", "lens": "adjudicate", "verdict": "unverified"}) + "\n")
            result(run, jid, {"status": "complete", "outputs": [f"verification/{jid}.verdicts.jsonl"]})
            self.assertEqual(jobs.validate(run, jid), (True, "done"))
            merge.merge(run)
            return {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}["K04"]["met"]

        merge.merge(run)
        first, = jobs.verify_batches(run, adjudicate=True)
        self.assertFalse(abstain(first))  # an abstention is no ruling: the dispute is open
        second, = jobs.verify_batches(run, adjudicate=True)  # so the claim gets one more adjudicator
        self.assertEqual(self.claims(second)["claims"], ["c01-002"])
        self.assertTrue(abstain(second))  # two abstentions: adjudication is over, the item stands on c01-001
        self.assertEqual(jobs.verify_batches(run, adjudicate=True), [])

    def test_built_on_queues_only_found_rows(self):
        check = jobs.new_job(self.run, "collect", {"question": "q", "key": "redteam:r01:1", "items": []})
        with (self.run / "ledger.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "job", "type", "state", "quote_ok", "verification", "inputs"])
            w.writerows([[f"{check}-001", check, "FACT", "found", "True", "unverified", ""],
                         [f"{check}-002", check, "UNKNOWN", "not_found", "True", "unverified", ""]])
        led = {r["id"]: r for r in csv.DictReader((self.run / "ledger.csv").open())}
        self.assertEqual(jobs.built_on(self.run, led), [f"{check}-001"])

    def test_adjudication_for_refuted_rows(self):
        jobs.verify_batches(self.run)
        ledger(self.run, [("c01-001", "contradicted"), ("c01-002", "supported"), ("c02-001", "unsupported")])
        made = jobs.verify_batches(self.run, adjudicate=True)
        self.assertEqual([self.claims(j)["claims"] for j in made], [["c01-001", "c02-001"]])
        self.assertEqual(self.claims(made[0])["lenses"], ["adjudicate"])
        self.assertEqual(jobs.verify_batches(self.run, adjudicate=True), [])

    def test_claims_of_a_failed_verify_job_are_batched_again(self):
        first = jobs.verify_batches(self.run, size=0)  # a size below 1 is read as 1
        self.assertEqual(len(first), 4)
        jobs.fail(self.run, first[0], "skipped: collection stopped")
        self.assertEqual([self.claims(j)["claims"] for j in jobs.verify_batches(self.run)], [["c01-001"]])

    # final review (C I4, A M9): a claim whose verifier keeps failing never keeps the loop going
    def test_a_claim_is_batched_again_only_once_after_a_failed_or_blocked_verify_job(self):
        v1, = jobs.verify_batches(self.run)
        result(self.run, v1, {"status": "blocked", "routes": ["agent wrote no result in 3 waves"]})
        self.assertEqual(jobs.validate(self.run, v1), (True, "done"))  # closed by mark-done: it checked nothing
        v2, = jobs.verify_batches(self.run)
        self.assertEqual(self.claims(v2)["claims"], self.claims(v1)["claims"])
        jobs.fail(self.run, v2, "failed after 3 attempts")
        self.assertEqual(jobs.verify_batches(self.run), [])  # twice is enough: the rows stay unverified

    def test_campaign_gets_three_decorrelated_adjudicators(self):
        tier(self.run, "campaign")
        ledger(self.run, [("c01-001", "contradicted")])
        made = jobs.verify_batches(self.run, adjudicate=True)
        self.assertEqual([self.claims(j).get("model") for j in made], ["opus", "sonnet", "opus"])

    # the rows an analyst gap or a fix round fetched are what the writer cites next: they are load-bearing
    def test_rows_of_analyst_gap_and_fix_jobs_are_load_bearing(self):
        gap = jobs.new_job(self.run, "collect", {"question": "PR CPI", "key": "analyst:a01:1", "items": []})
        fix = jobs.new_job(self.run, "collect", {"question": "q", "key": "fix:1:1", "items": ["K05"]})
        other = jobs.new_job(self.run, "collect", {"question": "q", "key": "K05:es", "items": ["K05"]})
        with (self.run / "ledger.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "job", "type", "quote_ok", "verification", "state"])
            w.writerows([[f"{j}-001", j, "FACT", "True", "unverified", "found"] for j in (gap, fix, other)])
        (self.run / "coverage.json").write_text(json.dumps([]))
        claims = sorted(c for j in jobs.verify_batches(self.run) for c in self.claims(j)["claims"])
        self.assertEqual(claims, sorted([f"{gap}-001", f"{fix}-001"]))  # an optional item's ordinary row waits

    # Task 10 review (I9): a campaign's capped gap jobs feed decisions or driver inputs (spec §5.5): their rows get verified
    def test_rows_of_campaign_gap_jobs_are_load_bearing(self):
        gap = jobs.new_job(self.run, "collect", {"question": "q", "key": "gap:P1.1.1:1", "items": ["K05"]})
        with (self.run / "ledger.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "job", "type", "quote_ok", "verification", "state"])
            w.writerow([f"{gap}-001", gap, "FACT", "True", "unverified", "found"])
        (self.run / "coverage.json").write_text(json.dumps([]))  # K05 is not mandatory
        claims = [c for j in jobs.verify_batches(self.run) for c in self.claims(j)["claims"]]
        self.assertEqual(claims, [f"{gap}-001"])

    # B F5: the origin lens supported 327 of 327 official API rows
    def test_official_api_rows_skip_the_origin_lens(self):
        with (self.run / "ledger.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "type", "quote_ok", "verification", "route", "reliability", "url"])
            w.writerows([["c01-001", "FACT", "True", "unverified", "api", "A", "https://api.census.gov/data/2022/cbp?get=ESTAB"],
                         ["c01-002", "FACT", "True", "unverified", "curl", "A", "https://www.bls.gov/x"],
                         ["c01-003", "FACT", "True", "unverified", "api", "C", "https://api.census.gov/y"],
                         ["c01-004", "FACT", "True", "unverified", "api", "A", "https://api.vendor.com/x"]])
        (self.run / "coverage.json").write_text(json.dumps(
            [{"item": "K03", "mandatory": True, "rows": ["c01-001", "c01-002", "c01-003", "c01-004"]}]))
        made = {tuple(self.claims(j)["claims"]): self.claims(j)["lenses"] for j in jobs.verify_batches(self.run)}
        self.assertEqual(made, {("c01-002", "c01-003", "c01-004"): ["refetch", "numbers", "contrary", "origin"],
                                ("c01-001",): ["refetch", "numbers", "contrary"]})  # a vendor API keeps every lens

class LockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_unlock_removes_old_firecrawl_captures(self):
        old, new = self.run.parent / ".fc-00000001.json", self.run.parent / ".fc-00000002.json"
        for f in (old, new):
            f.write_text("{}")
        os.utime(old, (1, 1))
        with self.as_owner("A"):
            jobs.lock(self.run)
            jobs.unlock(self.run)
        self.assertEqual((old.exists(), new.exists()), (False, True))

    def as_owner(self, name):
        return mock.patch.dict(os.environ, {"BIZR_OWNER": name})

    def test_acquire_then_renew_and_point_the_mod_at_the_run(self):
        with self.as_owner("A"):
            self.assertEqual(jobs.lock(self.run)["status"], "acquired")
            self.assertEqual(jobs.lock(self.run)["status"], "renewed")
        active = json.loads((self.run.parent / ".active.json").read_text())
        self.assertEqual((active["run"], active["paused"]), (str(self.run.resolve()), False))

    def test_second_conductor_is_refused_while_the_owner_lives(self):
        with self.as_owner("A"):
            jobs.lock(self.run)
        with self.as_owner("B"), mock.patch.object(jobs, "_alive", return_value=True):
            self.assertEqual(jobs.lock(self.run)["status"], "held")
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                jobs.main(["lock", str(self.run)])
            self.assertEqual(cm.exception.code, 1)
        self.assertEqual(json.loads((self.run / ".lock").read_text())["owner"], "A")

    def test_stale_lock_is_taken_over_with_a_logged_notice(self):
        with self.as_owner("A"):
            jobs.lock(self.run)
        with self.as_owner("B"), mock.patch.object(jobs, "_alive", return_value=False):
            self.assertEqual(jobs.lock(self.run)["status"], "took_over")
        self.assertIn("took over a stale lock from A", (self.run / "log.jsonl").read_text())
        self.assertEqual(json.loads((self.run / ".lock").read_text())["owner"], "B")

    def test_liveness_is_the_owner_process_not_the_heartbeat_age(self):
        lk = {"owner": "claude:123:x", "pid": 123, "start": "Sun Nov  8 01:00:00 2026", "heartbeat": "2020-01-01T00:00:00Z"}
        with mock.patch.object(jobs, "process_start", return_value="Sun Nov  8 01:00:00 2026"):
            self.assertTrue(jobs._alive(lk))
        with mock.patch.object(jobs, "process_start", return_value=None):
            self.assertFalse(jobs._alive(lk))
        self.assertFalse(jobs._alive({"owner": "host:x", "heartbeat": "2020-01-01T00:00:00Z"}))
        self.assertTrue(jobs._alive({"owner": "host:x", "heartbeat": common.now_iso()}))

    def test_unlock_releases_only_the_owners_lock(self):
        with self.as_owner("A"):
            jobs.lock(self.run)
        with self.as_owner("B"):
            self.assertEqual(jobs.unlock(self.run)["status"], "held")
        with self.as_owner("A"):
            self.assertEqual(jobs.unlock(self.run)["status"], "released")
        self.assertFalse((self.run / ".lock").exists())
        self.assertFalse((self.run.parent / ".active.json").exists())

    def test_lock_waits_for_the_run_mutex(self):
        got = []
        with self.as_owner("A"), (self.run / ".mutex").open("a") as m:
            fcntl.flock(m, fcntl.LOCK_EX)  # another session is inside lock() at this moment
            t = threading.Thread(target=lambda: got.append(jobs.lock(self.run)["status"]))
            t.start()
            t.join(0.3)
            self.assertTrue(t.is_alive())
            fcntl.flock(m, fcntl.LOCK_UN)
            t.join(5)
        self.assertEqual(got, ["acquired"])


if __name__ == "__main__":
    unittest.main()
