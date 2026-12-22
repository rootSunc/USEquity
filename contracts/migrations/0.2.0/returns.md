# Returns rule v3 and contract v2

The versioned builder includes the coverage statistics it reports after
writing. Rule v3 counts terminal values and explicit missing terminal flags
only, then separates estimates from other values. The return formula,
columns and row keys are unchanged. The dataset contract advances to v2
because it records the new derivation version.

A lake built under rule v2 reports `returns inputs` pending until the next
`useq sync` with daily bars and security history present. Allow space for
another full returns table and temporary files. With no sources configured
the same command runs the local price derivations offline. A configured
sync also updates the inputs, which can change the stored returns.

With unchanged inputs compare the row count and digest across the two
snapshots. The second sync should leave the returns revision unchanged.
Original snapshots retain their historical build record. Replay a freeze
with its recorded reader and rule versions.
