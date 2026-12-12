# Power BI build kit — FinScope

1. `python run_pipeline.py`, then Power BI Desktop → **Get data → PostgreSQL** → `localhost`, database `finscope`.
2. Import from schema `core`: dim_company, dim_reporting_period, dim_financial_metric, fact_financial_statements,
   fact_financial_ratios, fact_restatements, fact_macro_indicators, fact_risk_scenarios, fact_stress_results,
   fact_monte_carlo, data_validation_log; from `esg`: fact_esg_disclosures, fact_disclosure_evidence.
3. Relationships: every `ticker` → dim_company[ticker]; fact_disclosure_evidence[disclosure_id] → fact_esg_disclosures[disclosure_id];
   fact_financial_statements[metric] → dim_financial_metric[metric].
4. Power Query: scale money columns to USD millions (`value / 1e6`) in a new column; set observation_date as Date.
5. Paste measures from `measures.dax`.

| Page | Visuals |
|---|---|
| **Financial Health** | Company slicer · cards: Revenue, EBIT Margin, Net Income, Revenue Growth % · clustered column: revenue/EBIT/net income by year · line: Quarterly Revenue · table with source_tag and accession_number (traceability) |
| **Industry Benchmarking** | Ratio and year slicers · bar: Ratio Value by company with Peer Median as a constant line · matrix: company × ratio with conditional formatting on Above Peer Median · scatter: operating_margin vs net_debt_to_ebitda, size = revenue, legend = sector |
| **Risk Intelligence** | cards: Interest Coverage, Net Debt to EBITDA, Earnings Volatility · table of failed validation checks · bar: MC Share Below 1.5x |
| **Stress Testing** | Scenario slicer (base / adverse / severe / reported) · bar: Stressed Coverage by company with a 1.5x reference line · card: Companies Below 1.5x · table: fact_risk_scenarios with basis text · **What-if parameter** "Revenue shock" (−30%…+10%) driving a DAX version of the stress formula for one selected company |
| **ESG Intelligence** | Company slicer · line: Scope 1, Scope 2 Market, Scope 3 by year · table with page and quote (from evidence) and review_status · note that units and boundaries differ, so no cross-company ranking |
| **Research & Data Quality** | cards: Checks Run, Error Pass Rate, Open Warnings, Restatements · matrix: check_id × company (pass/fail) · table: restatements with original vs restated value |

Drill-through from any company on Benchmarking to Financial Health. RLS demo: role `Energy analyst` with filter `dim_company[sector] = "Energy"`.
Export page images to `dashboards/screenshots/`.
