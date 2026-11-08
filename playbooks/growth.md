# Playbook: growth strategy ("how should this business grow?")

## Plan seeds
- Checklist seeds:
  - `[M]` baseline of the owner's business, from the owner's own data
  - `[M]` which segments and geographies are growing (market headroom)
  - `[M] [D]` lever inventory, each lever sized with a $ range and confidence
  - `[M] [D]` ranked plan with a 100-day start
  - analogues: what worked for similar businesses elsewhere
- Owner context comes from the interview and from local files the owner points to. For M1, read small files directly; large document sets wait for M3.

## Method
1. Decompose growth first, then brainstorm:
   - momentum of the segments the business is in;
   - M&A or route-density options;
   - share-gain tactics.
2. Analogues: find businesses like this one elsewhere (e.g. mainland US) and what moved their numbers. Every transfer to the owner's market needs a caveat (Puerto Rico labor, licensing, climate, income).
3. Lever table: lever, current → target, $ impact range (a model output when the run has a model, else calc.py), timeline, investment, confidence (from ledger coverage), evidence IDs.
4. Rank by impact × feasibility × time. Keep only levers that are actionable and won't break the business.
5. Premortem on the top plan.
6. Decision rule: when the plan is staged (a pilot, a gate, an option to stop), model the gate as its own scenario looking forward (money already spent is ignored), check that the base case passes its own gate, and report each strategy's probability-weighted expected value and its worst case under the gate.

## Deliverable sections
- Baseline.
- Headroom.
- Lever table.
- EBITDA bridge (from calc rows).
- 100-day plan.
- KPI table (metric in a measured unit, such as revenue, accounts or price per square foot, never a modelled job-equivalent; current, target, review date).
