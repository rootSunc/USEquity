# Changelog

## 0.2.0

- Known issue on Windows: a lake directory must not be moved, renamed or copied,
  because the catalog records absolute file paths there. Cleaning up a copy
  could delete the original's files. Linux and macOS are
  not affected.
- Piping or redirecting `useq` output on Windows no longer fails on table borders.
- Added PyPI package metadata across `usequity`, `usequity-yahoo` and
  `openbb-usequity`, an offline release verification gate
  (`scripts/check_release.py`), a tag-driven release workflow with Trusted
  Publishing, and a scheduled five-table SEC snapshot build workflow.
- Added a bilingual documentation site with a contract-based field dictionary.
  The read-only Operations tab in `useq serve` shows scheduling, retries, queued
  jobs, session and SEC coverage, and snapshot freshness. Troubleshooting works
  offline. Use `--docs-dir site` to serve the complete local documentation.
  Operations links repairs to the original sync and shows which steps and
  dates recovered while preserving the original exit code.

- A dividend filed under a reused ticker is no longer given to the ticker's
  later holder (L3's LLL dividends to KBSF). Bars and Alpaca settle whose it is.

- Daily syncs now retry unverified fallback sessions beyond ten days and
  check reference completeness in New York trading time.
- The AVZO ex-date factors now include both the reverse split and the
  special cash distribution under the verified RLYB ticker history.

- Added an optional [cross-source monitor](docs/cross-source-monitor.md) with
  local session reports, opening-minute checks and a 15:42 SIP volume comparison.

- MCP `query_dataset` preserves exact ticker case for `short_volume`.
  Historical FINRA facility files can report an explicit zero count when
  another facility supplied the session's trades.

- Sync records incomplete daily bars, dependent closes and FINRA short
  volume in the step journal immediately. Partial runs exit with code 2.
  Unreadable or truncated FINRA files remain due. Newly loaded short volume
  preserves case-sensitive ticker suffixes so distinct securities keep
  distinct rows. This does not rewrite previously stored sessions.

- `useq readiness report` separates lake arrival times from independent
  observations and replays a proposed daily clock. Use `readiness plan` and
  the opt-in `readiness probe` for a 28-day survey outside the lake.
  Coverage checks accept New York timestamps and compare cutoffs in UTC.

- Whole-lake checks record Alpaca replay coverage by day for bars, closing
  trades and corporate actions. The console flags older snapshot reports.
- `useq sec verify` validates the five-table copy without writing a lake.
  Import checks the inventory before writing. Doctor and schedule status
  show the scheduled app and Core versions alongside the CLI or recent runs.

- Sync skips marked sessions, months and quarters, including shared SEC
  packages. Status, check and the console show the recorded reasons.
- Whole-lake checks report coverage by year and type. Daily return counts
  separate estimates and missing terminal values from ordinary return flags.
  Returns rule v3 triggers a one-time rebuild on the next sync.
- Research examples accept date and snapshot bounds. Formation ranks require
  a trade, reaction windows follow the calendar and portfolio samples match.
- Wheels include the reader contract. Version checks cover ordering,
  derivation and validation rules, read dependencies and SQL macros.

- Read receipts v2 record availability lookups even when selecting the
  latest filing without a cutoff. Dated fundamentals cite the raw facts and
  filings used for reconstruction. Replay checks package, receipt, rule and
  SQL versions before reading. Use the recorded environment for older freezes.

- The liquid universe ranks securities across ticker changes. Python and the
  SQL membership macros use the prior 21 sessions and the regular ticker on
  the selection day. Recompute saved memberships with the updated reader.

- Scheduled insider XML work has separate current, historical and footnote
  budgets. Failed historical requests are tracked by accession with backoff.
  The step reports degraded coverage while ordinary retention remains eligible.
  A current failure or an unexpected write error still blocks cleanup.

- Fundamentals v2 uses EDGAR acceptance order for cumulative differences.
  Dated and timestamped reads rebuild the visible vintages even on older
  snapshots. `useq repair --fundamentals` refreshes stored versions offline.

- Completing a price backfill, source switch or daily bar repair also
  finishes the affected derived tables. A retry catches up after interruption.
  Status and verification report outstanding rebuilds, including at a pinned
  snapshot. Daily factors now use the same run's SEC filings.

- The command is `useq`. `usequity` remains as an alias, so existing schedules
  and `uv run usequity` keep working. The package, import path and lake
  directory stay `usequity`.
- A publication that moves a dataset's newest session or day forward records
  that moment in `_arrivals`. The first record of a dataset is a baseline.
- Every covered dataset declares `ready_at` of 06:30 New York, the time the
  daily sync already runs. The planner does not wait on this clock yet, so
  catch-up behaviour is unchanged. Measured arrival times will rewrite these
  values later.
- Read-only MCP, check findings, SQL macros, `scan`, derivation rebuilds,
  replay checks and repair row archives now come from the core. `load` is
  `scan(...).collect()`. A derived table rebuilds when its rule version or
  the revisions of its inputs change.
- `useq snapshot create` freezes cited datasets with their read receipts.
  `useq snapshot replay` rereads that freeze; the same receipt returns the
  same rows after the live lake has moved on.
- Three examples run on a sample lake: momentum without survivorship bias,
  earnings drift from the 8-K reaction session, and the effect of delisting
  returns. `openbb-usequity` reads daily bars from the local lake.
- Dataset contracts are generated from each `spec.py` into
  `contracts/v0.2.0.json`, with a schema version. A read receipt also names
  the macro version. Changing a column, a key, or read semantics raises
  that version and records a rebuild or migration path.
- The declared engine pin is `equitylake-core` 0.3.4, installed from PyPI.
- The package and its plugins may import only the names EquityLake Core lists
  in `__all__`. `scripts/check_core_wheel.sh` runs that check against one
  candidate engine wheel.
- Reading stored daily bars no longer asks Alpaca unless `include_now` is set.
- `sync --start` derives the calendar when it is empty, reports a non-zero
  exit when security identity is empty, and recomputes `returns` after the
  bars land. Replacing a source covers every stored session.
  An omitted end date still includes later finished sessions. A partial
  replacement missing a previously served key in scope is rejected.
- Yahoo bars without a lake restore prices through splits after the requested
  window, keep a missing volume empty, and name a symbol that returned no rows.
- A timestamped `fundamentals` receipt includes `financial_facts`.
