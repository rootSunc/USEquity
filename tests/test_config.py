"""Settings belong to the lake, credentials to the person, and neither to the project."""

from __future__ import annotations

import pytest

from usequity import config
from usequity.cli import main


@pytest.fixture
def credentials(tmp_path, monkeypatch):
    path = tmp_path / "credentials.toml"
    path.write_text(
        '[alpaca]\napi_key = "k"\napi_secret = "s"\n\n[massive]\napi_key = "m"\n', encoding="utf-8"
    )
    monkeypatch.setenv(config.CREDENTIALS_ENV, str(path))
    return path


def test_no_credentials_means_only_the_sources_that_need_none(tmp_path):
    found = config.policies(tmp_path)
    assert sorted(found) == ["openfigi"]
    assert found["openfigi"].min_interval == 2.5
    assert "X-OPENFIGI-APIKEY" not in found["openfigi"].headers


def test_an_openfigi_key_makes_it_faster(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENFIGI_API_KEY", "f")
    found = config.policies(tmp_path)["openfigi"]
    assert found.min_interval == 0.25 and found.headers["X-OPENFIGI-APIKEY"] == "f"


def test_a_source_with_credentials_is_used(tmp_path, credentials):
    found = config.policies(tmp_path)
    assert sorted(found) == ["alpaca", "massive", "openfigi"]
    assert found["alpaca"].headers == {"APCA-API-KEY-ID": "k", "APCA-API-SECRET-KEY": "s"}
    assert found["massive"].headers == {"Authorization": "Bearer m"}


def test_the_environment_wins_over_the_file(tmp_path, credentials, monkeypatch):
    monkeypatch.setenv("MASSIVE_API_KEY", "from-env")
    assert config.policies(tmp_path)["massive"].headers == {"Authorization": "Bearer from-env"}


def test_half_a_credential_is_none(tmp_path, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "k")
    (state,) = [s for s in config.source_states(tmp_path) if s.name == "alpaca"]
    assert not state.used and "APCA_API_SECRET_KEY" in state.reason


def test_the_lake_can_turn_a_source_off(tmp_path, credentials):
    (tmp_path / config.LAKE_FILE).write_text("[sources.massive]\nenabled = false\n")
    assert sorted(config.policies(tmp_path)) == ["alpaca", "openfigi"]
    (state,) = [s for s in config.source_states(tmp_path) if s.name == "massive"]
    assert state.reason == "turned off in lake.toml"


def test_a_broken_settings_file_is_named(tmp_path):
    (tmp_path / config.LAKE_FILE).write_text("[sources\n")
    with pytest.raises(config.ConfigError, match="lake.toml"):
        config.policies(tmp_path)


def test_credentials_left_in_the_working_directory_are_pointed_out(tmp_path, monkeypatch):
    legacy = tmp_path / "sources.local.toml"
    legacy.write_text('[alpaca]\napi_key = "k"\n')
    monkeypatch.setattr(config, "LEGACY_SOURCES", legacy)
    with pytest.raises(config.ConfigError, match="no longer read"):
        config.policies(tmp_path)


def test_init_writes_settings_once_and_config_reports(tmp_path, credentials, capsys):
    root = tmp_path / "lake"
    assert main(["--root", str(root), "init"]) == 0
    settings = root / config.LAKE_FILE
    assert "Credentials are not kept here" in settings.read_text()
    settings.write_text("[sources.massive]\nenabled = false\n")
    assert main(["--root", str(root), "init"]) == 0
    assert settings.read_text() == "[sources.massive]\nenabled = false\n"
    capsys.readouterr()
    assert main(["--root", str(root), "config"]) == 0
    out = capsys.readouterr().out
    assert "alpaca: used" in out and "massive: not used, turned off in lake.toml" in out
    assert '"k"' not in out and "Bearer" not in out
