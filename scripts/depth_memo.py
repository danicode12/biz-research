"""The deterministic memo checks of a depth run (blueprint v4 R2 'Grader depth check', §4 grader refusals,
'Regulation in the core'), and the grade rule that makes them count: a grade of a memo they flag must fail it."""
import re
from pathlib import Path

import depth_gate
import depth_io as dio
import resolve
from common import run_dir

NOTHING = "this run found nothing beyond the expert default"
NOT_CONSUMED = "depth stage not consumed"
REG_LINE = "supersession and program status not swept"
DECISION_SECTIONS = ("answer", "key judgments", "summary", "decision", "recommendation")


def first_line(consumption, credited):
    """The statement the memo's opening must carry, or None."""
    if consumption == "not-consumed":
        return NOT_CONSUMED
    if consumption == "consumed" and not credited:
        return NOTHING
    return None


def _sections(text):
    """[(heading lowercased, body)]; the opening before the first '## ' heading has heading ''."""
    parts = re.split(r"(?m)^## +(.+?)\s*$", text)
    return [("", parts[0])] + [(parts[i].strip().lower(), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def _paragraphs(body):
    return [p for p in re.split(r"\n\s*\n", body) if p.strip()]


def memo_problems(run, memo):
    """[{"kind": "writing" | "unfixable", "note"}]: what the grader must fail. Credited departures argued (tag
    [delta:<id>] with one of its premise rows) in the Answer or Key judgments; the opening statement; a losing
    reconcile row never cited without its pair; a row above a cap never cited without its bridge; the regulation line."""
    run = run_dir(run)
    text = Path(memo).read_text(encoding="utf-8")
    secs = _sections(text)
    opening = secs[0][1].lower()
    keys = dio.keyed(run)
    cons = depth_gate.consumption(run, keys)
    credited = [g for g in depth_gate.gate(run, keys=keys) if g["credited"]]
    out = []
    need = first_line(cons, credited)
    if need == NOT_CONSUMED and NOT_CONSUMED not in opening:
        out.append({"kind": "unfixable", "note": f'the depth stage was not consumed: the memo opens with "{NOT_CONSUMED}"'})
    if need == NOTHING:
        out.append({"kind": "unfixable", "note": "zero credited departures: the depth check fails"
                    + ("" if NOTHING in opening else f'; the memo opens with "{NOTHING}"')})
    decision = [p for h, b in secs if h.startswith(DECISION_SECTIONS) for p in _paragraphs(b)]
    premises = {d.get("id"): set(d.get("premise_rows") or []) for d in depth_gate.deltas(run, keys)}
    for g in credited:
        tag, rows = f"[delta:{g['id']}]", premises.get(g["id"], set())
        if not any(tag in p and dio.cited_in_text(p) & rows for p in decision):
            out.append({"kind": "writing", "note": f"credited departure {g['id']} is not argued in the Answer or Key "
                        f"judgments: tag {tag} with its claim, mechanism and one of its rows {sorted(rows)}"})
    rec = dio.reconcile(run, keys)
    if rec.get("status") == "complete":
        led = dio.ledger(run)
        pairs = {p["loser"]: p.get("winner") for p in rec.get("pairs") or []
                 if isinstance(p, dict) and p.get("rule") != "unresolved"}
        for para in resolve.units(text):
            ids = dio.cited_in_text(para)
            for loser in sorted(ids & set(pairs)):
                if pairs[loser] not in ids:
                    out.append({"kind": "writing", "note": f"cites losing row {loser} without its pair {pairs[loser]}: "
                                f"{para.strip()[:80]}"})
            for c in rec.get("caps") or []:
                if c.get("bridge") and c["bridge"] in ids:
                    continue
                for rid in sorted(ids & set(c.get("applies_to") or [])):
                    v = dio.value(led, rid)
                    have, want = (led.get(rid) or {}).get("unit"), c.get("unit")
                    if v is not None and depth_gate._unit(have) != depth_gate._unit(want):  # as build_flags' cap-unit
                        out.append({"kind": "writing", "note": f"{rid} ({v} {have or 'no unit'}) and cap {c['id']} "
                                    f"({c['cap']} {want or 'no unit'}) are in different units: cite it with its bridge "
                                    f"{c.get('bridge')}"})
                    elif v is not None and v > c["cap"]:
                        out.append({"kind": "writing", "note": f"{rid} ({v}) is above cap {c['id']} ({c['cap']}) "
                                    f"without its bridge {c.get('bridge')}"})
    ch = depth_gate.chain(run, keys)
    regulatory = any(isinstance(a, dict) and a.get("regulatory") for c in (ch.get("cards") or {}).values()
                     if isinstance(c, dict) for a in c.get("assumptions") or [])
    if regulatory and REG_LINE not in text.lower():
        out.append({"kind": "writing", "note": f'a chain rests on a regulatory premise: the memo states "{REG_LINE}"'})
    return out


def _redteam_measured(run, keys):
    j = keys.get("redteam")
    if not j or dio.job_state(run, j) != "complete":
        return set()
    return {m.get("cited") for m in dio.load_dict(dio.ddir(run) / "redteam" / f"{j}.json").get("measured") or []
            if isinstance(m, dict) and isinstance(m.get("cited"), str)}


def grade_problem(run, jid):
    """'' when the grade counts every memo problem as a critical failure with item 'depth' and the right kind, and
    replays every red-team measured line."""
    run = run_dir(run)
    g = dio.load_dict(run / "verification" / f"{jid}.grade.json")
    memo = run / "deliverables" / "memo.md"
    if not g or not memo.exists():
        return ""  # jobs.grade_problem already refuses a missing grade
    probs = memo_problems(run, memo)
    fails = [f for f in g.get("failures") or []
             if isinstance(f, dict) and f.get("item") == "depth" and f.get("severity") == "critical"]
    if probs and not fails:
        return ("python3 S/scripts/depth.py memo lists problems: record each as a critical failure with item depth ("
                + "; ".join(p["note"] for p in probs[:3]) + ")")
    lacking = {p["kind"] for p in probs} - {f.get("kind") for f in fails}
    if lacking:
        return (f"depth failures need kind {', '.join(sorted(lacking))} (unfixable: the stage gave no credit or was not "
                "consumed; writing: the memo can fix it)")
    want = _redteam_measured(run, dio.keyed(run))
    dep = g.get("depth") if isinstance(g.get("depth"), dict) else {}
    have = {m.get("cited") for m in dep.get("measured") or [] if isinstance(m, dict)}
    if want - have:
        return ('grade.json "depth": {"measured": [{"cited", "ok", "note"}]} replays every red-team measured line: '
                f"missing {', '.join(sorted(want - have))}")
    return ""
