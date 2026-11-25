"""Depth stage foundation: Plan A's interfaces exist, and the shared helpers read a run correctly."""
import inspect
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import depth_fixture as fx
import depth_io as dio
import jobs
import preflight
import prior
import run_init
import status


class PlanAInterfacesTest(unittest.TestCase):
    """Plan B builds on Plan A. If one of these fails, stop: Plan A is not merged, or a name differs (reconcile it)."""

    def test_plan_flags(self):
        for k in ("depth", "models", "firecrawl", "question_types", "materiality"):
            self.assertIn(k, common.FLAG_DEFAULTS, k)
        for name in ("flags", "prior_rows", "prior_jobs", "own_specs", "upgraded", "log_since_carry"):
            self.assertTrue(callable(getattr(common, name, None)), name)

    def test_carry_deep_and_frozen(self):
        params = inspect.signature(run_init.carry).parameters
        self.assertIn("deep", params)
        self.assertIn("frozen", params)

    def test_named_packs_preflight_and_resume(self):
        for name in ("usable", "public", "reconcile_rows"):
            self.assertTrue(callable(getattr(prior, name, None)), name)
        self.assertTrue(callable(getattr(preflight, "check", None)))
        for name in ("approved_flags", "resume_point"):
            self.assertTrue(callable(getattr(status, name, None)), name)
        self.assertTrue(any(k == "analyzed" for k, _ in status.STAGE_STEPS))

    def test_new_returns_the_existing_id_for_an_existing_key(self):  # J1
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            a = jobs.new_job(run, "judge", {"mode": "consensus", "key": "depth:consensus"})
            self.assertEqual(jobs.new_job(run, "judge", {"mode": "consensus", "key": "depth:consensus"}), a)


class DepthIoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fixture_rows_are_usable_and_verified(self):
        led = dio.ledger(self.run)
        for rid in ("c01-001", "c02-003", "calc-001", "calc-002", "d01-001"):
            self.assertTrue(dio.usable(led, rid), rid)
        self.assertTrue(dio.verified(led, "c02-003"))
        self.assertFalse(dio.verified(led, "calc-001"))
        self.assertFalse(dio.usable(led, "c09-001"))
        self.assertEqual(dio.value(led, "c01-001"), 4.0)
        self.assertEqual(dio.prior_ids(self.run), {"c01-001", "c01-002", "c01-003"})
        self.assertNotIn("seed:c01", dio.keyed(self.run))  # a carried job's key is the source run's
        self.assertIn("seed:c02", dio.keyed(self.run))

    def test_plan_reading(self):
        self.assertTrue(dio.depth_on(self.run))
        self.assertEqual(dio.question_types(self.run), ["decision", "market"])
        self.assertTrue(dio.is_decision(self.run))
        self.assertFalse(dio.is_discovery(self.run))
        self.assertEqual(dio.materiality(self.run), 0.25)
        p = json.loads((self.run / "plan.json").read_text())
        (self.run / "plan.json").write_text(json.dumps({**p, "materiality": 40.0}))
        self.assertEqual(dio.materiality(self.run), 0.4)
        (self.run / "plan.json").write_text(json.dumps({**p, "depth": None}))
        self.assertFalse(dio.depth_on(self.run))

    def test_keys_and_states(self):
        j = jobs.new_job(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"})
        self.assertEqual(dio.keyed(self.run)["depth:consensus"], j)
        self.assertEqual(dio.key_state(self.run, "depth:consensus"), "pending")
        self.assertEqual(dio.key_state(self.run, "depth:nothing"), "absent")
        jobs.fail(self.run, j, "stub")
        self.assertEqual(dio.key_state(self.run, "depth:consensus"), "failed")
        k = fx.seed_done(self.run, "judge", {"mode": "depth-rank", "key": "depth-rank:1"}, status="blocked")
        self.assertEqual(dio.job_state(self.run, k), "blocked")
        self.assertEqual(dio.complete_keys(self.run, "depth-rank:"), {})

    def test_cited_walks_rows_lists_and_row_fields(self):
        card = {"mechanism": [{"step": "x", "rows": ["c01-001", "c01-001"]}], "capability_row": "c02-003",
                "bars": {"B1": {"date_row": "c02-001", "rows": ["calc-001"]}}, "title": "c09-009"}
        self.assertEqual(dio.cited(card), ["c01-001", "c02-003", "c02-001", "calc-001"])
        self.assertEqual(dio.cited_in_text("a [c01-001, calc-002] b [J] c [run:searches] d [delta:d1]"),
                         {"c01-001", "calc-002"})
        text = "# T\n## Answer\nyes\n## Beyond the expert default\nentry\n## Residue\nno"
        self.assertEqual(dio.section(text, "beyond the expert default").strip(), "entry")
        self.assertIsNone(dio.section(text, "method"))

    def test_live_cards_need_a_complete_job_and_decoys_need_arm_d(self):
        j = jobs.new_job(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"})
        fx.write(self.run, f"depth/cards/{j}.json", fx.consensus_card(j))
        fx.write(self.run, "depth/cards/decoy-1.json", {"card": "decoy-1", "origin": "decoy"})
        self.assertEqual(dio.live_cards(self.run), {})
        fx.write(self.run, f"jobs/{j}.result.json", {"status": "complete", "outputs": []})
        fx.write(self.run, f"jobs/{j}.done", jobs.spec_hash(self.run, j))
        self.assertEqual(list(dio.live_cards(self.run)), [j])
        self.assertEqual(dio.consensus(self.run)[0], j)
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "D"})
        self.assertEqual(sorted(dio.live_cards(self.run)), ["decoy-1", j])
        self.assertTrue(dio.is_trial(self.run))

    def test_dump_is_byte_stable(self):
        p = self.run / "depth" / "x.json"
        dio.dump(p, {"b": 1, "a": [2]})
        first = p.read_bytes()
        dio.dump(p, {"a": [2], "b": 1})
        self.assertEqual(p.read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
