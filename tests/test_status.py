import json
import os
import sys
import tempfile
import unittest
import io
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
import jobs
import ledger_add
import status
import stoprule
import usage
from common import read_jsonl


class StatusTest(unittest.TestCase):
    def test_render_from_disk(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "2026-11-08-x"
            for sub in ("jobs", "evidence", "verification"):
                (run / sub).mkdir(parents=True)
            jobs.new_job(run, "collect", {"question": "q"})
            (run / "verification" / "merge-summary.json").write_text(json.dumps(
                {"rows": 5, "found": 4, "quote_ok": 4, "rejects": 0, "items_met": 1, "items_total": 2,
                 "mandatory_unmet": ["K02", "K05"]}))
            status.log(run, "wave", "launched c01", next_step="validate c01")
            text = status.render(run).read_text()
            self.assertIn("pending 1", text)
            self.assertIn("checklist items met 1/2", text)
            self.assertIn("mandatory items not yet met: K05", text)
            self.assertIn("grade: not graded yet", text)
            self.assertIn("validate c01", text)

    def test_grade_line_and_mandatory_exclude_k01_k02(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "2026-11-08-x"
            for sub in ("jobs", "evidence", "verification"):
                (run / sub).mkdir(parents=True)
            v = run / "verification"
            (v / "merge-summary.json").write_text(json.dumps(
                {"rows": 5, "found": 4, "quote_ok": 4, "rejects": 0, "items_met": 2, "items_total": 3,
                 "mandatory_unmet": ["K01", "K02", "K05"]}))
            (v / "g01.grade.json").write_text(json.dumps({"pass": False, "failures": [{}, {}]}))
            (v / "g02.grade.json").write_text(json.dumps({"pass": True, "failures": []}))
            text = status.render(run).read_text()
            self.assertIn("mandatory items not yet met: K05", text)
            self.assertNotIn("K01", text)
            self.assertIn("grade: pass (g02), failures 0", text)

    def test_malformed_grade_and_partial_summary_do_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "2026-11-08-x"
            for sub in ("jobs", "evidence", "verification"):
                (run / sub).mkdir(parents=True)
            (run / "verification" / "merge-summary.json").write_text(json.dumps({"rows": 3}))
            (run / "verification" / "g01.grade.json").write_text("{not json")
            text = status.render(run).read_text()
            self.assertIn("unreadable grade file g01.grade.json", text)
            self.assertIn("- rows 3 · found 0", text)


def engine_run(d):
    run = Path(d) / "research" / "2026-11-08-x"
    for sub in ("jobs", "evidence", "verification", "sources"):
        (run / sub).mkdir(parents=True)
    return run


def fit(run, ids):
    (run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": ids, "trimmed": 0, "held": []}))


def agent_done(run, jid, **extra):
    row = {"id": f"{jid}-001", "state": "found", "snapshot": "sources/x.txt"}
    (run / "evidence" / f"{jid}.jsonl").write_text(json.dumps(row) + "\n")
    (run / "jobs" / f"{jid}.result.json").write_text(json.dumps({"status": "complete", **extra}))


class WaveRecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = engine_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_mark_launch_records_the_wave_before_launch_and_returns_the_args(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        r = jobs.new_job(self.run, "redteam", {"model": "sonnet"})
        fit(self.run, [c, r])
        args = status.mark_launch(self.run, typed=["researcher"])
        self.assertEqual((args["wave"], args["typed"], args["run"]), (1, ["researcher"], str(self.run.resolve())))
        self.assertEqual(args["jobs"], [{"id": c}, {"id": r, "model": "sonnet"}])
        self.assertEqual(args["skill"], str(common.SKILL_DIR))
        self.assertIn("wave 1 IN FLIGHT", (self.run / "STATUS.md").read_text())
        self.assertIn("wave 1 in flight: when it ends (or on resume), run status.py mark-done",
                      read_jsonl(self.run / "log.jsonl")[-1]["next"])
        with self.assertRaises(SystemExit):
            status.mark_launch(self.run)  # the wave is still in flight

    def test_mark_done_validates_and_is_idempotent(self):
        a, b = (jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(2))
        fit(self.run, [a, b])
        status.mark_launch(self.run)
        agent_done(self.run, a)
        out = status.mark_done(self.run)
        self.assertEqual((out["validated"], out["no_result"]), ({a: "done"}, [b]))
        self.assertEqual(status.mark_done(self.run)["wave"], None)
        self.assertEqual(jobs.pending(self.run), [b])

    def test_a_job_without_result_in_three_waves_is_closed_as_blocked(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        for _ in range(3):  # each wave ran (another agent in it wrote a result), and usage is known and low
            d = jobs.new_job(self.run, "collect", {"question": "q"})
            fit(self.run, [c, d])
            with mock.patch.object(status, "read_usage", return_value={"five_hour": {"pct": 10.0, "resets_at": "2026-11-08T15:00:00Z"}}):
                status.mark_launch(self.run)
                agent_done(self.run, d)
                out = status.mark_done(self.run)
        self.assertEqual(out["given_up"], [c])
        self.assertTrue(jobs.is_done(self.run, c))
        self.assertEqual(json.loads((self.run / "jobs" / f"{c}.result.json").read_text()),
                         {"status": "blocked", "routes": ["agent wrote no result in 3 waves"]})

    def test_waves_where_no_agent_ran_count_only_toward_six(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        for i in range(6):  # usage unknown: the workflow never started, or a limit killed the whole wave
            fit(self.run, [c])
            status.mark_launch(self.run)
            out = status.mark_done(self.run)
            self.assertEqual(out["given_up"], [c] if i == 5 else [])
            self.assertIn("all agents were silent: check the launch", out["warning"])
            self.assertIn("check the launch", read_jsonl(self.run / "log.jsonl")[-1]["detail"])
        self.assertEqual(json.loads((self.run / "jobs" / f"{c}.result.json").read_text())["routes"],
                         ["agent produced nothing in 6 waves"])
        self.assertTrue(read_jsonl(self.run / "waves.jsonl")[-1]["all_silent"])
        self.assertEqual(stoprule.collect_waves(self.run), [])  # nor toward collection

    def test_a_wave_whose_agent_left_evidence_ran(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        for _ in range(3):
            fit(self.run, [c])
            with mock.patch.object(status, "read_usage", return_value={"five_hour": {"pct": 10.0, "resets_at": "2026-11-08T15:00:00Z"}}):
                status.mark_launch(self.run)
                (self.run / "evidence" / f"{c}.jsonl").write_text('{"id": "x"}\n')  # rows, but no result file
                out = status.mark_done(self.run)
        self.assertEqual(out["given_up"], [c])

    def test_a_cut_wave_of_several_jobs_charges_none_of_them(self):
        a, b = (jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(2))
        for _ in range(6):  # usage unknown: a limit may have killed b's agent and stopped a's mid-job
            fit(self.run, [a, b])
            status.mark_launch(self.run)
            (self.run / "jobs" / f"{a}.result.json").write_text('{"status": "partial"}')
            self.assertEqual(status.mark_done(self.run)["given_up"], [])  # they shared the window
        self.assertFalse((self.run / "jobs" / f"{a}.attempts").exists())
        with mock.patch.object(usage, "host_warnings", return_value=[]):
            self.assertEqual(usage.fit(self.run)["jobs"], [a])  # the taper runs one job alone next

    def test_a_job_that_never_started_beside_finished_jobs_is_never_closed(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        for _ in range(6):  # each wave hit the limit after another job finished; c's agent never started
            d = jobs.new_job(self.run, "collect", {"question": "q"})
            fit(self.run, [c, d])
            status.mark_launch(self.run)
            agent_done(self.run, d)
            self.assertEqual(status.mark_done(self.run, cut_reported=True)["given_up"], [])
        self.assertIn(c, jobs.pending(self.run))

    def test_with_the_taper_every_job_at_the_end_of_a_cut_fan_out_runs(self):
        ids = [jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(12)]
        with mock.patch.object(usage, "host_warnings", return_value=[]):
            for _ in range(40):  # usage unknown; a window holds one finished job and one cut mid-job
                if usage.fit(self.run)["action"] != "launch":
                    break
                wave = status.mark_launch(self.run)["jobs"]
                agent_done(self.run, wave[0]["id"])
                if len(wave) > 1:
                    (self.run / "jobs" / f"{wave[1]['id']}.result.json").write_text('{"status": "partial"}')
                self.assertEqual(status.mark_done(self.run, cut_reported=len(wave) > 1)["given_up"], [])
        self.assertTrue(all(jobs.is_done(self.run, j) for j in ids))
        self.assertTrue(all(json.loads((self.run / "jobs" / f"{j}.result.json").read_text())["status"] == "complete"
                            for j in ids))

    def test_a_wave_the_conductor_reports_cut_costs_nothing(self):
        a, b = (jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(2))
        for _ in range(3):
            fit(self.run, [a, b])
            status.mark_launch(self.run)
            (self.run / "jobs" / f"{a}.result.json").write_text('{"status": "partial"}')  # a was stopped mid-job
            with redirect_stdout(io.StringIO()):
                status.main(["mark-done", str(self.run), "--cut"])  # b wrote nothing
        self.assertEqual(read_jsonl(self.run / "waves.jsonl")[-1]["cut"], "reported")
        self.assertFalse((self.run / "jobs" / f"{a}.attempts").exists())
        self.assertEqual(jobs.pending(self.run), [a, b])
        self.assertEqual(stoprule.collect_waves(self.run), [])

    def test_a_job_cut_mid_job_every_wave_still_ends(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        for i in range(6):
            fit(self.run, [c])
            status.mark_launch(self.run)
            (self.run / "jobs" / f"{c}.result.json").write_text('{"status": "partial"}')
            self.assertEqual(status.mark_done(self.run, cut_reported=True)["given_up"], [c] if i == 5 else [])

    def test_waves_that_hit_a_usage_limit_do_not_count(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        full = {"five_hour": {"pct": 100.0, "resets_at": "2026-11-08T15:00:00Z"}}
        with mock.patch.object(status, "read_usage", return_value=full):
            for _ in range(3):
                fit(self.run, [c])
                status.mark_launch(self.run)
                self.assertEqual(status.mark_done(self.run)["given_up"], [])

    def test_throttled_lookups_are_retried_once_after_retry_after(self):
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=[{"what": "pest control PR", "tool": "firecrawl", "retry_after": 120}])
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        out = status.mark_done(self.run, now=now)
        self.assertEqual(out["retries"], ["c02"])
        spec = json.loads((self.run / "jobs" / "c02.json").read_text())
        self.assertEqual((spec["retry_of"], spec["items"], spec["not_before"]), (c, ["K03"], "2026-11-08T12:02:00Z"))
        self.assertEqual(status.requeue_throttled(self.run, [c], now), [])

    def test_only_a_named_model_reaches_the_workflow(self):
        a = jobs.new_job(self.run, "analyze", {"xlsx": True, "model": True})
        fit(self.run, [a])
        self.assertEqual(status.mark_launch(self.run)["jobs"], [{"id": a}])

    def test_a_wave_cut_by_the_limit_does_not_count_after_the_reset_either(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        before = {"five_hour": {"pct": 70.0, "resets_at": "2026-11-08T15:00:00Z"}}
        after = {"five_hour": {"pct": 2.0, "resets_at": "2026-11-08T20:00:00Z"}}  # mark-done ran after the reset
        for _ in range(3):
            fit(self.run, [c])
            with mock.patch.object(status, "read_usage", return_value=before):
                status.mark_launch(self.run)
            with mock.patch.object(status, "read_usage", return_value=after):
                self.assertEqual(status.mark_done(self.run)["given_up"], [])

    def test_a_bad_result_in_a_wave_cut_by_the_limit_costs_no_attempt(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        full = {"five_hour": {"pct": 100.0, "resets_at": "2026-11-08T15:00:00Z"}}
        with mock.patch.object(status, "read_usage", return_value=full):
            for _ in range(3):
                fit(self.run, [c])
                status.mark_launch(self.run)
                (self.run / "jobs" / f"{c}.result.json").write_text('{"status": "partial"}')  # cut mid-job
                status.mark_done(self.run)
        self.assertFalse(jobs.is_failed(self.run, c))
        self.assertEqual(jobs.launchable(self.run)["launch"], [c])

    def test_jobs_cut_mid_job_are_not_measured_as_finished(self):
        ids = [jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(4)]
        fit(self.run, ids)
        with mock.patch.object(status, "read_usage", return_value={"five_hour": {"pct": 90.0, "resets_at": "2026-11-08T15:00:00Z"}}):
            status.mark_launch(self.run)
        agent_done(self.run, ids[0])
        for j in ids[1:]:
            (self.run / "jobs" / f"{j}.result.json").write_text('{"status": "partial"}')  # stopped mid-job
        with mock.patch.object(status, "read_usage", return_value={"five_hour": {"pct": 100.0, "resets_at": "2026-11-08T15:00:00Z"}}):
            status.mark_done(self.run)
        self.assertEqual(read_jsonl(self.run / "waves.jsonl")[-1]["cut_jobs"], ids[1:])
        self.assertAlmostEqual(usage.per_job_cost(self.run, "five_hour", 1.0), 11.0)  # (100 - 90 + 1) over 1 job, not 4

    def test_only_silent_waves_count_toward_blocked(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        for _ in range(2):  # two rejected results: attempts, not silent waves
            fit(self.run, [c])
            status.mark_launch(self.run)
            (self.run / "jobs" / f"{c}.result.json").write_text('{"status": "partial"}')
            status.mark_done(self.run)
        fit(self.run, [c])
        status.mark_launch(self.run)
        self.assertEqual(status.mark_done(self.run)["given_up"], [])

    def test_a_crash_before_the_done_record_loses_no_retry(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=[{"what": "x", "tool": "fetch", "retry_after": 60}])
        with mock.patch.object(status, "append_jsonl", side_effect=OSError("disk full")), self.assertRaises(OSError):
            status.mark_done(self.run)
        self.assertEqual(jobs.all_ids(self.run), [c, "c02"])  # the retry was made before the done record
        self.assertEqual(status.mark_done(self.run)["retries"], [])  # and a re-run makes no second one
        self.assertEqual(jobs.all_ids(self.run), [c, "c02"])

    def test_lookups_throttled_again_after_their_retry_become_gap_rows(self):
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        thr = [{"what": "pest control PR", "tool": "firecrawl", "retry_after": 120},
               {"what": "https://example.gov/permits", "tool": "fetch", "retry_after": None}]
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=thr)
        r = status.mark_done(self.run, now=now)["retries"][0]
        fit(self.run, [r])
        status.mark_launch(self.run)
        agent_done(self.run, r, throttled=thr)  # throttled again
        self.assertEqual(status.mark_done(self.run, now=now)["retries"], [])
        status.requeue_throttled(self.run, [r], now)  # idempotent: no second gap row
        gaps = [g for g in read_jsonl(self.run / "evidence" / f"{r}.jsonl") if g.get("state") == "blocked"]
        self.assertEqual([(g["id"], g["searches"], g.get("url")) for g in gaps],
                         [(f"{r}-002", ["pest control PR"], None), (f"{r}-003", ["https://example.gov/permits"],
                                                                     "https://example.gov/permits")])
        self.assertEqual([ledger_add.problems(g, self.run) for g in gaps], [[], []])
        self.assertEqual(ledger_add.problems({**gaps[1], "type": "CLAIM"}, self.run), [])  # blocked rules on their own
        self.assertTrue(any("not retried again" in e["detail"] for e in read_jsonl(self.run / "log.jsonl")))

    def test_a_retry_throttled_again_on_a_job_that_serves_items_gets_gap_rows_with_its_item(self):
        # Runs 2026-11-09 and 2026-11-10: mark-done crashed with "a blocked row needs item: one of K03"
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03", "K04"]})
        thr = [{"what": "https://example.gov/contract.pdf", "tool": "fetch", "retry_after": None}]
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=thr)
        r = status.mark_done(self.run, now=now)["retries"][0]
        fit(self.run, [r])
        status.mark_launch(self.run)
        agent_done(self.run, r, throttled=thr)  # throttled again
        status.mark_done(self.run, now=now)
        gaps = [g for g in read_jsonl(self.run / "evidence" / f"{r}.jsonl") if g.get("state") == "blocked"]
        self.assertEqual([g.get("item") for g in gaps], ["K03"])

    def test_a_throttled_url_plus_prose_never_crashes_mark_done(self):
        # Run 2026-11-25 (trial q4): `what` was a URL plus prose, passed whole as url; ledger_add refused it and
        # mark-done aborted mid-wave
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        incident = ("https://api.bls.gov/publicAPI/v2/timeseries/data/OEUN000000000000043405101 and ...04 "
                    "(OEWS CSR employment, mean annual wage)")
        thr = [{"what": incident, "tool": "fetch"}, {"what": "  https://example.gov/a  ", "tool": "fetch"},
               {"what": "(https://x and y)", "tool": "fetch"}]
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=thr)
        r = status.mark_done(self.run, now=now)["retries"][0]
        fit(self.run, [r])
        status.mark_launch(self.run)
        agent_done(self.run, r, throttled=thr)  # throttled again
        status.mark_done(self.run, now=now)
        self.assertEqual(status.throttled_again(self.run, r, thr), [])  # a re-run writes no duplicate
        gaps = [g for g in read_jsonl(self.run / "evidence" / f"{r}.jsonl") if g.get("state") == "blocked"]
        self.assertEqual([(g.get("url"), g["searches"]) for g in gaps], [
            ("https://api.bls.gov/publicAPI/v2/timeseries/data/OEUN000000000000043405101", [incident]),
            ("https://example.gov/a", ["  https://example.gov/a  "]),
            (None, ["(https://x and y)"])])
        self.assertEqual([ledger_add.problems(g, self.run) for g in gaps], [[], [], []])

    def test_a_refused_gap_row_is_logged_and_mark_done_goes_on(self):
        # release review M10: any other ledger_add refusal must not abort mark-done mid-wave either
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        thr = [{"what": "pest control PR", "tool": "fetch"}]
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K3"]})  # not a valid checklist ID
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=thr)
        r = status.mark_done(self.run, now=now)["retries"][0]
        fit(self.run, [r])
        status.mark_launch(self.run)
        agent_done(self.run, r, throttled=thr)
        status.mark_done(self.run, now=now)  # no raise
        self.assertIsNone(status.inflight(status.waves(self.run)))  # the wave closed
        self.assertEqual([g for g in read_jsonl(self.run / "evidence" / f"{r}.jsonl") if g.get("state") == "blocked"], [])
        self.assertTrue(any("gap row refused" in e["detail"] and "pest control PR" in e["detail"]
                            for e in read_jsonl(self.run / "log.jsonl")))

    def test_the_writers_launch_refreshes_its_stats_snapshot(self):
        # release review M1: a write job created while verify jobs were pending kept counts from before their verdicts
        ms = self.run / "verification" / "merge-summary.json"
        ms.write_text(json.dumps({"rows": 10, "verification": {"contradicted": 0}}))
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md"})
        snap = self.run / "verification" / f"stats-at-write-{w}.json"
        self.assertEqual(json.loads(snap.read_text())["verified_contradicted"], 0)
        ms.write_text(json.dumps({"rows": 10, "verification": {"contradicted": 3}}))  # verdicts before the launch
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        fit(self.run, [c])
        status.mark_launch(self.run)  # another job's launch leaves the snapshot alone
        self.assertEqual(json.loads(snap.read_text())["verified_contradicted"], 0)
        agent_done(self.run, c)
        status.mark_done(self.run)
        fit(self.run, [w])
        status.mark_launch(self.run)
        self.assertEqual(json.loads(snap.read_text())["verified_contradicted"], 3)  # what the writer now sees

    def test_agent_written_retry_after_is_bounded(self):
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        ids = [jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(2)]
        for j, wait in zip(ids, ("inf", 1e20)):
            agent_done(self.run, j, throttled=[{"what": "x", "tool": "fetch", "retry_after": wait}])
        made = status.requeue_throttled(self.run, ids, now)
        self.assertEqual([json.loads((self.run / "jobs" / f"{m}.json").read_text())["not_before"] for m in made],
                         ["2026-11-08T12:01:00Z", "2026-11-08T18:00:00Z"])

    def test_a_stale_fit_never_relaunches_finished_jobs(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c)
        status.mark_done(self.run)
        with self.assertRaises(SystemExit):
            status.mark_launch(self.run)  # fit.json still names c, which is done

    def test_a_template_never_changes_while_its_jobs_are_in_flight(self):
        jobs.set_template(self.run, "t", {"type": "collect", "instructions": "v1"})
        c = jobs.new_job(self.run, "collect", {"template": "t"})
        fit(self.run, [c])
        status.mark_launch(self.run)
        with self.assertRaises(ValueError):
            jobs.set_template(self.run, "t", {"type": "collect", "instructions": "v2"})
        status.mark_done(self.run)
        self.assertEqual(jobs.set_template(self.run, "t", {"type": "collect", "instructions": "v2"})["version"], 2)

    # final review (A I3, C I5): agent-written fields never leave a wave that cannot close or launch
    def test_a_throttled_field_that_is_not_a_list_never_blocks_mark_done(self):
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=5)
        out = status.mark_done(self.run)
        self.assertEqual((out["validated"], out["retries"]), ({c: "done"}, []))
        self.assertIsNone(status.inflight(status.waves(self.run)))

    def test_a_grade_with_non_list_failures_never_blocks_mark_launch(self):
        (self.run / "verification" / "g01.grade.json").write_text(json.dumps({"pass": False, "failures": 3}))
        self.assertEqual(status.grade_line(self.run), "fail (g01), failures ?")
        c = jobs.new_job(self.run, "collect", {"question": "fix"})
        fit(self.run, [c])
        with mock.patch.object(status, "render", side_effect=TypeError("any STATUS bug")):
            self.assertEqual(status.mark_launch(self.run)["jobs"], [{"id": c}])  # STATUS is cosmetic: the args still come
            agent_done(self.run, c)
            self.assertEqual(status.mark_done(self.run)["validated"], {c: "done"})

    # final review (A I5, C I6)
    def test_the_retry_of_a_throttled_template_job_keeps_its_items_langs_geo_and_subject(self):
        jobs.set_template(self.run, "muni", {"type": "collect", "instructions": "permits", "items": ["K03"],
                                             "langs": ["es"], "geo": "PR"})
        c = jobs.new_job(self.run, "collect", {"template": "muni", "key": "muni:ponce", "subject": "Ponce"})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, throttled=[{"what": "https://ponce.pr.gov/permisos", "tool": "fetch", "retry_after": 30}])
        spec = jobs._spec(self.run, status.mark_done(self.run)["retries"][0])
        self.assertEqual((spec["items"], spec["langs"], spec["geo"], spec["retry_of"]), (["K03"], ["es"], "PR", c))
        self.assertIn("Ponce", spec["question"])

    def test_a_result_older_than_its_spec_counts_as_no_result(self):
        c, d = (jobs.new_job(self.run, "collect", {"question": "q"}) for _ in range(2))
        fit(self.run, [c, d])
        status.mark_launch(self.run)
        agent_done(self.run, d)
        (self.run / "jobs" / f"{c}.result.json").write_text("{}")
        os.utime(self.run / "jobs" / f"{c}.result.json", (1, 1))  # written for an older spec (a send-back)
        self.assertEqual(status.mark_done(self.run)["no_result"], [c])
        self.assertFalse((self.run / "fit.json").exists())  # a closed wave's fit is spent: fit again before a launch

    def test_a_paused_run_says_so_in_status(self):
        common.set_active(self.run, paused=True, resume_at="2026-11-08T15:05:00Z", reason="five_hour at 95%")
        self.assertIn("PAUSED until 2026-11-08T15:05:00Z", status.render(self.run).read_text())

    def test_a_job_over_its_budget_is_logged_never_rejected(self):  # B M1: c04 fetched 26 of 16, silently
        c = jobs.new_job(self.run, "collect", {"question": "q", "budget": {"searches": 12, "fetches": 16}})
        fit(self.run, [c])
        status.mark_launch(self.run)
        agent_done(self.run, c, counts={"searches": 15, "fetched": 26, "firecrawl_searches": 3})
        self.assertEqual(status.mark_done(self.run)["validated"], {c: "done"})
        self.assertIn(f"{c}: searches 15 of 12, fetched 26 of 16", (self.run / "log.jsonl").read_text())

    def test_status_shows_firecrawl_spend_against_the_plans_budget(self):  # B M1: ~560 of 600 credits, unreported
        (self.run / "PLAN.md").write_text("**Tier:** Deep · **Firecrawl credit budget:** 600\n")
        for j, s, p in (("c01", 100, 150), ("v01", 71, 66)):
            (self.run / "jobs" / f"{j}.result.json").write_text(json.dumps(
                {"status": "complete", "counts": {"firecrawl_searches": s, "firecrawl_scrapes": p}}))
        text = status.render(self.run).read_text()
        self.assertIn("Firecrawl: at least 558 credits so far of the plan's 600 (171 searches, 216 scrapes", text)
        self.assertNotIn("WARNING: Firecrawl", text)
        (self.run / "jobs" / "c02.result.json").write_text(json.dumps({"counts": {"firecrawl_searches": 30}}))
        self.assertIn("WARNING: Firecrawl", status.render(self.run).read_text())

    def test_the_lessons_data_names_what_worked_and_what_refused_per_site(self):  # B F9
        src = self.run / "sources"
        (src / "index.jsonl").write_text(json.dumps({"url": "https://www.bls.gov/x", "rung": "jina"}) + "\n")
        (src / "fetch-log.jsonl").write_text(
            json.dumps({"url": "https://www.bls.gov/x", "ok": True, "tried": [{"rung": "curl", "status": 403}]}) + "\n"
            + json.dumps({"url": "https://crim.pr.gov/a", "ok": False,
                          "tried": [{"rung": "curl", "status": 403}, {"rung": "jina", "status": 429}]}) + "\n")
        (self.run / "ledger.csv").write_text("id,state,url,routes\nc22-071,blocked,https://crim.pr.gov/a,curl 403;jina 429\n")
        out = status.lessons(self.run)
        self.assertEqual(out["worked"], {"www.bls.gov": {"jina": 1}})
        self.assertEqual(list(out["refused"]), ["crim.pr.gov", "www.bls.gov"])  # the site that refused most comes first
        self.assertEqual(out["refused"]["crim.pr.gov"], {"curl 403": 1, "jina 429": 1})
        self.assertEqual(out["blocked"], {"crim.pr.gov": [{"id": "c22-071", "routes": "curl 403;jina 429"}]})

    def test_an_owner_pause_says_when_it_is_safe_to_close(self):  # B F11: the owner asked twice whether it had paused
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        fit(self.run, [c])
        status.mark_launch(self.run)
        usage.pause(self.run, owner=True)
        self.assertIn("PAUSED BY THE OWNER. Wave 1 is still in flight: keep this session open",
                      status.render(self.run).read_text())
        status.mark_done(self.run)
        self.assertIn("PAUSED BY THE OWNER. Safe to close this session.", status.render(self.run).read_text())

    def test_status_says_when_the_weekly_window_is_not_reported(self):  # C criterion 14
        (self.run.parent / ".usage.json").write_text(json.dumps({"ts": "2026-11-08T12:00:00Z", "five_hour": {"percentUsed": 40}}))
        self.assertIn("weekly (seven_day): not reported", status.render(self.run).read_text())

if __name__ == "__main__":
    unittest.main()
