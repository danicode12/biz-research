# biz-research

A Claude Code skill for business research: market and trend analysis, growth strategy, and (soon) acquisition evaluation.

1. **Interview:** it asks the few questions that change the plan, including how big the effort should be.
2. **Plan:** a PLAN.md with key questions and a yes/no checklist that defines "done". You approve it once.
3. **Autonomous run:**
   - parallel researcher agents search the built-in index and Firecrawl in English and Spanish;
   - every claim keeps a verbatim quote from a saved page;
   - official data (BLS QCEW, Census, FRED) is pulled with provenance;
   - independent verifiers re-check the claims everything rests on.
4. **Deliverable:** a decision memo where every number cites evidence. A script blocks delivery on any unsupported number, and an independent grader checks the result.

**Install:** see [INSTALL.md](INSTALL.md). **Milestones:** M1 Quick tier (this release) → M2 Deep/Campaign engine with usage-aware pause and auto-resume → M3 company documents and confidentiality → M4 evaluation.

**Layout:**
- `SKILL.md`: the conductor's instructions
- `agents/`: role cards
- `scripts/`: bookkeeping, with tests in `tests/`
- `references/`, `playbooks/`, `templates/`
- `config/shared-keys.env`: free shared keys (private repo only)
