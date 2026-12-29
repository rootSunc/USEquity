from datetime import date

import polars as pl

from usequity.datasets.securities import ids
from usequity.datasets.securities.rekey import migrate, owes_ids
from usequity.datasets.securities.source import ATTRIBUTES_SCHEMA, SECURITIES_SCHEMA
from usequity.maintenance.upgrade import migrations
from usequity.market import REGISTRY

TODAY = date(2026, 12, 9)


def _securities(rows: list[tuple]) -> pl.DataFrame:
    """(security_id, symbol, type, exchange, share_class_figi)."""
    return pl.DataFrame(
        [
            {
                "security_id": sid,
                "symbol": symbol,
                "asset_type": kind,
                "exchange": exchange,
                "share_class_figi": figi,
                "active": True,
                "source": "massive",
            }
            for sid, symbol, kind, exchange, figi in rows
        ],
        schema=SECURITIES_SCHEMA,
    )


def _attributes(rows: list[tuple]) -> pl.DataFrame:
    """(symbol, start, end, security_id[, line])."""
    return pl.DataFrame(
        [
            {
                "symbol": row[0],
                "start_date": row[1],
                "end_date": row[2],
                "security_id": row[3],
                "start_basis": "unknown" if row[1] is None else "stated",
                "status": "listed" if row[2] is None else "renamed",
                "line": row[4] if len(row) > 4 else "regular",
            }
            for row in rows
        ],
        schema=ATTRIBUTES_SCHEMA,
    )


def test_an_identifier_hashes_the_first_ticker_and_start_whatever_the_build_called_it():
    securities = _securities(
        [
            ("US0000001", "NEW", "PFD", "XNYS", None),
            ("BBG000000001", "FIG", "CS", "XNAS", "BBG000000001"),
        ]
    )
    attributes = _attributes(
        [
            ("OLD", None, date(2021, 2, 28), "US0000001"),
            ("NEW", date(2021, 3, 1), None, "US0000001"),
            ("OLDw", date(2010, 1, 1), date(2010, 2, 1), "US0000001", "when_issued"),
            ("FIG", None, None, "BBG000000001"),
        ]
    )
    found = ids.keys(securities, attributes)
    assert found == {"US0000001": ids.mint("OLD", "unknown")}
    assert found["US0000001"].startswith("US") and len(found["US0000001"]) == 12
    # Another build that numbered it differently gives the same identifier.
    again = ids.keys(
        securities.with_columns(pl.col("security_id").replace({"US0000001": "US0000099"})),
        attributes.with_columns(pl.col("security_id").replace({"US0000001": "US0000099"})),
    )
    assert again == {"US0000099": found["US0000001"]}


def test_a_shared_key_is_widened_by_type_and_exchange_then_latest_ticker():
    securities = _securities(
        [
            ("US0000001", "AAA", "PFD", "XNYS", None),
            ("US0000002", "AAA.PRB", "WARRANT", "XNYS", None),
            ("US0000003", "BBB", "PFD", "XNYS", None),
            ("US0000004", "CCC", "PFD", "XNYS", None),
        ]
    )
    attributes = _attributes(
        [
            ("AAA", None, None, "US0000001"),
            ("AAA", None, None, "US0000002"),  # (not a valid lake, but a shared key)
            ("BBB", None, None, "US0000003"),
            ("BBB", None, None, "US0000004"),
        ]
    )
    found = ids.keys(securities, attributes)
    assert found["US0000001"] == ids.mint("AAA", "unknown", "PFD", "XNYS")
    assert found["US0000002"] == ids.mint("AAA", "unknown", "WARRANT", "XNYS")
    assert found["US0000003"] == ids.mint("BBB", "unknown", "PFD", "XNYS", "BBB")
    assert found["US0000004"] == ids.mint("BBB", "unknown", "PFD", "XNYS", "CCC")
    assert len(set(found.values())) == 4


def test_identifiers_the_sources_no_longer_support_become_aliases():
    hashed = ids.mint("LATE", "unknown")
    previous = _attributes(
        [
            ("LATE", None, None, hashed),  # gains a FIGI
            ("LOST", None, None, "BBG000000002"),  # loses its FIGI
            ("SAME", None, None, ids.mint("SAME", "unknown")),
        ]
    )
    securities = _securities(
        [
            ("BBG000000003", "LATE", "CS", "XNAS", "BBG000000003"),
            ("US0000001", "LOST", "CS", "XNAS", None),
            ("US0000002", "SAME", "CS", "XNAS", None),
        ]
    )
    attributes = _attributes(
        [
            ("LATE", None, None, "BBG000000003"),
            ("LOST", None, None, "US0000001"),
            ("SAME", None, None, "US0000002"),
        ]
    )
    stored = pl.DataFrame(
        [
            # Points at an identifier that is itself retired now: follows it.
            {
                "alias": "US0001234",
                "security_id": hashed,
                "since": date(2026, 1, 1),
                "reason": "id_rule",
            },
            # Back in use: no longer an alias.
            {
                "alias": "BBG000000003",
                "security_id": hashed,
                "since": date(2026, 1, 1),
                "reason": "figi_lost",
            },
            # Its security left the sources and nothing holds its tickers: dropped.
            {
                "alias": "US0008492",
                "security_id": "USFBEF417477",
                "since": date(2026, 1, 1),
                "reason": "id_rule",
            },
        ],
        schema=ids.ALIASES_SCHEMA,
    )
    securities, attributes, aliases = ids.assign(
        securities, attributes, previous=previous, aliases=stored, today=TODAY
    )
    lost = ids.mint("LOST", "unknown")
    assert sorted(securities["security_id"].to_list()) == sorted(
        ["BBG000000003", lost, ids.mint("SAME", "unknown")]
    )
    found = {
        row["alias"]: (row["security_id"], row["reason"]) for row in aliases.iter_rows(named=True)
    }
    assert found == {
        hashed: ("BBG000000003", "figi_gained"),
        "BBG000000002": (lost, "figi_lost"),
        "US0001234": ("BBG000000003", "id_rule"),
    }
    assert ids.resolve(aliases, ["US0001234", lost]) == ["BBG000000003", lost]


def test_an_alias_made_again_keeps_its_day():
    def table(*rows):
        return pl.DataFrame(rows, schema=ids.ALIASES_SCHEMA, orient="row")

    stored = table(("US1", "BBG1", TODAY, "figi_gained"), ("US2", "BBG2", TODAY, "figi_gained"))
    later = date(TODAY.year + 1, 1, 1)
    again = table(("US1", "BBG1", later, "key_changed"), ("US2", "BBG3", later, "figi_changed"))
    assert ids.dated(again, stored).rows() == [
        ("US1", "BBG1", TODAY, "figi_gained"),
        ("US2", "BBG3", later, "figi_changed"),
    ]
    assert ids.dated(again, None).equals(again)


def test_the_migration_hashes_lake_only_identifiers_everywhere(tmp_path):
    from equitylake_core.lake import Lake

    root = tmp_path / "lake"
    lake = Lake.init(root, REGISTRY)
    securities = _securities(
        [
            ("US0000001", "NEW", "PFD", "XNYS", None),
            ("BBG000000001", "FIG", "CS", "XNAS", "BBG000000001"),
        ]
    )
    attributes = _attributes(
        [
            ("OLD", None, date(2021, 2, 28), "US0000001"),
            ("NEW", date(2021, 3, 1), None, "US0000001"),
            ("FIG", None, None, "BBG000000001"),
        ]
    )
    events = pl.DataFrame(
        {
            "security_id": ["US0000001", "BBG000000001"],
            "event_date": [date(2021, 3, 1), date(2022, 1, 3)],
            "event_type": ["rename", "delisting"],
            "symbol": ["OLD", "FIG"],
            "new_symbol": ["NEW", None],
            "reason": [None, "continues"],
            "successor": [None, "US0000001"],
        },
        schema_overrides={"event_date": pl.Date},
    )
    with lake.write() as write:
        write.put("securities", securities)
        write.put("security_attributes", attributes)
        write.put("security_events", events)
        write.commit()
    assert owes_ids(lake)
    assert "security-ids" in [item.id for item in migrations(root) if item.needed and item.needed()]
    report = migrate(lake, apply=True)
    new = ids.mint("OLD", "unknown")
    assert report["affected"] == 1 and report["minted"] == 1
    lake = Lake(root, REGISTRY)
    assert not owes_ids(lake)
    assert sorted(Lake.load(lake, "securities")["security_id"].to_list()) == sorted(
        [new, "BBG000000001"]
    )
    assert set(Lake.load(lake, "security_attributes")["security_id"]) == {new, "BBG000000001"}
    stored = Lake.load(lake, "security_events").sort("event_date")
    assert stored["security_id"].to_list() == [new, "BBG000000001"]
    assert stored["successor"].to_list() == [None, new]
    aliases = Lake.load(lake, "security_aliases")
    assert aliases.select("alias", "security_id", "reason").rows() == [
        ("US0000001", new, "id_rule")
    ]
