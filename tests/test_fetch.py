import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
import fetch


class FetchTest(unittest.TestCase):
    def test_html_to_text_drops_scripts(self):
        html = ("<html><head><style>x{}</style><script>var a=1</script></head>"
                "<body><h1>Title</h1><p>Hello <b>world</b></p></body></html>")
        self.assertEqual(fetch.html_to_text(html), "Title\nHello world")

    def test_block_detection(self):
        self.assertTrue(fetch.looks_blocked(403, "x" * 1000))
        self.assertTrue(fetch.looks_blocked(200, "Just a moment..." + "x" * 1000))
        self.assertTrue(fetch.looks_blocked(200, "short"))
        self.assertTrue(fetch.looks_blocked(200, "Warning: Target URL returned error 403" + "x" * 1000))
        self.assertFalse(fetch.looks_blocked(200, "real content " * 100))

    def test_ladder_falls_through_and_saves(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            fns = {"curl": lambda u: (403, "Access Denied"),
                   "jina": lambda u: (200, "Body text " * 100),
                   "wayback": lambda u: (200, "never reached " * 100)}
            res = fetch.fetch(run, "c01", "https://e.com/p", ("curl", "jina", "wayback"), fns)
            self.assertTrue(res["ok"])
            self.assertEqual(res["rung"], "jina")
            self.assertEqual(res["tried"], [{"rung": "curl", "status": 403}])
            self.assertTrue((run / res["path"]).read_text().startswith("Body text"))
            self.assertEqual(len(common.read_jsonl(run / "sources" / "index.jsonl")), 1)

    def test_all_rungs_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            fns = {r: (lambda u: (403, "Access Denied")) for r in ("curl", "jina", "wayback")}
            res = fetch.fetch(Path(d) / "run", "c01", "https://e.com/p", ("curl", "jina", "wayback"), fns)
            self.assertFalse(res["ok"])
            self.assertEqual([t["rung"] for t in res["tried"]], ["curl", "jina", "wayback"])

    def test_save_firecrawl_output(self):
        with tempfile.TemporaryDirectory() as d:
            rec = fetch.save(Path(d) / "run", "c02", "https://e.com/q", "firecrawl", "# Page\nText")
            self.assertTrue(rec["path"].startswith("sources/") and rec["path"].endswith("-firecrawl.txt"))

    def test_cli_save_refuses_block_page(self):
        import contextlib, io
        with tempfile.TemporaryDirectory() as d:
            run, tmp = Path(d) / "run", Path(d) / "out.txt"
            tmp.write_text("Pardon Our Interruption " + "x" * 600)
            args = ["save", str(run), "c01", "https://e.com/p", "--rung", "firecrawl", "--from", str(tmp)]
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                fetch.main(args)
            self.assertEqual(cm.exception.code, 1)
            self.assertEqual(list(run.glob("sources/*.txt")), [])
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                fetch.main(args + ["--force"])
            self.assertEqual(cm.exception.code, 0)
            self.assertEqual(len(list(run.glob("sources/*.txt"))), 1)

    def test_new_markers_detected(self):
        for m in ("Pardon Our Interruption", "Please verify you are human", "Checking your browser"):
            self.assertTrue(fetch.looks_blocked(200, (m + " ").ljust(1000, "x")), m)
        self.assertFalse(fetch.looks_blocked(200, "The API has a rate limit of 5 per second. " * 30))

    def test_api_key_error_pages_blocked(self):
        for m in ("Missing Key", "Invalid Key", "API key is required",
                  "A valid key must be included with each data API request."):
            self.assertTrue(fetch.looks_blocked(200, (m + " ").ljust(1000, "x")), m)

    def test_duplicate_rungs_run_once(self):
        with tempfile.TemporaryDirectory() as d:
            calls = []
            fns = {r: (lambda u, r=r: (calls.append(r), (403, "Access Denied"))[1]) for r in ("curl", "jina")}
            fetch.fetch(Path(d) / "run", "c01", "https://e.com/p", ("curl", "curl", "jina"), fns)
            self.assertEqual(calls, ["curl", "jina"])

    def test_rung_exception_continues(self):
        def boom(u):
            raise OSError("dns")
        with tempfile.TemporaryDirectory() as d:
            fns = {"curl": boom, "jina": lambda u: (200, "Body text " * 100)}
            res = fetch.fetch(Path(d) / "run", "c01", "https://e.com/p", ("curl", "jina"), fns)
            self.assertTrue(res["ok"])
            self.assertEqual(res["rung"], "jina")
            self.assertEqual(res["tried"][0]["status"], 0)
            self.assertIn("error", res["tried"][0])

    def test_same_url_two_jobs_two_files(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            a = fetch.save(run, "c01", "https://e.com/p", "curl", "one")
            b = fetch.save(run, "c02", "https://e.com/p", "curl", "two")
            self.assertNotEqual(a["path"], b["path"])
            self.assertEqual((run / a["path"]).read_text(), "one")
            self.assertEqual((run / b["path"]).read_text(), "two")

    def test_save_refuses_unsafe_job_or_rung(self):
        import contextlib, io, json
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "a" / "b" / "c" / "run"
            for job, rung in (("c01", "a/../../../../../escaped"), ("../x", "curl"), ("c01\n", "curl"),
                              ("c1", "curl"), ("c01", "Fire crawl")):
                with self.assertRaises(ValueError, msg=(job, rung)):
                    fetch.save(run, job, "https://e.com/p", rung, "text")
            src = Path(d) / "out.txt"
            src.write_text("real content " * 100)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                fetch.main(["save", str(run), "c01", "https://e.com/p", "--rung", "a/../../x", "--from", str(src)])
            self.assertEqual(cm.exception.code, 1)
            self.assertIn("rung", json.loads(out.getvalue())["reason"])
            self.assertEqual([p.name for p in Path(d).rglob("*") if p.is_file()], ["out.txt"])

    def test_binary_body_falls_through_to_jina(self):
        pdf = (200, "%PDF-1.7 " + "\ufffd" * 2000, "application/pdf")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch, "http_get", return_value=pdf):
            fns = {"curl": fetch.rung_curl, "jina": lambda u: (200, "Converted PDF text " * 50)}
            res = fetch.fetch(Path(d) / "run", "c01", "https://e.com/a.pdf", ("curl", "jina"), fns)
            self.assertEqual((res["rung"], res["tried"]), ("jina", [{"rung": "curl", "status": 415}]))
        avail = (200, '{"archived_snapshots": {"closest": {"url": "http://web.archive.org/web/20240101000000/x", '
                      '"timestamp": "20240101000000"}}}', "application/json")
        with mock.patch.object(fetch, "http_get", side_effect=[avail, pdf]):
            self.assertEqual(fetch.rung_wayback("https://e.com/a.pdf")[:2], (415, ""))
        with mock.patch.object(fetch, "http_get", return_value=(200, "a,b\n1,2\n" * 100, "text/csv; charset=utf-8")):
            self.assertEqual(fetch.rung_curl("https://e.com/a.csv")[0], 200)

    def test_get_skips_wayback_unless_asked(self):
        blocked = lambda u: (403, "Access Denied")
        fns = {"curl": blocked, "jina": blocked, "wayback": lambda u: (200, "archived text " * 100)}
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            res = fetch.fetch(run, "c01", "https://e.com/p", rung_fns=fns)
            self.assertEqual((res["ok"], [t["rung"] for t in res["tried"]]), (False, ["curl", "jina"]))
            out = io.StringIO()
            with mock.patch.dict(fetch.RUNGS, fns), contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                fetch.main(["get", str(run), "c01", "https://e.com/p"])
            self.assertEqual(cm.exception.code, 1)
            self.assertEqual([t["rung"] for t in json.loads(out.getvalue())["tried"]], ["curl", "jina"])

    def test_wayback_snapshot_records_archive_url_and_capture_time(self):
        arch = "http://web.archive.org/web/20190305123456/https://e.com/p"
        avail = (200, json.dumps({"archived_snapshots": {"closest": {"url": arch, "timestamp": "20190305123456"}}}),
                 "application/json")
        page = (200, "<html><body><p>" + "Old price list " * 50 + "</p></body></html>", "text/html")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch, "http_get", side_effect=[avail, page]):
            run = Path(d) / "run"
            res = fetch.fetch(run, "c01", "https://e.com/p", ("wayback",))
            self.assertEqual((res["rung"], res["archive_url"], res["captured"]), ("wayback", arch, "2019-03-05T12:34:56Z"))
            rec = common.read_jsonl(run / "sources" / "index.jsonl")[0]
            self.assertEqual((rec["url"], rec["archive_url"], rec["captured"]),
                             ("https://e.com/p", arch, "2019-03-05T12:34:56Z"))
            head, body = (run / res["path"]).read_text().split("\n", 1)
            self.assertIn(arch, head)
            self.assertIn("2019-03-05T12:34:56Z", head)
            self.assertTrue(body.startswith("Old price list"))


if __name__ == "__main__":
    unittest.main()
