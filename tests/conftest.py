from __future__ import annotations

import pytest

from usequity.config import SOURCES_ENV


@pytest.fixture(autouse=True)
def no_configured_sources(monkeypatch, tmp_path):
    """No test reads the developer's credentials or reaches a real source."""
    monkeypatch.setenv(SOURCES_ENV, str(tmp_path / "no-sources.toml"))
    for variable in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "MASSIVE_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
