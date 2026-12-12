-- FinScope warehouse
--   ops         pipeline log
--   core        dimensions and facts used by reports
--   esg         disclosure extraction results and evidence
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS esg;

CREATE TABLE IF NOT EXISTS ops.pipeline_runs (
    run_id BIGSERIAL PRIMARY KEY, step TEXT, status TEXT, rows_processed BIGINT,
    duration_sec NUMERIC(10,2), details TEXT, run_at TIMESTAMP DEFAULT now());

CREATE TABLE IF NOT EXISTS core.dim_company (
    ticker TEXT PRIMARY KEY, cik TEXT, company_name TEXT, sector TEXT, sic TEXT, sic_description TEXT,
    fiscal_year_end TEXT, exchange TEXT, latest_10k_filed DATE);

CREATE TABLE IF NOT EXISTS core.dim_financial_metric (
    metric TEXT PRIMARY KEY, statement TEXT, period_type TEXT, candidate_tags TEXT);

CREATE TABLE IF NOT EXISTS core.dim_reporting_period (
    period_id TEXT PRIMARY KEY, ticker TEXT, fiscal_year INT, fiscal_quarter TEXT, period_start DATE, period_end DATE);

-- one row per company x metric x period, as currently reported (latest filing)
CREATE TABLE IF NOT EXISTS core.fact_financial_statements (
    ticker TEXT, metric TEXT, fiscal_year INT, fiscal_quarter TEXT, period_start DATE, period_end DATE,
    value NUMERIC, unit TEXT, source_tag TEXT, accession_number TEXT, form TEXT, filed DATE,
    first_reported_value NUMERIC, first_filed DATE, times_reported INT, derived BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (ticker, metric, fiscal_year, fiscal_quarter));

CREATE TABLE IF NOT EXISTS core.fact_restatements (
    ticker TEXT, metric TEXT, fiscal_year INT, fiscal_quarter TEXT, original_value NUMERIC, restated_value NUMERIC,
    change_pct NUMERIC, original_accession TEXT, restated_accession TEXT, original_filed DATE, restated_filed DATE);

CREATE TABLE IF NOT EXISTS core.fact_financial_ratios (
    ticker TEXT, fiscal_year INT, ratio TEXT, category TEXT, value NUMERIC, peer_median NUMERIC, peer_percentile NUMERIC,
    PRIMARY KEY (ticker, fiscal_year, ratio));

CREATE TABLE IF NOT EXISTS core.fact_macro_indicators (
    series_id TEXT, series_name TEXT, observation_date DATE, value NUMERIC, PRIMARY KEY (series_id, observation_date));

CREATE TABLE IF NOT EXISTS core.fact_risk_scenarios (
    scenario TEXT PRIMARY KEY, revenue_shock NUMERIC, cost_inflation NUMERIC, rate_shock_pp NUMERIC, basis TEXT);

CREATE TABLE IF NOT EXISTS core.fact_stress_results (
    ticker TEXT, scenario TEXT, fiscal_year INT, revenue NUMERIC, operating_costs NUMERIC, ebit NUMERIC,
    interest_expense NUMERIC, pretax_profit NUMERIC, interest_coverage NUMERIC, ebit_change_pct NUMERIC,
    PRIMARY KEY (ticker, scenario));

CREATE TABLE IF NOT EXISTS core.fact_monte_carlo (
    ticker TEXT PRIMARY KEY, simulations INT, coverage_p05 NUMERIC, coverage_p50 NUMERIC, coverage_p95 NUMERIC,
    share_below_1_5x NUMERIC, share_ebit_negative NUMERIC);

CREATE TABLE IF NOT EXISTS core.data_validation_log (
    check_id TEXT, ticker TEXT, fiscal_year INT, fiscal_quarter TEXT, metric TEXT, severity TEXT, passed BOOLEAN,
    detail TEXT, checked_at TIMESTAMP DEFAULT now());

CREATE TABLE IF NOT EXISTS esg.fact_esg_disclosures (
    disclosure_id BIGSERIAL PRIMARY KEY, ticker TEXT, report_file TEXT, reporting_year INT, category TEXT, metric TEXT,
    value NUMERIC, unit TEXT, boundary TEXT, method TEXT, extractor TEXT, confidence NUMERIC,
    review_status TEXT DEFAULT 'unverified', reviewed_by TEXT, reviewed_at TIMESTAMP);

CREATE TABLE IF NOT EXISTS esg.fact_disclosure_evidence (
    disclosure_id BIGINT, page INT, quote TEXT, citation_verified BOOLEAN);
