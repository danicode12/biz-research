# Playbook: discovery, and the depth stage's pass bars

A discovery question ("which venture-scale business should we start in 2027?") uses this whole playbook. Every depth run (`**Depth:** v1`) uses its **Pass bars** and **Controls**, whatever its question type: the rank judges read them, and `scripts/depth_rank.py` applies the code rules.

## Plan seeds
- Checklist seeds:
  - `[M]` inventory: new capabilities, each dated within 12 months by a non-vendor source
  - `[M]` long list: 20–30 capability × costly-workflow pairs (the first analysis writes `depth/longlist.json`)
  - `[M]` demand for each shortlisted idea, by rung (solution spend first)
  - `[M]` funds that led adjacent rounds at this stage in the last 18 months
  - `[M] [D]` the fundable thesis for the recommended idea
- Flag lines: `**Depth:** v1`, `**Question types:** discovery` (add `demand` or `fundraising` when the owner asks those directly), `**Firecrawl:** off`, `**Materiality:** 25%`.
- **Frozen question** (a PLAN.md section the owner approves with the plan): the decision, the options, the win condition, what does not count, the null result, and the Materiality gap. The grader replays the memo against it.

## Method
1. Directions for the thesis cards: capability-push, demand-pull, incumbent gap, regulated vertical, anomaly. (Decision questions: do something else, defer, contrarian, anomaly-led, folder-blind.)
2. Screens for every card: **a** the discriminating check and the control metric; **b** the absence sweep; **c** demand, buyer universe and price; **d** fundraising. Decision cards get **e** instead of b–d: channel access and payment terms. A second sweep by a different agent runs before the rank.
3. **Sweep families** (6): incumbent product, launch and roadmap pages; model-vendor product, launch and roadmap pages; startup directories; Crunchbase News; OpenVC; the target market's language. Every query is logged.
4. **Recall control:** each sweep must also find the consensus card's named players and the card's control. A sweep that misses one cannot support an absence: its absence is void.
5. **Controls:** on discovery, the closest shut-down startup of the last capability wave, tested on its premises, not on its recalled outcome; on decision questions, a named firm that tried the option and quit, else `none-findable` (one tier down).
6. **M6 referee plan:** unit economics, distribution and sales cycle, platform absorption, task reliability; argue that this round does not get done; would this demand signal have predicted the control's failure?
7. **Regulation (core):** every regulatory premise is an assumption in the chain. Each load-bearing one gets a `flag:` collect job that captures the primary text with its section and effective date. The memo states "Supersession and program status not swept". A regulated-vertical card carries its clearance path as a named assumption, not as a bar.

## Pass bars
**Frozen defaults [J]: N = 3, X = 10%.** N is the most funded direct competitors B2 allows; X is the largest share of the bottom-up buyer universe B3 may need for about $100M ARR. PLAN.md may only tighten them, with the line `**Discovery bars:** N <n> · X <x>%`.

Bars are read from rows or calc rows at rank time, never from judgment alone. Tiers are lexicographic: the first group decides before the second is counted. Every card also carries **B0**: a card whose argument certifies its own control drops one tier.

| Type | First group (decides) | Second group |
|---|---|---|
| Discovery | **B1** the capability is dated within 12 months by a non-vendor source, and a non-vendor row shows performance on a matching task at the card's threshold. **B2** crowdedness: at most N funded direct competitors in the union of both sweeps, or a verified absence (both sweeps logged at least 4 of the 6 families, found none, and passed the recall control); vendor launch and roadmap pages count as competitors. **B3** venture arithmetic (calc) on a bottom-up buyer universe. **B4** demand (below) | B5, B6 |
| Demand | **B4** at least 1 solution-spend signal (spend on incumbent tools or services; RFPs naming the solution category; paid pilots or waitlists of a comparable product) plus 1 more at the behavioural rung or above, at least the control's on the same metric. Job posts and search trends are pain proxies and never count | — |
| Fundraising | **B5** at least 3 funds that led a round at this stage in an adjacent (not direct) category in the last 18 months, each from a Crunchbase News, SEC Form D or press row (Form D lacks the lead, stage and valuation: those come from press). **B6** the sourced next-round bar is no higher than what at least 2 comparable rounds reached on a similar round size within the runway (calc; burn and ramp are labelled judgment inputs) | — |
| Decision | **D1** the option's value under the frozen win condition, on its own universe (calc). **D2** channel access: a row showing that a non-incumbent won such work in the last 24 months. **D3** cash cycle: a payment-terms row, with working capital within the owner's limit (calc). **D4** gated EV > 0, with the base case passing its forward gate (calc) | **Q1** two methods agree within the plan's gap. **Q2** a tie-out to the carried total, only for cards that claim the commercial market (N/A, with why, for the rest) |
| Market, growth | **Q1** and **D4**; growth also **B4**, on bid and price-request records | — |

A run with several question types uses the union: a bar in any type's first group is in the first group.

## Deliverable sections (discovery)
- **Fundable thesis:** why now (with the B1 row), the wedge, the round size and use of funds, the milestones (B6), the named funds (B5), and the top risk.
- The lead card's chain, each credited departure, the sweeps (families searched, names found, competitors), demand by rung, and Residue.
