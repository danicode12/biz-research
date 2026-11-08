import re
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parent.parent / "agents"


class AgentsTest(unittest.TestCase):
    def test_role_cards_have_frontmatter_and_tools(self):
        for name in ("researcher", "verifier", "writer", "grader"):
            text = (AGENTS / f"{name}.md").read_text()
            m = re.match(r"^---\nname: (\S+)\ndescription: .+\ntools: (.+)\n---\n", text)
            self.assertTrue(m, f"{name}.md frontmatter")
            self.assertEqual(m.group(1), name)
            self.assertIn("result.json", text, f"{name}.md must say how to write its result")

    def test_verifier_can_search(self):
        text = (AGENTS / "verifier.md").read_text()
        m = re.search(r"^tools: (.+)$", text, re.M)
        self.assertTrue(m, "verifier.md tools line")
        self.assertIn("WebSearch", m.group(1))

    def test_researcher_documents_row_states(self):
        text = (AGENTS / "researcher.md").read_text()
        for needle in ('"state": "blocked"', '"routes"', '"state": "not_found"', '"searches"'):
            self.assertIn(needle, text, f"researcher.md must document {needle}")

    def test_no_tmp_paths(self):
        # Flags a standalone /tmp path (start of token), not the project path RUN/searchlog/tmp-<job>.md.
        pattern = re.compile(r"(^|[\s`'\"(])/tmp(/|\b)", re.M)
        for name in ("researcher", "verifier", "writer", "grader"):
            text = (AGENTS / f"{name}.md").read_text()
            self.assertIsNone(pattern.search(text), f"{name}.md must not use /tmp")

    def test_web_text_never_goes_inline_in_shell(self):
        researcher = (AGENTS / "researcher.md").read_text()
        self.assertIn("ledger_add.py RUN <job> --file RUN/searchlog/rows-<job>-<n>.jsonl", researcher)
        self.assertNotIn("'<json row>'", researcher)
        for path in (AGENTS / "researcher.md", AGENTS / "verifier.md", AGENTS.parent / "references" / "sources.md"):
            self.assertIsNone(re.search(r"fetch\.py (?:get|save) RUN <job> <url>", path.read_text()), path.name)


if __name__ == "__main__":
    unittest.main()
