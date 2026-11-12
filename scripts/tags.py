"""The tag index for an analysis campaign. rule: tag every usable evidence row (not calc rows) from analysis/tree.json's
vocab (keyword lists per value), by_item and by_key, into analysis/tags.rule.jsonl; rows with no topic are the
remainder that tag jobs (agents) tag in batches into analysis/tags/<t>.jsonl. load_tags is the union of both layers.
audit: a second tag job re-tags a sample; agreement reports the share of rows tagged identically, per field."""
import argparse
import json
import random
import re
from pathlib import Path

from common import read_jsonl, run_dir
from resolve import load_ledger, unusable

FIELDS = ("account", "line", "topic", "geo", "period", "entity", "basis")
TEXT_FIELDS = ("claim", "unit", "geo", "publisher", "origin")


def tree(run):
    return json.loads((run_dir(run) / "analysis" / "tree.json").read_text(encoding="utf-8"))


def _kw(words):
    """The keyword pattern, or None when there is no non-blank keyword (an empty alternative matches every row)."""
    ws = [str(w).lower() for w in words if str(w).strip()]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(w) for w in ws) + r")(?![a-z0-9])") if ws else None


def _usable_evidence(run):
    led, memo = load_ledger(run), {}
    return [r for rid, r in led.items()
            if r.get("state") == "found" and r.get("type") != "INFERENCE" and not unusable(led, rid, memo=memo)]


def _job_keys(run):
    out = {}
    for p in (run / "jobs").glob("*.json"):
        if re.fullmatch(r"[a-z]\d+", p.stem):
            try:
                out[p.stem] = str(json.loads(p.read_text(encoding="utf-8")).get("key") or "")
            except ValueError:
                out[p.stem] = ""
    return out


def rule_tags(run):
    run = run_dir(run)
    t = tree(run)
    vocab = t.get("vocab") or {}
    pats = {f: {v: p for v, ws in (vocab.get(f) or {}).items() if (p := _kw(ws))} for f in FIELDS}
    by_item, by_key, keys = t.get("by_item") or {}, t.get("by_key") or {}, _job_keys(run)
    out = []
    for r in _usable_evidence(run):
        text = " ".join(str(r.get(k) or "") for k in TEXT_FIELDS).lower()
        tg = {}
        for f, vals in pats.items():
            hit = sorted(v for v, p in vals.items() if p.search(text))
            if hit:
                tg[f] = hit
        extra = [by_item.get(r.get("item") or "", {})]
        extra += [m for pre, m in by_key.items() if keys.get(r["id"].rsplit("-", 1)[0], "").startswith(pre)]
        for src in extra:
            for f, vals in src.items():
                tg[f] = sorted(set(tg.get(f, [])) | set(vals))
        out.append({"id": r["id"], "tags": tg, "by": "rule"})
    return out


def write_rule(run):
    run = run_dir(run)
    rows = rule_tags(run)
    (run / "analysis" / "tags.rule.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                                      encoding="utf-8")
    return {"rows": len(rows), "remainder": sorted(r["id"] for r in rows if not r["tags"].get("topic"))}


def _agent_files(run):
    fs = [f for f in (run_dir(run) / "analysis" / "tags").glob("*.jsonl") if re.fullmatch(r"t\d{2,}", f.stem)]
    return sorted(fs, key=lambda f: int(f.stem[1:]))


def _lines(path):
    """The usable lines of a tag file: objects with a string id and an object tags (agent files are untrusted)."""
    return [r for r in read_jsonl(path) if isinstance(r, dict) and isinstance(r.get("id"), str)
            and isinstance(r.get("tags"), dict)]


def load_tags(run):
    run = run_dir(run)
    out = {}
    for f in [run / "analysis" / "tags.rule.jsonl", *_agent_files(run)]:
        for r in _lines(f):
            cur = out.setdefault(r["id"], {})
            for k, vals in r["tags"].items():
                if k in FIELDS and isinstance(vals, list):
                    cur[k] = sorted(set(cur.get(k, [])) | {v for v in vals if isinstance(v, str)})
    return out


def _agent_tagged(run):
    return {r["id"] for f in _agent_files(run) for r in _lines(f)}


def batches(run, size=100):
    run = run_dir(run)
    done = _agent_tagged(run)
    rest = [r["id"] for r in read_jsonl(run / "analysis" / "tags.rule.jsonl")
            if not r["tags"].get("topic") and r["id"] not in done]
    return [{"rows": rest[i:i + size], "key": f"tag:{rest[i]}"} for i in range(0, len(rest), size)]


def audit_spec(run, frac=0.05, seed=1):
    ids = sorted(_agent_tagged(run_dir(run)) - {None})
    k = max(1, round(len(ids) * frac)) if ids else 0
    rows = sorted(random.Random(seed).sample(ids, k)) if k else []
    return {"rows": rows, "key": f"tag-audit:{seed}", "audit": True}


def agreement(run, audit_job):
    run = run_dir(run)
    audit = {r["id"]: r["tags"] for r in _lines(run / "analysis" / "tags" / f"{audit_job}.jsonl")}
    if not audit:
        raise ValueError(f"analysis/tags/{audit_job}.jsonl has no tagged rows")
    first = {}
    for f in _agent_files(run):
        if f.stem != audit_job:
            for r in _lines(f):
                first.setdefault(r["id"], r["tags"])
    fields = sorted({k for t in audit.values() for k in t} | {k for i in audit for k in first.get(i, {})})
    out = {}
    for k in fields:
        both = [i for i in audit if i in first]
        same = sum(sorted(audit[i].get(k, [])) == sorted(first[i].get(k, [])) for i in both)
        out[k] = round(same / len(both), 4) if both else 0.0
    return out


def tag_file_problem(run, job):
    """'' if analysis/tags/<job>.jsonl tags every row in the job's spec, with fields and values from the vocab."""
    run = run_dir(run)
    vocab = tree(run).get("vocab") or {}
    raw = read_jsonl(run / "analysis" / "tags" / f"{job['id']}.jsonl")
    if any(not (isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("tags"), dict)) for r in raw):
        return f"analysis/tags/{job['id']}.jsonl has a line without a string id and a tags object"
    ids, rows = {r["id"] for r in raw}, set(job.get("rows") or [])
    if rows - ids:
        return f"analysis/tags/{job['id']}.jsonl has no line for {', '.join(sorted(rows - ids)[:10])}"
    if ids - rows:
        return f"analysis/tags/{job['id']}.jsonl tags rows not in the job: {', '.join(sorted(ids - rows)[:10])}"
    vals = [(k, v) for r in raw for k, vs in r["tags"].items() for v in (vs if isinstance(vs, list) else [vs])]
    if any(not isinstance(v, str) for _, v in vals):
        return f"analysis/tags/{job['id']}.jsonl has a tag value that is not a string"
    bad = sorted({f"{k}={v}" for k, v in vals if k not in FIELDS or v not in (vocab.get(k) or {})})
    return f"tags outside the vocab in tree.json: {', '.join(bad[:10])}" if bad else ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rule")
    b = sub.add_parser("batches")
    b.add_argument("--size", type=int, default=100)
    b.add_argument("--out", help="write the specs as JSONL here, for jobs.py new RUN tag @FILE")
    au = sub.add_parser("audit")
    au.add_argument("--frac", type=float, default=0.05)
    au.add_argument("--seed", type=int, default=1)
    ag = sub.add_parser("agreement")
    ag.add_argument("audit_job")
    a = ap.parse_args(argv)
    if a.cmd == "rule":
        out = write_rule(a.run)
        out["remainder"] = len(out["remainder"])
    elif a.cmd == "batches":
        out = batches(a.run, a.size)
        if a.out:
            Path(a.out).write_text("".join(json.dumps(s) + "\n" for s in out))
            out = {"specs": len(out), "file": a.out}
    elif a.cmd == "audit":
        out = audit_spec(a.run, a.frac, a.seed)
    else:
        out = agreement(a.run, a.audit_job)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
