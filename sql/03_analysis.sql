-- =============================================================================
-- 03_analysis.sql  —  Lakeside Medical Partners (fictional): revenue cycle analysis
-- As-of date 2026-11-30. Dates of service 2025-01-01 .. 2026-11-30. SQLite dialect.
--
-- Each block below answers one business question. scripts/03_run_analysis.py splits this
-- file on the "-- @name:" markers and writes each result to sql/results/<name>.csv.
--
-- Reference lines used in the dashboard/report are common industry rules of thumb, not
-- quotes from a specific source: net collection rate >= 95%, denial rate <= 5-10%,
-- clean-claim (first-pass) rate >= 90%, days in A/R under 40-50.
-- =============================================================================


-- Q01. How much did we bill, what did we expect to collect, and what have we collected?
-- @name: q01_volume_totals
SELECT COUNT(*)                                        AS claims,
       COUNT(DISTINCT patient_id)                      AS patients,
       ROUND(SUM(billed_amount), 2)                    AS billed_charges,
       ROUND(SUM(billed_amount - expected_amount), 2)  AS contractual_allowance,
       ROUND(SUM(expected_amount), 2)                  AS expected_net_revenue,
       ROUND(SUM(insurance_paid), 2)                   AS insurance_payments,
       ROUND(SUM(patient_paid), 2)                     AS patient_payments,
       ROUND(SUM(total_paid), 2)                       AS total_payments,
       ROUND(SUM(writeoff_total), 2)                   AS total_writeoffs,
       ROUND(SUM(insurance_balance + patient_balance), 2) AS outstanding_ar
FROM v_claim_fact;


-- Q02. What are the gross and net collection rates?
-- NCR uses the "mature" cohort (DOS at least 120 days before the as-of date) so recent claims
-- that simply have not paid yet do not depress the rate.
-- @name: q02_collection_rates
SELECT 'Mature cohort (DOS through 2026-08-02)'                 AS cohort,
       COUNT(*)                                                 AS claims,
       ROUND(SUM(billed_amount), 2)                             AS billed_charges,
       ROUND(SUM(expected_amount), 2)                           AS expected_net_revenue,
       ROUND(SUM(total_paid), 2)                                AS payments,
       ROUND(SUM(total_paid) / SUM(billed_amount), 4)           AS gross_collection_rate,
       ROUND(SUM(total_paid) / SUM(expected_amount), 4)         AS net_collection_rate,
       0.95                                                     AS ncr_benchmark
FROM v_claim_fact WHERE is_mature = 1
UNION ALL
SELECT 'Mature cohort, ' || strftime('%Y', service_date), COUNT(*), ROUND(SUM(billed_amount), 2),
       ROUND(SUM(expected_amount), 2), ROUND(SUM(total_paid), 2),
       ROUND(SUM(total_paid) / SUM(billed_amount), 4), ROUND(SUM(total_paid) / SUM(expected_amount), 4), 0.95
FROM v_claim_fact WHERE is_mature = 1 GROUP BY strftime('%Y', service_date)
UNION ALL
SELECT 'All claims (includes claims not yet due)', COUNT(*), ROUND(SUM(billed_amount), 2),
       ROUND(SUM(expected_amount), 2), ROUND(SUM(total_paid), 2),
       ROUND(SUM(total_paid) / SUM(billed_amount), 4), ROUND(SUM(total_paid) / SUM(expected_amount), 4), 0.95
FROM v_claim_fact;


-- Q03. Where does the uncollected 'expected' revenue go? (NCR leakage bridge, mature cohort)
-- expected = collected + write-offs by reason + balances still open
-- @name: q03_ncr_leakage_bridge
WITH m AS (SELECT * FROM v_claim_fact WHERE is_mature = 1),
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
       ROUND(amount, 2)                                              AS amount,
       ROUND(amount / (SELECT SUM(expected_amount) FROM m), 4)       AS share_of_expected
FROM parts
ORDER BY sort, amount DESC;


-- Q04. What share of claims are paid on the first pass, and what is the overall denial rate?
-- @name: q04_first_pass_and_denial_rate
SELECT SUM(is_adjudicated)                                              AS adjudicated_claims,
       SUM(is_denied)                                                   AS denied_claims,
       ROUND(1.0 * SUM(is_denied) / SUM(is_adjudicated), 4)             AS denial_rate,
       SUM(is_first_pass)                                               AS first_pass_claims,
       ROUND(1.0 * SUM(is_first_pass) / SUM(is_adjudicated), 4)         AS clean_claim_rate,
       SUM(CASE WHEN is_adjudicated = 1 AND submission_count > 1 THEN 1 ELSE 0 END) AS resubmitted_claims,
       0.90                                                             AS clean_claim_benchmark,
       0.05                                                             AS denial_rate_target
FROM v_claim_fact
WHERE payer_type <> 'Self-pay';


-- Q05. Which payers deny the most, and how much revenue is at stake?
-- @name: q05_denial_rate_by_payer
SELECT payer_name,
       payer_type,
       SUM(is_adjudicated)                                          AS adjudicated_claims,
       SUM(is_denied)                                               AS denied_claims,
       ROUND(1.0 * SUM(is_denied) / SUM(is_adjudicated), 4)         AS denial_rate,
       ROUND(SUM(denied_amount), 2)                                 AS denied_amount,
       SUM(CASE WHEN denial_code = 'CO-197' THEN 1 ELSE 0 END)      AS prior_auth_denials,
       ROUND(1.0 * SUM(CASE WHEN denial_code = 'CO-197' THEN 1 ELSE 0 END)
             / NULLIF(SUM(is_denied), 0), 4)                        AS prior_auth_share_of_denials,
       RANK() OVER (ORDER BY 1.0 * SUM(is_denied) / SUM(is_adjudicated) DESC) AS denial_rank
FROM v_claim_fact
WHERE payer_type <> 'Self-pay'
GROUP BY payer_name, payer_type
ORDER BY denial_rate DESC;


-- Q06. Which service categories are denied most often?
-- @name: q06_denial_rate_by_cpt_category
SELECT cpt_category,
       SUM(is_adjudicated)                                      AS adjudicated_claims,
       SUM(is_denied)                                           AS denied_claims,
       ROUND(1.0 * SUM(is_denied) / SUM(is_adjudicated), 4)     AS denial_rate,
       ROUND(SUM(denied_amount), 2)                             AS denied_amount,
       ROUND(AVG(CASE WHEN is_denied = 1 THEN denied_amount END), 2) AS avg_denied_amount
FROM v_claim_fact
WHERE payer_type <> 'Self-pay'
GROUP BY cpt_category
ORDER BY denial_rate DESC;


-- Q07. Which departments are denied most often, and how much is front-end (registration/eligibility)?
-- Front-end codes: CO-16 missing/invalid information, CO-22 coordination of benefits, CO-27 coverage terminated.
-- @name: q07_denial_rate_by_department
SELECT department,
       SUM(is_adjudicated)                                                 AS adjudicated_claims,
       SUM(is_denied)                                                      AS denied_claims,
       ROUND(1.0 * SUM(is_denied) / SUM(is_adjudicated), 4)                AS denial_rate,
       SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN 1 ELSE 0 END) AS front_end_denials,
       ROUND(1.0 * SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN 1 ELSE 0 END)
             / SUM(is_adjudicated), 4)                                     AS front_end_denial_rate,
       ROUND(SUM(denied_amount), 2)                                        AS denied_amount
FROM v_claim_fact
WHERE payer_type <> 'Self-pay'
GROUP BY department
ORDER BY denial_rate DESC;


-- Q08. What are the top denial reasons, how many dollars are at stake, and how much was recovered?
-- @name: q08_denial_reasons
SELECT d.carc_code,
       k.carc_description,
       k.denial_category,
       k.preventable,
       COUNT(*)                                                         AS denials,
       ROUND(SUM(d.denied_amount), 2)                                   AS denied_amount,
       ROUND(SUM(d.denied_amount) / (SELECT SUM(denied_amount) FROM denials), 4) AS share_of_denied_amount,
       SUM(f.appealed)                                                  AS worked,
       ROUND(1.0 * SUM(f.appealed) / COUNT(*), 4)                       AS worked_rate,
       SUM(f.overturned)                                                AS overturned,
       ROUND(SUM(f.recovered_amount), 2)                                AS recovered_amount,
       ROUND(SUM(CASE WHEN f.appealed = 0 THEN d.denied_amount ELSE 0 END), 2) AS never_worked_amount
FROM denials d
JOIN carc_codes k   ON k.carc_code = d.carc_code
JOIN v_claim_fact f ON f.claim_id = d.claim_id
GROUP BY d.carc_code, k.carc_description, k.denial_category, k.preventable
ORDER BY denied_amount DESC;


-- Q09. What share of denied dollars was preventable?
-- @name: q09_preventable_share
SELECT k.preventable,
       COUNT(*)                                                                    AS denials,
       ROUND(SUM(d.denied_amount), 2)                                              AS denied_amount,
       ROUND(1.0 * COUNT(*) / (SELECT COUNT(*) FROM denials), 4)                   AS share_of_denials,
       ROUND(SUM(d.denied_amount) / (SELECT SUM(denied_amount) FROM denials), 4)   AS share_of_denied_amount
FROM denials d JOIN carc_codes k ON k.carc_code = d.carc_code
GROUP BY k.preventable
ORDER BY denied_amount DESC;


-- Q10. How long does it take to get charges out the door (charge lag), by department?
-- @name: q10_charge_lag_by_department
SELECT department,
       COUNT(*)                                                                 AS claims,
       ROUND(AVG(charge_lag_days), 1)                                           AS avg_charge_lag_days,
       ROUND(1.0 * SUM(CASE WHEN charge_lag_days <= 5 THEN 1 ELSE 0 END) / COUNT(*), 4)  AS share_billed_within_5_days,
       SUM(CASE WHEN charge_lag_days > 30 THEN 1 ELSE 0 END)                    AS claims_over_30_days,
       SUM(CASE WHEN timely_filing_days IS NOT NULL
                 AND charge_lag_days > timely_filing_days THEN 1 ELSE 0 END)    AS claims_past_filing_limit
FROM v_claim_fact
GROUP BY department
ORDER BY avg_charge_lag_days DESC;


-- Q11. How quickly does each payer pay (submission -> first insurance payment)?
-- @name: q11_days_to_payment_by_payer
SELECT payer_name,
       COUNT(days_to_payment)                                                    AS paid_claims,
       ROUND(AVG(days_to_payment), 1)                                            AS avg_days_submission_to_payment,
       ROUND(AVG(CASE WHEN is_first_pass = 1 THEN days_to_payment END), 1)       AS avg_days_clean_claims,
       ROUND(AVG(julianday(first_ins_payment_date) - julianday(service_date)), 1) AS avg_days_service_to_payment,
       ROUND(1.0 * SUM(CASE WHEN days_to_payment > 30 THEN 1 ELSE 0 END) / COUNT(days_to_payment), 4) AS share_paid_after_30_days
FROM v_claim_fact
WHERE payer_type <> 'Self-pay'
GROUP BY payer_name
ORDER BY avg_days_submission_to_payment DESC;


-- Q12. What is outstanding A/R and days in A/R as of 2026-11-30?
-- Days in A/R = outstanding A/R / average daily expected charges for the last 90 days of service.
-- @name: q12_days_in_ar
WITH ar AS (
    SELECT SUM(insurance_balance) AS insurance_ar, SUM(patient_balance) AS patient_ar,
           SUM(insurance_balance + patient_balance) AS total_ar
    FROM v_claim_fact
),
daily AS (
    SELECT SUM(expected_amount) / 90.0 AS avg_daily_expected
    FROM v_claim_fact
    WHERE service_date BETWEEN (SELECT last90_start FROM v_params) AND (SELECT as_of_date FROM v_params)
)
SELECT ROUND(insurance_ar, 2)                    AS insurance_ar,
       ROUND(patient_ar, 2)                      AS patient_ar,
       ROUND(total_ar, 2)                        AS total_ar,
       ROUND(avg_daily_expected, 2)              AS avg_daily_expected,
       ROUND(total_ar / avg_daily_expected, 1)   AS days_in_ar,
       45                                        AS days_in_ar_benchmark
FROM ar, daily;


-- Q13. How old is the A/R, and who owes it? (aging from date of service, as of 2026-11-30)
-- @name: q13_ar_aging_by_payer
WITH ar AS (
    SELECT payer_name AS responsible_party, ar_bucket, insurance_balance AS balance
    FROM v_claim_fact WHERE insurance_balance > 0
    UNION ALL
    SELECT 'Patient / self-pay', ar_bucket, patient_balance
    FROM v_claim_fact WHERE patient_balance > 0
),
pivot AS (
    SELECT responsible_party,
           SUM(CASE WHEN ar_bucket = '0-30'   THEN balance ELSE 0 END) AS ar_0_30,
           SUM(CASE WHEN ar_bucket = '31-60'  THEN balance ELSE 0 END) AS ar_31_60,
           SUM(CASE WHEN ar_bucket = '61-90'  THEN balance ELSE 0 END) AS ar_61_90,
           SUM(CASE WHEN ar_bucket = '91-120' THEN balance ELSE 0 END) AS ar_91_120,
           SUM(CASE WHEN ar_bucket = '120+'   THEN balance ELSE 0 END) AS ar_120_plus,
           SUM(balance)                                                AS ar_total
    FROM ar GROUP BY responsible_party
)
SELECT * FROM (
SELECT responsible_party,
       ROUND(ar_0_30, 2) AS ar_0_30, ROUND(ar_31_60, 2) AS ar_31_60, ROUND(ar_61_90, 2) AS ar_61_90,
       ROUND(ar_91_120, 2) AS ar_91_120, ROUND(ar_120_plus, 2) AS ar_120_plus, ROUND(ar_total, 2) AS ar_total,
       ROUND(ar_91_120 + ar_120_plus, 2)                              AS ar_over_90,
       ROUND((ar_91_120 + ar_120_plus) / ar_total, 4)                 AS share_over_90,
       ROUND((ar_91_120 + ar_120_plus) / (SELECT SUM(ar_91_120 + ar_120_plus) FROM pivot), 4) AS share_of_all_over_90
FROM pivot
UNION ALL
SELECT 'Total', ROUND(SUM(ar_0_30), 2), ROUND(SUM(ar_31_60), 2), ROUND(SUM(ar_61_90), 2), ROUND(SUM(ar_91_120), 2),
       ROUND(SUM(ar_120_plus), 2), ROUND(SUM(ar_total), 2), ROUND(SUM(ar_91_120 + ar_120_plus), 2),
       ROUND(SUM(ar_91_120 + ar_120_plus) / SUM(ar_total), 4), 1.0
FROM pivot
)
ORDER BY CASE WHEN responsible_party = 'Total' THEN 1 ELSE 0 END, ar_over_90 DESC;


-- Q14. Monthly net charges vs. payments posted (are collections keeping up with production?)
-- Charges are by month of service; payments are by month posted.
-- @name: q14_monthly_charges_vs_payments
WITH ch AS (
    SELECT service_month AS month, COUNT(*) AS claims,
           SUM(billed_amount) AS billed_charges, SUM(expected_amount) AS expected_net_revenue
    FROM v_claim_fact GROUP BY service_month
),
pm AS (
    SELECT strftime('%Y-%m', payment_date) AS month,
           SUM(CASE WHEN transaction_type = 'Insurance payment' THEN paid_amount ELSE 0 END) AS insurance_payments,
           SUM(CASE WHEN transaction_type = 'Patient payment'   THEN paid_amount ELSE 0 END) AS patient_payments,
           SUM(paid_amount) AS payments
    FROM payments GROUP BY strftime('%Y-%m', payment_date)
)
SELECT ch.month, ch.claims,
       ROUND(ch.billed_charges, 2)                  AS billed_charges,
       ROUND(ch.expected_net_revenue, 2)            AS expected_net_revenue,
       ROUND(COALESCE(pm.insurance_payments, 0), 2) AS insurance_payments,
       ROUND(COALESCE(pm.patient_payments, 0), 2)   AS patient_payments,
       ROUND(COALESCE(pm.payments, 0), 2)           AS payments,
       ROUND(COALESCE(pm.payments, 0) / ch.expected_net_revenue, 4) AS payments_to_net_charges,
       ROUND(AVG(COALESCE(pm.payments, 0)) OVER (ORDER BY ch.month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2)
                                                    AS payments_3mo_avg
FROM ch LEFT JOIN pm ON pm.month = ch.month
ORDER BY ch.month;


-- Q15. Is the denial rate rising? (by month of service; November 2026 excluded because most of
-- its claims have not been adjudicated yet)
-- @name: q15_denial_rate_trend
SELECT service_month                                                             AS month,
       SUM(is_adjudicated)                                                       AS adjudicated_claims,
       SUM(is_denied)                                                            AS denied_claims,
       ROUND(1.0 * SUM(is_denied) / SUM(is_adjudicated), 4)                      AS denial_rate,
       ROUND(1.0 * SUM(CASE WHEN denial_code = 'CO-197' THEN 1 ELSE 0 END) / SUM(is_adjudicated), 4) AS prior_auth_denial_rate,
       ROUND(1.0 * SUM(CASE WHEN payer_name = 'Aetna' THEN is_denied ELSE 0 END)
             / NULLIF(SUM(CASE WHEN payer_name = 'Aetna' THEN is_adjudicated ELSE 0 END), 0), 4) AS aetna_denial_rate,
       ROUND(1.0 * SUM(CASE WHEN payer_name <> 'Aetna' THEN is_denied ELSE 0 END)
             / NULLIF(SUM(CASE WHEN payer_name <> 'Aetna' THEN is_adjudicated ELSE 0 END), 0), 4) AS other_payers_denial_rate
FROM v_claim_fact
WHERE payer_type <> 'Self-pay' AND service_month < '2026-11'
GROUP BY service_month
ORDER BY service_month;


-- Q16. How many denials are worked, how often do we win, and how much do we recover?
-- @name: q16_appeals_summary
SELECT COUNT(*)                                                          AS denials,
       ROUND(SUM(denied_amount), 2)                                      AS denied_amount,
       SUM(appealed)                                                     AS worked_denials,
       ROUND(1.0 * SUM(appealed) / COUNT(*), 4)                          AS worked_rate,
       SUM(overturned + upheld)                                          AS decided,
       SUM(overturned)                                                   AS overturned,
       ROUND(1.0 * SUM(overturned) / NULLIF(SUM(overturned + upheld), 0), 4) AS overturn_rate,
       SUM(appeal_pending)                                               AS appeals_pending,
       ROUND(SUM(recovered_amount), 2)                                   AS recovered_amount,
       ROUND(SUM(CASE WHEN appealed = 0 THEN denied_amount ELSE 0 END), 2) AS denied_amount_never_worked,
       SUM(CASE WHEN appealed = 0 THEN 1 ELSE 0 END)                     AS denials_never_worked,
       ROUND(AVG(CASE WHEN appealed = 1 THEN julianday(appeal_date) - julianday(denial_date) END), 1)
                                                                         AS avg_days_denial_to_appeal
FROM v_claim_fact
WHERE is_denied = 1;


-- Q17. Appeal performance by denial reason
-- @name: q17_appeals_by_reason
SELECT denial_code,
       COUNT(*)                                                            AS denials,
       SUM(appealed)                                                       AS worked,
       ROUND(1.0 * SUM(appealed) / COUNT(*), 4)                            AS worked_rate,
       SUM(overturned)                                                     AS overturned,
       SUM(upheld)                                                         AS upheld,
       ROUND(1.0 * SUM(overturned) / NULLIF(SUM(overturned + upheld), 0), 4) AS overturn_rate,
       ROUND(SUM(recovered_amount), 2)                                     AS recovered_amount
FROM v_claim_fact
WHERE is_denied = 1
GROUP BY denial_code
ORDER BY denials DESC;


-- Q18. Denied dollars that were never appealed: written off or still sitting in A/R?
-- @name: q18_denied_never_appealed
SELECT CASE WHEN insurance_balance > 0 THEN 'Still open in A/R' ELSE 'Written off' END AS current_state,
       CASE WHEN insurance_balance > 0 AND denial_date >= DATE('2026-11-30', '-180 days')
            THEN 'Within typical 180-day appeal window'
            WHEN insurance_balance > 0 THEN 'Older than 180 days'
            ELSE 'n/a' END                                   AS appeal_window,
       COUNT(*)                                              AS denials,
       ROUND(SUM(denied_amount), 2)                          AS denied_amount,
       ROUND(SUM(insurance_balance), 2)                      AS open_balance
FROM v_claim_fact
WHERE is_denied = 1 AND appealed = 0
GROUP BY 1, 2
ORDER BY denied_amount DESC;


-- Q19. How much is lost to timely filing, and what caused it?
-- @name: q19_timely_filing_writeoffs
SELECT CASE WHEN charge_lag_days > timely_filing_days              THEN 'Original claim filed after the limit (charge lag)'
            WHEN denial_code = 'CO-29' AND submission_count > 1    THEN 'No payer response; follow-up came after the limit'
            ELSE 'Denial corrected and resubmitted after the limit' END AS root_cause,
       COUNT(*)                                                      AS claims,
       ROUND(SUM(tf_writeoff), 2)                                    AS timely_filing_writeoff,
       GROUP_CONCAT(DISTINCT payer_name)                             AS payers
FROM v_claim_fact
WHERE tf_writeoff > 0
GROUP BY 1
ORDER BY timely_filing_writeoff DESC;


-- Q19b. Timely-filing write-offs by payer and department
-- @name: q19b_timely_filing_by_payer_dept
SELECT payer_name, department, COUNT(*) AS claims, ROUND(SUM(tf_writeoff), 2) AS timely_filing_writeoff
FROM v_claim_fact
WHERE tf_writeoff > 0
GROUP BY payer_name, department
ORDER BY timely_filing_writeoff DESC;


-- Q20. Payer scorecard: one row per insurance payer with a composite rank (window functions).
-- Lower denial rate, faster payment, higher NCR and less aged A/R rank better.
-- @name: q20_payer_scorecard
WITH s AS (
    SELECT payer_name, payer_type,
           COUNT(*)                                                               AS claims,
           SUM(expected_amount)                                                   AS expected_net_revenue,
           SUM(total_paid)                                                        AS payments,
           SUM(CASE WHEN is_mature = 1 THEN total_paid END)
             / SUM(CASE WHEN is_mature = 1 THEN expected_amount END)              AS net_collection_rate,
           1.0 * SUM(is_denied) / SUM(is_adjudicated)                             AS denial_rate,
           AVG(days_to_payment)                                                   AS avg_days_to_payment,
           SUM(insurance_balance)                                                 AS insurance_ar,
           SUM(CASE WHEN age_days > 90 THEN insurance_balance ELSE 0 END)         AS insurance_ar_over_90,
           SUM(recovered_amount)                                                  AS appeal_recoveries
    FROM v_claim_fact
    WHERE payer_type <> 'Self-pay'
    GROUP BY payer_name, payer_type
),
r AS (
    SELECT s.*,
           insurance_ar_over_90 / NULLIF(insurance_ar, 0)                    AS share_ar_over_90,
           RANK() OVER (ORDER BY denial_rate ASC)                            AS denial_rank,
           RANK() OVER (ORDER BY avg_days_to_payment ASC)                    AS speed_rank,
           RANK() OVER (ORDER BY net_collection_rate DESC)                   AS ncr_rank,
           RANK() OVER (ORDER BY insurance_ar_over_90 / NULLIF(insurance_ar, 0) ASC) AS aged_ar_rank
    FROM s
)
SELECT payer_name, payer_type, claims,
       ROUND(expected_net_revenue, 2)   AS expected_net_revenue,
       ROUND(payments, 2)               AS payments,
       ROUND(net_collection_rate, 4)    AS net_collection_rate,
       ROUND(denial_rate, 4)            AS denial_rate,
       ROUND(avg_days_to_payment, 1)    AS avg_days_to_payment,
       ROUND(insurance_ar, 2)           AS insurance_ar,
       ROUND(insurance_ar_over_90, 2)   AS insurance_ar_over_90,
       ROUND(share_ar_over_90, 4)       AS share_ar_over_90,
       ROUND(appeal_recoveries, 2)      AS appeal_recoveries,
       denial_rank, speed_rank, ncr_rank, aged_ar_rank,
       RANK() OVER (ORDER BY denial_rank + speed_rank + ncr_rank + aged_ar_rank ASC) AS overall_rank
FROM r
ORDER BY overall_rank, payer_name;


-- Q21. Aetna prior authorization: did CO-197 denials change after July 2025, and on which services?
-- @name: q21_aetna_prior_auth
SELECT CASE WHEN service_date < '2025-07-01' THEN '1: Jan-Jun 2025' ELSE '2: Jul 2025 onward' END AS period,
       CASE WHEN k.prior_auth_list = 'Y' THEN 'Services on prior-auth list'
            WHEN f.department IN ('Cardiology','Orthopedics','Gastroenterology')
                 AND f.cpt_category = 'E/M office visit' THEN 'Specialist office visits (referral)'
            ELSE 'All other services' END                                         AS service_group,
       SUM(f.is_adjudicated)                                                      AS adjudicated_claims,
       SUM(CASE WHEN f.denial_code = 'CO-197' THEN 1 ELSE 0 END)                  AS prior_auth_denials,
       ROUND(1.0 * SUM(CASE WHEN f.denial_code = 'CO-197' THEN 1 ELSE 0 END) / SUM(f.is_adjudicated), 4) AS prior_auth_denial_rate,
       ROUND(SUM(CASE WHEN f.denial_code = 'CO-197' THEN f.denied_amount ELSE 0 END), 2) AS prior_auth_denied_amount
FROM v_claim_fact f JOIN cpt_codes k ON k.cpt_code = f.cpt_code
WHERE f.payer_name = 'Aetna' AND f.is_adjudicated = 1
GROUP BY 1, 2
ORDER BY 1, prior_auth_denied_amount DESC;


-- Q22. Front-end (registration / eligibility) denials by department
-- @name: q22_front_end_denials
SELECT department,
       SUM(is_adjudicated)                                                                  AS adjudicated_claims,
       SUM(CASE WHEN denial_code = 'CO-16' THEN 1 ELSE 0 END)                               AS co16_missing_info,
       SUM(CASE WHEN denial_code = 'CO-22' THEN 1 ELSE 0 END)                               AS co22_cob,
       SUM(CASE WHEN denial_code = 'CO-27' THEN 1 ELSE 0 END)                               AS co27_coverage_terminated,
       SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN 1 ELSE 0 END)            AS front_end_denials,
       ROUND(1.0 * SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN 1 ELSE 0 END)
             / SUM(is_adjudicated), 4)                                                      AS front_end_denial_rate,
       ROUND(SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN denied_amount ELSE 0 END), 2) AS front_end_denied_amount,
       ROUND(1.0 * SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN 1 ELSE 0 END)
             / (SELECT COUNT(*) FROM denials WHERE carc_code IN ('CO-16','CO-22','CO-27')), 4) AS share_of_all_front_end
FROM v_claim_fact
WHERE payer_type <> 'Self-pay'
GROUP BY department
ORDER BY front_end_denial_rate DESC;


-- Q23. Aged insurance A/R (> 90 days from DOS) by payer and what has to happen next
-- Filing deadline = DOS + payer timely-filing limit. Appeal window assumed 180 days from denial.
-- @name: q23_aged_ar_worklist_summary
WITH aged AS (
    SELECT f.*,
           CASE
             WHEN claim_status = 'Pending' AND DATE(service_date, '+' || timely_filing_days || ' days') < '2026-11-30'
                  THEN '1 Pending, past filing limit (needs proof of timely filing)'
             WHEN claim_status = 'Pending' THEN '2 Pending, no payer response (resubmit before deadline)'
             WHEN claim_status = 'Appealed' THEN '5 Appeal pending with payer'
             WHEN denial_date >= DATE('2026-11-30', '-180 days') THEN '3 Denied, not worked, appeal window open'
             ELSE '4 Denied, not worked, older than 180 days'
           END AS work_status,
           julianday(DATE(service_date, '+' || timely_filing_days || ' days')) - julianday('2026-11-30') AS days_to_filing_deadline
    FROM v_claim_fact f
    WHERE insurance_balance > 0 AND age_days > 90 AND payer_type <> 'Self-pay'
)
SELECT payer_name, work_status,
       COUNT(*)                                     AS claims,
       ROUND(SUM(insurance_balance), 2)             AS insurance_balance,
       ROUND(MIN(days_to_filing_deadline), 0)       AS min_days_to_filing_deadline
FROM aged
GROUP BY payer_name, work_status
ORDER BY insurance_balance DESC;


-- Q23b. The follow-up queue itself: top 25 aged claims by dollars, with the filing deadline
-- @name: q23b_aged_ar_top25
SELECT claim_id, payer_name, department, service_date, claim_status,
       COALESCE(denial_code, '')                                                   AS denial_code,
       ROUND(insurance_balance, 2)                                                 AS insurance_balance,
       CAST(age_days AS INTEGER)                                                   AS days_since_service,
       DATE(service_date, '+' || timely_filing_days || ' days')                    AS filing_deadline,
       CAST(julianday(DATE(service_date, '+' || timely_filing_days || ' days')) - julianday('2026-11-30') AS INTEGER)
                                                                                   AS days_to_filing_deadline,
       ROW_NUMBER() OVER (ORDER BY insurance_balance DESC)                         AS queue_position
FROM v_claim_fact
WHERE insurance_balance > 0 AND age_days > 90 AND payer_type <> 'Self-pay' AND claim_status <> 'Appealed'
ORDER BY insurance_balance DESC
LIMIT 25;


-- Q24. Dollar impact of the three recommendations (inputs + arithmetic).
-- Assumptions (stated, adjustable): a prior-auth verification step prevents 80% of CO-197 denials;
-- real-time eligibility + registration QA prevents 75% of CO-16/22/27 denials; reworking a denial costs
-- about $25 of staff time (a common rule-of-thumb figure); resubmitting a pending claim inside the
-- filing window pays 90% of the time; open denials are recovered at the historical $ recovery rate of
-- decided appeals; an aged-A/R queue prevents 80% of timely-filing write-offs.
-- TTM = trailing twelve months of denial / write-off dates (2025-12-01 .. 2026-11-30).
-- @name: q24_recommendation_impact
WITH hist AS (   -- denials old enough to be resolved (> 180 days old)
    SELECT denial_code, denied_amount, recovered_amount, payer_name
    FROM v_claim_fact WHERE is_denied = 1 AND denial_date <= DATE('2026-11-30', '-180 days')
),
r1 AS (
    SELECT COUNT(*) AS n, SUM(denied_amount) AS denied,
           (SELECT SUM(recovered_amount) / SUM(denied_amount) FROM hist WHERE denial_code = 'CO-197') AS recovery_rate
    FROM v_claim_fact WHERE payer_name = 'Aetna' AND denial_code = 'CO-197' AND denial_date >= '2025-12-01'
),
r1all AS (
    SELECT COUNT(*) AS n, SUM(denied_amount) AS denied
    FROM v_claim_fact WHERE denial_code = 'CO-197' AND denial_date >= '2025-12-01'
),
r2 AS (
    SELECT COUNT(*) AS n, SUM(denied_amount) AS denied,
           SUM(CASE WHEN department = 'Orthopedics' THEN denied_amount ELSE 0 END) AS ortho_denied,
           (SELECT SUM(recovered_amount) / SUM(denied_amount) FROM hist
             WHERE denial_code IN ('CO-16','CO-22','CO-27')) AS recovery_rate
    FROM v_claim_fact WHERE denial_code IN ('CO-16','CO-22','CO-27') AND denial_date >= '2025-12-01'
),
dec AS (   -- historical $ recovery rate of decided appeals (all reasons)
    SELECT SUM(recovered_amount) / SUM(denied_amount) AS rate FROM v_claim_fact WHERE overturned + upheld > 0
),
r3 AS (
    SELECT
      SUM(CASE WHEN claim_status = 'Pending' AND DATE(service_date, '+' || timely_filing_days || ' days') >= '2026-11-30'
               THEN insurance_balance ELSE 0 END)                                               AS pending_in_window,
      SUM(CASE WHEN claim_status IN ('Denied','Partially paid') AND appealed = 0
                AND denial_date >= DATE('2026-11-30', '-180 days') THEN insurance_balance ELSE 0 END) AS denied_in_window,
      SUM(insurance_balance)                                                                    AS aged_total,
      COUNT(*)                                                                                  AS aged_claims
    FROM v_claim_fact WHERE insurance_balance > 0 AND age_days > 90 AND payer_type <> 'Self-pay'
),
tf AS (
    SELECT SUM(writeoff_amount) AS ttm FROM payments
    WHERE writeoff_reason = 'Timely filing' AND payment_date >= '2025-12-01'
)
SELECT 'r1_aetna_co197_denials_ttm' AS metric, r1.n AS value FROM r1
UNION ALL SELECT 'r1_aetna_co197_denied_ttm', ROUND(r1.denied, 2) FROM r1
UNION ALL SELECT 'r1_co197_hist_recovery_rate', ROUND(r1.recovery_rate, 4) FROM r1
UNION ALL SELECT 'r1_prevention_assumption', 0.80
UNION ALL SELECT 'r1_annual_impact', ROUND(r1.denied * 0.80 * (1 - r1.recovery_rate), 2) FROM r1
UNION ALL SELECT 'r1_rework_avoided', ROUND(r1.n * 0.80 * 25, 2) FROM r1
UNION ALL SELECT 'r1_all_payer_co197_denied_ttm', ROUND(r1all.denied, 2) FROM r1all
UNION ALL SELECT 'r1_all_payer_annual_impact', ROUND(r1all.denied * 0.80 * (1 - r1.recovery_rate), 2) FROM r1all, r1
UNION ALL SELECT 'r2_front_end_denials_ttm', r2.n FROM r2
UNION ALL SELECT 'r2_front_end_denied_ttm', ROUND(r2.denied, 2) FROM r2
UNION ALL SELECT 'r2_ortho_share_of_denied', ROUND(r2.ortho_denied / r2.denied, 4) FROM r2
UNION ALL SELECT 'r2_hist_recovery_rate', ROUND(r2.recovery_rate, 4) FROM r2
UNION ALL SELECT 'r2_prevention_assumption', 0.75
UNION ALL SELECT 'r2_revenue_impact', ROUND(r2.denied * 0.75 * (1 - r2.recovery_rate), 2) FROM r2
UNION ALL SELECT 'r2_rework_avoided', ROUND(r2.n * 0.75 * 25, 2) FROM r2
UNION ALL SELECT 'r2_annual_impact', ROUND(r2.denied * 0.75 * (1 - r2.recovery_rate) + r2.n * 0.75 * 25, 2) FROM r2
UNION ALL SELECT 'r3_aged_insurance_ar', ROUND(r3.aged_total, 2) FROM r3
UNION ALL SELECT 'r3_aged_claims', r3.aged_claims FROM r3
UNION ALL SELECT 'r3_pending_in_filing_window', ROUND(r3.pending_in_window, 2) FROM r3
UNION ALL SELECT 'r3_denied_in_appeal_window', ROUND(r3.denied_in_window, 2) FROM r3
UNION ALL SELECT 'r3_hist_appeal_recovery_rate', ROUND(dec.rate, 4) FROM dec
UNION ALL SELECT 'r3_one_time_recovery', ROUND(r3.pending_in_window * 0.90 + r3.denied_in_window * dec.rate, 2) FROM r3, dec
UNION ALL SELECT 'r3_tf_writeoffs_ttm', ROUND(tf.ttm, 2) FROM tf
UNION ALL SELECT 'r3_tf_prevented_annual', ROUND(tf.ttm * 0.80, 2) FROM tf;
