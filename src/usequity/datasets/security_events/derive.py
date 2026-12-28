"""From the security master, filings and bars to ``security_events``. Pure frames, no lake.

A delisting's reason is the first of these its issuer's filings from
``BEFORE`` days before to ``AFTER`` days after the day show (experiment E2):

1. ``no_cik``            the security has no CIK
2. ``continues``         another security of the same CIK and type trades on past
                         ``CONTINUES`` days after (a ticker change, a reclassification)
3. ``de_spac``           SIC 6770 and a merger sign (below)
4. ``spac_liquidation``  SIC 6770 otherwise
5. ``bankruptcy``        8-K item 1.03 and no merger proxy (a completed merger can list
                         1.03 beside 2.01; a 363 sale has no shareholder vote)
6. ``merger``            8-K 2.01, a merger proxy, SC 14D9, SC TO-T or 425
7. ``exchange_removal``  8-K 3.01, or a 25-NSE
8. ``voluntary``         a Form 25 by the issuer, or a 15-12B/15-12G
9. ``foreign_filer``     files 20-F, 40-F or 6-K (no 8-K items to read)
10. ``no_filings``       nothing in the window
11. ``unknown``          filings, but none of the above

The deciding filing is the latest of its kind in the window.

The reference list has no delisting date for some securities it calls inactive
(1,109 on 2026-12-28, Anadarko and U.S. Steel among them). Theirs is the day
after the last bar, which is what most dated ones have.
"""

from __future__ import annotations

from datetime import timedelta

import polars as pl

from usequity.datasets.security_events.spec import DELISTING, LISTING, RENAME, SPEC

BEFORE, AFTER, CONTINUES = timedelta(days=365), timedelta(days=90), timedelta(days=30)
EIGHT_K = ("8-K", "8-K/A")
MERGER_FORMS = ("DEFM14A", "PREM14A", "SC 14D9", "SC TO-T", "425", "DEFM14C")
FOREIGN = ("20-F", "40-F", "6-K", "20-F/A", "6-K/A")
#: Forms a reason can rest on; others only count toward ``no_filings``.
FORMS = (*EIGHT_K, *MERGER_FORMS, *FOREIGN, "25", "25-NSE", "15-12B", "15-12G", "15-15D")
SPAC = "6770"

_SCHEMA = {name: pl.Date if kind == "DATE" else pl.String for name, kind in SPEC.columns.items()}


def derive(
    attributes: pl.DataFrame,
    securities: pl.DataFrame,
    filings: pl.DataFrame,
    issuers: pl.DataFrame,
    last_bars: pl.DataFrame,
    filed: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """The rows of ``security_events``.

    *filings* has ``cik``, ``accession``, ``form``, ``filed``, ``items`` (at
    least the :data:`FORMS`); *filed* has ``cik`` and ``filed`` of every
    filing, for ``no_filings`` (default: *filings*). *issuers* has ``cik``
    and ``sic``. *last_bars* has ``security_id`` and ``last_trade``.
    """
    regular = attributes.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued"))
    frames = [
        _listings(regular),
        _renames(regular),
        _delistings(regular, securities, filings, issuers, last_bars, filed),
    ]
    return (
        pl.concat([frame.select(list(SPEC.columns)) for frame in frames], how="vertical_relaxed")
        .unique(["security_id", "event_date", "event_type"], keep="first", maintain_order=True)
        .sort("event_date", "security_id", "event_type")
    )


def _empty() -> pl.DataFrame:
    return pl.DataFrame(schema=_SCHEMA)


def _with_nulls(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.with_columns(
        pl.lit(None, dtype=kind).alias(name)
        for name, kind in _SCHEMA.items()
        if name not in frame.columns
    )


def _listings(regular: pl.DataFrame) -> pl.DataFrame:
    first = (
        regular.sort("security_id", "start_date", nulls_last=False)
        .group_by("security_id", maintain_order=True)
        .first()
    )
    return _with_nulls(
        first.filter(pl.col("start_date").is_not_null()).select(
            "security_id",
            pl.col("start_date").alias("event_date"),
            pl.lit(LISTING).alias("event_type"),
            "symbol",
            pl.col("start_basis").alias("basis"),
        )
    )


def _renames(regular: pl.DataFrame) -> pl.DataFrame:
    ordered = regular.sort("security_id", "start_date", nulls_last=False).with_columns(
        pl.col("symbol").shift(-1).over("security_id").alias("new_symbol"),
        pl.col("start_date").shift(-1).over("security_id").alias("event_date"),
    )
    return _with_nulls(
        ordered.filter(
            (pl.col("status") == "renamed")
            & pl.col("event_date").is_not_null()
            & pl.col("new_symbol").is_not_null()
        ).select(
            "security_id",
            "event_date",
            pl.lit(RENAME).alias("event_type"),
            "symbol",
            "new_symbol",
            pl.col("basis"),
        )
    )


def _dated(securities: pl.DataFrame, last_bars: pl.DataFrame) -> pl.DataFrame:
    """*securities* with the day after the last bar for a missing ``delist_date``."""
    ended = last_bars.select("security_id", pl.col("last_trade").alias("_last"))
    return (
        securities.join(ended, on="security_id", how="left")
        .with_columns(
            pl.when(~pl.col("active").fill_null(False))
            .then(pl.coalesce("delist_date", pl.col("_last") + timedelta(days=1)))
            .otherwise(pl.col("delist_date"))
            .alias("delist_date")
        )
        .drop("_last")
    )


def _delistings(
    regular: pl.DataFrame,
    securities: pl.DataFrame,
    filings: pl.DataFrame,
    issuers: pl.DataFrame,
    last_bars: pl.DataFrame,
    filed: pl.DataFrame | None,
) -> pl.DataFrame:
    securities = _dated(securities, last_bars)
    gone = securities.filter(
        ~pl.col("active").fill_null(False)
        & pl.col("delist_date").is_not_null()
        & pl.col("security_id").is_in(regular["security_id"].unique().to_list())
    ).select(
        "security_id", "symbol", "asset_type", "cik", pl.col("delist_date").alias("event_date")
    )
    if gone.is_empty():
        return _empty()
    later = securities.filter(
        pl.col("cik").is_not_null() & pl.col("asset_type").is_not_null()
    ).select(
        "cik",
        "asset_type",
        pl.col("security_id").alias("successor"),
        pl.col("delist_date").alias("_until"),
        pl.col("active").fill_null(False).alias("_active"),
    )
    continues = (
        gone.join(later, on=["cik", "asset_type"])
        .filter(
            (pl.col("successor") != pl.col("security_id"))
            & (pl.col("_active") | (pl.col("_until") > pl.col("event_date") + CONTINUES))
        )
        .sort("successor")
        .group_by("security_id", maintain_order=True)
        .first()
        .select("security_id", "successor")
    )
    in_window = (pl.col("filed") >= pl.col("event_date") - BEFORE) & (
        pl.col("filed") <= pl.col("event_date") + AFTER
    )
    window = (
        gone.select("security_id", "cik", "event_date").join(filings, on="cik").filter(in_window)
    )
    counted = (
        gone.select("security_id", "cik", "event_date")
        .join((filed if filed is not None else filings).select("cik", "filed"), on="cik")
        .filter(in_window)
        .group_by("security_id")
        .len("_filings")
    )
    items = pl.col("items").fill_null("")
    eight_k = pl.col("form").is_in(EIGHT_K)
    kinds = {
        "k201": eight_k & items.str.contains("2.01", literal=True),
        "k103": eight_k & items.str.contains("1.03", literal=True),
        "k301": eight_k & items.str.contains("3.01", literal=True),
        "proxy": pl.col("form").is_in(MERGER_FORMS),
        "f25": pl.col("form") == "25",
        "f25nse": pl.col("form") == "25-NSE",
        "f15": pl.col("form").str.starts_with("15"),
        "foreign": pl.col("form").is_in(FOREIGN),
    }
    ordered = window.sort("filed", "accession")
    flags = ordered.group_by("security_id").agg(
        [cond.any().alias(name) for name, cond in kinds.items()]
        + [
            pl.struct("accession", "form").filter(cond).last().alias(f"_{name}")
            for name, cond in kinds.items()
        ]
    )
    frame = (
        gone.join(flags, on="security_id", how="left")
        .join(continues, on="security_id", how="left")
        .join(counted, on="security_id", how="left")
        .join(issuers.select("cik", "sic"), on="cik", how="left")
        .with_columns(pl.col(name).fill_null(False) for name in kinds)
        .with_columns(pl.col("_filings").fill_null(0))
    )
    merger = pl.col("k201") | pl.col("proxy")
    spac = pl.col("sic") == SPAC
    choices: list[tuple[pl.Expr, str, pl.Expr | None]] = [
        (pl.col("cik").is_null(), "no_cik", None),
        (pl.col("successor").is_not_null(), "continues", None),
        (spac & merger, "de_spac", pl.coalesce("_k201", "_proxy")),
        (spac, "spac_liquidation", None),
        (pl.col("k103") & ~pl.col("proxy"), "bankruptcy", pl.col("_k103")),
        (merger, "merger", pl.coalesce("_k201", "_proxy")),
        (pl.col("k301") | pl.col("f25nse"), "exchange_removal", pl.coalesce("_k301", "_f25nse")),
        (pl.col("f25") | pl.col("f15"), "voluntary", pl.coalesce("_f25", "_f15")),
        (pl.col("foreign"), "foreign_filer", pl.col("_foreign")),
        (pl.col("_filings") == 0, "no_filings", None),
    ]
    reason: pl.Expr = pl.lit("unknown")
    evidence: pl.Expr = pl.lit(None, dtype=frame.schema["_k201"])
    for condition, name, filing in reversed(choices):
        reason = pl.when(condition).then(pl.lit(name)).otherwise(reason)
        evidence = (
            pl.when(condition)
            .then(filing if filing is not None else pl.lit(None, dtype=frame.schema["_k201"]))
            .otherwise(evidence)
        )
    decided = frame.with_columns(reason.alias("reason"), evidence.alias("_evidence"))
    decided = decided.join(last_bars, on="security_id", how="left")
    return _with_nulls(
        decided.select(
            "security_id",
            "event_date",
            pl.lit(DELISTING).alias("event_type"),
            "symbol",
            "last_trade",
            "reason",
            "cik",
            pl.col("_evidence").struct.field("form").alias("form"),
            pl.col("_evidence").struct.field("accession").alias("accession"),
            pl.when(pl.col("reason") == "continues").then(pl.col("successor")).alias("successor"),
        )
    )


def last_bars(attributes: pl.DataFrame, bars: pl.DataFrame) -> pl.DataFrame:
    """``security_id`` and ``last_trade``: the last bar under any of its regular tickers.

    *bars* has ``symbol`` and ``trade_date``.
    """
    regular = attributes.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued"))
    spans = regular.select("symbol", "start_date", "end_date", "security_id")
    return (
        bars.join(spans, on="symbol")
        .filter(
            (pl.col("start_date").is_null() | (pl.col("trade_date") >= pl.col("start_date")))
            & (pl.col("end_date").is_null() | (pl.col("trade_date") <= pl.col("end_date")))
        )
        .group_by("security_id")
        .agg(pl.col("trade_date").max().alias("last_trade"))
    )
