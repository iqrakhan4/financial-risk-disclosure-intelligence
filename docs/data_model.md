# Data model

| Table | Grain | Rows (full run) |
|---|---|---|
| core.dim_company | company | 30 |
| core.dim_financial_metric | standard metric | 23 |
| core.dim_reporting_period | company × fiscal year × quarter | 1,050 |
| core.fact_financial_statements | company × metric × fiscal year × quarter (FY, Q1–Q4) | 6,916 |
| core.fact_restatements | value that changed after first publication | 129 |
| core.fact_financial_ratios | company × fiscal year × ratio (2021–2025) | 4,155 |
| core.fact_macro_indicators | FRED series × date | 61,392 |
| core.fact_risk_scenarios | scenario (base / adverse / severe) | 3 |
| core.fact_stress_results | company × scenario | 108 |
| core.fact_monte_carlo | company | 27 |
| core.data_validation_log | check × company × year | 2,358 |
| esg.fact_esg_disclosures | company × year × metric × extractor | 36 |
| esg.fact_disclosure_evidence | disclosure (page, quote, citation verified) | 36 |

Key columns in fact_financial_statements: value, unit, source_tag (XBRL tag used), accession_number (SEC filing id),
form, filed, first_reported_value, first_filed, times_reported, derived.
