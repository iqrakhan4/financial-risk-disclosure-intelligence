"""Turn 800K raw XBRL facts into clean annual and quarterly statements per company.

Rules (each one fixes a real problem in SEC data):
  * Annual flow items (revenue, net income...) must cover 330-400 days; quarters 80-100 days.
    The same tag holds quarterly, year-to-date and annual values, so duration is checked, not 'fp'.
  * The 'fy' field in company facts is the fiscal year of the FILING, not of the value: a 2025 10-K also
    repeats 2024 and 2023 figures tagged fy=2025. So the fiscal year is taken from the period END date.
  * Balance-sheet items are instants; only those dated exactly at a fiscal year end are used.
  * Different companies (and years) use different tags for the same thing: config/metrics.yml lists
    candidates in priority order; the tag actually used is stored.
  * The same period is reported again in later filings. The latest filing is the current value; the first
    filing is kept as 'first_reported_value', and differences above 0.5% are logged as restatements.
  * Q4 is rarely filed on its own: it is derived as full year minus Q1-Q3 and marked derived = true.
"""
import json

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.config import LAKE_DIR, RAW_DIR, load_yaml
from src.db import engine, pipeline_step

FACTS = LAKE_DIR / "silver" / "company_facts"
GOLD = LAKE_DIR / "gold"
YEARS = range(2019, 2027)
FLOW_FOR_QUARTERS = ["revenue", "operating_income", "net_income"]


def load_facts():
    df = pd.read_parquet(FACTS, filters=[("taxonomy", "==", "us-gaap")],
                         columns=["ticker", "concept", "unit", "start", "end", "val", "accn", "form", "filed"])
    df = df[df.unit.eq("USD") & df.form.str.match(r"^10-[KQ]")].copy()
    for c in ("start", "end", "filed"):
        df[c] = pd.to_datetime(df[c])
    df["days"] = (df["end"] - df["start"]).dt.days
    return df


def fiscal_year_ends(df):
    """Fiscal year end dates per company = ends of ~12-month periods reported in 10-K filings."""
    annual = df[df.form.str.startswith("10-K") & df.days.between(330, 400)]
    ends = annual.groupby(["ticker", "end"]).size().reset_index(name="n")
    ends = ends[ends.n >= 5]                      # a real year end has many annual facts
    ends["fiscal_year"] = ends["end"].dt.year
    # keep one end per fiscal year (the one with most facts)
    ends = ends.sort_values("n").groupby(["ticker", "fiscal_year"]).tail(1)
    return ends[ends.fiscal_year.isin(YEARS)][["ticker", "fiscal_year", "end"]]


def pick_versions(cand):
    """For each (ticker, metric, period) keep latest filing as current, remember the first one."""
    cand = cand.sort_values(["filed", "accn"])
    g = cand.groupby(["ticker", "metric", "fiscal_year", "fiscal_quarter"], sort=False)
    first, last = g.head(1).set_index(["ticker", "metric", "fiscal_year", "fiscal_quarter"]), g.tail(1).set_index(["ticker", "metric", "fiscal_year", "fiscal_quarter"])
    out = last.copy()
    out["first_reported_value"] = first["val"]
    out["first_filed"] = first["filed"]
    out["first_accn"] = first["accn"]
    out["times_reported"] = g.size()
    return out.reset_index()


def annual(df, ends, metrics):
    rows = []
    for metric, spec in metrics.items():
        tags = spec["tags"]
        sub = df[df.concept.isin(tags)]
        if spec["period"] == "duration":
            sub = sub[sub.form.str.startswith("10-K") & sub.days.between(330, 400)]
        else:
            sub = sub[sub.start.isna()]
        sub = sub.merge(ends, on=["ticker", "end"])
        sub["priority"] = sub.concept.map({t: i for i, t in enumerate(tags)})
        if spec.get("select") == "max":
            # largest value among candidate tags, judged on each tag's latest filing
            latest = sub.sort_values("filed").groupby(["ticker", "fiscal_year", "concept"]).tail(1)
            win = latest.sort_values(["val", "priority"], ascending=[False, True]).groupby(["ticker", "fiscal_year"]).head(1)
            sub = sub.merge(win[["ticker", "fiscal_year", "concept"]], on=["ticker", "fiscal_year", "concept"])
        else:
            # best tag per company-period: lowest priority number that exists
            best = sub.groupby(["ticker", "fiscal_year"]).priority.transform("min")
            sub = sub[sub.priority == best]
        sub = sub.assign(metric=metric, fiscal_quarter="FY")
        rows.append(sub)
    return pick_versions(pd.concat(rows))


self_check_dropped = []


def quarterly(df, ends, metrics, annual_df):
    q = []
    fy_ends = ends.sort_values("end")
    for metric in FLOW_FOR_QUARTERS:
        tags = metrics[metric]["tags"]
        sub = df[df.concept.isin(tags) & df.days.between(80, 100)].copy()
        sub["priority"] = sub.concept.map({t: i for i, t in enumerate(tags)})
        sub = pd.merge_asof(sub.sort_values("end"), fy_ends.rename(columns={"end": "fy_end"}).sort_values("fy_end"),
                            left_on="end", right_on="fy_end", by="ticker", direction="forward",
                            tolerance=pd.Timedelta(days=380))
        sub = sub.dropna(subset=["fiscal_year"])
        months_before = ((sub.fy_end - sub.end).dt.days / 91.3).round().astype(int)
        sub["fiscal_quarter"] = "Q" + (4 - months_before).astype(str)
        sub = sub[sub.fiscal_quarter.isin(["Q1", "Q2", "Q3", "Q4"])]
        # a revenue "quarter" bigger than 60% of the full year is a mis-dated XBRL fact (Oracle tags its
        # full-year revenue with Q4 dates in one filing): drop it, Q4 is then derived instead
        fy_val = annual_df[annual_df.metric == metric].set_index(["ticker", "fiscal_year"]).val
        key = list(zip(sub.ticker, sub.fiscal_year.astype(int)))
        fyv = np.array([fy_val.get(k, np.nan) for k in key], dtype=float)
        # only for revenue: profit quarters can legitimately exceed 60% of a year that had loss quarters
        suspect = (np.abs(sub.val.values) > 0.6 * np.abs(fyv)) if metric == "revenue" else np.zeros(len(sub), bool)
        self_check_dropped.append(int(np.nansum(suspect)))
        sub = sub[~suspect]
        # use the tag the company uses in most quarters of that year, so quarters are comparable
        counts = sub.groupby(["ticker", "fiscal_year", "concept"]).fiscal_quarter.transform("nunique")
        sub = sub.assign(n_q=counts)
        top = sub.groupby(["ticker", "fiscal_year"]).n_q.transform("max")
        sub = sub[sub.n_q == top]
        best = sub.groupby(["ticker", "fiscal_year", "fiscal_quarter"]).priority.transform("min")
        sub = sub[sub.priority == best].assign(metric=metric).drop(columns="n_q")
        q.append(sub.drop(columns=["fy_end"]))
    qdf = pick_versions(pd.concat(q))
    qdf["fiscal_year"] = qdf.fiscal_year.astype(int)
    # derive missing Q4 = FY - (Q1 + Q2 + Q3)
    derived = []
    have = set(zip(qdf.ticker, qdf.metric, qdf.fiscal_year, qdf.fiscal_quarter))
    fy = annual_df[annual_df.metric.isin(FLOW_FOR_QUARTERS)].set_index(["ticker", "metric", "fiscal_year"])
    for (t, m, y), row in fy.iterrows():
        if (t, m, y, "Q4") in have:
            continue
        parts = qdf[(qdf.ticker == t) & (qdf.metric == m) & (qdf.fiscal_year == y) & qdf.fiscal_quarter.isin(["Q1", "Q2", "Q3"])]
        if len(parts) == 3:
            derived.append({"ticker": t, "metric": m, "fiscal_year": y, "fiscal_quarter": "Q4",
                            "val": row.val - parts.val.sum(), "end": row.end, "start": parts.end.max() + pd.Timedelta(days=1),
                            "concept": row.concept, "accn": row.accn, "form": "derived", "filed": row.filed,
                            "first_reported_value": np.nan, "first_filed": pd.NaT, "first_accn": None, "times_reported": 0,
                            "derived": True})
    qdf["derived"] = False
    return pd.concat([qdf, pd.DataFrame(derived)], ignore_index=True)


def derive_ebit(a):
    """EBIT = operating income; companies that do not report it (most pharma) get pretax income + interest."""
    key = ["ticker", "fiscal_year"]
    w = a.pivot_table(index=key, columns="metric", values="val", aggfunc="first")
    rows = []
    for (t, y), r in w.iterrows():
        if pd.notna(r.get("operating_income")):
            val, tag = r["operating_income"], "OperatingIncomeLoss"
        elif pd.notna(r.get("pretax_income")) and pd.notna(r.get("interest_expense")):
            val, tag = r["pretax_income"] + r["interest_expense"], "derived: pretax income + interest expense"
        else:
            continue
        src = a[(a.ticker == t) & (a.fiscal_year == y) & a.metric.isin(["operating_income", "pretax_income"])].iloc[0]
        rows.append({**src.to_dict(), "metric": "ebit", "val": val, "concept": tag,
                     "derived": tag.startswith("derived"), "first_reported_value": np.nan, "times_reported": 1})
    return pd.DataFrame(rows)


def company_dim():
    meta = json.loads((RAW_DIR / "sec" / "companies.json").read_text())
    rows = []
    for t, m in meta.items():
        s = json.loads((RAW_DIR / "sec" / "submissions" / f"{t}.json").read_text())
        recent = s.get("filings", {}).get("recent", {})
        tenk = [d for f, d in zip(recent.get("form", []), recent.get("filingDate", [])) if f == "10-K"]
        rows.append({"ticker": t, "cik": m["cik"], "company_name": s.get("name"), "sector": m["sector"],
                     "sic": s.get("sic"), "sic_description": s.get("sicDescription"),
                     "fiscal_year_end": s.get("fiscalYearEnd"), "exchange": ",".join(s.get("exchanges") or []),
                     "latest_10k_filed": max(tenk) if tenk else None})
    return pd.DataFrame(rows)


def to_table(df):
    out = df.rename(columns={"val": "value", "concept": "source_tag", "accn": "accession_number",
                             "start": "period_start", "end": "period_end"})
    out["unit"] = "USD"
    out["derived"] = out.get("derived", False)
    out["derived"] = out["derived"].fillna(False).astype(bool)
    cols = ["ticker", "metric", "fiscal_year", "fiscal_quarter", "period_start", "period_end", "value", "unit",
            "source_tag", "accession_number", "form", "filed", "first_reported_value", "first_filed", "times_reported", "derived"]
    out["fiscal_year"] = out.fiscal_year.astype(int)
    return out[cols]


def run():
    metrics = load_yaml("metrics.yml")
    with pipeline_step("normalize_financials") as info:
        df = load_facts()
        ends = fiscal_year_ends(df)
        a = annual(df, ends, metrics)
        a["derived"] = False
        a = pd.concat([a, derive_ebit(a)], ignore_index=True)
        q = quarterly(df, ends, metrics, a)
        stmts = to_table(pd.concat([a, q], ignore_index=True))
        # restatements: same period, value changed by more than 0.5% between first and latest filing
        rs = stmts[(stmts.times_reported > 1) & stmts.first_reported_value.notna()].copy()
        rs["change_pct"] = (rs.value - rs.first_reported_value) / rs.first_reported_value.abs().replace(0, np.nan)
        rs = rs[rs.change_pct.abs() > 0.005]
        rst = rs.merge(pd.concat([a, q])[["ticker", "metric", "fiscal_year", "fiscal_quarter", "first_accn"]],
                       on=["ticker", "metric", "fiscal_year", "fiscal_quarter"], how="left")
        rst = rst.rename(columns={"first_reported_value": "original_value", "value": "restated_value",
                                  "first_accn": "original_accession", "accession_number": "restated_accession",
                                  "first_filed": "original_filed", "filed": "restated_filed"})
        dim = company_dim()
        periods = stmts[["ticker", "fiscal_year", "fiscal_quarter", "period_start", "period_end"]].drop_duplicates(
            subset=["ticker", "fiscal_year", "fiscal_quarter"])
        periods.insert(0, "period_id", periods.ticker + "-" + periods.fiscal_year.astype(str) + "-" + periods.fiscal_quarter)
        mdim = pd.DataFrame([{"metric": k, "statement": v["statement"], "period_type": v["period"],
                              "candidate_tags": ", ".join(v["tags"])} for k, v in metrics.items()])
        with engine().begin() as conn:
            for t in ("core.fact_financial_statements", "core.fact_restatements", "core.dim_company",
                      "core.dim_reporting_period", "core.dim_financial_metric"):
                conn.exec_driver_sql(f"TRUNCATE {t}")
        stmts.to_sql("fact_financial_statements", engine(), schema="core", if_exists="append", index=False, chunksize=5000, method="multi")
        rst[["ticker", "metric", "fiscal_year", "fiscal_quarter", "original_value", "restated_value", "change_pct",
             "original_accession", "restated_accession", "original_filed", "restated_filed"]].to_sql(
            "fact_restatements", engine(), schema="core", if_exists="append", index=False)
        dim.to_sql("dim_company", engine(), schema="core", if_exists="append", index=False)
        periods.to_sql("dim_reporting_period", engine(), schema="core", if_exists="append", index=False)
        mdim.to_sql("dim_financial_metric", engine(), schema="core", if_exists="append", index=False)
        GOLD.mkdir(parents=True, exist_ok=True)
        stmts.to_parquet(GOLD / "financial_statements.parquet", index=False)
        info["rows"] = len(stmts)
        info["details"] = f"{len(a)} annual, {len(q)} quarterly ({int(q.derived.sum())} derived Q4), {len(rst)} restatements"
        print(f"  {len(a):,} annual + {len(q):,} quarterly values ({int(q.derived.sum())} Q4 derived); {len(rst)} restatements; "
              f"{sum(self_check_dropped)} mis-dated quarterly facts dropped")
    return stmts


if __name__ == "__main__":
    run()
