"""Merge evidence shards into ledger.csv, check quotes against snapshots, join verdicts, compute coverage."""
import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter

from common import ADJUDICATORS, is_internal, norm, plan_params, read_jsonl, run_dir
from resolve import load_ledger, named_scales, names_percent, numbers_in, stated_numbers, to_float, unusable

COLUMNS = ["id", "job", "item", "claim", "value", "unit", "as_of", "geo", "type", "state", "quote", "url",
           "locator", "publisher", "published", "origin", "reliability", "route", "routes", "searches", "lang",
           "snapshot", "inputs", "method", "quote_ok", "verification", "credibility"]


def _joined(v):
    """A shard's list field (routes, searches) as one ledger cell, ';'-joined; shards are agent-written."""
    return ";".join(x for x in v if isinstance(x, str)) if isinstance(v, list) else ""
SEVERITY = ["supported", "partial", "unsupported", "contradicted"]
VERDICT_NAMES = SEVERITY + ["unverified"]
SEARCH_TOOLS = ("websearch", "firecrawl", "api")


def searches_run(run):
    """Queries logged in searchlog/*.tsv: rows whose tool is websearch, firecrawl or api (a header line is not one)."""
    return sum(line.split("\t", 1)[0].strip().lower() in SEARCH_TOOLS
               for f in sorted((run / "searchlog").glob("*.tsv"))
               for line in f.read_text(encoding="utf-8", errors="replace").splitlines())


def _valid(path, keys):
    """Lines of an agent-writable JSONL file that are objects with string `keys`; warn about the rest."""
    rows = read_jsonl(path)
    good = [r for r in rows if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in keys)]
    if len(good) < len(rows):
        print(f"warning: skipped {len(rows) - len(good)} malformed line(s) in {path} (need {', '.join(keys)})",
              file=sys.stderr)
    return good


def load_rows(run):
    rows, seen = [], set()
    for shard in sorted((run / "evidence").glob("*.jsonl")):
        for r in _valid(shard, ("id", "job")):  # shards are agent-writable: only ledger_add.py's own ids count
            ins = r.get("inputs", [])
            if (r["job"] != shard.stem or not r["id"].startswith(shard.stem + "-") or r["id"] in seen
                    or not (isinstance(ins, list) and all(isinstance(i, str) for i in ins))):
                print(f"warning: skipped row {r['id']!r} in {shard.name}: not this shard's own id, a repeat, "
                      "or inputs that are not a list of IDs", file=sys.stderr)
                continue
            seen.add(r["id"])
            rows.append(r)
    return rows


def _verdict_lines(run):
    """Verdict lines. A line counts as adjudication only when its job's spec has lenses ["adjudicate"]: the lens an
    agent writes on a line is never trusted for that."""
    run = run_dir(run)
    out = []
    for f in sorted((run / "verification").glob("*.verdicts.jsonl"), key=lambda f: (len(f.name), f.name)):
        try:
            spec = json.loads((run / "jobs" / f"{f.name.split('.')[0]}.json").read_text(encoding="utf-8"))
            adj = spec.get("lenses") == ["adjudicate"]
            assigned = set(spec.get("claims") or []) if adj else set()
        except (OSError, ValueError, AttributeError, TypeError):
            adj, assigned = False, set()
        for v in _valid(f, ("id", "verdict")):
            # an adjudicator rules only on the claims its job assigned; any other line it writes is an ordinary
            # verdict, so (most severe wins) it can make a row stricter but never upgrade it
            if adj and v["id"] in assigned:
                out.append({**v, "lens": "adjudicate"})
            else:
                out.append({**v, "lens": None} if v.get("lens") == "adjudicate" else v)
    return out


def pick(vs, need=1):
    """One row's verdict: adjudicators decide (majority, ties to the more severe); else the most severe lens.
    An origin-lens partial ("I corrected the origin") says nothing about the number, so it is not a severity."""
    adj = [v["verdict"] for v in vs if v.get("lens") == "adjudicate" and v["verdict"] in SEVERITY]
    real = [v["verdict"] for v in vs if v.get("lens") != "adjudicate" and v["verdict"] in SEVERITY
            and not (v.get("lens") == "origin" and v["verdict"] == "partial")]
    before = max(real, key=SEVERITY.index) if real else "unverified"
    if adj:
        win = max(set(adj), key=lambda x: (adj.count(x), SEVERITY.index(x)))
        # an upgrade needs a strict majority of the adjudicators the tier runs; abstentions and failed jobs don't vote
        if adj.count(win) * 2 > need or before not in SEVERITY or SEVERITY.index(win) >= SEVERITY.index(before):
            return win
    return before


def verdicts(run):
    by_id = {}
    for v in _verdict_lines(run):
        by_id.setdefault(v["id"], []).append(v)
    need = len(ADJUDICATORS.get(plan_params(run)["tier"], [None]))  # Campaign: 2 of its 3 adjudicators lift a row
    return {rid: pick(vs, need) for rid, vs in by_id.items()}


def origin_fixes(run):
    """Origins that verifiers' origin lens corrected (verdict partial; the latest wins)."""
    return {v["id"]: v["origin"].strip() for v in _verdict_lines(run)
            if v.get("lens") == "origin" and v["verdict"] == "partial"
            and isinstance(v.get("origin"), str) and v["origin"].strip()}


def _n_origins(rows, item):
    return len({r["origin"] for r in rows if r.get("item") == item and r.get("type") == "FACT" and _qualifies(r) and r.get("origin")})


def credibility(r, cov):
    """Admiralty information credibility 1-6 by a fixed rule (spec 5); '' for derived or unfound rows.
    `cov`: coverage by item. 1 needs >= 2 independent origins and no refuted row in the item."""
    if r.get("type") == "INFERENCE" or r.get("state") != "found":
        return ""
    if r.get("quote_ok") is not True:
        return 6
    v = r.get("verification")
    if v == "supported":
        c = cov.get(r.get("item")) or {}
        return 1 if len(c.get("origins") or ()) >= 2 and not c.get("contradicted") else 2
    return {"partial": 3, "unsupported": 4, "contradicted": 5}.get(v, 3)


def source_mix(rows, cov):
    """How the found evidence is spread: by reliability, language and origin; items resting on one origin."""
    found = [r for r in rows if r.get("state") == "found" and r.get("type") in ("FACT", "CLAIM")]
    by_origin = Counter(r.get("origin") or "?" for r in found)
    top, n = by_origin.most_common(1)[0] if found else (None, 0)
    return {"by_reliability": dict(sorted(Counter(r.get("reliability") or "?" for r in found).items())),
            "by_lang": dict(sorted(Counter(r.get("lang") or "?" for r in found).items())),
            "top_origin": top, "top_origin_share": round(n / len(found), 3) if found else 0.0,
            "single_origin_items": [c["item"] for c in cov if c["met"] and len(c["origins"]) < 2]}


QUOTE_CACHE = "verification/.quote-cache.json"
QUOTE_CACHE_VERSION = 1  # bump when norm() or value_in_quote() changes, so every quote is checked again


def _snapshot_text(snap, texts):
    """The normalized text of a snapshot. With texts (merge's memo), each snapshot is read once while rows visit it
    in snapshot order; only the latest is kept, since one snapshot can be hundreds of MB."""
    if texts is None:
        return norm(snap.read_text(encoding="utf-8"))
    if snap not in texts:
        texts.clear()
        texts[snap] = norm(snap.read_text(encoding="utf-8"))
    return texts[snap]


def quote_ok(run, row, ids, texts=None):
    if row.get("type") == "INFERENCE":  # only code (job calc) and estimators write them; a collect shard's is no number
        job = str(row.get("job") or "")
        return ((job == "calc" or job.startswith("e")) and row.get("id") not in row.get("inputs", [])
                and all(i in ids for i in row.get("inputs", [])))
    if row.get("state") != "found":
        return None
    q = norm(row.get("quote"))
    snap = (run / (row.get("snapshot") or "")).resolve()
    if not snap.is_relative_to((run / "sources").resolve()):
        return False
    return bool(q) and snap.is_file() and q in _snapshot_text(snap, texts) and value_in_quote(row)


def _quote_key(run, row):
    """What a found row's quote check depends on: its quote, value, unit and snapshot (path, size, mtime). None for
    rows whose check reads no snapshot (INFERENCE, not found) or whose snapshot is missing."""
    if row.get("type") == "INFERENCE" or row.get("state") != "found" or not row.get("snapshot"):
        return None
    try:
        st = (run / row["snapshot"]).stat()
    except OSError:
        return None
    parts = [QUOTE_CACHE_VERSION, row.get("quote"), row.get("value"), row.get("unit"), row["snapshot"],
             st.st_size, st.st_mtime_ns]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def quote_checks(run, rows, ids):
    """quote_ok for every row, as {row id: result}. A row whose quote, value, unit and snapshot are unchanged since
    the last merge reuses its cached result; the rest are checked in snapshot order, reading each snapshot once."""
    path = run / QUOTE_CACHE
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    old = old if isinstance(old, dict) else {}
    new, out, texts = {}, {}, {}
    for r in sorted(rows, key=lambda r: str(r.get("snapshot") or "")):
        key = _quote_key(run, r)
        out[r["id"]] = old[key] if key in old else quote_ok(run, r, ids, texts)
        if key:
            new[key] = out[r["id"]]
    texts.clear()
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(new))  # only current rows' keys, so the cache never outgrows the ledger
    return out


def quote_numbers(q):
    """resolve.stated_numbers (the rule the delivery gate reads quotes with), plus plain digit runs (CSV cells)."""
    return stated_numbers(q) + [to_float(t)[0] for t in re.findall(r"\d+(?:\.\d+)?", q)]


def value_in_quote(row):
    """Every number in the row's value appears in its own quote (within 0.5%): at x1, or at a scale the row NAMES.
    x10^±3/6/9 needs the unit or the quote to name thousands, millions or billions (resolve.named_scales); x10^±2 needs
    a % or "percent"/"por ciento" in the value, unit or quote, or a share/fraction unit. resolve.py lets a memo cite
    the value, so the value must rest on the verbatim quote (CSV cells included)."""
    v, unit, q = row.get("value"), row.get("unit"), row.get("quote") or ""
    xs = [to_float(t)[0] for t in numbers_in(str(v))] if v is not None else []
    cands = quote_numbers(q)
    scales = [1.0] + [m for s in named_scales(unit, q) for m in (s, 1 / s)] + ([1e2, 1e-2] if names_percent(v, unit, q) else [])
    return all(x is None or any(abs(x - c * s) <= 0.005 * max(abs(x), 1e-12) for c in cands for s in scales) for x in xs)


def _qualifies(r):
    return r.get("state") == "found" and r.get("quote_ok") is True and r.get("type") != "INFERENCE"


def coverage(rows, checklist, adjudicated=frozenset()):
    """A refuted row (unsupported or contradicted) never supports its item. It blocks the item while the dispute is
    open; once an adjudicator has ruled on it, it is settled: the row is out, and the item stands on its other rows."""
    out = []
    for item in checklist:
        mine = [r for r in rows if r.get("item") == item["id"]]
        bad = [r["id"] for r in mine if r.get("verification") in ("unsupported", "contradicted")]
        rs = [r for r in mine if _qualifies(r) and r["id"] not in bad]
        facts = [r for r in rs if r.get("type") == "FACT"]
        origins = sorted({r["origin"] for r in facts if r.get("origin")})
        primary = [r for r in facts if r.get("reliability") in ("A", "B")]
        open_disputes = [i for i in bad if i not in adjudicated]
        out.append({"item": item["id"], "mandatory": item["mandatory"], "text": item["text"],
                    **({"kind": item["kind"]} if item.get("kind") else {}),
                    "origins": origins, "best_reliability": min((r["reliability"] for r in facts if r.get("reliability")), default=None),
                    "rows": [r["id"] for r in rs], "contradicted": bad,
                    "met": bool(rs) and (len(origins) >= 2 or bool(primary)) and not open_disputes})
    return out


def merge(run):
    run = run_dir(run)
    rows = load_rows(run)
    ids = {r["id"] for r in rows}
    vmap, fixes = verdicts(run), origin_fixes(run)
    rejects = []
    checked = quote_checks(run, rows, ids)
    for r in rows:
        r["quote_ok"] = checked[r["id"]]
        r["verification"] = vmap.get(r["id"], "unverified")
        if r["quote_ok"] is False:
            reason = ("inputs do not resolve or include the row itself, or not written by calc or an estimator"
                      if r.get("type") == "INFERENCE"
                      else "value is not in the quote" if not value_in_quote(r) else "quote not found in snapshot")
            rejects.append({"id": r["id"], "job": r["job"], "reason": reason})
    for r in rows:  # a verifier's correction may merge an item's origins, never split them
        new = fixes.get(r["id"])
        if new and new != r.get("origin"):
            old, n = r.get("origin"), _n_origins(rows, r.get("item"))
            r["origin"] = new
            if _n_origins(rows, r.get("item")) > n:
                r["origin"] = old
    cl = run / "checklist.json"
    import jobs  # here, not at the top: jobs.py imports merge
    # a dispute is settled once an adjudicator ruled (an abstention is no ruling) or adjudication gave up on it
    adjudicated = {v["id"] for v in _verdict_lines(run) if v.get("lens") == "adjudicate" and v["verdict"] in SEVERITY}
    adjudicated |= jobs.adjudication_over(run) if (run / "jobs").is_dir() else set()
    cov = coverage(rows, json.loads(cl.read_text(encoding="utf-8")), adjudicated) if cl.exists() else []
    by_item = {c["item"]: c for c in cov}
    with (run / "ledger.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "inputs": ",".join(r.get("inputs") or []), "routes": _joined(r.get("routes")),
                        "searches": _joined(r.get("searches")), "credibility": credibility(r, by_item)})
    (run / "verification").mkdir(exist_ok=True)
    (run / "verification" / "rejects.json").write_text(json.dumps(rejects, indent=2, ensure_ascii=False))
    (run / "coverage.json").write_text(json.dumps(cov, indent=2, ensure_ascii=False))
    summary = {"rows": len(rows), "found": sum(r.get("state") == "found" for r in rows),
               "quote_ok": sum(r["quote_ok"] is True for r in rows), "rejects": len(rejects),
               "items_met": sum(c["met"] for c in cov), "items_total": len(cov),
               "mandatory_unmet": [c["item"] for c in cov if c["mandatory"] and not c["met"] and c.get("kind") != "deliverable"],
               "source_mix": source_mix(rows, cov),
               # cited in the memo's Method as [run:verified_<verdict>] and [run:searches] (resolve.run_stats)
               "verification": {v: sum(r["verification"] == v for r in rows) for v in VERDICT_NAMES},
               "searches": searches_run(run)}
    (run / "verification" / "merge-summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def usable_facts(run):
    """ledger.csv's usable external FACT rows as `id item claim value unit` lines: what an estimator may build on
    (read-only). Internal rows stay out: the estimator has web tools."""
    led, memo = load_ledger(run_dir(run)), {}
    return ["\t".join(r.get(k) or "" for k in ("id", "item", "claim", "value", "unit")) for rid, r in led.items()
            if r.get("type") == "FACT" and r.get("quote_ok") == "True" and not unusable(led, rid, memo=memo)
            and not is_internal(r.get("url"))]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("--usable-facts", action="store_true",
                    help="print the usable FACT rows of ledger.csv (id, item, claim, value, unit) instead of merging")
    a = ap.parse_args(argv)
    if a.usable_facts:
        print("\n".join(usable_facts(a.run)))
    else:
        print(json.dumps(merge(a.run), indent=2))


if __name__ == "__main__":
    main()
