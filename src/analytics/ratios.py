"""Financial ratio engine: 28 ratios in 7 groups, plus sector peer median and percentile.

Ratios that do not mean anything for a company are left empty, not forced:
  * return on equity and debt-to-equity when equity is zero or negative (common after large buybacks)
  * inventory turnover when the company carries no inventory (software)
"""
import json

import numpy as np
import pandas as pd

from src.config import ANALYSIS_YEARS, REPORTS_DIR, load_yaml
from src.db import engine, pipeline_step, query

CATEGORY = {
    "gross_margin": "Profitability", "operating_margin": "Profitability", "net_margin": "Profitability",
    "ebitda_margin": "Profitability", "return_on_assets": "Profitability", "return_on_equity": "Profitability",
    "current_ratio": "Liquidity", "quick_ratio": "Liquidity", "cash_ratio": "Liquidity",
    "working_capital": "Liquidity", "working_capital_to_assets": "Liquidity",
    "debt_to_equity": "Solvency", "debt_to_assets": "Solvency", "net_debt_to_ebitda": "Solvency",
    "liabilities_to_assets": "Solvency", "equity_multiplier": "Solvency",
    "asset_turnover": "Efficiency", "inventory_turnover": "Efficiency", "receivables_turnover": "Efficiency",
    "days_sales_outstanding": "Efficiency",
    "revenue_growth": "Growth", "net_income_growth": "Growth", "revenue_cagr_3y": "Growth",
    "free_cash_flow": "Cash flow", "fcf_margin": "Cash flow", "cash_conversion": "Cash flow",
    "capex_to_revenue": "Cash flow", "dividend_payout": "Cash flow",
    "interest_coverage": "Risk", "earnings_volatility": "Risk",
}


def div(a, b):
    with np.errstate(divide="ignore", invalid="ignore"):
        out = a / b
    return out.where(np.isfinite(out))


def compute():
    df = query("SELECT ticker, fiscal_year, metric, value FROM core.fact_financial_statements WHERE fiscal_quarter='FY'")
    w = df.pivot_table(index=["ticker", "fiscal_year"], columns="metric", values="value", aggfunc="first").astype(float)
    # make sure every metric column exists (a small company set may not report some items at all)
    all_metrics = set(load_yaml("metrics.yml")) | {"ebit"}
    w = w.reindex(columns=sorted(set(w.columns) | all_metrics)).sort_index()
    prev = w.groupby(level="ticker").shift(1)
    avg = lambda m: (w[m] + prev[m]) / 2  # noqa: E731  (average of opening and closing balance)
    debt = w.get("long_term_debt", 0).fillna(0) + w.get("short_term_debt", 0).fillna(0)
    ebit = w["ebit"]                                   # operating income, or pretax + interest (see normalize)
    ebitda = ebit + w["depreciation_amortization"].fillna(0)
    equity_ok = w["total_equity"] > 0
    cogs = w["cost_of_revenue"]
    gp = w["gross_profit"].fillna(w["revenue"] - cogs)
    liab = w["total_liabilities"].fillna(w["liabilities_and_equity"] - w["total_equity"])
    fcf = w["operating_cash_flow"] - w["capex"].fillna(0)

    r = pd.DataFrame(index=w.index)
    r["gross_margin"] = div(gp, w["revenue"])
    r["operating_margin"] = div(ebit, w["revenue"])
    r["net_margin"] = div(w["net_income"], w["revenue"])
    r["ebitda_margin"] = div(ebitda, w["revenue"])
    r["return_on_assets"] = div(w["net_income"], avg("total_assets"))
    r["return_on_equity"] = div(w["net_income"], avg("total_equity")).where(equity_ok & (prev["total_equity"] > 0))
    r["current_ratio"] = div(w["current_assets"], w["current_liabilities"])
    r["quick_ratio"] = div(w["current_assets"] - w["inventory"].fillna(0), w["current_liabilities"])
    r["cash_ratio"] = div(w["cash"], w["current_liabilities"])
    r["working_capital"] = w["current_assets"] - w["current_liabilities"]
    r["working_capital_to_assets"] = div(r["working_capital"], w["total_assets"])
    r["debt_to_equity"] = div(debt, w["total_equity"]).where(equity_ok)
    r["debt_to_assets"] = div(debt, w["total_assets"])
    r["net_debt_to_ebitda"] = div(debt - w["cash"], ebitda).where(ebitda > 0)
    r["liabilities_to_assets"] = div(liab, w["total_assets"])
    r["equity_multiplier"] = div(w["total_assets"], w["total_equity"]).where(equity_ok)
    r["asset_turnover"] = div(w["revenue"], avg("total_assets"))
    r["inventory_turnover"] = div(cogs, avg("inventory")).where(w["inventory"] > 0)
    r["receivables_turnover"] = div(w["revenue"], avg("receivables"))
    r["days_sales_outstanding"] = div(365 * w["receivables"], w["revenue"])
    r["revenue_growth"] = div(w["revenue"] - prev["revenue"], prev["revenue"].abs())
    r["net_income_growth"] = div(w["net_income"] - prev["net_income"], prev["net_income"].abs())
    rev3 = w.groupby(level="ticker")["revenue"].shift(3)
    r["revenue_cagr_3y"] = (div(w["revenue"], rev3)) ** (1 / 3) - 1
    r["free_cash_flow"] = fcf
    r["fcf_margin"] = div(fcf, w["revenue"])
    r["cash_conversion"] = div(w["operating_cash_flow"], w["net_income"]).where(w["net_income"] > 0)
    r["capex_to_revenue"] = div(w["capex"], w["revenue"])
    r["dividend_payout"] = div(w["dividends_paid"], w["net_income"]).where(w["net_income"] > 0)
    r["interest_coverage"] = div(ebit, w["interest_expense"]).where(w["interest_expense"] > 0)

    # earnings volatility: coefficient of variation of the last 12 quarterly net incomes
    q = query("""SELECT ticker, fiscal_year, fiscal_quarter, value FROM core.fact_financial_statements
                 WHERE metric = 'net_income' AND fiscal_quarter <> 'FY' ORDER BY ticker, fiscal_year, fiscal_quarter""")
    vol = {}
    for (t, y) in r.index:
        s = q[(q.ticker == t) & (q.fiscal_year <= y) & (q.fiscal_year > y - 3)].value.astype(float)
        if len(s) >= 8 and s.mean() > 0:
            vol[(t, y)] = s.std() / s.mean()
    r["earnings_volatility"] = pd.Series(vol)

    long = r.reset_index().melt(id_vars=["ticker", "fiscal_year"], var_name="ratio", value_name="value").dropna()
    long = long[long.fiscal_year.isin(ANALYSIS_YEARS)]
    sectors = query("SELECT ticker, sector FROM core.dim_company")
    long = long.merge(sectors, on="ticker")
    grp = long.groupby(["sector", "fiscal_year", "ratio"]).value
    long["peer_median"] = grp.transform("median")
    long["peer_percentile"] = grp.rank(pct=True)
    long["category"] = long.ratio.map(CATEGORY)
    return long


def run():
    with pipeline_step("ratios") as info:
        long = compute()
        with engine().begin() as conn:
            conn.exec_driver_sql("TRUNCATE core.fact_financial_ratios")
        long[["ticker", "fiscal_year", "ratio", "category", "value", "peer_median", "peer_percentile"]].to_sql(
            "fact_financial_ratios", engine(), schema="core", if_exists="append", index=False, chunksize=5000)
        latest = long[long.fiscal_year == max(long.fiscal_year)]
        sector_view = latest[latest.ratio.isin(["operating_margin", "net_debt_to_ebitda", "interest_coverage", "revenue_growth"])] \
            .groupby(["sector", "ratio"]).value.median().unstack().round(3)
        (REPORTS_DIR / "ratios_summary.json").write_text(json.dumps({
            "ratios": int(long.ratio.nunique()), "values": int(len(long)), "companies": int(long.ticker.nunique()),
            "sector_medians_latest_year": sector_view.to_dict(orient="index")}, indent=2, default=float))
        info["rows"] = len(long)
        print(f"  {long.ratio.nunique()} ratios, {len(long):,} values for {long.ticker.nunique()} companies")
        print(sector_view.to_string())
    return long


if __name__ == "__main__":
    run()
