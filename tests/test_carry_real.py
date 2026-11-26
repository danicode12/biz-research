"""T1 and T2 (blueprint §7.3): carry --deep (and --frozen) on the two archived e2e runs. Each class copies its run
folder (and the _kb beside it) to a temp dir; the archived folders are never written."""
import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import merge
import prior
import run_init
import status
import stoprule
from carry_fixture import M1, M2, copy_real
from common import prior_ids, read_jsonl
from resolve import load_ledger

PLAN = """# Plan
**Tier:** Deep
**Depth:** v1
**Models:** claude-opus-5-5
**Firecrawl:** off
**Question types:** decision, market, growth
- [ ] K01 [M] answers the decision
- [ ] K02 [M] numbers trace to IDs
- [ ] K03 [M] commercial termite demand
"""


def carried(case, src, frozen=False):
    """Copy SRC's parent folder (the run and its _kb) into a temp dir, carry --deep from the copy, merge. The run is
    case.crun (never case.run: that would shadow TestCase.run)."""
    case.tmp = tempfile.TemporaryDirectory()
    case.src = copy_real(src, case.tmp.name)
    case.crun = Path(case.tmp.name) / "dst" / "research" / "2026-11-24-depth"
    case.out = run_init.carry(case.crun, case.src, deep=True, frozen=frozen)
    case.summary = merge.merge(case.crun)
    case.led = load_ledger(case.crun)


@unittest.skipUnless(M1.is_dir(), "the archived M1 run is not on this machine")
class CarryDeepM1Test(unittest.TestCase):  # T1
    @classmethod
    def setUpClass(cls):
        carried(cls, M1)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_rows_and_states(self):
        rows = merge.load_rows(self.crun)
        self.assertEqual(len(rows), 155)
        self.assertEqual(Counter(r.get("state") for r in rows), Counter({"found": 151, "not_found": 4}))
        self.assertIn("c03-017", {r["id"] for r in rows})

    def test_verdicts_after_merge(self):
        v = self.summary["verification"]
        self.assertEqual((v["supported"], v["partial"], v["unverified"]), (17, 1, 137))
        self.assertEqual((v["unsupported"], v["contradicted"]), (0, 0))

    def test_every_calc_row_keeps_quote_ok(self):
        calc = [r for r in self.led.values() if r["job"] == "calc"]
        self.assertEqual(len(calc), 24)
        self.assertTrue(all(r["quote_ok"] == "True" for r in calc))

    def test_snapshots_resolve_and_are_kept(self):
        snaps = {r["snapshot"] for r in self.led.values() if r["snapshot"]}
        self.assertEqual(len(snaps), 57)
        self.assertTrue(all((self.crun / s).is_file() for s in snaps))
        files = [p.name for p in (self.crun / "sources").iterdir()]
        self.assertEqual(len([f for f in files if f != "index.jsonl"]), 88)
        self.assertIn("index.jsonl", files)

    def test_items_are_prefixed_and_empty_items_stay_empty(self):
        items = [r.get("item") or "" for r in merge.load_rows(self.crun)]
        self.assertEqual(items.count(""), 26)
        self.assertTrue(all(i.startswith("prior:K") for i in items if i))
        self.assertEqual(len([i for i in items if i]), 129)

    def test_prior_ids_next_collect_and_log(self):
        self.assertEqual(len(prior_ids(self.crun)["rows"]), 155)
        self.assertEqual(jobs.new_job(self.crun, "collect", {"question": "q"}), "c06")
        carry = [e for e in read_jsonl(self.crun / "log.jsonl") if e.get("event") == "carry"][-1]
        self.assertEqual((carry["mode"], carry["next"]), ("deep", "2: plan"))

    def test_the_kb_line_and_lessons_section_are_copied_with_labels(self):
        kb = self.crun.parent / "_kb"
        self.assertIn("(carried from 2026-11-08-pr-pest-control-market) 2026-11-08 · 2026-11-08-pr-pest-control-market ·",
                      (kb / "index.md").read_text())
        les = (kb / "LESSONS.md").read_text()
        self.assertIn("## 2026-11-08 pr-pest-control-market (carried from 2026-11-08-pr-pest-control-market)", les)
        self.assertIn("Use api.census.gov with a key", les)

    def test_the_source_folder_is_untouched(self):
        self.assertIn('"item": "K', (M1 / "evidence" / "c01.jsonl").read_text())
        self.assertFalse((M1 / "local").exists())


@unittest.skipUnless(M1.is_dir(), "the archived M1 run is not on this machine")
class CarryDeepM1UseTest(unittest.TestCase):  # T1 "Use": each test gets its own fresh carry
    def setUp(self):
        carried(self, M1)
        (self.crun / "PLAN.md").write_text(PLAN)
        run_init.write_checklist(self.crun)
        merge.merge(self.crun)

    def tearDown(self):
        self.tmp.cleanup()

    def new_row(self):
        """One new web row on K03 (a copy of a usable prior FACT row under a new collect job), merged."""
        c = jobs.new_job(self.crun, "collect", {"question": "q", "items": ["K03"]})
        usable = set(prior.usable(self.crun))
        src = next(r for r in merge.load_rows(self.crun) if r["id"] in usable and r.get("type") == "FACT")
        (self.crun / "evidence" / f"{c}.jsonl").write_text(json.dumps({**src, "id": f"{c}-001", "job": c,
                                                                      "item": "K03"}) + "\n")
        merge.merge(self.crun)
        return f"{c}-001"

    def test_the_reconcile_selector_returns_every_prior_row(self):
        self.assertEqual(len(prior.reconcile_rows(self.crun)), 155)
        self.new_row()
        self.assertEqual(len(prior.reconcile_rows(self.crun)), 155)  # a new web row is not local

    def test_the_all_usable_pack_has_the_prior_rows_and_the_public_pack_does_not(self):
        everything, public = prior.usable(self.crun), prior.public(self.crun)
        self.assertEqual((len(everything), public), (137, []))
        self.assertTrue(set(everything) <= set(prior_ids(self.crun)["rows"]))
        rid = self.new_row()
        self.assertEqual(prior.public(self.crun), [rid])
        self.assertEqual(len(prior.usable(self.crun)), 138)

    def test_stop_rule_gap_searches_skip_prior_collect_specs(self):
        c = jobs.new_job(self.crun, "collect", {"question": "q", "items": ["K03"]})
        (self.crun / "jobs" / f"{c}.result.json").write_text(json.dumps({"status": "complete", "searches": ["new query"]}))
        specs = stoprule.live_specs(self.crun)
        self.assertFalse({"c01", "c05"} & set(specs))  # prior c01 and c05 served K03 with 11 searches
        out = stoprule.stop(self.crun, ("c", "cap"), 0, ["K03"], stoprule.mandatory(self.crun), specs, [])
        self.assertEqual(out["gaps"][0]["searches"], ["new query"])

    def test_prior_rows_are_verified_only_when_cited(self):
        self.assertEqual(jobs.verify_batches(self.crun), [])  # no prior calc row or prior check makes a prior row load-bearing
        unverified = next(i for i in prior_ids(self.crun)["rows"] if self.led[i]["type"] == "FACT"
                          and self.led[i]["quote_ok"] == "True" and self.led[i]["verification"] == "unverified")
        card = self.crun / "card.md"
        card.write_text(f"The consensus rests on [{unverified}] and a new row [c99-001].")
        self.assertEqual(prior.cited(self.crun, [card.read_text()]), [unverified])
        made = jobs.verify_batches(self.crun, extra=prior.cited(self.crun, [card.read_text()]))
        self.assertEqual([json.loads((self.crun / "jobs" / f"{v}.json").read_text())["claims"] for v in made], [[unverified]])

    def test_a_new_number_on_a_prior_calc_row_makes_its_inputs_load_bearing(self):
        seen = jobs.verify_history(self.crun)[0]
        ok = lambda x: (self.led.get(x, {}).get("type") == "FACT" and self.led[x]["quote_ok"] == "True"  # noqa: E731
                        and x not in seen)
        calc = next(i for i, r in self.led.items() if r["job"] == "calc" and any(ok(x) for x in r["inputs"].split(",")))
        with (self.crun / "evidence" / "calc.jsonl").open("a") as f:
            f.write(json.dumps({"id": "calc-900", "job": "calc", "item": "", "claim": "new number", "type": "INFERENCE",
                                "state": "found", "value": 1, "inputs": [calc], "method": "expr"}) + "\n")
        merge.merge(self.crun)
        claims = {c for v in jobs.verify_batches(self.crun)
                  for c in json.loads((self.crun / "jobs" / f"{v}.json").read_text())["claims"]}
        wanted = {x for x in self.led[calc]["inputs"].split(",") if ok(x)}
        self.assertTrue(wanted and wanted <= claims)


@unittest.skipUnless(M2.is_dir(), "the archived M2 run is not on this machine")
class CarryDeepM2TemplateEditTest(unittest.TestCase):  # review: a template edit never revives the prior jobs
    def setUp(self):
        carried(self, M2)
        (self.crun / "PLAN.md").write_text(PLAN)
        run_init.write_checklist(self.crun)
        merge.merge(self.crun)

    def tearDown(self):
        self.tmp.cleanup()

    def test_editing_a_carried_template_leaves_its_prior_jobs_alone(self):
        pj = prior_ids(self.crun)["jobs"]
        on_tpl = [j for j in pj if json.loads((self.crun / "jobs" / f"{j}.json").read_text()).get("template") == "competitor"]
        self.assertEqual(on_tpl, ["c01", "c02", "c03", "c04", "c05"])
        before = {j: (self.crun / "jobs" / f"{j}.json").read_bytes() for j in pj}
        body = dict(jobs.template(self.crun, "competitor"))
        body["items"] = ["K03"]
        self.assertIn("items", jobs.set_template(self.crun, "competitor", body)["changed"])
        self.assertFalse(set(jobs.pending(self.crun)) & set(pj))
        self.assertIsNone(stoprule.evaluate(self.crun)["fired"])  # no KeyError on a prior job
        self.assertFalse(set(jobs.launchable(self.crun)["launch"]) & set(pj))
        self.assertEqual({j: (self.crun / "jobs" / f"{j}.json").read_bytes() for j in pj}, before)
        self.assertTrue(all(jobs.is_done(self.crun, j) or jobs.is_failed(self.crun, j) for j in pj))


@unittest.skipUnless(M2.is_dir(), "the archived M2 run is not on this machine")
class CarryDeepM2ReadersTest(unittest.TestCase):  # final review I1, I2, I4: spec readers see only this run's jobs
    def setUp(self):
        carried(self, M2)
        (self.crun / "PLAN.md").write_text(PLAN)
        run_init.write_checklist(self.crun)
        merge.merge(self.crun)

    def tearDown(self):
        self.tmp.cleanup()

    def test_unused_checks_admit_and_the_pilot_hold_skip_prior_jobs(self):
        import resolve
        spec = lambda j: json.loads((self.crun / "jobs" / f"{j}.json").read_text())  # noqa: E731
        pj = prior_ids(self.crun)["jobs"]
        self.assertTrue({"c37", "c41", "p01"} <= set(pj))  # M2's red-team checks (redteam:r01:*) and competitor review
        # I1: the source run's red-team checks are not this memo's to cite
        self.assertEqual(resolve.unused_checks(self.crun, resolve.load_ledger(self.crun), set()), [])
        # I2: a proposal whose key only a prior job has is created, not dropped as a duplicate
        f = jobs.new_job(self.crun, "gapfind", {})
        (self.crun / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": [
            {"type": "collect", "key": "competitor:orkin", "serves": "K03", "question": "Orkin in PR now"}]}))
        self.assertEqual(spec("c01")["key"], "competitor:orkin")
        out = jobs.admit(self.crun, f, "all")
        self.assertEqual((len(out["created"]), out["duplicate"]), (1, []))
        self.assertNotIn(out["created"][0], pj)
        # I4: five new instances of the carried template get their own pilot (two run, three wait for the review)
        new = [jobs.new_job(self.crun, "collect", {"template": "competitor", "key": f"competitor:new{n}",
                                                   "subject": f"new {n}"}) for n in range(5)]
        ln = jobs.launchable(self.crun)
        self.assertEqual([j for j in new if j in ln["launch"]], new[:2])
        self.assertEqual([j for j in new if j in ln["held"]], new[2:])
        # I3: the carried template was written with Firecrawl on; its new instances carry the off settings themselves
        for j in new:
            self.assertIn(jobs.FIRECRAWL_OFF_HINT, spec(j)["hints"])
            self.assertEqual((spec(j)["budget"]["firecrawl_searches"], spec(j)["budget"]["firecrawl_scrapes"]), (0, 0))


@unittest.skipUnless(M2.is_dir(), "the archived M2 run is not on this machine")
class CarryFrozenM2Test(unittest.TestCase):  # T2
    @classmethod
    def setUpClass(cls):
        carried(cls, M2, frozen=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_rows_and_verdicts(self):
        self.assertEqual(self.summary["rows"], 1240)
        v = self.summary["verification"]
        self.assertEqual((v["supported"], v["partial"], v["contradicted"], v["unverified"]), (893, 77, 3, 267))

    def test_calc_and_estimate_rows_keep_their_source_status(self):
        src = load_ledger(M2)
        calc = [i for i, r in self.led.items() if r["job"] == "calc"]
        est = [i for i, r in self.led.items() if r["job"].startswith("e")]
        self.assertEqual((len(calc), len(est)), (117, 22))
        for i in calc + est:
            self.assertEqual((self.led[i]["quote_ok"], self.led[i]["verification"]),
                             (src[i]["quote_ok"], src[i]["verification"]), i)

    def test_old_engine_state_is_in_prior(self):
        for f in ("waves.jsonl", "stoprule.jsonl", "coverage.json", "checklist.json", "plan.json", "merge-summary.json"):
            self.assertTrue((self.crun / "prior" / f).is_file(), f)
        self.assertFalse((self.crun / "waves.jsonl").exists())

    def test_the_dry_run_goes_from_approval_to_4_1_not_3(self):  # T2 and T13 on the real folder
        import preflight
        (self.crun / "PLAN.md").write_text(PLAN)
        run_init.write_checklist(self.crun)
        self.assertEqual(status.resume_point(self.crun)["step"], "plan")  # M2's own approval and "done" do not count
        status.log(self.crun, "approval", "plan approved", "engine 1: before the first wave")
        self.assertEqual(status.approved_flags(self.crun)["depth"], "v1")
        self.assertTrue(preflight.check(self.crun, "claude-opus-5-5")["ok"])
        status.log(self.crun, "stage", "engine ready", "engine 2: wave loop")  # engine.md §1 step 8
        self.assertEqual(status.resume_point(self.crun)["step"], "engine 4.1: analyze")
        self.assertEqual(stoprule.evaluate(self.crun)["fired"], "frozen")
        self.assertEqual(jobs.pending(self.crun), [])  # nothing waits to collect or verify
        a = jobs.new_job(self.crun, "analyze", {"xlsx": True, "key": "analyze"})  # M2's a01 has this key too
        self.assertNotIn(a, prior_ids(self.crun)["jobs"])
        self.assertEqual(json.loads((self.crun / "jobs" / f"{a}.json").read_text())["model"], "claude-opus-5-5")

    def test_stop_json_has_fired_gaps_and_skipped(self):
        stop = json.loads((self.crun / "stop.json").read_text())
        self.assertEqual((stop["fired"], stop["gaps"], stop["skipped"]), ("frozen", [], []))
        self.assertEqual(stoprule.evaluate(self.crun)["fired"], "frozen")


if __name__ == "__main__":
    unittest.main()
