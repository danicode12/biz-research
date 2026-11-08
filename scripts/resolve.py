"""Block delivery when a deliverable cites unknown or unusable IDs, or states numbers its citations don't support."""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

from common import run_dir

LOOKS_LIKE_ID = re.compile(r"^[a-z]+\d*-\d+$")
ID = re.compile(r"^(?:[a-z]\d{2,}|calc)-\d{3}$")
# the [J] may follow the unit words ("2–3% a year [J]"): at most 2 digit-free words between
# the number starts after whitespace and is never a [citation]
JUDGMENT = re.compile(r"(?<!\S)([^\s\[]*\d\S*)(?:\s+[^\s\[\d]+){0,2}\s*\[J\]", re.I)
BRACKETS = re.compile(r"\[([^\]]+)\]")
NUM = re.compile(r"(?<![\w.])[$€]?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|million\b|billion\b|[KMBkmb]\b))?")
BANDS = re.compile(r"\b(?:almost no chance|very unlikely|unlikely|roughly even chance|likely|very likely|"
                   r"almost certain(?:ly)?)\s*\(\d+\s*[–-]\s*\d+%\)(?:,\s*~?\d+%)?", re.I)
STRIP = [re.compile(p, re.M) for p in (r"^#.*$", r"https?://\S+", r"\b\d{4}-\d{2}(?:-\d{2})?\b",
                                       r"\b(?:19|20)\d{2}\b", r"^\s*\d+[.)]\s", r"§\s?\d+(?:\.\d+)*",
                                       r"\bQ[1-4]\b", r"\b[A-Z]{1,3}\d{2,}\b")]
_EN = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_ES = r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)"
_DAY = r"(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?(?![\d,.]\d|\w)"
DATES = re.compile(rf"\b(?:{_EN}\.?\s+{_DAY}|{_ES}\s+{_DAY}|{_DAY}\s+(?:de\s+)?(?:{_EN}|{_ES})\b)", re.I)
SCALE = {"": 1.0, "k": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}


def numbers_in(text):
    return [m.group(0).strip().rstrip(",") for m in NUM.finditer(text or "")]


def to_float(tok):
    t = tok.lower().replace("$", "").replace("€", "").replace(",", "").replace("%", "").strip()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(k|m|b|million|billion)?$", t)
    if not m:
        return None, 0.0
    digits = m.group(1)
    mult = SCALE[m.group(2) or ""]
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    return float(digits) * mult, 0.5 * 10 ** (-decimals) * mult


def scales_for(tok):
    if "%" in tok:
        return (1, 100)
    if re.search(r"[$€]|\d\s?(?:million|billion|[KMBkmb])\b", tok):
        return (1, 1e3, 1e6, 1e9)
    return (1,)


def supports(tok, row):
    x, tol = to_float(tok)
    if x is None:
        return True
    cands = [v for src in (str(row.get("value") or ""), row.get("quote") or "")
             for v in (to_float(t)[0] for t in numbers_in(src)) if v is not None]
    return any(abs(x - c * s) <= tol + 1e-9 for c in cands for s in scales_for(tok))


def _line(text, i):
    """The line holding position i (a table row, not the whole table)."""
    return text[text.rfind("\n", 0, i) + 1:].split("\n", 1)[0].strip()[:120]


def load_ledger(run):
    p = run / "ledger.csv"
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def unusable(ledger, rid, seen=()):
    """Merge rejected the row, a verifier refuted it, or (calc rows) one of its inputs is unusable."""
    r = ledger.get(rid)
    if r is None or rid in seen:
        return False
    if r.get("quote_ok") == "False" or r.get("verification") in ("unsupported", "contradicted"):
        return True
    return any(unusable(ledger, i.strip(), (*seen, rid)) for i in (r.get("inputs") or "").split(",") if i.strip())


def units(text):
    """Blank-line paragraphs, except that each markdown table row (a line starting with |) is its own unit."""
    for para in re.split(r"\n\s*\n", text):
        lines = para.split("\n")
        yield from (l for l in lines if l.lstrip().startswith("|"))
        yield "\n".join(l for l in lines if not l.lstrip().startswith("|"))


def resolve(run, deliverable):
    run = run_dir(run)
    ledger = load_ledger(run)
    report = {"dangling": [], "unusable": [], "uncited": [], "mismatched": [], "judgments": []}
    for para in units(Path(deliverable).read_text(encoding="utf-8")):
        report["judgments"] += [{"number": m.group(1), "text": _line(para, m.start())} for m in JUDGMENT.finditer(para)]
        para = JUDGMENT.sub(" ", para)
        toks = [t.strip().lower() for b in BRACKETS.findall(para) for t in re.split(r"[,;]", b)]
        toks = [t for t in toks if LOOKS_LIKE_ID.match(t)]
        ids = [t for t in toks if ID.match(t)]
        report["dangling"] += [t for t in toks if t not in ledger or not ID.match(t)]
        report["unusable"] += [i for i in ids if unusable(ledger, i)]
        clean = DATES.sub(" ", BANDS.sub(" ", BRACKETS.sub(" ", para)))
        for pat in STRIP:
            clean = pat.sub(" ", clean)
        nums = numbers_in(clean)
        if nums and not ids:
            report["uncited"] += [{"number": n, "text": para.strip()[:120]} for n in nums]
            continue
        cited = [ledger[i] for i in ids if i in ledger]
        report["mismatched"] += [{"number": n, "ids": ids, "text": para.strip()[:120]}
                                 for n in nums if cited and not any(supports(n, r) for r in cited)]
    report["dangling"] = sorted(set(report["dangling"]))
    report["unusable"] = sorted(set(report["unusable"]))
    report["clean"] = not any(report[k] for k in ("dangling", "unusable", "uncited", "mismatched"))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("deliverable")
    a = ap.parse_args(argv)
    r = resolve(a.run, a.deliverable)
    print(json.dumps(r, indent=2, ensure_ascii=False))
    sys.exit(0 if r["clean"] else 1)


if __name__ == "__main__":
    main()
