import csv
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import resolve

ROWS = [{"id": "d01-001", "value": "92", "quote": '"72000","5","561710","58","0","2025","1","",92,382'},
        {"id": "d02-003", "value": "15417", "quote": '["90","633","15417"', "unit": "USD thousands"},
        {"id": "calc-001", "value": "0.0612", "quote": ""}]


def check(md, extra=()):
    with tempfile.TemporaryDirectory() as d:
        run = Path(d) / "run"
        run.mkdir()
        with (run / "ledger.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "value", "quote", "quote_ok", "verification", "inputs", "state", "unit"])
            w.writeheader()
            w.writerows(list(ROWS) + list(extra))
        (run / "memo.md").write_text(md)
        return resolve.resolve(run, run / "memo.md")


def ledger_run(d, extra=()):
    run = Path(d) / "run"
    run.mkdir()
    with (run / "ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "value", "quote", "quote_ok", "verification", "inputs", "state", "unit"])
        w.writeheader()
        w.writerows(list(ROWS) + list(extra))
    return run

class ResolveTest(unittest.TestCase):
    def test_a_bare_scale_letter_in_a_quote_counts_only_after_a_digit(self):
        # "Form 10-K" or "Class B" must not unlock x10^3 / x10^9; "$15K", "1.2M", "3 B" do; a unit's bare letter still does
        self.assertEqual(resolve.named_scales("firms", "Form 10-K lists 1,234 firms"), set())
        self.assertEqual(resolve.named_scales("shares", "Class B shares: 2"), set())
        self.assertEqual(resolve.named_scales("USD", "revenue of $15K"), {1e3})
        self.assertEqual(resolve.named_scales("USD", "sales hit 1.2M"), {1e6})
        self.assertEqual(resolve.named_scales("USD", "about 3 B in deposits"), {1e9})
        self.assertEqual(resolve.named_scales("USD K", "15,417"), {1e3})
        self.assertEqual(resolve.named_scales("USD", "$33,6 millones"), {1e6})

    def test_a_red_team_check_with_usable_rows_must_be_cited(self):
        # Task 23: 81 verified rows from the red team's 5 checks reached the ledger and the memo used none of them
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            (run / "jobs").mkdir(parents=True)
            for j, key in (("c37", "redteam:r01:1"), ("c38", "redteam:r01:2"), ("c39", "redteam:r01:3"), ("c05", "K03:es")):
                (run / "jobs" / f"{j}.json").write_text(f'{{"key": "{key}", "question": "check {j}"}}')
            with (run / "ledger.csv").open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["id", "value", "quote", "quote_ok", "verification", "state"])
                w.writeheader()
                w.writerows([{"id": "c37-001", "quote_ok": "True", "verification": "supported", "state": "found"},
                             {"id": "c38-001", "quote_ok": "True", "verification": "supported", "state": "found"},
                             {"id": "c39-001", "quote_ok": "True", "verification": "contradicted", "state": "found"},
                             {"id": "c05-001", "quote_ok": "True", "verification": "supported", "state": "found"}])
            memo = run / "memo.md"
            memo.write_text("The pool was extended [c38-001].\n")
            r = resolve.resolve(run, memo)
            self.assertEqual([u["job"] for u in r["unused_checks"]], ["c37"])  # c39 found nothing usable; c05 is no check
            self.assertFalse(r["clean"])
            self.assertTrue(resolve.resolve(run, memo, checks=False)["clean"])  # e.g. the owner brief
            memo.write_text("The pool was extended [c38-001].\n\nFederal awards are small and frequent [c37-001].\n")
            self.assertTrue(resolve.resolve(run, memo)["clean"])

    def test_unit_labels_are_no_quantity_in_words(self):
        # final code review (M1): Census receipts are in $1,000s, and memos say so
        for label in ("| Year | Receipts (USD thousands) | IDs |", "reported in thousands of dollars", "$ millions"):
            self.assertEqual(resolve.word_numbers(label), [], label)
        self.assertEqual(resolve.word_numbers("thousands of homes; roughly twelve hundred rows"),
                         ["thousands", "roughly twelve hundred"])

    def test_clean_memo(self):
        md = ("# Pest control in PR (2025)\n\nThere were 92 establishments in 2025 Q1 [d01-001].\n\n"
              "Annual payroll was about $15.4M [d02-003]. Growth ran 6.1% a year [calc-001].\n\n"
              "Growth will continue: likely (55–80%), ~70%. See https://data.bls.gov/cew/data/api/2025/1/x.\n\n"
              "1. Checklist K01 is met.")
        self.assertTrue(check(md)["clean"], check(md))

    def test_uncited_number(self):
        r = check("About 600 firms operate on the island.")
        self.assertEqual([u["number"] for u in r["uncited"]], ["600"])
        self.assertFalse(r["clean"])

    def test_dangling_id(self):
        self.assertEqual(check("Count is 92 [d09-001].")["dangling"], ["d09-001"])

    def test_mismatched_number(self):
        r = check("There were 95 establishments [d01-001].")
        self.assertEqual([m["number"] for m in r["mismatched"]], ["95"])

    def test_four_digit_calc_ids_resolve(self):
        # Campaign run 2026-11-10: the model passed 1,000 calc rows, and every calc-1000+ ID was reported dangling
        row = {"id": "calc-1234", "value": "8.17", "quote": "", "quote_ok": "True", "verification": "unverified",
               "inputs": "d01-001", "state": "found", "unit": "USD million"}
        r = check("2028 operating profit is $8.17M [calc-1234].", [row])
        self.assertEqual(r["dangling"], [])
        self.assertTrue(r["clean"], r)

    def test_malformed_ids_are_dangling(self):
        self.assertEqual(check("Firms grew [d01-0011].")["dangling"], ["d01-0011"])
        self.assertEqual(check("95 [d01-001; D02-001]")["dangling"], ["d02-001"])

    def test_scale_depends_on_number_form(self):
        x1 = {"id": "x01-001", "value": "0.0612", "quote": ""}
        x2 = {"id": "x02-001", "value": "1.2", "quote": "", "unit": "USD billion"}
        r = check("Growth 61% [x01-001]", [x1])
        self.assertEqual([m["number"] for m in r["mismatched"]], ["61%"])
        r = check("Count 9,200 [d01-001]")
        self.assertEqual([m["number"] for m in r["mismatched"]], ["9,200"])
        self.assertTrue(check("Revenue $1.2B [x02-001]", [x2])["clean"])

    def test_dates_not_flagged(self):
        self.assertTrue(check("On September 12, 2026 there were 92 establishments [d01-001].")["clean"])
        self.assertTrue(check("El 12 de septiembre de 2026 había 92 [d01-001].")["clean"])

    def test_judgment_numbers_listed_not_blocked(self):
        r = check("Base case: growth of 2–3% a year [J] because permits are flat [d01-001].")
        self.assertTrue(r["clean"], r)
        self.assertEqual([j["number"] for j in r["judgments"]], ["2–3%"])

    def test_unmarked_number_still_uncited(self):
        r = check("Threshold 85 with no citation.")
        self.assertEqual([u["number"] for u in r["uncited"]], ["85"])
        self.assertEqual(r["judgments"], [])

    def test_judgment_threshold_in_table(self):
        md = "| Indicator | Threshold | Source | Review |\n|---|---|---|---|\n| QCEW establishments | below 85 [J] | [d01-001] | 2027-06 |"
        r = check(md)
        self.assertTrue(r["clean"], r)
        self.assertEqual([j["number"] for j in r["judgments"]], ["85"])
        self.assertTrue(r["judgments"][0]["text"].startswith("| QCEW establishments"), r)  # the row, not the header

    def test_judgment_after_citation_never_records_the_citation(self):
        r = check("There were 92 establishments [d01-001] [J].")
        self.assertEqual(r["judgments"], [])
        self.assertTrue(r["clean"], r)

    def test_rejected_or_refuted_rows_are_unusable(self):
        bad = [{"id": "c01-003", "value": "5000", "quote": "there are 5000 firms", "quote_ok": "False"},
               {"id": "c01-001", "value": "92", "quote": "92", "quote_ok": "True", "verification": "contradicted"}]
        r = check("There are 5,000 firms [c01-003]. There were 92 establishments [c01-001].", bad)
        self.assertEqual(r["unusable"], ["c01-001", "c01-003"])
        self.assertFalse(r["clean"])

    def test_calc_on_unusable_input_is_unusable(self):
        extra = [{"id": "c01-001", "value": "92", "quote": "92", "verification": "unsupported"},
                 {"id": "calc-002", "value": "1.5", "quote_ok": "True", "inputs": "c01-001"},
                 {"id": "calc-003", "value": "3", "quote_ok": "True", "inputs": "calc-002,d01-001"}]
        r = check("Ratio 3 [calc-003].", extra)
        self.assertEqual(r["unusable"], ["calc-003"])
        self.assertTrue(check("Growth ran 6.1% a year [calc-001].")["clean"])

    def test_each_table_row_is_checked_on_its_own(self):
        swapped = ("| Measure | Value | Source |\n|---|---|---|\n"
                   "| Employees | 92 | [d02-003] |\n| Establishments | 633 | [d01-001] |")
        self.assertEqual([m["number"] for m in check(swapped)["mismatched"]], ["92", "633"])
        r = check("| Year | Establishments | Source |\n|---|---|---|\n| 2025 | 92 | [d01-001] |\n| 2022 | 90 | |")
        self.assertEqual(([u["number"] for u in r["uncited"]], r["mismatched"]), (["90"], []))


    # final review (B I1): a lookup that found nothing backs no number; a row resting on itself rests on nothing
    def test_rows_that_found_nothing_back_no_number(self):
        extra = [{"id": "c01-004", "value": "4.2", "quote": "", "state": "blocked"},
                 {"id": "c01-005", "value": "37", "quote": "", "state": "not_found"},
                 {"id": "calc-004", "value": "155.4", "quote_ok": "True", "inputs": "c01-004,c01-005"}]
        r = check("The market is $4.2 billion [c01-004].\n\nShare is 37% [c01-005].\n\nProduct 155.4 [calc-004].", extra)
        self.assertEqual((len(r["mismatched"]), r["unusable"]), (2, ["calc-004"]))
        self.assertTrue(check("No public figure exists [c01-005].", extra)["clean"])  # an abstention may cite it

    def test_a_row_that_rests_on_itself_is_unusable(self):
        extra = [{"id": "e01-001", "value": "4200000000", "quote_ok": "True", "inputs": "e01-001"},
                 {"id": "e02-001", "value": "3900000000", "quote_ok": "True", "inputs": "e03-001"},
                 {"id": "e03-001", "value": "3900000000", "quote_ok": "True", "inputs": "e02-001"}]
        r = check("It is $4.2 billion [e01-001] or $3.9 billion [e02-001].", extra)
        self.assertEqual(r["unusable"], ["e01-001", "e02-001"])

    # re-review: the delivery gate reads a Spanish quote's "12,5%" as 12.5, never 125 (merge's rule, shared)
    def test_quote_numbers_use_the_decimal_comma_rule(self):
        es = [{"id": "c05-001", "value": "12.5", "quote": "El mercado creció 12,5% en 2024"},
              {"id": "c06-001", "value": "1234", "quote": "There are 1,234 firms"}]
        r = check("The market grew 125% [c05-001].", es)
        self.assertEqual([m["number"] for m in r["mismatched"]], ["125%"])
        self.assertTrue(check("The market grew 12.5% [c05-001].", es)["clean"])
        self.assertTrue(check("There are 1,234 firms [c06-001].", es)["clean"])

    # re-review (B): the gate scales a cited row by 10^3, 10^6 or 10^9 only when its unit or quote names that scale
    def test_a_memo_scale_needs_the_row_to_name_it(self):
        named = [{"id": "c07-001", "value": "15417", "quote": "15,417", "unit": "USD thousands"},
                 {"id": "c09-001", "value": "15417", "quote": "15,417", "unit": "USD"}]
        self.assertTrue(check("Payroll was $15.4M [c07-001].", named)["clean"])
        self.assertFalse(check("Payroll was $15.4M [c09-001].", named)["clean"])  # nothing says thousands
        self.assertFalse(check("Revenue $1.2B [x03-001]", [{"id": "x03-001", "value": "1.2", "quote": ""}])["clean"])

    # B F7: the Method's counts were uncited words; run statistics are now citable and checked
    def test_run_statistics_are_citable(self):
        with tempfile.TemporaryDirectory() as d:
            run = ledger_run(d)
            (run / "verification").mkdir()
            (run / "verification" / "merge-summary.json").write_text(json.dumps({
                "rows": 1240, "found": 1000, "verification": {"supported": 893, "partial": 77, "unverified": 267},
                "searches": 412, "source_mix": {"by_reliability": {"A": 580, "B": 420, "?": 3}, "top_origin_share": 0.107}}))
            (run / "verification" / "citecheck.json").write_text(json.dumps(
                {"urls": 348, "unknown": ["u1", "u2"], "unfetched": [], "dead_without_archive": []}))
            (run / "coverage.json").write_text(json.dumps([  # M4: deliverable items are never "items met" by evidence
                {"item": "K01", "mandatory": True, "met": False}, {"item": "K03", "mandatory": True, "met": True},
                {"item": "K04", "mandatory": True, "met": False}, {"item": "K10", "kind": "deliverable", "met": False}]))
            stats = resolve.run_stats(run)
            self.assertEqual((stats["verified_supported"], stats["citecheck_unknown"], stats["citecheck_urls"]), (893, 2, 348))
            self.assertEqual((stats["evidence_items_met"], stats["evidence_items_total"], "items_met" in stats), (1, 2, False))
            self.assertAlmostEqual(stats["reliability_a_share"], 580 / 1003)
            memo = run / "memo.md"
            memo.write_text("Of 1,240 ledger rows [run:rows], 893 were supported [run:verified_supported]; 58% of found "
                            "rows are A-grade [run:reliability_a_share], and the top origin holds 11% [run:top_origin_share].\n")
            self.assertTrue(resolve.resolve(run, memo)["clean"], resolve.resolve(run, memo))
            memo.write_text("About 900 rows were supported [run:verified_supported].\n\nWe ran 412 searches [run:searchez].\n")
            r = resolve.resolve(run, memo)
            self.assertEqual(([m["number"] for m in r["mismatched"]], r["dangling"]), (["900"], ["run:searchez"]))
            self.assertEqual(resolve.resolve(run, memo, brief=True)["mismatched"], [])  # the brief may round

    # Runs 2026-11-25 (4 runs): §4.3's verify wave after the draft moved run:verified_* and the Method came back mismatched
    def test_run_statistics_resolve_against_the_latest_write_jobs_snapshot(self):
        import jobs
        with tempfile.TemporaryDirectory() as d:
            run = ledger_run(d)
            (run / "verification").mkdir()
            ms = run / "verification" / "merge-summary.json"
            ms.write_text(json.dumps({"rows": 1240, "verification": {"supported": 893}}))
            memo = run / "memo.md"
            memo.write_text("893 rows were supported [run:verified_supported].\n")
            self.assertTrue(resolve.resolve(run, memo)["clean"])  # no write job yet: the live statistics
            w = jobs.new_job(run, "write", {"deliverable": "memo.md"})
            snap = json.loads((run / "verification" / f"stats-at-write-{w}.json").read_text())
            self.assertEqual((snap["verified_supported"], snap["rows"]), (893, 1240))
            ms.write_text(json.dumps({"rows": 1240, "verification": {"supported": 894}}))  # a verdict after the write
            self.assertTrue(resolve.resolve(run, memo)["clean"], resolve.resolve(run, memo))  # still resolves
            self.assertEqual(resolve.run_stats(run)["verified_supported"], 893)  # --stats shows what resolve checks
            memo.write_text("900 rows were supported [run:verified_supported].\n")
            self.assertEqual([m["number"] for m in resolve.resolve(run, memo)["mismatched"]], ["900"])  # wrong still fails
            w2 = jobs.new_job(run, "write", {"deliverable": "memo.md"})  # a fix round snapshots again: the latest wins
            self.assertEqual((w2, resolve.run_stats(run)["verified_supported"]), ("w02", 894))
            (run / "verification" / f"stats-at-write-{w2}.json").unlink()  # no snapshot of the latest: live stats
            ms.write_text(json.dumps({"rows": 1240, "verification": {"supported": 900}}))
            self.assertTrue(resolve.resolve(run, memo)["clean"])

    # B F7: "about eight federal termite awards" passed resolve with no ID
    def test_spelled_out_quantities_need_a_citation(self):
        r = check("There were about eight federal termite awards.\n\n"
                  "Of roughly twelve hundred rows, a dozen were refuted.\n\nTwo methods agree, and one lever matters.")
        self.assertEqual([u["number"] for u in r["uncited"]], ["about eight", "roughly twelve hundred", "dozen"])
        self.assertFalse(check("There were about eight awards [d01-001].")["clean"])  # words are never matched to a row
        self.assertTrue(check("There were 92 awards [d01-001].")["clean"])
        self.assertEqual(resolve.word_numbers("Payroll was $4.2 million, 3 thousand jobs, twenty-five firms."), ["twenty-five"])
        self.assertEqual(resolve.word_numbers("hundreds of contracts; findings six and eight"), ["hundreds"])

    # A F9: the owner brief cites by footnote and may round; resolve still checks every number, and against the memo
    def test_the_owner_brief_cites_by_footnote_and_may_round(self):
        with tempfile.TemporaryDirectory() as d:
            run = ledger_run(d)
            (run / "memo.md").write_text("There were 92 establishments [d01-001]. Growth ran 6.1% a year [calc-001].\n")
            brief = run / "brief.md"
            brief.write_text("There are about 90 pest-control establishments.[^1]\n\nGrowth runs about 6% a year.[^2]\n\n"
                             "[^1]: Census, 2025 [d01-001]\n[^2]: [calc-001]\n")
            self.assertTrue(resolve.resolve(run, brief, brief=True)["clean"], resolve.resolve(run, brief, brief=True))
            self.assertEqual([m["number"] for m in resolve.resolve(run, brief)["mismatched"]], ["90"])  # the memo is exact
            brief.write_text("Growth runs about 10% a year.[^1]\n\n[^1]: [calc-001]\n")  # C1: a round number is no licence
            self.assertEqual([m["number"] for m in resolve.resolve(run, brief, brief=True)["mismatched"]], ["10%"])
            brief.write_text("Firms abound.[^1]\n\n[^1]: Census counted 4,500 firms [d01-001]\n")  # I2: definitions count
            self.assertEqual([m["number"] for m in resolve.resolve(run, brief, brief=True)["mismatched"]], ["4,500"])
            (run / "memo.md").write_text("There were 92 establishments [d01-001].\n")
            brief.write_text("Growth runs about 6% a year.[^1]\n\n[^1]: [calc-001]\n")
            self.assertEqual(resolve.resolve(run, brief, brief=True)["not_in_memo"], ["calc-001"])  # I2: the memo lacks it
            brief.write_text("There are 90 establishments.[^9]\n")
            self.assertEqual(resolve.resolve(run, brief, brief=True)["dangling"], ["^9"])

    # A F12: a fact the owner stated in the interview cites [brief], and its number must be in BRIEF.md
    def test_owner_facts_cite_the_brief(self):
        with tempfile.TemporaryDirectory() as d:
            run = ledger_run(d)
            (run / "BRIEF.md").write_text("- **Question(s):** I hear the market is about $5 million\n"
                                          "- **Owner facts:** 12 commercial accounts, 3 crews, at most $50,000 to invest\n")
            memo = run / "memo.md"
            memo.write_text("The owner already serves 12 commercial accounts with 3 crews [brief].\n")
            self.assertTrue(resolve.resolve(run, memo)["clean"], resolve.resolve(run, memo))
            memo.write_text("The owner already serves 14 commercial accounts [brief].\n")
            self.assertEqual([m["number"] for m in resolve.resolve(run, memo)["mismatched"]], ["14"])
            memo.write_text("The market is about $5 million [brief].\n")  # the owner's guess is no source
            self.assertEqual([m["number"] for m in resolve.resolve(run, memo)["mismatched"]], ["$5 million"])
            (run / "BRIEF.md").unlink()
            self.assertIn("brief", resolve.resolve(run, memo)["dangling"])

if __name__ == "__main__":
    unittest.main()


def _led(*rows):
    return {r["id"]: {"quote_ok": "True", "state": "found", **r} for r in rows}


class UnusableGraphTest(unittest.TestCase):
    def test_a_cycle_of_calcs_is_unusable_both_ways(self):
        led = _led({"id": "calc-001", "inputs": "calc-002"}, {"id": "calc-002", "inputs": "calc-001"})
        self.assertEqual([resolve.unusable(led, i) for i in led], [True, True])

    def test_a_diamond_is_unusable_only_through_a_bad_base(self):
        rows = [{"id": "calc-001", "inputs": "c01-001"}, {"id": "calc-002", "inputs": "c01-001"},
                {"id": "calc-003", "inputs": "calc-001,calc-002"}]
        ok = _led({"id": "c01-001"}, *rows)
        self.assertEqual([resolve.unusable(ok, i) for i in ok], [False] * 4)
        bad = _led({"id": "c01-001", "verification": "contradicted"}, *rows)
        self.assertEqual([resolve.unusable(bad, i) for i in bad], [True] * 4)

    def test_a_found_nothing_input_breaks_the_calc_not_itself(self):
        led = _led({"id": "c01-001", "state": "not_found"}, {"id": "calc-001", "inputs": "c01-001"})
        self.assertEqual((resolve.unusable(led, "c01-001"), resolve.unusable(led, "calc-001")), (False, True))

    def test_shared_memo_never_changes_an_answer(self):
        led = _led({"id": "c01-001", "state": "blocked"}, {"id": "calc-001", "inputs": "calc-002"},
                   {"id": "calc-002", "inputs": "calc-001"}, {"id": "calc-003", "inputs": "c01-001"},
                   {"id": "c01-002"}, {"id": "calc-004", "inputs": "c01-002"})
        memo = {}
        self.assertEqual([resolve.unusable(led, i, memo=memo) for i in led],
                         [resolve.unusable(led, i) for i in led])

    def test_layered_calcs_are_linear_not_exponential(self):
        # 40 layers x 2 rows, each resting on both rows of the layer below: 2^40 paths for a per-path walk
        rows = [{"id": "c01-001"}, {"id": "c01-002"}]
        for n in range(1, 41):
            prev = [r["id"] for r in rows[-2:]]
            rows += [{"id": f"calc-{2 * n - 1:03d}", "inputs": ",".join(prev)},
                     {"id": f"calc-{2 * n:03d}", "inputs": ",".join(prev)}]
        led = _led(*rows)
        t = time.perf_counter()
        self.assertFalse(resolve.unusable(led, rows[-1]["id"]))
        self.assertLess(time.perf_counter() - t, 1.0)
        t, memo = time.perf_counter(), {}
        self.assertFalse(any(resolve.unusable(led, i, memo=memo) for i in led))
        self.assertLess(time.perf_counter() - t, 1.0)
