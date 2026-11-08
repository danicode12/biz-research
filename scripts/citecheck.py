"""Check that cited URLs are live (with a Wayback fallback) and flag URLs that no job ever fetched."""
import argparse
import csv
import json
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from common import read_jsonl, run_dir
from fetch import http_get
from merge import _verdict_lines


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


def confirmed_urls(run):
    """URLs a verifier re-opened and found the claim on (refetch lens: supported): no live check can add to that. A row
    whose copy is an archive (route wayback) proves nothing about the URL itself."""
    with (run / "ledger.csv").open(encoding="utf-8") as f:
        url = {r["id"]: r["url"] for r in csv.DictReader(f) if r.get("route") != "wayback"}
    return {url[v["id"]] for v in _verdict_lines(run) if v.get("lens") == "refetch" and v.get("verdict") == "supported"
            and url.get(v["id"])}


def known(run, urls):
    """Results that need no network call: URLs an earlier check found live (verification/citecheck.json; a refusal,
    a timeout or a dead page is checked again next time) and URLs a verifier confirmed."""
    try:
        old = {r["url"]: r for r in json.loads((run / "verification" / "citecheck.json").read_text())["results"]
               if isinstance(r, dict) and isinstance(r.get("url"), str) and r.get("live") is True}
    except (OSError, ValueError, KeyError, TypeError):
        old = {}
    done = {u: {"url": u, "status": None, "live": True, "wayback": None, "via": "verifier refetch"}
            for u in confirmed_urls(run) & set(urls)}
    done.update({u: old[u] for u in urls if u in old and u not in done})
    return done


def live_results(run, urls):
    """One live result per cited URL. Kept from earlier checks and from verifiers' refetches; only the rest go to
    the network, 8 at a time. Run it before each write job, never after every wave."""
    done = known(run, urls)
    todo = [u for u in urls if u not in done]
    with ThreadPoolExecutor(max_workers=8) as pool:
        done.update(zip(todo, pool.map(check_url, todo)))
    return [done[u] for u in urls]


def citecheck(run, offline=False):
    run = run_dir(run)
    urls = cited_urls(run)
    if offline:  # each wave: only the unfetched check; earlier live results are kept for the live check
        done = known(run, urls)
        results = [done[u] for u in urls if u in done]
    else:
        results = live_results(run, urls)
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
