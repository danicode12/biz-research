import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
import jobs
import usage
from common import log_event, read_jsonl

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
RESET = "2026-11-08T15:00:00.000Z"


def make_run(d, per_job=1.0):
    run = Path(d) / "research" / "2026-11-08-x"
    for sub in ("jobs", "evidence", "sources", "verification"):
        (run / sub).mkdir(parents=True)
    (run / "plan.json").write_text(json.dumps({"tier": "deep", "usage_per_job": per_job}))
    return run


def reading(run, when=NOW, **windows):
    """The mod's usage file: windows as five_hour=(percent, resetsAt)."""
    rec = {"ts": when.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "why": "test"}
    rec.update({k: {"percentUsed": p, "resetsAt": r} for k, (p, r) in windows.items()})
    (run.parent / ".usage.json").write_text(json.dumps(rec))


def collect_jobs(run, n):
    return [jobs.new_job(run, "collect", {"question": f"q{i}"}) for i in range(n)]


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)
        patcher = mock.patch.object(usage, "host_warnings", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_unknown_usage_launches_every_job(self):
        ids = collect_jobs(self.run, 3)
        dec = usage.fit(self.run, NOW)
        self.assertEqual((dec["action"], dec["jobs"], dec["trimmed"]), ("launch", ids, 0))
        self.assertIn("unknown", dec["reason"])
        self.assertEqual(dec["ts"], "2026-11-08T12:00:00Z")  # fit.json's time is the decision's `now`
        self.assertEqual(json.loads((self.run / "fit.json").read_text())["jobs"], ids)

    def test_stale_or_empty_usage_is_unknown(self):
        reading(self.run, NOW - timedelta(minutes=20), five_hour=(50, RESET))
        self.assertIsNone(usage.read_usage(self.run, NOW))
        reading(self.run)  # fresh, but no window (not a subscription)
        self.assertIsNone(usage.read_usage(self.run, NOW))
        reading(self.run, five_hour=(50, RESET))
        self.assertEqual(usage.read_usage(self.run, NOW), {"five_hour": {"pct": 50.0, "resets_at": RESET}})

    def test_wave_is_trimmed_to_the_headroom(self):
        ids = collect_jobs(self.run, 10)
        reading(self.run, five_hour=(90, RESET))
        dec = usage.fit(self.run, NOW)  # floor((95 - 90) / 1.0) - 1 reserved = 4
        self.assertEqual((dec["action"], dec["jobs"], dec["trimmed"]), ("launch", ids[:4], 6))

    def test_the_tightest_window_decides(self):
        ids = collect_jobs(self.run, 10)
        reading(self.run, five_hour=(50, RESET), seven_day=(92, "2026-11-12T00:00:00Z"))
        self.assertEqual(usage.fit(self.run, NOW)["jobs"], ids[:2])  # floor(3 / 1.0) - 1

    def test_pause_when_nothing_fits_then_resume_after_the_reset(self):
        collect_jobs(self.run, 2)
        reading(self.run, five_hour=(94.5, RESET))
        dec = usage.fit(self.run, NOW)
        self.assertEqual((dec["action"], dec["resume_at"]), ("pause", "2026-11-08T15:05:00Z"))
        rec = usage.pause(self.run)
        active = json.loads((self.run.parent / ".active.json").read_text())
        self.assertEqual((active["paused"], active["resume_at"], active["run"]), (True, "2026-11-08T15:05:00Z", rec["run"]))
        self.assertIn('"event": "pause"', (self.run / "log.jsonl").read_text())

    def test_a_window_without_reset_time_is_rechecked_in_30_minutes(self):
        collect_jobs(self.run, 1)
        reading(self.run, five_hour=(96, None))
        self.assertEqual(usage.fit(self.run, NOW)["resume_at"], "2026-11-08T12:30:00Z")

    def test_measured_waves_replace_the_estimate(self):
        later = "2026-11-08T20:00:00Z"
        waves = [{"wave": 1, "event": "launch", "jobs": ["c01", "c02", "c03", "c04"],
                  "usage": {"five_hour": {"pct": 40.0, "resets_at": RESET}}},
                 {"wave": 1, "event": "done", "usage": {"five_hour": {"pct": 47.0, "resets_at": RESET}}},
                 {"wave": 2, "event": "launch", "jobs": ["c05"], "usage": {"five_hour": {"pct": 10.0, "resets_at": RESET}}},
                 {"wave": 2, "event": "done", "usage": {"five_hour": {"pct": 40.0, "resets_at": later}}},
                 {"wave": 3, "event": "launch", "jobs": ["c06", "c07"], "usage": {"five_hour": {"pct": 98.0, "resets_at": RESET}}},
                 {"wave": 3, "event": "done", "no_result": ["c07"],
                  "usage": {"five_hour": {"pct": 100.0, "resets_at": RESET}}}]
        (self.run / "waves.jsonl").write_text("".join(json.dumps(w) + "\n" for w in waves))
        # wave 1: 7 + 1 over 4 jobs. Wave 2 crossed a reset, so it is not measured. Wave 3 hit the limit, which cut
        # c07: 2 + 1 over the one job that finished. Pooled: (8 + 3) / (4 + 1)
        self.assertAlmostEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 2.2)
        self.assertEqual(usage.per_job_cost(self.run, "seven_day", 1.0), 1.0)

    def test_a_wave_the_limit_cut_before_a_reset_still_measures(self):
        waves = [{"wave": 1, "event": "launch", "jobs": ["c01", "c02", "c03", "c04"],
                  "usage": {"five_hour": {"pct": 70.0, "resets_at": RESET}}},
                 {"wave": 1, "event": "done", "no_result": ["c03", "c04"],  # marked done after the reset
                  "usage": {"five_hour": {"pct": 2.0, "resets_at": "2026-11-08T20:00:00Z"}}}]
        (self.run / "waves.jsonl").write_text("".join(json.dumps(w) + "\n" for w in waves))
        # it rose to 100% before the reset: (100 - 70 + 1) over the 2 jobs that finished
        self.assertAlmostEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 15.5)

    def test_a_fresh_window_always_fits_one_job(self):
        ids = collect_jobs(self.run, 3)
        waves = [{"wave": 1, "event": "launch", "jobs": ["c01", "c02"], "usage": {"five_hour": {"pct": 50.0, "resets_at": RESET}}},
                 {"wave": 1, "event": "done", "no_result": ["c02"], "usage": {"five_hour": {"pct": 100.0, "resets_at": RESET}}}]
        (self.run / "waves.jsonl").write_text("".join(json.dumps(w) + "\n" for w in waves))
        # measured (100 - 50 + 1) / 1 = 51% per job, capped at 95 / 3: one job and the planner step fit up to ~31%
        self.assertAlmostEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 95 / 3)
        for pct in (0, 0.5, 3, 30):  # right after a reset the conductor's own turn already reads above 0
            reading(self.run, five_hour=(pct, "2026-11-08T20:00:00Z"))
            dec = usage.fit(self.run, NOW)
            self.assertEqual(dec["action"], "launch", pct)
            self.assertIn(ids[0], dec["jobs"])
        reading(self.run, five_hour=(94, "2026-11-08T20:00:00Z"))
        self.assertEqual(usage.fit(self.run, NOW)["action"], "pause")

    def test_reset_times_a_few_seconds_apart_are_the_same_reset(self):
        launch = {"usage": {"five_hour": {"pct": 40.0, "resets_at": "2026-11-08T15:00:00.000Z"}}}
        done = {"usage": {"five_hour": {"pct": 47.0, "resets_at": "2026-11-08T15:00:30Z"}}}
        self.assertFalse(usage.cut_by_limit(launch, done))
        self.assertTrue(usage.cut_by_limit(launch, {"usage": {"five_hour": {"pct": 2.0, "resets_at": "2026-11-08T20:00:00Z"}}}))
        waves = [{"wave": 1, "event": "launch", "jobs": ["c01", "c02", "c03", "c04"], **launch}, {"wave": 1, "event": "done", **done}]
        (self.run / "waves.jsonl").write_text("".join(json.dumps(w) + "\n" for w in waves))
        self.assertAlmostEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 2.0)  # (7 + 1) / 4

    def test_with_usage_unknown_a_wave_where_an_agent_wrote_nothing_may_have_been_cut(self):
        known = {"five_hour": {"pct": 40.0, "resets_at": RESET}}
        self.assertTrue(usage.cut_by_limit({"usage": None}, {"usage": known, "no_result": ["c02"]}))
        self.assertTrue(usage.cut_by_limit({"usage": known}, {"usage": None, "no_result": ["c02"]}))
        self.assertFalse(usage.cut_by_limit({"usage": None}, {"usage": None, "no_result": []}))
        self.assertFalse(usage.cut_by_limit({"usage": known}, {"usage": known, "no_result": ["c02"]}))

    def test_a_wave_where_no_job_finished_is_not_measured(self):
        waves = [{"wave": 1, "event": "launch", "jobs": ["c01"], "usage": {"five_hour": {"pct": 40.0, "resets_at": RESET}}},
                 {"wave": 1, "event": "done", "no_result": ["c01"], "all_silent": True,
                  "usage": {"five_hour": {"pct": 60.0, "resets_at": RESET}}}]
        (self.run / "waves.jsonl").write_text("".join(json.dumps(w) + "\n" for w in waves))
        self.assertEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 1.0)

    def test_after_a_cut_wave_the_next_wave_tapers_to_what_finished(self):
        ids = collect_jobs(self.run, 10)

        def last_wave(**done):
            waves = [{"wave": 1, "event": "launch", "jobs": ids, "usage": None},
                     {"wave": 1, "event": "done", "usage": None, "no_result": [], "cut_jobs": [], **done}]
            (self.run / "waves.jsonl").write_text("".join(json.dumps(w) + "\n" for w in waves))

        last_wave(cut="reported", no_result=ids[2:])  # 2 of 10 finished; usage unknown
        dec = usage.fit(self.run, NOW)
        self.assertEqual((dec["jobs"], dec["trimmed"]), (ids[:2], 8))
        self.assertIn("tapered to 2", dec["reason"])
        last_wave(cut="reported", no_result=ids)  # none finished: one job still runs
        self.assertEqual(usage.fit(self.run, NOW)["jobs"], ids[:1])
        last_wave()  # not cut: no taper
        self.assertEqual(usage.fit(self.run, NOW)["jobs"], ids)
        reading(self.run, five_hour=(0, RESET))  # known readings taper too: the cut wave measured nothing
        last_wave(cut="reported", no_result=ids[2:])
        self.assertEqual(usage.fit(self.run, NOW)["jobs"], ids[:2])

    def test_a_window_past_its_reset_reads_zero(self):
        reading(self.run, five_hour=(97, "2026-11-08T11:00:00Z"))  # the mod's last reading predates that reset
        self.assertEqual(usage.read_usage(self.run, NOW), {"five_hour": {"pct": 0.0, "resets_at": None}})

    def test_a_torn_read_is_read_once_more(self):
        reading(self.run, five_hour=(50, RESET))
        good = (self.run.parent / ".usage.json").read_text()
        with mock.patch("pathlib.Path.read_text", side_effect=['{"ts": "2026', good]), \
                mock.patch.object(usage.time, "sleep") as nap:
            self.assertEqual(usage.read_usage(self.run, NOW)["five_hour"]["pct"], 50.0)
        nap.assert_called_once()

    def test_jobs_waiting_for_retry_after_pause_until_the_first_is_due(self):
        jobs.new_job(self.run, "collect", {"question": "q", "not_before": "2026-11-08T13:00:00Z"})
        dec = usage.fit(self.run, NOW)
        self.assertEqual((dec["action"], dec["wait_until"]), ("empty", "2026-11-08T13:00:00Z"))
        self.assertEqual(usage.pause(self.run)["resume_at"], "2026-11-08T13:00:00Z")

    def test_no_room_is_kept_for_a_gap_finder_after_collection_stopped(self):
        ids = [jobs.new_job(self.run, "verify", {"claims": [f"c01-00{i}"]}) for i in range(10)]
        reading(self.run, five_hour=(90, RESET))
        (self.run / "stop.json").write_text("{}")
        self.assertEqual(usage.fit(self.run, NOW)["jobs"], ids[:5])  # floor((95 - 90) / 1.0), no reserve

    def test_a_pause_keeps_the_step_to_resume_at(self):
        log_event(self.run, "wave", "wave 3 done", next_step="engine 3.5: verification waves")
        usage.pause(self.run, minutes=3)
        usage.pause(self.run, minutes=5)  # a second pause still points at the step, not at the first pause
        self.assertTrue(read_jsonl(self.run / "log.jsonl")[-1]["next"].endswith("; then engine 3.5: verification waves"))

    # final review (A I2): a result that lands outside its wave is validated, or its job could never launch again
    def test_fit_validates_a_result_that_landed_outside_its_wave(self):
        late, bad, other = collect_jobs(self.run, 3)
        (self.run / "evidence" / f"{late}.jsonl").write_text(json.dumps({"id": f"{late}-001", "state": "found",
                                                                         "snapshot": "sources/x.txt"}) + "\n")
        (self.run / "jobs" / f"{late}.result.json").write_text(json.dumps({"status": "complete"}))
        (self.run / "jobs" / f"{bad}.result.json").write_text(json.dumps({"status": "partial"}))
        dec = usage.fit(self.run, NOW)
        self.assertTrue(jobs.is_done(self.run, late))
        self.assertEqual(dec["jobs"], [bad, other])  # the rejected one runs again

    # final review (ledger Task 7 SHOULD FIX): a wave that crossed the WEEKLY reset is not measured for that window
    def test_the_weekly_window_is_never_measured_across_its_reset(self):
        def w(p5, r5, p7, r7):
            return {"five_hour": {"pct": p5, "resets_at": r5}, "seven_day": {"pct": p7, "resets_at": r7}}
        waves = [{"wave": 1, "event": "launch", "jobs": ["c01", "c02"],
                  "usage": w(97, "2026-11-08T12:00:00Z", 20, "2026-11-08T12:30:00Z")},
                 {"wave": 1, "event": "done", "no_result": ["c01"],
                  "usage": w(5, "2026-11-08T17:00:00Z", 2, "2026-11-15T12:30:00Z")}]
        (self.run / "waves.jsonl").write_text("".join(json.dumps(x) + "\n" for x in waves))
        self.assertEqual(usage.per_job_cost(self.run, "seven_day", 1.0), 1.0)  # else 81% a job: a pause of up to 7 days
        self.assertAlmostEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 4.0)  # (100 - 97 + 1) / 1

    def test_nothing_launchable_is_empty(self):
        self.assertEqual(usage.fit(self.run, NOW)["action"], "empty")

    def test_manual_pause(self):
        rec = usage.pause(self.run, minutes=3)
        self.assertTrue(rec["paused"])
        self.assertIn("manual pause", rec["reason"])

    # B F11: "pause after this wave" was never written to disk; a compaction would have lost it
    def test_an_owner_pause_holds_every_wave_until_the_owner_resumes(self):
        ids = collect_jobs(self.run, 2)
        log_event(self.run, "wave", "wave 3 done", next_step="engine 2.5: after wave 3")
        rec = usage.pause(self.run, owner=True)
        self.assertEqual((rec["paused"], rec["owner"], rec["resume_at"], rec["inflight"]), (True, True, None, None))
        dec = usage.fit(self.run, NOW)
        self.assertEqual((dec["action"], dec.get("owner"), dec["jobs"], dec.get("resume_at")), ("pause", True, [], None))
        with mock.patch.dict(os.environ, {"BIZR_OWNER": "A"}):
            jobs.lock(self.run)  # a wave boundary never clears it
        self.assertTrue(common.owner_paused(self.run))
        self.assertTrue(read_jsonl(self.run / "log.jsonl")[-1]["next"].endswith("; then engine 2.5: after wave 3"))
        self.assertTrue(usage.resume(self.run)["resumed"])
        self.assertFalse(common.owner_paused(self.run))
        self.assertEqual(usage.fit(self.run, NOW)["jobs"], ids)

    def test_show_says_when_the_weekly_window_is_not_reported(self):  # C criterion 14
        reading(self.run, when=datetime.now(timezone.utc), five_hour=(40, "2999-01-01T00:00:00.000Z"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            usage.main(["show", str(self.run)])
        self.assertEqual(json.loads(out.getvalue())["weekly"], "not reported")

if __name__ == "__main__":
    unittest.main()
