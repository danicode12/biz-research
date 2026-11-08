"""Measure workflow runs from their agent transcripts (P1-P3, P6, P9): agents, peak concurrency, token totals,
each agent's duration and tokens, and each agent's first-response cache reads (the same-prefix stagger, P3).
Usage: python3 tests/tools/overlap.py ~/.claude/projects/<project>/<session>/subagents/workflows [--agents]"""
import glob
import json
import os
import sys
from datetime import datetime

KEYS = {"in": "input_tokens", "cache_read": "cache_read_input_tokens", "cache_write": "cache_creation_input_tokens",
        "out": "output_tokens"}


def agent(path):
    ts, tot, first = [], dict.fromkeys(KEYS, 0), None
    for line in open(path, errors="ignore"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("timestamp"):
            ts.append(datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00")))
        u = (o.get("message") or {}).get("usage") if isinstance(o.get("message"), dict) else None
        if u:
            first = first or {k: u.get(v) or 0 for k, v in KEYS.items()}
            for k, v in KEYS.items():
                tot[k] += u.get(v) or 0
    return (min(ts), max(ts), tot, first) if ts else None


def main(root, per_agent=False):
    for run in sorted(glob.glob(os.path.join(root, "wf_*"))):
        spans = {os.path.basename(f): a for f in glob.glob(os.path.join(run, "**", "*.jsonl"), recursive=True)
                 if (a := agent(f))}
        if not spans:
            print(os.path.basename(run), "no agents")
            continue
        events = sorted([(s, 1) for s, *_ in spans.values()] + [(e, -1) for _, e, *_ in spans.values()])
        cur = peak = 0
        for _, d in events:
            cur += d
            peak = max(peak, cur)
        total = {k: sum(a[2][k] for a in spans.values()) for k in KEYS}
        print(f"{os.path.basename(run)} agents {len(spans)} peak {peak} tokens {total}")
        if per_agent:
            for name, (s, e, tot, first) in sorted(spans.items(), key=lambda kv: kv[1][0]):
                print(f"  {name} {s.time()} {(e - s).total_seconds():.0f}s tokens {tot} first-response {first}")


if __name__ == "__main__":
    main(os.path.expanduser(sys.argv[1]), "--agents" in sys.argv)
