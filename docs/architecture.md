# Architecture

```
SEC APIs ──download_sec.py (User-Agent, ≤4 req/s, retries, cache)──► data/raw/sec/*.json        (bronze)
FRED     ──download_fred.py──────────────────────────────────────► data/raw/fred/*.csv
PDFs     ──manual─────────────────────────────────────────────────► data/raw/reports/*.pdf
                │
                ▼
flatten_facts.py (PySpark, MapType schema; pandas fallback) ──► data/lake/silver/company_facts (Parquet / Delta, by taxonomy)
                │
normalize_financials.py ──► core.fact_financial_statements (+ restatements, dims) and data/lake/gold/*.parquet
                │
checks.py ──► core.data_validation_log         ratios.py ──► core.fact_financial_ratios (+ peer median / percentile)
load_fred.py ──► core.fact_macro_indicators ──► stress.py ──► core.fact_risk_scenarios / fact_stress_results / fact_monte_carlo
                                                     └──► excel_model.py ──► excel/finscope_stress_model.xlsx (live formulas)
run_esg.py (table parser + LLM extractor, citation check, side-by-side scoring) ──► esg.fact_esg_disclosures + esg.fact_disclosure_evidence
                │
     Power BI · Streamlit · Excel
```

| Layer | Where | Format |
|---|---|---|
| Bronze | `data/raw` | JSON / CSV / PDF exactly as downloaded |
| Silver | `data/lake/silver/company_facts` | Parquet (Delta on Databricks), one row per XBRL fact, partitioned by taxonomy |
| Gold | PostgreSQL `core`, `esg` + `data/lake/gold` | Clean statements, ratios, scenarios, disclosures |

Databricks: `databricks/01_flatten_company_facts.py` runs the same flatten step as a notebook writing a Delta table
(with `DESCRIBE HISTORY` for versioning). Snowflake could replace PostgreSQL; nothing here is PostgreSQL-specific except the loader.
