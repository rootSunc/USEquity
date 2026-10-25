import json
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from .core import canonical, digest, utc
from .errors import LakeError

AGGREGATION_ID = "alpaca_raw_1min_regular_v1"


def fail(message, code="SOURCE_SCHEMA_ERROR"):
    raise LakeError(code, message)


def number(value, *, nonnegative=False):
    try:
        if isinstance(value, bool) or value is None:
            raise ValueError
        parsed = Decimal(str(value))
        if (
            not parsed.is_finite()
            or parsed < 0
            or not nonnegative
            and parsed == 0
            or parsed.as_tuple().exponent < -10
        ):
            raise ValueError
        return parsed
    except (InvalidOperation, ValueError, TypeError):
        fail("Finite source prices and nonnegative exact volume required")


def aggregate_pages(pages, params, session, receipt):
    if not pages:
        fail("No retained minute response", "PAGINATION_INCOMPLETE")
    opened, closed = session["open_at"], session["close_at"]
    expected = [
        opened + timedelta(minutes=i) for i in range(int((closed - opened).total_seconds() / 60))
    ]
    allowed = set(expected)
    groups = {symbol: {} for symbol in params["symbols"].split(",")}
    try:
        for page in pages:
            data = json.loads(page["body"], parse_float=Decimal)
            if not isinstance(data.get("bars"), dict) or set(data["bars"]) - groups.keys():
                fail("Unexpected minute response symbol or collection")
            for symbol, bars in data["bars"].items():
                if not isinstance(bars, list):
                    fail("Minute bars must be an array")
                for bar in bars:
                    at = utc(bar["t"])
                    if at not in allowed:
                        fail(
                            "Minute is outside the exact regular calendar interval", "COVERAGE_GAP"
                        )
                    if at in groups[symbol]:
                        fail("Duplicate minute across retained pages", "FACT_CONFLICT")
                    values = {k: number(bar[k], nonnegative=k == "v") for k in "ohlcv"}
                    if values["h"] < max(values[k] for k in "olc") or values["l"] > min(
                        values[k] for k in "ohc"
                    ):
                        fail("Source minute violates OHLC ordering")
                    trade_count = bar.get("n")
                    if trade_count is not None and (
                        type(trade_count) is not int or not 0 <= trade_count <= 2**63 - 1
                    ):
                        fail("Invalid source minute trade count")
                    groups[symbol][at] = {**values, "n": trade_count}
        if json.loads(pages[-1]["body"]).get("next_page_token"):
            fail("Retained minute pagination is incomplete", "PAGINATION_INCOMPLETE")
    except LakeError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        fail("Invalid minute response schema")
    raw_ids = [p["evidence_id"] for p in pages]
    evidence = sorted(set(raw_ids) | set(session["evidence_ids"]))
    rows, absent, sparse = [], [], []
    for symbol, group in sorted(groups.items()):
        missing = [t for t in expected if t not in group]
        if missing and params["gap_policy"] == "reject":
            fail(
                "Requested symbol has missing minute slots; no partial publication", "COVERAGE_GAP"
            )
        if not group:
            absent.append(symbol)
            continue
        times = sorted(group)
        bars = [group[t] for t in times]
        count = None if any(b["n"] is None for b in bars) else sum(b["n"] for b in bars)
        flags = [
            "publication_time_unverified",
            "source_identity_unreviewed",
            "minute_eligibility_not_official_daily",
        ]
        if missing:
            flags.append("minute_grid_sparse")
            sparse.append(symbol)
        rows.append(
            {
                "source_id": "alpaca",
                "source_symbol": symbol,
                "session_date": session["session_date"],
                "feed": params["feed"],
                "aggregation_id": AGGREGATION_ID,
                "calendar_id": params["calendar_id"],
                "session_scope": "regular",
                "currency": "USD",
                "price_basis": "as_traded",
                "volume_basis": "sum_of_returned_regular_1min_bars",
                "open": bars[0]["o"],
                "high": max(b["h"] for b in bars),
                "low": min(b["l"] for b in bars),
                "close": bars[-1]["c"],
                "reported_volume": sum(b["v"] for b in bars),
                "source_trade_count": count,
                "minute_count": len(bars),
                "expected_minute_count": len(expected),
                "missing_minute_count": len(missing),
                "session_open_at": opened,
                "session_close_at": closed,
                "evidence_ids": evidence,
                "first_observed_at": max(p["observed_at"] for p in pages),
                "quality_flags": flags,
                "metadata_json": canonical(
                    {
                        "raw_response_evidence_ids": raw_ids,
                        "minute_content_hash": digest(
                            canonical(list(zip(times, bars, strict=True)))
                        ),
                        "calendar_fact_version_id": session["fact_version_id"],
                        "calendar_receipt": receipt,
                        "interval": "[open,close)",
                        "first_returned_minute": times[0],
                        "last_returned_minute": times[-1],
                        "missing_minutes": missing,
                        "gap_policy": params["gap_policy"],
                        "missing_slot_meaning": "No returned source bar; no-trade versus missing data is unverified",
                        "currency_basis": "explicit USD request",
                        "asof": "-",
                        "adjustment": "raw",
                    }
                ).decode(),
            }
        )
    return rows, {
        "symbols_without_rows": absent,
        "sparse_symbols": sparse,
        "returned_minute_rows": sum(len(g) for g in groups.values()),
        "expected_minutes_per_symbol": len(expected),
        "calendar_receipt": receipt,
    }
