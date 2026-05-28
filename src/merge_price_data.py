"""Stub: merge DART event panel with existing price_panel.parquet + benchmarks.parquet.
Implemented in Phase 10 after pilot approval.
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils import setup_logger

LOG = setup_logger("merge_price_data")


def main() -> None:
    LOG.info("Phase 10 stub — implementation pending pilot approval and finalized event panel schema.")


if __name__ == "__main__":
    main()
