"""The local-context manifest (blueprint §4, P6-lite): RUN/local/manifest.json lists every local item the run uses,
each with a class (P: a carried prior run; N: owner notes; C: owner data) and an optional `confidential` flag.
A missing flag means confidential, except that a class P item whose rows all have public URLs is public. Only
preflight.py reads it: no job path (new_job, admit, verify_batches, requeue_throttled, mark-done, mark-launch) does."""
import argparse
import json
import sys

from common import is_internal, prior_rows, run_dir, write_atomic
from resolve import load_ledger

PATH = "local/manifest.json"
CLASSES = ("P", "N", "C")


def load(run):
    """The manifest's items ([] when there is no manifest)."""
    try:
        items = json.loads((run_dir(run) / PATH).read_text(encoding="utf-8")).get("items")
    except (OSError, ValueError, AttributeError):
        return []
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def exists(run):
    return (run_dir(run) / PATH).is_file()


def add(run, item_id, cls, path, confidential=None, note=None):
    """Add or replace one item. `confidential` None leaves the flag out (the default rule decides)."""
    if cls not in CLASSES:
        raise ValueError(f"class must be one of {', '.join(CLASSES)}")
    if not (isinstance(item_id, str) and item_id.strip()):
        raise ValueError("an item needs an id")
    item = {"id": item_id, "class": cls, "path": path, **({"confidential": confidential} if confidential is not None else {}),
            **({"note": note} if note else {})}
    items = [i for i in load(run) if i.get("id") != item_id] + [item]
    p = run_dir(run) / PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(p, json.dumps({"items": items}, indent=2, ensure_ascii=False))
    return item


def _prior_public(run):
    """Every prior row of the deep carry has a public URL (none on a `.invalid` host)."""
    led = load_ledger(run_dir(run))
    return not any(is_internal((led.get(rid) or {}).get("url")) for rid in prior_rows(run))


def is_confidential(run, item):
    if isinstance(item.get("confidential"), bool):
        return item["confidential"]
    return not (item.get("class") == "P" and _prior_public(run))


def confidential(run):
    """IDs of the items that count as confidential."""
    return [str(i.get("id")) for i in load(run) if is_confidential(run, i)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_ = sub.add_parser("add")
    a_.add_argument("run")
    a_.add_argument("id")
    a_.add_argument("--class", dest="cls", required=True, choices=CLASSES)
    a_.add_argument("--path", required=True)
    a_.add_argument("--confidential", choices=("true", "false"), help="omit to let the default rule decide")
    a_.add_argument("--note")
    sub.add_parser("list").add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "add":
        try:
            conf = None if a.confidential is None else a.confidential == "true"
            print(json.dumps(add(a.run, a.id, a.cls, a.path, conf, a.note), indent=2, ensure_ascii=False))
        except ValueError as e:
            sys.exit(f"error: {e}")
    else:
        print(json.dumps([{**i, "counts_as_confidential": is_confidential(a.run, i)} for i in load(a.run)],
                         indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
