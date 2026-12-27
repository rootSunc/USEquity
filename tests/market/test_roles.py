"""Every role of every dataset is filled by a usable vendor, or said to be empty and why."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path

import pytest
from equitylake_core.spec import DatasetSpec

from usequity import config
from usequity.cli import main
from usequity.datasets import __path__ as datasets_path
from usequity.market import REGISTRY, roles, vendors
from usequity.roles import RoleError, Use, lost, primary, resolve, sources_for

BARS = (
    Use("primary", ("alpaca", "yahoo"), gives="bars", without="no bars"),
    Use("verify", ("massive",), gives="a check", without="no check"),
)


def test_the_first_usable_candidate_fills_a_role():
    found = resolve({"bars": BARS}, {"alpaca": "no credentials", "yahoo": "", "massive": ""}, {})
    assert primary(found, "bars") == "yahoo"
    assert sources_for(found, "bars") == {"yahoo", "massive"}
    assert lost(found) == []


def test_an_empty_role_says_what_is_lost_and_why():
    found = resolve({"bars": BARS}, {"alpaca": "", "massive": "no credentials"}, {})
    (empty,) = [item for item in found if item.source is None]
    assert empty.reason == "massive: no credentials"
    assert lost(found) == ["bars: no verify source, so no check"]


def test_a_lake_names_a_candidate_or_leaves_a_role_empty():
    usable = {"alpaca": "", "yahoo": "", "massive": ""}
    settings = {"datasets": {"bars": {"primary": "yahoo", "verify": False}}}
    found = resolve({"bars": BARS}, usable, settings)
    assert primary(found, "bars") == "yahoo"
    assert [item.reason for item in found] == ["named in lake.toml", "left empty in lake.toml"]


def test_a_named_vendor_that_cannot_be_asked_leaves_the_role_empty():
    settings = {"datasets": {"bars": {"primary": "yahoo"}}}
    found = resolve(
        {"bars": BARS}, {"alpaca": "", "yahoo": "not installed", "massive": ""}, settings
    )
    assert primary(found, "bars") is None


@pytest.mark.parametrize(
    "settings, message",
    [
        ({"datasets": {"nothing": {}}}, "no dataset with sources: nothing"),
        ({"datasets": {"bars": {"supplement": "x"}}}, "bars has no role supplement"),
        ({"datasets": {"bars": {"verify": "alpaca"}}}, "only massive can fill it"),
    ],
)
def test_settings_that_do_not_fit_are_refused(settings, message):
    with pytest.raises(RoleError, match=message):
        resolve({"bars": BARS}, {}, settings)


def test_every_declared_candidate_is_a_known_vendor_and_every_dataset_has_one_primary():
    known = vendors()
    for dataset, uses in roles().items():
        assert dataset in REGISTRY
        assert [use.role for use in uses].count("primary") == 1, dataset
        for use in uses:
            assert set(use.candidates) <= set(known), (dataset, use.role)


def test_every_dataset_spec_is_registered():
    declared = set()
    for root in datasets_path:
        for path in sorted(Path(root).glob("*/spec.py")):
            module = import_module(f"usequity.datasets.{path.parent.name}.spec")
            for value in vars(module).values():
                if isinstance(value, DatasetSpec):
                    declared.add(value.name)
                    assert value.name in REGISTRY, f"register {value.name} in usequity.market"
                    assert REGISTRY[value.name] is value
    assert declared == set(REGISTRY.names())


def test_ticker_date_facts_resolve_security_ids_at_read_time():
    for spec in REGISTRY:
        if "symbol" in spec.key and spec.time in spec.key:
            assert "security_id" not in spec.columns, spec.name


def test_sources_lists_vendors_and_roles(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("APCA_API_KEY_ID", "k")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "s")
    root = tmp_path / "lake"
    root.mkdir()
    (root / config.LAKE_FILE).write_text("[datasets.securities]\nsupplement = false\n")
    assert main(["--root", str(root), "sources"]) == 0
    out = capsys.readouterr().out
    assert "alpaca    usable" in out and "massive   not usable" in out
    assert "without it: security identity is not rebuilt" in out
    assert "left empty in lake.toml" in out
