"""A deep carry's failed or blocked verify jobs are no misses of this run (final review): a cited prior row can still
be re-verified through `prior.py cited` and `jobs.py verify-batches --ids`."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_fixture as fx
import jobs
import merge


class PriorVerifyMissTest(unittest.TestCase):
    def test_carry_time_failures_never_block_a_cited_prior_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            fx.write(run, "evidence/c03.jsonl", json.dumps(fx.row("c03-001", *fx.SCREEN_ROWS["spend"], "survey-c")) + "\n")
            fx.write(run, "jobs/c03.json", {"id": "c03", "type": "collect", "key": "seed:c03"})
            fx.write(run, "jobs/c03.done", jobs.spec_hash(run, "c03"))
            for v in ("v02", "v03"):  # two source-run verify jobs that failed: before the fix, two misses block it
                fx.write(run, f"jobs/{v}.json", {"id": v, "type": "verify", "claims": ["c03-001"], "lenses": ["refetch"]})
                jobs.fail(run, v, "not carried: pending in the source run")
            fx.write(run, "local/prior-ids.json", {"source": "old", "rows": ["c01-001", "c01-002", "c01-003", "c03-001"],
                                                   "jobs": ["c01", "c03", "v02", "v03"]})
            merge.merge(run)
            self.assertNotIn("c03-001", jobs.verify_history(run)[1])
            made = jobs.verify_batches(run, extra=["c03-001"])
            self.assertEqual([jobs._spec(run, j)["claims"] for j in made], [["c03-001"]])

    def test_a_prior_job_that_ended_blocked_is_no_miss(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            v = fx.seed_done(run, "verify", {"claims": ["c01-002"], "lenses": ["refetch"]}, status="blocked")
            self.assertEqual(jobs.verify_history(run)[1], {"c01-002": 1})  # this run's own: a miss
            fx.write(run, "local/prior-ids.json", {"source": "old", "rows": ["c01-001", "c01-002", "c01-003"],
                                                   "jobs": ["c01", v]})
            self.assertEqual(jobs.verify_history(run)[1], {})

    def test_prior_adjudicators_failures_are_no_miss_but_their_abstentions_still_count(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            spec = {"claims": ["c01-002"], "lenses": ["adjudicate"]}
            failed = [jobs.new_job(run, "verify", spec) for _ in range(2)]
            for j in failed:
                jobs.fail(run, j, "stub")
            abstained = [fx.seed_done(run, "verify", spec, lambda j: {f"verification/{j}.verdicts.jsonl": json.dumps(
                {"id": "c01-002", "verdict": "unverified", "lens": "adjudicate"}) + "\n"}) for _ in range(2)]
            fx.write(run, "local/prior-ids.json", {"source": "old", "rows": ["c01-001", "c01-002", "c01-003"],
                                                   "jobs": ["c01", *failed, *abstained]})
            self.assertEqual(jobs.verify_history(run, True)[1], {"c01-002": 2})  # the two abstentions only
            self.assertIn("c01-002", jobs.adjudication_over(run))  # adjudication stays closed

    def test_this_runs_own_misses_still_count(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            v = jobs.new_job(run, "verify", {"claims": ["c02-004"], "lenses": ["refetch"]})
            jobs.fail(run, v, "stub")
            self.assertEqual(jobs.verify_history(run)[1], {"c02-004": 1})


if __name__ == "__main__":
    unittest.main()
