"""US lake location, construction and point-in-time reads."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
from duckdb import CatalogException
from equitylake_core.catalog import CATALOG_FILE
from equitylake_core.lake import Lake, Scan
from equitylake_core.read import as_of_moment, empty, latest
from equitylake_core.read import load as read

from usequity.calendar import EASTERN
from usequity.datasets import fundamentals
from usequity.datasets.fundamentals.derive import QUARTER
from usequity.intervals import IDENTITY, SPAN
from usequity.market import REGISTRY
from usequity.query.adjust import SPLIT_ONLY_MODE, SplitAdjustment, normalize_adjust
from usequity.query.identity import ISSUER_INPUTS, ciks_for
from usequity.query.universe import (
    CAP_AGE,
    LIQUID,
    LIQUID_COMMON,
    MARKET_CAP,
    TRAILING,
    bar_start,
)
from usequity.query.universe import INPUTS as UNIVERSE_INPUTS
from usequity.query.universe import spans as universe_spans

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
        columns=["trade_date", "symbol", "close"]
        + (["volume"] if name in (LIQUID, LIQUID_COMMON) else []),
    )
    if name in (LIQUID, LIQUID_COMMON):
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

    @classmethod
    def init(cls, root, registry, adjustment=None, identity=None):
        """Make an empty lake at *root*, recording the version that made it.

        ``useq upgrade`` owes a new lake no repair of rows an earlier version wrote.
        """
        from usequity import __version__
        from usequity.maintenance import upgrade

        made = not (Path(root) / CATALOG_FILE).is_file()
        lake = super().init(root, registry, adjustment, identity)
        if made:
            upgrade.record_creation(Path(root), __version__)
        return lake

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
        versions: bool = False,
        adjust: str | None = None,
        strict_adjust: bool = False,
        universe: str | None = None,
        on: date | str | None = None,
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
            versions=versions,
            adjust=adjust,
            strict_adjust=strict_adjust,
            universe=universe,
            on=on,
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
        versions: bool = False,
        adjust: str | None = None,
        strict_adjust: bool = False,
        universe: str | None = None,
        on: date | str | None = None,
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
        ``split`` (or ``qfq`` / ``forward``) for splits on the read's last
        bar's scale; ``split_only``, ``backward`` or ``hfq`` for splits and spin-offs
        on the security's first bar's scale; ``total_return`` for splits, USD cash
        dividends and spin-offs, on the first bar's scale.

        *universe* keeps rows whose ticker was in that pool on the row's day:
        ``listed_common``, ``listed_etf``, ``liquid`` (the 1,000 securities
        with the largest dollar volume over the previous 21 sessions,
        under their regular tickers on the selection day), ``liquid_common``
        (the same ranking limited to common stocks), or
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
        adjust = normalize_adjust(adjust)
        if adjust is not None and not spec.prices:
            raise ValueError(f"{dataset} has no adjustment")
        by_ticker = self.by_security(dataset)
        by_issuer = "cik" in spec.key
        if on is not None and spec.interval is None:
            raise ValueError(f"{dataset} declares no interval")
        if by_ticker and symbols is None and as_of is not None and spec.available is None:
            raise ValueError(
                f"{dataset} declares no availability, so it cannot be read as of a moment"
            )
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
                        load,
                        dataset,
                        start,
                        end,
                        columns,
                        where,
                        symbols,
                        day,
                        moment,
                        versions=versions,
                    )

            return Scan(collect)
        if not by_ticker:
            if dataset == "macro_indicators" and as_of is not None:
                raise ValueError(
                    "macro_indicators does not support as_of: FRED CSVs lack release times "
                    "and revision history. Use end to filter observation dates only."
                )
            # Fail loud via core when as_of is passed to a dataset without availability.
            return Lake.scan(
                self,
                dataset,
                start=start,
                end=end,
                columns=columns,
                snapshot=snapshot,
                where=where,
                as_of=as_of,
                versions=versions,
                on=on,
                sort=sort,
            )
        if columns is not None:
            allowed = set(spec.columns) | {"security_id"}
            unknown = [column for column in columns if column not in allowed]
            if unknown:
                raise ValueError(f"{dataset} has no column(s) {', '.join(unknown)}")
        version = self.snapshot() if snapshot is None else snapshot

        def load(name, **options):
            return Lake.load(self, name, snapshot=version, **options)

        if adjust is not None and load("adj_factors", columns=["ex_date"], sort=False).is_empty():
            raise ValueError("no adjustment factors: run `useq sync --actions`")
        # Core 0.4 adds security_id after reading the stored columns. Project
        # it in the requested position once identification is complete.
        required = None if columns is None else [c for c in columns if c != "security_id"]
        if universe is not None and required is not None:
            required = list(dict.fromkeys([*required, "symbol", spec.time, *spec.order]))
        scan = Lake.scan(
            self,
            dataset,
            start=start,
            end=end,
            columns=required,
            snapshot=version,
            where=where,
            as_of=as_of,
            versions=versions,
            adjust=SPLIT_ONLY_MODE if adjust == "split_only" else adjust,
            strict_adjust=strict_adjust,
            symbols=symbols,
            identify=True,
            on=on,
            sort=sort,
        )
        if universe is None and (columns is None or "security_id" not in columns):
            return scan

        def collect() -> pl.DataFrame:
            kept = scan.collect()
            if universe is not None:
                attributes = load("security_attributes")
                spans = _universe(load, universe, attributes, start, end)
                kept = IDENTITY.within(kept, spans, SPAN, spec.time)
                if sort:
                    keys = [column for column in spec.order if column in kept.columns]
                    if keys:
                        kept = kept.sort(keys, maintain_order=True)
            if columns is None:
                return kept
            wanted = list(columns)
            extra = [
                column
                for column in kept.columns
                if column not in spec.columns and column not in wanted
            ]
            return kept.select(*wanted, *extra)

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
        start_d = _day(start)
        end_d = _day(end)
        schema = {
            "symbol": pl.String,
            "security_id": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
        }
        if spans_df.is_empty():
            return pl.DataFrame(schema=schema)
        # Clip intervals to the requested [start, end] window and strip any
        # trailing warm-up sessions generated before start.
        if start_d is not None:
            spans_df = spans_df.filter(
                pl.col("end_date").is_null() | (pl.col("end_date") >= start_d)
            ).with_columns(
                pl.when(pl.col("start_date").is_null() | (pl.col("start_date") < start_d))
                .then(pl.lit(start_d, dtype=pl.Date))
                .otherwise(pl.col("start_date"))
                .alias("start_date")
            )
        if end_d is not None:
            spans_df = spans_df.filter(
                pl.col("start_date").is_null() | (pl.col("start_date") <= end_d)
            ).with_columns(
                pl.when(pl.col("end_date").is_null() | (pl.col("end_date") > end_d))
                .then(pl.lit(end_d, dtype=pl.Date))
                .otherwise(pl.col("end_date"))
                .alias("end_date")
            )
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
        if "security_aliases" in self.registry:
            aliases = load("security_aliases", columns=["alias", "security_id"], sort=False)
            if not aliases.is_empty():
                alias_map = aliases.rename({"security_id": "_canonical_sid"}).unique(
                    "alias", keep="last"
                )
                joined = (
                    joined.join(alias_map, left_on="security_id", right_on="alias", how="left")
                    .with_columns(pl.coalesce("_canonical_sid", "security_id").alias("security_id"))
                    .drop("_canonical_sid")
                )
        return joined

    def resolve_security_ids(self, ids: list[str], *, snapshot: int | None = None) -> list[str]:
        """Resolve historical/aliased ``security_id`` values to their canonical IDs."""
        if not ids or "security_aliases" not in self.registry:
            return list(ids)
        from usequity.datasets.securities.ids import resolve

        version = self.snapshot() if snapshot is None else snapshot
        aliases = Lake.load(
            self,
            "security_aliases",
            columns=["alias", "security_id"],
            snapshot=version,
            sort=False,
        )
        return resolve(aliases, list(ids))

    def load_with_receipt(self, dataset: str, **options):
        """:meth:`load`, and a :class:`usequity.query.receipt.Receipt` naming what it read."""
        from usequity.query.receipt import load_with_receipt

        return load_with_receipt(self, dataset, **options)

    def _load_by_issuer(
        self,
        load,
        dataset,
        start,
        end,
        columns,
        where,
        symbols,
        day,
        moment,
        *,
        versions: bool = False,
    ):
        spec = self.registry[dataset]
        if symbols is None and moment is not None and spec.available is None:
            raise ValueError(
                f"{dataset} declares no availability, so it cannot be read as of a moment"
            )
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
            if not versions:
                frame = latest(frame.sort("accession").lazy(), spec, "accepted_at")
            else:
                frame = frame.lazy()
            return frame.sort(list(spec.order)).select(wanted).collect()

        predicate = named if where is None else named & where
        if dataset == "fundamentals":
            predicate &= pl.col("period_end") <= pl.col("filed")
        # Issuers make no point-in-time claim: there *as_of* only says whom a symbol names.
        as_of = moment if spec.available is not None else None
        return load(
            dataset,
            start=start,
            end=end,
            where=predicate,
            as_of=as_of,
            versions=versions,
            columns=wanted,
        )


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
