"""T1 and T2 (blueprint §7.3): carry --deep (and --frozen) on the two archived e2e runs. Each class copies its run
folder (and the _kb beside it) to a temp dir; the archived folders are never written."""
import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import merge
import prior
import run_init
import status
import stoprule
from carry_fixture import M1, M2, copy_real
from common import prior_ids, read_jsonl
from resolve import load_ledger

PLAN = """# Plan
**Tier:** Deep
**Depth:** v1
**Models:** claude-opus-5-5
**Firecrawl:** off
**Question types:** decision, market, growth
- [ ] K01 [M] answers the decision
- [ ] K02 [M] numbers trace to IDs
- [ ] K03 [M] commercial termite demand
"""


def carried(case, src, frozen=False):
    """Copy SRC's parent folder (the run and its _kb) into a temp dir, carry --deep from the copy, merge. The run is
    case.crun (never case.run: that would shadow TestCase.run)."""
    case.tmp = tempfile.TemporaryDirectory()
    case.src = copy_real(src, case.tmp.name)
    case.crun = Path(case.tmp.name) / "dst" / "research" / "2026-11-24-depth"
    case.out = run_init.carry(case.crun, case.src, deep=True, frozen=frozen)
    case.summary = merge.merge(case.crun)
    case.led = load_ledger(case.crun)


@unittest.skipUnless(M1.is_dir(), "the archived M1 run is not on this machine")
class CarryDeepM1Test(unittest.TestCase):  # T1
    @classmethod
    def setUpClass(cls):
        carried(cls, M1)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_rows_and_states(self):
        rows = merge.load_rows(self.crun)
        self.assertEqual(len(rows), 155)
        self.assertEqual(Counter(r.get("state") for r in rows), Counter({"found": 151, "not_found": 4}))
        self.assertIn("c03-017", {r["id"] for r in rows})

    def test_verdicts_after_merge(self):
        v = self.summary["verification"]
        self.assertEqual((v["supported"], v["partial"], v["unverified"]), (17, 1, 137))
        self.assertEqual((v["unsupported"], v["contradicted"]), (0, 0))

    def test_every_calc_row_keeps_quote_ok(self):
        calc = [r for r in self.led.values() if r["job"] == "calc"]
        self.assertEqual(len(calc), 24)
        self.assertTrue(all(r["quote_ok"] == "True" for r in calc))

    def test_snapshots_resolve_and_are_kept(self):
        snaps = {r["snapshot"] for r in self.led.values() if r["snapshot"]}
        self.assertEqual(len(snaps), 57)
        self.assertTrue(all((self.crun / s).is_file() for s in snaps))
        files = [p.name for p in (self.crun / "sources").iterdir()]
        self.assertEqual(len([f for f in files if f != "index.jsonl"]), 88)
        self.assertIn("index.jsonl", files)

    def test_items_are_prefixed_and_empty_items_stay_empty(self):
        items = [r.get("item") or "" for r in merge.load_rows(self.crun)]
        self.assertEqual(items.count(""), 26)
        self.assertTrue(all(i.startswith("prior:K") for i in items if i))
        self.assertEqual(len([i for i in items if i]), 129)

    def test_prior_ids_next_collect_and_log(self):
        self.assertEqual(len(prior_ids(self.crun)["rows"]), 155)
        self.assertEqual(jobs.new_job(self.crun, "collect", {"question": "q"}), "c06")
        carry = [e for e in read_jsonl(self.crun / "log.jsonl") if e.get("event") == "carry"][-1]
        self.assertEqual((carry["mode"], carry["next"]), ("deep", "2: plan"))

    def test_the_kb_line_and_lessons_section_are_copied_with_labels(self):
        kb = self.crun.parent / "_kb"
        self.assertIn("(carried from 2026-11-08-pr-pest-control-market) 2026-11-08 · 2026-11-08-pr-pest-control-market ·",
                      (kb / "index.md").read_text())
        les = (kb / "LESSONS.md").read_text()
        self.assertIn("## 2026-11-08 pr-pest-control-market (carried from 2026-11-08-pr-pest-control-market)", les)
        self.assertIn("Use api.census.gov with a key", les)

    def test_the_source_folder_is_untouched(self):
        self.assertIn('"item": "K', (M1 / "evidence" / "c01.jsonl").read_text())
        self.assertFalse((M1 / "local").exists())


@unittest.skipUnless(M2.is_dir(), "the archived M2 run is not on this machine")
class CarryFrozenM2Test(unittest.TestCase):  # T2
    @classmethod
    def setUpClass(cls):
        carried(cls, M2, frozen=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_rows_and_verdicts(self):
        self.assertEqual(self.summary["rows"], 1240)
        v = self.summary["verification"]
        self.assertEqual((v["supported"], v["partial"], v["contradicted"], v["unverified"]), (893, 77, 3, 267))

    def test_calc_and_estimate_rows_keep_their_source_status(self):
        src = load_ledger(M2)
        calc = [i for i, r in self.led.items() if r["job"] == "calc"]
        est = [i for i, r in self.led.items() if r["job"].startswith("e")]
        self.assertEqual((len(calc), len(est)), (117, 22))
        for i in calc + est:
            self.assertEqual((self.led[i]["quote_ok"], self.led[i]["verification"]),
                             (src[i]["quote_ok"], src[i]["verification"]), i)

    def test_old_engine_state_is_in_prior(self):
        for f in ("waves.jsonl", "stoprule.jsonl", "coverage.json", "checklist.json", "plan.json", "merge-summary.json"):
            self.assertTrue((self.crun / "prior" / f).is_file(), f)
        self.assertFalse((self.crun / "waves.jsonl").exists())

    def test_stop_json_has_fired_gaps_and_skipped(self):
        stop = json.loads((self.crun / "stop.json").read_text())
        self.assertEqual((stop["fired"], stop["gaps"], stop["skipped"]), ("frozen", [], []))
        self.assertEqual(stoprule.evaluate(self.crun)["fired"], "frozen")


if __name__ == "__main__":
    unittest.main()
