# FinScope — Financial Risk & Corporate Disclosure Intelligence

FinScope pulls official financial data for **30 US companies** straight from the SEC's APIs (**801,572 XBRL facts**),
turns it into clean, traceable financial statements for fiscal years 2021–2025, checks it with **2,358 accounting
and data checks**, calculates **30 ratios** with sector benchmarks, and stress-tests every company against the worst
economic moves on record since 1990 (from FRED). A disclosure module reads sustainability reports and extracts
greenhouse-gas figures **with a page citation and verbatim quote for every number**.

![Stress testing](dashboards/screenshots/03_stress_testing.png)

## Results

| Area | Result |
|---|---|
| Ingestion | 30 companies' company-facts JSON (120 MB) flattened by **PySpark** into 801,572 rows (Parquet; Delta on Databricks). A pandas engine gives identical output for laptops without Java. |
| Statements | 6,916 values: 4,588 annual + 2,328 quarterly (460 Q4 figures derived as year − Q1−Q3). Every value keeps its XBRL tag and SEC accession number. **129** values changed after first publication and are logged as restatements. |
| Validation | 2,358 checks. Error-level pass rate **97.8%**; **every failure is ExxonMobil**, which moved to a new SEC id in 2026 (fix: legacy CIK). The checks found and led to fixes for a General Mills tagging trap and a mis-dated Oracle revenue fact. |
| Ratios | 30 ratios in 7 groups (profitability, liquidity, solvency, efficiency, growth, cash flow, risk), 4,155 values, sector median and percentile for each. |
| Stress test | Severe scenario = worst 12-month moves 1990–2025: output −17.3% (Apr 2020), inflation 9.0% (Jun 2022), rates +4.5pp (Apr 2023). Median EBIT falls **51%**; **9 of 27** companies drop below 1.5x interest cover. 1,000-run Monte Carlo per company from real macro history. |
| Excel | `excel/finscope_stress_model.xlsx`: live formulas (190), yellow input cells; matches the Python model to 1e-13. |
| Climate disclosures | 4 reports. Rule-based extractor: **36/36** disclosed values found, **0** invented for the 6 items the reports do not disclose (J&J and Microsoft show them only as charts), **100%** of citations verified. *Developed on the same reports — not an independent test.* An **LLM extractor (Claude API)** runs on the same pages with the same citation check and is scored side by side ([setup](docs/llm_setup.md)). |

Full numbers: [`reports/results_summary.json`](reports/results_summary.json)

## Architecture
```
SEC APIs / FRED / PDFs ─► data/raw (bronze) ─► PySpark flatten ─► data/lake/silver (Parquet/Delta)
     ─► normalise (tags, fiscal years, restatements, Q4) ─► PostgreSQL core.* (gold)
     ─► validation · ratios · FRED-calibrated stress test + Monte Carlo · Excel model
     ─► disclosure extraction (rule parser + Claude LLM) with citation checks ─► esg.*
     ─► Power BI · Streamlit · Excel
```
Details: [`docs/architecture.md`](docs/architecture.md) · SEC data quirks and how they are handled: [`data/sources.md`](data/sources.md)

## Tech stack
Python (pandas, PySpark, pyarrow, SQLAlchemy, pypdf, openpyxl) · REST APIs (SEC EDGAR, FRED) · PostgreSQL · Parquet / Delta Lake ·
Databricks notebook · LLM (Anthropic Claude API) · Streamlit · Power BI · Excel · Docker · GitHub Actions · pytest

## Run it
```bash
python -m venv .venv
.venv\Scripts\activate              # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
docker compose up -d
copy .env.example .env              # put your name and email in SEC_USER_AGENT

python run_pipeline.py --download   # first time: downloads SEC + FRED (~2 min), then runs everything
python run_pipeline.py              # later runs (~25 s)
python run_pipeline.py --engine pandas   # if PySpark/Java is not installed (common on Windows)
streamlit run app/streamlit_app.py
pytest -q
```
Sustainability PDFs go in `data/raw/reports/` by hand (names in `src/esg/extract.py`).
LLM extractor: put `ANTHROPIC_API_KEY` in `.env` and run `python -m src.esg.run_esg` — full steps in [`docs/llm_setup.md`](docs/llm_setup.md). Without a key it is skipped.
On Databricks: run `databricks/01_flatten_company_facts.py` to build the same table as Delta.

## Honest limitations
Stress results are a sensitivity model, not a probability of default; assumptions are in `config/stress_assumptions.yml`.
EBIT includes one-off impairments (Kraft Heinz, Intel), which a credit analyst would adjust. Banks and insurers are excluded.
See [`docs/limitations.md`](docs/limitations.md).

Data: SEC EDGAR (public), FRED (St. Louis Fed; series owners' terms apply), company sustainability reports (not redistributed).
