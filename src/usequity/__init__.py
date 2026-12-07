"""USEquity: the US market package of EquityLake Core."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
from duckdb import CatalogException
from equitylake_core import hooks
from equitylake_core.lake import Lake
from equitylake_core.read import empty
from equitylake_core.read import load as read

from usequity.adjust import apply_adjustment
from usequity.calendar import EASTERN
from usequity.datasets import fundamentals
from usequity.datasets.fundamentals.derive import QUARTER
from usequity.identity import attach, ciks_for, intervals_for, within
from usequity.market import REGISTRY
from usequity.universe import LIQUID, bar_start
from usequity.universe import spans as universe_spans

__version__ = "0.2.0"

# Name the command a write refusal points to, before any lake is opened.
hooks.install(upgrade_command=lambda: "`usequity upgrade --apply`")

#: Environment variable naming the lake directory.
ROOT_ENV = "USEQUITY_ROOT"
#: Where the lake is when nothing says otherwise.
DEFAULT_ROOT = Path("~/usequity")


def lake_root(root: str | Path | None = None) -> Path:
    """The lake directory: *root*, else ``USEQUITY_ROOT``, else ``~/usequity``."""
    return Path(root or os.environ.get(ROOT_ENV) or DEFAULT_ROOT).expanduser()


def _day(value: date | datetime | str | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    return value


def _as_of(value: date | datetime | str | None) -> tuple[date | None, datetime | None]:
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            value = datetime.fromisoformat(value)
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError("as_of timestamps require a time zone offset")
        return value.astimezone(EASTERN).date(), value.astimezone(UTC)
    return value, None


def _universe(load, name: str, history: pl.DataFrame, start, end) -> pl.DataFrame:
    """Membership intervals for *name* over the rows being read."""
    securities = load("securities", columns=["security_id", "type"])
    if name != LIQUID:
        return universe_spans(name, securities, history)
    calendar = load("trading_calendar", end=end, columns=["date"]).sort("date")
    sessions = calendar["date"].to_list()
    first = bar_start(sessions, _day(start))
    bars = load(
        "daily_bars",
        start=first,
        end=end,
        columns=["date", "symbol", "close", "volume"],
    )
    return universe_spans(name, securities, history, bars=bars, sessions=sessions)


class USLake(Lake):
    """A lake of US datasets, read by security as well as by ticker."""

    def load(
        self,
        dataset: str,
        *,
        start=None,
        end=None,
        columns=None,
        snapshot: int | None = None,
        where=None,
        symbols=None,
        as_of: date | datetime | str | None = None,
        adjust: str | None = None,
        universe: str | None = None,
    ) -> pl.DataFrame:
        """The rows of *dataset*; one keyed by ticker and day also gets ``security_id``.

        *symbols* names securities, not tickers: ``["META"]`` returns the
        company's rows from when it traded as FB too, and none of an earlier
        security that used the ticker META. A symbol means the security that
        holds it now or held it last; with *as_of*, the one that held it on
        that day. Rows no ``symbol_history`` interval covers have a NULL
        ``security_id``.

        *adjust* restates ``daily_bars`` prices: ``split`` for splits, or
        ``total_return`` for splits and USD cash dividends. The newest price
        stays the raw price.

        *universe* keeps rows whose ticker was in that pool on the row's day:
        ``listed_common``, ``listed_etf``, or ``liquid`` (the 1,000 symbols
        with the largest dollar volume over the previous 21 sessions).

        The SEC datasets are keyed by CIK. There *symbols* names issuers
        (through the securities' CIKs, else SEC's ticker list) and *as_of*
        says what was known by that date (inclusive), or by the exact EDGAR
        acceptance time when given a timestamp with a time zone offset.
        ``fundamentals`` keeps one row per issuer, item and period, from the
        latest filing available to the query.
        """
        if adjust is not None and dataset != "daily_bars":
            raise ValueError(f"{dataset} has no adjustment")
        day, cutoff = _as_of(as_of)
        spec = self.registry[dataset]
        by_ticker = "symbol" in spec.key and spec.time is not None
        by_issuer = "cik" in spec.key
        if not (by_ticker or by_issuer) and symbols is not None:
            raise ValueError(f"{dataset} is not keyed by ticker and day")
        if universe is not None and not by_ticker:
            raise ValueError(f"{dataset} is not keyed by ticker and day")
        with self.catalog() as catalog, catalog.pin_snapshot(snapshot) as version:

            def load(name, **options):
                dataset_spec = self.registry[name]
                try:
                    return read(catalog, dataset_spec, snapshot=version, **options)
                except CatalogException as exc:
                    # The engine checks table names at the head before listing the pinned files.
                    if f"Table with name {name} does not exist at version {version}!" not in str(
                        exc
                    ):
                        raise
                    frame = empty(catalog, dataset_spec)
                    selected = options.get("columns")
                    return frame if selected is None else frame.select(selected)

            if by_issuer:
                return self._load_by_issuer(
                    load, dataset, start, end, columns, where, symbols, day, cutoff
                )
            if by_ticker:
                return self._load_by_ticker(
                    load, dataset, start, end, columns, where, symbols, day, adjust, universe
                )
            return load(dataset, start=start, end=end, columns=columns, where=where)

    def _load_by_ticker(
        self, load, dataset, start, end, columns, where, symbols, day, adjust, universe
    ):
        spec = self.registry[dataset]
        history = load("symbol_history")
        spans = None
        named = None
        if symbols is not None:
            spans = intervals_for(history, list(symbols), day)
            named = pl.col("symbol").is_in(spans["symbol"].unique().to_list())
            where = named if where is None else named & where
        frame = load(dataset, start=start, end=end, where=where)
        if spans is not None:
            frame = within(frame, spans, spec.time)
        if universe is not None:
            frame = within(frame, _universe(load, universe, history, start, end), spec.time)
        frame = attach(frame, history, spec.time)
        if dataset == "daily_bars":
            close_filter = named
            if where is not None:
                close_filter = pl.col("symbol").is_in(frame["symbol"].unique().to_list())
            official = load(
                "official_closes",
                start=start,
                end=end,
                columns=["date", "symbol", "price", "basis"],
                where=close_filter,
            ).rename({"price": "official_close", "basis": "close_basis"})
            frame = frame.join(official, on=["date", "symbol"], how="left")
        if adjust is not None:
            factors = load("adj_factors")
            if factors.is_empty():
                raise ValueError("no adjustment factors: run `usequity update --actions`")
            frame = apply_adjustment(frame, attach(factors, history, "ex_date"), adjust)
        extra = ["official_close", "close_basis"] if dataset == "daily_bars" else []
        wanted = list(columns) if columns is not None else [*spec.columns, *extra]
        unknown = [column for column in wanted if column not in [*spec.columns, *extra]]
        if unknown:
            raise ValueError(f"{dataset} has no column(s) {', '.join(unknown)}")
        return frame.select(*wanted, "security_id")

    def _load_by_issuer(self, load, dataset, start, end, columns, where, symbols, day, cutoff):
        spec = self.registry[dataset]
        named = pl.lit(True)
        if symbols is not None:
            ciks = ciks_for(
                load("symbol_history"),
                load("securities"),
                load("issuers"),
                list(symbols),
                day,
            )
            named = pl.col("cik").is_in(ciks)
        wanted = list(columns) if columns is not None else list(spec.columns)
        unknown = [column for column in wanted if column not in spec.columns]
        if unknown:
            raise ValueError(f"{dataset} has no column(s) {', '.join(unknown)}")

        if cutoff is not None and dataset in {"financial_facts", "fundamentals"}:
            accepted = load(
                "filings",
                columns=["cik", "accession", "accepted_at"],
                where=named & (pl.col("accepted_at") <= cutoff),
                sort=False,
            )
            if dataset == "fundamentals":
                frame = _fundamentals_at(load, accepted, named, start, end, where)
                return fundamentals.latest(frame).select(wanted)
            predicate = named if where is None else named & where
            frame = load(dataset, start=start, end=end, where=predicate)
            return frame.join(
                accepted, on=["cik", "accession"], how="semi", maintain_order="left"
            ).select(wanted)

        predicate = named if where is None else named & where
        if cutoff is not None and dataset == "filings":
            predicate &= pl.col("accepted_at") <= cutoff
        elif day is not None and "filed" in spec.columns:
            predicate &= pl.col("filed") <= day
        if dataset == "fundamentals":
            predicate &= pl.col("period_end") <= pl.col("filed")
        frame = load(dataset, start=start, end=end, where=predicate)
        if dataset == "fundamentals":
            frame = fundamentals.latest(frame)
        return frame.select(wanted)


def _fundamentals_at(load, accepted, named, start, end, where) -> pl.DataFrame:
    """Derive from available vintages so a same-day restatement cannot leak into a quarter."""
    predicate = (
        named & (pl.col("taxonomy") == "us-gaap") & pl.col("concept").is_in(fundamentals.concepts())
    )
    period = pl.col("period_end")
    first = date.fromisoformat(start) if isinstance(start, str) else start
    last = date.fromisoformat(end) if isinstance(end, str) else end
    selected = pl.lit(True)
    if first is not None:
        predicate &= period >= first - timedelta(days=QUARTER[1])
        selected &= period >= first
    if last is not None:
        predicate &= period <= last
        selected &= period <= last
    if accepted.is_empty():
        return load("fundamentals", where=pl.lit(False))
    facts = load("financial_facts", where=predicate, sort=False)
    frame = fundamentals.derive(facts.join(accepted, on=["cik", "accession"], how="inner"))
    return frame.filter(selected if where is None else selected & where)


def open_lake(root: str | Path | None = None) -> USLake:
    """The US lake at *root* (see :func:`lake_root`); it must have been made with ``usequity init``."""
    return USLake(lake_root(root), REGISTRY)


__all__ = [
    "DEFAULT_ROOT",
    "REGISTRY",
    "ROOT_ENV",
    "USLake",
    "__version__",
    "lake_root",
    "open_lake",
]
