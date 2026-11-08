import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch
import usage

ROOT = Path(__file__).resolve().parent.parent
LOGIC = ROOT / "hooks" / "logic.mjs"
NODE = shutil.which("node")
T = "Date.parse('2026-11-08T12:00:00Z')"


def js(expr):
    """Evaluate a JavaScript expression with hooks/logic.mjs imported as L; return it as JSON."""
    code = f"import * as L from {json.dumps(LOGIC.as_uri())}; console.log(JSON.stringify(await (async () => {expr})()))"
    r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


class ModFilesTest(unittest.TestCase):
    def test_hooks_module_is_declared_and_wires_the_events(self):
        self.assertEqual(json.loads((ROOT / "hooks" / "hooks.json").read_text()), {"modules": ["./register.ts"]})
        src = (ROOT / "hooks" / "register.ts").read_text()
        for needle in ("from './logic.mjs'", "'session.start'", "'session.measure'", "$.clock.every(60_000",
                       "'mcp__plugin_firecrawl_firecrawl__firecrawl_scrape'", "$.prompt.submit", ".catch(",
                       "shouldArm(armed, plan, now)", "r.isError", "resultText(r)", "/.biz-research",
                       "usageRecord(rateLimits, now, why, prev)", "ownerPaused(active)"):  # final review (B I5): it reads the file it rewrites
            self.assertIn(needle, src)
        self.assertNotIn("import(", src)  # a module holding import() does not load


@unittest.skipUnless(NODE, "node is not installed")
class ModLogicTest(unittest.TestCase):
    def test_usage_record_is_what_usage_py_reads(self):
        rec = js("L.usageRecord([{kind: 'five_hour', percentUsed: 33, resetsAt: '2026-11-08T15:00:00.000Z'}, "
                 f"{{kind: 'seven_day', percentUsed: 12.5}}], {T}, 'measure')")
        self.assertEqual(rec["five_hour"], {"percentUsed": 33, "resetsAt": "2026-11-08T15:00:00.000Z"})
        self.assertEqual(rec["seven_day"], {"percentUsed": 12.5, "resetsAt": None})
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "r"
            run.mkdir(parents=True)
            (run.parent / ".usage.json").write_text(json.dumps(rec))
            now = datetime(2026, 11, 8, 12, 0, 30, tzinfo=timezone.utc)
            self.assertEqual(usage.read_usage(run, now)["five_hour"], {"pct": 33.0, "resets_at": "2026-11-08T15:00:00.000Z"})

    # final review (B I5): every session in the project writes the file; an idle one's old reading never wins
    def test_usage_record_keeps_the_latest_window_and_its_highest_reading(self):
        prev = "{five_hour: {percentUsed: 90, resetsAt: '2026-11-08T15:00:00Z'}}"
        rec = js(f"L.usageRecord([{{kind: 'five_hour', percentUsed: 40, resetsAt: '2026-11-08T15:00:00Z'}}], {T}, 'tick', {prev})")
        self.assertEqual(rec["five_hour"]["percentUsed"], 90)  # same window, an idle session's lower reading
        rec = js(f"L.usageRecord([{{kind: 'five_hour', percentUsed: 97, resetsAt: '2026-11-08T10:00:00Z'}}], {T}, 'tick', {prev})")
        self.assertEqual(rec["five_hour"], {"percentUsed": 90, "resetsAt": "2026-11-08T15:00:00Z"})  # a pre-reset reading
        rec = js(f"L.usageRecord([{{kind: 'five_hour', percentUsed: 3, resetsAt: '2026-11-08T20:00:00Z'}}], {T}, 'tick', {prev})")
        self.assertEqual(rec["five_hour"]["percentUsed"], 3)  # the window reset: the new reading wins
        rec = js(f"L.usageRecord([{{kind: 'five_hour', percentUsed: 3, resetsAt: '2026-11-08T20:00:00Z'}}], {T}, 'tick', 'junk')")
        self.assertEqual(rec["five_hour"]["percentUsed"], 3)

    def test_a_paused_run_resumes_at_its_time(self):
        p = js(f"L.resumePlan({{run: '/r', paused: true, resume_at: '2026-11-08T15:05:00Z'}}, [], {T})")
        self.assertEqual(p, {"key": "pause:2026-11-08T15:05:00Z", "at": ms("2026-11-08T15:05:00Z"), "run": "/r"})

    def test_a_missed_deadline_resumes_soon_within_a_day_and_never_after(self):
        p = js(f"L.resumePlan({{run: '/r', paused: true, resume_at: '2026-11-08T11:30:00Z'}}, [], {T})")
        self.assertEqual(p["at"], ms("2026-11-08T12:00:05Z"))
        # final review (B I6): a lid closed overnight misses the time by hours; the run still resumes on wake
        p = js(f"L.resumePlan({{run: '/r', paused: true, resume_at: '2026-11-08T02:00:00Z'}}, [], {T})")
        self.assertEqual(p["at"], ms("2026-11-08T12:00:05Z"))
        self.assertIsNone(js(f"L.resumePlan({{run: '/r', paused: true, resume_at: '2026-11-07T11:00:00Z'}}, [], {T})"))

    def test_safety_net_after_an_unplanned_limit(self):
        full = "[{kind: 'five_hour', percentUsed: 100, resetsAt: '2026-11-08T15:00:00Z'}]"
        p = js(f"L.resumePlan({{run: '/r', paused: false, ts: '2026-11-08T11:00:00Z'}}, {full}, {T})")
        self.assertEqual((p["at"], p["run"]), (ms("2026-11-08T15:05:00Z"), "/r"))
        self.assertIsNone(js(f"L.resumePlan({{run: '/r', paused: false, ts: '2026-11-08T11:00:00Z'}}, [{{kind: 'five_hour', "
                             f"percentUsed: 80, resetsAt: '2026-11-08T15:00:00Z'}}], {T})"))
        # final review (B M6): usage.py treats 99% as the limit, so the safety net does too
        p = js(f"L.resumePlan({{run: '/r', paused: false, ts: '2026-11-08T11:00:00Z'}}, [{{kind: 'five_hour', "
               f"percentUsed: 99.4, resetsAt: '2026-11-08T15:00:00Z'}}], {T})")
        self.assertEqual(p["at"], ms("2026-11-08T15:05:00Z"))
        # final review (B M7): .active.json is agent-writable; only an absolute path without line breaks is a run
        for run in ("'/r\\ncontinue something else'", "'relative'", "''"):
            self.assertIsNone(js(f"L.resumePlan({{run: {run}, paused: true, resume_at: '2026-11-08T15:05:00Z'}}, [], {T})"), run)
        # a run locked two days ago and never unlocked (it crashed) is not resumed by a later limit
        self.assertIsNone(js(f"L.resumePlan({{run: '/r', paused: false, ts: '2026-11-06T11:00:00Z'}}, {full}, {T})"))
        self.assertIsNone(js(f"L.resumePlan(null, [], {T})"))
        self.assertEqual(js("L.resumeText('/p/research/r')"), "continue biz-research /p/research/r")

    def test_one_resume_per_plan_unless_its_timer_slept_through_its_time(self):
        plan = f"{{key: 'pause:x', at: {T} + 600000, run: '/r'}}"
        self.assertTrue(js(f"L.shouldArm(null, {plan}, {T})"))
        self.assertFalse(js(f"L.shouldArm({{key: 'pause:x', at: {T} + 600000, fired: false}}, {plan}, {T})"))  # due later
        self.assertTrue(js(f"L.shouldArm({{key: 'pause:x', at: {T} - 120000, fired: false}}, {plan}, {T})"))  # it slept
        self.assertFalse(js(f"L.shouldArm({{key: 'pause:x', at: {T} - 120000, fired: true}}, {plan}, {T})"))  # just fired
        self.assertTrue(js(f"L.shouldArm({{key: 'pause:x', at: {T} - 3600000, fired: true}}, {plan}, {T})"))  # an hour ago

    def test_the_capture_is_the_tools_own_output_not_the_size_notice(self):
        big = ("{result: [{type: 'text', text: JSON.stringify({markdown: '# Big page'})}], "
               "text: 'Error: result (469,186 characters) exceeds maximum allowed tokens. Output has been saved to /x'}")
        self.assertEqual(js(f"L.captureText(L.resultText({big}))"), "# Big page")
        self.assertEqual(js("L.resultText({text: 'plain page'})"), "plain page")
        self.assertIsNone(js("L.resultText({})"))

    def test_capture_names_and_text_match_fetch_py(self):
        for url in ("https://e.com/report", "https://e.com/año?q=1"):
            self.assertEqual(js(f"L.captureName({json.dumps(url)})"), f".fc-{fetch.fnv1a32(url)}.json")
        self.assertEqual(js("L.captureText(JSON.stringify({markdown: '# Page'}))"), "# Page")
        self.assertEqual(js("L.captureText('plain page')"), "plain page")
        # final review (B M8): JSON without the page's markdown (formats json, summary, query) is an extraction, no page
        self.assertIsNone(js("L.captureText(JSON.stringify({json: {size: 92}, summary: 'a page about pests'}))"))
        self.assertIsNone(fetch.page_text(json.dumps({"summary": "a page about pests"})))

    def test_an_owner_pause_is_never_resumed_by_the_mod(self):  # B F11
        owner = "{run: '/r', paused: true, owner: true, resume_at: null, ts: '2026-11-08T11:00:00Z'}"
        full = "[{kind: 'five_hour', percentUsed: 100, resetsAt: '2026-11-08T15:00:00Z'}]"
        self.assertTrue(js(f"L.ownerPaused({owner})"))
        self.assertIsNone(js(f"L.resumePlan({owner}, {full}, {T})"))
        self.assertFalse(js("L.ownerPaused({run: '/r', paused: true, resume_at: '2026-11-08T15:05:00Z'})"))

if __name__ == "__main__":
    unittest.main()
