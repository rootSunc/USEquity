"""short_volume and short_interest: FINRA's daily files and its short interest API."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets.short_interest import finra as interest
from usequity.datasets.short_volume import finra as volume
from usequity.health import Report
from usequity.steps import calendar, short

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "finra"


def test_facility_files_sum_to_one_row_a_ticker():
    day = date(2017, 3, 1)
    rows = [
        volume.parse_short_volume(f"20170301|AAA|10|1|100|{market}\n".encode())
        for market in ("Q", "N", "Q,B")
    ]
    found = volume.combine(rows)
    assert found.row(0, named=True) == {
        "trade_date": day,
        "symbol": "AAA",
        "short_volume": 30.0,
        "short_exempt_volume": 3.0,
        "total_volume": 300.0,
        "markets": "B,N,Q",
    }
    assert volume.files(day) == volume.FACILITIES
    assert volume.files(date(2018, 8, 1)) == ("CNMS",)


def test_short_interest_is_posted_by_the_tenth_session_after():
    sessions = [date(2026, 12, day) for day in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16)]
    assert short.published(date(2026, 11, 30), sessions) == date(2026, 12, 14)


@pytest.fixture
def lake(tmp_path):
    try:
        found = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    calendar.commit(found, date(2026, 12, 18))
    return found


def test_short_volume_reads_each_session_once_and_waits_for_a_missing_file(
    lake, monkeypatch, exclude_period
):
    monkeypatch.setattr(short, "FIRST_DAY", date(2026, 11, 30))
    asked: list[str] = []
    body = (FIXTURES / "CNMSshvol20261217.txt").read_bytes()

    def transport(url, headers, timeout):
        asked.append(url)
        name = url.rsplit("/", 1)[-1]
        day = name[-12:-4]
        # Files from 2026-12-04 to 12-17; none before, and 12-18's not posted yet.
        if name.startswith("CNMS") and "20261204" <= day <= "20261217":
            return Response(200, body.replace(b"20261217", day.encode()))
        return Response(403, b"<Error>AccessDenied</Error>")

    fetcher = Fetcher({"finra": Policy("finra")}, transport=transport, sleep=lambda _: None)
    report = Report()
    now = datetime(2026, 12, 18, 23, tzinfo=UTC)
    with exclude_period(lake, "short_volume", date(2026, 12, 17)):
        short.refresh_volume(lake, fetcher, Report(), now, limit=1)
        # Request only the marked day and the following one.
        monkeypatch.setattr(short, "FIRST_DAY", date(2026, 12, 17))
        short.refresh_volume(lake, fetcher, Report(), now)
        assert asked and all("20261217" not in url for url in asked)
        monkeypatch.setattr(short, "FIRST_DAY", date(2026, 11, 30))
    short.refresh_volume(lake, fetcher, report, now)
    stored = lake.load("short_volume", start=date(2026, 12, 16))
    assert stored.group_by("trade_date").len().sort("trade_date").rows() == [
        (date(2026, 12, 16), 3),
        (date(2026, 12, 17), 3),
    ]
    assert any(note == "short volume: 10 session(s) read" for note in report.notes)
    assert set(stored["origin"]) == {"consolidated"}
    # 2026-12-18 has no file yet: asked again next run, the others are not.
    assert any("no file yet for 1 session(s), from 2026-12-18" in n for n in report.notes)
    assert any("no file for" in note and "2026-11-30" in note for note in report.notes)
    asked.clear()
    short.refresh_volume(lake, fetcher, Report(), now)
    # Only the session without a file is asked again; the old ones without one were given up.
    assert [url.rsplit("/", 1)[-1] for url in asked] == ["CNMSshvol20261218.txt"]
    assert lake.load("short_volume", start=date(2026, 11, 30), end=date(2026, 12, 3)).is_empty()


def test_a_refusing_finra_answers_no_session(lake, monkeypatch):
    from usequity import cli
    from usequity.steps import run

    monkeypatch.setattr(short, "FIRST_DAY", date(2026, 11, 2))
    refuse = Fetcher(
        {"finra": Policy("finra")},
        transport=lambda url, headers, timeout: Response(403, b""),
        sleep=lambda _: None,
    )
    report = Report()
    outcome = run._reported(
        lambda: short.refresh_volume(lake, refuse, report, datetime(2026, 12, 18, 23, tzinfo=UTC)),
        report,
    )()
    assert outcome.status == "failed" and cli._print_report(report) == 3
    assert report.failures and "answered no file" in report.failures[0]
    assert not short._done(lake, "short_volume")


def test_short_interest_reads_every_page_and_rereads_the_latest(lake, exclude_period):
    page = json.loads((FIXTURES / "short_interest.json").read_text())
    asked: list[tuple[str, int]] = []

    def transport(url, headers, timeout, body=None):
        if url == interest.PARTITIONS_URL:
            parts = [{"partitions": ["2026-11-13"]}, {"partitions": ["2026-11-30"]}]
            return Response(200, json.dumps({"availablePartitions": parts}).encode())
        wanted = json.loads(body)
        day = wanted["compareFilters"][0]["fieldValue"]
        asked.append((day, wanted["offset"]))
        rows = [dict(item, settlementDate=day) for item in page]
        if wanted["offset"] == 0:
            # A full first page, so the walk asks for the next.
            filler = [dict(rows[0], symbolCode=f"F{n}") for n in range(interest.PAGE - len(rows))]
            rows = rows + filler
        return Response(200, json.dumps(rows).encode())

    fetcher = Fetcher({"finra": Policy("finra")}, transport=transport, sleep=lambda _: None)
    report = Report()
    with exclude_period(lake, "short_interest", date(2026, 11, 13)):
        short.refresh_interest(lake, fetcher, report)
        assert not asked
    short.refresh_interest(lake, fetcher, report)
    assert not report.failures, report.failures
    assert asked == [
        ("2026-11-13", 0),
        ("2026-11-13", 5000),
        ("2026-11-30", 0),
        ("2026-11-30", 5000),
    ]
    stored = lake.load("short_interest", start=date(2026, 11, 30))
    assert stored.height == interest.PAGE
    brk = stored.filter(pl.col("symbol") == "BRK.B").row(0, named=True)
    assert brk["revised"] and brk["split"] and brk["published"] == date(2026, 12, 14)
    assert (
        lake.load("short_interest", as_of="2026-12-13")
        .filter(pl.col("settlement_date") == date(2026, 11, 30))
        .is_empty()
    )
    asked.clear()
    short.refresh_interest(lake, fetcher, Report())
    # Both dates are read; only the latest two are asked again.
    assert {day for day, _ in asked} == {"2026-11-13", "2026-11-30"}


def test_short_volume_keeps_distinct_case_sensitive_symbols():
    rows = volume.parse_short_volume(
        b"20261221|TpC|1|0|5|N\n20261221|TPC|2|0|7|Q\n20261221|BRK/B|3|0|9|B\n"
    )
    assert rows["symbol"].to_list() == ["TpC", "TPC", "BRK.B"]


@pytest.mark.parametrize(
    "problem", ["late", "server", "empty", "wrong_day", "truncated", "duplicate"]
)
def test_short_volume_partial_batch_stays_due_until_the_file_is_complete(
    lake, monkeypatch, problem
):
    from usequity import cli
    from usequity.steps import run

    start, end = date(2026, 12, 17), date(2026, 12, 18)
    monkeypatch.setattr(short, "FIRST_DAY", start)
    body = (FIXTURES / "CNMSshvol20261217.txt").read_bytes()
    complete = body.replace(b"20261217", b"20261218")
    answers = {
        "late": Response(403, b""),
        "server": Response(500, b""),
        "empty": Response(200, b""),
        "wrong_day": Response(200, body),
        "truncated": Response(200, complete.rstrip()[:-1]),
        "duplicate": Response(200, complete.replace(b"ZYXI", b"AAPL")),
    }
    asked = []

    def transport(url, headers, timeout):
        asked.append(url)
        return Response(200, body) if "20261217" in url else answers[problem]

    fetcher = Fetcher({"finra": Policy("finra")}, transport=transport, sleep=lambda _: None)

    def refresh(report):
        return run._reported(
            lambda: short.refresh_volume(
                lake, fetcher, report, datetime(2026, 12, 18, 23, tzinfo=UTC)
            ),
            report,
        )()

    report = Report(missing=[end])
    outcome = refresh(report)
    assert outcome.status == "degraded" and outcome.reason == "missing_sessions"
    assert str(end) in outcome.detail and report.missing == [end]
    assert outcome.snapshots and cli._print_report(report) == 2
    assert short._done(lake, "short_volume") == {str(start)}
    answers[problem] = Response(200, complete)
    asked.clear()
    assert refresh(Report()).status == "success"
    assert len(asked) == 1 and "20261218" in asked[0]
    assert short._done(lake, "short_volume") == {str(start), str(end)}


@pytest.mark.parametrize("with_rows", [True, False])
def test_zero_count_answers_one_facility_only(lake, monkeypatch, with_rows):
    day = date(2016, 8, 17)
    monkeypatch.setattr(short, "FIRST_DAY", day)
    monkeypatch.setattr(short, "_sessions", lambda lake: [day])
    header = b"Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"

    def transport(url, headers, timeout):
        name = url.rsplit("/", 1)[1][:4]
        if name == "FNSQ" and with_rows:
            return Response(200, header + b"20160817|TpC|1|0|3|Q\n20160817|TPC|2|0|4|Q\n2\n")
        if name in volume.REQUIRED:
            return Response(200, header + b"0\n")
        return Response(403, b"")

    fetcher = Fetcher({"finra": Policy("finra")}, transport=transport, sleep=lambda _: None)
    report = Report()
    short.refresh_volume(lake, fetcher, report, datetime(2016, 8, 18, 12, tzinfo=UTC))
    assert not report.failures
    if with_rows:
        assert not report.missing and short._done(lake, "short_volume") == {str(day)}
        assert lake.load("short_volume").sort("symbol").select("symbol", "short_volume").rows() == [
            ("TPC", 2.0),
            ("TpC", 1.0),
        ]
    else:
        assert report.missing == [day] and not short._done(lake, "short_volume")
