# biz-research

A Claude Code skill for business research: market and trend analysis, growth strategy, and (soon) acquisition evaluation.

1. **Interview:** it asks the few questions that change the plan, including how big the effort should be.
2. **Plan:** a PLAN.md with key questions and a yes/no checklist that defines "done". You approve it once.
3. **Autonomous run:**
   - parallel researcher agents search the built-in index and Firecrawl in English and Spanish;
   - every claim keeps a verbatim quote from a saved page;
   - official data (BLS QCEW, Census, FRED) is pulled with provenance;
   - independent verifiers re-check the claims everything rests on.
4. **Deliverable:** a two-page owner brief over a decision memo, where every number cites evidence. A script blocks delivery on any unsupported number in either, and an independent grader checks both.

**Install:** see [INSTALL.md](INSTALL.md). **Deep and Campaign runs need auto mode** (set it before approving the plan): their workflow agents can't answer permission prompts. **Milestones:** M1 Quick tier → M2 (this release) Deep and Campaign engine: waves, pilots, a stop rule in code, usage-aware pause and auto-resume, verification with adjudication, estimates, red team, xlsx model → M3 company documents and confidentiality → M4 evaluation.

**Layout:**
- `SKILL.md`: the conductor's instructions
- `agents/`: role cards
- `scripts/`: bookkeeping, with tests in `tests/`
- `engine/wave.js`: the wave workflow (launched by file path)
- `hooks/`: the mod: usage file, auto-resume, raw Firecrawl capture
- `references/`, `playbooks/`, `templates/`
- `config/shared-keys.env`: free shared keys (private repo only)
