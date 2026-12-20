#!/usr/bin/env python3
"""
04_build_excel.py
Build the analyst workbook for the Lakeside Medical Partners (fictional) revenue-cycle project.

Reads   build/rcm.db (view v_claim_fact, table carc_codes) and data/clean/_cleaning_log.csv
Writes  excel/healthcare_revenue_cycle_workbook.xlsx

Sheets
  About           purpose, data source, as-of date, sheet guide, metric definitions
  Clean_Data      claim-level fact table (Excel Table "Claims"), one row per claim
  Payer_Summary   payer KPIs with live SUMIFS / COUNTIFS / AVERAGEIFS formulas
  Denial_Analysis denials by CARC code and denial rate by department (live formulas)
  AR_Aging        outstanding A/R by payer x aging bucket (live formulas)
  Monthly_Trend   claims, net charges, payments and denial rate by month of service
  Data_Quality    the cleaning log written by 02_clean_data.py

Summary formulas reference Clean_Data with absolute ranges (e.g. Clean_Data!$K$2:$K$20579) so
they work in Excel, LibreOffice and Google Sheets. The workbook is set to recalculate on open.

Python 3.9 standard library + openpyxl only. Idempotent: the output file is rebuilt every run.
"""
import csv
import datetime as dt
import sqlite3
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "build" / "rcm.db"
CLEAN_LOG = ROOT / "data" / "clean" / "_cleaning_log.csv"
OUT_DIR = ROOT / "excel"
OUT_PATH = OUT_DIR / "healthcare_revenue_cycle_workbook.xlsx"

AS_OF = dt.date(2026, 11, 30)
AR_BUCKETS = ["0-30", "31-60", "61-90", "91-120", "120+"]

# ---------------------------------------------------------------------------------------------
# Styling
# ---------------------------------------------------------------------------------------------
FONT_NAME = "Calibri"
NAVY = "1F3A5F"
F_BASE = Font(name=FONT_NAME, size=11)
F_BOLD = Font(name=FONT_NAME, size=11, bold=True)
F_TITLE = Font(name=FONT_NAME, size=16, bold=True, color=NAVY)
F_SUB = Font(name=FONT_NAME, size=11, italic=True, color="595959")
F_SECTION = Font(name=FONT_NAME, size=12, bold=True, color=NAVY)
F_HEADER = Font(name=FONT_NAME, size=11, bold=True, color="FFFFFF")
FILL_HEADER = PatternFill("solid", fgColor=NAVY)
FILL_TOTAL = PatternFill("solid", fgColor="E7ECF3")
THIN = Side(style="thin", color="BFBFBF")
B_TOTAL = Border(top=Side(style="thin", color="1F3A5F"), bottom=Side(style="double", color="1F3A5F"))
B_HEADER = Border(bottom=THIN)
A_WRAP = Alignment(wrap_text=True, vertical="top")
A_HEADER = Alignment(horizontal="center", vertical="center", wrap_text=True)

FMT_USD = "$#,##0.00"
FMT_USD0 = "$#,##0"
FMT_INT = "#,##0"
FMT_PCT = "0.0%"
FMT_DAYS = "0.0"
FMT_DATE = "yyyy-mm-dd"
FMT_MONTH = "yyyy-mm"

# ---------------------------------------------------------------------------------------------
# Clean_Data columns: (field in v_claim_fact, header, kind)
# kind: text | date | month | usd | flag | int
# ---------------------------------------------------------------------------------------------
CLAIM_COLS = [
    ("claim_id", "claim_id", "text"),
    ("service_date", "service_date", "date"),
    ("service_month", "service_month", "month"),
    ("service_quarter", "service_quarter", "text"),
    ("payer_name", "payer_name", "text"),
    ("payer_type", "payer_type", "text"),
    ("department", "department", "text"),
    ("cpt_code", "cpt_code", "text"),
    ("cpt_category", "cpt_category", "text"),
    ("billed_amount", "billed_amount", "usd"),
    ("expected_amount", "expected_amount", "usd"),
    ("insurance_paid", "insurance_paid", "usd"),
    ("patient_paid", "patient_paid", "usd"),
    ("total_paid", "total_paid", "usd"),
    ("is_adjudicated", "is_adjudicated", "flag"),
    ("is_denied", "is_denied", "flag"),
    ("is_first_pass", "is_first_pass", "flag"),
    ("denial_code", "denial_code", "text"),
    ("denied_amount", "denied_amount", "usd"),
    ("appealed", "appealed", "flag"),
    ("overturned", "overturned", "flag"),
    ("recovered_amount", "recovered_amount", "usd"),
    ("insurance_balance", "insurance_balance", "usd"),
    ("patient_balance", "patient_balance", "usd"),
    ("ar_bucket", "ar_bucket", "text"),
    ("is_mature", "is_mature", "flag"),
    ("days_to_payment", "days_to_payment", "int"),
]
WIDTHS = {"text": 14, "date": 12.5, "month": 10, "usd": 14, "flag": 10, "int": 11}
WIDTH_OVERRIDE = {"claim_id": 13, "payer_name": 26, "payer_type": 19, "department": 18,
                  "cpt_category": 22, "service_quarter": 10, "denial_code": 11, "ar_bucket": 9}


def col_letter(field):
    """Excel column letter of a Clean_Data field."""
    for i, (f, _, _) in enumerate(CLAIM_COLS, start=1):
        if f == field:
            return get_column_letter(i)
    raise KeyError(field)


class Ranges:
    """Absolute references into Clean_Data, e.g. R['payer_name'] -> Clean_Data!$E$2:$E$20579."""

    def __init__(self, last_row):
        self.last_row = last_row

    def __getitem__(self, field):
        c = col_letter(field)
        return "Clean_Data!${0}$2:${0}${1}".format(c, self.last_row)


# ---------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------
def parse_date(s):
    return dt.date.fromisoformat(s) if s else None


def write_header(ws, row, headers, col=1, height=32):
    for j, h in enumerate(headers):
        c = ws.cell(row=row, column=col + j, value=h)
        c.font = F_HEADER
        c.fill = FILL_HEADER
        c.alignment = A_HEADER
        c.border = B_HEADER
    ws.row_dimensions[row].height = height


def style_total_row(ws, row, first_col, last_col):
    for j in range(first_col, last_col + 1):
        c = ws.cell(row=row, column=j)
        c.font = F_BOLD
        c.fill = FILL_TOTAL
        c.border = B_TOTAL


def set_widths(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def title_block(ws, title, subtitle):
    ws["A1"] = title
    ws["A1"].font = F_TITLE
    ws["A2"] = subtitle
    ws["A2"].font = F_SUB
    ws.row_dimensions[1].height = 24


def apply_formats(ws, row, formats, col=1):
    for j, fmt in enumerate(formats):
        if fmt:
            ws.cell(row=row, column=col + j).number_format = fmt


# ---------------------------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------------------------
def load_claims(con):
    fields = ", ".join(f for f, _, _ in CLAIM_COLS)
    rows = con.execute("SELECT {} FROM v_claim_fact ORDER BY service_date, claim_id".format(fields)).fetchall()
    return rows


def load_reference(con):
    payers = [r[0] for r in con.execute(
        "SELECT payer_name FROM v_claim_fact GROUP BY payer_name "
        "ORDER BY CASE WHEN payer_type = 'Self-pay' THEN 1 ELSE 0 END, COUNT(*) DESC, payer_name")]
    carc = con.execute(
        "SELECT k.carc_code, k.carc_description, k.denial_category, k.preventable "
        "FROM carc_codes k JOIN (SELECT denial_code, SUM(denied_amount) AS amt FROM v_claim_fact "
        "WHERE is_denied = 1 GROUP BY denial_code) d ON d.denial_code = k.carc_code "
        "ORDER BY d.amt DESC").fetchall()
    depts = [r[0] for r in con.execute(
        "SELECT department FROM v_claim_fact GROUP BY department ORDER BY COUNT(*) DESC, department")]
    months = [r[0] for r in con.execute(
        "SELECT service_month FROM v_claim_fact GROUP BY service_month ORDER BY service_month")]
    return payers, carc, depts, months


# ---------------------------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------------------------
def build_clean_data(wb, claims):
    ws = wb.create_sheet("Clean_Data")
    headers = [h for _, h, _ in CLAIM_COLS]
    kinds = [k for _, _, k in CLAIM_COLS]
    ws.append(headers)
    for rec in claims:
        out = []
        for v, k in zip(rec, kinds):
            if v is None:
                out.append(None)
            elif k == "date":
                out.append(parse_date(v))
            elif k == "month":
                out.append(dt.date(int(v[:4]), int(v[5:7]), 1))
            elif k == "usd":
                out.append(round(float(v), 2))
            elif k in ("flag", "int"):
                out.append(int(round(v)))
            else:
                out.append(v)
        ws.append(out)
    last_row = len(claims) + 1

    for j, k in enumerate(kinds, start=1):
        fmt = {"date": FMT_DATE, "month": FMT_MONTH, "usd": FMT_USD, "flag": "0", "int": "0"}.get(k)
        if fmt:
            for (cell,) in ws.iter_rows(min_row=2, max_row=last_row, min_col=j, max_col=j):
                cell.number_format = fmt
    for j, c in enumerate(ws[1], start=1):
        c.alignment = A_HEADER
    ws.row_dimensions[1].height = 30
    for j, (field, _, k) in enumerate(CLAIM_COLS, start=1):
        ws.column_dimensions[get_column_letter(j)].width = WIDTH_OVERRIDE.get(field, WIDTHS[k])

    ref = "A1:{}{}".format(get_column_letter(len(CLAIM_COLS)), last_row)
    table = Table(displayName="Claims", ref=ref)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showFirstColumn=False,
                                          showLastColumn=False, showRowStripes=True, showColumnStripes=False)
    ws.add_table(table)
    ws.freeze_panes = "B2"
    return last_row


def build_payer_summary(wb, R, payers):
    ws = wb.create_sheet("Payer_Summary")
    title_block(ws, "Payer summary",
                "Live formulas over Clean_Data. NCR uses the mature cohort (DOS on or before 2026-08-02). "
                "Rates are blank (n/a) where the denominator is zero, e.g. self-pay has no payer adjudication.")
    headers = ["Payer", "Payer type", "Claims", "Net charges (expected)", "Payments", "Net collection rate (mature)",
               "Adjudicated claims", "Denied claims", "Denial rate", "Clean-claim rate", "Avg days to payment",
               "Insurance A/R", "Patient A/R", "Outstanding A/R"]
    hr = 4
    write_header(ws, hr, headers, height=46)
    pay = R["payer_name"]
    first = hr + 1
    for i, p in enumerate(payers):
        r = first + i
        ws.cell(row=r, column=1, value=p)
        ws.cell(row=r, column=2, value="=INDEX({},MATCH($A{},{},0))".format(R["payer_type"], r, pay))
        ws.cell(row=r, column=3, value="=COUNTIFS({},$A{})".format(pay, r))
        ws.cell(row=r, column=4, value="=SUMIFS({},{},$A{})".format(R["expected_amount"], pay, r))
        ws.cell(row=r, column=5, value="=SUMIFS({},{},$A{})".format(R["total_paid"], pay, r))
        ws.cell(row=r, column=6, value='=IFERROR(SUMIFS({tp},{p},$A{r},{m},1)/SUMIFS({ex},{p},$A{r},{m},1),"n/a")'
                .format(tp=R["total_paid"], ex=R["expected_amount"], p=pay, m=R["is_mature"], r=r))
        ws.cell(row=r, column=7, value="=COUNTIFS({},$A{},{},1)".format(pay, r, R["is_adjudicated"]))
        ws.cell(row=r, column=8, value="=COUNTIFS({},$A{},{},1)".format(pay, r, R["is_denied"]))
        ws.cell(row=r, column=9, value='=IFERROR(H{0}/G{0},"n/a")'.format(r))
        ws.cell(row=r, column=10, value='=IFERROR(COUNTIFS({},$A{},{},1)/G{},"n/a")'
                .format(pay, r, R["is_first_pass"], r))
        ws.cell(row=r, column=11, value='=IFERROR(AVERAGEIFS({},{},$A{}),"n/a")'
                .format(R["days_to_payment"], pay, r))
        ws.cell(row=r, column=12, value="=SUMIFS({},{},$A{})".format(R["insurance_balance"], pay, r))
        ws.cell(row=r, column=13, value="=SUMIFS({},{},$A{})".format(R["patient_balance"], pay, r))
        ws.cell(row=r, column=14, value="=L{0}+M{0}".format(r))
    last = first + len(payers) - 1
    t = last + 1
    ws.cell(row=t, column=1, value="Total")
    ws.cell(row=t, column=2, value="All payers")
    for col in (3, 4, 5, 7, 8, 12, 13, 14):
        L = get_column_letter(col)
        ws.cell(row=t, column=col, value="=SUM({0}{1}:{0}{2})".format(L, first, last))
    ws.cell(row=t, column=6, value='=IFERROR(SUMIFS({tp},{m},1)/SUMIFS({ex},{m},1),"n/a")'
            .format(tp=R["total_paid"], ex=R["expected_amount"], m=R["is_mature"]))
    ws.cell(row=t, column=9, value='=IFERROR(H{0}/G{0},"n/a")'.format(t))
    ws.cell(row=t, column=10, value='=IFERROR(COUNTIFS({},1)/G{},"n/a")'.format(R["is_first_pass"], t))
    ws.cell(row=t, column=11, value='=IFERROR(AVERAGE({}),"n/a")'.format(R["days_to_payment"]))
    style_total_row(ws, t, 1, len(headers))

    fmts = [None, None, FMT_INT, FMT_USD, FMT_USD, FMT_PCT, FMT_INT, FMT_INT, FMT_PCT, FMT_PCT, FMT_DAYS,
            FMT_USD, FMT_USD, FMT_USD]
    for r in range(first, t + 1):
        apply_formats(ws, r, fmts)
        for col in (6, 9, 10, 11):
            ws.cell(row=r, column=col).alignment = Alignment(horizontal="right")

    ws.conditional_formatting.add("N{}:N{}".format(first, last),
                                  DataBarRule(start_type="min", end_type="max", color="5B9BD5"))
    ws.conditional_formatting.add("I{}:I{}".format(first, last),
                                  ColorScaleRule(start_type="min", start_color="63BE7B",
                                                 mid_type="percentile", mid_value=50, mid_color="FFEB84",
                                                 end_type="max", end_color="F8696B"))
    ws.conditional_formatting.add("F{}:F{}".format(first, last),
                                  CellIsRule(operator="lessThan", formula=["0.9"], font=Font(color="C00000", bold=True)))

    n = t + 2
    notes = [
        "Notes",
        "Net collection rate = payments / expected (allowed) amount for claims with DOS at least 120 days before 2026-11-30. "
        "Industry benchmark is about 95%; values below 90% are shown in red.",
        "Denial rate = claims with a denial / adjudicated insurance claims. Clean-claim rate = claims paid on first "
        "submission with no denial / adjudicated insurance claims.",
        "Avg days to payment = submission to first insurance payment (claims with a payment). Outstanding A/R = insurance "
        "balance + patient balance on the payer's claims; the AR_Aging sheet shows patient balances as their own row.",
    ]
    for i, txt in enumerate(notes):
        c = ws.cell(row=n + i, column=1, value=txt)
        c.font = F_SECTION if i == 0 else F_BASE
        if i:
            ws.merge_cells(start_row=n + i, start_column=1, end_row=n + i, end_column=14)
            c.alignment = A_WRAP
            ws.row_dimensions[n + i].height = 30
    set_widths(ws, [27, 19, 9, 15, 15, 13, 12, 10, 10, 10, 11, 14, 14, 15])
    ws.freeze_panes = "B5"
    return first, last, t


def build_denials(wb, R, carc, depts):
    ws = wb.create_sheet("Denial_Analysis")
    title_block(ws, "Denial analysis",
                "Live formulas over Clean_Data. One denial per denied claim. 'Worked' = a corrected claim or "
                "appeal was sent. Never-worked $ = denied amount on denials with no appeal.")
    ws["A3"] = "Denials by reason (CARC)"
    ws["A3"].font = F_SECTION
    headers = ["CARC code", "Description", "Root-cause category", "Preventable", "Denials", "Denied $",
               "Share of denied $", "Worked", "Worked rate", "Overturned", "Recovered $", "Never-worked $"]
    hr = 4
    write_header(ws, hr, headers, height=34)
    code = R["denial_code"]
    first = hr + 1
    for i, (cc, desc, cat, prev) in enumerate(carc):
        r = first + i
        ws.cell(row=r, column=1, value=cc)
        ws.cell(row=r, column=2, value=desc)
        ws.cell(row=r, column=3, value=cat)
        ws.cell(row=r, column=4, value=prev)
        ws.cell(row=r, column=5, value="=COUNTIFS({},$A{},{},1)".format(code, r, R["is_denied"]))
        ws.cell(row=r, column=6, value="=SUMIFS({},{},$A{})".format(R["denied_amount"], code, r))
        ws.cell(row=r, column=8, value="=COUNTIFS({},$A{},{},1)".format(code, r, R["appealed"]))
        ws.cell(row=r, column=9, value='=IFERROR(H{0}/E{0},"n/a")'.format(r))
        ws.cell(row=r, column=10, value="=COUNTIFS({},$A{},{},1)".format(code, r, R["overturned"]))
        ws.cell(row=r, column=11, value="=SUMIFS({},{},$A{})".format(R["recovered_amount"], code, r))
        ws.cell(row=r, column=12, value="=SUMIFS({},{},$A{},{},0)".format(R["denied_amount"], code, r, R["appealed"]))
    last = first + len(carc) - 1
    t = last + 1
    for i in range(first, t):
        ws.cell(row=i, column=7, value='=IFERROR(F{0}/$F${1},"n/a")'.format(i, t))
    ws.cell(row=t, column=1, value="Total")
    for col in (5, 6, 8, 10, 11, 12):
        L = get_column_letter(col)
        ws.cell(row=t, column=col, value="=SUM({0}{1}:{0}{2})".format(L, first, last))
    ws.cell(row=t, column=7, value='=IFERROR(F{0}/$F${0},"n/a")'.format(t))
    ws.cell(row=t, column=9, value='=IFERROR(H{0}/E{0},"n/a")'.format(t))
    style_total_row(ws, t, 1, len(headers))
    fmts = [None, None, None, None, FMT_INT, FMT_USD, FMT_PCT, FMT_INT, FMT_PCT, FMT_INT, FMT_USD, FMT_USD]
    for r in range(first, t + 1):
        apply_formats(ws, r, fmts)
        ws.cell(row=r, column=2).alignment = Alignment(wrap_text=True, vertical="center")
    ws.conditional_formatting.add("F{}:F{}".format(first, last),
                                  DataBarRule(start_type="min", end_type="max", color="5B9BD5"))
    ws.conditional_formatting.add("L{}:L{}".format(first, last),
                                  DataBarRule(start_type="min", end_type="max", color="F4B183"))
    ws.conditional_formatting.add("I{}:I{}".format(first, last),
                                  ColorScaleRule(start_type="min", start_color="F8696B",
                                                 mid_type="percentile", mid_value=50, mid_color="FFEB84",
                                                 end_type="max", end_color="63BE7B"))

    # Department table
    d0 = t + 3
    ws.cell(row=d0 - 1, column=1, value="Denial rate by department").font = F_SECTION
    dh = ["Department", "Adjudicated claims", "Denied claims", "Denial rate", "Denied $", "Never-worked $"]
    write_header(ws, d0, dh, height=34)
    dfirst = d0 + 1
    dep = R["department"]
    for i, d in enumerate(depts):
        r = dfirst + i
        ws.cell(row=r, column=1, value=d)
        ws.cell(row=r, column=2, value="=COUNTIFS({},$A{},{},1)".format(dep, r, R["is_adjudicated"]))
        ws.cell(row=r, column=3, value="=COUNTIFS({},$A{},{},1)".format(dep, r, R["is_denied"]))
        ws.cell(row=r, column=4, value='=IFERROR(C{0}/B{0},"n/a")'.format(r))
        ws.cell(row=r, column=5, value="=SUMIFS({},{},$A{})".format(R["denied_amount"], dep, r))
        ws.cell(row=r, column=6, value="=SUMIFS({},{},$A{},{},0)".format(R["denied_amount"], dep, r, R["appealed"]))
    dlast = dfirst + len(depts) - 1
    dt_ = dlast + 1
    ws.cell(row=dt_, column=1, value="Total")
    for col in (2, 3, 5, 6):
        L = get_column_letter(col)
        ws.cell(row=dt_, column=col, value="=SUM({0}{1}:{0}{2})".format(L, dfirst, dlast))
    ws.cell(row=dt_, column=4, value='=IFERROR(C{0}/B{0},"n/a")'.format(dt_))
    style_total_row(ws, dt_, 1, len(dh))
    for r in range(dfirst, dt_ + 1):
        apply_formats(ws, r, [None, FMT_INT, FMT_INT, FMT_PCT, FMT_USD, FMT_USD])
    ws.conditional_formatting.add("D{}:D{}".format(dfirst, dlast),
                                  ColorScaleRule(start_type="min", start_color="63BE7B",
                                                 mid_type="percentile", mid_value=50, mid_color="FFEB84",
                                                 end_type="max", end_color="F8696B"))
    set_widths(ws, [20, 44, 24, 12, 10, 14, 11, 10, 10, 11, 14, 15])
    ws.freeze_panes = "A5"
    return first, last, t, dfirst, dlast


def build_ar_aging(wb, R, payers):
    ws = wb.create_sheet("AR_Aging")
    title_block(ws, "A/R aging by responsible party (as of 2026-11-30)",
                "Live formulas over Clean_Data. Aging counts days from date of service. Payer rows use "
                "insurance_balance; the patient row uses patient_balance across all payers.")
    headers = ["Responsible party"] + ["{} days".format(b) for b in AR_BUCKETS] + \
              ["Total A/R", "A/R over 90 days", "% over 90", "Share of all A/R > 90"]
    hr = 4
    write_header(ws, hr, headers, height=34)
    # Criteria row (hidden helper) holds the exact ar_bucket values used by SUMIFS
    cr = 3
    for j, b in enumerate(AR_BUCKETS, start=2):
        c = ws.cell(row=cr, column=j, value=b)
        c.font = Font(name=FONT_NAME, size=9, color="808080")
        c.alignment = Alignment(horizontal="center")
    ws.cell(row=cr, column=1, value="ar_bucket value:").font = Font(name=FONT_NAME, size=9, color="808080")

    insurance_payers = [p for p in payers if p != "Self-pay"]
    first = hr + 1
    rows = [(p, "insurance") for p in insurance_payers] + [("Patient / self-pay", "patient")]
    pay, bucket = R["payer_name"], R["ar_bucket"]
    for i, (name, kind) in enumerate(rows):
        r = first + i
        ws.cell(row=r, column=1, value=name)
        for j in range(2, 2 + len(AR_BUCKETS)):
            L = get_column_letter(j)
            if kind == "insurance":
                f = "=SUMIFS({},{},$A{},{},{}${})".format(R["insurance_balance"], pay, r, bucket, L, cr)
            else:
                f = "=SUMIFS({},{},{}${})".format(R["patient_balance"], bucket, L, cr)
            ws.cell(row=r, column=j, value=f)
    last = first + len(rows) - 1
    t = last + 1
    ws.cell(row=t, column=1, value="Total")
    for j in range(2, 2 + len(AR_BUCKETS)):
        L = get_column_letter(j)
        ws.cell(row=t, column=j, value="=SUM({0}{1}:{0}{2})".format(L, first, last))
    for r in range(first, t + 1):
        ws.cell(row=r, column=7, value="=SUM(B{0}:F{0})".format(r))
        ws.cell(row=r, column=8, value="=E{0}+F{0}".format(r))
        ws.cell(row=r, column=9, value='=IFERROR(H{0}/G{0},"n/a")'.format(r))
        ws.cell(row=r, column=10, value='=IFERROR(H{0}/$H${1},"n/a")'.format(r, t))
        apply_formats(ws, r, [None] + [FMT_USD] * 7 + [FMT_PCT, FMT_PCT])
    style_total_row(ws, t, 1, len(headers))
    ws.conditional_formatting.add("B{}:F{}".format(first, last),
                                  ColorScaleRule(start_type="min", start_color="FFFFFF",
                                                 end_type="max", end_color="F8696B"))
    ws.conditional_formatting.add("I{}:I{}".format(first, last),
                                  ColorScaleRule(start_type="min", start_color="63BE7B",
                                                 mid_type="percentile", mid_value=50, mid_color="FFEB84",
                                                 end_type="max", end_color="F8696B"))
    ws.conditional_formatting.add("G{}:G{}".format(first, last),
                                  DataBarRule(start_type="min", end_type="max", color="5B9BD5"))
    n = t + 2
    ws.cell(row=n, column=1, value="Notes").font = F_SECTION
    for i, txt in enumerate([
        "Over 90 days = the 91-120 and 120+ buckets. Total A/R reconciles to the Outstanding A/R total on Payer_Summary.",
        "Patient / self-pay = patient responsibility (deductibles, coinsurance, copays) and self-pay amounts not yet "
        "paid or written off, for claims of every payer.",
    ], start=1):
        c = ws.cell(row=n + i, column=1, value=txt)
        c.alignment = A_WRAP
        ws.merge_cells(start_row=n + i, start_column=1, end_row=n + i, end_column=10)
        ws.row_dimensions[n + i].height = 30
    set_widths(ws, [27, 14, 14, 14, 14, 14, 15, 15, 10, 12])
    ws.freeze_panes = "B5"
    return first, last, t


def build_monthly(wb, R, months):
    ws = wb.create_sheet("Monthly_Trend")
    title_block(ws, "Monthly trend by month of service",
                "Live formulas over Clean_Data. Payments are all cash posted to the claims of that service month "
                "(to date), so recent months look low until they mature. Denial rate excludes self-pay; "
                "Nov 2026 is mostly not yet adjudicated.")
    headers = ["Service month", "Claims", "Billed charges", "Net charges (expected)", "Payments on these claims",
               "Payments / net charges", "Adjudicated claims", "Denied claims", "Denial rate"]
    hr = 4
    write_header(ws, hr, headers, height=34)
    mon = R["service_month"]
    first = hr + 1
    for i, m in enumerate(months):
        r = first + i
        ws.cell(row=r, column=1, value=dt.date(int(m[:4]), int(m[5:7]), 1)).number_format = FMT_MONTH
        ws.cell(row=r, column=2, value="=COUNTIFS({},$A{})".format(mon, r))
        ws.cell(row=r, column=3, value="=SUMIFS({},{},$A{})".format(R["billed_amount"], mon, r))
        ws.cell(row=r, column=4, value="=SUMIFS({},{},$A{})".format(R["expected_amount"], mon, r))
        ws.cell(row=r, column=5, value="=SUMIFS({},{},$A{})".format(R["total_paid"], mon, r))
        ws.cell(row=r, column=6, value='=IFERROR(E{0}/D{0},"n/a")'.format(r))
        ws.cell(row=r, column=7, value="=COUNTIFS({},$A{},{},1)".format(mon, r, R["is_adjudicated"]))
        ws.cell(row=r, column=8, value="=COUNTIFS({},$A{},{},1)".format(mon, r, R["is_denied"]))
        ws.cell(row=r, column=9, value='=IFERROR(H{0}/G{0},"n/a")'.format(r))
    last = first + len(months) - 1
    t = last + 1
    ws.cell(row=t, column=1, value="Total")
    for col in (2, 3, 4, 5, 7, 8):
        L = get_column_letter(col)
        ws.cell(row=t, column=col, value="=SUM({0}{1}:{0}{2})".format(L, first, last))
    ws.cell(row=t, column=6, value='=IFERROR(E{0}/D{0},"n/a")'.format(t))
    ws.cell(row=t, column=9, value='=IFERROR(H{0}/G{0},"n/a")'.format(t))
    style_total_row(ws, t, 1, len(headers))
    for r in range(first, t + 1):
        apply_formats(ws, r, [FMT_MONTH if r < t else None, FMT_INT, FMT_USD, FMT_USD, FMT_USD, FMT_PCT,
                              FMT_INT, FMT_INT, FMT_PCT])
        ws.cell(row=r, column=1).alignment = Alignment(horizontal="left")
    ws.conditional_formatting.add("E{}:E{}".format(first, last),
                                  DataBarRule(start_type="min", end_type="max", color="5B9BD5"))
    ws.conditional_formatting.add("I{}:I{}".format(first, last),
                                  ColorScaleRule(start_type="min", start_color="63BE7B",
                                                 mid_type="percentile", mid_value=50, mid_color="FFEB84",
                                                 end_type="max", end_color="F8696B"))
    set_widths(ws, [13, 9, 15, 15, 15, 12, 12, 10, 10])
    ws.freeze_panes = "B5"
    return first, last, t


def build_data_quality(wb):
    ws = wb.create_sheet("Data_Quality")
    title_block(ws, "Data quality: cleaning log",
                "Every rule applied by scripts/02_clean_data.py to the raw exports, with the number of rows "
                "(or fields, where noted) affected.")
    with open(CLEAN_LOG, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    header, body = rows[0], rows[1:]
    hr = 4
    for j, h in enumerate(["Table", "Rule", "Rows affected"], start=1):
        ws.cell(row=hr, column=j, value=h)
    for i, rec in enumerate(body, start=1):
        r = hr + i
        ws.cell(row=r, column=1, value=rec[0])
        ws.cell(row=r, column=2, value=rec[1]).alignment = Alignment(wrap_text=True, vertical="top")
        c = ws.cell(row=r, column=3, value=int(rec[2]))
        c.number_format = FMT_INT
        ws.cell(row=r, column=1).alignment = Alignment(vertical="top")
        c.alignment = Alignment(vertical="top")
    last = hr + len(body)
    for c in ws[hr]:
        c.alignment = A_HEADER
    tbl = Table(displayName="CleaningLog", ref="A{}:C{}".format(hr, last))
    tbl.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(tbl)
    n = last + 2
    ws.cell(row=n, column=1, value="Validation checks").font = F_SECTION
    for i, txt in enumerate([
        "Post-load data-quality checks (duplicate keys, orphan records, unknown payers, negative amounts, "
        "date ordering, balance reconciliation) are in sql/02_data_quality_checks.sql; results are written "
        "to sql/results/dq_checks.csv.",
        "The full cleaning narrative, with examples of each raw-data problem, is in data/cleaning_log.md.",
    ], start=1):
        c = ws.cell(row=n + i, column=1, value=txt)
        c.alignment = A_WRAP
        ws.merge_cells(start_row=n + i, start_column=1, end_row=n + i, end_column=3)
        ws.row_dimensions[n + i].height = 32
    set_widths(ws, [18, 100, 14])
    ws.freeze_panes = "A5"
    return len(body)


def build_about(ws, n_claims, last_row, n_log):
    ws.title = "About"
    title_block(ws, "Lakeside Medical Partners: revenue-cycle analysis workbook",
                "Fictional multi-specialty physician group. All data is synthetic.")
    r = 4

    def section(title):
        nonlocal r
        r += 1
        ws.cell(row=r, column=1, value=title).font = F_SECTION
        r += 1

    def kv(k, v):
        nonlocal r
        ws.cell(row=r, column=1, value=k).font = F_BOLD
        c = ws.cell(row=r, column=2, value=v)
        c.alignment = A_WRAP
        ws.cell(row=r, column=1).alignment = Alignment(vertical="top")
        lines = max(1, len(str(v)) // 95 + 1)
        ws.row_dimensions[r].height = 15 * lines + 2
        r += 1

    section("Purpose")
    kv("Business question", "Where is the practice losing or delaying revenue between the visit and the payment: "
       "which payers, denial reasons and departments drive denials, how old the A/R is, and how net collections "
       "compare with the 95% benchmark.")
    kv("How to use", "Start with Payer_Summary, then Denial_Analysis and AR_Aging. Every number on the summary "
       "sheets is a live SUMIFS / COUNTIFS / AVERAGEIFS formula over Clean_Data, so filtering or editing "
       "Clean_Data and recalculating updates them. The Claims table on Clean_Data has filters on every column.")

    section("Data")
    kv("Source", "Synthetic data generated by scripts/01_generate_data.py, cleaned by scripts/02_clean_data.py and "
       "modeled in SQLite (sql/01_schema.sql, view v_claim_fact). No real patients, providers or payers' "
       "contract terms are represented.")
    kv("As-of date", AS_OF.isoformat() + " (dates of service 2025-01-01 to 2026-11-30).")
    kv("Rows", "Clean_Data holds all {:,} clean claims (rows 2 to {:,}); nothing is sampled. It is the "
       "claim-level fact table: payment, denial, appeal and A/R fields are pre-aggregated to one row per claim "
       "from the payments, denials and appeals tables. Transaction-level tables are in data/clean/."
       .format(n_claims, last_row))
    kv("Columns", "A subset of the v_claim_fact view: 27 of its fields (identifiers, service dates, payer, "
       "department, CPT, amounts, denial/appeal flags, balances, aging). 0/1 fields are integer flags.")

    section("Sheet guide")
    for name, desc in [
        ("About", "This page."),
        ("Clean_Data", "Excel Table 'Claims': one row per claim, frozen header, filters."),
        ("Payer_Summary", "Claims, net charges, payments, net collection rate (mature cohort), denial rate, "
                          "clean-claim rate, days to payment and outstanding A/R per payer, with a total row."),
        ("Denial_Analysis", "Denials by CARC reason: count, dollars, worked/appealed, overturned, recovered and "
                            "never-worked dollars; denial rate by department."),
        ("AR_Aging", "Outstanding balance by payer and aging bucket, plus patient balances, totals and % over 90 days."),
        ("Monthly_Trend", "Claims, charges, payments on those claims and denial rate by month of service."),
        ("Data_Quality", "The cleaning log ({} rules) and where the validation checks live.".format(n_log)),
    ]:
        kv(name, desc)

    section("Metric definitions")
    for name, desc in [
        ("Net charges", "Expected (allowed) amount under the payer contract; self-pay = charge less the 40% "
                        "self-pay discount."),
        ("Payments", "Insurance payments + patient payments posted to the claim (total_paid)."),
        ("Net collection rate", "Payments / net charges for claims with DOS at least 120 days before the as-of date "
                                "(is_mature = 1), so the cohort has had time to pay. Benchmark: about 95%."),
        ("Denial rate", "Adjudicated insurance claims with a full or partial denial / adjudicated insurance claims."),
        ("Clean-claim rate", "Adjudicated insurance claims paid on the first submission with no denial / "
                             "adjudicated insurance claims (is_first_pass)."),
        ("Days to payment", "Days from claim submission to the first insurance payment."),
        ("Outstanding A/R", "insurance_balance (still owed by the payer) + patient_balance (patient responsibility "
                            "or self-pay amount not yet paid or written off)."),
        ("A/R aging", "Days from date of service to the as-of date, bucketed 0-30, 31-60, 61-90, 91-120, 120+."),
        ("Worked / never worked", "A denial is worked when a corrected claim or appeal was sent (appealed = 1)."),
    ]:
        kv(name, desc)

    section("Notes")
    kv("Recalculation", "The workbook is saved with 'recalculate on open'. If values show as 0 in a viewer that "
       "does not calculate formulas, open it in Excel, LibreOffice or Google Sheets.")
    kv("Reconciliation", "Summary totals match the SQL results in sql/results/ (e.g. q05 denial rate by payer, "
       "q13 A/R aging, q20 payer scorecard).")
    set_widths(ws, [24, 100])
    ws.sheet_view.showGridLines = False


# ---------------------------------------------------------------------------------------------
def main():
    con = sqlite3.connect(str(DB_PATH))
    try:
        claims = load_claims(con)
        payers, carc, depts, months = load_reference(con)
    finally:
        con.close()

    wb = Workbook()
    about = wb.active
    last_row = build_clean_data(wb, claims)
    R = Ranges(last_row)
    build_payer_summary(wb, R, payers)
    build_denials(wb, R, carc, depts)
    build_ar_aging(wb, R, payers)
    build_monthly(wb, R, months)
    n_log = build_data_quality(wb)
    build_about(about, len(claims), last_row, n_log)

    # Sheet order: About, summaries, Clean_Data, Data_Quality
    order = ["About", "Payer_Summary", "Denial_Analysis", "AR_Aging", "Monthly_Trend", "Clean_Data", "Data_Quality"]
    wb._sheets = [wb[n] for n in order]
    wb.active = 0
    for ws in wb.worksheets:
        ws.sheet_properties.tabColor = NAVY if ws.title in ("About", "Data_Quality", "Clean_Data") else "5B9BD5"

    wb.calculation.fullCalcOnLoad = True
    fixed = dt.datetime(2026, 11, 30, 0, 0, 0)
    wb.properties.creator = "Portfolio project"
    wb.properties.title = "Lakeside Medical Partners revenue-cycle workbook (synthetic data)"
    wb.properties.created = fixed
    wb.properties.modified = fixed

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = OUT_PATH.with_suffix(".tmp.xlsx")
    wb.save(str(tmp))
    tmp.replace(OUT_PATH)
    size = OUT_PATH.stat().st_size
    print("Wrote {} ({:,} claims, {:.2f} MB)".format(OUT_PATH.relative_to(ROOT), len(claims), size / 1e6))
    if size > 5 * 1024 * 1024:
        raise SystemExit("ERROR: workbook exceeds 5 MB")


if __name__ == "__main__":
    main()
