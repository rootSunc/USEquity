# Quickstart

## Explore without vendor keys

Use Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) from the repository root.
First installation or first lake creation may download dependencies and DuckDB extensions.

```sh
uv sync --locked
uv run python examples/momentum.py
uv run useq --root sample-lake serve --open
```

The example creates or reuses `sample-lake/` in the current directory. It contains invented
January 2024 sessions with ticker departures. In **Overview**, open `daily_bars` and
look for `WIN`. **Operations** compares this historical sample with the real clock,
so it can report an outdated calendar. Stop the console with Ctrl+C.

[Try Python and SQL](../query/guide.md) on the same lake.

## Build a separate lake

[Choose sources](configuration.md) before the first sync. Leave `--root sample-lake`
off these commands. The default root is `~/usequity` unless `USEQUITY_ROOT` is set.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
uv run useq serve --open
```

Run `init` once for an empty directory. Sync contacts enabled sources and writes snapshots.
The first full SEC load can download about 3 GB. Read [Daily updates](../operations/runbook.md)
before installing a timer.
