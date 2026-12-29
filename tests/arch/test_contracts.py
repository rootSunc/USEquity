"""Contracts generated from spec.py stay pinned, with a schema version."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from usequity import REGISTRY, __version__
from usequity.contracts import (
    FORMAT,
    FORMAT_VERSION,
    build,
    committed,
    dump,
    path_for,
    previous,
    validate_change,
)

ROOT = Path(__file__).resolve().parents[2]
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


def _baseline():
    # Selected pre-release records for exercising migration checks.
    return json.loads((ROOT / "tests/fixtures/contract-baseline.json").read_text(encoding="utf-8"))


def test_changed_contracts_require_versions_and_migration_notes():
    prior = previous(ROOT / "contracts", __version__) or _baseline()
    for name in validate_change(prior, build()):
        note = MIGRATIONS / __version__ / f"{name}.md"
        assert note.is_file(), f"{name}: write {note.relative_to(ROOT)}"


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("key", ["symbol"]),
        ("columns", {"trade_date": "TIMESTAMP"}),
        ("time", "another_day"),
        ("partition", "year"),
        ("sort", ["trade_date"]),
        ("order", ["symbol"]),
        ("available", "accepted_at"),
        ("rules", []),
        ("rule_version", 3),
        ("fact", ["symbol"]),
        ("interval", {"start": "trade_date"}),
        ("prices", []),
        ("unique", False),
    ],
)
def test_unversioned_dataset_break_is_rejected(field, replacement):
    old = _baseline()
    new = deepcopy(old)
    record = new["datasets"]["daily_bars"]
    assert record[field] != replacement
    record[field] = replacement
    with pytest.raises(ValueError, match="daily_bars.*schema_version"):
        validate_change(old, new)
    record["schema_version"] += 1
    assert validate_change(old, new) == {"daily_bars"}


@pytest.mark.parametrize("change", ["macro", "inputs"])
def test_a_macro_or_a_read_change_needs_a_reader_version(change):
    old = _baseline()
    new = deepcopy(old)
    if change == "macro":
        new["macro_version"] = "different SQL"
    else:
        new["reads"]["inputs"] = {"issuer_symbols": ["different"]}
    with pytest.raises(ValueError, match="reads.version"):
        validate_change(old, new)
    new["reads"]["version"] = 2
    assert validate_change(old, new) == {"receipts"}


def test_deleted_dataset_is_not_silently_skipped():
    old = _baseline()
    new = deepcopy(old)
    del new["datasets"]["financial_facts"]
    with pytest.raises(ValueError, match="financial_facts"):
        validate_change(old, new)


def test_previous_release_uses_numeric_versions_and_excludes_future_releases(tmp_path):
    for version in ("0.10", "0.9", "0.11", "1.0"):
        (tmp_path / f"v{version}.json").write_text(json.dumps({"package_version": version}))
    assert previous(tmp_path, "0.9") is None
    assert previous(tmp_path, "0.10")["package_version"] == "0.9"
    assert previous(tmp_path, "0.11")["package_version"] == "0.10"


def test_read_semantics_are_part_of_the_contract():
    live = build()
    assert live["reads"]["adjust"] == ["hfq", "qfq", "total_return", "split_only"]
    assert live["reads"]["as_of"] == "available"
    assert live["reads"]["macro_indicators"] == {"as_of": "unsupported", "end": "observation_date"}
    assert live["datasets"]["macro_indicators"]["available"] is None
    assert {"listed_common", "liquid_common"} <= set(live["reads"]["universe"])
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
