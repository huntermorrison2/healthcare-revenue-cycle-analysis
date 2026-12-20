-- =============================================================================
-- 01_schema.sql  —  Lakeside Medical Partners (fictional) revenue-cycle data model
-- SQLite dialect. Ports to PostgreSQL / SQL Server with minor date-function changes
-- (julianday() -> date subtraction / DATEDIFF, strftime() -> TO_CHAR / FORMAT).
--
-- Star schema:
--   facts:      claims (grain: claim), payments (grain: posted transaction),
--               denials (grain: denied claim), appeals (grain: appeal)
--   dimensions: payers, providers, cpt_codes, carc_codes
--   views:      v_claim_fact — one row per claim with payments, denial, appeal and A/R
--               attributes pre-joined; every analysis query reads from it or the facts.
-- =============================================================================

DROP VIEW IF EXISTS v_claim_fact;
DROP VIEW IF EXISTS v_params;
DROP TABLE IF EXISTS appeals;
DROP TABLE IF EXISTS denials;
DROP TABLE IF EXISTS payments;
DROP TABLE IF EXISTS claims;
DROP TABLE IF EXISTS carc_codes;
DROP TABLE IF EXISTS cpt_codes;
DROP TABLE IF EXISTS providers;
DROP TABLE IF EXISTS payers;

CREATE TABLE payers (
    payer_id            TEXT PRIMARY KEY,
    payer_name          TEXT NOT NULL UNIQUE,
    payer_type          TEXT NOT NULL,
    timely_filing_days  INTEGER            -- NULL for self-pay
);

CREATE TABLE providers (
    provider_id  TEXT PRIMARY KEY,
    department   TEXT NOT NULL,
    credential   TEXT
);

CREATE TABLE cpt_codes (
    cpt_code            TEXT PRIMARY KEY,
    cpt_description     TEXT,
    cpt_category        TEXT NOT NULL,
    chargemaster_price  REAL,
    prior_auth_list     TEXT CHECK (prior_auth_list IN ('Y','N'))
);

CREATE TABLE carc_codes (
    carc_code           TEXT PRIMARY KEY,
    group_code          TEXT,
    carc_description    TEXT,
    denial_category     TEXT,
    preventable         TEXT,
    typical_resolution  TEXT
);

CREATE TABLE claims (
    claim_id          TEXT PRIMARY KEY,
    patient_id        TEXT NOT NULL,
    patient_age       INTEGER,
    service_date      TEXT NOT NULL,      -- ISO date
    submission_date   TEXT NOT NULL,
    payer_name        TEXT NOT NULL REFERENCES payers(payer_name),
    payer_type        TEXT NOT NULL,
    department        TEXT NOT NULL,
    provider_id       TEXT NOT NULL REFERENCES providers(provider_id),
    cpt_code          TEXT NOT NULL REFERENCES cpt_codes(cpt_code),
    cpt_category      TEXT NOT NULL,
    place_of_service  TEXT,
    billed_amount     REAL NOT NULL CHECK (billed_amount >= 0),
    expected_amount   REAL NOT NULL CHECK (expected_amount >= 0),
    expected_imputed  INTEGER NOT NULL DEFAULT 0,
    submission_count  INTEGER NOT NULL DEFAULT 1,
    claim_status      TEXT NOT NULL CHECK (claim_status IN
                        ('Paid','Partially paid','Denied','Pending','Appealed','Written off'))
);

CREATE TABLE payments (
    payment_id              TEXT PRIMARY KEY,
    claim_id                TEXT NOT NULL REFERENCES claims(claim_id),
    payment_date            TEXT NOT NULL,
    transaction_type        TEXT NOT NULL,
    paid_amount             REAL NOT NULL DEFAULT 0,
    patient_responsibility  REAL NOT NULL DEFAULT 0,
    contractual_adjustment  REAL NOT NULL DEFAULT 0,
    writeoff_amount         REAL NOT NULL DEFAULT 0,
    carc_code               TEXT,
    writeoff_reason         TEXT
);

CREATE TABLE denials (
    denial_id         TEXT PRIMARY KEY,
    claim_id          TEXT NOT NULL REFERENCES claims(claim_id),
    denial_date       TEXT NOT NULL,
    carc_code         TEXT NOT NULL REFERENCES carc_codes(carc_code),
    carc_description  TEXT,
    denied_amount     REAL NOT NULL,
    denial_type       TEXT CHECK (denial_type IN ('Full','Partial'))
);

CREATE TABLE appeals (
    appeal_id         TEXT PRIMARY KEY,
    denial_id         TEXT NOT NULL REFERENCES denials(denial_id),
    claim_id          TEXT NOT NULL REFERENCES claims(claim_id),
    appeal_date       TEXT NOT NULL,
    appeal_type       TEXT,
    outcome           TEXT CHECK (outcome IN ('Overturned','Upheld','Pending')),
    decision_date     TEXT,
    recovered_amount  REAL,
    outcome_note      TEXT
);

CREATE INDEX ix_payments_claim ON payments(claim_id);
CREATE INDEX ix_denials_claim  ON denials(claim_id);
CREATE INDEX ix_appeals_denial ON appeals(denial_id);

-- Analysis parameters in one place
CREATE VIEW v_params AS
SELECT DATE('2026-11-30')               AS as_of_date,
       DATE('2026-11-30', '-120 days')  AS mature_cutoff,     -- NCR cohort: DOS at least 120 days old
       DATE('2026-11-30', '-89 days')   AS last90_start,      -- Days in A/R denominator window
       DATE('2025-12-01')               AS ttm_start;         -- trailing twelve months

-- -----------------------------------------------------------------------------
-- v_claim_fact: one row per claim with every derived attribute the analysis needs.
--   insurance_balance = what is still owed by the payer
--   patient_balance   = patient responsibility (or self-pay amount) not yet paid or written off
-- -----------------------------------------------------------------------------
CREATE VIEW v_claim_fact AS
WITH pay AS (
    SELECT claim_id,
           SUM(CASE WHEN transaction_type = 'Insurance payment' THEN paid_amount ELSE 0 END) AS insurance_paid,
           SUM(CASE WHEN transaction_type = 'Patient payment'   THEN paid_amount ELSE 0 END) AS patient_paid,
           SUM(patient_responsibility)                                                     AS patient_resp,
           SUM(contractual_adjustment)                                                     AS contractual_adj,
           SUM(writeoff_amount)                                                            AS writeoff_total,
           SUM(CASE WHEN writeoff_reason IN ('Bad debt - patient balance','Small balance')
                    THEN writeoff_amount ELSE 0 END)                                       AS patient_writeoff,
           SUM(CASE WHEN writeoff_reason = 'Timely filing' THEN writeoff_amount ELSE 0 END) AS tf_writeoff,
           MIN(CASE WHEN transaction_type IN ('Insurance payment','Insurance denial')
                    THEN payment_date END)                                                 AS first_remit_date,
           MIN(CASE WHEN transaction_type = 'Insurance payment' AND paid_amount > 0
                    THEN payment_date END)                                                 AS first_ins_payment_date
    FROM payments
    GROUP BY claim_id
),
apl AS (
    SELECT denial_id,
           COUNT(*)                                                   AS appeal_count,
           MAX(CASE WHEN outcome = 'Overturned' THEN 1 ELSE 0 END)    AS overturned,
           MAX(CASE WHEN outcome = 'Upheld'     THEN 1 ELSE 0 END)    AS upheld,
           MAX(CASE WHEN outcome = 'Pending'    THEN 1 ELSE 0 END)    AS appeal_pending,
           SUM(COALESCE(recovered_amount, 0))                         AS recovered_amount,
           MIN(appeal_date)                                           AS appeal_date
    FROM appeals
    GROUP BY denial_id
),
base AS (
    SELECT c.*,
           pr.timely_filing_days,
           strftime('%Y-%m', c.service_date)                                         AS service_month,
           strftime('%Y', c.service_date) || '-Q' ||
               ((CAST(strftime('%m', c.service_date) AS INTEGER) + 2) / 3)           AS service_quarter,
           COALESCE(p.insurance_paid, 0)                                             AS insurance_paid,
           COALESCE(p.patient_paid, 0)                                               AS patient_paid,
           COALESCE(p.insurance_paid, 0) + COALESCE(p.patient_paid, 0)               AS total_paid,
           COALESCE(p.patient_resp, 0)                                               AS patient_resp,
           COALESCE(p.writeoff_total, 0)                                             AS writeoff_total,
           COALESCE(p.patient_writeoff, 0)                                           AS patient_writeoff,
           COALESCE(p.tf_writeoff, 0)                                                AS tf_writeoff,
           p.first_remit_date,
           p.first_ins_payment_date,
           d.denial_id, d.carc_code AS denial_code, d.denial_date, d.denial_type,
           COALESCE(d.denied_amount, 0)                                              AS denied_amount,
           a.appeal_date,
           COALESCE(a.appeal_count, 0)                                               AS appealed,
           COALESCE(a.overturned, 0)                                                 AS overturned,
           COALESCE(a.upheld, 0)                                                     AS upheld,
           COALESCE(a.appeal_pending, 0)                                             AS appeal_pending,
           COALESCE(a.recovered_amount, 0)                                           AS recovered_amount,
           julianday('2026-11-30') - julianday(c.service_date)                       AS age_days
    FROM claims c
    JOIN payers pr       ON pr.payer_name = c.payer_name
    LEFT JOIN pay p      ON p.claim_id = c.claim_id
    LEFT JOIN denials d  ON d.claim_id = c.claim_id
    LEFT JOIN apl a      ON a.denial_id = d.denial_id
)
SELECT b.*,
       CASE WHEN payer_type <> 'Self-pay' AND first_remit_date IS NOT NULL THEN 1 ELSE 0 END  AS is_adjudicated,
       CASE WHEN denial_id IS NOT NULL THEN 1 ELSE 0 END                                     AS is_denied,
       CASE WHEN payer_type <> 'Self-pay' AND first_remit_date IS NOT NULL
             AND denial_id IS NULL AND submission_count = 1 THEN 1 ELSE 0 END               AS is_first_pass,
       julianday(submission_date) - julianday(service_date)                                  AS charge_lag_days,
       julianday(first_ins_payment_date) - julianday(submission_date)                        AS days_to_payment,
       CASE WHEN payer_type = 'Self-pay' THEN 0
            ELSE MAX(0, ROUND(expected_amount - insurance_paid - patient_resp
                              - (writeoff_total - patient_writeoff), 2)) END                 AS insurance_balance,
       CASE WHEN payer_type = 'Self-pay'
            THEN MAX(0, ROUND(expected_amount - patient_paid - patient_writeoff, 2))
            ELSE MAX(0, ROUND(patient_resp - patient_paid - patient_writeoff, 2)) END        AS patient_balance,
       CASE WHEN age_days <= 30 THEN '0-30'
            WHEN age_days <= 60 THEN '31-60'
            WHEN age_days <= 90 THEN '61-90'
            WHEN age_days <= 120 THEN '91-120'
            ELSE '120+' END                                                                  AS ar_bucket,
       CASE WHEN service_date <= DATE('2026-11-30', '-120 days') THEN 1 ELSE 0 END           AS is_mature
FROM base b;
