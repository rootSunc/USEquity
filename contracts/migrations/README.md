# Contract changes

Each dataset declares a `schema_version` in its `spec.py`. The file
`contracts/v<package>.json` is generated from those specs: columns, key,
and read semantics (`available`, adjustment prices, intervals, universes,
and the SQL macros).

Changing a column, a key, or how a read is interpreted raises that
dataset's `schema_version`. Then:

- A derived table rebuilds on the next `sync` when its rule version or
  its inputs change.
- A source table is rebuilt with `useq sync --redo` for the affected
  range.
- A catalog-format change is listed by `useq upgrade` and applied with
  `useq upgrade --apply`.

A shape change also adds a note under `contracts/migrations/<version>/`.
