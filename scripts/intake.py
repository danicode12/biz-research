# scripts/intake.py
"""Internal documents into a run, locally only. extract: the document's text (a .txt or .md as is; a PDF through
pdftotext, else 400 dpi OCR with tesseract) saved as a snapshot under a non-resolving URL, so no checker can fetch it.
check: the conductor's rows from that snapshot verified here, never by a web verifier: each value must be in its
quote and its quote in the snapshot (merge's rule), and every foot (parts that must add to a total) must add up.
The verdicts go to a done verify job, so jobs.py verify-batches never sends these rows to a verifier with web tools."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import fetch
import jobs
from calc import row_value
from common import read_jsonl, run_dir, write_atomic
from merge import quote_ok

MIN_TEXT = 200  # characters below which a PDF's text layer counts as empty (a scan)


def extract_text(path):
    """(text, rung): a text file as is; a PDF's text layer; else OCR of its pages at 400 dpi."""
    path = Path(path)
    if path.suffix.lower() in (".txt", ".md"):
        return path.read_text(encoding="utf-8"), "text"
    out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    if len(out.strip()) >= MIN_TEXT:
        return out, "pdftotext"
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftoppm", "-r", "400", "-png", str(path), f"{d}/p"], check=True, capture_output=True)
        pages = sorted(Path(d).glob("p*.png"))
        text = "\n".join(subprocess.run(["tesseract", str(p), "-", "--psm", "6"], capture_output=True, text=True,
                                        check=True).stdout for p in pages)
    return text, "ocr"


def extract(run, path, job, client, slug):
    text, rung = extract_text(path)
    return fetch.save(run_dir(run), job, f"https://internal.{client}.invalid/{slug}", rung, text, via="file")


def _feet(run, feet):
    out, bad_ids = [], set()
    for f in feet or []:
        try:
            total = row_value(run, f["total"])
            s = sum(row_value(run, p) for p in f["parts"])
            ok = abs(s - total) <= float(f.get("tol", 0))
        except (KeyError, ValueError, TypeError):
            s, total, ok = None, None, False
        out.append({"label": f.get("label", ""), "ok": ok, "sum": s, "total": total})
        if not ok:
            bad_ids |= {f.get("total"), *f.get("parts", [])}
    return out, bad_ids


def check(run, job, feet=None):
    run = run_dir(run)
    rows = [r for r in read_jsonl(run / "evidence" / f"{job}.jsonl") if isinstance(r, dict) and r.get("state") == "found"]
    if not rows:
        raise ValueError(f"evidence/{job}.jsonl has no found rows to check")
    foot_report, in_bad_foot = _feet(run, feet)
    lines, supported, unverified, unsupported = [], 0, [], []
    for r in rows:  # every verdict first: a failure while judging must leave no verify job behind
        if not quote_ok(run, r, set()):
            verdict, note = "unsupported", "value not in its quote, or quote not in the snapshot"
        elif r["id"] in in_bad_foot:
            verdict, note = "unverified", "a foot it belongs to does not add up: " + \
                "; ".join(f["label"] for f in foot_report if not f["ok"])
        else:
            verdict, note = "supported", "in the snapshot text; every foot it belongs to adds up"
        supported += verdict == "supported"
        if verdict == "unverified":
            unverified.append(r["id"])
        elif verdict == "unsupported":
            unsupported.append(r["id"])
        lines.append({"id": r["id"], "lens": "numbers", "verdict": verdict, "passage": r.get("quote", ""),
                      "note": f"local check (intake.py): {note}"})
    v = jobs.new_job(run, "verify", {"claims": [r["id"] for r in rows], "lenses": ["numbers"],
                                     "key": f"intake-check:{job}:{len(list((run / 'jobs').glob('v*.json')))}",
                                     "local": True})
    vp = run / "verification" / f"{v}.verdicts.jsonl"
    vp.parent.mkdir(exist_ok=True)
    vp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8")
    write_atomic(run / "jobs" / f"{v}.result.json", json.dumps(
        {"status": "complete", "outputs": [f"verification/{v}.verdicts.jsonl"],
         "summary": f"local check of {job}: {supported} supported, {len(unverified)} unverified, "
                    f"{len(unsupported)} unsupported"}))
    ok, why = jobs.validate(run, v)
    if not ok:
        jobs.fail(run, v, f"local check did not validate: {why}")  # never left pending: it would hold writers and graders
        raise RuntimeError(f"verify job {v} did not validate: {why}")
    return {"verify_job": v, "supported": supported, "unverified": unverified, "unsupported": unsupported,
            "feet": foot_report}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("run")
    e.add_argument("file")
    e.add_argument("--job", required=True)
    e.add_argument("--client", required=True)
    e.add_argument("--slug", required=True)
    c = sub.add_parser("check")
    c.add_argument("run")
    c.add_argument("--job", required=True)
    c.add_argument("--feet", help="JSON file: [{label, parts: [ids], total: id, tol}]")
    a = ap.parse_args(argv)
    if a.cmd == "extract":
        out = extract(a.run, a.file, a.job, a.client, a.slug)
    else:
        feet = json.loads(Path(a.feet).read_text(encoding="utf-8")) if a.feet else None
        out = check(a.run, a.job, feet)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    sys.exit(0 if a.cmd == "extract" or not (out["unverified"] or out["unsupported"]) else 1)


if __name__ == "__main__":
    main()
