# Contributing

USEquity is a local research lake. Changes go through the same offline
checks as CI:

```sh
sh scripts/check.sh
```

Before a core release, also run the market against that engine wheel:

```sh
sh scripts/check_core_wheel.sh path/to/equitylake_core-*.whl
```

The pin may name only an `equitylake-core` version that is already on PyPI.
`uv sync --locked` installs that published engine.

No vendor key is needed. Parsers are tested against saved bodies with the
vendors' field shapes and invented numbers.

## Layout

- `src/usequity/datasets/<name>/spec.py` declares one dataset.
- A new dataset touches that directory, `sources/` if it needs a vendor,
  and one line in the registry.
- Dataset contracts are generated from the specs into `contracts/`.
  Changing a column, a key, or read semantics raises `schema_version`
  (see `contracts/migrations/README.md`).

## Secrets

Credentials live in the environment or `~/.config/usequity/credentials.toml`.
Do not commit keys, `.env` files, or a lake. Keep local experiments out of commits.

## Names

The command is `useq`. `usequity` remains an alias. The package, import
path and lake directory stay `usequity`.
