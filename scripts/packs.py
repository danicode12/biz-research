# scripts/packs.py
"""Evidence packs: each leaf analyst reads only its pack, never the whole ledger. A pack holds the usable rows whose
tags match the leaf (every field the leaf names must share a value), ranked by credibility, then reliability, then
recency, capped at CAP; every matching internal row (a .invalid host) whatever the cap; up to CONTRARY_CAP contrary
rows (a partial verdict, or a value more than SPREAD from the median of its unit when 3+ rows from 2+ origins measure
it); and the calc rows whose inputs are all in the pack."""
import argparse
import json
import statistics

import tags
from calc import unit_key
from common import is_internal, read_jsonl, run_dir
from resolve import load_ledger, unusable

CAP, CONTRARY_CAP, SPREAD = 300, 30, 0.25
REL = {c: i for i, c in enumerate("ABCDEF")}
KEEP = ("id", "claim", "value", "unit", "as_of", "geo", "item", "type", "reliability", "credibility", "verification", "origin")


def _leaf(run, leaf_id):
    leaf = next((l for l in tags.tree(run).get("leaves") or [] if l.get("id") == leaf_id), None)
    if leaf is None:
        raise ValueError(f"no leaf {leaf_id} in analysis/tree.json")
    return leaf


def _match(tg, want):
    return all(set(tg.get(f, [])) & set(vals) for f, vals in want.items() if vals)


def _internal(r):
    return is_internal(r.get("url"))


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _ranked(rows):
    rows = sorted(rows, key=lambda r: str(r.get("as_of") or ""), reverse=True)  # recency last: a stable sort keeps it
    return sorted(rows, key=lambda r: (int(r.get("credibility") or 6), REL.get(str(r.get("reliability") or "F"), 6)))


def _contrary(rows):
    out = [r["id"] for r in rows if r.get("verification") == "partial"]
    groups = {}
    for r in rows:
        if _num(r.get("value")) is not None:
            groups.setdefault(unit_key(r.get("unit")), []).append(r)
    for g in groups.values():
        if len(g) >= 3 and len({r.get("origin") for r in g}) >= 2:
            m = statistics.median(_num(r["value"]) for r in g)
            out += [r["id"] for r in g if m and abs(_num(r["value"]) - m) > SPREAD * abs(m)]
    seen, uniq = set(), []
    for i in out:
        if i not in seen:
            seen.add(i)
            uniq.append(i)
    return uniq[:CONTRARY_CAP]


def rows_for(run, leaf_id, led=None, tg=None, memo=None):
    run = run_dir(run)
    want = _leaf(run, leaf_id).get("tags") or {}
    led = load_ledger(run) if led is None else led
    tg = tags.load_tags(run) if tg is None else tg
    ok = {rid: r for rid, r in led.items() if r.get("state") == "found" and not unusable(led, rid, memo=memo)}
    matched = [r for rid, r in ok.items() if r.get("type") != "INFERENCE" and _match(tg.get(rid, {}), want)]
    contrary = set(_contrary(matched))
    internal = [r for r in matched if _internal(r)]
    external = _ranked([r for r in matched if not _internal(r) and r["id"] not in contrary])[:CAP]
    chosen = internal + external + [r for r in matched if r["id"] in contrary and not _internal(r)]
    keep = {r["id"] for r in chosen}
    calcs = [r for rid, r in ok.items() if r.get("type") == "INFERENCE"
             and (ins := [i for i in str(r.get("inputs") or "").split(",") if i]) and set(ins) <= keep]
    return [{**{k: r.get(k) for k in KEEP}, "tags": tg.get(r["id"], {}), "internal": _internal(r),
             "contrary": r["id"] in contrary} for r in chosen + calcs]


def _path(run, leaf_id):
    return run_dir(run) / "analysis" / "packs" / f"{leaf_id}.jsonl"


def build(run, leaf_id, led=None, tg=None, memo=None):
    lines = rows_for(run, leaf_id, led, tg, memo)
    p = _path(run, leaf_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in lines), encoding="utf-8")
    return {"leaf": leaf_id, "rows": len(lines), "internal": sum(r["internal"] for r in lines),
            "contrary": sum(r["contrary"] for r in lines), "calc": sum(r.get("type") == "INFERENCE" for r in lines)}


def build_all(run):
    run = run_dir(run)
    led, tg = load_ledger(run), tags.load_tags(run)
    memo = {}  # one unusable() cache for every leaf: the ledger does not change here
    return [build(run, l["id"], led, tg, memo) for l in tags.tree(run).get("leaves") or []]


def _sig(r):
    return (r.get("id"), bool(r.get("contrary")), json.dumps(r.get("tags") or {}, sort_keys=True))


def affected(run):
    run = run_dir(run)
    led, tg = load_ledger(run), tags.load_tags(run)
    out, memo = [], {}
    for l in tags.tree(run).get("leaves") or []:
        p = _path(run, l["id"])
        # id + contrary + tags, not credibility/verification: those churn on every verify wave (it would rerun nearly every
        # leaf), rows that become unusable already leave the pack, and ledger values never change in place.
        saved = {_sig(r) for r in read_jsonl(p)} if p.exists() else None
        if saved != {_sig(r) for r in rows_for(run, l["id"], led, tg, memo)}:
            out.append(l["id"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("leaf", nargs="?")
    b.add_argument("--all", action="store_true")
    sub.add_parser("affected")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        if not a.leaf and not a.all:
            ap.error("give a leaf or --all")
        out = build_all(a.run) if a.all else build(a.run, a.leaf)
    else:
        out = affected(a.run)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
