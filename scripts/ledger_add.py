"""Validate evidence rows and append them to the job's own shard (evidence/<job>.jsonl). IDs: <job>-<nnn>."""
import argparse
import json
import re
import sys
from pathlib import Path

from common import append_jsonl, now_iso, read_jsonl, run_dir
from merge import quote_ok

TYPES = {"FACT", "CLAIM", "INFERENCE", "UNKNOWN"}
STATES = {"found", "not_found", "blocked", "error"}
RELIABILITY = set("ABCDEF")
MAX_QUOTE_WORDS = 40


STR_FIELDS = ("claim", "type", "state", "quote", "url", "locator", "publisher", "origin", "reliability", "snapshot")
LIST_FIELDS = ("searches", "routes", "inputs")
JOB_RE = re.compile(r"[a-z]\d{2,}|calc")  # use fullmatch
ITEM_RE = re.compile(r"K\d{2,3}")


def problems(row, run):
    if not isinstance(row, dict):
        return ["row must be a JSON object"]
    p = [f"{f} must be a string" for f in STR_FIELDS if f in row and not isinstance(row[f], str)]
    p += [f"{f} must be a list of strings" for f in LIST_FIELDS
          if f in row and not (isinstance(row[f], list) and all(isinstance(x, str) for x in row[f]))]
    if p:
        return p
    p = [f"missing {f}" for f in ("claim", "type", "state") if not row.get(f)]
    if p:
        return p
    t, s = row["type"], row["state"]
    if row.get("item") and not (isinstance(row["item"], str) and ITEM_RE.fullmatch(row["item"])):
        p.append("item must be one checklist ID such as K04 (a string, not a list)")
    if t not in TYPES:
        p.append(f"type must be one of {sorted(TYPES)}")
    if s not in STATES:
        p.append(f"state must be one of {sorted(STATES)}")
    if t == "INFERENCE":
        if not row.get("inputs") or not row.get("method"):
            p.append("INFERENCE needs inputs (list of IDs) and method")
    elif t == "UNKNOWN" or s == "not_found":
        if not row.get("searches"):
            p.append("not_found/UNKNOWN needs searches (list of queries tried)")
    elif s == "blocked":
        if not row.get("url") or not row.get("routes"):
            p.append("blocked needs url and routes (access routes tried)")
    elif s == "found":
        p += [f"found needs {f}" for f in ("url", "quote", "locator", "publisher", "origin", "reliability")
              if not (row.get(f) or "").strip()]
        if row.get("reliability") and row["reliability"] not in RELIABILITY:
            p.append("reliability must be A-F")
        if len((row.get("quote") or "").split()) > MAX_QUOTE_WORDS:
            p.append(f"quote longer than {MAX_QUOTE_WORDS} words")
        snap = row.get("snapshot")
        if not snap:
            p.append("found needs snapshot (path under sources/ saved by fetch.py)")
        else:
            path = (Path(run) / snap).resolve()
            if not path.is_relative_to((Path(run) / "sources").resolve()):
                p.append("snapshot must be a file under sources/")
            elif not path.is_file():
                p.append(f"snapshot {snap} does not exist")
            elif (row.get("quote") or "").strip() and not quote_ok(Path(run), row, ()):  # merge's own rule
                p.append(f"quote is not in {snap} (even ignoring case, accents, quote marks and spacing): "
                         "copy it verbatim from the snapshot")
    return p


def add(run, job, row):
    if not isinstance(job, str) or not JOB_RE.fullmatch(job):
        raise ValueError("job must be a type letter plus a number (e.g. c01) or calc")
    run = run_dir(run)
    bad = problems(row, run)
    if bad:
        raise ValueError("; ".join(bad))
    shard = run / "evidence" / f"{job}.jsonl"
    rid = f"{job}-{len(read_jsonl(shard)) + 1:03d}"
    append_jsonl(shard, {**row, "id": rid, "job": job, "added": now_iso()})
    return rid


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("job")
    ap.add_argument("row", nargs="?", help="one JSON row; or use --file")
    ap.add_argument("--file", help="JSONL file, one row per line")
    a = ap.parse_args(argv)
    if a.file:
        try:
            text = Path(a.file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            ap.error(f"cannot read --file: {e}")
        lines = [x for x in text.split("\n") if x.strip()]
    elif a.row:
        lines = [a.row]
    else:
        ap.error("give a JSON row or --file")
    added, rejected = [], []
    for i, line in enumerate(lines, 1):
        try:
            added.append(add(a.run, a.job, json.loads(line)))
        except json.JSONDecodeError as e:
            rejected.append(f"row {i}: invalid JSON: {e}")
        except ValueError as e:
            rejected.append(f"row {i}: {e}")
    print(json.dumps({"added": added, "rejected": rejected}, indent=2, ensure_ascii=False))
    sys.exit(1 if rejected else 0)


if __name__ == "__main__":
    main()
