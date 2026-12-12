import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def db_available():
    try:
        from src.db import query
        query("SELECT 1 FROM core.fact_financial_statements LIMIT 1")
        return True
    except Exception:
        return False


requires_db = pytest.mark.skipif(os.getenv("SKIP_DB_TESTS") == "1" or not db_available(),
                                 reason="PostgreSQL with loaded marts not available")
