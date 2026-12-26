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
        self.assertIn("[run:verified_supported]", memo)  # counts are cited (B F7), never written in words to dodge resolve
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

    def test_engine_loop_is_documented_early_and_in_full(self):
        head = (ROOT / "SKILL.md").read_text()[:20000]
        for must in ("## Engine loop", "references/engine.md", "jobs.py lock RUN", "usage.py fit RUN", "usage.py pause RUN",
                     "status.py mark-launch RUN", "status.py mark-done RUN", "engine/wave.js"):
            self.assertIn(must, head)
        eng = (ROOT / "references" / "engine.md").read_text()
        for must in ("stoprule.py RUN", "jobs.py admit RUN", "jobs.py verify-batches RUN --adjudicate", "audit.py sample RUN",
                     "audit.py report RUN", "--agg median", "jobs.py unlock RUN", "END YOUR TURN", "Usage never limits scope",
                     "setup.py awake", "pilotreview", "## 5. Resume",
                     # review fixes after the plan (task 20 addendum)
                     "--cut", "check the launch", "last_round", '"xlsx"', "taper",
                     # a wave that never reports must not stall (task 20 fix)
                     "no Workflow call after it", "check /workflows", "never wait silently"):
            self.assertIn(must, eng)

    def test_final_review_fixes_are_documented(self):  # M2 final review: one needle per conductor-facing change
        docs = {
            "references/engine.md": [
                "act on it only if its `wave` is the wave STATUS shows in flight",  # C #52, A Task 20
                "when both waves ran the same single job",  # A I4
                "no `approval` line (in a carried run: none after its `carry` line; the carried log holds the source run's approval), the plan was never approved",  # C I1
                "fix it and run admit again",  # A M7
                "one Deep or Campaign run per project",  # B M9
                "is batched once more, then stays unverified",  # C I4
                "never measured for that window",  # ledger Task 7
                "up to a day late",  # B I6
                "keeping the latest window and its highest reading",  # B I5
                "not a checklist ID in `RUN/checklist.json`",  # C minor 7
                "never fires before one gap-finder round has run",  # A M10
                "and a collection wave after the latest admitted round",  # A re-review
                "(Campaign: only on 2 of 3 votes)", "highest-numbered `RUN/jobs/f<NN>.json`"],  # C re-review
            "SKILL.md": ["no `approval` line (in a carried run: none after its `carry` line; the carried log holds the source run's approval), the plan was never approved", "copy the template's `hints`"],  # C I1, C minor 9
            "references/evidence.md": [
                "pilotreview `p`", "Every formula starts with `=`", "R1C1", "is not in the quote", "--usable-facts",
                "2 of the 3", "never measured for that window", "only under its own job's ID",
                "refuses INFERENCE rows from any other job", "its own estimate row", "supports no number",
                "once at least one gap-finder round (admitted or spent) has run",
                "and a collection wave after the latest admitted round",
                "never a decimal comma", "merge rejects one found in any other shard",
                "as is or at a scale the row names"],
            "INSTALL.md": ["Command Line Tools", "Mac password", "continue INSTALL.md before step 1",
                           "if the user declines it, step 7's soffice and LibreOffice lines FAIL"],
            "agents/estimator.md": ["merge.py RUN --usable-facts"],
            "agents/analyst.md": ["each starting with `=`", "soffice not found"],
            "agents/gap-finder.md": ['"key": "estimate:<quantity>:<framing>"']}
        for path, needles in docs.items():
            text = (ROOT / path).read_text()
            for must in needles:
                self.assertIn(must, text, path)
        self.assertNotIn("python3 -c", (ROOT / "agents" / "estimator.md").read_text())

    def test_templates_and_sizing_offer_every_tier(self):
        self.assertIn("wave cap", (ROOT / "templates" / "PLAN.md").read_text())
        self.assertIn("Deep · Campaign", (ROOT / "templates" / "BRIEF.md").read_text())
        sizing = (ROOT / "references" / "sizing.md").read_text()
        self.assertNotIn("not yet available", sizing)
        self.assertIn("Usage never limits scope", sizing)

    def test_install_md_is_a_complete_procedure(self):
        text = (ROOT / "INSTALL.md").read_text()
        for must in ("git clone https://github.com/danicode12/biz-research", "setup.py install",
                     "setup.py configure", "setup.py verify", "native-binary/claude", "/mcp",
                     "plugin install firecrawl@claude-plugins-official", "python3 --version",
                     "Ask the user", "continue INSTALL.md at step", "skill installed at", "sort -V",
                     "which project will hold research", "The repo is public"):
            self.assertIn(must, text)

    def test_the_install_documents_describe_a_public_repo(self):  # a clone needs no GitHub login and no invitation
        for name in ("INSTALL.md", "README.md"):
            text = (ROOT / name).read_text()
            for gone in ("repo is private", "private GitHub repo", "gh auth", "gh repo clone", "brew install gh",
                         "collaborator access"):
                self.assertNotIn(gone, text, name)

    def test_ocpr_search_is_the_conductors_call(self):  # release review I1: agents' POST is refused in auto mode
        self.assertIn("never in a research agent", (ROOT / "playbooks" / "geo-pr.md").read_text())
        self.assertIn("Never OCPR's `/contract/search`: the conductor runs it", (ROOT / "agents" / "researcher.md").read_text())
        self.assertIn("never a research agent's", (ROOT / "references" / "sources.md").read_text())

    def test_access_ladder_order_is_the_binding_one(self):
        order = "curl → jina → firecrawl → firecrawl stealth → playwright (owner logins) → wayback → alternate copies"
        for path in (ROOT / "references" / "sources.md", ROOT / "agents" / "researcher.md"):
            self.assertIn(order, path.read_text(), path.name)
        card = (ROOT / "agents" / "researcher.md").read_text()
        self.assertLess(card.index("--rung firecrawl-stealth"), card.index("--rungs wayback"))

    def test_estimate_framings_have_distinct_bases(self):  # A F6, B known issue 5
        eng = (ROOT / "references" / "engine.md").read_text()
        for must in ('"base": "<the reference class', "full-cycle series", "`method` ends with `shared sources: `",
                     "rebuild the ensemble from the usable estimates", "converted first with its own calc row",
                     "whose claim starts `<quantity> (median of`"):
            self.assertIn(must, eng)
        self.assertIn("your job's `base`", (ROOT / "agents" / "estimator.md").read_text())
        self.assertIn("`unit` is your spec's `unit`, verbatim", (ROOT / "agents" / "estimator.md").read_text())
        self.assertIn("a `base`", (ROOT / "agents" / "gap-finder.md").read_text())
        ev = (ROOT / "references" / "evidence.md").read_text()
        for must in ("--mixed-units", "shared sources", "`framing` and `base`"):
            self.assertIn(must, ev)

    def test_analysis_rigor_is_documented(self):  # A F2, F3, F4, F11, F13
        analyst = (ROOT / "agents" / "analyst.md").read_text()
        for must in ("**Universe table**", "**Decision rule**", "probability-weighted expected value", "**Units:**",
                     "is a model output", "**Weakest input:**", "`shared sources: `", "Never average",
                     "**Two-series gap test:**", "misses the largest firms"):
            self.assertIn(must, analyst)
        self.assertIn("weakest load-bearing input", (ROOT / "references" / "rigor.md").read_text())
        self.assertIn("universe table", (ROOT / "playbooks" / "market-trend.md").read_text())
        self.assertIn("worst case under the gate", (ROOT / "playbooks" / "growth.md").read_text())
        self.assertIn("**Geography and universe for every headline number:**", (ROOT / "templates" / "PLAN.md").read_text())
        self.assertIn("**Geography and universe**", (ROOT / "SKILL.md").read_text())
        self.assertIn("is a model output", (ROOT / "references" / "evidence.md").read_text())

    def test_the_delivery_gate_is_documented(self):  # B F7, A F9, A F12
        ev = (ROOT / "references" / "evidence.md").read_text()
        for must in ("## Delivery gate", "`[run:<key>]`", "`[brief]`", "`not_in_memo`", '"verification" (ledger rows by verdict'):
            self.assertIn(must, ev)

    def test_grades_have_a_severity_and_analysis_failures_reach_the_analyst(self):  # B F7; A F2, F3, F11
        grader = (ROOT / "agents" / "grader.md").read_text()
        for must in ('"severity": "critical"', "`analysis`", "exactly when"):
            self.assertIn(must, grader)
        self.assertIn("## Fixes from the grader", (ROOT / "agents" / "analyst.md").read_text())
        self.assertIn('"key": "analyze:fix<n>"', (ROOT / "references" / "engine.md").read_text())
        skill = (ROOT / "SKILL.md").read_text()
        for must in ("`analysis` after the numbers are rebuilt", "If the grade job is done (`RUN/jobs/<g>.done`)",
                     "is no grade, whatever its grade.json says", "a rejected grade is never routed"):  # I7, R2
            self.assertIn(must, skill)
        self.assertIn("check both rules on your grade.json", grader)
        self.assertIn('"severity": "critical|minor"', (ROOT / "references" / "evidence.md").read_text())

    def test_the_owner_brief_and_the_graders_passes(self):  # A F5, F8, F9, F10; B F7
        brief = (ROOT / "templates" / "owner-brief.md").read_text()
        for must in ("## The answer", "## What could change the answer", "[^1]:"):
            self.assertIn(must, brief)
        writer = (ROOT / "agents" / "writer.md").read_text()
        for must in ("=== BRIEF ===", "brief.md --brief", "`[run:<key>]`", "resolve.py RUN --stats", "`[brief]`",
                     "written in digits", "Nothing the ledger answers is called open", "Claims say what their rows say",
                     "`shared sources: none`"):
            self.assertIn(must, writer)
        self.assertNotIn("in words or with calc IDs", writer)
        grader = (ROOT / "agents" / "grader.md").read_text()
        for must in ("**Claim support:**", "**Residue against the ledger:**", "**Comparability:**", "**Decision rule:**",
                     "**Model:**", "**Brief:**", "brief.md --brief", "every count in words there", "`not_in_memo`"):
            self.assertIn(must, grader)
        skill = (ROOT / "SKILL.md").read_text()
        for must in ('"brief":"deliverables/brief.md"', "brief.md --brief", "=== BRIEF ===", "RUN/stop.json",
                     "failed the final source check", "or nothing was left to try",
                     "the conductor's only edits to the deliverables"):
            self.assertIn(must, skill)
        self.assertIn("an owner brief and a memo, always", (ROOT / "references" / "sizing.md").read_text())

    def test_analyst_gaps_run_before_the_red_team(self):  # B F6, F8
        eng = (ROOT / "references" / "engine.md").read_text()
        for must in ('"key": "analyst:<a>:<n>"', '"key": "analyze:gaps", "delta": "<a>"', "holds a writer or grader",
                     "before the write job", "`fix:<round>:<n>`"):
            self.assertIn(must, eng)
        self.assertIn("`analyst:<delta>:`", (ROOT / "agents" / "analyst.md").read_text())
        self.assertIn("latest `RUN/analysis/a*.md`", (ROOT / "agents" / "red-teamer.md").read_text())  # M8
        self.assertIn("`analyst:` or `fix:`", (ROOT / "references" / "evidence.md").read_text())

    def test_the_interview_asks_what_would_flip_the_answer(self):  # A F12, B M8
        sizing = (ROOT / "references" / "sizing.md").read_text()
        for must in ("**Facts that would flip the answer**", "## Agent estimate", "195 agents"):
            self.assertIn(must, sizing)
        plan = (ROOT / "templates" / "PLAN.md").read_text()
        for must in ("## Answers that would change the recommendation", '"Agent estimate"'):
            self.assertIn(must, plan)
        skill = (ROOT / "SKILL.md").read_text()
        for must in ("the answers that would change the recommendation", "keep every `[M]` seed", "cite them `[brief]`"):
            self.assertIn(must, skill)
        self.assertIn("**Owner facts that could change the answer:**", (ROOT / "templates" / "BRIEF.md").read_text())

    def test_playbooks_name_the_benchmarks_the_deep_run_missed(self):  # A F12
        mt = (ROOT / "playbooks" / "market-trend.md").read_text()
        for must in ("EC1700NAPCSINDPRD", "EC1700CLCUST", "HURDAT2"):
            self.assertIn(must, mt)
        pr = (ROOT / "playbooks" / "geo-pr.md").read_text()
        for must in ("Hawaii", "solicitud de cotización", "HURDAT2"):
            self.assertIn(must, pr)

    def test_lessons_are_research_lessons_and_skill_defects_go_elsewhere(self):  # B F9
        skill = (ROOT / "SKILL.md").read_text()
        for must in ("status.py lessons RUN", "research/_kb/SKILL-ISSUES.md", "names a source, a query or a route"):
            self.assertIn(must, skill)

    def test_gap_finders_leave_estimates_to_verification_and_skill_reads_without_sed(self):  # B M9, M5, M7
        self.assertIn("estimate ensemble after collection", (ROOT / "agents" / "gap-finder.md").read_text())
        skill = (ROOT / "SKILL.md").read_text()
        for must in ("never `sed`", "@RUN/jobs/specs-tmp.jsonl"):
            self.assertIn(must, skill)
        self.assertNotIn("8,000", (ROOT / "references" / "evidence.md").read_text())

    def test_the_owner_pause_is_documented(self):  # B F11
        eng = (ROOT / "references" / "engine.md").read_text()
        for must in ("usage.py pause RUN --owner", "`owner: true`", "usage.py resume RUN", "paused by the owner; then",
                     "`pause` (no `owner`)"):
            self.assertIn(must, eng)
        self.assertLess(eng.index("`pause` with `owner: true`"), eng.index("`pause` (no `owner`)"))  # M3: read first
        self.assertIn('"pause biz-research"', (ROOT / "SKILL.md").read_text())
        self.assertIn('"pause biz-research"', (ROOT / "templates" / "PLAN.md").read_text())

    def test_analysis_campaign_fixes_from_the_task_10_review(self):  # C1, I2, I8
        ref = (ROOT / "references" / "analysis-campaign.md").read_text()
        self.assertIn("Confidential client: never put the client's name together with a number, an internal account or "
                      "division name, or any figure from this run's internal records into a search or a URL.", ref)
        for bad in ("confidentiality hint from the plan", "the plan's confidentiality hint", '"fix":'):
            self.assertNotIn(bad, ref)
        for must in ("analysis-campaign <section>.<step>", '"fix_list": [<the check', '"watch": [', "redteam-<n>.md",
                     "--seed <n+1>", "intake:<slug>:<n>", "annex.md"):
            self.assertIn(must, ref)
        self.assertIn("`analysis-campaign <section>.<step>: ...`", (ROOT / "references" / "engine.md").read_text())
        self.assertIn("§1 steps 1, 2 and 7", (ROOT / "SKILL.md").read_text())

    def test_analysis_campaign_fixes_round_2(self):
        ref = (ROOT / "references" / "analysis-campaign.md").read_text()
        for must in ("never run these roles untyped", '"key": "redteam-strategy:<n>"', "`brief not public`",
                     "never to a collect job", '`"items": []`'):
            self.assertIn(must, ref)
        self.assertNotIn('"key": "redteam:<n>"', ref)
        eng, skill = (ROOT / "references" / "engine.md").read_text(), (ROOT / "SKILL.md").read_text()
        for doc in (eng, skill):
            self.assertIn("none after its `carry` line", doc)
        self.assertIn("(analysis campaign: `run_init.py carry` instead", skill)

if __name__ == "__main__":
    unittest.main()
