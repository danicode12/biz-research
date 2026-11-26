# Sources: search routing, access ladder, reliability

## Search routing (owner decision 2026-11-07; blind eval of 24 queries)
- Built-in **WebSearch on every query**: it is free, has no rate limit, and returns a different index from Firecrawl (only 11 of ~460 URLs overlapped).
- **Also Firecrawl search** (`firecrawl_search`, limit 10) when:
  1. the query is Spanish or Puerto-Rico-local (Firecrawl won 9 of 12 there);
  2. the built-in results collapse (`scripts/domains.py` → `collapsed: true`);
  3. a mandatory checklist item still lacks a second independent origin.
- English PR-statistics queries: built-in first (it surfaces Instituto de Estadísticas and Junta de Planificación better).
- Budget: Firecrawl Hobby gives 5,000 credits/month and 100 requests/min. A search costs ~2 credits. PLAN.md sets the run's budget. On a 429 or when credits run out, continue on built-in only and note it in result.json. **Never record "not found" because a tool was throttled.**

## Access ladder (owner decision: any legitimate way)
Order: curl → jina → firecrawl → firecrawl stealth → playwright (owner logins) → wayback → alternate copies.
1. `fetch.py get RUN <job> '<url>'`: curl (a PDF becomes text on this machine, through pdftotext or the venv's pdfplumber), then Jina Reader. Without `JINA_API_KEY`, Jina is paced to about 20 reads a minute across this project's agents: a read that would wait more than 30 s moves down the ladder. A 429 is retried once after its Retry-After.
2. `firecrawl_scrape`, saved with `fetch.py save RUN <job> '<url>' --rung firecrawl`: the skill's mod captured the tool's raw output. A large result that Claude Code saved to a file is saved with `--from <that file>`. Without a capture, save the exact output to `RUN/searchlog/tmp-<job>.md` and add `--from RUN/searchlog/tmp-<job>.md`. `save` refuses block pages unless `--force`.
3. `firecrawl_scrape` with stealth proxy, `--rung firecrawl-stealth`
4. Playwright with the owner's own logged-in subscriptions. It runs only as a separate serialized job the conductor creates; a researcher who needs it writes `BLOCKED: needs playwright <url>` in result.json gaps.
5. Wayback: `fetch.py get RUN <job> '<url>' --rungs wayback`. An archived copy can be years old. Its snapshot's first line, fetch.py's output and `sources/index.jsonl` give the `archive_url` and the `captured` time. Rows from it use `route` `wayback`, name the capture date in `locator`, and set `as_of` no later than it; never present an archived figure as current.
6. Alternate copies: the same document syndicated elsewhere, a PDF version, cached copies (each fetched from rung 1 again)

**Keyed APIs and registries.** For api.census.gov and api.stlouisfed.org, `fetch.py get` adds this project's key to the direct request and records the URL without it. A registry search by POST: `fetch.py get RUN <job> '<url>' --post @<form.json> [--post-json] [--token-from '<page>']` (the page that issues an ASP.NET `__RequestVerificationToken`, as OCPR's does; `--post-json` sends the body as JSON, as the site's own search does, and replay repeats it). OCPR's `/contract/search` is the conductor's own call, never a research agent's (geo-pr.md: the auto-mode classifier refuses it in agents). `fetch.py replay RUN <job> <row>` repeats the request behind a row: the verifier's refetch of an API row.


Each rung is tried at most once per URL. Limits:
- Never break a paywall or login the owner has no rights to.
- Never use CAPTCHA-solving services.
- Keep request rates polite.
- Never call curl yourself or set a User-Agent: fetch.py's names biz-research, plus the owner's contact when `BIZR_CONTACT` is set (sec.gov and bls.gov ask scripts for one).

When every rung fails, add a `blocked` row with the routes tried, plus `BLOCKED: needs <X>` in result.json gaps.

## Source reliability (A–F; rate the source, not the claim)
- **A:** official statistics, regulators, statutes, audited filings, the company's own primary documents
- **B:** established research, major outlets with named sourcing, industry associations' own data with a stated method
- **C:** trade press, reputable local press, company marketing with checkable specifics
- **D:** vendor reports with undisclosed method, market-research press releases (e.g. most "CAGR" reports), directories
- **E:** forums, reviews, social posts, anonymous blogs
- **F:** cannot judge

## Independence
Count **origins**, not URLs. Many articles quoting one press release or one survey are ONE origin. A vendor or self-reported figure is a CLAIM and never meets a checklist item alone.
