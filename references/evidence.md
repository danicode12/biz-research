# Evidence contracts

## IDs
- Job IDs are a type letter plus a two-digit (or longer) number, or `calc`: collect `c`, datapull `d`, extract `x`, verify `v`, estimate `e`, gapfind `f`, analyze `a`, redteam `r`, write `w`, grade `g`. Examples: `c01`, `d02`. Scripts reject `c1`.
- Citation brackets may use `,` or `;` and are case-insensitive.
- Evidence IDs are `<job>-<nnn>`. Derived numbers are `calc-<nnn>`. Cite inline as `[c01-004]` or `[c01-004, d01-001]`.

## Evidence row (one per atomic claim; add with `scripts/ledger_add.py`)
| Field | When | Notes |
|---|---|---|
| claim, type, state | always | type: FACT, CLAIM (vendor or self-reported), INFERENCE, UNKNOWN. state: found, not_found, blocked, error |
| value, unit, as_of, geo, item | when known | `item` = the one checklist ID this row serves, as a string (`"K04"`, never a list) |
| quote | found | verbatim from the snapshot, ≤40 words; never from WebFetch output. `ledger_add.py` rejects a quote it can't find in the snapshot, using merge.py's normalization |
| url, locator, publisher, published | found, blocked | locator = page, section, table cell or CSV row |
| origin | found | upstream root for independence counting (e.g. "BLS QCEW", "NPMA 2025 survey") |
| reliability | found | A–F (see sources.md) |
| snapshot | found | `sources/<hash>-<job>-<rung>.txt`, written by `fetch.py get` or `fetch.py save`. Copy the exact `path` from fetch.py's output. `fetch.py save` refuses block pages unless `--force`. A wayback snapshot (`fetch.py get ... --rungs wayback`) starts with a line naming its `archive_url` and `captured` time, which `sources/index.jsonl` also records; its rows name the capture date in `locator` |
| query_url | datapull | the API URL without keys |
| route, lang | found | access route (curl, jina, firecrawl, firecrawl-stealth, playwright, wayback, api) and language |
| searches | not_found / UNKNOWN | queries tried |
| routes | blocked | access routes tried, e.g. `["curl 403", "jina 403", "firecrawl 403"]` |
| inputs, method | INFERENCE | evidence IDs and the expression. Only `calc.py` writes these |

`merge.py` adds two fields:
- `quote_ok`: the quote appears in the snapshot after normalization; for INFERENCE rows, all inputs resolve.
- `verification`: the most severe verdict across lenses.

A row with `quote_ok` False or verification `unsupported`/`contradicted` is unusable, and so is a calc row with an unusable input: calc.py refuses it as an input and resolve.py blocks a deliverable that cites it (`unusable`).

## Job result (`jobs/<id>.result.json`, written by the agent)
`{"status": "complete|not_found|blocked", "summary": "...", "searches": [], "routes": [], "outputs": [], "leads": [], "gaps": [], "conflicts": [], "counts": {}}`
- Paths in `outputs` are relative to the run folder (e.g. `deliverables/memo.md`).
- `complete` for collect and datapull jobs needs at least one found row. For other jobs it needs `outputs` that exist.
- `not_found` needs `searches`. `blocked` needs `routes`.
- `jobs.py validate` writes `<id>.done`. After 3 bad attempts the job becomes `<id>.failed` and is reported as a gap. A missing result file is not an attempt.
- A failed validation moves the result aside as `<id>.result.rejected-<n>.json`, so the agent must write a fresh result.json on retry.
- A result older than the job spec is ignored as stale.
- Editing a job spec resets its attempts.

## Job specs (`jobs.py new <run> <type> '<json>'`)
- collect: `{"question", "items": ["K01"], "scope", "exclude", "geo", "langs": ["en","es"], "budget": {"searches": 15, "fetches": 15, "firecrawl_searches": 10}, "hints": []}`
- datapull: `{"recipe": "qcew|cbp|fred", "params": {}, "items": []}`. The conductor runs `govdata.py pull` itself, then writes the result.
- verify: `{"claims": ["c01-003", "..."], "lenses": ["refetch", "numbers", "contrary"]}`, with 5–10 claims per job
- write: `{"deliverable": "deliverables/memo.md", "playbooks": ["market-trend"], "fix_list": []}` (`fix_list`: the items a fix round must address; empty for the first draft)
- grade: `{"deliverable": "deliverables/memo.md"}`

## Search log (`searchlog/<job>.tsv`)
Columns: `tool, lang, query, results, kept`. `tool` is exactly one of `websearch`, `firecrawl`, `api`.

## Citecheck (`verification/citecheck.json`, by `citecheck.py`)
`{"urls", "unfetched", "results", "unknown", "dead_without_archive"}`
- Rows from datapull jobs (job letter `d`) are skipped: they cite keyed API URLs, and their proof is the saved raw response.
- `unknown`: URLs answering HTTP 401, 403, 429, 999 or status 0. The site refused the check, so they are not counted dead. The memo's Residue lists them as unchecked.
- `dead_without_archive`: dead URLs (other statuses) with no Wayback copy.
- The exit code is 1 only when `unfetched` is non-empty.

## Verdicts (`verification/<job>.verdicts.jsonl`)
`{"id", "lens": "refetch|numbers|contrary", "verdict": "supported|partial|unsupported|contradicted|unverified", "passage", "note"}`
- One JSON object per line and nothing else. `jobs.py validate` rejects a verify result whose file has no line with an `id` and one of these verdicts; `merge.py` skips malformed lines with a warning.

## Coverage (`coverage.json`, by `merge.py`)
An item is **met** when all of these hold:
- it has qualifying rows (found, quote_ok, not INFERENCE);
- either ≥2 distinct origins among FACT rows, OR ≥1 FACT row rated A/B;
- no row for it is verified unsupported or contradicted.

CLAIM rows (vendor or self-reported) never meet an item alone.

## Who writes what
Only scripts write `STATUS.md`, `ledger.csv`, `checklist.json`, `coverage.json` and `*.done`. Each agent writes only its own job's files.
