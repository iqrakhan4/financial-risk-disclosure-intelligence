"""Accounting and data validation checks. Results go to core.data_validation_log.

severity 'error'   -> counts towards the validation pass rate
severity 'warning' -> needs a human look but may be legitimate (e.g. a big acquisition)
"""
import json

import numpy as np
import pandas as pd

from src.config import ANALYSIS_YEARS, LAKE_DIR, REPORTS_DIR
from src.db import engine, pipeline_step, query

CORE = ["revenue", "net_income", "total_assets", "total_equity", "operating_cash_flow",
        "current_assets", "current_liabilities", "cash"]


def wide_annual():
    df = query("SELECT ticker, fiscal_year, metric, value, period_start, period_end FROM core.fact_financial_statements "
               "WHERE fiscal_quarter = 'FY'")
    w = df.pivot_table(index=["ticker", "fiscal_year"], columns="metric", values="value", aggfunc="first").astype(float)
    return w, df


def run_checks():
    w, long = wide_annual()
    tickers = query("SELECT ticker FROM core.dim_company").ticker
    log = []

    def add(check, t, y, m, sev, ok, detail, q="FY"):
        log.append({"check_id": check, "ticker": t, "fiscal_year": y, "fiscal_quarter": q, "metric": m,
                    "severity": sev, "passed": bool(ok), "detail": detail})

    for t in tickers:
        for y in ANALYSIS_YEARS:
            r = w.loc[(t, y)] if (t, y) in w.index else pd.Series(dtype=float)
            # V1 completeness of the core statement lines
            for m in CORE:
                add("V1_core_metric_present", t, y, m, "error", pd.notna(r.get(m)), "missing" if pd.isna(r.get(m)) else "ok")
            if r.empty:
                continue
            # V2 balance sheet balances: Assets = Liabilities and Equity (both reported)
            if pd.notna(r.get("total_assets")) and pd.notna(r.get("liabilities_and_equity")):
                diff = abs(r.total_assets - r.liabilities_and_equity) / r.total_assets
                add("V2_assets_equal_liabilities_plus_equity", t, y, "total_assets", "error", diff < 0.005, f"diff {diff:.4%}")
            # V3 Assets = Liabilities + Equity where total liabilities is reported (equity may exclude minority interest)
            if pd.notna(r.get("total_liabilities")) and pd.notna(r.get("total_equity")) and pd.notna(r.get("total_assets")):
                diff = abs(r.total_assets - r.total_liabilities - r.total_equity) / r.total_assets
                add("V3_liabilities_plus_equity_components", t, y, "total_liabilities", "warning", diff < 0.03,
                    f"gap {diff:.2%} (minority interest / mezzanine equity explain small gaps)")
            # V4 sign and logic checks
            add("V4_positive_revenue_and_assets", t, y, "revenue", "error",
                (r.get("revenue", 1) or 0) > 0 and (r.get("total_assets", 1) or 0) > 0, "revenue and assets > 0")
            if pd.notna(r.get("current_assets")) and pd.notna(r.get("total_assets")):
                add("V4_current_assets_within_total", t, y, "current_assets", "error", r.current_assets <= r.total_assets * 1.0001, "")
            # V5 abnormal change vs prior year (warning)
            if (t, y - 1) in w.index:
                p = w.loc[(t, y - 1)]
                for m in ("revenue", "total_assets", "net_income"):
                    if pd.notna(r.get(m)) and pd.notna(p.get(m)) and p[m] != 0:
                        ch = (r[m] - p[m]) / abs(p[m])
                        add("V5_abnormal_yoy_change", t, y, m, "warning", abs(ch) <= (1.0 if m == "net_income" else 0.5), f"{ch:+.1%}")
    # V6 fiscal period length 52/53 weeks
    fy = long[(long.metric == "revenue")].copy()
    fy["days"] = (pd.to_datetime(fy.period_end) - pd.to_datetime(fy.period_start)).dt.days
    for r in fy[fy.fiscal_year.isin(ANALYSIS_YEARS)].itertuples():
        add("V6_fiscal_year_length", r.ticker, r.fiscal_year, "revenue", "error", 355 <= r.days <= 375, f"{r.days} days")
    # V7 four reported quarters add up to the annual figure
    q = query("""SELECT ticker, fiscal_year, metric, SUM(value) q_sum, COUNT(*) n, BOOL_OR(derived) any_derived
                 FROM core.fact_financial_statements WHERE fiscal_quarter <> 'FY' GROUP BY 1, 2, 3""")
    a = long[long.fiscal_year.isin(ANALYSIS_YEARS)].set_index(["ticker", "fiscal_year", "metric"]).value.astype(float)
    for r in q[(q.n == 4) & (~q.any_derived) & q.fiscal_year.isin(ANALYSIS_YEARS)].itertuples():
        if (r.ticker, r.fiscal_year, r.metric) in a.index:
            fyv = a[(r.ticker, r.fiscal_year, r.metric)]
            diff = abs(float(r.q_sum) - fyv) / abs(fyv) if fyv else 0
            add("V7_quarters_sum_to_year", r.ticker, r.fiscal_year, r.metric, "error", diff < 0.01, f"diff {diff:.3%}")
    # V8 conflicting values for the same item and period inside ONE filing
    facts = pd.read_parquet(LAKE_DIR / "silver" / "company_facts", filters=[("taxonomy", "==", "us-gaap")],
                            columns=["ticker", "concept", "unit", "start", "end", "val", "accn"])
    dup = facts.groupby(["ticker", "concept", "unit", "start", "end", "accn"], dropna=False).val.nunique()
    conflicts = dup[dup > 1].reset_index().groupby("ticker").size()
    for t in tickers:
        n = int(conflicts.get(t, 0))
        add("V8_no_conflicting_values_in_a_filing", t, None, None, "warning", n == 0, f"{n} conflicting concept-periods")
    return pd.DataFrame(log)


def run():
    with pipeline_step("validation") as info:
        log = run_checks()
        with engine().begin() as conn:
            conn.exec_driver_sql("TRUNCATE core.data_validation_log")
        log.to_sql("data_validation_log", engine(), schema="core", if_exists="append", index=False, chunksize=5000)
        errors = log[log.severity == "error"]
        by_check = log.groupby(["check_id", "severity"]).passed.agg(["sum", "count"]).reset_index()
        by_check["pass_rate"] = by_check["sum"] / by_check["count"]
        rst = query("SELECT COUNT(*) n, COUNT(DISTINCT ticker) c FROM core.fact_restatements").iloc[0]
        out = {"checks_run": int(len(log)), "error_checks": int(len(errors)),
               "error_pass_rate": float(errors.passed.mean()), "warnings_raised": int((~log[log.severity == "warning"].passed).sum()),
               "restatements_logged": int(rst.n), "companies_with_restatements": int(rst.c),
               "by_check": by_check.to_dict(orient="records"),
               "companies_with_missing_core_metrics": sorted(log[(log.check_id == "V1_core_metric_present") & ~log.passed].ticker.unique().tolist())}
        (REPORTS_DIR / "validation_summary.json").write_text(json.dumps(out, indent=2, default=float))
        info["rows"] = len(log)
        print(f"  {len(log):,} checks; error-level pass rate {out['error_pass_rate']:.1%}; "
              f"{out['warnings_raised']} warnings to review; {out['restatements_logged']} restated values")
    return out


if __name__ == "__main__":
    run()
