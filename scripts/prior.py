"""Deep carry (blueprint §4): what `run_init.py carry --deep` adds to a carried run, and the readers of its prior
evidence: the two named packs, the reconcile selector and the prior rows a file cites."""
import argparse
import csv
import json
import re
import sys

from common import PRIOR_IDS, is_internal, now_iso, prior_rows, research_root, run_dir, write_atomic
from resolve import load_ledger, unusable

PREFIX = "prior:"
ENGINE_STATE = ("waves.jsonl", "stoprule.jsonl", "coverage.json", "checklist.json", "plan.json",
                "verification/merge-summary.json")  # the old run's engine state: moved to prior/, never resumed
MANIFEST = "local/manifest.json"
PACK_FIELDS = ("id", "item", "claim", "value", "unit", "as_of", "geo", "type", "url", "publisher", "reliability",
               "verification")
ROW_ID = re.compile(r"\b(?:calc|[a-z]\d+)-\d+\b")


def move_engine_state(new):
    """Move ENGINE_STATE files of the clone into prior/. Returns the ones moved."""
    moved = []
    for rel in ENGINE_STATE:
        f = new / rel
        if f.is_file():
            (new / "prior").mkdir(exist_ok=True)
            f.rename(new / "prior" / f.name)
            moved.append(rel)
    return moved


def prefix_item(item):
    """prior:<item> for a non-empty item not prefixed yet; anything else unchanged (an empty item stays empty)."""
    return PREFIX + item if isinstance(item, str) and item and not item.startswith(PREFIX) else item


def prefix_items(new):
    """Rewrite every non-empty `item` in evidence/*.jsonl and ledger.csv to prior:<item>, so no prior row counts
    toward the new run's checklist. Lines that are not JSON objects are kept as they are."""
    for shard in sorted((new / "evidence").glob("*.jsonl")):
        out, changed = [], False
        for line in shard.read_text(encoding="utf-8").split("\n"):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                out.append(line)
                continue
            if isinstance(r, dict) and prefix_item(r.get("item")) != r.get("item"):
                r["item"] = prefix_item(r["item"])
                line, changed = json.dumps(r, ensure_ascii=False), True
            out.append(line)
        if changed:
            write_atomic(shard, "".join(f"{line}\n" for line in out))
    led = new / "ledger.csv"
    with led.open(encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f)
        fields, rows = rd.fieldnames or [], list(rd)
    if "item" in fields:
        with led.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows({**r, "item": prefix_item(r.get("item") or "")} for r in rows)


def _sections(text):
    """(heading, lines) for each '## ' section of a markdown file."""
    out = []
    for line in text.splitlines():
        if line.startswith("## "):
            out.append((line[3:].strip(), []))
        elif out:
            out[-1][1].append(line)
    return out


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def copy_kb(new, old):
    """Copy the source run's research/_kb/index.md line and its LESSONS.md section into the new run's _kb, each
    labelled "(carried from <old run>)". Nothing happens when both runs share one _kb, and a second copy adds nothing.
    A LESSONS section matches when its heading starts "<date> <slug>" and "<date>-<slug>" is the old run's name."""
    src, dst = research_root(old) / "_kb", research_root(new) / "_kb"
    out = {"index": 0, "lessons": 0}
    if src.resolve() == dst.resolve():
        return out
    label = f"(carried from {old.name})"
    dst.mkdir(parents=True, exist_ok=True)
    idx, les = dst / "index.md", dst / "LESSONS.md"
    have_idx = _read(idx) or "# Research runs\n"
    add = [f"- {label} {line.lstrip('- ').strip()}" for line in _read(src / "index.md").splitlines()
           if old.name in line and label not in line]
    add = [line for line in add if line not in have_idx]
    if add:
        write_atomic(idx, have_idx.rstrip("\n") + "\n" + "\n".join(add) + "\n")
    have_les = _read(les) or "# Method lessons\n"
    blocks = []
    for heading, body in _sections(_read(src / "LESSONS.md")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})\s+(\S+)", heading)
        if m and f"{m.group(1)}-{m.group(2)}" == old.name and f"## {heading} {label}" not in have_les:
            blocks.append("\n".join([f"## {heading} {label}", *body]).rstrip("\n"))
    if blocks:
        write_atomic(les, have_les.rstrip("\n") + "\n\n" + "\n\n".join(blocks) + "\n")
    return {"index": len(add), "lessons": len(blocks)}


def manifest_items(run):
    """The run's manifest items ([] with no manifest); ValueError when local/manifest.json exists but is unreadable
    (manifest.load), so a carry never replaces it or drops an item the owner listed."""
    import manifest  # here: only carry --deep needs it, and no job path may import it
    return manifest.load(run)


def add_manifest_item(new, old):
    """The carried run as manifest item `prior` (class P, no confidential flag: manifest.py decides from its URLs).
    Every other item is kept; an unreadable manifest raises ValueError and is left as it is. An existing `prior` item
    (an earlier carry) whose `confidential` key holds anything but JSON false is the owner's word: it is kept, flag
    intact, as `prior-<its source>` (else `prior-<OLD's name>`). One with no flag, or a real false, is replaced."""
    p = new / MANIFEST
    items = manifest_items(new)
    keep = [i for i in items if i.get("id") == "prior" and "confidential" in i and i["confidential"] is not False]
    items = [i for i in items if i.get("id") != "prior"]
    for i in keep:
        base = f"prior-{i.get('source') or old.name}"
        taken, n, iid = {x.get("id") for x in items}, 2, base
        while iid in taken:
            iid, n = f"{base}-{n}", n + 1
        items.append({**i, "id": iid})
    items.append({"id": "prior", "class": "P", "source": old.name, "path": "prior/"})
    p.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(p, json.dumps({"items": items}, indent=2, ensure_ascii=False))


def deepen(new, old, frozen=False):
    """The `--deep` steps on a fresh clone NEW of OLD (run_init.carry made it): old engine state to prior/, items
    prefixed, any source job neither done nor failed marked failed, local/prior-ids.json, the manifest's class P item,
    the _kb copy, and with `frozen` a stop.json, so the run analyzes the carried ledger and never runs the collection
    loop or the verification stage (§4's targeted collect jobs still run and are verified)."""
    import jobs  # here: jobs imports merge, and run_init imports this module
    import merge
    moved = move_engine_state(new)
    prefix_items(new)
    rows = [r["id"] for r in merge.load_rows(new)]
    job_ids = jobs.all_ids(new)
    for j in job_ids:  # a source job never finished is a gap of the old run: failed here, so nothing relaunches it
        if not (jobs.is_done(new, j) or jobs.is_failed(new, j)):
            jobs.fail(new, j, f"not carried: pending in {old.name}")
    (new / "local").mkdir(exist_ok=True)
    write_atomic(new / PRIOR_IDS, json.dumps({"source": old.name, "carried": now_iso(), "rows": rows, "jobs": job_ids},
                                             indent=2))
    add_manifest_item(new, old)
    kb = copy_kb(new, old)
    if frozen:
        write_atomic(new / "stop.json", json.dumps(
            {"fired": "frozen", "rule": "frozen", "wave": 0, "ts": now_iso(), "gaps": [], "skipped": [],
             "reason": f"carried with --frozen from {old.name}: the collection loop and the verification stage (engine.md "
                       "§2, §3) never run; §4's targeted collect jobs and their verification still do"},
            indent=2))
    return {"moved": moved, "prior_rows": len(rows), "prior_jobs": len(job_ids), "kb": kb, "frozen": frozen}


def usable(run):
    """The *all usable rows* pack: every found ledger row merge.py passed (quote_ok True) that resolve.unusable does not
    rule out, prior rows included. Row IDs in ledger order."""
    led, memo = load_ledger(run_dir(run)), {}
    return [rid for rid, r in led.items() if r.get("state") == "found" and r.get("quote_ok") == "True"
            and not unusable(led, rid, memo=memo)]


def public(run):
    """The *public pack*: the usable rows minus internal rows (a `.invalid` URL) and minus the deep carry's prior rows."""
    run = run_dir(run)
    led, prior = load_ledger(run), prior_rows(run)
    return [rid for rid in usable(run) if rid not in prior and not is_internal(led[rid].get("url"))]


def reconcile_rows(run):
    """The local side of reconcile (blueprint §4): ledger rows that are internal or came in with the deep carry."""
    run = run_dir(run)
    prior = prior_rows(run)
    return [rid for rid, r in load_ledger(run).items() if rid in prior or is_internal(r.get("url"))]


def cited(run, texts):
    """The prior rows the texts cite, in ledger order: they go to `jobs.py verify-batches --ids` as `extra`, so a
    credited claim never rests on a prior row no verifier checked."""
    run = run_dir(run)
    found = {m for t in texts for m in ROW_ID.findall(t)} & prior_rows(run)
    return [rid for rid in load_ledger(run) if rid in found]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pk = sub.add_parser("pack", help="print a pack as JSON lines")
    pk.add_argument("run")
    pk.add_argument("name", choices=("all", "public"))
    sub.add_parser("reconcile", help="print the reconcile selector's row IDs").add_argument("run")
    ci = sub.add_parser("cited", help="print the prior rows these files cite, space-separated (for --ids)")
    ci.add_argument("run")
    ci.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "pack":
        led = load_ledger(run_dir(a.run))
        ids = usable(a.run) if a.name == "all" else public(a.run)
        for rid in ids:
            print(json.dumps({k: led[rid].get(k, "") for k in PACK_FIELDS}, ensure_ascii=False))
    elif a.cmd == "reconcile":
        print("\n".join(reconcile_rows(a.run)))
    else:
        texts = []
        for f in a.files:
            try:
                with open(f, encoding="utf-8") as fh:
                    texts.append(fh.read())
            except OSError as e:
                sys.exit(f"error: {e}")
        print(" ".join(cited(a.run, texts)))


if __name__ == "__main__":
    main()
