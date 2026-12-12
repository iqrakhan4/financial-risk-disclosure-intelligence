"""Builds excel/finscope_stress_model.xlsx: a live Excel model with formulas (not pasted values).

Sheet 'Stress model': yellow input cells for the shocks at the top; one row per company with its
latest 10-K figures; every stressed number is an Excel formula, so an analyst can change a shock and
watch coverage update. Sheets 'Ratios 2025' and 'Peer medians' hold reference data.
"""
import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from src.config import ROOT
from src.db import pipeline_step, query
from src.models.stress import ASSUMPTIONS, company_inputs

OUT = ROOT / "excel" / "finscope_stress_model.xlsx"
YELLOW, HEAD = PatternFill("solid", fgColor="FEF3C7"), PatternFill("solid", fgColor="7C2D12")


def build():
    comp, _ = company_inputs()
    scen = query("SELECT * FROM core.fact_risk_scenarios").set_index("scenario")
    wb = Workbook()
    ws = wb.active
    ws.title = "Stress model"
    ws["A1"] = "FinScope corporate stress model - change the yellow cells"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Sensitivity model, not a regulatory stress test or probability of default. USD millions."
    inputs = [("Revenue shock (output change)", float(scen.loc["severe", "revenue_shock"]), "0.0%"),
              ("Cost inflation above normal", float(scen.loc["severe", "cost_inflation"]), "0.0%"),
              ("Interest rate shock (percentage points)", float(scen.loc["severe", "rate_shock_pp"]), "0.00"),
              ("Share of debt repricing within a year", ASSUMPTIONS["debt_repricing_share"], "0%")]
    for i, (label, val, fmt) in enumerate(inputs, start=4):
        ws.cell(i, 1, label)
        c = ws.cell(i, 2, val)
        c.fill, c.number_format = YELLOW, fmt
    ws["C4"] = "Pre-filled with the SEVERE scenario (worst 12-month moves 1990-2025, from FRED)"
    hdr = ["Ticker", "Sector", "Fiscal year", "Revenue", "EBIT", "Interest expense", "Total debt", "Sector sensitivity",
           "Variable cost share", "Stressed revenue", "Stressed costs", "Stressed EBIT", "Stressed interest",
           "Coverage now", "Stressed coverage", "EBIT change"]
    r0 = 10
    for j, h in enumerate(hdr, 1):
        c = ws.cell(r0, j, h)
        c.fill, c.font = HEAD, Font(color="FFFFFF", bold=True)
    for i, (t, r) in enumerate(comp.sort_values("sector").iterrows(), start=r0 + 1):
        vals = [t, r.sector, int(r.fiscal_year), r.revenue / 1e6, r.operating_income / 1e6, r.interest_expense / 1e6,
                r.debt / 1e6, ASSUMPTIONS["sector_output_sensitivity"][r.sector], ASSUMPTIONS["sector_variable_cost_share"][r.sector]]
        for j, v in enumerate(vals, 1):
            ws.cell(i, j, v)
        ws.cell(i, 10, f"=D{i}*(1+H{i}*$B$4)")
        ws.cell(i, 11, f"=((D{i}-E{i})*I{i}*(1+H{i}*$B$4)+(D{i}-E{i})*(1-I{i}))*(1+$B$5)")
        ws.cell(i, 12, f"=J{i}-K{i}")
        ws.cell(i, 13, f"=F{i}+G{i}*$B$7*$B$6/100")
        ws.cell(i, 14, f"=IFERROR(E{i}/F{i},\"n/a\")")
        ws.cell(i, 15, f"=IFERROR(L{i}/M{i},\"n/a\")")
        ws.cell(i, 16, f"=IFERROR((L{i}-E{i})/ABS(E{i}),\"n/a\")")
        for j in (4, 5, 6, 7, 10, 11, 12, 13):
            ws.cell(i, j).number_format = "#,##0"
        for j in (14, 15):
            ws.cell(i, j).number_format = '0.0"x"'
        ws.cell(i, 16).number_format = "0%"
    last = r0 + len(comp)
    ws.conditional_formatting.add(f"O{r0+1}:O{last}", CellIsRule(operator="lessThan", formula=["1.5"], fill=PatternFill("solid", fgColor="FECACA")))
    ws.cell(last + 2, 1, "Companies below 1.5x stressed coverage:")
    ws.cell(last + 2, 2, f'=COUNTIF(O{r0+1}:O{last},"<1.5")')
    for j in range(1, 17):
        ws.column_dimensions[get_column_letter(j)].width = 14 if j > 2 else 30 if j == 1 else 12
    ws.column_dimensions["A"].width = 38
    ws.freeze_panes = f"B{r0+1}"

    rat = query("""SELECT ticker, ratio, value FROM core.fact_financial_ratios WHERE fiscal_year = 2025""")
    piv = rat.pivot_table(index="ticker", columns="ratio", values="value")
    ws2 = wb.create_sheet("Ratios 2025")
    ws2.append(["ticker"] + list(piv.columns))
    for t, row in piv.iterrows():
        ws2.append([t] + [None if pd.isna(v) else float(v) for v in row.values])
    peers = query("""SELECT c.sector, r.ratio, PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY r.value) AS median
                     FROM core.fact_financial_ratios r JOIN core.dim_company c USING (ticker)
                     WHERE r.fiscal_year = 2025 GROUP BY 1, 2""").pivot(index="sector", columns="ratio", values="median")
    ws3 = wb.create_sheet("Peer medians")
    ws3.append(["sector"] + list(peers.columns))
    for s, row in peers.iterrows():
        ws3.append([s] + [None if pd.isna(v) else float(v) for v in row.values])
    for w in (ws2, ws3):
        for c in w[1]:
            c.fill, c.font = HEAD, Font(color="FFFFFF", bold=True)
        w.freeze_panes = "B2"
    OUT.parent.mkdir(exist_ok=True)
    wb.save(OUT)
    return len(comp)


def run():
    with pipeline_step("excel_model") as info:
        info["rows"] = build()
        print(f"  wrote {OUT.name} with live formulas for {info['rows']} companies")


if __name__ == "__main__":
    run()
