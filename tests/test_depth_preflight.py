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
        self.assertIn("Materiality line changed after the approval", self.go()[0])
        fx.write(self.run, "plan.json", {k: v for k, v in p.items() if k != "depth"})  # even Depth removed is caught
        self.assertEqual(list(depth.edited_flags(self.run)), ["depth"])
        self.assertEqual(len(depth.preflight(self.run, [], "claude-opus-5-5")), 1)

    def test_a_depth_control_line_edited_after_the_approval_is_refused(self):  # final review M4
        import status
        status.log(self.run, "approval", "plan approved")
        line = json.loads((self.run / "log.jsonl").read_text().splitlines()[-1])
        self.assertEqual(line["plan_controls"], depth.plan_controls(self.run))
        self.assertEqual(self.go(), [])
        plan = (self.run / "PLAN.md").read_text()
        for edit in ("**Depth off:** deepen\n", "**Discovery bars:** N 2, X 5%\n"):
            fx.write(self.run, "PLAN.md", plan + edit)
            self.assertEqual(list(depth.edited_flags(self.run)), [depth.CONTROLS], edit)
            (p,) = self.go()
            self.assertIn("PLAN.md's Depth off or Discovery bars lines changed after the approval", p)
            self.assertIn('status.py log RUN approval "<what the owner approved>"', p)
        fx.write(self.run, "PLAN.md", plan)
        self.assertEqual(self.go(), [])

    def test_direction_hints_written_before_theses_never_need_a_reapproval(self):  # final re-review N1 (probe p7)
        import status
        status.log(self.run, "approval", "plan approved")
        plan = (self.run / "PLAN.md").read_text()
        fx.write(self.run, "PLAN.md", plan + "## Depth directions\n- else: residential and drywood instead\n")  # §4.1b
        self.assertEqual(depth.edited_flags(self.run), {})
        self.assertEqual(self.go(), [])
        fx.write(self.run, "PLAN.md", plan + "## Depth directions\n- else: residential\n**Depth off:** anomaly\n")
        self.assertEqual(list(depth.edited_flags(self.run)), [depth.CONTROLS])  # Depth off is still caught

    def test_an_approval_logged_before_the_controls_hash_compares_flags_only(self):
        import common
        from common import log_event
        log_event(self.run, "approval", "plan approved", plan_flags=common.plan_flags(self.run))
        fx.write(self.run, "PLAN.md", "# Plan\n**Depth off:** deepen\n")
        self.assertNotIn(depth.CONTROLS, depth.edited_flags(self.run))

    def test_flag_refusals_name_the_plan_line(self):  # triage Task 10: PLAN labels
        import status
        status.log(self.run, "approval", "plan approved")
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {**p, "question_types": ["decision"]})
        self.assertIn("PLAN.md's Question types line changed", self.go()[0])

    def test_git_tag_without_git_is_no_tag(self):  # triage Task 10: never a traceback in preflight --tag
        with mock.patch.object(depth.subprocess, "run", side_effect=FileNotFoundError("git")):
            self.assertEqual(depth.git_tag(), "")
            self.assertIn("is at an untagged commit, not depth-v1", self.go(tag="depth-v1")[0])
        done = mock.Mock(returncode=0, stdout="depth-v1\n")
        with mock.patch.object(depth.subprocess, "run", return_value=done):
            self.assertEqual(depth.git_tag(), "depth-v1")
            self.assertEqual(self.go(tag="depth-v1"), [])

    def test_cli_go_and_no_flag_exit_0(self):  # triage Task 10
        for prep in (lambda: None, lambda: fx.write(self.run, "plan.json", {
                **json.loads((self.run / "plan.json").read_text()), "depth": None})):
            prep()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
                depth.main(["preflight", str(self.run), "--typed", *depth.TYPED_NEEDED, "--session-model",
                            "claude-opus-5-5"])
            self.assertEqual(e.exception.code, 0)
            self.assertEqual(json.loads(out.getvalue()), {"go": True, "problems": []})

    def test_cli_exit_code(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
            depth.main(["preflight", str(self.run), "--typed", "researcher"])
        self.assertEqual(e.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
