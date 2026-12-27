"""A research snapshot rereads the same rows from the same receipt."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.holds import snapshot_object

from usequity import REGISTRY, USLake
from usequity.cli import main
from usequity.maintenance.upgrade import holds
from usequity.query.research import freeze, replay

D1, D2, D3 = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)


@pytest.fixture
def lake(tmp_path):
    """One security that traded as OLD, then as NEW from D3, splitting 2:1 that day."""
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    with made.write("seed") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["OLD", "NEW"],
                    "start_date": [D1, D3],
                    "end_date": [D2, None],
                    "security_id": ["S1", "S1"],
                    "basis": ["directory", "directory"],
                }
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D1, D2, D3],
                    "symbol": ["OLD", "OLD", "NEW"],
                    "close": [10.0, 10.0, 5.0],
                    "volume": [100.0, 100.0, 200.0],
                }
            ),
        )
        write.put(
            "adj_factors",
            pl.DataFrame(
                {
                    "ex_date": [D2, D3],
                    "symbol": ["OLD", "NEW"],
                    "price_factor": [1.0, 0.5],
                    "share_factor": [1.0, 0.5],
                    "dividend_factor": [0.9, 1.0],
                    "flags": [[], []],
                },
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.commit()
    return made


def test_the_same_receipt_rereads_the_same_rows(lake, tmp_path):
    frame, receipt = lake.load_with_receipt("daily_bars", adjust="qfq", end=D2)
    frozen = freeze(
        lake,
        tmp_path / "paper",
        ["daily_bars"],
        reads=[{"dataset": "daily_bars", "options": {"adjust": "qfq", "end": D2}}],
    )
    with lake.write("later") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D3],
                    "symbol": ["NEW"],
                    "close": [4.0],
                    "volume": [200.0],
                }
            ),
        )
        write.commit()
    replayed = replay(frozen.path)
    assert len(replayed) == 1
    again, cited = replayed[0]
    assert again.equals(frame)
    assert cited.inputs == receipt.inputs and cited.rules == receipt.rules
    assert snapshot_object(frozen.snapshot) in holds(lake.root).held()
    assert not lake.load_with_receipt("daily_bars", adjust="qfq", end=D2)[1].same_rows(receipt)


def test_a_timestamped_fundamental_receipt_names_the_facts(tmp_path):
    from datetime import UTC, datetime

    lake = USLake.init(tmp_path / "facts", REGISTRY)
    accepted = datetime(2024, 3, 1, 21, 0, tzinfo=UTC)
    filing = {
        "cik": ["0000000001"],
        "accession": ["0000000001-24-000001"],
        "form": ["10-K"],
        "filed": [date(2024, 3, 1)],
        "accepted_at": [accepted],
        "report_date": [date(2023, 12, 31)],
        "items": [None],
        "primary_document": ["a.htm"],
        "is_xbrl": [True],
        "is_inline_xbrl": [True],
        "size": [1],
        "source": ["sec"],
    }
    fact = {
        "cik": ["0000000001"],
        "accession": ["0000000001-24-000001"],
        "taxonomy": ["us-gaap"],
        "concept": ["Revenues"],
        "unit": ["USD"],
        "period_start": [date(2023, 1, 1)],
        "period_end": [date(2023, 12, 31)],
        "days": [365],
        "value": [100.0],
        "fiscal_year": [2023],
        "fiscal_period": ["FY"],
        "form": ["10-K"],
        "filed": [date(2024, 3, 1)],
        "frame": [None],
        "source": ["sec"],
    }
    with lake.write("facts") as write:
        write.put("filings", pl.DataFrame(filing))
        write.put("financial_facts", pl.DataFrame(fact))
        write.commit()
    moment = "2024-03-02T16:00:00-05:00"
    _, first = lake.load_with_receipt("fundamentals", as_of=moment)
    assert "financial_facts" in first.inputs
    fact["value"] = [250.0]
    with lake.write("revise") as write:
        write.put("financial_facts", pl.DataFrame(fact))
        write.commit()
    _, again = lake.load_with_receipt("fundamentals", as_of=moment)
    assert not first.same_rows(again)


def test_cli_create_and_replay(lake, tmp_path, capsys):
    out = tmp_path / "cited"
    assert (
        main(
            [
                "--root",
                str(lake.root),
                "snapshot",
                "create",
                "--dataset",
                "daily_bars",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert f"snapshot {lake.snapshot()}:" in capsys.readouterr().out
    with lake.write("later") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D3],
                    "symbol": ["NEW"],
                    "close": [4.0],
                    "volume": [200.0],
                }
            ),
        )
        write.commit()
    assert main(["--root", str(lake.root), "snapshot", "replay", str(out)]) == 0
    assert "daily_bars" in capsys.readouterr().out


def test_input_revisions_follow_the_actual_availability_and_market_lookups(lake):
    from usequity.query.receipt import read_inputs

    def inputs(dataset, **opts):
        return set(read_inputs(lake, dataset, opts))

    assert inputs("financial_facts") == {"financial_facts"}
    assert inputs("financial_facts", as_of=D1) == {"financial_facts", "filings"}
    assert inputs("insider_owners", as_of=D1) == {"insider_owners", "filings"}
    assert inputs("filing_events", as_of=D1) == {"filing_events"}
    assert inputs("shares_outstanding", as_of=D1) == {"shares_outstanding"}
    assert inputs("filings", symbols=["ABC"]) == {
        "filings",
        "issuers",
        "security_attributes",
        "securities",
    }
    identity = {"returns", "security_attributes"}
    assert inputs("returns") == identity
    assert inputs("returns", universe="listed_etf") == identity | {"securities"}
    assert inputs("returns", universe="liquid") == identity | {"daily_bars", "trading_calendar"}
    assert inputs("returns", universe="market_cap") == identity | {
        "adj_factors",
        "securities",
        "daily_bars",
        "trading_calendar",
        "shares_outstanding",
    }
    adjusted = {"daily_bars", "security_attributes", "adj_factors"}
    for mode in ("qfq", "hfq", "total_return"):
        assert inputs("daily_bars", adjust=mode, universe="liquid") == adjusted | {
            "trading_calendar"
        }


def test_liquid_and_adjusted_receipts_ignore_unrelated_changes_and_replay(lake, tmp_path):
    with lake.write("calendar") as write:
        write.put("trading_calendar", pl.DataFrame({"trade_date": [D1, D2, D3]}))
        write.commit()
    options = {
        "adjust": "qfq",
        "universe": "liquid",
        "columns": ("symbol", "trade_date"),
        "start": D2,
    }

    def read():
        return lake.load_with_receipt("daily_bars", **options)

    before, receipt = read()
    assert before["symbol"].to_list() == ["OLD", "NEW"]
    assert set(receipt.inputs) == {
        "daily_bars",
        "security_attributes",
        "trading_calendar",
        "adj_factors",
    }
    frozen = freeze(
        lake, tmp_path / "pools", [], reads=[{"dataset": "daily_bars", "options": options}]
    )
    assert set(frozen.datasets) == set(receipt.inputs)
    with lake.write("classification") as write:
        write.put(
            "securities",
            pl.DataFrame({"security_id": ["S1"], "symbol": ["NEW"], "asset_type": ["CS"]}),
        )
        write.commit()
    assert receipt.same_rows(read()[1])
    with lake.write("calendar correction") as write:
        write.replace("trading_calendar", pl.DataFrame({"trade_date": [D2, D3]}))
        write.commit()
    after, changed = read()
    assert after["symbol"].to_list() == ["NEW"]
    assert not changed.same_rows(receipt)
    ((saved, replayed),) = replay(frozen.path)
    assert saved.equals(before) and receipt.same_rows(replayed)


def test_replay_diagnoses_incompatible_receipts_before_reading(lake, tmp_path, monkeypatch):
    import json

    from equitylake_core import research as core

    from usequity.query import research

    frozen = freeze(lake, tmp_path / "versions", ["daily_bars"])
    manifest = frozen.path / core.MANIFEST
    original = manifest.read_text()

    def unexpected(*args, **kwargs):
        pytest.fail("an incompatible read reached the lake")

    monkeypatch.setattr(research, "load_with_receipt", unexpected)
    for patch, reason in [
        ({"version": 99}, "receipt version 99"),
        ({"code": {"usequity": "old-build"}}, "package versions.*old-build"),
        ({"macros": "old-sql"}, "SQL macro version"),
        ({"rules": {"daily_bars": 123}}, "derivation rule versions"),
        ({"options": {"where": "display only"}}, "where expression"),
        ({"options": {"unknown": True}}, "unsupported replay option 'unknown'"),
        ({"options": {"snapshot": 7}}, "set snapshot once"),
        ({"snapshot": 0}, "receipt snapshot differs"),
    ]:
        data = json.loads(original)
        data["receipts"][0].update(patch)
        manifest.write_text(json.dumps(data))
        with pytest.raises(ValueError, match=reason):
            replay(frozen.path)
    data = json.loads(original)
    del data["receipts"][0]["version"]
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="receipt version 1.*recorded environment"):
        replay(frozen.path)


def test_non_replayable_options_fail_before_creating_a_freeze(lake, tmp_path):
    out = tmp_path / "invalid"
    with pytest.raises(ValueError, match="in options"):
        freeze(lake, out, [], reads=[{"dataset": "daily_bars", "start": D2}])
    assert not out.exists()
    for opts, reason in [
        ({"where": pl.col("close") > 0}, "where expression"),
        ({"snapshot": 1}, "set snapshot once"),
        ({"unknown": True}, "unsupported replay option"),
        ({"symbols": "NEW"}, "unsupported replay value for 'symbols'"),
    ]:
        with pytest.raises(ValueError, match=reason):
            freeze(lake, out, [], reads=[{"dataset": "daily_bars", "options": opts}])
        assert not out.exists()


def test_receipts_detach_options_and_distinguish_abbreviated_filters(lake):
    symbols = ["NEW"]
    _, receipt = lake.load_with_receipt("daily_bars", symbols=symbols)
    symbols.clear()
    assert receipt.options["symbols"] == ["NEW"]

    def read(symbol):
        words = ["other"] * 15 + [symbol] + ["other"] * 15
        return lake.load_with_receipt("daily_bars", where=pl.col("symbol").is_in(words))

    kept, first = read("NEW")
    missing, second = read("NA")
    assert kept.height == 1 and missing.is_empty()
    assert not first.same_rows(second)
