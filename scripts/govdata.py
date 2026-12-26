"""Official data pulls with provenance. Each pull saves the raw response under sources/ and adds evidence rows.

Recipes: qcew (BLS, keyless), cbp (Census, needs CENSUS_API_KEY), fred (St. Louis Fed, needs FRED_API_KEY).
Keys come from the environment, falling back to config/shared-keys.env (your copy of
config/shared-keys.env.example). A keyed recipe without its key fails with a DataError before any request.
Keys never enter the ledger."""
import argparse
import csv
import io
import json
import sys
import urllib.parse

from common import KEYS_HELP, key, run_dir
from fetch import http_get, save
from ledger_add import add, job_items


class DataError(RuntimeError):
    pass


def need_key(name):
    """This project's key for a keyed recipe, or a DataError that says how to add one."""
    k = key(name)
    if not k:
        raise DataError(f"{name} is not set: {KEYS_HELP}")
    return k


def qcew_url(year, qtr, industry):
    return f"https://data.bls.gov/cew/data/api/{year}/{qtr}/industry/{industry}.csv"


def parse_qcew(text, area="72000", own="5"):
    for row in csv.DictReader(io.StringIO(text)):
        if row["area_fips"] == area and row["own_code"] == own:
            return row
    raise DataError(f"no QCEW row for area {area}, ownership {own}")


def cbp_naics_var(year):
    return "NAICS2012" if int(year) < 2017 else "NAICS2017"  # Census switched vintages in 2017


def cbp_url(year, naics, state="72", with_key=True):
    v = cbp_naics_var(year)
    q = {"get": f"ESTAB,EMP,PAYANN,{v}_LABEL", "for": f"state:{state}", v: naics}
    if with_key:
        q["key"] = need_key("CENSUS_API_KEY")
    return f"https://api.census.gov/data/{year}/cbp?" + urllib.parse.urlencode(q)


def parse_cbp(text):
    try:
        header, row = json.loads(text)[:2]
    except (ValueError, TypeError):
        raise DataError("Census did not return JSON (missing or invalid CENSUS_API_KEY?)")
    return dict(zip(header, row))


def fred_url(series, with_key=True):
    q = {"series_id": series, "file_type": "json", "sort_order": "desc", "limit": 12}
    if with_key:
        q["api_key"] = need_key("FRED_API_KEY")
    return "https://api.stlouisfed.org/fred/series/observations?" + urllib.parse.urlencode(q)


def parse_fred(text):
    try:
        return json.loads(text)["observations"]
    except (ValueError, KeyError, TypeError):
        raise DataError("FRED did not return observations (missing or invalid FRED_API_KEY?)")


def _get(url):
    status, body, _ = http_get(url, timeout=90)
    if status != 200:
        raise DataError(f"HTTP {status} from {url.split('?')[0]}")
    return body


def pull(run, job, recipe, **p):
    run = run_dir(run)
    if not p.get("item"):  # every row of a pull serves its datapull job's item
        served = job_items(run, job)
        if len(served) > 1:
            raise DataError(f"job {job} serves {', '.join(served)}: pass --item with the one this pull serves")
        p["item"] = served[0] if served else None
    if recipe == "qcew":
        url = qcew_url(p["year"], p["qtr"], p["industry"])
        annual = str(p["qtr"]).lower() == "a"
        as_of = f"{p['year']} annual average" if annual else f"{p['year']}Q{p['qtr']}"
        body = _get(url)
        row = parse_qcew(body, p.get("area", "72000"), p.get("own", "5"))
        line = next(l for l in body.splitlines() if l.startswith(f'"{row["area_fips"]}","{row["own_code"]}"'))
        snap = save(run, job, url, "api", body)
        base = {"publisher": "U.S. Bureau of Labor Statistics", "origin": "BLS QCEW", "reliability": "A",
                "url": url, "query_url": url, "snapshot": snap["path"], "quote": line[:300], "route": "api",
                "locator": f"area_fips={row['area_fips']} own_code={row['own_code']}",
                "as_of": as_of, "geo": row["area_fips"]}
        tag = f"NAICS {p['industry']}, area {row['area_fips']}, {as_of}, ownership {row['own_code']}"
        if annual:  # qtr "a" files name their columns annual_avg_* / total_annual_*
            facts = [(f"Establishments (annual average), {tag}", row["annual_avg_estabs"], "establishments"),
                     (f"Annual average employment, {tag}", row["annual_avg_emplvl"], "employees"),
                     (f"Average weekly wage, {tag}", row["annual_avg_wkly_wage"], "USD"),
                     (f"Total annual wages, {tag}", row["total_annual_wages"], "USD")]
        else:
            facts = [(f"Establishments, {tag}", row["qtrly_estabs"], "establishments"),
                     (f"Employment (third month of quarter), {tag}", row["month3_emplvl"], "employees"),
                     (f"Average weekly wage, {tag}", row["avg_wkly_wage"], "USD"),
                     (f"Total quarterly wages, {tag}", row["total_qtrly_wages"], "USD")]
        estabs, flag = facts[0][1], row.get("disclosure_code", "").strip()
    elif recipe == "cbp":
        state = p.get("state", "72")
        public = cbp_url(p["year"], p["naics"], state, with_key=False)
        body = _get(cbp_url(p["year"], p["naics"], state))
        row = parse_cbp(body)
        line = body.splitlines()[1].rstrip("],") if "\n" in body else body
        snap = save(run, job, public, "api", body)
        base = {"publisher": "U.S. Census Bureau", "origin": "Census CBP", "reliability": "A", "url": public,
                "query_url": public, "snapshot": snap["path"], "quote": line[:300], "route": "api",
                "locator": "data row", "as_of": str(p["year"]), "geo": f"state:{state}"}
        label = row.get(f"{cbp_naics_var(p['year'])}_LABEL", p["naics"])
        facts = [(f"Establishments, {label}, state {state}, {p['year']}", row["ESTAB"], "establishments"),
                 (f"Employees (mid-March), {label}, state {state}, {p['year']}", row["EMP"], "employees"),
                 (f"Annual payroll, {label}, state {state}, {p['year']}", row["PAYANN"], "USD thousands")]
        estabs, flag = row["ESTAB"], ""
    elif recipe == "fred":
        public = fred_url(p["series"], with_key=False)
        body = _get(fred_url(p["series"]))
        obs = parse_fred(body)[0]
        snap = save(run, job, public, "api", body)
        base = {"publisher": "Federal Reserve Bank of St. Louis (FRED)", "origin": f"FRED {p['series']}",
                "reliability": "A", "url": public, "query_url": public, "snapshot": snap["path"], "route": "api",
                "quote": f'"date":"{obs["date"]}","value":"{obs["value"]}"',
                "locator": f"series {p['series']}, latest observation", "as_of": obs["date"]}
        facts = [(f"FRED {p['series']}, latest observation ({obs['date']})", obs["value"], p.get("unit", "value"))]
        estabs, flag = None, ""
    else:
        raise DataError(f"unknown recipe {recipe!r}")
    out = []
    for c, v, u in facts:
        if estabs not in (None, "0") and not c.startswith("Establishments") and str(v).strip() in ("0", "0.0"):
            # QCEW and Census report suppressed cells as 0 next to a positive establishment count;
            # "0 employees" would be a false FACT
            note = f"suppressed by the publisher: reported 0 with establishments {estabs}"
            out.append(add(run, job, {"claim": c, "type": "UNKNOWN", "state": "not_found", "searches": [base["query_url"]],
                                      "note": note + (f" (disclosure_code {flag})" if flag else ""),
                                      "item": p.get("item"), "geo": base["geo"], "as_of": base["as_of"]}))
            continue
        out.append(add(run, job, {"claim": c, "type": "FACT", "state": "found", "value": v, "unit": u,
                                  "item": p.get("item"), **base}))
    return out


def selftest():
    failures = []
    checks = [("QCEW 2025Q1 PR 561710 establishments = 92",
               lambda: parse_qcew(_get(qcew_url(2025, 1, "561710")))["qtrly_estabs"] == "92"),
              ("CBP 2022 PR 561710 ESTAB = 90 and EMP = 633",
               lambda: (lambda r: (r["ESTAB"], r["EMP"]) == ("90", "633"))(parse_cbp(_get(cbp_url(2022, "561710"))))),
              ("FRED PRUR returns a recent numeric observation",
               lambda: (lambda o: o["date"] >= "2026-01-01" and float(o["value"]) > 0)(parse_fred(_get(fred_url("PRUR")))[0]))]
    for name, fn in checks:
        try:
            ok = fn()
        except Exception as e:  # report every failure, keep going
            ok, name = False, f"{name} ({e})"
        print(("PASS " if ok else "FAIL ") + name)
        if not ok:
            failures.append(name)
    return failures


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    pl = sub.add_parser("pull")
    pl.add_argument("run")
    pl.add_argument("job")
    pl.add_argument("recipe", choices=["qcew", "cbp", "fred"])
    for opt in ("year", "qtr", "industry", "area", "own", "naics", "state", "series", "unit", "item"):
        pl.add_argument(f"--{opt}")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        sys.exit(1 if selftest() else 0)
    params = {k: v for k, v in vars(a).items() if k not in ("cmd", "run", "job", "recipe") and v is not None}
    try:
        print(json.dumps({"added": pull(a.run, a.job, a.recipe, **params)}))
    except DataError as e:
        sys.exit(f"DataError: {e}")


if __name__ == "__main__":
    main()
