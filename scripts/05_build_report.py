#!/usr/bin/env python3
"""
05_build_report.py
Fills the findings-and-recommendations template with numbers computed by the SQL analysis
(sql/results/*.csv) and writes:
  report/findings_and_recommendations.md
  report/findings_and_recommendations.html   (simple styling + two inline SVG charts)
  report/findings_and_recommendations.pdf    (printed with headless Chrome)
It also refreshes the "Key findings" and "Recommendations" blocks in README.md (between the
BEGIN/END markers) so the README always matches the report.
"""
import csv
import html
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "sql" / "results"
OUT = ROOT / "report"
OUT.mkdir(exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def load(name):
    with open(RES / f"{name}.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v) if v not in ("", None) and re.fullmatch(r"-?\d+(\.\d+)?(e-?\d+)?", v) else v
            except ValueError:
                pass
    return rows


def money(v):
    return f"${v:,.0f}"


def pct(v, d=1):
    return f"{v * 100:.{d}f}%"


tot = load("q01_volume_totals")[0]
ncr_rows = load("q02_collection_rates")
ncr = ncr_rows[0]
bridge = load("q03_ncr_leakage_bridge")
fpr = load("q04_first_pass_and_denial_rate")[0]
payer = load("q05_denial_rate_by_payer")
dept = load("q07_denial_rate_by_department")
reasons = load("q08_denial_reasons")
prev = {r["preventable"]: r for r in load("q09_preventable_share")}
lag = load("q10_charge_lag_by_department")
dtp = load("q11_days_to_payment_by_payer")
dar = load("q12_days_in_ar")[0]
aging = load("q13_ar_aging_by_payer")
monthly = load("q14_monthly_charges_vs_payments")
apl = load("q16_appeals_summary")[0]
never = load("q18_denied_never_appealed")
tf = load("q19_timely_filing_writeoffs")
score = load("q20_payer_scorecard")
pa = load("q21_aetna_prior_auth")
fe = {r["department"]: r for r in load("q22_front_end_denials")}
imp = {r["metric"]: r["value"] for r in load("q24_recommendation_impact")}
insights = json.loads((ROOT / "build" / "insights.json").read_text())

aetna = next(r for r in payer if r["payer_name"] == "Aetna")
oth = [r for r in payer if r["payer_name"] != "Aetna"]
oth_rate = sum(r["denied_claims"] for r in oth) / sum(r["adjudicated_claims"] for r in oth)
medicare = next(r for r in payer if r["payer_name"] == "Medicare")
pa_b = next(r for r in pa if r["period"].startswith("1") and r["service_group"] == "Services on prior-auth list")
pa_a = next(r for r in pa if r["period"].startswith("2") and r["service_group"] == "Services on prior-auth list")
ortho = fe["Orthopedics"]
fe_oth = [r for k, r in fe.items() if k != "Orthopedics"]
fe_oth_rate = sum(r["front_end_denials"] for r in fe_oth) / sum(r["adjudicated_claims"] for r in fe_oth)
ag_total = next(r for r in aging if r["responsible_party"] == "Total")
ag = [r for r in aging if r["responsible_party"] != "Total"]
uncollected = ncr["expected_net_revenue"] - ncr["payments"]
tf_total = sum(r["timely_filing_writeoff"] for r in tf)
top_reason = reasons[0]
open_never = sum(r["open_balance"] for r in never)
open_never_window = sum(r["open_balance"] for r in never if r["appeal_window"].startswith("Within"))
ttm_expected = sum(r["expected_net_revenue"] for r in monthly if r["month"] >= "2025-12")
slow = sorted(dtp, key=lambda r: -r["avg_days_submission_to_payment"])[:2]
bh = next(r for r in lag if r["department"] == "Behavioral Health")

r1 = imp["r1_annual_impact"]
r2 = imp["r2_annual_impact"]
r3_annual = imp["r3_tf_prevented_annual"]
r3_once = imp["r3_one_time_recovery"]
annual_total = r1 + r2 + r3_annual

LEAK = {
    "Write-off: Bad debt - patient balance": "patient balances written off to bad debt",
    "Write-off: Denial - not worked (aged)": "denials written off without being worked",
    "Write-off: Denial - appeal upheld": "denials lost on appeal",
    "Write-off: Timely filing": "timely-filing write-offs",
    "Write-off: Small balance": "small-balance write-offs",
    "Still open: insurance A/R": "insurance balances still unpaid",
    "Still open: patient A/R": "patient balances still unpaid",
}
dq = load("dq_checks")
dq_pass = sum(1 for r in dq if r["expectation"] == "must be 0" and r["failing_rows"] == 0)

# ---------------------------------------------------------------------------- text blocks (markdown)
exec_summary = [
    f"**Net collection rate is {pct(ncr['net_collection_rate'])}** on claims at least 120 days old, against a common "
    f"benchmark of 95% or better. {money(uncollected)} of expected (allowed) revenue on those claims has not been "
    f"collected.",
    f"**Denials are concentrated, not general.** The overall denial rate is {pct(fpr['denial_rate'])}, but Aetna denies "
    f"{pct(aetna['denial_rate'])} of claims (all other payers {pct(oth_rate)}). Since July 2025, {pct(pa_a['prior_auth_denial_rate'])} "
    f"of Aetna claims for services on its prior-authorization list have been denied CO-197, up from {pct(pa_b['prior_auth_denial_rate'])}.",
    f"**Denials are under-worked.** Only {pct(apl['worked_rate'], 0)} of denials were corrected or appealed, yet "
    f"{pct(apl['overturn_rate'], 0)} of decided appeals were overturned. {money(apl['denied_amount_never_worked'])} in "
    f"denials was never touched.",
    f"**Three fixes are worth about {money(annual_total)} a year plus {money(r3_once)} one-time**: a prior-auth "
    f"check for Aetna services, front-end eligibility and registration checks (Orthopedics first), and an aged-A/R "
    f"follow-up queue sorted by dollars and filing deadline. That is about {pct(annual_total / ttm_expected)} of "
    f"trailing-twelve-month net charges ({money(ttm_expected)}).",
]

findings = [
    ("Collections fall short of benchmark, and the leakage has identifiable sources",
     f"Net collection rate (payments / expected) is {pct(ncr['net_collection_rate'])} on the {int(ncr['claims']):,} "
     f"claims with dates of service through 2026-08-02 (gross collection rate {pct(ncr['gross_collection_rate'])}). "
     f"Of every expected dollar: "
     + f"{pct(bridge[0]['share_of_expected'])} was collected; "
     + "; ".join(f"{LEAK[r['component']]} {pct(r['share_of_expected'])}" for r in bridge[1:]) + ".",
     "Every point of NCR on this volume is roughly "
     f"{money(ncr['expected_net_revenue'] / 100)}. The bridge shows which work queue owns each leak: patient "
     "collections, denial management, and follow-up on unpaid insurance balances."),
    ("Aetna's denial rate is driven by prior authorization",
     f"Aetna denies {pct(aetna['denial_rate'])} of adjudicated claims ({int(aetna['denied_claims'])} claims, "
     f"{money(aetna['denied_amount'])} at stake) versus {pct(oth_rate)} for all other payers and "
     f"{pct(medicare['denial_rate'])} for traditional Medicare. CO-197 (authorization absent) is "
     f"{pct(aetna['prior_auth_share_of_denials'], 0)} of Aetna denials. On services on the prior-auth list, the Aetna "
     f"CO-197 rate rose from {pct(pa_b['prior_auth_denial_rate'])} (Jan-Jun 2025) to {pct(pa_a['prior_auth_denial_rate'])} "
     f"(Jul 2025 on), costing {money(pa_a['prior_auth_denied_amount'])} in denied revenue since July 2025.",
     f"CO-197 is the costliest denial reason overall ({money(top_reason['denied_amount'])}, "
     f"{pct(top_reason['share_of_denied_amount'], 0)} of denied dollars) and the hardest to win back: authorization "
     "generally cannot be obtained after the fact, so prevention at scheduling is the only reliable fix."),
    ("Orthopedics has a front-end registration and eligibility problem",
     f"Orthopedics' front-end denial rate (CO-16 missing/invalid information, CO-22 coordination of benefits, CO-27 "
     f"coverage terminated) is {pct(ortho['front_end_denial_rate'])} versus {pct(fe_oth_rate)} in the other five "
     f"departments. It produces {pct(ortho['share_of_all_front_end'], 0)} of all front-end denials "
     f"({int(ortho['front_end_denials'])} claims, {money(ortho['front_end_denied_amount'])}).",
     "These denials are preventable at check-in (insurance verification, COB questionnaire, demographic QA) and cost "
     "staff time to correct even when they are eventually paid."),
    ("More than half of denials are never worked",
     f"{int(apl['denials']):,} claims were denied ({money(apl['denied_amount'])}). {int(apl['worked_denials'])} "
     f"({pct(apl['worked_rate'], 0)}) were corrected or appealed; of the {int(apl['decided'])} decided, "
     f"{int(apl['overturned'])} were overturned ({pct(apl['overturn_rate'], 0)}), recovering {money(apl['recovered_amount'])}. "
     f"{int(apl['denials_never_worked'])} denials ({money(apl['denied_amount_never_worked'])}) were never worked: "
     f"{money(apl['denied_amount_never_worked'] - open_never)} has already been written off and {money(open_never)} "
     f"is still open, of which {money(open_never_window)} is still inside a typical 180-day appeal window.",
     "A 62% win rate means unworked denials are not low-value noise; the constraint is follow-up capacity and "
     "prioritization, not appeal quality."),
    ("A/R is old, and concentrated in self-pay/patient balances, Aetna and UnitedHealthcare",
     f"Days in A/R are {dar['days_in_ar']:.0f} (common target under 40-50). Outstanding A/R is "
     f"{money(ag_total['ar_total'])}, and {money(ag_total['ar_over_90'])} ({pct(ag_total['share_over_90'], 0)}) is older "
     f"than 90 days: "
     + ", ".join(f"{r['responsible_party']} {money(r['ar_over_90'])}" for r in ag[:3])
     + f" ({pct(sum(r['share_of_all_over_90'] for r in ag[:3]), 0)} of the 90+ total). The slowest payers are {slow[0]['payer_name']} and "
     f"{slow[1]['payer_name']} ({slow[0]['avg_days_submission_to_payment']:.0f} and "
     f"{slow[1]['avg_days_submission_to_payment']:.0f} days from submission to payment, versus "
     f"{next(r for r in dtp if r['payer_name'] == 'Medicare')['avg_days_submission_to_payment']:.0f} for Medicare).",
     "Aged insurance A/R collects less the older it gets, and every claim that sits unpaid is moving toward its "
     "payer's timely-filing deadline."),
    ("Timely filing is a small but entirely preventable leak",
     f"Timely-filing write-offs total {money(tf_total)}: "
     + "; ".join(f"{r['root_cause'].lower()} {money(r['timely_filing_writeoff'])} ({int(r['claims'])} claims)" for r in tf)
     + f". Behavioral Health has the longest charge lag ({bh['avg_charge_lag_days']:.1f} days on average; "
     f"{int(bh['claims_past_filing_limit'])} claims filed after the payer's limit).",
     "None of these dollars were lost to the payer's judgment; each was lost to a missed deadline that a dated work "
     "queue would have surfaced."),
]

recs = [
    ("Prior-authorization verification for Aetna (then all payers)",
     "Add a hard stop at scheduling for services on payer prior-auth lists (advanced imaging, echo/nuclear cardiology, "
     "arthroscopy, EGD) and referral checks for Aetna specialist visits; track authorization numbers on the order.",
     "Patient access / scheduling manager, with the referral coordinator.",
     f"Trailing-12-month Aetna CO-197 denials: {int(imp['r1_aetna_co197_denials_ttm'])} claims, "
     f"{money(imp['r1_aetna_co197_denied_ttm'])}. Historically only {pct(imp['r1_co197_hist_recovery_rate'])} of CO-197 "
     f"denied dollars (all payers, denials over 180 days old) were recovered on appeal. Assuming the check prevents 80%: "
     f"{money(imp['r1_aetna_co197_denied_ttm'])} x 0.80 x (1 - {imp['r1_co197_hist_recovery_rate']:.4f}) = "
     f"**{money(r1)} per year**. Extending it to every payer's CO-197 denials raises this to "
     f"{money(imp['r1_all_payer_annual_impact'])}.",
     "CO-197 denial rate on prior-auth-list services (target under 2%); % of scheduled PA-list services with an auth number on file."),
    ("Front-end eligibility and registration checks, starting in Orthopedics",
     "Run real-time eligibility (270/271) 48 hours before every visit, require the COB/MSP questionnaire at check-in, "
     "and add a registration QA edit in the clearinghouse for missing subscriber/ID fields. Retrain the Orthopedics front desk first.",
     "Front-end revenue cycle supervisor; Orthopedics practice manager.",
     f"Trailing-12-month CO-16/CO-22/CO-27 denials: {int(imp['r2_front_end_denials_ttm'])} claims, "
     f"{money(imp['r2_front_end_denied_ttm'])} ({pct(imp['r2_ortho_share_of_denied'], 0)} from Orthopedics). "
     f"Historically {pct(imp['r2_hist_recovery_rate'])} of these denied dollars were recovered by corrected claims. Assuming 75% are prevented: "
     f"{money(imp['r2_front_end_denied_ttm'])} x 0.75 x (1 - {imp['r2_hist_recovery_rate']:.4f}) = "
     f"{money(imp['r2_revenue_impact'])} in revenue, plus {int(imp['r2_front_end_denials_ttm'])} x 0.75 x $25 rework = "
     f"{money(imp['r2_rework_avoided'])} in staff time: **{money(r2)} per year**.",
     "Front-end denial rate by department (target under 2%); clean-claim rate (keep at or above 90%)."),
    ("Aged A/R follow-up queue prioritized by dollars and filing deadline",
     "Build a daily work queue of insurance balances over 90 days, sorted by balance and days left before the payer's "
     "timely-filing or appeal deadline (see sql/results/q23b_aged_ar_top25.csv). Every unworked denial gets a "
     "disposition within 30 days; claims with no payer response are re-verified at day 30 and resubmitted at day 45.",
     "Billing / A/R follow-up lead.",
     f"Open insurance A/R over 90 days: {money(imp['r3_aged_insurance_ar'])} on {int(imp['r3_aged_claims'])} claims. "
     f"Still actionable today: {money(imp['r3_pending_in_filing_window'])} of no-response claims inside the filing window "
     f"(x 0.90 expected payment) and {money(imp['r3_denied_in_appeal_window'])} of unworked denials inside the appeal "
     f"window (x {pct(imp['r3_hist_appeal_recovery_rate'])} historical recovery) = **{money(r3_once)} one-time**. "
     f"Going forward, trailing-12-month timely-filing write-offs of {money(imp['r3_tf_writeoffs_ttm'])} x 0.80 "
     f"prevented = **{money(r3_annual)} per year**.",
     "Days in A/R (target under 45); % of A/R over 90 days (target under 20%); timely-filing write-offs (target $0); % of denials worked within 30 days."),
]

limitations = [
    "All data is synthetic, generated by scripts/01_generate_data.py with planted patterns; it is not from any real "
    "practice, patient or payer contract. Payer names are used only as labels.",
    "Claims carry one primary CPT code; real claims have multiple lines with line-level adjudication.",
    "Secondary insurance and crossover claims are not modeled; patient responsibility goes straight to the patient.",
    "Impact estimates rest on stated assumptions (80% / 75% prevention, $25 rework cost, 90% payment on resubmission). "
    "They are planning estimates to be validated with a pilot, not forecasts.",
    "Benchmarks (NCR >= 95%, denial rate <= 5-10%, clean claim >= 90%, days in A/R under 40-50) are common industry "
    "rules of thumb, not figures from a specific survey.",
]

# ---------------------------------------------------------------------------- markdown
cl = {}
with open(ROOT / "data" / "clean" / "_cleaning_log.csv") as f:
    for r in csv.DictReader(f):
        cl[(r["table"], r["rule"])] = int(r["rows_affected"])
dups = sum(v for (t, rule), v in cl.items() if "duplicate" in rule.lower() and "Validation" not in rule)

md = [
    "# Revenue Cycle & Claims Analysis: Findings and Recommendations", "",
    "Lakeside Medical Partners (fictional multi-specialty physician group) · Prepared by Hunter Morrison · "
    "Data as of 2026-11-30 · Synthetic data", "",
    "## Executive summary", "",
]
md += [f"- {b}" for b in exec_summary]
md += ["", "## Business problem", "",
       "Management reports that revenue is not being collected efficiently: cash lags production, write-offs are "
       "rising and the billing team cannot say where to focus. This analysis follows every claim from date of "
       "service to cash (or write-off) to answer three questions: how much expected revenue is lost and where, which "
       "payers, services and departments drive denials and delays, and which operational fixes are worth the most.", "",
       "## Data and method", "",
       f"- **Data:** {int(tot['claims']):,} professional claims for {int(tot['patients']):,} patients (dates of service "
       f"Jan 2025 - Nov 2026), {money(tot['billed_charges'])} billed and {money(tot['expected_net_revenue'])} expected "
       f"(allowed). Supporting tables: a transaction ledger of insurance remits, patient payments and write-offs; a "
       f"denial work queue with CARC codes; and corrected claims / appeals with outcomes.",
       f"- **Cleaning:** {dups:,} duplicate rows removed across tables, payer and department aliases standardized, "
       "mixed date formats parsed, currency text and sign errors fixed, impossible ages nulled, missing expected "
       f"amounts derived from the remit where possible. Every rule and row count is in data/cleaning_log.md; {dq_pass} "
       f"post-load checks pass (sql/results/dq_checks.csv).",
       "- **Tools:** Python (stdlib) for generation and cleaning, SQLite SQL for all metrics (sql/03_analysis.sql, "
       "CTEs and window functions), Excel workbook with live formulas, and an HTML/JS dashboard.",
       "- **Definitions:** net collection rate = payments / expected on claims at least 120 days old; denial rate = "
       "adjudicated insurance claims with a denial / adjudicated insurance claims; clean-claim rate = paid on first "
       "submission with no denial; days in A/R = outstanding A/R / average daily expected charges (last 90 days); "
       "A/R is aged from date of service.", "",
       "## Findings", ""]
for i, (h, body, why) in enumerate(findings, 1):
    md += [f"### {i}. {h}", "", body, "", f"*Why it matters:* {why}", ""]
md += ["## Recommendations", ""]
for i, (h, action, owner, impact, kpi) in enumerate(recs, 1):
    md += [f"### {i}. {h}", "", f"- **Action:** {action}", f"- **Owner:** {owner}",
           f"- **Expected impact:** {impact}", f"- **KPI to track:** {kpi}", ""]
md += ["## Limitations", ""] + [f"- {l}" for l in limitations] + [""]
(OUT / "findings_and_recommendations.md").write_text("\n".join(md))


# ---------------------------------------------------------------------------- inline SVG charts
def hbar_svg(title, items, fmt, ref=None, ref_label="", width=700):
    row, label_w, val_w, top = 22, 200, 70, 26
    h = top + len(items) * row + (24 if ref else 4)
    mx = max([v for _, v in items] + ([ref] if ref else []))
    plot = width - label_w - val_w
    x = lambda v: label_w + v / mx * plot
    out = [f'<svg viewBox="0 0 {width} {h}" width="100%" role="img" aria-label="{html.escape(title)}" '
           f'style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:12px">',
           f'<text x="0" y="14" font-weight="600" font-size="13">{html.escape(title)}</text>']
    for i, (lab, v) in enumerate(items):
        y = top + i * row
        out.append(f'<text x="{label_w - 8}" y="{y + 14}" text-anchor="end" fill="#191919">{html.escape(lab)}</text>')
        out.append(f'<rect x="{label_w}" y="{y + 3}" width="{x(v) - label_w:.1f}" height="16" rx="3" fill="#257de0"/>')
        out.append(f'<text x="{x(v) + 5:.1f}" y="{y + 15}" fill="#191919">{fmt(v)}</text>')
    if ref:
        out.append(f'<line x1="{x(ref):.1f}" x2="{x(ref):.1f}" y1="{top - 2}" y2="{h - 20}" stroke="#666" '
                   f'stroke-dasharray="5 4" stroke-width="1.3"/>')
        out.append(f'<text x="{x(ref) + 4:.1f}" y="{h - 6}" fill="#666">{html.escape(ref_label)}</text>')
    out.append("</svg>")
    return "".join(out)


svg1 = hbar_svg("Denial rate by payer (dashed line: common 5% target)",
                [(r["payer_name"], r["denial_rate"]) for r in payer], lambda v: pct(v), ref=0.05, ref_label="5% target")
svg2 = hbar_svg(f"Where the uncollected {pct(1 - ncr['net_collection_rate'])} of expected revenue went (claims at least 120 days old)",
                [(r["component"].replace("Write-off: ", "WO: ").replace("Still open: ", "Open: ")
                  .replace("Collected (insurance + patient)", "Collected").replace("WO: ", "Written off: "), r["share_of_expected"])
                 for r in sorted(bridge[1:], key=lambda r: -r["share_of_expected"])],
                lambda v: pct(v), width=700)


def md_inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
    return s


body = []
for line in md:
    if line.startswith("# "):
        body.append(f"<h1>{md_inline(line[2:])}</h1>")
    elif line.startswith("## "):
        if line == "## Findings":
            body.append(f"<h2>Findings</h2><figure>{svg2}<figcaption>Share of expected revenue; the other {pct(ncr['net_collection_rate'])} "
                        f"was collected. Source: sql/results/q03_ncr_leakage_bridge.csv</figcaption></figure>")
        else:
            body.append(f"<h2>{md_inline(line[3:])}</h2>")
    elif line.startswith("### "):
        body.append(f"<h3>{md_inline(line[4:])}</h3>")
        if line.startswith("### 2."):
            pass
    elif line.startswith("- "):
        body.append(f"<li>{md_inline(line[2:])}</li>")
    elif line.strip():
        body.append(f"<p>{md_inline(line)}</p>")
        if "Aetna denies" in line and "CO-197 (authorization absent)" in line:
            body.append(f"<figure>{svg1}<figcaption>Source: sql/results/q05_denial_rate_by_payer.csv</figcaption></figure>")
html_body = []
in_list = False
for b in body:
    if b.startswith("<li>") and not in_list:
        html_body.append("<ul>")
        in_list = True
    if not b.startswith("<li>") and in_list:
        html_body.append("</ul>")
        in_list = False
    html_body.append(b)
if in_list:
    html_body.append("</ul>")

page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Revenue Cycle &amp; Claims Analysis: Findings and Recommendations</title>
<style>
 body {{ font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: #191919; max-width: 760px;
        margin: 24px auto; padding: 0 16px; line-height: 1.4; font-size: 12.5px; }}
 h1 {{ font-size: 24px; line-height: 1.25; margin-bottom: 4px; }}
 h1 + p {{ color: #666; margin-top: 0; }}
 h2 {{ font-size: 16px; border-bottom: 1px solid #e7e7e7; padding-bottom: 3px; margin: 20px 0 6px; }}
 h3 {{ font-size: 13.5px; margin: 12px 0 2px; }}
 p {{ margin: 4px 0 6px; }}
 li {{ margin: 2px 0; }}
 figure {{ margin: 10px 0; padding: 8px 10px; border: 1px solid #e7e7e7; border-radius: 8px; break-inside: avoid; }}
 figcaption {{ font-size: 11.5px; color: #666; margin-top: 4px; }}
 h3 {{ break-after: avoid; }}
 @page {{ margin: 14mm 12mm; }}
</style></head><body>
{''.join(html_body)}
<p style="color:#666;font-size:12px;margin-top:28px">Synthetic data generated for this portfolio project. Source code:
github.com/huntermorrison2/healthcare-revenue-cycle-analysis</p>
</body></html>"""
html_path = OUT / "findings_and_recommendations.html"
html_path.write_text(page)
pdf_path = OUT / "findings_and_recommendations.pdf"
subprocess.run([CHROME, "--headless=new", "--disable-gpu", f"--print-to-pdf={pdf_path}", "--no-pdf-header-footer",
                html_path.as_uri()], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# ---------------------------------------------------------------------------- README sync
readme = ROOT / "README.md"
if readme.exists():
    txt = readme.read_text()
    kf = "\n".join(f"- {t}" for t in exec_summary) + "\n\nDetail:\n\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(insights, 1))
    rc = "\n".join(
        f"{i}. **{h}.** {action} *Impact:* {impact}" for i, (h, action, owner, impact, kpi) in enumerate(recs, 1))
    rc += (f"\n\nCombined: about **{money(annual_total)} per year** plus **{money(r3_once)} one-time**, roughly "
           f"{pct(annual_total / ttm_expected)} of trailing-twelve-month net charges. Assumptions are stated in "
           f"[the report](report/findings_and_recommendations.md) and in `sql/03_analysis.sql` (Q24).")
    txt = re.sub(r"(<!-- BEGIN:findings -->\n).*?(\n<!-- END:findings -->)", lambda m: m.group(1) + kf + m.group(2), txt, flags=re.S)
    txt = re.sub(r"(<!-- BEGIN:recs -->\n).*?(\n<!-- END:recs -->)", lambda m: m.group(1) + rc + m.group(2), txt, flags=re.S)
    readme.write_text(txt)
print(f"report written: {pdf_path.stat().st_size / 1024:.0f} KB pdf; annual impact {money(annual_total)} + one-time {money(r3_once)}")
