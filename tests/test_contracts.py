"""Contracts generated from spec.py stay pinned, with a schema version."""

from __future__ import annotations

import json
from pathlib import Path

from usequity import REGISTRY, __version__
from usequity.contracts import FORMAT, FORMAT_VERSION, build, committed, dump, path_for

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "contracts" / "migrations"


def test_the_committed_contract_is_generated_from_the_specs():
    live = build()
    stored = committed()
    assert stored == live
    assert path_for().read_text(encoding="utf-8") == dump(live)
    assert live["format"] == FORMAT
    assert live["format_version"] == FORMAT_VERSION
    assert live["package_version"] == __version__
    assert set(live["datasets"]) == set(REGISTRY.names())
    for name, record in live["datasets"].items():
        spec = REGISTRY[name]
        assert record["schema_version"] == spec.schema_version >= 1
        assert record["contract_fingerprint"] == spec.contract_fingerprint
        assert record["columns"] == dict(spec.columns)
        assert record["key"] == list(spec.key)


def test_a_shape_change_from_the_previous_contract_raises_the_schema_version():
    previous = _previous()
    if previous is None:
        return
    current = build()
    for name, now in current["datasets"].items():
        old = previous["datasets"].get(name)
        if old is None:
            continue
        if _shape(old) != _shape(now):
            assert now["schema_version"] > old["schema_version"], name
            note = MIGRATIONS / current["package_version"] / f"{name}.md"
            assert note.is_file(), f"{name}: write {note.relative_to(ROOT)}"


def test_read_semantics_are_part_of_the_contract():
    live = build()
    assert live["reads"]["adjust"] == ["hfq", "qfq", "total_return"]
    assert live["reads"]["as_of"] == "available"
    assert "listed_common" in live["reads"]["universe"]
    assert live["reads"]["liquid"]["previous_sessions"] == 21
    assert live["reads"]["liquid"]["group_by"] == "security_id"
    assert live["reads"]["receipt_version"] == 2
    inputs = live["reads"]["inputs"]
    assert inputs["availability_lookup"] == "as_of_or_fact_collapse"
    assert inputs["fundamentals_as_of"] == ["filings", "financial_facts"]
    assert "shares_outstanding" in inputs["universe"]["market_cap"]
    assert "securities" not in inputs["universe"]["liquid"]
    assert live["macro_version"]
    bars = live["datasets"]["daily_bars"]
    assert bars["prices"] == ["open", "high", "low", "close", "last", "vwap"]
    facts = live["datasets"]["financial_facts"]
    assert facts["available"] is not None


def _shape(record: dict) -> dict:
    return {
        "columns": record["columns"],
        "key": record["key"],
        "available": record["available"],
        "fact": record["fact"],
        "prices": record["prices"],
        "interval": record["interval"],
        "unique": record["unique"],
    }


def _previous() -> dict | None:
    folder = ROOT / "contracts"
    versions = sorted(
        path.stem[1:] for path in folder.glob("v*.json") if path.stem[1:] != __version__
    )
    if not versions:
        return None
    return json.loads((folder / f"v{versions[-1]}.json").read_text(encoding="utf-8"))
