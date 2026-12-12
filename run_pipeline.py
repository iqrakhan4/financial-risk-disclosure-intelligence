"""Runs the whole FinScope pipeline.

    python run_pipeline.py                      # everything (expects data in data/raw, see data/sources.md)
    python run_pipeline.py --download           # first download SEC and FRED data (needs SEC_USER_AGENT)
    python run_pipeline.py --engine pandas      # flatten without PySpark (no Java needed)
    python run_pipeline.py --no-llm             # skip the LLM disclosure extractor even if a key is set
"""
import argparse
import json
import time
import warnings

from src.config import REPORTS_DIR
from src.db import query, run_sql_file

warnings.filterwarnings("ignore")


def main(download, engine, use_llm=True):
    t0 = time.time()
    if download:
        from src.ingestion import download_fred, download_sec
        download_sec.run(); download_fred.run()
    run_sql_file("schema.sql")
    from src.analytics import ratios
    from src.esg import run_esg
    from src.ingestion import load_fred
    from src.models import excel_model, stress
    from src.transformation import flatten_facts, normalize_financials
    from src.validation import checks
    flatten_facts.run(engine)
    normalize_financials.run()
    checks.run()
    ratios.run()
    load_fred.run()
    stress.run()
    excel_model.run()
    run_esg.run(use_llm=use_llm)
    summarise(time.time() - t0)


def summarise(seconds):
    load = lambda f: json.loads((REPORTS_DIR / f).read_text())  # noqa: E731
    v, r, s, e = load("validation_summary.json"), load("ratios_summary.json"), load("stress_results.json"), load("esg_evaluation.json")
    facts = query("SELECT rows_processed, details FROM ops.pipeline_runs WHERE step='flatten_company_facts' ORDER BY run_id DESC LIMIT 1").iloc[0]
    fs = query("""SELECT COUNT(*) n, COUNT(DISTINCT ticker) c, COUNT(*) FILTER (WHERE fiscal_quarter='FY') a,
                         COUNT(*) FILTER (WHERE fiscal_quarter<>'FY') q FROM core.fact_financial_statements""").iloc[0]
    macro = query("SELECT COUNT(*) n, COUNT(DISTINCT series_id) s FROM core.fact_macro_indicators").iloc[0]
    summary = {"xbrl_facts_flattened": int(facts.rows_processed), "flatten_engine": facts.details,
               "companies": int(fs.c), "statement_values": int(fs.n), "annual_values": int(fs.a), "quarterly_values": int(fs.q),
               "fiscal_years": "2021-2025 analysed (2019-2026 loaded)",
               "validation": {k: v[k] for k in ("checks_run", "error_pass_rate", "warnings_raised", "restatements_logged",
                                                "companies_with_missing_core_metrics")},
               "ratios": r["ratios"], "ratio_values": r["values"],
               "macro": {"series": int(macro.s), "observations": int(macro.n)},
               "stress": {"companies": s["companies"], "severe_median_ebit_change": round(s["severe"]["median_ebit_change"], 3),
                          "severe_coverage_below_1_5x": s["severe"]["companies_coverage_below_1_5x"],
                          "monte_carlo_runs_per_company": s["monte_carlo"]["simulations_per_company"]},
               "esg": {"reports": len(e["reports_processed"]),
                       "rules": e["evaluation"].get("rules"),
                       "llm": e["evaluation"].get("llm") or e.get("llm_extractor"),
                       "rejected_by_citation_check": e.get("rejected_by_citation_check"),
                       "agreement_rules_vs_llm": e.get("agreement_rules_vs_llm")},
               "pipeline_seconds": round(seconds, 1)}
    (REPORTS_DIR / "results_summary.json").write_text(json.dumps(summary, indent=2, default=float))
    print(json.dumps(summary, indent=2, default=float))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--engine", default="auto", choices=["auto", "spark", "pandas"])
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args()
    main(a.download, a.engine, use_llm=not a.no_llm)
