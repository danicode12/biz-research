"""J1 and the J1 part of T13 (blueprint §7.3): in an upgraded run, jobs.py new returns the existing job for an
existing key, so a step re-entered after a kill never makes a second job; a deep carry's prior jobs never match."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
import jobs


def make_run(d, flags=True):
    run = Path(d) / "research" / "2026-11-24-x"
    for sub in ("jobs", "evidence", "sources"):
        (run / sub).mkdir(parents=True)
    plan = {"tier": "deep", "wave_cap": 8, "usage_per_job": 1.0, "carry": None, "gap_cap": 40}
    (run / "plan.json").write_text(json.dumps({**plan, **({"depth": "v1"} if flags else {})}))
    return run


class JobKeyTest(unittest.TestCase):
    def test_an_existing_key_returns_its_job(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            self.assertTrue(common.upgraded(run))
            a = jobs.new_job(run, "analyze", {"key": "analyze", "xlsx": True})
            self.assertEqual(jobs.new_job(run, "analyze", {"key": "analyze", "xlsx": True}), a)
            self.assertEqual(jobs.all_ids(run), [a])
            self.assertEqual(jobs.new_job(run, "analyze", {"key": "analyze:redteam"}), "a02")
            jobs.new_job(run, "verify", {"claims": ["c01-001"]})  # no key: always a new job
            self.assertEqual(jobs.new_job(run, "verify", {"claims": ["c01-001"]}), "v02")

    def test_a_key_of_another_type_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            jobs.new_job(run, "collect", {"key": "redteam", "question": "q"})
            with self.assertRaisesRegex(ValueError, "belongs to c01, a collect job"):
                jobs.new_job(run, "redteam", {"key": "redteam"})

    def test_a_baseline_run_keeps_the_old_behaviour(self):  # default with no flag lines: byte-for-byte the baseline
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, flags=False)
            self.assertFalse(common.upgraded(run))
            self.assertEqual([jobs.new_job(run, "analyze", {"key": "analyze"}) for _ in range(2)], ["a01", "a02"])

    def test_prior_jobs_of_a_deep_carry_never_match(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, flags=False)
            old = jobs.new_job(run, "analyze", {"key": "analyze"})  # the source run's analysis, carried in
            (run / "local").mkdir()
            (run / "local" / "prior-ids.json").write_text(json.dumps({"source": "old", "rows": [], "jobs": [old]}))
            self.assertTrue(common.upgraded(run))
            self.assertEqual(common.prior_jobs(run), {old})
            new = jobs.new_job(run, "analyze", {"key": "analyze"})
            self.assertEqual((old, new), ("a01", "a02"))
            self.assertEqual(jobs.new_job(run, "analyze", {"key": "analyze"}), new)

    def test_a_spec_that_does_not_parse_is_skipped_by_the_key_lookup(self):  # final review (Task 3 minor)
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            a = jobs.new_job(run, "analyze", {"key": "analyze"})
            (run / "jobs" / "c01.json").write_text('{"key": "analyze", ')  # a broken hand edit
            (run / "jobs" / "c02.json").write_text("")  # an empty one
            (run / "jobs" / "c03.json").write_text("[1, 2]")  # not an object
            self.assertEqual(jobs.job_with_key(run, "analyze"), a)
            self.assertIsNone(jobs.job_with_key(run, "missing"))
            self.assertEqual(jobs.new_job(run, "analyze", {"key": "analyze"}), a)

    def test_a_step_re_entered_after_a_kill_makes_no_duplicate(self):  # T13 (J1)
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            specs = run / "jobs" / "screens.jsonl"
            specs.write_text("".join(json.dumps({"key": f"screen:{n}", "question": "q"}) + "\n" for n in range(3)))
            outs = []
            for _ in range(2):  # the conductor was killed after the first call and runs the same step again
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    jobs.main(["new", str(run), "collect", f"@{specs}"])
                outs.append(buf.getvalue().split())
            self.assertEqual(outs, [["c01", "c02", "c03"]] * 2)
            self.assertEqual(len(jobs.all_ids(run)), 3)


if __name__ == "__main__":
    unittest.main()
