import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

WAVE = Path(__file__).resolve().parent.parent / "engine" / "wave.js"
NODE = shutil.which("node")
# Runs wave.js the way the workflow runtime does: the body as an async function over its globals, with a stub
# agent(), and with the clock and randomness disabled (they would break resume).
HARNESS = r"""
import { readFileSync } from 'node:fs'
const [, , path, argsJson, failJson] = process.argv
const src = readFileSync(path, 'utf8').replace('export const meta', 'const meta')
const fail = new Set(JSON.parse(failJson))
const calls = []
Date.now = () => { throw new Error('Date.now is not allowed') }
Math.random = () => { throw new Error('Math.random is not allowed') }
const agent = async (prompt, opts) => {
  calls.push({ prompt, opts })
  const id = opts.label.split(' ')[0]
  if (fail.has(id)) return null
  return id.startsWith('w') ? 'SAVE_REFUSED\n# memo' : 'ok'
}
const parallel = async thunks => Promise.all(thunks.map(t => t().catch(() => null)))
const body = new (async () => {}).constructor('agent', 'parallel', 'pipeline', 'phase', 'log', 'args', src)
const result = await body(agent, parallel, null, () => {}, () => {}, JSON.parse(argsJson))
console.log(JSON.stringify({ result, calls }))
"""


def run_wave(args, fail=()):
    with tempfile.TemporaryDirectory() as d:
        h = Path(d) / "harness.mjs"
        h.write_text(HARNESS)
        r = subprocess.run([NODE, str(h), str(WAVE), json.dumps(args), json.dumps(list(fail))],
                           capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class WaveStaticTest(unittest.TestCase):
    def test_meta_is_a_pure_literal_and_no_clock_or_io(self):
        src = WAVE.read_text()
        m = re.search(r"export const meta = (\{.*?\n\})", src, re.S)
        self.assertTrue(m)
        self.assertIsNone(re.search(r"[`(]|\.\.\.|\$\{", m.group(1)), "meta must be a pure literal")
        for bad in ("Date.now", "Math.random", "new Date(", "require(", "import ", "process."):
            self.assertNotIn(bad, src)


@unittest.skipUnless(NODE, "node is not installed")
class WaveRunTest(unittest.TestCase):
    ARGS = {"run": "/p/research/r", "skill": "/s", "wave": 3, "stamp": "2026-11-08T12:00:00Z",
            "typed": ["researcher", "verifier", "red-teamer", "writer", "grader"],
            "jobs": [{"id": "c01"}, {"id": "v01"}, {"id": "r01", "model": "sonnet"}, {"id": "w01"},
                     {"id": "w02", "role": "smoke"}, "g01", {"id": "z09"}, {"id": "a01", "model": True},
                     {"id": "c02", "role": "../evil"}]}

    def test_dispatch_roles_prompts_and_options(self):
        out = run_wave(self.ARGS)
        calls = {c["opts"]["label"]: c for c in out["calls"]}
        self.assertEqual(sorted(calls), ["a01 analyst", "c01 researcher", "g01 grader", "r01 red-teamer", "v01 verifier",
                                         "w01 writer", "w02 smoke"])
        c = calls["c01 researcher"]
        self.assertEqual(c["prompt"], "Read /s/agents/researcher.md and follow it exactly. Run: /p/research/r. "
                                      "Job: c01. Skill folder: /s.")
        self.assertEqual(c["opts"], {"label": "c01 researcher", "phase": "Wave", "agentType": "biz-research:researcher"})
        self.assertEqual(calls["r01 red-teamer"]["opts"]["model"], "sonnet")
        self.assertEqual(calls["a01 analyst"]["opts"], {"label": "a01 analyst", "phase": "Wave"})  # not listed; no model
        smoke = calls["w02 smoke"]
        self.assertTrue(smoke["prompt"].startswith("Read /s/engine/smoke.md"))
        self.assertNotIn("agentType", smoke["opts"])
        self.assertEqual(out["result"]["skipped"], ["z09", "c02"])
        self.assertEqual(out["result"]["launched"], 7)

    def test_failures_and_refused_saves_come_back(self):
        out = run_wave({**self.ARGS, "typed": []}, fail=["v01"])["result"]
        self.assertEqual(out["failed"], ["v01"])
        self.assertEqual(sorted(out["refused"]), ["w01", "w02"])
        self.assertTrue(out["refused"]["w01"].startswith("SAVE_REFUSED"))
        self.assertNotIn("agentType", json.dumps(run_wave({**self.ARGS, "typed": []})["calls"]))

    def test_args_given_as_a_json_string_still_dispatch(self):
        self.assertEqual(run_wave(json.dumps(self.ARGS))["result"]["launched"], 7)

    CAMPAIGN = ["tagger", "leaf-analyst", "card-checker", "reducer", "synthesizer", "integrator", "strategist", "judge",
                "reader"]

    def test_analysis_campaign_roles_dispatch_to_their_cards(self):
        ids = ["t01", "l01", "h01", "u01", "s01", "i01", "o01", "j01", "q01"]
        out = run_wave({**self.ARGS, "typed": self.CAMPAIGN, "jobs": [{"id": i} for i in ids]})
        labels = sorted(c["opts"]["label"] for c in out["calls"])
        self.assertEqual(labels, ["h01 card-checker", "i01 integrator", "j01 judge", "l01 leaf-analyst", "o01 strategist",
                                  "q01 reader", "s01 synthesizer", "t01 tagger", "u01 reducer"])
        self.assertEqual(out["result"]["skipped"], [])
        self.assertTrue(all(c["opts"]["agentType"].startswith("biz-research:") for c in out["calls"]))

    def test_an_untyped_campaign_role_is_never_launched(self):  # an untyped agent has web tools
        out = run_wave({**self.ARGS, "typed": ["researcher"], "jobs": [{"id": "l01"}, {"id": "c01"}]})
        self.assertEqual([c["opts"]["label"] for c in out["calls"]], ["c01 researcher"])
        self.assertEqual(out["result"]["skipped"], ["l01"])
        self.assertEqual(out["result"]["untyped"], {"l01": "untyped campaign role: needs biz-research:leaf-analyst"})
        self.assertEqual(out["result"]["launched"], 1)
        out = run_wave({**self.ARGS, "typed": ["leaf-analyst"], "jobs": [{"id": "l01"}]})
        self.assertEqual(out["calls"][0]["opts"]["agentType"], "biz-research:leaf-analyst")


    FIRECRAWL_OFF = ("**Firecrawl off.** Firecrawl is off in this run: never call `firecrawl_search` or "
                     "`firecrawl_scrape`, whatever your spec, its template or your card say, and skip the firecrawl "
                     "rungs of the access ladder (WebSearch, WebFetch and fetch.py only): a row whose `route` is "
                     "firecrawl is dropped when your result is validated.")

    def test_the_firecrawl_off_paragraph_is_appended_only_for_firecrawl_off(self):
        base = "Read /s/agents/researcher.md and follow it exactly. Run: /p/research/r. Job: {}. Skill folder: /s."
        off = run_wave({**self.ARGS, "jobs": [{"id": "c01", "firecrawl": "off"}, {"id": "c02", "firecrawl": "off"}]})
        self.assertEqual([c["prompt"] for c in off["calls"]],
                         [base.format(j) + "\n\n" + self.FIRECRAWL_OFF for j in ("c01", "c02")])
        on = run_wave({**self.ARGS, "jobs": [{"id": "c01"}, {"id": "c02", "firecrawl": "on"}, {"id": "c03", "firecrawl": True}]})
        self.assertEqual([c["prompt"] for c in on["calls"]], [base.format(j) for j in ("c01", "c02", "c03")])
        self.assertEqual(off["calls"][0]["opts"], on["calls"][0]["opts"])

    DEEP_CARRY = ("**Deep carry.** This run carries a source run's jobs and evidence. The jobs "
                  "`RUN/local/prior-ids.json` lists under `jobs` are the source run's: whenever you find jobs by their "
                  "spec (a grep of `RUN/jobs/*.json` for a `key`, an item or a template, such as the red-team check jobs "
                  "or the jobs that serve a checklist item), skip those, whose keys and items are the source run's. "
                  "Their rows stay in `RUN/ledger.csv` as prior evidence, with items prefixed `prior:`.")

    def test_the_deep_carry_paragraph_is_appended_only_in_a_deep_carry(self):
        base = "Read /s/agents/writer.md and follow it exactly. Run: /p/research/r. Job: w01. Skill folder: /s."
        out = run_wave({**self.ARGS, "jobs": [{"id": "w01", "carry": "deep"}, {"id": "w02", "role": "writer",
                                                                                "carry": "deep", "firecrawl": "off"}]})
        self.assertEqual(out["calls"][0]["prompt"], base + "\n\n" + self.DEEP_CARRY)
        self.assertEqual(out["calls"][1]["prompt"], base.replace("w01", "w02") + "\n\n" + self.FIRECRAWL_OFF + "\n\n"
                         + self.DEEP_CARRY)
        on = run_wave({**self.ARGS, "jobs": [{"id": "w01"}, {"id": "w02", "role": "writer", "carry": "plain"}]})
        self.assertEqual([c["prompt"] for c in on["calls"]], [base, base.replace("w01", "w02")])

    def test_exact_model_ids_reach_agent_as_aliases(self):  # final review I7: agent() takes sonnet|opus|haiku|fable
        ids = {"c01": "claude-opus-5-5", "c02": "claude-sonnet-5-5", "c03": "claude-haiku-5-5",
               "c04": "claude-fable-5-2", "c05": "opus", "c06": "sonnet", "c07": "some-other-model"}
        out = run_wave({**self.ARGS, "jobs": [{"id": j, "model": m} for j, m in ids.items()] + [{"id": "c08"}]})
        models = {c["opts"]["label"].split()[0]: c["opts"].get("model") for c in out["calls"]}
        self.assertEqual(models, {"c01": "opus", "c02": "sonnet", "c03": "haiku", "c04": "fable", "c05": "opus",
                                  "c06": "sonnet", "c07": "some-other-model", "c08": None})
        from common import MODEL_IDS  # wave.js maps exactly the IDs common.py stamps
        pairs = dict(re.findall(r"\['(claude-[a-z0-9-]+)', '([a-z]+)'\]", WAVE.read_text()))
        self.assertEqual(pairs, {v: k for k, v in MODEL_IDS.items()})


if __name__ == "__main__":
    unittest.main()
