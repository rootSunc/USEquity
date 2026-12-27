"""Plugins: found by entry point, added after the built-in vendors, refused when they do not fit."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from usequity import access, market, plugins
from usequity.plugins import Plugin, PluginError
from usequity.sources import Info

VENDOR = Info(
    name="extra",
    title="An extra source",
    url="https://example.com/",
    official=False,
    redistributable=False,
    credentials={},
    min_interval=1.0,
    limits="none",
    headers=lambda values: {},
    opt_in=True,
)


def _with(monkeypatch, *found: Plugin) -> None:
    monkeypatch.setattr(
        market, "installed", lambda: {plugin.vendor.name: plugin for plugin in found}
    )


def test_a_plugin_vendor_is_tried_after_the_built_in_candidates(monkeypatch):
    _with(monkeypatch, Plugin(VENDOR, roles={"daily_bars": ("primary",)}))
    assert market.vendors()["extra"] is VENDOR
    bars = {use.role: use.candidates for use in market.roles()["daily_bars"]}
    assert bars == {"primary": ("alpaca", "extra"), "verify": ("massive",)}
    assert market.BUILT_IN_ROLES["daily_bars"][0].candidates == ("alpaca",)


@pytest.mark.parametrize(
    ("plugin", "message"),
    [
        (Plugin(VENDOR, roles={"nothing": ("primary",)}), "nothing is not a dataset"),
        (Plugin(VENDOR, roles={"daily_bars": ("supplement",)}), "daily_bars has no role"),
    ],
)
def test_roles_that_do_not_fit_are_refused(monkeypatch, plugin, message):
    _with(monkeypatch, plugin)
    with pytest.raises(PluginError, match=message):
        market.roles()


def test_a_plugin_may_not_replace_a_built_in_vendor(monkeypatch):
    _with(monkeypatch, Plugin(market.BUILT_IN_VENDORS["alpaca"]))
    with pytest.raises(PluginError, match="built in"):
        market.vendors()


def test_only_plugin_objects_load(monkeypatch):
    point = SimpleNamespace(name="bad", value="bad:THING", load=lambda: object())
    monkeypatch.setattr(plugins, "entry_points", lambda group: [point])
    plugins.installed.cache_clear()
    try:
        with pytest.raises(PluginError, match="not a usequity Plugin"):
            plugins.installed()
    finally:
        plugins.installed.cache_clear()


def test_a_turned_on_source_that_is_not_installed_is_reported(monkeypatch, tmp_path):
    _with(monkeypatch)
    (tmp_path / "lake.toml").write_text("[sources.extra]\nenabled = true\n")
    states = {state.name: state for state in access.source_states(tmp_path)}
    assert not states["extra"].used
    assert "not installed" in states["extra"].reason
