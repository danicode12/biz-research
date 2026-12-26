# tests/test_analysis_dryrun.py
"""Analysis campaign dry run: stub agents drive the real scripts from carry-in to a validated reader job."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import intake
import jobs
import ledger_add
import model
import packs
import run_init
import tags

PLAN = """# Plan
**Tier:** Campaign · **Estimated agents:** 40
**Carry:** 2026-11-13-campaign
**Engine (Deep and Campaign only):** wave cap 6 · usage per job 1.0% · gap cap 5
- [ ] K03 [M] baseline
- [ ] K04 [M] accounts
- [ ] K07 [M] contact center
"""


class AnalysisDryRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        src = fx.make_run(self.tmp.name)
        (src / "deliverables" / "memo.md").write_text("old memo")
        self.run = src.parent / "2026-11-14-replan"
        run_init.carry(self.run, src)
        (self.run / "PLAN.md").write_text(PLAN)
        run_init.write_checklist(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def done(self, jid, outputs, files):
        for rel, obj in files.items():
            p = self.run / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(obj if isinstance(obj, str) else json.dumps(obj))
        (self.run / "jobs" / f"{jid}.result.json").write_text(json.dumps({"status": "complete", "outputs": outputs}))
        ok, why = jobs.validate(self.run, jid)
        self.assertTrue(ok, f"{jid}: {why}")

    def test_carry_to_reader(self):
        run = self.run
        self.assertEqual(json.loads((run / "plan.json").read_text())["gap_cap"], 5)
        # 1 intake
        doc = Path(self.tmp.name) / "profile.txt"
        doc.write_text("Revenue 2025 was 39.4 million. Division X 24.4 million. Division Y 15.0 million.")
        d = jobs.new_job(run, "datapull", {"recipe": "internal", "items": ["K03"], "key": "intake:profile"})
        rec = intake.extract(run, doc, d, "client", "profile")
        for claim, v, q in (("Revenue 2025", 39.4, "Revenue 2025 was 39.4 million"),
                            ("Division X 2025", 24.4, "Division X 24.4 million"),
                            ("Division Y 2025", 15.0, "Division Y 15.0 million")):
            ledger_add.add(run, d, {"item": "K03", "claim": claim, "type": "FACT", "state": "found", "value": v,
                                    "unit": "USD million", "quote": q, "url": rec["url"], "locator": "t1",
                                    "publisher": "client", "origin": "client mgmt accounts", "reliability": "B",
                                    "snapshot": rec["path"]})
        ids = [f"{d}-001", f"{d}-002", f"{d}-003"]
        self.assertEqual(d, "d02")  # the carried d01 job keeps its ID
        out = intake.check(run, d, feet=[{"label": "divisions", "parts": ids[1:], "total": ids[0], "tol": 0.051}])
        self.assertEqual(out["unverified"], [])
        self.done(d, [], {})  # the conductor closes the datapull job (references/analysis-campaign.md §1 step 4)
        # 2 tree, tags, packs
        fx.write_tree(run)
        tags.write_rule(run)
        self.assertEqual(len(packs.build_all(run)), 2)
        # 3 leaves (template per pillar) and a check that waits for its leaf
        jobs.set_template(run, "leaf-p1", {"type": "leaf", "instructions": "cards for the baseline"})
        l1 = jobs.new_job(run, "leaf", {"template": "leaf-p1", "leaf": "P1.1.1", "key": "leaf:P1.1.1", "pilot": True})
        h1 = jobs.new_job(run, "check", {"card": l1, "key": f"check:{l1}", "after": [l1]})
        self.assertIn(h1, jobs.launchable(run)["held"])
        self.done(l1, [f"analysis/cards/{l1}.json"], {f"analysis/cards/{l1}.json": fx.card()})
        self.assertIn(h1, jobs.launchable(run)["launch"])
        self.done(h1, [f"analysis/checks/{h1}.json"], {f"analysis/checks/{h1}.json": {"card": l1, "pass": True, "notes": []}})
        # 5 reduce, synth, modules
        u1 = jobs.new_job(run, "reduce", {"sub": "P1.1", "cards": [l1], "key": "reduce:P1.1", "after": [l1, h1]})
        self.done(u1, [f"analysis/reduce/{u1}.json"], {f"analysis/reduce/{u1}.json": {
            "sub": "P1.1", "answer": "Margin about 24% on the management basis [d01-001].", "cards": [l1],
            "conflicts": [{"status": "resolved", "reason": "different cost basis", "ids": ["c01-004", "c01-005"]}],
            "model_inputs": fx.card()["model_inputs"]}})
        s1 = jobs.new_job(run, "synth", {"pillar": "P1", "reducers": [u1], "key": "synth:P1", "after": [u1]})
        self.done(s1, ["analysis/pillars/P1.md", "analysis/model/p1.json"], {
            "analysis/pillars/P1.md": "# P1\nMargin about 24% [d01-001].",
            "analysis/model/p1.json": {"inputs": [{"name": "p1_margin_mgmt", "label": "margin", "value": 24.3,
                                                   "unit": "%", "id": "d01-001"}]}})
        (run / "analysis" / "model" / "core.json").write_text(json.dumps({"outputs": [
            {"name": "margin_share", "label": "margin as a share", "formula": "=p1_margin_mgmt", "unit": "%",
             "claim": "run-rate margin"}]}))
        spec, problems = model.load_modules(run / "analysis" / "model")
        self.assertEqual(problems + model.check_spec(run, spec), [])
        # the workbook build needs LibreOffice and openpyxl (the skill venv); test_model.py covers it there
        if shutil.which("soffice") and importlib.util.find_spec("openpyxl"):
            self.assertTrue(model.build(run, modules=run / "analysis" / "model")["ok"])
        # 6 tournament and 7 reader
        o1 = jobs.new_job(run, "strategist", {"key": "strategist:1"})
        self.done(o1, [f"analysis/strategies/{o1}.json"], {f"analysis/strategies/{o1}.json": {"strategies": [
            {"name": "Defend then grow", "moves": [{"move": "re-bid", "cost": "[J] 150k", "gate": "award", "owner": "CEO"}],
             "scenario": "base"}]}})
        j1 = jobs.new_job(run, "judge", {"mode": "rank", "key": "rank:1"})
        self.done(j1, [f"analysis/judges/{j1}.json"], {f"analysis/judges/{j1}.json": {
            "ranks": [{"strategy": "Defend then grow", "rank": 1, "why": "only one"}]}})
        q1 = jobs.new_job(run, "reader", {"key": "reader:1"})
        self.done(q1, [f"analysis/reader/{q1}.json"], {f"analysis/reader/{q1}.json": {
            "issues": [{"text": "pre-write a G&A cut", "kind": "no_owner", "why": "who writes it?"}]}})
        self.assertEqual(jobs.pending(run), [])


if __name__ == "__main__":
    unittest.main()
