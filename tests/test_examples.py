"""Each example runs on the sample lake."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity.sample import DEAD_ID, build

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _example(name: str):
    path = EXAMPLES / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def lake(tmp_path):
    try:
        return build(tmp_path / "lake")
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_momentum_keeps_a_name_that_later_delists(lake):
    found = _example("momentum").run(lake.root)
    assert DEAD_ID in found["delisted_in_rank"]
    assert found["held"]


def test_earnings_drift_measures_the_reaction_window(lake):
    found = _example("earnings_drift").run(lake.root)
    assert len(found["events"]) == 1
    assert found["events"][0]["symbol"] == "WIN"
    assert found["events"][0]["sessions"] == 3
    assert found["events"][0]["drift"] > 0


def test_delisting_returns_change_the_portfolio(lake):
    found = _example("delisting_returns").run(lake.root)
    assert found["delistings"] == 1
    assert found["symbols"] == ["DEAD"]
    assert found["with"] < found["without"]
