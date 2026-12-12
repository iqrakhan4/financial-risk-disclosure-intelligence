# Databricks notebook source
# MAGIC %md
# MAGIC # FinScope – flatten SEC company facts into a Delta table
# MAGIC Upload `data/raw/sec/companyfacts/*.json` to a Unity Catalog volume (or DBFS), set `SRC` below, run all.
# MAGIC Same logic as `src/transformation/flatten_facts.py`, written for Databricks (Delta Lake is built in).

# COMMAND ----------
from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, DoubleType, LongType, MapType, StringType, StructField, StructType

SRC = "/Volumes/main/finscope/raw/companyfacts/*.json"   # change to your volume path
TARGET = "main.finscope.company_facts"                     # catalog.schema.table

value = StructType([StructField(n, t) for n, t in [
    ("start", StringType()), ("end", StringType()), ("val", DoubleType()), ("accn", StringType()),
    ("fy", LongType()), ("fp", StringType()), ("form", StringType()), ("filed", StringType()), ("frame", StringType())]])
concept = StructType([StructField("label", StringType()), StructField("description", StringType()),
                      StructField("units", MapType(StringType(), ArrayType(value)))])
schema = StructType([StructField("cik", LongType()), StructField("entityName", StringType()),
                     StructField("facts", MapType(StringType(), MapType(StringType(), concept)))])

# COMMAND ----------
raw = spark.read.schema(schema).option("multiLine", True).json(SRC)
facts = (raw.withColumn("ticker", F.regexp_extract(F.col("_metadata.file_path"), r"([A-Z.]+)(_legacy)?\.json$", 1))
         .select("ticker", "cik", F.col("entityName").alias("entity_name"), F.explode("facts").alias("taxonomy", "concepts"))
         .select("ticker", "cik", "entity_name", "taxonomy", F.explode("concepts").alias("concept", "c"))
         .select("ticker", "cik", "entity_name", "taxonomy", "concept", F.col("c.label").alias("label"),
                 F.explode("c.units").alias("unit", "vals"))
         .select("ticker", "cik", "entity_name", "taxonomy", "concept", "label", "unit", F.explode("vals").alias("v"))
         .select("ticker", "cik", "entity_name", "taxonomy", "concept", "label", "unit",
                 *[F.col(f"v.{k}").alias(k) for k in ["start", "end", "val", "accn", "fy", "fp", "form", "filed", "frame"]]))

# COMMAND ----------
facts.write.format("delta").mode("overwrite").partitionBy("taxonomy").saveAsTable(TARGET)
display(spark.sql(f"SELECT ticker, COUNT(*) AS facts FROM {TARGET} GROUP BY ticker ORDER BY facts DESC"))

# COMMAND ----------
# MAGIC %md Delta keeps every version: `DESCRIBE HISTORY` shows each load, and `VERSION AS OF` reads an older one.

# COMMAND ----------
display(spark.sql(f"DESCRIBE HISTORY {TARGET}"))
