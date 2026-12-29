# Project layout and checks

The Python package lives in `src/usequity/`. Start with `__init__.py` for the
public Python API or `cli.py` for the `useq` and `usequity` commands.

## Find the code for a change

| Task | Where to start in `src/usequity/` | Tests in `tests/` |
| --- | --- | --- |
| Configure a vendor or change how a role is assigned | `config.py`, `access.py`, `roles.py`, `plugins.py`, `market.py` | `market/` |
| Handle vendor credentials, rate limits or pagination | `sources/<vendor>.py` | `sources/` |
| Define columns, parse responses or derive rows | `datasets/<name>/` | `datasets/` |
| Plan a refresh and publish rows | `steps/run.py` and the relevant step module | `steps/`, `datasets/` |
| Change a Python or SQL read, a receipt or a research snapshot | `query/` | `query/` |
| Run a scheduled update or queue a job | `schedule/`, `jobs.py` | `schedule/` |
| Check a lake, probe a source or replay archived responses | `diagnostics/`, `health.py` | `diagnostics/` |
| Repair data, migrate a lake, expire snapshots or transfer an SEC copy | `maintenance/` | `maintenance/`, `datasets/` |
| Compare independent price and volume feeds | `monitor/` | `monitor/` |
| Change a command, console route, MCP tool or live quote | `cli.py`, `console/`, `mcp/`, `realtime/` | `interfaces/` |

For example, to change daily bars, start with `datasets/daily_bars/spec.py`.
The vendor modules in that directory build requests and parse responses.
`steps/bars.py` decides what to fetch and write. Follow a read through
`query/lake.py` for Python or `query/sql.py` for SQL. Keep shared decisions
used by several interfaces in `services/`.

## Files outside the package

- `plugins/` contains the Yahoo and OpenBB workspace packages. Each has
  its own metadata, source and tests.
- `contracts/` holds versioned dataset contracts and migration notes.
  `tests/arch/` checks those contracts, import direction, the public API
  and derivation versions. Saved parser inputs live in `tests/fixtures/`.
- `configs/` contains a credential template. Follow the
  [configuration guide](getting-started/configuration.md) to set up a lake.
- `examples/` contains runnable studies. `docs/en/` contains the site pages.
  `docs/site.py` builds the reference pages from the contract, `docs/fields.txt`
  and `docs/methodology.md`. The console and troubleshooting page share
  `src/usequity/console/assets/guides.json`.
- `scripts/` contains local checks and operational tools. `.github/workflows/`
  runs the checks in CI. Tests for documentation, examples and release
  packaging live in `tests/project/`.

## Run the checks

Write an English bullet under `## [Unreleased]` in `CHANGELOG.md` for each
user-visible change. To check local edits against the current commit, run
`uv run --no-sync python scripts/check_changelog.py --base HEAD`.

From the repository root, install the locked workspace and run a focused test.

```sh
uv sync --locked
uv run --no-sync pytest -q tests/query
```

The full suite also collects the plugin tests. To prepare for offline checks
on a fresh machine, run the [quickstart](getting-started/quickstart.md) once
to cache the DuckDB extensions.

```sh
sh scripts/check.sh
uv run --no-sync python scripts/check_release.py
uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py
```

When adding a packaged asset, fixture or documentation page, list it in the
relevant build targets in `pyproject.toml`. Check that Git tracks the new
file. The release check builds from tracked inputs and verifies the contents
of each archive.
