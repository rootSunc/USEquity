"""A ticker another company took over overnight, and new tickers dated late."""

import re
from datetime import date, timedelta

import polars as pl
import pytest

from usequity.datasets.securities import handovers, history
from usequity.datasets.securities.source import ATTRIBUTES_SCHEMA, SECURITIES_SCHEMA

START, END = date(2016, 1, 4), date(2026, 12, 24)
DAY = timedelta(days=1)


def _securities(*rows):
    return pl.DataFrame(
        [
            dict(
                security_id=sid,
                symbol=symbol,
                name=name,
                asset_type="CS",
                active=True,
                cik=cik,
                cik_check="ok",
            )
            for sid, symbol, name, cik in rows
        ],
        schema=SECURITIES_SCHEMA,
    )


def _spans(*rows):
    return pl.DataFrame(
        [
            dict(
                symbol=symbol,
                start_date=start,
                end_date=end,
                security_id=sid,
                line="regular",
                asset_type="CS",
                basis="directory",
                start_basis="stated" if start else "unknown",
                status="listed" if end is None else "renamed",
            )
            for symbol, sid, start, end in rows
        ],
        schema=ATTRIBUTES_SCHEMA,
    )


def _runs(*rows):
    return pl.DataFrame(
        [(symbol, first, last, None) for symbol, first, last in rows],
        schema={"symbol": pl.String, "first": pl.Date, "last": pl.Date, "following": pl.Date},
        orient="row",
    )


def _reconciled(securities, spans, runs):
    """The result, and that a second run changes nothing."""
    args = dict(first={}, observed=runs, listings={})
    out = history.reconcile(securities, spans, **args)
    key = ["security_id", "symbol", "start_date"]
    again = history.reconcile(*out, **args)
    assert again[1].sort(key).equals(out[1].sort(key))
    assert again[0].sort("security_id").equals(out[0].sort("security_id"))
    return out


def test_the_table_is_well_formed():
    keys = [(h.day, h.symbol) for h in handovers.HANDOVERS]
    assert keys == sorted(set(keys))
    for item in handovers.HANDOVERS:
        assert item.day.weekday() < 5
        assert re.fullmatch(r"\d{10}-\d{2}-\d{6}", item.accession)
        assert item.name is None or re.fullmatch(r"\d{10}", item.cik or "")
        assert item.name or item.became or item.came_from


def test_a_merger_that_took_the_targets_ticker_leaves_two_companies():
    # Barrick traded as ABX until it took Randgold's GOLD.
    day = date(2019, 1, 2)
    out = _reconciled(
        _securities(("B", "GOLD", "Barrick Gold Corporation", "0000756894")),
        _spans(("GOLD", "B", None, None)),
        _runs(("GOLD", START, END), ("ABX", START, date(2018, 12, 31))),
    )
    rows = out[1].sort("symbol", "end_date", nulls_last=True)
    assert rows.select("symbol", "start_date", "end_date").rows() == [
        ("ABX", None, day - DAY),
        ("GOLD", None, day - DAY),
        ("GOLD", day, None),
    ]
    barrick, randgold = rows["security_id"][0], rows["security_id"][1]
    assert rows["security_id"][2] == barrick == "B" and randgold != "B"
    gone = out[0].filter(pl.col("security_id") == randgold).row(0, named=True)
    assert (gone["name"], gone["active"], gone["delist_date"]) == (
        "Randgold Resources Limited",
        False,
        day,
    )


def test_the_refresh_after_a_handover_dates_both_holders_the_same():
    # A refresh brings the stored earlier holder back up to its delisting, the handover's day.
    day = date(2019, 1, 2)
    securities = _securities(("B", "GOLD", "Barrick Gold Corporation", "0000756894"))
    runs = _runs(("GOLD", START, END), ("ABX", START, date(2018, 12, 31)))
    first = _reconciled(securities, _spans(("GOLD", "B", None, None)), runs)
    rows = first[1].to_dicts()
    for row in rows:
        if row["symbol"] == "GOLD" and row["security_id"] == "B":
            row["start_date"] = day + DAY
        elif row["symbol"] == "GOLD":
            row["end_date"] = day
    again = _reconciled(first[0], pl.DataFrame(rows, schema=ATTRIBUTES_SCHEMA), runs)
    key = ["symbol", "security_id", "start_date", "end_date"]
    assert again[1].select(key).sort(key).equals(first[1].select(key).sort(key))


def test_a_ticker_left_to_a_new_class_keeps_its_first_holder():
    # Under Armour's class A went on as UAA; UA became the class C.
    day = date(2016, 12, 7)
    out = _reconciled(
        _securities(("C", "UA", "Under Armour C", None), ("A", "UAA", "Under Armour A", None)),
        _spans(("UA", "C", None, None), ("UAA", "A", day, None)),
        _runs(("UA", START, END), ("UAA", day, END)),
    )
    rows = out[1].sort("symbol", "end_date", nulls_last=True)
    assert rows.select("symbol", "security_id", "end_date").rows() == [
        ("UA", "A", day - DAY),
        ("UA", "C", None),
        ("UAA", "A", None),
    ]


@pytest.mark.parametrize("gap, moved", [(1, True), (30, False)])
def test_a_new_ticker_starts_on_its_first_session(gap, moved):
    stop = date(2022, 5, 26)
    first, stated = stop + gap * DAY, stop + (gap + 20) * DAY
    out = _reconciled(
        _securities(("S", "NEWT", "Example Co", None)),
        _spans(("OLDT", "S", None, stated - DAY), ("NEWT", "S", stated, None)),
        _runs(("OLDT", START, stop), ("NEWT", first, END)),
    )
    start = out[1].filter(pl.col("symbol") == "NEWT")["start_date"][0]
    assert start == (first if moved else stated)


def test_a_temporary_line_named_by_a_v_is_the_same_security():
    # TORO traded as TOROV in the days before a distribution.
    first, last = date(2025, 6, 2), date(2025, 6, 6)
    out = _reconciled(
        _securities(("S", "TORO", "Toro Corp.", None)),
        _spans(("TOROV", "S", date(2023, 3, 7), last), ("TORO", "S", last + DAY, None)),
        _runs(("TORO", date(2023, 3, 7), END), ("TOROV", first, last)),
    )
    lines = {r["symbol"]: r for r in out[1].iter_rows(named=True)}
    assert lines["TOROV"]["line"] == "when_issued"
    assert lines["TORO"]["start_date"] == date(2023, 3, 7)
