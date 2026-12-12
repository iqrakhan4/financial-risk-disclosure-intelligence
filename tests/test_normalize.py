import pandas as pd

from src.transformation.normalize_financials import annual, fiscal_year_ends, quarterly

METRICS = {"revenue": {"statement": "income", "period": "duration", "select": "max",
                       "tags": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]},
           "net_income": {"statement": "income", "period": "duration", "tags": ["NetIncomeLoss"]},
           "operating_income": {"statement": "income", "period": "duration", "tags": ["OperatingIncomeLoss"]},
           "total_assets": {"statement": "balance", "period": "instant", "tags": ["Assets"]}}


def fact(concept, start, end, val, form, filed, accn="a1"):
    return {"ticker": "TST", "concept": concept, "unit": "USD", "start": pd.Timestamp(start) if start else pd.NaT,
            "end": pd.Timestamp(end), "val": val, "accn": accn, "form": form, "filed": pd.Timestamp(filed)}


def frame(rows):
    df = pd.DataFrame(rows)
    df["days"] = (df["end"] - df["start"]).dt.days
    return df


def year_end_padding(end):
    # fiscal_year_ends() needs >= 5 annual facts at a date to accept it as a real year end
    return [fact(f"Filler{i}", pd.Timestamp(end) - pd.Timedelta(days=364), end, 1, "10-K", "2025-08-01") for i in range(5)]


def test_fiscal_year_comes_from_period_end_and_latest_filing_wins():
    rows = (year_end_padding("2024-06-30") + year_end_padding("2025-06-30") + [
        fact("RevenueFromContractWithCustomerExcludingAssessedTax", "2023-07-01", "2024-06-30", 100, "10-K", "2024-08-01", "k24"),
        # the 2025 10-K repeats FY2024 (tagged fy=2025 in SEC data) with a recast value
        fact("RevenueFromContractWithCustomerExcludingAssessedTax", "2023-07-01", "2024-06-30", 104, "10-K", "2025-08-01", "k25"),
        fact("RevenueFromContractWithCustomerExcludingAssessedTax", "2024-07-01", "2025-06-30", 120, "10-K", "2025-08-01", "k25"),
        # a smaller 'Revenues' fact must lose to the larger total (select: max)
        fact("Revenues", "2024-07-01", "2025-06-30", 15, "10-K", "2025-08-01", "k25"),
        fact("Assets", None, "2025-06-30", 500, "10-K", "2025-08-01", "k25")])
    df = frame(rows)
    ends = fiscal_year_ends(df)
    a = annual(df, ends, METRICS).set_index(["metric", "fiscal_year"])
    assert a.loc[("revenue", 2024), "val"] == 104 and a.loc[("revenue", 2024), "first_reported_value"] == 100
    assert a.loc[("revenue", 2024), "times_reported"] == 2
    assert a.loc[("revenue", 2025), "val"] == 120 and a.loc[("revenue", 2025), "concept"].startswith("RevenueFrom")
    assert a.loc[("total_assets", 2025), "val"] == 500


def test_q4_is_derived_from_year_minus_three_quarters():
    rows = year_end_padding("2025-12-31") + [
        fact("Revenues", "2025-01-01", "2025-12-31", 400, "10-K", "2026-02-01"),
        fact("Revenues", "2025-01-01", "2025-03-31", 90, "10-Q", "2025-05-01"),
        fact("Revenues", "2025-04-01", "2025-06-30", 100, "10-Q", "2025-08-01"),
        fact("Revenues", "2025-07-01", "2025-09-30", 95, "10-Q", "2025-11-01"),
        # mis-dated full-year value carrying quarter dates: must be ignored
        fact("Revenues", "2025-10-01", "2025-12-31", 400, "10-K", "2026-02-01")]
    df = frame(rows)
    ends = fiscal_year_ends(df)
    a = annual(df, ends, METRICS)
    q = quarterly(df, ends, METRICS, a)
    q4 = q[(q.metric == "revenue") & (q.fiscal_quarter == "Q4")].iloc[0]
    assert q4.derived and q4.val == 115
