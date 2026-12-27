# Rebuild historical valuations

Schema 2 uses only share counts and financial statements with a known
EDGAR acceptance time. The valuation rule uses the share count that passed
the unit check at the time. A later filing can establish a new scale for
future valuations without changing the earlier decision.

Run `useq repair --fundamentals` to refresh the stored quarters, then
`useq sync` to rebuild [share counts](shares_outstanding.md) and valuations.
Check `useq status` for pending rebuilds. Historical values may change
after upgrading, and sessions without any eligible inputs disappear.
Recreate cached valuations and market-cap rankings before using them together.
