#!/usr/bin/env python3
"""
01_generate_data.py
Generates the synthetic, deliberately messy "as exported" data set for a fictional
multi-specialty physician group, Lakeside Medical Partners.

ALL DATA IS SYNTHETIC. No real patients, providers, or employer data are used.
Payer names are generic payer categories / well-known plan names used only as labels.

Outputs (data/raw/):
  claims.csv        one row per professional claim (as exported from a practice-management system)
  payments.csv      transaction ledger: insurance remits (835), patient payments, write-offs
  denials.csv       denial work-queue log (one row per denied claim)
  appeals.csv       corrected-claim resubmissions and formal appeals with outcomes
  payers.csv, providers.csv, cpt_codes.csv, carc_codes.csv   reference tables

Modeling assumptions (all fictional, chosen to be plausible, not taken from any real organization):
  * Dates of service 2025-01-01 .. 2026-11-30; the analysis "as-of" date is 2026-11-30.
    Claims whose submission date would fall after the as-of date are unbilled and not exported.
  * Expected (allowed) amount = billed charge x payer-specific allowed ratio (fee schedule proxy).
  * Patient responsibility follows plan design: commercial deductibles reset in January, so PR-1
    (deductible) is heavy in Q1; preventive services carry no cost share (ACA).
  * Denials are drawn from reason-specific probabilities that depend on payer, department and
    CPT. Planted patterns:
      - Traditional Medicare denies little and pays in ~2-3 weeks.
      - Aetna's prior-authorization (CO-197) denials step up for services on or after
        2025-07-01 (a fictional expansion of its prior-auth list for advanced imaging and
        procedures, and referral enforcement for specialist visits).
      - Orthopedics has front-end registration / eligibility problems (CO-16, CO-22, CO-27).
      - Medicaid and UnitedHealthcare "lose" more claims (no payer response); if the follow-up
        happens after the payer's timely-filing limit the resubmission is denied CO-29.
      - Behavioral Health has late note sign-off, so a long tail of charge lag -> CO-29.
      - Only about half of denials are ever worked; corrected claims sent after the filing
        limit are denied CO-29 and written off.
  * Patient balances not paid within ~5-7 months go to bad debt; self-pay patients receive
    a 40% self-pay discount (expected = 60% of charges).
"""
import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(42)

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)

AS_OF = date(2026, 11, 30)
START = date(2025, 1, 1)
AETNA_PA_CHANGE = date(2025, 7, 1)

U = random.uniform
R = random.random

# ---------------------------------------------------------------------------
# Reference tables
# ---------------------------------------------------------------------------
# payer_id, name, type, timely filing limit (days from DOS), mean / sd adjudication days,
# allowed ratio, denial multiplier, prob. of "no response" (claim not on file)
PAYERS = [
    dict(payer_id="P01", payer_name="Medicare", payer_type="Medicare", tf=365, adj=(15, 3), ratio=0.40, mult=0.55, nr=0.006),
    dict(payer_id="P02", payer_name="Medicaid", payer_type="Medicaid", tf=180, adj=(31, 10), ratio=0.31, mult=1.15, nr=0.060),
    dict(payer_id="P03", payer_name="Humana Medicare Advantage", payer_type="Medicare Advantage", tf=180, adj=(27, 8), ratio=0.41, mult=1.00, nr=0.012),
    dict(payer_id="P04", payer_name="BCBS", payer_type="Commercial", tf=180, adj=(19, 6), ratio=0.58, mult=0.80, nr=0.008),
    dict(payer_id="P05", payer_name="Aetna", payer_type="Commercial", tf=90, adj=(24, 8), ratio=0.60, mult=1.05, nr=0.010),
    dict(payer_id="P06", payer_name="UnitedHealthcare", payer_type="Commercial", tf=90, adj=(32, 12), ratio=0.57, mult=1.10, nr=0.060),
    dict(payer_id="P07", payer_name="Cigna", payer_type="Commercial", tf=90, adj=(21, 6), ratio=0.62, mult=0.85, nr=0.010),
    dict(payer_id="P08", payer_name="Self-pay", payer_type="Self-pay", tf=None, adj=None, ratio=0.60, mult=0.0, nr=0.0),
]
PAYER = {p["payer_name"]: p for p in PAYERS}
PAYER_NAMES = [p["payer_name"] for p in PAYERS]

# Prior-auth (CO-197) probability for services on the payer's prior-auth list (non-Aetna payers)
PA_RATE = {"Medicare": 0.004, "Medicaid": 0.05, "Humana Medicare Advantage": 0.08,
           "BCBS": 0.035, "UnitedHealthcare": 0.06, "Cigna": 0.04}

# cpt, description, category, chargemaster price, on prior-auth list?
CPTS = [
    ("99203", "New patient office visit, low MDM", "E/M office visit", 210, False),
    ("99204", "New patient office visit, moderate MDM", "E/M office visit", 320, False),
    ("99213", "Established patient office visit, low MDM", "E/M office visit", 160, False),
    ("99214", "Established patient office visit, moderate MDM", "E/M office visit", 235, False),
    ("99215", "Established patient office visit, high MDM", "E/M office visit", 330, False),
    ("99396", "Preventive visit, established patient 40-64", "Preventive visit", 285, False),
    ("80053", "Comprehensive metabolic panel", "Lab", 48, False),
    ("85025", "Complete blood count with differential", "Lab", 32, False),
    ("83036", "Hemoglobin A1c", "Lab", 42, False),
    ("80061", "Lipid panel", "Lab", 58, False),
    ("93000", "Electrocardiogram, 12-lead with interpretation", "Diagnostic testing", 95, False),
    ("93015", "Cardiovascular stress test", "Diagnostic testing", 520, False),
    ("93306", "Transthoracic echocardiogram, complete", "Imaging", 1150, True),
    ("78452", "Myocardial perfusion imaging (SPECT), multiple", "Imaging", 1850, True),
    ("71046", "Chest X-ray, 2 views", "Imaging", 125, False),
    ("73560", "Knee X-ray, 1-2 views", "Imaging", 115, False),
    ("73721", "MRI lower-extremity joint without contrast", "Imaging", 1650, True),
    ("70553", "MRI brain without and with contrast", "Imaging", 2600, True),
    ("74177", "CT abdomen and pelvis with contrast", "Imaging", 1900, True),
    ("76700", "Ultrasound, abdomen complete", "Imaging", 480, False),
    ("77067", "Screening mammography, bilateral", "Imaging", 290, False),
    ("20610", "Arthrocentesis / injection, major joint", "Procedures", 260, False),
    ("29881", "Knee arthroscopy with meniscectomy", "Procedures", 4200, True),
    ("45378", "Colonoscopy, diagnostic", "Procedures", 1900, False),
    ("45380", "Colonoscopy with biopsy", "Procedures", 2250, False),
    ("43239", "Upper GI endoscopy (EGD) with biopsy", "Procedures", 1700, True),
    ("90791", "Psychiatric diagnostic evaluation", "Behavioral health", 310, False),
    ("90834", "Psychotherapy, 45 minutes", "Behavioral health", 175, False),
    ("90837", "Psychotherapy, 60 minutes", "Behavioral health", 235, False),
]
CPT = {c[0]: dict(cpt_code=c[0], description=c[1], category=c[2], price=c[3], pa=c[4]) for c in CPTS}
CAT_RATIO = {"Lab": 0.70, "Imaging": 0.92, "Behavioral health": 1.05, "Procedures": 0.95,
             "E/M office visit": 1.05, "Preventive visit": 1.0, "Diagnostic testing": 0.95}

# department: share of volume, median charge lag (days), late-lag tail probability,
# payer mix weights (order of PAYER_NAMES), CPT mix, providers
DEPTS = {
    "Primary Care": dict(w=0.34, lag=2, tail=0.010, mix=[24, 13, 10, 18, 12, 12, 6, 5],
                         cpts={"99213": 30, "99214": 25, "99215": 4, "99203": 5, "99204": 3, "99396": 8,
                               "80053": 7, "85025": 5, "83036": 5, "80061": 4, "71046": 2, "93000": 2},
                         prov=[("PRV-101", "MD"), ("PRV-102", "DO"), ("PRV-103", "MD"), ("PRV-104", "NP")]),
    "Cardiology": dict(w=0.12, lag=3, tail=0.010, mix=[40, 8, 16, 11, 9, 9, 4, 3],
                       cpts={"99214": 28, "99215": 10, "99204": 8, "93000": 14, "93306": 22, "78452": 10, "93015": 8},
                       prov=[("PRV-201", "MD"), ("PRV-202", "MD")]),
    "Orthopedics": dict(w=0.16, lag=4, tail=0.012, mix=[22, 8, 10, 20, 15, 14, 7, 4],
                        cpts={"99203": 12, "99204": 10, "99213": 18, "99214": 14, "20610": 18, "73560": 12,
                              "73721": 8, "29881": 8},
                        prov=[("PRV-301", "MD"), ("PRV-302", "MD"), ("PRV-303", "PA-C")]),
    "Behavioral Health": dict(w=0.14, lag=6, tail=0.050, mix=[10, 26, 6, 18, 13, 13, 6, 8],
                              cpts={"90791": 12, "90834": 40, "90837": 38, "99214": 10},
                              prov=[("PRV-401", "MD"), ("PRV-402", "PsyD"), ("PRV-403", "LCSW")]),
    "Radiology": dict(w=0.12, lag=2, tail=0.008, mix=[28, 11, 11, 17, 12, 12, 6, 3],
                      cpts={"71046": 25, "73560": 10, "77067": 22, "73721": 12, "70553": 10, "74177": 15, "76700": 6},
                      prov=[("PRV-501", "MD"), ("PRV-502", "MD")]),
    "Gastroenterology": dict(w=0.12, lag=5, tail=0.012, mix=[30, 9, 12, 17, 12, 11, 6, 3],
                             cpts={"99204": 14, "99214": 24, "45378": 22, "45380": 12, "43239": 14, "80053": 6, "74177": 8},
                             prov=[("PRV-601", "MD"), ("PRV-602", "MD")]),
}
DEPT_NAMES = list(DEPTS)

CARCS = [
    # code, group, description, denial category, preventable, typical fix
    ("CO-16", "CO", "Claim lacks information or has submission/billing error(s)", "Registration / eligibility", "Yes", "Corrected claim"),
    ("CO-22", "CO", "Care may be covered by another payer per coordination of benefits", "Registration / eligibility", "Yes", "Corrected claim"),
    ("CO-27", "CO", "Expenses incurred after coverage terminated", "Registration / eligibility", "Yes", "Corrected claim"),
    ("CO-197", "CO", "Precertification/authorization/notification absent", "Authorization", "Yes", "Formal appeal"),
    ("CO-50", "CO", "Non-covered: not deemed a medical necessity by the payer", "Clinical / medical necessity", "No", "Formal appeal"),
    ("CO-97", "CO", "Benefit included in payment for another service (bundling)", "Coding", "Yes", "Corrected claim"),
    ("CO-18", "CO", "Exact duplicate claim/service", "Billing process", "Yes", "Corrected claim"),
    ("CO-29", "CO", "The time limit for filing has expired", "Timely filing", "Yes", "Formal appeal"),
    ("CO-45", "CO", "Charge exceeds fee schedule/maximum allowable (contractual adjustment)", "Not a denial", "n/a", "n/a"),
    ("PR-1", "PR", "Deductible amount", "Patient responsibility", "n/a", "n/a"),
    ("PR-2", "PR", "Coinsurance amount", "Patient responsibility", "n/a", "n/a"),
    ("PR-3", "PR", "Co-payment amount", "Patient responsibility", "n/a", "n/a"),
]
CARC_DESC = {c[0]: c[2] for c in CARCS}

# Probability a denial is worked, and probability a worked denial is overturned
P_WORK = {"CO-16": 0.72, "CO-22": 0.66, "CO-27": 0.55, "CO-197": 0.48, "CO-50": 0.45,
          "CO-97": 0.30, "CO-18": 0.55, "CO-29": 0.30}
P_WIN = {"CO-16": 0.88, "CO-22": 0.80, "CO-27": 0.55, "CO-197": 0.42, "CO-50": 0.45,
         "CO-97": 0.40, "CO-18": 0.72, "CO-29": 0.45}
CORRECTED = {"CO-16", "CO-22", "CO-27", "CO-97", "CO-18"}


def wchoice(d):
    """Weighted choice from a {key: weight} dict."""
    keys = list(d)
    return random.choices(keys, weights=[d[k] for k in keys])[0]


def money(x):
    return round(x + 1e-9, 2)


# ---------------------------------------------------------------------------
# Volume: claims per month with growth, seasonality and noise
# ---------------------------------------------------------------------------
SEASON = {1: 1.04, 2: 0.98, 3: 1.06, 4: 1.00, 5: 1.00, 6: 0.96, 7: 0.92, 8: 1.00, 9: 1.02, 10: 1.06, 11: 0.98, 12: 0.90}
BASE_PER_MONTH = 860


def month_days(y, m):
    d = date(y, m, 1)
    out = []
    while d.month == m and d <= AS_OF:
        out.append(d)
        d += timedelta(days=1)
    return out


service_dates = []
y, m, k = 2025, 1, 0
while date(y, m, 1) <= AS_OF:
    n = int(BASE_PER_MONTH * (1.05 ** (k / 12)) * SEASON[m] * U(0.97, 1.03))
    days = month_days(y, m)
    wts = [0 if d.weekday() == 6 else (0.15 if d.weekday() == 5 else 1.0) for d in days]
    # holidays: light volume
    for i, d in enumerate(days):
        if (d.month, d.day) in {(1, 1), (7, 4), (12, 25), (11, 27), (11, 26)}:
            wts[i] = 0.05
    service_dates += random.choices(days, weights=wts, k=n)
    k += 1
    m += 1
    if m == 13:
        y, m = y + 1, 1
service_dates.sort()

# ---------------------------------------------------------------------------
# Patients (pool per payer so a patient keeps a consistent payer and age)
# ---------------------------------------------------------------------------
pt_counter = [100000]


def new_patient(payer_type):
    pt_counter[0] += random.randint(1, 7)
    if payer_type in ("Medicare", "Medicare Advantage"):
        age = random.randint(65, 92)
    elif payer_type == "Medicaid":
        age = random.randint(1, 64) if R() < 0.8 else random.randint(19, 64)
    elif payer_type == "Commercial":
        age = random.randint(0, 17) if R() < 0.15 else random.randint(18, 64)
    else:
        age = random.randint(18, 64)
    dob = date(2024 - age, random.randint(1, 12), random.randint(1, 28))   # age >= 0 at any DOS
    return dict(patient_id=f"PT{pt_counter[0]}", dob=dob)


pools = {p: [] for p in PAYER_NAMES}


def pick_patient(payer_name):
    pool = pools[payer_name]
    if not pool or R() < 0.42:
        pool.append(new_patient(PAYER[payer_name]["payer_type"]))
        return pool[-1]
    # returning patients: favor a subset (chronic-care patients visit often)
    return pool[min(len(pool) - 1, int(len(pool) * (R() ** 1.6)))]


# ---------------------------------------------------------------------------
# Claim lifecycle simulation
# ---------------------------------------------------------------------------
claims, payments, denials, appeals = [], [], [], []
counters = dict(pmt=0, den=0, apl=0)


def add_payment(claim_id, d, ttype, paid=0.0, pr=0.0, contractual=0.0, wo=0.0, carc="", wo_reason=""):
    if d > AS_OF:
        return False
    counters["pmt"] += 1
    payments.append(dict(payment_id=f"PMT{counters['pmt']:07d}", claim_id=claim_id, payment_date=d,
                         transaction_type=ttype, paid_amount=money(paid), patient_responsibility=money(pr),
                         contractual_adjustment=money(contractual), writeoff_amount=money(wo),
                         carc_code=carc, writeoff_reason=wo_reason))
    return True


def adj_days(p):
    mean, sd = p["adj"]
    if p["payer_name"] == "Medicare":
        return 14 + int(random.expovariate(1 / 2.0))   # 14-day payment floor for clean EFT claims
    return max(7, int(random.gauss(mean, sd)))


def patient_resp(p, cat, cpt, dos, E):
    """Return (patient responsibility, PR code)."""
    pt = p["payer_type"]
    m = dos.month
    if cat == "Preventive visit" or cpt == "77067":
        return 0.0, ""
    if pt == "Medicaid":
        c = random.choice([0, 0, 0, 0, 0, 2, 3, 4])
        return (min(E, c), "PR-3") if c else (0.0, "")
    if pt == "Medicare":
        if m <= 2 and R() < 0.35:
            return E * U(0.5, 1.0), "PR-1"
        if R() < 0.35:      # no Medigap / secondary coverage
            return 0.2 * E, "PR-2"
        return 0.0, ""
    if pt == "Medicare Advantage":
        if cat in ("E/M office visit", "Behavioral health"):
            c = random.choice([0, 20, 35, 45])
            return (min(E, c), "PR-3") if c else (0.0, "")
        return (0.2 * E, "PR-2") if R() < 0.7 else (0.0, "")
    # commercial: deductible resets every January
    ded_p = [0, 0.38, 0.31, 0.25, 0.20, 0.15, 0.12, 0.10, 0.08, 0.07, 0.06, 0.05, 0.04][m]
    if R() < ded_p:
        return min(E, E * U(0.3, 0.9)), "PR-1"
    if cat in ("E/M office visit", "Behavioral health"):
        return min(E, random.choice([25, 30, 40, 50])), "PR-3"
    return 0.2 * E, "PR-2"


def pick_denial(c, p):
    dept, cat, cpt = c["department"], c["cpt_category"], c["cpt_code"]
    pt, pname = p["payer_type"], p["payer_name"]
    ortho = dept == "Orthopedics"
    pr = {
        "CO-16": 0.018 * (2.6 if ortho else 1.0),
        "CO-22": 0.007 * (3.0 if ortho else 1.0) * (1.6 if pt in ("Medicare", "Medicare Advantage") else 1.0),
        "CO-27": 0.006 * (2.2 if pt == "Medicaid" else 1.0) * (1.8 if ortho else 1.0),
        "CO-50": 0.012 * (1.8 if cat in ("Imaging", "Lab", "Diagnostic testing") else 1.0)
                 * (1.3 if pt in ("Medicare", "Medicare Advantage") else 1.0),
        "CO-97": 0.016 if (cat == "Procedures") else 0.004,
        "CO-18": 0.005,
    }
    for kk in pr:
        pr[kk] *= p["mult"] * 1.15
    pa = CPT[cpt]["pa"]
    if pname == "Aetna":
        post = c["service_date"] >= AETNA_PA_CHANGE
        if pa:
            p197 = 0.36 if post else 0.06
        elif dept in ("Cardiology", "Orthopedics", "Gastroenterology") and cat == "E/M office visit":
            p197 = 0.08 if post else 0.01     # specialist referral not on file
        else:
            p197 = 0.004
    else:
        p197 = PA_RATE[pname] if pa else (0.0 if pname == "Medicare" else 0.002)
    pr["CO-197"] = p197
    total = sum(pr.values())
    if R() >= total:
        return None
    return wchoice(pr)


def patient_collect(cid, P, start, self_pay=False):
    """Simulate patient collection of balance P starting from statement date `start`."""
    P = money(P)
    if P <= 0:
        return
    r = R()
    if self_pay:
        if r < 0.34:
            add_payment(cid, start, "Patient payment", paid=P)       # paid at point of service
            return
        if r < 0.56:
            add_payment(cid, start + timedelta(days=random.randint(30, 120)), "Patient payment", paid=P)
            return
        if r < 0.78:
            paid = 0.0
            d = start + timedelta(days=random.randint(25, 60))
            for _ in range(random.randint(1, 3)):          # payment plan installments
                amt = money(P * U(0.12, 0.25))
                if add_payment(cid, d, "Patient payment", paid=amt):
                    paid += amt
                d += timedelta(days=30)
            rem = P - paid
        else:
            rem = P
        wo_day = start + timedelta(days=random.randint(200, 260))
        if R() < 0.95:
            add_payment(cid, wo_day, "Write-off", wo=rem, wo_reason="Bad debt - patient balance")
        return
    if r < 0.78:
        add_payment(cid, start + timedelta(days=random.randint(18, 80)), "Patient payment", paid=P)
        return
    if r < 0.90:
        amt = money(P * U(0.4, 0.7))
        add_payment(cid, start + timedelta(days=random.randint(20, 90)), "Patient payment", paid=amt)
        rem = P - amt
    else:
        rem = P
    if rem < 10:
        add_payment(cid, start + timedelta(days=60), "Write-off", wo=rem, wo_reason="Small balance")
    elif R() < 0.95:
        add_payment(cid, start + timedelta(days=random.randint(120, 180)), "Write-off", wo=rem,
                    wo_reason="Bad debt - patient balance")


def simulate(c):
    p = PAYER[c["payer_name"]]
    cid, dos, charge, E = c["claim_id"], c["service_date"], c["billed_amount"], c["expected_amount"]
    c["submission_count"] = 1

    if p["payer_type"] == "Self-pay":
        add_payment(cid, c["submission_date"], "Self-pay discount", contractual=charge - E)
        patient_collect(cid, E, dos, self_pay=True)     # self-pay clock starts at the visit
        return

    P, prcode = patient_resp(p, c["cpt_category"], c["cpt_code"], dos, E)
    P = money(P)
    tf = p["tf"]
    sub = c["submission_date"]
    state = {"status": "Pending"}

    def deny(code, d, partial_frac=None):
        """Record a denial and its downstream follow-up."""
        counters["den"] += 1
        did = f"DEN{counters['den']:06d}"
        if partial_frac:
            denied = money((E - P) * partial_frac)
            paid = money(E - P - denied)
            add_payment(cid, d, "Insurance payment", paid=paid, pr=P, contractual=charge - E, carc=code)
            patient_collect(cid, P, d)
        else:
            denied = E
            add_payment(cid, d, "Insurance denial", carc=code)
        denials.append(dict(denial_id=did, claim_id=cid, denial_date=d, carc_code=code, denied_amount=denied,
                            denial_type="Partial" if partial_frac else "Full"))
        open_status = "Partially paid" if partial_frac else "Denied"
        # --- is the denial worked? ---
        pw = P_WORK[code] * (0.55 if denied < 75 else 1.0)
        if R() < pw:
            work = d + timedelta(days=7 + int(random.gammavariate(1.6, 18)))
            if work > AS_OF:
                state["status"] = open_status
                return
            counters["apl"] += 1
            aid = f"APL{counters['apl']:05d}"
            atype = "Corrected claim" if code in CORRECTED else "Formal appeal"
            if atype == "Corrected claim":
                c["submission_count"] += 1
                decision = work + timedelta(days=adj_days(p))
            else:
                decision = work + timedelta(days=random.randint(30, 75))
            late = atype == "Corrected claim" and (work - dos).days > tf
            win = (not late) and R() < P_WIN[code]
            note = ""
            if late:
                note = "Corrected claim denied CO-29: resubmitted after filing limit"
            if decision > AS_OF:
                appeals.append(dict(appeal_id=aid, denial_id=did, claim_id=cid, appeal_date=work, appeal_type=atype,
                                    outcome="Pending", decision_date=None, recovered_amount=None, outcome_note=""))
                state["status"] = "Appealed"
                return
            if win:
                rec = denied if partial_frac else money(E - P)
                appeals.append(dict(appeal_id=aid, denial_id=did, claim_id=cid, appeal_date=work, appeal_type=atype,
                                    outcome="Overturned", decision_date=decision, recovered_amount=rec, outcome_note=note))
                if partial_frac:
                    add_payment(cid, decision, "Insurance payment", paid=rec, carc="")
                else:
                    add_payment(cid, decision, "Insurance payment", paid=rec, pr=P, contractual=charge - E,
                                carc="CO-45" if P == 0 else prcode)
                    patient_collect(cid, P, decision)
                state["status"] = "Paid"
                return
            appeals.append(dict(appeal_id=aid, denial_id=did, claim_id=cid, appeal_date=work, appeal_type=atype,
                                outcome="Upheld", decision_date=decision, recovered_amount=0.0, outcome_note=note))
            reason = "Timely filing" if (late or code == "CO-29") else "Denial - appeal upheld"
            if add_payment(cid, decision + timedelta(days=random.randint(5, 30)), "Write-off", wo=denied,
                           wo_reason=reason):
                state["status"] = "Partially paid" if partial_frac else "Written off"
            else:
                state["status"] = open_status
            return
        # --- never worked ---
        if code == "CO-29":
            if R() < 0.95 and add_payment(cid, d + timedelta(days=random.randint(10, 40)), "Write-off", wo=denied,
                                          wo_reason="Timely filing"):
                state["status"] = "Partially paid" if partial_frac else "Written off"
                return
        elif R() < 0.75 and add_payment(cid, d + timedelta(days=random.randint(150, 270)), "Write-off", wo=denied,
                                        wo_reason="Denial - not worked (aged)"):
            state["status"] = "Partially paid" if partial_frac else "Written off"
            return
        state["status"] = open_status

    def adjudicate(from_date):
        d = from_date + timedelta(days=adj_days(p))
        if d > AS_OF:
            state["status"] = "Pending"
            return
        code = pick_denial(c, p)
        if code is None:
            add_payment(cid, d, "Insurance payment", paid=E - P, pr=P, contractual=charge - E,
                        carc="CO-45" if P == 0 else prcode)
            patient_collect(cid, P, d)
            state["status"] = "Paid"
            return
        frac = None
        if code == "CO-97":
            frac = U(0.2, 0.45)
        elif code == "CO-50" and R() < 0.35:
            frac = U(0.3, 0.6)
        deny(code, d, frac)

    if (sub - dos).days > tf:                      # filed late on the original submission
        deny("CO-29", sub + timedelta(days=adj_days(p)))
    elif R() < p["nr"]:                             # payer has no record of the claim
        if R() < 0.60:
            fu = sub + timedelta(days=random.randint(45, 220))
            if fu > AS_OF:
                state["status"] = "Pending"
            else:
                c["submission_count"] = 2
                if (fu - dos).days > tf:
                    d = fu + timedelta(days=adj_days(p))
                    if d > AS_OF:
                        state["status"] = "Pending"
                    else:
                        deny("CO-29", d)
                else:
                    adjudicate(fu)
        else:
            state["status"] = "Pending"
    else:
        adjudicate(sub)
    c["claim_status"] = state["status"]


claim_no = 10000
for dos in service_dates:
    dept = wchoice({d: DEPTS[d]["w"] for d in DEPT_NAMES})
    cfg = DEPTS[dept]
    payer_name = random.choices(PAYER_NAMES, weights=cfg["mix"])[0]
    p = PAYER[payer_name]
    cpt = wchoice(cfg["cpts"])
    info = CPT[cpt]
    prov = random.choice(cfg["prov"])[0]
    extra = 0 if R() < 0.75 else U(0.1, 0.4)        # additional lines on the claim
    charge = float(round(info["price"] * (1 + extra)))
    ratio = p["ratio"] * CAT_RATIO[info["category"]] * U(0.95, 1.05)
    E = money(charge * min(ratio, 0.95))
    lag = int(round(random.lognormvariate(math.log(cfg["lag"]), 0.6)))
    if R() < cfg["tail"]:
        lag = random.randint(45, 210)                # held / late-signed charges
    sub = dos + timedelta(days=lag)
    if sub > AS_OF:
        continue                                     # unbilled at the as-of date: not in the export
    claim_no += random.randint(1, 3)
    pt = pick_patient(payer_name)
    if info["category"] in ("Procedures",) and cpt in ("29881", "45378", "45380", "43239"):
        pos = "24"     # ambulatory surgery center
    elif info["category"] in ("Imaging", "Diagnostic testing") and dept == "Radiology":
        pos = "22"     # outpatient hospital
    elif dept == "Behavioral Health" and R() < 0.30:
        pos = "10"     # telehealth in patient's home
    else:
        pos = "11"     # office
    c = dict(claim_id=f"CLM{claim_no}", patient_id=pt["patient_id"], patient_dob=pt["dob"], service_date=dos,
             submission_date=sub, payer_name=payer_name, payer_type=p["payer_type"], department=dept,
             provider_id=prov, cpt_code=cpt, cpt_category=info["category"], place_of_service=pos,
             billed_amount=charge, expected_amount=E, claim_status="Pending", submission_count=1)
    claims.append(c)
    simulate(c)

# self-pay statuses need the payment ledger
pay_by_claim = {}
for x in payments:
    pay_by_claim.setdefault(x["claim_id"], []).append(x)
for c in claims:
    if c["payer_type"] == "Self-pay":
        rows = pay_by_claim.get(c["claim_id"], [])
        paid = sum(x["paid_amount"] for x in rows if x["transaction_type"] == "Patient payment")
        wo = sum(x["writeoff_amount"] for x in rows if x["transaction_type"] == "Write-off")
        c["claim_status"] = ("Paid" if paid >= c["expected_amount"] - 0.01 else
                             "Partially paid" if paid > 0 else "Written off" if wo > 0 else "Pending")

# ---------------------------------------------------------------------------
# Write reference tables (clean)
# ---------------------------------------------------------------------------
def write(name, rows, cols):
    with open(RAW / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


write("payers.csv", [dict(payer_id=p["payer_id"], payer_name=p["payer_name"], payer_type=p["payer_type"],
                          timely_filing_days=p["tf"] if p["tf"] else "") for p in PAYERS],
      ["payer_id", "payer_name", "payer_type", "timely_filing_days"])
prov_rows = []
for d in DEPT_NAMES:
    for pid, cred in DEPTS[d]["prov"]:
        prov_rows.append(dict(provider_id=pid, department=d, credential=cred))
write("providers.csv", prov_rows, ["provider_id", "department", "credential"])
write("cpt_codes.csv", [dict(cpt_code=k, cpt_description=v["description"], cpt_category=v["category"],
                             chargemaster_price=v["price"], prior_auth_list="Y" if v["pa"] else "N")
                        for k, v in CPT.items()],
      ["cpt_code", "cpt_description", "cpt_category", "chargemaster_price", "prior_auth_list"])
write("carc_codes.csv", [dict(carc_code=c[0], group_code=c[1], carc_description=c[2], denial_category=c[3],
                              preventable=c[4], typical_resolution=c[5]) for c in CARCS],
      ["carc_code", "group_code", "carc_description", "denial_category", "preventable", "typical_resolution"])

# ---------------------------------------------------------------------------
# Messy "as exported" fact tables
# ---------------------------------------------------------------------------
PAYER_ALIASES = {
    "Medicare": ["MEDICARE", "Medicare Part B", " medicare", "Medicare "],
    "Medicaid": ["MEDICAID", "State Medicaid", "medicaid "],
    "Humana Medicare Advantage": ["Humana MA", "HUMANA MEDICARE ADV", "Humana Medicare Adv."],
    "BCBS": ["Blue Cross Blue Shield", " bcbs ", "BlueCross BlueShield", "BCBS "],
    "Aetna": ["AETNA", "Aetna Inc.", " aetna"],
    "UnitedHealthcare": ["United Healthcare", "UHC", "united health care", "UNITEDHEALTHCARE"],
    "Cigna": ["CIGNA", "Cigna Healthcare", "cigna "],
    "Self-pay": ["SELF PAY", "Self Pay", "selfpay"],
}
DEPT_ALIASES = {
    "Primary Care": ["primary care", "PRIMARY CARE", "Primary Care "],
    "Cardiology": ["CARDIOLOGY", " cardiology"],
    "Orthopedics": ["Ortho", "ORTHOPEDICS", "Orthopaedics"],
    "Behavioral Health": ["Behavioral health", "BH", "BEHAVIORAL HEALTH"],
    "Radiology": ["RADIOLOGY", "radiology "],
    "Gastroenterology": ["GI", "Gastro", "GASTROENTEROLOGY"],
}
STATUS_ALIASES = {"Paid": ["PAID", "paid "], "Partially paid": ["Partially Paid", "PARTIAL"],
                  "Denied": ["DENIED", "denied"], "Pending": ["PENDING", "In process"],
                  "Appealed": ["APPEALED", "In appeal"], "Written off": ["Written-off", "Write off", "WRITTEN OFF"]}
POS_LABEL = {"11": "11 - Office", "22": "22 - Outpatient hospital", "24": "24 - Ambulatory surgical center",
             "10": "10 - Telehealth (home)"}


def messy_date(d, p_alt=0.2):
    if d is None or d == "":
        return ""
    r = R()
    if r < p_alt * 0.75:
        return d.strftime("%m/%d/%Y")
    if r < p_alt:
        return d.strftime("%d-%b-%Y")
    return d.isoformat()


def maybe(alias_map, v, p=0.06):
    return random.choice(alias_map[v]) if R() < p else v


raw_claims = []
for c in claims:
    r = dict(c)
    r["payer_name"] = maybe(PAYER_ALIASES, c["payer_name"], 0.08)
    r["payer_type"] = "" if R() < 0.01 else (c["payer_type"].upper() if R() < 0.03 else c["payer_type"])
    r["department"] = maybe(DEPT_ALIASES, c["department"], 0.06)
    r["claim_status"] = maybe(STATUS_ALIASES, c["claim_status"], 0.05)
    r["place_of_service"] = POS_LABEL[c["place_of_service"]] if R() < 0.10 else c["place_of_service"]
    r["cpt_category"] = "" if R() < 0.015 else c["cpt_category"]
    r["cpt_code"] = (c["cpt_code"] + " ") if R() < 0.01 else c["cpt_code"]
    r["service_date"] = messy_date(c["service_date"])
    r["submission_date"] = messy_date(c["submission_date"])
    r["patient_dob"] = "" if R() < 0.01 else c["patient_dob"].isoformat()
    r["billed_amount"] = f"${c['billed_amount']:,.2f}" if R() < 0.03 else f"{c['billed_amount']:.2f}"
    r["expected_amount"] = "" if R() < 0.006 else f"{c['expected_amount']:.2f}"
    raw_claims.append(r)

# impossible values
for r in random.sample(raw_claims, 6):
    r["patient_dob"] = "1900-01-01"                     # placeholder DOB -> age > 110
for r in random.sample(raw_claims, 2):
    r["patient_dob"] = "2031-05-14"                     # DOB in the future
for r in random.sample(raw_claims, 5):
    r["billed_amount"] = "-" + r["billed_amount"].replace("$", "").replace(",", "")   # sign error
# duplicates: ~1.1% exact, ~0.4% near-duplicates (same claim, re-keyed text)
dups = [dict(r) for r in random.sample(raw_claims, int(len(raw_claims) * 0.011))]
near = []
for r in random.sample(raw_claims, int(len(raw_claims) * 0.004)):
    n = dict(r)
    n["payer_name"] = "  " + str(n["payer_name"]).upper() + " "
    n["department"] = str(n["department"]).lower()
    near.append(n)
for d in dups + near:
    raw_claims.insert(random.randint(0, len(raw_claims)), d)

claim_cols = ["claim_id", "patient_id", "patient_dob", "service_date", "submission_date", "payer_name", "payer_type",
              "department", "provider_id", "cpt_code", "cpt_category", "place_of_service", "billed_amount",
              "expected_amount", "submission_count", "claim_status"]
write("claims.csv", raw_claims, claim_cols)

# payments
dos_of = {c["claim_id"]: c["service_date"] for c in claims}
raw_pay = []
for x in payments:
    r = dict(x)
    r["payment_date"] = messy_date(x["payment_date"], 0.15)
    for k in ("paid_amount", "patient_responsibility", "contractual_adjustment", "writeoff_amount"):
        r[k] = "" if (x[k] == 0 and R() < 0.3) else f"{x[k]:.2f}"
    r["transaction_type"] = x["transaction_type"].upper() if R() < 0.03 else x["transaction_type"]
    if x["transaction_type"] == "Insurance denial" and R() < 0.012:
        r["carc_code"] = ""
    raw_pay.append(r)
# payment dates keyed one year early (payment before service date)
cands = [r for r, x in zip(raw_pay, payments) if x["payment_date"].year == 2026 and dos_of[x["claim_id"]].year == 2026
         and x["paid_amount"] > 0]
for r in random.sample(cands, 9):
    d = date.fromisoformat(r["payment_date"]) if "-" in r["payment_date"] and len(r["payment_date"]) == 10 and r["payment_date"][4] == "-" else None
    if d:
        r["payment_date"] = d.replace(year=2025).isoformat()
# negative patient payments (sign error)
for r in random.sample([r for r in raw_pay if r["transaction_type"] == "Patient payment" and r["paid_amount"]], 7):
    r["paid_amount"] = "-" + r["paid_amount"]
# orphans: payments pointing to claim ids that do not exist
for i in range(5):
    o = dict(random.choice(raw_pay))
    counters["pmt"] += 1
    o["payment_id"] = f"PMT{counters['pmt']:07d}"
    o["claim_id"] = f"CLM{99000 + i * 7}"
    raw_pay.append(o)
pdups = [dict(r) for r in random.sample(raw_pay, int(len(raw_pay) * 0.012))]
for d in pdups:
    raw_pay.insert(random.randint(0, len(raw_pay)), d)
write("payments.csv", raw_pay, ["payment_id", "claim_id", "payment_date", "transaction_type", "paid_amount",
                                "patient_responsibility", "contractual_adjustment", "writeoff_amount", "carc_code",
                                "writeoff_reason"])

# denials
DESC_VARIANTS = {
    "CO-16": ["Missing/invalid info", "CLAIM LACKS INFORMATION", "Claim lacks info - billing error"],
    "CO-22": ["COB - other payer primary", "Coordination of benefits"],
    "CO-27": ["Coverage terminated", "Expenses after coverage terminated"],
    "CO-197": ["No prior auth", "Precert/auth absent", "PRIOR AUTHORIZATION REQUIRED"],
    "CO-50": ["Not medically necessary", "Medical necessity"],
    "CO-97": ["Bundled", "Included in another service"],
    "CO-18": ["Duplicate", "Exact duplicate claim"],
    "CO-29": ["Timely filing", "Filing limit expired"],
}
raw_den = []
for x in denials:
    r = dict(x)
    code = x["carc_code"]
    rr = R()
    if rr < 0.05:
        r["carc_code"] = code.replace("-", "")
    elif rr < 0.08:
        r["carc_code"] = code.lower()
    elif rr < 0.10:
        r["carc_code"] = code.split("-")[1]
    r["carc_description"] = random.choice(DESC_VARIANTS[code]) if R() < 0.4 else CARC_DESC[code]
    r["denial_date"] = messy_date(x["denial_date"], 0.15)
    r["denied_amount"] = f"{x['denied_amount']:.2f}"
    raw_den.append(r)
for d in [dict(r) for r in random.sample(raw_den, int(len(raw_den) * 0.01))]:
    raw_den.insert(random.randint(0, len(raw_den)), d)
write("denials.csv", raw_den, ["denial_id", "claim_id", "denial_date", "carc_code", "carc_description",
                               "denied_amount", "denial_type"])

# appeals
OUT_ALIASES = {"Overturned": ["overturned", "OVERTURNED", "Won"], "Upheld": ["upheld", "Denied", "Lost"],
               "Pending": ["pending", "In review"]}
raw_apl = []
for x in appeals:
    r = dict(x)
    r["outcome"] = maybe(OUT_ALIASES, x["outcome"], 0.10)
    r["appeal_date"] = messy_date(x["appeal_date"], 0.15)
    r["decision_date"] = messy_date(x["decision_date"], 0.15) if x["decision_date"] else ""
    rec = x["recovered_amount"]
    r["recovered_amount"] = "" if rec is None else (f"${rec:,.2f}" if R() < 0.05 else f"{rec:.2f}")
    raw_apl.append(r)
for d in [dict(r) for r in random.sample(raw_apl, max(3, int(len(raw_apl) * 0.01)))]:
    raw_apl.insert(random.randint(0, len(raw_apl)), d)
write("appeals.csv", raw_apl, ["appeal_id", "denial_id", "claim_id", "appeal_date", "appeal_type", "outcome",
                               "decision_date", "recovered_amount", "outcome_note"])

print(f"claims={len(claims)} (raw rows {len(raw_claims)}), payments={len(payments)} (raw {len(raw_pay)}), "
      f"denials={len(denials)}, appeals={len(appeals)}")
