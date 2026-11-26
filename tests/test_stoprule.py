import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs
import stoprule
from common import append_jsonl, log_event


def make_run(d, cap=None):
    run = Path(d) / "research" / "2026-11-08-x"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "drafts"):
        (run / sub).mkdir(parents=True)
    (run / "plan.json").write_text(json.dumps({"tier": "deep", "wave_cap": cap}))
    return run


def coverage(run, *items):
    """items: (item, met, n_origins). K01/K02 are deliverable items and never count."""
    cov = [{"item": "K01", "mandatory": True, "met": False, "origins": [], "rows": [], "contradicted": []}]
    cov += [{"item": i, "mandatory": True, "met": met, "text": f"text {i}", "origins": [f"o{k}" for k in range(n)],
             "best_reliability": "C", "rows": [f"c01-00{k}" for k in range(n)], "contradicted": []}
            for i, met, n in items]
    (run / "coverage.json").write_text(json.dumps(cov))


def wave(run, n, ids=("c01",), trimmed=0, held=0, usage=None, no_result=()):
    append_jsonl(run / "waves.jsonl", {"wave": n, "event": "launch", "jobs": list(ids), "trimmed": trimmed, "held": held})
    append_jsonl(run / "waves.jsonl", {"wave": n, "event": "done", "ts": "2026-11-08T10:00:00Z", "usage": usage,
                                       "no_result": list(no_result)})


def gapfinder(run, unmet, admit=True):
    """A gap-finder that finished with no proposals; by default the conductor has admitted them (none)."""
    (run / "verification" / "merge-summary.json").write_text(json.dumps({"mandatory_unmet": unmet}))
    f = jobs.new_job(run, "gapfind", {})
    (run / "analysis" / f"{f}.proposals.json").write_text('{"proposals": []}')
    (run / "drafts" / "outline.md").write_text("x")
    (run / "jobs" / f"{f}.result.json").write_text(json.dumps(
        {"status": "complete", "outputs": [f"analysis/{f}.proposals.json", "drafts/outline.md"]}))
    assert jobs.validate(run, f)[0]
    if admit:
        jobs.admit(run, f, "all")
    return f


class PriorJobStopRuleTest(unittest.TestCase):  # review: a deep carry's prior job that reads as pending
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name, cap=1)
        jobs.new_job(self.run, "collect", {"items": ["K03"]})  # c01: the prior job, never done here
        (self.run / "local").mkdir()
        (self.run / "local" / "prior-ids.json").write_text(json.dumps({"source": "old", "rows": [], "jobs": ["c01"]}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_evaluate_neither_raises_nor_fails_a_pending_prior_job(self):
        coverage(self.run, ("K03", False, 0))
        wave(self.run, 1, ids=("c02",))
        gapfinder(self.run, ["K03"])
        gapfinder(self.run, ["K03"])
        self.assertIn("c01", jobs.pending(self.run))
        out = stoprule.evaluate(self.run)
        self.assertEqual((out["fired"], out["skipped"]), ("c", []))
        self.assertFalse(jobs.is_failed(self.run, "c01"))
        self.assertFalse((self.run / "jobs" / "c01.failed").exists())


class StopRuleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sufficient_needs_an_admitted_gap_finder_on_the_met_state_and_no_waiting_job(self):
        coverage(self.run, ("K03", True, 2))
        wave(self.run, 1)
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        f = gapfinder(self.run, ["K01", "K02"], admit=False)
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])  # its proposals were not acted on yet
        jobs.admit(self.run, f, "all")
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])  # a collect job still waits
        jobs.fail(self.run, c, "test")
        out = stoprule.evaluate(self.run)
        self.assertEqual(out["rule"], "a")
        self.assertEqual(stoprule.evaluate(self.run), json.loads((self.run / "stop.json").read_text()))
        self.assertIn('"event": "stop"', (self.run / "log.jsonl").read_text())

    def test_saturated_after_two_flat_waves_skips_what_still_waits(self):
        coverage(self.run, ("K03", False, 1))
        gapfinder(self.run, ["K03"])  # (b) needs one gap-finder round first (A M10)
        later = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        est = jobs.new_job(self.run, "estimate", {"question": "q", "items": ["K03"]})  # admit creates these too
        (self.run / "jobs" / f"{later}.result.json").write_text(json.dumps({"searches": ["pr pest"]}))
        for n in (1, 2, 3):
            wave(self.run, n)
            out = stoprule.evaluate(self.run)
        self.assertEqual(out["rule"], "b")
        self.assertEqual(out["skipped"], [later, est])
        self.assertTrue(jobs.is_failed(self.run, later) and jobs.is_failed(self.run, est))
        self.assertEqual(out["gaps"][0]["item"], "K03")
        self.assertEqual(out["gaps"][0]["origins"], ["o0"])

    # changed after final review (A M10, owner priority quality-first): no saturation before a gap-finder round
    def test_flat_waves_saturate_only_after_a_gap_finder_round(self):
        coverage(self.run, ("K03", False, 1))
        waiting = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        for n in (1, 2, 3, 4):
            wave(self.run, n)
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])  # no gap-finder has targeted the holes yet
        f = jobs.new_job(self.run, "gapfind", {})
        jobs.fail(self.run, f, "failed after 3 attempts")  # a spent round counts as a round
        out = stoprule.evaluate(self.run)
        self.assertEqual((out["rule"], out["skipped"]), ("b", [waiting]))

    # re-review (A, p10): flat waves from before the latest admitted round never skip the jobs that round created
    def test_saturation_waits_for_a_collection_wave_after_the_latest_admitted_round(self):
        coverage(self.run, ("K04", False, 1))
        (self.run / "checklist.json").write_text(json.dumps([{"id": "K04", "mandatory": True, "text": "pricing"}]))
        for n in (1, 2, 3):
            wave(self.run, n)
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        f = gapfinder(self.run, ["K04"], admit=False)
        (self.run / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": [
            {"type": "collect", "key": "k04:registry", "serves": "K04", "question": "try the registry"}]}))
        wave(self.run, 4, ids=(f,))
        new, = jobs.admit(self.run, f, "all")["created"]
        out = stoprule.evaluate(self.run)
        self.assertEqual((out["fired"], jobs.is_failed(self.run, new)), (None, False))  # the round's job runs first
        (self.run / "jobs" / f"{new}.result.json").write_text(json.dumps({"status": "not_found", "searches": ["registry"]}))
        self.assertEqual(jobs.validate(self.run, new), (True, "done"))
        wave(self.run, 5, ids=(new,))  # it ran and moved nothing: now collection is saturated
        out = stoprule.evaluate(self.run)
        self.assertEqual((out["rule"], out["skipped"]), ("b", []))

    def test_progress_and_usage_trimmed_or_pilot_waves_do_not_saturate(self):
        jobs.new_job(self.run, "collect", {"question": "q"})  # waiting, so (b) "nothing left" cannot fire
        coverage(self.run, ("K03", False, 1))
        wave(self.run, 1)
        stoprule.evaluate(self.run)
        coverage(self.run, ("K03", False, 2))  # moved: one more origin
        wave(self.run, 2)
        stoprule.evaluate(self.run)
        wave(self.run, 3)
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        wave(self.run, 4, trimmed=3)
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        wave(self.run, 5, held=4)
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])

    def test_an_item_reaching_its_bar_is_progress(self):
        jobs.new_job(self.run, "collect", {"question": "q"})
        coverage(self.run, ("K03", False, 2))
        wave(self.run, 1)
        stoprule.evaluate(self.run)
        coverage(self.run, ("K03", True, 2))  # met now, with the same origins and reliability
        for n in (2, 3):
            wave(self.run, n)
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])

    def test_waves_cut_by_a_usage_limit_never_count(self):
        jobs.new_job(self.run, "collect", {"question": "q"})
        coverage(self.run, ("K03", False, 1))
        full = {"five_hour": {"pct": 100.0, "resets_at": "2026-11-08T15:00:00Z"}}
        for n in (1, 2, 3):
            wave(self.run, n, usage=full)
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])

    def test_an_admitted_estimate_job_is_work_left_to_try(self):
        coverage(self.run, ("K03", False, 1))
        wave(self.run, 1)
        stoprule.evaluate(self.run)
        f = gapfinder(self.run, ["K03"], admit=False)
        (self.run / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": [
            {"type": "estimate", "key": "brief:size", "serves": "brief", "question": "how big is the market"}]}))
        self.assertEqual(jobs.admit(self.run, f, "all")["created"], ["e01"])
        wave(self.run, 2, ids=(f,))
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])  # e01 still waits
        wave(self.run, 3, ids=("e01",))
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])  # it ran after the gap-finder

    def test_waves_with_usage_unknown_where_an_agent_wrote_nothing_never_count(self):
        jobs.new_job(self.run, "collect", {"question": "q"})
        coverage(self.run, ("K03", False, 1))
        for n in (1, 2, 3):  # a usage limit may have killed c02's agent: nobody can tell
            wave(self.run, n, ids=("c01", "c02"), no_result=["c02"])
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])

    def test_nothing_left_to_try(self):
        coverage(self.run, ("K03", False, 1))
        wave(self.run, 1)
        stoprule.evaluate(self.run)
        f = gapfinder(self.run, ["K03"])
        wave(self.run, 2, ids=(f, "c09"))  # beside a straggler: it never saw that result
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        f2 = gapfinder(self.run, ["K03"])
        wave(self.run, 3, ids=(f2,))
        self.assertEqual(stoprule.evaluate(self.run)["rule"], "b")

    def test_cap_counts_gap_finder_rounds_and_lets_the_last_round_run(self):
        run = make_run(tempfile.mkdtemp(dir=self.tmp.name), cap=2)
        coverage(run, ("K03", False, 1))
        for n in (1, 2, 3, 4):
            wave(run, n, trimmed=1)  # usage-trimmed waves never use up the cap
        self.assertIsNone(stoprule.evaluate(run)["fired"])
        gapfinder(run, ["K03"])
        c = jobs.new_job(run, "collect", {"question": "q"})
        self.assertFalse(stoprule.evaluate(run)["last_round"])
        gapfinder(run, ["K03"])
        out = stoprule.evaluate(run)
        self.assertEqual((out["fired"], out["last_round"]), (None, True))  # the cap round's job still runs; no more rounds
        jobs.fail(run, c, "test")
        self.assertEqual(stoprule.evaluate(run)["rule"], "c")

    def test_a_round_admitted_past_the_cap_stops_collection(self):
        run = make_run(tempfile.mkdtemp(dir=self.tmp.name), cap=2)
        coverage(run, ("K03", False, 1))
        c = jobs.new_job(run, "collect", {"question": "q"})  # a productive gap-finder keeps a job waiting
        e = jobs.new_job(run, "estimate", {"question": "q"})
        for _ in range(3):  # the third round is admitted although last_round said to stop
            gapfinder(run, ["K03"])
        out = stoprule.evaluate(run)
        self.assertEqual((out["rule"], out["skipped"]), ("c", [c, e]))

    def test_a_blocked_gap_finder_is_a_spent_round(self):
        run = make_run(tempfile.mkdtemp(dir=self.tmp.name), cap=1)
        coverage(run, ("K03", False, 1))
        f = jobs.new_job(run, "gapfind", {})
        (run / "jobs" / f"{f}.result.json").write_text(json.dumps(
            {"status": "blocked", "routes": ["agent wrote no result in 3 waves"]}))
        self.assertEqual(jobs.validate(run, f), (True, "done"))  # done, with no proposals file to admit
        self.assertEqual(stoprule.evaluate(run)["rule"], "c")

    def test_only_admits_own_log_line_counts(self):
        coverage(self.run, ("K03", True, 2))
        wave(self.run, 1)
        f = gapfinder(self.run, ["K01", "K02"], admit=False)
        log_event(self.run, "admit", f"{f}: admitted all of them")  # a conductor's note, not jobs.py admit
        self.assertIsNone(stoprule.evaluate(self.run)["fired"])

    # final review (A I1): with every item met, flat waves are not saturation; (a) needs its gap-finder
    def test_a_wave_that_deepens_a_met_item_it_serves_is_progress(self):
        # Task 23: rule (b) scored the deepening rounds the conductor admitted (jobs serving met items) as no progress
        coverage(self.run, ("K03", False, 1), ("K07", True, 2))
        gapfinder(self.run, ["K03"])
        deep = jobs.new_job(self.run, "collect", {"question": "more PR prices", "items": ["K07"]})
        jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})  # waiting: "nothing left" cannot fire
        for n in (1, 2, 3):
            coverage(self.run, ("K03", False, 1), ("K07", True, 2 + n))  # K07 gains an origin each wave
            wave(self.run, n, ids=(deep,))
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        for n in (4, 5, 6):  # K07 stops moving too: now collection is saturated
            wave(self.run, n, ids=(deep,))
            out = stoprule.evaluate(self.run)
        self.assertEqual(out["rule"], "b")

    def test_deliverable_items_never_count_as_evidence_items(self):
        # Task 23: K10 (a go/no-go recommendation) is a synthesis item no evidence row can meet
        coverage(self.run, ("K03", True, 2))
        cov = json.loads((self.run / "coverage.json").read_text())
        cov.append({"item": "K10", "mandatory": True, "kind": "deliverable", "met": False, "origins": [], "rows": [],
                    "contradicted": []})
        (self.run / "coverage.json").write_text(json.dumps(cov))
        self.assertEqual([c["item"] for c in stoprule.mandatory(self.run)], ["K03"])

    def test_with_every_item_met_flat_waves_never_saturate(self):
        coverage(self.run, ("K03", True, 2))
        waiting = jobs.new_job(self.run, "collect", {"question": "retry after its Retry-After", "items": ["K03"]})
        for n in (1, 2, 3, 4):
            wave(self.run, n)
            self.assertIsNone(stoprule.evaluate(self.run)["fired"])
        self.assertFalse(jobs.is_failed(self.run, waiting))

    # final review (A I3, A I5, C I6): agent-written searches never crash the stop; template jobs' searches count
    def test_gaps_read_searches_safely_and_through_templates(self):
        run = make_run(tempfile.mkdtemp(dir=self.tmp.name), cap=1)
        coverage(run, ("K03", False, 1))
        jobs.set_template(run, "muni", {"type": "collect", "instructions": "permits", "items": ["K03"]})
        t = jobs.new_job(run, "collect", {"template": "muni", "key": "muni:ponce"})
        bad = jobs.new_job(run, "collect", {"question": "q", "items": ["K03"]})
        lst = jobs.new_job(run, "collect", {"question": "q2", "items": ["K03"]})
        for j, res in ((t, {"status": "not_found", "searches": ["ponce permisos"]}),
                       (bad, {"status": "not_found", "searches": 5}), (lst, ["not", "an", "object"])):
            (run / "jobs" / f"{j}.result.json").write_text(json.dumps(res))
            jobs.fail(run, j, "test")
        gapfinder(run, ["K03"])
        out = stoprule.evaluate(run)
        self.assertEqual((out["rule"], out["gaps"][0]["searches"]), ("c", ["ponce permisos"]))

    def test_never_decides_while_a_wave_is_in_flight(self):
        coverage(self.run, ("K03", False, 1))
        for n in (1, 2):
            wave(self.run, n)
            stoprule.evaluate(self.run)
        wave(self.run, 3)
        append_jsonl(self.run / "waves.jsonl", {"wave": 4, "event": "launch", "jobs": ["c02"], "trimmed": 0, "held": 0})
        self.assertTrue(stoprule.evaluate(self.run)["inflight"])
        self.assertFalse((self.run / "stop.json").exists())


if __name__ == "__main__":
    unittest.main()
