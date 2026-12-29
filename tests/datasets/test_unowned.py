"""Traded days no interval covers go to the security dated sources name, or to one of their own."""

from collections import Counter
from datetime import date, timedelta

import polars as pl
import pytest

from usequity.datasets.securities import history, unowned
from usequity.datasets.securities.source import ATTRIBUTES_SCHEMA, SECURITIES_SCHEMA

DAY = timedelta(days=1)
START, CUT, END = date(2016, 1, 4), date(2020, 3, 2), date(2020, 12, 31)
FRIDAY = CUT - 3 * DAY
OLD, NEW = "BBG000000001", "BBG000000002"
BARS = {"symbol": pl.String, "trade_date": pl.Date, "close": pl.Float64}


def weekdays(first, last):
    days = ((first + n * DAY) for n in range((last - first).days + 1))
    return [day for day in days if day.weekday() < 5]


def directory(day, name, **known):
    return day, {"name": name, "primary_exchange": "XNYS", "type": "CS", **known}


def reconcile(securities, spans, bars, listings=None, fails=(), names=None, first_bar=False):
    """*bars* is ``(ticker, first, last, close)``, *spans* may end with the interval's name;
    the result, and what explained each stretch."""
    index = pl.DataFrame(
        [
            {"security_id": key, "symbol": symbol, "asset_type": "CS", "active": True, **more}
            for key, symbol, more in securities
        ],
        schema=SECURITIES_SCHEMA,
    )
    rows = pl.DataFrame(
        [
            {
                "security_id": key,
                "symbol": symbol,
                "start_date": start,
                "end_date": end,
                "basis": "name_change",
                "start_basis": ("first_bar" if first_bar else "stated") if start else "unknown",
                "status": "renamed" if end else "listed",
                "line": "regular",
                "name": name[0] if name else None,
            }
            for symbol, key, start, end, *name in spans
        ],
        schema=ATTRIBUTES_SCHEMA,
    )
    stored = pl.DataFrame(
        [(symbol, day, close) for symbol, a, b, close in bars for day in weekdays(a, b)],
        schema=BARS,
        orient="row",
    )

    def uncovered(held):
        held = held.filter(pl.col("line") == "regular").to_dicts()
        return stored.filter(
            [
                not any(
                    r["symbol"] == symbol
                    and (r["start_date"] or date.min) <= day <= (r["end_date"] or date.max)
                    for r in held
                )
                for symbol, day, _ in stored.iter_rows()
            ]
        )

    found = pl.DataFrame(list(fails), schema=unowned.FAILS_SCHEMA, orient="row")
    evidence = unowned.Evidence(
        unowned=uncovered,
        bars=lambda symbols: stored.filter(pl.col("symbol").is_in(list(symbols))),
        fails=lambda symbols: found.filter(
            pl.col("cusip").is_in(
                found.filter(pl.col("symbol").is_in(list(symbols)))["cusip"].implode()
            )
        ),
        names=lambda cik: (names or {}).get(cik, []),
    )
    runs = stored.group_by("symbol").agg(
        first=pl.col("trade_date").min(), last=pl.col("trade_date").max()
    )
    counts = Counter()
    out = history.reconcile(
        index,
        rows,
        first=dict(runs.select("symbol", "first").iter_rows()),
        observed=runs.with_columns(following=pl.lit(None, pl.Date)),
        listings=listings or {},
        evidence=evidence,
        counts=counts,
    )
    return *out, {how for how, count in counts.items() if count}


def spans(rows, symbol):
    return (
        rows.filter(pl.col("symbol") == symbol)
        .sort("start_date", nulls_last=False)
        .select("security_id", "start_date", "end_date")
        .rows()
    )


def fail(symbol, day, cusip, description="EXAMPLE INC COM"):
    return symbol, cusip, day, description


def test_an_earlier_holder_the_directory_names_is_a_security_of_its_own():
    found, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW})],
        [("OLDN", NEW, None, CUT - DAY), ("ABC", NEW, CUT, None)],
        [("OLDN", START, CUT - DAY, 5.0), ("ABC", START, CUT - DAY, 50.0), ("ABC", CUT, END, 5.0)],
        {"ABC": [directory(date(2018, 6, 29), "First Inc.", share_class_figi=OLD, cik="1")]},
    )
    assert how == {"new"}
    assert spans(rows, "ABC") == [(OLD, None, FRIDAY), (NEW, CUT, None)]
    record = found.row(by_predicate=pl.col("security_id") == OLD, named=True)
    assert (record["name"], record["cik"], record["active"]) == ("First Inc.", "1", False)


def test_a_known_class_takes_back_the_ticker_it_changed_from():
    # CBS became VIAC, then PARA; a change into PARA years later hid the last step.
    later = date(2020, 9, 1)
    _, rows, how = reconcile(
        [
            (OLD, "ABC", {"share_class_figi": OLD, "active": False}),
            (NEW, "XYZ", {"share_class_figi": NEW}),
        ],
        [("ABC", OLD, None, CUT - DAY), ("XYZ", NEW, later, None)],
        [("ABC", START, CUT - DAY, 9.0), ("XYZ", CUT, later - DAY, 9.0), ("XYZ", later, END, 2.0)],
        {"XYZ": [directory(date(2020, 6, 1), "First Inc.", share_class_figi=OLD)]},
    )
    assert how == {"figi"}
    assert spans(rows, "XYZ") == [(OLD, CUT, later - DAY), (NEW, later, None)]
    status = dict(rows.filter(pl.col("security_id") == OLD).select("symbol", "status").iter_rows())
    assert status == {"ABC": "renamed", "XYZ": "delisted"}


def test_two_companies_of_one_name_stay_apart():
    # II-VI bought Coherent and took its name and ticker.
    pause = date(2020, 7, 1)
    _, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW, "cik": "2"})],
        [("ABC", NEW, date(2020, 10, 1), None)],
        [("ABC", START, CUT, 200.0), ("ABC", pause, END, 30.0)],
        {
            "ABC": [
                directory(date(2018, 6, 29), "Example Inc.", share_class_figi=OLD, cik="1"),
                directory(date(2020, 8, 3), "Example Inc.", share_class_figi=NEW, cik="2"),
            ]
        },
    )
    assert how == {"new", "figi"}
    assert spans(rows, "ABC") == [(OLD, None, CUT), (NEW, pause, None)]


def test_the_cusip_finds_the_security_and_settlement_days_do_not():
    # The old holder's trades fail for days after the new one has the ticker.
    late = [fail("ABC", CUT + n * DAY, "111111111") for n in range(3)]
    own = [fail("ABC", date(2019, 5, d), "111111111", "FIRST INC COM") for d in (6, 7, 8)]
    found, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW})],
        [("OLDN", NEW, None, CUT - DAY), ("ABC", NEW, CUT, None)],
        [("OLDN", START, CUT - DAY, 5.0), ("ABC", START, CUT - DAY, 50.0), ("ABC", CUT, END, 5.0)],
        fails=[*own, *late],
    )
    assert how == {"new"}
    ((first, *_), (second, *_)) = spans(rows, "ABC")
    assert (first == NEW, second) == (False, NEW)
    assert found.filter(pl.col("security_id") == first)["name"].item() == "FIRST INC COM"

    after = [fail("OLDN", date(2019, 5, d), "222222222") for d in (6, 7, 8)]
    before = [fail("ABC", date(2020, 6, d), "222222222") for d in (1, 2, 3)]
    _, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW})],
        [("OLDN", NEW, None, CUT - DAY), ("ABC", NEW, date(2020, 9, 1), None)],
        [("OLDN", START, CUT - 30 * DAY, 5.0), ("ABC", CUT, END, 5.0)],
        fails=[*after, *before],
    )
    assert how == {"cusip"}
    assert spans(rows, "ABC") == [(NEW, CUT, None)]


@pytest.mark.parametrize("weeks, kept", [(3, True), (20, False)])
def test_a_change_dated_weeks_late_starts_on_the_first_session(weeks, kept):
    dated = CUT + weeks * 7 * DAY
    _, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW})],
        [("SPAC", NEW, None, dated - DAY), ("ABC", NEW, dated, None)],
        [("SPAC", START, CUT - 12 * DAY, 10.0), ("ABC", CUT, END, 10.5)],
        fails=[fail("ABC", CUT + DAY, "111111111")],
    )
    assert how == ({"same_ticker"} if kept else {"new"})
    assert (spans(rows, "ABC") == [(NEW, CUT, None)]) is kept


@pytest.mark.parametrize(
    "kind, opens, joined", [("CS", 5.2, True), ("CS", 40.0, False), ("WARRANT", 5.2, False)]
)
def test_an_unreported_change_of_ticker_joins_the_same_issuers_shares(kind, opens, joined):
    found, rows, how = reconcile(
        [(NEW, "NEWN", {"share_class_figi": NEW, "cik": "1", "asset_type": kind})],
        [("NEWN", NEW, CUT, None)],
        [("OLDN", START, FRIDAY, 5.0), ("NEWN", CUT, END, opens)],
        {"OLDN": [directory(date(2018, 6, 29), "First Inc.", cik="1")]},
        first_bar=True,
    )
    assert how == ({"successor"} if joined else {"new"})
    assert (spans(rows, "OLDN") == [(NEW, None, FRIDAY)]) is joined
    assert found.height == (1 if joined else 2)


def test_a_ticker_that_never_traded_makes_room():
    # THRMV: a letter added for a few days, dated over the whole past.
    _, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW})],
        [("ABCV", NEW, None, CUT - DAY), ("ABC", NEW, CUT, None)],
        [("ABC", START, END, 5.0)],
        {"ABC": [directory(date(2018, 6, 29), "First Inc.", share_class_figi=NEW)]},
    )
    assert how == {"figi"}
    assert spans(rows, "ABC") == [(NEW, None, None)]
    assert spans(rows, "ABCV") == []


def test_another_spelling_keeps_its_days_before():
    found, rows, _ = reconcile(
        [(OLD, "ABC.P", {"share_class_figi": OLD, "active": False})],
        [("ABC.P", OLD, None, CUT)],
        [("ABCP", START, CUT - DAY, 25.0)],
        {"ABCP": [directory(date(2018, 6, 29), "First Pfd", share_class_figi=OLD)]},
    )
    assert [r[0] for r in spans(rows, "ABC.P") + spans(rows, "ABCP")] == [OLD, OLD]
    assert spans(rows, "ABC.P")[0][2] == START - DAY
    assert found.height == 1


def test_a_nameless_holder_joins_the_class_the_directory_gave_its_ticker():
    # NOVA to NOVAQ: the build invents a holder for the days before the later record.
    gone = date(2020, 9, 1)
    found, rows, how = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW, "name": "First Inc."}), ("USX", "ABCQ", {})],
        [("ABC", "USX", None, gone - DAY), ("ABCQ", "USX", gone, None), ("ABC", NEW, gone, None)],
        [("ABC", START, gone - 3 * DAY, 5.0), ("ZZZ", START, START, 1.0)],
        {"ABC": [directory(date(2018, 6, 29), "First Inc.", share_class_figi=NEW)]},
    )
    assert "unnamed" in how
    assert found["security_id"].to_list() == [NEW]
    assert set(rows["security_id"]) == {NEW}
    assert spans(rows, "ABCQ") == [(NEW, gone, None)]


def test_bars_no_dated_source_describes_stay_without_a_security():
    found, rows, how = reconcile([], [], [("ABC", START, CUT, 5.0)])
    assert how == {"unknown"}
    assert found.is_empty() and rows.is_empty()


def test_a_second_run_changes_nothing():
    listings = {"ABC": [directory(date(2018, 6, 29), "First Inc.", share_class_figi=OLD, cik="1")]}
    bars = [
        ("OLDN", START, CUT - DAY, 5.0),
        ("ABC", START, CUT - DAY, 50.0),
        ("ABC", CUT, END, 5.0),
    ]
    first, _, _ = reconcile(
        [(NEW, "ABC", {"share_class_figi": NEW})],
        [("OLDN", NEW, None, CUT - DAY), ("ABC", NEW, CUT, None)],
        bars,
        listings,
    )
    held = [
        ("OLDN", NEW, None, CUT - DAY),
        ("ABC", OLD, None, CUT - DAY, "First Inc."),
        ("ABC", NEW, CUT, None),
    ]
    again = [(r["security_id"], r["symbol"], r) for r in first.to_dicts()]
    after, _, how = reconcile(again, held, bars, listings)
    assert how == set()
    assert after.equals(first)


@pytest.mark.parametrize("close, moved", [(41.18, True), (21.0, False), (30.0, False)])
def test_the_price_says_whose_a_tickers_first_session_is(close, moved):
    # CHFC stopped at $42.04 and TCF at $21.38 on 2019-07-31; TCF closed at $41.18 on 08-01.
    stop, first = date(2019, 7, 31), date(2019, 8, 1)
    _, rows, how = reconcile(
        [(NEW, "TCF", {"share_class_figi": NEW}), ("USX", "TCF", {"active": False})],
        [("CHFC", NEW, None, first), ("TCF", NEW, first + DAY, None), ("TCF", "USX", None, first)],
        [
            ("CHFC", START, stop, 42.04),
            ("TCF", START, stop, 21.38),
            ("TCF", first, first, close),
            ("TCF", first + DAY, END, 40.14),
        ],
    )
    assert how == ({"first_session"} if moved else set())
    cut = first if moved else first + DAY
    assert spans(rows, "TCF") == [("USX", None, cut - DAY), (NEW, cut, None)]
    assert spans(rows, "CHFC") == [(NEW, None, cut - DAY)]


GONE = date(2020, 9, 1)


def renamed(listings, *others, held=(), index=(), bars=(), **known):
    """ABC, renamed ABCQ in bankruptcy, whose ticker NEW has since."""
    return reconcile(
        [("USX", "ABCQ", {"active": False, **known}), (NEW, "ABC", {"share_class_figi": NEW}), *index],
        [*held, ("ABC", "USX", CUT if held else None, GONE - DAY), ("ABCQ", "USX", GONE, None),
         ("ABC", NEW, GONE, None), *others],
        [("ABC", START, GONE - DAY, 5.0), ("ABC", GONE, END, 50.0), *bars],
        {"ABC": listings},
    )  # fmt: skip


def test_the_directory_describes_a_security_that_left_its_ticker():
    # AKTS to AKTSQ: the reference list has the ticker's next holder and nothing of AKTSQ.
    listings = [
        directory(date(2018, 6, 29), "First Inc", share_class_figi=OLD, cik="1"),
        directory(
            date(2020, 6, 1), "First Inc.", share_class_figi=OLD, cik="1", composite_figi="C"
        ),
        directory(date(2020, 10, 1), "Second Inc.", share_class_figi=NEW, cik="2"),
    ]
    found, rows, how = renamed(listings, delist_date=GONE)
    assert how == {"described"}
    record = found.row(by_predicate=pl.col("security_id") == OLD, named=True)
    assert (record["symbol"], record["name"], record["cik"]) == ("ABCQ", "First Inc.", "1")
    assert (record["share_class_figi"], record["figi"]) == (OLD, "C")
    assert (record["figi_source"], record["delist_date"]) == ("massive", None)
    assert spans(rows, "ABC") == [(OLD, None, GONE - DAY), (NEW, GONE, None)]
    assert spans(rows, "ABCQ") == [(OLD, GONE, None)]
    assert found.height == 2


def test_the_description_is_of_the_last_ticker_with_bars():
    # GMHI merged with Luminar as LAZR; the list has GMHI's last record only.
    listings = [directory(date(2020, 6, 1), "First Inc.", share_class_figi=OLD, cik="1")]
    shell = ("SPAC", "USX", None, CUT - DAY, "Shell Corp.")
    found, rows, how = renamed(listings, held=[shell], name="Shell Corp.", cik="1", cik_check="ok",
                               bars=[("SPAC", START, FRIDAY, 5.0)])  # fmt: skip
    record = found.row(by_predicate=pl.col("security_id") == OLD, named=True)
    assert (record["name"], record["cik_check"]) == ("First Inc.", "ok")
    assert spans(rows, "SPAC") == [(OLD, None, CUT - DAY)]


def test_a_record_of_a_later_ticker_stands():
    listings = [directory(date(2020, 6, 1), "Shell Corp.", share_class_figi=OLD, cik="1")]
    found, rows, how = reconcile(
        [("USX", "XYZ", {"active": False, "name": "First Inc."})],
        [("ABC", "USX", None, GONE - DAY), ("XYZ", "USX", GONE, None, "First Inc.")],
        [("ABC", START, GONE - DAY, 5.0)],
        {"ABC": listings},
    )
    assert how == set()
    assert found["name"].to_list() == ["First Inc."]


@pytest.mark.parametrize("holder", ["record", "days"])
def test_a_class_another_security_has_leaves_the_name(holder):
    # ZTR's next holder already had the FIGI the directory gave ZTR before.
    listings = [directory(date(2020, 6, 1), "First Inc.", share_class_figi=OLD, composite_figi="C")]
    more = {
        "record": {"index": [(OLD, "XYZ", {"share_class_figi": OLD, "name": "Other"})]},
        "days": {"index": [("USY", "XYZ", {"name": "Other"})]},
    }[holder]
    key = OLD if holder == "record" else "USY"
    found, rows, how = reconcile(
        [("USX", "ABCQ", {"active": False}), *more["index"]],
        [("ABC", "USX", None, GONE - DAY), ("ABCQ", "USX", GONE, None),
         ("XYZ", key, None, None, "Other")],
        [("ABC", START, GONE - DAY, 5.0), ("XYZ", START, END, 9.0)],
        {"ABC": listings, "XYZ": [directory(date(2020, 6, 1), "Other", share_class_figi=OLD)]},
    )  # fmt: skip
    assert how == {"described"}
    (record,) = found.filter(pl.col("symbol") == "ABCQ").to_dicts()
    assert (record["name"], record["share_class_figi"], record["figi"]) == (
        "First Inc.",
        None,
        None,
    )
    assert spans(rows, "ABC") == [(record["security_id"], None, GONE - DAY)]


@pytest.mark.parametrize("figi", [OLD, None])
def test_an_earlier_company_of_the_ticker_keeps_its_own_days(figi):
    # HLTH was Nobilis until 2019 and Cue Health from 2021, in one interval.
    first, back = "BBG000000003", date(2020, 3, 2)
    stopped = date(2018, 12, 31)
    known = {"share_class_figi": figi} if figi else {}
    found, rows, how = reconcile(
        [("USX", "ABCQ", {"active": False}), (NEW, "ABC", {"share_class_figi": NEW})],
        [("ABC", "USX", None, GONE - DAY), ("ABCQ", "USX", GONE, None), ("ABC", NEW, GONE, None)],
        [("ABC", START, stopped, 2.0), ("ABC", back, END, 20.0)],
        {
            "ABC": [
                directory(date(2018, 6, 29), "Isramco Inc", share_class_figi=first, cik="1"),
                directory(date(2020, 6, 1), "Israel Acquisitions Corp", cik="2", **known),
            ]
        },
    )
    assert how == {"parted", "described", "new"}
    names = dict(found.select("security_id", "name").iter_rows())
    (one, two, three) = spans(rows, "ABC")
    assert one == (first, None, stopped) and names[first] == "Isramco Inc"
    assert two[1:] == (back, GONE - DAY) and names[two[0]] == "Israel Acquisitions Corp"
    assert (two[0] == figi) is (figi is not None)
    assert three == (NEW, GONE, None)


def early_change(*, cik="1", owner_from=GONE, stops=GONE + 21 * DAY, other=()):
    """ABC changed its FIGI, then its ticker: reported weeks before ABC stopped trading."""
    return reconcile(
        [("USX", "ABCF", {"active": False}),
         (NEW, "ABC", {"share_class_figi": NEW, "name": "First Trust", "active": False,
                       "delist_date": stops})],
        [("ABC", "USX", None, GONE - DAY), ("ABCF", "USX", GONE, None),
         ("ABC", NEW, owner_from, stops, "First Trust"), *other],
        [("ABC", START, stops, 5.0), *((row[0], START, END, 9.0) for row in other)],
        {"ABC": [directory(date(2018, 6, 29), "First Trust", share_class_figi=OLD, cik=cik),
                 directory(date(2020, 6, 1), "First Trust", share_class_figi=NEW, cik="1")]},
    )  # fmt: skip


def test_a_change_reported_early_leaves_one_security():
    # GRP.U to GREXF, dated 2025-12-11: GRP.U traded in New York to the year's end.
    found, rows, how = early_change()
    stops = GONE + 21 * DAY
    assert how == {"unnamed"}
    assert spans(rows, "ABC") == [(NEW, None, stops)]
    assert spans(rows, "ABCF") == [(NEW, stops + DAY, None)]
    assert dict(rows.select("symbol", "status").iter_rows()) == {"ABC": "renamed", "ABCF": "listed"}
    (record,) = found.to_dicts()
    assert (record["symbol"], record["name"]) == ("ABCF", "First Trust")
    assert record["delist_date"] is None


@pytest.mark.parametrize(
    "case",
    [
        {"cik": "2"},  # another company had the ticker before
        {"owner_from": GONE + 7 * DAY},  # not the next day
        {"other": [("XYZ", NEW, None, GONE - DAY, "First Trust")]},  # ZTR: traded beside it
    ],
)
def test_a_changed_figi_joins_only_one_company_and_ticker(case):
    found, rows, _ = early_change(**case)
    first, *_ = spans(rows, "ABC")
    assert first[0] != NEW and first[2] < GONE + 7 * DAY
    assert found.height == 2
