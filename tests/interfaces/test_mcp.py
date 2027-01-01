"""`useq mcp`: the protocol, and the tools over a small lake."""

from __future__ import annotations

import io
import json
from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.mcp import server
from usequity.mcp.protocol import serve_stdio

D1, D2 = date(2024, 1, 2), date(2024, 1, 3)


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    (made.root / "lake.toml").write_text('[keys]\nsecret = "do-not-read"\n')
    with made.write("seed") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["ACME"],
                    "start_date": [D1],
                    "end_date": [None],
                    "security_id": ["S1"],
                    "name": ["Acme Corporation Common Stock"],
                    "basis": ["directory"],
                },
                schema_overrides={"end_date": pl.Date},
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame({"trade_date": [D1, D2], "symbol": ["ACME"] * 2, "close": [10.0, 11.0]}),
        )
        write.commit()
    return made


def _session(lake, *messages) -> list[dict]:
    out = io.StringIO()
    serve_stdio(
        server(lake.root), stdin=io.StringIO("\n".join(map(json.dumps, messages))), stdout=out
    )
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _call(lake, name, **arguments) -> tuple[bool, dict]:
    (reply,) = _session(
        lake,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    result = reply["result"]
    return result["isError"], json.loads(result["content"][0]["text"])


def test_the_handshake_lists_six_read_only_tools_and_ignores_notifications(lake):
    replies = _session(
        lake,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "nope"},
    )
    assert [reply["id"] for reply in replies] == [1, 2, 3]
    assert replies[0]["result"]["protocolVersion"] == "2024-11-05"
    tools = replies[1]["result"]["tools"]
    assert [tool["name"] for tool in tools] == [
        "describe_lake",
        "resolve_symbol",
        "query_bars",
        "query_fundamentals",
        "query_dataset",
        "run_sql",
        "get_quote",
        "get_market_snapshot",
        "get_intraday",
    ]
    assert all(tool["annotations"] == {"readOnlyHint": True} for tool in tools)
    assert replies[2]["error"]["code"] == -32601


def test_the_tools_read_the_lake(lake):
    failed, described = _call(lake, "describe_lake")
    bars = next(entry for entry in described["datasets"] if entry["dataset"] == "daily_bars")
    assert not failed and bars["rows"] == 2 and bars["coverage_end"] == "2024-01-03"
    failed, found = _call(lake, "resolve_symbol", query="acme corp")
    assert not failed and found["rows"][0][:3] == ["ACME", "Acme Corporation Common Stock", "S1"]
    failed, read = _call(lake, "query_bars", symbols=["acme"], limit=1)
    assert not failed and read["total"] == 2 and read["truncated"]
    failed, summed = _call(lake, "run_sql", sql="SELECT sum(close) AS s FROM daily_bars")
    assert not failed and summed["rows"] == [[21.0]]


def test_bad_calls_come_back_as_errors_the_agent_can_fix(lake):
    assert _call(lake, "query_bars", start="2020-01-01")[1]["error"].startswith(
        "reading daily_bars for every symbol needs"
    )
    assert "bad arguments" in _call(lake, "query_bars", ticker="ACME")[1]["error"]
    assert "as_of is required" in _call(lake, "query_fundamentals", as_of="")[1]["error"]
    assert "single SELECT" in _call(lake, "run_sql", sql="SELECT 1; SELECT 2")[1]["error"]
    assert "Only SELECT" in _call(lake, "run_sql", sql="DROP TABLE daily_bars")[1]["error"]
    failed, read = _call(lake, "run_sql", sql=f"SELECT * FROM read_text('{lake.root}/lake.toml')")
    assert failed and "do-not-read" not in json.dumps(read)
    # A locked connection does not outlive its call.
    assert not _call(lake, "run_sql", sql="SELECT count(*) FROM daily_bars")[0]


def test_short_volume_looks_up_the_exact_ticker_case(lake):
    with lake.write("short-volume") as write:
        write.put(
            "short_volume",
            pl.DataFrame(
                {
                    "trade_date": [D1, D1],
                    "symbol": ["TpC", "TPC"],
                    "short_volume": [1.0, 3.0],
                    "short_exempt_volume": [0.0, 0.0],
                    "total_volume": [2.0, 4.0],
                    "markets": ["N", "Q"],
                    "source": ["finra", "finra"],
                    "origin": ["consolidated", "consolidated"],
                }
            ),
        )
        write.commit()
    for symbol in ("TpC", "TPC"):
        failed, data = _call(
            lake,
            "query_dataset",
            dataset="short_volume",
            symbols=[" " + symbol + " "],
            start=str(D1),
            end=str(D1),
        )
        assert not failed and data["total"] == 1
        assert data["rows"][0][data["columns"].index("symbol")] == symbol
    failed, data = _call(lake, "query_dataset", dataset="daily_bars", symbols=["acme"])
    assert not failed and data["total"] == 2


def test_query_bars_accepts_english_adjust_aliases(lake):
    with lake.write("factors") as write:
        write.put(
            "adj_factors",
            pl.DataFrame(
                {
                    "ex_date": [D2],
                    "symbol": ["ACME"],
                    "price_factor": [0.5],
                    "share_factor": [0.5],
                    "dividend_factor": [1.0],
                    "flags": [[]],
                },
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.commit()
    failed_split, split = _call(lake, "query_bars", symbols=["ACME"], adjust="split")
    failed_qfq, qfq = _call(lake, "query_bars", symbols=["ACME"], adjust="qfq")
    assert not failed_split and not failed_qfq and split == qfq
    failed_back, back = _call(lake, "query_bars", symbols=["ACME"], adjust="backward")
    failed_hfq, hfq = _call(lake, "query_bars", symbols=["ACME"], adjust="hfq")
    assert not failed_back and not failed_hfq and back == hfq
