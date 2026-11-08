"""Check that cited URLs are live (with a Wayback fallback) and flag URLs that no job ever fetched."""
import argparse
import csv
import json
import sys
import urllib.parse

from common import read_jsonl, run_dir
from fetch import http_get


UNKNOWN_STATUS = {0, 401, 403, 429, 999}  # the site refused us; that is not evidence the page is gone


def wayback(url):
    _, b, _ = http_get("https://archive.org/wayback/available?url=" + urllib.parse.quote(url, safe=""))
    try:
        return json.loads(b)["archived_snapshots"]["closest"]["url"]
    except (ValueError, KeyError, TypeError):
        return None


def check_url(url, get=http_get, archive=wayback):
    status = get(url, timeout=20)[0]
    live = 200 <= status < 400
    return {"url": url, "status": status, "live": live, "wayback": None if live else archive(url)}


def cited_urls(run):
    # datapull rows (job letter d) cite keyed API URLs that fail without the key; their proof is the saved response
    with (run / "ledger.csv").open(encoding="utf-8") as f:
        return sorted({r["url"] for r in csv.DictReader(f)
                       if r["state"] == "found" and r["url"] and not r["id"].startswith("d")})


def unfetched(run, urls):
    fetched = {r["url"] for r in read_jsonl(run / "sources" / "index.jsonl")}
    return [u for u in urls if u not in fetched]


def citecheck(run, offline=False):
    run = run_dir(run)
    urls = cited_urls(run)
    results = [] if offline else [check_url(u) for u in urls]
    out = {"urls": len(urls), "unfetched": unfetched(run, urls), "results": results,
           "unknown": [r["url"] for r in results if not r["live"] and r["status"] in UNKNOWN_STATUS],
           "dead_without_archive": [r["url"] for r in results
                                    if not r["live"] and not r["wayback"] and r["status"] not in UNKNOWN_STATUS]}
    (run / "verification" / "citecheck.json").write_text(json.dumps(out, indent=2))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("--offline", action="store_true", help="only the unfetched-URL check")
    a = ap.parse_args(argv)
    out = citecheck(a.run, a.offline)
    print(json.dumps({k: v for k, v in out.items() if k != "results"}, indent=2))
    sys.exit(1 if out["unfetched"] else 0)


if __name__ == "__main__":
    main()
