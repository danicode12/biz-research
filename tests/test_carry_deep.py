"""carry --deep and --frozen on a small synthetic run (blueprint §4); the real-folder checks are test_carry_real.py."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import manifest
import merge
import prior
import run_init
import usage
from carry_fixture import finished_run
from common import prior_ids, read_jsonl


class CarryDeepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"

    def tearDown(self):
        self.tmp.cleanup()

    def test_deep_carry_moves_engine_state_prefixes_items_and_lists_prior_ids(self):
        out = run_init.carry(self.new, self.old, deep=True)
        self.assertEqual(out["deep"]["prior_rows"], 2)
        for f in ("waves.jsonl", "stoprule.jsonl", "coverage.json", "checklist.json", "plan.json", "merge-summary.json"):
            self.assertTrue((self.new / "prior" / f).is_file(), f)
        for f in ("waves.jsonl", "coverage.json", "checklist.json", "plan.json", "verification/merge-summary.json"):
            self.assertFalse((self.new / f).exists(), f)
        self.assertEqual([r["item"] for r in read_jsonl(self.new / "evidence" / "c01.jsonl")], ["prior:K03", ""])
        self.assertEqual([r["item"] for r in merge.load_rows(self.new)], ["prior:K03", ""])
        ids = prior_ids(self.new)
        self.assertEqual((ids["source"], ids["rows"], ids["jobs"]), ("2026-11-10-old", ["c01-001", "c01-002"], ["a01", "c01"]))
        man = json.loads((self.new / "local" / "manifest.json").read_text())
        self.assertEqual(man["items"], [{"id": "prior", "class": "P", "source": "2026-11-10-old", "path": "prior/"}])
        last = read_jsonl(self.new / "log.jsonl")[-1]
        self.assertEqual((last["event"], last["mode"], last["next"]), ("carry", "deep", "2: plan"))
        self.assertNotIn("frozen", last)
        self.assertFalse((self.new / "stop.json").exists())
        self.assertEqual(jobs.new_job(self.new, "collect", {"question": "q"}), "c02")
        self.assertEqual((self.old / "evidence" / "c01.jsonl").read_text().count('"item": "K03"'), 1)  # source untouched

    def test_an_unreadable_source_manifest_stops_carry_deep_and_is_never_replaced(self):  # T8 fix round 1
        man = self.old / "local" / "manifest.json"
        man.parent.mkdir()
        for text in ('{"items": [{"id": "notes", "class": "N", "path": "local/notes.md",}]}',
                     '{"items": [{"id": "notes", "class": "N", "path": "local/notes.md"}, 3]}', '[]', ''):
            with self.subTest(text=text):
                man.write_text(text)
                with self.assertRaisesRegex(ValueError, "local/manifest.json is unreadable"):
                    run_init.carry(self.new, self.old, deep=True)
                self.assertEqual(man.read_text(), text)
                self.assertFalse(self.new.exists())
                with self.assertRaises(SystemExit) as e, unittest.mock.patch("sys.stdout"):
                    run_init.main(["carry", str(self.new), "--from", str(self.old), "--deep"])
                self.assertIn("local/manifest.json is unreadable", str(e.exception.code))
                self.assertTrue(str(e.exception.code).startswith("error: "))
                self.assertEqual(man.read_text(), text)

    def test_add_manifest_item_never_replaces_an_unreadable_manifest(self):
        man = self.new / "local" / "manifest.json"
        man.parent.mkdir(parents=True)
        for text in ('{"items": [}', '{"items": [{"id": "pnl", "class": "C", "path": "x"}, "y"]}'):
            with self.subTest(text=text):
                man.write_text(text)
                with self.assertRaisesRegex(ValueError, "local/manifest.json is unreadable"):
                    prior.add_manifest_item(self.new, self.old)
                self.assertEqual(man.read_text(), text)

    def test_carry_deep_keeps_the_source_manifest_items(self):
        man = self.old / "local" / "manifest.json"
        man.parent.mkdir()
        items = [{"id": "notes", "class": "N", "path": "local/notes.md"},
                 {"id": "pnl", "class": "C", "path": "local/pnl.xlsx", "confidential": True},
                 {"id": "prior", "class": "P", "source": "older", "path": "prior/", "confidential": True}]
        man.write_text(json.dumps({"items": items}))
        run_init.carry(self.new, self.old, deep=True)
        got = json.loads((self.new / "local" / "manifest.json").read_text())["items"]
        self.assertEqual(got, items[:2] + [{**items[2], "id": "prior-older"},  # the owner's flag survives
                                           {"id": "prior", "class": "P", "source": "2026-11-10-old", "path": "prior/"}])
        self.assertIn("prior-older", manifest.confidential(self.new))
        self.assertEqual(json.loads(man.read_text())["items"], items)  # the source is untouched

    def test_a_flagged_prior_item_is_kept_under_its_own_id_and_an_unflagged_one_is_replaced(self):  # fix round 2
        man = self.old / "local" / "manifest.json"
        man.parent.mkdir()
        new_prior = {"id": "prior", "class": "P", "source": "2026-11-10-old", "path": "prior/"}
        cases = [({"confidential": True}, True), ({"confidential": "true"}, True), ({"confidential": "false"}, True),
                 ({"confidential": None}, True), ({"confidential": 0}, True), ({"confidential": False}, False), ({}, False)]
        for n, (flag, kept) in enumerate(cases):
            with self.subTest(flag=flag):
                new = Path(self.tmp.name) / "dst" / "research" / f"2026-11-24-n{n}"
                old_prior = {"id": "prior", "class": "P", "source": "older", "path": "prior/", **flag}
                man.write_text(json.dumps({"items": [old_prior]}))
                run_init.carry(new, self.old, deep=True)
                got = manifest.load(new)
                self.assertEqual(got, ([{**old_prior, "id": "prior-older"}] if kept else []) + [new_prior])
                self.assertEqual("prior-older" in manifest.confidential(new), kept)

    def test_a_kept_prior_item_without_a_source_takes_the_carried_run_name(self):
        man = self.old / "local" / "manifest.json"
        man.parent.mkdir()
        man.write_text(json.dumps({"items": [{"id": "prior", "class": "P", "path": "prior/", "confidential": True},
                                             {"id": "prior-2026-11-10-old", "class": "N", "path": "x"}]}))
        run_init.carry(self.new, self.old, deep=True)
        ids = [i["id"] for i in manifest.load(self.new)]
        self.assertEqual(ids, ["prior-2026-11-10-old", "prior-2026-11-10-old-2", "prior"])
        self.assertIn("prior-2026-11-10-old-2", manifest.confidential(self.new))

    def test_a_plain_carry_cli_raises_its_own_errors_as_before(self):  # fix round 2: only --deep is wrapped
        run_init.carry(self.new, self.old)
        with self.assertRaisesRegex(ValueError, "already exists"), unittest.mock.patch("sys.stdout"):
            run_init.main(["carry", str(self.new), "--from", str(self.old)])

    def test_frozen_without_deep_on_the_cli_exits_1_with_an_error_line(self):  # final review T11-5
        import subprocess
        script = Path(run_init.__file__)
        out = subprocess.run([sys.executable, str(script), "carry", str(self.new), "--from", str(self.old), "--frozen"],
                             capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (1, "", "error: --frozen needs --deep\n"))
        self.assertFalse(self.new.exists())

    def test_status_counts_only_this_runs_jobs_and_firecrawl_spend(self):  # final review: prior jobs are the source's
        import status
        (self.old / "jobs" / "c01.result.json").write_text(json.dumps(
            {"status": "complete", "counts": {"firecrawl_searches": 7, "firecrawl_scrapes": 9}}))
        run_init.carry(self.new, self.old, deep=True)
        c = jobs.new_job(self.new, "collect", {"question": "q"})
        (self.new / "jobs" / f"{c}.result.json").write_text(json.dumps({"counts": {"firecrawl_searches": 1}}))
        self.assertEqual(status.firecrawl_spend(self.new)[:2], (1, 0))
        js = jobs.summary(self.new)
        self.assertEqual((js["total"], js["done"], js["pending"], js["prior"]), (1, 0, 1, 2))
        text = status.render(self.new).read_text()
        self.assertIn("- total 1 · done 0 · pending 1 · failed 0", text)
        self.assertIn("prior jobs carried from 2026-11-10-old: 2 (not counted above)", text)
        self.assertNotIn("prior", json.dumps(jobs.summary(self.old)))  # a run without a deep carry: the baseline shape

    def test_mark_launch_marks_every_job_of_a_deep_carry(self):  # final review: the cards stay baseline bytes
        import status
        run_init.carry(self.new, self.old, deep=True)
        c = jobs.new_job(self.new, "collect", {"question": "q"})
        w = jobs.new_job(self.new, "write", {})
        (self.new / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c, w], "trimmed": 0, "held": []}))
        self.assertEqual(status.mark_launch(self.new)["jobs"], [{"id": c, "carry": "deep"}, {"id": w, "carry": "deep"}])
        plain = self.new.parent / "2026-11-24-plain"
        run_init.carry(plain, self.old)
        c = jobs.new_job(plain, "collect", {"question": "q"})
        (plain / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c], "trimmed": 0, "held": []}))
        self.assertEqual(status.mark_launch(plain)["jobs"], [{"id": c}])  # a plain carry: the baseline args

    def test_a_second_merge_keeps_the_prefixed_items(self):
        run_init.carry(self.new, self.old, deep=True)
        merge.merge(self.new)
        self.assertEqual({r["id"]: r["item"] for r in merge.load_rows(self.new)}["c01-001"], "prior:K03")
        self.assertIn("prior:K03", (self.new / "ledger.csv").read_text())

    def test_the_kb_index_line_and_lessons_section_are_copied_with_labels(self):
        run_init.carry(self.new, self.old, deep=True)
        kb = self.new.parent / "_kb"
        self.assertIn("- (carried from 2026-11-10-old) 2026-11-10 · 2026-11-10-old · Is it big? · yes",
                      (kb / "index.md").read_text())
        self.assertNotIn("other", (kb / "index.md").read_text())
        les = (kb / "LESSONS.md").read_text()
        self.assertIn("## 2026-11-10 old (Deep) (carried from 2026-11-10-old)\n- Census API needs a key.", les)
        self.assertNotIn("not this one", les)
        self.assertEqual(prior.copy_kb(self.new, self.old), {"index": 0, "lessons": 0})  # a second copy adds nothing

    def test_frozen_writes_stop_json_and_needs_deep(self):
        with self.assertRaisesRegex(ValueError, "--frozen needs --deep"):
            run_init.carry(self.new, self.old, frozen=True)
        self.assertFalse(self.new.exists())
        run_init.carry(self.new, self.old, deep=True, frozen=True)
        stop = json.loads((self.new / "stop.json").read_text())
        self.assertEqual((stop["fired"], stop["rule"], stop["gaps"], stop["skipped"]), ("frozen", "frozen", [], []))
        self.assertNotIn("no verification", stop["reason"])  # final review T11-1: §4's targeted collects still verify
        self.assertIn("§4", stop["reason"])
        self.assertTrue(read_jsonl(self.new / "log.jsonl")[-1]["frozen"])

    def test_a_plain_carry_is_unchanged(self):
        run_init.carry(self.new, self.old)
        self.assertFalse((self.new / "local").exists())
        self.assertTrue((self.new / "waves.jsonl").exists())
        self.assertEqual(read_jsonl(self.new / "log.jsonl")[-1]["next"], "analysis-campaign 0.2: brief and plan")


class CarryDeepPendingSourceTest(unittest.TestCase):  # review: a source job left pending is failed, never relaunched
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        (self.old / "jobs" / "c02.json").write_text(json.dumps({"id": "c02", "type": "collect", "items": ["K03"]}))
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_pending_source_job_is_carried_as_failed(self):
        spec = (self.old / "jobs" / "c02.json").read_bytes()
        run_init.carry(self.new, self.old, deep=True)
        self.assertEqual(prior_ids(self.new)["jobs"], ["a01", "c01", "c02"])
        self.assertTrue(jobs.is_failed(self.new, "c02"))
        self.assertEqual((self.new / "jobs" / "c02.failed").read_text().split("\n", 1)[1],
                         "not carried: pending in 2026-11-10-old")
        self.assertTrue(jobs.is_done(self.new, "c01") and jobs.is_done(self.new, "a01"))
        self.assertEqual((self.new / "jobs" / "c02.json").read_bytes(), spec)  # the spec itself is not edited
        self.assertEqual(jobs.pending(self.new), [])
        self.assertEqual(jobs.launchable(self.new)["launch"], [])
        self.assertFalse((self.old / "jobs" / "c02.failed").exists())  # the source run is untouched


class PriorReadersTest(unittest.TestCase):  # the T1 "Use" checks on the synthetic run (they always run)
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"
        run_init.carry(self.new, self.old, deep=True)
        merge.merge(self.new)

    def tearDown(self):
        self.tmp.cleanup()

    def test_packs_selector_and_cited_rows(self):
        import stoprule
        self.assertEqual(prior.usable(self.new), ["c01-001"])
        self.assertEqual(prior.public(self.new), [])
        self.assertEqual(prior.reconcile_rows(self.new), ["c01-001", "c01-002"])
        self.assertEqual(prior.cited(self.new, ["see [c01-001] and [c09-001]"]), ["c01-001"])
        self.assertEqual(set(stoprule.live_specs(self.new)), set())

    def test_launchable_never_launches_a_prior_job(self):
        (self.new / "jobs" / "c01.done").unlink()  # a prior job that reads as pending (a hand edit, an old bug)
        self.assertIn("c01", jobs.pending(self.new))
        c = jobs.new_job(self.new, "collect", {"question": "q", "items": ["K03"]})
        self.assertEqual(jobs.launchable(self.new)["launch"], [c])

    def test_prior_rows_are_not_load_bearing_until_cited(self):
        self.assertEqual(jobs.verify_batches(self.new), [])
        made = jobs.verify_batches(self.new, extra=prior.cited(self.new, ["[c01-001]"]))
        self.assertEqual(json.loads((self.new / "jobs" / f"{made[0]}.json").read_text())["claims"], ["c01-001"])


class ResumeAfterCarryTest(unittest.TestCase):  # T13: resume after carry ignores the source run's log lines
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = finished_run(self.tmp.name)
        self.new = Path(self.tmp.name) / "dst" / "research" / "2026-11-24-new"

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_source_approval_and_stage_lines_never_count(self):
        import status
        run_init.carry(self.new, self.old, deep=True)
        self.assertEqual(status.resume_point(self.new)["step"], "plan")  # the source's approval and "done" are ignored
        status.log(self.new, "approval", "plan approved")  # an approval logged without a Next
        self.assertEqual(status.resume_point(self.new)["step"], "engine 2: wave loop")  # not the source's "analyzed"
        status.log(self.new, "stage", "verified")
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: analyze")
        status.log(self.new, "wave", "wave 3 done", "engine 4.1: verify the analysis inputs")
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: verify the analysis inputs")

    def test_a_frozen_run_never_resumes_into_collection_or_verification(self):
        import status
        run_init.carry(self.new, self.old, deep=True, frozen=True)
        status.log(self.new, "approval", "plan approved", "engine 1: before the first wave")
        self.assertEqual(status.resume_point(self.new)["step"], "engine 1: before the first wave")
        for nxt in ("engine 2: wave loop", "engine 3.5: verification waves",
                    "engine: verification (references/engine.md, Verification)"):
            status.log(self.new, "stage", "engine ready", nxt)
            self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: analyze", nxt)
        status.log(self.new, "stage", "analyzed", "engine 4.2: red team")
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.2: red team")

    def test_a_pause_wrapping_a_skipped_step_still_resumes_at_analyze(self):
        import status
        run_init.carry(self.new, self.old, deep=True, frozen=True)
        status.log(self.new, "approval", "plan approved", "engine 1: before the first wave")
        status.log(self.new, "stage", "engine ready", "engine 2: wave loop")
        usage.pause(self.new, owner=True)
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: analyze")
        usage.resume(self.new)
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: analyze")
        status.log(self.new, "stage", "engine ready", "engine 3.5: verification waves")
        usage.pause(self.new, minutes=30)
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: analyze")
        status.log(self.new, "stage", "engine ready", "engine: verification (references/engine.md, Verification)")
        usage.pause(self.new, owner=True)
        self.assertEqual(status.resume_point(self.new)["step"], "engine 4.1: analyze")
        status.log(self.new, "stage", "analyzed", "engine 4.2: red team")
        usage.pause(self.new, owner=True)  # a wrapped step that is not skipped is returned as is
        self.assertEqual(status.resume_point(self.new)["step"], "engine: paused by the owner; then engine 4.2: red team")

    def test_an_unfrozen_run_returns_a_paused_next_as_is(self):
        import status
        run_init.carry(self.new, self.old, deep=True)
        status.log(self.new, "approval", "plan approved", "engine 2: wave loop")
        usage.pause(self.new, owner=True)
        self.assertEqual(status.resume_point(self.new)["step"], "engine: paused by the owner; then engine 2: wave loop")

    def test_the_resume_point_cli_prints_step_and_why(self):
        import status
        run_init.carry(self.new, self.old, deep=True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status.main(["resume-point", str(self.new)])
        out = json.loads(buf.getvalue())
        self.assertEqual(out["step"], "plan")
        self.assertTrue(out["why"])

    def test_an_unapproved_carry_goes_to_its_own_plan_step(self):  # final review I5: deep carry vs analysis campaign
        import status
        run_init.carry(self.new, self.old, deep=True)
        out = status.resume_point(self.new)
        self.assertEqual(out["step"], "plan")
        self.assertIn("SKILL.md §2", out["why"])
        self.assertNotIn("analysis-campaign", out["why"])
        plain = self.new.parent / "2026-11-24-plain"
        run_init.carry(plain, self.old)
        out = status.resume_point(plain)
        self.assertEqual(out["step"], "plan")
        self.assertIn("references/analysis-campaign.md §0 step 2", out["why"])
        frozen = self.new.parent / "2026-11-24-frozen"
        run_init.carry(frozen, self.old, deep=True, frozen=True)
        status.log(frozen, "approval", "plan approved")
        self.assertNotIn("no collection or verification", status.resume_point(frozen)["why"])  # T11-1

    def test_a_run_without_carry_reads_its_whole_log(self):
        import status
        self.assertEqual(status.resume_point(self.old)["step"], "done")


if __name__ == "__main__":
    unittest.main()
