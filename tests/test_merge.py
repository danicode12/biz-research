import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import merge


def row(rid, item, origin, typ="FACT", rel="B", quote="92 establishments", snap="sources/a.txt"):
    return {"id": rid, "job": rid.split("-")[0], "item": item, "claim": "c", "type": typ, "state": "found",
            "quote": quote, "url": f"https://{origin}.example/x", "locator": "p1", "publisher": origin,
            "origin": origin, "reliability": rel, "snapshot": snap}


def make_run(d, shards, verdicts=()):
    run = Path(d) / "run"
    for sub in ("evidence", "sources", "verification"):
        (run / sub).mkdir(parents=True)
    (run / "sources" / "a.txt").write_text("There were 92 establishments in Puerto Rico.")
    (run / "checklist.json").write_text(json.dumps([
        {"id": "K01", "mandatory": True, "text": "count", "status": "open"},
        {"id": "K02", "mandatory": True, "text": "price", "status": "open"}]))
    for job, rows in shards.items():
        (run / "evidence" / f"{job}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    if verdicts:
        (run / "verification" / "v01.verdicts.jsonl").write_text("".join(json.dumps(v) + "\n" for v in verdicts))
    return run


class MergeTest(unittest.TestCase):
    def test_coverage_needs_two_fact_origins_or_primary(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="C")],
                               "c02": [row("c02-001", "K01", "census", rel="C"),
                                       row("c02-002", "K02", "vendor", typ="CLAIM", rel="A")]})
            s = merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertTrue(cov["K01"]["met"])
            self.assertFalse(cov["K02"]["met"])
            self.assertEqual(s["mandatory_unmet"], ["K02"])

    def test_quote_not_in_snapshot_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", quote="95 establishments")]})
            s = merge.merge(run)
            self.assertEqual(s["rejects"], 1)
            with (run / "ledger.csv").open() as f:
                self.assertEqual(next(csv.DictReader(f))["quote_ok"], "False")
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertFalse(cov["K01"]["met"])

    def test_worst_verdict_wins_and_blocks_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A")]},
                           verdicts=[{"id": "c01-001", "verdict": "supported", "lens": "refetch"},
                                     {"id": "c01-001", "verdict": "unverified", "lens": "contrary"},
                                     {"id": "c01-001", "verdict": "contradicted", "lens": "numbers"}])
            merge.merge(run)
            self.assertEqual(merge.verdicts(run)["c01-001"], "contradicted")
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertFalse(cov["K01"]["met"])

    def test_inference_rows_need_resolvable_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            inf = {"id": "calc-001", "job": "calc", "claim": "ratio", "type": "INFERENCE", "state": "found",
                   "value": 1.5, "inputs": ["c01-001", "c09-999"], "method": "a/b"}
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls")], "calc": [inf]})
            self.assertEqual(merge.merge(run)["rejects"], 1)

    def test_empty_quote_never_counts(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A", quote="")]})
            self.assertEqual(merge.merge(run)["rejects"], 1)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertFalse(cov["K01"]["met"])

    def test_snapshot_outside_sources_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A", snap="../secret.txt")]})
            (run.parent / "secret.txt").write_text("92 establishments")
            self.assertEqual(merge.merge(run)["rejects"], 1)

    def test_unsupported_verdict_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A")]},
                           verdicts=[{"id": "c01-001", "verdict": "unsupported", "lens": "refetch"}])
            merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertFalse(cov["K01"]["met"])

    def test_contradicted_nonqualifying_row_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A"),
                                       row("c01-002", "K01", "census", rel="A", quote="999 establishments")]},
                           verdicts=[{"id": "c01-002", "verdict": "contradicted", "lens": "numbers"}])
            merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertFalse(cov["K01"]["met"])
            self.assertIn("c01-002", cov["K01"]["contradicted"])

    def test_best_reliability_ignores_claims(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K02", "vendor", typ="CLAIM", rel="A")]})
            merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertIsNone(cov["K02"]["best_reliability"])

    def test_malformed_rows_and_verdicts_are_skipped_with_a_warning(self):
        partial = row("c01-002", "K01", "bls", quote="999 establishments")
        del partial["origin"], partial["type"]
        shard = [row("c01-001", "K01", "bls", rel="A"), partial,
                 {"claim": "no id"}, {"id": "c01-003", "state": "found", "quote": "x"}, ["not", "a", "dict"]]
        lines = [{"claim_id": "c01-001", "verdict": "contradicted"}, {"id": "c01-001", "lens": "numbers"},
                 ["trailing", "summary"], {"id": ["c01-001"], "verdict": "contradicted"},
                 {"id": "c01-001", "verdict": "supported"}]
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": shard}, verdicts=lines)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                s = merge.merge(run)
                self.assertEqual(merge.verdicts(run), {"c01-001": "supported"})
            self.assertEqual((s["rows"], s["rejects"]), (2, 1))
            self.assertIn("skipped 3 malformed", err.getvalue())  # shard: no id, no job, not an object
            self.assertIn("skipped 4 malformed", err.getvalue())  # verdicts: no id, no verdict, list, list id
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertTrue(cov["K01"]["met"])


if __name__ == "__main__":
    unittest.main()
