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

    def test_template_checklist_parses(self):
        tpl = (Path(run_init.SKILL_DIR) / "templates" / "PLAN.md").read_text()
        self.assertGreaterEqual(len(run_init.parse_checklist(tpl)), 2)


if __name__ == "__main__":
    unittest.main()
