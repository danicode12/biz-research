"""Block delivery when a deliverable cites unknown or unusable IDs, or states numbers its citations don't support."""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

from common import is_deliverable, own_specs, run_dir

LOOKS_LIKE_ID = re.compile(r"^[a-z]+\d*-\d+$")
ID = re.compile(r"^(?:[a-z]\d{2,}|calc)-\d{3,}$")  # 3+ digits: a Campaign model passes calc-1000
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


BAD_GROUPING = re.compile(r",(?!\d{3}(?!\d))")  # a comma that is no thousands separator (12,5)
DECIMAL_COMMA = re.compile(r"(?<![\d.,])\d+(?:\.\d{3})*,(?!\d{3}(?!\d))\d+")  # 12,5 · 1.234,5 · never US 1,234
SPACED = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)")  # 1 234 567 (space, no-break, narrow)


def stated_numbers(text):
    """The numbers a quote states: US style (1,234.5), decimal commas (12,5 · 1.234,5) and space-grouped thousands
    (1 234 567). A comma followed by other than 3 digits is a decimal comma, never a thousands one: "12,5%" is 12.5,
    never 125. merge.py (value in quote) and supports() (the delivery gate) both read quotes with this rule."""
    return ([c for t in numbers_in(text) if not BAD_GROUPING.search(t) for c in [to_float(t)[0]] if c is not None]
            + [float(t.replace(".", "").replace(",", ".")) for t in DECIMAL_COMMA.findall(text or "")]
            + [float(re.sub(r"\D", "", t)) for t in SPACED.findall(text or "")])


def to_float(tok, rounded=False):
    """(value, tolerance). rounded (the owner brief): a whole number's trailing zeros are rounding, by at most a tenth
    of the number: 900 stands for 850 to 950, 1,000 for 900 to 1,100, 10% for 9 to 11%. Decimals count as written."""
    t = tok.lower().replace("$", "").replace("€", "").replace(",", "").replace("%", "").strip()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(k|m|b|million|billion)?$", t)
    if not m:
        return None, 0.0
    digits = m.group(1)
    mult = SCALE[m.group(2) or ""]
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    zeros = len(digits) - len(digits.rstrip("0")) if rounded and not decimals and digits.strip("0") else 0
    tol = 0.5 * 10 ** (-decimals)
    if zeros:  # rounding to the trailing zeros' place, but never by more than a tenth of the number
        tol = max(tol, min(0.5 * 10 ** zeros, 0.1 * float(digits)))
    return float(digits) * mult, tol * mult


# A value and its quote (or a memo number and its row) may differ by a power of ten only when the row's unit or quote
# NAMES that scale; percent (x10^2) only when a % or "percent"/"por ciento" appears, or the unit is a share or fraction.
_SCALE_WORDS = {1e3: r"\bthousands?\b|\bmiles\b|\bmil\b(?!\s+millones)",
                1e6: r"\bmillions?\b|\bmillones\b|\bmill[oó]n\b",
                1e9: r"\bbillions?\b|\bbn\b|\bmil\s+millones\b|\bmillardos?\b"}
_SCALE_LETTER = {1e3: "K", 1e6: "MM?", 1e9: "B"}
# a unit is a short structured field, so a bare letter there ("USD K", "$M") names a scale
NAMED_SCALE = {s: re.compile(rf"(?i:{w})|(?<![A-Za-z])(?:{_SCALE_LETTER[s]})(?![A-Za-z\d-])") for s, w in _SCALE_WORDS.items()}
# in a quote, a bare letter counts only right after a digit ("$15K", "1.2M", "3 B"), never "Form 10-K" or "Class B"
QUOTE_SCALE = {s: re.compile(rf"(?i:{w})|\d\s?(?:{_SCALE_LETTER[s]})(?![A-Za-z\d])") for s, w in _SCALE_WORDS.items()}
PERCENT = re.compile(r"%|(?i:\bpercent(?:age)?\b|\bpor\s*ciento\b)")
FRACTION_UNIT = re.compile(r"(?i:\b(?:share|fraction|ratio|proportion)\b)")


def named_scales(unit, quote):
    """The powers of ten (10^3, 10^6, 10^9) a row's unit or quote names."""
    return {s for s in NAMED_SCALE if NAMED_SCALE[s].search(unit or "") or QUOTE_SCALE[s].search(quote or "")}


def names_percent(value, unit, quote):
    """A % or "percent"/"por ciento" in the value, its unit or its quote, or a share/fraction unit: x10^2 is allowed."""
    return bool(PERCENT.search(f"{value if value is not None else ''} {unit or ''} {quote or ''}")
                or FRACTION_UNIT.search(str(unit or "")))


def scales_for(tok):
    if "%" in tok:
        return (1, 100)
    if re.search(r"[$€]|\d\s?(?:million|billion|[KMBkmb])\b", tok):
        return (1, 1e3, 1e6, 1e9)
    return (1,)


def supports(tok, row, rounded=False):
    x, tol = to_float(tok, rounded)
    if x is None:
        return True
    if row.get("state") in ("not_found", "blocked", "error"):  # a lookup that found nothing backs no number
        return False
    cands = [v for v in (to_float(t)[0] for t in numbers_in(str(row.get("value") or ""))) if v is not None]
    cands += stated_numbers(row.get("quote") or "")
    named = named_scales(row.get("unit"), row.get("quote"))  # x100 comes only with a % in the memo number itself
    return any(abs(x - c * s) <= tol + 1e-9 for c in cands for s in scales_for(tok) if s in (1, 100) or s in named)


def _line(text, i):
    """The line holding position i (a table row, not the whole table)."""
    return text[text.rfind("\n", 0, i) + 1:].split("\n", 1)[0].strip()[:120]


def load_ledger(run):
    p = run / "ledger.csv"
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def _flagged(r):
    return r.get("quote_ok") == "False" or r.get("verification") in ("unsupported", "contradicted")


def _inputs_unusable(ledger, rid, r, memo):
    memo[rid] = True  # in progress: reaching this row again is a cycle
    return any(_as_input(ledger, i.strip(), memo) for i in (r.get("inputs") or "").split(",") if i.strip())


def _as_input(ledger, rid, memo):
    """rid's verdict as a calc input, cached in memo. Path-independent: a row on a cycle is unusable however it is reached."""
    if rid not in memo:
        r = ledger.get(rid)
        memo[rid] = (False if r is None else _flagged(r) or r.get("state") in ("not_found", "blocked", "error")
                     or _inputs_unusable(ledger, rid, r, memo))
    return memo[rid]


def unusable(ledger, rid, seen=(), memo=None):
    """Merge rejected the row, a verifier refuted it, or (calc rows) one of its inputs is unusable: an input that found
    nothing (not_found, blocked, error), or any cycle among its inputs. A missing row is not unusable. Linear in the
    rows reachable: each row's input-level verdict is cached in memo (a dict; pass one across a loop over a ledger,
    it is only valid for that unchanged ledger). seen: rows already on the path, treated as in progress (a cycle)."""
    memo = {} if memo is None else memo
    if seen:  # called as an input, below the rows in seen
        return _as_input(ledger, rid, {**memo, **dict.fromkeys(seen, True)})
    r = ledger.get(rid)
    if r is None:
        return False
    if _flagged(r):
        return True
    had = memo.get(rid)
    res = _inputs_unusable(ledger, rid, r, memo)
    if had is None:
        del memo[rid]
    else:
        memo[rid] = had
    return res


def units(text):
    """Blank-line paragraphs, except that each markdown table row (a line starting with |) is its own unit."""
    for para in re.split(r"\n\s*\n", text):
        lines = para.split("\n")
        yield from (l for l in lines if l.lstrip().startswith("|"))
        yield "\n".join(l for l in lines if not l.lstrip().startswith("|"))


RUN_STAT = re.compile(r"^run:[a-z0-9_]+$")
FOOT_DEF = re.compile(r"^\[\^([^\]\s]+)\]:[ \t]*(.*)$", re.M)
FOOT_REF = re.compile(r"\[\^([^\]\s]+)\]")
_NUM_WORDS = ("one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
              "seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|"
              "millions?|billions?|dozens?|tens")
# "and" joins words only after hundred or thousand ("two hundred and fifty"), never list items ("findings six and eight")
WORD_NUMBER = re.compile(rf"(?i)\b(?:(?:about|around|roughly|nearly|almost|approximately|some)\s+)?(?:{_NUM_WORDS})"
                         rf"(?:(?:(?:(?<=hundred)|(?<=thousand))\s+and\s+|[\s-]+)(?:{_NUM_WORDS}))*\b")
PROSE_WORDS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "tens"}


UNIT_LABEL = re.compile(r"(?i)(?:\b(?:usd|us\$)|\$)\s*(?:thousands?|millions?|billions?)\b"
                        r"|\(\s*(?:thousands?|millions?|billions?)\s*\)"
                        r"|\bin\s+(?:thousands?|millions?|billions?)\s+of\s+(?:dollars|usd)\b")


def word_numbers(text):
    """Quantities written in words ("about eight", "roughly twelve hundred", "a dozen", "hundreds", "twenty-five"). A
    paragraph that states one needs a citation, and in a cited paragraph it must be written in digits to be checked.
    A bare one to ten is prose ("two methods", "one lever"); "tens of thousands" reports "thousands"."""
    text = UNIT_LABEL.sub(" ", text or "")  # "(USD thousands)", "in thousands of dollars": a unit, not a quantity
    text = NUM.sub(" ", re.sub(r"\d[\d,.]*\s*(?:hundred|thousand|million|billion)s?\b", " ", text, flags=re.I))
    return [m.group(0) for m in WORD_NUMBER.finditer(text) if m.group(0).lower() not in PROSE_WORDS]


def expand_footnotes(text):
    """(text, dangling). Markdown footnotes as citations (the owner brief): each [^n] marker becomes the bracketed
    IDs of its definition line ([^n]: ... [c01-003, calc-012]). Each definition line becomes a paragraph of its own,
    so a number on it is checked too. A marker with no definition is dangling ("^n")."""
    defs = {m.group(1): ", ".join(BRACKETS.findall(m.group(2))) for m in FOOT_DEF.finditer(text)}
    body = FOOT_DEF.sub(lambda m: f"\n\n{m.group(2)}\n\n", text)
    missing = sorted({f"^{m.group(1)}" for m in FOOT_REF.finditer(body) if m.group(1) not in defs})
    return FOOT_REF.sub(lambda m: f" [{defs[m.group(1)]}]" if defs.get(m.group(1)) else " ", body), missing


def owner_facts(run):
    """BRIEF.md's "Owner facts" entry (its line and the lines indented under it): the only text a [brief] citation
    may rest on. The rest of BRIEF.md is the owner's question and beliefs, never evidence."""
    try:
        lines = (run / "BRIEF.md").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    out, inside = [], False
    for line in lines:
        if line.startswith("- **"):
            inside = line.startswith("- **Owner facts")
        if inside:
            out.append(line)
    return "\n".join(out)


def stats_snapshot(run, jid):
    """RUN/verification/stats-at-write-<jid>.json: the run statistics as a write job found them (jobs.new_job writes
    it when the job is created, and status.mark_launch again when the writer launches)."""
    return run_dir(run) / "verification" / f"stats-at-write-{jid}.json"


def snapshot_stats(run, jid):
    path = stats_snapshot(run, jid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(live_stats(run_dir(run)), indent=2), encoding="utf-8")


def run_stats(run):
    """The run statistics a deliverable may cite as [run:<key>]: the snapshot of this run's latest write job, when it
    has one, else the live ones (live_stats). A verify wave after the draft (engine.md §4.3) moves the live
    verified_* counts; the memo cites the numbers its writer saw."""
    writes = [j for j, s in own_specs(run, strict=False).items() if isinstance(s, dict) and s.get("type") == "write"]
    if writes:
        try:
            snap = json.loads(stats_snapshot(run, max(writes, key=lambda j: int(j[1:]))).read_text(encoding="utf-8"))
            if isinstance(snap, dict):
                return snap
        except (OSError, ValueError):
            pass
    return live_stats(run)


def live_stats(run):
    """The run statistics now, from merge-summary.json, citecheck.json and coverage.json. Counts are whole numbers; a
    *_share is a fraction, cited as a % (0.107 is 11%). Item counts cover evidence items only: deliverable items (K01,
    K02, [D]) are the grader's, never met by evidence."""
    def load(p):
        try:
            o = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return o if isinstance(o, dict) else {}
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    ms, cc = load(run / "verification" / "merge-summary.json"), load(run / "verification" / "citecheck.json")
    out = {k: ms[k] for k in ("rows", "found", "quote_ok", "rejects", "searches") if num(ms.get(k))}
    try:
        cov = json.loads((run / "coverage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cov = None
    if isinstance(cov, list):
        ev = [c for c in cov if isinstance(c, dict) and not is_deliverable(c)]
        out.update(evidence_items_met=sum(bool(c.get("met")) for c in ev), evidence_items_total=len(ev))
    out.update({f"verified_{k}": v for k, v in (ms.get("verification") or {}).items() if isinstance(k, str) and num(v)})
    mix = ms.get("source_mix") if isinstance(ms.get("source_mix"), dict) else {}
    rel = {g: n for g, n in (mix.get("by_reliability") or {}).items() if isinstance(g, str) and num(n)}
    total = sum(rel.values())
    for g, n in rel.items():
        if len(g) == 1 and g in "ABCDEF":
            out[f"reliability_{g.lower()}"] = n
            if total:
                out[f"reliability_{g.lower()}_share"] = n / total
    if num(mix.get("top_origin_share")):
        out["top_origin_share"] = mix["top_origin_share"]
    if num(cc.get("urls")):
        out["citecheck_urls"] = cc["urls"]
    for k, name in (("unknown", "citecheck_unknown"), ("dead_without_archive", "citecheck_dead"),
                    ("unfetched", "citecheck_unfetched")):
        if isinstance(cc.get(k), list):
            out[name] = len(cc[k])
    return out


def _stat_row(key, value):
    """A run statistic as a row supports() can match: a *_share is a fraction, cited as a %."""
    return {"value": str(value), "quote": "", "unit": "share" if key.endswith("_share") else ""}


def unused_checks(run, ledger, cited):
    """Red-team check jobs (key "redteam:...") of this run (never a deep carry's prior ones) that found usable rows, none
    of which the deliverable cites: the check tested the conclusion, so the memo must use it or say why not, citing a row."""
    out, memo = [], {}
    for j, spec in own_specs(run, strict=False).items():  # a deep carry's prior checks are the source run's
        if not str(spec.get("key") or "").startswith("redteam:"):
            continue
        rows = [i for i, r in ledger.items() if i.startswith(f"{j}-") and r.get("state") == "found"
                and not unusable(ledger, i, memo=memo)]
        if rows and not set(rows) & cited:
            out.append({"job": j, "question": str(spec.get("question") or "")[:120], "usable_rows": len(rows)})
    return out


def resolve(run, deliverable, checks=True, brief=False):
    """checks: also require each red-team check with usable rows to be cited (the memo; never the owner brief).
    brief: the owner brief: a number may be rounded (900 stands for 850 to 950), checks is off, and every row it
    cites must be one the memo beside it (deliverables/memo.md) cites."""
    run = run_dir(run)
    ledger = load_ledger(run)
    stats = run_stats(run)
    owner = owner_facts(run)  # [brief] rests only on the owner's own facts, never on their question or beliefs
    report = {"dangling": [], "unusable": [], "uncited": [], "mismatched": [], "judgments": [], "unused_checks": [],
              "not_in_memo": []}
    text, missing = expand_footnotes(Path(deliverable).read_text(encoding="utf-8"))
    report["dangling"] += missing
    cited_ids, memo = set(), {}
    for para in units(text):
        report["judgments"] += [{"number": m.group(1), "text": _line(para, m.start())} for m in JUDGMENT.finditer(para)]
        para = JUDGMENT.sub(" ", para)
        toks = [t.strip().lower() for b in BRACKETS.findall(para) for t in re.split(r"[,;]", b)]
        keys = [t[4:] for t in toks if RUN_STAT.match(t)]
        said = "brief" in toks  # a fact the owner stated in the interview: its number must be in BRIEF.md's Owner facts
        toks = [t for t in toks if LOOKS_LIKE_ID.match(t)]
        ids = [t for t in toks if ID.match(t)]
        cited_ids.update(ids)
        report["dangling"] += [t for t in toks if t not in ledger or not ID.match(t)]
        report["dangling"] += [f"run:{k}" for k in keys if k not in stats] + (["brief"] if said and not owner else [])
        report["unusable"] += [i for i in ids if unusable(ledger, i, memo=memo)]
        clean = DATES.sub(" ", BANDS.sub(" ", BRACKETS.sub(" ", para)))
        for pat in STRIP:
            clean = pat.sub(" ", clean)
        nums, words = numbers_in(clean), word_numbers(clean)
        refs = ids + [f"run:{k}" for k in keys] + (["brief"] if said else [])
        if not refs:
            report["uncited"] += [{"number": n, "text": para.strip()[:120]} for n in nums + words]
            continue
        cited = ([ledger[i] for i in ids if i in ledger] + [_stat_row(k, stats[k]) for k in keys if k in stats]
                 + ([{"value": "", "quote": owner}] if said and owner else []))
        report["mismatched"] += [{"number": n, "ids": refs, "text": para.strip()[:120]}
                                 for n in nums if cited and not any(supports(n, r, brief) for r in cited)]
        # a quantity in words cannot be matched to its row: write it in digits
        report["mismatched"] += [{"number": w, "ids": refs, "text": para.strip()[:120],
                                  "note": "in words: write it in digits so the gate can check it"} for w in words]
    report["dangling"] = sorted(set(report["dangling"]))
    report["unusable"] = sorted(set(report["unusable"]))
    if checks and not brief:
        report["unused_checks"] = unused_checks(run, ledger, cited_ids)
    if brief:  # the brief may cite only rows the memo cites (deliverables/memo.md beside it)
        memo = Path(deliverable).with_name("memo.md")
        mtext = expand_footnotes(memo.read_text(encoding="utf-8"))[0] if memo.exists() else ""
        in_memo = {t.strip().lower() for b in BRACKETS.findall(mtext) for t in re.split(r"[,;]", b)}
        report["not_in_memo"] = sorted(i for i in cited_ids if i not in in_memo)
    report["clean"] = not any(report[k] for k in ("dangling", "unusable", "uncited", "mismatched", "unused_checks",
                                                  "not_in_memo"))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("deliverable", nargs="?")
    ap.add_argument("--no-checks", action="store_true", help="skip the red-team check rule (the owner brief)")
    ap.add_argument("--brief", action="store_true",
                    help="the owner brief: footnote citations, rounded numbers allowed, no red-team check rule")
    ap.add_argument("--stats", action="store_true", help="print the run statistics a deliverable may cite as [run:<key>]")
    a = ap.parse_args(argv)
    if a.stats:
        print(json.dumps(run_stats(run_dir(a.run)), indent=2))
        return
    if not a.deliverable:
        ap.error("give a deliverable, or --stats")
    r = resolve(a.run, a.deliverable, not (a.no_checks or a.brief), a.brief)
    print(json.dumps(r, indent=2, ensure_ascii=False))
    sys.exit(0 if r["clean"] else 1)


if __name__ == "__main__":
    main()
