"""Pure derivation of daily point-in-time ``valuation_metrics``. Pure frames, no lake."""

from __future__ import annotations

import math
from datetime import date, time

import polars as pl

from usequity.datasets.adj_factors.spec import SPLIT_INFERRED
from usequity.datasets.shares_outstanding.usable import flagged, usable
from usequity.datasets.valuation_metrics.spec import EQUITY_TYPES
from usequity.intervals import attach

_CLOSE_ET = time(16, 0, 0)

#: Maximum age (calendar days) for a share count to remain usable (matches universe.CAP_AGE).
SHARES_MAX_AGE = 400
#: Maximum age (calendar days) from fiscal period_end for fundamentals to remain usable.
FUNDAMENTALS_MAX_AGE = 500
#: Contiguous quarter gap bounds (calendar days).
_Q_GAP_MIN = 60
_Q_GAP_MAX = 120

SCHEMA: dict[str, pl.DataType] = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "close": pl.Float64,
    "shares_pit": pl.Float64,
    "market_cap": pl.Float64,
    "issuer_market_cap": pl.Float64,
    "net_income_ttm": pl.Float64,
    "revenue_ttm": pl.Float64,
    "equity_pit": pl.Float64,
    "pe_ttm": pl.Float64,
    "pb": pl.Float64,
    "ps_ttm": pl.Float64,
    "shares_filed": pl.Date,
    "fundamentals_filed": pl.Date,
}


def _with_effective_known_date(
    frame: pl.DataFrame,
    filed_col: str = "filed",
    accepted_col: str = "accepted_at",
    *,
    alias: str = "known_date",
    calendar: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Attach *alias* using ``trading_calendar.close_at`` (handling 13:00 ET early closes)
    when *calendar* is supplied, falling back to 16:00 ET otherwise."""
    if calendar is None or calendar.is_empty() or "close_at" not in calendar.columns:
        return frame.with_columns(_effective_known_date_expr(filed_col, accepted_col).alias(alias))
    cal = (
        calendar.select(
            pl.col("trade_date").cast(pl.Date).alias("_cal_date"),
            pl.col("close_at").cast(pl.Datetime("us", "UTC")).alias("_cal_close"),
        )
        .drop_nulls()
        .unique("_cal_date", keep="last")
    )
    local_dt = (
        pl.col(accepted_col).cast(pl.Datetime("us", "UTC")).dt.convert_time_zone("America/New_York")
    )
    utc_dt = pl.col(accepted_col).cast(pl.Datetime("us", "UTC"))
    out = frame.with_columns(local_dt.dt.date().alias("_acc_local_date")).join(
        cal, left_on="_acc_local_date", right_on="_cal_date", how="left"
    )
    after_close = (
        pl.when(pl.col("_cal_close").is_not_null())
        .then(utc_dt > pl.col("_cal_close"))
        .otherwise(local_dt.dt.time() > _CLOSE_ET)
    )
    accepted_eff = (
        pl.when(after_close)
        .then(pl.col("_acc_local_date") + pl.duration(days=1))
        .otherwise(pl.col("_acc_local_date"))
    )
    return out.with_columns(
        pl.when(pl.col(accepted_col).is_not_null())
        .then(pl.max_horizontal(pl.col(filed_col), accepted_eff))
        .otherwise(None)
        .alias(alias)
    ).drop("_acc_local_date", "_cal_close")


def _effective_known_date_expr(
    filed_col: str = "filed", accepted_col: str = "accepted_at"
) -> pl.Expr:
    """First calendar date on which a filing is visible at 16:00 ET regular-session close.

    An EDGAR filing accepted after 16:00 America/New_York becomes visible on the
    next calendar date so after-hours disclosures never leak into that session's close.
    """
    local_dt = (
        pl.col(accepted_col).cast(pl.Datetime("us", "UTC")).dt.convert_time_zone("America/New_York")
    )
    accepted_eff = (
        pl.when(local_dt.dt.time() > _CLOSE_ET)
        .then(local_dt.dt.date() + pl.duration(days=1))
        .otherwise(local_dt.dt.date())
    )
    return (
        pl.when(pl.col(accepted_col).is_not_null())
        .then(pl.max_horizontal(pl.col(filed_col), accepted_eff))
        .otherwise(None)
    )


def _cumulative_share_factors(factors: pl.DataFrame, regular: pl.DataFrame) -> pl.DataFrame:
    """Cumulative split factor per ``security_id`` over ``ex_date`` (excluding inferred splits)."""
    empty = pl.DataFrame(
        schema={"security_id": pl.String, "ex_date": pl.Date, "cum_sf": pl.Float64}
    )
    if factors.is_empty() or regular.is_empty():
        return empty
    changes = factors.filter(
        pl.col("share_factor").is_not_null()
        & pl.col("share_factor").is_finite()
        & (pl.col("share_factor") > 0)
        & (pl.col("share_factor") != 1.0)
    )
    if "flags" in changes.columns:
        changes = changes.filter(~pl.col("flags").list.contains(SPLIT_INFERRED).fill_null(False))
    if changes.is_empty():
        return empty
    attached = (
        attach(changes.select("symbol", "ex_date", "share_factor"), regular, "ex_date")
        .drop_nulls("security_id")
        .group_by("security_id", "ex_date")
        .agg(pl.col("share_factor").product().alias("share_factor"))
        .sort(["security_id", "ex_date"])
    )
    if attached.is_empty():
        return empty
    return attached.with_columns(
        pl.col("share_factor").cum_prod().over("security_id").alias("cum_sf")
    ).select("security_id", "ex_date", "cum_sf")


def _regular_history(history: pl.DataFrame) -> pl.DataFrame:
    if "line" not in history.columns:
        return history
    return history.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued"))


def _prepare_tied_shares(
    shares: pl.DataFrame, *, calendar: pl.DataFrame | None = None
) -> pl.DataFrame:
    empty = pl.DataFrame(
        schema={
            "security_id": pl.String,
            "known_date": pl.Date,
            "shares_filed": pl.Date,
            "shares_base": pl.Date,
            "shares_raw": pl.Float64,
        }
    )
    if shares.is_empty():
        return empty
    shares = usable(shares)
    cols = set(shares.columns)
    ties = [c for c in ("accepted_at", "accession", "share_class") if c in cols]
    filtered = shares.filter(
        pl.col("security_id").is_not_null()
        & pl.col("filed").is_not_null()
        & pl.col("shares").is_not_null()
        & pl.col("shares").is_finite()
        & (pl.col("shares") > 0)
    )
    if "accepted_at" in cols:
        filtered = _with_effective_known_date(filtered, calendar=calendar)
    else:
        filtered = filtered.with_columns(pl.lit(None, dtype=pl.Date).alias("known_date"))
    out = (
        filtered.drop_nulls("known_date")
        .sort(["security_id", "known_date", "filed", "as_of_date", *ties], nulls_last=False)
        .unique(["security_id", "known_date"], keep="last")
        .select(
            "security_id",
            "known_date",
            pl.col("filed").alias("shares_filed"),
            pl.coalesce("as_of_date", "filed").alias("shares_base"),
            pl.col("shares").cast(pl.Float64).alias("shares_raw"),
        )
        .sort(["security_id", "known_date"])
    )
    return out


def _prepare_unlisted_shares(
    shares: pl.DataFrame, *, calendar: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Unlisted common classes (e.g. super-voting Class B) per issuer for issuer_market_cap.

    They are valued at the listed security's price, so for depositary shares they
    are counted in those. A filing with an unfit count is left out whole: a sum
    without one of its classes would understate the issuer. When an issuer that
    previously reported unlisted shares files a clean subsequent report without
    ``class_not_mapped`` rows (e.g. after converting Class B to listed Class A),
    an explicit zero-share row clears the stale unlisted count immediately.
    """
    empty = pl.DataFrame(
        schema={
            "cik": pl.String,
            "unlisted_known": pl.Date,
            "unlisted_filed": pl.Date,
            "unlisted_base": pl.Date,
            "unlisted_raw": pl.Float64,
        }
    )
    if shares.is_empty() or "flags" not in shares.columns or "cik" not in shares.columns:
        return empty
    cols = set(shares.columns)
    clean_shares = shares.join(shares.filter(flagged()), on=["cik", "accession"], how="anti")
    unlisted = clean_shares.filter(
        pl.col("security_id").is_null()
        & pl.col("cik").is_not_null()
        & pl.col("filed").is_not_null()
        & pl.col("shares").is_not_null()
        & pl.col("shares").is_finite()
        & (pl.col("shares") > 0)
        & pl.col("flags").list.contains("class_not_mapped").fill_null(False)
        & ~pl.col("flags").list.contains("total_of_classes").fill_null(False)
        & ~pl.col("flags").list.contains("classes_not_split").fill_null(False)
    )
    if unlisted.is_empty():
        return empty
    if "shares_per_security" in cols:
        ratios = (
            shares.drop_nulls("shares_per_security")
            .group_by("cik", "accession")
            .agg(pl.col("shares_per_security").max().alias("_ratio"))
        )
        unlisted = unlisted.join(ratios, on=["cik", "accession"], how="left").with_columns(
            pl.col("shares") / pl.col("_ratio").fill_null(1.0),
            # As in usable(): the stated ratio already includes changes up to the filing.
            pl.when(pl.col("_ratio").fill_null(1.0) != 1)
            .then("filed")
            .otherwise("as_of_date")
            .alias("as_of_date"),
        )
    unlisted_with_known = (
        _with_effective_known_date(unlisted, alias="unlisted_known", calendar=calendar)
        if "accepted_at" in cols
        else unlisted.with_columns(pl.lit(None, dtype=pl.Date).alias("unlisted_known"))
    )
    per_filing = (
        unlisted_with_known.with_columns(_base=pl.coalesce("as_of_date", "filed"))
        .drop_nulls("unlisted_known")
        .group_by("cik", "accession", "unlisted_known", "filed")
        .agg(
            pl.col("shares").cast(pl.Float64).sum().alias("unlisted_raw"),
            pl.col("_base").max().alias("unlisted_base"),
            *(
                [pl.col("accepted_at").max().alias("_acc_at")]
                if "accepted_at" in cols
                else [pl.lit(None, dtype=pl.Datetime("us", "UTC")).alias("_acc_at")]
            ),
        )
    )
    if per_filing.is_empty():
        return empty
    # Emit explicit 0.0 rows for clean filings of the same CIKs that carry listed
    # share counts without any unlisted class, preventing 400-day double-counting
    # after unlisted shares convert into listed classes.
    unlisted_ciks = per_filing.select("cik").unique()
    cleared_filings = (
        clean_shares.join(unlisted_ciks, on="cik", how="semi")
        .join(per_filing.select("cik", "accession").unique(), on=["cik", "accession"], how="anti")
        .filter(
            pl.col("security_id").is_not_null()
            & pl.col("filed").is_not_null()
            & pl.col("shares").is_not_null()
            & pl.col("shares").is_finite()
            & (pl.col("shares") > 0)
        )
    )
    if not cleared_filings.is_empty():
        cleared_known = (
            _with_effective_known_date(cleared_filings, alias="unlisted_known", calendar=calendar)
            if "accepted_at" in cols
            else cleared_filings.with_columns(pl.lit(None, dtype=pl.Date).alias("unlisted_known"))
        )
        zero_rows = (
            cleared_known.drop_nulls("unlisted_known")
            .group_by("cik", "accession", "unlisted_known", "filed")
            .agg(
                pl.lit(0.0, dtype=pl.Float64).alias("unlisted_raw"),
                pl.col("filed").max().alias("unlisted_base"),
                *(
                    [pl.col("accepted_at").max().alias("_acc_at")]
                    if "accepted_at" in cols
                    else [pl.lit(None, dtype=pl.Datetime("us", "UTC")).alias("_acc_at")]
                ),
            )
        )
        per_filing = pl.concat([per_filing, zero_rows], how="vertical_relaxed")
    return (
        per_filing.sort(["cik", "unlisted_known", "filed", "_acc_at", "accession"])
        .unique(["cik", "unlisted_known"], keep="last")
        .select(
            "cik",
            "unlisted_known",
            pl.col("filed").alias("unlisted_filed"),
            "unlisted_base",
            "unlisted_raw",
        )
        .sort(["cik", "unlisted_known"])
    )


def _ttm_flow(
    quarters: dict[str, tuple[date, float]],
    years: dict[str, tuple[date, float]],
) -> tuple[float | None, date | None]:
    """Latest TTM from 4 contiguous quarters when at least as fresh as latest annual, else annual."""
    q_by_end: dict[date, float] = {}
    for pend, val in quarters.values():
        q_by_end[pend] = val
    q_sorted = sorted(q_by_end.items())

    y_best: tuple[date, float] | None = None
    for pend, val in years.values():
        if y_best is None or pend > y_best[0]:
            y_best = (pend, val)

    if len(q_sorted) >= 4:
        last4 = q_sorted[-4:]
        contiguous = all(
            _Q_GAP_MIN <= (later[0] - earlier[0]).days <= _Q_GAP_MAX
            for earlier, later in zip(last4, last4[1:], strict=False)
        )
        if contiguous and (y_best is None or last4[-1][0] >= y_best[0]):
            total = math.fsum(v for _, v in last4)
            if math.isfinite(total):
                return total, last4[-1][0]

    if y_best is not None and math.isfinite(y_best[1]):
        return y_best[1], y_best[0]
    return None, None


def _latest_instant(instants: dict[str, tuple[date, float]]) -> tuple[float | None, date | None]:
    best: tuple[date, float] | None = None
    for pend, val in instants.values():
        if best is None or pend > best[0]:
            best = (pend, val)
    if best is not None and math.isfinite(best[1]):
        return best[1], best[0]
    return None, None


def _build_pit_fundamentals(
    fundamentals: pl.DataFrame,
    filings: pl.DataFrame,
    *,
    calendar: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Compact PIT fundamental timeline ``(cik, known_date, net_income_ttm, revenue_ttm, equity_pit, ...)``."""
    schema = {
        "cik": pl.String,
        "fund_known": pl.Date,
        "net_income_ttm": pl.Float64,
        "net_income_end": pl.Date,
        "revenue_ttm": pl.Float64,
        "revenue_end": pl.Date,
        "equity_pit": pl.Float64,
        "equity_end": pl.Date,
        "fundamentals_filed": pl.Date,
    }
    if fundamentals.is_empty():
        return pl.DataFrame(schema=schema)

    wanted = fundamentals.filter(
        pl.col("item").is_in(["net_income", "revenue", "equity"])
        & (pl.col("unit") == "USD")
        & pl.col("value").is_not_null()
        & pl.col("value").is_finite()
        & pl.col("period_end").is_not_null()
        & pl.col("filed").is_not_null()
    ).select("cik", "accession", "item", "period_type", "period", "period_end", "filed", "value")
    if wanted.is_empty():
        return pl.DataFrame(schema=schema)

    if filings.is_empty() or "accepted_at" not in filings.columns:
        return pl.DataFrame(schema=schema)
    acc = filings.select("cik", "accession", "accepted_at").unique(
        ["cik", "accession"], keep="last"
    )
    wanted = wanted.join(acc, on=["cik", "accession"], how="inner")

    wanted = (
        _with_effective_known_date(wanted, "filed", "accepted_at", calendar=calendar)
        .drop_nulls("known_date")
        .sort(["cik", "known_date", "accepted_at", "accession", "item", "period_type", "period"])
    )
    if wanted.is_empty():
        return pl.DataFrame(schema=schema)

    out_rows: list[tuple] = []
    cur_cik: str | None = None
    cur_known: date | None = None
    ni_q: dict[str, tuple[date, float]] = {}
    ni_y: dict[str, tuple[date, float]] = {}
    rev_q: dict[str, tuple[date, float]] = {}
    rev_y: dict[str, tuple[date, float]] = {}
    eq_i: dict[str, tuple[date, float]] = {}
    max_filed: date | None = None

    def _flush(cik_val: str, known_val: date) -> None:
        ni_val, ni_end = _ttm_flow(ni_q, ni_y)
        rev_val, rev_end = _ttm_flow(rev_q, rev_y)
        eq_val, eq_end = _latest_instant(eq_i)
        if ni_val is None and rev_val is None and eq_val is None:
            return
        out_rows.append(
            (cik_val, known_val, ni_val, ni_end, rev_val, rev_end, eq_val, eq_end, max_filed)
        )

    for cik, known, item, ptype, period, pend, filed, val in wanted.select(
        "cik", "known_date", "item", "period_type", "period", "period_end", "filed", "value"
    ).iter_rows():
        if cik != cur_cik:
            if cur_cik is not None and cur_known is not None:
                _flush(cur_cik, cur_known)
            cur_cik = cik
            cur_known = known
            ni_q, ni_y, rev_q, rev_y, eq_i = {}, {}, {}, {}, {}
            max_filed = None
        elif known != cur_known:
            if cur_known is not None:
                _flush(cur_cik, cur_known)
            cur_known = known

        if max_filed is None or filed > max_filed:
            max_filed = filed
        if item == "net_income":
            if ptype == "quarter":
                ni_q[period] = (pend, float(val))
            elif ptype == "year":
                ni_y[period] = (pend, float(val))
        elif item == "revenue":
            if ptype == "quarter":
                rev_q[period] = (pend, float(val))
            elif ptype == "year":
                rev_y[period] = (pend, float(val))
        elif item == "equity" and ptype == "instant":
            eq_i[period] = (pend, float(val))

    if cur_cik is not None and cur_known is not None:
        _flush(cur_cik, cur_known)

    if not out_rows:
        return pl.DataFrame(schema=schema)
    return pl.DataFrame(out_rows, schema=schema, orient="row").sort(["cik", "fund_known"])


def derive(
    bars: pl.DataFrame,
    adj_factors: pl.DataFrame,
    securities: pl.DataFrame,
    history: pl.DataFrame,
    shares_outstanding: pl.DataFrame,
    fundamentals: pl.DataFrame,
    filings: pl.DataFrame,
    *,
    calendar: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Compute daily point-in-time valuation metrics for regular common stocks and ADRs."""
    if bars.is_empty() or securities.is_empty() or history.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    prepared = prepare_valuation(
        adj_factors,
        securities,
        history,
        shares_outstanding,
        _build_pit_fundamentals(fundamentals, filings, calendar=calendar),
        calendar=calendar,
    )
    if prepared is None:
        return pl.DataFrame(schema=SCHEMA)
    return _derive_sessions(bars, *prepared)


def prepare_valuation(
    adj_factors, securities, history, shares_outstanding, timeline, *, calendar=None
):
    """Prepare the full event history once, independently of the session window."""
    sec_eq = (
        securities.filter(pl.col("asset_type").is_in(list(EQUITY_TYPES)))
        .select("security_id", "cik")
        .drop_nulls("security_id")
        .unique("security_id", keep="last")
    )
    if sec_eq.is_empty():
        return None

    regular = _regular_history(history).join(
        sec_eq.select("security_id"), on="security_id", how="semi"
    )
    if regular.is_empty():
        return None

    return (
        sec_eq,
        regular,
        _prepare_tied_shares(shares_outstanding, calendar=calendar),
        _cumulative_share_factors(adj_factors, regular),
        _prepare_unlisted_shares(shares_outstanding, calendar=calendar),
        timeline,
    )


def _derive_sessions(bars, sec_eq, regular, tied, cum_sf, unlisted, pit_fund):
    """Use complete sessions so every class of an issuer contributes to its cap."""
    clean_bars = (
        bars.select("trade_date", "symbol", pl.col("close").cast(pl.Float64))
        .drop_nulls(["trade_date", "symbol", "close"])
        .filter(pl.col("close").is_finite() & (pl.col("close") > 0))
    )
    if clean_bars.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    base = (
        attach(clean_bars, regular, "trade_date")
        .drop_nulls("security_id")
        .join(sec_eq, on="security_id", how="left")
        .sort(["security_id", "trade_date", "symbol"])
        .unique(["trade_date", "symbol"], keep="last")
        .sort(["security_id", "trade_date"])
    )
    if base.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    # 1. Join PIT per-security share counts and restate across splits via cumulative share_factor.
    if not tied.is_empty():
        frame = base.join_asof(
            tied,
            left_on="trade_date",
            right_on="known_date",
            by="security_id",
            strategy="backward",
            allow_exact_matches=True,
            check_sortedness=False,
        )
        fresh = pl.col("shares_filed").is_not_null() & (
            (pl.col("trade_date") - pl.col("shares_filed")).dt.total_days() <= SHARES_MAX_AGE
        )
        frame = frame.with_columns(
            pl.when(fresh).then(pl.col("shares_raw")).otherwise(None).alias("shares_raw"),
            pl.when(fresh).then(pl.col("shares_filed")).otherwise(None).alias("shares_filed"),
            pl.when(fresh).then(pl.col("shares_base")).otherwise(None).alias("shares_base"),
        )
        if not cum_sf.is_empty():
            frame = frame.sort(["security_id", "trade_date"]).join_asof(
                cum_sf.rename({"ex_date": "_sf_t_date", "cum_sf": "_sf_trade"}),
                left_on="trade_date",
                right_on="_sf_t_date",
                by="security_id",
                strategy="backward",
                allow_exact_matches=True,
                check_sortedness=False,
            )
            has_base = frame.filter(pl.col("shares_base").is_not_null())
            no_base = frame.filter(pl.col("shares_base").is_null()).with_columns(
                pl.lit(1.0, dtype=pl.Float64).alias("_sf_base")
            )
            if not has_base.is_empty():
                has_base = (
                    has_base.sort(["security_id", "shares_base"])
                    .join_asof(
                        cum_sf.rename({"ex_date": "_sf_b_date", "cum_sf": "_sf_base"}),
                        left_on="shares_base",
                        right_on="_sf_b_date",
                        by="security_id",
                        strategy="backward",
                        allow_exact_matches=True,
                        check_sortedness=False,
                    )
                    .drop("_sf_b_date")
                )
            frame = (
                pl.concat([has_base, no_base], how="diagonal_relaxed")
                .with_columns(
                    (
                        pl.col("shares_raw")
                        * pl.col("_sf_base").fill_null(1.0)
                        / pl.col("_sf_trade").fill_null(1.0)
                    ).alias("shares_pit")
                )
                .drop("_sf_t_date", "_sf_trade", "_sf_base")
            )
        else:
            frame = frame.with_columns(pl.col("shares_raw").alias("shares_pit"))
        frame = frame.drop("known_date", "shares_raw", "shares_base")
    else:
        frame = base.with_columns(
            pl.lit(None, dtype=pl.Float64).alias("shares_pit"),
            pl.lit(None, dtype=pl.Date).alias("shares_filed"),
        )

    frame = frame.with_columns(
        pl.when(pl.col("shares_pit").is_not_null() & (pl.col("shares_pit") > 0))
        .then(pl.col("close") * pl.col("shares_pit"))
        .otherwise(None)
        .alias("market_cap")
    )

    # 2. Compute issuer-level total common equity cap (handles single-class, multi-class listed,
    #    and unlisted super-voting Class B shares consistently).
    listed_by_cik = (
        frame.filter(pl.col("cik").is_not_null() & pl.col("market_cap").is_not_null())
        .group_by("cik", "trade_date")
        .agg(
            pl.col("market_cap").sum().alias("_listed_issuer_cap"),
            pl.col("close").min().alias("_min_listed_close"),
            pl.col("security_id").sort_by(["close", "security_id"]).first().alias("_primary_sid"),
        )
    )
    if not unlisted.is_empty() and not listed_by_cik.is_empty():
        listed_by_cik = listed_by_cik.sort(["cik", "trade_date"]).join_asof(
            unlisted,
            left_on="trade_date",
            right_on="unlisted_known",
            by="cik",
            strategy="backward",
            allow_exact_matches=True,
            check_sortedness=False,
        )
        u_fresh = pl.col("unlisted_filed").is_not_null() & (
            (pl.col("trade_date") - pl.col("unlisted_filed")).dt.total_days() <= SHARES_MAX_AGE
        )
        listed_by_cik = listed_by_cik.with_columns(
            pl.when(u_fresh).then(pl.col("unlisted_raw")).otherwise(None).alias("unlisted_raw"),
            pl.when(u_fresh).then(pl.col("unlisted_base")).otherwise(None).alias("unlisted_base"),
        )
        if not cum_sf.is_empty():
            listed_by_cik = listed_by_cik.sort(["_primary_sid", "trade_date"]).join_asof(
                cum_sf.rename(
                    {"security_id": "_primary_sid", "ex_date": "_usf_t", "cum_sf": "_usf_trade"}
                ),
                left_on="trade_date",
                right_on="_usf_t",
                by="_primary_sid",
                strategy="backward",
                allow_exact_matches=True,
                check_sortedness=False,
            )
            u_has = listed_by_cik.filter(pl.col("unlisted_base").is_not_null())
            u_none = listed_by_cik.filter(pl.col("unlisted_base").is_null()).with_columns(
                pl.lit(1.0, dtype=pl.Float64).alias("_usf_base")
            )
            if not u_has.is_empty():
                u_has = (
                    u_has.sort(["_primary_sid", "unlisted_base"])
                    .join_asof(
                        cum_sf.rename(
                            {
                                "security_id": "_primary_sid",
                                "ex_date": "_usf_b",
                                "cum_sf": "_usf_base",
                            }
                        ),
                        left_on="unlisted_base",
                        right_on="_usf_b",
                        by="_primary_sid",
                        strategy="backward",
                        allow_exact_matches=True,
                        check_sortedness=False,
                    )
                    .drop("_usf_b")
                )
            listed_by_cik = pl.concat([u_has, u_none], how="diagonal_relaxed").with_columns(
                (
                    pl.col("unlisted_raw")
                    * pl.col("_usf_base").fill_null(1.0)
                    / pl.col("_usf_trade").fill_null(1.0)
                ).alias("_unlisted_pit")
            )
        else:
            listed_by_cik = listed_by_cik.with_columns(
                pl.col("unlisted_raw").alias("_unlisted_pit")
            )
        listed_by_cik = listed_by_cik.with_columns(
            (
                pl.col("_listed_issuer_cap")
                + (pl.col("_unlisted_pit") * pl.col("_min_listed_close")).fill_null(0.0)
            ).alias("_issuer_cap")
        ).select("cik", "trade_date", "_issuer_cap")
    else:
        listed_by_cik = listed_by_cik.select(
            "cik", "trade_date", pl.col("_listed_issuer_cap").alias("_issuer_cap")
        )

    frame = (
        frame.join(listed_by_cik, on=["cik", "trade_date"], how="left")
        .with_columns(
            pl.when(pl.col("market_cap").is_not_null())
            .then(pl.coalesce("_issuer_cap", "market_cap"))
            .otherwise(None)
            .alias("issuer_market_cap")
        )
        .drop("_issuer_cap")
    )

    # 3. Join strict PIT fundamentals (net_income_ttm, revenue_ttm, equity_pit).
    if not pit_fund.is_empty():
        with_cik = frame.filter(pl.col("cik").is_not_null())
        no_cik = frame.filter(pl.col("cik").is_null()).with_columns(
            pl.lit(None, dtype=pl.Float64).alias("net_income_ttm"),
            pl.lit(None, dtype=pl.Date).alias("net_income_end"),
            pl.lit(None, dtype=pl.Float64).alias("revenue_ttm"),
            pl.lit(None, dtype=pl.Date).alias("revenue_end"),
            pl.lit(None, dtype=pl.Float64).alias("equity_pit"),
            pl.lit(None, dtype=pl.Date).alias("equity_end"),
            pl.lit(None, dtype=pl.Date).alias("fundamentals_filed"),
        )
        if not with_cik.is_empty():
            with_cik = (
                with_cik.sort(["cik", "trade_date"])
                .join_asof(
                    pit_fund,
                    left_on="trade_date",
                    right_on="fund_known",
                    by="cik",
                    strategy="backward",
                    allow_exact_matches=True,
                    check_sortedness=False,
                )
                .drop("fund_known")
            )
        frame = pl.concat([with_cik, no_cik], how="diagonal_relaxed").with_columns(
            pl.when(
                pl.col("net_income_end").is_not_null()
                & (
                    (pl.col("trade_date") - pl.col("net_income_end")).dt.total_days()
                    <= FUNDAMENTALS_MAX_AGE
                )
            )
            .then(pl.col("net_income_ttm"))
            .otherwise(None)
            .alias("net_income_ttm"),
            pl.when(
                pl.col("revenue_end").is_not_null()
                & (
                    (pl.col("trade_date") - pl.col("revenue_end")).dt.total_days()
                    <= FUNDAMENTALS_MAX_AGE
                )
            )
            .then(pl.col("revenue_ttm"))
            .otherwise(None)
            .alias("revenue_ttm"),
            pl.when(
                pl.col("equity_end").is_not_null()
                & (
                    (pl.col("trade_date") - pl.col("equity_end")).dt.total_days()
                    <= FUNDAMENTALS_MAX_AGE
                )
            )
            .then(pl.col("equity_pit"))
            .otherwise(None)
            .alias("equity_pit"),
        )
        # Clear fundamentals_filed when all three fundamental items expired.
        frame = frame.with_columns(
            pl.when(
                pl.col("net_income_ttm").is_null()
                & pl.col("revenue_ttm").is_null()
                & pl.col("equity_pit").is_null()
            )
            .then(None)
            .otherwise(pl.col("fundamentals_filed"))
            .alias("fundamentals_filed")
        ).drop("net_income_end", "revenue_end", "equity_end")
    else:
        frame = frame.with_columns(
            pl.lit(None, dtype=pl.Float64).alias("net_income_ttm"),
            pl.lit(None, dtype=pl.Float64).alias("revenue_ttm"),
            pl.lit(None, dtype=pl.Float64).alias("equity_pit"),
            pl.lit(None, dtype=pl.Date).alias("fundamentals_filed"),
        )

    # 4. Compute ratios using issuer_market_cap for multi-class consistency.
    cap_ok = pl.col("issuer_market_cap").is_not_null() & (pl.col("issuer_market_cap") > 0)
    frame = frame.with_columns(
        pl.when(cap_ok & pl.col("net_income_ttm").is_not_null() & (pl.col("net_income_ttm") != 0.0))
        .then(pl.col("issuer_market_cap") / pl.col("net_income_ttm"))
        .otherwise(None)
        .alias("pe_ttm"),
        pl.when(cap_ok & pl.col("equity_pit").is_not_null() & (pl.col("equity_pit") != 0.0))
        .then(pl.col("issuer_market_cap") / pl.col("equity_pit"))
        .otherwise(None)
        .alias("pb"),
        pl.when(cap_ok & pl.col("revenue_ttm").is_not_null() & (pl.col("revenue_ttm") > 0.0))
        .then(pl.col("issuer_market_cap") / pl.col("revenue_ttm"))
        .otherwise(None)
        .alias("ps_ttm"),
    )

    # Keep only rows that have at least one valuation observation (shares/cap or fundamentals).
    # Wait: keep all regular CS/ADRC bar rows that carry either market_cap or any fundamental item
    # so missing-only rows don't bloat the table while full valuation history is preserved.
    populated = frame.filter(
        pl.col("market_cap").is_not_null()
        | pl.col("net_income_ttm").is_not_null()
        | pl.col("revenue_ttm").is_not_null()
        | pl.col("equity_pit").is_not_null()
    )
    if populated.is_empty():
        return pl.DataFrame(schema=SCHEMA)
    return populated.select(list(SCHEMA)).sort(["symbol", "trade_date"]).cast(SCHEMA)
