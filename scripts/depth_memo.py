"""The deterministic memo checks of a depth run (blueprint v4 R2 'Grader depth check', §4 grader refusals,
'Regulation in the core'), and the grade rule that makes them count: a grade of a memo they flag must fail it."""
import re
from collections import Counter
from pathlib import Path

import depth_gate
import depth_io as dio
import resolve
from common import run_dir

NOTHING = "this run found nothing beyond the expert default"
# v1.3 (D9: the pilot was withdrawn, yet the memo opened with NOTHING): zero credits, but the recommendation moved.
# tests/tools/precheck.py ARTEFACTS holds a copy: the blind normalizer drops the sentence that carries it.
CHANGED = "the depth stage changed the expert default's recommendation, with no credited novel departure"
NOT_CONSUMED = "depth stage not consumed"
UNSETTLED = ("pending", "retry-due")  # consumption states in which analyze:redteam may still change the credits
REG_LINE = "supersession and program status not swept"
DECISION_SECTIONS = ("answer", "key judgments", "summary", "decision", "recommendation")


def first_line(consumption, credited, change=None):
    """The statement the memo's opening must carry, or None. change: depth_gate.recommendation_change. NOTHING only
    when the final recommendation is the consensus card's and nothing was credited; CHANGED when it moved and nothing
    was credited."""
    if consumption == "not-consumed":
        return NOT_CONSUMED
    if consumption == "consumed" and not credited:
        return CHANGED if change else NOTHING
    return None


def _sections(text):
    """[(heading lowercased, body)]; the opening before the first '## ' heading has heading ''."""
    parts = re.split(r"(?m)^## +(.+?)\s*$", text)
    return [("", parts[0])] + [(parts[i].strip().lower(), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def _paragraphs(body):
    return [p for p in re.split(r"\n\s*\n", body) if p.strip()]


def memo_problems(run, memo):
    """[{"kind": "writing" | "unfixable", "note"}]: what the grader must fail. A stage still unsettled (consumption
    pending or retry-due, unless a quorum skipped it) cannot be graded; credited departures argued (tag [delta:<id>]
    with one of its premise rows in the same paragraph) in the Answer or Key judgments; the opening statement (none
    when a quorum skipped the stage; a recommendation changed with zero credits opens with CHANGED and names the
    consensus card it replaced); a losing
    reconcile row never cited without one of its pairs' winners; a row above a cap (or in another unit) never cited
    without its bridge; the regulation line."""
    run = run_dir(run)
    text = Path(memo).read_text(encoding="utf-8")
    secs = _sections(text)
    opening = secs[0][1].lower().replace("\u2019", "'")  # a typographic apostrophe reads as the line's own
    keys = dio.keyed(run)
    cons = depth_gate.consumption(run, keys)
    credited = [g for g in depth_gate.gate(run, keys=keys) if g["credited"]]
    out = []
    skipped = depth_gate.quorum(run, keys)[0] == "skipped"  # a skipped stage runs the baseline red team, whose
    # analysis update (key analyze:redteam, no mode) is no consumption: no depth opening line, no depth credit check
    if cons in UNSETTLED and not skipped:
        out.append({"kind": "unfixable", "note": f"depth stage not settled (consumption {cons}): the memo cannot be "
                    "graded yet"})
    change = None if skipped else depth_gate.recommendation_change(run, keys)
    need = None if skipped else first_line(cons, credited, change)
    if need == NOT_CONSUMED and NOT_CONSUMED not in opening:
        out.append({"kind": "unfixable", "note": f'the depth stage was not consumed: the memo opens with "{NOT_CONSUMED}"'})
    if need == NOTHING:
        out.append({"kind": "unfixable", "note": "zero credited departures: the depth check fails"
                    + ("" if NOTHING in opening else f'; the memo opens with "{NOTHING}"')})
    if need == CHANGED:  # still no credit: a correction of the expert default is not a novel departure
        out.append({"kind": "unfixable", "note": "zero credited departures: the depth check fails (the review changed "
                    "the expert default's recommendation: a correction, not a credited departure)"})
        i = opening.find(CHANGED)
        end = re.search(r"[.!?](?:\s|$)", opening[i + len(CHANGED):]) if i >= 0 else None
        sentence = opening[i:i + len(CHANGED) + end.start()] if end else opening[i:] if i >= 0 else ""
        if change["from"].lower() not in sentence:  # one sentence: the blind normalizer drops it whole
            out.append({"kind": "writing", "note": f'the memo opens with "{CHANGED}" and names the change in the same '
                        f"sentence, after a colon: the expert default's recommendation (card {change['from']}), what "
                        "replaced it, and the step that moved it"})
    decision = [p for h, b in secs if h.startswith(DECISION_SECTIONS) for p in _paragraphs(b)]
    premises = {d.get("id"): {x.lower() for x in d.get("premise_rows") or [] if isinstance(x, str)}
                for d in depth_gate.deltas(run, keys)}  # cited_in_text lowercases
    for g in credited:
        tag, rows = f"[delta:{g['id']}]", premises.get(g["id"], set())
        if not any(tag in p and dio.cited_in_text(p) & rows for p in decision):
            out.append({"kind": "writing", "note": f"credited departure {g['id']} is not argued in the Answer or Key "
                        f"judgments: tag {tag} with its claim, mechanism and one of its rows {sorted(rows)}"})
    rec = dio.reconcile(run, keys)
    if rec.get("status") == "complete":
        led = dio.ledger(run)
        winners = {}  # a row may lose several pairs: citing any of its winners beside it is enough
        for p in rec.get("pairs") or []:
            if isinstance(p, dict) and p.get("rule") != "unresolved" and isinstance(p.get("loser"), str):
                w = winners.setdefault(p["loser"].lower(), [])
                if isinstance(p.get("winner"), str) and p["winner"].lower() not in w:
                    w.append(p["winner"].lower())
        for para in resolve.units(text):
            ids = dio.cited_in_text(para)
            for loser in sorted(ids & set(winners)):
                if not ids & set(winners[loser]):
                    ws = winners[loser]
                    out.append({"kind": "writing", "note": f"cites losing row {loser} without "
                                f"{'its pair ' if len(ws) == 1 else 'one of its pairs '}{', '.join(ws)}: "
                                f"{para.strip()[:80]}"})
            for c in rec.get("caps") or []:
                if not (isinstance(c, dict) and dio.num(c.get("cap"))):  # check_reconcile refuses it; never crash here
                    continue
                if isinstance(c.get("bridge"), str) and c["bridge"].lower() in ids:
                    continue
                for rid in sorted(ids & {r.lower() for r in c.get("applies_to") or [] if isinstance(r, str)}):
                    v = dio.value(led, rid)
                    have, want = (led.get(rid) or {}).get("unit"), c.get("unit")
                    if v is not None and depth_gate._unit(have) != depth_gate._unit(want):  # as build_flags' cap-unit
                        out.append({"kind": "writing", "note": f"{rid} ({v} {have or 'no unit'}) and cap {c.get('id')} "
                                    f"({c['cap']} {want or 'no unit'}) are in different units: cite it with its bridge "
                                    f"{c.get('bridge')}"})
                    elif v is not None and v > c["cap"]:
                        out.append({"kind": "writing", "note": f"{rid} ({v}) is above cap {c.get('id')} ({c['cap']}) "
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
    """'' when the grade records every memo problem of its deliverable (the job's `deliverable`, memo.md by default)
    as its own critical failure with item 'depth' and the problem's kind, and replays every red-team measured line.
    Called only under depth v1 (depth_cards.grade_hook), where a missing deliverable is refused, never skipped."""
    run = run_dir(run)
    g = dio.load_dict(run / "verification" / f"{jid}.grade.json")
    if not g:
        return ""  # jobs.grade_problem already refuses a missing grade
    rel = (dio.spec(run, jid) or {}).get("deliverable") or "deliverables/memo.md"
    memo = run / str(rel)
    if Path(str(rel)).is_absolute() or ".." in Path(str(rel)).parts or not memo.is_file():
        return f"{rel} is missing: the depth checks read the deliverable the grade grades (the job's deliverable)"
    probs = memo_problems(run, memo)
    fails = [f for f in g.get("failures") or []
             if isinstance(f, dict) and f.get("item") == "depth" and f.get("severity") == "critical"]
    if probs and not fails:
        return ("python3 S/scripts/depth.py memo lists problems: record each as a critical failure with item depth ("
                + "; ".join(p["note"] for p in probs[:3]) + ")")
    need = Counter(p["kind"] for p in probs)
    have = Counter(f.get("kind") for f in fails)
    short = [(k, need[k], have[k]) for k in sorted(need) if have[k] < need[k]]
    if short:
        return ("record each depth problem as its own critical failure with item depth: "
                + "; ".join(f"depth failures need kind {k}: {n} problems, {m} recorded" for k, n, m in short)
                + " (unfixable: the stage gave no credit, was not consumed or is not settled; writing: the memo can "
                "fix it)")
    want = _redteam_measured(run, dio.keyed(run))
    dep = g.get("depth") if isinstance(g.get("depth"), dict) else {}
    have = {m["cited"] for m in dep.get("measured") or [] if isinstance(m, dict) and isinstance(m.get("cited"), str)}
    if want - have:
        return ('grade.json "depth": {"measured": [{"cited", "ok", "note"}]} replays every red-team measured line: '
                f"missing {', '.join(sorted(want - have))}")
    return ""
