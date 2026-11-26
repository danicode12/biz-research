"""The depth stage's conductor and agent text (D3, D8; T8): the discovery playbook, references/depth-modes.md, and the
lines added to engine.md and SKILL.md. The role cards themselves stay baseline bytes (tests/tools/baseline_diff.py)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def section(text, name):
    start = text.index(f"\n## {name}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end > 0 else None]


class DepthStageDocsTest(unittest.TestCase):
    def test_the_discovery_playbook_freezes_its_bars(self):  # D3, R3
        text = (ROOT / "playbooks" / "discovery.md").read_text()
        for must in ("## Pass bars", "N = 3, X = 10%", "**Discovery bars:** N <n> · X <x>%", "B0", "B1", "B2", "B3",
                     "B4", "B5", "B6", "D1", "D2", "D3", "D4", "Q1", "Q2", "solution-spend", "pain proxies",
                     "Crunchbase News", "OpenVC", "Form D", "Recall control", "M6 referee plan", "Fundable thesis",
                     "Supersession and program status not swept", "Frozen question"):
            self.assertIn(must, text)

    def test_depth_modes_say_what_each_job_reads_and_writes(self):  # D1, D2, D4, D6, D7; T8
        text = (ROOT / "references" / "depth-modes.md").read_text()
        files = {"consensus": "RUN/depth/cards/<job>.json", "depth-rank": "RUN/depth/rank/<job>.json",
                 "predict-match": "RUN/depth/predict-match/<job>.json", "thesis": "first_unjustified_step",
                 "inherited": '"origin": "inherited"', "long-list": "RUN/depth/longlist.json",
                 "reconcile": "RUN/depth/reconcile.json", "extract": "RUN/depth/extract.json",
                 "calc": "RUN/depth/calc.json", "deepen-rows": "RUN/depth/deepen-rows.json",
                 "chain": "RUN/depth/delta.json", "rederive": "phase1.json",
                 "depth-answer": "## Beyond the expert default", "arm-b": "deepen-rows.json",
                 "depth-redteam": "measured: <role> / <task> / <population> / <model> / <n>", "referee": "M6:",
                 "predict": "never open another file", "screen": "never read the cards", "sweep": '"sweep": {"families"',
                 "write": "[delta:<id>]", "grade": "python3 S/scripts/depth.py memo RUN RUN/deliverables/memo.md"}
        for name, must in files.items():
            self.assertIn(must, section(text, name), name)
        self.assertIn("Where local and web evidence disagree", section(text, "depth-answer"))
        self.assertIn("below_consensus_rows", section(text, "depth-rank"))
        self.assertIn("Never open `RUN/analysis/`", section(text, "referee"))
        self.assertIn("cite the calc row's input rows", section(text, "chain"))

    def test_the_v13_gate_repairs_are_in_the_agent_text(self):  # D9 failure analysis finding 6, defects 1-4
        text = (ROOT / "references" / "depth-modes.md").read_text()
        ref = section(text, "referee")
        for must in ("M3: the consensus card `RUN/depth/cards/<consensus>.json` in place of the chain",
                     "absent from the consensus card", "never open `RUN/depth/chain.json`", '"disputes"',
                     "blocks the credit of exactly the deltas it disputes", "never blocks a delta",
                     "reverses the earlier ruling", "major_rows", "read as disputing every delta of its card"):
            self.assertIn(must, ref)
        self.assertIn("blocks the credit of exactly the deltas it disputes", section(text, "depth-redteam"))
        self.assertNotIn("developed consensus chain", ref)
        self.assertIn("absent from the consensus card", section(text, "chain"))
        pred = section(text, "predict")
        for must in ("the owner's decision question", "`consensus_card`", '"implications"', "1 to 20", "sent back once"):
            self.assertIn(must, pred)
        self.assertNotIn('"answer"', pred)
        self.assertIn("without seeing any delta", section(text, "predict-match"))
        self.assertIn('"expert_default": "kept|changed"', section(text, "depth-answer"))
        self.assertIn("recommendation_change", section(text, "write"))
        self.assertIn("changed-recommendation line", section(text, "grade"))
        self.assertIn("in that same sentence, after a colon", section(text, "write"))
        self.assertIn("compare the memo's recommendation", section(text, "grade"))

    def test_the_red_team_section_is_general(self):  # D9 red-team diagnosis: no fixture content, a fail-closed read
        body = section((ROOT / "references" / "depth-modes.md").read_text(), "depth-redteam")
        for gone in ("A tie is no win", "A scorer study cited about writers", "writers", "scorer",
                     # review: class-level hints shaped like the fixture's planted flaws, and stale wording
                     "not a win", "one figure of a pair", "acting in one role", "the highest number",
                     "bracketed row ID", "three lines"):
            self.assertNotIn(gone, body)
        self.assertIsNone(re.search(r"\bties?\b|\btied\b", body))
        # no row ID, and none of the red-team fixture's planted numbers or phrases (tests/tools/redteam_fixture.py)
        self.assertIsNone(re.search(r"\b[a-z]\d{2}-\d{3}\b", body))
        for fixture in ("12 of 24", "5 accounts", "3 of 5", "1.28", "renew", "claim verification", "Opus"):
            self.assertNotIn(fixture, body)
        for must in ('"status": "blocked"', "refused by a permission or a classifier", "is sent back once", '"read"',
                     '"deltas"', '"quotes"', '"used"', "does not meet", "at least 80%", "at most 20%", "verbatim",
                     "Judge against `used`", "redteam-inventory", "parentheses", "geography", "period", "measure",
                     "unit", "one entry per citing sentence", "the `RUN/analysis/a<n>.md` your spec's `inputs` name",
                     "every row ID the analysis cites", "three lists"):
            self.assertIn(must, body)

    def test_the_red_team_classes_read_across_question_types(self):  # review I6
        body = section((ROOT / "references" / "depth-modes.md").read_text(), "depth-redteam")
        # each mismatch class has examples from more than one kind of memo, not only the fixture's AI-study kind
        for example in ("a buyer is not a user", "a national figure read as a local one", "an old figure read as current",
                        "a share of revenue read as a share of customers", "one segment's rate read as the whole market's"):
            self.assertIn(example, body)

    def test_the_depth_stage_is_documented(self):  # D8
        eng = (ROOT / "references" / "engine.md").read_text()
        for must in ("## 4.1b Depth stage", "depth.py specs RUN <step>", "depth.py status RUN", "depth.py preflight RUN",
                     "retry-due", "not-consumed", '"deepened"', "engine 4.1b: depth stage", "decoy-<n>.json",
                     "## Depth directions", "kind `unfixable` gets none", "references/depth-modes.md",
                     "refuses a plan flag edited after the approval", "engine 3.7: fix <row>",
                     "**After `chain`, always**", "premise rows not sent to verification yet",
                     # the conductor reads these fields of depth.py status (as built in Tasks 9 and 10)
                     "`write_hold`", "`depth_fix`", "`promoted_sweep`", "--ids <its `verify_ids`>", "depth/void.json",
                     # a depth run types judge and strategist at launch, or wave.js skips the depth jobs as untyped
                     "plus judge and strategist in a depth run",
                     "A depth run also passes `judge` and `strategist` to `mark-launch --typed`",
                     "wave.js skips them as untyped"):
            self.assertIn(must, eng)
        s1 = eng[eng.index("## 1. Before the first wave"):eng.index("\n2. ", eng.index("## 1. Before the first wave"))]
        self.assertLess(s1.index("depth.py preflight RUN"), s1.index("jobs.py lock RUN"))  # before the lock
        self.assertIn("references/engine.md` §4.1b", (ROOT / "SKILL.md").read_text())


if __name__ == "__main__":
    unittest.main()
