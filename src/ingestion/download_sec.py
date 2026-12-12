"""Download SEC EDGAR company facts and filing history for the 30 companies in config/companies.yml.

SEC fair-access rules: identify yourself (User-Agent with name and email) and stay under 10 requests
per second. This script sends at most ~4 per second, retries with back-off, and caches: a file already
on disk is not downloaded again unless --refresh is given.

    set SEC_USER_AGENT=Your Name you@example.com      (Windows; macOS/Linux: export ...)
    python -m src.ingestion.download_sec
"""
import argparse
import json
import time

import requests

from src.config import RAW_DIR, SEC_USER_AGENT, load_yaml

BASE = "https://data.sec.gov"


def get(url, ua, tries=4):
    for i in range(tries):
        r = requests.get(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}, timeout=60)
        if r.status_code == 200:
            return r
        if r.status_code in (403, 429, 503):
            time.sleep(2 ** (i + 1))
            continue
        r.raise_for_status()
    raise RuntimeError(f"gave up on {url}")


def run(refresh=False):
    if not SEC_USER_AGENT or "@" not in SEC_USER_AGENT:
        raise SystemExit("Set SEC_USER_AGENT to 'Your Name your@email.com' first (SEC requires it).")
    cfg = load_yaml("companies.yml")
    tickers = get("https://www.sec.gov/files/company_tickers.json", SEC_USER_AGENT).json()
    cik = {v["ticker"]: str(v["cik_str"]).zfill(10) for v in tickers.values()}
    meta = {}
    for sector, names in cfg["companies"].items():
        for t in names:
            c = cik[t]
            meta[t] = {"cik": c, "sector": sector}
            for kind, url in (("companyfacts", f"{BASE}/api/xbrl/companyfacts/CIK{c}.json"),
                              ("submissions", f"{BASE}/submissions/CIK{c}.json")):
                out = RAW_DIR / "sec" / kind / f"{t}.json"
                out.parent.mkdir(parents=True, exist_ok=True)
                if out.exists() and not refresh:
                    continue
                out.write_bytes(get(url, SEC_USER_AGENT).content)
                print(f"  {kind}/{t}.json")
                time.sleep(0.25)
    # companies that changed SEC id keep their history under the old one
    for t, old in (cfg.get("legacy_ciks") or {}).items():
        out = RAW_DIR / "sec" / "companyfacts" / f"{t}_legacy.json"
        if refresh or not out.exists():
            out.write_bytes(get(f"{BASE}/api/xbrl/companyfacts/CIK{str(old).zfill(10)}.json", SEC_USER_AGENT).content)
            print(f"  companyfacts/{t}_legacy.json")
    (RAW_DIR / "sec" / "companies.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    run(ap.parse_args().refresh)
