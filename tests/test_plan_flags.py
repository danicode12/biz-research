"""T3 (blueprint §7.3): the six depth-stage plan flag lines, parsed into plan.json, and the model map."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
import run_init

FLAGS = """**Depth:** v1
**Models:** claude-opus-5-5; verifier=sonnet; fable-session
**Firecrawl:** off · **Firecrawl credit budget:** 0
**Question types:** decision, market, growth
**Weekly windows:** 6
**Materiality:** 25%
"""
PLAN = "# Plan\n**Tier:** Deep\n" + FLAGS + "- [ ] K01 [M] answers the decision\n- [ ] K03 [M] sizes\n"
PARSED = {"depth": "v1",
          "models": {"default": "claude-opus-5-5", "roles": {"verifier": "claude-sonnet-5-5"}, "fable_session": True},
          "firecrawl": "off", "question_types": ["decision", "market", "growth"], "weekly_windows": 6,
          "materiality": 25.0}


class PlanFlagsTest(unittest.TestCase):
    def test_the_six_lines_parse(self):
        p = run_init.parse_plan(PLAN)
        self.assertEqual({k: p[k] for k in common.FLAG_KEYS}, PARSED)
        self.assertEqual(p["tier"], "deep")

    def test_a_plan_without_flag_lines_parses_to_the_baseline_keys_only(self):
        self.assertEqual(set(run_init.parse_plan("**Tier:** Deep\n**Firecrawl credit budget:** 100\n")),
                         {"tier", "wave_cap", "usage_per_job", "carry", "gap_cap"})

    def test_all_six_lines_survive_checklist_run_twice(self):  # T3: fails on v3, which wiped them
        with tempfile.TemporaryDirectory() as d:
            run = run_init.new_run("x", root=f"{d}/research", day="2026-11-24")
            (run / "PLAN.md").write_text(PLAN)
            for _ in range(2):
                with contextlib.redirect_stdout(io.StringIO()):
                    run_init.main(["checklist", str(run)])
                plan = json.loads((run / "plan.json").read_text())
                self.assertEqual({k: plan.get(k) for k in common.FLAG_KEYS}, PARSED)
            self.assertEqual(common.plan_flags(run), PARSED)
            self.assertEqual(common.flags(run)["materiality"], 25.0)
            self.assertEqual(common.plan_params(run)["tier"], "deep")  # plan_params is unchanged

    def test_a_baseline_run_has_no_flags(self):
        with tempfile.TemporaryDirectory() as d:
            run = run_init.new_run("x", root=f"{d}/research", day="2026-11-24")
            (run / "PLAN.md").write_text("**Tier:** Deep\n- [ ] K01 [M] a\n")
            run_init.write_checklist(run)
            self.assertEqual(common.plan_flags(run), {})
            self.assertEqual(common.flags(run), common.FLAG_DEFAULTS)

    def test_a_flag_in_an_html_comment_sets_nothing(self):
        self.assertNotIn("depth", run_init.parse_plan("<!-- **Depth:** v1 -->\n**Tier:** Deep\n"))

    def test_bad_flag_values_stop_checklist_before_anything_is_written(self):
        for bad in ("**Models:** gpt-6", "**Models:** writer=opus", "**Models:** chef=opus; opus",
                    "**Question types:** decision, astrology",
                    "**Depth:** on", "**Depth:** v2", "**Firecrawl:** no", "**Materiality:** 25",
                    "**Weekly windows:** six", "**Depth:**", "**Materiality:** 25% · **Depth:** on"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as d:
                run = run_init.new_run("x", root=f"{d}/research", day="2026-11-24")
                (run / "PLAN.md").write_text(f"**Tier:** Deep\n{bad}\n- [ ] K01 [M] a\n")
                with self.assertRaises(SystemExit) as e:
                    run_init.write_checklist(run)
                self.assertIn("PLAN.md:", str(e.exception))
                self.assertFalse((run / "plan.json").exists())

    def test_two_flags_on_one_line_parse_like_two_lines(self):
        one = ("**Tier:** Deep\n**Depth:** v1 · **Models:** claude-opus-5-5; verifier=sonnet · **Firecrawl:** off\n"
               "**Question types:** decision, market · **Weekly windows:** 6 · **Materiality:** 25%\n")
        p = run_init.parse_plan(one)
        self.assertEqual(p["depth"], "v1")
        self.assertEqual(p["models"], {"default": "claude-opus-5-5", "roles": {"verifier": "claude-sonnet-5-5"},
                                       "fable_session": False})
        self.assertEqual((p["firecrawl"], p["question_types"], p["weekly_windows"], p["materiality"]),
                         ("off", ["decision", "market"], 6, 25.0))
        self.assertEqual(run_init.parse_plan("**Models:** opus · **Firecrawl:** off\n")["models"]["default"],
                         "claude-opus-5-5")

    def test_the_credit_budget_line_is_never_the_firecrawl_flag(self):
        self.assertNotIn("firecrawl", run_init.parse_plan("**Firecrawl credit budget:** 100\n"))

    def test_model_map_returns_a_copy(self):
        a = common.model_map({"depth": "v1"})
        a["roles"]["writer"] = "claude-haiku-5-5"
        a["default"] = "x"
        self.assertEqual(common.model_map({"depth": "v1"}), {"default": "claude-opus-5-5", "roles": {},
                                                              "fable_session": False})
        self.assertEqual(common.DEFAULT_MODEL_MAP["roles"], {})

    def test_the_model_map_resolves_exact_ids(self):
        flags = {"models": PARSED["models"]}
        self.assertEqual(common.resolve_model(flags, "researcher"), "claude-opus-5-5")
        self.assertEqual(common.resolve_model(flags, "verifier"), "claude-sonnet-5-5")
        self.assertEqual(common.resolve_model(flags, "red-teamer", "sonnet"), "claude-sonnet-5-5")  # explicit wins
        self.assertEqual(common.resolve_model(flags, "judge", "claude-haiku-5-5"), "claude-haiku-5-5")
        self.assertEqual(common.resolve_model({"depth": "v1"}, "writer"), "claude-opus-5-5")  # depth v1 default map
        self.assertIsNone(common.resolve_model(common.FLAG_DEFAULTS, "writer"))  # baseline: nothing is resolved
        self.assertEqual(common.resolve_model(common.FLAG_DEFAULTS, "red-teamer", "sonnet"), "sonnet")
        self.assertEqual(common.model_id("Fable"), "claude-fable-5-2")
        self.assertIsNone(common.model_id("gpt-6"))


class ApprovalLineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = run_init.new_run("x", root=f"{self.tmp.name}/research", day="2026-11-24")

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, text):
        (self.run / "PLAN.md").write_text(text)
        run_init.write_checklist(self.run)

    def test_the_approval_line_records_the_flags_the_owner_approved(self):
        import status
        self.plan(PLAN)
        status.log(self.run, "approval", "plan approved", "engine 1: before the first wave")
        line = common.read_jsonl(self.run / "log.jsonl")[-1]
        self.assertEqual(line["plan_flags"], PARSED)
        self.assertEqual(status.approved_flags(self.run)["depth"], "v1")

    def test_a_baseline_approval_line_is_unchanged(self):
        import status
        self.plan("**Tier:** Deep\n- [ ] K01 [M] a\n")
        status.log(self.run, "approval", "plan approved", "engine 1: before the first wave")
        self.assertEqual(sorted(common.read_jsonl(self.run / "log.jsonl")[-1]), ["detail", "event", "next", "ts"])
        self.assertEqual(status.approved_flags(self.run), {})

    def test_only_an_approval_after_the_latest_carry_counts(self):
        import status
        self.plan(PLAN)
        status.log(self.run, "approval", "plan approved")  # the source run's approval, carried in its log
        common.log_event(self.run, "carry", "carried from old", next_step="2: plan", mode="deep")
        self.assertEqual(status.approved_flags(self.run), {})
        self.assertEqual([e["event"] for e in common.log_since_carry(self.run)], ["carry"])
        status.log(self.run, "approval", "plan approved")
        self.assertEqual(status.approved_flags(self.run)["depth"], "v1")


if __name__ == "__main__":
    unittest.main()
