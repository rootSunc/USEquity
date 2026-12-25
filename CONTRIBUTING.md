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

## Documentation

Run the same two-language build and internal link check as CI from the checkout.

```sh
uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py
```

Edit the paired pages in `docs/en` and `docs/zh`. Dataset names in the level-three
headings of the two methodology files feed the catalog. The current version's
contract supplies the dictionary, including key order and availability lookups.
Add meanings in `docs/fields.txt` as `field|English|中文`. Use `dataset.field`
when the meaning or units differ. Edit `src/usequity/console_assets/guides.json`
for troubleshooting topics shared with the offline console. Keep their IDs stable.

## Secrets

Credentials live in the environment or `~/.config/usequity/credentials.toml`.
Keep keys, `.env` files, downloaded datasets, logs and local experiments out of commits.
Use synthetic fixtures and example contact addresses such as
`you@example.com`. Before opening a pull request, review staged files for
credentials, personal email addresses and absolute paths.

## Names

The command is `useq`. `usequity` remains an alias. The package, import
path and lake directory stay `usequity`.
