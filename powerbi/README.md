# Rebuilding the dashboard in Power BI Desktop

The live dashboard for this project (`docs/index.html`) is built in HTML/JavaScript so it can run on GitHub Pages without a license or a gateway. This guide shows how to rebuild the same model and report in Power BI Desktop. The `.pbix` file is not included because the project was built on macOS, where Power BI Desktop does not run. Everything below follows the SQL model in `sql/01_schema.sql` (view `v_claim_fact`) and the metric definitions in `sql/03_analysis.sql`, so a correct rebuild returns the same numbers as `sql/results/`.

All data is synthetic: Lakeside Medical Partners is a fictional multi-specialty physician group. Dates of service run from 2025-01-01 to 2026-11-30, and the analysis as-of date is **2026-11-30**.

---

## 1. Data source and refresh

Load the cleaned CSVs in `data/clean/` (claims, payments, denials, appeals, payers, providers, cpt_codes, carc_codes). These files already have every cleaning-log rule applied, so the Power BI numbers will reconcile exactly with the SQL results. Section 3 shows how to apply the same rules in Power Query when you start from `data/raw/` instead.

1. Create a text parameter `DataFolder` (Home > Manage Parameters), e.g. `C:\rcm\healthcare-revenue-cycle-analysis\data\clean\` (keep the trailing backslash).
2. Create one query per file using this pattern. Load `_cleaning_log.csv` only if you want a Data Quality page.

```m
// Query: Claims (same pattern for every table; change the file name and the type list)
let
    Files    = Folder.Files(DataFolder),
    Content  = Files{[Name = "claims.csv"]}[Content],
    Csv      = Csv.Document(Content, [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Csv, [PromoteAllScalars = true]),
    Typed    = Table.TransformColumnTypes(Promoted, {
        {"claim_id", type text}, {"patient_id", type text}, {"patient_age", Int64.Type},
        {"service_date", type date}, {"submission_date", type date},
        {"payer_name", type text}, {"payer_type", type text}, {"department", type text},
        {"provider_id", type text}, {"cpt_code", type text}, {"cpt_category", type text},
        {"place_of_service", type text},
        {"billed_amount", Currency.Type}, {"expected_amount", Currency.Type},
        {"expected_imputed", Int64.Type}, {"submission_count", Int64.Type}, {"claim_status", type text}
    }, "en-US")
in
    Typed
```

Typing notes: keep `cpt_code`, `place_of_service` and all IDs as **text** (auto-detection will turn `99213` and `11` into numbers). Use `Currency.Type` (fixed decimal) for amounts and `type date` (not date/time) for every date column, otherwise the relationship to the Date table will not match. Pass `"en-US"` as the culture so ISO dates and decimal points parse the same on any machine.

Refresh: drop new extracts into the folder and click Refresh. To publish, point `DataFolder` at a SharePoint/OneDrive folder (use `SharePoint.Files` instead of `Folder.Files`) or configure an on-premises gateway for a local path.

---

## 2. Star schema

| Table | Role | Grain / key | Rows (clean) |
|---|---|---|---:|
| Claims | Fact | one row per claim, `claim_id` | 20,578 |
| Payments | Fact | one posted transaction, `payment_id` | 34,049 |
| Denials | Fact | one denied claim, `denial_id` (one denial per claim in this data) | 1,673 |
| Appeals | Fact | one appeal, `appeal_id` (one appeal per denial in this data) | 758 |
| Payers | Dimension | `payer_name` (also `payer_id`) | 8 |
| Providers | Dimension | `provider_id` | 16 |
| CPT Codes | Dimension | `cpt_code` | 29 |
| CARC Codes | Dimension | `carc_code` | 12 |
| Date | Dimension | `Date`, marked as date table | 2025-01-01 .. 2026-12-31 |

### Relationships

| From (many side) | To (one side) | Cardinality | Cross-filter | Active |
|---|---|---|---|---|
| Claims[payer_name] | Payers[payer_name] | many-to-one | Single | Yes |
| Claims[provider_id] | Providers[provider_id] | many-to-one | Single | Yes |
| Claims[cpt_code] | CPT Codes[cpt_code] | many-to-one | Single | Yes |
| Claims[service_date] | Date[Date] | many-to-one | Single | **Yes** |
| Payments[claim_id] | Claims[claim_id] | many-to-one | Single | Yes |
| Payments[payment_date] | Date[Date] | many-to-one | Single | **No (inactive)** |
| Denials[claim_id] | Claims[claim_id] | many-to-one | Single | Yes |
| Denials[carc_code] | CARC Codes[carc_code] | many-to-one | Single | Yes |
| Appeals[denial_id] | Denials[denial_id] | many-to-one | Single | Yes |

Design notes:

- **Claims is the hub.** Every slicer (payer, payer type, department, service period) filters Claims, and Claims filters Payments, Denials and Appeals (Claims > Denials > Appeals). Do not also relate Appeals[claim_id] to Claims; that creates a second filter path and Power BI will mark one of them inactive.
- Power BI auto-detects Claims-Denials and Denials-Appeals as **one-to-one, both directions** because the keys happen to be unique. Change both to many-to-one, single direction, so filters only flow from Claims outward and a CARC selection never filters claims unintentionally.
- **Why the Date table relates to service date (active) and payment date (inactive).** Nearly every RCM ratio here is a cohort measure by date of service: collection rate, denial rate, first-pass rate and appeal outcomes all ask "what happened to the claims we produced in this period". The one exception is cash posted by month (the charges-vs-payments trend), which needs the posting date. Payments is already reachable from Date through Claims, so a second active path is not allowed. The payment-date relationship is created inactive and switched on inside a single measure with `USERELATIONSHIP`, while `CROSSFILTER(..., None)` turns off the service-date path for that measure (see `Payments Posted`). The alternative is a second role-playing "Posting Date" table; it works too but doubles the date slicers a user has to understand.
- Department exists on Claims (standardized during cleaning) and on Providers. Use Claims[department] for slicers and axes; it is equivalent because each provider belongs to one department.
- Relate CARC Codes to Denials only. Payments[carc_code] also holds CO-45 and PR-1/2/3 adjustment codes, which are not denials; if you want them, add a second inactive relationship.

### Date table (DAX calculated table)

```dax
Date =
ADDCOLUMNS (
    CALENDAR ( DATE ( 2025, 1, 1 ), DATE ( 2026, 12, 31 ) ),
    "Year", YEAR ( [Date] ),
    "Quarter", "Q" & QUARTER ( [Date] ),
    "Year Quarter", YEAR ( [Date] ) & "-Q" & QUARTER ( [Date] ),
    "Month", FORMAT ( [Date], "yyyy-mm" ),
    "Month Start", DATE ( YEAR ( [Date] ), MONTH ( [Date] ), 1 ),
    "Month Number", MONTH ( [Date] )
)
```

Mark it as a date table (Table tools > Mark as date table > `Date`). Sort `Month` by `Month Start`.

---

## 3. Power Query cleaning (when starting from `data/raw/`)

The Python script `scripts/02_clean_data.py` is the reference implementation, and `data/cleaning_log.md` lists every rule with row counts. The table below maps each rule to a Power Query step. Order matters: remove exact duplicates first, standardize text, then remove near-duplicates.

| Cleaning-log rule | Power Query step |
|---|---|
| Exact duplicate rows (claims 226, payments 408, denials 16, appeals 7) | `Table.Distinct(Promoted)` immediately after promoting headers, before any trimming |
| Leading/trailing whitespace | `Text.Trim(Text.Clean(_))` over every text column |
| Payer aliases/casing ('UHC', ' bcbs ') | Normalized key + merge to a `PayerAlias` table (below) |
| Missing or mis-cased payer_type | Replace with Payers[payer_type] via a merge on the standardized payer_name |
| Department aliases ('Ortho', 'BH', 'GI') and claim_status variants ('PAID', 'Write off', 'In process') | Same alias-table merge pattern as payers |
| place_of_service labels ('11 - Office') | `Text.Start(Text.Select(_, {"0".."9"}), 2)` |
| Missing cpt_category | Merge to CPT Codes, take `cpt_category` when blank |
| Mixed date formats (ISO, MM/DD/YYYY, DD-Mon-YYYY) | `ParseDate` function with explicit formats and `en-US` culture |
| Currency text ('$1,900.00') | `ParseAmount` function |
| Negative billed_amount, negative patient payments (sign errors) | `Number.Abs` |
| Impossible age (> 110 or DOB in the future), missing DOB | `AgeAtService` returns null; then remove `patient_dob` (minimum-necessary PHI) |
| Near-duplicate claims (same claim_id, different formatting) | Add index, buffer, `Table.Distinct(..., {"claim_id"})` keeps the first |
| Blank amount fields on payments | `Table.ReplaceValue(..., null, 0, ...)` on the four amount columns |
| Orphan payments/denials/appeals | Inner merge to Claims (or Denials) on the key |
| Payment date before service date (year keyed one year early) | Merge service_date, `Date.AddYears([payment_date], 1)` when earlier |
| CARC formats ('CO197', 'co-197', '197') | `NormCarc` function; bare numbers default to group CO |
| Free-text denial descriptions | Replace with CARC Codes[carc_description] via merge |
| Missing CARC on denial remits | Merge Denials on claim_id, fill where `transaction_type = "Insurance denial"` |
| Appeal outcome labels ('Won', 'Lost', 'In review') | Alias-table merge: Won > Overturned, Denied/Lost > Upheld, In review > Pending |
| Missing expected_amount (rules 19-21) | Paid claims: insurance paid + patient responsibility from the remit; self-pay: billed less the posted self-pay discount; otherwise billed x median allowed ratio for the same payer and CPT category (`Table.Group` with `List.Median`), flagged `expected_imputed = 1` |

### Helper functions (create each as its own blank query)

```m
// NormKey: lower-case, keep letters and digits only, so 'United Health Care', ' UHC ' and 'uhc' compare cleanly
(t as nullable text) as nullable text =>
    if t = null then null else Text.Select(Text.Lower(t), {"a".."z", "0".."9"})
```

```m
// ParseDate: the raw exports mix 2025-01-02, 01/02/2025 and 02-Jan-2025
(t as nullable text) as nullable date =>
    if t = null or t = "" then null
    else try Date.FromText(t, [Format = "yyyy-MM-dd", Culture = "en-US"])
    otherwise try Date.FromText(t, [Format = "MM/dd/yyyy", Culture = "en-US"])
    otherwise try Date.FromText(t, [Format = "dd-MMM-yyyy", Culture = "en-US"])
    otherwise null
```

```m
// ParseAmount: '$1,900.00' -> 1900.00 ; blank -> null
(t as nullable text) as nullable number =>
    if t = null or Text.Trim(t) = "" then null
    else Number.FromText(Text.Remove(t, {"$", ",", " "}), "en-US")
```

```m
// AgeAtService: completed years at date of service; impossible values become null
(dob as nullable date, dos as nullable date) as nullable number =>
    if dob = null or dos = null then null
    else
        let
            age = Date.Year(dos) - Date.Year(dob)
                  - (if Date.Month(dos) * 100 + Date.Day(dos) < Date.Month(dob) * 100 + Date.Day(dob) then 1 else 0)
        in
            if age < 0 or age > 110 then null else age
```

```m
// NormCarc: 'CO197', 'co-197', '197' -> 'CO-197'
(t as nullable text) as nullable text =>
    if t = null or Text.Trim(t) = "" then null
    else
        let
            u     = Text.Upper(Text.Select(t, {"A".."Z", "a".."z", "0".."9"})),
            grp   = if Text.StartsWith(u, "CO") or Text.StartsWith(u, "PR") then Text.Start(u, 2) else "CO",
            digits = Text.Select(u, {"0".."9"})
        in
            grp & "-" & digits
```

### Payer alias table and merge

Every canonical payer name is added as its own alias, so casing, spacing and punctuation variants ('MEDICARE', 'Self Pay', 'united health care') resolve through the normalized key without being listed.

```m
// Query: PayerAlias (not loaded to the model)
let
    Aliases = #table(type table [alias = text, payer_name = text], {
        {"Medicare Part B", "Medicare"},           {"State Medicaid", "Medicaid"},
        {"Humana MA", "Humana Medicare Advantage"}, {"Humana Medicare Adv.", "Humana Medicare Advantage"},
        {"Blue Cross Blue Shield", "BCBS"},        {"BlueCross BlueShield", "BCBS"},
        {"Aetna Inc.", "Aetna"},                   {"UHC", "UnitedHealthcare"},
        {"Cigna Healthcare", "Cigna"}
    }),
    Canonical = Table.AddColumn(Table.SelectColumns(Payers, {"payer_name"}), "alias", each [payer_name], type text),
    AllNames  = Table.Combine({Aliases, Canonical}),
    Keyed     = Table.AddColumn(AllNames, "alias_key", each NormKey([alias]), type text),
    Result    = Table.Distinct(Table.SelectColumns(Keyed, {"alias_key", "payer_name"}))
in
    Result
```

```m
// Steps inside the raw Claims query
Deduped   = Table.Distinct(Promoted),
TextCols  = Table.ColumnNames(Deduped),
Trimmed   = Table.TransformColumns(Deduped,
                List.Transform(TextCols, (c) => {c, each if _ = null then null else Text.Trim(Text.Clean(_)), type nullable text})),
WithKey   = Table.AddColumn(Trimmed, "payer_key", each NormKey([payer_name]), type text),
Merged    = Table.NestedJoin(WithKey, {"payer_key"}, PayerAlias, {"alias_key"}, "alias", JoinKind.LeftOuter),
Expanded  = Table.ExpandTableColumn(Merged, "alias", {"payer_name"}, {"payer_std"}),
PayerStd  = Table.RenameColumns(Table.RemoveColumns(Expanded, {"payer_name", "payer_key"}), {{"payer_std", "payer_name"}}),
Dates     = Table.TransformColumns(PayerStd, {{"service_date", ParseDate, type date}, {"submission_date", ParseDate, type date}}),
Amounts   = Table.TransformColumns(Dates, {{"billed_amount", each Number.Abs(ParseAmount(_)), Currency.Type},
                                           {"expected_amount", ParseAmount, Currency.Type}}),
Dob       = Table.TransformColumns(Amounts, {{"patient_dob", ParseDate, type date}}),
Age       = Table.AddColumn(Dob, "patient_age", each AgeAtService([patient_dob], [service_date]), Int64.Type),
NoDob     = Table.RemoveColumns(Age, {"patient_dob"}),
Indexed   = Table.AddIndexColumn(NoDob, "row_index", 1, 1, Int64.Type),
Buffered  = Table.Buffer(Table.Sort(Indexed, {{"row_index", Order.Ascending}})),
NearDedup = Table.RemoveColumns(Table.Distinct(Buffered, {"claim_id"}), {"row_index"})
```

Add a validation query `UnmappedPayers = Table.SelectRows(Expanded, each [payer_std] = null)` and expect zero rows; the Python script stops on an unmapped payer for the same reason. A second check, `Table.SelectRows(NearDedup, each [submission_date] < [service_date])`, should also return zero rows (rule 18).

For `transaction_type` casing on Payments, sentence case is enough: `Text.Upper(Text.Start(_, 1)) & Text.Lower(Text.Middle(_, 1))` turns 'INSURANCE PAYMENT' into 'Insurance payment' and 'WRITE-OFF' into 'Write-off'. Do not use `Text.Proper`, which produces 'Insurance Payment'.

---

## 4. Calculated columns on Claims

These mirror `v_claim_fact` column for column. They are written in DAX so the logic sits next to the measures and is easy to audit. Because Claims is on the one side of its relationship to Payments (unique `claim_id`), the `CALCULATE` context transition in these columns depends only on the key, so the columns do not create circular dependencies. At much larger volumes, move the payment rollups into Power Query (`Table.Group` on Payments by `claim_id`, then merge) to keep model size and refresh time down.

```dax
// Payment rollups
Insurance Paid    = CALCULATE ( SUM ( Payments[paid_amount] ), Payments[transaction_type] = "Insurance payment" ) + 0
Patient Paid      = CALCULATE ( SUM ( Payments[paid_amount] ), Payments[transaction_type] = "Patient payment" ) + 0
Total Paid        = Claims[Insurance Paid] + Claims[Patient Paid]
Patient Resp      = CALCULATE ( SUM ( Payments[patient_responsibility] ) ) + 0
Writeoff Total    = CALCULATE ( SUM ( Payments[writeoff_amount] ) ) + 0
Patient Writeoff  = CALCULATE ( SUM ( Payments[writeoff_amount] ),
                        Payments[writeoff_reason] IN { "Bad debt - patient balance", "Small balance" } ) + 0
TF Writeoff       = CALCULATE ( SUM ( Payments[writeoff_amount] ), Payments[writeoff_reason] = "Timely filing" ) + 0
First Remit Date  = CALCULATE ( MIN ( Payments[payment_date] ),
                        Payments[transaction_type] IN { "Insurance payment", "Insurance denial" } )
First Ins Payment Date = CALCULATE ( MIN ( Payments[payment_date] ),
                        Payments[transaction_type] = "Insurance payment", Payments[paid_amount] > 0 )

// Denial and appeal attributes (one denial per claim, one appeal per denial)
Is Denied      = IF ( COUNTROWS ( RELATEDTABLE ( Denials ) ) > 0, 1, 0 )
Denial Code    = MAXX ( RELATEDTABLE ( Denials ), Denials[carc_code] )
Denial Date    = MAXX ( RELATEDTABLE ( Denials ), Denials[denial_date] )
Denied Amount  = SUMX ( RELATEDTABLE ( Denials ), Denials[denied_amount] ) + 0
Appealed       = COUNTROWS ( RELATEDTABLE ( Appeals ) ) + 0
Overturned     = IF ( CALCULATE ( COUNTROWS ( Appeals ), Appeals[outcome] = "Overturned" ) > 0, 1, 0 )
Upheld         = IF ( CALCULATE ( COUNTROWS ( Appeals ), Appeals[outcome] = "Upheld" ) > 0, 1, 0 )
Appeal Pending = IF ( CALCULATE ( COUNTROWS ( Appeals ), Appeals[outcome] = "Pending" ) > 0, 1, 0 )

// Status flags
Is Adjudicated = IF ( Claims[payer_type] <> "Self-pay" && NOT ISBLANK ( Claims[First Remit Date] ), 1, 0 )
Is First Pass  = IF ( Claims[Is Adjudicated] = 1 && Claims[Is Denied] = 0 && Claims[submission_count] = 1, 1, 0 )

// Timing (days)
Charge Lag Days  = DATEDIFF ( Claims[service_date], Claims[submission_date], DAY )
Days To Payment  = IF ( ISBLANK ( Claims[First Ins Payment Date] ), BLANK (),
                        DATEDIFF ( Claims[submission_date], Claims[First Ins Payment Date], DAY ) )

// Balances as of 2026-11-30
Insurance Balance =
IF ( Claims[payer_type] = "Self-pay", 0,
     MAX ( 0, ROUND ( Claims[expected_amount] - Claims[Insurance Paid] - Claims[Patient Resp]
                      - ( Claims[Writeoff Total] - Claims[Patient Writeoff] ), 2 ) ) )

Patient Balance =
IF ( Claims[payer_type] = "Self-pay",
     MAX ( 0, ROUND ( Claims[expected_amount] - Claims[Patient Paid] - Claims[Patient Writeoff], 2 ) ),
     MAX ( 0, ROUND ( Claims[Patient Resp] - Claims[Patient Paid] - Claims[Patient Writeoff], 2 ) ) )

// Aging and cohort (as-of constant; keep in step with the [As Of Date] measure)
Age Days  = VAR AsOf = DATE ( 2026, 11, 30 ) RETURN DATEDIFF ( Claims[service_date], AsOf, DAY )
AR Bucket = SWITCH ( TRUE (),
                Claims[Age Days] <= 30, "0-30",
                Claims[Age Days] <= 60, "31-60",
                Claims[Age Days] <= 90, "61-90",
                Claims[Age Days] <= 120, "91-120",
                "120+" )
AR Bucket Sort = SWITCH ( Claims[AR Bucket], "0-30", 1, "31-60", 2, "61-90", 3, "91-120", 4, 5 )
Is Mature = VAR AsOf = DATE ( 2026, 11, 30 ) RETURN IF ( Claims[service_date] <= AsOf - 120, 1, 0 )
```

Sort `AR Bucket` by `AR Bucket Sort`. The mature cohort is DOS on or before 2026-08-02. In production, replace the constant with a one-row `Parameters` table loaded from Power Query and read it with `MAX ( Parameters[as_of_date] )` in both the columns and the measure.

---

## 5. DAX measures

Put these in a dedicated `_Measures` table with display folders (Volume, Collections, Denials, A/R, Appeals, Payer Scorecard). Format rates as percentages with one decimal and dollars as currency with no decimals.

```dax
As Of Date = DATE ( 2026, 11, 30 )

// ---- Volume and cash
Billed Charges         = SUM ( Claims[billed_amount] )
Net Charges (Expected) = SUM ( Claims[expected_amount] )
Total Payments         = SUM ( Claims[Total Paid] )          // cash on the claims in context (by DOS)
Insurance Payments     = SUM ( Claims[Insurance Paid] )
Patient Payments       = SUM ( Claims[Patient Paid] )

Payments Posted =                                            // cash by posting date, for the monthly trend
CALCULATE (
    SUM ( Payments[paid_amount] ),
    USERELATIONSHIP ( Payments[payment_date], 'Date'[Date] ),
    CROSSFILTER ( Claims[service_date], 'Date'[Date], None )
)

// ---- Collections (mature cohort: DOS at least 120 days before the as-of date)
Net Collection Rate =
VAR Paid     = CALCULATE ( [Total Payments], Claims[Is Mature] = 1 )
VAR Expected = CALCULATE ( [Net Charges (Expected)], Claims[Is Mature] = 1 )
RETURN DIVIDE ( Paid, Expected )

Gross Collection Rate =
VAR Paid   = CALCULATE ( [Total Payments], Claims[Is Mature] = 1 )
VAR Billed = CALCULATE ( [Billed Charges], Claims[Is Mature] = 1 )
RETURN DIVIDE ( Paid, Billed )

// ---- Denials (insurance claims with a first remit; self-pay is excluded by Is Adjudicated)
Adjudicated Claims    = SUM ( Claims[Is Adjudicated] )
Denied Claims         = SUM ( Claims[Is Denied] )
Denial Rate           = DIVIDE ( [Denied Claims], [Adjudicated Claims] )
First-Pass Claims     = SUM ( Claims[Is First Pass] )
Clean Claim Rate      = DIVIDE ( [First-Pass Claims], [Adjudicated Claims] )
Denied $              = SUM ( Denials[denied_amount] )

Front-End Denial Rate =                                      // registration / eligibility codes
DIVIDE (
    CALCULATE ( [Denied Claims], Claims[Denial Code] IN { "CO-16", "CO-22", "CO-27" } ),
    [Adjudicated Claims]
)

Prior-Auth Denial Rate =
DIVIDE ( CALCULATE ( [Denied Claims], Claims[Denial Code] = "CO-197" ), [Adjudicated Claims] )

// ---- A/R (as-of measures: balances are a 2026-11-30 snapshot, so the period slicer is ignored)
Insurance A/R   = CALCULATE ( SUM ( Claims[Insurance Balance] ), REMOVEFILTERS ( 'Date' ) )
Patient A/R     = CALCULATE ( SUM ( Claims[Patient Balance] ), REMOVEFILTERS ( 'Date' ) )
Outstanding A/R = [Insurance A/R] + [Patient A/R]
A/R Over 90     = CALCULATE ( [Outstanding A/R], Claims[Age Days] > 90 )
% A/R Over 90   = DIVIDE ( [A/R Over 90], [Outstanding A/R] )

Days in A/R =
VAR AsOf     = [As Of Date]
VAR AR       = [Outstanding A/R]
VAR Last90Expected =
    CALCULATE (
        [Net Charges (Expected)],
        REMOVEFILTERS ( 'Date' ),
        'Date'[Date] >= AsOf - 89,
        'Date'[Date] <= AsOf
    )
VAR AvgDaily = DIVIDE ( Last90Expected, 90 )
RETURN DIVIDE ( AR, AvgDaily )

Avg Days to Payment = AVERAGE ( Claims[Days To Payment] )   // submission to first insurance payment

// ---- Appeals and recovery
Denials Worked        = CALCULATE ( SUM ( Claims[Appealed] ), Claims[Is Denied] = 1 )
Appeals Worked Rate   = DIVIDE ( [Denials Worked], [Denied Claims] )
Appeals Overturned    = SUM ( Claims[Overturned] )
Appeals Upheld        = SUM ( Claims[Upheld] )
Appeals Pending       = SUM ( Claims[Appeal Pending] )
Overturn Rate         = DIVIDE ( [Appeals Overturned], [Appeals Overturned] + [Appeals Upheld] )   // of decided appeals
Recovered $           = SUM ( Appeals[recovered_amount] )
Denied $ Never Worked = CALCULATE ( [Denied $], Claims[Appealed] = 0 )
Timely Filing Write-offs = SUM ( Claims[TF Writeoff] )
```

Why the denial-code measures filter `Claims[Denial Code]` rather than `'CARC Codes'[carc_code]`: the CARC dimension filters Denials, and with single-direction relationships that filter never reaches Claims, so `[Adjudicated Claims]` would be unaffected and `[Denied Claims]` would ignore it. The calculated column keeps numerator and denominator on the same table.

Why `REMOVEFILTERS ( 'Date' )` on the A/R measures: the balances describe what is open on 2026-11-30. Filtering them by a service period would show "A/R for claims produced in Q2", not "A/R at the end of Q2", which is a different (and usually misleading) number. Payer, payer type and department slicers still apply, so Days in A/R by payer or department works. For true period-end A/R you would need a monthly A/R snapshot table, which this dataset does not include.

### Payer composite rank (scorecard)

Ranks follow `q20_payer_scorecard`: lower denial rate, faster payment, higher NCR and a smaller share of insurance A/R over 90 days rank better; the overall rank is the rank of the summed component ranks. Self-pay is excluded.

```dax
Insurance A/R Over 90 % =
DIVIDE ( CALCULATE ( [Insurance A/R], Claims[Age Days] > 90 ), [Insurance A/R] )

Rank Denial Rate =
VAR InsurancePayers =
    FILTER ( ALLSELECTED ( Payers[payer_name], Payers[payer_type] ), Payers[payer_type] <> "Self-pay" )
RETURN
    IF ( HASONEVALUE ( Payers[payer_name] ) && SELECTEDVALUE ( Payers[payer_type] ) <> "Self-pay",
         RANKX ( InsurancePayers, [Denial Rate], , ASC, Skip ) )

Rank Days to Payment =
VAR InsurancePayers =
    FILTER ( ALLSELECTED ( Payers[payer_name], Payers[payer_type] ), Payers[payer_type] <> "Self-pay" )
RETURN
    IF ( HASONEVALUE ( Payers[payer_name] ) && SELECTEDVALUE ( Payers[payer_type] ) <> "Self-pay",
         RANKX ( InsurancePayers, [Avg Days to Payment], , ASC, Skip ) )

Rank NCR =
VAR InsurancePayers =
    FILTER ( ALLSELECTED ( Payers[payer_name], Payers[payer_type] ), Payers[payer_type] <> "Self-pay" )
RETURN
    IF ( HASONEVALUE ( Payers[payer_name] ) && SELECTEDVALUE ( Payers[payer_type] ) <> "Self-pay",
         RANKX ( InsurancePayers, [Net Collection Rate], , DESC, Skip ) )

Rank Aged A/R =
VAR InsurancePayers =
    FILTER ( ALLSELECTED ( Payers[payer_name], Payers[payer_type] ), Payers[payer_type] <> "Self-pay" )
RETURN
    IF ( HASONEVALUE ( Payers[payer_name] ) && SELECTEDVALUE ( Payers[payer_type] ) <> "Self-pay",
         RANKX ( InsurancePayers, [Insurance A/R Over 90 %], , ASC, Skip ) )

Payer Composite Score = [Rank Denial Rate] + [Rank Days to Payment] + [Rank NCR] + [Rank Aged A/R]

Payer Overall Rank =
VAR InsurancePayers =
    FILTER ( ALLSELECTED ( Payers[payer_name], Payers[payer_type] ), Payers[payer_type] <> "Self-pay" )
RETURN
    IF ( HASONEVALUE ( Payers[payer_name] ) && SELECTEDVALUE ( Payers[payer_type] ) <> "Self-pay",
         RANKX ( InsurancePayers, [Payer Composite Score], , ASC, Skip ) )
```

`Skip` matches SQL `RANK()` (ties share a rank and the next rank is skipped). `ALLSELECTED` keeps slicer selections, so the ranks recompute among the payers a user has left in view.

### Benchmark reference values

The dashboard draws reference lines at common industry rules of thumb. They are not quotes from a specific source, and the tooltips and subtitles should say so.

```dax
Target NCR         = 0.95    // net collection rate at or above 95%
Target Denial Rate = 0.05    // denial rate at or below 5-10%; the chart line is drawn at 5%
Target Clean Claim = 0.90    // clean-claim (first-pass) rate at or above 90%
Target Days in A/R = 45      // days in A/R under roughly 40-50
```

---

## 6. Report pages and visuals

Canvas 1280 x 720. Put the same slicer panel on every page and sync it (View > Sync slicers):

- **Payer type**: Payers[payer_type], dropdown, multi-select.
- **Department**: Claims[department], dropdown.
- **Service period**: Date[Year] and Date[Year Quarter] as a hierarchy slicer. Label it "Date of service" so users know it filters production cohorts, not posting dates.

The A/R cards and the A/R aging chart deliberately ignore the period slicer (see `REMOVEFILTERS` above). Add a small text box beside them: "As of 30 Nov 2026; not filtered by service period."

### Page 1: Overview

| Visual | Fields | Notes |
|---|---|---|
| KPI card (hero, larger) | Net Collection Rate | Reference label: Target NCR. Subtitle: "Payments / expected, claims with DOS 120+ days old" |
| KPI cards | Denial Rate, Clean Claim Rate, Days in A/R, Outstanding A/R, Total Payments | Conditional font color vs the target measures |
| Line chart | Axis Date[Month Start]; values Net Charges (Expected), Payments Posted | Net charges by month of service, payments by month posted. Note in the subtitle that the two series use different dates |
| Clustered bar | Axis Payers[payer_name]; value Denial Rate; sort descending | Analytics pane > Constant line at 0.05, labelled "5% rule of thumb". Visual-level filter payer_type is not Self-pay |
| Line chart | Axis Date[Month Start]; values Denial Rate, Prior-Auth Denial Rate | Visual filter: Date[Date] before 2026-11-01 (November 2026 is not yet adjudicated) |

### Page 2: Denials

| Visual | Fields | Notes |
|---|---|---|
| Bar chart | Axis CARC Codes[carc_code] (tooltip carc_description, denial_category); value Denied $ | Sorted descending; color by CARC Codes[preventable] |
| Bar chart | Axis Claims[department]; value Front-End Denial Rate | CO-16, CO-22 and CO-27 only; subtitle lists the codes |
| Matrix | Rows CPT Codes[cpt_category]; values Adjudicated Claims, Denial Rate, Denied $ | Data bars on Denied $ |
| Cards | Denied $, Front-End Denial Rate, Prior-Auth Denial Rate | |

### Page 3: A/R and cash velocity

| Visual | Fields | Notes |
|---|---|---|
| Stacked column | Axis Claims[AR Bucket] (sorted by AR Bucket Sort); values Insurance A/R, Patient A/R | Aging counts days from DOS to 2026-11-30 |
| Cards | Outstanding A/R, A/R Over 90, % A/R Over 90, Days in A/R | As-of measures |
| Bar chart | Axis Payers[payer_name]; value Avg Days to Payment | Sorted descending; excludes Self-pay |
| Table | Payer, Timely Filing Write-offs, Claims[department] | Timely-filing write-offs by payer and department |

### Page 4: Appeals and recovery

| Visual | Fields | Notes |
|---|---|---|
| Funnel (or horizontal bar in funnel order) | Denied Claims, Denials Worked, Appeals Overturned + Appeals Upheld (decided), Appeals Overturned | Build with a small disconnected "Stage" table and a `SWITCH` measure, or use four bars in fixed order |
| Cards | Appeals Worked Rate, Overturn Rate, Recovered $, Denied $ Never Worked | |
| Bar chart | Axis Claims[Denial Code]; values Appeals Worked Rate, Overturn Rate | Which denial types are worth working |

A funnel stage measure, if you prefer the native funnel visual:

```dax
Appeal Funnel Value =
SWITCH (
    SELECTEDVALUE ( 'Funnel Stage'[Stage] ),
    "1 Denied", [Denied Claims],
    "2 Worked", [Denials Worked],
    "3 Decided", [Appeals Overturned] + [Appeals Upheld],
    "4 Overturned", [Appeals Overturned]
)
```

### Page 5: Payer scorecard

Matrix with rows Payers[payer_name] (visual filter: payer_type is not Self-pay) and columns: Net Charges (Expected), Total Payments, Net Collection Rate, Denial Rate, Avg Days to Payment, Insurance A/R, Insurance A/R Over 90 %, Recovered $, Payer Overall Rank. Sort by Payer Overall Rank ascending.

Conditional formatting (Format > Cell elements):

- Net Collection Rate: background rules, green at or above Target NCR, amber 0.90 to 0.95, red below 0.90.
- Denial Rate: green at or below 0.05, amber 0.05 to 0.10, red above 0.10.
- Avg Days to Payment and Insurance A/R Over 90 %: diverging color scale, lower is better.
- Payer Overall Rank: icon set or data bars (rank 1 = best).

Show the four component ranks in the tooltip so a reviewer can see why a payer lands where it does.

---

## 7. Reconciliation checklist

After the first refresh, compare against `sql/results/`:

- Row counts match the data dictionary (Claims 20,578; Payments 34,049; Denials 1,673; Appeals 758).
- With no slicers: Net Collection Rate and Gross Collection Rate equal the first row of `q02_collection_rates.csv`; Denial Rate and Clean Claim Rate equal `q04_first_pass_and_denial_rate.csv`; Outstanding A/R and Days in A/R equal `q12_days_in_ar.csv`.
- A/R by bucket and payer equals `q13_ar_aging_by_payer.csv`; the scorecard ranks equal `q20_payer_scorecard.csv`.
- Payments Posted by month equals the `payments` column of `q14_monthly_charges_vs_payments.csv`. If it instead matches cash by month of service, the `CROSSFILTER` line is missing.
