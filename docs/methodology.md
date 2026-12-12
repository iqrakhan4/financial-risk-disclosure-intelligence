# Methodology

## 1. Ingestion and flattening
SEC company-facts JSON nests values as facts → taxonomy → concept → unit → list. PySpark reads all files with an
explicit schema that uses MapType for the concept level, then explodes it into one row per value (801,572 rows for
30 companies). A pandas version produces identical output (same row count, same sum of values, same counts per
company and concept — checked) for machines without Java.

## 2. Normalisation (see data/sources.md for the SEC quirks this handles)
Annual: 10-K values covering 330–400 days, matched to each company's fiscal year ends (dates with ≥5 annual facts).
Instant values must fall exactly on a fiscal year end. Quarterly: 80–100 day values assigned to the fiscal year
whose end follows the quarter. Latest filing wins; first-reported value kept; 129 values changed by >0.5% after first
publication (restatements and recasts, e.g. after spin-offs).

## 3. Validation (2,358 checks)
Error-level pass rate 97.8%. Every error-level failure is ExxonMobil, whose new holding company has only two
quarters of history (fixed by adding the legacy CIK). For the other 29 companies all error-level checks pass. Building
the checks found two real data problems, both fixed: General Mills' `Revenues` tag holds a $2.1bn sub-total, and an
Oracle filing tags full-year revenue with quarter dates (caught because "quarters" summed to 8x the year).

## 4. Stress testing
Scenario sizes come from FRED, 1990–2025: worst 12-month fall in industrial production −17.3% (Apr 2020), worst CPI
inflation 9.0% (Jun 2022), biggest 12-month federal funds rise +4.50pp (Apr 2023). Severe = those moves, adverse = half.
Only inflation above its long-run median (2.6%) squeezes margins. Sector revenue sensitivities, variable cost shares
and the 35% debt repricing share are assumptions in `config/stress_assumptions.yml`.

Severe result: median EBIT falls 51%; 9 of 27 companies drop below 1.5x interest cover. Monte Carlo draws 1,000 macro
years with replacement (keeping each year's output, inflation and rate moves together) plus company-specific noise.

The Excel model reproduces the Python severe scenario to within 1e-13 for all 27 companies (checked after recalculation).

## 5. Climate disclosures
Candidate pages are ranked by GHG keywords, numbers and years. The rule-based parser reads table rows (Scope 1, Scope 2
market/location, Scope 1+2, Scope 3), the year header above them (skipping % change columns) and the unit. Where a report
shows business units and a company total, the largest value is the total. Every value must pass a citation check:
quote on the cited page, number inside the quote.

Answer key: 42 items hand-labelled from the 4 reports — 36 disclosed values (UPS, Colgate) and 6 "not disclosed"
items (J&J and Microsoft show these only as charts or percentages). Result: 36/36 found, 0 wrong, 0 invented, 100% of
citations verified. **Caveat:** the parser was developed on these same reports, so this is not an independent test.

**LLM extractor** (`src/esg/llm_extract.py`): the same top-4 pages are sent to Claude (Anthropic API, `temperature=0`) with instructions to return JSON with a verbatim quote and page for every value and never to estimate or use zero. The code drops items with unknown metrics, non-positive values, odd years, pages that were not sent or no quote; the shared citation check then rejects any quote not on its page. Both extractors are scored on the same answer key and compared value by value (`agreement_rules_vs_llm`). Replies are cached so runs are repeatable and re-runs are free. It needs an API key; see `docs/llm_setup.md`.
