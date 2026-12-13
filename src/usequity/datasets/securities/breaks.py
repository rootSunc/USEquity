"""Two stocks under one ticker: where the old one ends and a new one starts.

After a bankruptcy the vendor keeps the old ticker trading, and the new stock
issued on emergence takes it over; after a reverse merger or an IPO the new
company takes over a ticker someone else used. The reference list knows only
the new stock, so the build joins both into one security. The join shows as
one day whose close is more than ten times the day before's (measured
2026-12-09: GPOR ×527, CBL ×335, KEG ×163).

A jump of a common stock's close is a break when no split explains it (a
split or reverse split of that ticker within ten days, whose ratio is within
a factor of four of the jump) and the issuer says why:

* ``bankruptcy``: its CIK filed an 8-K item 1.03 in the two years before; or
* ``registration``: its CIK registered a class of securities (Form 8-A12B or
  8-A12G) within 30 days of it and had filed no periodic report (10-K, 10-Q,
  20-F, 40-F) before: a new registrant took the ticker over (SNOW and AI at
  their IPOs; ACI is missed, Albertsons reported before its IPO). A
  registrant that reported before is moving up from the OTC market, often
  with a reverse split the sources missed (DCTH, NLST): not a break.

At a break the security is cut: the new stock keeps the security from the
day of the jump, and the old one becomes a security of its own with the
tickers it held before. Other jumps are left as they are and counted.
"""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl

#: A close this many times the previous one is a candidate.
JUMP = 10.0
#: A split within this many days, with a ratio this close to the jump, explains it.
SPLIT_DAYS = 10
SPLIT_FACTOR = 4.0
BANKRUPTCY_DAYS = 730
REGISTRATION_DAYS = 30
BREAK_PREFIX = "BREAK"
#: Periodic reports: a registrant that filed one before a registration is not new.
REPORTS = ("10-K", "10-Q", "20-F", "40-F")
_ONE = timedelta(days=1)
_NEAR = date(1900, 1, 1)


def jumps(bars: pl.DataFrame, actions: pl.DataFrame) -> pl.DataFrame:
    """``symbol``, ``trade_date``, ``jump`` of closes over :data:`JUMP` times the ticker's previous
    one, with ``explained`` when a split or reverse split of the ticker accounts for it."""
    found = (
        bars.select("symbol", "trade_date", "close")
        .drop_nulls()
        .sort("symbol", "trade_date")
        .with_columns(jump=pl.col("close") / pl.col("close").shift(1).over("symbol"))
        .filter(pl.col("jump") > JUMP)
        .select("symbol", "trade_date", "jump")
    )
    if found.is_empty() or actions.is_empty():
        return found.with_columns(explained=pl.lit(False))
    splits = actions.filter(pl.col("action_type").is_in(["split", "reverse_split"])).select(
        "symbol", "ex_date", ratio=pl.col("split_from") / pl.col("split_to")
    )
    near = (
        found.join(splits, on="symbol")
        .filter(
            ((pl.col("ex_date") - pl.col("trade_date")).dt.total_days().abs() <= SPLIT_DAYS)
            & (pl.col("jump") / pl.col("ratio") <= SPLIT_FACTOR)
            & (pl.col("ratio") / pl.col("jump") <= SPLIT_FACTOR)
        )
        .select("symbol", "trade_date")
        .unique()
        .with_columns(explained=pl.lit(True))
    )
    return found.join(near, on=["symbol", "trade_date"], how="left").with_columns(
        pl.col("explained").fill_null(False)
    )


def find(
    attributes: pl.DataFrame,
    securities: pl.DataFrame,
    candidates: pl.DataFrame,
    filings: pl.DataFrame,
) -> pl.DataFrame:
    """The breaks: ``security_id``, ``symbol``, ``trade_date``, ``jump``, ``reason``.

    *candidates* is :func:`jumps`; *filings* has ``cik``, ``form``, ``filed``,
    ``items``: the 8-K item 1.03s, the 8-A12s and the 10-K and 10-Qs. Only
    common stocks (type CS) break.
    """
    empty = pl.DataFrame(
        schema={
            "security_id": pl.String,
            "symbol": pl.String,
            "trade_date": pl.Date,
            "jump": pl.Float64,
            "reason": pl.String,
        }
    )
    open_ = candidates.filter(~pl.col("explained"))
    if open_.is_empty():
        return empty
    regular = attributes.filter(pl.col("line") == "regular")
    held = (
        open_.join(regular.select("symbol", "start_date", "end_date", "security_id"), on="symbol")
        .filter(
            (pl.col("start_date").is_null() | (pl.col("start_date") < pl.col("trade_date")))
            & (pl.col("end_date").is_null() | (pl.col("end_date") >= pl.col("trade_date")))
        )
        .join(
            securities.filter(pl.col("asset_type") == "CS").select("security_id", "cik"),
            on="security_id",
        )
        .filter(pl.col("cik").is_not_null())
    )
    if held.is_empty():
        return empty
    bankrupt = filings.filter(
        (pl.col("form") == "8-K") & pl.col("items").str.contains("1.03")
    ).select("cik", petition="filed")
    registered = filings.filter(pl.col("form").str.starts_with("8-A12")).select(
        "cik", registered="filed"
    )
    by_petition = (
        held.join(bankrupt, on="cik")
        .filter(
            (pl.col("petition") < pl.col("trade_date"))
            & ((pl.col("trade_date") - pl.col("petition")).dt.total_days() <= BANKRUPTCY_DAYS)
        )
        .select("security_id", "symbol", "trade_date", "jump", reason=pl.lit("bankruptcy"))
    )
    reported = (
        filings.filter(pl.col("form").is_in(list(REPORTS)))
        .group_by("cik")
        .agg(first_report=pl.col("filed").min())
    )
    by_registration = (
        held.join(registered, on="cik")
        .join(reported, on="cik", how="left")
        .filter(
            (
                (pl.col("registered") - pl.col("trade_date")).dt.total_days().abs()
                <= REGISTRATION_DAYS
            )
            & (
                pl.col("first_report").is_null()
                | (
                    pl.col("first_report")
                    >= pl.col("trade_date") - timedelta(days=REGISTRATION_DAYS)
                )
            )
        )
        .select("security_id", "symbol", "trade_date", "jump", reason=pl.lit("registration"))
    )
    found = pl.concat([by_petition, by_registration]).unique(
        ["security_id", "trade_date"], keep="first", maintain_order=True
    )
    # One break per security: the latest, so the security is the stock that trades now.
    return (
        found.sort("security_id", "trade_date")
        .group_by("security_id", maintain_order=True)
        .last()
        .select(empty.columns)
    )


def cut(
    attributes: pl.DataFrame, securities: pl.DataFrame, breaks: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """*attributes* and *securities* with each break's old stock a security of its own.

    The interval holding the jump ends the day before it and the rest of it
    starts on it; that interval's part before the jump and every regular
    interval of the security that ended before the jump move to a new
    security, with a provisional identifier :func:`~.ids.assign` replaces. A
    bankrupt issuer keeps its CIK on the old stock; after a registration the
    old stock's issuer is not known.
    """
    if breaks.is_empty():
        return attributes, securities
    described = {row["security_id"]: row for row in securities.iter_rows(named=True)}
    at = {row["security_id"]: row for row in breaks.iter_rows(named=True)}
    rows: list[dict] = []
    added: list[dict] = []
    for row in attributes.iter_rows(named=True):
        found = at.get(row["security_id"])
        if found is None or row["line"] != "regular":
            rows.append(row)
            continue
        day, old_id = (
            found["trade_date"],
            f"{BREAK_PREFIX}{row['security_id']}.{found['trade_date']}",
        )
        start, end = row["start_date"] or _NEAR, row["end_date"]
        if end is not None and end < day:
            rows.append({**row, "security_id": old_id})
        elif start < day and row["symbol"] == found["symbol"]:
            rows.append(
                {**row, "security_id": old_id, "end_date": day - _ONE, "status": "delisted"}
            )
            rows.append({**row, "start_date": day, "start_basis": "stated"})
        else:
            rows.append(row)
    for security_id, found in at.items():
        base = described[security_id]
        old_id = f"{BREAK_PREFIX}{security_id}.{found['trade_date']}"
        added.append(
            {
                **base,
                "security_id": old_id,
                "symbol": found["symbol"],
                "name": None,
                "figi": None,
                "share_class_figi": None,
                "figi_source": None,
                "cik": base["cik"] if found["reason"] == "bankruptcy" else None,
                "active": False,
                "delist_date": found["trade_date"] - _ONE,
            }
        )
    frame = pl.DataFrame(rows, schema=attributes.schema)
    # The old stock's last interval before the break is how it left: delisted.
    old = frame.filter(pl.col("security_id").str.starts_with(BREAK_PREFIX))
    last = old.sort("end_date").group_by("security_id").last().select("symbol", "start_date")
    frame = frame.with_columns(
        pl.when(
            pl.col("security_id").str.starts_with(BREAK_PREFIX)
            & pl.struct("symbol", "start_date").is_in(last.to_struct().implode())
        )
        .then(pl.lit("delisted"))
        .otherwise(pl.col("status"))
        .alias("status")
    )
    return frame, pl.concat(
        [securities, pl.DataFrame(added, schema=securities.schema)], how="vertical_relaxed"
    )
