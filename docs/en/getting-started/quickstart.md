# Quickstart

## Explore without vendor keys

Use Python 3.11 or newer. No repository clone or API keys are required — run the
one-command demo with [uv](https://docs.astral.sh/uv/) or `pip`:

```sh
uvx --from usequity useq demo
```

Or install USEquity and open the local Web Console directly:

```sh
python -m pip install usequity
useq demo --open
```

From a local checkout, you can also run the individual scripts:

```sh
uv sync --locked
uv run python examples/momentum.py
uv run useq --root sample-lake serve --open
```

`useq demo` creates or reuses `sample-lake/` in the current directory. It contains invented
January 2024 sessions with ticker departures (`DEAD` and `LATE`). In **Overview**, open
`returns` or `daily_bars` and look for `DEAD` and `WIN`. **Operations** compares this
historical sample with the real clock, so it can report an outdated calendar. Stop the
console with Ctrl+C.

[Try Python and SQL](../query/guide.md) on the same lake.

## Build a separate lake

[Choose sources](configuration.md) before the first sync. To install the CLI
without cloning the repository, run `uv tool install usequity` or
`python -m pip install usequity` (then run `useq` directly instead of
`uv run useq`). Leave `--root sample-lake` off these commands. The default root
is `~/usequity` unless `USEQUITY_ROOT` is set.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
uv run useq serve --open
```

Run `init` once for an empty directory. Sync contacts enabled sources and writes snapshots.
The first full SEC load can download about 3 GB. To skip that initial download without
vendor keys, verify and import a prebuilt five-table SEC copy from a local folder or
HTTPS URL before the first sync:

```sh
uv run useq sec verify <path-or-url>
uv run useq sec import <path-or-url>
uv run useq sync
```

The copy must be indexed within the past 30 days. Read [Daily updates](../operations/runbook.md)
before installing a timer.

## Add price history

A regular sync checks recent sessions and retries known gaps. For historical
prices, first confirm that `status` shows rows in `security_attributes`. Then
backfill Alpaca bars followed by official closes. This window covers the change
from FB to META.

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
uv run useq check
```

For the full price history, use `uv run useq sync --start 2016-01-01`. It works a
month at a time. Add `--detach` to run in the background and follow it with
`uv run useq status`.
