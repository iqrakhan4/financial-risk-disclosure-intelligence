"""FinScope research and stress-testing app.

    streamlit run app/streamlit_app.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.config import REPORTS_DIR  # noqa: E402
from src.db import engine, query  # noqa: E402
from src.models.stress import ASSUMPTIONS, company_inputs, stress_one  # noqa: E402

st.set_page_config(page_title="FinScope", layout="wide")
page = st.sidebar.radio("Page", ["Financial health", "Industry benchmarking", "Stress testing", "Macro context",
                                 "Validation & restatements", "ESG disclosures"])
st.sidebar.caption("Source: SEC EDGAR XBRL company facts, FRED. USD. Stress results are a sensitivity model, "
                   "not a probability of default.")
companies = query("SELECT ticker, company_name, sector FROM core.dim_company ORDER BY sector, ticker")
label = {r.ticker: f"{r.ticker} – {r.company_name} ({r.sector})" for r in companies.itertuples()}


@st.cache_data
def statements():
    return query("SELECT * FROM core.fact_financial_statements WHERE fiscal_quarter = 'FY'")


@st.cache_data
def ratios():
    return query("SELECT r.*, c.sector FROM core.fact_financial_ratios r JOIN core.dim_company c USING (ticker)")


if page == "Financial health":
    t = st.selectbox("Company", companies.ticker, format_func=label.get)
    fs = statements()
    w = fs[fs.ticker == t].pivot_table(index="fiscal_year", columns="metric", values="value").sort_index()
    w = w[(w.index >= 2021) & (w.index <= 2025)]
    if w.empty:
        st.warning("No annual statements for this company (see Validation page).")
        st.stop()
    last = w.iloc[-1]
    c = st.columns(5)
    c[0].metric("Revenue", f"${last.get('revenue', np.nan)/1e9:,.1f}bn")
    c[1].metric("EBIT", f"${last.get('ebit', np.nan)/1e9:,.1f}bn")
    c[2].metric("Net income", f"${last.get('net_income', np.nan)/1e9:,.1f}bn")
    c[3].metric("Total assets", f"${last.get('total_assets', np.nan)/1e9:,.1f}bn")
    c[4].metric("Operating cash flow", f"${last.get('operating_cash_flow', np.nan)/1e9:,.1f}bn")
    st.caption(f"Fiscal year {int(w.index[-1])}. Every value links to an SEC filing (accession number below).")
    st.subheader("Revenue, EBIT and net income ($bn)")
    st.bar_chart(w[[m for m in ("revenue", "ebit", "net_income") if m in w]] / 1e9)
    r = ratios()
    rr = r[r.ticker == t].pivot_table(index="fiscal_year", columns="ratio", values="value")
    st.subheader("Key ratios")
    show = [x for x in ["operating_margin", "net_margin", "return_on_equity", "current_ratio", "debt_to_equity",
                        "interest_coverage", "revenue_growth", "fcf_margin"] if x in rr]
    st.dataframe(rr[show].T.style.format("{:.2f}"))
    st.subheader("Source filings")
    st.dataframe(fs[(fs.ticker == t) & fs.fiscal_year.between(2021, 2025)][
        ["fiscal_year", "metric", "value", "source_tag", "accession_number", "form", "filed", "times_reported"]]
        .sort_values(["metric", "fiscal_year"]), hide_index=True)

elif page == "Industry benchmarking":
    r = ratios()
    c = st.columns(3)
    year = c[0].selectbox("Fiscal year", sorted(r.fiscal_year.unique(), reverse=True))
    ratio = c[1].selectbox("Ratio", sorted(r.ratio.unique()), index=sorted(r.ratio.unique()).index("operating_margin"))
    sector = c[2].selectbox("Sector", ["All"] + sorted(r.sector.unique()))
    d = r[(r.fiscal_year == year) & (r.ratio == ratio) & ((r.sector == sector) | (sector == "All"))]
    st.bar_chart(d.set_index("ticker")["value"].sort_values())
    st.dataframe(d[["ticker", "sector", "value", "peer_median", "peer_percentile"]].sort_values("value", ascending=False)
                 .style.format({"value": "{:.3f}", "peer_median": "{:.3f}", "peer_percentile": "{:.0%}"}), hide_index=True)
    st.caption("Peer median and percentile are within the company's sector. Empty ratios are not meaningful "
               "for that company (e.g. return on equity when equity is negative).")

elif page == "Stress testing":
    st.title("Corporate stress test")
    comp, skipped = company_inputs()
    scen = query("SELECT * FROM core.fact_risk_scenarios").set_index("scenario")
    preset = st.radio("Start from scenario", ["base", "adverse", "severe"], horizontal=True, index=2)
    st.caption(scen.loc[preset, "basis"])
    c = st.columns(3)
    rev = c[0].slider("Output shock (industrial production)", -0.30, 0.10, float(scen.loc[preset, "revenue_shock"]), 0.01, format="%.2f")
    infl = c[1].slider("Cost inflation above normal", 0.0, 0.15, float(scen.loc[preset, "cost_inflation"]), 0.005, format="%.3f")
    rate = c[2].slider("Interest rate shock (pp)", 0.0, 6.0, float(scen.loc[preset, "rate_shock_pp"]), 0.25)
    rows = []
    for t, r in comp.iterrows():
        rv, cost, ebit, intr = stress_one(r, rev, infl, rate)
        rows.append({"ticker": t, "sector": r.sector, "EBIT now ($bn)": r.operating_income / 1e9, "Stressed EBIT ($bn)": float(ebit) / 1e9,
                     "Coverage now": r.operating_income / r.interest_expense, "Stressed coverage": float(ebit / intr)})
    d = pd.DataFrame(rows).sort_values("Stressed coverage")
    st.metric("Companies below 1.5x interest coverage", f"{(d['Stressed coverage'] < 1.5).sum()} of {len(d)}")
    st.dataframe(d.style.format({c: "{:.1f}" for c in d.columns if c not in ("ticker", "sector")})
                 .map(lambda v: "background-color: #FECACA" if isinstance(v, float) and v < 1.5 else "", subset=["Stressed coverage"]),
                 hide_index=True)
    st.caption(f"Not tested (no interest expense reported): {', '.join(skipped)}. Assumptions: config/stress_assumptions.yml.")
    st.subheader("Monte Carlo: 1,000 simulated years drawn from 1990–2025 macro history")
    mc = query("SELECT * FROM core.fact_monte_carlo ORDER BY share_below_1_5x DESC")
    st.dataframe(mc.style.format({"coverage_p05": "{:.1f}", "coverage_p50": "{:.1f}", "coverage_p95": "{:.1f}",
                                  "share_below_1_5x": "{:.1%}", "share_ebit_negative": "{:.1%}"}), hide_index=True)

elif page == "Macro context":
    m = query("SELECT series_id, series_name, observation_date, value FROM core.fact_macro_indicators WHERE observation_date >= '2005-01-01'")
    m["observation_date"] = pd.to_datetime(m.observation_date)
    pick = st.multiselect("Series", sorted(m.series_id.unique()), ["DFF", "DGS10", "BAA10Y"])
    chart = m[m.series_id.isin(pick)].pivot_table(index=pd.Grouper(key="observation_date", freq="MS"), columns="series_id", values="value")
    st.line_chart(chart)
    st.dataframe(m.drop_duplicates("series_id")[["series_id", "series_name"]], hide_index=True)

elif page == "Validation & restatements":
    v = query("SELECT check_id, severity, COUNT(*) checks, AVG(passed::int) pass_rate FROM core.data_validation_log GROUP BY 1, 2 ORDER BY 1")
    st.dataframe(v.style.format({"pass_rate": "{:.1%}"}), hide_index=True)
    st.subheader("Failed checks")
    st.dataframe(query("SELECT * FROM core.data_validation_log WHERE NOT passed ORDER BY severity, ticker"), hide_index=True)
    st.subheader("Values changed after first publication (restated or recast)")
    st.dataframe(query("""SELECT ticker, metric, fiscal_year, fiscal_quarter, original_value, restated_value, change_pct,
                          original_filed, restated_filed FROM core.fact_restatements ORDER BY ABS(change_pct) DESC"""), hide_index=True)

else:
    st.title("Climate disclosures from sustainability reports")
    st.write("Every value carries a page citation and a verbatim quote. Values stay 'unverified' until a reviewer approves them. "
             "Reports that do not state a number get no number: missing is never shown as zero.")
    d = query("""SELECT d.disclosure_id, d.ticker, d.reporting_year, d.metric, d.value, d.unit, d.extractor, d.review_status,
                        e.page, e.quote, e.citation_verified FROM esg.fact_esg_disclosures d
                 JOIN esg.fact_disclosure_evidence e USING (disclosure_id) ORDER BY ticker, metric, reporting_year""")
    ev = json.loads((REPORTS_DIR / "esg_evaluation.json").read_text())
    st.subheader("Extractors scored against the 42-item answer key")
    rows = [{"extractor": k, "correct": v["correct"], "disclosed_items": v["disclosed_items"], "precision": v["precision"],
             "recall": v["recall"], "invented_for_not_disclosed": v["invented_values_for_not_disclosed"],
             "citations_verified": v["citation_verified_rate"]} for k, v in ev["evaluation"].items()]
    st.dataframe(pd.DataFrame(rows).style.format({"precision": "{:.0%}", "recall": "{:.0%}", "citations_verified": "{:.0%}"},
                                                 na_rep="-"), hide_index=True)
    if "llm" not in ev["evaluation"]:
        st.info(f"LLM extractor: {ev.get('llm_extractor')}. Add ANTHROPIC_API_KEY to .env and re-run "
                "`python -m src.esg.run_esg` to score it (setup: docs/llm_setup.md).")
    elif ev.get("agreement_rules_vs_llm"):
        a = ev["agreement_rules_vs_llm"]
        st.write(f"Rules and LLM agree on **{a.get('same_value', 0)} of {a['overlapping_values']}** values both found.")
    ext = st.radio("Extractor", sorted(d.extractor.unique()), horizontal=True)
    t = st.selectbox("Company", sorted(d[d.extractor == ext].ticker.unique()))
    sub = d[(d.ticker == t) & (d.extractor == ext)]
    st.line_chart(sub.assign(reporting_year=sub.reporting_year.astype(str)).pivot_table(index="reporting_year", columns="metric", values="value"))
    st.dataframe(sub, hide_index=True)
    c = st.columns([2, 2, 4])
    did = c[0].number_input("Disclosure id", min_value=0, step=1)
    reviewer = c[1].text_input("Reviewer", "analyst")
    if c[2].button("Mark verified") and did:
        with engine().begin() as conn:
            conn.execute(text("UPDATE esg.fact_esg_disclosures SET review_status='verified', reviewed_by=:r, reviewed_at=now() "
                              "WHERE disclosure_id=:d"), {"r": reviewer, "d": int(did)})
        st.success(f"Disclosure {did} marked verified")
    st.caption("Companies in the answer key with no numeric disclosure in the report: J&J (chart only), Microsoft (percent changes only).")
