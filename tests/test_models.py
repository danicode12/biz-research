"""T4 (blueprint §7.3): with a Models line every agent job carries an exact model ID; a spec with no model still
launches, on the map's model; a done spec is never rewritten."""
import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import audit
import jobs
import status
from common import read_jsonl

OPUS, SONNET = "claude-opus-5-5", "claude-sonnet-5-5"
BASE = {"tier": "deep", "wave_cap": 8, "usage_per_job": 1.0, "carry": None, "gap_cap": 40}
MODELS = {"default": OPUS, "roles": {}, "fable_session": False}


def make_run(d, models=True, tier="deep"):
    run = Path(d) / "research" / "2026-11-24-x"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis"):
        (run / sub).mkdir(parents=True)
    set_plan(run, models, tier)
    (run / "checklist.json").write_text(json.dumps([{"id": "K03", "mandatory": True, "text": "x", "status": "open"}]))
    return run


def set_plan(run, models=True, tier="deep"):
    (run / "plan.json").write_text(json.dumps({**BASE, "tier": tier, **({"models": MODELS} if models else {})}))


def spec(run, jid):
    return json.loads((run / "jobs" / f"{jid}.json").read_text())


def write_ledger(run, ids):
    cols = ["id", "state", "type", "quote_ok", "verification", "reliability", "url"]
    with (run / "ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for i in ids:
            w.writerow({"id": i, "state": "found", "type": "FACT", "quote_ok": "True", "verification": "unverified",
                        "reliability": "A", "url": "https://stats.example/x"})


class ModelStampTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_jobs_from_new_carry_the_exact_id(self):
        self.assertEqual(spec(self.run, jobs.new_job(self.run, "collect", {"question": "q"}))["model"], OPUS)
        self.assertEqual(spec(self.run, jobs.new_job(self.run, "redteam", {"model": "sonnet"}))["model"], SONNET)
        self.assertNotIn("model", spec(self.run, jobs.new_job(self.run, "datapull", {"recipe": "x"})))

    def test_verify_batches_admit_and_retries_carry_it(self):
        write_ledger(self.run, ["c01-001", "c01-002"])
        made = jobs.verify_batches(self.run, extra=["c01-001", "c01-002"])
        self.assertEqual({spec(self.run, j)["model"] for j in made}, {OPUS})
        f = jobs.new_job(self.run, "gapfind", {})
        (self.run / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": [
            {"type": "collect", "key": "k1", "serves": "K03", "question": "q", "model": "haiku"}]}))
        created = jobs.admit(self.run, f, "all")["created"]
        self.assertEqual(spec(self.run, created[0])["model"], OPUS)  # a proposal never names its own model
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        (self.run / "jobs" / f"{c}.result.json").write_text(json.dumps(
            {"status": "complete", "throttled": [{"what": "pest control", "tool": "websearch"}]}))
        retry = status.requeue_throttled(self.run, [c], datetime(2026, 11, 24, tzinfo=timezone.utc))
        self.assertEqual(spec(self.run, retry[0])["model"], OPUS)

    def test_audit_jobs_carry_it(self):
        set_plan(self.run, tier="campaign")
        write_ledger(self.run, [f"c01-{i:03d}" for i in range(1, 11)])
        made = audit.sample(self.run, n=10, seed=1)
        self.assertTrue(made)
        self.assertEqual({spec(self.run, j)["model"] for j in made}, {OPUS})

    def test_a_spec_with_no_model_launches_on_the_maps_model(self):  # a verify wave is never refused
        set_plan(self.run, models=False)
        v = jobs.new_job(self.run, "verify", {"claims": ["c01-001"], "lenses": ["refetch"]})
        self.assertNotIn("model", spec(self.run, v))
        before = jobs.spec_hash(self.run, v)
        set_plan(self.run)  # the Models line was added after the job was made
        (self.run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [v], "trimmed": 0, "held": []}))
        args = status.mark_launch(self.run)
        self.assertEqual(args["jobs"], [{"id": v, "model": OPUS}])
        launch = read_jsonl(self.run / "waves.jsonl")[-1]
        self.assertEqual(launch["models"], {v: OPUS})  # the logged model a transcript check compares against (D9)
        self.assertTrue(any(e["event"] == "model" and v in e["detail"] for e in read_jsonl(self.run / "log.jsonl")))
        self.assertEqual(jobs.spec_hash(self.run, v), before)  # resolved at launch, the spec is never rewritten

    def test_a_done_spec_keeps_its_hash(self):
        set_plan(self.run, models=False)
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        (self.run / "jobs" / f"{c}.done").write_text(jobs.spec_hash(self.run, c))
        before = jobs.spec_hash(self.run, c)
        set_plan(self.run)
        jobs.new_job(self.run, "collect", {"question": "q2"})
        jobs.pending(self.run)
        self.assertEqual(jobs.spec_hash(self.run, c), before)
        self.assertTrue(jobs.is_done(self.run, c))

    def test_a_baseline_run_stamps_nothing_and_logs_no_models(self):
        set_plan(self.run, models=False)
        c = jobs.new_job(self.run, "collect", {"question": "q"})
        self.assertNotIn("model", spec(self.run, c))
        (self.run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c], "trimmed": 0, "held": []}))
        self.assertEqual(status.mark_launch(self.run)["jobs"], [{"id": c}])
        self.assertNotIn("models", read_jsonl(self.run / "waves.jsonl")[-1])


if __name__ == "__main__":
    unittest.main()
