# Contributing

Thank you for your interest in USEquity.

## Issues and bug reports

Open an issue to report a bug, a data discrepancy, or a feature idea. For bugs,
include the command you ran, the error message, and the output of `useq doctor`
with local paths and credentials redacted.

Report security vulnerabilities privately through [SECURITY.md](SECURITY.md)
rather than a public issue.

## Local setup and checks

See [Project layout and checks](docs/en/development.md) for the package map and
test organization. No vendor API keys are needed to run the test suite; vendor
parsers are tested against synthetic fixtures in `tests/fixtures/`.

Run the offline checks before opening a pull request:

```sh
sh scripts/check.sh
uv run --no-sync python scripts/check_release.py
uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py
```

On a fresh machine, run the [quickstart](docs/en/getting-started/quickstart.md)
once to cache the DuckDB extensions used by offline checks.

## Contracts, packaging and documentation

- Dataset contracts live in `contracts/` and are validated by
  `tests/arch/test_contracts.py`. Any change to columns, keys, or read
  semantics must update the schema version and migration notes.
- When adding a tracked documentation page, fixture, or packaged asset, list it
  in `.gitignore` (if Markdown or text) and in `pyproject.toml` under
  `[tool.hatch.build.targets.sdist]`.
- Keep English documentation in `docs/en/`, dataset notes in
  `docs/methodology.md`, and field descriptions in `docs/fields.txt`. Keep the
  root `README.md` and its `README.<locale>.md` translations in sync when
  changing commands or coverage summaries.

## Credentials and data hygiene

Never commit API keys, `.env` files, credential files, local lake files, raw
vendor downloads, personal email addresses, or local home paths. Use synthetic
values and placeholder addresses such as `you@example.com` in fixtures and
examples.
