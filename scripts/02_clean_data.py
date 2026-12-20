#!/usr/bin/env python3
"""
02_clean_data.py
Cleans the raw practice-management exports in data/raw/ and writes analysis-ready tables to
data/clean/, plus data/cleaning_log.md (every rule with the number of rows affected) and
data/data_dictionary.md.

Rules are deliberately conservative: values are standardized or repaired only when the correct
value is unambiguous; otherwise the field is set to NULL and the row is kept (no silent drops of
financial records except exact duplicates and orphans, both logged).
"""
import csv
import re
import statistics
from collections import Counter, defaultdict, OrderedDict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
CLEAN = ROOT / "data" / "clean"
CLEAN.mkdir(parents=True, exist_ok=True)

log = OrderedDict()          # table -> list of (rule, rows affected)


def note(table, rule, n):
    log.setdefault(table, []).append((rule, n))


def read(name):
    with open(RAW / name, newline="") as f:
        return list(csv.DictReader(f))


def write(name, rows, cols):
    with open(CLEAN / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def parse_date(s):
    """Parse ISO, MM/DD/YYYY and DD-Mon-YYYY. Returns (date|None, was_non_iso)."""
    s = (s or "").strip()
    if not s:
        return None, False
    for fmt, non_iso in (("%Y-%m-%d", False), ("%m/%d/%Y", True), ("%d-%b-%Y", True)):
        try:
            return datetime.strptime(s, fmt).date(), non_iso
        except ValueError:
            pass
    return None, True


def parse_money(s):
    """Returns (float|None, had_currency_formatting)."""
    s = (s or "").strip()
    if s == "":
        return None, False
    fmt = "$" in s or "," in s
    return float(s.replace("$", "").replace(",", "")), fmt


def key(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# ---------------------------------------------------------------------------
# Reference tables (already clean; validated and copied)
# ---------------------------------------------------------------------------
payers = read("payers.csv")
providers = read("providers.csv")
cpts = read("cpt_codes.csv")
carcs = read("carc_codes.csv")
PAYER_TYPE = {p["payer_name"]: p["payer_type"] for p in payers}
CPT = {c["cpt_code"]: c for c in cpts}
CARC = {c["carc_code"]: c for c in carcs}
DEPTS = sorted({p["department"] for p in providers})
for name, rows in (("payers.csv", payers), ("providers.csv", providers), ("cpt_codes.csv", cpts),
                   ("carc_codes.csv", carcs)):
    write(name, rows, list(rows[0].keys()))
    note("reference tables", f"{name}: validated and copied unchanged ({len(rows)} rows)", 0)

PAYER_MAP = {key(p): p for p in PAYER_TYPE}
PAYER_MAP.update({key(a): canon for canon, aliases in {
    "Medicare": ["MEDICARE", "Medicare Part B"],
    "Medicaid": ["State Medicaid"],
    "Humana Medicare Advantage": ["Humana MA", "HUMANA MEDICARE ADV", "Humana Medicare Adv."],
    "BCBS": ["Blue Cross Blue Shield", "BlueCross BlueShield"],
    "Aetna": ["Aetna Inc."],
    "UnitedHealthcare": ["United Healthcare", "UHC", "united health care"],
    "Cigna": ["Cigna Healthcare"],
    "Self-pay": ["SELF PAY", "Self Pay", "selfpay"],
}.items() for a in aliases})
DEPT_MAP = {key(d): d for d in DEPTS}
DEPT_MAP.update({key("Ortho"): "Orthopedics", key("Orthopaedics"): "Orthopedics", key("BH"): "Behavioral Health",
                 key("GI"): "Gastroenterology", key("Gastro"): "Gastroenterology"})
STATUSES = ["Paid", "Partially paid", "Denied", "Pending", "Appealed", "Written off"]
STATUS_MAP = {key(s): s for s in STATUSES}
STATUS_MAP.update({key("PARTIAL"): "Partially paid", key("In process"): "Pending", key("In appeal"): "Appealed",
                   key("Write off"): "Written off"})

# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------
T = "claims"
raw = read("claims.csv")
note(T, "Rows read from data/raw/claims.csv", len(raw))

seen, rows, n = set(), [], 0
for r in raw:
    sig = tuple(r.values())
    if sig in seen:
        n += 1
        continue
    seen.add(sig)
    rows.append(r)
note(T, "Removed exact duplicate rows", n)

cnt = Counter()
for r in rows:
    padded = [k for k, v in r.items() if v != v.strip()]
    if padded:
        cnt["ws"] += 1
        for k in padded:
            r[k] = r[k].strip()
note(T, "Trimmed leading/trailing whitespace (rows with at least one padded field)", cnt["ws"])

cnt = Counter()
for r in rows:
    canon = PAYER_MAP.get(key(r["payer_name"]))
    if canon is None:
        raise SystemExit(f"Unmapped payer: {r['payer_name']!r}")
    if canon != r["payer_name"]:
        cnt["payer"] += 1
    r["payer_name"] = canon
    pt = PAYER_TYPE[canon]
    if r["payer_type"] == "":
        cnt["pt_missing"] += 1
    elif r["payer_type"] != pt:
        cnt["pt_case"] += 1
    r["payer_type"] = pt
    d = DEPT_MAP.get(key(r["department"]))
    if d != r["department"]:
        cnt["dept"] += 1
    r["department"] = d
    s = STATUS_MAP[key(r["claim_status"])]
    if s != r["claim_status"]:
        cnt["status"] += 1
    r["claim_status"] = s
    pos = r["place_of_service"].split(" - ")[0].strip()
    if pos != r["place_of_service"]:
        cnt["pos"] += 1
    r["place_of_service"] = pos
    if r["cpt_category"] == "":
        cnt["cat"] += 1
        r["cpt_category"] = CPT[r["cpt_code"]]["cpt_category"]
note(T, "Standardized payer name aliases/casing to the payer master (e.g. 'UHC', ' bcbs ' -> canonical)", cnt["payer"])
note(T, "Filled missing payer_type from the payer master", cnt["pt_missing"])
note(T, "Standardized payer_type casing", cnt["pt_case"])
note(T, "Standardized department aliases/casing (e.g. 'Ortho', 'BH', 'GI')", cnt["dept"])
note(T, "Standardized claim_status variants (e.g. 'PAID', 'Write off', 'In process')", cnt["status"])
note(T, "Reduced place_of_service labels to the 2-digit CMS POS code", cnt["pos"])
note(T, "Filled missing cpt_category from the CPT reference table", cnt["cat"])

cnt = Counter()
for r in rows:
    for f in ("service_date", "submission_date"):
        d, non_iso = parse_date(r[f])
        if non_iso:
            cnt[f] += 1
        r[f] = d
    b, fmt = parse_money(r["billed_amount"])
    if fmt:
        cnt["money_fmt"] += 1
    if b is not None and b < 0:
        cnt["neg"] += 1
        b = abs(b)
    r["billed_amount"] = b
    e, _ = parse_money(r["expected_amount"])
    r["expected_amount"] = e
note(T, "Converted non-ISO service_date values (MM/DD/YYYY, DD-Mon-YYYY) to ISO", cnt["service_date"])
note(T, "Converted non-ISO submission_date values to ISO", cnt["submission_date"])
note(T, "Removed currency symbols/thousands separators from billed_amount", cnt["money_fmt"])
note(T, "Negative billed_amount (sign error on export) -> absolute value", cnt["neg"])

for r in rows:
    r["expected_amount"] = parse_money(r["expected_amount"])[0] if isinstance(r["expected_amount"], str) else r["expected_amount"]

cnt = Counter()
for r in rows:
    dob = r.pop("patient_dob")
    age = None
    if dob:
        d = date.fromisoformat(dob)
        age = r["service_date"].year - d.year - ((r["service_date"].month, r["service_date"].day) < (d.month, d.day))
        if age > 110 or age < 0:
            cnt["bad_age"] += 1
            age = None
    else:
        cnt["no_dob"] += 1
    r["patient_age"] = age
note(T, "Impossible patient age (> 110, e.g. placeholder DOB 1900-01-01, or DOB in the future) -> NULL", cnt["bad_age"])
note(T, "Missing patient DOB left as NULL patient_age (non-key field)", cnt["no_dob"])

seen, out, n = set(), [], 0
for r in rows:
    if r["claim_id"] in seen:
        n += 1
        continue
    seen.add(r["claim_id"])
    out.append(r)
rows = out
note(T, "Removed near-duplicate rows (same claim_id re-exported with different text formatting); kept first", n)
bad = sum(1 for r in rows if r["submission_date"] < r["service_date"])
note(T, "Validation: submission_date before service_date (expected 0)", bad)
claims = {r["claim_id"]: r for r in rows}
claim_rows = rows

# ---------------------------------------------------------------------------
# Denials (cleaned before payments so payments can borrow missing CARC codes)
# ---------------------------------------------------------------------------
T = "denials"
raw = read("denials.csv")
note(T, "Rows read", len(raw))
seen, rows, n = set(), [], 0
for r in raw:
    sig = tuple(r.values())
    if sig in seen:
        n += 1
        continue
    seen.add(sig)
    rows.append(r)
note(T, "Removed exact duplicate rows", n)
cnt = Counter()
for r in rows:
    c = r["carc_code"].strip().upper().replace(" ", "")
    m = re.match(r"^(CO|PR|OA)?-?(\d+)$", c)
    canon = f"{m.group(1) or 'CO'}-{m.group(2)}"
    if canon != r["carc_code"]:
        cnt["code"] += 1
    r["carc_code"] = canon
    std = CARC[canon]["carc_description"]
    if r["carc_description"] != std:
        cnt["desc"] += 1
    r["carc_description"] = std
    d, non_iso = parse_date(r["denial_date"])
    cnt["date"] += non_iso
    r["denial_date"] = d
    r["denied_amount"] = float(r["denied_amount"])
note(T, "Standardized CARC code format ('CO197', 'co-197', '197' -> 'CO-197'; bare numbers default to group CO)", cnt["code"])
note(T, "Replaced free-text denial descriptions with the standard CARC description", cnt["desc"])
note(T, "Converted non-ISO denial_date values to ISO", cnt["date"])
n = len(rows)
rows = [r for r in rows if r["claim_id"] in claims]
note(T, "Removed orphan denials (claim_id not in claims)", n - len(rows))
note(T, "Clean rows written", len(rows))
denials = rows
den_code = {r["claim_id"]: r["carc_code"] for r in denials}
write("denials.csv", denials, ["denial_id", "claim_id", "denial_date", "carc_code", "carc_description",
                               "denied_amount", "denial_type"])

# ---------------------------------------------------------------------------
# Payments ledger
# ---------------------------------------------------------------------------
T = "payments"
raw = read("payments.csv")
note(T, "Rows read", len(raw))
seen, rows, n = set(), [], 0
for r in raw:
    sig = tuple(r.values())
    if sig in seen:
        n += 1
        continue
    seen.add(sig)
    rows.append(r)
note(T, "Removed exact duplicate rows (double-posted export lines)", n)
TT = {key(t): t for t in ["Insurance payment", "Insurance denial", "Patient payment", "Write-off", "Self-pay discount"]}
cnt = Counter()
for r in rows:
    t = TT[key(r["transaction_type"])]
    if t != r["transaction_type"]:
        cnt["tt"] += 1
    r["transaction_type"] = t
    d, non_iso = parse_date(r["payment_date"])
    cnt["date"] += non_iso
    r["payment_date"] = d
    for k in ("paid_amount", "patient_responsibility", "contractual_adjustment", "writeoff_amount"):
        v, _ = parse_money(r[k])
        if v is None:
            cnt["blank"] += 1
            v = 0.0
        if v < 0:
            cnt["neg"] += 1
            v = abs(v)
        r[k] = v
note(T, "Standardized transaction_type casing", cnt["tt"])
note(T, "Converted non-ISO payment_date values to ISO", cnt["date"])
note(T, "Blank amount fields set to 0.00 (field-level count)", cnt["blank"])
note(T, "Negative patient payment amounts (sign error; reversals are not used in this system) -> absolute value",
     cnt["neg"])
n = len(rows)
rows = [r for r in rows if r["claim_id"] in claims]
note(T, "Removed orphan transactions (claim_id not found in claims)", n - len(rows))
n = 0
for r in rows:
    dos = claims[r["claim_id"]]["service_date"]
    if r["payment_date"] < dos:
        fixed = r["payment_date"].replace(year=r["payment_date"].year + 1)
        if fixed >= dos:
            r["payment_date"] = fixed
            n += 1
        else:
            raise SystemExit(f"Unrepairable payment date {r}")
note(T, "Payment date before service date: year keyed one year early -> corrected (+1 year)", n)
n = 0
for r in rows:
    if r["transaction_type"] == "Insurance denial" and not r["carc_code"]:
        r["carc_code"] = den_code[r["claim_id"]]
        n += 1
note(T, "Filled missing CARC on denial remits from the denial work-queue log", n)
seen, out, n = set(), [], 0
for r in rows:
    if r["payment_id"] in seen:
        n += 1
        continue
    seen.add(r["payment_id"])
    out.append(r)
rows = out
note(T, "Removed rows with a repeated payment_id after normalization", n)
note(T, "Clean rows written", len(rows))
write("payments.csv", rows, ["payment_id", "claim_id", "payment_date", "transaction_type", "paid_amount",
                             "patient_responsibility", "contractual_adjustment", "writeoff_amount", "carc_code",
                             "writeoff_reason"])

# ---------------------------------------------------------------------------
# Claims, continued: fill missing expected_amount (needs the clean payment ledger)
# ---------------------------------------------------------------------------
T = "claims"
ledger = defaultdict(list)
for p in rows:
    ledger[p["claim_id"]].append(p)
ratios = defaultdict(list)
for r in claim_rows:
    if r["expected_amount"] is not None:
        ratios[(r["payer_name"], r["cpt_category"])].append(r["expected_amount"] / r["billed_amount"])
med = {k: statistics.median(v) for k, v in ratios.items()}
cnt = Counter()
for r in claim_rows:
    r["expected_imputed"] = 0
    if r["expected_amount"] is not None:
        continue
    tx = ledger.get(r["claim_id"], [])
    disc = [t for t in tx if t["transaction_type"] == "Self-pay discount"]
    ins = [t for t in tx if t["transaction_type"] == "Insurance payment"]
    if disc:
        r["expected_amount"] = round(r["billed_amount"] - disc[0]["contractual_adjustment"], 2)
        cnt["sp"] += 1
    elif ins and (r["claim_id"] not in den_code or r["claim_status"] == "Paid"):   # remit shows the allowed amount
        r["expected_amount"] = round(sum(t["paid_amount"] + t["patient_responsibility"] for t in ins), 2)
        cnt["remit"] += 1
    else:
        r["expected_amount"] = round(r["billed_amount"] * med[(r["payer_name"], r["cpt_category"])], 2)
        r["expected_imputed"] = 1
        cnt["median"] += 1
note(T, "Missing expected_amount on paid claims: derived from the remit (insurance paid + patient responsibility = allowed)", cnt["remit"])
note(T, "Missing expected_amount on self-pay claims: billed less the posted self-pay discount", cnt["sp"])
note(T, "Missing expected_amount on unpaid/denied claims: billed x median allowed ratio for the same payer and CPT "
        "category (flagged expected_imputed = 1)", cnt["median"])
note(T, "patient_dob replaced by patient_age at service (minimum-necessary PHI principle); clean rows written",
     len(claim_rows))
claim_cols = ["claim_id", "patient_id", "patient_age", "service_date", "submission_date", "payer_name", "payer_type",
              "department", "provider_id", "cpt_code", "cpt_category", "place_of_service", "billed_amount",
              "expected_amount", "expected_imputed", "submission_count", "claim_status"]
write("claims.csv", sorted(claim_rows, key=lambda r: r["claim_id"]), claim_cols)


# ---------------------------------------------------------------------------
# Appeals
# ---------------------------------------------------------------------------
T = "appeals"
raw = read("appeals.csv")
note(T, "Rows read", len(raw))
seen, rows, n = set(), [], 0
for r in raw:
    sig = tuple(r.values())
    if sig in seen:
        n += 1
        continue
    seen.add(sig)
    rows.append(r)
note(T, "Removed exact duplicate rows", n)
OUT = {key("Overturned"): "Overturned", key("Won"): "Overturned", key("Upheld"): "Upheld", key("Denied"): "Upheld",
       key("Lost"): "Upheld", key("Pending"): "Pending", key("In review"): "Pending"}
cnt = Counter()
for r in rows:
    o = OUT[key(r["outcome"])]
    if o != r["outcome"]:
        cnt["out"] += 1
    r["outcome"] = o
    for f in ("appeal_date", "decision_date"):
        d, non_iso = parse_date(r[f])
        cnt["date"] += non_iso
        r[f] = d
    v, fmt = parse_money(r["recovered_amount"])
    cnt["money"] += fmt
    r["recovered_amount"] = v
note(T, "Standardized outcome labels ('Won' -> Overturned; 'Denied'/'Lost' -> Upheld; 'In review' -> Pending)", cnt["out"])
note(T, "Converted non-ISO appeal/decision dates to ISO (field-level count)", cnt["date"])
note(T, "Removed currency formatting from recovered_amount", cnt["money"])
n = len(rows)
rows = [r for r in rows if r["claim_id"] in claims]
note(T, "Removed orphan appeals (claim_id not in claims)", n - len(rows))
note(T, "Clean rows written", len(rows))
write("appeals.csv", rows, ["appeal_id", "denial_id", "claim_id", "appeal_date", "appeal_type", "outcome",
                            "decision_date", "recovered_amount", "outcome_note"])

# ---------------------------------------------------------------------------
# Cleaning log + data dictionary
# ---------------------------------------------------------------------------
lines = ["# Cleaning log", "",
         "Generated by `scripts/02_clean_data.py`. Every rule applied to the raw exports, with the number of rows "
         "(or fields, where noted) affected. Source: synthetic data from `scripts/01_generate_data.py`.", ""]
for table, items in log.items():
    lines += [f"## {table}", "", "| # | Rule | Rows affected |", "|---|---|---:|"]
    for i, (rule, n) in enumerate(items, 1):
        lines.append(f"| {i} | {rule} | {n:,} |")
    lines.append("")
(ROOT / "data" / "cleaning_log.md").write_text("\n".join(lines))

# machine-readable copy for the Excel Data_Quality sheet
with open(ROOT / "data" / "clean" / "_cleaning_log.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["table", "rule", "rows_affected"])
    for table, items in log.items():
        for rule, n in items:
            w.writerow([table, rule, n])

DICT = OrderedDict([
    ("claims.csv — one row per professional claim (grain: claim)", [
        ("claim_id", "text (PK)", "Claim identifier from the practice-management system"),
        ("patient_id", "text", "Synthetic patient identifier"),
        ("patient_age", "integer, nullable", "Age at date of service; NULL when DOB was missing or impossible"),
        ("service_date", "date", "Date of service (DOS)"),
        ("submission_date", "date", "Date the claim was first sent to the payer (self-pay: first statement date)"),
        ("payer_name", "text (FK payers)", "Primary payer, standardized to the payer master"),
        ("payer_type", "text", "Medicare, Medicaid, Medicare Advantage, Commercial, Self-pay"),
        ("department", "text", "Specialty / department that rendered the service"),
        ("provider_id", "text (FK providers)", "Rendering provider"),
        ("cpt_code", "text (FK cpt_codes)", "Primary CPT/HCPCS code on the claim"),
        ("cpt_category", "text", "Service category (E/M office visit, Procedures, Imaging, Lab, ...)"),
        ("place_of_service", "text", "CMS place-of-service code (11 office, 22 outpatient hospital, 24 ASC, 10 telehealth)"),
        ("billed_amount", "decimal", "Gross charge from the chargemaster (all lines on the claim)"),
        ("expected_amount", "decimal", "Expected / allowed amount under the payer contract (self-pay: charge less 40% self-pay discount)"),
        ("expected_imputed", "0/1", "1 when expected_amount was missing in the export and imputed during cleaning"),
        ("submission_count", "integer", "Times the claim was submitted (2+ = resubmitted or corrected claim)"),
        ("claim_status", "text", "Payer-side status as of 2026-11-30: Paid, Partially paid, Denied, Pending, Appealed, Written off"),
    ]),
    ("payments.csv — transaction ledger (grain: posted transaction)", [
        ("payment_id", "text (PK)", "Transaction identifier"),
        ("claim_id", "text (FK claims)", "Claim the transaction is posted to"),
        ("payment_date", "date", "Posting / remit date"),
        ("transaction_type", "text", "Insurance payment, Insurance denial (zero-pay remit), Patient payment, Write-off, Self-pay discount"),
        ("paid_amount", "decimal", "Cash received (insurance or patient)"),
        ("patient_responsibility", "decimal", "Amount the remit assigned to the patient (deductible, coinsurance, copay)"),
        ("contractual_adjustment", "decimal", "Charge minus allowed amount (CO-45) or self-pay discount"),
        ("writeoff_amount", "decimal", "Amount written off (see writeoff_reason)"),
        ("carc_code", "text, nullable", "Claim Adjustment Reason Code on the remit (denial code, CO-45, or PR-1/2/3)"),
        ("writeoff_reason", "text, nullable", "Timely filing; Denial - appeal upheld; Denial - not worked (aged); Bad debt - patient balance; Small balance"),
    ]),
    ("denials.csv — denial work queue (grain: denied claim)", [
        ("denial_id", "text (PK)", "Denial identifier"),
        ("claim_id", "text (FK claims)", "Denied claim"),
        ("denial_date", "date", "Date of the denial remit"),
        ("carc_code", "text (FK carc_codes)", "Standardized CARC, e.g. CO-197"),
        ("carc_description", "text", "Standard CARC description"),
        ("denied_amount", "decimal", "Expected revenue at stake: full expected amount (full denial) or the denied share of the payer portion (partial)"),
        ("denial_type", "text", "Full or Partial (line-level) denial"),
    ]),
    ("appeals.csv — corrected claims and appeals (grain: appeal)", [
        ("appeal_id", "text (PK)", "Appeal identifier"),
        ("denial_id", "text (FK denials)", "Denial being worked"),
        ("claim_id", "text (FK claims)", "Claim"),
        ("appeal_date", "date", "Date the corrected claim / appeal was sent"),
        ("appeal_type", "text", "Corrected claim (front-end/coding fixes) or Formal appeal (auth, medical necessity, timely filing)"),
        ("outcome", "text", "Overturned, Upheld, Pending"),
        ("decision_date", "date, nullable", "Payer decision date (NULL while pending)"),
        ("recovered_amount", "decimal, nullable", "Insurance payment received because of the appeal"),
        ("outcome_note", "text, nullable", "e.g. corrected claim denied CO-29 because it was sent after the filing limit"),
    ]),
    ("payers.csv — payer master", [
        ("payer_id", "text (PK)", "Payer key"), ("payer_name", "text", "Payer"),
        ("payer_type", "text", "Financial class"),
        ("timely_filing_days", "integer, nullable", "Filing limit in days from DOS (illustrative contract terms)"),
    ]),
    ("providers.csv — rendering providers", [
        ("provider_id", "text (PK)", "Provider key (no names: synthetic)"), ("department", "text", "Department"),
        ("credential", "text", "MD, DO, NP, PA-C, PsyD, LCSW"),
    ]),
    ("cpt_codes.csv — service reference", [
        ("cpt_code", "text (PK)", "CPT/HCPCS code"), ("cpt_description", "text", "Short description"),
        ("cpt_category", "text", "Reporting category"), ("chargemaster_price", "decimal", "List price"),
        ("prior_auth_list", "Y/N", "On the commercial/MA prior-authorization list in this scenario"),
    ]),
    ("carc_codes.csv — Claim Adjustment Reason Codes used", [
        ("carc_code", "text (PK)", "Group + reason code"), ("group_code", "text", "CO contractual obligation, PR patient responsibility"),
        ("carc_description", "text", "Standard description (abridged)"),
        ("denial_category", "text", "Root-cause bucket used in the analysis"),
        ("preventable", "Yes/No/n/a", "Whether the denial is generally preventable with front-end or billing controls"),
        ("typical_resolution", "text", "Corrected claim or formal appeal"),
    ]),
])
counts = {f: sum(1 for _ in open(CLEAN / f)) - 1 for f in
          ["claims.csv", "payments.csv", "denials.csv", "appeals.csv", "payers.csv", "providers.csv", "cpt_codes.csv",
           "carc_codes.csv"]}
lines = ["# Data dictionary", "",
         "All data is **synthetic**, generated by `scripts/01_generate_data.py` for a fictional physician group "
         "(Lakeside Medical Partners). Analysis as-of date: **2026-11-30**. Dates of service: 2025-01-01 to 2026-11-30.",
         "", "Clean tables live in `data/clean/`; raw exports (with the quality problems described in "
         "`data/cleaning_log.md`) live in `data/raw/`.", ""]
for title, cols in DICT.items():
    fname = title.split(" ")[0]
    lines += [f"## {title}", "", f"Rows (clean): {counts[fname]:,}", "", "| Column | Type | Meaning |", "|---|---|---|"]
    lines += [f"| `{c}` | {t} | {m} |" for c, t, m in cols]
    lines.append("")
lines += ["## Key metric definitions", "",
          "- **Net collection rate** = payments / expected (allowed) amount, for claims with DOS at least 120 days "
          "before the as-of date (so the cohort has had time to pay).",
          "- **Gross collection rate** = payments / billed charges (same cohort).",
          "- **Denial rate** = adjudicated insurance claims with a denial (full or partial) / adjudicated insurance claims.",
          "- **Clean claim (first-pass) rate** = adjudicated insurance claims paid on the first submission with no denial / adjudicated insurance claims.",
          "- **Days in A/R** = outstanding A/R / average daily expected charges for the last 90 days of service.",
          "- **A/R aging** buckets count days from date of service to 2026-11-30.", ""]
(ROOT / "data" / "data_dictionary.md").write_text("\n".join(lines))
print("clean:", counts)
