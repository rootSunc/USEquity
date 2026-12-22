"""Reparse Alpaca answers offline, keeping coverage separate from comparison results.

A published row must appear in some kept answer. An answer with an
unpublished key is a warning. A missing request or broken page chain cannot
establish either claim, so report its scope and check the other requests.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import polars as pl
from equitylake_core.catalog import quote_identifier
from equitylake_core.lake import Lake
from equitylake_core.raw import RawArchive
from equitylake_core.raw_store import RawArchiveError
from equitylake_core.replay import compare

from usequity.datasets.corporate_actions.alpaca import PAGE, parse_actions
from usequity.datasets.daily_bars.alpaca import parse_bars
from usequity.datasets.official_closes import listing_on, select
from usequity.datasets.official_closes.alpaca import parse_closing_prints
from usequity.sources import alpaca
from usequity.sql import Views, views
from usequity.steps.bars import omitted_trades
from usequity.symbols import plain

__all__ = ["SESSIONS", "inspect", "replay"]

SESSIONS = 5
_BAR_COLUMNS = ("trade_date", "symbol", "open", "high", "low", "last", "volume", "vwap", "trades")
_CLOSE_COLUMNS = ("trade_date", "symbol", "price", "basis", "venue", "size", "at")
# seq and cross_check depend on the other source. action_id is not published.
_ACTION_COLUMNS = (
    "ex_date",
    *(column for column in PAGE if column not in {"ex_date", "action_id"}),
)
_COLUMNS = {"bars": _BAR_COLUMNS, "trades": _CLOSE_COLUMNS, "actions": _ACTION_COLUMNS}
_TABLE = {"bars": "daily_bars", "trades": "official_closes", "actions": "corporate_actions"}
_PARSE = {"bars": parse_bars, "trades": parse_closing_prints, "actions": parse_actions}


@dataclass
class _Answers:
    frames: list[pl.DataFrame] = field(default_factory=list)
    symbols: set[str] = field(default_factory=set)
    gaps: set[str] = field(default_factory=set)
    corrupt: bool = False
    incomplete_pages: int = 0


def _request_key(entry: dict) -> str:
    # Older archive sidecars kept the logical key in the request parameters.
    return entry.get("request_key") or entry["request_params"].get("key", "")


def _answers(
    archive: RawArchive, windows: dict[str, list[date]]
) -> dict[tuple[str, date], _Answers]:
    """Group pages by request, including symbols: a retry can reuse a chunk number."""
    groups = defaultdict(list)
    # Actions refresh a whole window. A later successful answer can withdraw
    # a previously announced event. Keep retries separate even for equal keys.
    capture = defaultdict(int)
    for kind, window in windows.items():
        if not window:
            continue
        pages = archive.store.sidecars(kind, alpaca.NAME)
        for _, entry in sorted(
            pages, key=lambda pair: (pair[1]["captured_at"], _request_key(pair[1]))
        ):
            base, _, page = _request_key(entry).partition("#")
            parts = base.split("/")
            if entry["response_status"] != 200 or parts[0] != kind or len(parts) < 3:
                continue
            start, end = parts[1:3]
            days = tuple(day for day in window if start[:10] <= str(day) <= end[:10])
            if not days:
                continue
            if kind == "actions" and not page:
                capture[base] += 1
            symbols = entry["request_params"].get("symbols", "")
            groups[kind, base, capture[base], symbols, days].append(entry)

    answers = defaultdict(_Answers)
    for (kind, _, _, symbols, days), entries in groups.items():
        frames = []
        requested, following = set(), set()
        gaps = set()
        corrupt = False
        for entry in entries:
            try:
                body = archive.body(alpaca.NAME, entry)
                token = json.loads(body).get("next_page_token")
                frames.append(_PARSE[kind](body))
                requested.add(entry["request_params"].get("page_token"))
                following.add(token or None)
            except (OSError, RawArchiveError) as exc:
                if isinstance(exc, FileNotFoundError) or isinstance(
                    exc.__cause__, FileNotFoundError
                ):
                    gaps.add("missing payload")
                else:
                    gaps.add("unreadable payload")
                    corrupt = True
            except (ValueError, KeyError, TypeError, AttributeError, pl.exceptions.PolarsError):
                gaps.add("invalid answer")
                corrupt = True
        if frames and (None not in requested or requested != following):
            gaps.add("incomplete pagination")
        for day in days:
            result = answers[kind, day]
            if gaps:
                result.incomplete_pages += len(frames)
                result.gaps.update(gaps)
                result.corrupt |= corrupt
            else:
                if kind == "actions":
                    result.frames.clear()
                result.frames.extend(frames)
                result.symbols.update(symbols.split(",") if symbols else ())
    return answers


def _recent(found: Views, kind: str, count: int) -> pl.DataFrame:
    table = _TABLE[kind]
    column = _COLUMNS[kind][0]
    columns = ", ".join(map(quote_identifier, _COLUMNS[kind]))
    return found.con.sql(
        f"SELECT {columns} FROM {table} WHERE source = ? AND {column} IN "
        f"(SELECT DISTINCT {column} FROM {table} WHERE source = ? AND {column} IS NOT NULL "
        f"ORDER BY {column} DESC LIMIT ?)",
        params=[alpaca.NAME, alpaca.NAME, count],
    ).pl()


def _said(kind: str, day: date, answers: _Answers, listing) -> pl.DataFrame:
    rows = pl.concat(answers.frames)
    if kind == "bars":
        rows = (
            rows.filter(pl.col("trade_date") == day)
            .rename({"close": "last"})
            .filter(pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
        )
    elif kind == "trades":
        rows = select(rows.unique(), listing_on(*listing, day), day)
    else:
        rows = rows.filter(pl.col("ex_date") == day)
    return rows.select(_COLUMNS[kind]).unique()


def _day(
    kind: str,
    day: date,
    stored: pl.DataFrame,
    answers: _Answers,
    expected: set[str],
    omitted: set[str],
    listing: tuple[pl.DataFrame, pl.DataFrame] | None,
) -> dict:
    name = _TABLE[kind]
    key = ("ex_date", "symbol", "action_type") if kind == "actions" else ("trade_date", "symbol")
    compared = 0
    if not answers.frames:
        if not answers.gaps and kind == "trades" and str(day) in omitted:
            status, state, detail = "not_required", "info", "backfill did not retain trades"
        else:
            status = "partial" if answers.incomplete_pages else "missing"
            state = "fail" if answers.corrupt else "warn"
            detail = ", ".join(sorted(answers.gaps)) or f"no kept {kind} pages"
        detail = f"{day}: skipped ({detail})"
    else:
        said = _said(kind, day, answers, listing).cast(stored.schema)
        scope = stored
        if kind != "actions":
            uncovered = (expected | set(stored["symbol"])) - answers.symbols
            if uncovered:
                answers.gaps.add(f"{len(uncovered)} symbols without a complete request")
                scope = stored.filter(pl.col("symbol").is_in(answers.symbols))
        compared = scope.height
        state, detail = _compare(scope, said, key, day)
        status = "replayed"
        if answers.gaps:
            status = "partial"
            state = "fail" if answers.corrupt or state == "fail" else "warn"
            detail += f"; partial, skipped: {', '.join(sorted(answers.gaps))}"
    return dict(
        dataset=name,
        source=alpaca.NAME,
        date=str(day),
        status=status,
        state=state,
        pages=len(answers.frames),
        incomplete_pages=answers.incomplete_pages,
        stored=stored.height,
        compared=compared,
        detail=detail,
    )


def inspect(lake: Lake, found: Views, *, sessions: int = SESSIONS) -> list[dict]:
    """One coverage record per source, dataset and session or ex-date at *found*."""
    if sessions < 1:
        raise ValueError("sessions must be positive")
    stored = {kind: _recent(found, kind, sessions) for kind in ("bars", "trades")}
    stored["bars"] = stored["bars"].with_columns(pl.col("volume").cast(pl.Float64))
    windows = {kind: sorted(set(frame["trade_date"])) for kind, frame in stored.items()}
    # A late declaration can have an ex-date months ahead. Include the bar
    # sessions as well, even when the lake has dropped the only action of a day.
    columns = ", ".join(map(quote_identifier, _ACTION_COLUMNS))
    actions = found.frame(f"SELECT {columns} FROM corporate_actions WHERE source = 'alpaca'")
    dates = sorted(set(actions["ex_date"].drop_nulls()))[-sessions:]
    windows["actions"] = sorted(set(dates) | set(windows["bars"]))
    stored["actions"] = actions.filter(pl.col("ex_date").is_in(windows["actions"]))
    # A session can have a complete answer with no closing prints.
    windows["trades"] = sorted(set(windows["bars"]) | set(windows["trades"]))[-sessions:]
    if not any(windows.values()):
        return []
    answers = _answers(RawArchive(lake.root), windows)
    omitted = omitted_trades(lake, found.snapshot)
    listing = None
    if any(answers["trades", day].frames for day in windows["trades"]):
        listing = (
            found.frame("SELECT * FROM security_attributes"),
            found.frame("SELECT * FROM securities"),
        )
    rows = []
    for kind, days in windows.items():
        for day in days:
            frame = stored[kind].filter(pl.col(_COLUMNS[kind][0]) == day)
            if kind == "actions" and frame.is_empty() and (kind, day) not in answers:
                continue
            expected = set()
            if kind == "trades":
                expected = set(stored["bars"].filter(pl.col("trade_date") == day)["symbol"])
            rows.append(_day(kind, day, frame, answers[kind, day], expected, omitted, listing))
    return rows


def checks(rows: list[dict]) -> list[tuple[str, str, str]]:
    """One verdict per table, naming every date and reason for an incomplete replay."""
    result = []
    for name in _TABLE.values():
        group = [row for row in rows if row["dataset"] == name]
        if not group:
            continue
        states = {row["state"] for row in group}
        state = next(s for s in ("fail", "warn", "info", "ok") if s in states)
        result.append((f"replay {name}", state, "; ".join(row["detail"] for row in group)))
    return result or [("replay", "info", "no Alpaca rows to replay")]


def replay(lake: Lake, *, sessions: int = SESSIONS) -> list[tuple[str, str, str]]:
    """The check lines alone, for callers that do not need the per-date counts."""
    with views(lake) as found:
        return checks(inspect(lake, found, sessions=sessions))


def _compare(
    stored: pl.DataFrame, said: pl.DataFrame, key: tuple[str, ...], day: date
) -> tuple[str, str]:
    found = compare(stored, said, key)
    problems = []
    if found.differs:
        problems.append(
            f"{found.differs:,} rows differ from every kept answer ({found.differ_sample})"
        )
    if found.unsaid:
        problems.append(f"{found.unsaid:,} rows in no kept answer ({found.unsaid_sample})")
    if found.unpublished:
        problems.append(f"{found.unpublished:,} answered rows not published")
    detail = "; ".join(problems) or f"{found.stored:,} rows match their kept answers"
    return found.state, f"{day}: {detail}"
