"""T7 (blueprint §7.3) and the Fable-session stop (P2): the preflight refuses a depth run with confidential local
items or on a Fable session, at the start and at every resume, and no job path ever refuses anything."""
import json
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import manifest
import merge
import preflight
import run_init
import status
from carry_fixture import M1, copy_real, finished_run

BASE = {"tier": "deep", "wave_cap": 8, "usage_per_job": 1.0, "carry": None, "gap_cap": 40}
NUMBERS = "PR pest control receipts $34.2 million 2022, 442 workers, NAICS 561710, 633 CBP employees, 12.5% margin"


def make_run(d, depth=True, models=None):
    run = Path(d) / "research" / "2026-11-24-x"
    for sub in ("jobs", "evidence", "sources", "verification"):
        (run / sub).mkdir(parents=True)
    flags = {**({"depth": "v1"} if depth else {}), **({"models": models} if models else {})}
    (run / "plan.json").write_text(json.dumps({**BASE, **flags}))
    return run


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_an_unflagged_owner_note_is_refused_at_start_and_at_resume(self):  # T7 (a)
        manifest.add(self.run, "notes", "N", "local/notes.md")
        start = preflight.check(self.run, "claude-opus-5-5")
        self.assertFalse(start["ok"])
        self.assertIn("notes", start["problems"][0])
        status.log(self.run, "pause", "paused until later", "engine 2: wave loop")  # the run stops; a resume follows
        self.assertFalse(preflight.check(self.run, "claude-opus-5-5")["ok"])
        manifest.add(self.run, "notes", "N", "local/notes.md", confidential=False)  # the owner said it is not
        self.assertTrue(preflight.check(self.run, "claude-opus-5-5")["ok"])
        manifest.add(self.run, "data", "C", "local/pnl.xlsx")
        self.assertEqual(manifest.confidential(self.run), ["data"])

    def test_a_carried_public_prior_run_starts(self):  # T7 (b): catches over-refusal
        old = finished_run(self.tmp.name)
        new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"
        run_init.carry(new, old, deep=True)
        (new / "plan.json").write_text(json.dumps({**BASE, "depth": "v1"}))
        self.assertEqual([i["class"] for i in manifest.load(new)], ["P"])
        self.assertEqual(preflight.check(new, "claude-opus-5-5"), {"ok": True, "applies": True, "problems": []})

    def test_a_carried_prior_run_with_an_internal_row_is_confidential_by_default(self):
        old = finished_run(self.tmp.name)
        shard = old / "evidence" / "c01.jsonl"
        shard.write_text(shard.read_text().replace("https://stats.example/a", "https://internal.client.invalid/a"))
        new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"
        run_init.carry(new, old, deep=True)
        merge.merge(new)
        self.assertEqual(manifest.confidential(new), ["prior"])

    def test_a_throttled_retry_full_of_numbers_runs_and_closes_its_wave(self):  # T7 (c): no guard on any job path
        manifest.add(self.run, "notes", "N", "local/notes.md")  # confidential: only the preflight may refuse
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        (self.run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c], "trimmed": 0, "held": []}))
        status.mark_launch(self.run)
        (self.run / "evidence" / f"{c}.jsonl").write_text(json.dumps({"id": f"{c}-001", "state": "found",
                                                                      "snapshot": "sources/x.txt"}) + "\n")
        (self.run / "jobs" / f"{c}.result.json").write_text(json.dumps(
            {"status": "complete", "throttled": [{"what": NUMBERS, "tool": "websearch", "retry_after": 0}]}))
        out = status.mark_done(self.run, now=datetime(2026, 11, 24, tzinfo=timezone.utc))
        self.assertEqual(out["retries"], ["c02"])
        self.assertEqual(json.loads((self.run / "jobs" / "c02.json").read_text())["lookups"][0]["what"], NUMBERS)
        (self.run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": ["c02"], "trimmed": 0, "held": []}))
        status.mark_launch(self.run)
        (self.run / "evidence" / "c02.jsonl").write_text(json.dumps({"id": "c02-001", "state": "found",
                                                                     "snapshot": "sources/x.txt"}) + "\n")
        (self.run / "jobs" / "c02.result.json").write_text(json.dumps({"status": "complete"}))
        done = status.mark_done(self.run)
        self.assertEqual(done["validated"], {"c02": "done"})
        self.assertIsNone(status.inflight(status.waves(self.run)))  # the wave closed

    def test_a_fable_session_stops_unless_the_plan_opts_in(self):
        self.assertFalse(preflight.check(self.run, "claude-fable-5-2")["ok"])
        self.assertFalse(preflight.check(self.run)["ok"])  # the model must be named
        self.assertTrue(preflight.check(self.run, "claude-opus-5-5")["ok"])
        run = make_run(Path(self.tmp.name) / "optin", models={"default": "claude-opus-5-5", "roles": {},
                                                              "fable_session": True})
        self.assertTrue(preflight.check(run, "claude-fable-5-2")["ok"])

    def test_a_baseline_run_is_never_checked(self):
        run = make_run(Path(self.tmp.name) / "base", depth=False)
        self.assertEqual(preflight.check(run, "claude-fable-5-2"), {"ok": True, "applies": False, "problems": []})

    def test_the_cli_exits_1_on_a_refusal(self):
        manifest.add(self.run, "notes", "N", "local/notes.md")
        with self.assertRaises(SystemExit) as e, unittest.mock.patch("sys.stdout"):
            preflight.main([str(self.run), "--session-model", "claude-opus-5-5"])
        self.assertEqual(e.exception.code, 1)


@unittest.skipUnless(M1.is_dir(), "the archived M1 run is not on this machine")
class PreflightM1Test(unittest.TestCase):
    def test_the_carried_m1_run_starts(self):  # T7 (b) on the real folder: every M1 URL is public
        with tempfile.TemporaryDirectory() as d:
            src = copy_real(M1, d)
            new = Path(d) / "dst" / "research" / "2026-11-24-m1"
            run_init.carry(new, src, deep=True)
            (new / "plan.json").write_text(json.dumps({**BASE, "depth": "v1"}))
            self.assertTrue(preflight.check(new, "claude-opus-5-5")["ok"])


if __name__ == "__main__":
    unittest.main()
