from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA = PROJECT_ROOT / "data"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
MERGED = DATA / "merged"
REFERENCE = DATA / "reference"
LOGS = PROJECT_ROOT / "logs"
REPORTS = PROJECT_ROOT / "reports"

DISCLOSURE_LISTS_Q = RAW / "disclosure_lists" / "quarterly"
DISCLOSURE_LISTS_M = RAW / "disclosure_lists" / "monthly_fallback"
FILINGS_XML = RAW / "filings_xml"
FILINGS_HTML = RAW / "filings_html"
ATTACHMENTS = RAW / "attachments"
PROCESSED_Q = PROCESSED / "quarterly"

DART_BASE = "https://opendart.fss.or.kr/api"
ENDPOINT_CORP_CODE = f"{DART_BASE}/corpCode.xml"
ENDPOINT_LIST = f"{DART_BASE}/list.json"
ENDPOINT_DOCUMENT = f"{DART_BASE}/document.xml"
ENDPOINT_ELESTOCK = f"{DART_BASE}/elestock.json"
ENDPOINT_MAJORSTOCK = f"{DART_BASE}/majorstock.json"

PBLNTF_TY_EQUITY = "D"
PBLNTF_TY_EXCHANGE = "I"

INSIDER_REPORT_KEYWORDS_KO = [
    "임원ㆍ주요주주",
    "임원·주요주주",
    "특정증권등소유",
    "특정증권등 거래계획",
    "주식등의대량보유",
    "주식등의 대량보유",
    "대량보유상황",
    "대량보유 상황",
]

DEFAULT_RATE_LIMIT_RPS = 4.0
DEFAULT_PAGE_COUNT = 100
DEFAULT_TIMEOUT = 30
RETRY_MAX = 5
RETRY_BACKOFF_BASE = 1.5


def get_api_key() -> str:
    key_file = Path.home() / ".dart_key"
    if key_file.exists():
        key = key_file.read_text().strip()
        if key:
            return key
    env_key = os.environ.get("OPENDART_API_KEY", "").strip()
    if env_key:
        return env_key
    raise RuntimeError(
        "OPENDART_API_KEY not found. Place key in ~/.dart_key or export OPENDART_API_KEY."
    )
