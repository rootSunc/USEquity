"""The US market as the realtime client asks it: symbols, boards, the session, the lake.

**Symbols.** A user types ``AAPL``, ``aapl``, ``BRK.B``, ``BRK-B``, ``BRK/B``
or a company name. A ticker the lake lists now is taken as it is; anything
else is looked up by name among listed securities (``security_attributes``),
first the whole name, then names that begin with it. A name that fits several
securities is refused with the candidates (``apple`` is Apple and Apple
Hospitality). With no lake, any ticker-shaped text is taken as a ticker and
names are not known.

**The session.** From the lake's calendar (:mod:`usequity.calendar`) and the
New York clock: pre-market from 04:00, the regular session 09:30 to 16:00
(13:00 on an early close), after hours for four hours after the close, closed
after that. The opening and closing crosses are instants, not states. Before
04:00, and on a day with no session, quotes describe the last session, and
that is the session's date.

**The previous close.** The close of the session before, on the price level of
this one: the lake's official close of that very session (``official_closes``,
by security, so a ticker changed today still finds it), else the vendor's
(``vendor_prev_close``), scaled by a split or stock dividend whose ex-date is
the session (``corporate_actions``; known in advance, since the vendors
announce them). Where the vendors disagree on the ratio (282 of 2,211 split
events since 2025), or a spin-off goes ex that day, it is left empty rather
than guessed. With no lake the vendor's close is taken as it is, unadjusted.

**The lake** also fills the name and ``total_mcap`` from the latest share count
filed before the session (``shares_outstanding``, at most ``CAP_AGE`` days old;
a split since the filing is not applied, as in the ``market_cap`` pool), and
appends ``security_id``. With no lake every source column still comes through.
Every quote also has ``session_close``: the regular session's latest price (its
close once the session ends), which only the consolidated tape gives.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.realtime import RealtimeUnavailable, Session, UnknownSymbol

from usequity.calendar import EASTERN, sessions
from usequity.datasets.shares_outstanding.usable import usable
from usequity.query.universe import CAP_AGE

logger = logging.getLogger(__name__)

#: Actions that change the price level from one session to the next by a known ratio.
SPLITS = ("split", "reverse_split", "stock_dividend")
#: Actions that change it by an amount the quote cannot know.
UNPRICED = ("spin_off",)

TIMEZONE = "America/New_York"

PRE_MARKET = time(4, 0)
#: Hours of trading after the close: to 20:00, or 17:00 after an early close.
AFTER_HOURS = timedelta(hours=4)

_TICKER = re.compile(r"^[A-Z]{1,6}(?:\.[A-Z])?$")
#: ``BRK-B`` and ``BRK/B`` are other vendors' ``BRK.B``.
_CLASS = re.compile(r"^([A-Z]{1,6})[-/ ]([A-Z])$")
#: Most candidates an :class:`UnknownSymbol` names.
CANDIDATES = 5

_COMMON = pl.col("asset_type").is_in(["CS", "ADRC"])
#: Boards :meth:`USMarket.universe` knows: which listed securities each takes.
BOARDS: dict[str, pl.Expr] = {
    "all": _COMMON,
    "nasdaq": _COMMON & (pl.col("exchange") == "XNAS"),
    "nyse": _COMMON & (pl.col("exchange") == "XNYS"),
    "amex": _COMMON & (pl.col("exchange") == "XASE"),
    "etf": pl.col("asset_type") == "ETF",
}


def _sessions_around(day: date) -> list:
    return sessions(day - timedelta(days=14), day)


def previous_session(day: date) -> date:
    """The last session before *day*."""
    found = [item.day for item in _sessions_around(day) if item.day < day]
    return found[-1] if found else day - timedelta(days=1)


def session_at(now: datetime) -> Session:
    """The US session at *now* (an aware datetime; a naive one is read as New York time)."""
    local = now.astimezone(EASTERN) if now.tzinfo else now.replace(tzinfo=EASTERN)
    day = local.date()
    today = next((item for item in _sessions_around(day) if item.day == day), None)
    if today is None:
        return Session(previous_session(day), "non_trading_day")
    opens = today.open_at.astimezone(EASTERN)
    closes = today.close_at.astimezone(EASTERN)
    if local.time() < PRE_MARKET:
        return Session(previous_session(day), "pre_open")
    if local < opens:
        return Session(day, "pre_market")
    if local < closes:
        return Session(day, "continuous")
    if local < closes + AFTER_HOURS:
        return Session(day, "post_market")
    return Session(day, "closed")


def spelled(query: str) -> str:
    """*query* in the lake's spelling of a ticker: upper case, a dot before the class."""
    text = query.strip().upper()
    match = _CLASS.match(text)
    return f"{match.group(1)}.{match.group(2)}" if match else text


def ticker_shaped(text: str) -> bool:
    return bool(_TICKER.match(text))


class USMarket:
    """:class:`equitylake_core.realtime.RealtimeMarket` for US-listed stocks and ETFs.

    *root* is the lake's directory (``None``: no lake).
    """

    timezone = TIMEZONE

    def __init__(
        self,
        root: str | Path | None = None,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(EASTERN),
    ):
        self.root = None if root is None else Path(root)
        self._clock = clock
        self._lock = threading.Lock()
        self._lake = None
        self._directory: tuple[date, pl.DataFrame | None] | None = None
        self._extras: dict[date, tuple[pl.DataFrame | None, pl.DataFrame | None]] = {}

    # --- symbols ----------------------------------------------------------

    def resolve(self, queries: Sequence[str], *, kind: str | None = None) -> list[str]:
        return [self._resolve_one(query) for query in queries]

    def _resolve_one(self, query: str) -> str:
        text = spelled(query)
        listing = self.directory()
        if listing is None:
            if ticker_shaped(text):
                return text
            raise UnknownSymbol(query)
        if text in set(listing["symbol"].to_list()):
            return text
        named = self._by_name(query.strip(), listing)
        if len(named) == 1:
            return named[0][0]
        if not named and ticker_shaped(text):
            # Not listed in the lake (a listing newer than the last sync): the vendor may know it.
            return text
        raise UnknownSymbol(query, [f"{symbol} {name}" for symbol, name in named[:CANDIDATES]])

    @staticmethod
    def _by_name(query: str, listing: pl.DataFrame) -> list[tuple[str, str]]:
        lowered = query.lower()
        names = pl.col("name").fill_null("").str.to_lowercase()
        exact = listing.filter(names == lowered)
        if exact.height == 0:
            starts = names.str.starts_with(lowered)
            # A word ends where the query does: "apple" is Apple Inc., not Applebee's.
            bounded = names.str.slice(len(lowered), 1).str.contains(r"^[^a-z0-9]?$")
            exact = listing.filter(starts & bounded)
        found = exact.sort("symbol")
        return list(zip(found["symbol"].to_list(), found["name"].to_list(), strict=True))

    # --- the listing ------------------------------------------------------

    def _open(self):
        if self.root is None:
            return None
        if self._lake is None:
            from usequity import open_lake

            self._lake = open_lake(self.root)
        return self._lake

    def _read(self, dataset: str, **options) -> pl.DataFrame | None:
        """*dataset* from the lake, or ``None`` when there is no lake or it cannot answer."""
        try:
            lake = self._open()
            if lake is None:
                return None
            return lake.load(dataset, **options)
        except Exception as exc:  # noqa: BLE001 — a lake that cannot answer only loses enrichment
            logger.info("realtime: the lake did not answer %s: %s", dataset, exc)
            return None

    def directory(self) -> pl.DataFrame | None:
        """``symbol, name, asset_type, exchange, security_id`` of every listed ticker; ``None``
        with no lake. Read once a day."""
        today = self._clock().date()
        with self._lock:
            if self._directory is not None and self._directory[0] == today:
                return self._directory[1]
        frame = self._read(
            "security_attributes",
            columns=["symbol", "name", "asset_type", "exchange", "security_id", "end_date", "line"],
        )
        if frame is not None:
            frame = (
                frame.filter(pl.col("end_date").is_null() & (pl.col("line") == "regular"))
                .select("symbol", "name", "asset_type", "exchange", "security_id")
                .unique("symbol", keep="first")
            )
            if not frame.height:
                frame = None
        with self._lock:
            self._directory = (today, frame)
        return frame

    def universe(self, board: str | None = None) -> list[str]:
        key = board or "all"
        if key not in BOARDS:
            raise ValueError(f"unknown board {board!r}; known: {', '.join(BOARDS)}")
        listing = self.directory()
        if listing is None:
            raise RealtimeUnavailable(
                f"no listing to take the {key!r} board from: a lake (`useq sync`) has one"
            )
        return listing.filter(BOARDS[key]).sort("symbol")["symbol"].to_list()

    # --- the session ------------------------------------------------------

    def session(self, now: datetime) -> Session:
        return session_at(now)

    # --- the lake ---------------------------------------------------------

    def enrich(self, frame: pl.DataFrame, session: Session) -> pl.DataFrame:
        for column in ("vendor_prev_close", "session_close"):
            if column not in frame.columns:
                frame = frame.with_columns(pl.lit(None, dtype=pl.Float64).alias(column))
        listing = self.directory()
        if listing is None:
            return frame.with_columns(
                prev_close=pl.coalesce("prev_close", "vendor_prev_close"),
                security_id=pl.lit(None, dtype=pl.Utf8),
            ).drop("vendor_prev_close")
        frame = (
            frame.join(
                listing.select("symbol", pl.col("name").alias("_name"), "security_id"),
                on="symbol",
                how="left",
            )
            .with_columns(name=pl.coalesce("name", "_name"))
            .drop("_name")
        )
        closes, ratios, counts = self._lake_extras(session.date)
        frame = frame.join(closes, on="security_id", how="left").join(
            ratios, on="security_id", how="left"
        )
        base = pl.coalesce("_close", "vendor_prev_close")
        frame = frame.with_columns(
            prev_close=pl.coalesce(
                "prev_close",
                pl.when(pl.col("_known").is_null())
                .then(base)
                .when(pl.col("_known"))
                .then(base * pl.col("_ratio")),
            )
        ).drop("_close", "_ratio", "_known", "_cash", "vendor_prev_close")
        frame = (
            frame.join(counts, on="security_id", how="left")
            .with_columns(total_mcap=pl.coalesce("total_mcap", pl.col("last") * pl.col("_shares")))
            .drop("_shares")
        )
        return frame

    def actions(self, day: date) -> pl.DataFrame:
        """``security_id, _ratio, _known, _cash`` for the session *day* (see :func:`_ratios`)."""
        return self._lake_extras(day)[1]

    def _lake_extras(self, day: date) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        """For the session *day*: the previous session's closes, that day's price-level
        ratios (``_known`` false where they cannot be told), and share counts."""
        with self._lock:
            kept = self._extras.get(day)
        if kept is not None:
            return kept
        before = previous_session(day)
        # security_id is attached as rows are read, so neither read below names its columns.
        closes = self._read("official_closes", start=before, end=before)
        closes = (
            pl.DataFrame(schema={"security_id": pl.Utf8, "_close": pl.Float64})
            if closes is None
            else closes.drop_nulls("security_id")
            .select("security_id", pl.col("price").alias("_close"))
            .unique("security_id", keep="first")
        )
        actions = self._read("corporate_actions", start=day, end=day)
        ratios = _ratios(actions)
        counts = self._read(
            "shares_outstanding",
            columns=[
                "security_id",
                "filed",
                "as_of_date",
                "shares",
                "shares_per_security",
                "flags",
            ],
            where=(pl.col("filed") < day)
            & (pl.col("filed") >= day - timedelta(days=CAP_AGE))
            & (pl.col("accepted_at").dt.convert_time_zone(str(EASTERN)).dt.date() < day),
        )
        counts = (
            pl.DataFrame(schema={"security_id": pl.Utf8, "_shares": pl.Float64})
            if counts is None
            else usable(counts)
            .drop_nulls(["security_id", "shares"])
            .sort("filed", "as_of_date")
            .group_by("security_id")
            .last()
            .select("security_id", pl.col("shares").cast(pl.Float64).alias("_shares"))
        )
        with self._lock:
            self._extras = {day: (closes, ratios, counts)}
        return closes, ratios, counts


def _ratios(actions: pl.DataFrame | None) -> pl.DataFrame:
    """``security_id, _ratio, _known, _cash``: what the session's ex-dates do to a security.

    ``_ratio`` multiplies the previous close: a split's ratio when every source
    states the same one; ``_known`` false when they differ or a spin-off goes ex
    the same day. ``_cash`` is the USD cash dividends going ex (0 for none), per
    share as of the session, the only ones the lake's factors count.
    """
    schema = {
        "security_id": pl.Utf8,
        "_ratio": pl.Float64,
        "_known": pl.Boolean,
        "_cash": pl.Float64,
    }
    if actions is None or not actions.height:
        return pl.DataFrame(schema=schema)
    dividend = (pl.col("action_type") == "cash_dividend") & (pl.col("currency") == "USD")
    actions = actions.drop_nulls("security_id").filter(
        pl.col("action_type").is_in([*SPLITS, *UNPRICED]) | dividend
    )
    split = pl.col("action_type").is_in(SPLITS)
    ratio = (pl.col("split_from") / pl.col("split_to")).round(9)
    return (
        actions.group_by("security_id")
        .agg(
            _ratio=ratio.filter(split).first(),
            _ratios=ratio.filter(split).n_unique(),
            _unpriced=pl.col("action_type").is_in(UNPRICED).any(),
            _cash=pl.col("cash").filter(dividend).sum(),
        )
        .with_columns(_known=(pl.col("_ratios") <= 1) & ~pl.col("_unpriced"))
        .with_columns(_ratio=pl.col("_ratio").fill_null(1.0))
        .select(list(schema))
        .cast(schema)
    )
