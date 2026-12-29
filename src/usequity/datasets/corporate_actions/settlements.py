"""Issuer-confirmed terminal terms and independent evidence of the receiving class."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

import polars as pl

from usequity.datasets.corporate_actions.alpaca import _merger
from usequity.datasets.corporate_actions.disclosures import RECEIPTS
from usequity.intervals import attach

#: How long after the merger day the acquirer's first trade may come.
ACQUIRER_DAYS = 10

# These are exchanges or cancellations. A pure change of trading line
# belongs in returns only and must never manufacture a merger.
TERMINAL = ("stock_merger", "cash_merger", "worthless")


def supplement(actions: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """Reconcile issuer disclosures once, for both full and rolling refreshes."""
    # Do not bind a payment to the owner of the symbol at payment time.
    # An OTC reorganization may take years after the last exchange trade.
    closed = history.filter(pl.col("end_date").is_not_null())
    by_owner = defaultdict(list)
    for sid, ticker, start, end in closed.select(
        "security_id", "symbol", "start_date", "end_date"
    ).iter_rows():
        by_owner[sid, ticker].append((start or date.min, end))
    applicable = {
        (r.symbol, r.effective): r
        for r in RECEIPTS
        if r.basis in TERMINAL
        and any(start <= r.last_trade <= end for start, end in by_owner[r.security_id, r.symbol])
    }
    if not applicable:
        return actions

    # PRE's final payment includes the $3 pre-closing special dividend.
    pre = date(2016, 3, 18)
    if ("PRE", pre) in applicable and actions.filter(
        pl.col("symbol") == "PRE",
        pl.col("ex_date").is_between(pre - timedelta(days=1), pre),
        pl.col("action_type") == "cash_dividend",
    ).height:
        raise ValueError("Check separately reported PRE closing dividend before combining terms")

    for r in applicable.values():
        if (
            r.distribution
            and actions.filter(
                pl.col("symbol") == r.symbol,
                pl.col("action_type") == "cash_dividend",
                pl.col("cash") == r.distribution,
                pl.col("ex_date").is_between(r.last_trade - timedelta(days=1), r.last_trade),
            ).height
        ):
            raise ValueError(
                f"Check separately reported {r.symbol} closing dividend before combining terms"
            )

        if r.distribution and r.recipient == r.symbol:
            # Paid to the outgoing holders but dated on a day the symbol was already
            # another company's (Randgold's $2.69 on Barrick's first day as GOLD).
            actions = actions.remove(
                pl.col("symbol") == r.symbol,
                pl.col("action_type") == "cash_dividend",
                pl.col("cash") == r.distribution,
                pl.col("ex_date") > r.last_trade,
                pl.col("ex_date") <= r.effective,
            )

    reported = set()
    patches = []
    for row in actions.filter(pl.col("action_type").is_in(TERMINAL)).iter_rows(named=True):
        key = row["symbol"], row["ex_date"]
        r = applicable.get(key)
        if r is None:
            continue
        if (
            row["action_type"] != r.basis
            or row["cash"] != r.cash
            or row["new_shares"] != r.units
            or row["new_symbol"] not in (None, r.recipient, r.reported)
            or (r.cash is not None and row["currency"] not in (None, "USD"))
        ):
            raise ValueError(f"Conflicting settlement terms for {r.symbol} on {r.effective}")
        reported.add(key)
        if r.recipient and row["new_symbol"] != r.recipient:
            patches.append((r.symbol, r.effective, row["seq"], r.recipient))
    if patches:
        actions = (
            actions.join(
                pl.DataFrame(
                    patches,
                    schema={
                        "symbol": pl.String,
                        "ex_date": pl.Date,
                        "seq": actions.schema["seq"],
                        "_recipient": pl.String,
                    },
                    orient="row",
                ),
                on=["symbol", "ex_date", "seq"],
                how="left",
                validate="m:1",
                maintain_order="left",
            )
            .with_columns(
                new_symbol=pl.when(pl.col("action_type") == "stock_merger")
                .then(pl.coalesce("_recipient", "new_symbol"))
                .otherwise(pl.col("new_symbol"))
            )
            .drop("_recipient")
        )
    additions = [
        dict(
            symbol=r.symbol,
            action_type=r.basis,
            seq=0,
            source="sec",
            ex_date=r.effective,
            new_symbol=r.recipient,
            new_shares=r.units,
            cash=r.cash,
            currency="USD" if r.cash else None,
            kind=("stock_and_cash" if r.cash else "stock")
            if r.recipient
            else ("cash" if r.cash else "worthless"),
        )
        for key, r in applicable.items()
        if key not in reported
    ]
    if not additions:
        return actions
    return pl.concat([actions, pl.DataFrame(additions, schema=actions.schema)]).sort(
        "ex_date", "symbol", "action_type", "seq"
    )


def merger_ids(pages) -> pl.DataFrame:
    """Recover the CUSIP the acquirer field refers to, without asserting a ticker."""
    rows = []
    for body in pages:
        doc = json.loads(body).get("corporate_actions") or {}
        for kind in ("stock", "stock_and_cash"):
            for record in doc.get(kind + "_mergers") or []:
                cusip = record.get("acquirer_cusip")
                if not cusip or len(cusip) != 9 or record.get("acquirer_symbol"):
                    continue
                event = _merger(record, kind)
                if event is not None:
                    rows.append({**event, "cusip": cusip})
    return pl.DataFrame(
        rows,
        schema={
            "symbol": pl.String,
            "ex_date": pl.Date,
            "new_shares": pl.Float64,
            "cash": pl.Float64,
            "cusip": pl.String,
        },
    ).unique()


def recipients(
    actions: pl.DataFrame, history: pl.DataFrame, reports: pl.DataFrame, fails: pl.DataFrame
) -> pl.DataFrame:
    """Recover blank Alpaca recipients only with unambiguous dated settlement evidence.

    Require identical acquisition terms, a single CUSIP and regular listing,
    and repeated positive identification shortly after the exchange. This is
    retrospective settlement evidence, not a feature available at the close.
    """
    if reports.is_empty() or fails.is_empty():
        return actions
    keys = ["symbol", "ex_date", "new_shares", "cash"]
    wanted = actions.filter(
        pl.col("source") == "alpaca",
        pl.col("action_type") == "stock_merger",
        pl.col("new_symbol").is_null(),
    )
    ids = reports.filter(pl.len().over(keys) == 1)
    if wanted.is_empty() or ids.is_empty():
        return actions
    regular = history.filter(pl.col("line") == "regular")
    covered = attach(fails.select("cusip", "settlement_date", "symbol"), regular, "settlement_date")
    links = (
        wanted.select(*keys, "seq")
        .join(ids, on=keys, nulls_equal=True)
        .join(covered.rename({"symbol": "_to"}), on="cusip")
        .filter((pl.col("settlement_date") - pl.col("ex_date")).dt.total_days().is_between(0, 90))
        .group_by("symbol", "ex_date", "seq")
        .agg(
            pl.col("_to").first(),
            pl.col("_to").n_unique().alias("_symbols"),
            pl.col("security_id").n_unique().alias("_owners"),
            pl.col("security_id").first().alias("_id"),
            pl.col("settlement_date").n_unique().alias("_days"),
        )
        .filter(
            pl.col("_symbols") == 1,
            pl.col("_owners") == 1,
            pl.col("_days") >= 2,
            pl.col("_id").is_not_null(),
            pl.col("_to") != pl.col("symbol"),
        )
    )
    if links.is_empty():
        return actions
    # Exchanges of continuing classes and CUSIPs without an identified
    # outgoing class are not evidence of a separate terminal payment.
    outgoing = regular.filter(pl.col("status") == "delisted").select(
        "symbol", "end_date", "security_id"
    )
    links = (
        links.join(outgoing, on="symbol")
        .filter(
            (pl.col("end_date") - pl.col("ex_date")).dt.total_days().is_between(-7, 7),
            pl.col("security_id") != pl.col("_id"),
        )
        .drop("end_date", "security_id")
        .unique()
    )
    # A new listing may open on the session after the transaction
    # (Nasdaq ECA2022-103). Skip ambiguous transitions within the window.
    targets = (
        links.rename({"symbol": "_from", "_to": "symbol"})
        .join(regular.select("symbol", "security_id", "start_date", "end_date"), on="symbol")
        .filter(
            pl.col("start_date").is_null()
            | (pl.col("start_date") <= pl.col("ex_date") + pl.duration(days=ACQUIRER_DAYS)),
            pl.col("end_date").is_null() | (pl.col("end_date") >= pl.col("ex_date")),
        )
        .filter(pl.len().over("_from", "ex_date", "seq") == 1)
    )
    targets = targets.filter(pl.col("security_id") == pl.col("_id")).select(
        pl.col("_from").alias("symbol"),
        "ex_date",
        "seq",
        pl.col("symbol").alias("_ticker"),
        pl.lit("stock_merger").alias("action_type"),
    )
    return (
        actions.join(
            targets,
            on=["symbol", "ex_date", "seq", "action_type"],
            how="left",
            maintain_order="left",
            validate="m:1",
        )
        .with_columns(new_symbol=pl.coalesce("new_symbol", "_ticker"))
        .drop("_ticker")
    )
