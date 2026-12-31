#!/bin/sh
# Usage: sh scripts/check.sh [--no-tests]
set -eu

tests=yes
case "${1:-}" in
    "") ;;
    --no-tests) tests=no ;;
    *) printf 'usage: sh scripts/check.sh [--no-tests]\n' >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."

uv sync --locked --offline
uv run --no-sync ruff check src tests plugins docs/site.py scripts
uv run --no-sync ruff format --check src tests plugins docs/site.py scripts
if [ -e .git ]; then
    uv run --no-sync python scripts/check_changelog.py --base HEAD
else
    uv run --no-sync python scripts/check_changelog.py
fi

if ! uv run --no-sync python - <<'PY'
import duckdb
from equitylake_core.extensions import CATALOG_EXTENSIONS

with duckdb.connect() as connection:
    connection.execute("SET autoinstall_known_extensions = false")
    for extension in CATALOG_EXTENSIONS:
        connection.execute(f"LOAD {extension}")
PY
then
    printf 'Cache the DuckDB extensions with useq init on a temporary lake first.\n' >&2
    exit 1
fi

smoke=$(mktemp -d)
trap 'rm -rf -- "$smoke"' EXIT
export USEQUITY_CREDENTIALS="$smoke/no-credentials.toml"
unset APCA_API_KEY_ID APCA_API_SECRET_KEY MASSIVE_API_KEY OPENFIGI_API_KEY SEC_USER_AGENT
uv run --no-sync useq --version
uv run --no-sync usequity --version
uv run --no-sync useq --root "$smoke/lake" init
# FINRA, the Treasury and OpenFIGI need no key; a smoke sync must not ask them.
{
    printf '\n[sources.treasury]\nenabled = false\n'
    printf '\n[sources.fred]\nenabled = false\n'
    printf '\n[sources.finra]\nenabled = false\n'
    printf '\n[sources.openfigi]\nenabled = false\n'
} >> "$smoke/lake/lake.toml"
uv run --no-sync useq --root "$smoke/lake" sync
uv run --no-sync useq --root "$smoke/lake" doctor
uv run --no-sync usequity --root "$smoke/lake" load trading_calendar \
    --start 2024-01-02 --end 2024-01-02 --out "$smoke/calendar.parquet"
uv run --no-sync python - "$smoke" <<'PY'
import json
import sys
from datetime import date
from pathlib import Path

import polars as pl

root = Path(sys.argv[1])
assert pl.read_parquet(root / "calendar.parquet")["trade_date"].to_list() == [date(2024, 1, 2)]
from usequity.query.release import AVAILABLE, RELEASE_FILE

written = root / "lake" / RELEASE_FILE
# The release needs core 0.5; the lock may still hold 0.4.
assert written.is_file() is AVAILABLE
if AVAILABLE:
    release = json.loads(written.read_text(encoding="utf-8"))
    assert release["revisions"]["trading_calendar"]
    # A calendar-only lake must never claim market data is ready.
    assert release["quality_gate_ok"] is False and release["quality_issues"]
PY
# Install only our wheel into a separate import root and share the locked
# dependencies. A fallback to the checkout must not pass this check.
uv build --offline --wheel --out-dir "$smoke/dist"
uv pip install --offline --no-deps --target "$smoke/site" "$smoke"/dist/usequity-*.whl
uv run --no-sync python -I - "$smoke" <<'PYTHON'
import os
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
os.chdir(root)
sys.path.insert(0, str(root / "site"))
from importlib.metadata import distributions
from usequity import console, contracts

dist, = distributions(path=[str(root / "site")], name="usequity")
commands = {e.name: e for e in dist.entry_points if e.group == "console_scripts"}
assert commands["useq"].load() is commands["usequity"].load()

assert contracts.path_for().resolve().is_relative_to(root / "site")
assert contracts.committed() == contracts.build()
assert console.ASSETS.resolve().is_relative_to(root / "site")
assert all((console.ASSETS / name).is_file() for name in ("ops.js", "ops.css", "guides.json", "explore.js", "enhance.js"))
PYTHON
if [ "$tests" = yes ]; then
    uv run --no-sync pytest
fi
