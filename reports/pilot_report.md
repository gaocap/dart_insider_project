# DART Insider Pipeline — Pilot Report

**Pilot quarter:** 2025 Q4 (2025-10-01 → 2025-12-31)
**Run date:** 2026-05-26
**Status:** Phases 1-7 complete on pilot quarter. **PAUSED for scaling approval.**

---

## Headline result

For 2025 Q4 alone we produced a **13,740-row event-level panel** from
**6,211 distinct DART filings** across 1,540 unique corporations, with
transaction-level detail (date, reason, shares before/changed/after, price)
on the 10,947 insider-ownership events and filing-level snapshot detail
on the 2,793 5%-rule major-holding events. Manual-review rate is 4.0%.

Smart Insider for the same quarter would have given us at most ~2,000-3,000
events with crude 4-letter codes, no per-transaction date for many rows,
no per-row price, and Korean filer-name transliteration only.

The pilot proves the pipeline works end-to-end. Recommend scaling
to 2016 Q1 → present.

---

## Phase 1 — Smart Insider audit

### Existing dataset

`/Users/alinasu/Desktop/GAO Claude/2 Decade run/decade_events_for_pricing.csv`

| Metric | Value |
|---|---|
| Rows | 73,364 |
| Date range (Announced) | 2015-11-27 → 2026-04-30 |
| Date range (Transacted) | 2001-02-03 → 2026-04-30 |
| Unique YF symbols | 2,484 |
| Columns | 24 |

Supporting: `price_panel.parquet` (5.69 M OHLCV rows, 2,484 symbols),
`benchmarks.parquet` (KOSPI / KOSDAQ daily closes).

### Most material Smart Insider gaps

| Field | Null count | Null % | Why it hurts |
|---|---:|---:|---|
| Job Title | 38,719 | **52.8%** | Can't separate CEO buy from junior officer buy on half the data |
| Buy Score | 51,159 | 69.8% | Proprietary score absent on most rows |
| Sell Score | 62,056 | 84.6% | Same |
| % Change | 16,330 | 22.3% | Magnitude features degraded |
| Direction = 'Other' | 32,433 | 44.2% | Buy/sell sign ambiguous |
| Holding | 2,195 | 3.0% | Minor |

### Granularity gaps (no nulls — just missing data the file doesn't carry)

1. Transaction Type is a 4-letter alphabet (`Buy`/`Sell`/`Awar`/`Exer`/`Subs`/
   `Tr.i`/`Gftd`/`Sp-x`/`Div.`/`Cbuy`/`Tr.o`/`Surr`/`M.Buy`/...). Open-market
   purchases share the bucket with stock dividends, RSU grants, option
   exercises, gifts, and inherited shares. Any "insider buying" signal built
   without re-bucketing this column is partially noise.
2. No raw Korean role text — `대표이사` / `사외이사` / `최대주주` / `특수관계인` collapse
   into translated English summaries.
3. No relationship-to-company taxonomy — controlling shareholder, founding
   family, related party, affiliate, outside director all read as "Director /
   Senior Officer / Executive."
4. No before/after ownership pair — only post-trade `Holding`.
5. No transaction purpose / reason text.
6. No filing-source link (`rcept_no`, DART URL).
7. No correction/amendment flag.

### Smart Insider field → DART field crosswalk

Full machine-readable table at
`data/processed/smart_insider_vs_dart_comparison.csv`.

| Smart Insider field | Limitation | DART field | Improvement |
|---|---|---|---|
| `Transaction Type` (4-letter) | Lumps open-market with awards / exercises | `txn_reason_raw` + `txn_reason_code` from raw XML; `transaction_purpose` from majorstock | 17 distinct semantic reasons in Q4 sample |
| `Direction` (44% 'Other') | Buy/sell ambiguous on 32k rows | `buy_sell_indicator` derived from reason code | 5.7% 'other' (vs 44%) — see below |
| `Job Title` (53% null) | Half the data has no title | `position_title_raw` + `standardized_role` (taxonomy backstop) | 77% standardized role coverage |
| `Transaction By` | Latin transliteration only | `filer_name_kr` + `filer_name_hanja_latin` + `filer_id_partial` (DOB) | Exact name + DOB for entity resolution |
| `Exec Status` (4 levels) | Coarse | `registration_status_code` + `major_shareholder_code` + role text | Registered vs unregistered + 5%/10%/controlling distinction |
| `Holding` (snapshot only) | No before/after | `shares_before` + `shares_changed` + `shares_after` + `ownership_change_pct` | Explicit pair |
| `Buy/Sell Score` (70-85% null) | Proprietary, sparse | (not in DART) | Build transparent composite |
| `Maiden` | Name-string based | Derive from exact KR-name DART history | Reproducible |
| `event_id` (SI internal) | No external link | `rcept_no` + `source_link` | Direct audit trail |
| (not in SI) | — | `corp_code` | Joins to DART corp master |
| (not in SI) | — | `correction_flag` (200 filings in Q4) | Filter to original-only |
| (not in SI) | — | `transaction_price` per row | New (66.9% complete in Q4) |
| (not in SI) | — | `txn_reason_code` (semantic) | New |

### Historical conclusions that likely need rerunning

1. **Cluster-buying signals.** SI `Cluster` is opaque and mostly 'no'. Exact
   filer-name history from DART will redefine clusters.
2. **CEO-buy / CFO-buy after drawdown.** Built on the 47% of SI rows with
   titles; bias from the missing half is unknown.
3. **Signals using Direction = Buy.** 44% of SI rows are 'Other' — some are
   misbucketed acquisitions/disposals.
4. **Maiden-trade signal.** Smart Insider's name-string matching versus
   DART exact-Korean-name matching will revise maiden status on transliterated
   names.
5. **Size-bucket analyses using MarketCap %.** SI snapshot vs DART
   filing-date market cap will move bucket boundaries.

---

## Phase 2 — Project scaffold

Tree at `dart_insider_project/`. Modules: `config.py`, `utils.py`,
`fetch_corp_codes.py`, `fetch_disclosure_lists.py`, `filter_disclosure_list.py`,
`download_filings.py`, `parse_dart_filings.py` (structured endpoints),
`parse_raw_filing_xml.py` (raw dart4.xsd XML, lxml-fallback),
`combine_event_sources.py`, `normalize_insider_names.py`.
API key read from `~/.dart_key` at runtime — never written to the project,
never logged.

---

## Phase 3 — Corp codes

Pulled `corpCode.xml` from Open DART.

| Metric | Value |
|---|---|
| Total corporations | 118,145 |
| Listed (stock_code non-empty) | 3,967 |
| Smart Insider's universe | 2,484 YF symbols |

DART listed universe is ~60% wider than Smart Insider's coverage, including
small-cap KOSDAQ tickers absent from the previous dataset.

Outputs: `data/reference/corp_codes.csv`, `data/reference/company_master.csv`.

---

## Phase 4 — 2025 Q4 disclosure list

Initial pull used `pblntf_ty=I` (KRX-mandated exchange disclosures); recognised
as wrong and re-pulled with `pblntf_ty=D` (FSC-mandated **지분공시 / equity
disclosures**). Original I-type pull retained as supplementary at
`*_KRX_pblntfTy_I.{json,csv}`.

| Metric | Value |
|---|---|
| Pages | 66 |
| Rows | **6,520** |

Saved to `data/raw/disclosure_lists/quarterly/2025_Q4_raw.json` (paginated raw
response) and `…_list.csv` (cleaned). Log:
`logs/quarterly_pull_log.csv`.

### Filing-type distribution (top 5 in raw list)

| `report_nm` | Count |
|---|---:|
| 임원ㆍ주요주주특정증권등소유상황보고서 | 3,170 |
| 주식등의대량보유상황보고서(일반) | 1,966 |
| 주식등의대량보유상황보고서(약식) | 819 |
| 임원ㆍ주요주주특정증권등거래계획보고서 | 168 |
| 의결권대리행사권유참고서류 | 141 |

---

## Phase 5 — Filter

`filter_disclosure_list.py` kept 6,307 of 6,520 (96.7%):

| `filing_group` | Count | % |
|---|---:|---:|
| `insider_ownership` | 3,230 | 51.2% |
| `major_holding` | 2,889 | 45.8% |
| `trading_plan` | 171 | 2.7% |
| `other_insider_related` | 17 | 0.3% |

Excluded: proxy solicitation forms, tender offer documents, etc.
167 of the 6,307 are corrections / amendments (report_nm contains 정정).

Mapping at `data/reference/report_name_mapping.csv` (19 distinct raw names).
Filtered Q4 list at
`data/processed/quarterly/2025_Q4_filtered.csv`.

---

## Phase 6 — Filing downloads

All 6,307 receipts downloaded via `/api/document.xml`.

| Run | OK | Skip-exists | Error |
|---|---:|---:|---:|
| First pass (interrupted at 5,592) | 5,592 | 0 | 0 |
| Resume | 715 | 5,592 | 0 |
| Final | **6,307** | — | 0 |

Storage: `data/raw/filings_xml/<rcept_no>/<rcept_no>.{zip,xml}`.
Per-receipt log: `logs/download_filings_*.csv`.

---

## Phase 7 — Parsing

### Two complementary parsers run in series

**A. Structured endpoints** (`parse_dart_filings.py` → `/api/elestock.json` +
`/api/majorstock.json`, one call per unique corp_code = 1,540 calls):

| Source | Rows | What it's good for |
|---|---:|---|
| `elestock` | 3,167 | Major-shareholder classification, ownership snapshot per filing |
| `majorstock` | 2,793 | 5%-rule reason text, controlling-group totals |
| **Total** | **5,960** | One row per filing (no per-transaction granularity) |

**B. Raw filing XML** (`parse_raw_filing_xml.py`, dart4.xsd schema, lxml
recover-mode fallback for malformed filings):

| Outcome | Count | Notes |
|---|---:|---|
| OK | 3,418 | insider_ownership (3,210) + trading_plan (171) + other (17) — wait 17 trips into PARSE_ERROR; see breakdown |
| NON_INSIDER_SCHEMA | 2,887 | major_holding (handled by structured endpoint) |
| PARSE_ERROR (after lxml recovery) | **2** | Down from 663 before lxml |
| **Transaction rows extracted** | **10,947** | avg 3.2 txns/filing |

Without `lxml`, 663 filings failed (444 major_holding + 171 trading_plan +
48 insider_ownership). With `lxml.etree.XMLParser(recover=True)` only 2
remain unparseable. **Root cause of the original errors: DART emits some
filings with unescaped `"` inside `ENG=` attribute values** — XML-malformed
per spec but salvageable.

### Combined unified panel

`combine_event_sources.py` merges by source-of-truth rule:

- `insider_ownership`, `trading_plan`, `other_insider_related` → raw XML
- `major_holding` → structured `/api/majorstock`
- elestock used as low-confidence backfill where raw XML couldn't parse

Output at `data/processed/quarterly/2025_Q4_unified_events.csv` and
`data/processed/dart_insider_events.csv` (pilot scope).

| Metric | Value |
|---|---:|
| Total event rows | **13,740** |
| Unique filings | **6,211** |
| From raw XML (transaction-level) | 10,947 |
| From majorstock (filing-level) | 2,793 |
| With explicit `transaction_date` | 10,759 (78.3%) |
| With non-`unknown` `transaction_type` | 13,283 (96.7%) |
| With explicit `transaction_price` | 9,195 (66.9%) |
| Corrections | 200 (1.5%) |
| `manual_review_required = yes` | 552 (4.0%) |

### Field completeness on the 13,740-row unified panel

| Field | Filled | % |
|---|---:|---:|
| `full_name` (KR) | 13,723 | 99.9% |
| `full_name_hanja_latin` | 10,777 | 78.4% |
| `filer_id_partial` (DOB / biz reg) | 10,930 | 79.5% |
| `transaction_date` | 10,759 | 78.3% |
| `transaction_type` (non-unknown) | 13,283 | 96.7% |
| `transaction_reason` | 13,552 | 98.6% |
| `shares_changed` | 13,550 | 98.6% |
| `transaction_price` | 9,195 | 66.9% |
| `standardized_role` (non-unknown) | 10,578 | 77.0% |
| `job_title` (raw position text) | 4,298 | 31.3% |
| `registration_status_code` | 10,930 | 79.5% |
| `appointment_date` | 4,245 | 30.9% |
| `ownership_after_pct` | 2,793 | 20.3% (majorstock rows only) |
| `ownership_change_pct` | 2,793 | 20.3% (majorstock rows only) |

### `buy_sell_indicator`

| Indicator | Count | % |
|---|---:|---:|
| buy | 8,214 | 59.8% |
| sell | 4,412 | 32.1% |
| other | 1,114 | 8.1% |

Compare Smart Insider: 38.6% Buy, 17.2% Sell, **44.2% Other (ambiguous)**.
DART resolves the buy/sell direction for 91.9% of rows.

### Top `transaction_reason` values (Q4)

| Reason (KR) | Translation | Count |
|---|---|---:|
| 장내매수(+) | Open-market buy | 4,383 |
| 장내매도(-) | Open-market sell | 2,964 |
| 기타(+) | Other (increase) | 851 |
| 기타(-) | Other (decrease) | 398 |
| 자사주상여금(+) | Treasury-stock bonus (compensation) | 346 |
| 신규선임(+) | New appointment (initial reporting on appointment) | 221 |
| 주식매수선택권(+) | Stock-option exercise | 195 |
| 신규상장(+) | New listing | 180 |
| 대여(-) | Stock lending out | 148 |
| 단순추가취득/처분 | Simple add-on acquisition/disposal | 118 |
| 증여(-) | Gift given | 111 |
| 무상신주취득(+) | Free-issue new-share acquisition | 110 |
| 유상신주취득(+) | Paid new-share acquisition | 90 |
| 장외매도(-) | Off-market sell | 84 |
| 신규보고(+) | Initial reporting | 62 |

**This is the granularity Smart Insider's 4-letter codes destroyed.**

### Standardized role distribution (Q4 pilot)

| Role | Count |
|---|---:|
| 10%+ Shareholder | 6,214 |
| (unknown) | 3,162 |
| CEO / Representative Director | 1,147 |
| Director | 722 |
| Managing Director | 708 |
| President | 450 |
| De Facto Controlling Shareholder | 429 |
| Executive Managing Director | 392 |
| Managing Director (Registered) | 160 |
| Chairman | 140 |
| Outside Director | 80 |
| Controlling Shareholder | 45 |
| Auditor | 44 |
| Executive Officer | 19 |
| CFO | 10 |
| CSO | 6 |
| COO | 5 |
| CTO | 4 |
| Finance Executive | 2 |
| Major Shareholder | 1 |

### Top raw `job_title` (직위명) values

| 직위명 | Count |
|---|---:|
| 대표이사 (CEO/Rep. Director) | 1,036 |
| 상무 (Managing Director) | 660 |
| 이사 (Director) | 514 |
| 부사장 (Vice President) | 306 |
| 전무 (Executive Managing Director) | 211 |
| 사내이사 (Inside Director) | 176 |
| 전무이사 (Exec Managing Dir, registered) | 166 |
| 상무이사 (Managing Dir, registered) | 149 |
| 사장 (President) | 120 |
| 담당 (Manager) | 76 |
| 사외이사 (Outside Director) | 76 |
| 회장 (Chairman) | 69 |
| 부회장 (Vice Chairman) | 57 |
| 상무보 (Asst Managing Director) | 45 |
| 최대주주 (Controlling Shareholder, free-text) | 45 |

---

## Sample raw filing metadata (Q4 disclosure list)

```
rcept_no:    20251119000246
rcept_dt:    20251119
corp_code:   00372129
corp_name:   전진건설로봇
stock_code:  079900
corp_cls:    Y (KOSPI)
report_nm:   임원ㆍ주요주주특정증권등소유상황보고서
flr_nm:      김장호
filing_group: insider_ownership
```

## Sample downloaded filing

`data/raw/filings_xml/20251119000246/20251119000246.xml` (23,155 chars,
dart4.xsd schema). Key TABLE-GROUP ACLASSes inside: `RPT_RSP_DT` (filing
dates), `CRP_NM` (company), `IFR_NM` (filer), `BFR_PS_CNT` (before/after
holding counts), `CST_CNT1` (securities breakdown), `HLD_RT` (ownership
rate), `RPT_RSN` (transaction detail). Per-cell semantic codes via
`TE/@ACODE` and `TU/@AUNIT`.

## Sample parsed event row (raw XML, transaction-level)

```
event_id:               20251119000246-0
company_name:           주식회사 전진건설로봇 (KOSPI, stock 079900)
filing_date:            2025-11-19
transaction_date:       2025-11-14
full_name:              김장호
full_name_hanja_latin:  金壯鎬 (KIM JANG HO)
filer_id_partial:       680417
standardized_role:      Managing Director
job_title:              상무
registration_status:    N (unregistered)
appointment_date:       2023-09-11
transaction_reason:     자사주상여금(+)
transaction_type:       compensation_stock_bonus
buy_sell_indicator:     buy
discretionary_class:    non_discretionary
shares_before:          -          (NULL = none disclosed)
shares_changed:         20
shares_after:           20
transaction_price:      43,800 KRW
extraction_confidence:  high
source_link:            https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20251119000246
```

Smart Insider would have given this row as: `Transaction Type = Awar`,
no transaction date, no per-row price, blank Job Title.

## Sample parsed event row (majorstock, filing-level)

```
event_id:               20251120000329-struct
company_name:           강원에너지 (KOSDAQ, stock 114190)
filing_date:            2025-11-20
transaction_date:       (NULL — structured endpoint provides filing date only)
full_name:              평산파트너스
standardized_role:      unknown   <- needs backstop (see recommendations)
transaction_reason:     주식 담보대출 상환 및 계약의 변경
transaction_type:       pledge
buy_sell_indicator:     other
shares_after:           12,321,159
ownership_after_pct:    47.17
ownership_change_pct:   0.0
ctr_shares_after:       960,000
ctr_ownership_after_pct: 3.67
source_link:            https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20251120000329
```

---

## Fields successfully extracted

- Filing identity: `rcept_no` (100%), `filing_date` (100%), `report_nm` (100%),
  `correction_flag` (100% — 200 corrections detected)
- Company identity: `corp_code` (100%), `stock_code` (100%), `corp_cls`
  (KOSPI/KOSDAQ/KONEX/non-listed, 100%)
- Filer identity: `full_name` Korean (99.9%), Hanja+Latin (78.4%), DOB or
  business registration partial (79.5%)
- Filer role: `position_title_raw` (31.3%), `standardized_role` (77.0%),
  `registration_status_code` (79.5%), `appointment_date` (30.9%),
  `major_shareholder_code` (79.5%)
- Transaction: `transaction_date` (78.3%), `transaction_reason` (98.6%),
  `transaction_type` resolved (96.7%), `shares_changed` (98.6%),
  `shares_before` + `shares_after` (84/95% in raw XML rows),
  `transaction_price` (66.9%), `transaction_value` (computed where both
  shares and price present)
- 5%-rule specific: `ownership_after_pct` + `ownership_change_pct` (100% on
  majorstock rows), `ctr_shares_after` + `ctr_ownership_after_pct` (100%)
- Contact (filed person responsible at issuer for the report): `contact_name`,
  `contact_position`, `contact_phone`, `contact_email`, `contact_fax`
  — 100% on raw XML rows. **Brief asks to extract department/team only where
  filing explicitly supports it. The 부서 (department) cell is the *issuer's
  internal contact's* dept, not the filer's; we surface as `contact_department`
  and do NOT use it for the filer.**

## Fields missing or unreliable

- **Department / team of the filer**: not a standard DART field on these forms.
  Brief asks not to fill it unsupported — left blank.
- **Transaction reason "기타(+)" / "기타(-)"**: 1,249 rows (9.1%) use the
  generic "Other" reason; downstream `transaction_type` derives from
  `shares_changed` sign. Marked manual-review eligible.
- **transaction_date for majorstock rows**: structured endpoint exposes only
  `rcept_dt`, not the actual transaction date. For pilot we use filing date
  as proxy; flagged as such in `extraction_confidence=medium`.
- **`shares_before`**: 16% of raw_xml rows have "-" (filer disclosed zero
  prior holding without a numeric value).
- **`ownership_after_pct` for raw XML rows**: not populated; would require
  cross-referencing total_issued_shares from CRP_NM table (deferred).
- **standardized_role = unknown for 3,162 rows**: majorstock rows where
  `raw_position_text` and `isu_main_shrholdr` are both blank in the structured
  response. They're 5%-filers by definition of the report; recommend a
  semantic backstop at scale-up (see Recommendation #1).
- **2 truly-malformed XMLs** (out of 6,307) — would need DART contact to
  obtain re-filed copies. Negligible.

## Parsing success rate

| Stage | Filings attempted | Success | Failure | Notes |
|---|---:|---:|---:|---|
| API list pull (D-type) | 6,520 rows (pages 1-66) | 100% | 0% | — |
| Keyword filter | 6,520 | 6,307 (96.7%) | 213 excluded as not insider-related | — |
| Document download | 6,307 | 6,307 (100%) | 0 | After resume |
| Raw XML extraction (insider schemas) | 3,418 | 3,416 (99.94%) | 2 | lxml recovery |
| Raw XML extraction (all filings) | 6,307 | 6,305 (99.97%) | 2 | — |
| Structured `/api/elestock` | 1,540 corps | 1,540 | 0 | 3,167 rows returned |
| Structured `/api/majorstock` | 1,540 corps | 1,540 | 0 | 2,793 rows returned |
| Unified panel | — | 13,740 rows | — | — |

## Manual review rate

`552 / 13,740 = 4.0%`. Drilldown:

- 261 majorstock rows where `transaction_purpose` did not contain a known
  keyword (e.g. corner cases of 5%-rule reporting reasons)
- 171 trading_plan rows (PLANS, not executed trades — should not be in
  predictive signal layer regardless)
- 17 other_insider_related
- 8 insider_ownership rows with edge-case reasons

Queue saved at `data/processed/manual_review_queue.csv`.

---

## Recommended adjustments before scaling

1. **Backstop `standardized_role` for major_holding rows**: 3,162 of the 13,740
   rows are 'unknown' because the structured endpoint left role text blank
   on filings that are by definition by a 5%+ shareholder. Add rule: if
   `filing_group == 'major_holding'` and `standardized_role == 'unknown'`,
   set to `'5%+ Shareholder Filer'` with `insider_seniority_score = 6`.
2. **Tag trading_plan rows correctly**: Currently 171 trading-plan rows fall
   into 'unknown' transaction_type. Add explicit `transaction_type = 'trading_plan'`
   with `discretionary_class = 'planned'` so they don't pollute backtests.
3. **Compute `ownership_after_pct` for raw-XML rows** from
   `shares_after / total_issued_shares` (the `CRP_NM` table holds the
   denominator). Currently null in raw-XML rows.
4. **Sub-classify "기타(+)" / "기타(-)" rows**: 1,249 rows use the generic
   "Other" reason. The note (비고) column sometimes clarifies — add a
   secondary parse pass on `txn_note`.
5. **Cross-link corrections**: 200 correction filings should ideally be
   linked to the original they amend. The brief asks for an
   `original_or_correction` flag — currently boolean. Add `correction_of_rcept_no`
   resolution (DART exposes this in correction filings' first page).
6. **Quarterly batching is fine.** 2025 Q4 ran ~75 min end-to-end (mostly
   downloads). Estimating 40 quarters × ~75 min ≈ 50 hours of wall-clock
   time at 4 rps. Recommend running in 4 parallel quarter-workers (different
   year ranges), still well under DART's 20k calls/day quota.
7. **Storage**: raw `filings_xml/` for 2025 Q4 is ~480 MB. Full backfill
   estimate: 40 quarters × 480 MB ≈ 19 GB. Within budget.

---

## Open questions for the user

1. **Do we want trading_plan rows in the final panel?** They are *plans*, not
   executed trades. Recommend a separate output `data/processed/dart_trading_plans.csv`
   and exclude from the main event panel.
2. **Family of corrections**: include original + correction both, or only
   the latest version? Recommend keep both with `correction_flag` and
   resolve the chain at analysis time.
3. **Scale-up corp-code refresh policy**: corp_codes.csv pulled once at
   2026-05-26. Companies de-listed before then will have no stock_code
   even if they were KOSPI/KOSDAQ during 2016-2024. **Recommend** a
   secondary pass using filing-time stock_code from the disclosure list
   rather than the current corp master.

---

## Phase 8-15 — not yet started

Per the operational rule, the pipeline now pauses. Once approved, the
remaining phases are:

- Phase 8: full role-normalization sweep (already wired through `normalize_insider_names.py`)
- Phase 9: derived features (cluster windows, repeated-insider, net-buying)
- Phase 10: merge with `price_panel.parquet` + `benchmarks.parquet`
- Phase 11-13: predictive analysis, time-based validation
- Phase 14: Smart Insider vs DART comparison on the same period
- Phase 15: final outputs + report

---

## File inventory (Q4 pilot)

```
data/
  reference/
    corp_codes.csv                              118,145 rows
    company_master.csv                          3,967 rows
    report_name_mapping.csv                     19 rows
  raw/
    disclosure_lists/quarterly/
      2025_Q4_raw.json                          paginated raw responses
      2025_Q4_list.csv                          6,520 rows
      2025_Q4_raw_KRX_pblntfTy_I.json           supplementary
      2025_Q4_list_KRX_pblntfTy_I.csv           supplementary
    filings_xml/<rcept_no>/                     6,307 receipts × {.zip, .xml}
  processed/
    quarterly/
      2025_Q4_filtered.csv                      6,307 rows
      2025_Q4_sample25.csv                      25 stratified-sample rows
      2025_Q4_sample_raw_xml_events.csv         19 rows (initial validation)
      2025_Q4_events.csv                        5,960 structured rows
      2025_Q4_raw_xml_events.csv                10,947 transaction rows
      2025_Q4_unified_events.csv                13,740 rows  ← MAIN OUTPUT
    dart_insider_events.csv                     13,740 rows (pilot scope)
    smart_insider_vs_dart_comparison.csv        24+ field mappings
    manual_review_queue.csv                     552 rows
logs/
  fetch_corp_codes.log
  fetch_disclosure_lists.log
  quarterly_pull_log.csv
  filter_disclosure_list.log
  download_filings.log
  download_filings_*.csv                        per-receipt download status
  parse_dart_filings.log
  parse_corp_endpoint_calls.csv
  parse_raw_filing_xml.log
  parse_raw_xml_2025_Q4.csv                     per-receipt XML parse status
  combine_event_sources.log
reports/
  pilot_report.md                               (this file)
```

---

## PAUSE — awaiting approval

The pilot demonstrates:

- end-to-end pipeline works on 2025 Q4
- DART data is materially richer than Smart Insider for nearly every field
- parsing success > 99.9% with lxml recovery
- 13,740 events with 96.7% transaction-type resolution and 4.0% manual-review rate

**Do not scale to 2016 Q1 → present without explicit approval.**

When approved, the proposed scale-up order:
1. Implement recommended adjustments #1-#5 above (~1 hour).
2. Run 40 quarters (2016 Q1 → 2026 Q1) in 4 parallel workers, ~12-15h wall clock.
3. Run Phase 8 normalization sweep across the union.
4. Run Phase 9 derived features.
5. Run Phase 10 price-data merge against existing `price_panel.parquet`.
6. Run Phases 11-14 predictive analysis vs Smart Insider baseline.
7. Phase 15 final outputs.
