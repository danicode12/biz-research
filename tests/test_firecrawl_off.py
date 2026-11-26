"""T5 (blueprint §7.3): with **Firecrawl:** off, admitted and retry jobs get Firecrawl budget 0 and the hint, and a
result with one Firecrawl row loses only that row."""
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs
import status
from common import read_jsonl

BASE = {"tier": "deep", "wave_cap": 8, "usage_per_job": 1.0, "carry": None, "gap_cap": 40}
TEXT = "The island had 442 pest control workers in 2022. Receipts were 34 million dollars."


def make_run(d, off=True):
    run = Path(d) / "research" / "2026-11-24-x"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis"):
        (run / sub).mkdir(parents=True)
    (run / "plan.json").write_text(json.dumps({**BASE, **({"firecrawl": "off"} if off else {})}))
    (run / "checklist.json").write_text(json.dumps([{"id": "K03", "mandatory": True, "text": "x", "status": "open"}]))
    (run / "sources" / "a.txt").write_text(TEXT)
    return run


def spec(run, jid):
    return json.loads((run / "jobs" / f"{jid}.json").read_text())


def row(jid, n, route):
    return {"id": f"{jid}-{n:03d}", "job": jid, "item": "K03", "claim": "workers", "type": "FACT", "state": "found",
            "value": 442, "unit": "workers", "quote": "The island had 442 pest control workers in 2022",
            "url": f"https://stats.example/{n}", "snapshot": "sources/a.txt", "route": route}


class FirecrawlOffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = make_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def assert_off(self, jid):
        s = spec(self.run, jid)
        self.assertEqual((s["budget"]["firecrawl_searches"], s["budget"]["firecrawl_scrapes"]), (0, 0))
        self.assertIn(jobs.FIRECRAWL_OFF_HINT, s["hints"])

    def test_admitted_jobs_get_budget_zero_and_the_hint(self):
        f = jobs.new_job(self.run, "gapfind", {})
        (self.run / "analysis" / f"{f}.proposals.json").write_text(json.dumps({"proposals": [
            {"type": "collect", "key": "k1", "serves": "K03", "question": "q", "hints": ["Spanish sources"]},
            {"type": "estimate", "key": "e:x", "serves": "K03", "question": "q", "quantity": "x"}]}))
        c, e = jobs.admit(self.run, f, "all")["created"]
        for j in (c, e):
            self.assert_off(j)
        self.assertEqual(spec(self.run, c)["budget"]["searches"], jobs.DEFAULT_BUDGET["collect"]["searches"])
        self.assertEqual(spec(self.run, c)["hints"][0], "Spanish sources")  # the gap-finder's own hint is kept
        self.assertNotIn("budget", spec(self.run, f))  # a gap-finder has no web tools

    def test_retry_jobs_get_budget_zero_and_the_hint(self):
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        (self.run / "jobs" / f"{c}.result.json").write_text(json.dumps(
            {"status": "complete", "throttled": [{"what": "control de plagas", "tool": "websearch"}]}))
        retry = status.requeue_throttled(self.run, [c], datetime(2026, 11, 24, tzinfo=timezone.utc))
        self.assert_off(retry[0])

    def template_body(self, name):
        return json.loads((self.run / "templates" / f"{name}.json").read_text())

    def test_a_template_instance_inherits_the_templates_off_budget_and_hint(self):
        jobs.set_template(self.run, "comp", {"type": "collect", "instructions": "x", "hints": ["t-hint"],
                                             "budget": {"searches": 4, "fetched": 4, "firecrawl_searches": 3}})
        t = self.template_body("comp")
        self.assertEqual(t["budget"], {"searches": 4, "fetched": 4, "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        self.assertEqual(t["hints"], ["t-hint", jobs.FIRECRAWL_OFF_HINT])
        i = jobs.new_job(self.run, "collect", {"template": "comp", "key": "comp:a"})
        self.assertNotIn("budget", spec(self.run, i))  # never copied: the instance follows its template
        self.assertNotIn("hints", spec(self.run, i))
        e = jobs.effective_spec(self.run, i)
        self.assertEqual(e["budget"], {"searches": 4, "fetched": 4, "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        self.assertEqual(e["hints"], ["t-hint", jobs.FIRECRAWL_OFF_HINT])

    def test_a_template_without_a_budget_gets_its_types_default_with_firecrawl_zero(self):
        jobs.set_template(self.run, "comp", {"type": "collect", "instructions": "x"})
        self.assertEqual(self.template_body("comp")["budget"],
                         {**jobs.DEFAULT_BUDGET["collect"], "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        self.assertEqual(self.template_body("comp")["hints"], [jobs.FIRECRAWL_OFF_HINT])

    def test_a_template_edit_reaches_every_instance_and_keeps_firecrawl_off(self):
        jobs.set_template(self.run, "comp", {"type": "collect", "instructions": "x", "hints": ["t-hint"],
                                             "budget": {"searches": 4, "fetched": 4, "firecrawl_searches": 3}})
        a, b = (jobs.new_job(self.run, "collect", {"template": "comp", "key": f"comp:{k}"}) for k in "ab")
        # the pilot reviewer rewrites hints and budget without the off settings
        out = jobs.set_template(self.run, "comp", {"type": "collect", "instructions": "x", "hints": ["new-hint"],
                                                   "budget": {"searches": 6, "fetched": 6, "firecrawl_scrapes": 2}})
        self.assertEqual((out["version"], out["changed"]), (2, ["budget", "hints"]))
        for j in (a, b):
            e = jobs.effective_spec(self.run, j)
            self.assertEqual(e["template_version"], 2)
            self.assertEqual(e["hints"], ["new-hint", jobs.FIRECRAWL_OFF_HINT])
            self.assertEqual(e["budget"], {"searches": 6, "fetched": 6, "firecrawl_scrapes": 0, "firecrawl_searches": 0})
        # writing back the body it read (hint included) is no change: no duplicate hint, no new version
        cur = {k: v for k, v in self.template_body("comp").items() if k not in ("name", "version")}
        self.assertEqual(jobs.set_template(self.run, "comp", cur)["changed"], [])
        self.assertEqual(self.template_body("comp")["hints"], ["new-hint", jobs.FIRECRAWL_OFF_HINT])

    def test_an_instances_own_hints_or_budget_get_the_off_settings_too(self):
        jobs.set_template(self.run, "comp", {"type": "collect", "instructions": "x", "hints": ["t-hint"]})
        i = jobs.new_job(self.run, "collect", {"template": "comp", "key": "comp:a", "hints": ["own"],
                                               "budget": {"searches": 2, "firecrawl_searches": 5}})
        s = spec(self.run, i)
        self.assertEqual(s["hints"], ["own", jobs.FIRECRAWL_OFF_HINT])
        self.assertEqual(s["budget"], {"searches": 2, "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        h = jobs.new_job(self.run, "collect", {"template": "comp", "key": "comp:b", "hints": ["own"]})
        self.assertEqual(spec(self.run, h)["hints"], ["own", jobs.FIRECRAWL_OFF_HINT])
        self.assertNotIn("budget", spec(self.run, h))  # the template's off budget applies

    def test_an_instance_of_a_template_written_with_firecrawl_on_gets_the_off_settings_itself(self):  # final I3
        run = make_run(Path(self.tmp.name) / "carried", off=False)  # the source run wrote its template with Firecrawl on
        jobs.set_template(run, "comp", {"type": "collect", "instructions": "x", "hints": ["t-hint"],
                                        "budget": {"searches": 4, "fetches": 16, "firecrawl_searches": 6}})
        jobs.set_template(run, "bare", {"type": "collect", "instructions": "x"})
        plan = json.loads((run / "plan.json").read_text())
        (run / "plan.json").write_text(json.dumps({**plan, "firecrawl": "off"}))  # the carried run's plan turns it off
        i = jobs.new_job(run, "collect", {"template": "comp", "key": "comp:a"})
        s = spec(run, i)
        self.assertEqual(s["hints"], ["t-hint", jobs.FIRECRAWL_OFF_HINT])  # the template's own hints are kept
        self.assertEqual(s["budget"], {"searches": 4, "fetches": 16, "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        o = jobs.new_job(run, "collect", {"template": "comp", "key": "comp:b", "hints": ["own"]})
        self.assertEqual(spec(run, o)["hints"], ["own", jobs.FIRECRAWL_OFF_HINT])
        b = jobs.new_job(run, "collect", {"template": "bare", "key": "bare:a"})
        self.assertEqual(spec(run, b)["hints"], [jobs.FIRECRAWL_OFF_HINT])
        self.assertEqual(spec(run, b)["budget"],
                         {**jobs.DEFAULT_BUDGET["collect"], "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        self.assertEqual(json.loads((run / "templates" / "comp.json").read_text())["hints"], ["t-hint"])  # untouched

    def test_with_firecrawl_on_templates_and_instances_are_unchanged(self):
        run = make_run(Path(self.tmp.name) / "on", off=False)
        body = {"type": "collect", "instructions": "x", "hints": ["t-hint"],
                "budget": {"searches": 4, "fetched": 4, "firecrawl_searches": 3}}
        jobs.set_template(run, "comp", body)
        t = json.loads((run / "templates" / "comp.json").read_text())
        self.assertEqual({k: v for k, v in t.items() if k not in ("name", "version")}, body)
        i = jobs.new_job(run, "collect", {"template": "comp", "key": "comp:a", "hints": ["own"]})
        self.assertEqual(spec(run, i)["hints"], ["own"])
        self.assertNotIn("budget", spec(run, i))

    def test_a_type_without_a_default_budget_gets_only_the_hint(self):
        r = jobs.new_job(self.run, "redteam", {"question": "q"})
        self.assertNotIn("budget", spec(self.run, r))
        self.assertEqual(spec(self.run, r)["hints"], [jobs.FIRECRAWL_OFF_HINT])
        v = jobs.new_job(self.run, "verify", {"claims": ["c01-001"], "budget": {"searches": 3, "firecrawl_scrapes": 4}})
        self.assertEqual(spec(self.run, v)["budget"], {"searches": 3, "firecrawl_scrapes": 0, "firecrawl_searches": 0})
        self.assertIn(jobs.FIRECRAWL_OFF_HINT, spec(self.run, v)["hints"])

    def test_a_result_with_one_firecrawl_row_loses_only_that_row(self):
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        shard = self.run / "evidence" / f"{c}.jsonl"
        shard.write_text("".join(json.dumps(r) + "\n" for r in (row(c, 1, "curl"), row(c, 2, "firecrawl"),
                                                                 row(c, 3, "firecrawl-stealth"), row(c, 4, "jina"))))
        (self.run / "jobs" / f"{c}.result.json").write_text(json.dumps({"status": "complete"}))
        self.assertEqual(jobs.validate(self.run, c), (True, "done"))
        self.assertEqual([r["id"] for r in read_jsonl(shard)], [f"{c}-001", f"{c}-004"])
        dropped = read_jsonl(self.run / "verification" / f"{c}.firecrawl-dropped.jsonl")
        self.assertEqual([r["id"] for r in dropped], [f"{c}-002", f"{c}-003"])
        self.assertIn("dropped", read_jsonl(self.run / "log.jsonl")[-1]["detail"])

    def test_a_result_whose_only_row_came_from_firecrawl_uses_an_attempt(self):
        c = jobs.new_job(self.run, "collect", {"question": "q", "items": ["K03"]})
        (self.run / "evidence" / f"{c}.jsonl").write_text(json.dumps(row(c, 1, "firecrawl")) + "\n")
        (self.run / "jobs" / f"{c}.result.json").write_text(json.dumps({"status": "complete"}))
        self.assertEqual(jobs.validate(self.run, c),
                         (False, "attempt 1: complete needs at least one found row with a snapshot"))

    def test_with_firecrawl_on_nothing_changes(self):
        run = make_run(Path(self.tmp.name) / "on", off=False)
        c = jobs.new_job(run, "collect", {"question": "q", "items": ["K03"]})
        self.assertNotIn("budget", spec(run, c))
        (run / "evidence" / f"{c}.jsonl").write_text(json.dumps(row(c, 1, "firecrawl")) + "\n")
        (run / "jobs" / f"{c}.result.json").write_text(json.dumps({"status": "complete"}))
        self.assertEqual(jobs.validate(run, c), (True, "done"))
        self.assertEqual(len(read_jsonl(run / "evidence" / f"{c}.jsonl")), 1)


PARAGRAPH = ("**Firecrawl off.** Firecrawl is off in this run: never call `firecrawl_search` or `firecrawl_scrape`, "
             "whatever your spec, its template or your card say, and skip the firecrawl rungs of the access ladder "
             "(WebSearch, WebFetch and fetch.py only): a row whose `route` is firecrawl is dropped when your result is "
             "validated.")


class FirecrawlLaunchTest(unittest.TestCase):
    """The instruction reaches the agents through the launch prompt, never through the role cards (baseline bytes)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def launch(self, off):
        run = make_run(Path(self.tmp.name) / ("off" if off else "on"), off=off)
        c = jobs.new_job(run, "collect", {"question": "q"})
        w = jobs.new_job(run, "write", {})
        (run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": [c, w], "trimmed": 0, "held": []}))
        return c, w, status.mark_launch(run)["jobs"]

    def test_mark_launch_marks_every_job_when_firecrawl_is_off(self):
        c, w, args = self.launch(True)
        self.assertEqual(args, [{"id": c, "firecrawl": "off"}, {"id": w, "firecrawl": "off"}])

    def test_mark_launch_args_are_unchanged_when_firecrawl_is_on(self):
        c, w, args = self.launch(False)
        self.assertEqual(args, [{"id": c}, {"id": w}])

    def test_the_paragraph_lives_in_the_wave_not_in_the_cards(self):
        root = Path(__file__).resolve().parent.parent
        wave = re.sub(r"[\"'] \+\n +[\"']", "", (root / "engine" / "wave.js").read_text())  # join the split string
        self.assertIn(PARAGRAPH, wave)
        for card in ("researcher", "estimator", "verifier", "red-teamer"):
            self.assertNotIn("Firecrawl off", (root / "agents" / f"{card}.md").read_text(), card)


if __name__ == "__main__":
    unittest.main()
