from __future__ import annotations

import json
import math
import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .core import canonical, identity
from .errors import LakeError

ET = ZoneInfo("America/New_York")


def grouped_parameters(params):
    if (
        not isinstance(params, dict)
        or set(params) != {"date", "adjusted", "include_otc", "max_symbols"}
        or not isinstance(params["date"], str)
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", params["date"])
        or params["adjusted"] is not False
        or params["include_otc"] is not False
        or type(params["max_symbols"]) is not int
        or not 1 <= params["max_symbols"] <= 30000
    ):
        raise LakeError(
            "INVALID_REQUEST", "Explicit date, unadjusted non-OTC product and symbol cap required"
        )
    try:
        return date.fromisoformat(params["date"])
    except ValueError:
        raise LakeError("INVALID_REQUEST", "Invalid grouped daily date") from None


def numeric(value):
    try:
        number = Decimal(str(value))
        if isinstance(value, bool) or not number.is_finite():
            raise ValueError
        return number
    except (InvalidOperation, ValueError, TypeError):
        raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid finite aggregate number") from None


def parse_grouped(response, params):
    requested_day = grouped_parameters(params)
    try:
        data = json.loads(response["body"], parse_float=Decimal)
        if (
            not isinstance(data, dict)
            or data.get("status") not in {"OK", "DELAYED"}
            or data.get("adjusted") is not False
        ):
            raise LakeError(
                "SOURCE_SCHEMA_ERROR", "Grouped response has unexpected status or adjustment basis"
            )
        if data.get("next_url"):
            raise LakeError(
                "PAGINATION_INCOMPLETE", "Grouped response unexpectedly declares another page"
            )
        bars = data.get("results", [])
        count = data.get("resultsCount")
        if not isinstance(bars, list) or type(count) is not int or count != len(bars):
            raise LakeError(
                "PAGINATION_INCOMPLETE", "Grouped result count differs from returned rows"
            )
        if not bars:
            raise LakeError("NO_DATA", "Grouped daily response contains no bars")
        if len(bars) > params["max_symbols"]:
            raise LakeError(
                "QUOTA_BLOCKED", "Grouped universe exceeds the explicit symbol allowance"
            )
        rows, aggregates, symbols = [], [], set()
        common = {
            "source_id": "massive",
            "evidence_ids": [response["evidence_id"]],
            "first_observed_at": response["observed_at"],
        }
        for raw in bars:
            symbol = raw["T"]
            if (
                not isinstance(symbol, str)
                or not symbol.strip()
                or len(symbol) > 64
                or any(ord(c) < 32 for c in symbol)
            ):
                raise LakeError(
                    "SOURCE_SCHEMA_ERROR", "Grouped source symbol is missing or invalid"
                )
            if symbol in symbols:
                raise LakeError("FACT_CONFLICT", "Duplicate grouped source symbol")
            symbols.add(symbol)
            if raw.get("otc") not in {None, False}:
                raise LakeError("COVERAGE_GAP", "OTC row returned for a non-OTC request")
            if type(raw["t"]) is not int:
                raise LakeError("SOURCE_SCHEMA_ERROR", "Expected aggregate millisecond timestamp")
            session = datetime.fromtimestamp(raw["t"] / 1000, UTC).astimezone(ET).date()
            if session != requested_day:
                raise LakeError("COVERAGE_GAP", "Grouped aggregate date differs from the request")
            prices = {
                target: numeric(raw[source])
                for target, source in {"open": "o", "high": "h", "low": "l", "close": "c"}.items()
            }
            o, h, low, close = (prices[k] for k in ("open", "high", "low", "close"))
            if min(prices.values()) <= 0 or not low <= min(o, close) <= max(o, close) <= h:
                raise LakeError("QUALITY_ERROR", "Invalid grouped OHLC ordering")
            float_prices = {k: float(v) for k, v in prices.items()}
            if not all(math.isfinite(v) for v in float_prices.values()):
                raise LakeError(
                    "SOURCE_SCHEMA_ERROR", "Aggregate price exceeds the registered float range"
                )
            volume = numeric(raw["v"])
            if volume < 0:
                raise LakeError("QUALITY_ERROR", "Negative grouped volume")
            integral = volume % 1 == 0 and volume <= 2**63 - 1
            flags = [
                "source_symbol_only",
                "account_product_unqualified",
                "session_scope_unverified",
                "publication_time_unverified",
                "volume_basis_unverified",
            ]
            if not integral:
                flags.append("source_volume_not_representable_as_int64")
            rows.append(
                {
                    **common,
                    "source_symbol": symbol,
                    "session_date": session,
                    "currency": "USD",
                    "feed": "massive_grouped",
                    "session_scope": "provider_daily",
                    "price_basis": "as_traded",
                    "volume_basis": "provider_unadjusted",
                    **float_prices,
                    "volume": int(volume) if integral else None,
                    "quality_flags": flags,
                    "metadata_json": canonical(
                        {
                            "request": params,
                            "raw_bar": raw,
                            "source_volume": volume,
                            "response_status": data["status"],
                        }
                    ).decode(),
                }
            )
            trade_count = raw.get("n")
            if trade_count is not None and (type(trade_count) is not int or trade_count < 0):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid aggregate trade count")
            aggregates.append(
                {
                    **{k: v for k, v in rows[-1].items() if k != "volume"},
                    "reported_volume": volume,
                    "source_trade_count": trade_count,
                    "quality_flags": [
                        f for f in flags if f != "source_volume_not_representable_as_int64"
                    ],
                }
            )
        snapshot = {
            **common,
            "product": "massive-grouped",
            "observation_id": identity([response["evidence_id"]]),
            "request_start": requested_day,
            "request_end": requested_day,
            "source_start": requested_day,
            "source_end": requested_day,
            "page_count": 1,
            "row_count": len(rows),
            "expected_source_rows": count,
            "coverage_status": "source_daily_response_complete",
            "quality_flags": [
                "source_universe_not_verified_against_listing_directory",
                "publication_time_unverified",
            ],
            "metadata_json": canonical(
                {
                    "request": params,
                    "result_count": count,
                    "fractional_or_oversized_volume_rows": sum(r["volume"] is None for r in rows),
                    "scope": "returned_non_otc_source_universe_not_a_fixed_equity_universe",
                }
            ).decode(),
        }
        return {
            "price_observations": rows,
            "aggregate_price_observations": aggregates,
            "public_source_snapshots": [snapshot],
        }
    except LakeError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError, InvalidOperation):
        raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid grouped daily payload") from None
