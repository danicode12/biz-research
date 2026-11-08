# Playbook: market and trend ("is X growing, and will it keep growing?")

## Plan seeds
- Checklist seeds:
  - `[M]` current size, in two ways (bottom-up counted units × price, and a top-down or supply check), with the gap explained
  - `[M]` growth over several base years, with shocks named
  - `[M]` drivers and what is changing
  - `[M]` 5-year outlook with a likelihood band, confidence and indicators
  - competitors/structure (optional)
- Coverage check first: which datasets cover this geography and industry code? (For PR see `geo-pr.md`.)
- Pull official data before searching the web (`govdata.py`): QCEW (establishments, employment, wages, quarterly, keyless), CBP (establishments, employment, payroll), FRED (macro series).

## Method
1. Reconcile definitions before combining numbers (NAICS code vs a survey's definition, employer vs nonemployer, establishments vs firms). Record the universe in each row's claim.
2. Size two ways and report both, plus the ratio between them. Never average across methods.
3. Growth: compute CAGRs with `calc.py` over at least two base years, and say why they differ.
4. Forecast in this order:
   1. base rate (the same industry in comparable places)
   2. drivers
   3. 3–4 scenarios
   4. a likelihood band
   5. indicators with thresholds, data sources and review dates
   6. what would change our mind
5. Treat vendor "market size/CAGR" reports as CLAIMs, reliability D, unless their method is disclosed and checked against bottom-up data.
6. Check every benchmark survey for bias: who answered, how many, who paid for it, and whether the distribution is plausible.

## Deliverable sections (added to memo.md)
- Size (two methods + bridge).
- Growth table (window, CAGR, IDs).
- Drivers.
- Outlook (scenarios, band, confidence, indicators table: indicator, threshold, source, review date).
