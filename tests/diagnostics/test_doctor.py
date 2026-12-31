"""``useq doctor`` on a lake in a temporary directory, without the real scheduler."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import config, health, schedule, versions
from usequity.cli import main
from usequity.diagnostics import doctor
from usequity.maintenance import upgrade


@pytest.fixture
def root(tmp_path):
    target = tmp_path / "lake"
    try:
        assert main(["--root", str(target), "init"]) == 0
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    return target


@pytest.fixture(autouse=True)
def nothing_scheduled(monkeypatch):
    """Every platform answers like one with a scheduler and no job for this lake."""
    monkeypatch.setattr(schedule, "installed", lambda root: None)


def states(root) -> dict[str, str]:
    return {check.name: check.state for check in doctor.checks(root)}


def test_a_new_lake_passes_with_warnings(root, capsys):
    assert main(["--root", str(root), "doctor"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == "all checks passed"
    found = states(root)
    assert found["python"] == found["packages"] == found["lake"] == found["format"] == "ok"
    # No credentials: nothing fills daily_bars.
    assert found["config"] == "warn"
    assert found["schedule"] == "warn"
    assert "not scheduled" in out


def test_no_lake_fails_and_skips_what_needs_one(tmp_path, capsys):
    assert main(["--root", str(tmp_path / "nowhere"), "doctor"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  lake" in out and "useq init" in out
    assert out.splitlines()[-1] == "1 check(s) failed: lake"
    found = states(tmp_path / "nowhere")
    assert found["format"] == found["schedule"] == "skip"


def test_a_directory_that_is_not_a_lake_fails(tmp_path):
    assert states(tmp_path)["lake"] == "fail"


def test_an_owed_migration_fails(root, monkeypatch, capsys):
    owed = SimpleNamespace(id="m0001-example", title="an example")
    monkeypatch.setattr(upgrade, "owed", lambda path: [owed])
    assert main(["--root", str(root), "doctor"]) == 1
    assert "m0001-example: run `useq upgrade --apply`" in capsys.readouterr().out


def test_unreadable_settings_fail(root, tmp_path, monkeypatch):
    broken = tmp_path / "credentials.toml"
    broken.write_text("[alpaca\n", encoding="utf-8")
    monkeypatch.setenv(config.CREDENTIALS_ENV, str(broken))
    assert states(root)["config"] == "fail"


def test_a_bar_source_makes_config_ok(root, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret")
    check = next(c for c in doctor.checks(root) if c.name == "config")
    assert check.state == "ok" and "alpaca" in check.detail


def test_a_missing_package_fails(root, monkeypatch):
    monkeypatch.setattr(
        versions, "running", lambda: {"usequity": "1.0.0", "equitylake-core": "not installed"}
    )
    assert states(root)["packages"] == "fail"


def test_an_incompatible_core_version_fails(root, monkeypatch):
    from packaging.requirements import Requirement

    monkeypatch.setattr(
        versions, "running", lambda: {"usequity": "1.2.0", "equitylake-core": "0.4.1"}
    )
    monkeypatch.setattr(
        doctor,
        "_declared_requirements",
        lambda package="usequity": {"equitylake-core": Requirement("equitylake-core>=0.5.0,<0.6")},
    )
    check = next(c for c in doctor.checks(root) if c.name == "packages")
    assert check.state == "fail"
    assert "0.4.1 does not satisfy" in check.detail


def test_stale_package_metadata_warns(root, monkeypatch):
    from usequity import __version__

    monkeypatch.setattr(
        versions, "running", lambda: {"usequity": "0.0.1@abc", "equitylake-core": "0.5.0"}
    )
    monkeypatch.setattr(doctor, "_declared_requirements", lambda package="usequity": {})
    check = next(c for c in doctor.checks(root) if c.name == "packages")
    assert check.state == "warn"
    assert f"differs from source {__version__}" in check.detail


class _Installed:
    kind = "test"
    name = "usequity.tick.test"
    argv = ["/opt/usequity", "--root", "/lake", "schedule", "tick", "--at", "06:30"]

    def __init__(self, active: bool, error: str | None = None):
        self.seen = {"active": active, "owned": True, "error": error}

    def observe(self):
        return self.seen


def test_a_timer_defined_but_not_active_fails(root, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "installed", lambda path: _Installed(False))
    assert states(root)["schedule"] == "fail"
    monkeypatch.setattr(schedule, "installed", lambda path: _Installed(False, "cannot read"))
    assert states(root)["schedule"] == "fail"
    monkeypatch.setattr(schedule, "installed", lambda path: _Installed(True))
    active = {"usequity": "1.0.0@abc", "equitylake-core": "0.3.4"}
    monkeypatch.setattr(versions, "running", lambda: dict(active))
    pinned = active.copy()
    monkeypatch.setattr(schedule, "installed_from", lambda executable, package: pinned.get(package))
    check = next(c for c in doctor.checks(root) if c.name == "schedule")
    assert check.state == "ok"
    assert (
        check.detail
        == "usequity.tick.test daily from 06:30 New York, runs usequity 1.0.0@abc, equitylake-core 0.3.4"
    )
    pinned["equitylake-core"] = "0.3.1"
    assert states(root)["schedule"] == "warn"
    pinned.pop("equitylake-core")
    assert states(root)["schedule"] == "warn"


def test_a_probe_that_raises_is_a_failure_not_a_crash(root, monkeypatch):
    def broken(path):
        raise OSError("disk went away")

    monkeypatch.setattr(upgrade, "owed", broken)
    check = next(c for c in doctor.checks(root) if c.name == "format")
    assert check.state == "fail" and "disk went away" in check.detail


def test_schedule_status_distinguishes_installed_versions_and_earlier_run(
    root, monkeypatch, capsys
):
    monkeypatch.setattr(schedule, "installed", lambda path: _Installed(True))
    pinned = {"usequity": "1.0.0@abc", "equitylake-core": "0.3.4"}
    monkeypatch.setattr(schedule, "installed_from", lambda exe, name: pinned[name])
    previous = {"usequity": "1.0.0@old", "equitylake-core": "0.3.1"}
    run = dict(started="2026-12-01", status="success", snapshots=1, code=previous)
    monkeypatch.setattr(health, "runs", lambda lake, last: [run])
    assert main(["--root", str(root), "schedule", "status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "usequity 1.0.0@abc, equitylake-core 0.3.4" in lines[-2]
    assert "usequity 1.0.0@old, equitylake-core 0.3.1" in lines[-1]
