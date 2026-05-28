"""Stub: build the unified event panel from quarterly parsed files.
Implemented for the pilot to concatenate quarterly outputs and apply role normalization.
Full derived-feature build comes after pilot approval (Phase 9).
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import PROCESSED_Q, PROCESSED
from utils import setup_logger
from normalize_insider_names import apply_to_df

LOG = setup_logger("build_event_panel")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="*_events.csv")
    args = ap.parse_args()
    files = sorted(PROCESSED_Q.glob(args.glob))
    if not files:
        LOG.warning(f"no files matched {args.glob} in {PROCESSED_Q}")
        return
    frames = [pd.read_csv(f, dtype={"rcept_no": str, "corp_code": str, "stock_code": str}) for f in files]
    df = pd.concat(frames, ignore_index=True, sort=False)
    df = apply_to_df(df)
    out = PROCESSED / "dart_insider_events.csv"
    df.to_csv(out, index=False)
    LOG.info(f"wrote {out} ({len(df)} rows from {len(files)} quarter files)")


if __name__ == "__main__":
    main()
