"""Download original filing documents via /api/document.xml.

Skips already-downloaded receipts. Stores raw zip + extracted XML/HTML under
data/raw/filings_xml/<rcept_no>/ and writes a per-run log.
"""
from __future__ import annotations
import argparse
import io
import sys
import zipfile
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import ENDPOINT_DOCUMENT, FILINGS_XML, FILINGS_HTML, LOGS
from utils import dart_get, setup_logger, append_log_row, now_iso

LOG = setup_logger("download_filings")


def already_downloaded(rcept_no: str) -> bool:
    return (FILINGS_XML / rcept_no).exists()


def download_one(rcept_no: str) -> dict:
    target = FILINGS_XML / rcept_no
    if target.exists():
        return {"rcept_no": rcept_no, "status": "SKIP_EXISTS", "files": 0, "error": ""}
    try:
        blob = dart_get(ENDPOINT_DOCUMENT, params={"rcept_no": rcept_no}, logger=LOG, expect="bytes")
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{rcept_no}.zip").write_bytes(blob)
        files_written = 0
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                for name in z.namelist():
                    safe = name.replace("/", "_").replace("\\", "_")
                    (target / safe).write_bytes(z.read(name))
                    files_written += 1
        except zipfile.BadZipFile:
            (target / f"{rcept_no}.bin").write_bytes(blob)
            files_written = 1
        return {"rcept_no": rcept_no, "status": "OK", "files": files_written, "error": ""}
    except Exception as e:
        return {"rcept_no": rcept_no, "status": "ERROR", "files": 0, "error": str(e)[:300]}


def run(rcept_nos: list[str], label: str) -> pd.DataFrame:
    FILINGS_XML.mkdir(parents=True, exist_ok=True)
    log_path = LOGS / f"download_filings_{label}.csv"
    out = []
    for i, rno in enumerate(rcept_nos, 1):
        res = download_one(rno)
        out.append(res)
        append_log_row(log_path, {"ts": now_iso(), **res})
        if i % 25 == 0 or i == len(rcept_nos):
            ok = sum(1 for r in out if r["status"] == "OK")
            sk = sum(1 for r in out if r["status"] == "SKIP_EXISTS")
            er = sum(1 for r in out if r["status"] == "ERROR")
            LOG.info(f"{i}/{len(rcept_nos)}: ok={ok} skip={sk} err={er}")
    return pd.DataFrame(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-csv", required=True, help="Path to filtered disclosure list CSV with a rcept_no column")
    ap.add_argument("--limit", type=int, default=0, help="Stop after N receipts (0 = no limit)")
    ap.add_argument("--label", default="run", help="Suffix for log file")
    args = ap.parse_args()
    df = pd.read_csv(args.list_csv, dtype={"rcept_no": str})
    rnos = df["rcept_no"].dropna().astype(str).unique().tolist()
    if args.limit > 0:
        rnos = rnos[: args.limit]
    LOG.info(f"downloading {len(rnos)} receipts (label={args.label})")
    res = run(rnos, args.label)
    LOG.info(f"summary: {res['status'].value_counts().to_dict()}")


if __name__ == "__main__":
    main()
