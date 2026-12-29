# Refresh historical valuations

Version 3 keeps the same columns and keys. Derivation rule 4 accounts for the
filing acceptance time and limits the age of share counts and financial
statements. Historical ratios may change or become unavailable.

Keep the old snapshot to reproduce a saved study. After upgrading, run
`useq sync` to rebuild valuations before comparing new results. Rebuild any
local extracts that depend on the old ratios.
