"""Small helpers around SQLAlchemy so every module talks to PostgreSQL the same way."""
import io
import time
from contextlib import contextmanager

import pandas as pd
from sqlalchemy import create_engine, text

from src.config import DATABASE_URL, SQL_DIR

_engine = None


def engine():
    global _engine
    if _engine is None:
        _engine = create_engine(DATABASE_URL, future=True)
    return _engine


def run_sql_file(path):
    sql = (SQL_DIR / path).read_text() if not str(path).startswith("/") else open(path).read()
    with engine().begin() as conn:
        conn.exec_driver_sql(sql)


def query(sql, **params):
    with engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


def copy_dataframe(df: pd.DataFrame, table: str, schema: str):
    """Fast bulk load with PostgreSQL COPY (much faster than INSERT for 1M+ rows)."""
    raw = engine().raw_connection()
    try:
        cur = raw.cursor()
        buf = io.StringIO()
        df.to_csv(buf, index=False, header=False)
        buf.seek(0)
        cols = ",".join(f'"{c}"' for c in df.columns)
        cur.copy_expert(f'COPY {schema}."{table}" ({cols}) FROM STDIN WITH (FORMAT csv)', buf)
        raw.commit()
    finally:
        raw.close()


@contextmanager
def pipeline_step(name):
    """Logs every step into ops.pipeline_runs with status, duration and row counts."""
    start = time.time()
    info = {"rows": None}
    status = "success"
    try:
        yield info
    except Exception:
        status = "failed"
        raise
    finally:
        with engine().begin() as conn:
            conn.execute(text(
                "INSERT INTO ops.pipeline_runs(step, status, rows_processed, duration_sec, details) "
                "VALUES (:s, :st, :r, :d, :x)"),
                {"s": name, "st": status, "r": info["rows"], "d": round(time.time() - start, 2), "x": info.get("details")})
        print(f"[{status}] {name} ({time.time() - start:.1f}s, rows={info['rows']})")
