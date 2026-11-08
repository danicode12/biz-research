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
import citecheck


def make_run(d):
    run = Path(d) / "run"
    (run / "sources").mkdir(parents=True)
    (run / "verification").mkdir()
    with (run / "ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "state", "url"])
        w.writeheader()
        w.writerow({"id": "c01-001", "state": "found", "url": "https://a.example/1"})
        w.writerow({"id": "c01-002", "state": "found", "url": "https://guessed.example/2"})
        w.writerow({"id": "c01-003", "state": "not_found", "url": ""})
        w.writerow({"id": "d01-001", "state": "found", "url": "https://api.keyed.example/x?series_id=1"})
    (run / "sources" / "index.jsonl").write_text(json.dumps({"url": "https://a.example/1"}) + "\n")
    return run


class CitecheckTest(unittest.TestCase):
    def test_offline_flags_unfetched_urls(self):
        with tempfile.TemporaryDirectory() as d:
            out = citecheck.citecheck(make_run(d), offline=True)
            self.assertEqual(out["urls"], 2)
            self.assertEqual(out["unfetched"], ["https://guessed.example/2"])

    def test_datapull_rows_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotIn("https://api.keyed.example/x?series_id=1", citecheck.cited_urls(make_run(d)))

    def test_blocked_statuses_are_unknown_not_dead(self):
        codes = {"https://a.example/1": 404, "https://guessed.example/2": 403}
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(citecheck, "check_url", side_effect=lambda u: {
                    "url": u, "status": codes[u], "live": False, "wayback": None}):
                out = citecheck.citecheck(make_run(d))
            self.assertEqual(out["dead_without_archive"], ["https://a.example/1"])
            self.assertEqual(out["unknown"], ["https://guessed.example/2"])
            for s in (0, 401, 429, 999):
                self.assertIn(s, citecheck.UNKNOWN_STATUS)

    def test_live_check_skips_cached_and_verifier_confirmed_urls(self):
        # Task 23: a serial live re-check of every cited URL after every collect wave took 51 of 55 idle minutes, and
        # 35 of the 41 URLs the memo called unconfirmed had been re-opened successfully by a verifier
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with (run / "ledger.csv").open("a", newline="") as f:
                csv.DictWriter(f, fieldnames=["id", "state", "url"]).writerow(
                    {"id": "c02-001", "state": "found", "url": "https://sec.example/10k"})
            (run / "verification" / "v01.verdicts.jsonl").write_text(
                json.dumps({"id": "c02-001", "lens": "refetch", "verdict": "supported"}) + "\n")
            (run / "verification" / "citecheck.json").write_text(json.dumps({"results": [
                {"url": "https://a.example/1", "status": 200, "live": True, "wayback": None}]}))
            calls = []
            with mock.patch.object(citecheck, "check_url", side_effect=lambda u: calls.append(u) or
                                   {"url": u, "status": 403, "live": False, "wayback": None}):
                out = citecheck.citecheck(run)
            self.assertEqual(calls, ["https://guessed.example/2"])  # only the URL nothing confirmed yet
            self.assertEqual(out["unknown"], ["https://guessed.example/2"])
            confirmed = {r["url"]: r for r in out["results"]}["https://sec.example/10k"]
            self.assertTrue(confirmed["live"])
            self.assertEqual(len(out["results"]), 3)  # the cached and confirmed results are kept
            with mock.patch.object(citecheck, "check_url", side_effect=AssertionError("offline must not fetch")):
                citecheck.citecheck(run, offline=True)  # a later wave's offline check keeps them for the next live one
            kept = json.loads((run / "verification" / "citecheck.json").read_text())["results"]
            self.assertEqual(len(kept), 2)  # the live and the confirmed URL; the refused one is checked again next time

    def test_only_live_results_are_cached_and_an_archive_refetch_confirms_nothing(self):
        # part-1 review: a 429 or a timeout was cached for good; a verifier's Wayback refetch counted as the URL live
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with (run / "ledger.csv").open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["id", "state", "url", "route"])
                w.writeheader()
                w.writerows([{"id": "c01-001", "state": "found", "url": "https://a.example/1", "route": "curl"},
                             {"id": "c01-002", "state": "found", "url": "https://gone.example/2", "route": "wayback"},
                             {"id": "c01-003", "state": "found", "url": "https://ok.example/3", "route": "curl"}])
            (run / "verification" / "v01.verdicts.jsonl").write_text("".join(json.dumps(
                {"id": i, "lens": "refetch", "verdict": "supported"}) + "\n" for i in ("c01-002", "c01-003")))
            (run / "verification" / "citecheck.json").write_text(json.dumps({"results": [
                {"url": "https://a.example/1", "status": 429, "live": False, "wayback": None}]}))
            calls = []
            with mock.patch.object(citecheck, "check_url", side_effect=lambda u: calls.append(u) or
                                   {"url": u, "status": 200, "live": True, "wayback": None}):
                citecheck.citecheck(run)
                self.assertEqual(sorted(calls), ["https://a.example/1", "https://gone.example/2"])
                out = citecheck.citecheck(run, offline=True)  # a later wave: confirmations apply offline too
            self.assertEqual(sorted(r["url"] for r in out["results"]),
                             ["https://a.example/1", "https://gone.example/2", "https://ok.example/3"])

    def test_a_malformed_url_is_reported_not_a_crash(self):
        # Task 23: a cited "URL" with spaces raised InvalidURL and stopped the whole citation check
        bad = ["https://a.example/two words", "ArcGIS REST query of USA Structures"]
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            with (run / "ledger.csv").open("w", newline="") as f:  # only the bad URLs: both fail before any connection
                w = csv.DictWriter(f, fieldnames=["id", "state", "url"])
                w.writeheader()
                w.writerows({"id": f"c01-00{i}", "state": "found", "url": u} for i, u in enumerate(bad, 1))
            with mock.patch.object(citecheck, "wayback", return_value=None):
                out = citecheck.citecheck(run)
            self.assertEqual([r["status"] for r in out["results"]], [0, 0])
            self.assertEqual(sorted(out["unknown"]), sorted(bad))
            self.assertEqual(sorted(out["unfetched"]), sorted(bad))

    def test_dead_url_gets_wayback(self):
        res = citecheck.check_url("https://x.example", get=lambda u, timeout: (404, "", ""),
                                  archive=lambda u: "https://web.archive.org/web/1/x")
        self.assertEqual(res, {"url": "https://x.example", "status": 404, "live": False,
                               "wayback": "https://web.archive.org/web/1/x"})

    def test_live_url_skips_wayback(self):
        res = citecheck.check_url("https://x.example", get=lambda u, timeout: (200, "ok", ""),
                                  archive=lambda u: self.fail("should not call archive"))
        self.assertTrue(res["live"])
        self.assertIsNone(res["wayback"])

    def test_unknown_urls_do_not_fail_the_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(d)
            (run / "sources" / "index.jsonl").write_text(
                json.dumps({"url": "https://a.example/1"}) + "\n" + json.dumps({"url": "https://guessed.example/2"}) + "\n")
            refused = lambda u: {"url": u, "status": 403, "live": False, "wayback": None}  # noqa: E731
            with mock.patch.object(citecheck, "check_url", side_effect=refused), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                citecheck.main([str(run)])
            self.assertEqual(cm.exception.code, 0)
            out = json.loads((run / "verification" / "citecheck.json").read_text())
            self.assertEqual(len(out["unknown"]), 2)


if __name__ == "__main__":
    unittest.main()
