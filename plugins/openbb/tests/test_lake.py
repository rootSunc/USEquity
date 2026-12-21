"""The OpenBB reader returns the sample lake's stored bars."""

from __future__ import annotations

import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from openbb_usequity.lake import historical

from usequity.sample import SESSIONS, build


def test_historical_reads_the_sample_lake(tmp_path):
    try:
        build(tmp_path / "lake")
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    rows = historical("WIN", start=SESSIONS[0], end=SESSIONS[2], root=tmp_path / "lake")
    assert [row["date"] for row in rows] == list(SESSIONS[:3])
    assert all(row["symbol"] == "WIN" and row["close"] > 0 for row in rows)
