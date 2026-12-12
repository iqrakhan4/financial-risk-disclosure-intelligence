"""Central settings; override with environment variables (see .env.example)."""
import os
from pathlib import Path

import yaml

try:                                   # read .env (DATABASE_URL, SEC_USER_AGENT, ANTHROPIC_API_KEY ...) if present
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = Path(os.getenv("RAW_DIR", ROOT / "data" / "raw"))
LAKE_DIR = Path(os.getenv("LAKE_DIR", ROOT / "data" / "lake"))
REPORTS_DIR = ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
SQL_DIR = ROOT / "sql"
CONFIG_DIR = ROOT / "config"
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/finscope")
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")      # "Your Name your@email.com" - required by SEC
ANALYSIS_YEARS = list(range(2021, 2026))              # fiscal years analysed (period end in 2021..2025)
RANDOM_STATE = 42


def load_yaml(name):
    return yaml.safe_load((CONFIG_DIR / name).read_text())


for d in (LAKE_DIR, FIGURES_DIR):
    d.mkdir(parents=True, exist_ok=True)
