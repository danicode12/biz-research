"""Fetch a page down the access ladder and save the raw text as a snapshot under sources/.

Ladder: curl -> jina -> firecrawl -> firecrawl stealth -> playwright -> wayback -> alternate copies.
`get` tries curl, then jina. Firecrawl and Playwright run as tools in the agent; save their output with
`fetch.py save`. Wayback comes after them: `get --rungs wayback`. Try each rung at most once per URL."""
import argparse
import fcntl
import hashlib
import http.client
import http.cookiejar
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from common import CAPTURE_MAX_AGE_S, SKILL_DIR, append_jsonl, key, now_iso, parse_iso, read_jsonl, research_root, run_dir
from ledger_add import JOB_RE
from resolve import load_ledger

UA_BASE = "Mozilla/5.0 (compatible; biz-research/0.2"  # an honest crawler string: who we are, never a browser
PDF_TIMEOUT_S = 120
JINA_RPM = 20          # r.jina.ai without a key: about 20 reads a minute per IP (B F4: 196 429s in one Deep run)
JINA_MAX_WAIT_S = 30   # a keyless read that would wait longer moves down the ladder instead
RETRY_AFTER_MAX_S = 20


def ua():
    """The User-Agent: biz-research, plus the owner's contact (BIZR_CONTACT) when set. sec.gov and bls.gov refuse
    scripts that name no contact; nothing here ever pretends to be a browser."""
    c = key("BIZR_CONTACT")
    return f"{UA_BASE}; +{c})" if c else f"{UA_BASE})"
BLOCK_MARKERS = ("access denied", "captcha", "attention required", "just a moment", "enable javascript",
                 "are you a robot", "request unsuccessful", "403 forbidden", "target url returned error",
                 "pardon our interruption", "verify you are human", "checking your browser", "unusual traffic",
                 "too many requests", "rate limit exceeded", "cf-chl")
KEY_MARKERS = ("missing key", "invalid key", "api key is required", "valid key must be included")  # API error pages: top only
MIN_CHARS = 500


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html):
    p = _Text()
    p.feed(html)
    lines = (" ".join(line.split()) for line in "".join(p.out).splitlines())
    return "\n".join(line for line in lines if line)


def _is_data(text):
    """A JSON answer (an API's own data): short is not a block page."""
    t = (text or "").lstrip("\ufeff \t\r\n")
    if len(t) < 3 or t[0] not in "[{":
        return False
    try:
        json.loads(t)
    except ValueError:
        return False
    return True


def looks_blocked(status, text):
    low = (text or "")[:4000].lower()
    return (status >= 400 or status == 0 or (len(text or "") < MIN_CHARS and not _is_data(text))
            or any(m in low for m in BLOCK_MARKERS) or any(m in low[:300] for m in KEY_MARKERS))


def http_get(url, timeout=30, headers=None, data=None, raw=False, info=None, opener=None):
    """(status, body, content type). body is text, or bytes with raw=True. data: a POST body (bytes). info: a dict
    that receives the response headers (a 429's Retry-After). opener: e.g. one holding a cookie jar."""
    out = (lambda b: b) if raw else (lambda b: b.decode("utf-8", "replace"))
    try:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": ua(), **(headers or {})})  # raises on a malformed URL
        with (opener.open if opener else urllib.request.urlopen)(req, timeout=timeout) as r:
            if info is not None:
                info.update(r.headers.items())
            return r.status, out(r.read()), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        if info is not None and e.headers:
            info.update(e.headers.items())
        return e.code, out(e.read()), e.headers.get("Content-Type", "") if e.headers else ""
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, out(f"error: {e}".encode()), ""
    except (ValueError, http.client.HTTPException) as e:  # a malformed URL (spaces, no scheme) or a broken response
        return 0, out(f"error: {e}".encode()), ""


def pdf_text(data):
    """A PDF's text, extracted on this machine: pdftotext (poppler), else pdfplumber in the skill's venv. None when
    neither gives text (e.g. a scanned PDF): the ladder then moves on to Jina."""
    plumber = ("import sys, pdfplumber\nwith pdfplumber.open(sys.argv[1]) as d:\n"
               "    print('\\n'.join(p.extract_text() or '' for p in d.pages))")
    with tempfile.TemporaryDirectory() as d:
        pdf = Path(d) / "doc.pdf"
        pdf.write_bytes(data)
        vpy = SKILL_DIR / ".venv" / "bin" / "python"
        for cmd in ([shutil.which("pdftotext"), "-enc", "UTF-8", str(pdf), "-"],
                    [str(vpy) if vpy.exists() else None, "-I", "-c", plumber, str(pdf)]):
            if not cmd[0]:
                continue
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=PDF_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired):
                continue
            text = r.stdout.decode("utf-8", "replace")
            if r.returncode == 0 and text.strip():
                return text
    return None


def _as_text(status, body, ctype):
    """(status, text). A PDF becomes text here (pdf_text), never through Jina; any other non-text body (an image...)
    becomes 415 so the ladder moves on. body is bytes (a raw fetch) or text."""
    raw = body if isinstance(body, bytes) else (body or "").encode("utf-8", "replace")
    if status < 400 and ("pdf" in (ctype or "").lower() or raw[:5] == b"%PDF-"):
        text = pdf_text(raw)
        return (status, text) if text else (415, "")
    if ctype and not re.search(r"html|text|json|xml|csv", ctype, re.I):
        return 415, ""
    body = raw.decode("utf-8", "replace") if isinstance(body, bytes) else (body or "")
    is_html = "html" in (ctype or "") or body.lstrip()[:15].lower().startswith(("<!doctype", "<html"))
    return status, html_to_text(body) if is_html else body


def rung_curl(url):
    return _as_text(*http_get(url, raw=True))


def _retry_after(headers):
    """Seconds to wait after a 429: its Retry-After, between 1 and RETRY_AFTER_MAX_S; 10 when absent or not a number."""
    v = next((val for h, val in headers.items() if h.lower() == "retry-after"), None)
    try:
        s = float(v)
    except (TypeError, ValueError):
        return 10.0
    return min(max(s, 1.0), RETRY_AFTER_MAX_S) if s == s else 10.0  # s != s only for NaN


def rung_jina(url):
    """Jina Reader (with JINA_API_KEY when set). A 429 is retried once, after its Retry-After."""
    k = key("JINA_API_KEY")
    for attempt in (1, 2):
        info = {}
        s, b, _ = http_get("https://r.jina.ai/" + url, timeout=60,
                           headers={"Authorization": f"Bearer {k}"} if k else None, info=info)
        if s != 429 or attempt == 2:
            return s, b
        time.sleep(_retry_after(info))


def jina_slot(path, rpm=JINA_RPM, max_wait=JINA_MAX_WAIT_S, clock=time.time, sleep=time.sleep):
    """Pace keyless Jina across every agent of the project: at most `rpm` reads in any 60 s. Reserve the next free
    time (a file of reserved times, under a lock), then wait for it. False when that time is more than `max_wait`
    away: the read is skipped and the ladder moves on, rather than holding the agent."""
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        now = clock()
        calls = sorted(float(x) for x in f.read().split() if re.fullmatch(r"\d+(?:\.\d+)?", x))
        calls = [c for c in calls if c > now - 60]
        at = max(now, calls[-rpm] + 60) if len(calls) >= rpm else now
        if at - now > max_wait:
            return False
        f.seek(0)
        f.truncate()
        f.write(" ".join(f"{c:.3f}" for c in calls + [at]))
    if at > now:
        sleep(at - now)
    return True


def rung_wayback(url):
    """The closest archived copy, plus its archive URL and capture time (an archived page can be years old)."""
    _, b, _ = http_get("https://archive.org/wayback/available?url=" + urllib.parse.quote(url, safe=""))
    try:
        snap = json.loads(b)["archived_snapshots"]["closest"]
        meta = {"archive_url": snap["url"],
                "captured": datetime.strptime(snap["timestamp"], "%Y%m%d%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ")}
    except (ValueError, KeyError, TypeError):
        return 404, "no archived copy"
    return (*_as_text(*http_get(meta["archive_url"], timeout=60, raw=True)), meta)




RUNGS = {"curl": rung_curl, "jina": rung_jina, "wayback": rung_wayback}

KEYED = {"api.census.gov": ("key", "CENSUS_API_KEY"), "api.stlouisfed.org": ("api_key", "FRED_API_KEY")}
TOKEN_RE = re.compile(r'<input[^>]*name="__RequestVerificationToken"[^>]*>', re.I)


def strip_key(url):
    """url without a keyed host's API key parameter (KEYED): what a snapshot, the index and a row keep."""
    p = urllib.parse.urlsplit(url)
    k = KEYED.get((p.hostname or "").lower())
    if not k or not p.query:
        return url
    return urllib.parse.urlunsplit(p._replace(query="&".join(x for x in p.query.split("&") if x.split("=", 1)[0] != k[0])))


def with_key(url):
    """url plus this project's key for a keyed host (KEYED), for the direct request only; url itself without a key."""
    p = urllib.parse.urlsplit(url)
    k = KEYED.get((p.hostname or "").lower())
    secret = key(k[1]) if k else None
    if not secret:
        return url
    return urllib.parse.urlunsplit(p._replace(query="&".join(filter(None, [p.query, urllib.parse.urlencode({k[0]: secret})]))))


def rung_post(url, form, token_from=None, as_json=False):
    """A registry's search or export by POST, with one cookie jar. Form fields (a non-string value is sent as JSON),
    or as_json: the whole body as JSON, as an XHR sends it (OCPR's /contract/search answers only that). token_from:
    the page whose ASP.NET anti-forgery token the POST must carry, sent as a header (and as a form field)."""
    jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    fields = {k: v if isinstance(v, str) else json.dumps(v) for k, v in form.items()}
    headers = ({"Content-Type": "application/json; charset=utf-8", "X-Requested-With": "XMLHttpRequest"} if as_json
               else {"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
    if token_from:
        _, page, _ = http_get(token_from, opener=jar)
        tag = TOKEN_RE.search(page or "")
        m = re.search(r'value="([^"]+)"', tag.group(0)) if tag else None
        if not m:
            return 0, f"error: no __RequestVerificationToken on {token_from}"
        headers["RequestVerificationToken"] = headers["__RequestVerificationToken"] = m.group(1)
        fields["__RequestVerificationToken"] = m.group(1)
    data = json.dumps(form).encode() if as_json else urllib.parse.urlencode(fields).encode()
    return _as_text(*http_get(url, timeout=60, headers=headers, data=data, raw=True, opener=jar))


def fnv1a32(s):
    """The mod names Firecrawl captures research/.fc-<this hash of the URL>.json (hooks/logic.mjs)."""
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


SIZE_NOTICE = "exceeds maximum allowed tokens"  # Claude Code's notice when it saved a large result to a file


def page_text(text):
    """A Firecrawl result's page: its markdown when the text is the tool's JSON (the file Claude Code saves for a
    large result holds that JSON), else the text as it is. JSON without markdown (formats json, summary, query) is a
    model's extraction, not the page: None. The twin of hooks/logic.mjs captureText."""
    try:
        o = json.loads(text)
    except ValueError:
        return text
    md = o.get("markdown") if isinstance(o, dict) else None
    if md is None and isinstance(o, dict) and isinstance(o.get("data"), dict):
        md = o["data"].get("markdown")
    return md if isinstance(md, str) else None if isinstance(o, dict) else text


def captured(run, url):
    """The raw Firecrawl output the mod saved for url in the last hour, or None. A capture of Claude Code's
    "saved to a file" notice is no page: the agent saves that file with --from."""
    try:
        rec = json.loads((research_root(run) / f".fc-{fnv1a32(url)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not (isinstance(rec, dict) and rec.get("url") == url and isinstance(rec.get("text"), str)):
        return None
    ts = parse_iso(rec.get("ts"))
    if ts is None or (datetime.now(timezone.utc) - ts).total_seconds() > CAPTURE_MAX_AGE_S:
        return None  # an older run's capture is never today's fetch
    return None if SIZE_NOTICE in rec["text"][:200] else rec["text"]


def save(run, job, url, rung, text, status=200, via=None, request=None, **meta):
    """meta (a wayback copy's archive_url and captured) goes into the index record and a header line of the snapshot.
    request (a registry POST: its form and token page) goes into the index record and the snapshot's name, so two
    searches of one endpoint never share a file, and fetch.py replay can repeat it."""
    if not (isinstance(job, str) and JOB_RE.fullmatch(job)):
        raise ValueError("job must be a type letter plus two or more digits (e.g. c01)")
    if not re.fullmatch(r"[a-z0-9-]+", rung):
        raise ValueError("rung must be lowercase letters, digits and dashes (e.g. firecrawl-stealth)")
    run = run_dir(run)
    ident = url + (json.dumps(request, sort_keys=True) if request else "")
    name = f"{hashlib.sha1(ident.encode()).hexdigest()[:12]}-{job}-{rung}.txt"
    path = run / "sources" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if meta:
        text = f"[{rung}] " + " ".join(f"{k}={v}" for k, v in meta.items()) + "\n" + text
    path.write_text(text, encoding="utf-8")
    rec = {"url": url, "rung": rung, "path": f"sources/{name}", "status": status, "chars": len(text),
           "job": job, "fetched_at": now_iso(), **({"via": via} if via else {}),
           **({"request": request} if request else {}), **meta}
    append_jsonl(run / "sources" / "index.jsonl", rec)
    return rec


def _log_fetch(run, job, url, ok, tried):
    """sources/fetch-log.jsonl: every fetch some rung refused, and how (status.py lessons reads it, per site)."""
    if tried:
        append_jsonl(run_dir(run) / "sources" / "fetch-log.jsonl",
                     {"ts": now_iso(), "job": job, "url": url, "ok": ok, "tried": tried})


def fetch(run, job, url, rungs=("curl", "jina"), rung_fns=RUNGS, post=None, token_from=None, post_json=False):
    """Fetch url down the rungs and save the first answer that is not a block page. A keyed API host (KEYED) gets
    this project's key on the direct (curl) request only, never on Jina or Wayback; the snapshot and the index keep
    the URL without it. post: a registry's form fields, sent by POST on the direct request only, with the
    anti-forgery token of the page token_from; the index records both, so fetch.py replay can repeat it."""
    if not (isinstance(job, str) and JOB_RE.fullmatch(job)):  # fail before any network call
        raise ValueError("job must be a type letter plus two or more digits (e.g. c01)")
    url = strip_key(url)
    request = ({"post": post, **({"token_from": token_from} if token_from else {}), **({"json": True} if post_json else {})}
               if post is not None else None)
    tried = []
    for r in (["curl"] if post is not None else dict.fromkeys(rungs)):
        if (r == "jina" and rung_fns is RUNGS and not key("JINA_API_KEY")
                and not jina_slot(research_root(run) / ".jina-slots")):
            tried.append({"rung": r, "status": 429,
                          "error": "skipped: keyless Jina's 20 reads a minute are taken (set JINA_API_KEY)"})
            continue
        try:
            fn = (lambda u: rung_post(u, post, token_from, post_json)) if post is not None else rung_fns[r]
            status, text, *meta = fn(with_key(url) if r == "curl" else url)
        except Exception as e:
            tried.append({"rung": r, "status": 0, "error": str(e)[:200]})
            continue
        if looks_blocked(status, text):
            tried.append({"rung": r, "status": status})
            continue
        _log_fetch(run, job, url, True, tried)
        return {"ok": True, **save(run, job, url, r, text, status, request=request, **(meta[0] if meta else {})),
                "tried": tried}
    _log_fetch(run, job, url, False, tried)
    return {"ok": False, "url": url, "tried": tried}


def replay(run, job, rid):
    """Repeat the request behind ledger row rid (its snapshot's index record): the same URL (with this project's key
    for a keyed API) or the same registry POST with its form and token page. A verifier's refetch of an API row."""
    run = run_dir(run)
    row = load_ledger(run).get(rid)
    if not row:
        raise ValueError(f"{rid} is not in ledger.csv: copy the ID exactly (merge.py writes the ledger)")
    rec = next((r for r in read_jsonl(run / "sources" / "index.jsonl")
                if isinstance(r, dict) and r.get("path") == row.get("snapshot")), {})
    req = rec.get("request") if isinstance(rec.get("request"), dict) else {}
    url = rec.get("url") or row.get("url")
    if not url:
        raise ValueError(f"{rid} has no URL to replay")
    post = req.get("post") if isinstance(req.get("post"), dict) else None
    return fetch(run, job, url, post=post, token_from=req.get("token_from"), post_json=req.get("json") is True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("get")
    for arg in ("run", "job", "url"):
        g.add_argument(arg)
    g.add_argument("--rungs", default="curl,jina", help="use --rungs wayback only after the Firecrawl rungs failed")
    g.add_argument("--post", help="a registry search: its form fields as a JSON object, or @file.json; sent by POST")
    g.add_argument("--token-from", help="the page whose __RequestVerificationToken the POST must carry")
    g.add_argument("--post-json", action="store_true", help="send --post as a JSON body, as the site's own XHR does")
    rp = sub.add_parser("replay", help="repeat the request behind a ledger row (a verifier's refetch of an API row)")
    for arg in ("run", "job", "row"):
        rp.add_argument(arg)
    s = sub.add_parser("save")
    for arg in ("run", "job", "url"):
        s.add_argument(arg)
    s.add_argument("--force", action="store_true", help="save even if the text looks like a block page")
    s.add_argument("--rung", required=True, help="e.g. firecrawl, firecrawl-stealth, playwright")
    s.add_argument("--from", dest="src", help="file holding the tool's raw output; default: the mod's capture of the URL")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "get":
            names = tuple(a.rungs.split(","))
            for n in names:
                if n not in RUNGS:
                    ap.error(f"unknown rung: {n}")
            post = None
            if a.post is not None:
                post = json.loads(Path(a.post[1:]).read_text(encoding="utf-8") if a.post.startswith("@") else a.post)
                if not isinstance(post, dict):
                    raise ValueError("--post takes a JSON object of form fields")
            res = fetch(a.run, a.job, a.url, names, post=post, token_from=a.token_from, post_json=a.post_json)
        elif a.cmd == "replay":
            res = replay(a.run, a.job, a.row)
        else:
            text = page_text(Path(a.src).read_text(encoding="utf-8")) if a.src else captured(a.run, a.url)
            if text is None and a.src:
                res = {"ok": False, "url": a.url, "reason": "the file holds the tool's JSON without the page's markdown "
                                                            '(an extraction, not the page): scrape with formats ["markdown"]'}
            elif text is None:
                res = {"ok": False, "url": a.url, "reason": "no mod capture for this URL: save the tool's exact "
                                                            "output to a file and pass --from <file>"}
            elif not a.force and looks_blocked(200, text):
                res = {"ok": False, "url": a.url, "reason": "content looks like a block page or is too short"}
            else:
                res = {"ok": True, **save(a.run, a.job, a.url, a.rung, text, via="file" if a.src else "mod-capture")}
    except (ValueError, OSError) as e:  # bad job or rung name, a --from or --post file that is unreadable or not JSON
        res = {"ok": False, "url": getattr(a, "url", None), "reason": str(e)}
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
