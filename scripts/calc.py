"""Compute derived numbers in code and record them as INFERENCE rows (calc-NNN) that cite their inputs."""
import argparse
import ast
import json
import math
import operator
import statistics
import sys
from collections import Counter

from common import read_jsonl, run_dir
from ledger_add import add
from resolve import load_ledger, unusable

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.Pow: operator.pow, ast.USub: operator.neg}


def safe_eval(expr, names):
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)  # a float power overflows at once; an int one (9**9**9) runs for minutes
        if isinstance(n, ast.Name) and n.id in names:
            return names[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        raise ValueError(f"unsupported expression element: {ast.dump(n)[:80]}")
    return ev(ast.parse(expr, mode="eval"))


def unit_clash(expr, units):
    """The first + or - between inputs in different units, as 'a (%) + b (usd)', or ''. A side's unit is its input's
    (a sum's, its terms'); a product, quotient, power or constant has none, so a rate times a count never clashes."""
    found = []

    def u(n):
        if isinstance(n, ast.Expression):
            return u(n.body)
        if isinstance(n, ast.Name):
            return units.get(n.id) or None
        if isinstance(n, ast.UnaryOp):
            return u(n.operand)
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)):
            left, right = u(n.left), u(n.right)
            if left and right and left != right and not found:
                op = "+" if isinstance(n.op, ast.Add) else "-"
                found.append(f"{ast.unparse(n.left)} ({left}) {op} {ast.unparse(n.right)} ({right})")
            return left or right
        if isinstance(n, ast.BinOp):  # a clash inside a product still counts
            u(n.left)
            u(n.right)
        return None

    u(ast.parse(expr, mode="eval"))
    return found[0] if found else ""


def row_value(run, rid):
    for r in read_jsonl(run / "evidence" / f"{rid.rsplit('-', 1)[0]}.jsonl"):
        if isinstance(r, dict) and r.get("id") == rid:
            if r.get("state") in ("not_found", "blocked", "error"):
                raise ValueError(f"{rid} is {r.get('state')!r}: only found evidence carries a number")
            try:
                x = float(str(r.get("value")).replace(",", ""))
            except ValueError:
                x = None
            if x is None or not math.isfinite(x):
                raise ValueError(f"{rid} has value {r.get('value')!r}, not a plain finite number")
            return x
    raise KeyError(f"{rid} not found")


AGG = {"median": statistics.median, "mean": statistics.fmean, "min": min, "max": max,
       # an ensemble of 5+ estimates drops its lowest and highest
       "trimmed_mean": lambda xs: statistics.fmean(sorted(xs)[1:-1] if len(xs) >= 5 else xs),
       "count": len}  # the number of input rows (a tally: how many independent reporters), whatever their values


def input_name(i):
    """The name an expression gives input i (0-based): a, b, ... z for the first 26, then x27, x28, ... (its position)."""
    return chr(ord("a") + i) if i < 26 else f"x{i + 1}"


def _record(run, inputs, value, method, claim, unit):
    return add(run, "calc", {"claim": claim, "type": "INFERENCE", "state": "found", "value": round(value, 6),
                             "unit": unit, "inputs": list(inputs), "method": method})


def _usable(run, inputs):
    led, memo = load_ledger(run), {}
    bad = [i for i in inputs if unusable(led, i, memo=memo)]
    if bad:
        raise ValueError(f"inputs {bad} are unusable (rejected by merge or refuted by a verifier)")


def calc(run, inputs, expr, claim, unit=None, mixed_units=None):
    """mixed_units: why a + or - across units is right (recorded in the method); without it such an expression is refused."""
    run = run_dir(run)
    _usable(run, inputs)
    names = {input_name(i): row_value(run, rid) for i, rid in enumerate(inputs)}
    clash = unit_clash(expr, {input_name(i): unit_key(_unit(run, rid)) for i, rid in enumerate(inputs)})
    if clash and not mixed_units:
        raise ValueError(f"units differ: {clash}. Convert one side first (its own calc row, e.g. times a rate), or, "
                         "if they truly add, run again with --mixed-units '<why>'")
    value = safe_eval(expr, names)
    method = f"{expr} with " + ", ".join(f"{k}={v}" for k, v in names.items())
    if clash:
        method += f"; mixed units ({clash}) allowed: {mixed_units}"
    return _record(run, inputs, value, method, claim, unit), value


def _row(run, rid):
    """The row with id rid from its job's shard, or {}."""
    return next((r for r in read_jsonl(run / "evidence" / f"{rid.rsplit('-', 1)[0]}.jsonl")
                 if isinstance(r, dict) and r.get("id") == rid), {})


def _unit(run, rid):
    return str(_row(run, rid).get("unit") or "").strip().lower()


def unit_key(u):
    """A unit for comparison: lowercase, one space between words, a trailing plural s dropped ("USD  millions" and
    "usd million" are one unit; "usd thousand" is another). Only for comparing: rows keep the unit as written."""
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
                    for w in str(u or "").lower().split())


def base_rows(run, rid, seen=()):
    """The evidence rows (not INFERENCE) a row rests on, walked through calc and estimate rows' inputs."""
    r = _row(run, rid)
    if not r or rid in seen:
        return set()
    if r.get("type") != "INFERENCE":
        return {rid}
    ins = r.get("inputs") if isinstance(r.get("inputs"), list) else []
    return set().union(*(base_rows(run, i, (*seen, rid)) for i in ins if isinstance(i, str)))


def _source(run, rid):
    """What a base row is a copy of: its origin, else its URL, else its ID. Two framings that each captured the same
    census table rest on one source, though their rows differ (invariant 8: count origins, not rows)."""
    r = _row(run, rid)
    return str(r.get("origin") or r.get("url") or rid).strip()


def shared_base(run, inputs):
    """The sources (origin, else URL, else row) more than one input rests on, as 'Census CBP (4 of 5)', most shared
    first, or 'none'. An ensemble is independent only when this says none: one census table under four framings is
    one view, not four."""
    n = Counter(s for rid in inputs for s in {_source(run, b) for b in base_rows(run, rid)})
    shared = sorted((s for s, k in n.items() if k > 1), key=lambda s: (-n[s], s))
    return ", ".join(f"{s} ({n[s]} of {len(inputs)})" for s in shared) or "none"


def count(run, inputs, claim, unit=None):
    """--agg count: the number of input rows (at least 1, each named once, each a found, usable row), whatever their
    values or units. Its method names the rows and the sources they share, as an ensemble's does."""
    if not inputs or len(set(inputs)) < len(inputs):
        raise ValueError("a count needs at least 1 input, each named once")
    for rid in inputs:
        r = _row(run, rid)
        if not r:
            raise KeyError(f"{rid} not found")
        if r.get("state") in ("not_found", "blocked", "error"):
            raise ValueError(f"{rid} is {r.get('state')!r}: only found rows are counted")
    _usable(run, inputs)
    method = f"count of {len(inputs)} rows: {', '.join(inputs)}; shared sources: {shared_base(run, inputs)}"
    return _record(run, inputs, len(inputs), method, claim, unit or "rows"), len(inputs)


def aggregate(run, inputs, how, claim, unit=None):
    """Combine an ensemble of estimates (or any like quantities) in code: median, mean, trimmed_mean, min, max.
    The inputs are at least 2 distinct rows in one unit. count tallies its input rows instead (count)."""
    run = run_dir(run)
    if how == "count":
        return count(run, inputs, claim, unit)
    if len(inputs) < 2 or len(set(inputs)) < len(inputs):
        raise ValueError("an aggregate needs at least 2 inputs, each named once")
    written = [_unit(run, rid) for rid in inputs]
    if len({unit_key(u) for u in written}) > 1:
        raise ValueError(f"the inputs are in different units {sorted(set(written))}: convert them with --expr first")
    _usable(run, inputs)
    vals = [row_value(run, rid) for rid in inputs]
    value = AGG[how](vals)
    method = (f"{how} of {len(vals)}: " + ", ".join(f"{i}={v}" for i, v in zip(inputs, vals))
              + f"; shared sources: {shared_base(run, inputs)}")
    return _record(run, inputs, value, method, claim, unit or written[0] or None), value


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("--inputs", required=True,
                    help="comma-separated evidence IDs, bound to a, b, c... z in order, then x27, x28...")
    how = ap.add_mutually_exclusive_group(required=True)
    how.add_argument("--expr", help="arithmetic over a, b, c... z, x27... (the inputs in order)")
    how.add_argument("--agg", choices=sorted(AGG), help="combine the inputs, e.g. the median of an estimate ensemble; "
                     "count: the number of input rows")
    ap.add_argument("--claim", required=True)
    ap.add_argument("--unit")
    ap.add_argument("--mixed-units", metavar="WHY",
                    help="allow + or - across units (e.g. index points added to a level on purpose); the method records why")
    a = ap.parse_args(argv)
    ids = [i.strip() for i in a.inputs.split(",") if i.strip()]
    try:
        rid, value = (calc(a.run, ids, a.expr, a.claim, a.unit, a.mixed_units) if a.expr
                      else aggregate(a.run, ids, a.agg, a.claim, a.unit))
    except (ValueError, KeyError, ZeroDivisionError, OverflowError) as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
    print(json.dumps({"id": rid, "value": value}))


if __name__ == "__main__":
    main()
