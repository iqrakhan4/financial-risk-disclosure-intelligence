"""Scenario stress testing and Monte Carlo simulation of operating profit and interest coverage.

This is a corporate SENSITIVITY model, not a regulatory stress test and not a probability of default.

Scenarios are calibrated from FRED history (1990-2025), not invented:
  adverse = roughly half of the worst 12-month move on record, severe = the worst move
    revenue shock   <- 12-month change in industrial production (INDPRO) x the sector's sensitivity
    cost inflation  <- 12-month change in the consumer price index (CPIAUCSL) ABOVE its 1990-2025 median
                       (normal inflation is assumed to be passed on in prices)
    rate shock      <- 12-month change in the federal funds rate (DFF)

Model for each company's latest fiscal year (all from its 10-K):
    operating costs = revenue - EBIT (operating income, or pretax income + interest)
    variable costs  = costs x sector variable share (assumption) -> move with revenue
    stressed costs  = (variable x (1 + revenue shock) + fixed) x (1 + cost inflation)
    stressed EBIT   = stressed revenue - stressed costs
    interest        = current interest + debt x repricing share x rate shock
    coverage        = stressed EBIT / stressed interest

Monte Carlo: 1,000 years drawn (with replacement) from the real 1990-2025 macro history, keeping
each year's revenue, inflation and rate moves together, plus company-specific revenue noise.
"""
import json

import numpy as np
import pandas as pd

from src.config import RANDOM_STATE, REPORTS_DIR, load_yaml
from src.db import engine, pipeline_step, query

ASSUMPTIONS = load_yaml("stress_assumptions.yml")
N_SIM = 1000


def macro_annual():
    m = query("SELECT series_id, observation_date, value FROM core.fact_macro_indicators "
              "WHERE series_id IN ('INDPRO','CPIAUCSL','DFF')")
    m["observation_date"] = pd.to_datetime(m.observation_date)
    monthly = m.pivot_table(index=pd.Grouper(key="observation_date", freq="MS"), columns="series_id", values="value").dropna()
    yoy = pd.DataFrame({"output": monthly.INDPRO.pct_change(12), "inflation": monthly.CPIAUCSL.pct_change(12),
                        "rate_change_pp": monthly.DFF.diff(12)}).dropna()
    return yoy[yoy.index < "2026-01-01"]


def calibrate(yoy):
    worst = {"output": yoy.output.min(), "inflation": yoy.inflation.max(), "rate": yoy.rate_change_pp.max()}
    when = {"output": str(yoy.output.idxmin().date()), "inflation": str(yoy.inflation.idxmax().date()),
            "rate": str(yoy.rate_change_pp.idxmax().date())}
    # only inflation ABOVE the long-run median squeezes margins; normal inflation is passed on in prices
    excess = worst["inflation"] - float(yoy.inflation.median())
    scen = pd.DataFrame([
        {"scenario": "base", "revenue_shock": 0.0, "cost_inflation": 0.0, "rate_shock_pp": 0.0,
         "basis": "latest fiscal year repeated; normal inflation assumed passed on in prices"},
        {"scenario": "adverse", "revenue_shock": worst["output"] / 2, "cost_inflation": excess / 2,
         "rate_shock_pp": worst["rate"] / 2, "basis": "half of the worst 12-month moves on record"},
        {"scenario": "severe", "revenue_shock": worst["output"], "cost_inflation": excess, "rate_shock_pp": worst["rate"],
         "basis": f"worst 12-month moves: output {when['output']}, inflation {when['inflation']}, rates {when['rate']}"},
    ])
    return scen, worst, when


def company_inputs():
    fin = query("""SELECT f.ticker, c.sector, f.fiscal_year, f.metric, f.value FROM core.fact_financial_statements f
                   JOIN core.dim_company c USING (ticker) WHERE fiscal_quarter = 'FY'""")
    w = fin.pivot_table(index=["ticker", "sector", "fiscal_year"], columns="metric", values="value", aggfunc="first").astype(float).reset_index()
    for m in ("long_term_debt", "short_term_debt", "ebit", "interest_expense", "revenue"):
        if m not in w:
            w[m] = np.nan
    w = w[w.fiscal_year <= 2025].sort_values("fiscal_year")
    growth = w.groupby("ticker").revenue.pct_change()
    w["rev_growth"] = growth
    noise = w.groupby("ticker").rev_growth.std().rename("growth_sd")
    latest = w.groupby("ticker").tail(1).set_index("ticker").join(noise)
    latest["debt"] = latest.get("long_term_debt", 0).fillna(0) + latest.get("short_term_debt", 0).fillna(0)
    latest["operating_income"] = latest["ebit"]
    need = latest[["revenue", "operating_income", "interest_expense"]].notna().all(axis=1) & (latest.interest_expense > 0)
    return latest[need], latest[~need].index.tolist()


def stress_one(r, revenue_shock, cost_inflation, rate_shock_pp, a=ASSUMPTIONS):
    sens = a["sector_output_sensitivity"][r.sector]
    var_share = a["sector_variable_cost_share"][r.sector]
    shock = sens * np.asarray(revenue_shock)
    rev = r.revenue * (1 + shock)
    costs = r.revenue - r.operating_income
    variable, fixed = costs * var_share, costs * (1 - var_share)
    s_costs = (variable * (1 + shock) + fixed) * (1 + cost_inflation)
    ebit = rev - s_costs
    interest = r.interest_expense + r.debt * a["debt_repricing_share"] * rate_shock_pp / 100
    return rev, s_costs, ebit, interest


def run():
    rng = np.random.default_rng(RANDOM_STATE)
    with pipeline_step("stress_testing") as info:
        yoy = macro_annual()
        scen, worst, when = calibrate(yoy)
        comp, skipped = company_inputs()
        rows = []
        for t, r in comp.iterrows():
            base_cov = r.operating_income / r.interest_expense
            for s in scen.itertuples():
                rev, costs, ebit, interest = stress_one(r, s.revenue_shock, s.cost_inflation, s.rate_shock_pp)
                rows.append({"ticker": t, "scenario": s.scenario, "fiscal_year": int(r.fiscal_year), "revenue": rev,
                             "operating_costs": costs, "ebit": ebit, "interest_expense": interest,
                             "pretax_profit": ebit - interest, "interest_coverage": ebit / interest,
                             "ebit_change_pct": (ebit - r.operating_income) / abs(r.operating_income)})
            rows.append({"ticker": t, "scenario": "reported", "fiscal_year": int(r.fiscal_year), "revenue": r.revenue,
                         "operating_costs": r.revenue - r.operating_income, "ebit": r.operating_income,
                         "interest_expense": r.interest_expense, "pretax_profit": r.operating_income - r.interest_expense,
                         "interest_coverage": base_cov, "ebit_change_pct": 0.0})
        res = pd.DataFrame(rows)

        # Monte Carlo: bootstrap whole macro years so inflation, output and rates stay consistent
        draws = yoy.sample(N_SIM, replace=True, random_state=RANDOM_STATE).reset_index(drop=True)
        mc = []
        for t, r in comp.iterrows():
            sd = r.growth_sd if pd.notna(r.growth_sd) else 0.05
            idio = rng.normal(0, sd * ASSUMPTIONS["idiosyncratic_noise_scale"], N_SIM)
            # idiosyncratic noise is added after the sector sensitivity, so pass it scaled back
            sens = ASSUMPTIONS["sector_output_sensitivity"][r.sector]
            excess_infl = draws.inflation.values - float(yoy.inflation.median())
            rev, costs, ebit, interest = stress_one(r, draws.output.values + idio / sens, excess_infl,
                                                    draws.rate_change_pp.values)
            cov = ebit / interest
            mc.append({"ticker": t, "simulations": N_SIM, "coverage_p05": float(np.percentile(cov, 5)),
                       "coverage_p50": float(np.percentile(cov, 50)), "coverage_p95": float(np.percentile(cov, 95)),
                       "share_below_1_5x": float((cov < 1.5).mean()), "share_ebit_negative": float((ebit < 0).mean())})
        mc = pd.DataFrame(mc)

        with engine().begin() as conn:
            for t in ("core.fact_risk_scenarios", "core.fact_stress_results", "core.fact_monte_carlo"):
                conn.exec_driver_sql(f"TRUNCATE {t}")
        scen.to_sql("fact_risk_scenarios", engine(), schema="core", if_exists="append", index=False)
        res.to_sql("fact_stress_results", engine(), schema="core", if_exists="append", index=False)
        mc.to_sql("fact_monte_carlo", engine(), schema="core", if_exists="append", index=False)

        sev = res[res.scenario == "severe"]
        out = {"companies": int(len(comp)), "skipped_missing_inputs": skipped, "macro_years_sampled_from": f"{yoy.index.min().date()} to {yoy.index.max().date()}",
               "scenarios": scen.to_dict(orient="records"), "worst_moves": worst, "worst_move_dates": when,
               "severe": {"median_ebit_change": float(sev.ebit_change_pct.median()),
                          "companies_coverage_below_1_5x": sev[sev.interest_coverage < 1.5].ticker.tolist(),
                          "companies_ebit_negative": sev[sev.ebit < 0].ticker.tolist()},
               "monte_carlo": {"simulations_per_company": N_SIM,
                               "highest_share_below_1_5x": mc.sort_values("share_below_1_5x", ascending=False).head(5).round(3).to_dict(orient="records")},
               "assumptions": ASSUMPTIONS}
        (REPORTS_DIR / "stress_results.json").write_text(json.dumps(out, indent=2, default=float))
        info["rows"] = len(res) + len(mc)
        print(scen[["scenario", "revenue_shock", "cost_inflation", "rate_shock_pp"]].round(4).to_string(index=False))
        print(f"  severe: median EBIT change {out['severe']['median_ebit_change']:+.0%}; "
              f"coverage < 1.5x: {out['severe']['companies_coverage_below_1_5x']}")
    return out


if __name__ == "__main__":
    run()
