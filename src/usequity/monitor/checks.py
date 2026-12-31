"""Reconcile raw daily prices and compare a specific minute against the SIP."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from math import fsum

from equitylake_core.lake import Lake

from usequity.calendar import EASTERN, Session
from usequity.datasets.daily_bars import DIVERGENCE
from usequity.datasets.daily_bars.coverage import pending
from usequity.datasets.daily_bars.source import RELATIVE, TICK
from usequity.monitor import feeds
from usequity.monitor.feeds import number, require

FIELDS = {"open": "o", "high": "h", "low": "l", "last": "c"}


def differs(value, reference):
    return abs(value - reference) > max(TICK, abs(reference) * RELATIVE) + 1e-9


def prices(bars, reference):
    require(bars and bars.keys() == reference.keys(), "daily universe mismatch")
    fields = []
    flagged = set()
    for symbol, row in bars.items():
        require(row["source"] == "alpaca", "unexpected daily source")
        if DIVERGENCE in (row["flags"] or []):
            flagged.add(symbol)
        for field, key in FIELDS.items():
            value = number(row[field], positive=True)
            ref = reference[symbol][key]
            if differs(value, ref):
                fields.append(
                    dict(
                        symbol=symbol,
                        field=field,
                        primary=value,
                        reference=ref,
                        delta=round(value - ref, 9),
                    )
                )
    names = {f["symbol"] for f in fields}
    return dict(
        compared=len(bars),
        symbols=len(names),
        counts=dict(Counter(f["field"] for f in fields)),
        fields=fields,
        missing_flags=sorted(names - flagged),
        stale_flags=sorted(flagged - names),
    )


def _eligible(trade, *, minute):
    """Price conditions for the opening print and extremes. Volume is independent."""
    blocked = set("CHIMNQRUV7")
    blocked.update("W" if trade["z"] == "C" else "B")
    blocked.update("GPZ49" if minute else "T")
    return not blocked.intersection(trade["c"])


def volume(client, symbols, session: Session):
    """Compare only real bars. An odd-lot-only minute often has no OHLC bar."""
    start = session.open_at.astimezone(EASTERN).replace(hour=15, minute=42)
    stop = start + timedelta(minutes=1)
    if stop > session.close_at:
        return {"applicable": False, "reason": "early close", "differences": []}
    differences = []
    price_mismatches = []
    compared = tick_count = no_bar = matched_with_odd = 0
    unpaired = []
    for symbol, _, bar, trades in feeds.window(client, symbols, start, stop):
        tick_count += len(trades)
        valid = [t["p"] for t in trades if _eligible(t, minute=True)]
        if not bar:
            no_bar += 1
            if valid:
                unpaired.append(symbol)
            continue
        require(trades, "SIP minute has no trades")
        compared += 1
        if not valid or any(
            differs(p, bar[key])
            for p, key in zip((valid[0], max(valid), min(valid), valid[-1]), "ohlc", strict=True)
        ):
            price_mismatches.append(symbol)
        counted = [t for t in trades if not set("MQ9").intersection(t["c"])]
        n = len(counted) - bar["n"]
        v = round(fsum(t["s"] for t in counted) - bar["v"], 9)
        # A lead, not an exclusion rule. The same prints occur in matching bars.
        odd = sum(
            t["x"] == "D" and t["s"] == 1 and "".join(t["c"]).strip() in {"I", "@I"}
            for t in counted
        )
        if n or v:
            differences.append(
                dict(
                    symbol=symbol,
                    trade_delta=n,
                    volume_delta=v,
                    bar_trades=bar["n"],
                    bar_volume=bar["v"],
                    d_one_share_odd_lots=odd,
                )
            )
        elif odd:
            matched_with_odd += 1
    require(compared, "no comparable minute bars")
    return dict(
        applicable=True,
        minute="15:42",
        requested=len(symbols),
        compared=compared,
        tick_count=tick_count,
        trades_only=no_bar,
        eligible_without_bar=unpaired,
        neither=len(symbols) - compared - no_bar,
        ohlc_mismatch=price_mismatches,
        matched_with_d_one_share=matched_with_odd,
        differences=differences,
        trade_delta=sum(x["trade_delta"] for x in differences),
        volume_delta=fsum(x["volume_delta"] for x in differences),
    )


def opening(client, session, report, overlaps):
    """Locate the first reference minute; distinguish premarket from the opening pair."""
    by_symbol = defaultdict(list)
    for field in report["fields"]:
        by_symbol[field["symbol"]].append(field)
    if not by_symbol:
        return
    start = session.open_at - timedelta(minutes=2)
    end = session.open_at + timedelta(minutes=2)
    cutoff = session.close_at.astimezone(EASTERN).strftime("%H:%M")
    sip = defaultdict(dict)
    for symbol, minute, bar, trades in feeds.window(client, sorted(by_symbol), start, end):
        require(not bar or trades, "opening SIP minute has no trades")
        sip[symbol][minute] = (bar, trades)
    for symbol, fields in by_symbol.items():
        bars = feeds.minutes(client, session.day, symbol)
        if symbol in overlaps:
            other = bars.get("15:42")
            overlaps[symbol]["reference_trades"] = other["n"] if other else None
            overlaps[symbol]["reference_volume"] = other["v"] if other else None
        regular = sorted(m for m in bars if "09:30" <= m < cutoff)
        for item in fields:
            ref = item["reference"]
            key = FIELDS[item["field"]]
            first = next((m for m in regular if not differs(bars[m][key], ref)), None)
            item["first_reference_minute"] = first
            item["reference_minutes"] = len(regular)
            item["opening_pair"] = first in ("09:30", "09:31")
            item["window"] = {}
            for m in ("09:28", "09:29", "09:30", "09:31"):
                bar, trades = sip[symbol].get(m, (None, []))
                same = [t for t in trades if not differs(t["p"], ref)]
                item["window"][m] = dict(
                    massive=bars.get(m, {}).get(key),
                    alpaca=bar[key] if bar else None,
                    diverges=differs(bar[key], bars[m][key]) if bar and m in bars else None,
                    trades=len(trades),
                    at_reference=len(same),
                    daily_price_eligible=sum(_eligible(t, minute=False) for t in same),
                    conditions=sorted({"".join(t["c"]).strip() or "regular" for t in same}),
                )
    report["first_minutes"] = dict(
        Counter(f["first_reference_minute"] or "unmatched" for f in report["fields"])
    )
    focus = [
        f["window"][f["first_reference_minute"]] for f in report["fields"] if f["opening_pair"]
    ]
    report["opening_fields"] = len(focus)
    report["opening_check"] = dict(
        minutes_compared=sum(x["diverges"] is not None for x in focus),
        minutes_different=sum(x["diverges"] is True for x in focus),
        no_sip_price=sum(not x["at_reference"] for x in focus),
        ineligible_only=sum(
            bool(x["at_reference"]) and not x["daily_price_eligible"] for x in focus
        ),
    )
    report["preopen_comparable"] = sum(
        any(f["window"][m]["diverges"] is not None for m in ("09:28", "09:29"))
        for f in report["fields"]
    )
    report["preopen_fields"] = sum(
        any(f["window"][m]["diverges"] for m in ("09:28", "09:29")) for f in report["fields"]
    )


def inspect(lake, session, client, report):
    day = session.day
    snapshot = lake.snapshot()
    report.update(snapshot=snapshot)
    require(day not in pending(lake), "daily update incomplete")
    rows = Lake.load(lake, "daily_bars", snapshot=snapshot, start=day, end=day)
    bars = {r["symbol"]: r for r in rows.sort("symbol").iter_rows(named=True)}
    require(bars and len(bars) == rows.height, "missing or duplicate daily bars")
    # Keep the independent volume evidence even if the second vendor fails.
    report["volume"] = volume(client, sorted(bars), session)
    report["prices"] = prices(bars, feeds.daily(client, day))
    changed = {x["symbol"] for x in report["prices"]["fields"]}
    both = [x for x in report["volume"]["differences"] if x["symbol"] in changed]
    report["overlap"] = dict(
        symbols=[x["symbol"] for x in both],
        trade_delta=sum(x["trade_delta"] for x in both),
        volume_delta=fsum(x["volume_delta"] for x in both),
    )
    opening(client, session, report["prices"], {x["symbol"]: x for x in both})
    require(lake.snapshot() == snapshot, "lake changed during check")


ODD_LOT_MAX_SHARES = 100
ODD_LOT_MAX_SHARE_RATIO = 0.005


def _is_odd_lot_noise(diff: dict) -> bool:
    """True when a 15:42 bar-vs-SIP delta is explained by sub-round-lot odd-lot prints."""
    trade_delta = diff["trade_delta"]
    volume_delta = diff["volume_delta"]
    if trade_delta <= 0 or volume_delta <= 0:
        return False
    # Exact 1-share TRF ('D') odd-lot prints omitted from the minute bar count.
    if trade_delta == volume_delta and trade_delta <= diff["d_one_share_odd_lots"]:
        return True
    # Minor sub-round-lot odd-lot difference (< 100 shares and <= 0.5% of bar volume).
    bar_volume = diff["bar_volume"]
    return (
        volume_delta < ODD_LOT_MAX_SHARES
        and bar_volume > 0
        and volume_delta / bar_volume <= ODD_LOT_MAX_SHARE_RATIO
    )


def material_volume_differences(volume: dict) -> list[dict]:
    """Volume differences that are not explained by minor odd-lot bar exclusions."""
    return [diff for diff in volume.get("differences", ()) if not _is_odd_lot_noise(diff)]


def alerted(report):
    p, v = report["prices"], report["volume"]
    return bool(
        p["fields"]
        or p["stale_flags"]
        or material_volume_differences(v)
        or v.get("eligible_without_bar")
        or v.get("ohlc_mismatch")
    )
