"""Credentials and pacing for the sources, from a local file or the environment.

The file is ``configs/sources.local.toml`` under the working directory, or the
one ``USEQUITY_SOURCES`` names. A source is used when its section says
``enabled = true`` and its credentials are present; an environment variable
wins over the file.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from equitylake_core.source import Policy

SOURCES_ENV = "USEQUITY_SOURCES"
DEFAULT_SOURCES = Path("configs") / "sources.local.toml"


def _sections(path: str | Path | None) -> dict:
    target = Path(path or os.environ.get(SOURCES_ENV) or DEFAULT_SOURCES)
    if not target.is_file():
        return {}
    with open(target, "rb") as handle:
        return tomllib.load(handle)


def policies(path: str | Path | None = None) -> dict[str, Policy]:
    """The sources that may be asked, by name."""
    sections = _sections(path)
    found: dict[str, Policy] = {}

    def secret(section: str, field: str, variable: str) -> str:
        return os.environ.get(variable) or str(sections.get(section, {}).get(field) or "")

    def enabled(section: str) -> bool:
        return bool(sections.get(section, {}).get("enabled"))

    key, secret_key = (
        secret("alpaca", "api_key", "APCA_API_KEY_ID"),
        secret("alpaca", "api_secret", "APCA_API_SECRET_KEY"),
    )
    if enabled("alpaca") and key and secret_key:
        # The free plan allows 200 requests a minute.
        found["alpaca"] = Policy(
            "alpaca",
            min_interval=0.35,
            headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret_key},
        )
    key = secret("massive", "api_key", "MASSIVE_API_KEY")
    if enabled("massive") and key:
        # The free plan allows 5 requests a minute.
        found["massive"] = Policy(
            "massive", min_interval=13.0, headers={"Authorization": f"Bearer {key}"}
        )
    return found
