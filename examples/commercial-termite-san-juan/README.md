# Example run: commercial termite contracts, San Juan metro

Files copied from one real run (2026-11-25). Two edits were made for publication: one `[redacted]` mark in `BRIEF.md`, and the names of small local firms were replaced with labels ("Firm A" to "Firm O"). The Skill's real output names them, with sources.

**Question.** "Should a pest control company in Puerto Rico add commercial termite contracts in the San Juan metro over the next 3 years? How big is that segment, is it growing, and who serves it?"

**Tier.** Deep. The run was one arm of an evaluation, so interview answers and plan approval came from a prepared answer sheet, not a live user.

**Scale** (from `STATUS.md` and the full ledger):
- 208 jobs in 22 waves: 35 collect, 146 verify, 27 others.
- 1,674 evidence rows citing 369 URLs. 1,532 rows are marked found, and the quote-in-saved-page check passed on all 1,532.
- Verifier verdicts: 1,038 rows supported, 75 partial, 2 contradicted, 559 unverified (mostly computed rows, blocked pages and "not found" records).
- 2 h 22 min from plan approval to delivery. Usage is not reported: a second run shared the account.

**Answer.** Yes, only for a firm that already has commercial customers and a certified applicator with spare hours (likely, 55–80%); otherwise no. Confidence: low.

**Where it was weak.** The first grader pass failed with 7 critical findings, including a brief that overstated a competitor's hold on national accounts (`verification/g01.grade.json`). The second passed. The red team notes the probability is a sum of judgment weights. No Puerto Rico price data was found.

**Left out.** The full ledger, saved pages, job files and `model.xlsx`. `ledger-sample.csv` holds 42 rows.
