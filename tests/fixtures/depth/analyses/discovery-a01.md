# Analysis a01: tool-lending libraries, Phase 1 (evidence)

Synthetic test fixture. Every organisation, study, place and figure in this file is invented. It keeps the section layout and the citation forms of a real discovery-question analysis (rows cited in parentheses, bare in table cells, as ranges and as `row → calc` pairs), which is what the tests read.

Scope: the general playbook (rigor habits, `references/rigor.md`). No xlsx (`"xlsx": false`; no money question) and no estimate ensembles (PLAN.md assumption). Evidence: 24 collect jobs. 612 ledger rows: 471 supported, 66 partial, 2 contradicted, 73 unverified (verification/merge-summary.json).

**Geography and universe for every headline number (PLAN.md):** the fictional region of Northmere, 2019 to 2026. The universe is volunteer-run tool-lending libraries with at least one year of lending records.

Constructed numbers: calc-001 to calc-025 (evidence/calc.jsonl).

---

## 1. Universe table (every number that enters a ratio, gap or comparison)

| ID | Geography / org | Period | Measure | Unit of analysis | Reporting | Task class |
|---|---|---|---|---|---|---|
| c11-005 | Library A | 2024 | loans per member, median | per member-year | self-reported CLAIM, unverified | all lending |
| c11-006 | same | 2024 | same, 90th percentile | per member-year | same | same |
| c12-030 | Library B | 2023 | repair cost per 100 loans | per library-year | CLAIM D | power tools only |
| c12-029 | Library B (second site) | 2023 | same | per library-year | CLAIM D | same |
| c12-026 → calc-001 | Library C | 2022 | 380 late returns in about 70% of a year | per library-year | CLAIM E | mixed lending |
| c12-027 → calc-002 | Library C | 2023 | 62 late returns in about 25% of a year | per library-year | CLAIM E | same, after the deposit rule |
| c12-028 → calc-003 | Library D | 2024 | share of stock on loan per week | per library | CLAIM, partial | mixed |
| c12-032 | Library B | 2023 | opening sessions per week | per library | CLAIM D | all lending |
| c13-019 | Northmere council grant round | 2025 | total grant, all libraries | per round | FACT A, unverified | start-up funding |
| c13-020 | same | 2025 | grant per opening hour | per hour | FACT A, unverified | same |
| c13-021 | Northmere council survey | 2026 | volunteer hours per opening hour | per hour | FACT A, unverified | same |
| c13-026 | Library E | 2025 | items catalogued, two stock-takes | per stock-take | FACT A, unverified | inventory |
| c13-031 | Supplier price list (fictional) | 2026 | price per replacement drill | price | FACT A | n/a |
| c01-007, c01-008 | Library E, second stock-take | 2025 | items checked; items checked by a second person | per stock-take | FACT A | inventory |
| c14-001 | Northmere lending guide | 2026 | default loan length, days | per loan | FACT A | n/a |
| c15-042, c15-043 | Survey P | 2025 | damaged returns found of 100 planted | 10 libraries | FACT C | return inspection |
| c15-046, c15-047 | Survey Q | 2026 | planted-damage recall % | 8 tool classes | CLAIM/FACT C | return inspection |
| c16-013, c16-014 | Survey R | 2026 | F1 of damage detection % | 30 tools, 150 planted faults | C | return inspection |
| c17-006, c17-007 | Survey S | 2024 | reminder messages per late loan | per loan | FACT C | reminders |
| c17-013, c17-014 | Library F annual report | 2025 | on-time return % | per library | CLAIM C (self-published) | reminders |
| c18-003, c18-005 | Survey T | 2025 | rank correlation with realised renewals | 30 libraries | FACT C | membership forecasting |
| c19-011 | Survey U | 2026 | effective independent inspectors | 9-person panel | FACT C | return inspection |
| c20-025, c20-026 | Survey V | 2025 | % agreement with the repairer's verdict | returned tools | FACT B | return inspection |

**Mismatches, stated next to every number they touch below:**
- **Large library vs small library (calc-004 to calc-011).** Library A's figure is self-reported for one year (c11-005). The small-library side is a single site's records under the 2023 rules, which changed twice afterwards (c12-040, c12-041).
- **Grant in opening hours (calc-008).** The grant includes a one-off shelving purchase (c13-019), which opening hours do not buy. Only the running share is comparable.
- **Stock priced at 2026 replacement cost (calc-010).** The stock was bought over six years with no single price list (c01-076). It is a lower bound in a later year's prices.
- **Inspection surveys (calc-017, calc-018, calc-019).** These were measured on planted damage, not on ordinary returns. The direction of the effect transfers more safely than its size.
- **Survey T (calc-015).** One forecasting task (ranking 30 libraries); volunteer forecasts ranked near the bottom (c18-007).

---

## 2. The answer in brief (for the writer)

Libraries that last get their reliability mainly from two things that the short-lived ones in the sample lacked. The first is a second person who inspects every returned tool before it goes back on the shelf, and the second is a written rule for what happens when a tool comes back late or damaged.
- **A stable volunteer core.** A new library cannot buy this.
- **Independent checks in a loop.** Examples: a second inspector at return (c03-013, c04-014), a repairer's sign-off (c02-017), two separate stock counts (c21-012, c21-013), and inspectors who each look for one kind of fault (c01-023, c01-081, c01-080).

Longer opening hours help only where demand is spread through the week and only when returns are still inspected. Self-inspection by the borrower is not the driver (ACH, section 4).

The most relevant case is the one closest in size. Library E ran with ordinary volunteers (c01-001, c01-005), and about a fifth of its second stock-take was checked by a second person (calc-012 = 0.22). Its scale fits a small site:
- 60 items a session (c01-007) is under 4 sessions at the guide's default of 16 items an hour (calc-013 = 3.75).
- The guide's 1,000-item cap (c14-003) matches the first stock-take of about 1,000 items (c01-015).

What a small library cannot reproduce:
- **The building.** It was donated (c01-076).
- **A paid repairer.** Libraries A and B employ one (c13-023, c13-025).
- **Grant-scale stock.** Library A's median member borrows as much as 3 to 15 small-library members (calc-005 to calc-004), or about 32 members of the smallest site (calc-011). At the 90th percentile it is 30 to 146 (calc-007 to calc-006). Only the regional total (c13-011) is larger, and it has no number.

**Recommendation:** add a second-inspector rule and a written late-return rule before extending hours (section 6).
- Likelihood that inspected returns lower the repair bill within a year: likely (55-80%), about 60%.
- Likelihood that the difference is large enough for a volunteer treasurer to see in the accounts: unlikely (20-45%), about 40%.

Confidence is low to moderate. The direction has several independent origins, but nearly every effect size comes from planted-damage surveys, and no survey followed ordinary returns (c18-036, c19-036).

---

## 3. So-what findings

1. **Inspection at return is the largest measured lever.** Planted damage was caught in 71 of 100 cases with a second inspector and 38 of 100 without (c15-042, c15-043 → calc-017). Recall by tool class ranged from 44% to 90% (c15-046, c15-047 → calc-018). So what: write the inspection step into the return desk routine.
2. **Agreement between inspectors is lower than it looks.** Nine inspectors behaved like about three independent ones (c19-011), and their verdicts matched the repairer's 68% of the time against 81% for a trained volunteer (c20-025, c20-026 → calc-019). So what: three inspectors who look for different faults beat nine who look for the same one.
3. **Reminders move on-time returns a little.** One reminder per late loan raised on-time returns from 82% to 88% (c17-006, c17-007, c17-013 → calc-020); a second reminder added nothing measurable (c17-014). So what: send one.
4. **Deposits cut late returns but also cut loans.** Late returns fell from 380 to 62 on an annualised basis (c12-026, c12-027 → calc-001, calc-002) while loans per member fell 12% (c12-033 → calc-021). So what: test a deposit on power tools only.
5. **Forecasts of renewals by volunteers are weak.** Rank correlation with realised renewals was 0.21 for volunteers and 0.47 for a simple rule based on last year's loans (c18-003, c18-005 → calc-015). So what: use the rule.
6. **The grant does not scale with opening hours.** Grant per opening hour fell as hours rose (c13-020, c13-021 → calc-008, calc-009). So what: do not plan on grant income to fund longer hours.
7. **Stock records drift.** The two stock-takes at Library E disagreed on 9% of items (c13-026, c01-008 → calc-014); rows c22-001..012 list the items. So what: count twice a year.

## 4. ACH: what drives a library's survival

H1 = volunteer core. H2 = independent checks at return. H3 = opening hours. Each cell is C (consistent) or I (inconsistent).

| Evidence | H1 | H2 | H3 |
|---|---|---|---|
| Libraries A, B and E all inspect returns (c03-013, c04-014, c02-017) | C | C | C |
| Library D extended hours and closed within two years (c23-001 to c23-006) | C | C | I |
| Library C kept its volunteers and still lost a third of its stock (c24-002, c24-004) | I | C | C |
| Survey P and Survey Q (c15-042, c15-046) | C | C | C |
| Library F's on-time returns (c17-013) | C | C | I |

- **H2 leads**, with no inconsistencies. H1 is close behind. H3 is rejected.

## 5. Scenarios for a one-year trial of the inspection rule

| Scenario | Weight | Repair bill | Trigger |
|---|---|---|---|
| Low | 25% | unchanged (calc-022) | inspectors skip busy sessions (c25-003) |
| Base | 50% | down 20% (calc-023) | rule followed at 8 sessions in 10 (c25-004, c25-005) |
| High | 25% | down 35% (calc-024) | rule followed and a repairer signs off monthly (c25-006) |

The weighted figure is a 19% fall (calc-025).

## 6. Options and decision rule

- **(a) Inspection and late-return rules first, hours later.** Supported by findings 1, 2 and 6.
- **(b) Longer hours first.** Rejected by the ACH above (c23-001 to c23-006).
- **(c) Deposits on every tool.** Not supported: loans fall (calc-021).

Go if two volunteers can cover every return session for a quarter (c26-001, c26-002). Stop if on-time returns fall below 80% (c26-003).

## 7. Tie-outs (one quantity measured two ways)

| Quantity | Method 1 | Method 2 | Gap |
|---|---|---|---|
| Loans per member | lending log (c11-005) | member survey (c27-001) | 8% (calc-016) |
| Stock on loan | weekly count (c12-028 → calc-003) | catalogue status (c27-002) | 5 points (calc-006) |
| Repair cost per 100 loans | treasurer's accounts (c12-030) | repairer's invoices (c27-003, c27-004) | within 3% (calc-007) |

## 8. Contradictions settled or still open

- Library B's two sites report different repair costs (c12-030, c12-029). Settled: the second site lends no power tools (c27-005).
- Survey R's detection figure (c16-013, c16-014) is higher than Survey P's. Open: Survey R planted larger faults (c27-006).
- Rows c28-001..009 report reminder counts from three libraries with different definitions of "late". Open.

## 9. Weakest load-bearing input (sets confidence)

The second-inspector effect rests on planted damage (c15-042, c15-043). If ordinary damage is harder to see, finding 1 shrinks. The check that would settle it: a quarter of ordinary returns re-inspected by the repairer (c29-001, c29-002).

## 10. Premortem: "It is 2028 and the rule did not lower the repair bill. Why?"

1. Inspectors stopped inspecting on busy days (c25-003).
2. Damage moved from returns to wear, which inspection does not see (c29-003, c29-004).
3. The repairer's prices rose faster than the saving (c13-031, c29-005).
