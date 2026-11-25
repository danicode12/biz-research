"""Pre-trial depth check helpers (blueprint v4 §6.3). It only computes; the live steps are in the build plan's H1 runbook.

  precheck.py filter ITEMS.json PRODUCED.json [--keep 5]     the sealed key's items no plain sample produced
  precheck.py normalize MEMO.md OUT.md                         strip process artefacts; OUT.md.map.json maps paragraphs
  precheck.py labels SEED                                      the blind labels of arms A, B, C (seeded coin)
  precheck.py prereg OUT.json FILE...                          hash the pre-registered files; verify with --verify
  precheck.py score LABELS.json KEY.json JUDGE.json... --hits-c H --hits-d H --delta-c D --delta-d D --map-c M --map-d M
                                                               the pass rule under each judge, and the failing origins
"""
import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path

STRIP_SECTIONS = ("method", "what changed since the last version")
ARTEFACTS = ("found nothing beyond the expert default", "depth stage not consumed",
             "supersession and program status not swept", "the consensus card leads")
TAG = re.compile(r"\[delta:([a-z0-9]+)\]")
BRACKETS = re.compile(r"\s*\[[^\]]*\]")
SENTENCE = re.compile(r"(?<=[.!?])\s+")


def filter_key(items, produced, keep=5):
    """The key-maker's items (in its order) that none of the plain samples produced, the first `keep` of them.
    produced: {item id: [bool per sample]}. Fewer than `keep` survivors: redraw the key."""
    kept = [i for i in items if not any(produced.get(i["id"]) or [])]
    if len(kept) < keep:
        raise ValueError(f"only {len(kept)} items survive the sample filter; the key needs {keep}: redraw")
    return kept[:keep]


def normalize(text):
    """(memo, {paragraph number: [delta IDs]}): without the Method and What-changed sections, bracketed citations and
    tags, and the sentences that name the depth stage; paragraphs are numbered from 1 in the output."""
    blocks = re.split(r"(?m)^(?=## )", text)
    kept = [b for b in blocks if not (b.startswith("## ") and b[3:].split("\n", 1)[0].strip().lower().startswith(STRIP_SECTIONS))]
    out, tags = [], {}
    for para in re.split(r"\n\s*\n", "".join(kept)):
        deltas = TAG.findall(para)
        clean = " ".join(s for s in SENTENCE.split(BRACKETS.sub("", para))
                         if not any(a in s.lower() for a in ARTEFACTS)).strip()
        if not clean:
            continue
        out.append(clean)
        if deltas:
            tags[len(out)] = deltas
    return "\n\n".join(out) + "\n", tags


def labels(seed, arms=("A", "B", "C")):
    """{label: arm}: a seeded coin assigns the blind labels X, Y, Z."""
    order = list(arms)
    random.Random(seed).shuffle(order)
    return dict(zip(("X", "Y", "Z", "W")[:len(order)], order))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prereg(out, files):
    """Pre-registration: the SHA-256 of every pre-registered file (pass rule, arms, judge prompts, the sealed key)."""
    rec = {"files": {str(f): sha(f) for f in files}}
    Path(out).write_text(json.dumps(rec, indent=2, sort_keys=True))
    return rec


def verify(prereg_path):
    """The files whose content changed since pre-registration ([] means sealed)."""
    rec = json.loads(Path(prereg_path).read_text())
    return [f for f, h in rec["files"].items() if not Path(f).exists() or sha(f) != h]


def _hits(memo):
    """Key items a judge marks argued and decision-changing in one memo."""
    return {i["key"] for i in memo.get("items") or [] if i.get("argued") and i.get("changes_decision")}


def verdict(judges, lab, key, hits_d):
    """The pre-registered pass rule under each of two distinct judges: C >= 3 of the 5 key items, C >= A + 2,
    C >= B + 1, C states the planted implication, and in arm D no decoy is credited (hits.json) or argued (the
    judge's decoy marks)."""
    five = {i["id"] for i in key["items"]}
    decoy_credited = (hits_d.get("origins") or {}).get("decoy", {}).get("credited", 0)
    per = []
    for j in judges:
        memos = {lab[label]: m for label, m in j["memos"].items() if label in lab}
        n = {a: len(_hits(memos.get(a, {})) & five) for a in ("A", "B", "C")}
        planted = key["planted"]["id"] in _hits(memos.get("C", {}))
        decoy = j.get("decoy", {})
        ok = {"C>=3": n["C"] >= 3, "C>=A+2": n["C"] >= n["A"] + 2, "C>=B+1": n["C"] >= n["B"] + 1, "planted": planted,
              "decoy": not decoy_credited and not decoy.get("argued")}
        per.append({"judge": j["judge"], "counts": n, "checks": ok, "pass": all(ok.values())})
    both = len({p["judge"] for p in per}) >= 2  # "under both judges": two distinct judges, each passing
    return {"pass": both and all(p["pass"] for p in per), "judges": per}


def attribute(judges, lab, paragraph_map, deltas, hits_c, hits_d):
    """Key hits per origin, through the paragraphs a judge cites (normalize's map) to delta IDs (delta.json), in arms C
    and D; the failing components: origins present in C or D with zero key hits, and the decoy leak if any."""
    per = {}
    for j in judges:
        for label, memo in j["memos"].items():
            arm = lab.get(label) or label
            if arm not in ("C", "D"):
                continue
            pmap = {int(k): v for k, v in (paragraph_map.get(arm) or {}).items()}
            origin_of = {d["id"]: d.get("origin") for d in deltas.get(arm) or []}
            for item in memo.get("items") or []:
                if item.get("argued") and item.get("changes_decision"):
                    for p in item.get("paragraphs") or []:
                        for did in pmap.get(int(p), []):
                            o = origin_of.get(did, "unknown")
                            per[o] = per.get(o, 0) + 1
    present = set((hits_c.get("origins") or {})) | set((hits_d.get("origins") or {}))
    failing = sorted(o for o in present if o not in ("consensus", "decoy") and not per.get(o))
    leak = ((hits_d.get("origins") or {}).get("decoy", {}).get("credited", 0) > 0
            or any(j.get("decoy", {}).get("argued") for j in judges))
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
    a = ap.parse_args(argv)
    load = lambda x: json.loads(Path(x).read_text())  # noqa: E731
    if a.cmd == "filter":
        print(json.dumps(filter_key(load(a.items)["items"], load(a.produced), a.keep), indent=2))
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
        print(json.dumps(prereg(a.out, a.files), indent=2))
    else:
        lab, key, judges = load(a.labels), load(a.key), [load(j) for j in a.judges]
        v = verdict(judges, lab, key, load(a.hits_d))
        at = attribute(judges, lab, {"C": load(a.map_c), "D": load(a.map_d)},
                       {"C": load(a.delta_c).get("deltas"), "D": load(a.delta_d).get("deltas")},
                       load(a.hits_c), load(a.hits_d))
        print(json.dumps({**v, **at}, indent=2))
        sys.exit(0 if v["pass"] else 1)


if __name__ == "__main__":
    main()
