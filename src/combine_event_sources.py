"""Combine structured-endpoint events + raw-XML events into a unified event panel.

Source-of-truth rules per filing_group:
  insider_ownership  -> raw XML (transaction-level). Cross-check shares with elestock snapshot.
  trading_plan       -> raw XML for filer info; mark as plan, not executed trade.
  major_holding      -> structured /api/majorstock (filing-level snapshot).
  other_insider_related -> structured if present, else raw XML if parseable.

Each unified row reflects one EVENT — for insider_ownership this is one transaction;
for major_holding this is one filing.

Output schema follows Phase 9 of the brief.
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
import pandas as pd
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import PROCESSED_Q, PROCESSED, REFERENCE
from utils import setup_logger
from normalize_insider_names import normalize as normalize_role

LOG = setup_logger("combine_event_sources")


OUTPUT_COLS = [
    "event_id",
    "company_name", "stock_code", "corp_code", "corp_cls",
    "filing_id", "filing_date", "transaction_date",
    "filing_group", "report_nm", "correction_flag",
    "full_name", "full_name_hanja_latin", "filer_id_partial",
    "raw_role_text", "standardized_role", "insider_seniority_score",
    "job_title", "registration_status_code", "appointment_date",
    "person_or_entity",
    "is_major_shareholder", "major_shareholder_code",
    "transaction_type", "transaction_reason", "transaction_reason_code",
    "buy_sell_indicator", "discretionary_class", "open_market_flag",
    "shares_before", "shares_changed", "shares_after",
    "transaction_price", "transaction_value",
    "ownership_after_pct", "ownership_change_pct",
    "ctr_shares_after", "ctr_ownership_after_pct",
    "filer_address",
    "contact_name", "contact_department", "contact_position", "contact_phone", "contact_email",
    "source_endpoint", "extraction_confidence", "manual_review_required",
    "source_link", "quarter_label",
]


REASON_TO_FLAGS: dict[str, tuple[str, str, bool]] = {
    # txn_reason_code -> (transaction_type, discretionary_class, open_market_flag)
    "1":  ("buy_open_market",  "discretionary", True),
    "2":  ("sell_open_market", "discretionary", True),
    "3":  ("buy_off_market",   "discretionary", False),
    "4":  ("sell_off_market",  "discretionary", False),
    "29": ("ipo_listing",      "non_discretionary", False),
    "35": ("gift_received",    "non_discretionary", False),
    "36": ("gift_given",       "non_discretionary", False),
    "59": ("compensation_stock_bonus", "non_discretionary", False),
    "60": ("option_exercise",  "non_discretionary", False),
    "70": ("inheritance",      "non_discretionary", False),
    "80": ("pledge",           "non_discretionary", False),
    "98": ("retirement_removal","non_discretionary", False),
}


def _reason_classify(code: str, reason_text: str, shares_changed) -> tuple[str, str, bool]:
    if code and str(code) in REASON_TO_FLAGS:
        return REASON_TO_FLAGS[str(code)]
    text = str(reason_text or "")
    if "장내매수" in text: return ("buy_open_market", "discretionary", True)
    if "장내매도" in text: return ("sell_open_market", "discretionary", True)
    if "장외매수" in text: return ("buy_off_market", "discretionary", False)
    if "장외매도" in text: return ("sell_off_market", "discretionary", False)
    if "자사주상여금" in text or "주식상여금" in text: return ("compensation_stock_bonus", "non_discretionary", False)
    if "신규상장" in text or "상장" in text: return ("ipo_listing", "non_discretionary", False)
    if "수증" in text or "증여" in text: return ("gift_received", "non_discretionary", False)
    if "상속" in text: return ("inheritance", "non_discretionary", False)
    if "스톡옵션" in text or "행사" in text: return ("option_exercise", "non_discretionary", False)
    if "담보" in text or "신탁" in text: return ("pledge", "non_discretionary", False)
    if "퇴임" in text: return ("retirement_removal", "non_discretionary", False)
    if "전환" in text: return ("conversion", "non_discretionary", False)
    if "신주" in text or "공모" in text: return ("rights_issue", "non_discretionary", False)
    try:
        sc = float(shares_changed) if shares_changed is not None and str(shares_changed) not in ("","nan") else 0
        if sc > 0: return ("acquisition_unspecified", "unknown", False)
        if sc < 0: return ("disposal_unspecified", "unknown", False)
    except Exception:
        pass
    return ("unknown", "unknown", False)


def _bsi(txn_type: str) -> str:
    if txn_type.startswith("buy_") or txn_type in (
        "acquisition_unspecified", "ipo_listing", "option_exercise",
        "rights_issue", "compensation_stock_bonus", "gift_received",
        "inheritance", "conversion",
    ):
        return "buy"
    if txn_type.startswith("sell_") or txn_type in ("disposal_unspecified", "gift_given", "retirement_removal"):
        return "sell"
    return "other"


def _entity_kind(filer_type_code, filer_type_raw) -> str:
    code = str(filer_type_code or "").strip()
    raw = str(filer_type_raw or "").strip()
    if code in ("", "nan") and raw in ("", "nan"):
        return "unknown"
    code = code.upper()
    if code in ("D", "F") or "개인" in raw:
        return "person"
    if "법인" in raw or "단체" in raw or code in ("L", "C", "O"):
        return "entity"
    return "unknown"


def _confidence(row: dict, source: str) -> tuple[str, str]:
    if source == "raw_xml":
        # high if we have txn_date + reason + filer name + shares_changed
        missing = []
        for k in ("txn_date_iso", "txn_reason_raw", "filer_name_kr", "txn_shares_changed"):
            if not row.get(k) or str(row.get(k)) in ("", "nan", "-"):
                missing.append(k)
        if not missing: return ("high", "")
        if len(missing) <= 1: return ("medium", ",".join(missing))
        return ("low", ",".join(missing))
    if source == "majorstock":
        missing = [k for k in ("filer_name_raw", "transaction_purpose", "shares_after", "ownership_after_pct")
                   if not row.get(k) or str(row.get(k)) in ("", "nan", "-")]
        if not missing: return ("high", "")
        if len(missing) <= 1: return ("medium", ",".join(missing))
        return ("low", ",".join(missing))
    if source == "elestock":
        return ("medium", "snapshot_only_no_txn_detail")
    return ("low", "unknown_source")


def _norm_role(raw_position: str, major_sh_text: str) -> tuple[str, int]:
    """Pick the most informative of raw_position or major_shareholder text and normalize."""
    candidates = [s for s in (raw_position, major_sh_text) if s and str(s).strip() not in ("","-","nan")]
    if not candidates:
        return ("unknown", 0)
    label, score = normalize_role(candidates[0])
    if label == "unknown" and len(candidates) > 1:
        label, score = normalize_role(candidates[1])
    return (label, score)


def _dart_link(rcept_no: str) -> str:
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"


def _build_from_raw_xml(raw_df: pd.DataFrame, list_df: pd.DataFrame, label: str) -> pd.DataFrame:
    if raw_df.empty:
        return pd.DataFrame(columns=OUTPUT_COLS)
    raw_df = raw_df.copy()
    raw_df["rcept_no"] = raw_df["rcept_no"].astype(str)
    meta = list_df[["rcept_no", "corp_code", "stock_code", "corp_cls", "corp_name", "report_nm", "filing_group"]].drop_duplicates("rcept_no")
    df = raw_df.merge(meta, on="rcept_no", how="left")
    out_rows = []
    for _, r in df.iterrows():
        txn_type, disc, open_market = _reason_classify(
            r.get("txn_reason_code"), r.get("txn_reason_raw"), r.get("txn_shares_changed"))
        bsi = _bsi(txn_type)
        std_role, seniority = _norm_role(r.get("position_title_raw"), r.get("major_shareholder_text"))
        conf, missing = _confidence(r.to_dict(), "raw_xml")
        manual = "yes" if txn_type == "unknown" or conf == "low" else "no"
        shares_changed = r.get("txn_shares_changed")
        price = r.get("txn_price")
        try:
            txn_value = int(shares_changed) * int(price) if pd.notna(shares_changed) and pd.notna(price) else None
        except Exception:
            txn_value = None
        rcept_no = str(r["rcept_no"])
        idx = r.get("txn_index_in_filing", 0)
        out_rows.append({
            "event_id": f"{rcept_no}-{int(idx) if pd.notna(idx) else 0}",
            "company_name": r.get("corp_name") or r.get("company_name_xml"),
            "stock_code": r.get("stock_code") or r.get("stock_code_xml"),
            "corp_code": r.get("corp_code"),
            "corp_cls": r.get("corp_cls"),
            "filing_id": rcept_no,
            "filing_date": r.get("report_reference_date_iso") or r.get("reporting_obligation_date_iso"),
            "transaction_date": r.get("txn_date_iso"),
            "filing_group": r.get("filing_group"),
            "report_nm": r.get("report_nm") or r.get("doc_name"),
            "correction_flag": "정정" in str(r.get("report_nm") or r.get("doc_name") or ""),
            "full_name": r.get("filer_name_kr"),
            "full_name_hanja_latin": r.get("filer_name_hanja_latin"),
            "filer_id_partial": r.get("filer_id_partial"),
            "raw_role_text": (r.get("position_title_raw") or r.get("major_shareholder_text") or ""),
            "standardized_role": std_role,
            "insider_seniority_score": seniority,
            "job_title": r.get("position_title_raw"),
            "registration_status_code": r.get("registration_status_code"),
            "appointment_date": r.get("appointment_date_iso"),
            "person_or_entity": _entity_kind(r.get("filer_type_code"), r.get("filer_type_raw")),
            "is_major_shareholder": (r.get("major_shareholder_text") or "") not in ("", "-", "nan"),
            "major_shareholder_code": r.get("major_shareholder_code"),
            "transaction_type": txn_type,
            "transaction_reason": r.get("txn_reason_raw"),
            "transaction_reason_code": r.get("txn_reason_code"),
            "buy_sell_indicator": bsi,
            "discretionary_class": disc,
            "open_market_flag": open_market,
            "shares_before": r.get("txn_shares_before"),
            "shares_changed": shares_changed,
            "shares_after": r.get("txn_shares_after"),
            "transaction_price": price,
            "transaction_value": txn_value,
            "ownership_after_pct": None,
            "ownership_change_pct": None,
            "ctr_shares_after": None,
            "ctr_ownership_after_pct": None,
            "filer_address": r.get("filer_address"),
            "contact_name": r.get("contact_name"),
            "contact_department": r.get("contact_department_raw"),
            "contact_position": r.get("contact_position_raw"),
            "contact_phone": r.get("contact_phone"),
            "contact_email": r.get("contact_email"),
            "source_endpoint": "raw_xml",
            "extraction_confidence": conf,
            "manual_review_required": manual,
            "source_link": _dart_link(rcept_no),
            "quarter_label": label,
        })
    return pd.DataFrame(out_rows, columns=OUTPUT_COLS)


def _build_from_structured(struct_df: pd.DataFrame, list_df: pd.DataFrame, label: str, only_groups: set[str]) -> pd.DataFrame:
    if struct_df.empty:
        return pd.DataFrame(columns=OUTPUT_COLS)
    struct_df = struct_df.copy()
    struct_df["rcept_no"] = struct_df["rcept_no"].astype(str)
    meta = list_df[["rcept_no", "filing_group"]].drop_duplicates("rcept_no")
    df = struct_df.merge(meta, on="rcept_no", how="left")
    df = df[df["filing_group"].isin(only_groups)].copy()
    out_rows = []
    for _, r in df.iterrows():
        purpose = r.get("transaction_purpose", "") or ""
        txn_type, disc, open_market = _reason_classify(None, purpose, r.get("shares_changed"))
        bsi = _bsi(txn_type)
        std_role, seniority = _norm_role(r.get("raw_position_text"), r.get("raw_role_text"))
        source = r.get("source_endpoint")
        conf, missing = _confidence(r.to_dict(), source)
        manual = "yes" if txn_type == "unknown" or conf == "low" else "no"
        rcept_no = str(r["rcept_no"])
        out_rows.append({
            "event_id": f"{rcept_no}-struct",
            "company_name": r.get("corp_name"),
            "stock_code": r.get("stock_code"),
            "corp_code": r.get("corp_code"),
            "corp_cls": r.get("corp_cls"),
            "filing_id": rcept_no,
            "filing_date": r.get("filing_date"),
            "transaction_date": None,  # not given by structured endpoints
            "filing_group": r.get("filing_group"),
            "report_nm": r.get("report_nm"),
            "correction_flag": "정정" in str(r.get("report_nm") or ""),
            "full_name": r.get("filer_name_raw"),
            "full_name_hanja_latin": None,
            "filer_id_partial": None,
            "raw_role_text": (r.get("raw_position_text") or r.get("raw_role_text") or ""),
            "standardized_role": std_role,
            "insider_seniority_score": seniority,
            "job_title": r.get("raw_position_text"),
            "registration_status_code": r.get("exec_registration_status"),
            "appointment_date": None,
            "person_or_entity": "unknown",
            "is_major_shareholder": (r.get("raw_role_text") or "") not in ("", "-", "nan"),
            "major_shareholder_code": None,
            "transaction_type": txn_type,
            "transaction_reason": purpose,
            "transaction_reason_code": None,
            "buy_sell_indicator": bsi,
            "discretionary_class": disc,
            "open_market_flag": open_market,
            "shares_before": None,
            "shares_changed": r.get("shares_changed"),
            "shares_after": r.get("shares_after"),
            "transaction_price": None,
            "transaction_value": None,
            "ownership_after_pct": r.get("ownership_after_pct"),
            "ownership_change_pct": r.get("ownership_change_pct"),
            "ctr_shares_after": r.get("ctr_shares_after"),
            "ctr_ownership_after_pct": r.get("ctr_ownership_after_pct"),
            "filer_address": None,
            "contact_name": None, "contact_department": None, "contact_position": None,
            "contact_phone": None, "contact_email": None,
            "source_endpoint": source,
            "extraction_confidence": conf,
            "manual_review_required": manual,
            "source_link": _dart_link(rcept_no),
            "quarter_label": label,
        })
    return pd.DataFrame(out_rows, columns=OUTPUT_COLS)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    args = ap.parse_args()
    list_df = pd.read_csv(PROCESSED_Q / f"{args.label}_filtered.csv",
                          dtype={"rcept_no": str, "corp_code": str, "stock_code": str})
    struct_path = PROCESSED_Q / f"{args.label}_events.csv"
    raw_path = PROCESSED_Q / f"{args.label}_raw_xml_events.csv"
    struct_df = pd.read_csv(struct_path, dtype={"rcept_no": str}, low_memory=False) if struct_path.exists() else pd.DataFrame()
    raw_df = pd.read_csv(raw_path, dtype={"rcept_no": str}, low_memory=False) if raw_path.exists() else pd.DataFrame()
    LOG.info(f"loaded structured={len(struct_df)} raw_xml={len(raw_df)} filtered={len(list_df)}")

    raw_for_insider = raw_df[raw_df["status"].astype(str).eq("OK")] if not raw_df.empty else raw_df
    raw_unified = _build_from_raw_xml(raw_for_insider, list_df, args.label)
    raw_unified = raw_unified[raw_unified["filing_group"].isin({"insider_ownership", "trading_plan", "other_insider_related"})]

    struct_unified = _build_from_structured(
        struct_df, list_df, args.label,
        only_groups={"major_holding"},
    )

    raw_rcept = set(raw_unified["filing_id"].unique())
    elestock_backfill = _build_from_structured(
        struct_df[struct_df["source_endpoint"] == "elestock"] if not struct_df.empty else struct_df,
        list_df, args.label,
        only_groups={"insider_ownership", "trading_plan", "other_insider_related"},
    )
    elestock_backfill = elestock_backfill[~elestock_backfill["filing_id"].isin(raw_rcept)]
    elestock_backfill["extraction_confidence"] = "low"
    elestock_backfill["manual_review_required"] = "yes"

    unified = pd.concat([raw_unified, struct_unified, elestock_backfill], ignore_index=True)
    unified = unified.sort_values(["filing_date", "filing_id", "event_id"]).reset_index(drop=True)

    out_q = PROCESSED_Q / f"{args.label}_unified_events.csv"
    unified.to_csv(out_q, index=False)
    LOG.info(f"wrote {out_q} ({len(unified)} rows)")

    union_path = PROCESSED / "dart_insider_events.csv"
    unified.to_csv(union_path, index=False)
    LOG.info(f"wrote {union_path} (pilot scope: {args.label} only)")

    print()
    print("=== unified event panel summary ===")
    print(f"total events: {len(unified)}")
    print()
    print("by source_endpoint:")
    print(unified["source_endpoint"].value_counts())
    print()
    print("by filing_group:")
    print(unified["filing_group"].value_counts())
    print()
    print("by transaction_type:")
    print(unified["transaction_type"].value_counts())
    print()
    print("by buy_sell_indicator:")
    print(unified["buy_sell_indicator"].value_counts())
    print()
    print("extraction_confidence:")
    print(unified["extraction_confidence"].value_counts())
    print()
    print("manual_review_required:")
    print(unified["manual_review_required"].value_counts())
    print()
    print("standardized_role (top 15):")
    print(unified["standardized_role"].value_counts().head(15))


if __name__ == "__main__":
    main()
