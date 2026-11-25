"""T5 (blueprint §7.3): with **Firecrawl:** off, admitted and retry jobs get Firecrawl budget 0 and the hint, and a
result with one Firecrawl row loses only that row."""
import json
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

    def test_a_template_instance_keeps_its_templates_budget_and_hints(self):
        jobs.set_template(self.run, "comp", {"type": "collect", "instructions": "x", "hints": ["t-hint"],
                                             "budget": {"searches": 4, "fetched": 4, "firecrawl_searches": 3}})
        s = spec(self.run, jobs.new_job(self.run, "collect", {"template": "comp", "key": "comp:a"}))
        self.assertEqual(s["budget"], {"searches": 4, "fetched": 4, "firecrawl_searches": 0, "firecrawl_scrapes": 0})
        self.assertEqual(s["hints"], ["t-hint", jobs.FIRECRAWL_OFF_HINT])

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


class FirecrawlCardsTest(unittest.TestCase):
    def test_every_web_tool_card_says_what_firecrawl_off_means(self):
        root = Path(__file__).resolve().parent.parent / "agents"
        for card in ("researcher", "estimator", "verifier", "red-teamer"):
            self.assertIn("**Firecrawl off.**", (root / f"{card}.md").read_text(), card)


if __name__ == "__main__":
    unittest.main()
