#!/bin/sh
# Run USEquity against one equitylake-core wheel, before that wheel is published.
# Usage: sh scripts/check_core_wheel.sh path/to/equitylake_core-*.whl [--full]
set -eu

cd "$(dirname "$0")/.."

wheel=${1:-}
full=${2:-}
if [ -z "$wheel" ] || [ ! -f "$wheel" ]; then
    printf 'usage: sh scripts/check_core_wheel.sh path/to/equitylake_core-*.whl [--full]\n' >&2
    exit 2
fi

uv sync --locked
uv pip install --reinstall --no-deps "$wheel"
uv run --no-sync python - <<'PY'
from pathlib import Path
import equitylake_core

path = Path(equitylake_core.__file__).resolve()
if "site-packages" not in path.parts:
    raise SystemExit(f"equitylake_core was imported from {path}, not from the wheel")
print(path)
PY
uv run --no-sync pytest tests/arch/test_core_public_api.py
if [ "$full" = "--full" ]; then
    uv run --no-sync pytest
fi
