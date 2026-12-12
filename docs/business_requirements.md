# Business requirements

## Problem
Credit and research analysts spend hours copying numbers from annual reports into spreadsheets before any
analysis starts, and they rarely know whether a number was later restated. They also need to show how a
company would cope with a downturn, and increasingly to report climate disclosures with sources.

## Users and questions
| User | Question |
|---|---|
| Credit analyst | Can this company keep paying its interest if revenue falls and rates rise? |
| Equity / research analyst | How do margins, leverage and growth compare with sector peers over five years? |
| Risk manager | Which companies in the portfolio fall below 1.5x interest cover in a severe scenario? |
| ESG analyst | What Scope 1, 2 and 3 emissions does each company report, on which page? |
| Data owner | Are the numbers complete, consistent and traceable to a filing? |

## Requirements
1. Collect financial data automatically from official sources (SEC EDGAR, FRED), respecting fair-access rules.
2. Standardise different XBRL tags into one taxonomy; keep the original tag and filing id for every value.
3. Handle amended and restated filings, fiscal years that do not end in December, and quarterly vs annual values.
4. Validate accounting identities and data completeness; log every failure.
5. Calculate profitability, liquidity, solvency, efficiency, growth, cash-flow and risk ratios with peer benchmarks.
6. Run scenario and Monte Carlo stress tests with transparent, configurable assumptions.
7. Extract climate disclosures with citations; never invent a value; require human verification.
8. Deliver through Power BI, Excel (live formulas) and a Streamlit app.

## Out of scope
Banks and insurers (different balance sheets), probability of default, investment recommendations.
