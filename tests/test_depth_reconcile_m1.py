"""T12, reconcile end to end on the real carried M1 run: one web row that conflicts with the Census row c01-001 gives
a pair with both IDs, a cap with its bridge, flags.json entries, an analysis line and a memo line; the grader fails a
memo that cites the losing row alone; a failed reconcile gives `not run` and the stage continues."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import calc
import depth
import depth_fixture as fx
import depth_gate
import depth_io as dio
import depth_memo
import jobs
import merge
import run_init

M1 = Path(os.environ.get("BIZR_M1_RUN") or Path(__file__).resolve().parents[2] / "scratch" / "e2e-runs"
          / "2026-11-08-m1-quick" / "2026-11-08-pr-pest-control-market")  # BIZR_M1_RUN: run it from another checkout
WEB_TEXT = "Industry estimates put Puerto Rico pest control revenue at about 60 million dollars in 2022."


@unittest.skipUnless((M1 / "ledger.csv").exists(), f"the M1 run is not at {M1}")
class ReconcileM1Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        src = Path(self.tmp.name) / "m1-source"  # a private copy: the real folder is read-only evidence
        shutil.copytree(M1, src)
        self.run = Path(self.tmp.name) / "research" / "2026-11-24-m1-depth"
        run_init.carry(self.run, src, deep=True)
        # carry --deep moved the source's plan.json and checklist.json to prior/: write this run's, as checklist would
        fx.write(self.run, "plan.json", {**fx.PLAN, "question_types": ["decision", "market", "growth"]})
        fx.write(self.run, "checklist.json", [{"id": "K01", "mandatory": True, "text": "answer", "status": "open"}])
        c = jobs.new_job(self.run, "collect", {"question": "PR pest control revenue", "key": "web:conflict"})
        self.assertEqual(c, "c06")
        fx.write(self.run, "sources/web-c06.txt", WEB_TEXT)
        fx.write(self.run, "evidence/c06.jsonl", json.dumps(fx.row(
            "c06-001", "Puerto Rico pest control revenue, 2022 (industry estimate)", 60, "USD million",
            "pest control revenue at about 60 million dollars in 2022", "industry-estimate", snap="sources/web-c06.txt",
            url="https://estimates.example/pr", as_of="2022")) + "\n")
        fx.write(self.run, "jobs/c06.result.json", {"status": "complete", "searches": ["q"]})
        fx.write(self.run, "jobs/c06.done", jobs.spec_hash(self.run, "c06"))
        merge.merge(self.run)
        self.bridge, _ = calc.calc(self.run, ["c01-001"], "a/1000", "PR pest control receipts 2022 in USD million",
                                   unit="USD million")
        merge.merge(self.run)
        # the cap is the bridge's own value: 33.615 million = the Census row (33,615 thousand) / 1000
        self.assertAlmostEqual(dio.value(dio.ledger(self.run), self.bridge), 33.615)
        fx.seed_a01(self.run, "# Analysis\nThe PR market is about 60 million a year [c06-001].\n")

    def tearDown(self):
        self.tmp.cleanup()

    def rec(self):
        return {"status": "complete",
                "pairs": [{"id": "P1", "quantity": "PR pest control receipts 2022", "rule": "market", "winner": "c01-001",
                           "loser": "c06-001", "why": "Census is primary and specific; the estimate is neither"}],
                "losing": ["c06-001"],
                "caps": [{"id": "CAP1", "quantity": "PR pest control receipts 2022", "cap": 33.615, "unit": "USD million",
                          "row": "c01-001", "applies_to": ["c06-001"], "bridge": self.bridge}],
                "claims_check": []}

    def test_pair_cap_flags_analysis_and_memo(self):
        self.assertEqual(len(dio.prior_ids(self.run)), 155)  # carry --deep (Plan A, T1)
        (r,) = [jobs.new_job(self.run, "analyze", json.loads(x))
                for x in Path(depth.specs(self.run, "reconcile")["file"]).read_text().splitlines()]
        fx.write(self.run, "depth/reconcile.json", self.rec())
        fx.write(self.run, "depth/reconcile.md", "# Reconcile\nc01-001 (Census) wins over c06-001 (estimate).\n")
        fx.write(self.run, f"jobs/{r}.result.json", {"status": "complete",
                                                     "outputs": ["depth/reconcile.json", "depth/reconcile.md"]})
        self.assertEqual(jobs.validate(self.run, r), (True, "done"))
        depth.status(self.run)
        flags = {f["id"] for f in dio.load_dict(self.run / "depth" / "flags.json")["flags"]}
        self.assertEqual(flags, {"reconcile:loser:c06-001", "reconcile:cap:CAP1:c06-001"})
        # the analysis line: analyze:redteam's local section names both rows
        ans = [{"flag": f, "status": "fixed", "note": "a02 leads with the Census total"} for f in sorted(flags)]
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam", "flags": "local"},
                               lambda j: {f"analysis/{j}.md": "## Where local and web evidence disagree\n- c06-001 only\n",
                                          f"depth/answers/{j}.json": {"answers": ans, "expert_default": "kept"}})
        self.assertFalse(ok)
        self.assertIn("missing c01-001", why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:1",
                                                     "flags": "local"},
                               lambda j: {f"analysis/{j}.md": "## Where local and web evidence disagree\n- c01-001 only\n",
                                          f"depth/answers/{j}.json": {"answers": ans, "expert_default": "kept"}})
        self.assertFalse(ok)
        self.assertIn("missing c06-001", why)
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2",
                                                     "flags": "local"},
                               lambda j: {f"analysis/{j}.md": "## Where local and web evidence disagree\n"
                                                              "- c01-001 (Census) wins over c06-001.\n",
                                          f"depth/answers/{j}.json": {"answers": ans, "expert_default": "kept"}})
        self.assertTrue(ok, why)
        # the memo line, and the grader
        memo = self.run / "deliverables" / "memo.md"
        fx.write(self.run, "deliverables/memo.md", "# Memo\n\n## Answer\nThe market is about 60 million [c06-001].\n")
        notes = [p["note"] for p in depth_memo.memo_problems(self.run, memo)]
        self.assertTrue(any("losing row c06-001 without its pair c01-001" in n for n in notes))
        self.assertTrue(any("above cap CAP1" in n for n in notes))
        # the memo has three problems: the unsettled stage (unfixable: the fixture never consumes it) and the two
        # reconcile ones (writing: the losing row without its pair, the row above the cap)
        probs = depth_memo.memo_problems(self.run, memo)
        self.assertEqual(sorted(p["kind"] for p in probs), ["unfixable", "writing", "writing"])
        self.assertIn("depth stage not settled", [p for p in probs if p["kind"] == "unfixable"][0]["note"])

        def grade(n, fails):
            _, ok, why = fx.finish(
                self.run, "grade", {"deliverable": "deliverables/memo.md", "key": f"grade:{n}"},
                lambda j: {f"verification/{j}.grade.json": {
                    "pass": not fails, "resolve_clean": True,
                    "items": [{"id": i["id"], "pass": True} for i in json.loads((self.run / "checklist.json").read_text())],
                    "failures": fails, "judgments": []}})
            return ok, why
        fail = lambda kind: {"item": "depth", "kind": kind, "severity": "critical", "note": "stub"}  # noqa: E731
        # a clean grade is refused, and the refusal names the reconcile notes, not only the unsettled stage
        ok, why = grade(1, [])
        self.assertFalse(ok)
        self.assertIn("critical failure with item depth", why)
        self.assertIn("losing row c06-001", why)
        self.assertIn("above cap CAP1", why)
        # recording only the unfixable failure leaves the two writing problems unrecorded
        ok, why = grade(2, [fail("unfixable")])
        self.assertFalse(ok)
        self.assertIn("depth failures need kind writing: 2 problems, 0 recorded", why)
        # one writing failure is still short by one
        ok, why = grade(3, [fail("unfixable"), fail("writing")])
        self.assertFalse(ok)
        self.assertIn("depth failures need kind writing: 2 problems, 1 recorded", why)
        # all three recorded (1 unfixable, 2 writing): accepted
        ok, why = grade(4, [fail("unfixable"), fail("writing"), fail("writing")])
        self.assertTrue(ok, why)
        # a memo that cites the Census row, the bridge and the loser together clears both writing problems; only the
        # unfixable one (the stage is never settled in this fixture) remains
        fx.write(self.run, "deliverables/memo.md", "# Memo\n\n## Answer\nCensus puts 2022 receipts at 33.615 million "
                 f"[c01-001, {self.bridge}]; an estimate of 60 million [c06-001] is above that total.\n")
        self.assertEqual([p["kind"] for p in depth_memo.memo_problems(self.run, memo)], ["unfixable"])

    def test_a_failed_reconcile_gives_not_run_and_the_stage_continues(self):
        (r,) = [jobs.new_job(self.run, "analyze", json.loads(x))
                for x in Path(depth.specs(self.run, "reconcile")["file"]).read_text().splitlines()]
        for _ in range(3):  # three rejected results: the job fails
            fx.write(self.run, f"jobs/{r}.result.json", {"status": "complete", "outputs": []})
            jobs.validate(self.run, r)
        self.assertTrue(jobs.is_failed(self.run, r))
        st = depth.status(self.run)
        self.assertEqual(dio.load_dict(self.run / "depth" / "reconcile.json"), {"status": "not run"})
        self.assertIn("consensus", st["ready"])
        self.assertEqual(depth_gate.build_flags(self.run), [])


if __name__ == "__main__":
    unittest.main()
