# Data dictionary

## Standard metrics (config/metrics.yml)
| Metric | Statement | Type | Candidate XBRL tags (first found wins, revenue = largest) |
|---|---|---|---|
| revenue | income | duration | Revenues, RevenueFromContractWithCustomerExcludingAssessedTax, SalesRevenueNet, … |
| cost_of_revenue | income | duration | CostOfRevenue, CostOfGoodsAndServicesSold, … |
| operating_income | income | duration | OperatingIncomeLoss |
| ebit | income | duration | operating_income, else pretax_income + interest_expense (derived) |
| interest_expense | income | duration | InterestExpense, InterestExpenseNonoperating, … |
| pretax_income, income_tax, net_income | income | duration | … |
| depreciation_amortization, operating_cash_flow, capex, dividends_paid | cash flow | duration | … |
| total_assets, current_assets, cash, inventory, receivables | balance | instant | … |
| total_liabilities, current_liabilities, long_term_debt, short_term_debt, total_equity, liabilities_and_equity | balance | instant | … |

## Ratios (30)
Profitability: gross_margin, operating_margin (EBIT / revenue), net_margin, ebitda_margin, return_on_assets, return_on_equity ·
Liquidity: current_ratio, quick_ratio, cash_ratio, working_capital, working_capital_to_assets ·
Solvency: debt_to_equity, debt_to_assets, net_debt_to_ebitda, liabilities_to_assets, equity_multiplier ·
Efficiency: asset_turnover, inventory_turnover, receivables_turnover, days_sales_outstanding ·
Growth: revenue_growth, net_income_growth, revenue_cagr_3y ·
Cash flow: free_cash_flow, fcf_margin, cash_conversion, capex_to_revenue, dividend_payout ·
Risk: interest_coverage (EBIT / interest), earnings_volatility (std / mean of last 12 quarterly net incomes).
Returns and balance-sheet turnover use the average of opening and closing balances.

## Validation checks
V1 core metrics present · V2 assets = liabilities and equity · V3 liabilities + equity components (warning) ·
V4 positive revenue/assets, current ≤ total assets · V5 abnormal year-on-year change (warning) ·
V6 fiscal year is 52/53 weeks · V7 four filed quarters add up to the year · V8 no conflicting values inside one filing (warning)

## ESG disclosure fields
ticker, report_file, reporting_year, category, metric (scope1, scope2_market, scope2_location, scope1_2, scope3),
value, unit (as reported, e.g. thousand tCO2e), boundary, method, extractor (rules / llm), confidence,
review_status (unverified / verified / rejected), evidence page and verbatim quote, citation_verified.
