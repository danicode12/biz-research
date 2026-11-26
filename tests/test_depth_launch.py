"""Depth-stage launch prompts (cards stay baseline bytes): status.py mark-launch names each depth job's section of
references/depth-modes.md, engine/wave.js turns it into a paragraph, and the Python and JS effort lists agree."""
import json
import re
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
import run_init
import status
from test_wave_js import NODE, run_wave

ROOT = Path(__file__).resolve().parent.parent


def launch(run, ids):
    (run / "fit.json").write_text(json.dumps({"action": "launch", "jobs": ids, "trimmed": 0, "held": []}))
    return {a["id"]: a for a in status.mark_launch(run, ["judge", "researcher"])["jobs"]}


class MarkLaunchTest(unittest.TestCase):
    def test_depth_jobs_name_their_section(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            j = jobs.new_job(run, "judge", {"mode": "consensus", "key": "depth:consensus"})
            s = jobs.new_job(run, "collect", {"question": "q", "key": "screen:j01:a", "card": "j01", "group": "a"})
            b = jobs.new_job(run, "collect", {"question": "q", "key": "screen:j01:b", "card": "j01", "sweep": True})
            w = jobs.new_job(run, "write", {"deliverable": "deliverables/memo.md", "key": "write:1"})
            c = jobs.new_job(run, "collect", {"question": "q", "key": "plain"})
            args = launch(run, [j, s, b, w, c])
            self.assertEqual({k: a.get("depth") for k, a in args.items()},
                             {j: "consensus", s: "screen", b: "sweep", w: "write", c: None})

    def test_a_run_without_depth_gets_no_depth_arg(self):
        with tempfile.TemporaryDirectory() as d:
            run = run_init.new_run("base", root=f"{d}/research", day="2026-11-24")
            (run / "PLAN.md").write_text("# Plan\n**Tier:** Deep\n- [ ] K01 [M] a\n")
            run_init.write_checklist(run)
            w = jobs.new_job(run, "write", {"deliverable": "deliverables/memo.md"})
            self.assertNotIn("depth", launch(run, [w])[w])

    def test_a_no_flag_run_ignores_a_depth_named_mode_on_a_collect_job(self):
        """jobs.admit copies a gap-finder proposal's mode unvalidated: a baseline run must stay byte-for-byte baseline."""
        with tempfile.TemporaryDirectory() as d:
            run = run_init.new_run("base", root=f"{d}/research", day="2026-11-24")
            (run / "PLAN.md").write_text("# Plan\n**Tier:** Deep\n- [ ] K01 [M] a\n")
            run_init.write_checklist(run)
            ids = [jobs.new_job(run, "collect", {"question": "q", "key": f"p{m}", "mode": m})
                   for m in ("reconcile", "calc", "extract", "predict", "consensus")]
            args = launch(run, ids)
            for j in ids:
                self.assertNotIn("depth", args[j])
            for m in ("reconcile", "calc", "extract", "predict"):
                self.assertIsNone(dio.section_for(run, {"type": "collect", "mode": m}))

    def test_a_depth_run_maps_a_mode_only_for_its_own_job_type(self):
        with tempfile.TemporaryDirectory() as d:
            run = fx.make_run(d)
            self.assertIsNone(dio.section_for(run, {"type": "collect", "mode": "reconcile", "key": "x"}))
            self.assertEqual(dio.section_for(run, {"type": "analyze", "mode": "reconcile", "key": "analyze:reconcile"}),
                             "reconcile")
            self.assertEqual(dio.section_for(run, {"type": "collect", "mode": "reconcile", "card": "j01"}), "screen")
            for junk in (["reconcile"], {"mode": "calc"}, 7, None):  # agent-written mode: no crash, no section
                self.assertIsNone(dio.section_for(run, {"type": "collect", "mode": junk, "key": "x"}), junk)

    def test_every_section_has_its_heading(self):
        text = (ROOT / "references" / "depth-modes.md").read_text()
        for name in dio.SECTIONS + jobs.DEPTH_MODES:
            self.assertIn(f"\n## {name}\n", text, name)

    def test_the_sections_name_the_fields_the_checks_read(self):
        """The validators are the source of truth: each section names the fields its checks read."""
        text = (ROOT / "references" / "depth-modes.md").read_text()
        need = {
            "depth-rank": ("win_row", "date_row", "perf_row", "signals", "vs_control", '"led": true', "calc-",
                           "below_consensus_rows", "attack_holds", "certifies_control"),
            "sweep": ("found_names", "competitors", "must_include"),
            "consensus": ("players",),
            "thesis": ("capability-push", "folder-blind"),
            "chain": ("premise_rows", "calc-"),
            "referee": ('"rank": 1',),
            "depth-redteam": ("0 to 100", '"read"', '"used"', '"status": "blocked"', '"deltas"', '"quotes"',
                              "redteam-inventory"),
            "depth-answer": ("own rows",),
            "grade": ("claim", "mechanism", "writing"),
        }
        for name, words in need.items():
            body = text.split(f"\n## {name}\n", 1)[1].split("\n## ", 1)[0]
            for w in words:
                self.assertIn(w, body, f"{name}: {w}")


@unittest.skipUnless(NODE, "node is not installed")
class WaveDepthTest(unittest.TestCase):
    ARGS = {"run": "/p/research/r", "skill": "/s", "wave": 1, "stamp": "t", "typed": ["judge", "researcher"],
            "jobs": [{"id": "j01", "depth": "consensus"}, {"id": "c01", "depth": "../evil"}, {"id": "c02"}]}

    def test_the_depth_paragraph_is_appended_only_for_a_named_section(self):
        calls = {c["opts"]["label"].split()[0]: c["prompt"] for c in run_wave(self.ARGS)["calls"]}
        self.assertIn("\n\n**Depth stage, section `consensus`.**", calls["j01"])
        self.assertIn("section `## consensus` of /s/references/depth-modes.md", calls["j01"])
        for jid in ("c01", "c02"):
            self.assertNotIn("Depth stage", calls[jid])

    def test_an_untyped_depth_job_is_never_launched(self):  # final review M3: it may read owner notes or the local pack
        out = run_wave({**self.ARGS, "jobs": [{"id": "a01", "depth": "extract"}, {"id": "a02"}, {"id": "j01", "depth": "consensus"}]})
        self.assertEqual(sorted(c["opts"]["label"] for c in out["calls"]), ["a02 analyst", "j01 judge"])
        self.assertEqual(out["result"]["untyped"], {"a01": "untyped depth job: needs biz-research:analyst"})
        self.assertEqual(out["result"]["skipped"], ["a01"])
        out = run_wave({**self.ARGS, "typed": ["analyst"], "jobs": [{"id": "a01", "depth": "extract"}]})
        self.assertEqual(out["calls"][0]["opts"]["agentType"], "biz-research:analyst")

    def test_the_effort_lists_agree(self):  # final review: JS/Python EFFORTS parity
        m = re.search(r"const EFFORTS = new Set\(\[([^\]]*)\]\)", (ROOT / "engine" / "wave.js").read_text())
        self.assertEqual(tuple(re.findall(r"'([a-z]+)'", m.group(1))), common.EFFORTS)


if __name__ == "__main__":
    unittest.main()
