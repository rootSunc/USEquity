from datetime import date

import polars as pl
import pytest
from equitylake_core.write import WriteRejected

from usequity.datasets.securities import FLOOR, Rename, Ticker, build, listing_start
from usequity.datasets.securities.attributes import OLD, from_history, migrate, owes_attributes
from usequity.maintenance.upgrade import migrations
from usequity.market import REGISTRY

SINCE = date(2016, 1, 4)


def test_a_first_interval_starts_on_its_first_bar_only_inside_the_lake():
    firsts = {"NEW": date(2019, 3, 1), "OLD": SINCE, "LATE": date(2021, 1, 4)}
    assert listing_start("NEW", None, firsts.get, SINCE) == (date(2019, 3, 1), "first_bar")
    # Trading when the bars begin: the start is not known.
    assert listing_start("OLD", None, firsts.get, SINCE) == (None, "unknown")
    # A first bar after the interval ended belongs to a later holder.
    assert listing_start("LATE", date(2020, 6, 30), firsts.get, SINCE) == (None, "unknown")
    assert listing_start("NONE", None, firsts.get, SINCE) == (None, "unknown")


def test_build_gives_attributes_status_and_start_basis():
    tickers = [
        Ticker("META", name="Meta Platforms", type="CS", exchange="XNAS", figi="F1"),
        Ticker("IPO", name="Newco", type="CS", exchange="XNYS"),
    ]
    renames = [Rename("FB", "META", date(2022, 6, 9))]
    firsts = {"FB": SINCE, "META": date(2022, 6, 9), "IPO": date(2021, 5, 3)}
    _, rows = build(tickers, renames, first_bar=firsts.get, since=SINCE)
    found = {row["symbol"]: row for row in rows}
    assert found["FB"]["start_date"] is None and found["FB"]["start_basis"] == "unknown"
    assert found["FB"]["status"] == "renamed" and found["FB"]["name"] is None
    assert found["META"]["start_basis"] == "stated" and found["META"]["status"] == "listed"
    assert (found["META"]["name"], found["META"]["exchange"]) == ("Meta Platforms", "XNAS")
    assert (found["IPO"]["start_date"], found["IPO"]["start_basis"]) == (
        date(2021, 5, 3),
        "first_bar",
    )


def test_previous_unknown_starts_keep_their_identifiers():
    previous = [("ZZZ", None, None, "US0000007")]
    _, rows = build([Ticker("ZZZ")], [], previous)
    assert rows[0]["security_id"] == "US0000007"


def test_from_history_dates_placeholders_and_describes_latest_tickers():
    history = pl.DataFrame(
        {
            "symbol": ["FB", "META", "GONE", "IPO"],
            "start_date": [FLOOR, date(2022, 6, 9), FLOOR, FLOOR],
            "end_date": [date(2022, 6, 8), None, date(2019, 5, 1), None],
            "security_id": ["S1", "S1", "S2", "S3"],
            "basis": ["name_change", "name_change", "directory", "directory"],
        }
    )
    securities = pl.DataFrame(
        {
            "security_id": ["S1", "S2", "S3"],
            "symbol": ["META", "GONE", "IPO"],
            "name": ["Meta", "Gone Inc", "Newco"],
            "asset_type": ["CS", "CS", "CS"],
            "exchange": ["XNAS", "XNYS", "XNYS"],
        }
    )
    firsts = {"FB": SINCE, "GONE": SINCE, "IPO": date(2021, 5, 3)}
    out = from_history(history, securities, firsts, SINCE)
    assert out.columns == list(REGISTRY["security_attributes"].columns)
    rows = {row["symbol"]: row for row in out.iter_rows(named=True)}
    assert (rows["FB"]["start_date"], rows["FB"]["status"], rows["FB"]["name"]) == (
        None,
        "renamed",
        None,
    )
    assert (rows["META"]["start_basis"], rows["META"]["status"], rows["META"]["name"]) == (
        "stated",
        "listed",
        "Meta",
    )
    assert (rows["GONE"]["status"], rows["GONE"]["start_basis"]) == ("delisted", "unknown")
    assert rows["IPO"]["start_date"] == date(2021, 5, 3)


def test_migration_replaces_symbol_history(tmp_path):
    from equitylake_core.lake import Lake
    from equitylake_core.spec import Registry

    root = tmp_path / "lake"
    old = Lake.init(root, Registry([*REGISTRY, OLD]))
    with old.write() as write:
        write.put(
            "symbol_history",
            pl.DataFrame(
                {
                    "symbol": ["AAA"],
                    "start_date": [FLOOR],
                    "end_date": [None],
                    "security_id": ["S1"],
                    "basis": ["directory"],
                },
                schema={
                    **dict.fromkeys(OLD.columns, pl.String),
                    "start_date": pl.Date,
                    "end_date": pl.Date,
                },
            ),
        )
        write.put(
            "securities",
            pl.DataFrame({"security_id": ["S1"], "symbol": ["AAA"], "name": ["A Inc"]}),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [SINCE, date(2016, 1, 5)],
                    "symbol": ["ZZZ", "AAA"],
                    "close": [1.0, 2.0],
                }
            ),
        )
        write.empty("symbol_history", ["2026-12-01"])
        write.commit()
    lake = Lake(root, REGISTRY)
    assert owes_attributes(lake)
    assert any(item.id == "security-attributes" and item.needed() for item in migrations(root))
    report = migrate(lake, apply=False)
    assert report == {
        "affected": 1,
        "when_issued_folded": 0,
        "start_basis:first_bar": 1,
        "status:listed": 1,
    }
    assert owes_attributes(lake)
    migrate(lake, apply=True)
    assert not owes_attributes(lake)
    stored = Lake.load(lake, "security_attributes")
    assert stored.select("symbol", "start_date", "name").row(0) == (
        "AAA",
        date(2016, 1, 5),
        "A Inc",
    )


def test_attributes_refuse_one_ticker_for_two_securities(tmp_path):
    from equitylake_core.lake import Lake

    lake = Lake.init(tmp_path / "lake", REGISTRY)
    rows = pl.DataFrame(
        {
            "symbol": ["AAA", "AAA"],
            "start_date": [None, date(2020, 1, 1)],
            "end_date": [None, None],
            "security_id": ["S1", "S2"],
            "start_basis": ["unknown", "stated"],
            "status": ["listed", "listed"],
        },
        schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
    )
    with lake.write() as write:
        write.put("security_attributes", rows)
        with pytest.raises(WriteRejected, match="overlap"):
            write.commit()


def test_refile_moves_actions_filed_under_a_later_ticker():
    from usequity.datasets.corporate_actions import refile

    attributes = pl.DataFrame(
        {
            "symbol": ["SYMC", "NLOK"],
            "start_date": [None, date(2019, 11, 5)],
            "end_date": [date(2019, 11, 4), None],
            "security_id": ["S1", "S1"],
        }
    )
    actions = pl.DataFrame(
        {
            "ex_date": [date(2018, 2, 21), date(2018, 5, 1), date(2018, 5, 1), date(2020, 1, 2)],
            "symbol": ["NLOK", "NLOK", "SYMC", "NLOK"],
            "action_type": ["dividend"] * 4,
            "seq": [1, 1, 1, 1],
            "cash": [0.075, 0.075, 0.075, 0.125],
        }
    )
    out, moved, copies = refile(actions, attributes)
    assert (moved, copies) == (1, 1)
    assert sorted(out.select("ex_date", "symbol").rows()) == [
        (date(2018, 2, 21), "SYMC"),
        (date(2018, 5, 1), "SYMC"),
        (date(2020, 1, 2), "NLOK"),
    ]
    distinct = actions.with_columns(
        cash=pl.when(pl.col("symbol") == "SYMC").then(0.5).otherwise(pl.col("cash"))
    )
    out, moved, copies = refile(distinct, attributes)
    assert (moved, copies) == (2, 0)
    same_day = out.filter(pl.col("ex_date") == date(2018, 5, 1))
    assert same_day["seq"].n_unique() == 2
    assert sorted(same_day["cash"]) == [0.075, 0.5]


@pytest.mark.parametrize("bad", [False, True])
def test_refiling_legacy_actions_is_lossless_or_rolls_back(tmp_path, bad):
    from dataclasses import replace

    from equitylake_core.lake import Lake
    from equitylake_core.spec import Registry

    legacy = replace(REGISTRY["corporate_actions"], rules=())
    registry = Registry([*(s for s in REGISTRY if s.name != legacy.name), legacy, OLD])
    old = Lake.init(tmp_path / "old", registry)
    history = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW"],
            "security_id": ["S1", "S1"],
            "start_date": [FLOOR, date(2020, 1, 2)],
            "end_date": [date(2020, 1, 1), None],
            "basis": ["name_change", "name_change"],
        }
    )
    rows = pl.DataFrame(
        {
            "ex_date": [date(2019, 2, 6)] * 2,
            "symbol": ["NEW", "NEW"],
            "action_type": ["split", "dividend"],
            "kind": ["split", "CD"],
            "split_from": [10.0, None],
            "split_to": [1.0, None],
            "cash": [None, -1.0 if bad else 0.25],
            "source": ["massive", "massive"],
            "seq": [0, 0],
        }
    )
    with old.write() as write:
        write.put("securities", pl.DataFrame({"security_id": ["S1"], "symbol": ["NEW"]}))
        write.put("symbol_history", history)
        write.put(
            "daily_bars", pl.DataFrame({"trade_date": [SINCE], "symbol": ["OLD"], "close": [2.0]})
        )
        assert write.put("corporate_actions", rows) == 2
        write.commit()
    lake = Lake(old.root, REGISTRY)
    before = lake.snapshot()
    assert migrate(lake, apply=False)["actions_refiled"] == 2
    assert lake.snapshot() == before
    if bad:
        with pytest.raises(ValueError, match="migrated actions were rejected"):
            migrate(lake, apply=True)
        assert lake.snapshot() == before and owes_attributes(lake)
        assert old.load("corporate_actions").height == 2
    else:
        migrate(lake, apply=True)
        assert not owes_attributes(lake)
        assert lake.load("corporate_actions").sort("action_type").select(
            "symbol", "action_type", "kind"
        ).rows() == [("OLD", "cash_dividend", "regular"), ("OLD", "reverse_split", "reverse_split")]
