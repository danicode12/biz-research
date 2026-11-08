"""Fetch a page down the access ladder and save the raw text as a snapshot under sources/.

Ladder: curl -> jina -> firecrawl -> firecrawl stealth -> playwright -> wayback -> alternate copies.
`get` tries curl, then jina. Firecrawl and Playwright run as tools in the agent; save their output with
`fetch.py save`. Wayback comes after them: `get --rungs wayback`. Try each rung at most once per URL."""
import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from common import append_jsonl, key, now_iso, run_dir
from ledger_add import JOB_RE

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) biz-research/0.1"
BLOCK_MARKERS = ("access denied", "captcha", "attention required", "just a moment", "enable javascript",
                 "are you a robot", "request unsuccessful", "403 forbidden", "target url returned error",
                 "pardon our interruption", "verify you are human", "checking your browser", "unusual traffic",
                 "too many requests", "rate limit exceeded", "cf-chl",
                 "missing key", "invalid key", "api key is required", "valid key must be included")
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


def looks_blocked(status, text):
    low = (text or "")[:4000].lower()
    return status >= 400 or status == 0 or len(text or "") < MIN_CHARS or any(m in low for m in BLOCK_MARKERS)


def http_get(url, timeout=30, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), e.headers.get("Content-Type", "")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, f"error: {e}", ""


def _as_text(status, body, ctype):
    """(status, text); a non-text body (PDF, image...) becomes 415 so the ladder moves on to Jina, which converts it."""
    if ctype and not re.search(r"html|text|json|xml|csv", ctype, re.I):
        return 415, ""
    is_html = "html" in ctype or body.lstrip()[:15].lower().startswith(("<!doctype", "<html"))
    return status, html_to_text(body) if is_html else body


def rung_curl(url):
    return _as_text(*http_get(url))


def rung_jina(url):
    k = key("JINA_API_KEY")
    s, b, _ = http_get("https://r.jina.ai/" + url, timeout=60, headers={"Authorization": f"Bearer {k}"} if k else None)
    return s, b


def rung_wayback(url):
    """The closest archived copy, plus its archive URL and capture time (an archived page can be years old)."""
    _, b, _ = http_get("https://archive.org/wayback/available?url=" + urllib.parse.quote(url, safe=""))
    try:
        snap = json.loads(b)["archived_snapshots"]["closest"]
        meta = {"archive_url": snap["url"],
                "captured": datetime.strptime(snap["timestamp"], "%Y%m%d%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ")}
    except (ValueError, KeyError, TypeError):
        return 404, "no archived copy"
    return (*_as_text(*http_get(meta["archive_url"], timeout=60)), meta)


RUNGS = {"curl": rung_curl, "jina": rung_jina, "wayback": rung_wayback}


def save(run, job, url, rung, text, status=200, **meta):
    """meta (a wayback copy's archive_url and captured) goes into the index record and a header line of the snapshot."""
    if not (isinstance(job, str) and JOB_RE.fullmatch(job)):
        raise ValueError("job must be a type letter plus two or more digits (e.g. c01)")
    if not re.fullmatch(r"[a-z0-9-]+", rung):
        raise ValueError("rung must be lowercase letters, digits and dashes (e.g. firecrawl-stealth)")
    run = run_dir(run)
    name = f"{hashlib.sha1(url.encode()).hexdigest()[:12]}-{job}-{rung}.txt"
    path = run / "sources" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if meta:
        text = f"[{rung}] " + " ".join(f"{k}={v}" for k, v in meta.items()) + "\n" + text
    path.write_text(text, encoding="utf-8")
    rec = {"url": url, "rung": rung, "path": f"sources/{name}", "status": status, "chars": len(text),
           "job": job, "fetched_at": now_iso(), **meta}
    append_jsonl(run / "sources" / "index.jsonl", rec)
    return rec


def fetch(run, job, url, rungs=("curl", "jina"), rung_fns=RUNGS):
    tried = []
    for r in dict.fromkeys(rungs):
        try:
            status, text, *meta = rung_fns[r](url)
        except Exception as e:
            tried.append({"rung": r, "status": 0, "error": str(e)[:200]})
            continue
        if looks_blocked(status, text):
            tried.append({"rung": r, "status": status})
            continue
        return {"ok": True, **save(run, job, url, r, text, status, **(meta[0] if meta else {})), "tried": tried}
    return {"ok": False, "url": url, "tried": tried}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("get")
    for arg in ("run", "job", "url"):
        g.add_argument(arg)
    g.add_argument("--rungs", default="curl,jina", help="use --rungs wayback only after the Firecrawl rungs failed")
    s = sub.add_parser("save")
    for arg in ("run", "job", "url"):
        s.add_argument(arg)
    s.add_argument("--force", action="store_true", help="save even if the text looks like a block page")
    s.add_argument("--rung", required=True, help="e.g. firecrawl, firecrawl-stealth, playwright")
    s.add_argument("--from", dest="src", required=True, help="file holding the tool's raw output")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "get":
            names = tuple(a.rungs.split(","))
            for n in names:
                if n not in RUNGS:
                    ap.error(f"unknown rung: {n}")
            res = fetch(a.run, a.job, a.url, names)
        else:
            text = Path(a.src).read_text(encoding="utf-8")
            if not a.force and looks_blocked(200, text):
                res = {"ok": False, "url": a.url, "reason": "content looks like a block page or is too short"}
            else:
                res = {"ok": True, **save(a.run, a.job, a.url, a.rung, text)}
    except ValueError as e:  # bad job or rung name, or a --from file that is not UTF-8
        res = {"ok": False, "url": a.url, "reason": str(e)}
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
