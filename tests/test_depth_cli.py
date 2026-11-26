"""depth.py (D5 status, D8 recipe specs): steps are refused until ready, specs are complete and idempotent through J1,
status writes the derived files identically twice, a failed reconcile continues, a skipped stage stops (T12, T13, T16)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth
import depth_fixture as fx
import depth_gate
import depth_io as dio
import depth_memo
import jobs
import merge


def create(run, step):
    """What the conductor does: depth.py specs, then jobs.py new with the file (J1 returns existing IDs)."""
    out = depth.specs(run, step)
    lines = [json.loads(x) for x in Path(out["file"]).read_text().splitlines() if x.strip()]
    return [jobs.new_job(run, out["type"], s) for s in lines]


class SpecsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_steps_wait_for_their_predecessors(self):
        self.assertIn("waiting for a01", depth.ready(self.run, "reconcile"))
        fx.seed_a01(self.run)
        self.assertEqual(depth.ready(self.run, "reconcile"), "")
        self.assertIn("waiting for reconcile", depth.ready(self.run, "consensus"))
        with self.assertRaisesRegex(ValueError, "waiting for reconcile"):
            depth.specs(self.run, "consensus")

    def test_a_failed_reconcile_writes_not_run_and_the_stage_continues(self):  # T12
        fx.seed_a01(self.run)
        (r,) = create(self.run, "reconcile")
        jobs.fail(self.run, r, "stub")
        st = depth.status(self.run)
        self.assertEqual(dio.load_dict(self.run / "depth" / "reconcile.json"), {"status": "not run"})
        self.assertIn("consensus", st["ready"])
        self.assertEqual(depth.ready(self.run, "consensus"), "")
        self.assertTrue((self.run / "depth" / "packs" / "all-usable.jsonl").exists())

    def test_theses_directions_and_packs(self):
        fx.seed_a01(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"})
        fx.seed_done(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                     lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})
        fx.write(self.run, "PLAN.md", "# Plan\n## Depth directions\n- else: residential and drywood instead\n")
        depth.specs(self.run, "theses")
        specs = [json.loads(x) for x in (self.run / "jobs" / "depth-theses.jsonl").read_text().splitlines()]
        self.assertEqual([s["direction"] for s in specs], ["else", "defer", "anomaly", "folder-blind"])  # inherited: 4
        by = {s["direction"]: s for s in specs}
        self.assertTrue(by["defer"]["contrarian"])
        self.assertEqual(by["folder-blind"]["pack"], depth.PACK_PUBLIC)
        self.assertEqual(by["else"]["hint"], "residential and drywood instead")
        (self.run / "local" / "prior-ids.json").unlink()
        self.assertEqual(depth.directions(self.run)[0], list(dio.DECISION_DIRECTIONS))
        self.assertEqual(depth.specs(self.run, "inherited")["count"], 0)

    def test_screens_per_card_and_idempotent_creation(self):  # T13: a rerun after a kill creates nothing twice
        fx.seed_a01(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"})
        cons, ths = fx.seed_cards(self.run, ("else", "defer", "anomaly", "folder-blind"))
        fx.seed_done(self.run, "strategist", {"mode": "inherited", "key": "depth:inherited"},
                     lambda j: {f"depth/cards/{j}.json": fx.inherited_card(j, cons)})
        first = create(self.run, "screens")
        self.assertEqual(len(first), 6 * 2)  # six cards, groups a and e (decision)
        before = sorted(p.name for p in (self.run / "jobs").glob("c*.json"))
        self.assertEqual(create(self.run, "screens"), first)
        self.assertEqual(sorted(p.name for p in (self.run / "jobs").glob("c*.json")), before)
        self.assertIn("waiting for sweep2", depth.ready(self.run, "calc"))
        spec = dio.spec(self.run, first[0])
        self.assertEqual((spec["budget"]["firecrawl_searches"], spec["items"]), (0, []))

    def test_discovery_screens_and_the_second_sweep(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d, qtypes=("discovery",), prior=False)
            fx.seed_a01(run)
            fx.seed_done(run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"})
            cons = fx.seed_done(run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                                lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})
            for k in dio.DISCOVERY_DIRECTIONS:
                fx.seed_done(run, "strategist", {"mode": "thesis", "direction": k, "key": f"depth:thesis:{k}"},
                             lambda j, k=k: {f"depth/cards/{j}.json": fx.thesis_card(j, k, cons)})
            out = depth.specs(run, "screens")
            self.assertEqual(out["count"], 6 * 4)  # groups a, b, c, d
            b = [s for s in map(json.loads, Path(out["file"]).read_text().splitlines()) if s["key"].endswith(":b")]
            self.assertEqual(len(b), 6)
            self.assertTrue(all(s["sweep"] and s["families"] == list(dio.SWEEP_FAMILIES) for s in b))
            fx.seed_screen(run, cons, "b", rows=["drywood"], sweep=fx.sweep_block(), queries=fx.sweep_queries())
            sw2 = {s["card"]: s for s in depth.s_sweep2(run, dio.keyed(run))}
            self.assertEqual(sw2[cons]["must_include"], ["openvc", "local-language"])

    def test_a_fix_may_remove_steps_and_directions(self):  # §6.3 fix cap
        fx.seed_a01(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "reconcile", "key": "analyze:reconcile"})
        fx.seed_done(self.run, "judge", {"mode": "consensus", "key": "depth:consensus"},
                     lambda j: {f"depth/cards/{j}.json": fx.consensus_card(j)})
        fx.write(self.run, "PLAN.md", "# Plan\n**Depth off:** anomaly, inherited, deepen\n")
        self.assertEqual(depth.removed(self.run), {"anomaly", "inherited", "deepen"})
        keys = depth.specs(self.run, "theses")["keys"]
        self.assertEqual(keys, ["depth:thesis:else", "depth:thesis:defer", "depth:thesis:folder-blind"])
        self.assertEqual(depth.specs(self.run, "inherited")["count"], 0)

    def test_unverified_premise_rows_go_to_verification_after_the_chain(self):  # gate (e); reviewer 4b
        cons, (th,) = fx.seed_cards(self.run)
        own = f"{fx.seed_screen(self.run, th, 'a', rows=['drywood'])}-001"  # a screen row: no verdict yet
        fx.seed_chain(self.run, cons, th, deltas=[fx.delta("d1", th, rows=(own, "c02-003", "d01-001"))])
        self.assertEqual(depth.premise_unsent(self.run), [own])  # verified and internal rows are left out
        self.assertEqual(depth.status(self.run)["verify_ids"], [own])
        made = jobs.verify_batches(self.run, extra=[own])
        self.assertTrue(made)
        self.assertEqual(depth.premise_unsent(self.run), [])  # sent: a verify job holds it

    def test_retry_specs_only_after_a_failed_answer(self):  # T13
        self.assertEqual(depth.s_retry(self.run, dio.keyed(self.run)), [])
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        r = depth.s_retry(self.run, dio.keyed(self.run))
        self.assertEqual([(s["key"], s["flags"]) for s in r],
                         [("analyze:redteam:retry:1", "referee"), ("analyze:redteam:retry:2", "local")])

    def test_predict_samples_run_once_any_delta_passes_a_whatever_b_and_c(self):  # v1.3 (d)
        cons, (th,) = fx.seed_cards(self.run)
        fx.write(self.run, "PLAN.md", "# Plan\n## Frozen question\n- Decision: enter commercial termite work in 2027, "
                                      "or not.\n- Win condition: two school contracts.\n\n## Key questions\n1. x\n")
        fx.seed_chain(self.run, cons, th, deltas=[fx.delta("d1", th), fx.delta("d2", th, kind="number", change=0.1)])
        self.assertEqual(depth.STEPS["predict"][2], ("chain",))  # after the chain: no referee ruling needed
        fx.seed_referee(self.run, "M3", [fx.ruling("d1", absent=False), fx.ruling("d2", material=False)])
        specs = depth.s_predict(self.run, dio.keyed(self.run))
        self.assertEqual([s["key"] for s in specs], ["depth:predict:1", "depth:predict:2", "depth:predict:3"])
        card = dio.load_dict(self.run / "depth" / "cards" / f"{cons}.json")
        for s in specs:  # only the decision question and the consensus card: never a delta's question or claim
            self.assertEqual(s["consensus_card"], card)  # in the spec: the sample never opens RUN/depth (review M5)
            self.assertNotIn("inputs", s)
            self.assertEqual(s["question"], "- Decision: enter commercial termite work in 2027, or not.\n"
                                            "- Win condition: two school contracts.")
            for d in dio.load_dict(self.run / "depth" / "delta.json")["deltas"]:
                self.assertNotIn(d["question"], json.dumps(s))
                self.assertNotIn(d["claim"], json.dumps(s))
        for n, j in enumerate(fx.seed_predict(self.run, []), 1):  # samples done: predict-match pairs every (a) delta
            self.assertEqual(dio.keyed(self.run)[f"depth:predict:{n}"], j)
        (pm,) = depth.s_predict_match(self.run, dio.keyed(self.run))
        samples = [dio.keyed(self.run)[f"depth:predict:{n}"] for n in (1, 2, 3)]
        self.assertEqual(pm["pairs"], [{"delta": d, "sample": s} for d in ("d1", "d2") for s in samples])

    def test_predict_is_refused_without_a_decision_question(self):  # review M8
        cons, (th, *_) = fx.seed_cards(self.run, ("else", "defer", "anomaly"))  # every quorum met
        fx.seed_rank(self.run, [[], []])
        fx.seed_chain(self.run, cons, th)
        with mock.patch.object(depth, "settled", return_value=True):  # the recipe before the chain, done
            self.assertIn("no decision question", depth.ready(self.run, "predict"))  # no Frozen question, no brief
            fx.write(self.run, "BRIEF.md", "# Brief\n- **Decision this research feeds:** enter commercial work?\n")
            self.assertEqual(depth.ready(self.run, "predict"), "")

    def test_an_empty_frozen_question_section_is_an_error_not_a_silent_brief(self):
        # Run 2026-11-25: the frozen-question block kept its own `## ` heading, so the section was empty and the predict
        # samples were silently asked BRIEF.md instead
        fx.write(self.run, "BRIEF.md", "# Brief\n- **Decision this research feeds:** enter commercial work?\n")
        fx.write(self.run, "PLAN.md", "# Plan\n## Frozen question\n## Decision (frozen 2026-11-25)\n- Enter in 2027?\n")
        with self.assertRaisesRegex(ValueError, "Frozen question section is empty"):
            depth.decision_question(self.run)
        cons, (th, *_) = fx.seed_cards(self.run, ("else", "defer", "anomaly"))
        fx.seed_rank(self.run, [[], []])
        fx.seed_chain(self.run, cons, th)
        with mock.patch.object(depth, "settled", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            depth.main(["specs", str(self.run), "predict", "--out", str(self.run / "specs.jsonl")])
        self.assertIn("Frozen question section is empty", str(cm.exception.code))  # the CLI reports it, exit 1
        fx.write(self.run, "PLAN.md", "# Plan\n## Key questions\n1. x\n")  # no section at all: BRIEF.md, as before
        self.assertIn("enter commercial work?", depth.decision_question(self.run))

    def test_a_failed_predict_sample_is_sent_back_once(self):  # review M6: one failure would zero (d) for all
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th)
        ok = fx.seed_predict(self.run, [], stated=(False, False))
        bad = fx.seed_failed(self.run, "redteam", {"mode": "predict", "key": "depth:predict:3", "question": "q"})
        keys = dio.keyed(self.run)
        self.assertEqual(depth.predict_retry(self.run, keys), [bad])
        self.assertEqual(dio.job_state(self.run, bad), "pending")
        self.assertTrue(any(h.startswith(depth.RT_SENT_BACK.replace("depth red team", "predict sample"))
                            for h in dio.spec(self.run, bad)["hints"]))
        self.assertEqual([dio.job_state(self.run, j) for j in ok], ["complete", "complete"])
        jobs.fail(self.run, bad, "stub: failed again")
        self.assertEqual(depth.predict_retry(self.run, dio.keyed(self.run)), [])  # spent: it stays failed
        self.assertEqual(dio.job_state(self.run, bad), "failed")

    def test_no_predict_samples_when_no_delta_passes_a(self):
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th, deltas=[fx.delta("d1", th, origin="redteam")])
        self.assertEqual(depth.s_predict(self.run, dio.keyed(self.run)), [])

    def test_the_predict_question_falls_back_to_the_brief(self):
        cons, (th,) = fx.seed_cards(self.run)
        fx.write(self.run, "BRIEF.md", "# Brief\n- **Decision this research feeds:** enter commercial work?\n")
        fx.seed_chain(self.run, cons, th)
        (s, *_) = depth.s_predict(self.run, dio.keyed(self.run))
        self.assertEqual(s["question"], "# Brief\n- **Decision this research feeds:** enter commercial work?")

    def test_m3_reads_the_consensus_card_never_the_chain(self):  # v1.3 (b)
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th)
        refs = {s["failure_mode"]: s["inputs"] for s in depth.s_referees(self.run, dio.keyed(self.run))}
        self.assertEqual(refs["M3"], [f"depth/cards/{cons}.json", "depth/delta.json", "depth/selection.json"])
        self.assertEqual(refs["M3"], fx.referee_inputs(self.run, "M3"))
        self.assertEqual(refs["M4"], ["depth/chain.json", "depth/delta.json", "depth/selection.json"])

    def test_a_skipped_stage_refuses_the_steps_after_it(self):
        fx.seed_cards(self.run, ("else", "defer"))
        fx.seed_failed(self.run, "strategist", {"mode": "thesis", "direction": "anomaly", "key": "depth:thesis:anomaly"})
        self.assertIn("the depth stage was skipped", depth.ready(self.run, "screens"))
        st = depth.status(self.run)
        self.assertEqual(st["quorum"], "skipped")
        self.assertIn("depth stage skipped", st["fix_list"][0])
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "C"})
        self.assertTrue(depth.status(self.run)["void"])


class StatusTest(unittest.TestCase):
    def test_status_writes_the_same_files_twice(self):  # T16
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            cons, th = fx.credited_stage(run)
            fx.seed_done(run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
            st = depth.status(run)
            names = ("hits.json", "flags.json", "gate.json", "swap.json", "chain-bare.json")
            first = {n: (run / "depth" / n).read_bytes() for n in names}
            depth.status(run)
            self.assertEqual({n: (run / "depth" / n).read_bytes() for n in names}, first)
            self.assertEqual((st["credited"], st["consumption"], st["memo_first_line"]), (["d1"], "consumed", None))
            self.assertEqual(st["lead"], cons)
            fx.seed_failed(run, "redteam", {"mode": "referee", "failure_mode": "M6", "key": "referee:M6"})
            self.assertEqual(depth.status(run)["not_run"], ["referee:M6"])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as e:
                depth.main(["specs", str(run), "consensus"])
            self.assertIn("not ready: waiting for reconcile", str(e.exception))
            with contextlib.redirect_stdout(buf):
                depth.main(["status", str(run)])
            self.assertIn('"quorum": "pending"', buf.getvalue())


def major(target, rows=("c02-002",)):
    return {"rank": 1, "target": target, "claim": "fails", "rows": list(rows)}


def thesis(run, direction, cons, **extra):
    """A thesis job validated as mark-done does: (job ID, ok, reason)."""
    return fx.finish(run, "strategist", {"mode": "thesis", "direction": direction, "key": f"depth:thesis:{direction}"},
                     lambda j: {f"depth/cards/{j}.json": fx.thesis_card(j, direction, cons, **extra)})


class RunCase(unittest.TestCase):
    """A fresh decision run, with helpers to skip the stage and to seed grades."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def skip_stage(self):
        fx.seed_cards(self.run, ("else", "defer"))
        fx.seed_failed(self.run, "strategist", {"mode": "thesis", "direction": "anomaly", "key": "depth:thesis:anomaly"})

    def grade(self, *fails, deliverable="deliverables/memo.md"):
        return fx.seed_done(self.run, "grade", {"deliverable": deliverable},
                            lambda j: {f"verification/{j}.grade.json": {"pass": False, "items": [], "resolve_clean": True,
                                                                        "failures": list(fails)}})


class ReviewTest(RunCase):
    """What the Task 2-8 reviews left for depth.py (numbered as in the Task 9 dispatch)."""

    # 1. thesis direction per run
    def test_1_a_decision_run_takes_only_decision_directions(self):
        cons, _ = fx.seed_cards(self.run, ())
        jid, ok, why = thesis(self.run, "demand-pull", cons)
        self.assertFalse(ok)
        self.assertIn("one of else, defer, contrarian, anomaly, folder-blind in a decision run", why)
        self.assertIn("in a decision run (spec has 'demand-pull')", depth.check_card(self.run, jid)[0])
        _, ok, why = thesis(self.run, "anomaly", cons)
        self.assertTrue(ok, why)

    def test_1_a_discovery_run_takes_only_discovery_directions(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d, qtypes=("discovery",))
            cons, _ = fx.seed_cards(run, ())
            _, ok, why = thesis(run, "else", cons, **fx.discovery_extras())
            self.assertFalse(ok)
            self.assertIn("one of capability-push, demand-pull, incumbent-gap, regulated-vertical, anomaly in a "
                          "discovery run", why)
            _, ok, why = thesis(run, "demand-pull", cons, **fx.discovery_extras())
            self.assertTrue(ok, why)

    # 2. launch and status gating
    def test_2_write_and_grade_wait_while_consumption_is_pending_or_retry_due(self):
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md", "fix_list": [], "key": "write:1"})
        self.assertIn("consumption pending", depth.status(self.run)["write_hold"])
        self.assertIn(w, jobs.launchable(self.run)["held"])
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        self.assertIn("consumption retry-due", depth.status(self.run)["write_hold"])
        self.assertIn(w, jobs.launchable(self.run)["held"])
        for n in (1, 2):
            fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": f"analyze:redteam:retry:{n}"})
        self.assertEqual(depth.status(self.run)["write_hold"], "")
        self.assertIn(w, jobs.launchable(self.run)["launch"])

    def test_2_a_grade_waits_too_and_void_holds_it(self):
        g = jobs.new_job(self.run, "grade", {"deliverable": "deliverables/memo.md"})
        self.assertIn(g, jobs.launchable(self.run)["held"])
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        self.assertIn(g, jobs.launchable(self.run)["launch"])
        dio.dump(self.run / "depth" / "void.json", {"reason": "stub"})
        self.assertIn(g, jobs.launchable(self.run)["held"])
        self.assertIn("void", depth.status(self.run)["write_hold"])

    def test_2_a_run_without_the_depth_flag_never_holds_its_writer(self):
        plan = json.loads((self.run / "plan.json").read_text())
        del plan["depth"]
        fx.write(self.run, "plan.json", plan)
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md", "fix_list": []})
        self.assertIn(w, jobs.launchable(self.run)["launch"])
        self.assertEqual(dio.spec(self.run, w)["fix_list"], [])

    # 3. a skipped quorum
    def test_3_an_owner_run_with_a_skipped_stage_writes_with_the_skip_in_its_fix_list(self):
        self.skip_stage()
        st = depth.status(self.run)
        line = "depth stage skipped: theses: 2 complete, below the quorum of 3"
        self.assertTrue(st["fix_list"][0].startswith(line), st["fix_list"])
        self.assertEqual((st["write_hold"], st["void"]), ("", False))
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md", "fix_list": ["x"], "key": "write:1"})
        self.assertEqual(dio.spec(self.run, w)["fix_list"], ["x", st["fix_list"][0]])
        self.assertIn(w, jobs.launchable(self.run)["launch"])

    def test_3_a_trial_with_a_skipped_stage_is_void_before_any_grade(self):
        dio.dump(self.run / "depth" / "arm.json", {"trial": True, "arm": "C"})
        self.skip_stage()
        g = jobs.new_job(self.run, "grade", {"deliverable": "deliverables/memo.md"})
        self.assertIn(g, jobs.launchable(self.run)["held"])  # launchable voids it: no status call needed first
        self.assertIn("stage skipped", dio.load_dict(self.run / "depth" / "void.json")["reason"])
        st = depth.status(self.run)
        self.assertTrue(st["void"])
        self.assertEqual(st["fix_list"], [])
        self.assertIn("void", depth.ready(self.run, "screens"))

    # 4. one fix round for depth failures, then the memo ships with residue
    def test_4_a_depth_failure_gets_one_fix_round_then_ships_with_residue(self):
        self.assertEqual(depth.status(self.run)["depth_fix"], {"round": False, "ship": False, "residue": []})
        note = {"item": "depth", "kind": "writing", "severity": "critical", "note": "d1 is not argued"}
        self.grade(note)
        self.assertEqual(depth.status(self.run)["depth_fix"], {"round": True, "ship": False, "residue": []})
        self.grade(note)
        fix = depth.status(self.run)["depth_fix"]
        self.assertEqual((fix["round"], fix["ship"]), (False, True))
        self.assertEqual(fix["residue"], ["depth check failed after its one fix round (writing): d1 is not argued"])
        self.grade(note, {"item": "K03", "kind": "evidence", "severity": "critical", "note": "no source"})
        fix = depth.status(self.run)["depth_fix"]
        self.assertEqual((fix["round"], fix["ship"], len(fix["residue"])), (False, False, 1))  # K03 still routes

    # 5. depth.py memo
    def test_5_memo_prints_what_memo_problems_reports(self):
        memo = self.run / "deliverables" / "memo.md"
        memo.write_text("# Memo\n## Answer\nEnter commercial work.\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as e:
            depth.main(["memo", str(self.run), str(memo)])
        self.assertEqual(e.exception.code, 1)
        self.assertEqual(json.loads(buf.getvalue())["problems"], depth_memo.memo_problems(self.run, memo))
        self.assertIn("depth stage not settled", buf.getvalue())
        fx.credited_stage(self.run)
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        memo.write_text("# Memo\n## Answer\n[delta:d1] Drywood growth outweighs commercial size [c02-003].\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as e:
            depth.main(["memo", str(self.run), "deliverables/memo.md"])  # relative to the run, as the grader passes it
        self.assertEqual((e.exception.code, json.loads(buf.getvalue())), (0, {"problems": []}))
        with self.assertRaises(SystemExit) as e:
            depth.main(["memo", str(self.run), "deliverables/none.md"])
        self.assertIn("memo not found", str(e.exception))

    # 6. a promoted card gets its second sweep (discovery runs only: decision runs have no sweeps)
    def promote(self, run):
        cons, (t1, t2, t3) = fx.seed_cards(run, ("else", "defer", "contrarian"))
        dio.dump(run / "depth" / "selection.json", {
            "top": t1, "slot": t2, "consensus": cons, "order": [t1, t2, t3, cons],
            "scores": {c: {"score": [3, 1]} for c in (t1, t2, t3, cons)}})
        fx.seed_referee(run, "M4", majors=[major(t1)])
        fx.seed_referee(run, "M6", majors=[major(t2)])
        return cons, t1, t2, t3

    def test_6_a_decision_run_creates_no_sweep_for_a_promoted_card(self):
        *_, t3 = self.promote(self.run)
        st = depth.status(self.run)
        self.assertEqual(depth_gate.swap(self.run)["promoted"], t3)
        self.assertIsNone(st["promoted_sweep"])
        self.assertFalse(any(k.startswith("sweep2:") for k in dio.keyed(self.run)))

    def test_6_a_discovery_run_reuses_the_promoted_cards_second_sweep(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d, qtypes=("discovery",))
            cons, t1, t2, t3 = self.promote(run)
            sweeps = {c: fx.seed_screen(run, c, "sweep2", sweep=fx.sweep_block()) for c in (t1, t2, t3)}
            before = sorted(jobs.all_ids(run))
            self.assertEqual(depth.status(run)["promoted_sweep"], sweeps[t3])
            self.assertEqual(sorted(jobs.all_ids(run)), before)

    def test_6_a_discovery_run_creates_a_missing_promoted_sweep_once(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d, qtypes=("discovery",))
            cons, t1, t2, t3 = self.promote(run)
            st = depth.status(run)
            keys = dio.keyed(run)
            self.assertEqual(st["promoted_sweep"], keys[f"sweep2:{t3}"])
            spec = dio.spec(run, keys[f"sweep2:{t3}"])
            self.assertEqual((spec["type"], spec["card"], spec["group"], spec["sweep"], spec["must_include"]),
                             ("collect", t3, "sweep2", True, list(dio.SWEEP_FAMILIES)))
            depth.status(run)
            self.assertEqual(sum(k.startswith("sweep2:") for k in dio.keyed(run)), 1)

    def test_6_no_promotion_no_sweep(self):
        fx.credited_stage(self.run)
        self.assertIsNone(depth.status(self.run)["promoted_sweep"])
        self.assertFalse(any(k.startswith("sweep2:") for k in dio.keyed(self.run)))

    # 7. predict-sample keys
    def test_7_predict_sample_keys_are_the_ones_gate_d_reads(self):
        cons, th = fx.credited_stage(self.run)
        keys = dio.keyed(self.run)
        made = [s["key"] for s in depth.s_predict(self.run, keys)]
        self.assertEqual(made, [f"depth:predict:{n}" for n in (1, 2, 3)])
        self.assertTrue(all(k in keys for k in made))
        self.assertTrue(depth_gate.gate(self.run, keys=keys)[0]["conditions"]["d"])
        (pm,) = depth.s_predict_match(self.run, keys)
        self.assertEqual(pm["pairs"], [{"delta": "d1", "sample": keys[k]} for k in made])

    # 8. local: and flag: keys
    def test_8_local_and_flag_keys_carry_the_prefixes_built_on_reads(self):
        fx.seed_done(self.run, "analyze", {"mode": "extract", "key": "depth:extract", "xlsx": False},
                     {"depth/extract.json": {"urls": [{"url": "https://stats.example/t", "why": "notes"}], "claims": []}})
        cons, (th,) = fx.seed_cards(self.run)
        fx.seed_chain(self.run, cons, th, assumptions=[fx.assumption()])
        keys = dio.keyed(self.run)
        local = depth.s_local(self.run, keys)
        flag = depth.s_flags(self.run, keys)
        self.assertTrue(local and all(s["key"].startswith("local:") for s in local))
        self.assertEqual([s["key"] for s in flag], [f"flag:{th}:A1"])
        for n, s in enumerate(local + flag, 1):
            fx.seed_done(self.run, "collect", s, lambda j: {f"evidence/{j}.jsonl": json.dumps(
                fx.row(f"{j}-001", *fx.SCREEN_ROWS["spend"], "screen")) + "\n"})
        merge.merge(self.run)
        led = dio.ledger(self.run)
        on = set(jobs.built_on(self.run, led))
        made = {j for k, j in dio.keyed(self.run).items() if k.startswith(("local:", "flag:"))}
        self.assertEqual(len(made), 2)
        self.assertTrue(all(f"{j}-001" in on for j in made))

    # 9. a corrupt selection.json
    def test_9_a_corrupt_selection_is_a_status_error_not_a_traceback(self):
        (self.run / "depth" / "selection.json").write_text("not json")
        with self.assertRaises(SystemExit) as e:
            depth.main(["status", str(self.run)])
        self.assertIn("status error: selection.json is unreadable", str(e.exception))


class FixRound1Test(RunCase):
    """Task 9 review, fix round 1 (conductor rulings)."""
    UNFIX = {"item": "depth", "kind": "unfixable", "severity": "critical", "note": "zero credited departures"}
    WRITE = {"item": "depth", "kind": "writing", "severity": "critical", "note": "d1 is not argued"}

    def test_r1_an_unfixable_depth_failure_gets_no_round_and_ships_with_residue(self):
        self.grade(self.UNFIX)
        self.assertEqual(depth.status(self.run)["depth_fix"], {
            "round": False, "ship": True,
            "residue": ["depth check failed, unfixable (no fix round): zero credited departures"]})

    def test_r1_writing_and_unfixable_mixed(self):
        self.grade(self.WRITE, self.UNFIX)
        self.assertEqual(depth.status(self.run)["depth_fix"], {
            "round": True, "ship": False,
            "residue": ["depth check failed, unfixable (no fix round): zero credited departures"]})
        self.grade(self.WRITE, self.UNFIX)
        self.assertEqual(depth.status(self.run)["depth_fix"], {
            "round": False, "ship": True,
            "residue": ["depth check failed, unfixable (no fix round): zero credited departures",
                        "depth check failed after its one fix round (writing): d1 is not argued"]})

    def test_r5_only_grades_of_the_memo_count(self):
        self.grade(self.WRITE, deliverable="deliverables/other.md")
        self.grade(self.WRITE)
        self.assertTrue(depth.status(self.run)["depth_fix"]["round"])
        self.grade(self.WRITE, deliverable="deliverables/other.md")
        self.assertTrue(depth.status(self.run)["depth_fix"]["round"])

    def test_r3_a_premise_row_verify_batches_never_batches_blocks_nothing(self):  # the reviewer's probe_inference.py
        cons, (th, _, _) = fx.seed_cards(self.run, ("else", "defer", "anomaly"))
        for n in (1, 2, 3):
            fx.seed_done(self.run, "judge", {"mode": "depth-rank", "key": f"depth-rank:{n}"})

        def files(j):
            r = fx.row(f"{j}-001", *fx.SCREEN_ROWS["drywood"], "screen", typ="INFERENCE")
            bad = fx.row(f"{j}-002", "a quote not in the snapshot", 1, "x", "this quote is nowhere in the source", "s")
            return {f"evidence/{j}.jsonl": json.dumps(r) + "\n" + json.dumps(bad) + "\n"}
        j = fx.seed_done(self.run, "collect", {"question": "screen", "key": f"screen:{th}:a", "card": th, "group": "a"},
                         files)
        merge.merge(self.run)
        led = dio.ledger(self.run)
        self.assertEqual((led[f"{j}-001"]["type"], dio.usable(led, f"{j}-002")), ("INFERENCE", False))
        fx.seed_chain(self.run, cons, th, deltas=[fx.delta("d1", th, rows=(f"{j}-001", f"{j}-002", "c02-003"))])
        self.assertEqual(jobs.verify_batches(self.run, extra=[f"{j}-001", f"{j}-002"]), [])
        self.assertEqual(depth.premise_unsent(self.run), [])
        with mock.patch.object(depth, "settled", lambda *a, **k: True):
            self.assertEqual(depth.ready(self.run, "redteam"), "")

    def test_r4_a_pending_writer_picks_up_the_not_consumed_line_before_it_launches(self):
        w = jobs.new_job(self.run, "write", {"deliverable": "deliverables/memo.md", "fix_list": ["x"],
                                             "key": "write:1"})
        self.assertEqual(dio.spec(self.run, w)["fix_list"], ["x"])  # consumption pending: no depth line yet
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam"})
        fx.seed_done(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:1"})
        fx.seed_failed(self.run, "analyze", {"mode": "depth-answer", "key": "analyze:redteam:retry:2"})
        self.assertIn(w, jobs.launchable(self.run)["launch"])  # not-consumed: an owner run writes
        want = ["x", depth.NOT_CONSUMED_FIX]
        self.assertEqual(dio.spec(self.run, w)["fix_list"], want)
        raw = (self.run / "jobs" / f"{w}.json").read_bytes()
        jobs.launchable(self.run)
        self.assertEqual((self.run / "jobs" / f"{w}.json").read_bytes(), raw)  # idempotent: no rewrite

if __name__ == "__main__":
    unittest.main()
