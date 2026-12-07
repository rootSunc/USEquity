"""``usequity doctor`` on a lake in a temporary directory, without the real scheduler."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import config, doctor, schedule, upgrade, versions
from usequity.cli import main


@pytest.fixture
def root(tmp_path):
    target = tmp_path / "lake"
    try:
        assert main(["--root", str(target), "init"]) == 0
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    return target


@pytest.fixture(autouse=True)
def nothing_scheduled(monkeypatch, tmp_path):
    """Every platform answers like one with a scheduler and no job for this lake."""
    monkeypatch.setattr(schedule, "supported", lambda: True)
    job = schedule.Job("usequity.update.test", tmp_path / "no-job.plist", [], "06:30")
    monkeypatch.setattr(schedule, "installed", lambda root: (job, False))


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
    assert "FAIL  lake" in out and "usequity init" in out
    assert out.splitlines()[-1] == "1 check(s) failed: lake"
    found = states(tmp_path / "nowhere")
    assert found["format"] == found["schedule"] == "skip"


def test_a_directory_that_is_not_a_lake_fails(tmp_path):
    assert states(tmp_path)["lake"] == "fail"


def test_an_owed_migration_fails(root, monkeypatch, capsys):
    owed = SimpleNamespace(id="m0001-example", title="an example")
    monkeypatch.setattr(upgrade, "owed", lambda path: [owed])
    assert main(["--root", str(root), "doctor"]) == 1
    assert "m0001-example: run `usequity upgrade --apply`" in capsys.readouterr().out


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
        versions, "running", lambda: {"usequity": "0.2.0", "equitylake-core": "not installed"}
    )
    assert states(root)["packages"] == "fail"


def test_a_job_defined_but_not_loaded_fails(root, monkeypatch, tmp_path):
    plist = tmp_path / "job.plist"
    plist.write_bytes(b"")
    job = schedule.Job("usequity.update.test", plist, [], "06:30")
    monkeypatch.setattr(schedule, "installed", lambda path: (job, False))
    assert states(root)["schedule"] == "fail"
    monkeypatch.setattr(schedule, "installed", lambda path: (job, True))
    monkeypatch.setattr(schedule, "scheduled_command", lambda found: None)
    assert states(root)["schedule"] == "ok"


def test_unsupported_platform_is_reported_not_failed(root, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "supported", lambda: False)
    assert main(["--root", str(root), "doctor"]) == 0
    assert "unsupported on this platform" in capsys.readouterr().out


def test_a_probe_that_raises_is_a_failure_not_a_crash(root, monkeypatch):
    def broken(path):
        raise OSError("disk went away")

    monkeypatch.setattr(upgrade, "owed", broken)
    check = next(c for c in doctor.checks(root) if c.name == "format")
    assert check.state == "fail" and "disk went away" in check.detail
