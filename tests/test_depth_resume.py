"""Resume in a depth run (D8, T13): after the latest carry line, "analyzed" maps to the depth stage and "deepened" to
the red team, but only when the approval logged depth v1."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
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


if __name__ == "__main__":
    unittest.main()
