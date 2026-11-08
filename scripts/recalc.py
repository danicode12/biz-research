"""Recalculate an .xlsx with LibreOffice (headless) and list formula errors. Run it with the skill venv's python:
<skill>/.venv/bin/python <skill>/scripts/recalc.py <file.xlsx> | --selftest"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ERRORS = ("#VALUE!", "#DIV/0!", "#REF!", "#NAME?", "#NULL!", "#NUM!", "#N/A")
SOFFICE_APP = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")  # a .dmg install puts nothing on PATH


def find_soffice():
    """LibreOffice's soffice: on PATH (Homebrew), else inside the app bundle; None when neither exists."""
    return shutil.which("soffice") or (str(SOFFICE_APP) if SOFFICE_APP.exists() else None)


def recalc(path, timeout=180):
    """Recalculate in place and return {"errors": ["Sheet!A1 #DIV/0!", ...], "formulas": n}.
    LibreOffice computes every formula openpyxl wrote (they carry no cached value) and keeps formulas and names."""
    from openpyxl import load_workbook
    path = Path(path).resolve()
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("soffice not found: brew install --cask libreoffice")
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp, "profile").as_uri()  # a throwaway profile works while another LibreOffice is open
        out = Path(tmp, "out")
        r = subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--calc", "--convert-to", "xlsx",
                            "--outdir", str(out), str(path)], capture_output=True, text=True, timeout=timeout)
        if not (out / path.name).exists():
            raise RuntimeError(f"LibreOffice did not recalculate {path.name}: {(r.stderr or r.stdout).strip()[-300:]}")
        shutil.copyfile(out / path.name, path)
    formulas, values = load_workbook(path), load_workbook(path, data_only=True)
    errors, n = [], 0
    for ws in formulas.worksheets:
        for row in ws.iter_rows():
            for c in row:
                n += c.data_type == "f"  # text that starts with "=" is not a formula
                v = values[ws.title][c.coordinate].value
                if isinstance(v, str) and v.strip() in ERRORS:
                    errors.append(f"{ws.title}!{c.coordinate} {v.strip()}")
    return {"errors": errors, "formulas": n}


def selftest():
    from openpyxl import Workbook, load_workbook
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp, "t.xlsx")
        wb = Workbook()
        ws = wb.active
        ws["A1"], ws["A2"], ws["A3"] = 2, "=A1*21", "=A1/0"
        wb.save(p)
        res = recalc(p)
        a2 = load_workbook(p, data_only=True).active["A2"].value
    return a2 == 42 and res["errors"] == ["Sheet!A3 #DIV/0!"], {"A2": a2, **res}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("xlsx", nargs="?")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    try:
        ok, out = selftest() if a.selftest else (None, recalc(a.xlsx))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        ok, out = False, {"error": str(e)}
    if ok is None:
        ok = not out["errors"]
    print(json.dumps(out, indent=2))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
