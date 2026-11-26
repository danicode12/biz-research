# Geography: Puerto Rico

## Data coverage (checked 2026-11-07)
| Dataset | PR covered? | Notes |
|---|---|---|
| BLS QCEW | yes, island and municipio | keyless CSV; 561710 2025Q1 = 92 establishments |
| Census CBP | yes | 2022: 90 establishments, 633 employees in 561710 |
| BLS OEWS | yes | wages by occupation |
| 2022 Economic Census of Island Areas | yes | receipts by NAICS, by municipio |
| PRCS / PUMS-PR | yes | household data |
| USAspending | yes | federal contracts |
| Census Nonemployer Statistics | **no**, PR excluded | do not cite it for PR |
| BEA PR GDP | **discontinued** after the Sept 2025 release | use JP or Instituto de Estadísticas |
| Indeed Hiring Lab postings | **no** | |
| Tavily country filter | **no PR** | |

PR government sources: Junta de Planificación (jp.pr.gov), Instituto de Estadísticas (estadisticas.pr; WebFetch fails on its TLS, so use Jina), indicadores.pr (check each dataset's date), DDEC, OGPe (permits), ASG and OCPR (contracts and bids).

Benchmarks and channels for PR:
- **Island analogue first:** Hawaii (Census receipts and product shares by NAICS, costs, climate-driven demand) transfers better than a mainland state; then Florida for climate and pests. Say which and why.
- **Public buyers:** besides the ASG multi-award pools, exempt entities (e.g. AEP, the public corporations, the municipios) can buy by price request ("solicitud de cotización") from firms outside the pool. OCPR's Registro de Contratos lists those contracts too: when a public channel matters, size the pool and the price-request contracts separately, and say which one a newcomer can enter.
- **Hurricanes:** the base rate of storms passing near Puerto Rico comes from NOAA's HURDAT2 or Historical Hurricane Tracks, never from memory.
- **OCPR's registry:** contract detail pages (`/contract/details?contractid=...`) are plain GETs. The search (`/contract/search`) is a POST that needs the home page's `__RequestVerificationToken`: `fetch.py get RUN <job> 'https://consultacontratos.ocpr.gov.pr/contract/search' --post @<body file> --post-json --token-from 'https://consultacontratos.ocpr.gov.pr/'`. The body is the site's own JSON (a form body gets "500 Error Interno del Servidor"): `{"draw": 1, "start": 0, "length": 1000, "ContractorName": "EXTERMINATING", "columns": [], "order": []}`, or `"ServiceId": 123` (SERVICIOS DE FUMIGACIÓN) with `"DateOfGrantFrom": "01/07/2022"` (dd/mm/yyyy); page with `start`. The answer's `recordsFiltered` is the total. Worked in the 2026-11-08 Deep run (2,660 and 748 records).
- **Run the OCPR search yourself, never in a research agent.** In auto mode the permission classifier refused research agents' `/contract/search` POST as "Unauthorized Access" (2 runs, 10 calls). The conductor runs it in its own session, where the owner can approve the call, as a data pull (SKILL.md §3.1: a `datapull` job, the `fetch.py get` call above with that job's ID, then a found row for each total with `ledger_add.py`). Research agents get the saved result (its `sources/` path in their `hints`) and only the plain-GET contract detail pages. A verifier's refetch of an OCPR search row repeats the same POST (`fetch.py replay`), which is refused in agents too, so expect those rows to end `unverified`. For each OCPR total the memo leans on, replay it yourself before the write job (`fetch.py replay RUN <the datapull job> <row>`: the new snapshot must show the same `recordsFiltered`), and say in the Method that the conductor re-ran it, not an independent verifier; a total you did not replay is unverified, and the Method says so.

## Federal-first data (tested 2026-11)
Start from federal and official series, which cover PR better than most PR portals.

Sources that work for PR:
- **BLS QCEW:** area 72000 (island) and 72xxx (municipios), municipio × 6-digit NAICS. Suppression code N is common; 72999 is "unknown municipio".
- **Census CBP** and **ACS/PRCS 5-year:** geography `state:72` (municipios are its counties).
- **FEMA Public Assistance:** project level. Municipio names have no accents, and a "Statewide" bucket holds island-wide projects.
- **USAspending:** filter by award type (contracts, grants, loans) before counting.
- **SBA 7(a)/504** loans, **FMCSA** carriers, **FDIC** banks and branches.
- **indicadores.pr (CKAN):** monthly IVU retail sales. IVU growth includes compliance (collection) effects: cross-check it against QCEW before calling it demand.
- **Junta de Planificación Indicadores** xlsx: the filename changes with each release, so find it from the page, never a saved link.
- **Corporate registry:** `rceapi.estado.pr.gov/api/corporation/search`, anonymous: a POST with the header `Origin: https://rcp.estado.pr.gov`. It finds firms by name; it cannot list firms by date or NAICS.

Gaps to declare up front (in the plan, not discovered mid-run):
- No live permit pipeline: OGPe needs a login and PEMAS has been frozen since 2016. Proxies: FEMA PA, annual Census BPS, municipal ArcGIS.
- No Act 60 decree list.
- No islandwide CRIM property records (Bayamón's ArcGIS roll works).
- Census ZBP returns 204 (no content) for PR.
- BEA, HUD, OSHA and FCC APIs need free keys: ask the owner at plan time.

Never trust:
- A Python TLS error as proof a PR site is dead: try curl or Jina first.
- A "weekly update" label: query `max(date)` to see how fresh the data is.
- Monthly BPS county files for PR: they exclude it.
- NCUA as the PR credit-union universe: COSSEC regulates about 100 cooperativas that NCUA does not list.

## Search rules
- Search in **Spanish and English**. Spanish and English results overlap little.
- Spanish/local queries also go to Firecrawl (see sources.md).
- Watch for built-in search collapsing onto one brand's site (e.g. ten Rentokil pages).
- Mainland US benchmarks need a transferability caveat: labor costs, licensing (e.g. Ley 132 for pest control), climate, hurricanes, outmigration.
