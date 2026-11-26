import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import run_init


class RunInitTest(unittest.TestCase):
    def test_new_run_creates_layout_and_kb(self):
        with tempfile.TemporaryDirectory() as d:
            run = run_init.new_run("PR Pest Market!", root=f"{d}/research", day="2026-11-08")
            self.assertEqual(run.name, "2026-11-08-pr-pest-market")
            for sub in run_init.SUBDIRS:
                self.assertTrue((run / sub).is_dir(), sub)
            self.assertTrue((run / "BRIEF.md").exists())
            self.assertTrue((run / "PLAN.md").exists())
            self.assertTrue((run / "log.jsonl").exists())
            self.assertTrue((Path(d) / "research" / "_kb" / "LESSONS.md").exists())

    def test_parse_checklist(self):
        text = ("intro\n- [ ] K01 [M] Count PR establishments\n- K02 Price range per visit\n"
                "- [x] K03 [M] Growth 2016-2025\nnot an item")
        items = run_init.parse_checklist(text)
        self.assertEqual([i["id"] for i in items], ["K01", "K02", "K03"])
        self.assertEqual([i["mandatory"] for i in items], [True, False, True])
        self.assertEqual(items[1]["text"], "Price range per visit")
        self.assertEqual(items[0]["status"], "open")

    def test_a_D_tag_marks_a_deliverable_item(self):
        items = run_init.parse_checklist("- [ ] K10 [M] [D] Go/no-go with levers\n- [ ] K11 [D] Outlook\n- [ ] K03 [M] Size")
        self.assertEqual([(i["id"], i["mandatory"], i.get("kind")) for i in items],
                         [("K10", True, "deliverable"), ("K11", False, "deliverable"), ("K03", True, None)])
        self.assertEqual(items[0]["text"], "Go/no-go with levers")

    def test_template_checklist_parses(self):
        tpl = (Path(run_init.SKILL_DIR) / "templates" / "PLAN.md").read_text()
        self.assertGreaterEqual(len(run_init.parse_checklist(tpl)), 2)

    def test_parse_plan_engine_parameters(self):
        text = "**Tier:** Deep · **Estimated agents:** 40\n**Engine (Deep and Campaign only):** wave cap 6 · usage per job 0.8%"
        self.assertEqual(run_init.parse_plan(text), {"tier": "deep", "wave_cap": 6, "usage_per_job": 0.8, "carry": None, "gap_cap": 40})
        self.assertEqual(run_init.parse_plan("nothing"), {"tier": "quick", "wave_cap": None, "usage_per_job": None,
                                                          "carry": None, "gap_cap": 40})
        self.assertEqual(run_init.parse_plan("**Tier:** Deep")["wave_cap"], 8)  # the default cap, recorded in plan.json
        self.assertEqual(run_init.parse_plan("**Tier:** Campaign")["wave_cap"], 30)
        for cap in ("wave cap 12", "wave cap: 12", "wave cap — 12", "wave cap - 12"):  # a separator never drops the cap
            self.assertEqual(run_init.parse_plan(f"**Tier:** Campaign\n{cap} · usage per job 1%")["wave_cap"], 12, cap)

    def test_plan_names_a_carry_run_and_a_gap_cap(self):
        text = ("**Tier:** Campaign\n**Carry:** 2026-11-10-old-run\n"
                "**Engine (Deep and Campaign only):** wave cap 10 · usage per job 1.0% · gap cap 25\n")
        p = run_init.parse_plan(text)
        self.assertEqual((p["carry"], p["gap_cap"]), ("2026-11-10-old-run", 25))
        p = run_init.parse_plan("**Tier:** Deep\n")
        self.assertEqual((p["carry"], p["gap_cap"]), (None, 40))

    def test_the_plan_template_leaves_the_cap_to_the_tier_default(self):
        # a pre-filled number would override Campaign's default of 30 rounds
        tpl = (Path(run_init.__file__).resolve().parent.parent / "templates" / "PLAN.md").read_text()
        for tier, cap in (("Deep", 8), ("Campaign", 30)):
            text = tpl.replace("**Tier:** Quick", f"**Tier:** {tier}")
            self.assertEqual(run_init.parse_plan(text)["wave_cap"], cap)

    # Task 10 review (I1): GAP_CAP takes the first match, so the template's comment must not carry a number after it
    def test_the_plan_template_leaves_the_gap_cap_to_the_engine_line(self):
        tpl = (Path(run_init.__file__).resolve().parent.parent / "templates" / "PLAN.md").read_text()
        text = tpl.replace("**Tier:** Quick", "**Tier:** Campaign")
        self.assertEqual(run_init.parse_plan(text)["gap_cap"], 40)
        self.assertIsNone(run_init.parse_plan(text)["carry"])  # the template only mentions **Carry:** in a comment
        lines = text.splitlines()
        i = next(n for n, l in enumerate(lines) if l.startswith("**Engine"))
        lines[i] += " · gap cap 25"
        self.assertEqual(run_init.parse_plan("\n".join(lines))["gap_cap"], 25)

    def test_plan_parameters_ignore_html_comments(self):
        text = "<!-- e.g. **Carry:** some-run · gap cap 10 -->\n**Tier:** Campaign\n**Engine:** gap cap 25\n"
        p = run_init.parse_plan(text)
        self.assertEqual((p["carry"], p["gap_cap"]), (None, 25))

    def test_checklist_also_writes_plan_json(self):
        with tempfile.TemporaryDirectory() as d:
            run = run_init.new_run("x", root=f"{d}/research", day="2026-11-08")
            plan = (run / "PLAN.md").read_text().replace("**Tier:** Quick", "**Tier:** Campaign")
            (run / "PLAN.md").write_text(plan)
            run_init.write_checklist(run)
            self.assertEqual(json.loads((run / "plan.json").read_text()),
                             {"tier": "campaign", "wave_cap": 30, "usage_per_job": 1.0,
                              "carry": None, "gap_cap": 40})  # the template leaves the cap blank


    def test_new_run_marks_the_research_folder_for_the_mod(self):
        with tempfile.TemporaryDirectory() as d:
            run_init.new_run("x", root=f"{d}/research", day="2026-11-08")
            self.assertTrue((Path(d) / "research" / ".biz-research").exists())

    def test_new_run_cleans_old_firecrawl_captures(self):  # final review (C minor 4): Quick runs never unlock
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d) / "research" / ".fc-00000001.json", Path(d) / "research" / ".fc-00000002.json"
            old.parent.mkdir()
            for f in (old, new):
                f.write_text("{}")
            os.utime(old, (1, 1))
            run_init.new_run("x", root=f"{d}/research", day="2026-11-08")
            self.assertEqual((old.exists(), new.exists()), (False, True))


if __name__ == "__main__":
    unittest.main()