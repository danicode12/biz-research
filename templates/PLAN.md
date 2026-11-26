# Plan

<!-- Drafted by the conductor; the owner approves it once. Checklist lines must keep the form "- [ ] K01 [M] text" ([M] = mandatory; add [D] after it for a deliverable item, a synthesis the grader judges rather than a fact to find, e.g. "- [ ] K10 [M] [D] Go/no-go recommendation"). -->

**Question type and playbooks:** market-trend | growth | general (+ geo-pr when Puerto Rico is involved)
**Tier:** Quick · **Estimated agents:** N researchers + N verifiers + writer + grader (Deep and Campaign: references/sizing.md "Agent estimate") · **Firecrawl credit budget:** 100
<!-- Analysis campaign only: **Carry:** <source run folder> · and "gap cap N" on the Engine line (default 40; references/analysis-campaign.md). -->
**Engine (Deep and Campaign only):** wave cap — (gap-finder rounds; leave blank for the tier default: Deep 8, Campaign 30; to set one, put the number of rounds right after the words) · usage per job 1.0% (the estimate of 5-hour usage per agent; measured waves replace it)
<!-- Default cap if you don't set one: Deep 8, Campaign 30 gap-finder rounds. -->
**Geography and universe for every headline number:** <one geography, e.g. San Juan metro (the 7 core municipios)> · <customer universe and product scope, e.g. commercial accounts including condominium associations, termite work> (data for another area or universe is converted with a stated factor, never relabelled)

## Key questions (or must-be-true hypotheses, killer variables first)
1.

## Answers that would change the recommendation
<!-- Facts only the owner knows (asked in the interview's second call), each with the owner's answer or "open", and how the recommendation changes with it. -->
- <fact>: <the owner's answer, or open> → <how it changes the recommendation>

## Done-checklist (binary; the stop rule and the grader's rubric)
- [ ] K01 [M] The deliverable answers the owner's decision directly, with likelihood and confidence stated separately
- [ ] K02 [M] Every number in the deliverable traces to a ledger ID (resolve.py passes)

## Workstreams and indicative jobs
| Job | Type | Question | Checklist items | Languages |
|---|---|---|---|---|

## Sources and coverage check
- Official data to pull (govdata.py):
- Geography coverage notes (see playbooks/geo-pr.md for Puerto Rico):
- Sites expected to block, and what they need (login, subscription):

## Deliverable skeleton
- memo.md sections:

## Assumptions (dimensions the owner did not specify)
-

## Pause and resume
- Quick runs normally finish in one sitting. If a usage limit interrupts, say "continue biz-research <run>" in any session.
- Deep and Campaign: the run pauses itself before a usage limit (the 5-hour or the weekly window). The biz-research mod resumes it about 5 minutes after the window resets, as long as this Claude Code session stays open and the Mac stays awake (on power, lid open). A weekly reset can be days away. If the session closed, say "continue biz-research <run>" in any session after the reset. Usage never cuts scope: it only moves work later.
- To pause a Deep or Campaign run yourself, say "pause biz-research". The run stops after the wave in flight, and the conductor tells you when it is safe to close the session. Nothing resumes it until you say "continue biz-research <run>".
- Usage mod: on | off (`usage.py show RUN` prints readings under `windows` when it is on, and null when it is off; when off, the run cannot pause before a limit and needs a manual "continue" after one).
