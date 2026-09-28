from __future__ import annotations

import json

from .core import utc
from .errors import LakeError


def _common(source, evidence, observed):
    return {"source_id": source, "evidence_ids": [evidence], "first_observed_at": observed}


def parse_sec_tickers(body, evidence, observed):
    """Current SEC ticker/CIK/exchange snapshot; not historical ticker validity."""
    data = json.loads(body)
    if data.get("fields") != ["cik", "name", "ticker", "exchange"]:
        raise LakeError("SOURCE_SCHEMA_ERROR", "Unexpected SEC ticker file fields")
    rows = []
    for cik, name, ticker, exchange in data["data"]:
        if not isinstance(cik, int) or not isinstance(ticker, str) or not ticker:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid SEC ticker row")
        rows.append(
            {
                **_common("sec", evidence, observed),
                "cik": f"{cik:010d}",
                "issuer_id": f"sec-cik-{cik:010d}",
                "source_symbol": ticker,
                "exchange": exchange,
                "name": name,
                "snapshot_date": utc(observed).date(),
                "quality_flags": ["current_snapshot_only"],
            }
        )
    if not rows:
        raise LakeError("NO_DATA", "Empty SEC ticker file")
    return {"issuer_ticker_observations": rows}


def parse_openfigi(body, evidence, observed, jobs):
    """One response element per job; unmatched jobs stay only in the retained evidence."""
    data = json.loads(body)
    if not isinstance(data, list) or len(data) != len(jobs):
        raise LakeError("SOURCE_SCHEMA_ERROR", "OpenFIGI response does not align with jobs")
    rows = []
    for job, result in zip(jobs, data, strict=True):
        if "error" in result:
            raise LakeError("SOURCE_UNAVAILABLE", "OpenFIGI rejected a mapping job")
        for item in result.get("data", []):
            rows.append(
                {
                    **_common("openfigi", evidence, observed),
                    "query_symbol": job["idValue"],
                    "query_exchange": job.get("exchCode") or "",
                    "figi": item["figi"],
                    "composite_figi": item.get("compositeFIGI"),
                    "share_class_figi": item.get("shareClassFIGI"),
                    "ticker": item.get("ticker"),
                    "exch_code": item.get("exchCode"),
                    "name": item.get("name"),
                    "security_type": item.get("securityType"),
                    "security_type2": item.get("securityType2"),
                    "market_sector": item.get("marketSector"),
                    "snapshot_date": utc(observed).date(),
                    "quality_flags": ["current_snapshot_only"],
                }
            )
    return {"figi_observations": rows}
