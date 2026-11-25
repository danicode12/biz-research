"""The conductor-facing text of the depth-stage prerequisites: one needle per change (Plan A)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DepthDocsTest(unittest.TestCase):
    def test_engine_md_documents_the_prerequisites(self):
        eng = (ROOT / "references" / "engine.md").read_text()
        for must in ("## 7. Plan flags and deep carry", "preflight.py RUN --session-model", "status.py resume-point RUN",
                     "If `fired` is `frozen`, go to §4.1", "carry research/<new> --from research/<source> --deep",
                     "prior.py pack RUN all", "prior.py cited RUN", "manifest.py add RUN", "usage.py effort-factor RUN",
                     "ignore the prior jobs listed in `RUN/local/prior-ids.json`", "returns the existing job's ID"):
            self.assertIn(must, eng)
        s1 = eng[eng.index("## 1. Before the first wave"):eng.index("## 2. The collection loop")]
        s5 = eng[eng.index("## 5. Resume"):eng.index("## 6. Pacing")]
        self.assertIn("preflight.py RUN", s1)  # T7 (a): at the start
        self.assertIn("§1 step 1's preflight", s5)  # T7 (a): at every resume

    def test_prior_jobs_are_skipped_through_the_launch_prompt_not_the_cards(self):  # cards stay baseline bytes
        for card in ("writer", "analyst"):
            self.assertNotIn("prior-ids.json", (ROOT / "agents" / f"{card}.md").read_text(), card)
        self.assertIn("`RUN/local/prior-ids.json` lists under `jobs`", (ROOT / "engine" / "wave.js").read_text())

    def test_the_final_review_doc_fixes(self):
        eng = (ROOT / "references" / "engine.md").read_text()
        skill = (ROOT / "SKILL.md").read_text()
        camp = (ROOT / "references" / "analysis-campaign.md").read_text()
        sec = lambda text, a, b: text[text.index(a):text.index(b)]  # noqa: E731
        # I5: the preflight on every start path, and one routing rule for an unapproved carry
        self.assertIn("preflight.py RUN --session-model", sec(skill, "## 2. Plan", "## 3. Run"))
        self.assertIn("every tier", sec(skill, "## 2. Plan", "## 3. Run"))
        self.assertIn("preflight.py RUN --session-model", sec(camp, "## 0. Carry-in", "## 1. Intake"))
        for doc in (skill, camp):
            self.assertIn("--deep", doc)
            self.assertIn("--frozen", doc)
        for doc in (skill, eng):
            self.assertNotIn("a carried run at references/analysis-campaign.md", doc)
            self.assertNotIn("a carried run: references/analysis-campaign.md", doc)
            self.assertIn("made by a plain `carry`", doc)
        self.assertIn("a deep carry, made by `carry --deep`, at §2 itself", skill)
        self.assertIn("SKILL.md §2 itself", eng)
        # T11-4: the preflight runs before the lock
        s1 = sec(eng, "## 1. Before the first wave", "\n2. ")
        self.assertLess(s1.index("preflight.py RUN"), s1.index("jobs.py lock RUN"))
        # T11-1: a frozen run still runs §4's targeted collects and their verification
        self.assertIn("§4's targeted collect jobs (analyst gaps, red-team checks, fix jobs) and their verify waves still run", eng)
        # I6: an explicit model only without a model map
        self.assertIn("only when the run has no model map", sec(eng, "3. **Estimates.**", "4. **Campaign only:**"))
        self.assertIn("with a model map", sec(eng, "2. **Red team:**", "3. **Write and grade:**"))
        # I7: the alias mapping is in code; effort is logged as "no error"
        contract = sec(eng, "- **Runtime contracts to confirm live.**", "- **Deep carry.**")
        for must in ("`claude-opus-5-5` as `opus`", "never edit mark-launch's args", '"effort: no error"'):
            self.assertIn(must, contract)
        self.assertNotIn("accepted", contract)

    def test_no_firecrawl_call_in_new_scripts(self):  # Firecrawl is banned in this project: nothing new calls it
        for name in ("prior.py", "manifest.py", "preflight.py"):
            self.assertIsNone(re.search(r"firecrawl_(search|scrape)", (ROOT / "scripts" / name).read_text()), name)


if __name__ == "__main__":
    unittest.main()
