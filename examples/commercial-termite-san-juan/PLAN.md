# Plan

**Question type and playbooks:** growth (segment entry) + market-trend + general, + geo-pr
**Tier:** Deep · **Estimated agents:** ~245 (11 evidence items × ~20 + 2 estimated quantities × 5 + ~15 planners, analyst, red team, writer, grader) · **Firecrawl credit budget:** 0 (Firecrawl is not available this run; WebSearch and fetch.py routes only)
**Engine (Deep and Campaign only):** wave cap — (tier default, 8 gap-finder rounds) · usage per job 1.0%
**Geography and universe for every headline number:** San Juan-Bayamón-Caguas, PR Metropolitan Statistical Area (CBSA 41980, OMB 2023 delineation; its municipio list is confirmed by job c01 and stated in the memo) · commercial termite control services: annual receipts (nominal USD) from termite prevention, treatment, fumigation and monitoring contracts sold to non-residential customers (businesses, institutions, government, and condominium/multifamily associations), excluding single-family residential work (data for Puerto Rico as a whole, other states or all pest control is converted with a stated factor, never relabelled)

## Key questions (killer variables first)
1. How big is commercial termite work in the San Juan MSA today (annual receipts and number of commercial accounts), sized two ways (top-down from pest-control receipts × termite share × commercial share; bottom-up from commercial properties × treated share × price), with the gap explained?
2. Is it growing? 10-year history of the parent industry in the MSA and PR, and of the drivers (commercial building stock and construction, hotels, condos, government buildings, termite pressure), with shocks (Hurricanes Irma/María 2017, Fiona 2022, the pandemic) named; what is the 2027–2029 outlook with a likelihood band?
3. Who serves it: national chains (Rentokil Terminix incl. former Oliver Exterminating and Terminix PR, Orkin/Firm O) and local firms; do they hold long-term commercial or public contracts; how concentrated is it?
4. What does it take to win and serve commercial termite contracts: licensing (PR Department of Agriculture pesticide applicator categories, fumigation), equipment, labor, pricing and contract terms, margins?
5. The public channel: ASG pools and OCPR-registered contracts for fumigation/termite services by agencies and municipios in the MSA: size, holders, and which a newcomer can enter.
6. Which alternative (a) add commercial termite, (b) stay, (c) commercial general pest only, (d) delay wins, under which values of the owner's unknown facts?

## Answers that would change the recommendation
- Existing commercial account base and referral channels: unknown (owner has no data) → scenario: none / some (cross-sell base) / many; a cross-sell base makes (a) cheaper and faster.
- Crew and licensed-applicator capacity (incl. fumigation certification): unknown → scenario: must hire/certify vs already certified; changes the investment and lead time.
- Maximum investment and accepted payback: unknown → scenarios for payback windows (1, 2, 3+ years); report the break-even contract count and the payback per scenario.
- Willingness to wait: unknown → bears on (d) delay.
- Whether competitors hold long-term contracts in the segment: unknown to the owner → researched (K09, K10); if incumbents lock most volume in multi-year contracts, the reachable share shrinks.

## Done-checklist (binary; the stop rule and the grader's rubric)
- [ ] K01 [M] The deliverable answers the owner's decision directly, with likelihood and confidence stated separately
- [ ] K02 [M] Every number in the deliverable traces to a ledger ID (resolve.py passes)
- [ ] K03 [M] The San Juan MSA's municipio list (Census/OMB definition) and the MSA's share of Puerto Rico pest control establishments, employment, payroll or receipts, from official data
- [ ] K04 [M] Current size of commercial termite work in the San Juan MSA in two ways (top-down: pest control receipts × termite product share × commercial customer share from Economic Census or comparable benchmarks; bottom-up: commercial properties × treated share × price), with the gap explained
- [ ] K05 [M] Growth over several base years (pest control receipts, establishments and employment in PR and the MSA; commercial building stock and construction), with shocks named
- [ ] K06 [M] Drivers and what is changing: termite species and pressure in PR, building stock and construction, tourism and hotels, condominiums, real-estate transaction inspections, regulation, hurricane base rate (NOAA)
- [ ] K07 [M] Published forecasts and leading indicators for 2027–2029 (Junta de Planificación and other forecasts, construction permits, cement sales, reconstruction funds), each with source, date and method
- [ ] K08 [M] [D] 3-year outlook (2027–2029) for the segment with a likelihood band, confidence and indicators with thresholds
- [ ] K09 [M] Who serves commercial termite work in the San Juan MSA: national chains and local firms, their services, scale, long-term contracts, and market concentration
- [ ] K10 [M] Public-sector channel: ASG pools and OCPR-registered fumigation/termite contracts with agencies, public corporations and municipios in the MSA (counts, values, holders, entry route)
- [ ] K11 [M] Economics of commercial termite contracts: prices and contract terms (per square foot, annual renewal, bait monitoring, fumigation), costs, margins, licensing and certification requirements, equipment and labor
- [ ] K12 [M] [D] Baseline of the owner's business from the owner's own data (all unknown per the brief: stated as unknown and modelled as scenarios)
- [ ] K13 [M] Which commercial sub-segments in the MSA are growing (hotels, condominiums, healthcare, retail, government, industrial/pharma, offices): market headroom
- [ ] K14 [M] [D] Lever inventory: alternatives (a)–(d) each sized with a $ range, investment, timeline and confidence
- [ ] K15 [M] [D] Ranked plan with a 100-day start, a staged gate and the conditions under which to proceed or stop
- [ ] K16 [M] [D] Recommendation for the decision with the values of each unknown owner fact that would flip it
- [ ] K17 Analogues: how pest control firms elsewhere (Hawaii, Florida, mainland) built or grew commercial termite work, with transferability caveats

## Workstreams and indicative jobs
| Job | Type | Question | Checklist items | Languages |
|---|---|---|---|---|
| d01 | datapull | QCEW 561710, San Juan MSA (C4198) and PR (72000), annual 2014–2025 | K03, K05 | — |
| d02 | datapull | CBP 2022 561710 by PR municipio | K03 | — |
| c01 | collect | MSA municipio list; MSA share of PR pest control (Island Areas census by municipio, CBP, QCEW) | K03 | en |
| c02 | collect | Termite product share and commercial customer share of pest control receipts (Economic Census product lines and class of customer: US, Hawaii, Florida; NPMA/PCT benchmarks) | K04 | en |
| c03 | collect | Bottom-up: commercial properties in the MSA (CBP establishments by municipio, condominiums, hotels, government buildings, CRIM property records), treated share and price | K04 | en, es |
| c04 | collect | Growth history: PR/MSA pest control receipts and establishments 2012–2025; commercial building stock and construction 2015–2025; shocks | K05 | en, es |
| c05 | collect | Termite pressure in PR: species (Cryptotermes brevis, Coptotermes gestroi, Nasutitermes), damage, UPR/USDA research, climate | K06 | en, es |
| c06 | collect | Regulation and inspections: PR Dept of Agriculture pesticide applicator certification and fumigation rules, building code termite provisions, WDI inspections in sales/financing | K06, K11 | es, en |
| c07 | collect | Forecasts and leading indicators: JP economic projections, construction permits, cement sales, CDBG-DR/FEMA reconstruction spending, hotel pipeline | K07 | es, en |
| c08 | collect | National chains in PR commercial termite: Rentokil Terminix (Oliver, Terminix PR), Orkin/Firm O, others; services, branches, deals, contracts | K09 | en, es |
| c09 | collect | Local firms offering commercial termite in the MSA: list, size, licensing, clients | K09 | es, en |
| c10 | collect | OCPR registry: fumigation/termite contracts by MSA agencies and municipios (POST route in geo-pr.md) | K10 | es |
| c11 | collect | ASG multi-award pools and bids for pest control/fumigation; municipal price requests | K10 | es |
| c12 | collect | Commercial contract economics: price per sq ft, contract terms, bait systems, fumigation costs, margins, equipment, labor (PR and benchmarks) | K11 | en, es |
| c13 | collect | Commercial sub-segment growth in the MSA: hotels/tourism, condominiums, healthcare, retail, offices, pharma/industrial | K13 | en, es |
| c14 | collect | Analogues: firms adding commercial termite elsewhere (Hawaii, Florida), outcomes and caveats | K17 | en |
| e (×5 each) | estimate | (1) annual commercial termite receipts, San Juan MSA, 2025; (2) nominal annual growth of that segment 2026–2029 | K04, K08 | — |

No fan-out of 5+ similar jobs is planned, so no templates; the gap-finder may add per-competitor jobs.

## Sources and coverage check
- Official data to pull (govdata.py): QCEW 561710 for the MSA (area C4198) and PR (72000), annual 2014–2025; CBP 2022 561710 by municipio. The 2017/2022 Economic Census of Island Areas (api.census.gov, by municipio), Economic Census product-line and class-of-customer tables for the US, Hawaii and Florida (collect jobs, keyed API).
- Geography coverage notes: per geo-pr.md (Nonemployer Statistics exclude PR; BEA PR GDP discontinued; use JP / Instituto de Estadísticas). Small-cell suppression is likely at MSA/municipio level for 561710; plan the MSA share from more than one source.
- Sites expected to block: estadisticas.pr (TLS; use Jina), fred.stlouisfed.org (plain curl fails; use api.stlouisfed.org), OCPR search (POST with token, geo-pr.md), Reddit; directories behind JS.

## Deliverable skeleton
- memo.md sections: Answer; Key judgments; Geography and universe; Size (two methods + bridge); Growth table; Drivers; Who serves it (competitor table; public channel); Contract economics; Outlook (scenarios, band, confidence, indicators table); Alternatives (a)–(d) and lever table; Scenarios for the owner's unknown facts and flip values; Ranked plan with 100-day start and gate; Evidence table; Method; Residue.
- brief.md: two-page owner brief. model.xlsx: segment size, entry economics (contracts, price, cost, investment, payback) and scenarios.

## Assumptions (dimensions the owner did not specify)
- "San Juan metro" = the Census San Juan-Bayamón-Caguas MSA (owner's instruction); the core 7 municipios can be shown as a sensitivity.
- "Commercial" includes condominium and multifamily associations, institutions and government, but not single-family homes; stated in every headline number.
- The owner's company facts are all unknown: modelled as scenarios (no account base / a modest commercial base; must certify vs already certified; payback 1/2/3+ years).
- Nominal USD; 2025 as the base year where data allows.
- Firecrawl is not available; collection uses WebSearch and fetch.py (curl, Jina, Wayback). Job budgets set Firecrawl to 0.
- Acquisition-style questions are out of scope; the decision is organic entry versus the alternatives.
- Prior run M1 numbers are reused only after re-verification in this run.

## Pause and resume
- Deep: the run pauses itself before a usage limit (the 5-hour or the weekly window) and the biz-research mod resumes it about 5 minutes after the window resets, as long as this session stays open and the Mac stays awake. If the session closed, say "continue biz-research 2026-11-25-trial-q1-termite". Usage never cuts scope. Never switch accounts mid-wave.
- To pause, say "pause biz-research".
- Usage mod: on
