from __future__ import annotations
import logging
import time
import json
import re
from pathlib import Path
from typing import Any, Iterable
from datetime import datetime
import requests

from config import (
    LOGS,
    DEFAULT_TIMEOUT,
    DEFAULT_RATE_LIMIT_RPS,
    RETRY_MAX,
    RETRY_BACKOFF_BASE,
    get_api_key,
)


def setup_logger(name: str) -> logging.Logger:
    LOGS.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    fh = logging.FileHandler(LOGS / f"{name}.log")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


class RateLimiter:
    def __init__(self, rps: float = DEFAULT_RATE_LIMIT_RPS):
        self.min_interval = 1.0 / rps if rps > 0 else 0
        self._last = 0.0

    def wait(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last = time.monotonic()


_LIMITER = RateLimiter()


def redact(s: str) -> str:
    key = get_api_key()
    return s.replace(key, "<REDACTED>") if key else s


def dart_get(
    url: str,
    params: dict,
    logger: logging.Logger,
    expect: str = "json",
    limiter: RateLimiter | None = None,
) -> Any:
    p = dict(params)
    p["crtfc_key"] = get_api_key()
    lim = limiter or _LIMITER
    last_err: Exception | None = None
    for attempt in range(1, RETRY_MAX + 1):
        lim.wait()
        try:
            resp = requests.get(url, params=p, timeout=DEFAULT_TIMEOUT)
            if resp.status_code == 429:
                wait = RETRY_BACKOFF_BASE ** attempt
                logger.warning(f"429 rate-limited, sleeping {wait:.1f}s (attempt {attempt})")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            if expect == "json":
                data = resp.json()
                status = data.get("status")
                if status == "020":
                    raise RuntimeError("DART status 020: rate limit exceeded for the day")
                if status == "010":
                    raise RuntimeError("DART status 010: invalid API key")
                return data
            return resp.content
        except Exception as e:
            last_err = e
            wait = RETRY_BACKOFF_BASE ** attempt
            safe_msg = redact(str(e))
            logger.warning(f"attempt {attempt}/{RETRY_MAX} failed: {safe_msg}; retry in {wait:.1f}s")
            time.sleep(wait)
    raise RuntimeError(f"dart_get failed after {RETRY_MAX} attempts: {redact(str(last_err))}")


def quarter_label(year: int, q: int) -> str:
    return f"{year}_Q{q}"


def quarter_dates(year: int, q: int) -> tuple[str, str]:
    starts = {1: (1, 1), 2: (4, 1), 3: (7, 1), 4: (10, 1)}
    ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    sm, sd = starts[q]
    em, ed = ends[q]
    return f"{year}{sm:02d}{sd:02d}", f"{year}{em:02d}{ed:02d}"


def month_dates(year: int, month: int) -> tuple[str, str]:
    from calendar import monthrange
    last = monthrange(year, month)[1]
    return f"{year}{month:02d}01", f"{year}{month:02d}{last:02d}"


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2))


def append_log_row(path: Path, row: dict) -> None:
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row.keys()))
        if new:
            w.writeheader()
        w.writerow(row)


def now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


_HANGUL_RE = re.compile(r"[가-힣]")


def is_korean(s: str) -> bool:
    return bool(s) and bool(_HANGUL_RE.search(s))


def keyword_hit(text: str, keywords: Iterable[str]) -> str | None:
    if not text:
        return None
    for kw in keywords:
        if kw in text:
            return kw
    return None
