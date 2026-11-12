"""Build the xlsx model from analysis/model.json in a FAST layout (Inputs, Workings, Outputs, Checks, Sources),
recalculate it with LibreOffice, check it, and record each output as a calc row the memo cites.
Run it with the skill venv's python: <skill>/.venv/bin/python <skill>/scripts/model.py RUN RUN/analysis/model.json"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from calc import row_value
from common import read_jsonl, run_dir
from ledger_add import add
from merge import merge
from resolve import load_ledger, unusable

NAME = re.compile(r"[a-z_][a-z0-9_]{0,40}")
CELLISH = re.compile(r"[a-z]{1,3}\d+|r\d*c?\d*|c\d*")  # names Excel reads as cells: ab12, and R1C1 forms r, c, rc, r1c1
# Formulas are an allow-list: names, FUNCS calls, the numbers 0 and 1, + - * / ^, comparisons, (), commas, spaces.
# So no strings, %, $, !, :, cell, sheet or range references, and no other number (1e+1 and 01 included).
NOT_FORMULA = re.compile(r"[^A-Za-z0-9_ +\-*/^<>=(),]")
WORD = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|(\.?[0-9][A-Za-z0-9_.]*)")  # a name or function, else a number
FUNCS = {"SUM", "MIN", "MAX", "AVERAGE", "MEDIAN", "IF", "AND", "OR", "NOT", "ROUND", "ABS", "PRODUCT", "POWER", "SQRT",
         "LN", "EXP", "IFERROR"}  # no WEBSERVICE (a network call on recalc) and no INDIRECT (it bypasses names)
SHEETS = {"Inputs": ["Name", "Label", "Value", "Unit", "Evidence ID", "Judgment"],
          "Workings": ["Name", "Label", "Value", "Unit", "Formula"],
          "Outputs": ["Name", "Label", "Value", "Unit", "Formula"],
          "Checks": ["Label", "OK", "Formula"],
          "Sources": ["Evidence ID", "Publisher", "URL", "Quote"]}
FORMULA_CELLS = {("Workings", 3), ("Outputs", 3), ("Checks", 2)}  # (sheet, column) of the builder's vetted formulas
SECTIONS = ("inputs", "workings", "outputs", "checks", "tests")


def finite(v):
    """A real number: no bool, and abs() <= max float also refuses NaN, inf and ints too big for a float."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= sys.float_info.max


def check_spec(run, spec):
    """Problems with a model spec (agent-written, so every field is checked); an empty list means it can be built."""
    if not isinstance(spec, dict):
        return ["model.json must be a JSON object"]
    p = [f"{s} must be a list of objects" for s in SECTIONS
         if not isinstance(spec.get(s) or [], list) or not all(isinstance(e, dict) for e in spec.get(s) or [])]
    if p:
        return p
    names = {}
    for sec in ("inputs", "workings", "outputs"):
        for e in spec.get(sec) or []:
            n = e.get("name", "")
            if not isinstance(n, str) or not NAME.fullmatch(n) or CELLISH.fullmatch(n) or n in ("true", "false"):
                p.append(f"{sec}: bad name {n!r} (lowercase letters, digits, _; not a cell address like ab12, "
                         "not true or false)")
            elif n in names:
                p.append(f"duplicate name {n}")
            else:
                names[n] = sec
    if not spec.get("outputs"):
        p.append("a model needs at least one output")
    ledger, memo = load_ledger(run), {}
    for e in spec.get("inputs") or []:
        n, rid, v = e.get("name"), e.get("id"), e.get("value")
        if not finite(v):
            p.append(f"input {n}: value must be a finite number")
        elif rid:
            if not isinstance(rid, str):
                p.append(f"input {n}: id must be a string")
            elif rid not in ledger:
                p.append(f"input {n}: {rid} is not in ledger.csv")
            elif unusable(ledger, rid, memo=memo):
                p.append(f"input {n}: {rid} is unusable (rejected by merge or refuted by a verifier)")
            else:
                try:
                    want = row_value(run, rid)
                    if not abs(want - v) <= 1e-9 * max(1.0, abs(v)):  # "not <=" so a NaN row fails too
                        p.append(f"input {n}: value {v} is not {rid}'s value {want}")
                except (KeyError, ValueError) as ex:
                    p.append(f"input {n}: {ex}")
        elif not str(e.get("judgment") or "").strip():
            p.append(f"input {n}: needs an evidence id, or a judgment reason")
    for sec in ("workings", "outputs", "checks"):
        for e in spec.get(sec) or []:
            f, who = e.get("formula"), e.get("name") or e.get("label")
            if not (isinstance(f, str) and f.startswith("=")):
                p.append(f"{sec} {who}: formula must start with =")
                continue
            body = f[1:]
            bad = sorted(set(NOT_FORMULA.findall(body)))
            if bad:
                p.append(f"{sec} {who}: characters {bad} are not allowed (only names, functions, 0, 1, + - * / ^, "
                         "comparisons, parentheses, commas and spaces)")
            words = [(m[0], bool(m[2]), body[m.end():].lstrip(" ").startswith("(")) for m in WORD.finditer(body)]
            lits = [w for w, num, _ in words if num and w not in ("0", "1")]
            if lits:
                p.append(f"{sec} {who}: numbers {lits} in a formula; make them inputs (FAST: constants live on Inputs)")
            funcs = sorted({w for w, num, call in words if call and not num} - FUNCS)
            if funcs:
                p.append(f"{sec} {who}: functions {funcs} are not allowed")
            unknown = sorted({w for w, num, call in words if not num and not call and w not in names})
            if unknown:
                p.append(f"{sec} {who}: unknown names {unknown}")
    for t in spec.get("tests") or []:
        n = t.get("name")
        if not isinstance(n, str) or n not in names:
            p.append(f"test {n}: not a model name")
        if not finite(t.get("expect")) or not finite(t.get("tol", 1e-6)):
            p.append(f"test {n}: expect and tol must be finite numbers")
    return p


def deps(spec, name):
    """(evidence IDs, judgment inputs) behind a name, following workings."""
    by = {e["name"]: e for sec in ("inputs", "workings", "outputs") for e in spec.get(sec) or []}
    seen, ids, judged, stack = set(), set(), [], [name]
    while stack:
        n = stack.pop()
        if n in seen or n not in by:
            continue
        seen.add(n)
        e = by[n]
        if "formula" in e:
            stack += [w for w, _ in WORD.findall(e["formula"]) if w]
        elif e.get("id"):
            ids.add(e["id"])
        else:
            judged.append(f"{n}={e.get('value')}")
    return sorted(ids), sorted(judged)


def module_problems(path):
    """A pillar module's names start with its file stem and an underscore (p2.json: p2_...), so modules written by
    different synthesizers never collide; core.json (the integrator's wiring) may use any name."""
    path = Path(path)
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"{path.name}: not readable JSON ({e})"]
    if not isinstance(m, dict):
        return [f"{path.name}: must be a JSON object"]
    if path.stem == "core":
        return []
    bad = [f"{path.name}: {sec} must be a list" for sec in ("inputs", "workings", "outputs")
           if m.get(sec) is not None and not isinstance(m[sec], list)]
    return bad + [f"{path.name}: {sec} name {e.get('name')!r} must start with {path.stem}_"
                  for sec in ("inputs", "workings", "outputs") if isinstance(m.get(sec), list) for e in m[sec]
                  if isinstance(e, dict) and not str(e.get("name") or "").startswith(f"{path.stem}_")]


def load_modules(folder):
    """One model spec from every *.json module in folder (core.json and one per pillar), in file-name order.
    check_spec still runs on the merged spec (duplicate names, formulas, evidence values)."""
    folder = Path(folder)
    files = sorted(folder.glob("*.json"))
    if not files:
        return {s: [] for s in SECTIONS}, [f"no module files in {folder}"]
    spec, problems = {s: [] for s in SECTIONS}, []
    for f in files:
        problems += module_problems(f)
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sec in SECTIONS:
            items = m.get(sec) or [] if isinstance(m, dict) else []
            if isinstance(items, list):
                spec[sec] += items
            else:
                problems.append(f"{f.name}: {sec} must be a list")
    return spec, problems


def build(run, spec_path=None, out="deliverables/model.xlsx", modules=None):
    run = run_dir(run)
    if modules:
        merged, problems = load_modules(modules)
        if problems:
            return {"ok": False, "problems": problems}
        spec_path = run / "analysis" / "model.json"  # the merged spec, kept for traceability
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        spec_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    merge(run)  # calc rows made since the last merge (the ensemble's, the analyst's own) are in ledger.csv only after it
    path = (run / out).resolve()
    problems = check_spec(run, spec)
    if not path.is_relative_to(run.resolve()):
        problems.append(f"out {out}: must be inside the run folder {run}")
    if problems:
        return {"ok": False, "problems": problems}
    from openpyxl import Workbook, load_workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.workbook.defined_name import DefinedName
    from recalc import recalc
    ledger = load_ledger(run)
    wb = Workbook()
    wb.remove(wb.active)

    def put(ws, cells):  # web text can hold control characters (a form feed in a PDF quote) that xlsx cannot store
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in cells])

    for title, cols in SHEETS.items():
        ws = wb.create_sheet(title)
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
    cells = {}
    for e in spec.get("inputs") or []:
        ws = wb["Inputs"]
        put(ws, [e["name"], e.get("label", ""), e["value"], e.get("unit", ""), e.get("id", ""), e.get("judgment", "")])
        cells[e["name"]] = f"Inputs!$C${ws.max_row}"
        if e.get("id"):
            r = ledger[e["id"]]
            put(wb["Sources"], [e["id"], r.get("publisher", ""), r.get("url", ""), r.get("quote", "")])
    for sec, title in (("workings", "Workings"), ("outputs", "Outputs")):
        for e in spec.get(sec) or []:
            ws = wb[title]
            put(ws, [e["name"], e.get("label", ""), e["formula"], e.get("unit", ""), e["formula"][1:]])
            cells[e["name"]] = f"{title}!$C${ws.max_row}"
    for e in spec.get("checks") or []:
        put(wb["Checks"], [e.get("label", ""), e["formula"], e["formula"][1:]])
    for n, ref in cells.items():
        wb.defined_names[n] = DefinedName(n, attr_text=ref)
    for ws in wb.worksheets:
        for c in (c for row in ws.iter_rows() for c in row):
            if isinstance(c.value, str) and (ws.title, c.column) not in FORMULA_CELLS:
                c.data_type = "s"  # spec and web text (a quote "=WEBSERVICE(...)") stays text, never a live formula
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    res = recalc(path)
    vals = load_workbook(path, data_only=True)
    value = {n: vals[ref.split("!")[0]][ref.split("!")[1].replace("$", "")].value for n, ref in cells.items()}
    failed = [f"check {wb['Checks'].cell(i, 1).value!r} is not TRUE" for i in range(2, wb["Checks"].max_row + 1)
              if vals["Checks"].cell(i, 2).value is not True]
    for t in spec.get("tests") or []:
        got, want = value.get(t["name"]), t["expect"]
        if not isinstance(got, (int, float)) or not abs(got - want) <= t.get("tol", 1e-6) * max(1.0, abs(want)):
            failed.append(f"spot test {t['name']}: got {got}, expected {want}")
    if res["errors"] or failed:
        return {"ok": False, "xlsx": out, "errors": res["errors"], "failed": failed}
    known = read_jsonl(run / "evidence" / "calc.jsonl")
    outputs, problems = {}, []
    for e in spec["outputs"]:
        v, (ids, judged) = value[e["name"]], deps(spec, e["name"])
        if not isinstance(v, (int, float)):
            problems.append(f"output {e['name']} is not a number: {v!r}")
            continue
        if not ids:
            problems.append(f"output {e['name']} rests only on judgment inputs: cite it with [J], not a calc row")
            continue
        method = f"model.xlsx {cells[e['name']].replace('$', '')}: {e['formula']}"
        if judged:
            method += f"; judgment inputs {', '.join(judged)}"
        rid = next((r["id"] for r in known if r.get("method") == method and r.get("value") == round(v, 6)
                    and r.get("inputs") == ids), None)
        rid = rid or add(run, "calc", {"claim": e.get("claim") or e.get("label") or e["name"], "type": "INFERENCE",
                                       "state": "found", "value": round(v, 6), "unit": e.get("unit"), "inputs": ids,
                                       "method": method})
        outputs[e["name"]] = {"id": rid, "value": v}
    return {"ok": not problems, "xlsx": out, "formulas": res["formulas"], "errors": [], "outputs": outputs,
            "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("spec", nargs="?", help="the model spec, e.g. RUN/analysis/model.json")
    ap.add_argument("--modules", help="a folder of module specs (core.json, p1.json, ...) to merge and build")
    ap.add_argument("--out", default="deliverables/model.xlsx", help="path relative to RUN")
    a = ap.parse_args(argv)
    if not a.spec and not a.modules:
        ap.error("give a spec or --modules")
    try:
        res = build(a.run, a.spec, a.out, a.modules)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
        res = {"ok": False, "problems": [str(e)]}
    print(json.dumps(res, indent=2, ensure_ascii=False))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
