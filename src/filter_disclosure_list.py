"""Apply report_nm keyword filter to a raw disclosure list and emit:
  - filtered CSV (only insider-relevant filings)
  - report_name_mapping.csv (cumulative; row per distinct raw report_nm)
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import INSIDER_REPORT_KEYWORDS_KO, REFERENCE, PROCESSED_Q
from utils import setup_logger, keyword_hit

LOG = setup_logger("filter_disclosure_list")


REPORT_NAME_TRANSLATIONS = {
    "임원ㆍ주요주주특정증권등소유상황보고서": ("Executive/Major-Shareholder Specific Securities Ownership Report", "insider_ownership"),
    "임원·주요주주특정증권등소유상황보고서": ("Executive/Major-Shareholder Specific Securities Ownership Report", "insider_ownership"),
    "임원ㆍ주요주주특정증권등거래계획보고서": ("Executive/Major-Shareholder Trading Plan Report", "trading_plan"),
    "임원·주요주주특정증권등거래계획보고서": ("Executive/Major-Shareholder Trading Plan Report", "trading_plan"),
    "주식등의대량보유상황보고서(일반)": ("Significant Holdings Report (General, 5% rule)", "major_holding"),
    "주식등의대량보유상황보고서(약식)": ("Significant Holdings Report (Short form, 5% rule)", "major_holding"),
    "주식등의 대량보유상황보고서": ("Significant Holdings Report (5% rule)", "major_holding"),
    "주식등의대량보유상황보고서": ("Significant Holdings Report (5% rule)", "major_holding"),
}


def classify(report_nm: str) -> tuple[str, str, str, str]:
    """Returns (filing_group, include_flag, eng_name, reason)."""
    if not isinstance(report_nm, str):
        return ("unknown", "no", "", "missing report_nm")
    # exact match in translation table
    for raw, (eng, group) in REPORT_NAME_TRANSLATIONS.items():
        if raw in report_nm:
            return (group, "yes", eng, "exact translation match")
    hit = keyword_hit(report_nm, INSIDER_REPORT_KEYWORDS_KO)
    if hit:
        return ("other_insider_related", "yes", "", f"keyword hit: {hit}")
    return ("other_equity_disclosure", "no", "", "no insider keyword")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-csv", required=True)
    ap.add_argument("--label", required=True)
    args = ap.parse_args()
    df = pd.read_csv(args.list_csv, dtype={"rcept_no": str, "corp_code": str, "stock_code": str})
    LOG.info(f"loaded {len(df)} rows from {args.list_csv}")
    classified = df["report_nm"].astype(str).apply(classify)
    df["filing_group"] = [c[0] for c in classified]
    df["include_flag"] = [c[1] for c in classified]
    df["report_nm_eng"] = [c[2] for c in classified]
    df["filter_reason"] = [c[3] for c in classified]

    PROCESSED_Q.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_Q / f"{args.label}_filtered.csv"
    filt = df[df["include_flag"] == "yes"].copy()
    filt.to_csv(out_path, index=False)
    LOG.info(f"wrote {out_path} ({len(filt)} kept of {len(df)})")
    LOG.info("filing_group counts (kept):\n" + str(filt["filing_group"].value_counts()))

    # update cumulative mapping
    REFERENCE.mkdir(parents=True, exist_ok=True)
    mapping_path = REFERENCE / "report_name_mapping.csv"
    new_map = df[["report_nm", "filing_group", "include_flag", "report_nm_eng", "filter_reason"]].rename(
        columns={"report_nm": "raw_report_name"}
    ).drop_duplicates("raw_report_name")
    if mapping_path.exists():
        prev = pd.read_csv(mapping_path)
        combined = pd.concat([prev, new_map], ignore_index=True).drop_duplicates("raw_report_name", keep="last")
    else:
        combined = new_map
    combined.to_csv(mapping_path, index=False)
    LOG.info(f"wrote {mapping_path} ({len(combined)} distinct raw names)")


if __name__ == "__main__":
    main()
