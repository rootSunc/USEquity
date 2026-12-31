"""Every parser has one saved body. A new ``parse_`` without a fixture fails here.

The bodies are the shape-faithful samples under ``tests/fixtures``. They are
not copies of archived vendor payloads, except that SEC's format may be
copied and these particular SEC files were written for the tests.
"""

from __future__ import annotations

import ast
import importlib
import json
from datetime import date
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PACKAGE = Path(__file__).resolve().parents[2] / "src" / "usequity" / "datasets"

# module, function -> (fixture, how to read a saved body into that function)
CASES: dict[tuple[str, str], tuple[str, str]] = {
    ("usequity.datasets.daily_bars.alpaca", "parse_bars"): ("alpaca/daily_bars_page.json", "bars"),
    ("usequity.datasets.daily_bars.massive", "parse_grouped"): (
        "massive/grouped_day.json",
        "grouped",
    ),
    ("usequity.datasets.official_closes.alpaca", "parse_closing_prints"): (
        "alpaca/trades_page.json",
        "prints",
    ),
    ("usequity.datasets.corporate_actions.massive", "parse_splits"): (
        "massive/splits_page.json",
        "frame",
    ),
    ("usequity.datasets.corporate_actions.massive", "parse_dividends"): (
        "massive/dividends_page.json",
        "frame",
    ),
    ("usequity.datasets.corporate_actions.alpaca", "parse_actions"): (
        "alpaca/actions_page.json",
        "frame",
    ),
    ("usequity.datasets.corporate_actions.alpaca", "parse_dividends"): (
        "alpaca/dividends_page.json",
        "frame",
    ),
    ("usequity.datasets.securities.vendors.massive", "parse_tickers"): (
        "massive/tickers_active.json",
        "records",
    ),
    ("usequity.datasets.securities.vendors.massive", "parse_listing"): (
        "massive/listing.json",
        "listing",
    ),
    ("usequity.datasets.securities.vendors.alpaca", "parse_name_changes"): (
        "alpaca/name_changes_page.json",
        "records",
    ),
    ("usequity.datasets.securities.vendors.openfigi", "parse_mapping"): (
        "openfigi/mapping.json",
        "mapping",
    ),
    ("usequity.datasets.issuers.sec", "parse_tickers"): (
        "sec/company_tickers_exchange.json",
        "listed",
    ),
    ("usequity.datasets.issuers.sec", "parse_issuer"): ("sec/submissions.json", "issuer"),
    ("usequity.datasets.filings.sec", "parse_filings"): ("sec/older-filings.json", "filings"),
    ("usequity.datasets.filings.sec", "parse_submissions"): ("sec/submissions.json", "submissions"),
    ("usequity.datasets.filings.sec", "parse_daily_index"): ("sec/form.20251103.idx", "index"),
    ("usequity.datasets.filings.sec", "parse_daily_index_json"): (
        "sec/index.20261207.json",
        "index",
    ),
    ("usequity.datasets.financial_facts.sec", "parse_companyfacts"): (
        "sec/companyfacts.json",
        "facts",
    ),
    ("usequity.datasets.financial_facts.instance", "parse_instance"): (
        "sec/report_htm.xml",
        "instance",
    ),
    ("usequity.datasets.fails_to_deliver.sec", "parse_fails"): ("sec/cnsfails.txt", "fails"),
    ("usequity.datasets.insider_transactions.sec", "parse_ownership"): (
        "sec/form4.xml",
        "ownership",
    ),
    ("usequity.datasets.otc_settlements.broker", "parse_tracker"): (
        "broker/corporate-actions.html",
        "escrow",
    ),
    ("usequity.datasets.otc_settlements.finra", "parse_page"): (
        "finra/otc-daily-list.json",
        "records",
    ),
    ("usequity.datasets.otc_settlements.finra", "parse_archive"): (
        "finra/otc-archive.psv",
        "records",
    ),
    ("usequity.datasets.short_volume.finra", "parse_short_volume"): (
        "finra/CNMSshvol20261217.txt",
        "short_volume",
    ),
    ("usequity.datasets.short_interest.finra", "parse_short_interest"): (
        "finra/short_interest.json",
        "short_interest",
    ),
    ("usequity.datasets.treasury_rates.treasury", "parse_curve"): (
        "treasury/yield_curve_2026.csv",
        "curve",
    ),
    ("usequity.datasets.macro_indicators.fred", "parse_series"): (
        "fred/vixcls.csv",
        "fred_series",
    ),
}


def _parsers() -> set[tuple[str, str]]:
    found = set()
    for path in PACKAGE.rglob("*.py"):
        module = "usequity.datasets." + ".".join(path.relative_to(PACKAGE).with_suffix("").parts)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("parse_"):
                found.add((module, node.name))
    return found


def _call(module: str, name: str, kind: str, body: bytes):
    function = getattr(importlib.import_module(module), name)
    if kind == "bars":
        frame = function(body)
        assert frame["symbol"].to_list() == ["AAA"]
    elif kind == "grouped":
        assert function(body)["symbol"].to_list() == ["AAA", "BBB"]
    elif kind == "prints":
        assert function(body)["symbol"].to_list() == ["AAA"]
    elif kind == "frame":
        assert function(body).height >= 1
    elif kind == "records":
        assert function(body)
    elif kind == "instance":
        assert function(body, accession="A", form="10-Q", filed=date(2025, 11, 3)).height == 5
    elif kind == "listing":
        assert function(body, "AAA") == "XNYS"
        assert function(body, "BBB") is None
        paged = (FIXTURES / "massive/tickers_active.json").read_bytes()
        assert function(paged, "HOG") is None
    elif kind == "mapping":
        found = function(["ENT", "NEWS"], body)
        assert found["ENT"] and found["NEWS"] == []
    elif kind == "listed":
        assert function(body)[0][1] == "EX"
    elif kind == "issuer":
        assert function(json.loads(body))["name"] == "Example Inc."
    elif kind == "filings":
        assert function("0000320193", json.loads(body))["accession"].to_list() == ["A-OLD"]
    elif kind == "submissions":
        issuer, filings, older = function(body)
        assert issuer["cik"] == "0000320193" and filings.height == 1 and older
    elif kind == "index":
        assert len(function(body)) == 3
    elif kind == "facts":
        assert function(body)["concept"].to_list() == ["Revenues"]
    elif kind == "fails":
        found = function(body, "202606a")
        assert found["cusip"].to_list() == ["084670702", "037833100", "02079K305"]
    elif kind == "ownership":
        lines, owners, footnotes = function(body, "0000905148-26-004310", "2026-09-30")
        assert len(lines) == 4 and len(owners) == 2 and len(footnotes) == 2
    elif kind == "short_volume":
        assert function(body)["symbol"].to_list() == ["AAPL", "BRK.B", "ZYXI"]
    elif kind == "short_interest":
        found = function(body)
        assert found["symbol"].to_list() == ["AAPL", "BRK.B"]
        assert found["split"].to_list() == [False, True]
    elif kind == "escrow":
        parent, child = function(body)
        assert parent.symbol == "EXQ" and parent.usd is None
        assert child.symbol == "EXQ^" and str(child.usd) == "0.15"
    elif kind == "curve":
        found = function(body)
        assert found.height == 7 and set(found["tenor"]) == {"1M", "1.5M", "3M", "30Y"}
    elif kind == "fred_series":
        found = function(body, "VIXCLS", "index")
        assert found.height == 3 and set(found["series_id"]) == {"VIXCLS"}
    else:
        raise AssertionError(kind)


def test_every_parser_has_a_saved_body():
    found = _parsers()
    assert found == set(CASES), (
        "a parse_ was added or removed without a fixture replay:\n  "
        + "\n  ".join(
            sorted(f"{module}.{name}" for module, name in found.symmetric_difference(CASES))
        )
    )
    for (module, name), (fixture, kind) in CASES.items():
        _call(module, name, kind, (FIXTURES / fixture).read_bytes())
