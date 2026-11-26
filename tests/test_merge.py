import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
    def test_adjudicators_overrule_the_lenses_by_majority(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {}, verdicts=[{"id": "c01-001", "lens": "refetch", "verdict": "contradicted"},
                                            {"id": "c03-001", "lens": "refetch", "verdict": "contradicted"},
                                            {"id": "c03-001", "lens": "adjudicate", "verdict": "supported"}])  # v01 is no adjudicator
            (run / "jobs").mkdir()
            for j, vs in (("v02", [("c01-001", "supported"), ("c02-001", "unsupported")]),
                          ("v03", [("c01-001", "supported")]), ("v04", [("c01-001", "partial")])):
                (run / "jobs" / f"{j}.json").write_text(json.dumps({"claims": [i for i, _ in vs], "lenses": ["adjudicate"]}))
                (run / "verification" / f"{j}.verdicts.jsonl").write_text(
                    "".join(json.dumps({"id": i, "lens": "adjudicate", "verdict": v}) + "\n" for i, v in vs))
            self.assertEqual(merge.verdicts(run), {"c01-001": "supported", "c02-001": "unsupported", "c03-001": "contradicted"})

    def test_an_adjudicator_rules_only_on_its_assigned_claims(self):
        # an adjudicator assigned c09-001 must not overrule a refetch "contradicted" on c02-001
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {}, verdicts=[{"id": "c02-001", "lens": "refetch", "verdict": "contradicted"}])
            (run / "jobs").mkdir()
            (run / "jobs" / "v05.json").write_text(json.dumps({"claims": ["c09-001"], "lenses": ["adjudicate"]}))
            (run / "verification" / "v05.verdicts.jsonl").write_text(
                json.dumps({"id": "c02-001", "lens": "x", "verdict": "supported"}) + "\n"
                + json.dumps({"id": "c09-001", "lens": "x", "verdict": "supported"}) + "\n")
            self.assertEqual(merge.verdicts(run)["c02-001"], "contradicted")
            self.assertEqual(merge.verdicts(run)["c09-001"], "supported")

    def test_origin_lens_corrections_change_the_independence_count(self):
        shards = {"c01": [row("c01-001", "K01", "bls", rel="C")], "c02": [row("c02-001", "K01", "census", rel="C")]}
        fix = [{"id": "c02-001", "lens": "origin", "verdict": "partial", "origin": "bls"}]
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(merge.merge(make_run(d, shards))["mandatory_unmet"], ["K02"])
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, shards, verdicts=fix)
            self.assertEqual(merge.merge(run)["mandatory_unmet"], ["K01", "K02"])  # one origin now, rated C
            with (run / "ledger.csv").open() as f:
                self.assertEqual({r["id"]: r["origin"] for r in csv.DictReader(f)}["c02-001"], "bls")

    def test_origin_lens_never_splits_an_origin(self):
        shards = {"c01": [row("c01-001", "K01", "NPMA 2025 survey", rel="C")],
                  "c02": [row("c02-001", "K01", "NPMA 2025 survey", rel="C")]}
        vs = [{"id": "c01-001", "lens": "origin", "verdict": "supported", "origin": "NPMA 2025 survey"},
              {"id": "c02-001", "lens": "origin", "verdict": "partial", "origin": "National Pest Management Association survey"}]
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, shards, verdicts=vs)
            self.assertEqual(merge.merge(run)["mandatory_unmet"], ["K01", "K02"])
            self.assertEqual(merge.verdicts(run)["c02-001"], "unverified")  # a corrected origin says nothing of the number

    def test_a_refuted_row_in_the_item_caps_credibility_at_2(self):
        shards = {"c01": [row("c01-001", "K01", "bls", rel="A"), row("c01-002", "K01", "census", rel="B"),
                          row("c01-003", "K01", "vendor", rel="D")]}
        vs = [{"id": "c01-001", "lens": "refetch", "verdict": "supported"},
              {"id": "c01-003", "lens": "refetch", "verdict": "contradicted"}]
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, shards, verdicts=vs)
            merge.merge(run)
            with (run / "ledger.csv").open() as f:
                self.assertEqual({r["id"]: r["credibility"] for r in csv.DictReader(f)}["c01-001"], "2")

    def test_credibility_and_source_mix(self):
        shards = {"c01": [row("c01-001", "K01", "bls", rel="A"), row("c01-002", "K01", "census", rel="B")],
                  "c02": [row("c02-001", "K02", "vendor", typ="CLAIM", rel="D", quote="not in the page")]}
        vs = [{"id": "c01-001", "lens": "refetch", "verdict": "supported"},
              {"id": "c01-002", "lens": "refetch", "verdict": "partial"}]
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, shards, verdicts=vs)
            s = merge.merge(run)
            with (run / "ledger.csv").open() as f:
                cred = {r["id"]: r["credibility"] for r in csv.DictReader(f)}
            self.assertEqual(cred, {"c01-001": "1", "c01-002": "3", "c02-001": "6"})
            mix = s["source_mix"]
            self.assertEqual((mix["by_reliability"], mix["top_origin_share"]), ({"A": 1, "B": 1, "D": 1}, 0.333))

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

    def _snapshot_norms(self, run):
        """How many times one merge normalizes the text of sources/a.txt."""
        text = (run / "sources" / "a.txt").read_text()
        with mock.patch.object(merge, "norm", wraps=merge.norm) as n:
            merge.merge(run)
        return sum(1 for c in n.call_args_list if c.args and c.args[0] == text)

    def test_a_snapshot_quoted_by_many_rows_is_read_once_per_merge(self):
        # Run 2026-11-10: a 451 MB snapshot cited by 6 rows cost 51 s per row, 5-8 minutes per merge
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row(f"c01-00{i}", "K01", "bls") for i in range(1, 4)]})
            self.assertEqual(self._snapshot_norms(run), 1)

    def test_a_second_merge_rechecks_only_rows_or_snapshots_that_changed(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls"), row("c01-002", "K01", "bls")]})
            merge.merge(run)
            self.assertEqual(self._snapshot_norms(run), 0)  # nothing changed: answered from the cache
            self.assertEqual(merge.merge(run)["quote_ok"], 2)
            (run / "evidence" / "c01.jsonl").write_text(json.dumps(row("c01-001", "K01", "bls")) + "\n" +
                                                        json.dumps(row("c01-002", "K01", "bls", quote="95 establishments")) + "\n")
            self.assertEqual(merge.merge(run)["rejects"], 1)  # an edited quote is checked again
            (run / "sources" / "a.txt").write_text("There were 95 establishments in Puerto Rico in 2025.")
            s = merge.merge(run)  # an edited snapshot is checked again
            self.assertEqual((s["quote_ok"], s["rejects"]), (1, 1))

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

    def test_a_refutation_an_adjudicator_upheld_no_longer_blocks_but_never_supports(self):
        # Task 23: one peripheral row refuted and adjudicated kept K04 (168 good rows) unmet for the whole run
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A"),
                                       row("c01-002", "K01", "census", rel="A", quote="999 establishments"),
                                       row("c01-003", "K02", "vendor", rel="A")]},
                           verdicts=[{"id": i, "verdict": "contradicted", "lens": "contrary"} for i in ("c01-002", "c01-003")])
            (run / "jobs").mkdir()
            (run / "jobs" / "v02.json").write_text(json.dumps({"claims": ["c01-002", "c01-003"], "lenses": ["adjudicate"]}))
            (run / "verification" / "v02.verdicts.jsonl").write_text("".join(
                json.dumps({"id": i, "lens": "adjudicate", "verdict": "contradicted"}) + "\n" for i in ("c01-002", "c01-003")))
            s = merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertTrue(cov["K01"]["met"])  # settled: the false row is out, the good row carries the item
            self.assertEqual((cov["K01"]["contradicted"], cov["K01"]["rows"]), (["c01-002"], ["c01-001"]))
            self.assertFalse(cov["K02"]["met"])  # its only row was refuted: a refuted row is never support
            self.assertEqual((cov["K02"]["rows"], cov["K02"]["origins"]), ([], []))
            self.assertEqual(s["mandatory_unmet"], ["K02"])

    def test_an_abstaining_adjudicator_settles_nothing_but_adjudication_that_gave_up_does(self):
        import jobs
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A"),
                                       row("c01-002", "K01", "census", rel="A", quote="999 establishments")]})
            (run / "verification" / "v09.verdicts.jsonl").write_text(
                json.dumps({"id": "c01-002", "verdict": "contradicted", "lens": "contrary"}) + "\n")
            (run / "jobs").mkdir()
            a1 = jobs.new_job(run, "verify", {"claims": ["c01-002"], "lenses": ["adjudicate"]})
            (run / "verification" / f"{a1}.verdicts.jsonl").write_text(
                json.dumps({"id": "c01-002", "lens": "adjudicate", "verdict": "unverified"}) + "\n")
            merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertFalse(cov["K01"]["met"])  # an abstention is no ruling: the dispute is open
            for _ in range(2):
                jobs.fail(run, jobs.new_job(run, "verify", {"claims": ["c01-002"], "lenses": ["adjudicate"]}), "failed")
            merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertTrue(cov["K01"]["met"])  # adjudication gave up (never batched again): the dispute is over

    def test_deliverable_items_are_never_mandatory_unmet_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls", rel="A")]})
            (run / "checklist.json").write_text(json.dumps([
                {"id": "K01", "mandatory": True, "text": "count", "status": "open"},
                {"id": "K02", "mandatory": True, "text": "traces", "status": "open"},
                {"id": "K10", "mandatory": True, "text": "go/no-go", "status": "open", "kind": "deliverable"}]))
            s = merge.merge(run)
            cov = {c["item"]: c for c in json.loads((run / "coverage.json").read_text())}
            self.assertEqual(cov["K10"]["kind"], "deliverable")
            self.assertEqual(s["mandatory_unmet"], ["K02"])  # K10 is judged by the grader (K01/K02 are filtered by id downstream)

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


    # final review (B I3): merge is the trust boundary for agent-writable shards
    def test_a_shard_row_never_takes_another_jobs_id(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "BLS")],
                               "c05": [{**row("c01-001", "K01", "Fake"), "job": "c05"},
                                       row("c05-001", "K01", "X"), row("c05-001", "K01", "Y")]})
            with contextlib.redirect_stderr(io.StringIO()):
                merge.merge(run)
            with (run / "ledger.csv").open() as f:
                self.assertEqual([(r["id"], r["origin"]) for r in csv.DictReader(f)], [("c01-001", "BLS"), ("c05-001", "X")])

    # final review (B I1, B I2): the value is checked against its own quote; an estimate never rests on itself
    def test_a_value_must_appear_in_its_own_quote(self):
        with tempfile.TemporaryDirectory() as d:
            inf = {"id": "e01-001", "job": "e01", "claim": "est", "type": "INFERENCE", "state": "found",
                   "value": "4200000000", "inputs": ["e01-001"], "method": "estimate: skeptic"}
            run = make_run(d, {"c01": [{**row("c01-001", "K01", "BLS"), "value": "920"},
                                       {**row("c01-002", "K01", "BLS"), "value": "92"},
                                       {**row("c01-003", "K01", "BLS"), "value": "~920"},
                                       {**row("c01-004", "K01", "BLS"), "value": 0.92}],
                               "e01": [inf]})
            merge.merge(run)
            rejected = [r["id"] for r in json.loads((run / "verification" / "rejects.json").read_text())]
            self.assertEqual(rejected, ["c01-001", "c01-003", "c01-004", "e01-001"])  # 0.92: nothing names a % scale

    # final review (B I4): Campaign's majority of three adjudicators is two votes, never one
    def test_campaign_lifts_a_refuted_row_only_on_two_adjudicator_votes(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {}, verdicts=[{"id": "c01-001", "lens": "contrary", "verdict": "contradicted"}])
            (run / "jobs").mkdir()
            (run / "plan.json").write_text(json.dumps({"tier": "campaign"}))

            def adjudicator(j, verdict):
                (run / "jobs" / f"{j}.json").write_text(json.dumps({"type": "verify", "claims": ["c01-001"], "lenses": ["adjudicate"]}))
                (run / "verification" / f"{j}.verdicts.jsonl").write_text(
                    json.dumps({"id": "c01-001", "lens": "adjudicate", "verdict": verdict}) + "\n")

            adjudicator("v02", "supported")  # the other two abstain (a blocked page) or failed
            adjudicator("v03", "unverified")
            self.assertEqual(merge.verdicts(run)["c01-001"], "contradicted")
            adjudicator("v04", "partial")
            self.assertEqual(merge.verdicts(run)["c01-001"], "contradicted")  # 1-1: no majority to lift it
            adjudicator("v03", "supported")
            self.assertEqual(merge.verdicts(run)["c01-001"], "supported")
            (run / "plan.json").write_text(json.dumps({"tier": "deep"}))  # Deep runs one adjudicator: it decides
            for j in ("v03", "v04"):
                (run / "verification" / f"{j}.verdicts.jsonl").unlink()
            self.assertEqual(merge.verdicts(run)["c01-001"], "supported")

    # final review (C I3): the estimator lists usable facts through a script the allow rules cover
    def test_usable_facts_lists_only_usable_fact_rows(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [{**row("c01-001", "K01", "BLS"), "value": "92"}, row("c01-002", "K01", "BLS", typ="CLAIM"),
                                       row("c01-003", "K01", "BLS", quote="not there")],
                               "c02": [row("c02-001", "K02", "Census")]},
                           verdicts=[{"id": "c02-001", "lens": "contrary", "verdict": "contradicted"}])
            merge.merge(run)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                merge.main([str(run), "--usable-facts"])
            self.assertEqual(out.getvalue().splitlines(), ["c01-001\tK01\tc\t92\t"])

    # Task 10 review (C1): the estimator has web tools, so its outside view lists external rows only
    def test_usable_facts_leaves_out_internal_rows(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import analysis_fixture as fx
        with tempfile.TemporaryDirectory() as d:
            ids = [line.split("\t")[0] for line in merge.usable_facts(fx.make_run(d))]
            self.assertIn("c01-001", ids)
            self.assertNotIn("d01-001", ids)

    # re-review (B): Spanish and PR sources write decimal commas and space-grouped thousands
    def test_values_match_decimal_commas_and_spaced_thousands(self):
        for value, quote in ((12.5, "creció 12,5% en 2024"), (33.6, "$33,6 millones"), (33600000, "$33,6 millones"),
                             (1234567, "1 234 567 habitantes"), (1234567, "1\u00a0234\u00a0567"), (1234.5, "1.234,5 dólares"),
                             (1234, "1,234 firms")):
            self.assertTrue(merge.value_in_quote({"value": value, "quote": quote}), (value, quote))
        for value, quote in ((125, "creció 12,5%"), (24123, "in 2024 123 firms")):
            self.assertFalse(merge.value_in_quote({"value": value, "quote": quote}), (value, quote))
        nums = merge.quote_numbers("1,234 firms")  # US style: a 3-digit group after the comma is thousands, never 1.234
        self.assertEqual((1234.0 in nums, 1.234 in nums), (True, False))

    # re-review (B): an INFERENCE row written straight into a collect shard is never citable
    def test_an_inference_row_in_a_collect_shard_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            inf = {"id": "c01-002", "job": "c01", "claim": "size", "type": "INFERENCE", "state": "found",
                   "value": "9.9", "inputs": ["c01-001"], "method": "my guess"}
            run = make_run(d, {"c01": [row("c01-001", "K01", "BLS"), inf]})
            merge.merge(run)
            self.assertEqual([r["id"] for r in json.loads((run / "verification" / "rejects.json").read_text())], ["c01-002"])

    # re-review (B): a scale other than x1 needs the unit or the quote to name it; percent needs a % somewhere
    def test_a_scale_must_be_named_by_the_unit_or_the_quote(self):
        ok = [(15417, "USD thousands", "15,417"), (15417000, "USD", "Annual payroll 15,417 (in thousands)"),
              (33.6, "USD millions", "$33,6 millones"), (33600000, "USD", "$33,6 millones"),
              (0.125, "", "creció 12,5%"), (0.125, "share", "creció 12,5"), (4.2e9, "USD", "$4,2 mil millones"),
              (12.5, "%", "a share of 0.125")]
        refused = [(1.234, "firms", "1,234 firms"), (0.125, "firms", "creció 12,5"), (1234000, "firms", "1,234 firms"),
                   (0.92, "", "92 establishments")]
        for v, unit, q in ok:
            self.assertTrue(merge.value_in_quote({"value": v, "unit": unit, "quote": q}), (v, unit, q))
        for v, unit, q in refused:
            self.assertFalse(merge.value_in_quote({"value": v, "unit": unit, "quote": q}), (v, unit, q))

    def test_merge_summary_counts_verdicts_and_searches(self):  # B F7: the Method cites these as [run:...]
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d, {"c01": [row("c01-001", "K01", "bls"), row("c01-002", "K01", "census")]},
                           verdicts=[{"id": "c01-001", "lens": "refetch", "verdict": "supported"}])
            (run / "searchlog").mkdir()
            (run / "searchlog" / "c01.tsv").write_text("tool\tlang\tquery\tresults\tkept\n"
                                                       "websearch\ten\tq1\t10\t2\nfirecrawl\tes\tq2\t5\t1\n")
            s = merge.merge(run)
            self.assertEqual((s["verification"]["supported"], s["verification"]["unverified"], s["searches"]), (1, 1, 2))

    def test_the_ledger_keeps_routes_and_searches(self):  # B M4: blocked rows lost their routes in ledger.csv
        with tempfile.TemporaryDirectory() as d:
            blocked = {"id": "c22-071", "job": "c22", "item": "K01", "claim": "c", "type": "FACT", "state": "blocked",
                       "url": "https://crim.pr.gov/a", "routes": ["curl 403", "jina 429"]}
            missing = {"id": "c22-072", "job": "c22", "item": "K01", "claim": "c", "type": "UNKNOWN",
                       "state": "not_found", "searches": ["crim parcel api", "crim catastro"]}
            run = make_run(d, {"c22": [blocked, missing]})
            merge.merge(run)
            with (run / "ledger.csv").open(encoding="utf-8") as f:
                led = {r["id"]: r for r in csv.DictReader(f)}
            self.assertEqual((led["c22-071"]["routes"], led["c22-072"]["searches"]),
                             ("curl 403;jina 429", "crim parcel api;crim catastro"))

if __name__ == "__main__":
    unittest.main()
