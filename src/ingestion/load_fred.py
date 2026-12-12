"""Load FRED economic series (CSV from fredgraph) into core.fact_macro_indicators."""
import pandas as pd

from src.config import RAW_DIR
from src.db import engine, pipeline_step

NAMES = {"DFF": "Federal funds effective rate (%)", "DGS10": "10-year Treasury yield (%)",
         "DGS2": "2-year Treasury yield (%)", "T10Y2Y": "10y minus 2y Treasury spread (pp)",
         "BAA10Y": "Moody's Baa corporate bond yield minus 10y Treasury (pp)", "CPIAUCSL": "Consumer price index (index)",
         "PPIACO": "Producer price index, all commodities (index)", "UNRATE": "Unemployment rate (%)",
         "GDP": "Gross domestic product (USD bn, SAAR)", "INDPRO": "Industrial production index",
         "DCOILWTICO": "WTI crude oil price (USD/barrel)", "UMCSENT": "University of Michigan consumer sentiment"}


def run():
    with pipeline_step("load_fred") as info:
        frames = []
        for path in sorted((RAW_DIR / "fred").glob("*.csv")):
            df = pd.read_csv(path)
            sid = df.columns[1]
            df.columns = ["observation_date", "value"]
            df["value"] = pd.to_numeric(df["value"], errors="coerce")   # FRED writes '.' for missing
            df = df.dropna()
            df = df[df.observation_date >= "1990-01-01"]
            df.insert(0, "series_name", NAMES.get(sid, sid))
            df.insert(0, "series_id", sid)
            frames.append(df)
        out = pd.concat(frames)
        with engine().begin() as conn:
            conn.exec_driver_sql("TRUNCATE core.fact_macro_indicators")
        out.to_sql("fact_macro_indicators", engine(), schema="core", if_exists="append", index=False, chunksize=10000, method="multi")
        info["rows"] = len(out)
        print(f"  {out.series_id.nunique()} series, {len(out):,} observations since 1990")
    return out


if __name__ == "__main__":
    run()
