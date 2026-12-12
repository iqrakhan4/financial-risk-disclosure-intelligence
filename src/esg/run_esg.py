"""Run disclosure extraction on every PDF in data/raw/reports, verify citations, load results,
and score them against the hand-labelled answer key data/labels/esg_ground_truth.csv.

Two extractors run side by side and are scored separately:
  rules  the table parser in extract.py (always runs, no key needed)
  llm    Claude via the Anthropic API in llm_extract.py (runs when ANTHROPIC_API_KEY is set)

    python -m src.esg.run_esg            # rules, plus LLM if a key is set
    python -m src.esg.run_esg --no-llm   # rules only
    python -m src.esg.run_esg --fresh    # ignore cached LLM replies and call the API again

Scoring
  precision            correct values / values extracted
  recall               correct values / values the documents actually disclose (per answer key)
  no-invention check   for items the answer key marks 'not disclosed', the extractor must return nothing
  citation verified    quote found on the cited page and the number inside the quote
"""
import argparse
import json

import pandas as pd
from sqlalchemy import text

from src.config import REPORTS_DIR, ROOT
from src.db import engine, pipeline_step
from src.esg.extract import REPORTS, TICKER_OF, rules_extract, to_dict, verify
from src.esg.llm_extract import llm_extract

LABELS = ROOT / "data" / "labels" / "esg_ground_truth.csv"


def evaluate(found, truth):
    t = truth.copy()
    t["key"] = list(zip(t.ticker, t.reporting_year, t.metric))
    disclosed = t[t.disclosed == "yes"].set_index("key").value.astype(float)
    not_disclosed = set(t[t.disclosed == "no"].key)
    f = found.copy()
    f["key"] = list(zip(f.ticker, f.reporting_year, f.metric))
    labelled_docs = set(t.ticker)
    f = f[f.ticker.isin(labelled_docs)]
    f["correct"] = [k in disclosed.index and abs(v - disclosed[k]) <= max(0.5, 0.001 * abs(disclosed[k]))
                    for k, v in zip(f.key, f.value)]
    in_scope = f[f.key.isin(set(disclosed.index)) | f.key.isin(not_disclosed)]
    invented = f[f.key.isin(not_disclosed)]
    return {"labelled_items": int(len(t)), "disclosed_items": int(len(disclosed)), "not_disclosed_items": len(not_disclosed),
            "extracted_in_scope": int(len(in_scope)), "correct": int(in_scope.correct.sum()),
            "precision": float(in_scope.correct.mean()) if len(in_scope) else None,
            "recall": float(in_scope.correct.sum() / len(disclosed)) if len(disclosed) else None,
            "invented_values_for_not_disclosed": int(len(invented)),
            "citation_verified_rate": float(in_scope.citation_verified.mean()) if len(in_scope) else None,
            "extra_values_outside_answer_key": int(len(f) - len(in_scope))}


def agreement(df):
    """Where both extractors returned a value for the same company, year and metric, how often do they match?"""
    if not {"rules", "llm"} <= set(df.extractor):
        return None
    ok = df[df.citation_verified]
    piv = ok.pivot_table(index=["ticker", "reporting_year", "metric"], columns="extractor", values="value", aggfunc="first")
    both = piv.dropna(subset=["rules", "llm"])
    if both.empty:
        return {"overlapping_values": 0}
    same = (abs(both.rules - both.llm) <= (0.001 * both.rules.abs()).clip(lower=0.5))
    return {"overlapping_values": int(len(both)), "same_value": int(same.sum()), "agreement_rate": float(same.mean()),
            "only_rules": int(piv.llm.isna().sum()), "only_llm": int(piv.rules.isna().sum())}


def run(use_llm=True, fresh=False):
    with pipeline_step("esg_extraction") as info:
        pdfs = sorted(p.name for p in REPORTS.glob("*.pdf"))
        rows, skipped = [], []
        llm_info, llm_status = {}, "off (--no-llm)" if not use_llm else None
        for name in pdfs:
            if name not in TICKER_OF:
                skipped.append(name)                       # not a recognised sustainability report
                continue
            found = rules_extract(name)
            if use_llm:
                llm_found, meta = llm_extract(name, use_cache=not fresh)
                llm_info[name] = meta
                llm_status = meta["status"]
                if llm_found:
                    found += llm_found
            for d in found:
                d.citation_verified = verify(d)
                rows.append(to_dict(d))
        df = pd.DataFrame(rows, columns=["ticker", "report_file", "reporting_year", "metric", "value", "unit", "page",
                                         "quote", "extractor", "confidence", "citation_verified"])
        truth = pd.read_csv(LABELS)
        truth = truth[truth.report_file.isin(pdfs)]          # score only reports that are present
        results = {ext: evaluate(df[df.extractor == ext], truth) for ext in df.extractor.unique()}
        with engine().begin() as conn:
            conn.exec_driver_sql("TRUNCATE esg.fact_esg_disclosures RESTART IDENTITY; TRUNCATE esg.fact_disclosure_evidence")
            for r in df.to_dict("records"):
                status = "unverified" if r["citation_verified"] else "rejected: citation not found"
                did = conn.execute(text("""INSERT INTO esg.fact_esg_disclosures(ticker,report_file,reporting_year,category,metric,
                        value,unit,boundary,method,extractor,confidence,review_status)
                        VALUES (:t,:f,:y,'Climate - GHG emissions',:m,:v,:u,'As reported by company',
                        :meth,:e,:c,:s) RETURNING disclosure_id"""),
                    {"t": r["ticker"], "f": r["report_file"], "y": r["reporting_year"], "m": r["metric"], "v": r["value"],
                     "u": r["unit"], "meth": "market-based" if "market" in r["metric"] else "location-based" if "location" in r["metric"] else None,
                     "e": r["extractor"], "c": r["confidence"], "s": status}).scalar()
                conn.execute(text("INSERT INTO esg.fact_disclosure_evidence VALUES (:d,:p,:q,:v)"),
                             {"d": did, "p": r["page"], "q": r["quote"], "v": r["citation_verified"]})
        out = {"reports_processed": [p for p in pdfs if p in TICKER_OF], "reports_skipped": skipped,
               "llm_extractor": llm_status, "llm_runs": llm_info, "rejected_by_citation_check":
                   df[~df.citation_verified].groupby("extractor").size().to_dict() if len(df) else {},
               "agreement_rules_vs_llm": agreement(df) if len(df) else None, "values_extracted": int(len(df)), "evaluation": results}
        (REPORTS_DIR / "esg_evaluation.json").write_text(json.dumps(out, indent=2, default=float))
        info["rows"] = len(df)
        if not results:
            print("  no sustainability report PDFs found in data/raw/reports - skipped")
        for ext, r in results.items():
            print(f"  {ext}: {r['correct']}/{r['disclosed_items']} disclosed values found, precision {r['precision']:.0%}, "
                  f"recall {r['recall']:.0%}, invented for 'not disclosed': {r['invented_values_for_not_disclosed']}, "
                  f"citations verified {r['citation_verified_rate']:.0%}")
        print(f"  LLM extractor: {llm_status}; skipped files: {skipped}")
        usage = [m["usage"] for m in llm_info.values() if m.get("usage")]
        if usage:
            (REPORTS_DIR / "llm_usage.json").write_text(json.dumps(
                {"model": next(iter(llm_info.values())).get("model"), "per_report": llm_info,
                 "total_input_tokens": sum(u["input_tokens"] or 0 for u in usage),
                 "total_output_tokens": sum(u["output_tokens"] or 0 for u in usage)}, indent=2))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true", help="run the rule-based parser only")
    ap.add_argument("--fresh", action="store_true", help="ignore cached LLM replies")
    a = ap.parse_args()
    run(use_llm=not a.no_llm, fresh=a.fresh)
