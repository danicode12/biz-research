import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DocsTest(unittest.TestCase):
    def test_references_exist_and_use_contract_names(self):
        ev = (ROOT / "references" / "evidence.md").read_text()
        for term in ("not_found", "blocked", "quote_ok", "verdicts.jsonl", "result.json", "INFERENCE", "origin"):
            self.assertIn(term, ev)
        for name in ("sources", "rigor", "sizing"):
            self.assertTrue((ROOT / "references" / f"{name}.md").read_text().strip())

    def test_e2e_fix_rules_are_documented(self):
        self.assertIn("scenario table's weights", (ROOT / "agents" / "writer.md").read_text())
        self.assertIn("exactly one of `websearch`, `firecrawl`", (ROOT / "agents" / "researcher.md").read_text())
        ev = (ROOT / "references" / "evidence.md").read_text()
        for term in ("exactly one of `websearch`, `firecrawl`, `api`", "`unknown`", "dead_without_archive"):
            self.assertIn(term, ev)

    def test_playbooks_and_memo_template(self):
        for name in ("market-trend", "growth", "general", "geo-pr"):
            text = (ROOT / "playbooks" / f"{name}.md").read_text()
            self.assertIn("## ", text)
        memo = (ROOT / "templates" / "memo.md").read_text()
        for section in ("## Answer", "## Key judgments", "## Residue"):
            self.assertIn(section, memo)
        self.assertIn("Method counts in words", memo)  # resolve.py would block them as uncited numbers
        self.assertNotIn("ICD 203", (ROOT / "agents" / "writer.md").read_text())

    def test_skill_md(self):
        text = (ROOT / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---\nname: biz-research\ndescription: "))
        self.assertLessEqual(len(text.splitlines()), 300)
        head = text[:20000]  # invariants and the resume ritual must sit early (compaction keeps ~5k tokens)
        for must in ("## Invariants", "## Resume", "run_init.py", "jobs.py", "merge.py", "resolve.py"):
            self.assertIn(must, head)
        for must in ("K01", '--next "done"', "Fix list", "status.py log RUN launch", "@RUN/jobs/spec-tmp.json",
                     "never sent back again", "<launching step>", "`gaps` is non-empty", "fix_list", "Never grade a memo that fails resolve",
                     '--next "3.5 gap check"', "until `playbooks/acquisition.md` ships"):
            self.assertIn(must, text)

    def test_install_md_is_a_complete_procedure(self):
        text = (ROOT / "INSTALL.md").read_text()
        for must in ("git clone https://github.com/danicode12/biz-research", "setup.py install",
                     "setup.py configure", "setup.py verify", "native-binary/claude", "/mcp",
                     "plugin install firecrawl@claude-plugins-official", "python3 --version",
                     "gh auth status", "Ask the user", "continue INSTALL.md at step",
                     "gh auth setup-git", "skill installed at", "sort -V", "brew install gh",
                     "which project will hold research"):
            self.assertIn(must, text)

    def test_access_ladder_order_is_the_binding_one(self):
        order = "curl → jina → firecrawl → firecrawl stealth → playwright (owner logins) → wayback → alternate copies"
        for path in (ROOT / "references" / "sources.md", ROOT / "agents" / "researcher.md"):
            self.assertIn(order, path.read_text(), path.name)
        card = (ROOT / "agents" / "researcher.md").read_text()
        self.assertLess(card.index("--rung firecrawl-stealth"), card.index("--rungs wayback"))


if __name__ == "__main__":
    unittest.main()
