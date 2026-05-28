# Korea Insider-Trading Research — DART Pipeline

Pulls original Open DART Equity Disclosure filings (2016 Q1 → present) for insider
and major-shareholder ownership changes, parses them into structured event rows,
merges with an existing OHLCV price panel, and runs predictive analysis.

## Status

Pilot stage. Only **2025 Q4** has been pulled. Scaling to 2016 Q1 → present is
gated on pilot-report approval (see `reports/pilot_report.md`).

## Layout

```
dart_insider_project/
  data/
    raw/
      disclosure_lists/{quarterly,monthly_fallback}/   # raw JSON + cleaned CSV
      filings_xml/<rcept_no>/                          # downloaded originals
      filings_html/, attachments/
    processed/
      quarterly/<YYYY_Qn>_filtered.csv                 # insider-relevant filings
      quarterly/<YYYY_Qn>_events.csv                   # parsed event rows
      dart_insider_events.csv                          # union of all quarters
    merged/insider_events_with_price_reactions.csv     # Phase 10 output
    reference/
      corp_codes.csv, company_master.csv
      report_name_mapping.csv
  src/
    config.py                  # paths, endpoints, constants, key loader
    utils.py                   # http+retry, logger, rate limit, date utils
    fetch_corp_codes.py
    fetch_disclosure_lists.py  # /api/list.json (quarterly | monthly fallback)
    filter_disclosure_list.py  # keyword filter, builds report_name_mapping
    download_filings.py        # /api/document.xml, skip-if-exists
    parse_dart_filings.py      # /api/elestock.json + /api/majorstock.json + raw
    normalize_insider_names.py
    build_event_panel.py
    merge_price_data.py        # stub
    analyze_predictive_signals.py  # stub
  reports/
    pilot_report.md            # Phase 1 audit + pilot results
  logs/
```

## API key

Stored only in `~/.dart_key` (chmod 600). Read at runtime by `src/config.get_api_key()`.
Never written into the project tree, never logged, never committed.

## Pilot run order (2025 Q4)

```
cd dart_insider_project/src
python3 fetch_corp_codes.py
python3 fetch_disclosure_lists.py 2025 4
python3 filter_disclosure_list.py \
    --list-csv ../data/raw/disclosure_lists/quarterly/2025_Q4_list.csv \
    --label 2025_Q4
python3 download_filings.py \
    --list-csv ../data/processed/quarterly/2025_Q4_filtered.csv \
    --label 2025_Q4 --limit 25                     # sample first
python3 parse_dart_filings.py \
    --filtered-list-csv ../data/processed/quarterly/2025_Q4_filtered.csv \
    --label 2025_Q4
```

## Data-quality contract

`extraction_confidence` is `high` when both `raw_position_text` and
`transaction_purpose` are present in the structured DART row, `medium` when
exactly one is missing, and `low` when both are missing. `manual_review_required`
is `yes` whenever `transaction_type` could not be resolved beyond `unknown`.
Missing fields are never filled by inference.
