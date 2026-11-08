# Playbook: market and trend ("is X growing, and will it keep growing?")

## Plan seeds
- Checklist seeds:
  - `[M]` current size, in two ways (bottom-up counted units × price, and a top-down or supply check), with the gap explained
  - `[M]` growth over several base years, with shocks named
  - `[M]` drivers and what is changing
  - `[M]` published forecasts and leading indicators for the outlook, each with its source, date and method
  - `[M] [D]` 5-year outlook with a likelihood band, confidence and indicators
  - competitors/structure (optional)
- Coverage check first: which datasets cover this geography and industry code? (For PR see `geo-pr.md`.)
- Pull official data before searching the web (`govdata.py`): QCEW (establishments, employment, wages, quarterly, keyless), CBP (establishments, employment, payroll), FRED (macro series).
- Official benchmarks for shares: the Economic Census tables "Industry by Products for the U.S. and States" (2017: EC1700NAPCSINDPRD) and "Revenue by Class of Customer" (2017: EC1700CLCUST), and their 2022 counterparts, give a measured product share (e.g. termite work) and customer-class share (commercial vs residential) for the U.S. and each state. Pull them for the closest comparable states before borrowing a vendor or survey share; the Island Areas tables are thinner.
- Shocks: for a hurricane-exposed place, take the base rate from the record, not from memory: NOAA's Atlantic hurricane database (HURDAT2, nhc.noaa.gov/data) or NOAA Historical Hurricane Tracks (coast.noaa.gov/hurricanes) give how often a storm passed within a set distance over the last decades.

## Method
1. Reconcile definitions before combining numbers (NAICS code vs a survey's definition, employer vs nonemployer, establishments vs firms). Record the universe in each row's claim, and build the universe table (`agents/analyst.md`): geography, period, measure, unit of count, customer class and product scope for every number in a size or a ratio.
2. Size two ways and report both, plus the ratio between them, on PLAN.md's one geography and universe: convert a number for another area with an explicit factor (its own calc row), never by relabelling it. A benchmark share applies only to the population it measured. Never average across methods.
3. Growth: compute CAGRs with `calc.py` over at least two base years, and say why they differ. When two measures of one industry move apart (Census employment halves while receipts rise, as in Puerto Rico 2017–22), check the releases for a definition or coverage change before using either as a growth base, and say what you found.
4. Forecast in this order:
   1. base rate (the same industry in comparable places) and the base rate of shocks (hurricanes: HURDAT2)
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
