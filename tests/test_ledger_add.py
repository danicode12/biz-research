import contextlib
import fcntl
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ledger_add

FOUND = {"claim": "PR has 92 pest control establishments", "type": "FACT", "state": "found", "value": 92,
         "quote": "PR has 92 pest control establishments", "url": "https://example.gov/x", "locator": "para 1",
         "publisher": "BLS", "origin": "BLS QCEW", "reliability": "A", "snapshot": "sources/s.txt"}


def make_run(d):
    run = Path(d) / "run"
    (run / "evidence").mkdir(parents=True)
    (run / "sources").mkdir()
    (run / "sources" / "s.txt").write_text("In 2025 PR has 92 pest control establishments in total.")
    return run


class LedgerAddTest(unittest.TestCase):
    def test_valid_rows_get_sequential_ids(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            self.assertEqual(ledger_add.add(run, "c01", FOUND), "c01-001")
            self.assertEqual(ledger_add.add(run, "c01", FOUND), "c01-002")

    def test_found_requires_quote_and_snapshot_file(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with self.assertRaisesRegex(ValueError, "found needs quote"):
                ledger_add.add(run, "c01", {**FOUND, "quote": ""})
            with self.assertRaisesRegex(ValueError, "does not exist"):
                ledger_add.add(run, "c01", {**FOUND, "snapshot": "sources/missing.txt"})

    def test_url_must_be_the_web_address_fetched(self):
        # Task 23: an agent wrote a description of an ArcGIS query as a found row's url
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for bad in ("ArcGIS REST query of USA Structures", "https://example.gov/two words", "example.gov/x"):
                with self.assertRaisesRegex(ValueError, "url must be"):
                    ledger_add.add(run, "c01", {**FOUND, "url": bad})
                with self.assertRaisesRegex(ValueError, "url must be"):
                    ledger_add.add(run, "c01", {"claim": "Listing price", "type": "FACT", "state": "blocked",
                                                "url": bad, "routes": ["curl 403"]})
            q = "https://services2.arcgis.com/x/FeatureServer/0/query?where=STATE_FIPS%3D%2772%27&f=json"
            self.assertEqual(ledger_add.add(run, "c01", {**FOUND, "url": q}), "c01-001")

    def test_quote_word_limit(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with self.assertRaisesRegex(ValueError, "longer than 40"):
                ledger_add.add(run, "c01", {**FOUND, "quote": " ".join(["w"] * 41)})

    def test_not_found_needs_searches(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            row = {"claim": "Average price", "type": "UNKNOWN", "state": "not_found"}
            with self.assertRaisesRegex(ValueError, "searches"):
                ledger_add.add(run, "c01", row)
            self.assertEqual(ledger_add.add(run, "c01", {**row, "searches": ["precio fumigación PR"]}), "c01-001")

    def test_a_failed_lookup_names_the_item_it_served(self):
        # Task 23: 40 not_found/blocked rows had no item, so their searches counted toward no item's gaps
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "jobs").mkdir()
            (run / "jobs" / "c02.json").write_text(json.dumps({"id": "c02", "type": "collect", "items": ["K06", "K07"]}))
            (run / "jobs" / "c03.json").write_text(json.dumps({"id": "c03", "type": "collect", "items": []}))
            miss = {"claim": "PR revenue", "type": "UNKNOWN", "state": "not_found", "searches": ["q"]}
            with self.assertRaisesRegex(ValueError, "item: one of K06, K07"):
                ledger_add.add(run, "c02", miss)
            with self.assertRaisesRegex(ValueError, "item: one of K06, K07"):
                ledger_add.add(run, "c02", {"claim": "Price", "type": "FACT", "state": "blocked",
                                            "url": "https://x.com", "routes": ["curl 403"]})
            self.assertEqual(ledger_add.add(run, "c02", {**miss, "item": "K07"}), "c02-001")
            self.assertEqual(ledger_add.add(run, "c03", miss), "c03-001")  # a job serving the brief, not an item

    def test_blocked_needs_routes(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            row = {"claim": "Listing price", "type": "FACT", "state": "blocked", "url": "https://x.com"}
            with self.assertRaisesRegex(ValueError, "routes"):
                ledger_add.add(run, "c01", row)
            self.assertEqual(ledger_add.add(run, "c01", {**row, "routes": ["curl 403", "jina 403"]}), "c01-001")

    def test_inference_needs_inputs_and_method(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            row = {"claim": "CAGR", "type": "INFERENCE", "state": "found", "value": 0.05}
            with self.assertRaisesRegex(ValueError, "inputs"):
                ledger_add.add(run, "calc", row)
            ok = {**row, "inputs": ["c01-001"], "method": "(b/a)**(1/3)-1"}
            self.assertEqual(ledger_add.add(run, "calc", ok), "calc-001")

    def test_row_cannot_override_id(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            ledger_add.add(run, "c01", {**FOUND, "id": "evil"})
            rows = ledger_add.read_jsonl(run / "evidence" / "c01.jsonl")
            self.assertEqual(rows[0]["id"], "c01-001")

    def test_snapshot_must_be_under_sources(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (Path(d) / "outside.txt").write_text("x")
            for snap in ("/etc/hosts", "../outside.txt"):
                with self.assertRaisesRegex(ValueError, "under sources"):
                    ledger_add.add(run, "c01", {**FOUND, "snapshot": snap})

    def test_job_id_validated(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for job in ("../x", "c01\n", "c1"):
                with self.assertRaises(ValueError, msg=job):
                    ledger_add.add(run, job, FOUND)
            self.assertEqual(list(Path(d).rglob("x.jsonl")), [])

    def test_malformed_rows_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            self.assertEqual(ledger_add.problems([1], run), ["row must be a JSON object"])
            for bad in ({"reliability": ["A"]}, {"quote": 5}):
                with self.assertRaisesRegex(ValueError, "must be a string"):
                    ledger_add.add(run, "c01", {**FOUND, **bad})
            with self.assertRaisesRegex(ValueError, "list of strings"):
                ledger_add.add(run, "c01", {"claim": "x", "type": "UNKNOWN", "state": "not_found", "searches": "q"})

    def test_whitespace_quote_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with self.assertRaisesRegex(ValueError, "found needs quote"):
                ledger_add.add(run, "c01", {**FOUND, "quote": "   "})

    def test_cli_reports_invalid_json_without_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                ledger_add.main([str(run), "c01", "{bad"])
            self.assertEqual(cm.exception.code, 1)
            res = json.loads(out.getvalue())
            self.assertEqual(len(res["rejected"]), 1)
            self.assertIn("invalid JSON", res["rejected"][0])

    def test_cli_unreadable_file_without_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            bad = Path(d) / "rows.jsonl"
            bad.write_bytes(b"\xff\xfe not utf-8")
            for f in (str(bad), str(Path(d) / "missing.jsonl")):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                    ledger_add.main([str(run), "c01", "--file", f])
                self.assertEqual(cm.exception.code, 2)
                self.assertIn("cannot read --file", err.getvalue())

    def test_quote_must_be_in_snapshot_at_add_time(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with self.assertRaisesRegex(ValueError, "quote is not in sources/s.txt"):
                ledger_add.add(run, "c01", {**FOUND, "quote": "PR has 95 pest control establishments"})
            self.assertFalse((run / "evidence" / "c01.jsonl").exists())
            same_after_norm = {**FOUND, "type": "CLAIM", "quote": "pr  HAS 92 pest\ncontrol establishments"}
            self.assertEqual(ledger_add.add(run, "c01", same_after_norm), "c01-001")

    def test_cli_file_keeps_rows_with_unicode_line_separators(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            f = Path(d) / "rows.jsonl"
            row = {**FOUND, "quote": "PR has 92\u2028pest control establishments"}
            f.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                ledger_add.main([str(run), "c01", "--file", str(f)])
            self.assertEqual((cm.exception.code, json.loads(out.getvalue())["added"]), (0, ["c01-001"]))

    def test_item_must_be_one_checklist_id(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for bad in (["K04"], "K4", "k04", "K04,K05"):
                with self.assertRaisesRegex(ValueError, "item", msg=bad):
                    ledger_add.add(run, "c01", {**FOUND, "item": bad})
            self.assertEqual(ledger_add.add(run, "c01", {**FOUND, "item": "K04"}), "c01-001")
            self.assertEqual(ledger_add.add(run, "c01", {**FOUND, "item": None}), "c01-002")

    def test_an_add_waits_while_another_agent_adds_to_the_same_shard(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            row = {"claim": "x", "type": "INFERENCE", "state": "found", "value": 1, "inputs": ["c01-001"], "method": "m"}
            got = []
            with (run / "evidence" / "calc.jsonl").open("a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)  # another estimator's calc.py is adding a row right now
                t = threading.Thread(target=lambda: got.append(ledger_add.add(run, "calc", row)))
                t.start()
                t.join(0.3)
                self.assertTrue(t.is_alive())
                lk.write(json.dumps({**row, "id": "calc-001"}) + "\n")
                lk.flush()
                fcntl.flock(lk, fcntl.LOCK_UN)
                t.join(5)
            self.assertEqual(got, ["calc-002"])


    # final review (B I2): the value a memo can cite must be in the row's own quote
    def test_value_must_be_in_the_quote(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            for v in (920, "920", "~920", "9.2 million", 0.92):  # 0.92: neither unit nor quote names a % or a scale
                with self.assertRaisesRegex(ValueError, "value .* is not in the quote"):
                    ledger_add.add(run, "c01", {**FOUND, "value": v})
            for v in (92, "92", None, "n/a"):
                ledger_add.add(run, "c01", {**FOUND, "value": v})

    # final review (B M5): INFERENCE rows come from code (calc, model, audit) and estimators only
    def test_only_calc_and_estimators_write_inference_rows(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            row = {"claim": "size", "type": "INFERENCE", "state": "found", "value": 9.9, "inputs": ["c01-001"], "method": "m"}
            with self.assertRaisesRegex(ValueError, "INFERENCE"):
                ledger_add.add(run, "c02", row)
            self.assertEqual(ledger_add.add(run, "e01", {**row, "method": "estimate: skeptic"}), "e01-001")

    # re-review (B): a decimal comma in a value would read tenfold in calc.py; the quote may keep its commas
    def test_a_value_with_a_decimal_comma_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "sources" / "es.txt").write_text("El mercado creció 12,5% en 2024, a $33,6 millones.")
            row = {**FOUND, "quote": "creció 12,5% en 2024, a $33,6 millones", "snapshot": "sources/es.txt"}
            for v in ("12,5", "33,6 millones"):
                with self.assertRaisesRegex(ValueError, "write a decimal with a point"):
                    ledger_add.add(run, "c01", {**row, "value": v})
            self.assertEqual(ledger_add.add(run, "c01", {**row, "value": 12.5}), "c01-001")
            self.assertEqual(ledger_add.add(run, "c01", {**FOUND, "value": "92"}), "c01-002")

if __name__ == "__main__":
    unittest.main()
