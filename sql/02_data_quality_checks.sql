-- =============================================================================
-- 02_data_quality_checks.sql  —  post-load validation of the clean tables.
-- Every check returns the number of failing rows; the expected value is 0 unless noted.
-- Results are written to sql/results/dq_checks.csv by scripts/03_run_analysis.py,
-- which stops the build if any "must be 0" check fails.
-- =============================================================================

-- @name: dq_checks
SELECT 'Duplicate claim_id' AS check_name, 'must be 0' AS expectation,
       (SELECT COUNT(*) FROM (SELECT claim_id FROM claims GROUP BY claim_id HAVING COUNT(*) > 1)) AS failing_rows
UNION ALL
SELECT 'Claims with unknown payer', 'must be 0',
       (SELECT COUNT(*) FROM claims c LEFT JOIN payers p ON p.payer_name = c.payer_name WHERE p.payer_id IS NULL)
UNION ALL
SELECT 'Claims with unknown provider', 'must be 0',
       (SELECT COUNT(*) FROM claims c LEFT JOIN providers p ON p.provider_id = c.provider_id WHERE p.provider_id IS NULL)
UNION ALL
SELECT 'Claims whose department differs from the provider''s department', 'must be 0',
       (SELECT COUNT(*) FROM claims c JOIN providers p ON p.provider_id = c.provider_id WHERE p.department <> c.department)
UNION ALL
SELECT 'Claims with unknown CPT code', 'must be 0',
       (SELECT COUNT(*) FROM claims c LEFT JOIN cpt_codes k ON k.cpt_code = c.cpt_code WHERE k.cpt_code IS NULL)
UNION ALL
SELECT 'Negative billed or expected amount', 'must be 0',
       (SELECT COUNT(*) FROM claims WHERE billed_amount < 0 OR expected_amount < 0)
UNION ALL
SELECT 'Expected amount greater than billed amount', 'must be 0',
       (SELECT COUNT(*) FROM claims WHERE expected_amount > billed_amount + 0.01)
UNION ALL
SELECT 'Submission date before service date', 'must be 0',
       (SELECT COUNT(*) FROM claims WHERE submission_date < service_date)
UNION ALL
SELECT 'Service date outside study window (2025-01-01 to 2026-11-30)', 'must be 0',
       (SELECT COUNT(*) FROM claims WHERE service_date < '2025-01-01' OR service_date > '2026-11-30')
UNION ALL
SELECT 'Patient age outside 0-110', 'must be 0',
       (SELECT COUNT(*) FROM claims WHERE patient_age < 0 OR patient_age > 110)
UNION ALL
SELECT 'Patient age missing (allowed; non-key field)', 'informational',
       (SELECT COUNT(*) FROM claims WHERE patient_age IS NULL)
UNION ALL
SELECT 'Orphan payments (claim not found)', 'must be 0',
       (SELECT COUNT(*) FROM payments p LEFT JOIN claims c ON c.claim_id = p.claim_id WHERE c.claim_id IS NULL)
UNION ALL
SELECT 'Payment dated before the date of service', 'must be 0',
       (SELECT COUNT(*) FROM payments p JOIN claims c ON c.claim_id = p.claim_id WHERE p.payment_date < c.service_date)
UNION ALL
SELECT 'Payment dated after the as-of date', 'must be 0',
       (SELECT COUNT(*) FROM payments WHERE payment_date > '2026-11-30')
UNION ALL
SELECT 'Negative transaction amounts', 'must be 0',
       (SELECT COUNT(*) FROM payments WHERE paid_amount < 0 OR patient_responsibility < 0
                                         OR contractual_adjustment < 0 OR writeoff_amount < 0)
UNION ALL
SELECT 'Denial remit without a CARC code', 'must be 0',
       (SELECT COUNT(*) FROM payments WHERE transaction_type = 'Insurance denial' AND (carc_code IS NULL OR carc_code = ''))
UNION ALL
SELECT 'Denials with a CARC not in the reference table', 'must be 0',
       (SELECT COUNT(*) FROM denials d LEFT JOIN carc_codes k ON k.carc_code = d.carc_code WHERE k.carc_code IS NULL)
UNION ALL
SELECT 'Appeals linked to a missing denial', 'must be 0',
       (SELECT COUNT(*) FROM appeals a LEFT JOIN denials d ON d.denial_id = a.denial_id WHERE d.denial_id IS NULL)
UNION ALL
SELECT 'Appeal decided before it was filed', 'must be 0',
       (SELECT COUNT(*) FROM appeals WHERE decision_date < appeal_date)
UNION ALL
SELECT 'Overturned appeals with no recovered amount', 'must be 0',
       (SELECT COUNT(*) FROM appeals WHERE outcome = 'Overturned' AND COALESCE(recovered_amount, 0) <= 0)
UNION ALL
SELECT 'Claims paid more than expected (overpayment > $1)', 'must be 0',
       (SELECT COUNT(*) FROM v_claim_fact WHERE total_paid > expected_amount + 1)
UNION ALL
SELECT 'Claim status Paid but insurance balance open (> $1)', 'must be 0',
       (SELECT COUNT(*) FROM v_claim_fact WHERE claim_status = 'Paid' AND payer_type <> 'Self-pay' AND insurance_balance > 1)
UNION ALL
SELECT 'Expected amount imputed during cleaning', 'informational',
       (SELECT COUNT(*) FROM claims WHERE expected_imputed = 1);
