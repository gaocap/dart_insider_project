"""Map raw DART role text to a standardized insider category.

Preserves raw text in raw_role_text; adds standardized_role and seniority_score.
Stub for the pilot — extended in scaling phase.
"""
from __future__ import annotations
import pandas as pd

ROLE_RULES: list[tuple[str, str, int]] = [
    ("사실상지배주주", "De Facto Controlling Shareholder", 9),
    ("최대주주", "Controlling Shareholder", 9),
    ("10%이상주주", "10%+ Shareholder", 7),
    ("5%이상주주", "5%+ Shareholder", 6),
    ("대표이사", "CEO / Representative Director", 10),
    ("회장", "Chairman", 10),
    ("부회장", "Vice Chairman", 9),
    ("사장", "President", 9),
    ("부사장", "Vice President", 7),
    ("전무", "Executive Managing Director", 7),
    ("상무이사", "Managing Director (Registered)", 7),
    ("상무", "Managing Director", 6),
    ("사외이사", "Outside Director", 4),
    ("이사", "Director", 5),
    ("감사위원", "Audit Committee Member", 5),
    ("감사", "Auditor", 5),
    ("CFO", "CFO", 8),
    ("재무", "Finance Executive", 7),
    ("주요주주", "Major Shareholder", 6),
    ("특수관계인", "Related Party", 4),
    ("친인척", "Family Member", 4),
    ("계열회사", "Affiliate (Corporate Entity)", 3),
    ("COO", "COO", 7),
    ("CTO", "CTO", 7),
    ("CMO", "CMO", 6),
    ("CSO", "CSO", 6),
    ("임원", "Executive Officer", 6),
    ("직원", "Employee", 2),
]


def normalize(raw_role: str) -> tuple[str, int]:
    if not isinstance(raw_role, str) or not raw_role.strip():
        return ("unknown", 0)
    for kw, label, score in ROLE_RULES:
        if kw in raw_role:
            return (label, score)
    return ("unknown", 0)


def apply_to_df(df: pd.DataFrame, raw_col: str = "raw_role_text") -> pd.DataFrame:
    if raw_col not in df.columns:
        df["standardized_role"] = "unknown"
        df["insider_seniority_score"] = 0
        return df
    pairs = df[raw_col].apply(normalize)
    df["standardized_role"] = [p[0] for p in pairs]
    df["insider_seniority_score"] = [p[1] for p in pairs]
    return df
