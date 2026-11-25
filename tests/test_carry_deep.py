"""carry --deep and --frozen on a small synthetic run (blueprint §4); the real-folder checks are test_carry_real.py."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import merge
import prior
import run_init
from carry_fixture import finished_run
from common import prior_ids, read_jsonl


class CarryDeepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"

    def tearDown(self):
        self.tmp.cleanup()

    def test_deep_carry_moves_engine_state_prefixes_items_and_lists_prior_ids(self):
        out = run_init.carry(self.new, self.old, deep=True)
        self.assertEqual(out["deep"]["prior_rows"], 2)
        for f in ("waves.jsonl", "stoprule.jsonl", "coverage.json", "checklist.json", "plan.json", "merge-summary.json"):
            self.assertTrue((self.new / "prior" / f).is_file(), f)
        for f in ("waves.jsonl", "coverage.json", "checklist.json", "plan.json", "verification/merge-summary.json"):
            self.assertFalse((self.new / f).exists(), f)
        self.assertEqual([r["item"] for r in read_jsonl(self.new / "evidence" / "c01.jsonl")], ["prior:K03", ""])
        self.assertEqual([r["item"] for r in merge.load_rows(self.new)], ["prior:K03", ""])
        ids = prior_ids(self.new)
        self.assertEqual((ids["source"], ids["rows"], ids["jobs"]), ("2026-11-10-old", ["c01-001", "c01-002"], ["a01", "c01"]))
        man = json.loads((self.new / "local" / "manifest.json").read_text())
        self.assertEqual(man["items"], [{"id": "prior", "class": "P", "source": "2026-11-10-old", "path": "prior/"}])
        last = read_jsonl(self.new / "log.jsonl")[-1]
        self.assertEqual((last["event"], last["mode"], last["next"]), ("carry", "deep", "2: plan"))
        self.assertNotIn("frozen", last)
        self.assertFalse((self.new / "stop.json").exists())
        self.assertEqual(jobs.new_job(self.new, "collect", {"question": "q"}), "c02")
        self.assertEqual((self.old / "evidence" / "c01.jsonl").read_text().count('"item": "K03"'), 1)  # source untouched

    def test_a_second_merge_keeps_the_prefixed_items(self):
        run_init.carry(self.new, self.old, deep=True)
        merge.merge(self.new)
        self.assertEqual({r["id"]: r["item"] for r in merge.load_rows(self.new)}["c01-001"], "prior:K03")
        self.assertIn("prior:K03", (self.new / "ledger.csv").read_text())

    def test_the_kb_index_line_and_lessons_section_are_copied_with_labels(self):
        run_init.carry(self.new, self.old, deep=True)
        kb = self.new.parent / "_kb"
        self.assertIn("- (carried from 2026-11-10-old) 2026-11-10 · 2026-11-10-old · Is it big? · yes",
                      (kb / "index.md").read_text())
        self.assertNotIn("other", (kb / "index.md").read_text())
        les = (kb / "LESSONS.md").read_text()
        self.assertIn("## 2026-11-10 old (Deep) (carried from 2026-11-10-old)\n- Census API needs a key.", les)
        self.assertNotIn("not this one", les)
        self.assertEqual(prior.copy_kb(self.new, self.old), {"index": 0, "lessons": 0})  # a second copy adds nothing

    def test_frozen_writes_stop_json_and_needs_deep(self):
        with self.assertRaisesRegex(ValueError, "--frozen needs --deep"):
            run_init.carry(self.new, self.old, frozen=True)
        self.assertFalse(self.new.exists())
        run_init.carry(self.new, self.old, deep=True, frozen=True)
        stop = json.loads((self.new / "stop.json").read_text())
        self.assertEqual((stop["fired"], stop["rule"], stop["gaps"], stop["skipped"]), ("frozen", "frozen", [], []))
        self.assertTrue(read_jsonl(self.new / "log.jsonl")[-1]["frozen"])

    def test_a_plain_carry_is_unchanged(self):
        run_init.carry(self.new, self.old)
        self.assertFalse((self.new / "local").exists())
        self.assertTrue((self.new / "waves.jsonl").exists())
        self.assertEqual(read_jsonl(self.new / "log.jsonl")[-1]["next"], "analysis-campaign 0.2: brief and plan")


class CarryDeepPendingSourceTest(unittest.TestCase):  # review: a source job left pending is failed, never relaunched
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        (self.old / "jobs" / "c02.json").write_text(json.dumps({"id": "c02", "type": "collect", "items": ["K03"]}))
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_pending_source_job_is_carried_as_failed(self):
        spec = (self.old / "jobs" / "c02.json").read_bytes()
        run_init.carry(self.new, self.old, deep=True)
        self.assertEqual(prior_ids(self.new)["jobs"], ["a01", "c01", "c02"])
        self.assertTrue(jobs.is_failed(self.new, "c02"))
        self.assertEqual((self.new / "jobs" / "c02.failed").read_text().split("\n", 1)[1],
                         "not carried: pending in 2026-11-10-old")
        self.assertTrue(jobs.is_done(self.new, "c01") and jobs.is_done(self.new, "a01"))
        self.assertEqual((self.new / "jobs" / "c02.json").read_bytes(), spec)  # the spec itself is not edited
        self.assertEqual(jobs.pending(self.new), [])
        self.assertEqual(jobs.launchable(self.new)["launch"], [])
        self.assertFalse((self.old / "jobs" / "c02.failed").exists())  # the source run is untouched


class PriorReadersTest(unittest.TestCase):  # the T1 "Use" checks on the synthetic run (they always run)
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"
        run_init.carry(self.new, self.old, deep=True)
        merge.merge(self.new)

    def tearDown(self):
        self.tmp.cleanup()

    def test_packs_selector_and_cited_rows(self):
        import stoprule
        self.assertEqual(prior.usable(self.new), ["c01-001"])
        self.assertEqual(prior.public(self.new), [])
        self.assertEqual(prior.reconcile_rows(self.new), ["c01-001", "c01-002"])
        self.assertEqual(prior.cited(self.new, ["see [c01-001] and [c09-001]"]), ["c01-001"])
        self.assertEqual(set(stoprule.live_specs(self.new)), set())

    def test_launchable_never_launches_a_prior_job(self):
        (self.new / "jobs" / "c01.done").unlink()  # a prior job that reads as pending (a hand edit, an old bug)
        self.assertIn("c01", jobs.pending(self.new))
        c = jobs.new_job(self.new, "collect", {"question": "q", "items": ["K03"]})
        self.assertEqual(jobs.launchable(self.new)["launch"], [c])

    def test_prior_rows_are_not_load_bearing_until_cited(self):
        self.assertEqual(jobs.verify_batches(self.new), [])
        made = jobs.verify_batches(self.new, extra=prior.cited(self.new, ["[c01-001]"]))
        self.assertEqual(json.loads((self.new / "jobs" / f"{made[0]}.json").read_text())["claims"], ["c01-001"])


if __name__ == "__main__":
    unittest.main()
