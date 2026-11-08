import csv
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


if __name__ == "__main__":
    unittest.main()
