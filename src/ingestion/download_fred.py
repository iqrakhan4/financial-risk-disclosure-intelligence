"""Download FRED series as CSV (no API key needed for fredgraph CSV downloads)."""
import time

import requests

from src.config import RAW_DIR, load_yaml


def run():
    out_dir = RAW_DIR / "fred"
    out_dir.mkdir(parents=True, exist_ok=True)
    for s in load_yaml("companies.yml")["fred_series"]:
        r = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}", timeout=60)
        r.raise_for_status()
        (out_dir / f"{s}.csv").write_bytes(r.content)
        print(f"  {s}.csv")
        time.sleep(0.5)


if __name__ == "__main__":
    run()
