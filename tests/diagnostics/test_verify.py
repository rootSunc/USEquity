"""`useq query` and `useq check`: SQL views at one snapshot, and the checks over them."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import polars as pl
import pytest
from equitylake_core.catalog import ALIAS
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.spec import Registry, Rule

from usequity import REGISTRY, USLake, open_lake
from usequity.cli import main
from usequity.diagnostics.verify import verify
from usequity.query import sql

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

    from usequity import console
    from usequity.diagnostics import quality
    from usequity.diagnostics import verify as checks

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
              NULL::TIMESTAMP accepted_at, ['unit_error', 'ads_ratio_unknown'] flags;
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
    shares = groups["shares"][0]
    assert (shares["no_acceptance"], shares["unit_errors"], shares["ads_ratio_unknown"]) == (
        1,
        1,
        1,
    )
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


def test_missing_historical_reverse_splits_are_visible_despite_recent_rows(lake):
    from usequity.diagnostics.verify import _invariants

    frame = pl.DataFrame(
        {
            "symbol": ["A", "B", "C"],
            "ex_date": [D1, D1, date(D1.year + 1, 1, 5)],
            "seq": [0, 0, 0],
            "action_type": ["split", "reverse_split", "reverse_split"],
            "split_from": [1.0, 10.0, 2.0],
            "split_to": [3.0, 1.0, 1.0],
            "source": ["massive", "alpaca", "massive"],
        }
    )
    with lake.write() as write:
        assert write.put("corporate_actions", frame) == 3
        write.commit()
    with sql.views(lake) as found:
        checks = {c.name: c for c in _invariants(found)}
        coverage = checks["reverse split coverage"]
        assert coverage.state == "warn" and str(D1.year) in coverage.detail


def test_extreme_queue_uses_dated_class_and_preserves_warrant_moves():
    import duckdb

    from usequity.diagnostics import quality

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE daily_bars AS SELECT 'A' symbol, d::DATE trade_date, price AS close, 1 volume, 'last' close_basis FROM
              (VALUES ('2024-01-01',0.01),('2024-01-02',0.2)) t(d,price);
            CREATE TABLE security_attributes AS SELECT * FROM (VALUES
               ('A','old','WARRANT',NULL::DATE,DATE '2024-01-02'),
               ('A','new','CS',DATE '2024-01-03',NULL::DATE)
            ) t(symbol,security_id,asset_type,start_date,end_date);
            CREATE TABLE returns AS SELECT 'A' symbol, DATE '2024-01-02' trade_date,
              DATE '2024-01-01' prev_date,19.0::DOUBLE retx,[]::VARCHAR[] flags;
        """)
        found = sql.Views(con, 1, ("daily_bars", "security_attributes", "returns"), {})
        assert quality.extreme_returns(found).select("security_id", "review", "retx").rows() == [
            ("old", "warrant_right_unit", 19.0)
        ]


def test_review_compares_by_symbol_and_day_and_looks_for_a_session_drop():
    from usequity.diagnostics.verify import _review_checks

    old = dict(symbol="A", trade_date="2026-01-02", review="other")
    new = dict(old, symbol="B")
    base = {"snapshot": 5, "quality": {"extreme_returns": [old]}}
    days = [dict(session="2026-01-30", bars=100, traded=75)] + [dict(bars=100, traded=90)] * 20
    groups = dict(extreme_returns=[old, new], sessions=days)
    queue, change = _review_checks(groups, base)
    assert "1 new since snapshot 5" in queue.detail
    assert change.state == "warn" and "traded 75" in change.detail
    assert len(_review_checks(dict(groups, sessions=days[:-1]), None)) == 1


def test_sample_coverage_requires_same_period_prior_acceptance_and_keeps_unknowns():
    import duckdb

    from usequity.diagnostics import quality

    sample = pl.DataFrame(
        dict(trade_date=[date(2024, 5, 1)] * 2, security_id=["A", "B"], weight=[0.7, 0.3])
    )
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE securities AS SELECT 'A' security_id,'11' cik;
            CREATE TABLE shares_outstanding AS SELECT 'A' security_id, DATE '2024-04-04' filed,
                12 shares,TIMESTAMPTZ '2024-04-05 13:00:00+00' accepted_at,
                []::VARCHAR[] flags;
            CREATE TABLE filings AS SELECT '11' cik,'1' accession,TIMESTAMPTZ '2024-04-04 13:00:00+00' accepted_at;
            CREATE TABLE fundamentals AS SELECT '11' cik,'1' accession, date '2024-04-04' filed,
               item,1 AS value,'quarter' period_type,IF(item='revenue',date '2023-12-31',date '2024-03-31') AS period_end
               FROM (VALUES ('revenue'),('net_income'),('operating_cash_flow'),('assets')) t(item)
        """)
        found = sql.Views(con, 1, (), {})

        def totals():
            return (
                quality.research_coverage(found, sample)
                .select(
                    "candidates", "with_shares", "revenue", "all_four_same_period", "both_weight"
                )
                .row(0)
            )

        assert totals() == (2, 1, 1, 0, 0.0)
        con.execute("UPDATE fundamentals SET period_end=DATE '2024-03-31'")
        assert totals() == (2, 1, 1, 1, 0.7)
        con.execute("UPDATE filings SET accepted_at=TIMESTAMPTZ '2024-05-01 05:00:00+00'")
        assert totals() == (2, 1, 0, 0, 0.0)
        con.execute("UPDATE shares_outstanding SET accepted_at=NULL")
        assert totals() == (2, 0, 0, 0, 0.0)
        con.execute(
            "UPDATE shares_outstanding SET flags=['unit_error'], accepted_at=TIMESTAMPTZ '2024-04-04 13:00:00+00'"
        )
        assert totals() == (2, 0, 0, 0, 0.0)
        with pytest.raises(ValueError, match="one dated"):
            quality.research_coverage(found, pl.concat([sample, sample]))


def test_exit_exposure_shocks_only_unpriced_exits():
    import duckdb

    from usequity.diagnostics import quality

    sample = pl.DataFrame(
        dict(trade_date=[date(2024, 5, 1)] * 2, security_id=["A", "B"], weight=[0.7, 0.3])
    )
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE security_attributes AS SELECT 'A' security_id,'OLD' symbol,NULL::DATE start_date,NULL::DATE end_date;
            CREATE TABLE returns AS SELECT 'OLD' symbol, DATE '2024-05-01' trade_date,
              'worthless' delisting_basis,-1.0::DOUBLE delisting_return, []::VARCHAR[] flags;
            CREATE TABLE security_events AS SELECT id security_id,id symbol,DATE '2024-05-01' last_trade,
              'bankruptcy' reason,DATE '2024-05-02' event_date,'delisting' event_type FROM (VALUES ('A'),('B')) t(id)
        """)
        actual = quality.exit_exposure(sql.Views(con, 1, (), {}), sample)
        assert actual.select(
            "valuation", "no_recovery", "half_recovery", "full_recovery"
        ).rows() == [("unestimated", -0.7, -0.7, -0.7), ("missing", -0.3, -0.15, 0.0)]


def test_verify_counts_hidden_owners_and_notes_even_without_transactions():
    import duckdb

    from usequity.diagnostics import quality

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE filings AS SELECT 'X' cik, 'A' accession, TIMESTAMP '2024-01-05' accepted_at;
            CREATE TABLE insider_owners AS SELECT 'X' cik, acc AS accession FROM (VALUES ('A'),('B'),('B')) t(acc);
            CREATE TABLE insider_footnotes AS SELECT 'Y' cik, 'A' accession
        """)
        groups = quality.review(
            sql.Views(con, 1, ("filings", "insider_owners", "insider_footnotes"), {})
        )
        assert groups["insider_owners"] == [dict(records=3, hidden_records=2, hidden_filings=1)]
        assert groups["insider_footnotes"] == [dict(records=1, hidden_records=1, hidden_filings=1)]


def test_delisting_gaps_separate_the_filing_reason_from_the_missing_input():
    import duckdb

    from usequity.diagnostics import quality

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE securities AS SELECT id security_id,'CS' asset_type
              FROM (VALUES ('A'),('B'),('C'),('D'),('E')) t(id);
            CREATE TABLE security_events AS SELECT security_id,security_id symbol,
              DATE '2024-01-03' last_trade,'merger' reason,DATE '2024-01-05' event_date,
              'delisting' event_type,NULL cik,NULL successor,NULL accession FROM securities;
            CREATE TABLE security_attributes AS SELECT security_id,security_id||'1' symbol,
              NULL::DATE start_date, NULL::DATE end_date FROM securities;
            CREATE TABLE returns AS SELECT symbol, DATE '2024-01-03' trade_date,
              NULL delisting_basis, IF(security_id='E',0.0,NULL) delisting_return,
              ['delisting_return_missing'] flags FROM security_attributes WHERE security_id!='D';
            CREATE TABLE corporate_actions AS SELECT symbol, recipient new_symbol,
              'stock_merger' action_type,DATE '2024-01-05' ex_date,0 seq,1.0 new_shares,
              10.0 cash,'USD' currency,'alpaca' source
              FROM (VALUES ('A1','125CVR123'),('B',NULL),('C','BUY')) t(symbol,recipient)
        """)
        gaps = quality.delisting_gaps(sql.Views(con, 1, (), {}))
        assert gaps.select("security_id", "obstacle").rows() == [
            ("A", "contingent_right"),
            ("B", "recipient_identity"),
            ("C", "recipient_quote"),
            ("D", "terminal_row"),
        ]
        assert gaps["last_symbol"][0] == "A1" and gaps["cash"][0] == 10.0
