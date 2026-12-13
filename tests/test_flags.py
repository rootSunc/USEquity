"""Flags are a declared vocabulary: a row carrying an undeclared one is refused on write."""

from __future__ import annotations

import importlib
from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets import flags


def _vocabulary(dataset: str) -> dict[str, str]:
    return importlib.import_module(f"usequity.datasets.{dataset}.spec").FLAGS


def test_every_dataset_with_flags_declares_them():
    flagged = [spec for spec in REGISTRY if "flags" in spec.columns]
    assert {spec.name for spec in flagged} == {
        "daily_bars",
        "adj_factors",
        "returns",
        "shares_outstanding",
    }
    for spec in flagged:
        rule = flags.declared(_vocabulary(spec.name))
        assert rule in spec.rules, spec.name


def test_a_flag_needs_a_name_and_a_meaning():
    with pytest.raises(ValueError, match="lower-case"):
        flags.declared({"Odd-One": "x"})
    with pytest.raises(ValueError, match="what it means"):
        flags.declared({"odd": " "})


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_a_row_with_an_undeclared_flag_is_refused(lake):
    def bar(symbol, row_flags):
        return {
            "trade_date": date(2025, 1, 2),
            "symbol": symbol,
            "open": 10.0,
            "high": 11.0,
            "low": 9.0,
            "close": 10.5,
            "volume": 100.0,
            "vwap": 10.2,
            "trades": 3,
            "source": "test",
            "flags": row_flags,
        }

    rows = pl.DataFrame(
        [
            bar("A", []),
            bar("B", ["cross_source_divergence"]),
            bar("C", ["cross_source_divergence", "spin_off_guessed"]),
            bar("D", ["cross_source_divergence", "made_up"]),
        ],
        schema_overrides={"flags": pl.List(pl.String)},
    )
    with lake.write("test") as write:
        accepted = write.put("daily_bars", rows)
        write.commit()
    assert accepted == 3
    assert lake.load("daily_bars")["symbol"].to_list() == ["A", "B", "C"]
