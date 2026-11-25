"""Review I4: a depth red team that ends blocked or failed is sent back once by depth.py (status and specs), never
skipped silently. Blocked or failed again: a trial question is void; an owner run lists the red team as not run and
says so in the fix list. A baseline red team (no depth mode) is never touched."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth
import depth_fixture as fx
import depth_io as dio
import jobs

ROUTE = "analysis/a01.md: refused: Permission for this action was denied by the auto mode classifier"


class RedteamRetryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        self.cons, (self.th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, self.cons, self.th)
        for k in ("depth:thesis:q2", "depth:thesis:q3"):  # the stage's quorums hold: it is not skipped
            fx.seed_done(self.run, "strategist", {"key": k})
        for k in ("depth-rank:1", "depth-rank:2"):
            fx.seed_done(self.run, "judge", {"key": k, "mode": "depth-rank"})

    def tearDown(self):
        self.tmp.cleanup()

    def red_team(self, status="blocked", mode="depth-redteam"):
        spec = {"key": "redteam", "inputs": ["depth/chain.json", "depth/delta.json", "analysis/a01.md"],
                **({"mode": mode} if mode else {})}
        if status == "failed":
            return fx.seed_failed(self.run, "redteam", spec)
        return fx.seed_done(self.run, "redteam", spec, status=status,
                            result={"routes": [ROUTE]} if status == "blocked" else None)

    def end_again(self, jid, status="blocked"):
        """The relaunched agent ends the same way: validated as mark-done does."""
        if status == "failed":
            jobs.fail(self.run, jid, "stub: failed after 3 attempts")
            return
        fx.write(self.run, f"jobs/{jid}.result.json", {"status": "blocked", "routes": [ROUTE]})
        ok, why = jobs.validate(self.run, jid)
        self.assertTrue(ok, why)

    def sent_back(self, jid):
        return [h for h in dio.spec(self.run, jid).get("hints") or [] if h.startswith("sent back:")]

    def test_a_blocked_red_team_is_sent_back_once(self):
        j = self.red_team()
        self.assertEqual(dio.job_state(self.run, j), "blocked")
        st = depth.status(self.run)
        self.assertEqual(dio.job_state(self.run, j), "pending")  # the spec changed: the next wave relaunches it
        self.assertEqual(st["redteam_blocked"], {"job": j, "state": "blocked", "why": ROUTE, "retry": "sent back"})
        self.assertEqual(len(self.sent_back(j)), 1)
        self.assertIn(ROUTE, self.sent_back(j)[0])
        depth.status(self.run)  # idempotent: a second status call sends nothing back again
        self.assertEqual(len(self.sent_back(j)), 1)
        self.assertFalse(st["void"])

    def test_specs_also_send_it_back_before_answer(self):
        j = self.red_team()
        with self.assertRaises(ValueError):
            depth.specs(self.run, "answer")
        self.assertEqual(dio.job_state(self.run, j), "pending")

    def test_a_failed_red_team_is_sent_back_once_too(self):
        j = self.red_team("failed")
        st = depth.status(self.run)
        self.assertEqual(dio.job_state(self.run, j), "pending")
        self.assertEqual((st["redteam_blocked"]["state"], st["redteam_blocked"]["retry"]), ("failed", "sent back"))
        self.assertIn("stub: failed after 3 attempts", self.sent_back(j)[0])

    def test_blocked_again_voids_a_trial(self):
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "C"})
        j = self.red_team()
        depth.status(self.run)
        self.end_again(j)
        st = depth.status(self.run)
        self.assertEqual(len(self.sent_back(j)), 1)  # exactly one retry
        self.assertEqual(dio.job_state(self.run, j), "blocked")
        self.assertEqual(st["redteam_blocked"]["retry"], "spent")
        self.assertTrue(st["void"])
        reason = dio.load_dict(self.run / "depth" / "void.json")["reason"]
        self.assertIn("depth red team blocked after its retry", reason)
        self.assertIn("void", depth.write_hold(self.run))
        self.assertEqual(st["fix_list"], [])  # a trial has no fix lines: it is void

    def test_failed_again_in_an_owner_run_is_said_not_run(self):
        j = self.red_team("failed")
        depth.status(self.run)
        self.end_again(j, "failed")
        st = depth.status(self.run)
        self.assertEqual(len(self.sent_back(j)), 1)
        self.assertFalse(st["void"])
        self.assertIn("redteam", st["not_run"])
        self.assertTrue(any(x.startswith("depth red team did not run (failed after its retry)") for x in st["fix_list"]),
                        st["fix_list"])
        new = jobs.new_job(self.run, "write", {"key": "write", "deliverable": "deliverables/memo.md"})
        self.assertTrue(any("depth red team did not run" in x for x in dio.spec(self.run, new).get("fix_list") or []))

    def test_a_complete_red_team_and_a_baseline_red_team_are_left_alone(self):
        j = self.red_team("complete")
        st = depth.status(self.run)
        self.assertIsNone(st["redteam_blocked"])
        self.assertEqual(dio.job_state(self.run, j), "complete")
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            j = fx.seed_done(run, "redteam", {"key": "redteam"}, status="blocked")  # no depth mode: baseline
            self.assertIsNone(depth.redteam_retry(run, dio.keyed(run)))
            self.assertEqual(dio.job_state(run, j), "blocked")
            hints = json.loads((run / "jobs" / f"{j}.json").read_text()).get("hints") or []
            self.assertFalse([h for h in hints if h.startswith("sent back:")])


class RedteamInputsTest(unittest.TestCase):  # D9 rerun 1: r02 never opened BRIEF.md and assumed its go/no-go levels
    def test_the_red_team_reads_the_brief_and_the_plan(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            fx.seed_a01(run)
            (spec,) = depth.s_redteam(run, dio.keyed(run))
            self.assertEqual(spec["inputs"][:2], ["BRIEF.md", "PLAN.md"])
            self.assertIn("depth/chain.json", spec["inputs"])
            self.assertRegex(spec["inputs"][-1], r"^analysis/a\d+\.md$")

    def test_the_section_takes_the_levels_from_them(self):
        text = (Path(__file__).resolve().parent.parent / "references" / "depth-modes.md").read_text()
        body = text.split("\n## depth-redteam\n", 1)[1].split("\n## ", 1)[0]
        for must in ("`RUN/BRIEF.md`", "`RUN/PLAN.md`", "frozen question", "assumed:", "only when neither"):
            self.assertIn(must, body)


class RedteamRetryDocTest(unittest.TestCase):
    def test_engine_md_tells_the_conductor(self):
        eng = (Path(__file__).resolve().parent.parent / "references" / "engine.md").read_text()
        for must in ("`redteam_blocked`", "send it back once", "never skipped silently"):
            self.assertIn(must, eng)


if __name__ == "__main__":
    unittest.main()
