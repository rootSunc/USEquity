"""USEquity: the US market package of EquityLake Core."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
from duckdb import CatalogException
from equitylake_core import hooks
from equitylake_core.lake import Lake, Scan
from equitylake_core.read import as_of_moment, empty, latest
from equitylake_core.read import load as read

from usequity.adjust import SplitAdjustment
from usequity.calendar import EASTERN
from usequity.datasets import fundamentals
from usequity.datasets.fundamentals.derive import QUARTER
from usequity.identity import ISSUER_INPUTS, ciks_for
from usequity.intervals import IDENTITY, SPAN
from usequity.market import REGISTRY
from usequity.universe import CAP_AGE, LIQUID, MARKET_CAP, TRAILING, bar_start
from usequity.universe import INPUTS as UNIVERSE_INPUTS
from usequity.universe import spans as universe_spans

__version__ = "1.0.0"

# Name the command a write refusal points to, before any lake is opened.
hooks.install(upgrade_command=lambda: "`useq upgrade --apply`")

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


def _as_of(value: date | datetime | str | None) -> tuple[date | None, date | datetime | None]:
    """The New York day *value* falls on, and *value* as a day or an aware timestamp."""
    if value is None:
        return None, None
    moment = as_of_moment(value)
    if isinstance(moment, datetime):
        return moment.astimezone(EASTERN).date(), moment
    return moment, moment


def _universe(
    load, name: str, history: pl.DataFrame, start, end, *, count: int | None = None
) -> pl.DataFrame:
    """Membership intervals for *name* over the rows being read."""
    needs = UNIVERSE_INPUTS.get(name, ())
    securities = (
        load("securities", columns=["security_id", "asset_type"])
        if "securities" in needs
        else pl.DataFrame()
    )
    if "trading_calendar" not in needs:
        return universe_spans(name, securities, history)
    calendar = load("trading_calendar", end=end, columns=["trade_date"]).sort("trade_date")
    sessions = calendar["trade_date"].to_list()
    # The market value needs only the session before; the dollar volume a trailing window.
    first = bar_start(sessions, _day(start), 1 if name == MARKET_CAP else TRAILING)
    bars = load(
        "daily_bars",
        start=first,
        end=end,
        sort=False,
        columns=["trade_date", "symbol", "close"] + (["volume"] if name == LIQUID else []),
    )
    if name == LIQUID:
        days = [d for d in sessions if first is None or d >= first]
        return universe_spans(name, securities, history, bars=bars, sessions=days, count=count)
    shares = load(
        "shares_outstanding",
        columns=[
            "security_id",
            "filed",
            "as_of_date",
            "shares",
            "accepted_at",
            "accession",
            "share_class",
            "flags",
            "shares_per_security",
        ],
        where=pl.col("security_id").is_not_null()
        & (pl.lit(True) if first is None else pl.col("filed") >= first - timedelta(days=CAP_AGE)),
    )
    factors = load(
        "adj_factors",
        end=end,
        columns=["symbol", "ex_date", "share_factor", "flags"],
        where=pl.col("share_factor") != 1,
    )
    return universe_spans(
        name,
        securities,
        history,
        bars=bars,
        sessions=sessions,
        shares=shares,
        factors=factors,
        count=count,
    )


class USLake(Lake):
    """A lake of US datasets, read by security as well as by ticker."""

    def __init__(self, root, registry, adjustment=None, identity=None):
        super().__init__(root, registry, adjustment or SplitAdjustment(), identity or IDENTITY)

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
        sort: bool = True,
    ) -> pl.DataFrame:
        """The rows of *dataset*: :meth:`scan` collected."""
        return self.scan(
            dataset,
            start=start,
            end=end,
            columns=columns,
            snapshot=snapshot,
            where=where,
            symbols=symbols,
            as_of=as_of,
            adjust=adjust,
            universe=universe,
            sort=sort,
        ).collect()

    def scan(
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
        sort: bool = True,
    ) -> Scan:
        """The lazy rows of *dataset*; one keyed by ticker and day also gets ``security_id``.

        *symbols* names securities, not tickers: ``["META"]`` returns the
        company's rows from when it traded as FB too, and none of an earlier
        security that used the ticker META. A symbol means the security that
        holds it now or held it last; with *as_of*, the one that held it on
        that day. Rows no ``security_attributes`` interval covers have a NULL
        ``security_id``.

        *adjust* adds adjusted ``daily_bars`` prices beside the stored ones
        (``adj_open`` … ``adj_vwap``, ``adj_volume``, ``adj_is_exact``):
        ``hfq`` for splits, kept on the security's first bar's scale; ``qfq``
        the same on the read's last bar's scale; ``total_return`` for splits,
        USD cash dividends and spin-offs, on the first bar's scale.

        *universe* keeps rows whose ticker was in that pool on the row's day:
        ``listed_common``, ``listed_etf``, ``liquid`` (the 1,000 securities
        with the largest dollar volume over the previous 21 sessions,
        under their regular tickers on the selection day), or
        ``market_cap`` (the 1,000 common stocks with the largest previous close
        times the share count filed before the day).

        The SEC datasets are keyed by CIK. There *symbols* names issuers
        (through the securities' CIKs, else SEC's ticker list) and *as_of*
        says what was known by that date (inclusive), or by the exact EDGAR
        acceptance time when given a timestamp with a time zone offset.
        ``fundamentals`` keeps one row per issuer, item and period, from the
        latest filing available to the query.

        ``macro_indicators`` has observation dates but no publication times
        or historical vintages. It rejects *as_of* even with a snapshot.
        """
        spec = self.registry[dataset]
        if adjust is not None and not spec.prices:
            raise ValueError(f"{dataset} has no adjustment")
        by_ticker = self.by_security(dataset)
        by_issuer = "cik" in spec.key
        if not (by_ticker or by_issuer) and symbols is not None:
            raise ValueError(f"{dataset} is not keyed by ticker and day")
        if universe is not None and not by_ticker:
            raise ValueError(f"{dataset} is not keyed by ticker and day")
        if by_issuer:
            day, moment = _as_of(as_of)

            def collect() -> pl.DataFrame:
                with self.catalog() as catalog, catalog.pin_snapshot(snapshot) as version:

                    def load(name, **options):
                        dataset_spec = self.registry[name]
                        try:
                            return read(
                                catalog,
                                dataset_spec,
                                snapshot=version,
                                registry=self.registry,
                                **options,
                            )
                        except CatalogException as exc:
                            # The engine checks table names at the head before listing the pinned
                            # files.
                            missing = f"Table with name {name} does not exist at version {version}!"
                            if missing not in str(exc):
                                raise
                            frame = empty(catalog, dataset_spec)
                            selected = options.get("columns")
                            return frame if selected is None else frame.select(selected)

                    return self._load_by_issuer(
                        load, dataset, start, end, columns, where, symbols, day, moment
                    )

            return Scan(collect)
        if not by_ticker:
            if dataset == "macro_indicators" and as_of is not None:
                raise ValueError(
                    "macro_indicators does not support as_of: FRED CSVs lack release times "
                    "and revision history. Use end to filter observation dates only."
                )
            # A dataset keyed by neither is read as of a moment only when it says when its
            # rows became known (fails_to_deliver); one that does not makes no such claim.
            return Lake.scan(
                self,
                dataset,
                start=start,
                end=end,
                columns=columns,
                snapshot=snapshot,
                where=where,
                as_of=as_of if spec.available is not None else None,
                sort=sort,
            )
        if columns is not None:
            unknown = [column for column in columns if column not in spec.columns]
            if unknown:
                raise ValueError(f"{dataset} has no column(s) {', '.join(unknown)}")
        version = self.snapshot() if snapshot is None else snapshot

        def load(name, **options):
            return Lake.load(self, name, snapshot=version, **options)

        if adjust is not None and load("adj_factors", columns=["ex_date"]).is_empty():
            raise ValueError("no adjustment factors: run `useq sync --actions`")
        if universe is None or spec.time is None:
            return Lake.scan(
                self,
                dataset,
                start=start,
                end=end,
                columns=columns,
                snapshot=version,
                where=where,
                as_of=as_of,
                adjust=adjust,
                symbols=symbols,
                identify=True,
                sort=sort,
            )

        def collect() -> pl.DataFrame:
            frame = Lake.load(
                self,
                dataset,
                start=start,
                end=end,
                columns=None,
                snapshot=version,
                where=where,
                as_of=as_of,
                adjust=adjust,
                symbols=symbols,
                identify=True,
                sort=sort,
            )
            attributes = load("security_attributes")
            kept = IDENTITY.within(
                frame, _universe(load, universe, attributes, start, end), SPAN, spec.time
            )
            if sort:
                keys = [column for column in spec.order if column in kept.columns]
                if keys:
                    kept = kept.sort(keys, maintain_order=True)
            if columns is None:
                return kept
            return kept.select(
                *columns, *(column for column in kept.columns if column not in spec.columns)
            )

        return Scan(collect)

    def universe_members(
        self,
        name: str,
        *,
        start=None,
        end=None,
        count: int | None = None,
        snapshot: int | None = None,
    ) -> pl.DataFrame:
        """Point-in-time membership intervals ``(symbol, security_id, start_date, end_date)`` for *name*.

        Decouples universe membership from price-bar loading so consumers can
        continue pricing holdings after they leave a ranked pool (``liquid`` or
        ``market_cap``), and supports configurable ``count`` (e.g. Top-500 / Top-1000).
        """
        version = self.snapshot() if snapshot is None else snapshot

        def load(dataset: str, **options):
            return Lake.load(self, dataset, snapshot=version, **options)

        attributes = load("security_attributes")
        spans_df = _universe(load, name, attributes, start, end, count=count)
        schema = {
            "symbol": pl.String,
            "security_id": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
        }
        if spans_df.is_empty():
            return pl.DataFrame(schema=schema)
        if attributes.is_empty() or "security_id" not in attributes.columns:
            return spans_df.with_columns(pl.lit(None, dtype=pl.String).alias("security_id")).select(
                list(schema)
            )
        attrs = attributes.select(
            "symbol",
            "security_id",
            pl.col("start_date").alias("_a_start"),
            pl.col("end_date").alias("_a_end"),
            *(["line"] if "line" in attributes.columns else []),
        )
        if "line" in attrs.columns:
            attrs = attrs.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued")).drop(
                "line"
            )
        joined = (
            spans_df.join(attrs, on="symbol", how="left")
            .filter(
                (
                    pl.col("_a_start").is_null()
                    | pl.col("end_date").is_null()
                    | (pl.col("_a_start") <= pl.col("end_date"))
                )
                & (
                    pl.col("_a_end").is_null()
                    | pl.col("start_date").is_null()
                    | (pl.col("_a_end") >= pl.col("start_date"))
                )
            )
            .with_columns(
                pl.max_horizontal("start_date", "_a_start").alias("start_date"),
                pl.min_horizontal("end_date", "_a_end").alias("end_date"),
            )
            .filter(
                pl.col("start_date").is_null()
                | pl.col("end_date").is_null()
                | (pl.col("start_date") <= pl.col("end_date"))
            )
            .select(list(schema))
            .unique()
            .sort(["symbol", "start_date", "end_date"], nulls_last=True)
        )
        return joined

    def load_with_receipt(self, dataset: str, **options):
        """:meth:`load`, and a :class:`usequity.receipt.Receipt` naming what it read."""
        from usequity.receipt import load_with_receipt

        return load_with_receipt(self, dataset, **options)

    def _load_by_issuer(self, load, dataset, start, end, columns, where, symbols, day, moment):
        spec = self.registry[dataset]
        named = pl.lit(True)
        if symbols is not None:
            ciks = ciks_for(
                *(load(name) for name in ISSUER_INPUTS),
                list(symbols),
                day,
            )
            named = pl.col("cik").is_in(ciks)
        wanted = list(columns) if columns is not None else list(spec.columns)
        unknown = [column for column in wanted if column not in spec.columns]
        if unknown:
            raise ValueError(f"{dataset} has no column(s) {', '.join(unknown)}")

        if dataset == "fundamentals" and moment is not None:
            filings, facts = fundamentals.AS_OF_INPUTS
            accepted = load(
                filings,
                columns=["cik", "accession", "accepted_at"],
                where=named,
                as_of=moment,
                sort=False,
            )
            if accepted.is_empty():
                return pl.DataFrame(schema=fundamentals.COLUMNS).select(wanted)
            frame = _fundamentals_at(load, facts, accepted, named, start, end, where)
            frame = latest(frame.sort("accession").lazy(), spec, "accepted_at")
            return frame.sort(list(spec.order)).select(wanted).collect()

        predicate = named if where is None else named & where
        if dataset == "fundamentals":
            predicate &= pl.col("period_end") <= pl.col("filed")
        # Issuers make no point-in-time claim: there *as_of* only says whom a symbol names.
        as_of = moment if spec.available is not None else None
        return load(dataset, start=start, end=end, where=predicate, as_of=as_of).select(wanted)


def _fundamentals_at(load, source, accepted, named, start, end, where) -> pl.DataFrame:
    """Derive from available vintages so a same-day restatement cannot leak into a quarter."""
    predicate = (
        named
        & pl.col("taxonomy").is_in(["us-gaap", "ifrs-full"])
        & pl.col("concept").is_in(fundamentals.concepts())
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
    facts = load(source, where=predicate, sort=False)
    frame = fundamentals.derive(facts.join(accepted, on=["cik", "accession"], how="inner"))
    return frame.filter(selected if where is None else selected & where)


def open_lake(root: str | Path | None = None) -> USLake:
    """The US lake at *root* (see :func:`lake_root`); it must have been made with ``useq init``."""
    return USLake(lake_root(root), REGISTRY)


#: Realtime quotes (:mod:`usequity.realtime`), imported on first use. A whole board is
#: ``usequity.realtime.market``: ``usequity.market`` is the market registry's module.
_REALTIME = frozenset({"quote", "quote_with_receipt", "watch", "intraday", "intraday_with_receipt"})


def bars(
    symbols,
    *,
    start=None,
    end=None,
    adjust: str | None = None,
    include_now: bool = False,
    root=None,
    lake: bool | None = None,
    fetch=None,
):
    """Daily bars of *symbols*.

    With a lake, the stored bars, and with *include_now* the live session too
    (see :mod:`usequity.realtime.bars`). With no lake, Yahoo's chart for today's
    ticker: unofficial, no delisted history. ``lake=False`` skips the lake even
    if one exists.
    """
    from usequity.ondemand import bars as yahoo_bars
    from usequity.ondemand import lake_ready

    use_lake = lake_ready(None if root in (None, False) else root) if lake is None else lake
    if use_lake:
        from usequity.realtime.api import bars as lake_bars

        return lake_bars(
            symbols,
            start=start,
            end=end,
            adjust=adjust,
            include_now=include_now,
            root=root,
        )
    if include_now:
        raise ValueError("include_now needs a lake (`useq init`)")
    options = {} if fetch is None else {"fetch": fetch}
    return yahoo_bars(
        symbols, start=start, end=end, adjust=adjust, root=root, lake=False, **options
    )


load_bars = bars


def __getattr__(name: str):
    if name == "realtime":
        import importlib

        return importlib.import_module("usequity.realtime")
    if name in _REALTIME:
        from usequity.realtime import api

        return getattr(api, name)
    raise AttributeError(f"module 'usequity' has no attribute {name!r}")


__all__ = [
    "DEFAULT_ROOT",
    "REGISTRY",
    "ROOT_ENV",
    "USLake",
    "__version__",
    "bars",
    "intraday",
    "intraday_with_receipt",
    "lake_root",
    "load_bars",
    "open_lake",
    "quote",
    "quote_with_receipt",
    "watch",
]
