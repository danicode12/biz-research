"""Compute derived numbers in code and record them as INFERENCE rows (calc-NNN) that cite their inputs."""
import argparse
import ast
import json
import operator

from common import read_jsonl, run_dir
from ledger_add import add
from resolve import load_ledger, unusable

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.Pow: operator.pow, ast.USub: operator.neg}


def safe_eval(expr, names):
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id in names:
            return names[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        raise ValueError(f"unsupported expression element: {ast.dump(n)[:80]}")
    return ev(ast.parse(expr, mode="eval"))


def row_value(run, rid):
    for r in read_jsonl(run / "evidence" / f"{rid.rsplit('-', 1)[0]}.jsonl"):
        if r["id"] == rid:
            return float(str(r["value"]).replace(",", ""))
    raise KeyError(f"{rid} not found")


def calc(run, inputs, expr, claim, unit=None):
    run = run_dir(run)
    ledger = load_ledger(run)
    bad = [i for i in inputs if unusable(ledger, i)]
    if bad:
        raise ValueError(f"inputs {bad} are unusable (rejected by merge or refuted by a verifier)")
    names = {chr(ord("a") + i): row_value(run, rid) for i, rid in enumerate(inputs)}
    value = safe_eval(expr, names)
    method = f"{expr} with " + ", ".join(f"{k}={v}" for k, v in names.items())
    rid = add(run, "calc", {"claim": claim, "type": "INFERENCE", "state": "found", "value": round(value, 6),
                            "unit": unit, "inputs": list(inputs), "method": method})
    return rid, value


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("--inputs", required=True, help="comma-separated evidence IDs, bound to a, b, c... in order")
    ap.add_argument("--expr", required=True)
    ap.add_argument("--claim", required=True)
    ap.add_argument("--unit")
    a = ap.parse_args(argv)
    rid, value = calc(a.run, a.inputs.split(","), a.expr, a.claim, a.unit)
    print(json.dumps({"id": rid, "value": value}))


if __name__ == "__main__":
    main()
