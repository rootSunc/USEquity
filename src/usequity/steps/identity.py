"""Rebuild securities and their attributes, then record that the weekly refresh ran."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

import polars as pl
from equitylake_core.lake import Commit, Lake
from equitylake_core.source import Fetcher

from usequity.datasets import securities
from usequity.datasets.securities import breaks, ciks, ids, unowned
from usequity.health import refreshed_label
from usequity.roles import Assignment, sources_for
from usequity.sources import alpaca, openfigi


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    moment: datetime,
    roles: list[Assignment],
    notes: list[str] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Commit | None:
    """Replace ``securities``, ``security_attributes`` and ``security_aliases`` from the
    reference list."""
    stored = (
        Lake.load(lake, securities.ALIASES.name)
        if lake.revisions(securities.ALIASES.name)
        else None
    )
    found, history, aliases = securities.fetch(
        fetcher,
        moment.date(),
        Lake.load(lake, "security_attributes"),
        renames=alpaca.NAME in sources_for(roles, "securities"),
        traded=lambda symbols: securities.traded_in(lake, symbols),
        figis=openfigi.NAME in sources_for(roles, "securities"),
        known=Lake.load(lake, "securities"),
        listed=securities.first_bars(lake),
        aliases=stored,
        refine=_refiner(lake, progress),
        progress=progress,
        notes=notes,
    )
    found, history, aliases = reconcile(lake, found, history, aliases, moment.date())
    aliases = ids.dated(aliases, stored)
    with lake.write(f"identity-{moment:%Y%m%d}") as write:
        for table, rows in [
            ("securities", found),
            ("security_attributes", history),
            (securities.ALIASES.name, aliases),
        ]:
            if write.replace(table, rows) != rows.height:
                raise ValueError(f"{table}: rejected identity rows")
        # Recorded even when nothing changed: the weekly rebuild was done.
        write.empty("securities", [refreshed_label(moment.date())])
        write.empty("security_attributes", [refreshed_label(moment.date())])
        write.empty(securities.ALIASES.name, [refreshed_label(moment.date())])
        return write.commit(message=f"identity {moment.date()}")


def _refiner(
    lake: Lake, progress: Callable[[str], None]
) -> Callable[[pl.DataFrame, pl.DataFrame], tuple[pl.DataFrame, pl.DataFrame]]:
    """Check CIKs against SEC, then cut the breaks, with what the lake stores."""
    has = {name for name in ("issuers", "filings", "daily_bars", "corporate_actions")
           if lake.revisions(name)}  # fmt: skip

    def refine(found: pl.DataFrame, history: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
        if {"issuers", "filings"} <= has:
            filers = set(
                Lake.load(
                    lake,
                    "filings",
                    columns=["cik", "form"],
                    where=pl.col("form").is_in(list(ciks.ISSUER_FORMS)),
                )["cik"].unique()
            )
            found, checked = ciks.check(found, Lake.load(lake, "issuers"), filers)
            progress(
                "cik check: "
                + ", ".join(f"{name} {checked[name]:,}" for name in ciks.CHECKS if name in checked)
            )
        if {"filings", "daily_bars"} <= has:
            common = found.filter(pl.col("asset_type") == "CS")["security_id"].implode()
            symbols = history.filter(pl.col("security_id").is_in(common))["symbol"].unique()
            bars = Lake.load(
                lake,
                "daily_bars",
                columns=["symbol", "trade_date", "close"],
                where=pl.col("symbol").is_in(symbols.to_list()),
            )
            actions = (
                Lake.load(
                    lake,
                    "corporate_actions",
                    where=pl.col("action_type").is_in(["split", "reverse_split"]),
                )
                if "corporate_actions" in has
                else pl.DataFrame()
            )
            candidates = breaks.jumps(bars, actions)
            filings = Lake.load(
                lake,
                "filings",
                columns=["cik", "form", "filed", "items"],
                where=((pl.col("form") == "8-K") & pl.col("items").str.contains("1.03"))
                | pl.col("form").str.starts_with("8-A12")
                | pl.col("form").is_in(list(breaks.REPORTS)),
            )
            found_breaks = breaks.find(history, found, candidates, filings)
            history, found = breaks.cut(history, found, found_breaks)
            explained = int(candidates["explained"].sum()) if candidates.height else 0
            progress(
                f"breaks: {candidates.height:,} closes over {breaks.JUMP:g}x the day before, "
                f"{explained:,} explained by splits, {found_breaks.height:,} cut "
                + str(dict(found_breaks.group_by("reason").len().iter_rows()))
            )
        return found, history

    return refine


def traded_runs(lake: Lake) -> pl.DataFrame:
    """Bound dated evidence by positive-volume runs separated by at least six months."""
    with lake.catalog() as catalog:
        if not catalog.has_table("daily_bars"):
            return pl.DataFrame(
                schema={
                    "symbol": pl.String,
                    "first": pl.Date,
                    "last": pl.Date,
                    "following": pl.Date,
                }
            )
        return pl.from_arrow(
            catalog.con.sql("""
        WITH trades AS (
           SELECT symbol, trade_date,
                  trade_date - lag(trade_date) OVER (PARTITION BY symbol ORDER BY trade_date) AS gap
           FROM lake.daily_bars WHERE volume > 0
        ), numbered AS (
           SELECT *, countif(coalesce(gap,0) >= 180) OVER (PARTITION BY symbol ORDER BY trade_date) AS block
           FROM trades
        ), runs AS (
           SELECT symbol,block,min(trade_date) AS first_day,max(trade_date) AS last_day,count(*) AS n
           FROM numbered GROUP BY 1,2
        )
        SELECT symbol, first_day AS "first",last_day AS "last",
               lead(first_day) OVER (PARTITION BY symbol ORDER BY block) AS following
        FROM runs QUALIFY n >= 5
        """).to_arrow_table()
        )


class _Bars:
    """The bars of some tickers, from one read of the table.

    The rules ask for one ticker at a time, hundreds of times, and a scan of
    ``daily_bars`` for one costs about as much as reading them all.
    """

    def __init__(self, read: Callable[[], pl.DataFrame]):
        self._read = read  # every ticker's bars, sorted by ticker
        self._rows: pl.DataFrame | None = None
        self._at: dict[str, tuple[int, int]] = {}

    def __call__(self, symbols: Iterable[str]) -> pl.DataFrame:
        if self._rows is None:
            self._rows = self._read()
            start = 0
            runs = self._rows.select(pl.col("symbol").rle()).unnest("symbol")
            for length, symbol in runs.select("len", "value").iter_rows():
                self._at[symbol] = (start, length)
                start += length
        found = [self._rows.slice(*self._at[s]) for s in sorted(set(symbols)) if s in self._at]
        return pl.concat(found) if found else self._rows.clear()


def _evidence(lake: Lake) -> unowned.Evidence:
    """Stored bars, fails to deliver and registrants, for the tickers in question."""

    def query(sql: str, schema: dict, **frames: pl.DataFrame) -> pl.DataFrame:
        with lake.catalog() as catalog:
            for name, frame in frames.items():
                catalog.con.register(name, frame.to_arrow())
            return pl.from_arrow(catalog.con.sql(sql).to_arrow_table()).cast(schema)

    bars = {"symbol": pl.String, "trade_date": pl.Date, "close": pl.Float64}
    with lake.catalog() as catalog:
        has = {name for name in ("fails_to_deliver", "issuers") if catalog.has_table(name)}

    def fails(symbols: Iterable[str]) -> pl.DataFrame:
        if "fails_to_deliver" not in has:
            return pl.DataFrame(schema=unowned.FAILS_SCHEMA)
        return query(
            """
            SELECT symbol, cusip, settlement_date, description
            FROM lake.fails_to_deliver
            WHERE cusip IN (
                SELECT DISTINCT cusip FROM lake.fails_to_deliver SEMI JOIN asked USING (symbol)
            )
            """,
            unowned.FAILS_SCHEMA,
            asked=pl.DataFrame({"symbol": list(symbols)}, schema={"symbol": pl.String}),
        )

    named: dict[str, list[str]] = {}
    if "issuers" in has:
        for row in Lake.load(lake, "issuers").iter_rows(named=True):
            named[row["cik"]] = [row["name"], *(row.get("former_names") or [])]
    return unowned.Evidence(
        unowned=lambda rows: query(
            """
            SELECT symbol, trade_date, close FROM lake.daily_bars b
            WHERE volume > 0 AND NOT EXISTS (
                SELECT 1 FROM held h WHERE h.symbol = b.symbol
                AND (h.start_date IS NULL OR h.start_date <= b.trade_date)
                AND (h.end_date IS NULL OR h.end_date >= b.trade_date)
            )
            """,
            bars,
            held=rows.filter(pl.col("line") == "regular").select(
                "symbol", "start_date", "end_date"
            ),
        ),
        bars=_Bars(
            lambda: query(
                "SELECT symbol, trade_date, close FROM lake.daily_bars WHERE volume > 0"
                " ORDER BY symbol, trade_date",
                bars,
            )
        ),
        fails=fails,
        names=lambda cik: named.get(cik or "", []),
    )


def reconcile(
    lake: Lake,
    found: pl.DataFrame,
    history: pl.DataFrame,
    aliases: pl.DataFrame,
    today,
    counts: dict[str, int] | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Use the same refinement for a weekly refresh and a historical replay."""
    from equitylake_core.raw import RawArchive

    from usequity.datasets.securities import history as dated
    from usequity.steps.listings import dated_classes

    observed = traded_runs(lake)
    if observed.is_empty():
        return found, history, aliases
    first = dict(observed.group_by("symbol").agg(pl.col("first").min()).iter_rows())
    records = dated_classes(RawArchive(lake.root))
    revised, spans = dated.reconcile(
        found,
        history,
        first=first,
        observed=observed,
        listings=records,
        evidence=_evidence(lake),
        counts=counts,
    )
    found, spans, aliases = ids.assign(
        revised, spans, previous=history, aliases=aliases, today=today
    )
    return _reporting(lake, found, spans), spans, aliases


def _reporting(lake: Lake, found: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """:func:`ciks.reporting` over the stored bars, issuers and filings."""
    with lake.catalog() as catalog:
        if not all(catalog.has_table(name) for name in ("issuers", "filings")):
            return found
        catalog.con.register(
            "held",
            history.filter(pl.col("line") == "regular")
            .select("security_id", "symbol", "start_date", "end_date")
            .to_arrow(),
        )
        spans = pl.from_arrow(
            catalog.con.sql("""
        SELECT security_id, min(trade_date) AS "first", max(trade_date) AS "last"
        FROM lake.daily_bars b JOIN held h ON h.symbol = b.symbol
            AND (h.start_date IS NULL OR h.start_date <= b.trade_date)
            AND (h.end_date IS NULL OR h.end_date >= b.trade_date)
        WHERE volume > 0 GROUP BY 1
        """).to_arrow_table()
        )
    filed = Lake.load(
        lake,
        "filings",
        columns=["cik", "form", "filed"],
        where=pl.col("form").is_in([*ciks.REPORTS, *ciks.ALIVE])
        & (pl.col("filed") >= spans["first"].min()),
    )
    return ciks.reporting(found, Lake.load(lake, "issuers"), spans, filed)


#: The upgrade that applies today's identity rules to the stored tables.
MIGRATION = "securities-traded-days"


def migrate(lake: Lake, *, apply: bool) -> dict[str, int]:
    """:func:`reconcile` the stored tables, without waiting for the weekly refresh."""
    tables = ("securities", "security_attributes", securities.ALIASES.name)
    if not all(lake.revisions(name) for name in tables[:2]):
        return {"affected": 0}
    stored = [
        Lake.load(lake, name) if lake.revisions(name) else pl.DataFrame(schema=ids.ALIASES_SCHEMA)
        for name in tables
    ]
    after = reconcile(lake, *stored, date.today())
    affected = 0
    for old, new in zip(stored, after, strict=True):
        rows = new.select(old.columns).cast(dict(old.schema))
        affected += rows.join(old, on=old.columns, how="anti", nulls_equal=True).height
        affected += old.join(rows, on=old.columns, how="anti", nulls_equal=True).height
    if apply and affected:
        with lake.write(MIGRATION) as write:
            for name, rows in zip(tables, after, strict=True):
                if write.replace(name, rows) != rows.height:
                    raise ValueError(f"{name}: rejected identity rows")
            write.commit(message="identity: today's rules on stored securities")
    return {"affected": affected}
