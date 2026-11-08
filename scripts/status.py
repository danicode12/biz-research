"""Render STATUS.md from what is on disk, and append decisions to log.jsonl."""
import argparse
import json

from common import append_jsonl, now_iso, read_jsonl, run_dir
from jobs import summary as job_summary


def log(run, event, detail, next_step=None):
    entry = {"ts": now_iso(), "event": event, "detail": detail}
    if next_step:
        entry["next"] = next_step
    append_jsonl(run_dir(run) / "log.jsonl", entry)


def grade_line(run):
    files = sorted((run / "verification").glob("g*.grade.json"), key=lambda f: (len(f.name), f.name))
    if not files:
        return "not graded yet"
    g = json.loads(files[-1].read_text())
    return f"{'pass' if g.get('pass') else 'fail'} ({files[-1].name.split('.')[0]}), failures {len(g.get('failures', []))}"


def render(run):
    run = run_dir(run)
    js = job_summary(run)
    ms_path = run / "verification" / "merge-summary.json"
    ms = json.loads(ms_path.read_text()) if ms_path.exists() else {}
    entries = read_jsonl(run / "log.jsonl")
    lines = [f"# STATUS: {run.name}", "", f"_Generated {now_iso()} by status.py from files on disk. Do not edit._", "",
             "## Jobs", f"- total {js['total']} · done {js['done']} · pending {js['pending']} · failed {js['failed']}"]
    lines += [f"  - {t}: done {c['done']}, pending {c['pending']}, failed {c['failed']}" for t, c in sorted(js["by_type"].items())]
    lines += ["", "## Evidence"]
    if ms:
        lines += [f"- rows {ms['rows']} · found {ms['found']} · quotes verified in snapshot {ms['quote_ok']} · rejects {ms['rejects']}",
                  f"- checklist items met {ms['items_met']}/{ms['items_total']}",
                  f"- mandatory items not yet met: {', '.join(i for i in ms['mandatory_unmet'] if i not in ('K01', 'K02')) or 'none'}"]
    else:
        lines.append("- not merged yet")
    lines.append(f"- grade: {grade_line(run)}")
    usage = run.parent / ".usage.json"
    if usage.exists():
        lines += ["", "## Usage", "```", usage.read_text().strip(), "```"]
    lines += ["", "## Recent log"] + [f"- {e.get('ts', '')} {e.get('event', '')}: {e.get('detail', '')}" for e in entries[-10:]]
    nxt = next((e["next"] for e in reversed(entries) if e.get("next")), None)
    lines += ["", "## Next", f"- {nxt or 'follow the conductor loop in SKILL.md'}", ""]
    (run / "STATUS.md").write_text("\n".join(lines), encoding="utf-8")
    return run / "STATUS.md"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("render").add_argument("run")
    lg = sub.add_parser("log")
    for arg in ("run", "event", "detail"):
        lg.add_argument(arg)
    lg.add_argument("--next")
    a = ap.parse_args(argv)
    if a.cmd == "render":
        print(render(a.run))
    else:
        log(a.run, a.event, a.detail, a.next)


if __name__ == "__main__":
    main()
