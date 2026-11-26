import contextlib
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import model
import recalc

ROOT = Path(__file__).resolve().parent.parent
VPY = ROOT / ".venv" / "bin" / "python"
LIVE = VPY.exists() and recalc.find_soffice()


def make_run(d, quote="$33.6 million"):
    run = Path(d) / "research" / "2026-11-08-x"
    for sub in ("evidence", "analysis", "deliverables", "jobs", "verification"):
        (run / sub).mkdir(parents=True)
    rows = [{"id": "c01-001", "job": "c01", "value": 90, "publisher": "Census", "url": "https://census.gov/cbp", "quote": "90 establishments"},
            {"id": "c01-002", "job": "c01", "value": 33600000, "publisher": "Census", "url": "https://census.gov/cbp", "quote": quote},
            {"id": "c02-001", "job": "c02", "value": 5, "publisher": "Vendor", "url": "https://v.example", "quote": "5 firms"}]
    # model.py merges first, so the shards and a verifier's verdict must give the same ledger as the one written below
    (run / "jobs" / "v01.json").write_text(json.dumps({"type": "verify", "claims": ["c02-001"], "lenses": ["contrary"]}))
    (run / "verification" / "v01.verdicts.jsonl").write_text(
        json.dumps({"id": "c02-001", "lens": "contrary", "verdict": "contradicted"}) + "\n")
    (run / "evidence" / "c01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows[:2]))
    (run / "evidence" / "c02.jsonl").write_text(json.dumps(rows[2]) + "\n")
    with (run / "ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "job", "value", "publisher", "url", "quote", "quote_ok", "verification", "inputs"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "quote_ok": "True", "verification": "contradicted" if r["id"] == "c02-001" else "supported"})
    return run


SPEC = {"inputs": [{"name": "establishments", "label": "Establishments 2022", "value": 90, "unit": "count", "id": "c01-001"},
                   {"name": "revenue", "label": "Revenue 2022", "value": 33600000, "unit": "$", "id": "c01-002"},
                   {"name": "growth", "label": "Growth a year", "value": 0.03, "unit": "share", "judgment": "base rate"}],
        "workings": [{"name": "rev_per_est", "label": "Revenue per establishment", "formula": "=revenue/establishments"}],
        "outputs": [{"name": "market_next", "label": "Market next year", "formula": "=revenue*(1+growth)", "unit": "$",
                     "claim": "PR pest control market next year (model)"},
                    {"name": "per_est", "label": "Revenue per establishment", "formula": "=rev_per_est", "unit": "$"}],
        "checks": [{"label": "revenue per establishment is positive", "formula": "=rev_per_est>0"}],
        "tests": [{"name": "rev_per_est", "expect": 373333.33, "tol": 1e-6}]}

# Builds in the venv with recalc wrapped to keep a copy of the saved workbook, then prints (data_type, value) for
# Inputs!B3 (label), Inputs!D3 (unit) and Sources!D3 (quote) as saved and as recalculated.
TEXT_PROBE = """import json, shutil, sys
sys.path.insert(0, sys.argv[3])
import recalc, model
from openpyxl import load_workbook
real = recalc.recalc
def spy(path, **k):
    shutil.copyfile(path, path.parent / "saved.xlsx")
    return real(path, **k)
recalc.recalc = spy
res = model.build(sys.argv[1], sys.argv[2])
d = model.run_dir(sys.argv[1]) / "deliverables"
cells = lambda wb: [[c.data_type, c.value] for c in (wb["Inputs"]["B3"], wb["Inputs"]["D3"], wb["Sources"]["D3"])]
print(json.dumps({"res": res, "saved": cells(load_workbook(d / "saved.xlsx")), "recalc": cells(load_workbook(d / "model.xlsx"))}))
"""


class ModelSpecTest(unittest.TestCase):
    def test_a_good_spec_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(model.check_spec(make_run(d), SPEC), [])

    def test_fast_rules_and_evidence_ids_are_enforced(self):
        bad = json.loads(json.dumps(SPEC))
        bad["inputs"][0]["value"] = 91  # not what c01-001 says
        bad["inputs"].append({"name": "vendor", "value": 5, "id": "c02-001"})  # refuted row
        bad["inputs"].append({"name": "guess", "value": 2})  # neither id nor judgment
        bad["inputs"].append({"name": "ab12", "value": 1, "judgment": "x"})  # reads as a cell
        bad["workings"].append({"name": "x", "formula": "=revenue*1.07"})  # a constant inside a formula
        bad["workings"].append({"name": "half", "formula": "=revenue*.5"})  # one without a leading zero
        bad["workings"].append({"name": "web", "formula": "=WEBSERVICE(revenue)"})  # a network call on recalc
        bad["outputs"].append({"name": "y", "formula": "=nosuchname+1"})
        p = " | ".join(model.check_spec(make_run(tempfile.mkdtemp()), bad))
        for needle in ("not c01-001's value", "c02-001 is unusable", "needs an evidence id", "'ab12'", "['1.07']",
                       "['.5']", "functions ['WEBSERVICE'] are not allowed", "unknown names ['nosuchname']"):
            self.assertIn(needle, p)

    def test_formulas_hold_only_names_allowed_functions_0_1_and_operators(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for f in ("=revenue*(1+1%+1%+1%)", '=revenue*"1.07"', "=revenue*1e+1", "=MAX(inputs!cc:cc)", "=revenue*01",
                      "=_xlfn.WEBSERVICE(revenue)", "=INDIRECT(revenue)", "=revenue*$C$3", "=sum(revenue)", "=SUM",
                      "=revenue\t+1", "=revenue*\uff12"):
                spec = json.loads(json.dumps(SPEC))
                # with these names, 1e+1 is not 1, e, 1 and inputs!cc:cc is not a sheet and a column (c alone reads as R1C1)
                spec["inputs"] += [{"name": n, "value": 1, "judgment": "probe"} for n in ("e", "inputs", "cc")]
                spec["workings"].append({"name": "probe", "formula": f})
                self.assertTrue([x for x in model.check_spec(run, spec) if x.startswith("workings probe:")], f)
            spec["workings"][-1]["formula"] = "=IF(AND(revenue>=1, growth<>0), MAX(revenue, 0)^(1/(1+1)), -1) + e"
            self.assertEqual(model.check_spec(run, spec), [])
            spec["inputs"].append({"name": "true", "value": 1, "id": "c01-001"})  # LibreOffice reads it as TRUE, not c01-001
            self.assertIn("inputs: bad name 'true'", " | ".join(model.check_spec(run, spec)))

    def test_names_excel_reads_as_cells_are_refused(self):  # final review (B M10)
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for bad in ("r", "c", "rc", "r1c1", "rc1", "r1", "c12", "ab12"):
                spec = {"inputs": [{"name": bad, "value": 90, "id": "c01-001"}], "outputs": [{"name": "out", "formula": f"={bad}"}]}
                self.assertIn(f"bad name {bad!r}", " | ".join(model.check_spec(run, spec)))
            for good in ("rate", "cost", "cagr", "growth"):
                spec = {"inputs": [{"name": good, "value": 90, "id": "c01-001"}], "outputs": [{"name": "out", "formula": f"={good}"}]}
                self.assertEqual(model.check_spec(run, spec), [], good)

    def test_inputs_and_expected_values_must_be_finite_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for n, v in ((1, float("nan")), (1, float("inf")), (1, "33600000"), (2, True)):
                spec = json.loads(json.dumps(SPEC))
                spec["inputs"][n]["value"] = v  # 1 is revenue (id c01-002), 2 is growth (judgment)
                self.assertIn(f"input {spec['inputs'][n]['name']}: value must be a finite number",
                              model.check_spec(run, spec), v)
            for t in ({"expect": float("nan")}, {"expect": "373333.33"}, {"expect": False}, {"expect": 1, "tol": float("nan")}):
                spec = {**SPEC, "tests": [{"name": "rev_per_est", **t}]}
                self.assertIn("test rev_per_est: expect and tol must be finite numbers", model.check_spec(run, spec), t)
            (run / "evidence" / "c01.jsonl").write_text(json.dumps({"id": "c01-002", "value": "nan"}) + "\n")
            self.assertTrue([x for x in model.check_spec(run, SPEC) if x.startswith("input revenue:")])  # a NaN row

    def test_malformed_specs_and_out_paths_are_json_problems_not_tracebacks(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            unhashable = json.loads(json.dumps(SPEC))
            unhashable["inputs"][1]["id"] = ["c01-002"]
            cases = [([1], "model.json must be a JSON object"),
                     ({**SPEC, "inputs": [5]}, "inputs must be a list of objects"),
                     ({**SPEC, "checks": "=1"}, "checks must be a list of objects"),
                     ({**SPEC, "outputs": [{"name": ["x"], "formula": "=revenue"}]}, "outputs: bad name ['x']"),
                     (unhashable, "input revenue: id must be a string"),
                     ({**SPEC, "tests": [{"name": ["rev_per_est"], "expect": 1}]}, "test ['rev_per_est']: not a model name"),
                     ({**SPEC, "tests": [{"name": "rev_per_est", "expect": "x"}]}, "expect and tol must be finite numbers")]
            spec = run / "analysis" / "model.json"
            for body, want in cases:
                spec.write_text(json.dumps(body))
                self.assertIn(want, " | ".join(self.cli(run, spec)["problems"]))
            spec.write_text(json.dumps(SPEC))
            for out in ("../escape.xlsx", str(Path(d) / "abs.xlsx")):
                self.assertIn("must be inside the run folder", " | ".join(self.cli(run, spec, "--out", out)["problems"]))
            self.assertEqual(list(Path(d).rglob("*.xlsx")), [])

    def cli(self, run, spec, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ex:
            model.main([str(run), str(spec), *extra])
        self.assertEqual(ex.exception.code, 1)
        return json.loads(out.getvalue())

    def test_soffice_in_the_app_bundle_and_a_timeout_as_json(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "soffice"
            app.write_text("")
            with mock.patch.object(recalc.shutil, "which", return_value=None), mock.patch.object(recalc, "SOFFICE_APP", app):
                self.assertEqual(recalc.find_soffice(), str(app))
        out = io.StringIO()
        with mock.patch.object(model, "build", side_effect=subprocess.TimeoutExpired("soffice", 180)), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            model.main(["run", "spec.json"])
        self.assertIn("timed out", json.loads(out.getvalue())["problems"][0])

    def test_deps_follow_workings(self):
        self.assertEqual(model.deps(SPEC, "per_est"), (["c01-001", "c01-002"], []))
        self.assertEqual(model.deps(SPEC, "market_next"), (["c01-002"], ["growth=0.03"]))


@unittest.skipUnless(LIVE, "needs the skill venv (setup.py install) and LibreOffice")
class ModelBuildTest(unittest.TestCase):
    def test_build_recalculate_and_record_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            spec = run / "analysis" / "model.json"
            spec.write_text(json.dumps(SPEC))
            r = subprocess.run([str(VPY), str(ROOT / "scripts" / "model.py"), str(run), str(spec)],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = json.loads(r.stdout)
            self.assertEqual(out["errors"], [])
            self.assertEqual(out["outputs"]["market_next"]["value"], 34608000)
            rows = [json.loads(x) for x in (run / "evidence" / "calc.jsonl").read_text().splitlines()]
            self.assertEqual([x["id"] for x in rows], ["calc-001", "calc-002"])
            self.assertEqual(rows[0]["inputs"], ["c01-002"])
            self.assertIn("judgment inputs growth=0.03", rows[0]["method"])
            again = subprocess.run([str(VPY), str(ROOT / "scripts" / "model.py"), str(run), str(spec)],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(json.loads(again.stdout)["outputs"]["per_est"]["id"], "calc-002")  # no duplicate rows

    def test_formula_errors_block_the_model(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            bad = {**SPEC, "inputs": SPEC["inputs"] + [{"name": "zero", "value": 0, "judgment": "test"}],
                   "outputs": [{"name": "boom", "formula": "=revenue/zero"}], "tests": []}
            spec = run / "analysis" / "model.json"
            spec.write_text(json.dumps(bad))
            r = subprocess.run([str(VPY), str(ROOT / "scripts" / "model.py"), str(run), str(spec)],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout)["errors"], ["Outputs!C2 #DIV/0!"])
            self.assertFalse((run / "evidence" / "calc.jsonl").exists())

    def test_text_starting_with_equals_stays_text(self):
        evil = '=_xlfn.WEBSERVICE("http://127.0.0.1:9/leak")'  # a web quote planting a network call on recalc
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, quote=evil)
            body = json.loads(json.dumps(SPEC))
            body["inputs"][1].update(label="=1+1", unit="=2*3")
            spec = run / "analysis" / "model.json"
            spec.write_text(json.dumps(body))
            r = subprocess.run([str(VPY), "-c", TEXT_PROBE, str(run), str(spec), str(ROOT / "scripts")],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            got = json.loads(r.stdout)
            self.assertTrue(got["res"]["ok"], got["res"])
            self.assertEqual(got["res"]["formulas"], 4)  # 1 working, 2 outputs, 1 check; the text is not counted
            for when in ("saved", "recalc"):
                self.assertEqual(got[when], [["s", "=1+1"], ["s", "=2*3"], ["s", evil]], when)


    def build(self, run, body):
        spec = run / "analysis" / "model.json"
        spec.write_text(json.dumps(body))
        r = subprocess.run([str(VPY), str(ROOT / "scripts" / "model.py"), str(run), str(spec)],
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    # final review (C I2, B M3): a calc row not merged yet is an input; a web quote's control character is no traceback
    def test_unmerged_calc_rows_and_control_characters(self):
        import calc
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, quote="Table 4\x0c$33.6 million")
            rid, v = calc.calc(run, ["c01-001", "c01-002"], "b/a", "revenue per establishment", "$")
            out = self.build(run, {"inputs": [{"name": "per_est", "value": round(v, 6), "id": rid},
                                              {"name": "revenue", "value": 33600000, "id": "c01-002"}],
                                   "outputs": [{"name": "total", "formula": "=per_est"}, {"name": "rev", "formula": "=revenue"}]})
            self.assertEqual(out["outputs"]["total"]["id"], "calc-002")

    # final review (B M2): a rebuild whose output rests on other evidence gets its own calc row
    def test_a_rebuild_on_other_inputs_never_reuses_the_old_row(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with (run / "evidence" / "c01.jsonl").open("a") as f:
                f.write(json.dumps({"id": "c01-003", "job": "c01", "value": 90, "quote": "90 establishments"}) + "\n")
            first = self.build(run, {"inputs": [{"name": "est", "value": 90, "id": "c01-001"}], "outputs": [{"name": "total", "formula": "=est"}]})
            again = self.build(run, {"inputs": [{"name": "est", "value": 90, "id": "c01-003"}], "outputs": [{"name": "total", "formula": "=est"}]})
            self.assertNotEqual(first["outputs"]["total"]["id"], again["outputs"]["total"]["id"])

class ModulesTest(unittest.TestCase):
    def _mods(self, d, files):
        folder = Path(d) / "model"
        folder.mkdir()
        for name, spec in files.items():
            (folder / f"{name}.json").write_text(json.dumps(spec))
        return folder

    def test_modules_merge_into_one_spec_with_prefixed_names(self):
        with tempfile.TemporaryDirectory() as d:
            folder = self._mods(d, {
                "p1": {"inputs": [{"name": "p1_a", "label": "a", "value": 2, "unit": "x", "judgment": "test"}],
                       "outputs": [{"name": "p1_b", "label": "b", "formula": "=p1_a+1", "unit": "x", "claim": "b"}]},
                "core": {"outputs": [{"name": "total", "label": "t", "formula": "=p1_b*p1_a", "unit": "x", "claim": "t"}],
                         "checks": [{"label": "positive", "formula": "=total>0"}]}})
            spec, problems = model.load_modules(folder)
            self.assertEqual(problems, [])
            self.assertEqual([e["name"] for e in spec["outputs"]], ["total", "p1_b"])  # files in name order: core, p1
            run = Path(d) / "run"
            run.mkdir()
            self.assertEqual(model.check_spec(run, spec), [])

    def test_a_module_name_without_its_prefix_or_a_duplicate_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            folder = self._mods(d, {
                "p1": {"inputs": [{"name": "margin", "label": "m", "value": 1, "unit": "x", "judgment": "t"}]},
                "p2": {"inputs": [{"name": "p2_x", "label": "x", "value": 1, "unit": "x", "judgment": "t"}]},
                "core": {"inputs": [{"name": "p2_x", "label": "dup", "value": 1, "unit": "x", "judgment": "t"}],
                         "outputs": [{"name": "o", "label": "o", "formula": "=p2_x", "unit": "x", "claim": "o"}]}})
            spec, problems = model.load_modules(folder)
            self.assertTrue(any("p1.json" in p and "margin" in p for p in problems), problems)
            run = Path(d) / "run"
            run.mkdir()
            self.assertIn("duplicate name p2_x", model.check_spec(run, spec))
            res = model.build(run, modules=folder)  # refused before any workbook is built
            self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
