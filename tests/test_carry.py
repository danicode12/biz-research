# tests/test_carry.py
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs
import run_init
from common import read_jsonl


def finished_run(root):
    old = Path(root) / "research" / "2026-11-10-old"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "deliverables"):
        (old / sub).mkdir(parents=True)
    (old / "ledger.csv").write_text("id,value\nc01-001,92\n")
    (old / "evidence" / "c01.jsonl").write_text(json.dumps({"id": "c01-001", "value": 92}) + "\n")
    (old / "jobs" / "c01.json").write_text(json.dumps({"id": "c01", "type": "collect"}))
    (old / "deliverables" / "memo.md").write_text("old memo")
    (old / "analysis" / "a01.md").write_text("old analysis")
    (old / "analysis" / "model.json").write_text("{}")
    (old / "analysis" / "r01.redteam.md").write_text("kept")
    for f in ("BRIEF.md", "PLAN.md", "STATUS.md", "fit.json", "stop.json", ".lock"):
        (old / f).write_text("x")
    (old / "log.jsonl").write_text("")
    return old


class CarryTest(unittest.TestCase):
    def test_carry_keeps_evidence_ids_and_archives_the_old_answer(self):
        with tempfile.TemporaryDirectory() as d:
            old = finished_run(d)
            new = old.parent / "2026-11-13-new"
            out = run_init.carry(new, old)
            self.assertEqual(out["rows"], 1)
            self.assertEqual((new / "evidence" / "c01.jsonl").read_text(), (old / "evidence" / "c01.jsonl").read_text())
            self.assertEqual((new / "deliverables" / "prior" / "memo.md").read_text(), "old memo")
            self.assertFalse((new / "deliverables" / "memo.md").exists())
            self.assertTrue((new / "analysis" / "prior" / "a01.md").exists())
            self.assertTrue((new / "analysis" / "prior" / "model.json").exists())
            self.assertTrue((new / "analysis" / "r01.redteam.md").exists())  # only analyses and the model move
            self.assertEqual((new / "prior" / "PLAN.md").read_text(), "x")
            self.assertIn("Plan", (new / "PLAN.md").read_text())  # a fresh template
            for f in ("STATUS.md", "fit.json", "stop.json", ".lock"):
                self.assertFalse((new / f).exists(), f)
            last = read_jsonl(new / "log.jsonl")[-1]
            self.assertEqual(last["event"], "carry")
            self.assertEqual(last["next"], "analysis-campaign 0.2: brief and plan")  # carry runs before the interview
            self.assertTrue((old / "deliverables" / "memo.md").exists())  # the source run is untouched
            # the old jobs stay in jobs/, so new IDs never reuse an old evidence shard
            self.assertEqual(jobs.new_job(new, "collect", {"question": "q"}), "c02")

    def test_carry_drops_the_source_runs_stats_snapshots(self):
        # release review M3: the carried run's resolve read the source's frozen [run:] statistics until its own write
        import resolve
        with tempfile.TemporaryDirectory() as d:
            old = finished_run(d)
            (old / "jobs" / "w01.json").write_text(json.dumps({"id": "w01", "type": "write"}))
            (old / "verification" / "stats-at-write-w01.json").write_text(json.dumps({"rows": 1}))
            (old / "verification" / "merge-summary.json").write_text(json.dumps({"rows": 7}))
            new = old.parent / "2026-11-13-new"
            for deep in (False, True):
                if deep:
                    import shutil
                    shutil.rmtree(new)
                run_init.carry(new, old, deep=deep)
                self.assertEqual(list((new / "verification").glob("stats-at-write-*.json")), [])
                if not deep:  # a deep carry moves the old engine state to prior/
                    self.assertEqual(resolve.run_stats(new)["rows"], 7)  # the live statistics
                self.assertTrue((old / "verification" / "stats-at-write-w01.json").exists())  # the source is untouched

    def test_carry_refuses_an_existing_target_or_an_unfinished_source(self):
        with tempfile.TemporaryDirectory() as d:
            old = finished_run(d)
            with self.assertRaisesRegex(ValueError, "already exists"):
                run_init.carry(old, old)
            (old / "ledger.csv").unlink()
            with self.assertRaisesRegex(ValueError, "no ledger.csv"):
                run_init.carry(old.parent / "new", old)


if __name__ == "__main__":
    unittest.main()
