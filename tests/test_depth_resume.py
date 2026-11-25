"""Resume in a depth run (D8, T13): after the latest carry line, "analyzed" maps to the depth stage and "deepened" to
the red team, but only when the approval logged depth v1."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import depth_fixture as fx
import status


class DepthResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_depth_stage_lines(self):
        status.log(self.run, "approval", "plan approved")
        status.log(self.run, "stage", "analyzed")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.1b: depth stage")
        status.log(self.run, "stage", "deepened")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.2: red team")

    def test_without_depth_at_approval_analyzed_goes_to_the_red_team(self):
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {k: v for k, v in p.items() if k != "depth"})
        status.log(self.run, "approval", "plan approved")
        status.log(self.run, "stage", "analyzed")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.2: red team")

    def test_a_source_runs_lines_before_the_carry_are_ignored(self):
        status.log(self.run, "approval", "plan approved")
        status.log(self.run, "stage", "deepened")
        status.log(self.run, "carry", "carried from the source")
        self.assertEqual(status.resume_point(self.run)["step"], "plan")

    def test_a_void_trial_resumes_at_done(self):  # final review M2: whatever the latest Next says
        status.log(self.run, "approval", "plan approved")
        status.log(self.run, "stage", "analyzed", next_step="engine 4.1b: chain")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.1b: chain")
        status.log(self.run, "void", "stage skipped: theses below quorum", next_step="done (void trial)")
        self.assertEqual(status.resume_point(self.run)["step"], "done (void trial)")

    def test_a_void_file_alone_resumes_at_done(self):  # the void line was never logged (a kill before it)
        status.log(self.run, "approval", "plan approved")
        status.log(self.run, "stage", "deepened", next_step="engine 4.2: red team")
        fx.write(self.run, "depth/void.json", {"reason": "analyze:redteam failed after its split retry"})
        self.assertEqual(status.resume_point(self.run)["step"], "done (void trial)")

    def test_a_frozen_depth_run(self):  # triage Task 11: a frozen carry never re-enters collection, keeps 4.1b steps
        status.log(self.run, "approval", "plan approved")
        fx.write(self.run, "stop.json", {"rule": "frozen"})
        status.log(self.run, "note", "x", next_step="engine 3.2: verification")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.1: analyze")
        status.log(self.run, "stage", "analyzed", next_step="engine 4.1b: theses")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.1b: theses")

    def test_depth_added_after_the_approval(self):  # triage Task 11: the approval rules, and preflight refuses
        import depth
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {k: v for k, v in p.items() if k in common.PLAN_DEFAULTS})  # no flag lines
        status.log(self.run, "approval", "plan approved")
        fx.write(self.run, "plan.json", p)
        status.log(self.run, "stage", "analyzed")
        self.assertEqual(status.resume_point(self.run)["step"], "engine 4.2: red team")
        self.assertEqual(depth.edited_flags(self.run)["depth"], (None, "v1"))
        self.assertIn("PLAN.md's Depth line changed after the approval", depth.preflight(self.run, [])[0])


if __name__ == "__main__":
    unittest.main()
