"""Machine checks on a leaf analyst's finding card (spec 5.2). A card that fails is refused and the leaf reruns:
numbers in its answer must resolve (resolve.py's rules); each number states its universe, and its basis when the pack
mixes bases; an annualized value states its term and the row the term comes from; a gate is a calc row; contrary rows
in the pack are weighed; a model input equals its row's value or carries a judgment."""
import json
import math

import resolve
from calc import row_value
from common import read_jsonl, run_dir
from merge import merge
from model import NAME

NEED = ("leaf", "question", "answer", "numbers", "model_inputs", "likelihood", "confidence", "weakest_input",
        "contrary_considered", "conflicts", "gaps")
UNIVERSE = ("geo", "period", "measure", "entity")


def fresh_ledger(run):
    """ledger.csv, merged first when an evidence shard is newer (a leaf's own calc rows reach it only then)."""
    run = run_dir(run)
    lp = run / "ledger.csv"
    newest = max((p.stat().st_mtime_ns for p in (run / "evidence").glob("*.jsonl")), default=0)
    if not lp.exists() or newest > lp.stat().st_mtime_ns:
        merge(run)
    return resolve.load_ledger(run)


def _list(x):
    """A card field that should be a list: a lone value counts as a one-entry list (checked, never raised on)."""
    return x if isinstance(x, list) else [x] if x else []


def _usable(led, rid):
    return isinstance(rid, str) and rid in led and not resolve.unusable(led, rid)


def card_problem(run, job):
    run = run_dir(run)
    jid = job["id"]
    try:
        card = json.loads((run / "analysis" / "cards" / f"{jid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        card = None
    if not isinstance(card, dict):
        return f"analysis/cards/{jid}.json is missing or not a JSON object"
    miss = [k for k in NEED if k not in card]
    if miss:
        return f"the card misses {', '.join(miss)}"
    if card["leaf"] != job.get("leaf"):
        return f"card leaf {card['leaf']!r} is not the job's leaf {job.get('leaf')!r}"
    led = fresh_ledger(run)
    pack = read_jsonl(run / "analysis" / "packs" / f"{job.get('leaf')}.jsonl")
    p = []
    tmp = run / "searchlog" / f"tmp-{jid}" / "answer.md"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(str(card["answer"]), encoding="utf-8", errors="replace")  # a lone surrogate must not raise
    rep = resolve.resolve(run, tmp, checks=False)
    for k in ("dangling", "unusable", "uncited", "mismatched"):
        if rep.get(k):
            p.append(f"answer: {k} {json.dumps(rep[k][:3], ensure_ascii=False)}")
    bases = {b for r in pack for b in (r.get("tags") or {}).get("basis", [])}
    for n in card["numbers"] if isinstance(card["numbers"], list) else [None]:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str):
            p.append("each numbers entry needs an id")
            continue
        if not _usable(led, n["id"]):
            p.append(f"numbers: {n['id']} is not a usable ledger row")
        u = n.get("universe") if isinstance(n.get("universe"), dict) else {}
        lacks = [k for k in UNIVERSE if not str(u.get(k) or "").strip()]
        if len(bases) > 1 and not str(u.get("basis") or "").strip():
            lacks.append("basis")
        if lacks:
            p.append(f"numbers: {n['id']} universe lacks {', '.join(lacks)}")
    for a in _list(card.get("annualized")):
        t = a.get("term_months") if isinstance(a, dict) else None
        ok = (isinstance(t, (int, float)) and not isinstance(t, bool) and 0 < t < 1e6
              and _usable(led, a.get("id")) and _usable(led, a.get("term_source")))
        if not ok:
            p.append(f"annualized {a.get('id') if isinstance(a, dict) else a}: needs a usable id, term_months > 0 "
                     "and a usable term_source row")
    for g in _list(card.get("gates")):
        gid = g.get("id") if isinstance(g, dict) else None
        if not (isinstance(gid, str) and gid.startswith("calc-") and _usable(led, gid)):
            p.append(f"gate {gid}: must be a usable calc row in the ledger (compute the threshold)")
    if any(r.get("contrary") for r in pack) and not card["contrary_considered"]:
        p.append("contrary_considered is empty but the pack holds contrary rows: weigh at least one")
    for m in card["model_inputs"] if isinstance(card["model_inputs"], list) else [None]:
        if not isinstance(m, dict) or not NAME.fullmatch(str(m.get("name") or "")):
            p.append(f"model input {m!r}: needs a model name (lowercase letters, digits, _)")
            continue
        if m.get("id"):
            try:
                v = float(m.get("value"))
                ok = math.isfinite(v) and _usable(led, m["id"]) and abs(row_value(run, m["id"]) - v) <= 1e-9 * max(1.0, abs(v))
            except (TypeError, ValueError, KeyError, OverflowError):
                ok = False
            if not ok:
                p.append(f"model input {m['name']}: value must equal usable row {m['id']}'s value")
        elif not str(m.get("judgment") or "").strip():
            p.append(f"model input {m['name']}: needs an evidence id or a judgment")
    return "; ".join(p)
