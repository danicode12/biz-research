"""Jobs as files. A job is done only when its result validated and a done marker holds its spec hash."""
import argparse
import json
import re
import sys
from pathlib import Path

from common import now_iso, read_jsonl, run_dir, sha256_text
from merge import SEVERITY

LETTERS = {"collect": "c", "datapull": "d", "extract": "x", "verify": "v", "estimate": "e",
           "gapfind": "f", "analyze": "a", "redteam": "r", "write": "w", "grade": "g"}
TERMINAL = {"complete", "not_found", "blocked"}
MAX_ATTEMPTS = 3
VERDICTS = SEVERITY + ["unverified"]


def _dir(run):
    return run_dir(run) / "jobs"


def new_job(run, jtype, spec):
    d = _dir(run)
    d.mkdir(parents=True, exist_ok=True)
    letter = LETTERS[jtype]
    n = max((int(p.stem[1:]) for p in d.glob(f"{letter}*.json") if re.fullmatch(rf"{letter}\d+", p.stem)), default=0) + 1
    jid = f"{letter}{n:02d}"
    job = {**spec, "id": jid, "type": jtype, "template_version": spec.get("template_version", 1), "created": now_iso()}
    (d / f"{jid}.json").write_text(json.dumps(job, indent=2, ensure_ascii=False))
    return jid


def spec_hash(run, jid):
    return sha256_text((_dir(run) / f"{jid}.json").read_text(encoding="utf-8"))


def _marker(run, jid, kind):
    return _dir(run) / f"{jid}.{kind}"


def is_done(run, jid):
    m = _marker(run, jid, "done")
    return m.exists() and m.read_text().strip() == spec_hash(run, jid)


def is_failed(run, jid):
    m = _marker(run, jid, "failed")
    return m.exists() and m.read_text().split("\n", 1)[0] == spec_hash(run, jid)


def all_ids(run):
    return sorted(p.stem for p in _dir(run).glob("*.json") if re.fullmatch(r"[a-z]\d+", p.stem))


def pending(run):
    return [j for j in all_ids(run) if not is_done(run, j) and not is_failed(run, j)]


def check_result(run, jid):
    """'' if the job's result is acceptable, else the reason."""
    run = run_dir(run)
    job = json.loads((_dir(run) / f"{jid}.json").read_text(encoding="utf-8"))
    try:
        res = json.loads((_dir(run) / f"{jid}.result.json").read_text(encoding="utf-8"))
    except ValueError:
        res = None
    if not isinstance(res, dict):
        return "result.json is not a valid JSON object"
    status = res.get("status")
    if status not in TERMINAL:
        return f"status {status!r} is not terminal ({sorted(TERMINAL)})"
    if status == "not_found" and not res.get("searches"):
        return "not_found needs the searches run"
    if status == "blocked" and not res.get("routes"):
        return "blocked needs the access routes tried"
    if status == "complete":
        if job["type"] in ("collect", "datapull"):
            rows = read_jsonl(run / "evidence" / f"{jid}.jsonl")
            if not any(isinstance(r, dict) and r.get("state") == "found" and (r.get("snapshot") or r.get("query_url")) for r in rows):
                return "complete needs at least one found row with a snapshot"
        else:
            outs = res.get("outputs") or []
            if not outs or not all((run / o).exists() for o in outs):
                return "complete needs existing output files listed in 'outputs'"
            if job["type"] == "verify":
                vs = read_jsonl(run / "verification" / f"{jid}.verdicts.jsonl")
                if not any(isinstance(v, dict) and isinstance(v.get("id"), str) and v.get("verdict") in VERDICTS
                           for v in vs):
                    return f"verification/{jid}.verdicts.jsonl needs lines with an id and a verdict in {VERDICTS}"
    return ""


def validate(run, jid):
    d = _dir(run)
    rp = d / f"{jid}.result.json"
    if not rp.exists():
        return False, "no result yet"
    if rp.stat().st_mtime_ns < (d / f"{jid}.json").stat().st_mtime_ns:  # written for an older spec
        rp.replace(d / f"{jid}.result.stale.json")
        return False, "no result yet"
    reason = check_result(run, jid)
    h = spec_hash(run, jid)
    if not reason:
        _marker(run, jid, "done").write_text(h)
        return True, "done"
    att = _marker(run, jid, "attempts")
    prev, _, ph = att.read_text().partition(" ") if att.exists() else ("0", "", "")
    n = (int(prev) if ph.strip() == h else 0) + 1
    att.write_text(f"{n} {h}")
    rp.replace(d / f"{jid}.result.rejected-{n}.json")  # consume: the agent must write a fresh result
    if n >= MAX_ATTEMPTS:
        _marker(run, jid, "failed").write_text(f"{h}\n{reason}")
        return False, f"failed after {n} attempts: {reason}"
    return False, f"attempt {n}: {reason}"


def summary(run):
    out = {"total": 0, "done": 0, "failed": 0, "pending": 0, "by_type": {}}
    for j in all_ids(run):
        t = json.loads((_dir(run) / f"{j}.json").read_text(encoding="utf-8"))["type"]
        s = "done" if is_done(run, j) else "failed" if is_failed(run, j) else "pending"
        out["total"] += 1
        out[s] += 1
        out["by_type"].setdefault(t, {"done": 0, "failed": 0, "pending": 0})[s] += 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("run")
    n.add_argument("type", choices=sorted(LETTERS))
    n.add_argument("spec", help="JSON string, or @path/to/spec.json")
    for name in ("pending", "summary"):
        sub.add_parser(name).add_argument("run")
    v = sub.add_parser("validate")
    v.add_argument("run")
    v.add_argument("ids", nargs="*", help="default: every pending job that has a result file")
    a = ap.parse_args(argv)
    if a.cmd == "new":
        spec = json.loads(Path(a.spec[1:]).read_text() if a.spec.startswith("@") else a.spec)
        print(new_job(a.run, a.type, spec))
    elif a.cmd == "pending":
        print("\n".join(pending(a.run)))
    elif a.cmd == "summary":
        print(json.dumps(summary(a.run), indent=2))
    else:
        ids = a.ids or [j for j in pending(a.run) if (_dir(a.run) / f"{j}.result.json").exists()]
        results = {j: validate(a.run, j)[1] for j in ids}
        print(json.dumps(results, indent=2))
        sys.exit(0 if all(v == "done" for v in results.values()) else 1)


if __name__ == "__main__":
    main()
