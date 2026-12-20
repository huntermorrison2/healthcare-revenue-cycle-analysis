-- =============================================================================
-- 04_dashboard_extracts.sql — pre-aggregated, additive "cubes" for docs/data.js.
-- The dashboard filters (payer type, department, period) are applied in the browser by
-- summing these rows, so every measure here is additive (sums and counts; rates are
-- computed after filtering). With no filters applied the dashboard reproduces the
-- figures in 03_analysis.sql exactly (checked in scripts/03_run_analysis.py).
-- =============================================================================

-- @name: cube_claims
-- grain: payer x department x quarter of service
SELECT payer_name AS payer, department AS dept, service_quarter AS q,
       COUNT(*)                                                         AS claims,
       ROUND(SUM(billed_amount), 2)                                     AS billed,
       ROUND(SUM(expected_amount), 2)                                   AS expected,
       ROUND(SUM(total_paid), 2)                                        AS paid,
       ROUND(SUM(CASE WHEN is_mature = 1 THEN expected_amount ELSE 0 END), 2) AS m_expected,
       ROUND(SUM(CASE WHEN is_mature = 1 THEN total_paid ELSE 0 END), 2)      AS m_paid,
       ROUND(SUM(CASE WHEN is_mature = 1 THEN billed_amount ELSE 0 END), 2)   AS m_billed,
       SUM(is_adjudicated)                                              AS adj,
       SUM(is_denied)                                                   AS den,
       SUM(is_first_pass)                                               AS fp,
       SUM(CASE WHEN denial_code IN ('CO-16','CO-22','CO-27') THEN 1 ELSE 0 END) AS fe_den,
       ROUND(SUM(denied_amount), 2)                                     AS den_amt,
       SUM(CASE WHEN is_denied = 1 AND appealed > 0 THEN 1 ELSE 0 END)  AS worked,
       SUM(overturned + upheld)                                         AS decided,
       SUM(overturned)                                                  AS won,
       SUM(appeal_pending)                                              AS apl_pending,
       ROUND(SUM(recovered_amount), 2)                                  AS recovered,
       ROUND(SUM(CASE WHEN is_denied = 1 AND appealed = 0 THEN denied_amount ELSE 0 END), 2) AS unworked_amt,
       SUM(CASE WHEN is_denied = 1 AND appealed = 0 THEN 1 ELSE 0 END)  AS unworked,
       ROUND(SUM(tf_writeoff), 2)                                       AS tf_wo,
       ROUND(SUM(CASE WHEN ar_bucket = '0-30'   THEN insurance_balance ELSE 0 END), 2) AS ia1,
       ROUND(SUM(CASE WHEN ar_bucket = '31-60'  THEN insurance_balance ELSE 0 END), 2) AS ia2,
       ROUND(SUM(CASE WHEN ar_bucket = '61-90'  THEN insurance_balance ELSE 0 END), 2) AS ia3,
       ROUND(SUM(CASE WHEN ar_bucket = '91-120' THEN insurance_balance ELSE 0 END), 2) AS ia4,
       ROUND(SUM(CASE WHEN ar_bucket = '120+'   THEN insurance_balance ELSE 0 END), 2) AS ia5,
       ROUND(SUM(CASE WHEN ar_bucket = '0-30'   THEN patient_balance ELSE 0 END), 2)   AS pa1,
       ROUND(SUM(CASE WHEN ar_bucket = '31-60'  THEN patient_balance ELSE 0 END), 2)   AS pa2,
       ROUND(SUM(CASE WHEN ar_bucket = '61-90'  THEN patient_balance ELSE 0 END), 2)   AS pa3,
       ROUND(SUM(CASE WHEN ar_bucket = '91-120' THEN patient_balance ELSE 0 END), 2)   AS pa4,
       ROUND(SUM(CASE WHEN ar_bucket = '120+'   THEN patient_balance ELSE 0 END), 2)   AS pa5,
       ROUND(SUM(CASE WHEN service_date >= DATE('2026-11-30', '-89 days') THEN expected_amount ELSE 0 END), 2) AS exp90,
       ROUND(SUM(COALESCE(days_to_payment, 0)), 1)                      AS dtp_sum,
       COUNT(days_to_payment)                                           AS dtp_n,
       ROUND(SUM(charge_lag_days), 1)                                   AS lag_sum
FROM v_claim_fact
GROUP BY payer_name, department, service_quarter;

-- @name: cube_month
-- grain: payer x department x month. Charges and denial counts by month of service;
-- payments by month posted (so a payment can land in a later month than its charge).
WITH ch AS (
    SELECT payer_name, department, service_month AS m,
           SUM(billed_amount) AS billed, SUM(expected_amount) AS expected,
           SUM(is_adjudicated) AS adj, SUM(is_denied) AS den,
           SUM(CASE WHEN denial_code = 'CO-197' THEN 1 ELSE 0 END) AS pa_den
    FROM v_claim_fact GROUP BY 1, 2, 3
),
pm AS (
    SELECT c.payer_name, c.department, strftime('%Y-%m', p.payment_date) AS m, SUM(p.paid_amount) AS paid
    FROM payments p JOIN claims c ON c.claim_id = p.claim_id
    WHERE p.paid_amount > 0
    GROUP BY 1, 2, 3
),
keys AS (SELECT payer_name, department, m FROM ch UNION SELECT payer_name, department, m FROM pm)
SELECT k.payer_name AS payer, k.department AS dept, k.m,
       ROUND(COALESCE(ch.billed, 0), 2)   AS billed,
       ROUND(COALESCE(ch.expected, 0), 2) AS expected,
       ROUND(COALESCE(pm.paid, 0), 2)     AS paid,
       COALESCE(ch.adj, 0)    AS adj,
       COALESCE(ch.den, 0)    AS den,
       COALESCE(ch.pa_den, 0) AS pa_den
FROM keys k
LEFT JOIN ch ON ch.payer_name = k.payer_name AND ch.department = k.department AND ch.m = k.m
LEFT JOIN pm ON pm.payer_name = k.payer_name AND pm.department = k.department AND pm.m = k.m
ORDER BY k.m, k.payer_name, k.department;

-- @name: cube_reasons
-- grain: payer x department x quarter of service x denial reason
SELECT payer_name AS payer, department AS dept, service_quarter AS q, denial_code AS code,
       COUNT(*)                         AS n,
       ROUND(SUM(denied_amount), 2)     AS amt,
       SUM(CASE WHEN appealed > 0 THEN 1 ELSE 0 END) AS worked,
       SUM(overturned)                  AS won,
       ROUND(SUM(recovered_amount), 2)  AS recovered
FROM v_claim_fact
WHERE is_denied = 1
GROUP BY payer_name, department, service_quarter, denial_code;
