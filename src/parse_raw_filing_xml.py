"""Extract rich fields from raw DART filing XML (dart4.xsd) by ACODE / AUNIT.

DART tags every semantic value cell as either:
  <TE ACODE="..."> ...text... </TE>   (typed element; ACODE is the field code)
  <TU AUNIT="..." AUNITVALUE="..."> ...text... </TU>   (typed unit)

Filer fields are emitted once per filing; transaction fields appear once per
trade row inside the RPT_RSN table.  We extract by code, not by position,
which is robust to schema layout drift.

Schema currently supported:
  - 임원ㆍ주요주주 특정증권등 소유상황보고서 (insider_ownership)
  - corrections of the above ([기재정정]/[첨부정정])
  - 임원ㆍ주요주주 특정증권등 거래계획보고서 (trading_plan) — partial; reuses filer fields
  - 주식등의대량보유상황보고서 (major_holding) — left blank; structurally different

Where the schema does not match insider_ownership / trading_plan, the row is
emitted with status=NON_INSIDER_SCHEMA and downstream consumers use the
structured /api/majorstock.json endpoint for major_holding events instead.
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path
import xml.etree.ElementTree as ET
import pandas as pd

try:
    from lxml import etree as LET  # for recover-mode fallback
    _HAS_LXML = True
except Exception:
    _HAS_LXML = False

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import FILINGS_XML, PROCESSED_Q, LOGS
from utils import setup_logger, now_iso, append_log_row

LOG = setup_logger("parse_raw_filing_xml")


# --- field maps ---

FILER_ACODE = {
    "IFR_NM": "filer_name_kr",
    "IFR_NM_HJ": "filer_name_hanja_latin",
    "IFR_ID2": "filer_id_partial",
    "IFR_ADR2": "filer_address",
    "STF_PSM": "position_title_raw",
    "RSP_MAN": "contact_name",
    "RSP_MAN_DPT": "contact_department_raw",
    "RSP_MAN_DPT2": "contact_department_raw",
    "RSP_MAN_PST": "contact_position_raw",
    "RSP_MAN_PHN2": "contact_phone",
    "RSP_MAN_FAX": "contact_fax",
    "RSP_MAN_EML": "contact_email",
    "CRP_NM": "company_name_xml",
    "CRP_CD": "stock_code_xml",
}

FILER_AUNIT = {
    "RPT_DST": ("report_type_dst", "report_type_dst_value"),
    "IFR_TP": ("filer_type_raw", "filer_type_code"),
    "STF_RYN": ("registration_status_raw", "registration_status_code"),
    "STF_APT_DT": ("appointment_date_text", "appointment_date_aunit"),
    "STF_RET_DT": ("retirement_date_text", "retirement_date_aunit"),
    "MAIN_SH": ("major_shareholder_text", "major_shareholder_code"),
    "RPT_RSP_DT": ("reporting_obligation_date_text", "reporting_obligation_date_aunit"),
    "RPT_REF_DT": ("report_reference_date_text", "report_reference_date_aunit"),
}

TXN_ACODE = {
    "BFR_STK_CNT": "txn_shares_before",
    "MDF_STK_CNT": "txn_shares_changed",
    "AFR_STK_CNT": "txn_shares_after",
    "ACI_AMT2": "txn_price",
    "RMK": "txn_note",
}

TXN_AUNIT = {
    "RPT_RSN": ("txn_reason_raw", "txn_reason_code"),
    "MDF_DM": ("txn_date_text", "txn_date_aunit"),
    "STR_KND": ("txn_security_type_raw", "txn_security_type_code"),
}

SUMMARY_ACODES = {"BFR_STK_SUM", "MDF_STK_SUM", "AFR_STK_SUM", "ACI_AMT_SUM2", "SUM_RMK"}


# --- helpers ---

def _text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _normalize_date_aunit(v: str) -> str:
    s = re.sub(r"[^\d]", "", v or "")
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return v


def _to_int(s: str) -> int | None:
    if not s or s.strip() in ("-", ""):
        return None
    s = re.sub(r"[^\d\-]", "", s)
    if not s or s == "-":
        return None
    try:
        return int(s)
    except Exception:
        return None


def _collect_filer(root: ET.Element) -> dict:
    out: dict = {}
    for te in root.iter("TE"):
        ac = te.get("ACODE")
        if ac in FILER_ACODE:
            key = FILER_ACODE[ac]
            if key not in out:
                out[key] = _text(te)
    for tu in root.iter("TU"):
        au = tu.get("AUNIT")
        if au in FILER_AUNIT:
            text_key, code_key = FILER_AUNIT[au]
            if text_key not in out:
                out[text_key] = _text(tu)
                out[code_key] = tu.get("AUNITVALUE", "")
    if "appointment_date_aunit" in out and out["appointment_date_aunit"]:
        out["appointment_date_iso"] = _normalize_date_aunit(out["appointment_date_aunit"])
    if "retirement_date_aunit" in out and out["retirement_date_aunit"]:
        out["retirement_date_iso"] = _normalize_date_aunit(out["retirement_date_aunit"])
    if "reporting_obligation_date_aunit" in out and out["reporting_obligation_date_aunit"]:
        out["reporting_obligation_date_iso"] = _normalize_date_aunit(out["reporting_obligation_date_aunit"])
    if "report_reference_date_aunit" in out and out["report_reference_date_aunit"]:
        out["report_reference_date_iso"] = _normalize_date_aunit(out["report_reference_date_aunit"])
    return out


def _find_rpt_rsn_table(root: ET.Element) -> ET.Element | None:
    for g in root.iter("TABLE-GROUP"):
        if g.get("ACLASS") == "RPT_RSN":
            for t in g.iter("TABLE"):
                return t
    return None


def _collect_transactions(root: ET.Element) -> list[dict]:
    table = _find_rpt_rsn_table(root)
    if table is None:
        return []
    txns: list[dict] = []
    tbody = next(iter(table.iter("TBODY")), None)
    if tbody is None:
        return []
    for tr in tbody.iter("TR"):
        row: dict = {}
        is_summary = False
        for te in tr.iter("TE"):
            ac = te.get("ACODE")
            if ac in SUMMARY_ACODES:
                is_summary = True
                break
            if ac in TXN_ACODE:
                key = TXN_ACODE[ac]
                row[key] = _text(te)
        if is_summary:
            continue
        for tu in tr.iter("TU"):
            au = tu.get("AUNIT")
            if au in TXN_AUNIT:
                text_key, code_key = TXN_AUNIT[au]
                row[text_key] = _text(tu)
                row[code_key] = tu.get("AUNITVALUE", "")
        if not row:
            continue
        if row.get("txn_date_aunit"):
            row["txn_date_iso"] = _normalize_date_aunit(row["txn_date_aunit"])
        for k in ("txn_shares_before", "txn_shares_changed", "txn_shares_after", "txn_price"):
            if k in row:
                row[k] = _to_int(row[k])
        txns.append(row)
    return txns


# --- entry points ---

def parse_one(rcept_no: str) -> dict:
    folder = FILINGS_XML / rcept_no
    if not folder.exists():
        return {"rcept_no": rcept_no, "status": "MISSING_FOLDER"}
    xml_files = [p for p in folder.glob("*.xml")]
    if not xml_files:
        return {"rcept_no": rcept_no, "status": "NO_XML"}
    primary = xml_files[0]
    raw_text = primary.read_text(encoding="utf-8")
    root: ET.Element | None = None
    recovered = False
    try:
        root = ET.fromstring(raw_text)
    except Exception:
        if _HAS_LXML:
            try:
                parser = LET.XMLParser(recover=True, encoding="utf-8")
                lroot = LET.fromstring(raw_text.encode("utf-8"), parser=parser)
                if lroot is not None:
                    # serialize lxml tree and parse back via stdlib ET for downstream API
                    root = ET.fromstring(LET.tostring(lroot, encoding="utf-8"))
                    recovered = True
            except Exception as e:
                return {"rcept_no": rcept_no, "status": "PARSE_ERROR", "error": f"lxml-recover: {str(e)[:160]}"}
        if root is None:
            return {"rcept_no": rcept_no, "status": "PARSE_ERROR", "error": "ET failed; no lxml"}
    doc_name_el = root.find(".//DOCUMENT-NAME")
    doc_name = _text(doc_name_el)
    is_insider_schema = ("임원" in doc_name and "주요주주" in doc_name) or "거래계획" in doc_name
    if not is_insider_schema:
        return {"rcept_no": rcept_no, "status": "NON_INSIDER_SCHEMA", "doc_name": doc_name}
    filer = _collect_filer(root)
    txns = _collect_transactions(root)
    base = {
        "rcept_no": rcept_no,
        "status": "OK",
        "doc_name": doc_name,
        "n_transactions_in_filing": len(txns),
        "xml_recovered_flag": recovered,
        **filer,
    }
    return {**base, "transactions": txns}


def explode(parsed: dict) -> list[dict]:
    txns = parsed.pop("transactions", []) or []
    if not txns:
        row = dict(parsed)
        row["has_transactions"] = False
        return [row]
    out = []
    for i, t in enumerate(txns):
        row = dict(parsed)
        row.update(t)
        row["txn_index_in_filing"] = i
        row["has_transactions"] = True
        out.append(row)
    return out


def run(rcept_nos: list[str], label: str) -> pd.DataFrame:
    rows: list[dict] = []
    log_path = LOGS / f"parse_raw_xml_{label}.csv"
    stats: dict[str, int] = {}
    for i, rno in enumerate(rcept_nos, 1):
        parsed = parse_one(rno)
        st = parsed.get("status", "?")
        stats[st] = stats.get(st, 0) + 1
        append_log_row(log_path, {
            "ts": now_iso(), "rcept_no": rno, "status": st,
            "n_transactions": parsed.get("n_transactions_in_filing", 0),
        })
        if st == "OK":
            rows.extend(explode(parsed))
        if i % 100 == 0 or i == len(rcept_nos):
            LOG.info(f"{i}/{len(rcept_nos)} parsed; stats={stats}")
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipts-csv", required=True)
    ap.add_argument("--label", required=True)
    args = ap.parse_args()
    df_in = pd.read_csv(args.receipts_csv, dtype={"rcept_no": str})
    rnos = df_in["rcept_no"].dropna().astype(str).unique().tolist()
    LOG.info(f"parsing raw XML for {len(rnos)} receipts (label={args.label})")
    df = run(rnos, args.label)
    out_path = PROCESSED_Q / f"{args.label}_raw_xml_events.csv"
    df.to_csv(out_path, index=False)
    LOG.info(f"wrote {out_path} ({len(df)} rows)")


if __name__ == "__main__":
    main()
