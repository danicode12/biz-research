import re
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parent.parent / "agents"


class AgentsTest(unittest.TestCase):
    def test_role_cards_have_frontmatter_and_tools(self):
        cards = sorted(AGENTS.glob("*.md"))
        self.assertGreaterEqual(len(cards), 5)
        for card in cards:
            text = card.read_text()
            m = re.match(r"^---\nname: (\S+)\ndescription: .+\ntools: (.+)\n---\n", text)
            self.assertTrue(m, f"{card.name} frontmatter (an omitted tools line inherits every tool)")
            self.assertEqual(m.group(1), card.stem)
            self.assertIn("result.json", text, f"{card.name} must say how to write its result")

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
        for card in AGENTS.glob("*.md"):
            self.assertIsNone(pattern.search(card.read_text()), f"{card.name} must not use /tmp")

    def test_pilot_reviewer_changes_templates_only_through_the_script(self):
        text = (AGENTS / "pilot-reviewer.md").read_text()
        self.assertIn("jobs.py template RUN <name> @RUN/jobs/spec-tmp-<job>.json", text)
        self.assertIn("never change scope", text)
        self.assertNotIn("Edit", re.search(r"^tools: (.+)$", text, re.M).group(1))

    def test_web_text_never_goes_inline_in_shell(self):
        researcher = (AGENTS / "researcher.md").read_text()
        self.assertIn("ledger_add.py RUN <job> --file RUN/searchlog/rows-<job>-<n>.jsonl", researcher)
        self.assertNotIn("'<json row>'", researcher)
        for path in (AGENTS / "researcher.md", AGENTS / "verifier.md", AGENTS.parent / "references" / "sources.md"):
            self.assertIsNone(re.search(r"fetch\.py (?:get|save) RUN <job> <url>", path.read_text()), path.name)

    def test_deep_pipeline_cards(self):
        red = (AGENTS / "red-teamer.md").read_text()
        self.assertIn("WebSearch", re.search(r"^tools: (.+)$", red, re.M).group(1))
        for needle in ("Premortem", '"checks"', "Capture evidence"):
            self.assertIn(needle, red)
        analyst = (AGENTS / "analyst.md").read_text()
        self.assertIsNone(re.search(r"WebSearch|WebFetch|mcp__", re.search(r"^tools: (.+)$", analyst, re.M).group(1)))
        for needle in ("calc.py", "Never average", "ACH"):
            self.assertIn(needle, analyst)
        self.assertIn("red-team finding", (AGENTS / "writer.md").read_text())
        self.assertIn("red-team finding", (AGENTS / "grader.md").read_text())
        self.assertIn("## What changed since the last version",
                      (AGENTS.parent / "templates" / "memo.md").read_text())


    def test_every_command_a_card_runs_is_covered_by_the_allow_rules(self):  # final review (C I3)
        for card in AGENTS.glob("*.md"):
            for cmd in re.findall(r"`((?:python3|\S*\.venv/bin/python)\s[^`]*)`", card.read_text()):
                self.assertRegex(cmd, r"^(python3 S/scripts/|S/\.venv/bin/python S/scripts/)", f"{card.name}: {cmd[:60]}")

    def test_web_cards_never_fetch_around_fetch_py(self):  # B F4: 19 spoofed curl calls were denied
        for name in ("researcher", "verifier", "estimator", "red-teamer"):
            self.assertIn("never set a User-Agent", (AGENTS / f"{name}.md").read_text(), name)

    def test_cards_keep_files_in_the_run_and_read_skill_files_without_sed(self):  # B M5, M6
        for card in AGENTS.glob("*.md"):
            text = card.read_text()
            self.assertIn("never `sed`", text, card.name)
            self.assertIn("RUN/searchlog/tmp-<job>/", text, card.name)

    def test_analysis_campaign_cards_exist_and_have_no_web_tools(self):
        for name in ("tagger", "leaf-analyst", "card-checker", "reducer", "synthesizer", "integrator", "strategist",
                     "judge", "reader"):
            text = (AGENTS / f"{name}.md").read_text()
            tools = re.search(r"^tools: (.+)$", text, re.M).group(1)
            for web in ("WebSearch", "WebFetch", "firecrawl"):
                self.assertNotIn(web, tools, f"{name}.md must not have web tools (internal data)")
            self.assertIn("result.json", text)

    def test_card_contract_fixes_from_the_task_9_review(self):
        read = lambda n: (AGENTS / f"{n}.md").read_text()
        self.assertIn("pillar lowercased", read("leaf-analyst"))  # cards.card_problem refuses "P1_margin"
        for name in ("synthesizer", "integrator"):
            self.assertIn("fix_list", read(name), name)  # the model gate reruns them with a fix_list
        synth = read("synthesizer")
        self.assertNotIn("<p>", synth)
        self.assertNotIn(".venv/bin/python -c", synth)
        decision = read("writer").split("## Decision shape", 1)[1]
        self.assertIn("resolve.py", decision)
        self.assertIn("decision.md", decision)
        self.assertIn("--brief", decision)

    def test_card_fixes_from_the_task_10_review(self):  # I4, I5: confidential red team; fix_list and watch are read
        read = lambda n: (AGENTS / f"{n}.md").read_text()
        red = read("red-teamer")
        for must in ("`strategy`", "`brief`", "`RUN/ledger.csv`", "brief not public", "\"routes\""):
            self.assertIn(must, red)
        self.assertIn("Never open", red.split("`strategy`", 1)[1].split("ledger.csv", 1)[0])
        self.assertIn("fix_list", read("leaf-analyst"))
        self.assertIn("`watch`", read("card-checker"))
        self.assertIn("pass: false", read("reducer"))
        for name in ("researcher", "estimator", "red-teamer", "verifier"):
            self.assertIn("hints", read(name), name)

if __name__ == "__main__":
    unittest.main()
