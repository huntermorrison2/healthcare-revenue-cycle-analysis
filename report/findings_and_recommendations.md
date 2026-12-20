# Revenue Cycle & Claims Analysis: Findings and Recommendations

Lakeside Medical Partners (fictional multi-specialty physician group) · Prepared by Hunter Morrison · Data as of 2026-11-30 · Synthetic data

## Executive summary

- **Net collection rate is 87.0%** on claims at least 120 days old, against a common benchmark of 95% or better. $565,845 of expected (allowed) revenue on those claims has not been collected.
- **Denials are concentrated, not general.** The overall denial rate is 8.9%, but Aetna denies 14.4% of claims (all other payers 8.1%). Since July 2025, 37.3% of Aetna claims for services on its prior-authorization list have been denied CO-197, up from 4.7%.
- **Denials are under-worked.** Only 45% of denials were corrected or appealed, yet 62% of decided appeals were overturned. $268,717 in denials was never touched.
- **Three fixes are worth about $136,208 a year plus $23,150 one-time**: a prior-auth check for Aetna services, front-end eligibility and registration checks (Orthopedics first), and an aged-A/R follow-up queue sorted by dollars and filing deadline. That is about 4.8% of trailing-twelve-month net charges ($2,826,089).

## Business problem

Management reports that revenue is not being collected efficiently: cash lags production, write-offs are rising and the billing team cannot say where to focus. This analysis follows every claim from date of service to cash (or write-off) to answer three questions: how much expected revenue is lost and where, which payers, services and departments drive denials and delays, and which operational fixes are worth the most.

## Data and method

- **Data:** 20,578 professional claims for 8,611 patients (dates of service Jan 2025 - Nov 2026), $11,378,303 billed and $5,327,941 expected (allowed). Supporting tables: a transaction ledger of insurance remits, patient payments and write-offs; a denial work queue with CARC codes; and corrected claims / appeals with outcomes.
- **Cleaning:** 739 duplicate rows removed across tables, payer and department aliases standardized, mixed date formats parsed, currency text and sign errors fixed, impossible ages nulled, missing expected amounts derived from the remit where possible. Every rule and row count is in data/cleaning_log.md; 21 post-load checks pass (sql/results/dq_checks.csv).
- **Tools:** Python (stdlib) for generation and cleaning, SQLite SQL for all metrics (sql/03_analysis.sql, CTEs and window functions), Excel workbook with live formulas, and an HTML/JS dashboard.
- **Definitions:** net collection rate = payments / expected on claims at least 120 days old; denial rate = adjudicated insurance claims with a denial / adjudicated insurance claims; clean-claim rate = paid on first submission with no denial; days in A/R = outstanding A/R / average daily expected charges (last 90 days); A/R is aged from date of service.

## Findings

### 1. Collections fall short of benchmark, and the leakage has identifiable sources

Net collection rate (payments / expected) is 87.0% on the 16,879 claims with dates of service through 2026-08-02 (gross collection rate 40.7%). Of every expected dollar: 87.0% was collected; patient balances written off to bad debt 3.5%; denials written off without being worked 2.6%; denials lost on appeal 2.0%; timely-filing write-offs 0.9%; small-balance write-offs 0.1%; insurance balances still unpaid 3.0%; patient balances still unpaid 0.9%.

*Why it matters:* Every point of NCR on this volume is roughly $43,645. The bridge shows which work queue owns each leak: patient collections, denial management, and follow-up on unpaid insurance balances.

### 2. Aetna's denial rate is driven by prior authorization

Aetna denies 14.4% of adjudicated claims (354 claims, $193,624 at stake) versus 8.1% for all other payers and 5.1% for traditional Medicare. CO-197 (authorization absent) is 36% of Aetna denials. On services on the prior-auth list, the Aetna CO-197 rate rose from 4.7% (Jan-Jun 2025) to 37.3% (Jul 2025 on), costing $116,393 in denied revenue since July 2025.

*Why it matters:* CO-197 is the costliest denial reason overall ($196,424, 36% of denied dollars) and the hardest to win back: authorization generally cannot be obtained after the fact, so prevention at scheduling is the only reliable fix.

### 3. Orthopedics has a front-end registration and eligibility problem

Orthopedics' front-end denial rate (CO-16 missing/invalid information, CO-22 coordination of benefits, CO-27 coverage terminated) is 9.0% versus 3.1% in the other five departments. It produces 36% of all front-end denials (275 claims, $90,027).

*Why it matters:* These denials are preventable at check-in (insurance verification, COB questionnaire, demographic QA) and cost staff time to correct even when they are eventually paid.

### 4. More than half of denials are never worked

1,673 claims were denied ($549,154). 758 (45%) were corrected or appealed; of the 719 decided, 446 were overturned (62%), recovering $117,963. 915 denials ($268,717) were never worked: $140,237 has already been written off and $128,480 is still open, of which $80,302 is still inside a typical 180-day appeal window.

*Why it matters:* A 62% win rate means unworked denials are not low-value noise; the constraint is follow-up capacity and prioritization, not appeal quality.

### 5. A/R is old, and concentrated in self-pay/patient balances, Aetna and UnitedHealthcare

Days in A/R are 66 (common target under 40-50). Outstanding A/R is $518,730, and $199,550 (38%) is older than 90 days: Patient / self-pay $53,236, Aetna $47,038, UnitedHealthcare $34,513 (68% of the 90+ total). The slowest payers are Medicaid and UnitedHealthcare (35 and 34 days from submission to payment, versus 17 for Medicare).

*Why it matters:* Aged insurance A/R collects less the older it gets, and every claim that sits unpaid is moving toward its payer's timely-filing deadline.

### 6. Timely filing is a small but entirely preventable leak

Timely-filing write-offs total $41,275: no payer response; follow-up came after the limit $16,606 (56 claims); original claim filed after the limit (charge lag) $13,811 (57 claims); denial corrected and resubmitted after the limit $10,857 (22 claims). Behavioral Health has the longest charge lag (11.5 days on average; 37 claims filed after the payer's limit).

*Why it matters:* None of these dollars were lost to the payer's judgment; each was lost to a missed deadline that a dated work queue would have surfaced.

## Recommendations

### 1. Prior-authorization verification for Aetna (then all payers)

- **Action:** Add a hard stop at scheduling for services on payer prior-auth lists (advanced imaging, echo/nuclear cardiology, arthroscopy, EGD) and referral checks for Aetna specialist visits; track authorization numbers on the order.
- **Owner:** Patient access / scheduling manager, with the referral coordinator.
- **Expected impact:** Trailing-12-month Aetna CO-197 denials: 88 claims, $83,471. Historically only 18.6% of CO-197 denied dollars (all payers, denials over 180 days old) were recovered on appeal. Assuming the check prevents 80%: $83,471 x 0.80 x (1 - 0.1855) = **$54,388 per year**. Extending it to every payer's CO-197 denials raises this to $76,249.
- **KPI to track:** CO-197 denial rate on prior-auth-list services (target under 2%); % of scheduled PA-list services with an auth number on file.

### 2. Front-end eligibility and registration checks, starting in Orthopedics

- **Action:** Run real-time eligibility (270/271) 48 hours before every visit, require the COB/MSP questionnaire at check-in, and add a registration QA edit in the clearinghouse for missing subscriber/ID fields. Retrain the Orthopedics front desk first.
- **Owner:** Front-end revenue cycle supervisor; Orthopedics practice manager.
- **Expected impact:** Trailing-12-month CO-16/CO-22/CO-27 denials: 424 claims, $108,758 (44% from Orthopedics). Historically 36.5% of these denied dollars were recovered by corrected claims. Assuming 75% are prevented: $108,758 x 0.75 x (1 - 0.3646) = $51,830 in revenue, plus 424 x 0.75 x $25 rework = $7,950 in staff time: **$59,780 per year**.
- **KPI to track:** Front-end denial rate by department (target under 2%); clean-claim rate (keep at or above 90%).

### 3. Aged A/R follow-up queue prioritized by dollars and filing deadline

- **Action:** Build a daily work queue of insurance balances over 90 days, sorted by balance and days left before the payer's timely-filing or appeal deadline (see sql/results/q23b_aged_ar_top25.csv). Every unworked denial gets a disposition within 30 days; claims with no payer response are re-verified at day 30 and resubmitted at day 45.
- **Owner:** Billing / A/R follow-up lead.
- **Expected impact:** Open insurance A/R over 90 days: $146,315 on 515 claims. Still actionable today: $6,082 of no-response claims inside the filing window (x 0.90 expected payment) and $38,827 of unworked denials inside the appeal window (x 45.5% historical recovery) = **$23,150 one-time**. Going forward, trailing-12-month timely-filing write-offs of $27,550 x 0.80 prevented = **$22,040 per year**.
- **KPI to track:** Days in A/R (target under 45); % of A/R over 90 days (target under 20%); timely-filing write-offs (target $0); % of denials worked within 30 days.

## Limitations

- All data is synthetic, generated by scripts/01_generate_data.py with planted patterns; it is not from any real practice, patient or payer contract. Payer names are used only as labels.
- Claims carry one primary CPT code; real claims have multiple lines with line-level adjudication.
- Secondary insurance and crossover claims are not modeled; patient responsibility goes straight to the patient.
- Impact estimates rest on stated assumptions (80% / 75% prevention, $25 rework cost, 90% payment on resubmission). They are planning estimates to be validated with a pilot, not forecasts.
- Benchmarks (NCR >= 95%, denial rate <= 5-10%, clean claim >= 90%, days in A/R under 40-50) are common industry rules of thumb, not figures from a specific survey.
