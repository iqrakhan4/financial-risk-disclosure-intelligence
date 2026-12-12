# Data sources

| Source | What | Size used | Terms |
|---|---|---|---|
| SEC EDGAR company facts API `data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | Every XBRL-tagged number from 10-K / 10-Q filings | 30 companies, 801,572 facts | US government data, free to use; SEC fair-access policy: identify yourself, ≤10 requests/second |
| SEC submissions API `data.sec.gov/submissions/CIK##########.json` | Company name, SIC industry, fiscal year end, filing history | 30 files | as above |
| FRED `fred.stlouisfed.org/graph/fredgraph.csv?id=SERIES` | 12 macro series 1990–2026 | 61,392 observations | Some series are copyrighted by their owners (e.g. Moody's spread); not redistributed here |
| Company sustainability reports (PDF) | GHG emissions disclosures | 4 reports (UPS, Colgate-Palmolive, J&J, Microsoft) | Company copyright; not redistributed |

Download everything: `set SEC_USER_AGENT=Your Name you@example.com` then `python run_pipeline.py --download`.
Sustainability PDFs are downloaded by hand into `data/raw/reports/` (file names are listed in `src/esg/extract.py`).

`data/sample/` (committed) holds 2 companies and 3 FRED series so tests and CI run without downloads.

## Quirks found in the SEC data
| Quirk | Handling |
|---|---|
| `fy` is the fiscal year of the *filing*, not of the value (a 2025 10-K repeats 2024 figures tagged fy=2025) | fiscal year taken from the period end date |
| The same tag holds quarterly, year-to-date and annual values | duration filter: 330–400 days annual, 80–100 days quarterly |
| Companies use different tags for the same item, and change tags over time | ranked candidate tags in `config/metrics.yml`; tag used is stored |
| General Mills tags $2.1bn under `Revenues` but its $19bn total under another tag | revenue takes the largest candidate |
| Oracle tags a full-year revenue figure with Q4 dates in one filing | revenue "quarters" above 60% of the year are dropped and Q4 is derived |
| Q4 is rarely filed separately | Q4 = full year − Q1 − Q2 − Q3, flagged `derived` |
| Values are recast in later filings (spin-offs, restatements) | latest filing used; first-reported value kept; changes >0.5% logged (129) |
| Most pharma companies do not report operating income | EBIT = pretax income + interest expense, flagged derived |
| ExxonMobil moved under a new holding company in 2026 (new CIK 2115436) | history is under the old CIK 34088; `legacy_ciks` in `config/companies.yml` |
