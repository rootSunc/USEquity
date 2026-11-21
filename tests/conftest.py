from __future__ import annotations

import pytest

from usequity import config
from usequity.config import CREDENTIALS_ENV


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test that reaches for the network fails instead of asking a real source."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to reach the network")

    monkeypatch.setattr("urllib.request.urlopen", refuse)


@pytest.fixture(autouse=True)
def no_configured_sources(monkeypatch, tmp_path):
    """No test reads the developer's credentials or reaches a real source."""
    monkeypatch.setenv(CREDENTIALS_ENV, str(tmp_path / "no-credentials.toml"))
    monkeypatch.setattr(config, "LEGACY_SOURCES", tmp_path / "no-legacy-sources.toml")
    for variable in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "MASSIVE_API_KEY", "SEC_USER_AGENT"):
        monkeypatch.delenv(variable, raising=False)
