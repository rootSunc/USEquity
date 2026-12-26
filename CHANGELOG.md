# Changelog

## 0.2.0

### Before upgrading

- **On Windows, keep the lake in its original directory.** Moving or renaming
  the directory breaks file references. Cleaning up a copy can delete the
  original files.
- Allow space for a one-time rebuild of `returns` on the next `useq sync`.
  After loading SEC data, run `useq repair --fundamentals` to refresh stored
  quarters offline. See the [upgrade guide](contracts/migrations/README.md).
- Recompute saved `liquid` memberships to include trading across ticker
  changes. Keep the original package versions to replay older research.

### Working with a lake

- Run `useq` or keep using the `usequity` alias. Windows now supports
  piping and redirecting command output that contains table borders.
- Try the [sample studies](examples/README.md) with no vendor keys.
  Save the data used in a study with `useq snapshot create` and verify it
  with `useq snapshot replay`.
- Open **Operations** in `useq serve` to review syncs, retries, repairs,
  coverage and the latest check. Troubleshooting is available offline.
  Use `--docs-dir site` to open a local copy of the full documentation.
- Run `useq sec verify` on an SEC export before importing it. Use
  `useq readiness report` to check when data became available.
- Inspect daily prices and intraday trade discrepancies with the optional
  [cross-source monitor](docs/cross-source-monitor.md).

### Data and queries

- Stored daily bars can be read offline. Request `include_now=True` to
  add a provisional quote from Alpaca.
- Daily syncs retry older unverified sessions. A partial sync exits with
  code 2. Check outstanding gaps with `useq status`.
- New FINRA short volume rows preserve ticker case. Use the exact ticker
  in MCP queries. Existing imports retain their original spelling.
- Dividend attribution now accounts for ticker reuse. AVZO's November 2026
  adjustment includes both the reverse split and the cash distribution.
- Historical fundamentals respect the acceptance time of each filing.
  Use `as_of` to query what was known at a specific time.
