"""Pre-trial depth check helpers. It only computes; the live steps were run by hand (docs/evaluation.md has the record).

  precheck.py filter ITEMS.json PRODUCED.json [--keep 5]     the sealed key's items no plain sample produced
  precheck.py normalize MEMO.md OUT.md                         strip process artefacts; OUT.md.map.json maps paragraphs
  precheck.py labels SEED                                      the blind labels of arms A, B, C (seeded coin)
  precheck.py prereg OUT.json FILE...                          hash the pre-registered files; verify with --verify
  precheck.py score LABELS.json KEY.json JUDGE.json... --hits-c H --hits-d H --delta-c D --delta-d D --map-c M --map-d M
                     [--prereg PREREG.json]                    the pass rule under each judge, and the failing origins;
                                                               refuses when a pre-registered file changed
The gate fails closed: a malformed label, key, judge file or hits.json refuses (pass false, the reason in checks).
"""
import argparse
import collections
import hashlib
import json
import random
import re
import sys
from pathlib import Path

STRIP_SECTIONS = ("method", "what changed since the last version")
ARTEFACTS = ("found nothing beyond the expert default", "depth stage not consumed",
             "supersession and program status not swept", "the consensus card leads",
             # scripts/depth_memo.py CHANGED (copied: the tool stays stdlib-only); the memo names the change in the same
             # sentence, so dropping the sentence drops the card ID and the step with it
             "the depth stage changed the expert default's recommendation, with no credited novel departure")
TAG = re.compile(r"\[delta:([a-z0-9]+)\]")
LINK = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")  # a Markdown link keeps its text, loses its URL
BRACKETS = re.compile(r"[ \t]*\[([^\[\]\n]*)\]")  # one balanced bracket on one line; an unbalanced [ stays literal
# a process token inside a bracket: a ledger ID (c01-003, calc-001, r01-008, d01-001), the [J] judgment mark, [run:<key>]
CITATION = re.compile(r"(?:[a-z]+\d*-\d+|J|run:\w+|delta:\w+)")
WORD = re.compile(r"\w+")
SENTENCE = re.compile(r"((?<=[.!?])\s+)")
BLOCK_START = re.compile(r"[ \t]*(?:#{1,6} |[-*+] |\d+[.)] )")  # a heading or a list item starts its own line
HEADING = re.compile(r"[ \t]*#{1,6} ")
RUN_LINE = re.compile(r"[ \t]*_Run .*_[ \t]*")  # the memo's "_Run <run>, <date>. ..._" line names the arm folder
ARM_PATH = re.compile(r"`?\S*/arm-[A-Za-z]\b[^\s`]*`?")  # a quoted path through the trial's project folder $H/arm-<X>
ARMS = ("A", "B", "C")
# depth_io.credit_origin minus "decoy" (copied: the tool stays stdlib-only). Verification origins (referee:*, redteam,
# reconcile, assumption, unknown) and the consensus control never earn key credit.
CREDIT = ("inherited", "implied", "deepen:rows")


def credit_origin(origin):
    o = str(origin or "")
    return o.startswith("thesis:") or o in CREDIT


def filter_key(items, produced, keep=5):
    """The key-maker's items (in its order) that none of the plain samples produced, the first `keep` of them.
    produced: {item id: [bool per sample]}. Fewer than `keep` survivors: redraw the key."""
    stray = sorted(set(produced) - {i["id"] for i in items})
    if stray:
        raise ValueError(f"produced names IDs that are not key-maker items: {', '.join(stray)}")
    kept = [i for i in items if not any(produced.get(i["id"]) or [])]
    if len(kept) < keep:
        raise ValueError(f"only {len(kept)} items survive the sample filter; the key needs {keep}: redraw")
    return kept[:keep]


def _lines(para):
    """The paragraph's units: a heading line, a list item (with its continuation lines) or a run of prose lines."""
    units = []
    for line in para.split("\n"):
        if units and not BLOCK_START.match(line) and not HEADING.match(units[-1]):
            units[-1] += "\n" + line
        else:
            units.append(line)
    return units


def _clean(unit, removed=None):
    """One unit without the artefact sentences; whitespace between the kept sentences is the original. The text of
    each dropped sentence is appended to `removed`."""
    removed = [] if removed is None else removed
    if RUN_LINE.fullmatch(unit) or HEADING.match(unit):
        if RUN_LINE.fullmatch(unit):
            removed.append(unit)
            return ""
        return unit
    parts = SENTENCE.split(unit)
    kept = []
    for i in range(0, len(parts), 2):
        if any(a in parts[i].lower().replace("\u2019", "'") for a in ARTEFACTS):
            removed.append(parts[i])
        else:
            kept.append((parts[i], parts[i + 1] if i + 1 < len(parts) else ""))
    return "".join(s + sep for s, sep in kept).rstrip()


def _bracket(m, removed):
    """A bracket of only process tokens (ledger IDs, [J], [run:..]) goes, with the space before it. A mixed bracket
    drops its citation parts and keeps the rest as plain text in parentheses; any other bracket keeps its text."""
    parts = [p.strip() for p in re.split(r"[,;]", m.group(1)) if p.strip()]
    cites = [p for p in parts if CITATION.fullmatch(p)]
    rest = [p for p in parts if not CITATION.fullmatch(p)]
    if not rest:
        removed.append(m.group(1))
        return ""
    if not cites:
        return m.group(0)
    removed.extend(cites)
    return f" ({', '.join(rest)})"


def _words(texts):
    return collections.Counter(w.lower() for t in texts for w in WORD.findall(t))


def normalize(text):
    """(memo, {paragraph number: [delta IDs]}): without the Method and What-changed sections, the "_Run ..._" line,
    bracketed citations and tags (link text stays), and the sentences that name the depth stage; heading lines and
    list items keep their own lines. Paragraphs are numbered from 1 in the output."""
    # the run line names the arm folder: drop it before the units are grouped, since _lines merges a prose line
    # (the depth opening line under it, with no blank line between) into the run line's unit
    original, removed = text, []  # `removed` collects the text of every known artefact, for the deletion guard
    text = "\n".join(line for line in text.split("\n") if not RUN_LINE.fullmatch(line))
    removed += [line for line in original.split("\n") if RUN_LINE.fullmatch(line)]
    text = ARM_PATH.sub(lambda m: removed.append(m.group(0)) or "", text)  # the run folder name is neutral, but its
    # project folder names the arm
    blocks = re.split(r"(?m)^(?=## )", text)
    is_stripped = lambda b: b.startswith("## ") and b[3:].split("\n", 1)[0].strip().lower().startswith(STRIP_SECTIONS)  # noqa: E731
    removed += [b for b in blocks if is_stripped(b)]
    kept = [b for b in blocks if not is_stripped(b)]
    out, tags = [], {}
    for para in re.split(r"\n\s*\n", "".join(kept)):
        deltas = TAG.findall(para)
        removed.extend(m.group(0) for m in TAG.finditer(para))
        removed.extend(m.group(2) for m in LINK.finditer(para))
        para = BRACKETS.sub(lambda m: _bracket(m, removed), LINK.sub(r"\1", para))
        units = [_clean(u, removed) for u in _lines(para)]
        clean = "\n".join(u for u in units if u.strip()).strip()
        if not clean:
            continue
        out.append(clean)
        if deltas:
            tags[len(out)] = deltas
    result = "\n\n".join(out) + "\n"
    lost = _words([original]) - _words([result]) - _words(removed)
    if lost:  # the check's rule: the normalizer never changes a claim, number, hedge or argument
        raise ValueError("normalize refuses: unexpected deletion of: " + ", ".join(sorted(lost.elements())))
    return result, tags


def labels(seed, arms=("A", "B", "C")):
    """{label: arm}: a seeded coin assigns the blind labels X, Y, Z."""
    order = list(arms)
    random.Random(seed).shuffle(order)
    return dict(zip(("X", "Y", "Z", "W")[:len(order)], order))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prereg(out, files):
    """Pre-registration: the SHA-256 of every pre-registered file (pass rule, arms, judge prompts, the sealed key).
    Refuses an empty list and an existing record (a seal is written once)."""
    if not files:
        raise ValueError("pre-registration needs at least one file")
    if Path(out).exists():
        raise ValueError(f"{out} exists: a pre-registration is written once")
    rec = {"files": {str(f): sha(f) for f in files}}
    Path(out).write_text(json.dumps(rec, indent=2, sort_keys=True))
    return rec


def verify(prereg_path):
    """The files whose content changed since pre-registration ([] means sealed)."""
    rec = json.loads(Path(prereg_path).read_text())
    return [f for f, h in rec["files"].items() if not Path(f).exists() or sha(f) != h]


def _argued(memo):
    """The items a judge marks argued and decision-changing in one memo."""
    items = memo.get("items") if isinstance(memo, dict) else None
    return [i for i in items or [] if isinstance(i, dict) and i.get("argued") and i.get("changes_decision")]


def _hits(memo):
    """Key items a judge marks argued and decision-changing in one memo (an item's key is an ID: a string)."""
    return {i["key"] for i in _argued(memo) if isinstance(i.get("key"), str)}


def _key_ids(key):
    """(the 5 item IDs, the planted ID); a malformed key gives what it can, and verdict refuses it."""
    items = key.get("items") if isinstance(key, dict) else None
    five = [i.get("id") for i in items or [] if isinstance(i, dict)]
    pl = key.get("planted") if isinstance(key, dict) else None
    planted = pl.get("id") if isinstance(pl, dict) else None
    return five, planted


def verdict(judges, lab, key, hits_d):
    """The pre-registered pass rule under each of two distinct judges: C >= 3 of the 5 key items, C >= A + 2,
    C >= B + 1, C states the planted implication, and in arm D no decoy is credited (hits.json) or argued (the
    judge's decoy marks). It fails closed: the setup checks (labels, key, the decoy cards in hits.json, two distinct
    judges) and each judge's file checks (every label's memo, a boolean decoy mark) must hold,
    or the verdict refuses and names the reason."""
    lab = lab if isinstance(lab, dict) else {}
    five, planted_id = _key_ids(key)
    decoy = ((hits_d or {}).get("origins") or {}).get("decoy") if isinstance(hits_d, dict) else None
    decoy = decoy if isinstance(decoy, dict) else {}
    decoy_credited = decoy.get("credited", 0)
    judges = [j for j in judges or [] if isinstance(j, dict)]
    ids_ok = all(isinstance(i, str) and i.strip() for i in five + [planted_id])  # a None or list ID is never "hit"
    checks = {"labels": sorted(map(str, lab.values())) == list(ARMS),
              "key": bool(ids_ok and len(five) == 5 == len(set(five)) and planted_id not in five),
              "decoy-cards": (decoy.get("cards") or 0) >= 2,
              "two-judges": len({j.get("judge") for j in judges if j.get("judge")}) >= 2}
    per = []
    for j in judges:
        raw = j.get("memos") if isinstance(j.get("memos"), dict) else {}
        memos = {lab[label]: m for label, m in raw.items() if label in lab}
        n = {a: len(_hits(memos.get(a, {})) & {i for i in five if isinstance(i, str)}) for a in ARMS}
        mark = j.get("decoy") if isinstance(j.get("decoy"), dict) else {}
        ok = {"memos": bool(lab) and all(isinstance(raw.get(label), dict) for label in lab),
              "decoy-marked": isinstance(mark.get("argued"), bool),
              "C>=3": n["C"] >= 3, "C>=A+2": n["C"] >= n["A"] + 2, "C>=B+1": n["C"] >= n["B"] + 1,
              "planted": isinstance(planted_id, str) and planted_id in _hits(memos.get("C", {})),
              "decoy": not decoy_credited and mark.get("argued") is False}
        per.append({"judge": j.get("judge"), "counts": n, "checks": ok, "pass": all(ok.values())})
    refused = [k for k, v in checks.items() if not v] + sorted(
        {f"{p['judge']}:{k}" for p in per for k in ("memos", "decoy-marked") if not p["checks"][k]})
    return {"pass": not refused and all(p["pass"] for p in per), "refused": refused, "checks": checks,
            "judges": per}


def attribute(judges, lab, paragraph_map, deltas, hits_c, hits_d, key):
    """Key hits per credit-earning origin, through the paragraphs a judge cites (normalize's map) to delta IDs
    (delta.json), in arms C and D; only items whose key is a key ID count. The failing components: credit-earning
    origins present in C or D with zero key hits, and the decoy leak if any. Verification origins never fail."""
    five, planted_id = _key_ids(key)
    key_ids = {i for i in five + [planted_id] if isinstance(i, str)}
    judges = [j for j in judges or [] if isinstance(j, dict)]  # a malformed file attributes nothing, never crashes
    hits_c, hits_d = (h if isinstance(h, dict) else {} for h in (hits_c, hits_d))
    per = {}
    for j in judges:
        for label, memo in (j.get("memos") if isinstance(j.get("memos"), dict) else {}).items():
            arm = lab.get(label) or label
            if arm not in ("C", "D"):
                continue
            pm = paragraph_map.get(arm)
            pmap = {int(k): v for k, v in (pm if isinstance(pm, dict) else {}).items()
                    if str(k).isdigit() and isinstance(v, list)}
            origin_of = {d["id"]: d.get("origin") for d in deltas.get(arm) or []
                         if isinstance(d, dict) and isinstance(d.get("id"), str)}
            for item in _argued(memo):
                if item.get("key") not in key_ids:
                    continue
                for p in item.get("paragraphs") if isinstance(item.get("paragraphs"), list) else []:
                    for did in pmap.get(p if type(p) is int else int(p) if str(p).isdigit() else -1, []):
                        o = origin_of.get(did, "unknown") if isinstance(did, str) else "unknown"
                        if credit_origin(o):
                            per[o] = per.get(o, 0) + 1
    origins = [h.get("origins") if isinstance(h.get("origins"), dict) else {} for h in (hits_c, hits_d)]
    present = set(origins[0]) | set(origins[1])
    failing = sorted(o for o in present if credit_origin(o) and not per.get(o))
    decoy = origins[1].get("decoy") if isinstance(origins[1].get("decoy"), dict) else {}
    credited = decoy.get("credited", 0)
    leak = ((isinstance(credited, (int, float)) and credited > 0)
            or any(isinstance(j.get("decoy"), dict) and j["decoy"].get("argued") for j in judges))
    return {"hits": dict(sorted(per.items())), "failing": failing + (["decoy-leak"] if leak else [])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("filter")
    f.add_argument("items")
    f.add_argument("produced")
    f.add_argument("--keep", type=int, default=5)
    n = sub.add_parser("normalize")
    n.add_argument("memo")
    n.add_argument("out")
    lb = sub.add_parser("labels")
    lb.add_argument("seed", type=int)
    p = sub.add_parser("prereg")
    p.add_argument("out")
    p.add_argument("files", nargs="*")
    p.add_argument("--verify", action="store_true")
    s = sub.add_parser("score")
    s.add_argument("labels")
    s.add_argument("key")
    s.add_argument("judges", nargs="+")
    for k in ("hits-c", "hits-d", "delta-c", "delta-d", "map-c", "map-d"):
        s.add_argument(f"--{k}", required=True)
    s.add_argument("--prereg", help="the pre-registration record: score refuses when any sealed file changed")
    a = ap.parse_args(argv)
    load = lambda x: json.loads(Path(x).read_text())  # noqa: E731
    if a.cmd == "filter":
        try:
            print(json.dumps(filter_key(load(a.items)["items"], load(a.produced), a.keep), indent=2))
        except ValueError as e:
            sys.exit(f"filter: {e}")
    elif a.cmd == "normalize":
        text, tags = normalize(Path(a.memo).read_text())
        Path(a.out).write_text(text)
        Path(a.out + ".map.json").write_text(json.dumps(tags, indent=2))
    elif a.cmd == "labels":
        print(json.dumps(labels(a.seed), indent=2))
    elif a.cmd == "prereg":
        if a.verify:
            changed = verify(a.out)
            print(json.dumps({"changed": changed}))
            sys.exit(1 if changed else 0)
        try:
            print(json.dumps(prereg(a.out, a.files), indent=2))
        except ValueError as e:
            sys.exit(f"prereg: {e}")
    else:
        if a.prereg and (changed := verify(a.prereg)):
            sys.exit(f"score: pre-registration changed: {', '.join(changed)}")
        lab, key, judges = load(a.labels), load(a.key), [load(j) for j in a.judges]
        v = verdict(judges, lab, key, load(a.hits_d))
        try:  # attribution is a diagnostic: a malformed file never hides the verdict computed above
            dl = lambda x: (lambda o: o.get("deltas") if isinstance(o, dict) else None)(load(x))  # noqa: E731
            at = attribute(judges, lab if isinstance(lab, dict) else {}, {"C": load(a.map_c), "D": load(a.map_d)},
                           {"C": dl(a.delta_c), "D": dl(a.delta_d)}, load(a.hits_c), load(a.hits_d), key)
        except Exception as e:  # noqa: BLE001
            at = {"hits": {}, "failing": [], "attribute_error": f"{type(e).__name__}: {e}"}
        print(json.dumps({**v, **at}, indent=2))
        sys.exit(0 if v["pass"] else 1)


if __name__ == "__main__":
    main()
