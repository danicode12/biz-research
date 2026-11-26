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
- **Run the OCPR search yourself, never in a research agent.** In auto mode the permission classifier refused research agents' `/contract/search` POST as "Unauthorized Access" (2 runs, 10 calls). The conductor runs it in its own session, where the owner can approve the call: at plan time, or as a data pull (SKILL.md §3.1: a `datapull` job, the `fetch.py get` call above with that job's ID, then a found row for each total with `ledger_add.py`). Research agents get the saved result (its `sources/` path in their `hints`) and only the plain-GET contract detail pages.

## Search rules
- Search in **Spanish and English**. Spanish and English results overlap little.
- Spanish/local queries also go to Firecrawl (see sources.md).
- Watch for built-in search collapsing onto one brand's site (e.g. ten Rentokil pages).
- Mainland US benchmarks need a transferability caveat: labor costs, licensing (e.g. Ley 132 for pest control), climate, hurricanes, outmigration.
