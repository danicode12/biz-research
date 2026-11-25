"""Plan B final review fixes: each test mirrors a reviewer probe (p1, p3, p4, p5) or a finding, and fails on the code
the review read (dddb921).
- C1: an agent-written ID that is a list or dict is refused by its validator; a reader never crashes on one.
- C2: arm B of the pre-trial check (no Depth flag) runs deepen-rows under its own check through `depth_section`.
- I1: an owner run whose quorum skipped the stage never claims "found nothing beyond the expert default".
- I2: `depth: v1` is refused on paths that never reach §4.1b (Quick, an analysis campaign).
- I3: the normalizer drops the run line even when the opening line is glued to it."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import depth
import depth_cards
import depth_fixture as fx
import depth_gate
import depth_io as dio
import depth_memo
import jobs
import precheck
import preflight


def no_flag(run):
    plan = json.loads((run / "plan.json").read_text())
    plan.pop("depth")
    fx.write(run, "plan.json", plan)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class C1ValidatorTest(Base):
    """p3, p4: the validators read an agent-written ID as a string (dio.filled accepts lists and dicts)."""
    def setUp(self):
        super().setUp()
        self.cons, (self.th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, self.cons, self.th)

    def test_a_referee_major_with_a_list_target_is_refused(self):  # p3
        body = {"failure_mode": "M4", "majors": [{"rank": 1, "target": [self.th, "d1"], "claim": "x",
                                                  "rows": ["c02-001"]}]}
        _, ok, why = fx.finish(self.run, "redteam", {"mode": "referee", "failure_mode": "M4", "key": "referee:M4"},
                               lambda j: {f"depth/referees/{j}.json": body})
        self.assertFalse(ok)
        self.assertIn("target (a card or delta ID", why)

    def test_a_red_team_major_with_a_dict_target_is_refused(self):
        text = ("# Analysis\n\n## Answer\nEnter commercial termite work in the metro within twelve months.\n\n"
                "## Evidence\nNo rows are cited in this short analysis at all.\n")
        target = f"analysis/{fx.seed_a01(self.run, text)}.md"
        body = {"read": [target], "quotes": ["Enter commercial termite work in the metro within twelve months",
                                             "No rows are cited in this short analysis at all"], "headline": {"probability": 55, "line": "55%"}, "power": [], "measured": [],
                "majors": [{"target": {"card": self.th}, "claim": "x", "rows": ["c02-001"]}]}
        _, ok, why = fx.finish(self.run, "redteam", {"mode": "depth-redteam", "key": "redteam"},
                               lambda j: {f"analysis/{j}.redteam.md": "# Red team", f"depth/redteam/{j}.json": body})
        self.assertFalse(ok)
        self.assertIn("majors lists each finding", why)

    def test_a_deepen_implication_with_a_list_id_is_refused(self):
        imps = [{"id": ["I1"] if n == 1 else f"I{n}", "claim": "c", "rows": ["c01-002", "c02-003"],
                 "decision_effect": "e"} for n in range(1, 6)]
        _, ok, why = fx.finish(self.run, "analyze", {"mode": "deepen-rows", "key": "deepen:rows"},
                               {"depth/deepen-rows.json": {"origin": "deepen:rows", "implications": imps, "implied": []}})
        self.assertFalse(ok)
        self.assertIn("each implication needs id", why)


def reconcile_files(cap):
    rec = {"status": "complete", "pairs": [], "losing": [], "caps": [cap], "claims_check": []}
    return {"depth/reconcile.json": rec, "depth/reconcile.md": "# Reconcile\nno pairs\n"}


CAP = {"id": "K1", "quantity": "q", "cap": 3.0, "unit": "USD million", "row": "c02-002", "applies_to": ["c01-001"],
       "bridge": "calc-002"}


class C1ReconcileCapTest(Base):
    """p4: a cap's applies_to is a list of ledger IDs, its bridge a ledger ID or absent (also deferred minor B8-b: an
    ID in another case silently disabled the cap check)."""
    def reconcile(self, key, **over):
        return fx.finish(self.run, "analyze", {"mode": "reconcile", "key": key}, reconcile_files({**CAP, **over}))

    def test_a_well_formed_cap_validates(self):
        _, ok, why = self.reconcile("analyze:reconcile")
        self.assertTrue(ok, why)
        _, ok, why = self.reconcile("r0", bridge=None)
        self.assertTrue(ok, why)

    def test_applies_to_entries_are_ledger_ids(self):
        for n, bad in enumerate(([{"row": "c01-001"}], ["C01-001"], ["c09-999"], "c01-001")):
            _, ok, why = self.reconcile(f"r{n + 1}", applies_to=bad)
            self.assertFalse(ok, bad)
            self.assertIn("applies_to (the ledger rows it caps)", why)

    def test_the_bridge_is_a_ledger_id_when_given(self):
        for n, bad in enumerate((["calc-002"], "CALC-002", "calc-999")):
            _, ok, why = self.reconcile(f"b{n + 1}", bridge=bad)
            self.assertFalse(ok, bad)
            self.assertIn("bridge", why)


class C1ReaderTest(Base):
    """Defense in depth: a file that skipped validation (written over a done job's) never crashes depth.py status,
    ready, build_flags or memo_problems."""
    def setUp(self):
        super().setUp()
        self.cons, self.th = fx.credited_stage(self.run)

    def test_a_list_target_major_never_crashes_status_or_ready(self):  # p3
        fx.seed_referee(self.run, "M4", majors=[{"rank": 1, "target": [self.th, "d1"], "claim": "x",
                                                 "rows": ["c02-001"]}])
        st = depth.status(self.run)
        self.assertIsInstance(st, dict)
        depth.ready(self.run, "answer")
        (m,) = [f for f in depth_gate.build_flags(self.run) if f["origin"] == "referee:M4"]
        self.assertIsInstance(m["target"], str)

    def test_a_dict_in_applies_to_never_crashes_flags_status_or_memo(self):  # p4
        fx.seed_a01(self.run)  # cites c01-001, the capped row
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"},
                     reconcile_files({**CAP, "applies_to": [{"row": "c01-001"}, "c01-001"], "bridge": ["calc-002"]}))
        flags = depth_gate.build_flags(self.run)
        self.assertTrue(any(f["origin"] == "reconcile" for f in flags))  # the string entry still counts
        depth.status(self.run)
        fx.write(self.run, "deliverables/memo.md", "# M\n\n## Answer\nx [c01-001].\n")
        notes = [p["note"] for p in depth_memo.memo_problems(self.run, self.run / "deliverables" / "memo.md")]
        self.assertTrue(any("above cap K1" in n for n in notes), notes)

    def test_a_list_implication_id_never_crashes_the_chain_check(self):
        imps = [{"id": ["I1"], "claim": "c", "rows": ["c01-002", "c02-003"], "decision_effect": "e"}]
        fx.seed_done(self.run, "analyze", {"mode": "deepen-rows", "key": "deepen:rows"},
                     {"depth/deepen-rows.json": {"origin": "deepen:rows", "implications": imps, "implied": []}})
        dio.dump(self.run / "depth" / "selection.json", {"top": self.cons, "slot": self.th, "consensus": self.cons})
        why = depth_cards.check_chain(self.run, {"id": "a99", "mode": "chain"}, {})
        self.assertEqual(why, "")


class Rec3CliTest(Base):
    """Recommendation 3: depth.py status, specs, memo and check never print a traceback; the error names the agent
    files whose checks fail now."""
    def test_a_crash_prints_an_error_naming_the_file_at_fault(self):
        cons, th = fx.credited_stage(self.run)
        r = fx.seed_referee(self.run, "M4", majors=[{"rank": 1, "target": [th, "d1"], "claim": "x", "rows": []}])
        for argv, fn in ((["status", str(self.run)], "status"), (["specs", str(self.run), "answer"], "specs"),
                         (["check", str(self.run), th], "check_card")):
            with mock.patch.object(depth, fn, side_effect=TypeError("unhashable type: 'list'")), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
                depth.main(argv)
            msg = str(e.exception.code)
            self.assertIn(f"{argv[0]} error: TypeError: unhashable type: 'list'", msg)
            self.assertIn(f"{r} (depth/referees/{r}.json)", msg)
            self.assertIn("target", msg)

    def test_packs_and_preflight_errors_exit_1_with_a_message(self):  # final re-review: Rec 3 residue
        for argv, fn in ((["packs", str(self.run)], "write_packs"), (["preflight", str(self.run)], "preflight")):
            with mock.patch.object(depth, fn, side_effect=OSError("local/manifest.json is a directory")), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
                depth.main(argv)
            self.assertIn(f"{argv[0]} error: OSError: local/manifest.json is a directory", str(e.exception.code))

    def test_memo_errors_exit_1_with_a_message(self):
        fx.write(self.run, "deliverables/memo.md", "# M\n")
        with mock.patch.object(depth_memo, "memo_problems", side_effect=KeyError("caps")), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
            depth.main(["memo", str(self.run), "deliverables/memo.md"])
        self.assertIn("memo error: KeyError: 'caps'", str(e.exception.code))


class C2ArmBTest(Base):
    """p5: arm B (no Depth flag) creates its deepen job with "depth_section": "deepen-rows"; the section reaches the
    agent and the deepen-rows check runs. depth_section is conductor-only (jobs.PROPOSAL_FIELDS excludes it)."""
    SPEC = {"mode": "deepen-rows", "key": "deepen:rows", "pack": "depth/packs/all-usable.jsonl", "xlsx": False,
            "depth_section": "deepen-rows"}

    def setUp(self):
        super().setUp()
        no_flag(self.run)
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "B"})
        fx.seed_a01(self.run)

    def test_the_arm_b_deepen_job_gets_its_section_and_its_check(self):
        self.assertEqual(dio.section_for(self.run, {**self.SPEC, "type": "analyze"}), "deepen-rows")
        _, ok, why = fx.finish(self.run, "analyze", self.SPEC, {"analysis/junk.md": "# an ordinary analysis"})
        self.assertFalse(ok)
        self.assertIn("write depth/deepen-rows.json", why)

    def test_a_good_arm_b_deepen_result_validates(self):
        imps = [{"id": f"I{n}", "claim": "c", "rows": ["c01-002", "c02-003"], "decision_effect": "e"}
                for n in range(1, 6)]
        _, ok, why = fx.finish(self.run, "analyze", self.SPEC,
                               lambda j: {"depth/deepen-rows.json": {"origin": "deepen:rows", "implications": imps,
                                                                     "implied": [f"{j}-i1"]},
                                          f"depth/cards/{j}-i1.json": fx.implied_card(f"{j}-i1")})
        self.assertTrue(ok, why)

    def test_a_gap_finder_proposal_cannot_set_depth_section(self):
        f = jobs.new_job(self.run, "gapfind", {})
        fx.write(self.run, f"analysis/{f}.proposals.json", {"proposals": [
            {"type": "collect", "key": "gap:1", "serves": "K03", "question": "q", "mode": "deepen-rows",
             "depth_section": "deepen-rows"}]})
        (c,) = jobs.admit(self.run, f, "all")["created"]
        spec = dio.spec(self.run, c)
        self.assertNotIn("depth_section", spec)
        self.assertIsNone(dio.section_for(self.run, spec))
        self.assertEqual(depth_cards.problem(self.run, spec, {"status": "complete"}), "")  # baseline: never checked


class I1SkippedOwnerRunTest(Base):
    """p1 A: an owner run whose theses quorum failed runs the baseline red team and its analysis update (key
    analyze:redteam, no mode). Consumption then reads 'consumed', but the stage never ran: no 'found nothing' line."""
    def test_a_skipped_stage_never_says_found_nothing(self):
        fx.seed_a01(self.run)
        fx.seed_done(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"}, {})
        for d in ("else", "defer", "anomaly"):
            fx.seed_failed(self.run, "strategist", {"mode": "thesis", "direction": d, "key": f"depth:thesis:{d}"})
        fx.seed_done(self.run, "redteam", {"key": "redteam"}, {})
        fx.seed_done(self.run, "analyze", {"key": "analyze:redteam", "delta": "r01"}, {})
        st = depth.status(self.run)
        self.assertEqual(st["quorum"], "skipped")
        self.assertIsNone(st["memo_first_line"])
        self.assertTrue(st["fix_list"][0].startswith("depth stage skipped"))
        fx.write(self.run, "deliverables/memo.md", "# Memo\n\n## Answer\nGo [c02-002].\n")
        self.assertEqual(depth_memo.memo_problems(self.run, self.run / "deliverables" / "memo.md"), [])


class I2PreflightPathTest(Base):
    """p1 B: depth v1 is refused up front where §4.1b never runs. A deep carry (`carry --deep`, PLAN.md with no Carry
    line, so plan.json carry null) is a depth path and starts."""
    def plan(self, **over):
        p = json.loads((self.run / "plan.json").read_text())
        fx.write(self.run, "plan.json", {**p, **over})

    def test_a_deep_carry_on_a_deep_tier_starts(self):
        self.assertTrue((self.run / "local" / "prior-ids.json").exists())
        self.assertEqual(preflight.check(self.run, "claude-opus-5-5")["problems"], [])
        self.plan(tier="campaign")
        self.assertEqual(preflight.check(self.run, "claude-opus-5-5")["problems"], [])

    def test_a_quick_tier_is_refused(self):
        self.plan(tier="quick")
        (p,) = preflight.check(self.run, "claude-opus-5-5")["problems"]
        self.assertIn("needs a Deep or Campaign tier", p)
        self.assertIn(p, depth.preflight(self.run, depth.TYPED_NEEDED, "claude-opus-5-5"))

    def test_an_analysis_campaign_is_refused(self):
        self.plan(carry="2026-11-08-old")
        (p,) = preflight.check(self.run, "claude-opus-5-5")["problems"]
        self.assertIn("analysis campaign", p)
        self.assertIn(p, depth.preflight(self.run, depth.TYPED_NEEDED, "claude-opus-5-5"))

    def test_a_run_without_depth_is_unchanged(self):
        self.plan(tier="quick", carry="2026-11-08-old", depth=None)
        self.assertEqual(preflight.check(self.run, "claude-opus-5-5")["problems"], [])


class I3NormalizeTest(unittest.TestCase):
    def test_a_run_line_glued_to_the_opening_line_is_dropped(self):
        memo = ("# Memo\n\n_Run research/2026-12-01-h1-C, 2026-12-01. Every number cites a ledger ID._\n"
                "Grow drywood work first.\n\n## Answer\nGo [c02-003].\n")
        text, _ = precheck.normalize(memo)
        self.assertNotIn("h1-C", text)
        self.assertNotIn("_Run", text)
        self.assertIn("Grow drywood work first.", text)

    def test_an_absolute_path_naming_the_arm_folder_is_dropped(self):  # final re-review: I3 residue
        memo = ("# Memo\n\nGrow drywood first; the chain is in "
                "`/Users/o/h1/arm-C/research/2026-12-01-h1-ab12/depth/chain.json`, see also /x/arm-D/memo.md.\n")
        text, _ = precheck.normalize(memo)
        self.assertNotIn("arm-", text)
        self.assertIn("Grow drywood first; the chain is in", text)


if __name__ == "__main__":
    unittest.main()
