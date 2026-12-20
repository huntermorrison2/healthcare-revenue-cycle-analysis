# Healthcare Revenue Cycle & Claims Analysis

End-to-end analysis of 20,578 professional claims for a fictional multi-specialty physician group: where expected revenue leaks between the visit and the cash, and which three fixes are worth the most.

This project comes out of my background in healthcare billing: A/R follow-up, insurance follow-up and invoicing. It takes the questions a billing team works one claim at a time (why was this denied, who still owes us, is this claim about to age out) and answers them across the whole claim population with SQL, Excel and a dashboard.

[![Dashboard screenshot](images/dashboard.png)](https://huntermorrison2.github.io/healthcare-revenue-cycle-analysis/)

**Live dashboard:** https://huntermorrison2.github.io/healthcare-revenue-cycle-analysis/ (filter by payer type, department and period; every chart has a "View data table" toggle).

## Business problem

I was hired (in this scenario) as a Revenue Cycle Analyst at **Lakeside Medical Partners**, a fictional multi-specialty group with Primary Care, Cardiology, Orthopedics, Behavioral Health, Radiology and Gastroenterology. Management's question: *why isn't revenue being collected efficiently, and where should the billing office focus?* Analysis as-of date: **2026-11-30**; dates of service January 2025 to November 2026.

## Key findings

<!-- BEGIN:findings -->
- **Net collection rate is 87.0%** on claims at least 120 days old, against a common benchmark of 95% or better. $565,845 of expected (allowed) revenue on those claims has not been collected.
- **Denials are concentrated, not general.** The overall denial rate is 8.9%, but Aetna denies 14.4% of claims (all other payers 8.1%). Since July 2025, 37.3% of Aetna claims for services on its prior-authorization list have been denied CO-197, up from 4.7%.
- **Denials are under-worked.** Only 45% of denials were corrected or appealed, yet 62% of decided appeals were overturned. $268,717 in denials was never touched.
- **Three fixes are worth about $136,208 a year plus $23,150 one-time**: a prior-auth check for Aetna services, front-end eligibility and registration checks (Orthopedics first), and an aged-A/R follow-up queue sorted by dollars and filing deadline. That is about 4.8% of trailing-twelve-month net charges ($2,826,089).

Detail:

1. Net collection rate is 87.0% on claims at least 120 days old, against a common benchmark of 95% or better: $565,845 of expected revenue was not collected. The largest leaks are patient balances written off to bad debt ($153,683), insurance balances still unpaid ($132,168) and denials written off without ever being worked ($112,668).
2. Aetna denies 14.4% of claims versus 8.1% for all other payers; 36% of Aetna denials are prior-authorization (CO-197). On services that require prior auth, Aetna's CO-197 rate went from 4.7% (Jan-Jun 2025) to 37.3% from July 2025 on.
3. Orthopedics has a front-end (registration / eligibility: CO-16, CO-22, CO-27) denial rate of 9.0%, versus 3.1% in the other departments, and accounts for 36% of all front-end denials.
4. Only 45% of denials were ever worked, yet 62% of decided appeals and corrected claims were overturned ($117,963 recovered). $268,717 in denials (915 claims) was never appealed.
5. Days in A/R are 66 (common target: under 40-50). $199,550 (38%) of A/R is over 90 days old, led by patient / self-pay balances ($53,236), Aetna ($47,038) and UnitedHealthcare ($34,513). Timely-filing write-offs total $41,275.
<!-- END:findings -->

## Recommendations

<!-- BEGIN:recs -->
1. **Prior-authorization verification for Aetna (then all payers).** Add a hard stop at scheduling for services on payer prior-auth lists (advanced imaging, echo/nuclear cardiology, arthroscopy, EGD) and referral checks for Aetna specialist visits; track authorization numbers on the order. *Impact:* Trailing-12-month Aetna CO-197 denials: 88 claims, $83,471. Historically only 18.6% of CO-197 denied dollars (all payers, denials over 180 days old) were recovered on appeal. Assuming the check prevents 80%: $83,471 x 0.80 x (1 - 0.1855) = **$54,388 per year**. Extending it to every payer's CO-197 denials raises this to $76,249.
2. **Front-end eligibility and registration checks, starting in Orthopedics.** Run real-time eligibility (270/271) 48 hours before every visit, require the COB/MSP questionnaire at check-in, and add a registration QA edit in the clearinghouse for missing subscriber/ID fields. Retrain the Orthopedics front desk first. *Impact:* Trailing-12-month CO-16/CO-22/CO-27 denials: 424 claims, $108,758 (44% from Orthopedics). Historically 36.5% of these denied dollars were recovered by corrected claims. Assuming 75% are prevented: $108,758 x 0.75 x (1 - 0.3646) = $51,830 in revenue, plus 424 x 0.75 x $25 rework = $7,950 in staff time: **$59,780 per year**.
3. **Aged A/R follow-up queue prioritized by dollars and filing deadline.** Build a daily work queue of insurance balances over 90 days, sorted by balance and days left before the payer's timely-filing or appeal deadline (see sql/results/q23b_aged_ar_top25.csv). Every unworked denial gets a disposition within 30 days; claims with no payer response are re-verified at day 30 and resubmitted at day 45. *Impact:* Open insurance A/R over 90 days: $146,315 on 515 claims. Still actionable today: $6,082 of no-response claims inside the filing window (x 0.90 expected payment) and $38,827 of unworked denials inside the appeal window (x 45.5% historical recovery) = **$23,150 one-time**. Going forward, trailing-12-month timely-filing write-offs of $27,550 x 0.80 prevented = **$22,040 per year**.

Combined: about **$136,208 per year** plus **$23,150 one-time**, roughly 4.8% of trailing-twelve-month net charges. Assumptions are stated in [the report](report/findings_and_recommendations.md) and in `sql/03_analysis.sql` (Q24).
<!-- END:recs -->

Full write-up with the arithmetic, owners and KPIs: [report/findings_and_recommendations.md](report/findings_and_recommendations.md) ([PDF](report/findings_and_recommendations.pdf)).

## Dataset

- **Synthetic data.** Every row was generated by [`scripts/01_generate_data.py`](scripts/01_generate_data.py) (seeded, `random.seed(42)`). No real patients, providers, employers or payer contracts are used; payer names (Medicare, Aetna, BCBS, ...) are labels only. The generator's comments document every modeling assumption, including the patterns planted for the analysis to find.
- **Tables:** `claims` (one row per claim: payer, department, provider, CPT, place of service, billed and expected amounts, status), `payments` (ledger of insurance remits with CARC codes, patient payments and write-offs), `denials` (work queue), `appeals` (corrected claims and formal appeals with outcomes), plus payer, provider, CPT and CARC reference tables.
- **Size:** about 20,600 claims, 34,000 transactions, 1,700 denials and 760 appeals.
- **Deliberately messy raw exports** in `data/raw/`: duplicate and near-duplicate rows, payer aliases (`UHC`, `United Healthcare`, ` bcbs `), mixed date formats, currency text, sign errors, placeholder birth dates, payments keyed a year early, orphan transactions, non-standard CARC codes. Every fix and row count: [data/cleaning_log.md](data/cleaning_log.md).
- **Data dictionary and metric definitions:** [data/data_dictionary.md](data/data_dictionary.md).

## Tools

**I'm proficient in every tool used in this project** - Python, SQL, Excel, HTML/JavaScript and Power BI - and can walk through any step of it, from the data-cleaning rules to each SQL query, Excel formula and dashboard calculation.

| Tool | How it was used |
|---|---|
| Python 3 (standard library) | Seeded data generation, cleaning with a logged rule set, orchestration of SQL and report builds |
| SQL (SQLite) | Star schema, a claim-level fact view, 23 data-quality checks and 24 business questions using CTEs, CASE, joins and window functions (`RANK`, `ROW_NUMBER`, moving averages) |
| Excel (openpyxl) | Analyst workbook: formatted Excel table of all claims plus payer, denial, A/R-aging and monthly summary sheets built with live `SUMIFS` / `COUNTIFS` / `AVERAGEIFS` formulas and conditional formatting |
| HTML / JavaScript | Self-contained dashboard (no external libraries or requests) published with GitHub Pages; filters recompute every chart in the browser |
| Headless Chrome | Dashboard screenshot and the PDF report |
| Power BI (guide) | [powerbi/README.md](powerbi/README.md): star schema, Power Query steps and the DAX measures to rebuild the dashboard |

## Process

1. **Generate** synthetic exports: [`scripts/01_generate_data.py`](scripts/01_generate_data.py) -> `data/raw/`
2. **Clean** and log every rule: [`scripts/02_clean_data.py`](scripts/02_clean_data.py) -> `data/clean/`, [`data/cleaning_log.md`](data/cleaning_log.md)
3. **Model and query in SQL**: [`scripts/03_run_analysis.py`](scripts/03_run_analysis.py) loads SQLite and runs [`sql/01_schema.sql`](sql/01_schema.sql), [`sql/02_data_quality_checks.sql`](sql/02_data_quality_checks.sql), [`sql/03_analysis.sql`](sql/03_analysis.sql) and [`sql/04_dashboard_extracts.sql`](sql/04_dashboard_extracts.sql); results land in [`sql/results/`](sql/results/) and `docs/data.js`. The script stops if any data-quality check fails and verifies the dashboard's unfiltered KPIs equal the SQL results.
4. **Excel workbook**: [`scripts/04_build_excel.py`](scripts/04_build_excel.py) -> [`excel/healthcare_revenue_cycle_workbook.xlsx`](excel/healthcare_revenue_cycle_workbook.xlsx)
5. **Dashboard**: [`docs/index.html`](docs/index.html) (screenshot in `images/dashboard.png`)
6. **Report**: [`scripts/05_build_report.py`](scripts/05_build_report.py) fills the report from the SQL results and refreshes the findings in this README.

The SQL is written in the SQLite dialect and ports to PostgreSQL or SQL Server with minor changes to date functions (`julianday`, `strftime`, `DATE(x, '+n days')`).

## SQL in action

Screenshots of four of the analysis queries with the result each one returns (code from [`sql/03_analysis.sql`](sql/03_analysis.sql), output from [`sql/results/`](sql/results/)).

**Q05 - Which payers deny the most, and how much revenue is at stake?**

![Q05 SQL query and result](images/sql_q05_denial_rate_by_payer.png)

**Q13 - How old is the A/R, and who owes it? (aging from date of service, as of 2026-11-30)**

![Q13 SQL query and result](images/sql_q13_ar_aging_by_payer.png)

**Q20 - Payer scorecard: one row per insurance payer with a composite rank**

![Q20 SQL query and result](images/sql_q20_payer_scorecard.png)

**Q21 - Aetna prior authorization: did CO-197 denials change after July 2025, and on which services?**

![Q21 SQL query and result](images/sql_q21_aetna_prior_auth.png)

## Sample SQL

Where does the uncollected expected revenue go? (net-collection-rate leakage bridge, `sql/03_analysis.sql` Q03)

```sql
WITH m AS (SELECT * FROM v_claim_fact WHERE is_mature = 1),   -- DOS at least 120 days old
parts AS (
    SELECT 1 AS sort, 'Collected (insurance + patient)' AS component, SUM(total_paid) AS amount FROM m
    UNION ALL
    SELECT 2, 'Write-off: ' || p.writeoff_reason, SUM(p.writeoff_amount)
    FROM payments p JOIN m ON m.claim_id = p.claim_id
    WHERE p.transaction_type = 'Write-off'
    GROUP BY p.writeoff_reason
    UNION ALL
    SELECT 3, 'Still open: insurance A/R', SUM(insurance_balance) FROM m
    UNION ALL
    SELECT 4, 'Still open: patient A/R', SUM(patient_balance) FROM m
)
SELECT component,
       ROUND(amount, 2)                                         AS amount,
       ROUND(amount / (SELECT SUM(expected_amount) FROM m), 4)  AS share_of_expected
FROM parts
ORDER BY sort, amount DESC;
```

Payer scorecard with a composite rank built from four window-function ranks (Q20, abridged):

```sql
WITH s AS (
    SELECT payer_name,
           SUM(CASE WHEN is_mature = 1 THEN total_paid END)
             / SUM(CASE WHEN is_mature = 1 THEN expected_amount END)       AS net_collection_rate,
           1.0 * SUM(is_denied) / SUM(is_adjudicated)                      AS denial_rate,
           AVG(days_to_payment)                                            AS avg_days_to_payment,
           SUM(CASE WHEN age_days > 90 THEN insurance_balance ELSE 0 END)
             / NULLIF(SUM(insurance_balance), 0)                           AS share_ar_over_90
    FROM v_claim_fact
    WHERE payer_type <> 'Self-pay'
    GROUP BY payer_name
),
r AS (
    SELECT s.*,
           RANK() OVER (ORDER BY denial_rate)              AS denial_rank,
           RANK() OVER (ORDER BY avg_days_to_payment)      AS speed_rank,
           RANK() OVER (ORDER BY net_collection_rate DESC) AS ncr_rank,
           RANK() OVER (ORDER BY share_ar_over_90)         AS aged_ar_rank
    FROM s
)
SELECT r.*, RANK() OVER (ORDER BY denial_rank + speed_rank + ncr_rank + aged_ar_rank) AS overall_rank
FROM r
ORDER BY overall_rank;
```

## Repository structure

```
healthcare-revenue-cycle-analysis/
  README.md
  build_all.sh                      rebuilds everything from scratch
  data/
    raw/                            synthetic "as exported" CSVs (messy on purpose)
    clean/                          cleaned CSVs
    cleaning_log.md                 every cleaning rule + rows affected
    data_dictionary.md              columns, types, metric definitions
  scripts/
    01_generate_data.py  02_clean_data.py  03_run_analysis.py  04_build_excel.py  05_build_report.py
  sql/
    01_schema.sql                   tables + v_claim_fact view
    02_data_quality_checks.sql
    03_analysis.sql                 24 numbered business questions
    04_dashboard_extracts.sql       additive cubes for the dashboard filters
    results/                        one CSV per query
  excel/healthcare_revenue_cycle_workbook.xlsx
  docs/                             GitHub Pages dashboard (index.html, viz.js, viz.css, data.js)
  images/dashboard.png
  report/findings_and_recommendations.md / .html / .pdf
  powerbi/README.md                 Power BI rebuild guide with DAX
```

## How to reproduce

Requirements: Python 3.9+, `openpyxl`, and Google Chrome (for the screenshot and PDF). From the repository root:

```bash
./build_all.sh
```

The script deletes all generated outputs, then regenerates the data, cleans it, runs the SQL, builds the workbook, takes the dashboard screenshot and writes the report. Open `docs/index.html` in a browser to use the dashboard locally.

## Power BI note

The dashboard is HTML/JavaScript so it runs for free on GitHub Pages with no sign-in. [powerbi/README.md](powerbi/README.md) explains how to rebuild the same report in Power BI Desktop: the star schema, the Power Query cleaning steps and the DAX measure for every KPI. The `.pbix` file is not included because the project was built on macOS.

---

All data in this repository is synthetic and was generated for this portfolio project. Benchmarks quoted (net collection rate 95% or better, denial rate 5-10% or lower, clean-claim rate 90% or better, days in A/R under 40-50) are common industry rules of thumb, not figures from a specific source.
