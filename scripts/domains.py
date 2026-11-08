"""Detect search results that collapse onto one site, so the query should also go to Firecrawl."""
import argparse
import json
import sys
from collections import Counter
from urllib.parse import urlparse


def domain(url):
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def collapse(urls, threshold=0.5):
    doms = [domain(u) for u in urls if u]
    if not doms:
        return {"results": 0, "top_domain": None, "top_share": 0.0, "collapsed": True}
    top, n = Counter(doms).most_common(1)[0]
    share = round(n / len(doms), 2)
    return {"results": len(doms), "top_domain": top, "top_share": share, "collapsed": share >= threshold}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("urls", nargs="*", help="result URLs; or a JSON list on stdin")
    a = ap.parse_args(argv)
    urls = a.urls or json.loads(sys.stdin.read())
    print(json.dumps(collapse(urls)))


if __name__ == "__main__":
    main()
