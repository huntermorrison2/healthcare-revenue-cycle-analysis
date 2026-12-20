#!/usr/bin/env python3
"""
03_run_analysis.py
Loads data/clean/*.csv into SQLite (build/rcm.db), runs the SQL files in order, writes each
named query result to sql/results/<name>.csv, and writes docs/data.js for the dashboard.

  sql/01_schema.sql              tables + v_claim_fact view
  sql/02_data_quality_checks.sql post-load checks (build stops if a "must be 0" check fails)
  sql/03_analysis.sql            the business questions (Q01..Q24)
  sql/04_dashboard_extracts.sql  additive cubes for the browser-side filters
"""
import csv
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLEAN = ROOT / "data" / "clean"
SQL = ROOT / "sql"
RES = SQL / "results"
BUILD = ROOT / "build"
DOCS = ROOT / "docs"
for d in (RES, BUILD, DOCS):
    d.mkdir(parents=True, exist_ok=True)

DB = BUILD / "rcm.db"
if DB.exists():
    DB.unlink()
con = sqlite3.connect(DB)
con.executescript((SQL / "01_schema.sql").read_text())

# ---------------------------------------------------------------- load
for table in ["payers", "providers", "cpt_codes", "carc_codes", "claims", "payments", "denials", "appeals"]:
    info = con.execute(f"PRAGMA table_info({table})").fetchall()
    cols = [c[1] for c in info]
    types = {c[1]: c[2].upper() for c in info}

    def conv(col, v):
        if v == "":
            return None
        if types[col] == "REAL":
            return float(v)
        if types[col] == "INTEGER":
            return int(float(v))
        return v

    with open(CLEAN / f"{table}.csv", newline="") as f:
        rows = [[conv(c, r[c]) for c in cols] for r in csv.DictReader(f)]
    con.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)
con.commit()


def blocks(path):
    """Yield (name, sql) for each '-- @name:' block in a .sql file."""
    text = path.read_text()
    parts = re.split(r"^-- @name:\s*(\w+)\s*$", text, flags=re.M)
    for i in range(1, len(parts), 2):
        body = parts[i + 1]
        body = body[: body.rfind(";") + 1]          # drop comments that belong to the next block
        yield parts[i], body


results = {}
for f in ["02_data_quality_checks.sql", "03_analysis.sql", "04_dashboard_extracts.sql"]:
    for name, q in blocks(SQL / f):
        cur = con.execute(q)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        results[name] = rows
        if not name.startswith("cube_"):
            with open(RES / f"{name}.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerows(rows)

failed = [r for r in results["dq_checks"] if r["expectation"] == "must be 0" and r["failing_rows"] != 0]
if failed:
    raise SystemExit(f"Data-quality checks failed: {failed}")
print(f"wrote {len([n for n in results if not n.startswith('cube_')])} result files to sql/results/")

# ---------------------------------------------------------------- headline numbers
R = results
one = lambda name: R[name][0]
tot = one("q01_volume_totals")
ncr = R["q02_collection_rates"][0]
fpr = one("q04_first_pass_and_denial_rate")
dar = one("q12_days_in_ar")
apl = one("q16_appeals_summary")
imp = {r["metric"]: r["value"] for r in R["q24_recommendation_impact"]}
by_payer = {r["payer_name"]: r for r in R["q05_denial_rate_by_payer"]}
aetna = by_payer["Aetna"]
oth_adj = sum(r["adjudicated_claims"] for r in R["q05_denial_rate_by_payer"] if r["payer_name"] != "Aetna")
oth_den = sum(r["denied_claims"] for r in R["q05_denial_rate_by_payer"] if r["payer_name"] != "Aetna")
pa = {(r["period"][0], r["service_group"]): r for r in R["q21_aetna_prior_auth"]}
pa_before = pa[("1", "Services on prior-auth list")]["prior_auth_denial_rate"]
pa_after = pa[("2", "Services on prior-auth list")]["prior_auth_denial_rate"]
dept = {r["department"]: r for r in R["q22_front_end_denials"]}
ortho = dept["Orthopedics"]
fe_all_adj = sum(r["adjudicated_claims"] for r in R["q22_front_end_denials"])
fe_all_den = sum(r["front_end_denials"] for r in R["q22_front_end_denials"])
fe_oth_rate = (fe_all_den - ortho["front_end_denials"]) / (fe_all_adj - ortho["adjudicated_claims"])
aging = {r["responsible_party"]: r for r in R["q13_ar_aging_by_payer"]}
aging_total = aging.pop("Total")
top90 = sorted(aging.values(), key=lambda r: -r["ar_over_90"])[:3]
bridge = {r["component"]: r for r in R["q03_ncr_leakage_bridge"]}
tf_total = sum(r["timely_filing_writeoff"] for r in R["q19_timely_filing_writeoffs"])
reasons = R["q08_denial_reasons"]
prev = {r["preventable"]: r for r in R["q09_preventable_share"]}


def money(v):
    return f"${v:,.0f}"


def pct(v, d=1):
    return f"{v * 100:.{d}f}%"


LEAK_LABEL = {
    "Write-off: Bad debt - patient balance": "patient balances written off to bad debt",
    "Write-off: Denial - not worked (aged)": "denials written off without ever being worked",
    "Write-off: Denial - appeal upheld": "denials lost on appeal",
    "Write-off: Timely filing": "timely-filing write-offs",
    "Write-off: Small balance": "small-balance write-offs",
    "Still open: insurance A/R": "insurance balances still unpaid",
    "Still open: patient A/R": "patient balances still unpaid",
}
uncollected = ncr["expected_net_revenue"] - ncr["payments"]
leaks = sorted([r for r in R["q03_ncr_leakage_bridge"] if not r["component"].startswith("Collected")],
               key=lambda r: -r["amount"])
insights = [
    f"Net collection rate is {pct(ncr['net_collection_rate'])} on claims at least 120 days old, against a common "
    f"benchmark of 95% or better: {money(uncollected)} of expected revenue was not collected. The largest leaks are "
    f"{LEAK_LABEL[leaks[0]['component']]} ({money(leaks[0]['amount'])}), "
    f"{LEAK_LABEL[leaks[1]['component']]} ({money(leaks[1]['amount'])}) and "
    f"{LEAK_LABEL[leaks[2]['component']]} ({money(leaks[2]['amount'])}).",
    f"Aetna denies {pct(aetna['denial_rate'])} of claims versus {pct(oth_den / oth_adj)} for all other payers; "
    f"{pct(aetna['prior_auth_share_of_denials'], 0)} of Aetna denials are prior-authorization (CO-197). On services that "
    f"require prior auth, Aetna's CO-197 rate went from {pct(pa_before)} (Jan-Jun 2025) to {pct(pa_after)} from July 2025 on.",
    f"Orthopedics has a front-end (registration / eligibility: CO-16, CO-22, CO-27) denial rate of "
    f"{pct(ortho['front_end_denial_rate'])}, versus {pct(fe_oth_rate)} in the other departments, and accounts for "
    f"{pct(ortho['share_of_all_front_end'], 0)} of all front-end denials.",
    f"Only {pct(apl['worked_rate'], 0)} of denials were ever worked, yet {pct(apl['overturn_rate'], 0)} of decided "
    f"appeals and corrected claims were overturned ({money(apl['recovered_amount'])} recovered). "
    f"{money(apl['denied_amount_never_worked'])} in denials ({apl['denials_never_worked']:,} claims) was never appealed.",
    f"Days in A/R are {dar['days_in_ar']:.0f} (common target: under 40-50). {money(aging_total['ar_over_90'])} "
    f"({pct(aging_total['share_over_90'], 0)}) of A/R is over 90 days old, led by {top90[0]['responsible_party'].lower()} balances "
    f"({money(top90[0]['ar_over_90'])}), {top90[1]['responsible_party']} ({money(top90[1]['ar_over_90'])}) and "
    f"{top90[2]['responsible_party']} ({money(top90[2]['ar_over_90'])}). Timely-filing write-offs total {money(tf_total)}.",
]

# ---------------------------------------------------------------- consistency check: cube vs SQL
cc = R["cube_claims"]
s = lambda k: sum(r[k] for r in cc)
checks = {
    "net_collection_rate": (s("m_paid") / s("m_expected"), ncr["net_collection_rate"]),
    "denial_rate": (s("den") / s("adj"), fpr["denial_rate"]),
    "clean_claim_rate": (s("fp") / s("adj"), fpr["clean_claim_rate"]),
    "days_in_ar": ((sum(s(f"ia{i}") + s(f"pa{i}") for i in range(1, 6))) / (s("exp90") / 90), dar["days_in_ar"]),
    "total_ar": (sum(s(f"ia{i}") + s(f"pa{i}") for i in range(1, 6)), dar["total_ar"]),
    "recovered": (s("recovered"), apl["recovered_amount"]),
}
for k, (a, b) in checks.items():
    tol = 0.6 if k in ("total_ar", "recovered") else (0.051 if k == "days_in_ar" else 0.00006)
    if abs(a - b) > tol:
        raise SystemExit(f"Cube/SQL mismatch on {k}: cube={a} sql={b}")
print("cube vs SQL consistency: OK")

# ---------------------------------------------------------------- data.js
payer_type = {r[0]: r[1] for r in con.execute("SELECT payer_name, payer_type FROM payers ORDER BY payer_id")}
carc = {r[0]: {"desc": r[1], "cat": r[2], "prev": r[3]} for r in
        con.execute("SELECT carc_code, carc_description, denial_category, preventable FROM carc_codes")}
data = {
    "asOf": "2026-11-30",
    "generated_by": "scripts/03_run_analysis.py",
    "payers": list(payer_type.keys()),
    "payerType": payer_type,
    "departments": [r[0] for r in con.execute("SELECT DISTINCT department FROM claims ORDER BY 1")],
    "quarters": sorted({r["q"] for r in cc}),
    "months": sorted({r["m"] for r in R["cube_month"]}),
    "carc": carc,
    "benchmarks": {"ncr": 0.95, "denial": 0.05, "denialHigh": 0.10, "clean": 0.90, "dar": 45, "pay": 30},
    "cube": cc,
    "month": R["cube_month"],
    "reasons": R["cube_reasons"],
    "insights": insights,
    "recs": imp,
}
(DOCS / "data.js").write_text("// Generated by scripts/03_run_analysis.py from sql/04_dashboard_extracts.sql — do not edit.\n"
                              "window.DATA = " + json.dumps(data, separators=(",", ":")) + ";\n")
(BUILD / "insights.json").write_text(json.dumps(insights, indent=2))
print(f"docs/data.js: {(DOCS / 'data.js').stat().st_size / 1024:.0f} KB")
for i, t in enumerate(insights, 1):
    print(f"{i}. {t}")
