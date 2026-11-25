"""The local-context manifest (blueprint §4, P6-lite): RUN/local/manifest.json lists every local item the run uses,
each with a class (P: a carried prior run; N: owner notes; C: owner data) and an optional `confidential` flag.
It fails closed: only a real JSON `false` makes an item public, and an item with no flag is confidential except the
item `prior` that `run_init.py carry --deep` writes (prior.add_manifest_item), when the run has prior rows and every
one of them is in the evidence shards with a URL that is not internal. A manifest that does not parse into
{"items": [objects]} is unreadable: the preflight refuses and add never overwrites it. Only preflight.py reads it: no
job path (new_job, admit, verify_batches, requeue_throttled, mark-done, mark-launch) does."""
import argparse
import json
import sys

from common import is_internal, prior_rows, run_dir, write_atomic

PATH = "local/manifest.json"
CLASSES = ("P", "N", "C")
PRIOR_ITEM = "prior"  # the id prior.add_manifest_item gives the carried run


def load(run):
    """The manifest's items ([] when there is no manifest). ValueError when the file exists but cannot be read or does
    not parse into {"items": [objects]}: the caller must refuse, never treat it as empty."""
    p = run_dir(run) / PATH
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"{PATH} is unreadable: {e}") from e
    items = data.get("items") if isinstance(data, dict) else None
    if not (isinstance(items, list) and all(isinstance(i, dict) for i in items)):
        raise ValueError(f'{PATH} is unreadable: expected {{"items": [objects]}}')
    return items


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
    items = [i for i in load(run) if i.get("id") != item_id] + [item]  # load raises on an unreadable file
    p = run_dir(run) / PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(p, json.dumps({"items": items}, indent=2, ensure_ascii=False))
    return item


def _prior_public(run):
    """The run has prior rows, and every one is in the evidence shards (merge.load_rows, the source prior.deepen read
    them from) with a URL not on a `.invalid` host. A prior row the shards no longer hold counts as internal. A row
    with no URL (a calc row, a not_found row) carries none to send."""
    import merge  # here: only the preflight path needs it
    run = run_dir(run)
    rows = prior_rows(run)
    if not rows:
        return False
    url = {r["id"]: r.get("url") for r in merge.load_rows(run)}
    return all(rid in url and not is_internal(url[rid]) for rid in rows)


def is_confidential(run, item):
    """Fail closed: a real JSON false makes an item of a known class public; any other flag value (true, "true",
    "false", null, 0) is confidential; with no flag only the carry's own `prior` item can be public, by its URLs."""
    if "confidential" in item:
        return not (item["confidential"] is False and item.get("class") in CLASSES)
    return not (item.get("class") == "P" and item.get("id") == PRIOR_ITEM and _prior_public(run))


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
        try:
            print(json.dumps([{**i, "counts_as_confidential": is_confidential(a.run, i)} for i in load(a.run)],
                             indent=2, ensure_ascii=False))
        except ValueError as e:
            sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
