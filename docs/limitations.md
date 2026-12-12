# Limitations

* **Sample size:** 30 non-financial US companies, fiscal years 2021–2025. ExxonMobil needs its legacy CIK file.
* **XBRL tag choice** is rule-based; unusual tagging can still mis-map a metric. Validation catches gross errors only.
* **EBIT** is derived (pretax + interest) for companies that do not report operating income; it may include non-operating items.
* **Impairments:** reported EBIT includes one-off charges (e.g. Kraft Heinz 2025), so stressed coverage can be negative for reasons a credit analyst would adjust for.
* **Stress model** is a one-year sensitivity: constant debt, no refinancing schedule, no taxes, sector-level assumptions. It is not a validated regulatory model and it is not a probability of default.
* **Monte Carlo** reuses 1990–2025 history; a future shock outside that range is not represented.
* **ESG:** 4 reports; the rule parser was tuned on them (not an independent test); market- and location-based Scope 2 are kept separate; units are as reported; no ranking across companies because boundaries and methods differ.
* **Delta Lake** is written on Databricks (or with ENABLE_DELTA and the delta-spark jars); locally the lake is Parquet.
* **LLM extractor:** results depend on the model and date of the run; replies are cached so a run can be repeated exactly. It needs a paid API key, so the published `reports/` show it as skipped until it is run with one.
