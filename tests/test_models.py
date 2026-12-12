import numpy as np
import pandas as pd

from src.analytics.ratios import div
from src.esg.extract import _numbers_after, _unit, _years_header
from src.models.stress import stress_one

A = {"sector_output_sensitivity": {"X": 1.0}, "sector_variable_cost_share": {"X": 0.6}, "debt_repricing_share": 1.0}


def test_stress_matches_the_textbook_example():
    # revenue 1,000, 20% margin, 60% variable costs, debt 300 at 5%: -15% revenue, +5% costs, +2pp rates
    r = pd.Series({"sector": "X", "revenue": 1000.0, "operating_income": 200.0, "interest_expense": 15.0, "debt": 300.0})
    rev, costs, ebit, interest = stress_one(r, -0.15, 0.05, 2.0, A)
    assert round(float(rev), 1) == 850.0 and round(float(costs), 1) == 764.4
    assert round(float(ebit), 1) == 85.6 and round(float(interest), 1) == 21.0
    assert round(float(ebit / interest), 2) == 4.08


def test_stress_is_vectorised_for_monte_carlo():
    r = pd.Series({"sector": "X", "revenue": 1000.0, "operating_income": 200.0, "interest_expense": 15.0, "debt": 300.0})
    _, _, ebit, _ = stress_one(r, np.array([0.0, -0.1]), np.array([0.0, 0.0]), np.array([0.0, 0.0]), A)
    assert ebit[0] == 200 and ebit[1] < 200


def test_div_returns_empty_not_infinity():
    out = div(pd.Series([1.0, 1.0]), pd.Series([0.0, 2.0]))
    assert out.isna()[0] and out[1] == 0.5


def test_esg_table_parsing_skips_percentages_and_reads_years():
    text = ("Global CO2e Emissions ('000 metric tonnes) 2025 2024 % Change (2025/2024) Base Year (2020) "
            "Scope 1 14,898 14,408 3.4% 15,088 Scope 2 (market- based) 540 636 (15.1)% 728")
    i = text.index("Scope 2")
    assert _years_header(text[:i]) == [2025, 2024, 2020]
    j = text.index("based)") + len("based)")
    assert _numbers_after(text, j, 3) == [540.0, 636.0, 728.0]
    assert _unit(text) == "thousand tCO2e"
