"""Parse insider/holder events for a date window.

Strategy:
  - For each unique corp_code in the filtered disclosure list, call:
      * /api/elestock.json   (executive/major-shareholder specific securities ownership)
      * /api/majorstock.json (significant holdings / 5% rule)
    Both return structured per-event rows (already parsed by DART).
  - Filter the structured rows by rcept_no membership of the disclosure list
    (so we keep only events tied to filings in our pulled window).
  - Cross-join filing metadata (report_nm, rcept_dt, etc.) from the list.
  - Optional: open raw filing XML under data/raw/filings_xml/<rcept_no>/ to
    extract additional fields not in the structured endpoints
    (job title, transaction reason). Marked as extraction_confidence=medium
    when filled from raw text.
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import (
    ENDPOINT_ELESTOCK,
    ENDPOINT_MAJORSTOCK,
    FILINGS_XML,
    PROCESSED_Q,
    LOGS,
)
from utils import dart_get, setup_logger, append_log_row, now_iso

LOG = setup_logger("parse_dart_filings")


ELESTOCK_FIELD_MAP = {
    "rcept_no": "rcept_no",
    "rcept_dt": "rcept_dt_struct",
    "corp_code": "corp_code",
    "corp_name": "corp_name",
    "repror": "filer_name_raw",
    "isu_exctv_rgist_at": "exec_registration_status",
    "isu_exctv_ofcps": "raw_position_text",
    "isu_main_shrholdr": "raw_role_text",
    "sp_stock_lmp_cnt": "shares_after",
    "sp_stock_lmp_irds_cnt": "shares_changed",
    "sp_stock_lmp_rate": "ownership_after_pct",
    "sp_stock_lmp_irds_rate": "ownership_change_pct",
}

MAJORSTOCK_FIELD_MAP = {
    "rcept_no": "rcept_no",
    "rcept_dt": "rcept_dt_struct",
    "corp_code": "corp_code",
    "corp_name": "corp_name",
    "repror": "filer_name_raw",
    "report_tp": "report_subtype",
    "report_resn": "transaction_purpose",
    "stkqy": "shares_after",
    "stkqy_irds": "shares_changed",
    "stkrt": "ownership_after_pct",
    "stkrt_irds": "ownership_change_pct",
    "ctr_stkqy": "ctr_shares_after",
    "ctr_stkrt": "ctr_ownership_after_pct",
}


def _safe_get(url: str, params: dict, logger) -> list[dict]:
    try:
        data = dart_get(url, params=params, logger=logger, expect="json")
    except Exception as e:
        logger.warning(f"corp_code={params.get('corp_code')} endpoint={url.split('/')[-1]} error: {e}")
        return []
    status = data.get("status")
    if status in ("013",):
        return []
    if status != "000":
        logger.warning(f"corp_code={params.get('corp_code')} status={status} msg={data.get('message')}")
        return []
    return data.get("list", []) or []


def _norm(raw_rows: list[dict], field_map: dict, source: str) -> pd.DataFrame:
    if not raw_rows:
        return pd.DataFrame()
    df = pd.DataFrame(raw_rows)
    cols_present = {k: v for k, v in field_map.items() if k in df.columns}
    out = df[list(cols_present.keys())].rename(columns=cols_present).copy()
    for orig_col in df.columns:
        if orig_col not in cols_present:
            out[f"_raw__{orig_col}"] = df[orig_col]
    out["source_endpoint"] = source
    return out


_NUM_RE = re.compile(r"[^\d\.\-]")


def _to_int(x):
    if pd.isna(x) or x in ("", "-"):
        return None
    try:
        return int(float(_NUM_RE.sub("", str(x))))
    except Exception:
        return None


def _to_float(x):
    if pd.isna(x) or x in ("", "-"):
        return None
    try:
        return float(_NUM_RE.sub("", str(x)))
    except Exception:
        return None


def _date_norm(x):
    if pd.isna(x) or not str(x).strip():
        return None
    s = str(x).strip().replace("-", "").replace(".", "").replace("/", "")
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return str(x)


def derive_transaction_type(row: pd.Series) -> tuple[str, str]:
    purpose = str(row.get("transaction_purpose") or "")
    shares_changed = _to_int(row.get("shares_changed"))
    txt = purpose
    flags = {
        "장내매수": ("buy_open_market", "open_market"),
        "장내매도": ("sell_open_market", "open_market"),
        "장외매수": ("buy_off_market", "off_market"),
        "장외매도": ("sell_off_market", "off_market"),
        "증여": ("gift", "non_discretionary"),
        "상속": ("inheritance", "non_discretionary"),
        "수증": ("gift_received", "non_discretionary"),
        "주식배당": ("stock_dividend", "non_discretionary"),
        "무상취득": ("free_acquisition", "non_discretionary"),
        "신주인수": ("rights_issue", "non_discretionary"),
        "공모": ("public_offering", "non_discretionary"),
        "스톡옵션행사": ("option_exercise", "non_discretionary"),
        "행사": ("option_exercise", "non_discretionary"),
        "전환": ("conversion", "non_discretionary"),
        "담보": ("pledge", "non_discretionary"),
        "신탁": ("trust", "non_discretionary"),
    }
    for kw, (ttype, kind) in flags.items():
        if kw in txt:
            return ttype, kind
    if shares_changed is not None:
        if shares_changed > 0:
            return "acquisition_unspecified", "unknown"
        if shares_changed < 0:
            return "disposal_unspecified", "unknown"
    return "unknown", "unknown"


def parse_for_corps(corp_codes: list[str], rcept_no_filter: set[str]) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    log_path = LOGS / "parse_corp_endpoint_calls.csv"
    for i, cc in enumerate(corp_codes, 1):
        ele = _safe_get(ENDPOINT_ELESTOCK, {"corp_code": cc}, LOG)
        maj = _safe_get(ENDPOINT_MAJORSTOCK, {"corp_code": cc}, LOG)
        append_log_row(log_path, {
            "ts": now_iso(), "corp_code": cc,
            "elestock_rows": len(ele), "majorstock_rows": len(maj),
        })
        ele_df = _norm(ele, ELESTOCK_FIELD_MAP, "elestock")
        maj_df = _norm(maj, MAJORSTOCK_FIELD_MAP, "majorstock")
        for df in (ele_df, maj_df):
            if len(df):
                frames.append(df)
        if i % 25 == 0 or i == len(corp_codes):
            LOG.info(f"corps processed: {i}/{len(corp_codes)}")
    if not frames:
        return pd.DataFrame()
    big = pd.concat(frames, ignore_index=True, sort=False)
    if "rcept_no" in big.columns:
        big = big[big["rcept_no"].astype(str).isin(rcept_no_filter)].copy()
    return big


def enrich(events: pd.DataFrame, list_df: pd.DataFrame) -> pd.DataFrame:
    if events.empty:
        return events
    keep = ["rcept_no", "rcept_dt", "report_nm", "flr_nm", "stock_code", "corp_cls"]
    keep = [c for c in keep if c in list_df.columns]
    meta = list_df[keep].drop_duplicates("rcept_no")
    out = events.merge(meta, on="rcept_no", how="left", suffixes=("", "_meta"))
    src_dt = out.get("rcept_dt") if "rcept_dt" in out.columns else out.get("rcept_dt_struct")
    out["filing_date"] = src_dt.astype(str).apply(_date_norm) if src_dt is not None else None
    out["transaction_date"] = None  # not exposed by structured endpoints; populate later from raw XML
    for col in ["shares_after", "shares_changed", "ctr_shares_after"]:
        if col in out.columns:
            out[col] = out[col].apply(_to_int)
    for col in ["ownership_after_pct", "ownership_change_pct", "ctr_ownership_after_pct"]:
        if col in out.columns:
            out[col] = out[col].apply(_to_float)
    txn_type, disc = [], []
    for _, r in out.iterrows():
        t, d = derive_transaction_type(r)
        txn_type.append(t)
        disc.append(d)
    out["transaction_type"] = txn_type
    out["discretionary_class"] = disc
    out["buy_sell_indicator"] = out["transaction_type"].map(
        lambda t: "buy" if "buy" in t or t in ("acquisition_unspecified", "option_exercise", "rights_issue", "conversion", "stock_dividend", "free_acquisition", "gift_received", "inheritance", "public_offering")
        else ("sell" if "sell" in t or t == "disposal_unspecified" or t == "gift"
              else "other")
    )
    missing_position = out.get("raw_position_text", pd.Series([""] * len(out))).fillna("").astype(str).eq("").astype(int) if "raw_position_text" in out.columns else 1
    missing_purpose = out.get("transaction_purpose", pd.Series([""] * len(out))).fillna("").astype(str).eq("").astype(int) if "transaction_purpose" in out.columns else 1
    out["extraction_confidence"] = (missing_position + missing_purpose).apply(
        lambda n: "high" if n == 0 else ("medium" if n == 1 else "low")
    )
    out["manual_review_required"] = out["transaction_type"].eq("unknown").map(lambda x: "yes" if x else "no")
    out["event_id"] = (
        out["rcept_no"].astype(str) + "_" +
        out.get("raw_role_text", pd.Series([""] * len(out))).fillna("").astype(str).str[:20] + "_" +
        out.index.astype(str)
    )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--filtered-list-csv", required=True)
    ap.add_argument("--label", required=True, help="e.g. 2025_Q4")
    ap.add_argument("--limit-corps", type=int, default=0, help="0 = no limit")
    args = ap.parse_args()
    list_df = pd.read_csv(args.filtered_list_csv, dtype={"rcept_no": str, "corp_code": str, "stock_code": str})
    corps = sorted(list_df["corp_code"].dropna().astype(str).unique().tolist())
    if args.limit_corps > 0:
        corps = corps[: args.limit_corps]
    rno_set = set(list_df["rcept_no"].astype(str).unique().tolist())
    LOG.info(f"{args.label}: parsing for {len(corps)} corps, {len(rno_set)} receipts")
    events = parse_for_corps(corps, rno_set)
    LOG.info(f"raw event rows after filter: {len(events)}")
    enriched = enrich(events, list_df)
    PROCESSED_Q.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_Q / f"{args.label}_events.csv"
    enriched.to_csv(out_path, index=False)
    LOG.info(f"wrote {out_path} ({len(enriched)} rows)")


if __name__ == "__main__":
    main()
