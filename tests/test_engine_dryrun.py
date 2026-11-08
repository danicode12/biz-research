"""Engine dry run (spec 13): stub agents drive the real scripts through idempotency, a forced mid-wave failure,
a run lock held by two conductors, template-version invalidation, and a pause that the mod would resume."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch
import jobs
import ledger_add
import run_init
import status
import stoprule
import usage

ROOT = Path(__file__).resolve().parent.parent
PLAN = """# Plan
**Tier:** Deep · **Estimated agents:** 12
**Engine (Deep and Campaign only):** wave cap 6 · usage per job 1.0%
- [ ] K01 [M] answers the decision
- [ ] K02 [M] numbers trace to IDs
- [ ] K03 [M] segment sizes
"""


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = datetime.now(timezone.utc).replace(microsecond=0)
RESET, LATER = NOW + timedelta(hours=3), NOW + timedelta(hours=8)  # windows that reset in the future


def reading(run, pct, reset=RESET):
    (run.parent / ".usage.json").write_text(json.dumps({"ts": iso(datetime.now(timezone.utc)),
                                                        "five_hour": {"percentUsed": pct, "resetsAt": iso(reset)}}))


def researcher(run, jid, n):
    """What a researcher agent leaves behind: a snapshot, one validated row, a result."""
    snap = fetch.save(run, jid, f"https://stats.example/{jid}", "curl", f"Segment {n} had {90 + n} establishments. " * 30)
    ledger_add.add(run, jid, {"claim": f"segment {n} size", "type": "FACT", "state": "found", "value": 90 + n,
                              "unit": "establishments", "item": "K03", "quote": f"Segment {n} had {90 + n} establishments",
                              "url": snap["url"], "locator": "table 1", "publisher": "Stats", "origin": f"stats-{n}",
                              "reliability": "A", "snapshot": snap["path"]})
    (run / "jobs" / f"{jid}.result.json").write_text(json.dumps({"status": "complete", "searches": ["q"]}))


def wave(run, agent, typed=()):
    """fit -> mark-launch -> the agents -> mark-done, as the conductor runs it."""
    dec = usage.fit(run)
    if dec["action"] != "launch":
        return dec
    args = status.mark_launch(run, typed)
    for job in args["jobs"]:
        agent(run, job["id"])
    return status.mark_done(run)


class EngineDryRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = run_init.new_run("dry", root=f"{self.tmp.name}/research", day="2026-11-08").resolve()
        (self.run / "PLAN.md").write_text(PLAN)
        run_init.write_checklist(self.run)
        for p in (mock.patch.object(usage, "host_warnings", return_value=[]),
                  mock.patch.dict(os.environ, {"BIZR_OWNER": "conductor-A"})):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run(self):
        run = self.run
        self.assertEqual(jobs.lock(run)["status"], "acquired")
        with mock.patch.dict(os.environ, {"BIZR_OWNER": "conductor-B"}), mock.patch.object(jobs, "_alive", return_value=True):
            self.assertEqual(jobs.lock(run)["status"], "held")  # a second conductor is refused

        jobs.set_template(run, "segment", {"type": "collect", "instructions": "size one segment", "items": ["K03"]})
        seg = [jobs.new_job(run, "collect", {"template": "segment", "key": f"segment:{i}", "segment": i}) for i in range(5)]
        reading(run, 40)

        # Wave 1 is the pilot (2 of 5). Its second agent dies mid-wave and writes nothing.
        out = wave(run, lambda r, j: researcher(r, j, int(j[1:])) if j == seg[0] else None)
        self.assertEqual((out["validated"], out["no_result"]), ({seg[0]: "done"}, [seg[1]]))
        self.assertEqual(status.mark_done(run)["wave"], None)  # idempotent: nothing in flight
        self.assertEqual(jobs.launchable(run)["launch"], [seg[1]])  # only the failed pilot reruns

        out = wave(run, lambda r, j: researcher(r, j, int(j[1:])))
        self.assertEqual(out["validated"], {seg[1]: "done"})
        self.assertEqual(usage.fit(run)["needs_review"], ["segment"])

        # The pilot reviewer bumps the template: the pilot jobs become stale and rerun with the fan-out.
        jobs.new_job(run, "pilotreview", {"reviews": "segment"})

        def reviewer(r, j):
            jobs.set_template(r, "segment", {"type": "collect", "instructions": "size one segment; Spanish too",
                                             "items": ["K03"]})
            (r / "analysis" / f"{j}.review.md").write_text("added Spanish")
            (r / "jobs" / f"{j}.result.json").write_text(json.dumps({"status": "complete",
                                                                       "outputs": [f"analysis/{j}.review.md"]}))
        self.assertEqual(wave(run, reviewer)["validated"], {"p01": "done"})
        self.assertFalse(jobs.is_done(run, seg[0]))
        self.assertEqual(jobs.launchable(run)["launch"], seg)

        # Usage at 94.5%: nothing fits, so the run pauses until the window resets (+5 min).
        reading(run, 94.5)
        self.assertEqual(wave(run, researcher)["action"], "pause")
        usage.pause(run)
        active = json.loads((run.parent / ".active.json").read_text())
        resume = iso(RESET + timedelta(minutes=5))
        self.assertEqual((active["paused"], active["resume_at"]), (True, resume))
        self.assertIn(f"PAUSED until {resume}", (run / "STATUS.md").read_text())
        node = shutil.which("node")
        if node:  # the mod would arm its timer for exactly that time
            code = (f"import * as L from {json.dumps((ROOT / 'hooks' / 'logic.mjs').as_uri())}; "
                    f"console.log(JSON.stringify(L.resumePlan({json.dumps(active)}, [], Date.parse('{iso(NOW)}'))))")
            plan = json.loads(subprocess.run([node, "--input-type=module", "-e", code], capture_output=True, text=True).stdout)
            self.assertEqual(plan["at"], int((RESET + timedelta(minutes=5)).timestamp() * 1000))

        # A new session resumes: the old conductor's process is gone, so its lock is taken over and the pause clears.
        with mock.patch.dict(os.environ, {"BIZR_OWNER": "conductor-C"}), mock.patch.object(jobs, "_alive", return_value=False):
            self.assertEqual(jobs.lock(run)["status"], "took_over")
        self.assertFalse(json.loads((run.parent / ".active.json").read_text())["paused"])
        reading(run, 10, reset=LATER)
        out = wave(run, lambda r, j: researcher(r, j, int(j[1:])))
        self.assertEqual(sorted(out["validated"]), seg)
        self.assertEqual(jobs.pending(run), [])

        import merge
        merge.merge(run)
        self.assertIsNone(stoprule.evaluate(run)["fired"])  # met, but no gap-finder has run on that state yet


if __name__ == "__main__":
    unittest.main()
