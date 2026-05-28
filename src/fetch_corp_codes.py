"""Download Open DART corpCode.xml, write corp_codes.csv and company_master.csv."""
from __future__ import annotations
import io
import zipfile
import xml.etree.ElementTree as ET
import pandas as pd
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

from config import ENDPOINT_CORP_CODE, REFERENCE
from utils import dart_get, setup_logger

LOG = setup_logger("fetch_corp_codes")


def main() -> None:
    REFERENCE.mkdir(parents=True, exist_ok=True)
    LOG.info("downloading corpCode.xml zip")
    blob = dart_get(ENDPOINT_CORP_CODE, params={}, logger=LOG, expect="bytes")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        LOG.info(f"zip contents: {names}")
        with z.open(names[0]) as f:
            xml_bytes = f.read()
    root = ET.fromstring(xml_bytes)
    rows = []
    for el in root.iter("list"):
        rows.append({
            "corp_code": (el.findtext("corp_code") or "").strip(),
            "corp_name": (el.findtext("corp_name") or "").strip(),
            "corp_eng_name": (el.findtext("corp_eng_name") or "").strip(),
            "stock_code": (el.findtext("stock_code") or "").strip(),
            "modify_date": (el.findtext("modify_date") or "").strip(),
        })
    df = pd.DataFrame(rows)
    LOG.info(f"parsed {len(df):,} corp records; {df['stock_code'].astype(bool).sum():,} listed")
    full_path = REFERENCE / "corp_codes.csv"
    df.to_csv(full_path, index=False)
    LOG.info(f"wrote {full_path} ({len(df):,} rows)")

    listed = df[df["stock_code"].str.len() > 0].copy()
    listed["yf_symbol_ks"] = listed["stock_code"] + ".KS"
    listed["yf_symbol_kq"] = listed["stock_code"] + ".KQ"
    master_path = REFERENCE / "company_master.csv"
    listed.to_csv(master_path, index=False)
    LOG.info(f"wrote {master_path} ({len(listed):,} rows)")


if __name__ == "__main__":
    main()
