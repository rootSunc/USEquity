"""SEC: issuers, filings and facts from EDGAR's answers, and fundamentals derived from them."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.raw import RawArchive
from equitylake_core.read import latest
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets import fundamentals
from usequity.datasets.filings import sec as filings_sec
from usequity.datasets.financial_facts import sec as facts_sec
from usequity.maintenance import sec_snapshot
from usequity.query import sql
from usequity.sources import sec
from usequity.steps import sec as sec_step
from usequity.steps.run import update

CIK = "0000320193"
OTHER = "0000789019"


def _fact(start, end, val, accn, filed, form="10-Q", fy=2025, fp="Q1"):
    fact = {"end": end, "val": val, "accn": accn, "fy": fy, "fp": fp, "form": form, "filed": filed}
    if start:
        fact["start"] = start
    return fact


def companyfacts(cik=CIK, extra=()):
    revenue = [
        _fact("2024-09-29", "2024-12-28", 100, "A-Q1", "2025-01-31"),
        _fact("2024-09-29", "2025-03-29", 190, "A-Q2", "2025-05-02", fp="Q2"),
        _fact("2024-09-29", "2025-06-28", 300, "A-Q3", "2025-08-01", fp="Q3"),
        _fact("2024-09-29", "2025-09-27", 420, "A-K", "2025-10-31", form="10-K", fp="FY"),
        *extra,
    ]
    return json.dumps(
        {
            "cik": int(cik),
            "entityName": "Apple Inc.",
            "facts": {
                "us-gaap": {
                    "Revenues": {"units": {"USD": revenue}},
                    # Ranked lower: never used where Revenues is.
                    "SalesRevenueNet": {
                        "units": {
                            "USD": [_fact("2024-09-29", "2024-12-28", 1, "A-Q1", "2025-01-31")]
                        }
                    },
                    "Assets": {
                        "units": {"USD": [_fact(None, "2025-09-27", 900, "A-K", "2025-10-31")]}
                    },
                    "EarningsPerShareBasic": {
                        "units": {
                            "USD/shares": [
                                _fact("2024-09-29", "2025-06-28", 3.0, "A-Q3", "2025-08-01"),
                                _fact("2024-09-29", "2025-09-27", 4.0, "A-K", "2025-10-31"),
                            ]
                        }
                    },
                },
                "dei": {
                    "EntityCommonStockSharesOutstanding": {
                        "units": {"shares": [_fact(None, "2025-10-17", 15e9, "A-K", "2025-10-31")]}
                    }
                },
            },
        }
    ).encode()


def submissions(cik=CIK, accessions=(("A-K", "10-K", "2025-10-31"),), older=()):
    recent = {
        "accessionNumber": [a for a, _, _ in accessions],
        "form": [f for _, f, _ in accessions],
        "filingDate": [d for _, _, d in accessions],
        "acceptanceDateTime": [f"{d}T13:05:15.000Z" for _, _, d in accessions],
        "reportDate": ["" for _ in accessions],
        "items": ["" for _ in accessions],
        "primaryDocument": ["doc.htm" for _ in accessions],
        "isXBRL": [1 for _ in accessions],
        "isInlineXBRL": [0 for _ in accessions],
        "size": [1000 for _ in accessions],
    }
    return json.dumps(
        {
            "cik": cik,
            "name": "Apple Inc.",
            "entityType": "operating",
            "sic": "3571",
            "fiscalYearEnd": "0927",
            "tickers": ["AAPL"],
            "exchanges": ["Nasdaq"],
            "filings": {"recent": recent, "files": [{"name": name} for name in older]},
        }
    ).encode()


INDEX = b"""Description: Daily Index of EDGAR Dissemination Feed by Form Type

Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
10-Q             Apple Inc.                                                    320193      20251103    edgar/data/320193/A-Q4.txt
SCHEDULE 13G/A   Apple Inc.                                                    320193      20251103    edgar/data/320193/A-13G.txt
4                Someone Else                                                  1234567     20251103    edgar/data/1234567/X-4.txt
"""


def test_companyfacts_are_one_row_per_fact_per_filing():
    facts = facts_sec.parse_companyfacts(companyfacts())
    assert facts.height == 9
    balance = facts.filter(pl.col("concept") == "Assets").row(0, named=True)
    assert balance["period_start"] is None and balance["days"] == 0
    year = facts.filter((pl.col("concept") == "Revenues") & (pl.col("form") == "10-K")).row(
        0, named=True
    )
    assert year["days"] == 364 and year["value"] == 420 and year["cik"] == CIK


def test_submissions_give_the_issuer_and_utc_acceptance():
    issuer, filings, older = filings_sec.parse_submissions(submissions(older=("CIK-001.json",)))
    assert issuer["cik"] == CIK and issuer["fiscal_year_end"] == "0927"
    assert older == ["CIK-001.json"]
    row = filings.row(0, named=True)
    assert row["accepted_at"] == datetime(2025, 10, 31, 13, 5, 15, tzinfo=UTC)
    assert row["is_xbrl"] is True and row["items"] is None


def test_the_daily_index_keeps_forms_with_spaces():
    assert filings_sec.parse_daily_index(INDEX) == [
        ("10-Q", CIK, "A-Q4"),
        ("SCHEDULE 13G/A", CIK, "A-13G"),
        ("4", "0001234567", "X-4"),
    ]


def test_quarters_reported_only_cumulatively_are_differenced():
    rows = fundamentals.derive(facts_sec.parse_companyfacts(companyfacts()))
    revenue = rows.filter(pl.col("item") == "revenue").sort("period_end", "days")
    quarters = revenue.filter(pl.col("days") < 100)
    assert quarters.select("period_end", "value", "derived").rows() == [
        (date(2024, 12, 28), 100.0, False),
        (date(2025, 3, 29), 90.0, True),
        (date(2025, 6, 28), 110.0, True),
        (date(2025, 9, 27), 120.0, True),
    ]
    assert quarters["concept"].unique().to_list() == ["Revenues"]
    # A per-share item is never differenced.
    eps = rows.filter(pl.col("item") == "eps_basic")
    assert eps["days"].to_list() == [364]
    assert rows.filter(pl.col("item") == "assets")["days"].to_list() == [0]


def test_a_restated_period_is_known_only_from_its_filing():
    restated = _fact("2024-09-29", "2024-12-28", 105, "A-Q1-2026", "2026-01-30", fy=2026)
    rows = fundamentals.derive(facts_sec.parse_companyfacts(companyfacts(extra=(restated,))))
    q1 = rows.filter((pl.col("item") == "revenue") & (pl.col("period_end") == date(2024, 12, 28)))
    assert _latest(q1, date(2025, 6, 1))["value"].to_list() == [100.0]
    assert _latest(q1)["value"].to_list() == [105.0]


def _latest(rows: pl.DataFrame, as_of: date | None = None) -> pl.DataFrame:
    """Per issuer, item and period, the figure of the latest filing filed by *as_of*."""
    if as_of is not None:
        rows = rows.filter(pl.col("filed") <= as_of)
    return latest(rows.sort("accession").lazy(), fundamentals.SPEC, "filed").collect()


def test_timestamp_queries_use_acceptance_and_do_not_borrow_a_later_restatement(lake, tmp_path):
    from usequity.cli import main

    restated = _fact("2024-09-29", "2024-12-28", 110, "A-RESTATED", "2025-05-02")
    unknown_time = _fact("2024-09-29", "2025-03-29", 250, "A-UNKNOWN", "2025-05-02")
    _, filings, _ = filings_sec.parse_submissions(
        submissions(
            accessions=(
                ("A-Q1", "10-Q", "2025-01-31"),
                ("A-Q2", "10-Q", "2025-05-02"),
                ("A-RESTATED", "10-Q/A", "2025-05-02"),
            )
        )
    )
    filings = filings.with_columns(
        pl.when(pl.col("accession") == "A-RESTATED")
        .then(datetime(2025, 5, 2, 21, tzinfo=UTC))
        .otherwise(pl.col("accepted_at"))
        .alias("accepted_at")
    )
    facts = facts_sec.parse_companyfacts(companyfacts(extra=(restated, unknown_time)))
    with lake.write("same-day-vintages") as write:
        write.put("filings", filings)
        write.put("financial_facts", facts)
        write.put("fundamentals", fundamentals.derive(facts))
        version = write.commit().snapshot

    during = "2025-05-02T16:00:00-04:00"
    evening = datetime(2025, 5, 2, 21, tzinfo=UTC)
    assert set(lake.load("filings", as_of=during)["accession"]) == {"A-Q1", "A-Q2"}
    assert set(lake.load("financial_facts", as_of=during)["accession"]) == {"A-Q1", "A-Q2"}
    assert "A-RESTATED" in lake.load("financial_facts", as_of=evening)["accession"]

    for cutoff in (during, evening):
        rows = lake.load(
            "fundamentals",
            as_of=cutoff,
            snapshot=version,
            start="2025-03-01",
            end="2025-03-31",
            columns=["accession", "value"],
            where=pl.col("item") == "revenue",
        )
        assert rows.rows() == [("A-Q2", 90.0)]
    # A fact whose filing `filings` lacks has no known acceptance: never known as of a
    # moment, still read without one.
    assert "A-UNKNOWN" not in lake.load("financial_facts", as_of="2030-01-01")["accession"]
    assert "A-UNKNOWN" in lake.load("financial_facts")["accession"]
    assert lake.load("fundamentals", as_of="2024-01-01T00:00:00Z").is_empty()
    with pytest.raises(ValueError, match="time zone"):
        lake.load("filings", as_of="2025-05-02T16:00:00")

    path = tmp_path / "filings.parquet"
    assert (
        main(["--root", str(lake.root), "load", "filings", "--as-of", during, "--out", str(path)])
        == 0
    )
    assert set(pl.read_parquet(path)["accession"]) == {"A-Q1", "A-Q2"}


def test_reported_future_period_is_not_a_historical_fundamental():
    future = _fact("2025-09-28", "2025-12-27", 777, "A-FUTURE", "2025-10-31")
    same_day = _fact("2025-09-28", "2025-12-27", 105, "A-DEC", "2025-12-27")
    facts = facts_sec.parse_companyfacts(companyfacts(extra=(future, same_day)))
    assert "A-FUTURE" in facts["accession"]
    rows = fundamentals.derive(facts)
    reported = rows.filter(pl.col("period_end") == date(2025, 12, 27))
    assert reported.select("accession", "value").rows() == [("A-DEC", 105.0)]


# The fake issuer serves only A-Q4 on the daily index. Keep the parser's
# multi-form fixture separate from the end-to-end reconciliation fixture.
DAILY_INDEX = b"".join(row for row in INDEX.splitlines(keepends=True) if b"A-13G" not in row)


class Edgar:
    """A fake EDGAR: index days, submissions, facts and the ticker list."""

    def __init__(self):
        self.asked: list[str] = []

    def transport(self, url, headers, timeout):
        assert headers["User-Agent"] == "test app test@example.com"
        self.asked.append(url)
        if url.endswith("company_tickers_exchange.json"):
            body = {
                "fields": ["cik", "name", "ticker", "exchange"],
                "data": [[320193, "Apple", "AAPL", "Nasdaq"]],
            }
            return Response(200, json.dumps(body).encode())
        if "form.20251103.idx" in url:
            return Response(200, DAILY_INDEX)
        if "form.20251031.idx" in url:
            row = f"{'10-K':17}Apple Inc.    320193    20251031    edgar/data/320193/A-K.txt\n"
            return Response(200, INDEX.split(b"10-Q ")[0] + row.encode())
        if "/daily-index/" in url:
            return Response(404, b"")
        if "financial-statement-notes" in url:
            # The Notes data sets listing, with no package on it.
            return Response(200, b"<html></html>")
        if (
            "insider-transactions-data-sets" in url
            or "form-13f-data-sets" in url
            or "fails-deliver-data" in url
        ):
            # The insider transactions data sets listing, with no quarter on it.
            return Response(200, b"<html></html>")
        if url.endswith(f"submissions/CIK{CIK}.json"):
            return Response(
                200,
                submissions(
                    accessions=(("A-K", "10-K", "2025-10-31"), ("A-Q4", "10-Q", "2025-11-03"))
                ),
            )
        if url.endswith(f"companyfacts/CIK{CIK}.json"):
            later = _fact("2025-06-29", "2025-09-27", 130, "A-Q4", "2025-11-03", fp="Q4")
            return Response(200, companyfacts(extra=(later,)))
        return Response(404, b"")

    def fetcher(self, root):
        policy = Policy("sec", headers={"User-Agent": "test app test@example.com"})
        return Fetcher(
            {"sec": policy},
            archive=RawArchive(root),
            transport=self.transport,
            sleep=lambda seconds: None,
        )

    def download(self, policy, url, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w") as archive:
            if url.endswith("submissions.zip"):
                archive.writestr(
                    f"CIK{CIK}.json", submissions(older=(f"CIK{CIK}-submissions-001.json",))
                )
                # The quarters companyfacts cites are filings too: a fact is known from its filing.
                older = json.loads(
                    submissions(
                        accessions=(
                            ("A-OLD", "10-K", "2010-10-27"),
                            ("A-Q1", "10-Q", "2025-01-31"),
                            ("A-Q2", "10-Q", "2025-05-02"),
                            ("A-Q3", "10-Q", "2025-08-01"),
                        )
                    )
                )
                archive.writestr(
                    f"CIK{CIK}-submissions-001.json", json.dumps(older["filings"]["recent"])
                )
                archive.writestr(f"CIK{OTHER}.json", submissions(cik=OTHER))
            else:
                archive.writestr(f"CIK{CIK}.json", companyfacts())
                archive.writestr(f"CIK{OTHER}.json", companyfacts(cik=OTHER))
        return target.stat().st_size


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_a_fill_then_a_day_brings_everything_up_to_date(lake, monkeypatch):
    edgar = Edgar()
    monkeypatch.setattr(sec, "download", edgar.download)
    monkeypatch.setattr("usequity.steps.sec.BY_ISSUER", 0)  # one issuer, read from the bulk files
    fetcher = edgar.fetcher(lake.root)
    update(lake, now=datetime(2025, 11, 4, 12, tzinfo=UTC), fetcher=fetcher, identity=False)
    # Only followed issuers: Apple is on SEC's ticker list, the other CIK is not.
    assert lake.load("issuers")["cik"].to_list() == [CIK]
    stored = lake.load("filings").sort("filed")
    assert stored["accession"].to_list() == ["A-OLD", "A-Q1", "A-Q2", "A-Q3", "A-K", "A-Q4"]
    assert not (lake.root / "staging" / "sec" / "companyfacts.zip").exists()
    facts = lake.load("financial_facts")
    assert "A-Q4" in facts["accession"].to_list()
    # Per-issuer answers are not archived; the index and the ticker list are.
    kept = {entry["key"] for entry in RawArchive(lake.root).entries("sec")}
    assert "company_tickers_exchange" in kept and "form-index/20251103" in kept
    assert not [key for key in kept if key.startswith(("submissions/", "companyfacts/"))]
    q = lake.load("fundamentals", symbols=["AAPL"]).filter(
        (pl.col("item") == "revenue") & (pl.col("days") < 100)
    )
    assert q.sort("period_end")["value"].to_list() == [100.0, 90.0, 110.0, 130.0]
    earlier = lake.load("fundamentals", symbols=["AAPL"], as_of="2025-09-01")
    assert earlier.filter(pl.col("item") == "revenue")["period_end"].max() == date(2025, 6, 28)
    assert lake.load("filings", symbols=["AAPL"], as_of="2025-10-31")[
        "accession"
    ].sort().to_list() == ["A-K", "A-OLD", "A-Q1", "A-Q2", "A-Q3"]
    again = update(lake, now=datetime(2025, 11, 4, 12, tzinfo=UTC), fetcher=fetcher, identity=False)
    assert not [c for c in again.commits if set(c.rows) & {"filings", "financial_facts"}]


def test_a_fill_keeps_an_issuer_no_longer_followed_whose_filings_stay(lake):
    edgar = Edgar()
    fetcher = edgar.fetcher(lake.root)
    sec_step.fill(lake, fetcher, {CIK, OTHER}, include_facts=False, download=edgar.download)
    assert OTHER in lake.load("filings")["cik"].to_list()
    # OTHER is no longer followed; its filings stay, so its issuer row does too.
    sec_step.fill(lake, fetcher, {CIK}, include_facts=False, download=edgar.download)
    assert sorted(lake.load("issuers")["cik"].to_list()) == [CIK, OTHER]


def test_without_a_contact_sec_is_not_asked(lake):
    report = update(
        lake,
        now=datetime(2025, 11, 4, 12, tzinfo=UTC),
        fetcher=Fetcher({}, transport=lambda *a: Response(500, b"")),
        identity=False,
    )
    assert any(note.startswith("filings: no primary source") for note in report.notes)


def test_filings_fill_without_the_facts_role_and_facts_catch_up_when_enabled(lake):
    from usequity.market import BUILT_IN_ROLES
    from usequity.roles import resolve
    from usequity.steps import sec as sec_lake

    edgar = Edgar()
    moment = datetime(2025, 11, 4, 12, tzinfo=UTC)
    disabled = {name: "no" for name in ("alpaca", "massive", "openfigi")}
    roles = resolve(
        BUILT_IN_ROLES,
        {**disabled, "sec": ""},
        {"datasets": {"financial_facts": {"primary": False}}},
    )
    report = update(lake, now=moment, roles=roles, fetcher=edgar.fetcher(lake.root), identity=False)
    assert not report.failures
    assert lake.load("filings").height == 2
    assert not any("companyfacts/" in url for url in edgar.asked)
    assert sec_lake.last_indexed(lake) == date(2025, 11, 3)
    assert sec_lake.last_indexed(lake, include_facts=True) is None

    report = update(lake, now=moment, fetcher=edgar.fetcher(lake.root), identity=False)
    assert not report.failures
    assert lake.load("financial_facts").height > 0
    assert sec_lake.last_indexed(lake, include_facts=True) == date(2025, 11, 3)


def test_a_few_issuers_are_filled_by_asking_for_each(lake):
    edgar = Edgar()
    (lake.root / "lake.toml").write_text(
        '[sec]\nscope = "watchlist"\n\n[watchlist]\nsymbols = ["AAPL"]\n'
    )
    update(
        lake,
        now=datetime(2025, 11, 4, 12, tzinfo=UTC),
        fetcher=edgar.fetcher(lake.root),
        identity=False,
    )
    assert not any("zip" in url for url in edgar.asked)
    assert lake.load("issuers")["cik"].to_list() == [CIK]
    assert sorted(lake.load("filings")["accession"].to_list()) == ["A-K", "A-Q4"]
    assert lake.load("fundamentals", symbols=["AAPL"]).height > 0
    asked = len(edgar.asked)
    update(
        lake,
        now=datetime(2025, 11, 4, 13, tzinfo=UTC),
        fetcher=edgar.fetcher(lake.root),
        identity=False,
    )
    # Refreshed today already: no issuer is asked again.
    assert [u for u in edgar.asked[asked:] if "submissions" in u or "companyfacts" in u] == []


def _indexed_lake(lake, through):
    with lake.write("seed") as write:
        write.complete("filings", [through.isoformat()])
        write.commit()


class Days(Edgar):
    """EDGAR whose daily indexes are given per day: an answer, or a status."""

    def __init__(self, days):
        super().__init__()
        self.days = days

    def transport(self, url, headers, timeout):
        for day, answer in self.days.items():
            if url.endswith((f"form.{day:%Y%m%d}.idx", f"index.{day:%Y%m%d}.json")):
                self.asked.append(url)
                return answer if isinstance(answer, Response) else Response(200, answer)
        return super().transport(url, headers, timeout)


def test_a_day_that_cannot_be_finished_is_where_the_next_run_starts(lake):
    from usequity.steps import sec as sec_lake

    _indexed_lake(lake, date(2025, 10, 30))
    edgar = Days(
        {
            date(2025, 10, 31): DAILY_INDEX.replace(b"20251103", b"20251031"),
            date(2025, 11, 3): Response(503, b""),
        }
    )
    fetcher = edgar.fetcher(lake.root)
    days = sec_lake.days_to_refresh(sec_lake.last_indexed(lake), date(2025, 11, 4))
    assert days == [date(2025, 10, 31), date(2025, 11, 1), date(2025, 11, 2), date(2025, 11, 3)]
    report = sec_lake.refresh(lake, fetcher, {CIK}, days, now=datetime(2025, 11, 4, 12, tzinfo=UTC))
    # The weekend had no index and is done; Monday failed and is not.
    assert sec_lake.last_indexed(lake) == date(2025, 11, 2)
    assert any("2025-11-03" in note for note in report.notes)


def test_a_derivation_failure_keeps_the_facts_and_index_day_unpublished(lake, monkeypatch):
    from usequity.steps import sec as sec_lake

    day = date(2025, 11, 3)
    previous = date(2025, 11, 2)
    _indexed_lake(lake, previous)
    edgar = Edgar()

    def fail(*args, **kwargs):
        raise RuntimeError("derive failed")

    with monkeypatch.context() as broken:
        broken.setattr(sec_lake, "_derive_for", fail)
        with pytest.raises(RuntimeError, match="derive failed"):
            sec_lake.refresh(lake, edgar.fetcher(lake.root), {CIK}, [day])
    assert sec_lake.last_indexed(lake) == previous
    assert lake.load("financial_facts").is_empty()

    report = sec_lake.refresh(lake, edgar.fetcher(lake.root), {CIK}, [day])
    assert sec_lake.last_indexed(lake) == day
    assert len(report.commits) == 1
    assert {"filings", "financial_facts", "fundamentals"} <= report.commits[0].rows.keys()


def test_an_index_not_out_yet_is_not_taken_for_a_holiday(lake):
    from usequity.steps import sec as sec_lake

    _indexed_lake(lake, date(2025, 11, 2))
    edgar = Days({date(2025, 11, 3): Response(403, b"")})
    early = datetime(2025, 11, 4, 2, 0, tzinfo=UTC)  # an hour before EDGAR publishes the 3rd
    report = sec_lake.refresh(lake, edgar.fetcher(lake.root), {CIK}, [date(2025, 11, 3)], now=early)
    assert sec_lake.last_indexed(lake) == date(2025, 11, 2)
    assert report.notes == ["sec 2025-11-03: index not published yet"]
    later = datetime(2025, 11, 4, 7, 0, tzinfo=UTC)
    report = sec_lake.refresh(lake, edgar.fetcher(lake.root), {CIK}, [date(2025, 11, 3)], now=later)
    assert "date remains open" in report.blocked
    assert sec_lake.last_indexed(lake) == date(2025, 11, 2)


def test_a_missing_index_on_a_federal_holiday_can_be_closed(lake):
    from usequity.steps import sec as sec_lake

    holiday = date(2025, 11, 11)
    edgar = Days({holiday: Response(403, b"")})
    report = sec_lake.refresh(
        lake, edgar.fetcher(lake.root), {CIK}, [holiday], now=datetime(2025, 11, 12, 7, tzinfo=UTC)
    )
    assert report.blocked is None
    assert sec_lake.last_indexed(lake) == holiday


def test_edgar_christmas_closure_does_not_skip_the_next_index_or_close_the_exchange(lake):
    from usequity.calendar import edgar_open, sessions
    from usequity.steps import sec as daily

    eve, monday = date(2026, 12, 24), date(2026, 12, 28)
    assert sessions(eve, eve)[0].early_close
    assert not edgar_open(eve) and edgar_open(monday)
    previous = date(2026, 12, 23)
    _indexed_lake(lake, previous)
    days = daily.days_to_refresh(previous, date(2026, 12, 29))
    edgar = Days({day: Response(403, b"") for day in days})
    client = edgar.fetcher(lake.root)
    early = daily.refresh(lake, client, {CIK}, days, now=datetime(2026, 12, 25, 5, tzinfo=UTC))
    assert early.notes == ["sec 2026-12-24: index not published yet"]
    assert daily.last_indexed(lake) == previous
    later = datetime(2026, 12, 29, 12, tzinfo=UTC)
    missing = daily.refresh(lake, client, {CIK}, days, now=later)
    assert "2026-12-28" in missing.blocked
    assert daily.last_indexed(lake, include_facts=True) == date(2026, 12, 27)
    edgar.days[monday] = json.dumps(
        [dict(cik="0999999999", formType="4", fileName="edgar/data/999999999/OTHER.txt")]
    ).encode()
    done = daily.refresh(lake, client, {CIK}, [monday], now=later)
    assert done.blocked is None
    assert daily.last_indexed(lake, include_facts=True) == monday


def test_two_cumulative_spans_give_the_longer_ones_quarter_whatever_the_row_order():
    # A filer reporting since inception as well as year to date, the two not
    # agreeing (measured: CIK 0000820771, Q2 2012). Both differences are a
    # 91-day quarter; the longer cumulative span is the one kept.
    since_inception = (
        _fact("2010-01-01", "2024-12-28", 1000, "A-Q1", "2025-01-31"),
        _fact("2010-01-01", "2025-03-29", 1080, "A-Q2", "2025-05-02", fp="Q2"),
    )
    facts = facts_sec.parse_companyfacts(companyfacts(extra=since_inception))
    quarters = {
        tuple(
            fundamentals.derive(facts.sample(fraction=1.0, shuffle=True, seed=seed))
            .filter(
                (pl.col("item") == "revenue")
                & (pl.col("period") == "2025-03")
                & (pl.col("period_type") == "quarter")
            )["value"]
            .to_list()
        )
        for seed in range(12)
    }
    assert quarters == {(80.0,)}


def test_one_quarter_given_two_ways_is_one_period_and_definitions_never_mix():
    rows = facts_sec.parse_companyfacts(
        companyfacts(
            extra=(
                # The same first quarter, its end a day off in a later filing.
                _fact("2024-09-29", "2024-12-29", 101, "A-Q1-2026", "2026-01-30", fy=2026),
            )
        )
    )
    derived = fundamentals.derive(rows)
    q1 = _latest(derived).filter((pl.col("item") == "revenue") & (pl.col("period") == "2024-12"))
    assert q1.height == 1 and q1["value"].to_list() == [101.0]
    # SalesRevenueNet (ranked lower) is the same quantity; never used where Revenues is.
    assert set(derived.filter(pl.col("item") == "revenue")["concept"]) == {"Revenues"}
    assert {item.name for item in fundamentals.ITEMS} >= {"net_income", "net_income_to_common"}


def _copy_of_a_filled_lake(lake, tmp_path):
    """A lake filled from the fake EDGAR's bulk files, and a copy of its SEC datasets."""
    edgar = Edgar()
    sec_step.fill(lake, edgar.fetcher(lake.root), {CIK, OTHER}, download=edgar.download)
    with lake.write("cover") as write:
        write.put(
            "cover_pages",
            pl.DataFrame(
                {
                    "cik": [CIK],
                    "accession": ["A-Q3"],
                    "form": ["10-Q"],
                    "filed": [date(2025, 8, 1)],
                    "accepted_at": [datetime(2025, 8, 1, 16, tzinfo=UTC)],
                    "share_class": [""],
                    "as_of_date": [date(2025, 7, 24)],
                    "shares": [100.0],
                    "symbols": [["AAA"]],
                    "titles": [["Common"]],
                    "package": ["2025_08"],
                    "source": ["sec"],
                }
            ),
        )
        write.complete("cover_pages", ["2025_08"])
        write.commit()
    copy = tmp_path / "copy"
    manifest = sec_snapshot.export(lake, copy)
    return edgar, copy, manifest


def test_a_copy_of_the_sec_datasets_fills_a_new_lake_that_goes_on_a_day_at_a_time(
    lake, tmp_path, monkeypatch
):
    edgar, copy, manifest = _copy_of_a_filled_lake(lake, tmp_path)
    assert manifest["indexed_through"] == "2025-10-30"
    assert "shares_outstanding" not in manifest["datasets"]
    assert set(manifest["datasets"]) == set(sec_snapshot.DATASETS)
    assert all(entry["rows"] > 0 for entry in manifest["datasets"].values())
    assert sec_snapshot.verify_copy(str(copy), today=date(2025, 11, 29)) == manifest
    with pytest.raises(sec_snapshot.SnapshotError, match="more than 30 days"):
        sec_snapshot.verify_copy(str(copy), today=date(2025, 11, 30))
    other = USLake.init(tmp_path / "other", REGISTRY)
    done = sec_snapshot.import_copy(other, str(copy), today=date(2025, 11, 4))
    assert done.indexed == date(2025, 10, 30)
    from usequity.steps import cover

    assert cover.done(other) == {"2025_08"}
    for name in sec_snapshot.DATASETS:
        key = ", ".join(REGISTRY[name].key)
        query = f"SELECT * FROM {name} ORDER BY {key}"
        assert sql.query(other, query).equals(sql.query(lake, query)), name
    assert sec_step.last_indexed(other, include_facts=True) == date(2025, 10, 30)
    with pytest.raises(sec_snapshot.SnapshotError, match="already holds SEC data"):
        sec_snapshot.import_copy(other, str(copy), today=date(2025, 11, 4))

    # The next update reads the day after the copy's last, not the bulk files.
    def no_bulk(*args, **kwargs):
        raise AssertionError("the bulk files were downloaded")

    monkeypatch.setattr(sec, "download", no_bulk)
    update(
        other,
        now=datetime(2025, 11, 4, 12, tzinfo=UTC),
        fetcher=edgar.fetcher(other.root),
        identity=False,
    )
    assert "A-Q4" in other.load("filings")["accession"].to_list()
    assert sec_step.last_indexed(other, include_facts=True) == date(2025, 11, 3)


def test_a_copy_is_refused_when_old_or_altered_and_a_stopped_load_resumes(
    lake, tmp_path, monkeypatch
):
    _edgar, copy, manifest = _copy_of_a_filled_lake(lake, tmp_path)
    other = USLake.init(tmp_path / "other", REGISTRY)
    with pytest.raises(sec_snapshot.SnapshotError, match="more than 30 days ago"):
        sec_snapshot.import_copy(other, str(copy), today=date(2026, 1, 15))
    inventory = copy / sec_snapshot.MANIFEST
    before = other.snapshot()
    for change in ("extra", "missing", "duplicate", "count", "path"):
        bad = json.loads(json.dumps(manifest))
        tables = bad["datasets"]
        entry = tables["filings"]
        if change == "extra":
            tables["daily_bars"] = entry
        elif change == "missing":
            del tables["cover_pages"]
        elif change == "duplicate":
            entry["files"].append(entry["files"][0])
        elif change == "count":
            entry["rows"] += 1
        else:
            entry["files"][0]["path"] = "../unrelated.parquet"
        inventory.write_text(json.dumps(bad))
        with pytest.raises(sec_snapshot.SnapshotError):
            sec_snapshot.import_copy(other, str(copy), today=date(2025, 11, 4))
        assert other.snapshot() == before
    inventory.write_text(json.dumps(manifest))
    facts = copy / manifest["datasets"]["financial_facts"]["files"][0]["path"]
    original = facts.read_bytes()
    facts.write_bytes(original + b"\0")
    with pytest.raises(sec_snapshot.SnapshotError, match="does not match its SHA-256"):
        sec_snapshot.verify_copy(str(copy), today=date(2025, 11, 4))
    with pytest.raises(sec_snapshot.SnapshotError, match="does not match its SHA-256"):
        sec_snapshot.import_copy(other, str(copy), today=date(2025, 11, 4))
    assert sec_step.last_indexed(other, include_facts=True) is None
    facts.write_bytes(original)

    # Served over HTTP, the stopped load goes on.
    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def serve(request, timeout):
        assert request.full_url.startswith("https://example.org/copy/")
        return Reply(
            (copy / request.full_url.removeprefix("https://example.org/copy/")).read_bytes()
        )

    monkeypatch.setattr("urllib.request.urlopen", serve)
    done = sec_snapshot.import_copy(other, "https://example.org/copy", today=date(2025, 11, 4))
    assert done.rows == {name: entry["rows"] for name, entry in manifest["datasets"].items()}


def test_vintage_cutoffs_match_python_sql_and_mcp_and_repair_old_storage(lake):
    from equitylake_core.lake import Lake

    from usequity.cli import main
    from usequity.mcp.tools import make, page

    changes = [
        _fact("2024-09-29", "2024-12-28", v, a, "2025-05-02")
        for a, v in [("A-RESTATED", 110), ("B-RESTATED", 111), ("C-UNKNOWN", 120)]
    ]
    submissions_data = submissions(
        accessions=(
            ("A-Q1", "10-Q", "2025-01-31"),
            ("A-Q2", "10-Q", "2025-05-02"),
            ("A-RESTATED", "10-Q/A", "2025-05-02"),
            ("B-RESTATED", "10-Q/A", "2025-05-02"),
            ("C-UNKNOWN", "10-Q/A", "2025-05-02"),
        )
    )
    _, filings, _ = filings_sec.parse_submissions(submissions_data)
    filings = filings.with_columns(
        accepted_at=pl.when(pl.col("accession").str.ends_with("RESTATED"))
        .then(datetime(2025, 5, 2, 21, tzinfo=UTC))
        .when(pl.col("accession") == "C-UNKNOWN")
        .then(None)
        .otherwise(pl.col("accepted_at"))
    )
    facts = facts_sec.parse_companyfacts(companyfacts(extra=changes)).filter(
        pl.col("accession").is_in(filings["accession"].implode())
    )
    with lake.write("v1") as write:
        write.put("filings", filings)
        write.put("financial_facts", facts)
        write.put("fundamentals", fundamentals.derive(facts))
        before = write.commit().snapshot
    tools = make(lake.root)
    for cutoff, q1 in [
        ("2025-05-02T16:00:00-04:00", 100),
        ("2025-05-02T17:00:00-04:00", 111),
        ("2025-05-02", 111),
        ("2025-05-03T03:59:59Z", 111),
    ]:
        python = lake.load("fundamentals", as_of=cutoff)
        assert python["value"].to_list() == [q1, 90]
        kind = "TIMESTAMPTZ" if "T" in cutoff else "DATE"
        text = f"SELECT * FROM fundamentals_as_of({kind} '{cutoff}') ORDER BY period_end"
        query = sql.query(lake, text)
        assert python.equals(query)
        assert tools["run_sql"](sql=text)["rows"] == page(python, 200)["rows"]
        assert tools["query_fundamentals"](as_of=cutoff)["rows"] == page(python, 200)["rows"]
    assert lake.load("fundamentals", as_of="2025-05-01").height == 1
    # Move the amendment to exactly midnight NY. A May 2 cutoff excludes it.
    later = filings.filter(pl.col("accession").str.ends_with("RESTATED")).with_columns(
        accepted_at=pl.lit(datetime(2025, 5, 3, 4, tzinfo=UTC))
    )
    with lake.write("midnight") as write:
        write.put("filings", later)
        write.commit()
    for day, expected in [("2025-05-02", 100), ("2025-05-03", 111)]:
        rows = lake.load("fundamentals", as_of=day)
        assert rows["value"].to_list() == [expected, 90]
        assert sql.query(
            lake, f"SELECT * FROM fundamentals_as_of(DATE '{day}') ORDER BY period_end"
        ).equals(rows)

    def q2(snapshot):
        return Lake.load(
            lake,
            "fundamentals",
            snapshot=snapshot,
            versions=True,
            where=pl.col("accession") == "A-Q2",
        )["value"].item()

    assert q2(before) != 90
    assert main(["--root", str(lake.root), "repair", "--fundamentals"]) == 0
    assert q2(None) == 90 and q2(before) != 90
    assert (
        sql.query(
            lake,
            "SELECT value FROM fundamentals_as_of(DATE '2025-05-02') WHERE accession='A-Q2'",
            snapshot=before,
        ).item()
        == 90
    )
    assert "C-UNKNOWN" in Lake.load(lake, "fundamentals", versions=True)["accession"]
    assert (
        sec_step._derive_for(lake, facts, filings)
        .filter(pl.col("accession") == "A-Q2")["value"]
        .item()
        == 90
    )


@pytest.mark.parametrize("route", ["bulk", "issuer", "daily"])
def test_ingestion_stores_the_same_quarter_before_a_same_day_amendment(lake, route):
    from equitylake_core.lake import Lake

    restated = _fact("2024-09-29", "2024-12-28", 110, "A-RESTATED", "2025-05-02")
    raw = json.loads(companyfacts(extra=[restated]))
    amounts = raw["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    raw["facts"] = {
        "us-gaap": {
            "Revenues": {
                "units": {
                    "USD": [row for row in amounts if row["accn"] in ("A-Q1", "A-Q2", "A-RESTATED")]
                }
            }
        }
    }
    facts = json.dumps(raw).encode()
    report = json.loads(
        submissions(
            accessions=(
                ("A-Q1", "10-Q", "2025-01-31"),
                ("A-Q2", "10-Q", "2025-05-02"),
                ("A-RESTATED", "10-Q/A", "2025-05-02"),
            )
        )
    )
    report["filings"]["recent"]["acceptanceDateTime"][-1] = "2025-05-02T21:00:00.000Z"
    filed = json.dumps(report).encode()

    def transport(url, headers, timeout):
        if "/daily-index/" in url:
            return Response(
                200, DAILY_INDEX.replace(b"20251103", b"20250502").replace(b"A-Q4", b"A-Q2")
            )
        return Response(200, filed if "submissions" in url else facts)

    def download(policy, url, target):
        with zipfile.ZipFile(target, "w") as stream:
            stream.writestr(f"CIK{CIK}.json", filed if "submissions" in url else facts)
        return target.stat().st_size

    fetcher = Fetcher({"sec": Policy("sec")}, transport=transport)
    if route == "bulk":
        done = sec_step.fill(lake, fetcher, {CIK}, download=download)
    elif route == "issuer":
        done = sec_step.fill_issuers(lake, fetcher, {CIK})
    else:
        _, previous, _ = filings_sec.parse_submissions(filed)
        with lake.write("first-quarter") as write:
            write.put("filings", previous.filter(pl.col("accession") == "A-Q1"))
            prior = facts_sec.parse_companyfacts(facts).filter(pl.col("accession") == "A-Q1")
            write.put("financial_facts", prior)
            write.commit()
        done = sec_step.refresh(lake, fetcher, {CIK}, [date(2025, 5, 2)])
    assert not done.blocked and done.commits
    stored = Lake.load(lake, "fundamentals", versions=True, where=pl.col("accession") == "A-Q2")
    assert stored.select("value", "derived").rows() == [(90.0, True)]


def test_receipts_follow_acceptance_order_and_replay_the_original_vintages(lake, tmp_path):
    from usequity.query.research import freeze, replay

    day = date(2025, 5, 2)
    early = datetime(2025, 5, 2, 20, tzinfo=UTC)
    late = datetime(2025, 5, 2, 21, tzinfo=UTC)
    changes = [
        _fact("2024-09-29", "2024-12-28", value, acc, day.isoformat())
        for acc, value in [("X", 105), ("Y", 110)]
    ]
    issuer, filings, _ = filings_sec.parse_submissions(
        submissions(accessions=(("X", "10-Q/A", day.isoformat()), ("Y", "10-Q/A", day.isoformat())))
    )
    filings = filings.sort("accession").with_columns(accepted_at=pl.Series([early, late]))
    facts = facts_sec.parse_companyfacts(companyfacts(extra=changes)).filter(
        pl.col("accession").is_in(["X", "Y"])
    )
    with lake.write("two amendments") as write:
        write.put("issuers", pl.DataFrame([issuer]))
        write.put("filings", filings)
        write.put("financial_facts", facts)
        write.put("fundamentals", fundamentals.derive(facts))
        initial = write.commit().snapshot

    def read(**options):
        return lake.load_with_receipt("fundamentals", **options)

    before, original = read()
    assert before.select("accession", "value").rows() == [("Y", 110)]
    assert set(original.inputs) == {"filings", "fundamentals"}
    assert all(original.inputs.values())
    reads = [{}, {"as_of": day}, {"as_of": early}, {"symbols": ("AAPL",), "as_of": early}]
    cited = [read(**options) for options in reads]
    assert [frame["value"].item() for frame, _ in cited] == [110, 110, 105, 105]
    assert set(cited[1][1].inputs) == set(cited[2][1].inputs) == {"financial_facts", "filings"}
    assert set(cited[3][1].inputs) == {
        "filings",
        "financial_facts",
        "issuers",
        "securities",
        "security_attributes",
    }
    assert not cited[1][1].same_rows(cited[2][1])
    frozen = freeze(
        lake,
        tmp_path / "vintages",
        [],
        reads=[{"dataset": "fundamentals", "options": options} for options in reads],
    )
    assert set(frozen.datasets) == set(cited[3][1].inputs) | {"fundamentals"}
    with lake.write("unrelated") as write:
        write.put("trading_calendar", pl.DataFrame({"trade_date": [day]}))
        write.commit()
    assert all(
        receipt.same_rows(read(**options)[1])
        for options, (_, receipt) in zip(reads, cited, strict=True)
    )
    with lake.write("correct acceptance order only") as write:
        write.put("filings", filings.with_columns(accepted_at=pl.Series([late, early])))
        write.commit()
    after, changed = read()
    assert after.select("accession", "value").rows() == [("X", 105)]
    assert changed.inputs["fundamentals"] == original.inputs["fundamentals"]
    assert changed.inputs["filings"] != original.inputs["filings"]
    assert not original.same_rows(changed)
    assert read(snapshot=initial)[1].same_rows(original)
    assert [read(**o)[0]["value"].item() for o in reads] == [105, 105, 110, 110]
    for (prior, receipt), (again, copied) in zip(cited, replay(frozen.path), strict=True):
        assert prior.equals(again) and receipt.same_rows(copied)


def test_migration_guide_runs_on_an_isolated_lake(lake, tmp_path, monkeypatch):
    import re
    import shlex
    from pathlib import Path

    from usequity import access, cli
    from usequity.query import research

    guide = Path(__file__).resolve().parents[2] / "contracts/migrations"
    commands = {
        cmd
        for path in guide.rglob("*.md")
        for cmd in re.findall(r"`(useq [^`]+)`", path.read_text(encoding="utf-8"))
    }
    # Keep the documented order explicit and require a fixture for new commands.
    ordered = [
        "useq upgrade",
        "useq upgrade --apply",
        "useq repair --fundamentals",
        "useq sync",
        "useq status",
        "useq snapshot replay paper",
    ]
    assert commands == set(ordered)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("USEQUITY_ROOT", str(lake.root))
    (lake.root / "lake.toml").write_text(
        "".join(f"[sources.{name}]\nenabled = false\n" for name in access.policies(lake.root))
    )
    assert not access.policies(lake.root)
    facts = facts_sec.parse_companyfacts(companyfacts())
    _, filings, _ = filings_sec.parse_submissions(submissions())
    with lake.write("inputs") as write:
        write.put("financial_facts", facts)
        write.put("filings", filings)
        write.commit()
    research.freeze(lake, tmp_path / "paper", ["filings"])
    for command in ordered:
        assert cli.main(shlex.split(command)[1:]) == 0, command
    assert lake.load("fundamentals").height > 0


def test_daily_index_reconciles_earlier_filings_and_blocks_until_older_page_arrives(lake):
    from usequity.steps import sec as daily

    day = date(2026, 12, 22)
    _indexed_lake(lake, date(2026, 12, 21))
    page = f"CIK{CIK}-submissions-001.json"
    body = submissions(
        accessions=(("TODAY", "4", "2026-12-22"), ("LATE", "EFFECT", "2026-12-21")), older=(page,)
    )
    old = json.loads(
        submissions(
            accessions=(("PRIOR", "CORRESP", "2022-10-26"), ("UNRELATED", "4", "2022-08-03"))
        )
    )["filings"]["recent"]
    index = [
        dict(cik=CIK, formType=form, fileName=f"edgar/data/{CIK}/{acc}.txt")
        for acc, form in [("TODAY", "4"), ("LATE", "EFFECT"), ("PRIOR", "CORRESP")]
    ]
    available = False

    def transport(url, headers, timeout):
        if "/daily-index/" in url:
            return Response(200, json.dumps(index).encode())
        if url.endswith(page):
            return Response(200, json.dumps(old).encode()) if available else Response(503, b"")
        return Response(200, body)

    client = Fetcher({"sec": Policy("sec", attempts=1)}, transport=transport)
    failed = daily.refresh(lake, client, {CIK}, [day], include_facts=False)
    assert failed.blocked and not failed.commits
    assert daily.last_indexed(lake) == date(2026, 12, 21)
    available = True
    index.append(dict(cik=CIK, formType="4", fileName="edgar/data/320193/MISSING.txt"))
    incomplete = daily.refresh(lake, client, {CIK}, [day], include_facts=False)
    assert "missing from submissions" in incomplete.blocked
    assert daily.last_indexed(lake) == date(2026, 12, 21)
    index.pop()
    result = daily.refresh(lake, client, {CIK}, [day], include_facts=False)
    assert not result.blocked
    assert daily.last_indexed(lake) == day
    assert sorted(lake.load("filings")["accession"]) == ["LATE", "PRIOR", "TODAY"]


def test_references_require_issuer_form_day_and_unambiguous_sec_time(tmp_path):
    path = tmp_path / "submissions.zip"
    name = f"CIK{CIK}-submissions-001.json"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"CIK{CIK}.json", submissions(older=(name,)))
        doc = json.loads(submissions(accessions=(("OLD", "4", "2016-01-19"),)))
        archive.writestr(name, json.dumps(doc["filings"]["recent"]))
    day = date(2016, 1, 19)
    missing = pl.DataFrame(
        [
            (CIK, "OLD", "4", day),
            (OTHER, "OLD", "4", day),
            (CIK, "A-K", "10-Q", date(2025, 10, 31)),
            (CIK, "COVER", "4", day),
        ],
        schema=["cik", "accession", "form", "filed"],
        orient="row",
    )
    when = datetime(2016, 1, 19, 14, 30, tzinfo=UTC)
    cover = missing.tail(1).with_columns(accepted_at=pl.lit(when))
    headers, rows = sec_step.referenced_filings(path, missing, cover=cover)
    assert headers["cik"].to_list() == [CIK]
    assert rows.select("accession", "accepted_at").rows() == [
        ("COVER", when),
        ("OLD", datetime(2016, 1, 19, 13, 5, 15, tzinfo=UTC)),
    ]
    assert sec_step.cover_references(
        pl.concat([cover, cover.with_columns(accepted_at=pl.lit(when.replace(hour=17)))]), missing
    ).is_empty()


def test_only_exact_orphan_duplicates_disappear_from_standard_vintages():
    now = datetime(2023, 1, 3, 11, tzinfo=UTC)
    rows = pl.DataFrame(
        {
            "cik": [CIK] * 4,
            "form": ["10-K"] * 4,
            "filed": [now.date()] * 4,
            "value": [1, 1, 2, 1],
            "accession": ["known", "replaced", "different", "amended"],
            "accepted_at": [now, None, None, now],
        }
    )
    fixed = sec_step.canonical_vintages(rows)
    assert sorted(fixed["accession"]) == ["amended", "different", "known"]
    assert fixed["accepted_at"].null_count() == 1
    assert sec_step.canonical_vintages(fixed).equals(fixed)


def test_repeated_filing_references_require_identical_acceptance_not_identical_size(tmp_path):
    path = tmp_path / "submissions.zip"
    name = f"CIK{CIK}-submissions-001.json"
    old = json.loads(submissions())["filings"]["recent"]
    old["size"] = [2000]
    wanted = pl.DataFrame(
        {"cik": [CIK], "accession": ["A-K"], "form": ["10-K"], "filed": [date(2025, 10, 31)]}
    )
    for timestamp, expected in [("2025-10-31T13:05:15.000Z", 1), ("2025-10-31T15:00:00.000Z", 0)]:
        old["acceptanceDateTime"] = [timestamp]
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(f"CIK{CIK}.json", submissions(older=(name,)))
            archive.writestr(name, json.dumps(old))
        _, accepted = sec_step.referenced_filings(path, wanted)
        assert accepted.height == expected
        if expected:
            assert accepted["size"].item() is None
            assert accepted["primary_document"].item() == "doc.htm"


def test_repair_includes_ownership_reports_without_transaction_lines(lake, tmp_path):
    from usequity import repair

    path = tmp_path / "submissions.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"CIK{CIK}.json", submissions(accessions=(("EMPTY", "3", "2025-10-31"),)))
    other, known, _ = filings_sec.parse_submissions(submissions(cik=OTHER))
    frame = pl.DataFrame(
        dict(
            cik=[CIK],
            accession=["EMPTY"],
            owner_cik=[OTHER],
            form=["3"],
            filed=[date(2025, 10, 31)],
        )
    )
    with lake.write("owners") as write:
        write.put("issuers", sec_step._issuers([other]))
        write.put("filings", known.with_columns(source=pl.lit("sec")))
        write.put("insider_owners", frame)
        write.commit()
    before = lake.snapshot()
    headers, rows = repair.filing_references(lake, path)
    assert rows.select("cik", "accession", "form").rows() == [(CIK, "EMPTY", "3")]
    assert headers["cik"].to_list() == [CIK]
    assert lake.snapshot() == before
