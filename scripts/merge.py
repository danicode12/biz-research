"""Merge evidence shards into ledger.csv, check quotes against snapshots, join verdicts, compute coverage."""
import argparse
import csv
import json
import sys

from common import norm, read_jsonl, run_dir

COLUMNS = ["id", "job", "item", "claim", "value", "unit", "as_of", "geo", "type", "state", "quote", "url",
           "locator", "publisher", "published", "origin", "reliability", "route", "lang", "snapshot",
           "inputs", "method", "quote_ok", "verification"]
SEVERITY = ["supported", "partial", "unsupported", "contradicted"]


def _valid(path, keys):
    """Lines of an agent-writable JSONL file that are objects with string `keys`; warn about the rest."""
    rows = read_jsonl(path)
    good = [r for r in rows if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in keys)]
    if len(good) < len(rows):
        print(f"warning: skipped {len(rows) - len(good)} malformed line(s) in {path} (need {', '.join(keys)})",
              file=sys.stderr)
    return good


def load_rows(run):
    rows = []
    for shard in sorted((run / "evidence").glob("*.jsonl")):
        rows.extend(_valid(shard, ("id", "job")))
    return rows


def verdicts(run):
    by_id = {}
    for f in sorted((run_dir(run) / "verification").glob("*.verdicts.jsonl")):
        for v in _valid(f, ("id", "verdict")):
            by_id.setdefault(v["id"], []).append(v["verdict"])
    out = {}
    for rid, vs in by_id.items():
        real = [v for v in vs if v in SEVERITY]
        out[rid] = max(real, key=SEVERITY.index) if real else "unverified"
    return out


def quote_ok(run, row, ids):
    if row.get("type") == "INFERENCE":
        return all(i in ids for i in row.get("inputs", []))
    if row.get("state") != "found":
        return None
    q = norm(row.get("quote"))
    snap = (run / (row.get("snapshot") or "")).resolve()
    if not snap.is_relative_to((run / "sources").resolve()):
        return False
    return bool(q) and snap.is_file() and q in norm(snap.read_text(encoding="utf-8"))


def _qualifies(r):
    return r.get("state") == "found" and r.get("quote_ok") is True and r.get("type") != "INFERENCE"


def coverage(rows, checklist):
    out = []
    for item in checklist:
        rs = [r for r in rows if r.get("item") == item["id"] and _qualifies(r)]
        facts = [r for r in rs if r.get("type") == "FACT"]
        origins = sorted({r["origin"] for r in facts if r.get("origin")})
        primary = [r for r in facts if r.get("reliability") in ("A", "B")]
        bad = [r["id"] for r in rows if r.get("item") == item["id"] and r.get("verification") in ("unsupported", "contradicted")]
        out.append({"item": item["id"], "mandatory": item["mandatory"], "text": item["text"],
                    "origins": origins, "best_reliability": min((r["reliability"] for r in facts if r.get("reliability")), default=None),
                    "rows": [r["id"] for r in rs], "contradicted": bad,
                    "met": bool(rs) and (len(origins) >= 2 or bool(primary)) and not bad})
    return out


def merge(run):
    run = run_dir(run)
    rows = load_rows(run)
    ids = {r["id"] for r in rows}
    vmap = verdicts(run)
    rejects = []
    for r in rows:
        r["quote_ok"] = quote_ok(run, r, ids)
        r["verification"] = vmap.get(r["id"], "unverified")
        if r["quote_ok"] is False:
            reason = "inputs do not resolve" if r.get("type") == "INFERENCE" else "quote not found in snapshot"
            rejects.append({"id": r["id"], "job": r["job"], "reason": reason})
    with (run / "ledger.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "inputs": ",".join(r.get("inputs") or [])})
    (run / "verification" / "rejects.json").write_text(json.dumps(rejects, indent=2, ensure_ascii=False))
    cl = run / "checklist.json"
    cov = coverage(rows, json.loads(cl.read_text(encoding="utf-8"))) if cl.exists() else []
    (run / "coverage.json").write_text(json.dumps(cov, indent=2, ensure_ascii=False))
    summary = {"rows": len(rows), "found": sum(r.get("state") == "found" for r in rows),
               "quote_ok": sum(r["quote_ok"] is True for r in rows), "rejects": len(rejects),
               "items_met": sum(c["met"] for c in cov), "items_total": len(cov),
               "mandatory_unmet": [c["item"] for c in cov if c["mandatory"] and not c["met"]]}
    (run / "verification" / "merge-summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    print(json.dumps(merge(ap.parse_args(argv).run), indent=2))


if __name__ == "__main__":
    main()
