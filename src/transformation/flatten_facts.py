"""Flatten SEC 'company facts' JSON into one long table, one row per reported value.

Input  : data/raw/sec/companyfacts/<TICKER>.json   (nested: facts -> taxonomy -> concept -> units -> [values])
         <TICKER>_legacy.json is merged into the same ticker (a company that changed SEC id, e.g.
         ExxonMobil's 2026 holding-company reorganisation: new CIK 2115436, history under CIK 34088)
Output : data/lake/silver/company_facts/  (Parquet, partitioned by taxonomy; Delta Lake on Databricks)

Two engines give the same result:
  spark   PySpark with an explicit MapType schema - the concept names are map keys, so 30 companies
          with ~500 different concepts each do not blow up into a 10,000-column schema.
  pandas  fallback for laptops without Java (PySpark on Windows also needs winutils).
Use:  python -m src.transformation.flatten_facts [--engine spark|pandas]
"""
import argparse
import json
import os
import shutil

import pandas as pd

from src.config import LAKE_DIR, RAW_DIR

SRC = RAW_DIR / "sec" / "companyfacts"
OUT = LAKE_DIR / "silver" / "company_facts"
COLUMNS = ["ticker", "cik", "entity_name", "taxonomy", "concept", "label", "unit", "start", "end", "val",
           "accn", "fy", "fp", "form", "filed", "frame"]


def use_delta():
    return bool(os.getenv("DATABRICKS_RUNTIME_VERSION") or os.getenv("ENABLE_DELTA"))


def flatten_spark():
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F
    from pyspark.sql.types import (ArrayType, DoubleType, LongType, MapType, StringType, StructField,
                                   StructType)

    value = StructType([StructField(n, t) for n, t in [
        ("start", StringType()), ("end", StringType()), ("val", DoubleType()), ("accn", StringType()),
        ("fy", LongType()), ("fp", StringType()), ("form", StringType()), ("filed", StringType()), ("frame", StringType())]])
    concept = StructType([StructField("label", StringType()), StructField("description", StringType()),
                          StructField("units", MapType(StringType(), ArrayType(value)))])
    schema = StructType([StructField("cik", LongType()), StructField("entityName", StringType()),
                         StructField("facts", MapType(StringType(), MapType(StringType(), concept)))])

    spark = (SparkSession.builder.master(os.getenv("SPARK_MASTER", "local[*]")).appName("finscope-flatten")
             .config("spark.sql.session.timeZone", "UTC").config("spark.ui.enabled", "false").getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    raw = spark.read.schema(schema).option("multiLine", True).json(str(SRC / "*.json"))
    df = (raw.withColumn("ticker", F.regexp_extract(F.input_file_name(), r"([A-Z.]+)(_legacy)?\.json$", 1))
          .select("ticker", "cik", F.col("entityName").alias("entity_name"), F.explode("facts").alias("taxonomy", "concepts"))
          .select("ticker", "cik", "entity_name", "taxonomy", F.explode("concepts").alias("concept", "c"))
          .select("ticker", "cik", "entity_name", "taxonomy", "concept", F.col("c.label").alias("label"),
                  F.explode("c.units").alias("unit", "vals"))
          .select("ticker", "cik", "entity_name", "taxonomy", "concept", "label", "unit", F.explode("vals").alias("v"))
          .select(*COLUMNS[:7], *[F.col(f"v.{k}").alias(k) for k in COLUMNS[7:]]))
    fmt = "delta" if use_delta() else "parquet"
    if OUT.exists():
        shutil.rmtree(OUT)
    df.write.format(fmt).mode("overwrite").partitionBy("taxonomy").save(str(OUT))
    n = spark.read.format(fmt).load(str(OUT)).count()
    spark.stop()
    return n, fmt


def flatten_pandas():
    rows = []
    for path in sorted(SRC.glob("*.json")):
        d = json.loads(path.read_text())
        for tax, concepts in d.get("facts", {}).items():
            for name, c in concepts.items():
                for unit, vals in c.get("units", {}).items():
                    for v in vals:
                        rows.append((path.stem.split("_")[0], d["cik"], d["entityName"], tax, name, c.get("label"), unit,
                                     v.get("start"), v.get("end"), float(v["val"]) if v.get("val") is not None else None,
                                     v.get("accn"), v.get("fy"), v.get("fp"), v.get("form"), v.get("filed"), v.get("frame")))
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["cik"] = df["cik"].astype("int64")                    # some files store the CIK as text
    df["fy"] = pd.to_numeric(df["fy"]).astype("Int64")
    if OUT.exists():
        shutil.rmtree(OUT)
    df.to_parquet(OUT, partition_cols=["taxonomy"], index=False)
    return len(df), "parquet"


def run(engine="auto"):
    from src.db import pipeline_step
    with pipeline_step("flatten_company_facts") as info:
        used = engine
        if engine in ("auto", "spark"):
            try:
                n, fmt = flatten_spark()
                used = "spark"
            except Exception as e:  # no Java, or Windows without winutils
                if engine == "spark":
                    raise
                print(f"  PySpark unavailable ({type(e).__name__}); using pandas engine")
                n, fmt = flatten_pandas()
                used = "pandas"
        else:
            n, fmt = flatten_pandas()
        info["rows"] = n
        info["details"] = f"engine={used}, format={fmt}"
        print(f"  {n:,} facts written to {OUT.relative_to(LAKE_DIR.parent)} as {fmt} (engine: {used})")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="auto", choices=["auto", "spark", "pandas"])
    run(ap.parse_args().engine)
