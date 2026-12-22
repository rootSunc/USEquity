"""`useq query` and `useq check`: SQL views at one snapshot, and the checks over them."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import polars as pl
import pytest
from equitylake_core.catalog import ALIAS
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.spec import Registry, Rule

from usequity import REGISTRY, USLake, open_lake, sql
from usequity.cli import main
from usequity.verify import verify

D1, D2 = date(2026, 6, 1), date(2026, 6, 2)


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    bars = pl.DataFrame(
        {"trade_date": [D1, D2], "symbol": ["AAA", "AAA"], "close": [10.0, 11.0]}
    ).with_columns(source=pl.lit("alpaca"))
    returns = pl.DataFrame(
        {"trade_date": [D1, D2], "symbol": ["AAA", "AAA"], "prev_date": [None, D1]},
        schema_overrides={"prev_date": pl.Date},
    ).with_columns(ret=pl.Series([None, 0.1], dtype=pl.Float64))
    with made.write("rows") as write:
        write.put("daily_bars", bars)
        write.put("returns", returns)
        write.put("securities", pl.DataFrame({"security_id": ["US1"], "symbol": ["AAA"]}))
        write.commit()
    return made


def _insert(lake, table: str, values: str) -> None:
    """Store a row the way no writer would, to see the check that catches it."""
    with lake.catalog(read_only=False) as catalog:
        catalog.execute(f"INSERT INTO {ALIAS}.{table} BY NAME SELECT {values}")


def test_views_read_one_snapshot_and_refuse_writes(lake):
    before = lake.snapshot()
    with lake.write("more") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {"trade_date": [date(2026, 6, 3)], "symbol": ["AAA"], "close": [12.0]}
            ).with_columns(source=pl.lit("alpaca")),
        )
        write.commit()
    count = "SELECT count(*) AS n FROM daily_bars"
    assert sql.query(lake, count)["n"].to_list() == [3]
    assert sql.query(lake, count, snapshot=before)["n"].to_list() == [2]
    columns = sql.query(lake, "SELECT * FROM daily_bars LIMIT 0").columns
    assert columns == list(REGISTRY["daily_bars"].columns)
    unwritten = sql.query(lake, "SELECT * FROM filings")
    assert unwritten.is_empty() and unwritten.columns == list(REGISTRY["filings"].columns)
    with sql.views(lake) as found, pytest.raises(Exception, match="attached in read-only"):
        found.con.execute("CREATE TABLE scratch AS SELECT 1")


def test_a_clean_lake_passes_and_digests_do_not_depend_on_order(lake, tmp_path):
    found = verify(lake)
    assert found.failed == []
    assert found.findings and all(
        {"dataset", "check", "severity", "message"} <= set(item) for item in found.findings
    )
    rows = {table.dataset: table.rows for table in found.tables}
    assert rows["daily_bars"] == 2 and rows["returns"] == 2

    other = USLake.init(tmp_path / "other", REGISTRY)
    with other.write("rows") as write:
        write.put("daily_bars", sql.query(lake, "SELECT * FROM daily_bars").reverse())
        write.commit()
    digest = {table.dataset: table.digest for table in verify(other).tables}
    assert digest["daily_bars"] == {t.dataset: t.digest for t in found.tables}["daily_bars"]


def test_a_key_stored_twice_and_rows_without_their_pair_fail(lake):
    _insert(lake, "daily_bars", "DATE '2026-06-02' AS trade_date, 'AAA' AS symbol, 12.0 AS close")
    _insert(lake, "returns", "DATE '2026-06-05' AS trade_date, 'ZZZ' AS symbol")
    found = verify(lake)
    checks = {check.name: check for check in found.checks}
    assert checks["daily_bars"].detail == "1 keys stored more than once"
    assert "1 without a bar" in checks["return rows"].detail
    assert set(found.failed) == {"daily_bars", "return rows"}


def test_a_rule_added_after_rows_were_written_counts_them(lake):
    spec = REGISTRY["daily_bars"]
    stricter = replace(spec, rules=(*spec.rules, Rule("close_above_ten", "close > 10")))
    lake.registry = Registry([stricter if s.name == spec.name else s for s in REGISTRY])
    found = verify(lake, datasets=["daily_bars"])
    bars = next(table for table in found.tables if table.dataset == "daily_bars")
    assert bars.refused == {"close_above_ten": 1}
    assert found.failed == ["daily_bars"]


def test_an_alias_of_a_security_that_is_gone_fails(lake):
    alias = {"alias": ["US0"], "security_id": ["GONE"], "since": [D1], "reason": ["id_rule"]}
    with lake.write("alias") as write:
        write.put("security_aliases", pl.DataFrame(alias))
        write.commit()
    checks = {check.name: check for check in verify(lake).checks}
    assert checks["security ids"].state == "fail"
    assert checks["security ids"].detail == "not in securities: security_aliases 1"


def test_the_commands(lake, capsys):
    root = str(lake.root)
    assert main(["--root", root, "query", "SELECT sum(close) AS total FROM daily_bars"]) == 0
    assert "21.0" in capsys.readouterr().out
    assert main(["--root", root, "query", "SELECT nope FROM daily_bars"]) == 1
    assert '"nope" not found' in capsys.readouterr().err
    assert main(["--root", root, "verify", "--dataset", "daily_bars"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "all checks passed"
    _insert(lake, "daily_bars", "DATE '2026-06-01' AS trade_date, 'AAA' AS symbol")
    assert main(["--root", root, "verify", "--dataset", "daily_bars"]) == 1
    assert "1 check(s) failed: daily_bars" in capsys.readouterr().out
    assert open_lake(root).snapshot() == lake.snapshot()


def test_the_flags_and_the_tenfold_returns_none_explains_are_counted(lake):
    _insert(
        lake,
        "returns",
        "DATE '2026-06-05' AS trade_date, 'AAA' AS symbol, DATE '2026-06-04' AS prev_date, "
        "12.0 AS ret, 12.0 AS retx, []::VARCHAR[] AS flags",
    )
    _insert(
        lake,
        "returns",
        "DATE '2026-06-08' AS trade_date, 'AAA' AS symbol, DATE '2026-06-05' AS prev_date, "
        "-0.5 AS ret, -0.5 AS retx, ['suspected_reverse_merger'] AS flags",
    )
    checks = {check.name: check for check in verify(lake).checks}
    assert checks["returns flags"].detail == (
        "suspected_reverse_merger 1; tenfold returns no flag explains: 1"
    )


def test_quality_matches_terminal_date_and_counts_unique_identities(tmp_path):
    import duckdb

    from usequity import console, quality
    from usequity import verify as checks

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE securities AS SELECT 'S' security_id, 'CS' asset_type;
            CREATE TABLE security_attributes AS SELECT 'S' security_id, 'WIN' symbol,
               DATE '2024-01-02' start_date, NULL::DATE end_date, 'CS' asset_type;
            CREATE TABLE daily_bars AS SELECT 'WIN' symbol, d::DATE trade_date FROM
              range(DATE '2024-01-01', DATE '2024-01-05', INTERVAL 1 DAY) t(d);
            CREATE TABLE security_events AS SELECT 'S' security_id, 'delisting' event_type,
              DATE '2025-01-01' event_date, DATE '2024-01-04' last_trade;
            CREATE TABLE returns AS SELECT 'WIN' symbol, DATE '2024-01-03' trade_date,
              0.3 delisting_return, []::VARCHAR[] flags;
            CREATE TABLE shares_outstanding AS SELECT 'S' security_id, DATE '2023-01-01' filed,
              NULL::TIMESTAMP accepted_at;
            CREATE TABLE insider_transactions AS SELECT * FROM (VALUES
                ('A','1','4', DATE '2024-01-01'),('A','1','4', DATE '2024-01-01'),
                ('B','2','4', DATE '2024-01-01')
            ) t(cik,accession,form,filed);
            CREATE TABLE filings AS SELECT 'A' cik, '1' accession, NULL::TIMESTAMP accepted_at;
        """)
        names = tuple(name for (name,) in con.execute("SHOW TABLES").fetchall())
        groups = quality.breakdown(sql.Views(con, 7, names, {}))
    event = next(r for r in groups["delistings"] if r["year"] == 2025 and r["type"] == "CS")
    assert event["missing"] == event["unmarked"] == 1 and not event["unestimated"]
    bars = groups["bars"][0]
    assert (bars["records"], bars["unresolved"], bars["securities"]) == (4, 1, 1)
    assert groups["shares"][0]["no_acceptance"] == 1
    xml = groups["insiders"][0]
    assert (xml["filings"], xml["no_filing"], xml["no_acceptance"], xml["hidden_records"]) == (
        2,
        1,
        1,
        3,
    )
    findings = [checks.as_finding(c) for c in checks._summaries(groups)]
    report = checks.Verification(7, [], findings, breakdown=groups)
    checks.save(report, tmp_path)
    assert checks.saved(tmp_path)["quality"] == groups
    assert [c.detail for c in console.report(tmp_path).checks] == [c.detail for c in report.checks]
