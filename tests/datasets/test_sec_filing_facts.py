"""Reports companyfacts leaves out, read from the filing's own XBRL file."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Response
from test_sec import CIK, OTHER, Edgar, _indexed_lake, submissions

from usequity import REGISTRY, USLake
from usequity.datasets.financial_facts.instance import parse_instance
from usequity.steps import sec as sec_step

DAY = date(2025, 11, 3)


def _context(name, period, cik=CIK, inside=""):
    return (
        f'<context id="{name}"><entity><identifier scheme="http://www.sec.gov/CIK">{cik}'
        f"</identifier>{inside}</entity><period>{period}</period></context>"
    )


def _span(start, end):
    return f"<startDate>{start}</startDate><endDate>{end}</endDate>"


SEGMENT = (
    '<segment><xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">'
    "a:PhoneMember</xbrldi:explicitMember></segment>"
)
INSTANCE = f"""<?xml version="1.0"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:a="http://www.apple.com/20250927"
 xmlns:dei="http://xbrl.sec.gov/dei/2025" xmlns:us-gaap="http://fasb.org/us-gaap/2025"
 xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
{_context("q", _span("2025-06-29", "2025-09-27"))}
{_context("part", _span("2025-06-29", "2025-09-27"), inside=SEGMENT)}
{_context("end", "<instant>2025-09-27</instant>")}
{_context("day", _span("2025-08-01", "2025-08-01"))}
{_context("sub", "<instant>2025-09-27</instant>", cik=OTHER)}
<unit id="usd"><measure>iso4217:USD</measure></unit>
<unit id="eps"><divide><unitNumerator><measure>iso4217:USD</measure></unitNumerator>
<unitDenominator><measure>shares</measure></unitDenominator></divide></unit>
<dei:DocumentFiscalYearFocus contextRef="q">2025</dei:DocumentFiscalYearFocus>
<dei:DocumentFiscalPeriodFocus contextRef="q">Q4</dei:DocumentFiscalPeriodFocus>
<us-gaap:Revenues contextRef="q" unitRef="usd" decimals="-6">130000000</us-gaap:Revenues>
<us-gaap:Revenues contextRef="q" unitRef="usd" decimals="0">130000001</us-gaap:Revenues>
<us-gaap:Revenues contextRef="part" unitRef="usd" decimals="0">7</us-gaap:Revenues>
<us-gaap:Assets contextRef="end" unitRef="usd" decimals="0">900</us-gaap:Assets>
<us-gaap:Assets contextRef="sub" unitRef="usd" decimals="0">55</us-gaap:Assets>
<us-gaap:GoodwillImpairmentLoss contextRef="day" unitRef="usd" decimals="0">3</us-gaap:GoodwillImpairmentLoss>
<us-gaap:EarningsPerShareBasic contextRef="q" unitRef="eps" decimals="2">1.25</us-gaap:EarningsPerShareBasic>
<us-gaap:Liabilities contextRef="end" unitRef="usd" xsi:nil="true"/>
<a:OwnMeasure contextRef="q" unitRef="usd" decimals="0">9</a:OwnMeasure>
</xbrl>""".encode()


def _by_concept(rows: pl.DataFrame) -> dict:
    return {(row["cik"], row["concept"]): row for row in rows.iter_rows(named=True)}


def test_an_instance_gives_the_rows_companyfacts_would():
    rows = parse_instance(INSTANCE, accession="A-Q4", form="10-Q", filed=DAY)
    found = _by_concept(rows)
    # No breakdown, no nil, none of the filer's own concepts.
    assert set(found) == {
        (CIK, "Revenues"),
        (CIK, "Assets"),
        (CIK, "GoodwillImpairmentLoss"),
        (CIK, "EarningsPerShareBasic"),
        (OTHER, "Assets"),
    }
    revenue = found[CIK, "Revenues"]
    assert (revenue["value"], revenue["days"], revenue["taxonomy"]) == (130000001, 91, "us-gaap")
    assert (revenue["fiscal_year"], revenue["fiscal_period"]) == (2025, "Q4")
    assert found[CIK, "EarningsPerShareBasic"]["unit"] == "USD/shares"
    for concept in ("Assets", "GoodwillImpairmentLoss"):
        assert (found[CIK, concept]["days"], found[CIK, concept]["period_start"]) == (0, None)


class Omitting(Edgar):
    """EDGAR whose companyfacts never mentions A-Q4."""

    def __init__(self, answer):
        super().__init__()
        self.answer = answer

    def transport(self, url, headers, timeout):
        if url.endswith("/AQ4/doc_htm.xml"):
            self.asked.append(url)
            return self.answer
        if url.endswith(f"submissions/CIK{CIK}.json"):
            body = submissions(accessions=(("A-Q4", "10-Q", "2025-11-03"),))
            return Response(200, body.replace(b'"isInlineXBRL": [0]', b'"isInlineXBRL": [1]'))
        if url.endswith(f"companyfacts/CIK{CIK}.json"):
            from test_sec import companyfacts

            return Response(200, companyfacts())
        return super().transport(url, headers, timeout)


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_a_day_reads_the_report_companyfacts_leaves_out(lake):
    _indexed_lake(lake, date(2025, 11, 2))
    report = sec_step.refresh(
        lake, Omitting(Response(200, INSTANCE)).fetcher(lake.root), {CIK}, [DAY]
    )
    assert report.blocked is None and report.notes == []
    facts = _by_concept(lake.load("financial_facts"))
    assert facts[CIK, "Revenues"]["accession"] == "A-Q4"
    # The other issuer of the file is not one of this filing's.
    assert (OTHER, "Assets") not in facts
    assert "revenue" in lake.load("fundamentals")["item"].to_list()
    assert sec_step.last_indexed(lake, include_facts=True) == DAY


@pytest.mark.parametrize("answer", [Response(404, b""), Response(200, b"<html>")])
def test_a_report_without_a_readable_file_does_not_hold_the_day(lake, answer):
    _indexed_lake(lake, date(2025, 11, 2))
    report = sec_step.refresh(lake, Omitting(answer).fetcher(lake.root), {CIK}, [DAY])
    assert report.blocked is None and "no readable facts" in report.notes[0]
    assert sec_step.last_indexed(lake, include_facts=True) == DAY


def test_a_failed_request_leaves_the_day_open(lake):
    _indexed_lake(lake, date(2025, 11, 2))
    broken = Omitting(Response(500, b""))
    report = sec_step.refresh(lake, broken.fetcher(lake.root), {CIK}, [DAY])
    assert "asked for again" in report.blocked
    assert lake.load("filings").is_empty()


def test_the_history_is_filled_once(lake):
    _indexed_lake(lake, date(2025, 11, 2))
    sec_step.refresh(lake, Omitting(Response(404, b"")).fetcher(lake.root), {CIK}, [DAY])
    assert sec_step.unreported_facts(lake, DAY)["accession"].to_list() == ["A-Q4"]
    assert sec_step.unreported_facts(lake, date(2025, 11, 4)).is_empty()

    edgar = Omitting(Response(200, INSTANCE))
    done = sec_step.fill_unreported_facts(lake, edgar.fetcher(lake.root), DAY)
    assert len(done.commits) == 1 and done.blocked is None
    assert _by_concept(lake.load("financial_facts"))[CIK, "Assets"]["value"] == 900
    assert "revenue" in lake.load("fundamentals")["item"].to_list()

    again = sec_step.fill_unreported_facts(lake, edgar.fetcher(lake.root), DAY)
    assert again.commits == [] and len(edgar.asked) == 1
