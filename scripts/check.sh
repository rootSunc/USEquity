#!/bin/sh
set -eu

cd "$(dirname "$0")/.."

uv sync --locked --offline
uv run --no-sync ruff check src tests plugins
uv run --no-sync ruff format --check src tests plugins

if ! uv run --no-sync python - <<'PY'
import duckdb
from equitylake_core.extensions import CATALOG_EXTENSIONS

with duckdb.connect() as connection:
    connection.execute("SET autoinstall_known_extensions = false")
    for extension in CATALOG_EXTENSIONS:
        connection.execute(f"LOAD {extension}")
PY
then
    printf 'Cache the DuckDB extensions with usequity init on a temporary lake first.\n' >&2
    exit 1
fi

smoke=$(mktemp -d)
trap 'rm -rf -- "$smoke"' EXIT
export USEQUITY_CREDENTIALS="$smoke/no-credentials.toml"
unset APCA_API_KEY_ID APCA_API_SECRET_KEY MASSIVE_API_KEY OPENFIGI_API_KEY SEC_USER_AGENT
uv run --no-sync usequity --root "$smoke/lake" init
# FINRA, the Treasury and OpenFIGI need no key; a smoke sync must not ask them.
{
    printf '\n[sources.treasury]\nenabled = false\n'
    printf '\n[sources.finra]\nenabled = false\n'
    printf '\n[sources.openfigi]\nenabled = false\n'
} >> "$smoke/lake/lake.toml"
uv run --no-sync usequity --root "$smoke/lake" sync
uv run --no-sync usequity --root "$smoke/lake" doctor
uv run --no-sync usequity --root "$smoke/lake" load trading_calendar \
    --start 2024-01-02 --end 2024-01-02 --out "$smoke/calendar.parquet"
uv run --no-sync python - "$smoke/calendar.parquet" <<'PY'
import sys
from datetime import date

import polars as pl

assert pl.read_parquet(sys.argv[1])["trade_date"].to_list() == [date(2024, 1, 2)]
PY
uv run --no-sync pytest
