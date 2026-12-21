"""A research snapshot rereads the same rows from the same receipt."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.holds import snapshot_object

from usequity import REGISTRY, USLake
from usequity.cli import main
from usequity.research import freeze, replay
from usequity.upgrade import holds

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
