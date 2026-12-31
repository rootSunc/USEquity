"""Audit consecutive 15:42 reports without changing the lake or scheduling a run."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from usequity.calendar import EASTERN, Session, sessions
from usequity.monitor.checks import alerted, material_volume_differences
from usequity.monitor.service import AT, DIRECTORY


def window(start: date, count: int, full: bool) -> list[Session]:
    """Keep short sessions in the sequence even when extending to count full days."""
    if count < 1:
        raise ValueError("count must be positive")
    result = []
    eligible = 0
    day = start
    while eligible < count:
        for session in sessions(day, day + timedelta(days=31)):
            result.append(session)
            eligible += int(not full or not session.early_close)
            if eligible == count:
                break
        day += timedelta(days=32)
    return result


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def measure(report, session, historical):
    require(report["day"] == str(session.day), "wrong report date")
    require(report["status"] in {"alert", "clear"}, "unfinished report")
    if historical:
        require(report.get("mode") == "historical-volume", "expected historical replay")
    else:
        started = datetime.fromisoformat(report["started"])
        finished = datetime.fromisoformat(report["finished"])
        require(
            "mode" not in report
            and report["version"]["usequity"]
            and report["snapshot"] is not None
            and session.close_at < started <= finished
            and report["prices"]["compared"] > 0
            and alerted(report) == (report["status"] == "alert"),
            "expected a completed production run",
        )
    v = report["volume"]
    changes = v["differences"]
    require(isinstance(changes, list), "invalid differences")
    if session.early_close:
        require(
            v["applicable"] is False and v["reason"] == "early close" and not changes,
            "unexpected observation after early close",
        )
        return {"applicable": False}
    require(v["applicable"] is True and v["minute"] == "15:42", "wrong minute")
    fields = (
        "requested",
        "compared",
        "trade_delta",
        "neither",
        "trades_only",
        "tick_count",
        "matched_with_d_one_share",
    )
    require(
        all(type(v[k]) is int and (v[k] >= 0 or k == "trade_delta") for k in fields),
        "invalid volume counters",
    )
    n = v["compared"]
    require(
        n > 0
        and v["tick_count"] >= n + v["trades_only"]
        and n + v["neither"] + v["trades_only"] == v["requested"],
        "invalid coverage",
    )
    for key, limit in (("ohlc_mismatch", n), ("eligible_without_bar", v["trades_only"])):
        names = v[key]
        require(
            isinstance(names, list)
            and all(isinstance(s, str) and s for s in names)
            and len(names) == len(set(names)) <= limit,
            "invalid exception list",
        )
    if not historical:
        require(report["prices"]["compared"] == v["requested"], "daily coverage mismatch")
    require(
        len({x["symbol"] for x in changes}) == len(changes) <= n
        and v["matched_with_d_one_share"] <= n - len(changes),
        "invalid symbol counts",
    )
    for x in changes:
        require(
            isinstance(x["symbol"], str)
            and x["symbol"]
            and type(x["bar_trades"]) is int
            and x["bar_trades"] > 0
            and _number(x["bar_volume"])
            and x["bar_volume"] > 0
            and type(x["trade_delta"]) is int
            and _number(x["volume_delta"])
            and x["bar_volume"] + x["volume_delta"] >= 0
            and (x["trade_delta"] or x["volume_delta"])
            and type(x["d_one_share_odd_lots"]) is int
            and 0 <= x["d_one_share_odd_lots"] <= x["bar_trades"] + x["trade_delta"],
            "invalid difference",
        )
    require(
        sum(x["trade_delta"] for x in changes) == v["trade_delta"]
        and _number(v["volume_delta"])
        and math.isclose(
            math.fsum(x["volume_delta"] for x in changes),
            v["volume_delta"],
            abs_tol=1e-8,
            rel_tol=0,
        ),
        "inconsistent totals",
    )
    if material_volume_differences(v) or v["ohlc_mismatch"] or v["eligible_without_bar"]:
        require(report["status"] == "alert", "unflagged discrepancy")
    small = [x for x in changes if x["trade_delta"] == x["volume_delta"] in (1, 2)]
    return dict(
        applicable=True,
        requested=v["requested"],
        trades_only=v["trades_only"],
        neither=v["neither"],
        tick_count=v["tick_count"],
        compared=n,
        differences=len(changes),
        rate=len(changes) / n,
        trade_delta=v["trade_delta"],
        share_delta=v["volume_delta"],
        absolute_shares=math.fsum(abs(x["volume_delta"]) for x in changes),
        one_or_two=len(small),
        other=len(changes) - len(small),
        small_with_candidates=sum(x["d_one_share_odd_lots"] >= x["trade_delta"] for x in small),
        matching_with_candidates=v["matched_with_d_one_share"],
        ohlc_mismatch=len(v["ohlc_mismatch"]),
        eligible_without_bar=len(v["eligible_without_bar"]),
    )


def summarize(directory, start, count=20, *, full=False, historical=False, now=None):
    local = (now or datetime.now(UTC)).astimezone(EASTERN)
    dates = window(start, count, full)
    results = []
    frequency = Counter()
    for session in dates:
        day = str(session.day)
        path = directory / f"{day}.json"
        due = datetime.combine(session.day + timedelta(days=1), AT, EASTERN)
        row = {"day": day, "early_close": session.early_close}
        if not historical and local < due:
            row["state"] = "not_due"
        elif not historical and path.with_suffix(".retry").exists():
            row["state"] = "retry"
        elif not path.exists():
            row["state"] = "missing"
        else:
            try:
                report = json.loads(path.read_bytes())
                row.update(measure(report, session, historical))
            except (OSError, ValueError, TypeError, KeyError, OverflowError, AttributeError) as exc:
                row.update(state="invalid", reason=type(exc).__name__)
            else:
                row["state"] = "checked"
                row["status"] = report["status"]
                if not historical:
                    row.update(
                        snapshot=report["snapshot"],
                        version=report["version"],
                        finished=report["finished"],
                    )
                frequency.update(x["symbol"] for x in report["volume"]["differences"])
        results.append(row)
    states = Counter(x["state"] for x in results)
    checked = [r for r in results if r.get("applicable")]
    totals = {}
    if checked:
        for metric in (
            "requested",
            "tick_count",
            "trades_only",
            "neither",
            "compared",
            "differences",
            "trade_delta",
            "share_delta",
            "absolute_shares",
            "one_or_two",
            "other",
            "small_with_candidates",
            "matching_with_candidates",
            "ohlc_mismatch",
            "eligible_without_bar",
        ):
            totals[metric] = sum(row[metric] for row in checked)
        totals.update(
            median_rate=statistics.median(r["rate"] for r in checked),
            min_rate=min(r["rate"] for r in checked),
            max_rate=max(r["rate"] for r in checked),
            pooled_rate=totals["differences"] / totals["compared"],
            days_with_differences=sum(r["differences"] > 0 for r in checked),
            days_with_small_differences=sum(r["one_or_two"] > 0 for r in checked),
            unique_symbols=len(frequency),
            affected_every_day=sum(n == len(checked) for n in frequency.values()),
            frequency=dict(sorted(Counter(frequency.values()).items())),
        )
    return dict(
        mode="historical-volume" if historical else "production",
        first=str(dates[0].day),
        last=str(dates[-1].day),
        expected=len(dates),
        complete=states["checked"] == len(dates),
        states=dict(states),
        comparable_days=len(checked),
        totals=totals,
        days=results,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--root", type=Path, help="Lake with production monitor reports")
    source.add_argument(
        "--historical", type=Path, help="Separate directory of historical volume replays"
    )
    parser.add_argument("--since", required=True, type=date.fromisoformat)
    parser.add_argument("--days", type=int, default=20)
    parser.add_argument("--full", action="store_true", help="Extend until this many regular closes")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")
    folder = args.historical or args.root / DIRECTORY
    result = summarize(
        folder, args.since, args.days, full=args.full, historical=bool(args.historical)
    )
    print(json.dumps(result, indent=2))
    return 0 if result["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
