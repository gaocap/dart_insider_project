"""Pull DART /api/list.json for a date range and save raw + cleaned outputs.

Usage:
    python fetch_disclosure_lists.py 2025 4              # quarterly mode
    python fetch_disclosure_lists.py 2025 10 --monthly   # monthly fallback (year, month)
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import (
    ENDPOINT_LIST,
    DISCLOSURE_LISTS_Q,
    DISCLOSURE_LISTS_M,
    DEFAULT_PAGE_COUNT,
    PBLNTF_TY_EQUITY,
)
from utils import dart_get, setup_logger, quarter_dates, month_dates, quarter_label, append_log_row, now_iso
from config import LOGS

LOG = setup_logger("fetch_disclosure_lists")


def fetch_range(bgn_de: str, end_de: str, pblntf_ty: str = PBLNTF_TY_EQUITY) -> tuple[list[dict], list[dict]]:
    all_rows: list[dict] = []
    raw_pages: list[dict] = []
    page_no = 1
    while True:
        params = {
            "bgn_de": bgn_de,
            "end_de": end_de,
            "pblntf_ty": pblntf_ty,
            "page_count": DEFAULT_PAGE_COUNT,
            "page_no": page_no,
        }
        data = dart_get(ENDPOINT_LIST, params=params, logger=LOG, expect="json")
        raw_pages.append({"page_no": page_no, "params": {k: v for k, v in params.items() if k != "crtfc_key"}, "response": data})
        status = data.get("status")
        if status == "013":
            LOG.info(f"page {page_no}: no data (status 013), stopping")
            break
        if status != "000":
            raise RuntimeError(f"DART error status={status} msg={data.get('message')}")
        rows = data.get("list", []) or []
        all_rows.extend(rows)
        total_page = int(data.get("total_page", 1))
        LOG.info(f"page {page_no}/{total_page}: +{len(rows)} rows (cumulative {len(all_rows)})")
        if page_no >= total_page:
            break
        page_no += 1
    return all_rows, raw_pages


def to_df(rows: list[dict], label: str) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["quarter_label"] = label
    return df


def run_quarter(year: int, q: int) -> None:
    bgn, end = quarter_dates(year, q)
    label = quarter_label(year, q)
    LOG.info(f"=== {label} range {bgn}..{end} ===")
    try:
        rows, raw_pages = fetch_range(bgn, end)
    except Exception as e:
        LOG.exception(f"quarterly pull failed for {label}: {e}")
        append_log_row(LOGS / "quarterly_pull_log.csv", {
            "ts": now_iso(), "scope": "quarter", "label": label, "bgn": bgn, "end": end,
            "rows": 0, "pages": 0, "status": "FAILED_FALLBACK_TO_MONTHLY", "error": str(e)[:300],
        })
        for m in {1: [1,2,3], 2: [4,5,6], 3: [7,8,9], 4: [10,11,12]}[q]:
            run_month(year, m)
        return
    DISCLOSURE_LISTS_Q.mkdir(parents=True, exist_ok=True)
    raw_path = DISCLOSURE_LISTS_Q / f"{label}_raw.json"
    csv_path = DISCLOSURE_LISTS_Q / f"{label}_list.csv"
    raw_path.write_text(json.dumps(raw_pages, ensure_ascii=False, indent=2))
    df = to_df(rows, label)
    df.to_csv(csv_path, index=False)
    LOG.info(f"saved {raw_path.name} and {csv_path.name} ({len(df)} rows, {len(raw_pages)} pages)")
    append_log_row(LOGS / "quarterly_pull_log.csv", {
        "ts": now_iso(), "scope": "quarter", "label": label, "bgn": bgn, "end": end,
        "rows": len(df), "pages": len(raw_pages), "status": "OK", "error": "",
    })


def run_month(year: int, month: int) -> None:
    bgn, end = month_dates(year, month)
    label = f"{year}_{month:02d}"
    LOG.info(f"=== monthly {label} range {bgn}..{end} ===")
    rows, raw_pages = fetch_range(bgn, end)
    DISCLOSURE_LISTS_M.mkdir(parents=True, exist_ok=True)
    raw_path = DISCLOSURE_LISTS_M / f"{label}_raw.json"
    csv_path = DISCLOSURE_LISTS_M / f"{label}_list.csv"
    raw_path.write_text(json.dumps(raw_pages, ensure_ascii=False, indent=2))
    df = to_df(rows, label)
    df.to_csv(csv_path, index=False)
    LOG.info(f"saved {raw_path.name} and {csv_path.name} ({len(df)} rows, {len(raw_pages)} pages)")
    append_log_row(LOGS / "quarterly_pull_log.csv", {
        "ts": now_iso(), "scope": "month", "label": label, "bgn": bgn, "end": end,
        "rows": len(df), "pages": len(raw_pages), "status": "OK", "error": "",
    })


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("year", type=int)
    ap.add_argument("q_or_month", type=int)
    ap.add_argument("--monthly", action="store_true")
    args = ap.parse_args()
    if args.monthly:
        run_month(args.year, args.q_or_month)
    else:
        run_quarter(args.year, args.q_or_month)


if __name__ == "__main__":
    main()
