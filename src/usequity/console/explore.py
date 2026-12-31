"""Read-only Research Explorer & DuckDB SQL studio backend for `useq serve`.

Computes security lineage, adjusted price/total-return curves, delisting events,
corporate actions, point-in-time SEC fundamentals, and sandboxed SELECT-only
DuckDB SQL queries over the local lake without modifying any files or snapshots.
"""

from __future__ import annotations

import math
import os
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
from equitylake_core.app.serve import Console
from equitylake_core.lake import Lake

from usequity.query.adjust import normalize_adjust
from usequity.query.sql import views

#: Maximum rows returned by the interactive browser SQL runner.
SQL_DEFAULT_LIMIT = 100
SQL_MAX_LIMIT = 500
#: Maximum daily points emitted to the inline SVG chart (keeps payloads snappy).
CHART_MAX_POINTS = 520

_FUNDAMENTAL_ITEMS = (
    "revenue",
    "operating_income",
    "net_income",
    "operating_cash_flow",
    "eps_diluted",
    "assets",
    "equity",
)

_FULL_FEATURED = (
    ("META", "FB → META"),
    ("SIVB", "Delisted −100%"),
    ("NVDA", "Splits + AI"),
    ("TWTR", "Cash Merger"),
    ("AAPL", "PIT Financials"),
    ("BBBY", "Worthless"),
)

_SAMPLE_FEATURED = (
    ("DEAD", "Cash Merger −50%"),
    ("WIN", "Active + Earnings"),
    ("LATE", "Last Close 0%"),
    ("LOSE", "Active"),
)

_FULL_SQL_PRESETS = (
    {
        "id": "delistings",
        "title_en": "Notable delisting payouts",
        "title_zh": "典型退市兑付记录",
        "sql": (
            "SELECT trade_date, symbol,\n"
            "       ROUND(ret * 100, 2) AS last_day_pct,\n"
            "       ROUND(delisting_return * 100, 2) AS delist_pct,\n"
            "       delisting_basis\n"
            "FROM returns\n"
            "WHERE symbol IN ('SIVB', 'BBBY', 'TWTR', 'ATVI', 'VMW', 'SPLK', 'RTN', 'CELG')\n"
            "  AND delisting_return IS NOT NULL\n"
            "ORDER BY trade_date DESC"
        ),
    },
    {
        "id": "ticker_reuse",
        "title_en": "FB → META ticker rename & reuse",
        "title_zh": "FB → META 更名与代码复用",
        "sql": (
            "SELECT symbol, security_id, name, start_date, end_date, status\n"
            "FROM security_attributes\n"
            "WHERE symbol IN ('FB', 'META')\n"
            "ORDER BY start_date NULLS FIRST, symbol"
        ),
    },
    {
        "id": "delisting_summary",
        "title_en": "Delisting outcomes by basis (2016–2025)",
        "title_zh": "2016–2025 退市结局分布",
        "sql": (
            "SELECT delisting_basis,\n"
            "       COUNT(*) AS events,\n"
            "       ROUND(AVG(delisting_return) * 100, 2) AS avg_delist_pct,\n"
            "       ROUND(MIN(delisting_return) * 100, 2) AS min_pct,\n"
            "       ROUND(MAX(delisting_return) * 100, 2) AS max_pct\n"
            "FROM returns\n"
            "WHERE delisting_return IS NOT NULL\n"
            "  AND trade_date BETWEEN '2016-01-01' AND '2025-12-31'\n"
            "GROUP BY 1\n"
            "ORDER BY events DESC"
        ),
    },
    {
        "id": "valuations",
        "title_en": "Largest US companies (latest close)",
        "title_zh": "最新收盘市值排行",
        "sql": (
            "SELECT v.trade_date, v.symbol, s.name,\n"
            "       ROUND(v.market_cap / 1e9, 1) AS mcap_bn,\n"
            "       ROUND(v.revenue_ttm / 1e9, 1) AS rev_ttm_bn,\n"
            "       ROUND(v.pe_ttm, 1) AS pe_ttm\n"
            "FROM valuation_metrics v\n"
            "LEFT JOIN securities s ON v.symbol = s.symbol AND s.active\n"
            "WHERE v.trade_date = (SELECT MAX(trade_date) FROM valuation_metrics)\n"
            "  AND v.market_cap IS NOT NULL\n"
            "ORDER BY v.market_cap DESC\n"
            "LIMIT 15"
        ),
    },
    {
        "id": "short_volume",
        "title_en": "Highest off-exchange short share (latest day)",
        "title_zh": "最新场外卖空占比最高标的",
        "sql": (
            "SELECT trade_date, symbol,\n"
            "       short_volume, total_volume,\n"
            "       ROUND(100.0 * short_volume / NULLIF(total_volume, 0), 1) AS short_pct\n"
            "FROM short_volume\n"
            "WHERE trade_date = (SELECT MAX(trade_date) FROM short_volume)\n"
            "  AND total_volume >= 5000000\n"
            "ORDER BY short_pct DESC\n"
            "LIMIT 15"
        ),
    },
)

_SAMPLE_SQL_PRESETS = (
    {
        "id": "delistings",
        "title_en": "Delisting returns (DEAD & LATE)",
        "title_zh": "退市收益对比（DEAD 与 LATE）",
        "sql": (
            "SELECT symbol, trade_date,\n"
            "       ROUND(ret * 100, 2) AS ret_pct,\n"
            "       ROUND(delisting_return * 100, 2) AS delist_ret_pct,\n"
            "       delisting_basis\n"
            "FROM returns\n"
            "WHERE delisting_return IS NOT NULL\n"
            "ORDER BY trade_date"
        ),
    },
    {
        "id": "equal_weight",
        "title_en": "Daily portfolio: last-close vs CRSP delisting",
        "title_zh": "组合日收益：最后收盘 vs 含退市兑付",
        "sql": (
            "SELECT trade_date,\n"
            "       COUNT(*) AS stocks,\n"
            "       ROUND(AVG(ret) * 100, 2) AS last_close_pct,\n"
            "       ROUND(AVG((1 + ret) * (1 + COALESCE(delisting_return, 0)) - 1) * 100, 2) AS with_delist_pct\n"
            "FROM returns\n"
            "WHERE ret IS NOT NULL\n"
            "GROUP BY trade_date\n"
            "ORDER BY trade_date"
        ),
    },
    {
        "id": "earnings",
        "title_en": "After-hours earnings reaction date",
        "title_zh": "盘后业绩公告与反应交易日",
        "sql": (
            "SELECT s.symbol, e.announced_at, e.event_date, e.timing, e.reaction_date\n"
            "FROM earnings_announcements e\n"
            "JOIN securities s ON e.cik = s.cik\n"
            "ORDER BY e.announced_at"
        ),
    },
)


def _jsonable(value: Any) -> Any:
    """Convert dates, decimals, paths, and non-finite floats into strict JSON."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Path):
        return value.as_posix()
    return str(value)


def display_root(root: Path | str) -> str:
    """Return a clean, privacy-safe lake path (`~/...` instead of `/Users/<name>/...`)."""
    resolved = Path(root).expanduser().resolve()
    home = Path.home().resolve()
    if resolved == home:
        return "~"
    if resolved.is_relative_to(home):
        return "~/" + resolved.relative_to(home).as_posix()
    return resolved.name or resolved.as_posix()


def _safe_load(lake: Lake, dataset: str, **kwargs: Any) -> pl.DataFrame | None:
    try:
        return lake.load(dataset, **kwargs)
    except Exception:
        return None


def _security_catalog(console: Console) -> list[dict[str, Any]]:
    """Build a snapshot-cached catalog of every security with its full ticker history."""

    def compute() -> list[dict[str, Any]]:
        lake = console.lake
        attrs = _safe_load(lake, "security_attributes")
        secs = _safe_load(lake, "securities")
        if (attrs is None or attrs.is_empty()) and (secs is None or secs.is_empty()):
            return []

        sec_meta: dict[str, dict[str, Any]] = {}
        if secs is not None and not secs.is_empty():
            for row in secs.iter_rows(named=True):
                sid = row.get("security_id")
                if sid:
                    sec_meta[sid] = row

        grouped: dict[str, list[dict[str, Any]]] = {}
        if attrs is not None and not attrs.is_empty():
            for row in attrs.iter_rows(named=True):
                sid = row.get("security_id")
                if sid:
                    grouped.setdefault(sid, []).append(row)

        if not grouped and sec_meta:
            for sid, row in sec_meta.items():
                grouped[sid] = [
                    {
                        "security_id": sid,
                        "symbol": row.get("symbol"),
                        "name": row.get("name"),
                        "exchange": row.get("exchange"),
                        "asset_type": row.get("asset_type"),
                        "start_date": None,
                        "end_date": row.get("delist_date"),
                        "status": "listed" if row.get("active") else "delisted",
                    }
                ]

        entries: list[dict[str, Any]] = []
        for sid, intervals in grouped.items():
            intervals.sort(
                key=lambda r: (
                    r.get("end_date") is None,
                    r.get("end_date") or date.min,
                    r.get("start_date") or date.min,
                )
            )
            latest = intervals[-1]
            meta = sec_meta.get(sid, {})
            tickers: list[str] = []
            for item in intervals:
                sym = item.get("symbol")
                if sym and sym not in tickers:
                    tickers.append(sym)
            symbol = latest.get("symbol") or meta.get("symbol") or (tickers[-1] if tickers else sid)
            name = (
                meta.get("name")
                or next((r.get("name") for r in reversed(intervals) if r.get("name")), None)
                or ""
            )
            active = meta.get("active")
            if active is None:
                active = latest.get("status") == "listed" and latest.get("end_date") is None
            status = "listed" if active else "delisted"
            starts = [r["start_date"] for r in intervals if r.get("start_date")]
            ends = [r["end_date"] for r in intervals if r.get("end_date")]
            entries.append(
                {
                    "security_id": sid,
                    "symbol": symbol,
                    "name": name,
                    "tickers": tickers,
                    "exchange": latest.get("exchange") or meta.get("exchange") or "",
                    "asset_type": latest.get("asset_type") or meta.get("asset_type") or "",
                    "cik": meta.get("cik"),
                    "figi": meta.get("figi"),
                    "status": status,
                    "start_date": min(starts) if starts else None,
                    "end_date": None
                    if active
                    else (meta.get("delist_date") or (max(ends) if ends else None)),
                }
            )
        return entries

    return console.cached("explore:catalog", compute)


def bootstrap(console: Console) -> dict[str, Any]:
    """Summary stats, featured tickers, and curated SQL presets for the Research Studio."""

    def compute() -> dict[str, Any]:
        lake = console.lake
        summaries = {item.dataset: item for item in lake.summary()}
        total_rows = sum(item.rows for item in summaries.values())
        total_files = sum(item.files for item in summaries.values())
        populated = sum(1 for item in summaries.values() if item.rows > 0)
        bars = summaries.get("daily_bars")
        catalog = _security_catalog(console)
        listed_count = sum(1 for item in catalog if item["status"] == "listed")
        delisted_count = sum(1 for item in catalog if item["status"] == "delisted")

        by_symbol: dict[str, dict[str, Any]] = {}
        for item in catalog:
            sym = item["symbol"]
            prev = by_symbol.get(sym)
            if prev is None or (item["status"] == "listed" and prev["status"] != "listed"):
                by_symbol[sym] = item

        full_hits = [
            {
                "symbol": sym,
                "tag": tag,
                "security_id": by_symbol[sym]["security_id"],
                "name": by_symbol[sym]["name"],
                "status": by_symbol[sym]["status"],
            }
            for sym, tag in _FULL_FEATURED
            if sym in by_symbol
        ]
        sample_hits = [
            {
                "symbol": sym,
                "tag": tag,
                "security_id": by_symbol[sym]["security_id"],
                "name": by_symbol[sym]["name"],
                "status": by_symbol[sym]["status"],
            }
            for sym, tag in _SAMPLE_FEATURED
            if sym in by_symbol
        ]

        if len(full_hits) >= 2:
            mode = "full"
            featured = full_hits
            presets = list(_FULL_SQL_PRESETS)
        elif sample_hits:
            mode = "sample"
            featured = sample_hits
            presets = list(_SAMPLE_SQL_PRESETS)
        else:
            mode = "custom"
            top = sorted(catalog, key=lambda x: (x["status"] != "listed", x["symbol"]))[:6]
            featured = [
                {
                    "symbol": item["symbol"],
                    "tag": "Delisted"
                    if item["status"] == "delisted"
                    else item["exchange"] or "Listed",
                    "security_id": item["security_id"],
                    "name": item["name"],
                    "status": item["status"],
                }
                for item in top
            ]
            presets = [
                {
                    "id": "latest_bars",
                    "title_en": "Latest daily bars",
                    "title_zh": "最新日线行情",
                    "sql": (
                        "SELECT trade_date, symbol, open, high, low, close, volume\n"
                        "FROM daily_bars\n"
                        "ORDER BY trade_date DESC, symbol\n"
                        "LIMIT 25"
                    ),
                }
            ]

        return {
            "mode": mode,
            "display_root": display_root(lake.root),
            "snapshot": lake.snapshot(),
            "datasets_total": len(lake.registry.names()),
            "datasets_populated": populated,
            "total_rows": total_rows,
            "total_files": total_files,
            "securities_total": len(catalog),
            "securities_listed": listed_count,
            "securities_delisted": delisted_count,
            "first_date": bars.first if bars else None,
            "last_date": bars.last if bars else None,
            "has_fundamentals": bool(
                summaries.get("fundamentals") and summaries["fundamentals"].rows
            ),
            "has_valuations": bool(
                summaries.get("valuation_metrics") and summaries["valuation_metrics"].rows
            ),
            "featured": featured,
            "presets": presets,
        }

    return _jsonable(console.cached("explore:bootstrap", compute))


def search(
    console: Console,
    query: str = "",
    *,
    status: str = "all",
    limit: int = 24,
) -> dict[str, Any]:
    """Search active and delisted securities by current/historical ticker or name."""
    catalog = _security_catalog(console)
    term = query.strip()
    upper = term.upper()
    lower = term.lower()
    capped = max(1, min(int(limit), 60))

    scored: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for item in catalog:
        if status in ("listed", "delisted") and item["status"] != status:
            continue
        sym = item["symbol"] or ""
        tickers = item["tickers"] or []
        name = item["name"] or ""
        if not term:
            rank = 2 if item["status"] == "listed" else 3
        elif sym.upper() == upper:
            rank = 0
        elif any(t.upper() == upper for t in tickers):
            rank = 1
        elif sym.upper().startswith(upper) or any(t.upper().startswith(upper) for t in tickers):
            rank = 2
        elif lower in name.lower():
            rank = 3
        else:
            continue
        key = (rank, 0 if item["status"] == "listed" else 1, sym)
        scored.append((key, item))

    scored.sort(key=lambda pair: pair[0])
    return _jsonable(
        {
            "query": term,
            "status": status,
            "total": len(scored),
            "results": [item for _, item in scored[:capped]],
        }
    )


def _downsample(
    points: list[dict[str, Any]], max_points: int = CHART_MAX_POINTS
) -> list[dict[str, Any]]:
    """Reduce dense daily series while keeping first, last, delisting, and ticker-change points."""
    n = len(points)
    if n <= max_points:
        return points
    pinned = {0, n - 1}
    for i in range(1, n):
        if points[i]["symbol"] != points[i - 1]["symbol"]:
            pinned.add(i - 1)
            pinned.add(i)
        if points[i].get("delisting_return") is not None:
            pinned.add(i)
    step = max(1, (n - 2) / max(1, max_points - len(pinned)))
    picked = set(pinned)
    cursor = 0.0
    while cursor < n:
        picked.add(int(cursor))
        cursor += step
    return [points[i] for i in sorted(picked)]


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _max_drawdown(values: list[float]) -> float | None:
    peak = None
    worst = 0.0
    for v in values:
        if v < 0:
            continue
        if peak is None or v > peak:
            peak = v
        if peak > 0:
            dd = v / peak - 1.0
            if dd < worst:
                worst = dd
    return worst if peak is not None and peak > 0 else None


def security_detail(
    console: Console,
    *,
    symbol: str | None = None,
    security_id: str | None = None,
    adjust: str = "total_return",
    range_key: str = "MAX",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Full research profile for a single security (active or delisted)."""
    lake = console.lake
    catalog = _security_catalog(console)
    target: dict[str, Any] | None = None

    if security_id:
        target = next((item for item in catalog if item["security_id"] == security_id), None)
    if target is None and symbol:
        wanted = symbol.strip().upper()
        matches = [
            item
            for item in catalog
            if item["symbol"].upper() == wanted or any(t.upper() == wanted for t in item["tickers"])
        ]
        if matches:
            matches.sort(
                key=lambda x: (
                    0 if x["symbol"].upper() == wanted else 1,
                    0 if x["status"] == "listed" else 1,
                    -(x["end_date"].toordinal() if x["end_date"] else 10**9),
                )
            )
            target = matches[0]
    if target is None:
        raise LookupError(f"security not found: {security_id or symbol or ''}")

    sid = target["security_id"]
    primary_symbol = target["symbol"]
    query_as_of = (
        target["end_date"] if target["status"] == "delisted" and target["end_date"] else None
    )

    # Full lineage intervals & ticker reuse collisions
    attrs = _safe_load(lake, "security_attributes")
    lineage: list[dict[str, Any]] = []
    collisions: list[dict[str, Any]] = []
    if attrs is not None and not attrs.is_empty():
        own = attrs.filter(pl.col("security_id") == sid).sort("start_date", nulls_last=False)
        for row in own.iter_rows(named=True):
            lineage.append(
                {
                    "symbol": row.get("symbol"),
                    "name": row.get("name"),
                    "exchange": row.get("exchange"),
                    "asset_type": row.get("asset_type"),
                    "start_date": row.get("start_date"),
                    "end_date": row.get("end_date"),
                    "status": row.get("status"),
                }
            )
        owned_symbols = {row["symbol"] for row in lineage if row.get("symbol")}
        if owned_symbols:
            others = attrs.filter(
                pl.col("symbol").is_in(list(owned_symbols)) & (pl.col("security_id") != sid)
            ).sort("start_date", nulls_last=False)
            for row in others.iter_rows(named=True):
                collisions.append(
                    {
                        "symbol": row.get("symbol"),
                        "security_id": row.get("security_id"),
                        "name": row.get("name") or "(unnamed historical listing)",
                        "start_date": row.get("start_date"),
                        "end_date": row.get("end_date"),
                        "status": row.get("status"),
                    }
                )

    norm_adjust = None if adjust in ("none", "unadjusted", "") else normalize_adjust(adjust)
    bar_kwargs: dict[str, Any] = {"symbols": [primary_symbol]}
    if query_as_of is not None:
        bar_kwargs["as_of"] = query_as_of
    if norm_adjust is not None:
        bar_kwargs["adjust"] = norm_adjust

    adjust_applied = adjust if norm_adjust is not None else "none"
    bars_df = _safe_load(lake, "daily_bars", **bar_kwargs)
    if bars_df is None and norm_adjust is not None:
        bar_kwargs.pop("adjust", None)
        bars_df = _safe_load(lake, "daily_bars", **bar_kwargs)
        adjust_applied = "none"
    if bars_df is not None and "security_id" in bars_df.columns:
        filtered = bars_df.filter(pl.col("security_id") == sid)
        if not filtered.is_empty():
            bars_df = filtered

    ret_kwargs: dict[str, Any] = {"symbols": [primary_symbol]}
    if query_as_of is not None:
        ret_kwargs["as_of"] = query_as_of
    returns_df = _safe_load(lake, "returns", **ret_kwargs)
    if returns_df is not None and "security_id" in returns_df.columns:
        filtered = returns_df.filter(pl.col("security_id") == sid)
        if not filtered.is_empty():
            returns_df = filtered

    # Optional range filter (relative to the security's last traded session)
    cutoff_start: date | None = None
    if bars_df is not None and not bars_df.is_empty():
        bars_df = bars_df.sort("trade_date")
        last_bar_date: date = bars_df["trade_date"][-1]
        range_days = {"6M": 183, "1Y": 365, "3Y": 1095, "5Y": 1826}.get(range_key.upper())
        if range_days is not None:
            cutoff_start = last_bar_date - timedelta(days=range_days)
            bars_df = bars_df.filter(pl.col("trade_date") >= cutoff_start)
            if returns_df is not None and not returns_df.is_empty():
                returns_df = returns_df.filter(pl.col("trade_date") >= cutoff_start)

    returns_by_day: dict[date, dict[str, Any]] = {}
    if returns_df is not None and not returns_df.is_empty():
        for row in returns_df.sort("trade_date").iter_rows(named=True):
            returns_by_day[row["trade_date"]] = row

    series: list[dict[str, Any]] = []
    equity_curve: list[float] = []
    equity = 1.0
    delisting_event: dict[str, Any] | None = None
    rename_markers: list[dict[str, Any]] = []
    prev_sym: str | None = None

    if bars_df is not None and not bars_df.is_empty():
        has_adj = "adj_close" in bars_df.columns
        for row in bars_df.iter_rows(named=True):
            day = row["trade_date"]
            sym = row["symbol"]
            raw_close = _finite(row.get("close"))
            adj_close = _finite(row.get("adj_close")) if has_adj else raw_close
            rrow = returns_by_day.get(day, {})
            daily_ret = _finite(rrow.get("ret"))
            dret = _finite(rrow.get("delisting_return"))
            if daily_ret is not None:
                equity *= 1.0 + daily_ret
            if dret is not None:
                equity *= 1.0 + dret
                flags = rrow.get("flags") or []
                delisting_event = {
                    "trade_date": day,
                    "symbol": sym,
                    "last_close": raw_close,
                    "ret": daily_ret,
                    "delisting_return": dret,
                    "delisting_basis": rrow.get("delisting_basis"),
                    "estimated": "delisting_return_estimated" in flags,
                }
            if prev_sym is not None and sym != prev_sym:
                rename_markers.append({"trade_date": day, "from": prev_sym, "to": sym})
            prev_sym = sym
            equity_curve.append(equity)
            series.append(
                {
                    "date": day,
                    "symbol": sym,
                    "close": raw_close,
                    "adj_close": adj_close if adj_close is not None else raw_close,
                    "volume": row.get("volume"),
                    "ret": daily_ret,
                    "delisting_return": dret,
                    "growth": round(equity, 6),
                }
            )

    # Corporate actions (deduplicated across vendors)
    actions: list[dict[str, Any]] = []
    ca_kwargs: dict[str, Any] = {"symbols": [primary_symbol]}
    if query_as_of is not None:
        ca_kwargs["as_of"] = query_as_of
    if cutoff_start is not None:
        ca_kwargs["start"] = cutoff_start
    ca_df = _safe_load(lake, "corporate_actions", **ca_kwargs)
    if ca_df is not None and not ca_df.is_empty():
        if "security_id" in ca_df.columns:
            filtered = ca_df.filter(pl.col("security_id") == sid)
            if not filtered.is_empty():
                ca_df = filtered
        seen_actions: set[tuple[Any, ...]] = set()
        for row in ca_df.sort("ex_date", descending=True).iter_rows(named=True):
            key = (
                row.get("ex_date"),
                row.get("action_type"),
                _finite(row.get("split_from")),
                _finite(row.get("split_to")),
                _finite(row.get("cash")),
            )
            if key in seen_actions:
                continue
            seen_actions.add(key)
            actions.append(
                {
                    "ex_date": row.get("ex_date"),
                    "symbol": row.get("symbol"),
                    "action_type": row.get("action_type"),
                    "split_from": _finite(row.get("split_from")),
                    "split_to": _finite(row.get("split_to")),
                    "cash": _finite(row.get("cash")),
                    "currency": row.get("currency"),
                }
            )

    # Latest point-in-time valuation metrics
    valuation: dict[str, Any] | None = None
    val_kwargs: dict[str, Any] = {"symbols": [primary_symbol]}
    if query_as_of is not None:
        val_kwargs["as_of"] = query_as_of
    val_df = _safe_load(lake, "valuation_metrics", **val_kwargs)
    if val_df is not None and not val_df.is_empty():
        if "security_id" in val_df.columns:
            filtered = val_df.filter(pl.col("security_id") == sid)
            if not filtered.is_empty():
                val_df = filtered
        last_val = val_df.sort("trade_date").tail(1).to_dicts()[0]
        valuation = {
            "trade_date": last_val.get("trade_date"),
            "market_cap": _finite(last_val.get("market_cap")),
            "issuer_market_cap": _finite(last_val.get("issuer_market_cap")),
            "revenue_ttm": _finite(last_val.get("revenue_ttm")),
            "net_income_ttm": _finite(last_val.get("net_income_ttm")),
            "pe_ttm": _finite(last_val.get("pe_ttm")),
            "pb": _finite(last_val.get("pb")),
            "ps_ttm": _finite(last_val.get("ps_ttm")),
            "fundamentals_filed": last_val.get("fundamentals_filed"),
        }

    # Point-in-time SEC fundamentals (annual & quarterly)
    if as_of:
        pit_cutoff = as_of
    elif query_as_of is not None:
        pit_cutoff = f"{query_as_of.isoformat()}T21:00:00Z"
    else:
        pit_cutoff = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    fundamentals_rows: list[dict[str, Any]] = []
    if target.get("cik"):
        fund_df = _safe_load(
            lake,
            "fundamentals",
            symbols=[primary_symbol],
            as_of=pit_cutoff,
            where=pl.col("item").is_in(list(_FUNDAMENTAL_ITEMS)),
        )
        if fund_df is not None and not fund_df.is_empty():
            # Group by period (latest 8 annual/quarterly periods)
            flow = fund_df.filter(pl.col("period_type").is_in(["year", "quarter"]))
            instant = fund_df.filter(pl.col("period_type") == "instant")
            instant_by_period: dict[tuple[str, date], dict[str, float]] = {}
            for row in instant.iter_rows(named=True):
                val = _finite(row.get("value"))
                if val is not None:
                    instant_by_period.setdefault(
                        (str(row.get("period")), row.get("period_end")), {}
                    )[row["item"]] = val

            grouped_f: dict[tuple[str, str, date], dict[str, Any]] = {}
            for row in flow.sort("period_end", descending=True).iter_rows(named=True):
                key = (str(row.get("period_type")), str(row.get("period")), row.get("period_end"))
                bucket = grouped_f.setdefault(
                    key,
                    {
                        "period_type": row.get("period_type"),
                        "period": row.get("period"),
                        "period_end": row.get("period_end"),
                        "filed": row.get("filed"),
                        "form": row.get("form"),
                        "metrics": {},
                    },
                )
                val = _finite(row.get("value"))
                if val is not None:
                    bucket["metrics"][row["item"]] = val
                form = row.get("form")
                is_primary = form in ("10-K", "10-Q", "20-F", "40-F")
                cur_primary = bucket["form"] in ("10-K", "10-Q", "20-F", "40-F")
                if row.get("filed") and (
                    not bucket["filed"]
                    or (is_primary and not cur_primary)
                    or (is_primary == cur_primary and row["filed"] > bucket["filed"])
                ):
                    bucket["filed"] = row["filed"]
                    bucket["form"] = form

            for bucket in grouped_f.values():
                inst = instant_by_period.get((str(bucket["period"]), bucket["period_end"]), {})
                bucket["metrics"].update(inst)

            # Prefer quarterly rows if abundant, plus annual rows
            ordered = sorted(
                grouped_f.values(),
                key=lambda x: (x["period_end"] or date.min, x["period_type"] == "year"),
                reverse=True,
            )
            fundamentals_rows = ordered[:10]

    # Earnings announcements (after-hours reaction_date)
    earnings: list[dict[str, Any]] = []
    if target.get("cik"):
        earn_df = _safe_load(
            lake,
            "earnings_announcements",
            where=pl.col("cik") == target["cik"],
        )
        if earn_df is not None and not earn_df.is_empty():
            for row in earn_df.sort("announced_at", descending=True).head(6).iter_rows(named=True):
                earnings.append(
                    {
                        "announced_at": row.get("announced_at"),
                        "event_date": row.get("event_date"),
                        "timing": row.get("timing"),
                        "reaction_date": row.get("reaction_date"),
                    }
                )

    # Summary KPIs over full (un-downsampled) series
    total_return = equity_curve[-1] - 1.0 if equity_curve else None
    max_dd = _max_drawdown(equity_curve) if equity_curve else None
    last_point = series[-1] if series else None
    first_point = series[0] if series else None

    return _jsonable(
        {
            "security": target,
            "adjust": adjust_applied,
            "range": range_key.upper(),
            "as_of": pit_cutoff,
            "lineage": lineage,
            "collisions": collisions[:8],
            "delisting": delisting_event,
            "renames": rename_markers,
            "metrics": {
                "sessions": len(series),
                "first_date": first_point["date"] if first_point else None,
                "last_date": last_point["date"] if last_point else None,
                "last_close": last_point["close"] if last_point else None,
                "last_adj_close": last_point["adj_close"] if last_point else None,
                "total_return": total_return,
                "max_drawdown": max_dd,
                "actions_count": len(actions),
            },
            "series": _downsample(series),
            "actions": actions[:20],
            "valuation": valuation,
            "fundamentals": fundamentals_rows,
            "earnings": earnings,
        }
    )


try:
    from equitylake_core.app.serve.sql import (
        guard_select as _core_guard_select,
    )
    from equitylake_core.app.serve.sql import (
        lock_readonly_connection as _core_lock_readonly_connection,
    )
    from equitylake_core.app.serve.sql import (
        run_readonly_sql as _core_run_readonly_sql,
    )
except ImportError:  # equitylake-core 0.5.0 compatibility
    _core_guard_select = None
    _core_lock_readonly_connection = None
    _core_run_readonly_sql = None


def _guard_select(sql_text: str) -> str:
    """Enforce a single read-only SELECT statement using DuckDB's own SQL parser."""
    if _core_guard_select is not None:
        return _core_guard_select(sql_text)
    text = str(sql_text or "").strip()
    if not text:
        raise ValueError("SQL query must not be empty")
    try:
        statements = duckdb.extract_statements(text)
    except duckdb.Error as exc:
        raise ValueError(f"Could not parse SQL: {exc}") from exc
    if len(statements) != 1:
        raise ValueError(f"Expected a single SELECT statement, got {len(statements)}")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise ValueError(f"Only SELECT queries are allowed (got {statements[0].type.name})")
    return text


def _lock_connection(con: duckdb.DuckDBPyConnection, root: Path) -> None:
    """Lock DuckDB to read-only access inside the lake's data directory."""
    if _core_lock_readonly_connection is not None:
        _core_lock_readonly_connection(con, [root / "data"])
        return
    con.execute("SET allowed_directories = ?", [[os.path.join(str(root / "data"), "")]])
    con.execute("SET enable_external_access = false")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET lock_configuration = true")


def run_sql(console: Console, sql_text: str, *, limit: int = SQL_DEFAULT_LIMIT) -> dict[str, Any]:
    """Execute a sandboxed, read-only DuckDB SELECT query over the lake's views."""
    if _core_run_readonly_sql is not None:
        with views(console.lake) as found:
            return _core_run_readonly_sql(
                found.con,
                sql_text,
                allowed_dirs=[console.lake.root / "data"],
                snapshot=found.snapshot,
                limit=limit,
            )
    text = _guard_select(sql_text)
    capped = max(1, min(int(limit), SQL_MAX_LIMIT))
    started = time.perf_counter()
    try:
        with views(console.lake) as found:
            _lock_connection(found.con, console.lake.root)
            relation = found.con.sql(text)
            frame = pl.from_arrow(relation.limit(capped).to_arrow_table())
            total = int(relation.aggregate("count(*)").limit(1).fetchall()[0][0])
            snapshot = found.snapshot
    except duckdb.Error as exc:
        raise ValueError(f"Query failed: {exc}") from exc
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
    return _jsonable(
        {
            "sql": text,
            "snapshot": snapshot,
            "elapsed_ms": elapsed_ms,
            "columns": [{"name": c, "type": str(t)} for c, t in frame.schema.items()],
            "rows": [list(row) for row in frame.iter_rows()],
            "returned": frame.height,
            "total": total,
            "truncated": frame.height < total,
        }
    )
