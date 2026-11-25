"""P7 (blueprint §6): the effort carrier (a spec's `effort` reaches agent()) and the measured effort factor."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import status
import usage
from common import read_jsonl
from test_wave_js import NODE, run_wave

BASE = {"tier": "deep", "wave_cap": 8, "usage_per_job": 1.0, "carry": None, "gap_cap": 40}
RESET = "2026-11-24T15:00:00Z"


def make_run(d):
    run = Path(d) / "research" / "2026-11-24-x"
    for sub in ("jobs", "evidence", "sources", "verification"):
        (run / sub).mkdir(parents=True)
    (run / "plan.json").write_text(json.dumps(BASE))
    return run


def wave_pair(n, jobs_, before, after, efforts=None):
    launch = {"wave": n, "event": "launch", "jobs": jobs_, "usage": {"five_hour": {"pct": before, "resets_at": RESET}},
              **({"efforts": efforts} if efforts else {})}
    done = {"wave": n, "event": "done", "no_result": [], "usage": {"five_hour": {"pct": after, "resets_at": RESET}}}
    return [launch, done]


class EffortCarrierTest(unittest.TestCase):
    def test_a_spec_effort_reaches_the_workflow_and_the_wave_record(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            hi = jobs.new_job(run, "verify", {"claims": ["c01-001"], "effort": "high"})
            bad = jobs.new_job(run, "verify", {"claims": ["c01-002"], "effort": "turbo"})
            plain = jobs.new_job(run, "verify", {"claims": ["c01-003"]})
            (run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [hi, bad, plain], "trimmed": 0, "held": []}))
            args = status.mark_launch(run)
            self.assertEqual(args["jobs"], [{"id": hi, "effort": "high"}, {"id": bad}, {"id": plain}])
            self.assertEqual(read_jsonl(run / "waves.jsonl")[-1]["efforts"],
                             {hi: "high", bad: "default", plain: "default"})

    def test_no_effort_anywhere_leaves_the_wave_record_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            c = jobs.new_job(run, "collect", {"question": "q"})
            (run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c], "trimmed": 0, "held": []}))
            status.mark_launch(run)
            self.assertNotIn("efforts", read_jsonl(run / "waves.jsonl")[-1])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_wave_js_passes_a_known_effort_only(self):
        args = {"run": "/p/research/r", "skill": "/s", "wave": 1, "stamp": "2026-11-24T12:00:00Z", "typed": [],
                "jobs": [{"id": "v01", "effort": "high"}, {"id": "v02", "effort": "turbo"}, {"id": "v03"}]}
        calls = {c["opts"]["label"]: c["opts"] for c in run_wave(args)["calls"]}
        self.assertEqual(calls["v01 verifier"]["effort"], "high")
        self.assertNotIn("effort", calls["v02 verifier"])
        self.assertNotIn("effort", calls["v03 verifier"])


class EffortFactorTest(unittest.TestCase):
    def test_the_factor_needs_eight_finished_jobs_per_level(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            ids = [f"v{i:02d}" for i in range(1, 9)]
            recs = wave_pair(1, ids, 10.0, 18.0)  # default: 8 jobs, 1% each
            recs += wave_pair(2, ids[:4], 18.0, 26.0, {j: "high" for j in ids[:4]})  # high: 4 jobs, 2% each
            recs += wave_pair(3, ids[:2], 26.0, 30.0, {ids[0]: "high", ids[1]: "default"})  # mixed: not measured
            (run / "waves.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
            out = usage.effort_factor(run)
            self.assertEqual(out["levels"], {"default": {"jobs": 8, "per_job": 1.0}, "high": {"jobs": 4, "per_job": 2.0}})
            self.assertEqual(out["factor"], {"default": 1.0})  # high has only 4 jobs: no factor yet
            more = wave_pair(4, ids[4:], 30.0, 38.0, {j: "high" for j in ids[4:]})
            with (run / "waves.jsonl").open("a") as f:
                f.write("".join(json.dumps(r) + "\n" for r in more))
            self.assertEqual(usage.effort_factor(run)["factor"], {"default": 1.0, "high": 2.0})


if __name__ == "__main__":
    unittest.main()
