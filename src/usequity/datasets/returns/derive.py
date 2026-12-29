"""Daily returns from the bars and the adjustment factors, and delisting returns.

A return runs from the security's previous bar to this one: the previous
bar under any of its tickers (a rename does not restart it), and when two of
its tickers traded that day, the one under this bar's ticker. A ticker no
interval covers is its own security. A security starts with the first bar it
traded in: a ticker's new holder can begin with the old one's frozen close,
which is no price of its own (Atrium took RNA on a day without a trade, at
Avidity's $72.80). Every factor row is due on the
security's first bar on or after its ex-date, and the rows due on one bar
are multiplied. With ``pf``, ``sf`` and ``df`` their price, share and
dividend factors and ``P`` the closes:

    ret  = P / (P_prev * pf) - df
    retx = P / (P_prev * sf) - 1

A dividend's factor is ``(B - D) / B`` with ``B`` the previous close in
post-split shares, so ``ret`` is CRSP's ``(P + D) / P_prev - 1`` with ``P``
and ``D`` in post-split shares; a spin-off's share of the value is in ``pf``,
so it counts in ``ret`` and not ``retx``. A dividend the factors left out
(no previous close, or more than it) is left out here too.

The delisting return sits on a delisted security's last bar, so a security
has at most one. Its value, first that applies:

1. a cash or stock merger of the last ticker from three days before
   the last bar to ``MERGER_DAYS`` after the delisting: the cash, plus the
   shares at the acquirer's first traded close on or after the merger day (within
   ``ACQUIRER_DAYS``). Where the holders also got a right that never traded
   (``UNQUOTED``: a contingent value right, an escrow claim), the cash is a
   floor: the last close, which prices what comes on top, stands in where it is
   higher. Where they chose between cash and shares, the value is the option
   the last close prices, or that close if it is near none (:func:`_elections`).
   Both are flagged estimated. Terms only the source gives that are more than
   ``DOUBT`` from the last close go to 6: they are a part of what was paid, or not
   for this class. Another security under the acquirer's ticker
   leaves it missing; an acquirer with no trade here (listed abroad) leaves it to 6;
2. a worthless removal in that window or a verified later cancellation: nothing;
3. a documented continuation into a specific line at its first traded close;
4. a reviewed OTC distribution or confirmed zero recovery on that holding;
5. an issuer estimate of redemption proceeds from a full SPAC wind-down;
6. a merger with no terms or no price for the shares, a SPAC liquidation,
   or an exchange-traded fund or note (``FUNDS``) closing: the last close,
   flagged estimated. Where the terms are known, the value is within 3% of
   the last close in 94% of cash mergers and 74% of stock ones (91% within
   10%, median +0.1%; 2026-12-28); a SPAC returns its trust and a fund its
   net asset value, both near the last close;
7. anything else: missing, flagged.

The ``continues`` reason's successor is not a value: it is another security
of the same CIK and type, which for a fund trust is a different fund (PASS
to EDZ) and for a stock may be a class at another ratio. Valued 1:1, only
307 of 1,087 came within 10% on the clone (2026-12-09).
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta

import polars as pl

from usequity.datasets.adj_factors.spec import MISSING_SPIN_OFF_PRICE
from usequity.datasets.corporate_actions.disclosures import DEFERRED_CASH, RECEIPTS
from usequity.datasets.corporate_actions.settlements import ACQUIRER_DAYS, TERMINAL
from usequity.datasets.returns.spec import (
    DELISTING_RETURN_ESTIMATED,
    DELISTING_RETURN_MISSING,
    SPLIT_INFERRED,
    STALE_PREV,
    SUSPECTED_BAD_PRINT,
    SUSPECTED_REVERSE_MERGER,
    SUSPECTED_UNRECORDED_SPLIT,
)
from usequity.intervals import attach

SCHEMA = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "prev_date": pl.Date,
    "ret": pl.Float64,
    "retx": pl.Float64,
    "delisting_return": pl.Float64,
    "delisting_basis": pl.String,
    "flags": pl.List(pl.String),
}
#: The placeholder a vendor names instead of a ticker for a right that is not traded:
#: the issuer's six-character CUSIP cut to three, ``CVR`` or ``ESC``, and a number.
UNQUOTED = re.compile(r"[0-9A-Z]{3}(CVR|ESC)\d{3}")
#: How long after the delisting an Alpaca merger may take effect.
MERGER_DAYS = timedelta(days=30)
#: How long before the last bar it may (Alpaca dates some on the last trading day).
MERGER_BEFORE = timedelta(days=3)
#: Exchange-traded funds and notes, which close at about their last price.
FUNDS = ("ETF", "ETN", "ETS", "ETV")
ESTIMATED_REASONS = ("merger", "spac_liquidation")
#: How near the last close, as a share of it, one of several merger terms must be to be
#: the one it prices. Terms without a choice are this near in 9 of 10 mergers.
NEAR = 0.1
#: How far from the last close, as a share of it, terms no filing confirms may be. A merger's
#: cash is known before the last trade: of 1,660, none is between 18% and 37% from it (2026-12-29).
DOUBT = 0.25
#: Two rows of one ratio or payment may be rounded differently.
ROUNDING = 1.0001
#: Bars without a trade before a bar after which its previous close is too old (measured
#: 2026-12-09: before a jump over 10x there are either 0-4 such bars or 20 and more).
STALE_BARS = 20
# With no bars at all, a month without a post-consolidation price also
# breaks the daily chain. Keep the action and the previous date for audit.
SPLIT_GAP = timedelta(days=30)
#: A bar's close this many times the previous one (either way), split-adjusted, is a jump.
JUMP = 10.0
#: A jump the next bar takes back to within this share of it, in logs, is a bad print.
BOUNCE = 0.25
#: How near a jump a change of the security's name or ticker marks a reverse merger.
RENAMED_DAYS = 5
#: The adj_factors flags a bar a factor is due on carries.
CARRIED = (SPLIT_INFERRED, SUSPECTED_UNRECORDED_SPLIT, MISSING_SPIN_OFF_PRICE)
_NO_FLAGS = pl.lit([], dtype=pl.List(pl.String))
#: Whose return chain a bar is on: its security, else its own ticker.
OWNER: pl.Expr = pl.coalesce(pl.col("security_id"), pl.lit("ticker:") + pl.col("symbol"))


def _owned(frame: pl.DataFrame, history: pl.DataFrame, time: str) -> pl.DataFrame:
    return attach(frame, history, time).with_columns(OWNER.alias("_entity"))


def chain(bars: pl.DataFrame, factors: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """``trade_date``, ``symbol``, ``security_id``, ``close``, ``prev_date``, ``ret``, ``retx``.

    *bars* has ``symbol``, ``trade_date``, ``close`` and may have ``volume``; *factors* is
    ``adj_factors``. ``_flags`` lists what empties or marks a return: ``stale_prev`` where
    :data:`STALE_BARS` or more bars without a trade come right before the bar
    or a reverse split has waited longer than :data:`SPLIT_GAP` for a bar, a bad print
    (:data:`JUMP`, :data:`BOUNCE`) on it and the bar after, and the flags of
    :data:`CARRIED` of the factors due on it.
    """
    known = "volume" in bars.columns
    volume = pl.col("volume").fill_null(0) > 0 if known else pl.lit(True)
    carried = (pl.col("volume") == 0).fill_null(False) if known else pl.lit(False)
    owned = _owned(
        bars.select(
            "symbol", "trade_date", "close", volume.alias("_traded"), carried.alias("_carry")
        ),
        history,
        "trade_date",
    )
    traded = pl.col("_traded")
    run = traded.cast(pl.Int32).cum_sum().over("_entity")
    idle = (~traded).cast(pl.Int32).cum_sum().over("_entity", run)
    days = (
        owned.group_by("_entity", "trade_date")
        .agg(traded.any(), pl.col("_carry").all())
        .sort("_entity", "trade_date")
        .with_columns(pl.col("trade_date").shift(1).over("_entity").alias("prev_date"))
        .with_columns(
            run.alias("_run"),
            (~pl.col("_carry")).cast(pl.Int32).cum_sum().over("_entity").alias("_begun"),
        )
        .with_columns(idle.alias("_idle"))
        .with_columns(
            (pl.col("_idle").shift(1).over("_entity").fill_null(0) >= STALE_BARS).alias("_stale"),
            pl.when(pl.col("_begun").shift(1).over("_entity") > 0)
            .then(pl.col("prev_date"))
            .alias("prev_date"),
        )
        .drop("_traded", "_carry", "_run", "_begun", "_idle")
    )
    earlier = owned.select(
        "_entity",
        pl.col("trade_date").alias("prev_date"),
        pl.col("symbol").alias("_prev_symbol"),
        pl.col("close").alias("_prev_close"),
    )
    rows = (
        owned.with_row_index("_row")
        .join(days, on=["_entity", "trade_date"], how="left")
        .join(earlier, on=["_entity", "prev_date"], how="left")
        .sort("_row", pl.col("_prev_symbol") != pl.col("symbol"), "_prev_symbol", nulls_last=True)
        .unique("_row", keep="first", maintain_order=True)
    )
    due = _due(factors, days.select("_entity", "trade_date"), history)
    rows = rows.join(due, on=["_entity", "trade_date"], how="left").with_columns(
        pl.col("_pf").fill_null(1.0),
        pl.col("_sf").fill_null(1.0),
        pl.col("_df").fill_null(1.0),
        pl.col("_carried").fill_null(_NO_FLAGS),
    )
    prev = pl.col("_prev_close")
    priced = prev.is_not_null() & (prev > 0)
    gap = pl.col("trade_date") - pl.col("prev_date")
    # No intervening rows at all can be an even longer break than a run
    # of frozen closes. Never bridge a half-year hole, or a gap over a
    # month with a tenfold discontinuity, even if a ticker is unchanged.
    interrupted = (
        pl.col("_split_gap").fill_null(False)
        | (gap >= timedelta(days=180))
        | ((gap > SPLIT_GAP) & _jump(pl.col("close") / (prev * pl.col("_sf"))))
    ).fill_null(False)
    rows = rows.with_columns(
        pl.when(priced & ~interrupted).then(pl.col("close") / (prev * pl.col("_sf"))).alias("_x"),
        (priced & (pl.col("_stale") | interrupted)).alias("_stale"),
        pl.col("_carried").list.contains(SPLIT_INFERRED).alias("_inferred"),
    )
    rows = _bad_prints(rows)
    flags = pl.concat_list(
        pl.when(pl.col("_stale")).then(pl.lit([STALE_PREV])).otherwise(_NO_FLAGS),
        pl.when(pl.col("_bad")).then(pl.lit([SUSPECTED_BAD_PRINT])).otherwise(_NO_FLAGS),
        pl.col("_carried"),
    )
    fresh = priced & ~pl.col("_stale") & ~pl.col("_bad") & ~pl.col("_inferred")
    return rows.select(
        "trade_date",
        "symbol",
        "security_id",
        "close",
        "_traded",
        "_entity",
        "_x",
        pl.when(priced).then(pl.col("prev_date")).alias("prev_date"),
        pl.when(fresh).then(pl.col("close") / (prev * pl.col("_pf")) - pl.col("_df")).alias("ret"),
        pl.when(fresh).then(pl.col("_x") - 1).alias("retx"),
        flags.alias("_flags"),
    )


def _jump(x: pl.Expr) -> pl.Expr:
    return x.log().abs() >= pl.lit(JUMP).log()


def _bad_prints(rows: pl.DataFrame) -> pl.DataFrame:
    """*rows* with ``_bad`` on each bar of a bad print: a jump and the bar after that undoes it.

    ``_x`` is a bar's close over the previous one, split-adjusted. A bar whose
    ``_x`` is a jump (:data:`JUMP`) and whose next bar brings the close back to
    within :data:`BOUNCE` of the jump, in logs, is one; a bar a split is
    inferred on is not. Measured 2026-12-19: of the 602 tenfold returns, 43
    are bad prints, 36 of them on warrants (mostly sub-penny SPAC warrants in
    late 2022).
    """
    order = rows.with_row_index("_order").sort("_entity", "trade_date", "_order")
    x = pl.col("_x")
    after = x.shift(-1).over("_entity")
    start = (
        _jump(x) & ~pl.col("_inferred") & ((x * after).log().abs() < BOUNCE * x.log().abs())
    ).fill_null(False)
    return (
        order.with_columns(start.alias("_bad"))
        .with_columns((pl.col("_bad") | pl.col("_bad").shift(1).over("_entity")).fill_null(False))
        .sort("_order")
        .drop("_order")
    )


def _due(factors: pl.DataFrame, days: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """``_entity``, ``trade_date`` and the products of the factor rows due on that bar."""
    schema = {
        "_entity": pl.String,
        "trade_date": pl.Date,
        "_pf": pl.Float64,
        "_sf": pl.Float64,
        "_df": pl.Float64,
        "_split_gap": pl.Boolean,
        "_carried": pl.List(pl.String),
    }
    if factors.is_empty():
        return pl.DataFrame(schema=schema)
    owned = _owned(factors, history, "ex_date").sort("_entity", "ex_date")
    return (
        owned.join_asof(
            days.sort("_entity", "trade_date").with_columns(pl.col("trade_date").alias("_bar")),
            left_on="ex_date",
            right_on="_bar",
            by="_entity",
            strategy="forward",
            check_sortedness=False,
        )
        .filter(pl.col("trade_date").is_not_null())
        .group_by("_entity", "trade_date")
        .agg(
            pl.col("price_factor").product().alias("_pf"),
            pl.col("share_factor").product().alias("_sf"),
            pl.col("dividend_factor").product().alias("_df"),
            ((pl.col("share_factor") > 1) & (pl.col("trade_date") - pl.col("ex_date") > SPLIT_GAP))
            .any()
            .alias("_split_gap"),
            pl.col("flags")
            .list.explode(keep_nulls=False, empty_as_null=False)
            .unique()
            .sort()
            .alias("_carried"),
        )
        .with_columns(pl.col("_carried").list.filter(pl.element().is_in(CARRIED)))
        .select(list(schema))
        .cast(schema)  # type: ignore[arg-type]
    )


def delisting_returns(
    rows: pl.DataFrame,
    events: pl.DataFrame,
    actions: pl.DataFrame,
    types: pl.DataFrame,
    *,
    otc: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """``trade_date``, ``symbol``, ``delisting_return``, ``delisting_basis``, ``flags`` of last bars.

    *rows* is :func:`chain`'s output, *events* ``security_events``, *actions*
    ``corporate_actions`` and *types* ``security_id`` and ``asset_type`` from
    ``securities``.
    """
    schema = {
        "trade_date": pl.Date,
        "symbol": pl.String,
        "delisting_return": pl.Float64,
        "delisting_basis": pl.String,
        "flags": pl.List(pl.String),
    }
    gone = events.filter(pl.col("event_type") == "delisting", pl.col("last_trade").is_not_null())
    last = (
        rows.filter(pl.col("security_id").is_not_null())
        .join(
            gone.select(
                "security_id",
                pl.col("last_trade").alias("trade_date"),
                pl.col("event_date").alias("_delisted"),
                pl.col("symbol").alias("_last_symbol"),
                "reason",
                "cik",
            ),
            on=["security_id", "trade_date"],
        )
        .sort("security_id", pl.col("symbol") != pl.col("_last_symbol"), "symbol")
        .unique("security_id", keep="first")
        .filter(pl.col("close") > 0)
    )
    if last.is_empty():
        return pl.DataFrame(schema=schema)
    terms = _terms(last, actions, rows, otc)
    found = last.join(terms, on="security_id", how="left").join(
        types.select("security_id", "asset_type").unique("security_id"),
        on="security_id",
        how="left",
    )
    estimated = (
        pl.col("_unpriced")
        | pl.col("reason").is_in(ESTIMATED_REASONS)
        | pl.col("asset_type").is_in(FUNDS)
    ).fill_null(False)
    # The cash alone is at least what holders got; the market priced the rest.
    more = pl.col("_partial") & (pl.col("_basis") == "cash_merger")
    more &= (pl.col("close") > pl.col("_value")) & ~pl.col("_elected")
    estimated |= more.fill_null(False)
    known = pl.col("_basis").is_not_null() & ~pl.col("_unpriced") & ~more
    basis = pl.when(known).then(pl.col("_basis")).when(estimated).then(pl.lit("last_close"))
    value = pl.when(known).then(pl.col("_value")).when(estimated).then(pl.col("close"))
    result = found.with_columns(basis.alias("delisting_basis"), value.alias("_v")).with_columns(
        (pl.col("_v") / pl.col("close") - 1).alias("delisting_return")
    )
    flags = (
        pl.when(pl.col("delisting_return").is_null())
        .then(pl.lit([DELISTING_RETURN_MISSING]))
        .when(
            pl.col("delisting_basis").is_in(
                ["last_close", "redemption_estimate", "otc_property_estimate"]
            )
            | pl.col("_partial")
            | pl.col("_elected")
        )
        .then(pl.lit([DELISTING_RETURN_ESTIMATED]))
        .otherwise(pl.lit([], dtype=pl.List(pl.String)))
    )
    return (
        result.with_columns(flags.alias("flags")).select(list(schema)).cast(schema)  # type: ignore[arg-type]
    )


def _terms(
    last: pl.DataFrame, actions: pl.DataFrame, rows: pl.DataFrame, otc: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Match the outgoing class before looking up any consideration."""
    schema = {
        "security_id": pl.String,
        "_basis": pl.String,
        "_value": pl.Float64,
        "_partial": pl.Boolean,
        "_elected": pl.Boolean,
        "_unpriced": pl.Boolean,
    }
    by_symbol = defaultdict(list)
    for row in actions.filter(pl.col("action_type").is_in(TERMINAL)).iter_rows(named=True):
        by_symbol[row["symbol"]].append(row)
    # The source reports some separations twice, as a merger into one part and as
    # its spin-off (LAC into LAAC): the terms leave the other part out.
    separated = set(
        actions.filter(pl.col("action_type") == "spin_off")
        .select("symbol", "ex_date", "new_symbol")
        .iter_rows()
    )

    # A filing names a single outgoing class. Neither its delayed cancellation
    # nor a change of ticker is transferable to the next holder of the symbol.
    disclosed = {(r.symbol, r.effective): r for r in RECEIPTS if r.basis in TERMINAL}
    other = {
        (r.security_id, r.last_trade, r.symbol): r for r in RECEIPTS if r.basis not in TERMINAL
    }
    deferred = {(r.security_id, r.last_trade, r.symbol): r for r in DEFERRED_CASH}
    # Match the final exchange bar, never the ticker owner on the later OTC
    # payment date. A zero-volume carry can run past the OTC opening.
    reviewed = {}
    # Whose value leaves something out or is an average: flagged estimated.
    partial = []
    # Whose holders chose between several considerations.
    elected = []
    # Whose terms only the source gives, without a filing.
    unconfirmed = []
    if otc is not None and not otc.is_empty():
        matched = last.select("security_id", "symbol", "trade_date", "_traded").join(
            otc.rename({"last_trade": "trade_date"}),
            on=["security_id", "symbol", "trade_date"],
            how="inner",
            validate="1:1",
        )
        overlaps = matched.filter(pl.col("first_otc") <= pl.col("trade_date"))
        if overlaps.height:
            interval = overlaps.select(
                "security_id", "first_otc", pl.col("trade_date").alias("_end")
            )
            traded = (
                rows.filter(pl.col("_traded"))
                .join(interval, on="security_id", how="inner")
                .filter(pl.col("trade_date").is_between(pl.col("first_otc"), pl.col("_end")))
            )
            if traded.height:
                raise ValueError(
                    f"OTC move overlaps a traded exchange bar for {traded['symbol'][0]}"
                )
        for item in matched.iter_rows(named=True):
            reviewed[item["security_id"]] = item
            # A stock bridge values both ratios before holder-level rounding.
            if any(part.startswith("Pro rata estimate ") for part in item["evidence"].split(" | ")):
                partial.append(item["security_id"])
    selected = []
    for sid, ticker, final, day, removed in last.select(
        "security_id", "symbol", "_last_symbol", "trade_date", "_delisted"
    ).iter_rows():
        choices = []
        rights = False
        for symbol in dict.fromkeys((ticker, final)):
            for event in by_symbol[symbol]:
                ex = event["ex_date"]
                kind = event["action_type"]
                if _unquoted(event) and not event["cash"]:
                    # The right alone says nothing of what else was paid.
                    rights |= day - MERGER_BEFORE <= ex <= removed + MERGER_DAYS
                    continue
                receipt = disclosed.get((symbol, ex))
                if receipt and (receipt.security_id != sid or receipt.last_trade != day):
                    continue
                confirmed = receipt and kind == receipt.basis and event.get("source") == "sec"
                if ex < day - MERGER_BEFORE or (ex > removed + MERGER_DAYS and not confirmed):
                    continue
                if receipt and (
                    kind != receipt.basis
                    or event["cash"] != receipt.cash
                    or event["new_shares"] != receipt.units
                    or event["new_symbol"] not in (None, receipt.recipient)
                ):
                    raise ValueError(f"Conflicting settlement terms for {symbol} on {ex}")
                rank = (kind == "worthless", ex, kind, event["seq"])
                choices.append((rank, event, receipt))
        settled = deferred.get((sid, day, ticker))
        if settled:
            if sid in reviewed or (sid, day, ticker) in other or any(c[2] for c in choices):
                raise ValueError(f"Conflicting distribution evidence for {ticker}")
            amount = settled.proceeds([event for _, event, _ in choices])
            end = settled.payments[-1][0]
            selected.append((sid, "cash_distribution", end, end, None, None, None, amount))
        elif sid in reviewed:
            if choices or (sid, day, ticker) in other:
                raise ValueError(f"Conflicting exchange and OTC settlement terms for {ticker}")
            item = reviewed[sid]
            selected.append(
                (
                    sid,
                    "otc_" + item["outcome"],
                    item["notice_date"],
                    item["notice_date"],
                    item["new_symbol"],
                    item["recipient_id"],
                    item["new_shares"],
                    item["proceeds"],
                )
            )
        elif choices:
            choices.sort(key=lambda c: c[0])
            _, first, receipt = choices[0]
            settled_by_filing = any(r for _, _, r in choices)
            options = [first] if settled_by_filing else _options([e for _, e, _ in choices])
            if len(options) > 1:
                elected.append(sid)
            elif not settled_by_filing:
                unconfirmed.append(sid)
            for event in options:
                basis = "cash_merger" if _unquoted(event) else event["action_type"]
                if rights or _unquoted(event) or (receipt and receipt.estimated):
                    partial.append(sid)
                quoted = (receipt.quote_from if receipt else None) or event["ex_date"]
                recipient = receipt.recipient if receipt else event["new_symbol"]
                if not receipt and (event["symbol"], event["ex_date"], recipient) in separated:
                    recipient = None
                elif recipient in (ticker, final):
                    # The successor took the ticker over: its first bar follows this last one.
                    quoted = max(quoted, day + timedelta(days=1))
                selected.append(
                    (
                        sid,
                        basis,
                        event["ex_date"],
                        quoted,
                        recipient,
                        receipt.recipient_id if receipt else None,
                        event["new_shares"],
                        (event["cash"] or 0) + receipt.distribution
                        if receipt and receipt.distribution
                        else event["cash"],
                    )
                )
        elif r := other.get((sid, day, ticker)):
            if r.estimated:
                partial.append(sid)
            selected.append(
                (
                    sid,
                    r.basis,
                    r.effective,
                    r.quote_from or r.effective,
                    r.recipient,
                    r.recipient_id,
                    r.units,
                    r.cash,
                )
            )
    if not selected:
        return pl.DataFrame(schema=schema)
    matched = pl.DataFrame(
        selected,
        schema={
            "security_id": pl.String,
            "action_type": pl.String,
            "ex_date": pl.Date,
            "_from": pl.Date,
            "new_symbol": pl.String,
            "_target": pl.String,
            "new_shares": pl.Float64,
            "cash": pl.Float64,
        },
        orient="row",
    )
    # Price the units actually delivered. A consolidation at closing can
    # make the last pre-consolidation print unusable (TYME/SYRS).
    closes = (
        rows.filter(pl.col("_traded"), pl.col("close") > 0)
        .select(
            pl.col("symbol").alias("new_symbol"),
            pl.col("trade_date").alias("_on"),
            pl.col("security_id").alias("_owner"),
            "close",
        )
        .sort("new_symbol", "_on")
    )
    priced = matched.sort("new_symbol", "_from").join_asof(
        closes,
        left_on="_from",
        right_on="_on",
        by="new_symbol",
        strategy="forward",
        tolerance=f"{ACQUIRER_DAYS}d",
        check_sortedness=False,
    )
    priced = _doubt(priced, closes, last)
    # Do not silently skip a conflicting owner or wait indefinitely for a quote.
    # Some new listings first appear in the directory weeks after trading
    # begins. A dated issuer notice can identify that specific opening print
    # only. An explicit different owner must always veto the match.
    opening = (
        pl.col("_owner").is_null()
        & (pl.col("_from") > pl.col("ex_date"))
        & (pl.col("_on") == pl.col("_from"))
    )
    received = (pl.col("_target").is_null() | (pl.col("_target") == pl.col("_owner")) | opening) & (
        pl.col("_on") <= pl.col("ex_date") + timedelta(days=ACQUIRER_DAYS)
    )
    value = (
        pl.when(
            pl.col("action_type").is_in(
                [
                    "cash_merger",
                    "redemption_estimate",
                    "cash_distribution",
                    "otc_cash_merger",
                    "otc_liquidation",
                    "otc_no_recovery",
                    "otc_property_estimate",
                ]
            )
        )
        .then(pl.col("cash"))
        .when(pl.col("action_type") == "worthless")
        .then(0.0)
        .when(received)
        .then(pl.col("new_shares") * pl.col("close") + pl.col("cash").fill_null(0.0))
    )
    valued = priced.select(
        "security_id",
        pl.col("action_type").alias("_basis"),
        value.alias("_value"),
        pl.col("security_id").is_in(partial).alias("_partial"),
        pl.col("security_id").is_in(elected).alias("_elected"),
        (
            (pl.col("_doubt") & pl.col("security_id").is_in(unconfirmed))
            # Nothing traded under the acquirer's ticker: listed abroad, or not at all.
            # A disclosed receiving class has a quote; without it the terms are in doubt.
            | (
                pl.col("action_type").eq("stock_merger")
                & pl.col("_on").is_null()
                & pl.col("_target").is_null()
            )
        ).alias("_unpriced"),
    )
    chosen = pl.col("_elected")
    return pl.concat(
        [valued.filter(~chosen), _elections(valued.filter(chosen), last)], how="vertical"
    ).cast(schema)  # type: ignore[arg-type]


def _doubt(priced: pl.DataFrame, closes: pl.DataFrame, last: pl.DataFrame) -> pl.DataFrame:
    """*priced* with ``_doubt``: the terms are more than :data:`DOUBT` from a traded last close.

    Cash is known before the last trade, so a close far from it prices something else:
    a dividend at closing (MDP, HCAP), or a warrant the source gives the price of its
    redemption or the share's. Shares are doubted only where the acquirer's close
    of the same day is that far off too, on the same side: what it did after is a return.
    """
    ended = last.filter("_traded").select(
        "security_id", pl.col("trade_date").alias("_on"), pl.col("close").alias("_last")
    )
    then = closes.select("new_symbol", "_on", "_owner", pl.col("close").alias("_then"))
    asked = priced.select(
        "security_id", "action_type", "new_symbol", "_owner", "new_shares", "cash"
    )
    asked = (
        asked.with_columns(pl.Series("_close", priced["close"]))
        .join(ended, on="security_id")
        .join(then, on=["new_symbol", "_on", "_owner"], how="left", nulls_equal=True)
    )
    cash = pl.col("cash").fill_null(0.0)

    def off(price: pl.Expr) -> pl.Expr:
        shares = pl.when(pl.col("action_type") == "stock_merger").then(pl.col("new_shares") * price)
        paid = pl.when(pl.col("action_type") == "cash_merger").then(pl.col("cash"))
        return pl.coalesce(shares + cash, paid) / pl.col("_last") - 1

    doubted = asked.filter(
        pl.min_horizontal(off(pl.col("_then")).abs(), off(pl.col("_close")).abs()) > DOUBT,
        off(pl.col("_then")) * off(pl.col("_close")) > 0,
        pl.col("_then").is_not_null() | (pl.col("action_type") == "cash_merger"),
    )
    return priced.with_columns(
        pl.col("security_id").is_in(doubted["security_id"].to_list()).alias("_doubt")
    )


def _options(events: list[dict]) -> list[dict]:
    """The considerations holders chose between, of *events* in order; one if there was no choice.

    The source gives cash with shares one row, and often repeats a part of it in
    another (MMP: $25, and $25 with 0.667 OKE), some days apart (TRTN), or adds a
    small later payment (ANH). Nobody would choose less of the same, so a row another
    one covers is no option. What is left are alternatives (PARA: $15, or one PSKY).
    Where cash alone and shares alone are both there, a row with all of both adds the
    alternatives up (FSBC: $17.80, 0.4394 EVBN, and both) and is none itself.
    """
    if events[0]["action_type"] == "worthless":
        return events[:1]
    rows = [e for e in events if e["action_type"] != "worthless"]
    cash = [e for e in rows if not e["new_shares"]]
    shares = [e for e in rows if e["new_shares"] and not e["cash"]]
    rows = [
        e
        for e in rows
        if not (e["new_shares"] and e["cash"])
        or not any(_covers(e, c) for c in cash)
        or not any(_covers(e, s) for s in shares)
    ]
    kept: list[dict] = []
    for event in rows:
        if not any(_covers(other, event) for other in kept):
            kept = [other for other in kept if not _covers(event, other)] + [event]
    return kept


def _covers(whole: dict, part: dict) -> bool:
    """Whether *whole* gives the cash and the shares of *part*, up to their rounding."""
    if (part["cash"] or 0) > (whole["cash"] or 0) * ROUNDING:
        return False
    if not part["new_shares"]:
        return True
    return part["new_symbol"] in (None, whole["new_symbol"]) and (
        part["new_shares"] <= (whole["new_shares"] or 0) * ROUNDING
    )


def _elections(options: pl.DataFrame, last: pl.DataFrame) -> pl.DataFrame:
    """One row per security of *options*, the values its holders chose between.

    The election is over by the last bar, so its close prices what holders who had not
    chosen got: shares mostly (FG, POPE), cash (FL, INFN), or a prorated mix. That is
    the option nearest the close, within :data:`NEAR` of it. With none that near the
    close prices a mix (SWKH), shares the source does not name (MSBF) or something it
    leaves out (SG's preference shares), and stands itself.
    """
    away = (pl.col("_value") - pl.col("_close")).abs()
    return (
        options.join(last.select("security_id", pl.col("close").alias("_close")), on="security_id")
        .with_columns(away.alias("_away"))
        .sort("security_id", "_away", "_basis", nulls_last=True)
        .unique("security_id", keep="first", maintain_order=True)
        .with_columns(
            (pl.col("_away") > NEAR * pl.col("_close")).fill_null(True).alias("_unpriced")
        )
        .select(options.columns)
    )


def _unquoted(event: dict) -> bool:
    """Whether a stock merger's recipient is a right that never traded."""
    return event["action_type"] == "stock_merger" and bool(
        UNQUOTED.fullmatch(event["new_symbol"] or "")
    )


def _reverse_mergers(rows: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """*rows* (:func:`chain`) with ``suspected_reverse_merger`` on jumps beside a change of name.

    A jump (:data:`JUMP`) no split explains, that is no bad print, within
    :data:`RENAMED_DAYS` of a day the security's name or ticker changed in
    *history*. Only marked: whether the listing is still the same company is
    a judgement no rule makes.
    """
    if "name" not in history.columns or history.is_empty():
        return rows
    named = history.select("security_id", "symbol", "name", "start_date").sort(
        "security_id", "start_date"
    )
    changes = named.filter(
        (pl.col("name") != pl.col("name").shift(1).over("security_id"))
        | (pl.col("symbol") != pl.col("symbol").shift(1).over("security_id"))
    ).select("security_id", pl.col("start_date").alias("_changed"))
    marked = pl.col("_flags").list.contains(SUSPECTED_BAD_PRINT) | pl.col("_flags").list.contains(
        SPLIT_INFERRED
    )
    jumps = rows.filter(
        pl.col("security_id").is_not_null() & _jump(pl.col("_x")).fill_null(False) & ~marked
    ).select("security_id", "trade_date")
    near = (
        jumps.join(changes, on="security_id")
        .filter((pl.col("_changed") - pl.col("trade_date")).dt.total_days().abs() <= RENAMED_DAYS)
        .select("security_id", "trade_date", pl.lit(True).alias("_merged"))
        .unique()
    )
    return (
        rows.join(near, on=["security_id", "trade_date"], how="left", maintain_order="left")
        .with_columns(
            pl.when(pl.col("_merged").fill_null(False))
            .then(pl.col("_flags").list.concat(pl.lit([SUSPECTED_REVERSE_MERGER])))
            .otherwise(pl.col("_flags"))
            .alias("_flags")
        )
        .drop("_merged")
    )


def derive(
    bars: pl.DataFrame,
    factors: pl.DataFrame,
    history: pl.DataFrame,
    events: pl.DataFrame,
    actions: pl.DataFrame,
    types: pl.DataFrame,
    *,
    otc: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """``returns``: one row per row of *bars*, with delisting returns on last bars."""
    if bars.is_empty():
        return pl.DataFrame(schema=SCHEMA)
    rows = _reverse_mergers(chain(bars, factors, history), history)
    ends = delisting_returns(rows, events, actions, types, otc=otc)
    return (
        rows.join(ends, on=["trade_date", "symbol"], how="left")
        .with_columns(pl.col("flags").fill_null(_NO_FLAGS))
        .with_columns(pl.col("_flags").list.concat("flags").alias("flags"))
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
        .sort("trade_date", "symbol")
    )
