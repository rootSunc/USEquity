"""Where a lake's settings and a person's credentials live, and which sources they allow.

Three things are kept apart:

* the project: code and dataset declarations, nothing personal;
* the lake: ``lake.toml`` in the lake directory says what this lake fetches
  and from where, and travels with the data;
* the person: credentials come from the environment or from
  ``~/.config/usequity/credentials.toml`` (``USEQUITY_CREDENTIALS`` names
  another file). They are never read from the lake or the working directory.

A vendor may be asked when its credentials are present, unless the lake's
``[sources.<name>]`` section says ``enabled = false``. Which vendor fills
which role for a dataset is :mod:`usequity.roles`.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

CREDENTIALS_ENV = "USEQUITY_CREDENTIALS"
DEFAULT_CREDENTIALS = Path("~/.config/usequity/credentials.toml")
LAKE_FILE = "lake.toml"
#: Where credentials were kept before they left the working directory.
LEGACY_SOURCES = Path("configs") / "sources.local.toml"

LAKE_TEMPLATE = """\
# What this lake fetches. Credentials are not kept here: see `usequity config`.

# A source is used when its credentials are present. Turn one off for the whole lake:
# [sources.massive]
# enabled = false
#
# Or leave one role of one dataset empty (`usequity sources` lists the roles):
# [datasets.daily_bars]
# verify = false
"""


DEMO_TEMPLATE = """\
# A demo lake: no keys. Bars, splits and dividends of a few tickers come from
# Yahoo (unofficial, today's tickers only); SEC filings and financials of the
# same companies need only a contact address (SEC_USER_AGENT, see
# `usequity config`). Add an Alpaca key for the whole market since 2016.

[sources.yahoo]
enabled = true

[watchlist]
symbols = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK.B", "JPM", "SPY"]

[sec]
# "watchlist": only the watchlist's issuers; "all": every listed company (3 GB first fill).
scope = "watchlist"
"""


class ConfigError(ValueError):
    """A settings file cannot be read or contains an invalid setting."""


def credentials_path() -> Path:
    """The credentials file: ``USEQUITY_CREDENTIALS``, else the one under ``~/.config``."""
    return Path(os.environ.get(CREDENTIALS_ENV) or DEFAULT_CREDENTIALS).expanduser()


def pacing_path() -> Path:
    """Where this person's processes share each source's request pacing.

    Beside the credentials file: a vendor limits a key, so every process asking
    with the same credentials (an update and a backfill, or two lakes) shares
    one lane per source.
    """
    return credentials_path().parent / "pacing"


def read_toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def lake_settings(root: str | Path | None) -> dict:
    """The contents of the lake's ``lake.toml``; empty when there is none."""
    return read_toml(Path(root) / LAKE_FILE) if root is not None else {}


def write_lake_template(root: str | Path, *, demo: bool = False) -> None:
    """Give a new lake a ``lake.toml`` that explains itself; an existing one is left alone."""
    target = Path(root) / LAKE_FILE
    if not target.exists():
        target.write_text(DEMO_TEMPLATE if demo else LAKE_TEMPLATE, encoding="utf-8")


def watchlist(root: str | Path | None = None) -> list[str]:
    """The tickers ``lake.toml`` lists under ``[watchlist] symbols``, upper-cased, in order."""
    found = (lake_settings(root).get("watchlist") or {}).get("symbols") or []
    if not isinstance(found, list) or not all(isinstance(item, str) for item in found):
        raise ConfigError(f"{LAKE_FILE}: [watchlist] symbols must be a list of tickers")
    return list(dict.fromkeys(item.strip().upper() for item in found if item.strip()))


def sec_scope(root: str | Path | None = None) -> str:
    """``all`` (every listed issuer and every known security's) or ``watchlist``."""
    scope = (lake_settings(root).get("sec") or {}).get("scope", "all")
    if scope not in ("all", "watchlist"):
        raise ConfigError(f'{LAKE_FILE}: [sec] scope must be "all" or "watchlist"')
    return scope
