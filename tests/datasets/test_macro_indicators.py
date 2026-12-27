"""macro_indicators: FRED public CSVs and refreshing them in a lake."""

from __future__ import annotations

from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.cli import main
from usequity.datasets.macro_indicators.fred import parse_series
from usequity.health import Report
from usequity.steps.macro import refresh


def test_parse_series_accepts_both_observation_date_and_legacy_date_headers():
    modern = b"observation_date,VIXCLS\n2026-12-22,14.82\n2026-12-23,.\n2026-12-24,15.5\n"
    df = parse_series(modern, "VIXCLS", "index")
    assert df["obs_date"].to_list() == [date(2026, 12, 22), date(2026, 12, 24)]
    assert df["value"].to_list() == [14.82, 15.5]
    assert set(df["unit"]) == {"index"}

    legacy = b"DATE,DFF\n2026-12-22,4.33\n2026-12-23,N/A\n"
    df_leg = parse_series(legacy, "DFF", "percent")
    assert df_leg["obs_date"].to_list() == [date(2026, 12, 22)]
    assert df_leg["value"].to_list() == [4.33]


def test_parse_series_rejects_mismatched_series_header():
    with pytest.raises(ValueError, match="unexpected FRED CSV header"):
        parse_series(b"observation_date,WRONG\n2026-12-22,15.0\n", "VIXCLS", "index")


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_refresh_fetches_all_series_full_then_incremental_with_lookback(lake):
    calls: list[tuple[str, str | None]] = []

    def transport(url, headers, timeout):
        qs = parse_qs(urlparse(url).query)
        sid = qs["id"][0]
        cosd = qs.get("cosd", [None])[0]
        calls.append((sid, cosd))
        if cosd is None:
            body = f"observation_date,{sid}\n2026-12-16,18.5\n2026-12-17,.\n2026-12-18,19.2\n"
        else:
            body = f"observation_date,{sid}\n2026-12-18,19.4\n2026-12-21,20.1\n"
        return Response(200, body.encode())

    fetcher = Fetcher({"fred": Policy("fred")}, transport=transport, sleep=lambda _: None)
    report = Report()
    refresh(lake, fetcher, report, datetime(2026, 12, 18, 23, tzinfo=UTC))
    assert not report.failures
    assert calls == [("VIXCLS", None), ("BAMLH0A0HYM2", None), ("DFF", None)]
    stored = lake.load("macro_indicators")
    assert stored.height == 6
    assert set(stored["series_id"]) == {"VIXCLS", "BAMLH0A0HYM2", "DFF"}
    assert set(stored["source"]) == {"fred"}

    # Incremental refresh passes cosd = last - 45 days and updates revised values.
    calls.clear()
    report2 = Report()
    refresh(lake, fetcher, report2, datetime(2026, 12, 22, 23, tzinfo=UTC))
    assert not report2.failures
    assert all(cosd == "2026-11-03" for _, cosd in calls)
    vix = lake.load("macro_indicators", where=None)
    vix = vix.filter(vix["series_id"] == "VIXCLS").sort("obs_date")
    assert vix["obs_date"].to_list() == [date(2026, 12, 16), date(2026, 12, 18), date(2026, 12, 21)]
    assert vix["value"].to_list() == [18.5, 19.4, 20.1]

    # A date range selects observations, including the revised value. A CSV
    # cannot tell us which value was published by the 18th.
    through = lake.load("macro_indicators", end="2026-12-18")
    assert through.height == 6
    assert through.filter(through["series_id"] == "VIXCLS")["value"].to_list() == [18.5, 19.4]
    with pytest.raises(ValueError, match="macro_indicators.*as_of"):
        lake.load("macro_indicators", as_of="2026-12-18")
    with pytest.raises(ValueError, match="macro_indicators.*as_of"):
        lake.scan(
            "macro_indicators",
            as_of="2026-12-18T16:00:00-05:00",
            columns=["value"],
            end="2026-12-18",
            snapshot=lake.snapshot(),
        ).collect()


def test_macro_cli_rejects_an_unsupported_cutoff(lake, tmp_path, capsys):
    out = tmp_path / "macro.csv"
    code = main(
        [
            "--root",
            str(lake.root),
            "load",
            "macro_indicators",
            "--as-of",
            "2025-05-01",
            "--out",
            str(out),
        ]
    )
    assert code != 0
    assert "as_of" in capsys.readouterr().err
    assert not out.exists()
