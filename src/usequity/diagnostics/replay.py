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
from equitylake_core.source import FetchError

from usequity.datasets.corporate_actions.alpaca import PAGE, parse_actions
from usequity.datasets.daily_bars.alpaca import parse_bars
from usequity.datasets.daily_bars.massive import GroupedDaily, grouped_request
from usequity.datasets.official_closes import select
from usequity.datasets.official_closes.alpaca import parse_closing_prints
from usequity.query.sql import Views, views
from usequity.sources import alpaca, massive
from usequity.steps import close_reviews
from usequity.steps.bars import omitted_trades
from usequity.steps.listings import replay_listing as _replay_listing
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
    prints: dict[str, list[dict]] = field(default_factory=dict)


def _request_key(entry: dict) -> str:
    # Older archive sidecars kept the logical key in the request parameters.
    return entry.get("request_key") or entry["request_params"].get("key", "")


def _answers(
    archive: RawArchive,
    windows: dict[str, list[date]],
    *,
    watch: dict[date, set[str]] | None = None,
    older: frozenset[date] = frozenset(),
) -> dict[tuple[str, date], _Answers]:
    """Group pages by request, including symbols: a retry can reuse a chunk number."""
    watch = watch or {}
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
            if kind == "trades" and older:
                days = tuple(
                    d for d in days if d not in older or watch[d].intersection(symbols.split(","))
                )
                if not days:
                    continue
            groups[kind, base, capture[base], symbols, days].append(entry)

    answers = defaultdict(_Answers)
    for (kind, _, _, symbols, days), entries in groups.items():
        frames = []
        requested, following = set(), set()
        prints = defaultdict(list)
        gaps = set()
        corrupt = False
        for entry in entries:
            try:
                body = archive.body(alpaca.NAME, entry)
                page = json.loads(body)
                token = page.get("next_page_token")
                # Selection discards the size and sub-microsecond time of an M print.
                # Preserve the reviewed symbols' actual closing and correction messages.
                if kind == "trades":
                    for day in days:
                        for symbol in watch.get(day, ()):
                            for trade in (page.get("trades") or {}).get(symbol, []):
                                if {"M", "6", "9"}.intersection(trade.get("c") or ()):
                                    prints[day, symbol].append(
                                        {k: trade.get(k) for k in ("t", "x", "s", "p", "c")}
                                    )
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
                if kind == "trades":
                    for symbol in watch.get(day, ()):
                        result.prints.setdefault(symbol, []).extend(prints[day, symbol])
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


def _bar_answers(
    archive: RawArchive, day: date, stored: pl.DataFrame, said: pl.DataFrame
) -> pl.DataFrame:
    """Exclude unpublished placeholders only when the session's discovery agrees."""
    zero = ((pl.col("volume") == 0) & (pl.col("trades") == 0)).fill_null(False)
    if not said.select(zero.any()).item():
        return said
    request = grouped_request(day)
    try:
        body = archive.latest(massive.NAME, request.key)
        if body is None:
            return said
        traded = set(GroupedDaily().parse(request, body)["symbol"])
    except (OSError, RawArchiveError, FetchError):
        return said
    # Apply the same completeness guard as fetch_day. Never remove the evidence
    # for a published zero-volume bar, or for a symbol the other source saw trade.
    if not set(stored["symbol"]) <= traded:
        return said
    return said.filter(~zero | pl.col("symbol").is_in(traded))


def _said(kind: str, day: date, answers: _Answers, listing: dict) -> pl.DataFrame:
    rows = pl.concat(answers.frames)
    if kind == "bars":
        rows = (
            rows.filter(pl.col("trade_date") == day)
            .rename({"close": "last"})
            .filter(pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
        )
    elif kind == "trades":
        rows = select(rows.unique(), listing, day)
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
    listing: dict,
    archive: RawArchive,
    *,
    reviews: dict[str, close_reviews.Review] | None = None,
    daily: pl.DataFrame | None = None,
    published: set[str] | None = None,
    review_only: bool = False,
) -> dict:
    name = _TABLE[kind]
    key = ("ex_date", "symbol", "action_type") if kind == "actions" else ("trade_date", "symbol")
    compared = 0
    said = (
        _said(kind, day, answers, listing).cast(stored.schema) if answers.frames else stored.clear()
    )
    if review_only:
        said = said.filter(pl.col("symbol").is_in(sorted(expected)))
    results = []
    accepted = []
    if reviews:
        assert daily is not None and published is not None
        references = close_reviews.references(archive, day)
        for symbol, review in sorted(reviews.items()):
            match = pl.col("symbol") == symbol
            current = close_reviews.observe(
                daily.filter(match),
                said.filter(match),
                symbol in published,
                listing.get(symbol),
                references.get(symbol),
                answers.prints.get(symbol, []),
            )
            result = review.result(current)
            results.append(result)
            if result["state"] == "verified":
                accepted.append(symbol)

    if not answers.frames:
        if not answers.gaps and kind == "trades" and str(day) in omitted:
            status, state, detail = "not_required", "info", "backfill did not retain trades"
        else:
            status = "partial" if answers.incomplete_pages else "missing"
            state = "fail" if answers.corrupt else "warn"
            detail = ", ".join(sorted(answers.gaps)) or f"no kept {kind} pages"
        detail = f"{day}: skipped ({detail})"
    else:
        eligible = _bar_answers(archive, day, stored, said) if kind == "bars" else said
        if accepted:
            eligible = eligible.filter(~pl.col("symbol").is_in(accepted))
        scope = stored
        if kind != "actions":
            uncovered = (expected | set(stored["symbol"])) - answers.symbols
            if uncovered:
                answers.gaps.add(f"{len(uncovered)} symbols without a complete request")
                scope = stored.filter(pl.col("symbol").is_in(answers.symbols))
        compared = scope.height
        state, detail = _compare(scope, eligible, key, day)
        if kind == "bars" and (skipped := said.height - eligible.height):
            detail += f"; {skipped:,} zero-trade placeholders excluded"
        status = "replayed"
        if answers.gaps:
            status = "partial"
            state = "fail" if answers.corrupt or state == "fail" else "warn"
            detail += f"; partial, skipped: {', '.join(sorted(answers.gaps))}"
    if accepted:
        detail += f"; verified, retained last sale: {', '.join(accepted)}"
    changed = [item["symbol"] for item in results if item["state"] == "changed"]
    if changed:
        state = "fail" if state == "fail" else "warn"
        detail += f"; last-sale review changed: {', '.join(changed)}"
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
        **({"reviews": results} if results else {}),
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
    # Reviewed exceptions remain under surveillance after the normal window rolls on.
    rows = []
    try:
        reviews = close_reviews.load(lake.root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        reviews = {}
        rows.append(
            dict(
                dataset="official_closes",
                source=alpaca.NAME,
                date=None,
                status="invalid",
                state="warn",
                detail="invalid last-sale review file",
                pages=0,
                incomplete_pages=0,
                stored=0,
                compared=0,
            )
        )
    older = frozenset(reviews).difference(windows["trades"])
    windows["trades"] = sorted(set(windows["trades"]) | older)
    if not any(windows.values()):
        return rows
    archive = RawArchive(lake.root)
    answers = _answers(
        archive, windows, watch={d: set(items) for d, items in reviews.items()}, older=older
    )
    omitted = omitted_trades(lake, found.snapshot)
    listing = None
    if any(answers["trades", day].frames for day in windows["trades"]):
        listing = (
            found.frame("SELECT * FROM security_attributes"),
            found.frame("SELECT * FROM securities"),
        )
    for kind, days in windows.items():
        for day in days:
            frame = stored[kind].filter(pl.col(_COLUMNS[kind][0]) == day)
            if kind == "actions" and frame.is_empty() and (kind, day) not in answers:
                continue
            expected = set()
            venues = {}
            daily = published = None
            decisions = reviews.get(day) if kind == "trades" else None
            if kind == "trades":
                if listing is not None and answers[kind, day].frames:
                    venues = _replay_listing(archive, *listing, day)
                expected = set(stored["bars"].filter(pl.col("trade_date") == day)["symbol"])
                if decisions:
                    params = [day, list(decisions)]
                    where = " WHERE trade_date = ? AND symbol IN (SELECT unnest(?))"
                    daily = found.con.sql("SELECT * FROM daily_bars" + where, params=params).pl()
                    held = found.con.sql(
                        "SELECT * FROM official_closes" + where, params=params
                    ).pl()
                    published = set(held["symbol"])
                    if day in older:
                        expected = set(decisions)
                        frame = held.filter(pl.col("source") == alpaca.NAME).select(_CLOSE_COLUMNS)
            rows.append(
                _day(
                    kind,
                    day,
                    frame,
                    answers[kind, day],
                    expected,
                    omitted,
                    venues,
                    archive,
                    reviews=decisions,
                    daily=daily,
                    published=published,
                    review_only=day in older and kind == "trades",
                )
            )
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
