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
        # final code review (I1): a short API answer is data, not a block page (M2: 38 rows on Census JSON < 500 chars)
        self.assertFalse(fetch.looks_blocked(200, '[["ESTAB","state"],["103","72"]]'))
        self.assertTrue(fetch.looks_blocked(200, '{"error": "rate limit exceeded"}'))
        self.assertTrue(fetch.looks_blocked(200, "[not json"))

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

    def test_get_checks_the_job_name_before_any_network_call(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            fetch.fetch(Path(d) / "run", "bad job", "https://e.com/p", ("curl",), {"curl": calls.append})
        self.assertEqual(calls, [])

    def test_key_markers_count_only_near_the_top(self):
        page = "Real article text. " * 40 + "An invalid key error means the password expired." + " more" * 50
        self.assertFalse(fetch.looks_blocked(200, page))

    def test_fnv1a32_known_values(self):
        self.assertEqual((fetch.fnv1a32(""), fetch.fnv1a32("a")), ("811c9dc5", "e40c292c"))

    def test_save_uses_the_mod_capture_and_quotes_must_match_it(self):
        import merge
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "run"
            (run / "sources").mkdir(parents=True)
            url = "https://e.com/report"
            page = "The island had 92 pest control establishments in 2025. " * 20
            (run.parent / f".fc-{fetch.fnv1a32(url)}.json").write_text(json.dumps(
                {"url": url, "ts": common.now_iso(), "text": page}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                fetch.main(["save", str(run), "c01", url, "--rung", "firecrawl"])
            self.assertEqual(cm.exception.code, 0)
            rec = json.loads(out.getvalue())
            self.assertEqual(rec["via"], "mod-capture")
            real = {"type": "FACT", "state": "found", "quote": "92 pest control establishments in 2025", "snapshot": rec["path"]}
            self.assertTrue(merge.quote_ok(run, real, set()))
            self.assertFalse(merge.quote_ok(run, {**real, "quote": "about ninety pest firms in 2025"}, set()))

    def test_an_old_capture_or_a_size_notice_is_never_a_page(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "run"
            run.mkdir(parents=True)
            url, page = "https://e.com/x", "real page text " * 50
            cap = run.parent / f".fc-{fetch.fnv1a32(url)}.json"
            notice = "Error: result (469,186 characters) exceeds maximum allowed tokens. Output has been saved to /x.txt"
            for ts, text in (("2020-01-01T00:00:00Z", page), (common.now_iso(), notice + " Read it in parts." * 40)):
                cap.write_text(json.dumps({"url": url, "ts": ts, "text": text}))
                self.assertIsNone(fetch.captured(run, url))
            cap.write_text(json.dumps({"url": url, "ts": common.now_iso(), "text": page}))
            self.assertEqual(fetch.captured(run, url), page)

    def test_save_from_the_file_claude_code_saved_keeps_only_the_page(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "run"
            page = 'The "island" had 92 pest control\nestablishments in 2025. ' * 30
            saved = Path(d) / "mcp-firecrawl-result.txt"  # a large result: JSON with the markdown escaped
            saved.write_text(json.dumps({"markdown": page, "metadata": {"statusCode": 200}, "agent_hints": []}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                fetch.main(["save", str(run), "c01", "https://e.com/big", "--rung", "firecrawl", "--from", str(saved)])
            self.assertEqual((run / json.loads(out.getvalue())["path"]).read_text(), page)

    def test_a_file_without_the_pages_markdown_is_refused(self):  # final review (B M8)
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "run"
            saved = Path(d) / "mcp-firecrawl-result.txt"
            saved.write_text(json.dumps({"json": {"establishments": 92}, "summary": "pest control in PR " * 40}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                fetch.main(["save", str(run), "c01", "https://e.com/x", "--rung", "firecrawl", "--from", str(saved)])
            self.assertEqual(cm.exception.code, 1)
            self.assertIn('"markdown"', json.loads(out.getvalue())["reason"])

    def test_save_without_a_capture_or_file_says_how(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "research" / "run"
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                fetch.main(["save", str(run), "c01", "https://e.com/x", "--rung", "firecrawl"])
            self.assertEqual(cm.exception.code, 1)
            self.assertIn("--from", json.loads(out.getvalue())["reason"])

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
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch, "http_get", return_value=pdf), \
                mock.patch.object(fetch, "pdf_text", return_value=None):  # a PDF no local tool could read
            fns = {"curl": fetch.rung_curl, "jina": lambda u: (200, "Converted PDF text " * 50)}
            res = fetch.fetch(Path(d) / "run", "c01", "https://e.com/a.pdf", ("curl", "jina"), fns)
            self.assertEqual((res["rung"], res["tried"]), ("jina", [{"rung": "curl", "status": 415}]))
        avail = (200, '{"archived_snapshots": {"closest": {"url": "http://web.archive.org/web/20240101000000/x", '
                      '"timestamp": "20240101000000"}}}', "application/json")
        with mock.patch.object(fetch, "http_get", side_effect=[avail, pdf]), mock.patch.object(fetch, "pdf_text", return_value=None):
            self.assertEqual(fetch.rung_wayback("https://e.com/a.pdf")[:2], (415, ""))
        with mock.patch.object(fetch, "http_get", return_value=(200, "a,b\n1,2\n" * 100, "text/csv; charset=utf-8")):
            self.assertEqual(fetch.rung_curl("https://e.com/a.csv")[0], 200)
        with mock.patch.object(fetch, "http_get", return_value=(200, b"\x89PNG\r\n", "image/png")):
            self.assertEqual(fetch.rung_curl("https://e.com/a.png"), (415, ""))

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

    # B F4: 108 PDFs went to Jina as 415s while pdftotext sat installed
    def test_a_pdf_becomes_text_here_never_through_jina(self):
        jina = mock.Mock(return_value=(200, "never " * 200))
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(fetch, "http_get", return_value=(200, b"%PDF-1.7 binary", "application/pdf")), \
                mock.patch.object(fetch, "pdf_text", return_value="Contrato de fumigación. " * 40) as pt:
            res = fetch.fetch(Path(d) / "run", "c01", "https://e.com/a.pdf", ("curl", "jina"),
                              {"curl": fetch.rung_curl, "jina": jina})
        self.assertEqual((res["ok"], res["rung"], res["tried"]), (True, "curl", []))
        pt.assert_called_once_with(b"%PDF-1.7 binary")
        jina.assert_not_called()

    # B F4: keyless Jina answered 429 to most of a 30-agent wave
    def test_a_jina_429_is_retried_once_after_its_retry_after(self):
        calls = []

        def fake(url, timeout=30, headers=None, info=None, **kw):
            calls.append(url)
            if len(calls) == 1:
                info["Retry-After"] = "3"
                return 429, "Too Many Requests", "text/plain"
            return 200, "Reader text " * 100, "text/plain"

        with mock.patch.object(fetch, "http_get", side_effect=fake), mock.patch.object(fetch.time, "sleep") as sl:
            self.assertEqual(fetch.rung_jina("https://e.com/p")[0], 200)
        sl.assert_called_once_with(3.0)
        self.assertEqual(len(calls), 2)

    def test_keyless_jina_is_paced_across_agents(self):
        with tempfile.TemporaryDirectory() as d:
            p, now, waits = Path(d) / ".jina-slots", [1000.0], []
            slot = lambda: fetch.jina_slot(p, rpm=2, max_wait=30, clock=lambda: now[0], sleep=waits.append)  # noqa: E731
            self.assertEqual((slot(), slot()), (True, True))
            self.assertFalse(slot())  # the next free time is 60 s away, past the 30 s wait: the ladder moves on
            now[0] = 1040.0
            self.assertTrue(slot())
            self.assertEqual(waits, [20.0])

    def test_a_full_jina_pace_skips_the_rung_and_the_fetch_log_keeps_what_refused(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch, "key", return_value=None), \
                mock.patch.object(fetch, "jina_slot", return_value=False), \
                mock.patch.object(fetch, "http_get", side_effect=AssertionError("no network")), \
                mock.patch.dict(fetch.RUNGS, {"curl": lambda u: (403, "Access Denied")}):
            run = Path(d) / "run"
            res = fetch.fetch(run, "c01", "https://www.bls.gov/x")
            self.assertEqual([(t["rung"], t["status"]) for t in res["tried"]], [("curl", 403), ("jina", 429)])
            log = common.read_jsonl(run / "sources" / "fetch-log.jsonl")
            self.assertEqual((log[0]["url"], log[0]["ok"], len(log[0]["tried"])), ("https://www.bls.gov/x", False, 2))

    # B F4: agents spoofed a browser; fetch.py names biz-research, and the owner's contact when set
    def test_the_user_agent_names_biz_research_and_the_owners_contact(self):
        with mock.patch.object(fetch, "key", return_value=None):
            self.assertEqual(fetch.ua(), "Mozilla/5.0 (compatible; biz-research/0.2)")
        with mock.patch.object(fetch, "key", side_effect=lambda n: "owner@example.com" if n == "BIZR_CONTACT" else None):
            self.assertEqual(fetch.ua(), "Mozilla/5.0 (compatible; biz-research/0.2; +owner@example.com)")

    # B F5: verifiers re-fetching Census URLs got the "Missing Key" page
    def test_keyed_api_urls_get_the_key_on_the_request_only(self):
        seen = {}

        def curl(u):
            seen["curl"] = u
            return 200, '[["ESTAB"],["92"]]' + " " * 600

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(fetch, "key", side_effect=lambda n: "SECRET" if n == "CENSUS_API_KEY" else None):
            run = Path(d) / "run"
            res = fetch.fetch(run, "v12", "https://api.census.gov/data/2022/cbp?get=ESTAB&for=state:72&key=OLD",
                              ("curl",), {"curl": curl})
            self.assertTrue(seen["curl"].endswith("for=state:72&key=SECRET"), seen["curl"])
            self.assertEqual(res["url"], "https://api.census.gov/data/2022/cbp?get=ESTAB&for=state:72")
            self.assertNotIn("SECRET", (run / "sources" / "index.jsonl").read_text())

    # B F5: OCPR's search needs the home page's __RequestVerificationToken; verifiers reverse-engineered it each time
    def test_a_registry_post_carries_the_pages_token_and_replays(self):
        calls = []

        def fake(url, timeout=30, headers=None, data=None, raw=False, info=None, opener=None):
            calls.append((url, data, headers or {}))
            if data is None:
                return 200, '<input name="__RequestVerificationToken" type="hidden" value="TOK123" />', "text/html"
            return 200, b'{"data": [{"ContractorName": "Firm S", "Amount": 8360000}]}' + b" " * 600, "application/json"

        search, home = "https://consultacontratos.ocpr.gov.pr/contract/search", "https://consultacontratos.ocpr.gov.pr/"
        form = {"ContractorName": "Firm S", "start": 0}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch, "http_get", side_effect=fake):
            run = Path(d) / "run"
            res = fetch.fetch(run, "c21", search, post=form, token_from=home)
            self.assertTrue(res["ok"], res)
            self.assertIn(b"__RequestVerificationToken=TOK123", calls[1][1])
            self.assertIn(b"ContractorName=Firm+S", calls[1][1])
            self.assertEqual(calls[1][2]["RequestVerificationToken"], "TOK123")
            rec = common.read_jsonl(run / "sources" / "index.jsonl")[0]
            self.assertEqual(rec["request"], {"post": form, "token_from": home})
            other = fetch.fetch(run, "c21", search, post={"ContractorName": "Firm C"}, token_from=home)
            self.assertNotEqual(other["path"], res["path"])  # two searches of one endpoint never share a snapshot
            (run / "ledger.csv").write_text(f"id,url,snapshot\nc21-001,{res['url']},{res['path']}\n")
            calls.clear()
            again = fetch.replay(run, "v40", "c21-001")
            self.assertTrue(again["ok"], again)
            self.assertEqual([c[1] is None for c in calls], [True, False])  # the token page, then the same POST
            self.assertIn(b"ContractorName=Firm+S", calls[1][1])

    def test_a_json_registry_post_is_sent_as_json_and_replays_as_json(self):
        # final code review (I2): OCPR's search answers only a JSON body with the token header and X-Requested-With
        # (what M2's agents sent with curl); a form body gets "500 Error Interno del Servidor"
        calls = []

        def fake(url, timeout=30, headers=None, data=None, raw=False, info=None, opener=None):
            calls.append((url, data, headers or {}))
            if data is None:
                return 200, '<input name="__RequestVerificationToken" type="hidden" value="TOK123" />', "text/html"
            return 200, b'{"recordsFiltered": 1, "data": [{"ContractorName": "Firm S"}]}', "application/json"

        search, home = "https://consultacontratos.ocpr.gov.pr/contract/search", "https://consultacontratos.ocpr.gov.pr/"
        body = {"draw": 1, "start": 0, "length": 50, "ContractorName": "Firm S", "columns": [], "order": []}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch, "http_get", side_effect=fake):
            run = Path(d) / "run"
            res = fetch.fetch(run, "c21", search, post=body, token_from=home, post_json=True)
            self.assertTrue(res["ok"], res)  # a short JSON answer is data
            self.assertEqual(json.loads(calls[1][1]), body)
            h = calls[1][2]
            self.assertTrue(h["Content-Type"].startswith("application/json"))
            self.assertEqual((h["__RequestVerificationToken"], h["X-Requested-With"]), ("TOK123", "XMLHttpRequest"))
            rec = common.read_jsonl(run / "sources" / "index.jsonl")[0]
            self.assertEqual(rec["request"], {"post": body, "token_from": home, "json": True})
            (run / "ledger.csv").write_text(f"id,url,snapshot\nc21-001,{res['url']},{res['path']}\n")
            calls.clear()
            self.assertTrue(fetch.replay(run, "v40", "c21-001")["ok"])
            self.assertEqual(json.loads(calls[1][1]), body)  # replay repeats the JSON body


if __name__ == "__main__":
    unittest.main()
