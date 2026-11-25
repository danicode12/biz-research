"""depth.py preflight (D8, §7.1): typed roles, Question types, Plan A's refusals, and the build tag."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth
import depth_fixture as fx
import preflight


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, typed=depth.TYPED_NEEDED, **kw):
        return depth.preflight(self.run, typed, kw.pop("session_model", "claude-opus-5-5"), **kw)

    def test_all_typed_goes(self):
        self.assertEqual(self.go(), [])

    def test_an_untyped_role_stops_the_run(self):
        probs = self.go([r for r in depth.TYPED_NEEDED if r != "judge"])
        self.assertEqual(probs, ["agent type biz-research:judge is not listed: the depth stage never runs it untyped"])

    def test_question_types_are_required(self):
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {**p, "question_types": []})
        self.assertIn("no Question types line", self.go()[0])

    def test_firecrawl_must_be_off(self):
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {**p, "firecrawl": "on"})
        self.assertEqual(self.go(), ["PLAN.md needs **Firecrawl:** off: this build never uses Firecrawl"])

    def test_plan_a_refusals_pass_through(self):
        refused = {"ok": False, "applies": True, "problems": ["local/manifest.json has confidential items (notes)"]}
        with mock.patch.object(preflight, "check", return_value=refused):
            self.assertEqual(self.go(), refused["problems"])

    def test_a_tag_mismatch_names_the_checkout_to_restore(self):
        with mock.patch.object(depth, "git_tag", return_value="trial-baseline"):
            probs = self.go(tag="depth-v1")
        self.assertEqual(len(probs), 1)
        self.assertIn("is at trial-baseline, not depth-v1", probs[0])
        self.assertIn("checkout depth-v1", probs[0])

    def test_a_run_without_depth_always_goes(self):
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {**p, "depth": None})
        self.assertEqual(depth.preflight(self.run, []), [])

    def test_a_flag_edited_after_the_approval_is_refused(self):  # final review: resume compares approved and current flags
        import status
        status.log(self.run, "approval", "plan approved")
        self.assertEqual(self.go(), [])
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {**p, "materiality": 10.0})
        self.assertEqual(depth.edited_flags(self.run), {"materiality": (25.0, 10.0)})
        self.assertIn("materiality line changed after the approval", self.go()[0])
        fx.write(self.run, "plan.json", {k: v for k, v in p.items() if k != "depth"})  # even Depth removed is caught
        self.assertEqual(list(depth.edited_flags(self.run)), ["depth"])
        self.assertEqual(len(depth.preflight(self.run, [], "claude-opus-5-5")), 1)

    def test_cli_exit_code(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
            depth.main(["preflight", str(self.run), "--typed", "researcher"])
        self.assertEqual(e.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
