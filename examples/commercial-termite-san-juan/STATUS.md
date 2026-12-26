# STATUS: 2026-11-25-trial-q1-termite

_Generated 2026-11-25T18:14:35Z by status.py from files on disk. Do not edit._

## Jobs
- total 208 · done 208 · pending 0 · failed 0
  - analyze: done 4, pending 0, failed 0
  - collect: done 35, pending 0, failed 0
  - datapull: done 2, pending 0, failed 0
  - estimate: done 15, pending 0, failed 0
  - gapfind: done 1, pending 0, failed 0
  - grade: done 2, pending 0, failed 0
  - redteam: done 1, pending 0, failed 0
  - verify: done 146, pending 0, failed 0
  - write: done 2, pending 0, failed 0

## Evidence
- rows 1674 · found 1532 · quotes verified in snapshot 1532 · rejects 0
- checklist items met 11/17
- mandatory items not yet met: none
- source mix: top origin Census CBP 2022 (19% of found rows); items met by a single origin: none
- grade: pass (g02), failures 0

## Usage
```
{
  "ts": "2026-11-25T18:14:35.120Z",
  "why": "measure",
  "five_hour": {
    "percentUsed": 15,
    "resetsAt": "2026-11-25T23:10:00.000Z"
  }
}
```
- weekly (seven_day): not reported by Claude Code; pacing uses the 5-hour window alone

## Engine
- lock: claude:4377:Wed Nov 25 15:49:11 2026 (heartbeat 2026-11-25T18:11:37Z)
- waves launched 22, done 22
- collection stopped by rule (a): every mandatory item meets its evidence bar, and a gap-finder ran on that state

## Recent log
- 2026-11-25T17:54:22Z wave: wave 19 done: 1 done, 0 without a result, retries none
- 2026-11-25T17:54:31Z fix: round 1: g01 failed (7 critical: K07, K09, K14, brief x2, residue, claims; 4 minor)
- 2026-11-25T17:54:33Z launch: wave 20: a04
- 2026-11-25T17:58:36Z wave: wave 20 done: 1 done, 0 without a result, retries none
- 2026-11-25T17:59:06Z launch: wave 21: w02
- 2026-11-25T18:00:30Z pause: paused by the owner; wave 21 is still in flight
- 2026-11-25T18:02:50Z wave: wave 21 done: 1 done, 0 without a result, retries none
- 2026-11-25T18:11:37Z resume: resumed by the owner
- 2026-11-25T18:11:43Z launch: wave 22: g02
- 2026-11-25T18:14:35Z wave: wave 22 done: 1 done, 0 without a result, retries none

## Next
- 3.8 step 7: grade g02
