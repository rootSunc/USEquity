# Changelog

## Unreleased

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
- This tree still depends on a local `equitylake-core` checkout. Neither
  package is published from this work.
