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

    def test_cards_skip_prior_jobs(self):
        for card in ("writer", "analyst"):
            self.assertIn("prior-ids.json", (ROOT / "agents" / f"{card}.md").read_text(), card)

    def test_no_firecrawl_call_in_new_scripts(self):  # Firecrawl is banned in this project: nothing new calls it
        for name in ("prior.py", "manifest.py", "preflight.py"):
            self.assertIsNone(re.search(r"firecrawl_(search|scrape)", (ROOT / "scripts" / name).read_text()), name)


if __name__ == "__main__":
    unittest.main()
